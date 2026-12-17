import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

const patcher = fileURLToPath(new URL('../scripts/apply-episodic-physics.py', import.meta.url));

test('the exact episodic impulse guard rejects a nonfinite constraint before any update under fast-math', t => {
  const dir = mkdtempSync(join(tmpdir(), 'source-episodic-physics-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  // Compile the actual old and new guards without the private engine, with a
  // counter standing in for the first mutation of the body's velocities.
  const [before, after] = JSON.parse(execFileSync('python3', ['-B', '-c',
    'import json,runpy,sys; p=runpy.run_path(sys.argv[1]); print(json.dumps([p[k].decode() for k in ("BEFORE","AFTER")]))',
    patcher], { encoding: 'utf8' }));
  const source = join(dir, 'physics.cpp'), executable = join(dir, 'physics');
  writeFileSync(source, `
#include <cassert>
#include <cmath>
#include <cstring>
#include <initializer_list>
using hk_real = float;
using std::isnan;
struct Query { int m_matrix_index; };
struct Input { int m_n_queries; Query m_vmq[5]; };
static int writes;
static void old_guard(bool physical_unmoveable, bool pinned, Input &, const hk_real *impulse_strength) {
${before}
    ++writes;
}
static void fixed_guard(bool physical_unmoveable, bool pinned, Input &input, const hk_real *impulse_strength) {
${after}
    ++writes;
}
int main() {
    Input rows = {5, {{0},{1},{2},{3},{4}}};
    Input sparse = {1, {{1}}};
    Input empty = {};
    for (unsigned bad : {0x7fc00000u, 0x7f800000u, 0xff800000u}) {
        for (int i = 0; i < 5; ++i) {
            hk_real values[] = {-1.f, 0.f, 8.f, -2.f, 3.f};
            std::memcpy(&values[i], &bad, sizeof(bad));
            writes = 0;
            old_guard(false, false, rows, values);
            // A later invalid row always bypassed the old first-row check.
            if (i > 0) assert(writes == 1);
            writes = 0;
            fixed_guard(false, false, rows, values);
            assert(writes == 0);
            fixed_guard(false, false, sparse, values);
            assert(writes == (i == 1 ? 0 : 1));
            writes = 0;
            values[i] = 2.f;
            fixed_guard(true, false, rows, values);
            fixed_guard(false, true, rows, values);
            fixed_guard(false, false, empty, nullptr);
            assert(writes == 0);
            fixed_guard(false, false, rows, values);
            assert(writes == 1);
        }
    }
}`);
  execFileSync(process.env.SOURCE_WASM_HOST_CXX || 'c++', [
    '-std=c++11', '-O3', '-ffast-math', '-Wall', '-Wextra', '-Werror', source, '-o', executable
  ]);
  execFileSync(executable, [], { cwd: dir });
});

test('the episodic build rejects source drift and a stale relink before publication', () => {
  const build = readFileSync(new URL('../scripts/build-side-modules.sh', import.meta.url), 'utf8');
  const apply = build.indexOf('apply-episodic-physics.py" "${engine_root}"');
  const check = build.indexOf('apply-episodic-physics.py" --check "${engine_root}" --library "${install_dir}/libvphysics.so"');
  assert.ok(apply >= 0 && apply < build.indexOf('python3 waf configure'));
  assert.ok(check > build.indexOf('python3 waf install') && check < build.indexOf('stage_dir="$(mktemp'));
  execFileSync('python3', ['-B', '-c', `
import pathlib, runpy, sys, tempfile
p = runpy.run_path(sys.argv[1])
with tempfile.TemporaryDirectory() as d:
    root = pathlib.Path(d)
    unit = root / p['UNIT']
    unit.parent.mkdir(parents=True)
    unit.write_bytes(p['BEFORE'] + b'unknown source')
    try:
        p['source'](root, False)
    except SystemExit as error:
        assert 'Unexpected' in str(error)
    else:
        raise AssertionError('accepted unreviewed source')
    assert unit.read_bytes() == p['BEFORE'] + b'unknown source'
    library = root / 'libvphysics.so'
    for body in (b'', bytes.fromhex('0061736d01000000'), bytes.fromhex('0061736d010000000a80')):
        library.write_bytes(body)
        try:
            p['check_library'](library)
        except SystemExit:
            continue
        raise AssertionError('accepted an absent or incomplete guard')
`, patcher]);
});
