"""Local Open1560 team, event and vehicle selection from the supplied 1560 sources."""

from hashlib import sha256
import re


SOURCES = ("mmui/racebase.cpp", "mmui/vselect.cpp", "mmeffects/vehform.cpp")


def _race(source):
    marker = '    u8 gapF90[0x4];'
    if source.count(marker) != 1:
        raise ValueError("Unexpected RaceMenu layout")
    return source.replace(marker, '    i32 field_F90;')


def _vehicle(source):
    marker = '    u8 gap90[0xD8];'
    if source.count(marker) != 1:
        raise ValueError("Unexpected VehicleSelectBase layout")
    return source.replace(marker, """    i32 car_;
    u8 gap94[8];
    i32 picked_car_;
    i32 auto_transmission_;
    i32 last_unlocked_;
    i32 showcase_;
    string car_names_;
    string lock_names_;
    u8 gapBC[0xC];
    Ptr<class Card2D> backdrop_;
    Ptr<class asDofCS[]> rotations_;
    u8 gapD0[4];
    UIBMLabel* lock_label_;
    UIBMLabel* lock_icon_;
    Ptr<class mmVehicleForm[]> forms_;
    Ptr<f32[]> field_of_view_;
    Ptr<i32[]> colors_;
    u8 gapE8[0x10];
    UISlider* realism_;
    u8 gapFC[4];
    UITextDropdown* color_list_;
    f32 view_x_, stats_x_, view_y_, view_w_, stats_w_, view_h_;
    f32 left_, top_, row_height_;
    Ptr<UISlider*[]> stat_bars_;
    Ptr<f32[]> vehicle_stats_;
    f32 stats_[4] {};
    f32 stat_min_[4], stat_max_[4];
    Ptr<class AudSound> title_sound_;
    i32 label_skill_;""")


def _garage(source):
    marker = "    u8 gap168[0x1C];"
    if source.count(marker) != 1:
        raise ValueError("Unexpected Vehicle layout")
    return source.replace(marker, """    u8 gap168[0x14];
    i32 submenu_ {};
    UIBMButton* play_;""")


def _form(source):
    anchor = "    i32 color_index_ {};"
    if source.count(anchor) != 1:
        raise ValueError("Unexpected mmVehicleForm layout")
    return source.replace(anchor, "    friend class VehicleSelectBase;\n" + anchor)


