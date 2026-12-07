import "@testing-library/jest-dom/vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "../src/App.tsx";
import { BuildCardGrid } from "../src/components/BuildCardGrid.tsx";
import { CharacterCard } from "../src/components/CharacterCard.tsx";
import { LiveTimers } from "../src/components/LiveTimers.tsx";
import { MaterialsPanel } from "../src/components/MaterialsPanel.tsx";
import { ResinBudgeter } from "../src/components/ResinBudgeter.tsx";
import { TeamsDashboard } from "../src/components/TeamsDashboard.tsx";
import { TopBar } from "../src/components/TopBar.tsx";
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
  vi.useRealTimers();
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

  it("handles real-shape 66-character HoYoLAB snapshot: ER/EM stat selection, readiness bar, Queued & deterministic sort", () => {
    const baseChar = DEMO.characters[0];
    const sixtySixChars: CharacterEntrySnapshot[] = Array.from(
      { length: 66 },
      (_, idx) => {
        const isBuilt = idx === 0;
        const statusPool = ["Queued", "Ready", "Needs Artifacts", "Building"];
        const status =
          idx === 65
            ? "Building"
            : idx === 64
              ? "Needs Artifacts"
              : idx === 63
                ? "Ready"
                : statusPool[idx % statusPool.length];
        const building = status === "Building" || idx === 64;
        const priority =
          idx === 65 ? 1 : idx === 64 ? 2 : idx === 62 ? 1 : null;
        return {
          ...baseChar,
          page_id: `char-page-${idx}`,
          hoyo_id: 10000100 + idx,
          name: `Unit ${String(idx).padStart(2, "0")}`,
          priority,
          building,
          build_status: status,
          roster: {
            ...baseChar.roster!,
            hoyo_id: 10000100 + idx,
            name: `Unit ${String(idx).padStart(2, "0")}`,
            stats: [
              { name: "Max HP", final: "17,419", base: "10,956", add: "6,463" },
              { name: "CRIT Rate", final: "65.3%", base: "5.0%", add: "60.3%" },
              { name: "ATK", final: "1,921", base: "813", add: "1,108" },
              { name: "CRIT DMG", final: "169.0%", base: "50.0%", add: "119.0%" },
              { name: "DEF", final: "976", base: "711", add: "264" },
              { name: "Healing Bonus", final: "0.0%", base: "0.0%", add: "" },
              // Real HoYoLAB positions: EM at index 6, ER at index 9
              { name: "Elemental Mastery", final: isBuilt ? "248" : "0", base: "0", add: "" },
              { name: "Incoming Healing Bonus", final: "0.0%", base: "0.0%", add: "" },
              { name: "Cryo DMG Bonus", final: isBuilt ? "61.6%" : "0.0%", base: "0.0%", add: "" },
              { name: "Energy Recharge", final: isBuilt ? "182.4%" : "100.0%", base: "100.0%", add: "" },
              { name: "CD Reduction", final: "0.0%", base: "0.0%", add: "" },
              { name: "Shield Strength", final: "0.0%", base: "0.0%", add: "" },
            ],
          },
          recommendation: {
            ...baseChar.recommendation!,
            build_status: status,
            readiness_score: isBuilt ? 0.86 : 0.45,
            building,
            priority,
          },
        };
      },
    );

    render(<BuildCardGrid characters={sixtySixChars} />);

    expect(
      screen.getByRole("heading", { name: "Character Builds (66 / 66)" }),
    ).toBeInTheDocument();

    const cardHeadings = screen
      .getAllByRole("heading", { level: 3 })
      .map((h) => h.textContent);
    // Unit 65 (building, priority 1) and Unit 64 (building, priority 2) sort first,
    // followed by remaining building units, then non-building Unit 62 (priority 1)
    expect(cardHeadings[0]).toBe("Unit 65");
    expect(cardHeadings[1]).toBe("Unit 64");

    // Verify Queued filter works cleanly
    fireEvent.click(screen.getByRole("button", { name: "Queued" }));
    const queuedHeading = screen.getByRole("heading", { level: 2 }).textContent;
    expect(queuedHeading).toMatch(/Character Builds \(\d+ \/ 66\)/);

    // Render single CharacterCard for Unit 00 to inspect ER/EM stat prioritization & readiness progress bar
    cleanup();
    render(<CharacterCard character={sixtySixChars[0]} />);
    const progress = screen.getByRole("progressbar", {
      name: "Unit 00 readiness",
    });
    expect(progress).toHaveAttribute("value", "86");
    expect(screen.getByText("86%")).toBeInTheDocument();
    expect(screen.getByText("Energy Recharge: 182.4%")).toBeInTheDocument();
    expect(screen.getByText("Elemental Mastery: 248")).toBeInTheDocument();
    expect(screen.queryByText(/Healing Bonus/i)).toBeNull();
    expect(screen.queryByText(/Shield Strength/i)).toBeNull();
  });

  it("renders ResinBudgeter deferred_weekly_bosses, step.notes, sanitized icons, and hides broken icons", () => {
    render(
      <ResinBudgeter
        resinPlan={{
          ...DEMO.resin_plan,
          deferred_weekly_bosses: ["The Knave", "Lord of Eroded Primal Fire"],
          steps: [
            {
              ...DEMO.resin_plan.steps[0],
              notes: "Use Condensed Resin on Tuesday.",
              icon: "https://gi.yatta.moe/assets/UI/UI_ItemIcon_104343.png",
            },
            {
              ...DEMO.resin_plan.steps[1],
              notes: "",
              icon: "javascript:alert(1)",
            },
          ],
          overworld_tasks: [
            {
              ...DEMO.resin_plan.overworld_tasks[0],
              icon: "https://gi.yatta.moe/assets/UI/UI_ItemIcon_101238.png",
            },
          ],
        }}
        materials={DEMO.materials}
        localTz={DEMO.local_tz}
      />,
    );

    expect(screen.getByText("Deferred Weekly Bosses")).toBeInTheDocument();
    expect(
      screen.getByText("The Knave, Lord of Eroded Primal Fire"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Use Condensed Resin on Tuesday."),
    ).toBeInTheDocument();

    const imgs = document.querySelectorAll("img");
    expect(imgs).toHaveLength(2);
    for (const img of imgs) {
      expect(img).toHaveAttribute("loading", "lazy");
      expect(img).toHaveAttribute("referrerpolicy", "no-referrer");
    }
    expect(document.querySelector('img[src^="javascript:"]')).toBeNull();

    // Simulate broken step icon -> removed from DOM
    fireEvent.error(imgs[0]);
    expect(document.querySelectorAll("img")).toHaveLength(1);
  });

  it("formats MaterialsPanel farm_days ([] -> Event / None, 7 -> Daily) and sorts deterministically", () => {
    render(
      <MaterialsPanel
        materials={[
          {
            page_id: "m-null",
            item_id: 1,
            name: "Zebra Null",
            type: "Gem",
            source: "Boss",
            region: null,
            farm_days: [],
            resin_cost: 40,
            short_by: null,
            back_at: null,
            map_link: null,
            icon: null,
          },
          {
            page_id: "m-daily",
            item_id: 2,
            name: "Brilliant Diamond Chunk",
            type: "Gem",
            source: "Weekly Boss",
            region: null,
            farm_days: [],
            resin_cost: 30,
            short_by: 4,
            back_at: null,
            map_link: null,
            icon: null,
          },
          {
            page_id: "m-all-week",
            item_id: 3,
            name: "Hero's Wit",
            type: "EXP",
            source: "Ley Line",
            region: null,
            farm_days: ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
            resin_cost: 20,
            short_by: 12,
            back_at: null,
            map_link: null,
            icon: null,
          },
          {
            page_id: "m-tue",
            item_id: 4,
            name: "Guide to Kindling",
            type: "Talent book",
            source: "Blazing Ruins",
            region: "Natlan",
            farm_days: ["Tue", "Fri", "Sun"],
            resin_cost: 20,
            short_by: 12,
            back_at: null,
            map_link: null,
            icon: null,
          },
        ]}
        localTz="UTC"
      />,
    );

    // Default filter hides null short_by; click Show all to test null-last sort
    fireEvent.click(screen.getByLabelText(/Show all/i));

    const rowHeaders = screen
      .getAllByRole("row")
      .slice(1)
      .map((row) => row.querySelector("th")?.textContent);
    expect(rowHeaders).toEqual([
      "Hero's Wit", // short_by: 12, type: EXP
      "Guide to Kindling", // short_by: 12, type: Talent book
      "Brilliant Diamond Chunk", // short_by: 4
      "Zebra Null", // short_by: null (last)
    ]);

    expect(screen.getAllByText("Event / None")).toHaveLength(2);
    expect(screen.getByText("Daily")).toBeInTheDocument();
    expect(screen.getByText("Tue, Fri, Sun")).toBeInTheDocument();
  });

  it("shows live stale-snapshot notice in LiveTimers and TopBar when next_reset_utc has passed in live mode", () => {
    const pastReset = new Date(Date.now() - 60 * 60 * 1000).toISOString();
    const staleSnapshot: SnapshotV1 = {
      ...DEMO,
      next_reset_utc: pastReset,
    };

    render(
      <>
        <TopBar
          snapshot={staleSnapshot}
          activeMode="live"
          requestedMode="auto"
          hasIngested={true}
          ingestedAt={DEMO.generated_at}
          snapshotId="snap-stale"
          loading={false}
          onSelectMode={() => {}}
          onRefresh={() => {}}
        />
        <LiveTimers
          snapshot={staleSnapshot}
          mode="live"
          demoStartMs={Date.now()}
        />
      </>,
    );

    expect(screen.getByTestId("topbar-stale-pill")).toHaveTextContent("Stale");
    expect(screen.getByTestId("stale-snapshot-badge")).toHaveTextContent(
      "Stale Snapshot",
    );
    expect(screen.getByTestId("stale-snapshot-banner")).toHaveTextContent(
      /Snapshot is stale/i,
    );

    // Demo mode must NOT show stale warnings even when next_reset_utc is in the past
    cleanup();
    render(
      <>
        <TopBar
          snapshot={staleSnapshot}
          activeMode="demo"
          requestedMode="demo"
          hasIngested={false}
          ingestedAt={null}
          snapshotId={null}
          loading={false}
          onSelectMode={() => {}}
          onRefresh={() => {}}
        />
        <LiveTimers
          snapshot={staleSnapshot}
          mode="demo"
          demoStartMs={Date.now()}
        />
      </>,
    );

    expect(screen.queryByTestId("topbar-stale-pill")).toBeNull();
    expect(screen.queryByTestId("stale-snapshot-badge")).toBeNull();
    expect(screen.queryByTestId("stale-snapshot-banner")).toBeNull();

    // Invalid next_reset_utc in live mode must NOT show false stale warning
    cleanup();
    render(
      <LiveTimers
        snapshot={{ ...DEMO, next_reset_utc: "not-a-timestamp" }}
        mode="live"
        demoStartMs={Date.now()}
      />,
    );
    expect(screen.queryByTestId("stale-snapshot-banner")).toBeNull();
  });

  it("transitions LiveTimers and TopBar live to stale when reset time passes without refresh", () => {
    vi.useFakeTimers();
    const baseNow = Date.parse("2026-12-07T08:59:58+00:00");
    vi.setSystemTime(baseNow);

    const upcomingResetSnapshot: SnapshotV1 = {
      ...DEMO,
      generated_at: "2026-12-06T09:00:00+00:00",
      next_reset_utc: "2026-12-07T09:00:00+00:00",
    };

    render(
      <>
        <TopBar
          snapshot={upcomingResetSnapshot}
          activeMode="live"
          requestedMode="auto"
          hasIngested={true}
          ingestedAt={upcomingResetSnapshot.generated_at}
          snapshotId="snap-live-tick"
          loading={false}
          onSelectMode={() => {}}
          onRefresh={() => {}}
        />
        <LiveTimers
          snapshot={upcomingResetSnapshot}
          mode="live"
          demoStartMs={baseNow}
        />
      </>,
    );

    expect(screen.queryByTestId("topbar-stale-pill")).toBeNull();
    expect(screen.queryByTestId("stale-snapshot-banner")).toBeNull();

    act(() => {
      vi.advanceTimersByTime(3000);
    });

    expect(screen.getByTestId("topbar-stale-pill")).toHaveTextContent("Stale");
    expect(screen.getByTestId("stale-snapshot-badge")).toHaveTextContent(
      "Stale Snapshot",
    );
    expect(screen.getByTestId("stale-snapshot-banner")).toHaveTextContent(
      /Snapshot is stale/i,
    );
  });
});
