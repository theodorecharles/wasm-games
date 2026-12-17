"""Compile the campaign ammo movement and restore paths with a small map fixture."""
import os
from pathlib import Path
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def engine_code():
    patch = "xash-campaign-ammo.patch"
    build = (ROOT / "scripts/build-xash-framework.sh").read_text()
    if not build.index("xash-save-transitions.patch") < build.index(patch):
        raise RuntimeError("Apply the pickup patch after the save patches")
    hunks = (ROOT / "patches" / patch).read_text().split("\n@@ ")[1:]
    _, trigger, movement, restore, call = [
        "\n".join(line[1:] for line in hunk.splitlines()
                  if line.startswith("+") and not line.startswith("+++ "))
        for hunk in hunks
    ]
    if "RestoreAmmoTriggers( pSaveData );" not in call:
        raise RuntimeError("The restore pass must run on saved maps")
    return trigger + "\n" + PUSH.replace("/* sweep */", movement) + restore


FIXTURE = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

typedef int qboolean;
typedef char string[256];
typedef float vec3_t[3];
enum { MOVETYPE_TOSS=6, SOLID_TRIGGER=1, FL_KILLME=1, FL_DORMANT=2,
       FL_ONGROUND=512, EF_NODRAW=128 };
typedef struct {
    const char *classname;
    int movetype, solid, flags, effects;
    vec3_t mins, maxs, velocity, basevelocity, origin;
    void *groundentity;
} entvars_t;
typedef struct { bool free; entvars_t v; } edict_t;
typedef struct { bool allsolid, startsolid; float fraction;
    vec3_t endpos; struct { vec3_t normal; } plane; } trace_t;
typedef struct { edict_t *pent; } entry_t;
typedef struct { int tableCount; entry_t *pTable; } SAVERESTOREDATA;
static struct { int maxclients; } svs = {1};
static struct model { char *entities; } world;
static struct { struct model *worldmodel; } sv = {&world};
static vec3_t vec3_origin;
static edict_t bsp;
static trace_t point, box;
static int allocations, links, sweeps;
#define EDICT_NUM(n) (&bsp)
#define SV_ClassName(e) ((e)->v.classname)
#define SV_IsValidEdict(e) ((e) && !(e)->free)
#define FBitSet(x,b) ((x) & (b))
#define ClearBits(x,b) ((x) &= ~(b))
#define VectorIsNull(v) (!(v)[0] && !(v)[1] && !(v)[2])
#define VectorCopy(src,dst) memcpy(dst,src,sizeof(vec3_t))
#define Q_strnicmp strncasecmp
#define Q_stricmp strcasecmp
#define Q_strcmp strcmp
#define Q_strncpy(d,s,n) strncpy((d),(s),(n)-1)
#define Mem_Calloc(pool,size) (allocations++, calloc(1,size))
#define Mem_Free(p) (allocations--, free(p))
static char *COM_ParseFile(char *s, char *dest, size_t size) {
    while (*s == ' ') ++s;
    if (!*s) return NULL;
    char sep = *s == '"' ? '"' : ' ';
    if (sep == '"') ++s;
    size_t n = strcspn(s, sep == '"' ? "\"" : " ");
    assert(n < size);
    memcpy(dest,s,n);
    dest[n] = 0;
    return s+n+(s[n]!=0);
}
static int COM_ParseVector(char **s, vec3_t out, int dim) {
    return sscanf(*s,"%f %f %f",out,out+1,out+2) == dim;
}
static void SV_LinkEdict(edict_t *e, int touch) {
    assert(e && !touch);
    ++links;
}
static void SV_ClipMoveToEntity(edict_t *e, vec3_t a, vec3_t mins, vec3_t maxs,
                                vec3_t b, trace_t *out) {
    assert(e==&bsp && a[2]==12);
    if (mins[0]) { assert(maxs[1]==16 && b[2]==12); *out=box; }
    else { assert(VectorIsNull(maxs) && b[2]<12); *out=point; }
}
static trace_t sweepPoint(vec3_t mins, vec3_t maxs) {
    assert(VectorIsNull(mins) && VectorIsNull(maxs));
    ++sweeps;
    return point;
}
#define SV_Move(start,mins,maxs,end,type,ent,clip) sweepPoint(mins,maxs)
"""

PUSH = r"""
static trace_t push(edict_t *ent, vec3_t lpush, int *blocked) {
    trace_t trace = box;
    /* sweep */
    return trace;
}
"""

CHECKS = r"""
#define CLIP "{ origin \"1 2 12\" classname AMMO_clip }"
#define OTHER "{ classname ammo_clip origin \"2 2 12\" } { classname ammo_357 origin \"1 2 12\" }"
static void check(edict_t e, char *entities, bool repair) {
    entry_t table[]={{NULL},{&e}};
    SAVERESTOREDATA saved={2,table};
    world.entities=entities;
    links=0;
    edict_t before=e;
    RestoreAmmoTriggers(&saved);
    assert(!allocations && links==repair);
    if (!repair) { assert(!memcmp(&e,&before,sizeof e)); return; }
    assert(e.v.origin[2]==12 && !e.v.groundentity && !(e.v.flags & FL_ONGROUND));
    RestoreAmmoTriggers(&saved);
    assert(!allocations && links==1);
}

