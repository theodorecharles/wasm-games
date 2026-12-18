// North-up XZ diagnostic using only triangles from buildSurfaces(). Matrix34
// stores its translation in row 3 and the vehicle faces local negative Z.
const extent = 100;
const ink = '#081623', amber = '#ffb657', ghostTint = '#e1b5ff', nextTint = '#90ceff';
const guideTint = '#45eaff';
const bearings = ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW'];
const margin = 30;
const colors = {
  ground: '#28423d', sidewalk: '#45576c', road: '#a0b7cb',
  intersection: '#a0b7cb', crosswalk: '#dee7ef', roof: '#927962'
};

function intersects(face, x, z, r) {
  return face.left <= x + r && face.right >= x - r && face.top <= z + r && face.bottom >= z - r;
}

export function createRadar(canvas, city, surfaces, routeFn = null) {
  const ctx = canvas.getContext('2d');
  if (!ctx) throw new Error('Radar needs a 2D canvas');
  const points = city.vertices;
  const faces = surfaces.triangles.map(({a, b, c, surface}) => {
    const i = a * 3, j = b * 3, k = c * 3;
    const left = Math.min(points[i], points[j], points[k]);
    const right = Math.max(points[i], points[j], points[k]);
    const top = Math.min(points[i+2], points[j+2], points[k+2]);
    const bottom = Math.max(points[i+2], points[j+2], points[k+2]);
    const height = points[i+1] + points[j+1] + points[k+1];
    if (![left, right, top, bottom, height].every(Number.isFinite)) throw new Error('Invalid radar triangle');
    return {i, j, k, left, right, top, bottom, height, color: colors[surface] ?? '#506475'};
  }).sort((a, b) => a.height - b.height);
  let aroundX, aroundZ, nearby;

  function outline(color, width) {
    ctx.strokeStyle = color;
    ctx.lineWidth = width;
    ctx.stroke();
  }
  function fill(color) {
    ctx.fillStyle = color;
    ctx.fill();
  }
  function arrow(x, y, dx, dy, size, color) {
    const baseX = x - size * dx, baseY = y - size * dy;
    ctx.beginPath();
    ctx.moveTo(x, y);
    ctx.lineTo(baseX - dy * size * .6, baseY + dx * size * .6);
    ctx.lineTo(baseX + dy * size * .6, baseY - dx * size * .6);
    ctx.closePath();
    outline(ink, 4);
    fill(color);
  }

  function ring(x, y, r) {
    ctx.beginPath();
    if (ctx.arc) ctx.arc(x, y, r, 0, 2 * Math.PI);
    else {
      for (let i = 0; i < 48; ++i) {
        const angle = i * Math.PI / 24;
        const px = x + Math.cos(angle) * r, py = y + Math.sin(angle) * r;
        if (i) ctx.lineTo(px, py);
        else ctx.moveTo(px, py);
      }
    }
    ctx.closePath();
  }

  function drawGuide(guide, x, z, scale, sx, sy) {
    if (!Array.isArray(guide) || guide.length < 2 || guide[0]?.x !== x || guide[0]?.z !== z) return;
    // Space marks by distance along the supplied XZ polyline. Keep the
    // spacing across corners and stop at the first gap in the route.
    const step = Math.max(2, 14 / scale);
    let travelled = 0, next = step / 2;
    const valid = p => Number.isFinite(p?.x) && Number.isFinite(p.y) && Number.isFinite(p.z);
    if (!valid(guide[0])) return;
    for (let i = 1; i < Math.min(guide.length, 512) && travelled < 200; ++i) {
      const a = guide[i - 1], b = guide[i];
      if (!valid(b)) break;
      const dx = b.x - a.x, dz = b.z - a.z;
      const length = Math.hypot(dx, dz);
      if (!Number.isFinite(length)) break;
      if (!length) continue;
      const end = Math.min(200, travelled + length);
      // Project just the visible dots, never an unbounded canvas path.
      for (; next <= end; next += step) {
        const t = (next - travelled) / length;
        const px = sx(a.x + t * dx), py = sy(a.z + t * dz);
        if (!(px >= 0 && px <= canvas.width && py >= 0 && py <= canvas.height)) continue;
        ring(px, py, 4);
        outline(ink, 4);
        fill(guideTint);
      }
      travelled = end;
    }
  }

  function draw(pose, footprint, target, options = {}) {
    const {ghost = null, radius = null, following = null} = options;
    if (pose?.length !== 12 || !pose.every(Number.isFinite)) throw new Error('Invalid radar pose');
    const x = pose[9], z = pose[11];
    const cx = canvas.width / 2, cy = canvas.height / 2;
    const scale = Math.min(cx, cy) / extent;
    if (!(scale > 0)) return;
    const sx = wx => cx + (wx - x) * scale;
    const sy = wz => cy + (wz - z) * scale;
    // Keep a generous extra band so only nearby faces are visited on most
    // frames. Selection uses actual triangle extents, including long strips.
    if (!nearby || Math.abs(aroundX - x) > margin || Math.abs(aroundZ - z) > margin) {
      aroundX = x;
      aroundZ = z;
      nearby = faces.filter(f => intersects(f, x, z, extent + margin));
    }
    ctx.save?.();
    ctx.fillStyle = '#102230';
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.lineJoin = 'round';
    for (const face of nearby) {
      if (!intersects(face, x, z, extent)) continue;
      const {i, j, k} = face;
      ctx.beginPath();
      ctx.moveTo(sx(points[i]), sy(points[i+2]));
      ctx.lineTo(sx(points[j]), sy(points[j+2]));
      ctx.lineTo(sx(points[k]), sy(points[k+2]));
      ctx.closePath();
      fill(face.color);
    }

    const hasTarget = target && Number.isFinite(target.x) && Number.isFinite(target.z);
    const guide = Object.hasOwn(options, 'guide') ? options.guide :
      hasTarget && typeof routeFn === 'function' ? routeFn(pose, target) : null;
    drawGuide(guide, x, z, scale, sx, sy);

    // All marks are in backing pixels. A 420 px canvas is typically shown
    // at 260 CSS pixels, so the type and key outlines need generous widths.
    ctx.fillStyle = ink;
    ctx.fillRect(8, 8, 36, 54);
    ctx.fillRect(8, canvas.height - 46, 58, 38);
    ctx.font = 'bold 19px monospace';
    ctx.textAlign = 'center';
    ctx.fillStyle = '#f2f7fb';
    ctx.fillText?.('N', 26, 29);
    ctx.fillText?.('20 m', 37, canvas.height - 25);
    ctx.fillRect(37 - 10 * scale, canvas.height - 20, 20 * scale, 3);
    arrow(26, 34, 0, -1, 16, '#f2f7fb');

    const tx = hasTarget ? sx(target.x) : NaN, ty = hasTarget ? sy(target.z) : NaN;
    const hasRadius = Number.isFinite(radius) && radius > 0 && Number.isFinite(radius * scale);
    if (hasTarget && hasRadius && Math.abs(tx - cx) <= cx + radius * scale &&
        Math.abs(ty - cy) <= cy + radius * scale) {
      // Never move a checkpoint circle to the edge. A partially visible
      // circle is clipped naturally at the boundary of the canvas.
      ring(tx, ty, radius * scale);
      fill('#ffb65733');
      outline(ink, 7);
      outline(amber, 4);
    }

    // A second marker describes only a recorded position. Never infer a
    // route, or display a second direction arrow competing with the target.
    if (hasTarget && following && Number.isFinite(following.x) && Number.isFinite(following.z)) {
      const fx = sx(following.x), fy = sy(following.z);
      if (Math.abs(fx - cx) < cx - 15 && Math.abs(fy - cy) < cy - 15 &&
          Math.hypot(fx - tx, fy - ty) > 26 && Math.hypot(fx - cx, fy - cy) > 28) {
        ctx.fillStyle = nextTint;
        ctx.fillRect(fx - 14, fy - 14, 28, 28);
        ctx.fillStyle = ink;
        ctx.fillRect(fx - 11, fy - 11, 22, 22);
        ctx.fillStyle = nextTint;
        ctx.fillText?.('2', fx, fy + 7);
      }
    }

    // The sampled translation and local forward vector are sufficient for
    // the ghost. A hollow chevron remains distinct from the solid player.
    const other = ghost?.pose;
    if (other?.length === 12 && other.every(Number.isFinite)) {
      const gx = sx(other[9]), gy = sy(other[11]);
      const norm = Math.hypot(other[6], other[8]);
      if (norm > 0 && Math.abs(gx - cx) <= cx && Math.abs(gy - cy) <= cy) {
        const dx = -other[6] / norm, dy = -other[8] / norm;
        ctx.beginPath();
        ctx.moveTo(gx - dx * 8 - dy * 11, gy - dy * 8 + dx * 11);
        ctx.lineTo(gx + dx * 9, gy + dy * 9);
        ctx.lineTo(gx - dx * 8 + dy * 11, gy - dy * 8 - dx * 11);
        outline(ink, 9);
        outline(ghostTint, 5);
      }
    }

    if (hasTarget) {
      const dx = target.x - x, dy = target.z - z;
      const distance = Math.hypot(dx, dy);
      const offscreen = Math.abs(tx - cx) > cx - 10 || Math.abs(ty - cy) > cy - 10;
      if (offscreen) {
        const factor = Math.min((cx - 10) / Math.abs(dx), (cy - 10) / Math.abs(dy));
        arrow(cx + factor * dx, cy + factor * dy, dx / distance, dy / distance, 24, amber);
      } else {
        ctx.beginPath();
        ctx.moveTo(tx, ty - 10);
        ctx.lineTo(tx + 10, ty);
        ctx.lineTo(tx, ty + 10);
        ctx.lineTo(tx - 10, ty);
        ctx.closePath();
        outline(ink, 8);
        outline(amber, 4);
      }
      // Keep text on the opposite edge, clear of the target indicator.
      const bearing = bearings[(Math.round(Math.atan2(dx, -dy) * 4 / Math.PI) + 8) % 8];
      const label = (distance ? bearing + ' ' : '') + Math.round(distance) + ' m' +
        (hasRadius ? ' · Radius ' + Number(radius.toFixed(2)) + ' m' : '');
      const baseline = dy < 0 ? canvas.height - 19 : 31;
      const width = Math.min(canvas.width - 144, 20 + label.length * 11.5);
      ctx.fillStyle = ink;
      ctx.fillRect(cx - width / 2, baseline - 21, width, 30);
      ctx.fillStyle = amber;
      ctx.fillText?.(label, cx, baseline, width - 12);
    }
    if (footprint?.length >= 3 && footprint.every(p => Number.isFinite(p?.[0]) && Number.isFinite(p[2]))) {
      ctx.beginPath();
      ctx.moveTo(sx(footprint[0][0]), sy(footprint[0][2]));
      for (let i = 1; i < footprint.length; ++i) ctx.lineTo(sx(footprint[i][0]), sy(footprint[i][2]));
      ctx.closePath();
      outline(ink, 4);
      fill('#47ffdb');
    } else {
      ctx.fillStyle = '#47ffdb';
      ctx.fillRect(cx - 2, cy - 2, 4, 4);
    }
    const length = Math.hypot(pose[6], pose[8]);
    if (length > 0) {
      const dx = -pose[6] / length, dy = -pose[8] / length;
      arrow(cx + 22 * dx, cy + 22 * dy, dx, dy, 14, '#47ffdb');
    }
    ctx.restore?.();
  }
  return {draw};
}
