// Browser platform services used by the original single-player application.
#include "data7/printer.h"
#include "localize/localize.h"
#include "mmaudio/manager.h"
#include "mmgame/interface.h"
#include "mmnetwork/network.h"
#include "mmui/dlg_password.h"
#include "wasm_files.h"
#include <cstdio>
#include <cstring>

// HasMidtownCD selects the original CD music controls. Archive-only
// installations use the game's own no-disc path and retain sound effects.
u8 AudManager::CheckCDFile(aconst char* name)
{
    if (!name || std::strcmp(name, "cdid.txt") != 0) return 0;
    const auto path = mm1::mountedPath("/disc/cdid.txt");
    auto* marker = std::fopen(path.c_str(), "rb");
    if (!marker) return 0;
    const bool readable = std::fgetc(marker) != EOF;
    std::fclose(marker);
    return readable;
}

// The Windows provider cannot open a session in the browser. Return the
// failure result understood by the existing menu and leave its state intact.
static i32 unavailableSession()
{
    Warningf("DirectPlay is unavailable in this browser. Choose Single Player.");
    return 0;
}

i32 asNetwork::CreateSession(char*, char*, i32, NETSESSION_DESC*) { return unavailableSession(); }
i32 asNetwork::JoinSession(i32, char*) { return unavailableSession(); }
i32 mmInterface::JoinPasswordSession(i32) { return unavailableSession(); }

// The game constructs every popup during menu startup. Give the offline
// session popup a cancel action without prompting for network credentials.
Dialog_Password::Dialog_Password(i32 id, f32 x, f32 y, f32 width, f32 height, char* background)
    : PUMenuBase(id, x, y, width, height, background)
{
    AssignName(LOC_TEXT("Multiplayer unavailable"));
    CreateTitle();
    AddBMButton(102, "dlg_cancel"_xconst, .3f, .6f, 4, nullptr, nullptr, -1, 0);
    SetBstate(0);
    PreSetup();
}

void Dialog_Password::PreSetup()
{
    std::memset(gapC0, 0, sizeof(gapC0));
}

// The game replaces ordinary new/delete with its active ARTS heap. With
// exceptions off libc++ can service nothrow new through its own malloc.
// Pair both forms with the same allocator used by the engine's delete.
#include "memory/stub.h"
#include <new>
void* operator new(std::size_t n, const std::nothrow_t&) noexcept
{
    return arts_malloc(n ? n : 1);
}
void* operator new[](std::size_t n, const std::nothrow_t&) noexcept
{
    return arts_malloc(n ? n : 1);
}
void operator delete(void* p, const std::nothrow_t&) noexcept { if (p) arts_free(p); }
void operator delete[](void* p, const std::nothrow_t&) noexcept { if (p) arts_free(p); }
