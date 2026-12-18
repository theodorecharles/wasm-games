"""Compile native MixerCTL against WinMM declarations and record only in-memory callbacks."""

import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import native_mixer
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    import native_mixer
    from test_paths import ENGINE_ROOT, TEST_ROOT


SOURCE = ENGINE_ROOT / "code/midtown"
CXX = os.environ.get("OPEN1560_HOST_CXX", "c++")
METHODS = ("AssignMixerVolume", "AssignMixerBalance", "GetMixerBalance")
QUERIES = ("mixerGetNumDevs", "mixerGetDevCapsA", "mixerOpen", "mixerGetLineInfoA",
           "mixerGetLineControlsA", "mixerGetControlDetailsA")


class RevisionTests(unittest.TestCase):
    def test_wrong_revision(self):
        with self.assertRaises(ValueError):
            native_mixer.generate("?GetMixerBalance@MixerCTL@@QAEMK@Z PROC PUBLIC")


@unittest.skipUnless((SOURCE / "game.asm").is_file(), "requires the supplied Open1560 sources")
class NativeMixerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.assembly = (SOURCE / "game.asm").read_text()
        cls.cpp = native_mixer.generate(cls.assembly)

    def test_source_contract(self):
        for method in METHODS:
            symbol = "?" + method + "@MixerCTL@@" + ("QAEMK" if method.startswith("Get") else "QAEKMK") + "@Z"
            body = self.assembly.split(symbol + " PROC PUBLIC\n")[1].split(symbol + " ENDP")[0]
            calls = re.findall(r"\[__imp__(mixer\w+)@\d+\]", body)
            self.assertEqual(calls[-1], "mixerClose")
            self.assertEqual(tuple(call for call in calls if call != "mixerClose"),
                             QUERIES + (("mixerSetControlDetails",) if method.startswith("Assign") else ()))
            self.assertIn("50030001h", body)
            self.assertIn("[eax*4+8] ; PATCH paDetails allocation", body)
            self.assertIn("MixerCTL::" + method + "(", self.cpp)
            if method.startswith("Assign"):
                self.assertIn("1005h", body)
                self.assertEqual(body.count("call __ftol"), 2)
        self.assertIn(self.assembly.split("asc_647928 db '")[1].split("',0")[0], self.cpp)

    @unittest.skipUnless(shutil.which(CXX) and shutil.which("nm"), "requires host C++ and nm")
    def test_platform_guards_and_recorders(self):
        root = TEST_ROOT / "native-mixer"
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root) as work:
            stage = Path(work)
            options = dict(cwd=work, env=dict(os.environ, TMPDIR=work), check=True, timeout=30)
            (stage / "native.cpp").write_text(self.cpp)
            flags = [CXX, "-m32", "-std=c++17", "-O2", "-Wall", "-Wextra", "-Werror"]
            # Excluded targets must compile with no Windows headers or SDK functions.
            for target in ([], ["-D__EMSCRIPTEN__"], ["-D_WIN32", "-D__EMSCRIPTEN__"]):
                subprocess.run(flags + target + ["-c", "native.cpp", "-o", "excluded.o"], **options)
                symbols = subprocess.run(["nm", "-C", "excluded.o"], capture_output=True, text=True,
                                         **options).stdout
                self.assertNotIn("MixerCTL", symbols)
                self.assertNotIn("mixer", symbols)
            # Use the supplied MixerCTL and printer declarations, with only the
            # dependent base classes and Win32 headers local to this fixture.
            for path, header in (("core/minwin.h", _WIN), ("mmsystem.h", _WINMM),
                                 ("data7/base.h", "struct Base { virtual ~Base() = default; };"),
                                 ("eventq7/dispatchable.h", _DISPATCH)):
                (stage / path).parent.mkdir(exist_ok=True)
                (stage / path).write_text(header)
            native = flags + ["-D_WIN32", "-I.", "-I" + str(SOURCE)]
            subprocess.run(native + ["-c", "native.cpp", "-o", "native.o"], **options)
            imports = subprocess.run(["nm", "-uC", "native.o"], capture_output=True, text=True,
                                     **options).stdout
            for name in QUERIES + ("mixerSetControlDetails", "mixerClose", "MixerCTL::GetErrorMessage", "Errorf"):
                self.assertIn(" U " + name, imports)
            (stage / "record.cpp").write_text(_RECORDERS + _CHECKS)
            subprocess.run(native + ["record.cpp", "native.o", "-o", "record"], **options)
            subprocess.run([str(stage / "record")], **options)


