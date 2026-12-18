"""Local multiplayer race state from pinned Open1560.

Transport, audio and system-message handling remain external. The local
race methods call the supplied interfaces in their original order.
"""

from hashlib import sha256
import re


def _initialize_cars(header: str) -> str:
    # InitNetworkPlayers clears the slots before the first allocation. In a
    # standalone C++ object the uninitialized raw pointers can hold garbage.
    declaration = "    mmCar* Cars[8];"
    if header.count(declaration) != 1:
        raise ValueError("Unexpected multiplayer car slots")
    return header.replace(declaration, "    mmCar* Cars[8] {};")


PORTS = {
    "mmgame/gamemulti.h": ("a42a88e3288b062f0f0633205f24ae0ac9c64212e171723d4e8a276fb4a51091", _initialize_cars),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode("utf-8")).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 multiplayer source")
    table = assembly.split("?InitGameStrings@mmGameMulti@@UAEXXZ PROC PUBLIC\n", 1)[1].split(
        "?InitGameStrings@mmGameMulti@@UAEXXZ ENDP", 1)[0]
    ids = [int(item, 16) for item in re.findall(r"push ([0-9A-F]+)h\n    call \?AngelReadString@@", table)]
    separators = re.findall(r"push offset (asc_[0-9A-F]+)", table)
    if (ids != list(range(53, 61)) or len(separators) != 6
            or not all(f"{name} db '|',0\n" in assembly for name in separators)):
        raise ValueError("Unexpected multiplayer message table")
    lines = []
    for value in ids[1:-1]:
        lines.extend(['    field_1E57C += "|";', f'    field_1E57C += LOC_STR(MM_IDS_{value});'])
    return _HEADERS + _METHODS.replace("@WAITING@", "\n".join(lines))


_HEADERS = r'''// Generated from pinned GPL-3.0 Open1560 mmGameMulti procedures.
#include "midtown.h"
#include "agi/pipeline.h"
#include "agiworld/meshlight.h"
#include "arts7/sim.h"
#include "localize/localize.h"
#include "mmaudio/manager.h"
#include "mmcar/car.h"
#include "mmcar/netaudiomanager.h"
#include "mmcar/networkcaraudio.h"
#include "mmcity/loader.h"
#include "mmcity/cullcity.h"
#include "mmcityinfo/vehlist.h"
#include "mmcityinfo/state.h"
#include "mmdyna/isect.h"
#include "mmeffects/mmtext.h"
#include "mmgame/gamemulti.h"
#include "mmgame/player.h"
#include "mmgame/popup.h"
#include "mmgame/waypoints.h"
#include "mminput/input.h"
#include "mmnetwork/network.h"
#include "mmphysics/phys.h"
#include "mmui/pu_results.h"
#include "mmui/pu_roster.h"
#include <cstddef>
#include <cstdio>

static_assert(offsetof(mmStatePack, GameMode) == 0x2c && offsetof(mmStatePack, AmbientDensity) == 0x48);
static_assert(offsetof(mmStatePack, CopDensity) == 0x50 && offsetof(mmStatePack, NetName) == 0xc0);
static_assert(offsetof(mmStatePack, TimeLimit) == 0x110 && offsetof(mmStatePack, DisableDamage) == 0x118);
static_assert(sizeof(mmGameMulti::Cars) == 8 * sizeof(mmCar*));
'''

