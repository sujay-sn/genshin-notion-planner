import { useEffect, useState } from "react";
import type { DashboardMode, SnapshotV1 } from "../types/snapshot.ts";
import { formatInTimeZone } from "../lib/time.ts";

export interface TopBarProps {
  snapshot: SnapshotV1;
  activeMode: "demo" | "live";
  requestedMode: DashboardMode;
  hasIngested: boolean;
  ingestedAt: string | null;
  snapshotId: string | null;
  loading: boolean;
  onSelectMode: (mode: DashboardMode) => void;
  onRefresh: () => void;
}

export function TopBar({
  snapshot,
  activeMode,
  requestedMode,
  hasIngested,
  ingestedAt,
  snapshotId,
  loading,
  onSelectMode,
  onRefresh,
}: TopBarProps) {
  const isLive = activeMode === "live";
  const tz = snapshot.local_tz || "UTC";
  const nextResetMs = Date.parse(snapshot.next_reset_utc);
  const [nowMs, setNowMs] = useState<number>(() => Date.now());

  useEffect(() => {
    const current = Date.now();
    setNowMs(current);
    if (!isLive || !Number.isFinite(nextResetMs) || current > nextResetMs) {
      return;
    }
    const delayMs = Math.min(nextResetMs - current + 50, 2_147_483_647);
    const id = window.setTimeout(() => {
      setNowMs(Date.now());
    }, delayMs);
    return () => {
      window.clearTimeout(id);
    };
  }, [isLive, nextResetMs, snapshot.generated_at]);

  const isStaleLive =
    isLive && Number.isFinite(nextResetMs) && nowMs > nextResetMs;

  return (
    <header className="topbar">
      <div className="topbar-main">
        <div className="topbar-title-group">
          <div className="topbar-title-row">
            <h1>
              {snapshot.title}{" "}
              <span className="hint-text">({snapshot.server_day})</span>
            </h1>
            <span
              className={`mode-badge ${isLive ? "is-live" : "is-demo"}`}
              aria-live="polite"
            >
              <span aria-hidden="true">{isLive ? "●" : "◐"}</span>
              <span>
                {isLive ? "Live Sync · Read-Only" : "Public Demo · Read-Only"}
              </span>
            </span>
            {isStaleLive ? (
              <span
                className="pill pill-warn"
                data-testid="topbar-stale-pill"
              >
                Stale
              </span>
            ) : null}
          </div>

          <div className="topbar-meta">
            <span>
              <strong>TZ:</strong> {tz}
            </span>
            <span>
              <strong>Generated:</strong>{" "}
              {formatInTimeZone(snapshot.generated_at, tz)}
            </span>
            {ingestedAt ? (
              <span>
                <strong>Ingested:</strong> {formatInTimeZone(ingestedAt, tz)}
                {snapshotId ? ` (${snapshotId.slice(0, 8)})` : ""}
              </span>
            ) : null}
            {snapshot.meta ? (
              <span>
                <strong>Meta:</strong> v{snapshot.meta.version} · Game{" "}
                {snapshot.meta.game_version}
              </span>
            ) : (
              <span>
                <strong>Meta:</strong> Standalone daily snapshot
              </span>
            )}
          </div>
        </div>

        <div className="topbar-controls">
          <div className="segmented" role="group" aria-label="Dashboard mode">
            <button
              type="button"
              className="btn"
              disabled={!hasIngested || loading}
              aria-pressed={requestedMode !== "demo" && isLive}
              onClick={() => onSelectMode("live")}
            >
              Auto / Live
            </button>
            <button
              type="button"
              className="btn"
              disabled={loading}
              aria-pressed={requestedMode === "demo" || !isLive}
              onClick={() => onSelectMode("demo")}
            >
              Public Demo
            </button>
          </div>
          <button
            type="button"
            className="btn"
            disabled={loading}
            onClick={onRefresh}
          >
            {loading ? "Refreshing…" : "Refresh"}
          </button>
        </div>
      </div>

      {!hasIngested ? (
        <p className="hint-text">
          Live mode is disabled because no snapshot has been ingested yet
          (showing seeded Public Demo).
        </p>
      ) : null}
    </header>
  );
}
