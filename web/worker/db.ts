import type {
  CharacterEntrySnapshot,
  MaterialSnapshot,
  SnapshotV1,
  SyncLogEntry,
  TeamSnapshot,
} from "../src/types/snapshot.ts";

export const D1_MAX_PAYLOAD_BYTES = 900_000;

export interface SnapshotRow {
  id: string;
  schema_version: number;
  server_day: string;
  title: string;
  generated_at: string;
  is_server_monday: number;
  next_reset_utc: string;
  local_tz: string;
  current_resin: number | null;
  max_resin: number | null;
  resin_full_at_utc: string | null;
  meta_version: string | null;
  game_version: string | null;
  r2_key: string;
  payload_json: string | null;
  ingested_at: string;
}

export interface HealthDbState {
  has_ingested: boolean;
  latest_server_day: string | null;
  latest_ingested_at: string | null;
}

function normalizeKey(value: string): string {
  return value.trim().replace(/\s+/g, " ").toLowerCase();
}

function slugifyKey(value: string): string {
  return value
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
}

export function computeCharacterKey(
  char: CharacterEntrySnapshot,
  index: number,
): string {
  if (char.hoyo_id !== null && Number.isInteger(char.hoyo_id)) {
    return String(char.hoyo_id);
  }
  const normalizedName = normalizeKey(char.name);
  if (normalizedName) {
    return `name:${normalizedName}`;
  }
  const pageId = char.page_id?.trim();
  if (pageId) {
    return `page:${pageId}`;
  }
  return `idx:${index}`;
}

export function computeTeamKey(team: TeamSnapshot, index: number): string {
  const explicitKey = team.key.trim();
  if (explicitKey) {
    return explicitKey;
  }
  const pageId = team.page_id?.trim();
  if (pageId) {
    return pageId;
  }
  const slug = slugifyKey(team.name);
  if (slug) {
    return slug;
  }
  return `team-${index}`;
}

export function computeMaterialKey(
  mat: MaterialSnapshot,
  index: number,
): string {
  if (mat.item_id !== null && Number.isInteger(mat.item_id)) {
    return String(mat.item_id);
  }
  const pageId = (mat.page_id ?? "").trim();
  if (pageId) {
    return pageId;
  }
  const normalizedName = normalizeKey(mat.name);
  if (normalizedName) {
    return `name:${normalizedName}`;
  }
  return `idx:${index}`;
}

export function deduplicateCharacters(
  characters: readonly CharacterEntrySnapshot[],
): Array<{ key: string; item: CharacterEntrySnapshot }> {
  const byKey = new Map<string, CharacterEntrySnapshot>();
  for (let idx = 0; idx < characters.length; idx++) {
    const item = characters[idx];
    const key = computeCharacterKey(item, idx);
    if (!byKey.has(key)) {
      byKey.set(key, item);
    }
  }
  return Array.from(byKey.entries(), ([key, item]) => ({ key, item }));
}

export function deduplicateTeams(
  teams: readonly TeamSnapshot[],
): Array<{ key: string; item: TeamSnapshot }> {
  const byKey = new Map<string, TeamSnapshot>();
  for (let idx = 0; idx < teams.length; idx++) {
    const item = teams[idx];
    const key = computeTeamKey(item, idx);
    if (!byKey.has(key)) {
      byKey.set(key, item);
    }
  }
  return Array.from(byKey.entries(), ([key, item]) => ({ key, item }));
}

export function deduplicateMaterials(
  materials: readonly MaterialSnapshot[],
): Array<{ key: string; item: MaterialSnapshot }> {
  const byKey = new Map<string, MaterialSnapshot>();
  for (let idx = 0; idx < materials.length; idx++) {
    const item = materials[idx];
    const key = computeMaterialKey(item, idx);
    if (!byKey.has(key)) {
      byKey.set(key, item);
    }
  }
  return Array.from(byKey.entries(), ([key, item]) => ({ key, item }));
}

