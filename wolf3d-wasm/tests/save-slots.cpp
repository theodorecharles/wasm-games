#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <initializer_list>
#include <unistd.h>

// Use the production writer, validator and transaction logic with compact
// fixture types. Vary record sizes across the 512-byte checksum boundary.
using word = uint16_t;
using byte = uint8_t;
using boolean = bool;
constexpr int MAPSIZE = 64, MAXACTORS = 150, MAXSTATS = 400;
#ifdef SPEAR
constexpr int LRpack = 20;
#else
constexpr int LRpack = 8;
#endif
struct LRstruct { int value[4]; } LevelRatios[LRpack];
struct statetype { int value; } s_player, s_grdstand;
struct objtype { int active; statetype *state; objtype *next; };
struct statobj_t { byte *visspot; } statobjlist[MAXSTATS], *laststatobj = statobjlist + 4;
int gamestate, pwallstate, pwalltile, pwallx, pwally, pwalldir, pwallpos, lastgamemusicoffset;
const int ac_badobject = -1;
objtype objlist[MAXACTORS], *player = objlist, *actorat[MAPSIZE][MAPSIZE];
byte tilemap[MAPSIZE][MAPSIZE], areaconnect[100], areabyplayer[10], spotvis[MAPSIZE][MAPSIZE];
byte doorposition[100], doorobjlist[1000];
bool ISPOINTER(objtype *p) { return p != nullptr; }
void DiskFlopAnim(int, int) {}
bool allowCommit = true, reported = false;
bool WolfWebCommit(const char *temp, const char *path) {
    return allowCommit && rename(temp,path) == 0;
}
void Message(const char *) { reported = true; }
void IN_Ack() {}
#include "save-production.h"

int main() {
    const char *path = "testslot";
    player->state = &s_player;
    objlist[1].state = &s_grdstand;
    player->next = &objlist[1];
    actorat[1][1] = player;
    for (auto &row : tilemap)
        for (int i = 0; i < MAPSIZE; ++i) row[i] = byte(3*i+1);
    for (auto &stat : statobjlist) stat.visspot = &spotvis[1][1];
    assert(WolfWebSaveSlot(path, "old", 0, 0));
    allowCommit = false;
    assert(!WolfWebSaveSlot(path, "new", 0, 0));
    assert(reported && access("testslot.pending", F_OK) == -1);
    allowCommit = true;
    auto checkSlot = [&](bool valid) {
        FILE *file = fopen(path, "rb");
        char title[32];
        assert(WolfWebCheckSlot(file, title) == valid);
        if (valid) assert(!strcmp(title, "old") && ftell(file) == 32);
        fclose(file);
    };
    checkSlot(true);
    assert(!WolfWebCheckSlot(nullptr, nullptr));
    auto corrupt = [&](long offset, byte value, int bytes) {
        assert(WolfWebSaveSlot(path, "old", 0, 0));
        FILE *file = fopen(path, "r+b");
        assert(file && !fseek(file, offset, SEEK_SET));
        while (bytes--) assert(fputc(value, file) == value);
        assert(!fclose(file));
        checkSlot(false);
    };
    corrupt(0, 'x', 32);
    corrupt(32, 1, 1);
    const long marker = 32 + sizeof(gamestate) + sizeof(LevelRatios) + sizeof(tilemap) +
        MAPSIZE*MAPSIZE*sizeof(word) + sizeof(areaconnect) + sizeof(areabyplayer) + 2*sizeof(objtype);
    corrupt(marker, 0, sizeof(int));
    corrupt(marker + sizeof(objtype), 255, sizeof(word));
    assert(WolfWebSaveSlot(path, "old", 0, 0));
    FILE *saved = fopen(path, "rb");
    assert(saved && !fseek(saved, 0, SEEK_END));
    const long size = ftell(saved);
    fclose(saved);
    for (long cutoff : {size-1, size-8, marker, 32L, 1L, 0L}) {
        assert(!truncate(path, cutoff));
        checkSlot(false);
    }
    std::puts("native slot validation, checksum, failed commit and truncation passed");
}
