import { useState, type CSSProperties } from "react";
import type {
  ExplorationChangesSnapshot,
  ExplorationSnapshot,
  OculusKind,
  RegionExplorationSnapshot,
} from "../types/snapshot.ts";
import { usePlanner } from "../app/PlannerData.tsx";
import { useScene } from "../app/Shell.tsx";
import { Img } from "../components/Art.tsx";
import { GuideLibrary, NextUpPlate, useGuideViews } from "../components/Guides.tsx";
import { Icon } from "../components/Icon.tsx";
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
  ["common", "common"],
  ["exquisite", "exquisite"],
  ["precious", "precious"],
  ["luxurious", "luxurious"],
  ["remarkable", "remarkable"],
] as const;

/**
 * The seven nations tint their meters with their element. Everything else (sub-maps,
 * underground areas, regions without a single element) stays neutral.
 */
const NATION_ELEMENT: Record<string, string> = {
  Mondstadt: "anemo",
  Liyue: "geo",
  Inazuma: "electro",
  Sumeru: "dendro",
  Fontaine: "hydro",
  Natlan: "pyro",
  Snezhnaya: "cryo",
};

function regionTint(name: string): CSSProperties {
  const element = NATION_ELEMENT[name];
  return { "--el": element ? `var(--el-${element})` : "var(--el-unknown)" } as CSSProperties;
}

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
 * Child regions sit inside their parent's row. A parent with children reports 0% of its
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

