import { useState } from "react";
import type {
  CharacterEntrySnapshot,
  CharacterStatSnapshot,
} from "../types/snapshot.ts";
import {
  formatRarityStars,
  getCharacterInitials,
  getElementStyle,
  sanitizeHttpUrl,
} from "../lib/elements.ts";

const STAT_PRIORITY_ORDER = [
  "Energy Recharge",
  "Elemental Mastery",
  "CRIT Rate",
  "CRIT DMG",
  "Max HP",
  "ATK",
  "DEF",
] as const;

function parseStatNumericValue(raw: string | null | undefined): number {
  if (!raw) return 0;
  const cleaned = raw.replace(/[,%\s]/g, "");
  if (!cleaned) return 0;
  const parsed = Number(cleaned);
  return Number.isFinite(parsed) ? parsed : 0;
}

export function selectDisplayStats(
  stats: readonly CharacterStatSnapshot[],
): CharacterStatSnapshot[] {
  const nonZero = stats.filter(
    (stat) => Math.abs(parseStatNumericValue(stat.final)) > 0,
  );
  const picked: CharacterStatSnapshot[] = [];
  const usedNames = new Set<string>();

  for (const name of STAT_PRIORITY_ORDER) {
    const match = nonZero.find(
      (stat) => stat.name === name && !usedNames.has(stat.name),
    );
    if (match) {
      picked.push(match);
      usedNames.add(match.name);
    }
  }

  for (const stat of nonZero) {
    if (!usedNames.has(stat.name) && /\bDMG Bonus$/i.test(stat.name)) {
      picked.push(stat);
      usedNames.add(stat.name);
    }
  }

  if (picked.length === 0 && nonZero.length > 0) {
    return nonZero.slice(0, 6);
  }

  return picked.slice(0, 6);
}

export interface CharacterCardProps {
  character: CharacterEntrySnapshot;
}

