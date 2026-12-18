#include "emulation_host.h"
#include "AppConfig.h"
#include "PS2VM_Preferences.h"
#include "jit-vm.h"
#include "range-stream.h"
#include <cmath>
#include <cstdio>
#include <emscripten/html5.h>
extern "C" bool PlayConsumeCardChange();
#ifdef PS2_HEADLESS
#include "gs/GSH_Null.h"
#else
#include "gs/GSH_OpenGL/GSH_OpenGL.h"
#endif

namespace {
using Pad = PS2::CControllerInfo;
constexpr std::array<Pad::BUTTON, 16> buttonMap = {
    Pad::DPAD_UP, Pad::DPAD_DOWN, Pad::DPAD_LEFT, Pad::DPAD_RIGHT,
    Pad::CROSS, Pad::CIRCLE, Pad::SQUARE, Pad::TRIANGLE,
    Pad::L1, Pad::R1, Pad::L2, Pad::R2, Pad::SELECT, Pad::START, Pad::L3, Pad::R3
};
struct Controller {
    std::array<std::atomic<uint8>, 4> axes;
    std::array<std::atomic<uint8>, buttonMap.size()> pressures;
    void clear() {
        for (auto& axis : axes) axis = 128;
        for (auto& button : pressures) button = 0;
    }
};
std::array<Controller, 2> pads;
class PadHandler final : public CPadHandler {
public:
    void Update(uint8* ram) override {
        for (auto* device : m_interfaces) {
            for (unsigned player = 0; player < pads.size(); ++player) {
                auto& pad = pads[player];
                for (unsigned i = 0; i < pad.axes.size(); ++i)
                    device->SetAxisState(player, static_cast<Pad::BUTTON>(i), pad.axes[i], ram);
                for (unsigned i = 0; i < buttonMap.size(); ++i)
                    device->SetButtonPressure(player, buttonMap[i], pad.pressures[i], ram);
            }
        }
    }
};

// Single writer on the VM worker and single reader on the browser thread.
// Keep samples in complete stereo pairs and bound memory during backgrounding.
struct AudioRing {
    static constexpr unsigned Capacity = 32768;
    std::array<int16, Capacity> input;
    std::array<int16, 8192> output;
    std::atomic<unsigned> produced{0}, consumed{0}, dropped{0};
    std::atomic<bool> resetRequested{false};

