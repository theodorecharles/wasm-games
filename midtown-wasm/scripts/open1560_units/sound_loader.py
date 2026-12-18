"""Open1560 named WAV and indexed ADF loading, buffer creation and duplicate cache lookup."""

from hashlib import sha256


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 sound loader assembly")
    return SOURCE


SOURCE = r"""
// Port of the GPL-3.0 Open1560 SoundObj and DupBuffCreator file-loading paths.
// Files come from the engine's VFS. There is no Win32 resource table on Web.
#include "mmaudio/manager.h"
#include "mmaudio/dsglobal.h"
#include "mmaudio/dupbufcreator.h"
#include "mmaudio/sound.h"
#include "mmaudio/soundobj.h"
#include "stream/fsystem.h"
#include "stream/stream.h"
#include "platform_types.h"
#include "web_sound_buffer.h"
#include "web_wave.h"
#include <cstring>
#include <memory>
#include <new>

namespace mm1 {
// audio_cache.cpp owns the resident bank and checks its record count.
bool readCachedWave(const UIWaveData* bank, u16 resource, const u8*& format, const u8*& samples, u32& length);
}

namespace {
// DSGetWaveFile's key and directory selection. Keep an explicit .44K in
// the configured directory. A .11K or .22K selects its own directory.
const char* soundPath(const char* name, i32 rate, char (&key)[80])
{
    if (!name || !*name || (rate != 11025 && rate != 22050)) return nullptr;
    usize length = 0;
    for (; name[length]; ++length)
    {
        const char ch = name[length];
        if (length == sizeof(key) - 1 || ch == '/' || ch == '\\' || ch == ':') return nullptr;
        key[length] = ch;
    }
    key[length] = 0;
    const char* suffix = length >= 4 ? key + length - 4 : nullptr;
    if (suffix && suffix[0] == '.' && (suffix[3] == 'K' || suffix[3] == 'k') &&
        suffix[1] == suffix[2] && (suffix[1] == '1' || suffix[1] == '2' || suffix[1] == '4'))
    {
        if (length == 4) return nullptr;
        if (suffix[1] == '1') rate = 11025;
        if (suffix[1] == '2') rate = 22050;
    }
    else
    {
        if (length + 5 > sizeof(key)) return nullptr;
        std::memcpy(key + length, rate == 11025 ? ".11k" : ".22k", 5);
    }
    return rate == 11025 ? "aud\\aud11" : "aud\\aud22";
}

// File PCM belongs to the current read only. A second layer may be
// loaded on an object with an existing resident sample descriptor.
struct FileSoundInfo
{
    SoundObj& owner;
    SoundObj::BufferInfo* previous;
    u8* samples;
    SoundObj::BufferInfo current;

    FileSoundInfo(SoundObj& sound, u32 flags, u32 bytes, u8* format, u8* pcm)
        : owner(sound), previous(sound.Info), samples(sound.Samples),
          current {sizeof(current), flags, bytes, 0, format}
    {
        owner.Info = &current;
        owner.Samples = pcm;
    }
    ~FileSoundInfo()
    {
        owner.Info = previous;
        owner.Samples = samples;
    }
};

void discardEmptyDescriptor(SoundObj& sound)
{
    if (sound.Info && !sound.Info->Format && !sound.Samples && !sound.Info->Bytes)
    {
        delete sound.Info;
        sound.Info = nullptr;
    }
}

bool availableSoundBuffer(IDirectSoundBuffer* buffer)
{
    std::uint32_t status {};
    return buffer && !buffer->methods->GetStatus(buffer, &status) && !(status & 2);
}
} // namespace

IDirectSoundBuffer* DupBuffCreator::Create(char* name, i16* index, i32* rate)
{
    if (!index || !rate) return nullptr;
    auto* original = FindOriginal(name, index);
    if (!availableSoundBuffer(original)) return nullptr;
    auto* copy = mm1::duplicateSoundBuffer(original);
    // The bridge shares the source PCM and clones its entire header,
    // volume and byte cursor. Only the playing node is independent.
    const auto frequency = mm1::soundBufferSampleRate(original);
    if (!availableSoundBuffer(copy) || !frequency || frequency != mm1::soundBufferSampleRate(copy))
    {
        mm1::releaseSoundBuffer(copy);
        return nullptr;
    }
    *rate = static_cast<i32>(frequency);
    return copy;
}

i32 SoundObj::DSFillSoundBuffer(IDirectSoundBuffer* target)
{
    return target && Info && Samples && Info->Bytes && mm1::fillSoundBuffer(target, Samples, Info->Bytes);
}

i32 SoundObj::DSCreateSoundBuffer(IDirectSoundBuffer** output, u8 fill)
{
    field_38 = 0;
    if (!output) return 0;
    *output = nullptr;
    if (!Info || (fill && !Samples) || !mm1::validWaveFormat(Info->Format, Info->Bytes)) return 0;
    auto* buffer = mm1::createSoundBuffer(Info->Format, nullptr, Info->Bytes, Info->Flags);
    if (!buffer) return 0;
    if (fill)
    {
        if (!DSFillSoundBuffer(buffer))
        {
            mm1::releaseSoundBuffer(buffer);
            return 0;
        }
        std::memcpy(&BaseFrequency, Info->Format + 4, sizeof(BaseFrequency));
    }
    *output = buffer;
    return 1;
}

IDirectSoundBuffer* SoundObj::DSLoadSoundBuffer(const char* name, ulong flags)
{
    if (!AUDMGRPTR) return nullptr;
    char key[80];
    const auto* folder = soundPath(name, AUDMGRPTR->SampleRate, key);
    if (!folder) return nullptr;
    discardEmptyDescriptor(*this);
    auto* cache = AUDMGRPTR->NotDsound3D ? DUPBUFCREATORPTR : nullptr;
    if (cache)
    {
        if (auto* copy = cache->Create(const_cast<char*>(name), &ResourceId, &BaseFrequency))
            return copy;
        ResourceId = -1;
    }

    auto file = OpenFile(key, folder, ".wav", 0, nullptr);
    if (!file) return nullptr;
    const i32 length = file->Size();
    // DSBSIZE_MAX bounds a single secondary buffer. Long streams have
    // a separate streaming loader and never need this allocation.
    if (length < 12 || length > 0x0fffffff) return nullptr;
    std::unique_ptr<u8[]> data(new (std::nothrow) u8[length]);
    if (!data || file->Read(data.get(), length) != length) return nullptr;
    mm1::WaveView wave;
    if (!mm1::parseWave(data.get(), length, wave)) return nullptr;
    IDirectSoundBuffer* result {};
    {
        FileSoundInfo descriptor(*this, flags, wave.bytes, wave.format, data.get() + wave.offset);
        if (DSGlobalPtr && !DSGlobalPtr->BitDepth) ConvertTo8Bit();
        if (!DSCreateSoundBuffer(&result, 1)) return nullptr;
    }
    if (cache) cache->Add(const_cast<char*>(name), result);
    return result;
}

// Read the indexed disk representation only when no resident bank was
// selected. Both index offsets and data lengths refer to bytes.
void SoundObj::ReadADFRecord(u16 resource)
{
    if (!DSGlobalPtr || Buffer || Samples || (Info && (Info->Format || Info->Bytes))) return;
    const auto& name = DSGlobalPtr->Name;
    if (!name[0] || !std::memchr(name, 0, sizeof(name)) || std::strpbrk(name, "/\\:")) return;
    auto bank = OpenFile(name, "aud", ".adf", 0, nullptr);
    if (!bank) return;
    auto index = OpenFile(name, "aud", ".ind", 0, nullptr);
    if (!index) return;
    const i32 slot = 4 * i32(resource);
    u32 offset {};
    if (index->Size() < slot + 4 || index->Seek(slot) != slot || index->Read(&offset, 4) != 4) return;
    constexpr i32 header = 4 + 18;
    const i32 size = bank->Size();
    if (size < header || offset > u32(size - header) || bank->Seek(i32(offset)) != i32(offset)) return;
    u32 length {};
    if (bank->Read(&length, 4) != 4 || !length || length > 0x0fffffffu ||
        length > u32(size - header) - offset) return;
    std::unique_ptr<u8[]> format(new (std::nothrow) u8[18]);
    if (!format || bank->Read(format.get(), 18) != 18 || !mm1::validWaveFormat(format.get(), length)) return;
    std::unique_ptr<u8[]> samples(new (std::nothrow) u8[length]);
    if (!samples || bank->Read(samples.get(), i32(length)) != i32(length)) return;

    if (!Info) Info = new (std::nothrow) BufferInfo {};
    if (!Info) return;
    Info->Bytes = length;
    Info->Format = format.release();
    Samples = samples.release();
    OwnRecord = 1;
    if (!DSGlobalPtr->BitDepth) ConvertTo8Bit();
}

void SoundObj::DSLoadSoundBuffer(u16 resource, ulong flags)
{
    if (!DSGlobalPtr || Buffer || Samples || (Info && (Info->Format || Info->Bytes))) return;
    discardEmptyDescriptor(*this);
    if (DSGlobalPtr->byte90 && DSGlobalPtr->ui_waves_)
    {
        const u8* format {};
        const u8* pcm {};
        u32 bytes {};
        if (!mm1::readCachedWave(DSGlobalPtr->ui_waves_, resource, format, pcm, bytes)) return;
        // DSCreateSoundBuffer reads this bank without conversion. The Web
        // Audio upload owns its copy, so a UI bank reload cannot dangle
        // references in an older SoundObj.
        FileSoundInfo descriptor(*this, flags, bytes, const_cast<u8*>(format), const_cast<u8*>(pcm));
        OwnRecord = 0;
        DSCreateSoundBuffer(&Buffer, 1);
        return;
    }

    // No city bank producer currently exposes a checked record count.
    // Never index the opaque field or substitute a different sound.
    if (!DSGlobalPtr->byte90 && DSGlobalPtr->field_B4) return;
    ReadADFRecord(resource);
    if (!Info || !Samples) return;
    Info->Size = sizeof(*Info);
    Info->Flags = flags;
    if (DSCreateSoundBuffer(&Buffer, 1)) ResourceId = static_cast<i16>(resource);
    delete[] Samples;
    delete[] Info->Format;
    delete Info;
    Samples = nullptr;
    Info = nullptr;
}

i32 SoundObj::InitDummy()
{
    if (Buffer || Buffer3D || Samples || (Info && (Info->Format || Info->Bytes))) return 0;
    discardEmptyDescriptor(*this);
    const u32 flags = AudSound::Get3DFlags();
    // 100 ms of mono silence at 22050 Hz, signed 16-bit PCM.
    u8 format[18] {1,0, 1,0, 0x22,0x56,0,0, 0x44,0xac,0,0, 2,0, 16,0, 0,0};
    IDirectSoundBuffer* candidate {};
    {
        FileSoundInfo descriptor(*this, flags, 4410, format, nullptr);
        if (!DSCreateSoundBuffer(&candidate, 0)) return 0;
    }
    void* spatial {};
    if (flags & 0x10)
    {
        constexpr GUID iid {0x279afa86u, 0x4981, 0x11ce, {0xa5, 0x21, 0, 0x20, 0xaf, 0x0b, 0xe5, 0x60}};
        if (mm1::querySoundBuffer(candidate, &iid, &spatial) || !spatial)
        {
            mm1::releaseSoundBuffer(candidate);
            return 0;
        }
    }
    Buffer = candidate;
    Buffer3D = static_cast<IDirectSound3DBuffer*>(spatial);
    FromFile = 1;
    OwnRecord = 0;
    Flags = flags;
    Initialized = 1;
    return 1;
}
"""
