#include "music.h"
#include "../lith_rez.h"
#include "objects_v66.h"
#include <algorithm>
#include <cctype>
#include <charconv>
#include <sstream>
#include <string_view>

namespace nolf {
namespace {
const std::string empty;
std::string upper(std::string value) {
    for (char &ch : value)
        ch = char(std::toupper(static_cast<unsigned char>(ch)));
    return value;
}
bool number(const std::string &text, int &value) {
    const char *end = text.data() + text.size();
    auto r = std::from_chars(text.data(), end, value);
    return r.ec == std::errc() && r.ptr == end;
}
bool filename(const std::string &name, const char *ext) {
    return name.size() > 4 && name.size() <= 128 && name.find_first_of("/\\:") == name.npos &&
           name.find("..") == name.npos && name.compare(name.size() - 4, 4, ext) == 0;
}
bool timing(const std::string &value) {
    return value == "DEFAULT" || value == "BEAT" || value == "NEXTBEAT" || value == "MEASURE" ||
           value == "NEXTMEASURE" || value == "GRID" || value == "NEXTGRID" || value == "SEGMENT" ||
           value == "NEXTSEGMENT" || value == "IMMEDIATE" || value == "IMMEDIATLY" || value == "IMMEDIATELY";
}
std::uint32_t word(std::string_view bytes, size_t offset) {
    auto *p = reinterpret_cast<const unsigned char *>(bytes.data() + offset);
    return p[0] | std::uint32_t(p[1]) << 8 | std::uint32_t(p[2]) << 16 | std::uint32_t(p[3]) << 24;
}

// As in the sibling DirectMusic reader, 'waih' describes a wave item and
// 'file' holds its UTF-16 filename. A lone, untrimmed item can go directly to
// Sound. Layered, offset and instrument-based scores need a segment renderer.
struct Wave {
    bool item = false;
    std::string name;
    bool scan(std::string_view bytes, unsigned depth = 0) {
        if (depth > 16)
            return false;
        while (!bytes.empty()) {
            if (bytes.size() < 8)
                return false;
            const auto type = bytes.substr(0, 4);
            const size_t size = word(bytes, 4);
            bytes.remove_prefix(8);
            if (size > bytes.size() || (size & 1) > bytes.size() - size)
                return false;
            const auto body = bytes.substr(0, size);
            if (type == "RIFF" || type == "LIST") {
                if (size < 4 || !scan(body.substr(4), depth + 1))
                    return false;
            } else if (type == "waih") {
                if (item || size < 48 || word(body, 16) || word(body, 24) || word(body, 40))
                    return false;
                item = true;
            } else if (type == "file" && item) {
                if (!name.empty() || !size || size > 258 || size % 2)
                    return false;
                for (size_t i = 0; i < size; i += 2) {
                    if (body[i + 1])
                        return false;
                    if (!body[i] && i + 2 == size)
                        break;
                    if (body[i] < 32 || body[i] > 126)
                        return false;
                    name.push_back(body[i]);
                }
            }
            bytes.remove_prefix(size + (size & 1));
        }
        return true;
    }
};
} // namespace

bool Music::load(const LithRez &archives, const std::string &dat) {
    const auto nextRevision = revision + 1;
    *this = Music();
    revision = nextRevision;
    std::vector<WorldObject> objects;
    if (!readObjects(dat, objects))
        return false;
    for (const auto &obj : objects) {
        if (upper(obj.type) != "WORLDPROPERTIES")
            continue;
        file = upper(obj.text("MusicControlFile"));
        std::replace(file.begin(), file.end(), '\\', '/');
        break;
    }
    if (file.size() > 512 || file.compare(0, 6, "MUSIC/") || file.find("..") != file.npos ||
        file.find('\0') != file.npos || !filename(file.substr(file.rfind('/') + 1), ".TXT"))
        return false;
    const auto *item = archives.find(file.substr(0, file.size() - 4).c_str(), "TXT");
    std::string text;
    if (!item || !item->size || item->size > 256 * 1024 || !archives.read(item, &text) ||
        text.find('\0') != text.npos)
        return false;
    Music candidate;
    candidate.file = file;
    candidate.revision = revision;
    if (!candidate.parse(archives, text))
        return false;
    *this = std::move(candidate);
    return true;
}

bool Music::parse(const LithRez &archives, const std::string &text) {
    const auto directory = file.substr(0, file.rfind('/') + 1);
    const auto waveType = LithRez::type_from_str("WAV");
    const auto &items = archives.items();
    const bool hasWaves = std::any_of(items.begin(), items.end(), [&](const auto &item) {
        return item.type == waveType && item.path.compare(0, directory.size(), directory) == 0;
    });
    size_t budget = 32 * 1024 * 1024;
    auto resolve = [&](std::string &name) {
        if (!filename(name, ".SGT"))
            return false;
        name.insert(0, directory);
        if (waves.count(name))
            return true;
        const auto *segment = archives.find(name.substr(0, name.size() - 4).c_str(), "SGT");
        if (!segment || !segment->size)
            return false;
        auto &asset = waves[name];
        if (!hasWaves || segment->size > 1024 * 1024 || segment->size > budget)
            return true;
        budget -= segment->size;
        std::string bytes;
        Wave wave;
        if (!archives.read(segment, &bytes) || bytes.size() < 12 || bytes.compare(0, 4, "RIFF") ||
            bytes.compare(8, 4, "DMSG") || word(bytes, 4) != bytes.size() - 8 ||
            !wave.scan(std::string_view(bytes).substr(12)))
            return true;
        auto sample = upper(wave.name);
        if (filename(sample, ".WAV")) {
            const auto stem = directory + sample.substr(0, sample.size() - 4);
            if (archives.find(stem.c_str(), "WAV"))
                asset = directory + sample;
        }
        return true;
    };
    int count = 0, initial = 0;
    std::istringstream input(text);
    std::string line;
    while (std::getline(input, line)) {
        line = upper(line.substr(0, line.find_first_of(";/#")));
        std::replace(line.begin(), line.end(), ',', ' ');
        std::istringstream words(line);
        std::string key;
        if (!(words >> key))
            continue;
        if (key == "NUMINTENSITIES" || key == "INITIALINTENSITY" || key == "INITIALVOLUME") {
            int value;
            std::string extra;
            if (!(words >> value) || words >> extra)
                return false;
            if (key == "NUMINTENSITIES")
                count = value;
            else if (key == "INITIALINTENSITY")
                initial = value;
            else
                gain = value;
        } else if (key == "INTENSITY") {
            int id;
            Level level;
            if (!(words >> id >> level.repeat >> level.next) || id < 1 || id > 512 || level.repeat < -1 ||
                level.repeat > 65535 || levels.count(id))
                return false;
            std::string name;
            while (words >> name) {
                if (level.names.size() >= 1024 || !resolve(name))
                    return false;
                level.names.push_back(name);
            }
            if (level.names.empty())
                return false;
            levels.emplace(id, std::move(level));
        } else if (key == "TRANSITION") {
            int from, to;
            std::string when, mode, name;
            if (!(words >> from >> to >> when >> mode) || !timing(when) || mode != "MANUAL")
                return false;
            if (words >> name) {
                std::string extra;
                if (!resolve(name) || words >> extra)
                    return false;
                bridges[{from, to}] = name;
            }
        }
    }
    if (count < 1 || count > 512 || int(levels.size()) != count || gain < -10000 || gain > 10000)
        return false;
    for (const auto &[id, level] : levels)
        if (id > count || (level.next && !levels.count(level.next)))
            return false;
    for (const auto &entry : bridges)
        if (!levels.count(entry.first.first) || !levels.count(entry.first.second))
            return false;
    // Tie checkpoints to the actual control text as well as its REZ path.
    scoreId = 2166136261U;
    for (unsigned char ch : file + text)
        scoreId = (scoreId ^ ch) * 16777619U;
    return select(initial, false);
}

const std::string &Music::segment() const {
    if (!current)
        return empty;
    if (bridgeFrom)
        return bridges.at({bridgeFrom, current});
    return levels.at(current).names[ordinal];
}

const std::string &Music::asset() const { return current ? waves.at(segment()) : empty; }

bool Music::select(int id, bool transition) {
    if (id && !levels.count(id))
        return false;
    if (id == current && transition)
        return true;
    bridgeFrom = transition && bridges.count({current, id}) ? current : 0;
    current = id;
    if (id)
        resume = id;
    ordinal = pass = 0;
    ++revision;
    return true;
}

bool Music::advance() {
    if (!current)
        return false;
    const auto &level = levels.at(current);
    if (bridgeFrom) {
        bridgeFrom = 0;
    } else if (++ordinal == int(level.names.size())) {
        ordinal = 0;
        if (level.repeat >= 0) {
            if (pass == level.repeat) {
                select(level.next, false);
                return current != 0;
            }
            ++pass;
        }
    }
    ++revision;
    return true;
}

bool Music::command(const std::string &message) {
    if (message.size() > 512 || message.find('\0') != message.npos)
        return false;
    std::istringstream words(upper(message));
    std::string op, arg, when, extra;
    if (!(words >> op) || (op == "MUSIC" && !(words >> op)))
        return false;
    words >> arg >> when >> extra;
    if (!extra.empty() || (!when.empty() && !timing(when)))
        return false;
    if (op == "I" || op == "INTENSITY") {
        int id;
        return number(arg, id) && select(id, true);
    }
    if (op == "V" || op == "VOLUME") {
        int value;
        if (!when.empty() || !number(arg, value) || value < -10000 || value > 10000)
            return false;
        gain = value;
        return true;
    }
    if (op == "S" || op == "STOP")
        return when.empty() && (arg.empty() || timing(arg)) && select(0, true);
    if (!arg.empty())
        return false;
    if (op == "P" || op == "PLAY")
        return resume && select(resume, true);
    if (op == "LOCK" || op == "LOCKMUSIC" || op == "LOCKMOOD")
        moodLocked = true;
    else if (op == "UNLOCK" || op == "UNLOCKMUSIC" || op == "UNLOCKMOOD")
        moodLocked = false;
    else if (op == "LOCKEVENT" || op == "LOCKMOTIF")
        eventsLocked = true;
    else if (op == "UNLOCKEVENT" || op == "UNLOCKMOTIF")
        eventsLocked = false;
    else
        return false;
    return true;
}

std::string Music::save() const {
    std::ostringstream out;
    out << "MS1 " << scoreId << ' ' << current << ' ' << resume << ' ' << ordinal << ' ' << pass << ' '
        << bridgeFrom << ' ' << gain << ' ' << moodLocked << ' ' << eventsLocked;
    return out.str();
}

bool Music::restore(const std::string &state) {
    if (state.size() > 128)
        return false;
    std::istringstream in(state);
    std::string magic;
    std::uint32_t identity;
    int id, last, index, loops, bridge, volume;
    bool lock, event;
    if (!(in >> magic >> identity >> id >> last >> index >> loops >> bridge >> volume >> lock >> event) ||
        magic != "MS1" || identity != scoreId || in.peek() != std::char_traits<char>::eof() ||
        (last && !levels.count(last)) || (id && id != last) || volume < -10000 || volume > 10000 ||
        index < 0 || loops < 0)
        return false;
    if (id) {
        const auto &level = levels.at(id);
        if (index >= int(level.names.size()) || loops > std::max(0, level.repeat) ||
            (bridge && (index || loops || !bridges.count({bridge, id}))))
            return false;
    } else if (index || loops || bridge)
        return false;
    current = id;
    resume = last;
    ordinal = index;
    pass = loops;
    bridgeFrom = bridge;
    gain = volume;
    moodLocked = lock;
    eventsLocked = event;
    ++revision;
    return true;
}
} // namespace nolf