_METHODS = r'''
extern f32 GameMultiTickRate;

i32 mmGameMulti::Init()
{
    MMSTATE.AmbientDensity = 0;
    MMSTATE.CopDensity = 0;
    const i32 result = mmGame::Init();
    if (NETMGR.IsHost() && MMSTATE.TimeLimit != 0.f && MMSTATE.GameMode != mmGameMode::Blitz)
    {
        TimeLimit.Init(true, 0.f);
        TimeLimit.StartTime = MMSTATE.TimeLimit;
        TimeLimit.Reset();
        AddChild(&TimeLimit);
    }

    // The original member callbacks bind null as the first parameter.
    NETMGR.SetSysCallback([this](void* data) { SystemMessageCB(nullptr, data); });
    NETMGR.SetAppCallback([this](void* data) { GameMessageCB(nullptr, data); });
    Popup->Roster->SetBootCB([this](void* data) { BootPlayerCB(nullptr, data); });
    Popup->Results->RestartRO(!NETMGR.IsHost());
    Popup->Results->DisableNextRace();
    static LocString empty {}; // dword_6A77E0
    Popup->Results->SetMessage(&empty);
    return result;
}

void mmGameMulti::HitWaterHandler()
{
    if (MMSTATE.GameMode != mmGameMode::Cruise && Waypoints)
    {
        auto& sim = Player->Car.Sim;
        Vector3 position = sim.ResetPosition, recovery;
        const f32 rotation = sim.ResetRotation;
        Waypoints->GetWaypoint(Waypoints->LastGoal, recovery);
        sim.ResetRotation = Waypoints->GetHeading(Waypoints->LastGoal) * -ARTS_DEG_TO_RAD;
        sim.SetResetPos(recovery);
        const i32 score = Player->Score;
        Player->Reset();
        sim.SetResetPos(position);
        sim.ResetRotation = rotation;
        Player->Score = score;
    }
    else
        mmGame::HitWaterHandler();
    SendMsg(0x205);
}

void mmGameMulti::DropThruCityHandler()
{
    HitWaterHandler();
}

void mmGameMulti::InitGameStrings()
{
    field_1E57C.Init(150);
    field_1E57C = LOC_STR(MM_IDS_53);
@WAITING@
    field_1E584.Init(74);
    field_1E584 = LOC_STR(MM_IDS_60);
    mmGame::InitGameStrings();
}

void mmGameMulti::Reset()
{
    AudMgr()->Reset();
    GameInput()->Reset();
    GameStateWait = 0;
    field_1EE9C = 0;
    Time = 0;
    for (i32 i = 0; i < 8; ++i)
    {
        if (NetObjects[i].Car)
            NetObjects[i].Car->Reset();
        field_1EE4C[i] = nullptr;
    }
    mmGame::Reset();
}

void mmGameMulti::ClearNetObjects()
{
    for (i32 i = 0; i < 8; ++i)
    {
        // Each mode allocates one car per slot, including empty slots.
        // The local player is separate. Clear() releases the audio binding
        // and Car pointer, but not the borrowed physics and map pointers.
        NetObjects[i].Clear();
        NetObjects[i].ICS = nullptr;
        DeactivateMapNetObject(i);
        delete Cars[i];
        Cars[i] = nullptr;
    }
}

static bool MultiplayerGround(mmCar& car, mmIntersection& hit)
{
    Vector3 start = car.GetICS()->Matrix.m3;
    start.y += 2.f;
    Vector3 end = car.GetICS()->Matrix.m3;
    end.y -= 10.f;
    hit.InitSegment(start, end, nullptr, 2, 0);
    return PHYS.Collide(&hit, 1, 0, 0);
}

void mmGameMulti::InitOtherPlayers()
{
    NETAUDMGRPTR = new NetAudioManager;
    AddChild(NETAUDMGRPTR);
    Reset();
    auto* loader = Loader();
    loader->BeginTask(LOC_STRING(MM_IDS_64), 0);
    InitNetworkPlayers();
    loader->EndTask(0);

    mmIntersection hit;
    Player->Car.Reset();
    if (MultiplayerGround(Player->Car, hit))
    {
        ResetPosition = hit.Position;
        Player->Car.Sim.SetResetPos(ResetPosition);
        Player->Car.Reset();
    }
    for (i32 i = 0; i < 8; ++i)
    {
        if (!NetObjects[i].Active || NetObjects[i].PlayerID == NETMGR.LocalPlayerID())
            continue;
        auto& car = *Cars[i];
        if (MultiplayerGround(car, hit))
        {
            car.Sim.SetResetPos(hit.Position);
            car.Reset();
        }
    }
}

void mmGameMulti::InitRoster()
{
    Popup->Roster->AddName(MMSTATE.NetName, NETMGR.LocalPlayerID(), NETMGR.IsHost());
    for (auto& object : NetObjects)
    {
        if (!object.Active || object.PlayerID == NETMGR.LocalPlayerID())
            continue;
        // 43199A requests the original player record and reads only its final dword.
        struct Record { u8 data[0xb0]; i32 flag; } record {};
        static_assert(sizeof(Record) == 0xb4);
        NETMGR.GetPlayerData(object.PlayerID, &record, sizeof(record));
        Popup->Roster->AddName(const_cast<char*>(object.GetNodeName()), object.PlayerID, record.flag);
    }
}

void mmGameMulti::Update()
{
    agiBeginCones();
    mmGame::Update();
}

void mmGameMulti::UpdateGame()
{
    static f32 elapsed = .1f; // sym_6376B0 is shared across races.
    if (elapsed > GameMultiTickRate)
    {
        PlayerObject.Score = Player->Score;
        if (NETMGR.IsHost())
            PlayerObject.Time = Time;
        PlayerObject.SetLocalData();
        elapsed = 0;
    }
    else
        elapsed += Sim()->GetUpdateDelta();

    for (i32 i = 0; i < 20; ++i)
        NETMGR.Update();
    UpdateNetWorkAudio();
}

void mmGameMulti::FinishMessage(i32 index)
{
    // 4323E4 is a zero-based jump table for the eight finishing positions.
    const i32 id = index >= 0 && index < 8 ? MM_IDS_66 + index : MM_IDS_74;
    Player->Hud.SetMessage(AngelReadString(id), 5.f, true);
}

void mmGameMulti::UpdateNetWorkAudio()
{
    for (const auto& object : NetObjects)
    {
        if (!static_cast<u8>(object.Active) || !object.IsEnabled || object.PlayerID == NETMGR.LocalPlayerID())
            continue;
        if (object.Car && object.Car->Sim.NetworkCarAudio)
            object.Car->Sim.NetworkCarAudio->Update();
    }
}

void mmGameMulti::BootStrapCars()
{
    mmNetObject object;
    mmCar car;
    object.Init(&car, VehList()->GetVehicleInfo(0)->BaseName, 0, 0, "empty");
    CullCity()->ObjectsChain.Unparent(&car.Model);
    const i32 count = VehList()->NumVehicles;
    for (i32 i = 1; i < count; ++i)
    {
        object.ReInit(&car, VehList()->GetVehicleInfo(i)->BaseName, 0, 0, "empty");
        object.Deactivate();
        CullCity()->ObjectsChain.Unparent(&car.Model);
    }
}

void mmGameMulti::UpdateScore()
{
    if (!Waypoints) return;
    Player->Score = Waypoints->Cleared;

    const auto live = [](const mmNetObject& object) {
        return object.Active && object.IsEnabled && object.PlayerID != NETMGR.LocalPlayerID();
    };
    const auto finished = [this](i32 i) {
        // The header still describes these dword slots as pointers.
        return reinterpret_cast<usize>(field_1EE4C[i]) == 1;
    };
    const auto closer = [](const Vector3& a, const Vector3& b, const Vector3& goal) {
        return (a - goal).Mag2() < (b - goal).Mag2();
    };
    i32 place = 1, total = 1;
    for (i32 i = 0; i < 8; ++i)
    {
        const auto& object = NetObjects[i];
        if (object.PlayerID == NETMGR.LocalPlayerID()) continue;
        if (object.Active && object.IsEnabled)
        {
            ++total;
            if (object.Score > Player->Score || field_1EE4C[i])
                ++place;
            else if (object.Score == Player->Score)
            {
                Vector3 goal;
                Waypoints->GetWaypoint(Waypoints->Current, goal);
                if (closer(object.ICS->Matrix.m3, Player->Car.GetICS()->Matrix.m3, goal))
                    ++place;
            }
        }
        else if (finished(i))
        {
            ++total;
            ++place;
        }
    }
    if (!Waypoints->field_30)
        Player->Hud.SetStandings(place, total);

    for (i32 i = 0; i < 8; ++i)
    {
        auto& icon = OppIcons[i];
        icon.Place = 1;
        const auto& object = NetObjects[i];
        if (!live(object)) continue;
        if (field_1EE4C[i])
        {
            icon.Enabled = false;
            continue;
        }

        for (i32 j = 0; j < 8; ++j)
        {
            if (i == j) continue;
            const auto& other = NetObjects[j];
            if (!live(other))
            {
                if (!finished(j)) continue;
            }
            else if (object.Score >= other.Score && !field_1EE4C[j])
            {
                if (object.Score != other.Score || !Waypoints->Count) continue;
                Vector3 goal;
                Waypoints->GetWaypoint(other.Score % Waypoints->Count, goal);
                const Vector3& position = Cars[i]->GetICS()->Matrix.m3;
                if (!closer(Cars[j]->GetICS()->Matrix.m3, position, goal)) continue;
            }
            ++icon.Place;
            icon.Enabled = true;
        }

        if (object.Score < Player->Score)
        {
            ++icon.Place;
            icon.Enabled = true;
        }
        else if (object.Score == Player->Score)
        {
            Vector3 goal;
            Waypoints->GetWaypoint(Waypoints->Current, goal);
            if (closer(Player->Car.GetICS()->Matrix.m3, object.ICS->Matrix.m3, goal))
                ++icon.Place;
            icon.Enabled = true;
        }
    }
}

void mmGameMulti::RegisterMapNetObjects(i32 enabled)
{
    for (i32 i = 0; i < 8; ++i)
    {
        const auto& object = NetObjects[i];
        auto& icon = OppIcons[i];
        if (enabled ? object.IsEnabled : object.Active)
        {
            icon.Position = &Cars[i]->GetICS()->Matrix;
            icon.Enabled = true;
            std::snprintf(icon.Name, sizeof(icon.Name), "%s", object.GetNodeName());
        }
        else
        {
            icon.Enabled = false;
            icon.Position = nullptr;
        }
        icon.Place = OPP_ICON_BLANK;
    }
    Displayf("::RegisterMapNetObjects");
    Player->HudMap.RegisterOpponents(OppIcons, 8);
    void* font = mmText::CreateLocFont(LOC_STRING(MM_IDS_65), Pipe()->GetWidth());
    Icons.RegisterOpponents(OppIcons, 8, font);
    mmText::DeleteFont(font);
}

static void MultiplayerDriving(mmGameMulti& game, bool enabled)
{
    const auto apply = [enabled](mmCar& car) {
        car.EnableDriving(enabled);
        car.Sim.EnableDamage = enabled && !MMSTATE.DisableDamage;
    };
    apply(game.Player->Car);
    for (auto& object : game.NetObjects)
        if (object.Active) apply(*object.Car);
}

void mmGameMulti::EnableRacers() { MultiplayerDriving(*this, true); }
void mmGameMulti::DisableRacers() { MultiplayerDriving(*this, false); }
'''
