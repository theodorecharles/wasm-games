// Exercise Play! PADMAN and SIO2 directly. No guest VM or mounted media.
#include <array>
#include <cstdio>
#include "AppConfig.h"
#include "iop/Iop_PadMan.h"
#include "iop/Iop_Sio2.h"

fs::path CAppConfig::GetBasePath() const { return "/ps2"; }

using Pad = PS2::CControllerInfo;
constexpr Pad::BUTTON order[] = {
    Pad::DPAD_RIGHT, Pad::DPAD_LEFT, Pad::DPAD_UP, Pad::DPAD_DOWN,
    Pad::TRIANGLE, Pad::CIRCLE, Pad::CROSS, Pad::SQUARE,
    Pad::L1, Pad::R1, Pad::L2, Pad::R2
};

int main() {
    Iop::CIntc intc;
    Iop::CSio2 sio(intc);
    Iop::CPadMan padman;
    alignas(16) std::array<uint8, 1024> ram{};
    std::array<uint32, 8> open{0x80000100, 0, 0, 0, 0x100};
    std::array<uint32, 8> reply{};
    padman.Invoke(1, open.data(), sizeof(open), reply.data(), sizeof(reply), ram.data());
    const auto* pad = ram.data() + 0x100 + 0x40 + 8; // second PAD_DATA_STD record
    auto transfer = [&sio](uint8 cmd, uint8 first, unsigned count) {
        std::array<uint8, 21> tx{1, cmd, 0, first, 0xff, 3}, rx{};
        sio.WriteRegister(Iop::CSio2::ADDR_BEGIN + 0x68, 0x0c);
        sio.WriteRegister(Iop::CSio2::ADDR_BEGIN, (count << 18) | (count << 8));
        sio.ReceiveDmaIn(tx.data(), count, 1, 0);
        sio.ReceiveDmaOut(rx.data(), count, 1, 0);
        return rx;
    };
    transfer(0x43, 1, 9);
    transfer(0x4f, 0xff, 9);
    transfer(0x43, 0, 9);
    if (reply[3] != 1 || pad[1] != 0x79) return 1;
    for (auto* device : std::array<CPadInterface*, 2>{&sio, &padman}) {
        for (const auto button : order) device->SetButtonPressure(0, button, 0, ram.data());
        device->SetButtonState(0, Pad::L3, false, ram.data());
        device->SetButtonState(0, Pad::R3, false, ram.data());
        device->SetButtonState(0, Pad::START, false, ram.data());
        device->SetButtonState(0, Pad::SELECT, false, ram.data());
        device->SetAxisState(0, Pad::ANALOG_LEFT_X, 31, ram.data());
    }
    for (unsigned index = 0; index < 12; ++index) {
        const auto button = order[index];
        for (uint8 value : {128, 255, 0}) {
            sio.SetButtonPressure(0, button, value, ram.data());
            padman.SetButtonPressure(0, button, value, ram.data());
            const auto rx = transfer(0x42, 0, 21);
            const uint32 bits = 0xffff ^ (value ? CPadInterface::GetButtonMask(button) : 0);
            if (rx[1] != 0x79 || rx[7] != 31 || pad[6] != 31 ||
                ((rx[3] << 8) | rx[4]) != bits || ((pad[2] << 8) | pad[3]) != bits) return 2;
            for (unsigned offset = 0; offset < 12; ++offset) {
                const auto expected = offset == index ? value : 0;
                if (rx[9 + offset] != expected || pad[8 + offset] != expected) return 3;
            }
        }
    }
    std::puts("PADMAN and SIO2 passed 12 pressure channels at 0, 128 and 255 with digital bits and analog stick.");
    return 0;
}
