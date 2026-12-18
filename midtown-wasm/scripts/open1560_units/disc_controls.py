"""Open1560 AudManager music controls. Device and mixer calls stay delegated."""

from hashlib import sha256


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 music control assembly")
    return SOURCE


SOURCE = r"""
#include "mmaudio/manager.h"
#include "mmaudio/cd.h"
#include "mmaudio/dsglobal.h"
#include "mmaudio/head.h"
#include "mmaudio/mixer.h"
#include "vector7/algmath.h"
#include "vector7/matrix34.h"
#include <cstdlib>
#include <cstring>

namespace {
// Both PlayCDTrack overloads consult CDMAP (game.asm 290190-290325,
// asc_646A78 and asc_646A80). Track two starts the comma-separated list.
u8 mappedCDTrack(i32 track)
{
    const char* field = std::getenv("CDMAP");
    if (!field)
        return static_cast<u8>(track);
    for (; track > 2; --track)
    {
        const char* comma = std::strchr(field, ',');
        if (!comma)
            return 2; // Missing field. Do not scan past the end of the list.
        field = comma + 1;
    }
    const long mapped = std::strtol(field, nullptr, 10);
    return static_cast<u8>(mapped ? mapped : 2);
}
} // namespace

i32 AudManager::PlayCDTrack(i32 track, b32 restart)
{
    auto* player = DSGlobalPtr ? DSGlobalPtr->CDManager : nullptr;
    return player ? static_cast<i32>(player->PlayTrack(mappedCDTrack(track), static_cast<u8>(restart))) : 0;
}

i32 AudManager::PlayCDTrack(i32 track, u8 minute, u8 second, u8 frame, b32 restart)
{
    auto* player = DSGlobalPtr ? DSGlobalPtr->CDManager : nullptr;
    return player ? static_cast<i32>(player->PlayTrack(mappedCDTrack(track), minute, second, frame,
                                                      static_cast<u8>(restart))) : 0;
}

// game.asm 290328-290399. Preserve the distinct absent-player sentinels
// and the signed 16-bit cached state returned by the original accessors.
i16 AudManager::GetNumCDTracks()
{
    static_assert(offsetof(DSGlobal, CDManager) == 0xA4 && offsetof(DSGlobal, Mixer) == 0xA8);
    auto* player = DSGlobalPtr ? DSGlobalPtr->CDManager : nullptr;
    return player ? player->GetNumTracks() : -1;
}

u8 AudManager::GetCDTrackNum()
{
    static_assert(offsetof(CDMan, current_track_) == 0x10);
    auto* player = DSGlobalPtr ? DSGlobalPtr->CDManager : nullptr;
    return player ? player->current_track_ : 0xFF;
}

i16 AudManager::CDIsPlaying()
{
    static_assert(offsetof(CDMan, is_playing_) == 8);
    auto* player = DSGlobalPtr ? DSGlobalPtr->CDManager : nullptr;
    return player ? player->is_playing_ : 0;
}

void AudManager::StopCD()
{
    if (DSGlobalPtr && DSGlobalPtr->CDManager)
        DSGlobalPtr->CDManager->Stop();
}

i32 AudManager::EnableCD()
{
    auto* player = DSGlobalPtr ? DSGlobalPtr->CDManager : nullptr;
    if (!player)
        return 0;
    player->Init(true);
    return player->is_opened_;
}

// game.asm 290418-290497, 290516-290531. Balance requires only a
// mixer. Volume and play mode additionally require an open player.
void AudManager::AssignCDVolume(f32 volume)
{
    if (DSGlobalPtr && DSGlobalPtr->CDManager && DSGlobalPtr->Mixer && DSGlobalPtr->CDManager->is_opened_)
        DSGlobalPtr->Mixer->AssignCDVolume(volume);
}

void AudManager::SetCDPlayMode(u8 mode)
{
    static_assert(offsetof(CDMan, play_mode_) == 0x14);
    auto* player = DSGlobalPtr ? DSGlobalPtr->CDManager : nullptr;
    if (player && player->is_opened_)
        player->play_mode_ = mode;
}

i32 AudManager::CDIsEnabled()
{
    static_assert(offsetof(CDMan, is_opened_) == 0xA);
    auto* player = DSGlobalPtr ? DSGlobalPtr->CDManager : nullptr;
    return player ? player->is_opened_ : 0;
}

void AudManager::AttenuateCDVolume(f32 factor)
{
    auto* mixer = DSGlobalPtr ? DSGlobalPtr->Mixer : nullptr;
    if (mixer && DSGlobalPtr->CDManager && DSGlobalPtr->CDManager->is_opened_)
        mixer->AssignCDVolume(mixer->GetCDVolume() * factor);
}

void AudManager::AssignCDBalance(f32 balance)
{
    if (DSGlobalPtr && DSGlobalPtr->Mixer)
        DSGlobalPtr->Mixer->AssignCDBalance(balance);
}

// game.asm 290571-290719. Distances are squared, and the outer test
// precedes the single-precision spill used by the inner range and gain.
void AudManager::Update3DCDMusic()
{
    const Matrix34* head = Head ? Head->GetHeadPtr() : nullptr;
    if (!head || !dword90)
        return;
    const double dx = double(head->m3.x) - dword90->x;
    const double dy = double(head->m3.y) - dword90->y;
    const double dz = double(head->m3.z) - dword90->z;
    const double squared = (dy * f32(dy) + dz * dz) + dx * f32(dx);
    if (squared >= dword74)
    {
        AttenuateCDVolume(0.0f);
        return;
    }

    const f32 distance2 = f32(squared);
    Vector3 local;
    local.Dot(*dword90, head->Inverse());
    const f32 inverse = invsqrtf_fast(distance2);
    const f32 pan = local.x * inverse;
    if (!(distance2 > dword70))
    {
        AssignCDBalance(dword44 ? 0.0f : pan);
        return;
    }

    const f32 gain = f32((double(dword74) - distance2) * dword78);
    AssignCDBalance(dword44 ? f32((1.0 - gain) * pan) : pan);
    const double direction = double(local.z) * inverse;
    AttenuateCDVolume(direction > 0 ? f32((1.0 - direction * 0.3f) * gain) : gain);
}

// game.asm 291192-291216 returns one on dispatch irrespective of the
// player's own result. Only the player writes the position outputs.
u32 AudManager::GetCDPosition(u8* track, u8* minute, u8* second, u8* frame)
{
    auto* player = DSGlobalPtr ? DSGlobalPtr->CDManager : nullptr;
    if (!player)
        return 0;
    player->GetPosition(track, minute, second, frame);
    return 1;
}
"""
