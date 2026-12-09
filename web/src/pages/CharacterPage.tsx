import { useEffect, useMemo } from "react";
import { Link, useParams } from "react-router";
import type {
  ArtifactSnapshot,
  CharacterEntrySnapshot,
  CharacterStatSnapshot,
} from "../types/snapshot.ts";
import { usePlanner } from "../app/PlannerData.tsx";
import { useScene } from "../app/Shell.tsx";
import { Avatar, Constellation, ElementMark, elementVar, Img, Rarity } from "../components/Art.tsx";
import { BuildSettingsPanel } from "../components/BuildSettings.tsx";
import { Icon } from "../components/Icon.tsx";
import {
  characterArt,
  characterKey,
  describeCheck,
  parseBuildCheck,
  withMatchedSet,
  readinessPct,
  sortTeamsForDisplay,
  type CheckItem,
} from "../lib/derive.ts";
import { getCharacterInitials } from "../lib/elements.ts";
import { itemKeyOf } from "../lib/materialKey.ts";
import { purposeLabels, purposesFor } from "../lib/reasons.ts";
import { CHAR_ART_NAME, rememberViewedCharacter } from "../lib/transitions.ts";

const TALENT_LABELS = ["Normal attack", "Skill", "Burst"] as const;
const TALENT_KEYS = ["normal", "skill", "burst"] as const;

const SLOT_ORDER = ["Flower of Life", "Plume of Death", "Sands of Eon", "Goblet of Eonothem", "Circlet of Logos"];
const SLOT_SHORT: Record<string, string> = {
  "Flower of Life": "Flower",
  "Plume of Death": "Plume",
  "Sands of Eon": "Sands",
  "Goblet of Eonothem": "Goblet",
  "Circlet of Logos": "Circlet",
};

const KEY_STATS = ["Max HP", "ATK", "DEF", "Elemental Mastery", "CRIT Rate", "CRIT DMG", "Energy Recharge"];

function pickStats(stats: readonly CharacterStatSnapshot[]): CharacterStatSnapshot[] {
  const byName = new Map(stats.map((s) => [s.name, s]));
  const out: CharacterStatSnapshot[] = [];
  for (const name of KEY_STATS) {
    const stat = byName.get(name);
    if (stat) out.push(stat);
  }
  const bonus = stats
    .filter((s) => /DMG Bonus$/.test(s.name) && parseFloat(s.final) > 0)
    .sort((a, b) => parseFloat(b.final) - parseFloat(a.final))[0];
  if (bonus) out.push(bonus);
  return out;
}

function remainingWork(char: CharacterEntrySnapshot): CheckItem[] {
  const items: CheckItem[] = [];
  const roster = char.roster;
  const rec = char.recommendation;
  if (roster && rec?.target_level && roster.level < rec.target_level) {
    items.push({ label: "Level", ok: false, current: roster.level, target: rec.target_level });
  }
  if (roster?.talents && rec) {
    TALENT_KEYS.forEach((key, i) => {
      const target = rec.target_talents[key];
      const current = roster.talents?.[key] ?? 0;
      if (target !== null && current < target) {
        items.push({ label: TALENT_LABELS[i], ok: false, current, target });
      }
    });
  }
  if (rec && !rec.weapon_level_ready && roster) {
    items.push({ label: "Weapon level", ok: false, current: roster.weapon.level, target: 90 });
  }
  const checks = withMatchedSet(
    parseBuildCheck(char.build_check || rec?.build_check),
    rec?.matched_set,
    rec?.recommended_set || char.recommended_set,
  );
  return [...items, ...checks];
}

function CheckRow({ item }: { item: CheckItem }) {
  const pct =
    item.current !== undefined && item.target
      ? Math.max(0, Math.min(100, (item.current / item.target) * 100))
      : null;
  return (
    <li className={`check${item.ok ? " is-ok" : ""}`}>
      <span className="check-mark" aria-hidden="true">
        {item.ok ? <Icon name="check" width={14} height={14} /> : null}
      </span>
      <span className="check-text">
        {describeCheck(item)}
        <span className="visually-hidden">{item.ok ? ", done" : ", to do"}</span>
      </span>
      {pct !== null && !item.ok ? (
        <span className="check-bar" aria-hidden="true">
          <span style={{ inlineSize: `${pct}%` }} />
        </span>
      ) : null}
    </li>
  );
}

