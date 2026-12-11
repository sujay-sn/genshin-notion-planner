import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { apiFetch } from "../lib/api.ts";
import type {
  ApiErrorResponse,
  CharacterEntrySnapshot,
  CharacterSettingsInput,
  DashboardResponse,
  ResinMode,
  SnapshotV1,
  SyncLogEntry,
  TeamSettingsInput,
  UserSettings,
} from "../types/snapshot.ts";
import {
  EMPTY_USER_SETTINGS,
  normalizeSettings,
  saveCharacterSettings,
  saveCollection,
  saveResinMode,
  saveTeamSettings,
  withCharacterSettings,
  withCollection,
  withTeamSettings,
} from "../lib/settings.ts";
import { buildCharacterIndex, type CharacterIndex } from "../lib/derive.ts";
import {
  fetchTicks,
  readLocalTicks,
  saveTick,
  type TickSet,
  withTick,
  writeLocalTicks,
} from "../lib/ticks.ts";

export interface PlannerData {
  status: "loading" | "ready" | "error";
  error: string | null;
  dashboard: DashboardResponse | null;
  snapshot: SnapshotV1 | null;
  characters: CharacterEntrySnapshot[];
  index: CharacterIndex;
  syncLogs: SyncLogEntry[];
  isDemo: boolean;
  /** Epoch ms when the demo session started (demo timers count from here). */
  sessionStartMs: number;
  refresh: () => Promise<void>;
  setSyncLogs: (logs: SyncLogEntry[]) => void;
  ticks: TickSet;
  setTick: (key: string, done: boolean) => void;
  /** True on the demo, or before anything was ingested: nothing can be saved. */
  readOnly: boolean;
  settings: UserSettings;
  /** Saves optimistically; resolves false (and rolls back) when the Worker refuses. */
  updateCharacterSettings: (hoyoId: number, input: CharacterSettingsInput) => Promise<boolean>;
  updateTeamSettings: (teamKey: string, input: TeamSettingsInput) => Promise<boolean>;
  /** How the next run splits resin between the building teams. */
  updateResinMode: (mode: ResinMode) => Promise<boolean>;
  /** Records (or clears, with null) when a material was last gathered, so its timer restarts. */
  recordCollection: (itemKey: string, collectedAt: string | null) => Promise<boolean>;
}

const EMPTY_INDEX = buildCharacterIndex([]);
const PlannerContext = createContext<PlannerData | null>(null);
const AUTO_REFRESH_MS = 5 * 60_000;

