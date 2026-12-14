// The engine issues blocking reads. Keep network I/O on a dedicated worker.
let state, bytes;
onmessage = ({data}) => {
  if (data.shared) {
    state = new Int32Array(data.shared, 0, 1);
    bytes = new Uint8Array(data.shared, 4);
    postMessage('ready');
    return;
  }
  const {id, size, start, length} = data;
  try {
    const req = new XMLHttpRequest();
    req.open('GET', '/file/' + id, false);
    req.responseType = 'arraybuffer';
    req.setRequestHeader('Range', 'bytes=' + start + '-' + (start + length - 1));
    req.send();
    if (req.status === 409) {
      Atomics.store(state, 0, -2);
      return;
    }
    const expected = 'bytes ' + start + '-' + (start + length - 1) + '/' + size;
    if (req.status !== 206 || req.getResponseHeader('Content-Range') !== expected ||
        req.response.byteLength !== length) throw Error('Incomplete block');
    bytes.set(new Uint8Array(req.response));
    Atomics.store(state, 0, 1);
  } catch {
    Atomics.store(state, 0, -1);
  }
};
