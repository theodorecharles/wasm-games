from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
import tempfile
from pathlib import Path
import unittest
from unittest import mock
import preflight as et


class Installation(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.steam = self.root / 'Steam'
        self.extra = self.root / 'External Library'
        apps = self.steam / 'steamapps'
        apps.mkdir(parents=True)
        (apps / 'libraryfolders.vdf').write_text(
            f'"libraryfolders"\n{{\n"1"\n{{\n"path"\t"{self.extra}"\n}}\n}}\n')
        self.game = self.extra / 'steamapps/common' / et.PIN['steam_directory']
        self.game.mkdir(parents=True)
        self.manifest = self.extra / 'steamapps' / ('appmanifest_' + et.APP + '.acf')
        self.expected = {name: hashlib.sha256(name.encode()).hexdigest() for name in et.PIN['binaries']}

    def install(self, flags=4, done=10):
        self.manifest.write_text(
            f'"AppState"\n{{\n"appid" "{et.APP}"\n"installdir" "{self.game.name}"\n'
            f'"StateFlags" "{flags}"\n"BytesDownloaded" "{done}"\n"BytesToDownload" "10"\n}}\n')
        for name in self.expected:
            (self.game / name).write_bytes(name.encode())

    def state(self):
        return et.status(self.steam, self.expected)['state']

    def test_not_installed(self):
        self.assertEqual(self.state(), 'missing')

    def test_secondary_library_and_missing_base(self):
        self.install()
        self.assertEqual(self.state(), 'check-files')
        (self.game / 'base').mkdir()
        (self.game / 'base/synthetic.bin').write_bytes(b'data')
        self.assertEqual(self.state(), 'matched')

    def test_wrong_or_absent_binary(self):
        self.install()
        (self.game / 'base').mkdir()
        (self.game / 'base/synthetic.bin').write_bytes(b'data')
        a, b = list(self.expected)[:2]
        (self.game / a).write_bytes(b'different')
        (self.game / b).unlink()
        result = et.status(self.steam, self.expected)
        self.assertEqual(result['state'], 'check-files')
        self.assertEqual(result['binaries'][a], 'unsupported')
        self.assertEqual(result['binaries'][b], 'missing')

    def test_partial_and_updating_ignored(self):
        self.install(flags=1026)
        self.assertEqual(self.state(), 'incomplete')
        self.install(done=7)
        self.assertEqual(self.state(), 'incomplete')

    def test_reject_changed_manifest_directory(self):
        self.install()
        self.manifest.write_text(self.manifest.read_text().replace(self.game.name, '../different'))
        with self.assertRaises(ValueError):
            self.state()

    def test_upstream_literals(self):
        hashes = ' '.join(self.expected.values())
        script = 'FILES=(' + ' '.join(self.expected) + ')\nSHA_STEAM=(' + hashes + ')\n'
        self.assertEqual(et.release_hashes(script), self.expected)
        with self.assertRaises(ValueError):
            et.release_hashes(script.replace(hashes, 'missing'))


class OfflineGOG(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.game = self.root / 'GOG Games/DOOM Eternal'
        self.checkout = self.root / 'checkout'
        self.pins = {self.checkout: 'revision', self.checkout / 'framework': 'framework',
                     self.checkout / 'framework/third_party/spirv-cross': 'spirv_cross'}
        for folder in self.pins:
            (folder / '.git').mkdir(parents=True)
        self.files = {name: b'GOG ' + name.encode() for name in et.PIN['binaries']}
        self.script = 'FILES=(' + ' '.join(self.files) + ')\n'
        for label, data in [('STEAM', (n.encode() for n in self.files)), ('GOG', self.files.values())]:
            hashes = ' '.join(hashlib.sha256(b).hexdigest() for b in data)
            self.script += f'SHA_{label}=({hashes})\n'

    def check(self, *args):
        def local_git(folder, *command):
            if '--gog-dir' in args:
                self.assertEqual(command[0], '--no-lazy-fetch')
                command = command[1:]
            if command == ('rev-parse', 'HEAD'):
                return et.PIN[self.pins[folder]]
            self.assertEqual(command, ('show', 'HEAD:scripts/build.sh'))
            return self.script

        out = io.StringIO()
        argv = ['preflight.py', '--checkout', str(self.checkout), *map(str, args)]
        with mock.patch.object(et, 'git', local_git), mock.patch.object(et.sys, 'argv', argv), \
                mock.patch.object(et, 'HERE', self.root / 'collection/project'), \
                mock.patch.object(et, 'prepare', side_effect=AssertionError('unexpected prepare')), \
                redirect_stdout(out):
            code = et.main()
        return code, json.loads(out.getvalue())

    def test_explicit_folder_and_nonempty_base(self):
        args = ('--gog-dir', self.game)
        self.assertEqual(self.check(*args), (0, {'source': et.PIN['revision'][:12], 'gog': {'state': 'missing'}}))
        self.assertFalse(self.game.exists())
        self.game.mkdir(parents=True)
        for name, data in self.files.items():
            (self.game / name).write_bytes(data)
        self.assertEqual(self.check(*args, '--require-install')[0], 1)
        base = self.game / 'base/subdir'
        base.mkdir(parents=True)
        (base / 'empty').touch()
        self.assertEqual(self.check(*args)[1]['gog']['state'], 'check-files')
        (base / 'data').write_bytes(b'data')
        code, report = self.check(*args, '--require-install')
        self.assertEqual(code, 0)
        self.assertEqual(report['gog'], {'state': 'matched', 'asset_bytes': 4, 'asset_files': 2,
                                        'assets_over_4_gib': 0, 'binaries': dict.fromkeys(self.files, 'matched')})

    def test_each_mixed_or_missing_file_fails(self):
        (self.game / 'base').mkdir(parents=True)
        (self.game / 'base/data').write_bytes(b'data')
        for name, data in self.files.items():
            (self.game / name).write_bytes(data)
        for name, data in self.files.items():
            path = self.game / name
            path.write_bytes(name.encode())  # Synthetic Steam bytes at just this position.
            for wanted in ('unsupported', 'missing'):
                code, report = self.check('--gog-dir', self.game, '--require-install')
                self.assertEqual(code, 1)
                self.assertEqual(report['gog']['binaries'][name], wanted)
                path.unlink(missing_ok=True)
            path.write_bytes(data)

    def test_no_fallback_to_steam_or_gog_environment(self):
        self.script = self.script.replace('SHA_GOG=', 'IGNORED=')
        with self.assertRaisesRegex(ValueError, 'SHA_GOG'):
            self.check('--gog-dir', self.game)
        env = {'STEAM_ROOT': str(self.root / 'Steam'), 'GOG_DIR': str(self.game)}
        with mock.patch.dict(et.os.environ, env):
            self.assertEqual(self.check(), (0, {'app': et.APP, 'source': et.PIN['revision'][:12],
                                               'steam': {'state': 'missing'}}))

    def test_gog_literals_are_strict_and_independent(self):
        script = self.script.replace('SHA_STEAM=', 'IGNORED=')
        expected = {name: hashlib.sha256(data).hexdigest() for name, data in self.files.items()}
        self.assertEqual(et.release_hashes(script, 'gog'), expected)
        first = next(iter(expected))
        for changed in [script.replace(first, 'other.exe'), script.replace(expected[first], ''),
                        script.replace(expected[first], 'invalid')]:
            with self.assertRaisesRegex(ValueError, 'GOG'):
                et.release_hashes(changed, 'gog')

    def test_explicit_source_is_required_and_read_only(self):
        for args in [('--gog-dir', ''), ('--gog-dir', self.game, '--prepare'),
                     ('--gog-dir', self.game, '--steam-root', self.root)]:
            with self.assertRaises(SystemExit) as raised, redirect_stderr(io.StringIO()):
                self.check(*args)
            self.assertEqual(raised.exception.code, 2)
