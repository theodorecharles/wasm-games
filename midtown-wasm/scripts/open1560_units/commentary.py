"""Open1560 commentary selection and queueing. AudStream stays external."""

import json
import re

if __package__:
    from .statics import _float, _number, _table
else:
    from statics import _float, _number, _table


def _voice(header):
    field = "    u8 gap0[0x158];"
    if header.count(field) != 1 or header.count("#pragma once") != 1:
        raise ValueError("Unexpected commentary layout")
    return header.replace("#pragma once", '#pragma once\n\n#include "vector7/random.h"').replace(field, """    f32 Volume;
    u8 ValidCity;
    u8 Pending;
    char Previous[100];
    u8 gap6A[2];
    Random Choice;
    class AudStream* Stream;""")


def _random(header):
    field = "    u8 gap0[0xE8];"
    if header.count(field) != 1:
        raise ValueError("Unexpected commentary random layout")
    return header.replace(field, """    i32 First;
    i32 Second;
    i32 Values[56];""")


PORTS = {
    "mmaudio/mmvoicecommentary.h": ("7eb5cd4273e7b621722aa307c73b176e5e4029f8ef160ba1a08a0c41de99e44b", _voice),
    "vector7/random.h": ("eddb196c2a58f7130a0f6a544facc33a183bd3798fba6c485acb34fadcaac54f", _random),
}


def _switch(name, body, key, length):
    # Resolve the dispatch table, including its order, against each case label.
    cases = {label: f"cue(*this, @{symbol}@, {_number(count)}, {_number(start)})"
             for label, start, count, symbol in re.findall(
                 r"^(loc_\w+):\n    push (\w+)\n    push (\w+)\n    push offset asc_(\w+)\n"
                 r"    call \?CatName@mmVoiceCommentary", body, re.M)}
    labels = re.findall(r"dd offset (loc_\w+)", body)
    default = cases.keys() - set(labels)
    if (len(labels) != len(set(labels)) or len(labels) != length or not set(labels) <= cases.keys()
            or len(default) != int(name == "PreCheckPoint")):
        raise ValueError(f"Unexpected {name} commentary cases")
    args = "i16 event" if key == "event" else ""
    lines = [f"char* mmVoiceCommentary::GetRandom{name}({args})", "{", f"    switch ({key})", "    {"]
    for index, label in enumerate(labels):
        lines.append(f"        case {index}: return {cases[label]};")
    fallback = cases[default.pop()] if default else "nullptr"
    lines.extend([f"        default: return {fallback};", "    }", "}", ""])
    return "\n".join(lines)


def _vehicles(name, body, strings):
    # The last comparisons share a push with their default case. Only
    # ResultsMid's last car starts at a nonzero offset.
    names = re.findall(r"mov edi, offset asc_(\w+)\n    mov esi, offset \?MMSTATE@@3UmmStatePack@@A\+6Ch\n"
                       r"    mov ecx, (\w+)\n", body)
    options = re.findall(r"    push (\w+)\n    push offset asc_(\w+)\n    mov ecx, eax\n"
                         r"    call \?CatName@mmVoiceCommentary", body)
    pre = name == "PreRaceVeh"
    if len(names) != (2 if pre else 10) or len(options) != len(names) + int(not pre):
        raise ValueError(f"Unexpected {name} vehicle list")
    lines = [f"char* mmVoiceCommentary::GetRandom{name}()", "{"]
    for (car, length), (count, prefix) in zip(names, options):
        if len(strings[car]) + 1 != _number(length):
            raise ValueError("Unexpected commentary car name length")
        start = int(f"push 1\n    push {count}\n    push offset asc_{prefix}" in body)
        lines.extend([f"    if (!std::strcmp(MMSTATE.CarName, @{car}@))",
                      f"        return cue(*this, @{prefix}@, {_number(count)}, {start});"])
    count, prefix = options[-1]
    lines.append("    return nullptr;" if pre else f"    return cue(*this, @{prefix}@, {_number(count)}, 0);")
    return "\n".join(lines + ["}", ""])


