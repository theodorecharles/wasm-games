#!/usr/bin/env python3
"""Prepare the private CoD2 preview on 127.0.0.1:28265.

No flags means a read-only preflight. --apply snapshots the preview and starts
one loopback-only Compose service. --verify checks its recorded container.
--key rcN --apply replaces only the exact recorded rc(N-1) container.
--key rcN --rollback --apply restores that previous snapshot. No owner
files are copied. The default key remains rc1 for existing rollback commands.
"""
import argparse
import hashlib
import http.client
import json
from pathlib import Path
import re
import shutil
import subprocess
import time

HOME = Path.home()
STATE = HOME / '.local/state/wasm-game-recovery/cod2-build'
PREVIEW = STATE / 'web/preview'
OWNER = HOME / 'wasm-game-data/cod2'
FRAMEWORK = HOME / 'Development/wasm-game-framework'
ENGINE = Path(__file__).resolve().parents[1]
VERSION = '0.9.6'
IMAGE = 'sha256:efb2e1d868204fb5eccc301a1f9d03cb8014ad31abae3ae6560ddb2404d9b1fe'
ENTRY = ['/usr/local/bin/wasm-game-entrypoint']
TMPFS = 'rw,nosuid,nodev,noexec,size=64m'
PORT = 28265
VARIANT = 'cod2-mp'
URL = f'http://127.0.0.1:{PORT}/?game={VARIANT}'
SITE_FILES = ('cod2-diagnostic.svg', 'cod2-worker.js', 'cod2.js', 'cod2.wasm', 'game-adapter.js',
              'wasm-game-data.json', 'wasm-game-framework.json', 'wasm-game.json')


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(obj):
    return json.dumps(obj, indent=2) + '\n'


def docker(*args, stdin=None):
    return subprocess.check_output(['sudo', '-n', 'docker', '--host', 'unix:///var/run/docker.sock', *args],
                                   input=stdin, text=True).strip()


def specification(project, root):
    def mount(path, target):
        return {'type': 'bind', 'source': str(path), 'target': target, 'read_only': True,
                'bind': {'create_host_path': False}}
    service = dict(image=IMAGE, entrypoint=ENTRY, read_only=True, restart='no', network_mode='bridge',
                   ports=[f'127.0.0.1:{PORT}:8088/tcp'], tmpfs=['/tmp:' + TMPFS],
                   environment={'WASM_GAME_VARIANT': VARIANT, 'WASM_GAME_HTTP_PORT': '8088',
                                'WASM_GAME_FRAMEWORK_VERSION': VERSION},
                   volumes=[mount(OWNER, '/data'), mount(root/'site', '/opt/game-site'),
                            mount(root/'framework', '/opt/wasm-game-framework'),
                            mount(root/'framework/dist', '/opt/shared-shell')],
                   logging={'driver': 'json-file', 'options': {'max-file': '2', 'max-size': '5m'}})
    return {'name': project, 'services': {'cod2': service}}


def validate(doc):
    resolved = json.loads(docker('compose', '-p', doc['name'], '-f', '-', 'config', '--format', 'json',
                                 stdin=encode(doc)))
    require(resolved['name'] == doc['name'] and set(resolved['services']) == {'cod2'}, 'Unexpected project')
    actual = resolved['services']['cod2']
    for field, value in doc['services']['cod2'].items():
        if field == 'ports':
            ports = [(p['host_ip'], int(p['published']), p['target'], p['protocol']) for p in actual[field]]
            require(ports == [('127.0.0.1', PORT, 8088, 'tcp')], 'Expected only the fixed loopback port')
        else:
            require(actual[field] == value, f'Unexpected Compose setting for {field}')
    return resolved


