"""Standalone 32-bit compile and synthetic HUD/selection checks. No media device."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from open1560_math import state_layout
from open1560_units import dashboard, disc_hud, driver, hud, hud_init, instances, lamp, single, views
from open1560_units.test_paths import ENGINE_ROOT, TEST_ROOT

CODE = ENGINE_ROOT / "code/midtown"
PORT = Path(__file__).resolve().parents[2] / "games/midtown-madness/port"
SCRATCH = TEST_ROOT / "disc-hud"


class DiscHUDTests(unittest.TestCase):
    def test_guards(self):
        with self.assertRaises(ValueError):
            disc_hud.generate("?GetCDTrack@mmGame@@QAEHF@Z PROC PUBLIC")
        with self.assertRaises(ValueError):
            disc_hud.PORTS["mmgame/cd.h"][1]("")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires Open1560 and C++")
    def test_compile_and_controls(self):
        source = disc_hud.generate((CODE / "game.asm").read_text())
        SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as work:
            stage = Path(work)
            ports = {**lamp.PORTS, **hud.PORTS, **driver.PORTS, **single.PORTS, **instances.PORTS,
                     **hud_init.PORTS, **dashboard.PORTS, **disc_hud.PORTS}
            ports["mmaudio/manager.h"] = (
                "e4d2a66de68185b15c9a225bba74fa12b1581060018e9c604f480b0283f079cc",
                lambda s: s.replace("#include <guiddef.h>\n\n#include <eax.h>", "struct EAX_REVERBPROPERTIES;"))
            ports["agi/pipeline.h"] = views.PORTS["agi/pipeline.h"]
            ports["mmcityinfo/state.h"] = (
                "0e83469d7d1ba0da9cc8a9166eb853937ebf752bcbaee9acc7f66c2b283b8d5a", state_layout)
            ports["data7/callback.h"] = (
                "d1c028ce6e6301853f010b477084fc8f9778abd5050da6ae284c1f158aabd18f",
                lambda s: s.replace("#else\n#    error This optimisation might not be valid",
                                    "#elif !defined(__wasm__)\n#    error This optimisation might not be valid"))
            for path, (digest, patch) in ports.items():
                original = (CODE / path).read_bytes()
                self.assertEqual(sha256(original).hexdigest(), digest)
                target = stage / path
                target.parent.mkdir(exist_ok=True, parents=True)
                target.write_text(patch(original.decode()))
            for path in ("mmgame/game.h", "mmcity/cullcity.h", "mmcity/instchn.h"):
                shutil.copyfile(CODE / path, stage / path)
            (stage / "disc.cpp").write_text(source + """
#include <cstddef>
static_assert(offsetof(mmStatePack, GameMode) == 0x2c);
static_assert(offsetof(mmStatePack, Weather) == 0x64);
static_assert(offsetof(mmStatePack, TimeOfDay) == 0x68);
static_assert(offsetof(mmStatePack, HasMidtownCD) == 0x21e);
""")
            (stage / "compat.h").write_text('#undef arts_strtok\n#include "wasm_strings.h"\n')
            options = dict(cwd=work, env=dict(os.environ, TMPDIR=work), check=True, timeout=30)
            # Match WebAssembly f32 stores and comparisons on an i386 test build.
            # Default x87 temporaries can retain extra precision at the thresholds.
            compiler = ["c++", "-m32", "-std=c++17", "-ffp-contract=off", "-msse2", "-mfpmath=sse"]
            includes = ["-I" + str(CODE / sub) for sub in
                        ("agi", "arts7", "data7", "mmgame", "mmcity", "mmcityinfo", "mmcamcs", "mmeffects")]
            subprocess.run(compiler + [
                "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__",
                "-Wno-deprecated-declarations", "-include", "cstring", "-include", "cfloat",
                "-include", str(CODE / "arts_pch.h"), "-include", "compat.h", "-I" + str(PORT),
                "-I" + work, "-I" + str(CODE), *includes,
                "-I" + str(ENGINE_ROOT / "vendor/hedley"), "-I" + str(ENGINE_ROOT / "vendor/mem"),
                "-c", "disc.cpp", "-o", "disc.o"], **options)
            if shutil.which("nm"):
                imports = subprocess.run(["nm", "-uC", "disc.o"], text=True, capture_output=True,
                                         **options).stdout
                for call in ("CDIsPlaying", "GetCDTrackNum", "CDIsEnabled", "EnableCD", "GetNumCDTracks",
                             "PlayCDTrack", "StopCD"):
                    self.assertIn("AudManager::" + call + "(", imports)
            header = (stage / "mmgame/cd.h").read_text()
            with self.assertRaises(ValueError):
                disc_hud.PORTS["mmgame/cd.h"][1](header)
            cls = header[header.index("class mmCDPlayer"):header.index("check_size(")]
            body = source[source.index("mmCDPlayer::mmCDPlayer()"):]
            (stage / "observe.cpp").write_text(_OBSERVERS + cls + body + _TESTS)
            subprocess.run(compiler + ["-Wall", "-Wextra", "-Werror", "-O2", "observe.cpp",
                                       "-Wl,--wrap=time", "-o", "observe"], **options)
            subprocess.run([str(stage / "observe")], **options)


_OBSERVERS = r"""
#include <cassert>
#include <cstdio>
#include <cstring>
#include <ctime>
#include <string>
#include <vector>
using i32 = int;
using i16 = short;
using u8 = unsigned char;
using f32 = float;
#define ARTS_IMPORT
static_assert(sizeof(void*) == 4);
static std::string calls;
static void check(const char* expected)
{
    assert(calls == expected);
    calls.clear();
}