    void push(const int16* data, unsigned count) {
        const auto write = produced.load();
        const unsigned available = Capacity - (write - consumed.load());
        const unsigned copy = std::min(count, available) & ~1u;
        for (unsigned i = 0; i < copy; ++i) input[(write + i) % Capacity] = data[i];
        dropped += (count - copy) / 2;
        produced.store(write + copy);
    }
    emulation_audio_frame drain() {
        if (resetRequested.exchange(false)) discard();
        const auto read = consumed.load();
        const unsigned count = std::min<unsigned>(produced.load() - read, output.size());
        for (unsigned i = 0; i < count; ++i) output[i] = input[(read + i) % Capacity];
        consumed.store(read + count);
        return {output.data(), count / 2, 44100, 2};
    }
    void discard() { consumed = produced.load(); }
} audio;

class SoundHandler final : public CSoundHandler {
public:
    void Reset() override { audio.resetRequested = true; }
    void Write(int16* data, unsigned samples, unsigned rate) override {
        if (rate == 44100) audio.push(data, samples);
    }
    bool HasFreeBuffers() override { return audio.produced.load() - audio.consumed.load() < AudioRing::Capacity; }
    void RecycleBuffers() override {} // The consumer advances the read position.
};

enum Status { Off, Booting, Running, Paused, Failed, Exited, Stopping };
std::atomic<int> state{Off};
std::atomic<unsigned> frames{0};
unsigned width = 640, height = 480;
fs::path persistentRoot;
std::string discId;
uint64 discSize;
std::future<bool> pendingState;
fs::path savePath;
bool loadingState = false;
unsigned requestedScale = 1;
#ifdef PS2_HEADLESS
std::atomic<unsigned> exitMark{0};
#else
EMSCRIPTEN_WEBGL_CONTEXT_HANDLE glContext = 0;

// The Play! GS uses 1024-line framebuffers and can copy a whole texture.
// Leave room for a colour and depth target at each scale.
unsigned safeScale(unsigned requested, int textureLimit, int depthLimit, int viewportX, int viewportY) {
    return requested == 2 && std::min({textureLimit, depthLimit, viewportX, viewportY}) >= 4096 ? 2 : 1;
}
void configureScale(unsigned requested) {
    GLint texture = 0, depth = 0, viewport[2]{};
    glGetIntegerv(GL_MAX_TEXTURE_SIZE, &texture);
    glGetIntegerv(GL_MAX_RENDERBUFFER_SIZE, &depth);
    glGetIntegerv(GL_MAX_VIEWPORT_DIMS, viewport);
    CGSH_OpenGL::RegisterPreferences();
    CAppConfig::GetInstance().SetPreferenceInteger(PREF_CGSH_OPENGL_RESOLUTION_FACTOR,
        safeScale(requested, texture, depth, viewport[0], viewport[1]));
}

class CanvasGS final : public CGSH_OpenGL {
    bool initialized = false;
    bool needsRebuild = false;
public:
    CanvasGS() : CGSH_OpenGL(false) {}
    // The browser owns the GL queue. The adapter suspends its pump before
    // entering here, keeping all Play! guest registers, RAM and VM state.
    void contextLost() {
        if (!initialized) return;
        ReleaseImpl();
        needsRebuild = true;
    }
    void contextRestored() {
        configureScale(1); // Recover at native resolution after resource loss.
        LoadPreferences();
        if (needsRebuild) {
            InitializeImpl();
            needsRebuild = false;
        }
    }
private:
    void InitializeImpl() override {
        CGSH_OpenGL::InitializeImpl();
        initialized = true;
    }
    void ReleaseImpl() override {
        CGSH_OpenGL::ReleaseImpl();
        initialized = false;
    }
    void PresentBackbuffer() override { glFlush(); }
};
#endif

class Machine final : public BrowserPlayVM {
    Framework::CSignal<void()>::Connection exitConnection;
    Framework::CSignal<void()>::Connection frameConnection;
    std::atomic<bool> requestedPause{false};
    bool pausePending = false;
    void syncPause() {
        if (pausePending) return;
        if (requestedPause && state == Running) {
            // PauseAsync itself queues work. Wait until it has run before
            // publishing Paused or processing a newer request to resume.
            pausePending = true;
            PauseAsync();
            m_mailBox.SendCall([this]() {
                pausePending = false;
                if (state == Running) state = Paused;
                syncPause();
            });
        } else if (!requestedPause && state == Paused) {
            ResumeImpl();
            state = Running;
        }
    }
public:
    std::atomic<bool> detached{false};
    void boot() {
        m_mailBox.SendCall([this]() {
            try {
                Ps2Disc::mount(discSize);
                auto& config = CAppConfig::GetInstance();
                config.SetPreferencePath(PREF_PS2_CDROM0_PATH, Ps2Disc::Path);
                Reset();
                if (!m_cdrom0) throw std::runtime_error("Play could not mount the ISO.");
                m_ee->m_os->BootFromCDROM();
                exitConnection = m_ee->m_os->OnRequestExit.Connect([this]() {
#ifdef PS2_HEADLESS
                    unsigned mark = 0;
                    std::memcpy(&mark, m_ee->m_ram + 0x110000, sizeof(mark));
                    exitMark = mark;
#endif
                    PauseAsync();
                    state = Exited;
                });
                frameConnection = OnNewFrame.Connect([]() { ++frames; });
                ResumeImpl();
                state = Running;
            } catch (const std::exception& error) {
                std::fprintf(stderr, "Play could not boot this ISO: %s\n", error.what());
                state = Failed;
            }
        });
    }
    void pause(bool value) {
        requestedPause = value;
        m_mailBox.SendCall([this]() { syncPause(); });
    }
    void stop() {
        requestedPause = true;
        m_mailBox.SendCall([this]() {
            PauseAsync();
            m_mailBox.SendCall([this]() {
                // Stop production before releasing the GL objects on the owning thread.
#ifndef PS2_HEADLESS
                m_ee->m_gs = nullptr;
#endif
                detached = true;
            });
        });
    }
};

std::unique_ptr<Machine> machine;
CGSHandler* gs;
bool stopping = false;
void finishStop() {
#ifndef PS2_HEADLESS
    gs->Release();
    // No producer remains. Drain through ReleaseImpl even if a flip was queued.
    while (gs->ProcessPendingFrame(UINT32_MAX)) {}
    delete gs;
    emscripten_webgl_destroy_context(glContext);
    glContext = 0;
#endif
    gs = nullptr;
    machine->Destroy();
    machine.reset();
    pendingState = {};
    audio.discard();
    stopping = false;
    state = Off;
}
}

fs::path CAppConfig::GetBasePath() const { return persistentRoot / "config"; }

