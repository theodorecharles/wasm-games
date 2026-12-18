#!/usr/bin/env python3
"""Isolated Play! rc2 to rc3 swap. Dry-run unless explicitly given --apply."""
import argparse
import importlib.util
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location('stage_ps2', Path(__file__).with_name('stage-local.py'))
lab = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lab)

OLD, NEW = 'ps2rc2', 'ps2rc3'
BUILD = 'rc3-build'
lab.FW = lab.STATE / BUILD / 'framework'
FRAMEWORK_SHA = '04b99411b013fa961412b0726f53d207d13380e64f7c10b50c00fcf062b94dab'
PREVIOUS_SHA = 'e4d2e8ef6b40d94a599dae61b88c9b538ff4ed0e36b3494e663a67db48ff3858'


def prior():
    root = lab.STATE / ('stage-'+OLD)
    proof = (root/'proof.json').read_bytes()
    lab.require(lab.sha(proof) == PREVIOUS_SHA, 'Unexpected prior release')
    receipt = json.loads(proof)
    for name, digest in receipt['hashes'].items():
        lab.require(lab.sha((root/name).read_bytes()) == digest, 'Old snapshot changed: '+name)
    cid = (root/'container.id').read_text().strip()
    doc = lab.spec('wasm-laptop-'+OLD, root)
    config = root/'compose.json'
    lab.require(json.loads(config.read_text()) == doc and len(cid) == 64, 'Previous config changed')
    return receipt, cid, lab.inspect(doc, config, cid)


def resume():
    _, cid, running = prior()
    if not running:
        lab.require(not lab.docker('ps', '-q', '--filter', 'publish='+str(lab.PORT)), 'Port occupied')
        lab.docker('start', cid)
    lab.main(['--key', OLD, '--verify'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--rollback', action='store_true')
    mode.add_argument('--verify', action='store_true')
    args = parser.parse_args()
    if args.verify:
        lab.require(not args.apply, '--verify is read-only')
        lab.main(['--key', NEW, '--verify'])
        return
    receipt, cid, active = prior()
    if args.rollback:
        lab.main(['--key', NEW, '--rollback'] + (['--apply'] if args.apply else []))
        if args.apply:
            resume()
        else:
            print('Would restore prior release', cid[:12])
        return
    current, files, _ = lab.snapshot(lab.STATE/BUILD, False)
    lab.require(current == receipt['media'], 'Changing media ID would orphan the previous snapshots')
    for path, digest in receipt['hashes'].items():
        if path.startswith('data/'):
            lab.require(lab.sha(files[path]) == digest, 'Disc or validated media identity changed')
    lab.require(lab.sha(files['framework/dist/wasm-game-framework.js']) == FRAMEWORK_SHA, 'Shell changed')
    manifest = json.loads(files['site/wasm-game.json'])
    lab.require(manifest['persistence']['root'] == '/persistent/ps2-preview' and
                manifest['persistenceNamespace'] == 'ps2-play-preview', 'Save paths changed')
    command = ['--key', NEW, '--build', BUILD]
    lab.main(command)
    owners = lab.docker('ps', '--no-trunc', '-q', '--filter', 'publish='+str(lab.PORT))
    lab.require(owners == (cid if active else ''), 'Unexpected loopback owner')
    if not args.apply:
        print('Verified same disc, state namespace, media ID and framework.', 'Would replace only', cid[:12])
        return
    if active:
        lab.main(['--key', OLD, '--rollback', '--apply'])
    try:
        lab.main(command + ['--apply'])
    except BaseException:
        if active:
            resume()
        raise


if __name__ == '__main__':
    main()