struct asNode {
    i32 flags = 5;
    virtual ~asNode() = default;
    virtual void Cull() {}
    virtual void Reset() {}
    virtual void Update() { calls += 'U'; }
    void AddChild(asNode* p) { children.push_back(p); }
    bool IsNodeActive() const { return flags & 1; }
    void ActivateNode() { flags |= 1; }
    void DeactivateNode() { flags &= ~1; }
    std::vector<asNode*> children;
};
struct mmTextNode : asNode {};
struct mmNumberFont {};
struct mmHUD { mmNumberFont NumberFont; };
struct mmNumber : asNode {
    mmNumberFont* font = nullptr;
    f32 x_ = 0, y_ = 0;
    std::string text;
    void Init(mmNumberFont* p, f32 x, f32 y) { font = p; x_ = x; y_ = y; calls += 'I'; }
    void SetString(char* s) { text = s; calls += 'S'; }
    void Printf(const char* fmt, int n) { assert(!std::strcmp(fmt,"%d")); text=std::to_string(n); calls += 'F'; }
};
struct agiBitmap {
    const char* name;
    int w, h;
    int GetWidth() const { return w; }
    int GetHeight() const { return h; }
} images[] = {{"cd_play_dn",23,20},{"cd_bg",160,96},{"cd_stop_dn",22,19},{"cd_prev",18,17},{"cd_next",17,16}};
struct Image {
    agiBitmap* ptr;
    agiBitmap* release() { calls += 'R'; return ptr; }
};
struct Blit { int x, y; agiBitmap* image; };
static std::vector<Blit> blits;
struct Pipeline {
    int count = 0;
    int GetWidth() { return 640; }
    int GetHeight() { return 481; }
    Image GetBitmap(const char* name, float x, float y, int flags) {
        assert(count<5 && !std::strcmp(name,images[count].name) && x==0 && y==0 && !flags);
        calls += 'B';
        return {&images[count++]};
    }
    void CopyBitmap(int x,int y,agiBitmap* bmp,int u,int v,int w,int h) {
        assert(!u && !v && w==bmp->w && h==bmp->h);
        blits.push_back({x,y,bmp});
    }
} pipeline;
static Pipeline* Pipe() { return &pipeline; }
struct City { struct { bool EnableMirror = false; } RenderWeb; } city;
static City* CullCity() { return &city; }
struct Clock { f32 step = 0.125f; f32 GetUpdateDelta() { return step; } } clockState;
static Clock* Sim() { return &clockState; }
struct Cull {
    asNode* target = nullptr;
    void DeclareBitmap(asNode* node, agiBitmap* image) {
        assert(image==&images[1]); target=node; calls += 'D';
    }
} culling;
static Cull* CullMgr() { return &culling; }

