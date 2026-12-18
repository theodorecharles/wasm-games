"""Portable HUD and map routines from the pinned Open1560 assembly."""
from hashlib import sha256

_ASM_SHA256 = "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c"


def _replace(source: str, old: str, new: str) -> str:
    if source.count(old) != 1:
        raise ValueError(f"Unexpected Open1560 HUD layout at {old!r}")
    return source.replace(old, new)


def _map(source: str) -> str:
    old = "    b32 WideFov;"
    return _replace(source, old, "    friend class mmPlayer;\n    friend class mmGameSingle;\n    friend class mmSingleCircuit;\n    friend class mmSingleBlitz;\n    friend class mmMultiCircuit;\n    friend class mmMultiBlitz;\n    friend class mmMultiRace;\n" + old)


def _dash(source: str) -> str:
    return _replace(source, "    u8 gap20[0xEC];", """    class mmCarSim* simulation_;
    mmPlayer* player_;
    class agiBitmap* bitmap28_;
    i32 left_ {}, top_ {};
    class agiBitmap* bitmap34_;
    class agiBitmap* bitmap38_;
    i32 barX_ {}, barY_ {}, pointerX_ {}, pointerY_ {};
    i32 travel_ {}, pointerHalf_ {};
    agiBitmap* warning_ {};
    i32 warningX_ {}, warningY_ {};
    mmLinearGauge gauge_;
    mmGearIndicator gear_;
    mmSpeedIndicator speed_;""")


def _gauge(source: str) -> str:
    source = _replace(source, "    u8 gap0[0x40];", """    class agiBitmap* bitmaps_[12] {};
    i32 x_ {}, y_ {};
    mmExternalView* display_ {};
    mmPlayer* player_ {};""")
    source = _replace(source, "    u8 gap0[0x38];", """    class agiBitmap* digits_[10] {};
    i32 x_ {}, y_ {};
    mmExternalView* display_ {};
    mmCarSim* simulation_ {};""")
    source = _replace(source, "    u8 gap0[0x3C];", """    u8 gap0[0x28];
    i32 field_28, field_2C, field_30, field_34, field_38;""")
    return _replace(source, "    u8 gap0[0x34];", """    f32* value_ {};
    f32* maximum_ {};
    f32* fraction_ {};
    f32 scale_ {};
    i32 field_10_ {};
    i32 x_ {}, y_ {};
    class agiBitmap* ticks_ {};
    i32 horizontal_ {};
    i32 field_24_ {};
    u8 field_28_ {};
    mmExternalView* display_ {};
    class AudSound* sound_ {};""")


def _races(source: str) -> str:
    source = _replace(source, '#include "arts7/node.h"', """#include "arts7/linear.h"
#include "arts7/node.h"
#include "mmeffects/mmnumber.h"
#include "mmeffects/mmtext.h"
#include "mmeffects/meshform.h"
""")
    source = _replace(source, "    u8 gap20[0x78];", """    mmTextNode* waypoint_label_ {};
    mmNumber* waypoint_ {};
    asNode* field_28_ {};
    mmNumber* standings_ {};
    mmTextNode* standings_label_ {};
    i32 field_34_ {};
    mmNumberFont normal_, highlighted_;
    void* font_ {};
    i32 total_ {}, next_ {};
    i32* field_8C_ {};
    i32* current_ {};
    i32 previous_ {};""")
    source = _replace(source, "    u8 gap20[0x7C];", """    mmNumberFont normal_, highlighted_;
    void* font_ {};
    i32 completed_ {};
    f32 time_ {};
    mmTextNode* lap_label_ {};
    mmTextNode* waypoint_label_ {};
    mmTextNode* standings_label_ {};
    mmNumber* lap_ {};
    mmNumber* lap_times_ {};
    mmTextNode* lap_labels_ {};
    mmNumber* waypoint_ {};
    mmNumber* field_90_ {};
    mmNumber* standings_ {};
    i32 field_98_ {};""")
    return _replace(source, "    u8 gap20[0x1F8];", """    asLinearCS* view_ {};
    mmNumberFont large_, small_;
    void* font_ {};
    void* roster_font_ {};
    mmTextNode name_;
    mmNumber score_;
    mmTextNode* names_ {};
    mmNumber* scores_ {};
    mmTextNode* blue_label_ {};
    mmTextNode* red_label_ {};
    mmNumber* blue_ {};
    mmNumber* red_ {};
    mmTextNode* markers_ {};
    ulong* ids_ {};
    asNode roster_;
    i32 count_ {};
    asMeshSetForm* arrow_ {};
    asLinearCS gold_;""")


