"""Original Open1560 audio lifecycle using the browser's default wave output.

All optical-device entry points remain the original external dependencies.
"""

from hashlib import sha256
import re


def generate(assembly: str) -> str:
    if sha256(assembly.encode("utf-8")).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected audio device source")
    for symbol, length in (("??1DSGlobal", 94), ("?Init@DSGlobal", 186), ("?DeInit@DSGlobal", 124),
                           ("?Init3DListener@DSGlobal", 71), ("?EnumDSDevices@DSGlobal", 5),
                           ("?DeallocateCityADF@DSGlobal", 13)):
        proc = re.search(rf"^({re.escape(symbol)}@@\S+) PROC PUBLIC\n(.*?)^\1 ENDP$", assembly, re.M | re.S)
        if not proc or len(proc[2].splitlines()) != length:
            raise ValueError("Unexpected DSGlobal procedure " + symbol)
    return SOURCE


SOURCE = r"""
#include "mmaudio/dsglobal.h"
#include "mmaudio/cd.h"
#include "mmaudio/mixer.h"
#include "web_audio.h"
#include "web_spatial.h"
#include <new>

extern HWND__* hwndMain;

// A single AudioContext follows the browser's default output device.
// The label is stable across restarts. The options UI borrows this text.
namespace {
char systemOutput[] = "Default Web Audio";
constexpr u32 hardwareReverb = 0x80u | 0x100u;
}

void DSGlobal::ClearDSDeviceList()
{
    delete[] DevicesArray;
    delete DevicesList;
    DevicesArray = nullptr;
    SelectedDevice = DevicesList = nullptr;
    NumDevices = 0;
}

i32 DSGlobal::EnumDSDevices()
{
    ClearDSDeviceList();
    if (!mm1::audio::ready())
        return -1;
    DevicesList = new DSDeviceDesc {};
    DevicesList->pszDeviceDesc = systemOutput;
    DevicesArray = new DSDeviceDesc*[1] {DevicesList};
    NumDevices = 1;
    return 0;
}

b32 DSGlobal::InitPrimarySoundBuffer(ulong rate, u8 stereo, char* device)
{
    // The PCM rate belongs to the source. The context resamples for the
    // native device, including both of the engine's 11025/22050 Hz rates.
    if (!DevicesList || rate < 8000 || rate > 96000 || !mm1::audio::setStereo(stereo != 0))
        return false;
    if (device && *device && std::strcmp(device, systemOutput))
        Warningf("Audio output '%s' unavailable, using %s", device, systemOutput);
    SelectedDevice = DevicesList;
    Flags = 3; // The backend supports stereo and 16-bit samples.
    return true;
}

i32 DSGlobal::Init3DListener(f32 x, f32 y, f32 z, f32 doppler, f32 rolloff)
{
    if (!HasDSBuffer || !mm1::audio::ready())
        return 0;
    auto* listener = reinterpret_cast<IDirectSound3DListener*>(field_18);
    if (!listener)
        listener = mm1::createListener();
    if (!listener)
        return 0;
    constexpr u32 deferred = 1;
    const auto& commands = *listener->methods;
    if (commands.SetPosition(listener, x, y, z, deferred) ||
        commands.SetDopplerFactor(listener, doppler, deferred) ||
        commands.SetRolloffFactor(listener, rolloff, deferred) ||
        commands.CommitDeferredSettings(listener))
    {
        mm1::releaseListener(listener);
        field_18 = 0;
        return 0;
    }
    field_18 = reinterpret_cast<i32>(listener);
    return 1;
}

i32 DSGlobal::Init(ulong rate, u8 stereo, u32* flags, char* device, i16 effects, i16 music)
{
    Window = hwndMain;
    if (!Mixer)
        Mixer = new MixerCTL(nullptr);
    // Preserve the manager's original delegated optical lifecycle. This
    // driver provides neither a CD device nor a media-check implementation.
    if (music && !CdManagerLoaded)
    {
        CDManager = new CDMan(Window);
        CDManager->Init(0);
        CdManagerLoaded = 1;
    }
    if (!effects)
        return 1;
    if (!flags)
        return 0;
    if (field_98 && HasDSBuffer && mm1::audio::ready())
    {
        *flags = AudFlags;
        return 1;
    }
    if (!mm1::audio::open() || Mixer->Init() != 0 || EnumDSDevices() != 0 ||
        !InitPrimarySoundBuffer(rate, stereo, device))
    {
        DeInit(1, 0);
        return 0;
    }
    HasDSBuffer = field_98 = 1;
    // Web Audio has a spatial listener, but no driver-specific EAX extension.
    *flags &= ~hardwareReverb;
    AudFlags = *flags;
    if (*flags && !Init3DListener(0, 0, 0, 1, (*flags & 0x10u) ? 1 : 0))
    {
        *flags = 0;
        AudFlags = 0;
    }
    return HasDSBuffer;
}

void DSGlobal::DeInit(i16 effects, i16 music)
{
    if (music)
    {
        delete CDManager;
        CDManager = nullptr;
        CdManagerLoaded = 0;
    }
    if (effects)
    {
        if (field_18)
            mm1::releaseListener(reinterpret_cast<IDirectSound3DListener*>(field_18));
        field_18 = 0;
        ClearDSDeviceList();
        mm1::audio::close();
        HasDSBuffer = field_98 = 0;
        Flags = AudFlags = 0;
    }
}

void DSGlobal::DeallocateCityADF()
{
    if (field_B4)
    {
        ::operator delete(reinterpret_cast<void*>(field_B4));
        field_B4 = 0;
    }
}

DSGlobal::~DSGlobal()
{
    DeInit(1, 1);
    delete Mixer;
    Mixer = nullptr;
    DeallocateUIADF();
    DeallocateCityADF();
    if (DSGlobalPtr == this)
        DSGlobalPtr = nullptr;
}
"""
