from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from probe.archive import checksum, snapshot, spans


class Archive(unittest.TestCase):
    def test_distinct_sparse_offsets(self):
        with TemporaryDirectory() as temp:
            p = Path(temp) / 'fixture'
            length = (1 << 33) + 4096
            with p.open('wb') as handle:
                for i, (start, count) in enumerate(spans(length)):
                    handle.seek(start)
                    handle.write(bytes([i + 1]) * count)
            header, chunks = snapshot(p)
            self.assertEqual(header['size'], str(length))
            self.assertEqual(sum(map(len, chunks.values())), 66115)
            self.assertEqual([b[0] for b in chunks.values()], [1, 2, 3, 4])
            self.assertEqual(header['checksums'], [checksum(b) for b in chunks.values()])
            self.assertNotIn((0, 4095), chunks)

    def test_short_archive(self):
        with self.assertRaises(ValueError):
            spans(1 << 33)

    def test_known_fnv(self):
        self.assertEqual(checksum(b'hello'), 0x4f9f2cab)
