import test from 'node:test';
import assert from 'node:assert/strict';
import { createHud, formatSeconds } from './hud.mjs';

function fixture() {
  const nodes = [];
  let writes = 0;
  const document = {createElement() {
    let value = '';
    const dirty = () => ++writes;
    const element = {ownerDocument: document, children: [], attrs: {},
      style: new Proxy({}, {set(o, k, v) { dirty(); o[k] = v; return true; }}),
      append(child) { this.children.push(child); },
      replaceChildren() { this.children.length = 0; },
      setAttribute(name, v) { dirty(); this.attrs[name] = v; },
      get textContent() { return value; },
      set textContent(text) { dirty(); value = text; },
    };
    nodes.push(element);
    return element;
  }};
  const host = document.createElement();
  const hud = createHud(host);
  const get = name => nodes.find(node => node.className === 'run-' + name);
  const field = name => get(name).children.slice(0, 3).map(el => el.textContent);
  return {host, hud, get, field, nodes, writes: () => writes};
}

const pose = new Float32Array([1, 0, 0, 0, 1, 0, 0, 0, 1, 20, 3, 40]);
const state = {speed: 12.5, reverse: false, pose};
const course = {
  elapsed: 63.456, lap: 2, laps: 3, lapTime: 22.125, lapTimes: [41.331],
  passed: 3, total: 6, splits: [21, 41.331, 58.75],
  target: {x: 20, y: 3, z: -60}, finished: false,
};
const best = {elapsed: 130, splits: [21, 42, 59.125, 79, 101, 130]};

test('uses supplied clocks, lap counts, passed gates and signed drive speed without modifying the snapshot', () => {
  const {host, hud, get, field} = fixture();
  const input = {course, state, best};
  const original = structuredClone(input);
  assert.equal(host.hidden, true);
  hud.draw(input);
  assert.equal(host.hidden, false);
  assert.deepEqual(input, original);
  assert.deepEqual(field('clock'), ['Run time', '1:03.456', 'Best 2:10.000']);
  assert.deepEqual(field('lap'), ['Lap 2 / 3', '0:22.125', '3/6 gates']);
  assert.deepEqual(field('speed'), ['D · Drive', '45', 'km/h']);
  assert.equal(get('progress').style.width, '50%');
  assert.equal(get('track').attrs['aria-valuemax'], '6');
  assert.equal(get('track').attrs['aria-valuenow'], '3');
  assert.equal(get('status').attrs.role, 'status');
  hud.draw({course, state:{...state, speed:-8, reverse:true}});
  assert.deepEqual(field('speed'), ['R · Reverse', '29', 'km/h']);
  hud.draw({course, state:{...state, speed:0, reverse:true}});
  assert.deepEqual(field('speed'), ['R · Reverse', '0', 'km/h']);
});

test('guidance is horizontal and relative to the actual Matrix34 facing, even in reverse', () => {
  const {get, field, hud} = fixture();
  for (const [x, z, direction, angle] of [
    [20, -60, 'Ahead', 0], [120, -60, 'Ahead right', 45], [120, 40, 'Right', 90],
    [120, 140, 'Behind right', 135], [20, 140, 'Behind', 180],
    [-80, 140, 'Behind left', -135], [-80, 40, 'Left', -90], [-80, -60, 'Ahead left', -45],
  ]) {
    hud.draw({course:{...course, target:{x, y:543, z}}, state:{...state, reverse:true}});
    assert.equal(field('nav')[2], direction);
    assert.equal(get('needle').style.transform, 'rotate(' + angle + 'deg)');
    assert.equal(get('needle').hidden, false);
  }
  const east = new Float32Array([0, 0, 1, 0, 1, 0, -1, 0, 0, 20, 3, 40]);
  hud.draw({course, state:{...state, pose:east}});
  assert.deepEqual(field('nav'), ['Gate 4', '100 m', 'Left']);
  hud.draw({course:{...course, target:{x:20, z:-1210}, passed:5}, state});
  assert.deepEqual(field('nav'), ['Finish gate', '1.25 km', 'Ahead']);
  hud.draw({course:{...course, target:{x:20, z:40}}, state});
  assert.equal(get('needle').hidden, true);
  assert.equal(field('nav')[1], '0 m');
  hud.draw({course:{...course, target:null}, state});
  assert.deepEqual(field('nav'), ['Gate 4', '—', 'No target']);
});

