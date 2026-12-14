#!/usr/bin/env python3
"""Build the private GOG game and its WebAssembly host outside the worktree."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import argparse
import os
import shutil
import subprocess

project = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("checkout", type=Path)
parser.add_argument("guest", type=Path, help="Directory containing gen/ and rider.a")
parser.add_argument("out", type=Path)
args = parser.parse_args()
repo, guest, out = (path.resolve() for path in (args.checkout, args.guest, args.out))
if out.is_relative_to(project.parent):
    raise SystemExit("Keep translated objects and builds outside the worktree.")
if subprocess.check_output(["git", "-C", repo, "rev-parse", "HEAD"], text=True).strip() != "a08ee6efa564137b5342af348c8de687de69d8bd":
    raise SystemExit("Unexpected MotoRacerRecomp revision.")
os.umask(0o077)
src = repo / "runtime/src"
web = project / "web"
site, obj = out / "site", out / "obj"
for directory in (obj, site):
    directory.mkdir(exist_ok=True, parents=True)

def write(name, data):
    path = obj / name
    if not path.exists() or path.read_text() != data:
        path.write_text(data)
    return path

# Only the portable file implementation from the POSIX host is needed.
posix = (src / "platform/posix.cpp").read_text()
write("fs.inc", posix[posix.index("FileInfo info_from("):posix.index("class PosixHostInfo")])
gpu = (src / "dx/d3d_gpu.cpp").read_text()
write("textures.inc", gpu[gpu.index("uint32_t expand16("):gpu.index("void write_tga(")])
# Reuse the port's HUD grouping and placement. WebGL takes TL vertices so the
# pixel grid and texture sampling are handled by our renderer.
hud = gpu[gpu.index("struct HudQuad {"):gpu.index("std::vector<uint32_t> frame_indices;")]
hud += gpu[gpu.index("float hud_factor()"):gpu.index("        // texel snapping on the enlarged grid:")]
hud = hud.replace("float k = hud_factor(), rt_scale = static_cast<float>(rt_w) / static_cast<float>(g_w);",
                  "float k = hud_factor();")
write("hud.inc", hud + "    }\n}\n")
# The Windows event pump is synchronous. Pull browser input and produce
# audio even while the game waits in menus without drawing new frames.
game = (src / "win32/user32.cpp").read_text()
marker = "void pump_host_events() {"
assert game.count(marker) == 1
pump = write("user32.cpp", "extern void browser_tick();\n" + game.replace(marker, marker + "\n    browser_tick();"))
main_text = (src / "core/main.cpp").read_text()
# Only the event queue is needed. The main page owns the display and devices.
start = main_text.index("    if (!SDL_Init(SDL_INIT_VIDEO")
end = main_text.index("#ifdef RECOMP_GAME_MODULE", start)
main = write("main.cpp", "extern bool use_webgl();\n" + main_text[:start] + """
    setenv("MOTORACER_RENDERER", use_webgl() ? "d3d" : "software", 1);
    setenv("MOTORACER_DISPLAY_HZ", "60", 1);
    setenv("MOTORACER_VSYNC", "0", 1);
    setenv("MOTORACER_FRAMERATE", "60", 1);
    if (!SDL_Init(SDL_INIT_EVENTS)) fatal("SDL_Init failed: %s", SDL_GetError());
