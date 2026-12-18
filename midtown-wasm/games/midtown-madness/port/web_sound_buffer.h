#pragma once

#include <cstdint>

struct IDirectSoundBuffer;
struct _GUID;
struct tWAVEFORMATEX;

namespace mm1 {
// One owning reference is returned. The format must contain at least the
// first 16 WAVEFORMATEX bytes. Null samples allocate silence for later fill.
IDirectSoundBuffer* createSoundBuffer(const std::uint8_t* format, const std::uint8_t* samples,
    std::uint32_t bytes, std::uint32_t flags);
IDirectSoundBuffer* duplicateSoundBuffer(IDirectSoundBuffer* original);
bool fillSoundBuffer(IDirectSoundBuffer* buffer, const std::uint8_t* samples, std::uint32_t bytes);

std::uint32_t retainSoundBuffer(IDirectSoundBuffer* buffer);
std::uint32_t releaseSoundBuffer(IDirectSoundBuffer* buffer);
std::int32_t querySoundBuffer(IDirectSoundBuffer* buffer, const _GUID* iid, void** result);

std::uint32_t soundBufferSampleRate(IDirectSoundBuffer* buffer) noexcept;
int soundBufferHandle(IDirectSoundBuffer* buffer) noexcept;

// IDirectSoundBuffer call order from vendor/dx6/include/dsound.h.
// Inactive slots retain their offsets. Loaders upload via fillSoundBuffer
// instead of exposing a lock on Web Audio storage to the engine.
struct SoundBufferMethods {
    using B = IDirectSoundBuffer;
    using U = std::uint32_t;
    using I = std::int32_t;
    I (*QueryInterface)(B*, const _GUID*, void**);
    U (*AddRef)(B*);
    U (*Release)(B*);
    void* GetCaps;
    I (*GetCurrentPosition)(B*, U*, U*);
    I (*GetFormat)(B*, tWAVEFORMATEX*, U, U*);
    I (*GetVolume)(B*, I*);
    I (*GetPan)(B*, I*);
    I (*GetFrequency)(B*, U*);
    I (*GetStatus)(B*, U*);
    void* Initialize;
    void* Lock;
    I (*Play)(B*, U, U, U);
    I (*SetCurrentPosition)(B*, U);
    void* SetFormat;
    I (*SetVolume)(B*, I);
    I (*SetPan)(B*, I);
    I (*SetFrequency)(B*, U);
    I (*Stop)(B*);
    void* Unlock;
    I (*Restore)(B*);
};
} // namespace mm1

struct IDirectSoundBuffer { const mm1::SoundBufferMethods* methods; };
