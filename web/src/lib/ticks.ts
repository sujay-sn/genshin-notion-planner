import type { TicksResponse } from "../types/snapshot.ts";
import { apiFetch } from "./api.ts";

/** Ticked task keys for one server day. */
export type TickSet = Readonly<Record<string, true>>;

const LOCAL_PREFIX = "gplanner-ticks:";

export function readLocalTicks(day: string): TickSet {
  try {
    const raw = window.localStorage.getItem(LOCAL_PREFIX + day);
    if (!raw) return {};
    const parsed: unknown = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return {};
    const out: Record<string, true> = {};
    for (const [key, value] of Object.entries(parsed)) {
      if (value === true) out[key] = true;
    }
    return out;
  } catch {
    return {};
  }
}

export function writeLocalTicks(day: string, ticks: TickSet): void {
  try {
    window.localStorage.setItem(LOCAL_PREFIX + day, JSON.stringify(ticks));
  } catch {
    // Storage can be unavailable (private mode); ticks still live in memory and D1.
  }
}

export function withTick(ticks: TickSet, key: string, done: boolean): TickSet {
  const next: Record<string, true> = { ...ticks };
  if (done) next[key] = true;
  else delete next[key];
  return next;
}

export async function fetchTicks(day: string, signal?: AbortSignal): Promise<TickSet | null> {
  try {
    const response = await apiFetch(`/api/ticks?day=${encodeURIComponent(day)}`, {
      headers: { Accept: "application/json" },
      signal,
    });
    if (!response.ok) return null;
    const body = (await response.json()) as TicksResponse;
    const out: Record<string, true> = {};
    for (const key of body.done ?? []) out[key] = true;
    return out;
  } catch {
    return null;
  }
}

export async function saveTick(day: string, key: string, done: boolean): Promise<boolean> {
  try {
    const response = await apiFetch("/api/ticks", {
      method: "PUT",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify({ day, key, done }),
    });
    return response.ok;
  } catch {
    return false;
  }
}
