import { useId, useMemo, useState } from "react";
import type { MaterialSnapshot } from "../types/snapshot.ts";
import { sanitizeHttpUrl } from "../lib/elements.ts";
import { formatInTimeZone } from "../lib/time.ts";

export interface MaterialsPanelProps {
  materials: MaterialSnapshot[];
  localTz: string;
}

function formatFarmDays(farmDays: readonly string[]): string {
  if (farmDays.length === 0) return "Event / None";
  if (farmDays.length === 7) return "Daily";
  return farmDays.join(", ");
}

export function sortMaterials(
  materials: readonly MaterialSnapshot[],
): MaterialSnapshot[] {
  return [...materials].sort((a, b) => {
    if (a.short_by === null && b.short_by !== null) return 1;
    if (a.short_by !== null && b.short_by === null) return -1;
    if (
      a.short_by !== null &&
      b.short_by !== null &&
      a.short_by !== b.short_by
    ) {
      return b.short_by - a.short_by;
    }
    const typeCmp = a.type.localeCompare(b.type);
    if (typeCmp !== 0) return typeCmp;
    return a.name.localeCompare(b.name);
  });
}

export function MaterialsPanel({ materials, localTz }: MaterialsPanelProps) {
  const [showAll, setShowAll] = useState(false);
  const [query, setQuery] = useState("");
  const [typeFilter, setTypeFilter] = useState("All");

  const searchId = useId();
  const typeId = useId();
  const showAllId = useId();

  const materialTypes = useMemo(() => {
    const set = new Set<string>();
    for (const mat of materials) {
      if (mat.type) set.add(mat.type);
    }
    return ["All", ...Array.from(set).sort()];
  }, [materials]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    const matched = materials.filter((mat) => {
      if (!showAll && (mat.short_by === null || mat.short_by <= 0)) {
        return false;
      }
      if (typeFilter !== "All" && mat.type !== typeFilter) {
        return false;
      }
      if (q) {
        const hay = `${mat.name} ${mat.type} ${mat.source} ${mat.region ?? ""}`
          .toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
    return sortMaterials(matched);
  }, [materials, showAll, typeFilter, query]);

  return (
    <section className="panel" aria-labelledby="materials-heading">
      <div className="panel-header">
        <h2 id="materials-heading">
          Materials Tracker ({filtered.length} / {materials.length})
        </h2>
      </div>

      <div role="search">
        <div className="filter-bar">
          <div className="control-group">
            <label htmlFor={searchId}>Search materials</label>
            <input
              id={searchId}
              type="search"
              className="input-field"
              placeholder="Name, domain, region..."
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </div>

          <div className="control-group">
            <label htmlFor={typeId}>Category</label>
            <select
              id={typeId}
              className="select-field"
              value={typeFilter}
              onChange={(e) => setTypeFilter(e.target.value)}
            >
              {materialTypes.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
          </div>

          <label htmlFor={showAllId} className="control-row">
            <input
              id={showAllId}
              type="checkbox"
              checked={showAll}
              onChange={(e) => setShowAll(e.target.checked)}
            />
            <span>Show all (including 0 short)</span>
          </label>
        </div>
      </div>

      {filtered.length === 0 ? (
        <p className="hint-text">No materials match the current filter.</p>
      ) : (
        <div
          tabIndex={0}
          role="region"
          aria-labelledby="materials-table-caption"
          className="table-wrapper"
        >
          <table className="data-table">
            <caption id="materials-table-caption">
              Material shortages, farm schedule, and Teyvat map references
            </caption>
            <thead>
              <tr>
                <th scope="col">Material</th>
                <th scope="col">Type</th>
                <th scope="col">Source</th>
                <th scope="col">Farm Days</th>
                <th scope="col">Resin</th>
                <th scope="col">Short By</th>
                <th scope="col">Respawn / Map</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((mat) => {
                const safeMapUrl = sanitizeHttpUrl(mat.map_link);
                return (
                  <tr key={mat.page_id || `${mat.item_id ?? "none"}-${mat.name}`}>
                    <th scope="row">{mat.name}</th>
                    <td data-label="Type">{mat.type}</td>
                    <td data-label="Source">
                      {mat.source || "—"}
                      {mat.region ? ` (${mat.region})` : ""}
                    </td>
                    <td data-label="Farm Days">
                      {formatFarmDays(mat.farm_days)}
                    </td>
                    <td data-label="Resin">
                      {mat.resin_cost !== null ? `${mat.resin_cost}` : "0"}
                    </td>
                    <td data-label="Short By">
                      {mat.short_by !== null ? mat.short_by : "—"}
                    </td>
                    <td data-label="Respawn / Map">
                      <div>
                        {mat.back_at
                          ? `Back ${formatInTimeZone(mat.back_at, localTz)}`
                          : ""}
                      </div>
                      {safeMapUrl ? (
                        <a
                          href={safeMapUrl}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="external-link"
                        >
                          Map ({mat.name})
                        </a>
                      ) : !mat.back_at ? (
                        "—"
                      ) : null}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
