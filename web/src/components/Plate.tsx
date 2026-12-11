import { useState, type CSSProperties, type ReactNode } from "react";
import { sanitizeHttpUrl } from "../lib/elements.ts";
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
 * A region's painting, lit up to how far it's explored and washed out in ink beyond that,
 * with a fine gold line where the light stops. Without a painting it's a plate of contour
 * lines. `intro` plays the reveal once when the plate first appears.
 */
export function Plate({
  src,
  pct,
  intro = false,
  className,
  children,
}: {
  src: string | null;
  pct: number;
  intro?: boolean;
  className?: string;
  children?: ReactNode;
}) {
  const safe = sanitizeHttpUrl(src);
  const [broken, setBroken] = useState<string | null>(null);
  const clamped = Math.max(0, Math.min(100, pct));
  const hasArt = safe !== null && broken !== safe;
  const classes = ["plate"];
  if (!hasArt) classes.push("is-blank");
  if (intro) classes.push("is-intro");
  if (clamped <= 0) classes.push("is-dark");
  if (clamped >= 100) classes.push("is-lit");
  if (className) classes.push(className);
  return (
    <div className={classes.join(" ")} style={{ "--pct": `${clamped}%` } as CSSProperties}>
      <div className="plate-art" aria-hidden="true">
        {hasArt ? (
          <>
            <img
              className="plate-ink"
              src={safe}
              alt=""
              decoding="async"
              loading={intro ? "eager" : "lazy"}
              referrerPolicy="no-referrer"
              onError={() => setBroken(safe)}
            />
            <img
              className="plate-lit"
              src={safe}
              alt=""
              decoding="async"
              loading={intro ? "eager" : "lazy"}
              referrerPolicy="no-referrer"
            />
          </>
        ) : null}
        <span className="plate-edge" />
      </div>
      {children}
    </div>
  );
}
