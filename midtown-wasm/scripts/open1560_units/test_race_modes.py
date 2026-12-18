"""Offline multiplayer race tests with synthetic player records and call observers."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import hud, race_modes
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    import hud
    import race_modes
    from test_paths import ENGINE_ROOT, TEST_ROOT

CODE = ENGINE_ROOT / "code/midtown"


class RaceModeTests(unittest.TestCase):
    def test_guard(self):
        with self.assertRaises(ValueError):
            race_modes.generate("?UpdateGame@mmMultiBlitz@@UAEXXZ PROC PUBLIC")
        for _, patch in race_modes.PORTS.values():
            with self.assertRaises(ValueError):
                patch("")

    @unittest.skipUnless(CODE.is_dir(), "requires supplied 1560 source")
    def test_layout(self):
        for path, (digest, patch) in race_modes.PORTS.items():
            raw = (CODE / path).read_bytes()
            self.assertEqual(sha256(raw).hexdigest(), digest)
            with self.assertRaises(ValueError):
                patch(patch(raw.decode()))
        path = "mmgame/hudmap.h"
        source = hud.PORTS[path][1]((CODE / path).read_text())
        for name in ("mmMultiBlitz", "mmMultiCircuit", "mmMultiRace"):
            self.assertIn("friend class " + name + ";", source)

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires pinned source and C++")
    def test_races(self):
        source = race_modes.generate((CODE / "game.asm").read_text())
        methods = source[source.index("static mmWaypoints* raceCourse"):]
        scratch = TEST_ROOT / "race-modes"
        scratch.mkdir(parents=True, mode=0o700, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=scratch) as directory:
            binary = Path(directory) / "check"
            command = ["c++", "-m32", "-ffp-contract=off", "-std=c++17", "-Wall", "-Wextra", "-Werror",
                       "-x", "c++", "-", "-o", str(binary)]
            subprocess.run(command, input=_OBSERVERS + methods + _CHECKS, text=True, cwd=directory,
                           env=dict(os.environ, TMPDIR=directory), timeout=30, check=True)
            subprocess.run([str(binary)], cwd=directory, timeout=5, check=True)


_OBSERVERS = r"""
#include <cassert>
#include <cmath>
#include <cstddef>
#include <cstdio>
#include <cstring>
#include <memory>
#include <string>
#include <type_traits>
#include <vector>
using u8=unsigned char;
using u32=unsigned;
using i32=int;
using i16=short;
using f32=float;
#define ARTS_DEG_TO_RAD .017453292f
#define arnew new
struct Vector3 {float x{},y{},z{};};
enum class mmGameMode {Cruise,Checkpoint,Circuit,Blitz};
enum class mmGameState {Running=-1,Menus=0,Drive=1};
struct State {
    mmGameMode GameMode=mmGameMode::Circuit;
    mmGameState GameState=mmGameState::Drive;
    int EventId=2, NumLaps=4;
    bool HasMidtownCD{}, DisableDamage{};
    float TimeLimit=30;
} MMSTATE;
struct Loc { char Text[64]; };
Loc* AngelReadString(unsigned id) {
    static Loc text;
    std::snprintf(text.Text,sizeof(text.Text),"label%u",id);
    return &text;
}
Loc* LOC_TEXT(const char* value){
    static Loc label;
    std::snprintf(label.Text,sizeof(label.Text),"%s",value);
    return &label;
}
char* GetLocTime(float time) { static char t[20]; std::snprintf(t,sizeof(t),"%.1f",time);return t; }
struct Text {
    Loc* get_loc(){return LOC_TEXT("departed");}
    Text SubString(int n){assert(n>0);return {};}
};
struct Clock {float step=.25f;float GetUpdateDelta(){return step;}} clockState;
Clock* Sim(){return &clockState;}
struct SoundCalls {void PlayCDTrack(int,bool){assert(false);}} soundCalls;
SoundCalls* AudMgr(){return &soundCalls;}
struct AudSound {
    int slots{}, ActiveSound{},loops{},stops{};
    std::vector<int> loads;
    static int Get2DFlags(){return 9;}
    AudSound(int flags,int n,int channel) : slots(n){assert(flags==9 && channel==-1);}
    void Load(char*,int i){assert(i<slots);loads.push_back(i);}
    void SetVolume(float,int){}
    void SetPriority(int n){assert(n==23);}
    void PlayOnce(float,float){}
    void PlayLoop(float,float){++loops;}
    void Stop(){++stops;}
    bool IsPlaying(int){return false;}
};
struct Voice {
    int penalty{}, prerace{}, place=-1;
    void PlayPreRace(){++prerace;}
    void PlayTimePenalty(){++penalty;}
    void PlayResults(i16 n){place=n;}
};
struct mmTimer {
    float StartTime{},Time{};
    bool running{};
    int starts{},stops{};
    float GetTime(){return Time;}
    void Stop(){running=false;++stops;}
    void Start(){running=true;++starts;}
};
struct mmHUD {
    mmTimer ClockTimer,LapTimer,BlitzTimer;
    int starts{},stops{},resets{},alerts{};
    std::string first,second;
    void StartTimers(){++starts;}
    void StopTimers(){++stops;}
    void ResetTimers(){++resets;}
    void PlayNetAlert(){++alerts;}
    void SetMessage(Loc* msg,float,bool){first=msg->Text;}
    void SetMessage2(Loc* msg){second=msg->Text;}
};
struct mmCar {
    struct {
        float ResetRotation{},Brakes{},Steering{};
        int resets{};
        Vector3 pos;
        struct {struct {Vector3 m3;} Matrix;} ICS;
        struct {float Throttle=1;} Engine;
        void Reset(){++resets;}
        void SetResetPos(Vector3 p){pos=p;}
    } Sim;
    struct {int ChainId=-1;} Model;
    int resets{};
    bool driving=true;
    void EnableDriving(bool b){driving=b;}
    void Reset(){++resets;}
};
struct mmWaypoints;
struct PlayerState {
    mmHUD Hud;
    mmCar Car;
    struct {
        mmWaypoints* Waypoints{};
        int mode=3,resets{};
        int GetMode(){return mode;}
        void SetMode(int m){mode=m;}
        void Reset(){++resets;}
    } HudMap;
    int ForceStop{};
    bool damaged{};
    bool IsMaxDamaged(){return damaged;}
    void ResetDamage(){damaged=false;}
};
struct mmWaypoints {
    Voice* Commentary{};
    int field_30{},field_48{},deactivated{},mode{},laps{},limit{};
    static inline int failures{};
    std::string path;
    bool Init(PlayerState*,char* label,int m,int reversed,int n,int max) {
        assert(!reversed);path=label;mode=m;laps=n;limit=max;
        if (failures){--failures;return false;}
        return true;
    }
    void GetStart(Vector3& p){p={1,2,3};}
    float GetStartAngle(){return 90;}
    void DeactivateFinish(){++deactivated;}
};
struct PopupState {
    struct {int place{};std::string name;float time{};
        void AddName(int n,char* player,float t){place=n;name=player;time=t;}
    } results,*Results=&results;
    struct {ulong removed{};
        void RemoveName(ulong id){removed=id;}
        void RemoveName(char*,ulong id){removed=id;}
    } roster,*Roster=&roster;
    int shown{},disabled{};
    bool enabled{};
    void ShowResults(){++shown;}
    bool IsEnabled(){return enabled;}
    void DisablePU(int){++disabled;}
};
struct NETGAME_MSG {int MessageId{},SenderId{};float Time{};};
struct NETSYS_MSG {u32 kind,id;};
struct Record {
    char vehicle[80]="car";
    int variant{},slot{};
    u8 others[0x54]{};
    int ready=1,eligible{};
};
struct Calls {
    bool host=true;
    int count=2;
    Record rows[8];
    NETGAME_MSG last;
    char local[10]="driver", other[10]="peer";
    bool IsHost(){return host;}
    u32 LocalPlayerID(){return 42;}
    char* GetPlayerName(ulong id){assert(id==42);return local;}
    void Send(int to,void* msg,unsigned size,int flag){
        assert(to==0 && flag==1 && size==sizeof(last));last=*static_cast<NETGAME_MSG*>(msg);
    }
    int GetPlayers(void*){return count;}
    int GetEnumPlayerData(int i,void* record,int n) {
        assert(i>=0 && i<8 && n==sizeof(Record));std::memcpy(record,rows+i,n);return 1;
    }
    void GetPlayerData(ulong id,void* r,int n){assert(id==42);GetEnumPlayerData(0,r,n);}
    void SetPlayerData(ulong id,void* r,int n){assert(id==42 && n==sizeof(Record));std::memcpy(rows,r,n);}
    char* GetEnumPlayer(int){return other;}
    ulong GetPlayerID(int i){return 42+i;}
} NETMGR;
struct NetObject {
    mmCar* Car{};
    ulong PlayerID{};
    bool Active{},IsEnabled{};
    std::string name;
    void SetCar(mmCar* car){Car=car;}
    void Init(mmCar* car,const char*,int,ulong id,const char* label){Car=car;PlayerID=id;name=label;}
    const char* GetNodeName(){return name.c_str();}
    void SetActive(bool b){Active=b;}
    void Deactivate(){IsEnabled=false;}
    void Clear(){Active=false;PlayerID=0;}
};
struct Vehicles {
    int Flags=3;
    char BaseName[10]="default";
    Vehicles* GetVehicleInfo(const char*){return this;}
    Vehicles* GetVehicleInfo(int){return this;}
} vehicles;
Vehicles* VehList(){return &vehicles;}
struct City {
    struct {int count{};void Unparent(void*){++count;}} ObjectsChain;
} city;
City* CullCity(){return &city;}
template<class T> struct Owner:std::unique_ptr<T> {
    Owner(T* p=nullptr):std::unique_ptr<T>(p){}
    void operator=(T* p){this->reset(p);}
};
struct mmGameMulti {
    Owner<PlayerState> Player{new PlayerState};
    Owner<Voice> VoiceCommentary{new Voice};
    Owner<PopupState> Popup{new PopupState};
    Owner<AudSound> StartSounds;
    char RaceDir[10]="dir", MapName[10]="map";
    mmWaypoints* Waypoints{};
    float ResetRotation{}, Time{}, GameStateWait{};
    Vector3 ResetPosition;
    int field_1E58C{},field_1E590{},field_1EE9C{},GameState{},NextHudMode{};
    void* field_1EE4C[8]{};
    Text field_1E57C,field_1E584;
    NetObject PlayerObject,NetObjects[8];
    mmCar* Cars[8]{};
    int updates{},scores{},enabled{},disabled{},resets{},finished=-1,boot{},map=-1,hidden=-1;
    std::vector<int> sent;
    virtual ~mmGameMulti(){delete Waypoints;for(auto* car:Cars)delete car;}
    void SendMsg(int msg){sent.push_back(msg);}
    virtual void Reset(){++resets;}
    virtual void UpdateGame(){++updates;}
    void UpdateScore(){++scores;}
    int GetCDTrack(int){assert(false);return 0;}
    void FinishMessage(int n){finished=n;}
    void ClearNetObjects(){}
    void BootStrapCars(){++boot;}
    void RegisterMapNetObjects(int n){map=n;}
    void DeactivateMapNetObject(int i){hidden=i;}
protected:
    void StartXYZ(int slot,Vector3& pos,Vector3& origin,float,float extra){pos={float(slot),origin.y,extra};}
    void RespawnXYZ(Vector3& p,float& rot){p={5,6,7};rot=4;}
    void DisableRacers(){++disabled;}
    void EnableRacers(){++enabled;}
};
#define SHARED \
    void InitGameObjects(); void InitNetworkPlayers(); \
    void UpdateGame() override; void Reset() override; \
    void SystemMessage(NETSYS_MSG*); void GameMessage(NETGAME_MSG*); \
