"""Open1560 single-player race initialization and state transitions.

The pinned program calls the owner's audio and media code. This unit keeps
those calls as external dependencies and supplies no implementation of them.
"""

from hashlib import sha256
import re
import struct

if __package__:
    from . import single
else:
    import single


_ASSEMBLY = "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c"


def _opponent_mask(source):
    # 1560 stored the per-opponent hit masks directly after the eight
    # counters. In the standalone engine each of the arrays needs 64 slots.
    field = "    i32 OppNumCheck[MaxOpponents] {};"
    if source.count(field) != 1 or "OppWaypointMask" in source:
        raise ValueError("Unexpected mmGameSingle opponent layout")
    return source.replace(field, field + "\n    u32 OppWaypointMask[MaxOpponents] {};")


def _reset_masks(source):
    line = "        OppNumCheck[i] = 1;"
    if source.count(line) != 2 or "OppWaypointMask" in source:
        raise ValueError("Unexpected mmGameSingle reset loops")
    return source.replace(line, line + "\n        OppWaypointMask[i] = 1;")


PORTS = {
    "mmgame/gamesingle.h": ("01463b7cdb7bf3a641fd723b43cc77d44caf18b6489d0d731f1037c08257502c", _opponent_mask),
    "mmgame/gamesingle.cpp": ("35d9aad80e24d627e85d03158ab541a664a5b1cdae23984c69bccf1c29de5328", _reset_masks),
}


def _race_sounds(assembly):
    # Keep the original sound slots, including circuit's unused slot 4.
    data = assembly[assembly.index("asc_635F00 db "):assembly.index("asc_6361DC db ")]
    tables = []
    for name, count, slots in (
        ("mmGameSingle", 6, (0, 1, 2, 3, 4, 5, 0)),
        ("mmSingleCircuit", 6, (0, 1, 2, 3, 5)),
        ("mmSingleBlitz", 7, (0, 1, 2, 3, 4, 5, 6)),
    ):
        label = f"?InitGameObjects@{name}@@UAEXXZ"
        block = assembly.split(label + " PROC PUBLIC\n", 1)[1].split(label + " ENDP", 1)[0]
        sound = re.findall(r"push (\d|ebx)\n    push offset (asc_[0-9A-F]+)\n"
                           r"(?:    mov [^\n]+\n)*    call \?Load@AudSound@@", block)
        volumes = re.findall(r"push ([0-9A-F]{8})h\n    call \?SetVolume@AudSound@@", block)
        if (tuple(0 if s == "ebx" else int(s) for s, _ in sound) != slots or
                len(volumes) != len(sound) - (name == "mmGameSingle")):
            raise ValueError(f"Unexpected Open1560 race sound table for {name}")
        lines = []
        for index, (slot, (_, token)) in enumerate(zip(slots, sound)):
            match = re.search(rf"^{token} db '([A-Za-z]+)',0$", data, re.M)
            if not match:
                raise ValueError(f"Missing sound name for {token}")
            lines.append(f'    char sound{index}[] = "{match[1]}";')
            lines.append(f'    game.StartSounds->Load(sound{index}, {slot});')
            if index < len(volumes):
                volume, = struct.unpack(">f", bytes.fromhex(volumes[index]))
                lines.append(f"    game.StartSounds->SetVolume({volume:.9g}f, -1);")
        if name == "mmGameSingle":
            tables.append("""static void StartCruiseSounds(mmGame& game)
{
    game.StartSounds = arnew AudSound(AudSound::Get2DFlags(), 1, -1);
""" + "\n".join(lines[-2:]) + """
    game.StartSounds->SetPriority(23);
}
""")
            del lines[-2:]
        flags = "GetFreqChange2DFlags" if name == "mmSingleBlitz" else "Get2DFlags"
        tables.append(f"""static void Start{name[2:]}Sounds(mmGame& game)
{{
    game.StartSounds = arnew AudSound(AudSound::{flags}(), {count}, -1);
""" + "\n".join(lines) + """
    game.StartSounds->SetPriority(23);
}
""")
    return "\n".join(tables)


def generate(assembly: str) -> str:
    if sha256(assembly.encode("utf-8")).hexdigest() != _ASSEMBLY:
        raise ValueError("Expected pinned Open1560 game.asm for race loop")
    return _HEADERS + _race_sounds(assembly) + _INIT + _RECOVERY + _TICKS + _SCORES + _profile_readers()


def _profile_readers():
    # The writer lives in the pinned single-player unit. Reuse its internal
    # serialization and path functions verbatim so both directions agree.
    paths = single._RACES
    paths = paths[paths.index("static bool ProfileSavePath("):paths.index("i32 mmPlayerData::Save(")]
    fields = single._PROFILE
    fields = fields[fields.index("template <class Visitor>"):fields.index("u32 mmPlayerRecord::ComputeCRC(")]
    return "\n" + paths + fields + _READERS


_HEADERS = r"""// Translated from pinned GPL-3.0 Open1560 game.asm.
#include "midtown.h"
#include "arts7/sim.h"
#include "data7/printer.h"
#include "localize/localize.h"
#include "mmai/aiMap.h"
#include "mmai/aiVehicleOpponent.h"
#include "mmai/aiaudiomanager.h"
#include "mmaudio/manager.h"
#include "mmaudio/mmvoicecommentary.h"
#include "mmaudio/sound.h"
#include "mmcar/playercaraudio.h"
#include "mmcityinfo/citylist.h"
#include "mmcityinfo/playerdata.h"
#include "mmcityinfo/racedata.h"
#include "mmcityinfo/state.h"
#include "mmcityinfo/vehinfo.h"
#include "mmcityinfo/vehlist.h"
#include "mmgame/gamesingle.h"
#include "mmgame/player.h"
#include "mmgame/popup.h"
#include "mmgame/singleblitz.h"
#include "mmgame/singlecircuit.h"
#include "mmgame/waypoints.h"
#include "mmgame/wphud.h"
#include "mminput/input.h"
#include "mmui/pu_results.h"
#include "stream/fsystem.h"
#include "stream/stream.h"
#include <algorithm>
#include <cstddef>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <limits>

static_assert(offsetof(mmStatePack, EventId) == 0x30 && offsetof(mmStatePack, NumLaps) == 0x128);
static_assert(sizeof(mmWaypoints) == sizeof(asNode) + 0x8C);
static_assert(sizeof(EngineAudio::m_fMinVolume) == 8 && sizeof(EngineAudio::m_fMaxVolume) == 8);

"""


