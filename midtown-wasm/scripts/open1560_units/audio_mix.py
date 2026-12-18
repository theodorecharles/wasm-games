"""Open1560 wave master controls for the browser's default output and records cue."""

from hashlib import sha256


SOURCES = ("mmaudio/mixer.cpp",)


def _layout(source):
    # Retain the original 32-bit layout. Use one of the mixer's initial
    # unity gains to remember the wave level across output restarts.
    field = "f32 field_8 {1.0f};"
    if source.count(field) != 1:
        raise ValueError("Unsupported Open1560 mixer layout")
    return source.replace(field, "f32 wave_volume_ {1.0f};")


def _mixer(source):
    # Replace the WinMM device lookup and window registration. Keep the
    # supplied RefreshAll and Dispatchable virtual method verbatim.
    markers = ('#include "manager.h"', 'void MixerCTL::RefreshAll(',
               'static bool GetWaveDeviceIDFromName(', 'LRESULT MixerCTL::WindowProc(')
    if any(source.count(marker) != 1 for marker in markers):
        raise ValueError("Unsupported Open1560 mixer source")
    start, refresh, lookup, window = map(source.index, markers)
    return source[:start] + MASTER + source[refresh:lookup] + source[window:]


PORTS = {
    "mmaudio/mixer.h": ("a90e5073bf3e313504e4e9613d77a298b57a91d8f98ac245cd57e3f57cb95bcc", _layout),
    "mmaudio/mixer.cpp": ("b0ab96b13bf409975b1e479f8f044dc11d66abf2e8f5446c76852a1662387ac0", _mixer),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unsupported Open1560 wave mixer assembly")
    return MANAGERS


MASTER = r"""#include "web_audio.h"

#include <algorithm>
#include <cmath>

namespace {
int waveLevel(f32 gain)
{
    // The browser bridge takes signed hundredths of a dB. At the
    // DirectSound floor the channel is muted, including an exact zero.
    if (gain <= 0.00001f)
        return -10000;
    return static_cast<int>(std::lround(2000.0 * std::log10(static_cast<double>(gain))));
}

int wavePan(f32 balance)
{
    // AssignMixerBalance leaves the louder channel alone and scales the
    // opposite one by 1 - abs(balance). Positive values favor the right.
    const int level = waveLevel(1.0f - std::abs(balance));
    return balance < 0.0f ? level : -level;
}
} // namespace

MixerCTL::MixerCTL(HWND window)
    : window_(window)
{}

MixerCTL::~MixerCTL() = default;

void MixerCTL::SetDeviceNum(u32 device)
{
    // The only browser output is the default. This also handles old
    // preferences that name a device no longer available.
    device_id_ = 0;
    Displayf("Using Mixer 'Default Web Audio' (0) for Device %u", device);
}

ulong MixerCTL::Init()
{
    field_24 = -1;
    device_id_ = 0;
    if (!mm1::audio::ready())
        return 1;
    // DSGlobal owns the output lifetime and calls Init again on reopen.
    const bool volume = mm1::audio::setMasterVolume(waveLevel(wave_volume_));
    const bool balance = mm1::audio::setMasterPan(wavePan(wave_balance_));
    return volume && balance ? 0 : 1;
}

void MixerCTL::AssignWaveVolume(f32 volume)
{
    if (!std::isfinite(volume))
        return;
    wave_volume_ = std::clamp(volume, 0.0f, 1.0f);
    if (mm1::audio::ready() && !mm1::audio::setMasterVolume(waveLevel(wave_volume_)))
        Errorf("Failed to set Web Audio wave volume");
}

void MixerCTL::AssignWaveBalance(f32 balance)
{
    if (!std::isfinite(balance))
        return;
    wave_balance_ = std::clamp(balance, -1.0f, 1.0f);
    if (mm1::audio::ready() && !mm1::audio::setMasterPan(wavePan(wave_balance_)))
        Errorf("Failed to set Web Audio wave balance");
}

f32 MixerCTL::GetWaveVolume() { return wave_volume_; }
f32 MixerCTL::GetWaveBalance() { return wave_balance_; }

#if !defined(_WIN32) || defined(__EMSCRIPTEN__)
namespace {
// The original mixer API returns MMRESULT codes. Only the wave line has
// a matching browser output. A physical CD input must never change it.
constexpr ulong waveLine = 0x1008, opticalLine = 0x1005;
constexpr u32 writeFailed = 1, noDriver = 6, unsupported = 8, invalidParameter = 11;

u32 waveLineStatus(f32 value, ulong component)
{
    if (!std::isfinite(value))
        return invalidParameter;
    if (component == opticalLine)
        return noDriver;
    if (component != waveLine)
        return unsupported;
    return mm1::audio::ready() ? 0 : noDriver;
}
}

u32 MixerCTL::AssignMixerVolume(f32 value, ulong component)
{
    if (const auto failure = waveLineStatus(value, component))
        return failure;
    value = std::clamp(value, 0.0f, 1.0f);
    if (!mm1::audio::setMasterVolume(waveLevel(value)))
        return writeFailed;
    wave_volume_ = value;
    return 0;
}

u32 MixerCTL::AssignMixerBalance(f32 value, ulong component)
{
    if (const auto failure = waveLineStatus(value, component))
        return failure;
    value = std::clamp(value, -1.0f, 1.0f);
    if (!mm1::audio::setMasterPan(wavePan(value)))
        return writeFailed;
    wave_balance_ = value;
    return 0;
}

f32 MixerCTL::GetMixerBalance(ulong component)
{
    // This legacy getter also carries MMRESULT values as floats.
    if (const auto failure = waveLineStatus(0, component))
        return static_cast<f32>(failure);
    return wave_balance_;
}
#endif

"""


MANAGERS = r"""// Generated from the pinned Open1560 manager routines.
#include "mmaudio/manager.h"
#include "mmaudio/mixer.h"
#include "mmaudio/sound.h"
#include "mmwidget/manager.h"

void AudManager::AssignWaveVolume(f32 volume)
{
    if (auto* mixer = GetMixerPtr())
        mixer->AssignWaveVolume(volume);
}

void AudManager::AssignWaveBalance(f32 balance)
{
    if (auto* mixer = GetMixerPtr())
        mixer->AssignWaveBalance(balance);
}

void MenuManager::PlayRecordsSound()
{
    if (!ui_sounds_)
        return;
    ui_sounds_->ActiveSound = 6;
    ui_sounds_->PlayOnce(-1.0f, -1.0f);
}
"""
