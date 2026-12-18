"""List dependencies that remain external to Open1560's compiled objects."""

import argparse
import json
from pathlib import Path
import re
import shlex
import subprocess


def _object_inputs(build, startup=False, link=False):
    if link:
        # The engine's stream and polygon sources are compiled a second
        # time with the engine options. Inspect exactly those objects, even
        # if a previous build left other .o files on disk.
        rsp = build / "CMakeFiles/mm1_engine_link.dir/objects1.rsp"
        if not rsp.is_file():
            raise ValueError("No engine response file. Configure the Makefiles build with MM1_SDL_SYSROOT.")
        args = shlex.split(rsp.read_text(encoding="utf-8"))
        if not args:
            raise ValueError("Empty engine link object list")
        for item in args:
            path = Path(item)
            if (path.is_absolute() or ".." in path.parts or len(path.parts) < 3 or
                    path.parts[0] != "CMakeFiles" or path.parts[1] not in {
                        "mm1_startup.dir", "mm1_portability.dir", "mm1_engine_link.dir"
                    } or not item.endswith(".cpp.o")):
                raise ValueError("Unexpected engine input " + item)
            if not (build / path).is_file():
                raise ValueError("Missing engine object " + item)
            yield Path(*path.parts[2:]).as_posix().removesuffix(".o"), build / path
        return

    groups = ["mm1_portability", "mm1_asset_probe"]
    if startup:
        groups.append("mm1_startup")
    for target in groups:
        root = build / "CMakeFiles" / (target + ".dir")
        files = sorted(root.rglob("*.cpp.o"))
        if startup and target == "mm1_asset_probe":
            # Only the pinned stream and polygon objects also participate
            # in the application. Exclude the probe's own entry and adapters.
            files = [path for path in files if (root / "open1560") in path.parents]
        if not files:
            raise ValueError(f"No objects for {target}. Build the requested targets first.")
        for path in files:
            yield path.relative_to(root).as_posix().removesuffix(".o"), path


def _read_symbols(output):
    definitions, references = set(), set()
    for line in output.splitlines():
        fields = line.strip().split(maxsplit=2)
        if not fields:
            continue
        if fields[0] == "U":
            references.add(line.strip()[1:].strip())
        elif len(fields) == 3:
            definitions.add(fields[2])
    return definitions, references


def _failed_link(log, objects, references, definitions, previous=None):
    """Verify linker diagnostics against the same build's global symbol table."""
    requested = {}
    complete = False
    for line in log.read_text(encoding="utf-8").splitlines():
        if "error:" not in line:
            continue
        if re.fullmatch(r"em\+\+: error: '.*wasm-ld .*' failed \(returned \d+\)", line):
            complete = True
            continue
        diagnostic = re.fullmatch(r"wasm-ld: error: (.+\.cpp\.o): undefined symbol: (.+)", line)
        if not diagnostic or complete:
            raise ValueError("Unexpected or incomplete engine link diagnostic: " + line)
        path, name = diagnostic.groups()
        source = objects.get(path)
        if source is None or name not in references[source] or name in definitions:
            raise ValueError("Linker output does not match the engine objects: " + line)
        requested.setdefault(name, set()).add(source)
    if not requested or not complete:
        raise ValueError("Expected a complete failed wasm-ld link with missing symbols")
    result = {
        "missingCount": len(requested),
        "referencedBy": {k: sorted(v) for k, v in sorted(requested.items())},
    }
    if previous:
        prior = set(previous.read_text(encoding="utf-8").splitlines())
        if not prior or "" in prior:
            raise ValueError("Expected a non-empty list of previous linker names")
        result["comparison"] = {
            "priorCount": len(prior),
            "defined": sorted(prior & definitions),
            "stillMissing": sorted(prior & requested.keys()),
            "noLongerReportedWithoutDefinition": sorted(prior - requested.keys() - definitions),
            "newlyReported": sorted(requested.keys() - prior),
        }
    return result


def inventory(build, nm, startup=False, link=False, link_log=None, previous=None):
    if (link_log and not link) or (previous and not link_log):
        raise ValueError("Comparisons require --engine-link and --link-log")
    definitions = set()
    references = {}
    objects = {}
    for name, path in _object_inputs(build, startup, link):
        if name in objects:
            raise ValueError(f"Duplicate engine input {name} in {path} and {objects[name]}")
        objects[name] = path
        output = subprocess.check_output([nm, "-g", "-C", str(path)], text=True, encoding="utf-8")
        known, references[name] = _read_symbols(output)
        definitions.update(known)
    unresolved = {}
    for name, symbols in references.items():
        for symbol in symbols - definitions:
            unresolved.setdefault(symbol, []).append(name)
    result = {
        "objects": sorted(references),
        "externalCount": len(unresolved),
        "externalReferences": dict(sorted(unresolved.items())),
        "scope": (
            "Source object references before dead-code elimination, including toolchain libraries. "
            "These are not imports of the linked WebAssembly module."
        ),
    }
    if link:
        crt = "open1560/units/crt.cpp"
        if crt not in references or "GameStaticInit()" not in definitions:
            raise ValueError("Missing ordered startup object or definition")
        result["startup"] = {
            "definitionCount": len(definitions),
            "registrationReferences": sum(n.startswith("MetaClass* GetMetaClass<") for n in references[crt]),
            "codecReferences": sum(n.startswith("MetaType const* CreateMetaType_<") for n in references[crt]),
            "externalReferences": sorted(references[crt] - definitions),
        }
        if link_log:
            selected = {p.relative_to(build).as_posix(): n for n, p in objects.items()}
            result["strictLink"] = _failed_link(link_log, selected, references, definitions, previous)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("--nm", default="llvm-nm")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--startup", action="store_true",
                      help="Include application startup and exclude the standalone diagnostic entry")
    mode.add_argument("--engine-link", action="store_true",
                      help="Inspect the exact CMake Makefiles mm1_engine_link object list after compiling")
    parser.add_argument("--link-log", type=Path,
                        help="Validate a complete unresolved-symbol wasm-ld failure against the selected objects")
    parser.add_argument("--compare-missing", type=Path,
                        help="Prior missing names, one demangled name per line, for use with --link-log")
    args = parser.parse_args()
    print(json.dumps(inventory(args.build, args.nm, args.startup, args.engine_link,
                               args.link_log, args.compare_missing), indent=2))
