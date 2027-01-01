"use client";

import { Dices } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { type FormEvent, type ReactNode, useEffect, useState } from "react";
import { SPEEDS } from "@/components/panels/TopBar";
import { chosenFounders, Founders, type Picks } from "@/components/start/Founders";
import { Button } from "@/components/ui/button";
import { API_URL, ApiError, api } from "@/lib/api";
import type { Government, NewTownDefaults, SimulationSummary } from "@/lib/types";
import { remembered, townPath } from "@/lib/useTowns";
import { cn } from "@/lib/utils";

/** What the server has to say before a town exists: its suggestions, and the towns there are. */
function useStartData() {
  const [defaults, setDefaults] = useState<NewTownDefaults | null>(null);
  const [towns, setTowns] = useState<SimulationSummary[]>([]);
  const [error, setError] = useState<string | null>(null);
  // The town this browser opened last: read on the client, as storage is not there while the page is built.
  const [last, setLast] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    let retry: ReturnType<typeof setTimeout> | null = null;
    const load = async () => {
      try {
        const [d, t] = await Promise.all([api.newTownDefaults(), api.simulations()]);
        if (cancelled) return;
        setError(null);
        setDefaults(d);
        setTowns(t);
        setLast(remembered());
      } catch (e) {
        if (cancelled) return;
        setError(String(e));
        retry = setTimeout(load, 2000);
      }
    };
    void load();
    return () => {
      cancelled = true;
      if (retry) clearTimeout(retry);
    };
  }, []);

  return { defaults, towns, last, error };
}

export function StartPage() {
  const { defaults, towns, last, error } = useStartData();

  return (
    <div className="min-h-screen overflow-y-auto">
      <div className="mx-auto max-w-5xl px-6 py-10">
        <header className="mb-8 max-w-3xl">
          <h1 className="text-2xl font-semibold tracking-wide text-stone-100">Republic</h1>
          <p className="mt-3 text-sm leading-relaxed text-stone-300">
            A town of simulated citizens. Each one has needs, money, a personality and memories, and decides for
            themselves what to do: work, eat, talk, make friends and promises, start a business, have children or
            found a government. Nothing is scripted. What happens comes from the rules and from their choices.
          </p>
          <p className="mt-2 text-sm leading-relaxed text-stone-400">
            Choose how the town starts, then found it and watch. Only the speed can be changed once the town exists.
          </p>
          <p className="mt-2 text-sm leading-relaxed text-stone-400">
            Or run the same town several ways and compare:{" "}
            <Link href="/experiments" className="text-amber-200 underline underline-offset-2 hover:text-amber-100">
              experiments
            </Link>
            .
          </p>
        </header>

        {!defaults ? (
          <p className="text-sm text-stone-400">
            {error ? `Can't reach the server at ${API_URL} (${error}). Trying again...` : "Connecting to the server..."}
          </p>
        ) : (
          <div className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_18rem]">
            <NewTownForm defaults={defaults} towns={towns} />
            <TownList towns={towns} last={last} />
          </div>
        )}
      </div>
    </div>
  );
}

const GOVERNMENTS: { value: Government; label: string; text: string }[] = [
  {
    value: "free",
    label: "Free to found one",
    text: "No government at the start. If enough citizens want one they can found a council, which then votes on laws such as taxes, help for the poor or a cap on food prices.",
  },
  {
    value: "forbidden",
    label: "No government allowed",
    text: "Everything else works the same, but nobody can found a council. The town has to get by without one.",
  },
  {
    value: "philosopher_king",
    label: "Philosopher king",
    text: "From the first day the wisest and most caring adult rules alone, by decree. The more caring they are, the more they weigh what everyone else wants. When they die, the council goes to majority rule.",
  },
  {
    value: "ruler",
    label: "First founder rules",
    text: "From the first day the first founding citizen rules alone, by decree. That is the first person in the list under People. When they die, the council goes to majority rule.",
  },
  {
    value: "off",
    label: "Government left out",
    text: "Government is taken out of the simulation altogether. Citizens never think about it, so the run also skips the work that goes with it.",
  },
];

