'use strict';

// Change only the raster target, never the simulation or the logical HUD size.
// Step down promptly under load and recover more slowly to avoid oscillation.
class RaceResolution {
  constructor() {
    this.height = 1080;
    this.steps = [450, 540, 630, 720, 810, 900, 990, 1080, 1206, 1350, 1440, 1620, 1800, 1980, 2160];
    this.reset(0);
  }
  reset(now) {
    this.from = this.last = now;
    this.count = this.busy = this.slow = 0;
  }
  sample(now, width, height, availableWidth, availableHeight, busy) {
    const ratio = width / height;
    const cap = Math.max(2, Math.floor(Math.min(2160, availableHeight, availableWidth / ratio) / 2) * 2);
    // Only the native 4:3 menu is fixed. Play Link uses a much smaller
    // 320 × 180 logical grid for its 3D scenes, even on fast hardware.
    if (width === 640 && height === 480) {
      this.reset(now);
      return [width, height];
    }
    this.height = Math.min(this.height, cap);
    const elapsed = now - this.last;
    if (!this.last || elapsed > 250 || this.ratio !== ratio) {
      this.reset(now);
      this.ratio = ratio;
    } else {
      this.last = now;
      this.count++;
      if (elapsed > 21) this.slow++;
      if (busy) this.busy++;
      const span = now - this.from;
      const mean = span / this.count;
      if (span >= 650 && (mean > 19.5 || this.busy / this.count > .12 || this.slow / this.count > .24)) {
        const smaller = this.steps.filter(h => h < this.height);
        this.height = smaller.at(mean > 28 ? -2 : -1) || smaller.at(-1) || this.height;
        this.reset(now);
      } else if (span >= 1800) {
        if (mean < 17.8 && this.busy <= this.count * .04 && this.slow <= this.count * .08)
          this.height = Math.min(cap, this.steps.find(h => h > this.height) || cap);
        this.reset(now);
      }
    }
    return [2 * Math.round(this.height * ratio / 2), this.height];
  }
}
if (typeof module !== 'undefined') module.exports = RaceResolution;
