"""Local smoke tests only. Share four fixed, bounded reads with the test process."""
from pathlib import Path
import os


def spans(size):
    if size <= (1 << 33) + 256:
        raise ValueError('The 8 GiB boundary must lie inside the file')
    return [(0, 64), ((1 << 32) - 32768, 65536), ((1 << 33) - 256, 512), (size - 3, 3)]


def checksum(data):
    value = 2166136261
    for byte in data:
        value = ((value ^ byte) * 16777619) & 0xffffffff
    return value


def snapshot(path):
    chunks = {}
    with path.open('rb') as archive:
        before = os.fstat(archive.fileno())
        size = before.st_size
        for offset, count in spans(size):
            archive.seek(offset)
            chunk = archive.read(count)
            if len(chunk) != count:
                raise ValueError('Incomplete archive range')
            chunks[offset, offset + count - 1] = chunk
        after = os.fstat(archive.fileno())
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise ValueError('Archive changed during the read')
    return {'size': str(size), 'checksums': [checksum(chunk) for chunk in chunks.values()]}, chunks


def installed_sample():
    from preflight import DEFAULT_CHECKOUT, project, status, find_install
    checkout = Path(os.environ.get('ETERNAL_RECOMP', DEFAULT_CHECKOUT)).expanduser()
    steam = Path(os.environ.get('STEAM_ROOT', Path.home() / '.local/share/Steam')).expanduser()
    state = status(steam, project(checkout))
    if state['state'] != 'matched':
        raise ValueError('Waiting for a complete, matching Steam installation')
    game, _ = find_install(steam)
    candidates = [p for p in (game / 'base').glob('*.streamdb') if p.is_file() and not p.is_symlink()]
    if not candidates:
        raise ValueError('No streaming archive found')
    return snapshot(max(candidates, key=lambda p: p.stat().st_size))
