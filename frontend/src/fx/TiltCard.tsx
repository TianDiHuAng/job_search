import { useRef, type ReactNode, type PointerEvent } from "react";

/**
 * Wraps content with a restrained 3D tilt + mouse spotlight. The spotlight
 * position is exposed as CSS vars consumed by `.jp-spotlight`.
 */
export default function TiltCard({
  children,
  className = "",
  max = 5,
  spotlight = true,
}: {
  children: ReactNode;
  className?: string;
  max?: number;
  spotlight?: boolean;
}) {
  const ref = useRef<HTMLDivElement | null>(null);

  const onMove = (event: PointerEvent<HTMLDivElement>) => {
    const node = ref.current;
    if (!node) return;
    const rect = node.getBoundingClientRect();
    const px = (event.clientX - rect.left) / Math.max(rect.width, 1);
    const py = (event.clientY - rect.top) / Math.max(rect.height, 1);
    node.style.setProperty("--mx", `${px * 100}%`);
    node.style.setProperty("--my", `${py * 100}%`);
    node.style.setProperty("--rx", `${(0.5 - py) * max * 2}deg`);
    node.style.setProperty("--ry", `${(px - 0.5) * max * 2}deg`);
  };

  const onLeave = () => {
    const node = ref.current;
    if (!node) return;
    node.style.setProperty("--rx", "0deg");
    node.style.setProperty("--ry", "0deg");
  };

  return (
    <div
      ref={ref}
      onPointerMove={onMove}
      onPointerLeave={onLeave}
      className={`jp-tilt ${spotlight ? "jp-spotlight" : ""} ${className}`}
    >
      {children}
    </div>
  );
}