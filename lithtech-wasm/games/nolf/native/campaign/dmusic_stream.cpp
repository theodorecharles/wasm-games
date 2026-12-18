#include "dmusic_stream.h"
#include "dls_bank.h"
#include "dmusic_schedule.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <limits>
#include <map>
#include <utility>
#include <vector>

namespace nolf {
namespace {
// All supplied score controls request these values.
constexpr unsigned rate = 22050;
constexpr unsigned polyphony = 48;
constexpr std::size_t maxBanks = 32, maxSamples = 6 * 1024 * 1024, maxEvents = 131072;
constexpr double maxSeconds = 1800;
constexpr double pi = 3.14159265358979323846;

struct Event {
    const DlsRegion *region;
    const DlsBank *bank;
    unsigned start, end;
    int key, velocity, channel;
    double volume, pan;
};

unsigned frame(double time) {
    return static_cast<unsigned>(std::round(time * rate));
}

// Several routes may target the same parameter. Bound their sum to signed
// 16.16 range before exponentiation, even for malformed connection blocks.
double bounded(double value) {
    return std::clamp(value, -32768.0, 32767.0);
}

// ART1 timecents apply to envelope time, including key and velocity offsets.
// A missing time is instantaneous. Mod-wheel routes need a controller track
// and do not contribute while that controller is zero.
double timeFrames(const DlsRegion &r, std::uint16_t destination, const Event &note) {
    double value = r.parameter(destination, -32768);
    if (value <= -32768) return 0;
    for (const auto &c : r.connections) {
        if (c.destination != destination || c.control || c.transform) continue;
        if (c.source == 2) value += note.velocity / 127.0 * (c.scale / 65536.0);
        if (c.source == 3) value += note.key / 127.0 * (c.scale / 65536.0);
    }
    return rate * std::exp2(bounded(value) / 1200.0);
}

struct Envelope {
    double attack = 0, decay = 0, sustain = 1, release = 0;
    double releaseLevel = 0;

    // EG1 is a gain envelope with linear attack and attenuation in decibels.
    // EG2 is a unipolar modulation envelope. The authored sustain is in 0.1%.
    double held(double age, bool gain) const {
        if (age < attack) return age / attack;
        const double level = decay ? std::max(sustain, 1 - (age - attack) / decay) : sustain;
        if (!gain || level == 1 || level == 0) return level;
        return std::pow(10.0, (level - 1) * 4.8);
    }

    void init(const Event &e, bool gain) {
        attack = timeFrames(*e.region, gain ? 0x206 : 0x30a, e);
        decay = timeFrames(*e.region, gain ? 0x207 : 0x30b, e);
        release = timeFrames(*e.region, gain ? 0x209 : 0x30d, e);
        sustain = std::clamp(e.region->parameter(gain ? 0x20a : 0x30e, 1000) / 1000, 0.0, 1.0);
        releaseLevel = held(e.end - e.start, gain);
    }

    double value(const Event &e, unsigned now, bool gain) const {
        if (now < e.end) return held(now - e.start, gain);
        const double elapsed = now - e.end;
        if (elapsed >= release) return 0;
        const double progress = elapsed / release;
        return releaseLevel * (gain ? std::pow(10.0, -4.8 * progress) : 1 - progress);
    }
};

struct Voice {
    const Event *note = nullptr;
    double position = 0, step = 0, left = 0, right = 0;
    Envelope volume, pitch;
    double vibrato = 0, tremolo = 0, pitchDepth = 0, lfoStep = 0, delay = 0;

    void start(const Event &e) {
        *this = Voice{};
        note = &e;
        const auto &r = *e.region;
        volume.init(e, true);
        step = r.step(e.key, rate);
        // The supplied velocity-to-gain route uses the DLS concave transform
        // at -96 dB, equivalent to squared normalized velocity.
        const double velocity = e.velocity / 127.0;
        const double gain = r.gain() * e.volume * velocity * velocity;
        const double pan = std::clamp(e.pan + r.parameter(4) / 500, -1.0, 1.0);
        left = gain * std::sqrt((1 - pan) * 0.5);
        right = gain * std::sqrt((1 + pan) * 0.5);
        for (const auto &c : r.connections) {
            if (c.control || c.transform) continue;
            if (c.source == 1 && c.destination == 1) tremolo += c.scale / 65536.0;
            if (c.source == 1 && c.destination == 3) vibrato += c.scale / 65536.0;
            if (c.source == 5 && c.destination == 3) pitchDepth += c.scale / 65536.0;
        }
        tremolo = bounded(tremolo);
        if (pitchDepth) pitch.init(e, false);
        if (vibrato || tremolo) {
            const double cents = r.parameter(0x104, -32768);
            if (cents > -32768)
                lfoStep = 2 * pi * 440.0 * std::exp2((cents - 6900) / 1200) / rate;
            delay = timeFrames(r, 0x105, e);
        }
    }