int main(void) {
    const edict_t trigger={.v={.classname="ammo_clip",.movetype=MOVETYPE_TOSS,
        .solid=SOLID_TRIGGER,.origin={1,2,-200},.mins={-16,-16,0},.maxs={16,16,16}}};
    edict_t e=trigger;
    vec3_t drop={0,0,-1}, lift={0,0,1}, lateral={1,0,-1};
    int blocked=0;
    box=(trace_t){.allsolid=true,.fraction=1};
    point=(trace_t){.fraction=.25f,.endpos={1,2,10},.plane={{0,0,1}}};
    assert(push(&e,drop,NULL).fraction==.25f);
    assert(push(&e,lift,NULL).allsolid && push(&e,lateral,NULL).allsolid);
    assert(push(&e,drop,&blocked).allsolid && sweeps==1);
    assert(!memcmp(&e,&trigger,sizeof e));
    check(e,OTHER " " CLIP,true);
    check(e,CLIP " " CLIP,false);
    check(e,OTHER,false);
    check(e,CLIP " { origin",false);
    check(e,NULL,false);
    e.v.groundentity=&bsp; e.v.flags=FL_ONGROUND;
    check(e,CLIP,true);
    e=trigger; e.v.origin[2]=10; check(e,CLIP,false);
    e=trigger; e.v.origin[2]=15; check(e,CLIP,false);
    e=trigger; e.v.velocity[2]=-1; check(e,CLIP,false);
    e=trigger; e.v.basevelocity[0]=1; check(e,CLIP,false);
    e=trigger; e.free=true; check(e,CLIP,false);
    e=trigger; e.v.solid=0; check(e,CLIP,false);
    e=trigger; e.v.flags=FL_KILLME; check(e,CLIP,false);
    e=trigger; e.v.flags=FL_DORMANT; check(e,CLIP,false);
    e=trigger; e.v.effects=EF_NODRAW; check(e,CLIP,false);
    e=trigger; e.v.movetype=0; assert(!SV_IsAmmoTrigger(&e));
    e=trigger; e.v.classname="weapon_pistol"; assert(!SV_IsAmmoTrigger(&e));
    e=trigger; e.v.maxs[2]=32; assert(!SV_IsAmmoTrigger(&e));
    e=trigger; svs.maxclients=8;
    check(e,CLIP,false);
    assert(push(&e,drop,NULL).allsolid && sweeps==1);
    svs.maxclients=1;
    box.allsolid=false; check(e,CLIP,false);
    assert(push(&e,drop,NULL).fraction==1 && sweeps==1);
    box.allsolid=true;
    point.startsolid=true; check(e,CLIP,false);
    assert(push(&e,drop,NULL).allsolid);
    point.startsolid=false; point.allsolid=true; check(e,CLIP,false);
    point.allsolid=false; point.fraction=1; check(e,CLIP,false);
    point.fraction=.25f; point.plane.normal[2]=.5f; check(e,CLIP,false);
}
"""


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        program = Path(temp) / "ammo"
        subprocess.run([os.environ.get("CC", "cc"), "-std=c99", "-Wall", "-Wextra",
                        "-Werror", "-x", "c", "-", "-o", program],
                       input=FIXTURE + engine_code() + CHECKS, text=True, check=True)
        subprocess.run([program], check=True)
    print("Campaign ammo collision and save recovery checks passed.")
