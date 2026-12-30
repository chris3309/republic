"use client";

import { memo } from "react";
import { LineChart } from "@/components/charts/LineChart";
import { TownCrimeCard } from "@/components/panels/CrimeCards";
import { AsOf, Loading } from "@/components/ui/as-of";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { InstitutionView, Metrics, PersonRef, SimulationSummary, VoteView } from "@/lib/types";
import { credits, humanize } from "@/lib/utils";
import { useCivics } from "@/lib/viewCache";

function Name({ p, onSelect }: { p: PersonRef; onSelect: (id: string) => void }) {
  return (
    <button
      type="button"
      onClick={() => onSelect(p.id)}
      className={`hover:underline ${p.alive ? "text-stone-200" : "text-stone-500 line-through"}`}
    >
      {p.name}
    </button>
  );
}

function People({ people, onSelect }: { people: PersonRef[]; onSelect: (id: string) => void }) {
  if (people.length === 0) return <span className="text-stone-500">nobody</span>;
  return (
    <>
      {people.map((p, i) => (
        <span key={p.id}>
          {i > 0 && ", "}
          <Name p={p} onSelect={onSelect} />
        </span>
      ))}
    </>
  );
}

function Vote({ v, onSelect }: { v: VoteView; onSelect: (id: string) => void }) {
  const outcome =
    v.kind === "election" ? "elected" : v.kind === "decree" ? "decreed" : v.passed ? "passed" : "rejected";
  return (
    <div className="rounded border border-stone-800 p-1.5 text-[11px]">
      <div className="flex items-center gap-1.5">
        <Badge>day {v.day + 1}</Badge>
        <span className="text-stone-200">{v.title}</span>
      </div>
      <div className="mt-0.5 text-stone-400">
        <span className={v.passed ? "text-emerald-300" : "text-rose-300"}>{outcome}</span>
        {v.kind === "election" ? (
          <>
            {" "}
            · {v.tally.map((t) => `${t.person.name} ${t.votes}`).join(", ")} · {v.attendance} of {v.members} present
          </>
        ) : v.kind === "decree" ? null : (
          <>
            {" "}
            · {v.yes.length} yes, {v.no.length} no{v.abstained ? `, ${v.abstained} abstained` : ""} · {v.attendance}{" "}
            of {v.members} present
          </>
        )}
      </div>
      {v.proposer && (
        <div className="text-stone-500">
          proposed by <Name p={v.proposer} onSelect={onSelect} />
          {Object.keys(v.factors).length > 0 && (
            <>
              {" "}
              ·{" "}
              {Object.entries(v.factors)
                .filter(([, x]) => Math.abs(x) >= 0.01)
                .sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]))
                .slice(0, 3)
                .map(([k, x]) => `${humanize(k)} ${x >= 0 ? "+" : ""}${x.toFixed(2)}`)
                .join(", ")}
            </>
          )}
        </div>
      )}
      {v.no.length > 0 && (
        <div className="text-stone-500">
          against: <People people={v.no} onSelect={onSelect} />
        </div>
      )}
    </div>
  );
}

function Institution({ inst, onSelect }: { inst: InstitutionView; onSelect: (id: string) => void }) {
  return (
    <>
      <Card>
        <CardHeader>
          <CardTitle>{inst.name}</CardTitle>
          <span className="text-[10px] text-stone-500">
            {inst.procedure === "decree" ? "rules by decree" : "majority vote"} · founded day {inst.founded_day + 1}
          </span>
        </CardHeader>
        <CardContent className="space-y-1 text-[11px] text-stone-400">
          <div>
            {inst.procedure === "decree" ? "Ruler" : "Leader"}:{" "}
            {inst.leader ? <Name p={inst.leader} onSelect={onSelect} /> : <span className="text-stone-500">none</span>}
            {inst.procedure === "majority" && (
              <span className="text-stone-500"> · next election day {inst.next_election_day + 1}</span>
            )}
          </div>
          <div>
            Treasury: <span className="text-amber-100">{credits(inst.treasury)}</span>
            {inst.treasury_food > 0 && <span> · {inst.treasury_food} food</span>}
          </div>
          <div>
            Meetings: {inst.meetings_held} held, {inst.meetings_failed} without quorum (needs {inst.quorum}) at{" "}
            {inst.location_name}
          </div>
          <div>
            Members ({inst.members.length}): <People people={inst.members} onSelect={onSelect} />
          </div>
          <div className="text-stone-500">
            Founders: <People people={inst.founders} onSelect={onSelect} />
          </div>
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Laws in force</CardTitle>
          <span className="text-[10px] text-stone-500">{inst.laws.length}</span>
        </CardHeader>
        <CardContent className="space-y-1 text-[11px]">
          {inst.laws.length === 0 && <div className="text-stone-500">No laws yet.</div>}
          {inst.laws.map((law) => (
            <div key={law.id} className="flex justify-between gap-2">
              <span className="text-stone-200">{law.title}</span>
              <span className="shrink-0 text-stone-500">
                {law.collected > 0 && `collected ${credits(law.collected)}`}
                {law.paid_out > 0 && `paid ${credits(law.paid_out)}`}
                {law.collected === 0 && law.paid_out === 0 && `${law.votes_for}-${law.votes_against}`}
              </span>
            </div>
          ))}
          {inst.repealed.length > 0 && (
            <div className="pt-1 text-stone-500">
              Repealed or replaced: {inst.repealed.map((l) => l.title).join("; ")}
            </div>
          )}
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Votes</CardTitle>
          <span className="text-[10px] text-stone-500">latest first</span>
        </CardHeader>
        <CardContent className="space-y-1">
          {inst.votes.length === 0 && <div className="text-[11px] text-stone-500">No votes yet.</div>}
          {inst.votes.map((v, i) => (
            <Vote key={`${v.tick}-${i}`} v={v} onSelect={onSelect} />
          ))}
        </CardContent>
      </Card>
    </>
  );
}

