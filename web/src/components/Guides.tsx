import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router";
import type { GuidePlaylist, GuidesMatchSnapshot, GuidesStateResponse, GuideStatus } from "../types/snapshot.ts";
import {
  chapterReached,
  cleanTitle,
  groupByKind,
  isDone,
  KIND_HEADINGS,
  KIND_LABELS,
  minutesLeft,
  missingVideos,
  nextUp,
  ownStatuses,
  playlistViews,
  progressKey,
  rangeChapters,
  resumeAt,
  shortTitle,
  youtubeLink,
  type NextUpItem,
  type PlaylistView,
  type VideoGroup,
  type VideoView,
} from "../lib/guides.ts";
import { Icon } from "./Icon.tsx";
import { LiquidGlass } from "./LiquidGlass.tsx";
import { Plate } from "./Plate.tsx";

function clock(seconds: number): string {
  const s = Math.floor(seconds);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const rest = String(s % 60).padStart(2, "0");
  return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${rest}` : `${m}:${rest}`;
}

/** "Snezhnaya 7.2", or the playlist's own title when the extension couldn't read those. */
export function playlistName(playlist: GuidePlaylist): string {
  return playlist.region && playlist.version ? `${playlist.region} ${playlist.version}` : playlist.title;
}

type Load = { status: "loading" } | { status: "error"; message: string } | { status: "ready"; data: GuidesStateResponse };

export type SetStatus = (videoId: string, chapter: number, status: GuideStatus | null) => void;

export function useGuides() {
  const [load, setLoad] = useState<Load>({ status: "loading" });
  const [own, setOwn] = useState<Map<string, GuideStatus>>(new Map());
  const [saveError, setSaveError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const res = await fetch("/api/guides/state", { headers: { Accept: "application/json" } });
        if (!res.ok) throw new Error(`The API answered ${res.status}.`);
        const data = (await res.json()) as GuidesStateResponse;
        if (!alive) return;
        setOwn(ownStatuses(data.progress));
        setLoad({ status: "ready", data });
      } catch (err) {
        if (alive) setLoad({ status: "error", message: err instanceof Error ? err.message : "Couldn't load the guides." });
      }
    })();
    return () => {
      alive = false;
    };
  }, []);

  const setStatus = useCallback(async (videoId: string, chapter: number, status: GuideStatus | null) => {
    const key = progressKey(videoId, chapter);
    let previous: GuideStatus | undefined;
    setOwn((current) => {
      previous = current.get(key);
      const next = new Map(current);
      if (status === null) next.delete(key);
      else next.set(key, status);
      return next;
    });
    setSaveError(null);
    try {
      const res = await fetch(`/api/guides/progress/${encodeURIComponent(videoId)}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status, chapter }),
      });
      if (!res.ok) throw new Error(`The API answered ${res.status}.`);
    } catch {
      setOwn((current) => {
        const next = new Map(current);
        if (previous === undefined) next.delete(key);
        else next.set(key, previous);
        return next;
      });
      setSaveError("That change wasn't saved. Try again.");
    }
  }, []);

  return { load, own, setStatus, saveError };
}

/** Everything the Explore page needs from the guides: the views, Next up and how to tick. */
export function useGuideViews(matches: GuidesMatchSnapshot | null) {
  const { load, own, setStatus, saveError } = useGuides();
  const views = useMemo(
    () => (load.status === "ready" ? playlistViews(load.data, own, matches) : []),
    [load, own, matches],
  );
  const upNext = useMemo(() => nextUp(views), [views]);
  const readOnly = load.status === "ready" && load.data.read_only;
  const onSet: SetStatus = useCallback((id, chapter, status) => void setStatus(id, chapter, status), [setStatus]);
  // The playlist Next up draws from; with nothing ready, the first one.
  const active = upNext[0]?.playlist.playlist_id ?? views[0]?.playlist.playlist_id ?? null;
  return { load, own, views, upNext, readOnly, onSet, saveError, active };
}

export type GuideViews = ReturnType<typeof useGuideViews>;

