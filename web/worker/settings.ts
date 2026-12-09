import type {
  CharacterSettings,
  CharacterSettingsInput,
  MaterialCollection,
  ResinMode,
  TeamSettings,
  TeamSettingsInput,
  UserSettings,
} from "../src/types/snapshot.ts";
import { HttpValidationError } from "./validate.ts";

/* Settings, team pins and collection times the user sets in the app, stored in D1. */

export const MAX_SETTINGS_BODY_BYTES = 2_048;
export const MAX_SETTINGS_IMPORT_BYTES = 256_000;
/** Per list in one import. Keeps a single request well under D1's per-invocation query limit. */
export const MAX_IMPORT_ROWS = 300;
const IMPORT_BATCH_SIZE = 100;
const MAX_FUTURE_MS = 24 * 60 * 60 * 1000;

const HOYO_ID_RE = /^[1-9]\d{0,9}$/;
const TEAM_KEY_RE = /^[A-Za-z0-9][A-Za-z0-9._:-]{0,119}$/;
const ITEM_ID_KEY_RE = /^item:[1-9]\d{0,11}$/;
const MAX_NAME_KEY_LENGTH = 128;

export const EMPTY_SETTINGS: UserSettings = {
  characters: [],
  teams: [],
  collections: [],
  resin_mode: "balanced",
};

export const RESIN_MODES: readonly ResinMode[] = ["balanced", "finish_first"];

/** Body of PUT /api/settings/resin-mode: `{ "resin_mode": "balanced" | "finish_first" }`. */
export function validateResinModeInput(raw: unknown): ResinMode {
  const obj = asObject(raw, "body");
  const mode = obj.resin_mode;
  if (typeof mode !== "string" || !(RESIN_MODES as readonly string[]).includes(mode)) {
    fail(`body.resin_mode must be one of ${RESIN_MODES.join(", ")}`);
  }
  return mode as ResinMode;
}

function fail(message: string): never {
  throw new HttpValidationError(400, message);
}

function asObject(raw: unknown, path: string): Record<string, unknown> {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) fail(`${path} must be a JSON object`);
  return raw as Record<string, unknown>;
}

function asBool(obj: Record<string, unknown>, field: string, path: string): boolean {
  const value = obj[field];
  if (typeof value !== "boolean") fail(`${path}.${field} must be a boolean`);
  return value;
}

function asOptionalInt(
  obj: Record<string, unknown>,
  field: string,
  path: string,
  min: number,
  max: number,
): number | null {
  const value = obj[field];
  if (value === null) return null;
  if (typeof value !== "number" || !Number.isInteger(value) || value < min || value > max) {
    fail(`${path}.${field} must be null or a whole number from ${min} to ${max}`);
  }
  return value;
}

function hasControlChars(value: string): boolean {
  for (let i = 0; i < value.length; i++) {
    const code = value.charCodeAt(i);
    if (code <= 0x1f || code === 0x7f) return true;
  }
  return false;
}

export function parseHoyoId(raw: unknown, path = "hoyo_id"): number {
  const text = typeof raw === "number" ? String(raw) : raw;
  if (typeof text !== "string" || !HOYO_ID_RE.test(text)) fail(`${path} must be a positive HoYo ID`);
  const id = Number(text);
  if (!Number.isSafeInteger(id) || id > 2_147_483_647) fail(`${path} must be a positive HoYo ID`);
  return id;
}

export function validateTeamKey(raw: unknown, path = "team_key"): string {
  if (typeof raw !== "string" || !TEAM_KEY_RE.test(raw)) {
    fail(`${path} must be 1..120 letters, digits, '.', '_', ':' or '-'`);
  }
  return raw;
}

/** "item:<HoYo item ID>", or "name:<trimmed lowercase name>" when there's no item ID. */
export function validateItemKey(raw: unknown, path = "item_key"): string {
  if (typeof raw !== "string") fail(`${path} must be a string`);
  if (ITEM_ID_KEY_RE.test(raw)) return raw;
  if (raw.startsWith("name:")) {
    const name = raw.slice(5);
    if (
      name.length > 0 &&
      name.length <= MAX_NAME_KEY_LENGTH &&
      name === name.trim().toLowerCase() &&
      !hasControlChars(name)
    ) {
      return raw;
    }
  }
  fail(`${path} must be "item:<item ID>" or "name:<lowercase name>"`);
}

function asTimestamp(raw: unknown, path: string, nowMs: number): string {
  if (typeof raw !== "string" || raw.length > 40) fail(`${path} must be an ISO 8601 timestamp`);
  const ms = Date.parse(raw);
  if (!Number.isFinite(ms)) fail(`${path} must be an ISO 8601 timestamp`);
  if (ms > nowMs + MAX_FUTURE_MS) fail(`${path} can't be in the future`);
  return new Date(ms).toISOString();
}

