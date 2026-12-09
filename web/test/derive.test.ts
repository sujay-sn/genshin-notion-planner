import { describe, expect, it } from "vitest";
import demoSnapshot from "../src/data/demo-snapshot.json";
import {
  addServerDays,
  buildCharacterIndex,
  buildDailyChips,
  buildingTeams,
  canFieldTeam,
  characterPlan,
  remainingWork,
  teamOf,
  teamPlan,
  groupPickups,
  joinNames,
  sharedWithActive,
  unfilledKeySlots,
  stepAvailability,
  withMatchedSet,
  characterArt,
  characterKey,
  describeCheck,
  farmableToday,
  focusCharacter,
  liveServerDay,
  parseBuildCheck,
  resetsSince,
  serverWeekday,
  serverWeekdayName,
  slugify,
  sortTeamsForDisplay,
  splitTeamNotes,
  teamBottleneck,
  teamMembers,
  todayTaskKeys,
  respawnAt,
} from "../src/lib/derive.ts";
import { isValidMaterialKey, itemKeyOf, materialKey } from "../src/lib/materialKey.ts";
import type { CharacterEntrySnapshot, SnapshotV1 } from "../src/types/snapshot.ts";

const DEMO = demoSnapshot as SnapshotV1;

describe("build checklist parsing", () => {
  it("splits the engine string into done, todo and measured items", () => {
    const items = parseBuildCheck("Set OK · Fix Goblet · ER 117%/105% · CRIT Rate 57.5/60");
    expect(items).toEqual([
      { label: "Set", ok: true },
      { label: "Fix Goblet", ok: false },
      { label: "ER", ok: true, current: 117, target: 105, unit: "%" },
      { label: "CRIT Rate", ok: false, current: 57.5, target: 60, unit: "" },
    ]);
  });

  it("treats an unknown current value as not done and ignores empty parts", () => {
    expect(parseBuildCheck("EM ?/850 · — · ")).toEqual([
      { label: "EM", ok: false, current: undefined, target: 850, unit: "" },
    ]);
    expect(parseBuildCheck(null)).toEqual([]);
  });

  it("describes items in plain words", () => {
    const [set, fix, er, crit] = parseBuildCheck(
      "Set OK · Fix Goblet · ER 117%/105% · CRIT Rate 57.5/60",
    );
    expect(describeCheck(set)).toBe("Set is done");
    expect(describeCheck(fix)).toBe("Swap Goblet");
    expect(describeCheck(er)).toBe("Energy Recharge 117% of 105%");
    expect(describeCheck(crit)).toBe("CRIT Rate 57.5 of 60");
    expect(describeCheck({ label: "Need 4pc Golden Troupe", ok: false })).toBe("Get 4pc Golden Troupe");
    expect(describeCheck({ label: "No artifacts", ok: false })).toBe("Equip artifacts");
    expect(describeCheck({ label: "Main stats", ok: true })).toBe("Main stats are done");
  });

  it("names the meta set a passed set check matched", () => {
    const items = parseBuildCheck("Set OK · Main stats OK");
    const alt = withMatchedSet(items, "4pc Gladiator's Finale", "4pc Fragment of Harmonic Whimsy");
    expect(describeCheck(alt[0])).toBe(
      "Set is done with 4pc Gladiator's Finale, a meta alternative",
    );
    expect(alt[1].detail).toBeUndefined();

    const bis = withMatchedSet(items, "4pc Noblesse Oblige", "4pc Noblesse Oblige");
    expect(describeCheck(bis[0])).toBe("Set is done with 4pc Noblesse Oblige");

    // Older snapshots carry no matched_set: the check reads as before.
    expect(describeCheck(withMatchedSet(items, undefined, "4pc Noblesse Oblige")[0])).toBe(
      "Set is done",
    );
  });
});

