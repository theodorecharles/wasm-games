"""Open1560 bridge and simulated vehicle sound slots. Playback stays external."""

import hashlib


ASSEMBLY_DIGEST = "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c"


def _layout(old, fields):
    def replace(text):
        if text.count(old) != 1:
            raise ValueError("Unexpected Open1560 audio manager layout")
        return text.replace(old, fields)
    return replace


PORTS = {
    "mmcar/netaudiomanager.h": (
        "64219fb2b9c2ad14561abe5340c4277dd35ba2370a45eb2c8d59abf797396cac",
        _layout("    u8 gap20[0x54];", """    mmNetworkCarAudio** Cars;
    struct NetAddOnCarAudio** AddOns;
    AudSound** Engines[10];
    AudSound** Horns;
    AudSound** DieselHorns;
    AudSound** Sirens;
    AudSound** Skids;
    AudSound** Reverse;
    class mmOpponentImpactAudio** Impacts;
    i16 Capacity, AddOnCount, Count, Echo;
    u8* Used;""")),
    "mmcar/netaddoncaraudio.h": (
        "ff1e62aa8ceaf666a345f75bb0a291a34a93bc5a27cb5cc8984941652bf174ed",
        _layout("    u8 gap0[0xC];", """    class AudSound** Engines;
    char* Name;
    i16 Capacity;""")),
    "mmanim/mmbridgeaudmgr.h": (
        "443864380547f4d9696f63f749f00ab76babeb65899e05a5d3885adfdf73742a",
        _layout("    u8 gap20[0x18];", """    mmBridgeSet** Bridges;
    class AudSound** Bells;
    class AudSound** Motors;
    i16 Capacity, Count;
    u8 Active;
    u8* Used;""")),
}


def generate(assembly: str) -> str:
    if hashlib.sha256(assembly.encode()).hexdigest() != ASSEMBLY_DIGEST:
        raise ValueError("Expected supplied Open1560 assembly")
    return CPP


