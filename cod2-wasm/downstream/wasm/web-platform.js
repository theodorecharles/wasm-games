// Native device creation will initialize GL4ES against this WebGL 2 context.
// A worker owns the rendering canvas and has no DOM or SDL video window.
Module['preRun'] = Module['preRun'] || [];
Module['preRun'].push(function prepareClientRenderer() {
  const canvas = Module['canvas'];
  if (!canvas || !canvas.getContext) throw new Error('Missing game canvas');
  const handle = GL.createContext(canvas, {
    majorVersion: 2, minorVersion: 0, alpha: false, depth: true, stencil: true,
    antialias: false, preserveDrawingBuffer: false, premultipliedAlpha: false,
    enableExtensionsByDefault: true, powerPreference: 'high-performance'
  });
  if (!handle || !GL.makeContextCurrent(handle)) throw new Error('WebGL 2 could not be initialized');
  const gl = GL.currentContext.GLctx;
  if (!gl.getParameter(gl.DEPTH_BITS) || !gl.getParameter(gl.STENCIL_BITS)) {
    throw new Error('The WebGL 2 context needs depth and stencil buffers');
  }
  Module['cod2Context'] = handle;
});