extern "C" {
EMSCRIPTEN_KEEPALIVE void Emulation_BrowserReleaseAll() {
    for (auto& pad : pads) pad.clear();
}

EMSCRIPTEN_KEEPALIVE void emulation_host_set_button(unsigned port, emulation_button button, float value, int pressed) {
    if (port >= pads.size() || static_cast<unsigned>(button) >= buttonMap.size()) return;
    pads[port].pressures[button] = pressed && std::isfinite(value)
        ? static_cast<uint8>(std::max(1L, std::lround(std::clamp(value, 0.f, 1.f) * 255))) : 0;
}

EMSCRIPTEN_KEEPALIVE void emulation_host_set_axis(unsigned port, emulation_axis axis, float value) {
    if (port >= pads.size() || static_cast<unsigned>(axis) > EMULATION_AXIS_RIGHT_Y || !std::isfinite(value)) return;
    pads[port].axes[axis] = static_cast<uint8>(std::lround((std::clamp(value, -1.f, 1.f) + 1.f) * 127.5f));
}

int emulation_host_boot(const emulation_boot_options* options) {
    if (!options || options->system != EMULATION_SYSTEM_PS2 || machine || !options->persistent_root ||
        !discSize || discSize > Ps2Disc::MaxBytes || discSize % 2048) return 0;
    persistentRoot = options->persistent_root;
    fs::create_directories(persistentRoot / "config");
    fs::create_directories(persistentRoot / "saves/mc0");
    fs::create_directories(persistentRoot / "saves/mc1");
    fs::create_directories(persistentRoot / "states");
    fs::create_directories(persistentRoot / "screenshots");
#ifndef PS2_HEADLESS
    EmscriptenWebGLContextAttributes attrs;
    emscripten_webgl_init_context_attributes(&attrs);
    attrs.majorVersion = 2;
    attrs.alpha = false;
    attrs.antialias = false;
    attrs.preserveDrawingBuffer = true;
    glContext = emscripten_webgl_create_context("#game-canvas", &attrs);
    if (glContext <= 0 || emscripten_webgl_make_context_current(glContext) != EMSCRIPTEN_RESULT_SUCCESS) {
        if (glContext > 0) emscripten_webgl_destroy_context(glContext);
        glContext = 0;
        return 0;
    }
    configureScale(requestedScale);
#endif
    Emulation_BrowserReleaseAll();
    frames = 0;
    audio.dropped = 0;
    state = Booting;
    machine = std::make_unique<Machine>();
    auto& config = CAppConfig::GetInstance();
    config.SetPreferencePath(PREF_PS2_CDROM0_PATH, "");
    config.SetPreferencePath(PREF_PS2_MC0_DIRECTORY, persistentRoot / "saves/mc0");
    config.SetPreferencePath(PREF_PS2_MC1_DIRECTORY, persistentRoot / "saves/mc1");
    config.SetPreferenceInteger(PREF_AUDIO_SPUBLOCKCOUNT, 16);
    machine->Initialize();
#ifdef PS2_HEADLESS
    machine->CreateGSHandler(CGSH_Null::GetFactoryFunction());
#else
    machine->CreateGSHandler([]() { return new CanvasGS(); });
#endif
    gs = machine->GetGSHandler();
    gs->SetPresentationParams({width, height, CGSHandler::PRESENTATION_MODE_FILL});
    machine->CreatePadHandler([]() { return new PadHandler(); });
    machine->CreateSoundHandler([]() { return new SoundHandler(); });
    machine->ReloadSpuBlockCount();
    machine->boot();
    return 1;
}

int emulation_host_run_frame(emulation_video_frame* video, emulation_audio_frame* samples) {
    if (!machine) return 0;
    if (stopping && machine->detached) {
        finishStop();
        return 0;
    }
    if (samples) *samples = audio.drain();
    if (video) *video = {nullptr, width, height, 0, 0, 1.0}; // WebGL presents directly.
#ifdef PS2_HEADLESS
    return 0;
#else
    return gs->ProcessPendingFrame(2048) ? 1 : 0;
#endif
}

EMSCRIPTEN_KEEPALIVE int emulation_host_commit_save_data() {
    if (!machine && !persistentRoot.empty()) CAppConfig::GetInstance().Save();
    return std::fflush(nullptr) == 0;
}

EMSCRIPTEN_KEEPALIVE int Ps2CardChanged() { return PlayConsumeCardChange(); }
EMSCRIPTEN_KEEPALIVE void Ps2SetScale(unsigned factor) {
    if (!machine) requestedScale = factor == 2 ? 2 : 1;
}
EMSCRIPTEN_KEEPALIVE int Ps2Scale() {
#ifndef PS2_HEADLESS
    if (gs) return static_cast<CanvasGS*>(gs)->GetFramebufferScale();
#endif
    return 1;
}
#ifndef PS2_HEADLESS
EMSCRIPTEN_KEEPALIVE void Ps2ContextLost() {
    if (gs) static_cast<CanvasGS*>(gs)->contextLost();
}

EMSCRIPTEN_KEEPALIVE int Ps2ContextRestored() {
    if (!gs) return 1;
    if (!glContext || emscripten_webgl_make_context_current(glContext) != EMSCRIPTEN_RESULT_SUCCESS ||
        emscripten_is_webgl_context_lost(glContext)) return 0;
    static_cast<CanvasGS*>(gs)->contextRestored();
    return 1;
}
#endif

EMSCRIPTEN_KEEPALIVE int emulation_host_save_state(unsigned slot) {
    if ((state != Running && state != Paused) || slot > 9 || pendingState.valid()) return 0;
    loadingState = false;
    savePath = persistentRoot / "states" / (discId + "." + std::to_string(slot) + ".zip");
    // A partial write must never replace a previously good snapshot.
    pendingState = machine->SaveState(savePath.string() + ".pending");
    return 1;
}

EMSCRIPTEN_KEEPALIVE int emulation_host_load_state(unsigned slot) {
    if ((state != Running && state != Paused) || slot > 9 || pendingState.valid()) return 0;
    const auto path = persistentRoot / "states" / (discId + "." + std::to_string(slot) + ".zip");
    if (!fs::exists(path)) return 0;
    loadingState = true;
    pendingState = machine->LoadState(path);
    return 1;
}

EMSCRIPTEN_KEEPALIVE int Ps2StateResult() {
    if (!pendingState.valid() ||
        pendingState.wait_for(std::chrono::seconds(0)) != std::future_status::ready) return 0;
    const bool completed = pendingState.get();
    if (loadingState) {
        audio.discard();
        if (!completed && machine->GetStatus() == CVirtualMachine::PAUSED) state = Paused;
    } else {
        const auto temporary = savePath.string() + ".pending";
        if (!completed || std::rename(temporary.c_str(), savePath.c_str()) != 0) {
            std::remove(temporary.c_str());
            return -1;
        }
    }
    return completed ? 1 : -1;
}

EMSCRIPTEN_KEEPALIVE void emulation_host_shutdown() {
    if (!machine || stopping) return;
    stopping = true;
    Emulation_BrowserReleaseAll();
    machine->stop();
}

EMSCRIPTEN_KEEPALIVE int Ps2Boot(double bytes, const char* id, const char* root) {
    if (machine || !id || !root || !std::isfinite(bytes) || bytes < 17 * 2048 || bytes > Ps2Disc::MaxBytes ||
        bytes != std::floor(bytes) || std::strlen(id) != 32 || std::strspn(id, "0123456789abcdef") != 32) return 0;
    discId = id;
    discSize = static_cast<uint64>(bytes);
    const emulation_boot_options options = {EMULATION_SYSTEM_PS2, Ps2Disc::Path, nullptr, root};
    return emulation_host_boot(&options);
}

EMSCRIPTEN_KEEPALIVE void Ps2Resize(unsigned w, unsigned h) {
    if (!w || !h || w > 8192 || h > 8192) return;
    width = w;
    height = h;
    if (gs && !stopping) gs->SetPresentationParams({w, h, CGSHandler::PRESENTATION_MODE_FILL});
}

EMSCRIPTEN_KEEPALIVE int Ps2Pump() {
    emulation_audio_frame samples{};
    const int flipped = emulation_host_run_frame(nullptr, &samples);
    if (!stopping && samples.frame_count) EM_ASM({
        Module['writeSamples']?.(HEAP16.subarray($0 >> 1, ($0 >> 1) + 2 * $1), $2);
    }, samples.samples, samples.frame_count, samples.sample_rate);
    return flipped;
}

EMSCRIPTEN_KEEPALIVE int Ps2Status() { return stopping ? Stopping : state.load(); }
EMSCRIPTEN_KEEPALIVE unsigned Ps2Frames() { return frames.load(); }
EMSCRIPTEN_KEEPALIVE unsigned Ps2AudioDrops() { return audio.dropped.load(); }
EMSCRIPTEN_KEEPALIVE void Ps2Pause(int value) {
    if (machine && !stopping) machine->pause(value != 0);
}
#ifdef PS2_HEADLESS
EMSCRIPTEN_KEEPALIVE unsigned Ps2ExitMark() { return exitMark.load(); }
#endif
}
