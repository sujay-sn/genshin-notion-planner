import { useMemo } from "react";
import { Link } from "react-router";
import type {
  DailyNotesSnapshot,
  ResinStepSnapshot,
  SnapshotV1,
} from "../types/snapshot.ts";
import { usePlanner, useNow } from "../app/PlannerData.tsx";
import { useScene } from "../app/Shell.tsx";
import { AvatarStack, elementVar, Img } from "../components/Art.tsx";
import { Icon } from "../components/Icon.tsx";
import { LiquidGlass } from "../components/LiquidGlass.tsx";
import {
  characterArt,
  characterKey,
  farmableToday,
  focusCharacter,
  liveServerDay,
  longServerDate,
  resetsSince,
  pickupTaskKey,
  runTaskKey,
  serverWeekdayName,
  todayTaskKeys,
} from "../lib/derive.ts";
import { charArtStyle, claimCharArt } from "../lib/transitions.ts";
import { buildOverworldTasks, type BudgeterOverworldTask } from "../lib/resinBudgeter.ts";
import {
  computeResinTracker,
  computeServerResetCountdown,
  formatDurationCompact,
  formatInTimeZone,
} from "../lib/time.ts";

const CATEGORY_LABEL: Record<string, string> = {
  talent_book: "Talent domain",
  weapon: "Weapon domain",
  weapon_material: "Weapon domain",
  artifact: "Artifact domain",
  boss: "World boss",
  world_boss: "World boss",
  weekly_boss: "Weekly boss",
  ley_line: "Ley line",
};

function categoryLabel(category: string): string {
  return CATEGORY_LABEL[category] ?? category.replace(/_/g, " ");
}

/* ---------- hero ---------- */

function ResinMeter({ current, max, urgent }: { current: number; max: number; urgent: boolean }) {
  const pct = Math.max(0, Math.min(100, (current / Math.max(1, max)) * 100));
  return (
    <div
      className={`resin-meter${urgent ? " is-urgent" : ""}`}
      role="meter"
      aria-valuemin={0}
      aria-valuemax={max}
      aria-valuenow={current}
      aria-label="Original resin"
    >
      <div className="resin-meter-fill" style={{ inlineSize: `${pct}%` }}>
        <span className="resin-meter-surface" />
      </div>
    </div>
  );
}

function resinMessage(
  isFull: boolean,
  fullIn: string,
  snapshot: SnapshotV1,
): { text: string; urgent: boolean } {
  const budget = snapshot.resin_plan.budget;
  if (isFull) {
    return {
      text: "Your resin is capped. Every minute it sits here, regen is wasted.",
      urgent: true,
    };
  }
  if (budget.capped_before_reset) {
    return { text: `Full in ${fullIn}, before the next reset. Spend some before then.`, urgent: false };
  }
  return { text: `Full in ${fullIn}.`, urgent: false };
}

interface DailyChip {
  key: string;
  text: string;
  attention: boolean;
}

function dailyChips(notes: DailyNotesSnapshot | null): DailyChip[] {
  if (!notes) return [];
  const chips: DailyChip[] = [];
  const commissionsDone =
    notes.completed_commissions >= notes.max_commissions && notes.commission_reward_claimed;
  chips.push({
    key: "commissions",
    text: commissionsDone
      ? "Commissions done"
      : notes.completed_commissions >= notes.max_commissions
        ? "Claim the commission bonus"
        : `Commissions ${notes.completed_commissions} of ${notes.max_commissions}`,
    attention: !commissionsDone,
  });
  if (notes.expeditions_finished > 0) {
    chips.push({
      key: "expeditions",
      text: `Collect ${notes.expeditions_finished} expedition${notes.expeditions_finished === 1 ? "" : "s"}`,
      attention: true,
    });
  } else if (notes.expeditions_out < notes.max_expeditions) {
    chips.push({
      key: "expeditions",
      text: `${notes.max_expeditions - notes.expeditions_out} expedition slots free`,
      attention: true,
    });
  }
  if (notes.max_realm_currency > 0 && notes.realm_currency >= notes.max_realm_currency) {
    chips.push({ key: "teapot", text: "Teapot coins are full", attention: true });
  }
  if (notes.transformer_ready_in_seconds === 0) {
    chips.push({ key: "transformer", text: "Transformer is ready", attention: true });
  } else if (notes.transformer_ready_in_seconds !== null) {
    chips.push({
      key: "transformer",
      text: `Transformer in ${formatDurationCompact(notes.transformer_ready_in_seconds)}`,
      attention: false,
    });
  }
  return chips;
}

