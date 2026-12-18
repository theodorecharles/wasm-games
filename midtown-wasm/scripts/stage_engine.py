"""Stage selected, pinned C++ sources in the build tree, never in the checkout."""

import argparse
import hashlib
from pathlib import Path


def read_pinned(path, digest):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError(f"Expected pinned engine file {path}")
    return raw.decode("utf-8")


def replace_once(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f"Expected exactly one occurrence of {old!r}")
    return source.replace(old, new)


def write(path, contents):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists() or contents != path.read_text():
        path.write_text(contents)


def open1560(root, output):
    from open1560_math import ASSEMBLY_DIGEST, math_source, globals_source
    from open1560_startup import PORTS as STARTUP, split_input, split_options
    from open1560_storage import STORAGE
    from open1560_video import VIDEO, split_pixel_format
    from open1560_units import units
    from open1560_units.input import shutdown
    from open1560_units.textures import _PIXELS, _SURFACES

    ports = {**STARTUP, **STORAGE, **VIDEO}

    source = root / "code/midtown"
    assembly = read_pinned(source / "game.asm", ASSEMBLY_DIGEST)
    write(output / "native_math.cpp", math_source(assembly))
    write(output / "native_globals.cpp", globals_source(assembly))
    # Quoted includes such as "callback.h" resolve relative to other
    # engine files. Stage the C++ tree without assembly or media.
    patches = {
        "arts7/camera.h": (
            "2546241d5f2ab1784aa0530a402f2a0849acbc3b395a263c979db00cc1340dd5",
            [("    Vector3 bg_color_ {};", "    friend class mmScreenClearFlunky;\n"
              "    friend class asRenderWeb;\n    friend class mmCullCity;\n"
              "    friend class asForm;\n    friend class VehicleSelectBase;\n    friend class MenuManager;\n"
              "    friend void fix_clip();\n    Vector3 bg_color_ {};")],
        ),
        "mmgame/game.cpp": (
            "05be345c1d2e302890374292e8e4631623a27bf1af299667f19a01959ff1df98",
            [('#include "game.h"', '#include "game.h"\n#include "position_files.h"'),
             ("        i32 max_posi = 0;\n        WIN32_FIND_DATAA find_data;\n\n"
              '        if (HANDLE find_handle = FindFirstFileA("posi*.csv", &find_data); find_handle != INVALID_HANDLE_VALUE)\n'
              "        {\n            do\n            {\n"
              "                max_posi = (std::max) (max_posi, std::atoi(&find_data.cFileName[4]));\n"
              "            } while (FindNextFileA(find_handle, &find_data));\n\n"
              "            FindClose(find_handle);\n        }",
              "        const int max_posi = mm1::lastPositionIndex();")],
        ),
        "data7/callback.h": (
            "d1c028ce6e6301853f010b477084fc8f9778abd5050da6ae284c1f158aabd18f",
            [("#else\n#    error This optimisation might not be valid",
              "#elif !defined(__wasm__)\n#    error This optimisation might not be valid")],
        ),
        "core/string.h": (
            "25d0453fcb060703bd43ea4a21563fa9dee3460966b765c19e4b50750b86156c",
            [("#define arts_strtok strtok_s", '#include "wasm_strings.h"')],
        ),
        "mmdyna/poly.h": (
            "e31161e98b3c7619027e1fba1b9c7d86b6ebbe68a78910d014736c496a4cbf9a",
            [("class mmPolygon\n{", "class mmPolygon\n{\n    friend struct WasmGroundQuery;\n"
              "    friend class asRenderWeb;\n    friend class mmBoundTemplate;\n    friend class mmWheelCheap;")],
        ),
        # Only pointers to these platform structures appear in the
        # declarations. The audio backend and Win32 exception handler
        # themselves are excluded from the standalone math/data targets.
        "mmaudio/manager.h": (
            "e4d2a66de68185b15c9a225bba74fa12b1581060018e9c604f480b0283f079cc",
            [("#include <guiddef.h>\n\n#include <eax.h>", "struct EAX_REVERBPROPERTIES;"),
             ("    AudSound** Streams;", "    AudStream** Streams;")],
        ),
        "memory/stack.h": (
            "360b5723c1b7e3f160fa4b7e74bb704e2ebd0e22136bcf6f7fe1dfecbbba2b7c",
            [("i32 ExceptionFilter(", "struct _EXCEPTION_POINTERS;\ni32 ExceptionFilter(")],
        ),
        "memory/alloca.h": (
            "8e26cc0164295ef57107d41f1769b4a6b144f6f6c10c3c52aec14a1e972ea36a",
            [("#include <malloc.h>", "#include <alloca.h>"), ("_alloca(", "alloca(")],
        ),
        "mmnetwork/network.h": (
            "d9ca2be2c6ccd1026dbfc3553bd877974bd20cd6d21bbcb038e343dd2cc9056e",
            [("#include <dplobby.h>", '#include "platform_types.h"'),
             ("    b32 in_session_;", "    i32 in_session_;"),
             ("    bool InSession() const", "    DPID LocalPlayerID() const { return player_id_; }\n\n"
              "    bool InSession() const"),
             ("    b32 in_lobby_;", "    i32 in_lobby_;")],
        ),
        "pcwindis/setupdata.h": (
            "6248e41cca304e4dc5f9c781fc8f744281f059da395c6bf0ce181ae6b4964646",
            [("#include <guiddef.h>", '#include "platform_types.h"')],
        ),
        "mmbangers/banger.cpp": (
            "facd3b9eb08304251e0a4628c39f7e305c7fdba1d5705887c852f5a97d0d9270",
            [("u32 mmUnhitBangerInstance::SizeOf()", "usize mmUnhitBangerInstance::SizeOf()"),
             ("u32 mmHitBangerInstance::SizeOf()", "usize mmHitBangerInstance::SizeOf()")],
        ),
        "mmcity/inst.cpp": (
            "89efd164be97d0eddd96c932988ff48517cb74cc76f9dd1698cc38b0cf3b51f7",
            [("u32 mmMatrixInstance::SizeOf()", "usize mmMatrixInstance::SizeOf()")],
        ),
        "mmcity/cullcity.cpp": (
            "032a2016be71d98a1528ede66f4c456d6e202794d1b0647102110ce4f3ddd846",
            [("    StaticLog = as_raw", "#ifdef ARTS_DEV_BUILD\n    StaticLog = as_raw"),
             ("    Loader()->BeginTask(LOC_STRING(MM_IDS_LOADING_CITY_LAYOUT))",
              "#endif\n    Loader()->BeginTask(LOC_STRING(MM_IDS_LOADING_CITY_LAYOUT))"),
             ("    CullMgr()->AddPage(ShowRenderStats);",
              "#ifdef ARTS_DEV_BUILD\n    CullMgr()->AddPage(ShowRenderStats);"),
             ("        delete StaticLog;\n    }", "        delete StaticLog;\n    }\n#endif")],
        ),
        "mmcity/portal.cpp": (
            "2a8909876880b42b7d2db302a922a073b154d4ed6872e61c2f2f920eba95b31f",
            [("    CullMgr()->AddPage([this] { Stats(); });",
              "#ifdef ARTS_DEV_BUILD\n    CullMgr()->AddPage([this] { Stats(); });\n#endif"),
             ("void asPortalWeb::Stats()", "#ifdef ARTS_DEV_BUILD\nvoid asPortalWeb::Stats()"),
             ("#ifdef ARTS_DEV_BUILD\nvoid asPortalWeb::AddWidgets", "void asPortalWeb::AddWidgets")],
        ),
        "mmai/aiVehicleOpponent.cpp": (
            "25136635bb25437cc33fcf1c8ad945fed78bf96ab7035278ecd85f8439db91d2",
            [("void aiVehicleOpponent::DrawTargetPt()",
              "#ifdef ARTS_DEV_BUILD\nvoid aiVehicleOpponent::DrawTargetPt()"),
             ("void aiVehicleOpponent::Init(", "#endif\n\nvoid aiVehicleOpponent::Init(")],
        ),
        # Stats is declared only in development builds in aiMap.h.
        "mmai/aiMap.cpp": (
            "b7c6c54599b18bc2f0faf709b7a835b4dbc205a13c392e479e472e311bd17e0e",
            [("void aiMap::Stats()", "#ifdef ARTS_DEV_BUILD\nvoid aiMap::Stats()"),
             ("void aiMap::UpdatePaused()", "#endif\n\nvoid aiMap::UpdatePaused()")],
        ),
        # Lookup uses uppercase names. Insert must store the same key.
        "agi/agilib.h": (
            "680abb9974bebe27720c9896d699edd15240ae4391f27030c82e20d779735fd9",
            [("lookup_.Insert(name,", "lookup_.Insert(buffer,")],
        ),
    }
    units(assembly, source, output, write, ports, patches)
    # Test the exact production decoder without creating the texture,
    # renderer, or hash table globals in a small standalone executable.
    codec, split, _ = _SURFACES.partition("\n#else\n} // namespace")
    if not split or "struct JpegReader" not in codec:
        raise ValueError("Expected the Open1560 JPEG adapter")
    write(output / "units/jpeg_reader.inl",
          _PIXELS[_PIXELS.index("u32 jpegStep("):] + codec + "\n#endif\n")
    files = list(source.rglob("*.h")) + list(source.rglob("*.cpp"))
    for name, (digest, transform) in ports.items():
        contents = transform(read_pinned(source / name, digest))
        if name == "eventq7/sdlevent.cpp":
            contents, translator = split_input(contents)
            write(output / "eventq7/sdl_translate.inl", translator)
        elif name == "midtown.cpp":
            contents, options = split_options(contents)
            write(output / "launch_options.cpp", options)
        elif name == "agisdl/sdlswpipe.cpp":
            contents, pixel_format = split_pixel_format(contents)
            write(output / "agisdl/sdl_pixel.inl", pixel_format)
        elif name == "pcwindis/dxinit.cpp":
            contents = shutdown(contents)
        write(output / name, contents)
    for name, (digest, replacements) in patches.items():
        contents = read_pinned(source / name, digest)
        for old, new in replacements:
            contents = replace_once(contents, old, new)
        write(output / name, contents)
    for path in files:
        name = path.relative_to(source)
        if name.as_posix() not in patches and name.as_posix() not in ports:
            target = output / name
            target.parent.mkdir(parents=True, exist_ok=True)
            data = path.read_bytes()
            if not target.exists() or target.read_bytes() != data:
                target.write_bytes(data)


