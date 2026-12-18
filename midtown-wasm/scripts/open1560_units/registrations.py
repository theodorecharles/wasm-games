"""Native class registration for verified Open1560 CRT records.

Use the reflection parent from the original table, which can differ from
the source's C++ base. Preserve abstract factories. Existing native types
and registrations with additional fields have separate owners.
"""

import re

from .statics import _table, _procedures, _number
from . import records as leaderboard


SOURCES = ("mmwidget/dropdown.cpp",)
PORTS = leaderboard.PORTS

FORWARD = {
    "mmHUD": "mmgame/hud.h",
    "mmInterface": "mmgame/interface.h",
    "mmMultiBlitz": "mmgame/multiblitz.h",
    "mmMultiCircuit": "mmgame/multicircuit.h",
    "mmMultiCR": "mmgame/multicr.h",
    "mmMultiRace": "mmgame/multirace.h",
    "mmHudMap": "mmgame/hudmap.h",
    "mmGameMulti": "mmgame/gamemulti.h",
    "mmWaypointInstance": "mmgame/wpinst.h",
    "aiMap": "mmai/aiMap.h",
    "aiVehicleOpponent": "mmai/aiVehicleOpponent.h",
    "aiVehicleInstance": "mmai/aiVehicleMGR.h",
    "aiVehicleSpline": "mmai/aiVehicleSpline.h",
    "aiGoalFollowWayPts": "mmai/aiGoalFollowWayPts.h",
    "mmCarModel": "mmcar/carmodel.h",
    "mmCar": "mmcar/car.h",
    "mmSkid": "mmcar/skid.h",
    "mmSkidManager": "mmcar/skid.h",
    "mmShard": "mmcar/shard.h",
    "mmShock": "mmcar/shock.h",
    "mmForce": "mmcar/force.h",
    "mmCarRoadFF": "mmcar/roadff.h",
    "mmPed": "mmcity/ped.h",
    "mmPedManager": "mmcity/ped.h",
    "UIBMLabel": "mmwidget/bm_label.h",
    "UIBMButton": "mmwidget/bm_button.h",
    "UIVScrollBar": "mmwidget/vscrollbar.h",
    "sfPointer": "mmwidget/pointer.h",
    "TextDropWidget": "mmwidget/tdwidget.h",
    "mmSlider": "mmwidget/sliderbar.h",
    "VSWidget": "mmwidget/vswidget.h",
    "mmToggle2": "mmwidget/toggle2.h",
    "mmToggle": "mmwidget/toggle.h",
    "mmAnimMgr": "mmanim/AnimMgr.h",
    "mmAnimDOF": "mmanim/AnimDOF.h",
    "mmBoat": "mmanim/boat.h",
    "mmBangerDataManager": "mmbangers/data.h",
    "Joint3Dof": "mmphysics/joint3dof.h",
    "AudManager": "mmaudio/manager.h",
    "mmViewCS": "mmcamcs/viewcs.h",
    "PostCamCS": "mmcamcs/postcamcs.h",
    "PreCamCS": "mmcamcs/precamcs.h",
    "PointCamCS": "mmcamcs/pointcamcs.h",
    "AICamCS": "mmcamcs/aicamcs.h",
    "PolarCamCS": "mmcamcs/polarcamcs.h",
    "CarCamCS": "mmcamcs/carcamcs.h",
    "Spline": "mmcamcs/spline.h",
    "asLamp": "arts7/lamp.h",
    "asForm": "arts7/form.h",
    "asDofCS": "arts7/dof.h",
    "asViewCS": "arts7/view.h",
}

FIELDS = {
    "mmDashView": "mmgame/dash.h",
    "asAero": "mmphysics/aero.h",
    "asInertialCS": "mmphysics/inertia.h",
}

HEADERS = {**FORWARD, **FIELDS, **leaderboard.HEADERS}
ABSTRACT = {"aiVehicleInstance", "mmGameMulti"}
TYPES = {"Vector3": "Vector3", "Float": "f32", "SignedInt": "i32"}