_WIN = r"""
#pragma once
#define ARTS_IMPORT
#define ARTS_EXPORT
#define ARTS_FORMAT_STRING
#define check_size(name, size) static_assert(sizeof(name) == size)
using f32 = float;
using i32 = int;
using u8 = unsigned char;
using u32 = unsigned int;
using ulong = unsigned long;
using b32 = int;
using UINT = unsigned int;
using DWORD = unsigned long;
using MMRESULT = UINT;
using WPARAM = unsigned;
using LPARAM = long;
using LRESULT = long;
using HWND = void*;
using HMIXER = struct Handle*;
using HMIXEROBJ = struct Object*;
static_assert(sizeof(void*) == 4);
"""

_DISPATCH = r"""
struct Dispatchable
{
    virtual ~Dispatchable() = default;
    virtual LRESULT WindowProc(HWND, UINT, WPARAM, LPARAM) = 0;
};
"""

_WINMM = r"""
#pragma once
#include "core/minwin.h"
constexpr DWORD MIXERLINE_COMPONENTTYPE_SRC_COMPACTDISC = 0x1005;
constexpr DWORD MIXERCONTROL_CONTROLTYPE_VOLUME = 0x50030001;
constexpr DWORD MIXER_GETLINEINFOF_COMPONENTTYPE = 3;
constexpr DWORD MIXER_GETLINECONTROLSF_ONEBYTYPE = 2;
constexpr DWORD MIXER_GETCONTROLDETAILSF_VALUE = 0;
constexpr DWORD MIXER_SETCONTROLDETAILSF_VALUE = 0;
constexpr MMRESULT MMSYSERR_NODRIVER = 6, MMSYSERR_NOMEM = 7;

struct MIXERCAPSA { unsigned char unused[48]; };
struct MIXERLINEA
{
    DWORD cbStruct, dwDestination, dwSource, dwLineID, fdwLine, dwUser, dwComponentType, cChannels;
    unsigned char unused[136];
};
struct MIXERCONTROLA
{
    DWORD cbStruct, dwControlID, dwControlType, fdwControl, cMultipleItems;
    char szShortName[16], szName[64];
    struct { DWORD dwMinimum, dwMaximum, reserved[4]; } Bounds;
    DWORD metrics[6];
};
struct MIXERLINECONTROLSA
{
    DWORD cbStruct, dwLineID, dwControlType, cControls, cbmxctrl;
    MIXERCONTROLA* pamxctrl;
};
struct MIXERCONTROLDETAILS
{
    DWORD cbStruct, dwControlID, cChannels, cMultipleItems, cbDetails;
    void* paDetails;
};
struct MIXERCONTROLDETAILS_UNSIGNED { DWORD dwValue; };
extern "C" {
UINT mixerGetNumDevs();
MMRESULT mixerGetDevCapsA(unsigned, MIXERCAPSA*, UINT);
MMRESULT mixerOpen(HMIXER*, UINT, unsigned, unsigned, DWORD);
MMRESULT mixerGetLineInfoA(HMIXEROBJ, MIXERLINEA*, DWORD);
MMRESULT mixerGetLineControlsA(HMIXEROBJ, MIXERLINECONTROLSA*, DWORD);
MMRESULT mixerGetControlDetailsA(HMIXEROBJ, MIXERCONTROLDETAILS*, DWORD);
MMRESULT mixerSetControlDetails(HMIXEROBJ, MIXERCONTROLDETAILS*, DWORD);
MMRESULT mixerClose(HMIXER);
}
"""

