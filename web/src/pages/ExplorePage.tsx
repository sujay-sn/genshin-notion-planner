import { useState } from "react";
import type {
  ExplorationChangesSnapshot,
  ExplorationSnapshot,
  OculusKind,
  RegionExplorationSnapshot,
} from "../types/snapshot.ts";
import { usePlanner } from "../app/PlannerData.tsx";
import { useSceneArt } from "../app/Shell.tsx";
import { GuideLibrary, NextUpPlate, useGuideViews } from "../components/Guides.tsx";
import { Plate, regionArt } from "../components/Plate.tsx";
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

const CHEST_TIERS = ["common", "exquisite", "precious", "luxurious", "remarkable"] as const;

const count = new Intl.NumberFormat("en-US");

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
 * Child regions sit inside their parent. A parent with children reports 0% of its own,
 * so it counts as finished only when every child is. A child whose parent isn't listed
 * stands on its own.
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

/** Nothing explored yet: the region, its children and its areas are all at 0%. */
export function groupUntouched(group: RegionGroup): boolean {
  const own = group.children.length > 0 ? group.children.every((c) => c.explored === 0) : group.region.explored === 0;
  return own && group.region.areas.every((a) => a.explored === 0);
}

/**
 * How much of the painting to light. A region's own percentage; for a parent, which
 * HoYoLAB reports as 0%, the mean of its parts. Only the picture uses the mean: the text
 * names each part's own number.
 */
export function groupLit(group: RegionGroup): number {
  if (group.children.length === 0) return group.region.explored;
  return group.children.reduce((sum, c) => sum + Math.min(100, c.explored), 0) / group.children.length;
}

/**
 * Regions in progress, then those not started, then those at 100%. Regions named in
 * `first` (the ones your tracked playlists cover) lead, in that order; the rest keep
 * HoYoLAB's order, newest region first.
 */
