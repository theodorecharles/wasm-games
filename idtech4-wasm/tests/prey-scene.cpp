#include <cassert>
struct idPlayer {
  bool privateCamera = false;
  bool humanHead = true;
  bool GetPrivateCameraView() const { return privateCamera; }
  bool IsType(int) const { return humanHead; }
};
struct hhPlayer : idPlayer {
  static constexpr int Type = 1;
  bool cinematic = false;
  bool InCinematic() const { return cinematic; }
} player;
struct Game {
  bool inCinematic = false;
  idPlayer* local = &player;
  idPlayer* GetLocalPlayer() { return local; }
} gameLocal;
struct Session {
  bool gui = false, map = false;
  bool IsGUIActive() const { return gui; }
  bool IsMapSpawned() const { return map; }
} sessLocal;
struct Console {
  bool open = false;
  bool Active() const { return open; }
} shell, *console = &shell;

#include "prey-scene.h"

int main() {
  assert(PREYWASM_CurrentBrowserState() == 0);
  sessLocal.map = true;
  player.privateCamera = player.cinematic = true;
  if (PREYWASM_CurrentBrowserState() != 5) return 17;
  sessLocal.gui = true;
  assert(PREYWASM_CurrentBrowserState() == 2);
  shell.open = true;
  assert(PREYWASM_CurrentBrowserState() == 3);
  sessLocal.gui = shell.open = false;
  player.privateCamera = false;
  assert(PREYWASM_CurrentBrowserState() == 5);
  player.cinematic = false;
  assert(PREYWASM_CurrentBrowserState() == 1);
  player.privateCamera = true;
  assert(PREYWASM_CurrentBrowserState() == 5);
  player.privateCamera = false;
  player.cinematic = true;
  player.humanHead = false;
  assert(PREYWASM_CurrentBrowserState() == 1);
  gameLocal.local = nullptr;
  assert(PREYWASM_CurrentBrowserState() == 6);
  gameLocal.inCinematic = true;
  assert(PREYWASM_CurrentBrowserState() == 5);
}
