import { useEffect, useState } from "react";
import type { SnapshotV1 } from "../types/snapshot.ts";
import {
  computeResinTracker,
  computeServerResetCountdown,
  formatDurationCompact,
} from "../lib/time.ts";

export interface LiveTimersProps {
  snapshot: SnapshotV1;
  mode: "demo" | "live";
  demoStartMs: number;
}

export function LiveTimers({ snapshot, mode, demoStartMs }: LiveTimersProps) {
  const [nowMs, setNowMs] = useState<number>(() => Date.now());

  useEffect(() => {
    setNowMs(Date.now());
    const id = window.setInterval(() => {
      setNowMs(Date.now());
    }, 1000);
    return () => {
      window.clearInterval(id);
    };
  }, [snapshot.generated_at, mode, demoStartMs]);

  const resetInfo = computeServerResetCountdown({
    nextResetUtc: snapshot.next_reset_utc,
    localTz: snapshot.local_tz,
    mode,
    nowMs,
  });

  const resinInfo = computeResinTracker({
    notes: snapshot.notes,
    generatedAt: snapshot.generated_at,
    localTz: snapshot.local_tz,
    mode,
    nowMs,
    sessionStartMs: demoStartMs,
  });

  const notes = snapshot.notes;
  const nextResetMs = Date.parse(snapshot.next_reset_utc);
  const isStaleLive =
    mode === "live" && Number.isFinite(nextResetMs) && nowMs > nextResetMs;

  return (
    <section className="panel" aria-labelledby="timers-heading">
      <div className="panel-header">
        <h2 id="timers-heading">Live Timers &amp; Real-Time Notes</h2>
        <div className="pill-row">
          {isStaleLive ? (
            <span
              className="pill pill-warn"
              data-testid="stale-snapshot-badge"
            >
              Stale Snapshot
            </span>
          ) : null}
          <span className="pill">
            {snapshot.is_server_monday ? "Server Monday" : "Daily Cycle"}
          </span>
        </div>
      </div>

      {isStaleLive ? (
        <div
          className="banner banner-warn"
          role="status"
          data-testid="stale-snapshot-banner"
        >
          <strong>Snapshot is stale:</strong> Server reset passed at{" "}
          {resetInfo.targetLocalTime} ({snapshot.local_tz}). Run{" "}
          <code>gplanner run</code> and refresh to sync today&apos;s data.
        </div>
      ) : null}

      <div className="timer-grid">
        <article className="stat-card">
          <h3>Server Reset Countdown</h3>
          <div className="stat-big" data-testid="server-reset-countdown">
            {resetInfo.formattedHms}
          </div>
          <div className="stat-sub">
            Next reset: {resetInfo.targetLocalTime} ({snapshot.local_tz})
          </div>
        </article>

        <article className="stat-card">
          <h3>Original Resin Tracker</h3>
          {resinInfo ? (
            <>
              <div className="stat-big" data-testid="resin-counter">
                {resinInfo.currentResin} / {resinInfo.maxResin}
              </div>
              <progress
                value={resinInfo.currentResin}
                max={resinInfo.maxResin}
                aria-label="Original resin progress"
              />
              <div className="stat-sub" data-testid="resin-full-countdown">
                {resinInfo.isFull
                  ? "Full"
                  : `Full in ${resinInfo.formattedHms} (${resinInfo.fullAtLocalTime})`}
              </div>
            </>
          ) : (
            <div className="stat-sub" data-testid="notes-unavailable">
              Real-Time Notes unavailable
            </div>
          )}
        </article>
      </div>

      {notes ? (
        <div className="notes-mini-grid">
          <div className="stat-card">
            <h3>Commissions</h3>
            <div className="stat-big">
              {notes.completed_commissions} / {notes.max_commissions}
            </div>
            <div className="stat-sub">
              {notes.commission_reward_claimed
                ? "✓ Bonus claimed"
                : "Bonus unclaimed"}
            </div>
          </div>

          <div className="stat-card">
            <h3>Expeditions</h3>
            <div className="stat-big">
              {notes.expeditions_finished} / {notes.expeditions_out}
            </div>
            <div className="stat-sub">Max slots: {notes.max_expeditions}</div>
          </div>

          <div className="stat-card">
            <h3>Teapot Currency</h3>
            <div className="stat-big">
              {notes.realm_currency} / {notes.max_realm_currency}
            </div>
            <progress
              value={notes.realm_currency}
              max={Math.max(1, notes.max_realm_currency)}
              aria-label="Realm currency progress"
            />
          </div>

          <div className="stat-card">
            <h3>Weekly Discounts</h3>
            <div className="stat-big">
              {notes.weekly_discounts_left} / {notes.max_weekly_discounts}
            </div>
            <div className="stat-sub">Halved resin bosses left</div>
          </div>

          <div className="stat-card">
            <h3>Parametric Transformer</h3>
            <div className="stat-big">
              {notes.transformer_ready_in_seconds === null
                ? "Unknown"
                : notes.transformer_ready_in_seconds === 0
                  ? "Ready"
                  : formatDurationCompact(notes.transformer_ready_in_seconds)}
            </div>
            <div className="stat-sub">Weekly gadget status</div>
          </div>
        </div>
      ) : null}
    </section>
  );
}
