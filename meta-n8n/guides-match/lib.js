// Shared helpers. The build script puts this file in front of every Code node,
// because n8n Code nodes can't import each other.

const GUIDE_KINDS = [
  'world_quest', 'puzzle', 'achievement', 'chest_route', 'oculus_route',
  'shrine', 'collectible', 'local_legend', 'unlock', 'other',
];
const OCULUS_KINDS = [
  'anemoculus', 'geoculus', 'electroculus', 'dendroculus',
  'hydroculus', 'pyroculus', 'lunoculus', 'cryoculus',
];
const VIDEO_ID_RE = /^[A-Za-z0-9_-]{11}$/;

/** Lowercase, straight quotes, no punctuation: what two spellings of a quest name share. */
function norm(value) {
  return String(value ?? '')
    .normalize('NFKC')
    .toLowerCase()
    .replace(/[‘’‚‛`´']/g, '')
    .replace(/[“”„"«»「」『』]/g, '')
    .replace(/&/g, ' and ')
    .replace(/[^\p{L}\p{N}]+/gu, ' ')
    .trim();
}

/** The title without the channel's 【Genshin Impact】 tag or a leading "(Check Pinned Comment)". */
function cleanTitle(title) {
  return String(title ?? '')
    .replace(/【[^】]*】/g, ' ')
    .replace(/^\s*\([^)]*\)\s*/, '')
    .replace(/\s+/g, ' ')
    .trim();
}

function versionAtLeast(version, min) {
  const [a, b] = String(version ?? '0.0').split('.').map((n) => Number.parseInt(n, 10) || 0);
  const [c, d] = String(min ?? '0.0').split('.').map((n) => Number.parseInt(n, 10) || 0);
  return a > c || (a === c && b >= d);
}

function levenshtein(a, b) {
  if (a === b) return 0;
  let prev = Array.from({ length: b.length + 1 }, (_, i) => i);
  for (let i = 1; i <= a.length; i += 1) {
    const cur = [i];
    for (let j = 1; j <= b.length; j += 1) {
      cur[j] = Math.min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
    }
    prev = cur;
  }
  return prev[b.length];
}

/** Every 11-character video ID linked in a block of text. */
function linkedVideoIds(text) {
  const ids = [];
  const re = /(?:youtu\.be\/|youtube\.com\/(?:watch\?(?:[^\s]*&)?v=|shorts\/|live\/))([A-Za-z0-9_-]{11})/g;
  for (const m of String(text ?? '').matchAll(re)) {
    if (!ids.includes(m[1])) ids.push(m[1]);
  }
  return ids;
}

/**
 * The Pre-Requirements part of a description: from a line that mentions it to the
 * first blank line. Series lists ("Act 1 ...: link") elsewhere aren't prerequisites.
 */
function prereqBlock(description) {
  const lines = String(description ?? '').split(/\r?\n/);
  const start = lines.findIndex((l) => /pre[\s-]?req/i.test(l));
  if (start < 0) return '';
  const out = [lines[start]];
  for (const line of lines.slice(start + 1)) {
    if (!line.trim()) break;
    out.push(line);
  }
  return out.join('\n');
}

function amberItems(body, label) {
  const items = body && body.data && (body.data.items ?? body.data);
  if (!items || typeof items !== 'object') {
    throw new Error(`${label}: no data in the Amber response`);
  }
  return items;
}

/** Flat list of achievements from Amber's achievement groups. */
function flattenAchievements(groups) {
  const out = [];
  for (const group of Object.values(groups)) {
    for (const a of Object.values(group.achievementList ?? {})) {
      const title = a.details && a.details[0] ? a.details[0].title : '';
      out.push({ id: a.id, title, version: a.version ?? null, group: group.name, tasks: a.tasks ?? [] });
    }
  }
  return out;
}
