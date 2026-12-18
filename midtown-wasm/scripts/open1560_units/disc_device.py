"""Route the supplied CD audio commands to an actual WinMM host, when present.

The playback transport is separate from the game's original media check.
"""

from hashlib import sha256
import re
import struct

SOURCES = ("mmaudio/cd.cpp", "pcwindis/pcwindis.cpp")


def _event_types(source):
    old = '#include "core/minwin.h"'
    if source.count(old) != 1:
        raise ValueError("Unexpected Open1560 window dispatcher")
    return source.replace(old, '#include "eventq7/dispatchable.h"')


def _playback(source):
    # Only the 11 command dispatch sites in the audio player move. The
    # original media policy and its owner-supplied file name are untouched.
    if source.count("mciSendCommandA(") != 11:
        raise ValueError("Unexpected Open1560 audio player")
    return source.replace("mciSendCommandA(", "mm1::playback::sendCommand(")


PORTS = {
    "mmaudio/cd.cpp": ("ff56fee30f157cffb0c8ab65c4d0889197c6ae1074454d133459b36035922232", _playback),
    "pcwindis/pcwindis.h": ("3d328b51840035bdee07eb7046291acde71647096ea4e4a751179624b4796c83", _event_types),
}


def generate(assembly):
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected mixer assembly")
    for method, count in (("AssignCDBalance", 30), ("AssignCDVolume", 8),
                          ("GetCDBalance", 3), ("GetCDVolume", 2)):
        body = re.search(rf"^(\?{method}@MixerCTL@@\S+) PROC PUBLIC\n(.*?)^\1 ENDP$", assembly, re.M | re.S)
        if not body or len(body[2].splitlines()) != count:
            raise ValueError("Unexpected CD mixer routine " + method)
    # This particular build loads the CD level from the shared float table,
    # unlike GetCDBalance which reads its mixer line. Keep the source value.
    direct = re.fullmatch(r"    fld dword ptr \[(flt_\w+)\]\n    retn\n", body[2])
    if not direct:
        raise ValueError("Unexpected source CD volume getter")
    def scalar(match):
        token = re.search(rf"^{match[1]} dd 0([0-9A-F]{{8}})r$", assembly, re.M)
        if not token:
            raise ValueError("Missing source CD mixer scalar")
        return repr(struct.unpack(">f", bytes.fromhex(token[1]))[0]) + "f"
    return re.sub(r"\$(flt_\w+)", scalar, MIXER.replace("$volume", "$" + direct[1]))


MIXER = r"""
#include "mmaudio/mixer.h"

// The WinMM CD line is separate from browser wave output. The original
// AssignMixer* entry points require the physical mixer backend.
void MixerCTL::AssignCDBalance(f32 value)
{
    cd_balance_ = !(value > $flt_61FEA8) ? $flt_61FEA8 : value >= $flt_61FEA4 ? $flt_61FEA4 : value;
    AssignMixerBalance(value, 0x1005);
}

void MixerCTL::AssignCDVolume(f32 value)
{
    AssignMixerVolume(value, 0x1005);
}

f32 MixerCTL::GetCDBalance()
{
    return GetMixerBalance(0x1005);
}

// game.asm 297232-297235 reads a literal scalar in the supplied build.
f32 MixerCTL::GetCDVolume()
{
    return $volume;
}
"""


