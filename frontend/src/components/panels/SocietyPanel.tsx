"use client";

import { memo } from "react";
import { LineChart } from "@/components/charts/LineChart";
import { MindsCard } from "@/components/panels/MindsCard";
import { AsOf, Loading } from "@/components/ui/as-of";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { Metrics, RelationshipGraph, SimulationSummary } from "@/lib/types";
import { useRelationships } from "@/lib/viewCache";

const tiesDrawn = (graph: RelationshipGraph) => {
  const alive = new Set(graph.nodes.filter((n) => n.alive).map((n) => n.id));
  return graph.edges.filter((e) => alive.has(e.source) && alive.has(e.target) && e.familiarity >= 0.2);
};

const Graph = memo(function Graph({
  graph,
  selectedCitizenId,
  onSelectCitizen,
}: {
  graph: RelationshipGraph;
  selectedCitizenId: string | null;
  onSelectCitizen: (id: string) => void;
}) {
  const size = 320;
  const nodes = graph.nodes.filter((n) => n.alive);
  const pos = new Map(
    nodes.map((n, i) => {
      const a = (i / Math.max(1, nodes.length)) * Math.PI * 2 - Math.PI / 2;
      return [n.id, [size / 2 + Math.cos(a) * (size / 2 - 24), size / 2 + Math.sin(a) * (size / 2 - 24)] as const];
    }),
  );
  const edges = tiesDrawn(graph);
  return (
    <svg viewBox={`0 0 ${size} ${size}`} className="w-full">
      {edges.map((e, i) => {
        const a = pos.get(e.source);
        const b = pos.get(e.target);
        if (!a || !b) return null;
        const highlight = selectedCitizenId && (e.source === selectedCitizenId || e.target === selectedCitizenId);
        const colour = e.affinity >= 0 ? "#8bc57a" : "#d9534f";
        return (
          <line
            key={i}
            x1={a[0]}
            y1={a[1]}
            x2={b[0]}
            y2={b[1]}
            stroke={colour}
            strokeOpacity={highlight ? 0.9 : 0.12 + Math.abs(e.affinity) * 0.35}
            strokeWidth={highlight ? 1.4 : 0.6 + e.familiarity}
          />
        );
      })}
      {nodes.map((n) => {
        const p = pos.get(n.id);
        if (!p) return null;
        const sel = n.id === selectedCitizenId;
        return (
          <g key={n.id} onClick={() => onSelectCitizen(n.id)} className="cursor-pointer">
            <circle cx={p[0]} cy={p[1]} r={sel ? 5 : 3.5} fill={sel ? "#f3e3b0" : "#e8e3d6"} />
            {nodes.length <= 40 && (
              <text x={p[0]} y={p[1] - 6} textAnchor="middle" fontSize={7} fill="#a8a196">
                {n.name.split(" ")[0]}
              </text>
            )}
          </g>
        );
      })}
    </svg>
  );
});

