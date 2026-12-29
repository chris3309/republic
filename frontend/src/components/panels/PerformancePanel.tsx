"use client";

import { useEffect, useState } from "react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { api } from "@/lib/api";
import type { CitizenIdentity, ModelPerformance, RequestTiming } from "@/lib/types";
import { humanize } from "@/lib/utils";

function duration(ms: number | null) {
  if (ms === null) return "—";
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(2)} s`;
}

const colors = {
  running: "text-amber-200",
  returned: "text-emerald-300",
  timeout: "text-rose-300",
  failed: "text-rose-300",
};

export function PerformancePanel({
  simId,
  identities,
}: {
  simId: string;
  identities: Map<string, CitizenIdentity>;
}) {
  const [data, setData] = useState<ModelPerformance | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    // Model calls can hold up a tick. Poll independently, one request at a time.
    async function refresh() {
      try {
        const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(8000)]);
        const report = await api.performance(simId, signal);
        if (controller.signal.aborted) return;
        setData(report);
        setFailed(false);
      } catch {
        if (controller.signal.aborted) return;
        setFailed(true);
      }
      timer = setTimeout(refresh, 1000);
    }
    void refresh();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [simId]);

  function row(call: RequestTiming) {
    const person = identities.get(call.citizen_id);
    return (
      <li key={call.id} className="space-y-1 border-t border-stone-800 py-2">
        <div className="flex items-baseline justify-between gap-2">
          <span className="truncate font-medium text-stone-200">
            {person ? `${person.first_name} ${person.last_name}` : call.citizen_id}
          </span>
          <span className={`shrink-0 tabular-nums ${colors[call.status]}`}>
            {call.status} · {duration(call.elapsed_ms)}
          </span>
        </div>
        <div className="flex justify-between gap-2 text-[11px] text-stone-400">
          <span className="truncate" title={call.trigger}>
            Tick {call.tick} · {call.kind === "speech" ? "Conversation" : humanize(call.trigger)}
          </span>
          {call.tokens_in !== null && (
            <span className="shrink-0">{call.tokens_in} in · {call.tokens_out} out</span>
          )}
        </div>
      </li>
    );
  }

  return (
    <div className="space-y-2 p-2 text-xs">
      {failed && (
        <p role="alert" className="p-2 text-amber-200">
          Couldn’t refresh timings. Retrying… {data && "Showing the last update."}
        </p>
      )}
      {!data && !failed && <p className="p-2 text-stone-400">Loading request timings…</p>}
      {data && (
        <>
          <Card>
            <CardHeader><CardTitle>Model requests</CardTitle></CardHeader>
            <CardContent>
              <p className="break-all font-mono text-stone-200">{data.provider}</p>
              {data.provider === "mock" && (
                <p className="mt-1 text-stone-400">Local rules are active. No external model is called.</p>
              )}
              <dl className="my-3 grid grid-cols-3 gap-2 tabular-nums">
                <div><dt>Average</dt><dd className="text-base">{duration(data.average_ms)}</dd></div>
                <div title="95th percentile"><dt>P95</dt><dd className="text-base">{duration(data.p95_ms)}</dd></div>
                <div><dt>Failed</dt><dd className="text-base">{data.failures} / {data.recent.length}</dd></div>
              </dl>
              <p className="text-[11px] leading-relaxed text-stone-400">
                Up to 100 recent calls this session. Timings include retries. Failures include timeouts.
              </p>
            </CardContent>
          </Card>
          <Card>
            <CardHeader><CardTitle>In progress · {data.active.length}</CardTitle></CardHeader>
            <CardContent>
              {data.active.length ? <ul>{data.active.map(row)}</ul> : <p className="text-stone-400">No active requests.</p>}
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>Recent calls</CardTitle>
              <span className="text-[10px] text-stone-400">Tokens in / out</span>
            </CardHeader>
            <CardContent>
              {data.recent.length ? <ul>{data.recent.map(row)}</ul> : <p className="text-stone-400">No completed calls yet.</p>}
            </CardContent>
          </Card>
        </>
      )}
    </div>
  );
}
