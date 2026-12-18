"""Source-backed sound-buffer lookup, device defaults and names.

Entries own the key strings and retain a single reference to their buffer.
The original device backend and all volume and media operations remain external.
"""
from hashlib import sha256
import re


def _names(source):
    old = "    u8 gap0[0x8];"
    if source.count(old) != 1:
        raise ValueError("Invalid original sound buffer cache layout")
    return source.replace(old, """    struct Entry
    {
        char* name;
        IDirectSoundBuffer* buffer;
    };
    Entry** entries_ {};
    i16 count_ {};
    DupBuffCreator(const DupBuffCreator&) = delete;
    DupBuffCreator& operator=(const DupBuffCreator&) = delete;""")


PORTS = {
    "mmaudio/dupbufcreator.h": ("bbcaf3ab4a64e58b1c099d4e0661b8713545268ddc701f1b93027ddf19738a31", _names),
}


def generate(assembly):
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Expected original Open1560 audio configuration")
    for name, count in (("??0DupBuffCreator", 19), ("??1DupBuffCreator", 44),
                        ("?Add@DupBuffCreator", 166), ("?FindOriginal@DupBuffCreator", 82),
                        ("??0DSGlobal", 55), ("?LoadUIADF@DSGlobal", 176),
                        ("?DeallocateUIADF@DSGlobal", 35)):
        proc = re.search(rf"^({re.escape(name)}@@\S+) PROC PUBLIC\n(.*?)^\1 ENDP$", assembly, re.M | re.S)
        if not proc or len(proc[2].splitlines()) != count:
            raise ValueError("Unexpected buffer function " + name)
    return CPP


