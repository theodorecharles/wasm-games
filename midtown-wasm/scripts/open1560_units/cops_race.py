"""Open1560 Cops and Robbers local game logic. Networking stays with the owner."""

from hashlib import sha256


_ASSEMBLY = "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c"


def generate(assembly: str) -> str:
    if sha256(assembly.encode("utf-8")).hexdigest() != _ASSEMBLY:
        raise ValueError("Expected pinned Open1560 game.asm for mmMultiCR")
    return _HEADERS + _HUD + _INIT + _ROUND + _GOLD + _delivery("Hideout") + _delivery("Bank")


_HEADERS = r"""// Translated from supplied GPL-3.0 Open1560 game.asm.
#include "midtown.h"
#include "arts7/sim.h"
#include "localize/localize.h"
#include "mmai/aiMap.h"
#include "mmai/aiIntersection.h"
#include "mmai/aiPath.h"
#include "mmaudio/mmvoicecommentary.h"
#include "mmdyna/isect.h"
#include "mmphysics/phys.h"
#include "mmaudio/sound.h"
#include "mmcity/cullcity.h"
#include "mmcity/positions.h"
#include "mmcityinfo/state.h"
#include "mmcityinfo/vehinfo.h"
#include "mmcityinfo/vehlist.h"
#include "mmgame/multicr.h"
#include "mmgame/player.h"
#include "mmgame/popup.h"
#include "mmgame/wpobject.h"
#include "mmgame/wphud.h"
#include "mminput/input.h"
#include "mmnetwork/network.h"
#include "mmui/pu_results.h"
#include "vector7/randmath.h"
#include "vector7/vector4.h"
#include <cstddef>
#include <cstdio>
#include <cstring>

static_assert(offsetof(mmNetObject, Active) == offsetof(mmNetObject, IsEnabled) + sizeof(b32));
static_assert(offsetof(asInertialCS, Mass) == sizeof(asLinearCS) + sizeof(Vector3));
static_assert(sizeof(mmMultiCR::field_1EEC4) == 8 * sizeof(i32));
static_assert(offsetof(mmIntersection, Position) == 0x80);
static_assert(offsetof(aiPath, Sink) == 0x58);
static_assert(offsetof(aiIntersection, Pos) == 0x20);
"""


