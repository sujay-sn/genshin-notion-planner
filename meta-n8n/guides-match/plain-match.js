// Plain match: titles against Amber quest chapters, sub-quests and achievements,
// plus pattern rules for videos that aren't quests. Whatever is left goes to the
// LLM with a short list of Amber candidates to pick from.
const crypto = require('crypto');

const cfg = $('Config').first().json;
const fetched = $('Fetch Guide Videos').first().json;
if (!fetched || !Array.isArray(fetched.videos)) {
  throw new Error('Guide videos: no list from the Worker (check GUIDES_API_URL and GUIDES_SYNC_TOKEN)');
}
const videos = fetched.videos;
const questItems = amberItems($('Fetch Amber Quests').first().json, 'Amber quests');
const achievements = flattenAchievements(amberItems($('Fetch Amber Achievements').first().json, 'Amber achievements'));
const details = $input.all().map((i) => i.json).filter((d) => d && d.data && d.data.info);
const recentIcons = new Set($('Pick Quest Details').first().json.recentIcons ?? []);

/* ---------- Amber indexes ---------- */

const chapters = Object.values(questItems).map((q) => ({
  id: Number(q.id),
  type: q.type ?? null,
  title: q.chapterTitle ?? '',
  series: String(q.chapterNum ?? '').replace(/:\s*(Chapter|Act|Part)\s+[IVX\d]+$|:\s*Finale$/i, '').trim() || null,
  icon: q.chapterIcon ?? null,
  count: q.chapterCount ?? 1,
}));
const chapterById = new Map(chapters.map((c) => [c.id, c]));
const stories = [];
for (const d of details) {
  const chapter = chapterById.get(Number(d.data.info.id));
  if (!chapter) continue;
  for (const s of Object.values(d.data.storyList ?? {})) {
    if (s && s.info && s.info.title) stories.push({ id: Number(s.id), chapter, title: s.info.title });
  }
}
const recentAchievements = achievements.filter((a) => versionAtLeast(a.version, cfg.minVersion));

function indexBy(list, key) {
  const map = new Map();
  for (const item of list) {
    const k = norm(key(item));
    if (!k) continue;
    if (!map.has(k)) map.set(k, []);
    map.get(k).push(item);
  }
  return map;
}
const chapterIndex = indexBy(chapters, (c) => c.title);
const storyIndex = indexBy(stories, (s) => s.title);
const achievementIndex = indexBy(achievements, (a) => a.title);
// "Winner Takes All" is a sub-quest only an achievement's task names.
const subQuestIndex = new Map();
for (const a of achievements) {
  for (const task of a.tasks) {
    for (const ref of task.questList ?? []) {
      const k = norm(ref.questTitle);
      if (!k) continue;
      if (!subQuestIndex.has(k)) subQuestIndex.set(k, []);
      subQuestIndex.get(k).push(a);
    }
  }
}

/** Single quests have no icon in Amber, so they always stay in reach. */
function inScope(c) {
  return !c.icon || recentIcons.size === 0 || recentIcons.has(c.icon);
}

function rankChapter(c) {
  return (recentIcons.has(c.icon) ? 4 : 0) + (c.type === 'wq' ? 2 : 0) + c.id / 1e6;
}
function best(list, chapterOf) {
  return [...list].sort((a, b) => rankChapter(chapterOf(b)) - rankChapter(chapterOf(a)))[0];
}
function newestAchievement(list) {
  const recent = list.filter((a) => versionAtLeast(a.version, cfg.minVersion));
  return [...(recent.length ? recent : list)].sort((a, b) => b.id - a.id)[0];
}

/** A quest name to a chapter, or to a sub-quest inside one. */
function matchQuest(name) {
  const n = norm(String(name).replace(/^act\s+\d+\s*:?\s*/i, ''));
  if (!n) return null;
  if (storyIndex.has(n)) {
    const s = best(storyIndex.get(n), (x) => x.chapter);
    return { chapter: s.chapter, story: s.chapter.count > 1 ? s : null };
  }
  if (chapterIndex.has(n)) return { chapter: best(chapterIndex.get(n), (c) => c), story: null };
  if (n.length < 12) return null;
  // A typo or one changed word: close enough, and nothing else is as close.
  const limit = Math.min(2, Math.floor(n.length * 0.15));
  const near = [];
  for (const s of stories) near.push({ d: levenshtein(n, norm(s.title)), chapter: s.chapter, story: s });
  for (const c of chapters) {
    if (!inScope(c)) continue;
    near.push({ d: levenshtein(n, norm(c.title)), chapter: c, story: null });
  }
  const hits = near.filter((h) => h.d <= limit).sort((a, b) => a.d - b.d);
  if (hits.length === 0 || (hits.length > 1 && hits[1].d === hits[0].d && hits[1].chapter !== hits[0].chapter)) {
    return null;
  }
  const hit = hits[0];
  return { chapter: hit.chapter, story: hit.story && hit.chapter.count > 1 ? hit.story : null };
}

