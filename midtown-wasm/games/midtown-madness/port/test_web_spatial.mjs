// Recording nodes only. Both production pre-js files run in the same VM.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import vm from 'node:vm';
import {createTestWindow} from './test_audio_window.mjs';

function xyz(node, prefix) {
    return Array.from('XYZ', axis => node[prefix + axis].value || 0);
}
function approximate(a, b) {
    assert(Math.abs(a-b) < 1e-5, a + ' should be near ' + b);
}
function legacyNode(node) {
    node.setPosition = (...v) => { node.lastPosition = v; };
    node.setOrientation = (...v) => { node.lastOrientation = v; };
    return node;
}
function fixture() {
    const ram = new ArrayBuffer(512);
    const env = {HEAPU32: new Uint32Array(ram), HEAP32: new Int32Array(ram), HEAPF32: new Float32Array(ram),
        window: createTestWindow().win};
    vm.createContext(env);
    for (const name of ['web_audio.js', 'web_spatial.js'])
        vm.runInContext(readFileSync(new URL(name, import.meta.url), 'utf8'), env, {filename: name});
    const audio = env.MM1WebAudio, spatial = env.MM1Spatial;
    assert.equal(audio.context(), null);
    assert(audio.open());
    const context = audio.context();
    const id = audio.create(new Uint8Array(8000), 1, 8, 8000);
    const voice = audio.voice(id);
    assert(id > 0);
    const i = 16;
    const ptr = i * 4;
    function source(options = {}) {
        const {position = [0,0,5], velocity = [0,0,0], direction = [0,0,1],
            mode = 0, minimum = 2, maximum = 20, volume = -2000, muteAtMax = false} = options;
        env.HEAPU32[i] = 64;
        env.HEAPF32.set([...position, ...velocity], i+1);
        env.HEAPU32.set([60, 140], i+7);
        env.HEAPF32.set(direction, i+9);
        env.HEAP32[i+12] = volume;
        env.HEAPF32.set([minimum, maximum], i+13);
        env.HEAPU32[i+15] = mode;
        return spatial.source(id, ptr, muteAtMax);
    }
    function listener(options = {}) {
        const {position = [0,0,0], velocity = [0,0,0], forward = [0,0,1], up = [0,1,0],
            distance = 1, rolloff = 1, doppler = 1} = options;
        env.HEAPU32[i] = 64;
        env.HEAPF32.set([...position, ...velocity, ...forward, ...up, distance, rolloff, doppler], i+1);
        return spatial.listener(ptr);
    }
    return {env, audio, spatial, context, id, voice, source, listener};
}

test('inverse panning, cones, distance limits, graph reuse and bypass', () => {
    const {audio, spatial, context, id, voice, source, listener} = fixture();
    assert(listener({position: [1,2,3], rolloff: 2}));
    assert(source({position: [1,2,33], direction: [1,2,3]}));
    const node = voice.spatial;
    assert.equal(voice.gain.outputs[0].target, node);
    assert.equal(node.outputs[0].target, voice.pan);
    assert.equal(node.panningModel, 'equalpower');
    assert.equal(node.distanceModel, 'inverse');
    assert.equal(node.rolloffFactor, 2);
    assert.equal(node.refDistance, 2);
    assert.equal(node.maxDistance, 20);
    assert.equal(node.coneInnerAngle, 60);
    assert.equal(node.coneOuterAngle, 140);
    approximate(node.coneOuterGain, 0.1);
    assert.deepEqual(xyz(node, 'orientation'), [1,2,-3]);
    assert.deepEqual(xyz(node, 'position'), [1,2,-23]);
    assert.deepEqual(xyz(context.listener, 'position'), [1,2,-3]);
    assert(source({position: [4,5,6], volume: -10000}));
    assert.equal(voice.spatial, node);
    assert.equal(node.coneOuterGain, 0);
    assert.deepEqual(xyz(node, 'position'), [4,5,-6]);
    assert(source({mode: 2}));
    assert.equal(voice.spatial, null);
    assert.equal(voice.gain.outputs[0].target, voice.pan);
    assert.equal(node.outputs.length, 0);
    assert(source());
    assert.notEqual(voice.spatial, node);
    assert(spatial.release(id));
    assert(spatial.release(id));
    assert.equal(voice.gain.outputs.length, 1);
    assert.equal(voice.gain.outputs[0].target, voice.pan);
    audio.close();
});

