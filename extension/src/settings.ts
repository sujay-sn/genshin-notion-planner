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
  /** Cloudflare Access service token for the deployed app. Both empty for local dev. */
  accessClientId: string;
  accessClientSecret: string;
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
  accessClientId: "",
  accessClientSecret: "",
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

/**
 * The sync request. With an Access service token set, it goes along as Access's two
 * headers. Redirects are never followed: Access answers a missing or wrong token
 * with a redirect to its login page, and following it would only fail as a bare
 * cross-origin error.
 */
export function syncRequest(settings: ExtensionSettings, body: unknown): RequestInit {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    Authorization: `Bearer ${settings.syncToken}`,
  };
  if (settings.accessClientId && settings.accessClientSecret) {
    headers["CF-Access-Client-Id"] = settings.accessClientId;
    headers["CF-Access-Client-Secret"] = settings.accessClientSecret;
  }
  return { method: "POST", headers, body: JSON.stringify(body), redirect: "manual" };
}

export const ACCESS_REFUSED =
  "Cloudflare Access refused the extension. Check the Access client ID and secret in its options.";

/** What went wrong with a sync answer, or null when it went through. */
export function syncProblem(res: { type: string; status: number; ok: boolean }): string | null {
  if (res.type === "opaqueredirect" || (res.status >= 300 && res.status < 400) || res.status === 403) {
    return ACCESS_REFUSED;
  }
  if (res.status === 401) return "the Worker refused the sync token.";
  if (!res.ok) return `the Worker answered ${res.status}.`;
  return null;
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
