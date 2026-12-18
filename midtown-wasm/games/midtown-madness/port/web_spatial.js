// Emscripten --pre-js after web_audio.js. Only owned, registered Web Audio
// voices are routed here. No separate context, sample data or clock.
var MM1Spatial = (function () {
    'use strict';

    const voices = new Map();
    const zero = [0, 0, 0];
    const dot = (a, b) => a[0]*b[0] + a[1]*b[1] + a[2]*b[2];
    const cross = (a, b) => [
        a[1]*b[2] - a[2]*b[1], a[2]*b[0] - a[0]*b[2], a[0]*b[1] - a[1]*b[0],
    ];
    const times = (v, k) => [v[0]*k, v[1]*k, v[2]*k];
    const add = (a, b) => [a[0]+b[0], a[1]+b[1], a[2]+b[2]];
    const unit = v => times(v, 1 / Math.hypot(...v));
    const vector = i => [HEAPF32[i], HEAPF32[i+1], HEAPF32[i+2]];
    const defaults = () => ({
        position: zero, velocity: zero, forward: [0,0,1], up: [0,1,0], right: [1,0,0],
        distance: 1, rolloff: 1, doppler: 1,
    });
    let ear = defaults();

    // DirectSound faces +Z. Web Audio faces -Z and shares the same +Y up.
    function axis(node, prefix, v) {
        node[prefix + 'X'].value = v[0];
        node[prefix + 'Y'].value = v[1];
        node[prefix + 'Z'].value = -v[2];
    }
    function position(node, v) {
        if (node.positionX) axis(node, 'position', v);
        else node.setPosition(v[0], v[1], -v[2]);
    }
    function relative(v) {
        return add(add(times(ear.right, v[0]), times(ear.up, v[1])), times(ear.forward, v[2]));
    }

    // Modern Web Audio has no listener/source velocity controls. Apply the
    // radial Doppler component through the same rate clock used for seeking.
    function doppler(offset, length, velocity, headRelative) {
        if (!length || !ear.doppler || !ear.distance) return 1;
        const radial = times(offset, 1 / length);
        const speed = 343.3;
        const project = v => Math.max(-0.9*speed, Math.min(0.9*speed,
            dot(v, radial) * ear.doppler * ear.distance));
        const listenerSpeed = headRelative ? 0 : project(ear.velocity);
        return (speed + listenerSpeed) / (speed + project(velocity));
    }

    function bypass(voice) {
        if (voice.spatial) {
            voice.gain.disconnect();
            voice.spatial.disconnect();
            voice.spatial = null;
            voice.spatialMuted = false;
            voice.gain.connect(voice.pan);
        }
    }

    function update(id, voice, p) {
        if (p.mode === 2) {
            bypass(voice);
            return MM1WebAudio.setDoppler(id, 1);
        }
        const context = MM1WebAudio.context();
        if (!context) return false;
        const node = voice.spatial || context.createPanner();
        if (!voice.spatial) {
            // CTRL3D buffers are mono. The dry gain duplicates that channel
            // for stereo balance. Fold it back before equal-power panning
            // so a hard pan cannot sum two identical copies of the signal.
            node.channelCount = 1;
            node.channelCountMode = 'explicit';
            node.channelInterpretation = 'speakers';
        }
        const headRelative = p.mode === 1;
        const offset = headRelative ? relative(p.position) : add(p.position, times(ear.position, -1));
        const velocity = headRelative ? relative(p.velocity) : p.velocity;
        const direction = headRelative ? relative(p.direction) : p.direction;
        const length = Math.hypot(...offset);
        // Inverse-distance attenuation uses positions in world units. Explicitly
        // clamp the range since maxDistance can be ignored for the inverse model.
        const near = Math.max(0.0001, p.minimum);
        const far = Math.max(near, p.maximum);
        const delta = length > far ? times(offset, far / length) : offset;
        node.panningModel = 'equalpower';
        node.distanceModel = 'inverse';
        node.refDistance = near;
        node.maxDistance = far;
        node.rolloffFactor = ear.rolloff;
        node.coneInnerAngle = p.inside;
        node.coneOuterAngle = p.outside;
        node.coneOuterGain = p.outsideVolume <= -10000 ? 0 : Math.pow(10, p.outsideVolume / 2000);
        position(node, add(ear.position, delta));
        if (node.orientationX) axis(node, 'orientation', direction);
        else node.setOrientation(direction[0], direction[1], -direction[2]);
        if (!MM1WebAudio.setDoppler(id, doppler(offset, length, velocity, headRelative))) return false;
        // DX6 mutes flagged voices at the limit. Keep the source clock and
        // gain running so listener movement resumes at the current cursor.
        const muted = p.muteAtMax && length >= far;
        if (!voice.spatial) {
            // Connect after the voice gain so restarts and seeks can reuse
            // this node even though the AudioBufferSourceNode is replaced.
            if (!muted) node.connect(voice.pan);
            voice.gain.disconnect();
            try {
                voice.gain.connect(node);
                voice.spatial = node;
            } catch (err) {
                node.disconnect();
                voice.gain.connect(voice.pan);
                MM1WebAudio.setDoppler(id, 1);
                throw err;
            }
        } else if (muted !== voice.spatialMuted) {
            if (muted) node.disconnect();
            else node.connect(voice.pan);
        }
        voice.spatialMuted = muted;
        return true;
    }

    function applyListener(next) {
        const context = MM1WebAudio.context();
        if (!context || !context.listener) return false;
        const listener = context.listener;
        position(listener, next.position);
        if (listener.forwardX) {
            axis(listener, 'forward', next.forward);
            axis(listener, 'up', next.up);
        } else {
            const f = next.forward, u = next.up;
            listener.setOrientation(f[0], f[1], -f[2], u[0], u[1], -u[2]);
        }
        ear = next;
        let ok = true;
        for (const [id, state] of voices) {
            if (MM1WebAudio.voice(id) !== state.voice) voices.delete(id);
            else if (!update(id, state.voice, state.params)) ok = false;
        }
        return ok;
    }

    // Copy all values on entry. The native parameter block is transient and
    // Emscripten's heap views can change between updates.
    function source(id, ptr, muteAtMax = false) {
        try {
            const i = ptr >>> 2;
            const voice = MM1WebAudio.voice(id);
            if (!voice || !ptr || (ptr & 3) || HEAPU32[i] !== 64 || i + 16 > HEAPU32.length) return false;
            const params = {
                position: vector(i+1), velocity: vector(i+4),
                inside: HEAPU32[i+7], outside: HEAPU32[i+8], direction: vector(i+9),
                outsideVolume: HEAP32[i+12], minimum: HEAPF32[i+13], maximum: HEAPF32[i+14],
                mode: HEAPU32[i+15], muteAtMax,
            };
            if (!update(id, voice, params)) return false;
            voices.set(id, { voice, params });
            return true;
        } catch (_) { return false; }
    }

    function listener(ptr) {
        try {
            const i = ptr >>> 2;
            if (!ptr || (ptr & 3) || HEAPU32[i] !== 64 || i + 16 > HEAPU32.length) return false;
            const forward = unit(vector(i+7));
            const right = unit(cross(vector(i+10), forward));
            return applyListener({
                position: vector(i+1), velocity: vector(i+4),
                forward, right, up: cross(forward, right),
                distance: HEAPF32[i+13], rolloff: HEAPF32[i+14], doppler: HEAPF32[i+15],
            });
        } catch (_) { return false; }
    }

    function release(id) {
        try {
            if (id === 0) return applyListener(defaults());
            const state = voices.get(id);
            voices.delete(id);
            if (state && MM1WebAudio.voice(id) === state.voice) {
                bypass(state.voice);
                return MM1WebAudio.setDoppler(id, 1);
            }
            return true;
        } catch (_) { return false; }
    }

    return { source, listener, release };
})();