test('deadline clock counts down after the start cue and exposes a distinct timeout',()=>{
  const {hud,field,get}=fixture();
  hud.draw({course,state,remaining:17.625,countdown:2.1});
  assert.equal(field('clock')[0],'Start in');
  hud.draw({course,state,remaining:17.625});
  assert.deepEqual(field('clock').slice(0,2),['Time left','0:17.625']);
  hud.draw({course,state,remaining:0,expired:true});
  assert.deepEqual(field('clock').slice(0,2),['Time up','0:00.000']);
  assert.match(get('status').textContent,/Time up/);
});

test('split compares the matching cumulative gate only, handles ties and omits unavailable comparisons', () => {
  const {hud, field, get} = fixture();
  hud.draw({course, state, best});
  assert.deepEqual(field('gap'), ['Split', '−0.375 s', 'Ahead of best']);
  assert.equal(get('gap').attrs['data-gap'], 'ahead');
  hud.draw({course, state, best:{...best, splits:[20, 41, 55]}});
  assert.deepEqual(field('gap'), ['Split', '+3.750 s', 'Behind best']);
  hud.draw({course, state, best:{...best, splits:[20, 41, 58.7501]}});
  assert.deepEqual(field('gap'), ['Split', '0.000 s', 'Even with best']);
  hud.draw({course, state, best:{...best, splits:[20, 41]}});
  assert.deepEqual(field('gap'), ['Split', '—', 'No prior split']);
  hud.draw({course, state, best:null});
  assert.deepEqual(field('gap'), ['Split', '—', 'No best yet']);
});

test('finish replaces guidance with results and compares elapsed time against the previous full run', () => {
  const {get, field, hud} = fixture();
  const done = {...course, finished:true, target:null, passed:6, elapsed:129.75, lap:3,
    lapTime:0, lapTimes:[41, 45, 43.75]};
  hud.draw({course:done, state, best, paused:true, countdown:3, record:{improved:true, previous:130}});
  assert.deepEqual(field('clock'), ['New best', '2:09.750', 'Best 2:09.750']);
  assert.equal(field('lap')[1], '0:43.750');
  assert.deepEqual(field('nav'), ['Fastest lap', '0:41.000', 'Lap 1']);
  assert.deepEqual(field('gap'), ['Final gap', '−0.250 s', 'vs prior best']);
  assert.equal(get('needle').hidden, true);
  assert.equal(get('progress').style.width, '100%');
  assert.match(get('status').textContent, /New best in 2:09.750/);
  hud.draw({course:done, state, best:null});
  assert.equal(field('clock')[0], 'Finished');
});

const london = {elapsed:13.32435778811, finished:true, lap:1, laps:1, passed:4, total:4,
  splits:[3.07027382656, 6.84699536777, 10.53156587610, 13.32435778811]};

test('a half millisecond rounds the same way in the menu, status and clock', () => {
  const {field, hud} = fixture();
  const elapsed = 1.2345;
  hud.draw({course:{...london, elapsed}, state, best:null, record:{improved:true, previous:null}});
  assert.equal(formatSeconds(elapsed), '1.235 s');
  assert.deepEqual(field('clock'), ['New best', '0:01.235', 'Best 0:01.235']);
});

test('first London finish waits for confirmation before replacing the empty record', () => {
  const {get, field, hud} = fixture();
  const run = {course:london, state, best:null};
  hud.draw(run);
  assert.equal(field('clock')[0], 'Finished');
  assert.equal(field('gap')[2], 'Checking best');
  hud.draw({...run, record:{improved:true, previous:null}});
  assert.deepEqual(field('clock'), ['New best', '0:13.324', 'Best 0:13.324']);
  assert.deepEqual(field('gap'), ['Final gap', '—', 'First finish']);
  assert.match(get('status').textContent, /New best in 0:13.324. First finish/);
  assert.doesNotMatch(get('status').textContent, /No best|—/);
  hud.draw({...run, record:null});
  assert.deepEqual(field('clock'), ['Finished', '0:13.324', 'Best —']);
  assert.equal(field('gap')[2], 'Not saved');
  assert.doesNotMatch(get('status').textContent, /New best/);
});

