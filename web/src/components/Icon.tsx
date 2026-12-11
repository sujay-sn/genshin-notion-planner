import type { SVGProps } from "react";

type IconName =
  | "today"
  | "roster"
  | "teams"
  | "log"
  | "explore"
  | "check"
  | "map"
  | "refresh"
  | "back"
  | "clock"
  | "spark"
  | "chevron"
  | "external";

const PATHS: Record<IconName, string> = {
  // A low sun over the horizon.
  today: "M4 17h16M7.5 17a4.5 4.5 0 0 1 9 0M12 6.5V8M5.6 9.6l1 1M18.4 9.6l-1 1M3 13h1.5M19.5 13H21",
  // Three portrait cards.
  roster: "M4 6.5A1.5 1.5 0 0 1 5.5 5h3A1.5 1.5 0 0 1 10 6.5v11A1.5 1.5 0 0 1 8.5 19h-3A1.5 1.5 0 0 1 4 17.5zM14 6.5A1.5 1.5 0 0 1 15.5 5h3A1.5 1.5 0 0 1 20 6.5v11a1.5 1.5 0 0 1-1.5 1.5h-3a1.5 1.5 0 0 1-1.5-1.5z",
  // Four party slots.
  teams: "M7 9.5a2.2 2.2 0 1 0 0-4.4 2.2 2.2 0 0 0 0 4.4zM17 9.5a2.2 2.2 0 1 0 0-4.4 2.2 2.2 0 0 0 0 4.4zM3 18.5c.6-2.8 2-4.3 4-4.3s3.4 1.5 4 4.3M13 18.5c.6-2.8 2-4.3 4-4.3s3.4 1.5 4 4.3",
  // A ledger page.
  log: "M7 4h8.5L19 7.5V20H7zM15 4v4h4M10 12h6M10 15.5h6",
  // A compass with its needle.
  explore: "M12 20a8 8 0 1 0 0-16 8 8 0 0 0 0 16zM15 9l-1.8 4.2L9 15l1.8-4.2z",
  check: "M5 12.5 10 17 19 7.5",
  map: "M9 5 4 7v12l5-2 6 2 5-2V5l-5 2zM9 5v12M15 7v12",
  refresh: "M19 12a7 7 0 1 1-2.1-5M19 4.5V9h-4.5",
  back: "M14.5 6 8.5 12l6 6",
  clock: "M12 20a8 8 0 1 0 0-16 8 8 0 0 0 0 16zM12 8v4.5l3 1.8",
  spark: "M12 4v4M12 16v4M4 12h4M16 12h4",
  // Points down; turned with CSS when a disclosure opens.
  chevron: "M7 10l5 5 5-5",
  // Leaves the app (a YouTube link).
  external: "M14 5h5v5M19 5l-8 8M17 13.5v5A1.5 1.5 0 0 1 15.5 20h-10A1.5 1.5 0 0 1 4 18.5v-10A1.5 1.5 0 0 1 5.5 7h5",
};

export function Icon({ name, ...props }: { name: IconName } & SVGProps<SVGSVGElement>) {
  return (
    <svg
      viewBox="0 0 24 24"
      width="20"
      height="20"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.7}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
      {...props}
    >
      <path d={PATHS[name]} />
    </svg>
  );
}
