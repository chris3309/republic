import type { Appearance } from "@/lib/types";
import { cn } from "@/lib/utils";

/** A small portrait in the same colours as the citizen's sprite on the map. */
export function Avatar({
  appearance,
  alive = true,
  size = 24,
}: {
  appearance: Appearance | undefined;
  alive?: boolean;
  size?: number;
}) {
  const a = appearance ?? { skin: "#e0b48f", hair: "#4a3222", shirt: "#6b8f71", pants: "#3b3f4a" };
  return (
    <svg
      viewBox="0 0 10 10"
      width={size}
      height={size}
      shapeRendering="crispEdges"
      aria-hidden
      className={cn("shrink-0 rounded bg-stone-800", !alive && "opacity-50 grayscale")}
    >
      <rect x={1} y={7} width={8} height={3} fill={a.shirt} />
      <rect x={2} y={1} width={6} height={6} fill={a.skin} />
      <rect x={2} y={1} width={6} height={2} fill={a.hair} />
      <rect x={2} y={1} width={1} height={4} fill={a.hair} />
      <rect x={4} y={4} width={1} height={1} fill="#1c1917" />
      <rect x={6} y={4} width={1} height={1} fill="#1c1917" />
    </svg>
  );
}
