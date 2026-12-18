// HUD and POPUP use the same 640 × 480 word and grapheme measurements.
import {briefingLayout} from './hud.mjs';

const MissionText = 7, Popup = 11, PopupScaleFX = 12;
const body = '500 20px "Trebuchet MS", Arial, sans-serif';
const label = '700 18px Arial, sans-serif';

export function createStoryText(ctx, localize) {
  let popup, mission;
  function reset() { popup = mission = null; }

  function consume(kind, id, effect) {
    if (kind === PopupScaleFX) {
      // CPopupText::Show reads ScaleFX names, never WAV paths. Keep the names
      // with the current item for a renderer with authored ScaleFX support.
      if (popup?.id === id && effect && popup.effects.length < 5) popup.effects.push(effect);
      return;
    }
    const text = id > 0 ? localize(id).trim() : '';
    if (kind === Popup) {
      // The SDK leaves GS_POPUP immediately if a localized string is empty.
      popup = text ? {id, page:0, pages:briefingLayout(ctx, text), effects:[]} : null;
    } else if (kind === MissionText) {
      // IC_MISSION_TEXT_ID 0 clears only this channel. Show complete lines for
      // readability while retaining Layout.txt's letter, line and fade timing.
      mission = null;
      if (!text) return;
      const lines = briefingLayout(ctx, text).flat();
      let elapsed = 0;
      const starts = lines.map((line, i) => {
        if (i) elapsed += .25;
        if (i > 1) elapsed += .5;
        const start = elapsed;
        elapsed += Array.from(line).length * .05;
        return start;
      });
      mission = {lines, starts, elapsed:0, duration:elapsed + 1 + 2, first:0};
    }
  }
  function tick(seconds) {
    if (!mission || popup) return;
    mission.elapsed += seconds;
    if (mission.elapsed >= mission.duration) { mission = null; return; }
    while (mission.starts[mission.first + 2] <= mission.elapsed) mission.first++;
  }
  function caption() {
    if (!mission) return null;
    return {lines:mission.lines.slice(mission.first, mission.first + 2),
      alpha:Math.min(1, (mission.duration - mission.elapsed) / 2)};
  }
  function action(name) {
    if (!popup) return;
    const last = popup.pages.length - 1;
    if (name === 'back' || name === 'pause') popup = null;
    else if (name === 'accept' || name === 'activate') {
      if (popup.page === last) popup = null;
      else popup.page++;
    } else if (name === 'left' || name === 'up') popup.page = Math.max(0, popup.page - 1);
    else if (name === 'right' || name === 'down') popup.page = Math.min(last, popup.page + 1);
  }
  function draw(gamepad, activateKey) {
    const zones = [];
    if (!popup) return zones;
    const {page, pages} = popup;
    const sx = ctx.canvas.width / 640, sy = ctx.canvas.height / 480;
    function box(x,y,w,h,color) {
      ctx.fillStyle = color;
      ctx.fillRect(x,y,w,h);
    }
    function button(index, x, width, key, title) {
      box(x, 400, width, 46, '#151c44');
      box(x+8, 408, 56, 30, '#ffebaa');
      ctx.fillStyle = '#151c44';
      ctx.textAlign = 'center';
      ctx.fillText(key, x+36, 424, 52);
      ctx.fillStyle = '#fff8e8';
      ctx.textAlign = 'left';
      ctx.fillText(title, x+74, 424, width-80);
      zones.push({kind:'popup',index,x:x*sx,y:400*sy,width:width*sx,height:46*sy});
    }
    ctx.save();
    try {
      ctx.setTransform(sx, 0, 0, sy, 0, 0);
      ctx.globalAlpha = 1;
      ctx.textBaseline = 'middle';
      ctx.textAlign = 'left';
      ctx.filter = 'none';
      ctx.shadowColor = 'transparent';
      box(0, 0, 640, 480, 'rgba(10,14,40,.66)');
      box(16, 32, 608, 348, 'rgba(14,20,50,.97)');
      box(16, 32, 8, 52, '#ff9977');
      ctx.fillStyle = '#ffebaa';
      ctx.font = 'italic 700 30px Georgia, serif';
      ctx.fillText(localize(605) || 'Intelligence', 36, 60, 440);
      ctx.font = label;
      ctx.textAlign = 'right';
      ctx.fillText((page+1) + ' / ' + pages.length, 604, 60);
      ctx.textAlign = 'left';
      ctx.font = body;
      ctx.fillStyle = '#fff';
      const lines = pages[page];
      lines.forEach((line, i) => ctx.fillText(line, 36, 340 - (lines.length - 1 - i) * 24, 568));
      ctx.font = label;
      button(0, 16, 190, gamepad ? 'B' : 'Esc', localize(46) || 'Close');
      if (page) button(1, 218, 202, gamepad ? 'D-pad ←' : '←', 'Previous');
      if (page + 1 < pages.length)
        button(2, 432, 192, gamepad ? 'X' : activateKey || 'Enter', 'Next');
    } finally { ctx.restore(); }
    return zones;
  }
  return {consume, reset, tick, caption, action, draw, active:() => !!popup,
    effects:() => !popup ? [] : popup.effects.length ? popup.effects.slice() : ['DefaultPopup']};
}
