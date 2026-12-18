"""Open1560 AudManager teardown and restart around delegated backend calls."""

from hashlib import sha256

if __package__:
    from .disc_device import MCI
else:
    from disc_device import MCI


def _playback_fields(text: str) -> str:
    # Keep the supplied methods and the exact 32-bit WinMM parameter records.
    for before, after in (
        ("#include <mciapi.h>", MCI),
        ("    b16 is_playing_ {};", "    friend class AudManager;\n    i16 is_playing_ {};"),
        ("    b16 is_opened_ {};", "    i16 is_opened_ {};"),
    ):
        if text.count(before) != 1:
            raise ValueError("Unexpected playback state declaration")
        text = text.replace(before, after)
    return text


PORTS = {
    "mmaudio/cd.h": ("0066357862c52625858294829dd79847e57b986b28cf10786a25a9267292bce0", _playback_fields),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected audio reinitialization assembly")
    return SOURCE


SOURCE = r"""
#include "mmaudio/manager.h"
#include "mmaudio/dsglobal.h"
#include "mmaudio/cd.h"
#include "mmaudio/dupbufcreator.h"
#include "mmaudio/audstream.h"
#include "mmaudio/sound.h"
#include "mmaudio/soundobj.h"

static_assert(sizeof(CDMan) == 0x30);

// game.asm 289400-289561. The manager retains sound and stream slots,
// dropping their backend resources before DSGlobal shuts down.
void AudManager::DeallocateDSound(i16 effects, i16 music)
{
    static_assert(offsetof(CDMan, is_playing_) == 8 && offsetof(CDMan, play_mode_) == 0x14);
    delete DUPBUFCREATORPTR;
    DUPBUFCREATORPTR = nullptr;
    if (!effects && !music)
        return;

    if (effects)
    {
        delete Listener;
        Listener = nullptr;
        const i32 sounds = MaxSounds, streams = MaxStreams, channels = NumChannels;
        for (i32 i = 0; Sounds && i < sounds; ++i)
            if (Sounds[i])
                Sounds[i]->DeallocateSoundObjs();
        for (i32 i = 0; Streams && i < streams; ++i)
            if (Streams[i])
                Streams[i]->DeallocateStreamObjs();
        for (i32 i = 0; Channels && i < channels; ++i)
            Channels[i] = nullptr;
    }
    if (!DSGlobalPtr)
        return;
    if (auto* player = DSGlobalPtr->CDManager)
    {
        GetCDPosition(&CDTrack, &CDMinute, &CDSecond, &CDFrame);
        CDIsPlayer = player->is_playing_;
        CDPlayMode = static_cast<i8>(player->play_mode_);
    }
    DSGlobalPtr->DeInit(effects, music);
}

// game.asm 289564-289723. Resume only when the manager was not already
// loaded before this initialization. Playback remains an external call.
void AudManager::ReallocateDSound(char* device, i16 effects, i16 music)
{
    if (!HasDSound || !DSGlobalPtr)
        return;
    const i32 sounds = MaxSounds, streams = MaxStreams;
    if (effects && !DUPBUFCREATORPTR)
        DUPBUFCREATORPTR = new DupBuffCreator();
    const bool wasLoaded = DSGlobalPtr->CdManagerLoaded != 0;
    auto flags = static_cast<u32>(AudFlags);
    HasDSound = DSGlobalPtr->Init(SampleRate, static_cast<u8>(SteroOn), &flags, device, effects, music);
    AudFlags = static_cast<i32>(flags);
    if (effects && HasDSound)
    {
        for (i32 i = 0; Sounds && i < sounds; ++i)
            if (Sounds[i])
                Sounds[i]->ReallocateSoundObjs();
        for (i32 i = 0; Streams && i < streams; ++i)
            if (Streams[i])
                Streams[i]->ReallocateStreamObjs();
        if (DSGlobalPtr->EAXEnabled() && !Listener)
            CreateListenerSoundObj();
    }
    if (music && DSGlobalPtr->CDManager && CDTrack && CDIsPlayer && !wasLoaded)
    {
        DSGlobalPtr->CDManager->play_mode_ = static_cast<u8>(CDPlayMode);
        PlayCDTrack(CDTrack, CDMinute, CDSecond, CDFrame, 1);
    }
}
"""
