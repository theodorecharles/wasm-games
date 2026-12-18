#!/usr/bin/env python3
"""Exercise the pre-login hook against a disposable native fixture."""
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
assert len(sys.argv) == 2, 'Usage: test-native-launch.py PREPARED_SOURCE'
game = (Path(sys.argv[1]) / 'SurrealEngine/GameApp.cpp').read_text()
assert game.index('browserPlayer = args[i + 1]') < game.index('new Engine(info)') < game.index(
    'Openut_PrepareLaunch(browserPlayer.c_str())') < game.index('live->Run()')
source = (root / 'runtime/openut_exports.cpp').read_text()
with tempfile.TemporaryDirectory(prefix='openut-startup-') as folder:
    temp = Path(folder)
    (temp / 'openut-startup.inc').write_text(source[source.index('void Openut_PrepareLaunch('):
                                                     source.index('void Openut_StartLoop()')])
    executable = temp / 'startup'
    subprocess.run(['c++', '-std=c++20', '-Wall', '-Wextra', '-I', temp,
                    root / 'tests/browser-startup.cpp', '-o', executable], check=True)
    subprocess.run([executable], cwd=temp, check=True)
