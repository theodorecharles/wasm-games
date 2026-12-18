"""Local serial and address popup controls from the supplied Open1560 revision.

Only the local UI submit flag and option record are handled here. All
endpoint and transport operations remain external.
"""

from hashlib import sha256
import re


def _serial(source):
    marker = "u8 gapC0[0x88];"
    if source.count(marker) != 1 or source.count("struct NETCOMMPACK;") != 1:
        raise ValueError("Unexpected Dialog_Serial layout")
    source = source.replace("struct NETCOMMPACK;", '#include "data7/str.h"\n#include "mmnetwork/network.h"')
    return source.replace(marker, """i32 field_C0 {};
    i32 port_ {}, parity_ {}, baud_ {}, flow_ {}, stop_bits_ {};
    string names_;
    NETCOMMPACK pack_ {};""")


PORTS = {
    "mmui/dlg_serial.h": ("8e7ee37bbf31d83f3ee49e1f12579b577323a9d6b229fde111ae069968d65ba5", _serial),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 connection dialog assembly")
    labels = dict(re.findall(r"^(asc_640[9A][0-9A-F]{2}) db '([A-Za-z0-9_ /|]+)',0$", assembly, re.M))
    return re.sub(r"\$(asc_[0-9A-F]+)", lambda match: labels[match[1]], _SOURCE)


_SOURCE = r"""
#include "localize/localize.h"
#include "mmui/dlg_serial.h"
#include "mmui/dlg_tcpip.h"
#include "mmwidget/manager.h"
#include "mmwidget/textdrop.h"
#include <cstring>

// game.asm 198454–199217. Each row gets a copy of the option string.
// Only the first dropdown supplies the vertical spacing for all five.
Dialog_Serial::Dialog_Serial(i32 id, f32 x, f32 y, f32 width, f32 height, char* background)
    : PUMenuBase(id, x, y, width, height, background)
{
    AssignName(LOC_TEXT("$asc_640914"));
    CreateTitle();
    auto row = [this](LocString* label, i32* index, f32 top, u32 first, u32 count)
    {
        names_.Init(100);
        names_ = AngelReadString(first)->Text;
        for (u32 i = 1; i < count; ++i)
        {
            names_ += "$asc_640930";
            names_ += AngelReadString(first + i)->Text;
        }
        return AddTextDropdown(-1, label, index, .1f, top, .8f, .075f,
                               names_, 15, 0, 24, [this] { BuildComs(); }, nullptr);
    };
    f32 top = .1f;
    auto* ports = row(LOC_TEXT("$asc_64093C"), &port_, top, 341, 4);
    const f32 step = ports->GetScreenHeight() / menu_height_;
    row(LOC_TEXT("$asc_640960"), &baud_,      top += step, 345, 8);
    row(LOC_TEXT("$asc_640974"), &stop_bits_, top += step, 353, 3);
    row(LOC_TEXT("$asc_640990"), &flow_,      top += step, 356, 5);
    row(LOC_TEXT("$asc_6409AC"), &parity_,    top += step, 361, 4);
    AddBMButton(102, "$asc_6409B4"_xconst, .1f, .8f, 4, nullptr, nullptr, -1, 0);
    AddBMButton(101, "$asc_6409C0"_xconst, .6f, .8f, 4, nullptr, nullptr, -1, 0);
    SetBstate(0);
}

Dialog_Serial::~Dialog_Serial() = default;

void Dialog_Serial::PreSetup()
{
    field_C0 = 0;
}

// game.asm 199220–199285. Only the first five words of the local UI
// record change. The unsigned range check also catches a negative index.
void Dialog_Serial::BuildComs()
{
    static constexpr i32 rates[] = {9600, 14400, 38400, 56000, 57600, 115200, 128000, 256000};
    pack_.dword0 = port_;
    pack_.dword10 = flow_;
    pack_.dwordC = parity_;
    pack_.dword8 = stop_bits_;
    pack_.dword4 = rates[static_cast<u32>(baud_) < 8 ? baud_ : 0];
}

NETCOMMPACK* Dialog_Serial::GetCommPack()
{
    BuildComs();
    return &pack_;
}

// game.asm 199416–199544. The input starts empty and retains its text
// on PreSetup. The input callback sets only a local submission flag.
Dialog_TCPIP::Dialog_TCPIP(i32 id, f32 x, f32 y, f32 width, f32 height, char* background)
    : PUMenuBase(id, x, y, width, height, background)
{
    AssignName(LOC_TEXT("$asc_6409F0"));
    auto* text = reinterpret_cast<char*>(gapC0);
    text[0] = '\0';
    AddTextField(100, LOC_TEXT("$asc_640A04"), text, .05f, .1f, .9f, .1f,
                 15, 1, 0x17, MenuMgr()->field_C8, 0, [this] { IPAddressCallback(); });
    AddBMButton(102, "$asc_640A14"_xconst, .05f, .6f, 4, nullptr, nullptr, -1, 0);
    AddBMButton(101, "$asc_640A20"_xconst, .3f, .6f, 4, nullptr, nullptr, -1, 0);
    SetBstate(0);
}

void Dialog_TCPIP::PreSetup()
{
    // mmInterface reads this submission flag via the same raw bytes.
    std::memset(gapC0 + 0x28, 0, sizeof(i32));
}

void Dialog_TCPIP::IPAddressCallback()
{
    const i32 submitted = 1;
    std::memcpy(gapC0 + 0x28, &submitted, sizeof(submitted));
}
"""