/** Nothing explored yet: the region, its children and its areas are all at 0%. */
export function groupUntouched(group: RegionGroup): boolean {
  const own = group.children.length > 0 ? group.children.every((c) => c.explored === 0) : group.region.explored === 0;
  return own && group.region.areas.every((a) => a.explored === 0);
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

function Meter({ value, label, hidden = false }: { value: number; label: string; hidden?: boolean }) {
  const clamped = Math.max(0, Math.min(100, value));
  const fill = <span style={{ inlineSize: `${clamped}%` }} />;
  const className = `meter${isFinished(value) ? " is-done" : ""}`;
  if (hidden) {
    return (
      <div className={className} aria-hidden="true">
        {fill}
      </div>
    );
  }
  return (
    <div className={className} role="meter" aria-valuemin={0} aria-valuemax={100} aria-valuenow={clamped} aria-label={label}>
      {fill}
    </div>
  );
}

/** Areas, or a parent's child regions, which read like areas: a name and a percentage each. */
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

function RegionRow({
  group,
  focus,
  open,
  onToggle,
}: {
  group: RegionGroup;
  focus: boolean;
  open: boolean;
  onToggle: () => void;
}) {
  const { region, children } = group;
  const rows = areaRows(group);
  const areas = [...rows].sort((a, b) => Number(isFinished(a.explored)) - Number(isFinished(b.explored)));
  const ownPercent = children.length === 0;
  const offerings = region.offerings.filter((o) => o.level > 0);
  const hasDetail = rows.length > 0 || offerings.length > 0;
  const detailId = `region-${region.id}-detail`;
  const classes = ["region-row"];
  if (groupFinished(group)) classes.push("is-done");
  if (focus) classes.push("is-focus");
  if (open) classes.push("is-open");
  return (
    <li className={classes.join(" ")} style={regionTint(region.name)}>
      <div className="region-line">
        <Img src={region.icon} alt="" className="region-emblem" fallback={<span className="region-emblem is-blank" />} />
        <h3 className="region-name">{region.name}</h3>
        <span className="region-left muted">{areasLeft(group)}</span>
        <span className="region-meter">
          {ownPercent ? <Meter value={region.explored} label={`${region.name} explored`} /> : null}
        </span>
        <span className="region-pct num">{ownPercent ? percent(region.explored) : null}</span>
        {hasDetail ? (
          <button
            type="button"
            className="region-toggle"
            aria-expanded={open}
            aria-controls={detailId}
            aria-label={`${region.name} areas`}
            onClick={onToggle}
          >
            <Icon name="chevron" width={18} height={18} />
          </button>
        ) : (
          <span className="region-toggle is-empty" />
        )}
      </div>
      {hasDetail && open ? (
        <div id={detailId} className="region-detail">
          {areas.length > 0 ? (
            <ul className="area-list">
              {areas.map((a) => (
                <li key={a.name} className={isFinished(a.explored) ? "is-done" : undefined}>
                  <span className="area-name">{a.name}</span>
                  <Meter value={a.explored} label={`${a.name} explored`} />
                  <span className="area-pct num">{percent(a.explored)}</span>
                </li>
              ))}
            </ul>
          ) : null}
          {offerings.length > 0 ? (
            <p className="region-offerings muted">
              {offerings.map((o, i) => (
                <span key={o.name}>
                  {i > 0 ? " · " : ""}
                  {o.name} <span className="num">Lv {o.level}</span>
                </span>
              ))}
            </p>
          ) : null}
        </div>
      ) : null}
    </li>
  );
}

function RegionSection({
  exploration,
  first,
  focusId,
}: {
  exploration: ExplorationSnapshot;
  first: readonly string[];
  focusId: number | null;
}) {
  const [showFinished, setShowFinished] = useState(false);
  const [openIds, setOpenIds] = useState<Set<number>>(() => new Set(focusId === null ? [] : [focusId]));
  const { open, untouched, finished } = splitRegions(exploration.regions, first);
  const toggle = (id: number) =>
    setOpenIds((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const rows = showFinished ? [...open, ...finished] : open;
  return (
    <section className="explore-section" aria-labelledby="regions-heading">
      <div className="section-head">
        <h2 id="regions-heading">Regions</h2>
        {finished.length > 0 ? (
          <label className="toggle">
            <input type="checkbox" checked={showFinished} onChange={(e) => setShowFinished(e.target.checked)} />
            <span>Show the {finished.length} at 100%</span>
          </label>
        ) : null}
      </div>
      {open.length === 0 && untouched.length === 0 && !showFinished ? (
        <p className="empty">Every region is at 100%.</p>
      ) : null}
      {rows.length > 0 ? (
        <ul className="region-list">
          {rows.map((g) => (
            <RegionRow
              key={g.region.id}
              group={g}
              focus={g.region.id === focusId}
              open={openIds.has(g.region.id)}
              onToggle={() => toggle(g.region.id)}
            />
          ))}
        </ul>
      ) : null}
      {untouched.length > 0 ? (
        <p className="region-untouched muted">
          Not started: {untouched.map((g) => g.region.name).join(", ")}
        </p>
      ) : null}
    </section>
  );
}

/** The region the active playlist covers, beside the hero copy, the way Today shows its character. */
function FocusRegion({ group }: { group: RegionGroup }) {
  const { region, children } = group;
  const ownPercent = children.length === 0;
  const left = areasLeft(group);
  return (
    <aside className="focus-region" style={regionTint(region.name)} aria-label={`Exploring ${region.name}`}>
      <div className="focus-region-emblem-frame">
        <Img src={region.icon} alt="" className="focus-region-emblem" eager />
      </div>
      <p className="focus-region-name">{region.name}</p>
      {ownPercent ? (
        <>
          <p className="focus-region-pct num">{percent(region.explored)}</p>
          <Meter value={region.explored} label="" hidden />
        </>
      ) : null}
      {left ? <p className="focus-region-left">{left}</p> : null}
    </aside>
  );
}

function SyncLine({ exploration, tz }: { exploration: ExplorationSnapshot | null; tz: string }) {
  if (!exploration) return <p className="explore-meta">How far each region is, straight from your account.</p>;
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
        Synced {asOf} · nothing new since {since}.
      </p>
    );
  }
  return (
    <div className="explore-changes">
      <p className="explore-meta">
        Synced {asOf} · new since {since}:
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
      <div className="section-head">
        <h2 id="collected-heading">Collected</h2>
        <p className="muted">Across the whole account</p>
      </div>
      {oculi.length > 0 ? (
        <ul className="oculus-strip" aria-label="Oculi">
          {oculi.map((o) => (
            <li key={o.kind} className={`oc-${o.kind}`}>
              <span className="oc-mark" aria-hidden="true" />
              <span className="num">{count.format(o.count)}</span>
              <span className="muted">{OCULUS_NAMES[o.kind]}</span>
            </li>
          ))}
        </ul>
      ) : null}
      <p className="collected-line">
        <span className="num collected-big">{count.format(chests.total)}</span> chests{" "}
        <span className="muted">
          (
          {CHEST_TIERS.map(([key, label], i) => (
            <span key={key}>
              {i > 0 ? " · " : ""}
              <span className="num">{count.format(chests[key])}</span> {label}
            </span>
          ))}
          )
        </span>
      </p>
      <p className="collected-line">
        <span className="num collected-big">{count.format(exploration.achievements)}</span> achievements
        <span className="muted"> · </span>
        <span className="num collected-big">{count.format(exploration.waypoints)}</span> waypoints
        <span className="muted"> · </span>
        <span className="num collected-big">{count.format(exploration.domains)}</span> domains
      </p>
    </section>
  );
}

export function ExplorePage() {
  const { snapshot, characters } = usePlanner();
  useScene(focusCharacter(characters));
  const matches = snapshot?.guides ?? null;
  const guides = useGuideViews(matches);
  if (!snapshot) return null;
  const exploration = snapshot.exploration ?? null;
  const tz = snapshot.local_tz;

  const activeView = guides.views.find((v) => v.playlist.playlist_id === guides.active) ?? null;
  // Regions your tracked playlists cover lead the list, the active playlist's first.
  const covered = [
    ...new Set(
      [activeView, ...guides.views]
        .map((v) => v?.playlist.region ?? null)
        .filter((r): r is string => r !== null),
    ),
  ];
  const groups = exploration ? groupRegions(exploration.regions) : [];
  const focus =
    guides.upNext.length > 0 && activeView?.playlist.region
      ? (groups.find((g) => g.region.name === activeView.playlist.region && !groupFinished(g)) ?? null)
      : null;

  return (
    <div className="explore">
      <header className={`explore-hero${focus ? " has-figure" : ""}`}>
        <div className="explore-hero-copy">
          <h1 id="page-title" tabIndex={-1} className="explore-title">
            Explore
          </h1>
          <SyncLine exploration={exploration} tz={tz} />
          <NextUpPlate items={guides.upNext} view={activeView} onSet={guides.onSet} readOnly={guides.readOnly} />
        </div>
        {focus ? <FocusRegion group={focus} /> : null}
      </header>

      {exploration ? (
        // Keyed by the focus region so it opens once the guides arrive.
        <RegionSection
          key={focus?.region.id ?? "none"}
          exploration={exploration}
          first={covered}
          focusId={focus?.region.id ?? null}
        />
      ) : (
        <p className="empty">
          No exploration numbers yet. They come with the next <code>gplanner run</code>.
        </p>
      )}
      <GuideLibrary guides={guides} matches={matches} />
      {exploration ? <Collected exploration={exploration} /> : null}
    </div>
  );
}