_INIT = r"""
static mmWaypoints* CreateCourse(mmGame& game)
{
    auto* course = new mmWaypoints();
    if (game.VoiceCommentary)
        course->Commentary = game.VoiceCommentary.get();
    return course;
}

static void ResetStart(mmGame& game, f32 angle)
{
    game.Player->Car.Sim.SetResetPos(game.ResetPosition);
    game.Player->Car.Sim.ResetRotation = angle;
    game.Player->Car.Reset();
}

void mmGameSingle::InitGameObjects()
{
    Waypoints = nullptr;
    if (MMSTATE.GameMode == mmGameMode::Checkpoint)
    {
        Waypoints = CreateCourse(*this);
        const i32 event = MMSTATE.EventId >= 12 ? MMSTATE.EventId - 12 : MMSTATE.EventId;
        char path[128];
        std::snprintf(path, sizeof(path), "%s\\race%d", RaceDir, event);
        if (!Waypoints->Init(Player.get(), path, 2, 0, 1, 0))
        {
            if (Waypoints->Init(Player.get(), MapName, 2, 0, 1, 0))
                MMSTATE.EventId = 0;
            else
            {
                delete Waypoints;
                Waypoints = nullptr;
                MMSTATE.GameMode = mmGameMode::Cruise;
            }
        }
        Player->HudMap.Waypoints = Waypoints;
        if (MMSTATE.GameMode == mmGameMode::Checkpoint)
        {
            Waypoints->GetStart(ResetPosition);
            RespawnPosition = Waypoints->GetStartAngle() * -ARTS_DEG_TO_RAD;
        }
    }
    ResetStart(*this, RespawnPosition);
    if (MMSTATE.GameMode == mmGameMode::Cruise)
        StartCruiseSounds(*this);
    else
        StartGameSingleSounds(*this);
}

void mmSingleCircuit::InitGameObjects()
{
    ResetPosition = Vector3(0.0f, 0.0f, 0.0f);
    Waypoints = CreateCourse(*this);
    char path[128];
    std::snprintf(path, sizeof(path), "%s\\circuit%d", RaceDir, MMSTATE.EventId);
    if (!Waypoints->Init(Player.get(), path, 1, 0, MMSTATE.NumLaps, 0))
    {
        if (!Waypoints->Init(Player.get(), MapName, 1, 0, MMSTATE.NumLaps, 0))
        {
            MMSTATE.GameState = mmGameState::Menus;
            return;
        }
        MMSTATE.EventId = 0;
    }
    Player->HudMap.Waypoints = Waypoints;
    Waypoints->GetStart(ResetPosition);
    StartAngle = Waypoints->GetStartAngle() * -ARTS_DEG_TO_RAD;
    ResetStart(*this, StartAngle);
    StartSingleCircuitSounds(*this);
}

void mmSingleBlitz::InitGameObjects()
{
    ResetPosition = Vector3(0.0f, 0.0f, 0.0f);
    Waypoints = CreateCourse(*this);
    char path[128];
    std::snprintf(path, sizeof(path), "%s\\blitz%d", RaceDir, MMSTATE.EventId);
    if (!Waypoints->Init(Player.get(), path, 3, 0, 0, MMSTATE.NumLaps))
        MMSTATE.GameState = mmGameState::Menus;
    Player->HudMap.Waypoints = Waypoints;
    Waypoints->GetStart(ResetPosition);
    field_1E5AC = Waypoints->GetStartAngle() * -ARTS_DEG_TO_RAD;
    ResetStart(*this, field_1E5AC);
    StartSingleBlitzSounds(*this);
}
"""


_RECOVERY = r"""
static void EndByDamage(mmGame& game, bool playCommentary = false)
{
    if (MMSTATE.HasMidtownCD)
        AudMgr()->StopCD();
    game.StartSounds->ActiveSound = 4;
    game.StartSounds->PlayOnce(-1.0f, -1.0f);
    if (playCommentary && AiAudMgr() && !AiAudMgr()->QueueInCopVoice(2.5f) && game.VoiceCommentary)
        game.VoiceCommentary->PlayEndRaceDamage();

    // Original offsets 7C/6C/80/70 clear both RPM bands on the embedded engine.
    if (auto* audio = game.Player->Car.Sim.PlayerCarAudio)
    {
        for (auto& volume : audio->m_EngineAudio.m_fMaxVolume)
            volume = 0;
        for (auto& volume : audio->m_EngineAudio.m_fMinVolume)
            volume = 0;
    }
}

void mmGameSingle::HitWaterHandler()
{
    if (MMSTATE.GameMode == mmGameMode::Cruise)
    {
        Player->Reset();
        return;
    }
    EndByDamage(*this);
    Player->Hud.StopTimers();
    GameStateWait = 0.5f;
    InWater = true;
    GameState = 4;
}

void mmSingleBlitz::HitWaterHandler()
{
    EndByDamage(*this);
    Player->Hud.StopTimers();
    Player->Hud.BlitzTimer.Stop();
    GameStateWait = 0.5f;
    field_1E5B4 = 1;
    GameState = 4;
}

void mmSingleBlitz::Reset()
{
    AudMgr()->Reset();
    if (MMSTATE.HasMidtownCD)
        AudMgr()->StopCD();
    if (AiAudMgr())
        AiAudMgr()->LoadCopVoice();
    GameInput()->Reset();
    GameStateWait = 0.0f;
    GameState = 0;
    if (field_1E594)
    {
        field_1E594 = 0;
        field_1E5B0 = 1.0f;
        StartSounds->ActiveSound = 6;
        StartSounds->Stop();
    }
    for (auto& position : OppFinishPositions)
        position = 0;
    NumFinished = 0;
    DisableRacers();
    mmGame::Reset();
    Player->SetPreRaceCam();
    if (MMSTATE.HasMidtownCD)
        AudMgr()->PlayCDTrack(GetCDTrack(4), 1);
    if (VoiceCommentary)
        VoiceCommentary->PlayPreRace();
    field_1E5B4 = 0;
    Player->Hud.StopTimers();
    Player->Hud.BlitzTimer.Stop();
}

void mmSingleBlitz::PlayTimerWarning(f32 time)
{
    StartSounds->ActiveSound = 6;
    if (time > 3.0f)
    {
        f32 elapsed = field_1E5B0;
        if (elapsed >= 1.0f && !StartSounds->IsPlaying(0))
            StartSounds->PlayOnce(-1.0f, -1.0f);
        if (elapsed > 1.0f)
            elapsed = 0.0f;
        field_1E5B0 = elapsed + Sim()->GetUpdateDelta();
    }
    else if (!StartSounds->IsPlaying(0))
        StartSounds->PlayLoop(-1.0f, -1.0f);
    field_1E594 = 1;
}
"""