export function validateCharacterSettingsInput(raw: unknown, path = "body"): CharacterSettingsInput {
  const obj = asObject(raw, path);
  return {
    manual_override: asBool(obj, "manual_override", path),
    building: asBool(obj, "building", path),
    priority: asOptionalInt(obj, "priority", path, 1, 99),
    target_level: asOptionalInt(obj, "target_level", path, 1, 90),
    target_normal: asOptionalInt(obj, "target_normal", path, 1, 10),
    target_skill: asOptionalInt(obj, "target_skill", path, 1, 10),
    target_burst: asOptionalInt(obj, "target_burst", path, 1, 10),
    ascended_at_cap: asBool(obj, "ascended_at_cap", path),
  };
}

export function validateTeamSettingsInput(raw: unknown, path = "body"): TeamSettingsInput {
  const obj = asObject(raw, path);
  return {
    manual_override: asBool(obj, "manual_override", path),
    active: asBool(obj, "active", path),
    // Optional so older exports and clients still import; missing means not satisfied.
    satisfied: obj.satisfied === undefined ? false : asBool(obj, "satisfied", path),
  };
}

export interface CollectionUpdate {
  item_key: string;
  /** null clears the record (the pickup was unticked). */
  collected_at: string | null;
}

export function validateCollectionUpdate(raw: unknown, nowMs: number): CollectionUpdate {
  const obj = asObject(raw, "body");
  return {
    item_key: validateItemKey(obj.item_key, "body.item_key"),
    collected_at:
      obj.collected_at === null ? null : asTimestamp(obj.collected_at, "body.collected_at", nowMs),
  };
}

export interface SettingsImport {
  characters: (CharacterSettingsInput & { hoyo_id: number })[];
  teams: (TeamSettingsInput & { team_key: string })[];
  collections: MaterialCollection[];
}

function asList(obj: Record<string, unknown>, field: string): unknown[] {
  const value = obj[field];
  if (value === undefined) return [];
  if (!Array.isArray(value)) fail(`body.${field} must be an array`);
  if (value.length > MAX_IMPORT_ROWS) fail(`body.${field} holds more than ${MAX_IMPORT_ROWS} rows`);
  return value;
}

function rejectDuplicates(keys: (string | number)[], field: string): void {
  const seen = new Set<string | number>();
  for (const key of keys) {
    if (seen.has(key)) fail(`body.${field} lists ${key} twice`);
    seen.add(key);
  }
}

export function validateSettingsImport(raw: unknown, nowMs: number): SettingsImport {
  const obj = asObject(raw, "body");
  const characters = asList(obj, "characters").map((row, i) => {
    const path = `body.characters[${i}]`;
    const record = asObject(row, path);
    return {
      hoyo_id: parseHoyoId(record.hoyo_id, `${path}.hoyo_id`),
      ...validateCharacterSettingsInput(record, path),
    };
  });
  const teams = asList(obj, "teams").map((row, i) => {
    const path = `body.teams[${i}]`;
    const record = asObject(row, path);
    return {
      team_key: validateTeamKey(record.team_key, `${path}.team_key`),
      ...validateTeamSettingsInput(record, path),
    };
  });
  const collections = asList(obj, "collections").map((row, i) => {
    const path = `body.collections[${i}]`;
    const record = asObject(row, path);
    return {
      item_key: validateItemKey(record.item_key, `${path}.item_key`),
      collected_at: asTimestamp(record.collected_at, `${path}.collected_at`, nowMs),
    };
  });
  rejectDuplicates(characters.map((c) => c.hoyo_id), "characters");
  rejectDuplicates(teams.map((t) => t.team_key), "teams");
  rejectDuplicates(collections.map((c) => c.item_key), "collections");
  return { characters, teams, collections };
}

/* ---------- D1 ---------- */

interface CharacterRow {
  hoyo_id: number;
  manual_override: number;
  building: number;
  priority: number | null;
  target_level: number | null;
  target_normal: number | null;
  target_skill: number | null;
  target_burst: number | null;
  ascended_at_cap: number;
  updated_at: string;
}

interface TeamRow {
  team_key: string;
  manual_override: number;
  active: number;
  satisfied: number;
  updated_at: string;
}

function toCharacter(row: CharacterRow): CharacterSettings {
  return {
    hoyo_id: row.hoyo_id,
    manual_override: row.manual_override === 1,
    building: row.building === 1,
    priority: row.priority,
    target_level: row.target_level,
    target_normal: row.target_normal,
    target_skill: row.target_skill,
    target_burst: row.target_burst,
    ascended_at_cap: row.ascended_at_cap === 1,
    updated_at: row.updated_at,
  };
}

function toTeam(row: TeamRow): TeamSettings {
  return {
    team_key: row.team_key,
    manual_override: row.manual_override === 1,
    active: row.active === 1,
    satisfied: row.satisfied === 1,
    updated_at: row.updated_at,
  };
}

