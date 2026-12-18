const DIALOGUE = 13;
const STOP_DIALOGUE = 14;
const MAX_DECISIONS = 5;

// The timeline indexes ConParse statements, including empty ones. The first
// argument is the text ID. Keep the statement number separate from the UI row.
function decisionOptions(source, localize) {
  const options = [];
  let cursor = 0;
  for (let slot = 1; cursor < source.length && slot <= 255 && options.length < MAX_DECISIONS; slot++) {
    let first = '', depth = 0, done = false;
    while (cursor < source.length) {
      let c = source[cursor++];
      if (c === ';' || c.charCodeAt(0) < 32 || c.charCodeAt(0) === 127) break;
      if (c === '%') {
        if (cursor === source.length) break;
        c = source[cursor++];
      } else if (c === '(' || (c === '"' && !depth)) {
        if (++depth === 1) continue;
      } else if ((c === ')' && --depth <= 0) || c === '"' || (c === ' ' && !depth)) {
        depth = 0;
        if (first) done = true;
        continue;
      }
      if (!done && first.length < 255) first += c;
    }
    const id = Number(first.match(/^\d+/)?.[0]);
    if (id > 0 && id <= 0xffffffff) {
      options.push({ slot, id, label: localize(id) || '[' + id + ']' });
    }
  }
  return options;
}

// CCharacter::DoDialogueWindow gives explicit authored names precedence.
// CinematicTrigger::PlayedBy routes audio to a named object. PLAYER can
// carry an offscreen partner's lines, so avoid assigning it a fixed person.
// Labels are presentation only. Audio, decisions and callbacks retain the
// exact event target, owner and slot, even for actors sharing a role.
function speakerLabel(event) {
  const override = String(event.overrideName || '').trim();
  if (override) return override;
  const target = String(event.target || '').trim();
  const role = String(event.role || '').trim();
  if (/^player$/i.test(target)) return 'Voice';
  if (/^hero$/i.test(role) || (!role && /^hero\d*$/i.test(target)))
    return 'Cate Archer';
  const label = (role || target).replace(/^AI_/i, '').replace(/\d+$/, '')
    .replace(/[_-]+/g, ' ').replace(/([A-Z]+)([A-Z][a-z])/g, '$1 $2')
    .replace(/([a-z])([A-Z])/g, '$1 $2').trim();
  return label.replace(/(^|\s)[a-z]/g, initial => initial.toUpperCase());
}

export function createDialogue({ module, onFinished, onError = error => { throw error; } }) {
  const lines = new Map();
  const key = event => (event.owner || event.target || '').toLowerCase();

  function localize(id, event) {
    // The ABI reuses its text buffer for each lookup. Copy it immediately.
    try {
      const pointer = module._nolf_campaign_text(id);
      return pointer ? module.UTF8ToString(pointer) : '';
    } catch (error) {
      onError(error, event);
      return '';
    }
  }

  function foreground() {
    // Keep the oldest decision stable while other speakers play in parallel.
    // Otherwise show the latest speaker with a subtitle.
    let visible = null;
    for (const line of lines.values()) {
      if (line.options.length) return line;
      if (line.text || !visible) visible = line;
    }
    return visible;
  }

  function consume(event) {
    if (!event || typeof event.owner !== 'string' ||
        (event.kind !== DIALOGUE && event.kind !== STOP_DIALOGUE)) return false;
    const owner = key(event);
    const previous = lines.get(owner);
    if (event.kind === STOP_DIALOGUE) {
      // Match the audio adapter's owner-wide cancellation, including stops
      // emitted after the player has already finished a decision.
      lines.delete(owner);
      return true;
    }
    if (previous?.event === event) return true;
    lines.delete(owner);
    const payload = String(event.payload ?? '');
    const id = /^\d+$/.test(payload) ? Number(payload) : 0;
    lines.set(owner, {
      event, speaker: speakerLabel(event),
      text: id > 0 && id <= 0xffffffff ? localize(id, event) : '',
      options: decisionOptions(event.choices || '', value => localize(value, event)),
      selected: 0, answer: null, ended: !!event.voiced,
    });
    return true;
  }

  function finish(line) {
    if (!line.ended || (line.options.length && !line.answer)) return;
    // Native completion may immediately produce another line for the owner.
    // Retire this one first so a stale audio callback cannot finish that line.
    lines.delete(key(line.event));
    try {
      const name = module.stringToNewUTF8(line.event.owner);
      if (!name) throw new Error('Could not allocate the dialogue owner name.');
      try {
        if (!module._nolf_campaign_dialogue_finished(name, line.answer?.slot ?? 0, line.answer?.id ?? 0)) {
          throw new Error('Dialogue completion was rejected for ' + line.event.owner);
        }
      } finally {
        module._free(name);
      }
    } catch (error) {
      onError(error, line.event);
      return;
    }
    // Completion can synchronously stop a different speaker or start a reply.
    // Drain those events only after the native call and its cleanup succeed.
    onFinished?.();
  }

  function onDialogueEnd(event) {
    if (!event || typeof event.owner !== 'string') return false;
    const line = lines.get(key(event));
    if (!line || line.event !== event || line.ended) return false;
    line.ended = true;
    if (line.options.length && !line.answer && module._nolf_campaign_dialogue_audio_ended) {
      try {
        const ptr = module.stringToNewUTF8(event.owner);
        if (!ptr) throw new Error('Could not allocate the dialogue owner name.');
        try {
          if (!module._nolf_campaign_dialogue_audio_ended(ptr, event.slot))
            throw new Error('Unmatched dialogue completion for ' + event.owner);
        } finally {
          module._free(ptr);
        }
      } catch (error) {
        onError(error, event);
      }
    }
    finish(line);
    return true;
  }

  function current() {
    const line = foreground();
    if (!line) return null;
    const { speaker, text, options, selected } = line;
    const state = { speaker, text, choices: options.map(option => option.label), selected };
    if (line.answer && !line.ended) state.waitingForAudio = true;
    return state;
  }

  // Owner, slot and even text can repeat when a timed trigger restarts.
  // The event object identifies exactly one selectable prompt.
  function choiceEvent() {
    const line = foreground();
    return line?.options.length && !line.answer ? line.event : null;
  }

  function move(delta) {
    const line = foreground();
    if (!line?.options.length || line.answer || !Number.isSafeInteger(delta)) return false;
    line.selected = Math.min(line.options.length - 1, Math.max(0, line.selected + delta));
    return true;
  }

  function choose(index) {
    const line = foreground();
    if (!line?.options.length || line.answer) return false;
    if (index === undefined) index = line.selected;
    if (!Number.isInteger(index) || index < 0 || index >= line.options.length) return false;
    line.selected = index;
    line.answer = line.options[index];
    finish(line);
    return true;
  }

  return { consume, onDialogueEnd, current, choiceEvent, move, choose, reset: () => lines.clear() };
}
