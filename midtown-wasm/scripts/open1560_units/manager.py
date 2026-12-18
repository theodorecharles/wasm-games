"""Open1560 MM1 game manager, REPLAY10 input, viewport bars and fade card.

The game-mode jump tables, replay record layout and constants come from the
pinned build. Existing mmgame/gameman.cpp owns the replay array and tick,
reset, cull, menu and statistics implementations. Use native members rather
than original absolute offsets: standalone asNode omits developer fields.
"""

from hashlib import sha256
import re


_ASSEMBLY_SHA256 = "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c"


def _card_layout(source):
    # Card2D's last dword is unused in all non-developer entry points.
    old = "    u8 gap20[0x18];"
    if source.count(old) != 1:
        raise ValueError("Unexpected Card2D storage")
    return source.replace(old, """    f32 x_, y_, width_, height_;
    u32 color_ {};
    u32 field_34_;""")


def _blitz_layout(source):
    old = "    u8 gap1E570[0x48];"
    if source.count(old) != 1:
        raise ValueError("Unexpected mmSingleBlitz layout")
    return source.replace(old, """    foobar FooBar {};
    mmWaypoints* Waypoints {};
    i32 field_1E594 {};
    i16 OppFinishPositions[8] {};
    i16 NumFinished {};
    f32 field_1E5AC {};
    f32 field_1E5B0 {1.0f};
    i32 field_1E5B4 {};""")


def _editor_layout(source):
    old = "    u8 gap1E570[0x1C8];"
    if source.count(old) != 1:
        raise ValueError("Unexpected mmGameEdit layout")
    return source.replace(old, """    class mmWaypointObject* Points[100] {};
    Vector3** MapPoints {};
    Matrix34** PlayerMatrix {};
    i32 NumPoints {};
    i32 CurrentPoint {};
    Vector3 PointLocation {};
    f32 PointHeading {};
    f32 PointRadius {12.0f};
    i32 PointType {};
    Vector3 StartPosition {};
    f32 StartHeading {};""")


PORTS = {
    "mmeffects/card2d.h": ("1b173aad6a4923bd1aacdad5d9e5719ddf8a60c612d12818c5eba0d37e170829", _card_layout),
    "mmgame/singleblitz.h": ("2e3059be377b00746017155e27f8e4a25e899496e7c23109abfdddc0df9c5bf6", _blitz_layout),
    "mmgame/gameedit.h": ("8f2e500d4a98b0b1f85790182ffbf37b1391ebd066ea5e6c438438d3324910e6", _editor_layout),
}


def _dispatch(ctor, label, count):
    """Resolve each switch entry to its constructor and typed member."""
    table = ctor.split(label + " dd ", 1)[1].split("\n\n", 1)[0]
    targets = []
    for line in table.splitlines():
        entry = re.fullmatch(r"\s*(?:dd )?(?:(\d+) dup \()?offset (loc_[0-9A-F]+)\)?", line)
        if not entry:
            raise ValueError("Changed mmGameManager mode table")
        targets.extend([entry[2]] * int(entry[1] or 1))
    names = ("Cruise", "Checkpoint", "CnR", "Circuit", "Blitz", "Edit")
    if len(targets) != count or count > len(names):
        raise ValueError("Unexpected number of MM1 game modes")
    cases = []
    for mode, target in zip(names, targets):
        if target == "loc_4041DB":  # no single-player CnR implementation
            continue
        block = ctor.split("\n" + target + ":\n", 1)[1].split("\n\n", 1)[0]
        constructor = re.search(r"call \?\?0mm(\w+)@@QAE@XZ", block)
        if not constructor:
            raise ValueError("Missing game-mode constructor")
        slot = constructor[1]
        if slot not in ("GameSingle", "SingleCircuit", "SingleBlitz", "GameEdit",
                        "MultiRace", "MultiCR", "MultiCircuit", "MultiBlitz"):
            raise ValueError("Unrecognized mmGameManager member")
        cases.append(f"        case mmGameMode::{mode}: launch({slot}); break;")
    return "\n".join(cases)