struct Audio {
    i16 count=2, playing=0;
    int last=-1, enabled=0, enableResult=0, playResult=1;
    u8 track=0;
    i16 GetNumCDTracks(){ calls += 'N'; return count; }
    i16 CDIsPlaying(){ calls += 'P'; return playing; }
    u8 GetCDTrackNum(){ calls += 'T'; return track; }
    i32 CDIsEnabled(){ calls += 'E'; return enabled; }
    i32 EnableCD(){ calls += 'A'; return enableResult; }
    i32 PlayCDTrack(i32 slot, i32 restart){ assert(restart==1); last=slot; calls += 'L'; return playResult; }
    void StopCD(){ calls += 'X'; }
} audio;
static Audio* AudMgr() { return &audio; }
static int ScreenClearCount;
enum class mmGameMode { Cruise, Checkpoint, CnR, Circuit, Blitz, Edit };
enum class mmTimeOfDay { Morning, Noon, Sunset, Night };
enum class mmWeather { Sun, Fog, Rain, Snow };
struct State {
    bool HasMidtownCD = false;
    mmTimeOfDay TimeOfDay = mmTimeOfDay::Morning;
    mmWeather Weather = mmWeather::Sun;
    mmGameMode GameMode = mmGameMode::Cruise;
} MMSTATE;
static int seeds;
extern "C" std::time_t __wrap_time(std::time_t* output)
{
    assert(!output);
    return 123456 + seeds;
}
struct mmGame {
    struct {
        f32 values[2] {};
        unsigned draws = 0;
        void Seed(i32 value) { assert(value == 123456 + seeds); ++seeds; calls += 's'; }
        f32 Number() { assert(draws<2); calls += 'n'; return values[draws++]; }
    } RNG;
    int GameState = 0;
    int GetCDTrack(i16);
};
"""


_TESTS = r"""
static void expectBlit(unsigned index, int image, int x, int y)
{
    const auto& b = blits.at(index);
    assert(b.image==images+image && b.x==x && b.y==y);
}

static void display()
{
    mmHUD hud;
    mmCDPlayer cd;
    assert(cd.children.size()==2 && cd.children[0]==&cd.label_ && cd.children[1]==&cd.number_);
    assert(cd.track_==1 && !cd.playing_ && !cd.previous_time_ && !cd.next_time_);
    cd.Init(&hud); check("BRBRBRBRBRIS");
    assert(cd.flags==4 && cd.number_.font==&hud.NumberFont && cd.number_.text.empty());
    assert(cd.number_.x_==0.8f && cd.number_.y_==0.21f);
    cd.Toggle(); check("EA"); assert(cd.flags==4 && !ScreenClearCount);
    audio.enableResult=1; cd.Toggle(); check("EA"); assert(cd.flags==5 && ScreenClearCount==3);
    audio.enabled=1; cd.Toggle(); check("E"); assert(cd.flags==4);
    cd.Toggle(); check("E"); assert(cd.flags==5);
    cd.Update(); check("PFDU"); assert(cd.number_.text=="1" && culling.target==&cd);
    cd.Cull();
    assert(blits.size()==2); expectBlit(0,1,476,4); expectBlit(1,2,524,76);
    assert(cd.number_.x_==536 && cd.number_.y_==32);
    cd.NextTrack(); check("N"); assert(cd.track_==2 && cd.next_time_==0.25f);
    cd.PlayStop(); check("L"); assert(audio.last==2 && cd.playing_);
    cd.NextTrack(); check("NL"); assert(audio.last==2 && cd.track_==2);
    city.RenderWeb.EnableMirror=true;
    for (unsigned i=0; i<3; ++i) {
        blits.clear(); cd.Cull();
        assert(blits.size()==(i<2 ? 3u : 2u));
        expectBlit(0,1,476,81); expectBlit(1,0,494,153);
        if (i<2) expectBlit(2,4,604,153);
        assert(cd.number_.x_==536 && cd.number_.y_==109);
    }
    // The original Previous handler consults the manager even when
    // automatic race-music selection owns the other three buttons.
    MMSTATE.HasMidtownCD=true;
    ScreenClearCount=0;
    cd.Toggle(); cd.NextTrack(); cd.PlayStop(); check("");
    assert(cd.flags==5 && cd.playing_ && cd.track_==2 && !ScreenClearCount);
    cd.PrevTrack(); check("NL"); assert(cd.track_==1 && audio.last==1 && cd.previous_time_==0.25f);
    cd.PrevTrack(); check("NL"); assert(cd.track_==1 && audio.last==1);
    MMSTATE.HasMidtownCD=false;
    blits.clear(); cd.Cull(); expectBlit(2,3,574,153);
    const float oldTimer=cd.previous_time_;
    audio.count=-1;
    cd.track_=6; cd.NextTrack(); check("N"); assert(cd.track_==1 && cd.previous_time_==oldTimer);
    cd.track_=6; cd.PrevTrack(); check("N"); assert(cd.track_==1 && cd.previous_time_==oldTimer);
    audio.count=8; audio.playResult=0;
    cd.NextTrack(); check("NL"); assert(audio.last==2 && cd.track_==1 && cd.playing_);
    cd.track_=5; cd.PrevTrack(); check("NL"); assert(audio.last==4 && cd.track_==1 && cd.playing_);
    cd.PlayStop(); check("X"); assert(!cd.playing_);
    cd.track_=6; cd.PlayStop(); check("L"); assert(audio.last==6 && cd.track_==1 && cd.playing_);
    audio.playing=1; audio.track=255;
    cd.Update(); check("PTFDU"); assert(cd.track_==255 && cd.number_.text=="255");
    cd.Reset(); assert(cd.track_==1 && cd.playing_ && cd.previous_time_>0);
    audio.track=0; cd.Update(); check("PTFDU"); assert(cd.number_.text=="1");
    audio.playing=0; cd.track_=-1; cd.Update(); check("PFDU"); assert(cd.track_==1);
}