_TICKS = r"""
static void RaceCue(mmGame& game, i32 slot)
{
    game.StartSounds->ActiveSound = slot;
    game.StartSounds->PlayOnce(-1.0f, -1.0f);
}

static double RaceWait(mmGame& game)
{
    const double remaining = static_cast<double>(game.GameStateWait) - Sim()->GetUpdateDelta();
    game.GameStateWait = static_cast<f32>(remaining);
    return remaining;
}

static bool Countdown(mmGame& game, LocString* ready, LocString* set, LocString* go, bool blitz)
{
    auto& hud = game.Player->Hud;
    switch (game.GameState)
    {
        case 0:
            if (game.Player->InPreRaceCam)
                break;
            hud.ResetTimers();
            hud.StopTimers();
            if (blitz)
            {
                hud.BlitzTimer.Stop();
                hud.BlitzTimer.Reset();
            }
            game.GameStateWait = 2.5f;
            game.GameState = 1;
            RaceCue(game, 0);
            break;
        case 1:
            if (RaceWait(game) > 1.25)
                hud.SetMessage(ready, 1.25f, true);
            else
            {
                game.GameState = 2;
                game.GameStateWait = 1.25f;
                game.StartSounds->PlayOnce(-1.0f, -1.0f);
            }
            break;
        case 2:
            if (RaceWait(game) > 0.0)
                hud.SetMessage(set, 1.25f, true);
            else
            {
                game.GameState = 3;
                if (go)
                {
                    RaceCue(game, 1);
                    hud.SetMessage(go, 1.25f, true);
                }
                return true;
            }
            break;
    }
    return false;
}

static void FinishPopup(mmGame& game, bool water, bool blitz)
{
    game.Popup->Lock();
    const double remaining = RaceWait(game);
    if (remaining > 0.0 || remaining <= -1.0)
        return;
    if ((game.Player->IsMaxDamaged() || (blitz && game.Player->Hud.BlitzTimer.GetTime() <= 0.0f) || water)
        && !game.ShowResults)
    {
        game.Popup->ProcessEscape(0);
        return;
    }
    if (!game.Popup->IsEnabled())
        game.Popup->ShowResults();
    if (MMSTATE.HasMidtownCD)
    {
        const i32 track = game.GetCDTrack(4);
        if (track != -1)
            AudMgr()->PlayCDTrack(track, true);
    }
}

static void RecoverDamage(mmGame& game)
{
    if (RaceWait(game) <= 0.0)
    {
        game.Player->Car.Model.Reset();
        game.Player->Car.Sim.CurrentDamage = 0.0f;
        game.GameState = 3;
    }
}

static void OpponentFinishMessage(mmGame& game, i32 opponent, i32 position)
{
    game.Player->Hud.SetMessage(game.OpponentNames.SubString(opponent).get_loc(), 5.0f, false);
    game.Player->Hud.SetMessage2(game.FinishMessages.SubString(position + 1).get_loc());
}

void mmGameSingle::FinishMessage(i32 opponent, i32 position)
{
    if (opponent != -1)
        return OpponentFinishMessage(*this, opponent, position);
    LocString* labels[] = {LOC_STRING(MM_IDS_79), LOC_STRING(MM_IDS_80), LOC_STRING(MM_IDS_81),
        LOC_STRING(MM_IDS_82), LOC_STRING(MM_IDS_83), LOC_STRING(MM_IDS_84), LOC_STRING(MM_IDS_85),
        LOC_STRING(MM_IDS_86)};
    if (position >= 0 && position < 8)
        Player->Hud.SetMessage(labels[position], 5.0f, true);
    else
        Player->Hud.SetMessage(LOC_STRING(MM_IDS_87), 5.0f, false);
}

void mmSingleCircuit::FinishMessage(i32 opponent, i32 position)
{
    if (opponent != -1)
        return OpponentFinishMessage(*this, opponent, position);
    LocString* labels[] = {LOC_STRING(MM_IDS_185), LOC_STRING(MM_IDS_186), LOC_STRING(MM_IDS_187),
        LOC_STRING(MM_IDS_188), LOC_STRING(MM_IDS_189), LOC_STRING(MM_IDS_190), LOC_STRING(MM_IDS_191),
        LOC_STRING(MM_IDS_192), LOC_STRING(MM_IDS_193)};
    Player->Hud.SetMessage(labels[position >= 0 && position < 8 ? position : 8], 5.0f, true);
}

void mmSingleBlitz::FinishMessage(i32)
{
    Player->Hud.SetMessage(LOC_STRING(MM_IDS_180), 5.0f, true);
}

i32 mmSingleCircuit::RegisterLap()
{
    const auto* hud = Player->Hud.CircuitHud;
    // completed_ is one-based. Index zero is the best-time word in 1560.
    if (hud->completed_ == 0)
        BestLapTime = hud->time_;
    else if (hud->completed_ > 0 && hud->completed_ <= 10)
        LapTimes[hud->completed_ - 1] = hud->time_;
    if (hud->time_ < BestLapTime || BestLapTime == 0.0f)
    {
        BestLapTime = hud->time_;
        return 1;
    }
    return 0;
}

static void PlayerResult(mmGame& game, i16& finished)
{
    ++finished;
    game.Popup->Results->AddName(finished, MMCURRPLAYER.Loaded ? MMCURRPLAYER.PlayerName : LocPlayerName,
        game.Player->Hud.LapTimer.GetTime());
}

static void ResultsCommentary(mmGame& game, i32 unlock, i16 place)
{
    if (game.VoiceCommentary)
    {
        if (unlock)
            game.VoiceCommentary->PlayUnlock(unlock);
        else
            game.VoiceCommentary->PlayResults(place);
    }
}

template <class Game, class Hit, class Message>
static void TrackOpponents(Game& game, Hit hit, Message message)
{
    for (i32 i = 0; i < AIMAP.NumOpponents && i < static_cast<i32>(Game::MaxOpponents); ++i)
    {
        auto& opponent = *AIMAP.Opponent(i);
        if (hit(i, opponent.Car))
            ++game.OppNumCheck[i];
        if (game.OppFinishPositions[i] || !opponent.IsFinished)
            continue;
        const f32 time = game.Player->Hud.ClockTimer.GetTime();
        ++game.NumFinished;
        game.Popup->Results->AddName(game.NumFinished, game.OpponentNames.SubString(i + 1).get(), time);
        game.OppFinishPositions[i] = game.NumFinished;
        if (game.GameState == 3)
        {
            message(i + 1, game.NumFinished - 1);
            RaceCue(game, 5);
        }
    }
}

void mmGameSingle::UpdateGame()
{
    auto& hud = Player->Hud;
    switch (GameState)
    {
        case 0:
            if (MMSTATE.GameMode != mmGameMode::Checkpoint)
            {
                if (MMSTATE.HasMidtownCD)
                    AudMgr()->PlayCDTrack(GetCDTrack(4), true);
                GameState = 3;
                break;
            }
            [[fallthrough]];
        case 1:
        case 2:
            if (Countdown(*this, LOC_STRING(MM_IDS_75), LOC_STRING(MM_IDS_76),
                    MMSTATE.GameMode == mmGameMode::Checkpoint ? LOC_STRING(MM_IDS_77) : nullptr, false))
            {
                EnableRacers();
                hud.StartTimers();
                hud.ResetTimers();
            }
            break;
        case 3:
            if (MMSTATE.GameMode == mmGameMode::Checkpoint && Waypoints->field_30)
            {
                ShowResults = true;
                GameState = 4;
                hud.LapTimer.Stop();
                Player->SetPostRaceCam();
                Player->ForceStop = 1;
                if (MMSTATE.HasMidtownCD)
                    AudMgr()->StopCD();
                FinishMessage(-1, NumFinished);
                hud.SetStandings(NumFinished + 1, AIMAP.NumOpponents + 1);
                RaceCue(*this, NumFinished ? 3 : 2);
                PlayerResult(*this, NumFinished);
                if (MMCURRPLAYER.Loaded)
                {
                    const i32 unlock = RegisterFinish();
                    ResultsCommentary(*this, unlock, NumFinished - 1);
                    const i32 last = CityList()->GetCurrentCity()->CheckpointCount - 1;
                    if (MMSTATE.EventId < last && MMCURRPLAYER.Loaded)
                    {
                        if (MMCURRPLAYER.GetCheckpointProgress(MMSTATE.EventId + 1))
                            Popup->Results->EnableNextRace();
                        else
                            Popup->Results->DisableNextRace();
                    }
                    if (MMSTATE.EventId == last)
                        Popup->Results->DisableNextRace();
                    MMCURRPLAYER.Save(MMCURRPLAYER.GetFileName(), 1);
                }
                GameStateWait = 5.0f;
            }
            else if (!MMSTATE.DisableDamage && Player->IsMaxDamaged())
            {
                if (MMSTATE.GameMode == mmGameMode::Checkpoint && GameState < 4)
                {
                    Waypoints->field_48 = 1;
                    EndByDamage(*this, true);
                    hud.SetMessage(LOC_STRING(MM_IDS_78), 5.0f, false);
                    hud.StopTimers();
                    Player->SetPostRaceCam();
                    GameStateWait = 5.0f;
                    GameState = 4;
                }
                else if (MMSTATE.GameMode == mmGameMode::Cruise)
                {
                    GameStateWait = 3.0f;
                    GameState = 7;
                }
            }
            break;
        case 4:
            FinishPopup(*this, InWater, false);
            break;
        case 7:
            if (RaceWait(*this) <= 0.0)
            {
                Player->ResetDamage();
                GameState = 3;
            }
            break;
    }
    if (MMSTATE.GameMode != mmGameMode::Cruise)
        UpdateScore();
    if (MMSTATE.GameMode == mmGameMode::Checkpoint && GameState >= 3)
        TrackOpponents(*this, [&](i32 i, mmCar& car) {
            return Waypoints->AnyAIWPHit(OppWaypointMask[i], car.Model.ChainId,
                car.GetICS()->Matrix, car.Sim.Dimensions, 5.0f);
        }, [&](i32 id, i32 place) { FinishMessage(id, place); });
}

void mmSingleCircuit::UpdateGame()
{
    auto& hud = Player->Hud;
    switch (GameState)
    {
        case 0:
        case 1:
        case 2:
            if (Countdown(*this, LOC_STRING(MM_IDS_RACE_READY), LOC_STRING(MM_IDS_RACE_SET),
                    LOC_STRING(MM_IDS_RACE_GO), false))
            {
                EnableRacers();
                hud.StartTimers();
                hud.ResetTimers();
            }
            break;
        case 3:
            if (!MMSTATE.DisableDamage && Player->IsMaxDamaged())
            {
                RaceCue(*this, 5);
                hud.SetMessage(LOC_STRING(MM_IDS_DAMAGE_PENALTY), 5.0f, false);
                if (VoiceCommentary)
                    VoiceCommentary->PlayTimePenalty();
                GameStateWait = 5.0f;
                GameState = 7;
            }
            if (MMCURRPLAYER.Loaded && hud.CircuitHud->completed_ == LapCounter)
            {
                RegisterLap();
                ++LapCounter;
            }
            break;
        case 4:
            FinishPopup(*this, false, false);
            break;
        case 7:
            RecoverDamage(*this);
            break;
    }
    if ((GameState == 3 || GameState == 7) && Waypoints->field_30)
    {
        ShowResults = true;
        GameState = 4;
        hud.SetStandings(NumFinished + 1, AIMAP.NumOpponents + 1);
        Player->SetPostRaceCam();
        Player->ForceStop = 1;
        hud.LapTimer.Stop();
        Player->Car.Sim.EnableDamage = false;
        if (MMSTATE.HasMidtownCD)
            AudMgr()->StopCD();
        FinishMessage(-1, NumFinished);
        RegisterLap();
        RaceCue(*this, NumFinished ? 3 : 2);
        const i32 unlock = RegisterFinish();
        ResultsCommentary(*this, unlock, NumFinished);
        PlayerResult(*this, NumFinished);
        if (MMCURRPLAYER.Loaded)
        {
            MMCURRPLAYER.Save(MMCURRPLAYER.GetFileName(), 1);
            if (MiscDataLoaded)
            {
                char amateur[] = "amateur", professional[] = "pro";
                MiscData.Save(MMSTATE.Difficulty == mmSkillLevel::Amateur ? amateur : professional, 1);
            }
        }
        if (MMSTATE.EventId == CityList()->GetCurrentCity()->CircuitCount - 1)
            Popup->Results->DisableNextRace();
        GameStateWait = 5.0f;
    }
    UpdateScore();
    if (MMSTATE.GameMode == mmGameMode::Circuit && GameState >= 3)
        TrackOpponents(*this, [&](i32 i, mmCar& car) {
            return Waypoints->Count > 0 && Waypoints->AIWPHit(OppNumCheck[i] % Waypoints->Count,
                car.Model.ChainId, car.GetICS()->Matrix, car.Sim.Dimensions, 5.0f);
        }, [&](i32 id, i32 place) { FinishMessage(id, place); });
}

void mmSingleBlitz::UpdateGame()
{
    auto stopWarning = [&](bool checkPlaying) {
        if (field_1E594)
        {
            field_1E594 = 0;
            field_1E5B0 = 1.0f;
            StartSounds->ActiveSound = 6;
            if (!checkPlaying || StartSounds->IsPlaying(0))
                StartSounds->Stop();
        }
    };
    auto& hud = Player->Hud;
    switch (GameState)
    {
        case 0:
        case 1:
        case 2:
            if (Countdown(*this, LOC_STRING(MM_IDS_171), LOC_STRING(MM_IDS_172), LOC_STRING(MM_IDS_173), true))
            {
                EnableRacers();
                hud.StartTimers();
                hud.BlitzTimer.Start();
                hud.ResetTimers();
            }
            break;
        case 3:
            if (hud.BlitzTimer.GetTime() < 10.0f)
                PlayTimerWarning(hud.BlitzTimer.GetTime());
            if (Waypoints->field_30)
            {
                ShowResults = true;
                GameState = 4;
                Player->SetPostRaceCam();
                Player->ForceStop = 1;
                hud.LapTimer.Stop();
                hud.BlitzTimer.Stop();
                stopWarning(false);
                if (MMSTATE.HasMidtownCD)
                    AudMgr()->StopCD();
                FinishMessage(NumFinished);
                RaceCue(*this, 2);
                PlayerResult(*this, NumFinished);
                if (MMCURRPLAYER.Loaded)
                {
                    const i32 unlock = RegisterFinish();
                    if (VoiceCommentary)
                    {
                        if (unlock)
                            VoiceCommentary->PlayUnlock(unlock);
                        else
                            VoiceCommentary->PlayWinResults();
                    }
                    MMCURRPLAYER.Save(MMCURRPLAYER.GetFileName(), 1);
                }
                if (MMSTATE.EventId == CityList()->GetCurrentCity()->BlitzCount - 1)
                    Popup->Results->DisableNextRace();
                GameStateWait = 5.0f;
            }
            else if (hud.BlitzTimer.GetTime() <= 0.0f)
            {
                stopWarning(false);
                if (MMSTATE.HasMidtownCD)
                    AudMgr()->StopCD();
                Waypoints->field_48 = 1;
                Waypoints->DeactivateFinish();
                RaceCue(*this, 3);
                hud.SetMessage(LOC_STRING(MM_IDS_174), 5.0f, false);
                hud.StopTimers();
                Player->ForceStop = 1;
                GameStateWait = 5.0f;
                GameState = 4;
            }
            else if (!MMSTATE.DisableDamage && Player->IsMaxDamaged())
            {
                stopWarning(true);
                Waypoints->field_48 = 1;
                Waypoints->DeactivateFinish();
                EndByDamage(*this, true);
                hud.SetMessage(LOC_STRING(MM_IDS_175), 5.0f, false);
                Player->SetPostRaceCam();
                hud.StopTimers();
                hud.BlitzTimer.Stop();
                GameStateWait = 5.0f;
                GameState = 4;
            }
            break;
        case 4:
            FinishPopup(*this, field_1E5B4 != 0, true);
            break;
        case 7:
            RecoverDamage(*this);
            break;
    }
    if (GameState >= 3)
    {
        for (i32 i = 0; i < AIMAP.NumOpponents && i < 8; ++i)
        {
            if (OppFinishPositions[i] || !AIMAP.Opponent(i)->IsFinished)
                continue;
            OppFinishPositions[i] = 1;
            const f32 time = hud.ClockTimer.GetTime();
            char label[64];
            std::snprintf(label, sizeof(label), "Opponent %d", i + 1);
            Popup->Results->AddName(++NumFinished, label, time);
            if (GameState == 3)
            {
                std::snprintf(label, sizeof(label), "Opponent %d finished", i + 1);
                hud.SetMessage(LOC_TEXT(label), 3.0f, false);
                RaceCue(*this, 5);
            }
        }
    }
}
"""