function TodayHero({
  snapshot,
  doneCount,
  totalCount,
}: {
  snapshot: SnapshotV1;
  doneCount: number;
  totalCount: number;
}) {
  const { characters, isDemo, sessionStartMs } = usePlanner();
  const now = useNow(1000);
  const mode = isDemo ? "demo" : "live";
  const focus = focusCharacter(characters);
  const art = characterArt(focus);
  const resin = computeResinTracker({
    notes: snapshot.notes,
    generatedAt: snapshot.generated_at,
    localTz: snapshot.local_tz,
    mode,
    nowMs: now,
    sessionStartMs,
  });
  const reset = computeServerResetCountdown({
    nextResetUtc: snapshot.next_reset_utc,
    localTz: snapshot.local_tz,
    mode,
    nowMs: now,
  });
  const today = liveServerDay(snapshot.server_day, snapshot.next_reset_utc, now);
  const allDone = totalCount > 0 && doneCount === totalCount;
  const message = resin ? resinMessage(resin.isFull, resin.formattedHms, snapshot) : null;
  const chips = dailyChips(snapshot.notes);

  return (
    <section className="hero" aria-labelledby="page-title" style={elementVar(focus?.roster?.element)}>
      <div className="hero-copy">
        <h1 id="page-title" tabIndex={-1} className="hero-day">
          {serverWeekdayName(today)}
        </h1>
        <p className="hero-date">
          {longServerDate(today)} on the Asia server.{" "}
          <span className="num">{reset.formattedHms}</span> until reset.
        </p>

        <LiquidGlass as="section" className="resin-plate" radius={28} bezel={24} strength={30}>
          {allDone ? (
            <div className="resin-done">
              <p className="resin-done-title">You're done for today.</p>
              <p className="muted">
                Everything on the plan is ticked off. The next plan arrives after reset.
              </p>
            </div>
          ) : resin ? (
            <>
              <div className="resin-figure">
                <span className="resin-value num">{resin.currentResin}</span>
                <span className="resin-max">/ {resin.maxResin} resin</span>
              </div>
              <ResinMeter current={resin.currentResin} max={resin.maxResin} urgent={resin.isFull} />
              {message ? (
                <p className={`resin-message${message.urgent ? " is-urgent" : ""}`}>{message.text}</p>
              ) : null}
            </>
          ) : (
            <p className="muted">Real-time notes weren't available for this snapshot.</p>
          )}
          {totalCount > 0 ? (
            <p className="resin-progress">
              <span className="num">{doneCount}</span> of <span className="num">{totalCount}</span>{" "}
              tasks done
            </p>
          ) : null}
        </LiquidGlass>

        {chips.length > 0 ? (
          <ul className="daily-chips" aria-label="Daily status">
            {chips.map((chip) => (
              <li key={chip.key} className={chip.attention ? "is-attention" : undefined}>
                {chip.text}
              </li>
            ))}
          </ul>
        ) : null}
      </div>

      {focus && art.cutout ? (
        <Link
          to={`/roster/${characterKey(focus)}`}
          className="hero-figure"
          aria-label={`${focus.name}, your top build. Open details`}
          viewTransition
          onClick={(e) => claimCharArt(e.currentTarget.querySelector("[data-char-art]"))}
        >
          <span className="hero-cutout-frame" data-char-art style={charArtStyle(characterKey(focus))}>
            <Img src={art.cutout} alt="" className="hero-cutout" eager />
          </span>
          <span className="hero-figure-caption">
            <span className="hero-figure-name">{focus.name}</span>
            <span className="muted">Building first</span>
          </span>
        </Link>
      ) : null}
    </section>
  );
}

/* ---------- tasks ---------- */

function TickButton({ done, label, onToggle }: { done: boolean; label: string; onToggle: () => void }) {
  return (
    <button
      type="button"
      className="tick"
      aria-pressed={done}
      aria-label={done ? `Mark ${label} as not done` : `Mark ${label} as done`}
      onClick={onToggle}
    >
      <Icon name="check" width={20} height={20} />
    </button>
  );
}

function RunCard({ step, done, onToggle }: { step: ResinStepSnapshot; done: boolean; onToggle: () => void }) {
  const { index } = usePlanner();
  const lead = index.byName(step.characters[0]);
  const runsText = `${step.runs} run${step.runs === 1 ? "" : "s"}`;
  return (
    <li className={`run-card${done ? " is-done" : ""}`} style={elementVar(lead?.roster?.element)}>
      <div className="run-icon">
        <Img src={step.icon} alt="" fallback={<span className="run-icon-blank" />} />
      </div>
      <div className="run-body">
        <p className="run-kind">{categoryLabel(step.category)}</p>
        <h3 className="run-title">{step.source}</h3>
        <p className="run-detail">
          {runsText} for <strong>{step.materials.join(", ") || "materials"}</strong>
          {step.short_by_total !== null ? <>, {step.short_by_total} still needed</> : null}
        </p>
        <div className="run-foot">
          <span className="run-cost">
            <span className="num">{step.total_resin}</span> resin
            {step.condensed_runs > 0 ? (
              <span className="muted">
                {" "}
                with {step.condensed_runs} condensed
              </span>
            ) : null}
          </span>
          <AvatarStack names={step.characters} resolve={index.byName} />
        </div>
      </div>
      <TickButton done={done} label={step.source} onToggle={onToggle} />
    </li>
  );
}

