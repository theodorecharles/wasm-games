// Geometry inspection only. The supplied Matrix34 maps local -Z forward.
// The caller owns the canvas, drawing cadence and choice of pose.
import {buildMedians} from './medians.mjs';

const vertex = `#version 300 es
layout(location = 0) in vec3 position;
layout(location = 1) in vec3 normal;
layout(location = 2) in vec3 texcoord;
#ifdef CITY_FACADES
uniform highp int facadeMode;
#ifdef CITY_TEXTURES
flat out highp float tile;
#endif
#endif
out highp vec2 uv;
uniform mat4 clip;
uniform mat4 model;
uniform mat4 footprint;
out highp vec3 ground;
uniform vec3 tint;
out vec3 color;
void main() {
  gl_Position = clip * model * vec4(position, 1.0);
#ifdef CITY_TEXTURES
  if (facadeMode == 4) {
    // Rotate with the view, ignoring camera translation and clip distance.
    gl_Position = clip * vec4(position, 0.0);
    gl_Position.z = 0.0;
  }
#endif
  uv = texcoord.xy;
#ifdef CITY_TEXTURES
  tile = texcoord.z;
#endif
  ground = (footprint * vec4(position, 1.0)).xyz;
  // Streets have no normals. Vehicle parts have unit normals.
  vec3 n = mat3(model) * normal;
  float light = dot(n, n) < 0.5 ? 1.0 : 0.62 + 0.38 * dot(n, vec3(0.36, 0.8, 0.48));
#ifdef CITY_FACADES
  if (facadeMode == 1 || facadeMode == 2) {
    // Both sides are visible. Use the same light on reversed boundary pairs.
    light = 0.69 + 0.31 * abs(dot(n.xz, vec2(0.6, 0.8)));
  }
#endif
  color = tint * light;
}`;
const fragment = `#version 300 es
precision mediump float;
in vec3 color;
in highp vec3 ground;
in highp vec2 uv;
#ifdef CITY_FACADES
#ifdef CITY_TEXTURES
flat in highp float tile;
uniform highp sampler2DArray walls;
#endif
uniform highp int facadeMode;
uniform vec3 haze;
#endif
#ifdef VEHICLE_PAINT
uniform sampler2D paint;
uniform bool painted;
#endif
uniform float opacity;
out vec4 pixel;
void main() {
  // Fade contact shading at the vehicle's sides and on other road decks.
  vec3 edge = max(abs(ground) - vec3(0.55, 0.0, 0.55), vec3(0.0));
  float light = mix(0.46, 1.0, smoothstep(0.12, 0.68, length(edge)));
  pixel = vec4(color * light, opacity);
#ifdef CITY_FACADES
  if (facadeMode != 0) {
#ifdef CITY_TEXTURES
    if (facadeMode >= 2) {
      vec4 sampleColor = texture(walls, vec3(uv, tile));
      if (facadeMode == 2 && sampleColor.a < 0.5) discard;
      pixel.rgb = facadeMode == 4 ? sampleColor.rgb : pixel.rgb * sampleColor.rgb;
    }
#endif
    // Haze reduces high-frequency detail on distant surfaces.
    if (facadeMode != 4) pixel.rgb = mix(pixel.rgb, haze,
      0.72 * smoothstep(75.0, 420.0, 1.0 / gl_FragCoord.w));
  }
#endif
#ifdef VEHICLE_PAINT
  if (painted) {
    pixel *= texture(paint, uv);
    if (pixel.a == 0.0) discard;
  }
#endif
}`;

const colors = {
  roof: [0.34, 0.39, 0.45], ghost: [0.28, 0.94, 1], ghostWheel: [0.17, 0.71, 0.94],
  checkpoint: [0.83, 1, 0.24], outline: [0.06, 0.19, 0.14],
  ground: [0.16, 0.26, 0.24], sidewalk: [0.32, 0.40, 0.48], road: [0.55, 0.63, 0.70],
  intersection: [0.59, 0.68, 0.75], crosswalk: [0.87, 0.91, 0.94], median: [0.36, 0.49, 0.36],
  boundary: [0.49, 0.91, 0.88], body: [1, 0.65, 0.25], wheel: [0.38, 0.43, 0.49],
};
const identity = new Float32Array([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]);

