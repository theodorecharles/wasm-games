"""Verify the pinned game modes with synthetic tracks and isolated call observers."""

from pathlib import Path
from hashlib import sha256
import os
import tempfile
import subprocess
import unittest
import shutil

if __package__:
    from . import single, startup
    from .race_loop import generate, PORTS
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_profile_write import BUFFER_OUTPUT
    from .single import PORTS as SINGLE
    from .hud import PORTS as HUD
else:
    import single
    import startup
    from race_loop import generate, PORTS
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_profile_write import BUFFER_OUTPUT
    from single import PORTS as SINGLE
    from hud import PORTS as HUD

CODE = ENGINE_ROOT / "code/midtown"


class RaceTests(unittest.TestCase):
    def test_wrong_assembly(self):
        with self.assertRaisesRegex(ValueError, "Expected pinned"):
            generate("?InitGameObjects@mmSingleBlitz@@UAEXXZ PROC PUBLIC\n")

    @unittest.skipUnless(CODE.is_dir(), "requires pinned source")
    def test_cross_unit_layout(self):
        for path, (digest, patch) in PORTS.items():
            raw = (CODE / path).read_bytes()
            self.assertEqual(sha256(raw).hexdigest(), digest)
            updated = patch(raw.decode())
            with self.assertRaises(ValueError):
                patch(updated)
        waypoints = SINGLE["mmgame/waypoints.h"][1]((CODE / "mmgame/waypoints.h").read_text())
        hud = HUD["mmgame/hudmap.h"][1]((CODE / "mmgame/hudmap.h").read_text())
        self.assertIn("mmVoiceCommentary* Commentary;", waypoints)
        for name in ("mmSingleBlitz", "mmSingleCircuit", "mmGameSingle"):
            self.assertIn(f"friend class {name};", hud)

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires pinned source and C++")
    def test_races(self):
        source = generate((CODE / "game.asm").read_text())
        methods = source[source.index("static void StartCruiseSounds"):source.index("static bool ProfileSavePath(")]
        self.compile_and_run(FIXTURE + methods + CHECKS)

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires pinned source and C++")
    def test_standings(self):
        source = generate((CODE / "game.asm").read_text())
        methods = source[source.index("static double RaceDistance("):source.index("// The payload follows mmInfoBase.")]
        self.compile_and_run(FIXTURE + methods + STANDINGS)

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires pinned source and C++")
    def test_profile_roundtrip(self):
        assembly = (CODE / "game.asm").read_text()
        load = generate(assembly)
        load = load[load.index("static bool ProfileSavePath("):]
        save = single._checksum(assembly)
        save = save[:save.index("template <class Visitor>")] + save[save.index("u32 mmPlayerRecord::ComputeCRC("):]
        constructors = startup._CONSTRUCTORS
        constructors = constructors[constructors.index("mmPlayerRecord::mmPlayerRecord()"):]
        self.compile_and_run(PROFILE + BUFFER_OUTPUT + constructors + load + save + VERIFY_PROFILE)

    def compile_and_run(self, unit):
        scratch = TEST_ROOT / "manager"
        scratch.mkdir(parents=True, mode=0o700, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=scratch) as directory:
            path = Path(directory) / "races"
            subprocess.run(["c++", "-std=c++17", "-I" + str(CODE), "-x", "c++", "-", "-o", str(path)],
                           input=unit, text=True, env=dict(os.environ, TMPDIR=directory),
                           cwd=directory, timeout=20, check=True)
            subprocess.run([str(path)], cwd=directory, timeout=5, check=True)


