#include <emscripten/emscripten.h>
#include <SDL2/SDL.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

/* These events enter the normal engine event queue. SDL's DOM video driver
 * cannot install document or window callbacks inside a dedicated worker. */
EMSCRIPTEN_KEEPALIVE int cod2_push_input(int type, int a, int b, int c, int d) {
    SDL_Event event = {0};
    switch (type) {
    case 0:
        event.type = a ? SDL_KEYDOWN : SDL_KEYUP;
        event.key.state = a ? SDL_PRESSED : SDL_RELEASED;
        event.key.keysym.sym = b;
        event.key.repeat = c != 0;
        break;
    case 1:
        event.type = SDL_MOUSEMOTION;
        event.motion.x = a;
        event.motion.y = b;
        event.motion.xrel = c;
        event.motion.yrel = d;
        break;
    case 2:
        event.type = a ? SDL_MOUSEBUTTONDOWN : SDL_MOUSEBUTTONUP;
        event.button.state = a ? SDL_PRESSED : SDL_RELEASED;
        event.button.button = b;
        event.button.x = c;
        event.button.y = d;
        break;
    case 3:
        event.type = SDL_MOUSEWHEEL;
        event.wheel.y = a;
        break;
    case 4:
        if (a < 32 || a > 126) return -1;
        event.type = SDL_TEXTINPUT;
        event.text.text[0] = (char)a;
        break;
    default:
        return -1;
    }
    return SDL_PushEvent(&event);
}

EM_JS(void, Cod2_ReadCanvasSize, (int *width, int *height), {
    const canvas = Module['canvas'];
    if (!canvas || !canvas.width || !canvas.height) throw new Error('Invalid renderer dimensions');
    HEAP32[width >>> 2] = canvas.width;
    HEAP32[height >>> 2] = canvas.height;
});

EM_JS(int, Cod2_ConfigureCanvas, (int width, int height), {
    const handle = Module['cod2Context'];
    const target = Module['canvas'];
    if (!handle || !target || width < 1 || height < 1 ||
        !GL.makeContextCurrent(handle) || GL.currentContext.GLctx.isContextLost()) return 0;
    if (target.width !== width) target.width = width;
    if (target.height !== height) target.height = height;
    const gl = GL.currentContext.GLctx;
    gl.viewport(0, 0, width, height);
    if (gl.drawingBufferWidth !== width || gl.drawingBufferHeight !== height) return 0;
    if (Module['onVideoMode']) Module['onVideoMode'](width, height);
    return handle;
});

EM_JS(void, Cod2_ReportFrame, (int state), {
    if (Module['onGameFrame']) Module['onGameFrame'](state);
});

extern void gl4es_glFlush(void);
extern void initialize_gl4es(void);
static unsigned presented_frames;

void *Cod2_CreateContext(int width, int height) {
    int handle = Cod2_ConfigureCanvas(width, height);
    if (!handle) {
        fprintf(stderr, "[cod2-wasm] Unable to configure WebGL canvas %dx%d\n", width, height);
        return NULL;
    }
    fprintf(stderr, "[cod2-stage] Initializing GL4ES at %dx%d\n", width, height);
    initialize_gl4es();
    fprintf(stderr, "[cod2-stage] Creating the rendering device\n");
    if (SDL_InitSubSystem(SDL_INIT_EVENTS) < 0) {
        fprintf(stderr, "[cod2-wasm] SDL event initialization failed: %s\n", SDL_GetError());
        return NULL;
    }
    return (void *)(uintptr_t)handle;
}

void Cod2_Present(void) {
    gl4es_glFlush();
    ++presented_frames;
}

void Cod2_FrameCompleted(int state) {
    /* A present during the initial device clear is insufficient evidence
     * that a subsequent engine frame reached the presentation path. */
    if (presented_frames) Cod2_ReportFrame(state);
    presented_frames = 0;
}

void Cod2_FrameBegin(void) {
    presented_frames = 0;
}

/* Single reusable upload target for the native video render command. Preserve
 * GL4ES bindings. RoQ scan lines run downwards, WebGL coordinates run upwards. */
EM_JS(void, Cod2_StretchRaw, (int x, int y, int w, int h, int cols, int rows, const unsigned char *rgba, int dirty), {
    const gl = GL.currentContext.GLctx;
    const bytes = cols * rows * 4;
    if (!rgba || !bytes || cols <= 0 || rows <= 0 || w <= 0 || h <= 0 ||
        rgba + bytes > HEAPU8.length) throw new Error('Invalid video upload');
    const restoreRead = gl.getParameter(gl.READ_FRAMEBUFFER_BINDING);
    const restoreDraw = gl.getParameter(gl.DRAW_FRAMEBUFFER_BINDING);
    const restoreTexture = gl.getParameter(gl.TEXTURE_BINDING_2D);
    const scissor = gl.isEnabled(gl.SCISSOR_TEST);
    const flip = gl.getParameter(gl.UNPACK_FLIP_Y_WEBGL);
    let target = Module['cod2Raw'];
    if (!target) {
        target = Module['cod2Raw'] = { texture: gl.createTexture(), fbo: gl.createFramebuffer() };
        if (!target.texture || !target.fbo) throw new Error('Video target allocation failed');
    }
    try {
        gl.bindFramebuffer(gl.READ_FRAMEBUFFER, target.fbo);
        gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER, null);
        gl.bindTexture(gl.TEXTURE_2D, target.texture);
        if (scissor) gl.disable(gl.SCISSOR_TEST);
        if (flip) gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false);
        if (target.cols !== cols || target.rows !== rows) {
            gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
            gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, cols, rows, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
            gl.framebufferTexture2D(gl.READ_FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, target.texture, 0);
            if (gl.checkFramebufferStatus(gl.READ_FRAMEBUFFER) !== gl.FRAMEBUFFER_COMPLETE)
                throw new Error('Incomplete video target');
            target.cols = cols;
            target.rows = rows;
            dirty = 1;
        }
        if (dirty) gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, cols, rows, gl.RGBA, gl.UNSIGNED_BYTE,
                                    HEAPU8.subarray(rgba, rgba + bytes));
        const top = gl.drawingBufferHeight - y;
        gl.blitFramebuffer(0, 0, cols, rows, x, top, x + w, top - h, gl.COLOR_BUFFER_BIT, gl.LINEAR);
    } finally {
        if (flip) gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, true);
        if (scissor) gl.enable(gl.SCISSOR_TEST);
        gl.bindTexture(gl.TEXTURE_2D, restoreTexture);
        gl.bindFramebuffer(gl.READ_FRAMEBUFFER, restoreRead);
        gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER, restoreDraw);
    }
});
