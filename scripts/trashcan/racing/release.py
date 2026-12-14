#!/usr/bin/env python3
"""Stage a checked Windows 96 router overlay and keep the old router for rollback."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import hashlib
from ipaddress import IPv4Address
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

os.umask(0o077)
root = Path.cwd()
name = 'windows96-router'
label = root.name
if root.parent != Path.home()/'.local/state/windows96-releases' or not re.fullmatch('public-[0-9]+',label):
    raise RuntimeError('Run from a dated release directory on Trashcan')
router = root/'router'
site = router/'steam'
record = router/'switch.json'
stage = name+'-check-'+label
old_name = name+'-before-'+label
public = str(IPv4Address(os.environ['W96_ROUTER_IP'])) + ':8099'
preview = '127.0.0.1:33462'
prior = root.parent/os.environ['W96_PREVIOUS']/'router'
ce = root.parent/os.environ['W96_CRYENGINE']
if (prior.parent.parent != root.parent or ce.parent != root.parent or
        not re.fullmatch('public-[0-9]+', prior.parent.name) or not re.fullmatch('ce2-[0-9]+', ce.name)):
    raise ValueError('Expected the active desktop and CryEngine release names')
games = ('monster-truck-madness','monster-truck-madness-2','motocross-madness','motocross-madness-2','moto-racer')
files = ('game-worker.js','game-packages.json','deployment.json','library.json')


def run(*args):
    return subprocess.check_output(args,text=True).strip()


def inspect(service):
    return json.loads(run('docker','inspect', service))[0]


def read(file):
    return json.loads(file.read_bytes())


def check(condition, message):
    if not condition:
        raise ValueError(message)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def hashes(directory):
    return {f:sha((directory/f).read_bytes()) for f in files}


def previous():
    service = inspect(name)
    before = read(prior/'switch.json')
    check(service['Id'] == before['container'] and service['State']['Running'], 'Active release changed')
    check(sha((prior/'router.conf').read_bytes()) == before['config'] and hashes(prior/'steam') == before['after'], 'Previous release changed')
    check(any(m['Source']==str(prior/'steam') and m['Destination']=='/release' for m in service['Mounts']), 'Unexpected desktop')
    return service


def conf():
    original = (prior/'router.conf').read_text()
    start = '    # BEGIN scoped game worker'
    end = '    # END scoped game worker'
    check(original.count(start)==original.count(end)==1, 'Worker routes')
    routes = original[original.index(start):original.index(end)+len(end)]
    marker = 'rewrite ^/(?:'
    check(routes.count(marker) == 1, 'Scoped worker rewrite changed')
    new = routes.replace(marker, marker+'|'.join(games)+'|')
    new += """
    location = /moto-racer/link {
      limit_except GET { deny all; }
      proxy_pass http://127.0.0.1:33463;
    }
"""
    for key in games:
        new += f"""    location = /{key} {{ return 308 /{key}/$is_args$args; }}
    location ^~ /{key}/ {{
      limit_except GET {{ deny all; }}
      root /games;
      index index.html;
      default_type application/octet-stream;
      types {{
        text/html html; text/javascript js mjs; application/json json;
        application/manifest+json webmanifest; text/css css; application/wasm wasm;
        image/x-icon ico; image/png png; image/svg+xml svg; image/jpeg jpg jpeg;
        image/webp webp; audio/wav wav; font/woff2 woff2; font/ttf ttf;
      }}
      add_header Cache-Control "private, no-cache" always;
      add_header Cross-Origin-Opener-Policy same-origin always;
      add_header Cross-Origin-Embedder-Policy require-corp always;
      add_header Cross-Origin-Resource-Policy same-origin always;
      add_header X-Content-Type-Options nosniff always;
      add_header Referrer-Policy no-referrer always;
    }}
"""
        for suffix in ('auth/status','game-data/status'):
            new += f"""    location = /{key}/{suffix} {{
      limit_except GET {{ deny all; }}
      root /games;
      default_type application/json;
      add_header Cache-Control "no-store";
    }}
