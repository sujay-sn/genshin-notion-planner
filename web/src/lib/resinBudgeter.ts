import type {
  MaterialReasonSnapshot,
  MaterialSnapshot,
  OverworldTaskSnapshot,
  ResinPlanSnapshot,
  ResinStepSnapshot,
} from "../types/snapshot.ts";
import { sanitizeHttpUrl } from "./elements.ts";
import { itemKeyOf } from "./materialKey.ts";

export const MAX_SLIDER_RESIN = 400;
export const MAX_INPUT_RESIN = 2000;
export const MAX_CONDENSED_ON_HAND = 5;
export const CONDENSED_RESIN_VALUE = 40;
export const FRAGILE_RESIN_AMOUNT = 60;

export interface BudgeterStepState {
  key: string;
  tier: number;
  category: string;
  source: string;
  region: string | null;
  resinPerRun: number;
  condensedEligible: boolean;
  materials: string[];
  shortByTotal: number | null;
  characters: string[];
  icon: string | null;
  notes: string;
  included: boolean;
  runs: number;
  defaultRuns: number;
}

export interface BudgeterStepAllocation extends BudgeterStepState {
  totalStepResin: number;
  condensedUsed: number;
  regularRuns: number;
  originalResinCost: number;
  craftableCondensedPairs: number;
  craftableSingleRuns: number;
}

export interface BudgeterOverworldTask {
  pageId: string | null;
  /** Stable key for ticks and collection times ("item:<id>" or "name:<name>"). */
  itemKey: string;
  name: string;
  type: string;
  source: string;
  region: string | null;
  shortBy: number | null;
  safeMapLink: string | null;
  safeIcon: string | null;
  characters: string[];
  /** Who it's for and what it levels up. Empty when the snapshot has none. */
  reasons: MaterialReasonSnapshot[];
  backAtUtc: string | null;
}

export interface ResinBudgeterState {
  availableResin: number;
  condensedOnHand: number;
  steps: BudgeterStepState[];
}

export interface ResinBudgeterSummary {
  availableOriginalResin: number;
  condensedOnHand: number;
  condensedCapacityResin: number;
  totalCapacityResin: number;
  allocatedTotalResin: number;
  originalResinRequired: number;
  originalResinRemaining: number;
  condensedUsed: number;
  condensedUnused: number;
  remainingTotalResin: number;
  isOverBudget: boolean;
  deficitOriginalResin: number;
  allocatedSteps: BudgeterStepAllocation[];
}

export function clampResinInput(value: number): number {
  if (!Number.isFinite(value)) return 0;
  return Math.min(Math.max(Math.round(value), 0), MAX_INPUT_RESIN);
}

export function clampCondensedInput(value: number): number {
  if (!Number.isFinite(value)) return 0;
  return Math.min(Math.max(Math.round(value), 0), MAX_CONDENSED_ON_HAND);
}

function stepFromSnapshot(step: ResinStepSnapshot): BudgeterStepState {
  return {
    key: step.key,
    tier: step.tier,
    category: step.category,
    source: step.source,
    region: step.region,
    resinPerRun: step.resin_per_run,
    condensedEligible: step.condensed_eligible,
    materials: [...step.materials],
    shortByTotal: step.short_by_total,
    characters: [...step.characters],
    icon: sanitizeHttpUrl(step.icon),
    notes: step.notes,
    included: step.runs > 0,
    runs: Math.max(0, step.runs),
    defaultRuns: Math.max(0, step.runs),
  };
}

export function createInitialBudgeterState(
  resinPlan: ResinPlanSnapshot,
): ResinBudgeterState {
  return {
    availableResin: clampResinInput(resinPlan.budget.total_available),
    condensedOnHand: 0,
    steps: resinPlan.steps.map(stepFromSnapshot),
  };
}

export function addFragileResin(
  state: ResinBudgeterState,
): ResinBudgeterState {
  return {
    ...state,
    availableResin: clampResinInput(state.availableResin + FRAGILE_RESIN_AMOUNT),
  };
}

export function toggleBudgeterStep(
  state: ResinBudgeterState,
  stepKey: string,
): ResinBudgeterState {
  return {
    ...state,
    steps: state.steps.map((step) => {
      if (step.key !== stepKey) return step;
      const nextIncluded = !step.included;
      return {
        ...step,
        included: nextIncluded,
        runs:
          nextIncluded && step.runs === 0
            ? Math.max(1, step.defaultRuns)
            : step.runs,
      };
    }),
  };
}