// Keep one copy of the city vertices. Group indices into contiguous ranges
// once, so changing the pose requires no new geometry or per-face work.
function cityIndices(triangles, segments) {
  const ranges = new Map();
  for (const {surface} of triangles) {
    if (!ranges.has(surface)) ranges.set(surface, {surface, count: 0});
    ranges.get(surface).count += 3;
  }
  let size = 0, lines = 0;
  for (const range of ranges.values()) {
    range.first = range.next = size;
    size += range.count;
  }
  // Facades and slivers frequently repeat boundary pairs. Their vertical
  // extents are unresolved, so include only the actual boundary endpoints.
  for (const s of segments) if (s.kind === 'boundary') lines += 2;
  const indices = new Uint32Array(size + lines);
  for (const {a, b, c, surface} of triangles) {
    const range = ranges.get(surface);
    indices[range.next++] = a;
    indices[range.next++] = b;
    indices[range.next++] = c;
  }
  let cursor = size;
  for (const {a, b, kind} of segments) {
    if (kind !== 'boundary') continue;
    indices[cursor++] = a;
    indices[cursor++] = b;
  }
  return {indices, ranges: [...ranges.values()], size, lines};
}

// The frame supplies right, up, back and origin in Matrix34 order.
function vehicleMatrix(pose, model) {
  if (pose?.length !== 12 || typeof pose.every !== 'function' || !pose.every(Number.isFinite)) return false;
  const [rx, ry, rz, ux, uy, uz, bx, by, bz] = pose;
  if (rx * (uy * bz - uz * by) + ry * (uz * bx - ux * bz) + rz * (ux * by - uy * bx) < 1e-6)
    return false;
  for (let i = 0; i < 12; ++i) model[i + Math.floor(i / 3)] = pose[i];
  return model.every(Number.isFinite);
}

// Orbit up to a quarter turn about the vehicle's up axis. Positive pan
// looks to its right. Expand the setback for long bodies seen from the side.
function camera(model, aspect, mesh, clip, pan, pov) {
  const angle = Math.max(-1, Math.min(1, pan)) * Math.PI / 2;
  const cos = Math.cos(angle), sin = Math.sin(angle);
  const near = pov?.near ?? 0.15, far = pov?.far ?? 500;
  const c = pov ? 1 : Math.cos(0.2), s = pov ? 0 : Math.sin(0.2);
  const scale = 1 / Math.tan(pov ? pov.fov * Math.PI / 360 : Math.PI / 6);
  const depth = (far + near) / (near - far);
  const center = mesh ? (mesh.max[1] + mesh.min[1]) / 2 : 0;
  let setback = 7, distance = 7;
  if (mesh && !pov) {
    const width = Math.max(Math.abs(mesh.max[0]), Math.abs(mesh.min[0]));
    const length = Math.max(Math.abs(mesh.max[2]), Math.abs(mesh.min[2]));
    const extent = width * cos + length * Math.abs(sin);
    setback = Math.max(5, 1.7 * (mesh.max[1] - mesh.min[1]), 2.1 * extent / aspect);
    distance = setback + mesh.max[2] * cos + width * Math.abs(sin);
  }
  let x = 0, y = 0, z = 0;
  for (let i = 0; i < 3; ++i) {
    const right = model[i] * cos + model[8 + i] * sin;
    const up = model[4 + i], back = model[8 + i] * cos - model[i] * sin;
    const eye = model[12 + i] + (pov ?
      model[i] * pov.offset[0] + up * pov.offset[1] + model[8 + i] * pov.offset[2] :
      up * (center + 0.44 * setback) + back * distance);
    const base = 4 * i;
    clip[base] = right * scale / aspect;
    clip[base + 1] = (c * up - s * back) * scale;
    clip[base + 3] = -(s * up + c * back);
    clip[base + 2] = -depth * clip[base + 3];
    x -= clip[base] * eye;
    y -= clip[base + 1] * eye;
    z -= clip[base + 3] * eye;
  }
  clip[12] = x;
  clip[13] = y;
  clip[14] = -depth * z + 2 * near * far / (near - far);
  clip[15] = z;
  return clip.every(Number.isFinite);
}