describe("plans that outlive their day", () => {
  const justice = DEMO.resin_plan.steps.find((s) => s.category === "talent_book")!;
  const boss = DEMO.resin_plan.steps.find((s) => s.category === "boss")!;

  it("closes a day-locked domain on its off days and says when it reopens", () => {
    // Justice books: Tue/Fri/Sun. 2026-12-07 is a Monday.
    expect(stepAvailability(justice, DEMO.materials, "2026-12-07")).toEqual({
      open: false,
      nextOpen: "Tuesday",
    });
    expect(stepAvailability(justice, DEMO.materials, "2026-12-08").open).toBe(true);
    expect(stepAvailability(boss, DEMO.materials, "2026-12-07").open).toBe(true);
  });

  it("projects daily notes past a reset", () => {
    const notes = DEMO.notes!;
    const fresh = buildDailyChips({ ...notes, transformer_ready_in_seconds: 7200 });
    expect(fresh.map((c) => c.text)).toEqual([
      "Commissions done",
      "Collect 2 expeditions",
      "Transformer in 2h 0m",
    ]);

    const later = buildDailyChips(
      { ...notes, transformer_ready_in_seconds: 7200 },
      { resetsSince: 1, elapsedSeconds: 7300 },
    );
    expect(later.map((c) => c.text)).toEqual([
      "Commissions 0 of 4",
      "Collect your expeditions",
      "Transformer is ready",
    ]);
    expect(buildDailyChips(null)).toEqual([]);
  });
});

describe("free pickups", () => {
  const task = (name: string, type: string, characters: string[], shortBy: number) => ({
    pageId: name,
    name,
    type,
    source: "",
    region: null,
    shortBy,
    safeMapLink: type === "Local specialty" ? "https://example.invalid/route" : null,
    safeIcon: null,
    characters,
    backAtUtc: null,
  });

  it("separates map pickups from enemy drops and puts the most-needed first", () => {
    const groups = groupPickups([
      task("Chaos Core", "Common enemy drop", ["A"], 37),
      task("Small Lamp Grass", "Local specialty", ["A"], 30),
      task("Golden Raven Insignia", "Common enemy drop", ["A", "B", "C"], 54),
      task("Energy Nectar", "Common enemy drop", ["A", "B"], 43),
    ]);
    expect(groups.map((g) => g.key)).toEqual(["gather", "drops"]);
    expect(groups[0].tasks.map((t) => t.name)).toEqual(["Small Lamp Grass"]);
    expect(groups[1].tasks.map((t) => t.name)).toEqual([
      "Golden Raven Insignia",
      "Energy Nectar",
      "Chaos Core",
    ]);
    expect(groupPickups([])).toEqual([]);
  });
});

describe("material keys", () => {
  it("match gplanner's material_key, case for case", () => {
    // Same inputs and outputs as tests/test_snapshot.py::test_material_key_prefers_item_id_and_cleans_names.
    expect(materialKey(101217, "Kalpalata Lotus")).toBe("item:101217");
    expect(materialKey(null, "  Small   Lamp Grass ")).toBe("name:small lamp grass");
    expect(materialKey(0, "Windwheel\tAster")).toBe("name:windwheel aster");
    expect(materialKey(null, "Bad\u0000Name")).toBe("name:badname");
    expect(materialKey(null, "   ")).toBe("name:unknown");
    expect(materialKey(null, "x".repeat(300))).toBe(`name:${"x".repeat(128)}`);
  });

  it("validates keys the same way the Worker does, every time", () => {
    for (let i = 0; i < 3; i++) {
      expect(isValidMaterialKey("item:104331")).toBe(true);
      expect(isValidMaterialKey("name:small lamp grass")).toBe(true);
      expect(isValidMaterialKey("name:Small Lamp Grass")).toBe(false);
      expect(isValidMaterialKey("name:bad\u0007bell")).toBe(false);
      expect(isValidMaterialKey("item:0")).toBe(false);
    }
    expect(itemKeyOf({ item_id: 7, name: "Seven" })).toBe("item:7");
    expect(itemKeyOf({ item_key: "name:given", item_id: 7, name: "Seven" })).toBe("name:given");
    expect(itemKeyOf({ item_key: "garbage", item_id: null, name: "Seven" })).toBe("name:seven");
  });
});

