import type { CSSProperties } from "react";

/**
 * Shared-element morph between a character's thumbnail and their detail hero.
 *
 * View transitions skip entirely when two elements share a name, so exactly
 * one thumbnail may carry it at a time:
 * - on the way in, the clicked thumbnail claims it just before navigating;
 * - on the way back, the thumbnail of the character you just viewed claims it
 *   while rendering, so the hero morphs back into the right tile.
 */
export const CHAR_ART_NAME = "char-art";

let lastViewedCharacter: string | null = null;

export function rememberViewedCharacter(key: string) {
  lastViewedCharacter = key;
}

export function charArtStyle(charKey: string): CSSProperties {
  return lastViewedCharacter === charKey ? { viewTransitionName: CHAR_ART_NAME } : {};
}

/** Call from a thumbnail's click handler, before the router navigates. */
export function claimCharArt(target: Element | null) {
  if (!(target instanceof HTMLElement)) return;
  document.querySelectorAll<HTMLElement>("[data-char-art]").forEach((el) => {
    if (el !== target) el.style.viewTransitionName = "";
  });
  target.style.viewTransitionName = CHAR_ART_NAME;
}
