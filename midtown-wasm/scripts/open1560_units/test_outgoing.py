"""Exercise owner callbacks in isolation. The recorder only takes local byte copies."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import outgoing
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, section, stage_headers
else:
    import outgoing
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, section, stage_headers

CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"


class NoticeTests(unittest.TestCase):
    def test_pin(self):
        with self.assertRaises(ValueError):
            outgoing.generate("")

    @unittest.skipUnless(ASM.is_file() and shutil.which("c++"), "requires owner headers and multilib")
    def test_records(self):
        source = outgoing.generate(ASM.read_text())
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as temp:
            work = Path(temp)
            stage_headers(work)
            header = work / "mmnetwork/network.h"
            raw = header.read_bytes()
            self.assertEqual(sha256(raw).hexdigest(), "d9ca2be2c6ccd1026dbfc3553bd877974bd20cd6d21bbcb038e343dd2cc9056e")
            header.unlink()
            header.write_text(raw.decode().replace("#include <dplobby.h>", '#include "platform_types.h"').replace(
                "    bool InSession() const", "    DPID LocalPlayerID() const { return player_id_; }\n    bool InSession() const"))
            run = dict(cwd=temp, env=dict(os.environ, TMPDIR=temp), check=True, text=True, timeout=35)
            command = ["c++", "-std=c++17", "-m32", "-x", "c++", "-"]
            subprocess.run(command + ["-c", "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__",
                           "-include", "cstring", "-include", str(CODE / "arts_pch.h"), "-I" + temp,
                           "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                           "-I" + str(ENGINE_ROOT / "vendor/mem"), "-o", "notices.o"], input=source, **run)
            symbols = subprocess.run(["nm", "-C", "notices.o"], stdout=subprocess.PIPE, **run).stdout
            self.assertIn(" U asNetwork::Send(", symbols)
            for name in outgoing.PROCEDURES:
                method, owner = name.split("@")
                self.assertIn(" T " + owner + "::" + method + "(", symbols)
            record = section((CODE / "mmgame/netobject.h").read_text(), "#define NET_FLAG_HORN", "class mmNetObject final")
            subprocess.run(command + ["-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-o", "probe"],
                           input=PRELUDE + record + WINDOW + outgoing.METHODS + CHECKS, **run)
            subprocess.run(["./probe"], **run)


PRELUDE = r"""
#include <cassert>
#include <cstddef>
#include <cstring>
#include <memory>
#include <string>
#include <vector>
using u8 = unsigned char;
using u16 = unsigned short;
using i32 = int;
using u32 = unsigned;
using ulong = unsigned long;
using usize = std::size_t;
using f32 = float;
struct Vector3 {float x,y,z;};
"""

WINDOW = r"""
struct Recorder {
    int calls = 0;
    bool host = false;
    ulong destination = 0;
    NETGAME_MSG notice {};
    std::vector<u8> copy;
    bool IsHost() {return host;}
    ulong LocalPlayerID() {return 0x80000005u;}
    void Send(ulong who, void* data, ulong size, int reliable) {
        ++calls;
        assert(data && size >= 72);
        destination = who;
        copy.assign(static_cast<u8*>(data), static_cast<u8*>(data)+size);
        std::memcpy(&notice, data, sizeof(notice));
        assert(u32(notice.SenderId) == LocalPlayerID());
        assert((notice.MessageId == Chat) == !reliable);
        if (reliable) assert(size == 72);
        else {
            const char* line = reinterpret_cast<char*>(copy.data()+68);
            assert(size == 72 + std::strlen(line));
            for (ulong i=size-4;i<size;++i) assert(!copy[i]);
        }
    }
} NETMGR;
struct Arena {
    const char* line {};
    int RetrieveChatLine(char* output) {
        if (!line) return 0;
        std::strcpy(output,line);
        line = nullptr;
        return 1;
    }
};
struct mmInterface {
    Arena* MenuNetArena {};
    int LobbyStatus = 0;
    void SendChatMessage(void*);
    void SendMsg(int);
    void SendReadyReq();
    void SendReadyStatus();
};
struct Roster { int cleared = 0; void ClearAction(){++cleared;} };
struct PopupState { struct Roster* Roster; };
struct Car {};
struct Track {std::string line; void PostChatMessage(char* p){line = p;}};
struct Driver { struct Car Car; Track Hud; int Score; };
struct Peer {struct Car* Car; ulong PlayerID;};
struct mmGameMulti {
    Driver* Player {};
    PopupState* Popup {};
    Peer NetObjects[8] {};
    int ParseChatMessage(char* p, int n) {assert(int(std::strlen(p)) == n); return std::strncmp(p,"/wav",4);}
    void SendChatMessage(char*);
    void SendToChatMessage(char*, ulong);
    void SendMsg(int);
    void BootPlayerCB(void*, void*);
    void SendBootMsg(ulong);
};
struct Marker {Vector3 Position;};
struct mmMultiCR : mmGameMulti {
    Car* GoldCarrier {};
    Marker* field_1EEB0 {};
    int GoldIndex = 6;
    void SendGameState(ulong); void SendGoldDrop(Vector3); void SendGoldAck(ulong);
    void SendGoldDeliver(); void SendLimitReached(int); void SendTimeWarning(int);
};
"""

CHECKS = r"""
int main() {
    mmInterface app;
    auto& header = NETMGR.notice;
    Arena lobby;
    app.MenuNetArena = &lobby;
    app.SendChatMessage(nullptr);
    app.SendMsg(505);
    assert(NETMGR.calls == 0);
    app.SendReadyReq();
    assert(header.MessageId == 515);
    for (usize i=8; i<72; ++i) assert(!NETMGR.copy[i]);
    app.LobbyStatus = 1;
    app.SendReadyStatus();
    assert(header.MessageId == 514 && header.LastUpdateIdx == 1 && !NETMGR.destination);
    lobby.line = "menu";
    app.SendChatMessage(nullptr);
    assert(header.MessageId == Chat && !std::memcmp(NETMGR.copy.data()+68,"menu",5));

    mmMultiCR game;
    Driver driver {};
    Roster roster;
    PopupState popup{&roster};
    game.Player = &driver;
    game.Popup = &popup;
    char text[] = "short";
    char sound[] = "/wav line";
    game.SendChatMessage(text);
    assert(driver.Hud.line == text && NETMGR.destination == 0);
    game.SendToChatMessage(sound, 7);
    assert(driver.Hud.line == text && NETMGR.destination == 7);
    int previous = NETMGR.calls;
    game.BootPlayerCB(nullptr, reinterpret_cast<void*>(13));
    game.SendGoldAck(16);
    game.SendGameState(3);
    game.SendChatMessage(nullptr);
    assert(previous == NETMGR.calls);
    NETMGR.host = true;
    app.SendMsg(505);
    assert(header.MessageId == 505);
    game.SendMsg(517);
    assert(header.MessageId == 517);
    previous = NETMGR.calls;
    game.BootPlayerCB(nullptr, nullptr);
    game.BootPlayerCB(nullptr, reinterpret_cast<void*>(NETMGR.LocalPlayerID()));
    assert(!roster.cleared && NETMGR.calls == previous);
    game.BootPlayerCB(nullptr, reinterpret_cast<void*>(13));
    assert(roster.cleared == 1 && NETMGR.destination == 13 && header.MessageId == BootPlayer);

    Marker marker {{1,2,3}};
    game.field_1EEB0 = &marker;
    game.SendGameState(3);
    assert(header.MessageId == 605 && header.Throttle == 6 && !header.Flags && !header.LastUpdateIdx);
    assert(header.Rotation.y == 2 && NETMGR.destination == 3);
    game.GoldCarrier = &driver.Car;
    game.SendGameState(4);
    assert(header.Flags == 0x200 && header.LastUpdateIdx == NETMGR.LocalPlayerID());
    Car other;
    game.GoldCarrier = &other;
    previous = NETMGR.calls;
    game.SendGameState(5);
    assert(NETMGR.calls == previous);
    game.NetObjects[7] = {&other,42};
    game.SendGameState(5);
    assert(header.LastUpdateIdx == 42 && header.Flags == 0x200 && NETMGR.destination == 5);
    game.SendGoldDrop({-4,3,12});
    assert(header.MessageId == 601 && header.Rotation.x == -4 && header.Rotation.z == 12);
    driver.Score = 125;
    game.SendGoldDeliver();
    assert(header.MessageId == 600 && header.Score == 125 && header.Throttle == 6);
    game.SendGoldAck(13);
    assert(header.MessageId == 602 && header.LastUpdateIdx == 13);
    game.SendLimitReached(-1);
    assert(header.MessageId == 516 && header.LastUpdateIdx == 0xffffffffU);
    game.SendTimeWarning(60);
    assert(header.MessageId == 608 && header.LastUpdateIdx == 60);
}
"""

if __name__ == "__main__":
    unittest.main()
