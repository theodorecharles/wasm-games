"""Verify the unmodified owner player against a memory-only WinMM recorder."""

from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import audio_options, audio_reinit, audio_mix, disc_device
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, stage_headers
else:
    import audio_options, audio_reinit, audio_mix, disc_device
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, stage_headers


CODE = ENGINE_ROOT / "code/midtown"
PINS = {
    "mmaudio/cd.cpp": "ff56fee30f157cffb0c8ab65c4d0889197c6ae1074454d133459b36035922232",
    "pcwindis/pcwindis.cpp": "27f3e327ea66f99b61eae6e31f18e36415a2681dbe6b3149d1c1a921286c8a79",
}


class DiscDeviceTests(unittest.TestCase):
    def test_selectors(self):
        with self.assertRaises(ValueError):
            disc_device.generate("")
        # Cross-check the ABI against local SDK metadata when available.
        sdk = next((Path.home()/".cargo/registry/src").glob(
            "*/windows-sys-0.61.2/src/Windows/Win32/Media"), None)
        values = re.findall(r"constexpr DWORD ((?:MM|MCI|MCIERR)_\w+) = (\d+);", disc_device.MCI)
        self.assertEqual(len(values), 24)
        if sdk:
            declarations = (sdk/"mod.rs").read_text() + (sdk/"Multimedia/mod.rs").read_text()
            for name, number in values:
                self.assertRegex(declarations, rf"pub const {name}: [iu]32 = {number}[iu]32;")
            self.assertIn("fn mciSendCommandA(mciid : u32, umsg : u32, dwparam1 : usize, dwparam2 : usize) -> u32", declarations)
        with self.assertRaises(ValueError):
            disc_device.PORTS["pcwindis/pcwindis.h"][1]("")

    @unittest.skipUnless(CODE.is_dir() and shutil.which("c++"), "requires owner headers and multilib")
    def test_commands_and_dispatch(self):
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as temp:
            work = Path(temp)
            stage_headers(work)
            for path, (pin, transform) in {**disc_device.PORTS, **audio_reinit.PORTS,
                    "eventq7/dispatchable.h": audio_options.PORTS["eventq7/dispatchable.h"]}.items():
                if path in PINS:
                    continue
                raw = (CODE/path).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), pin)
                out = work/path
                out.unlink()
                out.write_text(transform(raw.decode()))
            self.assertEqual(set(PINS), set(disc_device.SOURCES))
            for path, pin in PINS.items():
                raw = (CODE/path).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), pin)
                if path == 'mmaudio/cd.cpp':
                    staged = disc_device._playback(raw.decode())
                    self.assertEqual(staged.replace('mm1::playback::sendCommand(', 'mciSendCommandA('), raw.decode())
                    (work/path).write_text(staged)
                else:
                    (work/path).write_bytes(raw)
            run = dict(cwd=temp, env=dict(os.environ, TMPDIR=temp), check=True, text=True, timeout=35)
            cmd = ["c++", "-std=c++17", "-m32", "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__",
                   "-include", "cstring", "-include", str(CODE / "arts_pch.h"), "-I" + temp,
                   "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                   "-I" + str(ENGINE_ROOT / "vendor/mem"), "-fsanitize=address,undefined", "-fno-sanitize-recover=all"]
            subprocess.run(cmd + ["-c", *PINS], **run)
            symbols = subprocess.run(["nm", "-C", "cd.o"], stdout=subprocess.PIPE, **run).stdout
            self.assertNotIn("mciSendCommandA", symbols)
            self.assertIn(" T CDMan::Init(", symbols)
            self.assertIn(" U RegisterMap(", symbols)
            subprocess.run(cmd + ["cd.o", "pcwindis.o", "-x", "c++", "-", "-o", "offline"], input=OFFLINE, **run)
            subprocess.run(["./offline"], **run)
            subprocess.run(cmd + ["-D_WIN32", "-c", *PINS], **run)
            symbols = subprocess.run(["nm","-C","cd.o"],stdout=subprocess.PIPE,**run).stdout
            self.assertIn(" U mciSendCommandA", symbols)
            subprocess.run(cmd + ["-D_WIN32","cd.o", "pcwindis.o", "-x", "c++", "-", "-o", "probe"], input=RECORDER, **run)
            subprocess.run(["./probe"], **run)

    @unittest.skipUnless(CODE.is_dir() and shutil.which("c++"), "requires owner headers and multilib")
    def test_cd_line(self):
        source = disc_device.generate((CODE / "game.asm").read_text())
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as temp:
            work = Path(temp)
            stage_headers(work)
            for path, (pin, transform) in {"mmaudio/mixer.h": audio_mix.PORTS["mmaudio/mixer.h"],
                    "eventq7/dispatchable.h": audio_options.PORTS["eventq7/dispatchable.h"]}.items():
                raw = (CODE/path).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), pin)
                out = work/path
                out.unlink()
                out.write_text(transform(raw.decode()))
            run = dict(cwd=temp, env=dict(os.environ, TMPDIR=temp), check=True, text=True, timeout=30)
            cmd = ["c++", "-std=c++17", "-m32", "-x", "c++", "-"]
            subprocess.run(cmd + ["-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__",
                           "-include", "cstring", "-include", str(CODE / "arts_pch.h"), "-I" + temp,
                           "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                           "-I" + str(ENGINE_ROOT / "vendor/mem"), "-c", "-o", "line.o"], input=source, **run)
            symbols = subprocess.run(["nm", "-C", "line.o"], stdout=subprocess.PIPE, **run).stdout
            for method in ("AssignMixerVolume", "GetMixerBalance", "AssignMixerBalance"):
                self.assertIn(" U MixerCTL::" + method, symbols)
            code = LINE + source.split('#include "mmaudio/mixer.h"', 1)[1] + LINE_TEST
            subprocess.run(cmd + ["-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-o", "line"],
                           input=code, **run)
            subprocess.run(["./line"], **run)


LINE = r"""
#include <cassert>
using f32 = float;
struct MixerCTL {
    f32 cd_balance_ {}, gain {}, pan {};
    void AssignCDVolume(f32);
    void AssignCDBalance(f32);
    f32 GetCDBalance();
    f32 GetCDVolume();
    void AssignMixerVolume(f32 n, unsigned line) { assert(line == 0x1005); gain = n; }
    void AssignMixerBalance(f32 n, unsigned line) { assert(line == 0x1005); pan = n; }
    f32 GetMixerBalance(unsigned line) { assert(line == 0x1005); return pan; }
};
"""

LINE_TEST = r"""
int main()
{
    MixerCTL mixer;
    for (int i = -128; i <= 128; ++i) {
        float pan = i / 64.0f;
        mixer.AssignCDBalance(pan);
        mixer.AssignCDVolume((pan + 2.0f) / 4);
        assert(mixer.GetCDBalance() == pan && mixer.gain == (pan + 2.0f) / 4);
        assert(mixer.cd_balance_ == (i < -64 ? -1.0f : i > 64 ? 1.0f : pan));
        assert(mixer.GetCDVolume() == 0.0f); // flt_61FEA0 in the pinned game data
    }
}
"""


OFFLINE = r"""
#include "mmaudio/cd.h"
#include "data7/printer.h"
#include <cassert>
static int diagnostics;
void Errorf(const char*, ...) { ++diagnostics; }
void Warningf(const char*, ...) { ++diagnostics; }
int main()
{
    CDMan player(nullptr);
    assert(player.Init(1)==MCIERR_DEVICE_NOT_INSTALLED);
    u8 track=99, minute=99, second=99, frame=99;
    assert(!player.GetPosition(&track,&minute,&second,&frame));
    assert(track==99 && minute==99 && second==99 && frame==99);
    assert(player.GetNumTracks()==-1 && diagnostics==1);
    assert(!player.PlayTrack(2,1) && !player.SeekTrack(2));
    assert(player.Stop()==MCIERR_INVALID_DEVICE_ID);
    assert(mm1::playback::sendCommand(5,MCI_STATUS,0,0)==MCIERR_UNSUPPORTED_FUNCTION);
    assert(player.Init(0)==MCIERR_DEVICE_NOT_INSTALLED);
}
"""


RECORDER = r"""
#include "mmaudio/cd.h"
#include "pcwindis/pcwindis.h"
#include "data7/printer.h"
#include <cassert>
#include <cstdlib>
#include <vector>
void Errorf(const char*, ...) { std::abort(); }
void Warningf(const char*, ...) { std::abort(); }
static std::vector<UINT> calls;
static UINT fail;
static DWORD from, to, flags;
static int handle;
static const auto window = reinterpret_cast<HWND>(&handle);
extern "C" MCIERROR ARTS_STDCALL mciSendCommandA(MCIDEVICEID device, UINT command, DWORD_PTR options, DWORD_PTR param)
{
    calls.push_back(command);
    assert(device == (command == MCI_OPEN ? 0u : 71u));
    if (command == fail)
        return 57;
    switch (command)
    {
    case MCI_OPEN: {
        auto& p = *reinterpret_cast<MCI_OPEN_PARMSA*>(param);
        assert(reinterpret_cast<usize>(p.lpstrDeviceType) == MCI_DEVTYPE_CD_AUDIO);
        assert(options == (MCI_WAIT | MCI_OPEN_TYPE | MCI_OPEN_TYPE_ID));
        p.wDeviceID = 71;
        break;
    }
    case MCI_STATUS: {
        auto& p = *reinterpret_cast<MCI_STATUS_PARMS*>(param);
        assert(options == MCI_STATUS_ITEM);
        assert(p.dwItem == MCI_STATUS_NUMBER_OF_TRACKS || p.dwItem == MCI_STATUS_POSITION);
        p.dwReturn = p.dwItem == MCI_STATUS_NUMBER_OF_TRACKS ? 12 : 0x42120203;
        break;
    }
    case MCI_SET:
        assert(options == MCI_SET_TIME_FORMAT);
        assert(reinterpret_cast<MCI_SET_PARMS*>(param)->dwTimeFormat == MCI_FORMAT_TMSF);
        break;
    case MCI_PLAY: {
        auto& p = *reinterpret_cast<MCI_PLAY_PARMS*>(param);
        assert(p.dwCallback == reinterpret_cast<usize>(window));
        from = p.dwFrom;
        to = p.dwTo;
        flags = options;
        break;
    }
    case MCI_SEEK:
        assert(reinterpret_cast<MCI_SEEK_PARMS*>(param)->dwTo == 9);
        assert(options == (MCI_NOTIFY | MCI_TO));
        break;
    case MCI_STOP:
    case MCI_CLOSE:
        assert(!param);
        break;
    default:
        std::abort();
    }
    return 0;
}
int main()
{
    static_assert(MCI_MAKE_TMSF(2, 11, 49, 67) == 0x43310b02);
    for (UINT error : {MCI_OPEN, MCI_STATUS, MCI_SET}) {
        fail = error;
        CDMan failed(window);
        assert(failed.Init(false) == 57);
        assert(!failed.PlayTrack(3, 1));
    }
    fail = 0;
    for (int iteration = 0; iteration < 32; ++iteration) {
        calls.clear();
        {
            CDMan player(window);
            assert(!player.Init(false));
            assert(calls == std::vector<UINT>({MCI_OPEN, MCI_STATUS, MCI_SET}));
            assert(player.GetNumTracks() == 12);
            assert(player.PlayTrack(3, 1, 2, 3, 1));
            assert(from == 0x03020103 && to == 4 && flags == (MCI_NOTIFY | MCI_FROM | MCI_TO));
            auto count = calls.size();
            assert(!player.PlayTrack(3, 0) && calls.size() == count);
            SDLWindowProc(window, MM_MCINOTIFY, MCI_NOTIFY_SUCCESSFUL, 72);
            SDLWindowProc(window, MM_MCINOTIFY, 0, 71);
            assert(calls.size() == count);
            SDLWindowProc(window, MM_MCINOTIFY, MCI_NOTIFY_SUCCESSFUL, 71);
            assert(calls.size() == count + 1 && calls.back() == MCI_PLAY && from == 3);
            assert(!player.Stop());
            u8 t, m, s, f;
            assert(player.GetPosition(&t, &m, &s, &f) && t == 3 && m == 2 && s == 18 && f == 66);
            assert(player.ResumePlay() && from == 0x42120203);
            assert(player.PlayTrack(12, 1) && from == 12 && !(flags & MCI_TO));
            assert(!player.SeekTrack(9));
            fail = MCI_PLAY;
            assert(!player.PlayTrack(5, 1));
            fail = 0;
        }
        assert(calls.back() == MCI_CLOSE);
        const auto count = calls.size();
        SDLWindowProc(window, MM_MCINOTIFY, MCI_NOTIFY_SUCCESSFUL, 71);
        assert(calls.size() == count);
    }
}
"""


if __name__ == "__main__":
    unittest.main()
