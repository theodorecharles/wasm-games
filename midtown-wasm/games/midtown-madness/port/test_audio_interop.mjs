// Offline contract for the actual WASM buffer, listener, and source interfaces.
import assert from 'node:assert/strict';
import {pathToFileURL} from 'node:url';
import {createTestWindow} from './test_audio_window.mjs';

function target(node) {
    assert.equal(node.outputs.length, 1);
    return node.outputs[0].target;
}
function xyz(node, prefix) {
    return Array.from('XYZ', axis => node[prefix + axis].value || 0);
}
function near(actual, expected) {
    assert(Math.abs(actual - expected) < 1e-5, `${actual} should be near ${expected}`);
}

const {win, contexts} = createTestWindow();
globalThis.window = win;
try {
    const {default: instantiate} = await import(pathToFileURL(process.argv[2]));
    const wasm = await instantiate();
    const step = phase => assert.equal(wasm._exerciseInterop(phase), 0, `WASM audio phase ${phase}`);
    assert.equal(contexts.length, 0);
    step(0);
    assert.equal(contexts.length, 1);
    const ctx = contexts[0];
    const original = ctx.sources[0];
    const gain = target(original);
    const panner = target(gain);
    const splitter = target(panner);
    near(gain.gain.value, 0.1);
    assert.deepEqual(xyz(ctx.listener, 'position'), [0, 0, 0]);
    assert.deepEqual(xyz(panner, 'position'), [0, 0, 0]);
    assert.equal(original.playbackRate.value, 2);
    assert.equal(original.buffer.getChannelData(0)[0], -1);
    assert.equal(original.buffer.getChannelData(0)[1], 32767 / 32768);

    ctx.currentTime = 0.0005;
    step(1);
    const duplicate = ctx.sources[1];
    const secondGain = target(duplicate);
    const secondPanner = target(secondGain);
    assert.notEqual(gain, secondGain);
    assert.notEqual(panner, secondPanner);
    assert.equal(original.buffer, duplicate.buffer);
    near(duplicate.starts[0].offset, 8 / 8000);
    assert.deepEqual(xyz(ctx.listener, 'position'), [10, 2, -3]);
    assert.deepEqual(xyz(ctx.listener, 'forward'), [1, 0, 0]);
    assert.deepEqual(xyz(panner, 'position'), [18, 2, -3]);
    assert.deepEqual(xyz(secondPanner, 'position'), [14, 3, -1]);
    assert.equal(panner.coneInnerAngle, 60);
    assert.equal(panner.coneOuterAngle, 120);
    near(panner.coneOuterGain, 0.1);
    near(original.playbackRate.value, 2 * 343.3 / 333.3);
    assert.equal(duplicate.playbackRate.value, 1);

    ctx.currentTime = 0.001;
    step(2);
    assert.equal(ctx.sources.length, 4);
    const [, , first, second] = ctx.sources;
    assert.equal(original.stops, 1);
    assert.equal(duplicate.stops, 1);
    assert.equal(first.buffer, second.buffer);
    assert.notEqual(first.buffer, original.buffer);
    assert.equal(first.buffer.getChannelData(0)[0], 0.5);
    assert.equal(target(first), gain);
    assert.equal(target(second), secondGain);
    assert.equal(target(gain), panner);
    assert.equal(target(secondGain), secondPanner);
    near(first.starts[0].offset, (8 + 8 * 343.3 / 333.3) / 8000);
    near(second.starts[0].offset, 12 / 8000);
    assert.equal(first.loop, true);
    assert.equal(second.loop, false);

    step(3);
    assert.equal(target(gain), splitter);
    assert.equal(panner.outputs.length, 0);
    assert.equal(first.playbackRate.value, 2);
    assert.deepEqual(xyz(secondPanner, 'position'), [15, 3, -1]);
    step(4);
    const activePanner = target(gain);
    assert.notEqual(activePanner, panner);
    assert.equal(activePanner.outputs.length, 0, 'DSBCAPS_MUTE3DATMAXDISTANCE at exact boundary');
    assert.equal(first.stops, 0);
    step(5);
    assert.equal(target(activePanner), splitter);
    assert.equal(target(secondGain), secondPanner);
    assert.equal(first.stops, 0);
    near(gain.gain.value, 0.1);
    step(6);
    assert.equal(ctx.closes, 1);
    for (const node of [first, second, gain, secondGain, activePanner, secondPanner])
        assert.equal(node.outputs.length, 0);
    console.log('MM1 WASM 3D dispatch, deferred positions, duplicate playback and distance mute passed');
} finally {
    delete globalThis.window;
}
