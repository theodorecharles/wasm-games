#pragma once

#include <cstdint>

struct _GUID;
struct IDirectSoundBuffer;
struct IDirectSound3DBuffer;
struct IDirectSound3DListener;

namespace mm1 {
// A successful query holds one reference on the returned interface. Each
// interface retains its associated Web Audio buffer until its final release.
IDirectSound3DBuffer* createSpatialBuffer(IDirectSoundBuffer* owner, int handle);
IDirectSound3DListener* createListener(IDirectSoundBuffer* owner = nullptr);
std::uint32_t releaseListener(IDirectSound3DListener* listener);

namespace spatial {
// A creation flag on the secondary buffer, outside the DX6 source parameter block.
bool muteAtMaximum(const IDirectSoundBuffer* owner) noexcept;

// Fixed 32-bit DirectSound 6 layouts shared with the engine's C ABI and
// web_spatial.js. Distances are world units. Velocities are units per second.
using U = std::uint32_t;
using I = std::int32_t;
struct Vec { float x {}, y {}, z {}; };
struct SourceParams {
    U size = sizeof(SourceParams);
    Vec position, velocity;
    U inside = 360, outside = 360;
    Vec direction {0, 0, 1};
    I outsideVolume {};
    float minimum = 1, maximum = 1.0e9f;
    U mode {};
};
struct ListenerParams {
    U size = sizeof(ListenerParams);
    Vec position, velocity, forward {0, 0, 1}, up {0, 1, 0};
    float distance = 1, rolloff = 1, doppler = 1;
};

struct SourceMethods {
    using S = IDirectSound3DBuffer;
    long (*QueryInterface)(S*, const _GUID*, void**);
    U (*AddRef)(S*);
    U (*Release)(S*);
    I (*GetAllParameters)(S*, SourceParams*);
    I (*GetConeAngles)(S*, U*, U*);
    I (*GetConeOrientation)(S*, Vec*);
    I (*GetConeOutsideVolume)(S*, I*);
    I (*GetMaxDistance)(S*, float*);
    I (*GetMinDistance)(S*, float*);
    I (*GetMode)(S*, U*);
    I (*GetPosition)(S*, Vec*);
    I (*GetVelocity)(S*, Vec*);
    I (*SetAllParameters)(S*, const SourceParams*, U);
    I (*SetConeAngles)(S*, U, U, U);
    I (*SetConeOrientation)(S*, float, float, float, U);
    I (*SetConeOutsideVolume)(S*, I, U);
    I (*SetMaxDistance)(S*, float, U);
    I (*SetMinDistance)(S*, float, U);
    I (*SetMode)(S*, U, U);
    I (*SetPosition)(S*, float, float, float, U);
    I (*SetVelocity)(S*, float, float, float, U);
};
struct ListenerMethods {
    using L = IDirectSound3DListener;
    I (*QueryInterface)(L*, const _GUID*, void**);
    U (*AddRef)(L*);
    U (*Release)(L*);
    I (*GetAllParameters)(L*, ListenerParams*);
    I (*GetDistanceFactor)(L*, float*);
    I (*GetDopplerFactor)(L*, float*);
    I (*GetOrientation)(L*, Vec*, Vec*);
    I (*GetPosition)(L*, Vec*);
    I (*GetRolloffFactor)(L*, float*);
    I (*GetVelocity)(L*, Vec*);
    I (*SetAllParameters)(L*, const ListenerParams*, U);
    I (*SetDistanceFactor)(L*, float, U);
    I (*SetDopplerFactor)(L*, float, U);
    I (*SetOrientation)(L*, float, float, float, float, float, float, U);
    I (*SetPosition)(L*, float, float, float, U);
    I (*SetRolloffFactor)(L*, float, U);
    I (*SetVelocity)(L*, float, float, float, U);
    I (*CommitDeferredSettings)(L*);
};
} // namespace spatial
} // namespace mm1

struct IDirectSound3DBuffer { const mm1::spatial::SourceMethods* methods; };
struct IDirectSound3DListener { const mm1::spatial::ListenerMethods* methods; };
