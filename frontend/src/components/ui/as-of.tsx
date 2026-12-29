import type { SimulationSummary } from "@/lib/types";
import type { View } from "@/lib/viewCache";
import { clockAt } from "@/lib/utils";

/** Which moment a panel shows. With a slow model that can be a tick or more ago. */
export function AsOf({
  view,
  summary,
}: {
  view: View<{ as_of_tick: number }>;
  summary: SimulationSummary | null;
}) {
  if (!view.data || !summary) return null;
  const behind = Math.max(0, summary.tick - view.data.as_of_tick);
  return (
    <p className="px-1 text-[10px] tabular-nums text-stone-500">
      As of {clockAt(summary, view.data.as_of_tick)}
      {behind > 0 && `, ${behind} ${behind === 1 ? "tick" : "ticks"} ago`}
      {view.failed && (
        <span role="alert" className="text-amber-200">
          {" "}
          · couldn’t refresh, retrying…
        </span>
      )}
    </p>
  );
}

/** What a panel says until its first answer arrives. */
export function Loading({ view, what }: { view: View<unknown>; what: string }) {
  return view.failed ? (
    <p role="alert" className="p-4 text-xs text-amber-200">
      Couldn’t load {what}. Retrying…
    </p>
  ) : (
    <p className="p-4 text-xs text-stone-500">Loading {what}…</p>
  );
}
