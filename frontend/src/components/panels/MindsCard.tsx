"use client";

import { Loading } from "@/components/ui/as-of";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { MindGroup, MindsView } from "@/lib/types";
import { credits, humanize, pct } from "@/lib/utils";
import { useMinds } from "@/lib/viewCache";

const whole = (n: number) => Math.round(n).toLocaleString("en-US");

/** What the comparison shows, by its name in the API. */
const OUTCOMES: [key: string, label: string, format: (n: number) => string][] = [
  ["alive", "Alive", whole],
  ["mean_wealth", "Mean savings", credits],
  ["median_wealth", "Median savings", credits],
  ["trust_received", "Trust received", (n) => n.toFixed(2)],
  ["promises_kept", "Promises kept", whole],
  ["promises_broken", "Promises broken", whole],
  ["businesses_founded", "Businesses founded", whole],
  ["businesses_failed", "Businesses failed", whole],
  ["with_partner", "Have a partner", whole],
  ["children", "Children", whole],
  ["friends_each", "Friends each", (n) => n.toFixed(1)],
  ["council_seats", "Council seats", whole],
  ["thefts", "Thefts committed", whole],
  ["model_calls", "Model calls", whole],
  ["model_fallbacks", "Left to the rules, lines included", whole],
];

function Groups({ groups }: { groups: MindGroup[] }) {
  // In most towns nobody can steal, and a row of zeros would say nothing.
  const anyThefts = groups.some((g) => (g.outcomes.thefts ?? 0) > 0);
  const rows = OUTCOMES.filter(([key]) => key !== "thefts" || anyThefts);
  return (
    <table className="w-full text-[11px] tabular-nums">
      <thead>
        <tr className="text-[10px] text-stone-400">
          <th className="text-left font-normal">
            <span className="sr-only">outcome</span>
          </th>
          {groups.map((g) => (
            <th key={g.mind} className="pl-2 text-right font-normal">
              {g.mind === "model" ? "model minds" : "rules"} ({g.people})
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map(([key, label, format]) => (
          <tr key={key}>
            <td className="text-stone-300">{label}</td>
            {groups.map((g) => (
              <td key={g.mind} className="pl-2 text-right text-stone-100">
                {g.people ? format(g.outcomes[key] ?? 0) : "–"}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** Fewer decisions than this in a day say little about the model's speed. */
const ENOUGH = 10;

function TooSlow({ data }: { data: MindsView }) {
  if (data.lately < ENOUGH || data.lately_too_slow * 2 <= data.lately) return null;
  return (
    <p role="status" className="mb-2 rounded-md border border-amber-200/30 bg-amber-200/10 p-2 text-[11px] text-amber-100">
      The model was too slow for {data.lately_too_slow} of the last day&apos;s {data.lately} decisions, so the rules made
      them. Use a faster model, or create a town with fewer model minds or one that waits for every answer.
    </p>
  );
}

function Queue({ data }: { data: MindsView }) {
  const seconds = (ms: number) => (ms ? `${(ms / 1000).toFixed(1)} s` : "–");
  return (
    <>
      <dl className="mb-2 grid grid-cols-4 gap-2 tabular-nums">
        <div title="Questions the model has not answered yet">
          <dt>Waiting</dt>
          <dd className="text-base">{data.waiting}</dd>
        </div>
        <div title="Settled by the model, or by an earlier answer of its">
          <dt>Done</dt>
          <dd className="text-base">{data.done}</dd>
        </div>
        <div title="No answer in time, so the rules decided">
          <dt>Late</dt>
          <dd className="text-base">{data.late}</dd>
        </div>
        <div title="All decisions left to the rules, late ones included">
          <dt>To rules</dt>
          <dd className="text-base">{data.fallbacks}</dd>
        </div>
      </dl>
      <table className="w-full text-[11px] tabular-nums">
        <thead>
          <tr className="text-[10px] text-stone-400">
            <th className="text-left font-normal">decision</th>
            <th className="pl-2 text-right font-normal">wait</th>
            <th className="pl-2 text-right font-normal">model</th>
            <th className="pl-2 text-right font-normal" title="Answered as the same question was before">
              reused
            </th>
            <th className="pl-2 text-right font-normal">rules</th>
            <th className="pl-2 text-right font-normal">time</th>
          </tr>
        </thead>
        <tbody>
          {data.kinds.map((k) => {
            const reasons = Object.entries(k.fallback);
            return (
              <tr key={k.kind} title={reasons.map(([why, n]) => `${humanize(why)}: ${n}`).join(", ") || undefined}>
                <td className="text-stone-200">{k.label}</td>
                <td className="pl-2 text-right">{k.waiting}</td>
                <td className="pl-2 text-right">{k.model}</td>
                <td className="pl-2 text-right">{k.cache}</td>
                <td className={`pl-2 text-right ${reasons.length ? "text-amber-200" : ""}`}>
                  {reasons.reduce((sum, [, n]) => sum + n, 0)}
                </td>
                <td className="whitespace-nowrap pl-2 text-right">{seconds(k.mean_latency_ms)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </>
  );
}

/** Model minds next to rule-based ones, and how well the model keeps up. */
export function MindsCard({ simId }: { simId: string }) {
  const view = useMinds(simId);
  const data = view.data;
  if (!data) return <Loading view={view} what="minds" />;
  const everUsed = data.asked > 0 || data.in_use;
  if (!everUsed) return null;
  return (
    <>
      <Card>
        <CardHeader>
          <CardTitle>Minds</CardTitle>
          <span className="text-[10px] text-stone-400">
            {data.lines > 0 && `model wrote ${pct(data.lines_by_model / data.lines)} of their lines`}
          </span>
        </CardHeader>
        <CardContent>
          <Groups groups={data.groups} />
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Questions to the model</CardTitle>
          <span className="text-[10px] text-stone-400">
            {data.waits ? "ticks wait for answers" : "the town slows down for answers"}
          </span>
        </CardHeader>
        <CardContent className="text-xs">
          <TooSlow data={data} />
          <Queue data={data} />
        </CardContent>
      </Card>
    </>
  );
}