_HUD = r"""
// The original header exposes eight dword team flags as sixteen halfwords.
static i32 RobberTeam(const i16* flags, i32 index)
{
    i32 team;
    std::memcpy(&team, flags + index * 2, sizeof(team));
    return team;
}

static void AddPoints(i32& score, i32 points)
{
    score = static_cast<i32>(static_cast<u32>(score) + static_cast<u32>(points));
}

void mmMultiCR::Score(i32 points)
{
    AddPoints(Player->Score, points);
    if (NETMGR.IsHost() && points)
        AddPoints(TimesGoldStolen, 1);
}

void mmMultiCR::InitHUD()
{
    Vector3* positions[] {&field_1EEB0->Position, &field_1EEAC->Position, &field_1EEA8->Position};
    Player->HudMap.RegisterCopsnRobbers(positions);
    Score(0);
    auto& hud = Player->Hud;
    hud.CrHud->SetName(MMSTATE.NetName, MMSTATE.CRIsRobber);
    hud.Arrow.SetInterest(&field_1EEB0->Position);
    hud.StopTimers();
    hud.Reset();
    Icons.NearDistanceSquared = 100.0f;
    field_1EEFC.Init(true, 0.0f);
    field_1EEFC.StartTime = MMSTATE.CRTimeLimit * 60.0f;
    field_1EEFC.Reset();
    if (MMSTATE.CRLimitMode == mmCRLimitMode::Time && NETMGR.IsHost())
    {
        hud.TimerCountDown = hud.ShowTimer = true;
        hud.BlitzTimer.StartTime = MMSTATE.CRTimeLimit * 60.0f;
        hud.BlitzTimer.Reset();
        field_1EEF8 = MMSTATE.CRTimeLimit * 60.0f;
        AddChild(&field_1EEFC);
    }
}

void mmMultiCR::UpdateHUD()
{
    BlueScore = RedScore = 0;
    auto& hud = Player->Hud;
    char score[16];
    std::snprintf(score, sizeof(score), "%d", Player->Score);
    hud.SetScore(score);
    for (i32 i = 0; i < 8; ++i)
    {
        auto& object = NetObjects[i];
        if (!object.Active)
            continue;
        hud.SetScore(object.PlayerID, object.Score);
        AddPoints(RobberTeam(field_1EEC4, i) == 1 ? RedScore : BlueScore, object.Score);
    }
    if (MMSTATE.CRGameClass != mmCRGameClass::FreeForAll)
    {
        AddPoints(MMSTATE.CRIsRobber == 1 ? RedScore : BlueScore, Player->Score);
        hud.CrHud->SetBlueScore(BlueScore);
        hud.CrHud->SetRedScore(RedScore);
    }
}

void mmMultiCR::DisplayTimeWarning(i32 warning)
{
    LocString* messages[] {LOC_STRING(MM_IDS_156), LOC_STRING(MM_IDS_157), LOC_STRING(MM_IDS_158),
                           LOC_STRING(MM_IDS_159), LOC_STRING(MM_IDS_160)};
    if (warning >= 0 && warning < 5)
        Player->Hud.SetMessage(messages[warning], 2.0f, false);
}

void mmMultiCR::UpdateTimeWarning()
{
    if (MMSTATE.CRLimitMode != mmCRLimitMode::Time || !NETMGR.IsHost())
        return;
    const f32 time = Player->Hud.BlitzTimer.GetTime();
    constexpr f32 thresholds[] {1200.0f, 900.0f, 600.0f, 300.0f, 60.0f};
    for (i32 i = 0; i < 5; ++i)
    {
        if (time < thresholds[i] && field_1EEF8 > thresholds[i])
        {
            field_1EEF8 = time;
            DisplayTimeWarning(i);
            SendTimeWarning(i);
            return;
        }
    }
}

void mmMultiCR::UpdateLimit()
{
    if (MMSTATE.CRLimitMode == mmCRLimitMode::None || !NETMGR.IsHost() || GameState == 9 || GameState == 10)
        return;
    LocString* message = nullptr;
    if (MMSTATE.CRLimitMode == mmCRLimitMode::Time && field_1EEFC.GetTime() < 0.1f)
    {
        field_1EEFC.Stop();
        Player->Hud.BlitzTimer.Stop();
        Player->Hud.BlitzTimer.Time = 0.0f;
        message = LOC_STRING(MM_IDS_136);
    }
    else if (MMSTATE.CRLimitMode == mmCRLimitMode::Points)
    {
        const i32 limit = MMSTATE.CRScoreLimit;
        if (MMSTATE.CRGameClass == mmCRGameClass::FreeForAll)
        {
            if (Player->Score >= limit)
                message = LOC_STRING(MM_IDS_137);
            else if (TimesGoldStolen)
            {
                for (const auto& object : NetObjects)
                    if (object.Active && object.PlayerID != NETMGR.LocalPlayerID() && object.Score >= limit)
                    {
                        message = LOC_STRING(MM_IDS_138);
                        break;
                    }
            }
        }
        else if (TimesGoldStolen && (BlueScore >= limit || RedScore >= limit))
            message = LOC_STRING(MM_IDS_139);
    }
    if (message)
    {
        Player->Hud.SetMessage(message, 3.0f, false);
        NETMGR.SealSession();
        SendLimitReached(MMSTATE.CRLimitMode == mmCRLimitMode::Time ? 1 : 2);
        GameStateWait = 3.0f;
        GameState = 9;
    }
}

void mmMultiCR::FillResults()
{
    UpdateHUD();
    auto& results = *Popup->Results;
    i32 start = 1;
    if (MMSTATE.CRGameClass != mmCRGameClass::FreeForAll)
    {
        const bool cops = MMSTATE.CRGameClass == mmCRGameClass::CopsRobbers;
        if (BlueScore >= RedScore)
        {
            results.AddName(1, cops ? LOC_STR(MM_IDS_140) : LOC_STR(MM_IDS_142), BlueScore);
            results.AddName(2, cops ? LOC_STR(MM_IDS_141) : LOC_STR(MM_IDS_143), RedScore);
        }
        else
        {
            results.AddName(1, cops ? LOC_STR(MM_IDS_144) : LOC_STR(MM_IDS_147), RedScore);
            results.AddName(2, cops ? LOC_STR(MM_IDS_145) : LOC_STR(MM_IDS_146), BlueScore);
        }
        start = 3;
    }
    // Preserve local-first ties and network slot order for equal scores. The
    // original counted earlier slots regardless of score, overwriting rows
    // whenever a higher-scoring remote occupied a later slot.
    i32 localRank = start;
    for (const auto& object : NetObjects)
        if (object.Active && object.PlayerID != NETMGR.LocalPlayerID() && object.Score > Player->Score)
            ++localRank;
    results.AddName(localRank, MMSTATE.NetName, Player->Score);
    for (i32 i = 0; i < 8; ++i)
    {
        auto& object = NetObjects[i];
        if (!object.Active || object.PlayerID == NETMGR.LocalPlayerID())
            continue;
        i32 rank = start + (object.Score <= Player->Score);
        for (i32 j = 0; j < 8; ++j)
        {
            const auto& other = NetObjects[j];
            if (other.Active && other.PlayerID != NETMGR.LocalPlayerID() &&
                (other.Score > object.Score || (other.Score == object.Score && j < i)))
                ++rank;
        }
        results.AddName(rank, const_cast<char*>(object.GetNodeName()), object.Score);
    }
}
"""


