#include <cstdio>
#include <cstring>

#include "AppConfig.h"
#include "PS2VM_Preferences.h"
#include "jit-vm.h"
#include "gs/GSH_Null.h"
#include "iop/IopBios.h"

fs::path CAppConfig::GetBasePath() const {
    return "/ps2";
}

class ProbeVM : public BrowserPlayVM {
public:
    bool checkGuest(const char* path, unsigned expectedColor, bool opticalDisc = false) {
        bool passed = false;
        m_mailBox.SendCall([&]() {
            // The programs share an entry address. Drive the EE on its VM
            // worker for a bounded number of cycles to check deterministic output.
            CAppConfig::GetInstance().SetPreferencePath(PREF_PS2_CDROM0_PATH, opticalDisc ? path : "");
            Reset();
            if (opticalDisc) {
                m_ee->m_os->BootFromCDROM();
            } else {
                m_ee->m_os->BootFromFile(path);
            }
            bool exited = false;
            auto connection = m_ee->m_os->OnRequestExit.Connect([&]() { exited = true; });
            for (int slice = 0; !exited && slice < 32; ++slice) {
                m_ee->ExecuteCpu(64);
            }
            unsigned color = 0;
            std::memcpy(&color, m_ee->m_ram + 0x110000, sizeof(color));
            passed = exited && color == expectedColor;
            std::printf("%s exit %d, color %u (expected %u)\n", path, exited, color, expectedColor);
        }, true);
        return passed;
    }
};

int main() {
    ProbeVM machine;
    machine.Initialize();
    machine.CreateGSHandler(CGSH_Null::GetFactoryFunction());
    auto* bios = dynamic_cast<CIopBios*>(machine.m_iop->m_bios.get());
    bool passed = machine.m_ee->m_os && bios && bios->GetIoman() && machine.GetGSHandler();
    passed = passed && machine.checkGuest("/red.elf", 3) && machine.checkGuest("/green.elf", 5);
    passed = passed && machine.checkGuest("/reload.elf", 0x0305);
#ifdef PS2_CHECK_OPTICAL_DISC
    passed = passed && machine.checkGuest("/guest.iso", 5, true);
#endif
    machine.Destroy();
    std::printf("PlayCore HLE boot and guest restart: %s\n", passed ? "passed" : "failed");
    return passed ? 0 : 1;
}
