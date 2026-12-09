import { describe, expect, it } from "vitest";
import {
  purposeLabel,
  purposeLabels,
  purposesFor,
  reasonText,
  visibleReasons,
} from "../src/lib/reasons.ts";
import type { MaterialReasonSnapshot } from "../src/types/snapshot.ts";

const sucrose: MaterialReasonSnapshot = {
  name: "Sucrose",
  hoyo_id: 10000043,
  team: "Taser",
  quantity: 9,
  purposes: [
    { kind: "burst", current: 4, target: 8, quantity: 3 },
    { kind: "skill", current: 4, target: 8, quantity: 6 },
  ],
};

describe("material reasons", () => {
  it("labels each step a material pays for", () => {
    expect(purposeLabel({ kind: "level", current: 80, target: 90, quantity: 1 })).toBe("Level 80 → 90");
    expect(purposeLabel({ kind: "normal", current: 1, target: 9, quantity: 1 })).toBe(
      "Normal Attack 1 → 9",
    );
    expect(purposeLabel({ kind: "weapon", current: 70, target: 90, quantity: 1 })).toBe(
      "Weapon 70 → 90",
    );
  });

  it("orders labels level, talents, then weapon", () => {
    expect(
      purposeLabels([
        { kind: "weapon", current: 1, target: 90, quantity: 1 },
        { kind: "burst", current: 6, target: 8, quantity: 1 },
        { kind: "level", current: 80, target: 90, quantity: 1 },
      ]),
    ).toEqual(["Level 80 → 90", "Burst 6 → 8", "Weapon 1 → 90"]);
    expect(purposeLabels(undefined)).toEqual([]);
  });

  it("says who a run is for", () => {
    expect(reasonText(sucrose)).toBe("For Sucrose: Skill 4 → 8, Burst 4 → 8");
    expect(reasonText({ ...sucrose, purposes: [] })).toBe("For Sucrose");
  });

  it("finds one character's labels by name", () => {
    expect(purposesFor([sucrose], " sucrose ")).toEqual(["Skill 4 → 8", "Burst 4 → 8"]);
    expect(purposesFor([sucrose], "Bennett")).toEqual([]);
    expect(purposesFor(undefined, "Sucrose")).toEqual([]);
  });

  it("drops reasons with no name", () => {
    expect(visibleReasons([sucrose, { ...sucrose, name: "  " }])).toEqual([sucrose]);
    expect(visibleReasons(undefined)).toEqual([]);
  });
});