/** Drawn again only when new metrics arrive, once a simulated hour. */
const CivicCharts = memo(function CivicCharts({ history }: { history: Metrics[] }) {
  const xs = history.map((m) => (m.tick ?? 0) / 96);
  return (
    <>
      <LineChart
        xs={xs}
        min={0}
        format={(v) => v.toFixed(2)}
        series={[
          { label: "mean support for a council", colour: "#e8935a", values: history.map((m) => m.civic_support ?? 0) },
        ]}
      />
      <LineChart
        xs={xs}
        min={0}
        series={[
          { label: "members", colour: "#8fc3e0", values: history.map((m) => m.council_members ?? 0) },
          { label: "laws", colour: "#e0b84f", values: history.map((m) => m.laws_in_force ?? 0) },
        ]}
      />
      <LineChart
        xs={xs}
        min={0}
        series={[{ label: "treasury", colour: "#8bc57a", values: history.map((m) => m.treasury ?? 0) }]}
      />
    </>
  );
});

export function GovernmentPanel({
  simId,
  summary,
  history,
  lastCivicEvent,
  onSelectCitizen,
}: {
  simId: string;
  summary: SimulationSummary | null;
  history: Metrics[];
  /** Number of the latest civic event: a new one refreshes the panel at once. */
  lastCivicEvent: number;
  onSelectCitizen: (id: string) => void;
}) {
  const view = useCivics(simId, lastCivicEvent);
  const overview = view.data;
  if (!overview) return <Loading view={view} what="the government" />;
  const crime = <TownCrimeCard crime={overview.crime} history={history} onSelect={onSelectCitizen} />;
  if (!overview.enabled) {
    return (
      <div className="space-y-2 p-2">
        {overview.crime && <AsOf view={view} summary={summary} />}
        <p className="p-2 text-xs text-stone-500">Institutions are switched off in this world.</p>
        {crime}
      </div>
    );
  }
  return (
    <div className="space-y-2 p-2">
      <AsOf view={view} summary={summary} />
      {overview.institutions.length === 0 && (
        <Card>
          <CardHeader>
            <CardTitle>No government</CardTitle>
          </CardHeader>
          <CardContent className="space-y-1 text-[11px] leading-relaxed text-stone-400">
            {overview.founding_allowed ? (
              <p>
                Nobody governs this town yet. Any adult who wants a council can gather signatures at the town square;{" "}
                {overview.needed_signatures} are needed within a few days.
              </p>
            ) : (
              <p>Founding a council is not allowed in this world.</p>
            )}
            <p className="text-stone-500">
              {overview.stats.drives_started} drives started, {overview.stats.drives_lapsed} lapsed.
            </p>
          </CardContent>
        </Card>
      )}
      {overview.drives.map((d) => (
        <Card key={d.id}>
          <CardHeader>
            <CardTitle>Founding drive</CardTitle>
            <span className="text-[10px] text-stone-500">
              {d.signers.length} of {d.needed} signatures
            </span>
          </CardHeader>
          <CardContent className="text-[11px] text-stone-400">
            Organised by <Name p={d.organizer} onSelect={onSelectCitizen} />. Signed:{" "}
            <People people={d.signers} onSelect={onSelectCitizen} />
          </CardContent>
        </Card>
      ))}
      {overview.institutions.map((inst) => (
        <Institution key={inst.id} inst={inst} onSelect={onSelectCitizen} />
      ))}
      {crime}
      <Card>
        <CardHeader>
          <CardTitle>Support and treasury</CardTitle>
          <span className="text-[10px] text-stone-500">
            taxes {credits(overview.stats.taxes_collected)} · aid {credits(overview.stats.aid_paid)}
          </span>
        </CardHeader>
        <CardContent className="space-y-3">
          <CivicCharts history={history} />
        </CardContent>
      </Card>
    </div>
  );
}
