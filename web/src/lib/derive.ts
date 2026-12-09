import type {
  CharacterEntrySnapshot,
  DailyNotesSnapshot,
  MaterialSnapshot,
  ResinStepSnapshot,
  SnapshotV1,
  TeamSlotSnapshot,
  TeamSnapshot,
  TeamState,
} from "../types/snapshot.ts";
import { sanitizeHttpUrl } from "./elements.ts";
import { itemKeyOf } from "./materialKey.ts";
import type { BudgeterOverworldTask } from "./resinBudgeter.ts";
import { formatDurationCompact } from "./time.ts";

/* ---------- characters ---------- */

export function characterKey(char: CharacterEntrySnapshot): string {
  if (char.hoyo_id !== null) return String(char.hoyo_id);
  return slugify(char.name);
}

export function slugify(name: string): string {
  return name
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
}

/** The character the app is "about" right now: highest-priority build, else first owned 5-star. */
export function focusCharacter(
  characters: readonly CharacterEntrySnapshot[],
): CharacterEntrySnapshot | null {
  const building = characters
    .filter((c) => c.building)
    .sort(
      (a, b) =>
        (a.priority ?? Number.POSITIVE_INFINITY) -
        (b.priority ?? Number.POSITIVE_INFINITY),
    );
  if (building.length > 0) return building[0];
  const withArt = characters.find((c) => characterArt(c).cutout !== null);
  return withArt ?? characters[0] ?? null;
}

export interface CharacterArt {
  /** Transparent official cutout (HoYoLAB character image). */
  cutout: string | null;
  /** Wide namecard used as a blurred world backdrop. */
  backdrop: string | null;
  /** Square avatar icon. */
  avatar: string | null;
}

export function characterArt(char: CharacterEntrySnapshot | null | undefined): CharacterArt {
  if (!char) return { cutout: null, backdrop: null, avatar: null };
  return {
    cutout: sanitizeHttpUrl(char.roster?.display_image ?? null),
    backdrop: sanitizeHttpUrl(char.cover ?? null),
    avatar: sanitizeHttpUrl(char.icon ?? char.roster?.icon ?? null),
  };
}

export function buildCharacterIndex(characters: readonly CharacterEntrySnapshot[]) {
  const byName = new Map<string, CharacterEntrySnapshot>();
  const byId = new Map<number, CharacterEntrySnapshot>();
  for (const char of characters) {
    byName.set(char.name.trim().toLowerCase(), char);
    if (char.hoyo_id !== null) byId.set(char.hoyo_id, char);
  }
  return {
    byName: (name: string | null | undefined) =>
      name ? (byName.get(name.trim().toLowerCase()) ?? null) : null,
    byId: (id: number | null | undefined) =>
      id === null || id === undefined ? null : (byId.get(id) ?? null),
  };
}

export type CharacterIndex = ReturnType<typeof buildCharacterIndex>;

export function readinessPct(char: CharacterEntrySnapshot): number | null {
  const score = char.recommendation?.readiness_score;
  if (typeof score !== "number" || !Number.isFinite(score)) return null;
  return Math.max(0, Math.min(100, Math.round(score * 100)));
}

/* ---------- build checklist ---------- */

export interface CheckItem {
  label: string;
  ok: boolean;
  /** Present when the check is a measurable "current / target" pair. */
  current?: number;
  target?: number;
  unit?: string;
  /** Extra context for a passed check, e.g. which meta set option the artifacts satisfy. */
  detail?: string;
  /** A stat target (ER, CRIT, EM...): "perfect later", so it never holds a build back. */
  later?: boolean;
}

const RATIO_RE = /^(.*?)\s+([\d.?]+)(%?)\s*\/\s*([\d.]+)(%?)$/;

/**
 * Turns the engine's "Set OK · Fix Goblet · ER 117%/105% · CRIT Rate 57.5/60"
 * string into structured checklist items.
 */
export function parseBuildCheck(raw: string | null | undefined): CheckItem[] {
  if (!raw) return [];
  return raw
    .split(/\s*·\s*/)
    .map((part) => part.trim())
    .filter((part) => part.length > 0 && part !== "—")
    .map((part): CheckItem => {
      const ratio = RATIO_RE.exec(part);
      if (ratio) {
        const [, name, cur, curPct, target, targetPct] = ratio;
        const unit = curPct || targetPct ? "%" : "";
        const current = cur === "?" ? Number.NaN : Number(cur);
        const goal = Number(target);
        const ok = Number.isFinite(current) && current + 1e-6 >= goal;
        return {
          label: name.trim(),
          ok,
          current: Number.isFinite(current) ? current : undefined,
          target: goal,
          unit,
        };
      }
      if (/\bOK$/i.test(part)) {
        return { label: part.replace(/\s*OK$/i, "").trim() || part, ok: true };
      }
      return { label: part, ok: false };
    });
}

