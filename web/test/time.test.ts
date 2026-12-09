import { describe, expect, it } from "vitest";
import {
  computeResinTracker,
  computeServerResetCountdown,
  formatClockHms,
  formatDurationCompact,
  formatInTimeZone,
  projectDemoNextOccurrence,
} from "../src/lib/time.ts";
import type { DailyNotesSnapshot } from "../src/types/snapshot.ts";

const SAMPLE_NOTES: DailyNotesSnapshot = {
  current_resin: 138,
  max_resin: 200,
  resin_full_in_seconds: 29760, // 62 * 480s
  resin_full_at_utc: "2026-12-06T17:16:00+00:00",
  completed_commissions: 4,
  max_commissions: 4,
  commission_reward_claimed: true,
  weekly_discounts_left: 1,
  max_weekly_discounts: 3,
  expeditions_finished: 2,
  expeditions_out: 5,
  max_expeditions: 5,
  realm_currency: 1640,
  max_realm_currency: 2400,
  transformer_ready_in_seconds: 0,
};

describe("time helpers", () => {
  it("formats HH:MM:SS and clamps negatives", () => {
    expect(formatClockHms(0)).toBe("00:00:00");
    expect(formatClockHms(3661)).toBe("01:01:01");
    expect(formatClockHms(-42)).toBe("00:00:00");
    expect(formatDurationCompact(0)).toBe("Ready");
    expect(formatDurationCompact(5400)).toBe("1h 30m");
  });

  it("formats timestamps in target IANA timeZone and falls back safely", () => {
    const ny = formatInTimeZone("2026-12-07T09:00:00+00:00", "America/New_York");
    expect(ny).toContain("4:00");
    const fallback = formatInTimeZone("2026-12-07T09:00:00+00:00", "Invalid/Zone");
    expect(fallback).toContain("UTC");
  });

  it("projects past static demo reset timestamps to next UTC time-of-day", () => {
    const pastReset = "2026-12-07T09:00:00+00:00";
    const nowMs = Date.parse("2026-12-10T08:00:00+00:00");
    const projected = projectDemoNextOccurrence(pastReset, nowMs);
    expect(projected).toBe(Date.parse("2026-12-10T09:00:00+00:00"));

    const countdown = computeServerResetCountdown({
      nextResetUtc: pastReset,
      localTz: "America/New_York",
      mode: "demo",
      nowMs,
    });
    expect(countdown.remainingSeconds).toBe(3600);
    expect(countdown.formattedHms).toBe("01:00:00");
  });

  it("computes live server reset countdown and projects a passed reset to the next day", () => {
    const nextReset = "2026-12-07T09:00:00+00:00";
    const nowMs = Date.parse("2026-12-07T08:30:00+00:00");
    const active = computeServerResetCountdown({
      nextResetUtc: nextReset,
      localTz: "UTC",
      mode: "live",
      nowMs,
    });
    expect(active.remainingSeconds).toBe(1800);
    expect(active.formattedHms).toBe("00:30:00");

    const passed = computeServerResetCountdown({
      nextResetUtc: nextReset,
      localTz: "UTC",
      mode: "live",
      nowMs: Date.parse("2026-12-07T10:00:00+00:00"),
    });
    // Resets are daily, so a stale snapshot counts down to the next real reset.
    expect(passed.remainingSeconds).toBe(23 * 3600);
    expect(passed.formattedHms).toBe("23:00:00");
  });

  it("computes live resin regeneration clamped at 0 elapsed and capped at max_resin", () => {
    const generatedAt = "2026-12-06T09:00:00+00:00";
    // Before generatedAt: elapsed clamped to 0
    const before = computeResinTracker({
      notes: SAMPLE_NOTES,
      generatedAt,
      localTz: "UTC",
      mode: "live",
      nowMs: Date.parse("2026-12-06T08:55:00+00:00"),
      sessionStartMs: 0,
    });
    expect(before?.currentResin).toBe(138);
    expect(before?.isFull).toBe(false);

    // After 16 minutes (960s = +2 resin)
    const after16m = computeResinTracker({
      notes: SAMPLE_NOTES,
      generatedAt,
      localTz: "UTC",
      mode: "live",
      nowMs: Date.parse("2026-12-06T09:16:00+00:00"),
      sessionStartMs: 0,
    });
    expect(after16m?.currentResin).toBe(140);
    expect(after16m?.remainingSeconds).toBe(29760 - 960);

    // Way past full -> capped at 200 and Full
    const capped = computeResinTracker({
      notes: SAMPLE_NOTES,
      generatedAt,
      localTz: "UTC",
      mode: "live",
      nowMs: Date.parse("2026-12-07T09:00:00+00:00"),
      sessionStartMs: 0,
    });
    expect(capped?.currentResin).toBe(200);
    expect(capped?.isFull).toBe(true);
    expect(capped?.formattedHms).toBe("Full");
  });

  it("anchors demo resin countdown to sessionStartMs so showcase ticks live", () => {
    const sessionStartMs = Date.parse("2026-12-20T12:00:00+00:00");
    const after5s = computeResinTracker({
      notes: SAMPLE_NOTES,
      generatedAt: "2026-12-06T09:00:00+00:00",
      localTz: "America/New_York",
      mode: "demo",
      nowMs: sessionStartMs + 5000,
      sessionStartMs,
    });
    expect(after5s?.isFull).toBe(false);
    expect(after5s?.remainingSeconds).toBe(29755);
    expect(after5s?.formattedHms).toBe("08:15:55");
  });

  it("returns null when notes is null", () => {
    expect(
      computeResinTracker({
        notes: null,
        generatedAt: "2026-12-06T09:00:00+00:00",
        localTz: "UTC",
        mode: "live",
        nowMs: Date.now(),
        sessionStartMs: Date.now(),
      }),
    ).toBeNull();
  });
});
