import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { prepareDemo, stageDemos, verifyDemoPlayback } from '../scripts/hl2-demo.mjs';
import { portalMaps, portalPlaylist } from '../scripts/episode-demos/portal.mjs';
import { readArchive } from '../scripts/episode-demos/playlist.mjs';
import { coastReference, normalizeCoast, verifyCoast } from '../scripts/episode-demos/lostcoast.mjs';

const root = fileURLToPath(new URL('../', import.meta.url));
const python = code => execFileSync('python3', ['-B', '-c', code], { cwd: root, encoding: 'utf8' });

function compile(t, source, flags = []) {
  const dir = mkdtempSync(join(tmpdir(), 'source-hl2-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const binary = join(dir, 'check');
  writeFileSync(join(dir, 'check.cpp'), source);
  execFileSync(process.env.SOURCE_WASM_HOST_CXX || 'c++', [
    '-std=c++11', '-O2', '-ffast-math', '-Wall', '-Wextra', '-Werror',
    '-I', join(root, 'patches/files'), ...flags, join(dir, 'check.cpp'), '-o', binary
  ]);
  execFileSync(binary, [], { cwd: dir });
}

test('HDR metering counts pixels in the active Source bins and preserves the normalization bin', t => {
  compile(t, readFileSync(new URL('./exposure.cpp', import.meta.url), 'utf8'));
});

test('web video changes keep only a live commentary timer and respect captions', t => {
  const reset = python(`
import runpy
p = runpy.run_path("scripts/apply-hl2-patches.py")
unit = "game/client/c_point_commentary_node.cpp"
patched = p["patch_engine"](unit, "\\tSetAlpha(0);\\n\\tStopCommentary();")
assert patched == p["patch_engine"](unit, patched)
print(patched)
`);
  const harness = `
    #include <cassert>
    struct Node { bool m_bActive; };
    struct Hud {
      Node *m_hActiveNode;
      bool m_bShouldPaint, background;
      int alpha;
      void SetPaintBackgroundEnabled(bool v) { background = v; }
      void SetAlpha(int v) { alpha = v; }
      void StopCommentary() { m_hActiveNode = nullptr; }
      void VidInit() {
        ${reset}
      }
    };
    int main() {
      Node node = {true};
      for (int captions = 0; captions <= 1; ++captions) {
        Hud hud = {&node, !captions, bool(captions), 0};
        hud.VidInit();
        hud.VidInit();
        #ifdef __EMSCRIPTEN__
          assert(hud.m_hActiveNode == &node && hud.alpha == 255);
          assert(hud.background == !captions);
        #else
          assert(!hud.m_hActiveNode && hud.alpha == 0);
        #endif
      }
      node.m_bActive = false;
      Hud hud = {&node, true, false, 255};
      hud.VidInit();
      assert(!hud.m_hActiveNode && !hud.alpha);
      hud.VidInit();
      assert(!hud.m_hActiveNode && !hud.alpha);
    }
  `;
  compile(t, harness, ['-D__EMSCRIPTEN__']);
  compile(t, harness);
});

test('only restored commentary seeks past the normal client sound clock', t => {
  const sync = python(`
import runpy
p = runpy.run_path("scripts/apply-hl2-patches.py")
unit = "engine/EngineSoundClient.cpp"
patched = p["patch_engine"](unit, p["CLIENT_SOUND_SYNC"])
assert patched == p["patch_engine"](unit, patched)
print(patched)
`);
  const harness = `
    #include <cassert>
    enum { CHAN_STATIC = 6, SND_SHOULDPAUSE = 128, CLOCK_SYNC_CLIENT = 2 };
    struct Clock { float GetTime() const { return 40; } } cl;
    int syncs = 0;
    float S_ComputeDelayForSoundtime(float, int clock) {
      assert(clock == CLOCK_SYNC_CLIENT);
      ++syncs;
      return 0.02f;
    }
    float schedule(float soundtime, int iChannel, int iFlags) {
      (void)iChannel;
      (void)iFlags;
      float delay = 0;
      if (soundtime != 0) {
        ${sync}
      }
      return delay;
    }
    int main() {
      assert(schedule(0, CHAN_STATIC, SND_SHOULDPAUSE) == 0);
      assert(schedule(41, CHAN_STATIC, SND_SHOULDPAUSE) == 0.02f);
      assert(schedule(39.875f, CHAN_STATIC, SND_SHOULDPAUSE) == 0.02f);
      assert(schedule(25, CHAN_STATIC, 1) == 0.02f);
      assert(schedule(25, 2, SND_SHOULDPAUSE) == 0.02f);
      assert(syncs == 4);
      #ifdef __EMSCRIPTEN__
        assert(schedule(39.75f, CHAN_STATIC, SND_SHOULDPAUSE) == -0.25f);
        assert(schedule(21.625f, CHAN_STATIC, SND_SHOULDPAUSE | 1) == -18.375f);
        assert(syncs == 4);
      #else
        assert(schedule(21.625f, CHAN_STATIC, SND_SHOULDPAUSE | 1) == 0.02f);
        assert(syncs == 5);
      #endif
    }
  `;
  compile(t, harness, ['-D__EMSCRIPTEN__']);
  compile(t, harness);
});

test('viewport and video resets rewrap captions without losing queued speech or changing normal resets', t => {
  const { layout, reset, scope } = JSON.parse(python(`
import json, runpy
p = runpy.run_path("scripts/apply-hl2-patches.py")
for unit in ("game/client/game_controls/baseviewport.cpp", "game/client/cdll_client_int.cpp",
             "game/client/hud_closecaption.cpp"):
    source = "\\n".join(before for before, _ in p["EDITS"][unit])
    patched = p["patch_engine"](unit, source)
    assert patched == p["patch_engine"](unit, patched)
    assert patched.count(p["CAPTION_HEADER"]) == 1
    if not unit.endswith("hud_closecaption.cpp"):
        assert patched.count(p["CAPTION_SCOPE"]) == 1
print(json.dumps(dict(layout=p["CAPTION_LAYOUT"], reset=p["WEB_CAPTION_RESET"], scope=p["CAPTION_SCOPE"])))
`));
  compile(t, `
    #include <cassert>
    #include "source_wasm_caption_resize.h"
    struct Item {
      struct Work {
        bool stale = true;
        void PurgeAndDeleteElements() { stale = false; }
      } m_Work;
      int width = 840, height = 120;
      bool computed = true;
      void SetWidth(int value) { width = value; }
      void SetHeight(int value) { height = value; }
      void SetSizeComputed(bool value) { computed = value; }
      ${layout}
    };
    struct Captions {
      struct Items {
        Item entries[2];
        int Count() { return 2; }
        Item* operator[](int i) { return &entries[i]; }
      } m_Items;
      bool pending = true, locked = true;
      void Reset() {
        ${reset}
        pending = locked = false;
      }
      void ReloadLayout() {
        ${scope}
        Reset();
      }
      void VideoChange() {
        ${scope}
        ReloadLayout();
        assert(SourceWasmCaptionResize::Active());
        Reset();
      }
    };
    int main() {
      Captions captions;
      assert(!SourceWasmCaptionResize::Active());
      captions.VideoChange();
      captions.ReloadLayout();
      assert(!SourceWasmCaptionResize::Active());
      for (auto& item : captions.m_Items.entries) {
        assert(!item.computed && !item.width && !item.height && !item.m_Work.stale);
      }
      assert(captions.pending && captions.locked);
      captions.Reset();
      assert(!captions.pending && !captions.locked);
    }
  `, ['-D__EMSCRIPTEN__']);
});

test('client speech time follows block audio across frame rates, pauses, and overlapping voices', t => {
  compile(t, readFileSync(new URL('./voice-clock.cpp', import.meta.url), 'utf8'));
});

test('episode animation, save recovery and visibility keep finite data under fast math', t => {
  const patches = JSON.parse(python(`
import json, runpy
p = runpy.run_path("scripts/apply-hl2-patches.py")
print(json.dumps({key: p["WEB_" + key] for key in
                  ("LAYER_TIMING", "POSE_SAVE", "POSE_RESTORE", "RAY_CHECK")}))
  `));
  compile(t, `
    #include <cassert>
    #include "source_wasm_finite.h"
    struct Layer { float start, peak, tail, end; };
    bool timed(const Layer &layer) {
      const Layer *pLayer = &layer;
      ${patches.LAYER_TIMING}
        return true;
      return false;
    }
    struct Vec { float x, y, z; };
    struct Ray { Vec m_Start, m_Delta, m_Extents; };
    int traces = 0;
    void trace(const Ray &ray) {
      ${patches.RAY_CHECK}
      ++traces;
    }
    struct CStudioHdr { int GetNumPoseParameters() const { return 3; } };
    struct Actor {
      enum { NUM_POSEPAREMETERS = 4 };
      struct Params {
        float data[4];
        float operator[](int i) const { return data[i]; }
        void Set(int i, float value) { data[i] = value; }
      } m_flPoseParameter;
      CStudioHdr *hdr;
      void LockStudioHdr() {}
      CStudioHdr *GetModelPtr() { return hdr; }
      float GetPoseParameter(int i) { return m_flPoseParameter[i] - (i+1)*0.25f; }
      float SetPoseParameter(CStudioHdr *model, int iParameter, float value) {
        assert(iParameter < model->GetNumPoseParameters());
        float flNewValue = value + (iParameter+1)*0.25f;
        ${patches.POSE_SAVE}
        return value;
      }
      int restore() {
        int result = 17;
        ${patches.POSE_RESTORE}
      }
    };
    int main() {
      CStudioHdr model;
      assert(timed({0,0.2f,0.8f,1}));
      assert(timed({-90,-45,45,90}));
      assert(!timed({0,0,0,0}));
      trace({{10,-5,0},{0,0,0},{0,0,0}});
      trace({{5,6,7},{0,100,0},{16,16,32}});
      const unsigned special[] = {0xffc00000u,0x7fc00001u,0xff800000u,0x7f800000u};
      for (unsigned raw : special) {
        float x;
        __builtin_memcpy(&x,&raw,sizeof(x));
        assert(!timed({x,x,x,x}));
        assert(!timed({x,0,1,1}) && !timed({0,x,1,1}));
        assert(!timed({0,0,x,1}) && !timed({0,0,1,x}));
        trace({{x,1,1},{1,1,1},{0,0,0}});
        trace({{1,1,1},{1,x,1},{0,0,0}});
        trace({{1,1,1},{1,1,1},{0,0,x}});
        Actor a = {{{x,0.375f,x,x}}, &model};
        assert(a.restore()==17);
        assert(a.GetPoseParameter(0)==0 && a.GetPoseParameter(2)==0);
        assert(a.m_flPoseParameter[1]==0.375f && a.m_flPoseParameter[3]==0);
        assert(a.SetPoseParameter(&model,1,x)==-0.125f);
        assert(a.m_flPoseParameter[1]==0.375f);
        assert(a.SetPoseParameter(&model,1,0.25f)==0.25f);
        assert(a.m_flPoseParameter[1]==0.75f);
        Actor loading = {{{0.5f,x,0.5f,0}}, nullptr};
        assert(loading.restore()==17 && loading.m_flPoseParameter[1]==0);
      }
      assert(traces==2);
    }
  `, ['-D__EMSCRIPTEN__']);
});

test('the intro converter runs only for gamma-authored effects on the hardware sRGB path', t => {
  const color = python('import runpy; print(runpy.run_path("scripts/apply-hl2-patches.py")["COLOR"])');
  const code = `
#include <cassert>
struct Config {
    int enabled; bool support, read, software;
    int GetIntValue() { return enabled; }
    bool SupportsSRGB() { return support; }
    bool CanDoSRGBReadFromRTs() { return read; }
    bool NeedsShaderSRGBConversion() { return software; }
};
int main() {
    for (int mask = 0; mask < 32; ++mask) {
        bool bNeedsSRGBAdapter = (mask & 16) != 0;
#ifdef __EMSCRIPTEN__
        Config config = {mask & 1, bool(mask & 2), bool(mask & 4), bool(mask & 8)};
        Config *g_pHardwareConfig = &config, *params[] = {&config};
        enum { ENABLESRGB = 0 };
#endif
${color}
#ifdef __EMSCRIPTEN__
        assert(bNeedsSRGBAdapter == ((mask & 15) == 6));
#else
        assert(bNeedsSRGBAdapter == bool(mask & 16));
#endif
    }
}`;
  compile(t, code);
  compile(t, code, ['-D__EMSCRIPTEN__']);
});

test('the extra replay bit is consumed once and only for protocol 24 demo playback in the web build', t => {
  const flag = python('import runpy; print(runpy.run_path("scripts/apply-hl2-patches.py")["FLAG"])');
  const code = `
#include <cassert>
struct Channel {
    int protocol; bool playing;
    bool IsPlayback() const { return playing; }
    int GetProtocolVersion() const { return protocol; }
};
int main() {
    for (int m_nProtocol = 23; m_nProtocol <= 25; ++m_nProtocol)
    for (int version = 23; version <= 25; ++version)
    for (int playing = 0; playing <= 1; ++playing) {
        Channel channel = {version, playing != 0};
        Channel *m_NetChannel = &channel;
        (void)m_NetChannel;
        struct Reader { int count = 0; void ReadOneBit() { ++count; } } buffer;
#if defined(REPLAY_ENABLED)
        buffer.ReadOneBit();
${flag}
#endif
#if defined(REPLAY_ENABLED)
        assert(buffer.count == 1);
#elif defined(__EMSCRIPTEN__)
        assert(buffer.count == (playing && version == 24 && m_nProtocol == 24));
#else
        assert(buffer.count == 0);
#endif
    }
}`;
  compile(t, code);
  compile(t, code, ['-D__EMSCRIPTEN__']);
  compile(t, code, ['-D__EMSCRIPTEN__', '-DREPLAY_ENABLED']);
});

test('an unexpected shader stops the patch before writing, and diagnostics work in either order', () => {
  python(String.raw`
import pathlib, runpy, tempfile
p = runpy.run_path('scripts/apply-hl2-patches.py')
diag = runpy.run_path('scripts/apply-facial-input-diagnostics.py')
def expect_error(fn):
    try: fn()
    except ValueError: return
    raise AssertionError("unexpected patch success")

def fixture(root, first):
    for name, edits in p['EDITS'].items():
        path = root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text('\n'.join(before for before, _ in edits))
    for name, anchor, replacement in diag['replacements']():
        path = root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        with path.open('a') as f: f.write(anchor + '\n')
    legacy = root / 'engine/spatialpartition.cpp'
    legacy.write_bytes(b'// \xe9\n' + legacy.read_bytes())
    unit, shader = root / p['UNIT'], root / p['SHADER']
    unit.write_text('#include "toolframework_client.h"\n' + unit.read_text())
    shader.parent.mkdir(parents=True)
    shader.write_text(p['COMBO'] * 2)
    original = unit.read_text()
    expect_error(lambda: p['install'](root, False))
    assert unit.read_text() == original and not (root/'public'/p['HEADER']).exists()
    (root / 'public').mkdir(exist_ok=True)
    shader.write_text(p['COMBO'] + '\n')
    expect_error(lambda: p['install'](root, True))
    def observe():
        for path, text in diag['planned_changes'](root).items():
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_text(text)
    if first: observe()
    p['install'](root, False)
    observe()
    p['install'](root, True)
    expected = unit.read_text()
    assert expected.index('voiceClocks.Sample') < expected.index('source_wasm_facial_frame.inl')
    p['install'](root, False)
    assert expected == unit.read_text()
    assert all(path.read_text() == text for path, text in diag['planned_changes'](root).items())
    assert shader.read_text().count(p['COLOR']) == 1
    exposure = (root / 'game/client/viewpostprocess.cpp').read_text()
    assert exposure.count(p['WEB_EXPOSURE']) == exposure.count(p['EXPOSURE_PENDING']) == 1
    assert (root / 'public' / p['EXPOSURE_HEADER']).is_file()
    assert legacy.read_bytes().startswith(b'// \xe9\n')
    assert (root / 'public/bone_setup.cpp').read_text().count(p['WEB_LAYER_TIMING']) == 2
    roller = (root / 'game/client/hl2/c_npc_rollermine.cpp').read_text()
    assert roller.count('CLIENTEFFECT_MATERIAL( "effects/rollerglow" )') == 1
    assert roller.index('CLIENTEFFECT_REGISTER_END()') < roller.index(p['ROLLER'])
    expect_error(lambda: p['patch_client'](expected + expected))
    for name, edits in p['EDITS'].items():
        current = (root / name).read_bytes().decode('latin1')
        assert p['patch_engine'](name, current) == current
        before, after = edits[0]
        expect_error(lambda: p['patch_engine'](name, current + before))
        expect_error(lambda: p['patch_engine'](name, current.replace(after, 'unexpected code')))
    helper = root / 'public' / p['HEADER']
    helper.write_text('unrelated edits')
    expect_error(lambda: p['install'](root, False))
    assert helper.read_text() == 'unrelated edits'
    return expected

with tempfile.TemporaryDirectory() as d:
    root = pathlib.Path(d)
    assert fixture(root / 'a', True) == fixture(root / 'b', False)
`);
  const build = readFileSync(join(root, 'scripts/build-side-modules.sh'), 'utf8');
  const full = build.indexOf('apply-hl2-patches.py" "${engine_root}"');
  const relink = build.indexOf('apply-hl2-patches.py" --check "${engine_root}"');
  assert.ok(full > 0 && full < build.indexOf('python3 waf configure'));
  assert.ok(relink > build.indexOf('python3 waf install') && relink < build.indexOf('stage_dir="$(mktemp'));
  assert.doesNotMatch(build, /if \[\[ "\$\{game\}" == hl2/);
  assert.match(build, /hl2\|portal\|episodic\) ;;/);
});

test('standalone episode entity text uses the entire file payload without changing binary lumps', t => {
  const patch = python('import runpy; print(runpy.run_path("scripts/apply-hl2-patches.py")["WEB_ENTITY_LENGTH"])');
  compile(t, `
    #include <cassert>
    struct lumpfileheader_t { int lumpOffset, lumpID, lumpVersion, lumpLength, mapRevision; };
    enum { LUMP_ENTITIES = 0 };
    struct FS { unsigned int Size(unsigned int size) const { return size; } };
    int read(lumpfileheader_t lumpHeader, unsigned int lumpFile) {
      FS fs;
      const auto *g_pFileSystem = &fs;
      ${patch}
      return lumpHeader.lumpLength;
    }
    int main() {
      assert(read({20,0,0,393254,4186},393273) == 393253);
      assert(read({20,0,0,428649,4427},428692) == 428672);
      assert(read({20,0,0,64,1},84) == 64);
      assert(read({20,1,0,64,1},100) == 64);
      assert(read({20,0,1,64,1},100) == 64);
      assert(read({24,0,0,64,1},100) == 64);
      assert(read({20,0,0,64,1},19) == 64);
    }
  `, ['-D__EMSCRIPTEN__']);
});

test('only a normal first-person replay can keep the client’s interpolated player origin', t => {
  const [override, origin] = JSON.parse(python(`
import json, runpy
p = runpy.run_path("scripts/apply-hl2-patches.py")
print(json.dumps([p["WEB_VIEW_OVERRIDE"], p["WEB_VIEW_ORIGIN"]]))
  `));
  const check = `
    #include <cassert>
    #include <cstring>
    enum { FDEMO_NORMAL = 0 };
    struct V { bool flag; bool GetBool() const { return flag; } };
    struct Cmd {
      bool active;
      bool CheckParm(const char *s) const {
        assert(!strcmp(s, "-source-wasm-demo-once"));
        return active;
      }
    } cmd;
    Cmd *CommandLine() { return &cmd; }
    struct Prediction {
      int writes;
      void SetViewOrigin(int v) { assert(v == 123); ++writes; }
    };
    bool overridden;
    int calls;
    struct View { int viewOrigin; };
    bool OverrideView(View &) { ++calls; return overridden; }
    int main() {
      for (int flags = 0; flags < 128; ++flags) {
        cmd.active = !(flags & 1);
        overridden = flags & 2;
        const bool m_bTimeDemo = flags & 4;
        struct { int m_nMaxClients; } cl = { (flags & 8) ? 2 : 1 };
        struct { int flags; } m_LastCmdInfo = { (flags & 16) ? 1 : FDEMO_NORMAL };
        V demo_interpolateview = { !(flags & 32) }, demo_legacy_rollback = { bool(flags & 64) };
        Prediction pred = {0}, *g_pClientSidePrediction = &pred;
        View outinfo = {123};
        bool bHasValidData = false;
        calls = 0;
        ${override}
        assert(calls == 1 && bHasValidData == overridden);
        ${origin}
        assert(pred.writes == (flags == 0 ? 0 : 1));
      }
    }
  `;
  compile(t, check, ['-D__EMSCRIPTEN__']);
});

function fixtureDemo(version = 24, game = 'hl2', map = 'd1_trainstation_02') {
  const header = Buffer.alloc(1072);
  header.write('HL2DEMO');
  header.writeInt32LE(3, 8);
  header.writeInt32LE(version, 12);
  header.write('localhost:0', 16);
  header.write(map, 536);
  header.write(game, 796);
  header.writeInt32LE(-80, 1060);
  const sync = Buffer.from([3, 0, 0, 0, 0]);
  const cmd = Buffer.from([4, 0, 0, 0, 0, 3, 0, 0, 0, 65, 66, 0]);
  const packet = Buffer.alloc(5 + 84 + 4 + 1);
  packet[0] = 2;
  packet.writeInt32LE(234, 1);
  packet.writeUInt32LE(1, 89);
  packet[93] = 121;
  const stop = Buffer.from([7, 0, 0, 0]);
  return { input: Buffer.concat([header, sync, cmd, packet, stop]), packet };
}

test('Lost Coast enables the fisherman on both sides without changing base-game builds', () => {
  python(String.raw`
import hashlib, os, runpy, tempfile
from pathlib import Path
from types import SimpleNamespace
patch = runpy.run_path("scripts/apply-lostcoast.py")
body = 'def run(bld, game):\n\tsource = []\n' + patch['ANCHOR'] + '\treturn defines, source\n'
with tempfile.TemporaryDirectory() as work:
    root = Path(work).resolve()
    client, server = [root / 'game' / mod / 'wscript' for mod in ('client', 'server')]
    for file in (client, server):
        file.parent.mkdir(parents=True)
        file.write_text(body)
        patch['SCRIPTS'][file.parent.name] = hashlib.sha256(body.encode()).hexdigest()
    def rejected(check=False):
        try:
            patch['apply'](root, check)
        except ValueError:
            return
        raise AssertionError('incomplete build accepted')
    rejected()
    assert client.read_text() == server.read_text() == body
    scene = server.parent / patch['PROP']
    scene.parent.mkdir()
    scene.touch()
    dialog = root / 'gameui' / 'CommentaryDialog.h'
    dialog.parent.mkdir()
    dialog.write_text(patch['DIALOG'])
    rejected()
    assert client.read_text() == server.read_text() == body
    dialog.write_text(patch['DIALOG'] * 2)
    server.write_text(body + '# changed\n')
    rejected()
    assert client.read_text() == body
    server.write_text(body)
    rejected(True)
    patch['apply'](root, False)
    patch['apply'](root, False)
    patch['apply'](root, True)
    assert dialog.read_text() == (patch['DIALOG'] + patch['RECENTER']) * 2
    for file in (client, server):
        patched = file.read_text()
        assert patched.count('HL2_LOSTCOAST=1') == 1
        scope = {'os': os}
        exec(patched, scope)
        for build in ('hl2', 'episodic'):
            bld = SimpleNamespace(env=SimpleNamespace(GAMES=build))
            for variant in ('hl2', 'lostcoast', 'episodic'):
                os.environ['SOURCE_WASM_GAME'] = variant
                shared = {'defines': ['BASE']}
                flags, files = scope['run'](bld, shared)
                active = build == 'hl2' and variant == 'lostcoast'
                assert shared['defines'] == ['BASE']
                assert flags == ['BASE'] + ['HL2_LOSTCOAST=1'] * active
                assert files == [patch['PROP']] * (active and file == server)
`);
});

test('E3 conversion requires the original recording, matching local schema and full edited timeline', () => {
  const { input } = fixtureDemo(25, 'lostcoast', 'd2_lostcoast');
  assert.throws(() => normalizeCoast(input), /bundled E3/);
  assert.throws(() => coastReference(fixtureDemo(25).input), /short local Lost Coast/);
  assert.throws(() => coastReference(input), /initial signon/);
  const first = Buffer.alloc(93);
  first[0] = 1;
  const tables = Buffer.alloc(10);
  tables[0] = 6;
  tables.writeUInt32LE(1, 5);
  const ref = Buffer.concat([input.subarray(0, 1072), first, tables, input.subarray(1072)]);
  assert.throws(() => coastReference(ref), /current Lost Coast build/);
  assert.throws(() => verifyCoast(fixtureDemo(24, 'lostcoast', 'd2_lostcoast').input), /timeline/);
});

test('the offline Episode One playlist marks gaps and verifies adjacent-map tails, order and checksums', t => {
  const dir = mkdtempSync(join(tmpdir(), 'source-episode-archive-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  function file(name, map, raw = false) {
    const { input } = fixtureDemo(24, 'episodic', map);
    const data = raw ? input : prepareDemo(input).bytes;
    writeFileSync(join(dir, name), data);
    return { name, present: true, sha256: createHash('sha256').update(data).digest('hex') };
  }
  const read = (...rows) => {
    writeFileSync(join(dir, 'recordings.json'), JSON.stringify(rows));
    return readArchive(dir);
  };
  const first = file('ep1_c17_02_a.dem', 'ep1_c17_02');
  const tail = file('ep1_c17_02_a_2.dem', 'ep1_c17_02b');
  const gap = { name: 'ep1_c17_02b_b.dem', present: false };
  const next = file('ep1_c17_02a_c.dem', 'ep1_c17_02a');
  const report = read(first, tail, gap, next);
  assert.equal(report.count, 3);
  assert.equal(report.ticks, 702);
  assert.deepEqual(report.missing, [gap.name]);
  assert.deepEqual(report.groups.map(g => g.files), [[first.name, tail.name], [next.name]]);
  assert.throws(() => read(gap), /No converted/);
  assert.throws(() => read(next, first), /route/);
  assert.throws(() => read(tail, tail), /repeated/);
  assert.throws(() => read({ ...first, name: '../file.dem' }), /Invalid/);
  assert.throws(() => read({ ...first, sha256: 'bad' }), /Changed/);
  assert.throws(() => read(file('ep1_c17_02_d_2.dem', 'ep1_c17_05')), /Unexpected converted/);
  assert.throws(() => read(file('ep1_c17_02_e.dem', 'ep1_c17_02', true)), /Unexpected converted/);
});

test('demo preparation keeps native packets, omits recorded console text and handles the changelevel clock reset', () => {
  for (const protocol of [24, 25]) {
    const { input, packet } = fixtureDemo(protocol);
    const { bytes, ticks, skipped, map } = prepareDemo(input);
    assert.equal(map, 'd1_trainstation_02');
    assert.equal(ticks, 234);
    assert.equal(skipped, 1);
    assert.equal(bytes.readInt32LE(1060), 234);
    assert.equal(input.readInt32LE(1060), -80);
    assert.deepEqual(bytes.subarray(1077, -5), packet);
    assert.equal(bytes.at(-5), 7);
    assert.equal(bytes.readInt32LE(bytes.length - 4), ticks);
  }
});

test('Portal accepts its original and recent local recordings on shipped maps', () => {
  for (const protocol of [15, 24, 25]) {
    for (const name of ['testchmb_a_00', 'testchmb_a_08_advanced', 'testchmb_a_15', 'escape_02']) {
      const { input, packet } = fixtureDemo(protocol, 'portal', name);
      const demo = prepareDemo(input);
      assert.equal(demo.map, name);
      assert.equal(demo.variant, 'portal');
      assert.equal(demo.protocol, protocol);
      assert.equal(demo.skipped, 1);
      assert.deepEqual(demo.bytes.subarray(1077, -5), packet);
    }
  }
  for (const map of ['testchmb_a_12', 'testchmb_a_15_advanced', 'escape_03', 'background1', 'd1_trainstation_01', '../escape_01'])
    assert.throws(() => prepareDemo(fixtureDemo(15, 'portal', map).input), /recorded game/);
  assert.throws(() => prepareDemo(fixtureDemo(15).input), /protocol/);
  assert.throws(() => prepareDemo(fixtureDemo(14, 'portal', 'escape_00').input), /protocol/);
});

test('Portal requires the whole route including split demos in campaign order', t => {
  const dir = mkdtempSync(join(tmpdir(), 'portal-demos-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const rows = [];
  const write = (name, input) => {
    writeFileSync(join(dir, name), input);
    return { name, sha256: createHash('sha256').update(input).digest('hex') };
  };
  const playlist = entries => {
    writeFileSync(join(dir, 'recordings.json'), JSON.stringify(entries));
    return portalPlaylist(dir);
  };
  const names = JSON.parse(execFileSync('python3', ['-B', '-c',
    'import json, runpy, sys; print(json.dumps(runpy.run_path(sys.argv[1])["portal_route"]()))',
    join(root, 'scripts/episode-demos/import.py')], { encoding: 'utf8' }));
  assert.equal(names.length, 25);
  for (const name of names) {
    const map = name.replace(/(?:_[1-3])?\.dem$/, '');
    const data = prepareDemo(fixtureDemo(15, 'portal', map).input).bytes;
    rows.push(write(name, data));
  }
  const result = playlist(rows);
  assert.deepEqual(result.files, names);
  assert.equal(result.ticks, 234 * 25);
  assert.equal(result.maps, 18);
  assert.equal(portalMaps.at(-1), 'escape_02');
  assert.throws(() => playlist(rows.slice(1)), /Incomplete/);
  assert.throws(() => playlist([rows[1], rows[0], ...rows.slice(2)]), /next recording/);
  writeFileSync(join(dir, names[0]), 'bad data');
  assert.throws(() => playlist(rows), /Changed/);
  rows[0] = write(names[0], fixtureDemo(15, 'portal', 'escape_00').input);
  assert.throws(() => playlist(rows), /Unexpected/);
});

test('local replay rejects old or incomplete data and limits playlist size before any browser work', async () => {
  assert.throws(() => prepareDemo(fixtureDemo(7).input), /protocol/);
  const { input } = fixtureDemo();
  assert.throws(() => prepareDemo(input.subarray(0, -4)), /Incomplete/);
  const short = Buffer.from(input);
  short.writeInt32LE(-1, 1082);
  assert.throws(() => prepareDemo(short), /Truncated/);
  await assert.rejects(stageDemos(null, 'https://example.org/', [input]), /local/);
  await assert.rejects(stageDemos(null, 'http://localhost/', Array(33).fill(input)), /1–32/);
});

test('episode replays use the selected game directory and cannot mix episodes', async () => {
  const base = 'http://localhost/';
  const adapter = readFileSync(join(root, 'web/game-adapter.js'), 'utf8');
  const calls = new Map();
  const page = {
    request: { get: async () => ({ ok: () => true, text: async () => adapter }) },
    route: async (path, fn) => fn({ fulfill: async ({ body }) => calls.set(path, body) })
  };
  const cases = [['episodic', 'ep1_citadel_00'], ['episodic', 'ep1_c17_00a'], ['ep2', 'ep2_outland_01'], ['lostcoast', 'd2_lostcoast'], ['portal', 'testchmb_a_07']];
  const demos = cases.map(([game, map]) => fixtureDemo(25, game, map).input);
  for (const [i, input] of demos.entries()) {
    const [entry] = await stageDemos(page, base, [input]);
    assert.deepEqual([entry.variant, entry.map], cases[i]);
    const source = calls.get(base + 'game-adapter.js*');
    assert.ok(source.includes('if (context.variant !== "' + entry.variant + '")'));
    assert.ok(source.includes('"+demo_legacy_rollback","0","+playdemo","t0"'));
    assert.ok(source.includes("module.FS.writeFile('/game/' + context.variant + '/' + localDemos[i]"));
  }
  await assert.rejects(stageDemos(null, base, demos), /same game/);
  for (const [game, map] of [['lostcoast', 'test_hardware'], ['ep2', 'd2_lostcoast'], ['ep2', 'ep1_c17_01'], ['episodic', 'ep1_c17_../01'], ['other', 'ep2_outland_01']])
    assert.throws(() => prepareDemo(fixtureDemo(25, game, map).input), /recorded game/);
});

test('the replay list reaches Source as one argument and uses only generated file names', async () => {
  const calls = new Map();
  const page = {
    request: { get: async () => ({ ok: () => true, text: async () => readFileSync(join(root, 'web/game-adapter.js'), 'utf8') }) },
    route: async (path, fn) => { await fn({ fulfill: async ({ body }) => calls.set(path, body) }); }
  };
  const { input } = fixtureDemo();
  const list = await stageDemos(page, 'http://localhost/', [input, input]);
  assert.deepEqual(list.map(d => d.name), ['t0.dem', 't1.dem']);
  assert.match(calls.get('http://localhost/game-adapter.js*'), /"\+startdemos","t0 t1"/);
  assert.deepEqual(calls.get('http://localhost/local-test-1.dem'), prepareDemo(input).bytes);
  const full = await stageDemos(page, 'http://localhost/', Array(32).fill(input));
  const names = full.map(d => d.name.slice(0, -4));
  assert.equal(new Set(names).size, 32);
  assert.ok(names.every(n => /^t[a-z0-9]$/.test(n)));
  assert.ok(names.join(' ').length < 96);
  const source = calls.get('http://localhost/game-adapter.js*');
  assert.ok(source.includes('"+startdemos","' + names.join(' ') + '"'));
  assert.ok(source.includes('"+demo_legacy_rollback","0","+startdemos"'));
  assert.ok(!source.includes('"+demo_interpolateview","0"'));
  assert.ok(source.includes('const localDemos = ' + JSON.stringify(names)));

  // The launcher applies one camera mode to the entire playlist.
  const remote = Buffer.from(input);
  remote.write('remote-host', 16);
  const { packet } = fixtureDemo();
  for (const flags of [1, 2, 4]) {
    const edited = Buffer.from(input);
    edited.writeUInt32LE(flags, edited.indexOf(packet) + 5);
    for (const inputs of [[edited], [input, edited], [remote]]) {
      await stageDemos(page, 'http://localhost/', inputs);
      assert.ok(!calls.get('http://localhost/game-adapter.js*').includes('+demo_legacy_rollback'));
    }
  }
});

test('native replay proof requires a single ordered completion per demo including handoffs', () => {
  const playlist = [
    { name: 't0.dem', map: 'first', ticks: 56 },
    { name: 't1.dem', map: 'next', ticks: 1 }
  ];
  const a = '[hl2-demo] finished t0.dem tick 56';
  const b = '[hl2-demo] finished t1.dem tick 1';
  assert.deepEqual(verifyDemoPlayback(playlist, ['loading', a, 'loading', b, 'menu']),
    { count: 2, ticks: 57, maps: ['first', 'next'] });
  assert.throws(() => verifyDemoPlayback([], []), /nonempty/);
  assert.throws(() => verifyDemoPlayback(playlist, [a, 'menu']), /Incomplete/);
  for (const lines of [[b, a], [a, b, b], [a, a], [a, b + '0']])
    assert.throws(() => verifyDemoPlayback(playlist, lines), /Unexpected/);
});

test('web video modes use bounded canvas dimensions and honor device texture limits', t => {
  const p = JSON.parse(python(`
import json, runpy
p = runpy.run_path("scripts/apply-hl2-patches.py")
print(json.dumps({key: p[key] for key in ("WEB_WINDOW","WEB_LIMIT","WEB_CLAMP","DISPLAY_CLAMP")}))`));
  const code = `
#include <algorithm>
#include <cassert>
#define MIN(a,b) std::min(a,b)
struct VideoMode { int m_Width, m_Height; };
struct Config {
    VideoMode m_VideoMode;
    bool window;
    bool Windowed() const { return window; }
};
struct WindowMode { int width, height; } requested;
WindowMode &RequestedWindowVideoMode() { return requested; }
enum { VIDEO_MODE_REQUESTED_WINDOW_SIZE = 42 };
int lookup(int nDesiredWidth, int nDesiredHeight, bool bWindowed) {
    (void)nDesiredWidth; (void)nDesiredHeight; (void)bWindowed;
${p.WEB_WINDOW}
    return -1;
}
Config clamp(bool window) {
    VideoMode videoMode = {1920, 1280};
    Config config = {{4096, 3000}, window};
${p.WEB_CLAMP}
${p.DISPLAY_CLAMP}
    return config;
}
struct HardwareCaps_t { int m_MaxTextureWidth, m_MaxTextureHeight; };
struct Device {
    HardwareCaps_t caps;
    HardwareCaps_t GetHardwareCaps(int i) const { assert(i == 1); return caps; }
};
struct Display { int m_nWidth, m_nHeight; };
Display maximum(int w, int h) {
    Display displayMode = {1920, 1280};
    Device g_ShaderDeviceMgrDx8 = {{w,h}};
    int nAdapter = 1;
    (void)g_ShaderDeviceMgrDx8; (void)nAdapter;
${p.WEB_LIMIT}
    return displayMode;
}
int main() {
    assert(lookup(1920, 1080, false) == -1);
    assert(lookup(639, 480, true) == -1);
    assert(lookup(640, 479, true) == -1);
    assert(lookup(3841, 2160, true) == -1);
    assert(lookup(3840, 2161, true) == -1);
    assert(clamp(false).m_VideoMode.m_Width == 1920);
    assert(clamp(false).m_VideoMode.m_Height == 1280);
#ifdef __EMSCRIPTEN__
    assert(lookup(640, 480, true) == 42);
    assert(lookup(1846, 1174, true) == 42);
    assert(requested.width == 1846 && requested.height == 1174);
    assert(lookup(3840, 2160, true) == 42);
    assert(requested.width == 3840 && requested.height == 2160);
    assert(clamp(true).m_VideoMode.m_Width == 3840);
    assert(clamp(true).m_VideoMode.m_Height == 2160);
    assert(maximum(8192, 4096).m_nWidth == 3840);
    assert(maximum(8192, 4096).m_nHeight == 2160);
    assert(maximum(2048, 1024).m_nWidth == 2048);
    assert(maximum(2048, 1024).m_nHeight == 1024);
#else
    assert(lookup(3840, 2160, true) == -1);
    assert(clamp(true).m_VideoMode.m_Width == 1920);
    assert(clamp(true).m_VideoMode.m_Height == 1280);
    assert(maximum(8192,4096).m_nWidth == 1920);
    assert(maximum(8192,4096).m_nHeight == 1280);
#endif
}`;
  compile(t, code);
  compile(t, code, ['-D__EMSCRIPTEN__']);
});

test('the video stress test can finish offline without desktop RAM queries or uploads', t => {
  const data = JSON.parse(python(`
import json, runpy
d = runpy.run_path("scripts/apply-hl2-patches.py")["EDITS"]
print(json.dumps([d["engine/matsys_interface.cpp"][1][1],d["engine/matsys_interface.cpp"][2][1],
    d["engine/cbenchmark.cpp"][2][1]]))`));
  const code = `
#include <cassert>
static int writes, uploads;
#ifndef __EMSCRIPTEN__
int GetRam() { return 4; }
struct Result {
    void SetInt(const char *, int v) { assert(v == 4); ++writes; }
    void SetString(const char *, const char *) { ++writes; }
} data, *dataToUpload = &data;
struct CPU { const char *m_szProcessorID; } pi = {"cpu"};
#endif
void report() {
${data[0]}
${data[1]}
}
struct CBenchmarkResults { void Upload(); };
${data[2]}
    ++uploads;
#endif
}
int main() {
    report();
    CBenchmarkResults bench;
    bench.Upload();
#ifdef __EMSCRIPTEN__
    assert(!writes && !uploads);
#else
    assert(writes == 2 && uploads == 1);
#endif
}`;
  compile(t, code);
  compile(t, code, ['-D__EMSCRIPTEN__']);
});

test('the hardware test preserves campaign slots and commentary choices across display changes', t => {
  const data = JSON.parse(python(String.raw`
import json, runpy
p = runpy.run_path("scripts/apply-hl2-patches.py")
for unit in ('gameui/BenchmarkDialog.cpp', 'gameui/CommentaryDialog.cpp', 'engine/host_saverestore.cpp'):
    stub = '\n// other code\n'.join(before for before, _ in p['EDITS'][unit])
    result = p['patch_engine'](unit, stub)
    assert p['patch_engine'](unit, result) == result
    if unit.startswith('engine/'):
        assert result.count(p['WEB_STRESS_SAVE']) == 2
    if unit == 'gameui/BenchmarkDialog.cpp':
        assert 'MoveToCenterOfScreen' in result and 'FPS.' in result
print(json.dumps([p['WEB_STRESS_SAVE'], p['WEB_STRESS_COMMENTARY'], p['WEB_STRESS_CENTER']]))
`));
  const code = `
#include <cassert>
#include <strings.h>
#define Q_stricmp strcasecmp
struct Server {
    bool active;
    const char *map;
    bool IsActive() { return active; }
    const char *GetMapName() { assert(active); return map; }
} sv;
struct Engine {
    const char *level;
    const char *GetLevelName() { return level; }
} game, *engine = &game;
struct BaseClass {
    int changes = 0, centers = 0;
    virtual void OnScreenSizeChanged(int w, int h) {
        assert(w == 3840 && h == 2160);
        ++changes;
    }
    void MoveToCenterOfScreen() { assert(changes == 1); ++centers; }
};
struct Results : BaseClass {
    ${data[2]}
};
int save() {
    ${data[0]}
    return 1;
}
int prompts;
void ask() {
    ${data[1]}
    ++prompts;
}
int main() {
    sv = {false, nullptr};
    game.level = nullptr;
    assert(save());
    ask();
    sv = {true, "d2_lostcoast"};
    game.level = "maps/d2_lostcoast.bsp";
    assert(save());
    ask();
    sv.map = "test_hardware_custom";
    game.level = "maps/test_hardware_custom.bsp";
    assert(save());
    ask();
    assert(prompts == 3);
    sv.map = "test_HARDWARE";
    game.level = "maps/test_HARDWARE.bsp";
    ask();
    Results dialog;
    dialog.OnScreenSizeChanged(3840, 2160);
    assert(dialog.changes == 1);
#ifdef __EMSCRIPTEN__
    assert(!save() && prompts == 3 && dialog.centers == 1);
#else
    assert(save() && prompts == 4 && dialog.centers == 0);
#endif
    sv.map = "d2_lostcoast";
    assert(save());
}
`;
  compile(t, code);
  compile(t, code, ['-D__EMSCRIPTEN__']);
});

test('only dimension changes on a live, owned WebGL device may retain resources', t => {
  const resize = python('import runpy; print(runpy.run_path("scripts/apply-hl2-patches.py")["WEB_RESIZE"])');
  const code = readFileSync(new URL('./video-size.cpp', import.meta.url), 'utf8')
    .replace('// INSERT_WEB_RESIZE', resize);
  compile(t, code);
  compile(t, code, ['-D__EMSCRIPTEN__']);
  compile(t, code, ['-D__EMSCRIPTEN__', '-DDX_TO_GL_ABSTRACTION']);
});

test('font cache releases both styles for every bitmap and procedural page in the web build', t => {
  const release = python('import runpy; print(runpy.run_path("scripts/apply-hl2-patches.py")["WEB_FONT_RELEASE"])');
  const code = `
#include <cassert>
#include <vector>
namespace vgui { enum { FONT_DRAW_TYPE_COUNT = 2 }; }
struct Surface {
    std::vector<int> ids;
    void DestroyTextureID(int id) { ids.push_back(id); }
} g_MatSystemSurface;
struct Page { int textureID[2]; };
struct Pages {
    std::vector<Page> pages;
    int Count() const { return int(pages.size()); }
    const Page &operator[](int i) const { return pages.at(i); }
    // Map indices intentionally differ from contiguous vector positions.
    int FirstInorder() const { return Count() ? 3 : InvalidIndex(); }
    int InvalidIndex() const { return -1; }
    int NextInorder(int i) const { return i / 3 < Count() ? i + 3 : InvalidIndex(); }
    const Page &Element(int i) const { return pages.at(i / 3 - 1); }
} m_PageList, m_FontPages;
void clear() {
${release}
    m_PageList.pages.clear();
    m_FontPages.pages.clear();
}
int main() {
    clear();
    assert(g_MatSystemSurface.ids.empty());
    m_PageList.pages = {{{1,2}}, {{3,4}}};
    m_FontPages.pages = {{{5,6}}, {{7,8}}};
    clear();
    clear();
#ifdef __EMSCRIPTEN__
    assert((g_MatSystemSurface.ids == std::vector<int>{2,1,4,3,6,5,8,7}));
#else
    assert(g_MatSystemSurface.ids.empty());
#endif
}`;
  compile(t, code);
  compile(t, code, ['-D__EMSCRIPTEN__']);
});

test('flat brush projections take the existing hull retry without flattening narrow 3D shapes', t => {
  const hull = python('import runpy; print(runpy.run_path("scripts/apply-hl2-patches.py")["WEB_HULL"])');
  const code = `
#include <cassert>
constexpr bool IVP_FALSE = false;
static double firstTry(const double *points2, int numpoints, bool try_unjumbled = true) {
    double random_eps = 1e-12;
    (void)points2;
    (void)numpoints;
${hull}
        return 0;
    }
    return random_eps;
}
bool tryHull(const double *points, int count, bool enabled) {
    return firstTry(points, count, enabled) == 0;
}
int main() {
    double points[] = {0,0,0, 0,0,1, 0,1,0, 1,0,0};
    assert(tryHull(points,4,true));
    assert(!tryHull(points,4,false));
    assert(tryHull(points,3,true));
    for (int axis=0; axis<3; ++axis) {
        double face[12];
        for (int i=0; i<12; ++i) face[i] = i%3==axis ? -249.4534 : points[i];
#ifdef __EMSCRIPTEN__
        assert(!tryHull(face,4,true));
#else
        assert(tryHull(face,4,true));
#endif
        face[3*(3-axis)+axis] += 1e-10;
        assert(tryHull(face,4,true));
        assert(!tryHull(face,4,false));
    }
    double brush[] = { 0,0,0, 0,0,3, 0,1,0, 0,1,3, 0,2,3 };
    double ramp[]  = { 0,0,0, 1,0,0, 2,1,2, 0,1,2 };
    assert(firstTry(brush, 3) == 0);
    assert(firstTry(brush, 5, false) == 1e-12);
#ifdef __EMSCRIPTEN__
    assert(firstTry(brush, 4) == 1e-12);
    assert(firstTry(brush, 5) == 1e-10);
    assert(firstTry(ramp, 4) == 1e-12);
#else
    assert(firstTry(brush, 5) == 0);
    assert(firstTry(ramp, 4) == 0);
#endif
    brush[12] = 1e-15;
    ramp[11] += 1e-10;
    assert(firstTry(brush, 5) == 0);
    assert(firstTry(ramp, 4) == 0);
}`;
  compile(t, code);
  compile(t, code, ['-D__EMSCRIPTEN__']);
});

test('Ultra changes native cvars once and restores previous settings on exit', t => {
  const file = readFileSync(new URL('../patches/files/source_wasm_thread_bridge.cpp', import.meta.url), 'utf8');
  const body = file.slice(file.indexOf('static void ApplyUltraDetail'), file.indexOf('\n}\n}\n\nvoid SourceWasmBridge_Init()') + 2);
  assert.match(body,/ApplyPreferences/);
  compile(t,`
#include <cassert>
#include <cstdlib>
#include <cstring>
#include <map>
#include <string>
struct ConVar {
    int value = 0;
    int writes = 0;
    int GetInt() const { return value; }
    void SetValue(int v) { value = v; ++writes; }
    void SetValue(const char *s) { SetValue(atoi(s)); }
};
struct Registry {
    std::map<std::string,ConVar> vars;
    ConVar *FindVar(const char *name) {
        return !strcmp(name, "r_3dsky") ? nullptr : &vars[name];
    }
} registry, *g_pCVar = &registry;
${body}
int main() {
    auto &aniso = registry.vars["mat_forceaniso"];
    auto &motion = registry.vars["mat_motion_blur_enabled"];
    aniso.value = 4;
    motion.value = 1;
    char first[] = "Test\\nultra", second[] = "New name\\nultra";
    char normal[] = "Test\\nquality", invalid[] = "Test\\ninvalid";
    assert(ApplyPreferences(first));
    assert(aniso.value == 16 && motion.value == 0);
    assert(registry.vars["mat_picmip"].value == -1);
    assert(registry.vars["r_waterforcereflectentities"].value == 1);
    assert(ApplyPreferences(second));
    assert(aniso.writes == 1);
    assert(!ApplyPreferences(invalid));
    assert(aniso.value == 16);
    motion.SetValue(1);
    assert(ApplyPreferences(normal));
    assert(aniso.value == 4 && aniso.writes == 2);
    assert(motion.value == 1 && motion.writes == 2);
}
`);
});
