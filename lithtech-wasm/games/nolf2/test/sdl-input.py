"""Run the native input test with the same source and defines as the web engine."""

from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

game = Path(__file__).resolve().parents[1]
if len(sys.argv) != 2:
    sys.exit("Usage: python3 test/sdl-input.py PRIVATE_OUTPUT_DIRECTORY")
output = Path(sys.argv[1]).resolve()
flags = output / "build-web/engine/CMakeFiles/nolf2_engine.dir"
definitions = next(line.split("=", 1)[1] for line in (flags / "flags.make").read_text().splitlines()
                   if line.startswith("CXX_DEFINES ="))
includes = shlex.split((flags / "includes_CXX.rsp").read_text())
# The build container uses these two mount points. Native builds already
# have absolute host paths.
includes = [flag.replace("-I/game/", f"-I{game}/").replace("-I/private-output/", f"-I{output}/")
            for flag in includes]
sdl = subprocess.check_output(["pkg-config", "--cflags", "--libs", "sdl2"], text=True)
with tempfile.TemporaryDirectory(prefix="nolf2-input-") as work:
    executable = Path(work) / "input"
    subprocess.run([
        "clang++", *shlex.split(definitions), *includes,
        "-include", game / "port/engine/include/nolf2_engine_port.h",
        "-std=gnu++98", "-fpermissive", "-Wno-address-of-temporary", "-Wno-write-strings",
        "-ffunction-sections", "-fdata-sections", "-O1", "-Wl,--gc-sections",
        game / "test/sdl-input.cpp", *shlex.split(sdl), "-o", executable
    ], check=True)
    subprocess.run([executable], check=True)