function matchAchievement(name) {
  const n = norm(name);
  if (achievementIndex.has(n)) return newestAchievement(achievementIndex.get(n));
  if (subQuestIndex.has(n)) return newestAchievement(subQuestIndex.get(n));
  return null;
}

/** Achievements whose tasks finish this quest. */
function achievementsFor(match) {
  const ids = [];
  for (const a of achievements) {
    for (const task of a.tasks) {
      for (const ref of task.questList ?? []) {
        const hit = match.story
          ? Number(ref.id) === match.story.id
          : Number(ref.chapterId) === match.chapter.id;
        if (hit && !ids.includes(a.id)) ids.push(a.id);
      }
    }
  }
  return ids;
}

/* ---------- pattern rules ---------- */

const PATTERNS = [
  ['shrine', /shrine of depths/i],
  ['local_legend', /\blocal legends?\b/i],
  ['unlock', /statue of (the )?seven|^how to unlock\b/i],
  ['collectible', /shadow wingdrop|firearms accessor|treasure vaults?\b|secret notes?\b/i],
  ['puzzle', /^all \d+ shadow realms?\b/i],
];

function classify(clean, tail) {
  const oculus = clean.match(/\ball\s+(\d+)\s+([a-z]+culus)\s+locations?\b/i);
  if (oculus && OCULUS_KINDS.includes(oculus[2].toLowerCase())) {
    return { kind: 'oculus_route', oculus: { element: oculus[2].toLowerCase(), count: Number(oculus[1]) } };
  }
  if (/\bchest locations?\b/i.test(clean)) {
    const areas = tail && !/follow along|in depth/i.test(tail)
      ? tail.split(/\s*\+\s*/).map((s) => s.trim()).filter(Boolean)
      : [];
    return { kind: 'chest_route', sub_areas: areas };
  }
  for (const [kind, re] of PATTERNS) {
    if (re.test(clean)) return { kind };
  }
  return null;
}

/* ---------- per video ---------- */

const trackedIds = new Set(videos.map((v) => v.video_id));

function emptyEntry(v, clean) {
  return {
    video_id: v.video_id,
    playlist_id: v.playlist_id,
    version: v.version ?? null,
    region: v.region ?? null,
    title: clean,
    changed_at: v.changed_at,
    kind: 'other',
    quests: [],
    series: null,
    achievement_ids: [],
    sub_areas: [],
    oculus: null,
    prereq_video_ids: [],
    prereq_from: null,
    dropped_reason: null,
    matched_by: 'none',
  };
}

function plainMatch(v) {
  const clean = cleanTitle(v.title);
  const [head, ...rest] = clean.split(' | ');
  const tail = rest.join(' | ');
  const entry = emptyEntry(v, clean);
  const block = prereqBlock(v.description);
  entry.prereq_video_ids = linkedVideoIds(block).filter((id) => id !== v.video_id && trackedIds.has(id));
  if (entry.prereq_video_ids.length) entry.prereq_from = 'description';
  const prereqText = block && entry.prereq_video_ids.length === 0 ? block : '';

  const parts = head.replace(/\s+meeting point( quest)?$/i, '').split(/\s+-\s+/);
  const attachAchievements = () => {
    for (const part of parts) {
      const a = matchAchievement(part.replace(/\s+achievement$/i, ''));
      if (a && !entry.achievement_ids.includes(a.id)) entry.achievement_ids.push(a.id);
    }
  };

  const pattern = classify(clean, tail);
  if (pattern) {
    Object.assign(entry, pattern, { matched_by: 'plain' });
    attachAchievements();
    return { entry, prereqText };
  }

  const names = parts[0].split(/\s+\+\s+/);
  const matches = names.map(matchQuest);
  if (!matches.some(Boolean)) {
    // "An Ark That Used to Be a Soul - Her Palace Collapses Into the Blizzard": the
    // part after the dash is a one-quest chapter, so the video is that quest.
    const single = parts.slice(1).map(matchQuest).find((m) => m && m.chapter.count === 1);
    if (single) matches[0] = single;
  }
  if (matches.some(Boolean)) {
    for (const m of matches.filter(Boolean)) {
      if (m.chapter.type === 'aq') entry.dropped_reason = 'archon';
      entry.quests.push({ chapter_id: m.chapter.id, story_id: m.story ? m.story.id : null });
      for (const id of achievementsFor(m)) {
        if (!entry.achievement_ids.includes(id)) entry.achievement_ids.push(id);
      }
    }
    const first = matches.find(Boolean);
    entry.series = first.story ? first.chapter.title : first.chapter.series;
    entry.kind = 'world_quest';
    entry.matched_by = 'plain';
    attachAchievements();
    if (matches.every(Boolean)) return { entry, prereqText };
    return { entry, prereqText, partial: names.filter((_, i) => !matches[i]) };
  }

  attachAchievements();
  if (entry.achievement_ids.length) {
    entry.kind = 'achievement';
    entry.matched_by = 'plain';
    return { entry, prereqText };
  }
  return { entry, prereqText, leftover: true };
}

/* ---------- candidates for the LLM ---------- */

