"""Open1560 vehicle and pedestrian sound ownership and slot management."""

from hashlib import sha256
import re


def _layout(text, old, fields):
    node = '#include "arts7/node.h"'
    if text.count(old) != 1 or text.count(node) != 1:
        raise ValueError("unexpected AI audio manager layout")
    return text.replace(node, node + '\n#include "vector7/random.h"').replace(old, fields)


def _vehicle(text):
    gap = '    u8 gap20[0x1E4];'
    if text.count(gap) != 1:
        raise ValueError("unexpected vehicle audio layout")
    return _layout(text.replace(gap, ''), '    offset_field(0x118, f32*, PlayerSpeed);', """\
    aiVehicleAmbient** Ambients;
    aiVehicleOpponent** Opponents;
    aiVehiclePolice** Police;
    struct AddOnCarAudio** AddOns;
    // Banks at 0x30..0x78. Siren, effect, engine variants (2..13),
    // skid, horn, ambient voice, reverse and police voice.
    AudSound** Sounds[19];
    class mmOpponentImpactAudio** Impacts;
    i16 Capacity, Count, EchoActive, AddOnCount;
    u8 gap88[2], Active, gap8B;
    u8* Used;
    char LastVoice[100];
    f32 ValueF4, ValueF8, ValueFC, Value100, Value104;
    f32 VoiceElapsed, Value10C, Value110, VoiceDelay;
    f32* PlayerSpeed;
    Random Rng;""")


def _pedestrian(text):
    return _layout(text, '    u8 gap20[0x100];', """\
    aiPedestrian** Peds;
    class AudSound** Voices;
    Random Rng;
    i16 Capacity, Count;
    u8 Active, gap115[3];
    u8* Used;
    f32 Elapsed;""")


def _addon(text):
    gap = '    u8 gap0[0xC];'
    if text.count(gap) != 1:
        raise ValueError("unexpected add-on audio layout")
    return text.replace(gap, """    AudSound** Engines;
    char* Name;
    i16 Capacity;
    u8 gapA[2];""")