PORTS = {
    "mmui/vehicle.h": ("2b75760c98a4897a51810163c393194c4cce1f0b1a4b6aa4599287c617f4a4e1", _garage),
    "mmui/race.h": ("91e36ea07e09bdf7aa0e704418a593ae9a067f4e89c6d67bd095a7f75f72f451", _race),
    "mmeffects/vehform.h": ("17107d8e856c7ff4f727c6ff0b97d9395626d4d5c20239889fceae2f70dfca69", _form),
    "mmui/vselect.h": ("b3d9eea98491bb11d4190b1d7a4bfcfc5eb2fc63727a26ad3d07d5cfa7b3619a", _vehicle),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 selection assembly")
    cpp = HEADERS + TEAM + RACE + VEHICLE + STATS + RACE_SETUP + GARAGE + FORM
    labels = set(re.findall(r"\$(asc_[0-9A-F]+)", cpp))
    values = dict(re.findall(r"^(asc_[0-9A-F]+) db '([A-Za-z0-9_% *|:(),.]+)',0$", assembly, re.M))
    if not labels.issubset(values):
        raise ValueError(f"Missing selection labels {sorted(labels - values.keys())}")
    for label in labels:
        cpp = cpp.replace("$" + label, values[label])
    return cpp


HEADERS = r"""
#include <algorithm>
#include <cstdio>
#include <cstring>
#include "agi/pipeline.h"
#include "agi/rsys.h"
#include "agiworld/getmesh.h"
#include "agiworld/meshlight.h"
#include "agiworld/texsort.h"
#include "arts7/sim.h"
#include "arts7/view.h"
#include "arts7/cullmgr.h"
#include "eventq7/event.h"
#include "eventq7/keys.h"
#include "agiworld/meshset.h"
#include "arts7/camera.h"
#include "arts7/dof.h"
#include "mmaudio/sound.h"
#include "mmeffects/vehform.h"
#include "mmwidget/bm_label.h"
#include "mmcityinfo/state.h"
#include "mmcityinfo/playerdata.h"
#include "mmeffects/card2d.h"
#include "mmui/vehicle.h"
#include "mmcityinfo/citylist.h"
#include "mmeffects/mmtext.h"
#include "mmui/race.h"
#include "mmwidget/icon.h"
#include "mmwidget/slider.h"
#include "mmwidget/textroller2.h"
#include "mmcityinfo/vehlist.h"
#include "mmui/cr_settings.h"
#include "mmui/racebase.h"
#include "mmui/vselect.h"
#include "mmwidget/bm_button.h"
#include "mmwidget/manager.h"
#include "mmwidget/textdrop.h"
"""


TEAM = r"""
void CRSettings::SetTeamWidget()
{
    team_ = MMSTATE.CRIsRobber;
}

void CRSettings::SetTeamWidgets()
{
    if (MMSTATE.CRGameClass == mmCRGameClass::FreeForAll)
    {
        blue_team_->TurnOff();
        red_team_->TurnOff();
        return;
    }
    blue_team_->TurnOn();
    red_team_->TurnOn();
    static char cop[] = "$asc_640B98", robber[] = "$asc_640BA0";
    static char blue[] = "$asc_640BAC", red[] = "$asc_640BB8";
    const bool roles = MMSTATE.CRGameClass == mmCRGameClass::CopsRobbers;
    blue_team_->LoadBitmap(roles ? cop : blue);
    red_team_->LoadBitmap(roles ? robber : red);
}
"""


RACE = r"""
void RaceMenuBase::WidgetOnOff(i32 on, uiWidget* widget)
{
    if (widget)
    {
        if (on) widget->TurnOn();
        else widget->TurnOff();
    }
}

void RaceMenuBase::SetRW()
{
    const bool all = MMSTATE.UnlockAllRaces == 1;
    const auto available = [all](i32 mask) {
        // x86 variable shifts use the low five bits, including on invalid event IDs.
        return (static_cast<u32>(mask) & (1u << (MMSTATE.EventId & 31))) != 0 || all;
    };
    bool locked = true;
    if (race_type_ >= 0 && race_type_ <= 4)
    {
        WidgetOnOff(0, lap_widget_);
        if (race_type_ != 0) WidgetOnOff(0, blitz_widget_);
        if (race_type_ != 4) WidgetOnOff(0, opponent_widget_);
        WidgetOnOff(race_type_ == 4, team_widget_);
        WidgetOnOff(race_type_ == 4, limit_widget_);
        switch (race_type_)
        {
        case 0:
            locked = !available(blitz_mask_);
            WidgetOnOff(!locked, blitz_widget_);
            break;
        case 1:
            locked = !available(circuit_mask_);
            WidgetOnOff(!locked, lap_widget_);
            WidgetOnOff(!locked, opponent_widget_);
            break;
        case 2:
            locked = !available(checkpoint_mask_);
            break;
        case 3:
            locked = false;
            break;
        }
    }
    if (host_ == 1)
    {
        WidgetOnOff(0, opponent_widget_);
        locked = false;
    }
    environment_->SetReadOnly(locked);
    if (locked) environment_->Kill();
    else environment_->Unkill();
}

void RaceMenuBase::FocusDescription(i32 type)
{
    if (!host_ && type == 4)
        race_type_ = 0;
}

void RaceMenuBase::LapsCallback()
{
    MMSTATE.NumLaps = lap_index_ + 1;
}

void RaceMenuBase::WPCallback()
{
    // Preserve the existing custom range and include the selected solo
    // preset when its count exceeds the amateur course's default.
    i32 count = blitz_.GetNumLaps(MMSTATE.EventId, mmSkillLevel::Amateur);
    if (!host_)
        count = std::max(count, blitz_.GetNumLaps(MMSTATE.EventId, MMSTATE.Difficulty));
    const i32 limit = count > 0 ? count - 1 : 0;
    if (lap_index_ <= 0) lap_index_ = 0;
    else if (lap_index_ >= limit) lap_index_ = limit;
    MMSTATE.NumLaps = lap_index_ + 1;
}

void RaceMenuBase::AICallback()
{
    i32 count = circuit_.GetNumOpponents(MMSTATE.EventId, mmSkillLevel::Amateur);
    if (!host_)
        count = std::max(count, circuit_.GetNumOpponents(MMSTATE.EventId, MMSTATE.Difficulty));
    const i32 limit = count > 0 ? count - 1 : 0;
    if (opponent_index_ <= 0) opponent_index_ = 0;
    else if (opponent_index_ >= limit) opponent_index_ = limit;
    MMSTATE.MaxOpponents = static_cast<f32>(opponent_index_ + 1);
}

void RaceMenuBase::ChangeLocalVals()
{
    switch (MMSTATE.GameMode)
    {
    case mmGameMode::Blitz:
        WidgetOnOff(1, race_list_);
        race_list_->AssignString(MenuMgr()->stringA4);
        race_type_ = 0;
        if (MMSTATE.EventId >= blitz_.GetNumRaces()) MMSTATE.EventId = 0;
        WPCallback();
        break;
    case mmGameMode::Circuit:
        WidgetOnOff(1, race_list_);
        race_list_->AssignString(MenuMgr()->string9C);
        race_type_ = 1;
        if (MMSTATE.EventId >= circuit_.GetNumRaces()) MMSTATE.EventId = 0;
        AICallback();
        lap_index_ = MMSTATE.NumLaps - 1;
        break;
    case mmGameMode::Checkpoint:
        WidgetOnOff(1, race_list_);
        race_list_->AssignString(MenuMgr()->string7C);
        race_type_ = 2;
        break;
    case mmGameMode::Cruise:
        WidgetOnOff(0, race_list_);
        race_type_ = 3;
        break;
    case mmGameMode::CnR:
        WidgetOnOff(0, race_list_);
        race_type_ = 4;
        break;
    default:
        break;
    }
    FocusDescription(race_type_);
}

void RaceMenuBase::SetStateRace()
{
    const i32 event = MMSTATE.EventId;
    const mmGameMode mode = MMSTATE.GameMode;
    if (mode == mmGameMode::Checkpoint || mode == mmGameMode::Blitz || mode == mmGameMode::Circuit)
    {
        auto& data = mode == mmGameMode::Checkpoint ? checkpoint_
                   : mode == mmGameMode::Blitz ? blitz_ : circuit_;
        if (event >= 0 && event < data.GetNumRaces())
        {
            if (mode == mmGameMode::Checkpoint)
                MMSTATE.MaxOpponents = static_cast<f32>(data.GetNumOpponents(event, MMSTATE.Difficulty));
            else if (mode == mmGameMode::Circuit)
            {
                opponent_index_ = data.GetNumOpponents(event, MMSTATE.Difficulty);
                if (!host_ && opponent_index_ > 0)
                    --opponent_index_; // Event tables use counts and the roller uses zero-based indices.
                AICallback();
            }
            MMSTATE.CopDensity = static_cast<f32>(data.GetNumCops(event, MMSTATE.Difficulty));
            MMSTATE.PedDensity = data.GetPedDensity(event, MMSTATE.Difficulty);
            MMSTATE.AmbientDensity = data.GetAmbientDensity(event, MMSTATE.Difficulty);
            MMSTATE.TimeOfDay = static_cast<mmTimeOfDay>(data.GetTimeOfDay(event, MMSTATE.Difficulty));
            MMSTATE.Weather = static_cast<mmWeather>(data.GetWeather(event, MMSTATE.Difficulty));
            if (mode == mmGameMode::Blitz)
            {
                lap_index_ = data.GetNumLaps(event, MMSTATE.Difficulty);
                if (!host_ && lap_index_ > 0)
                    --lap_index_;
                WPCallback();
            }
            else if (mode == mmGameMode::Circuit)
                MMSTATE.NumLaps = data.GetNumLaps(event, MMSTATE.Difficulty);
            MMSTATE.TimeLimit = data.GetTimeLimit(event, MMSTATE.Difficulty);
            if (mode == mmGameMode::Checkpoint) MMSTATE.NumLaps = 1;
            MMSTATE.RaceDifficulty = data.GetDifficulty(event, MMSTATE.Difficulty);
            if (mode == mmGameMode::Circuit) lap_index_ = MMSTATE.NumLaps - 1;
            if (mode == mmGameMode::Checkpoint)
            {
                race_list_->SetDisabledMask(MMSTATE.UnlockAllRaces ? 0 : ~progress_mask_);
                race_list_->SetValue(MMSTATE.EventId);
            }
            else race_list_->SetDisabledMask(0);
        }
        UsesLobby(1);
    }
    else if (mode == mmGameMode::Cruise)
    {
        MMSTATE.PedDensity = 0.25f;
        MMSTATE.AmbientDensity = 0.5f;
        MMSTATE.CopDensity = 1.0f;
        MMSTATE.Weather = mmWeather::Sun;
        MMSTATE.TimeOfDay = mmTimeOfDay::Noon;
        UsesLobby(0);
    }
    else
    {
        race_list_->SetDisabledMask(-1);
        UsesLobby(0);
    }
    SetRW();
    weather_index_ = static_cast<i32>(MMSTATE.Weather) + 1;
    time_index_ = static_cast<i32>(MMSTATE.TimeOfDay) + 1;
}

void RaceMenuBase::SyncRaceState()
{
    // Retail table sym_4A7738 maps game modes to UI order before either callback.
    switch (MMSTATE.GameMode)
    {
    case mmGameMode::Blitz: race_type_ = 0; break;
    case mmGameMode::Circuit: race_type_ = 1; break;
    case mmGameMode::Checkpoint: race_type_ = 2; break;
    case mmGameMode::Cruise: race_type_ = 3; break;
    case mmGameMode::CnR: race_type_ = 4; break;
    default: break;
    }
    SetStateRace();
    ChangeLocalVals();
}
"""


VEHICLE = r"""
i32 VehicleSelectBase::CurrentVehicleIsLocked()
{
    return car_ < 0 || car_ >= VehicleListPtr->NumVehicles || VehicleListPtr->GetVehicleInfo(car_)->IsLocked;
}

void VehicleSelectBase::FillStats()
{
    if (car_ >= 0 && car_ < VehicleListPtr->NumVehicles)
        for (i32 i = 0; i < 4; ++i) stats_[i] = vehicle_stats_[car_ * 4 + i];
}

void VehicleSelectBase::AllSetCar(char* name, i32 color)
{
    if (!VehicleListPtr->NumVehicles) return;
    const i32 id = VehicleListPtr->GetVehicleID(name);
    if (id != picked_car_)
    {
        picked_car_ = id;
        SetPick(id, 0);
        FillStats();
    }
    if (MMSTATE.CurrentCar >= 0 && MMSTATE.CurrentCar < VehicleListPtr->NumVehicles)
        colors_[MMSTATE.CurrentCar] = color;
}

void VehicleSelectBase::CarMod(i32& id)
{
    const i32 count = VehicleListPtr->NumVehicles;
    if (!count) return;
    if (id < 0) id += count;
    else id %= count;
}

char* VehicleSelectBase::GetCarTitle(i32 id, char* description, i16 speak, string* palette)
{
    // The pinned binary tests the address of IsValid, which is always linked.
    // Keep one shared result as in sym_705840, sized for the owner's full field.
    static char name[sizeof(mmVehInfo::BaseName)];
    auto* info = VehicleListPtr->GetVehicleInfo(id);
    std::snprintf(name, sizeof(name), "$asc_6405BC", info->BaseName);
    if (description)
        std::snprintf(description, sizeof(info->Description), "$asc_6405C0", info->Description);
    if (palette) *palette = info->Colors;
    if (speak && title_sound_)
    {
        title_sound_->ActiveSound = id;
        if (!title_sound_->IsPlaying(0)) title_sound_->PlayOnce(-1.0f, -1.0f);
    }
    return name;
}

void VehicleSelectBase::SetPick(i32 id, i16 speak)
{
    const i32 count = VehicleListPtr->NumVehicles;
    if (count <= 0) return;
    CarMod(id);
    // The retail picker normalizes a second time after CarMod.
    car_ = id < 0 ? id + count : id % count;
    if (car_ < 0) car_ = (car_ % count + count) % count;
    picked_car_ = car_;
    if (CurrentVehicleIsLocked())
    {
        lock_label_->ActivateNode();
        lock_icon_->ActivateNode();
        forms_[car_].color_index_ = -0xDFDFE0;
    }
    else
    {
        last_unlocked_ = car_;
        lock_label_->DeactivateNode();
        lock_icon_->DeactivateNode();
        forms_[car_].color_index_ = 0;
    }
    for (i32 i = 0; i < count; ++i) rotations_[i].DeactivateNode();
    rotations_[car_].delta_ = 1.0f;
    rotations_[car_].ActivateNode();
    MMSTATE.CurrentCar = car_;

    string palette;
    char description[80];
    const char* name = GetCarTitle(car_, description, speak, &palette);
    std::snprintf(MMSTATE.CarName, sizeof(MMSTATE.CarName), "%s", name);
    // The centered title is local scratch in the original SetPick.
    char title[120];
    const auto length = static_cast<i32>(std::strlen(description));
    const i32 pad = length < 32 ? (32 - length) / 2 : 0;
    std::snprintf(title, sizeof(title), "$asc_6405C4", 32 - pad, description, pad, "");
    MenuMgr()->GetCamera()->fov_ = field_of_view_[car_];
    color_list_->AssignString(palette);
    MMSTATE.CurrentColor = colors_[car_];
    FillStats();
}

void VehicleSelectBase::SetLastUnlockedVehicle()
{
    i32 id = last_unlocked_;
    if (id < 0)
    {
        id = 0;
        const i32 count = VehicleListPtr->NumVehicles;
        while (id < count && VehicleListPtr->GetVehicleInfo(id)->IsLocked) ++id;
        if (id == count) return;
    }
    SetPick(id, 1);
}

void VehicleSelectBase::IncCar() { SetPick(car_ + 1, 1); }
void VehicleSelectBase::DecCar() { SetPick(car_ - 1, 1); }
void VehicleSelectBase::TDPickCB() { SetPick(picked_car_, 1); }
void VehicleSelectBase::SetShowcaseFlag() { showcase_ = 1; }
void VehicleSelectBase::ColorCB()
{
    if (car_ >= 0 && car_ < VehicleListPtr->NumVehicles) colors_[car_] = MMSTATE.CurrentColor;
}

void VehicleSelectBase::IncColor()
{
    if (car_ < 0 || car_ >= VehicleListPtr->NumVehicles) return;
    char description[80];
    string palette;
    GetCarTitle(car_, description, 0, &palette);
    if (++colors_[car_] >= palette.NumSubStrings()) colors_[car_] = 0;
    MMSTATE.CurrentColor = colors_[car_];
}

void VehicleSelectBase::DecColor()
{
    if (car_ < 0 || car_ >= VehicleListPtr->NumVehicles) return;
    char description[80];
    string palette;
    GetCarTitle(car_, description, 0, &palette);
    if (--colors_[car_] < 0) colors_[car_] = palette.NumSubStrings() - 1;
    MMSTATE.CurrentColor = colors_[car_];
}
"""


RACE_SETUP = r"""
namespace {
void loadRaceTable(mmRaceData& table, const char* directory, const char* file)
{
    char path[80];
    std::snprintf(path, sizeof(path), "%s\\%s", directory, file);
    table.Load(path);
}

UIIcon* raceIcon(uiWidget* widget, char* name, f32 dx, f32 dy)
{
    auto* icon = new UIIcon();
    widget->AdoptChild(Ptr<asNode>(icon));
    icon->Init(name, widget->X - dx, widget->Y - dy);
    return icon;
}
}

RaceMenuBase::RaceMenuBase(i32 id) : UIMenu(id)
{
    const char* directory = CityListPtr->GetCurrentCity()->RaceDir;
    loadRaceTable(checkpoint_, directory, "mmracedata");
    loadRaceTable(blitz_, directory, "mmblitzdata");
    loadRaceTable(circuit_, directory, "mmcircuitdata");
    opponent_widget_ = nullptr;
    traffic_slider_ = cop_slider_ = nullptr;
    team_widget_ = limit_widget_ = nullptr;
    max_players_ = 8;
}

RaceMenuBase::~RaceMenuBase() = default;

RaceMenu::RaceMenu(i32 id) : RaceMenuBase(id)
{
    AssignName(LOC_TEXT("$asc_641010"));
    progress_mask_ = blitz_mask_ = circuit_mask_ = checkpoint_mask_ = field_F90 = 0;
    Init(0);
    AddBMButton(9999, "$asc_641024", field_60, field_64, 5);
}

i32 RaceMenuBase::IsEnvEnabled()
{
    return !environment_->IsKilled();
}

void RaceMenuBase::GameCallback()
{
    constexpr mmGameMode modes[] = {mmGameMode::Blitz, mmGameMode::Circuit, mmGameMode::Checkpoint,
                                    mmGameMode::Cruise, mmGameMode::CnR};
    if (race_type_ >= 0 && race_type_ < 5)
        MMSTATE.GameMode = modes[race_type_];
    MMSTATE.EventId = 0;
    SetStateRace();
    ChangeLocalVals();
}

void RaceMenuBase::CityChange()
{
    const auto* city = CityListPtr->GetCurrentCity();
    const auto update = [this, city](i32 index, mmRaceData& data, i32 count, const char* file) {
        if (count)
        {
            loadRaceTable(data, city->RaceDir, file);
            mode_buttons_[index]->Unkill();
        }
        else
        {
            mode_buttons_[index]->Kill();
            if (race_type_ == index) race_type_ = 3;
        }
    };
    update(2, checkpoint_, city->CheckpointCount, "mmracedata");
    update(1, circuit_, city->CircuitCount, "mmcircuitdata");
    update(0, blitz_, city->BlitzCount, "mmblitzdata");
    on_city_setup_.Call();
    GameCallback();
}

void RaceMenuBase::Init(i32 host)
{
    host_ = host != 0;
    const f32 left = UI_LEFT_MARGIN, w = WIDGET_WIDTH, h = WIDGET_HEIGHT;
    const f32 right = static_cast<f32>(w + left + 0.1);
    race_type_ = mode_index_ = time_index_ = weather_index_ = opponent_index_ = 0;
    lap_index_ = 3;
    opponent_widget_ = nullptr;
    mode_buttons_.reset(new UIBMButton*[5] {});
    const char* modes[] = {"$asc_6411D4", "$asc_6411E0", "$asc_6411EC", "$asc_6411F8", "$asc_641204"};
    f32 y = .05f;
    f32 step = 0;
    for (i32 i = 0; i < (host_ ? 5 : 4); ++i)
    {
        mode_buttons_[i] = AddBMButton(-1, modes[i], left, y, 6, [this] { GameCallback(); },
                                      &race_type_, i, 0, [this, i] { FocusDescription(i); });
        if (i == 0) step = mode_buttons_[0]->GetScreenHeight();
        if (i == 2) SetFocusWidget(-1);
        if (i < (host_ ? 4 : 3)) y += step;
    }
    y = static_cast<f32>(y + .1);

    const i32 font = MenuMgr()->field_C8;
    auto* laps = AddTextRoller2(2, LOC_TEXT("$asc_641210"), &lap_index_, left, y, w, h,
                                MenuMgr()->string8C, 0, 10, -1, font, [this] { LapsCallback(); });
    lap_widget_ = laps;
    static char hostLaps[] = "$asc_641218", raceLaps[] = "$asc_641224";
    static char hostPoints[] = "$asc_64123C", racePoints[] = "$asc_641250";
    const f32 dx = host_ ? .02f : .20625f, dy = host_ ? .03125f : -.010416667f;
    lap_icon_ = raceIcon(laps, host_ ? hostLaps : raceLaps, dx, dy);
    MenuMgr()->AddBrackets(bracket_icons_[0], bracket_icons_[1], laps, .02f, 0);

    blitz_widget_ = AddTextRoller2(3, LOC_TEXT("$asc_641230"), &lap_index_, left, y, w, h,
                                   MenuMgr()->string8C, 0, 10, -1, font, [this] { WPCallback(); });
    blitz_icon_ = raceIcon(blitz_widget_, host_ ? hostPoints : racePoints, dx, dy);
    MenuMgr()->AddBrackets(bracket_icons_[2], bracket_icons_[3], blitz_widget_, .02f, 0);

    if (!host_)
    {
        opponent_widget_ = AddTextRoller2(4, LOC_TEXT("$asc_641264"), &opponent_index_,
            left + w, y + laps->field_84, w * (1.0f / 3.0f), h, MenuMgr()->string94,
            0, 10, -1, font, [this] { AICallback(); });
        static char opponents[] = "$asc_641270";
        opponent_icon_ = raceIcon(opponent_widget_, opponents, dx, dy);
        MenuMgr()->AddBrackets(bracket_icons_[4], bracket_icons_[5], opponent_widget_, .02f, 0);
    }

    static char hostFrame[] = "$asc_64127C", raceFrame[] = "$asc_64128C", title[] = "$asc_6412A8";
    race_list_ = AddTextDropdown(0, LOC_TEXT("$asc_64129C"), &MMSTATE.EventId, right, .1f, w, h,
                                 MenuMgr()->string7C, 10, -1, 24, [this] { SetStateRace(); },
                                 host_ ? hostFrame : raceFrame);
    race_icon_ = raceIcon(race_list_, title, .021875f, .04375f);
    MenuMgr()->AddBrackets(bracket_icons_[6], bracket_icons_[7], race_list_, .02f, 0);
    race_text_ = arnew mmTextNode();
    race_text_->Init(right, .2f, w, 4 * h, 1, 1);
    race_text_->AddText(MenuMgr()->GetFont(16), LOC_TEXT(""), 0x30, 0, 0);
    environment_ = AddBMButton(7, "$asc_6412B4", .8f, .4f, 4, nullptr, nullptr, -1, 0);
    environment_->AddToolTip(this, LOC_TEXT("$asc_6412C0"));

    string times("$asc_6412D0"), weather("$asc_641308"), descriptions("$asc_64138C");
    static char tod[] = "$asc_6412FC", skies[] = "$asc_641334", types[] = "$asc_6413C8";
    AddBMLabel(-1, tod, &times, .5f, .35f, reinterpret_cast<i32*>(&MMSTATE.TimeOfDay));
    AddBMLabel(-1, skies, &weather, .5f, .5f, reinterpret_cast<i32*>(&MMSTATE.Weather));

    y = .6f;
    const auto density = [this, h](i32 id, LocString* label, f32* value, f32 pos) {
        auto* slider = AddSlider(id, label, value, .4f, pos, WIDGET_WIDTH, h, 0, 1, 11, 0, 20, 0, nullptr);
        slider->SetReadWrite(0);
        return slider;
    };
    if (!host_)
    {
        traffic_slider_ = density(9, LOC_TEXT("$asc_641344"), &MMSTATE.AmbientDensity, .6f);
        cop_slider_ = density(10, LOC_TEXT("$asc_641354"), &MMSTATE.CopDensity, .7f);
        y = .8f;
    }
    ped_slider_ = density(11, LOC_TEXT("$asc_641360"), &MMSTATE.PedDensity, y);
    y = static_cast<f32>(y + .1);
    if (host_)
    {
        AddTextField(-1, LOC_TEXT("$asc_641374"), session_name_, .4f, y, WIDGET_WIDTH, h, 8, 1, 183, 24, 0, nullptr);
        y = static_cast<f32>(y + .2);
        AddTextRoller2(-1, LOC_TEXT("$asc_641380"), &max_players_, .4f, y, WIDGET_WIDTH, h,
                       MenuMgr()->string94, 0, 10, -1, font, nullptr);
    }
    AddBMLabel(-1, types, &descriptions, .4844f, .25f, &race_type_);
    city_button_ = AddBMButton(8, "$asc_6413D8", left, y + step, 4, nullptr, nullptr, -1, 0);
    if (CityListPtr->NumCities < 2) city_button_->Kill();
    field_B4 = 0;
    SetBstate(0);
    if (!blitz_.GetNumRaces()) mode_buttons_[0]->Kill();
    if (!circuit_.GetNumRaces()) mode_buttons_[1]->Kill();
    ChangeLocalVals();
    CityChange();
}
"""


STATS = r"""
i32 VehicleSelectBase::LoadStats(char*)
{
    for (i32 i = 0; i < VehicleListPtr->NumVehicles; ++i)
    {
        const auto* info = VehicleListPtr->GetVehicleInfo(i);
        if (info->Valid)
            AssignVehicleStats(i, static_cast<f32>(static_cast<u32>(info->Horsepower)),
                                  static_cast<f32>(static_cast<u32>(info->TopSpeed)),
                                  static_cast<f32>(static_cast<u32>(info->Mass)),
                                  static_cast<f32>(static_cast<u32>(info->Durability)));
    }
    return 1;
}

void VehicleSelectBase::AssignVehicleStats(i32 car, f32 power, f32 speed, f32 mass, f32 durability)
{
    if (car < 0 || car >= VehicleListPtr->NumVehicles) return;
    // The call passes mass before durability. The bars display durability first.
    const f32 values[] = {power, speed, durability, mass};
    for (i32 i = 0; i < 4; ++i)
    {
        const f32 value = values[i];
        vehicle_stats_[car * 4 + i] = value;
        const f32 high = value * 1.1f, low = value * .5f;
        if (stat_max_[i] <= high) stat_max_[i] = high;
        if (stat_min_[i] >= low) stat_min_[i] = low;
    }
}
"""


GARAGE = r"""
VehicleSelectBase::VehicleSelectBase(i32 id) : UIMenu(id)
{
    const i32 count = VehicleListPtr->NumVehicles;
    title_sound_ = arnew AudSound(AudSound::GetSoft2DFlags(), count, -1);
    for (i32 i = 0; i < count; ++i)
    {
        auto* info = VehicleListPtr->GetVehicleInfo(i);
        if (!info->Valid) continue;
        char name[80];
        std::snprintf(name, sizeof(name), "$asc_6404B0", info->BaseName);
        title_sound_->Load(name, i);
        title_sound_->SetVolume(.91f, -1);
    }
    vehicle_stats_.reset(new f32[count * 4] {});
    for (i32 i = 0; i < 4; ++i)
    {
        stat_min_[i] = 1000000.0f;
        stat_max_[i] = 0;
    }
    last_unlocked_ = -1;
    showcase_ = 0;
}

VehicleSelectBase::~VehicleSelectBase()
{
    // Forms unlink from rotations, then rotations unlink from the menu.
    forms_.reset();
    rotations_.reset();
    title_sound_.reset();
}

Vehicle::Vehicle(i32 id) : VehicleSelectBase(id)
{
    AssignName(LOC_TEXT("$asc_64105C"));
    static char stats[] = "$asc_641068";
    LoadStats(stats);
    InitCarSelection(1, 34.0f / 640, 175.0f / 480, 290.0f / 640, 216.0f / 480);
    play_ = AddBMButton(9999, "$asc_641078", field_60, field_64, 5, nullptr, nullptr, -1, 10);
    SetBstate(0);
}

void Vehicle::SetSubMenu(i32 submenu)
{
    submenu_ = submenu != 0;
    SetSubMenuButtons();
}

void Vehicle::SetSubMenuButtons()
{
    if (submenu_) play_->TurnOff();
    else play_->TurnOn();
}

void Vehicle::PreSetup() { VehicleSelectBase::PreSetup(); }
void Vehicle::PostSetup() { VehicleSelectBase::PostSetup(); }

void VehicleSelectBase::SetLockedLabel()
{
    label_skill_ = MMCURRPLAYER.Difficulty;
    const char* prefix = label_skill_ ? "$asc_6405D0" : "$asc_6405CC";
    lock_names_ = "";
    for (i32 i = 0; i < VehicleListPtr->NumVehicles; ++i)
    {
        if (i) lock_names_ += '|';
        char name[64];
        std::snprintf(name, sizeof(name), "$asc_6405D4", prefix,
                      VehicleListPtr->GetVehicleInfo(i)->BaseName);
        lock_names_ += name;
    }
    lock_label_->SetBitmapName(&lock_names_);
}

void VehicleSelectBase::InitCarSelection(i32, f32 x, f32 y, f32 width, f32 height)
{
    view_x_ = left_ = x;
    view_y_ = y;
    view_w_ = width;
    view_h_ = height;
    const double right = double(width) + x + .05;
    stats_x_ = static_cast<f32>(right);
    stats_w_ = static_cast<f32>(.95 - right);
    top_ = static_cast<f32>(1.0 - (double(y) + height));
    row_height_ = .05f;
    picked_car_ = car_ = 0;

    const i32 count = VehicleListPtr->NumVehicles;
    rotations_.reset(new asDofCS[count]);
    forms_.reset(new mmVehicleForm[count]);
    field_of_view_.reset(new f32[count] {});
    colors_.reset(new i32[count] {});
    for (i32 i = 0; i < count; ++i)
        if (VehicleListPtr->GetVehicleInfo(i)->IsLocked) forms_[i].color_index_ = -0xDFDFE0;

    const auto buttonY = [this] { return static_cast<f32>(top_ + view_h_ - 24.0 / Pipe()->GetHeight()); };
    const auto buttonX = [this] { return static_cast<f32>(left_ + view_w_ - 24.0 / Pipe()->GetWidth()); };
    AddBMButton(-1, "$asc_6404BC", left_, buttonY(), 3, [this] { DecCar(); });
    AddBMButton(-1, "$asc_6404C8", buttonX(), buttonY(), 3, [this] { IncCar(); });
    backdrop_ = arnew Card2D();
    backdrop_->Init(MenuMgr()->GetCamera(), view_x_, top_, view_w_, view_h_, .75f);
    backdrop_->SetColor(Vector4(0, 0, 0, 1));
    string names("$asc_6404D4");
    static char sign[] = "$asc_6404DC", text[] = "$asc_6404E8";
    const f32 center = top_ + view_h_ * .5f;
    lock_icon_ = AddBMLabel(-1, sign, &names, .02f, center, &MMSTATE.CurrentCar);
    lock_label_ = AddBMLabel(-1, text, &names, .02f, center, &MMSTATE.CurrentCar);
    SetLockedLabel();

    static char high[] = "$asc_640504", shadow[] = "$asc_6404F8";
    for (i32 i = 0; i < count; ++i)
    {
        char name[80];
        std::snprintf(name, sizeof(name), "$asc_6404F4", GetCarTitle(i, nullptr, 0, nullptr));
        auto& model = forms_[i];
        model.SetShape(name, high, shadow, nullptr);
        if (model.vehicle_mesh_)
            field_of_view_[i] = static_cast<f32>(model.vehicle_mesh_->Radius * 0.1631799163179916);
        model.color_pointer = &colors_[i];
        auto& turntable = rotations_[i];
        turntable.AddChild(&model);
        turntable.axis_ = Vector3(0, 1, 0);
        turntable.offset_ = Vector3(0, 12, 24);
        turntable.delta_ = 0;
        Vector3 direction(0, 1, 0);
        direction.Rotate(.7853981633974483f, 'x');
        AddChild(&turntable);
        turntable.delta_ = 1;
        turntable.DeactivateNode();
    }

    MenuMgr()->menu_cs_->polar_ = {40, 0, .4f, 0};
    MenuMgr()->menu_cs_->offset_ = {0, 2.3f, 0};
    color_list_ = AddTextDropdown(-1, LOC_TEXT("$asc_640510"), &MMSTATE.CurrentColor,
                                 view_x_, top_ + view_h_, view_w_, WIDGET_HEIGHT, string("$asc_640508"),
                                 1, 0, 10, [this] { ColorCB(); }, nullptr);
    AddBMButton(-1, "$asc_64051C", left_, buttonY(), 3, [this] { DecColor(); });
    AddBMButton(-1, "$asc_640528", buttonX(), buttonY(), 3, [this] { IncColor(); });

    names = "";
    for (i32 i = 0; i < count; ++i)
    {
        char title[80];
        GetCarTitle(i, title, 0, nullptr);
        if (i) names += '|';
        names += title;
    }
    AddTextDropdown(-1, LOC_TEXT("$asc_64053C"), &picked_car_, left_,
                    static_cast<f32>(top_ - (WIDGET_HEIGHT + .5 * MenuMgr()->field_D4)),
                    view_w_, row_height_, names, 10, 0, 20, [this] { TDPickCB(); }, nullptr);
    SetFocusWidget(-1);

    string descriptions;
    for (i32 i = 0; i < count; ++i)
    {
        if (i) descriptions += '|';
        char name[64];
        std::snprintf(name, sizeof(name), "$asc_640548", VehicleListPtr->GetVehicleInfo(i)->BaseName);
        descriptions += name;
    }
    static char detail[] = "$asc_640550";
    AddBMLabel(-1, detail, &descriptions, .3f, .802f, &MMSTATE.CurrentCar);
    if (count)
    {
        SetPick(MMSTATE.CurrentCar, 0);
        colors_[MMSTATE.CurrentCar] = MMSTATE.CurrentColor;
        std::snprintf(MMSTATE.CarName, sizeof(MMSTATE.CarName), "%s", GetCarTitle(car_, nullptr, 0, nullptr));
    }

    stat_bars_.reset(new UISlider*[4] {});
    LocString* labels[] = {LOC_TEXT("$asc_640560"), LOC_TEXT("$asc_64056C"),
                           LOC_TEXT("$asc_640578"), LOC_TEXT("$asc_640584")};
    f32 pos = top_;
    for (i32 i = 0; i < 4; ++i)
    {
        stat_bars_[i] = AddSlider(-1, labels[i], &stats_[i], stats_x_, pos, stats_w_, WIDGET_HEIGHT,
                                  stat_min_[i], stat_max_[i], 30, 0, 20, 0, nullptr);
        pos = static_cast<f32>(pos + .1);
    }
    for (i32 i = 0; i < 4; ++i) stat_bars_[i]->SetReadWrite(0);
    realism_ = AddSlider(-1, LOC_TEXT("$asc_64058C"), &MMSTATE.PhysicsRealism,
                         stats_x_, pos, stats_w_, WIDGET_HEIGHT, 0, 1, 30, 0, 20, 0, nullptr);
    AddBMButton(50, "$asc_64059C", stats_x_, static_cast<f32>(pos + .1), 4,
                [this] { SetShowcaseFlag(); }, nullptr, -1, 0);
    // b32 is bool in the standalone engine. Give the i32 button its own cell.
    auto_transmission_ = MMSTATE.AutoTransmission;
    AddBMButton(-1, "$asc_6405A8", .3f, .9f, 6, [this] {
        MMSTATE.AutoTransmission = auto_transmission_ != 0;
    }, &auto_transmission_, -1, 0);
    FillStats();
    SetBstate(0);
}

void VehicleSelectBase::PreSetup()
{
    auto_transmission_ = MMSTATE.AutoTransmission;
    if (label_skill_ != MMCURRPLAYER.Difficulty) SetLockedLabel();
    if (!VehicleListPtr->NumVehicles) return;
    rotations_[car_].ActivateNode();
    MenuMgr()->GetCamera()->SetViewport(view_x_, view_y_, view_w_, view_h_, 1);
    if (CurrentVehicleIsLocked() && !showcase_) SetLastUnlockedVehicle();
    showcase_ = 0;
    if (title_sound_)
    {
        title_sound_->ActiveSound = car_;
        if (!title_sound_->IsPlaying(0)) title_sound_->PlayOnce(-1, -1);
    }
    if (MMSTATE.CurrentCar >= 0 && MMSTATE.CurrentCar < VehicleListPtr->NumVehicles)
        MMSTATE.CurrentColor = colors_[MMSTATE.CurrentCar];
    color_list_->SetValue(MMSTATE.CurrentColor);
}

void VehicleSelectBase::PostSetup()
{
    if (VehicleListPtr->NumVehicles) rotations_[car_].DeactivateNode();
}

void VehicleSelectBase::Update()
{
    UIMenu::Update();
    const auto* queue = eqEventHandler::SuperQ;
    if (!queue) return;
    if (queue->key_states_[EQ_KEY_Z])
        MenuMgr()->GetCamera()->fov_ = static_cast<f32>(MenuMgr()->GetCamera()->fov_ - .01);
    else if (queue->key_states_[EQ_KEY_X])
        MenuMgr()->GetCamera()->fov_ = static_cast<f32>(MenuMgr()->GetCamera()->fov_ + .01);
    if (car_ < 0 || car_ >= VehicleListPtr->NumVehicles || !forms_[car_].vehicle_mesh_) return;
    if (queue->key_states_[EQ_KEY_D]) forms_[car_].damage_.Reset(1);
    else if (queue->key_states_[EQ_KEY_R]) forms_[car_].damage_.Reset(0);
}
"""


FORM = r"""
void (*mmVehicleForm::Lighter)(u8*, u32*, u32*, agiMeshSet*) = agiMeshLighterTriple;
agiTexDef* mmVehicleForm::SphMapTex {};

void mmVehicleForm::SetShape(char* name, char* body, char* shadow, Vector3* offset)
{
    constexpr i32 flags = MESH_SET_KEEP_LOADED | MESH_SET_UV | MESH_SET_NORMAL | MESH_SET_CPV;
    vehicle_mesh_ = GetMeshSet(name, body, offset, flags);
    if (!vehicle_mesh_)
    {
        Errorf("$asc_64A34C", name, body);
        return;
    }
    damage_.Init(vehicle_mesh_);
    shadow_mesh_ = GetMeshSet(name, shadow, offset, flags);
}

void mmVehicleForm::Cull()
{
    CullMgr()->current_camera_->SetWorld(*Sim()->GetCurrentMatrix());
    agiMeshLighterUpdateColors();
    auto* mesh = damage_.mesh_;
    if (!vehicle_mesh_ || !mesh || !shadow_mesh_) return;
    // IsFullyResident indexes Textures directly. Keep the previous paint
    // variant while a requested one is unavailable or outside this mesh.
    if (color_pointer && *color_pointer >= 0 && *color_pointer < mesh->VariationCount &&
        mesh->IsFullyResident(*color_pointer))
        draw_color_ = static_cast<u32>(*color_pointer);
    if (draw_color_ >= mesh->VariationCount || !mesh->IsFullyResident(draw_color_) ||
        !shadow_mesh_->VariationCount || !shadow_mesh_->IsFullyResident(0)) return;
    const u32 flags = MESH_DRAW_VARIANT(draw_color_) | MESH_DRAW_DYNTEX | MESH_DRAW_CLIP;
    agiCurState.SetZWrite(true);
    agiCurState.SetZEnable(true);
    if (agiCurState.GetSoftwareRendering())
    {
        agiCurState.SetStippledAlpha(true);
        shadow_mesh_->DrawColor(0x80FFFFFFu, MESH_DRAW_CLIP);
        agiCurState.SetStippledAlpha(false);
    }
    else
        shadow_mesh_->Draw(MESH_DRAW_CLIP);
    TexSorter()->Cull(1);

    // The mesh is shared. Only this preview uses the instance's surface map.
    auto* previous = mesh->TextureIndices;
    mesh->TextureIndices = damage_.surfaces_;
    if (color_index_)
        mesh->DrawColor(static_cast<u32>(color_index_), flags);
    else if (SphMapTex)
        mesh->DrawLitSph(Lighter, SphMapTex, flags);
    else if (agiCurState.GetSoftwareRendering())
        mesh->Draw(flags);
    else
        mesh->DrawLit(Lighter, flags, nullptr);
    mesh->TextureIndices = previous;
    TexSorter()->Cull(1);
}
"""
