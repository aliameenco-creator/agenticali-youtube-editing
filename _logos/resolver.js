/**
 * AI Logo Resolver Engine for JavaScript / TypeScript (Remotion, WebCodecs, React Video Editors)
 */

import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

let manifestCache = null;

function getManifestPath() {
  const candidates = [
    path.join(__dirname, 'manifest.json'),
    path.join(__dirname, 'logos', 'manifest.json'),
    'd:\\All Data\\All Vs code projects\\AI Video Editor\\logos\\manifest.json'
  ];
  for (const c of candidates) {
    if (fs.existsSync(c)) return c;
  }
  return candidates[0];
}

export function loadManifest() {
  if (!manifestCache) {
    const p = getManifestPath();
    const data = fs.readFileSync(p, 'utf-8');
    manifestCache = JSON.parse(data);
  }
  return manifestCache;
}

/**
 * Resolves an AI logo by model name, alias, or query string.
 * @param {string} query - e.g. 'claude', 'gpt-4o', 'sonnet 3.5', 'suno'
 * @param {object} options - { variant: 'adaptive'|'bright'|'dark'|'color'|'wordmark', bgLuminance: number, format: 'png'|'svg' }
 */
export function resolveLogo(query, options = {}) {
  const { variant = 'adaptive', bgLuminance = null, format = 'png' } = options;
  const manifest = loadManifest();
  const models = manifest.models || {};
  const qClean = query.trim().toLowerCase();

  let matchedId = null;

  if (models[qClean]) {
    matchedId = qClean;
  } else {
    let bestScore = 0;
    for (const [mId, data] of Object.entries(models)) {
      const candidates = [mId, (data.name || '').toLowerCase(), ...(data.aliases || []).map(a => a.toLowerCase())];
      for (const cand of candidates) {
        if (qClean === cand) {
          matchedId = mId;
          bestScore = 1000;
          break;
        }
        const regex = new RegExp(`\\b${escapeRegExp(cand)}\\b`, 'i');
        if (regex.test(qClean)) {
          if (cand.length > bestScore) {
            bestScore = cand.length;
            matchedId = mId;
          }
        }
      }
      if (bestScore === 1000) break;
    }
  }

  if (!matchedId) return null;

  const model = models[matchedId];
  const paths = model.paths || {};

  let chosenVariant = variant;
  if (variant === 'adaptive') {
    if (bgLuminance !== null && bgLuminance !== undefined) {
      if (bgLuminance < 0.45) {
        chosenVariant = 'bright';
      } else if (bgLuminance > 0.60) {
        chosenVariant = 'dark';
      } else {
        chosenVariant = paths.color ? 'color' : 'bright';
      }
    } else {
      chosenVariant = paths.color ? 'color' : 'bright';
    }
  }

  let relPath = null;
  if (format === 'svg') {
    if (chosenVariant === 'color' && paths.svg_color) relPath = paths.svg_color;
    else if (chosenVariant === 'wordmark' && paths.svg_wordmark) relPath = paths.svg_wordmark;
    else relPath = paths.svg_mono || paths.svg_color;
  }

  if (!relPath) {
    if (chosenVariant === 'bright') relPath = paths.bright || paths.color;
    else if (chosenVariant === 'dark') relPath = paths.dark || paths.color;
    else if (chosenVariant === 'color') relPath = paths.color || paths.bright;
    else if (chosenVariant === 'wordmark') {
      relPath = (bgLuminance && bgLuminance > 0.5)
        ? (paths.wordmark_dark || paths.wordmark_bright)
        : (paths.wordmark_bright || paths.wordmark_dark);
    }
  }

  if (!relPath) relPath = paths.bright || paths.color || paths.dark;

  const manifestDir = path.dirname(getManifestPath());
  const absPath = relPath ? path.resolve(manifestDir, relPath) : null;

  return {
    id: model.id,
    name: model.name,
    category: model.category,
    brandColor: model.brandColor,
    description: model.description,
    resolvedVariant: chosenVariant,
    relativePath: relPath,
    absolutePath: absPath,
    availablePaths: paths
  };
}

/**
 * Scans video script or audio transcript text and returns all detected AI logos in chronological order.
 */
export function detectLogosInTranscript(text, options = {}) {
  const manifest = loadManifest();
  const models = manifest.models || {};
  const textLower = text.toLowerCase();
  const found = new Map();

  for (const [mId, data] of Object.entries(models)) {
    const candidates = [mId, (data.name || '').toLowerCase(), ...(data.aliases || []).map(a => a.toLowerCase())];
    candidates.sort((a, b) => b.length - a.length);

    for (const cand of candidates) {
      const regex = new RegExp(`\\b${escapeRegExp(cand)}\\b`, 'gi');
      const match = regex.exec(textLower);
      if (match) {
        const firstPos = match.index;
        if (!found.has(mId) || firstPos < found.get(mId).firstPos) {
          const resolved = resolveLogo(mId, options);
          if (resolved) {
            found.set(mId, { model: resolved, firstPos, matchedTerm: cand });
          }
        }
        break;
      }
    }
  }

  return Array.from(found.values())
    .sort((a, b) => a.firstPos - b.firstPos)
    .map(item => item.model);
}

export function getBrandColor(query) {
  const res = resolveLogo(query);
  return res ? res.brandColor : '#64748B';
}

function escapeRegExp(string) {
  return string.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}
