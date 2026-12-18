"""City and race environment popups from the supplied Open1560 menu code."""

from hashlib import sha256
import re


def _layout(size, fields):
    marker = "u8 gapC0[" + size + "];"

    def patch(source):
        if source.count(marker) != 1:
            raise ValueError("Unexpected city dialog layout")
        return source.replace(marker, fields)
    return patch


PORTS = {
    "mmui/dlg_city.h": ("0d5b42920f53b022104a6a30d223f6f67b7c30f429cd70be3a2cc83adc499d52",
        _layout("0xC", """string names_;
    i32 selected_ {};""")),
    "mmui/dlg_renv.h": ("5c1e35fdc1128c787a94043f6b0fd5dfe8de6488770cdbe00b955cc5fc9126b2",
        _layout("0x30", """UIBMButton* cancel_ {};
    UIBMButton* done_ {};
    Ptr<UIBMButton*[]> choices_;
    UISlider* traffic_ {};
    UISlider* police_ {};
    UISlider* pedestrians_ {};
    i32 time_ {}, weather_ {}, disable_peds_ {};
    f32 cop_density_ {}, ped_density_ {}, traffic_density_ {};""")),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 city dialog assembly")
    labels = dict(re.findall(r"^(asc_640[67][0-9A-F]{2}) db '([A-Za-z0-9_ ]+)',0$", assembly, re.M))
    return re.sub(r"\$(asc_[0-9A-F]+)", lambda match: labels[match[1]], _SOURCE)


_SOURCE = r"""
#include "localize/localize.h"
#include "midtown.h"
#include "mmcityinfo/citylist.h"
#include "mmcityinfo/state.h"
#include "mmui/dlg_city.h"
#include "mmui/dlg_renv.h"
#include "mmwidget/bm_button.h"
#include "mmwidget/manager.h"
#include "mmwidget/slider.h"

// game.asm:195707-196004. The dropdown binds to a tentative index,
// separate from the active city until the Done callback.
Dialog_City::Dialog_City(i32 id, f32 x, f32 y, f32 width, f32 height, char* background)
    : PUMenuBase(id, x, y, width, height, background)
{
    AssignName(LOC_TEXT("$asc_640698"));
    names_.Init(CityList()->NumCities * 20);
    for (i32 i = 0; i < CityList()->NumCities; ++i)
    {
        const char* label = CityList()->GetCityInfo(i)->LocalizedName;
        if (i == 0)
            names_ = label;
        else
        {
            names_ += "|";
            names_ += label;
        }
    }
    AddTextDropdown(-1, LOC_TEXT("$asc_6406B0"), &selected_, .1f, .1f, .8f, .075f,
                    names_, 15, 0, 24, nullptr, nullptr);
    AddBMButton(101, "$asc_6406B8"_xconst, .32f, .04f, 4, [this] { DoneCB(); }, nullptr, -1, 0);
    AddBMButton(100, "$asc_6406C4"_xconst, .49f, .04f, 4, nullptr, nullptr, -1, 0);
    SetBstate(0);
}

Dialog_City::~Dialog_City() = default;

void Dialog_City::PreSetup()
{
    selected_ = CityList()->CurrentCity;
}

void Dialog_City::DoneCB()
{
    if (CityList()->CurrentCity == selected_)
        return;

    CityList()->SetCurrentCity(selected_);
    MenuMgr()->LoadRaceNames();
    const auto& directory = CityList()->GetCurrentCity()->RaceDir;
    static_assert(sizeof(CityName) == sizeof(directory));
    i32 i = 0;
    for (; i < i32(sizeof(CityName)) - 1 && directory[i]; ++i)
        CityName[i] = directory[i];
    CityName[i] = '\0';
}

// game.asm:196179-196725. The popup uses one-based choices and stores
// zero-based time and weather values in the shared state.
Dialog_RaceEnvironment::Dialog_RaceEnvironment(i32 id, f32 x, f32 y, f32 width, f32 height, char* background)
    : PUMenuBase(id, x, y, width, height, background)
{
    SetBstate(0);
    AssignName(LOC_TEXT("$asc_64070C"));
    choices_ = arnewa UIBMButton*[8];
    constexpr f32 columns[] = {.1f, .26f, .42f, .58f};
    const char* names[] = {"$asc_640720", "$asc_64072C", "$asc_640738", "$asc_640744",
                           "$asc_640750", "$asc_64075C", "$asc_640768", "$asc_640774"};
    f32 row = .2f;
    for (i32 i = 0; i < 8; ++i)
    {
        if (i == 4)
            row = f32(double(choices_[3]->GetScreenHeight()) / menu_height_ + .2f + .1);
        choices_[i] = AddBMButton(i < 4 ? i + 1 : i + 2, const_cast<char*>(names[i]), columns[i % 4],
                                  row, 5, nullptr, i < 4 ? &time_ : &weather_, i % 4 + 1,
                                  i < 4 ? i + 5 : i - 3);
        choices_[i]->AddToolTip(this, AngelReadString(333 + i));
    }

    traffic_ = AddSlider(10, LOC_TEXT("$asc_640780"), &traffic_density_, .58f, y, WIDGET_WIDTH,
                         height, 0, 1, 11, 0, 20, 0, nullptr);
    y += .6f;
    police_ = AddSlider(11, LOC_TEXT("$asc_640790"), &cop_density_, .58f, y, WIDGET_WIDTH,
                        height, 0, 1, 11, 0, 20, 0, nullptr);
    y += .6f;
    pedestrians_ = AddSlider(12, LOC_TEXT("$asc_64079C"), &ped_density_, .58f, y, WIDGET_WIDTH,
                             height, 0, 1, 11, 0, 20, 0, nullptr);
    AddBMButton(-1, "$asc_6407B0"_xconst, .58f, y + .6f, 6, nullptr, &disable_peds_, -1, 0,
                [this] { ControlPedSlider(); });
    done_ = AddBMButton(100, "$asc_6407BC"_xconst, .65f, .75f, 4, [this] { DoneCallback(); }, nullptr, -1, 0);
    cancel_ = AddBMButton(101, "$asc_6407C8"_xconst, .05f, .75f, 4, nullptr, nullptr, -1, 0);
}

void Dialog_RaceEnvironment::PreSetup()
{
    weather_ = i32(MMSTATE.Weather) + 1;
    time_ = i32(MMSTATE.TimeOfDay) + 1;
    cop_density_ = MMSTATE.CopDensity;
    ped_density_ = MMSTATE.PedDensity;
    traffic_density_ = MMSTATE.AmbientDensity;
    disable_peds_ = MMSTATE.DisablePeds;
    ControlPedSlider();
}

void Dialog_RaceEnvironment::ControlPedSlider()
{
    if (disable_peds_)
        pedestrians_->Disable();
    else
        pedestrians_->Enable();
}

void Dialog_RaceEnvironment::SetMultiRaceOptions(i32 disabled)
{
    if (disabled)
    {
        traffic_->Disable();
        police_->Disable();
    }
    else
    {
        traffic_->Enable();
        police_->Enable();
    }
}

void Dialog_RaceEnvironment::DoneCallback()
{
    MMSTATE.Weather = mmWeather(weather_ - 1);
    MMSTATE.TimeOfDay = mmTimeOfDay(time_ - 1);
    MMSTATE.CopDensity = cop_density_;
    MMSTATE.PedDensity = ped_density_;
    MMSTATE.AmbientDensity = traffic_density_;
    MMSTATE.DisablePeds = disable_peds_;
}
"""