export function adjustBudgeterStepRuns(
  state: ResinBudgeterState,
  stepKey: string,
  delta: number,
): ResinBudgeterState {
  return {
    ...state,
    steps: state.steps.map((step) => {
      if (step.key !== stepKey) return step;
      const nextRuns = Math.max(0, Math.min(99, step.runs + delta));
      return {
        ...step,
        runs: nextRuns,
        included: nextRuns > 0 ? true : false,
      };
    }),
  };
}

export function computeBudgeterSummary(
  state: ResinBudgeterState,
): ResinBudgeterSummary {
  const availableOriginalResin = clampResinInput(state.availableResin);
  const condensedOnHand = clampCondensedInput(state.condensedOnHand);
  let remainingCondensed = condensedOnHand;

  let allocatedTotalResin = 0;
  let originalResinRequired = 0;
  let condensedUsed = 0;

  const allocatedSteps: BudgeterStepAllocation[] = state.steps.map((step) => {
    const activeRuns = step.included ? Math.max(0, step.runs) : 0;
    const totalStepResin = activeRuns * step.resinPerRun;

    // Condensed Resin (40 resin each) applies ONLY to condensed_eligible 20-resin domain steps.
    // Never applied to 40-resin world bosses or 30/60-resin weekly bosses.
    const canUseCondensed =
      step.included &&
      step.condensedEligible &&
      step.resinPerRun === 20 &&
      activeRuns >= 2;

    let stepCondensedUsed = 0;
    if (canUseCondensed && remainingCondensed > 0) {
      const maxPairs = Math.floor(activeRuns / 2);
      stepCondensedUsed = Math.min(remainingCondensed, maxPairs);
      remainingCondensed -= stepCondensedUsed;
    }

    const runsCoveredByCondensed = stepCondensedUsed * 2;
    const regularRuns = Math.max(0, activeRuns - runsCoveredByCondensed);
    const originalResinCost = regularRuns * step.resinPerRun;

    const craftableCondensedPairs =
      step.condensedEligible && step.resinPerRun === 20
        ? Math.floor(regularRuns / 2)
        : 0;
    const craftableSingleRuns =
      step.condensedEligible && step.resinPerRun === 20
        ? regularRuns % 2
        : regularRuns;

    allocatedTotalResin += totalStepResin;
    originalResinRequired += originalResinCost;
    condensedUsed += stepCondensedUsed;

    return {
      ...step,
      totalStepResin,
      condensedUsed: stepCondensedUsed,
      regularRuns,
      originalResinCost,
      craftableCondensedPairs,
      craftableSingleRuns,
    };
  });

  const condensedCapacityResin = condensedOnHand * CONDENSED_RESIN_VALUE;
  const totalCapacityResin = availableOriginalResin + condensedCapacityResin;
  const originalResinRemaining = availableOriginalResin - originalResinRequired;
  const condensedUnused = condensedOnHand - condensedUsed;
  const remainingTotalResin =
    originalResinRemaining + condensedUnused * CONDENSED_RESIN_VALUE;
  const isOverBudget = originalResinRemaining < 0;
  const deficitOriginalResin = Math.max(0, -originalResinRemaining);

  return {
    availableOriginalResin,
    condensedOnHand,
    condensedCapacityResin,
    totalCapacityResin,
    allocatedTotalResin,
    originalResinRequired,
    originalResinRemaining,
    condensedUsed,
    condensedUnused,
    remainingTotalResin,
    isOverBudget,
    deficitOriginalResin,
    allocatedSteps,
  };
}

export function buildOverworldTasks(
  overworldTasks: OverworldTaskSnapshot[],
  materials: MaterialSnapshot[],
): BudgeterOverworldTask[] {
  if (overworldTasks.length > 0) {
    return overworldTasks.map((task) => ({
      pageId: task.page_id,
      itemKey: itemKeyOf(task),
      name: task.name,
      type: task.type,
      source: task.source,
      region: task.region,
      shortBy: task.short_by,
      safeMapLink: sanitizeHttpUrl(task.map_link),
      safeIcon: sanitizeHttpUrl(task.icon),
      characters: [...task.characters],
      reasons: [...(task.reasons ?? [])],
      backAtUtc: task.back_at_utc,
    }));
  }

  return materials
    .filter(
      (mat) =>
        (mat.resin_cost === null || mat.resin_cost === 0) &&
        mat.short_by !== null &&
        mat.short_by > 0,
    )
    .map((mat) => ({
      pageId: mat.page_id,
      itemKey: itemKeyOf(mat),
      name: mat.name,
      type: mat.type,
      source: mat.source,
      region: mat.region,
      shortBy: mat.short_by,
      safeMapLink: sanitizeHttpUrl(mat.map_link),
      safeIcon: sanitizeHttpUrl(mat.icon),
      characters: [],
      reasons: [],
      backAtUtc: mat.back_at,
    }));
}