_SCORES = r"""
static double RaceDistance(mmCar& car, const Vector3& waypoint)
{
    const Vector3& position = car.GetICS()->Matrix.m3;
    const double x = static_cast<double>(position.x) - waypoint.x;
    const double y = static_cast<double>(position.y) - waypoint.y;
    const double z = static_cast<double>(position.z) - waypoint.z;
    return x * x + y * y + z * z;
}

template <class Game>
static void Standings(Game& game, bool show)
{
    auto* points = game.Waypoints;
    if (points)
        game.Player->Score = points->Cleared;
    const i32 score = game.Player->Score;
    const i32 count = AIMAP.NumOpponents < static_cast<i32>(Game::MaxOpponents)
        ? static_cast<i32>(AIMAP.NumOpponents) : static_cast<i32>(Game::MaxOpponents);
    i32 place = 1;
    if (points && points->Count > 0)
    {
        // Classify each driver once. The HUD and map share the order even
        // after a player manually selects a different checkpoint.
        struct Driver {
            i32 slot;
            i32 cleared;
            double distance;
        };
        Driver racing[Game::MaxOpponents + 1];
        i32 active = 0;
        i32 finished = 0;
        auto add = [&](i32 slot, i32 cleared, mmCar& car) {
            Vector3 goal;
            points->GetWaypoint(cleared == score ? points->Current : cleared % points->Count, goal);
            const double distance = RaceDistance(car, goal);
            racing[active++] = {slot, cleared, std::isfinite(distance) ? distance : std::numeric_limits<double>::max()};
        };

        if (!show && points->field_30)
            ++finished; // The HUD already holds the player's official finish.
        else
            add(-1, score, game.Player->Car);
        for (i32 i = 0; i < count; ++i)
        {
            auto& icon = game.OppIcons[i];
            icon.Enabled = true;
            if (game.OppFinishPositions[i])
            {
                icon.Place = game.OppFinishPositions[i];
                ++finished;
            }
            else
                add(i, game.OppNumCheck[i], AIMAP.Opponent(i)->Car);
        }

        std::sort(racing, racing + active, [](const Driver& a, const Driver& b) {
            if (a.cleared != b.cleared)
                return a.cleared > b.cleared;
            if (a.distance != b.distance)
                return a.distance < b.distance;
            return a.slot < b.slot;
        });
        for (i32 i = 0; i < active; ++i)
        {
            const i32 rank = finished + i + 1;
            if (racing[i].slot < 0)
                place = rank;
            else
                game.OppIcons[racing[i].slot].Place = rank;
        }
    }
    if (show)
        game.Player->Hud.SetStandings(place, count + 1);
}

void mmGameSingle::UpdateScore()
{
    Standings(*this, GameState < 4);
}

void mmSingleCircuit::UpdateScore()
{
    Standings(*this, GameState < 4 || GameState == 7);
}

// The payload follows mmInfoBase. Keep it compatible with the raw byte
// layout used for checksums, metadata and disk I/O in the other units.
struct RaceResult
{
    f32 time;
    char car[80];
    i32 score;
    i32 passed;
};
static_assert(sizeof(RaceResult) == sizeof(mmPlayerRecord::gap88));
static_assert(offsetof(RaceResult, score) == 0x54 && offsetof(RaceResult, passed) == 0x58);

static RaceResult ReadResult(const mmPlayerRecord& source)
{
    RaceResult result;
    std::memcpy(&result, source.gap88, sizeof(result));
    return result;
}

static i32 CountPassed(const mmPlayerRecord (&records)[12])
{
    i32 passed = 0;
    for (const auto& record : records)
        if (ReadResult(record).passed)
            ++passed;
    return passed;
}

i32 mmPlayerData::GetCheckpointPassed() { return CountPassed(CheckpointRecords); }
i32 mmPlayerData::GetCircuitPassed() { return CountPassed(CircuitRecords); }
i32 mmPlayerData::GetBlitzPassed() { return CountPassed(BlitzRecords); }

i32 mmPlayerData::GetTotalPassed()
{
    return GetCheckpointPassed() + GetCircuitPassed() + GetBlitzPassed();
}

i32 mmPlayerData::GetTotalScore()
{
    u32 total = 0;
    for (const auto& record : BlitzRecords)
        total += static_cast<u32>(ReadResult(record).score);
    for (const auto& record : CircuitRecords)
        total += static_cast<u32>(ReadResult(record).score);
    for (const auto& record : CheckpointRecords)
        total += static_cast<u32>(ReadResult(record).score);
    return mem::bit_cast<i32>(total);
}

void mmPlayerData::ResolveCheckpointProgress()
{
    for (i32 first = 0; first < 9; first += 3)
    {
        if (ReadResult(CheckpointRecords[first]).passed && ReadResult(CheckpointRecords[first + 1]).passed &&
            ReadResult(CheckpointRecords[first + 2]).passed)
            Progress |= 7 << (first + 3);
    }
}

i32 mmPlayerData::RegisterFinish(mmPlayerRecord record, i32 mode, i32 event)
{
    if (event < 0 || event >= 12)
        return 0;
    mmPlayerRecord* previous;
    switch (static_cast<mmGameMode>(mode))
    {
        case mmGameMode::Checkpoint: previous = &CheckpointRecords[event]; break;
        case mmGameMode::Circuit: previous = &CircuitRecords[event]; break;
        case mmGameMode::Blitz: previous = &BlitzRecords[event]; break;
        default: return 0;
    }
    const auto incoming = ReadResult(record);
    auto best = ReadResult(*previous);
    bool changed = false;
    if (best.time == 0.0f || best.time > incoming.time)
    {
        best.time = incoming.time;
        std::strncpy(best.car, incoming.car, sizeof(best.car));
        changed = true;
    }
    if (best.score < incoming.score)
    {
        best.score = incoming.score;
        changed = true;
    }
    if (incoming.passed)
    {
        best.passed = 1;
        changed = true;
    }
    std::memcpy(previous->gap88, &best, sizeof(best));
    if (static_cast<mmGameMode>(mode) == mmGameMode::Checkpoint)
        ResolveCheckpointProgress();
    return changed;
}

static i32 RaceInteger(double value)
{
    if (!(value >= std::numeric_limits<i32>::min() && value < 2147483648.0))
        return std::numeric_limits<i32>::min();
    return static_cast<i32>(value);
}

i32 mmGame::CalculateRaceScore(i32 place, i32 difficulty)
{
    const i32 points = place == 1 ? 50 : place == 2 ? 25 : place == 3 ? 10 : 0;
    const auto* vehicle = VehList()->GetVehicleInfo(MMSTATE.CarName);
    return vehicle ? RaceInteger(static_cast<double>(points) * vehicle->ScoringBias * difficulty) : 0;
}

static bool RaceSettingsMatch(mmGame& game, mmGameMode mode)
{
    const i32 event = MMSTATE.EventId;
    auto& race = *game.RaceData.get();
    const auto skill = MMSTATE.Difficulty;
    if (event < 0 || event >= race.GetNumRaces() ||
        race.GetNumCops(event, skill) != MMSTATE.CopDensity ||
        race.GetAmbientDensity(event, skill) != MMSTATE.AmbientDensity ||
        race.GetTimeOfDay(event, skill) != static_cast<i32>(MMSTATE.TimeOfDay) ||
        race.GetWeather(event, skill) != static_cast<i32>(MMSTATE.Weather))
        return false;
    if (mode != mmGameMode::Checkpoint && race.GetNumLaps(event, skill) != MMSTATE.NumLaps)
        return false;
    return mode != mmGameMode::Circuit || race.GetNumOpponents(event, skill) == MMSTATE.MaxOpponents;
}

static i32 RacePassed(i32 place)
{
    return (MMSTATE.Difficulty == mmSkillLevel::Amateur && place <= 3) ||
        (MMSTATE.Difficulty == mmSkillLevel::Professional && place <= 1);
}

i32 mmGameSingle::ProgressCheck(i32 event, i32 place)
{
    if (event >= 0 && event < 12 && ReadResult(MMCURRPLAYER.CheckpointRecords[event]).passed == 1)
        return 1;
    return RacePassed(place);
}

i32 mmSingleCircuit::ProgressCheck(i32, i32 place)
{
    return RacePassed(place);
}

i32 mmSingleBlitz::ProgressCheck(i32 event, i32)
{
    return event >= 0 && event < 12 && RaceSettingsMatch(*this, mmGameMode::Blitz);
}

static i32 PassedForMode(mmGameMode mode)
{
    if (mode == mmGameMode::Blitz)
        return MMCURRPLAYER.GetBlitzPassed();
    if (mode == mmGameMode::Circuit)
        return MMCURRPLAYER.GetCircuitPassed();
    return MMCURRPLAYER.GetCheckpointPassed();
}

struct UnlockTexts
{
    LocString* score;
    LocString* second;
    LocString* half;
    LocString* complete;
};

static i32 RecordResult(mmGame& game, mmGameMode mode, f32 time, i32 score, i32 passed, UnlockTexts messages)
{
    if (!game.IsChicago)
        return 0;
    const i32 oldProgress = MMCURRPLAYER.Progress;
    const i32 oldPassed = PassedForMode(mode);
    const i32 oldTotal = MMCURRPLAYER.GetTotalPassed();
    const u32 oldScore = static_cast<u32>(MMCURRPLAYER.GetTotalScore());
    RaceResult result {};
    result.time = time;
    std::strncpy(result.car, MMSTATE.CarName, sizeof(result.car));
    result.passed = passed;
    result.score = score;
    mmPlayerRecord record;
    std::memcpy(record.gap88, &result, sizeof(result));
    MMCURRPLAYER.RegisterFinish(record, static_cast<i32>(MMSTATE.GameMode), MMSTATE.EventId);

    auto& results = *game.Popup->Results;
    i32 unlock = 0;
    const auto* car = VehList()->GetVehicleInfo("vppanozgt");
    if (car && static_cast<u32>(MMCURRPLAYER.GetTotalScore()) >= static_cast<u32>(car->UnlockScore) &&
        MMCURRPLAYER.Difficulty == 1 && oldScore < static_cast<u32>(car->UnlockScore))
    {
        unlock |= 4;
        results.SetMessage(messages.score);
    }
    const i32 total = MMCURRPLAYER.GetTotalPassed();
    if (oldTotal != total && total == 2)
    {
        unlock |= 8;
        results.SetMessage(messages.second);
    }
    const auto* city = CityList()->GetCurrentCity();
    const i32 count = mode == mmGameMode::Blitz ? city->BlitzCount :
        mode == mmGameMode::Circuit ? city->CircuitCount : city->CheckpointCount;
    const i32 now = PassedForMode(mode);
    if (oldPassed != now && now == count / 2)
    {
        unlock |= 2;
        results.SetMessage(messages.half);
    }
    if (mode == mmGameMode::Checkpoint && oldProgress != MMCURRPLAYER.Progress)
    {
        unlock |= 1;
        results.SetMessage(LOC_STRING(MM_IDS_91));
    }
    if (oldPassed != now && now == count)
    {
        unlock |= 16;
        results.SetMessage(messages.complete);
    }
    return unlock;
}

static void SaveLeaderboard(mmGame& game)
{
    char amateur[] = "amateur", pro[] = "pro";
    game.MiscData.Save(MMSTATE.Difficulty == mmSkillLevel::Amateur ? amateur : pro, 1);
}

i32 mmGameSingle::RegisterFinish()
{
    Popup->Results->SetMessage(LOC_TEXT(""));
    if (CHEATING || !RaceSettingsMatch(*this, mmGameMode::Checkpoint))
        return 0;
    const f32 time = Player->Hud.LapTimer.GetTime();
    const i32 passed = ProgressCheck(MMSTATE.EventId, NumFinished);
    const i32 score = CalculateRaceScore(NumFinished, RaceInteger(MMSTATE.RaceDifficulty));
    const i32 unlock = RecordResult(*this, mmGameMode::Checkpoint, time, score, passed,
        {LOC_STRING(MM_IDS_88), LOC_STRING(MM_IDS_89), LOC_STRING(MM_IDS_90),
        MMSTATE.Difficulty == mmSkillLevel::Amateur ? LOC_STRING(MM_IDS_92) : LOC_STRING(MM_IDS_93)});
    if (MiscDataLoaded && MiscData.CheckCheckpoint(MMCURRPLAYER.GetName(), time, MMSTATE.EventId,
            MMSTATE.CarName, passed, score))
        SaveLeaderboard(*this);
    return unlock;
}

i32 mmSingleCircuit::RegisterFinish()
{
    Popup->Results->SetMessage(LOC_TEXT(""));
    if (CHEATING || !RaceSettingsMatch(*this, mmGameMode::Circuit))
        return 0;
    const i32 passed = ProgressCheck(MMSTATE.EventId, NumFinished + 1);
    const i32 score = CalculateRaceScore(NumFinished + 1, RaceInteger(MMSTATE.RaceDifficulty));
    const i32 unlock = RecordResult(*this, mmGameMode::Circuit, BestLapTime, score, passed,
        {LOC_STRING(MM_IDS_194), LOC_STRING(MM_IDS_195), LOC_STRING(MM_IDS_196), LOC_STRING(MM_IDS_197)});
    if (MiscDataLoaded)
    {
        for (i32 i = 0; i < MMSTATE.NumLaps && i < 10; ++i)
            MiscData.CheckCircuit(MMCURRPLAYER.GetName(), LapTimes[i], MMSTATE.EventId,
                MMSTATE.CarName, passed, i ? 0 : score);
    }
    return unlock;
}

i32 mmSingleBlitz::RegisterFinish()
{
    Popup->Results->SetMessage(LOC_TEXT(""));
    const i32 passed = ProgressCheck(MMSTATE.EventId, NumFinished + 1);
    if (CHEATING || !passed)
        return 0;
    const f32 time = Player->Hud.LapTimer.GetTime();
    const i32 score = CalculateRaceScore(1, RaceInteger(MMSTATE.RaceDifficulty));
    const i32 unlock = RecordResult(*this, mmGameMode::Blitz, time, score, 1,
        {LOC_STRING(MM_IDS_176), LOC_STRING(MM_IDS_177), LOC_STRING(MM_IDS_178), LOC_STRING(MM_IDS_179)});
    if (MiscDataLoaded && MiscData.CheckBlitz(MMCURRPLAYER.GetName(), time, MMSTATE.EventId,
            MMSTATE.CarName, 1, score))
        SaveLeaderboard(*this);
    return unlock;
}
"""


