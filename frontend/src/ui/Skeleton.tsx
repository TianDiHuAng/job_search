/** Shimmer placeholder used while a surface is loading. */
export default function Skeleton({ className = "" }: { className?: string }) {
  return <div className={`jp-skeleton ${className}`} aria-hidden />;
}