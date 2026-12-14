"""Exercise the reVC streaming launcher with disposable fixture data."""
from contextlib import closing
from http.client import HTTPConnection
import json
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
from threading import Thread
import unittest

api = runpy.run_path(str(Path(__file__).with_name('vice-source.py')))


class Files(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.assets = base / 'game'
        self.build = base / 'build'
        (self.build / 'src').mkdir(parents=True)
        for name in ['reVC.js', 'reVC.wasm']:
            (self.build / 'src' / name).write_bytes(b'test')
        for name in api['REQUIRED']:
            path = self.assets / name.upper()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(name.encode())
        self.img = self.assets / 'MODELS/GTA3.IMG'
        with self.img.open('wb') as f:
            f.seek(api['SMALL'] - 3)
            f.write(b'abcdef')
        (self.assets / 'MODELS/extra.dll').write_bytes(b'ignore')
        (self.assets / 'MODELS/link.dat').symlink_to(base / 'build/src/reVC.js')

    def open_server(self):
        self.server = api['make_server'](self.build, self.assets, False, 0)
        self.addCleanup(self.server.server_close)
        worker = Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(self.server.shutdown)

    def get(self, path, status=200, **headers):
        with closing(HTTPConnection('127.0.0.1', self.server.server_port, timeout=3)) as conn:
            conn.request('GET', path, headers=headers)
            result = conn.getresponse()
            self.assertEqual(status, result.status, path)
            return result.read(), result.headers

    def test_inventory(self):
        files, entries = api['inventory'](self.assets)
        self.assertEqual([e['name'] for e in entries], sorted(api['REQUIRED']))
        self.assertEqual(len(entries), len(files))
        (self.assets / 'MODELS/gta3.img').touch()
        with self.assertRaisesRegex(SystemExit, 'Duplicate'):
            api['inventory'](self.assets)
        self.img.unlink()
        (self.assets / 'MODELS/gta3.img').unlink()
        with self.assertRaisesRegex(SystemExit, 'models/gta3.img'):
            api['inventory'](self.assets)

    def test_pack_and_boundary(self):
        self.open_server()
        data, headers = self.get('/manifest.json')
        self.assertEqual(headers['Cross-Origin-Embedder-Policy'], 'require-corp')
        self.assertEqual(headers['Cross-Origin-Opener-Policy'], 'same-origin')
        entries = json.loads(data)['files']
        payload, _ = self.get('/small.bin')
        self.assertEqual(payload, b''.join(e['name'].encode() for e in entries if e['size'] < api['SMALL']))
        idx = next(i for i, e in enumerate(entries) if e['name'] == 'models/gta3.img')
        end = self.img.stat().st_size - 1
        url = f'/file/{idx}'
        value, meta = self.get(url, 206, Range=f'bytes={end-5}-{end}')
        self.assertEqual(meta['Content-Range'], f'bytes {end-5}-{end}/{end+1}')
        self.assertEqual(value, b'abcdef')
        self.assertEqual(self.get(url, 206, Range=f'bytes={end}-{end}')[0], b'f')
        for interval in ('bytes=1-0', 'bytes=-1', f'bytes=1-{end+1}', f'bytes=0-{end}'):
            self.get(url, 416, Range=interval)
        self.get(url, 416)
        self.get('/file/9999', 404)

    def test_changed_game_files(self):
        self.open_server()
        index = self.server.files.index(self.img)
        url = f'/file/{index}'
        self.get(url, 206, Range='bytes=0-3')
        replacement = self.img.with_suffix('.new')
        with replacement.open('wb') as f:
            f.truncate(self.img.stat().st_size)
        replacement.replace(self.img)
        self.get(url, 409, Range='bytes=0-3')
        self.img.unlink()
        self.get(url, 409, Range='bytes=0-3')
        small = self.server.small_files[0]
        small.write_bytes(b'changed')
        self.get('/small.bin', 409)
        small.unlink()
        self.get('/small.bin', 409)

    def test_local_paths(self):
        self.open_server()
        self.get('/manifest.json', 403, Host='other.invalid')
        self.get('/manifest.json', 403, Origin='https://other.invalid')
        self.get('/manifest.json', 403, **{'Sec-Fetch-Site': 'cross-site'})
        self.get('/MODELS/GTA3.IMG', 404)
        self.get('/../reVC.js', 404)
        self.assertEqual(self.get('/saves.mjs')[1]['Content-Type'], 'text/javascript')
        self.assertEqual(self.get('/reVC.wasm')[1]['Content-Type'], 'application/wasm')


if __name__ == '__main__':
    unittest.main()
