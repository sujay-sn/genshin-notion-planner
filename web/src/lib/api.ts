import { useSyncExternalStore } from "react";

/**
 * Every call the app makes to its own API goes through here. On the deployed app
 * Cloudflare Access sits in front, and its session runs out after a week. Once it
 * has, Access answers API calls with a redirect to its login page. A followed
 * cross-origin redirect would surface as a generic network error, so redirects
 * are never followed: the app notices it's signed out, shows a banner with a Sign
 * in button, and stops calling the API until the page reloads.
 */

/** Header the Worker puts on its own Access refusals. */
export const ACCESS_DENIED_HEADER = "X-Leyline-Access";

export class SignedOutError extends Error {
  constructor() {
    super("Your sign-in expired.");
    this.name = "SignedOutError";
  }
}

let signedOut = false;
const listeners = new Set<() => void>();

function setSignedOut(value: boolean): void {
  if (signedOut === value) return;
  signedOut = value;
  for (const listener of listeners) listener();
}

/** Access's redirect to its login page, a 401, or the Worker's own Access refusal. */
export function isSignedOutResponse(res: Pick<Response, "type" | "status" | "headers">): boolean {
  return res.type === "opaqueredirect" || res.status === 401 || res.headers.get(ACCESS_DENIED_HEADER) === "denied";
}

/** `fetch` for the app's API. Throws SignedOutError, without calling, once signed out. */
export async function apiFetch(input: string, init: RequestInit = {}): Promise<Response> {
  if (signedOut) throw new SignedOutError();
  const res = await fetch(input, { ...init, redirect: "manual" });
  if (isSignedOutResponse(res)) {
    setSignedOut(true);
    throw new SignedOutError();
  }
  return res;
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useSignedOut(): boolean {
  return useSyncExternalStore(
    subscribe,
    () => signedOut,
    () => false,
  );
}

/** Tests only: start each test signed in. */
export function resetSignedOut(): void {
  setSignedOut(false);
}
