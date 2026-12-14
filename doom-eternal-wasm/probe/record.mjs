// The live diagnostic surface is the only source of the optional recording.
export async function record() {
  const canvas = document.createElement('canvas');
  canvas.width = 1280;
  canvas.height = 720;
  canvas.style.cssText = 'display:block;width:min(100vw,177.777vh);height:auto';
  document.querySelector('main').style.position = 'absolute';
  document.querySelector('main').style.clipPath = 'inset(100%)';
  document.body.appendChild(canvas);
  const ctx = canvas.getContext('2d', {alpha:false});
  const rows = Array.from(document.querySelectorAll('li'));
  const start = performance.now();
  const stream = canvas.captureStream(24);
  const recorder = new MediaRecorder(stream, {mimeType:'video/webm;codecs=vp8', videoBitsPerSecond:2700000});
  const parts = [];
  recorder.ondataavailable = ({data}) => { if (data.size) parts.push(data); };
  let frame;
  function draw(now) {
    const time = Math.max(0, (now - start) / 1000);
    const completed = rows.filter(r => r.dataset.state === 'Pass').length;
    const accent = '#ffab74';
    const primary = '#faf5ef';
    const muted = '#b0b5be';
    const text = (s, x, y, font, color, width = 1100) => {
      ctx.font = font;
      ctx.fillStyle = color;
      ctx.fillText(s, x, y, width);
    };
    ctx.fillStyle = '#14171c';
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.fillStyle = accent;
    ctx.fillRect(64, 49, 6, 23);
    text('DOOM ETERNAL    /    BROWSER DIAGNOSTICS', 86, 68, 'bold 21px monospace', accent);
    text(time.toFixed(1) + ' s', 1123, 69, '22px monospace', muted);
    text('Asset streaming', 61, 141, 'bold 58px sans-serif', primary);
    text(document.querySelector('main').dataset.source || 'Synthetic data   ·   Wasm64 and WebGPU   ·   Linux', 66, 181, '24px sans-serif', muted);
    ctx.fillStyle = '#2f343e';
    ctx.fillRect(64, 212, 1152, 5);
    ctx.fillStyle = accent;
    ctx.fillRect(64, 212, completed * 288, 5);
    rows.forEach((row, i) => {
      const y = 245 + 88*i;
      const state = row.dataset.state || 'Waiting';
      const color = ({Running:accent, Pass:'#92e5be', Failed:'#ff927e'})[state] || muted;
      text('0' + (i+1), 64, y+21, '21px monospace', color);
      text(row.querySelector('div').firstChild.textContent, 133, y+21, 'bold 25px sans-serif', primary);
      text(row.querySelector('small').textContent, 133, y+51, '20px sans-serif', muted, 872);
      text(state.toUpperCase(), 1095, y+34, 'bold 23px monospace', color);
      ctx.fillStyle = '#333942';
      ctx.fillRect(64, y+70, 1152, 1);
    });
    text(document.querySelector('#status').textContent, 64, 652, 'bold 27px sans-serif', primary);
    text(completed + ' / 4 passed', 1018, 652, '24px monospace', muted);
    frame = requestAnimationFrame(draw);
  }
  draw(start);
  recorder.start(500);
  return async function finish() {
    const completed = new Promise((resolve, reject) => {
      recorder.onstop = resolve;
      recorder.onerror = e => reject(e.error);
    });
    recorder.stop();
    await completed;
    cancelAnimationFrame(frame);
    stream.getTracks().forEach(t => t.stop());
    const reply = await fetch('/clip', {method:'POST', body:new Blob(parts, {type:'video/webm'})});
    if (!reply.ok) throw Error('The clip did not reach the test runner');
  };
}
