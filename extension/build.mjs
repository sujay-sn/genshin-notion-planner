// Bundles each entry point into one plain script (content scripts can't load
// modules) and copies the manifest and options page into dist/.
import { cpSync, mkdirSync, rmSync } from "node:fs";
import { build } from "esbuild";

rmSync("dist", { recursive: true, force: true });
mkdirSync("dist", { recursive: true });

await build({
  entryPoints: {
    page: "src/page.ts",
    content: "src/content.ts",
    background: "src/background.ts",
    options: "src/options.ts",
  },
  outdir: "dist",
  bundle: true,
  format: "iife",
  target: "chrome111",
  minify: false,
  sourcemap: false,
  logLevel: "info",
});

cpSync("static", "dist", { recursive: true });
