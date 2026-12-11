import { useState, type CSSProperties, type ReactNode } from "react";
import type { CharacterEntrySnapshot } from "../types/snapshot.ts";
import { getCharacterInitials, getElementStyle, sanitizeImageSrc } from "../lib/elements.ts";
import { characterArt } from "../lib/derive.ts";

/** An external image that fades in when loaded and disappears cleanly if it fails. */
export function Img({
  src,
  alt,
  className,
  style,
  fallback = null,
  eager = false,
  srcSet,
  sizes,
}: {
  src: string | null | undefined;
  alt: string;
  className?: string;
  style?: CSSProperties;
  fallback?: ReactNode;
  eager?: boolean;
  /** Only paths on this site; anything else is dropped. */
  srcSet?: string;
  sizes?: string;
}) {
  const safe = sanitizeImageSrc(src ?? null);
  const [state, setState] = useState<"loading" | "ok" | "broken">("loading");
  const [lastSrc, setLastSrc] = useState(safe);
  if (safe !== lastSrc) {
    setLastSrc(safe);
    setState("loading");
  }
  if (!safe || state === "broken") return <>{fallback}</>;
  return (
    <img
      src={safe}
      srcSet={srcSet && /^[\w\-./ ,]+$/.test(srcSet) && srcSet.startsWith("/") ? srcSet : undefined}
      sizes={srcSet ? sizes : undefined}
      alt={alt}
      className={className}
      style={style}
      data-state={state}
      loading={eager ? "eager" : "lazy"}
      decoding="async"
      referrerPolicy="no-referrer"
      onLoad={() => setState("ok")}
      onError={() => setState("broken")}
    />
  );
}

export function elementVar(element: string | null | undefined): CSSProperties {
  const key = getElementStyle(element).key.toLowerCase();
  return { "--el": `var(--el-${key})` } as CSSProperties;
}

export function Avatar({
  char,
  name,
  size = "md",
  ring = false,
}: {
  char: CharacterEntrySnapshot | null;
  name: string;
  size?: "sm" | "md" | "lg";
  ring?: boolean;
}) {
  const art = characterArt(char);
  return (
    <span
      className={`avatar avatar-${size}${ring ? " has-ring" : ""}`}
      style={elementVar(char?.roster?.element)}
      title={name}
    >
      <Img
        src={art.avatar}
        alt={name}
        fallback={<span className="avatar-initials">{getCharacterInitials(name)}</span>}
      />
    </span>
  );
}

export function AvatarStack({
  names,
  resolve,
  max = 4,
}: {
  names: readonly string[];
  resolve: (name: string) => CharacterEntrySnapshot | null;
  max?: number;
}) {
  if (names.length === 0) return null;
  const shown = names.slice(0, max);
  const extra = names.length - shown.length;
  return (
    <span className="avatar-stack" aria-label={`For ${names.join(", ")}`}>
      {shown.map((name) => (
        <Avatar key={name} char={resolve(name)} name={name} size="sm" ring />
      ))}
      {extra > 0 ? <span className="avatar-more">+{extra}</span> : null}
    </span>
  );
}

/** Six constellation stars, lit up to the character's constellation level. */
export function Constellation({ level }: { level: number }) {
  const lit = Math.max(0, Math.min(6, Math.round(level)));
  return (
    <span className="constellation" role="img" aria-label={`Constellation ${lit} of 6`}>
      {Array.from({ length: 6 }, (_, i) => (
        <svg key={i} viewBox="0 0 12 12" className={i < lit ? "is-lit" : undefined} aria-hidden="true">
          <path d="M6 0.6 7.4 4.6 11.4 6 7.4 7.4 6 11.4 4.6 7.4 0.6 6 4.6 4.6Z" />
        </svg>
      ))}
    </span>
  );
}

export function ElementMark({ element }: { element: string | null | undefined }) {
  const style = getElementStyle(element);
  return (
    <span className="element-mark" style={elementVar(element)}>
      <span className="element-gem" aria-hidden="true" />
      {style.label}
    </span>
  );
}

export function Rarity({ value }: { value: number | null | undefined }) {
  if (!value) return null;
  return (
    <span className={`rarity rarity-${value}`} aria-label={`${value} star`}>
      {"★".repeat(Math.min(5, Math.max(1, value)))}
    </span>
  );
}