test('the committed prior time overrides stale references, even for a sub-millisecond win', () => {
  const {field, hud} = fixture();
  function show(improved, previous) {
    hud.draw({course:london, state, best, record:{improved, previous}});
  }
  show(false, 12);
  assert.deepEqual(field('clock'), ['Finished', '0:13.324', 'Best 0:12.000']);
  assert.deepEqual(field('gap'), ['Final gap', '+1.324 s', 'Behind best']);
  show(false, london.elapsed);
  assert.equal(field('gap')[2], 'Even with best');
  show(true, 13.3244);
  assert.deepEqual(field('gap'), ['Final gap', '<1 ms', 'vs prior best']);
  assert.equal(field('clock')[0], 'New best');
});

test('ghost replay shows elapsed time and recorded sectors without a warning or a comparison to itself', () => {
  const {field, get, hud} = fixture();
  function show(passed, elapsed) {
    hud.draw({course:{...london, finished:passed===4, passed, elapsed, splits:london.splits.slice(0,passed)},
      state, best:london, replay:true, remaining:18-elapsed});
  }
  show(0, 2);
  assert.deepEqual(field('clock'), ['Replay', '0:02.000', 'Best 0:13.324']);
  assert.deepEqual(field('gap'), ['Last sector', '—', 'First gate']);
  show(1, 4);
  assert.deepEqual(field('gap'), ['Last sector', '0:03.070', 'Gate 1']);
  show(2, 9);
  assert.equal(get('strip').attrs['data-mode'], 'racing');
  assert.deepEqual(field('gap'), ['Last sector', '0:03.777', 'Gate 2']);
  assert.match(get('status').textContent, /Replay.*Gate 2 sector 0:03.777/);
  show(4, london.elapsed);
  assert.deepEqual(field('clock'), ['Replay', '0:13.324', 'Best 0:13.324']);
  assert.deepEqual(field('gap'), ['Last sector', '0:02.793', 'Gate 4']);
  assert.match(get('status').textContent, /Replay complete in 0:13.324/);
  assert.doesNotMatch(get('status').textContent, /New best|Even with best/);
});

test('terrain stop explains the next shift and clears the message on movement or pause', () => {
  const {hud,get} = fixture();
  const stopped = {...state, speed:0, reason:'Insufficient indexed ground'};
  const hint = get('recovery');
  hud.draw({course, state:stopped});
  assert.equal(hint.hidden,false);
  assert.match(hint.textContent,/Press R for reverse/);
  assert(get('status').textContent.includes(hint.textContent));
  hud.draw({course, state:{...stopped, reverse:true, reason:'Boundary footprint'}});
  assert.match(hint.textContent,/Reverse selected/);
  for (const extra of [{paused:true},{expired:true},{countdown:2},{replay:true},
      {state:{...stopped, speed:-1}},{state:{...stopped, reason:''}}]) {
    hud.draw({course,state:stopped,...extra});
    assert.equal(hint.hidden,true);
    assert.equal(hint.textContent,'');
  }
  hud.draw({course,state:stopped});
  hud.clear();
  assert.equal(hint.hidden,true);
});

test('ten-second alert respects pause, start, expiry and finish without announcing each tick', () => {
  const {hud, get} = fixture();
  function mode(remaining, extra = {}) {
    hud.draw({course, state, remaining, ...extra});
    return get('strip').attrs['data-mode'];
  }
  assert.equal(mode(10 + 1/120), 'racing');
  assert.equal(mode(10), 'warning');
  const message = get('status').textContent;
  assert.match(message, /Final ten seconds/);
  assert.equal(mode(9), 'warning');
  assert.equal(get('status').textContent, message);
  assert.equal(mode(9, {paused:true}), 'paused');
  assert.equal(mode(9, {countdown:1}), 'ready');
  assert.equal(mode(1/120), 'warning');
  assert.equal(mode(0, {expired:true}), 'expired');
  assert.equal(mode(1, {course:{...course,finished:true}}), 'finished');
  assert.equal(mode(null), 'racing');
});

test('one-lap runs show remaining gates without repeating the run clock', () => {
  const {get, hud, field} = fixture();
  const run = {...course, lap:1, laps:1, lapTimes:[], passed:1, total:5, splits:[21]};
  hud.draw({course:run, state, best});
  assert.deepEqual(field('lap'), ['Gates', '1 / 5', '4 left']);
  hud.draw({course:{...run, passed:5, finished:true, target:null}, state, best});
  assert.equal(get('needle').hidden, true);
  assert.deepEqual(field('nav'), ['Finish', 'Complete', 'All gates']);
  hud.draw({course:run, state, best});
  assert.equal(get('needle').hidden, false);
  assert.deepEqual(field('nav'), ['Gate 2', '100 m', 'Ahead']);
});