def _metadata(assembly, name):
    # The assembly names asNode as the direct metadata parent even for
    # classes derived from mmGame. The abstract type has no factory.
    initializer = assembly.split(f"    mov ecx, offset ?{name}MetaClass@@3VMetaClass@@A\n", 1)[0]
    initializer = initializer.rsplit(" PROC PRIVATE\n", 1)[1]
    if f"push offset ?DeclareFields@{name}@@SAXXZ" not in initializer or \
            "push offset ?asNodeMetaClass@@3VMetaClass@@A" not in initializer:
        raise ValueError(f"Unexpected {name} metadata")
    factory = "nullptr" if name == "mmGame" else f"MetaNew<{name}>"
    marker = "push 0\n" if name == "mmGame" else f"push offset ?new_{name}@@YAPAXH@Z\n"
    if marker not in initializer:
        raise ValueError(f"Unexpected {name} factory")
    return f"""
void {name}::DeclareFields()
{{
    GetMetaClass<asNode>()->DeclareFields();
}}

MetaClass {name}MetaClass {{"{name}", sizeof({name}),
    {factory}, MetaDelete<{name}>, {name}::DeclareFields, GetMetaClass<asNode>()}};

template <>
MetaClass* GetMetaClass<{name}>()
{{
    return &{name}MetaClass;
}}

MetaClass* {name}::GetClass()
{{
    return &{name}MetaClass;
}}
"""


def generate(assembly: str) -> str:
    if sha256(assembly.encode("utf-8")).hexdigest() != _ASSEMBLY_SHA256:
        raise ValueError("Expected pinned Open1560 game.asm for game manager")
    ctor = assembly.split("??0mmGameManager@@QAE@XZ PROC PUBLIC\n", 1)[1].split(
        "??0mmGameManager@@QAE@XZ ENDP", 1)[0]
    records = ("mmGameManager", "mmGame", "mmGameEdit", "mmSingleBlitz", "mmSingleCircuit", "mmGameSingle")
    metadata = "".join(_metadata(assembly, name) for name in records)
    return (_SOURCE.replace("@METADATA@", metadata)
            .replace("@SINGLE@", _dispatch(ctor, "sym_404260", 6))
            .replace("@MULTI@", _dispatch(ctor, "sym_40424C", 5)))


