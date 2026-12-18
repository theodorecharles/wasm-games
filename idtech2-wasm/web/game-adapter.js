(() => {
  'use strict';

  const delegates = Object.freeze({
    quake: '/adapters/quake.js',
    quake2: '/adapters/quake2.js?v=20260821-expansions5',
    'quake2-xatrix': '/adapters/quake2.js?v=20260821-expansions5',
    'quake2-rogue': '/adapters/quake2.js?v=20260821-expansions5'
  });
  let delegate = null;
  let delegatePromise = null;
  let launchGesture = null;
  let joining = false;

  function loadScript(source) {
    return new Promise((resolve, reject) => {
      const script = document.createElement('script');
      script.src = globalThis.WasmGameFramework.publicUrl(source);
      script.onload = resolve;
      script.onerror = () => reject(new Error(`Could not load id Tech 2 adapter ${source}.`));
      document.head.appendChild(script);
    });
  }

  async function loadDelegate(context) {
    if (delegate) return delegate;
    if (delegatePromise) return delegatePromise;
    const source = delegates[context.variant];
    if (!source) throw new Error(`Unsupported id Tech 2 variant: ${context.variant}.`);
    delegatePromise = (async () => {
      await loadScript(source);
      const selected = globalThis.WasmGameAdapter;
      if (!selected || selected === familyAdapter || typeof selected.start !== 'function') {
        throw new Error(`${source} did not register a native engine adapter.`);
      }
      delegate = selected;
      globalThis.WasmGameAdapter = familyAdapter;
      return delegate;
    })();
    try { return await delegatePromise; }
    catch (error) {
      globalThis.WasmGameAdapter = familyAdapter;
      delegatePromise = null;
      throw error;
    }
  }

  const familyAdapter = Object.freeze({
    async init(context) {
      const selected = await loadDelegate(context);
      await selected.init?.(context);
      // Only dedicated launches bypass a native menu. Keep their trusted
      // gesture through form submission, before loading any large PAK files.
      context.elements?.form?.addEventListener('click', event => {
        const direct = event.target?.id === 'join-deathmatch' ||
          (event.target === context.elements.play && ['quake2-xatrix', 'quake2-rogue'].includes(context.variant));
        launchGesture = direct && event.isTrusted ? { event, expires: performance.now() + 500 } : null;
      }, true);
      context.elements?.canvas?.ownerDocument?.addEventListener('keydown', event => {
        if (event.key === 'Escape') joining = false;
      }, true);
    },
    async start(context) {
      const gesture = launchGesture;
      launchGesture = null;
      try {
        if (gesture && performance.now() <= gesture.expires) {
          joining = true;
          // The framework keeps the capture target visible under its overlay.
          context.showLoading();
          context.setEngineState('loading', { capture: true, event: gesture.event });
        }
        const selected = delegate || await loadDelegate(context);
        return await selected.start(context);
      } finally {
        joining = false;
      }
    },
    readEngineState(context) {
      if (joining) return 'loading';
      return delegate?.readEngineState?.(context) || 'launcher';
    },
    readCaptureIntent(context) {
      return joining || delegate?.readCaptureIntent?.(context) === true;
    },
    resize(detail, context) { return delegate?.resize?.(detail, context); },
    captureLost(detail, context) { return delegate?.captureLost?.(detail, context); },
    inputCaptureChanged(captured, context) {
      return delegate?.inputCaptureChanged?.(captured, context);
    },
    controllerFrame(detail, context) {
      return delegate?.controllerFrame?.(detail, context);
    },
    controllerChanged(detail, context) {
      return delegate?.controllerChanged?.(detail, context);
    },
    pointerMove(detail, event, context) {
      return delegate?.pointerMove?.(detail, event, context);
    },
    pointerButton(detail, event, context) {
      return delegate?.pointerButton?.(detail, event, context);
    },
    preferencesChanged(values, context) {
      return delegate?.preferencesChanged?.(values, context);
    },
    contextLost(event, context) { return delegate?.contextLost?.(event, context); },
    contextRestored(event, context) { return delegate?.contextRestored?.(event, context); }
  });

  globalThis.WasmGameAdapter = familyAdapter;
})();
