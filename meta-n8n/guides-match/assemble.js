// Checks the LLM's answer against what it was offered and builds guides.json.
// An answer that names anything it wasn't given is dropped, and that video stays
// "none" instead of carrying a guess.
const cfg = $('Config').first().json;
const plain = $('Plain Match').first().json;
const input = $input.first().json;

const entries = plain.entries.map((e) => ({ ...e }));
const byId = new Map(entries.map((e) => [e.video_id, e]));
const asked = new Map(plain.asked.map((a) => [a.video_id, a]));
const tracked = new Set(plain.trackedIds);
const known = {
  c: new Set(plain.knownChapterIds),
  s: new Set(plain.knownStoryIds),
  a: new Set(plain.knownAchievementIds),
};
const aq = new Set(plain.aqChapterIds);
const rejected = [];

function reject(videoId, reason) {
  rejected.push({ video_id: videoId, reason });
}

function strings(value, max, maxLen) {
  if (!Array.isArray(value)) return null;
  if (value.length > max) return null;
  if (!value.every((s) => typeof s === 'string' && s.trim() && s.length <= maxLen)) return null;
  return [...new Set(value.map((s) => s.trim()))];
}

function applyQuestAnswer(entry, ask, r) {
  if (!GUIDE_KINDS.includes(r.kind)) return `kind ${JSON.stringify(r.kind)} is not allowed`;
  const picks = strings(r.picks ?? [], 10, 24);
  if (!picks) return 'picks is not a list of keys';
  const offered = new Set(ask.candidates);
  const quests = [];
  const achievementIds = [];
  let archon = false;
  for (const key of picks) {
    const m = key.match(/^([csa]):(\d+)$/);
    if (!m || !offered.has(key) || !known[m[1]].has(Number(m[2]))) return `${key} was not one of its candidates`;
    const id = Number(m[2]);
    if (m[1] === 'a') achievementIds.push(id);
    else if (m[1] === 's') quests.push({ chapter_id: Number(plain.storyChapters[id]), story_id: id });
    else quests.push({ chapter_id: id, story_id: null });
    if (m[1] !== 'a' && aq.has(quests[quests.length - 1].chapter_id)) archon = true;
  }
  if (r.kind === 'world_quest' && quests.length === 0) return 'world_quest without a quest pick';
  if (r.kind === 'achievement' && achievementIds.length === 0) return 'achievement without an achievement pick';
  let subAreas = [];
  if (r.kind === 'chest_route') {
    subAreas = strings(r.sub_areas ?? [], 12, 80);
    if (!subAreas) return 'sub_areas is not a list of names';
  }
  // Keep what the plain pass already found for a video named "A + B".
  for (const q of quests) {
    if (!entry.quests.some((x) => x.chapter_id === q.chapter_id && x.story_id === q.story_id)) entry.quests.push(q);
  }
  for (const id of achievementIds) if (!entry.achievement_ids.includes(id)) entry.achievement_ids.push(id);
  entry.kind = r.kind;
  if (r.kind === 'chest_route') entry.sub_areas = subAreas;
  if (archon) entry.dropped_reason = 'archon';
  entry.matched_by = 'llm';
  return null;
}

function applyPrereqAnswer(entry, r) {
  const ids = strings(r.prereq_video_ids ?? [], 30, 11);
  if (!ids) return 'prereq_video_ids is not a list of IDs';
  const bad = ids.filter((id) => !VIDEO_ID_RE.test(id) || !tracked.has(id) || id === entry.video_id);
  if (bad.length) return `prerequisites ${bad.join(', ')} are not tracked videos`;
  entry.prereq_video_ids = ids;
  entry.prereq_from = 'llm';
  return null;
}

if (plain.needsLlm) {
  const choice = input && Array.isArray(input.choices) ? input.choices[0] : null;
  if (!choice) throw new Error('LLM: no completion in the response');
  if (['length', 'MAX_TOKENS'].includes(choice.finish_reason)) {
    throw new Error('LLM: the answer was cut off (raise META_LLM_MAX_TOKENS or leave it blank)');
  }
  const content = String((choice.message && choice.message.content) ?? '')
    .trim()
    .replace(/^```(?:json)?\s*/i, '')
    .replace(/\s*```$/, '');
  let parsed;
  try {
    parsed = JSON.parse(content);
  } catch (err) {
    throw new Error(`LLM: the answer is not JSON (${err.message})`);
  }
  const results = parsed && Array.isArray(parsed.results) ? parsed.results : [];
  const answered = new Set();
  for (const r of results) {
    const id = r && r.video_id;
    const ask = asked.get(id);
    if (!ask || answered.has(id)) {
      reject(String(id), ask ? 'answered twice' : 'not a video it was asked about');
      continue;
    }
    answered.add(id);
    const entry = byId.get(id);
    if (ask.ask_quest) {
      const before = JSON.stringify(entry);
      const problem = applyQuestAnswer(entry, ask, r);
      if (problem) {
        Object.assign(entry, JSON.parse(before));
        reject(id, problem);
      }
    }
    if (ask.ask_prereq) {
      const problem = applyPrereqAnswer(entry, r);
      if (problem) reject(id, problem);
    }
  }
  for (const id of asked.keys()) if (!answered.has(id)) reject(id, 'no answer');
}

// Last checks on everything, plain matches included.
for (const e of entries) {
  const problems = [];
  if (!GUIDE_KINDS.includes(e.kind)) problems.push(`kind ${e.kind}`);
  for (const q of e.quests) if (!known.c.has(q.chapter_id) || (q.story_id !== null && !known.s.has(q.story_id))) problems.push(`quest ${q.chapter_id}/${q.story_id}`);
  for (const id of e.achievement_ids) if (!known.a.has(id)) problems.push(`achievement ${id}`);
  e.prereq_video_ids = e.prereq_video_ids.filter((id) => tracked.has(id) && id !== e.video_id);
  if (e.quests.some((q) => aq.has(q.chapter_id))) e.dropped_reason = 'archon';
  if (e.oculus && (!OCULUS_KINDS.includes(e.oculus.element) || !(e.oculus.count > 0))) problems.push('oculus');
  if (problems.length) {
    reject(e.video_id, `failed checks: ${problems.join('; ')}`);
    Object.assign(e, { kind: 'other', quests: [], series: null, achievement_ids: [], oculus: null, matched_by: 'none' });
  }
}

const count = (fn) => entries.filter(fn).length;
const guides = {
  schema_version: 1,
  generated_at: new Date().toISOString(),
  amber_version: plain.amberVersion,
  min_version: cfg.minVersion,
  stats: {
    videos: entries.length,
    plain: count((e) => e.matched_by === 'plain'),
    llm: count((e) => e.matched_by === 'llm'),
    none: count((e) => e.matched_by === 'none'),
    dropped: count((e) => e.dropped_reason !== null),
  },
  videos: entries,
};

return [{ json: { guides, guidesJson: `${JSON.stringify(guides, null, 2)}\n`, rejected } }];
