// IDBFS reconciles an entire mount. Running two reconciliations concurrently can
// let an older snapshot replace a newer one. Keep one writer per game instance.
export function createSaveQueue(fs, {onError, onSaved, delay = 120} = {}) {
  let timer, pending;
  let changed = 0, saved = 0;

  async function write() {
    while (saved < changed) {
      const revision = changed;
      await new Promise((resolve, reject) => {
        fs.syncfs(false, error => error ? reject(error) : resolve());
      });
      saved = revision;
    }
  }

  function flush() {
    clearTimeout(timer);
    if (pending) return pending;
    if (changed === saved) return Promise.resolve();
    pending = write().then(
      () => {
        pending = undefined;
        if (changed !== saved) return flush();
        onSaved?.();
      },
      error => {
        pending = undefined;
        onError?.(error);
        throw error;
      }
    );
    return pending;
  }

  function background() {
    // Surface the error through onError and keep this revision for a retry.
    flush().catch(() => {});
  }

  function mark() {
    ++changed;
    if (pending) return;
    clearTimeout(timer);
    timer = setTimeout(background, delay);
  }

  return {mark, flush, background};
}