def owner_files(manifest):
    entries = manifest['variants'][VARIANT]['files']
    require(len(entries) == 28 and sum(i['size'] for i in entries) == 3685129248, 'Unexpected file policy')
    require(OWNER.resolve() == OWNER and {p.name for p in OWNER.iterdir()} == {'main'}, 'Unexpected owner root')
    directory = OWNER / 'main'
    require(directory.resolve() == directory and {p.name for p in directory.iterdir()} ==
            {i['name'] for i in entries}, 'Expected only the declared 28 IWD files')
    for entry in entries:
        p = directory / entry['name']
        require(p.resolve() == p and p.is_file() and p.stat().st_size == entry['size'] and
                entry['path'] == 'main/' + p.name, f'Unexpected archive {p.name}')
        digest = hashlib.sha256()
        with p.open('rb') as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b''):
                digest.update(chunk)
        require(digest.hexdigest() == entry['sha256'], f'Owner hash mismatch for {p.name}')


def snapshot():
    require(PREVIEW.resolve() == PREVIEW and {p.name for p in PREVIEW.iterdir()} == set(SITE_FILES),
            'Unexpected preview files')
    data = {}
    for name in SITE_FILES:
        p = PREVIEW / name
        require(p.resolve() == p and p.is_file() and 0 < p.stat().st_size < 16 * 1024**2, f'Invalid {name}')
        data['site/' + name] = p.read_bytes()
    config = json.loads(data['site/wasm-game.json'])
    require(config.get('runtimeStatus') == 'development-preview' and config.get('runtimeReady') is False and
            list(config['variants']) == [VARIANT], 'Expected the private worker preview')
    require(data['site/wasm-game-data.json'] == (ENGINE/'site/wasm-game-data.json').read_bytes(),
            'Preview policies differ from source')
    require(data['site/cod2.wasm'].startswith(b'\x00asm\x01\x00\x00\x00'), 'Missing wasm binary')
    package = json.loads(data['site/wasm-game-framework.json'])
    require(package['version'] == VERSION, 'Expected framework 0.9.6')
    # The tagged framework has the same semver but lacks publicUrl, public-path
    # and PWA support. Capture the whole server and shell from the working tree,
    # including local edits, and verify that the preview names these exact bytes.
    sources = [FRAMEWORK/'package.json']
    for tree in ('dist', 'server'):
        paths = sorted((FRAMEWORK/tree).rglob('*'))
        require(all(p.resolve() == p for p in paths), f'Unexpected link in framework {tree}')
        sources.extend(p for p in paths if p.is_file())
    runtime = {'framework/' + p.relative_to(FRAMEWORK).as_posix(): p for p in sources}
    for name, source in runtime.items():
        require(source.resolve() == source and source.stat().st_size < 8*1024**2, 'Invalid runtime file ' + name)
        data[name] = source.read_bytes()
    for name in ('static-server', 'pwa', 'public-path', 'provisioning', 'lifecycle', 'password-auth', 'media-library'):
        require('framework/server/' + name + '.js' in data, 'Missing framework module ' + name)
    require(json.loads(data['framework/package.json'])['version'] == VERSION, 'Wrong framework version')
    for name, field in [('wasm-game-framework.js', 'javascript'), ('wasm-game-framework.css', 'stylesheet'),
                        ('wasm-game-bootstrap.js', 'bootstrap'), ('index.html', 'document')]:
        require(sha(data['framework/dist/' + name]) == package[field + 'Sha256'], 'Framework mismatch ' + name)
    subprocess.run(['node', FRAMEWORK/'scripts/check-game-package.js', PREVIEW], check=True)
    subprocess.run(['node', ENGINE/'scripts/test-worker.js', PREVIEW, FRAMEWORK], check=True)
    owner_files(json.loads(data['site/wasm-game-data.json']))
    require(all((PREVIEW/name).read_bytes() == data['site/' + name] for name in SITE_FILES),
            'Preview changed during preflight. Retry.')
    require(all(source.read_bytes() == data[name] for name, source in runtime.items()),
            'Framework changed during preflight. Restage and retry.')
    return data