export function describeCheck(item: CheckItem): string {
  if (item.target === undefined) {
    if (item.ok) {
      const verb = /stats$/i.test(item.label) ? "are" : "is";
      return item.detail
        ? `${item.label} ${verb} done with ${item.detail}`
        : `${item.label} ${verb} done`;
    }
    if (/^need\b/i.test(item.label)) return item.label.replace(/^need/i, "Get");
    // Main stats can't be rerolled, only swapped for another piece.
    if (/^fix\b/i.test(item.label)) return item.label.replace(/^fix/i, "Swap");
    if (/^no artifacts$/i.test(item.label)) return "Equip artifacts";
    return item.label;
  }
  const unit = item.unit ?? "";
  const cur = item.current === undefined ? "unknown" : `${formatNumber(item.current)}${unit}`;
  return `${expandStatName(item.label)} ${cur} of ${formatNumber(item.target)}${unit}`;
}

function expandStatName(label: string): string {
  if (label === "ER") return "Energy Recharge";
  if (label === "EM") return "Elemental Mastery";
  return label;
}

/**
 * Says which set option a passed "Set" check matched, so a meta alternative
 * (4pc Gladiator's Finale instead of the best-in-slot set) doesn't read as a contradiction.
 */
export function withMatchedSet(
  items: readonly CheckItem[],
  matchedSet: string | null | undefined,
  recommendedSet: string | null | undefined,
): CheckItem[] {
  const matched = matchedSet?.trim();
  if (!matched) return [...items];
  const isAlternative = matched !== (recommendedSet ?? "").trim();
  const detail = isAlternative ? `${matched}, a meta alternative` : matched;
  return items.map((item) =>
    item.ok && item.target === undefined && /^set$/i.test(item.label) ? { ...item, detail } : item,
  );
}

const TALENT_WORK: readonly (readonly ["normal" | "skill" | "burst", string])[] = [
  ["normal", "Normal attack"],
  ["skill", "Skill"],
  ["burst", "Burst"],
];

/** Weapons are always levelled to 90 by the planner. */
const WEAPON_TARGET_LEVEL = 90;

/**
 * Everything a character's build checks: level, talents and weapon level first, then the
 * engine's artifact and stat checks. Items that are already done come back with `ok`.
 */
export function remainingWork(char: CharacterEntrySnapshot): CheckItem[] {
  const items: CheckItem[] = [];
  const roster = char.roster;
  const rec = char.recommendation;
  if (roster && rec?.target_level && roster.level < rec.target_level) {
    items.push({ label: "Level", ok: false, current: roster.level, target: rec.target_level });
  }
  if (roster?.talents && rec) {
    for (const [key, label] of TALENT_WORK) {
      const target = rec.target_talents[key];
      const current = roster.talents[key] ?? 0;
      if (target !== null && current < target) {
        items.push({ label, ok: false, current, target });
      }
    }
  }
  if (rec && !rec.weapon_level_ready && roster) {
    items.push({ label: "Weapon level", ok: false, current: roster.weapon.level, target: WEAPON_TARGET_LEVEL });
  }
  const checks = withMatchedSet(
    parseBuildCheck(char.build_check || rec?.build_check),
    rec?.matched_set,
    rec?.recommended_set || char.recommended_set,
  ).map((item) => (item.target !== undefined ? { ...item, later: true } : item));
  return [...items, ...checks];
}

const GUARANTEED_LABELS = new Set(["Level", "Weapon level", ...TALENT_WORK.map(([, label]) => label)]);

export interface CharacterPlan {
  /** Level, talents and weapon: "Level 80 → 90", "Skill 4 → 8", "Weapon 20 → 90". */
  guaranteed: string[];
  /** Artifact set, main stats and pieces still to get or level. */
  artifacts: string[];
  /** Stat targets to perfect later. They don't count as left. */
  later: string[];
  /** How many items are left in all, not counting "perfect later". */
  left: number;
}

