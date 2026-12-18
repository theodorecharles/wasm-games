#include "dmusic_schedule.h"
#include "dmusic_segment.h"
#include "dmusic_style.h"
#include "../lith_rez.h"

#include <algorithm>
#include <cctype>
#include <cstdint>
#include <map>
#include <utility>

namespace nolf {
namespace {
using Segment = DMusicSegment;
using Style = DMusicStyle;
using Tick = std::int64_t;
constexpr std::size_t maxNotes = 32768, maxVisits = 512 * 1024;

bool filename(const std::string &s, const char *suffix) {
    return s.size() > 4 && s.size() <= 256 && s.compare(s.size() - 4, 4, suffix) == 0 &&
           s.find_first_of("/\\:") == s.npos && s.find("..") == s.npos &&
           s.find('\0') == s.npos;
}

bool unambiguousTempoMap(const Segment &s) {
    if (s.tempos.size() > 256) return false;
    for (std::size_t i = 1; i < s.tempos.size() && s.tempos[i].time < s.length; ++i) {
        if (s.tempos[i].time == s.tempos[i - 1].time && s.tempos[i].bpm != s.tempos[i - 1].bpm)
            return false;
    }
    return true;
}

template<class T>
const T *active(const std::vector<T> &events, std::uint32_t group, Tick time) {
    const T *result = nullptr;
    for (const auto &event : events) {
        if (event.time > time) break;
        if (event.group & group) result = &event;
    }
    return result;
}

// The command identifies eligible grooves, not a pattern ID. As with
// variation selection, choose the first authored alternative for a stable
// replay. Count this approximation separately from unresolved notes.
const Style::Pattern *patternFor(const Style &style, const Segment::Command &command,
                                 std::size_t &choices) {
    if (command.command || !command.groove || command.range || command.repeat) return nullptr;
    const Style::Pattern *result = nullptr;
    for (const auto &p : style.patterns) {
        if (p.motif || p.embellishment || command.groove < p.grooveBottom || command.groove > p.grooveTop)
            continue;
        if (result) {
            ++choices;
            break;
        }
        result = &p;
    }
    return result;
}

// The shipped styles use 0x20000000 for disabled slots. Only select an
// unconditional authored variation, never a union of all alternative notes.
std::uint32_t enabled(const Style::Part &part) {
    std::uint32_t result = 0;
    for (unsigned i = 0; i < 32; ++i)
        if ((part.variationChoices[i] & 0x1fffffff) == 0x1fffffff) result |= 1u << i;
    return result;
}

int pitch(const Style::Part &part, const Style::Note &note, unsigned level, const Segment::Chord *chord) {
    const auto mode = note.playMode == 16 ? part.playMode : note.playMode;
    if (!mode) return note.musicValue <= 127 ? int(note.musicValue) : -1;
    // Only the authored chord-root + chord-interval + scale-interval
    // representation is supported here. Never treat it as a MIDI key.
    if (mode != 14 || !chord || note.inversion || level >= 32) return -1;
    const Segment::SubChord *sub = nullptr;
    for (const auto &s : chord->subChords) {
        if (!(s.levels & (1u << level))) continue;
        if (sub) return -1;
        sub = &s;
    }
    if (!sub || sub->chordRoot > 23 || sub->scaleRoot || !sub->scalePattern) return -1;
    const unsigned value = note.musicValue;
    unsigned degree = (value >> 8) & 15;
    int interval = 0;
    for (; interval < 24; ++interval) {
        if (!(sub->chordPattern & (1u << interval))) continue;
        if (!degree) break;
        --degree;
    }
    if (interval == 24) return -1;
    // The supplied chord tracks encode the untransposed C root at 12.
    int key = int(value >> 12) * 12 + sub->chordRoot - 12 + interval;
    const auto inScale = [&](int k) { return sub->scalePattern & (1u << ((k + 24) % 12)); };
    if (!inScale(key)) return -1;
    for (unsigned i = (value >> 4) & 15; i; --i) {
        int advance = 0;
        do {
            if (++advance > 12) return -1;
            ++key;
        } while (!inScale(key));
    }
    const int accidental = int(value & 15);
    key += accidental >= 8 ? accidental - 16 : accidental;
    if (key < part.invertLower || key > part.invertUpper) {
        // Only an ungrouped note with unrestricted inversions and exactly
        // one adjacent octave in the part's authored range is unambiguous.
        if (key < 0 || key > 127 || sub->inversions != 0xffffffffu || part.invertUpper > 127)
            return -1;
        key += key < part.invertLower ? 12 : -12;
        if (key < part.invertLower || key > part.invertUpper ||
            key - 12 >= part.invertLower || key + 12 <= part.invertUpper) return -1;
    }
    return key >= 0 && key <= 127 ? key : -1;
}

// A segment band may restate a style patch and omit its collection
// reference. The supplied styles reuse band GUIDs, so require the exact
// band name as well, and an unambiguous binding on the same channel.
const DMusicInstrument *styleBinding(const Style &style, const DMusicBand &band,
                                     const DMusicInstrument &patch) {
    if (band.name.empty() || band.guid == Style::Guid{} || !patch.file.empty() ||
        !(patch.flags & 1) || (patch.flags & (8 | 256 | 512 | 1024))) return nullptr;
    for (const auto &i : band.instruments)
        if (&i != &patch && i.channel == patch.channel && (i.flags & 1)) return nullptr;
    const DMusicBand *match = nullptr;
    for (const auto &b : style.bands) {
        if (b.name != band.name || b.guid != band.guid) continue;
        if (match) return nullptr;
        match = &b;
    }
    if (!match) return nullptr;
    const DMusicInstrument *binding = nullptr;
    for (const auto &i : match->instruments) {
        if (i.channel != patch.channel) continue;
        if (binding || i.patch != patch.patch || i.flags != patch.flags ||
            i.guid == Style::Guid{} || (patch.guid != Style::Guid{} && patch.guid != i.guid) ||
            !filename(i.file, ".DLS")) return nullptr;
        binding = &i;
    }
    return binding;
}

struct Channel {
    const DMusicInstrument *instrument = nullptr;
    const DMusicBand *source = nullptr;
    int transpose = 0;
    float volume = 1, pan = 0;

