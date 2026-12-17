// Opt-in private diagnostic prelude; never included by the normal build.
function tracePortalGL(prototype) {
  if (prototype.__portalTraced) return;
  prototype.__portalTraced = true;
  const link = prototype.linkProgram;
  const get = prototype.getProgramParameter;
  let failures = 0;
  let links = 0;
  prototype.linkProgram = function(program) {
    const result = link.call(this, program);
    const linked = get.call(this, program, this.LINK_STATUS);
    if (++links <= 2) (Module.printErr || console.error)('[portal-gl-first] ' + linked);
    if (!linked && failures++ < 12) {
      (Module.printErr || console.error)('[portal-gl-link] ' + JSON.stringify({
        linked, log: this.getProgramInfoLog(program), error: this.getError(),
        shaders: this.getAttachedShaders(program).map(shader => ({
          compiled: this.getShaderParameter(shader, this.COMPILE_STATUS),
          log: this.getShaderInfoLog(shader), source: this.getShaderSource(shader)
        }))
      }));
    }
    return result;
  };
}
if (typeof WebGL2RenderingContext !== 'undefined') tracePortalGL(WebGL2RenderingContext.prototype);
if (typeof OffscreenCanvas !== 'undefined') {
  const getContext = OffscreenCanvas.prototype.getContext;
  OffscreenCanvas.prototype.getContext = function(...args) {
    const gl = getContext.apply(this, args);
    if (gl && args[0] === 'webgl2') {
      tracePortalGL(Object.getPrototypeOf(gl));
      (Module.printErr || console.error)('[portal-gl-context] WebGL2 traced');
    }
    return gl;
  };
}
