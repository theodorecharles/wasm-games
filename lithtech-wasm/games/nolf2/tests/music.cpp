// Traverse the owner's REZ score data through the same decoder and scheduler
// as SDL. No browser, game main, audio device or extracted content required.
#include "../port/engine/sdl_music.h"
#include "../../nolf/native/lith_rez.h"
#include <cassert>
#include <iostream>
#include <cstdlib>

using namespace NolfAudio;
static LithRez rez;
static bool readAsset(const std::string &path, Bytes &output) {
    if (path.size() < 5)
        return false;
    std::string value;
    if (!rez.read_path(path.substr(0, path.size() - 4).c_str(), upper(path.substr(path.size() - 3)).c_str(),
                       &value))
        return false;
    output.assign(value.begin(), value.end());
    return true;
}
static double render(Player &player, unsigned count) {
    double energy = 0;
    while (count) {
        float data[2048] = {};
        unsigned n = std::min(count, 1024u);
        assert(player.update());
        player.mix(data, n, 48000);
        for (float v : data) {
            assert(std::isfinite(v));
            energy += v * v;
        }
        count -= n;
    }
    return energy;
}

int main(int argc, char **argv) {
    if (argc != 2 || !rez.open_dir(argv[1]))
        return 2;
    unsigned segments = 0, controls = 0, missing = 0;
    unsigned waves = 0;
    unsigned rendered = 0;
    for (const auto &item : rez.items()) {
        if (item.path.compare(0, 6, "MUSIC/"))
            continue;
        std::string data;
        if (item.type == LithRez::type_from_str("TXT")) {
            assert(rez.read(&item, &data));
            Score score;
            if (!score.parse(Bytes(data.begin(), data.end()))) {
                std::cout << "Invalid control: " << item.path << std::endl;
                ++missing;
                continue;
            }
            ++controls;
        }
        if (item.type == LithRez::type_from_str("SGT")) {
            assert(rez.read(&item, &data));
            ScoreSegment seg;
            Bytes bytes(data.begin(), data.end());
            if (!seg.parse(bytes)) {
                std::cout << "Invalid segment: " << item.path << std::endl;
                ++missing;
                continue;
            }
            for (auto &event : seg.events) {
                if (!musicFile(event.filename, ".WAV")) {
                    std::cout << "Missing wave: " << item.path << std::endl;
                    ++missing;
                }
                ++waves;
            }
            ++segments;
            if (std::getenv("NOLF2_ALL_SEGMENTS")) {
                const auto split = item.path.find_last_of('/');
                MusicClip clip;
                if (!clip.load(item.path.substr(0, split + 1), item.path.substr(split + 1) + ".SGT",
                               readAsset)) {
                    std::cerr << "Could not render " << item.path << std::endl;
                    ++missing;
                } else {
                    assert(clip.length > 0 && clip.pcm.frames() >= clip.length);
                    for (float sample : clip.pcm.values)
                        assert(std::isfinite(sample));
                    ++rendered;
                }
            }
            bytes.pop_back();
            assert(!seg.parse(bytes));
        }
    }
    std::cout << controls << " scores, " << segments << " segments, " << waves << " wave references and "
              << missing << " errors" << std::endl;
    if (rendered)
        std::cout << rendered << " individual stereo music segments rendered" << std::endl;
    for (const std::string dir : {"Music\\Japan", "Music\\Japan\\Low"}) {
        Player player;
        assert(player.init(dir, "Japan.txt", readAsset));
        assert(player.change(1, Immediate));
        assert(player.change(2, Measure));
        assert(player.change(1, Immediate));
        assert(player.next < 0 && player.intensity() == 1);
        assert(player.change(2, Measure));
        const double energy = render(player, 48000 * 24);
        std::cout << dir << " automatic transitions to " << player.intensity() << " energy " << energy
                  << std::endl;
        assert(energy > 1. && player.intensity() >= 3);
        player.paused = true;
        const auto start = player.slots[player.current].position;
        assert(render(player, 48000) == 0);
        assert(start == player.slots[player.current].position);
        player.paused = false;
        assert(player.change(23, Immediate));
        assert(render(player, 48000 * 3) > 1.);
        player.volume(-10000);
        assert(render(player, 48000) == 0.);
        player.stop();
        assert(render(player, 48000) == 0.);
    }
    assert(controls == 23 && segments == 1542 && !missing);
}
