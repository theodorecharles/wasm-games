"""Exercise mode lifetimes and editor keys against isolated call observers."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from .manager import PORTS as MANAGER
    from .modes import generate
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    from manager import PORTS as MANAGER
    from modes import generate
    from test_paths import ENGINE_ROOT, TEST_ROOT

CODE = ENGINE_ROOT / "code/midtown"


class ModeTests(unittest.TestCase):
    def test_require_pinned_program(self):
        with self.assertRaisesRegex(ValueError, "Expected pinned"):
            generate("??0mmMultiBlitz@@QAE@XZ PROC PUBLIC\n")

    @unittest.skipUnless((CODE / "game.asm").is_file(), "needs pinned source")
    def test_external_calls(self):
        source = generate((CODE / "game.asm").read_text())
        for name in ("mmMultiRace", "mmMultiBlitz", "mmMultiCircuit", "mmMultiCR"):
            self.assertIn(f"{name}::{name}()", source)
            self.assertIn(f"{name}::~{name}()", source)
            self.assertIn(f"i32 {name}::Init()", source)
        self.assertEqual(source.count("if (!mmGameMulti::Init())"), 4)
        self.assertEqual(source.count("    InitRoster();"), 4)
        self.assertNotIn("i32 mmGameMulti::Init()", source)
        self.assertNotIn("void mmGameMulti::SendMsg", source)

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "needs pinned source and C++")
    def test_lifetimes(self):
        source = generate((CODE / "game.asm").read_text())
        methods = source[source.index("static void SetEditedPoint"):]
        path = "mmgame/gameedit.h"
        edited = MANAGER[path][1]((CODE / path).read_text())
        fields = edited[edited.index("    class mmWaypointObject* Points"):edited.index("\n};")]
        fixture = FIXTURE.replace("// EDITOR_FIELDS", fields)
        scratch = TEST_ROOT / "manager"
        scratch.mkdir(parents=True, mode=0o700, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=scratch) as directory:
            binary = Path(directory) / "modes"
            subprocess.run(["c++", "-std=c++17", "-I" + str(CODE), "-x", "c++", "-", "-o", str(binary)],
                           input=fixture + methods + CHECKS, text=True, env=dict(os.environ, TMPDIR=directory),
                           cwd=directory, timeout=20, check=True)
            subprocess.run([str(binary)], cwd=directory, check=True, timeout=5)


FIXTURE = r"""
#include <cassert>
#include <cstring>
#include <string>
#include <vector>
#define ARTS_STANDALONE
#define IOID_WYPTN 23
#define IOID_WYPTP 24
#define ARTS_FORCEINLINE inline
#include "core/pointer.h"
#define ARTS_MEM_STAT(name) events.push_back(name)
using i32=int;
using u32=unsigned int;
using u8=unsigned char;
using f32=float;
namespace mem {
template<class T,class S> T bit_cast(S value){
    static_assert(sizeof(T)==sizeof(S));
    T result;
    std::memcpy(&result,&value,sizeof(result));
    return result;
}
}
std::vector<std::string> events;
struct Vector3 {
    f32 x,y,z;
    Vector3(f32 x=0,f32 y=0,f32 z=0):x(x),y(y),z(z){}
};
struct Vector4 { f32 x,y,z,w; };
struct Matrix34 {Vector3 m3;};
struct Position {Matrix34 Matrix;};
std::vector<Vector4> positions;
i32 GetPositionCount(){return positions.size();}
Vector4& GetPositionVector4(i32 i){return positions.at(i);}
struct Node {
    std::vector<Node*> children;
    void AddChild(Node* n){assert(n); children.push_back(n);}
    void RemoveChild(Node* n){assert(n); events.push_back("remove");}
};
struct mmWaypoints:Node {
    i32 Count=6, Progress=2, Current=4;
    i32 Mode=1;
    void GetNextWaypoint(){events.push_back("next");}
    void GetLastWaypoint(){events.push_back("previous");}
    ~mmWaypoints(){ events.push_back("waypoints"); }
};
static int waypointDestructors;
struct mmWaypointObject:Node {
    ~mmWaypointObject() { ++waypointDestructors; }
    Vector3 Position;
    i32 Heading=0,Type=0,Radius=0,RadiusSqr=0;
    void SetHeading(f32 v){Heading=mem::bit_cast<i32>(v); events.push_back("heading");}
    void Move(){events.push_back("move");}
    void Activate(){events.push_back("activate");}
};
struct FakeMenu:Node {
    char comment[16]="new point";
    char* GetComment(){return comment;}
    void SetComment(char* value){std::strcpy(comment,value);}
};
struct mmPlayer:Node {
    struct {
        Position body;
        i32 gets=0;
        auto GetICS(){++gets;return &body;}
    } Car;
    Position view;
    Position* ViewCS=&view;
    Node HudMap;
    struct:Node {
        struct {f32 StartTime=0;} BlitzTimer;
        struct {
            void Init(bool down,f32 limit) {
                assert(down && limit==90);
                events.push_back("clock");
            }
        } ClockTimer;
        struct WaypointDisplay {
            void Init(i32 count,i32* progress,i32* current,i32 enable) {
                assert(count==5 && *progress==2 && *current==4 && enable==1);
                events.push_back("points");
            }
        } wp;
        WaypointDisplay* WpHud=&wp;
        void Reset(){events.push_back("hudReset");}
        void SetWPCleared(i32 cleared,i32 count){
            assert(!cleared && count==6);
            events.push_back("cleared");
        }
        void ResetTimers(){events.push_back("reset");}
        void StopTimers(){events.push_back("stop");}
        void AddPlayer(char* name,unsigned id,i32 score,i32 color){
            assert(!std::strcmp(name,"other") && id==17 && score==3 && color==-1);
            events.push_back("hud");
        }
        void RecordPosition(char* name){
            assert(!std::strcmp(name,"new point"));
            positions.push_back({11,12,13,55});
            events.push_back("record");
        }
    } Hud;
};
struct mmGameEdit {
    Ptr<mmPlayer> Player=arnew mmPlayer;
    Ptr<FakeMenu> Popup=arnew FakeMenu;
    void RegisterMapObjects(){events.push_back(std::to_string(NumPoints));}
    void UpdateDebugKeyInput(i32);
    // EDITOR_FIELDS
};
enum class mmGameMode {Cruise, Checkpoint, CnR, Circuit, Blitz};
struct {
    mmGameMode GameMode=mmGameMode::Blitz;
    i32 EventId=42;
    bool DisableDamage=true;
    f32 TimeLimit=90;
} MMSTATE;
i32 ActiveFlag=5;
Node AIMAP;
struct {unsigned LocalPlayerID(){return 10;}} NETMGR;
struct Audio:Node {~Audio(){events.push_back("delete");}} *NETAUDMGRPTR=nullptr;
struct Sound {~Sound(){events.push_back("sounds");}};
struct mmGameMulti:Node {
    Ptr<mmPlayer> Player=arnew mmPlayer;
    Ptr<FakeMenu> Popup=arnew FakeMenu;
    Ptr<Node> pCullCity=arnew Node, Lamp=arnew Node, LampCS=arnew Node;
    Ptr<Sound> StartSounds=arnew Sound;
    Node Icons;
    bool HasAIMap=false, EnableAI=true, succeed=true;
    int GameState=7;
    f32 Time;
    mmWaypoints* Waypoints;
    i32 field_1E58C, field_1E590;
    f32 field_1E594;
    struct:Node {
        bool IsEnabled=false;
        unsigned PlayerID=0;
        i32 Score=0;
        const char* GetNodeName(){return "other";}
    } NetObjects[8];
    struct { u32 Color=0; } OppIcons[64];
    void* field_1EE4C[8];
    i32 field_1EE9C;
    bool NoKicking;
    mmGameMulti();
    virtual ~mmGameMulti();
    void ClearNetObjects(){events.push_back("clear");}
    void QuitNetwork(){events.push_back("quit");}
    int Init(){events.push_back("base");return succeed;}
    void InitRoster(){events.push_back("roster");}
    void ChangePlayerData(){events.push_back("change");}
    void SendMsg(i32 id){events.push_back(std::to_string(id));}
};
#define RACE(NAME,SIZE) struct NAME:mmGameMulti { \
    void InitHUD(); void InitMyPlayer(); void UpdateGameInput(i32); \
    NAME(); ~NAME(); i32 Init(); mmWaypoints* GetWaypoints(); u8 gap1EEA8[SIZE]; };