static void selection()
{
    using Mode = mmGameMode;
    mmGame game, other;
    game.GameState=4;
    assert(game.GetCDTrack(4)==11 && game.GetCDTrack(4)==-1);
    other.GameState=-7; assert(other.GetCDTrack(-7)==-1); check("");
    game.GameState=0;
    auto pick = [&](Mode mode, float roll, int expected, float again=-1.f) {
        MMSTATE.GameMode=mode;
        game.RNG.draws=0;
        game.RNG.values[0]=roll; game.RNG.values[1]=again;
        assert(game.GetCDTrack(4)==expected);
        check(again<0 ? "sn" : "snsn");
    };
    MMSTATE.TimeOfDay=mmTimeOfDay::Night;
    pick(Mode::CnR,0.f,6);
    pick(Mode::Cruise,0.25f,6);
    pick(Mode::Checkpoint,0.50f,12);
    pick(Mode::Circuit,0.75f,13);
    pick(Mode::Blitz,0.99f,16);
    MMSTATE.TimeOfDay=mmTimeOfDay::Morning;
    MMSTATE.Weather=mmWeather::Snow;
    pick(Mode::Cruise,0.55f,13);
    assert(other.GetCDTrack(-7)==-1); check("");
    MMSTATE.Weather=mmWeather::Rain;
    pick(Mode::Cruise,0.1f,8); pick(Mode::Cruise,0.5f,9); pick(Mode::Cruise,0.9f,15);
    assert(other.GetCDTrack(-7)==11); check("");
    pick(Mode::Checkpoint,0.f,4); pick(Mode::Checkpoint,0.3f,5); pick(Mode::Checkpoint,0.5f,7);
    pick(Mode::Checkpoint,0.7f,14); pick(Mode::Checkpoint,0.99f,15);
    pick(Mode::Blitz,0.1f,4); pick(Mode::Blitz,0.3f,5); pick(Mode::Blitz,0.5f,7);
    pick(Mode::Blitz,0.7f,5,0.4f); pick(Mode::Blitz,0.99f,14);
    pick(Mode::Circuit,0.25f,4); pick(Mode::Circuit,0.5f,5); pick(Mode::Circuit,0.75f,7);
    pick(Mode::Circuit,0.8f,14);
    MMSTATE.GameMode=Mode::CnR; assert(game.GetCDTrack(4)==10);
    MMSTATE.GameMode=Mode::Edit; assert(game.GetCDTrack(4)==3);
    check("");
}
int main()
{
    display();
    selection();
}
"""


if __name__ == "__main__":
    unittest.main()
