"""Open1560 multiplayer menu capability flags. Native provider calls stay external."""
from hashlib import sha256


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 provider capability source")
    return SOURCE


SOURCE = r"""// Open1560 game.asm 172387-172448, 175021-175024, 506342.
#include "mmnetwork/network.h"
#include <cstddef>

// Original BSS counter shared with QueryModems and EnumModemAddress.
// The query's return value is not the number of enumerated devices.
i32 sym_6A8980;

i32 asNetwork::GetNumModems()
{
    return sym_6A8980;
}

i32 asNetwork::GetNetworkCaps()
{
    static_assert(offsetof(asNetwork, dplay_) == 0x2c && offsetof(asNetwork, caps_) == 0x5c);
    static_assert(sizeof(NETCOMMPACK) == 0x68);
    if (caps_)
        return caps_;

    GetProtocols();
    if (SetProtocol(0))
    {
        caps_ |= 1;
        Disconnect();
    }

    // Use an empty local descriptor for the probe. No session is joined.
    NETCOMMPACK pack {};
    if (SetProtocol(1, &pack))
    {
        caps_ |= 2;
        Disconnect();
    }

    QueryModems();
    if (GetNumModems())
        caps_ |= 4;
    if (dplay_)
        Disconnect();
    return caps_;
}
"""