    void apply(const DMusicBand &band, const DMusicInstrument &entry) {
        if (entry.flags & 1) {
            instrument = &entry;
            source = &band;
        }
        if (entry.flags & 32) pan = (int(entry.pan) - 64) / (entry.pan < 64 ? 64.0f : 63.0f);
        if (entry.flags & 64) volume = entry.volume / 127.0f;
        if (entry.flags & 128) transpose = entry.transpose;
    }
};

// Some styles contain several possible default bands. Only use a channel
// that has a unique and identical assignment in every band. Compute this
// once per style, before any note or segment-controller changes.
using Assignments = std::map<std::uint32_t, const DMusicInstrument *>;
Assignments commonAssignments(const Style &style) {
    Assignments common;
    for (const auto &band : style.bands) {
        Assignments rows;
        for (const auto &i : band.instruments) {
            auto [it, added] = rows.emplace(i.channel, &i);
            if (!added || !(i.flags & 1) || (i.flags & (8 | 256 | 512 | 1024)) ||
                i.guid == Style::Guid{} || !filename(i.file, ".DLS")) it->second = nullptr;
        }
        if (&band == &style.bands.front()) {
            for (auto [ch, i] : rows) if (i) common.emplace(ch, i);
        } else {
            for (auto it = common.begin(); it != common.end();) {
                const auto *a = it->second;
                const auto row = rows.find(it->first);
                const auto *b = row == rows.end() ? nullptr : row->second;
                if (!b || a->guid != b->guid || a->file != b->file || a->patch != b->patch ||
                    a->flags != b->flags || a->noteRanges != b->noteRanges || a->pan != b->pan ||
                    a->volume != b->volume || a->transpose != b->transpose ||
                    a->priority != b->priority || a->pitchBendRange != b->pitchBendRange)
                    it = common.erase(it);
                else
                    ++it;
            }
        }
        if (common.empty()) break;
    }
    return common;
}

struct Builder {
    const LithRez &archives;
    Segment segment;
    std::string directory;
    std::map<std::string, Style> styles;
    std::map<const Style *, Assignments> common;
    std::vector<DMusicNote> notes;
    std::size_t skipped = 0, visits = 0, patterns = 0, choices = 0;
    double bpm = 0, duration = 0;

    explicit Builder(const LithRez &rez) : archives(rez) {}

