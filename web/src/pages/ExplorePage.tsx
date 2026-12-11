import { useState } from "react";
import type {
  ExplorationChangesSnapshot,
  ExplorationSnapshot,
  OculusKind,
  RegionExplorationSnapshot,
} from "../types/snapshot.ts";
import { usePlanner } from "../app/PlannerData.tsx";
import { useScene } from "../app/Shell.tsx";
import { Guides } from "../components/Guides.tsx";
import { focusCharacter } from "../lib/derive.ts";
import { formatInTimeZone } from "../lib/time.ts";

const OCULUS_NAMES: Record<OculusKind, string> = {
  anemoculus: "Anemoculi",
  geoculus: "Geoculi",
  electroculus: "Electroculi",
  dendroculus: "Dendroculi",
  hydroculus: "Hydroculi",
  pyroculus: "Pyroculi",
  lunoculus: "Lunoculi",
  cryoculus: "Cryoculi",
};

const CHEST_TIERS = [
  ["common", "Common"],
  ["exquisite", "Exquisite"],
  ["precious", "Precious"],
  ["luxurious", "Luxurious"],
  ["remarkable", "Remarkable"],
] as const;

/** Region and area percentages read as finished at 100, even when HoYoLAB reports 100.2. */
export function isFinished(explored: number): boolean {
  return explored >= 100;
}

function percent(explored: number): string {
  return `${Number.isInteger(explored) ? explored : explored.toFixed(1)}%`;
}

/** A top-level region and the regions HoYoLAB lists under it (Chenyu Vale's parts, say). */
export interface RegionGroup {
  region: RegionExplorationSnapshot;
  children: RegionExplorationSnapshot[];
}

/**
 * Child regions sit inside their parent's card. A parent with children reports 0% of its
 * own, so it counts as finished only when every child is. A child whose parent isn't
 * listed stands on its own.
 */
export function groupRegions(regions: readonly RegionExplorationSnapshot[]): RegionGroup[] {
  const ids = new Set(regions.map((r) => r.id));
  const children = new Map<number, RegionExplorationSnapshot[]>();
  for (const r of regions) {
    if (r.parent_id !== 0 && ids.has(r.parent_id)) {
      children.set(r.parent_id, [...(children.get(r.parent_id) ?? []), r]);
    }
  }
  return regions
    .filter((r) => r.parent_id === 0 || !ids.has(r.parent_id))
    .map((r) => ({ region: r, children: children.get(r.id) ?? [] }));
}

export function groupFinished(group: RegionGroup): boolean {
  return group.children.length > 0
    ? group.children.every((c) => isFinished(c.explored))
    : isFinished(group.region.explored);
}

/** Unfinished groups first, keeping HoYoLAB's order (newest region first) inside each. */
export function splitRegions(regions: readonly RegionExplorationSnapshot[]): {
  open: RegionGroup[];
  finished: RegionGroup[];
} {
  const groups = groupRegions(regions);
  return {
    open: groups.filter((g) => !groupFinished(g)),
    finished: groups.filter((g) => groupFinished(g)),
  };
}

/** Short phrases for what went up since the last run. Empty when nothing did. */
export function changeSummary(changes: ExplorationChangesSnapshot): string[] {
  const parts: string[] = [];
  if (changes.chests_opened > 0) {
    parts.push(`${changes.chests_opened} ${changes.chests_opened === 1 ? "chest" : "chests"} opened`);
  }
  for (const o of changes.oculi) {
    parts.push(`${o.gained} ${o.gained === 1 ? OCULUS_NAMES[o.kind].replace(/i$/, "us") : OCULUS_NAMES[o.kind]}`);
  }
  if (changes.achievements > 0) {
    parts.push(`${changes.achievements} ${changes.achievements === 1 ? "achievement" : "achievements"}`);
  }
  for (const p of changes.percents) {
    parts.push(`${p.area ?? p.region} ${percent(p.before)} → ${percent(p.after)}`);
  }
  return parts;
}

function Meter({ value, label }: { value: number; label: string }) {
  const clamped = Math.max(0, Math.min(100, value));
  return (
    <div
      className={`meter${isFinished(value) ? " is-done" : ""}`}
      role="meter"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={clamped}
      aria-label={label}
    >
      <span style={{ inlineSize: `${clamped}%` }} />
    </div>
  );
}

