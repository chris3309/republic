import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { CitizenDetail, DayItem, MindDecision, SimulationSummary } from "@/lib/types";
import { clockAt, humanize } from "@/lib/utils";

const SETTLED: Record<MindDecision["decided_by"], string> = {
  model: "model",
  cache: "model, as before",
  fallback: "rules",
  rules: "rules",
};

function PlanItem({ item, summary }: { item: DayItem; summary: SimulationSummary }) {
  const missed = !item.done && item.to_tick <= summary.tick;
  return (
    <li className="flex gap-2">
      <span className="w-9 shrink-0 tabular-nums text-stone-500">{clockAt(summary, item.from_tick)}</span>
      <span className={item.done ? "text-emerald-300" : missed ? "text-stone-500" : "text-stone-200"}>
        {item.what}
        {item.done && " (done)"}
        {missed && " (not done)"}
      </span>
    </li>
  );
}

/** A model mind's plan for today and its latest decisions. Shows nothing for rule-based citizens. */
export function MindSection({ d, summary }: { d: CitizenDetail; summary: SimulationSummary | null }) {
  if (d.identity.mind === "rules" && d.mind_log.length === 0) return null;
  return (
    <Card>
      <CardHeader>
        <CardTitle>Mind</CardTitle>
        <span className="text-[10px] text-stone-400">
          {d.identity.mind === "model" ? "a model makes the bigger decisions" : "back on the rules"}
        </span>
      </CardHeader>
      <CardContent className="space-y-2 text-[11px]">
        {d.day_plan && summary && (
          <div>
            <p className="text-[10px] text-stone-500">Plan for today</p>
            <ul>
              {d.day_plan.items.map((item) => (
                <PlanItem key={`${item.kind}:${item.target ?? ""}`} item={item} summary={summary} />
              ))}
            </ul>
            {d.day_plan.why && <p className="mt-0.5 italic text-stone-400">“{d.day_plan.why}”</p>}
          </div>
        )}
        {d.minds_waiting.length > 0 && (
          <p className="text-amber-200">Thinking about: {d.minds_waiting.join(" ")}</p>
        )}
        <ul className="space-y-1.5">
          {d.mind_log.slice(0, 6).map((m, i) => (
            <li key={`${m.tick}-${m.kind}-${i}`} className="border-t border-stone-800 pt-1">
              <div className="flex justify-between gap-2">
                <span className="text-stone-400">{m.question}</span>
                <span
                  className={`shrink-0 text-[10px] ${m.decided_by === "fallback" ? "text-amber-200" : "text-stone-500"}`}
                  title={m.latency_ms ? `answered in ${(m.latency_ms / 1000).toFixed(1)} s` : undefined}
                >
                  {SETTLED[m.decided_by]}
                  {m.reason && ` (${humanize(m.reason)})`}
                </span>
              </div>
              <p className="text-stone-100">{m.choice}</p>
              {m.why && <p className="italic text-stone-400">“{m.why}”</p>}
            </li>
          ))}
        </ul>
        {d.mind_log.length === 0 && <p className="text-stone-500">Nothing decided yet.</p>}
      </CardContent>
    </Card>
  );
}