    bool append(const Style &style, const Style::Ref &ref, const Style::Part &part,
                const Style::Note &note, std::uint32_t group, Tick begin, Tick limit) {
        if (begin >= limit || !note.velocity || note.duration <= 0) return true;
        const Tick end = std::min<Tick>(segment.length, begin + note.duration);
        begin = std::max<Tick>(0, begin);
        if (end <= begin) return true;
        auto channel = ref.channel;
        for (const auto &m : segment.mutes) {
            if (m.time > begin) break;
            if ((m.group & group) && m.channel == ref.channel) channel = m.map;
        }
        if (channel == 0xffffffffu) return true;
        auto skip = [&] { ++skipped; return true; };
        if (channel > 65535) return skip();
        int key = pitch(part, note, ref.subChordLevel, active(segment.chords, group, begin));
        if (key < 0) return skip();
        Channel state;
        auto apply = [&](const DMusicBand &band) {
            for (const auto &i : band.instruments) if (i.channel == channel) state.apply(band, i);
        };
        if (style.bands.size() == 1) apply(style.bands.front());
        auto applySegment = [&] {
            for (const auto &band : segment.bands) {
                if (band.time > begin) break;
                if (band.group & group) apply(band);
            }
        };
        applySegment();
        // An explicit segment patch always wins, including a failed binding.
        if (!state.instrument && style.bands.size() > 1) {
            const auto &shared = common.at(&style);
            const auto it = shared.find(channel);
            if (it == shared.end()) return skip();
            state.apply(style.bands.front(), *it->second);
            applySegment(); // retain segment pan, volume and transpose
        }
        const auto *instrument = state.instrument;
        if (!instrument || (instrument->flags & (8 | 1024))) return skip();
        const auto *binding = instrument->file.empty()
            ? styleBinding(style, *state.source, *instrument) : instrument;
        if (!binding || !filename(binding->file, ".DLS")) return skip();
        key += state.transpose;
        if (key < 0 || key > 127) return skip();
        if ((instrument->flags & 16) && !(instrument->noteRanges[key / 32] & (1u << (key % 32))))
            return skip();
        if (!state.volume) return true;
        const auto path = directory + binding->file;
        // The stream validates exact DLS patch/key/velocity regions when
        // fetching the sample data. Avoid decoding each collection twice.
        const auto *item = archives.find(path.substr(0, path.size() - 4).c_str(), "DLS");
        if (!item || !item->size || item->size > 4u * 1024 * 1024) return skip();
        if (notes.size() >= maxNotes) return false;
        const double start = segment.seconds(static_cast<std::int32_t>(begin), bpm);
        const double stop = segment.seconds(static_cast<std::int32_t>(end), bpm);
        if (stop > start)
            notes.push_back({start, stop - start, path, instrument->patch, key, note.velocity,
                             static_cast<int>(channel), state.volume, state.pan});
        return true;
    }

    bool emit(const Style &style, const Style::Pattern &pattern, std::uint32_t group, Tick from, Tick to) {
        const Tick length = pattern.meter.measureTicks() * pattern.measures;
        if (length <= 0 || pattern.refs.size() > 256) return false;
        std::map<unsigned, std::uint32_t> locks;
        for (const auto &ref : pattern.refs) {
            if (ref.part >= style.parts.size()) return false;
            const unsigned lock = ref.variationLock & 0x7f;
            if (lock) locks.try_emplace(lock, 0xffffffffu).first->second &= enabled(style.parts[ref.part]);
        }
        for (Tick position = from; position < to; position += length) {
            if (++patterns > 512) return false;
            const Tick limit = std::min(to, position + length);
            for (const auto &ref : pattern.refs) {
                const auto &part = style.parts[ref.part];
                const unsigned lock = ref.variationLock & 0x7f;
                const auto mask = lock ? locks.at(lock) : enabled(part);
                const auto variation = mask & (0u - mask); // first enabled authored take
                if (!variation) {
                    if (part.notes.size() > maxVisits - visits) return false;
                    visits += part.notes.size();
                    skipped += part.notes.size();
                    continue;
                }
                const Tick span = part.meter.measureTicks() * part.measures;
                if (span <= 0) return false;
                for (Tick base = position; base < limit; base += span) {
                    if (++visits > maxVisits) return false;
                    for (const auto &note : part.notes) {
                        if (++visits > maxVisits) return false;
                        if (!(note.variation & variation)) continue;
                        const Tick begin = base + part.meter.gridTicks(note.gridStart) + note.timeOffset;
                        if (!append(style, ref, part, note, group, begin, limit)) return false;
                    }
                }
            }
        }
        return true;
    }

