"use client";

import { Loading } from "@/components/ui/as-of";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { CitizenIdentity, EndpointTimings, RequestTiming, TickTimings } from "@/lib/types";
import { humanize } from "@/lib/utils";
import { usePerformance } from "@/lib/viewCache";

function duration(ms: number | null) {
  if (ms === null) return "—";
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(2)} s`;
}

/** What a call was about. Triggers look like "mind:child:17" for model minds. */
function what(call: RequestTiming) {
  if (call.kind === "speech") return "Conversation";
  if (call.kind === "biography") return "Biography";
  return humanize(call.kind === "mind" ? (call.trigger.split(":")[1] ?? "decision") : call.trigger);
}

const colors = {
  running: "text-amber-200",
  returned: "text-emerald-300",
  timeout: "text-rose-300",
  failed: "text-rose-300",
};

function Ticks({ ticks }: { ticks: TickTimings }) {
  const value = (ms: number) => duration(ticks.count ? ms : null);
  return (
    <Card>
      <CardHeader>
        <CardTitle>Ticks</CardTitle>
        <span className="text-[10px] tabular-nums text-stone-400">
          {ticks.running_ms === null ? "between ticks" : `running for ${duration(ticks.running_ms)}`}
        </span>
      </CardHeader>
      <CardContent>
        <dl className="mb-2 grid grid-cols-3 gap-2 tabular-nums">
          <div title="Half of the ticks were faster"><dt>Median</dt><dd className="text-base">{value(ticks.p50_ms)}</dd></div>
          <div title="95th percentile"><dt>P95</dt><dd className="text-base">{value(ticks.p95_ms)}</dd></div>
          <div><dt>Longest</dt><dd className="text-base">{value(ticks.max_ms)}</dd></div>
        </dl>
        <p className="text-[11px] leading-relaxed text-stone-400">
          Last {ticks.count} ticks, waiting for the model included.
        </p>
      </CardContent>
    </Card>
  );
}

function Endpoints({ endpoints }: { endpoints: EndpointTimings[] }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Page requests</CardTitle>
        <span className="text-[10px] text-stone-400">slowest first</span>
      </CardHeader>
      <CardContent>
        <table className="w-full text-[11px] tabular-nums">
          <thead>
            <tr className="text-[10px] text-stone-400">
              <th className="text-left font-normal">request</th>
              <th className="text-right font-normal">median</th>
              <th className="text-right font-normal">P95</th>
              <th className="text-right font-normal">longest</th>
              <th className="text-right font-normal" title="The longest wait for a tick to finish">
                tick wait
              </th>
            </tr>
          </thead>
          <tbody>
            {endpoints.map((e) => (
              <tr key={e.endpoint} title={`${e.response.count} recent requests`}>
                <td className="break-all text-stone-200">{e.endpoint}</td>
                <td className="whitespace-nowrap pl-2 text-right">{duration(e.response.p50_ms)}</td>
                <td className="whitespace-nowrap pl-2 text-right">{duration(e.response.p95_ms)}</td>
                <td className="whitespace-nowrap pl-2 text-right">{duration(e.response.max_ms)}</td>
                <td className="whitespace-nowrap pl-2 text-right">{duration(e.lock_wait.max_ms)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </CardContent>
    </Card>
  );
}

export function PerformancePanel({
  simId,
  identities,
}: {
  simId: string;
  identities: Map<string, CitizenIdentity>;
}) {
  const view = usePerformance(simId);
  const { data, failed } = view;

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
            Tick {call.tick} · {what(call)}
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
      {!data && <Loading view={view} what="timings" />}
      {data && failed && (
        <p role="alert" className="p-2 text-amber-200">
          Couldn’t refresh timings. Retrying… Showing the last update.
        </p>
      )}
      {data && (
        <>
          <Ticks ticks={data.ticks} />
          <Endpoints endpoints={data.endpoints} />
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
