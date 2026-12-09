import {
  createElement,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type CSSProperties,
  type HTMLAttributes,
  type PointerEvent,
  type ReactNode,
} from "react";

/**
 * A surface made of refractive glass.
 *
 * Chromium can run an SVG filter inside `backdrop-filter`, so there the
 * backdrop is bent by a displacement map shaped like a rounded lens: flat in
 * the middle, curving towards the bezel. Other engines get a frosted blur.
 * A soft specular highlight follows the pointer on every engine.
 */

let refractionSupport: boolean | null = null;

export function supportsRefraction(): boolean {
  if (refractionSupport !== null) return refractionSupport;
  if (typeof window === "undefined" || typeof CSS === "undefined") return false;
  const brands =
    (navigator as Navigator & { userAgentData?: { brands?: { brand: string }[] } })
      .userAgentData?.brands ?? [];
  const isChromium = brands.some((b) => /Chromium|Google Chrome|Microsoft Edge/.test(b.brand));
  refractionSupport =
    isChromium &&
    CSS.supports("backdrop-filter", "url(#a) blur(1px)") &&
    !window.matchMedia("(prefers-reduced-transparency: reduce)").matches;
  return refractionSupport;
}

/** Builds an R/G displacement map for a rounded rectangle lens. */
export function buildLensMap(
  width: number,
  height: number,
  radius: number,
  bezel: number,
): string | null {
  if (width < 2 || height < 2) return null;
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;
  const img = ctx.createImageData(width, height);
  const hw = width / 2;
  const hh = height / 2;
  const r = Math.min(radius, hw, hh);

  // Signed distance to the rounded rect (negative inside).
  const sdf = (x: number, y: number) => {
    const qx = Math.abs(x - hw) - (hw - r);
    const qy = Math.abs(y - hh) - (hh - r);
    const ox = Math.max(qx, 0);
    const oy = Math.max(qy, 0);
    return Math.hypot(ox, oy) + Math.min(Math.max(qx, qy), 0) - r;
  };

  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const px = x + 0.5;
      const py = y + 0.5;
      const inside = -sdf(px, py);
      let dx = 0;
      let dy = 0;
      if (inside > 0 && inside < bezel) {
        // Inward normal = negative gradient of the distance field.
        const gx = sdf(px + 1, py) - sdf(px - 1, py);
        const gy = sdf(px, py + 1) - sdf(px, py - 1);
        const len = Math.hypot(gx, gy) || 1;
        const t = 1 - inside / bezel;
        const magnitude = t * t * t; // convex lens: strongest right at the rim
        dx = (-gx / len) * magnitude;
        dy = (-gy / len) * magnitude;
      }
      const i = (y * width + x) * 4;
      img.data[i] = Math.round(127.5 + dx * 127.5);
      img.data[i + 1] = Math.round(127.5 + dy * 127.5);
      img.data[i + 2] = 128;
      img.data[i + 3] = 255;
    }
  }
  ctx.putImageData(img, 0, 0);
  return canvas.toDataURL();
}

type GlassTag = "div" | "nav" | "section" | "header" | "aside";

export interface LiquidGlassProps extends HTMLAttributes<HTMLElement> {
  as?: GlassTag;
  /** Corner radius in px; must match the CSS border-radius. */
  radius?: number;
  /** Width of the curved rim in px. */
  bezel?: number;
  /** Displacement strength in px. */
  strength?: number;
  children?: ReactNode;
}

export function LiquidGlass({
  as = "div",
  radius = 24,
  bezel = 22,
  strength = 34,
  className,
  style,
  children,
  onPointerMove,
  onPointerLeave,
  ...rest
}: LiquidGlassProps) {
  const ref = useRef<HTMLElement | null>(null);
  const filterId = `lg-${useId().replace(/[^a-zA-Z0-9_-]/g, "")}`;
  const [size, setSize] = useState<{ w: number; h: number } | null>(null);
  const [map, setMap] = useState<string | null>(null);
  const [refract, setRefract] = useState(false);

  useLayoutEffect(() => {
    setRefract(supportsRefraction());
  }, []);

  useEffect(() => {
    const el = ref.current;
    if (!el || !refract || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => {
      const box = entry.borderBoxSize?.[0];
      const w = Math.round(box ? box.inlineSize : entry.contentRect.width);
      const h = Math.round(box ? box.blockSize : entry.contentRect.height);
      setSize((prev) => (prev && prev.w === w && prev.h === h ? prev : { w, h }));
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, [refract]);

  useEffect(() => {
    if (!refract || !size) return;
    setMap(buildLensMap(size.w, size.h, radius, bezel));
  }, [refract, size, radius, bezel]);

  function handlePointerMove(event: PointerEvent<HTMLElement>) {
    const el = ref.current;
    if (el) {
      const rect = el.getBoundingClientRect();
      el.style.setProperty("--mx", `${event.clientX - rect.left}px`);
      el.style.setProperty("--my", `${event.clientY - rect.top}px`);
      el.dataset.lit = "true";
    }
    onPointerMove?.(event);
  }

  function handlePointerLeave(event: PointerEvent<HTMLElement>) {
    if (ref.current) delete ref.current.dataset.lit;
    onPointerLeave?.(event);
  }

  const glassStyle: CSSProperties = { ...style, "--glass-radius": `${radius}px` } as CSSProperties;
  if (refract && map) {
    const filter = `url(#${filterId}) blur(var(--glass-blur, 14px)) saturate(var(--glass-saturate, 1.7))`;
    glassStyle.backdropFilter = filter;
    (glassStyle as Record<string, string>).WebkitBackdropFilter = filter;
  }

  const filterSvg =
    refract && map && size ? (
      <svg className="lg-defs" aria-hidden="true" width="0" height="0" focusable="false">
        <filter
          id={filterId}
          x="0"
          y="0"
          width={size.w}
          height={size.h}
          filterUnits="userSpaceOnUse"
          primitiveUnits="userSpaceOnUse"
          colorInterpolationFilters="sRGB"
        >
          <feImage
            href={map}
            x="0"
            y="0"
            width={size.w}
            height={size.h}
            preserveAspectRatio="none"
            result="lens"
          />
          <feDisplacementMap
            in="SourceGraphic"
            in2="lens"
            scale={strength}
            xChannelSelector="R"
            yChannelSelector="G"
          />
        </filter>
      </svg>
    ) : null;

  return createElement(
    as,
    {
      ...rest,
      ref,
      className: `glass${refract && map ? " is-refracting" : ""}${className ? ` ${className}` : ""}`,
      style: glassStyle,
      onPointerMove: handlePointerMove,
      onPointerLeave: handlePointerLeave,
    },
    filterSvg,
    children,
  );
}
