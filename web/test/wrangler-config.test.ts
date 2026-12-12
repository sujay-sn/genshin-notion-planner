// @vitest-environment node
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { isDemoHostname } from "../worker/demo.ts";

/** Drops // and /* comments and trailing commas outside strings, so JSON.parse can read JSONC. */
function parseJsonc(text: string): unknown {
  let out = "";
  let inString = false;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (inString) {
      out += ch;
      if (ch === "\\") out += text[++i] ?? "";
      else if (ch === '"') inString = false;
    } else if (ch === '"') {
      inString = true;
      out += ch;
    } else if (ch === "/" && text[i + 1] === "/") {
      while (i < text.length && text[i] !== "\n") i++;
      out += "\n";
    } else if (ch === "/" && text[i + 1] === "*") {
      i = text.indexOf("*/", i + 2) + 1;
    } else {
      out += ch;
    }
  }
  return JSON.parse(out.replace(/,(\s*[}\]])/g, "$1"));
}

interface WranglerConfig {
  workers_dev?: boolean;
  preview_urls?: boolean;
  routes?: { pattern: string; custom_domain?: boolean }[];
  vars?: Record<string, string>;
}

const config = parseJsonc(
  readFileSync(new URL("../wrangler.jsonc", import.meta.url), "utf-8"),
) as WranglerConfig;

describe("wrangler.jsonc", () => {
  it("keeps workers.dev and preview URLs off, so nothing goes around Access", () => {
    expect(config.workers_dev).toBe(false);
    expect(config.preview_urls).toBe(false);
  });

  it("serves the private app and the demo on custom domains", () => {
    expect(config.routes).toEqual([
      { pattern: "genshin.projects.sujaysn.dev", custom_domain: true },
      { pattern: "genshin-demo.projects.sujaysn.dev", custom_domain: true },
    ]);
  });

  it("makes the demo route the demo, and only that one", () => {
    const vars = config.vars ?? {};
    expect(isDemoHostname("genshin-demo.projects.sujaysn.dev", vars)).toBe(true);
    expect(isDemoHostname("genshin.projects.sujaysn.dev", vars)).toBe(false);
  });

  it("never ships the local-only switches", () => {
    const vars = config.vars ?? {};
    expect(vars).not.toHaveProperty("ACCESS_DISABLED");
    expect(vars).not.toHaveProperty("DEMO_ONLY");
  });
});
