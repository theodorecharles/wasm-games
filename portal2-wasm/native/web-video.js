// Linked into the main module. All DOM calls are synchronous proxies from
// workers, while loading, decoding and playback remain asynchronous in Chrome.
addToLibrary({
  p2_movie_open__proxy:'sync',
  p2_movie_open: function(name,flags,out) {
    const host=Module['portal2Video'];
    if (!host || !out) return 0;
    const clip=host.open(UTF8ToString(name),flags);
    if(!clip) return 0;
    const {width,height,frames,num,den}=clip.meta;
    HEAP32.set([width,height,frames,Math.floor(num/den)],out>>>2);
    return clip.id;
  },
  p2_movie_ready__proxy:'sync',
  p2_movie_ready: function(id) {return Module['portal2Video'].ready(id) ? 1 : 0;},
  p2_movie_read__proxy:'sync',
  p2_movie_read: function(id,ptr,n) {
    if(!ptr || n<1 || (ptr>>>0)+n>HEAPU8.length) return -2;
    return Module['portal2Video'].read(id,HEAPU8.subarray(ptr>>>0,(ptr>>>0)+n));
  },
  p2_movie_pause__proxy:'sync',
  p2_movie_pause: function(id,paused) {Module['portal2Video'].pause(id,!!paused);},
  p2_movie_seek__proxy:'sync',
  p2_movie_seek: function(id,frame) {Module['portal2Video'].seek(id,frame);},
  p2_movie_volume__proxy:'sync',
  p2_movie_volume: function(id,volume) {Module['portal2Video'].volume(id,volume);},
  p2_movie_close__proxy:'sync',
  p2_movie_close: function(id) {Module['portal2Video'].close(id);},
  p2_movie_cache__proxy:'sync',
  p2_movie_cache: function(name,load) {return Module['portal2Video']?.cache(name?UTF8ToString(name):null,!!load) ? 1 : 0;},
  p2_movie_resident__proxy:'sync',
  p2_movie_resident: function(id) {return Module['portal2Video'].resident(id) ? 1 : 0;},
  // WebGL 2 occlusion queries (GL_ANY_SAMPLES_PASSED) only return 0 or 1,
  // crushing HDR auto-exposure whenever a single bright light is visible.
  // Sample the active scene FBO asynchronously into a 128x72 sRGB PBO on the
  // worker thread so CTonemapSystem gets real pixel counts with zero stalls.
  p2_exposure_read__deps: ['$GL'],
  p2_exposure_read: function(out, w, h, centerX, centerY) {
    const gl = (typeof GLctx !== 'undefined' && GLctx) ||
      (GL && GL.currentContext && GL.currentContext.GLctx) || Module['ctx'];
    if (!gl || !gl.fenceSync || gl.isContextLost()) {
      Module['portal2Exposure'] = null;
      return 0;
    }
    const now = performance.now();
    let state = Module['portal2Exposure'];
    if (!state || state.gl !== gl || state.w !== w || state.h !== h) {
      state = { gl: gl, w: w, h: h, next: 0, pixels: new Uint8Array(w * h * 4) };
      Module['portal2Exposure'] = state;
    }
    if (state.fence) {
      const ready = gl.clientWaitSync(state.fence, 0, 0);
      if (ready === gl.TIMEOUT_EXPIRED) return 0;
      gl.deleteSync(state.fence);
      state.fence = null;
      if (ready === gl.WAIT_FAILED || now - state.issued > 250) return 0;
      const saved = gl.getParameter(gl.PIXEL_PACK_BUFFER_BINDING);
      try {
        gl.bindBuffer(gl.PIXEL_PACK_BUFFER, state.pack);
        gl.getBufferSubData(gl.PIXEL_PACK_BUFFER, 0, state.pixels);
        HEAPU8.set(state.pixels, out >>> 0);
      } finally {
        gl.bindBuffer(gl.PIXEL_PACK_BUFFER, saved);
      }
      return 1;
    }
    if (state.disabled || now < state.next) return 0;
    state.next = now + 60;
    const draw = gl.getParameter(gl.DRAW_FRAMEBUFFER_BINDING);
    const vp = gl.getParameter(gl.VIEWPORT);
    if (!draw || !vp[2] || !vp[3] || gl.getParameter(gl.SAMPLES) ||
        gl.getParameter(gl.PACK_ROW_LENGTH) || gl.getParameter(gl.PACK_SKIP_ROWS) ||
        gl.getParameter(gl.PACK_SKIP_PIXELS)) return 0;
    const read = gl.getParameter(gl.READ_FRAMEBUFFER_BINDING);
    const pack = gl.getParameter(gl.PIXEL_PACK_BUFFER_BINDING);
    const scissor = gl.isEnabled(gl.SCISSOR_TEST);
    const dx = (vp[2] * (1 - centerX) * 0.5) | 0;
    const dy = (vp[3] * (1 - centerY) * 0.5) | 0;
    try {
      if (!state.fbo || !gl.isBuffer(state.pack)) {
        const bound = gl.getParameter(gl.RENDERBUFFER_BINDING);
        state.disabled = true;
        try {
          state.fbo = gl.createFramebuffer();
          state.color = gl.createRenderbuffer();
          state.pack = gl.createBuffer();
          if (!state.fbo || !state.color || !state.pack) return 0;
          gl.bindRenderbuffer(gl.RENDERBUFFER, state.color);
          gl.renderbufferStorage(gl.RENDERBUFFER, gl.SRGB8_ALPHA8, w, h);
          gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER, state.fbo);
          gl.framebufferRenderbuffer(gl.DRAW_FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.RENDERBUFFER, state.color);
          if (gl.checkFramebufferStatus(gl.DRAW_FRAMEBUFFER) !== gl.FRAMEBUFFER_COMPLETE) return 0;
          gl.bindBuffer(gl.PIXEL_PACK_BUFFER, state.pack);
          gl.bufferData(gl.PIXEL_PACK_BUFFER, state.pixels.length, gl.STREAM_READ);
          state.disabled = false;
        } finally {
          gl.bindRenderbuffer(gl.RENDERBUFFER, bound);
          if (state.disabled) {
            gl.deleteFramebuffer(state.fbo);
            gl.deleteRenderbuffer(state.color);
            gl.deleteBuffer(state.pack);
          }
        }
      }
      if (scissor) gl.disable(gl.SCISSOR_TEST);
      gl.bindFramebuffer(gl.READ_FRAMEBUFFER, draw);
      gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER, state.fbo);
      gl.blitFramebuffer(vp[0] + dx, vp[1] + dy, vp[0] + vp[2] - dx, vp[1] + vp[3] - dy,
                         0, 0, w, h, gl.COLOR_BUFFER_BIT, gl.NEAREST);
      gl.bindFramebuffer(gl.READ_FRAMEBUFFER, state.fbo);
      gl.bindBuffer(gl.PIXEL_PACK_BUFFER, state.pack);
      gl.readPixels(0, 0, w, h, gl.RGBA, gl.UNSIGNED_BYTE, 0);
      state.fence = gl.fenceSync(gl.SYNC_GPU_COMMANDS_COMPLETE, 0);
      state.issued = now;
    } finally {
      gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER, draw);
      gl.bindFramebuffer(gl.READ_FRAMEBUFFER, read);
      gl.bindBuffer(gl.PIXEL_PACK_BUFFER, pack);
      if (scissor) gl.enable(gl.SCISSOR_TEST);
    }
    return 0;
  }
});