RACE(mmMultiBlitz,16)
RACE(mmMultiCircuit,8)
RACE(mmMultiRace,8)
struct mmMultiCR:mmGameMulti {
    mmMultiCR(); ~mmMultiCR(); i32 Init();
    mmWaypointObject* field_1EEA8;
    mmWaypointObject* field_1EEAC;
    mmWaypointObject* field_1EEB0;
    Node* GoldCarrier;
    i32 field_1EEE4,NumGoldPositions,GoldIndex,RedScore,BlueScore,field_1EEF0,TimesGoldStolen;
    Vector4* GoldPositions;
    f32 field_1EEF8;
};
"""

CHECKS = r"""
int main(){
    mmGameEdit editor;
    mmWaypointObject first, next;
    editor.Points[0]=&first;
    editor.Points[1]=&next;
    editor.PointRadius=8;
    editor.PointType=2;
    editor.Player->view.Matrix.m3={3,4,5};
    next.Position={1,2,3};
    next.Radius=mem::bit_cast<i32>(4.0f);
    next.Heading=mem::bit_cast<i32>(25.0f);
    next.Type=7;
    editor.UpdateDebugKeyInput('P');
    editor.UpdateDebugKeyInput('X');
    assert(events.empty() && editor.Player->Car.gets==0);
    editor.UpdateDebugKeyInput('D');
    assert(editor.Player->Car.gets==1 && editor.Player->Car.body.Matrix.m3.z==5);
    editor.UpdateDebugKeyInput('U');
    assert(editor.Player->Car.gets==3 && !*editor.Popup->GetComment());
    assert((events==std::vector<std::string>{"record","heading","move","0","activate","1"}));
    assert(editor.NumPoints==1 && editor.CurrentPoint==1 && first.Position.x==11);
    assert(mem::bit_cast<f32>(first.Heading)==55 && mem::bit_cast<f32>(first.RadiusSqr)==64);
    assert(editor.PointType==7 && editor.PointRadius==4 && editor.PointHeading==25);
    events.clear();
    editor.CurrentPoint=editor.NumPoints=99;
    editor.Points[99]=&next;
    editor.UpdateDebugKeyInput('P');
    editor.UpdateDebugKeyInput('P');
    assert((events==std::vector<std::string>{"heading","move","99","activate","100"}));
    assert(editor.CurrentPoint==100 && editor.NumPoints==100 && editor.Player->Car.gets==4);
    auto controls=[](auto& mode){
        events.clear();
        mode.UpdateGameInput(IOID_WYPTN);
        mode.Waypoints=new mmWaypoints;
        mode.UpdateGameInput(IOID_WYPTP);
        mode.Waypoints->Mode=2;
        mode.UpdateGameInput(25);
        mode.UpdateGameInput(IOID_WYPTN);
        mode.UpdateGameInput(IOID_WYPTP);
        assert((events==std::vector<std::string>{"next","previous"}));
        events.clear();
    };
    events.clear();
    {
        mmMultiBlitz blitz;
        assert(ActiveFlag==7 && !blitz.GetWaypoints() && !blitz.NoKicking && blitz.field_1E594==4.5f);
        controls(blitz);
        blitz.Player.reset();
        blitz.InitMyPlayer();
        blitz.InitHUD();
        assert((events==std::vector<std::string>{"points","clock","stop","hudReset"}));
        assert(blitz.Player->Hud.BlitzTimer.StartTime==90);
        blitz.Player->Hud.BlitzTimer.StartTime=0;
        events.clear();
        blitz.HasAIMap=true;
        blitz.field_1EE4C[7]=&AIMAP;
        std::memset(blitz.gap1EEA8,99,16);
        assert(blitz.Init() && !blitz.EnableAI && !blitz.GameState && !blitz.field_1EE4C[7]);
        assert(blitz.gap1EEA8[3]==0 && blitz.gap1EEA8[4]==99);
        assert(blitz.children.size()==17 && blitz.children[9]==&AIMAP && blitz.children[12]==blitz.GetWaypoints());
        assert(blitz.children.back()==blitz.Popup.get() && blitz.LampCS->children[0]==blitz.Lamp.get());
        assert(blitz.Player->Hud.BlitzTimer.StartTime==90);
        assert((events==std::vector<std::string>{"base","reset","stop","roster"}));
        NETAUDMGRPTR=new Audio;
        events.clear();
    }
    NETAUDMGRPTR=nullptr;
    assert(ActiveFlag==5);
    assert((events==std::vector<std::string>{"mmMultiBlitz Destructor","waypoints","sounds","clear","remove","delete","quit"}));
    {
        mmMultiCircuit circuit;
        circuit.Player.reset();
        circuit.InitMyPlayer();
        events.clear();
        circuit.InitHUD();
        assert((events==std::vector<std::string>{"hudReset","stop"}));
        circuit.succeed=false;
        events.clear();
        assert(!circuit.Init() && circuit.GameState==7 && !circuit.EnableAI && circuit.children.empty());
        assert((events==std::vector<std::string>{"base"}));
        circuit.succeed=true;
        assert(circuit.Init() && !circuit.GetWaypoints() && circuit.children.size()==15);
        assert(!circuit.Player->Hud.BlitzTimer.StartTime);
        controls(circuit);
        events.clear();
        circuit.InitHUD();
        assert((events==std::vector<std::string>{"cleared","hudReset","stop"}));
    }
    {
        mmMultiRace cruise;
        MMSTATE.GameMode=mmGameMode::Cruise;
        cruise.Waypoints=new mmWaypoints;
        cruise.Player.reset();
        cruise.InitMyPlayer();
        events.clear();
        cruise.InitHUD();
        assert((events==std::vector<std::string>{"hudReset","stop"}));
        events.clear();
        assert(cruise.Init() && cruise.EnableAI && MMSTATE.EventId==25);
        assert((events==std::vector<std::string>{"base","change","506","roster"}));
    }
    {
        mmMultiRace race;
        MMSTATE.GameMode=mmGameMode::Checkpoint;
        events.clear();
        assert(race.Init() && !race.EnableAI && !race.GetWaypoints());
        assert((events==std::vector<std::string>{"base","roster"}));
        controls(race);
        events.clear();
        race.InitHUD();
        assert((events==std::vector<std::string>{"points","hudReset","stop"}));
    }
    {
        waypointDestructors=0;
        TwoPlayers=1;
        mmMultiCR game;
        assert(!TwoPlayers && !MMSTATE.DisableDamage && !game.GoldPositions && !game.TimesGoldStolen);
        game.GoldPositions=new Vector4[3];
        assert(!game.field_1EEB0 && !game.field_1EEAC && !game.field_1EEA8);
        game.field_1EEB0=new mmWaypointObject;
        game.field_1EEAC=new mmWaypointObject;
        game.field_1EEA8=new mmWaypointObject;
        game.NetObjects[0].IsEnabled=true;
        game.NetObjects[0].PlayerID=10;
        game.NetObjects[2].IsEnabled=true;
        game.NetObjects[2].PlayerID=17;
        game.NetObjects[2].Score=3;
        game.OppIcons[2].Color=0xffffffffu;
        events.clear();
        assert(game.Init() && game.children.size()==17 && game.children[11]==game.field_1EEB0 && game.children[12]==game.field_1EEA8);
        assert((events==std::vector<std::string>{"base","change","604","roster","hud"}));
        events.clear();
    }
    assert((events==std::vector<std::string>{"mmMultiCR Destructor","sounds","clear","quit"}));
    assert(waypointDestructors==3);
    {
        mmMultiCR game;
        game.field_1EEB0=new mmWaypointObject;
        game.AddChild(game.field_1EEB0);
        game.children.clear(); // Parent already detached its borrowed nodes.
        ReleaseCRWaypoints(game);
        ReleaseCRWaypoints(game);
        assert(!game.field_1EEB0 && !game.field_1EEAC && !game.field_1EEA8);
    }
    { mmMultiCR partial; }
    assert(waypointDestructors==4 && ActiveFlag==5);
}
"""


if __name__ == "__main__":
    unittest.main()
