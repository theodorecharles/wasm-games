"""Synthetic Open1560 weather and audio preference checks, no device I/O."""

import hashlib
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
import unittest

if __package__:
    from . import weather_audio
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    import weather_audio
    from test_paths import ENGINE_ROOT, TEST_ROOT


SOURCE = ENGINE_ROOT / "code/midtown"
CXX = os.environ.get("OPEN1560_HOST_CXX", "c++")


def surface_reference(asm, name):
    # Independently replay the original offset stores. Leave the three bytes
    # of implicit alignment after the flag outside this comparison.
    body = asm.split(f"?Set{name}SurfaceAudioInfos@@YAXXZ PROC PUBLIC", 1)[1].split(" ENDP", 1)[0]
    pattern = (r"^    (mov|fstp?) (\w+) ptr \[\?SURFACEAUDIOINFO@@3PAUtagSurfaceAudioInfo@@A"
               r"(?:\+([0-9A-F]+)h?)?\](?:, (\S+))?$")
    data = bytearray(264)
    locations = set()
    for op, size, offset, value in re.findall(pattern, body, re.M):
        start = int(offset or "0", 16)
        width = {"dword": 4, "word": 2, "byte": 1}[size]
        if op == "mov":
            bits = {"eax": 0, "ax": 0, "al": 0, "cx": -1, "dx": 1}.get(value)
            if bits is None:
                bits = int(value.rstrip("h"), 16)
            stored = (bits % (1 << (width * 8))).to_bytes(width, "little")
        else:
            stored = struct.pack("<f", 1.25 / 60)
        data[start:start + width] = stored
        locations.update(range(start, start + width))
    if locations != {i for i in range(264) if i % 44 not in (5, 6, 7)}:
        raise AssertionError("Incomplete original surface table")
    return ",".join(map(str, data))


class RevisionTest(unittest.TestCase):
    def test_unpinned_source(self):
        with self.assertRaises(ValueError):
            weather_audio.generate("")


@unittest.skipUnless((SOURCE / "game.asm").is_file(), "requires pinned local Open1560 checkout")
class WeatherTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.asm = (SOURCE / "game.asm").read_text()
        cls.cpp = weather_audio.generate(cls.asm)

    def test_layout_guards(self):
        for path, (expected, transform) in weather_audio.PORTS.items():
            original = (SOURCE / path).read_text()
            self.assertEqual(expected, hashlib.sha256(original.encode()).hexdigest())
            self.assertNotEqual(transform(original), original)
            with self.assertRaises(ValueError):
                transform("")
        self.assertNotIn("$asc_", self.cpp)

    def test_import_boundaries(self):
        # All mixer and music operations remain on the supplied manager.
        code = self.cpp.split("void mmPlayerConfig::SetAudio()", 1)[1].split("\n}", 1)[0]
        original = self.asm.split("?SetAudio@mmPlayerConfig@@QAEXXZ PROC PUBLIC", 1)[1].split(" ENDP", 1)[0]
        self.assertEqual(re.findall(r"call \?(\w+)@AudManager@@", original),
                         re.findall(r"(?:AudManager::|AudMgr\(\)->)(\w+)\(", code))
        self.assertEqual(code.count("MMSTATE.HasMidtownCD"), 2)
        self.assertNotIn("MMSTATE.HasMidtownCD =", code)
        self.assertNotIn("void AudManager::", self.cpp)
        self.assertNotIn("void AudSound::", self.cpp)

    @unittest.skipUnless(shutil.which(CXX), "requires a native C++ compiler")
    def test_native(self):
        headers = []
        for path, (_, transform) in weather_audio.PORTS.items():
            body = transform((SOURCE / path).read_text())
            headers.append(body.split("#pragma once", 1)[1])
        original = (SOURCE / "mmcityinfo/playercfg.h").read_text()
        cfg = re.search(r"struct mmAudioCFG\n\{[^}]*\};", original)[0]
        source = FIXTURE + cfg + CONFIG + "\n".join(headers)
        source += self.cpp[len(weather_audio.HEADERS):] + CHECKS
        for condition in ("Clear", "Snow", "Rain", "Clear"):
            expected = surface_reference(self.asm, condition)
            source += f"\nSet{condition}SurfaceAudioInfos(); checkTable({{{expected}}});"
        source += "\n}\n"
        TEST_ROOT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="weather-audio-", dir=TEST_ROOT) as tmp:
            exe = str(Path(tmp) / "probe")
            subprocess.run(["nice", "-n", "15", CXX, "-std=c++17", "-Wall", "-Wextra", "-Werror", "-O1",
                            "-fsanitize=undefined,address", "-fno-sanitize-recover=all", "-x", "c++",
                            "-", "-o", exe], input=source, text=True, check=True)
            subprocess.run([exe], check=True, timeout=20)