_RECORDERS = r"""
#include <mmsystem.h>
#include "data7/printer.h"
#include "mmaudio/mixer.h"
#include <cassert>
#include <cstdio>
#include <cstring>
#include <string>

constexpr DWORD CD = 0x1005, WAVE = 0x1008;
static struct Handle {} handle;
static const HMIXEROBJ object = reinterpret_cast<HMIXEROBJ>(&handle);
static std::string trace;
static DWORD component = CD, maximum = 1000, channels = 2, samples[] = {750, 500, 111, 999};
static char failure;
static bool failLine;
static MMRESULT reported;
static std::string diagnostic;

static MMRESULT call(char event)
{
    trace += event;
    return failure == event ? 11 : 0;
}

static void check(const char* expected, MMRESULT status = 0)
{
    assert(trace == expected && reported == status);
    if (reported)
        assert(diagnostic == "test % error");
    else if (trace.find('E') != std::string::npos)
        assert(diagnostic == "MixerCTL::GetMixerBalance: mixerGetLineInfo returned 11");
    else
        assert(diagnostic.empty());
    trace.clear();
    diagnostic.clear();
    reported = failure = failLine = 0;
}

MixerCTL::MixerCTL(HWND window) : window_(window) {}
MixerCTL::~MixerCTL() = default;
void MixerCTL::SetDeviceNum(u32 id) { device_id_ = id; }
LRESULT MixerCTL::WindowProc(HWND, UINT, WPARAM, LPARAM) { return 0; }
const char* MixerCTL::GetErrorMessage(ulong code)
{
    trace += 'M';
    reported = code;
    return "test % error";
}
void Errorf(const char* format, ...)
{
    trace += 'E';
    char buffer[128];
    std::va_list args;
    va_start(args, format);
    std::vsnprintf(buffer, sizeof(buffer), format, args);
    va_end(args);
    diagnostic = buffer;
}

UINT mixerGetNumDevs() { return call('N') ? 0 : 4; }
MMRESULT mixerGetDevCapsA(unsigned device, MIXERCAPSA* caps, UINT bytes)
{
    assert(device == 3 && caps && bytes == 0x30);
    return call('C');
}
MMRESULT mixerOpen(HMIXER* out, UINT device, unsigned callback, unsigned instance, DWORD flags)
{
    assert(device == 3 && !callback && !instance && !flags);
    *out = &handle;
    return call('O');
}
MMRESULT mixerGetLineInfoA(HMIXEROBJ h, MIXERLINEA* line, DWORD flags)
{
    assert(h == object && flags == 3 && line->cbStruct == 0xa8 && line->dwComponentType == component);
    const MMRESULT status = call('L');
    if (!failLine && !status)
    {
        line->dwLineID = 0x77;
        line->cChannels = channels;
    }
    return failLine ? 5 : status;
}
MMRESULT mixerGetLineControlsA(HMIXEROBJ h, MIXERLINECONTROLSA* query, DWORD flags)
{
    assert(h == object && flags == 2 && query->cbStruct == 0x18);
    assert(query->dwLineID == (failLine ? 0 : 0x77) && query->dwControlType == 0x50030001);
    assert(query->cControls == 1 && query->cbmxctrl == 0x94 && query->pamxctrl->cbStruct == 0x94);
    query->pamxctrl->dwControlID = 0x99;
    query->pamxctrl->Bounds.dwMinimum = 1;
    query->pamxctrl->Bounds.dwMaximum = maximum;
    return call('T');
}
static MIXERCONTROLDETAILS_UNSIGNED* levels(HMIXEROBJ h, MIXERCONTROLDETAILS* details, DWORD flags)
{
    assert(h == object && flags == 0 && details->cbStruct == 0x18);
    assert(details->dwControlID == 0x99 && details->cChannels == channels && channels <= 4);
    assert(details->cbDetails == 4 && !details->cMultipleItems && details->paDetails);
    return static_cast<MIXERCONTROLDETAILS_UNSIGNED*>(details->paDetails);
}
MMRESULT mixerGetControlDetailsA(HMIXEROBJ h, MIXERCONTROLDETAILS* details, DWORD flags)
{
    auto* data = levels(h, details, flags);
    for (unsigned i = 0; i < channels; ++i)
        data[i].dwValue = samples[i];
    return call('R');
}
MMRESULT mixerSetControlDetails(HMIXEROBJ h, MIXERCONTROLDETAILS* details, DWORD flags)
{
    auto* data = levels(h, details, flags);
    for (unsigned i = 0; i < channels; ++i)
    {
        if (i >= 2)
            assert(data[i].dwValue == samples[i]);
        samples[i] = data[i].dwValue;
    }
    return call('W');
}
MMRESULT mixerClose(HMIXER h)
{
    assert(h == &handle);
    return call('X');
}
"""


