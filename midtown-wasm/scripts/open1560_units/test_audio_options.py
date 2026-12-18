"""Isolated menu and preference checks. No platform audio, media or renderer."""

from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import audio_options, menus, settings, weather_audio
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    import audio_options, menus, settings, weather_audio
    from test_paths import ENGINE_ROOT, TEST_ROOT


CODE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "audio_options"


def body(path):
    source = (CODE / path).read_text()
    if path in audio_options.PORTS:
        source = audio_options.PORTS[path][1](source)
    return re.sub(r"^#(?:pragma once|include .*)$", "", source, flags=re.M)


class GuardTests(unittest.TestCase):
    def test_pin(self):
        with self.assertRaises(ValueError):
            audio_options.generate("unexpected")


@unittest.skipUnless((CODE / "game.asm").is_file(), "requires supplied Open1560 sources")
class AudioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.asm = (CODE / "game.asm").read_text()
        cls.cpp = audio_options.generate(cls.asm)

    def test_headers(self):
        for path, (digest, patch) in audio_options.PORTS.items():
            src = (CODE / path).read_bytes()
            self.assertEqual(sha256(src).hexdigest(), digest)
            with self.assertRaises(ValueError):
                patch(patch(src.decode()))

    def test_calls(self):
        self.assertNotIn("$", self.cpp)
        expected = set(re.findall(r"^\?(\w+)@AudioOptions@@\S+ PROC PUBLIC$", self.asm, re.M))
        expected.add("AudioOptions")
        translated = set(re.findall(r"\bAudioOptions::(\w+)\(", self.cpp))
        self.assertEqual(expected, translated - {"RefreshDevices", "Reopen"})
        for menu in ("AudioOptions", "PUAudioOptions"):
            for action in ("SetWaveVolume", "SetCDVolume", "SetBalance"):
                old = self.asm.split(f"?{action}@{menu}@@QAEXXZ PROC PUBLIC", 1)[1].split(" ENDP", 1)[0]
                new = self.cpp.split(f"void {menu}::{action}()", 1)[1].split("\n}", 1)[0]
                self.assertEqual(re.findall(r"call \?(\w+)@AudManager", old),
                                 re.findall(r"AudMgr\(\)->(\w+)", new))
        old = self.asm.split("??0AudioOptions@@QAE@H@Z PROC PUBLIC", 1)[1].split(" ENDP", 1)[0]
        self.assertEqual(re.findall(r"call \?(Add\w+)@UIMenu", old), re.findall(r"\b(Add\w+)\(", self.cpp))
        self.assertEqual(self.cpp.count("MMSTATE.HasMidtownCD"), 2)
        self.assertEqual(self.cpp.count("AudMgr()->PlayCDTrack(3, 1)"), 1)

    @unittest.skipUnless(shutil.which("c++"), "needs a C++ compiler")
    def test_controller(self):
        config = body("mmcityinfo/playercfg.h")
        strings = menus.SAVE_NAME
        base = settings.generate(self.asm)
        probe = "\n".join((
            FIXTURE, body("data7/str.h"),
            strings[strings.index("void string::Init("):strings.index("void string::DirFileExt(")],
            config[config.index("struct mmAudioCFG"):config.index("struct mmViewCFG")],
            OBSERVERS, weather_audio.PREFERENCES, body("mmui/optionsbase.h"),
            body("mmui/optionsbase.cpp").split("define_dummy_symbol(mmui_optionsbase);")[1],
            base[base.index("OptionsBase::OptionsBase("):base.index("namespace {")],
            body("mmui/audio.h"), self.cpp[len(audio_options.HEADERS):], CHECKS,
        ))
        SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as directory:
            exe = Path(directory) / "check"
            # Use single-precision arithmetic for exact UI coordinates, avoiding
            # implicit 80-bit comparisons from i386's x87 excess precision.
            subprocess.run(["c++", "-m32", "-msse2", "-mfpmath=sse", "-std=c++17", "-Wall", "-Wextra", "-Werror",
                            "-x", "c++", "-", "-o", str(exe)], check=True, input=probe, text=True,
                           cwd=directory, env=dict(os.environ, TMPDIR=directory), timeout=25)
            subprocess.run([str(exe)], cwd=directory, timeout=5, check=True)