""" + main_text[end:])
window = (src / "host/host_window.cpp").read_text()
window = write("host_window.cpp", window[:window.index("SDL_Window *ensure_window()")] +
               "SDL_Window *ensure_window() { return nullptr; }\nvoid toggle_fullscreen() {}\n" +
               window[window.index("}  // namespace host"):])
# Leave the subtitle above the title logo blank. Removing the override
# entirely would advertise the desktop Direct3D edition in software mode.
hooks = (src / "game/game_hooks.cpp").read_text()
subtitle = 'to[] = "RECOMPILED"'
if hooks.count(subtitle) != 1:
    raise SystemExit("Unexpected title subtitle in the pinned runtime")
hooks = write("game_hooks.cpp", hooks.replace(subtitle, 'to[] = ""'))
misc_text = (src / "win32/misc_dlls.cpp").read_text()
misc = write("misc_dlls.cpp", misc_text[:misc_text.index("// ---------- DPLAYX:")])
exclude = {"host_gpu.cpp", "d3d_gpu.cpp", "host_audio.cpp", "installer.cpp", "user32.cpp", "main.cpp", "host_window.cpp", "game_hooks.cpp"}
files = [p for sub in ("core", "win32", "dx", "host", "game", "game/natives")
         for p in (src / sub).iterdir() if p.suffix in (".cpp", ".c") and p.name not in exclude]
files = [p for p in files if p.name != "misc_dlls.cpp"]
files += [main, pump, window, hooks, misc, web / "platform.cpp", web / "host.cpp", web / "play-link.cpp", web / "renderer.cpp"]
flags = ["-O2", "-fwasm-exceptions", "-ffp-contract=off", "-fno-strict-aliasing", "-fwrapv", "-sSUPPORT_LONGJMP=wasm",
         "-D_setjmp=setjmp", "-D_longjmp=longjmp", "-DRECOMP_COMPACT_GUEST", "-DRECOMP_GUEST_HEAP_KB=65536",
         "-DNDEBUG"]
flags += ["-I" + str(d) for d in (src, src.parent / "include", src / "win32", src / "dx", src / "platform", src / "core", guest / "gen", obj)]
stamp = write("flags.txt", "\n".join(flags) + "\n" + subprocess.check_output(["emcc", "--version"], text=True))
headers = list(src.parent.rglob("*.h")) + list((guest / "gen").glob("*.h")) + [stamp, obj / "fs.inc"]
newest = max(p.stat().st_mtime_ns for p in headers)

def compile_source(p):
    target = obj / (p.name + ".o")
    extra = max((obj / name).stat().st_mtime_ns for name in ("textures.inc","hud.inc")) if p.name == "renderer.cpp" else 0
    if not target.exists() or target.stat().st_mtime_ns < max(newest, extra, p.stat().st_mtime_ns):
        compiler = ["em++","-std=c++20"] if p.suffix == ".cpp" else ["emcc","-std=c11"]
        subprocess.run(compiler + flags + ["-c", p, "-o", target], check=True)
    return target

with ThreadPoolExecutor(max_workers=int(os.environ.get("JOBS", "4"))) as jobs:
    objects = list(jobs.map(compile_source, sorted(files)))
print("Host objects:", len(objects), flush=True)
libs = objects + [guest / "rider.a"]
output = site / "motoracer.js"
if not output.exists() or not output.with_suffix(".wasm").exists() or output.stat().st_mtime < max(p.stat().st_mtime for p in libs + [Path(__file__)]):
    subprocess.run(["em++", "-O2", "-fwasm-exceptions", "-sSUPPORT_LONGJMP=wasm", "-sUSE_SDL=3", "-sSTACK_SIZE=4194304",
                    "-sINITIAL_MEMORY=167772160", "-sALLOW_MEMORY_GROWTH=1",
                    "-sMODULARIZE=1", "-sEXPORT_NAME=createMotoRacer", "-sEXIT_RUNTIME=1",
                    "-sENVIRONMENT=worker,node", "-sEXPORTED_RUNTIME_METHODS=FS,ENV,callMain,WORKERFS,NODEFS",
                    "-lworkerfs.js", "-lnodefs.js", *libs, "-o", output], check=True)
for p in web.iterdir():
    if p.suffix in (".js", ".html", ".css"):
        shutil.copy2(p, site / p.name)
shutil.copy2(repo / "LICENSE", site / "MotoRacerRecomp-LICENSE.txt")
print("Local build:", output)