_INIT = r"""
namespace
{
struct CRPlayerData
{
    char Vehicle[80];
    i32 Variant;
    i32 StartPosition;
    i32 Robber;
    u8 Reserved[80];
    i32 Ready;
    i32 Eligible;
};
static_assert(sizeof(CRPlayerData) == 0xB4);
static_assert(offsetof(CRPlayerData, Robber) == 0x58 && offsetof(CRPlayerData, Ready) == 0xAC);
}

void mmMultiCR::InitMyPlayer()
{
    Player.reset(new mmPlayer);
    Player->EnableRegen(true);
    Player->Car.Sim.OnImpact = Callback([this] { ImpactCallback(); });
    if (MMSTATE.CRGameClass == mmCRGameClass::FreeForAll)
    {
        auto* info = VehicleListPtr->GetVehicleInfo(MMSTATE.CarName);
        MMSTATE.CRIsRobber = !(info->Flags & VEH_INFO_FLAG_SIREN);
        CRPlayerData data {};
        if (NETMGR.GetPlayerData(NETMGR.LocalPlayerID(), &data, sizeof(data)))
        {
            data.Robber = MMSTATE.CRIsRobber;
            NETMGR.SetPlayerData(NETMGR.LocalPlayerID(), &data, sizeof(data));
        }
    }
}

void mmMultiCR::ChangePlayerData()
{
    CRPlayerData data {};
    if (NETMGR.GetPlayerData(NETMGR.LocalPlayerID(), &data, sizeof(data)))
    {
        data.Ready = 1;
        NETMGR.SetPlayerData(NETMGR.LocalPlayerID(), &data, sizeof(data));
    }
}

void mmMultiCR::InitNetworkPlayers()
{
    const i32 count = NETMGR.GetPlayers(nullptr);
    field_1E58C = 0;
    std::memset(field_1EEC4, 0, sizeof(field_1EEC4));
    field_1EEE4 &= ~0x400;
    ClearNetObjects();
    BootStrapCars();
    ResetPosition = Vector3(0, 0, 0);
    for (i32 i = 0; i < count && i < 8; ++i)
    {
        CRPlayerData data {};
        if (!NETMGR.GetEnumPlayerData(i, &data, sizeof(data)))
            continue;
        if (NETMGR.GetPlayerID(i) == NETMGR.LocalPlayerID())
        {
            Vector3 position(0, 0, 0);
            f32 heading = 0;
            RespawnXYZ(position, heading);
            if (!position.x && !position.y && !position.z)
                StartXYZ(data.StartPosition, position, ResetPosition, heading, 0.0f);
            auto& car = Player->Car;
            car.Sim.SetResetPos(position);
            car.Sim.ResetRotation = heading;
            car.Reset();
            PlayerObject.SetCar(&car);
            PlayerObject.PlayerID = NETMGR.LocalPlayerID();
            if (MMSTATE.CRIsRobber == 1)
                field_1EEE4 |= 0x400;
            continue;
        }
        if (NETMGR.IsHost() && data.Ready)
            continue;
        Cars[i] = new mmCar;
        auto& object = NetObjects[i];
        data.Vehicle[sizeof(data.Vehicle) - 1] = 0;
        object.Init(Cars[i], data.Vehicle, data.Variant, NETMGR.GetPlayerID(i), NETMGR.GetEnumPlayer(i));
        Vector3 position(0, 50, 0);
        Cars[i]->Sim.SetResetPos(position);
        Cars[i]->Sim.Reset();
        object.SetActive(true);
        if (data.Ready != 1 && data.Eligible != 1)
        {
            object.Deactivate();
            continue;
        }
        object.IsEnabled = true;
        const i32 team = data.Robber == 1;
        if (MMSTATE.CRGameClass != mmCRGameClass::FreeForAll)
            OppIcons[i].Color = team ? 0xFFEF0000u : 0xFF0000EFu;
        OppIcons[i].Enabled = true;
        std::memcpy(field_1EEC4 + 2 * i, &team, sizeof(team));
    }
    RegisterMapNetObjects(1);
    for (i32 i = 0; i < 8; ++i)
    {
        if (NetObjects[i].Active)
            continue;
        Cars[i] = new mmCar;
        NetObjects[i].Init(Cars[i], VehicleListPtr->GetVehicleInfo(0)->BaseName, 0, 0, "empty");
        NetObjects[i].Deactivate();
        NetObjects[i].SetActive(false);
    }
}

void mmMultiCR::UpdateGameInput(i32 key)
{
    if (!Player->Car.Model.HasSiren())
        return;
    if (key == IOID_WYPTN)
        Player->Car.StartSiren();
    else if (key == IOID_WYPTP)
        Player->Car.StopSiren();
}

void mmMultiCR::FondleCarMass(mmCar* car, f32 amount)
{
    car->Sim.ICS.Mass += amount;
}
"""