/** What's left on a character's build: guaranteed materials, artifacts, and what can wait. */
export function characterPlan(char: CharacterEntrySnapshot): CharacterPlan {
  const guaranteed: string[] = [];
  const artifacts: string[] = [];
  const later: string[] = [];
  for (const item of remainingWork(char)) {
    if (item.ok) continue;
    if (item.later) {
      later.push(describeCheck(item));
    } else if (GUARANTEED_LABELS.has(item.label) && item.current !== undefined && item.target !== undefined) {
      const name = item.label === "Weapon level" ? "Weapon" : item.label;
      guaranteed.push(`${name} ${item.current} → ${item.target}`);
    } else {
      artifacts.push(describeCheck(item));
    }
  }
  return { guaranteed, artifacts, later, left: guaranteed.length + artifacts.length };
}

export function formatNumber(value: number): string {
  if (Math.abs(value) >= 1000) return Math.round(value).toLocaleString("en-US");
  return Number.isInteger(value) ? String(value) : value.toFixed(1);
}

/* ---------- days and farming ---------- */

const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"] as const;
const WEEKDAY_NAMES = [
  "Sunday",
  "Monday",
  "Tuesday",
  "Wednesday",
  "Thursday",
  "Friday",
  "Saturday",
] as const;

/** Weekday of the Asia server day ("2026-12-08" -> "Tue"). */
export function serverWeekday(serverDay: string): (typeof WEEKDAYS)[number] | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(serverDay);
  if (!m) return null;
  const date = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3])));
  return WEEKDAYS[date.getUTCDay()];
}

export function serverWeekdayName(serverDay: string): string {
  const short = serverWeekday(serverDay);
  if (!short) return "Today";
  return WEEKDAY_NAMES[WEEKDAYS.indexOf(short)];
}

export function longServerDate(serverDay: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(serverDay);
  if (!m) return serverDay;
  const date = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3])));
  return new Intl.DateTimeFormat("en-US", {
    month: "long",
    day: "numeric",
    timeZone: "UTC",
  }).format(date);
}

/** Shift a "YYYY-MM-DD" server day by whole days. */
export function addServerDays(serverDay: string, days: number): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(serverDay);
  if (!m) return serverDay;
  const date = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]) + days));
  return date.toISOString().slice(0, 10);
}

/** How many daily resets have happened since the snapshot's server day ended. */
export function resetsSince(nextResetUtc: string, nowMs: number): number {
  const resetMs = Date.parse(nextResetUtc);
  if (!Number.isFinite(resetMs) || nowMs < resetMs) return 0;
  return Math.floor((nowMs - resetMs) / 86_400_000) + 1;
}

/** The server day it is right now, worked out from the snapshot's day and reset time. */
export function liveServerDay(serverDay: string, nextResetUtc: string, nowMs: number): string {
  return addServerDays(serverDay, resetsSince(nextResetUtc, nowMs));
}

/** Domain materials you are short on whose domain is open on the server day. */
export function farmableToday(
  materials: readonly MaterialSnapshot[],
  serverDay: string,
): MaterialSnapshot[] {
  const day = serverWeekday(serverDay);
  if (!day) return [];
  return materials
    .filter(
      (mat) =>
        (mat.short_by ?? 0) > 0 &&
        mat.farm_days.length > 0 &&
        mat.farm_days.length < 7 &&
        mat.farm_days.includes(day),
    )
    .sort((a, b) => (b.short_by ?? 0) - (a.short_by ?? 0));
}

/* ---------- plans that outlive their day ---------- */

/** Weekdays a run's domain is open, or null when it is open every day (bosses, ley lines). */
export function stepOpenDays(
  step: ResinStepSnapshot,
  materials: readonly MaterialSnapshot[],
): string[] | null {
  const byName = new Map(materials.map((mat) => [mat.name.trim().toLowerCase(), mat]));
  for (const name of step.materials) {
    const mat = byName.get(name.trim().toLowerCase());
    if (mat && mat.farm_days.length > 0 && mat.farm_days.length < 7) return [...mat.farm_days];
  }
  return null;
}

export interface StepAvailability {
  open: boolean;
  /** Full weekday name of the next server day the domain opens, when it's closed. */
  nextOpen: string | null;
}

