import type { ReactNode } from "react";

/**
 * JobPilot brand mark: a crisp inline paper-plane glyph on an indigo tile.
 * Rendered with SVG (never an <img>) so it inherits `currentColor` and stays
 * sharp at any size. Purely decorative — the wordmark carries the name.
 */
export function BrandMark({ className = "" }: { className?: string }) {
  return (
    <span className={`jp-brand-mark ${className}`} aria-hidden="true">
      <svg
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth={1.9}
        strokeLinecap="round"
        strokeLinejoin="round"
        className="h-[18px] w-[18px]"
      >
        <path d="m21.6 2.4-7.1 19.2-3.7-8.4-8.4-3.7Z" />
        <path d="M21.6 2.4 10.8 13.2" />
      </svg>
    </span>
  );
}

/**
 * Full lockup: mark tile + "JobPilot" wordmark. `className` styles the wrapper
 * (e.g. text color on a dark hero), `wordmarkClassName` the label only.
 */
export function Brand({
  className = "",
  wordmarkClassName = "",
  suffix,
}: {
  className?: string;
  wordmarkClassName?: string;
  suffix?: ReactNode;
}) {
  return (
    <span className={`jp-brand ${className}`}>
      <BrandMark />
      <span className={wordmarkClassName}>JobPilot</span>
      {suffix}
    </span>
  );
}
