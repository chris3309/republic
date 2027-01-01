"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { ApiError, api } from "@/lib/api";
import type { SimulationSummary } from "@/lib/types";

/** Says that an error stopped the town, and offers the last saved snapshot to go on from. */
export function FailureBanner({ summary, failure }: { summary: SimulationSummary; failure: string }) {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  const goBack = async () => {
    setBusy(true);
    setProblem(null);
    try {
      const last = (await api.snapshots(summary.id)).at(-1); // oldest first
      if (last) await api.restore(summary.id, last.id);
      else setProblem("There is no saved snapshot of this town.");
    } catch (e) {
      setProblem((e instanceof ApiError && e.reason) || "The server did not answer.");
    }
    setBusy(false);
  };

  return (
    <div role="alert" className="flex shrink-0 items-center gap-3 border-b border-rose-900 bg-rose-950 px-4 py-2 text-xs text-rose-100">
      <p className="min-w-0 flex-1">
        An error stopped this town on day {summary.day + 1}: <span className="font-mono">{failure}</span>. You can go on
        from the last saved snapshot, at most a day earlier. The server&apos;s log has the details.
        {problem && <span className="block text-rose-300">{problem}</span>}
      </p>
      <Button onClick={() => void goBack()} disabled={busy}>
        {busy ? "Going back..." : "Go back to the last snapshot"}
      </Button>
    </div>
  );
}
