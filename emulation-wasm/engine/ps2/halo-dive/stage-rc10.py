#!/usr/bin/env python3
"""Private Play! RC4 to RC10 update. The default preflight is read-only."""
import argparse
import importlib.util
import json
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location('ps2_release', Path(__file__).with_name('stage-rc3.py'))
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)
lab = release.lab
release.OLD, release.NEW, release.BUILD = 'ps2rc4', 'ps2rc10', 'rc10-build'
release.PREVIOUS_SHA = '33eb98c13afcf7af003afbcbcbfc68785e7cdda0777d850bfe197a6d8fe08e93'
lab.FW = lab.STATE / release.BUILD / 'framework'
PINS = {
    'framework/dist/wasm-game-framework.js': '0a35598141f0c5d7046280812b007ca8536ecbb5ce86b9dc3d43af6b5a0dc594',
    'site/game-adapter.js': '35ce7a8141c0395b6d0d8518719246bd5a2e2805de7fe45a78108d3e4e8c34ad',
}
snapshot = lab.snapshot


def checked_snapshot(build, quiet):
    media, data, source = snapshot(build, quiet)
    old, _, _ = release.prior()
    expected = {**old['hashes'], **PINS}
    lab.require(media == old['media'] and {p: lab.sha(b) for p,b in data.items()} == expected,
                'Only the pinned shell and PS2 adapter can change')
    workers = lab.worker_proof(source, data, media)
    lab.require(workers.keys() == old['workers'].keys(), 'PWA paths changed')
    for path, worker in workers.items():
        prev = old['workers'][path]
        lab.require(worker['cache'] != prev['cache'] and worker['manifest'] == prev['manifest'],
                    'PWA cache or manifest mismatch')
    return media, data, source


def owner():
    return lab.docker('ps', '--no-trunc', '-q', '--filter', 'publish='+str(lab.PORT))


def replacement():
    root = lab.STATE / ('stage-'+release.NEW)
    name = 'wasm-laptop-'+release.NEW
    config = root/'compose.json'
    doc = lab.spec(name, root)
    lab.require(json.loads(config.read_text()) == doc, 'Replacement Compose drift')
    cid = (root/'container.id').read_text().strip()
    lab.require(re.fullmatch('[0-9a-f]{64}', cid), 'Invalid replacement ID')
    return cid, lab.inspect(doc, config, cid)


def resume_new():
    cid, active = replacement()
    if not active:
        lab.require(not owner(), 'Port occupied')
        lab.docker('start', cid)
    lab.main(['--key', release.NEW, '--verify'])


def undo_failed_start():
    # Compose can fail after binding the port and before recording the ID.
    # Stop only this release after rechecking its entire identity and mounts.
    cid = owner()
    if cid:
        root = lab.STATE / ('stage-'+release.NEW)
        doc = lab.spec('wasm-laptop-'+release.NEW, root)
        config = root/'compose.json'
        lab.require(re.fullmatch('[0-9a-f]{64}', cid) and json.loads(config.read_text()) == doc
                    and lab.inspect(doc, config, cid), 'Unknown owner after failed start')
        lab.docker('stop', cid)
    release.resume()


def swap(rollback):
    stop_key = release.NEW if rollback else release.OLD
    try:
        lab.main(['--key', stop_key, '--rollback', '--apply'])
        if rollback:
            release.resume()
        else:
            lab.main(['--key', release.NEW, '--build', release.BUILD, '--apply'])
    except BaseException:
        _, old, active = release.prior()
        if rollback:
            if active:
                lab.docker('stop', old)
            resume_new()
        elif active:
            release.resume()
        else:
            undo_failed_start()
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--verify', action='store_true')
    mode.add_argument('--rollback', action='store_true')
    args = parser.parse_args()
    lab.require(not (args.apply and args.verify), '--verify is read-only')
    lab.snapshot = checked_snapshot
    old, old_id, active = release.prior()
    if args.rollback or args.verify:
        cid, running = replacement()
        lab.require(not active and running and owner() == cid, 'Expected RC10 as sole preview')
        receipt = json.loads((lab.STATE/('stage-'+release.NEW)/'proof.json').read_text())
        lab.require(receipt['media'] == old['media'] and receipt['hashes'] == {**old['hashes'], **PINS},
                    'Replacement package does not match RC10')
        if args.verify:
            lab.main(['--key', release.NEW, '--verify'])
            return
        if not args.apply:
            print('DRY RUN. Would restore', old_id[:12], 'over', cid[:12])
            return
    else:
        lab.require(active, 'Expected active RC4')
        lab.main(['--key', release.NEW, '--build', release.BUILD])
        lab.require(owner() == old_id, 'Unexpected loopback owner')
        if not args.apply:
            print('Verified RC4 and both RC10 PWA revisions. Would replace only', old_id[:12])
            return
    swap(args.rollback)


if __name__ == '__main__':
    main()
