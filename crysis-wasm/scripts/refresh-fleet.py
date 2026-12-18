#!/usr/bin/env python3
"""Switch the existing private Steam desktop to one new CryEngine image."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path


def run(*args):
    return subprocess.check_output(args, text=True).strip()


def read(path):
    return json.loads(Path(path).read_text())


def write(path, data):
    with Path(path).open('x') as stream:
        json.dump(data, stream, indent=2)
        stream.write('\n')


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def inspect(container):
    return json.loads(run('docker', 'inspect', container))[0]


def routes():
    return json.loads(run('tailscale', 'serve', 'status', '--json'))


def point(target):
    run('sudo', '-n', 'tailscale', 'serve', '--bg', '--yes', '--https=8443', target)


def without_crysis(rows):
    return [row for row in rows if row['id'] != 'crysis']


def main(prior, new_port):
    os.umask(0o077)
    root = Path.cwd()
    require(root.parent == Path.home()/'.local/state/windows96-releases', 'Use the release directory')
    require(re.fullmatch('ce2-[0-9]+', root.name) and re.fullmatch('(fleet|ce2)-[0-9-]+', prior),
            'Invalid release name')
    base = root.parent/prior
    previous = read(base/'active.json')
    require(previous['release'] == prior and 'services' in previous, 'Expected the private desktop')
    port = int(new_port)
    old_port = previous['port']
    receipt = read('receipt.json')
    image = Path('image.id').read_text().strip()
    require(image == receipt['imageId'] and re.fullmatch('sha256:[a-f0-9]{64}', image), 'Image changed')
    router = root/'router'
    for name, digest in receipt['baseline'].items():
        require(hashlib.sha256((base/'router/steam'/name).read_bytes()).hexdigest()==digest,
                'Steam baseline changed')
    for file, section, field in [('library','games','library'),('deployment','ready','installable'),
                                 ('game-packages','packages','installable')]:
        path = f'steam/{file}.json'
        old_rows = read(base/'router'/path)[section]
        new_rows = read(router/path)[section]
        require(len(new_rows) == previous[field] and without_crysis(new_rows)==without_crysis(old_rows),
                'Other games changed')
        game, = [row for row in new_rows if row['id']=='crysis']
        require(game.get('provenance',game)['imageId']==image, 'Steam image mismatch')
        if section=='packages':
            require(game['files']==read('files.json') and game['revision']==receipt['revision'],
                    'Package revision changed')
    require((base/'router/workers.conf').read_bytes()==(router/'workers.conf').read_bytes(),
            'Worker scopes changed')
    config = (base/'router/nginx.conf').read_text()
    old_bind = f'listen 127.0.0.1:{old_port};'
    require(config.count(old_bind)==1 and '$http_tailscale_user_login' in config, 'Private binding changed')
    with (router/'nginx.conf').open('x') as stream:
        stream.write(config.replace(old_bind,f'listen 127.0.0.1:{port};'))
    shutil.copyfile(base/'router/midtown.html', router/'midtown.html')
    publish(previous, port, image, crysis=root.name, revision=receipt['revision'])


def publish(previous, port, image, **changes):
    """Activate an already prepared private desktop and retain the old target."""
    root = Path.cwd()
    prior = previous['release']
    old_port = previous['port']
    base = root.parent/prior
    router = root/'router'
    require(root.parent == Path.home()/'.local/state/windows96-releases', 'Invalid desktop path')
    require(33374 <= port <= 33399 and port != old_port, 'Invalid desktop port')
    old = inspect(previous['container'])
    require(old['State']['Running'] and any(m['Source'] == str(base/'router') and
            m['Destination']=='/release' for m in old['Mounts']), 'Desktop mount changed')
    for name, container in previous['services'].items():
        require(inspect(container)['State']['Running'], f'Previous game service stopped: {name}')
    before = routes()
    key, = [key for key in before['Web'] if key.endswith(':8443')]
    old_target = f'http://127.0.0.1:{old_port}'
    target = f'http://127.0.0.1:{port}'
    require(before['Web'][key]['Handlers']['/']['Proxy'] == old_target, 'Active desktop changed')
    expected = json.loads(json.dumps(before))
    expected['Web'][key]['Handlers']['/']['Proxy'] = target
    for container in changes.get('services', {}).values():
        require(inspect(container)['State']['Running'], 'Replacement service not running')
    write('before-serve.json', before)
    name = f'windows96-{root.name}-desktop'
    cid = run('docker','run','--name',name,'--read-only','--network=host','--cap-drop=ALL',
              '--security-opt=no-new-privileges','--user',f'{os.getuid()}:{os.getgid()}',
              '--mount',f'type=bind,src={router},dst=/release,readonly',
              '--tmpfs','/tmp:rw,nosuid,nodev,noexec,size=32m,mode=1777',
              '--restart=unless-stopped','-d','--entrypoint','nginx',image,'-c','/release/nginx.conf',
              '-g','daemon off;')
    time.sleep(1)
    service = inspect(cid)
    require(service['State']['Running'] and service['RestartCount']==0 and service['Image']==image,
            'New desktop did not start')
    require(routes()==before, 'Another deployment changed Serve')
    info = dict(previous, release=root.name, container=cid, service=name, imageId=image, port=port,
                prior=old_port, previous=prior, **changes)
    write('prepared.json',info)
    try:
        point(target)
        after = routes()
        require(after==expected,'Unexpected Serve configuration')
        write('after-serve.json',after)
        write('active.json',info)
    except Exception:
        if routes()['Web'][key]['Handlers']['/']['Proxy']==target:
            point(old_target)
        raise
    print(root.name, cid[:12], port, info['library'], 'games,',info['installable'],'installable')


if __name__ == '__main__':
    main(*sys.argv[1:])
