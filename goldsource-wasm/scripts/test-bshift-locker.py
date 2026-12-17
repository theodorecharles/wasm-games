"""Exercise the Blue Shift save repair without a game installation."""

import os
from pathlib import Path
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parent.parent
PATCH = "hlsdk-bshift-locker.patch"


def repair_code():
    # Compile the same function inserted into the server DLL.
    diff = (ROOT / "patches" / PATCH).read_text()
    added = "\n".join(line[1:] for line in diff.splitlines()
                      if line.startswith("+") and not line.startswith("+++"))
    if PATCH not in (ROOT / "scripts/build-expansion-framework.sh").read_text():
        raise RuntimeError("The expansion build does not apply the locker patch")
    first, rest = added.split("#endif", 1)
    if "RestoreSecurityLocker();" not in rest:
        raise RuntimeError("The activation hook is missing")
    return first + "#endif\n"


FIXTURE = r"""
#include <cassert>
#include <cstring>
#define __EMSCRIPTEN__ 1
#define ALLOC_STRING(x) (x)
#define STRING(x) (x)
#define ALERT(...) ((void)0)
const int FL_KILLME = 1;
struct Vector { Vector(int, int, int) {} };
struct Globals { int maxClients; const char *mapname; } settings, *gpGlobals = &settings;
struct Vars {
    const char *classname = "", *targetname = "", *target = "";
    int flags = 0;
};
struct CBaseEntity {
    Vars vars, *pev = &vars;
    static CBaseEntity *Create(const char *, Vector, Vector);
};
struct CMultiSource : CBaseEntity {
    int m_iTotal = 3;
    CBaseEntity *m_rgEntities[3] = {};
    int m_rgTriggered[3] = {};
};
CMultiSource gate;
CBaseEntity inputs[3], gear[2];
int present, failed;
bool FStrEq(const char *a, const char *b) { return !strcmp(a,b); }
bool FClassnameIs(Vars *p, const char *s) { return FStrEq(p->classname,s); }
CBaseEntity *UTIL_FindEntityByTargetname(CBaseEntity *, const char *name) {
    return FStrEq(name, gate.pev->targetname) ? &gate : nullptr;
}
int indexOf(const char *name) {
    if (FStrEq(name, "item_helmet")) return 0;
    assert(FStrEq(name, "item_armorvest"));
    return 1;
}
CBaseEntity *UTIL_FindEntityByClassname(CBaseEntity *, const char *name) {
    int i = indexOf(name);
    return (present & (1 << i)) ? gear+i : nullptr;
}
CBaseEntity *CBaseEntity::Create(const char *name, Vector, Vector) {
    int i = indexOf(name);
    if (failed == i) return nullptr;
    assert(!(present & (1 << i)));
    present |= 1 << i;
    return gear+i;
}
void UTIL_Remove(CBaseEntity *item) { present &= ~(1 << (item - gear)); }
"""

CHECKS = r"""
int main() {
    settings = {1, "ba_security2"};
    gate.pev->classname = "multisource";
    gate.pev->targetname = "master_go_ahead";
    const char *names[] = {"step_three", "step_one", "step_two"};
    for (int i = 0; i < 3; ++i) {
        gate.m_rgEntities[i] = inputs+i;
        inputs[i].pev->classname = "trigger_relay";
        inputs[i].pev->targetname = names[i];
    }
    failed = -1;
    for (int mask = 0; mask < 8; ++mask) {
        for (int old = 0; old < 4; ++old) {
            present = old;
            for (int i = 0; i < 3; ++i) gate.m_rgTriggered[i] = (mask >> i) & 1;
            RestoreSecurityLocker();
            const bool missing = !old && !(mask & 5);
            assert(present == (missing ? 3 : old));
            if (missing) {
                assert(FStrEq(gear[0].pev->target, "step_three"));
                assert(FStrEq(gear[1].pev->target, "step_two"));
                RestoreSecurityLocker();
                assert(present == 3);
            }
            for (int i = 0; i < 3; ++i) assert(gate.m_rgTriggered[i] == ((mask >> i) & 1));
        }
    }
    for (int &bit : gate.m_rgTriggered) bit = 0;
    present = 0;
    settings.maxClients = 2;
    RestoreSecurityLocker(); assert(!present);
    settings = {1, "ba_security1"};
    RestoreSecurityLocker(); assert(!present);
    settings.mapname = "ba_security2";
    gate.m_iTotal = 2;
    RestoreSecurityLocker(); assert(!present);
    gate.m_iTotal = 3;
    inputs[1].pev->targetname = "different";
    RestoreSecurityLocker(); assert(!present);
    inputs[1].pev->targetname = names[1];
    for (int i = 0; i < 2; ++i) {
        failed = i;
        RestoreSecurityLocker(); assert(!present);
        failed = -1;
        gear[i].pev->flags = FL_KILLME;
        RestoreSecurityLocker(); assert(!present);
        gear[i].pev->flags = 0;
    }
}
"""


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        executable = Path(tmp) / "locker"
        subprocess.run([os.environ.get("CXX", "c++"), "-std=c++11", "-Wall", "-Wextra",
                        "-x", "c++", "-", "-o", executable],
                       input=FIXTURE + repair_code() + CHECKS, text=True, check=True)
        subprocess.run([executable], check=True)
    print("Blue Shift locker restoration checks passed.")
