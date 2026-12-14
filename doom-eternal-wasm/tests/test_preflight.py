import hashlib
import tempfile
from pathlib import Path
import unittest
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
