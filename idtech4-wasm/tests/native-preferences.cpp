#include <cassert>
#include <cstring>
#include <map>
#include <string>

struct Cvars {
  std::map<std::string, int> ints;
  std::string name;
  void SetCVarString(const char* key, const char* value) {
    assert(std::string(key) == "ui_name");
    name = value;
  }
  void SetCVarInteger(const char* key, int value) { ints[key] = value; }
} cvars, *cvarSystem = nullptr;

const char* nextPlayer = "Browser Marine";
#define EMSCRIPTEN_KEEPALIVE
// The actual generated JavaScript callbacks run in test-native-capture.mjs.
#define EM_ASM(...) std::strcpy(player, nextPlayer)
#include "native-preferences.h"

int main() {
  assert(!ID4WASM_BrowserPreferences(2));
  cvarSystem = &cvars;
  assert(!ID4WASM_BrowserPreferences(4) && !ID4WASM_BrowserPreferences(0));
  assert(cvars.name.empty() && cvars.ints.empty());
  for (const int level : {1, 3, 2, 3, 1, 2}) {
    assert(ID4WASM_BrowserPreferences(level));
    assert(cvars.name == nextPlayer);
    assert(cvars.ints.size() == 3);
    assert(cvars.ints.at("com_machineSpec") == level);
    assert(cvars.ints.at("r_skipBump") == (level == 1));
    assert(cvars.ints.at("image_anisotropy") == (level == 1 ? 1 : level == 2 ? 4 : 8));
    nextPlayer = "New name";
  }
}
