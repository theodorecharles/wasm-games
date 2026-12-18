#!/usr/bin/env python3
"""Read-only checks for the Play! source tree, patch series and optional Linux SDK."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]


def require(value, reason):
    if not value:
        raise ValueError(reason)


def digest(path):
    require(path.resolve(strict=True) == path and path.is_file(), f'Expected a plain file at {path}')
    result = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(chunk)
    return result.hexdigest()


def git(root, *args):
    result = subprocess.run(
        ['git', '--no-optional-locks', '-c', 'core.fsmonitor=false', *args], cwd=root,
        env={**os.environ, 'GIT_NO_LAZY_FETCH': '1', 'GIT_NO_REPLACE_OBJECTS': '1', 'GIT_ALLOW_PROTOCOL': ''},
        capture_output=True, timeout=30)
    require(result.returncode == 0, f'Cannot confirm {args[0]} in {root}')
    return result.stdout.decode('utf-8').rstrip('\n')


def patch_count(root, lock):
    names = lock['paths']
    actual = hashlib.sha256(''.join(digest(root / k) + ' ' + k + '\n' for k in names).encode()).hexdigest()
    require(actual in lock['prefixDigests'], 'Unrecognized patch state. Preserve local edits and review before rebuilding.')
    return lock['prefixDigests'].index(actual)


def check_series(repo, lock):
    spec = json.loads((repo / 'source-lock.json').read_bytes())['sources']['play']
    require(lock['version'] == 1 and spec == lock['spec'], 'Play! source lock changed. Review maintenance pins.')
    files = sorted((repo / 'patches/play').glob('*.patch'))
    require(len(lock['prefixDigests']) == len(files) + 1 and
            {f.name: digest(f) for f in files} == lock['patches'], 'Changed or unexpected Play! patch series')
    return spec


def registered(repo, spec):
    catalog = json.loads((repo / 'games/ps2/sources.json').read_bytes())
    return (catalog.get('schemaVersion') == 1 and not catalog.get('missingForks')
            and catalog.get('status', '').startswith('pinned')
            and any(r.get('repository') == spec['repository'] and r.get('commit') == spec['commit']
                    for r in catalog.get('repositories', [])))


def check_sdk(sdk, lock):
    for name, expected in lock['compiler']['files'].items():
        require(digest(sdk / name) == expected, f'Different SDK component {name}')


def check_checkout(play, lock):
    require(play.is_dir() and play.resolve() == play, f'Missing or redirected Play! checkout at {play}')
    spec = lock['spec']
    for relative, pin in lock['modules'].items():
        folder = play / relative
        require(folder.resolve(strict=True) == folder and git(folder, 'rev-parse', '--show-toplevel') == str(folder),
                f'Missing or redirected source module {relative}')
        require(git(folder, 'rev-parse', 'HEAD', 'HEAD^{tree}').splitlines() == [pin['commit'], pin['tree']],
                f'Unexpected Git pin in {relative}')
        status = git(folder, 'status', '--porcelain=v1', '-z', '--ignore-submodules=all', '--untracked-files=all')
        for row in filter(None, status.split('\x00')):
            require(relative == '.' and row.startswith(' M ') and row[3:] in lock['paths'],
                    f'Unreviewed source changes in {relative}. Preserve them before using this build.')
    for name in spec['buildUse'] + spec['excludedFromBuild'] + [spec['licenseFile']]:
        require((play / name).exists(), f'Missing locked path {name}')
    raw = git(play, 'config', '--local', '--get-all', 'remote.origin.url')
    resolved = git(play, 'remote', 'get-url', '--all', 'origin')
    require(raw == resolved and raw in (spec['repository'], spec['upstream']), 'Unknown or redirected local origin')
    return ('owner' if raw == spec['repository'] else 'upstream'), patch_count(play, lock)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--inspect', type=Path, metavar='PLAY', help='inspect an existing local tree without authorizing a build')
    mode.add_argument('--patched', action='store_true', help='require the complete patch series')
    mode.add_argument('--release', action='store_true', help='also require canonical source registration and all patches')
    parser.add_argument('--sdk', type=Path, help='compare the Linux SDK tools used for the private reference build')
    args = parser.parse_args()
    lock = json.loads((HERE / 'play-maintenance.json').read_bytes())
    spec = check_series(REPO, lock)
    if args.sdk:
        check_sdk(args.sdk.absolute(), lock)
    tracked = registered(REPO, spec)
    play = args.inspect.absolute() if args.inspect else REPO / 'vendor/play'
    origin, count = check_checkout(play, lock)
    print(json.dumps({'commit': spec['commit'], 'localOrigin': origin, 'patchesApplied': count,
                      'patchesExpected': len(lock['patches']), 'registered': tracked,
                      'gitModules': len(lock['modules']), 'compilerToolsChecked': bool(args.sdk),
                      'remoteVerified': False, 'inspectionOnly': bool(args.inspect)}, sort_keys=True))
    if args.inspect:
        return
    require(origin == 'owner', 'Expected the registered owner repository. Preserve this checkout and its origin.')
    if args.patched or args.release:
        require(count == len(lock['patches']), 'Incomplete Play! patch series')
    if args.release:
        require(tracked, 'Play! source registration remains incomplete in games/ps2/sources.json')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, subprocess.TimeoutExpired) as error:
        raise SystemExit(str(error))