_ROUND = r"""
i32 mmMultiCR::LoadCSV(char* directory)
{
    char path[128];
    const int length = std::snprintf(path, sizeof(path), "race\\%s\\copswaypoints.csv", directory);
    if (length < 0 || length >= static_cast<int>(sizeof(path)))
        return 0;
    InitPositions();
    LoadPositions(path);
    const i32 count = GetPositionCount() / 3;
    if (count < 1)
    {
        InitPositions();
        return 0;
    }
    // CSV is bank, gold, hideout. The game stores gold first.
    auto* points = new Vector4[count * 3];
    for (i32 i = 0; i < count * 3; i += 3)
    {
        points[i + 1] = GetPositionVector4(i);
        points[i] = GetPositionVector4(i + 1);
        points[i + 2] = GetPositionVector4(i + 2);
    }
    InitPositions();
    delete[] GoldPositions;
    GoldPositions = points;
    NumGoldPositions = count;
    return 1;
}

i32 mmMultiCR::LoadSets(char* directory)
{
    if (!LoadCSV(directory))
    {
        // Original three Vector4 constants from LoadSets, rounded to f32.
        auto* fallback = new Vector4[3] {
            {-294.613037f, 41.0f, -351.924377f, 8.60790634f},
            {-61.1914482f, 7.03666496f, 698.397217f, 171.33519f},
            {-948.832703f, 16.0366001f, -815.346985f, 10.8323135f}
        };
        delete[] GoldPositions;
        GoldPositions = fallback;
        NumGoldPositions = 1;
    }
    return 1;
}

i32 mmMultiCR::GetRandomIndex()
{
    // The built-in fallback has one set. Rejection sampling that set
    // against itself would never terminate.
    if (NumGoldPositions <= 1)
        return 0;
    i32 next;
    do
        next = irand() % NumGoldPositions;
    while (next == GoldIndex);
    return next;
}

static void PlaceCRPoint(mmWaypointObject& point, const Vector4& pos)
{
    point.Position = Vector3(pos.x, pos.y, pos.z);
    point.Move();
    point.Initialized = false;
}

void mmMultiCR::ResetPositions(i32 index)
{
    if (!GoldPositions || index < 0 || index >= NumGoldPositions)
        return;
    GoldCarrier = nullptr;
    const Vector4* points = GoldPositions + 3 * index;
    PlaceCRPoint(*field_1EEB0, points[0]);
    PlaceCRPoint(*field_1EEA8, points[2]);
    PlaceCRPoint(*field_1EEAC, points[1]);
    Player->Hud.Arrow.SetInterest(&field_1EEB0->Position);
}

void mmMultiCR::InitGameObjects()
{
    ResetRotation = 0;
    ResetPosition = Vector3(0, 0, 0);
    Player->Car.Sim.SetResetPos(ResetPosition);
    Player->Car.Sim.ResetRotation = ResetRotation;
    Player->Car.Reset();
    LoadSets(RaceDir);

    Vector4 origin {};
    auto makePoint = [&origin](char* name, i32 id, f32 radius, i32 kind) {
        auto* point = new mmWaypointObject(origin, name, id, radius, kind, 7.5f);
        Vector3 pos(origin.x, origin.y, origin.z);
        point->HitId = CullCity()->GetHitId(pos);
        return point;
    };
    const bool teams = MMSTATE.CRGameClass == mmCRGameClass::RobberTeams;
    char gold[] = "wpobj_gold", red[] = "pt_red", blue[] = "pt_blue";
    char hideout[] = "pt_hideout", bank[] = "pt_bank";
    field_1EEB0 = makePoint(gold, 1, 5.0f, 1);
    field_1EEA8 = makePoint(teams ? red : hideout, 2, 12.0f, 2);
    field_1EEAC = makePoint(teams ? blue : bank, 3, 12.0f, 2);
    if (NETMGR.IsHost())
    {
        GoldIndex = GetRandomIndex();
        ResetPositions(GoldIndex);
    }

    char sound[] = "Startracehigh";
    StartSounds.reset(new AudSound(AudSound::Get2DFlags(), 1, -1));
    StartSounds->Load(sound, 0);
    StartSounds->SetVolume(0.98f, -1);
    StartSounds->SetPriority(23);
}

void mmMultiCR::Reset()
{
    if (GameState == 9 || GameState == 10)
    {
        if (NETMGR.IsHost())
        {
            SendMsg(0x1FC);
            NETMGR.UnSealSession();
            field_1EEF0 = 1;
            TimesGoldStolen = 0;
        }
        else if (!field_1EEF0)
            return;
    }
    if (GameState == 4 || GameState == 6 || GameState == 7 || (GameState == 5 && !field_1EEF0))
        return;
    if (GameState)
        GameState = 1;
    if (GoldCarrier == &Player->Car)
    {
        DropGold(Player->Car.GetICS()->Matrix.m3, 1);
        FondleCarMass(&Player->Car, -static_cast<f32>(MMSTATE.CRGoldMass));
        Player->Hud.Arrow.SetInterest(&field_1EEB0->Position);
        Player->EnableRegen(true);
    }
    RespawnXYZ(ResetPosition, ResetRotation);
    auto& sim = Player->Car.Sim;
    sim.SetResetPos(ResetPosition);
    sim.ResetRotation = ResetRotation;
    sim.Reset();

    const i32 score = field_1EEF0 ? 0 : Player->Score;
    const f32 time = field_1EEF0 ? MMSTATE.CRTimeLimit * 60.0f : Player->Hud.BlitzTimer.GetTime();
    if (field_1EEF0)
        field_1EEF8 = time;
    field_1EEF0 = 0;
    mmGameMulti::Reset();
    Player->Score = score;
    Player->Hud.BlitzTimer.Time = time;
    field_1EEFC.Time = time;
    Player->Hud.Arrow.SetInterest(&field_1EEB0->Position);
}
"""


