// Deterministic recording nodes for offline JS and WASM audio tests.
import assert from 'node:assert/strict';

class Events {
  listeners = new Map();
  addEventListener(name, callback) {
    if (!this.listeners.has(name)) this.listeners.set(name, new Set());
    this.listeners.get(name).add(callback);
  }
  removeEventListener(name, callback) { this.listeners.get(name)?.delete(callback); }
  emit(type, isTrusted = true) {
    for (const callback of [...(this.listeners.get(type) ?? [])]) callback({type, isTrusted});
  }
  count(type) { return this.listeners.get(type)?.size ?? 0; }
}

class Node {
  outputs = [];
  connect(target, from = 0, to = 0) { this.outputs.push({target, from, to}); return target; }
  disconnect() { this.outputs.length = 0; }
}

function coordinates(...prefixes) {
  const node = new Node();
  for (const prefix of prefixes)
    for (const axis of 'XYZ')
      node[prefix + axis] = new Param(0);
  return node;
}

class Param {
  constructor(value) { this.value = value; }
}

class Source extends Node {
  playbackRate = new Param(1);
  starts = [];
  stops = 0;
  start(time, offset) {
    if (this.fail) throw new Error('could not schedule');
    assert.equal(this.starts.length, 0, 'AudioBufferSourceNode is single-use');
    this.starts.push({time, offset});
  }
  stop() { ++this.stops; }
}

export function createTestWindow(options = {}) {
  const contexts = [];
  const win = new Events();
  class Context extends Events {
    state = options.state ?? 'running';
    currentTime = 0;
    destination = new Node();
    listener = coordinates('position', 'forward', 'up');
    createPanner() {
      return Object.assign(coordinates('position', 'orientation'), {
        channelCount: 2, channelCountMode: 'clamped-max', channelInterpretation: 'speakers',
      });
    }
    resumes = 0;
    closes = 0;
    sources = [];
    buffers = [];
    constructor() {
      super();
      contexts.push(this);
    }
    createGain() { return Object.assign(new Node(), {gain: new Param(1)}); }
    createChannelSplitter(count) { assert.equal(count, 2); return new Node(); }
    createChannelMerger(count) { assert.equal(count, 2); return new Node(); }
    createBufferSource() {
      const source = new Source();
      this.sources.push(source);
      source.fail = options.rejectSource === this.sources.length;
      return source;
    }
    createBuffer(count, length, sampleRate) {
      if (options.noBuffer) throw new Error("buffer allocation failed");
      const samples = Array.from({length: count}, () => new Float32Array(length));
      const buffer = {numberOfChannels: count, length, sampleRate, duration: length / sampleRate,
        getChannelData: index => samples[index]};
      this.buffers.push(buffer);
      return buffer;
    }
    change(state) { this.state = state; this.emit('statechange'); }
    async resume() {
      ++this.resumes;
      if (options.blocked) throw new Error('gesture required');
      this.change('running');
    }
    async close() { ++this.closes; this.change('closed'); }
  }
  if (!options.unavailable) win.AudioContext = Context;
  return {win, contexts};
}
