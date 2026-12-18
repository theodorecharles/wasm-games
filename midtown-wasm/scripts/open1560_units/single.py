"""Single-player startup, reset, race controls and waypoints from pinned Open1560.

The original 32-bit record offsets identify fields, not standalone addresses.
asNode and the player differ in standalone builds. Use typed members throughout.
"""

from hashlib import sha256
import re

_ASM = "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c"


def _waypoints(source):
    old = "    u8 gap20[0x8C];"
    if source.count(old) != 1 or source.count('#include "arts7/node.h"') != 1:
        raise ValueError("Unexpected mmWaypoints layout")
    source = source.replace('#include "arts7/node.h"', '#include "arts7/node.h"\n#include "data7/str.h"\n#include "vector7/vector2.h"\n#include "vector7/vector3.h"')
    return source.replace(old, """    i32 Mode;
    i32 field_24;
    i32 Current;
    i32 Count;
    i32 field_30;
    i32 HitRoom;
    i32 field_38, field_3C, field_40, field_44, field_48;
    i32 LastGoal;
    f32 field_50;
    i32 Cleared;
    i32 Progress;
    Vector3* Positions;
    Vector2* GateLeft;
    Vector2* GateRight;
    Vector3 Start;
    Vector2 StartLeft, StartRight;
    f32 StartAngle;
    class mmWaypointObject** Points;
    mmWaypointObject* Finish;
    mmPlayer* Player;
    class AudSound* WaypointSound;
    i32 field_98;
    class AudSound* LastWaypointSound;
    class mmVoiceCommentary* Commentary;
    string Messages;""")


def _icons(source):
    old = "    u8 gap20[0x3C];"
    if source.count(old) != 1:
        raise ValueError("Unexpected mmIcons layout")
    source = source.replace('#include "arts7/node.h"', '#include "arts7/node.h"\n#include "agiworld/meshrend.h"')
    return source.replace(old, """    agiMeshCardInfo Arrow, Icon;
    agiTexDef* Texture;
    i32 Count;
    f32 NearDistanceSquared;
    f32 FarDistanceSquared;
    Matrix34* Transform;
    OppIconInfo* Opponents;
    i32 Mode;""")


def _race_data(source):
    old = "    u8 gap0[0x4B4];"
    if source.count(old) != 1:
        raise ValueError("Unexpected mmRaceData layout")
    return source.replace(old, """    static constexpr i32 Capacity = 15;
    struct Settings
    {
        i32 field_4[Capacity];
        i32 Laps[Capacity];
        i32 Opponents[Capacity];
        i32 Cops[Capacity];
        i32 TimeOfDay[Capacity];
        i32 Weather[Capacity];
        f32 PedDensity[Capacity];
        f32 AmbientDensity[Capacity];
        f32 TimeLimit[Capacity];
        f32 Difficulty[Capacity];
    };
    i32 RaceCount {};
    Settings Races[2] {};""")


PORTS = {
    "mmcityinfo/racedata.h": ("aef39c4aa4aa62e6ebdf889ead2698a834f2a71982e3c3b8c8c13d3f3ed80a3b", _race_data),
    "mmgame/waypoints.h": ("be55087f496c0f2549e8d833d2383b368c3ba55d9e634d32f9b3ef09bb42b4ba", _waypoints),
    "mmgame/icons.h": ("3c88487a884e3f2a0c4286a1e7e86504419cd14f73a42cf36b4a51d1ae479bd2", _icons),
}


def _strings(assembly):
    # Keep the ID sequence from the assembly and use Open1560's active locale.
    strings = assembly.split("?InitGameStrings@mmGame@@UAEXXZ PROC PUBLIC\n", 1)[1].split(
        "?InitGameStrings@mmGame@@UAEXXZ ENDP", 1)[0]
    ids = [int(value, 16) for value in re.findall(
        r"push ([0-9A-F]+)h\n    call \?AngelReadString@@", strings)]
    separators = re.findall(r"push offset (asc_[0-9A-F]+)", strings)
    if (ids != list(range(35, 51)) or len(separators) != 14
            or not all(f"{name} db '|',0\n" in assembly for name in separators)):
        raise ValueError("Unexpected game string table")
    parts = ["void mmGame::InitGameStrings()", "{"]
    for key, values in (("OpponentNames", ids[:8]), ("FinishMessages", ids[8:])):
        parts.append(f"    {key}.Init(100);")
        parts.append(f"    {key} = LOC_STR(MM_IDS_{values[0]});")
        for value in values[1:]:
            parts.extend((f'    {key} += "|";', f"    {key} += LOC_STR(MM_IDS_{value});"))
    return "\n".join(parts) + "\n}\n"


