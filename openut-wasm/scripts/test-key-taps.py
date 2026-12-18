#!/usr/bin/env python3
"""Compile the actual production poll function, plus the old-code negative control."""
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
relative = 'SurrealWidgets/src/window/sdl2/sdl2_display_window.cpp'
assert len(sys.argv) == 3, 'Usage: test-key-taps.py FIXED_SOURCE ORIGINAL_SOURCE'
for source, expected in zip(sys.argv[1:], [0, 2]):
    text = (Path(source) / relative).read_text()
    start = text.index('void SDL2DisplayWindow::ProcessEvents()')
    end = text.index('\nvoid SDL2DisplayWindow::RunLoop()', start)
    with tempfile.TemporaryDirectory(prefix='openut-key-taps-') as tmp:
        temp = Path(tmp)
        (temp / 'process-events.inc').write_text(text[start:end])
        executable = temp / 'key-taps'
        subprocess.run(['c++', '-std=c++17', '-D__EMSCRIPTEN__=1', '-I', tmp,
                        str(root / 'tests/key-taps.cpp'), '-o', str(executable)], check=True)
        result = subprocess.run([str(executable)])
        assert result.returncode == expected, (source, result.returncode, expected)
print('Fixed backend passes; original backend reproduces lost short key presses.')
