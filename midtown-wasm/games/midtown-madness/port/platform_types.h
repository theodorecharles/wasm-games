#pragma once

// The legacy renderer settings record carries two 16-byte identifiers.
// No COM, DirectPlay, or system libraries are linked by the browser build.
struct _GUID {
    u32 Data1;
    u16 Data2, Data3;
    u8 Data4[8];
};
using GUID = _GUID;
static_assert(sizeof(GUID) == 16);
using DPID = u32;

struct IDirectPlay4A;
struct IDirectPlayLobby3A;
struct DPNAME;
struct DPLCONNECTION;
struct DPSESSIONDESC2;
struct DPMSG_GENERIC;
