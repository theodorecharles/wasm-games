"""Local Open1560 race states. Network and sound operations remain owner imports."""
from hashlib import sha256


def _blitz(source: str) -> str:
    old = "    u8 gap1EEA8[0x10];"
    if source.count(old) != 1:
        raise ValueError("Unexpected multiplayer Blitz layout")
    # modes.py uses the first four bytes as the finish counter in all three modes.
    return source.replace(old, """    u8 gap1EEA8[4] {};

public:
    b16 WarningActive {};
    f32 WarningElapsed {};

private:
    u8 gap1EEB4[4] {};""")


PORTS = {
    "mmgame/multiblitz.h": ("a67d71a360b56cd2ae17ee79c043f97fa3e91e97dc9d60bd701728747ec3e5a1", _blitz),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 multiplayer race assembly")
    return _HEADERS + _INIT + _RACE + _PLAYERS + _EVENTS


_HEADERS = r"""
#include "arts7/sim.h"
#include "localize/localize.h"
#include "mmaudio/manager.h"
#include "mmaudio/mmvoicecommentary.h"
#include "mmaudio/sound.h"
#include "mmcity/cullcity.h"
#include "mmcityinfo/state.h"
#include "mmcityinfo/vehinfo.h"
#include "mmcityinfo/vehlist.h"
#include "mmgame/multiblitz.h"
#include "mmgame/multicircuit.h"
#include "mmgame/multirace.h"
#include "mmgame/player.h"
#include "mmgame/popup.h"
#include "mmgame/waypoints.h"
#include "mmnetwork/network.h"
#include "mmui/pu_results.h"
#include "mmui/pu_roster.h"
#include <cmath>
#include <cstddef>
#include <cstdio>
#include <cstring>
#include <type_traits>

static_assert(sizeof(NETGAME_MSG) == 0x48 && offsetof(NETGAME_MSG, Time) == 0x34);
"""


_INIT = r"""
// game.asm 24112, 26142, 32437. Blitz uses the checkpoint route on
// fallback. Circuit preserves the configured lap count on both attempts.
static mmWaypoints* raceCourse(mmGameMulti& game, const char* prefix, i32 mode)
{
    auto* course = new mmWaypoints;
    if (game.VoiceCommentary)
        course->Commentary = game.VoiceCommentary.get();
    char path[128];
    std::snprintf(path, sizeof(path), "%s\\%s%d", game.RaceDir, prefix, MMSTATE.EventId);
    const i32 laps = mode == 1 ? MMSTATE.NumLaps : 1;
    if (!course->Init(game.Player.get(), path, mode, 0, mode == 3 ? 0 : laps, mode == 3 ? MMSTATE.NumLaps : 0))
    {
        if (!course->Init(game.Player.get(), game.MapName, mode == 1 ? 1 : 2, 0, laps, 0))
        {
            delete course;
            MMSTATE.GameMode = mmGameMode::Cruise;
            return nullptr;
        }
        MMSTATE.EventId = 0;
    }
    return course;
}

static void startGrid(mmGameMulti& game, bool blitz, bool cruise)
{
    if (game.Waypoints)
    {
        game.Waypoints->GetStart(game.ResetPosition);
        game.ResetRotation = game.Waypoints->GetStartAngle() * -ARTS_DEG_TO_RAD;
    }
    else
        game.ResetRotation = 0;
    game.Player->Car.Sim.SetResetPos(game.ResetPosition);
    game.Player->Car.Sim.ResetRotation = game.ResetRotation;
    game.Player->Car.Reset();
    game.StartSounds = arnew AudSound(AudSound::Get2DFlags(), cruise ? 1 : blitz ? 7 : 6, -1);
    auto cue = [&](char* label, i32 slot, f32 volume) {
        game.StartSounds->Load(label, slot);
        game.StartSounds->SetVolume(volume, -1);
    };
    char low[] = "Startracelow", high[] = "Startracehigh", end[] = "Endofracetag";
    char lose[] = "Youlose", message[] = "Messagenote", warning[] = "Timerwarning";
    if (cruise)
        cue(high, 0, .9f);
    else
    {
        cue(low, 0, .9f);
        cue(high, 1, .9f);
        cue(end, 2, .925f);
        cue(lose, 3, .925f);
        cue(message, 5, .9f);
        if (blitz)
            cue(warning, 6, .9f);
    }
    game.StartSounds->SetPriority(23);
}

void mmMultiBlitz::InitGameObjects()
{
    ResetPosition = {0, 0, 0};
    Waypoints = raceCourse(*this, "blitz", 3);
    Player->HudMap.Waypoints = Waypoints;
    startGrid(*this, true, false);
}

void mmMultiCircuit::InitGameObjects()
{
    ResetPosition = {0, 0, 0};
    Waypoints = raceCourse(*this, "circuit", 1);
    Player->HudMap.Waypoints = Waypoints;
    startGrid(*this, false, false);
}

void mmMultiRace::InitGameObjects()
{
    ResetPosition = {0, 0, 0};
    Waypoints = nullptr;
    if (MMSTATE.GameMode == mmGameMode::Checkpoint)
    {
        Waypoints = raceCourse(*this, "race", 2);
        Player->HudMap.Waypoints = Waypoints;
    }
    startGrid(*this, false, MMSTATE.GameMode == mmGameMode::Cruise);
}
"""

_RACE = r"""
// game.asm 24590-25222, 26613-27150 and 33034-33780.
static i32 finishCount(const u8* state)
{
    i32 count;
    std::memcpy(&count, state, sizeof(count));
    return count;
}

static i32 addFinisher(u8* state)
{
    const i32 count = finishCount(state) + 1;
    std::memcpy(state, &count, sizeof(count));
    return count;
}

template <typename Disable>
static void resetRace(mmGameMulti& game, u8* state, bool blitz, Disable disable)
{
    if (NETMGR.IsHost() || game.GameState == 8)
    {
        for (auto& slot : game.field_1EE4C)
            slot = nullptr;
        std::memset(state, 0, sizeof(i32));
        game.Player->Hud.StopTimers();
        if (blitz)
            game.Player->Hud.BlitzTimer.Stop();
        disable();
        if (NETMGR.IsHost())
            game.SendMsg(0x1fc);
        game.GameState = 0;
        game.mmGameMulti::Reset();
    }
    auto& car = game.Player->Car.Sim;
    if (car.ICS.Matrix.m3.y < -10)
        car.Reset();
}

void mmMultiBlitz::Reset()
{
    resetRace(*this, gap1EEA8, true, [&] { DisableRacers(); });
}

void mmMultiCircuit::Reset()
{
    resetRace(*this, gap1EEA8, false, [&] { DisableRacers(); });
}

void mmMultiRace::Reset()
{
    if (MMSTATE.GameMode == mmGameMode::Cruise)
    {
        RespawnXYZ(ResetPosition, ResetRotation);
        Player->Car.Sim.SetResetPos(ResetPosition);
        Player->Car.Sim.ResetRotation = ResetRotation;
        Player->Car.Sim.Reset();
        GameState = 0;
        mmGameMulti::Reset();
        return;
    }
    Player->HudMap.Reset();
    resetRace(*this, gap1EEA8, false, [&] { DisableRacers(); });
}

void mmMultiBlitz::PlayTimerWarning(f32 time)
{
    StartSounds->ActiveSound = 6;
    if (time > 3)
    {
        if (WarningElapsed >= 1 && !StartSounds->IsPlaying(0))
            StartSounds->PlayOnce(-1, -1);
        if (WarningElapsed > 1)
            WarningElapsed = 0;
        WarningElapsed += Sim()->GetUpdateDelta();
    }
    else if (!StartSounds->IsPlaying(0))
        StartSounds->PlayLoop(-1, -1);
    WarningActive = 1;
}

static void stopWarning(mmMultiBlitz& game, bool check)
{
    if (game.WarningActive)
    {
        game.WarningActive = 0;
        game.WarningElapsed = 1;
        game.StartSounds->ActiveSound = 6;
        if (!check || game.StartSounds->IsPlaying(0))
            game.StartSounds->Stop();
    }
}

static void syncTimer(mmGameMulti& game, mmTimer& timer)
{
    if (NETMGR.IsHost())
        game.Time = game.Player->Hud.ClockTimer.GetTime();
    game.mmGameMulti::UpdateGame();
    if (!NETMGR.IsHost() && std::abs(double(timer.GetTime()) - game.Time) > .5 &&
        game.GameState != 4 && game.GameState != 5)
        timer.Time = game.Time;
}

static void startMusic(mmGameMulti& game)
{
    if (!game.field_1EE9C && MMSTATE.HasMidtownCD)
    {
        AudMgr()->PlayCDTrack(game.GetCDTrack(4), true);
        game.field_1EE9C = 1;
    }
}

static bool waitExpired(mmGameMulti& game)
{
    const double left = double(game.GameStateWait) - Sim()->GetUpdateDelta();
    game.GameStateWait = f32(left);
    return left <= 0;
}

static void endRace(mmGameMulti& game)
{
    auto& car = game.Player->Car;
    if (game.GameStateWait > 0)
    {
        car.Sim.Engine.Throttle = f32(car.Sim.Engine.Throttle - double(game.GameStateWait) * .2f);
        car.Sim.Brakes = 1;
        game.GameStateWait -= Sim()->GetUpdateDelta();
        return;
    }
    game.Popup->ShowResults();
    game.NextHudMode = game.Player->HudMap.GetMode();
    game.Player->HudMap.SetMode(1);
    if (MMSTATE.HasMidtownCD)
    {
        const i32 track = game.GetCDTrack(4);
        if (track != -1)
            AudMgr()->PlayCDTrack(track, true);
    }
    game.GameState = 5;
    car.Sim.Steering = 0;
    car.Sim.Brakes = 1;
    car.EnableDriving(false);
}

template <class Mode, class Enable, class Report>
static void tickRace(Mode& game, u8* state, u32 first, Enable enable, Report report)
{
    constexpr bool blitz = std::is_same_v<Mode, mmMultiBlitz>;
    auto& hud = game.Player->Hud;
    if (game.GameState != 4)
        game.UpdateScore();
    switch (game.GameState)
    {
        case 0:
            startMusic(game);
            if (!game.field_1E590)
            {
                if (game.GameStateWait > 5)
                {
                    game.SendMsg(0x1f6);
                    game.field_1E590 = 1;
                }
                else
                    game.GameStateWait += Sim()->GetUpdateDelta();
            }
            else if (game.field_1E58C > 0)
                hud.SetMessage(game.field_1E57C.SubString(game.field_1E58C).get_loc(), 5, false);
            else
            {
                if (game.VoiceCommentary)
                    game.VoiceCommentary->PlayPreRace();
                game.StartSounds->ActiveSound = 0;
                game.StartSounds->PlayOnce(-1, -1);
                game.GameStateWait = 1.25f;
                game.GameState = 1;
            }
            break;
        case 1:
            if (!waitExpired(game))
                hud.SetMessage(AngelReadString(first), 1.25f, true);
            else
            {
                game.GameState = 2;
                game.GameStateWait = 1.25f;
                game.StartSounds->PlayOnce(-1, -1);
            }
            break;
        case 2:
            if (!waitExpired(game))
                hud.SetMessage(AngelReadString(first + 1), 1.25f, true);
            else
            {
                game.StartSounds->ActiveSound = 1;
                game.StartSounds->PlayOnce(-1, -1);
                hud.SetMessage(AngelReadString(first + 2), 1.25f, true);
                hud.StartTimers();
                if (blitz || (std::is_same_v<Mode, mmMultiRace> && MMSTATE.TimeLimit > 0))
                    hud.BlitzTimer.Start();
                hud.ResetTimers();
                enable();
                game.GameState = 3;
            }
            break;
        case 3:
            if constexpr (blitz)
                if (hud.BlitzTimer.GetTime() < 10)
                    game.PlayTimerWarning(hud.BlitzTimer.GetTime());
            if (!MMSTATE.DisableDamage && game.Player->IsMaxDamaged())
            {
                if constexpr (blitz)
                    stopWarning(game, true);
                hud.SetMessage(AngelReadString(first + 3), 5, false);
                if (game.VoiceCommentary)
                    game.VoiceCommentary->PlayTimePenalty();
                game.GameStateWait = 5;
                game.GameState = 7;
            }
            if (game.Waypoints && game.Waypoints->field_30)
            {
                game.GameState = 4;
                hud.LapTimer.Stop();
                if constexpr (blitz)
                {
                    hud.BlitzTimer.Stop();
                    stopWarning(game, false);
                }
                game.GameStateWait = 3;
                report();
                game.FinishMessage(finishCount(state));
                game.StartSounds->ActiveSound = finishCount(state) ? 3 : 2;
                game.StartSounds->PlayOnce(-1, -1);
                if (game.VoiceCommentary)
                    game.VoiceCommentary->PlayResults(i16(finishCount(state)));
                const i32 place = addFinisher(state);
                const f32 elapsed = hud.LapTimer.GetTime();
                game.Popup->Results->AddName(place, NETMGR.GetPlayerName(NETMGR.LocalPlayerID()), elapsed);
            }
            else if constexpr (blitz)
            {
                if (game.Waypoints && hud.BlitzTimer.GetTime() <= 0)
                {
                    stopWarning(game, false);
                    game.Waypoints->field_48 = 1;
                    game.Waypoints->DeactivateFinish();
                    hud.SetMessage(AngelReadString(first + 4), 5, false);
                    hud.StopTimers();
                    game.Player->ForceStop = 1;
                    game.GameStateWait = 5;
                    game.GameState = 4;
                }
            }
            break;
        case 4:
            endRace(game);
            break;
        case 5:
            if (!game.Popup->IsEnabled())
                game.Popup->ShowResults();
            break;
        case 7:
            if (waitExpired(game))
            {
                game.Player->ResetDamage();
                game.GameState = 3;
                game.SendMsg(0x1fd);
            }
            break;
    }
}

void mmMultiBlitz::UpdateGame()
{
    syncTimer(*this, Player->Hud.BlitzTimer);
    tickRace(*this, gap1EEA8, 115, [&] { EnableRacers(); }, [&] { SendPlayerFinish(); });
}

void mmMultiCircuit::UpdateGame()
{
    syncTimer(*this, Player->Hud.LapTimer);
    tickRace(*this, gap1EEA8, 123, [&] { EnableRacers(); }, [&] { SendPlayerFinish(); });
}

void mmMultiRace::UpdateGame()
{
    syncTimer(*this, Player->Hud.LapTimer);
    if (MMSTATE.GameMode == mmGameMode::Cruise)
    {
        switch (GameState)
        {
            case 0:
                startMusic(*this);
                GameState = 1;
                if (MMSTATE.TimeLimit > 0)
                    Player->Hud.BlitzTimer.Start();
                break;
            case 1:
                StartSounds->PlayOnce(-1, -1);
                Player->Hud.SetMessage(AngelReadString(161), 1.25f, false);
                EnableRacers();
                GameState = 3;
                break;
            case 3:
                if (!MMSTATE.DisableDamage && Player->IsMaxDamaged())
                {
                    Player->Hud.SetMessage(AngelReadString(162), 5, false);
                    SendMsg(0x258);
                    if (VoiceCommentary)
                        VoiceCommentary->PlayTimePenalty();
                    GameStateWait = 5;
                    GameState = 7;
                }
                break;
            case 4:
                if (waitExpired(*this))
                    MMSTATE.GameState = mmGameState::Menus;
                break;
            case 7:
                if (waitExpired(*this))
                {
                    Vector3 spawn;
                    RespawnXYZ(spawn, ResetRotation);
                    Player->Car.Sim.SetResetPos(spawn);
                    Player->Car.Sim.ResetRotation = ResetRotation;
                    Player->Car.Sim.Reset();
                    Player->ResetDamage();
                    Player->Car.EnableDriving(true);
                    GameState = 3;
                    SendMsg(0x1fd);
                }
                break;
        }
    }
    if (MMSTATE.GameMode == mmGameMode::Checkpoint)
        tickRace(*this, gap1EEA8, 163, [&] { EnableRacers(); }, [&] { SendPlayerFinish(); });
}

static void reportTime(f32 elapsed)
{
    NETGAME_MSG result {};
    result.MessageId = 0x1f7;
    result.SenderId = NETMGR.LocalPlayerID();
    result.Time = elapsed;
    NETMGR.Send(0, &result, sizeof(result), 1);
}

void mmMultiBlitz::SendPlayerFinish()
{
    auto& timer = Player->Hud.BlitzTimer;
    reportTime(timer.StartTime - timer.GetTime());
}

void mmMultiCircuit::SendPlayerFinish() { reportTime(Player->Hud.LapTimer.GetTime()); }
void mmMultiRace::SendPlayerFinish() { reportTime(Player->Hud.LapTimer.GetTime()); }
"""


_PLAYERS = r"""
// game.asm 24309-24588, 26332-26611, 32664-33032, 33122-33145.
// Only these fields of the owner-supplied player data are used by races.
namespace {
struct RacePlayerData
{
    char vehicle[0x50];
    i32 variant;
    i32 gridSlot;
    u8 other[0x54];
    i32 ready;
    i32 eligible;
};
static_assert(sizeof(RacePlayerData) == 0xb4 && offsetof(RacePlayerData, ready) == 0xac);

template <typename Place, typename Spawn>
void setupGrid(mmGameMulti& game, bool race, Place place, Spawn spawn)
{
    const i32 count = NETMGR.GetPlayers(nullptr);
    const bool checkpoint = !race || MMSTATE.GameMode == mmGameMode::Checkpoint;
    const bool cruise = race && MMSTATE.GameMode == mmGameMode::Cruise;
    game.field_1E58C = checkpoint ? NETMGR.GetPlayers(nullptr) - 1 : 0;
    game.ClearNetObjects();
    if (race)
        game.BootStrapCars();
    f32 angle = 0;
    if (game.Waypoints)
    {
        angle = game.Waypoints->GetStartAngle() * -ARTS_DEG_TO_RAD;
        game.Waypoints->GetStart(game.ResetPosition);
    }
    else
        game.ResetPosition = {0, 0, 0};
    for (i32 i = 0; i < count && i < 8; ++i)
    {
        RacePlayerData data {};
        if (!NETMGR.GetEnumPlayerData(i, &data, sizeof(data)))
            continue;
        data.vehicle[sizeof(data.vehicle) - 1] = 0;
        auto position = [&](Vector3& pos) {
            auto* vehicle = VehList()->GetVehicleInfo(data.vehicle);
            const f32 extra = vehicle && (vehicle->Flags & 3) ? 10 : 0;
            place(data.gridSlot, pos, angle, extra);
        };
        if (NETMGR.GetPlayerID(i) == NETMGR.LocalPlayerID())
        {
            Vector3 pos {};
            if (checkpoint)
                position(pos);
            else
            {
                spawn(pos, angle);
                if (!pos.x && !pos.y && !pos.z)
                    place(data.gridSlot, pos, angle, 0);
            }
            auto& car = game.Player->Car;
            car.EnableDriving(false);
            car.Sim.SetResetPos(pos);
            car.Sim.ResetRotation = angle;
            car.Reset();
            game.PlayerObject.SetCar(&car);
            game.PlayerObject.PlayerID = NETMGR.LocalPlayerID();
        }
        else
        {
            if (cruise && !data.ready && NETMGR.IsHost())
                continue;
            auto& object = game.NetObjects[i];
            game.Cars[i] = new mmCar;
            char* name = NETMGR.GetEnumPlayer(i);
            object.Init(game.Cars[i], data.vehicle, data.variant, NETMGR.GetPlayerID(i), name);
            Vector3 pos {};
            position(pos);
            object.SetActive(true);
            object.Car->Sim.SetResetPos(pos);
            object.Car->Sim.ResetRotation = angle;
            object.Car->Reset();
            if (checkpoint)
                object.Car->EnableDriving(false);
            else if (data.ready != 1 && data.eligible != 1)
                object.Deactivate();
            else
                object.IsEnabled = true;
        }
    }
    game.RegisterMapNetObjects(cruise);
    for (i32 i = 0; i < 8; ++i)
    {
        auto& object = game.NetObjects[i];
        if (!object.Active)
        {
            game.Cars[i] = new mmCar;
            object.Init(game.Cars[i], VehList()->GetVehicleInfo(0)->BaseName, 0, 0, "empty");
            object.Deactivate();
            object.SetActive(false);
        }
    }
}
}

void mmMultiBlitz::InitNetworkPlayers()
{
    setupGrid(*this, false,
        [&](i32 slot, Vector3& pos, f32 angle, f32 extra) { StartXYZ(slot, pos, ResetPosition, angle, extra); },
        [&](Vector3& pos, f32& angle) { RespawnXYZ(pos, angle); });
}

void mmMultiCircuit::InitNetworkPlayers()
{
    setupGrid(*this, false,
        [&](i32 slot, Vector3& pos, f32 angle, f32 extra) { StartXYZ(slot, pos, ResetPosition, angle, extra); },
        [&](Vector3& pos, f32& angle) { RespawnXYZ(pos, angle); });
}

void mmMultiRace::InitNetworkPlayers()
{
    setupGrid(*this, true,
        [&](i32 slot, Vector3& pos, f32 angle, f32 extra) { StartXYZ(slot, pos, ResetPosition, angle, extra); },
        [&](Vector3& pos, f32& angle) { RespawnXYZ(pos, angle); });
}

void mmMultiRace::ChangePlayerData()
{
    RacePlayerData data {};
    NETMGR.GetPlayerData(NETMGR.LocalPlayerID(), &data, sizeof(data));
    data.ready = 1;
    NETMGR.SetPlayerData(NETMGR.LocalPlayerID(), &data, sizeof(data));
}
"""


_EVENTS = r"""
// game.asm 25223-25576, 27151-27504, 33781-34228.
// These callbacks handle local game effects of events dispatched by
// mmGameMulti. The original network backend owns the event buffers.
static i32 racePeer(mmGameMulti& game, ulong id)
{
    for (i32 i = 0; i < 8; ++i)
        if (game.NetObjects[i].Active && game.NetObjects[i].PlayerID == id)
            return i;
    return -1;
}

static void raceSystemEvent(mmGameMulti& game, NETSYS_MSG* event, bool race)
{
    // NETSYS_MSG is opaque in the public headers. The two words consumed
    // here are the event kind and the player ID at offsets 0 and 4.
    u32 header[2];
    std::memcpy(header, event, sizeof(header));
    if (header[0] != 0x2d)
        return;
    const i32 index = racePeer(game, header[1]);
    const bool driving = game.GameState == 3;
    if (index >= 0)
    {
        auto& object = game.NetObjects[index];
        auto* name = const_cast<char*>(object.GetNodeName());
        if (race)
        {
            game.Popup->Roster->RemoveName(object.PlayerID);
            if (driving)
                game.DeactivateMapNetObject(index);
        }
        if (driving && (!race || MMSTATE.GameMode == mmGameMode::Checkpoint ||
            (MMSTATE.GameMode == mmGameMode::Cruise && object.IsEnabled)))
        {
            game.Player->Hud.PlayNetAlert();
            game.Player->Hud.SetMessage(LOC_TEXT(name), 5, false);
            game.Player->Hud.SetMessage2(game.field_1E584.get_loc());
            if (!race)
                game.Popup->Roster->RemoveName(name, object.PlayerID);
        }
        auto& model = game.Cars[index]->Model;
        if (!race || model.ChainId != -1)
            CullCity()->ObjectsChain.Unparent(&model);
        object.Deactivate();
        object.Clear();
        if (!race || !driving)
            game.DeactivateMapNetObject(index);
    }
    if (!driving)
        --game.field_1E58C;
}

static void raceGameEvent(mmGameMulti& game, NETGAME_MSG* event, u8* state, u32 label, bool race)
{
    auto& hud = game.Player->Hud;
    switch (event->MessageId)
    {
        case 0x1f6:
        case 0x1f7:
        case 0x258:
        {
            if ((event->MessageId == 0x1f6 && game.GameState != 0) || (event->MessageId == 0x258 && !race))
                return;
            const ulong sender = u32(event->SenderId);
            if (sender == NETMGR.LocalPlayerID())
                return;
            const i32 index = racePeer(game, sender);
            if (index < 0)
                return;
            auto& object = game.NetObjects[index];
            if (event->MessageId == 0x1f6)
            {
                if (!object.IsEnabled)
                {
                    object.IsEnabled = true;
                    --game.field_1E58C;
                }
                return;
            }
            char text[320];
            auto* name = const_cast<char*>(object.GetNodeName());
            if (event->MessageId == 0x258)
            {
                std::snprintf(text, sizeof(text), "%s %s", name, AngelReadString(167)->Text);
                hud.SetMessage(LOC_TEXT(text), 2, false);
                return;
            }
            game.StartSounds->ActiveSound = 5;
            game.StartSounds->PlayOnce(-1, -1);
            char* elapsed = GetLocTime(event->Time);
            std::snprintf(text, sizeof(text), "%s %s", AngelReadString(label)->Text, elapsed);
            hud.SetMessage(LOC_TEXT(name), 5, false);
            hud.SetMessage2(LOC_TEXT(text));
            game.Popup->Results->AddName(addFinisher(state), name, event->Time);
            game.field_1EE4C[index] = reinterpret_cast<void*>(1);
            break;
        }
        case 0x1fb:
        case 0x1fe:
            hud.PlayNetAlert();
            hud.SetMessage(AngelReadString(label + (event->MessageId == 0x1fb ? 2 : 1)), 5, false);
            game.GameStateWait = 5;
            game.GameState = 4;
            break;
        case 0x1fc:
            if (!race || MMSTATE.GameMode == mmGameMode::Checkpoint)
            {
                game.Popup->DisablePU(0);
                game.GameState = 8;
                game.Reset();
            }
            break;
    }
}

void mmMultiBlitz::SystemMessage(NETSYS_MSG* msg) { raceSystemEvent(*this, msg, false); }
void mmMultiCircuit::SystemMessage(NETSYS_MSG* msg) { raceSystemEvent(*this, msg, false); }
void mmMultiRace::SystemMessage(NETSYS_MSG* msg) { raceSystemEvent(*this, msg, true); }
void mmMultiBlitz::GameMessage(NETGAME_MSG* msg) { raceGameEvent(*this, msg, gap1EEA8, 120, false); }
void mmMultiCircuit::GameMessage(NETGAME_MSG* msg) { raceGameEvent(*this, msg, gap1EEA8, 127, false); }
void mmMultiRace::GameMessage(NETGAME_MSG* msg) { raceGameEvent(*this, msg, gap1EEA8, 168, true); }
"""