function VideoItem({
  item,
  playlist,
  own,
  readOnly,
  onSet,
}: {
  item: VideoView;
  playlist: GuidePlaylist;
  own: Map<string, GuideStatus>;
  readOnly: boolean;
  onSet: SetStatus;
}) {
  const { video, state, watch, kind } = item;
  const title = cleanTitle(video.title);
  const short = shortTitle(video.title, playlist, item.match?.series ?? null);
  const resume = resumeAt(video, watch);
  const ranges = kind === "oculus_route" ? rangeChapters(video.chapters) : [];
  const done = isDone(state);
  const autoReason = item.match?.auto_done ?? null;
  // Unticking a video the account proves done records "not done", so your call sticks.
  const toggle = (checked: boolean) =>
    onSet(video.video_id, 0, checked ? "done" : state === "auto_done" ? "not_done" : null);
  return (
    <li className={`guide-item is-${state}`}>
      <div className="guide-row">
        <label className="guide-check">
          <input type="checkbox" checked={done} disabled={readOnly} onChange={(e) => toggle(e.target.checked)} />
          <span className="visually-hidden">Done: {title}</span>
        </label>
        <a
          className="guide-link"
          href={youtubeLink(video.video_id, playlist.playlist_id, resume)}
          target="_blank"
          rel="noopener noreferrer"
          aria-label={resume !== null ? `Resume ${title} at ${clock(resume)}` : `Open ${title} on YouTube`}
        >
          <span className="guide-title">{short}</span>
          {resume !== null && !done ? (
            <span className="guide-resume num">Resume {clock(resume)}</span>
          ) : (
            <Icon name="external" className="guide-ext" width={15} height={15} />
          )}
        </a>
        {state === "auto_done" && autoReason ? (
          <span className="guide-auto" title="From your account's exploration numbers">
            Done: {autoReason}
          </span>
        ) : null}
        {state === "watched" ? (
          <span className="guide-watched">
            <span className="guide-hint">Watched</span>
            {readOnly ? null : (
              <button
                type="button"
                className="guide-confirm"
                onClick={() => onSet(video.video_id, 0, "done")}
                aria-label={`Mark ${title} done`}
              >
                Done?
              </button>
            )}
          </span>
        ) : null}
      </div>
      {ranges.length > 0 ? (
        <ul className="guide-chapters">
          {ranges.map(({ chapter, index, end_s }) => {
            const ownChapter = own.get(progressKey(video.video_id, index));
            const reached = chapterReached(end_s, chapter.start_s, watch);
            return (
              <li key={index} className={ownChapter === "done" ? "is-done" : reached ? "is-watched" : undefined}>
                <label className="guide-check">
                  <input
                    type="checkbox"
                    checked={ownChapter === "done"}
                    disabled={readOnly}
                    onChange={(e) => onSet(video.video_id, index, e.target.checked ? "done" : null)}
                  />
                  <span>{chapter.title}</span>
                </label>
                {reached && ownChapter !== "done" ? <span className="guide-hint">Watched</span> : null}
                <a
                  className="guide-time num"
                  href={youtubeLink(video.video_id, playlist.playlist_id, chapter.start_s)}
                  target="_blank"
                  rel="noopener noreferrer"
                  aria-label={`Open ${chapter.title} at ${clock(chapter.start_s)}`}
                >
                  {clock(chapter.start_s)}
                </a>
              </li>
            );
          })}
        </ul>
      ) : null}
    </li>
  );
}

/** The playlist's region painting, lit as far as the playlist is done. */
function Thumb({ pct, label, art }: { pct: number; label: string; art: string | null }) {
  return (
    <span
      className={`guide-thumb${pct >= 100 ? " is-done" : ""}`}
      role="meter"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={pct}
      aria-label={label}
    >
      <Plate src={art} pct={pct} />
      <span className="guide-thumb-pct num">{pct}%</span>
    </span>
  );
}

