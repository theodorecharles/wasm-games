"""Offline 32-bit popup tests with synthetic cities, events and widget logs."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

if __package__:
    from . import city_dialogs, menus
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, method, section, stage_headers
else:
    import city_dialogs, menus
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, method, section, stage_headers

sys.path.insert(0, str(Path(menus.__file__).resolve().parents[1]))
from open1560_math import state_layout

CODE = ENGINE_ROOT / "code/midtown"


class CityDialogTests(unittest.TestCase):
    def test_pins(self):
        with self.assertRaisesRegex(ValueError, "assembly"):
            city_dialogs.generate("")
        for _, transform in city_dialogs.PORTS.values():
            with self.assertRaisesRegex(ValueError, "layout"):
                transform("")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires owner source and C++")
    def test_city_dialogs(self):
        source = city_dialogs.generate((CODE / "game.asm").read_text())
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT, prefix="city-dialogs-") as scratch:
            work = Path(scratch)
            stage_headers(work)
            declarations = []
            ports = dict(city_dialogs.PORTS)
            ports["mmcityinfo/state.h"] = (
                "0e83469d7d1ba0da9cc8a9166eb853937ebf752bcbaee9acc7f66c2b283b8d5a", state_layout)
            for name, (digest, transform) in ports.items():
                raw = (CODE / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), digest)
                body = transform(raw.decode())
                private = work / (name + ".private")
                with private.open("x") as stream:
                    stream.write(body)
                private.replace(work / name)
                if name in city_dialogs.PORTS:
                    declarations.append(section(body, "class Dialog_", "check_size("))
            run = dict(cwd=scratch, env=dict(os.environ, TMPDIR=scratch), check=True, timeout=30)
            compiler = ["c++", "-std=c++17", "-m32", "-ffp-contract=off"]
            headers = [
                "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__", "-Wno-invalid-offsetof",
                "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                "-I" + scratch, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                "-I" + str(ENGINE_ROOT / "vendor/mem")]
            (work / "dialogs.cpp").write_text(source + LAYOUT)
            subprocess.run(compiler + headers + ["-c", "dialogs.cpp"], **run)
            strings = section((CODE / "data7/str.h").read_text(), "class string", "check_size(")
            strings += "\n".join(method(menus.SAVE_NAME, key) for key in (
                "void string::Init(", "void string::operator=(", "void string::operator+=(const char*"))
            probe = "\n".join((TYPES, strings, WIDGETS, *declarations,
                               source[source.index("Dialog_City::Dialog_City("):], CHECKS))
            (work / "checks.cpp").write_text(probe)
            subprocess.run(compiler + ["-Wall", "-Wextra", "-Werror", "checks.cpp", "-o", "checks"], **run)
            subprocess.run([str(work / "checks")], **run)


LAYOUT = r"""
static_assert(sizeof(Dialog_City) == sizeof(PUMenuBase) + 0xc);
static_assert(sizeof(Dialog_RaceEnvironment) == sizeof(PUMenuBase) + 0x30);
static_assert(offsetof(Dialog_RaceEnvironment, time_) - offsetof(Dialog_RaceEnvironment, cancel_) == 0x18);
static_assert(offsetof(Dialog_RaceEnvironment, traffic_density_) - offsetof(Dialog_RaceEnvironment, cancel_) == 0x2c);
static_assert(offsetof(mmCityInfo, LocalizedName) == 4 && offsetof(mmCityInfo, RaceDir) == 0x54);
static_assert(offsetof(mmStatePack, AmbientDensity) == 0x48 && offsetof(mmStatePack, PedDensity) == 0x4c);
static_assert(offsetof(mmStatePack, CopDensity) == 0x50 && offsetof(mmStatePack, Weather) == 0x64);
static_assert(offsetof(mmStatePack, TimeOfDay) == 0x68 && offsetof(mmStatePack, DisablePeds) == 0x2ec);
"""

TYPES = r"""
#include <cassert>
#include <cstring>
#include <cmath>
#include <functional>
#include <memory>
#include <string>
using i32 = int;
using f32 = float;
struct LocString;
#define ARTS_IMPORT
#define ARTS_EXPORT
#define LOC_TEXT(x) (x)
template<class T> using Ptr = std::unique_ptr<T>;
struct ArrayFactory {
    template<class T> Ptr<T[]> operator->*(T* data) const { return Ptr<T[]>(data); }
};
#define arnewa ArrayFactory{}->*new
constexpr const char* operator""_xconst(const char* label, std::size_t) { return label; }
"""

WIDGETS = r"""
enum class mmWeather : int { Sun, Fog, Rain, Snow };
enum class mmTimeOfDay : int { Morning, Noon, Sunset, Night };
struct {
    mmWeather Weather = mmWeather::Fog;
    mmTimeOfDay TimeOfDay = mmTimeOfDay::Night;
    float CopDensity = .25f, PedDensity = .5f, AmbientDensity = .75f;
    int DisablePeds = 1;
} MMSTATE;