export async function persistSnapshotToD1(
  db: D1Database,
  params: {
    snapshotId: string;
    snapshot: SnapshotV1;
    minifiedJson: string;
    r2Key: string;
    ingestedAt: string;
  },
): Promise<{
  charactersCount: number;
  teamsCount: number;
  materialsCount: number;
  warningsCount: number;
}> {
  const { snapshotId, snapshot, minifiedJson, r2Key, ingestedAt } = params;
  const payloadBytes = new TextEncoder().encode(minifiedJson).byteLength;
  const payloadJsonForD1 =
    payloadBytes <= D1_MAX_PAYLOAD_BYTES ? minifiedJson : null;

  const dedupChars = deduplicateCharacters(snapshot.characters);
  const dedupTeams = deduplicateTeams(snapshot.teams);
  const dedupMaterials = deduplicateMaterials(snapshot.materials);

  const statements: D1PreparedStatement[] = [];

  statements.push(
    db
      .prepare(
        `INSERT INTO snapshots (
          id, schema_version, server_day, title, generated_at,
          is_server_monday, next_reset_utc, local_tz,
          current_resin, max_resin, resin_full_at_utc,
          meta_version, game_version, r2_key, payload_json, ingested_at
        ) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11, ?12, ?13, ?14, ?15, ?16)`,
      )
      .bind(
        snapshotId,
        snapshot.schema_version,
        snapshot.server_day,
        snapshot.title,
        snapshot.generated_at,
        snapshot.is_server_monday ? 1 : 0,
        snapshot.next_reset_utc,
        snapshot.local_tz,
        snapshot.notes?.current_resin ?? null,
        snapshot.notes?.max_resin ?? null,
        snapshot.notes?.resin_full_at_utc ?? null,
        snapshot.meta?.version ?? null,
        snapshot.meta?.game_version ?? null,
        r2Key,
        payloadJsonForD1,
        ingestedAt,
      ),
  );

  statements.push(db.prepare("DELETE FROM characters"));
  const insertCharStmt = db.prepare(
    `INSERT OR REPLACE INTO characters (
      char_key, snapshot_id, hoyo_id, name, element, weapon_type,
      rarity, level, constellation, priority, building, build_status,
      build_check, recommended_set, weapon_name, weapon_target,
      meta_tier, meta_role, readiness_score, icon, cover,
      data_json, updated_at
    ) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11, ?12, ?13, ?14, ?15, ?16, ?17, ?18, ?19, ?20, ?21, ?22, ?23)`,
  );
  for (const { key, item } of dedupChars) {
    statements.push(
      insertCharStmt.bind(
        key,
        snapshotId,
        item.hoyo_id,
        item.name,
        item.roster?.element ?? null,
        item.roster?.weapon_type ?? null,
        item.roster?.rarity ?? null,
        item.roster?.level ?? null,
        item.roster?.constellation ?? null,
        item.priority,
        item.building ? 1 : 0,
        item.build_status,
        item.build_check,
        item.recommended_set,
        item.roster?.weapon.name ?? null,
        item.recommendation?.weapon_target ?? null,
        item.recommendation?.meta_tier ?? null,
        item.recommendation?.meta_role ?? null,
        item.recommendation?.readiness_score ?? null,
        item.icon,
        item.cover,
        JSON.stringify(item),
        ingestedAt,
      ),
    );
  }

  statements.push(db.prepare("DELETE FROM teams"));
  const insertTeamStmt = db.prepare(
    `INSERT OR REPLACE INTO teams (
      team_key, snapshot_id, name, archetype, mode, meta_rank,
      usage_pct, active, readiness_pct, is_ready, notes, icon_url,
      data_json, updated_at
    ) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11, ?12, ?13, ?14)`,
  );
  for (const { key, item } of dedupTeams) {
    statements.push(
      insertTeamStmt.bind(
        key,
        snapshotId,
        item.name,
        item.archetype,
        item.mode,
        item.meta_rank,
        item.usage_pct,
        item.active ? 1 : 0,
        item.readiness_pct,
        item.is_ready === null ? null : item.is_ready ? 1 : 0,
        item.notes,
        item.icon_url,
        JSON.stringify(item),
        ingestedAt,
      ),
    );
  }

  statements.push(db.prepare("DELETE FROM materials"));
  const insertMaterialStmt = db.prepare(
    `INSERT OR REPLACE INTO materials (
      mat_key, snapshot_id, item_id, page_id, name, type,
      source, region, farm_days_json, resin_cost, short_by,
      back_at, map_link, icon, updated_at
    ) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11, ?12, ?13, ?14, ?15)`,
  );
  for (const { key, item } of dedupMaterials) {
    statements.push(
      insertMaterialStmt.bind(
        key,
        snapshotId,
        item.item_id,
        item.page_id,
        item.name,
        item.type,
        item.source,
        item.region,
        JSON.stringify(item.farm_days),
        item.resin_cost,
        item.short_by,
        item.back_at,
        item.map_link,
        item.icon,
        ingestedAt,
      ),
    );
  }

  const logId = crypto.randomUUID();
  const warningsCount = snapshot.warnings.length;
  statements.push(
    db
      .prepare(
        `INSERT INTO sync_logs (
          id, snapshot_id, status, source, server_day, schema_version,
          characters_count, teams_count, materials_count, warnings_count,
          r2_key, message, created_at
        ) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11, ?12, ?13)`,
      )
      .bind(
        logId,
        snapshotId,
        "ok",
        "api-ingest",
        snapshot.server_day,
        snapshot.schema_version,
        dedupChars.length,
        dedupTeams.length,
        dedupMaterials.length,
        warningsCount,
        r2Key,
        `Ingested ${snapshot.server_day} (${snapshot.title})`,
        ingestedAt,
      ),
  );

  await db.batch(statements);

  return {
    charactersCount: dedupChars.length,
    teamsCount: dedupTeams.length,
    materialsCount: dedupMaterials.length,
    warningsCount,
  };
}