def openmm2(root, output):
    # Keep the original GPL notices and math implementations. The Win32
    # initialization after the methods is not part of the portable library.
    source = root / "src/vector"
    pins = {
        "matrix34.h": "b62822688a30e09c9b4cca8f0cad2c74eb1b92a86a727e149576efb86a3d1cc3",
        "matrix34.cpp": "14f6af94d86683beb4085bcfb322c5ee995427238259234954f5119fc95f2d3a",
        "matrix44.h": "bcac642a3ee0fa1f2593e296dd4352bb43ddc2704ea01c8d9aa831526e29d6b2",
        "matrix44.cpp": "137da63f6b070ab6bcb25d0ab1c89957b17bbfc9171fcb91c8a879ea8e79b476",
    }
    for name, digest in pins.items():
        contents = read_pinned(source / name, digest)
        if name.endswith(".h"):
            contents = replace_once(contents, '#include "hooking.h"', "")
            contents = replace_once(contents, "check_size(", "static_assert(sizeof(")
            cls = Path(name).stem.capitalize()
            contents = replace_once(contents, f"sizeof({cls}, ", f"sizeof({cls}) == ")
        else:
            contents, marker, _ = contents.partition("\nrun_once([] {")
            if not marker:
                raise ValueError(f"Expected Windows registration block in {name}")
        write(output / name, contents)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("engine", choices=("open1560", "openmm2"))
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.resolve().is_relative_to(args.source.resolve()):
        parser.error("The stage directory must be outside the pinned source checkout")
    (open1560 if args.engine == "open1560" else openmm2)(args.source, args.output)
