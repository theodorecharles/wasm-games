"""Open1560 local team settings, score rows and menu callbacks."""

from hashlib import sha256
import re


def _row(header):
    marker = "    u8 gap48[0x50];"
    if header.count(marker) != 1:
        raise ValueError("Unknown Open1560 team row layout")
    return header.replace(marker, """    ConstString name_, points_, vehicle_, side_;
    f32 columns_[4] {}, widths_[4] {};
    i32 frame_ {};
    i32 image_width_ {}, image_height_ {}, frame_height_ {}, image_x_ {}, image_y_ {};
    class agiBitmap* icon_ {};
    i32 team_ {};""")


PORTS = {
    "mmwidget/compcr.h": ("9bf457197ce9514a79f9d5f24d85a7d98dad9188f8707d17e2c599fad1de673e", _row),
}


def _table(assembly, symbol, count):
    block = assembly.split("\n" + symbol + " dd ", 1)[1].split("\n\n", 1)[0]
    values = block.split("\n    dd ")
    if len(values) != count:
        raise ValueError("Unexpected team option table " + symbol)
    return ", ".join(str(int(v[:-1], 16) if v.endswith("h") else int(v)) for v in values)


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 team settings assembly")
    cpp = HEADERS + MENU + PLAYER
    for token, name, count in (("TIMES", "dword_640A30", 4), ("POINTS", "dword_640A40", 4),
                               ("MASSES", "dword_640A50", 4), ("PENALTY", "?GameType_PenaltyTable@@3PAHA", 10),
                               ("LIMITS", "?Limit_ValueTable@@3PAHA", 12)):
        cpp = cpp.replace("@" + token + "@", _table(assembly, name, count))
    labels = dict(re.findall(r"^(asc_[0-9A-F]+) db '([a-zA-Z0-9_ %&|-]+)',0$", assembly, re.M))
    return re.sub(r"\$(asc_[0-9A-F]+)", lambda match: labels[match[1]], cpp)


HEADERS = r"""
#include "agi/bitmap.h"
#include "agi/pipeline.h"
#include "arts7/cullmgr.h"
#include "core/string.h"
#include "localize/localize.h"
#include "mmcityinfo/state.h"
#include "mmeffects/mmtext.h"
#include "mmui/cr_settings.h"
#include "mmwidget/bm_button.h"
#include "mmwidget/bm_label.h"
#include "mmwidget/compcr.h"
#include "mmwidget/compscroll.h"
#include "mmwidget/manager.h"
#include "mmwidget/textdrop.h"
#include <algorithm>
#include <cstdio>

static_assert(sizeof(mmCompCRPlayer) == sizeof(mmCompBase) + 0x50);
static_assert(sizeof(mmCRGameClass) == sizeof(i32) && sizeof(mmCRLimitMode) == sizeof(i32));
"""