private: void SendPlayerFinish(); u8 gap1EEA8[4]{};
struct mmMultiCircuit : mmGameMulti { SHARED };
struct mmMultiRace : mmGameMulti { void ChangePlayerData(); SHARED };
struct mmMultiBlitz : mmGameMulti {
    bool WarningActive{}; float WarningElapsed{};void PlayTimerWarning(float);
    SHARED
};
"""


_CHECKS = r"""
int main()
{
    mmMultiCircuit circuit;
    auto& hud=circuit.Player->Hud;
    circuit.InitGameObjects();
    assert(circuit.Waypoints->path=="dir\\circuit2" && circuit.Waypoints->laps==4);
    assert(circuit.Waypoints==circuit.Player->HudMap.Waypoints && circuit.Waypoints->mode==1);
    assert(circuit.ResetPosition.y==2 && std::abs(circuit.ResetRotation+1.5707963f)<1e-6);
    assert((circuit.StartSounds->loads==std::vector<int>{0,1,2,3,5}));
    NETMGR.rows[1].slot=3;
    circuit.InitNetworkPlayers();
    assert(circuit.PlayerObject.Car==&circuit.Player->Car && circuit.PlayerObject.PlayerID==42);
    assert(circuit.field_1E58C==1 && circuit.map==0 && !circuit.boot && !circuit.NetObjects[0].Active);
    auto& peer=circuit.NetObjects[1];
    assert(peer.Active && peer.Car->Sim.pos.x==3 && peer.Car->Sim.pos.z==10 && !peer.Car->driving);
    circuit.GameStateWait=5;
    circuit.UpdateGame();
    assert(circuit.sent.empty() && circuit.GameStateWait==5.25f);
    circuit.UpdateGame();
    assert(circuit.sent.back()==0x1f6 && circuit.field_1E590);
    circuit.UpdateGame();
    assert(circuit.GameState==0 && !circuit.enabled);
    NETGAME_MSG ready{0x1f6,42};
    circuit.GameMessage(&ready);
    assert(circuit.field_1E58C==1);
    ready.SenderId=43;
    circuit.GameMessage(&ready);
    circuit.GameMessage(&ready);
    assert(circuit.field_1E58C==0 && peer.IsEnabled);
    circuit.UpdateGame();
    assert(circuit.GameState==1 && circuit.VoiceCommentary->prerace==1);
    circuit.UpdateGame();
    assert(hud.first=="label123");
    clockState.step=1;
    circuit.UpdateGame();
    assert(circuit.GameState==2);
    circuit.UpdateGame();
    assert(hud.first=="label124");
    circuit.UpdateGame();
    assert(circuit.GameState==3 && hud.first=="label125" && circuit.enabled==1);
    assert(hud.starts==1 && hud.resets==1 && !hud.BlitzTimer.starts);

    circuit.Player->damaged=true;
    circuit.UpdateGame();
    assert(circuit.GameState==7 && circuit.VoiceCommentary->penalty==1 && hud.first=="label126");
    clockState.step=5;
    circuit.UpdateGame();
    assert(circuit.GameState==3 && !circuit.Player->damaged && circuit.sent.back()==0x1fd);
    NETGAME_MSG finish{0x1f7,43,42.5f};
    circuit.GameMessage(&finish);
    assert(circuit.Popup->Results->place==1 && circuit.Popup->Results->name=="peer");
    assert(circuit.field_1EE4C[1] && hud.first=="peer" && hud.second=="label127 42.5");
    circuit.Waypoints->field_30=1;
    hud.LapTimer.Time=43.5f;
    circuit.UpdateGame();
    assert(circuit.GameState==4 && circuit.finished==1 && circuit.VoiceCommentary->place==1);
    assert(NETMGR.last.MessageId==0x1f7 && NETMGR.last.SenderId==42 && NETMGR.last.Time==43.5f);
    assert(circuit.Popup->Results->place==2 && circuit.Popup->Results->name=="driver");
    auto scores=circuit.scores;
    circuit.UpdateGame();
    assert(circuit.scores==scores && circuit.GameState==4 && circuit.Player->Car.Sim.Brakes==1);
    circuit.UpdateGame();
    assert(circuit.GameState==5 && circuit.Popup->shown==1 && circuit.NextHudMode==3);
    assert(circuit.Player->HudMap.mode==1 && !circuit.Player->Car.driving);
    circuit.UpdateGame();
    assert(circuit.Popup->shown==2);
    circuit.Reset();
    assert(circuit.GameState==0 && circuit.resets==1 && !circuit.field_1EE4C[1]);
    assert(circuit.disabled==1 && circuit.sent.back()==0x1fc);
    NETMGR.host=false;
    circuit.Time=12;
    hud.LapTimer.Time=12.5f;
    circuit.UpdateGame();
    assert(hud.LapTimer.Time==12.5f);
    hud.LapTimer.Time=13;
    circuit.UpdateGame();
    assert(hud.LapTimer.Time==12);
    circuit.GameState=3;
    circuit.Player->Car.Sim.ICS.Matrix.m3.y=-11;
    circuit.Reset();
    assert(circuit.GameState==3 && circuit.resets==1 && circuit.Player->Car.Sim.resets==1);
    NETGAME_MSG restart{0x1fc,43};
    circuit.GameMessage(&restart);
    assert(!circuit.GameState && circuit.resets==2 && circuit.Popup->disabled==1);
    NETSYS_MSG left{0x2d,43};
    circuit.GameState=3;
    circuit.SystemMessage(&left);
    assert(!peer.Active && circuit.hidden==1 && circuit.Popup->Roster->removed==43 && hud.second=="departed");
    assert(city.ObjectsChain.count==1);

    NETMGR.host=true;
    MMSTATE.GameMode=mmGameMode::Blitz;
    mmMultiBlitz blitz;
    blitz.InitGameObjects();
    auto& timer=blitz.Player->Hud.BlitzTimer;
    assert(blitz.Waypoints->path=="dir\\blitz2" && blitz.Waypoints->limit==4 && blitz.Waypoints->mode==3);
    assert(blitz.StartSounds->slots==7 && blitz.StartSounds->loads.back()==6);
    blitz.GameState=2;
    blitz.UpdateGame();
    assert(blitz.GameState==3 && timer.running);
    clockState.step=.25f;
    timer.Time=2;
    blitz.UpdateGame();
    assert(blitz.WarningActive && blitz.StartSounds->loops==1);
    timer.Time=0;
    blitz.UpdateGame();
    assert(!blitz.WarningActive && blitz.StartSounds->stops==1 && blitz.Waypoints->deactivated==1);
    assert(blitz.Waypoints->field_48 && blitz.Player->ForceStop && blitz.GameState==4);
    assert(blitz.Player->Hud.first=="label119" && blitz.finished==-1);
    blitz.Reset();
    assert(timer.stops==1);
    blitz.GameState=3;
    timer.StartTime=90;
    timer.Time=12;
    blitz.Waypoints->field_30=1;
    blitz.UpdateGame();
    assert(blitz.GameState==4 && NETMGR.last.Time==78 && blitz.finished==0);
    mmMultiBlitz fallback;
    mmWaypoints::failures=1;
    fallback.InitGameObjects();
    assert(!MMSTATE.EventId && fallback.Waypoints->path=="map" && fallback.Waypoints->mode==2);

    MMSTATE.GameMode=mmGameMode::Checkpoint;
    mmMultiRace points;
    points.InitGameObjects();
    points.InitNetworkPlayers();
    assert(points.Waypoints->path=="dir\\race0" && points.Waypoints->mode==2 && points.boot==1);
    points.GameState=2;
    points.UpdateGame();
    assert(points.Player->Hud.BlitzTimer.running && points.Player->Hud.first=="label165");
    NETGAME_MSG alert{0x1fe,43};
    points.GameMessage(&alert);
    assert(points.GameState==4 && points.Player->Hud.first=="label169" && points.Player->Hud.alerts==1);
    points.GameMessage(&restart);
    assert(points.Player->HudMap.resets==1 && !points.GameState);
    points.SystemMessage(&left);
    assert(points.Popup->Roster->removed==43 && !points.field_1E58C && city.ObjectsChain.count==1);

    mmWaypoints::failures=2;
    mmMultiRace cruise;
    cruise.InitGameObjects();
    assert(MMSTATE.GameMode==mmGameMode::Cruise && !cruise.Waypoints && cruise.StartSounds->slots==1);
    NETMGR.rows[0].ready=0;
    NETMGR.rows[1].ready=0;
    cruise.ChangePlayerData();
    assert(NETMGR.rows[0].ready==1);
    cruise.InitNetworkPlayers();
    assert(cruise.map==1 && cruise.boot==1 && !cruise.NetObjects[1].Active);
    assert(cruise.Player->Car.Sim.pos.x==5 && !cruise.field_1E58C);
    cruise.UpdateGame();
    cruise.UpdateGame();
    assert(cruise.GameState==3 && !cruise.scores && cruise.Player->Hud.first=="label161");
    cruise.Player->damaged=true;
    cruise.UpdateGame();
    assert(cruise.GameState==7 && cruise.sent.back()==0x258);
    clockState.step=5;
    cruise.UpdateGame();
    assert(cruise.GameState==3 && cruise.Player->Car.driving && cruise.sent.back()==0x1fd);
    cruise.GameMessage(&restart);
    assert(cruise.GameState==3 && !cruise.Popup->disabled);
    cruise.GameState=4;
    cruise.UpdateGame();
    assert(MMSTATE.GameState==mmGameState::Menus);
}
"""


if __name__ == "__main__":
    unittest.main()
