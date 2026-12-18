"""Open1560 player registration using the existing owner's DirectPlay4A interface."""

from hashlib import sha256
import re

if __package__:
    from . import roster_lookup
else:
    import roster_lookup


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 player registration assembly")
    symbol = re.escape("?CreatePlayer@asNetwork@@QAEHPADPAXH@Z")
    proc = re.search(rf"^{symbol} PROC PUBLIC\n(.*?)^{symbol} ENDP$", assembly, re.M | re.S)
    if not proc or len(proc[1].splitlines()) != 81:
        raise ValueError("Unexpected asNetwork::CreatePlayer procedure")
    labels = dict(re.findall(r"^(asc_63D304|asc_63D320) db '([^'\n]*)',0$", assembly, re.M))
    headers = '#include "mmnetwork/network.h"\n#include "data7/printer.h"\n'
    return headers + roster_lookup.ABI + re.sub(r"\$(asc_[0-9A-F]+)", lambda m: labels[m[1]], METHOD)


METHOD = r"""
// game.asm 172794-172876. The provider borrows the caller's record. The
// lobby owns its original DPNAME and both strings throughout this call.
i32 asNetwork::CreatePlayer(char* displayName, void* record, i32 length)
{
    static_assert(offsetof(RosterMethods, CreatePlayer) == 0x18 && sizeof(DPID) == 4);
    static_assert(offsetof(asNetwork, player_id_) == 0x34 && offsetof(asNetwork, dp_connection_) == 0x38);
    const auto failed = [] {
        Warningf("$asc_63D304");
        return 0;
    };
    if (!dplay_ || !dplay_->methods || !dplay_->methods->CreatePlayer || length < 0 || (length && !record))
        return failed();

    DPNAME profile {sizeof(DPNAME), 0, displayName, nullptr};
    if (in_lobby_)
    {
        // The supplied DX6 DPLCONNECTION is opaque in the portable headers.
        // Only inspect its declared size and local player name field at +12.
        if (!dp_connection_)
            return failed();
        const auto* source = reinterpret_cast<const u8*>(dp_connection_);
        u32 size;
        std::memcpy(&size, source, sizeof(size));
        if (size != 40)
            return failed();
        const DPNAME* supplied;
        std::memcpy(&supplied, source + 12, sizeof(supplied));
        if (!supplied)
            return failed();
        std::memcpy(&size, supplied, sizeof(size));
        if (size != sizeof(profile))
            return failed();
        std::memcpy(&profile, supplied, sizeof(profile));
    }
    if (is_host_ && secure_ == 1)
        profile.flags = 0x100;

    const auto previous = player_id_;
    if (dplay_->methods->CreatePlayer(dplay_, &player_id_, &profile, nullptr, record, u32(length), 0) != 0)
    {
        // Failed calls do not publish a partially written output ID.
        player_id_ = previous;
        return failed();
    }
    // LobbyCreate supplies a null display name.
    Debugf("$asc_63D320", displayName ? displayName : "");
    return 1;
}
"""
