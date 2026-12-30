"use client";

import { memo } from "react";
import { LineChart } from "@/components/charts/LineChart";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { CrimeOverview, CrimeRecord, Metrics, PersonRef, TheftView } from "@/lib/types";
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

/** What became of a theft: a fine, mercy, or nothing so far. */
function Outcome({ t, onSelect }: { t: TheftView; onSelect: Select }) {
  if (!t.punished) {
    const known = t.suspects.length > 0 && t.outcome === "no_law";
    return known ? <div>Not fined: there was no law against theft then</div> : null;
  }
  const guilty = t.punished.id === t.thief?.id;
  return (
    <div className={t.outcome === "forgiven" ? "text-sky-200" : "text-amber-200"}>
      {t.outcome === "forgiven" ? (
        <>
          Let off because they were hungry: <Name p={t.punished} onSelect={onSelect} />
        </>
      ) : (
        <>
          Fined {credits(t.fine)}
          {t.fine_paid < t.fine && ` (could pay ${credits(t.fine_paid)})`}:{" "}
          <Name p={t.punished} onSelect={onSelect} />
        </>
      )}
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

/** For the citizen inspector: what they did, what was done to them, what others think. */
export function CrimeRecordCard({ record, onSelect }: { record: CrimeRecord | null; onSelect: Select }) {
  if (!record) return null;
  const clean = record.thefts === 0 && record.times_robbed === 0 && record.recent.length === 0;
  if (clean && !record.guard && !record.never_named) return null;
  return (
    <Card>
      <CardHeader>
        <CardTitle>Theft</CardTitle>
        <span className="text-[10px] text-stone-500">
          stole {times(record.thefts)} · robbed {times(record.times_robbed)}
        </span>
      </CardHeader>
      <CardContent className="space-y-1 text-[11px] text-stone-400">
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
          <Figure label="Fined" value={s.wrongly_fined > 0 ? `${s.fined} (${s.wrongly_fined} innocent)` : s.fined} />
          <Figure label="Fines paid" value={credits(s.fines_paid)} />
          <Figure label="Let off because they were hungry" value={s.forgiven} />
          <Figure label="Paid to guards" value={credits(s.guard_wages)} />
        </div>
        <p>
          {crime.fines_in_force
            ? `Someone is fined when a guard sees them steal, or when ${crime.believers_needed} people are sure it was them.`
            : "No law against theft: only what people think of a thief."}
        </p>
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
