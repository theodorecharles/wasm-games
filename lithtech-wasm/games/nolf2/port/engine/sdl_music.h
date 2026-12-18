#pragma once
// NOLF2 DirectMusic uses RIFF wave tracks. Read the original score, timings
// and WAV references in place. Only the game thread reads or decodes assets.
#include "sdl_sound_codec.h"
#include <string>
#include <sstream>
#include <map>
#include <cctype>

namespace NolfAudio {
using Bytes = std::vector<unsigned char>;
using MusicReader = bool (*)(const std::string &, Bytes &);
inline std::string upper(std::string text) {
    for (char &c : text)
        c = char(std::toupper(static_cast<unsigned char>(c)));
    return text;
}
inline bool musicFile(const std::string &name, const char *ext) {
    return name.size() > 4 && name.size() < 128 && name.find_first_of("/\\:") == std::string::npos &&
           upper(name.substr(name.size() - 4)) == ext;
}
inline float musicGain(long db) {
    return db <= -10000 ? 0.f : float(std::pow(10., std::min(0L, db) / 2000.));
}
enum Timing { Immediate = 2, Beat, Measure, Grid, SegmentEnd, Marker };
inline int timing(const std::string &text) {
    std::string name = upper(text);
    if (name.compare(0, 4, "NEXT") == 0)
        name.erase(0, 4);
    if (name == "BEAT")
        return Beat;
    if (name == "MEASURE")
        return Measure;
    if (name == "GRID")
        return Grid;
    if (name == "SEGMENT")
        return SegmentEnd;
    if (name == "MARKER")
        return Marker;
    if (name == "IMMEDIATE" || name == "IMMEDIATELY" || name == "IMMEDIATLY")
        return Immediate;
    return name == "DEFAULT" ? 1 : 0;
}
struct WaveEvent {
    std::string filename;
    int start = 0, offset = 0, duration = 0, volume = 0;
};
struct ScoreSegment {
    unsigned ticks = 0, beats = 4, grids = 4;
    double tempo = 120.;
    std::vector<WaveEvent> events;
    bool parse(const Bytes &data) {
        *this = ScoreSegment();
        if (data.size() < 12 || data.size() > 1024 * 1024 || memcmp(data.data(), "RIFF", 4) ||
            memcmp(data.data() + 8, "DMSG", 4) || U32(data.data() + 4) != data.size() - 8)
            return false;
        return chunks(data, 12, data.size(), 0) && ticks > 0 && tempo >= 20 && tempo <= 500;
    }
    bool chunks(const Bytes &data, size_t pos, size_t end, unsigned depth) {
        if (depth > 16)
            return false;
        while (pos < end) {
            if (end - pos < 8)
                return false;
            const auto *id = &data[pos];
            const auto *body = id + 8;
            size_t size = U32(id + 4);
            pos += 8;
            if (size > end - pos)
                return false;
            if (!memcmp(id, "LIST", 4) || !memcmp(id, "RIFF", 4)) {
                if (size < 4 || !chunks(data, pos + 4, pos + size, depth + 1))
                    return false;
            } else if (!memcmp(id, "segh", 4) && size >= 8)
                ticks = U32(body + 4);
            else if (!memcmp(id, "tetr", 4) && size >= 20)
                memcpy(&tempo, body + 12, 8);
            else if (!memcmp(id, "tims", 4) && size >= 12) {
                beats = std::max(1U, unsigned(body[8]));
                grids = std::max(1U, unsigned(U16(body + 10)));
            } else if (!memcmp(id, "waih", 4)) {
                if (size < 48 || events.size() >= 64)
                    return false;
                WaveEvent event;
                event.volume = int32_t(U32(body));
                event.start = int32_t(U32(body + 16));
                event.offset = int32_t(U32(body + 24));
                event.duration = int32_t(U32(body + 40));
                events.push_back(event);
            } else if (!memcmp(id, "file", 4) && !events.empty()) {
                if (size > 256 || size % 2)
                    return false;
                std::string name;
                for (size_t i = 0; i < size && body[i]; i += 2) {
                    if (body[i + 1])
                        return false;
                    name.push_back(char(body[i]));
                }
                if (musicFile(name, ".WAV"))
                    events.back().filename = name;
            }
            pos += size + (size & 1);
        }
        return pos == end;
    }
};
struct Intensity {
    int repeat = 0, next = 0;
    std::vector<std::string> segments;
};
struct Transition {
    int when = Measure;
    std::string segment;
};
struct Score {
    int initial = 1, volume = 0, offset = 0, count = 0;
    std::map<int, Intensity> levels;
    std::map<std::pair<int, int>, Transition> transitions;
    bool parse(const Bytes &data) {
        *this = Score();
        if (data.empty() || data.size() > 256 * 1024)
            return false;
        std::istringstream input(std::string(data.begin(), data.end()));
        std::string line;
        while (std::getline(input, line)) {
            size_t comment = line.find_first_of(";/#");
            if (comment != std::string::npos)
                line.resize(comment);
            std::replace(line.begin(), line.end(), ',', ' ');
            std::istringstream fields(line);
            std::string key;
            if (!(fields >> key))
                continue;
            key = upper(key);
            if (key == "INITIALINTENSITY")
                fields >> initial;
            else if (key == "NUMINTENSITIES")
                fields >> count;
            else if (key == "INITIALVOLUME")
                fields >> volume;
            else if (key == "VOLUMEOFFSET")
                fields >> offset;
            else if (key == "INTENSITY") {
                int id;
                Intensity level;
                std::string name;
                if (!(fields >> id >> level.repeat >> level.next) || id < 1 || id > 512)
                    return false;
                while (fields >> name) {
                    if (!musicFile(name, ".SGT"))
                        return false;
                    level.segments.push_back(name);
                }
                if (level.segments.empty())
                    return false;
                levels[id] = level;
            } else if (key == "TRANSITION") {
                int from, to;
                std::string when, mode;
                if (!(fields >> from >> to >> when >> mode))
                    continue;
                Transition transition;
                transition.when = timing(when);
                fields >> transition.segment;
                if (!transition.segment.empty() && !musicFile(transition.segment, ".SGT"))
                    return false;
                transitions[{from, to}] = transition;
            }
        }
        return count > 0 && count <= 512 && levels.count(initial);
    }
};

// Store one current segment, one predecoded successor and one natural tail.
// Scores use 768 ticks per quarter note. The SDL callback advances cursors
// only, without allocations, decoding, REZ I/O or calls into the game.
struct MusicClip {
    PCM pcm;
    size_t length = 0;
    double beat = 0, position = 0;
    unsigned beats = 4, grids = 4;
    int intensity = 0, repeat = 0;
    size_t ordinal = 0;
    bool transition = false;
    bool load(const std::string &directory, const std::string &name, MusicReader read) {
        if (!read || !musicFile(name, ".SGT"))
            return false;
        Bytes buffer;
        ScoreSegment score;
        if (!read(directory + name, buffer) || !score.parse(buffer))
            return false;
        pcm.rate = 44100;
        pcm.channels = 2;
        beat = 60. * pcm.rate / score.tempo;
        beats = score.beats;
        grids = score.grids;
        const double framesPerTick = beat / 768.;
        // India's long exploration sequence spans 288 beats at 172 BPM.
        const size_t limit = pcm.rate * 120;
        double body = framesPerTick * score.ticks;
        if (body < 1 || body > limit)
            return false;
        length = size_t(body + .5);
        pcm.values.assign(length * 2, 0.f);
        for (const auto &event : score.events) {
            PCM sample;
            if (event.filename.empty())
                return false;
            if (!read(directory + event.filename, buffer)) {
                // Two low quality transition cues reference only the full
                // quality samples. Resolve the same filename in that score.
                if (directory.size() < 5)
                    return false;
                const std::string suffix = upper(directory.substr(directory.size() - 5));
                if ((suffix != "\\LOW\\" && suffix != "/LOW/") ||
                    !read(directory.substr(0, directory.size() - 4) + event.filename, buffer))
                    return false;
            }
            if (!Decode(buffer.data(), buffer.size(), sample))
                return false;
            double start = event.start * framesPerTick;
            if (start >= length || start < -double(limit))
                continue;
            const size_t first = size_t(std::max(0., start) + .5);
            double src =
                (std::max(0., -start) + std::max(0, event.offset) * framesPerTick) * sample.rate / pcm.rate;
            if (src >= sample.frames())
                continue;
            double step = double(sample.rate) / pcm.rate;
            double span = (sample.frames() - src) / step;
            if (event.duration > 0)
                span = std::min(span, event.duration * framesPerTick);
            if (span > limit - first)
                return false;
            const size_t n = size_t(std::ceil(span));
            if (first + n > pcm.frames())
                pcm.values.resize((first + n) * 2, 0.f);
            float gain = musicGain(event.volume);
            Mix(sample, src, step, false, 0, 0, gain, gain, pcm.values.data() + first * 2, n);
        }
        return true;
    }
    size_t boundary(int when) const {
        if (when == Immediate)
            return size_t(position);
        double unit = when == Beat ? beat : when == Measure ? beat * beats : when == Grid ? beat / grids : 0.;
        return unit > 0 ? std::min(length, size_t((std::floor(position / unit) + 1) * unit + .5)) : length;
    }
};
struct Player {
    Score score;
    MusicReader read = nullptr;
    std::string directory;
    MusicClip slots[3];
    int current = -1, next = -1, tail = -1, requested = 0;
    size_t end = 0;
    float gain = 1;
    bool paused = false, playing = false, loadFailed = false;
    bool init(const std::string &dir, const std::string &control, MusicReader reader) {
        *this = Player();
        if (!reader || dir.empty() || dir.size() > 160 || dir.find("..") != std::string::npos ||
            !musicFile(control, ".TXT"))
            return false;
        directory = dir;
        if (directory.back() != '\\' && directory.back() != '/')
            directory += '\\';
        Bytes data;
        read = reader;
        if (!read(directory + control, data) || !score.parse(data))
            return false;
        volume(score.volume);
        return true;
    }
    void stop() {
        playing = paused = loadFailed = false;
        current = next = tail = -1;
        requested = 0;
    }
    void volume(long level) { gain = musicGain(std::max(-10000L, std::min(0L, level)) + score.offset); }
    int intensity() const { return current < 0 ? 0 : slots[current].intensity; }
    int freeSlot() const {
        for (int i = 0; i < 3; ++i)
            if (i != current && i != tail)
                return i;
        return -1;
    }
    bool prepare(int id, size_t ordinal, int repeat, const std::string &bridge = "") {
        auto it = score.levels.find(id);
        if (it == score.levels.end() || ordinal >= it->second.segments.size())
            return false;
        const int dest = freeSlot();
        if (dest < 0)
            return false;
        MusicClip clip;
        const auto &file = bridge.empty() ? it->second.segments[ordinal] : bridge;
        if (!clip.load(directory, file, read))
            return false;
        clip.intensity = id;
        clip.ordinal = ordinal;
        clip.repeat = repeat;
        clip.transition = !bridge.empty();
        slots[dest] = std::move(clip);
        next = dest;
        return true;
    }
    void advance() {
        tail = current >= 0 && end == slots[current].length &&
                       slots[current].position < slots[current].pcm.frames()
                   ? current
                   : -1;
        current = next;
        next = -1;
        requested = 0;
        end = current < 0 ? 0 : slots[current].length;
    }
    bool change(int id, int when) {
        if (!score.levels.count(id))
            return false;
        if (current >= 0 && intensity() == id && !loadFailed) {
            if (requested) {
                next = -1;
                requested = 0;
                end = slots[current].length;
            }
            return true;
        }
        if (requested == id && when != Immediate)
            return true;
        auto it = score.transitions.find({intensity(), id});
        if (when < Immediate)
            when = it == score.transitions.end() ? Measure : it->second.when;
        const std::string bridge = it == score.transitions.end() ? "" : it->second.segment;
        if (!prepare(id, 0, 0, bridge) && (bridge.empty() || !prepare(id, 0, 0)))
            return false;
        if (current < 0 || when == Immediate) {
            end = 0;
            advance();
        } else {
            end = slots[current].boundary(when);
            requested = id;
        }
        playing = true;
        loadFailed = false;
        return true;
    }
    bool update() {
        if (!playing || paused || current < 0 || next >= 0 || loadFailed)
            return true;
        const auto &clip = slots[current];
        const auto &level = score.levels.at(clip.intensity);
        int id = clip.intensity, repeat = clip.repeat;
        size_t ordinal = clip.ordinal;
        if (!clip.transition && ++ordinal >= level.segments.size()) {
            ordinal = 0;
            if (level.repeat < 0 || repeat < level.repeat)
                ++repeat;
            else {
                id = level.next;
                repeat = 0;
            }
        }
        if (!id)
            return true;
        loadFailed = !prepare(id, ordinal, repeat);
        return !loadFailed;
    }
    void mix(float *out, size_t count, unsigned rate) {
        if (!playing || paused || !rate)
            return;
        const double step = 44100. / rate;
        while (count) {
            size_t n = count;
            if (current >= 0) {
                auto &clip = slots[current];
                if (clip.position >= end) {
                    advance();
                    continue;
                }
                n = std::min(n, size_t(std::ceil((end - clip.position) / step)));
                Mix(clip.pcm, clip.position, step, false, 0, 0, gain, gain, out, n);
            }
            if (tail >= 0) {
                auto &clip = slots[tail];
                if (!Mix(clip.pcm, clip.position, step, false, 0, 0, gain, gain, out, n))
                    tail = -1;
            }
            out += n * 2;
            count -= n;
        }
    }
};
static Player music;
} // namespace NolfAudio
