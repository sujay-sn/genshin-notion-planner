import type { CSSProperties } from "react";
import type { RegionExplorationSnapshot } from "../types/snapshot.ts";

/**
 * HoYoLAB's painting of a region. Snapshots made before gplanner kept it only have the
 * emblem, whose name differs from the painting's by one word, so that stands in for it.
 */
export function regionArt(region: Pick<RegionExplorationSnapshot, "icon" | "background">): string | null {
  if (region.background) return region.background;
  if (region.icon && region.icon.includes("UI_ChapterIcon_")) {
    return region.icon.replace("UI_ChapterIcon_", "UI_ChapterBackground_");
  }
  return null;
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
