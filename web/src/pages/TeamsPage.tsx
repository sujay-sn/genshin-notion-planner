import { useMemo } from "react";
import { Link } from "react-router";
import type { TeamSnapshot } from "../types/snapshot.ts";
import { usePlanner } from "../app/PlannerData.tsx";
import { useScene } from "../app/Shell.tsx";
import { Avatar, elementVar, Img } from "../components/Art.tsx";
import {
  characterArt,
  characterKey,
  readinessPct,
  sortTeamsForDisplay,
  splitTeamNotes,
  teamBottleneck,
  teamMembers,
  type TeamMemberView,
} from "../lib/derive.ts";
import { getCharacterInitials } from "../lib/elements.ts";

const MODE_LABEL: Record<string, string> = {
  abyss: "Spiral Abyss",
  theater: "Imaginarium Theater",
  stygian: "Stygian Onslaught",
  general: "Overworld",
};

function Portrait({ member, bottleneck }: { member: TeamMemberView; bottleneck: boolean }) {
  const art = characterArt(member.character);
  const pct = member.character ? readinessPct(member.character) : null;
  const body = (
    <>
      <span className="portrait-art">
        <Img
          src={art.cutout ?? art.avatar}
          alt=""
          className={art.cutout ? "portrait-cutout" : "portrait-avatar"}
          fallback={<span className="tile-initials">{getCharacterInitials(member.name)}</span>}
        />
      </span>
      <span className="portrait-info">
        <span className="portrait-name">{member.missing ? `${member.name} (not owned)` : member.name}</span>
        <span className="portrait-role">{member.role}</span>
        {member.substituteFor ? (
          <span className="portrait-sub">Standing in for {member.substituteFor}</span>
        ) : null}
        {bottleneck ? (
          <span className="portrait-flag">{member.missing ? "Missing" : `Slowest build, ${pct ?? 0}%`}</span>
        ) : null}
      </span>
    </>
  );
  const className = `portrait${member.missing ? " is-missing" : ""}${bottleneck ? " is-bottleneck" : ""}`;
  return (
    <li style={elementVar(member.character?.roster?.element)}>
      {member.character ? (
        <Link to={`/roster/${characterKey(member.character)}`} className={className}>
          {body}
        </Link>
      ) : (
        <div className={className}>{body}</div>
      )}
    </li>
  );
}

function ActiveTeam({ team }: { team: TeamSnapshot }) {
  const { index } = usePlanner();
  const members = teamMembers(team, index);
  const bottleneck = teamBottleneck(members);
  const { summary, hints } = splitTeamNotes(team.notes);
  const keyHints = hints.filter((h) => h.startsWith("Key C"));
  return (
    <article className="team-feature" aria-labelledby={`team-${team.key}`}>
      <header className="team-feature-head">
        <div>
          <h2 id={`team-${team.key}`}>{team.name}</h2>
          <p className="muted">
            {team.archetype}
            {team.mode ? ` for ${MODE_LABEL[team.mode] ?? team.mode}` : ""}
            {team.usage_pct !== null ? `, used by ${team.usage_pct.toFixed(1)}% of players` : ""}
          </p>
        </div>
        {team.readiness_pct !== null ? (
          <div className="team-ready">
            <span className="num">{team.readiness_pct}%</span>
            <span className="muted">ready</span>
          </div>
        ) : null}
      </header>
      <ol className="portraits">
        {members.map((member, i) => (
          <Portrait key={`${member.name}-${i}`} member={member} bottleneck={bottleneck === member} />
        ))}
      </ol>
      {summary ? <p className="team-summary">{summary}</p> : null}
      {keyHints.length > 0 ? (
        <details className="team-hints">
          <summary>Constellations that matter</summary>
          <ul>
            {keyHints.map((hint) => (
              <li key={hint}>{hint.replace(/^Key /, "")}</li>
            ))}
          </ul>
        </details>
      ) : null}
    </article>
  );
}

function BenchRow({ team }: { team: TeamSnapshot }) {
  const { index } = usePlanner();
  const members = teamMembers(team, index);
  const bottleneck = teamBottleneck(members);
  const pct = team.readiness_pct ?? 0;
  return (
    <li className="bench-row">
      <span className="bench-avatars">
        {members.map((m, i) => (
          <Avatar key={`${m.name}-${i}`} char={m.character} name={m.name} size="sm" />
        ))}
      </span>
      <span className="bench-name">
        <span>{team.name}</span>
        <span className="muted">
          {team.archetype}
          {bottleneck ? `, waiting on ${bottleneck.name}` : ""}
        </span>
      </span>
      <span className="bench-ready" aria-label={`${pct}% ready`}>
        <span className="bench-bar">
          <span style={{ inlineSize: `${pct}%` }} />
        </span>
        <span className="num">{pct}%</span>
      </span>
    </li>
  );
}

export function TeamsPage() {
  const { snapshot, index } = usePlanner();
  const teams = useMemo(() => sortTeamsForDisplay(snapshot?.teams ?? []), [snapshot]);
  const active = teams.filter((t) => t.active);
  const bench = teams.filter((t) => !t.active);
  const lead = active[0] ? teamMembers(active[0], index)[0]?.character ?? null : null;
  useScene(lead);

  return (
    <div className="teams" style={elementVar(lead?.roster?.element)}>
      <header className="page-head">
        <h1 id="page-title" tabIndex={-1}>
          Teams
        </h1>
        <p className="muted">
          {active.length > 0
            ? `Your ${active.length === 1 ? "active team" : `${active.length} active teams`} for this cycle, chosen from ${teams.length} meta teams you can field.`
            : "No team is active yet. Run gplanner recommend to pick them."}
        </p>
      </header>

      {active.map((team) => (
        <ActiveTeam key={team.key} team={team} />
      ))}

      {bench.length > 0 ? (
        <section className="bench" aria-labelledby="bench-heading">
          <h2 id="bench-heading">On the bench</h2>
          <ul>
            {bench.map((team) => (
              <BenchRow key={team.key} team={team} />
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  );
}