/** Whether a planned run can be done on the given server day. */
export function stepAvailability(
  step: ResinStepSnapshot,
  materials: readonly MaterialSnapshot[],
  serverDay: string,
): StepAvailability {
  const days = stepOpenDays(step, materials);
  const today = serverWeekday(serverDay);
  if (!days || !today || days.includes(today)) return { open: true, nextOpen: null };
  for (let ahead = 1; ahead <= 7; ahead++) {
    const day = serverWeekday(addServerDays(serverDay, ahead));
    if (day && days.includes(day)) {
      return { open: false, nextOpen: WEEKDAY_NAMES[WEEKDAYS.indexOf(day)] };
    }
  }
  return { open: false, nextOpen: null };
}

export interface DailyChip {
  key: string;
  text: string;
  attention: boolean;
}

/**
 * Status chips from Real-Time Notes. `resetsSince` > 0 means the notes predate a daily
 * reset: commissions are back to zero and expeditions sent out have most likely
 * finished. `elapsedSeconds` counts the transformer down from when the notes were taken.
 */
export function buildDailyChips(
  notes: DailyNotesSnapshot | null,
  { resetsSince = 0, elapsedSeconds = 0 }: { resetsSince?: number; elapsedSeconds?: number } = {},
): DailyChip[] {
  if (!notes) return [];
  const chips: DailyChip[] = [];
  const stale = resetsSince > 0;

  if (stale) {
    chips.push({
      key: "commissions",
      text: `Commissions 0 of ${notes.max_commissions}`,
      attention: true,
    });
  } else {
    const allDone = notes.completed_commissions >= notes.max_commissions;
    const claimed = allDone && notes.commission_reward_claimed;
    chips.push({
      key: "commissions",
      text: claimed
        ? "Commissions done"
        : allDone
          ? "Claim the commission bonus"
          : `Commissions ${notes.completed_commissions} of ${notes.max_commissions}`,
      attention: !claimed,
    });
  }

  if (stale && notes.expeditions_out > 0) {
    chips.push({ key: "expeditions", text: "Collect your expeditions", attention: true });
  } else if (notes.expeditions_finished > 0) {
    chips.push({
      key: "expeditions",
      text: `Collect ${notes.expeditions_finished} expedition${notes.expeditions_finished === 1 ? "" : "s"}`,
      attention: true,
    });
  } else if (notes.expeditions_out < notes.max_expeditions) {
    chips.push({
      key: "expeditions",
      text: `${notes.max_expeditions - notes.expeditions_out} expedition slots free`,
      attention: true,
    });
  }

  if (notes.max_realm_currency > 0 && notes.realm_currency >= notes.max_realm_currency) {
    chips.push({ key: "teapot", text: "Teapot coins are full", attention: true });
  }

  if (notes.transformer_ready_in_seconds !== null) {
    const left = notes.transformer_ready_in_seconds - Math.max(0, elapsedSeconds);
    chips.push(
      left <= 0
        ? { key: "transformer", text: "Transformer is ready", attention: true }
        : {
            key: "transformer",
            text: `Transformer in ${formatDurationCompact(left)}`,
            attention: false,
          },
    );
  }
  return chips;
}

/* ---------- free pickups ---------- */

/**
 * When a local specialty is back: the later of the snapshot's own timer and the app's record
 * of when it was last collected plus the respawn hours. Null once it's back (or unknown).
 */
export function respawnAt(
  backAtUtc: string | null,
  collectedAt: string | null,
  respawnHours: number | null | undefined,
  nowMs: number,
): string | null {
  const candidates: number[] = [];
  const fromSnapshot = backAtUtc ? Date.parse(backAtUtc) : Number.NaN;
  if (Number.isFinite(fromSnapshot)) candidates.push(fromSnapshot);
  const collected = collectedAt ? Date.parse(collectedAt) : Number.NaN;
  if (Number.isFinite(collected) && typeof respawnHours === "number" && respawnHours > 0) {
    candidates.push(collected + respawnHours * 3_600_000);
  }
  const latest = Math.max(...candidates, Number.NEGATIVE_INFINITY);
  return latest > nowMs ? new Date(latest).toISOString() : null;
}

/** Local specialties respawn on a fixed timer, so ticking one restarts it. */
export function tracksRespawn(task: BudgeterOverworldTask): boolean {
  return /specialt/i.test(task.type);
}

export interface PickupGroup {
  key: "gather" | "drops";
  title: string;
  hint: string;
  tasks: BudgeterOverworldTask[];
}

function isGatherable(task: BudgeterOverworldTask): boolean {
  if (/specialt/i.test(task.type)) return true;
  if (/drop|enemy/i.test(task.type)) return false;
  return task.safeMapLink !== null;
}

