'use strict';

// The current HL2 install supplies Lost Coast's data. App 340 identifies
// the title and artwork, but its separate manifest can be stale.
const EPISODES = Object.freeze({
  episodic: { appId: 380, buildId: '17324704', startMap: 'ep1_citadel_00', pack: 'ep1_pak' },
  ep2: { appId: 420, buildId: '17324709', startMap: 'ep2_outland_01', pack: 'ep2_pak' }
});
const CAMPAIGNS = Object.freeze({
  ...EPISODES,
  lostcoast: { appId: 340, contentAppId: 220, buildId: '19307283', startMap: 'd2_lostcoast', pack: 'lostcoast_pak' }
});
const episodesRecipe = 'steam-episodes-legacy-base-v1';
const coastRecipe = 'steam-lostcoast-legacy-base-v1';
function campaignRecipe(game) {
  return game === 'lostcoast' ? coastRecipe : episodesRecipe;
}
function dependencies(game) {
  return game === 'ep2' ? ['episodic', 'ep2'] : [game];
}
function verifiedCampaignRecipe(owner) {
  if (owner.recipe !== episodesRecipe && owner.recipe !== coastRecipe) return null;
  const matches = (record, game) => {
    const expected = CAMPAIGNS[game];
    return record.appId === expected.appId && record.buildId === expected.buildId
      && record.contentAppId === expected.contentAppId;
  };
  if (!Object.hasOwn(CAMPAIGNS, owner.game) || campaignRecipe(owner.game) !== owner.recipe
      || !matches(owner, owner.game) || owner.crcVerified !== true
      || owner.baseAppId !== 220 || owner.baseBuildId !== '12694556'
      || !Array.isArray(owner.inputs) || owner.inputs.length !== dependencies(owner.game).length
      || !dependencies(owner.game).every((game, i) =>
        owner.inputs[i]?.directory === game && matches(owner.inputs[i], game))) {
    const name = owner.recipe === coastRecipe ? 'Lost Coast' : 'episode';
    throw Error('unexpected ' + name + ' owner-data receipt');
  }
  return owner.recipe;
}
module.exports = { EPISODES, CAMPAIGNS, campaignRecipe, dependencies, verifiedCampaignRecipe };
