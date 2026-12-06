import { useMemo, useState } from "react";
import type {
  CharacterEntrySnapshot,
  TeamSnapshot,
} from "../types/snapshot.ts";
import { getCharacterInitials, sanitizeHttpUrl } from "../lib/elements.ts";

export interface TeamsDashboardProps {
  teams: TeamSnapshot[];
  characters: CharacterEntrySnapshot[];
}

function SlotAvatar({
  name,
  iconUrl,
}: {
  name: string;
  iconUrl: string | null;
}) {
  const [broken, setBroken] = useState(false);
  const safeUrl = sanitizeHttpUrl(iconUrl);

  return (
    <div className="avatar-frame is-small">
      {safeUrl && !broken ? (
        <img
          src={safeUrl}
          alt={name}
          className="avatar-img"
          loading="lazy"
          referrerPolicy="no-referrer"
          onError={() => setBroken(true)}
        />
      ) : (
        <span aria-label={name}>{getCharacterInitials(name)}</span>
      )}
    </div>
  );
}

export function sortTeams(teams: TeamSnapshot[]): TeamSnapshot[] {
  return [...teams].sort((a, b) => {
    if (a.active !== b.active) {
      return a.active ? -1 : 1;
    }
    const rankA = a.meta_rank ?? Number.MAX_SAFE_INTEGER;
    const rankB = b.meta_rank ?? Number.MAX_SAFE_INTEGER;
    if (rankA !== rankB) {
      return rankA - rankB;
    }
    return a.name.localeCompare(b.name);
  });
}

export function TeamsDashboard({ teams, characters }: TeamsDashboardProps) {
  const sortedTeams = useMemo(() => sortTeams(teams), [teams]);

  const charIconLookup = useMemo(() => {
    const byId = new Map<number, string | null>();
    const byName = new Map<string, string | null>();
    for (const char of characters) {
      const icon = char.icon ?? char.roster?.icon ?? null;
      if (char.hoyo_id !== null) {
        byId.set(char.hoyo_id, icon);
      }
      byName.set(char.name.trim().toLowerCase(), icon);
    }
    return { byId, byName };
  }, [characters]);

  const resolveIcon = (hoyoId: number | null, name: string | null): string | null => {
    if (hoyoId !== null && charIconLookup.byId.has(hoyoId)) {
      return charIconLookup.byId.get(hoyoId) ?? null;
    }
    if (name) {
      return charIconLookup.byName.get(name.trim().toLowerCase()) ?? null;
    }
    return null;
  };

  return (
    <section className="panel" aria-labelledby="teams-heading">
      <div className="panel-header">
        <h2 id="teams-heading">Meta Teams ({sortedTeams.length})</h2>
      </div>

      {sortedTeams.length === 0 ? (
        <p className="hint-text">No teams present in this snapshot.</p>
      ) : (
        <div className="step-list">
          {sortedTeams.map((team) => {
            const teamKey = team.key || team.page_id || team.name;
            return (
              <article key={teamKey} className="team-card">
                <div className="topbar-main">
                  <div>
                    <div className="pill-row">
                      <h3 style={{ margin: 0 }}>{team.name}</h3>
                      <span
                        className={`pill ${team.active ? "pill-ok" : ""}`}
                      >
                        {team.active ? "Active" : "Bench"}
                      </span>
                      {team.meta_rank !== null ? (
                        <span className="pill">Rank #{team.meta_rank}</span>
                      ) : null}
                      {team.mode ? (
                        <span className="pill">{team.mode}</span>
                      ) : null}
                      {team.archetype ? (
                        <span className="pill">{team.archetype}</span>
                      ) : null}
                      {team.usage_pct !== null ? (
                        <span className="pill">
                          {team.usage_pct.toFixed(1)}% usage
                        </span>
                      ) : null}
                    </div>
                    {team.notes ? (
                      <p className="hint-text" style={{ marginTop: "0.35rem" }}>
                        {team.notes}
                      </p>
                    ) : null}
                  </div>

                  {team.readiness_pct !== null ? (
                    <div style={{ minInlineSize: "150px" }}>
                      <div className="hint-text">
                        Readiness: <strong>{team.readiness_pct}%</strong>
                      </div>
                      <progress
                        value={team.readiness_pct}
                        max={100}
                        aria-label={`${team.name} readiness`}
                      />
                    </div>
                  ) : null}
                </div>

                {team.slots.length > 0 ? (
                  <div className="team-slots-grid">
                    {team.slots.map((slot) => {
                      const isMissing = slot.assigned_character === null;
                      const displayName =
                        slot.assigned_character ?? slot.requested_character;
                      const iconUrl = isMissing
                        ? null
                        : resolveIcon(
                            slot.assigned_hoyo_id,
                            slot.assigned_character,
                          );

                      return (
                        <div
                          key={`${teamKey}-slot-${slot.slot_index}`}
                          className={`slot-card ${isMissing ? "is-missing" : ""}`}
                        >
                          <SlotAvatar name={displayName} iconUrl={iconUrl} />
                          <div>
                            <strong>
                              {isMissing
                                ? `Missing: ${slot.requested_character}`
                                : displayName}
                            </strong>
                            <div className="pill-row">
                              <span className="pill">{slot.role}</span>
                              <span className="pill">
                                {slot.required ? "Required" : "Flex"}
                              </span>
                              {slot.is_substitute ? (
                                <span className="pill pill-warn">
                                  Sub for {slot.requested_character}
                                </span>
                              ) : null}
                            </div>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                ) : (
                  <div className="team-slots-grid">
                    {team.members.map((member, idx) => {
                      const memberName = member.name || "Unknown Member";
                      const iconUrl = resolveIcon(member.hoyo_id, member.name);
                      return (
                        <div
                          key={`${teamKey}-member-${member.page_id ?? member.hoyo_id ?? idx}`}
                          className="slot-card"
                        >
                          <SlotAvatar name={memberName} iconUrl={iconUrl} />
                          <div>
                            <strong>{memberName}</strong>
                            <div className="hint-text">Team Member</div>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}