"""
    return original.replace(routes,new)


def options(config):
    args = ['--entrypoint=nginx','--network=host','--user=1000:1000','--read-only','--cap-drop=ALL',
            '--security-opt=no-new-privileges','--tmpfs','/tmp:rw,nosuid,nodev,noexec,size=32m,mode=1777',
            '--log-opt','max-size=10m','--log-opt','max-file=3']
    for src,dst in [(config,'/etc/nginx/nginx.conf'),(site,'/release'),(ce/'site','/site/crysis'),(root/'games','/games')]:
        args.extend(['--mount',f'type=bind,src={src},dst={dst},readonly'])
    return args


def get(address, path):
    request = urllib.request.Request('http://'+address+path, headers={'Host':'games.tedcharles.net'})
    try:
        with urllib.request.urlopen(request,timeout=25) as resp:
            check(resp.status==200, path)
            return resp.read(),resp.headers
    except OSError as error:
        raise RuntimeError(f'Could not load {path} on {address}') from error


def verify(address):
    for path,expected in hashes(site).items():
        check(sha(get(address,'/steam/'+path)[0])==expected, path)
    before = read(prior/'steam/game-packages.json')['packages']
    current = read(site/'game-packages.json')['packages']
    check(len(current)==len(before)+5 and current[:len(before)]==before,'Package drift')
    check({p['id'] for p in current[-5:]}==set(games),'Wrong additions')
    for filename,field in [('library.json','games'),('deployment.json','ready')]:
        previous_rows = read(prior/'steam'/filename)[field]
        current_rows = read(site/filename)[field]
        check(current_rows[:-5]==previous_rows and {r['id'] for r in current_rows[-5:]}==set(games),field)
    checks = []
    for package in current:
        base = package['path']
        checks.append((base+'service-worker.js', sha((site/'game-worker.js').read_bytes())))
        if package['id'] not in games:
            continue
        body,headers = get(address,base)
        check(body==(root/'games'/package['id']/'index.html').read_bytes() and
              headers.get('Cross-Origin-Embedder-Policy')=='require-corp', base)
        for endpoint,key in [('auth/status','authenticated'),('game-data/status','ready')]:
            body,headers = get(address,base+endpoint)
            check(headers.get_content_type()=='application/json' and json.loads(body)[key], base+endpoint)
        for file,size,digest in package['files']:
            checks.append((base+file,digest))
    def one(row):
        path,digest = row
        b,h = get(address,path)
        check(sha(b)==digest, path)
        if path.endswith(('.js','.mjs','.wasm')):
            check(h.get_content_type() in ('application/javascript','text/javascript','application/wasm'),path)
    with ThreadPoolExecutor(max_workers=6) as workers:
        list(workers.map(one,checks))
    desktop = os.environ['W96_DESKTOP_JS']
    check(re.fullmatch(r'main\.[a-z0-9]+\.js', desktop) and desktop.encode() in get(address,'/')[0], 'Desktop changed')
    for route in ('/midtown-madness/', '/crysis/', '/portal2/', '/cod2-mp/'):
        check(b'<html' in get(address,route)[0].lower(),route)
    print(address,len(current),'packages,',len(checks),'digest checks',flush=True)
    return len(checks)


def wait(address):
    for _ in range(60):
        try:
            get(address,'/steam/library.json')
            return
        except OSError:
            time.sleep(.1)
    raise RuntimeError(address)


def launch():
    service = previous()
    check(not record.exists(),'Release already used')
    pending = router/'preview.conf'
    config = router/'router.conf'
    config.write_text(conf())
    pending.write_text(conf().replace('listen '+public+';', 'listen '+preview+';\n    allow 127.0.0.1;'))
    run('docker','run','--rm',*options(pending),service['Image'],'-t')
    candidate = run('docker','run','-d','--name',stage,*options(pending),service['Image'],'-g','daemon off;')
    try:
        wait(preview)
        count = verify(preview)
    finally:
        run('docker','rm','-f',candidate)
    check(previous()['Id']==service['Id'],'Live router changed during preflight')
    info = dict(release=label,previous=service['Id'],image=service['Image'],before=hashes(prior/'steam'),
                prior=prior.parent.name,config=sha(config.read_bytes()),after=hashes(site),verified=count,
                installable=len(read(site/'game-packages.json')['packages']),previousName=old_name)
    (router/'preflight.json').write_text(json.dumps(info,indent=2)+'\n')


def rollback(info):
    check(inspect(name)['Id']==info['container'] and inspect(old_name)['Id']==info['previous'],'Unexpected live router')
    run('docker','stop','-t','4',info['container'])
    run('docker','rename',info['container'],name+'-reverted-'+label)
    run('docker','rename',info['previous'],name)
    run('docker','start',info['previous'])
    wait(public)
    check(sha(get(public,'/steam/library.json')[0])==info['before']['library.json'],'Restore failed')


def activate():
    service = previous()
    info = read(router/'preflight.json')
    config = router/'router.conf'
    check(not record.exists() and info['config']==sha(config.read_bytes()) and config.read_text()==conf() and
          info['after']==hashes(site) and info['previous']==service['Id'],'Repeat preflight')
    new = run('docker','create','--name',stage,'--restart=unless-stopped',*options(config),service['Image'],'-g','daemon off;')
    info['container']=new
    run('docker','rename',service['Id'],old_name)
    try:
        run('docker','rename',new,name)
    except BaseException:
        run('docker','rename',service['Id'],name)
        raise
    try:
        run('docker','stop','-t','4',service['Id'])
        run('docker','start',new)
        wait(public)
        verify(public)
        record.write_text(json.dumps(info,indent=2)+'\n')
    except BaseException:
        rollback(info)
        raise


if __name__ == '__main__':
    {'preflight':launch,'activate':activate,'rollback':lambda:rollback(read(record))}[sys.argv[1]]()