def generate(assembly: str) -> str:
    _table(assembly)
    strings = dict(re.findall(r"^asc_(647\w+) db '([^']+)',0$", assembly, re.M))
    bodies = dict(re.findall(r"^\?GetRandom(\w+)@mmVoiceCommentary@@\S+ PROC PUBLIC\n"
                             r"(.*?)^\?GetRandom\1@mmVoiceCommentary@@\S+ ENDP$", assembly, re.S | re.M))
    tables = []
    for name, length in (("PreBlitz", 10), ("PreCircuit", 10), ("PreCheckPoint", 12), ("TOD", 4),
                         ("Robber", 4), ("RedCR", 4), ("BlueCR", 4), ("Cop", 4)):
        key = ("static_cast<i32>(MMSTATE.TimeOfDay)" if name == "TOD" else
               "MMSTATE.EventId" if name.startswith("Pre") else "event")
        tables.append(_switch(name, bodies[name], key, length))
    for name in ("PreRaceVeh", "ResultsWin", "ResultsMid", "ResultsPoor"):
        tables.append(_vehicles(name, bodies[name], strings))
    scale = re.search(r"^flt_621C20 dd (\w+)$", assembly, re.M)
    if not scale or len(bodies) != 15:
        raise ValueError("Unexpected commentary random data")
    source = _SOURCE.replace("@SCALE@", _float(scale[1])) + "\n".join(tables)
    return re.sub(r"@(647\w+)@", lambda m: json.dumps(strings[m[1]]), source)


