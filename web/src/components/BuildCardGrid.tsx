import { useId, useMemo, useState } from "react";
import type { CharacterEntrySnapshot } from "../types/snapshot.ts";
import { ELEMENT_OPTIONS } from "../lib/elements.ts";
import { CharacterCard } from "./CharacterCard.tsx";

export type BuildStatusFilter =
  | "All"
  | "Building"
  | "Needs Artifacts"
  | "Ready"
  | "Queued";

const STATUS_FILTERS: BuildStatusFilter[] = [
  "All",
  "Building",
  "Needs Artifacts",
  "Ready",
  "Queued",
];

export interface BuildCardGridProps {
  characters: CharacterEntrySnapshot[];
}

const BUILD_STATUS_ORDER: Record<string, number> = {
  Building: 0,
  "Needs Artifacts": 1,
  Ready: 2,
  Queued: 3,
};

function buildStatusRank(status: string | null): number {
  if (status === null) return 4;
  return BUILD_STATUS_ORDER[status] ?? 4;
}

export function sortCharacters(
  characters: readonly CharacterEntrySnapshot[],
): CharacterEntrySnapshot[] {
  return [...characters].sort((a, b) => {
    const aBuilding = a.building || a.build_status === "Building";
    const bBuilding = b.building || b.build_status === "Building";
    if (aBuilding !== bBuilding) {
      return aBuilding ? -1 : 1;
    }

    const prioA = a.priority ?? Number.POSITIVE_INFINITY;
    const prioB = b.priority ?? Number.POSITIVE_INFINITY;
    if (prioA !== prioB) {
      return prioA - prioB;
    }

    const rankA = buildStatusRank(a.build_status);
    const rankB = buildStatusRank(b.build_status);
    if (rankA !== rankB) {
      return rankA - rankB;
    }

    return a.name.localeCompare(b.name);
  });
}

export function matchesStatusFilter(
  character: CharacterEntrySnapshot,
  statusFilter: BuildStatusFilter,
): boolean {
  if (statusFilter === "All") {
    return true;
  }
  if (statusFilter === "Building") {
    return (
      character.build_status === "Building" ||
      (character.build_status === null && character.building === true)
    );
  }
  return character.build_status === statusFilter;
}

export function BuildCardGrid({ characters }: BuildCardGridProps) {
  const [statusFilter, setStatusFilter] = useState<BuildStatusFilter>("All");
  const [elementFilter, setElementFilter] = useState<string>("All");
  const [query, setQuery] = useState<string>("");

  const searchId = useId();
  const elementId = useId();

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    const matched = characters.filter((char) => {
      if (!matchesStatusFilter(char, statusFilter)) {
        return false;
      }
      if (elementFilter !== "All") {
        const charElement = char.roster?.element?.trim().toLowerCase() ?? "";
        if (charElement !== elementFilter.toLowerCase()) {
          return false;
        }
      }
      if (q) {
        const hay = [
          char.name,
          char.recommended_set,
          char.build_check,
          char.recommendation?.meta_role ?? "",
          char.roster?.weapon.name ?? "",
        ]
          .join(" ")
          .toLowerCase();
        if (!hay.includes(q)) {
          return false;
        }
      }
      return true;
    });
    return sortCharacters(matched);
  }, [characters, statusFilter, elementFilter, query]);

  return (
    <section className="panel" aria-labelledby="builds-heading">
      <div className="panel-header">
        <h2 id="builds-heading">
          Character Builds ({filtered.length} / {characters.length})
        </h2>
      </div>

      <div role="search">
        <div className="filter-bar">
          <div className="control-group">
            <label htmlFor={searchId}>Search characters</label>
            <input
              id={searchId}
              type="search"
              className="input-field"
              placeholder="Name, set, weapon, role..."
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </div>

          <div className="control-group">
            <label htmlFor={elementId}>Element</label>
            <select
              id={elementId}
              className="select-field"
              value={elementFilter}
              onChange={(e) => setElementFilter(e.target.value)}
            >
              <option value="All">All Elements</option>
              {ELEMENT_OPTIONS.map((el) => (
                <option key={el} value={el}>
                  {el}
                </option>
              ))}
            </select>
          </div>

          <div className="control-group">
            <span>Build Status</span>
            <div className="pill-row" role="group" aria-label="Build status filter">
              {STATUS_FILTERS.map((status) => (
                <button
                  key={status}
                  type="button"
                  className="btn"
                  aria-pressed={statusFilter === status}
                  onClick={() => setStatusFilter(status)}
                >
                  {status}
                </button>
              ))}
            </div>
          </div>
        </div>
      </div>

      {filtered.length === 0 ? (
        <p className="hint-text">No characters match the active filters.</p>
      ) : (
        <div className="cards-grid">
          {filtered.map((char) => (
            <CharacterCard
              key={char.page_id ?? `${char.hoyo_id ?? "none"}-${char.name}`}
              character={char}
            />
          ))}
        </div>
      )}
    </section>
  );
}