PORTS = {
    "mmai/addoncaraudio.h": ("3d74b756c643adff774c2ad943cefd8e587e3cb789535fa63b1c4506afbd7b28", _addon),
    "mmai/aiaudiomanager.h": ("8cefe9c4b6c92ddaa2e780361342636ad003818b3061ae655adc08eada3059c7", _vehicle),
    "mmai/aipedaudiomanager.h": ("26913cf9abe80b799987ed2b8ea6b4c832a9d7acf89d479651934683da087181", _pedestrian),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("unexpected AI audio assembly")
    result = CORE + BANKS + REPLACEMENT + ENGINE
    for vehicle, table, mismatch, underflow in (
        ("aiVehicleAmbient", "Ambients", "asc_638270", "asc_6382AC"),
        ("aiVehicleOpponent", "Opponents", "asc_6382EC", "asc_63832C"),
        ("aiVehiclePolice", "Police", "asc_63836C", "asc_6383AC"),
    ):
        result += (VEHICLE.replace("$Vehicle", vehicle).replace("$Table", table)
                   .replace("$Mismatch", mismatch).replace("$Underflow", underflow))
    literals = dict(re.findall(r"^(asc_63[89][0-9A-F]{3}) db '([^']+)',0$", assembly, re.M))
    for label in set(re.findall(r"asc_[0-9A-F]+", result)):
        if label not in literals:
            raise ValueError(f"unexpected AI audio string {label}")
        result = result.replace(label, literals[label])
    return result


VEHICLE = r"""
i16 aiAudioManager::AddVehicle($Vehicle* vehicle)
{
    if (!Capacity)
        return -1;
    i16 slot;
    if (Count >= Capacity)
    {
        slot = FindGreatestDistance(vehicle);
        Count = Capacity;
        if (slot == -1)
            return -1;
        $Table[slot] = vehicle;
    }
    else
    {
        slot = FindUnusedSlot();
        $Table[slot] = vehicle;
        ++Count;
    }
    AssignSounds(vehicle, slot);
    Used[slot] = 1;
    return slot;
}

void aiAudioManager::RemoveVehicle($Vehicle* vehicle, i16 slot)
{
    if ($Table[slot] != vehicle)
    {
        Errorf("$Mismatch");
        return;
    }
    vehicle->UnAssignSounds();
    $Table[slot] = nullptr;
    Used[slot] = 0;
    if (--Count < 0)
        Errorf("$Underflow");
}
"""


CORE = r"""
#include <ctime>
#include <cstdio>
#include <cstring>
#include "core/string.h"
#include "mmai/addoncaraudio.h"
#include "mmai/aiMap.h"
#include "mmcar/car.h"
#include "mmaudio/manager.h"
#include "arts7/sim.h"
#include "data7/printer.h"
#include "mmai/aiaudiomanager.h"
#include "mmai/aipedaudiomanager.h"
#include "mmai/aiPedestrian.h"
#include "mmai/aiVehicleAmbient.h"
#include "mmai/aiVehicleOpponent.h"
#include "mmai/aiVehiclePolice.h"
#include "mmaudio/sound.h"
#include "mmcar/opponentimpactaudio.h"
#include "mmcar/policecaraudio.h"
#include "mmcityinfo/state.h"

aiAudioManager* AIAUDMGRPTR = nullptr;
aiPedAudioManager* AIPEDAUDMGRPTR = nullptr;

aiAudioManager::aiAudioManager()
{
    if (AIAUDMGRPTR)
        Abortf(__assertFailed, "C:\\mm\\src\\mmai\\aiaudiomanager.c", 32, "asc_638218");
    AIAUDMGRPTR = this;
    Ambients = nullptr;
    Opponents = nullptr;
    Police = nullptr;
    AddOns = nullptr;
    Count = EchoActive = AddOnCount = 0;
    ValueF4 = ValueF8 = ValueFC = Value100 = Value10C = Value110 = 0.0f;
    Value104 = 0.0f;
    switch (MMSTATE.AudNumChannels)
    {
    case 16: Capacity = 2; break;
    case 32: Capacity = 3; break;
    case 64: Capacity = 4; break;
    default: Capacity = 1; break;
    }
    Active = 1;
    Used = new u8[Capacity]{};
    for (auto& bank : Sounds)
        bank = nullptr;
    Impacts = nullptr;
    std::memset(LastVoice, 0, sizeof(LastVoice));
    VoiceElapsed = 20.0f;
    VoiceDelay = -1000.0f;
}

aiAudioManager::~aiAudioManager()
{
    AIAUDMGRPTR = nullptr;
    if (!Capacity || !Active)
        return;
    Active = 0;
    delete[] Ambients;
    delete[] Opponents;
    delete[] Police;
    // Maintain the original interleaved release order, including the impact pool at 0x7c.
    AudSound** banks[] = {Sounds[0], Sounds[18], Sounds[1], Sounds[2], Sounds[3], Sounds[4],
        Sounds[12], Sounds[13], Sounds[5], Sounds[6], Sounds[7], Sounds[8], Sounds[9],
        Sounds[10], Sounds[11], Sounds[14], Sounds[15], Sounds[16], Sounds[17]};
    for (i16 i = 0; i < Capacity; ++i)
    {
        for (int k = 0; k < 19; ++k)
        {
            if (k == 16 && Impacts)
                delete Impacts[i];
            if (banks[k])
                delete banks[k][i];
        }
    }
    for (int k = 0; k < 19; ++k)
    {
        if (k == 16)
            delete[] Impacts;
        delete[] banks[k];
    }
    delete[] Used;
    // Repair the inverted signed branch at 440738. This manager constructs
    // and owns the banks. EngineAudioOpponent receives only the numeric index
    // (4858B6), then borrows a per-slot sound from GetEngineSoundPtr.
    for (i16 i = 0; i < AddOnCount; ++i)
        delete AddOns[i];
    delete[] AddOns;
}

void aiAudioManager::AllocateAmbients()
{
    if (Ambients)
        return;
    Ambients = new aiVehicleAmbient*[Capacity]{};
    AllocateImpacts();
    AllocateHorns();
    AllocateVoices();
}

void aiAudioManager::AllocateOpponents()
{
    if (Opponents)
        return;
    Opponents = new aiVehicleOpponent*[Capacity]{};
    AllocateImpacts();
    AllocateSkids();
}

i16 aiAudioManager::FindUnusedSlot()
{
    for (i16 i = 0; i < Capacity; ++i)
        if (!Used[i])
            return i;
    Errorf("asc_638430");
    return -1;
}

i16 aiAudioManager::GetClosestCop()
{
    if (!Police)
        return -1;
    i16 closest = 0;
    for (i16 i = 0; i < Capacity; ++i)
    {
        if (!Police[i])
        {
            if (closest == i)
                closest = -1;
        }
        else if (!Police[i]->GetCarAudioPtr()->SirenActive)
            closest = -1;
        else
        {
            if (closest == -1)
                closest = i;
            const f32 distance = Police[i]->GetDistanceToPlayer2();
            if (Police[closest]->GetDistanceToPlayer2() > distance)
                closest = i;
        }
    }
    return closest;
}

i16 aiAudioManager::QueueInCopVoice(f32 delay)
{
    if (VoiceDelay != -1000.0f)
        return 0;
    i16 closest = GetClosestCop();
    if (closest == -1 || Police[closest]->GetDistanceToPlayer2() > 4000.0f)
        return 0;
    VoiceDelay = delay;
    return 1;
}

aiPedAudioManager::aiPedAudioManager()
{
    if (AIPEDAUDMGRPTR)
        Abortf(__assertFailed, "C:\\mm\\src\\mmai\\aipedaudiomanager.c", 19, "asc_639204");
    AIPEDAUDMGRPTR = this;
    Peds = nullptr;
    Voices = nullptr;
    Used = nullptr;
    Count = 0;
    Elapsed = 0.0f;
    switch (MMSTATE.AudNumChannels)
    {
    case 16: Capacity = 1; break;
    case 32: Capacity = 2; break;
    case 64: Capacity = 3; break;
    default: Capacity = 0; break;
    }
    Active = 1;
    if (!Capacity)
        return;
    Peds = new aiPedestrian*[Capacity]{};
    Voices = new AudSound*[Capacity]{};
    Used = new u8[Capacity]{};
    Rng.Seed(static_cast<i32>(std::time(nullptr)));
    Elapsed = Rng.Number() * 2.0f;
    for (i16 i = 0; i < Capacity; ++i)
    {
        const bool reduced = static_cast<i32>(MMSTATE.GameMode) || MMSTATE.NetworkStatus;
        const i32 count = reduced ? 2 : 6;
        static char full[][16] = {"asc_639238", "asc_639244", "asc_639250", "asc_63925C", "asc_639268", "asc_639274"};
        static char small[][16] = {"asc_639280", "asc_63928C"};
        Voices[i] = new AudSound(AudSound::Get2DFlags(), count, -1);
        for (i32 j = 0; j < count; ++j)
            Voices[i]->Load(reduced ? small[j] : full[j], j);
        Voices[i]->SetVolume(0.0f, -1);
        Voices[i]->SetPriority(11);
    }
}

aiPedAudioManager::~aiPedAudioManager()
{
    AIPEDAUDMGRPTR = nullptr;
    if (!Active)
        return;
    Active = 0;
    delete[] Peds;
    for (i16 i = 0; i < Capacity; ++i)
        delete Voices[i];
    delete[] Voices;
    delete[] Used;
}

i16 aiPedAudioManager::Add(aiPedestrian* ped)
{
    if (!Capacity)
        return -1;
    i16 slot;
    if (Count >= Capacity)
    {
        slot = FindGreatestDistance(ped);
        Count = Capacity;
        if (slot == -1)
            return -1;
        Peds[slot] = ped;
    }
    else
    {
        slot = FindUnusedSlot();
        Peds[slot] = ped;
        ++Count;
    }
    AssignSounds(slot);
    Used[slot] = 1;
    return slot;
}

void aiPedAudioManager::Remove(aiPedestrian* ped, i16 slot)
{
    if (Peds[slot] != ped)
    {
        Errorf("asc_639298");
        return;
    }
    ped->UnAssignSounds();
    Peds[slot] = nullptr;
    if (--Count < 0)
        Errorf("asc_6392C0");
    Used[slot] = 0;
}

i16 aiPedAudioManager::FindGreatestDistance(aiPedestrian* ped)
{
    i16 farthest = 0;
    for (i16 i = 1; i < Capacity; ++i)
        if (Peds[farthest]->Distance < Peds[i]->Distance)
            farthest = i;
    if (Peds[farthest]->Distance > ped->Distance)
    {
        Peds[farthest]->UnAssignSounds();
        Peds[farthest] = ped;
        return farthest;
    }
    return -1;
}

i16 aiPedAudioManager::FindUnusedSlot()
{
    for (i16 i = 0; i < Capacity; ++i)
        if (!Used[i])
            return i;
    Errorf("asc_6392F8");
    return -1;
}

void aiPedAudioManager::AssignSounds(i16 slot)
{
    Peds[slot]->SetVoiceSoundPtr(Voices[slot]);
}

void aiPedAudioManager::Update()
{
    for (i16 i = 0; i < Capacity; ++i)
        if (Peds[i])
            Peds[i]->UpdateAudio();
    Elapsed += Sim()->GetUpdateDelta();
    if (Elapsed > 2.0f)
        Elapsed = 0.0f;
}
"""


BANKS = r"""
namespace {
bool useSpatialAudio()
{
    return (AudManager::GetDSound3DMask() & MMSTATE.AudFlags) != 0;
}

void enableBankEcho(AudSound* sound, f32 delay)
{
    sound->SetEffect(2);
    sound->SetDelayTime(delay);
    sound->SetEchoAttenuation(0.96f);
}

void configureBank(AudSound* sound, i32 priority)
{
    sound->SetPriority(priority);
    enableBankEcho(sound, 0.35f);
    sound->DisableEffect(2);
}
}

void aiAudioManager::AllocatePolice()
{
    if (Police)
        return;
    Police = new aiVehiclePolice*[Capacity]{};
    AllocateImpacts();
    AllocateSkids();
    AllocateCopVoice();
    if (!Sounds[0])
        Sounds[0] = new AudSound*[Capacity]{};
    if (!Sounds[1])
        Sounds[1] = new AudSound*[Capacity]{};
    for (i16 i = 0; i < Capacity; ++i)
    {
        static char sirens[][32] = {"asc_638B3C", "asc_638B50", "asc_638B68", "asc_638B7C"};
        static char explosion[] = "asc_638B90";
        auto& siren = Sounds[0][i];
        siren = new AudSound(useSpatialAudio() ? AudSound::Get3DFlags() : AudSound::GetFreqChange2DFlags(), 4, -1);
        for (i32 j = 0; j < 4; ++j)
        {
            siren->Load(sirens[j], j);
            siren->SetVolume(0.0f, -1);
        }
        configureBank(siren, 19);
        auto& effect = Sounds[1][i];
        effect = new AudSound(useSpatialAudio() ? AudSound::Get3DFlags() : AudSound::Get2DFlags(), 1, -1);
        effect->Load(explosion, 0);
        effect->SetVolume(0.0f, -1);
        effect->SetPriority(19);
    }
}

void aiAudioManager::AllocateSkids()
{
    const auto flags = useSpatialAudio() ? AudSound::Get3DFlags() : AudSound::Get2DFlags();
    auto& skids = Sounds[14];
    if (skids)
        return;
    skids = new AudSound*[Capacity]{};
    for (i16 i = 0; i < Capacity; ++i)
    {
        static char wet[][24] = {"asc_638B9C", "asc_638BAC", "asc_638BB8", "asc_638BC8"};
        static char snow[][24] = {"asc_638BD0", "asc_638BDC"};
        static char dry[][24] = {"asc_638BE8", "asc_638BFC", "asc_638C08", "asc_638C18"};
        auto* names = MMSTATE.Weather == mmWeather::Rain ? wet : MMSTATE.Weather == mmWeather::Snow ? snow : dry;
        const i32 count = names == snow ? 2 : 4;
        skids[i] = new AudSound(flags, count, -1);
        for (i32 j = 0; j < count; ++j)
            skids[i]->Load(names[j], j);
        configureBank(skids[i], 14);
    }
}

void aiAudioManager::AllocateImpacts()
{
    if (Impacts)
        return;
    Impacts = new mmOpponentImpactAudio*[Capacity]{};
    for (i16 i = 0; i < Capacity; ++i)
        Impacts[i] = new mmOpponentImpactAudio;
}

void aiAudioManager::AllocateHorns()
{
    const bool spatial = (AudManager::GetDSound3DMask() & MMSTATE.AudFlags & 0xFFFF) != 0;
    const auto flags = spatial ? AudSound::Get3DFlags() : AudSound::GetFreqChange2DFlags();
    auto& horns = Sounds[15];
    if (horns)
        return;
    horns = new AudSound*[Capacity]{};
    for (i16 i = 0; i < Capacity; ++i)
    {
        static char first[][24] = {"asc_638C44", "asc_638C50", "asc_638C5C", "asc_638C68"};
        static char rest[][24] = {"asc_638C74", "asc_638C84", "asc_638C90"};
        horns[i] = new AudSound(flags, 4, -1);
        horns[i]->Load(first[i < 3 ? i : 3], 0);
        for (i32 j = 1; j < 4; ++j)
            horns[i]->Load(rest[j - 1], j);
        if (spatial)
            horns[i]->SetRamp(5000.0f, 10000000.0f);
        configureBank(horns[i], 20);
    }
}

void aiAudioManager::AllocateVoices()
{
    const bool spatial = (AudManager::GetDSound3DMask() & MMSTATE.AudFlags & 0xFFFF) != 0;
    const auto flags = spatial ? AudSound::Get3DFlags() : AudSound::Get2DFlags();
    auto& voices = Sounds[16];
    if (voices)
        return;
    voices = new AudSound*[Capacity]{};
    for (i16 i = 0; i < Capacity; ++i)
    {
        static char names[][24] = {"asc_638C98", "asc_638CA4", "asc_638CB4", "asc_638CC8",
                                   "asc_638CD4", "asc_638CE4", "asc_638CEC"};
        constexpr int order[] = {0, 1, 2, 6, 3, 4, 5};
        voices[i] = new AudSound(flags, 7, -1);
        for (i32 j = 0; j < 7; ++j)
            voices[i]->Load(names[j], order[j]);
        if (spatial)
            voices[i]->SetRamp(5000.0f, 10000000.0f);
        configureBank(voices[i], 20);
    }
}

void aiAudioManager::AllocateReverseBeep()
{
    const auto flags = useSpatialAudio() ? AudSound::GetFreqChange3DFlags() : AudSound::GetFreqChange2DFlags();
    auto& reverse = Sounds[17];
    if (reverse)
        return;
    reverse = new AudSound*[Capacity]{};
    for (i16 i = 0; i < Capacity; ++i)
    {
        static char name[] = "asc_638E64";
        reverse[i] = new AudSound(flags, 1, -1);
        reverse[i]->Load(name, 0);
        configureBank(reverse[i], 20);
    }
}

void aiAudioManager::AllocateCopVoice()
{
    const auto flags = useSpatialAudio() ? AudSound::Get3DFlags() : AudSound::Get2DFlags();
    auto& voices = Sounds[18];
    if (voices)
        return;
    voices = new AudSound*[Capacity]{};
    for (i16 i = 0; i < Capacity; ++i)
        voices[i] = new AudSound(flags, 1, -1);
}

char* aiAudioManager::CatName(char* prefix, i32 count, i32 offset)
{
    char* name = new char[sizeof(LastVoice)];
    const f32 range = count * 0.01f;
    Rng.Seed(static_cast<i32>(std::time(nullptr)));
    const auto pick = static_cast<i32>(Rng.Number() * range * -100.0f);
    i16 index = static_cast<i16>(offset - pick + 1);
    std::snprintf(name, sizeof(LastVoice) - 4, "%s%02d", prefix, index);
    if (count > 1 && !std::strcmp(LastVoice, name))
    {
        index = static_cast<i16>(index + 1 - offset);
        if (index > count)
            index = 1;
        std::snprintf(name, sizeof(LastVoice) - 4, "%s%02d", prefix, static_cast<i16>(index + offset));
    }
    std::strcpy(LastVoice, name);
    std::strcat(name, "asc_638C3C");
    return name;
}

void aiAudioManager::LoadCopVoice()
{
    VoiceDelay = -1000.0f;
    if (VoiceElapsed < 10.0f || !Sounds[18])
        return;
    static char first[] = "asc_638C24";
    static char second[] = "asc_638C2C";
    Rng.Seed(static_cast<i32>(std::time(nullptr)));
    char* name = Rng.Number() * 0.1f <= 0.05f ? CatName(first, 20, 0) : CatName(second, 23, 0);
    if (!name)
        return;
    for (i16 i = 0; i < Capacity; ++i)
    {
        auto* voice = Sounds[18][i];
        if (voice)
        {
            voice->Load(name, 0);
            configureBank(voice, 20);
        }
    }
    VoiceElapsed = 0.0f;
    delete[] name;
}

i16 aiAudioManager::PlayCopVoice()
{
    const i16 closest = GetClosestCop();
    if (closest == -1 || Police[closest]->GetDistanceToPlayer2() > 4000.0f)
        return 0;
    Police[closest]->PlayVoice();
    return 1;
}

void aiAudioManager::EchoOn(f32 delay)
{
    if (AddOns)
        for (i16 i = 0; i < AddOnCount; ++i)
            AddOns[i]->EchoOn(delay);
    constexpr int variable[] = {0, 18, 14, 15, 16, 17};
    constexpr int fixed[] = {2, 3, 12, 13, 4, 5, 9, 10, 8};
    for (i16 i = 0; i < Capacity; ++i)
    {
        for (int k : variable)
            if (Sounds[k])
                enableBankEcho(Sounds[k][i], delay);
        for (int k : fixed)
            if (Sounds[k])
                enableBankEcho(Sounds[k][i], 0.35f);
    }
    EchoActive = 1;
}

void aiAudioManager::EchoOff()
{
    for (i16 i = 0; i < AddOnCount; ++i)
        AddOns[i]->EchoOff();
    constexpr int order[] = {0, 18, 14, 15, 16, 17, 2, 3, 4, 12, 13, 5, 10, 11, 6, 7, 8, 9};
    for (i16 i = 0; i < Capacity; ++i)
        for (int k : order)
            if (Sounds[k])
                Sounds[k][i]->DisableEffect(2);
    EchoActive = 0;
}

void aiAudioManager::Update()
{
    const i16 size = Capacity;
    const i16 extra = AddOnCount;
    const bool spatial = useSpatialAudio();
    if ((EchoActive || spatial) && AddOns)
        for (i16 j = 0; j < extra; ++j)
            AddOns[j]->Update();
    for (i16 i = 0; i < size; ++i)
    {
        if (Ambients && Ambients[i])
            Ambients[i]->UpdateAudio();
        if (Opponents && Opponents[i])
            Opponents[i]->UpdateAudio();
        if (Police && Police[i])
            Police[i]->UpdateAudio();
        if (EchoActive && !spatial)
        {
            constexpr int order[] = {0, 18, 14, 15, 16, 17, 2, 3, 4, 12, 13, 5, 6, 7, 8, 9, 10, 11};
            for (int k : order)
                if (Sounds[k])
                    Sounds[k][i]->Update();
        }
    }
    const f32 step = Sim()->GetUpdateDelta();
    ValueF4 += step;
    ValueF8 += step;
    ValueFC += step;
    if (VoiceDelay != -1000.0f)
    {
        VoiceDelay -= step;
        if (VoiceDelay <= 0.0f && *PlayerSpeed <= 1.0f)
        {
            PlayCopVoice();
            VoiceDelay = -1000.0f;
        }
    }
    Value10C += step;
    VoiceElapsed += step;
    if (Value10C < 0.0f)
        Value10C = 0.0f;
    Value110 += step;
    if (ValueF4 > 1.5f)
        ValueF4 = 0.0f;
    if (ValueFC > 11.0f)
        ValueFC = 0.0f;
    if (Value110 > 2.0f)
        Value110 = 0.0f;
    const f32 speed = AIMAP.PlayerCar ? AIMAP.PlayerCar->Sim.Speed : 0.0f;
    Value100 = speed > 5.0f ? Value100 + step : 0.0f;
    Value104 = speed < 25.0f ? Value104 + step : 0.0f;
}
"""


REPLACEMENT = r"""
i16 aiAudioManager::UnassignFurthestAmbient()
{
    if (!Ambients)
        return -1;
    i16 farthest = -1;
    for (i16 i = 0; i < Capacity; ++i)
        if (Ambients[i] && (farthest == -1 || Ambients[i]->DistToPlayer2 > Ambients[farthest]->DistToPlayer2))
            farthest = i;
    if (farthest != -1)
    {
        Ambients[farthest]->UnAssignSounds();
        Ambients[farthest] = nullptr;
    }
    return farthest;
}

i16 aiAudioManager::UnassignFurthestOpponent()
{
    if (!Opponents)
        return -1;
    i16 farthest = -1;
    for (i16 i = 0; i < Capacity; ++i)
    {
        if (!Opponents[i])
            continue;
        if (farthest == -1)
            farthest = i;
        const f32 distance = Opponents[i]->GetDistanceToPlayer2();
        if (Opponents[farthest]->GetDistanceToPlayer2() < distance)
            farthest = i;
    }
    if (farthest != -1)
    {
        Opponents[farthest]->UnAssignSounds();
        Opponents[farthest] = nullptr;
    }
    return farthest;
}

i16 aiAudioManager::FindGreatestDistance(aiVehicleAmbient* vehicle)
{
    i16 farthest = 0;
    for (i16 i = 0; i < Capacity; ++i)
    {
        if (Ambients[i])
        {
            const f32 distance = Ambients[i]->DistToPlayer2;
            if (Police && Police[farthest])
            {
                if (Police[farthest]->GetDistanceToPlayer2() < distance)
                    farthest = i;
            }
            else if (Ambients[farthest]->DistToPlayer2 < distance)
                farthest = i;
        }
        else if (Opponents && Opponents[i])
        {
            if (farthest == i && ++farthest >= Capacity)
                farthest = 0;
        }
        else if (Ambients[farthest])
        {
            if (Police[i]->GetDistanceToPlayer2() > Ambients[farthest]->DistToPlayer2 &&
                !Police[i]->GetAudioPtr()->SirenActive)
                farthest = i;
        }
        else if (Police[farthest])
        {
            const f32 distance = Police[i]->GetDistanceToPlayer2();
            if (Police[farthest]->GetDistanceToPlayer2() < distance && !Police[i]->GetAudioPtr()->SirenActive)
                farthest = i;
        }
    }
    if (Police && Police[farthest])
    {
        if (Police[farthest]->GetDistanceToPlayer2() > vehicle->DistToPlayer2)
        {
            Police[farthest]->UnAssignSounds();
            Police[farthest] = nullptr;
            return farthest;
        }
    }
    else if (Ambients[farthest] && Ambients[farthest]->DistToPlayer2 > vehicle->DistToPlayer2)
    {
        Ambients[farthest]->UnAssignSounds();
        Ambients[farthest] = nullptr;
        return farthest;
    }
    return -1;
}

i16 aiAudioManager::FindGreatestDistance(aiVehicleOpponent* vehicle)
{
    for (i16 i = 0; i < Capacity; ++i)
    {
        if (!Opponents[i])
        {
            const i16 slot = UnassignFurthestAmbient();
            if (slot != -1)
                return slot;
            break;
        }
    }
    i16 farthest = 0;
    for (i16 i = 0; i < Capacity; ++i)
    {
        if (Opponents[i])
        {
            const f32 distance = Opponents[i]->GetDistanceToPlayer2();
            const f32 previous = Police && Police[farthest] ? Police[farthest]->GetDistanceToPlayer2()
                                                           : Opponents[farthest]->GetDistanceToPlayer2();
            if (previous < distance)
                farthest = i;
        }
        else
        {
            const f32 distance = Police[i]->GetDistanceToPlayer2();
            const f32 previous = Opponents[farthest] ? Opponents[farthest]->GetDistanceToPlayer2()
                                                    : Police[farthest]->GetDistanceToPlayer2();
            if (previous < distance && !Police[i]->GetAudioPtr()->SirenActive)
                farthest = i;
        }
    }
    const f32 incoming = vehicle->GetDistanceToPlayer2();
    if (Police && Police[farthest])
    {
        if (Police[farthest]->GetDistanceToPlayer2() > incoming)
        {
            Police[farthest]->UnAssignSounds();
            Police[farthest] = nullptr;
            return farthest;
        }
    }
    else if (Opponents[farthest]->GetDistanceToPlayer2() > incoming)
    {
        Opponents[farthest]->UnAssignSounds();
        Opponents[farthest] = vehicle;
        return farthest;
    }
    return -1;
}

i16 aiAudioManager::FindGreatestDistance(aiVehiclePolice* vehicle)
{
    i16 farthest = 0, other = -1;
    for (i16 i = 0; i < Capacity; ++i)
    {
        if (Police[i])
            farthest = i;
        else
            other = i;
    }
    const bool active = vehicle->GetAudioPtr()->SirenActive;
    if (other != -1 && active)
    {
        i16 slot = UnassignFurthestAmbient();
        if (slot == -1)
            slot = UnassignFurthestOpponent();
        if (slot == -1)
            Errorf("asc_6383EC");
        return slot;
    }
    for (i16 i = 0; i < Capacity; ++i)
    {
        if (!Police[i] && !active)
        {
            if (!Ambients || !Ambients[i])
                continue;
            const f32 distance = Ambients[i]->DistToPlayer2;
            if (Police[farthest])
            {
                if (Police[farthest]->GetDistanceToPlayer2() < distance)
                    farthest = i;
            }
            else if (Ambients[farthest] && Ambients[farthest]->DistToPlayer2 < distance)
                farthest = i;
        }
        else if (Ambients && Ambients[farthest])
        {
            if (Police[i]->GetDistanceToPlayer2() > Ambients[farthest]->DistToPlayer2)
                farthest = i;
        }
        else if (Police[farthest])
        {
            const f32 distance = Police[i]->GetDistanceToPlayer2();
            if (Police[farthest]->GetDistanceToPlayer2() < distance)
                farthest = i;
        }
    }
    if (Ambients && Ambients[farthest])
    {
        if (vehicle->GetDistanceToPlayer2() < Ambients[farthest]->DistToPlayer2)
        {
            Ambients[farthest]->UnAssignSounds();
            Ambients[farthest] = nullptr;
            return farthest;
        }
    }
    else if (Police[farthest])
    {
        const f32 distance = vehicle->GetDistanceToPlayer2();
        if (Police[farthest]->GetDistanceToPlayer2() > distance)
        {
            Police[farthest]->UnAssignSounds();
            Police[farthest] = nullptr;
            return farthest;
        }
    }
    return -1;
}
"""


ENGINE = r"""
AudSound** aiAudioManager::AllocateEngine(char* name)
{
    const bool spatial = (AudManager::GetDSound3DMask() & MMSTATE.AudFlags & 0xFFFF) != 0;
    const auto flags = spatial ? AudSound::GetFreqChange3DFlags() : AudSound::GetFreqChange2DFlags();
    auto** engines = new AudSound*[Capacity]{};
    for (i16 i = 0; i < Capacity; ++i)
    {
        engines[i] = new AudSound(flags, 1, -1);
        engines[i]->Load(name, 0);
        engines[i]->SetVolume(0.0f, -1);
        if (spatial)
            engines[i]->SetRamp(5000.0f, 10000000.0f);
        configureBank(engines[i], 13);
    }
    return engines;
}

void aiAudioManager::AllocateEngine(i16 index, i16 ambient)
{
    auto allocate = [this](int bank, char* name) {
        if (!Sounds[bank])
            Sounds[bank] = AllocateEngine(name);
    };
    static char names[][24] = {"asc_638D8C", "asc_638CFC", "asc_638D40", "asc_638D68", "asc_638D80",
                               "asc_638D34", "asc_638D0C", "asc_638D70", "asc_638D24", "asc_638D5C", "asc_638D50"};
    static char extra[] = "asc_638D18";
    static char fallback[] = "asc_638DDC";
    static char fallbackAmbient[] = "asc_638DEC";
    constexpr int banks[] = {4, 2, 6, 9, 11, 5, 12, 10, 13, 8, 7};
    if (index < 0 || index > 10)
    {
        Errorf("asc_638D9C", index);
        if (ambient)
            allocate(2, fallbackAmbient);
        else
            allocate(6, fallback);
        return;
    }
    allocate(banks[index], names[index]);
    if (index == 6)
        allocate(3, extra);
    if (index == 7 && !ambient)
        AllocateReverseBeep();
}

i16 aiAudioManager::AllocateAddOnEngine(char* name)
{
    const i16 count = AddOnCount;
    if (count > 0 && !AddOns)
        Abortf(__assertFailed, "C:\\mm\\src\\mmai\\aiaudiomanager.c", 2253, "asc_638DFC");
    for (i16 i = 0; i < count; ++i)
        if (!std::strcmp(name, AddOns[i]->Name))
            return i;
    if (count <= 0 && AddOns)
        Abortf(__assertFailed, "C:\\mm\\src\\mmai\\aiaudiomanager.c", 2265, "asc_638E30");
    auto** next = new AddOnCarAudio*[count + 1];
    if (count > 0)
    {
        std::memcpy(next, AddOns, count * sizeof(*next));
        delete[] AddOns;
    }
    AddOns = next;
    AddOns[count] = new AddOnCarAudio(name, Capacity);
    ++AddOnCount;
    return count;
}

namespace {
int vehicleEngineBank(i16 index)
{
    constexpr int banks[] = {2, 6, 9, 11, 5, 12, 10, 13, 8, 7};
    return index >= 1 && index <= 10 ? banks[index - 1] : 6;
}
}

void aiAudioManager::AssignSounds(aiVehicleAmbient* vehicle, i16 slot)
{
    auto* horn = Sounds[15][slot];
    horn->ActiveSound = vehicle->HornType;
    const int type = vehicle->EngineType;
    const int bank = type == 0 ? 4 : type == 4 ? 11 : type == 7 ? 10 : 2;
    auto* engine = Sounds[bank][slot];
    if (engine->IsPlaying(0))
        Errorf("asc_638A10");
    else
        vehicle->AssignSounds(engine, horn, Sounds[16][slot], Impacts[slot]);
}

void aiAudioManager::AssignSounds(aiVehicleOpponent* vehicle, i16 slot)
{
    const auto index = static_cast<i16>(vehicle->GetEngineSoundIndex());
    if (index == -1)
    {
        AssignAddOnSounds(vehicle, slot);
        return;
    }
    auto* engine = Sounds[vehicleEngineBank(index)][slot];
    if (engine->IsPlaying(0))
        Errorf("asc_63845C");
    else
        vehicle->AssignSounds(engine, Sounds[14][slot], Impacts[slot],
                              index == 4 || index == 7 ? Sounds[17][slot] : nullptr);
}

void aiAudioManager::AssignAddOnSounds(aiVehicleOpponent* vehicle, i16 slot)
{
    const i16 index = vehicle->GetCarAudioPtr()->m_EngineAudio.AddOnIndex;
    auto* engine = AddOns[index]->GetEngineSoundPtr(slot);
    if (!engine)
    {
        Errorf("asc_6386F0");
        AllocateEngine(1, 0);
        // The original fallback tests the sedan bank but assigns the default opponent bank.
        if (Sounds[2][slot]->IsPlaying(0))
            Errorf("asc_63872C");
        else
            vehicle->AssignSounds(Sounds[6][slot], Sounds[14][slot], Impacts[slot], nullptr);
        return;
    }
    const bool reverse = (vehicle->GetCarAudioPtr()->m_bFlags & 1) || (vehicle->GetCarAudioPtr()->m_bFlags & 2);
    vehicle->AssignSounds(engine, Sounds[14][slot], Impacts[slot], reverse ? Sounds[17][slot] : nullptr);
}

void aiAudioManager::AssignSounds(aiVehiclePolice* vehicle, i16 slot)
{
    const auto index = static_cast<i16>(vehicle->GetEngineSoundIndex());
    const i32 loop = slot == 1 || slot == 3;
    vehicle->SetMainSirenLoop(loop);
    auto* siren = Sounds[0][slot];
    siren->ActiveSound = loop;
    auto* engine = Sounds[vehicleEngineBank(index)][slot];
    if (engine->IsPlaying(0) || siren->IsPlaying(0))
    {
        if (index == 2 || index == 3 || index == 7 || index == 10)
            Errorf("asc_63886C");
        else
            Errorf("asc_63877C");
        return;
    }
    vehicle->AssignSounds(siren, Sounds[1][slot], engine, Sounds[14][slot], Impacts[slot], Sounds[18][slot]);
}

AddOnCarAudio::AddOnCarAudio(char* name, i16 capacity)
{
    const auto flags = useSpatialAudio() ? AudSound::GetFreqChange3DFlags() : AudSound::GetFreqChange2DFlags();
    Capacity = capacity;
    Engines = new AudSound*[Capacity];
    Name = arts_strdup(name);
    for (i16 i = 0; i < Capacity; ++i)
    {
        Engines[i] = new AudSound(flags, 1, -1);
        Engines[i]->Load(name, 0);
        Engines[i]->SetVolume(0.0f, -1);
        configureBank(Engines[i], 13);
    }
}

AddOnCarAudio::~AddOnCarAudio()
{
    if (Engines)
    {
        for (i16 i = 0; i < Capacity; ++i)
            delete Engines[i];
        delete[] Engines;
    }
    arts_free(Name);
}

AudSound* AddOnCarAudio::GetEngineSoundPtr(i16 index)
{
    return Engines ? Engines[index] : nullptr;
}

void AddOnCarAudio::EchoOn(f32 delay)
{
    for (i16 i = 0; i < Capacity; ++i)
        enableBankEcho(Engines[i], delay);
}

void AddOnCarAudio::EchoOff()
{
    for (i16 i = 0; i < Capacity; ++i)
        Engines[i]->DisableEffect(2);
}

void AddOnCarAudio::Update()
{
    for (i16 i = 0; i < Capacity; ++i)
        Engines[i]->Update();
}
"""
