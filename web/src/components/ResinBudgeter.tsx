import { useEffect, useId, useMemo, useState } from "react";
import type { MaterialSnapshot, ResinPlanSnapshot } from "../types/snapshot.ts";
import {
  addFragileResin,
  adjustBudgeterStepRuns,
  buildOverworldTasks,
  clampCondensedInput,
  clampResinInput,
  computeBudgeterSummary,
  createInitialBudgeterState,
  MAX_CONDENSED_ON_HAND,
  MAX_INPUT_RESIN,
  MAX_SLIDER_RESIN,
  toggleBudgeterStep,
  type ResinBudgeterState,
} from "../lib/resinBudgeter.ts";
import { sanitizeHttpUrl } from "../lib/elements.ts";
import { formatInTimeZone } from "../lib/time.ts";

function StepOrTaskIcon({ src }: { src: string | null }) {
  const [broken, setBroken] = useState(false);
  const safeUrl = sanitizeHttpUrl(src);
  if (!safeUrl || broken) {
    return null;
  }
  return (
    <div className="avatar-frame is-small" aria-hidden="true">
      <img
        src={safeUrl}
        alt=""
        className="avatar-img"
        loading="lazy"
        referrerPolicy="no-referrer"
        onError={() => setBroken(true)}
      />
    </div>
  );
}

export interface ResinBudgeterProps {
  resinPlan: ResinPlanSnapshot;
  materials: MaterialSnapshot[];
  localTz: string;
}

