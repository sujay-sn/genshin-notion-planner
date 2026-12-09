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
import type {
  ApiErrorResponse,
  CharacterEntrySnapshot,
  DashboardResponse,
  SnapshotV1,
  SyncLogEntry,
} from "../types/snapshot.ts";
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
  const [sessionStartMs] = useState(() => Date.now());
  const dayRef = useRef<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const response = await fetch("/api/dashboard?mode=auto", {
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
    }),
    [status, error, dashboard, index, syncLogs, sessionStartMs, load, ticks, setTick],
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
