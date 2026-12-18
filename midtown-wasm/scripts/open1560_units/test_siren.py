"""Isolated Open1560 siren state tests. No audio device, network or game."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import audio_fields, car_audio, siren, startup
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, section, stage_headers
else:
    import audio_fields, car_audio, siren, startup
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, section, stage_headers

CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"


class SirenTests(unittest.TestCase):
    def test_guards(self):
        with self.assertRaises(ValueError):
            siren.generate("")
        for _, transform in siren.PORTS.values():
            with self.assertRaises(ValueError):
                transform("")

    @unittest.skipUnless(ASM.is_file() and shutil.which("c++"), "requires owner checkout and C++")
    def test_owner_declarations(self):
        source = siren.generate(ASM.read_text())
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as tmp:
            stage = Path(tmp)
            stage_headers(stage)
            impact = "mmcar/opponentimpactaudio.h"
            ports = {**audio_fields.PORTS, **car_audio.PORTS, impact: startup.PORTS[impact], **siren.PORTS}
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
            subprocess.run(compiler + ["-x", "c++", "-c", "-", "-o", "siren.o"], input=source, **options)

    @unittest.skipUnless(ASM.is_file() and shutil.which("c++"), "requires pinned owner assembly and C++")
    def test_clocks_and_routing(self):
        # Compile just the timing, gain and dispatch code against call recorders.
        source = siren.generate(ASM.read_text())
        fragment = "".join((
            section(source, "i16 mmPoliceCarAudio::s_iPlayingFluctuator", "mmNetworkCarAudio::mmNetworkCarAudio()"),
            section(source, "void mmNetworkCarAudio::Reset()", "mmPoliceCarAudio::mmPoliceCarAudio("),
            source[source.index("i32 mmPoliceCarAudio::ExplosionIsPlaying()"):],
        ))
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as temp:
            executable = Path(temp) / "clock"
            subprocess.run(["c++", "-std=c++17", "-O0", "-Wall", "-Wextra", "-Werror", "-x", "c++", "-",
                            "-o", str(executable)], input=FIXTURE + fragment + CHECKS, check=True, text=True,
                           env=dict(os.environ, TMPDIR=temp), cwd=temp, timeout=25)
            subprocess.run([str(executable)], cwd=temp, check=True, timeout=5)


FIXTURE = r"""
#include <algorithm>
#include <cassert>
#include <cmath>
#include <cstdint>
#include <string>
using u16=uint16_t;
int errors=0;
void Errorf(const char*){++errors;}
void Abortf(const char*){assert(false);}
using f32=float;
using i16=int16_t;
using i32=int32_t;
using isize=intptr_t;
struct AudSound {
    int ActiveSound=0, stops=0, loops=0, singles=0, priority=0, field_28=0;
    bool playing=false, spatial=false;
    isize Position=0;
    float volume=0, rate=0, pan=0;
    int IsPlaying(int slot) const {assert(slot==0);return playing;}
    void Stop(){ ++stops;playing=false; }
    void PlayLoop(float a,float b){assert(a==-1 && b==-1);++loops;playing=true;}
    void PlayOnce(float a,float b){assert(a==-1 && b==-1);++singles;playing=true;}
    void SetVolume(float v,int slot){assert(slot==-1);volume=v;}
    void SetFrequency(float v,int slot){assert(slot==-1);rate=v;}
    void SetPan(float v,int slot){assert(slot==-1);pan=v;}
    unsigned position=1;
    void SetPlayPosition(unsigned v){position=v;}
    void SetPriority(int v){priority=v;}
    void Enable3DMode(){spatial=true;}
    void Disable3DMode(){spatial=false;}
};
struct AudManager {
    bool stereo=true;
    bool IsStereo()const{return stereo;}
    static unsigned GetDSound3DMask(){return 2;}
} manager;
AudManager* AudMgr(){return &manager;}
struct {unsigned AudFlags=0;} MMSTATE;
struct Timing {
    float delta=.1f;
    float GetUpdateDelta() const{return delta;}
} timing;
Timing* Sim(){return &timing;}
struct mmNetworkCarAudio;
struct Available {
    std::string calls;
    int added=0,removed=0;
    void AllocatePoliceSiren(){calls+="S";}
    void AllocateReverseBeep(){calls+="R";}
    void AllocateImpacts(){calls+="I";}
    void AllocateSkids(){calls+="T";}
    void AllocateHorn(i16 reverse){calls+=reverse?"H":"h";}
    i16 AddVehicle(mmNetworkCarAudio*){++added;return 4;}
    void RemoveVehicle(mmNetworkCarAudio*,i16 index){assert(index==4);++removed;}
    float distance=0;
    float GetAvailableDistance()const{return distance;}
} available;
Available* NETAUDMGRPTR=nullptr;
struct Matrix;
struct Vector3 {
    float x=0, y=0, z=0;
    Vector3 operator-(Vector3 p)const{return {x-p.x,y-p.y,z-p.z};}
    float Mag2()const{return x*x+y*y+z*z;}
    void Dot(Vector3,Matrix);
};
struct Matrix {
    Vector3 m3;
    Matrix Inverse()const{return {{-m3.x,-m3.y,-m3.z}};}
    Matrix* GetCameraMatrix(){return this;}
} camera;
void Vector3::Dot(Vector3 p,Matrix m){x=p.x+m.m3.x;}
struct City {Matrix* Camera=&camera;} city;
City* CullCity(){return &city;}
struct mmOpponentImpactAudio {
    int updates=0;
    void Update(){++updates;}
    float Volume=0,Pan=0;
};
using mmOpponentSurfaceAudio=struct Tires;
struct mmCarSim {
    struct { ::Matrix Matrix; } ICS;
    struct { int gear=0; int GetCurrentGear()const{return gear;} } Trans;
    struct { float RPM=1000,MaxRPM=6000; } Engine;
    int FrontLeft=1,FrontRight=2,BackLeft=3,BackRight=4;
    float Speed=25;
    const char* GetNodeName(){return "fixture";}
};
struct Tires {
    void SetWheelPointers(int*a,int*b,int*c,int*d){assert(*a==1 && *b==2 && *c==3 && *d==4);}
    float Volume=0,Pan=0,speed=0;
    AudSound* Skid=nullptr;
    void Update(float v){speed=v;}
};
struct Engine {
    const char *m_pcEngineWave=nullptr;
    void ClearName(){m_pcEngineWave=nullptr;}
    void Init(){assert(m_pcEngineWave);}
    float MaxRPM=0;
    AudSound* Sound=nullptr;
    float Pan=0,Volume=0,Doppler=0,rpm=0;
    void UpdateRPM(float v){rpm=v;}
};
struct Shared {
    i16 SirenPhase=0;
    int SirenMode=0;
    AudSound* Siren=nullptr;
    float SirenTime=0,SirenTime2=0,SirenTime3=0,SirenVolume=.95f;
};
struct mmPlayerCarAudio : Shared {
    void FluctuateSlowSiren(); void FluctuateFastSiren();
};
struct mmOpponentCarAudio : Shared {
    Engine m_EngineAudio;
    Vector3* Position=nullptr;
    Tires* Surface=nullptr;
    mmOpponentImpactAudio* Impact=nullptr;
    float DistanceToPlayer2=100000,PreviousDistance=-1,DistanceDelta=0,Distance=0;
    float Volume=1,Pan=0,Doppler=1;
    int SirenActive=0,baseUpdates=0;
    void UpdateDoppler(){++baseUpdates;}
    void AssignSounds(AudSound* engine,AudSound* skid,mmOpponentImpactAudio* impact,AudSound* reverse){
        m_EngineAudio.Sound=engine;Surface->Skid=skid;Impact=impact;assert(!reverse);
    }
    void UnAssignSounds(){m_EngineAudio.Sound=nullptr;Surface->Skid=nullptr;Impact=nullptr;}
};
struct mmNetworkCarAudio : mmOpponentCarAudio {
    static i16 s_iPlayingFluctuator;
    int loads=0,succeedAt=2;
    std::string name;
    mmCarSim* Car=nullptr;
    float field_40=0;
    void SetName(const char* n){name=n;}
    void Load(){if(++loads==succeedAt){m_EngineAudio.m_pcEngineWave="test";m_bFlags=7;}}
    void Update(); void UpdateAudio(); void RemoveFromManager();
    void Reset(); void Init(mmCarSim*,u16); void LoadSucessful(mmCarSim*);
    float m_fHornVolume=.25f, ReverseVolume=.87f;
    AudSound *Horn=nullptr,*Reverse=nullptr;
    int m_bFlags=7, IndexNumber=1;
    void FluctuateSlowSiren(); void FluctuateFastSiren();
    void StartSiren(); void StopSiren(); void DeactivateAudio();
    void CalculateDistToPlayer2(); void CalculateDoppler(); void UpdateDoppler();
};
struct mmPoliceCarAudio : mmOpponentCarAudio {
    static i16 s_iPlayingFluctuator;
    float FadeVolume=.95f, VoiceVolume=1, ExplosionVolume=1, DamageTime=.01f;
    int SirenDamaged=0, SirenFading=0, field_10F=0;
    AudSound *Voice=nullptr,*Explosion=nullptr;
    void FluctuateSlowSiren();void FluctuateFastSiren();
    void StartSiren();void StopSiren();void PlayVoice();void PlayExplosion();void DamageSiren();
    int ExplosionIsPlaying();
    void UpdateDoppler();void UpdateDoppler(float);void Update(int,float,float);
    void AssignSounds(AudSound*,AudSound*,AudSound*,AudSound*,mmOpponentImpactAudio*,AudSound*);
    void UnAssignSounds();
};
"""

CHECKS = r"""
static bool eq(float a,float b){return std::abs(a-b)<.00001f;}
static void player()
{
    mmPlayerCarAudio p;AudSound signal;p.Siren=&signal;
    p.SirenTime=2;p.FluctuateSlowSiren();
    assert(signal.ActiveSound==2 && signal.loops==1 && eq(p.SirenTime2,.1f));
    p.SirenTime2=.65f;p.FluctuateSlowSiren();assert(signal.ActiveSound==0);
    p.SirenTime=0;p.SirenTime3=21;p.FluctuateSlowSiren();
    assert(signal.ActiveSound==1 && p.SirenMode==1 && p.SirenTime3==0);
    p.SirenTime=5.95f;p.FluctuateFastSiren();
    assert(signal.ActiveSound==3 && p.SirenPhase==1);
    p.FluctuateFastSiren();assert(p.SirenPhase==3 && signal.ActiveSound==1);
    p.FluctuateFastSiren();assert(p.SirenPhase==2 && signal.ActiveSound==3);
    p.SirenTime=.65f;p.FluctuateFastSiren();assert(p.SirenPhase==0 && signal.ActiveSound==1);
    p.SirenTime3=19;p.FluctuateFastSiren();
    assert(p.SirenMode==0 && p.SirenTime3==0 && signal.ActiveSound==0);
    NETAUDMGRPTR=&available;
    p.SirenTime=0;p.SirenTime3=11;p.FluctuateSlowSiren();
    assert(p.SirenMode==1 && signal.ActiveSound==1);
    NETAUDMGRPTR=nullptr;
}
static void peers()
{
    mmNetworkCarAudio a,b;AudSound first,second,engine,horn,reverse,skid;
    Tires tires;mmOpponentImpactAudio impact;
    a.Surface=&tires;a.Impact=&impact;a.m_EngineAudio.Sound=&engine;
    a.StartSiren();assert(!a.SirenActive && engine.stops==1);
    a.Siren=&first;b.Siren=&second;
    a.StartSiren();assert(a.SirenActive && first.playing);
    a.SirenTime=b.SirenTime=2;
    MMSTATE.AudFlags=2;
    a.FluctuateSlowSiren();
    assert(first.ActiveSound==2 && eq(first.volume,.95f) && a.s_iPlayingFluctuator);
    b.FluctuateSlowSiren();
    assert(second.loops==0 && eq(b.SirenTime,2.1f) && b.SirenTime3==0);
    a.SirenTime2=2.7f;a.FluctuateSlowSiren();assert(!a.s_iPlayingFluctuator);
    b.FluctuateSlowSiren();assert(second.ActiveSound==2);
    b.StopSiren();
    assert(!b.SirenActive && !second.playing && !b.s_iPlayingFluctuator);
    a.SirenMode=1;a.SirenTime=13.95f;a.FluctuateFastSiren();
    assert(a.SirenPhase==0);a.FluctuateFastSiren();assert(a.SirenPhase==1);
    a.FluctuateFastSiren();assert(a.SirenPhase==3 && first.ActiveSound==1);
    a.SirenTime=.41f;a.FluctuateFastSiren();assert(a.SirenPhase==2 && first.ActiveSound==3);
    a.SirenTime=1.1f;a.FluctuateFastSiren();assert(a.SirenPhase==0 && first.ActiveSound==1);
    a.SirenTime3=35;a.FluctuateFastSiren();assert(a.SirenMode==0 && first.ActiveSound==0);
    MMSTATE.AudFlags=0;a.Horn=&horn;a.Reverse=&reverse;
    Vector3 position{3,4,0};a.Position=&position;
    a.CalculateDistToPlayer2();
    assert(a.DistanceToPlayer2==25 && a.PreviousDistance==7 && a.DistanceDelta==0);
    position={2,4,0};a.CalculateDistToPlayer2();a.UpdateDoppler();
    assert(a.DistanceDelta==1 && a.Doppler>1 && a.Volume>1);
    assert(eq(a.Pan,.2f/3) && impact.Pan==a.Pan && horn.pan==a.Pan && first.rate==a.Doppler);
    position={};a.CalculateDistToPlayer2();a.UpdateDoppler();assert(a.Pan==0);
    position.x=200;a.CalculateDistToPlayer2();a.UpdateDoppler();
    assert(a.Doppler==1 && horn.volume==0 && first.volume==0 && reverse.pan==0);
    tires.Skid=&skid;horn.playing=skid.playing=true;a.DeactivateAudio();
    assert(!a.Horn && !a.Siren && !a.Reverse && !tires.Skid && !a.Impact);
    assert(!horn.playing && !first.playing && !skid.playing && !a.m_EngineAudio.Sound);
    assert(engine.priority==13 && a.IndexNumber==-1 && !a.SirenActive && !a.m_bFlags);
}
static void patrol()
{
    mmPoliceCarAudio p;AudSound signal,voice,impactSound,engine,skid;
    Tires tires;mmOpponentImpactAudio impact;Vector3 position;
    p.Surface=&tires;p.Position=&position;
    MMSTATE.AudFlags=2;
    p.AssignSounds(&signal,&impactSound,&engine,&skid,&impact,&voice);
    assert(signal.spatial && impactSound.spatial && signal.Position==reinterpret_cast<isize>(&position));
    p.StartSiren();p.StartSiren();
    assert(signal.loops==1 && p.SirenActive && p.m_EngineAudio.Sound==&engine && engine.stops==2);
    p.SirenTime=2;p.Update(0,400,8);
    assert(signal.ActiveSound==2 && tires.speed==8 && p.m_EngineAudio.rpm==0);
    p.StopSiren();assert(!p.SirenActive && !p.s_iPlayingFluctuator && !signal.playing);
    MMSTATE.AudFlags=0;p.Volume=.5f;p.Doppler=1.25f;p.Pan=-.1f;p.StartSiren();
    assert(eq(signal.volume,.475f) && eq(signal.rate,1.25f));
    p.PlayVoice();p.PlayVoice();assert(voice.singles==1 && eq(voice.volume,.625f));
    p.UpdateDoppler();assert(p.baseUpdates==1 && eq(signal.volume,.85f) && voice.pan==-.1f);
    p.PlayExplosion();assert(p.field_10F && p.SirenDamaged && !p.SirenActive && p.ExplosionIsPlaying());
    assert(eq(signal.rate,.625f));
    p.DamageTime=1.25f;p.DamageSiren();assert(eq(signal.rate,1.25f*.45f));
    p.DamageTime=1.8f;p.DamageSiren();assert(eq(p.FadeVolume,.475f));
    for(int i=0;i<3;++i)p.DamageSiren();
    assert(!p.SirenDamaged && !signal.playing);
    p.Update(0,800,11);assert(tires.speed==11 && p.m_EngineAudio.rpm==800);
    p.StartSiren();p.SirenFading=1;p.FadeVolume=.21f;p.UpdateDoppler(.2f);
    assert(!p.SirenActive && !p.SirenFading && eq(p.FadeVolume,p.SirenVolume));
    MMSTATE.AudFlags=2;p.UnAssignSounds();
    assert(!p.Siren && !p.Explosion && !p.Voice && !p.Impact && !p.m_EngineAudio.Sound);
    assert(!voice.playing && !signal.spatial && !impactSound.spatial);
}
static void routing()
{
    mmCarSim car;
    mmNetworkCarAudio net;
    NETAUDMGRPTR=&available;
    MMSTATE.AudFlags=0;
    net.Init(&car,0);
    assert(net.name=="default" && net.loads==2 && net.m_EngineAudio.MaxRPM==6000);
    assert(available.calls=="SRITH" && net.IndexNumber==-1 && net.Position==&car.ICS.Matrix.m3);
    car.ICS.Matrix.m3={200,0,0};
    net.Update();assert(!available.added);
    car.ICS.Matrix.m3={10,0,0};
    net.Update();net.Update();assert(available.added==1 && net.IndexNumber==4);
    mmOpponentImpactAudio impact;
    AudSound reverse;
    net.Impact=&impact;net.Reverse=&reverse;
    car.Trans.gear=-1;net.UpdateAudio();net.UpdateAudio();
    assert(reverse.playing && reverse.loops==1 && reverse.position==0);
    assert(impact.updates==2 && net.Surface->speed==25 && net.m_EngineAudio.rpm==1000);
    car.Trans.gear=1;net.UpdateAudio();assert(!reverse.playing);
    car.ICS.Matrix.m3={0,0,300};
    net.UpdateAudio();assert(available.removed==1 && impact.updates==3);
    auto* surface=net.Surface;
    net.Init(&car,1);
    assert(net.Surface==surface && errors==1 && available.removed==2 && net.loads==4);
    delete net.Surface;
    NETAUDMGRPTR=nullptr;
}
int main() {player();peers();patrol();routing();}
"""


if __name__ == "__main__":
    unittest.main()
