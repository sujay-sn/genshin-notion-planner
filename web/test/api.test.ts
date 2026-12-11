import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { apiFetch, isSignedOutResponse, resetSignedOut, SignedOutError } from "../src/lib/api.ts";

function fake(type: string, status: number, headers: Record<string, string> = {}) {
  return { type, status, headers: new Headers(headers) } as Pick<Response, "type" | "status" | "headers">;
}

describe("isSignedOutResponse", () => {
  it("spots Access's redirect, a 401 and the Worker's Access refusal", () => {
    expect(isSignedOutResponse(fake("opaqueredirect", 0))).toBe(true);
    expect(isSignedOutResponse(fake("basic", 401))).toBe(true);
    expect(isSignedOutResponse(fake("basic", 403, { "X-Leyline-Access": "denied" }))).toBe(true);
  });

  it("leaves ordinary errors alone", () => {
    expect(isSignedOutResponse(fake("basic", 403))).toBe(false);
    expect(isSignedOutResponse(fake("basic", 500))).toBe(false);
    expect(isSignedOutResponse(fake("basic", 200))).toBe(false);
  });
});

describe("apiFetch", () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    resetSignedOut();
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    resetSignedOut();
  });

  it("never follows redirects", async () => {
    fetchMock.mockResolvedValue(new Response("{}", { status: 200 }));
    await apiFetch("/api/dashboard", { headers: { Accept: "application/json" } });
    expect(fetchMock).toHaveBeenCalledWith("/api/dashboard", {
      headers: { Accept: "application/json" },
      redirect: "manual",
    });
  });

  it("stops calling the API once signed out", async () => {
    fetchMock.mockResolvedValue(new Response("{}", { status: 401 }));
    await expect(apiFetch("/api/dashboard")).rejects.toBeInstanceOf(SignedOutError);
    await expect(apiFetch("/api/ticks?day=2026-12-06")).rejects.toBeInstanceOf(SignedOutError);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