_READERS = r"""
void mmPlayerData::Reset()
{
    Difficulty = 0;
    Progress = 7;
    Loaded = false;
    LastCarColor = 0;
    LastGamePicked = 1;
    LastRacePicked = 0;
    std::memset(PlayerName, 0, sizeof(PlayerName));
    std::memset(NetName, 0, sizeof(NetName));
    std::memset(FileName, 0, sizeof(FileName));
    std::memset(LastCarPicked, 0, sizeof(LastCarPicked));
    for (auto& record : CheckpointRecords)
        record.Reset();
    for (auto& record : CircuitRecords)
        record.Reset();
    for (auto& record : BlitzRecords)
        record.Reset();
}

static bool SetProfileName(char (&to)[40], const char* from)
{
    if (!from)
        return false;
    usize length = 0;
    while (length < sizeof(to) && from[length])
        ++length;
    if (length == sizeof(to))
        return false;
    std::memmove(to, from, length + 1);
    return true;
}

void mmPlayerData::SetName(char* name)
{
    if (SetProfileName(PlayerName, name))
        Loaded = true;
}

void mmPlayerData::SetNetName(char* name)
{
    SetProfileName(NetName, name);
}

char* mmPlayerData::GetNetName()
{
    return NetName;
}

void mmPlayerData::SetFileName(char* name)
{
    SetProfileName(FileName, name);
}

i32 mmPlayerRecord::LoadBinary(Stream* input)
{
    u32 crc;
    if (!input || input->Read(&crc, 4) != 4)
        return 0;
    mmPlayerRecord pending;
    if (!VisitRecord(pending, [input](u8* bytes, u32 length) {
            return input->Read(bytes, length) == static_cast<isize>(length);
        }) || pending.ComputeCRC() != crc)
        return 0;
    std::memcpy(gap88, pending.gap88, sizeof(gap88));
    return 1;
}

i32 mmPlayerData::LoadBinary(char* name)
{
    char path[256];
    if (!ProfileSavePath(path, FilePath, name))
        return 0;
    Ptr<Stream> input = as_ptr arts_fopen(path, "r");
    i32 type;
    u32 crc;
    if (!input || input->Read(&type, 4) != 4 || type != Type || input->Read(&crc, 4) != 4)
        return 0;

    // Reject a corrupt or truncated save without mixing partial results
    // with the user's previous profile. Check the same fields as SaveBinary.
    mmPlayerData pending;
    pending.Reset();
    if (!VisitPlayer(pending, [&](u8* bytes, u32 length) {
            return input->Read(bytes, length) == static_cast<isize>(length);
        }))
        return 0;
    if (pending.ComputeCRC() != crc)
    {
        Displayf("crc failed.");
        return 0;
    }
    if (!std::memchr(pending.PlayerName, 0, sizeof(PlayerName)) ||
        !std::memchr(pending.NetName, 0, sizeof(NetName)) ||
        !std::memchr(pending.FileName, 0, sizeof(FileName)) ||
        !std::memchr(pending.LastCarPicked, 0, sizeof(LastCarPicked)))
        return 0;
    auto records = [&](mmPlayerRecord (&items)[12]) {
        i32 count;
        if (input->Read(&count, 4) != 4 || count < 0 || count > 12)
            return false;
        for (i32 i = 0; i < count; ++i)
        {
            if (!items[i].LoadBinary(input.get()))
            {
                Errorf("CRC failed.");
                return false;
            }
        }
        return true;
    };
    if (!records(pending.CheckpointRecords) || !records(pending.CircuitRecords) || !records(pending.BlitzRecords))
        return 0;

    Progress = pending.Progress;
    Difficulty = pending.Difficulty;
    LastCarColor = pending.LastCarColor;
    LastGamePicked = pending.LastGamePicked;
    LastRacePicked = pending.LastRacePicked;
    std::memcpy(LastCarPicked, pending.LastCarPicked, sizeof(LastCarPicked));
    std::memcpy(PlayerName, pending.PlayerName, sizeof(PlayerName));
    std::memcpy(NetName, pending.NetName, sizeof(NetName));
    std::memcpy(FileName, pending.FileName, sizeof(FileName));
    for (i32 i = 0; i < 12; ++i)
    {
        CheckpointRecords[i] = pending.CheckpointRecords[i];
        CircuitRecords[i] = pending.CircuitRecords[i];
        BlitzRecords[i] = pending.BlitzRecords[i];
    }
    return 1;
}

i32 mmPlayerData::Load(char* name)
{
    Loaded = LoadBinary(name) != 0;
    return Loaded;
}
"""
