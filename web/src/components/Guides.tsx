import { useCallback, useEffect, useMemo, useState, type CSSProperties } from "react";
import type { GuidesStateResponse, GuideStatus } from "../types/snapshot.ts";
import {
  chapterReached,
  cleanTitle,
  KIND_LABELS,
  missingVideos,
  ownStatuses,
  playlistViews,
  progressKey,
  rangeChapters,
  resumeAt,
  youtubeLink,
  type PlaylistView,
} from "../lib/guides.ts";

function clock(seconds: number): string {
  const s = Math.floor(seconds);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const rest = String(s % 60).padStart(2, "0");
  return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${rest}` : `${m}:${rest}`;
}

type Load = { status: "loading" } | { status: "error"; message: string } | { status: "ready"; data: GuidesStateResponse };

function useGuides() {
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

function PlaylistCard({
  view,
  own,
  readOnly,
  onSet,
}: {
  view: PlaylistView;
  own: Map<string, GuideStatus>;
  readOnly: boolean;
  onSet: (videoId: string, chapter: number, status: GuideStatus | null) => void;
}) {
  const { playlist } = view;
  const pct = view.total > 0 ? Math.round((view.done / view.total) * 100) : 0;
  return (
    <article className="guide-playlist">
      <header className="guide-head">
        <div>
          <h3>{playlist.region && playlist.version ? `${playlist.region} ${playlist.version}` : playlist.title}</h3>
          <p className="muted">
            {view.done} of {view.total} done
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
          Only {view.videos.length}
          {playlist.video_count !== null ? ` of ${playlist.video_count}` : ""} videos are in so far. Open the playlist on
          YouTube and scroll to the end to bring in the rest.
        </p>
      ) : null}
      <ol className="guide-list">
        {view.videos.map(({ video, state, watch, kind }) => {
          const title = cleanTitle(video.title);
          const resume = resumeAt(video, watch);
          const ranges = kind === "oculus_route" ? rangeChapters(video.chapters) : [];
          const done = state === "done";
          return (
            <li key={video.video_id} className={`guide-item is-${state}`}>
              <div className="guide-row">
                <label className="guide-check">
                  <input
                    type="checkbox"
                    checked={done}
                    disabled={readOnly}
                    onChange={(e) => onSet(video.video_id, 0, e.target.checked ? "done" : null)}
                  />
                  <span className="visually-hidden">Done: {title}</span>
                </label>
                <span className="guide-title">
                  <span className="guide-kind">{KIND_LABELS[kind]}</span>
                  {title}
                </span>
                {state === "watched" ? <span className="guide-hint">Watched</span> : null}
                <a
                  className="button button-quiet guide-open"
                  href={youtubeLink(video.video_id, playlist.playlist_id, resume)}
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
        })}
      </ol>
    </article>
  );
}

export function Guides() {
  const { load, own, setStatus, saveError } = useGuides();
  const views = useMemo(() => (load.status === "ready" ? playlistViews(load.data, own) : []), [load, own]);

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
      <div className="guide-grid">
        {views.map((view) => (
          <PlaylistCard
            key={view.playlist.playlist_id}
            view={view}
            own={own}
            readOnly={load.status === "ready" && load.data.read_only}
            onSet={(id, chapter, status) => void setStatus(id, chapter, status)}
          />
        ))}
      </div>
    </section>
  );
}
