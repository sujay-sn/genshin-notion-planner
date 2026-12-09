import type {
  CharacterEntrySnapshot,
  MaterialSnapshot,
  SnapshotV1,
  TeamSnapshot,
} from "../types/snapshot.ts";
import { sanitizeHttpUrl } from "./elements.ts";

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
    if (item.ok) return `${item.label} is done`;
    if (/^need\b/i.test(item.label)) return item.label.replace(/^need/i, "Get");
    if (/^fix\b/i.test(item.label)) return item.label.replace(/^fix/i, "Reroll");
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

/* ---------- daily tasks ---------- */

export interface TodayTask {
  key: string;
  kind: "run" | "pickup";
}

export function runTaskKey(stepKey: string): string {
  return `run:${stepKey}`;
}

export function pickupTaskKey(pageIdOrName: string): string {
  return `pickup:${pageIdOrName}`;
}

export function todayTaskKeys(snapshot: SnapshotV1): string[] {
  const runs = snapshot.resin_plan.steps.map((step) => runTaskKey(step.key));
  const pickups = snapshot.resin_plan.overworld_tasks.map((task) =>
    pickupTaskKey(task.page_id || task.name),
  );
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

export function sortTeamsForDisplay(teams: readonly TeamSnapshot[]): TeamSnapshot[] {
  return [...teams].sort((a, b) => {
    if (a.active !== b.active) return a.active ? -1 : 1;
    const ra = a.readiness_pct ?? -1;
    const rb = b.readiness_pct ?? -1;
    if (ra !== rb) return rb - ra;
    return (a.meta_rank ?? 999) - (b.meta_rank ?? 999);
  });
}
