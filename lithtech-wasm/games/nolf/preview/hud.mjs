// A 640 × 480 design grid keeps text, markers and pointer targets aligned at
// both rendering resolutions. The caller supplies the current scene pixels.
const ink = '#151c44', paper = '#fff8e8', cream = '#ffebaa', lemon = '#ffff40';
const mint = '#80e6cb', coral = '#ff9977', muted = '#bfc5dc';
const glass = 'rgba(14,20,50,.94)';
const body = '500 20px "Trebuchet MS", Arial, sans-serif';
const bold = '700 20px "Trebuchet MS", Arial, sans-serif';
const caption = '700 18px Arial, sans-serif';
const display = 'italic 700 36px Georgia, serif';
const modes = { menu: 'Main menu', pause: 'Paused', failure: 'Mission failed', summary: 'Mission complete',
  briefing: 'Mission briefing' };
// Default keyboard and standard controller mappings from controls.mjs.
const bindings = {
  Select: ['↑↓', 'D-pad'], Confirm: ['Enter', 'A'],
  Interact: ['E', 'X'], Pause: ['Esc', 'Start'], Save: ['F6', 'Y'], Load: ['F9', 'Back'],
};
const clean = value => String(value ?? '').replace(/\s+/gu, ' ').trim();
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const cursor = (items, index) => Number.isInteger(index) ? clamp(index, 0, Math.max(0, items.length - 1)) : 0;

function shorten(ctx, text, width) {
  if (ctx.measureText(text).width <= width) return text;
  const chars = Array.from(text);
  let lo = 0, hi = chars.length;
  while (lo < hi) {
    const mid = Math.ceil((lo + hi) / 2);
    if (ctx.measureText(chars.slice(0, mid).join('') + '…').width <= width) lo = mid;
    else hi = mid - 1;
  }
  return chars.slice(0, lo).join('').trimEnd() + '…';
}

// Wrap on word boundaries, then split long tokens. Reserve the ellipsis for
// actual overflow so short utterances and long names remain intact.
function wrap(ctx, text, width, count) {
  const lines = [];
  let rest = clean(text);
  while (rest && lines.length + 1 < count && ctx.measureText(rest).width > width) {
    const prefix = shorten(ctx, rest, width).slice(0, -1);
    const space = prefix.lastIndexOf(' ');
    const end = space > 0 ? space : prefix.length || 1;
    lines.push(rest.slice(0, end));
    rest = rest.slice(end).trimStart();
  }
  if (rest) lines.push(shorten(ctx, rest, width));
  return lines;
}

const briefingWidth = 568, briefingRows = 11;
const briefings = new WeakMap();
const graphemes = typeof Intl.Segmenter === 'function' ? new Intl.Segmenter() : null;

// A briefing keeps explicit line breaks, carries all overflow to the next
// page and never spends a page on whitespace. Cache only the current text
// for each canvas so the preview can repaint it over successive scene frames.
export function briefingLayout(ctx, value) {
  const text = String(value ?? '').trim();
  const cached = briefings.get(ctx);
  if (cached?.text === text) return cached.pages;
  const pages = [[]];
  let gap = false;
  function append(line) {
    const page = pages.at(-1);
    if (page.length === briefingRows) pages.push([line]);
    else {
      if (gap && page.length && page.length < briefingRows - 1) page.push('');
      page.push(line);
    }
    gap = false;
  }
  ctx.save();
  try {
    ctx.font = body;
    const fits = line => ctx.measureText(line).width <= briefingWidth;
    for (const raw of text.split(/\r\n?|[\n\u2028\u2029]/u)) {
      const paragraph = clean(raw);
      if (!paragraph) { gap = true; continue; }
      let line = '';
      for (const word of paragraph.split(' ')) {
        const next = line ? line + ' ' + word : word;
        if (fits(next)) { line = next; continue; }
        if (line) append(line);
        if (fits(word)) { line = word; continue; }
        // Unspaced scripts and long identifiers must remain readable in full.
        line = '';
        for (const part of graphemes?.segment(word) ?? word) {
          const char = part.segment ?? part;
          if (line && !fits(line + char)) { append(line); line = ''; }
          line += char;
        }
      }
      if (line) append(line);
    }
    if (!pages[0].length) append('No briefing is available.');
  } finally {
    ctx.restore();
  }
  briefings.set(ctx, {text, pages});
  return pages;
}