CPP = r"""// Based on the supplied Open1560 game.asm, GPL-3.0.
#include "arts7/camera.h"
#include "arts7/sim.h"
#include "core/string.h"
#include "data7/printer.h"
#include "memory/stub.h"
#include "mmcar/netaddoncaraudio.h"
#include "mmcar/netaudiomanager.h"
#include "mmcar/networkcaraudio.h"
#include "mmcar/opponentimpactaudio.h"
#include "mmcar/opponentsurfaceaudio.h"
#include "mmanim/bridge.h"
#include "mmanim/mmbridgeaudmgr.h"
#include "mmaudio/manager.h"
#include "mmaudio/sound.h"
#include "mmcity/cullcity.h"
#include "mmcityinfo/state.h"
#include <algorithm>
#include <cmath>
#include <cstring>
#include <initializer_list>

static_assert(sizeof(NetAudioManager) == sizeof(asNode) + 0x54);
static_assert(sizeof(NetAddOnCarAudio) == 12);

static_assert(sizeof(mmBridgeAudMgr) == sizeof(asNode) + 0x18);
static_assert(offsetof(mmBridgeSet, AnimDofs) == sizeof(asNode) + 0x40);

// game.asm 246619-247109. One bridge at a time gets the bell and motor.
mmBridgeAudMgr* MMBRIDGEAUDMGRPTR {};

mmBridgeAudMgr::mmBridgeAudMgr()
{
    if (MMBRIDGEAUDMGRPTR)
        Abortf(__assertFailed, "C:\\mm\\src\\mmanim\\mmbridgeaudmgr.c", 17, "!MMBRIDGEAUDMGRPTR");
    MMBRIDGEAUDMGRPTR = this;
    Capacity = 1;
    Count = 0;
    Active = 1;
    Bridges = new mmBridgeSet*[Capacity] {};
    Bells = new AudSound*[Capacity] {};
    Motors = new AudSound*[Capacity] {};
    Used = new u8[Capacity] {};
    auto sound = [](char* name) {
        auto* s = new AudSound(AudSound::GetFreqChange2DFlags(), 1, -1);
        s->Load(name, 0);
        s->SetVolume(0, -1);
        s->SetPriority(17);
        return s;
    };
    static char bell[] = "BRIDGEBELL", motor[] = "BRIDGEMOVE";
    for (i16 i = 0; i < Capacity; ++i)
    {
        Bells[i] = sound(bell);
        Motors[i] = sound(motor);
    }
}

mmBridgeAudMgr::~mmBridgeAudMgr()
{
    MMBRIDGEAUDMGRPTR = nullptr;
    if (!Active)
        return;
    Active = 0;
    delete[] Bridges;
    for (i16 i = 0; i < Capacity; ++i)
    {
        delete Bells[i];
        delete Motors[i];
    }
    delete[] Bells;
    delete[] Motors;
    delete[] Used;
}

i16 mmBridgeAudMgr::Add(mmBridgeSet* bridge)
{
    if (!Capacity)
        return -1;
    const bool full = Count >= Capacity;
    const i16 slot = full ? FindGreatestDistance(bridge) : FindUnusedSlot();
    if (full)
        Count = Capacity;
    if (slot < 0)
        return -1;
    Bridges[slot] = bridge;
    if (!full)
        ++Count;
    AssignSounds(slot);
    Used[slot] = 1;
    return slot;
}

void mmBridgeAudMgr::Remove(mmBridgeSet* bridge, i16 slot)
{
    if (slot < 0 || slot >= Capacity || !bridge || Bridges[slot] != bridge)
    {
        Errorf("Error in mmBridgeAudMgr::Remove()");
        return;
    }
    bridge->UnAssignSounds();
    Bridges[slot] = nullptr;
    if (--Count < 0)
        Errorf("mmBridgeAudMgr::Remove m_iNumBridgesInList already 0");
    Used[slot] = 0;
}

i16 mmBridgeAudMgr::FindGreatestDistance(mmBridgeSet* bridge)
{
    i16 farthest = 0;
    for (i16 i = 1; i < Capacity; ++i)
        if (Bridges[farthest]->MaxAudioDistSqr < Bridges[i]->MaxAudioDistSqr)
            farthest = i;
    if (!(Bridges[farthest]->MaxAudioDistSqr > bridge->MaxAudioDistSqr))
        return -1;
    Bridges[farthest]->UnAssignSounds();
    Bridges[farthest] = bridge;
    return farthest;
}

i16 mmBridgeAudMgr::FindUnusedSlot()
{
    for (i16 i = 0; i < Capacity; ++i)
        if (!Used[i])
            return i;
    Errorf("Error in mmBridgeAudMgr::FindUnusedSlot()");
    return -1;
}

void mmBridgeAudMgr::Update()
{
    for (i16 i = 0; i < Capacity; ++i)
        if (Bridges[i])
            Bridges[i]->UpdateAudio();
}

void mmBridgeAudMgr::AssignSounds(i16 slot)
{
    Bridges[slot]->SetSoundPtrs(Bells[slot], Motors[slot]);
}

// game.asm 244970-245334. startup.cpp owns the attenuation and Doppler initializers.
extern f32 dword_705E00;
f32 mmBridgeSet::s_fAudioMinDistance = 20000.f;
f32 mmBridgeSet::s_fCloserMinDistMult = 1.05f;
f32 mmBridgeSet::s_fAudioVolume = .95f;

void mmBridgeSet::CalculateDistToPlayer2()
{
    const auto delta = AnimDofs[0].field_18.m3 - CullCity()->Camera->GetCameraMatrix()->m3;
    const f32 distance = std::abs(delta.x) + std::abs(delta.y) + std::abs(delta.z);
    field_424 = field_424 == -1.f ? distance : field_420;
    field_420 = distance;
    field_41C = field_424 - distance;
    MaxAudioDistSqr = delta.Mag2();
}

void mmBridgeSet::CalculateAudioPanning()
{
    Vector3 local;
    local.Dot(AnimDofs[0].field_18.m3, CullCity()->Camera->GetCameraMatrix()->Inverse());
    Pan = field_420 > 0 ? local.x / field_420 * .2f : 0;
}

f32 mmBridgeSet::CalculateDoppler(f32 factor)
{
    return field_41C * factor * Sim()->GetUpdateDelta() + 1.f;
}

void mmBridgeSet::RampDownBridgeVolume()
{
    f32 gain = field_428;
    while (gain > 0)
    {
        gain = std::max(0.f, gain - .02f);
        Sound2->SetVolume(gain, -1);
    }
    field_428 = gain;
    Sound2->Stop();
}

void mmBridgeSet::UpdateAudio()
{
    CalculateDistToPlayer2();
    if (MaxAudioDistSqr > s_fAudioMaxDistance)
    {
        if (Sound1->IsPlaying(0))
            Sound1->Stop();
        if (Sound2->IsPlaying(0))
            Sound2->Stop();
        return;
    }
    f32 gain = (s_fAudioMaxDistance - MaxAudioDistSqr) * s_fAudioAttenuationMult;
    if (MaxAudioDistSqr >= s_fAudioMinDistance)
        gain *= s_fCloserMinDistMult;
    if (MMSTATE.AudFlags & AudManager::GetEchoOnMask())
        gain *= .5f;
    Volume = gain;
    if (AUDMGRPTR->IsStereo())
    {
        // The original mixer submits the previous pan and computes the next.
        const f32 previous = Pan;
        CalculateAudioPanning();
        Sound1->SetPan(previous, -1);
        Sound2->SetPan(previous, -1);
    }
    const f32 pitch = CalculateDoppler(dword_705E00);
    field_428 = std::clamp(gain, 0.f, 1.f);
    if (Flags & 3)
    {
        Sound1->SetVolume(std::clamp(gain * s_fAudioVolume, 0.f, 1.f), -1);
        Sound1->SetFrequency(pitch, -1);
        if (!Sound1->IsPlaying(0))
            Sound1->PlayOnce(-1, -1);
    }
    if (Flags & 1)
    {
        Sound2->SetVolume(field_428, -1);
        Sound2->SetFrequency(pitch, -1);
        if (!Sound2->IsPlaying(0))
        {
            Sound2->SetPlayPosition(0);
            Sound2->PlayLoop(-1, -1);
        }
    }
    else if (Sound2->IsPlaying(0))
        RampDownBridgeVolume();
}

// game.asm 145021-148754 and 167063-167379. NetAudioManager only mixes
// local vehicle voices. There are no transport or device calls in this unit.
NetAudioManager* NETAUDMGRPTR {};

namespace {
// The jump tables in AllocateEngine and AssignSounds have a shared order.
// Offset 2Ch (pool 1) is reserved and has no public engine number.
constexpr i16 enginePools[] = {-1, 0, 3, 5, 7, 2, 8, 6, 9, 4};
constexpr i16 defaultEngine = 2;

bool spatialAudio()
{
    return (MMSTATE.AudFlags & AudManager::GetDSound3DMask()) != 0;
}

void echoOn(AudSound* sound, f32 delay)
{
    sound->SetEffect(2);
    sound->SetDelayTime(delay);
    sound->SetEchoAttenuation(.96f);
}

void configure(AudSound* sound, i32 priority)
{
    sound->SetPriority(priority);
    echoOn(sound, .35f);
    sound->DisableEffect(2);
}

AudSound* engineSound(char* name, bool spatial, i32 priority)
{
    const auto flags = spatial ? AudSound::GetFreqChange3DFlags() : AudSound::GetFreqChange2DFlags();
    auto* sound = new AudSound(flags, 1, -1);
    sound->Load(name, 0);
    sound->SetVolume(0, -1);
    configure(sound, priority);
    return sound;
}

void assignSkid(mmNetworkCarAudio* car, AudSound* sound)
{
    auto*& old = car->Surface->Skid;
    if (old && old->IsPlaying(0))
        old->Stop();
    old = sound;
}

void assignHorn(mmNetworkCarAudio* car, AudSound* sound)
{
    if (!sound && car->Horn)
        car->Horn->Stop();
    car->Horn = sound;
    if (sound)
        sound->SetVolume(car->m_fHornVolume, -1);
}

void assignSiren(mmNetworkCarAudio* car, AudSound* sound)
{
    if (!sound && car->Siren)
        car->Siren->Stop();
    car->Siren = sound;
    if (sound)
    {
        sound->SetVolume(car->SirenVolume, -1);
        if (car->SirenActive)
            sound->PlayLoop(-1, -1);
    }
}
} // namespace

NetAudioManager::NetAudioManager()
{
    if (NETAUDMGRPTR)
        Abortf(__assertFailed, "C:\\mm\\src\\mmcar\\netaudiomanager.c", 18, "!NETAUDMGRPTR");
    NETAUDMGRPTR = this;
    const i16 channels = MMSTATE.AudNumChannels;
    Capacity = channels > 32 ? 4 : channels == 32 ? 3 : channels == 16 ? 2 : 1;
    Cars = new mmNetworkCarAudio*[Capacity] {};
    Used = new u8[Capacity] {};
    AddOns = nullptr;
    AddOnCount = Count = Echo = 0;
    for (auto& pool : Engines)
        pool = nullptr;
    Horns = DieselHorns = Sirens = Skids = Reverse = nullptr;
    Impacts = nullptr;
}

NetAudioManager::~NetAudioManager()
{
    NETAUDMGRPTR = nullptr;
    delete[] Cars;
    const auto pools = {Engines[0], Engines[1], Engines[8], Engines[9], Engines[2], Engines[3],
                        Engines[4], Engines[5], Engines[6], Engines[7], Horns, DieselHorns, Sirens, Skids};
    for (i16 i = 0; i < Capacity; ++i)
    {
        for (auto pool : pools)
            if (pool)
                delete pool[i];
        if (Impacts)
            delete Impacts[i];
        if (Reverse)
            delete Reverse[i];
    }
    for (auto pool : pools)
        delete[] pool;
    delete[] Impacts;
    delete[] Reverse;
    delete[] Used;
    for (i16 i = 0; i < AddOnCount; ++i)
        delete AddOns[i];
    delete[] AddOns;
}

i16 NetAudioManager::AddVehicle(mmNetworkCarAudio* car)
{
    if (!Capacity)
        return -1;
    const bool full = Count >= Capacity;
    const i16 slot = full ? FindGreatestDistance(car) : FindUnusedSlot();
    if (full)
        Count = Capacity;
    if (slot < 0)
        return -1;
    if (!full)
        ++Count;
    AssignSounds(car, slot);
    Cars[slot] = car;
    Used[slot] = 1;
    return slot;
}

void NetAudioManager::RemoveVehicle(mmNetworkCarAudio* car, i16 slot)
{
    if (slot < 0 || slot >= Capacity || !car || Cars[slot] != car)
    {
        Errorf("Error in NetAudioManager::RemoveVehicle");
        return;
    }
    car->DeactivateAudio();
    Cars[slot] = nullptr;
    if (--Count < 0)
        Errorf("NetAudioManager::RemoveVehicle m_iNumVehiclesInLists already 0");
    Used[slot] = 0;
}

i16 NetAudioManager::FindGreatestDistance(mmNetworkCarAudio* car)
{
    i16 farthest = 0;
    for (i16 i = 1; i < Capacity; ++i)
        if (Cars[i] && Cars[farthest]->DistanceToPlayer2 < Cars[i]->DistanceToPlayer2)
            farthest = i;
    if (!(Cars[farthest]->DistanceToPlayer2 > car->DistanceToPlayer2))
        return -1;
    Cars[farthest]->DeactivateAudio();
    Cars[farthest] = car;
    return farthest;
}

i16 NetAudioManager::FindUnusedSlot()
{
    for (i16 i = 0; i < Capacity; ++i)
        if (!Used[i])
            return i;
    Errorf("Error in NetAudioManager::FindUnusedSlot()");
    return -1;
}

f32 NetAudioManager::GetAvailableDistance()
{
    // The player siren clock samples the first occupied slot.
    for (i16 i = 0; i < Capacity; ++i)
        if (Cars[i])
            return Cars[i]->DistanceToPlayer2;
    return 10000.f;
}

void NetAudioManager::Update()
{
    const auto spatial = MMSTATE.AudFlags & AudManager::GetDSound3DMask();
    for (i16 i = 0; i < Capacity; ++i)
    {
        if (Cars[i])
            Cars[i]->UpdateAudio();
        if (!Echo && !spatial)
            continue;
        // The 1560 update list visits 38h twice, unlike the echo list.
        for (auto pool : {Skids, Reverse, Horns, DieselHorns, Engines[0], Engines[1], Engines[8],
                          Engines[9], Engines[2], Engines[6], Engines[7], Engines[4], Engines[5],
                          Engines[3], Engines[4], Sirens})
            if (pool && pool[i])
                pool[i]->Update();
    }
    if (Echo || static_cast<i16>(spatial))
        for (i16 i = 0; i < AddOnCount; ++i)
            AddOns[i]->Update();
}

void NetAudioManager::EchoOn(f32 delay)
{
    for (i16 i = 0; i < Capacity; ++i)
    {
        for (auto pool : {Skids, Reverse})
            if (pool && pool[i])
                echoOn(pool[i], delay);
        for (auto pool : {Horns, DieselHorns, Sirens, Engines[0], Engines[1], Engines[8],
                          Engines[9], Engines[2], Engines[6], Engines[7], Engines[3], Engines[4], Engines[5]})
            if (pool && pool[i])
                echoOn(pool[i], .35f);
    }
    for (i16 i = 0; i < AddOnCount; ++i)
        AddOns[i]->EchoOn(delay);
    Echo = 1;
}

void NetAudioManager::EchoOff()
{
    for (i16 i = 0; i < Capacity; ++i)
        for (auto pool : {Skids, Reverse, Horns, DieselHorns, Sirens, Engines[0], Engines[1],
                          Engines[8], Engines[9], Engines[2], Engines[6], Engines[7], Engines[3],
                          Engines[4], Engines[5]})
            if (pool && pool[i])
                pool[i]->DisableEffect(2);
    for (i16 i = 0; i < AddOnCount; ++i)
        AddOns[i]->EchoOff();
    Echo = 0;
}

void NetAudioManager::AssignSounds(mmNetworkCarAudio* car, i16 slot)
{
    const i16 id = car->m_EngineAudio.m_iSoundIndex;
    if (id == -1)
    {
        AssignAddOnSounds(car, slot);
        return;
    }
    if (car->m_bFlags & 4)
    {
        car->SirenMode = slot == 1 || slot == 3;
        Sirens[slot]->ActiveSound = car->SirenMode;
    }
    const bool fallback = id < 1 || id > 9;
    auto* engine = Engines[enginePools[fallback ? defaultEngine : id]][slot];
    if (engine->IsPlaying(0))
    {
        if (fallback || id == 4)
            Errorf("NetAudioManager::AssignSounds sound not stopped major error!");
        else
            Errorf("NetAudioManager::AssignSounds no sounds stopped major error!");
        return;
    }
    if (id == 2 && Sirens && Sirens[slot]->IsPlaying(0))
    {
        Errorf("NetAudioManager::AssignSounds police siren not stopped major error!");
        return;
    }
    car->m_EngineAudio.SetSoundPtr(engine);
    assignSkid(car, Skids[slot]);
    if (id == 7)
        car->Reverse = Reverse[slot];
    car->Impact = Impacts[slot];
    assignHorn(car, (id == 7 ? DieselHorns : Horns)[slot]);
    if (id == 2 && (car->m_bFlags & 4))
        assignSiren(car, Sirens[slot]);
    if (fallback)
        engine->SetPriority(18);
}

void NetAudioManager::AssignAddOnSounds(mmNetworkCarAudio* car, i16 slot)
{
    const i16 index = car->m_EngineAudio.AddOnIndex;
    if (index < 0 || index >= AddOnCount || !AddOns[index]->AssignSounds(car, slot))
    {
        Errorf("NetAudioManager::AssignAddOnSounds custom engine not found");
        AllocateEngine(defaultEngine);
        // Original fallback selects 28h even though it requested 34h.
        // Ensure the sedan and regular horn exist on an add-on-only grid.
        if (!Engines[0])
            AllocateEngine(static_cast<i16>(1));
        if (!Horns)
            AllocateHorn(0);
        auto* engine = Engines[0][slot];
        if (engine->IsPlaying(0))
        {
            Errorf("NetAudioManager::AssignAddOnSounds sound not  stopped for default major error!");
            return;
        }
        car->m_EngineAudio.SetSoundPtr(engine);
        assignSkid(car, Skids[slot]);
        car->Impact = Impacts[slot];
        assignHorn(car, Horns[slot]);
        engine->SetPriority(18);
        return;
    }
    const bool heavy = (car->m_bFlags & 3) != 0;
    if (heavy)
        car->Reverse = Reverse[slot];
    assignHorn(car, (heavy ? DieselHorns : Horns)[slot]);
    assignSkid(car, Skids[slot]);
    car->Impact = Impacts[slot];
    if (car->m_bFlags & 4)
        assignSiren(car, Sirens[slot]);
}

void NetAudioManager::AllocateEngine(i16 id)
{
    static char names[][16] = {"", "ENGINESEDAN1", "MUSTANGDRIVE", "VWDRIVE", "BUSDRIVE",
                               "TRUCKDRIVE", "PNEUSDRIVE", "FREIGHTDRIVE", "RACECARDRIVE", "BULLETDRIVE"};
    if (id < 1 || id > 9)
    {
        Errorf("NetAudioManager::AllocateEngines No sample for %d engine index", id);
        id = defaultEngine;
    }
    auto& pool = Engines[enginePools[id]];
    if (!pool)
        pool = AllocateEngine(names[id]);
}

AudSound** NetAudioManager::AllocateEngine(char* name)
{
    auto** pool = new AudSound*[Capacity];
    for (i16 i = 0; i < Capacity; ++i)
        pool[i] = engineSound(name, spatialAudio(), 18);
    return pool;
}

i16 NetAudioManager::AllocateAddOnEngine(char* name)
{
    if (AddOnCount && !AddOns)
        Abortf(__assertFailed, "C:\\mm\\src\\mmcar\\netaudiomanager.c", 1088, "m_ppAddOnCarAudio");
    if (!AddOnCount && AddOns)
        Abortf(__assertFailed, "C:\\mm\\src\\mmcar\\netaudiomanager.c", 1100, "!m_ppAddOnCarAudio");
    for (i16 i = 0; i < AddOnCount; ++i)
        if (std::strcmp(AddOns[i]->Name, name) == 0)
            return i;
    auto** grown = new NetAddOnCarAudio*[AddOnCount + 1];
    for (i16 i = 0; i < AddOnCount; ++i)
        grown[i] = AddOns[i];
    delete[] AddOns;
    AddOns = grown;
    AddOns[AddOnCount] = new NetAddOnCarAudio(name, Capacity);
    return AddOnCount++;
}

void NetAudioManager::AllocateReverseBeep()
{
    if (Reverse)
        return;
    Reverse = new AudSound*[Capacity];
    static char name[] = "Freightreverse";
    for (i16 i = 0; i < Capacity; ++i)
    {
        const auto flags = spatialAudio() ? AudSound::Get3DFlags() : AudSound::GetFreqChange2DFlags();
        auto* s = Reverse[i] = new AudSound(flags, 1, -1);
        s->Load(name, 0);
        configure(s, 20);
    }
}

void NetAudioManager::AllocateHorn(i16 heavy)
{
    const auto flags = spatialAudio() ? AudSound::Get3DFlags() : AudSound::GetFreqChange2DFlags();
    auto& horns = heavy ? DieselHorns : Horns;
    if (horns)
        return;
    horns = new AudSound*[Capacity];
    static char diesel[] = "DIESELHORN", regular[] = "HORNLOOP1";
    for (i16 i = 0; i < Capacity; ++i)
    {
        auto* s = horns[i] = new AudSound(flags, 1, -1);
        s->Load(heavy ? diesel : regular, 0);
        configure(s, 20);
    }
}

void NetAudioManager::AllocateSkids()
{
    if (Skids)
        return;
    Skids = new AudSound*[Capacity];
    const auto flags = spatialAudio() ? AudSound::Get3DFlags() : AudSound::Get2DFlags();
    static char snow[][20] = {"Snowskid", "Tireskid1"};
    static char rain[][20] = {"Grassskidwet", "Skidcobble", "Skidflagstone1", "Wetskid"};
    static char dry[][20] = {"Surfacegrassskid", "Skidcobble", "Skidflagstone1", "Tireskid1"};
    for (i16 i = 0; i < Capacity; ++i)
    {
        const bool snowy = MMSTATE.Weather == mmWeather::Snow;
        auto names = snowy ? snow : MMSTATE.Weather == mmWeather::Rain ? rain : dry;
        const i32 layers = snowy ? 2 : 4;
        auto* s = Skids[i] = new AudSound(flags, layers, -1);
        for (i32 layer = 0; layer < layers; ++layer)
            s->Load(names[layer], layer);
        s->ActiveSound = snowy ? 0 : 3;
        configure(s, 14);
    }
}

void NetAudioManager::AllocateImpacts()
{
    if (Impacts)
        return;
    Impacts = new mmOpponentImpactAudio*[Capacity];
    for (i16 i = 0; i < Capacity; ++i)
        Impacts[i] = new mmOpponentImpactAudio;
}

void NetAudioManager::AllocatePoliceSiren()
{
    if (Sirens)
        return;
    Sirens = new AudSound*[Capacity];
    const auto flags = spatialAudio() ? AudSound::Get3DFlags() : AudSound::GetFreqChange2DFlags();
    static char names[][24] = {"Police2sirenloop", "Police1fastsirenloop", "Police2hilowloop", "Police1whailerloop"};
    for (i16 i = 0; i < Capacity; ++i)
    {
        auto* s = Sirens[i] = new AudSound(flags, 4, -1);
        for (i32 layer = 0; layer < 4; ++layer)
            s->Load(names[layer], layer);
        s->SetVolume(0, -1);
        configure(s, 19);
    }
}

NetAddOnCarAudio::NetAddOnCarAudio(char* name, i16 capacity)
    : Engines(new AudSound*[capacity]), Name(arts_strdup(name)), Capacity(capacity)
{
    for (i16 i = 0; i < Capacity; ++i)
        Engines[i] = engineSound(name, false, 13);
}

NetAddOnCarAudio::~NetAddOnCarAudio()
{
    for (i16 i = 0; i < Capacity; ++i)
        delete Engines[i];
    delete[] Engines;
    arts_free(Name);
}

i32 NetAddOnCarAudio::AssignSounds(mmNetworkCarAudio* car, i16 slot)
{
    if (!Engines || !Engines[slot])
        return 0;
    Engines[slot]->SetPriority(18);
    car->m_EngineAudio.SetSoundPtr(Engines[slot]);
    return 1;
}

void NetAddOnCarAudio::EchoOn(f32 delay)
{
    for (i16 i = 0; i < Capacity; ++i)
        if (Engines[i])
            echoOn(Engines[i], delay);
}

void NetAddOnCarAudio::EchoOff()
{
    for (i16 i = 0; i < Capacity; ++i)
        if (Engines[i])
            Engines[i]->DisableEffect(2);
}

void NetAddOnCarAudio::Update()
{
    for (i16 i = 0; i < Capacity; ++i)
        if (Engines[i])
            Engines[i]->Update();
}
"""
