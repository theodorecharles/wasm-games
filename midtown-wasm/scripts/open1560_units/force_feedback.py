"""Open1560 joystick effect dispatch and condition effects from the pinned owner source."""

import hashlib
import json
import re


ASSEMBLY_DIGEST = "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c"


def _diagnostics(assembly):
    """DecodeDIErrorMFlag has direct comparisons and two small jump tables."""
    start = assembly.index("?DecodeDIErrorMFlag@@YAXJ@Z PROC PUBLIC")
    end = assembly.index("?DecodeDIErrorMFlag@@YAXJ@Z ENDP", start)
    body = assembly[start:end]
    # Retain all three messages for the shared S_FALSE result.
    cases = {0: ["645990"], 1: ["64584C", "6458A8", "645918"], 2: ["6459F4"],
             3: ["645754"], 4: ["6457F8"], 8: ["645AB0"], 12: ["645B58"]}
    for i, label in enumerate(("645CB8", "646128", "6462A8", "645E00",
                               "6462C8", "645F5C", "646254", "645D60")):
        cases[0x80040201 + i] = [label]
    for code, target, label in re.findall(
            r"    cmp eax, -([0-9A-F]+)h\n(?:    jg loc_\w+\n    jz (loc_\w+)|"
            r"    jnz loc_4E72A3\n    push offset asc_(\w+))", body):
        if target:
            label = re.search(target + r":\n    push offset asc_(\w+)", body)[1]
        cases[(-int(code, 16)) & 0xffffffff] = [label]
    cases[None] = ["6464DC"]
    if len(cases) != 34 or {s for row in cases.values() for s in row} != set(
            re.findall(r"push offset asc_(\w+)", body)):
        raise ValueError("Unexpected DirectInput diagnostics table")
    strings = assembly[assembly.index("asc_645754 db "):assembly.index("asc_6464EC db ")]
    strings = dict(re.findall(r"^asc_(\w+) db '(.+)',0$", strings, re.MULTILINE))
    lines = []
    for result, labels in cases.items():
        lines.append("        default:" if result is None else f"        case 0x{result:08X}u:")
        for label in labels:
            message = strings[label].replace("',27h,'", "'")
            lines.append(f'            Errorf("%s", {json.dumps(message)});')
        lines.append("            break;")
    return "\n".join(lines)


