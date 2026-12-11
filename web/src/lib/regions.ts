import { useEffect, useState, type CSSProperties } from "react";
import type { RegionExplorationSnapshot } from "../types/snapshot.ts";

/**
 * HD art for regions and areas, keyed by name: WebP copies that scripts/region-art.mjs
 * writes to public/art/regions/ (kept out of git). Empty when the script hasn't run.
 */
export type RegionArtManifest = Record<
  string,
  {
    card: string;
    /** The stage image, up to 3840px wide, with a 1920px copy for smaller screens. */
    hero?: string;
    heroSmall?: string;
    heroWidth?: number;
    /** The area whose capture stands in when the region's own is under 4K. */
    heroFrom?: string;
    source?: string;
  }
>;

let manifestLoad: Promise<RegionArtManifest> | null = null;

export function loadRegionArtManifest(): Promise<RegionArtManifest> {
  manifestLoad ??= fetch("/art/regions/manifest.json", { headers: { Accept: "application/json" } })
    .then((res) => (res.ok ? (res.json() as Promise<RegionArtManifest>) : {}))
    .catch(() => ({}));
  return manifestLoad;
}

/** The manifest, or null while it loads (so the page doesn't flash the small art first). */
export function useRegionArtManifest(): RegionArtManifest | null {
  const [manifest, setManifest] = useState<RegionArtManifest | null>(null);
  useEffect(() => {
    let alive = true;
    void loadRegionArtManifest().then((m) => {
      if (alive) setManifest(m);
    });
    return () => {
      alive = false;
    };
  }, []);
  return manifest;
}

/**
 * A region's art: the HD copy when the manifest has one ("hero" for the stage, "card" for
 * the smaller cards), else HoYoLAB's painting. Snapshots made before gplanner kept the
 * painting only have the emblem, whose name differs from the painting's by one word.
 * Null while the manifest is still loading.
 */
export function regionArt(
  region: Pick<RegionExplorationSnapshot, "name" | "icon" | "background">,
  manifest: RegionArtManifest | null,
  size: "hero" | "card" = "hero",
): string | null {
  if (manifest === null) return null;
  const hd = manifest[region.name];
  if (hd) return size === "hero" ? (hd.heroSmall ?? hd.hero ?? hd.card) : hd.card;
  if (region.background) return region.background;
  if (region.icon && region.icon.includes("UI_ChapterIcon_")) {
    return region.icon.replace("UI_ChapterIcon_", "UI_ChapterBackground_");
  }
  return null;
}

/**
 * The stage image as a responsive set, so a 4K screen gets the 3840px copy and a laptop
 * the 1920px one. Null when the manifest has no stage image for the region.
 */
export function regionStageSet(
  name: string,
  manifest: RegionArtManifest | null,
): { src: string; srcSet: string } | null {
  const hd = manifest?.[name];
  if (!hd?.hero || !hd.heroSmall) return null;
  const width = hd.heroWidth ?? 3840;
  return {
    src: hd.heroSmall,
    srcSet: width > 1920 ? `${hd.heroSmall} 1920w, ${hd.hero} ${width}w` : `${hd.heroSmall} ${width}w`,
  };
}

/** An area's HD art, when the manifest has it. */
export function areaArt(name: string, manifest: RegionArtManifest | null): string | null {
  return manifest?.[name]?.card ?? null;
}

/**
 * The colour a region's page takes: its nation's element, and for the side areas the
 * nation they sit in. Purely a tint; regions not listed stay neutral.
 */
const REGION_ELEMENT: Record<string, string> = {
  Mondstadt: "anemo",
  Dragonspine: "cryo",
  Liyue: "geo",
  "The Chasm": "geo",
  "Chenyu Vale": "geo",
  Inazuma: "electro",
  Enkanomiya: "electro",
  Sumeru: "dendro",
  Fontaine: "hydro",
  "Sea of Bygone Eras": "hydro",
  Natlan: "pyro",
  "Ancient Sacred Mountain": "pyro",
  Snezhnaya: "cryo",
};

export function regionTint(name: string): CSSProperties {
  const element = REGION_ELEMENT[name];
  return { "--el": element ? `var(--el-${element})` : "var(--el-unknown)" } as CSSProperties;
}