FIXTURE = r"""
#include <algorithm>
#include <cassert>
#include <cmath>
#include <cstddef>
#include <string>
#include <vector>
#include <cstring>
#include <cstdio>
#include <limits>
#define ARTS_STANDALONE
#define ARTS_FORCEINLINE inline
#define ARTS_DEG_TO_RAD 0.017453292f
#include "core/pointer.h"
using f32 = float;
using i32 = int;
using i16 = short;
using u32 = unsigned;
namespace mem {
    template<class T,class S> T bit_cast(S value) {
        static_assert(sizeof(T)==sizeof(S));
        T result;
        std::memcpy(&result,&value,sizeof(T));
        return result;
    }
}
using LocString = const char;
#define LOC_STRING(ID) #ID
#define LOC_TEXT(s) s
struct string {
    std::string value;
    string SubString(int n){ return {std::to_string(n)}; }
    char* get(){return value.data();}
    LocString* get_loc(){return value.c_str();}
};
char LocPlayerName[]="guest";
enum class mmSkillLevel { Amateur, Professional };
int CHEATING=0;
struct mmPlayerRecord { unsigned char gap88[0x5c]{}; };
struct mmPlayerData {
    mmPlayerRecord CheckpointRecords[12],BlitzRecords[12],CircuitRecords[12];
    i32 Progress=7,Difficulty=0;
    i32 GetCheckpointPassed();
    i32 GetCircuitPassed();
    i32 GetBlitzPassed();
    i32 GetTotalPassed();
    i32 GetTotalScore();
    void ResolveCheckpointProgress();
    i32 RegisterFinish(mmPlayerRecord,i32,i32);
    char PlayerName[10]="saved";
    bool Loaded=false,progress=false;
    int saves=0;
    char* GetFileName(){return PlayerName;}
    char* GetName(){return PlayerName;}
    void Save(char*, int mode){assert(mode==1); ++saves;}
    bool GetCheckpointProgress(int){return progress;}
} MMCURRPLAYER;
struct {int CheckpointCount=7,CircuitCount=7,BlitzCount=7;} city;
struct {auto GetCurrentCity(){return &city;}} cities;
auto CityList(){return &cities;}
enum class mmGameMode {Cruise,Checkpoint,Circuit=3,Blitz=4};
enum class mmGameState {Running=-1,Menus,Drive};
struct {
    mmGameMode GameMode=mmGameMode::Checkpoint;
    mmGameState GameState=mmGameState::Running;
    int EventId=13,NumLaps=4;
    bool HasMidtownCD=false,DisableDamage=false;
    mmSkillLevel Difficulty=mmSkillLevel::Amateur;
    f32 CopDensity=1, AmbientDensity=0.5f, MaxOpponents=2, RaceDifficulty=2;
    i32 TimeOfDay=0,Weather=0;
    char CarName[80]="car";
} MMSTATE;
struct Race {
    int GetNumRaces(){return 15;}
    i32 GetNumCops(int,mmSkillLevel){return 1;}
    f32 GetAmbientDensity(int,mmSkillLevel){return 0.5f;}
    i32 GetTimeOfDay(int,mmSkillLevel){return 0;}
    i32 GetWeather(int,mmSkillLevel){return 0;}
    i32 GetNumLaps(int,mmSkillLevel){return 4;}
    i32 GetNumOpponents(int,mmSkillLevel){return 2;}
};
struct { f32 ScoringBias=1.5f; i32 UnlockScore=500; } vehicle;
struct { auto GetVehicleInfo(const char*) { return &vehicle; } } vehicles;
auto VehList(){return &vehicles;}
struct Vector3 {
    float x,y,z;
    Vector3(float x=0,float y=0,float z=0):x(x),y(y),z(z){}
};
struct { float GetUpdateDelta(){return 0.25f;} } sim;
auto Sim(){return &sim;}
struct AudSound {
    int flags,count,priority=0,loaded=-1,ActiveSound=-1,plays=0,loops=0,stops=0;
    bool playing=false;
    std::string names[7];
    f32 volumes[7]{};
    static int Get2DFlags(){return 42;}
    static int GetFreqChange2DFlags(){return 51;}
    AudSound(int flags,int count,int end):flags(flags),count(count){assert(end==-1);}
    void Load(char* name,int slot){assert(slot>=0 && slot<count); names[loaded=slot]=name;}
    void SetVolume(f32 value,int index){assert(index==-1 && loaded!=-1);volumes[loaded]=value;}
    void SetPriority(int value){priority=value;}
    void PlayOnce(f32 a, f32 b){assert(a==-1 && b==-1);++plays;}
    void PlayLoop(f32 a, f32 b){assert(a==-1 && b==-1);++loops;}
    void Stop(){++stops;}
    bool IsPlaying(int channel){assert(channel==0);return playing;}
};
struct {
    int resets=0,stops=0,tracks=0;
    void Reset(){++resets;}
    void StopCD(){++stops;}
    void PlayCDTrack(int n, int mode){assert(n==114 && mode==1);++tracks;}
} audio;
auto AudMgr(){return &audio;}
struct {int loads=0; void LoadCopVoice(){++loads;} bool QueueInCopVoice(float t){assert(t==2.5f);return false;}} cop;
auto AiAudMgr(){return &cop;}
struct {int resets=0; void Reset(){++resets;}} input;
auto GameInput(){return &input;}
struct mmVoiceCommentary {
    int calls=0,wins=0,damage=0,penalties=0,unlocked=0,place=-1;
    void PlayPreRace(){++calls;}
    void PlayEndRaceDamage(){++damage;}
    void PlayWinResults(){++wins;}
    void PlayUnlock(int n){unlocked=n;}
    void PlayTimePenalty(){++penalties;}
    void PlayResults(i16 n){place=n;}
};
struct mmPlayerCarAudio {
    unsigned char gap20[8];
    struct {
        unsigned char before[0x44];
        f32 m_fMinVolume[2], m_fMaxPitch[2], m_fMaxVolume[2];
        unsigned char after[0x34];
    } m_EngineAudio;
    unsigned char tail[0x48];
} engine;
static_assert(sizeof(engine)==0xe0);
struct mmWaypoints;
struct mmCar {
    struct {
        f32 ResetRotation=0,CurrentDamage=0;
        Vector3 pos,Dimensions;
        bool EnableDamage=true;
        mmPlayerCarAudio* PlayerCarAudio=&engine;
        void SetResetPos(Vector3& point){pos=point;}
    } Sim;
    struct { i16 ChainId=1; int resets=0; void Reset(){++resets;} } Model;
    struct { struct { Vector3 m3; operator int() const {return 42;} } Matrix; } ics;
    auto GetICS(){return &ics;}
    int resets=0;
    void Reset(){++resets;}
};
struct {
    int NumOpponents=0;
    struct { mmCar Car; bool IsFinished=false; } rivals[64];
    auto Opponent(int n){assert(n>=0 && n<NumOpponents);return &rivals[n];}
} AIMAP;
struct Timer {
    int starts=0,stops=0,resets=0;
    f32 value=15.0f;
    void Start(){++starts;}
    void Stop(){++stops;}
    void Reset(){++resets;}
    f32 GetTime(){return value;}
};
struct Circuit {int completed_=0;f32 time_=0;};
struct mmPlayer {
    struct { mmWaypoints* Waypoints=nullptr; } HudMap;
    mmCar Car;
    struct {
        int stops=0,starts=0,resets=0,place=0,total=0;
        std::string message,other;
        bool top=false;
        void SetMessage(LocString* text,f32,bool flag){message=text;top=flag;}
        void SetMessage2(LocString* text){other=text;}
        void SetStandings(int n,int count){place=n;total=count;}
        void StopTimers(){++stops;}
        void StartTimers(){++starts;}
        void ResetTimers(){++resets;}
        Timer BlitzTimer, ClockTimer, LapTimer;
        Circuit circuit;
        Circuit* CircuitHud=&circuit;
    } Hud;
    int resets=0,pre=0,post=0,ForceStop=0,Score=0;
    bool InPreRaceCam=false,damaged=false;
    bool IsMaxDamaged(){return damaged;}
    void ResetDamage(){damaged=false;}
    void SetPostRaceCam(){++post;}
    void Reset(){++resets;}
    void SetPreRaceCam(){++pre;}
};
int failures=0;
std::vector<std::string> paths;
struct mmWaypoints {
    mmVoiceCommentary* Commentary=nullptr;
    int mode,laps,extra;
    int field_30=0,field_48=0,Count=4,deactivations=0,Cleared=1,Current=1;
    Vector3 locations[4];
    void GetWaypoint(int n,Vector3& point){assert(n>=0 && n<Count && n<4);point=locations[n];}
    void DeactivateFinish(){++deactivations;}
    bool AnyAIWPHit(u32& mask,i16,int,Vector3,f32){
        if(mask&2) return false;
        mask|=2;
        return true;
    }
    bool AIWPHit(int n,i16,int,Vector3,f32){return n==1;}
    int Init(mmPlayer* player, char* path, int m, int zero, int n, int x) {
        assert(player && zero==0);
        mode=m;laps=n;extra=x;
        paths.emplace_back(path);
        if(failures>0){--failures;return 0;}
        return 1;
    }
    void GetStart(Vector3& pos){pos={1,2,3};}
    f32 GetStartAngle(){return 90;}
};
struct ResultsUI {
    std::string message;
    void SetMessage(LocString* value){message=value;}
    bool next=true;
    std::vector<std::string> names;
    void AddName(i32,char* n,f32){ names.emplace_back(n); }
    void EnableNextRace(){next=true;}
    void DisableNextRace(){next=false;}
};
struct Menu {
    ResultsUI result;
    ResultsUI* Results=&result;
    int locks=0,escapes=0,shown=0;
    void Lock(){++locks;}
    void ProcessEscape(int){++escapes;}
    bool IsEnabled(){return shown;}
    void ShowResults(){++shown;}
};
struct mmGame {
    static constexpr int MaxOpponents=64;
    string OpponentNames,FinishMessages;
    Menu menu;
    Menu* Popup=&menu;
    struct {
        int saves=0;
        std::vector<int> laps;
        void Save(char*,int){++saves;}
        bool CheckCircuit(char*,f32,i32,char*,i32,i32 score){laps.push_back(score);return true;}
        bool CheckBlitz(char*,f32,i32,char*,i32,i32){return true;}
        bool CheckCheckpoint(char*,f32,i32,char*,i32,i32){return true;}
    } MiscData;
    Ptr<Race> RaceData=arnew Race();
    bool IsChicago=true;
    int CalculateRaceScore(i32,i32);
    struct { int Place=0; bool Enabled=false; } OppIcons[64];
    bool MiscDataLoaded=false,ShowResults=false;
    Ptr<mmPlayer> Player=arnew mmPlayer();
    Ptr<mmVoiceCommentary> VoiceCommentary=arnew mmVoiceCommentary();
    Ptr<AudSound> StartSounds;
    char RaceDir[40]="city",MapName[40]="map";
    Vector3 ResetPosition;
    int GameState=0,resets=0;
    f32 GameStateWait=0;
    void Reset(){++resets;}
    int GetCDTrack(i16 id){return 110+id;}
};
#define RACE_STEPS void UpdateGame(); int enabled=0; void EnableRacers(){++enabled;} int RegisterFinish(); int ProgressCheck(i32,i32);
#define RACE_SCORES RACE_STEPS i16 NumFinished=0, OppFinishPositions[64]{}; i32 OppNumCheck[64]{}; \
    void FinishMessage(i32,i32); void UpdateScore();
struct mmGameSingle:mmGame {
    RACE_SCORES
    u32 OppWaypointMask[64]{};
    mmWaypoints* Waypoints=nullptr;
    f32 RespawnPosition=0;
    bool InWater=false;
    void InitGameObjects();
    void HitWaterHandler();
    ~mmGameSingle(){delete Waypoints;}
};
struct mmSingleCircuit:mmGame {
    RACE_SCORES
    i32 LapCounter=1;
    f32 BestLapTime=0,LapTimes[10]{};
    i32 RegisterLap();
    mmWaypoints* Waypoints=nullptr;
    f32 StartAngle=0;
    void InitGameObjects();
    ~mmSingleCircuit(){delete Waypoints;}
};
struct mmSingleBlitz:mmGame {
    RACE_STEPS
    void FinishMessage(i32);
    mmWaypoints* Waypoints=nullptr;
    f32 field_1E5AC=0,field_1E5B0=1;
    int field_1E5B4=0,field_1E594=0,disables=0;
    i16 NumFinished=2,OppFinishPositions[8]={1,2};
    void DisableRacers(){++disables;}
    void InitGameObjects();
    void HitWaterHandler();
    void Reset();
    void PlayTimerWarning(f32);
    ~mmSingleBlitz(){delete Waypoints;}
};
"""

