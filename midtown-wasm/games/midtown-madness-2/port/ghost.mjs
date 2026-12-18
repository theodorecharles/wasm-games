// A ghost stores motion only. Each 36-byte little-endian frame contains
// quaternion XYZW, world XYZ, steering radians and accumulated signed travel.
// The last frame can be shorter than one tick so the finish time stays exact.
const hz = 10;
const maxSeconds = 600;
const maxIndex = hz * maxSeconds;
const width = 9;
const bytesPerFrame = width * Float32Array.BYTES_PER_ELEMENT;

function validTime(t) {
  // Keep enough precision for distinct ticks, even for Unix timestamps.
  return Number.isFinite(t) && t >= 0 && t <= 2 ** 32;
}

function validMotion(x, y, z, angle, travel) {
  return [x, y, z, travel].every(n => Number.isFinite(n) && Math.abs(n) <= 1e6) &&
    Number.isFinite(angle) && Math.abs(angle) <= Math.fround(Math.PI / 2);
}

// Find the first grid instant at or after t. Compare absolute times so
// nonzero starts and fractional finish times agree during record and restore.
function ceilingIndex(start, t) {
  let low = 0, high = maxIndex;
  while (low < high) {
    const mid = (low + high) >>> 1;
    if (start + mid / hz < t) low = mid + 1;
    else high = mid;
  }
  return low;
}

function rigid(m) {
  if (!(Array.isArray(m) || ArrayBuffer.isView(m)) || m.length !== 12) return false;
  for (let i = 0; i < 12; ++i) if (!Number.isFinite(m[i])) return false;
  for (let i = 0; i < 9; i += 3) {
    for (let j = i; j < 9; j += 3) {
      const dot = m[i] * m[j] + m[i + 1] * m[j + 1] + m[i + 2] * m[j + 2];
      if (Math.abs(dot - Number(i === j)) > 1e-4) return false;
    }
  }
  const [a, b, c, d, e, f, g, h, i] = m;
  return a * (e * i - f * h) + b * (f * g - d * i) + c * (d * h - e * g) > 0;
}

function normalize(q) {
  const length = Math.hypot(q[0], q[1], q[2], q[3]);
  for (let i = 0; i < 4; ++i) q[i] /= length;
  return q;
}

// Matrix34 basis vectors are columns. Use a large quaternion component
// as the divisor, including at half-turns where the scalar vanishes.
function rotation([a, b, c, d, e, f, g, h, i]) {
  if (a + e + i > 0) return normalize([f - h, g - c, b - d, 1 + a + e + i]);
  if (a >= e && a >= i) return normalize([1 + a - e - i, b + d, c + g, f - h]);
  if (e >= i) return normalize([b + d, 1 - a + e - i, f + h, g - c]);
  return normalize([c + g, f + h, 1 - a - e + i, b - d]);
}

function interpolate(a, b, t) {
  if (t <= 0) return a;
  if (t >= 1) return b;
  const dot = a[0] * b[0] + a[1] * b[1] + a[2] * b[2] + a[3] * b[3];
  // q and -q represent the same orientation. Take the shorter arc.
  let left = 1 - t, right = t;
  if (Math.abs(dot) < 0.9995) {
    const angle = Math.acos(Math.abs(dot));
    const sine = Math.sin(angle);
    left = Math.sin(left * angle) / sine;
    right = Math.sin(right * angle) / sine;
  }
  if (dot < 0) right = -right;
  const frame = [];
  for (let i = 0; i < 4; ++i) frame.push(a[i] * left + b[i] * right);
  for (let i = 4; i < width; ++i) frame.push(a[i] + (b[i] - a[i]) * t);
  return normalize(frame);
}

function unpack([x, y, z, w, tx, ty, tz, wheelAngle, signedDistance]) {
  const s = 2 / (x * x + y * y + z * z + w * w);
  const pose = new Float32Array([
    1 - s * (y * y + z * z), s * (x * y + w * z), s * (x * z - w * y),
    s * (x * y - w * z), 1 - s * (x * x + z * z), s * (y * z + w * x),
    s * (x * z + w * y), s * (y * z - w * x), 1 - s * (x * x + y * y),
    tx, ty, tz,
  ]);
  return {pose, wheelAngle, signedDistance};
}

