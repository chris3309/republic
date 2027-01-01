"use client";

import { memo } from "react";
import { LineChart } from "@/components/charts/LineChart";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type {
  CrimeOverview,
  CrimeRecord,
  Metrics,
  PersonRef,
  PrisonerView,
  TheftOutcome,
  TheftView,
} from "@/lib/types";
import { credits } from "@/lib/utils";

type Select = (id: string) => void;

function Name({ p, onSelect }: { p: PersonRef; onSelect: Select }) {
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

function people(n: number): string {
  return n === 1 ? "1 person" : `${n} people`;
}

function times(n: number): string {
  return n === 1 ? "once" : `${n} times`;
}

function days(n: number): string {
  return n === 1 ? "1 day" : `${n} days`;
}

/** "5 (1 innocent)" */
function withInnocents(all: number, innocent: number): string | number {
  return innocent > 0 ? `${all} (${innocent} innocent)` : all;
}

const OUTCOME_COLOUR: Partial<Record<TheftOutcome, string>> = {
  forgiven: "text-sky-200",
  reprieved: "text-sky-200",
  warned: "text-stone-300",
  condemned: "text-rose-300",
  executed: "text-rose-300",
};

/** What the sentence was, before the name of whoever got it. */
function sentence(t: TheftView): string {
  if (t.outcome === "forgiven") return "Let off because they were hungry";
  if (t.outcome === "warned") return "Found guilty and let go with a warning";
  const parts: string[] = [];
  if (t.fine > 0) {
    parts.push(
      `fined ${credits(t.fine)}${t.fine_paid < t.fine ? ` (could pay ${credits(t.fine_paid)})` : ""}`,
    );
  }
  if (t.jail_days > 0) parts.push(`sent to jail for ${days(t.jail_days)}`);
  if (t.outcome === "condemned") parts.push("sentenced to death");
  if (t.outcome === "reprieved") parts.push("sentenced to death, but it was not carried out");
  if (t.outcome === "executed") parts.push("executed");
  const text = parts.join(" and ") || "Punished";
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** What became of a theft: a punishment, mercy, or nothing so far. */
function Outcome({ t, onSelect }: { t: TheftView; onSelect: Select }) {
  if (!t.punished) {
    const known = t.suspects.length > 0 && t.outcome === "no_law";
    return known ? <div>Not punished: there was no law against theft then</div> : null;
  }
  const guilty = t.punished.id === t.thief?.id;
  return (
    <div className={OUTCOME_COLOUR[t.outcome] ?? "text-amber-200"}>
      {sentence(t)}: <Name p={t.punished} onSelect={onSelect} />
      {!guilty && <span className="text-rose-300"> · innocent</span>}
    </div>
  );
}

/** One theft as the engine recorded it, next to what people believe. */
function Theft({ t, onSelect }: { t: TheftView; onSelect: Select }) {
  return (
    <li className="space-y-0.5 rounded border border-stone-800 p-1.5 text-[11px] text-stone-400">
      <div className="flex items-start gap-1.5">
        <Badge className="shrink-0 whitespace-nowrap">day {t.day + 1}</Badge>
        <span>
          {t.thief ? <Name p={t.thief} onSelect={onSelect} /> : "A rumour: someone"} took {t.goods} from{" "}
          {t.victim_is_citizen ? (
            <button type="button" className="text-stone-200 hover:underline" onClick={() => onSelect(t.victim_id)}>
              {t.victim_name}
            </button>
          ) : (
            <span className="text-stone-200">{t.victim_name}</span>
          )}
          {t.way === "home" && "'s home"}
        </span>
      </div>
      {t.thief && (
        <div>
          {t.guard ? (
            <>
              Seen by <Name p={t.guard} onSelect={onSelect} />, on guard
            </>
          ) : t.seen_by.length > 0 ? (
            `Seen by ${people(t.seen_by.length)}`
          ) : (
            "Nobody saw it"
          )}
          {!t.noticed && " · not noticed yet"}
        </div>
      )}
      {t.suspects.length > 0 && (
        <div>
          People are sure it was{" "}
          {t.suspects.map((s, i) => (
            <span key={s.person.id}>
              {i > 0 && ", "}
              <Name p={s.person} onSelect={onSelect} /> ({s.believers}
              {!s.guilty && <span className="text-rose-300">, innocent</span>})
            </span>
          ))}
        </div>
      )}
      <Outcome t={t} onSelect={onSelect} />
    </li>
  );
}

function Thefts({ thefts, onSelect }: { thefts: TheftView[]; onSelect: Select }) {
  return (
    <ul className="space-y-1">
      {thefts.map((t) => (
        <Theft key={t.id} t={t} onSelect={onSelect} />
      ))}
    </ul>
  );
}

/** Written like the clock in the top bar, e.g. "Tue, 5 Jan, 12:00". */
function when(iso: string): string {
  return new Date(iso).toLocaleString("en-GB", {
    weekday: "short",
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/** Until when someone is held, or when they are to be executed. */
function fate(p: PrisonerView): string {
  return p.to_die
    ? `to be executed on ${when(p.until)}, unless the law is repealed first`
    : `until ${when(p.until)}`;
}

/** For the citizen inspector: what they did, what was done to them, what others think. */
export function CrimeRecordCard({ record, onSelect }: { record: CrimeRecord | null; onSelect: Select }) {
  if (!record) return null;
  const clean = record.thefts === 0 && record.times_robbed === 0 && record.recent.length === 0;
  if (clean && record.convictions === 0 && !record.guard && !record.never_named) return null;
  return (
    <Card>
      <CardHeader>
        <CardTitle>Theft</CardTitle>
        <span className="text-[10px] text-stone-500">
          stole {times(record.thefts)} · robbed {times(record.times_robbed)}
        </span>
      </CardHeader>
      <CardContent className="space-y-1 text-[11px] text-stone-400">
        {record.prisoner && (
          <div className={record.prisoner.to_die ? "text-rose-300" : "text-amber-200"}>
            {record.prisoner.to_die ? "In jail, sentenced to death: " : "In jail "}
            {fate(record.prisoner)}
            {record.prisoner.guilty === false && " · innocent"}
          </div>
        )}
        {record.guard && (
          <div className="text-sky-200">Town guard, paid {credits(record.guard.paid)} so far</div>
        )}
        {record.never_named && (
          <div className="text-violet-300">Wears the Ring of Gyges: nobody can say it was them</div>
        )}
        {record.thought_a_thief_by > 0 && (
          <div className="text-rose-300">
            {people(record.thought_a_thief_by)} {record.thought_a_thief_by === 1 ? "thinks" : "think"} they stole
            something lately
          </div>
        )}
        {record.convictions > 0 && (
          <div>
            Found guilty {times(record.convictions)}
            {record.jail_terms > 0 && ` · sent to jail ${times(record.jail_terms)}`}
          </div>
        )}
        {record.fines_paid > 0 && <div>Paid {credits(record.fines_paid)} in fines</div>}
        <Thefts thefts={record.recent} onSelect={onSelect} />
      </CardContent>
    </Card>
  );
}

/** Drawn again only when new metrics arrive, once a simulated hour. */
const TheftChart = memo(function TheftChart({ history }: { history: Metrics[] }) {
  return (
    <LineChart
      xs={history.map((m) => (m.tick ?? 0) / 96)}
      min={0}
      series={[
        { label: "thefts", colour: "#e8935a", values: history.map((m) => m.thefts ?? 0) },
        { label: "blamed on an innocent", colour: "#8fc3e0", values: history.map((m) => m.wrongly_blamed ?? 0) },
      ]}
    />
  );
});

function Figure({ label, value }: { label: string; value: string | number }) {
  return (
    <>
      <span>{label}</span>
      <span className="text-right tabular-nums text-stone-100">{value}</span>
    </>
  );
}

/** For the Government tab: theft and justice in the whole town. */
export function TownCrimeCard({
  crime,
  history,
  onSelect,
}: {
  crime: CrimeOverview | null;
  history: Metrics[];
  onSelect: Select;
}) {
  if (!crime) return null;
  const s = crime.stats;
  return (
    <Card>
      <CardHeader>
        <CardTitle>Theft and justice</CardTitle>
        <span className="text-[10px] text-stone-500">since day 1</span>
      </CardHeader>
      <CardContent className="space-y-2 text-[11px] text-stone-400">
        <div className="grid grid-cols-[1fr_auto] gap-x-3 gap-y-0.5">
          <Figure label="Thefts" value={s.thefts} />
          <Figure label="Worth of what was taken" value={credits(s.worth_taken)} />
          <Figure label="Seen by somebody" value={s.detected} />
          <Figure label="Noticed by the victim" value={s.noticed} />
          <Figure label="Blamed on an innocent" value={s.wrongly_blamed} />
          <Figure label="Fined" value={withInnocents(s.fined, s.wrongly_fined)} />
          <Figure label="Fines paid" value={credits(s.fines_paid)} />
          {s.jailed > 0 && <Figure label="Sent to jail" value={withInnocents(s.jailed, s.wrongly_jailed)} />}
          {s.condemned > 0 && (
            <>
              <Figure label="Sentenced to death" value={s.condemned} />
              <Figure label="Executed" value={withInnocents(s.executed, s.wrongly_executed)} />
            </>
          )}
          {s.jail_food > 0 && <Figure label="Paid for meals in jail" value={credits(s.jail_food)} />}
          {s.warned > 0 && <Figure label="Let go with a warning" value={s.warned} />}
          <Figure label="Let off because they were hungry" value={s.forgiven} />
          <Figure label="Paid to guards" value={credits(s.guard_wages)} />
        </div>
        {crime.punishments.length > 0 ? (
          <p>
            The law: {crime.punishments.join("; ")}. It takes a guard who saw it, or {crime.believers_needed} people
            who are sure who it was.
          </p>
        ) : (
          <p>No law against theft: only what people think of a thief.</p>
        )}
        {crime.prisoners.length > 0 && (
          <div>
            In jail:
            <ul>
              {crime.prisoners.map((p) => (
                <li key={p.person.id} className={p.to_die ? "text-rose-300" : "text-amber-200"}>
                  <Name p={p.person} onSelect={onSelect} />, {fate(p)}
                  {p.guilty === false && " · innocent"}
                </li>
              ))}
            </ul>
          </div>
        )}
        <p>
          Guards:{" "}
          {crime.guards.length === 0
            ? "none"
            : crime.guards.map((g, i) => (
                <span key={g.person.id}>
                  {i > 0 && ", "}
                  <Name p={g.person} onSelect={onSelect} />
                </span>
              ))}
        </p>
        <TheftChart history={history} />
        {crime.recent.length > 0 ? (
          <Thefts thefts={crime.recent} onSelect={onSelect} />
        ) : (
          <p className="text-stone-500">No thefts in the last days.</p>
        )}
      </CardContent>
    </Card>
  );
}