export const INPUT =
  "mt-1 w-full rounded-md border border-stone-700 bg-stone-950 px-2 py-1.5 text-sm text-stone-100 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-amber-200/60";

export function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="rounded-lg border border-stone-800 bg-stone-900/60 p-4">
      <h2 className="mb-3 text-[11px] font-semibold tracking-wider text-stone-400 uppercase">{title}</h2>
      <div className="space-y-4">{children}</div>
    </section>
  );
}

/** A setting: its name, the control, and in plain words what it does. */
export function Setting({ label, help, children }: { label: ReactNode; help: ReactNode; children: ReactNode }) {
  return (
    <div>
      <label className="block text-xs font-medium text-stone-200">
        {label}
        {children}
      </label>
      <p className="mt-1 text-[11px] leading-relaxed text-stone-400">{help}</p>
    </div>
  );
}

/** How long a simulated day takes in real time at `speed` ticks a second. */
function dayTakes(speed: number, tickMinutes: number): string {
  const seconds = (24 * 60) / tickMinutes / speed;
  if (seconds < 90) return `${Math.round(seconds)} seconds`;
  const minutes = seconds / 60;
  return `${minutes < 10 ? minutes.toFixed(1) : Math.round(minutes)} minutes`;
}

function randomSeed(): number {
  return Math.floor(Math.random() * 1_000_000);
}

function Punishment({
  checked,
  onChange,
  label,
  text,
}: {
  checked: boolean;
  onChange: (checked: boolean) => void;
  label: string;
  text: string;
}) {
  return (
    <div>
      <label className="flex items-start gap-2 text-xs font-medium text-stone-200">
        <input
          type="checkbox"
          className="mt-0.5 accent-amber-200"
          checked={checked}
          onChange={(e) => onChange(e.target.checked)}
        />
        {label}
      </label>
      <p className="mt-0.5 pl-5 text-[11px] leading-relaxed text-stone-400">{text}</p>
    </div>
  );
}

