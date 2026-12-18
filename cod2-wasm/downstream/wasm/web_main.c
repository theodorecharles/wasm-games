#include <stdio.h>
#include <string.h>

#include "common_types.h"
#include <emscripten/emscripten.h>

/* The framework owns the loading panel. The old Carbon splash and idle
 * callbacks publish progress through the module without creating a window. */
EM_JS(void, Cod2_LoadProgress, (void), {
  const now = performance.now();
  if (Module['lastLoadProgress'] === undefined || now - Module['lastLoadProgress'] >= 200) {
    Module['lastLoadProgress'] = now;
    if (typeof Module['setStatus'] === 'function') Module['setStatus']('Loading game data…');
  }
});

extern int WinMain(HINSTANCE instance, HINSTANCE previous, LPSTR commandLine, int show);

int main(int argc, char **argv) {
  static char commandLine[4096];
  int i;
  for (i = 1; i < argc; ++i) {
    size_t used = strlen(commandLine);
    size_t needed = strlen(argv[i]) + (used ? 1 : 0);
    if (used + needed + 1 >= sizeof(commandLine)) {
      fprintf(stderr, "[cod2-wasm] command line exceeds %zu bytes\n", sizeof(commandLine));
      return 1;
    }
    if (used) strcat(commandLine, " ");
    strcat(commandLine, argv[i]);
  }
  fprintf(stdout, "[cod2-wasm] starting reconstructed native multiplayer client\n");
  return WinMain(0, 0, commandLine, 0);
}
