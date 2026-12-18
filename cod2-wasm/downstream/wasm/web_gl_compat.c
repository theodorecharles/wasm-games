#include "web_gl_compat.h"

#include <assert.h>

/* rb_backend uses exactly one global query and spins on it before yielding.
 * In a browser the event loop cannot advance a WebGL fence in that loop.
 * Finish the submitted commands synchronously and track the completed name. */
static unsigned nextFence;
static unsigned completedFence;

void glGenFencesAPPLE(int count, unsigned *names) {
  for (int i = 0; i < count; ++i) {
    if (!++nextFence) ++nextFence;
    names[i] = nextFence;
  }
}

void glSetFenceAPPLE(unsigned name) {
  assert(name != 0);
  glFinish();
  completedFence = name;
}

int glTestFenceAPPLE(unsigned name) {
  return name != 0 && completedFence == name;
}

void glDeleteFencesAPPLE(int count, const unsigned *names) {
  for (int i = 0; i < count; ++i) {
    if (completedFence == names[i]) completedFence = 0;
  }
}