describe("server days", () => {
  it("names weekdays and shifts days across month ends", () => {
    expect(serverWeekday("2026-12-08")).toBe("Tue");
    expect(serverWeekdayName("2026-12-09")).toBe("Wednesday");
    expect(serverWeekdayName("not-a-day")).toBe("Today");
    expect(addServerDays("2026-12-31", 1)).toBe("2027-01-01");
    expect(addServerDays("2026-03-01", -1)).toBe("2026-02-28");
  });

  it("counts resets since a snapshot and works out the live day", () => {
    const reset = "2026-12-08T20:00:00+00:00";
    const before = Date.parse("2026-12-08T19:59:00Z");
    const justAfter = Date.parse("2026-12-09T03:00:00Z");
    const twoDaysOn = Date.parse("2026-12-10T21:00:00Z");
    expect(resetsSince(reset, before)).toBe(0);
    expect(resetsSince(reset, justAfter)).toBe(1);
    expect(resetsSince(reset, twoDaysOn)).toBe(3);
    expect(resetsSince("garbage", justAfter)).toBe(0);
    expect(liveServerDay("2026-12-08", reset, before)).toBe("2026-12-08");
    expect(liveServerDay("2026-12-08", reset, justAfter)).toBe("2026-12-09");
  });

  it("lists only short materials whose domain is open that day", () => {
    const sunday = farmableToday(DEMO.materials, "2026-12-06").map((m) => m.name);
    expect(sunday).toContain("Philosophies of Justice");
    expect(sunday).toContain("Chalice of the Sacred Dew");
    const saturday = farmableToday(DEMO.materials, "2026-12-05").map((m) => m.name);
    expect(saturday).not.toContain("Philosophies of Justice");
    expect(farmableToday(DEMO.materials, "bad")).toEqual([]);
  });
});

describe("characters", () => {
  it("keys characters by HoYo id, falling back to a name slug", () => {
    const furina = DEMO.characters.find((c) => c.name === "Furina")!;
    expect(characterKey(furina)).toBe("10000089");
    expect(characterKey({ ...furina, hoyo_id: null })).toBe("furina");
    expect(slugify("  Kaedehara Kazuha! ")).toBe("kaedehara-kazuha");
  });

  it("focuses on the highest-priority build", () => {
    expect(focusCharacter(DEMO.characters)?.name).toBe("Furina");
    const noneBuilding = DEMO.characters.map((c) => ({ ...c, building: false }));
    expect(focusCharacter(noneBuilding)?.name).toBe(DEMO.characters[0].name);
    expect(focusCharacter([])).toBeNull();
  });

  it("drops art URLs that aren't http(s)", () => {
    const base = DEMO.characters[0];
    const evil: CharacterEntrySnapshot = {
      ...base,
      cover: "javascript:alert(1)",
      icon: "data:text/html,boom",
      roster: base.roster ? { ...base.roster, display_image: "https://example.com/cut.png" } : null,
    };
    const art = characterArt(evil);
    expect(art.backdrop).toBeNull();
    expect(art.cutout).toBe(base.roster ? "https://example.com/cut.png" : null);
    expect(characterArt(null)).toEqual({ cutout: null, backdrop: null, avatar: null });
  });
});