/** Drawn again only when new metrics arrive, once a simulated hour. */
const SocietyCharts = memo(function SocietyCharts({ history }: { history: Metrics[] }) {
  const xs = history.map((m) => (m.tick ?? 0) / 96);
  return (
    <>
      <Card>
        <CardHeader>
          <CardTitle>Families</CardTitle>
          <span className="text-[10px] text-stone-500">
            {history.at(-1)?.births ?? 0} born · mean age {(history.at(-1)?.mean_age ?? 0).toFixed(1)}
          </span>
        </CardHeader>
        <CardContent>
          <LineChart
            xs={xs}
            min={0}
            series={[
              { label: "partnerships", colour: "#e6a0c4", values: history.map((m) => m.partnerships ?? 0) },
              { label: "children", colour: "#8fc3e0", values: history.map((m) => m.children ?? 0) },
              { label: "expecting", colour: "#e0b84f", values: history.map((m) => m.pregnancies ?? 0) },
            ]}
          />
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Promises and trust</CardTitle>
          <span className="text-[10px] text-stone-500">
            {history.at(-1)?.agreements_made ?? 0} deals · kept{" "}
            {((history.at(-1)?.promise_keep_rate ?? 0) * 100).toFixed(0)}%
          </span>
        </CardHeader>
        <CardContent className="space-y-3">
          <LineChart
            xs={xs}
            min={0}
            series={[
              { label: "promises kept", colour: "#8bc57a", values: history.map((m) => m.promises_kept ?? 0) },
              { label: "promises broken", colour: "#d9534f", values: history.map((m) => m.promises_broken ?? 0) },
              { label: "open", colour: "#e0b84f", values: history.map((m) => m.agreements_open ?? 0) },
            ]}
          />
          <LineChart
            xs={xs}
            format={(v) => v.toFixed(2)}
            series={[{ label: "mean trust", colour: "#8fc3e0", values: history.map((m) => m.mean_trust ?? 0) }]}
          />
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Goals</CardTitle>
          <span className="text-[10px] text-stone-500">{history.at(-1)?.goals_set ?? 0} set so far</span>
        </CardHeader>
        <CardContent>
          <LineChart
            xs={xs}
            min={0}
            series={[
              { label: "reached", colour: "#8bc57a", values: history.map((m) => m.goals_achieved ?? 0) },
              { label: "given up", colour: "#d9534f", values: history.map((m) => m.goals_abandoned ?? 0) },
              { label: "being pursued", colour: "#e0b84f", values: history.map((m) => m.goals_active ?? 0) },
            ]}
          />
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Plans</CardTitle>
          <span className="text-[10px] text-stone-500">
            {history.at(-1)?.plans_made ?? 0} made · {history.at(-1)?.plan_steps_done ?? 0} steps kept,{" "}
            {history.at(-1)?.plan_steps_missed ?? 0} missed
          </span>
        </CardHeader>
        <CardContent>
          <LineChart
            xs={xs}
            min={0}
            series={[
              { label: "helped", colour: "#8bc57a", values: history.map((m) => m.plans_worked ?? 0) },
              { label: "got nowhere", colour: "#d9534f", values: history.map((m) => m.plans_no_headway ?? 0) },
              { label: "being followed", colour: "#e0b84f", values: history.map((m) => m.plans_active ?? 0) },
            ]}
          />
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Learning from experience</CardTitle>
          <span className="text-[10px] text-stone-500">thought things over {history.at(-1)?.reflections ?? 0} times</span>
        </CardHeader>
        <CardContent>
          <LineChart
            xs={xs}
            min={0}
            series={[
              { label: "insights held", colour: "#8fc3e0", values: history.map((m) => m.insights_held ?? 0) },
              { label: "minds changed", colour: "#e0b84f", values: history.map((m) => m.minds_changed ?? 0) },
              ...(history.some((m) => (m.advice_given ?? 0) > 0)
                ? [
                    { label: "held on others' word", colour: "#c39bd3", values: history.map((m) => m.insights_heard ?? 0) },
                    { label: "changed by advice", colour: "#d9534f", values: history.map((m) => m.minds_changed_by_advice ?? 0) },
                  ]
                : []),
            ]}
          />
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Friendships and mood</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          <LineChart xs={xs} min={0} series={[{ label: "friendships", colour: "#8bc57a", values: history.map((m) => m.friendships ?? 0) }]} />
          <LineChart
            xs={xs}
            format={(v) => v.toFixed(2)}
            series={[{ label: "average mood", colour: "#e0b84f", values: history.map((m) => m.avg_valence ?? 0) }]}
          />
        </CardContent>
      </Card>
    </>
  );
});

export function SocietyPanel({
  simId,
  summary,
  history,
  selectedCitizenId,
  onSelectCitizen,
}: {
  simId: string;
  summary: SimulationSummary | null;
  history: Metrics[];
  selectedCitizenId: string | null;
  onSelectCitizen: (id: string) => void;
}) {
  const view = useRelationships(simId);
  const graph = view.data;
  return (
    <div className="space-y-2 p-2">
      <AsOf view={view} summary={summary} />
      <Card>
        <CardHeader>
          <CardTitle>Relationship graph</CardTitle>
          {graph && <span className="text-[10px] text-stone-500">{tiesDrawn(graph).length} ties</span>}
        </CardHeader>
        <CardContent>
          {graph ? (
            <Graph graph={graph} selectedCitizenId={selectedCitizenId} onSelectCitizen={onSelectCitizen} />
          ) : (
            <Loading view={view} what="relationships" />
          )}
          <p className="text-[10px] text-stone-500">
            Edges are directional opinions (green: likes, red: dislikes). Click a person to inspect.
          </p>
        </CardContent>
      </Card>
      <MindsCard simId={simId} />
      <SocietyCharts history={history} />
    </div>
  );
}
