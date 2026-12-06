import { useCallback, useEffect, useState } from "react";
import type {
  ApiErrorResponse,
  DashboardMode,
  DashboardResponse,
  SyncLogEntry,
} from "./types/snapshot.ts";
import { BuildCardGrid } from "./components/BuildCardGrid.tsx";
import { LiveTimers } from "./components/LiveTimers.tsx";
import { MaterialsPanel } from "./components/MaterialsPanel.tsx";
import { ResinBudgeter } from "./components/ResinBudgeter.tsx";
import { SyncLogsPanel } from "./components/SyncLogsPanel.tsx";
import { TeamsDashboard } from "./components/TeamsDashboard.tsx";
import { TopBar } from "./components/TopBar.tsx";

type DashboardSection =
  | "all"
  | "budgeter"
  | "builds"
  | "teams"
  | "materials"
  | "logs";

const SECTION_TABS: Array<{ id: DashboardSection; label: string }> = [
  { id: "all", label: "Overview" },
  { id: "budgeter", label: "Resin Budgeter" },
  { id: "builds", label: "Builds" },
  { id: "teams", label: "Teams" },
  { id: "materials", label: "Materials" },
  { id: "logs", label: "Sync Logs" },
];

export default function App() {
  const [requestedMode, setRequestedMode] = useState<DashboardMode>("auto");
  const [dashboard, setDashboard] = useState<DashboardResponse | null>(null);
  const [syncLogs, setSyncLogs] = useState<SyncLogEntry[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [activeSection, setActiveSection] = useState<DashboardSection>("all");
  const [demoStartMs, setDemoStartMs] = useState<number>(() => Date.now());

  const loadDashboard = useCallback(async (mode: DashboardMode) => {
    setLoading(true);
    setError(null);
    try {
      const response = await fetch(`/api/dashboard?mode=${mode}`, {
        headers: { Accept: "application/json" },
      });
      if (!response.ok) {
        let message = `HTTP ${response.status}`;
        try {
          const errBody = (await response.json()) as ApiErrorResponse;
          if (errBody?.error) {
            message = errBody.error;
          }
        } catch {
          // Ignore non-JSON error body
        }
        throw new Error(message);
      }
      const data = (await response.json()) as DashboardResponse;
      setDashboard(data);
      setSyncLogs(Array.isArray(data.sync_logs) ? data.sync_logs : []);
      if (data.mode === "demo") {
        setDemoStartMs(Date.now());
      }
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to load dashboard",
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadDashboard(requestedMode);
  }, [loadDashboard, requestedMode]);

  useEffect(() => {
    if (dashboard) {
      document.title = `${dashboard.snapshot.title} · Genshin Notion Planner`;
    }
  }, [dashboard]);

  function handleSelectMode(nextMode: DashboardMode) {
    setRequestedMode(nextMode);
  }

  return (
    <div className="app-shell">
      <a href="#main-content" className="skip-link visually-hidden">
        Skip to main content
      </a>

      {dashboard ? (
        <TopBar
          snapshot={dashboard.snapshot}
          activeMode={dashboard.mode}
          requestedMode={requestedMode}
          hasIngested={dashboard.has_ingested}
          ingestedAt={dashboard.ingested_at}
          snapshotId={dashboard.snapshot_id}
          loading={loading}
          onSelectMode={handleSelectMode}
          onRefresh={() => void loadDashboard(requestedMode)}
        />
      ) : (
        <header className="topbar">
          <div className="topbar-title-row">
            <h1>Genshin Notion Planner</h1>
            <span className="mode-badge">Read-Only</span>
          </div>
        </header>
      )}

      <nav className="section-nav" aria-label="Dashboard sections">
        <ul>
          {SECTION_TABS.map((tab) => (
            <li key={tab.id}>
              <button
                type="button"
                className="nav-tab"
                aria-current={activeSection === tab.id ? "page" : undefined}
                onClick={() => setActiveSection(tab.id)}
              >
                {tab.label}
              </button>
            </li>
          ))}
        </ul>
      </nav>

      <main id="main-content" tabIndex={-1} style={{ display: "grid", gap: "1.25rem" }}>
        {error ? (
          <div className="banner banner-danger" role="alert">
            <strong>Unable to load dashboard:</strong> {error}
            <div>
              <button
                type="button"
                className="btn"
                onClick={() => void loadDashboard(requestedMode)}
              >
                Retry
              </button>
            </div>
          </div>
        ) : null}

        {loading && !dashboard ? (
          <section className="panel" aria-busy="true">
            <p className="hint-text">Loading planner snapshot…</p>
          </section>
        ) : null}

        {dashboard ? (
          <>
            {dashboard.snapshot.warnings.length > 0 ? (
              <div className="banner banner-warn" role="status">
                <strong>Snapshot Notices</strong>
                <ul>
                  {dashboard.snapshot.warnings.map((warn, idx) => (
                    <li key={`${idx}-${warn}`}>{warn}</li>
                  ))}
                </ul>
              </div>
            ) : null}

            {activeSection === "all" ? (
              <LiveTimers
                snapshot={dashboard.snapshot}
                mode={dashboard.mode}
                demoStartMs={demoStartMs}
              />
            ) : null}

            {activeSection === "all" || activeSection === "budgeter" ? (
              <ResinBudgeter
                resinPlan={dashboard.snapshot.resin_plan}
                materials={dashboard.snapshot.materials}
                localTz={dashboard.snapshot.local_tz}
              />
            ) : null}

            {activeSection === "all" || activeSection === "builds" ? (
              <BuildCardGrid characters={dashboard.snapshot.characters} />
            ) : null}

            {activeSection === "all" || activeSection === "teams" ? (
              <TeamsDashboard
                teams={dashboard.snapshot.teams}
                characters={dashboard.snapshot.characters}
              />
            ) : null}

            {activeSection === "all" || activeSection === "materials" ? (
              <MaterialsPanel
                materials={dashboard.snapshot.materials}
                localTz={dashboard.snapshot.local_tz}
              />
            ) : null}

            {activeSection === "all" || activeSection === "logs" ? (
              <SyncLogsPanel
                logs={syncLogs}
                localTz={dashboard.snapshot.local_tz}
                onLogsUpdated={setSyncLogs}
              />
            ) : null}
          </>
        ) : null}
      </main>

      <footer className="app-footer">
        Genshin Notion Planner · Public Read-Only Companion · Zero credentials
        exposed client-side
      </footer>
    </div>
  );
}