// Map world points into the body's horizontal bounds in the current support
// plane. The shader applies this only to the city, never to the ghost.
const unshaded = new Float32Array(16);
unshaded[13] = 2;
function contact(model, mesh, matrix) {
  for (let i = 0; i < 3; ++i) {
    const center = i === 1 ? 0 : (mesh.max[i] + mesh.min[i]) / 2;
    const scale = i === 1 ? 1.5 : 2 / Math.max(0.1, mesh.max[i] - mesh.min[i]);
    let offset = -center;
    for (let j = 0; j < 3; ++j) {
      matrix[j * 4 + i] = model[4 * i + j] * scale;
      offset -= model[12 + j] * model[4 * i + j];
    }
    matrix[12 + i] = offset * scale;
  }
  return matrix;
}

// One unit-radius band and a downward chevron. The marker's ring follows
// the supplied radius in metres. The chevron remains camera-facing.
function checkpoint(geometry) {
  const points = [-1, 0.85, 0, -1, 0.32, 0, 0, 0.15, 0, 0, -0.38, 0, 1, 0.85, 0, 1, 0.32, 0];
  const indices = [0, 1, 2, 2, 1, 3, 2, 3, 4, 4, 3, 5];
  const count = 64;
  for (let i = 0; i < count; ++i) {
    const a = 2 * Math.PI * i / count, x = Math.cos(a), z = Math.sin(a);
    points.push(x, 0.06, z, x, 0.48, z);
    const p = 6 + i * 2, q = 6 + ((i + 1) % count) * 2;
    indices.push(p, p + 1, q, q, p + 1, q + 1);
  }
  return {vao: geometry(new Float32Array(points), new Uint32Array(indices)), band: count * 6};
}

// Local -Z is forward. Positive steering turns the front axle toward +X,
// and positive travel moves the top of a wheel toward its steered forward
// direction. Roll about the wheel origin before mounting it at its anchor.
function wheelMatrix(model, wheel, wheelAngle, signedDistance, out) {
  const steer = wheel.front ? wheelAngle : 0;
  const roll = (signedDistance % (2 * Math.PI * wheel.radius)) / wheel.radius;
  const cs = Math.cos(steer), ss = Math.sin(steer), cr = Math.cos(roll), sr = Math.sin(roll);
  const [x, y, z] = wheel.anchor;
  for (let i = 0; i < 3; ++i) {
    const right = model[i], up = model[4 + i], back = model[8 + i];
    const steeredBack = back * cs - right * ss;
    out[i] = right * cs + back * ss;
    out[4 + i] = up * cr - steeredBack * sr;
    out[8 + i] = up * sr + steeredBack * cr;
    out[12 + i] = model[12 + i] + right * x + up * y + back * z;
  }
}