function PlaylistBlock({
  view,
  own,
  readOnly,
  onSet,
  isActive,
  art,
}: {
  view: PlaylistView;
  own: Map<string, GuideStatus>;
  readOnly: boolean;
  onSet: SetStatus;
  isActive: boolean;
  art: string | null;
}) {
  const { playlist } = view;
  const [open, setOpen] = useState(isActive);
  const [showDone, setShowDone] = useState(false);
  // Videos you ticked here stay put until the page reloads, so a tick never makes a row jump away.
  const [touched, setTouched] = useState<Set<string>>(() => new Set());
  const pct = view.total > 0 ? Math.round((view.done / view.total) * 100) : 0;
  const listId = `playlist-${playlist.playlist_id}`;
  const finished = (v: VideoView) => isDone(v.state) || v.state === "skipped";
  const tucked = view.videos.filter((v) => finished(v) && !touched.has(v.video.video_id)).length;
  const visible = (v: VideoView) => showDone || touched.has(v.video.video_id) || !finished(v);
  const kinds = groupByKind(view)
    .map((k) => ({
      ...k,
      groups: k.groups.map((g) => ({ ...g, items: g.items.filter(visible) })).filter((g) => g.items.length > 0),
    }))
    .filter((k) => k.groups.length > 0);
  const unsorted = view.unsorted.filter(visible);
  const set: SetStatus = (videoId, chapter, status) => {
    setTouched((current) => (current.has(videoId) ? current : new Set(current).add(videoId)));
    onSet(videoId, chapter, status);
  };
  const item = (v: VideoView) => (
    <VideoItem key={v.video.video_id} item={v} playlist={playlist} own={own} readOnly={readOnly} onSet={set} />
  );
  const group = (g: VideoGroup) =>
    g.series === null ? (
      item(g.items[0])
    ) : (
      <li key={`series:${g.series}`} className="guide-series">
        <h5 className="guide-series-title">{g.series}</h5>
        <ol className="guide-list">{g.items.map(item)}</ol>
      </li>
    );
  return (
    <article className={`guide-playlist${open ? " is-open" : ""}${isActive ? " is-active" : ""}`}>
      <header className="guide-head">
        <Thumb pct={pct} label={`${playlist.title} done`} art={art} />
        <div className="guide-head-copy">
          <h3>{playlistName(playlist)}</h3>
          <p className="muted">
            {view.done} of {view.total} done
            {view.dropped > 0
              ? ` · ${view.dropped} Archon ${view.dropped === 1 ? "quest" : "quests"} left off (the game tracks ${view.dropped === 1 ? "it" : "them"})`
              : ""}
          </p>
        </div>
        <button
          type="button"
          className="guide-toggle"
          aria-expanded={open}
          aria-controls={listId}
          onClick={() => setOpen((v) => !v)}
        >
          {open ? "Hide list" : "Show list"}
          <Icon name="chevron" width={16} height={16} />
        </button>
      </header>
      {open ? (
        <div id={listId} className="guide-body">
          {missingVideos(view) ? (
            <p className="banner banner-warn guide-partial">
              Only {view.videos.length + view.dropped}
              {playlist.video_count !== null ? ` of ${playlist.video_count}` : ""} videos are in so far. Open the playlist
              on YouTube and scroll to the end to bring in the rest.
            </p>
          ) : null}
          {tucked > 0 ? (
            <label className="toggle guide-done-toggle">
              <input type="checkbox" checked={showDone} onChange={(e) => setShowDone(e.target.checked)} />
              <span>Show the {tucked} done</span>
            </label>
          ) : null}
          {kinds.length === 0 && unsorted.length === 0 ? <p className="muted">Everything here is done.</p> : null}
          {kinds.map((k) => (
            <section key={k.kind} className="guide-kind" aria-labelledby={`${listId}-${k.kind}`}>
              <div className="guide-kind-head">
                <h4 id={`${listId}-${k.kind}`}>{KIND_HEADINGS[k.kind]}</h4>
                <span className="muted num">
                  {k.done} of {k.total}
                </span>
              </div>
              <ol className="guide-list">{k.groups.map(group)}</ol>
            </section>
          ))}
          {unsorted.length > 0 ? (
            <section className="guide-kind guide-unsorted" aria-label={`Unsorted in ${playlist.title}`}>
              <div className="guide-kind-head">
                <h4>Unsorted</h4>
                <span className="muted">The matching step couldn't place these yet. They still tick like the rest.</span>
              </div>
              <ol className="guide-list">{unsorted.map(item)}</ol>
            </section>
          ) : null}
        </div>
      ) : null}
    </article>
  );
}