STANDINGS = r"""
template<class Game> void verifyStandings() {
    Game game;
    game.GameState=3;
    game.Waypoints=new mmWaypoints();
    auto& course=*game.Waypoints;
    auto& hud=game.Player->Hud;
    auto& player=game.Player->Car.ics.Matrix.m3;
    auto& rival=AIMAP.rivals[0].Car.ics.Matrix.m3;
    AIMAP.NumOpponents=1;
    game.OppNumCheck[0]=1;
    player.x=5;
    rival.x=1;
    game.OppFinishPositions[0]=1;
    game.UpdateScore();
    assert(hud.place==2 && hud.total==2 && game.OppIcons[0].Place==1);

    // A tie at the gate has one winner, chosen by stable grid order.
    game.OppFinishPositions[0]=0;
    player.x=rival.x=0.3f;
    game.UpdateScore();
    assert(hud.place==1 && game.OppIcons[0].Place==2);
    // The selected gate can be different from the number of gates cleared.
    course.locations[2].x=100;
    course.Current=2;
    player.x=5;
    rival.x=90;
    game.UpdateScore();
    assert(hud.place==2 && game.OppIcons[0].Place==1);
    course.Current=1;
    game.UpdateScore();
    assert(hud.place==1 && game.OppIcons[0].Place==2);

    // Rank every grid size, including precise ties, out-of-order finishers
    // and a player who has completed the race before the remaining cars.
    for (int n=0; n<=Game::MaxOpponents; ++n) {
        AIMAP.NumOpponents=n;
        for (int i=0; i<n; ++i) {
            game.OppFinishPositions[i]=0;
            game.OppNumCheck[i]=1+(i%3);
            AIMAP.rivals[i].Car.ics.Matrix.m3=Vector3(float(i%4),0,0);
        }
        if (n>=2) {
            game.OppFinishPositions[0]=2;
            game.OppFinishPositions[n-1]=1;
        }
        game.GameState=3;
        course.field_30=0;
        game.UpdateScore();
        assert(hud.total==n+1 && hud.place>0 && hud.place<=n+1);
        bool seen[Game::MaxOpponents+2]{};
        seen[hud.place]=true;
        for (int i=0; i<n; ++i) {
            const int rank=game.OppIcons[i].Place;
            assert(game.OppIcons[i].Enabled && rank>=1 && rank<=n+1 && !seen[rank]);
            if (game.OppFinishPositions[i]) assert(rank==game.OppFinishPositions[i]);
            seen[rank]=true;
        }
        game.GameState=4;
        course.field_30=1;
        hud.place=n>=2 ? 3 : 1;
        game.UpdateScore();
        assert(hud.place==(n>=2 ? 3 : 1));
        for (int i=0; i<n; ++i)
            if (!game.OppFinishPositions[i]) assert(game.OppIcons[i].Place>hud.place);
    }
}
int main() {
    verifyStandings<mmGameSingle>();
    verifyStandings<mmSingleCircuit>();
}
"""


