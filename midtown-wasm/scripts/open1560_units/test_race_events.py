"""Host-only Cops and Robbers event dispatch with local synthetic state."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import cops_race, race_events
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import method
else:
    import cops_race
    import race_events
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import method

CODE = ENGINE_ROOT / "code/midtown"


class RaceEventsTests(unittest.TestCase):
    def test_pin(self):
        with self.assertRaisesRegex(ValueError, "Expected pinned"):
            race_events.generate("")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "needs Open1560 and c++")
    def test_local_dispatch(self):
        asm = (CODE / "game.asm").read_text()
        source = race_events.generate(asm)
        self.assertEqual(source.count("void mmMultiCR::"), 2)
        self.assertNotIn("asNetwork::", source)
        original = (CODE / "mmgame/multicr.cpp").read_text()
        event = method((CODE / "mmgame/netobject.h").read_text(), "struct NETGAME_MSG\n") + ";"
        local = cops_race.generate(asm)
        program = "\n".join([
            PRELUDE, event, OBSERVERS,
            source[source.index("static_assert(sizeof(NETGAME_MSG)"):],
            method(original, "void mmMultiCR::StealGold("),
            method(original, "void mmMultiCR::OppStealGold("),
            method(local, "static void AddPoints("),
            method(local, "void mmMultiCR::Score("),
            method(local, "void mmMultiCR::FondleCarMass("),
            method(local, "static void PlaceCRPoint("),
            method(local, "void mmMultiCR::ResetPositions("),
            method(local, "void mmMultiCR::DisplayTimeWarning("),
            CHECKS,
        ])
        scratch = TEST_ROOT / "race_events"
        scratch.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=scratch) as folder:
            binary = Path(folder) / "test"
            subprocess.run(["c++", "-m32", "-std=c++17", "-fsanitize=undefined",
                            "-fno-sanitize-recover=all", "-x", "c++", "-", "-o", str(binary)],
                           input=program, text=True, cwd=folder, env=dict(os.environ, TMPDIR=folder),
                           check=True, timeout=30)
            subprocess.run([str(binary)], cwd=folder, check=True, timeout=5)


PRELUDE = r"""
#include <cassert>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>
using i16=int16_t;
using u16=uint16_t;
using i32=int32_t;
using u32=uint32_t;
using u8=uint8_t;
using f32=float;
using LocString=const char;
#define LOC_STRING(id) #id
#define LOC_STR(id) #id
#define LOC_TEXT(str) (str)
namespace mem {
template<class T,class S>T bit_cast(S s){static_assert(sizeof(T)==sizeof(S));T t;std::memcpy(&t,&s,sizeof(t));return t;}
}
struct Vector3 {
    f32 x,y,z;
    Vector3(f32 a=0,f32 b=0,f32 c=0):x(a),y(b),z(c){}
};
struct Vector4 {f32 x,y,z,w;};
struct NETSYS_MSG {u32 kind,id,unused[3]{}; const u8* profile=nullptr;};
static_assert(offsetof(NETSYS_MSG, profile)==0x14);
"""

OBSERVERS = r"""
struct {
    bool host=true, valid=true;
    u8 bytes[0xB4]{};
    bool IsHost(){return host;}
    u32 LocalPlayerID(){return 1;}
    bool GetPlayerData(u32 id,void* p,int n){
        assert(id==7 && n==sizeof(bytes));
        std::memcpy(p,bytes,n);
        return valid;
    }
} NETMGR;
enum class mmCRGameClass {FreeForAll,CopsRobbers};
struct {
    int CRIsRobber=0,CRGoldMass=120;
    mmCRGameClass CRGameClass=mmCRGameClass::CopsRobbers;
} MMSTATE;
int TwoPlayers=0;
enum {OPP_ICON_BLANK=11,OPP_ICON_GOLD=10};
struct OppIconInfo {u32 Color=0;int Place=OPP_ICON_BLANK;bool Enabled=false;};
struct mmCar {
    struct {int ChainId=4;} Model;
    struct {struct {f32 Mass=1000; struct {Vector3 m3;} Matrix;} ICS;} Sim;
    auto* GetICS(){return &Sim.ICS;}
    int repairs=0;
    void ClearDamage(){++repairs;}
};
struct mmWaypointObject {
    bool Initialized=false,active=true;
    Vector3 Position;
    int moves=0;
    void Activate(){active=true;}
    void Deactivate(){active=false;}
    void Move(){++moves;}
};
struct {
    struct {int calls=0; void Unparent(void* p){assert(p);++calls;}} ObjectsChain;
} city;
auto* CullCity(){return &city;}
struct Opp {
    bool Active=false,IsEnabled=false;
    u32 PlayerID=0;
    mmCar* Car=nullptr;
    int Score=13;
    const char* GetNodeName(){return "Alice";}
    void Deactivate(){IsEnabled=false;}
    void Clear(){assert(!IsEnabled); Active=false; PlayerID=0; Car=nullptr;}
};
struct HUD {
    struct {
        u32 id=0;
        void ActivateRosterGold(u32 p){id=p;}
        void DeactivateRosterGold(){id=0;}
    } cr,*CrHud=&cr;
    struct {Vector3* target=nullptr;void SetInterest(Vector3* p){target=p;}} Arrow;
    bool carrying=false;
    int alerts=0,added=0,removed=0;
    f32 time=0;
    std::string msg;
    void SetMessage(LocString* s,f32 t,bool sticky){assert(!sticky);msg=s;time=t;}
    void ActivateGold(){carrying=true;}
    void DeactivateGold(){carrying=false;}
    void PlayNetAlert(){++alerts;}
    void AddPlayer(char* s,u32 id,int score,int color){
        assert(id==7 && score==13 && std::string(s)=="Alice" && static_cast<u32>(color)==0xFFEF0000u);
        ++added;
    }
    void RemovePlayer(u32 id){assert(id==7);++removed;}
};
struct mmMultiCR {
    struct {
        mmCar Car;
        int Score=20;
        bool regen=true;
        HUD Hud;
        void EnableRegen(bool on){regen=on;}
    } player,*Player=&player;
    struct {
        struct {int removed=0;void RemoveName(u32 id){assert(id==7);++removed;}} list,*Roster=&list;
        bool disabled=false;
        void DisablePU(int n){assert(!n); disabled=true;}
    } popup,*Popup=&popup;
    struct {
        int cue=-1,team=-1;
        void PlayCR(int c,int t){cue=c;team=t;}
    } voice,*VoiceCommentary=&voice;
    struct {const char* get(){return "left";}} field_1E584;
    mmCar remote;
    mmCar* Cars[8]{},*GoldCarrier=nullptr;
    Opp NetObjects[8];
    OppIconInfo OppIcons[8];
    mmWaypointObject gold,hideout,bank,*field_1EEB0=&gold,*field_1EEA8=&hideout,*field_1EEAC=&bank;
    Vector4 positions[6]{{1},{2},{3},{4},{5},{6}},*GoldPositions=positions;
    i16 field_1EEC4[16]{};
    i32 GameState=4,field_1E58C=0,field_1EEF0=0,field_1EEE4=0,TimesGoldStolen=0;
    i32 NumGoldPositions=2,GoldIndex=0;
    int deactivations=0,acks=0,states=0,drops=0,msg=0,resets=0;
    f32 GameStateWait=0;
    mmMultiCR(){Cars[7]=&remote;NetObjects[7]={true,true,7,&remote};}
    void SendGoldAck(u32 id){assert(id==7);++acks;}
    void SendGameState(u32 id){assert(id==7);++states;}
    void SendMsg(int id){msg=id;}
    void Reset(){assert(field_1EEF0==1);++resets;}
    void DropGold(Vector3 p,int){gold.Position=p;GoldCarrier=nullptr;++drops;}
    void DeactivateMapNetObject(int i){assert(i==7 && !NetObjects[i].Active);++deactivations;}
    int GetRandomIndex(){return 1;}
    void SystemMessage(NETSYS_MSG*); void GameMessage(NETGAME_MSG*);
    void Score(int); void FondleCarMass(mmCar*,float); void ResetPositions(int);
    void StealGold(mmCar*); void OppStealGold(int); void DisplayTimeWarning(int);
};
"""

CHECKS = r"""
int main(){
    NETGAME_MSG e{};
    e.SenderId=7;
    NETSYS_MSG profile{0x32,7},left{0x2D,7};
    {
        mmMultiCR g;
        auto& hud=g.player.Hud;
        g.GameMessage(nullptr);
        g.SystemMessage(nullptr);
        g.SystemMessage(&profile);
        assert(!g.field_1EEC4[14]);
        NETMGR.bytes[0x58]=1;
        profile.profile=NETMGR.bytes;
        g.SystemMessage(&profile);
        assert(g.field_1EEC4[14]==1 && !g.field_1EEC4[15]);
        e.MessageId=0x25C;
        g.GameMessage(&e);
        assert(TwoPlayers && g.states==1 && g.player.Score==0 && g.GoldIndex==1 && hud.added==1);
        assert(g.OppIcons[7].Enabled && g.OppIcons[7].Color==0xFFEF0000u);
        e.MessageId=0x25E;
        e.LastUpdateIdx=1; // unused by a request
        g.GameMessage(&e);
        g.GameMessage(&e);
        assert(g.acks==1 && g.TimesGoldStolen==1 && g.player.Score==0);
        assert(hud.msg=="Alice MM_IDS_151" && hud.cr.id==7 && g.voice.cue==0 && g.voice.team==1);
        assert(g.GoldCarrier==&g.remote && g.remote.GetICS()->Mass==1120 && g.OppIcons[7].Place==OPP_ICON_GOLD);
        e.MessageId=0x259;
        e.Rotation={NAN,2,3};
        g.GameMessage(&e);
        assert(g.GoldCarrier==&g.remote);
        e.Rotation={10,11,12};
        g.GameMessage(&e);
        g.GameMessage(&e);
        assert(!g.GoldCarrier && !hud.cr.id && g.remote.GetICS()->Mass==1000);
        assert(!g.gold.Initialized && g.gold.Position.x==10 && g.gold.Position.y==11 && g.gold.Position.z==12);
        assert(hud.msg=="Alice MM_IDS_154" && g.voice.cue==1);
        e.MessageId=0x25A; e.LastUpdateIdx=7;
        g.GameMessage(&e);
        assert(hud.msg=="Alice MM_IDS_153" && g.remote.GetICS()->Mass==1120);
        e.MessageId=0x258; e.Throttle=2;
        g.GameMessage(&e);
        assert(g.GoldCarrier && !g.remote.repairs);
        e.Throttle=0;
        g.GameMessage(&e);
        assert(g.remote.repairs==1 && !g.GoldCarrier && g.remote.GetICS()->Mass==1000 && g.voice.cue==2);
        assert(hud.msg=="Alice MM_IDS_155" && g.gold.Position.x==1 && g.bank.Position.x==2 && g.hideout.Position.x==3);
        e.MessageId=0x25E;
        g.GameMessage(&e);
        g.SystemMessage(&left);
        g.SystemMessage(&left);
        assert(!g.GoldCarrier && g.remote.GetICS()->Mass==1000 && g.drops==1 && g.deactivations==1);
        assert(hud.msg=="Alice left" && hud.removed==1 && g.popup.list.removed==1 && city.ObjectsChain.calls==1);
        g.GameMessage(&e);
        assert(!g.GoldCarrier && g.acks==2);
    }
    NETMGR.host=false;
    {
        mmMultiCR g;
        auto& player=g.player;
        auto& hud=player.Hud;
        e.MessageId=0x25E;
        g.GameMessage(&e);
        assert(!g.GoldCarrier && !g.acks);
        e.MessageId=0x25A; e.LastUpdateIdx=1;
        g.GameMessage(&e);
        g.GameMessage(&e);
        assert(player.Score==45 && player.Car.GetICS()->Mass==1120 && !player.regen);
        assert(g.GoldCarrier==&player.Car && hud.msg=="MM_IDS_152" && hud.carrying && !g.gold.active);
        assert(hud.Arrow.target==&g.bank.Position && (g.field_1EEE4&0x200));
        e.MessageId=0x261; e.LastUpdateIdx=~0u;
        g.GameMessage(&e);
        assert(!g.resets && g.GoldCarrier);
        e.LastUpdateIdx=1;
        g.GameMessage(&e);
        assert(g.resets==1 && !g.GoldCarrier && !hud.carrying && player.regen);
        assert(g.GoldIndex==1 && player.Car.GetICS()->Mass==1000 && !(g.field_1EEE4&0x200));
        e.MessageId=0x260; e.LastUpdateIdx=4;
        g.GameMessage(&e);
        assert(hud.msg=="MM_IDS_160" && hud.time==2);
        e.MessageId=0x204;
        g.GameMessage(&e);
        assert(g.GameState==9 && hud.msg=="MM_IDS_149" && g.GameStateWait==3);
        e.LastUpdateIdx=1;
        g.GameMessage(&e);
        assert(hud.msg=="MM_IDS_148");
        e.MessageId=0x1FB;
        g.GameMessage(&e);
        assert(g.GameState==5 && hud.msg=="MM_IDS_150" && g.GameStateWait==5);
        e.MessageId=0x1FC;
        g.GameMessage(&e);
        assert(g.popup.disabled && g.resets==2);
    }
    {
        mmMultiCR g;
        g.GameState=0;
        e.MessageId=0x25D; e.Flags=0x200; e.LastUpdateIdx=7; e.Throttle=1;
        g.GameMessage(&e);
        g.GameMessage(&e);
        assert(g.GameState==1 && g.GoldIndex==1 && g.msg==0x1FA && g.GoldCarrier==&g.remote);
        assert(g.remote.GetICS()->Mass==1120);
        g.field_1E58C=2;
        g.SystemMessage(&left);
        g.SystemMessage(&left);
        assert(!g.GoldCarrier && !g.drops && g.field_1E58C==1 && !g.player.Hud.removed);
        assert(g.remote.GetICS()->Mass==1000 && g.gold.active && !g.gold.Initialized);
    }
    {
        mmMultiCR g;
        g.GameState=0;
        e.Flags=0; e.Rotation={10,INFINITY,30};
        g.GameMessage(&e);
        assert(!g.GameState && !g.msg);
        e.Rotation.y=20;
        g.GameMessage(&e);
        assert(g.GameState==1 && !g.GoldCarrier && g.gold.Position.y==20 && g.gold.moves==2);
    }
}
"""

if __name__ == "__main__":
    unittest.main()
