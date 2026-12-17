import { openGameArchive } from './owner-archive.js';

// The engine has no movie decoder. Play only the verified introductory movie
// in the mounted game data, without publishing a separate media URL.
const movieSha = 'f778bed59c274d8477416fff74bb631a22283a370aa9fe03d815142194078df5';

async function readOwnerIntro(ownerData) {
  const archive = await openGameArchive(ownerData, 'valve');
  const output = await archive?.read('media/valve.webm');
  if (!output) return null;
  const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', output));
  if (Array.from(hash, byte => byte.toString(16).padStart(2, '0')).join('') !== movieSha)
    throw new Error('Unexpected intro content');
  return new Blob([output], { type: 'video/webm' });
}

export async function playOwnerIntro(context, ownerData) {
  const loading = context.elements.loading;
  if (!loading || typeof DecompressionStream !== 'function' || !globalThis.crypto?.subtle) return false;
  const video = document.createElement('video');
  if (!video.canPlayType?.('video/webm; codecs="vp9, opus"')) return false;

  let url, timer;
  let finish;
  const overlay = document.createElement('div');
  const skip = document.createElement('button');
  const onKey = event => {
    if (event.key !== 'Escape') return;
    event.preventDefault();
    finish(true);
  };
  const onHide = () => finish(true);
  try {
    const movie = await readOwnerIntro(ownerData);
    if (!movie) return false;
    url = URL.createObjectURL(movie);
    const completion = new Promise(resolve => { finish = resolve; });

    overlay.style.cssText = 'position:fixed;inset:0;background:#000;z-index:20';
    video.style.cssText = 'width:100%;height:100%;object-fit:contain';
    video.playsInline = true;
    video.setAttribute('aria-label', 'Opening video');
    skip.type = 'button';
    skip.textContent = 'Skip intro';
    skip.style.cssText = 'position:absolute;top:1rem;right:1rem;cursor:pointer;padding:.5rem 1rem';
    overlay.append(video, skip);
    skip.onclick = () => finish(true);
    video.onended = () => finish(true);
    video.onerror = () => finish(false);
    window.addEventListener('keydown', onKey, true);
    window.addEventListener('pagehide', onHide);
    video.src = url;
    loading.append(overlay);
    skip.focus({ preventScroll: true });
    // This movie lasts 10.024 seconds. Never block launch on autoplay or a
    // decoder stall. Leave native diagnostics intact if playback fails.
    // A manual start after rejected autoplay still needs the full
    // playback interval. Keep a bounded wait for a stalled player.
    function watch() {
      clearTimeout(timer);
      timer = setTimeout(() => finish(false), 15000);
    }
    // Rebuffering can fire playing repeatedly. Only the first actual start
    // renews the deadline so a broken stream cannot postpone launch forever.
    video.onplaying = () => {
      video.onplaying = null;
      watch();
    };
    watch();
    video.play().catch(error => {
      if (error.name === 'NotAllowedError') video.controls = true;
      else finish(false);
    });
    const played = await completion;
    if (!played) context.log('Opening video unavailable. Continuing startup.');
    return played;
  } catch (error) {
    context.log('Opening video unavailable: ' + error.message);
    return false;
  } finally {
    clearTimeout(timer);
    window.removeEventListener('keydown', onKey, true);
    window.removeEventListener('pagehide', onHide);
    video.onplaying = video.onended = video.onerror = skip.onclick = null;
    if (url) {
      video.pause();
      video.removeAttribute('src');
      video.load();
      URL.revokeObjectURL(url);
    }
    overlay.remove();
  }
}
