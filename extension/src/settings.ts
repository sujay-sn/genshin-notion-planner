/** What the extension keeps in chrome.storage.local. Nothing here leaves the browser except to your Worker. */

export interface ExtensionSettings {
  /** Your Leyline Worker, e.g. http://localhost:5173 or https://genshin.example.com. */
  workerUrl: string;
  /** GUIDES_SYNC_TOKEN from the Worker's secrets. */
  syncToken: string;
  /** Only this channel's region playlists are picked up on their own. KyoStinV by default. */
  channelId: string;
  /** Oldest region version to pick up on its own. */
  minVersion: string;
}

export interface TrackedState {
  /** Playlists to sync whenever their page is opened. */
  playlists: string[];
  /** Videos from those playlists, so a watch page without `list=` still counts. */
  videos: string[];
}

export const DEFAULT_SETTINGS: ExtensionSettings = {
  workerUrl: "",
  syncToken: "",
  channelId: "UCWwuijyo4x78iXup5hOvkbw",
  minVersion: "7.0",
};

export const EMPTY_TRACKED: TrackedState = { playlists: [], videos: [] };

/** Caps so the list can't grow without bound if something goes wrong. */
export const MAX_TRACKED_PLAYLISTS = 200;
export const MAX_TRACKED_VIDEOS = 5_000;

export function withPlaylist(tracked: TrackedState, playlistId: string, videoIds: string[]): TrackedState {
  const playlists = [playlistId, ...tracked.playlists.filter((p) => p !== playlistId)].slice(0, MAX_TRACKED_PLAYLISTS);
  const videos = [...new Set([...videoIds, ...tracked.videos])].slice(0, MAX_TRACKED_VIDEOS);
  return { playlists, videos };
}

/** The Worker's origin as a host permission pattern, or null for a URL that isn't http(s). */
export function originPattern(workerUrl: string): string | null {
  try {
    const url = new URL(workerUrl);
    if (url.protocol !== "http:" && url.protocol !== "https:") return null;
    return `${url.protocol}//${url.hostname}/*`;
  } catch {
    return null;
  }
}

export function syncEndpoint(workerUrl: string): string | null {
  try {
    const url = new URL(workerUrl);
    if (url.protocol !== "http:" && url.protocol !== "https:") return null;
    return new URL("/api/guides/sync", url).toString();
  } catch {
    return null;
  }
}