MENU = r"""
// game.asm 199567-201057. The two team widget refresh methods live in selection.cpp.
i32 GameType_PenaltyTable[10] = {@PENALTY@};
i32 Limit_ValueTable[12] = {@LIMITS@};

namespace {
constexpr i32 minutes[] = {@TIMES@};
constexpr i32 points[] = {@POINTS@};
constexpr i32 masses[] = {@MASSES@};
} // namespace

CRSettings::CRSettings(i32 id) : UIMenu(id)
{
    AssignName(LOC_TEXT("$asc_640AB8"));
    const auto chooseClass = [this] { SetGameClassCallback(); };
    const auto chooseLimit = [this] { SetLimitControl(); };
    const auto chooseTeam = [this] { SetTeam(); };
    auto* gameClass = reinterpret_cast<i32*>(&MMSTATE.CRGameClass);
    auto* limitMode = reinterpret_cast<i32*>(&MMSTATE.CRLimitMode);
    f32 y = .05f;
    mode_buttons_[0] = AddBMButton(-1, "$asc_640AD0"_xconst, UI_LEFT_MARGIN, y, 6, chooseClass, gameClass, 0, 0);
    const f32 dy = mode_buttons_[0]->GetScreenHeight();
    y += dy;
    mode_buttons_[1] = AddBMButton(-1, "$asc_640ADC"_xconst, UI_LEFT_MARGIN, y, 6, chooseClass, gameClass, 1, 0);
    y += dy;
    mode_buttons_[2] = AddBMButton(-1, "$asc_640AE8"_xconst, UI_LEFT_MARGIN, y, 6, chooseClass, gameClass, 2, 0);
    y += dy;
    limit_buttons_[0] = AddBMButton(-1, "$asc_640AF4"_xconst, UI_LEFT_MARGIN, y, 6, chooseLimit, limitMode, 0, 0);
    const f32 step = limit_buttons_[0]->GetScreenHeight();
    y += step;
    limit_buttons_[1] = AddBMButton(-1, "$asc_640B00"_xconst, UI_LEFT_MARGIN, y, 6, chooseLimit, limitMode, 1, 0);
    y += step;
    limit_buttons_[2] = AddBMButton(-1, "$asc_640B0C"_xconst, UI_LEFT_MARGIN, y, 6, chooseLimit, limitMode, 2, 0);
    limit_mode_ = 0;
    red_team_ = AddBMButton(-1, "$asc_640B18"_xconst, UI_LEFT_MARGIN, y, 6, chooseTeam, &team_, 1, 0);
    f32 width, height;
    red_team_->GetHitArea(width, height);
    blue_team_ = AddBMButton(-1, "$asc_640B20"_xconst, UI_LEFT_MARGIN + width, y, 6, chooseTeam, &team_, 0, 0);
    SetTeamWidgets();

    mass_values_.Init(100);
    mass_values_ = LOC_STR(MM_IDS_308);
    mass_values_ += "$asc_640B2C";
    mass_values_ += LOC_STR(MM_IDS_309);
    mass_values_ += "$asc_640B30";
    mass_values_ += LOC_STR(MM_IDS_310);
    mass_ = AddTextDropdown(-1, LOC_STRING(MM_IDS_311), &mass_index_, UI_LEFT_MARGIN2, .5f,
                            WIDGET_WIDTH, WIDGET_HEIGHT, mass_values_, 15, 0, 24, nullptr, nullptr);
    mass_index_ = 0;
    time_values_.Init(100);
    time_values_ = LOC_STR(MM_IDS_312);
    time_values_ += "$asc_640B34";
    time_values_ += LOC_STR(MM_IDS_313);
    time_values_ += "$asc_640B38";
    time_values_ += LOC_STR(MM_IDS_314);
    time_values_ += "$asc_640B3C";
    time_values_ += LOC_STR(MM_IDS_315);
    point_values_.Init(100);
    point_values_ = LOC_STR(MM_IDS_316);
    point_values_ += "$asc_640B40";
    point_values_ += LOC_STR(MM_IDS_317);
    point_values_ += "$asc_640B44";
    point_values_ += LOC_STR(MM_IDS_318);
    point_values_ += "$asc_640B48";
    point_values_ += LOC_STR(MM_IDS_319);
    static char frame[] = "$asc_640B4C";
    limit_ = AddTextDropdown(-1, LOC_TEXT("$asc_640B5C"), &points_index_, UI_LEFT_MARGIN2, .6f,
                             WIDGET_WIDTH, WIDGET_HEIGHT, point_values_, 15, -1, 24, nullptr, frame);
    MenuMgr()->AddBrackets(left_bracket_, right_bracket_, limit_, .02f, 0);
    SetLimitControl();
    AddBMButton(100, "$asc_640B68"_xconst, .35f, field_64 + .05f, 4, nullptr, nullptr, -1, 0);
    continue_button_ = AddBMButton(101, "$asc_640B74"_xconst, field_60, field_64, 5, nullptr, nullptr, -1, 0);
    InitPlayerRecord();
    string session("$asc_640B80");
    static char label[] = "$asc_640B8C";
    session_label_ = AddBMLabel(-1, label, &session, .2f, .8f, nullptr);
    session_label_->TurnOff();
    SetHost(0);
    SetBstate(0);
}

CRSettings::~CRSettings()
{
    // The standalone scroll indexes rows. The menu owns their allocation.
    if (count_)
    {
        players_->RemoveAllComponentChildren();
        while (count_)
            delete records_[--count_];
    }
    delete[] records_;
}

void CRSettings::SetTeam()
{
    MMSTATE.CRIsRobber = team_;
    on_request2_.Call();
}

void CRSettings::SetHost(i32 host)
{
    host_ = host != 0;
    if (host_)
        session_label_->TurnOn();
    else
        session_label_->TurnOff();
    for (auto* button : mode_buttons_)
        button->SetReadOnly(!host_);
    for (auto* button : limit_buttons_)
        button->SetReadOnly(!host_);
    mass_->SetReadOnly(!host_);
    limit_->SetReadOnly(!host_);
}

void CRSettings::InitPlayerRecord()
{
    count_ = 0;
    players_ = AddCompScroll(-1, .411f, MenuMgr()->field_D4 + .15f, .45f, .5f, .033f, 8, nullptr, 0, 14, nullptr);
    AdoptChild(Ptr<asNode>(new mmCompCRPlayer));
    ResetPlayerRecord();
}

i32 CRSettings::AddPlayerRecord(char* name, i32 team, i32 score, char* vehicle)
{
    auto* row = new mmCompCRPlayer;
    row->SetGeometry(0, .1f, players_->width_, MenuMgr()->field_D4);
    auto** rows = new mmCompCRPlayer*[count_ + 1];
    for (i32 i = 0; i < count_; ++i)
        rows[i] = records_[i];
    rows[count_] = row;
    delete[] records_;
    records_ = rows;
    const i32 index = count_++;
    players_->AddComponent(row);
    row->Init(name, score, vehicle, team, MenuMgr()->field_C8);
    players_->Reset();
    return index;
}

void CRSettings::SetPlayerScore(i32 index, i32 score)
{
    if (index >= 0 && index < count_)
    {
        records_[index]->SetPoints(score);
        players_->Redraw();
    }
}

void CRSettings::ResetPlayerRecord()
{
    CULLMGR->Reset();
    players_->RemoveAllComponentChildren();
    while (count_)
        delete records_[--count_];
    delete[] records_;
    records_ = nullptr;
    players_->Clear();
}

void CRSettings::SetLimitControl()
{
    limit_mode_ = static_cast<i32>(MMSTATE.CRLimitMode);
    switch (MMSTATE.CRLimitMode)
    {
    case mmCRLimitMode::None:
        limit_->DeactivateNode();
        break;
    case mmCRLimitMode::Time:
        limit_->ActivateNode();
        limit_->AssignString(time_values_);
        limit_->SetData(&time_index_);
        break;
    case mmCRLimitMode::Points:
        limit_->ActivateNode();
        limit_->AssignString(point_values_);
        limit_->SetData(&points_index_);
        break;
    }
}

i32 CRSettings::EncodeCRData()
{
    i32 mode = 0, value = 0;
    GetLimit(mode, value);
    return static_cast<i32>((static_cast<u32>(MMSTATE.CRGameClass) << 6) |
                            (static_cast<u32>(mass_index_) << 4) | (static_cast<u32>(mode) << 2) |
                            static_cast<u32>(value));
}

void CRSettings::DecodeCRData(i32 data)
{
    MMSTATE.CRGameClass = static_cast<mmCRGameClass>(data >> 6);
    mass_index_ = (data >> 4) & 3;
    MMSTATE.CRGoldMass = masses[mass_index_];
    limit_mode_ = (data >> 2) & 3;
    MMSTATE.CRLimitMode = static_cast<mmCRLimitMode>(limit_mode_);
    i32 index = data & 3;
    SetLimit(limit_mode_, index);
    SetLimitControl();
}

void CRSettings::GetLimit(i32& mode, i32& index)
{
    mode = limit_mode_;
    switch (static_cast<mmCRLimitMode>(mode))
    {
    case mmCRLimitMode::None: index = 0; break;
    case mmCRLimitMode::Time: index = time_index_; break;
    case mmCRLimitMode::Points: index = points_index_; break;
    }
}

void CRSettings::SetLimit(i32& mode, i32& index)
{
    limit_mode_ = mode;
    switch (static_cast<mmCRLimitMode>(mode))
    {
    case mmCRLimitMode::None: index = 0; break;
    case mmCRLimitMode::Time: time_index_ = std::clamp(index, 0, 3); break;
    case mmCRLimitMode::Points: points_index_ = std::clamp(index, 0, 3); break;
    }
}

i32 CRSettings::GetLimitVal(i32& mode)
{
    mode = limit_mode_;
    switch (static_cast<mmCRLimitMode>(mode))
    {
    case mmCRLimitMode::Time: return minutes[time_index_];
    case mmCRLimitMode::Points: return points[points_index_];
    default: return 0;
    }
}

i32 CRSettings::GetGoldMassVal()
{
    return masses[mass_index_];
}

void CRSettings::SetGameClassCallback()
{
    on_request_.Call();
    SetTeamWidgets();
}
"""


