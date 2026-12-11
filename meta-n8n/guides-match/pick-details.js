// Picks the quest chapters whose sub-quest titles are worth fetching: world quest
// series from the regions that have achievements in tracked versions. Amber's quest
// list has no version, so a chapter's region icon stands in for it.
const cfg = $('Config').first().json;
const quests = Object.values(amberItems($('Fetch Amber Quests').first().json, 'Amber quests'));
const achievements = flattenAchievements(amberItems($('Fetch Amber Achievements').first().json, 'Amber achievements'));
const byId = new Map(quests.map((q) => [Number(q.id), q]));

const recentIcons = new Set();
for (const a of achievements) {
  if (!versionAtLeast(a.version, cfg.minVersion)) continue;
  for (const task of a.tasks) {
    for (const ref of task.questList ?? []) {
      const chapter = byId.get(Number(ref.chapterId));
      if (chapter && chapter.chapterIcon) recentIcons.add(chapter.chapterIcon);
    }
  }
}

const ids = quests
  .filter((q) => q.type === 'wq' && (q.chapterCount ?? 1) > 1 && recentIcons.has(q.chapterIcon))
  .map((q) => Number(q.id))
  .sort((a, b) => a - b);

if (ids.length === 0) {
  // Keep the run going: the plain match still has chapter titles.
  return [{ json: { id: null, recentIcons: [...recentIcons] } }];
}
return ids.map((id) => ({ json: { id, recentIcons: [...recentIcons] } }));
