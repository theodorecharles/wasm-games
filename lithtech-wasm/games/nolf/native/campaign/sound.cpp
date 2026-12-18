#include "sound.h"
#include "../lith_rez.h"
#include <algorithm>
#include <cctype>
#include <climits>
#include <cstdio>
#include <cstring>
#include <utility>

// Share the project's pinned codecs. Keep their implementations private to
// this translation unit so another engine can provide its own configuration.
#define DR_MP3_NO_STDIO
#define DR_MP3_NO_SIMD
#define DRMP3_API static inline
#define DR_MP3_IMPLEMENTATION
#include "../../../nolf2/port/third_party/dr_libs/dr_mp3.h"
#define DR_WAV_NO_STDIO
#define DRWAV_PRIVATE static
#define DRWAV_API static inline
#define DR_WAV_IMPLEMENTATION
#include "../../../nolf2/port/third_party/dr_libs/dr_wav.h"

namespace nolf {
namespace {
constexpr uint16_t pcm = 1, ima = 17, mpeg = 85;

uint16_t u16(const uint8_t *p) { return uint16_t(p[0] | (p[1] << 8)); }
uint32_t u32(const uint8_t *p) { return u16(p) | (uint32_t(u16(p + 2)) << 16); }

// LithRez::read materializes the entire item. Open an independent cursor on
// the selected archive instead, including when mounted through the range FS.
struct Slice {
    std::unique_ptr<FILE, int (*)(FILE *)> file{nullptr, std::fclose};
    uint32_t base = 0, size = 0, pos = 0;
    bool error = false;

    bool seek(int64_t next) {
        if (next < 0 || next > size)
            return false;
        if (std::fseek(file.get(), long(base + next), SEEK_SET)) {
            error = true;
            return false;
        }
        pos = uint32_t(next);
        return true;
    }

    bool open(const LithRez::Item &item) {
        const uint64_t end = uint64_t(item.pos) + item.size;
        if (item.size < 12 || end > LONG_MAX || end > UINT32_MAX)
            return false;
        file.reset(std::fopen(item.archive.c_str(), "rb"));
        if (!file || std::fseek(file.get(), 0, SEEK_END) || std::ftell(file.get()) < long(end))
            return false;
        base = item.pos;
        size = item.size;
        return seek(0);
    }

    size_t read(void *dst, size_t bytes) {
        bytes = std::min<size_t>(bytes, size - pos);
        if (!bytes || error)
            return 0;
        const size_t got = std::fread(dst, 1, bytes, file.get());
        pos += uint32_t(got);
        error = got != bytes;
        return got;
    }

    static size_t onRead(void *user, void *dst, size_t bytes) {
        return static_cast<Slice *>(user)->read(dst, bytes);
    }
    static drwav_bool32 wavSeek(void *user, int offset, drwav_seek_origin from) {
        auto &s = *static_cast<Slice *>(user);
        return s.seek(int64_t(offset) + (from == DRWAV_SEEK_SET   ? 0
                                         : from == DRWAV_SEEK_CUR ? s.pos
                                                                  : s.size));
    }
    static drmp3_bool32 mp3Seek(void *user, int offset, drmp3_seek_origin from) {
        auto &s = *static_cast<Slice *>(user);
        return s.seek(int64_t(offset) + (from == DRMP3_SEEK_SET   ? 0
                                         : from == DRMP3_SEEK_CUR ? s.pos
                                                                  : s.size));
    }
};

struct Wave {
    unsigned format = 0, channels = 0, rate = 0, align = 0;
    uint32_t fact = 0;

    // NOLF wraps MPEG Layer III in RIFF with bitsPerSample set to zero.
    // Locate its payload before choosing the decoder. Other formats retain
    // the header, but no decoder can consume trailing LIST/cue metadata.
    bool parse(Slice &s) {
        uint8_t b[16];
        if (s.read(b, 12) != 12 || std::memcmp(b, "RIFF", 4) || std::memcmp(b + 8, "WAVE", 4) ||
            u32(b + 4) != s.size - 8)
            return false;
        for (unsigned i = 0; i < 128 && s.read(b, 8) == 8; ++i) {
            const uint32_t len = u32(b + 4);
            if (len > s.size - s.pos)
                return false;
            const uint32_t end = s.pos + len;
            if (!std::memcmp(b, "fmt ", 4)) {
                if (format || len < 16 || s.read(b, 16) != 16)
                    return false;
                format = u16(b);
                channels = u16(b + 2);
                rate = u32(b + 4);
                align = u16(b + 12);
                const unsigned bits = u16(b + 14);
                if (!channels || channels > 2 || !rate || rate > 192000 || !align)
                    return false;
                if (format == pcm) {
                    if ((bits != 8 && bits != 16) || align != channels * bits / 8)
                        return false;
                } else if (format == ima) {
                    if (bits != 4 || align <= channels * 4 || align % (4 * channels))
                        return false;
                } else if (format != mpeg) {
                    return false;
                }
            } else if (!std::memcmp(b, "fact", 4)) {
                if (len < 4 || s.read(b, 4) != 4)
                    return false;
                fact = u32(b);
            } else if (!std::memcmp(b, "data", 4)) {
                if (!format || !len || (format == pcm && len % align) ||
                    (format == ima && len % (4 * channels)))
                    return false;
                if (format == mpeg) {
                    s.base += s.pos;
                    s.size = len;
                    s.pos = 0;
                    return true;
                }
                s.size = end;
                return s.seek(0);
            }
            if (!s.seek(int64_t(end) + (len & 1)))
                return false;
        }
        return false;
    }
};
} // namespace

struct Sound::Stream {
    Slice file;
    Wave info;
    drwav wave{};
    std::unique_ptr<drmp3> mp3;
    uint64_t position = 0, length = 0;
    bool ready = false, done = false, error = false;

