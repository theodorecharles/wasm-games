"""Select portable OpenMM2 frame and input methods in an isolated build tree."""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
from stage_engine import read_pinned, replace_once, write


PINS = {
    "input/input.h": "e2ca1073718c7a28b84fa79641f785fca8f428d402a5ed499e0aaefe91831fb7",
    "input/input.cpp": "a1a09e294bd3fa6ae600466fdef225d9cf6203c8d8187ce7e662df6eea556616",
    "input/joystick.h": "1a373006d9c5203868ca62b24263362a974ef98471f2381b2f6961bbbd461f1c",
    "data/timer.h": "408e3f86f3a91f5cda0cae849d13b3d229800c5cd60972827f4401da11d0a8a4",
    "data/timer.cpp": "5713e5e21499374f96f327b6e55c103d5e8abe03ea4d0a8d6186d280d85d2267",
    "node/camera.h": "0c8e7a8316ad6726466e6e0763771e580c616688e589782901d49111d06bbd72",
    "node/camera.cpp": "71d0085f5cffdfb0d8d5230d47244ba8bce427200d337220e48a89603c727045",
    "node/cullmgr.h": "998187c550ccf5c9845713fe4eaa8e0e342b3db281d023f109cd1fe23a24b362",
    "node/cullmgr.cpp": "f5f8d0092b15d7e32387f69f0f744d97535bd67ee246385ad99e219f1651bb2a",
    "input/eventq.h": "5ea9f613b34fc7ed241a8b81e95098c2320ef9c4cfdbb34ea7f95fd6ac1c239e",
    "input/eventq.cpp": "382f0d5bb4d0af9ce1dd2de3d770849634c6b9a79bff40290dbd8039d0d31668",
    "input/mouse.h": "1aec33d2db1c2c464135cfddfeee12dc9578bafe189dbbf92b964b19307e1e27",
    "gfx/sdlpipe.cpp": "4c0f191c3acc515a893aa0b5f57a2b6b0a51d8197b7fdfc65eacfe1a51636f4c",
    "data/base.h": "9bab5f9ce881a5c00f5e9b1500dde2c970261f7b58e59c5a696b9e826eda7ce4",
    "node/node.h": "e94bf8e31600fb41af6b1cf4b4723f4e6e687d6a2104f86ddfe7bfbfc1c41cf6",
    "node/node.cpp": "270a22e59797ced9d86a5ec024da78657df862cbc3a8aae5ef7ee6d930e0f31f",
    "node/root.h": "39a716790a076be6e57793fb43287a5a6d69244db39e89bcd17ced4138f36565",
    "node/root.cpp": "1fbe226319d9e5e50fa66cbe2f8348c61b9baea46cab0d0f8e7462530d7b9075",
    "node/cullable.h": "274e3b75a2b2a32fcb743c8c50787ce0e5238cc3f5705c8a8cf45d151e4d7542",
    "node/cullable.cpp": "a6a41679a9faa507d09e80188e78dd1f21eab35c6639db99db27858e5571a8e9",
    "node/linear.h": "77bca948356d6411847e4943c962281a5c5cce88f85060537b4ec1657841274c",
    "testgame.cpp": "a1a0713ca57614857055c46d67d354270557b89530380ffdf2846fc3db96b100",
}


def remove_span(source, start, end):
    first = source.index(start)
    return source[:first] + source[source.index(end, first):]


def header(text):
    text = replace_once(text, '#include "hooking.h"', '#include <cstdint>')
    text = text.replace('"vector/matrix34.h"', '"matrix34.h"')
    text = re.sub(r'check_size\((\w+), (0x[0-9A-F]+)\);', r'static_assert(sizeof(\1) == \2);', text)
    # Give each standalone module private storage instead of Windows globals.
    text = text.replace("ioEvent[32], Q", "ioEvent, Q[32]")
    text = re.sub(r"extern_var\(0x[\dA-F]+, ([^,]+), ([^)]+)\);", r"\1 \2 {};", text)
    return text


def input_code(source):
    # Only the event translators are standalone. Avoid the original graphics
    # setup, Windows callbacks and SDL's blocking poll loop.
    notices = source[:source.index("*/") + 2]
    body = source[source.index("void HandleMouseButtonEvent("):source.index("void HandleTextInput(")]
    # DOM physical key identities map to the SDL key names already accepted
    # by OpenMM2. All conversions to game input codes stay in the original C++.
    special = {
        "ESCAPE": "Escape", "BACKSPACE": "Backspace", "TAB": "Tab", "RETURN": "Enter",
        "LCTRL": "ControlLeft", "RCTRL": "ControlRight", "LSHIFT": "ShiftLeft",
        "RSHIFT": "ShiftRight", "SPACE": "Space", "CAPSLOCK": "CapsLock",
        "LEFT": "ArrowLeft", "UP": "ArrowUp", "DOWN": "ArrowDown", "RIGHT": "ArrowRight",
        "HOME": "Home", "END": "End", "PRIOR": "PageUp", "PAGEDOWN": "PageDown",
        "INSERT": "Insert", "DELETE": "Delete", "LGUI": "MetaLeft", "RGUI": "MetaRight",
        "MENU": "ContextMenu", "KP_MULTIPLY": "NumpadMultiply", "KP_DIVIDE": "NumpadDivide",
        "KP_MINUS": "NumpadSubtract", "KP_PLUS": "NumpadAdd", "KP_DECIMAL": "NumpadDecimal",
    }
    body += "\nSDL_Keycode browserKey(const char* code)\n{\n"
    for name in re.findall(r"case SDLK_(\w+):", body):
        if name in special:
            dom = special[name]
        elif name.isdigit():
            dom = "Digit" + name
        elif name.startswith("KP_") and name[-1].isdigit():
            dom = "Numpad" + name[-1]
        elif name.startswith("F") and name[1:].isdigit():
            dom = name
        elif len(name) == 1 and name.islower():
            dom = "Key" + name.upper()
        else:
            raise ValueError("Unmapped SDL key " + name)
        body += f'    if (!std::strcmp(code, "{dom}")) return SDLK_{name};\n'
    return notices + "\n" + body + "    return SDLK_UNKNOWN;\n}\n"