test('head-relative rotation, moving listener, transient WASM heap and teardown', () => {
    const {audio, spatial, context, env, id, voice, source, listener} = fixture();
    assert(source({position: [2,3,4], mode: 1}));
    const node = voice.spatial;
    const grown = new ArrayBuffer(1024);
    env.HEAPU32 = new Uint32Array(grown);
    env.HEAP32 = new Int32Array(grown);
    env.HEAPF32 = new Float32Array(grown);
    assert(listener({position: [10,8,6], forward: [3,0,0], up: [1,2,0], velocity: [40,0,0]}));
    assert.deepEqual(xyz(node, 'position'), [14,11,-4]);
    assert.deepEqual(xyz(node, 'orientation'), [1,0,0]);
    assert.deepEqual(xyz(context.listener, 'forward'), [1,0,0]);
    assert.deepEqual(xyz(context.listener, 'up'), [0,1,0]);
    assert.equal(voice.doppler, 1);
    assert(spatial.release(0));
    assert.deepEqual(xyz(node, 'position'), [2,3,-4]);
    assert(audio.release(id));
    assert.equal(node.outputs.length, 0);
    assert(listener());
    assert(spatial.release(id));
    assert(!source());
    audio.close();
});

test('radial Doppler preserves the engine playback rate and seek position', () => {
    const {audio, context, id, voice, source, listener} = fixture();
    assert(audio.setFrequency(id, 4000));
    assert(audio.play(id, true));
    context.currentTime = 0.25;
    assert.equal(audio.cursor(id), 1000);
    assert(source({velocity: [0,0,-20]}));
    approximate(voice.source.playbackRate.value, 0.5 * 343.3 / 323.3);
    assert.equal(audio.cursor(id), 1000);
    assert(listener({velocity: [0,0,10], doppler: 2}));
    approximate(voice.source.playbackRate.value, 0.5 * 363.3 / 303.3);
    const node = voice.spatial;
    assert(audio.seek(id, 400));
    assert.equal(audio.cursor(id), 400);
    assert.equal(voice.spatial, node);
    approximate(voice.source.playbackRate.value, 0.5 * 363.3 / 303.3);
    assert(listener({doppler: 0}));
    assert.equal(voice.source.playbackRate.value, 0.5);
    assert(listener());
    assert(source({velocity: [0,0,-1000]}));
    assert(Number.isFinite(voice.doppler) && voice.doppler > 1);
    assert(source({mode: 2}));
    assert.equal(voice.source.playbackRate.value, 0.5);
    audio.close();
});

test('missing or failed panner, bad heap offsets and legacy Web Audio setters', () => {
    const {audio, context, spatial, id, voice, source, listener} = fixture();
    assert(!spatial.source(id, 0) && !spatial.source(id, 7) && !spatial.listener(508));
    context.createPanner = () => { throw new Error('unsupported'); };
    assert(!source());
    assert.equal(voice.gain.outputs[0].target, voice.pan);
    context.listener = legacyNode(context.createGain());
    context.createPanner = () => legacyNode(context.createGain());
    assert(listener({position: [1,2,3]}));
    assert(source({position: [3,5,7]}));
    assert.deepEqual(context.listener.lastPosition, [1,2,-3]);
    assert.deepEqual(voice.spatial.lastPosition, [3,5,-7]);
    assert.deepEqual(voice.spatial.lastOrientation, [0,0,-1]);
    audio.close();
    assert(!source() && !listener());
    assert(spatial.release(id));
});

test('distance mute gates the panner without restarting the source or altering user gain', () => {
    const {audio, context, id, voice, source, listener} = fixture();
    assert(audio.setVolume(id, -2000));
    assert(audio.play(id, true));
    assert(source({position: [0,0,20], muteAtMax: true}));
    const panner = voice.spatial;
    const playing = voice.source;
    assert.equal(panner.outputs.length, 0);
    assert.equal(voice.gain.outputs[0].target, panner);
    assert(listener({position: [0,0,-2]}));
    assert.equal(panner.outputs.length, 0);
    assert(audio.setVolume(id, -400));
    context.currentTime = 0.125;
    assert.equal(audio.cursor(id), 1000);
    assert(listener({position: [0,0,1]}));
    assert(listener({position: [0,0,2]}));
    assert.equal(panner.outputs.length, 1);
    assert.equal(panner.outputs[0].target, voice.pan);
    assert.equal(voice.source, playing);
    assert.equal(playing.stops, 0);
    approximate(voice.gain.gain.value, Math.pow(10, -0.2));
    assert(source({position: [0,0,21], mode: 1, muteAtMax: true}));
    assert.equal(panner.outputs.length, 0);
    assert(source({mode: 2, muteAtMax: true}));
    assert.equal(voice.gain.outputs[0].target, voice.pan);
    assert(source({position: [0,0,40]}));
    assert.equal(voice.spatial.outputs[0].target, voice.pan);
    audio.close();
});
