"use client";

import { memo } from "react";
import { Histogram, LineChart } from "@/components/charts/LineChart";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { BusinessView, CitizenView, Metrics, PropertyView } from "@/lib/types";
import { credits, pct } from "@/lib/utils";

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded border border-stone-800 px-2 py-1.5">
      <div className="text-[10px] text-stone-500">{label}</div>
      <div className="text-sm tabular-nums text-stone-100">{value}</div>
    </div>
  );
}

function columns(history: Metrics[]) {
  return {
    xs: history.map((m) => (m.tick ?? 0) / 96),
    col: (k: string) => history.map((m) => m[k] ?? 0),
  };
}

// The charts are drawn again only when new metrics arrive, once a simulated
// hour. The numbers and tables around them change with every update.

const EconomyCharts = memo(function EconomyCharts({ history }: { history: Metrics[] }) {
  const { xs, col } = columns(history);
  return (
    <>
      <Card>
        <CardHeader>
          <CardTitle>Population and employment</CardTitle>
        </CardHeader>
        <CardContent>
          <LineChart
            xs={xs}
            min={0}
            series={[
              { label: "population", colour: "#e8e3d6", values: col("population") },
              { label: "children", colour: "#e6a0c4", values: col("children") },
              { label: "employed", colour: "#8fc3e0", values: col("employed") },
              { label: "starving", colour: "#d9534f", values: col("starving") },
            ]}
          />
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Where the money is</CardTitle>
        </CardHeader>
        <CardContent>
          <LineChart
            xs={xs}
            min={0}
            format={(v) => (v >= 1000 ? `${(v / 1000).toFixed(0)}k` : v.toFixed(0))}
            series={[
              { label: "citizens", colour: "#e0b84f", values: col("citizen_money") },
              { label: "businesses", colour: "#8bc57a", values: col("business_money") },
            ]}
          />
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Enterprise</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          <LineChart
            xs={xs}
            min={0}
            series={[
              { label: "businesses open", colour: "#8bc57a", values: col("businesses") },
              { label: "groceries", colour: "#e09a4f", values: col("groceries") },
              { label: "bankruptcies", colour: "#d9534f", values: col("bankruptcies") },
            ]}
          />
          <LineChart
            xs={xs}
            min={0}
            format={(v) => (v >= 1000 ? `${(v / 1000).toFixed(1)}k` : v.toFixed(0))}
            series={[
              { label: "owners' mean savings", colour: "#e0b84f", values: col("owner_mean_balance") },
              { label: "other adults'", colour: "#8fc3e0", values: col("nonowner_mean_balance") },
            ]}
          />
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Prices and wages</CardTitle>
        </CardHeader>
        <CardContent>
          <LineChart
            xs={xs}
            min={0}
            series={[
              { label: "food price", colour: "#e09a4f", values: col("food_price") },
              { label: "wage / tick ×5", colour: "#c6b7e8", values: col("average_wage_per_tick").map((v) => v * 5) },
            ]}
          />
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Food</CardTitle>
        </CardHeader>
        <CardContent>
          <LineChart
            xs={xs}
            min={0}
            series={[
              { label: "produced today", colour: "#8bc57a", values: col("food_produced_today") },
              { label: "eaten today", colour: "#e09a4f", values: col("food_consumed_today") },
              { label: "wild food", colour: "#a98154", values: col("wild_food") },
            ]}
          />
        </CardContent>
      </Card>
    </>
  );
});

const WellbeingCharts = memo(function WellbeingCharts({ history }: { history: Metrics[] }) {
  const { xs, col } = columns(history);
  return (
    <>
      <LineChart
        xs={xs}
        min={0}
        format={(v) => v.toFixed(2)}
        series={[{ label: "gini", colour: "#e0b84f", values: col("gini") }]}
      />
      <LineChart
        xs={xs}
        min={0}
        series={[
          { label: "hunger", colour: "#d9534f", values: col("avg_hunger") },
          { label: "energy", colour: "#8fc3e0", values: col("avg_energy") },
          { label: "loneliness", colour: "#c6b7e8", values: col("avg_social") },
        ]}
      />
    </>
  );
});

const HousingChart = memo(function HousingChart({ history }: { history: Metrics[] }) {
  const { xs, col } = columns(history);
  return (
    <>
      <LineChart
        xs={xs}
        min={0}
        series={[
          { label: "owners", colour: "#8bc57a", values: col("homeowners") },
          { label: "tenants", colour: "#8fc3e0", values: col("tenants") },
          { label: "sleeping rough", colour: "#d9534f", values: col("homeless") },
          { label: "empty houses", colour: "#e0b84f", values: col("vacant_houses") },
        ]}
      />
    </>
  );
});

