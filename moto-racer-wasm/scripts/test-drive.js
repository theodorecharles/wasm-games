// Loaded only by the optional, local /?ride=1 run. No screen or mic capture.
export function drive({canvas, audio, gain, notify}) {
  // Keep the recording track stable as the real render target resizes.
  const output = document.createElement('canvas');
  output.width=1280;
  output.height=720;
  const ctx = output.getContext('2d',{alpha:false});
  const paint = () => {
    const scale = Math.min(output.width/canvas.width,output.height/canvas.height);
    const w=canvas.width*scale, h=canvas.height*scale;
    ctx.fillStyle = '#000';
    ctx.fillRect(0,0,1280,720);
    ctx.drawImage(canvas,(1280-w)/2,(720-h)/2,w,h);
    const info = document.querySelector('#stats');
    if (!info.hidden) {
      ctx.fillStyle = '#000b';
      ctx.fillRect(10,682,245,31);
      ctx.fillStyle='#fff';
      ctx.font='18px monospace';
      ctx.fillText(info.textContent,18,704);
    }
  };
  const interval = setInterval(paint,1000/30);
  const stream = output.captureStream(30);
  const tap = audio.createMediaStreamDestination();
  gain.connect(tap);
  stream.addTrack(tap.stream.getAudioTracks()[0]);
  const recorder = new MediaRecorder(stream, {
    mimeType: 'video/webm;codecs=vp8,opus', videoBitsPerSecond: 3900000
  });
  const chunks = [];
  recorder.ondataavailable = e => { if (e.data.size) chunks.push(e.data); };
  recorder.onstop = async () => {
    clearInterval(interval);
    gain.disconnect(tap);
    for (const track of stream.getTracks()) track.stop();
    try {
      const response = await fetch('/playtest.webm', {
        method: 'POST', body: new Blob(chunks, {type: 'video/webm'})
      });
      if (!response.ok) throw Error('Could not write the local recording');
      notify('Test complete. You have control.');
    } catch (error) { notify(error.message); }
  };
  recorder.start(1000);
  function press(ms, code, duration = 125) {
    for (const [name, delay] of [['keydown', ms], ['keyup', ms + duration]]) {
      setTimeout(() => canvas.dispatchEvent(new KeyboardEvent(name, {
        code, bubbles: true, cancelable: true
      })), delay);
    }
  }
  press(1150, 'Escape');
  press(3550, 'Enter');
  press(5550, 'Enter');
  press(7550, 'ArrowLeft');
  press(8050, 'Enter');
  press(9750, 'ArrowUp');
  press(10100, 'ArrowUp');
  press(10600, 'Enter');
  for (const ms of [12200, 12550, 12900]) press(ms, 'ArrowUp');
  press(13400, 'Enter');
  press(15000, 'ArrowDown');
  press(15350, 'ArrowDown');
  press(15850, 'Enter');
  press(18500, 'ArrowUp', 14200);
  press(27800, 'ArrowLeft', 90);
  press(28800, 'ArrowRight', 110);
  press(33400, 'Escape');
  setTimeout(() => recorder.stop(), 35000);
}
