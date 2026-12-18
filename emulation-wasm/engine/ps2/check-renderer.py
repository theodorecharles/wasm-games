#!/usr/bin/env python3
"""Test the actual Play! draw-pass texture bindings without a GL context."""
import argparse
from pathlib import Path
import subprocess
import tempfile

HARNESS = r"""
#include <algorithm>
#include <cstdio>
// SCALE_POLICY
enum { GL_TEXTURE0, GL_TEXTURE1, GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER,
       GL_TEXTURE_MAG_FILTER, GL_TEXTURE_WRAP_S, GL_TEXTURE_WRAP_T,
       GL_NEAREST, GL_CLAMP_TO_EDGE };
constexpr unsigned GLSTATE_TEXTURE = 1;
unsigned m_validGlState;
struct {
    int texture0Handle, texture1Handle;
    int texture0MinFilter, texture0MagFilter, texture0WrapS, texture0WrapT;
} m_renderState;
int unit, bound[2], params[2], errors, binds;
void glActiveTexture(int n) { unit = n; }
void glBindTexture(int, int handle) { bound[unit] = handle; ++binds; }
void glTexParameteri(int, int, int) {
    if (!bound[unit]) ++errors;
    ++params[unit];
}
void bindTextures() {
    // DRAW_PASS
}
int main() {
    bool ok = true;
    ok &= safeScale(2, 4096, 4096, 4096, 4096) == 2;
    ok &= safeScale(1, 8192, 8192, 8192, 8192) == 1;
    ok &= safeScale(8, 8192, 8192, 8192, 8192) == 1;
    for (int i = 0; i < 4; ++i) {
        int limits[] = {8192, 8192, 8192, 8192};
        limits[i] = 2048;
        ok &= safeScale(2, limits[0], limits[1], limits[2], limits[3]) == 1;
    }
    std::printf("Native and 2x profiles with constrained GPU fallback: %s\n", ok ? "passed" : "failed");
    for (unsigned mask = 0; mask != 4; ++mask) {
        int tex = mask & 1 ? 11 : 0, palette = mask & 2 ? 21 : 0;
        m_renderState = {tex, palette, 1, 2, 3, 4};
        bound[0] = bound[1] = 99;
        params[0] = params[1] = errors = binds = m_validGlState = 0;
        bindTextures();
        bindTextures();  // cached state must avoid redundant calls
        std::printf("handles %d,%d: %d,%d parameters, %d unbound errors\n",
                    tex, palette, params[0], params[1], errors);
        ok &= !errors && binds == 2 && bound[0] == tex && bound[1] == palette &&
              params[0] == (tex ? 4 : 0) && params[1] == (palette ? 4 : 0);
    }
    return ok ? 0 : 1;
}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('play', type=Path, help='path to the patched Play! sources')
    source = parser.parse_args().play / 'Source/gs/GSH_OpenGL/GSH_OpenGL.cpp'
    code = source.read_text()
    draw = code.index('void CGSH_OpenGL::DoRenderPass()')
    begin = code.index('if((m_validGlState & GLSTATE_TEXTURE) == 0)', draw)
    end = code.index('if((m_validGlState & GLSTATE_FRAMEBUFFER) == 0)', begin)
    host = Path(__file__).with_name('play-host.cpp').read_text()
    policy = host[host.index('unsigned safeScale('):host.index('void configureScale(')]
    test_code = HARNESS.replace('// DRAW_PASS', code[begin:end]).replace('// SCALE_POLICY', policy)
    with tempfile.TemporaryDirectory() as folder:
        test = Path(folder) / 'texture-check'
        subprocess.run(['c++', '-std=c++17', '-x', 'c++', '-', '-o', test],
                       input=test_code, check=True, text=True)
        raise SystemExit(subprocess.run([test]).returncode)


if __name__ == '__main__':
    main()
