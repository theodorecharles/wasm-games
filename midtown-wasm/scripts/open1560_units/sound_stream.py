"""Portable AudStream control and StreamObj bookkeeping from Open1560."""
from hashlib import sha256


def _replace(text: str, old: str, new: str) -> str:
    if text.count(old) != 1:
        raise ValueError("Unexpected stream layout at " + old)
    return text.replace(old, new)


def _stream(text: str) -> str:
    return _replace(text, "    u8 gap20[0x34];", """public:
    i32 field_20 {};
    i32 Priority {};
    i32 field_28 {1};
    i32 ManagerIndex {-1};
    i32 Enabled {1};
    ulong CtrlFlags {};
    i32 Current {};
    i32 Count {};
    f32* Volumes {};
    f32* Frequencies {};
    f32* Pans {};
    char** Names {};
    StreamObj** Objects {};""")


def _object(text: str) -> str:
    return _replace(text, "    u8 gap0[0x138];", """    friend class AudStream;
    struct BufferInfo
    {
        u32 Size {};
        u32 Flags {};
        u32 Bytes {};
        u32 Reserved {};
        u8* Format {};
    };
    struct LoopInfo
    {
        u32 Start {};
        u32 End {};
        u32 Offset {};
        u32 Notification {};
        u32 Count {};
        u32 Played {};
        i16 Next {};
    };

    u32 field_0 {};
    IDirectSoundBuffer* Buffer {};
    void* Notify {};
    i32 Initialized {};
    u32 SampleRate {};
    ulong Flags {};
    BufferInfo* Info {};
    void* NotificationPositions {};
    Stream* File {};
    u32 NotifyBytes {};
    u32 field_28 {};
    u32 Progress {};
    u32 LastCursor {};
    u32 field_34 {};
    u32 field_38 {};
    u32 field_3C {};
    u32 field_40 {};
    u32 DataOffset {};
    u32 DataBytes {};
    i16 NotificationCount {16};
    i16 LoopCount {};
    i16 CurrentLoop {};
    i16 PreviousLoopCount {};
    void** Events {};
    void* Worker {};
    LoopInfo* Loops {};
    char Name[200] {};
    i16 Playing {};
    f32 Volume {1};
    f32 Frequency {1};
    f32 Pan {};""")


