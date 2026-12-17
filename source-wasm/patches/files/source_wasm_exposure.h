#ifndef SOURCE_WASM_EXPOSURE_H
#define SOURCE_WASM_EXPOSURE_H

#include <math.h>
#ifdef __EMSCRIPTEN__
#include <emscripten.h>
#endif

namespace SourceWasmExposure
{
    enum { Width = 128, Height = 72 };

    // Both Source algorithms consume linear RGB with a final catch-all
    // range. Reuse their thresholds, including Lost Coast's logarithmic ones.
    template <class Entry>
    inline void Count(Entry *bins, int ranges, const unsigned char *rgba, int pixels)
    {
        static float linear[256];
        if (linear[255] == 0.0f) {
            for (int i = 0; i < 256; ++i) {
                const float v = i / 255.0f;
                linear[i] = v <= 0.04045f ? v / 12.92f : powf((v + 0.055f) / 1.055f, 2.4f);
            }
        }
        for (int i = 0; i < ranges; ++i) {
            bins[i].m_npixels = pixels;
            bins[i].m_npixels_in_range = 0;
        }
        for (int i = 0; i < pixels; ++i) {
            const unsigned char *p = rgba + 4 * i;
            const float y = 0.2125f * linear[p[0]] + 0.7154f * linear[p[1]] + 0.0721f * linear[p[2]];
            int b = 0;
            while (b < ranges - 2 && y >= bins[b].m_max_lum) ++b;
            ++bins[b].m_npixels_in_range;
        }
        bins[ranges - 1].m_npixels_in_range = pixels;
    }

#ifdef __EMSCRIPTEN__
    // WebGL 2 occlusion queries only tell us whether a range is occupied.
    // Sample the same area before bloom on the game worker. Keep the copy
    // sRGB throughout the blit, then decode the tiny snapshot in Count.
    inline bool Read(unsigned char *out, float centerX, float centerY)
    {
        return EM_ASM_INT({
            const gl = typeof GLctx !== 'undefined' ? GLctx : Module['ctx'];
            if (!gl || !gl.fenceSync || gl.isContextLost()) {
                Module['sourceExposure'] = null;
                return 0;
            }
            const w = $1;
            const h = $2;
            const now = performance.now();
            let state = Module['sourceExposure'];
            if (!state || state.gl !== gl) {
                state = ({gl: gl, next: 0, pixels: new Uint8Array(w*h*4)});
                Module['sourceExposure'] = state;
            }

            // One outstanding read. A zero timeout keeps the game moving
            // while the GPU is busy. Discard old samples after a long pause.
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
                    HEAPU8.set(state.pixels, $0 >>> 0);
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
            const dx = (vp[2] * (1 - $3) * 0.5) | 0;
            const dy = (vp[3] * (1 - $4) * 0.5) | 0;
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
                gl.blitFramebuffer(vp[0]+dx, vp[1]+dy, vp[0]+vp[2]-dx, vp[1]+vp[3]-dy,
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
        }, out, Width, Height, centerX, centerY) != 0;
    }
#endif
}
#endif