char CityName[40] = "initial";
struct City { char LocalizedName[40], MapName[40], RaceDir[40]; };
struct Cities {
    City list[5] = {{"North","north_map","initial"}, {"East","east_map","east_races"},
                    {"West","west_map","west_races"}, {"South","south_map","south_races"},
                    {"Center","center_map","center_races"}};
    int CurrentCity{}, NumCities{}, changes{};
    City* GetCityInfo(int i) { assert(i >= 0 && i < NumCities); return list + i; }
    City* GetCurrentCity() { return GetCityInfo(CurrentCity); }
    void SetCurrentCity(int i) { ++changes; CurrentCity = i; }
} cities;
Cities* CityList() { return &cities; }
struct Manager {
    int reloads{};
    void LoadRaceNames() {
        ++reloads;
        assert(reloads == cities.changes && cities.CurrentCity == 2);
        assert(std::string(CityName) == "initial");
    }
} manager;
Manager* MenuMgr() { return &manager; }
int AngelReadString(int i) { return i; }

using Callback = std::function<void()>;
struct UISlider {
    int id{};
    std::string label;
    float* density{};
    float y{};
    bool enabled{};
    void Enable() { enabled = true; }
    void Disable() { enabled = false; }
};
struct PUMenuBase;
struct UIBMButton {
    int id{}, type{}, choice{}, sound{}, tip{};
    int* value{};
    float x{}, y{};
    std::string label;
    Callback action, switched;
    void AddToolTip(PUMenuBase*, int n) { tip = n; }
    float GetScreenHeight() const { return .125f; }
    void click() {
        if (value) *value = type == 6 ? !*value : choice;
        if (action) action();
    }
};
struct PUMenuBase {
    static constexpr float WIDGET_WIDTH = .35f;
    float menu_height_;
    int state = -1, buttons{}, sliders{};
    int* selected{};
    std::string options, title;
    UIBMButton button[11];
    UISlider slider[3];
    PUMenuBase(int, float, float, float, float h, char*) : menu_height_(h) {}
    virtual ~PUMenuBase() = default;
    virtual void PreSetup() = 0;
    void AssignName(const char* name) { title = name; }
    void SetBstate(int i) { state = i; }
    void AddTextDropdown(int id,const char* name,int* sel,float x,float y,float w,float h,
                         string items,int lines,int type,int font,Callback cb,char* icon) {
        assert(id == -1 && std::string(name) == "CITY" && !cb && !icon);
        assert(lines == 15 && !type && font == 24 && x == y && w > .79f && h < .08f);
        selected = sel;
        options = items.get();
    }
    UIBMButton* AddBMButton(int id,const char* label,float x,float y,int type,Callback action,
                            int* value,int choice,int sound,Callback switched = nullptr) {
        assert(buttons < 11);
        auto& b = button[buttons++];
        b = {id,type,choice,sound,0,value,x,y,label,action,switched};
        return &b;
    }
    UISlider* AddSlider(int id,const char* label,float* value,float x,float y,float w,float h,
                        float low,float high,int steps,int initial,int font,int type,Callback cb) {
        assert(sliders < 3 && x > .57f && w == WIDGET_WIDTH && h == menu_height_);
        assert(low == 0 && high == 1 && steps == 11 && !initial && font == 20 && !type && !cb);
        auto& s = slider[sliders++];
        s = {id,label,value,y,true};
        return &s;
    }
};
"""

CHECKS = r"""
int main()
{
    Dialog_City empty(1,0,0,1,.5f,nullptr);
    assert(empty.options.empty());
    cities.NumCities = 5;
    Dialog_City city(1,0,0,1,.5f,nullptr);
    assert(city.state == 0 && city.title == "City Selection");
    assert(city.options == "North|East|West|South|Center" && city.selected == &city.selected_);
    assert(city.buttons == 2 && city.button[0].id == 101 && city.button[1].id == 100);
    city.PreSetup();
    city.button[0].click();
    assert(!cities.changes && !manager.reloads);
    *city.selected = 1;
    city.button[1].click();
    assert(!cities.changes && !manager.reloads);
    city.PreSetup();
    assert(*city.selected == 0);
    *city.selected = 2;
    city.button[0].click();
    city.button[0].click();
    assert(cities.changes == 1 && manager.reloads == 1 && std::string(CityName) == "west_races");
    std::string expected;
    for (int i = 0; i < 5; ++i) {
        auto& name = cities.list[i].LocalizedName;
        std::memset(name,'A'+i,39);
        name[39] = 0;
        if (i) expected += "|";
        expected += name;
    }
    Dialog_City longNames(1,0,0,1,.5f,nullptr);
    longNames.PreSetup();
    assert(longNames.options == expected && *longNames.selected == 2);

    Dialog_RaceEnvironment env(2,0,.25f,1,.5f,nullptr);
    assert(env.title == "Race Environment" && env.state == 0 && env.buttons == 11 && env.sliders == 3);
    for (int i = 0; i < 8; ++i) {
        auto* b = env.choices_[i];
        assert(b == &env.button[i] && b->id == (i < 4 ? i+1 : i+2));
        assert(b->value == (i < 4 ? &env.time_ : &env.weather_) && b->choice == i%4+1);
        assert(b->sound == (i < 4 ? i+5 : i-3) && b->tip == 333+i && b->type == 5);
        assert(std::abs(b->y - (i < 4 ? .2f : .55f)) < .00001f);
    }
    env.PreSetup();
    assert(env.time_ == 4 && env.weather_ == 2 && !env.pedestrians_->enabled);
    assert(*env.traffic_->density == .75f && *env.police_->density == .25f && *env.pedestrians_->density == .5f);
    env.SetMultiRaceOptions(1);
    assert(!env.traffic_->enabled && !env.police_->enabled);
    // The owner wires the final callback to Switch, and click updates
    // the bound value. Exercise those events separately.
    assert(!env.button[8].action && env.button[8].switched);
    env.button[8].click();
    assert(!env.pedestrians_->enabled && !env.disable_peds_);
    env.button[8].switched();
    assert(env.pedestrians_->enabled);
    env.SetMultiRaceOptions(0);
    assert(env.traffic_->enabled && env.police_->enabled && env.pedestrians_->enabled);
    env.choices_[1]->click();
    env.choices_[7]->click();
    *env.traffic_->density = .125f;
    assert(env.cancel_->id == 101 && env.done_->id == 100);
    env.cancel_->click();
    assert(MMSTATE.TimeOfDay == mmTimeOfDay::Night && MMSTATE.Weather == mmWeather::Fog && MMSTATE.DisablePeds);
    env.PreSetup();
    assert(env.time_ == 4 && env.weather_ == 2 && *env.traffic_->density == .75f && !env.pedestrians_->enabled);
    env.choices_[1]->click();
    env.choices_[7]->click();
    env.button[8].click();
    env.button[8].switched();
    *env.traffic_->density = .125f;
    *env.police_->density = .375f;
    *env.pedestrians_->density = .625f;
    env.done_->click();
    assert(MMSTATE.TimeOfDay == mmTimeOfDay::Noon && MMSTATE.Weather == mmWeather::Snow && !MMSTATE.DisablePeds);
    assert(MMSTATE.AmbientDensity == .125f && MMSTATE.CopDensity == .375f && MMSTATE.PedDensity == .625f);
}
"""