def one_frame(source):
    # Retain the upstream phase order and draw/exit branches. The JS host
    # schedules one iteration at a time. Functions without portable bodies
    # are explicit host boundaries, never calls into the Windows process.
    notices = source[:source.index("*/") + 2]
    loop = source[source.index("    while (MMSTATE.GameState == -1)"):source.index("    if (__VtPauseSampling)")]
    for old, new in [
        ("while (MMSTATE.GameState == -1)", "if (active)"),
        ("datTimeManager::Update();", "dispatch(Clock);"),
        ("gfxPipeline::Manage();", "dispatch(Manage);"),
        ("eqEventHandler::SuperQ->Update();", "dispatch(Events);"),
        ("MMAUDMGRPTR->Update();", "dispatch(Audio);"),
        ("gfxPipeline::m_EvtFlags & 1", "quit"),
        ("MMSTATE.Shutdown = 1;", "active = false;"),
        ("break;", "return 0;"),
    ]:
        loop = replace_once(loop, old, new)
    return notices + "\n" + loop


def cull_code(source):
    # The original manager owns the camera and render queues. The host
    # provides frame, clear and scene boundaries in place of Direct3D.
    source = remove_span(source, '#include "cullmgr.h"', 'asCullManager::asCullManager(')
    for method in ['BeginFrame', 'BeginScene', 'EndScene', 'EndFrame']:
        source = replace_once(source, f'gfxPipeline::{method}();', f'dispatch({method});')
    source = replace_once(source, 'gfxPipeline::Clear(3, BaseColor, 1.0, 0);', 'dispatch(Clear);')
    return source.replace('Warningf(', 'std::fprintf(stderr, ').replace('Errorf(', 'std::fprintf(stderr, ')


def timer_code(source):
    # Emscripten supplies milliseconds. Keep the engine's timer reset and
    # elapsed calculations, skipping the Windows counter calibration.
    source = remove_span(source, '#include "minwin.h"', 'Timer::Timer()')
    source = replace_once(source, '#include "timer.h"', '#include "timer.h"\n#include <emscripten.h>')
    source = remove_span(source, '    LARGE_INTEGER frequency;', '    StartTime = Ticks();')
    source = replace_once(source, 'Timer::Timer()\n{', (
        'Timer::Timer()\n{\n    TicksToSeconds = 0.001f;\n    TicksToMilliseconds = 1.f;'
    ))
    return source[:source.index('    if (dword_6A3D08 == 1)')] + (
        '    return static_cast<uint32_t>(static_cast<uint64_t>(emscripten_get_now()));\n}\n'
    )


def stage(root, output):
    if output.resolve().is_relative_to(root.resolve()):
        raise ValueError("The build directory must be outside OpenMM2")
    for name, digest in PINS.items():
        text = read_pinned(root / "src" / name, digest)
        if name.endswith(".h"):
            text = header(text)
        if name == "input/input.h":
            text = replace_once(text, "    static void Update();", "")
        elif name == "input/input.cpp":
            text = remove_span(text, "void ioInput::Update()", "void ioInput::Poll()")
        elif name == "node/camera.h":
            text = replace_once(text, "asCamera() = delete;", "asCamera() = default;")
            text = replace_once(text, "~asCamera() override = 0;", "~asCamera() override = default;")
            text = replace_once(text, "    virtual void Update() override;", "")
        elif name == "node/camera.cpp":
            text = remove_span(text, '#include "camera.h"', "void asCamera::DrawBegin()")
            text = replace_once(text, "gfxRenderState::SetCamera(matrix34D4);", "dispatch(CameraBegin);")
            name = "camera.inc"
        elif name == "node/cullmgr.cpp":
            name, text = "cullmgr.inc", cull_code(text)
        elif name == "data/timer.cpp":
            text = timer_code(text)
        elif name == "node/node.h":
            text = remove_span(text, "    virtual bool Save(", "    virtual const char* GetClassName(")
        elif name == "node/node.cpp":
            text = remove_span(text, "bool asNode::Save(", "const char* asNode::GetClassName(")
            text = replace_once(text, '#include "core/output.h"', '#include <cstdio>\n#include <cstdlib>\n#include <cstring>')
            text = text.replace("Errorf(", "std::fprintf(stderr, ").replace("_strdup(", "strdup(")
        elif name == "node/root.h":
            text = replace_once(text, "    void Init(bool nanSignal);", "")
        elif name == "node/root.cpp":
            text = remove_span(text, "void EnableNanSignal(", "asRoot::asRoot()")
            text = remove_span(text, "void asRoot::Init(", "bool asRoot::IsPaused()")
            text = remove_span(text, "    if (EnableNan)", "    asLinearCS::CurrentMatrix")
        elif name == "gfx/sdlpipe.cpp":
            name, text = "input.inc", input_code(text)
        elif name == "testgame.cpp":
            name, text = "frame.inc", one_frame(text)
        if any(token in text for token in ('"hooking.h"', 'stub<', 'extern_var(', 'check_size(')):
            raise ValueError(f"Process dependency remains in {name}")
        write(output / name, text)


if __name__ == "__main__":
    stage(Path(sys.argv[1]), Path(sys.argv[2]))