def _fields(procs, names, name, parent, size):
    declared = procs[f"?DeclareFields@{name}@@SAXXZ"][1]
    if name in leaderboard.HEADERS:
        return leaderboard.declarations(name, declared, names, size, _number)
    if name in FORWARD:
        if declared != f"    jmp ?DeclareFields@{parent}@@SAXXZ\n":
            raise ValueError(f"Unsupported field declaration in {name}")
        return f"    GetMetaClass<{parent}>()->DeclareFields();"

    lines = []
    if not declared.endswith("    retn\n"):
        raise ValueError(f"Expected field list for {name}")
    for block in declared.removesuffix("    retn\n").split("    add esp, 0Ch\n")[:-1]:
        m = re.fullmatch(r"    push offset \?(\w+)Inst@@3U\1Type@@A\n"
                         r"    push (\w+)\n    push offset (asc_\w+)\n"
                         r"    call \?DeclareNamedTypedField@MetaClass@@SAXPBDIPAUMetaType@@@Z\n", block)
        if not m:
            raise ValueError(f"Unsupported reflection field in {name}")
        kind, offset, field = TYPES[m[1]], _number(m[2]), names[m[3]]
        member = "DamgeMaxRot" if field == "DamageMaxRot" else field
        actual = f"offsetof({name}, {member})"
        lines.append(f"    static_assert(std::is_same_v<decltype({name}::{member}), {kind}>);")
        lines.append(f"    static_assert({actual} + sizeof({kind}) <= sizeof({name}));")
        lines.append(f'    MetaClass::DeclareNamedTypedField("{field}", {actual}, '
                     f'const_cast<MetaType*>(CreateMetaType<{kind}>()));')
    if len(lines) != 3 * declared.count("call ") or not lines:
        raise ValueError(f"Incomplete field list for {name}")
    return "\n".join(lines)


def records(assembly):
    _, slots = _table(assembly)
    procedures = _procedures(assembly)
    strings = dict(re.findall(r"^(asc_\w+) db '(\w+)',0$", assembly, re.M))
    found = set()
    for index, entry in enumerate(slots, 1):
        outer = re.fullmatch(r"    call (sub_\w+)\n    jmp (sub_\w+)\n", procedures[entry][1])
        if not outer:
            continue
        body = procedures[outer[1]][1]
        cls = re.search(r"    mov ecx, offset \?(\w+)MetaClass@@3VMetaClass@@A\n", body)
        if not cls or cls[1] not in HEADERS:
            continue
        name = cls[1]
        if name in found:
            raise ValueError(f"Repeated registration for {name}")
        found.add(name)
        factory = "0" if name in ABSTRACT else f"offset ?new_{name}@@YAPAXH@Z"
        sequence = re.fullmatch(
            r"    push offset \?(\w+)MetaClass@@3VMetaClass@@A\n"
            + re.escape(f"    push offset ?DeclareFields@{name}@@SAXXZ\n"
                        f"    push offset ?delete_{name}@@YAXPAXH@Z\n"
                        f"    push {factory}\n")
            + r"    push (\w+)\n    push offset (asc_\w+)\n"
            + re.escape(cls[0] + "    call ??0MetaClass@@QAE@PBDIP6APAXH@ZP6AXPAXH@ZP6AXXZPAV0@@Z\n    retn\n"),
            body)
        cleanup = re.fullmatch(r"    push offset (sub_\w+)\n    call _atexit\n    add esp, 4\n    retn\n",
                               procedures[outer[2]][1])
        if not sequence or not cleanup or procedures[cleanup[1]][1] != cls[0] + "    jmp ??1MetaClass@@QAE@XZ\n":
            raise ValueError(f"Unexpected registration or teardown for {name}")
        parent, size, label = sequence[1], _number(sequence[2]), strings[sequence[3]]
        yield index, name, parent, label, _fields(procedures, strings, name, parent, size)
    if found != HEADERS.keys():
        raise ValueError(f"Incomplete registrations {HEADERS.keys() - found}")


def generate(assembly: str) -> str:
    lines = ['#include "data7/metadefine.h"', '#include "mmcity/inst.h"']
    lines.extend(f'#include "{path}"' for path in dict.fromkeys(HEADERS.values()))
    # Derived declarations can precede their metadata parent in the CRT.
    # The GetMetaClass specializations return stable global addresses.
    lines.extend(f'template <> MetaClass* GetMetaClass<{name}>();' for name in HEADERS)
    lines.append(leaderboard.LAYOUT)
    for index, name, parent, label, fields in records(assembly):
        factory = "nullptr" if name in ABSTRACT else f"MetaNew<{name}>"
        if name not in ABSTRACT:
            lines.append(f"static_assert(std::is_default_constructible_v<{name}>);")
        lines.append(f"""
// Original startup slot {index}
void {name}::DeclareFields()
{{
{fields}
}}
MetaClass {name}MetaClass {{"{label}", sizeof({name}), {factory},
    MetaDelete<{name}>, {name}::DeclareFields, GetMetaClass<{parent}>()}};
template <> MetaClass* GetMetaClass<{name}>() {{ return &{name}MetaClass; }}
MetaClass* {name}::GetClass() {{ return &{name}MetaClass; }}
""")
    lines.append(leaderboard.CODE)
    return "\n".join(lines)