FIXTURE = r"""
#include <array>
#include <cassert>
#include <cstring>
#include <cstdint>
#include <memory>
#include <string>
#include <vector>
using u8=uint8_t;
using u32=uint32_t;
using i16=int16_t;
using i32=int32_t;
using f32=float;
#define ARTS_IMPORT
#define check_size(T,sz)
enum class mmTimeOfDay { Noon, Night };
enum class mmWeather { Sun, Rain };
struct State {
    float WaveVolume=.8f, CDVolume=.7f, AudBalance=-.1f;
    int AudFlags=4;
    short AudNumChannels=-1;
    char AudDeviceName[200]="first";
    bool HasMidtownCD=false;
    mmTimeOfDay TimeOfDay=mmTimeOfDay::Noon;
    mmWeather Weather=mmWeather::Rain;
} MMSTATE;
struct AudManager {
    static u32 GetSoundFXOnMask(){return 4;}
    static u32 GetCDMusicOnMask(){return 8;}
    static u32 GetEchoOnMask(){return 32;}
    std::string trace;
    std::string device;
    i16 effects=-1,music=-1,disableFX=-1,disableMusic=-1;
    bool playing=false;
    void Disable(i16 a,i16 b){trace+='d';disableFX=a;disableMusic=b;}
    void Enable(char* n,i16 a,i16 b){trace+='e';device=n;effects=a;music=b;}
    void AssignCDVolume(float v){trace+='m';assert(v==MMSTATE.CDVolume);}
    short CDIsPlaying(){trace+='?';return playing;}
    int PlayCDTrack(int t,int r){trace+='p';assert(t==3&&r==1);return 1;}
    void AssignWaveVolume(float v){trace+='v';assert(v==MMSTATE.WaveVolume);}
    void AssignWaveBalance(float v){trace+='b';assert(v==MMSTATE.AudBalance);}
    void AssignCDBalance(float v){trace+='c';assert(v==MMSTATE.AudBalance);}
} audio;
AudManager* AudMgr(){return &audio;}
class AudSound { public:
    static inline std::vector<std::unique_ptr<AudSound>> registry;
    static unsigned Get2DFlags(){return 1;}
    static unsigned GetFreqChange2DFlags(){return 2;}
    unsigned flags;
    std::string name;
    int priority=0,loops=0,plays=0,stops=0;
    float volume=0,pan=0,frequency=0;
    bool playing=false;
    AudSound(unsigned f,int n,int g):flags(f){assert(n==1&&g==-1);registry.emplace_back(this);}
    void Load(char* s,int slot){name=s;assert(!slot);}
    void SetPriority(int p){priority=p;}
    void SetVolume(float v,int n){assert(n==-1);volume=v;}
    void SetPan(float v,int n){assert(n==-1);pan=v;}
    void SetFrequency(float v,int n){assert(n==-1);frequency=v;}
    bool IsPlaying(int n){assert(!n);return playing;}
    void Stop(){playing=false;++stops;}
    void PlayLoop(float x,float y){assert(x==-1&&y==-1);playing=true;++loops;}
    void PlayOnce(float x,float y){assert(x==-1&&y==-1);playing=true;++plays;}
};
void lighting(){}
struct mmInstance { static inline void (*StaticLighter)()=lighting; };
struct mmSky { static inline int DoFlash=0; };
struct City { float FogEnd=67.f; } city;
City* CullCity(){return &city;}
struct Clock { float dt=.25f; float GetUpdateDelta(){return dt;} } clockData;
Clock* Sim(){return &clockData;}
"""

CONFIG = r"""
struct mmPlayerConfig {mmAudioCFG Audio{}; void SetAudio();void GetAudio();};
"""

