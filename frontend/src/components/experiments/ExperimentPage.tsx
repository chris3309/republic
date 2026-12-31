"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ComparisonView } from "@/components/experiments/ComparisonView";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ApiError, api } from "@/lib/api";
import { duration } from "@/lib/experiments";
import type { ExperimentView } from "@/lib/types";
import { humanize } from "@/lib/utils";

const REFRESH_MS = 1000;
const RETRY_MS = 3000;

/** The experiment, asked for again until it has ended. */
function useExperiment(id: string) {
  const [view, setView] = useState<ExperimentView | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | null = null;
    const load = async () => {
      try {
        const v = await api.experiment(id);
        if (cancelled) return;
        setView(v);
        setError(null);
        if (v.experiment.state === "running") timer = setTimeout(load, REFRESH_MS);
      } catch (e) {
        if (cancelled) return;
        if (e instanceof ApiError && e.reason === "experiment not found") {
          setView(null);
          setError("This experiment is not on the server. Its results may have been removed, or the server restarted while it ran.");
          return;
        }
        setError(`Can't reach the server (${String(e)}). Trying again...`);
        timer = setTimeout(load, RETRY_MS);
      }
    };
    void load();
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, [id]);

  return { view, error };
}

export function ExperimentPage({ id }: { id: string }) {
  const { view, error } = useExperiment(id);
  const e = view?.experiment;
  return (
    <div className="mx-auto max-w-5xl px-6 py-10">
      <Link href="/experiments" className="text-xs text-stone-400 hover:text-stone-200">
        ← Experiments
      </Link>
      {error && (
        <p role="alert" className="mt-4 text-xs text-amber-200">
          {error}
        </p>
      )}
      {!e && !error && <p className="mt-4 text-sm text-stone-400">Loading...</p>}
      {view && e && (
        <>
          <header className="mt-2 mb-6 max-w-3xl">
            <h1 className="text-2xl font-semibold tracking-wide text-stone-100">{e.title}</h1>
            <p className="mt-2 text-sm leading-relaxed text-stone-300">{e.question}</p>
            <p className="mt-2 text-[11px] text-stone-400">
              {e.population} citizens · {e.days} days · seeds {e.seeds.join(", ")}
            </p>
          </header>
          {view.comparison ? (
            <ComparisonView comparison={view.comparison} labels={view.labels} report={view.report} days={e.days} />
          ) : (
            <Progress view={view} />
          )}
        </>
      )}
    </div>
  );
}

/** Which towns are done: a row for every version, a column for every seed. */
function Progress({ view }: { view: ExperimentView }) {
  const e = view.experiment;
  const [stopping, setStopping] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);
  const done = new Map(view.runs.map((r) => [`${r.arm}:${r.seed}`, r]));

  const stop = async () => {
    setStopping(true);
    setFailed(null);
    try {
      await api.stopExperiment(e.id);
      // The page notices by itself the next time it asks.
    } catch (err) {
      setFailed(String(err));
      setStopping(false);
    }
  };

  const title = {
    running: e.runs_done === e.runs_total ? "Writing the report" : "Running",
    stopped: "Stopped",
    failed: "Failed",
    finished: "Finished",
  }[e.state];

  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
        {e.state === "running" && (
          <Button onClick={() => void stop()} disabled={stopping}>
            {stopping ? "Stopping..." : "Stop"}
          </Button>
        )}
      </CardHeader>
      <CardContent className="space-y-3">
        <div
          className="h-2 overflow-hidden rounded bg-stone-800"
          role="progressbar"
          aria-label="Towns done"
          aria-valuemin={0}
          aria-valuemax={e.runs_total}
          aria-valuenow={e.runs_done}
        >
          <div className="h-full rounded bg-amber-200/70" style={{ width: `${(e.runs_done / e.runs_total) * 100}%` }} />
        </div>
        <p className="text-xs tabular-nums text-stone-300">
          {e.runs_done} of {e.runs_total} towns done
          {e.elapsed_seconds !== null && ` · ${duration(e.elapsed_seconds)}`}
        </p>
        {e.state === "stopped" && (
          <p className="text-xs text-stone-400">It was stopped before any seed had finished in every version, so there is no comparison.</p>
        )}
        {(e.error ?? failed) && (
          <p role="alert" className="text-xs text-rose-300">
            {e.error ?? failed}
          </p>
        )}
        <div className="overflow-x-auto">
          <table className="text-[11px] tabular-nums">
            <thead>
              <tr className="text-left text-stone-400">
                <th className="py-1 pr-4 font-medium">Citizens at the end</th>
                {e.seeds.map((s) => (
                  <th key={s} className="px-3 py-1 text-right font-medium">
                    seed {s}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {e.arms.map((arm) => (
                <tr key={arm} className="border-t border-stone-800">
                  <th className="py-1.5 pr-4 text-left font-medium text-stone-200">{humanize(arm)}</th>
                  {e.seeds.map((s) => (
                    <td key={s} className="px-3 py-1.5 text-right text-stone-200">
                      {done.get(`${arm}:${s}`)?.population ?? <span className="text-stone-600">–</span>}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </CardContent>
    </Card>
  );
}