/** One or more pages, using the same 640 × 480 layout at either resolution. */
export function briefingPages(ctx, briefing) {
  return briefingLayout(ctx, briefing).length;
}

/** Draw over the current frame. Returned rectangles are in canvas pixels. */
export function drawHud(ctx, state) {
  const sx = ctx.canvas.width / 640, sy = ctx.canvas.height / 480;
  const zones = [];
  const world = state.mode === 'world';
  const briefing = state.mode === 'briefing';
  const dialogue = world && state.dialogue;
  const deciding = !!dialogue?.choices?.length;
  const goals = state.objectives || [];
  const accent = state.mode === 'failure' ? coral : state.mode === 'summary' ? mint : lemon;
  const fade = clamp(Number(state.fade) || 0, 0, 1);

  function box(x, y, width, height, color) {
    ctx.fillStyle = color;
    ctx.fillRect(x, y, width, height);
  }

  function type(value, x, y, width, font = body, color = paper, align = 'left') {
    const label = clean(value);
    if (!label) return;
    ctx.font = font;
    ctx.fillStyle = color;
    ctx.textAlign = align;
    ctx.fillText(shorten(ctx, label, width), x, y);
  }

  function header() {
    const title = clean(state.title);
    const location = clean(state.world);
    box(16, 14, 608, world ? 38 : 96, glass);
    // Staggered colour bars mark the active view without covering the scene.
    [coral, cream, accent].forEach((color, i) => box(28 + 10 * i, 30 - 4 * i, 6, 12 + 4 * i, color));
    type('Development preview', 68, 34, 212, caption, cream);
    type(world && title && title !== location ? [title, location].filter(Boolean).join(' · ') : location,
      610, 34, 320, caption, paper, 'right');
    if (!world) {
      const mode = state.reviewing ? 'Objectives' : modes[state.mode] || modes.menu;
      const separate = title && title !== mode && state.mode !== 'menu' && !briefing;
      box(16, 54, 8, 56, accent);
      ctx.font = display;
      const font = briefing && ctx.measureText(title).width > 568 ? bold : display;
      type(title || mode, 36, 80, separate ? 378 : 568, font);
      if (separate) type(mode, 608, 82, 184, caption, accent, 'right');
    }
  }

  function showBriefing() {
    const pages = briefingLayout(ctx, state.briefing);
    const page = cursor(pages, state.page);
    box(16, 118, 608, 300, glass);
    pages[page].forEach((line, i) => type(line, 36, 140 + 24 * i, briefingWidth));
    type(state.reviewing ? 'Objectives' : 'Briefing', 36, 404, 110, caption, mint);
    box(146, 402, 288, 4, '#485479');
    box(146, 402, 288 * (page + 1) / pages.length, 4, mint);
    type('Page ' + (page + 1) + ' / ' + pages.length, 604, 404, 164, caption, cream, 'right');
    function button(index, x, width, key, label, enabled) {
      const y = 426, height = 40;
      box(x, y, width, height, !enabled ? ink : index === 2 ? lemon : cream);
      const color = enabled ? ink : muted;
      if (enabled) {
        type(key, x + 14, 446, 76, caption, color);
        zones.push({ kind: 'briefing', index, x: x * sx, y: y * sy, width: width * sx, height: height * sy });
      }
      type(label, x + width - 14, 446, width - 106, caption, color, 'right');
    }
    button(0, 16, 176, state.gamepad ? 'B' : 'Esc', 'Back', true);
    button(1, 200, 208, state.gamepad ? 'D-pad ←' : '←', 'Previous', page > 0);
    button(2, 416, 208, state.gamepad ? 'D-pad →' : '→', 'Next', page + 1 < pages.length);
  }

  function footer() {
    const activate = state.gamepad ? bindings.Interact[1] : state.activateKey ?? bindings.Interact[0];
    const skippable = state.canSkip === true && fade === 0;
    let hints = !world ? ['Select', 'Confirm']
      : dialogue?.waitingForAudio ? ['Pause']
      : deciding ? ['Pause', 'Select', 'Confirm']
      : !activate || (!skippable && state.canInteract === false) ? ['Pause', 'Save', 'Load']
      : ['Interact', 'Pause', 'Save', 'Load'];
    if (!world) {
      if (state.mode === 'pause' && state.canSave !== false) hints.push('Save');
      if (state.canLoad !== false) hints.push('Load');
    }
    function keyFor(action) {
      if (action === 'Interact') return activate;
      if (!state.gamepad && action === 'Save') return state.saveKey ?? bindings.Save[0];
      if (!state.gamepad && action === 'Load') return state.loadKey ?? bindings.Load[0];
      return bindings[action][state.gamepad ? 1 : 0];
    }
    hints = hints.filter(keyFor);
    box(16, 428, 608, 38, glass);
    const stride = 600 / hints.length;
    hints.forEach((action, i) => {
      const key = keyFor(action);
      const unavailable = (action === 'Save' && state.canSave === false) ||
        (action === 'Load' && state.canLoad === false);
      const x = 28 + i * stride;
      // Skip uses the same activation as Interact. Choices own this slot
      // when present. A narrower single-key cap keeps the full label legible.
      const skip = action === 'Interact' && skippable;
      const width = skip && key.length === 1 ? 32 : key.length > 3 ? 62 : 42;
      box(x, 434, width, 26, unavailable ? muted : cream);
      type(key, x + width / 2, 448, width - 4, caption, ink, 'center');
      const item = action === 'Interact' && state.interaction;
      const hint = skip ? 'Skip scene' : ['Interact', 'Talk', 'Read', 'Door', 'Switch', 'Locked'][item] ?? action;
      const tint = item === 5 ? coral : mint;
      const focused = item && !skip && fade === 0;
      type(hint, x + width + 8, 448, stride - width - 14, caption, unavailable ? muted : focused ? tint : paper);
      if (focused) {
        box(316, 236, 8, 8, ink);
        box(318, 238, 4, 4, tint);
      }
      if (unavailable) type('×', x + stride - 24, 448, 16, caption, coral);
    });
  }

  // The highlighted entry stays visible while keyboard navigation scrolls
  // long menus. Hit rectangles keep the caller's original item indices.
  function rows(kind, items, selected, x, y, width, capacity) {
    const choice = kind === 'choice';
    const step = choice ? 52 : 42;
    const count = Math.min(capacity, items.length);
    const current = cursor(items, selected);
    const start = clamp(current - Math.floor(count / 2), 0, items.length - count);
    for (let i = start; i < start + count; i++) {
      const item = items[i];
      const disabled = !choice && item.disabled;
      const active = current === i;
      const top = y + (i - start) * step;
      const height = step - 4;
      const textColor = disabled ? muted : active ? ink : paper;
      const label = choice ? item : item.label;
      box(x, top, width, height, disabled ? '#303654' : active ? lemon : ink);
      type(active ? '›' : disabled ? '–' : '', x + 12, top + height / 2, 18,
        '700 28px Arial, sans-serif', textColor);
      const available = width - (disabled ? 166 : 50);
      if (choice) {
        ctx.font = caption;
        const lines = wrap(ctx, label, available, 2);
        lines.forEach((line, j) => type(line, x + 34, top + 24 + 20 * j - (lines.length - 1) * 10,
          available, caption, textColor));
      } else {
        type(label, x + 34, top + 20, available, bold, textColor);
      }
      if (disabled) {
        type('Unavailable', x + width - 12, top + 20, 116, caption, muted, 'right');
      } else {
        zones.push({ x: x * sx, y: top * sy, width: width * sx, height: height * sy, index: i, kind });
      }
    }
  }

  function objectives(x, y, width, height) {
    const done = goals.filter(goal => goal.complete).length;
    box(x, y, width, height, glass);
    box(x, y, width, 4, mint);
    type('Objectives', x + 16, y + 26, width - 112, bold, mint);
    type(done + ' / ' + goals.length, x + width - 14, y + 26, 84, caption, paper, 'right');
    if (!goals.length) {
      type('No objectives yet', x + 16, y + 66, width - 32, body);
      return;
    }
    const ordered = goals.filter(goal => !goal.complete).concat(goals.filter(goal => goal.complete));
    let top = y + 52;
    for (const [i, goal] of ordered.entries()) {
      const remaining = y + height - top;
      const reserve = i + 1 < ordered.length ? 32 : 4;
      const count = Math.min(3, Math.floor((remaining - reserve - 8) / 22));
      if (count < 1) {
        type('+' + (ordered.length - i) + ' more', x + 16, top + 12, width - 32, caption, cream);
        break;
      }
      ctx.font = caption;
      const lines = wrap(ctx, goal.text, width - 62, count);
      const color = goal.complete ? mint : paper;
      box(x + 16, top + 2, 20, 20, color);
      if (goal.complete) type('✓', x + 26, top + 12, 20, bold, ink, 'center');
      else box(x + 18, top + 4, 16, 16, ink);
      lines.forEach((line, j) => type(line, x + 48, top + 12 + j * 22, width - 62, caption, color));
      top += Math.max(1, lines.length) * 22 + 8;
    }
  }

  function conversation(bottom) {
    const waiting = dialogue.waitingForAudio;
    const choices = waiting ? [dialogue.choices[dialogue.selected]] : dialogue.choices || [];
    const available = bottom - 64;
    const lineLimit = Math.min(8, Math.floor((available - 60 - Math.min(3, choices.length) * 52) / 24));
    ctx.font = body;
    const lines = wrap(ctx, dialogue.text, 572, Math.max(1, lineLimit));
    const intro = 60 + lines.length * 24;
    const count = Math.min(choices.length, Math.floor((available - intro) / 52));
    const height = intro + count * 52;
    const y = bottom - height;
    box(16, y, 608, height, glass);
    box(16, y, 8, 38, coral);
    type(dialogue.speaker, 34, y + 22, 464, bold, cream);
    if (count < choices.length) {
      type((cursor(choices, dialogue.selected) + 1) + ' / ' + choices.length, 608, y + 22, 100, caption, cream, 'right');
    }
    lines.forEach((line, i) => type(line, 34, y + 52 + i * 24, 572));
    if (waiting) {
      type('Response selected. Waiting for audio.', 34, y + intro + 4, 572, caption, mint);
      type(choices[0], 34, y + intro + 28, 572, caption);
    } else rows('choice', choices, dialogue.selected, 28, y + intro - 8, 584, count);
  }

  ctx.save();
  try {
    ctx.setTransform(sx, 0, 0, sy, 0, 0);
    ctx.globalAlpha = 1;
    ctx.globalCompositeOperation = 'source-over';
    ctx.textBaseline = 'middle';
    ctx.shadowColor = 'transparent';
    ctx.filter = 'none';
    if (!world) box(0, 0, 640, 480, 'rgba(10,14,40,.48)');
    // Never put an active decision behind an opaque scene transition.
    if (deciding && fade > 0) {
      ctx.globalAlpha = fade;
      box(0, 0, 640, 480, '#000');
      ctx.globalAlpha = 1;
    }
    header();
    if (!briefing) footer();
    let bottom = 416;
    if (!briefing && clean(state.notice)) {
      ctx.font = caption;
      const lines = wrap(ctx, state.notice, 566, 2);
      const height = 16 + lines.length * 22;
      box(16, bottom - height, 608, height, cream);
      box(16, bottom - height, 8, height, coral);
      lines.forEach((line, j) => type(line, 36, bottom - height + 20 + 22 * j, 566, caption, ink));
      bottom -= height + 10;
    }
    if (world && state.mission && !deciding) {
      const y = Math.min(340, bottom - 60);
      ctx.globalAlpha = state.mission.alpha;
      box(16, y, 608, 60, glass);
      box(16, y, 8, 60, mint);
      state.mission.lines.forEach((line, i) => type(line, 36, y + 18 + i * 24, 568));
      ctx.globalAlpha = 1;
      bottom = y - 10;
    }
    if (briefing) {
      showBriefing();
    } else if (dialogue) {
      conversation(bottom);
    } else if (world) {
      if (state.showObjectives) objectives(48, 74, 544, bottom - 84);
    } else {
      const items = state.items || [];
      const showGoals = state.showObjectives || (goals.length && ['summary', 'failure'].includes(state.mode));
      const width = showGoals ? 300 : 412;
      const room = bottom - 128;
      const capacity = Math.floor((room - (items.length * 42 > room ? 28 : 0)) / 42);
      if (items.length) {
        rows('menu', items, state.selected, 16, 128, width, capacity);
        if (items.length > capacity) {
          box(16, bottom - 28, width, 28, glass);
          type((cursor(items, state.selected) + 1) + ' / ' + items.length, 30, bottom - 14, width - 28, caption, cream);
        }
      }
      if (showGoals) objectives(328, 128, 296, bottom - 128);
    }
    if (fade > 0 && !deciding) {
      ctx.globalAlpha = fade;
      box(0, 0, 640, 480, '#000');
    }
    return fade === 1 && !deciding ? [] : zones;
  } finally {
    ctx.restore();
  }
}