# 32-bit parameter records and selectors from the Windows SDK, cross-checked
# against the local windows-sys 0.61.2 Win32.Media.Multimedia declarations.
MCI = r"""
using MCIERROR = u32;
using MCIDEVICEID = u32;
using DWORD = u32;
using DWORD_PTR = usize;
using LPCSTR = const char*;

struct MCI_OPEN_PARMSA
{
    DWORD_PTR dwCallback;
    MCIDEVICEID wDeviceID;
    LPCSTR lpstrDeviceType, lpstrElementName, lpstrAlias;
};
struct MCI_STATUS_PARMS
{
    DWORD_PTR dwCallback, dwReturn;
    DWORD dwItem, dwTrack;
};
struct MCI_PLAY_PARMS
{
    DWORD_PTR dwCallback;
    DWORD dwFrom, dwTo;
};
struct MCI_SET_PARMS
{
    DWORD_PTR dwCallback;
    DWORD dwTimeFormat, dwAudio;
};
struct MCI_SEEK_PARMS
{
    DWORD_PTR dwCallback;
    DWORD dwTo;
};
static_assert(sizeof(MCI_OPEN_PARMSA) == 20 && sizeof(MCI_STATUS_PARMS) == 16);
static_assert(sizeof(MCI_PLAY_PARMS) == 12 && sizeof(MCI_SET_PARMS) == 12 && sizeof(MCI_SEEK_PARMS) == 8);

constexpr DWORD ERROR_SUCCESS = 0;
constexpr DWORD MM_MCINOTIFY = 953;
constexpr DWORD MCI_CLOSE = 2052;
constexpr DWORD MCI_DEVTYPE_CD_AUDIO = 516;
constexpr DWORD MCI_FORMAT_TMSF = 10;
constexpr DWORD MCI_FROM = 4;
constexpr DWORD MCI_NOTIFY = 1;
constexpr DWORD MCI_NOTIFY_SUCCESSFUL = 1;
constexpr DWORD MCI_OPEN = 2051;
constexpr DWORD MCI_OPEN_TYPE = 8192;
constexpr DWORD MCI_OPEN_TYPE_ID = 4096;
constexpr DWORD MCI_PLAY = 2054;
constexpr DWORD MCI_SEEK = 2055;
constexpr DWORD MCI_SET = 2061;
constexpr DWORD MCI_SET_TIME_FORMAT = 1024;
constexpr DWORD MCI_STATUS = 2068;
constexpr DWORD MCI_STATUS_ITEM = 256;
constexpr DWORD MCI_STATUS_NUMBER_OF_TRACKS = 3;
constexpr DWORD MCI_STATUS_POSITION = 2;
constexpr DWORD MCI_STOP = 2056;
constexpr DWORD MCI_TO = 8;
constexpr DWORD MCI_WAIT = 2;

constexpr DWORD MCI_MAKE_TMSF(u8 track, u8 minutes, u8 seconds, u8 frames)
{
    return track | (DWORD(minutes) << 8) | (DWORD(seconds) << 16) | (DWORD(frames) << 24);
}
constexpr u8 MCI_TMSF_TRACK(DWORD t) { return static_cast<u8>(t); }
constexpr u8 MCI_TMSF_MINUTE(DWORD t) { return static_cast<u8>(t >> 8); }
constexpr u8 MCI_TMSF_SECOND(DWORD t) { return static_cast<u8>(t >> 16); }
constexpr u8 MCI_TMSF_FRAME(DWORD t) { return static_cast<u8>(t >> 24); }

constexpr DWORD MCIERR_DEVICE_NOT_INSTALLED = 306;
constexpr DWORD MCIERR_INVALID_DEVICE_ID = 257;
constexpr DWORD MCIERR_UNSUPPORTED_FUNCTION = 274;

#if defined(_WIN32) && !defined(__EMSCRIPTEN__)
extern "C" MCIERROR ARTS_STDCALL mciSendCommandA(MCIDEVICEID, UINT, DWORD_PTR, DWORD_PTR);
#endif

namespace mm1::playback {
// Only Windows MCI can acquire the player and report real track and
// position data. Web Audio is a wave output, not a CD drive.
inline MCIERROR sendCommand(MCIDEVICEID device, UINT command, DWORD_PTR flags, DWORD_PTR parameters)
{
#if defined(_WIN32) && !defined(__EMSCRIPTEN__)
    return ::mciSendCommandA(device, command, flags, parameters);
#else
    (void)flags;
    (void)parameters;
    if (command == MCI_OPEN)
        return MCIERR_DEVICE_NOT_INSTALLED;
    return device ? MCIERR_UNSUPPORTED_FUNCTION : MCIERR_INVALID_DEVICE_ID;
#endif
}
}
"""
