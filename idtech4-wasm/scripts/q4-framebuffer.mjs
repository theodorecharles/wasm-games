// Post-link transformation of the supplied Emscripten GL wrappers. No
// native or WebGL method is replaced. All mutations reach the driver.
function framebufferQueries() {
  const states = new WeakMap(), listening = new WeakSet();
  const BOTH = 0x8d40, READ = 0x8ca8, DRAW = 0x8ca9;
  const READ_BINDING = 0x8caa, DRAW_BINDING = 0x8ca6;
  const READ_BUFFER = 0x0c02, SAMPLES = 0x80a9, ALPHA_BITS = 0x0d55, SCISSOR_BOX = 0x0c10;

  function state(gl) {
    const c = GL.currentContext;
    if (c?.version !== 2 || c.GLctx !== gl || !gl.canvas?.addEventListener ||
        typeof gl.isContextLost !== 'function') return;
    if (gl.isContextLost()) {
      states.delete(gl);
      return;
    }
    let s = states.get(gl);
    const width = gl.drawingBufferWidth, height = gl.drawingBufferHeight;
    if (!(width > 0 && height > 0)) {
      states.delete(gl);
      return;
    }
    if (!s || c !== s.context || width !== s.width || height !== s.height) {
      if (!listening.has(gl)) {
        const reset = () => states.delete(gl);
        gl.canvas.addEventListener('webglcontextlost', reset, true);
        gl.canvas.addEventListener('webglcontextrestored', reset, true);
        listening.add(gl);
      }
      s = {context:c, width, height, known:new WeakSet(), samples:new Map(), reads:new Map()};
      states.set(gl, s);
    }
    return s;
  }

  // A missing binding is unknown. A null binding is the default buffer.
  // Only recognize an object after a real binding query in this context.
  function binding(s, gl, side) {
    if (s[side] !== undefined) return s[side];
    const fb = gl.getParameter(side === 'read' ? READ_BINDING : DRAW_BINDING);
    if (fb === null) s[side] = null;
    else if (fb && fb.name > 0 && GL.framebuffers[fb.name] === fb) {
      s.known.add(fb);
      s[side] = fb;
    }
    return fb;
  }
  function integer(gl, name) {
    if (name !== SAMPLES && name !== ALPHA_BITS && name !== READ_BUFFER &&
        name !== SCISSOR_BOX && name !== READ_BINDING && name !== DRAW_BINDING)
      return gl.getParameter(name);
    const s = state(gl);
    if (!s) return gl.getParameter(name);
    if (name === READ_BINDING || name === DRAW_BINDING)
      return binding(s, gl, name === READ_BINDING ? 'read' : 'draw');
    if (name === SCISSOR_BOX) {
      if (s.box) return s.box;
      const value = gl.getParameter(name);
      if (value instanceof Int32Array && value.length === 4) s.box = value.slice();
      return value;
    }
    const side = name === READ_BUFFER ? 'read' : 'draw';
    const fb = binding(s, gl, side);
    if (s[side] === undefined) return gl.getParameter(name);
    if (name === ALPHA_BITS) {
      if (fb !== null) return gl.getParameter(name);
      if (s.alpha !== undefined) return s.alpha;
      const bits = gl.getParameter(name);
      if (Number.isInteger(bits) && bits >= 0) s.alpha = bits;
      return bits;
    }
    const cache = name === READ_BUFFER ? s.reads : s.samples;
    if (cache.has(fb)) return cache.get(fb);
    const value = gl.getParameter(name);
    if (!Number.isInteger(value) || value < 0) return value;
    // Only a verified complete named draw FBO may supply a reusable
    // sample count. Always ask the driver for the first real value.
    if (name === SAMPLES && fb !== null &&
        gl.checkFramebufferStatus?.(DRAW) !== 0x8cd5) return value;
    cache.set(fb, value);
    return value;
  }

  return {
    integer,
    reset(gl) { if (gl) states.delete(gl); },
    bound(gl, target, id) {
      const s = states.get(gl);
      if (!s) return;
      const fb = GL.framebuffers[id];
      const value = id === 0 && !fb ? null : (s.known.has(fb) && fb.name === id ? fb : undefined);
      if (target === BOTH || target === READ) s.read = value;
      if (target === BOTH || target === DRAW) s.draw = value;
    },
    deleted(gl, fb) {
      const s = states.get(gl);
      if (!s) return;
      if (s.draw === fb) s.draw = undefined;
      if (s.read === fb) s.read = undefined;
      s.known.delete(fb);
      s.samples.delete(fb);
      s.reads.delete(fb);
    },
    readBuffer(gl, mode) {
      const s = states.get(gl);
      if (!s) return;
      if (s.read === undefined) s.reads.clear();
      else if (s.reads.get(s.read) !== mode) s.reads.delete(s.read);
    },
    scissor(gl, x, y, w, h) {
      const s = states.get(gl), b = s?.box;
      // The GL entry point receives signed 32-bit coordinates and sizes.
      // Mirror only after the call and a prior real four-integer query.
      if (!b) return;
      if (s.context !== GL.currentContext || x !== (x|0) || y !== (y|0) ||
          w !== (w|0) || h !== (h|0) || w < 0 || h < 0 ||
          x + w > 0x7fffffff || y + h > 0x7fffffff) {
        s.box = undefined;
        return;
      }
      b[0] = x; b[1] = y; b[2] = w; b[3] = h;
    },
    attachment(gl, target) {
      const s = states.get(gl);
      if (!s || !s.samples.size) return;
      // The temporary copy target is often new. Learn it once instead
      // of invalidating an unrelated source on every attach and detach.
      const side = target === READ ? 'read' : 'draw';
      const fb = binding(s, gl, side);
      if (s[side] === undefined) s.samples.clear();
      else s.samples.delete(fb);
    },
    textureLevel(gl, pname) {
      if (pname === 0x813c || pname === 0x813d) this.storage(gl);
    },
    storage(gl) {
      // A resource can be attached to several unbound FBOs. Drop all
      // named sample counts on storage changes, preserving the canvas.
      const s = states.get(gl);
      if (!s || !s.samples.size) return;
      const value = s.samples.get(null);
      s.samples.clear();
      if (value !== undefined) s.samples.set(null, value);
    },
    drawBuffers(gl) {
      const s = states.get(gl);
      if (s && !s.draw) s.alpha = undefined;
    }
  };
}

