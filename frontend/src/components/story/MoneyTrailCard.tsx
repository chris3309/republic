import { SavingsChart } from "@/components/story/SavingsChart";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { MoneyFlow, MoneyTrail } from "@/lib/types";
import { credits } from "@/lib/utils";

/** All reasons on one side. `most` is the longest bar of both sides, so that they compare. */
function Flows({ title, total, flows, most }: { title: string; total: number; flows: MoneyFlow[]; most: number }) {
  return (
    <section>
      <h4 className="flex justify-between text-[11px] text-stone-300">
        {title} <span className="tabular-nums">{credits(total)}</span>
      </h4>
      {flows.length === 0 && <p className="mt-1 text-[11px] text-stone-500">Nothing yet.</p>}
      <ul className="mt-1.5 space-y-2">
        {flows.map((f) => (
          <li key={f.reason} className="text-[11px]">
            <div className="flex justify-between gap-3">
              <span className="text-stone-200">{f.label}</span>
              <span className="tabular-nums text-stone-300">{credits(f.amount)}</span>
            </div>
            <div className="mt-0.5 h-1.5">
              <div
                className="h-full rounded-r-[3px] bg-[#c08a2e]"
                style={{ width: `${(f.amount / most) * 100}%`, minWidth: 2 }}
              />
            </div>
            <p className="mt-0.5 text-[10px] text-stone-500">
              {f.parties.map((p) => p.name).join(", ")}
              {f.parties.length > 0 && " · "}
              {f.times === 1 ? "once" : `${f.times.toLocaleString("en-US")} times`},{" "}
              {f.first_day === f.last_day ? `day ${f.first_day}` : `days ${f.first_day}–${f.last_day}`}
            </p>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** Where their money came from and where it went, from the ledger. */
export function MoneyTrailCard({ money }: { money: MoneyTrail }) {
  const most = Math.max(1, ...money.came_from.map((f) => f.amount), ...money.went_to.map((f) => f.amount));
  return (
    <Card>
      <CardHeader>
        <CardTitle>Money</CardTitle>
        <span className="text-[11px] tabular-nums text-stone-300">has {credits(money.balance)}</span>
      </CardHeader>
      <CardContent className="space-y-4">
        <div>
          <h4 className="mb-1 text-[11px] text-stone-300">Savings at the end of each day</h4>
          <SavingsChart days={money.savings} />
          {money.savings.length > 1 && (
            <details className="text-[10px] text-stone-500">
              <summary className="cursor-pointer hover:text-stone-300">Show as a table</summary>
              <div className="mt-1 max-h-40 overflow-y-auto">
                <table className="w-full tabular-nums">
                  <thead>
                    <tr>
                      <th className="text-left font-normal">day</th>
                      <th className="text-right font-normal">savings</th>
                    </tr>
                  </thead>
                  <tbody className="text-stone-300">
                    {money.savings.map((d) => (
                      <tr key={d.day}>
                        <td>{d.day}</td>
                        <td className="text-right">{credits(d.balance)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </details>
          )}
        </div>
        {money.before !== 0 && (
          <p className="text-[11px] text-stone-400">Had {credits(money.before)} when the record begins.</p>
        )}
        <Flows title="Came from" total={money.total_in} flows={money.came_from} most={most} />
        <Flows title="Went to" total={money.total_out} flows={money.went_to} most={most} />
      </CardContent>
    </Card>
  );
}
