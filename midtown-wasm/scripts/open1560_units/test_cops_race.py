"""Local Cops and Robbers regression tests with synthetic rosters and call observers."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from .cops_race import generate
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    from cops_race import generate
    from test_paths import ENGINE_ROOT, TEST_ROOT

CODE = ENGINE_ROOT / "code/midtown"


class CopsRaceTests(unittest.TestCase):
    def test_pin(self):
        with self.assertRaisesRegex(ValueError, "Expected pinned"):
            generate("")

    @unittest.skipUnless((CODE / "game.asm").is_file(), "requires Open1560")
    def test_owner_boundaries(self):
        source = generate((CODE / "game.asm").read_text())
        for name in ("InitMyPlayer", "InitNetworkPlayers", "InitHUD", "ChangePlayerData", "UpdateHUD",
                     "UpdateLimit", "FillResults", "Score", "UpdateGameInput", "FondleCarMass",
                     "InitGameObjects", "Reset", "ResetPositions", "HitWaterHandler", "DropThruCityHandler",
                     "DropGold", "FindGround", "ImpactCallback", "UpdateGold", "UpdateHideout", "UpdateBank"):
            self.assertIn("void mmMultiCR::" + name + "(", source)
        for name in ("Send", "GameMessage", "SystemMessage", "Init(", "UpdateGame("):
            self.assertNotIn("void mmMultiCR::" + name, source)
        self.assertNotIn("asNetwork::", source)

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "needs Open1560 and c++")
    def test_hud_and_init(self):
        source = generate((CODE / "game.asm").read_text())
        start = source.index("// The original header exposes")
        run_fixture(HUD + source[start:] + steal_gold() + HUD_CHECKS)

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "needs Open1560 and c++")
    def test_gold_and_resets(self):
        source = generate((CODE / "game.asm").read_text())
        run_fixture(HUD + source[source.index("// The original header exposes"):] + steal_gold() + GOLD_CHECKS)


def steal_gold():
    original = (CODE / "mmgame/multicr.cpp").read_text()
    start = original.index("void mmMultiCR::StealGold(")
    return original[start:original.index("\n}", start) + 2] + "\n"


def run_fixture(program):
    scratch = TEST_ROOT / "cops_race"
    scratch.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as directory:
        binary = Path(directory) / "check"
        subprocess.run(["c++", "-std=c++17", "-fsanitize=undefined", "-fno-sanitize-recover=all",
                        "-I" + str(CODE), "-x", "c++", "-", "-o", str(binary)], input=program, text=True,
                       cwd=directory, env=dict(os.environ, TMPDIR=directory), check=True, timeout=30)
        subprocess.run([str(binary)], cwd=directory, check=True, timeout=5)


HUD = r"""
#include <cassert>
#include <cstddef>
#include <cstdio>
#include <cstring>
#include <cstdint>
#include <memory>
#include <functional>
#include <string>
#include <vector>
#include "localize/string_ids.h"
using i16 = int16_t;
using i32 = int32_t;
using u32 = uint32_t;
using u8 = uint8_t;
using f32 = float;
namespace mem {
template<class T,class S>T bit_cast(S x){static_assert(sizeof(T)==sizeof(S));T t;std::memcpy(&t,&x,sizeof(t));return t;}
}
using LocString = int;
LocString messages[200];
#define LOC_STRING(ID) (&::messages[ID])
#define LOC_STR(ID) const_cast<char*>(#ID)
#define VEH_INFO_FLAG_SIREN 8
#define IOID_WYPTN 23
#define IOID_WYPTP 24
enum class mmCRGameClass { FreeForAll, CopsRobbers, RobberTeams };
enum class mmCRLimitMode { None, Time, Points };
struct {
    mmCRGameClass CRGameClass {};
    mmCRLimitMode CRLimitMode {};
    i32 CRScoreLimit=5, CRIsRobber=0, CRGoldMass=120;
    f32 CRTimeLimit=25;
    char NetName[20]="local", CarName[20]="car";
} MMSTATE;
struct Vector3 {
    f32 x,y,z;
    Vector3(f32 a=0, f32 b=0, f32 c=0): x(a),y(b),z(c) {}
    f32 Dist2(const Vector3& p) const {
        return (x-p.x)*(x-p.x)+(y-p.y)*(y-p.y)+(z-p.z)*(z-p.z);
    }
};
struct {
    bool host=true, valid=true;
    u8 bytes[180] {};
    int seals=0, writes=0, reads=0, roster=0;
    bool IsHost(){return host;}
    int unseals=0;
    void SealSession(){++seals;}
    void UnSealSession(){++unseals;}
    int LocalPlayerID(){return 1;}
    int GetPlayers(void*){return roster;}
    int GetPlayerID(int i){return i+1;}
    const char* GetEnumPlayer(int){return "remote";}
    bool GetEnumPlayerData(int i,void* p,int size){
        assert(i>=0 && i<8 && size==180);
        ++reads;
        if (i==4) return false;
        i32 ready=i==2, eligible=i!=3, team=i==1, start=6;
        std::memcpy((u8*)p+0xAC,&ready,4);
        std::memcpy((u8*)p+0xB0,&eligible,4);
        std::memcpy((u8*)p+0x58,&team,4);
        std::memcpy((u8*)p+0x54,&start,4);
        return true;
    }
    bool GetPlayerData(int id,void* p,int size){
        assert(id==1 && size==180);
        std::memcpy(p,bytes,size);
        return valid;
    }
    void SetPlayerData(int id,void* p,int size){
        assert(id==1 && size==180);
        std::memcpy(bytes,p,size);
        ++writes;
    }
} NETMGR;
struct Catalog {
    int Flags=0;
    char BaseName[8]="empty";
    template<class T> Catalog* GetVehicleInfo(T){return this;}
} catalog, *VehicleListPtr=&catalog;
using Callback = std::function<void()>;
struct mmCar {
    bool siren=false;
    struct {
        int ChainId=0; bool equipped=false;
        bool HasSiren(){return equipped;}
    } Model;
    struct {
        f32 ResetRotation=0;
        Vector3 pos;
        Callback OnImpact;
        struct {f32 Mass=1280; struct {Vector3 m3;} Matrix;} ICS;
        void SetResetPos(Vector3 p){pos=p;}
        void Reset(){}
    } Sim;
    void Reset(){}
    auto* GetICS(){return &Sim.ICS;}
    void StartSiren(){siren=true;}
    void StopSiren(){siren=false;}
};
struct Timer {
    bool Running=false;
    f32 StartTime=0, Time=0;
    void Stop(){Running=false;}
    void Init(bool down,f32 t){assert(down);StartTime=t;}
    void Reset(){Time=StartTime;}
    f32 GetTime(){return Time;}
};
struct CR {
    int blue=-1, red=-1;
    void DeactivateRosterGold(){}
    void SetName(char*,int){}
    void SetBlueScore(int s){blue=s;}
    void SetRedScore(int s){red=s;}
};
struct mmPlayer {
    mmCar Car;
    int Score=0;
    bool regen=false;
    int damageResets=0, resets=0;
    void EnableRegen(bool on){regen=on;}
    void Reset(){Score=0;++resets;}
    void ResetDamage(){++damageResets;}
    struct {
        Vector3* markers[3]{};
        void RegisterCopsnRobbers(Vector3** p){std::memcpy(markers,p,sizeof(markers));}
    } HudMap;
    struct {
        CR cr, *CrHud=&cr;
        struct {Vector3* target; void SetInterest(Vector3* p){target=p;}} Arrow;
        bool TimerCountDown=false,ShowTimer=false;
        Timer BlitzTimer;
        int msg=-1,remote=0;
        std::string local;
        bool carrying=false;
        void ActivateGold(){carrying=true;}
        void DeactivateGold(){carrying=false;}
        void StopTimers(){}
        void Reset(){}
        void SetMessage(LocString* p,f32 sec,bool sticky){assert(!sticky && (sec==2 || sec==3 || sec==5));msg=p-messages;}
        void SetScore(char* s){local=s;}
        void SetScore(int,int){++remote;}
    } Hud;
};
struct ResultsTable {
    std::string names[11];
    void AddName(int i,char* s,int){assert(i>=1 && i<=10 && names[i].empty()); names[i]=s;}
};
struct Opp {
    bool Active=false,IsEnabled=false;
    int PlayerID=0,Score=0;
    const char* name="";
    const char* GetNodeName(){return name;}
    void Init(mmCar*,const char*,int,int id,const char* n){PlayerID=id; name=n;}
    void SetCar(mmCar*){}
    void Deactivate(){IsEnabled=false;}
    void SetActive(bool v){Active=v;}
};
struct Vector4 {f32 x,y,z,w;};
struct mmWaypointObject {
    std::string model;
    Vector3 Position;
    int HitId=0, RadiusSqr=0, moves=0;
    bool Initialized=false, active=true;
    mmWaypointObject()=default;
    mmWaypointObject(Vector4&,char* m,int id,float radius,int kind,float height):model(m) {
        assert(id>=1 && id<=3 && kind==(id==1?1:2) && height==7.5f);
        RadiusSqr=mem::bit_cast<int>(radius*radius);
    }
    void Move(){++moves;}
    void Activate(){active=true;}
    void Deactivate(){active=false;}
};
struct mmIntersection {
    Vector3 Position;
    void InitSegment(Vector3 a,Vector3 b,void* p,int c,int d){
        assert(a.x==b.x && a.y==b.y+12 && a.z==b.z && !p && c==2 && d==0);
        Position={a.x, 0.0f, a.z};
    }
};
struct {
    bool hit=true;
    bool Collide(mmIntersection*,int a,int b,int c){assert(a==1 && b==0 && c==0);return hit;}
} PHYS;
struct {
    int flags=0;
    int GetHitId(Vector3){return 0;}
    int GetRoomFlags(int room){assert(room==9);return flags;}
} city;
auto* CullCity(){return &city;}
struct {
    i16 kind=0;
    int NumPaths=1, index=0;
    struct {Vector3 Pos{40,60,80};} sink;
    struct {decltype(sink)* Sink;} path{&sink};
    int MapComponent(Vector3&,i16* k,i16* room,int i){assert(i==-1); *k=kind; *room=9; return index;}
    auto* Path(int i){assert(i==0);return &path;}
} AIMAP;
int draws=0;
int irand(){return draws++;}
std::vector<Vector4> positions;
int clears=0;
void InitPositions(){++clears;}
void LoadPositions(char* name){assert(std::string(name)=="race\\city\\copswaypoints.csv");}
int GetPositionCount(){return positions.size();}
Vector4& GetPositionVector4(int index){return positions.at(index);}
struct AudSound {
    static int Get2DFlags(){return 42;}
    AudSound(int flags,int a,int b){assert(flags==42 && a==1 && b==-1);}
    void Load(char* s,int a){assert(std::string(s)=="Startracehigh" && !a);}
    void SetVolume(float f,int i){assert(f==0.98f && i==-1);}
    void SetPriority(int i){assert(i==23);}
};
struct mmGameMulti {
    int baseResets=0;
    void Reset(){++baseResets;}
};
struct mmMultiCR : mmGameMulti {
    mmWaypointObject bank,hide,gold,*field_1EEA8=&hide,*field_1EEAC=&bank,*field_1EEB0=&gold;
    std::unique_ptr<AudSound> StartSounds;
    struct {int last=-1; void PlayCR(int id,int){last=id;}} commentary,*VoiceCommentary=&commentary;
    Vector4* GoldPositions=nullptr;
    int NumGoldPositions=0,GoldIndex=0,field_1EEF0=0,acks=0,drops=0,deliveries=0,lastMsg=0;
    mmCar* GoldCarrier=nullptr;
    float ResetRotation=0;
    char RaceDir[10]="city";
    Vector3 dropped;
    void SendMsg(int m){lastMsg=m;}
    void SendGoldAck(int id){assert(id==1);++acks;}
    void SendGoldDrop(Vector3 p){++drops;dropped=p;}
    void SendGoldDeliver(){++deliveries;}
    int LoadCSV(char*); int LoadSets(char*); int GetRandomIndex();
    void StealGold(mmCar*); void ResetPositions(int); void InitGameObjects(); void Reset();
    void FindGround(Vector3,Vector3&); void DropGold(Vector3,int);
    void HitWaterHandler(); void DropThruCityHandler();
    void UpdateGold(); void UpdateHideout(); void UpdateBank();
    struct { f32 NearDistanceSquared=0;} Icons;
    struct { u32 Color=0; bool Enabled=false;} OppIcons[8];
    Timer field_1EEFC;
    f32 field_1EEF8=0, GameStateWait=0;
    i16 field_1EEC4[16]{};
    i32 TimesGoldStolen=0,BlueScore=0,RedScore=0,GameState=4,field_1E58C=0,field_1EEE4=0;
    int limit=0,children=0;
    std::vector<int> warnings;
    std::unique_ptr<mmPlayer> Player;
    mmCar* Cars[8]{};
    Opp NetObjects[8],PlayerObject;
    Vector3 ResetPosition;
    ResultsTable results;
    struct {ResultsTable* Results;} popup{&results}, *Popup=&popup;
    ~mmMultiCR(){
        for (auto* p:Cars) delete p;
        delete[] GoldPositions;
        if(field_1EEB0!=&gold){delete field_1EEA8;delete field_1EEAC;delete field_1EEB0;}
    }
    void SendTimeWarning(int w){warnings.push_back(w);}
    void SendLimitReached(int l){limit=l;}
    void AddChild(Timer* p){assert(p==&field_1EEFC);++children;}
    void ClearNetObjects(){}
    void RegisterMapNetObjects(int n){assert(n==1);}
    void BootStrapCars(){}
    void RespawnXYZ(Vector3&,float&){}
    void StartXYZ(int i,Vector3& p,Vector3&,float,float){assert(i==6);p.x=7;}
    void ImpactCallback();
    void InitHUD(); void Score(i32); void UpdateHUD(); void UpdateLimit(); void UpdateTimeWarning();
    void DisplayTimeWarning(i32); void FillResults(); void ChangePlayerData(); void InitMyPlayer();
    void InitNetworkPlayers(); void UpdateGameInput(i32); void FondleCarMass(mmCar*,f32);
};
"""

HUD_CHECKS = r"""
int main()
{
    mmMultiCR g;
    std::memset(NETMGR.bytes,0x5C,sizeof(NETMGR.bytes));
    g.InitMyPlayer();
    auto& player=*g.Player;
    auto& hud=player.Hud;
    assert(MMSTATE.CRIsRobber && NETMGR.writes==1);
    player.Car.Sim.OnImpact();
    assert(!g.drops && player.regen);
    g.ChangePlayerData();
    assert(NETMGR.writes==2);
    CRPlayerData data;
    std::memcpy(&data,NETMGR.bytes,sizeof(data));
    assert(data.Ready==1 && data.Robber==1 && NETMGR.bytes[0xB0]==0x5C && NETMGR.bytes[0x57]==0x5C);
    NETMGR.valid=false;
    g.ChangePlayerData();
    assert(NETMGR.writes==2);
    g.UpdateGameInput(23); assert(!player.Car.siren);
    player.Car.Model.equipped=true;
    g.UpdateGameInput(23); assert(player.Car.siren);
    g.UpdateGameInput(24); assert(!player.Car.siren);
    g.FondleCarMass(&player.Car,20); assert(player.Car.Sim.ICS.Mass==1300);
    g.FondleCarMass(&player.Car,-20); assert(player.Car.Sim.ICS.Mass==1280);
    NETMGR.roster=10;
    MMSTATE.CRGameClass=mmCRGameClass::CopsRobbers;
    g.InitNetworkPlayers();
    assert(NETMGR.reads==8 && g.PlayerObject.PlayerID==1 && player.Car.Sim.pos.x==7);
    assert(g.field_1EEE4==0x400 && !g.NetObjects[0].Active && g.NetObjects[1].IsEnabled);
    assert(g.OppIcons[1].Color==0xffef0000 && g.OppIcons[5].Color==0xff0000ef && g.Cars[1]->Sim.pos.y==50);
    assert(!g.NetObjects[2].Active && g.NetObjects[3].Active && !g.NetObjects[3].IsEnabled);
    for (auto* car:g.Cars) assert(car && car!=&player.Car);
    MMSTATE.CRLimitMode=mmCRLimitMode::Time;
    g.InitHUD();
    assert(g.children==1 && hud.BlitzTimer.Time==1500 && g.field_1EEFC.Time==1500 && hud.ShowTimer);
    assert(hud.Arrow.target==&g.gold.Position && player.HudMap.markers[1]==&g.bank.Position && player.HudMap.markers[2]==&g.hide.Position);
    int id=0;
    for (int seconds:{1200,900,600,300,60}) {
        hud.BlitzTimer.Time=seconds;
        g.UpdateTimeWarning();
        assert(g.warnings.size()==id);
        hud.BlitzTimer.Time-=0.1f;
        g.UpdateTimeWarning(); g.UpdateTimeWarning();
        assert(hud.msg==156+id && g.warnings.back()==id);
        ++id;
    }
    g.DisplayTimeWarning(-1); g.DisplayTimeWarning(5);
    assert(hud.msg==160 && g.warnings.size()==5);
    g.field_1EEFC.Time=0.1f;g.UpdateLimit();assert(!g.limit);
    g.field_1EEFC.Time=0.09f;g.UpdateLimit();g.UpdateLimit();
    assert(g.limit==1 && hud.msg==136 && g.GameState==9 && hud.BlitzTimer.Time==0 && NETMGR.seals==1);
    g.GameState=4;
    MMSTATE.CRLimitMode=mmCRLimitMode::Points;
    for (auto& o:g.NetObjects) o={};
    g.NetObjects[0]={true,false,2,2,"two"};
    g.NetObjects[1]={true,true,3,5,"five"};
    g.NetObjects[4]={true,true,4,3,"three"};
    g.NetObjects[7]={false,true,7,100,"disabled"};
    g.UpdateHUD();
    assert(g.BlueScore==5 && g.RedScore==5 && !g.TimesGoldStolen && hud.remote==3);
    g.UpdateLimit(); assert(g.GameState==4);
    g.Score(3); g.FillResults();
    assert(hud.local=="3" && g.TimesGoldStolen==1 && hud.cr.blue==5 && hud.cr.red==8);
    auto& names=g.results.names;
    assert(names[1]=="MM_IDS_144" && names[2]=="MM_IDS_145" && names[3]=="five");
    assert(names[4]=="local" && names[5]=="three" && names[6]=="two");
    g.UpdateLimit(); assert(g.limit==2 && hud.msg==139 && NETMGR.seals==2);
    g.GameState=4; MMSTATE.CRGameClass=mmCRGameClass::FreeForAll;
    g.UpdateLimit(); assert(hud.msg==138 && NETMGR.seals==3);
    g.GameState=4; g.Score(2); g.UpdateLimit(); assert(hud.msg==137 && NETMGR.seals==4);
    g.GameState=4; NETMGR.host=false; g.Score(1); g.UpdateLimit();
    assert(g.GameState==4 && g.TimesGoldStolen==2 && player.Score==6);
    mmMultiCR client;
    catalog.Flags=8;
    client.InitMyPlayer();
    assert(!MMSTATE.CRIsRobber);
    MMSTATE.CRLimitMode=mmCRLimitMode::Time;
    client.InitHUD(); client.UpdateTimeWarning();
    assert(!client.children && client.warnings.empty() && !client.Player->Hud.ShowTimer);
    return 0;
}
"""


GOLD_CHECKS = r"""
int main()
{
    mmMultiCR g;
    MMSTATE.CRGameClass=mmCRGameClass::RobberTeams;
    MMSTATE.CRIsRobber=1;
    g.InitMyPlayer();
    g.InitGameObjects();
    assert(g.NumGoldPositions==1 && g.GoldIndex==0 && !draws && clears==2);
    assert(g.field_1EEB0->model=="wpobj_gold" && g.field_1EEA8->model=="pt_red" && g.field_1EEAC->model=="pt_blue");
    assert(mem::bit_cast<u32>(g.GoldPositions[0].x)==0xC3934E78u && g.GoldPositions[0].y==41);
    assert(mem::bit_cast<u32>(g.GoldPositions[1].z)==0x442E996Cu);
    assert(mem::bit_cast<u32>(g.GoldPositions[2].z)==0xC44BD635u);
    positions={{50,0,0,9},{1,0,0,8},{90,0,0,7},{100,0,0,6},{2,0,0,5},{180,0,0,4},{200,0,0,3}};
    assert(g.LoadSets(g.RaceDir) && g.NumGoldPositions==2 && clears==4);
    auto& gold=*g.field_1EEB0;
    auto& bank=*g.field_1EEAC;
    auto& hide=*g.field_1EEA8;
    auto& player=*g.Player;
    auto& hud=player.Hud;
    auto& car=player.Car;
    auto& body=car.Sim.ICS;
    auto& pos=body.Matrix.m3;
    g.ResetPositions(0); g.ResetPositions(2); g.ResetPositions(-1);
    assert(gold.Position.x==1 && bank.Position.x==50 && hide.Position.x==90 && gold.moves==2);
    pos=gold.Position;
    g.UpdateGold();
    assert(!g.GoldCarrier && !g.acks);
    g.NetObjects[2]={true,true,3,0,"peer"};
    car.Model.ChainId=1;
    g.UpdateGold();
    assert(!g.GoldCarrier);
    car.Model.ChainId=0;
    pos.x+=5;
    g.UpdateGold();
    assert(!g.GoldCarrier);
    pos.x-=1;
    g.UpdateGold();
    assert(g.GoldCarrier==&car && g.acks==1 && body.Mass==1400 && !player.regen && !gold.active);
    assert(hud.msg==133 && player.Score==25 && hud.carrying && hud.Arrow.target==&hide.Position);
    assert(g.field_1EEE4==0x200 && g.commentary.last==0);
    pos={12,4,0}; g.UpdateGold();
    assert(gold.Position.x==12 && gold.Position.y==6 && g.acks==1);
    pos=hide.Position; g.UpdateHideout();
    assert(player.Score==125 && g.GoldIndex==1 && !g.GoldCarrier && g.deliveries==1 && player.regen);
    assert(gold.active && !hud.carrying && hud.msg==134 && body.Mass==1280 && g.commentary.last==2);
    assert(gold.Position.x==2 && hud.Arrow.target==&gold.Position && draws==2);
    MMSTATE.CRIsRobber=0; pos=gold.Position; g.UpdateGold();
    assert(hud.Arrow.target==&bank.Position);
    pos=bank.Position; g.UpdateBank();
    assert(g.deliveries==2 && g.GoldIndex==0 && player.Score==250 && hud.msg==135 && player.damageResets==2);
    pos=gold.Position; g.UpdateGold();
    AIMAP.kind=1;
    car.Sim.OnImpact();
    assert(!g.GoldCarrier && g.dropped.x==40 && g.dropped.y==0 && g.dropped.z==80);
    assert(g.GameState==7 && g.GameStateWait==2 && g.commentary.last==1 && !g.field_1EEE4);
    assert(body.Mass==1280 && player.regen && hud.msg==130 && player.Score==275);
    pos=gold.Position; g.UpdateGold();
    assert(!g.GoldCarrier);
    g.GameState=4; g.UpdateGold(); assert(g.GoldCarrier==&car);
    g.HitWaterHandler(); g.DropThruCityHandler();
    assert(!g.GoldCarrier && g.dropped.x==1 && g.lastMsg==0x205 && player.Score==300 && player.resets==2);
    assert(body.Mass==1280 && g.drops==2);
    PHYS.hit=false; AIMAP.kind=2;
    g.DropGold({20,30,40},0);
    assert(g.dropped.x==20 && g.dropped.y==30);
    city.flags=4; g.DropGold({20,30,40},0);
    assert(g.dropped.x==1 && g.dropped.y==0);
    g.Reset(); assert(!g.baseResets);
    hud.BlitzTimer.Time=120.5f;
    g.GameState=1; g.Reset();
    assert(g.baseResets==1 && player.Score==300 && g.field_1EEFC.Time==120.5f);
    g.GameState=9; g.Reset();
    assert(g.baseResets==2 && player.Score==0 && !g.TimesGoldStolen && g.lastMsg==0x1fc && NETMGR.unseals==1);
    assert(g.field_1EEF8==1500 && hud.BlitzTimer.Time==1500 && g.GameState==1);
    NETMGR.host=false;
    g.GameState=10; g.Reset(); assert(g.baseResets==2);
    g.GameState=4; pos=gold.Position; g.UpdateGold(); g.UpdateGold();
    assert(gold.Initialized && g.lastMsg==0x25E && !g.GoldCarrier && !player.Score);
    mmMultiCR client;
    MMSTATE.CRGameClass=mmCRGameClass::CopsRobbers;
    client.InitMyPlayer(); client.InitGameObjects();
    assert(!client.field_1EEB0->moves && client.field_1EEAC->model=="pt_bank" && client.field_1EEA8->model=="pt_hideout");
}
"""


if __name__ == "__main__":
    unittest.main()
