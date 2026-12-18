#!/usr/bin/env python3
"""Upgrade only the PS2 framework script. The default preflight is read-only."""
import importlib.util
from pathlib import Path
import sys

sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location('ps2_release', Path(__file__).with_name('stage-rc3.py'))
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)

release.OLD, release.NEW = 'ps2rc3', 'ps2rc4'
release.BUILD = 'rc4-build'
release.FRAMEWORK_SHA = 'aa773a1a4c2d0ea78b56ae980d057a8d12d26094a930913fe9d36369db52505d'
release.PREVIOUS_SHA = '29bdfd8edb20fec127da138aae527b7690908e7e56839c9e711db1962004aeb0'
lab = release.lab
lab.FW = lab.STATE / release.BUILD / 'framework'
original_snapshot = lab.snapshot
original_resume = release.resume


def checked_snapshot(build, quiet):
    current, data, source = original_snapshot(build, quiet)
    receipt, _, _ = release.prior()
    old = receipt['hashes']
    lab.require(old.keys() == data.keys(), 'The shell upgrade must preserve all files')
    changed = {name for name, digest in old.items() if lab.sha(data[name]) != digest}
    lab.require(changed == {'framework/dist/wasm-game-framework.js'}, 'Unexpected change in the new package')
    lab.require(lab.sha(data['framework/dist/wasm-game-framework.js']) == release.FRAMEWORK_SHA,
                'New shell digest mismatch')
    workers = lab.worker_proof(source, data, current)
    for prefix, worker in receipt['workers'].items():
        lab.require(workers[prefix]['cache'] != worker['cache'] and
                    workers[prefix]['manifest'] == worker['manifest'], 'PWA revision or manifest mismatch')
    return current, data, source


def resume_with_fallback():
    try:
        original_resume()
    except BaseException:
        # Only a previously verified release is eligible for restoration.
        root = lab.STATE / ('stage-'+release.NEW)
        if (root/'container.id').is_file():
            config = root/'compose.json'
            doc = lab.spec('wasm-laptop-'+release.NEW, root)
            replacement = (root/'container.id').read_text().strip()
            if not lab.inspect(doc, config, replacement):
                _, old, running = release.prior()
                if running:
                    lab.docker('stop', old)
                lab.require(not lab.docker('ps', '-q', '--filter', 'publish='+str(lab.PORT)), 'Port occupied')
                lab.docker('start', replacement)
                lab.main(['--key', release.NEW, '--verify'])
        raise


if __name__ == '__main__':
    lab.snapshot = checked_snapshot
    if '--rollback' in sys.argv[1:]:
        release.resume = resume_with_fallback
    release.main()
