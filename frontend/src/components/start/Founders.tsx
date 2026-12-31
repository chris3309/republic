"use client";

import { memo, useCallback, useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { api } from "@/lib/api";
import type { ChosenFounder, DrawnFounder, NewTownDefaults, Sex } from "@/lib/types";
import { cn } from "@/lib/utils";

/** What was typed for one founder. Empty means: as the seed draws it. */
export interface Pick {
  first: string;
  last: string;
  /** Kept as text, so that the field can be empty. */
  age: string;
  /** Empty: as drawn. */
  sex: Sex | "";
}

/** By place in the list of founders. */
export type Picks = Record<number, Pick>;

const NOTHING: Pick = { first: "", last: "", age: "", sex: "" };
const SEX_LABEL: Record<Sex, string> = { female: "Woman", male: "Man" };
const LONGEST_NAME = 30;

function isEmpty(pick: Pick | undefined): boolean {
  return !pick || (!pick.first.trim() && !pick.last.trim() && !pick.age && !pick.sex);
}

/** What the server is told: a list in order, up to the last founder somebody picked something for. */
export function chosenFounders(picks: Picks, people: number): ChosenFounder[] {
  const last = Math.max(-1, ...Object.keys(picks).map(Number).filter((i) => i < people && !isEmpty(picks[i])));
  return Array.from({ length: last + 1 }, (_, i) => {
    const { first, last: family, age, sex } = picks[i] ?? NOTHING;
    return {
      first_name: first.trim() || null,
      last_name: family.trim() || null,
      age: age ? Number(age) : null,
      sex: sex || null,
    };
  });
}

/** Who the seed would draw. Keeps the last answer while a new one is on its way. */
function useDrawn(seed: string, people: number, femaleShare: number, defaults: NewTownDefaults) {
  const [drawn, setDrawn] = useState<DrawnFounder[]>([]);
  const [failed, setFailed] = useState(false);
  const valid =
    /^\d+$/.test(seed) && people >= defaults.min_population && people <= defaults.max_population && people % 1 === 0;

  useEffect(() => {
    if (!valid) return;
    const abort = new AbortController();
    // Not on every key somebody presses in the seed or the number of citizens.
    const wait = setTimeout(() => {
      api
        .drawnFounders(seed, people, femaleShare, abort.signal)
        .then((d) => {
          setDrawn(d);
          setFailed(false);
        })
        .catch(() => {
          if (!abort.signal.aborted) setFailed(true);
        });
    }, 250);
    return () => {
      clearTimeout(wait);
      abort.abort();
    };
  }, [seed, people, femaleShare, valid]);

  return { drawn, failed, valid };
}

const FIELD =
  "w-full min-w-0 rounded border border-stone-700 bg-stone-950 px-2 py-1 text-xs text-stone-100 placeholder:text-stone-500 invalid:border-rose-400/60 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-amber-200/60";
const COLUMNS = "grid grid-cols-[1.75rem_minmax(0,1fr)_minmax(0,1fr)_4rem_5.5rem] items-center gap-2";

// `memo`: with hundreds of founders, a key pressed in one row should not redraw the others.
const Row = memo(function Row({
  index,
  drawn,
  pick,
  rules,
  ages,
  onChange,
}: {
  index: number;
  drawn: DrawnFounder;
  pick: Pick;
  rules: boolean;
  ages: string;
  onChange: (index: number, change: Partial<Pick>) => void;
}) {
  const [youngest, oldest] = ages.split("-");
  const who = `founder ${index + 1}`;
  // With the other sex picked, the drawn first name moves to its place on the other list.
  const firstName = pick.sex && pick.sex !== drawn.sex ? drawn.other_first_name : drawn.first_name;
  return (
    <li>
      <div className={COLUMNS}>
        <span className="text-right text-[10px] tabular-nums text-stone-500">{index + 1}</span>
        <input
          className={FIELD}
          aria-label={`First name of ${who}`}
          placeholder={firstName}
          maxLength={LONGEST_NAME}
          autoComplete="off"
          value={pick.first}
          onChange={(e) => onChange(index, { first: e.target.value })}
        />
        <input
          className={FIELD}
          aria-label={`Last name of ${who}`}
          placeholder={drawn.last_name}
          maxLength={LONGEST_NAME}
          autoComplete="off"
          value={pick.last}
          onChange={(e) => onChange(index, { last: e.target.value })}
        />
        <input
          className={cn(FIELD, "tabular-nums")}
          type="number"
          aria-label={`Age of ${who}`}
          placeholder={String(drawn.age)}
          min={youngest}
          max={oldest}
          step={1}
          value={pick.age}
          onChange={(e) => onChange(index, { age: e.target.value })}
        />
        <select
          className={FIELD}
          aria-label={`Sex of ${who}`}
          value={pick.sex}
          onChange={(e) => onChange(index, { sex: e.target.value as Sex | "" })}
        >
          <option value="">{SEX_LABEL[drawn.sex]}</option>
          <option value="female">Woman</option>
          <option value="male">Man</option>
        </select>
      </div>
      {rules && <p className="mt-0.5 pl-9 text-[10px] text-amber-200">Rules the town from the first day.</p>}
    </li>
  );
});

/** The people who will found the town, home by home, with room to rename them and set their ages and sexes. */
export function Founders({
  seed,
  people,
  femaleShare,
  defaults,
  firstRules,
  picks,
  setPicks,
}: {
  seed: string;
  people: number;
  /** Share (0..1) of the founders the seed makes women. */
  femaleShare: number;
  defaults: NewTownDefaults;
  /** Whether the first of them rules the town. */
  firstRules: boolean;
  picks: Picks;
  setPicks: (change: (picks: Picks) => Picks) => void;
}) {
  const { drawn, failed, valid } = useDrawn(seed, people, femaleShare, defaults);
  const change = useCallback(
    (index: number, part: Partial<Pick>) =>
      setPicks((all) => ({ ...all, [index]: { ...(all[index] ?? NOTHING), ...part } })),
    [setPicks],
  );
  const shown = drawn.slice(0, people);
  const picked = shown.filter((_, i) => !isEmpty(picks[i])).length;
  const ages = `${defaults.min_founder_age}-${defaults.max_founder_age}`;

  if (!valid) return <p className="text-[11px] text-stone-400">Fill in the number of citizens and the seed first.</p>;
  if (shown.length === 0) {
    return (
      <p className="text-[11px] text-stone-400">
        {failed ? "Can't get the list of founders from the server." : "Looking up who the seed draws..."}
      </p>
    );
  }
  return (
    <div>
      <div className="mb-2 flex items-center justify-between gap-2">
        <p className="text-[11px] text-stone-400" aria-live="polite">
          {picked === 0 ? "Nobody changed yet." : `${picked} of ${shown.length} changed.`}
        </p>
        <Button type="button" onClick={() => setPicks(() => ({}))} disabled={picked === 0}>
          Clear all
        </Button>
      </div>
      <div className="max-h-96 overflow-y-auto rounded-md border border-stone-800 p-3">
        <div className={cn(COLUMNS, "mb-1 text-[10px] text-stone-400")} aria-hidden>
          <span />
          <span>First name</span>
          <span>Last name</span>
          <span>Age</span>
          <span>Sex</span>
        </div>
        <ol className="space-y-1.5">
          {shown.map((d, i) => [
            d.home !== shown[i - 1]?.home && (
              <li key={`home-${i}`} className="pt-1.5 pl-9 text-[10px] font-medium text-stone-300">
                {d.home}
              </li>
            ),
            <Row
              key={i}
              index={i}
              drawn={d}
              pick={picks[i] ?? NOTHING}
              rules={firstRules && i === 0}
              ages={ages}
              onChange={change}
            />,
          ])}
        </ol>
      </div>
    </div>
  );
}