_SOURCE = r"""
#include "mmai/aiMap.h"
#include "mmaudio/audstream.h"
#include "mmaudio/manager.h"
#include "mmaudio/mmvoicecommentary.h"
#include "mmcityinfo/state.h"
#include <cstddef>
#include <cstdio>
#include <cstring>
#include <ctime>

static_assert(sizeof(mmVoiceCommentary) == 0x158 && sizeof(Random) == 0xE8);
static_assert(offsetof(mmVoiceCommentary, Previous) == 6 && offsetof(mmVoiceCommentary, Choice) == 0x6C);
static_assert(offsetof(mmVoiceCommentary, Stream) == 0x154);
static_assert(offsetof(mmStatePack, CRGameClass) == 0x220);

mmVoiceCommentary* AudManager::GetVoiceCommentaryPtr()
{
    return VoiceCommentary;
}

void AudManager::SetVoiceCommentaryPtr(mmVoiceCommentary* commentary)
{
    VoiceCommentary = commentary;
}

namespace
{
// The 1560 subtractive generator uses signed 32-bit differences with one
// correction, and a one-based 55-entry cycle. This is independent of irand.
i32 difference(i32 first, i32 second)
{
    const i32 result = static_cast<i32>(static_cast<u32>(first) - static_cast<u32>(second));
    return result < 0 ? result + 1000000000 : result;
}
}

void Random::Seed(i32 seed)
{
    const auto magnitude = seed < 0 ? -static_cast<long long>(seed) : static_cast<long long>(seed);
    i32 previous = Values[55] = static_cast<i32>((161803398 - magnitude) % 1000000000);
    i32 next = 1;
    for (i32 i = 1; i <= 54; ++i)
    {
        const i32 slot = (21 * i) % 55;
        Values[slot] = next;
        next = difference(previous, next);
        previous = Values[slot];
    }
    for (i32 pass = 0; pass < 4; ++pass)
        for (i32 i = 1; i <= 55; ++i)
            Values[i] = difference(Values[i], Values[1 + (i + 30) % 55]);
    First = 0;
    Second = 31;
}

f32 Random::Number()
{
    if (++First == 56)
        First = 1;
    if (++Second == 56)
        Second = 1;
    Values[First] = difference(Values[First], Values[Second]);
    return Values[First] * @SCALE@;
}

namespace
{
f32 roll(mmVoiceCommentary& voice)
{
    voice.Choice.Seed(static_cast<i32>(std::time(nullptr)));
    return voice.Choice.Number();
}

char* cue(mmVoiceCommentary& voice, const char* prefix, i32 count, i32 start)
{
    return voice.CatName(const_cast<char*>(prefix), count, start);
}

bool interruptCue(mmVoiceCommentary& voice)
{
    if (!voice.ValidCity)
        return false;
    if (voice.Stream->IsPlaying())
        voice.Stream->Stop();
    return true;
}

void submit(mmVoiceCommentary& voice, char* name)
{
    voice.Stream->SetVolume(voice.Volume, -1);
    voice.Stream->PlayOnce(name, -1, -1);
}

void submitOwned(mmVoiceCommentary& voice, char* name)
{
    submit(voice, name);
    delete[] name;
}
}

mmVoiceCommentary::mmVoiceCommentary()
{
    Stream = new AudStream(AudStream::GetFreqChange2DFlags(), 1, -1);
    Stream->Load(const_cast<char*>(@647138@), 0);
    SetFrequency(1);
    ValidCity = 0;
    Volume = 0.95f;
    Pending = 0;
    std::memset(Previous, 0, sizeof(Previous));
}

void mmVoiceCommentary::ValidateCity(char* name)
{
    ValidCity = std::strcmp(name, @647148@) == 0;
    Pending = 0;
}

void mmVoiceCommentary::SetFrequency(f32 frequency)
{
    Stream->SetFrequency(frequency, -1);
}

void mmVoiceCommentary::StopNow()
{
    Pending = 0;
    // Web Audio detaches a stopped source synchronously. Waiting on the
    // browser thread would also prevent a pending end event from running.
    if (!Stream || !Stream->IsPlaying()) return;
    Stream->Stop();
    if (Stream->IsPlaying())
        Errorf("mmVoiceCommentary::StopNow voice still playing after Stop");
}

char* mmVoiceCommentary::CatName(char* prefix, i32 count, i32 start)
{
    char* name = new char[100];
    const f32 range = count * 0.01f;
    i32 number = start + 1 - static_cast<i32>(static_cast<double>(roll(*this)) * range * -100.0);
    std::snprintf(name, 100, "%s%02d", prefix, static_cast<i16>(number));
    if (count > 1 && std::strcmp(Previous, name) == 0)
    {
        number = static_cast<i16>(number + 1 - start);
        if (number > count)
            number = 1;
        std::snprintf(name, 100, "%s%02d", prefix, static_cast<i16>(number + start));
    }
    std::strcpy(Previous, name);
    std::snprintf(name, 100, "%s%s", Previous, @647670@);
    return name;
}

char* mmVoiceCommentary::GetRandomPreRace()
{
    const f32 pick = roll(*this) * 0.3f;
    if (pick <= 0.05f && MMSTATE.GameMode != mmGameMode::Circuit)
        return GetRandomTOD();
    if (pick > 0.05f && pick <= 0.1f)
    {
        if (MMSTATE.TimeOfDay == mmTimeOfDay::Morning)
            return GetRandomWeather();
        if (MMSTATE.GameMode != mmGameMode::Circuit)
            return GetRandomTOD();
    }
    if (pick > 0.1f && pick <= 0.15f)
        if (char* name = GetRandomPreRaceVeh())
            return name;
    switch (MMSTATE.GameMode)
    {
        case mmGameMode::Blitz: return GetRandomPreBlitz();
        case mmGameMode::Circuit: return GetRandomPreCircuit();
        case mmGameMode::Checkpoint:
            if (pick > 0.1f && pick <= 0.2f)
                return GetRandomPreCheckPoint();
            if (pick > 0.2f && pick <= 0.27f)
                return cue(*this, @647190@, 12, 5);
            return cue(*this, @64719C@, 1, 3);
        default: return nullptr;
    }
}

char* mmVoiceCommentary::GetRandomWeather()
{
    switch (MMSTATE.Weather)
    {
        case mmWeather::Sun: return cue(*this, @647634@, 5, 0);
        case mmWeather::Fog:
            if (Choice.Number() * 0.1f <= 0.05f)
                return cue(*this, @647640@, 3, 0);
            return cue(*this, @64764C@, 2, 3);
        case mmWeather::Rain: return cue(*this, @647658@, 5, 0);
        case mmWeather::Snow: return cue(*this, @647664@, 5, 0);
        default: return nullptr;
    }
}

char* mmVoiceCommentary::GetRandomResults(i16 place)
{
    const bool vehicle = roll(*this) * 0.1f >= 0.05f;
    if (!place)
        return vehicle ? GetRandomResultsWin() : cue(*this, @647300@, 18, 0);
    if (place == AIMAP.NumOpponents)
        return vehicle ? GetRandomResultsPoor() : cue(*this, @64730C@, 19, 0);
    return vehicle ? GetRandomResultsMid() : cue(*this, @647318@, 11, 0);
}

void mmVoiceCommentary::Play(char* name)
{
    if (!Stream->IsPlaying())
        submit(*this, name);
}

void mmVoiceCommentary::PlayRoam()
{
    if (interruptCue(*this))
        submitOwned(*this, cue(*this, @647158@, 5, 0));
}

void mmVoiceCommentary::PlayFinalCheckPoint()
{
    if (interruptCue(*this))
        submitOwned(*this, cue(*this, @647178@, 3, 5));
}

void mmVoiceCommentary::PlayFinalLap()
{
    if (interruptCue(*this))
        submitOwned(*this, cue(*this, @647184@, 2, 1));
}

void mmVoiceCommentary::PlayPreRace()
{
    if (!ValidCity)
        return;
    Pending = 0;
    if (interruptCue(*this))
        submitOwned(*this, GetRandomPreRace());
}

void mmVoiceCommentary::PlayWinResults()
{
    if (interruptCue(*this))
        submitOwned(*this, GetRandomResultsWin());
}

void mmVoiceCommentary::PlayResults(i16 place)
{
    if (interruptCue(*this))
        submitOwned(*this, GetRandomResults(place));
}

void mmVoiceCommentary::PlayCRPreRace()
{
    if (!interruptCue(*this))
        return;
    const double pick = static_cast<double>(roll(*this)) * 0.1f;
    char* name;
    if (pick >= 0 && pick <= 0.02)
        name = cue(*this, @647748@, 3, 0);
    else if (pick > 0.02f && pick <= 0.06)
        name = MMSTATE.CRGameClass == mmCRGameClass::RobberTeams
            ? cue(*this, @647750@, 1, 4) : cue(*this, @647758@, 1, 3);
    else
        name = cue(*this, @647760@, 1, 5);
    submitOwned(*this, name);
}

void mmVoiceCommentary::PlayCR(i16 event, i16 robber)
{
    if (Stream->IsPlaying())
        return;
    if (MMSTATE.CRGameClass == mmCRGameClass::RobberTeams)
        PlayTeamCR(event, robber);
    else
        submitOwned(*this, robber ? GetRandomRobber(event) : GetRandomCop(event));
}

void mmVoiceCommentary::PlayTeamCR(i16 event, i16 red)
{
    if (!Stream->IsPlaying())
        submitOwned(*this, red ? GetRandomRedCR(event) : GetRandomBlueCR(event));
}

void mmVoiceCommentary::PlayTimePenalty()
{
    if (!interruptCue(*this))
        return;
    if (roll(*this) * 0.01f >= 0.005f)
        submit(*this, const_cast<char*>(@647874@));
    else
        submitOwned(*this, cue(*this, @647884@, 2, 0));
}

void mmVoiceCommentary::PlayEndRaceDamage()
{
    if (interruptCue(*this))
        submitOwned(*this, cue(*this, @64788C@, 7, 4));
}

void mmVoiceCommentary::PlayUnlock(i32 flags)
{
    Pending |= flags & 0x0D;
    if (flags & 2)
        Pending |= MMSTATE.GameMode == mmGameMode::Blitz ? 0x40 :
                   MMSTATE.GameMode == mmGameMode::Circuit ? 0x80 : 0x20;
}

void mmVoiceCommentary::PlayGTUnlocked()
{
    if (ValidCity)
        submitOwned(*this, cue(*this, @647894@, 4, 0));
}

void mmVoiceCommentary::PlayBusUnlocked()
{
    if (ValidCity)
        submitOwned(*this, cue(*this, @6478A0@, 3, 0));
}

void mmVoiceCommentary::PlayBulletUnlocked()
{
    if (ValidCity)
        submitOwned(*this, cue(*this, @6478DC@, 3, 0));
}

void mmVoiceCommentary::PlaySemiUnlocked()
{
    if (ValidCity)
        submitOwned(*this, cue(*this, @6478EC@, 2, 0));
}

void mmVoiceCommentary::PlayCopCarUnlocked()
{
    if (!ValidCity)
        return;
    const f32 pick = roll(*this) * 0.15f;
    Stream->SetVolume(Volume, -1);
    char* name = nullptr;
    if (pick >= 0 && pick < 0.05f)
        name = cue(*this, @6478AC@, 2, 0);
    else if (pick >= 0.05f && pick < 0.1f)
        name = cue(*this, @6478BC@, 3, 4);
    else if (pick >= 0.1f)
        name = cue(*this, @6478CC@, 1, 9);
    submitOwned(*this, name);
}

void mmVoiceCommentary::PlayNextRacesUnlocked()
{
    if (!ValidCity)
        return;
    const f32 pick = roll(*this) * 0.1f;
    Stream->SetVolume(Volume, -1);
    if (pick >= 0 && pick < 0.05f)
        Stream->PlayOnce(const_cast<char*>(@6478FC@), -1, -1);
    else
    {
        char* name = cue(*this, @647910@, 2, 0);
        Stream->PlayOnce(name, -1, -1);
        delete[] name;
    }
}

void mmVoiceCommentary::Update()
{
    Stream->Update();
    // The owner checks the stream again after each pending cue. A skipped
    // city or an unavailable cue must not stall all lower priority entries.
    auto dispatch = [this](u8 mask, void (mmVoiceCommentary::*method)()) {
        if ((Pending & mask) && !Stream->IsPlaying())
        {
            (this->*method)();
            Pending &= ~mask;
        }
    };
    dispatch(0x40, &mmVoiceCommentary::PlaySemiUnlocked);
    dispatch(0x08, &mmVoiceCommentary::PlayBusUnlocked);
    dispatch(0x04, &mmVoiceCommentary::PlayGTUnlocked);
    dispatch(0x20, &mmVoiceCommentary::PlayCopCarUnlocked);
    dispatch(0x01, &mmVoiceCommentary::PlayNextRacesUnlocked);
    dispatch(0x80, &mmVoiceCommentary::PlayBulletUnlocked);
}

"""