CHECKS = r"""
int main(){
    mmGameSingle race;
    race.InitGameObjects();
    assert(paths.back()=="city\\race1" && race.Waypoints->mode==2 && race.Waypoints->laps==1);
    assert(race.Waypoints->Commentary==race.VoiceCommentary.get());
    assert(race.Player->HudMap.Waypoints==race.Waypoints);
    assert(race.Player->Car.resets==1 && race.Player->Car.Sim.pos.z==3);
    assert(std::abs(race.Player->Car.Sim.ResetRotation+1.57079633f)<0.0001f);
    auto& sounds=*race.StartSounds;
    assert(sounds.priority==23 && sounds.count==6 && sounds.flags==42);
    assert(sounds.names[4]=="Damgelose" && sounds.volumes[4]==0.925f);
    std::memset(&engine,0xff,sizeof(engine));
    race.HitWaterHandler();
    assert(race.GameState==4 && race.InWater && race.GameStateWait==0.5f && !audio.stops);
    assert(sounds.ActiveSound==4 && sounds.plays==1 && race.Player->Hud.stops==1);
    for(int i=0;i<0xe0;++i){
        bool zero=(i>=0x4c && i<0x54) || (i>=0x5c && i<0x64);
        assert(reinterpret_cast<unsigned char*>(&engine)[i]==(zero ? 0 : 0xff));
    }
    failures=1;
    mmGameSingle fallback;
    fallback.InitGameObjects();
    assert(fallback.Waypoints && MMSTATE.EventId==0 && paths.back()=="map");
    failures=2;
    mmGameSingle roam;
    roam.InitGameObjects();
    assert(!roam.Waypoints && MMSTATE.GameMode==mmGameMode::Cruise);
    assert(roam.StartSounds->count==1 && roam.StartSounds->names[0]=="Messagenote");
    roam.HitWaterHandler();
    assert(roam.Player->resets==1 && !roam.GameState);
    MMSTATE.GameMode=mmGameMode::Circuit;
    MMSTATE.EventId=3;
    mmSingleCircuit circuit;
    circuit.InitGameObjects();
    assert(paths.back()=="city\\circuit3" && circuit.Waypoints->mode==1 && circuit.Waypoints->laps==4);
    assert(circuit.StartSounds->names[4].empty() && circuit.StartSounds->names[5]=="Messagenote");
    failures=2;
    mmSingleCircuit unavailable;
    unavailable.InitGameObjects();
    assert(MMSTATE.GameState==mmGameState::Menus && !unavailable.StartSounds && !unavailable.Player->Car.resets);

    MMSTATE.GameMode=mmGameMode::Blitz;
    MMSTATE.GameState=mmGameState::Running;
    MMSTATE.HasMidtownCD=true;
    mmSingleBlitz blitz;
    blitz.InitGameObjects();
    assert(paths.back()=="city\\blitz3" && blitz.Waypoints->mode==3 && blitz.Waypoints->extra==4);
    auto& sound=*blitz.StartSounds;
    assert(sound.count==7 && sound.names[6]=="Timerwarning" && sound.flags==51);
    blitz.PlayTimerWarning(4.0f);
    assert(blitz.field_1E594==1 && blitz.field_1E5B0==1.25f && sound.plays==1);
    sound.playing=true;
    blitz.PlayTimerWarning(3.5f);
    assert(blitz.field_1E5B0==0.25f && sound.plays==1);
    blitz.PlayTimerWarning(3.0f);
    assert(!sound.loops);
    sound.playing=false;
    blitz.PlayTimerWarning(3.0f);
    assert(sound.loops==1 && sound.ActiveSound==6);
    blitz.HitWaterHandler();
    assert(audio.stops==1 && blitz.field_1E5B4 && blitz.GameState==4 && blitz.Player->Hud.BlitzTimer.stops==1);
    blitz.Reset();
    assert(audio.resets==1 && audio.tracks==1 && audio.stops==2 && input.resets==1 && cop.loads==1);
    assert(blitz.NumFinished==0 && blitz.OppFinishPositions[1]==0 && blitz.disables==1 && blitz.resets==1);
    assert(!blitz.field_1E594 && !blitz.field_1E5B4 && blitz.field_1E5B0==1 && !blitz.GameState);
    assert(blitz.VoiceCommentary->calls==1 && blitz.Player->pre==1 && sound.stops==1);

    auto countdown=[](auto& game) {
        game.Player->InPreRaceCam=true;
        game.UpdateGame();
        assert(!game.GameState && !game.enabled);
        game.Player->InPreRaceCam=false;
        game.UpdateGame();
        assert(game.GameState==1 && game.GameStateWait==2.5f && game.StartSounds->ActiveSound==0);
        for(int i=0;i<4;++i) game.UpdateGame();
        assert(game.GameState==1 && !game.Player->Hud.message.empty());
        game.UpdateGame();
        assert(game.GameState==2 && game.GameStateWait==1.25f);
        for(int i=0;i<5;++i) game.UpdateGame();
        assert(game.GameState==3 && game.enabled==1 && game.StartSounds->ActiveSound==1);
        assert(game.Player->Hud.starts==1 && game.Player->Hud.top);
    };
    countdown(blitz);
    assert(blitz.Player->Hud.BlitzTimer.starts==1 && blitz.Player->Hud.BlitzTimer.resets==1);
    blitz.Player->Hud.BlitzTimer.value=0;
    blitz.UpdateGame();
    assert(blitz.GameState==4 && blitz.Waypoints->deactivations==1 && blitz.Player->ForceStop);
    assert(blitz.Player->Hud.message=="MM_IDS_174" && !blitz.Player->Hud.top);
    for(int i=0;i<19;++i) blitz.UpdateGame();
    assert(blitz.menu.locks==19 && blitz.menu.escapes==0);
    blitz.UpdateGame();
    assert(blitz.menu.escapes==1 && !blitz.menu.shown);

    MMSTATE.HasMidtownCD=false;
    MMCURRPLAYER.Loaded=true;
    MMSTATE.EventId=6;
    mmSingleBlitz winner;
    winner.InitGameObjects();
    winner.Reset();
    countdown(winner);
    winner.Waypoints->field_30=1;
    winner.Player->Hud.BlitzTimer.value=0;
    winner.UpdateGame();
    assert(winner.ShowResults && winner.NumFinished==1 && winner.VoiceCommentary->wins==1);
    assert(winner.menu.result.names[0]=="saved" && !winner.menu.result.next && MMCURRPLAYER.saves==1);
    assert(winner.Player->Hud.message=="MM_IDS_180");
    for(int i=0;i<25;++i) winner.UpdateGame();
    assert(winner.menu.shown==1 && !winner.menu.escapes);

    MMSTATE.GameMode=mmGameMode::Circuit;
    countdown(circuit);
    auto& lap=circuit.Player->Hud.circuit;
    lap.completed_=1;
    lap.time_=9.5f;
    circuit.UpdateGame();
    assert(circuit.BestLapTime==9.5f && circuit.LapTimes[0]==9.5f && circuit.LapCounter==2);
    circuit.Player->damaged=true;
    circuit.Player->Car.Sim.CurrentDamage=5.0f;
    circuit.UpdateGame();
    assert(circuit.GameState==7 && circuit.VoiceCommentary->penalties==1);
    for(int i=0;i<20;++i) circuit.UpdateGame();
    assert(circuit.GameState==3 && circuit.Player->Car.Model.resets==1 && !circuit.Player->Car.Sim.CurrentDamage);
    circuit.Player->damaged=false;
    lap.completed_=2;
    lap.time_=7.0f;
    circuit.Waypoints->field_30=1;
    circuit.MiscDataLoaded=true;
    circuit.UpdateGame();
    assert(circuit.GameState==4 && circuit.LapTimes[1]==7 && circuit.BestLapTime==7);
    assert(circuit.VoiceCommentary->unlocked==8 && !circuit.menu.result.next && circuit.MiscData.saves==1);
    assert((circuit.MiscData.laps==std::vector<int>{150,0,0,0}));
    assert(circuit.Player->Hud.message=="MM_IDS_185" && !circuit.Player->Car.Sim.EnableDamage);

    MMSTATE.GameMode=mmGameMode::Checkpoint;
    MMSTATE.EventId=1;
    countdown(fallback);
    AIMAP.NumOpponents=10;
    AIMAP.rivals[8].IsFinished=true;
    fallback.UpdateGame();
    assert(fallback.OppWaypointMask[0]==2 && fallback.OppNumCheck[8]==1 && fallback.OppFinishPositions[8]==1);
    assert(fallback.Player->Hud.message=="9" && fallback.Player->Hud.other=="1");
    fallback.UpdateGame();
    assert(fallback.NumFinished==1 && fallback.OppNumCheck[8]==1);
    fallback.Waypoints->field_30=1;
    fallback.UpdateGame();
    assert(fallback.NumFinished==2 && fallback.Player->Hud.message=="MM_IDS_80");
    assert(fallback.VoiceCommentary->place==1 && !fallback.menu.result.next);
    assert(fallback.Player->Hud.place==2 && fallback.Player->Hud.total==11);

    AIMAP.NumOpponents=0;
    mmGameSingle loss;
    loss.InitGameObjects();
    countdown(loss);
    loss.Player->damaged=true;
    loss.UpdateGame();
    assert(loss.GameState==4 && loss.Waypoints->field_48 && loss.Player->Hud.message=="MM_IDS_78");
    assert(loss.VoiceCommentary->damage==1);
    MMSTATE.GameMode=mmGameMode::Cruise;
    roam.UpdateGame();
    assert(roam.GameState==3 && roam.Player->Hud.total==0);
    roam.Player->damaged=true;
    roam.UpdateGame();
    assert(roam.GameState==7 && roam.GameStateWait==3);
    for(int i=0;i<12;++i) roam.UpdateGame();
    assert(roam.GameState==3 && !roam.Player->damaged);

    mmPlayerData records;
    mmPlayerRecord record;
    const int checkpoint=static_cast<int>(mmGameMode::Checkpoint);
    auto write=[&](int event, RaceResult result) {
        std::memcpy(record.gap88,&result,sizeof(result));
        return records.RegisterFinish(record,checkpoint,event);
    };
    for (int i=0;i<3;++i)
        assert(write(i,{10.0f,"first",50,1}));
    assert(records.Progress==0x3f && records.GetCheckpointPassed()==3 && records.GetTotalScore()==150);
    assert(write(1,{8.0f,"faster",20,0}));
    assert(write(1,{11.0f,"slower",80,0}));
    assert(!write(1,{10.0f,"old",20,0}));
    const auto best=ReadResult(records.CheckpointRecords[1]);
    assert(best.passed && best.time==8.0f && !std::strcmp(best.car,"faster") && best.score==80);
    assert(!write(-1,{1.0f,"invalid",999,1}) && !write(12,{1.0f,"invalid",999,1}));
    assert(!records.RegisterFinish(record,static_cast<int>(mmGameMode::Cruise),0));
    assert(records.GetTotalScore()==180 && records.GetTotalPassed()==3);
    for (int i=3;i<12;++i)
        assert(write(i,{5.0f,"first",50,1}));
    assert(records.Progress==0xfff && records.GetCheckpointPassed()==12 && records.GetTotalPassed()==12);

    MMSTATE.GameMode=mmGameMode::Checkpoint;
    MMSTATE.EventId=0;
    MMCURRPLAYER=mmPlayerData{};
    MMCURRPLAYER.Difficulty=1;
    vehicle.UnlockScore=150;
    loss.NumFinished=1;
    loss.Player->Hud.LapTimer.value=12.0f;
    loss.MiscDataLoaded=true;
    CHEATING=1;
    assert(!loss.RegisterFinish());
    CHEATING=0;
    MMSTATE.AmbientDensity=0.4f;
    assert(!loss.RegisterFinish());
    MMSTATE.AmbientDensity=0.5f;
    assert(!MMCURRPLAYER.GetTotalPassed() && !loss.MiscData.saves);
    assert(loss.RegisterFinish()==4 && loss.menu.result.message=="MM_IDS_88");
    MMSTATE.EventId=1;
    assert(loss.RegisterFinish()==8 && loss.menu.result.message=="MM_IDS_89");
    MMSTATE.EventId=2;
    assert(loss.RegisterFinish()==3 && loss.menu.result.message=="MM_IDS_91");
    for (int i=3;i<6;++i) {
        MMSTATE.EventId=i;
        assert(loss.RegisterFinish()==(i==5 ? 1 : 0));
    }
    MMSTATE.EventId=6;
    assert(loss.RegisterFinish()==16 && loss.menu.result.message=="MM_IDS_92");
    assert(MMCURRPLAYER.GetTotalPassed()==7 && MMCURRPLAYER.GetTotalScore()==1050 && loss.MiscData.saves==7);
    assert(!loss.RegisterFinish() && MMCURRPLAYER.GetTotalScore()==1050);
    assert(loss.ProgressCheck(7,3) && !loss.ProgressCheck(7,4));
    MMSTATE.Difficulty=mmSkillLevel::Professional;
    assert(loss.ProgressCheck(0,4) && !loss.ProgressCheck(7,2) && loss.ProgressCheck(7,1));
    assert(!circuit.ProgressCheck(0,2) && circuit.ProgressCheck(0,1));
    assert(loss.CalculateRaceScore(2,2)==75 && loss.CalculateRaceScore(3,2)==30 && !loss.CalculateRaceScore(4,2));

    AIMAP.NumOpponents=2;
    mmGameSingle standings;
    standings.InitGameObjects();
    standings.GameState=3;
    standings.OppNumCheck[0]=standings.OppNumCheck[1]=1;
    standings.Player->Car.ics.Matrix.m3.x=5;
    AIMAP.rivals[0].Car.ics.Matrix.m3.x=2;
    AIMAP.rivals[1].Car.ics.Matrix.m3.x=9;
    standings.UpdateScore();
    assert(standings.Player->Hud.place==2 && standings.Player->Hud.total==3);
    assert(standings.OppIcons[0].Place==1 && standings.OppIcons[1].Place==3);
    standings.GameState=4;
    standings.OppNumCheck[1]=2;
    standings.UpdateScore();
    assert(standings.Player->Hud.place==2 && standings.OppIcons[1].Place==1);
}
"""