def _checksum(assembly):
    # The game uses its own reflected polynomial. Recover it from entry
    # 128 and verify it against the entire supplied lookup table.
    block = assembly.split("sym_643A68 dd 0\n", 1)[1].split("\nALIGN 4", 1)[0]
    values = [0] + [int(x, 16) for x in re.findall(r"dd ([0-9A-F]+)h", block)]
    if len(values) != 256:
        raise ValueError("Unexpected profile checksum table")
    for index, expected in enumerate(values):
        value = index
        for _ in range(8):
            value = (value >> 1) ^ (values[128] if value & 1 else 0)
        if value != expected:
            raise ValueError("Unexpected profile checksum polynomial")
    return _PROFILE.replace("@POLYNOMIAL@", f"0x{values[128]:08X}u")


def generate(assembly: str) -> str:
    if sha256(assembly.encode("utf-8")).hexdigest() != _ASM:
        raise ValueError("Expected pinned Open1560 game.asm for single player")
    return _HEADERS + _strings(assembly) + _RANDOM + _STARTUP + _WAYPOINTS + _GAMEPLAY + _RACES + _checksum(assembly)


_HEADERS = r"""// Translated from pinned GPL-3.0 Open1560 game.asm.
#include "midtown.h"
#include "arts7/sim.h"
#include "localize/localize.h"
#include "memory/allocator.h"
#include "mmai/aiIntersection.h"
#include "mmai/aiMap.h"
#include "mmai/aiPath.h"
#include "mmai/aiVehicleOpponent.h"
#include "mmcityinfo/citylist.h"
#include "mmcityinfo/crc.h"
#include "mmcityinfo/playerdata.h"
#include "mmcityinfo/racedata.h"
#include "mmcityinfo/state.h"
#include "mmdyna/isect.h"
#include "mmgame/gamesingle.h"
#include "mmgame/player.h"
#include "mmgame/singleblitz.h"
#include "mmgame/singlecircuit.h"
#include "mmgame/waypoints.h"
#include "mmgame/wphud.h"
#include "mmgame/wpobject.h"
#include "mminput/input.h"
#include "mmnetwork/network.h"
#include "mmphysics/phys.h"
#include "stream/fsystem.h"
#include "stream/stream.h"
#include "profile_write.h"
#include "vector7/randmath.h"
#include <cstddef>
#include <cstdlib>
#include <cstdio>
#include <cstring>
#include <limits>

static_assert(sizeof(mmWaypoints) == sizeof(asNode) + 0x8C);
static_assert(sizeof(mmIcons) == sizeof(asNode) + 0x3C);
static_assert(offsetof(mmStatePack, TimeLimit) == 0x110);
static_assert(offsetof(mmStatePack, DisableDamage) == 0x118);
static_assert(offsetof(mmIntersection, Position) == 0x80);
static_assert(offsetof(aiPath, NumLanes) == 0x10);
static_assert(offsetof(mmStatePack, EventId) == 0x30);
static_assert(offsetof(mmStatePack, UnlockAllRaces) == 0x60);
static_assert(IOID_WYPTN == 23 && IOID_WYPTP == 24);

"""


_RANDOM = r"""
// The LCG wraps modulo 2^32, including for a negative seed.
static u32 AdvanceSeed(i32 seed)
{
    return static_cast<u32>(seed) * 214013u + 0x269EC3u;
}

i32 irand(i32 seed)
{
    return static_cast<i32>((AdvanceSeed(seed) >> 16) & 0x7fffu);
}

i32 irand()
{
    if (LogRandomCalls)
        LogRandomCalls();
    const u32 next = AdvanceSeed(gRandSeed);
    gRandSeed = mem::bit_cast<i32>(next);
    return static_cast<i32>((next >> 16) & 0x7fffu);
}

f32 frand()
{
    return static_cast<f32>(irand()) * (1.0f / 32768.0f);
}
"""