_CHECKS = r"""
int main()
{
    MixerCTL mixer(nullptr);
    mixer.SetDeviceNum(3);
    for (char failurePoint : std::string("NCOTR"))
    {
        const char* steps = failurePoint == 'N' ? "N" : failurePoint == 'C' ? "NCME" :
                            failurePoint == 'O' ? "NCOME" : failurePoint == 'T' ? "NCOLTMEX" : "NCOLTRMEX";
        const unsigned error = failurePoint == 'N' ? 6 : 11;
        const unsigned reportedError = failurePoint == 'N' ? 0 : error;
        failure = failurePoint;
        assert(mixer.AssignMixerVolume(.5f, component) == error);
        check(steps, reportedError);
        failure = failurePoint;
        assert(mixer.AssignMixerBalance(.5f, component) == error);
        check(steps, reportedError);
        failure = failurePoint;
        assert(mixer.GetMixerBalance(component) == error);
        check(steps, reportedError);
    }
    failure = 'L';
    assert(mixer.AssignMixerVolume(.5f, component) == 11);
    check("NCOLMEX", 11);
    failure = 'L';
    assert(mixer.GetMixerBalance(component) == 0);
    check("NCOLEX");
    failLine = true;
    failure = 'T';
    assert(mixer.AssignMixerBalance(.5f, component) == 5);
    check("NCOLMEX", 5);
    channels = 0xffffffffu;
    assert(mixer.AssignMixerBalance(.5f, component) == 7);
    check("NCOLTMEX", 7);

    channels = 4;
    auto volume = [&](DWORD which, float value, DWORD left, DWORD right) {
        component = which;
        assert(mixer.AssignMixerVolume(value, which) == 0);
        check("NCOLTRWX");
        assert(samples[0] == left && samples[1] == right);
    };
    auto balance = [&](DWORD which, float value, DWORD left, DWORD right) {
        component = which;
        assert(mixer.AssignMixerBalance(value, which) == 0);
        check("NCOLTRWX");
        assert(samples[0] == left && samples[1] == right);
    };
    auto query = [&](float expected) {
        assert(mixer.GetMixerBalance(component) == expected);
        check("NCOLTRX");
    };

    // The preceding failures must not have primed the CD balance cache.
    volume(CD, .75f, 750, 750);
    balance(CD, .5f, 375, 750);
    query(.5f);
    volume(WAVE, .5f, 500, 500);
    balance(WAVE, -.5f, 500, 250);
    query(-.5f);
    volume(0x1001, .25f, 250, 125);
    volume(CD, .25f, 125, 250);
    balance(CD, 0, 250, 250);
    query(0);
    balance(CD, -1, 250, 0);
    query(-1);
    balance(CD, 1, 0, 250);
    query(1);
    failure = 'W';
    assert(mixer.AssignMixerBalance(-.25f, component) == 11);
    check("NCOLTRWMEX", 11);
    volume(CD, .5f, 500, 375);
    failure = 'W';
    assert(mixer.AssignMixerVolume(.75f, component) == 11);
    check("NCOLTRWMEX", 11);
    failure = 'X';
    volume(CD, .5f, 500, 375);
    balance(CD, 0, 500, 500);
    volume(CD, 0, 0, 0);
    query(0);
    volume(CD, 1.5f, 1500, 1500);
    volume(CD, -.5f, DWORD(-500), DWORD(-500));

    // 1/65535 rounds down as f32. The left product is stored to single
    // precision before truncation, while the right product stays extended.
    maximum = 65535;
    samples[0] = 1;
    samples[1] = 0;
    balance(CD, 0, 1, 0);
    channels = 1;
    volume(CD, .5f, 32767, 0);
    query(-1);
    channels = 0;
    query(0);
    channels = 2;
    maximum = 0;
    query(0);
    balance(CD, .25f, 0, 0);
    assert(samples[2] == 111 && samples[3] == 999);
}
"""


if __name__ == "__main__":
    unittest.main()