function pack(pose, wheelAngle, signedDistance) {
  return [...rotation(pose), pose[9], pose[10], pose[11], wheelAngle, signedDistance];
}

// Trial finishes use the same short quaternion arc as playback, but with
// the two original 120 Hz observations instead of the 10 Hz recording.
export function interpolateGhostFrame(from, to, fraction) {
  return unpack(interpolate(pack(from.pose, from.wheelAngle, from.signedDistance),
    pack(to.pose, to.wheelAngle, to.signedDistance), fraction));
}

function encode(frames) {
  const bytes = new Uint8Array(bytesPerFrame * frames.length);
  const view = new DataView(bytes.buffer);
  let offset = 0;
  for (const frame of frames) {
    for (const value of frame) {
      view.setFloat32(offset, value, true);
      offset += 4;
    }
  }
  let raw = '';
  for (let i = 0; i < bytes.length; i += 8192)
    raw += String.fromCharCode(...bytes.subarray(i, i + 8192));
  return btoa(raw);
}

function decode(blob) {
  if (!blob || typeof blob !== 'object' || Array.isArray(blob) ||
      Object.keys(blob).length !== 6 || !['version', 'hz', 'start', 'end', 'count', 'data'].every(k => Object.hasOwn(blob, k))) return null;
  const {version, start, end, count, data} = blob;
  if (version !== 1 || blob.hz !== hz || !validTime(start) || !validTime(end) ||
      end < start || end > start + maxSeconds || !Number.isSafeInteger(count) ||
      count !== ceilingIndex(start, end) + 1 || typeof data !== 'string' ||
      data.length !== count * bytesPerFrame / 3 * 4 || /[^A-Za-z0-9+/]/.test(data)) return null;
  const raw = atob(data);
  if (raw.length !== count * bytesPerFrame) return null;
  const view = new DataView(Uint8Array.from(raw, c => c.charCodeAt(0)).buffer);
  const frames = [];
  for (let i = 0; i < count; ++i) {
    const frame = Array.from({length: width}, (_, j) => view.getFloat32(i * bytesPerFrame + 4 * j, true));
    const [x, y, z, w, tx, ty, tz, angle, travel] = frame;
    if (!frame.every(Number.isFinite) || Math.abs(x*x + y*y + z*z + w*w - 1) > 1e-5 ||
        !validMotion(tx, ty, tz, angle, travel)) return null;
    frames.push(frame);
  }
  return {start, end, frames};
}

export function createGhost() {
  let start, end, frames = [];

  function record(seconds, pose, wheelAngle, signedDistance) {
    if (!validTime(seconds) || (frames.length && (seconds < end || seconds > start + maxSeconds)) ||
        !rigid(pose) || !validMotion(pose[9], pose[10], pose[11], wheelAngle, signedDistance)) return false;
    const next = pack(pose, wheelAngle, signedDistance);
    if (!frames.length) start = seconds;
    const index = ceilingIndex(start, seconds);
    // Replace the provisional endpoint as more observations arrive. Sample
    // missed grid ticks from the two observations bracketing each instant.
    const previous = frames.at(-1);
    for (let i = Math.max(0, frames.length - 1); i < index; ++i) {
      const instant = start + i / hz;
      if (instant > end) frames[i] = interpolate(previous, next, (instant - end) / (seconds - end));
    }
    frames[index] = next;
    end = seconds;
    return true;
  }

  function sample(seconds) {
    if (!frames.length || !validTime(seconds) || seconds < start || seconds > end) return null;
    const i = ceilingIndex(start, seconds);
    if (!i) return unpack(frames[0]);
    const left = start + (i - 1) / hz;
    const right = i === frames.length - 1 ? end : start + i / hz;
    return unpack(interpolate(frames[i - 1], frames[i], (seconds - left) / (right - left)));
  }

  function save() {
    if (!frames.length) return null;
    return {version: 1, hz, start, end, count: frames.length, data: encode(frames)};
  }

  function restore(blob) {
    const decoded = decode(blob);
    if (!decoded) return false;
    ({start, end, frames} = decoded);
    return true;
  }

  return Object.freeze({record, sample, save, restore});
}
