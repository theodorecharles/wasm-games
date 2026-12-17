#!/usr/bin/env node
// Turn a measured browser startup into a bounded owner-file preload plan.
// Run against private data and a private runtime context only.
import fs from 'node:fs';
import path from 'node:path';
import { ownerRootRecipe } from './source-data-policy.mjs';

const [tracePath, ownerRoot, policyPath, variant = 'portal', supplementalTrace] = process.argv.slice(2);
if (!tracePath || !ownerRoot || !policyPath || !['hl2', 'portal', 'episodic', 'ep2', 'lostcoast'].includes(variant)) {
  throw new Error('Usage: generate-startup-plan.mjs PRIVATE_RESOURCE_TRACE OWNER_ROOT PRIVATE_DATA_POLICY [portal|hl2|episodic|ep2|lostcoast] [PRIVATE_OPENING_TRACE]');
}
const root = fs.realpathSync(ownerRoot), policy = JSON.parse(fs.readFileSync(policyPath));
const recipe = ownerRootRecipe(root);
if (policy.variants?.[variant]?.version !== recipe) throw new Error('Data policy does not match owner recipe');
function measuredPaths(trace) {
  const paths = new Set();
  for (const entry of JSON.parse(fs.readFileSync(trace))) {
    const url = new URL(entry.name);
    const prefix = url.pathname.startsWith('/owner/') ? '/owner/' : `/${variant}/owner/`;
    if (!url.pathname.startsWith(prefix)) continue;
    const rel = decodeURIComponent(url.pathname.slice(prefix.length));
    if (!/^(hl2|portal|episodic|ep2|lostcoast|platform)\//.test(rel) || rel.split('/').some(part => !part || part.startsWith('.'))
        || rel.includes('\\') || /\/(?:save|cfg)\//i.test(rel)) continue;
    const file = fs.realpathSync(path.join(root, rel));
    if (!file.startsWith(root + path.sep) || !fs.statSync(file).isFile()) throw new Error('Invalid owner file');
    if (fs.statSync(file).size < 16 * 1024 * 1024) paths.add(rel);
  }
  return paths;
}
const paths = measuredPaths(tracePath);
const rows = [...paths].sort().map(rel => [rel, fs.statSync(path.join(root, rel)).size]);
let bytes = rows.reduce((sum, row) => sum + row[1], 0);
if (!rows.length || rows.length > 8192 || bytes > 512 * 1024 * 1024) throw new Error('Startup plan outside supported bounds');
let supplementalFiles = 0;
if (supplementalTrace) {
  // Keep the complete menu plan. Spend only its remaining budget on measured
  // opening files, smallest first, to remove the most serial HTTP round trips.
  const extra = [...measuredPaths(supplementalTrace)].filter(rel => !paths.has(rel))
    .map(rel => [rel, fs.statSync(path.join(root, rel)).size])
    .sort((a, b) => a[1] - b[1] || a[0].localeCompare(b[0]));
  for (const row of extra) {
    if (rows.length >= 8192 || bytes + row[1] > 512 * 1024 * 1024) break;
    rows.push(row); bytes += row[1]; supplementalFiles++;
  }
  rows.sort((a, b) => a[0].localeCompare(b[0]));
}
policy.variants[variant].startupFiles = rows;
fs.writeFileSync(policyPath, JSON.stringify(policy, null, 2) + '\n');
console.log(JSON.stringify({ recipe, variant, files: rows.length, bytes, supplementalFiles }));
