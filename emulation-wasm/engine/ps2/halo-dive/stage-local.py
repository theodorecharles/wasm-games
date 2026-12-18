#!/usr/bin/env python3
"""Preflight the standalone Halo Dive Play! preview. No browser control.
The default operation only reads local files and validates Compose settings.
Use --apply to start a private preview. --verify checks a staged preview.
--rollback --apply stops only this preview's exact recorded container.
"""
import argparse
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time

STATE = Path.home() / '.local/state/wasm-game-recovery/ps2-dec11'
FW = Path.home() / 'Development/wasm-game-framework'
# The same local generic framework-server image used by the NES preview.
IMAGE = 'sha256:efb2e1d868204fb5eccc301a1f9d03cb8014ad31abae3ae6560ddb2404d9b1fe'
ENTRYPOINT = ['/usr/local/bin/wasm-game-entrypoint']
PORT = 28264
BASE = 'http://127.0.0.1:28264/'
TMPFS = 'rw,nosuid,nodev,noexec,size=64m'


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def docker(*args, stdin=None):
    return subprocess.check_output(['sudo', '-n', 'docker', '--host', 'unix:///var/run/docker.sock',
                                    *args], text=True, input=stdin).strip()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    return json.dumps(value, indent=2) + '\n'


def spec(project, root):
    def bind(path, destination, readonly=True):
        return dict(source=str(root/path), target=destination, type='bind',
                    read_only=readonly, bind={'create_host_path': False})
    mounts = [bind('data', '/data', False), bind('site', '/opt/game-site'),
              bind('framework', '/opt/wasm-game-framework'), bind('framework/dist', '/opt/shared-shell')]
    service = dict(image=IMAGE, entrypoint=ENTRYPOINT, read_only=True, restart='no',
                   environment={'WASM_GAME_VARIANT': 'ps2', 'WASM_GAME_HTTP_PORT': '8088'},
                   ports=[f'127.0.0.1:{PORT}:8088/tcp'], volumes=mounts, network_mode='bridge',
                   tmpfs=['/tmp:' + TMPFS], logging={'driver': 'json-file', 'options': {
                       'max-file': '5', 'max-size': '10m'}})
    return {'name': project, 'services': {'ps2': service}}


def validate(doc):
    parsed = json.loads(docker('compose', '-p', doc['name'], '-f', '-', 'config', '--format', 'json',
                               stdin=encode(doc)))
    require(parsed['name'] == doc['name'] and set(parsed['services']) == {'ps2'}, 'Wrong project')
    actual = parsed['services']['ps2']
    for key, value in doc['services']['ps2'].items():
        if key == 'volumes':
            require([{'read_only': False, **v} for v in actual[key]] == value, 'Wrong mounts')
        elif key == 'ports':
            require([(p['host_ip'], p['published'], p['target'], p['protocol']) for p in actual[key]]
                    == [('127.0.0.1', str(PORT), 8088, 'tcp')], 'Expected one loopback port')
        else:
            require(actual[key] == value, f'Compose changed {key}')
    return parsed


def snapshot(build, quiet):
    source = build / ('halo-dive-quiet-src' if quiet else 'halo-dive-src')
    library = source / 'data/media/emulation-media-ps2-media'
    entry, = (library/'entries').iterdir()
    require(re.fullmatch('[0-9a-f]{32}', entry.name), 'Unexpected test media ID')
    meta = json.loads((entry/'.media-entry.json').read_text())
    medium = entry/'files/Halo Dive.iso'
    require(meta['id'] == entry.name and meta['primary'] == medium.name and
            meta['validation']['identity'] == 'ps2-iso' and len(meta['files']) == 1 and
            meta['totalSize'] == medium.stat().st_size < 2*1024**2, 'Expected one Halo Dive ISO')
    iso = medium.read_bytes()
    require(iso[32808:32817] == b'HALO_DIVE' and b'BOOT2 = cdrom0:\\DIVE.ELF;1' in iso and
            (b'HIGH.IRX;1' in iso) != quiet, 'Wrong test disc')
    config = json.loads((source/'site/wasm-game.json').read_text())
    require(list(config['variants']) == ['ps2'] and config['variants']['ps2']['title'] == 'Halo Dive'
            and config['variants']['ps2']['runtimeReady'], 'Wrong preview')
    site = ('game-adapter.js', 'controller-profiles.mjs', 'range-disc.mjs', 'data-validator.mjs',
            'wasm-game.json', 'wasm-game-data.json', 'assets/background.svg', 'assets/ps2.svg',
            'ps2/emulator.js', 'ps2/emulator.wasm')
    files = {'site/'+name: source/'site'/name for name in site}
    files.update({str(path.relative_to(source)): path for path in (medium, entry/'.media-entry.json')})
    shared = [FW/'package.json', *(FW/'server').glob('*.js'), *(FW/'dist').glob('*')]
    files.update({'framework/'+str(p.relative_to(FW)): p for p in shared})
    require(all(p.resolve() == p and p.is_file() and p.stat().st_size < 8*1024**2 for p in files.values()),
            'Expected small regular files in the private build and framework roots')
    data = {name: p.read_bytes() for name, p in files.items()}
    require(all(p.read_bytes() == data[name] for name, p in files.items()), 'Preview changed during snapshot')
    require(data['site/ps2/emulator.wasm'].startswith(b'\0asm'), 'Missing Wasm host')
    subprocess.run(['node', FW/'scripts/check-game-package.js', source/'site'], check=True)
    return entry.name, data, source