def _chat_lines(source: str) -> str:
    old = "    Ptr<mmTextData[]> lines_;"
    return _replace(source, old, "    friend class mmHUD;\n    friend class mmCRHUD;\n" + old)


PORTS = {
    "mmgame/hudmap.h": ("727740a51d2ccde0be27fb93c0adf811fd4a2f4e949414afbd4d6bb5186b5423", _map),
    "mmgame/dash.h": ("f02b29d4ab15731b480d1b97d19f9d208e807c33a4e944dbaede913159f818c7", _dash),
    "mmgame/gauge.h": ("c09a96993b1939a6064178a8b6c00f91ba38a0531bd84d8694b8e3e437a43262", _gauge),
    "mmgame/wphud.h": ("a622d5669fb1295d9b5a47137f61df57e59acea58e5ad0c2efa0fe6f40b28389", _races),
    "mmeffects/mmtext.h": ("7162362d1485543aa86f25de77e8463b6477c43292b6bbddcc29c57bfa05def3", _chat_lines),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != _ASM_SHA256:
        raise ValueError("Unexpected Open1560 assembly for HUD")
    return _CPP


_CPP = r"""
#include <cmath>
#include <cstring>
#include <cstdio>
#include <cfloat>
#include "agi/bitmap.h"
#include "agi/pipeline.h"
#include "agi/viewport.h"
#include "arts7/cullmgr.h"
#include "arts7/sim.h"
#include "data7/quitf.h"
#include "localize/localize.h"
#include "midtown.h"
#include "mmaudio/sound.h"
#include "mmcity/cullcity.h"
#include "mmcamcs/viewcs.h"
#include "mmcityinfo/state.h"
#include "mmgame/player.h"
#include "mmgame/wphud.h"

struct Point
{
    i32 x, y;
};
static_assert(sizeof(Point) == 8 && sizeof(OppIconInfo) == 0x24);

namespace
{
f32 chatElapsed;   // sym_6A6DA0
i32 previousMode;  // sym_6A7738
}

// These destructors only invoke destructors of members and base classes.
RadialGauge::~RadialGauge() = default;
mmDashView::~mmDashView() = default;
mmExternalView::~mmExternalView() = default;
mmLinearGauge::mmLinearGauge() = default;

mmLinearGauge::~mmLinearGauge()
{
    delete sound_;
}

mmHUD::~mmHUD()
{
    delete AlertSound;
    delete WpHud;
    delete CircuitHud;
    delete CrHud;
}

void mmHUD::PostChatMessage(const char* text)
{
    for (i32 i = 0; i < 4; ++i)
    {
        ChatMessages.touched_ = 1;
        ChatMessages.SetString(i, LOC_TEXT(ChatMessages.lines_[i + 1].Text));
    }
    ChatMessages.SetString(4, LOC_TEXT(text));
    ChatMessages.ActivateNode();
    chatElapsed = 0.0f;
}

void mmHUD::SetMessage(LocString* text, f32 time, b32 top)
{
    ShowMessageAtTop = top;
    UpperMessage.SetString(0, text);
    MessageFadeTime = time;
    SetMessage2(LOC_TEXT(""));
}

void mmHUD::SetMessage2(LocString* text)
{
    LowerMessage.SetString(0, text);
    LowerMessage.ActivateNode();
}

void mmHUD::StartTimers()
{
    ClockTimer.Start();
    LapTimer.Start();
}

void mmHUD::StopTimers()
{
    ClockTimer.Stop();
    LapTimer.Stop();
}

void mmHUD::ResetTimers()
{
    ClockTimer.Reset();
    LapTimer.Reset();
    chatElapsed = 0.0f;
}

void mmHUD::Enable()
{
    HudElements.ActivateNode();
    LapTimer.ActivateNode();
    ClockTimer.ActivateNode();
    BlitzTimer.ActivateNode();
}

void mmHUD::Disable(i32 timers)
{
    HudElements.DeactivateNode();
    if (timers)
    {
        LapTimer.DeactivateNode();
        ClockTimer.DeactivateNode();
        BlitzTimer.DeactivateNode();
    }
}

void mmDashView::ActivateUntilTransitionIsOver()
{
    InTransition = 1;
    ActivateNode();
}

void mmDashView::Activate()
{
    InTransition = 0;
    ActivateNode();
    Active = true;
}

void mmDashView::Deactivate()
{
    Active = false;
    DeactivateNode();
}

void mmHUD::ToggleExternalView()
{
    if (ExternalView.IsNodeActive())
    {
        MMSTATE.ExternalView = false;
        ExternalView.DeactivateNode();
    }
    else if (!MMSTATE.DashView)
    {
        MMSTATE.ExternalView = true;
        ExternalView.ActivateNode();
    }
}

void mmHUD::ToggleDash()
{
    if (DashView.InTransition)
    {
        DashView.InTransition = 0;
        DashView.Deactivate();
    }
    if (MMSTATE.DashView)
        DeactivateDash();
    else
        ActivateDash();
}

void mmHUD::ActivateDash()
{
    MMSTATE.DashView = true;
    DashView.Activate();
    ExternalView.DeactivateNode();
}

void mmHUD::DeactivateDash()
{
    MMSTATE.DashView = false;
    DashView.Deactivate();
    if (MMSTATE.ExternalView)
        ExternalView.ActivateNode();
}

i32 mmHUD::IsDashActive()
{
    return DashView.IsNodeActive();
}

void mmHUD::SetStandings(i32 position, i32 total)
{
    if (CircuitHud)
        CircuitHud->SetStandings(position, total);
    else if (WpHud)
        WpHud->SetStandings(position, total);
}

void mmHUD::SetWPCleared(i32 cleared, i32 total)
{
    CircuitHud->SetWPCleared(cleared, total);
}

void mmHUD::GetTime(char* dst, f32 time)
{
    std::strcpy(dst, GetLocTime(time));
}

void mmHUD::SetLapTime(i32 lap, f32 time, i32 flags)
{
    char text[64];
    GetTime(text, time);
    CircuitHud->SetLapTime(lap, time, text, flags);
}

void mmHudMap::Reset()
{
    WideFov = MMSTATE.WideFov;
    SetMode(MMSTATE.HudmapMode);
}

void mmHudMap::RegisterOpponents(OppIconInfo* icons, i32 count)
{
    NumOpps = static_cast<i16>(count);
    OppIcons = icons;
}

void mmHudMap::RegisterCopsnRobbers(Vector3** positions)
{
    CnrPos1 = positions[0];
    CnrPos2 = positions[1];
    CnrPos3 = positions[2];
}

void mmHudMap::RegisterMisc(Vector3** positions, i32 count)
{
    if (count > i32(sizeof(MiscPositions) / sizeof(*MiscPositions)))
        Quitf("Too many HUD map positions (%d)", count);
    NumMiscPositions = count;
    for (i32 i = 0; i < count; ++i)
        MiscPositions[i] = positions[i];
}

void mmHudMap::Activate()
{
    if (Mode == HUD_MAP_LARGE)
        Camera->SetUnderlayCB(GetCurrentMap(), CullCallback);
    ActivateNode();
}

void mmHudMap::Deactivate()
{
    if (Mode == HUD_MAP_LARGE)
        Camera->SetUnderlayCB(nullptr, nullptr);
    DeactivateNode();
}

void mmHudMap::SetMode(i32 mode)
{
    if (mode < HUD_MAP_NONE || mode > HUD_MAP_LARGE)
        return;
    // The fullscreen camera owns one reference and invokes Cull itself.
    // Corner and half-screen modes draw through DeclareBitmap instead.
    if (Mode == HUD_MAP_LARGE && (mode == HUD_MAP_SMALL || mode == HUD_MAP_MEDIUM))
        Camera->SetUnderlayCB(nullptr, nullptr);
    Mode = mode;
    MMSTATE.HudmapMode = static_cast<i8>(mode);
    ResChanged();
    if (mode == HUD_MAP_NONE || mode == HUD_MAP_SMALL)
    {
        Player->SetWideFOV(MMSTATE.WideFov);
        if (MMSTATE.DashView && !Player->InPreRaceCam && !Player->InAutoCam)
        {
            Player->Hud.ActivateDash();
            field_1D0 = 0;
        }
        if (mode == HUD_MAP_NONE)
        {
            Camera->SetUnderlayCB(nullptr, nullptr);
            Deactivate();
            return;
        }
        Activate();
        return;
    }

    Activate();
    if (mode == HUD_MAP_MEDIUM)
    {
        // The half-screen view borrows wide FOV and hides the dash while
        // preserving the saved preferences for the return to small/none.
        if (Player->WideFov)
            WideFov = true;
        else
        {
            Player->ToggleWideFOV();
            MMSTATE.WideFov = false;
        }
        if (!Player->InPreRaceCam && !Player->InAutoCam)
        {
            if (Player->Hud.IsDashActive())
            {
                field_1D0 = 1;
                Player->Hud.ToggleDash();
                MMSTATE.DashView = true;
            }
            else
                field_1D0 = 0;
        }
        for (auto* bitmap : Player->Hud.Bitmaps)
            if (bitmap)
                bitmap->SetTransparency(true);
        Pipe()->ClearAll(0);
        Camera->SetViewport(0.0f, 0.5f, 1.0f, 0.5f, 1);
    }
    else
    {
        WideFov = Player->WideFov;
        Pipe()->ClearAll(0);
        Camera->SetViewport(1.0f - dword2A4, 0.0f, dword2A4, dword2A8, 1);
    }
}

void mmHudMap::Cycle()
{
    if (!DisableHudmap)
        SetMode((Mode + 1) % 3);
}

void mmHudMap::ToggleFullScreen()
{
    if (DisableHudmap)
        return;
    if (Mode == HUD_MAP_LARGE)
        SetMode(previousMode);
    else
    {
        previousMode = Mode;
        SetMode(HUD_MAP_LARGE);
    }
}

agiBitmap* mmHudMap::GetCurrentMap()
{
    return Resolutions[MMSTATE.MapRes ? 1 : 0];
}

void mmHudMap::ToggleMapRes()
{
    const i32 index = !MMSTATE.MapRes;
    auto* next = Resolutions[index];
    if (!next)
        return;
    const double width = double(MaxX.x) - MinX.x;
    const double height = double(MaxX.y) - MinX.y;
    if (!width || !height || !std::isfinite(width) || !std::isfinite(height))
        return;
    ScaleX = f32(next->GetWidth() / width);
    ScaleY = f32(next->GetHeight() / height);
    MMSTATE.MapRes = index;
    Current = next;
    if (Mode == HUD_MAP_LARGE && IsNodeActive())
        Camera->SetUnderlayCB(Current, CullCallback);
}

void mmHudMap::ResChanged()
{
    const i32 width = Pipe()->GetWidth();
    const i32 height = Pipe()->GetHeight();
    field_1DC = i32(double(width) * 0.00625f);
    field_1E0 = i32(double(height) * 0.03125f);
    if (Mode == HUD_MAP_SMALL)
    {
        field_238 = i32(double(width) * dword2A4);
        field_23C = i32(double(height) * dword2A8);
        field_240 = width - field_238;
        field_244 = height - field_23C;
    }
    else if (Mode == HUD_MAP_MEDIUM || Mode == HUD_MAP_LARGE)
    {
        field_238 = width;
        field_23C = Mode == HUD_MAP_MEDIUM ? height / 2 : height;
        field_240 = 0;
        field_244 = Mode == HUD_MAP_MEDIUM ? height / 2 : 0;
    }
}

Point mmHudMap::WorldToBitmap(Vector3* pos)
{
    const i32 shiftX = MMSTATE.MapRes ? dword2B0 : dword2B0 / 2;
    const i32 shiftY = MMSTATE.MapRes ? dword2B4 : dword2B4 / 2;
    return {i32((double(pos->x) - MinX.x) * dword2B8 * ScaleX) + shiftX,
            i32((double(pos->z) - MinX.y) * dword2BC * ScaleY) + shiftY};
}

i32 mmHudMap::BitmapToScreen(Point* point, Point size)
{
    const i32 halfX = size.x / 2 + 1;
    const i32 halfY = size.y / 2 + 1;
    if (point->x - halfX < MapSrcX || point->y - halfY < MapSrcY ||
        point->x + halfX > MapSrcX + MapWidth || point->y + halfY > MapSrcY + MapHeight)
        return 0;
    point->x += MapDstX - MapSrcX;
    point->y += MapDstY - MapSrcY;
    return 1;
}

static void mapAxis(i32 extent, i32 offset, i32 pixels, i32 center, i32& dst, i32& src, i32& length)
{
    if (extent > pixels)
    {
        dst = i32(offset + (extent - pixels) * 0.5);
        length = pixels;
        src = 0;
        return;
    }
    dst = offset;
    length = extent;
    if (center >= extent * 0.5 && pixels - center >= extent * 0.5)
        src = i32(center - extent * 0.5);
    else
        src = center < pixels * 0.5 ? 0 : pixels - extent;
}

void mmHudMap::Update()
{
    field_2C0 = 0;
    Current = GetCurrentMap();
    if (!Current)
        return;
    // The backbuffer can be resized while driving. Avoid replaying SetMode's
    // camera, dash and saved-preference changes on a size-only update.
    ResChanged();
    const Point center = WorldToBitmap(&Transform->m3);
    mapAxis(field_238, field_240, Current->GetWidth(), center.x, MapDstX, MapSrcX, MapWidth);
    mapAxis(field_23C, field_244, Current->GetHeight(), center.y, MapDstY, MapSrcY, MapHeight);
    if (Mode != HUD_MAP_NONE && Mode != HUD_MAP_LARGE)
        CULLMGR->DeclareBitmap(this, Current);
}

void mmTextNode::SetFGColor(Vector4& color)
{
    touched_ = 1;
    const auto channel = [](f32 c) { return u32(i32(double(c) * 255.0)); };
    fg_color_ = channel(color.z) << 16 | channel(color.y) << 8 | channel(color.x);
}

u32 mmTextNode::GetFGColor()
{
    return fg_color_;
}

// The waypoint and circuit panels share the same label and numeric layout.
// The width of the localized label determines the start of its counter.
static void hudRow(asNode& owner, mmTextNode*& label, mmNumber*& value,
                   void* font, mmNumberFont& numbers, u32 id, f32 y, bool clear)
{
    label = new mmTextNode;
    LocString* text = AngelReadString(id);
    f32 width = 0.1f, height = 0.1f;
    label->GetTextDimensions(font, text, width, height);
    label->Init(0.0f, y, width, height, 1, 1);
    Vector4 green {0.5f, 1.0f, 0.5f, 1.0f};
    label->SetFGColor(green);
    label->AddText(font, text, 0, 0.0f, 0.0f);
    owner.AddChild(label);
    value = new mmNumber;
    value->Init(&numbers, width, y);
    if (clear)
        value->Printf("%s", "");
    owner.AddChild(value);
}

static void raceFonts(mmNumberFont& normal, mmNumberFont& highlighted, void*& font, u32 first)
{
    char face[] = "Gill Sans MT";
    normal.LoadLocFont(face, AngelReadString(first), Pipe()->GetWidth(), 0xffffff);
    highlighted.LoadLocFont(face, AngelReadString(first + 1), Pipe()->GetWidth(), 0xffff);
    font = mmText::CreateLocFont(AngelReadString(first + 2), Pipe()->GetWidth());
}

mmWPHUD::mmWPHUD()
{
    raceFonts(normal_, highlighted_, font_, 230);
}

mmWPHUD::~mmWPHUD()
{
    delete standings_label_;
    delete standings_;
    delete field_28_;
    delete waypoint_label_;
    delete waypoint_;
}

void mmWPHUD::Init(i32 total, i32* current, i32* other, i32 showStandings)
{
    total_ = total;
    current_ = current;
    field_8C_ = other;
    if (showStandings)
        hudRow(*this, standings_label_, standings_, font_, normal_, 233, 0.035f, false);
    hudRow(*this, waypoint_label_, waypoint_, font_, normal_, 234, showStandings ? 0.085f : 0.035f, true);
    previous_ = *current;
}

void mmWPHUD::SetWPCleared()
{
    waypoint_->Printf("%d/%d", next_++, total_);
}

void mmWPHUD::SetStandings(i32 position, i32 total)
{
    if (standings_)
        standings_->Printf("%d/%d", position, total);
}

void mmWPHUD::Reset()
{
    previous_ = 1;
    next_ = 1;
    waypoint_->Printf("%d/%d", 0, total_);
    asNode::Reset();
}

void mmWPHUD::Update()
{
    if (previous_ != *current_)
    {
        SetWPCleared();
        previous_ = *current_;
    }
    asNode::Update();
}

mmCircuitHUD::mmCircuitHUD()
{
    raceFonts(normal_, highlighted_, font_, 235);
}

mmCircuitHUD::~mmCircuitHUD()
{
    delete lap_;
    if (lap_times_ && MMSTATE.NumLaps)
    {
        delete[] lap_times_;
        delete[] lap_labels_;
    }
    delete lap_label_;
    delete standings_label_;
    delete standings_;
    delete field_90_;
    delete waypoint_label_;
    delete waypoint_;
}

void mmCircuitHUD::Init()
{
    hudRow(*this, standings_label_, standings_, font_, normal_, 238, 0.035f, false);
    hudRow(*this, waypoint_label_, waypoint_, font_, normal_, 239, 0.085f, true);
    hudRow(*this, lap_label_, lap_, font_, normal_, 240, 0.135f, false);
    lap_times_ = new mmNumber[MMSTATE.NumLaps];
    lap_labels_ = new mmTextNode[MMSTATE.NumLaps];
    f32 width = 0.1f, height = 0.1f;
    lap_label_->GetTextDimensions(font_, LOC_TEXT("10.  "), width, height);
    Vector4 green {0.5f, 1.0f, 0.5f, 1.0f};
    for (i32 i = 0; i < MMSTATE.NumLaps; ++i)
    {
        const f32 y = f32(0.135f + double(i + 1) * 0.05f);
        auto& label = lap_labels_[i];
        label.Init(0.0f, y, width, height, 1, 1);
        label.SetFGColor(green);
        char text[16];
        std::snprintf(text, sizeof(text), "%d.", i + 1);
        label.AddText(font_, LOC_TEXT(text), 0, 0.0f, 0.0f);
        label.DeactivateNode();
        AddChild(&label);
        lap_times_[i].Init(&normal_, width, y);
        lap_times_[i].Printf("%s", "");
        AddChild(&lap_times_[i]);
    }
}

void mmCircuitHUD::Update()
{
    asNode::Update();
}

void mmCircuitHUD::SetStandings(i32 position, i32 total)
{
    if (standings_)
        standings_->Printf("%d/%d", position, total);
}

void mmCircuitHUD::SetWPCleared(i32 cleared, i32 total)
{
    waypoint_->Printf("%d/%d", cleared, total - 1);
}

void mmCircuitHUD::SetLapTime(i32 lap, f32 time, char* text, i32 advance)
{
    time_ = time;
    if (advance)
        completed_ = lap + 1;
    if (lap < 0 || lap >= MMSTATE.NumLaps)
        return;
    if (advance && lap + 2 <= MMSTATE.NumLaps)
        lap_->Printf("%d/%d", lap + 2, MMSTATE.NumLaps);
    if (text)
    {
        lap_labels_[lap].ActivateNode();
        lap_times_[lap].SetString(text);
    }
}

void mmCircuitHUD::Reset()
{
    if (lap_times_)
    {
        lap_->Printf("1/%d", MMSTATE.NumLaps);
        for (i32 i = 0; i < MMSTATE.NumLaps; ++i)
        {
            lap_labels_[i].DeactivateNode();
            lap_times_[i].Printf("%s", "");
        }
    }
    if (field_90_)
        field_90_->Printf(" ");
    completed_ = 0;
    asNode::Reset();
}

mmCRHUD::~mmCRHUD()
{
    delete[] names_;
    delete[] scores_;
    delete[] ids_;
    delete arrow_;
    delete blue_label_;
    delete red_label_;
    delete blue_;
    delete red_;
    delete[] markers_;
}

i32 FirstPrintTime = 1;
f32 LastResetTime;

void mmHUD::ResChange(i32 width, i32 height)
{
    const bool half = Pipe()->GetWidth() < 640;
    for (auto* bitmap : Bitmaps)
        if (bitmap)
            bitmap->Release();
    for (i32 i = 0; i < 10; ++i)
    {
        char name[16];
        std::snprintf(name, sizeof(name), half ? "digi_%d_half" : "digi_%d", i);
        Bitmaps[i] = Pipe()->GetBitmap(name, 0.0f, 0.0f, 3).release();
    }
    Bitmaps[10] = Pipe()->GetBitmap(half ? "digi_colon_half" : "digi_colon", 0.0f, 0.0f, 3).release();
    asNode::ResChange(width, height);
}

void mmHUD::Reset()
{
    UpperMessage.SetString(0, LOC_TEXT(""));
    LowerMessage.SetString(0, LOC_TEXT(""));
    MessageFadeTime = 0.0f;
#ifdef ARTS_DEV_BUILD
    if (DragTimer)
    {
        char text[64];
        std::snprintf(text, sizeof(text), "Mass=%f", Player->Car.Sim.ICS.Mass);
        Player->Hud.SetMessage(LOC_TEXT(text), 3.0f);
        LastResetTime = Sim()->GetElapsed();
        FirstPrintTime = 1;
    }
#endif
    asNode::Reset();
}

void mmHUD::GetPosHdg(Vector4& out)
{
    auto& world = Player->ViewCS->World;
    const double angle = std::atan2(-double(world.m2.x), double(world.m2.z));
    out = {world.m3.x, world.m3.y, world.m3.z, f32(angle * 57.2957763671875f)};
}

// The two colon indices are already installed at 2 and 5 by the HUD constructor.
static void timerDigits(f32 time, i32 (&digits)[8])
{
    double whole;
    const i32 centis = i32(std::modf(double(time) + 0.005, &whole) * 100.0);
    const i32 seconds = i32(whole) % 60;
    const i32 minutes = i32(whole) / 60 % 100;
    digits[0] = minutes / 10;
    if (digits[0] > 60)
        digits[0] = 60;
    digits[1] = minutes % 10;
    digits[3] = seconds / 10;
    digits[4] = seconds % 10;
    digits[6] = centis / 10;
    digits[7] = centis % 10;
}

void mmHUD::Update()
{
#ifdef ARTS_DEV_BUILD
    if (DragTimer && Player->Car.Sim.SpeedMPH >= 60.0f && FirstPrintTime)
    {
        FirstPrintTime = 0;
        char text[64];
        std::snprintf(text, sizeof(text), "%f", double(Sim()->GetElapsed()) - LastResetTime);
        SetMessage(LOC_TEXT(text), 10.0f);
    }
#endif
    const bool split = ViewParams().Y > 0.4;
    UpperMessage.y_ = split ? 0.05f : (ShowMessageAtTop ? 0.2f : 0.8f);
    LowerMessage.y_ = split ? 0.1f : (ShowMessageAtTop ? 0.275f : 0.875f);
    if (MessageFadeTime != 0.0f)
    {
        const double left = double(MessageFadeTime) - Sim()->GetUpdateDelta();
        MessageFadeTime = f32(left);
        if (left < 0.0)
        {
            UpperMessage.SetString(0, LOC_TEXT(""));
            LowerMessage.SetString(0, LOC_TEXT(""));
            LowerMessage.DeactivateNode();
            MessageFadeTime = 0.0f;
        }
    }
    const double elapsed = double(chatElapsed) + Sim()->GetUpdateDelta();
    chatElapsed = f32(elapsed);
    if (elapsed > 15.0)
        ChatMessages.DeactivateNode();

    if (ShowPosition)
    {
        GetPosHdg(CurrentPosition);
        const auto& p = CurrentPosition;
        Vector3 position {p.x, p.y, p.z};
        const i16 room = CullCity()->GetHitId(position);
        char text[256];
        std::snprintf(text, sizeof(text), "Pos = %5.0f, %5.0f, %5.0f, Az = %4.0f, ID=%d",
                      p.x, p.y, p.z, p.w, room);
        PositionText.SetString(0, LOC_TEXT(text));
    }
    if (ShowTimer && HudElements.IsNodeActive())
        CULLMGR->DeclareBitmap(this, Bitmaps[0]);
    if (ShowTimer)
    {
        f32 time = TimerCountDown ? BlitzTimer.GetTime() : LapTimer.GetTime();
        if (TimerCountDown && time < 0.0f)
            time = 0.0f;
        timerDigits(time, TimerParts);
    }
    if (!(Player->Car.Sim.Damage > 0.75f && (i32(double(Sim()->GetElapsed()) * 16.0) & 8)))
        DamageWarning = false;
    asNode::Update();
    CullCity()->RenderWeb.UpdateMirror();
}

void mmHUD::Cull()
{
    if (!ShowTimer)
        return;
    i32 x = Pipe()->GetWidth() / 2 - 3 * Bitmaps[0]->GetWidth() - Bitmaps[10]->GetWidth();
    for (i32 i = 0; i < 8; ++i)
    {
        auto* size = Bitmaps[(i == 2 || i == 5) ? 10 : i];
        auto* digit = Bitmaps[TimerParts[i]];
        Pipe()->CopyBitmap(x, TimerY, digit, 0, 0, size->GetWidth(), size->GetHeight());
        x += digit->GetWidth();
    }
}
"""