export function optimizeFramebuffer(source) {
  if (typeof source !== 'string' || source.includes('q4FramebufferQueries'))
    throw new Error('Expected unmodified generated framebuffer wrappers');
  function once(needle, replacement) {
    const i = source.indexOf(needle);
    if (i < 0 || i !== source.lastIndexOf(needle))
      throw new Error('Expected one generated framebuffer anchor ' + needle);
    source = source.slice(0, i) + replacement + source.slice(i + needle.length);
  }
  function before(statement, action) {
    once(statement, 'q4FramebufferQueries.' + action + '; ' + statement);
  }
  function after(statement, action) {
    once(statement, statement + ' q4FramebufferQueries.' + action + ';');
  }
  // For expression-bodied wrappers preserve the result as well as the
  // original signature assignment, aliases and downstream function identity.
  function hook(op, action) {
    const match = source.match(new RegExp('var _emscripten_gl' + op + ' = \\([^\\n]*?\\) => (\\{|GLctx\\.[^;\\n]+;)'));
    if (!match) throw new Error('Unknown generated gl' + op + ' wrapper');
    const [original, body] = match;
    const params = original.slice(original.indexOf('(') + 1, original.indexOf(')')).split(', ');
    if (action.match(/\b(x[0-3]|pname|target)\b/g)?.some(param => !params.includes(param)))
      throw new Error('Unexpected generated gl' + op + ' arguments');
    const observe = 'q4FramebufferQueries.' + action;
    once(original, body === '{' ? original + '\n      ' + observe + ';' :
         original.slice(0,-body.length) + '(' + observe + ', ' + body.slice(0,-1) + ');');
  }
  const marker = 'var emscriptenWebGLGet = (name_, p, type) => {';
  once(marker, 'var q4FramebufferQueries = (' + framebufferQueries.toString() + ')();\n  ' + marker);
  once('var result = GLctx.getParameter(name_);',
       'var result = type === 0 ? q4FramebufferQueries.integer(GLctx, name_) : GLctx.getParameter(name_);');
  after("Module['ctx'] = GLctx = GL.currentContext?.GLctx;", 'reset(GLctx)');
  after('GLctx.bindFramebuffer(target, GL.framebuffers[framebuffer]);', 'bound(GLctx, target, framebuffer)');
  after('GLctx.deleteFramebuffer(framebuffer);', 'deleted(GLctx, framebuffer)');
  hook('ReadBuffer', 'readBuffer(GLctx, x0)');
  once('var _emscripten_glScissor = (x0, x1, x2, x3) => GLctx.scissor(x0, x1, x2, x3);',
       'var _emscripten_glScissor = (x0, x1, x2, x3) => {\n' +
       '    const result = GLctx.scissor(x0, x1, x2, x3);\n' +
       '    q4FramebufferQueries.scissor(GLctx, x0, x1, x2, x3);\n' +
       '    return result;\n  };');
  for (const op of ['FramebufferRenderbuffer','FramebufferTexture2D','FramebufferTextureLayer'])
    hook(op, 'attachment(GLctx, target)');
  for (const op of ['TexImage2D','TexImage3D','CompressedTexImage2D','CompressedTexImage3D',
                    'CopyTexImage2D','TexStorage2D','TexStorage3D','GenerateMipmap','DeleteTextures',
                    'RenderbufferStorage','RenderbufferStorageMultisample','DeleteRenderbuffers'])
    hook(op, 'storage(GLctx)');
  for (const op of ['TexParameterf','TexParameteri','TexParameterfv','TexParameteriv']) {
    const key = op.endsWith('v') ? 'pname' : 'x1';
    hook(op, 'textureLevel(GLctx, ' + key + ')');
  }
  before('GLctx.drawBuffers(bufArray);', 'drawBuffers(GLctx)');
  before('GLctx.drawBuffers([mode]);', 'drawBuffers(GLctx)');
  return source;
}
