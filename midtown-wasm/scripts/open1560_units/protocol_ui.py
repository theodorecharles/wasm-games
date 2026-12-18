"""Open1560 protocol selection and local menu callbacks.

The supplied network manager, session join and OS window routines remain
ordinary external calls. This unit implements only the menu controller.
"""

from hashlib import sha256
import re


_PROCEDURES = {
    "NetJoinCB": 35, "JoinLAN": 35, "JoinSerial": 45, "JoinModem": 75,
    "InitNetwork": 84, "InitProtocols": 7, "SetProtocol": 47, "SetProtocol2": 29,
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 protocol menu assembly")
    for name, size in _PROCEDURES.items():
        proc = re.search(rf"^(\?{name}@mmInterface@@AAE[HX]XZ) PROC PUBLIC\n(.*?)^\1 ENDP$", assembly, re.M | re.S)
        if not proc or len(proc[2].splitlines()) != size:
            raise ValueError("Unexpected protocol menu procedure " + name)
    if ("?GetCommPack@NetSelectMenu@@QAEPAUNETCOMMPACK@@XZ PROC PUBLIC" not in assembly or
            "byte_7058C4 db 4 dup (?)" not in assembly):
        raise ValueError("Unexpected Open1560 connection record")
    labels = dict(re.findall(r"^(asc_635(?:728|73C|770|8F0|918)) db '([^'\n]*(?:',27h,'[^'\n]*)?)',0$",
                             assembly, re.M))
    return re.sub(r"\$(asc_635\w{3})", lambda m: labels[m[1]].replace("',27h,'", "'"), HEADERS + METHODS)


HEADERS = r"""
#include "eventq7/active.h"
#include "eventq7/event.h"
#include "mmgame/interface.h"
#include "mmnetwork/network.h"
#include "mmui/dlg_serial.h"
#include "mmui/netselect.h"
#include "mmwidget/manager.h"
#include "pcwindis/dxinit.h"
#include <cstddef>
#include <cstring>
#include <new>
#include <type_traits>

extern "C" i32 ARTS_STDCALL ShowWindow(HWND__*, i32);
extern "C" i32 ARTS_STDCALL SetForegroundWindow(HWND__*);
"""


METHODS = r"""
namespace {
enum ProtocolButton { IPXButton = 100, LocalButton, TCPButton, SerialButton, ModemButton };
}

// game.asm 205303-205319. The menu and the caller share this record.
// byte_7058C4 is an empty BSS format string. The local variant clears
// the first character of the address and retains the rest of the fields.
static_assert(sizeof(NETCOMMPACK) == 0x68 && sizeof(NetSelectMenu::gap20C) == sizeof(NETCOMMPACK));
static_assert(offsetof(NETCOMMPACK, char18) == 0x18 && offsetof(NETCOMMPACK, char40) == 0x40);
static_assert(alignof(NetSelectMenu) >= alignof(NETCOMMPACK) &&
              offsetof(NetSelectMenu, gap20C) % alignof(NETCOMMPACK) == 0);
static_assert(std::is_trivially_copyable<NETCOMMPACK>::value &&
              std::is_trivially_destructible<NETCOMMPACK>::value);

NETCOMMPACK* NetSelectMenu::GetCommPack()
{
    BuildComs();
    NETCOMMPACK record;
    std::memcpy(&record, gap20C, sizeof(record));
    if (protocol_ == LocalButton)
        record.char18[0] = '\0';
    return ::new (static_cast<void*>(gap20C)) NETCOMMPACK(record);
}

// game.asm 11676-11772. Keep the original capability masks. The successful
// setup path leaves the serial button at its existing availability.
void mmInterface::InitNetwork()
{
    Warningf("$asc_6358F0");
    if (!NETMGR.Initialize(8, 0, 5))
    {
        Warningf("$asc_635918");
        MenuNetSelect->SetIPXButton(0);
        MenuNetSelect->SetTCPNetButton(0);
        MenuNetSelect->SetTCPLocalButton(0);
        MenuNetSelect->SetModemButton(0);
        MenuNetSelect->SetSerialButton(0);
        return;
    }

    NETMGR.SetSysCallback([this](void* data) { MessageCallback(nullptr, data); });
    NETMGR.SetAppCallback([this](void* data) { MessageCallback2(nullptr, data); });
    const i32 caps = NETMGR.GetNetworkCaps();
    MenuNetSelect->SetIPXButton(caps & 1);
    MenuNetSelect->SetTCPNetButton(caps & 2);
    MenuNetSelect->SetTCPLocalButton(caps & 2);
    MenuNetSelect->SetModemButton(caps & 4);
}

void mmInterface::InitProtocols()
{
    NETMGR.GetProtocols();
    NeedsRefresh = 0;
}

// game.asm 12416-12497. Button IDs and asNetwork protocol IDs differ.
void mmInterface::SetProtocol()
{
    NETMGR.Disconnect();
    NETMGR.StopSessionsAsynch();
    NeedsRefresh = 0;
    MenuMgr()->GetCurrentMenu()->ClearAction();
    ClearSessions();
    if (MenuNetSelect->protocol_ >= SerialButton)
        return;
    if (MenuNetSelect->protocol_ == IPXButton)
    {
        NETMGR.SetProtocol(0);
        NeedsRefresh = 1;
        NETMGR.GetSessionsAsynch();
    }
    if (MenuNetSelect->protocol_ == LocalButton || MenuNetSelect->protocol_ == TCPButton)
    {
        NETMGR.SetProtocol(1, MenuNetSelect->GetCommPack());
        NeedsRefresh = 1;
        NETMGR.GetSessionsAsynch();
    }
}

i32 mmInterface::SetProtocol2()
{
    if (MenuNetSelect->protocol_ == SerialButton)
        return NETMGR.SetProtocol(3, DlgSerial->GetCommPack());
    if (MenuNetSelect->protocol_ == ModemButton)
    {
        NeedsRefresh = NETMGR.SetProtocol(2);
        return NeedsRefresh;
    }
    return 0;
}

// game.asm 7741-7777. A missing row blocks the LAN action. Re-read the
// menu selection after each callback as the original controller does.
void mmInterface::NetJoinCB()
{
    const i32 button = MenuNetSelect->protocol_;
    if (button == IPXButton || button == LocalButton || button == TCPButton)
    {
        if (MenuNetSelect->GetSessionID() == -1)
            return;
        JoinLAN();
    }
    if (MenuNetSelect->protocol_ == ModemButton)
        JoinModem();
    if (MenuNetSelect->protocol_ == SerialButton)
        JoinSerial();
}

// game.asm 7852-8016. The LAN result codes belong to the original session
// service. The two direct connection callbacks instead test for nonzero.
void mmInterface::JoinLAN()
{
    switch (JoinSession(MenuNetSelect->GetSessionID()))
    {
        case 1:
            JoinGame();
            return;
        case 2:
            MenuMgr()->OpenDialog(IDD_PASSWORD);
            return;
        default:
            Errorf("$asc_635728");
            NETMGR.DestroyPlayer();
            NETMGR.Disconnect();
            InitProtocols();
            return;
    }
}

i32 mmInterface::JoinSerial()
{
    NETMGR.SetProtocol(3, DlgSerial->GetCommPack());
    if (NETMGR.GetSessionsSynch(0) && NETMGR.GetNumSessions() && JoinSession(0))
    {
        JoinGame();
        return 1;
    }
    Warningf("$asc_63573C");
    NETMGR.DestroyPlayer();
    NETMGR.Disconnect();
    InitProtocols();
    Switch(IDM_MAIN, 0);
    return 0;
}

i32 mmInterface::JoinModem()
{
    NETMGR.SetProtocol(2);
    ShowWindow(hwndMain, 6);
    ActiveFlag |= 2;
    eqEventHandler::SuperQ->Update(0);
    ActiveFlag &= ~2;
    const i32 result = NETMGR.GetSessionsSynch(0);
    ShowWindow(hwndMain, 9);
    SetForegroundWindow(hwndMain);
    MenuMgr()->GetCurrentMenu()->ClearAction();
    if (result && NETMGR.GetNumSessions() && JoinSession(0))
    {
        JoinGame();
        return 1;
    }
    Warningf("$asc_635770");
    NETMGR.DestroyPlayer();
    NETMGR.Disconnect();
    InitProtocols();
    Switch(IDM_NET_SELECT, 0);
    return 0;
}
"""