CPP = r"""// Generated from the supplied Open1560 game.asm, GPL-3.0.
#include "mmcityinfo/state.h"
#include "mminput/input.h"
#include "mminput/joystick.h"
#include "mminput/joyman.h"
#include "mminput/collide.h"
#include "mminput/friction.h"
#include "mminput/road.h"
#include "mminput/spring.h"
#include <algorithm>
#include <cmath>

namespace {
// Fixed-width DirectInput values from vendor/dx6/include/dinput.h.
constexpr DWORD conditionType = 4, deadZoneProperty = 5, autoCenterProperty = 9;
constexpr DWORD byOffset = 1, byDevice = 0;
constexpr GUID frictionGuid {0x13541C2A, 0x8E33, 0x11D0, {0x9A, 0xD0, 0, 0xA0, 0xC9, 0xA0, 0x6E, 0x35}};
constexpr GUID springGuid {0x13541C27, 0x8E33, 0x11D0, {0x9A, 0xD0, 0, 0xA0, 0xC9, 0xA0, 0x6E, 0x35}};
static_assert(sizeof(DICONDITION) == 24 && DI_FFNOMINALMAX == 10000);

void prepareCondition(DIEFFECT& effect, DICONDITION& condition, DWORD* axes, LONG* directions)
{
    condition = {};
    condition.dwPositiveSaturation = DI_FFNOMINALMAX;
    // Both Init procedures use -10000 in this DWORD. Assign uses +10000.
    condition.dwNegativeSaturation = 0u - DI_FFNOMINALMAX;
    axes[0] = DIJOFS_X;
    directions[0] = 0;
    effect = {};
    effect.dwSize = sizeof(effect);
    effect.dwFlags = DIEFF_OBJECTOFFSETS | DIEFF_CARTESIAN;
    effect.dwDuration = INFINITE;
    effect.dwGain = DI_FFNOMINALMAX;
    effect.dwTriggerButton = DIEB_NOTRIGGER;
    effect.cAxes = 1;
    effect.rgdwAxes = axes;
    effect.rglDirection = directions;
    effect.cbTypeSpecificParams = sizeof(condition);
    effect.lpvTypeSpecificParams = &condition;
}

HRESULT assignCondition(IDirectInputEffect* handle, DIEFFECT& effect, DICONDITION& condition, double value)
{
    condition = {};
    LONG coefficient = static_cast<LONG>(std::clamp(value, 0.0, double(DI_FFNOMINALMAX)));
    condition.lPositiveCoefficient = condition.lNegativeCoefficient = coefficient;
    condition.dwPositiveSaturation = condition.dwNegativeSaturation = DI_FFNOMINALMAX;
    effect = {};
    effect.dwSize = sizeof(effect);
    effect.cbTypeSpecificParams = sizeof(condition);
    effect.lpvTypeSpecificParams = &condition;
    return handle->SetParameters(&effect, DIEP_TYPESPECIFICPARAMS);
}

// SDL gives each stick axis a signed range of -2000..2000. Apply the DI
// dead zone per axis and map the remaining travel back to the full range.
LONG filterAxis(LONG raw, DWORD zone)
{
    constexpr LONG range = 2000;
    const LONG value = std::clamp(raw, -range, range);
    if (zone >= 10000)
        return 0;
    const LONG threshold = static_cast<LONG>(zone);
    const LONG outside = std::abs(value) * 10000 - range * threshold;
    return outside <= 0 ? 0 : (value < 0 ? -outside : outside) / (10000 - threshold);
}
} // namespace

HRESULT IDirectInputDevice2A::SetProperty(DWORD key, DWORD offset, DWORD how, DWORD value)
{
    // Gamepads have no exposed DirectInput auto-centering control.
    if (key != deadZoneProperty)
        return DIERR_UNSUPPORTED;
    if (how != byOffset || (offset != DIJOFS_X && offset != DIJOFS_Y) || value > 10000)
        return DIERR_INVALIDPARAM;
    DeadZone[offset == DIJOFS_X ? 0 : 1] = value;
    return DI_OK;
}

void IDirectInputDevice2A::ApplyDeadZone(DIJOYSTATE& state) const
{
    state.lX = filterAxis(state.lX, DeadZone[0]);
    state.lY = filterAxis(state.lY, DeadZone[1]);
}

i32 mmJoystick::SetDeadZone(f32 amount)
{
    if (!Device || !std::isfinite(amount) || amount < 0.f || amount > 1.f)
        return 0;
    const DWORD value = static_cast<DWORD>(double(amount) * 10000);
    if (FAILED(Device->SetProperty(deadZoneProperty, DIJOFS_X, byOffset, value)))
    {
        Displayf("SetProperty(DEADZONE, X-Axis) failed.");
        return 0;
    }
    if (FAILED(Device->SetProperty(deadZoneProperty, DIJOFS_Y, byOffset, value)))
    {
        Displayf("SetProperty(DEADZONE, Y-Axis) failed.");
        return 0;
    }
    return 1;
}

i32 mmJoystick::DisableAutoCenter()
{
    if (!Device || FAILED(Device->SetProperty(autoCenterProperty, 0, byDevice, 0)))
    {
        Errorf("Failed to change device property.");
        return 0;
    }
    return 1;
}

i32 mmInput::DoingFF()
{
    return HasForceFeedback && MMSTATE.EnableFF &&
        (InputConfiguration == static_cast<i32>(mmInputType::Joystick) ||
         InputConfiguration == static_cast<i32>(mmInputType::Wheel2Axis));
}

i32 mmInput::FFPlay(i32 id) { return UseForceFeedback && Joy ? Joy->FFPlay(id) : 0; }
i32 mmInput::FFStop(i32 id) { return UseForceFeedback && Joy ? Joy->FFStop(id) : 0; }
i32 mmInput::FFIsPlaying(i32 id) { return UseForceFeedback && Joy ? Joy->FFIsPlaying(id) : 0; }
i32 mmInput::FFSetValues(i32 id, f32 a, f32 b)
{
    return UseForceFeedback && Joy ? Joy->FFSetValues(id, a, b) : 0;
}
i32 mmInput::ToggleFFEnabled(i32 id) { return Joy ? Joy->ToggleEnabled(id) : 0; }
void mmInput::StopAllFF()
{
    if (Joy)
        Joy->StopAllFF();
}

mmEffectFF* mmJoystick::GetFFEffect(i32 id)
{
    switch (id)
    {
        case MM_FF_FRICTION: return FrictionFF.get();
        case MM_FF_COLLIDE: return CollideFF.get();
        case MM_FF_ROAD: return RoadFF.get();
        case MM_FF_SPRING: return SpringFF.get();
        default: return nullptr;
    }
}

mmEffectFF* mmJoyMan::GetFFEffect(i32 id)
{
    return NumSticks > 0 && Sticks && Sticks->HasFF ? Sticks->GetFFEffect(id) : nullptr;
}

i32 mmJoyMan::ToggleEnabled(i32 id)
{
    auto* effect = GetFFEffect(id);
    if (!effect || !effect->DIEffect)
        return 0;
    effect->Enabled = !effect->Enabled;
    return effect->Enabled;
}

i32 mmJoyMan::FFPlay(i32 id)
{
    auto* effect = GetFFEffect(id);
    return effect ? effect->Play() : 0;
}

i32 mmJoyMan::FFStop(i32 id)
{
    auto* effect = GetFFEffect(id);
    return effect ? effect->Stop() : 0;
}

i32 mmJoyMan::FFIsPlaying(i32 id)
{
    auto* effect = GetFFEffect(id);
    return effect ? effect->IsPlaying : 0;
}

i32 mmJoyMan::FFSetValues(i32 id, f32 a, f32 b)
{
    auto* effect = GetFFEffect(id);
    return effect ? effect->SetValues(a, b) : 0;
}

void mmJoyMan::StopAllFF()
{
    if (NumSticks > 0 && Sticks && Sticks->HasFF)
        Sticks->InputStopEffect();
}

void DecodeDIErrorMFlag(ilong result)
{
    switch (static_cast<DWORD>(result))
    {
@DIAGNOSTICS@
    }
}

b32 mmFrictionFF::Init(IDirectInputDevice2A* device)
{
    if (!device || FAILED(device->EnumEffects(inputEnumEffectTypeProc, &EffectGuid, conditionType)))
    {
        Errorf("EnumEffects(Constant Force) failed");
        return false;
    }
    ReleaseEffect();
    Enabled = IsPlaying = false;
    prepareCondition(Effect, Condition, Axes, Directions);
    Axes[1] = DIJOFS_Y;
    if (HRESULT err = device->CreateEffect(frictionGuid, &Effect, &DIEffect, nullptr); FAILED(err))
    {
        Errorf("mmFrictionFF::CreateEffect failed - %08Xh", static_cast<DWORD>(err));
        return false;
    }
    Enabled = DIEffect != nullptr;
    return Enabled;
}

b32 mmFrictionFF::SetValues(f32 a, f32)
{
    const double coefficient = double(a) * DI_FFNOMINALMAX;
    return std::isfinite(coefficient) && coefficient >= -2147483648. && coefficient <= 2147483647. &&
        Assign(static_cast<ilong>(coefficient));
}

b32 mmFrictionFF::Assign(ilong coefficient)
{
    if (!Enabled || !DIEffect)
        return false;
    if (HRESULT err = assignCondition(DIEffect, Effect, Condition, coefficient); FAILED(err))
    {
        Errorf("mmFriction::Assign failed - %08Xh", static_cast<DWORD>(err));
        DecodeDIErrorMFlag(err);
        return false;
    }
    return true;
}

b32 mmFrictionFF::Play()
{
    if (!Enabled || !DIEffect)
        return false;
    if (HRESULT err = DIEffect->Start(1, 0); FAILED(err))
    {
        Errorf("mmFrictionFF::Play failed- %08Xh", static_cast<DWORD>(err));
        DecodeDIErrorMFlag(err);
        return false;
    }
    IsPlaying = true;
    return true;
}

b32 mmFrictionFF::Stop()
{
    if (!Enabled || !DIEffect)
        return false;
    IsPlaying = false;
    if (HRESULT err = DIEffect->Stop(); FAILED(err))
    {
        Errorf("mmFrictionFF::Stop failed- - %08Xh", static_cast<DWORD>(err));
        return false;
    }
    return true;
}

b32 mmSpringFF::Init(IDirectInputDevice2A* device)
{
    if (!device || FAILED(device->EnumEffects(inputEnumEffectTypeProc, &EffectGuid, conditionType)))
    {
        Errorf("EnumEffects(Constant Force) failed");
        return false;
    }
    ReleaseEffect();
    Enabled = IsPlaying = false;
    prepareCondition(Effect, Condition, Axes, Directions);
    if (HRESULT err = device->CreateEffect(springGuid, &Effect, &DIEffect, nullptr); FAILED(err))
    {
        Errorf("mmSpringFF::CreateEffect failed - %08Xh", static_cast<DWORD>(err));
        return false;
    }
    Enabled = DIEffect != nullptr;
    return Enabled;
}

b32 mmSpringFF::SetValues(f32 a, f32)
{
    const double coefficient = double(a) * DI_FFNOMINALMAX;
    return std::isfinite(coefficient) && coefficient >= -2147483648. && coefficient <= 2147483647. &&
        Assign(static_cast<ilong>(coefficient));
}

b32 mmSpringFF::Assign(ilong coefficient)
{
    if (!Enabled || !DIEffect || !GameInput())
        return false;
    const f32 scale = GameInput()->ForceFeedbackScale;
    if (!std::isfinite(scale) || scale == 0)
        return false;
    if (HRESULT err = assignCondition(DIEffect, Effect, Condition, double(coefficient) * scale); FAILED(err))
    {
        Errorf("mmSpringFF::Assign failed - %08Xh", static_cast<DWORD>(err));
        DecodeDIErrorMFlag(err);
        return false;
    }
    return true;
}

b32 mmSpringFF::Play()
{
    if (!Enabled || !DIEffect || !GameInput() || !std::isfinite(GameInput()->ForceFeedbackScale) ||
        GameInput()->ForceFeedbackScale == 0)
        return false;
    if (HRESULT err = DIEffect->Start(1, 0); FAILED(err))
    {
        Errorf("mmSpringFF::Play failed");
        DecodeDIErrorMFlag(err);
        return false;
    }
    IsPlaying = true;
    return true;
}

b32 mmSpringFF::Stop()
{
    if (!Enabled || !DIEffect)
        return false;
    if (HRESULT err = DIEffect->Stop(); FAILED(err))
    {
        DecodeDIErrorMFlag(err);
        return false;
    }
    IsPlaying = false;
    return true;
}
"""


def generate(assembly: str) -> str:
    if hashlib.sha256(assembly.encode()).hexdigest() != ASSEMBLY_DIGEST:
        raise ValueError("Expected supplied Open1560 assembly")
    return CPP.replace("@DIAGNOSTICS@", _diagnostics(assembly))
