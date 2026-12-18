// Only this Node process installs the recording audio graph. The module
// receives the same Web Audio and 3D pre-js files as the strict game link.
import assert from 'node:assert/strict';
import {pathToFileURL} from 'node:url';
import {createTestWindow} from './test_audio_window.mjs';

const {win, contexts} = createTestWindow();
globalThis.window = win;
try {
    const {default: instantiate} = await import(pathToFileURL(process.argv[2]));
    const wasm = await instantiate();
    assert.equal(contexts.length, 0);
    assert.equal(wasm._exerciseVoice(0), 0);
    assert.equal(contexts.length, 1);
    const output = contexts[0];
    const samples = output.buffers[0].getChannelData(0);
    assert.deepEqual(Array.from(samples.subarray(0, 5)), [-1, -0.5, 0, 0.5, 127 / 128]);
    assert.equal(output.sources[0].loop, true);
    assert.equal(output.sources[0].playbackRate.value, 2);
    output.currentTime = 0.0005;
    assert.equal(wasm._exerciseVoice(1), 0);
    const last = output.sources.at(-1);
    assert.equal(last.buffer.getChannelData(0)[0], 127 / 128);
    last.onended();
    assert.equal(wasm._exerciseVoice(2), 0);
    assert.ok(output.buffers.at(-1).getChannelData(0).every(sample => sample === 0));
    assert.equal(output.closes, 1);
    console.log('MM1 WASM RIFF, Web Audio, independent clocks, shared PCM and teardown passed');
} finally {
    delete globalThis.window;
}
