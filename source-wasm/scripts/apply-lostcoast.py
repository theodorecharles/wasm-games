#!/usr/bin/env python3
"""Enable Lost Coast's fisherman scene and keep its commentary dialogs centered."""
import argparse
import hashlib
from pathlib import Path

SCRIPTS = {
    'client': 'b35babb0e543ebc177a55e1904e7a943c6d9300d9b7c9c2e60f487952b7400c5',
    'server': 'c0635397bc050629bc7228819ec0f4605fd3d9b5559cc56fa2a4d697a5d2b8aa',
}
ANCHOR = '\tdefines = game["defines"]\n'
PROP = 'episodic/weapon_oldmanharpoon.cpp'
DIALOG = '\tvirtual void OnKeyCodePressed(vgui::KeyCode code);\n'
RECENTER = '''#ifdef __EMSCRIPTEN__
\tvoid OnScreenSizeChanged(int oldWidth, int oldHeight) override
\t{
\t\tBaseClass::OnScreenSizeChanged(oldWidth, oldHeight);
\t\tMoveToCenterOfScreen();
\t}
#endif
'''


def patch(module, script, check):
    # Both games use the HL2 VPCs. Keep the extra network class out of HL2.
    extra = ('\tif bld.env.GAMES == "hl2" and os.environ.get("SOURCE_WASM_GAME") == "lostcoast":\n'
             '\t\tdefines = defines + ["HL2_LOSTCOAST=1"]\n')
    if module == 'server':
        extra += f'\t\tsource = source + ["{PROP}"]\n'
    original = script.replace(ANCHOR + extra, ANCHOR, 1)
    if original.count(ANCHOR) != 1 or hashlib.sha256(original.encode()).hexdigest() != SCRIPTS[module]:
        raise ValueError(f'Unexpected {module} build script, check the Source pin')
    updated = original.replace(ANCHOR, ANCHOR + extra)
    if check and updated != script:
        raise ValueError(f'Missing Lost Coast {module} support, run a full build')
    return updated


def apply(root, check):
    jobs = []
    for module in SCRIPTS:
        file = root / 'game' / module / 'wscript'
        if file.resolve() != file:
            raise ValueError('Expected regular game build scripts')
        before = file.read_text()
        after = patch(module, before, check)
        if after != before:
            jobs.append((file, after))
    if not (root / 'game/server' / PROP).is_file():
        raise ValueError('Missing Lost Coast scene source')
    # Both dialogs can be created at the gameplay resolution and then
    # switch to the smaller menu resolution while they're still visible.
    header = root / 'gameui/CommentaryDialog.h'
    if header.resolve() != header or not header.is_file():
        raise ValueError('Missing Lost Coast dialog header')
    before = header.read_text()
    original = before.replace(DIALOG + RECENTER, DIALOG)
    if original.count(DIALOG) != 2 or 'OnScreenSizeChanged(' in original:
        raise ValueError('Unexpected Lost Coast commentary dialogs')
    after = original.replace(DIALOG, DIALOG + RECENTER)
    if after != before:
        if check:
            raise ValueError('Missing Lost Coast dialog resize support, run a full build')
        jobs.append((header, after))
    for file, text in jobs:
        file.write_text(text)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    apply(args.root.resolve(), args.check)