export async function insertSyncLog(
  db: D1Database,
  entry: {
    snapshot_id: string | null;
    status: "ok" | "error";
    source: string;
    server_day: string | null;
    schema_version: number | null;
    characters_count: number;
    teams_count: number;
    materials_count: number;
    warnings_count: number;
    r2_key: string | null;
    message: string | null;
    created_at: string;
  },
): Promise<void> {
  await db
    .prepare(
      `INSERT INTO sync_logs (
        id, snapshot_id, status, source, server_day, schema_version,
        characters_count, teams_count, materials_count, warnings_count,
        r2_key, message, created_at
      ) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11, ?12, ?13)`,
    )
    .bind(
      crypto.randomUUID(),
      entry.snapshot_id,
      entry.status,
      entry.source,
      entry.server_day,
      entry.schema_version,
      entry.characters_count,
      entry.teams_count,
      entry.materials_count,
      entry.warnings_count,
      entry.r2_key,
      entry.message,
      entry.created_at,
    )
    .run();
}

export async function getLatestSnapshotRow(
  db: D1Database,
): Promise<SnapshotRow | null> {
  const row = await db
    .prepare(
      `SELECT id, schema_version, server_day, title, generated_at,
              is_server_monday, next_reset_utc, local_tz,
              current_resin, max_resin, resin_full_at_utc,
              meta_version, game_version, r2_key, payload_json, ingested_at
       FROM snapshots
       ORDER BY ingested_at DESC, rowid DESC
       LIMIT 1`,
    )
    .first<SnapshotRow>();
  return row ?? null;
}

export async function getHealthDbState(
  db: D1Database,
): Promise<HealthDbState> {
  const row = await db
    .prepare(
      `SELECT server_day, ingested_at
       FROM snapshots
       ORDER BY ingested_at DESC, rowid DESC
       LIMIT 1`,
    )
    .first<{ server_day: string; ingested_at: string }>();

  if (!row) {
    return {
      has_ingested: false,
      latest_server_day: null,
      latest_ingested_at: null,
    };
  }
  return {
    has_ingested: true,
    latest_server_day: row.server_day,
    latest_ingested_at: row.ingested_at,
  };
}

export async function listSyncLogs(
  db: D1Database,
  limit: number,
): Promise<SyncLogEntry[]> {
  const clamped = Math.min(Math.max(Math.trunc(limit), 1), 100);
  const { results } = await db
    .prepare(
      `SELECT id, snapshot_id, status, source, server_day, schema_version,
              characters_count, teams_count, materials_count, warnings_count,
              r2_key, message, created_at
       FROM sync_logs
       ORDER BY created_at DESC, rowid DESC
       LIMIT ?1`,
    )
    .bind(clamped)
    .all<SyncLogEntry>();
  return results;
}
