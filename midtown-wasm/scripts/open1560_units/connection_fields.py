"""Local Open1560 selection fields from the supplied NetSelectMenu methods."""

from hashlib import sha256


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 connection field assembly")
    return CPP


CPP = r"""
#include "mmui/netselect.h"
#include <cstring>

namespace {
constexpr i32 optionValues[] = {9600, 14400, 38400, 56000, 57600, 115200, 128000, 256000};
constexpr i32 optionCount = sizeof(optionValues) / sizeof(optionValues[0]);
constexpr auto addressOffset = 0x224 - 0x20c;
constexpr auto phoneOffset = 0x24c - 0x20c;
constexpr auto textCapacity = 40;
static_assert(sizeof(NetSelectMenu::initial_text_) == textCapacity);
static_assert(sizeof(NetSelectMenu::other_text_) == textCapacity);
static_assert(sizeof(NetSelectMenu::gap130) == 5 * sizeof(i32));
static_assert(sizeof(NetSelectMenu::gap20C) == phoneOffset + textCapacity);

// A fixed field can be the source as well as the destination. Copy literal
// bytes, cap the read even on an unterminated record, and keep the terminator.
template<class Byte>
void copyField(Byte* out, const char* value)
{
    i32 length = 0;
    if (value) {
        while (length < textCapacity - 1 && value[length]) ++length;
        std::memmove(out, value, length);
    }
    out[length] = 0;
}
}

// game.asm 204890-205021. The supplied builder stores the choices and
// restores the previous local text. It does not create any extra controls.
void NetSelectMenu::SetPhoneNumber(char* value)
{
    copyField(other_text_, value);
}

void NetSelectMenu::SetIPAddress(char* value)
{
    copyField(initial_text_, value);
}

void NetSelectMenu::BuildAllTheModemWidgets(f32, f32, f32, f32, char* options)
{
    modem_options_.Init(150);
    modem_options_ = options;
    modem_index_ = 0;
    copyField(other_text_, reinterpret_cast<const char*>(gap20C + phoneOffset));
}

// game.asm 205057-205066.
void NetSelectMenu::IPAddressCallback()
{
    BuildComs();
    on_protocol_.Call();
}

// game.asm 205069-205222. The five selection values and saved words use
// different orders. Preserve the sixth word and the unused ends of both
// strings, and copy from byte storage without typed pointer aliasing.
void NetSelectMenu::BuildComs()
{
    i32 fields[5];
    std::memcpy(fields, gap130, sizeof(fields));
    const i32 choice = fields[2];
    const i32 value = optionValues[choice >= 0 && choice < optionCount ? choice : 0];
    const i32 saved[] = {fields[0], value, fields[4], fields[1], fields[3]};
    std::memcpy(gap20C, saved, sizeof(saved));
    copyField(gap20C + addressOffset, initial_text_);
    copyField(gap20C + phoneOffset, other_text_);
}

void NetSelectMenu::SetComs()
{
    i32 saved[5];
    std::memcpy(saved, gap20C, sizeof(saved));
    i32 choice = 0;
    for (i32 i = 1; i < optionCount; ++i)
        if (saved[1] == optionValues[i])
            choice = i;
    const i32 fields[] = {saved[0], saved[3], choice, saved[4], saved[2]};
    std::memcpy(gap130, fields, sizeof(fields));
    SetIPAddress(reinterpret_cast<char*>(gap20C + addressOffset));
    SetPhoneNumber(reinterpret_cast<char*>(gap20C + phoneOffset));
}
"""