export function createChase(canvas, city, surfaces, mesh = null, walls = null, paint = null, buildings = null, streets = null, sky = null) {
  let gl, render, status, disposed = false;
  const cleanup = [];
  const clip = new Float32Array(16), model = identity.slice(), mounted = identity.slice();
  const rival = identity.slice(), marker = identity.slice(), shadow = identity.slice();
  function describe(message) {
    status = canvas.title = message;
    canvas.setAttribute('aria-label', message);
  }
  function release() {
    render = null;
    while (cleanup.length) cleanup.pop()();
  }
  function setup() {
    try {
      gl = canvas.getContext('webgl2', {alpha: false, depth: true});
      if (!gl) throw new Error('WebGL 2 required');
      function allocate(object, destroy) {
        if (!object) throw new Error('GPU allocation failed');
        cleanup.push(() => destroy.call(gl, object));
        return object;
      }
      const program = allocate(gl.createProgram(), gl.deleteProgram);
      const hasWalls = !!buildings?.indices?.length;
      const hasStreets = !!streets?.indices?.length && streets.groups.every(group => group.images.length);
      const wallMaps = hasWalls && buildings.groups.some(group => group.images.length);
      const hasSky = !!sky?.indices?.length;
      const hasMaps = wallMaps || hasStreets || hasSky;
      const hasCity = hasWalls || hasMaps;
      const defines = (paint ? '\n#define VEHICLE_PAINT' : '') + (hasCity ? '\n#define CITY_FACADES' : '') +
        (hasMaps ? '\n#define CITY_TEXTURES' : '');
      for (const [type, source] of [[gl.VERTEX_SHADER, vertex], [gl.FRAGMENT_SHADER, fragment]]) {
        const shader = allocate(gl.createShader(type), gl.deleteShader);
        gl.shaderSource(shader, source.replace('#version 300 es', '#version 300 es' + defines));
        gl.compileShader(shader);
        if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw new Error('Shader compilation failed');
        gl.attachShader(program, shader);
      }
      gl.linkProgram(program);
      if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error('Shader linking failed');
      const projection = gl.getUniformLocation(program, 'clip');
      const transform = gl.getUniformLocation(program, 'model');
      const tint = gl.getUniformLocation(program, 'tint');
      const opacity = gl.getUniformLocation(program, 'opacity');
      const footprint = gl.getUniformLocation(program, 'footprint');
      const painted = paint && gl.getUniformLocation(program, 'painted');
      // 0 ordinary geometry, 1 plain wall, 2 textured wall, 3 textured street, 4 sky.
      const facadeMode = hasCity && gl.getUniformLocation(program, 'facadeMode');
      if (hasCity) {
        gl.useProgram(program);
        gl.uniform3fv(gl.getUniformLocation(program, 'haze'), hasSky ? sky.horizon : [0.34,0.42,0.50]);
      }
      const uploaded = new Map();
      if (paint || hasMaps) {
        gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false);
        gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
      }
      const slots = paint?.map(image => {
        if (!image) return null;
        if (uploaded.has(image)) return uploaded.get(image);
        const texture = allocate(gl.createTexture(), gl.deleteTexture);
        gl.activeTexture(gl.TEXTURE0);
        gl.bindTexture(gl.TEXTURE_2D, texture);
        // OpenMM2 rstateflush.cpp:257 combines WRAP (1) and MIRROR
        // (2) when the per-axis bit is set, yielding CLAMP (3).
        const env = image[0].environment ?? 0;
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, env & 1 ? gl.CLAMP_TO_EDGE : gl.REPEAT);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, env & 0x10000 ? gl.CLAMP_TO_EDGE : gl.REPEAT);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAX_LEVEL, image.length - 1);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, image.length > 1 ? gl.LINEAR_MIPMAP_LINEAR : gl.LINEAR);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
        for (const [level, mip] of image.entries())
          gl.texImage2D(gl.TEXTURE_2D, level, gl.RGBA, mip.width, mip.height, 0, gl.RGBA, gl.UNSIGNED_BYTE, mip.rgba);
        uploaded.set(image, texture);
        return texture;
      });
      if (paint) {
        gl.useProgram(program);
        gl.uniform1i(gl.getUniformLocation(program, 'paint'), 0);
      }

      if (hasMaps) {
        gl.useProgram(program);
        gl.uniform1i(gl.getUniformLocation(program, 'walls'), 1);
      }
      function uploadCity(groups, street = false) {
        // Preserve the supplied mip levels at grazing road angles. Keep
        // trilinear filtering when the optional extension is unavailable.
        const ext = street && gl.getExtension?.('EXT_texture_filter_anisotropic');
        const samples = ext && Math.min(4, gl.getParameter(ext.MAX_TEXTURE_MAX_ANISOTROPY_EXT));
        const batches = [];
        gl.activeTexture(gl.TEXTURE1);
        for (const {first, count, images} of groups) {
          let texture = null;
          if (images.length) {
            const target = gl.TEXTURE_2D_ARRAY;
            const {width, height, environment} = images[0][0];
            texture = allocate(gl.createTexture(), gl.deleteTexture);
            gl.bindTexture(target, texture);
            gl.texStorage3D(target, images[0].length, gl.RGBA8, width, height, images.length);
            for (const [layer, levels] of images.entries()) {
              for (const [level, mip] of levels.entries())
                gl.texSubImage3D(target, level, 0, 0, layer, mip.width, mip.height, 1, gl.RGBA, gl.UNSIGNED_BYTE, mip.rgba);
            }
            gl.texParameteri(target, gl.TEXTURE_WRAP_S, environment & 1 ? gl.CLAMP_TO_EDGE : gl.REPEAT);
            gl.texParameteri(target, gl.TEXTURE_WRAP_T, environment & 0x10000 ? gl.CLAMP_TO_EDGE : gl.REPEAT);
            gl.texParameteri(target, gl.TEXTURE_MIN_FILTER, images[0].length > 1 ? gl.LINEAR_MIPMAP_LINEAR : gl.LINEAR);
            gl.texParameteri(target, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
            if (samples > 1) gl.texParameterf(target, ext.TEXTURE_MAX_ANISOTROPY_EXT, samples);
          }
          batches.push({first, count, texture});
        }
        gl.activeTexture(gl.TEXTURE0);
        return batches;
      }
      const facadeGroups = hasWalls && uploadCity(buildings.groups);
      const streetGroups = hasStreets && uploadCity(streets.groups, true);
      const skyGroups = hasSky && uploadCity(sky.groups);

      function upload(target, values) {
        const buffer = allocate(gl.createBuffer(), gl.deleteBuffer);
        gl.bindBuffer(target, buffer);
        gl.bufferData(target, values, gl.STATIC_DRAW);
      }
      function geometry(positions, indices, normals, texcoords, components = 2) {
        const vao = allocate(gl.createVertexArray(), gl.deleteVertexArray);
        gl.bindVertexArray(vao);
        for (const [location, data] of [[0, positions], [1, normals], [2, (paint || components === 3) && texcoords]]) {
          if (!data) continue;
          upload(gl.ARRAY_BUFFER, data);
          gl.enableVertexAttribArray(location);
          gl.vertexAttribPointer(location, location === 2 ? components : 3, gl.FLOAT, false, 0, 0);
        }
        upload(gl.ELEMENT_ARRAY_BUFFER, indices);
        gl.bindVertexArray(null);
        gl.bindBuffer(gl.ARRAY_BUFFER, null);
        return vao;
      }
      // Replace matched faces exactly once, retaining color for every unsupported surface.
      const hidden = hasWalls && buildings.hiddenBounds;
      const plain = hasStreets || hidden ? surfaces.triangles.filter(f =>
        !(hasStreets && streets.replaced.has(f)) &&
        !(f.instance && hidden && hidden.has(f.room + '/' + f.instance))) : surfaces.triangles;
      // Draw the existing median footprint between the two carriageway
      // edges. Its top profile is unknown, so keep it out of all support
      // and collision queries and use only the original edge vertices.
      const medians = city.rooms && !plain.some(f => f.surface === 'median')
        ? buildMedians(city).triangles.filter(f => f.profile !== null) : [];
      const {indices, ranges, size, lines} = cityIndices(medians.length ? plain.concat(medians) : plain,
        walls?.segments ?? []);
      const terrain = geometry(city.vertices, indices);
      const dome = hasSky && geometry(sky.positions, sky.indices, null, sky.uvLayers, 3);
      const pavement = hasStreets && geometry(streets.positions, streets.indices, null, streets.uvLayers, 3);
      const facades = hasWalls && geometry(buildings.positions, buildings.indices, buildings.normals,
        wallMaps ? buildings.uvLayers : null, 3);
      const body = mesh && geometry(mesh.positions, mesh.indices, mesh.normals, mesh.uvs);
      const wheels = [];
      for (const wheel of mesh?.wheels ?? []) {
        if (!wheel?.indices?.length || !wheel.positions || !wheel.normals ||
            wheel.anchor?.length !== 3 || !wheel.anchor.every(Number.isFinite) ||
            !Number.isFinite(wheel.radius) || wheel.radius <= 0) continue;
        const vao = geometry(wheel.positions, wheel.indices, wheel.normals, wheel.uvs);
        wheels.push({wheel, vao});
      }
      if (gl.getError() !== gl.NO_ERROR) throw new Error('Geometry upload failed');
      gl.enable(gl.DEPTH_TEST);
      if (hasSky) gl.clearColor(...sky.horizon, 1);
      else gl.clearColor(0.05, 0.09, 0.14, 1);
      gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
      const white = [1, 1, 1], stone = [0.61, 0.62, 0.63];
      function drawCity(vao, groups, mode) {
        gl.bindVertexArray(vao);
        gl.activeTexture(gl.TEXTURE1);
        for (const {texture, first, count} of groups) {
          gl.uniform1i(facadeMode, texture ? mode : 1);
          gl.uniform3fv(tint, texture ? white : stone);
          if (texture) gl.bindTexture(gl.TEXTURE_2D_ARRAY, texture);
          gl.drawElements(gl.TRIANGLES, count, gl.UNSIGNED_INT, first * 4);
        }
        gl.uniform1i(facadeMode, 0);
        gl.activeTexture(gl.TEXTURE0);
      }
      function drawPart(part, color, ghost) {
        if (!slots || ghost) {
          gl.uniform3fv(tint, color);
          gl.drawElements(gl.TRIANGLES, part.indices.length, gl.UNSIGNED_INT, 0);
          return;
        }
        for (const {material, indexCount, firstIndex} of part.groups) {
          const texture = slots[material];
          gl.uniform1i(painted, texture ? 1 : 0);
          gl.uniform3fv(tint, texture ? white : color);
          if (texture) gl.bindTexture(gl.TEXTURE_2D, texture);
          gl.drawElements(gl.TRIANGLES, indexCount, gl.UNSIGNED_INT, firstIndex * Uint32Array.BYTES_PER_ELEMENT);
        }
      }
      function drawVehicle(matrix, steer, distance, isGhost) {
        if (slots && !isGhost) gl.enable(gl.BLEND);
        gl.bindVertexArray(body);
        gl.uniformMatrix4fv(transform, false, matrix);
        drawPart(mesh, isGhost ? colors.ghost : colors.body, isGhost);
        for (const {wheel, vao} of wheels) {
          wheelMatrix(matrix, wheel, steer, distance, mounted);
          gl.bindVertexArray(vao);
          gl.uniformMatrix4fv(transform, false, mounted);
          drawPart(wheel, isGhost ? colors.ghostWheel : colors.wheel, isGhost);
        }
        if (slots && !isGhost) {
          gl.disable(gl.BLEND);
          gl.uniform1i(painted, 0);
        }
      }
      let symbol;
      function drawTarget({x, y, z}, radius) {
        gl.bindVertexArray(symbol.vao);
        marker.set(identity);
        marker[12] = x;
        marker[13] = y;
        marker[14] = z;
        gl.depthMask(false);
        if (Number.isFinite(radius) && radius > 0) {
          marker[0] = marker[10] = radius;
          gl.enable(gl.BLEND);
          gl.uniform1f(opacity, 0.78);
          gl.uniformMatrix4fv(transform, false, marker);
          gl.uniform3fv(tint, colors.checkpoint);
          gl.drawElements(gl.TRIANGLES, symbol.band, gl.UNSIGNED_INT, 12 * 4);
          gl.disable(gl.BLEND);
          gl.uniform1f(opacity, 1);
        }
        // Project the chevron to the near plane so it remains a legible cue
        // beyond the far clip or behind a hill. Only the ring has world depth.
        const depth = x * clip[3] + y * clip[7] + z * clip[11] + clip[15];
        const size = Math.max(0.85, depth * 0.032);
        const height = y + 2 + size;
        const w = depth + (height - y) * clip[7];
        if (w > 0.15) {
          gl.uniformMatrix4fv(projection, false, identity);
          marker.set(identity);
          marker[12] = (x * clip[0] + height * clip[4] + z * clip[8] + clip[12]) / w;
          marker[13] = (x * clip[1] + height * clip[5] + z * clip[9] + clip[13]) / w;
          marker[14] = -1;
          const width = size * Math.hypot(clip[0], clip[4], clip[8]) / w;
          const rise = size * Math.hypot(clip[1], clip[5], clip[9]) / w;
          for (const scale of [1.18, 1]) {
            marker[0] = width * scale;
            marker[5] = rise * scale;
            gl.uniformMatrix4fv(transform, false, marker);
            gl.uniform3fv(tint, scale === 1 ? colors.checkpoint : colors.outline);
            gl.drawElements(gl.TRIANGLES, 12, gl.UNSIGNED_INT, 0);
          }
          gl.uniformMatrix4fv(projection, false, clip);
        }
        gl.depthMask(true);
      }
      render = (pose, wheelAngle, signedDistance, {ghost = null, target = null, radius = null, pan = 0, pov = null} = {}) => {
        if (!Number.isFinite(wheelAngle) || !Number.isFinite(signedDistance) || !Number.isFinite(pan)) return false;
        const w = gl.drawingBufferWidth, h = gl.drawingBufferHeight;
        if (!w || !h || !vehicleMatrix(pose, model) || !camera(model, w / h, mesh, clip, pan, pov)) return false;
        const showTarget = target && Number.isFinite(target.x) &&
          Number.isFinite(target.y) && Number.isFinite(target.z);
        if (showTarget && !symbol) {
          try {
            symbol = checkpoint(geometry);
            if (gl.getError() !== gl.NO_ERROR) throw new Error('Marker upload failed');
          } catch (error) {
            release();
            describe('Perspective view unavailable. ' + error.message);
            return false;
          }
        }
        gl.viewport(0, 0, w, h);
        gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
        gl.useProgram(program);
        gl.uniform1f(opacity, 1);
        gl.uniformMatrix4fv(footprint, false, body ? contact(model, mesh, shadow) : unshaded);
        gl.uniformMatrix4fv(projection, false, clip);
        gl.uniformMatrix4fv(transform, false, identity);
        if (dome) {
          gl.depthMask(false);
          drawCity(dome, skyGroups, 4);
          gl.depthMask(true);
        }
        gl.bindVertexArray(terrain);
        if (lines) {
          gl.enable(gl.POLYGON_OFFSET_FILL);
          gl.polygonOffset(1, 1);
        }
        for (const {surface, count, first} of ranges) {
          gl.uniform3fv(tint, colors[surface]);
          gl.drawElements(gl.TRIANGLES, count, gl.UNSIGNED_INT, first * 4);
        }
        if (pavement) drawCity(pavement, streetGroups, 3);
        if (lines) {
          gl.bindVertexArray(terrain);
          gl.disable(gl.POLYGON_OFFSET_FILL);
          gl.uniform3fv(tint, colors.boundary);
          gl.drawElements(gl.LINES, lines, gl.UNSIGNED_INT, size * 4);
        }
        gl.uniformMatrix4fv(footprint, false, unshaded);
        if (facades) drawCity(facades, facadeGroups, 2);
        if (body && !pov) drawVehicle(model, wheelAngle, signedDistance, false);
        if (body && !pov && ghost && vehicleMatrix(ghost.pose, rival) &&
            Number.isFinite(ghost.wheelAngle) && Number.isFinite(ghost.signedDistance)) {
          // Draw only the nearest ghost surface in color, so overlapping parts
          // keep a single opacity even when the package has mixed winding.
          gl.colorMask(false, false, false, false);
          drawVehicle(rival, ghost.wheelAngle, ghost.signedDistance, true);
          gl.colorMask(true, true, true, true);
          gl.depthFunc(gl.EQUAL);
          gl.enable(gl.BLEND);
          gl.uniform1f(opacity, 0.53);
          drawVehicle(rival, ghost.wheelAngle, ghost.signedDistance, true);
          gl.disable(gl.BLEND);
          gl.depthFunc(gl.LESS);
          gl.uniform1f(opacity, 1);
        }
        if (showTarget) drawTarget(target, radius);
        gl.bindVertexArray(null);
        gl.useProgram(null);
        return true;
      };
      const total = mesh?.wheelCount ?? mesh?.wheels?.length ?? 0;
      const wheelStatus = total ? wheels.length + '/' + total + ' wheels' : 'no wheel meshes';
      describe('PSDL surface colors' + (lines ? ', boundary lines' : '') +
        (body ? ', shaded body, ' + wheelStatus : ', no vehicle mesh') +
        (slots ? ', ' + uploaded.size + ' vehicle textures' : '') +
        (facades ? ', ' + buildings.stats.facade + ' facade bands, ' + buildings.stats.sliver + ' base panels, ' +
          buildings.stats.textures + ' building textures (estimated mapping)' : ', no facade panels') +
        (buildings?.stats?.landmarks ? ', ' + buildings.stats.landmarks + (buildings.stats.landmarks===1 ? ' landmark' : ' landmarks') : '') +
        (buildings?.stats?.storefronts ? ', ' + buildings.stats.storefronts + ' placed wall meshes' : '') +
        (pavement ? ', ' + streets.stats.textures + ' street textures (estimated mapping)' : ', no street textures') +
        (dome ? ', static event sky' : '') + '. Traffic is unavailable.');
    } catch (error) {
      release();
      describe('Perspective view unavailable. ' + error.message);
    }
  }
  function lost(event) {
    event.preventDefault();
    release();
    describe('Perspective view paused. WebGL context lost.');
  }
  canvas.addEventListener('webglcontextlost', lost);
  canvas.addEventListener('webglcontextrestored', setup);
  setup();
  return {
    get available() { return !!render; },
    get status() { return status; },
    draw(pose, wheelAngle = 0, signedDistance = 0, options) {
      return render ? render(pose, wheelAngle, signedDistance, options) : false;
    },
    dispose() {
      if (disposed) return;
      disposed = true;
      canvas.removeEventListener('webglcontextlost', lost);
      canvas.removeEventListener('webglcontextrestored', setup);
      release();
      describe('Perspective view closed.');
    },
  };
}