PORTS = {
    "mmaudio/audstream.h": ("5a10fb7277dab96657c8eb4dcfc313a44d218890947b701b70e68b4608cdb9a1", _stream),
    "mmaudio/streamobj.h": ("73c3a05117028d67f4d888253e328a415801f0ce7b55112d352a3f3dff0373cc", _object),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected audio stream assembly")
    return _SOURCE


_SOURCE = r'''
#include "mmaudio/audstream.h"
#include "mmaudio/manager.h"
#include "mmaudio/streamobj.h"
#include "stream/stream.h"
#include <algorithm>
#include <cstring>

// Declared by the original platform header. Its Windows SDK dependencies
// are not part of the portable stream controller.
void UpperCase(char*);

static_assert(sizeof(AudStream) == sizeof(asNode) + 0x34);
static_assert(offsetof(AudStream, Objects) == sizeof(asNode) + 0x30);
static_assert(offsetof(AudManager, HasDSound) == sizeof(asNode) + 0x28);
static_assert(offsetof(AudManager, SfxOn) == sizeof(asNode) + 0x3a);
static_assert(sizeof(StreamObj) == 0x138);

const ulong AudStream::s_DWDefault2DCtrlFlags = 0x10180;
const ulong AudStream::s_DWFreqChange2DCtrlFlags = 0x101a0;

namespace {
constexpr i32 streamNameBytes = 80;

bool validStreamSlot(const AudStream& self, i32 index)
{
    return self.Objects && index >= 0 && index < self.Count;
}

bool streamEnabled()
{
    auto* manager = AudMgr();
    return manager && manager->HasDSound && manager->SfxOn;
}

f32 streamLevel(f32 value, f32 low, f32 high)
{
    if (!(value > low)) return low;
    return value < high ? value : high;
}

bool saveStreamName(char* dst, char* name, bool upper)
{
    if (!name) return false;
    const auto length = std::strlen(name);
    if (length >= streamNameBytes) return false;
    if (dst != name) std::memmove(dst, name, length + 1);
    if (upper) UpperCase(dst);
    return true;
}
}

// game.asm 305845–306223. The third parameter is not read in 1560.
AudStream::AudStream(ulong flags, i32 count, i16) : Count(count)
{
    SetName("Sound");
    auto* manager = AudMgr();
    if (!manager) return;
    ManagerIndex = manager->AddStream(this);
    if (ManagerIndex == -1)
    {
        Errorf("AudStream::AudStream max sounds exceeded. Max sounds = %d", manager->MaxStreams);
        return;
    }
    CtrlFlags = flags;
    SetPriority(1);
    if (Count <= 0 || u32(Count) > 0x7fffffffu / sizeof(StreamObj*)) return;
    Objects = new StreamObj*[Count] {};
    Names = new char*[Count] {};
    Volumes = new f32[Count];
    Frequencies = new f32[Count];
    Pans = new f32[Count] {};
    for (i32 i = 0; i < Count; ++i)
    {
        Names[i] = new char[streamNameBytes] {};
        Frequencies[i] = Volumes[i] = 1;
    }
}

AudStream::~AudStream()
{
    if (ManagerIndex < 0) return;
    for (i32 i = 0; i < Count; ++i)
    {
        if (Objects) delete Objects[i];
        if (Names) delete[] Names[i];
    }
    delete[] Names;
    delete[] Volumes;
    delete[] Frequencies;
    delete[] Pans;
    delete[] Objects;
    // An externally owned stream may outlive the manager which added
    // it, or a replacement manager may already be using the same slot.
    auto* manager = AudMgr();
    if (manager && manager->Streams && ManagerIndex < manager->MaxStreams &&
        manager->Streams[ManagerIndex] == this)
        manager->RemoveStream(this, ManagerIndex);
}

void AudStream::SetPriority(i32 value)
{
    Priority = std::max(value, 1);
}

void AudStream::DeallocateStreamObjs()
{
    if (!Objects) return;
    for (i32 i = 0; i < Count; ++i)
    {
        auto* object = Objects[i];
        if (!object) continue;
        if (object->IsPlaying()) object->SetStopEvent();
        // The external StreamObj destructor waits for playback and event
        // processing to finish. Avoid spinning twice on the caller's thread.
        delete object;
        Objects[i] = nullptr;
    }
}

void AudStream::ReallocateStreamObjs()
{
    if (!validStreamSlot(*this, 0) || Objects[0]) return;
    const i32 previous = Current;
    for (i32 i = 0; i < Count; ++i)
    {
        if (!Names[i][0]) continue;
        Load(Names[i], i);
        SetVolume(Volumes[i], i);
        SetPan(Pans[i], i);
        if (CtrlFlags & 0x20) SetFrequency(Frequencies[i], i);
    }
    Current = previous;
}

i32 AudStream::Load(char* name, i32 index)
{
    if (!name || !Names) return 0;
    if (!validStreamSlot(*this, index))
    {
        Errorf("iStreamObjIndex >= m_iNumStreamObjs in AudStream::Load");
        return 0;
    }
    const bool enabled = streamEnabled();
    if (!saveStreamName(Names[index], name, enabled) || !enabled) return 0;
    SetName(Names[index]);
    Current = index;
    if (Objects[index])
    {
        Stop();
        delete Objects[index];
        Objects[index] = nullptr;
    }
    auto* object = Objects[index] = new StreamObj;
    const i32 result = object->Init(Names[index], CtrlFlags);
    if (!result)
    {
        delete object;
        Objects[index] = nullptr;
    }
    return result;
}

void AudStream::Reset()
{
    asNode::Reset();
    Stop();
}

void AudStream::Update()
{
    if (!validStreamSlot(*this, Current) || !Objects[Current] || !Enabled || !streamEnabled()) return;
    for (i32 i = 0; i < Count; ++i)
        if (Objects[i]) Objects[i]->Update();
}

void AudStream::PlayOnce(char* name, f32 volume, f32 frequency)
{
    if (!validStreamSlot(*this, Current) || !Objects[Current] || !Enabled || !streamEnabled()) return;
    if (!saveStreamName(Names[Current], name, true)) return;
    SetName(Names[Current]);
    Objects[Current]->field_3C = 0;
    if (volume >= 0) SetVolume(volume, -1);
    if (frequency >= 0) SetFrequency(frequency, -1);
    if (ManagerIndex >= 0) Objects[Current]->SetPlayOneShotEvent(Names[Current]);
}

void AudStream::Stop()
{
    if (validStreamSlot(*this, Current) && Objects[Current]) Objects[Current]->SetStopEvent();
}

void AudStream::SetFrequency(f32 value, i32 index)
{
    if (index == -1) index = Current;
    if (!validStreamSlot(*this, index) || !Objects[index]) return;
    Frequencies[index] = streamLevel(value, 0, 10);
    Objects[index]->SetFrequencyEvent(Frequencies[index]);
}

void AudStream::SetVolume(f32 value, i32 index)
{
    if (index == -1) index = Current;
    if (!validStreamSlot(*this, index) || !Objects[index]) return;
    Volumes[index] = streamLevel(value, 0, 1);
    Objects[index]->SetVolumeEvent(Volumes[index]);
}

void AudStream::SetPan(f32 value, i32 index)
{
    if (index == -1) index = Current;
    if (!validStreamSlot(*this, index) || !Objects[index] || !AudMgr()->IsStereo()) return;
    Pans[index] = streamLevel(value, -1, 1);
    Objects[index]->SetPanEvent(Pans[index]);
}

i32 AudStream::IsPlaying()
{
    if (!validStreamSlot(*this, Current) || !Objects[Current]) return 0;
    return Objects[Current]->IsPlaying();
}

const ulong AudStream::GetFreqChange2DFlags()
{
    return s_DWFreqChange2DCtrlFlags | (AudMgr()->IsStereo() ? 0x40 : 0);
}

// game.asm 307283–307330 and 309460–309620. Notifications, teardown and
// worker management remain external to this translation unit.
StreamObj::StreamObj() : Info(new BufferInfo {})
{
    static_assert(sizeof(BufferInfo) == 20 && sizeof(LoopInfo) == 28);
    static_assert(offsetof(StreamObj, Buffer) == 4 && offsetof(StreamObj, Notify) == 8);
    static_assert(offsetof(StreamObj, Initialized) == 0xc && offsetof(StreamObj, Flags) == 0x14);
    static_assert(offsetof(StreamObj, Progress) == 0x2c && offsetof(StreamObj, LastCursor) == 0x30);
    static_assert(offsetof(StreamObj, Info) == 0x18 && offsetof(StreamObj, File) == 0x20);
    static_assert(offsetof(StreamObj, LoopCount) == 0x4e && offsetof(StreamObj, Loops) == 0x5c);
    static_assert(offsetof(StreamObj, Playing) == 0x128 && offsetof(StreamObj, Volume) == 0x12c);
}

Stream* StreamObj::GetFileStreamPtr()
{
    return File;
}

void StreamObj::SetPlayingFlag(i16 flag)
{
    Playing = flag;
}

void StreamObj::SetNumLoopIndices(i16 count)
{
    if (count < 0) return;
    auto* loops = count ? new LoopInfo[count] {} : nullptr;
    delete[] Loops;
    PreviousLoopCount = LoopCount;
    LoopCount = count;
    Loops = loops;
}

void StreamObj::SetLoopPointInfo(ulong start, ulong end, u32 count, i16 next, i16 index)
{
    if (index == -1) index = CurrentLoop;
    if (!Info || !Info->Format || !Info->Bytes || !Loops || index < 0 || index >= LoopCount) return;
    const u32 align = u32(Info->Format[12]) | (u32(Info->Format[13]) << 8);
    if (!align || start > 0xffffffffu / align || end > 0xffffffffu / align) return;
    start *= align;
    end = end ? end * align : DataBytes;
    if (end < start) return;
    auto& loop = Loops[index];
    loop.Start = start;
    loop.End = end;
    loop.Offset = end < Info->Bytes ? end : (end - start) % Info->Bytes;
    loop.Notification = (end / Info->Bytes + 1u) * NotifyBytes;
    loop.Count = count;
    loop.Next = next;
    CurrentLoop = index;
}

namespace {
// game.asm 307812–307943. Read an already open stream. A WAVEFORMATEX
// stores up to 18 bytes. Extended format records may be larger on disk.
struct WaveRecord
{
    u8 format[18] {};
    u32 bytes {};
    u32 offset {};
};

template <typename Reader>
bool readWaveRecord(Reader& input, WaveRecord& result)
{
    auto readWord = [&](u32& word) {
        u8 b[4];
        if (input.Read(b, 4) != 4) return false;
        word = u32(b[0]) | u32(b[1]) << 8 | u32(b[2]) << 16 | u32(b[3]) << 24;
        return true;
    };
    const i32 base = input.Tell();
    const i32 size = input.Size();
    if (base < 0 || size < base || size - base < 12) return false;
    u32 tag, length;
    if (!readWord(tag) || tag != 0x46464952 || !readWord(length) || length < 4 ||
        length > u32(size - base - 8) || !readWord(tag) || tag != 0x45564157)
        return false;
    const i32 end = base + 8 + i32(length);
    bool format = false;
    while (input.Tell() <= end - 8)
    {
        if (!readWord(tag) || !readWord(length)) return false;
        const i32 payload = input.Tell();
        if (payload < base || payload > end || length > u32(end - payload)) return false;
        if (tag == 0x61746164)
        {
            if (!format) return false;
            result.bytes = length;
            result.offset = u32(payload);
            return true;
        }
        if (tag == 0x20746d66)
        {
            if (length < 16 || format) return false;
            const isize copy = std::min<u32>(length, sizeof(result.format));
            if (input.Read(result.format, copy) != copy) return false;
            format = true;
        }
        const u32 padded = length + (length & 1);
        if (padded > u32(end - payload)) return false;
        const i32 next = payload + i32(padded);
        if (input.Tell() != next && (input.Seek(next) < 0 || input.Tell() != next)) return false;
    }
    return false;
}
}

u32 StreamObj::GetWaveBytesOffset(Stream* input, i16 reuse)
{
    WaveRecord record;
    if (!input || !Info || !readWaveRecord(*input, record)) return 0;
    if (!reuse)
    {
        if (!Info->Format) Info->Format = new u8[sizeof(record.format)];
        std::memcpy(Info->Format, record.format, sizeof(record.format));
    }
    DataBytes = record.bytes;
    return record.offset;
}

// Original 32-bit DirectSound interface offsets from vendor/dx6/include/dsound.h.
// The buffer loader, notification setup and Win32 worker lifetime stay external.
struct IDirectSoundNotify;
namespace {
struct StreamBufferMethods
{
    void* preceding[2];
    u32 (ARTS_STDCALL *Release)(IDirectSoundBuffer*);
    void* GetCaps;
    i32 (ARTS_STDCALL *GetCurrentPosition)(IDirectSoundBuffer*, u32*, u32*);
    void* attributes[4];
    i32 (ARTS_STDCALL *GetStatus)(IDirectSoundBuffer*, u32*);
    void* commands[8];
    i32 (ARTS_STDCALL *Stop)(IDirectSoundBuffer*);
};
struct StreamNotifyMethods
{
    void* preceding[2];
    u32 (ARTS_STDCALL *Release)(IDirectSoundNotify*);
};
static_assert(offsetof(StreamBufferMethods, Release) == 0x08 && offsetof(StreamNotifyMethods, Release) == 0x08);
static_assert(offsetof(StreamBufferMethods, GetCurrentPosition) == 0x10 &&
              offsetof(StreamBufferMethods, GetStatus) == 0x24 && offsetof(StreamBufferMethods, Stop) == 0x48);

template <typename Methods>
const Methods& streamMethods(const void* object)
{
    const Methods* methods;
    std::memcpy(&methods, object, sizeof(methods));
    return *methods;
}
} // namespace

// game.asm 307944-307989.
i32 StreamObj::Init(const char* name, ulong flags)
{
    Flags = flags;
    Buffer = DSLoadSoundBuffer(name, flags);
    if (!Buffer) return 0;
    if (!SetupNotifications())
    {
        if (Notify) streamMethods<StreamNotifyMethods>(Notify).Release(static_cast<IDirectSoundNotify*>(Notify));
        streamMethods<StreamBufferMethods>(Buffer).Release(Buffer);
        Notify = nullptr;
        Buffer = nullptr;
        return 0;
    }
    Initialized = 1;
    return 1;
}

// game.asm 308526-308570. A pending play request counts as playing even
// before the worker has started the underlying stream.
i16 StreamObj::IsPlaying()
{
    if (!Buffer) return 0;
    u32 status {};
    if (streamMethods<StreamBufferMethods>(Buffer).GetStatus(Buffer, &status))
        Errorf("StreamObj::IsPlaying GetStatus() failed");
    if (status & 2)
        Errorf("StreamObj::IsPlaying buffer lost");
    return (status & 1) || Playing;
}

// game.asm 309373-309458.
void StreamObj::Update()
{
    const i16 index = CurrentLoop;
    if (!Buffer || !IsPlaying()) return;
    u32 cursor {}, write {};
    if (streamMethods<StreamBufferMethods>(Buffer).GetCurrentPosition(Buffer, &cursor, &write))
    {
        Errorf("StreamObj::Update getCurrentPos returned failure");
        return;
    }
    Progress += cursor - LastCursor + (cursor < LastCursor ? Info->Bytes : 0u);
    LastCursor = cursor;
    if (!Loops || index < 0 || index >= LoopCount) return;
    auto& loop = Loops[index];
    if (Progress >= loop.End && ++loop.Played >= loop.Count)
    {
        loop.Played = 0;
        if (loop.Next == -1)
            streamMethods<StreamBufferMethods>(Buffer).Stop(Buffer);
    }
    CurrentLoop = index;
}
'''
