import { describe, expect, it } from "vitest";
import { ACCESS_REFUSED, DEFAULT_SETTINGS, type ExtensionSettings, syncProblem, syncRequest } from "../src/settings.ts";

const base: ExtensionSettings = {
  ...DEFAULT_SETTINGS,
  workerUrl: "https://genshin.example.com",
  syncToken: "sync-token",
};

describe("sync requests", () => {
  it("sends the Access service token when both halves are set", () => {
    const init = syncRequest({ ...base, accessClientId: "id.access", accessClientSecret: "secret" }, { a: 1 });
    expect(init.method).toBe("POST");
    expect(init.redirect).toBe("manual");
    expect(init.headers).toEqual({
      "Content-Type": "application/json",
      Authorization: "Bearer sync-token",
      "CF-Access-Client-Id": "id.access",
      "CF-Access-Client-Secret": "secret",
    });
    expect(init.body).toBe('{"a":1}');
  });

  it("sends no Access headers for local dev, or with only one half set", () => {
    for (const settings of [base, { ...base, accessClientId: "id.access" }, { ...base, accessClientSecret: "secret" }]) {
      const headers = syncRequest(settings, {}).headers as Record<string, string>;
      expect(Object.keys(headers)).toEqual(["Content-Type", "Authorization"]);
    }
    expect(syncRequest(base, {}).redirect).toBe("manual");
  });
});

describe("sync answers", () => {
  it("names Access for a redirect to its login page or a 403", () => {
    expect(syncProblem({ type: "opaqueredirect", status: 0, ok: false })).toBe(ACCESS_REFUSED);
    expect(syncProblem({ type: "basic", status: 302, ok: false })).toBe(ACCESS_REFUSED);
    expect(syncProblem({ type: "cors", status: 403, ok: false })).toBe(ACCESS_REFUSED);
  });

  it("keeps the other answers as they were", () => {
    expect(syncProblem({ type: "cors", status: 401, ok: false })).toBe("the Worker refused the sync token.");
    expect(syncProblem({ type: "cors", status: 500, ok: false })).toBe("the Worker answered 500.");
    expect(syncProblem({ type: "cors", status: 200, ok: true })).toBeNull();
  });
});