CHECKS = r"""
void checkTable(const std::array<unsigned char,264>& bytes)
{
    static_assert(sizeof(SURFACEAUDIOINFO)==264);
    const auto* actual=reinterpret_cast<unsigned char*>(SURFACEAUDIOINFO);
    for(size_t i=0;i<bytes.size();++i)
        if(i%44<5 || i%44>=8)
            assert(actual[i]==bytes[i]);
}
int main()
{
    mmPlayerConfig config;
    config.GetAudio();
    auto& cfg=config.Audio;
    assert(cfg.WavVol==.8f && cfg.CDVol==.7f && cfg.Bal==-.1f && cfg.Flags==4);
    assert(cfg.Channels==UINT32_MAX && !std::strcmp(cfg.DeviceName,"first"));
    cfg.WavVol=.3f;cfg.CDVol=.4f;cfg.Bal=.2f;cfg.Channels=16;
    std::strcpy(cfg.DeviceName,"new device");
    config.SetAudio();
    assert(audio.trace=="vbc" && MMSTATE.AudNumChannels==16);
    assert(MMSTATE.WaveVolume==.3f && MMSTATE.CDVolume==.4f && MMSTATE.AudBalance==.2f);
    audio.trace.clear();cfg.Flags=8;config.SetAudio();
    assert(audio.trace=="devbc" && audio.device=="new device" && audio.effects==0 && audio.music==8);
    assert(audio.disableFX==1 && !audio.disableMusic);
    audio.trace.clear();cfg.Flags=4;config.SetAudio();assert(audio.trace=="devbc");
    MMSTATE.HasMidtownCD=true;
    audio.trace.clear();cfg.Flags=12;config.SetAudio();assert(audio.trace=="dem?pvbc");
    audio.trace.clear();cfg.Flags=4;config.SetAudio();assert(audio.trace=="devbc");
    audio.trace.clear();audio.playing=true;cfg.Flags=12;config.SetAudio();assert(audio.trace=="dem?vbc");
    std::memset(cfg.DeviceName,'x',sizeof(cfg.DeviceName));
    config.SetAudio();assert(std::strlen(MMSTATE.AudDeviceName)==199);
    std::memset(MMSTATE.AudDeviceName,'y',sizeof(MMSTATE.AudDeviceName));
    config.GetAudio();assert(std::strlen(cfg.DeviceName)==199);

    mmRainAudio day;
    assert(AudSound::registry.size()==2 && day.Current==day.ExteriorLoop);
    assert(day.ExteriorLoop->name=="Rainexterior" && day.InteriorLoop->name=="Raininterior");
    assert(day.ExteriorLoop->volume==.82f && day.InteriorLoop->volume==.85f);
    day.Update();day.Update();assert(day.ExteriorLoop->loops==1 && day.Elapsed==0);
    day.SetInterior(1);day.SetInterior(1);
    assert(day.Current==day.InteriorLoop && day.InteriorLoop->loops==1 && day.ExteriorLoop->stops==1);
    day.SetInterior(0);assert(day.InteriorLoop->stops==1 && day.ExteriorLoop->loops==2);
    MMSTATE.Weather=mmWeather::Sun;
    day.SetInterior(1);assert(day.Current==day.InteriorLoop && day.InteriorLoop->loops==1);
    MMSTATE.Weather=mmWeather::Rain;
    MMSTATE.TimeOfDay=mmTimeOfDay::Night;
    mmRainAudio night;
    assert(AudSound::registry.size()==6);
    auto *left=night.ThunderLeft,*right=night.ThunderRight;
    assert(left->flags==2 && left->name=="Thunder" && right->frequency==.8f);
    assert(left->pan==-.2f && right->pan==.2f && left->priority==12);
    MMSTATE.AudFlags=32;night.Update();
    assert(night.Sheltered && left->pan==0 && right->volume==.85f && night.InteriorLoop->volume==0);
    MMSTATE.AudFlags=0;night.Update();
    assert(!night.Sheltered && left->pan==-20 && right->pan==20 && night.ExteriorLoop->volume==.76f);
    night.Elapsed=13;night.Update();assert(mmSky::DoFlash==0 && !night.FlashPhase);
    night.Update();assert(mmSky::DoFlash==1 && !mmInstance::StaticLighter && city.FogEnd==0);
    mmSky::DoFlash=0;night.Update();
    assert(mmSky::DoFlash==1 && mmInstance::StaticLighter==lighting && city.FogEnd==67);
    night.Elapsed=15;night.Update();assert(left->plays==1 && night.SecondPending && night.Elapsed==.25f);
    night.Elapsed=1;night.Update();assert(!right->plays);
    night.Update();assert(right->plays==1 && !night.SecondPending && !night.FlashPhase);
    night.Elapsed=15;night.Update();assert(left->plays==1 && night.SecondPending);
    night.Update();night.Elapsed=2;night.Update();assert(right->plays==1 && !night.SecondPending);
"""


if __name__ == "__main__":
    unittest.main()