const UPSERT_CHARACTER = `INSERT INTO character_settings (
    hoyo_id, manual_override, building, priority, target_level,
    target_normal, target_skill, target_burst, ascended_at_cap, updated_at
  ) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10)
  ON CONFLICT (hoyo_id) DO UPDATE SET
    manual_override = excluded.manual_override,
    building = excluded.building,
    priority = excluded.priority,
    target_level = excluded.target_level,
    target_normal = excluded.target_normal,
    target_skill = excluded.target_skill,
    target_burst = excluded.target_burst,
    ascended_at_cap = excluded.ascended_at_cap,
    updated_at = excluded.updated_at`;

const UPSERT_TEAM = `INSERT INTO team_settings (team_key, manual_override, active, satisfied, updated_at)
  VALUES (?1, ?2, ?3, ?4, ?5)
  ON CONFLICT (team_key) DO UPDATE SET
    manual_override = excluded.manual_override,
    active = excluded.active,
    satisfied = excluded.satisfied,
    updated_at = excluded.updated_at`;

const UPSERT_COLLECTION = `INSERT INTO material_collections (item_key, collected_at) VALUES (?1, ?2)
  ON CONFLICT (item_key) DO UPDATE SET collected_at = excluded.collected_at`;

function characterStatement(
  db: D1Database,
  hoyoId: number,
  input: CharacterSettingsInput,
  updatedAt: string,
): D1PreparedStatement {
  return db
    .prepare(UPSERT_CHARACTER)
    .bind(
      hoyoId,
      input.manual_override ? 1 : 0,
      input.building ? 1 : 0,
      input.priority,
      input.target_level,
      input.target_normal,
      input.target_skill,
      input.target_burst,
      input.ascended_at_cap ? 1 : 0,
      updatedAt,
    );
}

function teamStatement(
  db: D1Database,
  key: string,
  input: TeamSettingsInput,
  updatedAt: string,
): D1PreparedStatement {
  return db
    .prepare(UPSERT_TEAM)
    .bind(
      key,
      input.manual_override ? 1 : 0,
      input.active ? 1 : 0,
      input.satisfied ? 1 : 0,
      updatedAt,
    );
}

export async function readSettings(db: D1Database): Promise<UserSettings> {
  const [characters, teams, collections, mode] = await db.batch([
    db.prepare("SELECT * FROM character_settings ORDER BY hoyo_id"),
    db.prepare("SELECT * FROM team_settings ORDER BY team_key"),
    db.prepare("SELECT item_key, collected_at FROM material_collections ORDER BY item_key"),
    db.prepare("SELECT value FROM app_preferences WHERE key = 'resin_mode'"),
  ]);
  const stored = (mode.results as unknown as { value: string }[])[0]?.value;
  return {
    characters: (characters.results as unknown as CharacterRow[]).map(toCharacter),
    teams: (teams.results as unknown as TeamRow[]).map(toTeam),
    collections: collections.results as unknown as MaterialCollection[],
    resin_mode: (RESIN_MODES as readonly string[]).includes(stored ?? "")
      ? (stored as ResinMode)
      : "balanced",
  };
}

export async function writeResinMode(db: D1Database, mode: ResinMode, updatedAt: string): Promise<void> {
  await db
    .prepare(
      `INSERT INTO app_preferences (key, value, updated_at) VALUES ('resin_mode', ?1, ?2)
       ON CONFLICT (key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at`,
    )
    .bind(mode, updatedAt)
    .run();
}

export async function writeCharacterSettings(
  db: D1Database,
  hoyoId: number,
  input: CharacterSettingsInput,
  updatedAt: string,
): Promise<CharacterSettings> {
  await characterStatement(db, hoyoId, input, updatedAt).run();
  return { hoyo_id: hoyoId, ...input, updated_at: updatedAt };
}

export async function writeTeamSettings(
  db: D1Database,
  key: string,
  input: TeamSettingsInput,
  updatedAt: string,
): Promise<TeamSettings> {
  await teamStatement(db, key, input, updatedAt).run();
  return { team_key: key, ...input, updated_at: updatedAt };
}

export async function writeCollection(db: D1Database, update: CollectionUpdate): Promise<void> {
  if (update.collected_at === null) {
    await db.prepare("DELETE FROM material_collections WHERE item_key = ?1").bind(update.item_key).run();
  } else {
    await db.prepare(UPSERT_COLLECTION).bind(update.item_key, update.collected_at).run();
  }
}

/** Upserts every row of a validated import. Rows not listed are left as they are. */
export async function importSettings(
  db: D1Database,
  data: SettingsImport,
  updatedAt: string,
): Promise<{ characters: number; teams: number; collections: number }> {
  const statements = [
    ...data.characters.map((c) => characterStatement(db, c.hoyo_id, c, updatedAt)),
    ...data.teams.map((t) => teamStatement(db, t.team_key, t, updatedAt)),
    ...data.collections.map((c) => db.prepare(UPSERT_COLLECTION).bind(c.item_key, c.collected_at)),
  ];
  for (let i = 0; i < statements.length; i += IMPORT_BATCH_SIZE) {
    await db.batch(statements.slice(i, i + IMPORT_BATCH_SIZE));
  }
  return {
    characters: data.characters.length,
    teams: data.teams.length,
    collections: data.collections.length,
  };
}