function RegionCard({ group }: { group: RegionGroup }) {
  const { region, children } = group;
  // Child regions read like areas: a name and a percentage each.
  const rows = children.length > 0 ? children.map((c) => ({ name: c.name, explored: c.explored })) : region.areas;
  const areas = [...rows].sort((a, b) => Number(isFinished(a.explored)) - Number(isFinished(b.explored)));
  const left = rows.filter((a) => !isFinished(a.explored)).length;
  const ownPercent = children.length === 0;
  return (
    <article className={`region-card${groupFinished(group) ? " is-done" : ""}`}>
      <header className="region-head">
        <h3>{region.name}</h3>
        {ownPercent ? <span className="region-pct num">{percent(region.explored)}</span> : null}
      </header>
      {ownPercent ? <Meter value={region.explored} label={`${region.name} explored`} /> : null}
      {rows.length > 0 ? (
        <>
          <p className="muted region-note">
            {left === 0 ? "Every area done" : `${left} of ${rows.length} areas left`}
          </p>
          <ul className="area-list">
            {areas.map((a) => (
              <li key={a.name} className={isFinished(a.explored) ? "is-done" : undefined}>
                <span className="area-name">{a.name}</span>
                <Meter value={a.explored} label={`${a.name} explored`} />
                <span className="area-pct num">{percent(a.explored)}</span>
              </li>
            ))}
          </ul>
        </>
      ) : null}
      {region.offerings.length > 0 ? (
        <ul className="offering-list" aria-label={`${region.name} levels`}>
          {region.offerings.map((o) => (
            <li key={o.name}>
              {o.name} <span className="num">Lv {o.level}</span>
            </li>
          ))}
        </ul>
      ) : null}
    </article>
  );
}

function Changes({ exploration, tz }: { exploration: ExplorationSnapshot; tz: string }) {
  const changes = exploration.changes;
  if (!changes) {
    return (
      <p className="muted explore-changes">
        This is the first run with exploration, so there's nothing to compare yet.
      </p>
    );
  }
  const parts = changeSummary(changes);
  const since = formatInTimeZone(changes.since_utc, tz);
  return parts.length === 0 ? (
    <p className="muted explore-changes">Nothing new since {since}.</p>
  ) : (
    <div className="explore-changes">
      <p className="muted">Since {since}</p>
      <ul className="change-list">
        {parts.map((p) => (
          <li key={p}>{p}</li>
        ))}
      </ul>
    </div>
  );
}

function Collected({ exploration }: { exploration: ExplorationSnapshot }) {
  const oculi = exploration.oculi.filter((o) => o.count > 0);
  return (
    <section className="panel" aria-labelledby="collected-heading">
      <div className="panel-title-row">
        <h2 id="collected-heading">Collected</h2>
        <span className="muted">Across the whole account</span>
      </div>
      <dl className="tally">
        {oculi.map((o) => (
          <div key={o.kind} className={`tally-oculus oc-${o.kind}`}>
            <dt>{OCULUS_NAMES[o.kind]}</dt>
            <dd className="num">{o.count}</dd>
          </div>
        ))}
      </dl>
      <dl className="tally">
        <div>
          <dt>Chests</dt>
          <dd className="num">{exploration.chests.total}</dd>
        </div>
        {CHEST_TIERS.map(([key, label]) => (
          <div key={key}>
            <dt>{label}</dt>
            <dd className="num">{exploration.chests[key]}</dd>
          </div>
        ))}
      </dl>
      <dl className="tally">
        <div>
          <dt>Achievements</dt>
          <dd className="num">{exploration.achievements}</dd>
        </div>
        <div>
          <dt>Waypoints</dt>
          <dd className="num">{exploration.waypoints}</dd>
        </div>
        <div>
          <dt>Domains</dt>
          <dd className="num">{exploration.domains}</dd>
        </div>
      </dl>
    </section>
  );
}

export function ExplorePage() {
  const { snapshot, characters } = usePlanner();
  useScene(focusCharacter(characters));
  const [showFinished, setShowFinished] = useState(false);
  if (!snapshot) return null;
  const exploration = snapshot.exploration ?? null;
  const tz = snapshot.local_tz;

  return (
    <div className="explore">
      <header className="page-head">
        <h1 id="page-title" tabIndex={-1}>
          Explore
        </h1>
        <p className="muted">
          {exploration
            ? `Straight from your account, as of ${formatInTimeZone(exploration.as_of_utc, tz)}.`
            : "How far each region is, straight from your account."}
        </p>
      </header>

      {!exploration ? (
        <p className="empty">
          No exploration numbers yet. They come with the next <code>gplanner run</code>.
        </p>
      ) : (
        <>
          <Changes exploration={exploration} tz={tz} />
          <RegionSections exploration={exploration} showFinished={showFinished} onToggle={setShowFinished} />
        </>
      )}
      <Guides matches={snapshot.guides ?? null} />
      {exploration ? <Collected exploration={exploration} /> : null}
    </div>
  );
}

function RegionSections({
  exploration,
  showFinished,
  onToggle,
}: {
  exploration: ExplorationSnapshot;
  showFinished: boolean;
  onToggle: (value: boolean) => void;
}) {
  const { open, finished } = splitRegions(exploration.regions);
  return (
    <section className="panel" aria-labelledby="regions-heading">
      <div className="panel-title-row">
        <h2 id="regions-heading">Regions</h2>
        {finished.length > 0 ? (
          <label className="toggle">
            <input type="checkbox" checked={showFinished} onChange={(e) => onToggle(e.target.checked)} />
            <span>Show the {finished.length} at 100%</span>
          </label>
        ) : null}
      </div>
      {open.length === 0 && !showFinished ? (
        <p className="empty">Every region is at 100%.</p>
      ) : null}
      <div className="region-grid">
        {open.map((g) => (
          <RegionCard key={g.region.id} group={g} />
        ))}
        {showFinished ? finished.map((g) => <RegionCard key={g.region.id} group={g} />) : null}
      </div>
    </section>
  );
}