_GOLD = r"""
void mmMultiCR::FindGround(Vector3 position, Vector3& result)
{
    mmIntersection hit;
    Vector3 from = position;
    from.y += 2.0f;
    position.y -= 10.0f;
    hit.InitSegment(from, position, nullptr, 2, 0);
    if (PHYS.Collide(&hit, 1, 0, 0))
        result = hit.Position;
}

void mmMultiCR::DropGold(Vector3 position, i32 reset)
{
    GoldCarrier = nullptr;
    field_1EEE4 &= ~0x200;
    i16 component = -1, room = -1;
    const i32 index = AIMAP.MapComponent(position, &component, &room, -1);
    if ((CullCity()->GetRoomFlags(room) & 4) || reset)
        component = -1;
    if (component == 1 && index >= 0 && index < AIMAP.NumPaths)
    {
        auto* path = AIMAP.Path(index);
        if (path && path->Sink)
            position = path->Sink->Pos;
    }
    else if (component == -1 && GoldPositions && GoldIndex >= 0 && GoldIndex < NumGoldPositions)
    {
        const auto& original = GoldPositions[GoldIndex * 3];
        position = Vector3(original.x, original.y, original.z);
    }
    Vector3 ground = position;
    FindGround(position, ground);
    field_1EEB0->Position = ground;
    field_1EEB0->Move();
    field_1EEB0->Initialized = false;
    field_1EEB0->Activate();
    Player->Hud.DeactivateGold();
    SendGoldDrop(ground);
}

void mmMultiCR::ImpactCallback()
{
    if (GoldCarrier != &Player->Car)
        return;
    DropGold(Player->Car.GetICS()->Matrix.m3, 0);
    FondleCarMass(&Player->Car, -static_cast<f32>(MMSTATE.CRGoldMass));
    Player->Hud.SetMessage(LOC_STRING(MM_IDS_130), 5.0f, false);
    Player->Hud.CrHud->DeactivateRosterGold();
    if (VoiceCommentary)
        VoiceCommentary->PlayCR(1, MMSTATE.CRIsRobber);
    Player->Hud.Arrow.SetInterest(&field_1EEB0->Position);
    Player->EnableRegen(true);
    GameStateWait = 2.0f;
    GameState = 7;
}

void mmMultiCR::HitWaterHandler()
{
    const i32 score = Player->Score;
    if (GoldCarrier == &Player->Car)
    {
        DropGold(Player->Car.GetICS()->Matrix.m3, 1);
        FondleCarMass(&Player->Car, -static_cast<f32>(MMSTATE.CRGoldMass));
        Player->Hud.Arrow.SetInterest(&field_1EEB0->Position);
        Player->EnableRegen(true);
    }
    Player->Reset();
    SendMsg(0x205);
    Player->Score = score;
}

void mmMultiCR::DropThruCityHandler()
{
    HitWaterHandler();
}

static bool ReachedCRPoint(mmCar& car, const mmWaypointObject& point)
{
    return point.HitId == car.Model.ChainId &&
        point.Position.Dist2(car.GetICS()->Matrix.m3) < mem::bit_cast<f32>(point.RadiusSqr);
}

void mmMultiCR::UpdateGold()
{
    if (field_1EEB0->Initialized || GameState == 6 || GameState == 7)
    {
        if (GoldCarrier)
        {
            field_1EEB0->Position = GoldCarrier->GetICS()->Matrix.m3;
            field_1EEB0->Position.y += 2.0f;
            field_1EEB0->Move();
        }
        return;
    }
    if (!ReachedCRPoint(Player->Car, *field_1EEB0))
        return;
    if (!NETMGR.IsHost())
    {
        if (GameState)
        {
            field_1EEB0->Initialized = true;
            SendMsg(0x25E);
        }
        return;
    }
    bool opponent = false;
    for (const auto& object : NetObjects)
        if (object.IsEnabled && object.PlayerID != NETMGR.LocalPlayerID())
            opponent = true;
    if (!opponent)
        return;
    Player->Hud.SetMessage(LOC_STRING(MM_IDS_133), 5.0f, false);
    StealGold(&Player->Car);
    field_1EEB0->Deactivate();
    Player->Hud.ActivateGold();
    Player->Hud.CrHud->DeactivateRosterGold();
    Score(25);
    Player->EnableRegen(false);
    Player->Hud.Arrow.SetInterest(MMSTATE.CRIsRobber ? &field_1EEA8->Position : &field_1EEAC->Position);
    if (VoiceCommentary)
        VoiceCommentary->PlayCR(0, MMSTATE.CRIsRobber);
    field_1EEE4 |= 0x200;
    SendGoldAck(NETMGR.LocalPlayerID());
}
"""