_STARTUP = r"""
void mmGame::RespawnXYZ(Vector3& position, f32& heading)
{
    heading = 0.0f;
    if (!HasAIMap)
    {
        position = Vector3(0.0f, 20.0f, 0.0f);
        return;
    }
    if (NETMGR.InSession())
        gRandSeed = mem::bit_cast<i32>(static_cast<u32>(NETMGR.LocalPlayerID()) * static_cast<u32>(gRandSeed));
    else
        gRandSeed = static_cast<i32>(Sim()->GetElapsed());
    position = Vector3(0.0f, 2.0f, 0.0f);
    frand();
    const i32 count = AIMAP.NumIntersections;
    const i32 index = static_cast<i32>(static_cast<double>(frand()) * count);
    if (count <= 0)
        return;
    aiIntersection* intersection = AIMAP.Intersection(index);
    if (!intersection)
        return;
    for (i32 i = 0; i < intersection->NumSinkPaths; ++i)
    {
        auto* path = intersection->SinkPath(i);
        if (!path || path->NumLanes >= 4)
            return;
    }
    position = intersection->Pos;
}

static bool FindResetSurface(mmCar& car, mmIntersection& hit)
{
    Vector3 from = car.GetICS()->Matrix.m3;
    Vector3 to = from;
    from.y += 2.0f;
    to.y -= 10.0f;
    hit.InitSegment(from, to, nullptr, 2, 0);
    return PHYS.Collide(&hit, 1, 0, 0);
}

void mmGame::CollideAIOpponents()
{
    mmIntersection hit;
    const i32 count = AIMAP.NumOpponents;
    for (i32 i = 0; i < count; ++i)
    {
        auto& car = AIMAP.Opponent(i)->Car;
        if (FindResetSurface(car, hit))
        {
            car.Sim.SetResetPos(hit.Position);
            car.Reset();
        }
    }
}

void mmGame::InitOtherPlayers()
{
    mmIntersection hit;
    if (FindResetSurface(Player->Car, hit))
    {
        ResetPosition = hit.Position;
        Player->Car.Sim.SetResetPos(ResetPosition);
        Player->Car.Reset();
    }
    CollideAIOpponents();
}

void mmGame::Reset()
{
    HitWaterTimer = 0.0f;
    ShowResults = false;
    if (NextHudMode != -1)
    {
        Player->HudMap.SetMode(NextHudMode);
        NextHudMode = -1;
    }
    asNode::Reset();
    if (!MMSTATE.NetworkStatus)
        CollideAIOpponents();
}

void mmGameSingle::InitOtherPlayers()
{
    if (MMSTATE.GameMode == mmGameMode::Cruise)
    {
        RespawnXYZ(ResetPosition, RespawnPosition);
        Player->Car.Sim.SetResetPos(ResetPosition);
        Player->Car.Sim.ResetRotation = RespawnPosition;
        Player->Car.Reset();
    }
    else if (MMSTATE.GameMode == mmGameMode::Checkpoint)
        mmGame::InitOtherPlayers();
}

void mmSingleBlitz::InitOtherPlayers() { mmGame::InitOtherPlayers(); }
void mmSingleCircuit::InitOtherPlayers() { mmGame::InitOtherPlayers(); }

// The three single-player implementations use identical player and AI rules.
static void SetRacers(mmCar& player, bool enabled)
{
    player.EnableDriving(enabled);
    player.Sim.EnableDamage = enabled && !MMSTATE.DisableDamage;
    for (i32 i = 0; i < AIMAP.NumOpponents; ++i)
    {
        auto& opponent = AIMAP.Opponent(i)->Car;
        opponent.EnableDriving(enabled);
        opponent.Sim.EnableDamage = enabled;
    }
}

void mmGameSingle::DisableRacers()    { SetRacers(Player->Car, false); }
void mmSingleBlitz::DisableRacers()   { SetRacers(Player->Car, false); }
void mmSingleCircuit::DisableRacers() { SetRacers(Player->Car, false); }
void mmGameSingle::EnableRacers()     { SetRacers(Player->Car, true); }
void mmSingleBlitz::EnableRacers()    { SetRacers(Player->Car, true); }
void mmSingleCircuit::EnableRacers()  { SetRacers(Player->Car, true); }
"""


