"""Physical WinMM MixerCTL operations from the supplied Open1560 procedures."""

from hashlib import sha256


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unsupported Open1560 native mixer assembly")
    return _NATIVE


_NATIVE = r"""
#if defined(_WIN32) && !defined(__EMSCRIPTEN__)
#include "core/minwin.h"
#include <mmsystem.h>
#include "data7/printer.h"
#include "mmaudio/mixer.h"
#include <cstddef>
#include <limits>
#include <memory>
#include <new>

namespace {
struct NativeMixerLine final
{
    using Level = MIXERCONTROLDETAILS_UNSIGNED;
    HMIXER handle {};
    bool opened {};
    bool lineFailed {};
    DWORD maximum {};
    MIXERCONTROLDETAILS details {};
    std::unique_ptr<Level[]> levels;

    ~NativeMixerLine()
    {
        if (opened)
            mixerClose(handle);
    }

    HMIXEROBJ object() const { return reinterpret_cast<HMIXEROBJ>(handle); }

    MMRESULT read(UINT device, DWORD component)
    {
        MIXERCAPSA caps {};
        MMRESULT status = mixerGetDevCapsA(device, &caps, sizeof(caps));
        if (status)
            return status;
        status = mixerOpen(&handle, device, 0, 0, 0);
        if (status)
            return status;
        opened = true;

        MIXERLINEA line {};
        line.cbStruct = sizeof(line);
        line.dwComponentType = component;
        status = mixerGetLineInfoA(object(), &line, MIXER_GETLINEINFOF_COMPONENTTYPE);
        lineFailed = status != 0;
        if (lineFailed)
            return status;

        MIXERCONTROLA control {};
        control.cbStruct = sizeof(control);
        MIXERLINECONTROLSA request {};
        request.cbStruct = sizeof(request);
        request.dwLineID = line.dwLineID;
        request.dwControlType = MIXERCONTROL_CONTROLTYPE_VOLUME;
        request.cControls = 1;
        request.cbmxctrl = sizeof(control);
        request.pamxctrl = &control;
        status = mixerGetLineControlsA(object(), &request, MIXER_GETLINECONTROLSF_ONEBYTYPE);
        if (status)
            return status;
        maximum = control.Bounds.dwMaximum;

        // The supplied paDetails patch reserves two extra DWORDs. Keep both
        // stereo slots valid even if the driver only fills a mono channel.
        const std::size_t channels = line.cChannels;
        if (channels > std::numeric_limits<std::ptrdiff_t>::max() / sizeof(Level) - 2)
            return MMSYSERR_NOMEM;
        levels.reset(new (std::nothrow) Level[channels + 2] {});
        if (!levels)
            return MMSYSERR_NOMEM;
        details.cbStruct = sizeof(details);
        details.dwControlID = control.dwControlID;
        details.cChannels = line.cChannels;
        details.cMultipleItems = 0;
        details.cbDetails = sizeof(Level);
        details.paDetails = levels.get();
        return mixerGetControlDetailsA(object(), &details, MIXER_GETCONTROLDETAILSF_VALUE);
    }

    MMRESULT write()
    {
        return mixerSetControlDetails(object(), &details, MIXER_SETCONTROLDETAILSF_VALUE);
    }
};

// Retain the x87 single-precision stores before the original __ftol calls.
// The low DWORD is kept even for negative or over-range channel levels.
f32 mixerSingle(long double value)
{
    const volatile f32 stored = static_cast<f32>(value);
    return stored;
}

DWORD mixerLevel(long double value)
{
    if (!(value >= -0x1p63L && value < 0x1p63L))
        return 0;
    return static_cast<DWORD>(static_cast<long long>(value));
}
} // namespace

u32 MixerCTL::AssignMixerVolume(f32 value, ulong component)
{
    if (!mixerGetNumDevs())
        return MMSYSERR_NODRIVER;

    NativeMixerLine line;
    MMRESULT status = line.read(device_id_, component);
    if (!status)
    {
        const f32 balance = component == MIXERLINE_COMPONENTTYPE_SRC_COMPACTDISC ? cd_balance_ : wave_balance_;
        const f32 maximum = mixerSingle(line.maximum);
        long double left = value;
        f32 right = value;
        if (balance > 0)
            left = (1.0L - balance) * value;
        else if (balance < 0)
            right = mixerSingle((1.0L + balance) * value);
        line.levels[1].dwValue = mixerLevel(static_cast<long double>(right) * maximum);
        line.levels[0].dwValue = mixerLevel(left * maximum);
        status = line.write();
    }
    if (status)
        Errorf("%s", GetErrorMessage(status));
    return status;
}

u32 MixerCTL::AssignMixerBalance(f32 value, ulong component)
{
    if (!mixerGetNumDevs())
        return MMSYSERR_NODRIVER;

    MMRESULT status;
    {
        NativeMixerLine line;
        // A missing CD line cannot be addressed as line zero.
        status = line.read(device_id_, component);
        if (status)
        {
            Errorf("%s", GetErrorMessage(status));
            return status;
        }

        const long double maximum = line.maximum;
        const long double first = maximum ? line.levels[0].dwValue / maximum : 0;
        const long double second = maximum ? line.levels[1].dwValue / maximum : 0;
        const f32 peak = mixerSingle(first > second ? first : second);
        long double left = peak, right = peak;
        if (value > 0)
            left = (1.0L - value) * peak;
        else if (value < 0)
            right = (1.0L + value) * peak;
        else
        {
            // The center branch retains the right accumulator at full precision.
            const f32 rounded = mixerSingle(first);
            left = right = rounded < second ? second : rounded;
        }
        line.levels[1].dwValue = mixerLevel(right * maximum);
        line.levels[0].dwValue = mixerLevel(mixerSingle(left * maximum));
        status = line.write();
        if (status)
            Errorf("%s", GetErrorMessage(status));
    }
    // Cache after closing on both success and write error, never on read error.
    (component == MIXERLINE_COMPONENTTYPE_SRC_COMPACTDISC ? cd_balance_ : wave_balance_) = value;
    return status;
}

f32 MixerCTL::GetMixerBalance(ulong component)
{
    if (!mixerGetNumDevs())
        return static_cast<f32>(MMSYSERR_NODRIVER);

    f32 left, right;
    {
        NativeMixerLine line;
        const MMRESULT status = line.read(device_id_, component);
        if (line.lineFailed)
        {
            Errorf("MixerCTL::GetMixerBalance: mixerGetLineInfo returned %d", static_cast<int>(status));
            return 0.0f;
        }
        if (status)
        {
            Errorf("%s", GetErrorMessage(status));
            return static_cast<f32>(status);
        }
        const long double maximum = line.maximum;
        if (!maximum)
            return 0.0f;
        left = mixerSingle(line.levels[0].dwValue / maximum);
        right = mixerSingle(line.levels[1].dwValue / maximum);
    }
    if (left > right)
        return mixerSingle(static_cast<long double>(right) / left - 1.0L);
    if (left < right)
        return mixerSingle(1.0L - static_cast<long double>(left) / right);
    return 0.0f;
}
#endif
"""
