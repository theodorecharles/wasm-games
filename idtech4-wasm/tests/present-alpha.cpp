#include <algorithm>
#include <array>
#include <cstdio>
#include <cstring>

using GLfloat = float;
using GLboolean = unsigned char;
enum { GL_SCISSOR_TEST, GL_COLOR_CLEAR_VALUE, GL_COLOR_WRITEMASK, GL_COLOR_BUFFER_BIT };
static std::array<std::array<float, 4>, 16> pixels;
static float clearColor[4];
static GLboolean colorMask[4];
static bool scissor;
static bool swapped;
static struct { bool GetBool() const { return false; } } r_finish;
static GLboolean qglIsEnabled(int) { return scissor; }
static void qglGetFloatv(int, float *out) { std::copy(clearColor, clearColor + 4, out); }
static void qglGetBooleanv(int, GLboolean *out) { std::copy(colorMask, colorMask + 4, out); }
static void qglDisable(int) { scissor = false; }
static void qglEnable(int) { scissor = true; }
static void qglColorMask(GLboolean r, GLboolean g, GLboolean b, GLboolean a) {
  colorMask[0] = r; colorMask[1] = g; colorMask[2] = b; colorMask[3] = a;
}
static void qglClearColor(float r, float g, float b, float a) {
  clearColor[0] = r; clearColor[1] = g; clearColor[2] = b; clearColor[3] = a;
}
static void qglClear(int) {
  for (int i = 0; i < 16; ++i) {
    if (scissor && i != 5 && i != 6 && i != 9 && i != 10) continue;
    for (int c = 0; c < 4; ++c) if (colorMask[c]) pixels[i][c] = clearColor[c];
  }
}
static void qglFinish() {}
static void GLimp_SwapBuffers() { swapped = true; }

#include "present-alpha-production.h"

int main() {
  int failures = 0, cases = 0;
  for (int clipped = 0; clipped < 2; ++clipped) {
    for (int clearAlpha = 0; clearAlpha < 2; ++clearAlpha) {
      for (int mask = 0; mask < 16; ++mask) {
        ++cases; swapped = false; scissor = clipped;
        qglClearColor(.2f, .4f, .6f, clearAlpha);
        qglColorMask(mask & 1, (mask >> 1) & 1, (mask >> 2) & 1, (mask >> 3) & 1);
        for (int i = 0; i < 16; ++i) pixels[i] = {{i / 16.0f, .3f, .7f, (i % 3) / 2.0f}};
        const auto before = pixels;
        float previousClear[4]; std::copy(clearColor, clearColor + 4, previousClear);
        GLboolean previousMask[4]; std::copy(colorMask, colorMask + 4, previousMask);
        RB_SwapBuffers(nullptr);
        bool ok = swapped && scissor == bool(clipped) &&
          std::equal(clearColor, clearColor + 4, previousClear) &&
          std::equal(colorMask, colorMask + 4, previousMask);
        for (int i = 0; i < 16; ++i) {
          ok = ok && pixels[i][3] == 1.0f;
          for (int c = 0; c < 3; ++c) ok = ok && pixels[i][c] == before[i][c];
        }
        if (!ok) ++failures;
      }
    }
  }
  std::printf("{\"cases\":%d,\"failures\":%d}\n", cases, failures);
  return failures ? 1 : 0;
}
