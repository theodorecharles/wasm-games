// Direct Play! IOP calls with an isolated in-memory card. No EE or game.
#include <cstdio>
#include <cstring>
#include <fstream>
#include "AppConfig.h"
#include "jit-vm.h"
#include "Ps2Const.h"
#include "iop/IopBios.h"
#include "iop/Iop_SubSystem.h"
#include "iop/Iop_McServ.h"

extern "C" bool PlayConsumeCardChange();

fs::path CAppConfig::GetBasePath() const { return "/ps2"; }

int main() {
    // The standalone IOP creates an empty dispatch block on construction.
#define PS2_IMPORT(name, signature) Jitter::CWasmFunctionRegistry::RegisterFunction(reinterpret_cast<uintptr_t>(&name), "_" #name, signature);
#include "jit-imports.inc"
#undef PS2_IMPORT
    using Mc = Iop::CMcServ;
    const fs::path folder = "/ps2/test-card";
    fs::create_directories(folder);
    auto& config = CAppConfig::GetInstance();
    const char* preference = Mc::GetMcPathPreference(0);
    config.RegisterPreferencePath(preference, "");
    config.SetPreferencePath(preference, folder);
    Iop::CSubSystem iop(true);
    iop.Reset();
    auto* bios = static_cast<CIopBios*>(iop.m_bios.get());
    bios->Reset(PS2::IOP_BASE_RAM_SIZE, {});
    auto* card = bios->GetMcServ();
    auto invoke = [&](uint32 command, auto& request, uint8* input = nullptr) {
        uint32 result = 0;
        card->Invoke(command | Mc::CMD_FLAG_DIRECT, reinterpret_cast<uint32*>(&request),
                     sizeof(request), &result, sizeof(result), input);
        return static_cast<int32>(result);
    };
    Mc::CMD open{};
    std::strcpy(open.name, "checkpoint");
    if (invoke(Mc::CMD_ID_OPEN, open) >= 0 || PlayConsumeCardChange()) return 1;
    open.flags = Mc::OPEN_FLAG_CREAT | Mc::OPEN_FLAG_RDWR;
    const auto handle = invoke(Mc::CMD_ID_OPEN, open);
    if (handle < 0 || !PlayConsumeCardChange() || PlayConsumeCardChange()) return 2;

    Mc::FILECMD file{};
    file.handle = handle;
    uint8 input[] = {'H','A','L','O'};
    file.size = sizeof(input);
    if (invoke(Mc::CMD_ID_WRITE, file, input) != 4 || !PlayConsumeCardChange()) return 3;
    auto read = [&]() {
        std::ifstream cardFile(folder / open.name, std::ios::binary);
        return std::string(std::istreambuf_iterator<char>(cardFile), std::istreambuf_iterator<char>());
    };
    if (read() != "HALO") return 4;
    uint8 second[] = {'D','I','V','E'};
    if (invoke(0x1b, file, second) != 4 || !PlayConsumeCardChange() || read() != "HALODIVE") return 5;
    if (invoke(Mc::CMD_ID_CLOSE, file) != 0 || !PlayConsumeCardChange() || read() != "HALODIVE") return 6;
    if (invoke(Mc::CMD_ID_DELETE, open) != 0 || !PlayConsumeCardChange() ||
        PlayConsumeCardChange() || fs::exists(folder / open.name)) return 7;
    std::puts("MCServ passed missing-file, create, write, write-fast, close, delete and dirty-notification checks.");
    return 0;
}