    ~Stream() {
        if (ready) {
            if (mp3)
                drmp3_uninit(mp3.get());
            else
                drwav_uninit(&wave);
        }
    }

    bool open(const LithRez::Item &item) {
        if (!file.open(item) || !info.parse(file))
            return false;
        if (info.format == mpeg) {
            length = info.fact; // Optional. Avoid scanning the bitstream for duration.
            mp3 = std::make_unique<drmp3>();
            ready = drmp3_init(mp3.get(), Slice::onRead, Slice::mp3Seek, nullptr, nullptr, &file, nullptr);
            return ready && !file.error && mp3->channels == info.channels && mp3->sampleRate == info.rate;
        }

        ready = drwav_init_ex(&wave, Slice::onRead, Slice::wavSeek, nullptr, nullptr, &file, nullptr,
                              DRWAV_SEQUENTIAL, nullptr);
        if (!ready || file.error || wave.channels != info.channels || wave.sampleRate != info.rate ||
            wave.translatedFormatTag != info.format || !wave.totalPCMFrameCount)
            return false;
        // The IMA final block often includes padding. dr_wav derives its
        // capacity from the block headers, while fact gives the authored end.
        length = info.format == ima && info.fact ? info.fact : wave.totalPCMFrameCount;
        return length <= wave.totalPCMFrameCount;
    }
};

Sound::Sound() = default;
Sound::~Sound() = default;
Sound::Sound(Sound &&) noexcept = default;
Sound &Sound::operator=(Sound &&) noexcept = default;

bool Sound::load(const LithRez &archives, const std::string &asset) {
    close();
    if (asset.empty() || asset.size() > 1024 || asset.find('\0') != std::string::npos)
        return false;
    std::string path = asset;
    if (path.size() >= 4) {
        auto ext = path.substr(path.size() - 4);
        for (char &c : ext)
            c = char(std::tolower(static_cast<unsigned char>(c)));
        if (ext == ".wav")
            path.resize(path.size() - 4);
    }
    const auto *item = archives.find(path.c_str(), "WAV");
    if (!item)
        return false;
    auto next = std::make_unique<Stream>();
    if (!next->open(*item))
        return false;
    stream = std::move(next);
    return true;
}

bool Sound::loadTransmission(const LithRez &archives, uint32_t soundId) {
    // MID_PLAYER_TRANSMISSION and CGameSoundMgr::GetSoundFilenameFromId.
    // The shipped Attributes/ClientSnd.txt sets Paths.Dialogue to Voice/.
    if (!soundId)
        return load(archives, "Interface/Snd/chat.wav");
    if (soundId < 1000) {
        close();
        return false;
    }
    return load(archives, "Voice/" + std::to_string(soundId) + ".wav");
}

unsigned Sound::channels() const { return stream ? stream->info.channels : 0; }
unsigned Sound::sampleRate() const { return stream ? stream->info.rate : 0; }

size_t Sound::read(int16_t *out, size_t frames) {
    if (!stream || stream->done || !out || !frames || frames > SIZE_MAX / channels() / sizeof(*out))
        return 0;
    auto &s = *stream;
    if (s.length)
        frames = size_t(std::min<uint64_t>(frames, s.length - s.position));
    const size_t got = s.mp3 ? drmp3_read_pcm_frames_s16(s.mp3.get(), frames, out)
                             : drwav_read_pcm_frames_s16(&s.wave, frames, out);
    s.position += got;
    s.error = s.file.error || (s.length && got < frames);
    s.done = (s.length && s.position == s.length) || got < frames || s.error;
    return got;
}

bool Sound::rewind() {
    if (!stream || stream->error)
        return false;
    auto &s = *stream;
    const bool ok = s.mp3 ? drmp3_seek_to_pcm_frame(s.mp3.get(), 0) : drwav_seek_to_pcm_frame(&s.wave, 0);
    s.position = 0;
    s.error = !ok || s.file.error;
    s.done = s.error;
    return !s.error;
}
bool Sound::eof() const { return !stream || stream->done; }
bool Sound::failed() const { return stream && stream->error; }
void Sound::close() { stream.reset(); }
} // namespace nolf