/**
 * The hero plate: the first video to watch, large, with the next few under it. Every
 * item comes from one playlist (see nextUp), so the playlist is named once, up top.
 */
export function NextUpPlate({
  items,
  view,
  onSet,
  readOnly,
}: {
  items: NextUpItem[];
  view: PlaylistView | null;
  onSet: SetStatus;
  readOnly: boolean;
}) {
  if (items.length === 0) return null;
  const [first, ...rest] = items;
  const firstTitle = cleanTitle(first.item.video.title);
  const firstResume = resumeAt(first.item.video, first.item.watch);
  const minutes = minutesLeft(first.item);
  return (
    <LiquidGlass
      as="section"
      className="next-plate"
      radius={28}
      bezel={24}
      strength={30}
      aria-labelledby="guide-next-heading"
    >
      <div className="next-plate-head">
        <h2 id="guide-next-heading">Next up</h2>
        <span className="muted">
          {playlistName(first.playlist)}
          {view ? ` · ${view.done} of ${view.total} done` : ""}
        </span>
      </div>
      <div className="next-first">
        <p className="next-kind">
          {KIND_LABELS[first.item.kind]}
          {minutes !== null ? <span className="num"> · {minutes} min left</span> : null}
        </p>
        <p className="next-title">{shortTitle(first.item.video.title, first.playlist)}</p>
        {first.reason ? <p className="next-why muted">{first.reason}</p> : null}
        <div className="next-actions">
          <a
            className="button button-gold"
            href={youtubeLink(first.item.video.video_id, first.playlist.playlist_id, firstResume)}
            target="_blank"
            rel="noopener noreferrer"
            aria-label={
              firstResume !== null ? `Next up: ${firstTitle}, open at ${clock(firstResume)}` : `Next up: open ${firstTitle}`
            }
          >
            {firstResume !== null ? `Resume at ${clock(firstResume)}` : "Watch on YouTube"}
            <Icon name="external" width={16} height={16} />
          </a>
          {first.item.state === "watched" && !readOnly ? (
            <button
              type="button"
              className="button button-quiet"
              onClick={() => onSet(first.item.video.video_id, 0, "done")}
              aria-label={`Next up: mark ${firstTitle} done`}
            >
              Watched it? Mark done
            </button>
          ) : null}
        </div>
      </div>
      {rest.length > 0 ? (
        <ol className="next-rest">
          {rest.map(({ item, playlist, reason }) => {
            const title = cleanTitle(item.video.title);
            const resume = resumeAt(item.video, item.watch);
            return (
              <li key={item.video.video_id}>
                <a
                  className="next-rest-link"
                  href={youtubeLink(item.video.video_id, playlist.playlist_id, resume)}
                  target="_blank"
                  rel="noopener noreferrer"
                  aria-label={resume !== null ? `Next up: ${title}, open at ${clock(resume)}` : `Next up: open ${title}`}
                >
                  <span className="next-rest-title">
                    {shortTitle(item.video.title, playlist)}
                    {reason ? <span className="next-why muted">{reason}</span> : null}
                  </span>
                  {resume !== null ? (
                    <span className="guide-resume num">{clock(resume)}</span>
                  ) : (
                    <Icon name="external" className="guide-ext" width={15} height={15} />
                  )}
                </a>
                {item.state === "watched" && !readOnly ? (
                  <button
                    type="button"
                    className="guide-confirm"
                    onClick={() => onSet(item.video.video_id, 0, "done")}
                    aria-label={`Next up: mark ${title} done`}
                  >
                    Done?
                  </button>
                ) : null}
              </li>
            );
          })}
        </ol>
      ) : null}
    </LiquidGlass>
  );
}

const OCULUS_LABELS: Record<string, string> = {
  anemoculus: "Anemoculi",
  geoculus: "Geoculi",
  electroculus: "Electroculi",
  dendroculus: "Dendroculi",
  hydroculus: "Hydroculi",
  pyroculus: "Pyroculi",
  lunoculus: "Lunoculi",
  cryoculus: "Cryoculi",
};

