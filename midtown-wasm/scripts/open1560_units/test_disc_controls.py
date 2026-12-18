"""32-bit host tests for manager controls with a recording player and mixer."""

from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import audio_manager, audio_mix, audio_options, audio_reinit, disc_controls, hud_init, rotate, sound
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, method, stage_headers
else:
    import audio_manager, audio_mix, audio_options, audio_reinit, disc_controls, hud_init, rotate, sound
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, method, stage_headers

CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"
SCRATCH = TEST_ROOT / "disc_controls"


class DiscControlTests(unittest.TestCase):
    def test_guard(self):
        with self.assertRaisesRegex(ValueError, "assembly"):
            disc_controls.generate("")

    @unittest.skipUnless(ASM.is_file() and shutil.which("c++"), "requires Open1560 source and multilib C++")
    def test_controls(self):
        assembly = ASM.read_text()
        source = disc_controls.generate(assembly)
        wrappers = re.findall(r"^\w+ AudManager::(\w+)\(", source, re.M)
        self.assertEqual(len(wrappers), 14)
        self.assertEqual(wrappers.count("PlayCDTrack"), 2)
        for name in set(wrappers):
            self.assertEqual(len(re.findall(rf"^\?{name}@AudManager@@\S+ PROC PUBLIC$", assembly, re.M)),
                             wrappers.count(name))
        self.assertNotIn("CheckCDFile", source)
        self.assertNotIn("mciSendCommand", source)
        self.assertNotIn("MixerCTL::", source)
        self.assertNotIn("CDMan::", source)
        for key in ("646A78", "646A80"):
            self.assertIn(f"asc_{key} db 'CDMAP',0", assembly)
        SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
            stage = Path(tmp)
            stage_headers(stage)
            ports = {**audio_manager.PORTS, **audio_reinit.PORTS,
                     "mmaudio/head.h": sound.PORTS["mmaudio/head.h"],
                     "mmaudio/mixer.h": audio_mix.PORTS["mmaudio/mixer.h"],
                     "eventq7/dispatchable.h": audio_options.PORTS["eventq7/dispatchable.h"],
                     "mmaudio/manager.h": (
                         "e4d2a66de68185b15c9a225bba74fa12b1581060018e9c604f480b0283f079cc",
                         lambda s: s.replace("#include <guiddef.h>\n\n#include <eax.h>",
                                             "struct EAX_REVERBPROPERTIES;").replace(
                                                 "AudSound** Streams;", "AudStream** Streams;"))}
            for path, (digest, transform) in ports.items():
                raw = (CODE / path).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), digest)
                target = stage / path
                private = target.with_suffix(".private")
                with private.open("x") as handle:
                    handle.write(transform(raw.decode()))
                private.replace(target)
            compiler = ["c++", "-std=c++17", "-m32", "-msse2", "-mfpmath=sse", "-ffp-contract=off",
                        "-Wno-invalid-offsetof", "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560",
                        "-D__wasm__", "-include", "cfloat", "-include", "cstring", "-include",
                        str(CODE / "arts_pch.h"), "-I" + tmp, "-I" + str(PORT),
                        "-I" + str(ENGINE_ROOT / "vendor/hedley"), "-I" + str(ENGINE_ROOT / "vendor/mem")]
            env = dict(os.environ, TMPDIR=tmp)
            env.pop("CDMAP", None)
            options = dict(cwd=tmp, env=env, text=True, check=True, timeout=35)
            subprocess.run(compiler + ["-x", "c++", "-c", "-", "-o", "controls.o"], input=source, **options)
            if shutil.which("nm"):
                deps = subprocess.run(["nm", "-C", "-u", "controls.o"], stdout=subprocess.PIPE, **options).stdout
                for name in ("CDMan::GetNumTracks", "CDMan::PlayTrack", "CDMan::GetPosition", "CDMan::Init",
                             "CDMan::Stop", "MixerCTL::AssignCDVolume", "MixerCTL::GetCDVolume",
                             "MixerCTL::AssignCDBalance", "AudHead::GetHeadPtr", "Matrix34::Inverse",
                             "Vector3::Dot", "invsqrtf_fast"):
                    self.assertIn(name, deps)
                self.assertEqual(deps.count("CDMan::PlayTrack"), 2)
            # Use the supplied and ported math. Only the player, listener and mixer are recorded doubles.
            host = "\n".join((rotate.generate(assembly), FIXTURE,
                              method(hud_init.generate(assembly), "Matrix34 Matrix34::Inverse()").replace(
                                  "Warningf(", "unexpected("),
                              method((CODE / "vector7/vector3.cpp").read_text(), "void Vector3::Dot("),
                              source[source.index("namespace {"):], PROBE))
            subprocess.run(compiler + ["-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                                       "-x", "c++", "-", "-o", "probe"], input=host, **options)
            subprocess.run(["./probe"], **options)


FIXTURE = r"""
#include <cassert>
#include <cstdlib>
#include <string>
static void unexpected(const char*) { assert(false); }
static std::string calls;

struct CDMan
{
    u8 pad[8] {};
    i16 is_playing_ {}, is_opened_ {};
    u8 padC[4] {};
    u8 current_track_ {}, minute {}, second {}, frame {}, play_mode_ {};
    i16 opened {}, count {};
    u8 restart {};
    u32 playResult {}, positionResult {};
    u32 PlayTrack(u8 t, u8 r)
    {
        calls += 'p'; current_track_ = t; restart = r;
        return playResult;
    }
    u32 PlayTrack(u8 t, u8 m, u8 s, u8 f, u8 r)
    {
        calls += 'P'; current_track_ = t; minute = m; second = s; frame = f; restart = r;
        return playResult;
    }
    u32 GetPosition(u8* t, u8* m, u8* s, u8* f)
    {
        calls += 'g';
        if (positionResult)
        {
            *t = current_track_; *m = minute; *s = second; *f = frame;
        }
        return positionResult;
    }
    u32 Init(bool close) { assert(close); calls += 'i'; is_opened_ = opened; return 41; }
    i16 GetNumTracks() { calls += 'n'; return count; }
    u32 Stop() { calls += 's'; return 42; }
};
struct MixerCTL
{
    f32 volume {}, balance {};
    void AssignCDVolume(f32 v) { calls += 'v'; volume = v; }
    void AssignCDBalance(f32 b) { calls += 'b'; balance = b; }
    f32 GetCDVolume() { calls += 'r'; return volume; }
};
struct DSGlobal
{
    u8 pad[0xA4] {};
    CDMan* CDManager {};
    MixerCTL* Mixer {};
};
DSGlobal* DSGlobalPtr {};
struct AudHead
{
    Matrix34* head {};
    Matrix34* GetHeadPtr() { calls += 'h'; return head; }
};
struct AudManager
{
    i32 dword44 {};
    f32 dword70 {4}, dword74 {100}, dword78 {1.0f / 96};
    AudHead* Head {};
    Vector3* dword90 {};
    i32 PlayCDTrack(i32, b32);
    i32 PlayCDTrack(i32, u8, u8, u8, b32);
    i16 GetNumCDTracks();
    u8 GetCDTrackNum();
    i16 CDIsPlaying();
    void StopCD();
    i32 EnableCD();
    void AssignCDVolume(f32);
    void SetCDPlayMode(u8);
    i32 CDIsEnabled();
    void AttenuateCDVolume(f32);
    void AssignCDBalance(f32);
    void Update3DCDMusic();
    u32 GetCDPosition(u8*,u8*,u8*,u8*);
};
"""

PROBE = r"""
static void expect(const char* trace)
{
    assert(calls == trace);
    calls.clear();
}

int main()
{
    AudManager a;
    CDMan player;
    MixerCTL mixer;
    DSGlobal ds;
    u8 t=11,m=12,s=13,f=14;
    for (auto* global : {static_cast<DSGlobal*>(nullptr), &ds})
    {
        DSGlobalPtr = global;
        assert(a.GetCDTrackNum()==255 && a.GetNumCDTracks()==-1);
        assert(!a.CDIsPlaying() && !a.EnableCD() && !a.CDIsEnabled());
        assert(!a.PlayCDTrack(2,true) && !a.PlayCDTrack(2,1,2,3,false));
        a.StopCD();
        assert(!a.GetCDPosition(&t,&m,&s,&f) && t==11 && m==12 && s==13 && f==14);
        a.AssignCDVolume(1);
        a.SetCDPlayMode(2);
        a.AttenuateCDVolume(.5f);
        a.AssignCDBalance(-1);
        expect("");
    }
    ds.Mixer=&mixer;
    a.AssignCDVolume(.9f);
    a.AttenuateCDVolume(.5f);
    a.AssignCDBalance(.5f);
    assert(mixer.balance==.5f);
    expect("b");
    ds.CDManager=&player;
    player.is_playing_=-11;
    player.count=-3;
    assert(a.CDIsPlaying()==-11 && a.GetNumCDTracks()==-3);
    a.SetCDPlayMode(255);
    a.AssignCDVolume(.8f);
    a.AttenuateCDVolume(.1f);
    assert(!player.play_mode_ && !a.EnableCD());
    expect("ni");
    player.opened=-7;
    assert(a.EnableCD()==-7 && a.CDIsEnabled()==-7);
    a.SetCDPlayMode(253);
    assert(player.play_mode_==253);
    ds.Mixer=nullptr;
    a.AssignCDVolume(.7f);
    a.AttenuateCDVolume(.2f);
    a.AssignCDBalance(1);
    expect("i");
    ds.Mixer=&mixer;
    a.AssignCDVolume(1.25f);
    a.AttenuateCDVolume(.5f);
    a.AssignCDBalance(-.75f);
    assert(mixer.volume==.625f && mixer.balance==-.75f);
    expect("vrvb");

    player.playResult=27;
    assert(a.PlayCDTrack(259,false)==27 && a.GetCDTrackNum()==3 && !player.restart);
    assert(a.PlayCDTrack(29,33,34,35,true)==27 && a.GetCDTrackNum()==29 && player.restart);
    assert(a.GetCDPosition(&t,&m,&s,&f)==1 && t==11 && m==12 && s==13 && f==14);
    player.positionResult=1;
    assert(a.GetCDPosition(&t,&m,&s,&f)==1 && t==29 && m==33 && s==34 && f==35);
    a.StopCD();
    expect("pPggs");
    assert(setenv("CDMAP"," 8,17x,,0,-1,258",1)==0);
    const u8 track[] = {8,8,8,17,2,2,255,2,2};
    for (int i=0; i<9; ++i)
    {
        assert(a.PlayCDTrack(i,true)==27 && a.GetCDTrackNum()==track[i] && player.restart);
        assert(a.PlayCDTrack(i,7,8,9,false)==27 && a.GetCDTrackNum()==track[i] && !player.restart);
        assert(player.minute==7 && player.second==8 && player.frame==9);
        expect("pP");
    }
    assert(setenv("CDMAP","",1)==0);
    assert(a.PlayCDTrack(2147483647,false)==27 && a.GetCDTrackNum()==2);
    assert(unsetenv("CDMAP")==0);
    player.playResult=0;
    assert(!a.PlayCDTrack(5,true) && a.GetCDTrackNum()==5);
    expect("pp");

    a.Update3DCDMusic();
    AudHead head;
    a.Head=&head;
    a.Update3DCDMusic();
    expect("h");
    Matrix34 transform{{1,0,0},{0,1,0},{0,0,1},{3,4,5}};
    head.head=&transform;
    a.Update3DCDMusic();
    expect("h");
    auto spatial = [&](Vector3 local, int center, f32 balance, f32 volume, const char* trace)
    {
        Vector3 world;
        world.Dot(local,transform);
        a.dword90=&world;
        a.dword44=center;
        mixer.volume=.8f;
        mixer.balance=-2;
        a.Update3DCDMusic();
        assert(std::fabs(mixer.balance-balance)<1.e-5f);
        assert(std::fabs(mixer.volume-volume)<1.e-5f);
        expect(trace);
        a.dword90=nullptr;
    };
    for (int rotated=0;rotated<2;++rotated)
    {
        spatial({0,0,0},0,0,.8f,"hb");
        spatial({-2,0,0},0,-1,.8f,"hb");
        spatial({2,0,0},1,0,.8f,"hb");
        const f32 gain=75.f/96.f;
        spatial({3,0,4},0,.6f,.8f*gain*.76f,"hbrv");
        spatial({3,0,-4},1,.6f*(1-gain),.8f*gain,"hbrv");
        spatial({0,5,0},0,0,.8f*gain,"hbrv");
        spatial({6,8,0},0,-2,0,"hrv");
        spatial({11,0,0},1,-2,0,"hrv");
        transform={{0,0,-1},{0,1,0},{1,0,0},{16,12,-4}};
    }
}
"""

if __name__ == "__main__":
    unittest.main()