/**
 * Splits 0-resin tasks into things you gather from the map and enemy drops, each sorted so
 * the items most of your builds need come first.
 */
export function groupPickups(tasks: readonly BudgeterOverworldTask[]): PickupGroup[] {
  const byNeed = (a: BudgeterOverworldTask, b: BudgeterOverworldTask) =>
    b.characters.length - a.characters.length ||
    (b.shortBy ?? 0) - (a.shortBy ?? 0) ||
    a.name.localeCompare(b.name);
  const gather = tasks.filter(isGatherable).sort(byNeed);
  const drops = tasks.filter((task) => !isGatherable(task)).sort(byNeed);
  const groups: PickupGroup[] = [];
  if (gather.length > 0) {
    groups.push({
      key: "gather",
      title: "Gather",
      hint: "Local specialties. The map button opens the route.",
      tasks: gather,
    });
  }
  if (drops.length > 0) {
    groups.push({
      key: "drops",
      title: "Enemy drops",
      hint: "Picked up from enemies while you're out.",
      tasks: drops,
    });
  }
  return groups;
}

/* ---------- daily tasks ---------- */

export interface TodayTask {
  key: string;
  kind: "run" | "pickup";
}

export function runTaskKey(stepKey: string): string {
  return `run:${stepKey}`;
}

export function pickupTaskKey(itemKey: string): string {
  return `pickup:${itemKey}`;
}

export function todayTaskKeys(snapshot: SnapshotV1): string[] {
  const runs = snapshot.resin_plan.steps.map((step) => runTaskKey(step.key));
  const pickups = snapshot.resin_plan.overworld_tasks.map((task) => pickupTaskKey(itemKeyOf(task)));
  return [...runs, ...pickups];
}

/* ---------- teams ---------- */

export interface TeamMemberView {
  name: string;
  role: string;
  required: boolean;
  isSubstitute: boolean;
  substituteFor: string | null;
  missing: boolean;
  character: CharacterEntrySnapshot | null;
}

export function teamMembers(team: TeamSnapshot, index: CharacterIndex): TeamMemberView[] {
  if (team.slots.length > 0) {
    return [...team.slots]
      .sort((a, b) => a.slot_index - b.slot_index)
      .map((slot) => {
        const name = slot.assigned_character ?? slot.requested_character;
        return {
          name,
          role: slot.role,
          required: slot.required,
          isSubstitute: slot.is_substitute,
          substituteFor: slot.is_substitute ? slot.requested_character : null,
          missing: slot.assigned_character === null,
          character:
            slot.assigned_character === null
              ? null
              : (index.byId(slot.assigned_hoyo_id) ?? index.byName(slot.assigned_character)),
        };
      });
  }
  return team.members.map((member) => ({
    name: member.name ?? "Unknown",
    role: "",
    required: false,
    isSubstitute: false,
    substituteFor: null,
    missing: false,
    character: index.byId(member.hoyo_id) ?? index.byName(member.name),
  }));
}

/** The member holding the team back: missing first, then lowest readiness. */
export function teamBottleneck(members: readonly TeamMemberView[]): TeamMemberView | null {
  const missing = members.find((m) => m.missing);
  if (missing) return missing;
  let worst: TeamMemberView | null = null;
  let worstPct = Number.POSITIVE_INFINITY;
  for (const member of members) {
    if (!member.character) continue;
    const pct = readinessPct(member.character);
    if (pct !== null && pct < worstPct) {
      worst = member;
      worstPct = pct;
    }
  }
  return worstPct >= 100 ? null : worst;
}

/** Splits the engine's team notes into the prose and "Key C2 X (C1)" constellation hints. */
export function splitTeamNotes(notes: string): { summary: string; hints: string[] } {
  const parts = notes
    .split(/\s*·\s*/)
    .map((part) => part.trim())
    .filter(Boolean);
  const hints: string[] = [];
  const prose: string[] = [];
  for (const part of parts) {
    if (/^(Key C\d|Sub:|Missing:)/.test(part)) hints.push(part);
    else prose.push(part);
  }
  return { summary: prose.join(" "), hints };
}

/** Building, satisfied or bench. Older snapshots only say whether the team is active. */
export function teamState(team: TeamSnapshot): TeamState {
  return team.state ?? (team.active ? "building" : "bench");
}