_WAYPOINTS = r"""
void mmWaypoints::GetStart(Vector3& out)
{
    out = Count > 0 ? Start : Vector3(0.0f, 0.0f, 0.0f);
}

f32 mmWaypoints::GetStartAngle()
{
    return Points ? StartAngle : 0.0f;
}

void mmWaypoints::GetWaypoint(i32 index, Vector3& out)
{
    out = index >= 0 && index < Count ? Points[index]->Position : Vector3(0.0f, 0.0f, 0.0f);
}

f32 mmWaypoints::GetHeading(i32 index)
{
    // The original heading field is declared i32, but loaded with FLD.
    return index >= 0 && index < Count ? mem::bit_cast<f32>(Points[index]->Heading) : 0.0f;
}

i32 mmWaypoints::GetHitRoom(i32 index)
{
    return Points[index]->HitId;
}

void mmWaypoints::SetCurrentGoals(i32 index)
{
    if (Count <= 0)
        return;
    Current = index <= 0 ? 0 : index < Count ? index : Count - 1;
    HitRoom = GetHitRoom(Current);
}

void mmWaypoints::CycleCurrentWaypoint(i32 direction)
{
    if (Count <= 0)
        return;
    if (Cleared == Count - 1)
    {
        Current = Count - 1;
        return;
    }
    // Only intermediate checkpoints may be selected manually. Bound the
    // scan for malformed courses with no selectable points.
    const i32 step = direction == 1 ? 1 : -1;
    i32 index = Current;
    for (i32 n = 0; n < Count - 2; ++n)
    {
        index += step;
        if (index <= 0 || index >= Count - 1)
            index = step == 1 ? 1 : Count - 2;
        if (!Points[index]->Initialized)
        {
            SetCurrentGoals(index);
            return;
        }
        if (index == Current)
            return;
    }
}

void mmWaypoints::GetNextWaypoint() { CycleCurrentWaypoint(1); }
void mmWaypoints::GetLastWaypoint() { CycleCurrentWaypoint(0); }
"""


_GAMEPLAY = r"""
static void WaypointInput(mmWaypoints* points, i32 key)
{
    if (!points || points->Mode != 2)
        return;
    if (key == IOID_WYPTN)
        points->GetNextWaypoint();
    else if (key == IOID_WYPTP)
        points->GetLastWaypoint();
}

void mmGameSingle::UpdateGameInput(i32 key) { WaypointInput(Waypoints, key); }
void mmSingleBlitz::UpdateGameInput(i32 key) { WaypointInput(Waypoints, key); }

void mmGameSingle::InitHUD()
{
    if (MMSTATE.GameMode == mmGameMode::Checkpoint)
    {
        if (Waypoints)
            Player->Hud.WpHud->Init(Waypoints->Count - 1, &Waypoints->Progress, &Waypoints->Current, 1);
        Icons.NearDistanceSquared = 1600.0f;
    }
    Player->Hud.StopTimers();
    Player->Hud.Reset();
}

void mmSingleBlitz::InitHUD()
{
    if (Waypoints)
        Player->Hud.WpHud->Init(Waypoints->Count - 1, &Waypoints->Progress, &Waypoints->Current, 0);
    Player->Hud.BlitzTimer.StartTime = BlitzCheatTime ? static_cast<f32>(BlitzCheatTime) : MMSTATE.TimeLimit;
    Player->Hud.StopTimers();
    Player->Hud.Reset();
}

void mmSingleCircuit::InitHUD()
{
    if (Waypoints)
        Player->Hud.SetWPCleared(0, Waypoints->Count);
    Player->Hud.StopTimers();
    Player->Hud.Reset();
    Icons.NearDistanceSquared = 400.0f;
}

void mmSingleCircuit::HitWaterHandler()
{
    auto& sim = Player->Car.Sim;
    Vector3 savedPosition = sim.ResetPosition;
    const f32 savedRotation = sim.ResetRotation;
    Vector3 recovery;
    Waypoints->GetWaypoint(Waypoints->LastGoal, recovery);
    sim.ResetRotation = Waypoints->GetHeading(Waypoints->LastGoal) * -ARTS_DEG_TO_RAD;
    sim.SetResetPos(recovery);
    const i32 score = Player->Score;
    Player->Reset();
    sim.SetResetPos(savedPosition);
    sim.ResetRotation = savedRotation;
    Player->Score = score;
}
"""