function NewTownForm({ defaults, towns }: { defaults: NewTownDefaults; towns: SimulationSummary[] }) {
  const router = useRouter();
  const [name, setName] = useState("Republic");
  // Numbers are kept as text, so that a field can be empty while someone types.
  const [population, setPopulation] = useState(String(defaults.population));
  const [seed, setSeed] = useState("42");
  const [choosing, setChoosing] = useState(false);
  const [picks, setPicks] = useState<Picks>({});
  const [government, setGovernment] = useState<Government>("free");
  const [percent, setPercent] = useState(Math.round(defaults.model_share * 100));
  const [waits, setWaits] = useState(defaults.minds_wait);
  const [theft, setTheft] = useState(defaults.theft);
  const [sameSex, setSameSex] = useState(defaults.same_sex_partners);
  const [advice, setAdvice] = useState(defaults.advice);
  const [jail, setJail] = useState(defaults.jail);
  const [executions, setExecutions] = useState(defaults.executions);
  const [speed, setSpeed] = useState(defaults.speed);
  const [startRunning, setStartRunning] = useState(true);
  const running = towns.filter((t) => t.running);
  const [pauseOthers, setPauseOthers] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const people = Number(population) || 0;
  const minds = Math.round((percent / 100) * people);
  const speeds = SPEEDS.includes(speed) ? SPEEDS : [...SPEEDS, speed].sort((a, b) => a - b);
  const mock = defaults.cognition_provider === "mock";
  const problem = defaults.cognition_problem;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const made = await api.create({
        name: name.trim() || "Republic",
        seed: Number(seed),
        population: people,
        speed,
        government,
        model_share: percent / 100,
        minds_wait: percent > 0 && waits,
        theft,
        same_sex_partners: sameSex,
        advice,
        jail: theft && jail,
        executions: theft && executions,
        founders: choosing ? chosenFounders(picks, people) : [],
        start: startRunning,
      });
      // The new town exists whether or not the others could be paused.
      if (pauseOthers) {
        await Promise.all(running.map((t) => api.control(t.id, "pause").catch(() => undefined)));
      }
      router.push(townPath(made.id));
    } catch (err) {
      const said = err instanceof ApiError ? err.reason : null;
      setError(said ?? (err instanceof Error ? err.message : String(err)));
      setBusy(false);
    }
  };

  return (
    <form onSubmit={(e) => void submit(e)} className="space-y-4" aria-label="Set up a new town">
      <Section title="The town">
        <Setting label="Name" help="What the town is called. It's only a label, shown in the top bar and the list of towns.">
          <input className={INPUT} value={name} maxLength={60} onChange={(e) => setName(e.target.value)} />
        </Setting>
        <div className="grid gap-4 sm:grid-cols-2">
          <Setting
            label="Citizens"
            help={`How many people found the town, from ${defaults.min_population} to ${defaults.max_population}. More people means more going on, and more work for the server on every tick.`}
          >
            <input
              className={INPUT}
              type="number"
              required
              min={defaults.min_population}
              max={defaults.max_population}
              value={population}
              onChange={(e) => setPopulation(e.target.value)}
            />
          </Setting>
          <Setting
            label="Seed"
            help="Every chance event in the run is drawn from this number. The same seed with the same settings gives the same town and, with rule minds only, the same story. Change it for a different town."
          >
            <div className="flex gap-2">
              <input
                className={INPUT}
                type="number"
                required
                min={0}
                step={1}
                value={seed}
                onChange={(e) => setSeed(e.target.value)}
              />
              <Button
                type="button"
                size="md"
                className="mt-1 shrink-0"
                onClick={() => setSeed(String(randomSeed()))}
                title="Pick a random seed"
              >
                <Dices className="h-3.5 w-3.5" /> Random
              </Button>
            </div>
          </Setting>
        </div>
      </Section>

      <Section title="People">
        <div>
          <label className="flex items-start gap-2 text-xs font-medium text-stone-200">
            <input
              type="checkbox"
              className="mt-0.5 accent-amber-200"
              checked={sameSex}
              onChange={(e) => setSameSex(e.target.checked)}
            />
            Partners of the same sex
          </label>
          <p className="mt-1 pl-5 text-[11px] leading-relaxed text-stone-400">
            {sameSex
              ? "Any two adults who grow close can become partners. Two partners of the same sex can't have children together."
              : "Partnerships form between a woman and a man only."}{" "}
            A child needs a mother and a father, and the mother carries it.
          </p>
        </div>
        <div>
          <label className="flex items-start gap-2 text-xs font-medium text-stone-200">
            <input
              type="checkbox"
              className="mt-0.5 accent-amber-200"
              checked={choosing}
              onChange={(e) => setChoosing(e.target.checked)}
            />
            Choose names, ages and sexes
          </label>
          <p className="mt-1 pl-5 text-[11px] leading-relaxed text-stone-400">
            {choosing
              ? `These are the people the seed draws, home by home. Type over whatever you like; what you leave empty stays as it is. Founders are adults, from ${defaults.min_founder_age} to ${defaults.max_founder_age}. People who share a home and a last name are family.`
              : "The seed decides who founds the town, each a woman or a man at even odds. Tick this to see them and to give some or all of them a name, an age and a sex."}
          </p>
        </div>
        {choosing && (
          <Founders
            seed={seed}
            people={people}
            defaults={defaults}
            firstRules={government === "ruler"}
            picks={picks}
            setPicks={setPicks}
          />
        )}
      </Section>

      <Section title="Government">
        <fieldset className="space-y-2">
          <legend className="sr-only">How the town is governed at the start</legend>
          {GOVERNMENTS.map((g) => (
            <label
              key={g.value}
              className={cn(
                "flex cursor-pointer gap-3 rounded-md border px-3 py-2",
                government === g.value ? "border-amber-200/40 bg-amber-200/10" : "border-stone-800 hover:bg-stone-800/50",
              )}
            >
              <input
                type="radio"
                name="government"
                className="mt-1 accent-amber-200"
                value={g.value}
                checked={government === g.value}
                onChange={() => setGovernment(g.value)}
              />
              <span>
                <span className="block text-xs font-medium text-stone-100">{g.label}</span>
                <span className="mt-0.5 block text-[11px] leading-relaxed text-stone-400">{g.text}</span>
              </span>
            </label>
          ))}
        </fieldset>
      </Section>

      <Section title="Theft">
        <div>
          <label className="flex items-start gap-2 text-xs font-medium text-stone-200">
            <input
              type="checkbox"
              className="mt-0.5 accent-amber-200"
              checked={theft}
              onChange={(e) => setTheft(e.target.checked)}
            />
            People can steal
          </label>
          <p className="mt-1 pl-5 text-[11px] leading-relaxed text-stone-400">
            {theft
              ? "Citizens may take food or money when need or greed outweighs honesty and the fear of being caught. Witnesses talk, and sometimes the wrong person gets the blame. A council can pass fines, hire guards and spare the hungry."
              : "Nobody steals, however hungry or greedy they are."}
          </p>
          {theft && (
            <div className="mt-3 space-y-2 pl-5">
              <Punishment
                checked={jail}
                onChange={setJail}
                label="Allow jail"
                text="The council may vote to lock thieves up for 2 or 5 days. The town gets a jail."
              />
              <Punishment
                checked={executions}
                onChange={setExecutions}
                label="Allow executions"
                text="The council may vote for the death penalty, for a first or a third theft. Innocent people can be executed too."
              />
              <p className="text-[11px] leading-relaxed text-stone-500">
                Allowing them only lets the council decide. Many councils never pass such laws.
              </p>
            </div>
          )}
        </div>
      </Section>

      <Section title="Learning from others">
        <div>
          <label className="flex items-start gap-2 text-xs font-medium text-stone-200">
            <input
              type="checkbox"
              className="mt-0.5 accent-amber-200"
              checked={advice}
              onChange={(e) => setAdvice(e.target.checked)}
            />
            People pass on what they learned
          </label>
          <p className="mt-1 pl-5 text-[11px] leading-relaxed text-stone-400">
            {advice
              ? "Citizens give each other advice in conversation: which shop has food, where asking for work gets nowhere, who keeps their word, whether the council looks after people like them. Listeners take it on as far as they trust the speaker, and children learn from their parents."
              : "Everyone learns only from what happens to them."}
          </p>
        </div>
      </Section>

      <Section title="Minds">
        <Setting
          label={
            <span className="flex justify-between">
              <span>Model minds</span>
              <span className="tabular-nums text-stone-300">
                {percent}% · {minds} of {people} founders
              </span>
            </span>
          }
          help="The share of founders whose bigger decisions a language model makes: partners, children, homes, businesses, prices, promises, votes and goals. It also plans their mornings and speaks for them. Everyone else decides by the rules. Children take the kind of mind one of their parents has."
        >
          <input
            className="mt-2 w-full accent-amber-200"
            type="range"
            min={0}
            max={100}
            step={5}
            value={percent}
            onChange={(e) => setPercent(Number(e.target.value))}
          />
        </Setting>
        {percent > 0 && (
          <div>
            <label className="flex items-start gap-2 text-xs font-medium text-stone-200">
              <input
                type="checkbox"
                className="mt-0.5 accent-amber-200"
                checked={waits}
                onChange={(e) => setWaits(e.target.checked)}
              />
              Wait for every answer
            </label>
            <p className="mt-1 pl-5 text-[11px] leading-relaxed text-stone-400">
              {waits
                ? "Each tick stops until the model has answered everything, spoken lines included. The town is then as slow as the model, which on your own computer can be very slow."
                : "The town slows down just enough for the model to make its decisions in time. If the model is slow, model minds speak by the rules instead."}
            </p>
          </div>
        )}
        <div
          className={cn(
            "rounded-md border px-3 py-2 text-[11px] leading-relaxed",
            problem ? "border-rose-400/40 bg-rose-400/10 text-rose-200" : "border-stone-800 text-stone-400",
          )}
        >
          {problem ? (
            <>
              The server is set to use <span className="font-medium">{defaults.cognition_provider}</span>, but it
              can&apos;t: {problem}. A town can&apos;t be founded until that is fixed on the server.
            </>
          ) : mock ? (
            <>
              The server answers with the <span className="font-medium text-stone-200">mock model</span>: simple rules
              that cost nothing and need no setup. For a real model, set COGNITION_PROVIDER on the server (see the
              README), then reload this page.
            </>
          ) : (
            <>
              New towns use <span className="font-medium text-stone-200">{defaults.cognition_provider}</span>, as set on
              the server.
              {percent === 0 &&
                " With no model minds, it is still asked now and then: for a few hard choices and to voice some conversations."}
              {percent > 0 && " Only model minds use it; the others decide and speak by the rules alone."}
            </>
          )}
        </div>
      </Section>

      <Section title="Pace">
        <Setting
          label="Speed"
          help={`Ticks per real second. One tick is ${defaults.tick_minutes} simulated minutes, so at ${speed}× a simulated day takes about ${dayTakes(speed, defaults.tick_minutes)}${percent > 0 ? ", or longer while the model catches up" : ""}. You can change it any time from the top bar.`}
        >
          <div className="mt-1 flex flex-wrap gap-1" role="radiogroup" aria-label="Ticks per second">
            {speeds.map((s) => (
              <button
                key={s}
                type="button"
                role="radio"
                aria-checked={speed === s}
                onClick={() => setSpeed(s)}
                className={cn(
                  "rounded border px-2.5 py-1 text-xs tabular-nums",
                  speed === s
                    ? "border-amber-200/40 bg-amber-200/15 text-amber-100"
                    : "border-stone-700 text-stone-300 hover:bg-stone-800",
                )}
              >
                {s}×
              </button>
            ))}
          </div>
        </Setting>
        <div>
          <label className="flex items-start gap-2 text-xs font-medium text-stone-200">
            <input
              type="checkbox"
              className="mt-0.5 accent-amber-200"
              checked={startRunning}
              onChange={(e) => setStartRunning(e.target.checked)}
            />
            Start as soon as it is founded
          </label>
          <p className="mt-1 pl-5 text-[11px] leading-relaxed text-stone-400">
            {startRunning
              ? "The clock starts right away."
              : "The town waits at the start of day 1 until you press Play, so you can look around first."}
          </p>
        </div>
        {running.length > 0 && (
          <div>
            <label className="flex items-start gap-2 text-xs font-medium text-stone-200">
              <input
                type="checkbox"
                className="mt-0.5 accent-amber-200"
                checked={pauseOthers}
                onChange={(e) => setPauseOthers(e.target.checked)}
              />
              Pause {running.length === 1 && running[0] ? running[0].name : `the ${running.length} towns that are running`}
            </label>
            <p className="mt-1 pl-5 text-[11px] leading-relaxed text-stone-400">
              Running towns share the server, and the model, with the new one.
            </p>
          </div>
        )}
      </Section>

      {error && (
        <p role="alert" className="text-xs text-rose-300">
          Could not found the town. {error}
        </p>
      )}
      <Button type="submit" variant="default" size="md" disabled={busy || problem !== null}>
        {busy ? "Founding..." : "Found the town"}
      </Button>
    </form>
  );
}

function TownList({ towns, last }: { towns: SimulationSummary[]; last: string | null }) {
  const router = useRouter();
  return (
    <aside>
      <h2 className="mb-2 text-[11px] font-semibold tracking-wider text-stone-400 uppercase">Your towns</h2>
      {towns.length === 0 ? (
        <p className="text-xs leading-relaxed text-stone-500">
          None yet. The town you found here is kept, and you can come back to it from this page.
        </p>
      ) : (
        <ul className="space-y-1">
          {towns.map((t) => (
            <li key={t.id}>
              <button
                onClick={() => router.push(townPath(t.id))}
                className="w-full rounded-md border border-stone-800 px-3 py-2 text-left hover:bg-stone-800/60"
              >
                <span className="flex items-baseline justify-between gap-2">
                  <span className="truncate text-xs font-medium text-stone-100">{t.name}</span>
                  {t.id === last && <span className="shrink-0 text-[10px] text-amber-200">last opened</span>}
                </span>
                <span className="mt-0.5 block text-[10px] tabular-nums text-stone-400">
                  day {t.day + 1} · {t.population} people · seed {t.seed} · {t.running ? "running" : "paused"}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </aside>
  );
}