function ArtifactSlot({ art }: { art: ArtifactSnapshot | undefined; slot: string }) {
  return (
    <li className={`artifact${art ? "" : " is-empty"}`}>
      {art ? (
        <>
          <div className="artifact-head">
            <span className={`artifact-icon rarity-${art.rarity}`}>
              <Img src={art.icon} alt="" />
            </span>
            <div>
              <p className="artifact-main">
                {art.main_stat.name} <span className="num">{art.main_stat.value}</span>
              </p>
              <p className="muted artifact-set">
                {art.set_name}, +{art.level}
              </p>
            </div>
          </div>
          <ul className="substats">
            {art.sub_stats.map((sub) => (
              <li key={sub.name}>
                <span>{sub.name}</span>
                <span className="num">{sub.value}</span>
                <span className="rolls" aria-label={`${sub.rolls} upgrade rolls`}>
                  {Array.from({ length: Math.min(5, sub.rolls) }, (_, i) => (
                    <i key={i} />
                  ))}
                </span>
              </li>
            ))}
          </ul>
        </>
      ) : (
        <p className="muted">Empty</p>
      )}
    </li>
  );
}

export function CharacterPage() {
  const { charKey = "" } = useParams();
  const { characters, snapshot, index } = usePlanner();
  const char = useMemo(
    () => characters.find((c) => characterKey(c) === charKey) ?? null,
    [characters, charKey],
  );
  useScene(char);
  useEffect(() => {
    if (char) rememberViewedCharacter(charKey);
  }, [char, charKey]);

  if (!char) {
    return (
      <section className="page-state">
        <h1 id="page-title" tabIndex={-1}>
          That character isn't on your roster
        </h1>
        <Link to="/roster" className="button">
          Back to the roster
        </Link>
      </section>
    );
  }

  const art = characterArt(char);
  const roster = char.roster;
  const rec = char.recommendation;
  const pct = readinessPct(char);
  const work = remainingWork(char);
  const todo = work.filter((w) => !w.ok);
  const done = work.filter((w) => w.ok);
  const artifactsBySlot = new Map((roster?.artifacts ?? []).map((a) => [a.slot, a]));
  const teams = sortTeamsForDisplay(
    (snapshot?.teams ?? []).filter((t) =>
      t.members.some((m) => m.name === char.name || (m.hoyo_id !== null && m.hoyo_id === char.hoyo_id)),
    ),
  );
  const runs = (snapshot?.resin_plan.steps ?? []).filter((s) => s.characters.includes(char.name));
  const pickups = (snapshot?.resin_plan.overworld_tasks ?? []).filter((t) => t.characters.includes(char.name));
  const needs = char.needs ?? [];
  const iconByKey = new Map((snapshot?.materials ?? []).map((m) => [itemKeyOf(m), m.icon]));

  return (
    <article className="dossier" style={elementVar(roster?.element)}>
      <div className="dossier-art">
        <span className="dossier-art-frame" style={{ viewTransitionName: CHAR_ART_NAME }}>
          <Img
            src={art.cutout ?? art.avatar}
            alt={`${char.name} artwork`}
            className={art.cutout ? "dossier-cutout" : "dossier-avatar"}
            eager
            fallback={<span className="tile-initials">{getCharacterInitials(char.name)}</span>}
          />
        </span>
      </div>

      <div className="dossier-body">
        <Link to="/roster" className="back-link" viewTransition>
          <Icon name="back" width={18} height={18} />
          Roster
        </Link>

        <header className="dossier-head">
          <h1 id="page-title" tabIndex={-1}>
            {char.name}
          </h1>
          <div className="dossier-tags">
            <ElementMark element={roster?.element} />
            {roster ? <span>{roster.weapon_type}</span> : null}
            <Rarity value={roster?.rarity} />
          </div>
          {roster ? (
            <div className="dossier-level">
              <span>
                Level <span className="num">{roster.level}</span>
                {rec?.target_level ? <span className="muted"> of {rec.target_level}</span> : null}
              </span>
              <span className="dossier-cons">
                <Constellation level={roster.constellation} />
                <span className="muted">C{roster.constellation}</span>
              </span>
            </div>
          ) : (
            <p className="muted">This character hasn't been synced from HoYoLAB yet.</p>
          )}
        </header>

        <section className="panel" aria-labelledby="status-heading">
          <div className="panel-title-row">
            <h2 id="status-heading">
              {char.building
                ? todo.length === 0
                  ? "Build complete"
                  : `${todo.length} thing${todo.length === 1 ? "" : "s"} left`
                : "Not being built"}
            </h2>
            {pct !== null ? <span className="ready-figure num">{pct}%</span> : null}
          </div>
          <p className="muted status-line">
            {[
              char.build_status,
              char.building && char.priority !== null ? `priority ${char.priority}` : null,
              rec?.meta_tier ? `${rec.meta_tier} tier ${rec.meta_role ?? ""}`.trim() : null,
            ]
              .filter(Boolean)
              .join(", ")}
          </p>
          {todo.length > 0 ? (
            <ul className="checklist">
              {todo.map((item, i) => (
                <CheckRow key={`todo-${i}`} item={item} />
              ))}
            </ul>
          ) : null}
          {done.length > 0 ? (
            <ul className="checklist is-done">
              {done.map((item, i) => (
                <CheckRow key={`done-${i}`} item={item} />
              ))}
            </ul>
          ) : null}
          {rec?.recommended_set ? (
            <p className="recommend">
              <span className="muted">
                {rec.matched_set && rec.matched_set !== rec.recommended_set
                  ? "Best in slot"
                  : "Recommended set"}
              </span>{" "}
              {rec.recommended_set}
            </p>
          ) : null}
        </section>

        <BuildSettingsPanel char={char} />

        {roster?.talents ? (
          <section className="panel" aria-labelledby="talents-heading">
            <h2 id="talents-heading">Talents</h2>
            <ul className="talents">
              {TALENT_KEYS.map((key, i) => {
                const current = roster.talents?.[key] ?? 0;
                const target = rec?.target_talents[key] ?? null;
                const reached = target === null || current >= target;
                return (
                  <li key={key} className={reached ? "is-reached" : undefined}>
                    <span className="talent-icon">
                      <Img src={roster.talent_icons[i]} alt="" />
                    </span>
                    <span className="talent-name">{TALENT_LABELS[i]}</span>
                    <span className="talent-level num">
                      {current}
                      {target !== null && !reached ? <span className="muted"> → {target}</span> : null}
                    </span>
                  </li>
                );
              })}
            </ul>
          </section>
        ) : null}

        {roster ? (
          <section className="panel" aria-labelledby="weapon-heading">
            <h2 id="weapon-heading">Weapon</h2>
            <div className="weapon">
              <span className={`weapon-icon rarity-${roster.weapon.rarity}`}>
                <Img src={roster.weapon.icon} alt="" />
              </span>
              <div>
                <p className="weapon-name">{roster.weapon.name}</p>
                <p className="muted">
                  Level <span className="num">{roster.weapon.level}</span>, refinement{" "}
                  <span className="num">{roster.weapon.refinement}</span>
                </p>
              </div>
            </div>
            {rec && rec.valid_weapons.length > 0 && !rec.valid_weapons.some((w) => w.name === roster.weapon.name) ? (
              <p className="muted weapon-note">
                Your {roster.weapon.name} isn't one of the meta picks below. Auto-pilot levels the weapon you
                have, so switch to one of these if you own it.
              </p>
            ) : null}
            {rec && rec.valid_weapons.length > 0 ? (
              <ol className="weapon-options">
                {rec.valid_weapons.slice(0, 4).map((w) => (
                  <li key={w.name} className={w.name === roster.weapon.name ? "is-equipped" : undefined}>
                    <span>{w.name}</span>
                    <Rarity value={w.rarity} />
                    {w.name === roster.weapon.name ? <span className="muted">equipped</span> : null}
                  </li>
                ))}
              </ol>
            ) : null}
          </section>
        ) : null}

        {roster ? (
          <section className="panel" aria-labelledby="artifacts-heading">
            <div className="panel-title-row">
              <h2 id="artifacts-heading">Artifacts</h2>
              <span className="muted">{roster.equipped_set_summary || "No set bonus"}</span>
            </div>
            <ul className="artifacts">
              {SLOT_ORDER.map((slot) => (
                <ArtifactSlot key={slot} slot={SLOT_SHORT[slot]} art={artifactsBySlot.get(slot)} />
              ))}
            </ul>
          </section>
        ) : null}

        {roster && roster.stats.length > 0 ? (
          <section className="panel" aria-labelledby="stats-heading">
            <h2 id="stats-heading">Stats</h2>
            <dl className="stats">
              {pickStats(roster.stats).map((stat) => (
                <div key={stat.name}>
                  <dt>{stat.name}</dt>
                  <dd className="num">{stat.final}</dd>
                </div>
              ))}
            </dl>
          </section>
        ) : null}

        {needs.length > 0 ? (
          <section className="panel" aria-labelledby="needs-heading">
            <h2 id="needs-heading">Materials for this build</h2>
            <ul className="mini-list needs-list">
              {needs.map((need) => {
                const short = need.material_short_by ?? 0;
                const forWhat = purposeLabels(need.purposes);
                return (
                  <li key={need.item_key}>
                    <Img src={iconByKey.get(need.item_key) ?? null} alt="" />
                    <span>
                      <span className="need-name">{need.name}</span>
                      <span className="num"> ×{need.quantity.toLocaleString()}</span>
                      {short > 0 ? (
                        <span className="muted"> · short {short.toLocaleString()} overall</span>
                      ) : null}
                      {forWhat.length > 0 ? (
                        <span className="need-for">For {forWhat.join(", ")}</span>
                      ) : null}
                    </span>
                  </li>
                );
              })}
            </ul>
          </section>
        ) : null}

        {runs.length + pickups.length > 0 ? (
          <section className="panel" aria-labelledby="farm-heading">
            <h2 id="farm-heading">Farming today</h2>
            <ul className="mini-list">
              {runs.map((run) => {
                const forWhat = purposesFor(run.reasons, char.name);
                return (
                  <li key={run.key}>
                    <Img src={run.icon} alt="" />
                    <span>
                      {run.source}, {run.runs} run{run.runs === 1 ? "" : "s"}
                      {forWhat.length > 0 ? (
                        <span className="need-for">For {forWhat.join(", ")}</span>
                      ) : null}
                    </span>
                  </li>
                );
              })}
              {pickups.map((p) => {
                const forWhat = purposesFor(p.reasons, char.name);
                return (
                  <li key={itemKeyOf(p)}>
                    <Img src={p.icon} alt="" />
                    <span>
                      {p.name} from {p.source}
                      {forWhat.length > 0 ? (
                        <span className="need-for">For {forWhat.join(", ")}</span>
                      ) : null}
                    </span>
                  </li>
                );
              })}
            </ul>
          </section>
        ) : null}

        {teams.length > 0 ? (
          <section className="panel" aria-labelledby="teams-heading">
            <h2 id="teams-heading">In teams</h2>
            <ul className="mini-teams">
              {teams.slice(0, 6).map((team) => (
                <li key={team.key}>
                  <Link to="/teams" className="mini-team">
                    <span className="mini-team-avatars">
                      {team.members.map((m, i) => (
                        <Avatar
                          key={`${m.hoyo_id ?? i}`}
                          char={index.byId(m.hoyo_id) ?? index.byName(m.name)}
                          name={m.name ?? "Unknown"}
                          size="sm"
                        />
                      ))}
                    </span>
                    <span className="mini-team-name">
                      {team.name}
                      {team.active ? <span className="active-mark">Active</span> : null}
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          </section>
        ) : null}
      </div>
    </article>
  );
}
