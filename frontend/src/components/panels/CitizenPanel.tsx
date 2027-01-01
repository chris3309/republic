"use client";

import Link from "next/link";
import { AsOf, Loading } from "@/components/ui/as-of";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Meter, Trait } from "@/components/ui/meter";
import type {
  AgreementView,
  BusinessRef,
  CivicView,
  DecidedBy,
  DecisionRecord,
  Experience,
  FamilyView,
  Goal,
  HousingView,
  Insight,
  PersonRef,
  Plan,
  PlanStep,
  PromiseRecord,
  Reflection,
  SimulationSummary,
  TriedPlan,
  VentureView,
} from "@/lib/types";
import { CrimeRecordCard } from "@/components/panels/CrimeCards";
import { MindSection } from "@/components/panels/MindSection";
import { storyPath, townPath } from "@/lib/useTowns";
import { credits, humanize, sexWord } from "@/lib/utils";
import { useCitizen } from "@/lib/viewCache";

const RELATION_COLOURS: Record<string, string> = {
  partner: "text-pink-200",
  family: "text-violet-200",
  friend: "text-emerald-200",
  rival: "text-rose-300",
  acquaintance: "text-stone-300",
  stranger: "text-stone-500",
};

function Decision({ d }: { d: DecisionRecord }) {
  return (
    <div className="rounded border border-stone-800 p-2">
      <div className="mb-1 flex items-center gap-1.5 text-[11px]">
        <Badge>tier {d.tier}</Badge>
        <span className="font-medium text-stone-200">{humanize(d.chosen)}</span>
        <span className="text-stone-500">tick {d.tick}</span>
        {d.trigger !== "replan" && <span className="text-violet-300">{humanize(d.trigger)}</span>}
      </div>
      {d.rationale && <p className="mb-1 text-[11px] italic text-stone-400">“{d.rationale}”</p>}
      <div className="mb-1 flex flex-wrap gap-1">
        {d.top_factors.map(([k, v]) => (
          <span key={k} className={`text-[10px] ${v >= 0 ? "text-emerald-300" : "text-rose-300"}`}>
            {humanize(k)} {v >= 0 ? "+" : ""}
            {v.toFixed(2)}
          </span>
        ))}
      </div>
      <table className="w-full text-[10px]">
        <tbody>
          {d.candidates.slice(0, 5).map((c, i) => (
            <tr key={i} className={c.kind === d.chosen ? "text-stone-100" : "text-stone-500"}>
              <td className="pr-2">{humanize(c.kind)}</td>
              <td className="text-right tabular-nums">{c.utility.toFixed(2)}</td>
              <td className="w-20 pl-2">
                <div className="h-1 rounded bg-stone-800">
                  <div className="h-1 rounded bg-sky-300/70" style={{ width: `${c.probability * 100}%` }} />
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const TICKS_PER_DAY = 96;

function signed(factors: Record<string, number>): string {
  return Object.entries(factors)
    .filter(([, v]) => v !== 0)
    .sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]))
    .map(([k, v]) => `${humanize(k)} ${v >= 0 ? "+" : ""}${v.toFixed(2)}`)
    .join(", ");
}

/** The chance the rules gave a choice, or that a model made it instead. */
function howLikely(probability: number, by: DecidedBy): string {
  return by === "model" || by === "cache" ? "chosen by the model" : `p ${probability.toFixed(2)}`;
}

function dayOf(tick: number): string {
  return `day ${Math.floor(tick / TICKS_PER_DAY) + 1}`;
}

const STEP_COLOURS: Record<PlanStep["status"], string> = {
  planned: "border-stone-700 text-stone-300",
  done: "border-emerald-900 text-emerald-300",
  missed: "border-rose-950 text-rose-300",
  dropped: "border-stone-800 text-stone-500 line-through",
};

const OUTCOMES: Record<TriedPlan["outcome"], string> = {
  worked: "helped",
  no_headway: "got nowhere",
  not_followed: "never got round to it",
  overtaken: "overtaken by events",
};

function GoalPlan({ plan, tried }: { plan: Plan | null; tried: TriedPlan[] }) {
  const next = plan?.steps.find((s) => s.status === "planned");
  return (
    <div className="mt-1 space-y-1 border-l border-stone-800 pl-2 text-[10px] text-stone-400">
      {plan && (
        <>
          <p title={`Why: ${signed(plan.factors)}`}>
            Plan: <span className="text-stone-200">{plan.description}</span>
            {plan.expected_tick !== null && `, expects to have the money by ${dayOf(plan.expected_tick)}`}
          </p>
          <ul className="flex flex-wrap gap-1">
            {plan.steps.map((s) => (
              <li
                key={`${s.from_tick}-${s.status}`}
                title={s.what}
                className={`rounded border px-1 ${STEP_COLOURS[s.status]}`}
              >
                {dayOf(s.from_tick)}
                {s.status !== "planned" && ` ${s.status}`}
              </li>
            ))}
          </ul>
          {next && (
            <p>
              Next: {next.what}, {dayOf(next.from_tick)}
              {next.moved && " (put off once)"}
            </p>
          )}
        </>
      )}
      {tried.length > 0 && (
        <p>
          Tried before:{" "}
          {[...tried]
            .reverse()
            .slice(0, 3)
            .map((t) => `${t.description} (${OUTCOMES[t.outcome]})`)
            .join("; ")}
        </p>
      )}
    </div>
  );
}

function Goals({ goals, past }: { goals: Goal[]; past: Goal[] }) {
  if (goals.length === 0 && past.length === 0) return null;
  return (
    <Card>
      <CardHeader>
        <CardTitle>Goals</CardTitle>
      </CardHeader>
      <CardContent className="space-y-2 text-[11px]">
        {goals.map((g) => (
          <div key={g.kind} title={`Why: ${signed(g.factors)}`}>
            <div className="flex items-baseline justify-between gap-2">
              <span className="text-stone-200">{g.description}</span>
              <span className="shrink-0 text-[10px] text-stone-500">
                {g.horizon}-term, since {dayOf(g.adopted_tick)}
              </span>
            </div>
            <Meter label="Progress" value={g.progress * 100} />
            <Meter label="Commitment" value={g.commitment * 100} />
            {(g.plan !== null || g.tried.length > 0) && <GoalPlan plan={g.plan} tried={g.tried} />}
          </div>
        ))}
        {goals.length === 0 && <p className="text-stone-500">Not working towards anything right now.</p>}
        {past.length > 0 && (
          <ul className="space-y-0.5 border-t border-stone-800 pt-1.5">
            {past.slice(0, 5).map((g) => (
              <li key={`${g.kind}-${g.adopted_tick}`} className="flex justify-between gap-2 text-stone-400">
                <span>{g.description}</span>
                <span className={`shrink-0 ${g.status === "achieved" ? "text-emerald-300" : "text-rose-300"}`}>
                  {g.status === "achieved" ? "reached" : "gave up"}
                  {g.resolved_tick !== null && `, ${dayOf(g.resolved_tick)}`}
                </span>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

/** Green when it tends to go well, red when badly, wider the surer they are. */
function Leaning({ value, confidence }: { value: number; confidence: number }) {
  const width = Math.abs(value) * confidence * 50;
  return (
    <div
      className="relative mt-1.5 h-1 w-12 shrink-0 rounded bg-stone-800"
      title={`Tends to go ${value.toFixed(2)} (-1 to 1), ${Math.round(confidence * 100)}% sure`}
    >
      <div className="absolute left-1/2 h-1 w-px bg-stone-600" />
      <div
        className={`absolute h-1 rounded ${value >= 0 ? "bg-emerald-400" : "bg-rose-400"}`}
        style={{ width: `${width}%`, left: value >= 0 ? "50%" : `${50 - width}%` }}
      />
    </div>
  );
}

function Learned({
  insights,
  reflections,
  experiences,
}: {
  insights: Insight[];
  reflections: Reflection[];
  experiences: Experience[];
}) {
  if (insights.length === 0 && experiences.length === 0) return null;
  const last = reflections[0];
  return (
    <Card>
      <CardHeader>
        <CardTitle>{insights.some((i) => i.heard > 0) ? "Learned from experience and others" : "Learned from experience"}</CardTitle>
        {last && <span className="text-[10px] text-stone-500">last thought it over on {dayOf(last.tick)}</span>}
      </CardHeader>
      <CardContent className="space-y-1 text-[11px]">
        {insights.slice(0, 8).map((i) => (
          <div key={`${i.topic}:${i.about ?? ""}`} className="flex gap-2" title={`Lately: ${i.because.join(" ")}`}>
            <Leaning value={i.value} confidence={i.confidence} />
            <span className={i.general ? "text-stone-100" : "text-stone-300"}>
              {i.own_words ? `“${i.text}”` : i.text}
            </span>
            <span className="ml-auto shrink-0 text-[10px] text-stone-500">
              {i.times === 0 ? `told by ${i.told_by.at(-1) ?? "someone"}` : i.times === 1 ? "once" : `${i.times} times`}
              {i.times > 0 && i.told_by.length > 0 && ` · told by ${i.told_by.at(-1)}`}
            </span>
          </div>
        ))}
        {insights.length === 0 && <p className="text-stone-500">Has not drawn any conclusions yet.</p>}
        {experiences.length > 0 && (
          <div className="border-t border-stone-800 pt-1.5 text-stone-400">
            <p className="text-[10px] text-stone-500">On their mind</p>
            {experiences.slice(0, 3).map((e, n) => (
              <p key={`${e.tick}-${n}`}>
                {e.text} <span className="text-[10px] text-stone-500">{dayOf(e.tick)}</span>
              </p>
            ))}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

function Person({ p, onSelect }: { p: PersonRef; onSelect: (id: string) => void }) {
  return (
    <button
      type="button"
      onClick={() => onSelect(p.id)}
      className={`hover:underline ${p.alive ? "text-stone-200" : "text-stone-500 line-through"}`}
    >
      {p.name} <span className="text-stone-500">({p.age})</span>
    </button>
  );
}

function Family({
  f,
  onSelect,
  onShowTree,
}: {
  f: FamilyView;
  onSelect: (id: string) => void;
  onShowTree: () => void;
}) {
  const plan = f.family_plan;
  return (
    <Card>
      <CardHeader>
        <CardTitle>Family</CardTitle>
        <span className="text-[10px] text-stone-500">
          {humanize(f.life_stage)} · generation {f.generation}
        </span>
      </CardHeader>
      <CardContent className="space-y-1 text-[11px]">
        <div className="text-stone-400">
          Home: <span className="text-stone-200">{f.home_name}</span>
        </div>
        <div className="text-stone-400">
          Partner: {f.partner ? <Person p={f.partner} onSelect={onSelect} /> : <span className="text-stone-500">none</span>}
        </div>
        {f.parents.length > 0 && (
          <div className="text-stone-400">
            Parents:{" "}
            {f.parents.map((p, i) => (
              <span key={p.id}>
                {i > 0 && ", "}
                <Person p={p} onSelect={onSelect} />
              </span>
            ))}
          </div>
        )}
        {f.children.length > 0 && (
          <div className="text-stone-400">
            Children:{" "}
            {f.children.map((p, i) => (
              <span key={p.id}>
                {i > 0 && ", "}
                <Person p={p} onSelect={onSelect} />
              </span>
            ))}
          </div>
        )}
        {f.expecting_due_day !== null && (
          <div className="text-pink-200">
            {f.carrying ? "Expecting a child" : "Their partner is expecting their child"}, due on day{" "}
            {f.expecting_due_day + 1}
          </div>
        )}
        <Button onClick={onShowTree}>Show family tree</Button>
        {plan && (
          <div className="rounded border border-stone-800 p-1.5">
            <div className="text-stone-300">
              Day {plan.day + 1}: {plan.wants_child ? "wanted a child" : "did not want a child yet"}{" "}
              <span className="text-stone-500">({howLikely(plan.probability, plan.decided_by)})</span>
            </div>
            <div className="mt-0.5 flex flex-wrap gap-1">
              {Object.entries(plan.factors)
                .filter(([, v]) => Math.abs(v) >= 0.01)
                .sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]))
                .map(([k, v]) => (
                  <span key={k} className={`text-[10px] ${v >= 0 ? "text-emerald-300" : "text-rose-300"}`}>
                    {humanize(k)} {v >= 0 ? "+" : ""}
                    {v.toFixed(2)}
                  </span>
                ))}
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

function FactorList({ factors }: { factors: Record<string, number> }) {
  return (
    <div className="mt-0.5 flex flex-wrap gap-1">
      {Object.entries(factors)
        .filter(([, v]) => Math.abs(v) >= 0.01)
        .sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]))
        .map(([k, v]) => (
          <span key={k} className={`text-[10px] ${v >= 0 ? "text-emerald-300" : "text-rose-300"}`}>
            {humanize(k)} {v >= 0 ? "+" : ""}
            {v.toFixed(2)}
          </span>
        ))}
    </div>
  );
}

function Civic({ civic, roles }: { civic: CivicView | null; roles: string[] }) {
  if (!civic && roles.length === 0) return null;
  return (
    <Card>
      <CardHeader>
        <CardTitle>Civic life</CardTitle>
        {civic && (
          <span className="text-[10px] text-stone-500">
            day {civic.day + 1}: {civic.supports ? "wants a council" : "not interested"} (
            {howLikely(civic.probability, civic.decided_by)})
          </span>
        )}
      </CardHeader>
      <CardContent className="space-y-1 text-[11px]">
        {roles.map((r) => (
          <div key={r} className="text-orange-200">
            {r}
          </div>
        ))}
        {civic && <FactorList factors={civic.factors} />}
        {civic && civic.recent_votes.length > 0 && (
          <div className="space-y-1 pt-1">
            {[...civic.recent_votes].reverse().map((v, i) => (
              <div key={i} className="rounded border border-stone-800 p-1.5">
                <div className="text-stone-300">
                  {v.title}:{" "}
                  <span className={v.vote === "no" ? "text-rose-300" : "text-emerald-300"}>
                    {["yes", "no", "abstain", "decree"].includes(v.vote) ? v.vote : "voted"}
                  </span>{" "}
                  <span className="text-stone-500">(support {v.support.toFixed(2)})</span>
                </div>
                <FactorList factors={v.factors} />
              </div>
            ))}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

const TENURE_LABELS: Record<string, string> = {
  owner: "Owns their home",
  tenant: "Rents",
  household: "Lives with family or a partner",
  homeless: "Sleeps rough",
};

function Housing({ h, onSelect }: { h: HousingView; onSelect: (id: string) => void }) {
  if (h.tenure === null) return null;
  const plan = h.plan;
  return (
    <Card>
      <CardHeader>
        <CardTitle>Housing</CardTitle>
        <span className={`text-[10px] ${h.tenure === "homeless" ? "text-rose-300" : "text-stone-500"}`}>
          {TENURE_LABELS[h.tenure]}
        </span>
      </CardHeader>
      <CardContent className="space-y-1 text-[11px]">
        <div className="text-stone-400">
          Home: <span className="text-stone-200">{h.home_name}</span>
        </div>
        {h.landlord && (
          <div className="text-stone-400">
            Rent: <span className="tabular-nums text-stone-200">{h.house_rent_per_day} cr / day</span> to{" "}
            <Person p={h.landlord} onSelect={onSelect} />
            <span className="text-stone-500"> · their share {h.rent_share_per_day} cr / day</span>
            {h.next_rent_day !== null && <span className="text-stone-500"> · due day {h.next_rent_day + 1}</span>}
          </div>
        )}
        {h.arrears > 0 && (
          <div className="text-rose-300">
            Owes {credits(h.arrears)} in rent ({h.missed_payments} short payment{h.missed_payments === 1 ? "" : "s"})
          </div>
        )}
        {h.owned.length > 0 && (
          <div className="space-y-0.5">
            <div className="text-stone-400">Owns:</div>
            {h.owned.map((p) => (
              <div key={p.house_id} className="flex justify-between pl-2 text-stone-300">
                <span>{p.name}</span>
                <span className="text-stone-500">
                  {p.owner_lives_here
                    ? "lives here"
                    : p.rented
                      ? `let at ${p.rent_per_day} cr / day`
                      : p.vacant
                        ? `empty, asking ${p.asking_rent_per_day} cr / day`
                        : "occupied, no lease"}
                  {p.for_sale && ` · for sale at ${credits(p.asking_price)}`}
                </span>
              </div>
            ))}
          </div>
        )}
        {plan && (plan.move_probability > 0 || plan.invest_probability > 0) && (
          <div className="rounded border border-stone-800 p-1.5">
            {plan.move_probability > 0 && (
              <>
                <div className="text-stone-300">
                  Day {plan.day + 1}: {plan.wants_move ? "looked for a new place" : "stayed put"}{" "}
                  <span className="text-stone-500">({howLikely(plan.move_probability, plan.decided_by)})</span>
                  {plan.outcome && <span className="text-amber-100"> · {plan.outcome}</span>}
                </div>
                <FactorList factors={plan.move_factors} />
              </>
            )}
            {plan.invest_probability > 0 && (
              <>
                <div className="mt-1 text-stone-300">
                  {plan.wants_investment ? "Decided to buy a house to let" : "Considered buying a house to let"}{" "}
                  <span className="text-stone-500">(p {plan.invest_probability.toFixed(2)})</span>
                </div>
                <FactorList factors={plan.invest_factors} />
              </>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

function Enterprise({ owns, venture }: { owns: BusinessRef[]; venture: VentureView | null }) {
  if (owns.length === 0 && !venture) return null;
  const d = venture?.decision;
  return (
    <Card>
      <CardHeader>
        <CardTitle>Enterprise</CardTitle>
        {venture && venture.ventures_failed > 0 && (
          <span className="text-[10px] text-rose-300">
            {venture.ventures_failed} failed venture{venture.ventures_failed === 1 ? "" : "s"}
          </span>
        )}
      </CardHeader>
      <CardContent className="space-y-1 text-[11px]">
        {owns.map((b) => (
          <div key={b.id} className="text-stone-400">
            {b.owner ? (b.open ? "Owns " : "Owned ") : "Founded "}
            <span className={b.open ? "text-stone-200" : "text-stone-500"}>{b.name}</span>
            {!b.open && " (closed)"}
          </div>
        ))}
        {venture?.plan && (
          <div className="text-amber-100">Plans to open a {humanize(venture.plan.business_kind)} today</div>
        )}
        {d && (
          <div className="rounded border border-stone-800 p-1.5">
            <div className="text-stone-300">
              Day {d.day + 1}: {d.wants_venture ? "decided to start" : "did not start"} a {humanize(d.business_kind)}{" "}
              <span className="text-stone-500">
                ({howLikely(d.probability, d.decided_by)}, needs {d.funds_needed.toLocaleString()} cr)
              </span>
            </div>
            <div className="mt-0.5 flex flex-wrap gap-1">
              {Object.entries(d.factors)
                .filter(([, v]) => Math.abs(v) >= 0.01)
                .sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]))
                .map(([k, v]) => (
                  <span key={k} className={`text-[10px] ${v >= 0 ? "text-emerald-300" : "text-rose-300"}`}>
                    {humanize(k)} {v >= 0 ? "+" : ""}
                    {v.toFixed(2)}
                  </span>
                ))}
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

const OUTCOME_COLOURS: Record<string, string> = {
  open: "text-amber-200",
  kept: "text-emerald-300",
  broken: "text-rose-300",
  lapsed: "text-stone-400",
  void: "text-stone-500",
};

function dueTime(iso: string): string {
  const d = new Date(iso);
  return d.toLocaleString("en-GB", { weekday: "short", hour: "2-digit", minute: "2-digit" });
}

function Promises({ agreements, record }: { agreements: AgreementView[]; record: PromiseRecord }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Promises and deals</CardTitle>
        <span className="text-[10px] text-stone-500">
          kept {record.kept} · broken {record.broken} · trusted {record.trustworthiness.toFixed(2)}
          {record.reputation_immune && <span className="ml-1 text-violet-300">· immune</span>}
        </span>
      </CardHeader>
      <CardContent className="space-y-1.5">
        {agreements.slice(0, 8).map((a) => (
          <div key={a.id} className="rounded border border-stone-800 p-1.5 text-[11px]">
            <div className="flex items-center gap-1.5">
              <Badge>{humanize(a.kind)}</Badge>
              <span className={OUTCOME_COLOURS[a.outcome] ?? ""}>{a.outcome}</span>
              <span className="ml-auto text-[10px] text-stone-500">
                with {a.parties.map((p) => p.name).join(", ")}
              </span>
            </div>
            <ul className="mt-1 space-y-0.5">
              {a.terms.map((t, i) => (
                <li key={i} className="flex gap-1.5 text-[10px]">
                  <span className={OUTCOME_COLOURS[t.status] ?? ""}>{t.status}</span>
                  <span className={t.owed_by_citizen ? "text-stone-200" : "text-stone-400"}>
                    {t.description}
                    {t.owed_by_citizen && t.sincere === false && (
                      <span className="ml-1 text-rose-300/80" title="the engine's record of their intent">
                        (never meant it)
                      </span>
                    )}
                  </span>
                  {t.due && t.status === "open" && (
                    <span className="ml-auto shrink-0 text-stone-500">due {dueTime(t.due)}</span>
                  )}
                </li>
              ))}
            </ul>
          </div>
        ))}
        {agreements.length === 0 && <p className="text-[11px] text-stone-500">No recent promises or deals.</p>}
      </CardContent>
    </Card>
  );
}

export function CitizenPanel({
  simId,
  citizenId,
  summary,
  onSelectCitizen,
  onShowFamily,
}: {
  simId: string;
  citizenId: string;
  summary: SimulationSummary | null;
  onSelectCitizen: (id: string) => void;
  onShowFamily: (id: string) => void;
}) {
  const view = useCitizen(simId, citizenId);
  if (!view.data) {
    return (
      <>
        <Loading view={view} what="citizen details" />
        {summary && summary.cognition_provider !== "mock" && (
          <p className="px-4 text-[11px] text-stone-500">
            The town is still working through a tick. With a slow model that can take a while.
          </p>
        )}
      </>
    );
  }
  const d = view.data;
  const p = d.personality;
  return (
    <div className="space-y-2 p-2">
      <AsOf view={view} summary={summary} />
      <Card>
        <CardContent className="pt-3">
          <div className="flex items-start justify-between">
            <div>
              <div className="text-sm font-semibold text-stone-100">
                {d.identity.first_name} {d.identity.last_name}
              </div>
              <div className="text-[11px] text-stone-400">
                {d.identity.age} · {sexWord(d.identity.sex, d.identity.life_stage)} · {d.occupation}
                {d.identity.mind === "model" && <span className="text-sky-200"> · model mind</span>}
              </div>
            </div>
            <div className="text-right">
              <Badge className={d.view.alive ? "" : "border-red-900 text-red-300"}>
                {d.view.alive ? humanize(d.view.activity) : "deceased"}
              </Badge>
              <div className="mt-1 text-[10px] text-stone-500">
                {d.location_name ?? "on the move"} · ({d.view.x}, {d.view.y})
              </div>
            </div>
          </div>
          <p className="mt-2 text-[11px] leading-relaxed text-stone-400">{d.biography}</p>
          <Link
            href={storyPath(simId, citizenId)}
            // So that the browser's Back button returns to this citizen.
            onClick={() => window.history.replaceState(null, "", townPath(simId, citizenId))}
            className="mt-1.5 inline-block text-[11px] text-amber-200 underline underline-offset-2 hover:text-amber-100"
          >
            Read their life story
          </Link>
          {d.intention && (
            <p className="mt-1 text-[11px] text-stone-300">
              Intends to <span className="text-amber-100">{humanize(d.intention)}</span>
            </p>
          )}
        </CardContent>
      </Card>

      <MindSection d={d} summary={summary} />
      <Family f={d.family} onSelect={onSelectCitizen} onShowTree={() => onShowFamily(citizenId)} />
      <Enterprise owns={d.owns} venture={d.venture} />
      {d.housing && <Housing h={d.housing} onSelect={onSelectCitizen} />}
      <Civic civic={d.civic} roles={d.roles} />

      <Promises agreements={d.agreements} record={d.promises} />
      <CrimeRecordCard record={d.crime} onSelect={onSelectCitizen} />

      <Card>
        <CardHeader>
          <CardTitle>Needs</CardTitle>
          <span className="text-[10px] text-stone-500">mood {d.emotion.valence.toFixed(2)}</span>
        </CardHeader>
        <CardContent className="space-y-1">
          <Meter label="Hunger" value={d.needs.hunger} invert />
          <Meter label="Energy" value={d.needs.energy} />
          <Meter label="Social" value={d.needs.social} invert />
          <Meter label="Health" value={d.needs.health} />
          <Meter label="Purpose" value={d.needs.purpose} />
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Finances</CardTitle>
        </CardHeader>
        <CardContent className="grid grid-cols-2 gap-x-3 gap-y-1 text-[11px]">
          <span className="text-stone-400">Balance</span>
          <span className="text-right tabular-nums text-stone-100">{credits(d.balance)}</span>
          <span className="text-stone-400">Earned today</span>
          <span className="text-right tabular-nums">{credits(d.income_today)}</span>
          <span className="text-stone-400">Earned yesterday</span>
          <span className="text-right tabular-nums">{credits(d.income_yesterday)}</span>
          <span className="text-stone-400">Spent today</span>
          <span className="text-right tabular-nums">{credits(d.spent_today)}</span>
          <span className="text-stone-400">Inventory</span>
          <span className="text-right tabular-nums">
            {Object.entries(d.inventory)
              .filter(([, v]) => v > 0)
              .map(([k, v]) => `${v} ${humanize(k)}`)
              .join(", ") || "nothing"}
          </span>
          <span className="text-stone-400">Employed / idle days</span>
          <span className="text-right tabular-nums">
            {d.days_employed} / {d.days_unemployed}
          </span>
          <span className="text-stone-400">Skills</span>
          <span className="text-right text-[10px]">
            {Object.entries(d.skills)
              .map(([k, v]) => `${k} ${v.toFixed(2)}`)
              .join(" · ")}
          </span>
        </CardContent>
      </Card>

      <Goals goals={d.goals} past={d.past_goals} />

      <Learned insights={d.insights} reflections={d.reflections} experiences={d.experiences} />

      <Card>
        <CardHeader>
          <CardTitle>Recent decisions</CardTitle>
        </CardHeader>
        <CardContent className="space-y-1.5">
          {d.decisions.slice(0, 3).map((dec) => (
            <Decision key={`${dec.tick}-${dec.chosen}`} d={dec} />
          ))}
          {d.decisions.length === 0 && <p className="text-[11px] text-stone-500">No decisions yet.</p>}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Relationships</CardTitle>
          <span className="text-[10px] text-stone-500">reputation {d.reputation.toFixed(2)}</span>
        </CardHeader>
        <CardContent>
          <table className="w-full text-[11px]">
            <thead>
              <tr className="text-[10px] text-stone-500">
                <th className="text-left font-normal">person</th>
                <th className="text-right font-normal" title="how they feel about this citizen">
                  their view
                </th>
                <th className="text-right font-normal" title="how this citizen feels about them">
                  my view
                </th>
                <th className="text-right font-normal">trust</th>
              </tr>
            </thead>
            <tbody>
              {d.relationships.slice(0, 12).map((r) => (
                <tr key={r.target_id}>
                  <td className={RELATION_COLOURS[r.label] ?? ""}>
                    <button type="button" className="hover:underline" onClick={() => onSelectCitizen(r.target_id)}>
                      {r.name}
                    </button>{" "}
                    <span className="text-[9px] text-stone-500">{r.label}</span>
                  </td>
                  <td className="text-right tabular-nums text-stone-400">{r.their_affinity?.toFixed(2) ?? "–"}</td>
                  <td className="text-right tabular-nums">{r.affinity.toFixed(2)}</td>
                  <td className="text-right tabular-nums text-stone-400">{r.trust.toFixed(2)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {d.relationships.length === 0 && <p className="text-[11px] text-stone-500">Knows no one yet.</p>}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Memories</CardTitle>
        </CardHeader>
        <CardContent className="space-y-1">
          {d.memories.slice(0, 10).map((m) => (
            <div key={m.id} className="flex gap-2 text-[11px]">
              <span
                className={`mt-1 h-1.5 w-1.5 shrink-0 rounded-full ${
                  m.emotional_significance > 0.15
                    ? "bg-emerald-400"
                    : m.emotional_significance < -0.15
                      ? "bg-rose-400"
                      : "bg-stone-500"
                }`}
              />
              <span className="text-stone-300">{m.description}</span>
              <span className="ml-auto shrink-0 text-[10px] text-stone-500">{humanize(m.source)}</span>
            </div>
          ))}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Beliefs</CardTitle>
        </CardHeader>
        <CardContent className="space-y-0.5">
          {d.beliefs.slice(0, 8).map((b) => (
            <div key={b.key} className="flex justify-between gap-2 text-[10px]">
              <span className="truncate text-stone-400">{b.key}</span>
              <span className="shrink-0 text-stone-300">
                {String(b.value)}{" "}
                <span className="text-stone-500">
                  ({humanize(b.source)}
                  {b.hops > 0 ? `, ${b.hops} hop${b.hops > 1 ? "s" : ""}` : ""})
                </span>
              </span>
            </div>
          ))}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Personality</CardTitle>
        </CardHeader>
        <CardContent className="space-y-1">
          {(Object.keys(p) as (keyof typeof p)[]).map((k) => (
            <Trait key={k} label={humanize(k)} value={p[k]} />
          ))}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Action history</CardTitle>
        </CardHeader>
        <CardContent className="space-y-0.5">
          {d.actions.slice(0, 15).map((a, i) => (
            <div key={i} className="flex gap-2 text-[10px]">
              <span className="w-10 text-stone-500 tabular-nums">{a.tick}</span>
              <span className="text-stone-300">{humanize(a.action)}</span>
              <span className={a.outcome === "ok" || a.outcome === "started" ? "text-stone-500" : "text-amber-200"}>
                {humanize(a.outcome)}
              </span>
              {a.detail && <span className="truncate text-stone-500">{a.detail}</span>}
            </div>
          ))}
        </CardContent>
      </Card>
    </div>
  );
}
