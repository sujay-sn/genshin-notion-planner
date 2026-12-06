import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "../src/App.tsx";
import { BuildCardGrid } from "../src/components/BuildCardGrid.tsx";
import { LiveTimers } from "../src/components/LiveTimers.tsx";
import { MaterialsPanel } from "../src/components/MaterialsPanel.tsx";
import { ResinBudgeter } from "../src/components/ResinBudgeter.tsx";
import { TeamsDashboard } from "../src/components/TeamsDashboard.tsx";
import demoSnapshot from "../src/data/demo-snapshot.json";
import type {
  CharacterEntrySnapshot,
  DashboardResponse,
  SnapshotV1,
  SyncLogEntry,
  TeamSnapshot,
} from "../src/types/snapshot.ts";

const DEMO = demoSnapshot as SnapshotV1;

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

function makeDashboardResponse(
  overrides: Partial<DashboardResponse> = {},
): DashboardResponse {
  return {
    mode: "demo",
    read_only: true,
    has_ingested: false,
    snapshot_id: null,
    ingested_at: null,
    snapshot: DEMO,
    sync_logs: [],
    ...overrides,
  };
}

describe("SPA & UI components", () => {
  it("renders App in Public Demo mode when has_ingested is false and disables Auto / Live", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response(JSON.stringify(makeDashboardResponse()), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      ),
    );

    render(<App />);

    expect(await screen.findByText("Public Demo · Read-Only")).toBeInTheDocument();
    const liveBtn = screen.getByRole("button", { name: "Auto / Live" });
    expect(liveBtn).toBeDisabled();
    expect(
      screen.getByText(/Live mode is disabled because no snapshot has been ingested/i),
    ).toBeInTheDocument();
    expect(screen.getByText(/Showcase demo data loaded/i)).toBeInTheDocument();
    expect(screen.getByTestId("resin-full-countdown")).toHaveTextContent(
      /Full in \d{2}:\d{2}:\d{2}/,
    );
  });

  it("renders App in Live Sync mode when ingested, toggles to demo, and refreshes sync logs", async () => {
    const sampleLog: SyncLogEntry = {
      id: "log-1",
      snapshot_id: "snap-12345678",
      status: "ok",
      source: "api-ingest",
      server_day: "2026-12-06",
      schema_version: 1,
      characters_count: 6,
      teams_count: 3,
      materials_count: 7,
      warnings_count: 1,
      r2_key: "snapshots/2026-12-06/snap-12345678.json",
      message: "Ingested",
      created_at: "2026-12-06T10:00:00+00:00",
    };

    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/sync-logs")) {
        return new Response(
          JSON.stringify({
            logs: [
              sampleLog,
              { ...sampleLog, id: "log-2", message: "Refreshed entry" },
            ],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.includes("mode=demo")) {
        return new Response(
          JSON.stringify(
            makeDashboardResponse({
              mode: "demo",
              has_ingested: true,
              sync_logs: [sampleLog],
            }),
          ),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response(
        JSON.stringify(
          makeDashboardResponse({
            mode: "live",
            has_ingested: true,
            snapshot_id: "snap-12345678",
            ingested_at: "2026-12-06T10:00:00+00:00",
            sync_logs: [sampleLog],
          }),
        ),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    });

    vi.stubGlobal("fetch", fetchMock);

    render(<App />);

    expect(await screen.findByText("Live Sync · Read-Only")).toBeInTheDocument();
    const refreshLogsBtn = screen.getByRole("button", { name: "Refresh Logs" });
    fireEvent.click(refreshLogsBtn);

    expect(await screen.findByText("Refreshed entry")).toBeInTheDocument();

    const demoBtn = screen.getByRole("button", { name: "Public Demo" });
    fireEvent.click(demoBtn);

    await waitFor(() => {
      expect(screen.getByText("Public Demo · Read-Only")).toBeInTheDocument();
    });
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/dashboard?mode=demo",
      expect.any(Object),
    );
  });

  it("handles standalone daily null fields, status filters, malicious URLs, and avatar onError fallback", () => {
    const standaloneChars: CharacterEntrySnapshot[] = [
      {
        page_id: "daily-only-1",
        hoyo_id: null,
        name: "Chevreuse",
        priority: 1,
        building: true,
        build_status: null,
        build_check: "Pending roster sync",
        recommended_set: "4pc Noblesse Oblige",
        icon: "javascript:alert(1)",
        cover: "data:text/html,evil",
        roster: null,
        recommendation: null,
      },
      {
        page_id: "daily-only-2",
        hoyo_id: 10000089,
        name: "Furina",
        priority: 2,
        building: false,
        build_status: "Ready",
        build_check: "OK",
        recommended_set: "4pc Golden Troupe",
        icon: "https://gi.yatta.moe/assets/UI/UI_AvatarIcon_Furina.png",
        cover: null,
        roster: DEMO.characters[0].roster,
        recommendation: DEMO.characters[0].recommendation,
      },
    ];

    render(<BuildCardGrid characters={standaloneChars} />);

    // "All" retains build_status: null
    expect(screen.getByText("Chevreuse")).toBeInTheDocument();
    expect(screen.getByText("Furina")).toBeInTheDocument();

    // Malicious icon URL sanitized -> falls back to initials CH instead of img
    expect(screen.getByText("CH")).toBeInTheDocument();
    expect(document.querySelector('img[src^="javascript:"]')).toBeNull();
    expect(document.querySelector('img[src^="data:"]')).toBeNull();

    // Simulate broken Furina avatar image -> graceful initials fallback
    const furinaImg = screen.getByAltText("Furina");
    fireEvent.error(furinaImg);
    expect(screen.getByText("FU")).toBeInTheDocument();

    // "Building" filter matches build_status === null && building === true
    fireEvent.click(screen.getByRole("button", { name: "Building" }));
    expect(screen.getByText("Chevreuse")).toBeInTheDocument();
    expect(screen.queryByText("Furina")).not.toBeInTheDocument();
  });

  it("gracefully renders LiveTimers when notes is null", () => {
    render(
      <LiveTimers
        snapshot={{ ...DEMO, notes: null }}
        mode="live"
        demoStartMs={Date.now()}
      />,
    );
    expect(screen.getByTestId("notes-unavailable")).toHaveTextContent(
      "Real-Time Notes unavailable",
    );
  });

  it("sorts active teams first then meta_rank, and falls back to members when slots is empty", () => {
    const teams: TeamSnapshot[] = [
      {
        key: "bench-rank-1",
        name: "Bench Rank 1",
        archetype: "Freeze",
        mode: "abyss",
        meta_rank: 1,
        usage_pct: 5,
        active: false,
        readiness_pct: 50,
        is_ready: false,
        notes: "",
        icon_url: null,
        members: [{ hoyo_id: 10000089, name: "Furina" }],
        slots: [],
      },
      {
        key: "active-rank-3",
        name: "Active Rank 3",
        archetype: "Vaporize",
        mode: "abyss",
        meta_rank: 3,
        usage_pct: 20,
        active: true,
        readiness_pct: 90,
        is_ready: true,
        notes: "",
        icon_url: null,
        members: [],
        slots: [
          {
            slot_index: 0,
            requested_character: "Lyney",
            role: "On-Field DPS",
            required: true,
            assigned_character: null,
            assigned_hoyo_id: null,
            is_substitute: false,
            substitutes_listed: [],
            in_meta: false,
          },
        ],
      },
    ];

    render(<TeamsDashboard teams={teams} characters={DEMO.characters} />);
    const headings = screen
      .getAllByRole("heading", { level: 3 })
      .map((h) => h.textContent);
    expect(headings).toEqual(["Active Rank 3", "Bench Rank 1"]);
    expect(screen.getByText("Missing: Lyney")).toBeInTheDocument();
    expect(screen.getByText("Team Member")).toBeInTheDocument();
  });

  it("filters materials to short_by > 0 by default and sanitizes map links", () => {
    render(
      <MaterialsPanel
        materials={[
          ...DEMO.materials,
          {
            page_id: "zero-short",
            item_id: 999,
            name: "Zero Short Item",
            type: "Local specialty",
            source: "Mondstadt",
            region: "Mondstadt",
            farm_days: ["Mon"],
            resin_cost: null,
            short_by: 0,
            back_at: null,
            map_link: "javascript:alert(1)",
            icon: null,
          },
        ]}
        localTz="UTC"
      />,
    );

    expect(screen.queryByText("Zero Short Item")).not.toBeInTheDocument();
    fireEvent.click(screen.getByLabelText(/Show all/i));
    expect(screen.getByText("Zero Short Item")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Zero Short Item/i })).toBeNull();
  });

  it("updates ResinBudgeter interactively via +60 Fragile, run stepper, condensed input, and Reset", () => {
    render(
      <ResinBudgeter
        resinPlan={DEMO.resin_plan}
        materials={DEMO.materials}
        localTz={DEMO.local_tz}
      />,
    );

    expect(screen.getByTestId("budget-total-capacity")).toHaveTextContent("200");
    expect(screen.getByTestId("budget-allocated")).toHaveTextContent("200");
    expect(screen.getByTestId("budget-remaining")).toHaveTextContent("0");

    fireEvent.click(screen.getByRole("button", { name: "+60 Fragile" }));
    expect(screen.getByTestId("budget-total-capacity")).toHaveTextContent("260");
    expect(screen.getByTestId("budget-remaining")).toHaveTextContent("60");

    // Increase Boss — Secret Source Automaton by 2 runs (+80 resin -> 20 deficit)
    const incBoss = screen.getByRole("button", {
      name: "Increase runs for Boss — Secret Source Automaton",
    });
    fireEvent.click(incBoss);
    fireEvent.click(incBoss);

    expect(screen.getByRole("alert")).toHaveTextContent(
      /Over Original Resin budget by 20 resin/i,
    );

    // Reset restores initial state
    fireEvent.click(screen.getByRole("button", { name: "Reset" }));
    expect(screen.getByTestId("budget-total-capacity")).toHaveTextContent("200");
    expect(screen.getByTestId("budget-remaining")).toHaveTextContent("0");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("blocks dangerous URLs in character cover/icon, team icon_url, and overworld map_link", () => {
    const charsWithBadUrls: CharacterEntrySnapshot[] = [
      {
        ...DEMO.characters[0],
        icon: "https://gi.yatta.moe/assets/UI/UI_AvatarIcon_Furina.png",
        cover: "javascript:alert(1)",
      },
      {
        ...DEMO.characters[1],
        icon: "data:text/html,<script>alert(1)</script>",
        cover: "data:text/html,cover",
      },
    ];
    const teamsWithBadUrls: TeamSnapshot[] = [
      {
        ...DEMO.teams[0],
        icon_url: "javascript:alert(1)",
      },
    ];

    render(
      <>
        <BuildCardGrid characters={charsWithBadUrls} />
        <TeamsDashboard teams={teamsWithBadUrls} characters={charsWithBadUrls} />
        <ResinBudgeter
          resinPlan={{
            ...DEMO.resin_plan,
            overworld_tasks: [
              {
                ...DEMO.resin_plan.overworld_tasks[0],
                map_link: "data:text/html,<script>alert(1)</script>",
              },
            ],
          }}
          materials={DEMO.materials}
          localTz={DEMO.local_tz}
        />
      </>,
    );

    expect(document.querySelector('img[src^="javascript:"]')).toBeNull();
    expect(document.querySelector('img[src^="data:"]')).toBeNull();
    expect(document.querySelector('a[href^="javascript:"]')).toBeNull();
    expect(document.querySelector('a[href^="data:"]')).toBeNull();
    expect(screen.queryByRole("link", { name: /Teyvat Map/i })).toBeNull();
  });

  it("clamps negative elapsed time in LiveTimers when generated_at is slightly in the future", () => {
    const futureGeneratedAt = new Date(Date.now() + 5 * 60 * 1000).toISOString();
    const futureFullAt = new Date(Date.now() + 60 * 60 * 1000).toISOString();
    const futureResetAt = new Date(Date.now() + 2 * 60 * 60 * 1000).toISOString();

    render(
      <LiveTimers
        snapshot={{
          ...DEMO,
          generated_at: futureGeneratedAt,
          next_reset_utc: futureResetAt,
          notes: {
            ...DEMO.notes!,
            current_resin: 138,
            max_resin: 200,
            resin_full_in_seconds: 3600,
            resin_full_at_utc: futureFullAt,
          },
        }}
        mode="live"
        demoStartMs={Date.now()}
      />,
    );

    expect(screen.getByTestId("resin-counter")).toHaveTextContent("138 / 200");
    expect(screen.getByTestId("resin-full-countdown")).toHaveTextContent(
      /Full in 00:59:5\d|Full in 01:00:00/,
    );
  });
});