describe("tasks and teams", () => {
  it("builds one tick key per resin run and pickup", () => {
    const keys = todayTaskKeys(DEMO);
    expect(keys).toHaveLength(DEMO.resin_plan.steps.length + DEMO.resin_plan.overworld_tasks.length);
    expect(keys[0]).toBe(`run:${DEMO.resin_plan.steps[0].key}`);
    expect(keys).toContain("pickup:item:101238");
  });

  it("works out respawn times from the snapshot and the app's own record", () => {
    const now = Date.parse("2026-12-08T00:00:00Z");
    // Snapshot timer still running, nothing collected in the app.
    expect(respawnAt("2026-12-08T06:00:00Z", null, 48, now)).toBe("2026-12-08T06:00:00.000Z");
    // Collected in the app after the snapshot: the later time wins.
    expect(respawnAt("2026-12-08T06:00:00Z", "2026-12-07T12:00:00Z", 48, now)).toBe(
      "2026-12-09T12:00:00.000Z",
    );
    // Both in the past means it's back.
    expect(respawnAt("2026-12-07T06:00:00Z", "2026-12-05T00:00:00Z", 48, now)).toBeNull();
    // No respawn hours: the app's record can't say anything on its own.
    expect(respawnAt(null, "2026-12-07T23:00:00Z", null, now)).toBeNull();
    expect(respawnAt("not a date", "also not", 48, now)).toBeNull();
  });

  it("puts active teams first, then readiness", () => {
    const names = sortTeamsForDisplay(DEMO.teams).map((t) => t.name);
    expect(names).toEqual(["Furina Double Hydro National", "Nahida Aggravate", "Imaginarium Mono Pyro"]);
  });

  it("resolves team members and finds the slowest build", () => {
    const index = buildCharacterIndex(DEMO.characters);
    const team = DEMO.teams.find((t) => t.name === "Furina Double Hydro National")!;
    const members = teamMembers(team, index);
    expect(members.map((m) => m.name)).toEqual(["Furina", "Xiangling", "Bennett", "Xilonen"]);
    expect(members[0].character?.name).toBe("Furina");
    // Xiangling is on the team but not in the demo roster, so she stays unresolved.
    expect(members[1].character).toBeNull();
    const bottleneck = teamBottleneck(members);
    if (bottleneck) expect(members).toContain(bottleneck);
  });

  it("knows which teams the roster can field and sorts the rest last", () => {
    const monoPyro = DEMO.teams.find((t) => t.name === "Imaginarium Mono Pyro")!;
    expect(canFieldTeam(monoPyro)).toBe(false);
    expect(unfilledKeySlots(monoPyro).map((s) => s.requested_character)).toEqual(["Lyney"]);
    expect(canFieldTeam(DEMO.teams[0])).toBe(true);

    // A benched team you can't field goes below a less ready one you can.
    const readyButUnfieldable = { ...monoPyro, readiness_pct: 99 };
    const fieldable = { ...DEMO.teams[1], key: "bench-fieldable", active: false, readiness_pct: 10 };
    const names = sortTeamsForDisplay([readyButUnfieldable, fieldable]).map((t) => t.key);
    expect(names).toEqual(["bench-fieldable", monoPyro.key]);
  });

  it("says which active team already uses a benched team's characters", () => {
    const nahida = DEMO.teams.find((t) => t.name === "Nahida Aggravate")!;
    const benched = { ...nahida, key: "nahida-bench", active: false };
    const shared = sharedWithActive(benched, DEMO.teams);
    expect(shared?.team.name).toBe("Nahida Aggravate");
    expect(shared?.names).toEqual(["Nahida", "Fischl", "Kaedehara Kazuha", "Zhongli"]);
    expect(sharedWithActive(DEMO.teams[0], DEMO.teams)).toBeNull();

    // With two active teams to choose from, it names the one sharing the most characters.
    const furina = DEMO.teams.find((t) => t.name === "Furina Double Hydro National")!;
    const mixed = {
      ...nahida,
      key: "mixed",
      active: false,
      slots: [furina.slots[0], furina.slots[2], nahida.slots[0]],
    };
    expect(sharedWithActive(mixed, DEMO.teams)?.team.name).toBe("Furina Double Hydro National");
    expect(joinNames(["Bennett"])).toBe("Bennett");
    expect(joinNames(["Bennett", "Kazuha"])).toBe("Bennett and Kazuha");
    expect(joinNames(["Bennett", "Kazuha", "Yelan"])).toBe("Bennett, Kazuha and Yelan");
  });

  it("splits constellation and substitute hints out of team notes", () => {
    expect(splitTeamNotes("Fast clears. · Key C2 Furina (C1) · Sub: Candace for Xingqiu")).toEqual({
      summary: "Fast clears.",
      hints: ["Key C2 Furina (C1)", "Sub: Candace for Xingqiu"],
    });
  });
});

