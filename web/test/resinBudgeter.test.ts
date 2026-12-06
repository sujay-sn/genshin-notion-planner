import { describe, expect, it } from "vitest";
import demoSnapshot from "../src/data/demo-snapshot.json";
import { sanitizeHttpUrl } from "../src/lib/elements.ts";
import {
  addFragileResin,
  adjustBudgeterStepRuns,
  buildOverworldTasks,
  computeBudgeterSummary,
  createInitialBudgeterState,
  toggleBudgeterStep,
} from "../src/lib/resinBudgeter.ts";
import type { SnapshotV1 } from "../src/types/snapshot.ts";

const DEMO = demoSnapshot as SnapshotV1;

describe("resinBudgeter & URL sanitization", () => {
  it("initializes from snapshot resin_plan and adds +60 fragile resin clamped to 2000", () => {
    const initial = createInitialBudgeterState(DEMO.resin_plan);
    expect(initial.availableResin).toBe(200);
    expect(initial.steps.length).toBe(4);

    const plusOne = addFragileResin(initial);
    expect(plusOne.availableResin).toBe(260);

    const clamped = addFragileResin({ ...initial, availableResin: 1980 });
    expect(clamped.availableResin).toBe(2000);
  });

  it("applies condensed resin ONLY to condensed_eligible 20-resin domains, never 40/30/60 bosses", () => {
    const initial = createInitialBudgeterState(DEMO.resin_plan);
    // Demo steps:
    // 0: Pale Forgotten Glory (20 resin, 4 runs, condensed_eligible=true)
    // 1: Echoes of the Deep Tides (20 resin, 2 runs, condensed_eligible=true)
    // 2: Boss — Secret Source Automaton (40 resin, 1 run, condensed_eligible=false)
    // 3: Denouement of Sin (20 resin, 2 runs, condensed_eligible=true)
    const withCondensed = {
      ...initial,
      availableResin: 20, // Insufficient for the 40-resin boss!
      condensedOnHand: 5, // 200 resin worth of condensed crystals
    };

    const summary = computeBudgeterSummary(withCondensed);
    // 2+1+1 = 4 condensed used across the 3 eligible 20-resin domain steps (covering 160 resin)
    expect(summary.condensedUsed).toBe(4);
    expect(summary.condensedUnused).toBe(1);
    // The 40-resin boss CANNOT use the remaining 1 condensed crystal!
    const bossStep = summary.allocatedSteps.find(
      (s) => s.key === "Boss — Secret Source Automaton",
    );
    expect(bossStep?.condensedUsed).toBe(0);
    expect(bossStep?.originalResinCost).toBe(40);
    // Therefore Original Resin is in deficit by 20 despite 1 unused Condensed!
    expect(summary.originalResinRequired).toBe(40);
    expect(summary.isOverBudget).toBe(true);
    expect(summary.deficitOriginalResin).toBe(20);
  });

  it("never applies condensed resin to 30/60-resin weekly bosses", () => {
    const weeklyPlan = {
      ...DEMO.resin_plan,
      steps: [
        {
          tier: 1,
          category: "weekly_boss",
          key: "Weekly — All-Devouring Narwhal",
          source: "All-Devouring Narwhal",
          region: "Fontaine",
          runs: 2,
          resin_per_run: 30,
          total_resin: 60,
          condensed_runs: 0,
          single_runs: 2,
          condensed_eligible: false,
          materials: ["Lightless Mass"],
          short_by_total: 2,
          characters: ["Furina"],
          icon: null,
          notes: "Weekly boss",
        },
      ],
    };
    const state = {
      ...createInitialBudgeterState(weeklyPlan),
      availableResin: 60,
      condensedOnHand: 2,
    };
    const summary = computeBudgeterSummary(state);
    expect(summary.condensedUsed).toBe(0);
    expect(summary.originalResinRequired).toBe(60);
    expect(summary.isOverBudget).toBe(false);
  });

  it("toggles steps and adjusts run counts cleanly", () => {
    const initial = createInitialBudgeterState(DEMO.resin_plan);
    const toggled = toggleBudgeterStep(initial, "Denouement of Sin");
    const summaryToggled = computeBudgeterSummary(toggled);
    expect(summaryToggled.allocatedTotalResin).toBe(160);

    const incremented = adjustBudgeterStepRuns(
      toggled,
      "Denouement of Sin",
      1,
    );
    const denouement = incremented.steps.find(
      (s) => s.key === "Denouement of Sin",
    );
    expect(denouement?.included).toBe(true);
    expect(denouement?.runs).toBe(3);
  });

  it("sanitizes http/https URLs and strips malicious schemes", () => {
    expect(sanitizeHttpUrl("https://act.hoyolab.com/ys/map")).toBe(
      "https://act.hoyolab.com/ys/map",
    );
    expect(sanitizeHttpUrl("http://127.0.0.1:8787/test")).toBe(
      "http://127.0.0.1:8787/test",
    );
    expect(sanitizeHttpUrl("javascript:alert(1)")).toBeNull();
    expect(sanitizeHttpUrl("data:text/html,<script>alert(1)</script>")).toBeNull();
    expect(sanitizeHttpUrl("vbscript:msgbox(1)")).toBeNull();
    expect(sanitizeHttpUrl("java\nscript:alert(1)")).toBeNull();
    expect(sanitizeHttpUrl("   ")).toBeNull();
    expect(sanitizeHttpUrl(null)).toBeNull();
  });

  it("sanitizes overworld task map links", () => {
    const tasks = buildOverworldTasks(
      [
        {
          ...DEMO.resin_plan.overworld_tasks[0],
          map_link: "javascript:alert('xss')",
        },
      ],
      DEMO.materials,
    );
    expect(tasks[0].safeMapLink).toBeNull();
  });

  it("never applies condensed resin when condensed_eligible is false even if resin_per_run is 20", () => {
    const nonEligiblePlan = {
      ...DEMO.resin_plan,
      steps: [
        {
          tier: 2,
          category: "ley_line",
          key: "Special Event — Non-Condensed",
          source: "Event",
          region: "Mondstadt",
          runs: 4,
          resin_per_run: 20,
          total_resin: 80,
          condensed_runs: 0,
          single_runs: 4,
          condensed_eligible: false,
          materials: ["Hero's Wit"],
          short_by_total: null,
          characters: [],
          icon: null,
          notes: "Original resin only",
        },
      ],
    };
    const state = {
      ...createInitialBudgeterState(nonEligiblePlan),
      availableResin: 40,
      condensedOnHand: 5,
    };
    const summary = computeBudgeterSummary(state);
    expect(summary.condensedUsed).toBe(0);
    expect(summary.condensedUnused).toBe(5);
    expect(summary.originalResinRequired).toBe(80);
    expect(summary.isOverBudget).toBe(true);
    expect(summary.deficitOriginalResin).toBe(40);
  });
});
