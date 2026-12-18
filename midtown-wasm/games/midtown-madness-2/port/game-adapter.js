(() => {
  'use strict';
  let launch, session;
  globalThis.WasmGameAdapter = Object.freeze({
    start(context) {
      if (!launch) {
        launch = import('./framework.mjs').then(module => module.mount(context)).then(result => {
          session = result;
        }).catch(error => {
          launch = null;
          throw error;
        });
      }
      return launch;
    },
    readEngineState() { return session?.host.engine; },
    resize(detail) { session?.host.resize(detail); },
    controllerFrame(detail) { session?.host.controller(detail.gamepad); },
    controllerChanged() { session?.host.controller(null); },
    preferencesChanged(values) { session?.host.preferences(values); },
    contextLost() { session?.panel?.contextLost(); },
    contextRestored() { session?.panel?.contextRestored(); },
  });
})();
