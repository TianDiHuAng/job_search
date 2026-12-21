import type { ReactNode } from "react";

/** Seamless horizontal marquee; content is duplicated for a gapless loop. */
export default function Marquee({
  children,
  duration = 26,
  className = "",
}: {
  children: ReactNode;
  duration?: number;
  className?: string;
}) {
  return (
    <div className={`jp-marquee ${className}`}>
      <div className="jp-marquee-track" style={{ animationDuration: `${duration}s` }}>
        <div className="flex shrink-0 items-center gap-8">{children}</div>
        <div className="flex shrink-0 items-center gap-8" aria-hidden>
          {children}
        </div>
      </div>
    </div>
  );
}