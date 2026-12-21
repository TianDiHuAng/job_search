import { useRef, type ReactNode, type PointerEvent } from "react";

/**
 * Ambient pointer parallax: sets `--px` / `--py` (-1..1) on the container.
 * Descendants opt in with `.jp-depth` and `style={{ "--depth": 18 }}`.
 */
export default function Parallax({
  children,
  className = "",
  strength = 1,
}: {
  children: ReactNode;
  className?: string;
  strength?: number;
}) {
  const ref = useRef<HTMLDivElement | null>(null);

  const onMove = (event: PointerEvent<HTMLDivElement>) => {
    const node = ref.current;
    if (!node) return;
    const rect = node.getBoundingClientRect();
    const px = ((event.clientX - rect.left) / Math.max(rect.width, 1) - 0.5) * 2 * strength;
    const py = ((event.clientY - rect.top) / Math.max(rect.height, 1) - 0.5) * 2 * strength;
    node.style.setProperty("--px", px.toFixed(3));
    node.style.setProperty("--py", py.toFixed(3));
  };

  const onLeave = () => {
    const node = ref.current;
    if (!node) return;
    node.style.setProperty("--px", "0");
    node.style.setProperty("--py", "0");
  };

  return (
    <div
      ref={ref}
      onPointerMove={onMove}
      onPointerLeave={onLeave}
      className={`jp-parallax ${className}`}
    >
      {children}
    </div>
  );
}