import { useEffect, useRef, useState } from "react";
import type {
  ExplorationChangesSnapshot,
  ExplorationSnapshot,
  OculusKind,
  RegionExplorationSnapshot,
} from "../types/snapshot.ts";
import { usePlanner } from "../app/PlannerData.tsx";
import { useSceneArt } from "../app/Shell.tsx";
import { Img } from "../components/Art.tsx";
import { GuideLibrary, HeroNext, NextUpList, useGuideViews } from "../components/Guides.tsx";
import { Icon } from "../components/Icon.tsx";
import {
  areaArt,
  regionArt,
  regionStageSet,
  regionTint,
  useRegionArtManifest,
  type RegionArtManifest,
} from "../lib/regions.ts";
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

function areasLeft(group: RegionGroup): number {
  return areaRows(group).filter((a) => !isFinished(a.explored)).length;
}

/**
 * One or two sentences about where a region stands: how far it is, and the area that
 * needs the most work. Plain facts from the account, nothing invented about the place.
 */
export function regionStory(group: RegionGroup): string {
  const rows = areaRows(group);
  const open = rows.filter((a) => !isFinished(a.explored)).sort((a, b) => a.explored - b.explored);
  const own = group.children.length === 0;
  if (groupFinished(group)) return "Fully explored. Every area is at 100%.";
  if (groupUntouched(group)) return "Not started yet. Nothing here is explored.";
  const lead = own ? `${percent(group.region.explored)} explored.` : `${rows.length} parts, each tracked on its own.`;
  if (open.length === 0) return lead;
  const lowest = open[0];
  const rest = open.length - 1;
  return `${lead} ${lowest.name} needs the most, at ${percent(lowest.explored)}${
    rest > 0 ? `, with ${rest} more ${rest === 1 ? "area" : "areas"} to finish` : ""
  }.`;
}

function regionPct(group: RegionGroup): number | null {
  return group.children.length === 0 ? group.region.explored : null;
}

/** A region HoYoLAB has no painting for: its emblem on the region's tint. */
function BlankArt({ icon }: { icon: string }) {
  return (
    <span className="rail-art is-blank">
      <Img src={icon} alt="" className="rail-emblem" />
    </span>
  );
}

/** The other regions, as a strip of painted cards beside the stage. */
function RegionRail({
  groups,
  selectedId,
  onSelect,
  manifest,
}: {
  groups: RegionGroup[];
  selectedId: number;
  onSelect: (id: number) => void;
  manifest: RegionArtManifest | null;
}) {
  const listRef = useRef<HTMLUListElement>(null);
  const index = groups.findIndex((g) => g.region.id === selectedId);
  // Scroll the rail (only the rail, never the page) so the selected card is in view.
  useEffect(() => {
    const list = listRef.current;
    const el = list?.querySelector<HTMLElement>(`[data-region="${selectedId}"]`);
    if (!list || !el || typeof list.scrollTo !== "function") return;
    list.scrollTo({ left: el.offsetLeft - list.offsetLeft, behavior: "smooth" });
  }, [selectedId]);
  const step = (by: number) => {
    const next = groups[(index + by + groups.length) % groups.length];
    if (next) onSelect(next.region.id);
  };
  return (
    <nav className="stage-rail" aria-label="Regions">
      <ul ref={listRef} className="rail-list">
        {groups.map((g) => {
          const pct = regionPct(g);
          const selected = g.region.id === selectedId;
          const art = regionArt(g.region, manifest, "card");
          return (
            <li key={g.region.id} data-region={g.region.id} style={regionTint(g.region.name)}>
              <button
                type="button"
                className={`rail-card${selected ? " is-selected" : ""}${groupFinished(g) ? " is-done" : ""}`}
                aria-pressed={selected}
                onClick={() => onSelect(g.region.id)}
              >
                {art ? (
                  <Img src={art} alt="" className="rail-art" fallback={<BlankArt icon={g.region.icon} />} />
                ) : (
                  <BlankArt icon={g.region.icon} />
                )}
                <span className="rail-name">{g.region.name}</span>
                <span className="rail-pct num">{pct !== null ? percent(pct) : `${areaRows(g).length} parts`}</span>
              </button>
            </li>
          );
        })}
      </ul>
      <div className="rail-arrows">
        <button type="button" className="rail-arrow" onClick={() => step(-1)} aria-label="Previous region">
          <Icon name="back" width={18} height={18} />
        </button>
        <button type="button" className="rail-arrow is-next" onClick={() => step(1)} aria-label="Next region">
          <Icon name="back" width={18} height={18} />
        </button>
      </div>
    </nav>
  );
}