function PickupRow({
  task,
  done,
  onToggle,
  tz,
}: {
  task: BudgeterOverworldTask;
  done: boolean;
  onToggle: () => void;
  tz: string;
}) {
  const { index } = usePlanner();
  return (
    <li className={`pickup${done ? " is-done" : ""}`}>
      <span className="pickup-icon">
        <Img src={task.safeIcon} alt="" fallback={<span className="run-icon-blank" />} />
      </span>
      <div className="pickup-body">
        <p className="pickup-title">
          {task.name}
          {task.shortBy !== null ? <span className="pickup-need"> {task.shortBy} needed</span> : null}
        </p>
        <p className="pickup-where">
          {task.source}
          {task.region ? ` in ${task.region}` : ""}
          {task.backAtUtc ? `. Respawns ${formatInTimeZone(task.backAtUtc, tz)}` : ""}
        </p>
      </div>
      <AvatarStack names={task.characters} resolve={index.byName} max={3} />
      {task.safeMapLink ? (
        <a
          className="icon-button"
          href={task.safeMapLink}
          target="_blank"
          rel="noopener noreferrer"
          aria-label={`Open ${task.name} on the interactive map`}
        >
          <Icon name="map" />
        </a>
      ) : (
        <span className="icon-button-spacer" aria-hidden="true" />
      )}
      <TickButton done={done} label={task.name} onToggle={onToggle} />
    </li>
  );
}

/* ---------- page ---------- */

export function TodayPage() {
  const { snapshot, characters, ticks, setTick, isDemo } = usePlanner();
  const focus = focusCharacter(characters);
  useScene(focus);
  const now = useNow(30_000);

  const pickups = useMemo(
    () => (snapshot ? buildOverworldTasks(snapshot.resin_plan.overworld_tasks, snapshot.materials) : []),
    [snapshot],
  );
  const today = snapshot ? liveServerDay(snapshot.server_day, snapshot.next_reset_utc, now) : "";
  const alsoOpen = useMemo(() => {
    if (!snapshot) return [];
    const planned = new Set(snapshot.resin_plan.steps.flatMap((s) => s.materials));
    return farmableToday(snapshot.materials, today).filter((m) => !planned.has(m.name));
  }, [snapshot, today]);

  if (!snapshot) return null;
  const keys = todayTaskKeys(snapshot);
  const doneCount = keys.filter((k) => ticks[k]).length;
  // The demo snapshot is old by design; only a live plan can go stale.
  const behind = isDemo ? 0 : resetsSince(snapshot.next_reset_utc, now);
  const steps = snapshot.resin_plan.steps;
  const plan = snapshot.resin_plan;

  return (
    <div className="today">
      {behind > 0 ? (
        <p className="banner banner-warn" role="status">
          {behind === 1
            ? `This plan was made for yesterday (${serverWeekdayName(snapshot.server_day)}).`
            : `This plan is ${behind} days old.`}{" "}
          Run <code>gplanner run</code> to make today's.
        </p>
      ) : null}

      <TodayHero snapshot={snapshot} doneCount={doneCount} totalCount={keys.length} />

      <section className="today-section" aria-labelledby="spend-heading">
        <div className="section-head">
          <h2 id="spend-heading">Spend your resin</h2>
          <p className="muted">
            {plan.allocated_resin} of {plan.budget.total_available} resin planned
            {plan.total_condensed > 0 ? `, ${plan.total_condensed} condensed to craft` : ""}.
          </p>
        </div>
        {steps.length === 0 ? (
          <p className="empty">Nothing to spend resin on today. Your builds have what they need.</p>
        ) : (
          <ol className="run-list">
            {steps.map((step) => {
              const key = runTaskKey(step.key);
              return (
                <RunCard
                  key={step.key}
                  step={step}
                  done={Boolean(ticks[key])}
                  onToggle={() => setTick(key, !ticks[key])}
                />
              );
            })}
          </ol>
        )}
        {plan.deferred_weekly_bosses.length > 0 ? (
          <p className="muted note">
            Weekly bosses left for later this week: {plan.deferred_weekly_bosses.join(", ")}.
          </p>
        ) : null}
      </section>

      <section className="today-section" aria-labelledby="free-heading">
        <div className="section-head">
          <h2 id="free-heading">Free pickups</h2>
          <p className="muted">No resin needed. Grab these while you're out in the world.</p>
        </div>
        {pickups.length === 0 ? (
          <p className="empty">No overworld materials needed right now.</p>
        ) : (
          <ul className="pickup-list">
            {pickups.map((task) => {
              const key = pickupTaskKey(task.pageId || task.name);
              return (
                <PickupRow
                  key={key}
                  task={task}
                  tz={snapshot.local_tz}
                  done={Boolean(ticks[key])}
                  onToggle={() => setTick(key, !ticks[key])}
                />
              );
            })}
          </ul>
        )}
      </section>

      {alsoOpen.length > 0 ? (
        <section className="today-section" aria-labelledby="open-heading">
          <div className="section-head">
            <h2 id="open-heading">Also open today</h2>
            <p className="muted">Domains on rotation today for things you're short on.</p>
          </div>
          <ul className="open-strip">
            {alsoOpen.map((mat) => (
              <li key={mat.page_id || mat.name}>
                <Img src={mat.icon} alt="" />
                <span>
                  <span className="open-name">{mat.name}</span>
                  <span className="muted">{mat.short_by} needed</span>
                </span>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  );
}