/** The playlists, each grouped by kind. Next up lives in the page's hero, not here. */
export function GuideLibrary({
  guides,
  matches,
  artFor = () => null,
}: {
  guides: GuideViews;
  matches: GuidesMatchSnapshot | null;
  /** The painting of a playlist's region, when the snapshot has one. */
  artFor?: (region: string | null) => string | null;
}) {
  const { load, own, views, readOnly, onSet, saveError, active } = guides;
  const oculi = matches?.oculi ?? [];
  // The playlist Next up draws from comes first; the rest keep their order.
  const ordered = [
    ...views.filter((v) => v.playlist.playlist_id === active),
    ...views.filter((v) => v.playlist.playlist_id !== active),
  ];
  const unmatched = matches?.unmatched_areas ?? [];
  return (
    <section className="explore-section" aria-labelledby="guides-heading">
      <div className="explore-head">
        <h2 id="guides-heading">Guides</h2>
        <p className="muted">KyoStinV's region playlists</p>
      </div>
      {saveError ? <p className="banner banner-danger">{saveError}</p> : null}
      {load.status === "loading" ? <p className="muted">Loading the guides…</p> : null}
      {load.status === "error" ? <p className="banner banner-danger">{load.message}</p> : null}
      {load.status === "ready" && views.length === 0 ? (
        <p className="empty">
          No playlists yet. With the Leyline extension installed, open one of KyoStinV's region playlists on YouTube
          and it shows up here.
        </p>
      ) : null}
      {oculi.length > 0 ? (
        <div className="oculus-progress">
          <ul>
            {oculi.map((o) => {
              const label = OCULUS_LABELS[o.element] ?? o.element;
              const pct = o.tracked_total > 0 ? Math.min(100, Math.round((o.collected / o.tracked_total) * 100)) : 0;
              return (
                <li key={o.element} className={`oc-${o.element}`}>
                  <span className="oculus-name">{label}</span>
                  <span
                    className="oculus-meter"
                    role="meter"
                    aria-valuemin={0}
                    aria-valuemax={100}
                    aria-valuenow={pct}
                    aria-label={`${label} from tracked routes`}
                  >
                    <span style={{ inlineSize: `${pct}%` }} />
                  </span>
                  <span className="num oculus-count">
                    {o.collected} of {o.tracked_total}
                  </span>
                </li>
              );
            })}
          </ul>
          <p className="muted">
            From {oculi.length === 1 && oculi[0].routes === 1 ? "the tracked route" : "the tracked routes"}. An oculus
            route counts as done once you have every oculus it covers.
          </p>
        </div>
      ) : null}
      {unmatched.length > 0 ? (
        <p className="muted guide-note">
          Not in HoYoLAB's area list, so these can't count towards a chest route: {unmatched.join(", ")}.
        </p>
      ) : null}
      {views.length > 0 ? (
        <div className="guide-stack">
          {ordered.map((view) => (
            <PlaylistBlock
              // Remounts when Next up moves to another playlist, so the new one opens.
              key={`${view.playlist.playlist_id}:${view.playlist.playlist_id === active}`}
              view={view}
              own={own}
              readOnly={readOnly}
              onSet={onSet}
              isActive={view.playlist.playlist_id === active}
              art={artFor(view.playlist.region)}
            />
          ))}
        </div>
      ) : null}
    </section>
  );
}

/** One line for Today: the next guide to watch, linking to Explore. Nothing when there's none. */
export function NextExploration({ matches = null }: { matches?: GuidesMatchSnapshot | null }) {
  const { load, own } = useGuides();
  const first = useMemo(
    () => (load.status === "ready" ? nextUp(playlistViews(load.data, own, matches), 1)[0] : undefined),
    [load, own, matches],
  );
  if (!first) return null;
  const minutes = minutesLeft(first.item);
  return (
    <p className="next-exploration">
      Next exploration:{" "}
      <Link to="/explore">
        {shortTitle(first.item.video.title)}
        {minutes !== null ? `, ${minutes} min` : ""}
      </Link>
    </p>
  );
}
