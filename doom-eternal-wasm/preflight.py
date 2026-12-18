"""Verify the pinned toolchain and a Steam or GOG installation without running game code."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
PIN = json.loads((HERE / 'upstream.json').read_bytes())
APP = PIN['steam_app']
DEFAULT_CHECKOUT = Path.home() / 'Projects' / PIN['project']


def git(root, *args):
    return subprocess.check_output(['git', '-C', str(root), *args], text=True).strip()


def prepare(root):
    if not root.exists():
        root.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(['git', 'clone', '--filter=blob:none', '--no-checkout',
                        PIN['repository'], str(root)], check=True)
        git(root, 'checkout', '--detach', PIN['revision'])
    # Never advance or reset an existing checkout as part of a status check.
    for folder, target, child in [
        (root, PIN['revision'], 'framework'),
        (root / 'framework', PIN['framework'], 'third_party/spirv-cross')
    ]:
        if git(folder, 'rev-parse', 'HEAD') != target:
            raise ValueError(f'Existing checkout differs from the pin at {folder.name}')
        if not (folder / child / '.git').exists():
            git(folder, 'submodule', 'update', '--init', '--depth', '1', '--', child)


def release_hashes(script, edition='steam'):
    """Read upstream's data literals. Do not source its macOS installer."""
    releases = {'steam': ('Steam', 'SHA_STEAM'), 'gog': ('GOG', 'SHA_GOG')}
    if edition not in releases:
        raise ValueError('Unknown release')
    label, table = releases[edition]

    def entries(label):
        match = re.search(r'^' + label + r'=\(([^)]*)\)', script, re.MULTILINE)
        if not match:
            raise ValueError(f'Missing upstream {label} list')
        return match.group(1).split()
    names, hashes = entries('FILES'), entries(table)
    if (names != PIN['binaries'] or len(names) != len(hashes)
            or not all(re.fullmatch(r'[a-f0-9]{64}', s) for s in hashes)):
        raise ValueError(f'Unexpected {label} compatibility list')
    return dict(zip(names, hashes))


def project(root, edition='steam'):
    # In a partial checkout, the offline check must fail if a pinned object is absent.
    options = ('--no-lazy-fetch',) if edition == 'gog' else ()
    for key, folder in [('revision', root), ('framework', root / 'framework'),
                        ('spirv_cross', root / 'framework/third_party/spirv-cross')]:
        if not (folder / '.git').exists() or git(folder, *options, 'rev-parse', 'HEAD') != PIN[key]:
            raise ValueError(f'Check {key} against upstream.json')
    return release_hashes(git(root, *options, 'show', 'HEAD:scripts/build.sh'), edition)


def pairs(file):
    if not file.is_file():
        return []
    text = file.read_text(encoding='utf-8-sig')
    return re.findall(r'"([^"\n]+)"[ \t]+"([^"\n]*)"', text)


def find_install(root):
    apps = root / 'steamapps'
    libraries = [root] + [Path(v) for k, v in pairs(apps / 'libraryfolders.vdf')
                          if k.lower() == 'path' and Path(v).is_absolute()]
    for library in dict.fromkeys(libraries):
        apps = library / 'steamapps'
        manifest = apps / ('appmanifest_' + APP + '.acf')
        fields = {k.lower(): v for k, v in pairs(manifest)}
        if fields.get('appid') != APP:
            continue
        name = fields.get('installdir', '')
        if name != PIN['steam_directory']:
            raise ValueError('Unexpected Steam app directory')
        return apps / 'common' / name, fields
    return None, {}


def status(root, expected):
    game, fields = find_install(root)
    if game is None:
        return {'state': 'missing'}
    total = int(fields.get('bytestodownload', 0))
    done = int(fields.get('bytesdownloaded', 0))
    staged = int(fields.get('bytesstaged', 0))
    stage_size = int(fields.get('bytestostage', 0))
    progress = dict(downloaded=done, download_bytes=total, staged=staged, stage_bytes=stage_size,
                    disk_free=shutil.disk_usage(game.parents[1]).free)
    if fields.get('stateflags') != '4' or done < total or staged < stage_size:
        # Steam may leave the counters in its manifest unchanged until the install commits.
        # Distinguish physical allocation from the advertised final sizes of sparse files.
        staging = game.parents[1] / 'downloading' / APP
        allocated = 0
        for item in staging.rglob('*'):
            try:
                if item.is_file() and not item.is_symlink():
                    allocated += item.stat().st_blocks * 512
            except FileNotFoundError:
                continue  # A download moved into common/ during the scan.
        return {'state': 'incomplete', 'staging_allocated_bytes': allocated, **progress}
    return check_files(game, expected, **progress)


def check_files(game, expected, **progress):
    """Check the four release files and inventory the local base directory."""
    checks = {}
    for name, wanted in expected.items():
        f = game / name
        if not f.is_file():
            checks[name] = 'missing'
            continue
        with f.open('rb') as handle:
            matches = hashlib.file_digest(handle, 'sha256').hexdigest() == wanted
        checks[name] = 'matched' if matches else 'unsupported'
    base = game / 'base'
    assets = [p.stat().st_size for p in base.rglob('*') if p.is_file() and not p.is_symlink()]
    usable = bool(sum(assets)) and all(checks[n] == 'matched' for n in PIN['binaries'])
    return {'state': 'matched' if usable else 'check-files', **progress, 'binaries': checks,
            'asset_files': len(assets), 'asset_bytes': sum(assets),
            'assets_over_4_gib': sum(size >= 2**32 for size in assets)}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--checkout', type=Path, default=os.environ.get('ETERNAL_RECOMP', DEFAULT_CHECKOUT))
    source = ap.add_mutually_exclusive_group()
    source.add_argument('--steam-root', type=Path, default=os.environ.get('STEAM_ROOT', Path.home() / '.local/share/Steam'))
    source.add_argument('--gog-dir', metavar='FOLDER', help='check an existing GOG installation offline')
    ap.add_argument('--prepare', action='store_true')
    ap.add_argument('--require-install', action='store_true')
    args = ap.parse_args()
    root = args.checkout.expanduser().resolve()
    if root.is_relative_to(HERE.parent):
        ap.error('Keep the upstream checkout outside the source collection')
    if args.gog_dir is not None:
        if not args.gog_dir.strip():
            ap.error('--gog-dir requires a local folder')
        if args.prepare:
            ap.error('--gog-dir cannot be combined with --prepare')
        game = Path(args.gog_dir).expanduser()
        expected = project(root, 'gog')
        result = check_files(game, expected) if game.is_dir() else {'state': 'missing'}
        report = {'source': PIN['revision'][:12], 'gog': result}
    else:
        if args.prepare:
            prepare(root)
        result = status(args.steam_root.expanduser(), project(root))
        report = {'app': APP, 'source': PIN['revision'][:12], 'steam': result}
    print(json.dumps(report, indent=2))
    return 1 if args.require_install and result['state'] != 'matched' else 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit('Preflight failed. ' + str(exc))