PROFILE = r"""
#include <cassert>
#include <cstring>
#include <cstdio>
#include <string>
#include <vector>
#define ARTS_FORCEINLINE inline
#define ARTS_STANDALONE
#include "core/pointer.h"
using i32 = int;
using i8 = signed char;
using u32 = unsigned;
using u8 = unsigned char;
using usize = std::size_t;
using isize = std::ptrdiff_t;
std::vector<u8> store;
std::string key;
int errors=0, messages=0, handles=0;
void Errorf(const char* s){ assert(!std::strcmp(s,"CRC failed.")); ++errors; }
void Displayf(const char* s){ assert(!std::strcmp(s,"crc failed.")); ++messages; }
struct Stream {
    usize position=0;
    Stream(){ ++handles; }
    ~Stream(){ --handles; }
    isize Flush(){ return store.size(); }
    isize Read(void* bytes,isize size){
        if (position + size > store.size()) return 0;
        std::memcpy(bytes,store.data()+position,size);
        position+=size;
        return size;
    }
    isize Write(const void* bytes,isize size){
        auto* data=static_cast<const u8*>(bytes);
        store.insert(store.end(),data,data+size);
        return size;
    }
};
Ptr<Stream> arts_fopen(const char* path,const char* mode){
    if (*mode=='w') {
        store.clear();
        key=path;
    } else {
        assert(*mode=='r');
        if (key!=path) return {};
    }
    return arnew Stream();
}
struct mmPlayerRecord {
    mmPlayerRecord();
    mmPlayerRecord(const mmPlayerRecord&);
    void operator=(mmPlayerRecord&);
    void Reset();
    u32 ComputeCRC();
    i32 LoadBinary(Stream*);
    i32 SaveBinary(Stream*);
    u8 gap88[0x5c];
};
struct mmPlayerData {
    char FilePath[128]{};
    i32 Type=1234;
    mmPlayerData();
    ~mmPlayerData();
    void Reset();
    void SetName(char*);
    void SetFileName(char*);
    void SetNetName(char*);
    char* GetNetName();
    u32 ComputeCRC();
    i32 LoadBinary(char*);
    i32 SaveBinary(char*);
    i32 Load(char*);
    char PlayerName[40], NetName[40], FileName[40];
    i8 Difficulty;
    i32 Progress;
    mmPlayerRecord CheckpointRecords[12], CircuitRecords[12], BlitzRecords[12];
    char LastCarPicked[80];
    i32 LastCarColor,LastGamePicked,LastRacePicked;
    bool Loaded;
};
"""

