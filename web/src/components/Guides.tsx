import { useCallback, useEffect, useMemo, useState, type CSSProperties } from "react";
import { Link } from "react-router";
import type { GuidesMatchSnapshot, GuidesStateResponse, GuideStatus } from "../types/snapshot.ts";
import {
  chapterReached,
  cleanTitle,
  isDone,
  KIND_LABELS,
  minutesLeft,
  missingVideos,
  nextUp,
  ownStatuses,
  playlistViews,
  progressKey,
  rangeChapters,
  resumeAt,
  youtubeLink,
  type NextUpItem,
  type PlaylistView,
  type VideoView,
} from "../lib/guides.ts";

function clock(seconds: number): string {
  const s = Math.floor(seconds);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const rest = String(s % 60).padStart(2, "0");
  return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${rest}` : `${m}:${rest}`;
}

type Load = { status: "loading" } | { status: "error"; message: string } | { status: "ready"; data: GuidesStateResponse };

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

type SetStatus = (videoId: string, chapter: number, status: GuideStatus | null) => void;

function VideoItem({
  item,
  playlistId,
  own,
  readOnly,
  onSet,
}: {
  item: VideoView;
  playlistId: string;
  own: Map<string, GuideStatus>;
  readOnly: boolean;
  onSet: SetStatus;
}) {
  const { video, state, watch, kind } = item;
  const title = cleanTitle(video.title);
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
          <input
            type="checkbox"
            checked={done}
            disabled={readOnly}
            onChange={(e) => toggle(e.target.checked)}
          />
          <span className="visually-hidden">Done: {title}</span>
        </label>
        <span className="guide-title">
          <span className="guide-kind">{KIND_LABELS[kind]}</span>
          {title}
        </span>
        {state === "auto_done" && autoReason ? (
          <span className="guide-auto" title="From your account's exploration numbers">
            Done: {autoReason}
          </span>
        ) : null}
        {state === "watched" ? (
          <>
            <span className="guide-hint">Watched</span>
            {readOnly ? null : (
              <button
                type="button"
                className="button button-quiet guide-confirm"
                onClick={() => onSet(video.video_id, 0, "done")}
                aria-label={`Mark ${title} done`}
              >
                Done?
              </button>
            )}
          </>
        ) : null}
        <a
          className="button button-quiet guide-open"
          href={youtubeLink(video.video_id, playlistId, resume)}
          target="_blank"
          rel="noopener noreferrer"
          aria-label={resume !== null ? `Resume ${title} at ${clock(resume)}` : `Open ${title} on YouTube`}
        >
          {resume !== null ? `Resume ${clock(resume)}` : "Open"}
        </a>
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
                  className="guide-time"
                  href={youtubeLink(video.video_id, playlistId, chapter.start_s)}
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

function PlaylistCard({
  view,
  own,
  readOnly,
  onSet,
}: {
  view: PlaylistView;
  own: Map<string, GuideStatus>;
  readOnly: boolean;
  onSet: SetStatus;
}) {
  const { playlist } = view;
  const pct = view.total > 0 ? Math.round((view.done / view.total) * 100) : 0;
  const item = (v: VideoView) => (
    <VideoItem
      key={v.video.video_id}
      item={v}
      playlistId={playlist.playlist_id}
      own={own}
      readOnly={readOnly}
      onSet={onSet}
    />
  );
  return (
    <article className="guide-playlist">
      <header className="guide-head">
        <div>
          <h3>{playlist.region && playlist.version ? `${playlist.region} ${playlist.version}` : playlist.title}</h3>
          <p className="muted">
            {view.done} of {view.total} done
            {view.dropped > 0
              ? ` · ${view.dropped} Archon ${view.dropped === 1 ? "quest" : "quests"} left off (the game tracks ${view.dropped === 1 ? "it" : "them"})`
              : ""}
          </p>
        </div>
        <span
          className="guide-ring"
          role="meter"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={pct}
          aria-label={`${playlist.title} done`}
          style={{ "--pct": `${pct}` } as CSSProperties}
        >
          <span className="num">{pct}%</span>
        </span>
      </header>
      {missingVideos(view) ? (
        <p className="banner banner-warn guide-partial">
          Only {view.videos.length + view.dropped}
          {playlist.video_count !== null ? ` of ${playlist.video_count}` : ""} videos are in so far. Open the playlist on
          YouTube and scroll to the end to bring in the rest.
        </p>
      ) : null}
      <ol className="guide-list">
        {view.groups.map((group) =>
          group.series === null ? (
            item(group.items[0])
          ) : (
            <li key={`series:${group.series}`} className="guide-series">
              <h4 className="guide-series-title">{group.series}</h4>
              <ol className="guide-list">{group.items.map(item)}</ol>
            </li>
          ),
        )}
      </ol>
      {view.unsorted.length > 0 ? (
        <section className="guide-unsorted" aria-label={`Unsorted in ${playlist.title}`}>
          <h4 className="guide-series-title">Unsorted</h4>
          <p className="muted">The matching step couldn't place these yet. They still tick like the rest.</p>
          <ol className="guide-list">{view.unsorted.map(item)}</ol>
        </section>
      ) : null}
    </article>
  );
}

function NextUp({ items, onSet, readOnly }: { items: NextUpItem[]; onSet: SetStatus; readOnly: boolean }) {
  if (items.length === 0) return null;
  return (
    <section className="guide-next" aria-labelledby="guide-next-heading">
      <h3 id="guide-next-heading">Next up</h3>
      <ol className="guide-list">
        {items.map(({ item, playlist, reason }) => {
          const title = cleanTitle(item.video.title);
          const resume = resumeAt(item.video, item.watch);
          return (
            <li key={item.video.video_id} className={`guide-item is-${item.state}`}>
              <div className="guide-row">
                <span className="guide-title">
                  <span className="guide-kind">{KIND_LABELS[item.kind]}</span>
                  {title}
                  {reason ? <span className="guide-why">{reason}</span> : null}
                </span>
                {item.state === "watched" && !readOnly ? (
                  <button
                    type="button"
                    className="button button-quiet guide-confirm"
                    onClick={() => onSet(item.video.video_id, 0, "done")}
                    aria-label={`Next up: mark ${title} done`}
                  >
                    Done?
                  </button>
                ) : null}
                <a
                  className="button button-quiet guide-open"
                  href={youtubeLink(item.video.video_id, playlist.playlist_id, resume)}
                  target="_blank"
                  rel="noopener noreferrer"
                  aria-label={resume !== null ? `Next up: ${title}, open at ${clock(resume)}` : `Next up: open ${title}`}
                >
                  {resume !== null ? `Open at ${clock(resume)}` : "Open"}
                </a>
              </div>
            </li>
          );
        })}
      </ol>
    </section>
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

export function Guides({ matches = null }: { matches?: GuidesMatchSnapshot | null }) {
  const { load, own, setStatus, saveError } = useGuides();
  const views = useMemo(
    () => (load.status === "ready" ? playlistViews(load.data, own, matches) : []),
    [load, own, matches],
  );
  const upNext = useMemo(() => nextUp(views), [views]);
  const readOnly = load.status === "ready" && load.data.read_only;
  const onSet: SetStatus = (id, chapter, status) => void setStatus(id, chapter, status);

  return (
    <section className="panel" aria-labelledby="guides-heading">
      <div className="panel-title-row">
        <h2 id="guides-heading">Guides</h2>
        <span className="muted">KyoStinV's playlists, from the Leyline extension</span>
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
      {(matches?.oculi ?? []).map((o) => (
        <p key={o.element} className="muted guide-oculi">
          {OCULUS_LABELS[o.element] ?? o.element}: {o.collected} of {o.tracked_total} from{" "}
          {o.routes === 1 ? "the tracked route" : `the ${o.routes} tracked routes`}
          {o.collected >= o.tracked_total
            ? ", all collected."
            : `. ${o.tracked_total - o.collected} to go; the routes count as done once you have them all.`}
        </p>
      ))}
      {(matches?.unmatched_areas ?? []).length > 0 ? (
        <p className="muted guide-oculi">
          Not in HoYoLAB's area list, so these can't count towards a chest route:{" "}
          {(matches?.unmatched_areas ?? []).join(", ")}.
        </p>
      ) : null}
      <NextUp items={upNext} onSet={onSet} readOnly={readOnly} />
      <div className="guide-grid">
        {views.map((view) => (
          <PlaylistCard
            key={view.playlist.playlist_id}
            view={view}
            own={own}
            readOnly={readOnly}
            onSet={onSet}
          />
        ))}
      </div>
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
        {cleanTitle(first.item.video.title)}
        {minutes !== null ? `, ${minutes} min` : ""}
      </Link>
    </p>
  );
}