    bool build(std::string path) {
        for (char &c : path)
            c = c == '\\' ? '/' : static_cast<char>(std::toupper(static_cast<unsigned char>(c)));
        if (!segment.load(archives, path) || segment.playStart || segment.flags || segment.referenceLength ||
            segment.repeats > 255 || (segment.repeats && (segment.loopStart ||
             (segment.loopEnd && segment.loopEnd != segment.length))) ||
            segment.sequenceEvents || segment.styles.empty() || segment.styles.size() > 16 ||
            segment.commands.size() > 64 || segment.chords.size() > 128 ||
            !unambiguousTempoMap(segment) || segment.bands.size() > 32 || segment.mutes.size() > 256)
            return false;
        directory = path.substr(0, path.rfind('/') + 1);
        for (std::size_t i = 0; i < segment.styles.size(); ++i) {
            const auto &change = segment.styles[i];
            const auto group = change.group;
            Tick from = std::max<Tick>(0, change.time);
            if (from >= segment.length) continue;
            if (!group || (group & (group - 1)) || !filename(change.file, ".STY")) return false;
            auto [it, added] = styles.try_emplace(change.file);
            Style &style = it->second;
            if (added && (styles.size() > 4 || !style.load(archives, directory + change.file))) return false;
            if (style.guid != change.guid) return false;
            if (added && style.bands.size() > 1)
                common.emplace(&style, commonAssignments(style));
            if (!bpm) {
                bpm = style.tempo;
                duration = segment.seconds(segment.length, bpm);
                if (!(duration > 0 && duration <= 1800)) return false;
            }
            Tick stop = segment.length;
            for (auto j = i + 1; j < segment.styles.size(); ++j) {
                if (segment.styles[j].group & group) {
                    stop = std::min<Tick>(stop, segment.styles[j].time);
                    break;
                }
            }
            while (from < stop) {
                const auto *command = active(segment.commands, group, from);
                if (!command) return false;
                const auto *pattern = patternFor(style, *command, choices);
                if (!pattern) return false;
                Tick end = stop;
                for (const auto &next : segment.commands) {
                    if ((next.group & group) && next.time > from) {
                        end = std::min<Tick>(end, next.time);
                        break;
                    }
                }
                if (!emit(style, *pattern, group, from, end)) return false;
                from = end;
            }
        }
        if (!patterns || (notes.empty() && skipped)) return false;
        std::stable_sort(notes.begin(), notes.end(),
                         [](const DMusicNote &a, const DMusicNote &b) { return a.start < b.start; });
        // The two authored repeat tracks span the entire segment. Keep
        // repeated events on the original tick-derived time grid rather
        // than adding elapsed frame durations or extending individual notes.
        if (segment.repeats) {
            const std::size_t copies = segment.repeats + 1;
            const auto size = notes.size();
            if (size > maxNotes / copies || duration * copies > 1800 ||
                skipped > maxVisits / copies) return false;
            notes.reserve(size * copies);
            for (std::size_t copy = 1; copy < copies; ++copy) {
                for (std::size_t k = 0; k < size; ++k) {
                    notes.push_back(notes[k]);
                    notes.back().start += duration * copy;
                }
            }
            skipped *= copies;
            duration *= copies;
        }
        return true;
    }
};
} // namespace

double DMusicSchedule::timing(const LithRez &archives, const std::string &segmentPath) {
    Segment s;
    if (!s.load(archives, segmentPath) || s.referenceLength || s.flags ||
        s.repeats == 0xffffffffu || s.styles.size() > 16 || !unambiguousTempoMap(s)) return 0;
    // An explicit tempo at tick zero supersedes any style speed. When the
    // tempo starts later, require an unambiguous matching initial style.
    double initial = 0;
    if (s.tempos.empty() || s.tempos.front().time > 0) {
        const auto first = s.tempos.empty() ? s.length : std::min(s.length, s.tempos.front().time);
        const auto directory = segmentPath.substr(0, segmentPath.find_last_of("/\\") + 1);
        for (const auto &entry : s.styles) {
            if (entry.time >= first) break;
            Style style;
            if (entry.time > 0 || !filename(entry.file, ".STY") ||
                !style.load(archives, directory + entry.file) || style.guid != entry.guid ||
                (initial && initial != style.tempo)) return 0;
            initial = style.tempo;
        }
        if (!(initial >= 1 && initial <= 1000)) return 0;
    } else {
        initial = s.tempos.front().bpm;
    }
    double total = s.seconds(s.length, initial) - s.seconds(s.playStart, initial);
    if (s.repeats) {
        const auto stop = s.loopEnd ? s.loopEnd : s.length;
        if (stop <= s.playStart || stop <= s.loopStart) return 0;
        total += s.repeats * (s.seconds(stop, initial) - s.seconds(s.loopStart, initial));
    }
    return total > 0 && total <= 1800 ? total : 0;
}

bool DMusicSchedule::load(const LithRez &archives, const std::string &segmentPath) {
    *this = {};
    Builder candidate(archives);
    if (!candidate.build(segmentPath)) return false;
    duration_ = candidate.duration;
    notes_ = std::move(candidate.notes);
    skipped_ = candidate.skipped;
    choices_ = candidate.choices;
    return true;
}
} // namespace nolf