_RACES = r"""
static_assert(sizeof(mmRaceData) == 0x4B4);
static_assert(offsetof(mmRaceData, Races) == 4 && sizeof(mmRaceData::Settings) == 0x258);
static_assert(offsetof(mmRaceData::Settings, Laps) == 0x3C);
static_assert(offsetof(mmRaceData::Settings, PedDensity) == 0x168);
static_assert(offsetof(mmRaceData::Settings, Difficulty) == 0x21C);

mmRaceData::mmRaceData() = default;

i32 mmRaceData::Load(char* name)
{
    auto input = OpenFile(name, "race", ".csv", 0, "race data");
    if (!input)
    {
        Errorf("RaceData::Can't open %s", name);
        return 0;
    }

    RaceCount = 0;
    char line[256];
    input->Gets(line, sizeof(line)); // Header
    while (input->Gets(line, sizeof(line)))
    {
        // Two sets of ten columns after the event name, one per skill.
        // Never overrun a column or pass a missing token to the C library.
        char* start = std::strtok(line, ",");
        if (!start || RaceCount >= Capacity)
            return 0;
        for (auto& settings : Races)
        {
            const char* row[10];
            for (auto& field : row)
            {
                field = std::strtok(nullptr, ",\r\n");
                if (!field)
                    return 0;
            }
            const auto number = [](const char* text) {
                const long value = std::strtol(text, nullptr, 10);
                if (value > std::numeric_limits<i32>::max())
                    return std::numeric_limits<i32>::max();
                if (value < std::numeric_limits<i32>::min())
                    return std::numeric_limits<i32>::min();
                return static_cast<i32>(value);
            };
            settings.field_4[RaceCount] = number(row[0]);
            settings.TimeOfDay[RaceCount] = number(row[1]);
            settings.Weather[RaceCount] = number(row[2]);
            settings.Opponents[RaceCount] = number(row[3]);
            settings.Cops[RaceCount] = number(row[4]);
            settings.AmbientDensity[RaceCount] = static_cast<f32>(std::atof(row[5]));
            settings.PedDensity[RaceCount] = static_cast<f32>(std::atof(row[6]));
            settings.Laps[RaceCount] = number(row[7]);
            settings.TimeLimit[RaceCount] = static_cast<f32>(std::atof(row[8]));
            settings.Difficulty[RaceCount] = static_cast<f32>(std::atof(row[9]));
        }
        ++RaceCount;
    }
    return 1;
}

i32 mmRaceData::GetNumRaces() { return RaceCount; }

i32 mmRaceData::GetNumLaps(i32 event, mmSkillLevel skill)
{
    return event >= 0 && event < RaceCount ? Races[skill != mmSkillLevel::Amateur].Laps[event] : 0;
}

i32 mmRaceData::GetNumOpponents(i32 event, mmSkillLevel skill)
{
    return event >= 0 && event < RaceCount ? Races[skill != mmSkillLevel::Amateur].Opponents[event] : 0;
}

i32 mmRaceData::GetNumCops(i32 event, mmSkillLevel skill)
{
    return event >= 0 && event < RaceCount ? Races[skill != mmSkillLevel::Amateur].Cops[event] : 0;
}

i32 mmRaceData::GetTimeOfDay(i32 event, mmSkillLevel skill)
{
    return event >= 0 && event < RaceCount ? Races[skill != mmSkillLevel::Amateur].TimeOfDay[event] : 0;
}

i32 mmRaceData::GetWeather(i32 event, mmSkillLevel skill)
{
    return event >= 0 && event < RaceCount ? Races[skill != mmSkillLevel::Amateur].Weather[event] : 0;
}

f32 mmRaceData::GetAmbientDensity(i32 event, mmSkillLevel skill)
{
    return event >= 0 && event < RaceCount ? Races[skill != mmSkillLevel::Amateur].AmbientDensity[event] : 0;
}

f32 mmRaceData::GetPedDensity(i32 event, mmSkillLevel skill)
{
    return event >= 0 && event < RaceCount ? Races[skill != mmSkillLevel::Amateur].PedDensity[event] : 0;
}

f32 mmRaceData::GetTimeLimit(i32 event, mmSkillLevel skill)
{
    return event >= 0 && event < RaceCount ? Races[skill != mmSkillLevel::Amateur].TimeLimit[event] : 0;
}

f32 mmRaceData::GetDifficulty(i32 event, mmSkillLevel skill)
{
    return event >= 0 && event < RaceCount ? Races[skill != mmSkillLevel::Amateur].Difficulty[event] : 0;
}

static bool ProfileSavePath(char (&path)[256], const char* dir, const char* name)
{
    if (!name)
        return false;
    const int length = *dir ? std::snprintf(path, sizeof(path), "%s\\%s.sav", dir, name)
                            : std::snprintf(path, sizeof(path), "%s.sav", name);
    return length >= 0 && static_cast<usize>(length) < sizeof(path);
}

i32 mmPlayerData::Save(char* name, i32 binary)
{
    if (binary)
        return SaveBinary(name);
    char path[256];
    return ProfileSavePath(path, FilePath, name) && mmInfoBase::Save(path);
}

static void AdvanceRace(mmGame& game, i32 count, mmGameMode mode)
{
    const i32 current = MMSTATE.EventId;
    // The debug restart path decrements zero to -1 before calling NextRace.
    if (current < -1 || count <= 0 || current == count - 1 || current == std::numeric_limits<i32>::max())
        return;
    i32 next = current + 1;
    if (mode == mmGameMode::Checkpoint && MMSTATE.UnlockAllRaces != 1)
    {
        if (next >= count || (game.IsChicago && !MMCURRPLAYER.GetCheckpointProgress(next)))
            return;
    }
    else
        next %= count;

    if (next == current || !game.RaceData || next >= game.RaceData->GetNumRaces())
        return;
    MMSTATE.EventId = next;
    if (MMCURRPLAYER.Loaded)
    {
        MMCURRPLAYER.LastGamePicked = static_cast<i32>(MMSTATE.GameMode);
        MMCURRPLAYER.LastRacePicked = next;
        MMCURRPLAYER.Save(MMCURRPLAYER.GetFileName(), 1);
    }

    const auto skill = MMSTATE.Difficulty;
    auto& race = *game.RaceData.get();
    MMSTATE.MaxOpponents = static_cast<f32>(race.GetNumOpponents(next, skill));
    MMSTATE.CopDensity = static_cast<f32>(race.GetNumCops(next, skill));
    if (mode == mmGameMode::Circuit)
        MMSTATE.PedDensity = race.GetPedDensity(next, skill);
    MMSTATE.AmbientDensity = race.GetAmbientDensity(next, skill);
    MMSTATE.TimeOfDay = static_cast<mmTimeOfDay>(race.GetTimeOfDay(next, skill));
    MMSTATE.Weather = static_cast<mmWeather>(race.GetWeather(next, skill));
    MMSTATE.TimeLimit = race.GetTimeLimit(next, skill);
    MMSTATE.NumLaps = mode == mmGameMode::Checkpoint ? 1 : race.GetNumLaps(next, skill);
    MMSTATE.RaceDifficulty = race.GetDifficulty(next, skill);
    MMSTATE.GameState = mmGameState::Drive;
}

void mmGameSingle::NextRace()
{
    AdvanceRace(*this, CityList()->GetCurrentCity()->CheckpointCount, mmGameMode::Checkpoint);
}

void mmSingleBlitz::NextRace()
{
    ALLOCATOR.SanityCheck();
    AdvanceRace(*this, CityList()->GetCurrentCity()->BlitzCount, mmGameMode::Blitz);
}

void mmSingleCircuit::NextRace()
{
    AdvanceRace(*this, CityList()->GetCurrentCity()->CircuitCount, mmGameMode::Circuit);
}
"""


