import { useState } from "react";
import type { SyncLogEntry, SyncLogsResponse } from "../types/snapshot.ts";
import { formatInTimeZone } from "../lib/time.ts";

export interface SyncLogsPanelProps {
  logs: SyncLogEntry[];
  localTz: string;
  onLogsUpdated: (logs: SyncLogEntry[]) => void;
}

export function SyncLogsPanel({
  logs,
  localTz,
  onLogsUpdated,
}: SyncLogsPanelProps) {
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleRefresh() {
    setRefreshing(true);
    setError(null);
    try {
      const response = await fetch("/api/sync-logs?limit=20", {
        headers: { Accept: "application/json" },
      });
      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }
      const data = (await response.json()) as SyncLogsResponse;
      onLogsUpdated(Array.isArray(data.logs) ? data.logs : []);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to refresh sync logs",
      );
    } finally {
      setRefreshing(false);
    }
  }

  return (
    <section className="panel" aria-labelledby="sync-logs-heading">
      <div className="panel-header">
        <h2 id="sync-logs-heading">D1 Sync History ({logs.length})</h2>
        <button
          type="button"
          className="btn"
          disabled={refreshing}
          onClick={() => void handleRefresh()}
        >
          {refreshing ? "Refreshing…" : "Refresh Logs"}
        </button>
      </div>

      {error ? (
        <div className="banner banner-danger" role="alert">
          Failed to refresh sync logs: {error}
        </div>
      ) : null}

      {logs.length === 0 ? (
        <p className="hint-text">
          No sync logs recorded in D1 yet. Push a snapshot with{" "}
          <code>gplanner push-web</code> or <code>POST /api/ingest</code>.
        </p>
      ) : (
        <div
          tabIndex={0}
          role="region"
          aria-labelledby="sync-logs-caption"
          className="table-wrapper"
        >
          <table className="data-table">
            <caption id="sync-logs-caption">
              Recent snapshot and metadata ingest events
            </caption>
            <thead>
              <tr>
                <th scope="col">Created</th>
                <th scope="col">Status</th>
                <th scope="col">Source</th>
                <th scope="col">Server Day</th>
                <th scope="col">Counts</th>
                <th scope="col">Message</th>
              </tr>
            </thead>
            <tbody>
              {logs.map((entry) => (
                <tr key={entry.id}>
                  <th scope="row">
                    {formatInTimeZone(entry.created_at, localTz)}
                  </th>
                  <td data-label="Status">
                    <span
                      className={`pill ${
                        entry.status === "ok" ? "pill-ok" : "pill-danger"
                      }`}
                    >
                      {entry.status === "ok" ? "✓ ok" : "✕ error"}
                    </span>
                  </td>
                  <td data-label="Source">{entry.source}</td>
                  <td data-label="Server Day">{entry.server_day ?? "—"}</td>
                  <td data-label="Counts">
                    {entry.characters_count}c / {entry.teams_count}t /{" "}
                    {entry.materials_count}m / {entry.warnings_count}w
                  </td>
                  <td data-label="Message">{entry.message ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