PLAYER = r"""
// game.asm 228317-228788. Row text and the bitmap now have balanced lifetimes.
mmCompCRPlayer::mmCompCRPlayer()
{
    selected_ = 1;
}

mmCompCRPlayer::~mmCompCRPlayer()
{
    if (icon_)
        icon_->Release();
}

void mmCompCRPlayer::Init(char* name, i32 score, char* vehicle, i32 team, i32)
{
    name_ = name;
    SetPoints(score);
    vehicle_ = vehicle ? vehicle : "$asc_641D0C";
    team_ = team;
    switch (MMSTATE.CRGameClass)
    {
    case mmCRGameClass::FreeForAll: side_ = "$asc_641D14"; break;
    case mmCRGameClass::CopsRobbers: side_ = team ? LOC_STR(MM_IDS_462) : LOC_STR(MM_IDS_461); break;
    case mmCRGameClass::RobberTeams: side_ = team == 1 ? LOC_STR(MM_IDS_463) : LOC_STR(MM_IDS_464); break;
    }
}

void mmCompCRPlayer::Reset() { asNode::Reset(); }
void mmCompCRPlayer::Update() { asNode::Update(); }

void mmCompCRPlayer::SetPoints(i32 value)
{
    // Five is a minimum width. Allow the full signed 32-bit range.
    if (!points_)
        points_ = ConstString(static_cast<usize>(12));
    std::snprintf(points_.get(), 12, "$asc_641D18", value);
}

void mmCompCRPlayer::SetSubwidgetGeometry()
{
    const double inset = 2.0 / Pipe()->GetWidth();
    widths_[0] = width_ * (1.f / 6.f);
    widths_[1] = static_cast<f32>(width_ * .4);
    widths_[2] = width_ * .125f;
    columns_[0] = static_cast<f32>(inset);
    columns_[1] = static_cast<f32>(inset + widths_[0]);
    columns_[2] = columns_[1] + widths_[1];
    columns_[3] = columns_[2] + widths_[2];
    widths_[3] = width_ - columns_[3];
    image_x_ = static_cast<i32>(Pipe()->GetWidth() * inset);
    image_y_ = static_cast<i32>(double(top_) * Pipe()->GetHeight() +
                               .5 * (double(height_) * Pipe()->GetHeight() - image_height_));
}

void mmCompCRPlayer::SetPosition(mmTextNode* text, i32 line, f32 y)
{
    const char* labels[] = {side_.get(), name_.get(), points_.get(), vehicle_.get()};
    for (i32 i = 0; i < 4; ++i)
    {
        text->SetString(line + i, LOC_TEXT(labels[i]));
        text->SetTextPosition(line + i, columns_[i], y);
    }
}

void mmCompCRPlayer::SetGeometry(f32 x, f32 y, f32 w, f32 h)
{
    left_ = x;
    top_ = y;
    width_ = w;
    height_ = h;
    SetSubwidgetGeometry();
}

void mmCompCRPlayer::Cull()
{
    if (icon_ && frame_ >= 0 && frame_ <= 2)
        Pipe()->CopyBitmap(image_x_, image_y_ + frame_height_, icon_, 0, frame_ * frame_height_,
                           image_width_, frame_height_);
}
"""