/** Slots the team can't do without that nobody on the roster fills: the main DPS and required slots. */
export function unfilledKeySlots(team: TeamSnapshot): TeamSlotSnapshot[] {
  return team.slots.filter(
    (slot) => slot.assigned_character === null && (slot.required || slot.role === "On-Field DPS"),
  );
}

/** Whether the roster can field the team at all. Teams without slot detail are taken as fieldable. */
export function canFieldTeam(team: TeamSnapshot): boolean {
  return unfilledKeySlots(team).length === 0;
}

export interface SharedMembers {
  team: TeamSnapshot;
  names: string[];
}

/**
 * The active team that already uses the most of this team's characters, and who they are.
 * On a tie the earlier team in the list wins.
 */
export function sharedWithActive(team: TeamSnapshot, teams: readonly TeamSnapshot[]): SharedMembers | null {
  if (team.active) return null;
  const mine = new Map<number, string>();
  for (const slot of team.slots) {
    if (slot.assigned_hoyo_id !== null && slot.assigned_character !== null) {
      mine.set(slot.assigned_hoyo_id, slot.assigned_character);
    }
  }
  let best: SharedMembers | null = null;
  for (const other of teams) {
    if (!other.active || other.key === team.key) continue;
    const names = other.slots
      .filter((slot) => slot.assigned_hoyo_id !== null && mine.has(slot.assigned_hoyo_id))
      .map((slot) => mine.get(slot.assigned_hoyo_id as number) as string);
    if (names.length > (best?.names.length ?? 0)) best = { team: other, names };
  }
  return best;
}

/** "Bennett", "Bennett and Kazuha", "Bennett, Kazuha and Yelan". */
export function joinNames(names: readonly string[]): string {
  if (names.length <= 1) return names[0] ?? "";
  return `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

export interface MemberPlan {
  member: TeamMemberView;
  plan: CharacterPlan;
  pct: number | null;
}

export interface TeamPlan {
  members: MemberPlan[];
  /** Items left across the whole team. */
  left: number;
}

/** A team's remaining work, member by member in slot order. Missing members have no plan. */
export function teamPlan(team: TeamSnapshot, index: CharacterIndex): TeamPlan {
  const members = teamMembers(team, index).map((member) => ({
    member,
    plan: member.character
      ? characterPlan(member.character)
      : { guaranteed: [], artifacts: [], later: [], left: 0 },
    pct: member.character ? readinessPct(member.character) : null,
  }));
  return { members, left: members.reduce((sum, m) => sum + m.plan.left, 0) };
}

function teamHasCharacter(team: TeamSnapshot, char: CharacterEntrySnapshot): boolean {
  const name = char.name.trim().toLowerCase();
  const matches = (id: number | null, other: string | null) =>
    (char.hoyo_id !== null && id === char.hoyo_id) || (other ?? "").trim().toLowerCase() === name;
  if (team.slots.length > 0) {
    return team.slots.some((slot) => matches(slot.assigned_hoyo_id, slot.assigned_character));
  }
  return team.members.some((m) => matches(m.hoyo_id, m.name));
}

/**
 * The teams being built now, focus team first: the one holding the top-priority build.
 * The rest keep the engine's order.
 */
export function buildingTeams(
  teams: readonly TeamSnapshot[],
  characters: readonly CharacterEntrySnapshot[],
): TeamSnapshot[] {
  const active = teams.filter((t) => t.active);
  const focus = focusCharacter(characters);
  if (!focus?.building) return active;
  const lead = active.findIndex((t) => teamHasCharacter(t, focus));
  if (lead <= 0) return active;
  return [active[lead], ...active.slice(0, lead), ...active.slice(lead + 1)];
}

/** The building team a character belongs to, if any. */
export function teamOf(
  char: CharacterEntrySnapshot | null,
  teams: readonly TeamSnapshot[],
): TeamSnapshot | null {
  if (!char) return null;
  return teams.find((t) => teamHasCharacter(t, char)) ?? null;
}

export function sortTeamsForDisplay(teams: readonly TeamSnapshot[]): TeamSnapshot[] {
  return [...teams].sort((a, b) => {
    if (a.active !== b.active) return a.active ? -1 : 1;
    const fa = canFieldTeam(a);
    const fb = canFieldTeam(b);
    if (fa !== fb) return fa ? -1 : 1;
    const ra = a.readiness_pct ?? -1;
    const rb = b.readiness_pct ?? -1;
    if (ra !== rb) return rb - ra;
    return (a.meta_rank ?? 999) - (b.meta_rank ?? 999);
  });
}