_SOURCE = r"""// Translated from the pinned GPL-3.0 Open1560 game.asm.
#include "midtown.h"
#include "agi/bitmap.h"
#include "agi/pipeline.h"
#include "agi/rsys.h"
#include "agi/viewport.h"
#include "agiworld/meshlight.h"
#include "arts7/camera.h"
#include "arts7/cullmgr.h"
#include "arts7/lamp.h"
#include "arts7/sim.h"
#include "data7/ipc.h"
#include "data7/memstat.h"
#include "data7/metadefine.h"
#include "eventq7/eventq.h"
#include "localize/localize.h"
#include "memory/stack.h"
#include "mmai/aiMap.h"
#include "mmanim/bridge.h"
#include "mmaudio/manager.h"
#include "mmaudio/mmvoicecommentary.h"
#include "mmaudio/sound.h"
#include "mmcamcs/viewcs.h"
#include "mmcity/cullcity.h"
#include "mmcityinfo/citylist.h"
#include "mmcityinfo/playerdata.h"
#include "mmcityinfo/racedata.h"
#include "mmcityinfo/state.h"
#include "mmcityinfo/vehlist.h"
#include "mmeffects/card2d.h"
#include "mmgame/gameman.h"
#include "mmgame/gameedit.h"
#include "mmgame/gamesingle.h"
#include "mmgame/mmambientaudio.h"
#include "mmgame/multiblitz.h"
#include "mmgame/multicircuit.h"
#include "mmgame/multicr.h"
#include "mmgame/multirace.h"
#include "mmgame/player.h"
#include "mmgame/popup.h"
#include "mmgame/singleblitz.h"
#include "mmgame/singlecircuit.h"
#include "mmgame/waypoints.h"
#include "mmgame/wpobject.h"
#include "mminput/input.h"
#include "mmphysics/phys.h"
#include "stream/stream.h"
#include "vector7/randmath.h"
#include <cstddef>
#include <cstring>
#include <type_traits>
#include <utility>

static_assert(sizeof(mmGameManager) == sizeof(asNode) + 0x3C);
static_assert(sizeof(mmScreenClearFlunky) == sizeof(asNode));
static_assert(sizeof(Card2D) == sizeof(asNode) + 0x18);
static_assert(offsetof(mmStatePack, InputType) == 0x08);
static_assert(offsetof(mmStatePack, NetworkStatus) == 0x0C);
static_assert(offsetof(mmStatePack, GameMode) == 0x2C);
static_assert(offsetof(mmStatePack, DisableDamage) == 0x118);
static_assert(offsetof(mmStatePack, Difficulty) == 0x12C);
static_assert(offsetof(mmStatePack, ShowPositions) == 0x2E7);

extern Card2D* ResetFadeCard;
extern void ShowGameManagerStats();
mmGameManager* mmGameManager::Instance = nullptr;
static ipcMessageQueue managerQueue;  // sym_6A6D30

// Match the definition and storage in mmgame/gameman.cpp.
struct mmReplayFrame
{
    f32 UpdateDelta;
    f32 TotalElapsed;
    i8 Steering;
    u8 Brakes;
    u8 Throttle;
};
static_assert(sizeof(mmReplayFrame) == 12);
static_assert(offsetof(mmReplayFrame, Steering) == 8 &&
    offsetof(mmReplayFrame, Brakes) == 9 && offsetof(mmReplayFrame, Throttle) == 10);
static constexpr usize MaxReplayFrames = 18000;
extern mmReplayFrame ReplayData[MaxReplayFrames];

void randcall()
{
    DebugLog(0x646E6172, nullptr, 0);
}

mmGameManager::mmGameManager()
    : Current(nullptr), GameSingle(nullptr), SingleCircuit(nullptr), SingleBlitz(nullptr),
      MultiRace(nullptr), MultiCR(nullptr), MultiCircuit(nullptr), MultiBlitz(nullptr), GameEdit(nullptr),
      InReplay(false), Frame(0), PendingFrames(0), NeedsReset(false), ReplayBitmap(nullptr), field_58(0)
{
#ifdef ARTS_DEV_BUILD
    CullMgr()->AddPage(ShowGameManagerStats);
#endif
    auto clear = arnew mmScreenClearFlunky();
    clear->SetNodeFlag(NODE_FLAG_UPDATE_PAUSED);
    AdoptChild(std::move(clear));

    (new mmVehList())->LoadAll();
    (new mmCityList())->LoadAll();
    CityList()->SetCurrentCity(CityName);
    Instance = this;
    ReplayBitmap = as_raw Pipe()->GetBitmap("replay", 0.0f, 0.0f, 1);

    // Init is nonvirtual. Retain the concrete type until after each call.
    auto launch = [this](auto*& mode) {
        using Game = std::remove_pointer_t<std::decay_t<decltype(mode)>>;
        mode = new Game();
        mode->Init();
        Current = mode;
        AddChild(mode);
    };
    if (MMSTATE.NetworkStatus == 0)
    {
        switch (MMSTATE.GameMode)
        {
@SINGLE@
        }
    }
    else if (MMSTATE.NetworkStatus == 1 || MMSTATE.NetworkStatus == 2)
    {
        switch (MMSTATE.GameMode)
        {
@MULTI@
        }
    }
    else
    {
        // The fallback path publishes Current before initialization.
        Current = GameSingle = new mmGameSingle();
        GameSingle->Init();
        AddChild(GameSingle);
    }
    if (!Current)
        Quitf("Invalid game mode %d for network status %d", static_cast<i32>(MMSTATE.GameMode), MMSTATE.NetworkStatus);
    Current->SetIconsState();

    LogRandomCalls = randcall;
    managerQueue.Init(2, IPC_QUEUE_MODE_ASYNC);
    ResetFadeCard = new Card2D();
    ResetFadeCard->SetDimensions(0.0f, 0.0f, 1.0f, 1.0f);
}

mmGameManager::~mmGameManager()
{
    delete ResetFadeCard;
    ResetFadeCard = nullptr;
    managerQueue.Shutdown();
    RemoveAllChildren();
    delete GameSingle;
    delete MultiRace;
    delete MultiCR;
    delete SingleCircuit;
    delete SingleBlitz;
    delete GameEdit;
    delete MultiCircuit;
    delete MultiBlitz;
    GameSingle = nullptr;
    MultiRace = nullptr;
    MultiCR = nullptr;
    SingleCircuit = nullptr;
    SingleBlitz = nullptr;
    GameEdit = nullptr;
    MultiCircuit = nullptr;
    MultiBlitz = nullptr;
    Current = nullptr;
    Instance = nullptr;
    if (ReplayBitmap)
        ReplayBitmap->Release();
    delete VehicleListPtr;
    DebugLogShutdown();
}

void mmGame::SetIconsState()
{
    if (MMSTATE.ShowPositions)
        Icons.ActivateNode();
    else
        Icons.DeactivateNode();
}

void mmGame::PlayerSetState()
{
    Config.SetIOPath("players");
    if (Config.Load(MMCURRPLAYER.GetFileName()))
    {
        Config.SetControls();
        Config.SetAudio();
        Config.SetViewSettings();
        EnableSave = true;
        if (std::strcmp(CityList()->GetCurrentCity()->RaceDir, "chicago") == 0)
            IsChicago = true;
    }
    MiscData.SetIOPath(arts_formatf<128>("players\\%s", CityList()->GetCurrentCity()->RaceDir));
    // Preserve the original fall-through after a successful amateur load.
    if (MMSTATE.Difficulty == mmSkillLevel::Amateur)
    {
        char amateur[] = "amateur";
        if (!MiscData.Load(amateur))
            return;
        MiscDataLoaded = true;
    }
    char pro[] = "pro";
    if (MiscData.Load(pro))
        MiscDataLoaded = true;
}

// mmgame/singlecircuit.cpp already defines its constructor. As in that
// source, use the real C++ base/member constructors in the standalone port.
mmGameSingle::mmGameSingle() : InWater(false) {}

mmGameSingle::~mmGameSingle()
{
    {
        ARTS_MEM_STAT("mmGameSingle Destructor");
        delete Waypoints;
        RaceData.reset();
        Waypoints = nullptr;
    }
    StartSounds.reset();
}

mmSingleCircuit::~mmSingleCircuit()
{
    ARTS_MEM_STAT("mmSingleCircuit Destructor");
    delete Waypoints;
    StartSounds.reset();
    RaceData.reset();
    Waypoints = nullptr;
}

mmWaypoints* mmGameSingle::GetWaypoints()
{
    return Waypoints;
}

mmWaypoints* mmSingleCircuit::GetWaypoints()
{
    return Waypoints;
}

void mmGameSingle::Update()
{
    agiBeginCones();
    mmGame::Update();
}

void mmSingleCircuit::Update()
{
    agiBeginCones();
    mmGame::Update();
}

void mmGameSingle::InitMyPlayer()
{
    Player = arnew mmPlayer();
}

void mmSingleCircuit::InitMyPlayer()
{
    Player = arnew mmPlayer();
}

mmSingleBlitz::mmSingleBlitz() = default;

mmSingleBlitz::~mmSingleBlitz()
{
    ARTS_MEM_STAT("mmSingleBlitz Destructor");
    delete Waypoints;
    StartSounds.reset();
    RaceData.reset();
    Waypoints = nullptr;
    PHYS.Shutdown();
}

mmWaypoints* mmSingleBlitz::GetWaypoints()
{
    return Waypoints;
}

void mmSingleBlitz::InitMyPlayer()
{
    Player = arnew mmPlayer();
}

i32 mmSingleBlitz::Init()
{
    if (!mmGame::Init())
        return false;
    RaceData = arnew mmRaceData();
    RaceData->Load(arts_formatf<128>("%s\\mmblitzdata", RaceDir));
    GameState = 0;
    for (auto& position : OppFinishPositions)
        position = 0;
    NumFinished = 0;
    AddChild(Player.get());
    if (HasAIMap)
        AddChild(&AIMAP);
    AddChild(pCullCity.get());
    AddChild(&Icons);
    if (Waypoints)
        AddChild(Waypoints);
    AddChild(&Player->HudMap);
    AddChild(&Player->Hud);
    LampCS->AddChild(Lamp.get());
    AddChild(LampCS.get());
    AddChild(&FooBar);
    AddChild(Popup.get());
    return true;
}

void mmSingleBlitz::Update()
{
    agiBeginCones();
    mmGame::Update();
}

static i32 priorDamageSetting;  // sym_6A7008

mmGameEdit::mmGameEdit()
{
    priorDamageSetting = MMSTATE.DisableDamage;
    MMSTATE.DisableDamage = true;
    EnableAI = false;
    MapPoints = new Vector3*[100] {};
    PlayerMatrix = new Matrix34*[1] {};
}

mmGameEdit::~mmGameEdit()
{
    MMSTATE.DisableDamage = priorDamageSetting;
    ARTS_MEM_STAT("mmGameEdit Destructor");
    for (auto* point : Points)
        delete point;
    delete[] MapPoints;
    delete[] PlayerMatrix;
}

i32 mmGameEdit::Init()
{
    if (!mmGame::Init())
        return false;
    GameState = 0;
    AddChild(Player.get());
    if (HasAIMap)
        AddChild(&AIMAP);
    AddChild(pCullCity.get());
    AddChild(&Player->HudMap);
    AddChild(&Player->Hud);
    LampCS->AddChild(Lamp.get());
    AddChild(LampCS.get());
    AddChild(Popup.get());
    return true;
}

void mmGameEdit::InitMyPlayer()
{
    Player = arnew mmPlayer();
}

void mmGameEdit::InitHUD()
{
    PlayerMatrix[0] = &Player->ViewCS->Matrix;
    Player->Hud.StopTimers();
    Player->Hud.ResetTimers();
}

void mmGameEdit::InitGameObjects()
{
    StartPosition = {};
    StartHeading = 0.0f;
    Vector4 initial {};
    static char model[] = "pt_check";
    for (auto& point : Points)
    {
        point = new mmWaypointObject(initial, model, 7, 15.0f, 3, 7.5f);
        point->Deactivate();
    }
    Player->Car.Sim.SetResetPos(StartPosition);
    Player->Car.Sim.ResetRotation = StartHeading;
    Player->Car.Reset();
}

void mmGameEdit::RegisterMapObjects()
{
    for (i32 i = 0; i < NumPoints; ++i)
        MapPoints[i] = &Points[i]->Position;
    Player->HudMap.RegisterMisc(MapPoints, NumPoints);
}

void mmGameEdit::Reset()
{
    if (NumPoints)
    {
        auto pos = Points[0]->Position;
        Player->Car.Sim.SetResetPos(pos);
        // The waypoint declaration has an integer here, but the original
        // loads its bits as float when it restores the initial rotation.
        Player->Car.Sim.ResetRotation = mem::bit_cast<f32>(Points[0]->Heading);
    }
    AudMgr()->Reset();
    GameInput()->Reset();
    GameStateWait = 0.0f;
    GameState = 0;
    mmGame::Reset();
}

void mmGameEdit::Update()
{
    agiBeginCones();
    mmGame::Update();
}

void mmGameEdit::UpdateGame()
{
    if (!GameState)
    {
        if (MMSTATE.GameMode != mmGameMode::Checkpoint)
            GameState = 3;
        Player->Hud.ResetTimers();
        Player->Hud.StopTimers();
    }
}

mmBridgeMgr* mmBridgeMgr::Instance = nullptr;

void foobar::Update()
{
    CullMgr()->DeclareCullable(&AIMAP);
    if (BridgeMgr())
        CullMgr()->DeclareCullable(BridgeMgr());
}

void foobar::UpdatePaused()
{
    Update();
}

f32 HitWaterTimer = 0.0f;

void mmGame::DropThruCityHandler()
{
    Reset();
}

void mmGame::HitWaterHandler()
{
    Player->Reset();
}

void mmGame::Update()
{
    if (!Popup->IsEnabled())
    {
        UpdateDebugInput();
        UpdateGameInput();
        UpdateSteeringBrakes();
    }
    else
    {
        if (static_cast<i32>(MMSTATE.InputType) > 0)
            UpdateSteeringBrakes();
        eqEvent event {};
        while (EventQueue->Pop(&event)) {}
        i32 input;
        while (GameInput()->PopEvent(&input)) {}
    }

    UpdateGame();
    if (AmbientAudio)
        AmbientAudio->Update();
    if (VoiceCommentary)
        VoiceCommentary->Update();

    const auto pos = Player->Car.Sim.ICS.Matrix.m3;
    if (pos.y < -50.0f)
    {
        DropThruCityHandler();
        // The recovery message uses the original X/Z and a fixed Y of 2.
        Player->Hud.SetMessage(LOC_TEXT(arts_formatf<128>("%s, (%4.1f, %4.1f, %4.1f)",
            LOC_STR(MM_IDS_51), pos.x, 2.0, pos.z)), 15.0f, true);
    }
    else if (HitWaterTimer != 0.0f)
    {
        if (HitWaterTimer == 1.0f)
            Player->Hud.SetMessage(LOC_STRING(MM_IDS_52), 3.0f, true);
        const double elapsed = static_cast<double>(HitWaterTimer) + Sim()->GetUpdateDelta();
        HitWaterTimer = static_cast<f32>(elapsed);
        if (elapsed > 5.0)
        {
            HitWaterHandler();
            if (GameInput()->SwapThrottle)
                GameInput()->SwapThrottle = false;
            HitWaterTimer = 0.0f;
        }
    }
    asNode::Update();
}

void mmGame::UpdateSteeringBrakes()
{
    auto& sim = Player->Car.Sim;
    const f32 brakes = GameMgr()->GetBrakes();
    sim.Brakes = brakes;
    sim.Engine.Throttle = GameMgr()->GetThrottle();
    Player->SetSteering(GameMgr()->GetSteering());
    if (sim.Trans.IsAutomatic && sim.Speed < AutoRevSpeed && brakes > AutoRevLevel &&
        sim.Engine.Throttle < 0.1 && GameInput()->AutoReverse)
    {
        GameInput()->SwapThrottle = !GameInput()->SwapThrottle;
        if (GameInput()->SwapThrottle)
            sim.Trans.SetReverse();
        else
            sim.Trans.SetDrive();
    }
}

void mmTransmission::Automatic(i32 enabled)
{
    MMSTATE.AutoTransmission = enabled;
    IsAutomatic = enabled;
}

void mmTransmission::SetReverse()
{
    SetCurrentGear(0);
}

void mmTransmission::SetDrive()
{
    if (IsReverse() || IsNeutral())
        SetCurrentGear(2);
}

i32 mmTransmission::GetCurrentGear()
{
    return CurrentGear - 1;
}

i32 mmTransmission::SetCurrentGear(i32 gear)
{
    if (IsAutomatic && gear >= NumGears)
        return CurrentGear = NumGears - 1;
    TimeInGear = 0.0f;
    GearChanged = true;
    return CurrentGear = gear;
}

void mmGameManager::StartReplay()
{
    // Update records at index Frame again when playback ends. Keep the
    // final slot available, as the recording loop in gameman.cpp does.
    if (!Frame || Frame >= MaxReplayFrames)
        return;
    PendingFrames = Frame;
    Reset();
    InReplay = true;
}

static constexpr char ReplayVersion[] = "REPLAY10";
static_assert(sizeof(ReplayVersion) - 1 == 8);

void mmGameManager::LoadReplay(aconst char* path)
{
    Ptr<Stream> input = as_ptr arts_fopen(path, "r");
    if (!input)
    {
        Errorf("Couldn't load replay '%s'", path);
        return;
    }

    char magic[8];
    u32 stride, count;
    if (input->Read(magic, sizeof(magic)) != sizeof(magic) ||
        input->Read(&stride, sizeof(stride)) != sizeof(stride) ||
        std::memcmp(magic, ReplayVersion, sizeof(magic)) != 0 || stride != sizeof(mmReplayFrame))
    {
        Errorf("Version mismatch on '%s', cannot load.", path);
        return;
    }
    if (input->Read(&count, sizeof(count)) != sizeof(count) || count == 0 || count >= MaxReplayFrames)
    {
        Errorf("Couldn't load replay '%s'", path);
        return;
    }

    // Commit only complete records. A short read must leave the current
    // recording and Frame intact if the user tries another replay.
    const isize bytes = static_cast<isize>(count * sizeof(mmReplayFrame));
    auto frames = arnewa mmReplayFrame[count];
    if (input->Read(frames.get(), bytes) != bytes)
    {
        Errorf("Couldn't load replay '%s'", path);
        return;
    }
    std::memcpy(ReplayData, frames.get(), bytes);
    Frame = count;
    StartReplay();
}

void mmGameManager::SaveReplay(aconst char* path)
{
    Ptr<Stream> output = as_ptr arts_fopen(path, "w");
    constexpr u32 stride = sizeof(mmReplayFrame);
    const isize bytes = static_cast<isize>(Frame * stride);
    if (!output || output->Write(ReplayVersion, 8) != 8 || output->Write(&stride, 4) != 4 ||
        output->Write(&Frame, 4) != 4 || output->Write(ReplayData, bytes) != bytes)
        Errorf("Couldn't write replay '%s'...", path);
}

f32 mmGameManager::GetSteering()
{
    return ReplayData[Frame].Steering * (1.0f / 127.0f);
}

f32 mmGameManager::GetBrakes()
{
    return ReplayData[Frame].Brakes * (1.0f / 255.0f);
}

f32 mmGameManager::GetThrottle()
{
    return ReplayData[Frame].Throttle * (1.0f / 255.0f);
}

#ifdef ARTS_DEV_BUILD
void mmGameManager::AddWidgets(Bank* bank)
{
    asNode::AddWidgets(bank);
}
#endif

@METADATA@

void mmScreenClearFlunky::Update()
{
    if (Viewport() && ViewParams().Height != 1.0f && ScreenClearCount)
    {
        CullMgr()->DeclareCullable(this);
        --ScreenClearCount;
    }
}

void mmScreenClearFlunky::Cull()
{
    agiViewport* view = Viewport();
    auto& p = view->GetParams();
    const f32 x = p.X, y = p.Y, width = p.Width, height = p.Height;
    if (width < 1.0f)
    {
        if (GameMgr()->Current->IsPopupEnabled())
            Pipe()->ClearRect(0, 0, Pipe()->GetWidth(), Pipe()->GetHeight(), 0);
        return;
    }

    view->SetBackground(ORIGIN);
    auto rectangle = [&p](f32 left, f32 top, f32 w, f32 h) {
        p.X = left;
        p.Y = top;
        p.Width = w;
        p.Height = h;
        ++agiViewParameters::ViewSerial;
    };
    const double bottom = static_cast<double>(y) + height;
    if (bottom != 1.0)
    {
        rectangle(0.0f, static_cast<f32>(bottom), 1.0f, static_cast<f32>(1.0 - bottom));
        view->Clear(AGI_VIEW_CLEAR_TARGET);
    }
    rectangle(0.0f, 0.0f, 1.0f, y);
    view->Clear(AGI_VIEW_CLEAR_TARGET);
    rectangle(0.0f, 0.0f, 1.0f, 1.0f);
    rectangle(x, y, width, height);
    view->SetBackground(CullCity()->Camera->bg_color_);
}

// The original non-developer card stores a normalized rectangle followed
// by packed ARGB. The source header reserves this with a 24-byte byte array.
Card2D::Card2D() = default;

void Card2D::Init(asCamera*, f32 x, f32 y, f32 w, f32 h, f32 alpha)
{
    SetDimensions(x, y, w, h);
    color_ = 0x003F3F3Fu;
    SetAlpha(alpha);
}

void Card2D::SetDimensions(f32 x, f32 y, f32 w, f32 h)
{
    x_ = std::clamp(x, 0.0f, 1.0f);
    y_ = std::clamp(y, 0.0f, 1.0f);
    width_ = std::clamp(w, 0.0f, 1.0f - x_);
    height_ = std::clamp(h, 0.0f, 1.0f - y_);
}

void Card2D::SetPosition(f32 x, f32 y)
{
    SetDimensions(x, y, width_, height_);
}

void Card2D::SetAlpha(f32 alpha)
{
    const auto value = static_cast<u32>(std::clamp(alpha, 0.0f, 1.0f) * 255.0);
    color_ = (color_ & 0x00FFFFFFu) | (value << 24);
}

void Card2D::SetColor(Vector4 color)
{
    auto component = [](f32 value) { return static_cast<u32>(static_cast<i32>(value * 255.0)); };
    color_ = (component(color.w) << 24) | (component(color.x) << 16) |
        (component(color.y) << 8) | component(color.z);
}

void Card2D::Update()
{
    CullMgr()->DeclareCullable(this);
}

void Card2D::Cull()
{
    RAST->BeginGroup();
    const f32 width = static_cast<f32>(Pipe()->GetWidth());
    const f32 height = static_cast<f32>(Pipe()->GetHeight());
    const f32 delta = Sim()->GetUpdateDelta();
    const f32 u = delta - std::trunc(delta), v = u * 0.5f;
    const f32 x0 = x_ * width, y0 = y_ * height;
    const f32 x1 = static_cast<f32>((static_cast<double>(x_) + width_) * width);
    const f32 y1 = static_cast<f32>((static_cast<double>(y_) + height_) * height);
    agiVtx vertices[4] {};
    vertices[0].Screen = {x0, y0, 0.0f, 1.0f, color_, 0xFFFFFFFFu, u, v};
    vertices[1].Screen = {x1, y0, 0.0f, 1.0f, color_, 0xFFFFFFFFu, u + 1.0f, v};
    vertices[2].Screen = {x1, y1, 0.0f, 1.0f, color_, 0xFFFFFFFFu, u + 1.0f, v + 1.0f};
    vertices[3].Screen = {x0, y1, 0.0f, 1.0f, color_, 0xFFFFFFFFu, u, v + 1.0f};
    const auto alpha = agiCurState.SetAlphaEnable(true);
    agiCurState.SetZEnable(false);
    agiCurState.SetZWrite(false);
    agiCurState.SetTexture(nullptr);
    RAST->Verts(agiVtxType::Screen, vertices, 4);
    RAST->Quad(0, 1, 2, 3);
    RAST->EndGroup();
    agiCurState.SetAlphaEnable(alpha);
}
"""
