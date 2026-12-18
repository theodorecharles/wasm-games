// Decode only the mode-specific columns in the supplied city tables. The
// fixed 50/40 TimeLimit fields on circuits and races do not set deadlines.
// Checkpoint events with no distinct solo rules keep the free time trial.
export function eventRules(race, skill = 'trial') {
  if (skill === 'trial') return null;
  const row = race?.[skill];
  if (!['amateur','pro'].includes(skill) || !row || race.excluded?.length ||
      !race.checkpoints?.length) throw new Error('Unavailable course preset');
  const level = skill === 'pro' ? 'Pro' : 'Amateur';
  if (race.mode === 'blitz' && Number.isSafeInteger(row.timeLimit) &&
      row.timeLimit > 0 && row.timeLimit <= 3600) {
    return Object.freeze({skill, laps: 1, seconds: row.timeLimit,
      title: level + ' Blitz', label: level + ' · ' + row.timeLimit + ' s'});
  }
  if (race.mode === 'circuit' && Number.isInteger(row.numLaps) &&
      row.numLaps > 0 && row.numLaps <= 4) {
    return Object.freeze({skill, laps: row.numLaps, seconds: null,
      title: level + ' circuit', label: level + ' · ' + row.numLaps + (row.numLaps === 1 ? ' lap' : ' laps')});
  }
  throw new Error('Unavailable course preset');
}

export function availableRules(race) {
  const choices = [];
  for (const level of ['amateur', 'pro']) {
    try { choices.push(eventRules(race, level)); }
    catch { /* No substitution for a missing or invalid table row. */ }
  }
  return choices;
}
