"""Open1560 session list, original enumeration callback and refresh timer.

The provider owns discovery. These routines only consume the supplied in-memory
DPSESSIONDESC2 records and update the selection menu.
"""
from hashlib import sha256
import re


PROCEDURES = {
    "ShowSessions@mmInterface@@AAEXXZ": 180,
    "RefreshSessions@mmInterface@@AAEXXZ": 13,
    "GetEnumSession@asNetwork@@QAEPADH@Z": 20,
    "GetNumSessions@asNetwork@@QAEHXZ": 2,
    "GetGameVersion@asNetwork@@QAEHH@Z": 14,
    "GetEnumSessionLock@asNetwork@@QAEHH@Z": 14,
    "SetEnumSessionLock@asNetwork@@QAEXHH@Z": 12,
    "EnumSessionCallback@@YGHPBUDPSESSIONDESC2@@PAKKPAX@Z": 65,
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected session display assembly")
    for name, count in PROCEDURES.items():
        symbol = re.escape("?" + name)
        proc = re.search(rf"^{symbol} PROC PUBLIC\n(.*?)^{symbol} ENDP$", assembly, re.M | re.S)
        if not proc or len(proc[1].splitlines()) != count:
            raise ValueError("Unexpected session display procedure " + name)
    return HEADERS + METHODS


HEADERS = r"""
#include "arts7/sim.h"
#include "data7/str.h"
#include "localize/localize.h"
#include "mmcityinfo/citylist.h"
#include "mmgame/interface.h"
#include "mmnetwork/network.h"
#include "mmui/netselect.h"
"""


METHODS = r"""
#include <cstdio>
#include <cstring>

namespace {
// game.asm 506317–506356. Enumeration can retain ten entries even though
// the original NetSelectMenu::SetSession displays only indices 0–4.
struct SessionRow
{
    GUID instance;
    u32 flags;
    i32 version;
    i32 menuLock;
    char name[64];
};
constexpr i32 maxSessionRows = 10;
SessionRow sessionRows[maxSessionRows];
i32 sessionCount;

bool validSessionRow(i32 row)
{
    return row >= 0 && row < sessionCount;
}
}

// Called by the original request path immediately before enumeration.
void mm1ClearSessionRows()
{
    sessionCount = 0;
}

// game.asm 174822–174888. The engine exposes an opaque SDK pointer.
// Retain the original instance, flags and application version without
// interpreting provider policy. No pointer into a callback survives here.
i32 ARTS_STDCALL EnumSessionCallback(const DPSESSIONDESC2* desc, ulong*, ulong, void*)
{
    if (!desc || sessionCount >= maxSessionRows)
        return 0;
    static_assert(sizeof(GUID) == 16 && sizeof(char*) == 4);
    const auto* data = reinterpret_cast<const unsigned char*>(desc);
    u32 bytes;
    std::memcpy(&bytes, data, sizeof(bytes));
    if (bytes < 0x50)
        return 1;
    const char* name;
    std::memcpy(&name, data + 0x30, sizeof(name));
    if (!name)
        return 1;

    SessionRow& item = sessionRows[sessionCount];
    std::memcpy(&item.instance, data + 0x08, sizeof(item.instance));
    std::memcpy(&item.flags, data + 0x04, sizeof(item.flags));
    std::memcpy(&item.version, data + 0x40, sizeof(item.version));
    item.menuLock = 0;
    std::snprintf(item.name, sizeof(item.name), "%.63s", name);
    Debugf("%d: %s\n", sessionCount, item.name);
    ++sessionCount;
    return 1;
}

// game.asm 173804–173831 and 174770–174819.
i32 asNetwork::GetNumSessions()
{
    return sessionCount;
}

char* asNetwork::GetEnumSession(i32 row)
{
    return dplay_ && validSessionRow(row) ? sessionRows[row].name : nullptr;
}

i32 asNetwork::GetGameVersion(i32 row)
{
    return validSessionRow(row) ? sessionRows[row].version : 0;
}

i32 asNetwork::GetEnumSessionLock(i32 row)
{
    return validSessionRow(row) ? sessionRows[row].menuLock : 0;
}

void asNetwork::SetEnumSessionLock(i32 row, i32 value)
{
    if (validSessionRow(row))
        sessionRows[row].menuLock = value;
}

// game.asm 11775–11956. The first field is the displayed name and the
// second is the city directory. Unknown cities take precedence over version.
void mmInterface::ShowSessions()
{
    NETMGR.GetSessionsAsynch();
    string session;
    ClearSessions();
    for (i32 row = 0; row < NETMGR.GetNumSessions(); ++row)
    {
        char* entry = NETMGR.GetEnumSession(row);
        if (!entry)
            continue;
        session = entry;
        string city = session.SubString(2);
        const u32 message = !CityList()->GetCityInfo(city.get()) ? 0x71
            : NETMGR.GetGameVersion(row) != 5 ? 0x72 : 0;
        NETMGR.SetEnumSessionLock(row, message ? 1 : 0);
        char text[256];
        if (message)
            std::snprintf(text, sizeof(text), "%s", AngelReadString(message)->Text);
        else
            std::snprintf(text, sizeof(text), "%s", session.SubString(1).get());
        MenuNetSelect->SetSession(text, row);
    }
}

// game.asm 11979–11993. Both sym_635270 and flt_61A2B8 start at 3.0.
// Compare the unrounded sum as on the x87, storing a float between frames.
void mmInterface::RefreshSessions()
{
    static f32 elapsed = 3.0f;
    const double now = static_cast<double>(elapsed) + ARTSPTR->GetUpdateDelta();
    elapsed = static_cast<f32>(now);
    if (now >= 3.0)
    {
        ShowSessions();
        elapsed = 0.0f;
    }
}
"""
