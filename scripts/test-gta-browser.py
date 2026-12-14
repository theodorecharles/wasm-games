"""Local checker tests using synthetic records and no installed games."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import runpy
import struct
from tempfile import TemporaryDirectory
import unittest

api = runpy.run_path(str(Path(__file__).with_name('gta-browser.py')))


class CityCheck(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / 'src/core'
        self.source.mkdir(parents=True)
        self.capacity = self.source / 'config.h'
        self.capacity.write_text('TIMEMODELSIZE = 2,')
        self.data = self.root / 'game/Data'
        self.data.mkdir(parents=True)
        (self.data / 'Default.dat').write_text('# no files here\n')
        (self.data / 'GTA3.DAT').write_text('ide data\\city.ide\nCOLFILE 0 data\\city.col\n')
        (self.data / 'City.ide').write_text('objs\n1, sample\nend\ntobj\n# sun\n2, dawn\n3, dusk\nend\n')
        self.col = self.data / 'city.col'
        self.col.write_bytes(self.record(84) + self.record(63820))

    @staticmethod
    def record(length):
        return b'COLL' + struct.pack('<I', length) + bytes(length)

    def check(self):
        with redirect_stdout(StringIO()) as out:
            api['check_city'](self.root, self.data.parent)
        return out.getvalue()

    def test_large_record_and_mixed_case(self):
        result = self.check()
        self.assertIn('2/2 timed models', result)
        self.assertIn('63,820 bytes', result)

    def test_more_timed_models_than_capacity(self):
        self.capacity.write_text('TIMEMODELSIZE = 1,')
        with self.assertRaisesRegex(SystemExit, 'more timed model slots'):
            self.check()

    def test_incomplete_or_unsupported_record(self):
        for content in (b'COL', b'COL2' + bytes(88), self.record(12), self.record(84)[:-1]):
            with self.subTest(length=len(content)):
                self.col.write_bytes(content)
                with self.assertRaisesRegex(SystemExit, 'collision'):
                    self.check()

    def test_missing_reference(self):
        self.col.unlink()
        with self.assertRaisesRegex(SystemExit, 'Missing city file data/city.col'):
            self.check()

    def test_empty_directory_is_not_an_install(self):
        with self.assertRaisesRegex(SystemExit, 'Missing city manifest'):
            api['check_city'](self.root, self.source)


if __name__ == '__main__':
    unittest.main()
