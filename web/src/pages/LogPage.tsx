import { useId, useMemo, useState } from "react";
import type { MaterialSnapshot, SyncLogsResponse } from "../types/snapshot.ts";
import { usePlanner, useNow } from "../app/PlannerData.tsx";
import { useScene } from "../app/Shell.tsx";
import { Img } from "../components/Art.tsx";
import { Icon } from "../components/Icon.tsx";
import { apiFetch } from "../lib/api.ts";
import { focusCharacter, liveServerDay, serverWeekday } from "../lib/derive.ts";
import { sanitizeHttpUrl } from "../lib/elements.ts";
import { itemKeyOf } from "../lib/materialKey.ts";
import { formatInTimeZone } from "../lib/time.ts";

function farmDaysText(days: readonly string[]): string {
  if (days.length === 0) return "Any day";
  if (days.length === 7) return "Every day";
  return days.join(", ");
}

function sortMaterials(materials: readonly MaterialSnapshot[]): MaterialSnapshot[] {
  return [...materials].sort(
    (a, b) => (b.short_by ?? -1) - (a.short_by ?? -1) || a.type.localeCompare(b.type) || a.name.localeCompare(b.name),
  );
}

function MaterialsTable() {
  const { snapshot } = usePlanner();
  const [showAll, setShowAll] = useState(false);
  const [query, setQuery] = useState("");
  const searchId = useId();
  const materials = snapshot?.materials ?? [];
  const now = useNow(60_000);
  const today = snapshot ? serverWeekday(liveServerDay(snapshot.server_day, snapshot.next_reset_utc, now)) : null;
  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    return sortMaterials(
      materials.filter((m) => {
        if (!showAll && !((m.short_by ?? 0) > 0)) return false;
        if (q && !`${m.name} ${m.type} ${m.source} ${m.region ?? ""}`.toLowerCase().includes(q)) return false;
        return true;
      }),
    );
  }, [materials, showAll, query]);

  return (
    <section className="panel" aria-labelledby="materials-heading">
      <div className="panel-title-row">
        <h2 id="materials-heading">Materials</h2>
        <span className="muted">
          {materials.filter((m) => (m.short_by ?? 0) > 0).length} short of {materials.length} tracked
        </span>
      </div>
      <div className="log-controls">
        <label htmlFor={searchId} className="visually-hidden">
          Search materials
        </label>
        <input
          id={searchId}
          type="search"
          className="field"
          placeholder="Search by name, source or region"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <label className="toggle">
          <input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} />
          <span>Include materials you have enough of</span>
        </label>
      </div>
      <div className="table-scroll" role="region" aria-labelledby="materials-heading" tabIndex={0}>
        <table className="table">
          <thead>
            <tr>
              <th scope="col">Material</th>
              <th scope="col">From</th>
              <th scope="col">Days</th>
              <th scope="col" className="is-num">
                Resin
              </th>
              <th scope="col" className="is-num">
                Needed
              </th>
              <th scope="col">
                <span className="visually-hidden">Map</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map((m) => {
              const map = sanitizeHttpUrl(m.map_link);
              const openToday = today !== null && m.farm_days.length < 7 && m.farm_days.includes(today);
              return (
                <tr key={itemKeyOf(m)}>
                  <th scope="row">
                    <span className="mat-cell">
                      <Img src={m.icon} alt="" />
                      <span>
                        {m.name}
                        <span className="muted mat-type">{m.type}</span>
                      </span>
                    </span>
                  </th>
                  <td>
                    {m.source || "Unknown"}
                    {m.region ? <span className="muted"> in {m.region}</span> : null}
                  </td>
                  <td className={openToday ? "is-today" : undefined}>{farmDaysText(m.farm_days)}</td>
                  <td className="is-num num">{m.resin_cost ?? 0}</td>
                  <td className="is-num num">{m.short_by ?? "None"}</td>
                  <td>
                    {map ? (
                      <a className="icon-button" href={map} target="_blank" rel="noopener noreferrer" aria-label={`Open ${m.name} on the map`}>
                        <Icon name="map" />
                      </a>
                    ) : null}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function SyncHistory() {
  const { syncLogs, setSyncLogs, snapshot } = usePlanner();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const tz = snapshot?.local_tz ?? "UTC";

  async function reload() {
    setBusy(true);
    setError(null);
    try {
      const response = await apiFetch("/api/sync-logs?limit=20", { headers: { Accept: "application/json" } });
      if (!response.ok) throw new Error(`The API answered ${response.status}.`);
      const body = (await response.json()) as SyncLogsResponse;
      setSyncLogs(Array.isArray(body.logs) ? body.logs : []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't load the sync history.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel" aria-labelledby="sync-heading">
      <div className="panel-title-row">
        <h2 id="sync-heading">Sync history</h2>
        <button type="button" className="button button-quiet" disabled={busy} onClick={() => void reload()}>
          <Icon name="refresh" width={16} height={16} />
          {busy ? "Loading" : "Reload"}
        </button>
      </div>
      {error ? <p className="banner banner-danger">{error}</p> : null}
      {syncLogs.length === 0 ? (
        <p className="empty">
          Nothing has been pushed yet. Run <code>gplanner push-web</code> to send a snapshot.
        </p>
      ) : (
        <ol className="sync-list">
          {syncLogs.map((log) => (
            <li key={log.id} className={log.status === "ok" ? "is-ok" : "is-error"}>
              <span className="sync-dot" aria-hidden="true" />
              <span>
                <span className="sync-when">{formatInTimeZone(log.created_at, tz)}</span>
                <span className="muted">
                  {log.status === "ok" ? "Synced" : "Failed"} from {log.source}
                  {log.server_day ? ` for ${log.server_day}` : ""}
                  {log.status === "ok"
                    ? `: ${log.characters_count} characters, ${log.teams_count} teams, ${log.materials_count} materials`
                    : log.message
                      ? `: ${log.message}`
                      : ""}
                </span>
              </span>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

export function LogPage() {
  const { snapshot, dashboard, characters, refresh } = usePlanner();
  useScene(focusCharacter(characters));
  const [refreshing, setRefreshing] = useState(false);
  if (!snapshot || !dashboard) return null;
  const tz = snapshot.local_tz;

  return (
    <div className="log">
      <header className="page-head">
        <h1 id="page-title" tabIndex={-1}>
          Log
        </h1>
        <p className="muted">Where the data comes from, and everything the planner tracks.</p>
      </header>

      <section className="panel" aria-labelledby="snapshot-heading">
        <div className="panel-title-row">
          <h2 id="snapshot-heading">This snapshot</h2>
          <button
            type="button"
            className="button button-quiet"
            disabled={refreshing}
            onClick={() => {
              setRefreshing(true);
              void refresh().finally(() => setRefreshing(false));
            }}
          >
            <Icon name="refresh" width={16} height={16} />
            {refreshing ? "Checking" : "Check for a newer one"}
          </button>
        </div>
        <dl className="facts">
          <div>
            <dt>Server day</dt>
            <dd>{snapshot.server_day}</dd>
          </div>
          <div>
            <dt>Generated</dt>
            <dd>{formatInTimeZone(snapshot.generated_at, tz)}</dd>
          </div>
          <div>
            <dt>Uploaded</dt>
            <dd>{dashboard.ingested_at ? formatInTimeZone(dashboard.ingested_at, tz) : "Demo data"}</dd>
          </div>
          <div>
            <dt>Meta</dt>
            <dd>
              {snapshot.meta ? `${snapshot.meta.version}, game ${snapshot.meta.game_version}` : "None loaded"}
            </dd>
          </div>
          <div>
            <dt>Time zone</dt>
            <dd>{tz}</dd>
          </div>
          <div>
            <dt>Snapshot ID</dt>
            <dd className="num">{dashboard.snapshot_id ? dashboard.snapshot_id.slice(0, 8) : "None"}</dd>
          </div>
        </dl>
        {snapshot.warnings.length > 0 ? (
          <ul className="warnings">
            {snapshot.warnings.map((w, i) => (
              <li key={`${i}-${w}`}>{w}</li>
            ))}
          </ul>
        ) : null}
      </section>

      <MaterialsTable />
      <SyncHistory />
    </div>
  );
}