export function ResinBudgeter({
  resinPlan,
  materials,
  localTz,
}: ResinBudgeterProps) {
  const [state, setState] = useState<ResinBudgeterState>(() =>
    createInitialBudgeterState(resinPlan),
  );

  useEffect(() => {
    setState(createInitialBudgeterState(resinPlan));
  }, [resinPlan]);

  const summary = useMemo(() => computeBudgeterSummary(state), [state]);
  const overworldTasks = useMemo(
    () => buildOverworldTasks(resinPlan.overworld_tasks, materials),
    [resinPlan.overworld_tasks, materials],
  );

  const sliderId = useId();
  const numberId = useId();
  const condensedId = useId();

  return (
    <section className="panel" aria-labelledby="budgeter-heading">
      <div className="panel-header">
        <h2 id="budgeter-heading">Interactive Resin Budgeter</h2>
        <button
          type="button"
          className="btn"
          onClick={() => setState(createInitialBudgeterState(resinPlan))}
        >
          Reset
        </button>
      </div>

      <div className="budget-controls">
        <div className="control-group">
          <label htmlFor={sliderId}>Available Original Resin</label>
          <div className="control-row">
            <input
              id={sliderId}
              type="range"
              min={0}
              max={MAX_SLIDER_RESIN}
              step={10}
              value={Math.min(state.availableResin, MAX_SLIDER_RESIN)}
              onChange={(e) =>
                setState((prev) => ({
                  ...prev,
                  availableResin: clampResinInput(Number(e.target.value)),
                }))
              }
            />
            <label htmlFor={numberId} className="visually-hidden">
              Available Original Resin numeric input
            </label>
            <input
              id={numberId}
              type="number"
              className="input-field input-number"
              min={0}
              max={MAX_INPUT_RESIN}
              value={state.availableResin}
              onChange={(e) =>
                setState((prev) => ({
                  ...prev,
                  availableResin: clampResinInput(Number(e.target.value)),
                }))
              }
            />
            <button
              type="button"
              className="btn"
              onClick={() => setState((prev) => addFragileResin(prev))}
            >
              +60 Fragile
            </button>
          </div>
        </div>

        <div className="control-group">
          <label htmlFor={condensedId}>
            Condensed Resin on Hand (0–{MAX_CONDENSED_ON_HAND}, 40 resin each)
          </label>
          <div className="control-row">
            <input
              id={condensedId}
              type="number"
              className="input-field input-number"
              min={0}
              max={MAX_CONDENSED_ON_HAND}
              value={state.condensedOnHand}
              onChange={(e) =>
                setState((prev) => ({
                  ...prev,
                  condensedOnHand: clampCondensedInput(Number(e.target.value)),
                }))
              }
            />
            <span className="hint-text">
              Applies only to eligible 20-resin domains.
            </span>
          </div>
        </div>
      </div>

      <div className="budget-summary-grid">
        <div className="stat-card">
          <h3>Total Capacity</h3>
          <div className="stat-big" data-testid="budget-total-capacity">
            {summary.totalCapacityResin}
          </div>
          <div className="stat-sub">
            {summary.availableOriginalResin} Original +{" "}
            {summary.condensedCapacityResin} Condensed
          </div>
        </div>

        <div className="stat-card">
          <h3>Allocated Resin</h3>
          <div className="stat-big" data-testid="budget-allocated">
            {summary.allocatedTotalResin}
          </div>
          <div className="stat-sub">
            {summary.originalResinRequired} Original · {summary.condensedUsed}{" "}
            Condensed used
          </div>
        </div>

        <div className="stat-card">
          <h3>Original Remaining</h3>
          <div className="stat-big" data-testid="budget-remaining">
            {summary.originalResinRemaining}
          </div>
          <div className="stat-sub">
            {summary.isOverBudget
              ? `⚠ Deficit: ${summary.deficitOriginalResin} Original Resin`
              : `✓ Within budget (${summary.condensedUnused} Condensed unused)`}
          </div>
        </div>
      </div>

      {summary.isOverBudget ? (
        <div className="banner banner-danger" role="alert">
          <strong>
            ⚠ Over Original Resin budget by {summary.deficitOriginalResin}{" "}
            resin.
          </strong>
          {summary.condensedUnused > 0 ? (
            <span>
              Note: {summary.condensedUnused} Condensed Resin cannot be spent on
              40-resin world bosses or weekly bosses.
            </span>
          ) : null}
        </div>
      ) : null}

      {resinPlan.notes.length > 0 ? (
        <ul className="hint-text">
          {resinPlan.notes.map((note, idx) => (
            <li key={`${idx}-${note}`}>{note}</li>
          ))}
        </ul>
      ) : null}

      {resinPlan.deferred_weekly_bosses.length > 0 ? (
        <div className="banner banner-warn" role="status">
          <strong>Deferred Weekly Bosses</strong>
          <p className="hint-text">
            {resinPlan.deferred_weekly_bosses.join(", ")}
          </p>
        </div>
      ) : null}

      <div>
        <h3>Planned Resin Steps</h3>
        {summary.allocatedSteps.length === 0 ? (
          <p className="hint-text">No resin steps in this snapshot.</p>
        ) : (
          <ul className="step-list">
            {summary.allocatedSteps.map((step) => (
              <li
                key={step.key}
                className={`step-row ${step.included ? "" : "is-excluded"}`}
              >
                <div className="step-info">
                  <input
                    type="checkbox"
                    aria-label={`Include ${step.key}`}
                    checked={step.included}
                    onChange={() =>
                      setState((prev) => toggleBudgeterStep(prev, step.key))
                    }
                  />
                  <StepOrTaskIcon key={step.icon ?? ""} src={step.icon} />
                  <div>
                    <strong>{step.key}</strong>
                    <div className="pill-row">
                      <span className="pill">Tier {step.tier}</span>
                      <span className="pill">{step.category}</span>
                      <span className="pill">{step.resinPerRun}/run</span>
                      {step.condensedEligible ? (
                        <span className="pill pill-ok">Condensed OK</span>
                      ) : (
                        <span className="pill">Original only</span>
                      )}
                      {step.shortByTotal !== null ? (
                        <span className="pill pill-warn">
                          Short by {step.shortByTotal}
                        </span>
                      ) : null}
                    </div>
                    <div className="hint-text">
                      {step.source}
                      {step.region ? ` (${step.region})` : ""}
                      {step.characters.length > 0
                        ? ` · For ${step.characters.join(", ")}`
                        : ""}
                    </div>
                    {step.materials.length > 0 ? (
                      <div className="hint-text">
                        Drops: {step.materials.join(", ")}
                      </div>
                    ) : null}
                    {step.notes ? (
                      <div className="hint-text">{step.notes}</div>
                    ) : null}
                    <div className="hint-text">
                      {step.condensedEligible && step.resinPerRun === 20
                        ? `${step.condensedUsed} Condensed applied, ${step.regularRuns} regular runs (${step.craftableCondensedPairs} craftable pairs + ${step.craftableSingleRuns} single)`
                        : `${step.regularRuns} regular runs`}
                      {" · "}
                      <strong>{step.totalStepResin} resin</strong>
                    </div>
                  </div>
                </div>

                <div className="step-actions">
                  <div className="stepper">
                    <button
                      type="button"
                      className="btn"
                      aria-label={`Decrease runs for ${step.key}`}
                      disabled={step.runs <= 0}
                      onClick={() =>
                        setState((prev) =>
                          adjustBudgeterStepRuns(prev, step.key, -1),
                        )
                      }
                    >
                      −
                    </button>
                    <span className="stepper-count">{step.runs}</span>
                    <button
                      type="button"
                      className="btn"
                      aria-label={`Increase runs for ${step.key}`}
                      onClick={() =>
                        setState((prev) =>
                          adjustBudgeterStepRuns(prev, step.key, 1),
                        )
                      }
                    >
                      +
                    </button>
                  </div>
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>

      <div>
        <h3>0-Resin Overworld Tasks</h3>
        {overworldTasks.length === 0 ? (
          <p className="hint-text">No overworld tasks pending.</p>
        ) : (
          <ul className="step-list">
            {overworldTasks.map((task) => (
              <li key={task.pageId || task.name} className="step-row">
                <div className="step-info">
                  <StepOrTaskIcon
                    key={task.safeIcon ?? ""}
                    src={task.safeIcon}
                  />
                  <div>
                    <strong>{task.name}</strong>
                    <div className="pill-row">
                      <span className="pill">{task.type}</span>
                      {task.shortBy !== null ? (
                        <span className="pill pill-warn">
                          Short by {task.shortBy}
                        </span>
                      ) : null}
                      <span className="pill">
                        {task.backAtUtc
                          ? `Respawns ${formatInTimeZone(task.backAtUtc, localTz)}`
                          : "Available now"}
                      </span>
                    </div>
                    <div className="hint-text">
                      {task.source}
                      {task.region ? ` · ${task.region}` : ""}
                      {task.characters.length > 0
                        ? ` · For ${task.characters.join(", ")}`
                        : ""}
                    </div>
                  </div>
                </div>

                {task.safeMapLink ? (
                  <a
                    href={task.safeMapLink}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="external-link"
                  >
                    Teyvat Map ({task.name})
                  </a>
                ) : null}
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