def worker_proof(source, data, media):
    # Check the actual server code with no network listener. Include both
    # the lab root and a nested path, since the launcher can be prefixed.
    script = r"""
const [fw, siteRoot, media, basePath] = process.argv.slice(1);
const { createSiteServiceWorkerSource, createPwaManifest } = require(fw+'/server/pwa.js');
const { publicDocument } = require(fw+'/server/public-path.js');
const { version } = require(fw+'/package.json');
const selected = require(siteRoot+'/wasm-game.json').variants.ps2;
const document = publicDocument(require('node:fs').readFileSync(0,'utf8'),basePath);
const manifest = createPwaManifest({selected, locked:true, media, basePath});
createSiteServiceWorkerSource({version, siteRoot, shellRoot:fw+'/dist', variant:'ps2', basePath})
  .then(source => process.stdout.write(JSON.stringify({document, manifest, source})))
  .catch(error => { console.error(error); process.exitCode = 1; });
"""
    result = {}
    for base in ('/', '/games/ps2/'):
        preview = json.loads(subprocess.check_output(
            ['node', '-e', script, FW, source/'site', media, base],
            input=data['framework/dist/index.html']))
        worker = preview['source']
        cache = json.loads(re.search(r'^const CACHE = (.*);$', worker, re.M)[1])
        hashes = json.loads(re.search(r'^const DIGESTS = (.*);$', worker, re.M)[1])
        document = sha(preview['document'].encode())
        expected = {base: document, base+'game-adapter.js': sha(data['site/game-adapter.js']),
                    base+'wasm-game.json': sha(data['site/wasm-game.json'])}
        for name in ('wasm-game-framework.js', 'wasm-game-framework.css', 'wasm-game-bootstrap.js'):
            expected[base+'shared-shell/'+name] = sha(data['framework/dist/'+name])
        require(expected == hashes, 'Unexpected assets or mismatched PWA revision')
        revision = sha(json.dumps(['ps2', '', hashes], separators=(',', ':')).encode())
        require(cache.endswith('-'+revision+':'+base.replace('/', '%2F')), 'Unexpected PWA cache name')
        manifest = preview['manifest']
        require(manifest['scope'] == base and manifest['start_url'] == base+'?media='+media and
                manifest['icons'][0]['src'] == base+'assets/ps2.svg', 'Incorrect PWA launch paths')
        result[base] = dict(cache=cache, sha256=sha(worker.encode()), document=document, manifest=manifest)
    return result


def get(path, headers=None, status=200):
    for attempt in range(25):
        con = http.client.HTTPConnection('127.0.0.1', PORT, timeout=5)
        try:
            con.request('GET', '/' + path, headers=headers or {})
            response = con.getresponse()
            require(response.status == status, f'{path} returned HTTP {response.status}')
            require(response.getheader('Cross-Origin-Opener-Policy') == 'same-origin' and
                    response.getheader('Cross-Origin-Embedder-Policy') == 'require-corp', 'Missing isolation')
            if path.endswith('.wasm'):
                require(response.getheader('Content-Type') == 'application/wasm', 'Wrong Wasm MIME')
            return response.read()
        except (OSError, http.client.HTTPException):
            if attempt == 24:
                raise
            time.sleep(0.3)
        finally:
            con.close()


def inspect(doc, config, cid):
    obj, = json.loads(docker('container', 'inspect', cid))
    conf, host = obj['Config'], obj['HostConfig']
    labels = conf['Labels']
    bindings = {'8088/tcp': [{'HostIp': '127.0.0.1', 'HostPort': str(PORT)}]}
    expected = sorted((v['target'], v['source'], not v['read_only']) for v in doc['services']['ps2']['volumes'])
    actual = sorted((m['Destination'], m['Source'], m['RW']) for m in obj['Mounts'])
    require(obj['Id'] == cid and obj['Image'] == IMAGE and conf['Entrypoint'] == ENTRYPOINT and
            labels['com.docker.compose.project'] == doc['name'] and
            labels['com.docker.compose.service'] == 'ps2' and
            labels['com.docker.compose.project.config_files'] == str(config) and
            'WASM_GAME_VARIANT=ps2' in conf['Env'] and host['ReadonlyRootfs'] and
            host['NetworkMode'] == 'bridge' and host['RestartPolicy']['Name'] == 'no' and
            host['PortBindings'] == bindings and host['Tmpfs'] == {'/tmp': TMPFS} and
            actual == expected, 'Refusing an unexpected container, network or mount')
    return obj['State']['Running']