function tokens(text) {
  return new Set(norm(text).split(' ').filter((t) => t.length > 2));
}
function overlap(a, b) {
  let shared = 0;
  for (const t of a) if (b.has(t)) shared += 1;
  return shared / Math.max(1, Math.min(a.size, b.size));
}

const candidatePool = [
  ...chapters
    .filter(inScope)
    .map((c) => ({ key: `c:${c.id}`, label: `${c.type} chapter: ${c.title}${c.series ? ` (${c.series})` : ''}`, text: `${c.title} ${c.series ?? ''}` })),
  ...stories.map((s) => ({ key: `s:${s.id}`, label: `${s.chapter.type} sub-quest: ${s.title} (in ${s.chapter.title})`, text: `${s.title} ${s.chapter.title}` })),
  ...recentAchievements.map((a) => ({ key: `a:${a.id}`, label: `achievement ${a.version}: ${a.title} (${a.group})`, text: a.title })),
].map((c) => ({ ...c, tokens: tokens(c.text) }));

function candidatesFor(clean) {
  const want = tokens(clean.split(' | ')[0]);
  return candidatePool
    .map((c) => ({ c, score: overlap(want, c.tokens) }))
    .filter((x) => x.score > 0)
    .sort((a, b) => b.score - a.score)
    .slice(0, cfg.maxCandidates)
    .map(({ c }) => ({ key: c.key, label: c.label }));
}

/* ---------- run ---------- */

const amberVersion = crypto
  .createHash('sha256')
  .update(JSON.stringify([chapters.map((c) => [c.id, c.title, c.type]), achievements.map((a) => [a.id, a.title]), stories.map((s) => [s.id, s.title])]))
  .digest('hex')
  .slice(0, 12);
const previous = cfg.previous && cfg.previous.amber_version === amberVersion ? cfg.previous.videos : {};

const entries = [];
const toAsk = [];
for (const v of videos) {
  const result = plainMatch(v);
  const { entry } = result;
  const askQuest = Boolean(result.leftover || result.partial);
  const askPrereq = Boolean(result.prereqText);
  if (askQuest || askPrereq) {
    const before = previous[v.video_id];
    const llmBefore = before && (before.matched_by === 'llm' || before.prereq_from === 'llm');
    if (llmBefore && before.changed_at === v.changed_at) {
      // Same text, same Amber data: last run's answer still holds.
      entries.push({ ...before, region: entry.region, version: entry.version });
      continue;
    }
    toAsk.push({
      video_id: v.video_id,
      title: entry.title,
      region: entry.region,
      version: entry.version,
      description: String(v.description ?? '').slice(0, cfg.maxDescriptionChars),
      ask_quest: askQuest,
      ask_prereq: askPrereq,
      candidates: askQuest ? candidatesFor(entry.title) : [],
    });
  }
  entries.push(entry);
}

const trackedList = videos.map((v) => ({ video_id: v.video_id, title: cleanTitle(v.title) }));
let llmRequestBody = null;
if (toAsk.length > 0) {
  const system = [
    'You sort Genshin Impact exploration guide videos by KyoStinV.',
    'For each video you get its title, description and a numbered list of Amber candidates (quests, sub-quests, achievements).',
    'Answer only from the candidates given for that video. Never name a quest or achievement that is not in its list.',
    `kind is one of: ${GUIDE_KINDS.join(', ')}.`,
    'picks: the candidate keys the video completes; [] when none fit.',
    'prereq_video_ids: only when ask_prereq is true, the video IDs from the tracked list that the description names as Pre-Requirements; [] otherwise.',
    'sub_areas: for chest routes only, the map sub-areas the title or description names; [] otherwise.',
    'Reply with one JSON object: {"results":[{"video_id":"...","kind":"...","picks":[],"prereq_video_ids":[],"sub_areas":[]}]} and nothing else.',
  ].join('\n');
  const user = JSON.stringify({ videos: toAsk, tracked_videos: trackedList });
  llmRequestBody = {
    model: cfg.llmModel,
    temperature: 0,
    response_format: { type: 'json_object' },
    messages: [
      { role: 'system', content: system },
      { role: 'user', content: user },
    ],
  };
  if (cfg.llmMaxTokens) llmRequestBody.max_tokens = cfg.llmMaxTokens;
}

return [{
  json: {
    needsLlm: toAsk.length > 0,
    amberVersion,
    entries,
    asked: toAsk.map((a) => ({ video_id: a.video_id, ask_quest: a.ask_quest, ask_prereq: a.ask_prereq, candidates: a.candidates.map((c) => c.key) })),
    trackedIds: [...trackedIds],
    aqChapterIds: chapters.filter((c) => c.type === 'aq').map((c) => c.id),
    knownChapterIds: chapters.map((c) => c.id),
    knownStoryIds: stories.map((s) => s.id),
    knownAchievementIds: achievements.map((a) => a.id),
    storyChapters: Object.fromEntries(stories.map((s) => [s.id, s.chapter.id])),
    llmRequestBody,
    stats: {
      videos: videos.length,
      plain: entries.filter((e) => e.matched_by === 'plain').length,
      asked: toAsk.length,
      reused: entries.filter((e) => e.matched_by === 'llm').length,
    },
  },
}];