function RegionFacts({ group, guidesDone }: { group: RegionGroup; guidesDone: string | null }) {
  const pct = regionPct(group);
  const rows = areaRows(group);
  return (
    <dl className="stage-facts">
      <div>
        <dt>Explored</dt>
        <dd className="num">{pct !== null ? percent(pct) : "By part"}</dd>
      </div>
      <div>
        <dt>Areas left</dt>
        <dd className="num">{rows.length > 0 ? `${areasLeft(group)} of ${rows.length}` : "Not split"}</dd>
      </div>
      <div>
        <dt>Guides done</dt>
        <dd className="num">{guidesDone ?? "None tracked"}</dd>
      </div>
    </dl>
  );
}

function AreaSection({ group, manifest }: { group: RegionGroup; manifest: RegionArtManifest | null }) {
  const rows = [...areaRows(group)].sort((a, b) => a.explored - b.explored);
  const offerings = group.region.offerings.filter((o) => o.level > 0);
  return (
    <section className="explore-section" aria-labelledby="areas-heading">
      <div className="explore-head">
        <h2 id="areas-heading">Areas</h2>
        {rows.length > 0 ? <p className="muted">Least explored first</p> : null}
      </div>
      {rows.length > 0 ? (
        <ul className="area-list">
          {rows.map((a) => (
            <li key={a.name} className={isFinished(a.explored) ? "is-done" : undefined}>
              <AreaPicture src={areaArt(a.name, manifest)} />
              <span className="area-name">{a.name}</span>
              <span className="area-pct num">{percent(a.explored)}</span>
              <Meter value={a.explored} label={`${a.name} explored`} />
            </li>
          ))}
        </ul>
      ) : (
        <p className="muted">HoYoLAB doesn't split {group.region.name} into areas.</p>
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
    </section>
  );
}

function AreaPicture({ src }: { src: string | null }) {
  return (
    <span className="area-art" aria-hidden="true">
      {src ? <Img src={src} alt="" className="area-img" /> : null}
    </span>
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
        <p className="muted">Across the whole account</p>
      </div>
      <dl className="collected-grid">
        <div>
          <dt>Chests</dt>
          <dd className="num">{count.format(chests.total)}</dd>
        </div>
        <div>
          <dt>Achievements</dt>
          <dd className="num">{count.format(exploration.achievements)}</dd>
        </div>
        <div>
          <dt>Waypoints</dt>
          <dd className="num">{count.format(exploration.waypoints)}</dd>
        </div>
        <div>
          <dt>Domains</dt>
          <dd className="num">{count.format(exploration.domains)}</dd>
        </div>
      </dl>
      <p className="collected-line muted">
        {CHEST_TIERS.map((tier, i) => (
          <span key={tier}>
            {i > 0 ? ", " : ""}
            <span className="num">{count.format(chests[tier])}</span> {tier}
          </span>
        ))}
      </p>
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
  const [picked, setPicked] = useState<number | null>(null);
  const manifest = useRegionArtManifest();

  const activeView = guides.views.find((v) => v.playlist.playlist_id === guides.active) ?? null;
  // Regions your tracked playlists cover lead, the active playlist's first.
  const covered = [
    ...new Set(
      [activeView, ...guides.views].map((v) => v?.playlist.region ?? null).filter((r): r is string => r !== null),
    ),
  ];
  const split = exploration ? splitRegions(exploration.regions, covered) : null;
  const [showFinished, setShowFinished] = useState(false);
  const railGroups = split ? [...split.open, ...split.untouched, ...(showFinished ? split.finished : [])] : [];
  const allGroups = split ? [...split.open, ...split.untouched, ...split.finished] : [];
  // Start on the region Next up is in, else the first one with something left.
  const nextRegion = activeView?.playlist.region ?? null;
  const fallback =
    allGroups.find((g) => g.region.name === nextRegion && !groupFinished(g)) ?? railGroups[0] ?? allGroups[0] ?? null;
  const selected = allGroups.find((g) => g.region.id === picked) ?? fallback;
  const art = selected ? regionArt(selected.region, manifest) : null;
  const stageSet = selected ? regionStageSet(selected.region.name, manifest) : null;
  useSceneArt(art);
  if (!snapshot) return null;
  const tz = snapshot.local_tz;

  if (!exploration || !selected || !split) {
    return (
      <div className="explore">
        <header className="page-head">
          <h1 id="page-title" tabIndex={-1}>
            Explore
          </h1>
        </header>
        <p className="empty">
          No exploration numbers yet. They come with the next <code>gplanner run</code>.
        </p>
        {guides.upNext[0] ? (
          <div className="explore-columns">
            <HeroNext item={guides.upNext[0]} onSet={guides.onSet} readOnly={guides.readOnly} />
            <NextUpList items={guides.upNext.slice(1)} onSet={guides.onSet} readOnly={guides.readOnly} />
          </div>
        ) : null}
        <GuideLibrary guides={guides} matches={matches} />
      </div>
    );
  }

  const name = selected.region.name;
  const regionViews = guides.views.filter((v) => v.playlist.region === name);
  const done = regionViews.reduce((n, v) => n + v.done, 0);
  const total = regionViews.reduce((n, v) => n + v.total, 0);
  const upHere = guides.upNext.filter((u) => u.playlist.region === name);
  // A finished region that's open in the rail stays visible even with the toggle off.
  const rail = railGroups.some((g) => g.region.id === selected.region.id) ? railGroups : [...railGroups, selected];

  return (
    <div className="explore" style={regionTint(name)}>
      <section className="stage" aria-labelledby="page-title">
        <div className="stage-art-frame">
          {art ? (
            <Img
              key={art}
              src={stageSet?.src ?? art}
              srcSet={stageSet?.srcSet}
              sizes="100vw"
              alt=""
              className="stage-art"
              eager
              fallback={<span className="stage-art is-blank" />}
            />
          ) : (
            <span className="stage-art is-blank" />
          )}
        </div>
        <div className="stage-copy">
          <h1 id="page-title" tabIndex={-1}>
            {name}
          </h1>
          <p className="stage-story">{regionStory(selected)}</p>
          <RegionFacts group={selected} guidesDone={total > 0 ? `${done} of ${total}` : null} />
          {upHere[0] ? <HeroNext item={upHere[0]} onSet={guides.onSet} readOnly={guides.readOnly} /> : null}
        </div>
        <RegionRail groups={rail} selectedId={selected.region.id} onSelect={setPicked} manifest={manifest} />
      </section>

      <div className="explore-tools">
        <SyncLine exploration={exploration} tz={tz} />
        {split.finished.length > 0 ? (
          <label className="toggle">
            <input type="checkbox" checked={showFinished} onChange={(e) => setShowFinished(e.target.checked)} />
            <span>Show the {split.finished.length} at 100%</span>
          </label>
        ) : null}
      </div>

      <div className="explore-columns">
        <AreaSection group={selected} manifest={manifest} />
        {upHere.length > 1 ? (
          <section className="explore-section" aria-labelledby="after-heading">
            <div className="explore-head">
              <h2 id="after-heading">After that</h2>
            </div>
            <NextUpList items={upHere.slice(1)} onSet={guides.onSet} readOnly={guides.readOnly} />
          </section>
        ) : null}
      </div>

      <GuideLibrary guides={guides} matches={matches} region={name} />
      <Collected exploration={exploration} />
    </div>
  );
}