def verify(root):
    proof = json.loads((root/'proof.json').read_text())
    mid = proof['media']
    if 'workers' in proof:
        expected = proof['workers']['/']
        require(sha(get('service-worker.js')) == expected['sha256'] and
                sha(get('')) == expected['document'] and
                json.loads(get('app.webmanifest?media='+mid)) == expected['manifest'],
                'Served PWA differs from the checked revision')
    for name, digest in proof['hashes'].items():
        require(sha((root/name).read_bytes()) == digest, f'Changed file {name}')
        if name.startswith('site/'):
            require(sha(get(name[5:])) == digest, f'HTTP mismatch {name}')
        if name.startswith('framework/dist/'):
            require(sha(get('shared-shell/'+name[15:])) == digest, f'HTTP mismatch {name}')
    status = json.loads(get('game-data/status'))
    entry, = status['mediaLibrary']['entries']
    require(status['variant'] == 'ps2' and status['ready'] and entry['id'] == mid and
            entry['label'] == 'Halo Dive', 'Wrong or unavailable private disc')
    prefix = get(f'game-data/media/entries/{mid}/files/file-0?variant=ps2',
                 {'Range': 'bytes=32768-32774'}, 206)
    require(prefix == b'\x01CD001\x01', 'Disc byte ranges unavailable')
    print('Verified', BASE+'?game=ps2&media='+mid)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--key', default='ps2rc1')
    parser.add_argument('--build', help='use a separate private build directory, e.g. rc2-build')
    parser.add_argument('--silent', action='store_true', help='select the fallback disc without IOP chimes')
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--verify', action='store_true')
    parser.add_argument('--rollback', action='store_true')
    args = parser.parse_args(argv)
    require(re.fullmatch('ps2rc[1-9][0-9]*', args.key), 'Expected a release key ps2rcN')
    require(args.build is None or re.fullmatch('rc[1-9][0-9]*-build', args.build), 'Expected rcN-build')
    require(not (args.verify and (args.apply or args.rollback)), '--verify is read-only')
    os.umask(0o077)
    project = 'wasm-laptop-' + args.key
    root = STATE / ('stage-' + args.key)
    config = root / 'compose.json'
    doc = spec(project, root)
    command = ['compose', '-p', project, '-f', str(config)]
    if args.rollback or args.verify:
        require(json.loads(config.read_text()) == doc, 'Preview config changed')
        cid = (root/'container.id').read_text().strip()
        require(re.fullmatch('[0-9a-f]{64}', cid), 'Invalid container ID')
        running = inspect(doc, config, cid)
        if args.rollback:
            if not args.apply:
                print('DRY RUN. Only', cid[:12], 'would stop.')
            elif running:
                docker('stop', cid)
                require(not inspect(doc, config, cid), 'PS2 preview did not stop')
                print('Stopped the PS2 preview. All other services are unchanged.')
        else:
            require(running, 'Preview stopped')
            verify(root)
        return

    require(not root.exists() and not docker('ps', '-aq', '--filter',
            'label=com.docker.compose.project='+project), 'Select an unused --key')
    occupied = docker('ps', '-q', '--filter', 'publish='+str(PORT))
    require(not (args.apply and occupied), 'Port already published')
    require(docker('image', 'inspect', IMAGE, '--format', '{{.Id}}') == IMAGE, 'Local base image missing')
    mid, data, source = snapshot(STATE / args.build if args.build else STATE, args.silent)
    workers = worker_proof(source, data, mid)
    print('Verified PWA', workers['/']['cache'])
    size = sum(map(len, data.values()))
    require(shutil.disk_usage(STATE).free > 250 * 1024**3 + size, 'Would breach local free disk reserve')
    parsed = validate(doc)
    print(f'Validated {len(data)} files, {size:,} bytes, {BASE}?game=ps2&media={mid}')
    if not args.apply:
        if occupied:
            print(f'Port {PORT} already published. Applying will fail while it remains in use.')
        print('DRY RUN complete. No files, services or media changed.')
        return
    root.mkdir(mode=0o700)
    for name, payload in data.items():
        target = root / name
        target.parent.mkdir(exist_ok=True, parents=True)
        target.write_bytes(payload)
    (root/'data/media/emulation-media-ps2-media/.incoming').mkdir()
    (root/'proof.json').write_text(encode({'media': mid, 'workers': workers,
                                           'hashes': {n:sha(b) for n,b in data.items()}}))
    config.write_text(encode(doc))
    require(json.loads(docker(*command, 'config', '--format', 'json')) == parsed, 'Compose drift')
    docker(*command, 'up', '-d', '--no-build', '--pull', 'never', '--no-recreate')
    cid = docker(*command, 'ps', '-aq', 'ps2')
    require(re.fullmatch('[0-9a-f]{64}', cid), 'Expected the exact preview container ID')
    (root/'container.id').write_text(cid + '\n')
    require(inspect(doc, config, cid), 'Preview did not start')
    try:
        verify(root)
    except BaseException:
        docker('stop', cid)
        raise


if __name__ == '__main__':
    main()