def _delivery(name: str) -> str:
    hideout = name == "Hideout"
    # Original order of the score callback differs between the two bases.
    return (_DELIVERY.replace("@BASE@", name)
            .replace("@POINT@", "field_1EEA8" if hideout else "field_1EEAC")
            .replace("@MESSAGE@", "MM_IDS_134" if hideout else "MM_IDS_135")
            .replace("@BEFORE@", "    Score(100);\n" if hideout else "")
            .replace("@AFTER@", "" if hideout else "    Score(100);\n"))


_DELIVERY = r"""
void mmMultiCR::Update@BASE@()
{
    if (GoldCarrier != &Player->Car || !ReachedCRPoint(Player->Car, *@POINT@))
        return;
    Player->Hud.SetMessage(LOC_STRING(@MESSAGE@), 5.0f, false);
    Player->EnableRegen(true);
    Player->ResetDamage();
    FondleCarMass(&Player->Car, -static_cast<f32>(MMSTATE.CRGoldMass));
    GoldIndex = GetRandomIndex();
    ResetPositions(GoldIndex);
@BEFORE@    field_1EEB0->Activate();
    Player->Hud.DeactivateGold();
@AFTER@    SendGoldDeliver();
    if (VoiceCommentary)
        VoiceCommentary->PlayCR(2, MMSTATE.CRIsRobber);
}
"""
