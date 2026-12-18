#pragma once
// Subset of the XInput ABI consumed by the original CXInputDevice. The
// browser polls just the pad selected by the shared shell, on device zero.
#include <stdint.h>
using SHORT=int16_t;
using USHORT=uint16_t;
using FLOAT=float;
struct XINPUT_GAMEPAD {
    uint16_t wButtons;
    uint8_t bLeftTrigger, bRightTrigger;
    int16_t sThumbLX, sThumbLY, sThumbRX, sThumbRY;
};
struct XINPUT_STATE {
    uint32_t dwPacketNumber;
    XINPUT_GAMEPAD Gamepad;
};
enum : uint16_t {
    XINPUT_GAMEPAD_DPAD_UP=1, XINPUT_GAMEPAD_DPAD_DOWN=2,
    XINPUT_GAMEPAD_DPAD_LEFT=4, XINPUT_GAMEPAD_DPAD_RIGHT=8,
    XINPUT_GAMEPAD_START=0x10, XINPUT_GAMEPAD_BACK=0x20,
    XINPUT_GAMEPAD_LEFT_THUMB=0x40, XINPUT_GAMEPAD_RIGHT_THUMB=0x80,
    XINPUT_GAMEPAD_LEFT_SHOULDER=0x100, XINPUT_GAMEPAD_RIGHT_SHOULDER=0x200,
    XINPUT_GAMEPAD_A=0x1000, XINPUT_GAMEPAD_B=0x2000,
    XINPUT_GAMEPAD_X=0x4000, XINPUT_GAMEPAD_Y=0x8000,
    XINPUT_GAMEPAD_TRIGGER_THRESHOLD=30
};
