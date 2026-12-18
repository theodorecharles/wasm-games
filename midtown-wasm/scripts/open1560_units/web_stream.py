"""Browser voice-over playback for the pinned Open1560 StreamObj."""
from hashlib import sha256


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Web Audio stream assembly")
    return _SOURCE


_SOURCE = r'''
#include "mmaudio/manager.h"
#include "mmaudio/streamobj.h"
#include "stream/stream.h"
#include "stream/fsystem.h"
#include "web_sound_buffer.h"
#include "web_wave.h"
#include <algorithm>
#include <cstring>
#include <memory>
#include <new>

namespace {
// game.asm 307577-307809, 488941-488983. Voice comments have their own
// directory, distinct from the effects loaded by SoundObj.
Ptr<Stream> openVoiceClip(const char* name)
{
    const auto* manager = AudMgr();
    if (!manager || !name || !*name || std::strpbrk(name, "/\\:")) return nullptr;
    const i32 rate = manager->SampleRate;
    if (rate != 11025 && rate != 22050) return nullptr;
    const auto length = std::strlen(name);
    char file[80];
    if (length >= sizeof(file)) return nullptr;
    std::memcpy(file, name, length + 1);
    bool low = rate == 11025;
    const char* suffix = length >= 4 ? file + length - 4 : nullptr;
    const bool tagged = suffix && suffix[0] == '.' && (suffix[3] == 'k' || suffix[3] == 'K') &&
        suffix[1] == suffix[2] && (suffix[1] == '1' || suffix[1] == '2' || suffix[1] == '4');
    if (tagged)
    {
        if (length == 4) return nullptr;
        if (suffix[1] != '4') low = suffix[1] == '1';
    }
    else
    {
        if (length + 4 >= sizeof(file)) return nullptr;
        std::memcpy(file + length, low ? ".11k" : ".22k", 5);
    }
    return OpenFile(file, low ? "aud\\aud11\\vcaud" : "aud\\aud22\\vcaud", ".wav", 0, nullptr);
}

void releaseVoice(IDirectSoundBuffer*& voice)
{
    if (!voice) return;
    voice->methods->Stop(voice);
    mm1::releaseSoundBuffer(voice);
    voice = nullptr;
}

f32 voiceRange(f32 value, f32 low, f32 high)
{
    return value > low ? std::min(value, high) : low;
}

i32 voiceGain(f32 volume)
{
    return i32(double(voiceRange(volume, 0, 1)) * 10000.0 - 10000.0);
}

i32 voicePan(f32 pan)
{
    return i32(double(voiceRange(pan, -1, 1)) * 10000.0);
}

u32 voiceRate(u32 sampleRate, f32 multiplier)
{
    const double hz = double(sampleRate) * multiplier;
    return hz > 100.0 ? u32(std::min(hz, 100000.0)) : 100u;
}
}

// game.asm 307332-307458. The browser owns the asynchronous source, so
// there are no Win32 event handles or threads to signal or join.
StreamObj::~StreamObj()
{
    releaseVoice(Buffer);
    delete File;
    if (Info) delete[] Info->Format;
    delete Info;
    delete[] Loops;
}

// game.asm 307461-307575. Upload the complete PCM cue once. Web Audio
// supplies the end of the voice instead of a looping refill buffer.
IDirectSoundBuffer* StreamObj::DSLoadSoundBuffer(const char* name, ulong flags)
{
    Initialized = Playing = 0;
    releaseVoice(Buffer);
    delete File;
    File = nullptr;
    auto stream = openVoiceClip(name);
    if (!Info || !stream) return nullptr;
    const i32 size = stream->Size();
    // Bound transient memory per resident voice-over cue before allocating.
    if (size < 12 || size > 16 * 1024 * 1024) return nullptr;
    std::unique_ptr<u8[]> input(new (std::nothrow) u8[size]);
    if (!input || stream->Read(input.get(), size) != size) return nullptr;
    mm1::WaveView wave;
    if (!mm1::parseWave(input.get(), size, wave)) return nullptr;
    if (!Info->Format) Info->Format = new (std::nothrow) u8[sizeof(wave.format)];
    if (!Info->Format) return nullptr;
    Buffer = mm1::createSoundBuffer(wave.format, wave.samples, wave.bytes, flags);
    if (!Buffer) return nullptr;
    Info->Size = sizeof(BufferInfo);
    Info->Flags = Flags = flags;
    Info->Bytes = DataBytes = wave.bytes;
    DataOffset = wave.offset;
    std::memcpy(Info->Format, wave.format, sizeof(wave.format));
    SampleRate = mm1::soundBufferSampleRate(Buffer);
    File = stream.release();
    std::memmove(Name, name, std::strlen(name) + 1);
    return Buffer;
}

// game.asm 308698-308978. Verify that the backend can actually report
// status and position before allowing playback. StreamObj::Update samples
// this cursor each frame and IsPlaying observes the asynchronous completion.
i32 StreamObj::SetupNotifications()
{
    if (!Buffer || !Info || !Info->Format || !Info->Bytes || !SampleRate || NotificationCount <= 0)
        return 0;
    const u32 align = u32(Info->Format[12]) | (u32(Info->Format[13]) << 8);
    u32 status {}, cursor {}, write {};
    if (!align || Buffer->methods->GetStatus(Buffer, &status) || (status & 2) ||
        Buffer->methods->GetCurrentPosition(Buffer, &cursor, &write) ||
        cursor >= Info->Bytes || cursor % align) return 0;
    const u32 interval = SampleRate * align * 3 / u32(NotificationCount);
    NotifyBytes = ((interval + align - 1) / align) * align;
    Progress = 0;
    LastCursor = cursor;
    return 1;
}

// game.asm 307991-308288 and 309257-309315. Dispatch event commands on
// the browser thread. The voice runs independently once Play succeeds.
i32 StreamObj::Play()
{
    if (!Initialized || !Buffer) return -1;
    const auto& api = *Buffer->methods;
    u32 status {};
    if (api.GetStatus(Buffer, &status) || (status & 3)) return -1;
    u32 start {};
    if (Loops)
    {
        if (CurrentLoop < 0 || CurrentLoop >= LoopCount) return -1;
        auto& loop = Loops[CurrentLoop];
        // A one-shot tail can seek directly. Never silently substitute a
        // different schedule for a segmented or repeating loop.
        if (loop.Count != 1 || loop.Next != -1 || loop.End != DataBytes || loop.Start >= loop.End)
            return -1;
        start = loop.Start;
        loop.Played = 0;
    }
    if (api.SetCurrentPosition(Buffer, start) ||
        ((Flags & 0x80) && api.SetVolume(Buffer, voiceGain(Volume))) ||
        ((Flags & 0x40) && api.SetPan(Buffer, voicePan(Pan))) ||
        ((Flags & 0x20) && api.SetFrequency(Buffer, voiceRate(SampleRate, Frequency))))
        return -1;
    Progress = LastCursor = start;
    field_28 = field_38 = field_40 = 0;
    Playing = 1;
    const i32 result = api.Play(Buffer, 0, 0, 0);
    Playing = 0; // Only queued requests use this flag. GetStatus now owns playback.
    return result;
}

i32 StreamObj::Play(char* name)
{
    if (!Initialized || !Buffer || !name || !*name) return -1;
    if (!std::strcmp(Name, name)) return Play();
    u32 status {};
    if (Buffer->methods->GetStatus(Buffer, &status) || (status & 3)) return -1;
    // Keep the last usable cue intact until its replacement actually starts.
    StreamObj next;
    if (!next.Init(name, Flags)) return -1;
    next.Volume = Volume;
    next.Pan = Pan;
    next.Frequency = Frequency;
    const i32 result = next.Play();
    if (result) return result;
    std::swap(Buffer, next.Buffer);
    std::swap(Info, next.Info);
    std::swap(File, next.File);
    std::swap(Loops, next.Loops);
    LoopCount = CurrentLoop = PreviousLoopCount = 0;
    SampleRate = next.SampleRate;
    DataBytes = next.DataBytes;
    DataOffset = next.DataOffset;
    NotifyBytes = next.NotifyBytes;
    Progress = LastCursor = field_28 = field_38 = field_40 = 0;
    Playing = 0;
    std::memcpy(Name, next.Name, sizeof(Name));
    return 0;
}

void StreamObj::SetPlayOneShotEvent(char* name)
{
    if (Play(name)) Errorf("StreamObj::Play failed to start voice");
}

i32 StreamObj::Stop()
{
    if (!Initialized || !Buffer || Buffer->methods->Stop(Buffer)) return 0;
    Playing = 0;
    return 1;
}

void StreamObj::SetStopEvent()
{
    if (!Stop()) Errorf("StreamObj::Stop failed");
}

// game.asm 308119-308167 and 308572-308695. Levels are hundredths of a
// decibel, and pitch is a multiplier of the cue's original sample rate.
void StreamObj::SetVolume(f32 value)
{
    if (Buffer && Buffer->methods->SetVolume(Buffer, voiceGain(value)))
        Errorf("StreamObj::SetVolume failed");
}

void StreamObj::SetPan(f32 value)
{
    if (Buffer && Buffer->methods->SetPan(Buffer, voicePan(value)))
        Errorf("StreamObj::SetPan failed");
}

void StreamObj::SetFrequency(f32 value)
{
    if (Buffer && Buffer->methods->SetFrequency(Buffer, voiceRate(SampleRate, value)))
        Errorf("StreamObj::SetFrequency failed");
}

void StreamObj::SetVolumeEvent(f32 value)
{
    Volume = value;
    SetVolume(value);
}

void StreamObj::SetPanEvent(f32 value)
{
    Pan = value;
    SetPan(value);
}

void StreamObj::SetFrequencyEvent(f32 value)
{
    Frequency = value;
    SetFrequency(value);
}
'''