export function splitRegions(
  regions: readonly RegionExplorationSnapshot[],
  first: readonly string[] = [],
): {
  open: RegionGroup[];
  untouched: RegionGroup[];
  finished: RegionGroup[];
} {
  const groups = groupRegions(regions);
  const rank = (g: RegionGroup) => {
    const i = first.indexOf(g.region.name);
    return i === -1 ? first.length : i;
  };
  const unfinished = groups.filter((g) => !groupFinished(g));
  return {
    open: unfinished.filter((g) => !groupUntouched(g)).sort((a, b) => rank(a) - rank(b)),
    untouched: unfinished.filter(groupUntouched),
    finished: groups.filter(groupFinished),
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

/** Areas, or a parent's parts, which read like areas: a name and a percentage each. */
function areaRows(group: RegionGroup): { name: string; explored: number }[] {
  return group.children.length > 0
    ? group.children.map((c) => ({ name: c.name, explored: c.explored }))
    : group.region.areas;
}

function areasLeft(group: RegionGroup): string | null {
  const rows = areaRows(group);
  if (rows.length === 0) return null;
  const left = rows.filter((a) => !isFinished(a.explored)).length;
  return left === 0 ? "Every area done" : `${left} of ${rows.length} areas left`;
}

/** "17% explored, 6 of 7 areas left", or the parts' count for a parent. */
function regionSummary(group: RegionGroup): string {
  const left = areasLeft(group);
  if (group.children.length > 0) return left ?? "";
  const pct = `${percent(group.region.explored)} explored`;
  return left ? `${pct}, ${left.charAt(0).toLowerCase()}${left.slice(1)}` : pct;
}

function AreaList({ group }: { group: RegionGroup }) {
  const rows = [...areaRows(group)].sort((a, b) => Number(isFinished(a.explored)) - Number(isFinished(b.explored)));
  const offerings = group.region.offerings.filter((o) => o.level > 0);
  return (
    <>
      {rows.length > 0 ? (
        <ul className="area-list">
          {rows.map((a) => (
            <li key={a.name} className={isFinished(a.explored) ? "is-done" : undefined}>
              <span className="area-name">{a.name}</span>
              <Meter value={a.explored} label={`${a.name} explored`} />
              <span className="area-pct num">{percent(a.explored)}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="muted">HoYoLAB doesn't split this region into areas.</p>
      )}
      {offerings.length > 0 ? (
        <ul className="offering-list" aria-label={`${group.region.name} levels`}>
          {offerings.map((o) => (
            <li key={o.name}>
              {o.name} <span className="num">Lv {o.level}</span>
            </li>
          ))}
        </ul>
      ) : null}
    </>
  );
}

function AtlasItem({
  group,
  open,
  focus,
  onToggle,
}: {
  group: RegionGroup;
  open: boolean;
  focus: boolean;
  onToggle: () => void;
}) {
  const { region, children } = group;
  const detailId = `region-${region.id}-detail`;
  const classes = ["atlas-item"];
  if (open) classes.push("is-open");
  if (focus) classes.push("is-focus");
  if (groupFinished(group)) classes.push("is-done");
  return (
    <li className={classes.join(" ")}>
      <button
        type="button"
        className="atlas-plate-button"
        aria-expanded={open}
        aria-controls={detailId}
        aria-label={`${region.name} areas`}
        onClick={onToggle}
      >
        <Plate src={regionArt(region)} pct={groupLit(group)} />
      </button>
      <div className="atlas-caption">
        <h3>{region.name}</h3>
        {children.length === 0 ? <span className="atlas-pct num">{percent(region.explored)}</span> : null}
        {areasLeft(group) ? <p className="atlas-left">{areasLeft(group)}</p> : null}
      </div>
      {open ? (
        <div id={detailId} className="atlas-detail">
          <AreaList group={group} />
        </div>
      ) : null}
    </li>
  );
}

function Atlas({
  exploration,
  first,
  focusId,
}: {
  exploration: ExplorationSnapshot;
  first: readonly string[];
  focusId: number | null;
}) {
  const [showFinished, setShowFinished] = useState(false);
  const [openId, setOpenId] = useState<number | null>(null);
  const { open, untouched, finished } = splitRegions(exploration.regions, first);
  const items = [...open, ...untouched, ...(showFinished ? finished : [])];
  return (
    <section className="explore-section" aria-labelledby="regions-heading">
      <div className="explore-head">
        <h2 id="regions-heading">Regions</h2>
        {finished.length > 0 ? (
          <label className="toggle">
            <input type="checkbox" checked={showFinished} onChange={(e) => setShowFinished(e.target.checked)} />
            <span>Show the {finished.length} at 100%</span>
          </label>
        ) : null}
      </div>
      {items.length === 0 ? <p className="empty">Every region is at 100%.</p> : null}
      <ul className="atlas">
        {items.map((g) => (
          <AtlasItem
            key={g.region.id}
            group={g}
            open={openId === g.region.id}
            focus={g.region.id === focusId}
            onToggle={() => setOpenId((current) => (current === g.region.id ? null : g.region.id))}
          />
        ))}
      </ul>
    </section>
  );
}

function SyncLine({ exploration, tz }: { exploration: ExplorationSnapshot; tz: string }) {
  const asOf = formatInTimeZone(exploration.as_of_utc, tz);
  const changes = exploration.changes;
  if (!changes) {
    return (
      <p className="explore-meta">
        Synced {asOf}. This is the first run with exploration, so there's nothing to compare yet.
      </p>
    );
  }
  const since = formatInTimeZone(changes.since_utc, tz);
  const parts = changeSummary(changes);
  if (parts.length === 0) {
    return (
      <p className="explore-meta">
        Synced {asOf}. Nothing new since {since}.
      </p>
    );
  }
  return (
    <div className="explore-changes">
      <p className="explore-meta">
        Synced {asOf}. New since {since}:
      </p>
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
  const { chests } = exploration;
  return (
    <section className="explore-section collected" aria-labelledby="collected-heading">
      <div className="explore-head">
        <h2 id="collected-heading">Collected</h2>
      </div>
      <p className="collected-prose">
        You've opened <strong className="num">{count.format(chests.total)}</strong> chests and earned{" "}
        <strong className="num">{count.format(exploration.achievements)}</strong> achievements, with{" "}
        <strong className="num">{count.format(exploration.waypoints)}</strong> waypoints and{" "}
        <strong className="num">{count.format(exploration.domains)}</strong> domains unlocked.
      </p>
      <dl className="chest-tiers" aria-label="Chests by tier">
        {CHEST_TIERS.map((tier) => (
          <div key={tier}>
            <dt>{tier.charAt(0).toUpperCase() + tier.slice(1)}</dt>
            <dd className="num">{count.format(chests[tier])}</dd>
          </div>
        ))}
      </dl>
      {oculi.length > 0 ? (
        <ul className="oculus-strip" aria-label="Oculi">
          {oculi.map((o) => (
            <li key={o.kind} className={`oc-${o.kind}`}>
              <span className="oc-mark" aria-hidden="true" />
              <span className="num">{count.format(o.count)}</span> {OCULUS_NAMES[o.kind]}
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}

export function ExplorePage() {
  const { snapshot } = usePlanner();
  const matches = snapshot?.guides ?? null;
  const guides = useGuideViews(matches);
  const exploration = snapshot?.exploration ?? null;

  const activeView = guides.views.find((v) => v.playlist.playlist_id === guides.active) ?? null;
  // Regions your tracked playlists cover lead the atlas, the active playlist's first.
  const covered = [
    ...new Set(
      [activeView, ...guides.views].map((v) => v?.playlist.region ?? null).filter((r): r is string => r !== null),
    ),
  ];
  const groups = exploration ? groupRegions(exploration.regions) : [];
  const byName = new Map(groups.map((g) => [g.region.name, g]));
  // The hero: the region Next up is in, else the first region with something left.
  const focus =
    (activeView?.playlist.region ? byName.get(activeView.playlist.region) : undefined) ??
    (exploration ? splitRegions(exploration.regions, covered).open[0] : undefined) ??
    null;
  // The page sits in the hero region's world, not a character's.
  const heroArt = focus ? regionArt(focus.region) : null;
  const artFor = (region: string | null) => {
    const g = region ? byName.get(region) : undefined;
    return g ? regionArt(g.region) : null;
  };
  useSceneArt(heroArt);
  if (!snapshot) return null;
  const tz = snapshot.local_tz;

  return (
    <div className="explore">
      <header className={`explore-hero${guides.upNext.length > 0 ? " has-plate" : ""}`}>
        <Plate src={heroArt} pct={focus ? groupLit(focus) : 0} intro className="hero-plate">
          <div className="hero-plate-copy">
            <h1 id="page-title" tabIndex={-1}>
              {focus ? focus.region.name : "Explore"}
            </h1>
            <p>{focus ? regionSummary(focus) : "How far each region is, straight from your account."}</p>
          </div>
        </Plate>
        <NextUpPlate items={guides.upNext} view={activeView} onSet={guides.onSet} readOnly={guides.readOnly} />
      </header>

      {exploration ? (
        <SyncLine exploration={exploration} tz={tz} />
      ) : (
        <p className="empty">
          No exploration numbers yet. They come with the next <code>gplanner run</code>.
        </p>
      )}

      {exploration ? <Atlas exploration={exploration} first={covered} focusId={focus?.region.id ?? null} /> : null}
      <GuideLibrary guides={guides} matches={matches} artFor={artFor} />
      {exploration ? <Collected exploration={exploration} /> : null}
    </div>
  );
}
