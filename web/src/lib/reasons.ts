import type {
  MaterialPurposeSnapshot,
  MaterialReasonSnapshot,
} from "../types/snapshot.ts";

const PURPOSE_NAME: Record<MaterialPurposeSnapshot["kind"], string> = {
  level: "Level",
  normal: "Normal Attack",
  skill: "Skill",
  burst: "Burst",
  weapon: "Weapon",
};

const PURPOSE_ORDER: MaterialPurposeSnapshot["kind"][] = [
  "level",
  "normal",
  "skill",
  "burst",
  "weapon",
];

/** "Skill 4 → 8", "Level 80 → 90". */
export function purposeLabel(purpose: MaterialPurposeSnapshot): string {
  return `${PURPOSE_NAME[purpose.kind]} ${purpose.current} → ${purpose.target}`;
}

/** Labels in a fixed order (level, talents, weapon), so every list reads the same way. */
export function purposeLabels(purposes: readonly MaterialPurposeSnapshot[] | undefined): string[] {
  return [...(purposes ?? [])]
    .sort((a, b) => PURPOSE_ORDER.indexOf(a.kind) - PURPOSE_ORDER.indexOf(b.kind))
    .map(purposeLabel);
}

/** "For Sucrose: Skill 4 → 8, Burst 4 → 8", without the team. */
export function reasonText(reason: MaterialReasonSnapshot): string {
  const labels = purposeLabels(reason.purposes);
  return labels.length > 0 ? `For ${reason.name}: ${labels.join(", ")}` : `For ${reason.name}`;
}

/** One character's labels from a run's or pickup's reasons, matched by name. */
export function purposesFor(
  reasons: readonly MaterialReasonSnapshot[] | undefined,
  name: string,
): string[] {
  const wanted = name.trim().toLowerCase();
  const reason = (reasons ?? []).find((r) => r.name.trim().toLowerCase() === wanted);
  return reason ? purposeLabels(reason.purposes) : [];
}

/** Reasons with something to say, in the order given. */
export function visibleReasons(
  reasons: readonly MaterialReasonSnapshot[] | undefined,
): MaterialReasonSnapshot[] {
  return (reasons ?? []).filter((r) => r.name.trim() !== "");
}
