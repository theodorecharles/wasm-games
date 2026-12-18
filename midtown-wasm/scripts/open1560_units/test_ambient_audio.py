"""Isolated Open1560 bridge and simulated vehicle audio tests. No audio device, network or game."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import ambient_audio, audio_fields, car_audio, sound, startup
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, stage_headers
else:
    import ambient_audio, audio_fields, car_audio, sound, startup
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, stage_headers

CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"


class AmbientAudioTests(unittest.TestCase):
    def test_guards(self):
        with self.assertRaises(ValueError):
            ambient_audio.generate("")
        for _, transform in ambient_audio.PORTS.values():
            with self.assertRaises(ValueError):
                transform("")

    @unittest.skipUnless(ASM.is_file() and shutil.which("c++"), "requires owner checkout and C++")
    def test_owner_declarations(self):
        source = ambient_audio.generate(ASM.read_text())
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as tmp:
            stage = Path(tmp)
            stage_headers(stage)
            impact = "mmcar/opponentimpactaudio.h"
            ports = {**audio_fields.PORTS, **car_audio.PORTS, **ambient_audio.PORTS, **sound.PORTS,
                     impact: startup.PORTS[impact], "mmanim/bridge.h": startup.PORTS["mmanim/bridge.h"]}
            ports["mmaudio/manager.h"] = (
                "e4d2a66de68185b15c9a225bba74fa12b1581060018e9c604f480b0283f079cc",
                lambda s: s.replace("#include <guiddef.h>\n\n#include <eax.h>", "struct EAX_REVERBPROPERTIES;"))
            for path, (digest, transform) in ports.items():
                data = (CODE / path).read_bytes()
                self.assertEqual(sha256(data).hexdigest(), digest)
                target = stage / path
                private = target.with_suffix(".private")
                with private.open("x") as handle:
                    handle.write(transform(data.decode()))
                private.replace(target)
            compiler = ["c++", "-std=c++17", "-m32", "-Wno-invalid-offsetof",
                        "-ffp-contract=off", "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__",
                        "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                        "-I" + tmp, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                        "-I" + str(ENGINE_ROOT / "vendor/mem")]
            options = dict(cwd=tmp, env=dict(os.environ, TMPDIR=tmp), text=True, check=True, timeout=30)
            subprocess.run(compiler + ["-x", "c++", "-c", "-", "-o", "ambient_audio.o"], input=source, **options)

    @unittest.skipUnless(ASM.is_file() and shutil.which("c++"), "requires pinned owner assembly and C++")
    def test_audio_slots(self):
        source = ambient_audio.generate(ASM.read_text())
        cpp = RECORDERS
        for path, (_, transform) in ambient_audio.PORTS.items():
            header = transform((CODE / path).read_text())
            cpp += "\n".join(line for line in header.splitlines() if not line.startswith("#")) + "\n"
        cpp += source[source.index("mmBridgeAudMgr* MMBRIDGEAUDMGRPTR"):] + TESTS
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as tmp:
            binary = str(Path(tmp) / "audio-slots")
            options = dict(cwd=tmp, env=dict(os.environ, TMPDIR=tmp), text=True, check=True, timeout=30)
            subprocess.run(["c++", "-std=c++17", "-ffp-contract=off", "-x", "c++", "-", "-o", binary],
                           input=cpp, **options)
            subprocess.run([binary], **options)


RECORDERS = r"""
#include <algorithm>
#include <cassert>
#include <cmath>
#include <cstring>
#include <string>
#define ARTS_IMPORT
#define check_size(...)
using f32 = float;
using u8 = unsigned char;
using i16 = short;
using i32 = int;
using isize = long;
struct asNode { virtual ~asNode() = default; virtual void Update() {} };
static int errors;
constexpr char __assertFailed[] = "assertion";
void Abortf(const char*, ...) { assert(false); }
void Errorf(const char*, ...) { ++errors; }
struct Matrix;
struct Vector3 {
    f32 x=0, y=0, z=0;
    Vector3 operator-(Vector3 b) const {return {x-b.x,y-b.y,z-b.z};}
    f32 Mag2() const {return x*x+y*y+z*z;}
    void Dot(Vector3 v, const Matrix&) {*this = v;}
};
struct Matrix { Vector3 m3; Matrix Inverse() const {return {};} };
struct View { Matrix matrix; Matrix* GetCameraMatrix(){return &matrix;} } camera;
struct City { View* Camera = &camera; } city;
City* CullCity(){return &city;}
struct Simulation { f32 GetUpdateDelta(){return .5f;} } sim;
Simulation* Sim(){return &sim;}
enum class mmWeather { Sun, Fog, Rain, Snow };
struct { int AudFlags=0; i16 AudNumChannels=8; mmWeather Weather=mmWeather::Sun; } MMSTATE;
char* arts_strdup(const char* s) {
    auto p=new char[std::strlen(s)+1];
    return std::strcpy(p,s);
}
void arts_free(char* p){delete[] p;}
struct AudManager {
    static int GetEchoOnMask(){return 2;}
    static int GetDSound3DMask(){return 4;}
    bool IsStereo(){return true;}
} manager;
AudManager* AUDMGRPTR=&manager;
struct AudSound {
    static inline int instances=0;
    int priority=-1, loops=0, once=0, cursor=-1;
    bool playing=false;
    f32 gain=-1, frequency=0, pan=0;
    std::string name;
    int layers, flags, updates=0, ActiveSound=-1, effect=0;
    float delay=0, attenuation=0;
    std::string names[4];
    AudSound(unsigned f, int n, int) : layers(n),flags(f) {++instances;}
    ~AudSound(){--instances;}
    static int GetFreqChange2DFlags(){return 1;}
    static int GetFreqChange3DFlags(){return 2;}
    static int Get2DFlags(){return 3;}
    static int Get3DFlags(){return 4;}
    void Load(char* s,int layer){assert(layer>=0 && layer<layers);name=names[layer]=s;}
    void SetEffect(int e){effect=e;}
    void DisableEffect(int e){assert(e==2);effect=0;}
    void SetDelayTime(float d){delay=d;}
    void SetEchoAttenuation(float v){attenuation=v;}
    void Update(){++updates;}
    void SetVolume(f32 v,int){gain=v;}
    void SetPan(f32 p,int){pan=p;}
    void SetPriority(int p){priority=p;}
    void SetFrequency(f32 f,int){frequency=f;}
    bool IsPlaying(int){return playing;}
    void Stop(){playing=false;}
    void PlayOnce(f32,f32){playing=true;++once;}
    void PlayLoop(f32,f32){playing=true;++loops;}
    void SetPlayPosition(unsigned p){cursor=p;}
};
struct mmOpponentImpactAudio {
    static inline int instances=0;
    mmOpponentImpactAudio(){++instances;}
    ~mmOpponentImpactAudio(){--instances;}
};
struct mmOpponentSurfaceAudio { AudSound* Skid=nullptr; };
struct Engine {
    i16 m_iSoundIndex=-1, AddOnIndex=-1;
    AudSound* Sound=nullptr;
    void SetSoundPtr(AudSound* s){
        Sound=s;
        if(s)s->SetPriority(18);
    }
};
struct mmNetworkCarAudio {
    int updates=0, retired=0, SirenMode=-1;
    i16 IndexNumber=-1;
    u8 m_bFlags=0, SirenActive=0;
    float DistanceToPlayer2=0, m_fHornVolume=.6f, SirenVolume=.8f;
    AudSound *Horn=nullptr, *Siren=nullptr, *Reverse=nullptr;
    mmOpponentSurfaceAudio surface, *Surface=&surface;
    mmOpponentImpactAudio* Impact=nullptr;
    Engine m_EngineAudio;
    void UpdateAudio(){++updates;}
    void DeactivateAudio(){
        ++retired;IndexNumber=-1;
        if(Horn)Horn->Stop();
        if(Siren)Siren->Stop();
        if(m_EngineAudio.Sound)m_EngineAudio.Sound->Stop();
        if(Surface->Skid)Surface->Skid->Stop();
        Impact=nullptr;
        Horn=Siren=Reverse=Surface->Skid=m_EngineAudio.Sound=nullptr;
    }
};
struct mmBridgeSet {
    inline static f32 s_fAudioMaxDistance=200000.f, s_fAudioAttenuationMult=1.f/200000;
    static f32 s_fAudioMinDistance, s_fCloserMinDistMult, s_fAudioVolume;
    struct DOF { Matrix field_18; } AnimDofs[6];
    f32 MaxAudioDistSqr=0, Pan=0, Volume=0, field_41C=0, field_420=0, field_424=-1, field_428=1;
    u8 Flags=0;
    i16 MgrIndex=-1;
    AudSound *Sound1=nullptr, *Sound2=nullptr;
    void SetSoundPtrs(AudSound* a,AudSound* b) {
        if(Sound1)Sound1->Stop();
        if(Sound2)Sound2->Stop();
        Sound1=a;Sound2=b;
    }
    void UnAssignSounds(){SetSoundPtrs(nullptr,nullptr);MgrIndex=-1;}
    void UpdateAudio();
    void CalculateDistToPlayer2();
    void CalculateAudioPanning();
    f32 CalculateDoppler(f32);
    void RampDownBridgeVolume();
};
f32 dword_705E00=1.f/56.716663f;
"""


TESTS = r"""
void bridges()
{
    mmBridgeAudMgr audio;
    assert(MMBRIDGEAUDMGRPTR==&audio && AudSound::instances==2);
    mmBridgeSet a,b;
    a.Flags=1;
    a.AnimDofs[0].field_18.m3={3,4,0};
    a.MgrIndex=audio.Add(&a);
    assert(a.MgrIndex==0 && audio.Count==1);
    assert(a.Sound1->name=="BRIDGEBELL" && a.Sound2->name=="BRIDGEMOVE");
    assert(a.Sound2->priority==17 && a.Sound2->gain==0);
    audio.Update();
    assert(a.MaxAudioDistSqr==25 && a.field_420==7 && a.field_41C==0 && a.Pan>0);
    assert(a.Sound1->once==1 && a.Sound2->loops==1 && a.Sound2->cursor==0);
    assert(a.Sound1->gain<a.Sound2->gain && a.Sound2->gain>.99f && a.Sound2->pan==0);
    MMSTATE.AudFlags=2;
    a.AnimDofs[0].field_18.m3={0,0,0};
    audio.Update();
    assert(a.Sound1->once==1 && a.Sound2->loops==1 && a.Sound2->frequency>1);
    assert(a.Sound2->gain==.5f && a.Sound2->pan>0 && a.Pan==0);
    a.Flags=2;
    audio.Update();
    assert(a.Sound1->playing && !a.Sound2->playing && a.Sound2->gain==0);
    assert(audio.Add(&b)==-1);
    a.AnimDofs[0].field_18.m3={450,0,0};
    audio.Update();
    assert(!a.Sound1->playing);
    b.MgrIndex=audio.Add(&b);
    assert(a.MgrIndex==-1 && !a.Sound1 && b.MgrIndex==0 && audio.Count==1);
    audio.Remove(&a,0);
    assert(errors==1 && b.Sound1);
    audio.Remove(&b,0);
    assert(!b.Sound1 && audio.Count==0 && audio.FindUnusedSlot()==0);
    MMSTATE.AudFlags=errors=0;
}
void allocate(NetAudioManager& audio)
{
    audio.AllocateHorn(0);audio.AllocateHorn(1);audio.AllocateImpacts();
    audio.AllocateReverseBeep();audio.AllocatePoliceSiren();audio.AllocateSkids();
}
void vehicles()
{
    MMSTATE.AudNumChannels=16;
    MMSTATE.Weather=mmWeather::Rain;
    NetAudioManager audio;
    assert(NETAUDMGRPTR==&audio && audio.GetAvailableDistance()==10000);
    allocate(audio);
    allocate(audio);
    assert(AudSound::instances==10 && mmOpponentImpactAudio::instances==2);
    audio.AllocateEngine(2);audio.AllocateEngine(7);
    mmNetworkCarAudio first, second, third;
    first.DistanceToPlayer2=100;first.m_EngineAudio.m_iSoundIndex=7;
    second.DistanceToPlayer2=200;second.m_EngineAudio.m_iSoundIndex=2;
    second.m_bFlags=4;second.SirenActive=1;
    third.DistanceToPlayer2=200;third.m_EngineAudio.m_iSoundIndex=2;
    first.IndexNumber=audio.AddVehicle(&first);
    second.IndexNumber=audio.AddVehicle(&second);
    assert(first.IndexNumber==0 && second.IndexNumber==1 && audio.GetAvailableDistance()==100);
    assert(first.Horn->name=="DIESELHORN" && first.Reverse->name=="Freightreverse");
    assert(first.m_EngineAudio.Sound->name=="FREIGHTDRIVE" && first.Surface->Skid->name=="Wetskid");
    assert(first.Surface->Skid->ActiveSound==3 && first.Surface->Skid->priority==14);
    assert(second.Horn->name=="HORNLOOP1" && second.Horn->gain==.6f && second.Impact!=first.Impact);
    assert(second.SirenMode==1 && second.Siren->ActiveSound==1 && second.Siren->playing);
    assert(second.Siren->names[2]=="Police2hilowloop" && second.Siren->gain==.8f);
    assert(audio.AddVehicle(&third)==-1 && !second.retired);
    audio.Update();
    assert(first.updates==1 && second.updates==1 && !first.Horn->updates);
    audio.EchoOn(.25f);
    audio.Update();
    assert(first.Reverse->delay==.25f && first.Surface->Skid->delay==.25f);
    assert(first.Horn->delay==.35f && second.Siren->attenuation==.96f);
    assert(first.Horn->effect==2 && first.Horn->updates==1);
    audio.EchoOff();audio.Update();
    assert(!first.Horn->effect && first.Horn->updates==1);
    third.DistanceToPlayer2=99;third.IndexNumber=audio.AddVehicle(&third);
    assert(third.IndexNumber==1 && !second.Siren && second.retired==1);
    assert(audio.GetAvailableDistance()==100);
    audio.RemoveVehicle(&third,0);
    assert(errors==1 && !third.retired);
    audio.RemoveVehicle(&first,0);
    assert(audio.GetAvailableDistance()==99 && audio.FindUnusedSlot()==0);
    audio.RemoveVehicle(&third,1);
    assert(audio.GetAvailableDistance()==10000);
    errors=0;
}
void engines()
{
    MMSTATE.AudNumChannels=32;
    MMSTATE.AudFlags=4;
    MMSTATE.Weather=mmWeather::Snow;
    NetAudioManager audio;
    allocate(audio);
    assert(AudSound::instances==15 && mmOpponentImpactAudio::instances==3);
    const char* names[]={"","ENGINESEDAN1","MUSTANGDRIVE","VWDRIVE","BUSDRIVE",
                         "TRUCKDRIVE","PNEUSDRIVE","FREIGHTDRIVE","RACECARDRIVE","BULLETDRIVE"};
    for(i16 i=1;i<=9;i++)
    {
        audio.AllocateEngine(i);audio.AllocateEngine(i);
        mmNetworkCarAudio car;
        car.m_EngineAudio.m_iSoundIndex=i;
        assert(audio.AddVehicle(&car)==0);
        auto sound=car.m_EngineAudio.Sound;
        assert(sound->name==names[i] && sound->priority==18 && sound->flags==2);
        assert(car.Surface->Skid->names[0]=="Snowskid" && car.Surface->Skid->layers==2);
        assert(car.Surface->Skid->flags==4 && car.Surface->Skid->ActiveSound==0);
        assert((car.Reverse!=nullptr)==(i==7));
        auto before=sound->updates;
        audio.Update();
        assert(sound->updates-before==(i==9?2:1));
        audio.RemoveVehicle(&car,0);
    }
    assert(AudSound::instances==42 && !errors);
    audio.AllocateEngine(44);
    mmNetworkCarAudio invalid;
    invalid.m_EngineAudio.m_iSoundIndex=44;
    assert(audio.AddVehicle(&invalid)==0 && invalid.m_EngineAudio.Sound->name=="MUSTANGDRIVE");
    assert(errors==1);
    errors=0;
}
void addons()
{
    MMSTATE.AudNumChannels=64;
    MMSTATE.AudFlags=0;
    MMSTATE.Weather=mmWeather::Sun;
    NetAudioManager audio;
    allocate(audio);
    char name[]="Custom", other[]="custom";
    assert(audio.AllocateAddOnEngine(name)==0 && audio.AllocateAddOnEngine(other)==1);
    name[0]='X';
    char copy[]="Custom";
    assert(audio.AllocateAddOnEngine(copy)==0 && AudSound::instances==28);
    mmNetworkCarAudio car;
    car.m_EngineAudio.AddOnIndex=0;car.m_bFlags=5;car.SirenActive=1;
    assert(audio.AddVehicle(&car)==0);
    auto sound=car.m_EngineAudio.Sound;
    assert(sound->priority==18 && sound->name=="Custom");
    assert(car.Horn->name=="DIESELHORN" && car.Reverse && car.Siren->playing);
    assert(car.Surface->Skid->names[0]=="Surfacegrassskid" && car.Surface->Skid->flags==3);
    audio.EchoOn(.12f);audio.Update();
    assert(sound->delay==.12f && sound->effect==2 && sound->updates==1);
    audio.EchoOff();audio.Update();
    assert(!sound->effect && sound->updates==1);
    audio.RemoveVehicle(&car,0);
    car.m_EngineAudio.AddOnIndex=42;
    assert(audio.AddVehicle(&car)==0 && errors==1 && car.m_EngineAudio.Sound->name=="ENGINESEDAN1");
}
int main()
{
    vehicles();
    engines();
    addons();
    assert(!NETAUDMGRPTR && !mmOpponentImpactAudio::instances && !AudSound::instances);
    MMSTATE={};
    errors=0;
    bridges();
    assert(AudSound::instances==0 && !MMBRIDGEAUDMGRPTR);
}
"""


if __name__ == "__main__":
    unittest.main()
