export type ElementKey =
  | "Pyro"
  | "Hydro"
  | "Anemo"
  | "Electro"
  | "Dendro"
  | "Cryo"
  | "Geo"
  | "Unknown";

export interface ElementStyle {
  key: ElementKey;
  label: string;
  symbol: string;
  badgeClass: string;
}

const ELEMENT_MAP: Record<string, ElementStyle> = {
  pyro: {
    key: "Pyro",
    label: "Pyro",
    symbol: "🔥",
    badgeClass: "el-pyro",
  },
  hydro: {
    key: "Hydro",
    label: "Hydro",
    symbol: "💧",
    badgeClass: "el-hydro",
  },
  anemo: {
    key: "Anemo",
    label: "Anemo",
    symbol: "🌪",
    badgeClass: "el-anemo",
  },
  electro: {
    key: "Electro",
    label: "Electro",
    symbol: "⚡",
    badgeClass: "el-electro",
  },
  dendro: {
    key: "Dendro",
    label: "Dendro",
    symbol: "🌿",
    badgeClass: "el-dendro",
  },
  cryo: {
    key: "Cryo",
    label: "Cryo",
    symbol: "❄",
    badgeClass: "el-cryo",
  },
  geo: {
    key: "Geo",
    label: "Geo",
    symbol: "🪨",
    badgeClass: "el-geo",
  },
};

export const ELEMENT_OPTIONS: ElementKey[] = [
  "Pyro",
  "Hydro",
  "Anemo",
  "Electro",
  "Dendro",
  "Cryo",
  "Geo",
];

export function getElementStyle(element: string | null | undefined): ElementStyle {
  if (!element) {
    return {
      key: "Unknown",
      label: "Unaligned",
      symbol: "✦",
      badgeClass: "el-unknown",
    };
  }
  const normalized = element.trim().toLowerCase();
  return (
    ELEMENT_MAP[normalized] ?? {
      key: "Unknown",
      label: element.trim() || "Unaligned",
      symbol: "✦",
      badgeClass: "el-unknown",
    }
  );
}

/**
 * Allows only safe http: / https: external URLs.
 * Rejects javascript:, data:, vbscript:, file:, relative paths, and control characters.
 */
export function sanitizeHttpUrl(raw: string | null | undefined): string | null {
  if (typeof raw !== "string") {
    return null;
  }
  const trimmed = raw.trim();
  if (!trimmed) {
    return null;
  }
  // Reject ASCII control chars (including embedded newlines/tabs used to bypass schemes)
  for (let i = 0; i < trimmed.length; i++) {
    const code = trimmed.charCodeAt(i);
    if (code <= 0x1f || code === 0x7f) {
      return null;
    }
  }
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
      return null;
    }
    if (!parsed.hostname) {
      return null;
    }
    return parsed.href;
  } catch {
    return null;
  }
}

export function getCharacterInitials(name: string): string {
  const parts = name
    .trim()
    .split(/\s+/)
    .filter((part) => part.length > 0);
  if (parts.length === 0) {
    return "?";
  }
  if (parts.length === 1) {
    return parts[0].slice(0, 2).toUpperCase();
  }
  return `${parts[0][0]}${parts[parts.length - 1][0]}`.toUpperCase();
}

export function formatRarityStars(rarity: number | null | undefined): string {
  if (typeof rarity !== "number" || !Number.isFinite(rarity) || rarity <= 0) {
    return "";
  }
  const clamped = Math.min(Math.max(Math.round(rarity), 1), 5);
  return "★".repeat(clamped);
}

/**
 * An image source: a safe http(s) URL, or a path on this site such as
 * /art/regions/natlan-2560.webp (letters, digits, - _ . / only; never //host).
 */
export function sanitizeImageSrc(raw: string | null | undefined): string | null {
  if (typeof raw === "string" && /^\/(?!\/)[\w\-./]+$/.test(raw) && !raw.includes("..")) return raw;
  return sanitizeHttpUrl(raw);
}