FIXTURE = r"""
#include <cassert>
#include <cstring>
#include <deque>
#include <functional>
#include <memory>
#include <string>
using i32 = int;
using i16 = short;
using u32 = unsigned int;
using u8 = unsigned char;
using f32 = float;
using b32 = int;
template <class T> using Ptr = std::unique_ptr<T>;
struct LocString;
#define ARTS_IMPORT
#define ARTS_EXPORT
#define check_size(t, n)
#define LOC_TEXT(x) x
#define LOC_STR(x) #x
#define LOC_STRING(x) #x
const char* operator""_xconst(const char* name, size_t) { return name; }
void Displayf(const char*, const char*) {}
struct { size_t bytes = 1048576; size_t GetHeapSize() const { return bytes; } } ALLOCATOR;
"""


OBSERVERS = r"""
struct {
    f32 WaveVolume = .6f, AudBalance = .2f, CDVolume = .35f;
    i32 AudFlags = 0x223;
    i16 AudNumChannels = 16;
    char AudDeviceName[200] = "Beta";
    bool HasMidtownCD = false;
} MMSTATE;
struct mmPlayerConfig {
    mmAudioCFG Audio {};
    void GetAudio();
    void SetAudio();
    void DefaultAudio();
};
struct PUAudioOptions { void SetWaveVolume(); void SetCDVolume(); void SetBalance(); };
struct { string string74 {"Low|Medium|High"}; } labels;
auto* MenuMgr() { return &labels; }
using Callback = std::function<void()>;
struct UITextDropdown {
    std::string name, choices;
    i32* value;
    Callback cb;
    void AssignString(string options) { choices = options.get(); }
};
struct Button { i32 id; std::string name; i32* ptr; Callback cb; };
struct Slider { std::string name; f32* ptr; Callback cb; };
struct UIMenu {
    static constexpr f32 UI_LEFT_MARGIN = .05f, UI_LEFT_MARGIN2 = .15f, WIDGET_WIDTH = .3f;
    char* field_44 {};
    std::string title;
    std::deque<UITextDropdown> options;
    std::deque<Button> buttons;
    std::deque<Slider> sliders;
    i32 state = -1, focus = 0;
    UIMenu(i32) {}
    virtual ~UIMenu() = default;
    virtual void PreSetup() {}
    virtual b32 IsAnOptionMenu() { return 0; }
    void AssignName(const char* name) { title = name; }
    void SetFocusWidget(i32 value) { focus = value; }
    void SetBstate(i32 value) { state = value; }
    UITextDropdown* AddTextDropdown(i32 id, const char* name, i32* value, f32 x, f32 y, f32 w, f32 h,
                                     string list, i32 lines, i32 style, i32 size, Callback cb, char*) {
        assert(id == -1 && x == .1f && y == .1f && w == .5f && h == .5f && !style);
        assert(lines == (options.empty() ? 10 : 15) && size == (options.empty() ? 20 : 24));
        options.push_back({name, list.get(), value, cb});
        return &options.back();
    }
    void AddBMButton(i32 id, const char* name, f32 x, f32, i32 type, Callback cb, i32* value, i32, i32) {
        assert(id != -1 || (x == UI_LEFT_MARGIN2 && type == 6 && value));
        buttons.push_back({id, name, value, cb});
    }
    void AddSlider(i32 id, const char* name, f32* ptr, f32 x, f32, f32 w, f32 h, f32 min, f32 max,
                   i32 steps, i32 start, i32 size, i32 center, Callback cb) {
        assert(id == -1 && x == UI_LEFT_MARGIN && w == WIDGET_WIDTH && h == .05f);
        assert(steps == 16 && !start && size == 24 && center == (sliders.size() == 2));
        assert(min == -center && max == 1);
        sliders.push_back({name, ptr, cb});
    }
};

std::string calls;
struct MixerCTL {
    u32 selected = 200;
    void SetDeviceNum(u32 index) { selected = index; calls += 'x'; }
} mixer;
struct AudManager {
    char alpha[240] = "Alpha", beta[32] = "Beta";
    i32 count = 2, buffers = 0;
    bool hasMixer = true, wide = false, playing = false;
    i32 SteroOn = 0;
    static u32 GetStereoOnMask() { return 1; }
    static u32 GetHiResMask() { return 2; }
    static u32 GetHiSampleSizeMask() { return 4; }
    static u32 GetDSound3DMask() { return 16; }
    static u32 GetSoundFXOnMask() { return 32; }
    static u32 GetCDMusicOnMask() { return 64; }
    static u32 GetCommentaryOnMask() { return 512; }
    i32 GetNum3DHalBufs() { return buffers; }
    bool Supports16Bit() { return wide; }
    char** GetDeviceNames() {
        if (!count) return nullptr;
        auto** names = new char*[count];
        names[0] = alpha;
        if (count > 1) names[1] = beta;
        return names;
    }
    i32 GetNumDevices() { return count; }
    char* GetActiveDeviceName() { return beta; }
    MixerCTL* GetMixerPtr() { return hasMixer ? &mixer : nullptr; }
    void AssignWaveVolume(f32 v) { assert(v == MMSTATE.WaveVolume); calls += 'w'; }
    void AssignCDVolume(f32 v) { assert(v == MMSTATE.CDVolume); calls += 'm'; }
    void AssignWaveBalance(f32 v) { assert(v == MMSTATE.AudBalance); calls += 'b'; }
    void AssignCDBalance(f32 v) { assert(v == MMSTATE.AudBalance); calls += 'c'; }
    void SetNumChannels(i32 n) { assert(n == MMSTATE.AudNumChannels); calls += 'n'; }
    void Disable(i16, i16) { calls += 'd'; }
    void Enable(char* name, i16 fx, i16 music) {
        assert(name == MMSTATE.AudDeviceName && fx == (MMSTATE.AudFlags & 32));
        assert(music == (MMSTATE.AudFlags & 64)); calls += 'e';
    }
    bool CDIsPlaying() { assert(MMSTATE.HasMidtownCD); calls += '?'; return playing; }
    void PlayCDTrack(i32 track, i32 restart) {
        assert(MMSTATE.HasMidtownCD && track == 3 && restart == 1 && !playing);
        calls += 'p';
    }
} audio;
auto* AudMgr() { return &audio; }
"""


