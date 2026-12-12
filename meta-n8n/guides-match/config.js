// Settings from the environment, plus last run's guides.json so unchanged videos
// keep their LLM answers instead of being asked again.
const fs = require('fs');

const env = (name, fallback = '') => String($env[name] ?? fallback).trim() || fallback;
const int = (name, fallback, min, max) => {
  const n = Number.parseInt(env(name, ''), 10);
  return Number.isFinite(n) ? Math.min(Math.max(n, min), max) : fallback;
};

const outputPath = env('GUIDES_OUTPUT_PATH', '/data/meta/guides.json');
const minVersion = env('GUIDES_MIN_VERSION', '7.0');
if (!/^\d+\.\d+$/.test(minVersion)) throw new Error(`GUIDES_MIN_VERSION must look like 7.0, not ${minVersion}`);

const maxTokens = Number.parseInt(env('META_LLM_MAX_TOKENS', ''), 10);

// local: write guides.json only. r2_worker: upload it to the app only. both: do both.
// On the VM use both: the local copy is what the next run reuses LLM answers from.
const publishMode = env('GUIDES_PUBLISH_MODE', 'local').toLowerCase();
if (!['local', 'r2_worker', 'both'].includes(publishMode)) {
  throw new Error(`GUIDES_PUBLISH_MODE must be one of local, r2_worker, both (got ${publishMode})`);
}

let previous = null;
try {
  const old = JSON.parse(fs.readFileSync(outputPath, 'utf8'));
  if (old && old.schema_version === 1 && Array.isArray(old.videos)) {
    previous = {
      amber_version: old.amber_version,
      videos: Object.fromEntries(old.videos.map((v) => [v.video_id, v])),
    };
  }
} catch {
  // First run, or an unreadable file: match everything again.
}

return [{
  json: {
    apiUrl: env('GUIDES_API_URL', 'http://host.docker.internal:5173').replace(/\/+$/, ''),
    ambrBaseUrl: env('GUIDES_AMBR_BASE_URL', 'https://gi.yatta.moe/api/v2/en').replace(/\/+$/, ''),
    outputPath,
    publishMode,
    minVersion,
    maxCandidates: int('GUIDES_MAX_CANDIDATES', 15, 3, 30),
    maxDescriptionChars: int('GUIDES_MAX_DESCRIPTION_CHARS', 3000, 500, 10000),
    llmBaseUrl: env('META_LLM_BASE_URL', 'https://api.openai.com/v1').replace(/\/+$/, ''),
    llmModel: env('GUIDES_LLM_MODEL', '') || env('META_LLM_MODEL', 'gpt-4o-mini'),
    llmMaxTokens: Number.isFinite(maxTokens) && maxTokens >= 1024 ? maxTokens : null,
    previous,
  },
}];