test('countdown and pause use host state, clear hides stale alerts and identical draws reuse nodes', () => {
  const {get, field, host, hud, nodes, writes} = fixture();
  const length = nodes.length;
  const start = {...course, passed:0, splits:[], elapsed:0, lapTime:0, lap:1};
  hud.draw({course:start, state, best, countdown:2.01});
  assert.equal(field('clock')[1], '3');
  assert.equal(get('progress').style.width, '0%');
  hud.draw({course:start, state, best, countdown:0});
  assert.equal(get('status').textContent, 'Go');
  hud.draw({course:start, state, best, countdown:2.01, paused:true});
  assert.equal(field('clock')[0], 'Paused');
  hud.draw({course, state, best});
  const saved = writes();
  const message = get('status').textContent;
  hud.draw({course, state, best});
  assert.equal(writes(), saved);
  hud.draw({course:{...course, elapsed:119.9996}, state, best});
  assert.equal(field('clock')[1], '2:00.000');
  assert.equal(get('status').textContent, message);
  hud.clear();
  assert.equal(host.hidden, true);
  assert.equal(get('status').textContent, '');
  hud.draw({course:start, state, best});
  assert.equal(host.hidden, false);
  assert.equal(nodes.length, length);
});

test('start cue survives a skipped zero while the running clock advances beneath it', () => {
  const {hud, get, field, writes} = fixture();
  const cue = get('cue');
  assert.equal(cue.hidden, true);
  assert.equal(cue.attrs['aria-hidden'], 'true');
  const draw = (countdown, elapsed = 0) => hud.draw({
    state, course: {...course, elapsed, passed:0, splits:[]}, countdown,
  });
  for (const [delay, expected] of [[3, '3'], [2.01, '3'], [2, '2'], [1, '1'], [1/120, '1']]) {
    draw(delay);
    assert.equal(cue.hidden, false);
    assert.equal(cue.textContent, expected);
    assert.equal(get('status').textContent, 'Start in ' + expected);
    assert.equal(cue.attrs['data-phase'], 'count');
  }
  draw(null, 0.025);
  assert.equal(cue.textContent, 'GO');
  assert.equal(cue.attrs['data-phase'], 'go');
  assert.equal(get('status').textContent, 'Go');
  assert.equal(field('clock')[1], '0:00.025');
  const previous = writes();
  draw(null, 0.025);
  assert.equal(writes(), previous);
  draw(null, 0.799);
  assert.equal(cue.textContent, 'GO');
  draw(null, 0.8);
  assert.equal(cue.hidden, true);
  assert.equal(cue.textContent, '');
  draw(null, 0.05);
  assert.equal(cue.hidden, true);
});

test('explicit zero, restart, skipped start window and resume respect the observed delay', () => {
  const {hud, get} = fixture();
  const cue = get('cue');
  const draw = (countdown, elapsed = 0) => hud.draw({state, course:{...course, elapsed}, countdown});
  draw(null, 0.1);
  assert.equal(cue.hidden, true);
  draw(0);
  assert.equal(cue.hidden, true);
  draw(1);
  draw(0);
  assert.equal(cue.textContent, 'GO');
  draw(null, 0.72);
  assert.equal(cue.textContent, 'GO');
  draw(3);
  assert.equal(cue.textContent, '3');
  draw(null, 0.95);
  assert.equal(cue.hidden, true);
});

test('pause, expiry, finish, replay and exit clear the cue and disarm stale starts', () => {
  for (const stop of [{paused:true}, {expired:true, remaining:0}, {replay:true},
    {course:{...course, elapsed:0.2, finished:true}}, {state:null}, null]) {
    for (const duringGo of [false, true]) {
      const {hud, get} = fixture();
      const input = {state, course:{...course, elapsed:0.1}};
      hud.draw({...input, countdown:1});
      if (duringGo) hud.draw(input);
      assert.equal(get('cue').hidden, false);
      if (stop) hud.draw({...input, countdown:duringGo ? null : 1, ...stop});
      else hud.clear();
      assert.equal(get('cue').hidden, true);
      assert.equal(get('cue').textContent, '');
      hud.draw(input);
      assert.equal(get('cue').hidden, true);
      assert.notEqual(get('status').textContent, 'Go');
    }
  }
});
