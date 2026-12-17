#!/usr/bin/env python3
"""Resolve a browser cursor move before the following native mouse button."""
import json
import pathlib
import subprocess
import sys

args = sys.argv[1:]
check = args[:1] == ['--check']
if check:
    args = args[1:]
if len(args) != 1:
    raise SystemExit('Usage: apply-vgui-input-patches.py [--check] PRIVATE_SOURCE_ROOT')
root = pathlib.Path(args[0]).resolve()
package = pathlib.Path(__file__).resolve().parent.parent
reference = json.loads((package / 'side-module-reference.json').read_text())
pin = subprocess.check_output(['git', '-c', f'safe.directory={root}', '-C', str(root), 'rev-parse', 'HEAD'], text=True).strip()
if pin != reference['sourceCommit']:
    raise SystemExit(f'Wrong Source pin: {pin}')
file = root / 'vgui2/src/InputWin32.cpp'
original = 'bool CInputSystem::InternalCursorMoved(int x, int y)\n{\n'
replacement = original + '''#ifdef __EMSCRIPTEN__
\t// Browser move/down/up events can arrive in one engine poll. MousePressed
\t// chooses its target immediately, before the queued cursor message runs.
\t// Update the hit target now; retain normal queued position notifications.
\tUpdateCursorPosInternal( x, y );
#endif
'''
text = file.read_text()
if replacement in text:
    if text.count(replacement) != 1:
        raise SystemExit('Ambiguous VGUI input patch')
elif check:
    raise SystemExit('Missing VGUI cursor/button ordering patch')
elif text.count(original) != 1:
    raise SystemExit('Unknown VGUI cursor input context')
else:
    file.write_text(text.replace(original, replacement, 1))
print('VGUI cursor/button ordering patch verified')
