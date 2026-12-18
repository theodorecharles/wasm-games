"""Open1560 editor input and local multiplayer object lifetimes.

Mode initialization invokes existing owner imports. No networking, account,
media or audio backend is implemented by this translation unit.
"""

from hashlib import sha256
import re


_ASSEMBLY = "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c"


def _mode(assembly, name):
    # The original vtable includes developer methods the standalone engine
    # omits. Check the virtual dispatch target before naming the call.
    table = assembly.split(f"??_7{name}@@6B@ dd offset ", 1)[1].split("\n\n", 1)[0]
    if table.splitlines()[0x78 // 4].strip() != "dd offset ?InitRoster@mmGameMulti@@UAEXXZ":
        raise ValueError(f"Unexpected {name} roster slot")
    ctor = assembly.split(f"??0{name}@@QAE@XZ PROC PUBLIC\n", 1)[1].split(" ENDP", 1)[0]
    dtor = assembly.split(f"??1{name}@@UAE@XZ PROC PUBLIC\n", 1)[1].split(" ENDP", 1)[0]
    if not re.search(r"mov dword ptr \[esi\+1E578h\], (0|edi)", ctor):
        raise ValueError(f"Missing {name} Waypoints reset")
    marker = re.search(r"push offset (asc_[0-9A-F]+)\n    mov [^\n]+\n    call \?BeginMemStat@@", dtor)
    if not marker or f"{marker[1]} db '{name} Destructor',0\n" not in assembly:
        raise ValueError(f"Unexpected {name} allocation scope")
    if name == "mmMultiCR":
        return _CR
    return _LIFETIME.replace("@CLASS@", name)


def generate(assembly: str) -> str:
    if sha256(assembly.encode("utf-8")).hexdigest() != _ASSEMBLY:
        raise ValueError("Expected pinned Open1560 game.asm for mode lifetimes")
    types = ("mmMultiRace", "mmMultiBlitz", "mmMultiCircuit", "mmMultiCR")
    return _HEADERS + _EDITOR + _SHARED + "".join(_mode(assembly, name) for name in types) + _INIT


_HEADERS = r"""// Translated from supplied GPL-3.0 Open1560 game.asm.
#include "midtown.h"
#include "arts7/lamp.h"
#include "data7/memstat.h"
#include "eventq7/active.h"
#include "mmai/aiMap.h"
#include "mmaudio/sound.h"
#include "mmcamcs/viewcs.h"
#include "mmcar/netaudiomanager.h"
#include "mmcity/cullcity.h"
#include "mmcity/positions.h"
#include "mmcityinfo/state.h"
#include "mmgame/gameedit.h"
#include "mmgame/multiblitz.h"
#include "mmgame/multicircuit.h"
#include "mmgame/multicr.h"
#include "mmgame/multirace.h"
#include "mmgame/player.h"
#include "mmgame/popup.h"
#include "mmgame/waypoints.h"
#include "mmgame/wpobject.h"
#include "mmgame/wphud.h"
#include "mminput/input.h"
#include "mmnetwork/network.h"
#include <cstddef>
#include <cstring>

static_assert(offsetof(mmNetObject, IsEnabled) == sizeof(asNetObject) + 0x5C);
static_assert(offsetof(mmNetObject, Score) == sizeof(asNetObject) + 8);
static_assert(offsetof(mmStatePack, TimeLimit) == 0x110);
static_assert(sizeof(mmGameEdit::Points) == 100 * sizeof(mmWaypointObject*));

"""


_EDITOR = r"""
// The editor's two widget methods are only declared under ARTS_DEV_BUILD.
// The keyboard path uses both, including in the standalone engine.
static void SetEditedPoint(mmGameEdit& editor, mmWaypointObject& point)
{
    point.Position = editor.PointLocation;
    point.SetHeading(editor.PointHeading);
    point.Type = editor.PointType;
    point.Radius = mem::bit_cast<i32>(editor.PointRadius);
    point.RadiusSqr = mem::bit_cast<i32>(editor.PointRadius * editor.PointRadius);
    point.Move();
    editor.RegisterMapObjects();
}

static void ReadEditedPoint(mmGameEdit& editor, const mmWaypointObject& point)
{
    editor.PointLocation = point.Position;
    editor.PointHeading = mem::bit_cast<f32>(point.Heading);
    editor.PointType = point.Type;
    editor.PointRadius = mem::bit_cast<f32>(point.Radius);
}

void mmGameEdit::UpdateDebugKeyInput(i32 key)
{
    if (key != 'P' && key != 'U' && key != 'D')
        return;
    auto align = [&]() { Player->Car.GetICS()->Matrix.m3 = Player->ViewCS->Matrix.m3; };
    if (key != 'D')
    {
        if (key == 'U')
        {
            char empty[] = "";
            Player->Hud.RecordPosition(Popup->GetComment());
            Popup->SetComment(empty);
        }
        const i32 count = GetPositionCount();
        if (count <= 0 || CurrentPoint < 0 || CurrentPoint >= 100 || NumPoints < 0 || NumPoints >= 100 ||
            !Points[CurrentPoint])
            return;
        const Vector4& position = GetPositionVector4(count - 1);
        PointLocation = Vector3(position.x, position.y, position.z);
        PointHeading = position.w;
        auto& point = *Points[CurrentPoint];
        SetEditedPoint(*this, point);
        point.Activate();
        ++NumPoints;
        ++CurrentPoint;
        RegisterMapObjects();
        if (CurrentPoint < 100 && Points[CurrentPoint])
            ReadEditedPoint(*this, *Points[CurrentPoint]);
        if (key == 'U')
            align();
    }
    align();
}
"""


_SHARED = r"""
i32 TwoPlayers = 0;

// The standalone engine has abstract mmGame and mmGameMulti bases. Their
// actual subobjects are constructed once by the C++ object lifetime rules.
mmGameMulti::mmGameMulti()
    : Time(0.0f), Waypoints(nullptr), field_1E58C(0), field_1E590(0), field_1E594(4.5f),
      field_1EE4C{}, field_1EE9C(0), NoKicking(false)
{
    ActiveFlag |= 2;
}

mmGameMulti::~mmGameMulti()
{
    ActiveFlag &= ~2;
}

static void DetachMode(mmGameMulti& game)
{
    game.ClearNetObjects();
    if (NETAUDMGRPTR)
    {
        game.RemoveChild(NETAUDMGRPTR);
        delete NETAUDMGRPTR;
    }
    game.QuitNetwork();
}

static void AttachCars(mmGameMulti& game)
{
    game.AddChild(game.Player.get());
    for (auto& object : game.NetObjects)
        game.AddChild(&object);
    if (game.HasAIMap)
        game.AddChild(&AIMAP);
    game.AddChild(game.pCullCity.get());
    game.AddChild(&game.Icons);
}

static void AttachDisplays(mmGameMulti& game)
{
    game.AddChild(&game.Player->HudMap);
    game.AddChild(&game.Player->Hud);
    game.LampCS->AddChild(game.Lamp.get());
    game.AddChild(game.LampCS.get());
    game.AddChild(game.Popup.get());
}

static void AttachRace(mmGameMulti& game, u8* state)
{
    for (auto& slot : game.field_1EE4C)
        slot = nullptr;
    std::memset(state, 0, sizeof(i32));
    AttachCars(game);
    if (game.Waypoints)
        game.AddChild(game.Waypoints);
    AttachDisplays(game);
}
"""


_LIFETIME = r"""
@CLASS@::@CLASS@()
{
    Waypoints = nullptr;
}

@CLASS@::~@CLASS@()
{
    ARTS_MEM_STAT("@CLASS@ Destructor");
    delete Waypoints;
    StartSounds.reset();
    Waypoints = nullptr;
    DetachMode(*this);
}

mmWaypoints* @CLASS@::GetWaypoints()
{
    return Waypoints;
}

void @CLASS@::InitMyPlayer()
{
    Player = arnew mmPlayer();
}

void @CLASS@::UpdateGameInput(i32 key)
{
    if (!Waypoints || Waypoints->Mode != 2)
        return;
    if (key == IOID_WYPTN)
        Waypoints->GetNextWaypoint();
    else if (key == IOID_WYPTP)
        Waypoints->GetLastWaypoint();
}
"""


_CR = r"""
mmMultiCR::mmMultiCR()
{
    Waypoints = nullptr;
    field_1EEA8 = nullptr;
    field_1EEAC = nullptr;
    field_1EEB0 = nullptr;
    GoldCarrier = nullptr;
    field_1EEE4 = 0;
    NumGoldPositions = 0;
    GoldPositions = nullptr;
    GoldIndex = 0;
    MMSTATE.DisableDamage = false;
    BlueScore = 0;
    RedScore = 0;
    field_1EEF0 = 0;
    TimesGoldStolen = 0;
    field_1EEF8 = 0.0f;
    TwoPlayers = 0;
}

// AddChild borrows the node. Only AdoptChild transfers ownership to
// asNode. The city owns the separate model instances, each waypoint
// wrapper detaches itself in asNode::~asNode if still parented.
static void ReleaseCRWaypoints(mmMultiCR& game)
{
    delete game.field_1EEA8;
    game.field_1EEA8 = nullptr;
    delete game.field_1EEAC;
    game.field_1EEAC = nullptr;
    delete game.field_1EEB0;
    game.field_1EEB0 = nullptr;
}

mmMultiCR::~mmMultiCR()
{
    ARTS_MEM_STAT("mmMultiCR Destructor");
    StartSounds.reset();
    ReleaseCRWaypoints(*this);
    delete[] GoldPositions;
    DetachMode(*this);
}
"""


_INIT = r"""
void mmMultiRace::InitHUD()
{
    if (MMSTATE.GameMode == mmGameMode::Checkpoint && Waypoints)
        Player->Hud.WpHud->Init(Waypoints->Count - 1, &Waypoints->Progress, &Waypoints->Current, 1);
    Player->Hud.Reset();
    Player->Hud.StopTimers();
}

void mmMultiBlitz::InitHUD()
{
    if (Waypoints)
        Player->Hud.WpHud->Init(Waypoints->Count - 1, &Waypoints->Progress, &Waypoints->Current, 1);
    Player->Hud.BlitzTimer.StartTime = MMSTATE.TimeLimit;
    Player->Hud.ClockTimer.Init(true, MMSTATE.TimeLimit);
    Player->Hud.StopTimers();
    Player->Hud.Reset();
}

void mmMultiCircuit::InitHUD()
{
    if (Waypoints)
        Player->Hud.SetWPCleared(0, Waypoints->Count);
    Player->Hud.Reset();
    Player->Hud.StopTimers();
}

i32 mmMultiBlitz::Init()
{
    EnableAI = false;
    if (!mmGameMulti::Init())
        return 0;
    GameState = 0;
    Player->Hud.ResetTimers();
    Player->Hud.StopTimers();
    AttachRace(*this, gap1EEA8);
    InitRoster();
    Player->Hud.BlitzTimer.StartTime = MMSTATE.TimeLimit;
    return 1;
}

i32 mmMultiCircuit::Init()
{
    EnableAI = false;
    if (!mmGameMulti::Init())
        return 0;
    GameState = 0;
    Player->Hud.ResetTimers();
    Player->Hud.StopTimers();
    AttachRace(*this, gap1EEA8);
    InitRoster();
    return 1;
}

i32 mmMultiRace::Init()
{
    if (MMSTATE.GameMode == mmGameMode::Cruise)
        MMSTATE.EventId = 25;
    else
        EnableAI = false;
    if (!mmGameMulti::Init())
        return 0;
    GameState = 0;
    AttachRace(*this, gap1EEA8);
    if (MMSTATE.GameMode != mmGameMode::Checkpoint)
    {
        ChangePlayerData();
        SendMsg(0x1FA);
    }
    InitRoster();
    return 1;
}

i32 mmMultiCR::Init()
{
    if (!mmGameMulti::Init())
        return 0;
    GameState = 0;
    AttachCars(*this);
    AddChild(field_1EEB0);
    AddChild(field_1EEA8);
    AttachDisplays(*this);
    ChangePlayerData();
    SendMsg(0x25C);
    InitRoster();
    for (i32 i = 0; i < 8; ++i)
    {
        auto& object = NetObjects[i];
        if (object.IsEnabled && object.PlayerID != NETMGR.LocalPlayerID())
        {
            Player->Hud.AddPlayer(const_cast<char*>(object.GetNodeName()), object.PlayerID,
                object.Score, mem::bit_cast<i32>(OppIcons[i].Color));
        }
    }
    return 1;
}
"""
