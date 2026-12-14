#!/usr/bin/env python3
"""Serve a verified personal library only to the owner of the private desktop."""
from pathlib import Path
import hashlib
import json
import os
import re
import subprocess
import sys

os.umask(0o077)
media = Path.home()/'wasm-game-data/racing'
base = Path.home()/'.local/state/windows96-releases'
name = 'windows96-personal-racing'
address = 'http://127.0.0.1:33464'
port = '9443'


def run(*args):
    return subprocess.check_output(args,text=True).strip()


def check(ok, problem):
    if not ok:
        raise RuntimeError(problem)


def verified():
    doc = json.loads((media/'library.json').read_bytes())
    files = {'library.json'}
    check(set(doc)=={'mt1','mt2','mx1','mx2','mr'}, 'Incomplete catalog')
    for rows in doc.values():
        for f in rows:
            p = f['path']
            check(re.fullmatch(r'(?:m[tx][12]\.iso|mr-[0-9]+\.bin)',p), 'Unexpected file')
            file=media/p
            check(file.is_file() and not file.is_symlink() and file.stat().st_size==f['bytes'], p+' incomplete')
            with file.open('rb') as data:
                check(hashlib.file_digest(data,'sha256').hexdigest()==f['sha256'], p+' failed verification')
            files.add(p)
    return files


def start():
    routes = json.loads(run('tailscale','serve','status','--json')) or {}
    check(port not in (routes.get('TCP') or {}), 'Port already in use')
    release = os.environ['W96_CRYENGINE']
    check(re.fullmatch(r'ce2-[0-9]+', release), 'Expected the private desktop release name')
    identity = base/release/'router/nginx.conf'
    files=verified()
    owner = [line for line in identity.read_text().splitlines() if 'if ($http_tailscale_user_login != "' in line]
    check(len(owner)==1 and 'return 403;' in owner[0], 'Confirm the private desktop owner policy')
    config = media/'private.conf'
    config.write_text("""worker_processes 1;
pid /tmp/nginx.pid;
events { worker_connections 256; }
http {
  access_log off;
  proxy_temp_path /tmp/proxy;
  client_body_temp_path /tmp/body;
  fastcgi_temp_path /tmp/fastcgi;
  uwsgi_temp_path /tmp/uwsgi;
  scgi_temp_path /tmp/scgi;
  server {
    listen 127.0.0.1:33464;
    root /personal;
    default_type application/octet-stream;
    types { application/json json; }
""" + owner[0] + """
    add_header Cache-Control "private, no-store" always;
    add_header Access-Control-Allow-Origin "https://games.tedcharles.net" always;
    add_header Access-Control-Allow-Methods "GET, HEAD, OPTIONS" always;
    add_header Access-Control-Allow-Private-Network "true" always;
    add_header X-Content-Type-Options nosniff always;
    if ($request_method = OPTIONS) { return 204; }
    location / { return 404; }
""" + ''.join('    location = /'+f+' { limit_except GET { deny all; } }\n' for f in sorted(files)) + """
  }
}
""")
    image = run('docker','inspect','-f','{{.Image}}','windows96-router')
    options = ['--network=host','--entrypoint=nginx','--user=1000:1000','--read-only','--cap-drop=ALL',
               '--security-opt=no-new-privileges','--tmpfs','/tmp:rw,nosuid,nodev,noexec,size=16m,mode=1777',
               '--log-opt','max-size=5m','--log-opt','max-file=2',
               '--mount',f'type=bind,src={media},dst=/personal,readonly',
               '--mount',f'type=bind,src={config},dst=/etc/nginx/nginx.conf,readonly']
    run('docker','run','--rm',*options,image,'-t')
    run('docker','run','-d','--name',name,'--restart=unless-stopped',*options,image,'-g','daemon off;')
    code = run('curl','-s','-o','/dev/null','-w','%{http_code}',address+'/library.json')
    check(code=='403','Unauthenticated access must be denied')
    run('sudo','-n','tailscale','serve','--bg','--https='+port,address)
    print('Private library ready',len(files)-1,'media files')


if __name__=='__main__':
    if sys.argv[1]=='start':
        start()
    elif sys.argv[1]=='check':
        print('Verified',len(verified())-1,'files')
