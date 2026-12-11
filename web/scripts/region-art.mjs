// Downloads HD art for each region and sub-area in a snapshot and writes WebP copies,
// plus a manifest the Explore page reads, into public/art/regions/ (kept out of git).
//
// Source: the Genshin Impact Fandom wiki, whose region and area pages carry in-game
// captures (mostly 3840x2160). HoYoLAB's own region paintings are about 690px wide and
// its CDN no longer serves some of them.
//
// Usage, from web/:  node scripts/region-art.mjs [path/to/snapshot.json] [--force]

import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import sharp from "sharp";

const HERE = dirname(fileURLToPath(import.meta.url));
const OUT = resolve(HERE, "../public/art/regions");
const API = "https://genshin-impact.fandom.com/api.php";
const UA = "Leyline/0.1 (personal planner; region art fetch)";

const args = process.argv.slice(2);
const force = args.includes("--force");
const snapshotPath = resolve(args.find((a) => !a.startsWith("--")) ?? resolve(HERE, "../../out/snapshot.json"));

const slug = (name) =>
  name
    .normalize("NFKD")
    .replace(/[^\w\s-]/g, "")
    .trim()
    .toLowerCase()
    .replace(/\s+/g, "-");

/** Wiki file names to try for a region or area name, best first. */
function candidates(name) {
  const names = [name];
  if (name.includes(":")) names.push(name.split(":").pop().trim(), name.split(":")[0].trim());
  return names.flatMap((n) => [`File:${n}.png`, `File:${n}.jpg`]);
}

async function imageInfo(titles) {
  const found = new Map();
  for (let i = 0; i < titles.length; i += 40) {
    const batch = titles.slice(i, i + 40);
    const url = `${API}?action=query&format=json&prop=imageinfo&iiprop=url|size&titles=${encodeURIComponent(batch.join("|"))}`;
    const res = await fetch(url, { headers: { "User-Agent": UA } });
    if (!res.ok) throw new Error(`Wiki API answered ${res.status}`);
    const body = await res.json();
    // The API normalises titles (underscores, case); map them back.
    const back = new Map((body.query?.normalized ?? []).map((n) => [n.to, n.from]));
    for (const page of Object.values(body.query?.pages ?? {})) {
      const info = page.imageinfo?.[0];
      if (!info) continue;
      found.set(back.get(page.title) ?? page.title, {
        url: info.url,
        width: info.width,
        height: info.height,
        page: info.descriptionurl,
      });
    }
  }
  return found;
}

async function main() {
  const snapshot = JSON.parse(readFileSync(snapshotPath, "utf-8"));
  const regions = snapshot.exploration?.regions ?? [];
  if (regions.length === 0) throw new Error(`No exploration regions in ${snapshotPath}`);

  // Regions get a large copy for the stage; areas only a card-sized one.
  const wanted = new Map();
  for (const r of regions) {
    wanted.set(r.name, { kind: "region" });
    for (const a of r.areas) if (!wanted.has(a.name)) wanted.set(a.name, { kind: "area" });
  }

  const titles = [...new Set([...wanted.keys()].flatMap(candidates))];
  const info = await imageInfo(titles);
  mkdirSync(OUT, { recursive: true });
  const manifestPath = join(OUT, "manifest.json");
  const manifest = existsSync(manifestPath) && !force ? JSON.parse(readFileSync(manifestPath, "utf-8")) : {};
  const hitFor = (name) => candidates(name).map((t) => info.get(t)).find(Boolean) ?? null;

  const missing = [];
  const sources = new Map();
  const fetchSource = async (name, hit) => {
    if (sources.has(name)) return sources.get(name);
    const res = await fetch(hit.url, { headers: { "User-Agent": UA } });
    if (!res.ok) throw new Error(`download ${res.status}`);
    const raw = Buffer.from(await res.arrayBuffer());
    const { width, height } = await sharp(raw).metadata();
    // Captures carry the game's logo in the bottom-right corner. Large ones lose a band
    // at the foot, which keeps their full width; small ones also lose a strip on the
    // right, where the logo sits higher.
    const big = width >= 1900;
    const box = {
      left: 0,
      top: 0,
      width: big ? width : Math.round(width * 0.88),
      height: Math.round(height * (big ? 0.87 : 0.84)),
    };
    const buf = await sharp(raw).extract(box).toBuffer();
    const out = { buf, width: box.width };
    sources.set(name, out);
    return out;
  };

  // Every region and area gets a card; regions also get a stage image, from their own
  // capture or, when that's under 4K, from the largest capture among their areas.
  for (const [name, { kind }] of wanted) {
    const hit = hitFor(name);
    if (!hit) {
      missing.push(name);
      continue;
    }
    const base = slug(name);
    const card = `${base}-720.webp`;
    let entry = { card: `/art/regions/${card}`, width: hit.width, height: hit.height, source: hit.page };
    try {
      if (force || !existsSync(join(OUT, card))) {
        const src = await fetchSource(name, hit);
        await sharp(src.buf).resize({ width: 720 }).webp({ quality: 82 }).toFile(join(OUT, card));
      }
      if (kind === "region") {
        const region = regions.find((r) => r.name === name);
        let heroName = name;
        let heroHit = hit;
        if (hit.width < 3200) {
          for (const area of region?.areas ?? []) {
            const ah = hitFor(area.name);
            if (ah && ah.width > heroHit.width) {
              heroName = area.name;
              heroHit = ah;
            }
          }
        }
        const large = `${base}-hero-3840.webp`;
        const small = `${base}-hero-1920.webp`;
        let heroWidth = manifest[name]?.heroWidth;
        if (force || !existsSync(join(OUT, large)) || !existsSync(join(OUT, small)) || !heroWidth) {
          const src = await fetchSource(heroName, heroHit);
          heroWidth = Math.min(3840, src.width);
          await sharp(src.buf).resize({ width: heroWidth }).webp({ quality: 88 }).toFile(join(OUT, large));
          await sharp(src.buf).resize({ width: Math.min(1920, src.width) }).webp({ quality: 86 }).toFile(join(OUT, small));
        }
        entry = {
          ...entry,
          hero: `/art/regions/${large}`,
          heroSmall: `/art/regions/${small}`,
          heroWidth,
          ...(heroName !== name ? { heroFrom: heroName } : {}),
          heroSource: heroHit.page,
        };
        console.log(`  ${name}: stage ${heroWidth}px${heroName !== name ? ` (from ${heroName})` : ""}`);
      }
    } catch (err) {
      missing.push(`${name} (${err instanceof Error ? err.message : err})`);
      continue;
    }
    manifest[name] = entry;
  }

  writeFileSync(manifestPath, `${JSON.stringify(manifest, null, 2)}\n`);
  console.log(`${Object.keys(manifest).length} images in ${OUT}`);
  if (missing.length > 0) console.log(`No wiki image for: ${missing.join(", ")}`);
}

main().catch((err) => {
  console.error(err instanceof Error ? err.message : err);
  process.exit(1);
});
