"""Compile the Blue Shift landing check with a mock water brush."""
import os
from pathlib import Path
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parent.parent
PATCH = "hlsdk-bshift-landing.patch"


def landing_code():
    patch = (ROOT / "patches" / PATCH).read_text()
    build = (ROOT / "scripts" / "build-expansion-framework.sh").read_text()
    if PATCH not in build:
        raise RuntimeError("The expansion build does not apply the landing patch")
    return "\n".join(line[1:] for line in patch.splitlines()
                     if line.startswith("+") and not line.startswith("+++"))


TEST = r"""
#include <cassert>
#include <initializer_list>
constexpr int CONTENTS_EMPTY = -1, CONTENTS_SOLID = -2, CONTENTS_WATER = -3;
constexpr int CONTENT_WATER = CONTENTS_WATER, CONTENTS_SLIME = -4;
constexpr float PLAYER_MAX_SAFE_FALL_SPEED = 580;
struct Globals { int maxClients; } config, *gpGlobals = &config;
struct Vector { float x, y, z; };
struct Vars { Vector origin, mins; int watertype, waterlevel; } player;

int contents, samples;
int UTIL_PointContents(const Vector &feet)
{
    ++samples;
    assert(feet.x == player.origin.x && feet.y == player.origin.y);
    assert(feet.z == -850.96875f);
    return contents;
}

bool waterLanding(const Vars *pev, float m_flFallVelocity)
{
    /* PATCH */
        return true;
    return false;
}

int main()
{
    for (const int hull : {36, 18}) {
        for (const int count : {1, 2}) {
            config.maxClients = count;
            for (const int initial : {CONTENTS_WATER, CONTENTS_EMPTY, CONTENTS_SLIME}) {
                for (const int level : {0, 1}) {
                    for (const float speed : {580.0f, 776.8f, 826.8f}) {
                        for (const int sampled : {CONTENTS_EMPTY, CONTENTS_SOLID,
                                                  CONTENTS_WATER, CONTENTS_SLIME}) {
                            player = {{220.2f, -2209.1f, -851.96875f + hull},
                                      {-16, -16, -float(hull)}, initial, level};
                            contents = sampled;
                            samples = 0;
                            const bool result = waterLanding(&player, speed);
                            bool check = false;
#ifdef __EMSCRIPTEN__
                            check = count == 1 && initial == CONTENTS_EMPTY &&
                                    level == 0 && speed > 580;
#endif
                            assert(result == (initial == CONTENTS_WATER ||
                                               (check && sampled == CONTENTS_WATER)));
                            assert(samples == int(check));
                        }
                    }
                }
            }
        }
    }
}
"""


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as target:
        fixture = Path(target) / "landing.cpp"
        fixture.write_text(TEST.replace("/* PATCH */", landing_code()))
        exe = Path(target) / "landing"
        for flags in ([], ["-D__EMSCRIPTEN__"]):
            subprocess.run([os.environ.get("CXX", "c++"), "-std=c++11", *flags,
                            str(fixture), "-o", str(exe)], check=True)
            subprocess.run([str(exe)], check=True)
    print("Blue Shift water and dry landing checks passed.")