CHECKS = r"""
int main()
{
    AudioOptions menu(1);
    assert(menu.title == "Audio Options" && std::strcmp(menu.field_44, "onav_aud") == 0);
    assert(menu.options.size() == 3 && menu.buttons.size() == 6 && menu.sliders.size() == 3);
    assert(menu.options[0].choices == "Alpha|Beta" && menu.options[0].value == &menu.device_);
    assert(menu.options[1].choices == "MM_IDS_302|MM_IDS_303" && menu.options[1].value == &menu.stereo_);
    assert(menu.options[2].choices == "Low|Medium|High" && menu.options[2].value == &menu.quality_);
    assert(menu.buttons[3].ptr == &menu.effects_ && menu.buttons[4].ptr == &menu.music_);
    assert(menu.buttons[5].ptr == &menu.commentary_ && menu.focus == -1 && menu.state == 0);
    assert(menu.device_ == 1 && menu.GetCurrentDeviceName() == audio.beta && mixer.selected == 1);
    assert(menu.FindDevice(nullptr) == -1 && menu.FindDevice(audio.alpha) == 0);
    assert(menu.stereo_ == 1 && menu.quality_ == 2 && menu.effects_ && !menu.music_ && menu.commentary_);
    menu.PreSetup();

    calls.clear();
    for (auto& slider : menu.sliders)
    {
        *slider.ptr = .125f;
        slider.cb();
    }
    PUAudioOptions popup;
    popup.SetWaveVolume();
    popup.SetCDVolume();
    popup.SetBalance();
    assert(calls == "wmbcwmbc");
    menu.quality_ = 2;
    menu.options[2].cb();
    assert(MMSTATE.AudNumChannels == 32 && MMSTATE.AudFlags == 0x223);
    menu.ResetSoundQuality();
    assert(menu.quality_ == 2);
    audio.wide = true;
    menu.SetQuality();
    assert(MMSTATE.AudFlags == 0x227);
    menu.quality_ = 0;
    menu.SetQuality();
    assert(MMSTATE.AudFlags == 0x221 && MMSTATE.AudNumChannels == 8);
    menu.quality_ = -1;
    menu.SetQuality();
    assert(MMSTATE.AudFlags == 0x221 && MMSTATE.AudNumChannels == 8);
    menu.stereo_ = 2;
    menu.SetStereoFX();
    assert(MMSTATE.AudFlags == 0x231 && audio.SteroOn);
    menu.stereo_ = 0;
    menu.SetStereoFX();
    assert(MMSTATE.AudFlags == 0x220 && !audio.SteroOn);
    menu.device_ = 0;
    menu.music_ = 1;
    calls.clear();
    menu.buttons[0].cb();
    assert(calls == "wbcde" "x" && mixer.selected == 1 && menu.device_ == 1);
    assert(MMSTATE.AudFlags == 0x223 && MMSTATE.WaveVolume == .6f && MMSTATE.AudBalance == .2f);
    assert(MMSTATE.CDVolume == .35f && menu.quality_ == 1 && menu.stereo_ == 1 && !menu.music_);

    calls.clear();
    menu.buttons[1].cb();
    assert(calls == "nx" && MMSTATE.AudNumChannels == 16);
    menu.music_ = 1;
    calls.clear();
    menu.DoneAction();
    assert(calls == "denx" && MMSTATE.AudFlags == 0x263);
    for (bool alreadyPlaying : {false, true})
    {
        MMSTATE.HasMidtownCD = true;
        audio.playing = alreadyPlaying;
        menu.music_ = 0;
        menu.DoneAction();
        calls.clear();
        menu.music_ = 1;
        menu.DoneAction();
        assert(calls == (alreadyPlaying ? "dem?nx" : "dem?pnx"));
    }

    MMSTATE.HasMidtownCD = false;
    for (int bytes : {47, 48, 63, 64, 1048576})
    {
        ALLOCATOR.bytes = bytes;
        const i32 quality = bytes < 48 ? 0 : bytes < 64 ? 1 : 2;
        menu.ResetDefaultAction();
        assert(menu.quality_ == quality && MMSTATE.AudNumChannels == (8 << quality));
        assert(MMSTATE.AudFlags == (quality == 2 ? 0x267 : quality == 1 ? 0x263 : 0x261));
        assert(MMSTATE.CDVolume == .737f && MMSTATE.WaveVolume == 1 && MMSTATE.AudBalance == 0);
        for (char c : menu.Config.Audio.DeviceName) assert(!c);
    }

    std::strcpy(MMSTATE.AudDeviceName, "Unknown");
    audio.hasMixer = false;
    for (int count : {8, 15, 16})
    {
        audio.buffers = count;
        AudioOptions alternate(2);
        assert(alternate.device_ == 1);
        assert(alternate.options[1].choices == (count < 16 ? "MM_IDS_302|MM_IDS_303|MM_IDS_304"
                                                            : "MM_IDS_302|MM_IDS_303|MM_IDS_305"));
        alternate.PreSetup();
        alternate.CancelAction();
        assert(std::strcmp(MMSTATE.AudDeviceName, "Beta") == 0);
        std::strcpy(MMSTATE.AudDeviceName, "Unknown");
    }

    std::memset(audio.alpha, 'a', sizeof(audio.alpha)-1);
    audio.count = 1;
    menu.device_ = 0;
    calls.clear();
    menu.DoneAction();
    assert(calls == "den" && menu.device_count_ == 1 && !menu.device_);
    assert(menu.options.front().choices.size() == 239 && std::strlen(MMSTATE.AudDeviceName) == 199);
    menu.SetDevice(3);
    assert(calls == "den");
    audio.count = 0;
    AudioOptions empty(3);
    assert(!empty.GetCurrentDeviceName() && empty.FindDevice(audio.alpha) == -1);
    empty.SetDevice(0);
    empty.DoneAction();
    assert(calls == "denn");
}
"""


if __name__ == "__main__":
    unittest.main()
