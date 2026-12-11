import demoSnapshotRaw from "../src/data/demo-snapshot.json";
import type { SnapshotV1 } from "../src/types/snapshot.ts";

export const DEMO_SNAPSHOT: SnapshotV1 = demoSnapshotRaw as SnapshotV1;

/** The parts of the Worker's env that decide whether a request is for the demo. */
export interface DemoHostSettings {
  /** "1" turns the whole Worker into the demo. */
  readonly DEMO_ONLY?: string;
  /** Comma-separated exact hostnames that serve the demo, e.g. "genshin-demo.example.com". */
  readonly DEMO_HOSTS?: string;
}

/**
 * Whether a hostname serves the public demo: any `demo.` hostname, any name listed
 * in DEMO_HOSTS, or every hostname when DEMO_ONLY=1. Matching ignores case and a
 * trailing dot, and is exact, so `genshin-demo.example.com` in DEMO_HOSTS doesn't
 * make `genshin.example.com` a demo host.
 */
export function isDemoHostname(hostname: string, env: DemoHostSettings): boolean {
  if (env.DEMO_ONLY?.trim() === "1") return true;
  const host = hostname.trim().toLowerCase().replace(/\.$/, "");
  if (host.startsWith("demo.")) return true;
  const listed = (env.DEMO_HOSTS ?? "")
    .split(",")
    .map((h) => h.trim().toLowerCase().replace(/\.$/, ""))
    .filter((h) => h !== "");
  return listed.includes(host);
}