export function EconomyPanel({
  metrics,
  history,
  citizens,
  businesses,
  properties,
  cognitionProvider,
}: {
  metrics: Metrics;
  history: Metrics[];
  citizens: CitizenView[];
  businesses: BusinessView[];
  properties: PropertyView[];
  cognitionProvider: string;
}) {
  const alive = citizens.filter((c) => c.alive);
  return (
    <div className="space-y-2 p-2">
      <div className="grid grid-cols-3 gap-1.5">
        <Stat label="Population" value={`${metrics.population ?? "–"}`} />
        <Stat label="Unemployment" value={pct(metrics.unemployment_rate)} />
        <Stat label="Gini (wealth)" value={(metrics.gini ?? 0).toFixed(2)} />
        <Stat label="Money supply" value={credits(metrics.money_supply)} />
        <Stat label="Food price" value={credits(metrics.food_price)} />
        <Stat label="Avg daily wage" value={credits(metrics.average_daily_wage)} />
        <Stat label="Food / capita" value={(metrics.food_per_capita ?? 0).toFixed(1)} />
        <Stat label="Tx today" value={`${metrics.transactions_today ?? 0}`} />
        <Stat label="Starving" value={`${metrics.starving ?? 0}`} />
        <Stat label="Children" value={`${metrics.children ?? 0}`} />
        <Stat label="Births" value={`${metrics.births ?? 0}`} />
        <Stat label="Partnerships" value={`${metrics.partnerships ?? 0}`} />
        <Stat label="Businesses" value={`${metrics.businesses ?? 0} (${metrics.owned_businesses ?? 0} owned)`} />
        <Stat label="Founded / failed" value={`${metrics.businesses_founded ?? 0} / ${metrics.bankruptcies ?? 0}`} />
        <Stat label="Cheapest food" value={credits(metrics.food_price_min)} />
      </div>
      <EconomyCharts history={history} />
      <Card>
        <CardHeader>
          <CardTitle>Inequality and wellbeing</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          <WellbeingCharts history={history} />
          <Histogram values={alive.map((c) => c.balance)} label="wealth distribution (credits)" />
        </CardContent>
      </Card>
      {properties.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Housing</CardTitle>
            <span className="text-[10px] text-stone-500">
              {pct(metrics.home_ownership_rate)} own their home · {metrics.landlords ?? 0} landlords
            </span>
          </CardHeader>
          <CardContent className="space-y-3">
            <div className="grid grid-cols-3 gap-1.5">
              <Stat label="Mean rent / day" value={credits(metrics.mean_rent)} />
              <Stat label="Mean house value" value={credits(metrics.mean_house_value)} />
              <Stat label="Gini (net worth)" value={(metrics.gini_net_worth ?? 0).toFixed(2)} />
              <Stat label="Rent paid" value={credits(metrics.rent_paid_total)} />
              <Stat label="Evictions" value={`${metrics.evictions ?? 0}`} />
              <Stat label="Sales" value={`${metrics.house_sales ?? 0}`} />
            </div>
            <HousingChart history={history} />
            <table className="w-full text-[11px]">
              <thead>
                <tr className="text-[10px] text-stone-500">
                  <th className="text-left font-normal">house</th>
                  <th className="text-left font-normal">owner</th>
                  <th className="text-right font-normal">rent</th>
                  <th className="text-right font-normal">adults</th>
                  <th className="text-right font-normal">status</th>
                </tr>
              </thead>
              <tbody>
                {properties.map((p) => (
                  <tr key={p.house_id}>
                    <td className="text-stone-300">{p.name}</td>
                    <td className="text-stone-400">
                      {p.owner_name}
                      {!p.owner_alive && " (estate)"}
                    </td>
                    <td className="text-right tabular-nums">{p.owner_lives_here ? "–" : p.rent_per_day}</td>
                    <td className="text-right tabular-nums">
                      {p.adults}/{p.capacity}
                    </td>
                    <td className={`text-right ${p.arrears > 0 ? "text-rose-300" : "text-stone-400"}`}>
                      {p.vacant ? "empty" : p.owner_lives_here ? "owner" : p.rented ? "let" : "other"}
                      {p.arrears > 0 ? " · behind" : ""}
                      {p.for_sale ? " · for sale" : ""}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </CardContent>
        </Card>
      )}
      <Card>
        <CardHeader>
          <CardTitle>Businesses</CardTitle>
        </CardHeader>
        <CardContent>
          <table className="w-full text-[11px]">
            <thead>
              <tr className="text-[10px] text-stone-500">
                <th className="text-left font-normal">name</th>
                <th className="text-left font-normal">owner</th>
                <th className="text-right font-normal">balance</th>
                <th className="text-right font-normal">price</th>
                <th className="text-right font-normal">wage</th>
                <th className="text-right font-normal">staff</th>
              </tr>
            </thead>
            <tbody>
              {[...businesses]
                .sort((a, b) => (a.status === b.status ? 0 : a.status === "open" ? -1 : 1))
                .map((b) => (
                <tr key={b.id} className={b.status === "closed" ? "text-stone-600" : ""}>
                  <td className={b.status === "closed" ? "" : "text-stone-300"}>
                    {b.name}
                    {b.status === "closed" && " (closed)"}
                  </td>
                  <td className="truncate">{b.owner_name ?? "town"}</td>
                  <td className="text-right tabular-nums">{b.balance.toLocaleString()}</td>
                  <td className="text-right tabular-nums">{b.price}</td>
                  <td className="text-right tabular-nums">{b.wage_per_tick}</td>
                  <td className="text-right tabular-nums">
                    {b.employees}/{b.max_employees}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Cognition (Tier 3) usage</CardTitle>
        </CardHeader>
        <CardContent className="grid grid-cols-3 gap-1.5">
          <Stat label="Calls" value={`${metrics.cognition_calls ?? 0}`} />
          <Stat label="Tokens" value={`${(metrics.cognition_tokens ?? 0).toLocaleString()}`} />
          <Stat label="Cost" value={`$${((metrics.cognition_cost_micro_usd ?? 0) / 1e6).toFixed(2)}`} />
          <p className="col-span-3 text-[10px] text-stone-500">
            {cognitionProvider === "mock"
              ? "Mock provider: deterministic, no model calls, no cost."
              : `Provider: ${cognitionProvider}. Every response is recorded for replay.`}
          </p>
        </CardContent>
      </Card>
    </div>
  );
}
