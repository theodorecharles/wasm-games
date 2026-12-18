"""HUD construction, original race indicators and map initialisation for Open1560."""
from hashlib import sha256

_ASM = "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c"
SOURCES = ("mmeffects/mmnumber.cpp",)


def _replace(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f"Unexpected Open1560 race display field {old!r}")
    return source.replace(old, new)


def _arrow(source):
    old = "    Ptr<asLinearCS> LinearCS;"
    return _replace(source, old, "    friend class mmHUD;\n" + old)


def _object(source):
    return _replace(source, "    i32* Inst;", "    class mmWaypointInstance* Inst;")


def _instance(source):
    source = _replace(source, "mmWaypointInstance(i32 arg1, f32 arg2, f32 arg3);",
                      "mmWaypointInstance(i32 arg1 = 0, f32 arg2 = 1.0f, f32 arg3 = 7.5f);")
    return _replace(source, "    u8 gap38[0xC];", """    i32 kind_;
    f32 radius_;
    f32 height_;""")


def _mesh_form(source):
    return _replace(source, "    i32 Mesh;", "    agiMeshSet* Mesh;")


PORTS = {
    "mmeffects/meshform.h": ("f0da2dd59e394eb2bf737c030fa66b2f81c0d66b41cb09da9f627756e9e656e2", _mesh_form),
    "mmgame/hud.h": ("c92e01d5e4d47797f3a00ca276dd26114c95d3541e14c2ec7991c99ad1709d86", _arrow),
    "mmgame/wpobject.h": ("efd97713538cbed288d4b874de48f43acca76f3550b30b78969f0ad2fb4b3466", _object),
    "mmgame/wpinst.h": ("3af13fdcd82f7bb401dd6918a4221cc0c3be6533dad12340438ee0783108936d", _instance),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != _ASM:
        raise ValueError("Unexpected Open1560 HUD initialization assembly")
    return _CPP


_CPP = r"""
#include <algorithm>
#include <cmath>
#include <limits>
#include <cstdio>
#include <cstring>
#include <string>
#include "agi/bitmap.h"
#include "agi/dlptmpl.h"
#include "agi/getdlp.h"
#include "agi/pipeline.h"
#include "agi/print.h"
#include "agi/rsys.h"
#include "agi/texdef.h"
#include "agi/viewport.h"
#include "agiworld/getmesh.h"
#include "agiworld/meshlight.h"
#include "agiworld/meshset.h"
#include "agiworld/meshrend.h"
#include "agiworld/texsort.h"
#include "arts7/camera.h"
#include "arts7/cullmgr.h"
#include "arts7/sim.h"
#include "mmeffects/meshform.h"
#include "localize/localize.h"
#include "mmaudio/sound.h"
#include "mmai/aiMap.h"
#include "mmai/aiVehiclePolice.h"
#include "mmcity/positions.h"
#include "mmcamcs/viewcs.h"
#include "mmcity/cullcity.h"
#include "mmcityinfo/playerdata.h"
#include "mmcityinfo/state.h"
#include "mmgame/game.h"
#include "mmgame/player.h"
#include "mmgame/waypoints.h"
#include "mmgame/wphud.h"
#include "mmgame/wpinst.h"
#include "mmgame/wpobject.h"
#include "stream/stream.h"
#include "vector7/const.h"

static_assert(sizeof(mmIcons) == sizeof(asNode) + 0x3c);
static_assert(sizeof(mmWaypoints) == sizeof(asNode) + 0x8c);
static_assert(sizeof(mmWaypointObject) == sizeof(asNode) + 0x2c);
static_assert(sizeof(mmWaypointInstance) == sizeof(mmStaticInstance) + 12);
static_assert(sizeof(agiMeshCardVertex) == 16 && sizeof(agiMeshCardInfo) == 16);

f32 defmass;
Vector3 Size;

mmHUD::mmHUD()
    : Bitmaps {}, TimerParts {}, WpHud(nullptr), CircuitHud(nullptr), CrHud(nullptr),
      MessageFadeTime(0.0f), AlertSound(nullptr), DamageWarning(false), DamageWarningSound(nullptr)
{
    TimerCountDown = 0;
    AddChild(&HudElements);
    HudElements.AddChild(&DashView);
    HudElements.AddChild(&ExternalView);
    NumberFont.LoadFont(AngelReadString(94)->Text, 24, 0xffffff);
    PositionFont = mmText::CreateLocFont(AngelReadString(95), Pipe()->GetWidth());
    TimerParts[2] = TimerParts[5] = 10;
    TimerY = 0;
    WaypointDist = 0;
    ShowTimer = 1;
    field_B4C = 8;
    HudElements.AddChild(&Arrow);

    UpperMessage.Init(0.1f, 0.8f, 0.8f, 0.075f, 1, 1);
    LowerMessage.Init(0.1f, 0.875f, 0.8f, 0.075f, 1, 1);
    ShowMessageAtTop = false;
    ChatMessages.Init(0, 0.65f, 0.33f, 0.25f, 5, 1);
    MessageFont = mmText::CreateLocFont(AngelReadString(96), Pipe()->GetWidth());
    UpperMessage.AddText(MessageFont, LOC_TEXT(""), 3, 0, 0);
    LowerMessage.AddText(MessageFont, LOC_TEXT(""), 3, 0, 0);
    ChatFont = mmText::CreateLocFont(AngelReadString(97), Pipe()->GetWidth());
    for (i32 i = 0; i < 5; ++i)
        ChatMessages.AddText(ChatFont, LOC_TEXT(""), 0, 0, i * 0.05f);
    AddChild(&UpperMessage);
    AddChild(&LowerMessage);
    AddChild(&ChatMessages);
    LowerMessage.DeactivateNode();
    ChatMessages.DeactivateNode();

    if (MMSTATE.NetworkStatus)
    {
        AlertSound = new AudSound(AudSound::Get2DFlags(), 1, -1);
        char name[] = "Carhorn1double";
        AlertSound->Load(name, 0);
        AlertSound->SetPriority(23);
        AlertSound->SetVolume(0.85f, -1);
    }
    PositionText.Init(0.2f, 0.25f, 0.75f, 0.075f, 1, 1);
    PositionText.AddText(PositionFont, LOC_TEXT("Position"), 0, 0, 0);
    HudElements.AddChild(&PositionText);
    TogglePositionDisplay(0);
    CDPlayer.Init(this);
    HudElements.AddChild(&CDPlayer);
}

void mmHUD::Init(char* name, mmPlayer* player)
{
    Player = player;
    DashView.Init(name, player);
    ExternalView.Init(player);
    ClockTimer.Init(false, 0);
    AddChild(&ClockTimer);
    BlitzTimer.Init(true, 0);
    AddChild(&BlitzTimer);
    LapTimer.Init(false, 0);
    LapTimer.Time = 0;
    AddChild(&LapTimer);
    Arrow.Init(&Player->ViewCS->World);
    Arrow.LinearCS->Inherit = Player->ViewCS;
    ShowTimer = 1;
    Arrow.ActivateNode();
    switch (MMSTATE.GameMode)
    {
        case mmGameMode::Checkpoint:
        case mmGameMode::Blitz:
            WpHud = new mmWPHUD;
            HudElements.AddChild(WpHud);
            if (MMSTATE.GameMode == mmGameMode::Blitz)
                TimerCountDown = 1;
            break;
        case mmGameMode::Circuit:
            CircuitHud = new mmCircuitHUD;
            CircuitHud->Init();
            HudElements.AddChild(CircuitHud);
            break;
        case mmGameMode::CnR:
            CrHud = new mmCRHUD;
            CrHud->Init(Player->ViewCS, MMSTATE.NetName, MMSTATE.CRGameClass);
            HudElements.AddChild(CrHud);
            ShowTimer = 0;
            break;
        default:
            ShowTimer = 0;
            Arrow.DeactivateNode();
            break;
    }
    defmass = Player->Car.Sim.ICS.Mass;
    if (!DamageWarningSound)
    {
        DamageWarningSound = new AudSound(AudSound::GetFreqChange2DFlags(), 1, -1);
        char warning[] = "Damagewarning";
        DamageWarningSound->Load(warning, 0);
        DamageWarningSound->SetVolume(0.95f, -1);
        DamageWarningSound->SetFrequency(0.65f, -1);
    }
}

mmHudMap::mmHudMap()
{
    Mode = HUD_MAP_NONE;
    dword2A4 = dword2A8 = 0.25f;
    dword2B0 = 16;
    dword2B4 = 56;
    dword2B8 = 0.954f;
    dword2BC = 0.905f;
    NumOpps = 0;
    DeactivateNode();
    CnrPos1 = CnrPos2 = CnrPos3 = nullptr;
    dword28 = 1;
    CullCallback = new Callback([this] { Cull(); });
    DisableHudmap = 0;
    ShowAllCops = false;
}

char* mmPlayerData::GetName()
{
    return PlayerName;
}

void mmHudMap::Init(asCamera* camera, Matrix34* transform, mmHUD* hud, mmGame* game, char* city)
{
    Transform = transform;
    Player = game->Player.get();
    Hud = hud;
    Camera = camera;
    Waypoints = game->GetWaypoints();
    for (i32 i = 0; i < 2; ++i)
    {
        const auto name = std::string(city) + (i ? "640" : "320");
        Resolutions[i] = Pipe()->GetBitmap(name.c_str(), 0, 0, 0).release();
        if (!Resolutions[i])
        {
            DisableHudmap = 1;
            Errorf("Missing hud bitmap '%s_%d', disabling hudmap", city, i);
            Deactivate();
            MMSTATE.HudmapMode = HUD_MAP_NONE;
            return;
        }
    }
    Current = GetCurrentMap();
    const auto path = std::string("city/") + city + ".ext";
    if (auto file = arts_fopen(path.c_str(), "r"))
    {
        arts_fscanf(file.get(), "%f %f %f %f", &MinX.x, &MinX.y, &MaxX.x, &MaxX.y);
    }
    else
    {
        Warningf("mmHudMap: '%s' not found - using city geometry to calc map extents", path.c_str());
        auto name = std::string(city) + "_hitid";
        DLPTemplate* model = GetDLPTemplate(name.data());
        if (!model)
        {
            Errorf("mmHudMap: '%s' not found", city);
            return;
        }
        Vector3 low, high;
        if (!model->BoundBox(low, high, "MAP"))
        {
            Errorf("Not able to get extents");
            return;
        }
        model->Release();
        MinX = {low.x, low.z};
        MaxX = {high.x, high.z};
        if (auto out = arts_fopen(path.c_str(), "w"))
            arts_fprintf(out.get(), "%f %f %f %f\n", MinX.x, MinX.y, MaxX.x, MaxX.y);
    }
    Displayf("City extents are (%f,%f) -- (%f,%f)", MinX.x, MinX.y, MaxX.x, MaxX.y);
    ScaleX = f32(Current->GetWidth() / (double(MaxX.x) - MinX.x));
    ScaleY = f32(Current->GetHeight() / (double(MaxX.y) - MinX.y));

    const auto bitmap = [](const char* name) { return Pipe()->GetBitmap(name, 0, 0, 3).release(); };
    if (MMSTATE.GameMode != mmGameMode::CnR)
    {
        Dot_Hideout = bitmap("red_dot");
        Dot_Bank = bitmap("blue_dot");
        Dot_Gold = bitmap("green_dot");
        Dot_Grey = bitmap("grey_dot");
        Dot_Yellow = bitmap("yellow_dot");
        Dot_Finish = bitmap("finish_dot");
    }
    else if (MMSTATE.CRGameClass == mmCRGameClass::RobberTeams)
    {
        Dot_Hideout = bitmap("red_dot");
        Dot_Bank = bitmap("blue_dot");
        Dot_Gold = bitmap("gold_dot");
    }
    else if (MMSTATE.CRGameClass == mmCRGameClass::FreeForAll ||
             MMSTATE.CRGameClass == mmCRGameClass::CopsRobbers)
    {
        Dot_Hideout = bitmap("hideout_dot");
        Dot_Bank = bitmap("bank_dot");
        Dot_Gold = bitmap("gold_dot");
    }

    Icon_Player = bitmap("icon_player");
    Icon_Blue = bitmap("icon_blue");
    Icon_Green = bitmap("icon_green");
    Icon_Red = bitmap("icon_red");
    Icon_Yellow = bitmap("icon_yellow");
    Icon_Orange = bitmap("icon_orange");
    Icon_Purple = bitmap("icon_purple");
    Icon_Cyan = bitmap("icon_cyan");
    Icon_Cop = bitmap("icon_cop");
    ResChanged();
    if (!std::strcmp(MMCURRPLAYER.GetName(), "Barney Fife"))
    {
        CHEATING = 1;
        ShowAllCops = true;
    }
}

mmIcons::mmIcons()
    : Texture(nullptr), Count(0), Transform(nullptr)
{
    static agiMeshCardVertex arrow[] = {{0, 0, 1, 0}, {0.5f, 2, 1, 1}, {-0.5f, 2, 1, 1}};
    static agiMeshCardVertex icon[] = {
        {-1, 2.5f, 0, 0}, {1, 2.5f, 1, 0}, {1, 4.5f, 1, 1}, {-1, 4.5f, 0, 1}};
    Arrow.Init(3, arrow, 1, 1, 1);
    Icon.Init(4, icon, 1, 4, 4);
}

mmIcons::~mmIcons()
{
    if (Texture)
        Texture->Release();
}

void mmIcons::Init(Matrix34* transform, f32 nearSquared, f32 farSquared)
{
    Transform = transform;
    Texture = GetPackedTexture("opp_icon", 0).release();
    if (!Texture)
        Errorf("mmIcons::SetTexture: 'opp_icon' not found");
    NearDistanceSquared = nearSquared;
    FarDistanceSquared = farSquared;
}

void mmIcons::RegisterOpponents(OppIconInfo* icons, i32 count, void* font)
{
    Count = std::min(count, 10);
    Opponents = icons;
    if (font)
    {
        // The original allocates labels for every entry, even though rendering caps at ten.
        for (i32 i = 0; i < count; ++i)
        {
            auto& icon = Opponents[i];
            icon.Bitmap = mmText::CreateFitBitmap(icon.Name, font, icon.Color, 0x101010).release();
        }
    }
    Mode = font ? 3 : 0;
}

void mmIcons::Update()
{
    if (Transform && Count)
    {
        CULLMGR->DeclareCullable(this);
        if (Mode == 3)
            CULLMGR->DeclareBitmap(this, nullptr);
    }
}

f32 waypointDistance; // sym_6A77F8, shared with mmWaypointInstance::Draw

mmWaypointInstance::mmWaypointInstance(i32 kind, f32 radius, f32 height)
    : kind_(kind), radius_(kind == 2 || kind == 3 ? radius : 5.0f), height_(height)
{}

f32 ARTS_FASTCALL mmWaypointInstance::GetScale()
{
    return radius_ + radius_;
}

i32 mmWaypointInstance::ComputeLod(f32 dist, f32 scale)
{
    waypointDistance = dist;
    return mmInstance::ComputeLod(dist, scale);
}

static void waypointTransform(mmWaypointObject& waypoint, f32 offset)
{
    Matrix34 matrix = IDENTITY;
    matrix.m3 = waypoint.Position;
    matrix.m3.y += offset;
    matrix.Rotate(YAXIS, mem::bit_cast<f32>(waypoint.Heading) * -0.0174532924f);
    waypoint.Inst->FromMatrix(matrix);
}

mmWaypointObject::mmWaypointObject(Vector4& point, char* model, i32 id, f32 radius, i32 kind, f32 height)
{
    Position = {point.x, point.y, point.z};
    Heading = mem::bit_cast<i32>(point.w);
    Radius = mem::bit_cast<i32>(radius);
    RadiusSqr = mem::bit_cast<i32>(radius * radius);
    IdentMask = id;
    Inst = new mmWaypointInstance(kind, radius, height);
    Inst->InitMeshes(model, 0x47, "WPOBJ_RING", nullptr);
    Inst->AddMeshes(model, 0x47, "WPOBJ_ARROW", nullptr);
    Inst->AddMeshes(model, 0x47, "CHECKER", nullptr);
    waypointTransform(*this, kind == 0 || kind == 1 ? 1.5f : 0.0f);
    auto* city = CullCity();
    city->ObjectsChain.Parent(Inst, city->GetHitId(Inst->GetPos()));
    HitId = 0;
    Reset();
}

void mmWaypointObject::Reset()
{
    Initialized = false;
}

void mmWaypointObject::Update()
{
    asNode::Update();
}

void mmWaypointObject::Activate()
{
    if (Inst)
        Inst->SetFlags(INST_FLAG_ACTIVE);
}

void mmWaypointObject::Deactivate()
{
    if (Inst)
        Inst->ClearFlags(INST_FLAG_ACTIVE);
}

void mmWaypointObject::SetHeading(f32 angle)
{
    Heading = mem::bit_cast<i32>(angle);
    waypointTransform(*this, 0.0f);
}

void mmWaypointObject::Move()
{
    waypointTransform(*this, 1.0f);
    HitId = CullCity()->GetHitId(Position);
    CullCity()->ReparentObject(Inst);
}

mmWaypoints::mmWaypoints()
{
    Finish = nullptr;
    Count = 0;
    field_48 = LastGoal = field_44 = 0;
    Progress = 1;
    GateLeft = GateRight = nullptr;
    Positions = nullptr;
    WaypointSound = new AudSound(AudSound::Get2DFlags(), 1, -1);
    LastWaypointSound = new AudSound(AudSound::Get2DFlags(), 1, -1);
    Messages.Init(100);
    Messages = AngelReadString(208)->Text;
    for (i32 i = 209; i <= 227; ++i)
    {
        Messages += "|";
        Messages += AngelReadString(i)->Text;
    }
}

mmWaypoints::~mmWaypoints()
{
    RemoveAllChildren();
    if (Count > 0)
    {
        delete[] Positions;
        delete[] GateLeft;
        delete[] GateRight;
        while (Count--)
            delete Points[Count];
        delete[] Points;
    }
    delete WaypointSound;
    delete LastWaypointSound;
    delete Finish;
}

i32 mmWaypoints::Init(mmPlayer* player, char* name, i32 mode, i32 race, i32 field, i32 limit)
{
    Player = player;
    Mode = mode;
    if (mode == 3)
        field_44 = limit;
    char waypoint[] = "Waypoint", last[] = "Lastwaypoint";
    WaypointSound->Load(waypoint, 0);
    WaypointSound->SetVolume(0.91f, -1);
    WaypointSound->SetPriority(23);
    LastWaypointSound->Load(last, 0);
    LastWaypointSound->SetVolume(0.91f, -1);
    LastWaypointSound->SetPriority(23);
    if (!LoadCSV(name, race))
    {
        Errorf("No waypoints specified");
        return 0;
    }
    GenerateHitRooms();
    field_3C = field;
    Reset();
    Size = Player->Car.Sim.Dimensions;
    Size.x *= 0.5f;
    Size.z *= 0.5f;
    return 1;
}

void mmWaypoints::GenerateHitRooms()
{
    for (i32 i = 0; i < Count; ++i)
    {
        Vector3 position = Points[i]->Position;
        Points[i]->HitId = CullCity()->GetHitId(position);
    }
}

void mmWaypoints::SetArrow()
{
    Player->Hud.Arrow.SetInterest(&Positions[Current]);
}

void mmWaypoints::UpdateWPHUD()
{
    const auto& point = Points[Current]->Position;
    const auto& car = Player->Car.Sim.ICS.World.m3;
    Vector3 delta {point.x - car.x, point.y - car.y, point.z - car.z};
    Player->Hud.WaypointDist = i32(delta.Mag());
}

void mmWaypoints::DeactivateFinish()
{
    Points[Count - 1]->Deactivate();
}

void mmWaypoints::ResetAllTags()
{
    for (i32 i = 0; i < Count; ++i)
    {
        Points[i]->Initialized = false;
        Points[i]->Activate();
    }
}

void mmWaypoints::Reset()
{
    if (!Count)
        return;
    field_48 = LastGoal = field_30 = field_38 = field_24 = 0;
    Current = Progress = 1;
    HitRoom = GetHitRoom(1);
    ResetAllTags();
    if (Mode == 2)
    {
        Points[0]->Deactivate();
        if (Count > 2)
            Points[Count - 1]->Deactivate();
    }
    else if (Mode == 1)
    {
        for (i32 i = 0; i < Count; ++i)
        {
            Points[i]->Activate();
            Player->Hud.SetWPCleared(0, Count);
        }
        Points[Current]->Activate();
        field_40 = 0;
        field_50 = 0;
    }
    else if (Mode == 3)
        Points[0]->Deactivate();
    if (Mode != 1)
        Points[0]->Initialized = true;
    Cleared = 1;
}

i32 DLPTemplate::BoundBox(Vector3& low, Vector3& high, aconst char* name)
{
    DLPGroup* group = GroupExists(name);
    if (!group)
        return 0;
    const f32 inf = std::numeric_limits<f32>::infinity();
    low = {inf, inf, inf};
    high = {-inf, -inf, -inf};
    auto include = [&](const Vector3& p) {
        low.x = std::min(low.x, p.x);
        low.y = std::min(low.y, p.y);
        low.z = std::min(low.z, p.z);
        high.x = std::max(high.x, p.x);
        high.y = std::max(high.y, p.y);
        high.z = std::max(high.z, p.z);
    };
    for (i32 i = 0; i < group->NumPatches; ++i)
    {
        const DLPPatch& patch = Patches[group->PatchIndices[i]];
        for (i32 j = 0; j < patch.NumVertices; ++j)
            include(Vertices[patch.Vertices[j].Id]);
    }
    for (i32 i = 0; i < group->NumVertices; ++i)
        include(Vertices[group->VertexIndices[i]]);
    return 1;
}

RadialGauge::RadialGauge()
{
    AddChild(&LCS);
    Pos = {0, 0, 0};
}

mmDashView::mmDashView()
{
    field_33C = 1.0f;
    WheelFact = 0.1f;
    AddChild(&DashLCS);
    DashLCS.AddChild(&RPMGuage);
    DashLCS.AddChild(&SpeedGuage);
    DashLCS.AddChild(&DamageGuage);
    DashLCS.AddChild(&WheelLCS);
    DashLCS.AddChild(&RoofLCS);
    DashPos.z = -1.5f;
    DashPos.y = -2.7f;
    DashJitterAmp = CollisionJitterAmp = 0;
    DashCamOffset = {0, 0, 0};
    SetNodeFlag(NODE_FLAG_UPDATE_PAUSED);
    Active = false;
    InTransition = 0;
    MaxSpeed = 160;
    MaxRPM = 8000;
    MinSpeed = 0;
}

mmExternalView::mmExternalView()
{
    bitmap28_ = Pipe()->CreateBitmap().release();
    bitmap34_ = Pipe()->CreateBitmap().release();
    bitmap38_ = Pipe()->CreateBitmap().release();
}

void mmExternalView::Init(mmPlayer* player)
{
    player_ = player;
    simulation_ = &player->Car.Sim;
    bitmap34_->Init("mouse_bar", 0, 0, 3);
    bitmap38_->Init("mouse_ar", 0, 0, 3);
}

static double iconDistance(const Vector3& a, const Vector3& b)
{
    const double x = double(a.x) - b.x;
    const double y = double(a.y) - b.y;
    const double z = double(a.z) - b.z;
    return x * f32(x) + y * y + z * f32(z);
}

void mmIcons::Cull()
{
    if (Pipe()->in_scene_)
    {
        if (!Count)
            return;
        agiCurState.SetZEnable(false);
        agiCurState.SetZWrite(false);
        const auto fog = agiCurState.SetFogMode(agiFogMode::None);
        Viewport()->SetWorld(IDENTITY);
        u32 drawn = 0;
        for (i32 rank = 0; rank <= Count; ++rank)
        {
            for (i32 i = 0; i < Count; ++i)
            {
                auto& opponent = Opponents[i];
                const u32 bit = 1u << i;
                if (!opponent.Enabled || (drawn & bit) || !opponent.Position)
                    continue;
                if (opponent.Place != rank + 1 && opponent.Place < OPP_ICON_GOLD)
                    continue;
                Vector3 position = opponent.Position->m3;
                const double distance = iconDistance(Transform->m3, position);
                if (!(distance < FarDistanceSquared && distance > NearDistanceSquared))
                    continue;
                drawn |= bit;
                agiCurState.SetTexture(nullptr);
                agiMeshSet::InitCards(Arrow);
                position.y += 4.0f;
                agiMeshSet::DrawCard(position, 2.0f, 1, opponent.Color, 0);
                if (opponent.Place < OPP_ICON_BLANK)
                {
                    agiCurState.SetTexture(Texture);
                    agiMeshSet::InitCards(Icon);
                    agiMeshSet::DrawCard(position, 2.0f, 1, 0xffffffffu, opponent.Place - 1);
                }
            }
        }
        TexSorter()->Cull(1);
        agiCurState.SetFogMode(fog);
        return;
    }

    auto& params = Viewport()->GetParams();
    if (params.Width < 0.5f)
        return;
    params.SetWorld(IDENTITY);
    const double width = Pipe()->GetWidth(), height = Pipe()->GetHeight();
    const f32 originX = f32(width * params.X);
    const f32 bottom = f32(height * (1.0 - params.Y));
    const f32 halfWidth = f32(width * params.Width * 0.5);
    const f32 halfHeight = f32(height * params.Height * 0.5);
    const i32 minX = i32(width * params.X);
    const i32 minY = i32(height * (1.0 - (double(params.Y) + params.Height)));
    const i32 maxX = i32(width * params.Width);
    const i32 maxY = i32(height * params.Height);
    struct Label { i32 x, y; f32 z; agiBitmap* image; };
    Label labels[10];
    i32 n = 0;
    for (i32 i = 0; i < Count; ++i)
    {
        auto& opponent = Opponents[i];
        if (!opponent.Position)
            continue;
        Vector3 position = opponent.Position->m3;
        position.y += 2.0f;
        if (iconDistance(Transform->m3, position) >= FarDistanceSquared)
            continue;
        Vector3 view;
        view.Dot(position, params.View);
        if (view.z >= 0.0f)
            continue;
        const double inv = -1.0 / view.z;
        const double x = double(params.ProjX) * view.x * inv + 1.0;
        const f32 y = f32(double(f32(double(params.ProjY) * view.y)) * f32(inv) + 1.0);
        labels[n++] = {i32(x * halfWidth + originX), i32(bottom - double(y) * halfHeight), view.z, opponent.Bitmap};
    }
    for (i32 i = 0; i < n; ++i)
    {
        i32 farthest = i;
        for (i32 j = i + 1; j < n; ++j)
            if (labels[j].z < labels[farthest].z)
                farthest = j;
        std::swap(labels[i], labels[farthest]);
    }
    for (i32 i = 0; i < n; ++i)
    {
        auto& label = labels[i];
        auto* image = label.image;
        const i32 w = image->GetWidth(), h = image->GetHeight();
        Pipe()->CopyClippedBitmap(label.x - w / 2, label.y - h, image, 0, 0, w, h, minX, minY, maxX, maxY);
    }
}

void mmHUD::RecordPosition(aconst char* label)
{
    GetPosHdg(CurrentPosition);
    std::string name(label);
    const i32 index = RegisterPosition(CurrentPosition, 0, 0, 0, 0, name.data());
    if (index >= 0)
    {
        const auto message = std::string("Pos #") + std::to_string(index + 1) + " saved (" + label + ")";
        SetMessage(LOC_TEXT(message.c_str()), 5.0f);
    }
}

struct Point
{
    i32 x, y;
};

void mmHudMap::DrawClipped(agiBitmap* image, Point center, f32 width, f32 height, f32 srcX, f32 srcY)
{
    const i32 left = i32(center.x - width * 0.5);
    i32 top = i32(f32(center.y) - height * 0.5);
    const i32 right = i32(center.x + width * 0.5);
    const i32 bottom = i32(f32(center.y) + height * 0.5);
    if (left <= MapSrcX || top >= MapSrcY + MapHeight || bottom <= MapSrcY)
        return;
    i32 row = i32(srcY);
    if (top < MapSrcY)
    {
        row = i32(double(srcY) + MapSrcY - top);
        top = MapSrcY;
        height -= row;
    }
    if (right > MapSrcX + MapWidth)
        width -= right - MapSrcX - MapWidth;
    if (bottom > MapSrcY + MapHeight)
        height -= bottom - MapSrcY - MapHeight;
    if (width != 0 && height != 0)
        Pipe()->CopyClippedBitmap(MapDstX + left - MapSrcX, MapDstY + top - MapSrcY,
                                  image, i32(srcX), row, i32(width), i32(height));
}

static i32 directionFrame(f32 heading)
{
    if (heading <= 0)
        heading += 360.0f;
    if (heading < 22.5f || heading >= 337.5f)
        return 0;
    return i32((double(heading) + 22.5) / 45.0);
}

void mmHudMap::DrawOrientedBitmap(Matrix34* transform, agiBitmap* image)
{
    const double angle = std::atan2(-double(transform->m2.x), double(transform->m2.z));
    const i32 frame = directionFrame(f32(angle * 57.2957763671875f));
    const i32 height = image->GetHeight() / 8;
    DrawClipped(image, WorldToBitmap(&transform->m3), f32(image->GetWidth()), f32(height), 0, f32(frame * height));
}

i32 aiVehiclePolice::InPersuit()
{
    return State != 0 && State != 1 && State != 2;
}

void mmHudMap::DrawCops()
{
    for (i32 i = 0; i < AIMAP.NumPolice; ++i)
    {
        if (AIMAP.Police(i)->InPersuit() || ShowAllCops)
            DrawOrientedBitmap(&AIMAP.Police(i)->Car.Sim.ICS.Matrix, Icon_Cop);
    }
}

void mmHudMap::DrawWaypoints()
{
    if (!Waypoints || !dword28)
        return;
    const i32 current = Waypoints->Current;
    for (i32 i = 0; i < Waypoints->Count; ++i)
    {
        auto* waypoint = Waypoints->Points[i];
        Vector3 position = waypoint->Position;
        const Point point = WorldToBitmap(&position);
        agiBitmap* image;
        const bool circuit = MMSTATE.GameMode == mmGameMode::Circuit;
        if (circuit ? i == 0 : i == Waypoints->Count - 1)
        {
            if (!circuit && Waypoints->Cleared != i && MMSTATE.GameMode != mmGameMode::Blitz)
                continue;
            image = Dot_Finish;
        }
        else
            image = waypoint->Initialized ? Dot_Grey : (current == i ? Dot_Yellow : Dot_Gold);
        DrawClipped(image, point, f32(image->GetWidth()), f32(image->GetHeight()), 0, 0);
    }
}

void mmHudMap::DrawCopsnRobbers()
{
    if (!CnrPos1)
        return;
    auto marker = [&](Vector3* point, agiBitmap* image) {
        DrawClipped(image, WorldToBitmap(point), f32(image->GetWidth()), f32(image->GetHeight()), 0, 0);
    };
    marker(CnrPos1, Dot_Gold);
    marker(CnrPos2, Dot_Bank);
    marker(CnrPos3, Dot_Hideout);
}

void mmHudMap::DrawMisc()
{
    for (i32 i = 0; i < NumMiscPositions; ++i)
    {
        const Point point = WorldToBitmap(MiscPositions[i]);
        DrawClipped(Dot_Gold, point, f32(Dot_Gold->GetWidth()), f32(Dot_Gold->GetHeight()), 0, 0);
    }
}

void mmWaypoints::CalculateGatePoints(Vector3 center, f32 angle, f32 radius, Vector2* left, Vector2* right)
{
    const double dx = std::cos(double(angle)) * radius;
    const double dz = std::sin(double(angle)) * radius;
    *left = {f32(center.x + dx), f32(center.z + dz)};
    *right = {center.x - f32(dx), center.z - f32(dz)};
}

void mmWaypoints::GetClosestWaypoint()
{
    const i32 finish = Count - 1;
    i32 closest = Current;
    f32 best = 1.0e9f;
    bool remaining = false;
    for (i32 i = 1; i < finish; ++i)
    {
        if (Points[i]->Initialized)
            continue;
        remaining = true;
        const auto& point = Points[i]->Position;
        const auto& car = Player->Car.Sim.ICS.World.m3;
        const double x = double(point.x) - car.x;
        const double y = double(point.y) - car.y;
        const double z = double(point.z) - car.z;
        const f32 distance = f32(x * x + y * f32(y) + z * f32(z));
        if (distance < best && closest != 0 && closest != finish)
        {
            best = distance;
            closest = i;
        }
    }
    SetCurrentGoals(remaining ? closest : finish);
}

i32 mmWaypoints::BlitzRemove(i32 index)
{
    const i32 finish = Count - 1;
    if (!index || finish == field_44 || index == finish)
        return 0;
    if (index == finish - 1)
        return 1;
    if (field_44 == 3 && index == 1)
        return 0;
    if (finish - field_44 == 2 && index != finish - 2)
        return 1;
    if (field_44 == 1)
        return 1;
    return finish == 5 && field_44 == 2 && index != 1 && index != finish;
}

// game.asm 320951-321156
void (*asMeshSetForm::Lighter)(u8*, u32*, u32*, agiMeshSet*) = agiMeshLighterTriple;
agiTexDef* asMeshSetForm::SphMapTex {};

asMeshSetForm::asMeshSetForm()
    : Mesh(nullptr), Color(0), Flags(3)
{}

void asMeshSetForm::SetShape(aconst char* name, aconst char* group, Vector3* offset)
{
    Mesh = GetMeshSet(name, group, offset, 0x107);
    if (!Mesh)
        Errorf("asMeshSetForm::SetShape(%s,%s) failed.", name, group);
}

void asMeshSetForm::SetZRead(i32 enabled)
{
    Flags = enabled ? Flags | 2 : Flags & ~2;
}

void asMeshSetForm::SetZWrite(i32 enabled)
{
    Flags = enabled ? Flags | 1 : Flags & ~1;
}

void asMeshSetForm::Update()
{
    if (Mesh)
        CullMgr()->DeclareCullable(this);
}

void asMeshSetForm::Cull()
{
    CullMgr()->current_camera_->SetWorld(*Sim()->GetCurrentMatrix());
    agiMeshLighterUpdateColors();
    agiCurState.SetZEnable((Flags & 2) != 0);
    agiCurState.SetZWrite((Flags & 1) != 0);
    const bool oldAlpha = agiCurState.SetAlphaEnable(Color && (u32(Color) >> 24) != 255);
    if (Color)
        Mesh->DrawColor(Color, MESH_DRAW_CLIP);
    else if (SphMapTex)
        Mesh->DrawLitSph(Lighter, SphMapTex, MESH_DRAW_CLIP);
    else
        Mesh->DrawLit(Lighter, MESH_DRAW_CLIP, nullptr);
    TexSorter()->Cull(1);
    agiCurState.SetAlphaEnable(oldAlpha);
}

// game.asm 420336-420525. This is the full affine inverse used by the
// waypoint arrow, including the original singular matrix return path.
Matrix34 Matrix34::Inverse() const
{
    const f32 a = f32(double(m2.z) * m1.y - double(m1.z) * m2.y);
    const double b = double(m1.x) * m2.z - double(m2.x) * m1.z;
    const double c = double(m1.x) * m2.y - double(m2.x) * m1.y;
    const double det = double(m0.x) * a - b * m0.y + c * m0.z;
    if (det == 0)
    {
        Warningf("Matrix34::Inverse()- Matrix not invertable");
        return *this;
    }
    const double reciprocal = 1.0 / f32(det);
    const f32 inv = f32(reciprocal);
    const double x1 = -reciprocal * f32(b);
    const double y0 = (double(m2.y) * m0.z - double(m2.z) * m0.y) * inv;
    const double y1 = (double(m0.x) * m2.z - double(m2.x) * m0.z) * inv;
    const double y2 = (double(m2.x) * m0.y - double(m0.x) * m2.y) * inv;
    const double z2 = (double(m0.x) * m1.y - double(m1.x) * m0.y) * inv;
    Matrix34 out;
    out.m0 = {inv * a, f32(y0), f32((double(m1.z) * m0.y - double(m1.y) * m0.z) * inv)};
    out.m1 = {f32(x1), f32(y1), f32((double(m1.x) * m0.z - double(m0.x) * m1.z) * inv)};
    out.m2 = {inv * f32(c), f32(y2), f32(z2)};
    out.m3 = {f32(-(double(out.m0.x) * m3.x + x1 * m3.y + double(out.m2.x) * m3.z)),
              f32(-(y0 * m3.x + y1 * m3.y + y2 * m3.z)),
              f32(-(double(out.m0.z) * m3.x + double(out.m1.z) * m3.y + z2 * m3.z))};
    return out;
}

// game.asm 2878-3108
f32 arotX = -20.0f;

void mmArrow::ReColorArrow(i32 next)
{
    if (next == Color || !GreenArrow->Mesh || !GreenArrow->Mesh->Colors)
        return;
    if (next == 1)
    {
        YellowArrow->ActivateNode();
        GreenArrow->DeactivateNode();
    }
    else if (next == 0)
    {
        YellowArrow->DeactivateNode();
        GreenArrow->ActivateNode();
    }
    Color = next;
}

void mmArrow::Update()
{
    if (Interest && Transform)
    {
        Vector3 target = *Interest;
        target.y = Transform->m3.y;
        const Vector3 local = target ^ Transform->Inverse();
        auto& arrow = LinearCS->Matrix;
        arrow.m2 = -(~local);
        arrow.m0 = YAXIS % arrow.m2;
        arrow.m1 = arrow.m2 % arrow.m0;
        arrow.m3 = {0, 2, -6.1f};
        arrow.Rotate(XAXIS, arotX * 0x1.1df46ap-6f);
        if ((Color == 0 || Color == 2) && arrow.m2.z < 0)
            ReColorArrow(1);
        if ((Color == 1 || Color == 2) && arrow.m2.z > 0)
            ReColorArrow(0);
    }
    asNode::Update();
}
"""