describe("team build plans", () => {
  const furinaTeam = () => DEMO.teams.find((t) => t.name === "Furina Double Hydro National")!;
  const nahidaTeam = () => DEMO.teams.find((t) => t.name === "Nahida Aggravate")!;

  function withWork(char: CharacterEntrySnapshot): CharacterEntrySnapshot {
    return {
      ...char,
      build_check: "Set OK · Fix Goblet · ER 104%/160%",
      roster: char.roster
        ? {
            ...char.roster,
            level: 80,
            talents: { normal: 1, skill: 4, burst: 6 },
            weapon: { ...char.roster.weapon, level: 20 },
          }
        : null,
      recommendation: char.recommendation
        ? {
            ...char.recommendation,
            target_level: 90,
            target_talents: { normal: 1, skill: 8, burst: 8 },
            weapon_level_ready: false,
          }
        : null,
    };
  }

  it("splits what's left into levels and artifacts", () => {
    const furina = withWork(DEMO.characters.find((c) => c.name === "Furina")!);
    const plan = characterPlan(furina);
    expect(plan.guaranteed).toEqual(["Level 80 → 90", "Skill 4 → 8", "Burst 6 → 8", "Weapon 20 → 90"]);
    expect(plan.artifacts).toEqual(["Swap Goblet"]);
    // Stat targets are "perfect later": listed, but not counted as left.
    expect(plan.later).toEqual(["Energy Recharge 104% of 160%"]);
    expect(plan.left).toBe(5);
    // Passed checks never count as work.
    expect(remainingWork(furina).filter((w) => w.ok).map((w) => w.label)).toEqual(["Set"]);
  });

  it("lists the team's work member by member, with nothing for a missing member", () => {
    const chars = DEMO.characters.map((c) => (c.name === "Furina" ? withWork(c) : c));
    const plan = teamPlan(furinaTeam(), buildCharacterIndex(chars));
    expect(plan.members.map((m) => m.member.name)).toEqual(["Furina", "Xiangling", "Bennett", "Xilonen"]);
    const xiangling = plan.members[1];
    expect(xiangling.member.character).toBeNull();
    expect(xiangling.plan.left).toBe(0);
    expect(plan.left).toBe(plan.members.reduce((sum, m) => sum + m.plan.left, 0));
    expect(plan.left).toBeGreaterThanOrEqual(5);
  });

  it("puts the team holding the top build first", () => {
    expect(buildingTeams(DEMO.teams, DEMO.characters).map((t) => t.name)).toEqual([
      "Furina Double Hydro National",
      "Nahida Aggravate",
    ]);
    // Make Fischl (Nahida's team) the top build: that team leads.
    const swapped = DEMO.characters.map((c) =>
      c.name === "Fischl" ? { ...c, priority: 0 } : c,
    );
    expect(buildingTeams(DEMO.teams, swapped).map((t) => t.name)).toEqual([
      "Nahida Aggravate",
      "Furina Double Hydro National",
    ]);
    // Benched teams never show up.
    expect(buildingTeams(DEMO.teams, swapped)).not.toContainEqual(
      DEMO.teams.find((t) => !t.active),
    );
  });

  it("finds a character's team", () => {
    const fischl = DEMO.characters.find((c) => c.name === "Fischl")!;
    expect(teamOf(fischl, [furinaTeam(), nahidaTeam()])?.name).toBe("Nahida Aggravate");
    expect(teamOf(fischl, [furinaTeam()])).toBeNull();
    expect(teamOf(null, DEMO.teams)).toBeNull();
  });
});
