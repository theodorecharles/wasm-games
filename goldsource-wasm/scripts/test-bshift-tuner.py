"""Exercise the actual Blue Shift Use patch against a two-dial console."""
import os
from pathlib import Path
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parent.parent
PATCH = "hlsdk-bshift-tuner.patch"


def changes():
    if PATCH not in (ROOT / "scripts/build-expansion-framework.sh").read_text():
        raise RuntimeError("The expansion build does not apply the tuner patch")
    chunks = (ROOT / "patches" / PATCH).read_text().split("\n@@ ")[1:]
    return ["\n".join(line[1:] for line in part.splitlines() if line.startswith("+"))
            for part in chunks]


TEST = r"""
#include <cassert>
#include <cstring>
#define STRING(s) (s)
#define FStrEq(a, b) (std::strcmp(a, b) == 0)
#define FStringNull(s) (!*(s))
#define FNullEnt(p) (!(p))
#define VARS(p) (p)
#define FClassnameIs(p, c) FStrEq((p)->classname, c)
constexpr float PLAYER_SEARCH_RADIUS = 64;
constexpr int FL_KILLME = 4, FCAP_CONTINUOUS_USE = 8, SOLID_NOT = 0, dont_ignore_monsters = 0;
struct Vector {
    float x, y, z;
    Vector operator+(Vector v) const { return {x+v.x, y+v.y, z+v.z}; }
    Vector operator*(float scale) const { return {x*scale, y*scale, z*scale}; }
};
struct Globals { int maxClients; const char *mapname; Vector v_forward; };
Globals globals = {1, "ba_xen5", {0, 1, 0}}, *gpGlobals = &globals;
struct entvars_t {
    const char *classname = "momentary_rot_button", *target = "", *targetname = "";
    int spawnflags = 0, solid = 0, flags = 0;
    Vector origin = {5, 7, 9}, view_ofs = {0, 0, 28};
} dial;
struct CBaseEntity {
    entvars_t vars, *pev = &vars;
    int caps = FCAP_CONTINUOUS_USE;
    int ObjectCaps() const { return caps; }
} left, right, cover, fallback;
struct CBasePlayer : CBaseEntity {
    CBasePlayer *edict() { return this; }
    CBaseEntity *select(CBaseEntity *pClosest);
} player;
struct TraceResult { entvars_t *pHit; };
entvars_t *hit = &dial;
int traces;
void UTIL_TraceLine(Vector a, Vector b, int mode, CBasePlayer *skip, TraceResult *tr) {
    ++traces;
    assert(skip == &player && mode == dont_ignore_monsters);
    assert(a.x == 5 && a.y == 7 && a.z == 37);
    assert(b.x == 5 && b.y == 71 && b.z == 37);
    tr->pHit = hit;
}
bool missing;
CBaseEntity *UTIL_FindEntityByTargetname(CBaseEntity *start, const char *name) {
    assert(!start);
    if (FStrEq(name, "tuner_control_blocker")) return &cover;
    if (missing) return nullptr;
    if (FStrEq(name, "tuner_1_hidden_control")) return &left;
    if (FStrEq(name, "tuner_2_hidden_control")) return &right;
    return nullptr;
}
/* HELPER */
CBaseEntity *CBasePlayer::select(CBaseEntity *pClosest) {
    CBaseEntity *pObject = pClosest;
    /* SELECT */
    return pObject;
}

int main() {
    left.vars.target = "tuner_1_target";
    right.vars.target = "tuner_2_target";
    dial.spawnflags = 1;
    dial.target = left.vars.target;
    globals.maxClients = 2;
    assert(player.select(&right) == &right);
    globals.maxClients = 1;
    globals.mapname = "ba_xen6";
    assert(player.select(nullptr) == nullptr);
    globals.mapname = "ba_xen5";
    assert(traces == 0);
#ifdef __EMSCRIPTEN__
    assert(player.select(&right) == &left);
    dial.target = right.vars.target;
    assert(player.select(&left) == &right);
    assert(player.select(nullptr) == &right);
    auto unchanged = [] {
        assert(player.select(&fallback) == &fallback);
        assert(player.select(nullptr) == nullptr);
    };
    cover.vars.solid = 4;
    unchanged();
    cover.vars.solid = 0;
    missing = true;
    unchanged();
    missing = false;
    right.vars.flags = FL_KILLME;
    unchanged();
    right.vars.flags = 0;
    right.caps = 0;
    unchanged();
    right.caps = FCAP_CONTINUOUS_USE;
    right.vars.target = left.vars.target;
    unchanged();
    right.vars.target = dial.target;
    right.vars.classname = "func_door";
    unchanged();
    right.vars.classname = dial.classname;
    dial.spawnflags = 3;
    unchanged();
    dial.spawnflags = 1;
    dial.targetname = "tuner_2_gauge";
    unchanged();
    dial.targetname = "";
    dial.target = "another_target";
    unchanged();
    dial.target = right.vars.target;
    dial.classname = "func_button";
    unchanged();
    hit = nullptr;
    unchanged();
#else
    assert(player.select(&right) == &right);
    assert(player.select(nullptr) == nullptr);
    assert(traces == 0);
#endif
}
"""


if __name__ == "__main__":
    helper, select = changes()
    with tempfile.TemporaryDirectory() as directory:
        fixture = Path(directory) / "console.cpp"
        fixture.write_text(TEST.replace("/* HELPER */", helper).replace("/* SELECT */", select))
        exe = fixture.with_suffix("")
        for flags in ([], ["-D__EMSCRIPTEN__"]):
            subprocess.run([os.environ.get("CXX", "c++"), "-std=c++11", *flags,
                            str(fixture), "-o", str(exe)], check=True)
            subprocess.run([str(exe)], check=True)
    print("Blue Shift direct knob selection and normal Use fallback passed.")
