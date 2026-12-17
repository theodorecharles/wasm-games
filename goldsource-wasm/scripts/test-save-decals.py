"""Exercise the save filter and brush ownership check from the engine patch."""
import os
from pathlib import Path
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def engine_code():
    name = "xash-save-decals.patch"
    build = (ROOT / "scripts/build-xash-framework.sh").read_text()
    if not (0 < build.index(name) < build.index("xash-save-transitions.patch")):
        raise RuntimeError("Apply the save patches in order")
    patch = (ROOT / "patches" / name).read_text()
    helpers = patch.split("+// Decals outlive", 1)[1].split("+#endif", 1)[0]
    return "\n".join(line[1:] for line in helpers.splitlines() if line.startswith("+")) + "\n#endif\n"


FIXTURE = r"""
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#define FBitSet(flags, mask) ((flags) & (mask))
#define FDECAL_STUDIO 0x40
#define SV_IsValidEdict(p) ((p) && !(p)->free)
typedef bool qboolean;
typedef struct { int type; } model_t;
enum { mod_brush, mod_studio };
typedef struct { int free; struct { int modelindex; } v; } edict_t;
typedef struct { int tableCount; edict_t **objects; } SAVERESTOREDATA;
typedef struct { int entityIndex, flags, depth; } decallist_t;
static model_t models[] = { { mod_brush }, { mod_brush }, { mod_studio } };
static struct { struct { int pfnRestoreDecal; } physFuncs; } svgame;
static model_t *SV_ModelHandle(int id)
{
    return id >= 0 && id < 3 ? &models[id] : NULL;
}
static edict_t *EdictFromTable(SAVERESTOREDATA *data, int index)
{
    assert(index > 0 && index < data->tableCount);
    return data->objects[index];
}
"""


CHECKS = r"""
int main(void)
{
    edict_t box = {0, {1}}, gun = {0, {2}}, freed = {1, {1}};
    edict_t none = {0, {0}}, missing = {0, {5}};
    edict_t *table[] = {NULL, &box, &gun, NULL, &freed, &none, &missing};
    SAVERESTOREDATA data = {7, table};
    decallist_t entries[] = {
        {0, 0, 1}, {1, 0, 2}, {2, 0, 3}, {3, 0, 4}, {4, 0, 5},
        {5, 0, 6}, {6, 0, 7}, {2, FDECAL_STUDIO, 8}, {1, 1, 9},
        {-1, 0, 10}, {7, 0, 11}, {0, 1, 12}
    };
    int order[] = {1, 2, 8, 9, 12};
    for (int adjacent = 0; adjacent <= 1; adjacent++) {
        assert(CanProjectBrushDecal(&box, adjacent));
        assert(!CanProjectBrushDecal(&gun, adjacent));
        assert(!CanProjectBrushDecal(&none, adjacent));
        assert(!CanProjectBrushDecal(&missing, adjacent));
        assert(CanProjectBrushDecal(NULL, adjacent) == adjacent);
        assert(CanProjectBrushDecal(&freed, adjacent) == adjacent);
    }
    assert(KeepAttachedDecals(&data, NULL, 0) == 0);
    svgame.physFuncs.pfnRestoreDecal = 1;
    assert(KeepAttachedDecals(&data, entries, 12) == 12);
    svgame.physFuncs.pfnRestoreDecal = 0;
    assert(KeepAttachedDecals(&data, entries, 12) == 5);
    for (int i = 0; i < 5; ++i) assert(entries[i].depth == order[i]);
    table[1] = &gun;
    assert(KeepAttachedDecals(&data, entries, 5) == 3);
    assert(entries[0].depth == 1 && entries[1].depth == 8 && entries[2].depth == 12);
}
"""


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        program = Path(temp) / "decals"
        subprocess.run([os.environ.get("CC", "cc"), "-std=c99", "-Wall", "-Wextra",
                        "-Werror", "-x", "c", "-", "-o", program],
                       input=FIXTURE + engine_code() + CHECKS, text=True, check=True)
        subprocess.run([program], check=True)
    print("Saved decal ownership and ordering checks passed.")
