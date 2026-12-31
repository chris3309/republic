import { LineChart } from "@/components/charts/LineChart";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { figure } from "@/lib/experiments";
import type { ArmSummary, Comparison } from "@/lib/types";
import { cn, humanize } from "@/lib/utils";

/** One colour per version, in order; told apart also by people with colour blindness. No preset has more. */
const COLOURS = ["#338ced", "#e76624", "#00a888", "#d28e05"];

/** What a finished experiment found. The numbers are the report's; nothing is worked out here. */
export function ComparisonView({
  comparison: c,
  labels,
  report,
  days,
}: {
  comparison: Comparison;
  labels: Record<string, string>;
  report: string | null;
  days: number;
}) {
  const name = (metric: string) => labels[metric] ?? humanize(metric);
  const colour = (i: number) => COLOURS[i] ?? "#8a8378";
  const violations = c.arms.reduce((n, a) => n + a.invariant_violations, 0);
  const stoppedEarly = c.limitations.find((l) => l.startsWith("It was stopped early"));
  const charted = c.metrics.filter((m) => c.arms.every((a) => a.trajectory[m]));

  return (
    <div className="space-y-4">
      {violations > 0 && (
        <p role="alert" className="text-xs text-rose-300">
          The engine&apos;s own checks failed {violations} times in these runs, so don&apos;t rely on the numbers.
        </p>
      )}
      {stoppedEarly && (
        <p role="status" className="text-xs text-amber-200">
          {stoppedEarly}
        </p>
      )}
      <Card>
        <CardHeader>
          <CardTitle>What was compared</CardTitle>
        </CardHeader>
        <CardContent className="space-y-2 text-xs leading-relaxed text-stone-300">
          <p>{c.description}</p>
          <ul className="space-y-1">
            {c.arms.map((a, i) => (
              <li key={a.arm}>
                <Swatch colour={colour(i)} />
                <span className="font-medium text-stone-100">{humanize(a.arm)}</span>
                {a.arm === c.baseline && a.arm !== "baseline" && <span className="text-stone-400"> (baseline)</span>}: {a.description}
                {a.arm !== c.baseline && <span className="text-stone-400"> {divergence(a)}</span>}
              </li>
            ))}
          </ul>
          {c.ranking.length > 0 && (
            <p>
              Ranked by {c.rank_by.map((m) => name(m).toLowerCase()).join(", then ")}:{" "}
              <span className="text-stone-100">{c.ranking.map(humanize).join(" › ")}</span>
            </p>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>On day {days}</CardTitle>
        </CardHeader>
        <CardContent>
          <div className="overflow-x-auto">
            <table className="w-full text-xs tabular-nums">
              <thead>
                <tr className="text-[11px] text-stone-400">
                  <th className="py-1.5 pr-4 text-left font-medium">Mean over the seeds</th>
                  {c.arms.map((a, i) => (
                    <th key={a.arm} className="px-3 py-1.5 text-right font-medium">
                      <Swatch colour={colour(i)} />
                      {humanize(a.arm)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {c.metrics.map((m) => (
                  <tr key={m} className="border-t border-stone-800 align-top">
                    <th className="py-1.5 pr-4 text-left font-medium text-stone-300">{name(m)}</th>
                    {c.arms.map((a) => (
                      <Cell key={a.arm} arm={a} metric={m} />
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="mt-2 text-[11px] leading-relaxed text-stone-400">
            ± is the standard deviation between seeds. Below it, the difference from the baseline, taken seed by seed.
            Differences in bold with a * are at least twice their standard error over three or more seeds. That is a
            rough guide, not a significance test.
          </p>
        </CardContent>
      </Card>

      {charted.length > 0 && (
        <div className="grid gap-4 md:grid-cols-3">
          {charted.map((m) => {
            const marks = Object.keys(c.arms[0]?.trajectory[m] ?? {}).map(Number);
            return (
              <Card key={m}>
                <CardHeader>
                  <CardTitle>{name(m)}</CardTitle>
                </CardHeader>
                <CardContent>
                  <LineChart
                    xs={marks}
                    format={figure}
                    dots
                    height={150}
                    series={c.arms.map((a, i) => ({
                      label: humanize(a.arm),
                      colour: colour(i),
                      values: marks.map((d) => a.trajectory[m]?.[d] ?? 0),
                    }))}
                  />
                </CardContent>
              </Card>
            );
          })}
        </div>
      )}

      {c.limitations.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>What this can&apos;t tell you yet</CardTitle>
          </CardHeader>
          <CardContent>
            <ul className="list-disc space-y-1 pl-4 text-[11px] leading-relaxed text-stone-400">
              {c.limitations.map((l) => (
                <li key={l}>{l}</li>
              ))}
            </ul>
          </CardContent>
        </Card>
      )}

      {report && (
        <details className="rounded-lg border border-stone-800 bg-stone-900/60 px-3 py-2.5">
          <summary className="cursor-pointer text-xs text-stone-300">
            The full report, with followed citizens, groups and planted beliefs where there are any
          </summary>
          <pre className="mt-3 overflow-x-auto text-[11px] leading-relaxed text-stone-300">{report}</pre>
        </details>
      )}
    </div>
  );
}

function Swatch({ colour }: { colour: string }) {
  return <span aria-hidden className="mr-1.5 inline-block h-2 w-2 rounded-sm" style={{ background: colour }} />;
}

function Cell({ arm, metric }: { arm: ArmSummary; metric: string }) {
  const s = arm.stats[metric];
  const d = arm.vs_baseline[metric];
  return (
    <td className="px-3 py-1.5 text-right whitespace-nowrap text-stone-100">
      {s ? figure(s.mean) : "–"}
      {s && s.n > 1 && <span className="text-stone-500"> ± {figure(s.sd)}</span>}
      {d && (
        <span className={cn("block text-[11px]", d.clear ? "font-semibold text-stone-100" : "text-stone-500")}>
          {d.mean === 0 ? "no difference" : `${d.mean > 0 ? "+" : ""}${figure(d.mean)}${d.clear ? "*" : ""}`}
        </span>
      )}
    </td>
  );
}

/** When this version's history first parted from the baseline's. */
function divergence(a: ArmSummary): string {
  const found = Object.values(a.divergence);
  const days = found.filter((d) => d !== null);
  if (found.length === 0) return "";
  if (days.length === 0) return "Identical to the baseline on every seed.";
  const [first, last] = [Math.min(...days), Math.max(...days)];
  const when = first === last ? `on day ${first}` : `between day ${first} and ${last}`;
  const same = found.length - days.length;
  return `First differs ${when}${same > 0 ? `, and not at all on ${same} of ${found.length} seeds` : ""}.`;
}
