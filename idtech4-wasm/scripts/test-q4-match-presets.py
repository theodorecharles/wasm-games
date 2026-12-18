#!/usr/bin/env python3
"""Check managed Quake 4 presets against local declarations. No game or host is started."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from zipfile import BadZipFile, ZipFile

ROOT = Path(__file__).resolve().parents[1]
WORK = Path(os.environ.get('IDTECH4_WORK_ROOT') or ROOT / '.work').expanduser()


def require(ok, reason):
    if not ok:
        raise SystemExit('Quake 4 preset check failed: ' + reason)


def presets():
    # Load the actual argument builder. Do not construct a runtime or provision data.
    js = """
    const {rotation, matchArgs, sdk} = require(process.argv[1]);
    const rows = rotation.map(map => [map, matchArgs('fixture', 28004, map)]);
    process.stdout.write(JSON.stringify([rows, sdk['pak0.pk4']]));
    """
    run = subprocess.run(['node', '-e', js, ROOT / 'server/quake4/runtime.cjs'],
                         capture_output=True, timeout=10)
    require(run.returncode == 0, 'runtime exports unavailable')
    rows, digest = json.loads(run.stdout)
    require(rows and len({m for m, _ in rows}) == len(rows), 'empty or repeated rotation')
    for token, args in rows:
        require(re.fullmatch(r'mp/[a-z0-9_]+', token), 'map token')
        require(args[-2:] == ['+spawnServer', token], 'spawn target')
        prefix = args[:-2]
        require(len(prefix) % 3 == 0 and all(k == '+set' for k in prefix[::3]), 'argument groups')
        config = dict(zip(prefix[1::3], prefix[2::3]))
        require(len(config) * 3 == len(prefix), 'duplicate setting')
        expected = dict(fs_game='baseoq4', fs_game_base='q4base', com_nextGameModule='game_mp',
                        si_map=token, si_gameType='DM', si_maxPlayers='8', si_warmup='0',
                        bot_enable='1', bot_characters='1', bot_minPlayers='2')
        require(expected.items() <= config.items(), 'map, mode, capacity or bot configuration')
    return [m for m, _ in rows], digest


def check_maps(root, rotation):
    # Later numbered stock packs override earlier declarations. Read only map
    # declarations and directory metadata, never the map or its compiled assets.
    defs, sizes = {}, {}
    files = {f'maps/{token}.{ext}' for token in rotation for ext in ('map', 'proc', 'cm')}
    for path in sorted(root.glob('pak[0-9][0-9][0-9].pk4')):
        with ZipFile(path) as archive:
            for entry in archive.infolist():
                key = entry.filename.lower()
                if key in files:
                    sizes[key] = entry.file_size
                elif key in ('def/maps.def', 'def/raven_mappack.def'):
                    defs[key] = archive.read(entry).decode('latin1')
    require(files == sizes.keys() and all(sizes.values()), 'missing or empty map components')
    pattern = r'^\s*mapDef\s+"?(mp/\w+)"?\s*\{([^}]*)\}'
    declared = {k.lower(): v for text in defs.values()
                for k, v in re.findall(pattern, text, re.I | re.M)}
    for token in rotation:
        require(re.search(r'^\s*"DM"\s+"1"', declared.get(token, ''), re.I | re.M),
                'selected map does not declare DM')


def check_sdk(expected):
    sdk = WORK / 'openq4-game/src/mpgame'
    modes = (sdk / 'mp/GameTypes.cpp').read_text()
    require(re.search(r'\bsi_gameTypeArgs\[\]\s*=\s*\{[^}]*"DM"', modes), 'MP mode unavailable')
    cvars = (sdk / 'gamesys/SysCvar.cpp').read_text()
    for name in ('bot_enable', 'bot_characters', 'bot_minPlayers'):
        require(re.search(rf'\bidCVar\s+{name}\(\s*"{name}"', cvars), 'MP bot setting unavailable')
    bots = (sdk / 'bots/Bot.cpp').read_text()
    require('CheckMinPlayers();' in bots and 'bot_minPlayers.GetInteger()' in bots,
            'MP population maintenance unavailable')
    pack = WORK / 'openq4/build/web/baseoq4/pak0.pk4'
    require(hashlib.sha256(pack.read_bytes()).hexdigest() == expected, 'SDK pack digest')
    with ZipFile(pack) as archive:
        names = {e.filename.lower() for e in archive.infolist()
                 if e.file_size and re.fullmatch(r'botfiles/characters/[^/]+\.bot', e.filename, re.I)}
    require(len(names) >= 2, 'insufficient bot character declarations')
    return len(names)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('q4base', type=Path, nargs='?',
                     default=Path.home() / 'wasm-game-data/quake4/q4base')
    args = cli.parse_args()
    try:
        maps, digest = presets()
        check_maps(args.q4base.expanduser(), maps)
        count = check_sdk(digest)
    except (OSError, subprocess.SubprocessError, BadZipFile, ValueError):
        raise SystemExit('Quake 4 preset check failed: verify runtime, work root and q4base inputs') from None
    print(f'Quake 4 preset metadata passed: {len(maps)} maps, {count} bot characters')