_PROFILE = r"""
ulong UpdateCrc(u8* data, u32 length)
{
    static u32 state = 0xffffffffu;
    if (!data)
        state = 0xffffffffu;
    else
    {
        for (u32 i = 0; i < length; ++i)
        {
            state ^= data[i];
            for (i32 bit = 0; bit < 8; ++bit)
                state = (state >> 1) ^ ((state & 1) ? @POLYNOMIAL@ : 0u);
        }
    }
    return ~state;
}

// Both the checksum and serialization visit the same non-contiguous
// fields. In a record the final two 32-bit words occur in reverse order.
template <class Visitor>
static bool VisitRecord(mmPlayerRecord& record, Visitor visit)
{
    static_assert(sizeof(record.gap88) == 0x5C);
    return visit(record.gap88, 4) && visit(record.gap88 + 4, 80) &&
        visit(record.gap88 + 0x58, 4) && visit(record.gap88 + 0x54, 4);
}

template <class Visitor>
static bool VisitPlayer(mmPlayerData& player, Visitor visit)
{
    static_assert(sizeof(player.Difficulty) == 1 && sizeof(player.Progress) == 4);
    static_assert(sizeof(player.PlayerName) == 40 && sizeof(player.NetName) == 40 &&
        sizeof(player.FileName) == 40 && sizeof(player.LastCarPicked) == 80);
    auto field = [&](auto& value) {
        return visit(reinterpret_cast<u8*>(&value), static_cast<u32>(sizeof(value)));
    };
    return field(player.Progress) && field(player.Difficulty) && field(player.LastCarPicked) &&
        field(player.LastCarColor) && field(player.LastGamePicked) && field(player.LastRacePicked) &&
        field(player.PlayerName) && field(player.NetName) && field(player.FileName);
}

u32 mmPlayerRecord::ComputeCRC()
{
    u32 crc = UpdateCrc(nullptr, 0);
    VisitRecord(*this, [&](u8* bytes, u32 length) {
        crc = UpdateCrc(bytes, length);
        return true;
    });
    return crc;
}

u32 mmPlayerData::ComputeCRC()
{
    u32 crc = UpdateCrc(nullptr, 0);
    VisitPlayer(*this, [&](u8* bytes, u32 length) {
        crc = UpdateCrc(bytes, length);
        return true;
    });
    return crc;
}

i32 mmPlayerRecord::SaveBinary(Stream* output)
{
    if (!output)
        return 0;
    const u32 crc = ComputeCRC();
    return output->Write(&crc, 4) == 4 && VisitRecord(*this, [output](u8* bytes, u32 length) {
        return output->Write(bytes, length) == static_cast<isize>(length);
    });
}

i32 mmPlayerData::SaveBinary(char* name)
{
    char path[256];
    if (!ProfileSavePath(path, FilePath, name))
        return 0;
    mm1::ProfileOutput output {path};
    if (!output)
        return 0;
    const u32 crc = ComputeCRC();
    Type = 1;
    if (output->Write(&Type, 4) != 4 || output->Write(&crc, 4) != 4 ||
        !VisitPlayer(*this, [&](u8* bytes, u32 length) {
            return output->Write(bytes, length) == static_cast<isize>(length);
        }))
        return 0;
    auto records = [&](mmPlayerRecord (&items)[12]) {
        const i32 count = 12;
        if (output->Write(&count, 4) != 4)
            return false;
        for (auto& record : items)
            if (!record.SaveBinary(output.get()))
                return false;
        return true;
    };
    // Eight header bytes, 217 player bytes and three tables containing
    // twelve 96-byte records after each four-byte count.
    constexpr isize bytes = 8 + 217 + 3 * (4 + 12 * 96);
    return records(CheckpointRecords) && records(CircuitRecords) && records(BlitzRecords)
        && output.commit(bytes);
}
"""
