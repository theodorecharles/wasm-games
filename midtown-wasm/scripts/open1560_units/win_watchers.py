"""Native Windows menu helpers from the supplied Open1560 procedures.

These workers require the native dxinit window, Windows SDK and host APIs.
An SDL window ID in an Emscripten build cannot be used as a native HWND.
"""

import hashlib
import json
import re


def generate(assembly: str) -> str:
    if hashlib.sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unsupported Open1560 menu watcher assembly")
    names = dict(re.findall(r"^(asc_(?:6356|6357|640D|640E|641A|641B)[0-9A-F]{2}) db '([^'\n]*(?:',5Ch,'[^'\n]*)*)',0$",
                            assembly, re.M))
    return re.sub(r"\$(asc_[A-F0-9]+)", lambda m: json.dumps(names[m[1]].replace("',5Ch,'", "\\")),
                  HEADER + COMMAND + WATCHERS)


HEADER = r"""
#if defined(_WIN32) && !defined(__EMSCRIPTEN__)
#include "core/minwin.h"
#include <shellapi.h>
#include "localize/localize.h"
#include "pcwindis/dxinit.h"
#include <cstdio>

extern "C" {
extern void* volatile sym_705990;
extern void* volatile sym_7058B4;
extern void* volatile sym_6A6EC0;
}

namespace {
"""


COMMAND = r"""
// The owner reserves 128 bytes for the handler and 256 for the complete
// command. Never launch a partially formatted command on truncation.
bool ZoneCommand(char (&command)[256], const char* handler, const char* destination)
{
    command[0] = '\0';
    if (!handler || !*handler || !destination || !*destination)
        return false;
    const int length = std::snprintf(command, sizeof(command), "%s%s%s", handler, $asc_6356B4, destination);
    if (length < 0 || static_cast<unsigned>(length) >= sizeof(command))
    {
        command[0] = '\0';
        return false;
    }
    return true;
}
"""


WATCHERS = r"""
struct MenuWatcher
{
    STARTUPINFOA startup {};

    MenuWatcher()
    {
        GetStartupInfoA(&startup);
        Sleep(500);
    }

    bool run(char* command, void* volatile& active, const char* waiting, const char* stopping,
             const char* failure, bool foreground = false, const char* application = nullptr)
    {
        PROCESS_INFORMATION child {};
        if (!CreateProcessA(application, command, nullptr, nullptr, FALSE, 0, nullptr, nullptr,
                            &startup, &child))
        {
            Displayf("%s", failure);
            return false;
        }
        CloseHandle(child.hThread);
        InterlockedExchangePointer(&active, child.hProcess);
        Displayf("%s", waiting);
        // Always wait for our own process, even if another action has
        // replaced its slot during the initial 500 ms delay.
        if (WaitForSingleObject(child.hProcess, INFINITE) == WAIT_FAILED)
            Errorf("Menu helper wait failed (%lu)", GetLastError());
        // Retire our slot before the handle can be reused. A superseded
        // worker must not steal focus from the newer helper.
        const bool current = InterlockedCompareExchangePointer(&active, nullptr, child.hProcess) == child.hProcess;
        CloseHandle(child.hProcess);
        if (current)
        {
            ShowWindow(hwndMain, SW_RESTORE);
            if (foreground)
                SetForegroundWindow(hwndMain);
        }
        Displayf("%s", stopping);
        return true;
    }
};
} // namespace

// game.asm 7548-7590. The menu only reads the current user's EnableAutodial
// preference. It does not need write access to the Internet Settings key.
bool IsModemDialin()
{
    HKEY key {};
    DWORD enabled = 0;
    if (RegOpenKeyExA(HKEY_CURRENT_USER, $asc_635600, 0, KEY_QUERY_VALUE, &key) == ERROR_SUCCESS)
    {
        DWORD bytes = sizeof(enabled), type = 0;
        const auto result = RegQueryValueExA(key, $asc_63563C, nullptr, &type,
            reinterpret_cast<BYTE*>(&enabled), &bytes);
        RegCloseKey(key);
        if (result != ERROR_SUCCESS || type != REG_DWORD || bytes != sizeof(enabled))
            enabled = 0;
    }
    Displayf($asc_63564C, static_cast<unsigned>(enabled));
    return enabled != 0;
}

// game.asm 220529. The zero thread exit code means the worker finished.
// Only the original two control-panel/help handlers have shell fallbacks.
ulong ARTS_STDCALL HelpWatcher(void*)
{
    MenuWatcher watcher;
    char command[] = $asc_641A94;
    if (!watcher.run(command, sym_705990, $asc_641AA4, $asc_641AC8, $asc_641AE8))
        ShellExecuteA(nullptr, nullptr, $asc_641B0C, nullptr, nullptr, SW_SHOWNORMAL);
    return 0;
}

// game.asm 203966
ulong ARTS_STDCALL CalibrateWatcher(void*)
{
    MenuWatcher watcher;
    char command[] = $asc_640D9C;
    if (!watcher.run(command, sym_7058B4, $asc_640DCC, $asc_640DF8, $asc_640E1C))
        ShellExecuteA(nullptr, nullptr, $asc_640E68, $asc_640E44, nullptr, SW_SHOWNORMAL);
    return 0;
}

// game.asm 7593. Query only the default value of the native HTML handler.
ulong ARTS_STDCALL ZoneWatcher(void*)
{
    MenuWatcher watcher;
    constexpr char fallback[] = $asc_635684;
    char handler[129] {};
    bool registered = false;
    HKEY key {};
    if (RegOpenKeyExA(HKEY_CLASSES_ROOT, $asc_635668, 0, KEY_QUERY_VALUE, &key) == ERROR_SUCCESS)
    {
        DWORD bytes = sizeof(handler) - 1, type = 0;
        const auto status = RegQueryValueExA(key, nullptr, nullptr, &type, reinterpret_cast<BYTE*>(handler), &bytes);
        RegCloseKey(key);
        registered = status == ERROR_SUCCESS && type == REG_SZ && bytes && handler[0];
    }

    const auto* destination = AngelReadString(MM_IDS_105);
    char command[256];
    if (!ZoneCommand(command, registered ? handler : fallback, destination ? destination->Text : nullptr))
    {
        Displayf($asc_635704);
        return 0;
    }
    Displayf($asc_6356B8, command);
    // Pass the fallback path separately so spaces in Program Files
    // cannot cause Windows to select an unrelated executable.
    watcher.run(command, sym_6A6EC0, $asc_6356C0, $asc_6356E4, $asc_635704,
                true, registered ? nullptr : fallback);
    return 0;
}
#endif
"""
