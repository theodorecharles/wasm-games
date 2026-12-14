"""Compile the patched CStream counter loop for Wasm and feed it uneven stereo pairs."""
from argparse import ArgumentParser
from pathlib import Path
import runpy
import subprocess
from tempfile import TemporaryDirectory

# A browser task sees frozen OpenAL counters. Updating them requires returning
# to the event loop, so polling a fifth time within one update is a failure.
HARNESS = r"""
#include <cassert>
using ALint = int;
enum { AL_BUFFERS_QUEUED, AL_BUFFERS_PROCESSED };
static int m_pAlSources[] = {0, 1};
static int processed[2], polls, resumed;
static unsigned audioDeferrals;

void alGetSourcei(int source, int query, int *result) {
    ++polls;
    assert(polls <= 4);
    *result = query == AL_BUFFERS_QUEUED ? 4 : processed[source];
}

void update() {
    /* COUNTER LOOP */
    resumed = buffersProcessed[0];
}

void frame(int left, int right, int expect, unsigned deferred) {
    polls = 0;
    resumed = -1;
    processed[0] = left;
    processed[1] = right;
    update();
    assert(polls == 4 && resumed == expect && audioDeferrals == deferred);
}

int main() {
    frame(0, 0, 0, 0);
    frame(1, 0, -1, 1);
    frame(1, 0, -1, 2);
    frame(1, 1, 1, 2);
    frame(0, 3, -1, 3);
    frame(3, 3, 3, 3);
}
"""


def main():
    parser = ArgumentParser(description=__doc__)
    default = runpy.run_path(str(Path(__file__).with_name('gta-browser.py')))['DEFAULT']
    parser.add_argument('--workspace', type=Path, default=default)
    args = parser.parse_args()
    source = args.workspace / 'vice/src/audio/oal/stream.cpp'
    code = source.read_text()
    start = code.index('ALint totalBuffers[2]', code.index('void CStream::Update()'))
    end = code.index('assert(buffersProcessed[0] == buffersProcessed[1]);', start)
    with TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / 'test.cpp').write_text(HARNESS.replace('/* COUNTER LOOP */', code[start:end]))
        subprocess.run(['em++', 'test.cpp', '-sENVIRONMENT=node', '-o', 'test.js'],
                       cwd=folder, check=True)
        subprocess.run(['node', 'test.js'], cwd=folder, check=True, timeout=5)
    print('Stereo polling passed. Uneven channels yielded and matched pairs resumed.')


if __name__ == '__main__':
    main()