def inspect(doc, config, cid):
    require(re.fullmatch('[0-9a-f]{64}', cid), 'Missing exact preview container ID')
    obj, = json.loads(docker('container', 'inspect', cid))
    conf, host = obj['Config'], obj['HostConfig']
    labels = conf['Labels']
    expected = sorted((m['target'], m['source'], False) for m in doc['services']['cod2']['volumes'])
    actual = sorted((m['Destination'], m['Source'], m['RW']) for m in obj['Mounts'] if m['Type'] != 'tmpfs')
    require(obj['Id'] == cid and obj['Image'] == IMAGE and conf['Entrypoint'] == ENTRY and
            labels['com.docker.compose.project'] == doc['name'] and labels['com.docker.compose.service'] == 'cod2'
            and labels['com.docker.compose.project.config_files'] == str(config) and
            'WASM_GAME_VARIANT=' + VARIANT in conf['Env'] and host['ReadonlyRootfs'] and
            host['NetworkMode'] == 'bridge' and host['RestartPolicy']['Name'] == 'no' and
            host['PortBindings'] == {'8088/tcp': [{'HostIp': '127.0.0.1', 'HostPort': str(PORT)}]} and
            host['Tmpfs'] == {'/tmp': TMPFS} and actual == expected, 'Unexpected preview identity or mounts')
    return obj['State']['Running']


def get(path, code=200, headers=None):
    for attempt in range(20):
        conn = http.client.HTTPConnection('127.0.0.1', PORT, timeout=120)
        try:
            conn.request('GET', '/' + path, headers=headers or {})
            response = conn.getresponse()
            require(response.status == code, f'{path} returned HTTP {response.status}')
            require(response.getheader('Cross-Origin-Opener-Policy') == 'same-origin' and
                    response.getheader('Cross-Origin-Embedder-Policy') == 'require-corp', 'Missing isolation')
            if path.endswith('.wasm'):
                require(response.getheader('Content-Type') == 'application/wasm', 'Wrong WebAssembly MIME')
            return response.read()
        except (ConnectionRefusedError, ConnectionResetError, http.client.RemoteDisconnected):
            if attempt == 19:
                raise
            time.sleep(0.3)
        finally:
            conn.close()


def verify(root):
    for name, digest in json.loads((root/'hashes.json').read_text()).items():
        require(sha((root/name).read_bytes()) == digest, f'Local file changed: {name}')
        if name.startswith('site/'):
            require(sha(get(name[5:])) == digest, f'HTTP mismatch: {name}')
        if name.startswith('framework/dist/') and not name.endswith('index.html'):
            require(sha(get('shared-shell/' + name[15:])) == digest, f'HTTP mismatch: {name}')
    require(b'wasm-game-bootstrap.js' in get('?game=' + VARIANT), 'Missing launcher')
    if (root/'framework/server/pwa.js').is_file():
        package = json.loads((root/'site/wasm-game-framework.json').read_text())
        worker = get('service-worker.js')
        require(all(package[name].encode() in worker for name in ['javascriptSha256', 'bootstrapSha256']),
                'PWA shell hashes differ from the current checkout')
        require(json.loads(get('app.webmanifest?game=' + VARIANT))['start_url'] == '/?game=' + VARIANT,
                'Wrong PWA start URL')
    status = json.loads(get('game-data/status?variant=' + VARIANT))
    require(status['variant'] == VARIANT and status['ready'] and len(status['files']) == 28 and
            all(item['valid'] for item in status['files']), 'Expected all 28 archives to be valid')
    prefix = get('game-data/files/iw-00?variant=' + VARIANT, 206, {'Range': 'bytes=0-3'})
    require(prefix == b'PK\x03\x04', 'Archive range request failed')
    print('Verified', URL)


def predecessor(key):
    match = re.fullmatch(r'rc([1-9][0-9]*)', key)
    if not match or match[1] == '1':
        return None
    project = f'cod2-preview-rc{int(match[1]) - 1}'
    root = STATE / project
    config = root / 'compose.json'
    doc = specification(project, root)
    require(root.resolve() == root and config.read_text() == encode(doc), f'Unexpected {project} snapshot')
    for name, digest in json.loads((root/'hashes.json').read_text()).items():
        require(sha((root/name).read_bytes()) == digest, f'Changed {project} snapshot: ' + name)
    cid = (root/'container.id').read_text().strip()
    running = inspect(doc, config, cid)
    return root, cid, running