export function PlannerDataProvider({ children }: { children: ReactNode }) {
  const [dashboard, setDashboard] = useState<DashboardResponse | null>(null);
  const [status, setStatus] = useState<PlannerData["status"]>("loading");
  const [error, setError] = useState<string | null>(null);
  const [syncLogs, setSyncLogs] = useState<SyncLogEntry[]>([]);
  const [ticks, setTicks] = useState<TickSet>({});
  const [settings, setSettings] = useState<UserSettings>(EMPTY_USER_SETTINGS);
  const [sessionStartMs] = useState(() => Date.now());
  const dayRef = useRef<string | null>(null);
  const settingsRef = useRef<UserSettings>(EMPTY_USER_SETTINGS);
  settingsRef.current = settings;

  const load = useCallback(async () => {
    setError(null);
    try {
      const response = await apiFetch("/api/dashboard?mode=auto", {
        headers: { Accept: "application/json" },
      });
      if (!response.ok) {
        let message = `The planner API answered ${response.status}.`;
        try {
          const body = (await response.json()) as ApiErrorResponse;
          if (body?.error) message = body.error;
        } catch {
          // Non-JSON error body; keep the status message.
        }
        throw new Error(message);
      }
      const body = (await response.json()) as DashboardResponse;
      setDashboard(body);
      setSyncLogs(Array.isArray(body.sync_logs) ? body.sync_logs : []);
      setSettings(normalizeSettings(body.settings));
      setStatus("ready");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't reach the planner API.");
      setStatus((prev) => (prev === "ready" ? "ready" : "error"));
    }
  }, []);

  useEffect(() => {
    void load();
    const id = window.setInterval(() => void load(), AUTO_REFRESH_MS);
    return () => window.clearInterval(id);
  }, [load]);

  const day = dashboard?.snapshot.server_day ?? null;
  const readOnly = dashboard?.read_only ?? true;

  // Load ticks for the server day: local copy first, then D1 when writable.
  useEffect(() => {
    if (!day) return;
    dayRef.current = day;
    setTicks(readLocalTicks(day));
    if (readOnly) return;
    const controller = new AbortController();
    void fetchTicks(day, controller.signal).then((remote) => {
      if (remote && dayRef.current === day) {
        setTicks(remote);
        writeLocalTicks(day, remote);
      }
    });
    return () => controller.abort();
  }, [day, readOnly]);

  const setTick = useCallback(
    (key: string, done: boolean) => {
      if (!day) return;
      setTicks((prev) => {
        const next = withTick(prev, key, done);
        writeLocalTicks(day, next);
        return next;
      });
      if (!readOnly) void saveTick(day, key, done);
    },
    [day, readOnly],
  );

  const updateCharacterSettings = useCallback(
    async (hoyoId: number, input: CharacterSettingsInput) => {
      if (readOnly) return false;
      const before = settingsRef.current;
      setSettings(
        withCharacterSettings(before, { hoyo_id: hoyoId, ...input, updated_at: new Date().toISOString() }),
      );
      const saved = await saveCharacterSettings(hoyoId, input);
      if (!saved) {
        setSettings(before);
        return false;
      }
      setSettings((now) => withCharacterSettings(now, saved));
      return true;
    },
    [readOnly],
  );

  const updateTeamSettings = useCallback(
    async (teamKey: string, input: TeamSettingsInput) => {
      if (readOnly) return false;
      const before = settingsRef.current;
      setSettings(
        withTeamSettings(before, { team_key: teamKey, ...input, updated_at: new Date().toISOString() }),
      );
      const saved = await saveTeamSettings(teamKey, input);
      if (!saved) {
        setSettings(before);
        return false;
      }
      setSettings((now) => withTeamSettings(now, saved));
      return true;
    },
    [readOnly],
  );

  const updateResinMode = useCallback(
    async (mode: ResinMode) => {
      if (readOnly) return false;
      const before = settingsRef.current;
      setSettings({ ...before, resin_mode: mode });
      const saved = await saveResinMode(mode);
      if (!saved) {
        setSettings(before);
        return false;
      }
      return true;
    },
    [readOnly],
  );

  const recordCollection = useCallback(
    async (itemKey: string, collectedAt: string | null) => {
      if (readOnly) return false;
      const before = settingsRef.current;
      const update = { item_key: itemKey, collected_at: collectedAt };
      setSettings(withCollection(before, update));
      const saved = await saveCollection(update);
      if (!saved) {
        setSettings(before);
        return false;
      }
      return true;
    },
    [readOnly],
  );

  const characters = dashboard?.snapshot.characters;
  const index = useMemo(
    () => (characters ? buildCharacterIndex(characters) : EMPTY_INDEX),
    [characters],
  );

  const value = useMemo<PlannerData>(
    () => ({
      status,
      error,
      dashboard,
      snapshot: dashboard?.snapshot ?? null,
      characters: dashboard?.snapshot.characters ?? [],
      index,
      syncLogs,
      isDemo: dashboard?.mode === "demo",
      sessionStartMs,
      refresh: load,
      setSyncLogs,
      ticks,
      setTick,
      readOnly,
      settings,
      updateCharacterSettings,
      updateTeamSettings,
      updateResinMode,
      recordCollection,
    }),
    [
      status,
      error,
      dashboard,
      index,
      syncLogs,
      sessionStartMs,
      load,
      ticks,
      setTick,
      readOnly,
      settings,
      updateCharacterSettings,
      updateTeamSettings,
      updateResinMode,
      recordCollection,
    ],
  );

  return <PlannerContext.Provider value={value}>{children}</PlannerContext.Provider>;
}

export function usePlanner(): PlannerData {
  const ctx = useContext(PlannerContext);
  if (!ctx) throw new Error("usePlanner must be used inside PlannerDataProvider");
  return ctx;
}

/** Re-renders every `intervalMs` with the current epoch ms. */
export function useNow(intervalMs = 1000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), intervalMs);
    return () => window.clearInterval(id);
  }, [intervalMs]);
  return now;
}