export function CharacterCard({ character }: CharacterCardProps) {
  const [avatarBroken, setAvatarBroken] = useState(false);
  const [coverBroken, setCoverBroken] = useState(false);

  const roster = character.roster;
  const rec = character.recommendation;
  const elementStyle = getElementStyle(roster?.element);
  const safeAvatarUrl = sanitizeHttpUrl(character.icon ?? roster?.icon);
  const safeCoverUrl = sanitizeHttpUrl(
    character.cover ?? roster?.display_image,
  );

  const buildStatus =
    character.build_status ?? rec?.build_status ?? (character.building ? "Building" : "Unassigned");
  const recommendedSet =
    character.recommended_set || rec?.recommended_set || "—";
  const buildCheck = character.build_check || rec?.build_check || "—";

  const talentsText = roster?.talents
    ? `${roster.talents.normal}/${roster.talents.skill}/${roster.talents.burst}`
    : "—";
  const targetTalentsText = rec?.target_talents
    ? `${rec.target_talents.normal ?? "—"}/${rec.target_talents.skill ?? "—"}/${rec.target_talents.burst ?? "—"}`
    : null;
  const readinessPct =
    rec && Number.isFinite(rec.readiness_score)
      ? Math.min(100, Math.max(0, Math.round(rec.readiness_score * 100)))
      : null;
  const displayStats = roster ? selectDisplayStats(roster.stats) : [];

  return (
    <article className={`char-card ${elementStyle.badgeClass}`}>
      {safeCoverUrl && !coverBroken ? (
        <img
          src={safeCoverUrl}
          alt=""
          className="char-cover"
          loading="lazy"
          referrerPolicy="no-referrer"
          onError={() => setCoverBroken(true)}
        />
      ) : null}

      <div className="char-body">
        <div className="char-header">
          <div className="avatar-frame">
            {safeAvatarUrl && !avatarBroken ? (
              <img
                src={safeAvatarUrl}
                alt={character.name}
                className="avatar-img"
                loading="lazy"
                referrerPolicy="no-referrer"
                onError={() => setAvatarBroken(true)}
              />
            ) : (
              <span aria-label={character.name}>
                {getCharacterInitials(character.name)}
              </span>
            )}
          </div>

          <div className="char-title-block">
            <h3>{character.name}</h3>
            <div className="pill-row">
              <span className="pill">
                <span aria-hidden="true">{elementStyle.symbol}</span>
                <span>{elementStyle.label}</span>
              </span>
              {roster ? (
                <>
                  <span className="pill">
                    Lv {roster.level} · C{roster.constellation}
                  </span>
                  {roster.rarity ? (
                    <span className="pill">
                      {formatRarityStars(roster.rarity)}
                    </span>
                  ) : null}
                </>
              ) : (
                <span className="pill">No roster sync</span>
              )}
            </div>
          </div>
        </div>

        <div className="pill-row">
          <span
            className={`pill ${
              buildStatus === "Ready"
                ? "pill-ok"
                : buildStatus === "Building" || buildStatus === "Needs Artifacts"
                  ? "pill-warn"
                  : ""
            }`}
          >
            {buildStatus}
          </span>
          {rec?.meta_tier ? (
            <span className="pill">Tier {rec.meta_tier}</span>
          ) : null}
          {rec?.meta_role ? <span className="pill">{rec.meta_role}</span> : null}
          {character.priority !== null ? (
            <span className="pill">Priority #{character.priority}</span>
          ) : null}
        </div>

        {readinessPct !== null ? (
          <div>
            <div className="hint-text">
              Readiness: <strong>{readinessPct}%</strong>
            </div>
            <progress
              value={readinessPct}
              max={100}
              aria-label={`${character.name} readiness`}
            />
          </div>
        ) : null}

        <dl className="char-kv-grid">
          <div>
            <dt>Equipped Weapon</dt>
            <dd>{roster ? roster.weapon.label || roster.weapon.name : "—"}</dd>
          </div>
          <div>
            <dt>Target Weapon</dt>
            <dd>{rec?.weapon_target || "—"}</dd>
          </div>
          <div>
            <dt>Talents</dt>
            <dd>
              {talentsText}
              {targetTalentsText ? ` → ${targetTalentsText}` : ""}
            </dd>
          </div>
          <div>
            <dt>Equipped Set</dt>
            <dd>{roster?.equipped_set_summary || "—"}</dd>
          </div>
          <div>
            <dt>Recommended Set</dt>
            <dd>{recommendedSet}</dd>
          </div>
          <div>
            <dt>Build Check</dt>
            <dd>{buildCheck}</dd>
          </div>
        </dl>

        {roster && roster.talent_icons.length > 0 ? (
          <div className="talent-icons-row" aria-label="Talent icons">
            {roster.talent_icons.map((rawIcon, idx) => {
              const safeTalentUrl = sanitizeHttpUrl(rawIcon);
              if (!safeTalentUrl) return null;
              return (
                <img
                  key={`${idx}-${safeTalentUrl}`}
                  src={safeTalentUrl}
                  alt=""
                  className="talent-icon"
                  loading="lazy"
                  referrerPolicy="no-referrer"
                  onError={(e) => {
                    e.currentTarget.style.display = "none";
                  }}
                />
              );
            })}
          </div>
        ) : null}

        {displayStats.length > 0 ? (
          <div className="pill-row">
            {displayStats.map((stat) => (
              <span key={stat.name} className="pill">
                {stat.name}: {stat.final}
              </span>
            ))}
          </div>
        ) : null}

        {roster && roster.artifacts.length > 0 ? (
          <details className="artifact-details">
            <summary>
              Artifacts ({roster.artifacts.length} equipped)
            </summary>
            <ul className="artifact-list">
              {roster.artifacts.map((art) => (
                <li key={art.id} className="artifact-item">
                  <div>
                    <strong>
                      {art.slot}: {art.name}
                    </strong>{" "}
                    (+{art.level} · {art.set_name})
                  </div>
                  <div className="hint-text">
                    Main: {art.main_stat.name} {art.main_stat.value}
                  </div>
                  {art.sub_stats.length > 0 ? (
                    <div className="hint-text">
                      Subs:{" "}
                      {art.sub_stats
                        .map((sub) => `${sub.name} ${sub.value}`)
                        .join(" · ")}
                    </div>
                  ) : null}
                </li>
              ))}
            </ul>
          </details>
        ) : null}
      </div>
    </article>
  );
}