VERIFY_PROFILE = r"""
int main(){
    mmPlayerData source;
    source.Reset();
    assert(source.Progress==7 && !source.Loaded && source.LastGamePicked==1);
    char player[]="Caroline", display[]="Pocket racer", file[]="driver", missing[]="none";
    char oversize[41]; std::memset(oversize,'a',40); oversize[40]=0;
    source.SetName(nullptr);
    source.SetName(oversize);
    assert(!source.Loaded);
    source.SetName(player);
    source.SetNetName(display);
    source.SetFileName(file);
    source.SetName(source.PlayerName);
    assert(source.Loaded && !std::strcmp(source.PlayerName,player) && !std::strcmp(source.GetNetName(),display));
    std::strcpy(source.FilePath,"players");
    std::strcpy(source.LastCarPicked,"testcar");
    source.LastGamePicked=4;
    source.LastRacePicked=9;
    source.LastCarColor=3;
    source.Difficulty=1;
    source.Progress=0x3ff;
    for(int i=0;i<12;++i){
        source.CheckpointRecords[i].gap88[0x54]=i+17;
        source.CircuitRecords[i].gap88[0x58]=i&1;
        source.BlitzRecords[i].gap88[3]=i+44;
    }
    assert(source.SaveBinary(file) && !handles);
    constexpr int header=8+4+1+80+12+120;
    constexpr int record=4+0x5c;
    assert(key=="players\\driver.sav" && store.size()==header+3*(4+12*record));
    auto payload=store;
    mmPlayerData loaded;
    loaded.Reset();
    assert(!loaded.Load(file) && !handles);
    std::strcpy(loaded.FilePath,"players");
    assert(!loaded.Load(missing) && !loaded.Load(nullptr));
    assert(loaded.Load(file) && !handles && loaded.Loaded && loaded.Progress==0x3ff);
    assert(!std::strcmp(loaded.FileName,file) && !std::strcmp(loaded.GetNetName(),display));
    assert(loaded.LastGamePicked==4 && loaded.LastRacePicked==9 && loaded.LastCarColor==3);
    assert(loaded.Difficulty==1 && !std::strcmp(loaded.LastCarPicked,"testcar"));
    assert(loaded.CheckpointRecords[11].gap88[0x54]==28 && loaded.CircuitRecords[7].gap88[0x58]==1);
    assert(loaded.BlitzRecords[10].gap88[3]==54);
    assert(loaded.SaveBinary(file) && store==payload);
    loaded.Progress=123;
    loaded.BlitzRecords[11].gap88[3]=66;
    auto reject=[&]() {
        assert(!loaded.Load(file) && !handles && !loaded.Loaded);
        assert(loaded.Progress==123 && loaded.BlitzRecords[11].gap88[3]==66);
        store=payload;
    };
    store[0]^=1;
    reject();
    store[8]^=1;
    reject();
    assert(messages==1);
    store[header]=13;
    reject();
    std::memset(store.data()+header,0xff,4);
    reject();
    store[header+16]^=1;
    reject();
    assert(errors==1);
    for(int n:{0,4,7,10,header-1,header+6,static_cast<int>(payload.size()-1)}){
        store.resize(n);
        reject();
    }
    assert(!loaded.CheckpointRecords[0].LoadBinary(nullptr));
    store.resize(header+12);
    std::memset(store.data()+header,0,12);
    assert(loaded.Load(file) && loaded.Progress==0x3ff && !handles);
    assert(!loaded.BlitzRecords[11].gap88[3] && !loaded.CheckpointRecords[0].gap88[0x54]);
    loaded.Reset();
    assert(!loaded.Loaded && !*loaded.GetNetName() && !*loaded.PlayerName && !*loaded.FileName);
    assert(loaded.Progress==7 && loaded.LastGamePicked==1 && !loaded.LastRacePicked && !loaded.Difficulty);
}
"""


if __name__ == "__main__":
    unittest.main()