CPP = r"""
#include "mmaudio/dupbufcreator.h"
#include "mmaudio/dsglobal.h"
#include "web_sound_buffer.h"
#include "stream/fsystem.h"
#include "stream/stream.h"
#include <memory>
#include <cstring>
#include <limits>
#include <algorithm>

DupBuffCreator::DupBuffCreator()
{
    if (DUPBUFCREATORPTR)
        Abortf("DupBuffCreator already registered");
    DUPBUFCREATORPTR = this;
}

DupBuffCreator::~DupBuffCreator()
{
    for (i32 i = 0; i < count_; ++i)
    {
        if (entries_[i]->buffer)
            mm1::releaseSoundBuffer(entries_[i]->buffer);
        arts_free(entries_[i]->name);
        delete entries_[i];
    }
    delete[] entries_;
    DUPBUFCREATORPTR = nullptr;
}

IDirectSoundBuffer* DupBuffCreator::FindOriginal(char* name, i16* index)
{
    if (!index)
        return nullptr;
    *index = -1;
    if (name)
        for (i16 i = 0; i < count_; ++i)
            if (!std::strcmp(entries_[i]->name, name))
            {
                *index = i;
                return entries_[i]->buffer;
            }
    return nullptr;
}

void DupBuffCreator::Add(char* name, IDirectSoundBuffer* buffer)
{
    if (!name)
        return;
    i16 index = -1;
    FindOriginal(name, &index);
    if (index >= 0)
    {
        auto* previous = entries_[index]->buffer;
        if (previous == buffer)
            return;
        if (buffer && !mm1::retainSoundBuffer(buffer))
            return;
        entries_[index]->buffer = buffer;
        if (previous)
            mm1::releaseSoundBuffer(previous);
        return;
    }
    if (count_ == std::numeric_limits<i16>::max())
    {
        Errorf("Too many registered sound buffers");
        return;
    }
    char* copy = arts_strdup(name);
    if (!copy)
        return;
    if (buffer && !mm1::retainSoundBuffer(buffer))
    {
        arts_free(copy);
        return;
    }
    auto** next = new Entry*[count_ + 1];
    if (count_)
        std::copy_n(entries_, count_, next);
    delete[] entries_;
    entries_ = next;
    entries_[count_++] = new Entry {copy, buffer};
}

DSGlobal::DSGlobal()
{
    if (DSGlobalPtr)
        Abortf("DSGlobal already registered");
    DSGlobalPtr = this;
    DSBuffer = nullptr;
    DSound = nullptr;
    Window = nullptr;
    field_C = field_18 = 0;
    DevicesList = SelectedDevice = nullptr;
    std::memset(Name, 0, sizeof(Name));
    NumDevices = Flags = AudFlags = 0;
    BitDepth = 1;
    byte90 = 0;
    HasDSBuffer = field_98 = CdManagerLoaded = field_A0 = 0;
    CDManager = nullptr;
    Mixer = nullptr;
    DevicesArray = nullptr;
    ui_waves_ = nullptr;
    field_B4 = 0;
}

// The on-disk wave-format record contains exactly 18 bytes, followed by
// sample bytes. Its 32-bit resident representation has two alignment bytes.
struct UIWaveData
{
    u32 length {};
    u8 format[18] {};
    u8* samples {};
    UIWaveData() = default;
    UIWaveData(const UIWaveData&) = delete;
    UIWaveData& operator=(const UIWaveData&) = delete;
    ~UIWaveData() { delete[] samples; }
};
static_assert(sizeof(UIWaveData) == 0x1c && offsetof(UIWaveData, samples) == 0x18);

namespace
{
constexpr u32 uiWaveCount = 26;
static_assert(uiWaveCount * sizeof(UIWaveData) == 0x2d8);

template <class Input>
bool loadUIWaves(Input& input, UIWaveData*& existing)
{
    constexpr i32 headerSize = sizeof(u32) + 18;
    i32 remaining = input.Size();
    if (remaining < i32(uiWaveCount) * headerSize)
        return false;
    std::unique_ptr<UIWaveData[]> pending(new UIWaveData[uiWaveCount]);
    for (u32 i = 0; i < uiWaveCount; ++i)
    {
        UIWaveData& record = pending[i];
        if (input.Read(&record.length, sizeof(record.length)) != sizeof(record.length) ||
            input.Read(record.format, sizeof(record.format)) != sizeof(record.format))
            return false;
        remaining -= headerSize;
        // Reserve the headers for the remaining entries before allocating.
        if (record.length > u32(remaining - i32(uiWaveCount - i - 1) * headerSize))
            return false;
        if (record.length)
        {
            record.samples = new u8[record.length];
            if (input.Read(record.samples, i32(record.length)) != i32(record.length))
                return false;
            remaining -= i32(record.length);
        }
    }
    if (remaining)
        return false;
    delete[] existing;
    existing = pending.release();
    return true;
}
}

namespace mm1
{
// Borrowed from the current bank, valid only until it is reloaded or freed.
bool readCachedWave(const UIWaveData* bank, u16 resource, const u8*& format, const u8*& samples, u32& length)
{
    format = samples = nullptr;
    length = 0;
    if (!bank || resource >= uiWaveCount || !bank[resource].samples || !bank[resource].length)
        return false;
    format = bank[resource].format;
    samples = bank[resource].samples;
    length = bank[resource].length;
    return true;
}
}

i32 DSGlobal::LoadUIADF(char* name)
{
    char path[256] {};
    if (!name || !FindFile(name, "aud", ".adf", 0, path, sizeof(path)))
        return 0;
    auto file = arts_fopen(path, "r");
    if (!file || !loadUIWaves(*file, ui_waves_))
        return 0;
    byte90 = 1;
    return 1;
}

void DSGlobal::DeallocateUIADF()
{
    delete[] ui_waves_;
    ui_waves_ = nullptr;
}

// The two device-name queries match Open1560's mmaudio/dsglobal.cpp.
// The platform-specific device discovery is a separate prerequisite.
char** DSGlobal::GetDeviceNames()
{
    auto** result = new char*[NumDevices];
    for (u32 i = 0; i < NumDevices; ++i)
        result[i] = DevicesArray[i]->pszDeviceDesc;
    return result;
}

const char* DSGlobal::GetDeviceName(u32 index)
{
    return index < NumDevices ? DevicesArray[index]->pszDeviceDesc : nullptr;
}
"""