    void mix(unsigned now, double &l, double &r) {
        const Event &e = *note;
        const DlsRegion &region = *e.region;
        if (now >= e.end && now - e.end >= volume.release) {
            note = nullptr;
            return;
        }
        const double age = now - e.start;
        const double lfo = lfoStep && age >= delay ? std::sin((age - delay) * lfoStep) : 0;
        double gain = volume.value(e, now, true);
        if (tremolo && lfo) gain *= std::pow(10.0, tremolo * lfo / 200.0);
        const double cents = vibrato * lfo + (pitchDepth ? pitchDepth * pitch.value(e, now, false) : 0);
        const unsigned limit = region.loopLength ? region.loopStart + region.loopLength : region.frames;
        const unsigned i = static_cast<unsigned>(position);
        const unsigned j = i + 1 < limit ? i + 1 : (region.loopLength ? region.loopStart : i);
        const double a = region.samples[i], b = region.samples[j];
        const double sample = (a + (b - a) * (position - i)) * gain;
        l += left * sample;
        r += right * sample;

        position += cents ? step * std::exp2(bounded(cents) / 1200) : step;
        if (position >= limit) {
            if (!region.loopLength) note = nullptr;
            else position = region.loopStart + std::fmod(position - region.loopStart, region.loopLength);
        }
    }
};

void writeStereo(std::int16_t *out, double left, double right) {
    // Overlapping voices can exceed signed PCM range. Apply a smooth knee
    // near full scale to both channels together to preserve stereo balance.
    constexpr double knee = 28672, range = 4094;
    const double peak = std::max(std::abs(left), std::abs(right));
    if (peak > knee) {
        const double over = peak - knee;
        const double gain = (knee + range * over / (range + over)) / peak;
        left *= gain;
        right *= gain;
    }
    out[0] = static_cast<std::int16_t>(std::round(left));
    out[1] = static_cast<std::int16_t>(std::round(right));
}
} // namespace

struct DMusicStream::State {
    // Map nodes keep bank addresses stable while individual notes are bound.
    std::map<std::string, DlsBank> banks;
    std::vector<Event> events;
    std::array<Voice, polyphony> voices{};
    std::size_t skipped = 0, next = 0, choices = 0;
    unsigned length = 0, cursor = 0;

    bool prepare(const LithRez &archives, const DMusicSchedule &schedule) {
        if (!(schedule.duration() > 0 && schedule.duration() <= maxSeconds) ||
            schedule.notes().size() > maxEvents) return false;
        length = frame(schedule.duration());
        if (!length) return false;
        skipped = schedule.skippedNotes();
        choices = schedule.patternChoices();
        events.reserve(schedule.notes().size());
        std::size_t samples = 0;
        for (const auto &n : schedule.notes()) {
            if (!(n.start >= 0 && n.start <= schedule.duration() && n.duration > 0 &&
                  n.duration <= maxSeconds && n.volume >= 0 && n.volume <= 1 &&
                  n.pan >= -1 && n.pan <= 1) || n.key < 0 || n.key > 127 ||
                n.velocity < 1 || n.velocity > 127 || n.channel < 0 || n.bank.size() > 1024) return false;
            const unsigned start = frame(n.start);
            const unsigned end = std::min(length, frame(n.start + n.duration));
            if (start >= end) continue;

            auto [it, inserted] = banks.try_emplace(n.bank);
            DlsBank &bank = it->second;
            if (inserted) {
                if (banks.size() > maxBanks) return false;
                // Cache a missing bank as empty. Never substitute a patch from
                // a similarly named collection or drop the drum flag.
                bank.load(archives, n.bank);
                samples += bank.sampleCount();
                if (samples > maxSamples) return false;
            }
            const auto *region = bank.find(n.patch, n.key, n.velocity);
            if (!region) {
                if (skipped == std::numeric_limits<std::size_t>::max()) return false;
                ++skipped;
                continue;
            }
            events.push_back({region, &bank, start, end, n.key, n.velocity, n.channel, n.volume, n.pan});
        }
        if (events.empty() && skipped) return false;
        std::stable_sort(events.begin(), events.end(),
            [](const Event &a, const Event &b) { return a.start < b.start; });
        return true;
    }

    void trigger(const Event &e) {
        Voice *free = nullptr, *earliest = nullptr;
        for (auto &v : voices) {
            const Event *prev = v.note;
            if (prev && prev->channel == e.channel && prev->bank == e.bank &&
                prev->region->patch == e.region->patch && e.region->keyGroup &&
                e.region->keyGroup == prev->region->keyGroup &&
                (e.region != prev->region || !(e.region->options & 1))) v.note = nullptr;
            if (!v.note) {
                if (!free) free = &v;
            } else if (!earliest || prev->end < earliest->note->end) {
                earliest = &v;
            }
        }
        // If all 48 voices are occupied, reuse the earliest note-off first.
        (free ? free : earliest)->start(e);
    }

    void render(std::int16_t *out, unsigned frames) {
        while (frames--) {
            while (next < events.size() && events[next].start == cursor) trigger(events[next++]);
            double left = 0, right = 0;
            for (auto &voice : voices)
                if (voice.note) voice.mix(cursor, left, right);
            writeStereo(out, left, right);
            out += 2;
            ++cursor;
        }
    }
};

DMusicStream::DMusicStream() = default;
DMusicStream::~DMusicStream() = default;
DMusicStream::DMusicStream(DMusicStream &&) noexcept = default;
DMusicStream &DMusicStream::operator=(DMusicStream &&) noexcept = default;

bool DMusicStream::load(const LithRez &archives, const std::string &segment) {
    state.reset();
    DMusicSchedule schedule;
    if (!schedule.load(archives, segment)) return false;
    auto candidate = std::make_unique<State>();
    if (!candidate->prepare(archives, schedule)) return false;
    state = std::move(candidate);
    return true;
}

unsigned DMusicStream::sampleRate() const { return state ? rate : 0; }
std::size_t DMusicStream::skippedNotes() const { return state ? state->skipped : 0; }
std::size_t DMusicStream::patternChoices() const { return state ? state->choices : 0; }

int DMusicStream::read(std::int16_t *out, int frames) {
    if (!state || frames < 0 || (!out && frames)) return -1;
    const unsigned count = std::min(static_cast<unsigned>(frames), state->length - state->cursor);
    state->render(out, count);
    return static_cast<int>(count);
}

bool DMusicStream::rewind() {
    if (!state) return false;
    state->next = 0;
    state->cursor = 0;
    state->voices = {};
    return true;
}
} // namespace nolf