def restore_previous(key):
    previous = predecessor(key)
    if previous:
        root, cid, running = previous
        if not running:
            docker('start', cid)
        require(predecessor(key)[2], f'The recorded {root.name} container failed to restart')
        verify(root)
        print(f'Restored {root.name} with its original framework.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--key', default='rc1')
    parser.add_argument('--apply', action='store_true')
    flag = parser.add_mutually_exclusive_group()
    flag.add_argument('--verify', action='store_true')
    flag.add_argument('--rollback', action='store_true')
    args = parser.parse_args()
    require(re.fullmatch('[a-z0-9]{1,20}', args.key), 'Use a short lowercase key')
    project = 'cod2-preview-' + args.key
    root = STATE / project
    config = root/'compose.json'
    doc = specification(project, root)
    previous = predecessor(args.key)
    if args.verify or args.rollback:
        require(config.read_text() == encode(doc), 'Recorded configuration differs from this stage')
        cid = (root/'container.id').read_text().strip()
        running = inspect(doc, config, cid)
        if args.rollback:
            require(args.apply, 'Stopping the recorded preview requires --rollback --apply')
            if running:
                docker('stop', cid)
            print('Stopped', project)
            restore_previous(args.key)
        else:
            require(running, 'The preview is not running')
            verify(root)
        return

    require(not root.exists() and not docker('ps', '-aq', '--filter', 'label=com.docker.compose.project=' + project),
            'Select an unused --key')
    occupant = docker('ps', '-q', '--no-trunc', '--filter', 'publish=' + str(PORT))
    expected = previous[1] if previous and previous[2] else ''
    require(occupant == expected, 'A different container owns the preview port')
    if previous:
        print(f'Checked the exact recorded container. Rollback will restore {previous[0].name}.')
    image, = json.loads(docker('image', 'inspect', IMAGE))
    require(image['Id'] == IMAGE and image['Config']['Entrypoint'] == ENTRY and
            image['Config']['Labels']['io.wasm-game-framework.version'] == VERSION, 'Missing exact 0.9.6 runtime')
    resolved = validate(doc)
    data = snapshot()
    total = sum(map(len, data.values()))
    require(total < 32 * 1024**2 and shutil.disk_usage(STATE).free > 3 * 1024**3 + total, 'Insufficient space')
    print(f'Validated {len(data)} files, {total:,} bytes, 28 read-only owner archives, {URL}')
    if not args.apply:
        print('DRY RUN complete. No staging files or containers were created.')
        return

    root.mkdir(mode=0o700)
    for filename, payload in data.items():
        target = root / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
    (root/'hashes.json').write_text(encode({k: sha(v) for k, v in data.items()}))
    config.write_text(encode(doc))
    command = ['compose', '-p', project, '-f', str(config)]
    require(json.loads(docker(*command, 'config', '--format', 'json')) == resolved, 'Compose drift')
    cid = None
    if previous and previous[2]:
        require(predecessor(args.key) == previous, 'Previous snapshot changed during preparation')
        docker('stop', previous[1])
    try:
        docker(*command, 'up', '-d', '--no-build', '--pull', 'never', '--no-recreate')
        cid = docker(*command, 'ps', '-aq', 'cod2')
        require(re.fullmatch('[0-9a-f]{64}', cid), 'Expected one recorded container')
        (root/'container.id').write_text(cid + '\n')
        require(inspect(doc, config, cid), 'Preview failed to start')
        verify(root)
    except BaseException:
        if cid and inspect(doc, config, cid):
            docker('stop', cid)
        if previous and previous[2]:
            restore_previous(args.key)
        raise



if __name__ == '__main__':
    main()
