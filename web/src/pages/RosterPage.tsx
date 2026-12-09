import { useId, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router";
import type { CharacterEntrySnapshot } from "../types/snapshot.ts";
import { usePlanner } from "../app/PlannerData.tsx";
import { useScene } from "../app/Shell.tsx";
import { Constellation, elementVar, Img } from "../components/Art.tsx";
import {
  characterArt,
  characterKey,
  focusCharacter,
  readinessPct,
} from "../lib/derive.ts";
import { ELEMENT_OPTIONS, getCharacterInitials } from "../lib/elements.ts";
import { charArtStyle, claimCharArt } from "../lib/transitions.ts";

type View = "building" | "all";

function sortRoster(chars: readonly CharacterEntrySnapshot[]): CharacterEntrySnapshot[] {
  return [...chars].sort((a, b) => {
    if (a.building !== b.building) return a.building ? -1 : 1;
    if (a.building && b.building) {
      return (a.priority ?? 99) - (b.priority ?? 99);
    }
    const ra = a.roster?.rarity ?? 0;
    const rb = b.roster?.rarity ?? 0;
    if (ra !== rb) return rb - ra;
    return (b.roster?.level ?? 0) - (a.roster?.level ?? 0) || a.name.localeCompare(b.name);
  });
}

function RosterTile({ char }: { char: CharacterEntrySnapshot }) {
  const art = characterArt(char);
  const key = characterKey(char);
  const pct = readinessPct(char);
  const roster = char.roster;
  return (
    <li>
      <Link
        to={`/roster/${key}`}
        className={`tile rarity-${roster?.rarity ?? 4}`}
        style={elementVar(roster?.element)}
        viewTransition
        onClick={(e) => claimCharArt(e.currentTarget.querySelector("[data-char-art]"))}
      >
        <span className="tile-art" data-char-art style={charArtStyle(key)}>
          <Img
            src={art.cutout ?? art.avatar}
            alt=""
            className={art.cutout ? "tile-cutout" : "tile-avatar"}
            fallback={<span className="tile-initials">{getCharacterInitials(char.name)}</span>}
          />
        </span>
        {char.building && char.priority !== null ? (
          <span className="tile-priority" aria-label={`Build priority ${char.priority}`}>
            {char.priority}
          </span>
        ) : null}
        <span className="tile-info">
          <span className="tile-name">{char.name}</span>
          <span className="tile-meta">
            {roster ? <span className="num">Lv {roster.level}</span> : null}
            {roster ? <Constellation level={roster.constellation} /> : null}
          </span>
          {char.building && pct !== null ? (
            <span className="tile-ready" aria-label={`${pct}% ready`}>
              <span style={{ inlineSize: `${pct}%` }} />
            </span>
          ) : null}
        </span>
      </Link>
    </li>
  );
}

export function RosterPage() {
  const { characters } = usePlanner();
  useScene(focusCharacter(characters));
  const [params, setParams] = useSearchParams();
  const view: View = params.get("view") === "all" ? "all" : "building";
  const element = params.get("element") ?? "All";
  const [query, setQuery] = useState("");
  const searchId = useId();

  const buildingCount = characters.filter((c) => c.building).length;
  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    return sortRoster(
      characters.filter((c) => {
        if (view === "building" && !c.building) return false;
        if (element !== "All" && (c.roster?.element ?? "").toLowerCase() !== element.toLowerCase()) {
          return false;
        }
        if (q && !`${c.name} ${c.roster?.weapon.name ?? ""}`.toLowerCase().includes(q)) return false;
        return true;
      }),
    );
  }, [characters, view, element, query]);

  function update(next: Partial<{ view: View; element: string }>) {
    const merged = new URLSearchParams(params);
    if (next.view) {
      if (next.view === "all") merged.set("view", "all");
      else merged.delete("view");
    }
    if (next.element) {
      if (next.element === "All") merged.delete("element");
      else merged.set("element", next.element);
    }
    setParams(merged, { replace: true });
  }

  return (
    <div className="roster">
      <header className="page-head">
        <h1 id="page-title" tabIndex={-1}>
          Roster
        </h1>
        <p className="muted">
          {buildingCount} in progress out of {characters.length} characters.
        </p>
      </header>

      <div className="roster-controls" role="search">
        <div className="segmented" role="group" aria-label="Which characters">
          <button type="button" aria-pressed={view === "building"} onClick={() => update({ view: "building" })}>
            Building
          </button>
          <button type="button" aria-pressed={view === "all"} onClick={() => update({ view: "all" })}>
            Everyone
          </button>
        </div>
        <div className="element-filter" role="group" aria-label="Element">
          {["All", ...ELEMENT_OPTIONS].map((el) => (
            <button
              key={el}
              type="button"
              aria-pressed={element === el}
              style={el === "All" ? undefined : elementVar(el)}
              onClick={() => update({ element: el })}
            >
              {el === "All" ? "All" : <span className="element-gem" aria-hidden="true" />}
              {el === "All" ? null : <span className="visually-hidden">{el}</span>}
            </button>
          ))}
        </div>
        <label htmlFor={searchId} className="visually-hidden">
          Search characters
        </label>
        <input
          id={searchId}
          type="search"
          className="field"
          placeholder="Search by name or weapon"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
      </div>

      {shown.length === 0 ? (
        <p className="empty">
          No one matches.{" "}
          <button type="button" className="link-button" onClick={() => { setQuery(""); update({ view: "all", element: "All" }); }}>
            Show everyone
          </button>
        </p>
      ) : (
        <ul className="tile-grid">
          {shown.map((char) => (
            <RosterTile key={char.page_id ?? characterKey(char)} char={char} />
          ))}
        </ul>
      )}
    </div>
  );
}
