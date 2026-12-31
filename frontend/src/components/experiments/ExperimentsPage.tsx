"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { type FormEvent, useEffect, useState } from "react";
import { INPUT, Section, Setting } from "@/components/start/StartPage";
import { Button } from "@/components/ui/button";
import { API_URL, ApiError, api } from "@/lib/api";
import { experimentPath, MAX_SEEDS, parseSeeds } from "@/lib/experiments";
import type { ExperimentPreset, ExperimentSummary } from "@/lib/types";
import { cn, humanize } from "@/lib/utils";

const REFRESH_MS = 3000;

export function ExperimentsPage() {
  const [presets, setPresets] = useState<ExperimentPreset[] | null>(null);
  const [experiments, setExperiments] = useState<ExperimentSummary[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | null = null;
    let known: ExperimentPreset[] | null = null;
    const load = async () => {
      let again = true;
      try {
        known ??= await api.experimentPresets();
        const found = await api.experiments();
        if (cancelled) return;
        setPresets(known);
        setExperiments(found);
        setError(null);
        // Only a running experiment changes by itself.
        again = found.some((e) => e.state === "running");
      } catch (e) {
        if (cancelled) return;
        setError(String(e));
      }
      if (again) timer = setTimeout(load, REFRESH_MS);
    };
    void load();
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, []);

  return (
    <div className="mx-auto max-w-5xl px-6 py-10">
      <header className="mb-8 max-w-3xl">
        <Link href="/" className="text-xs text-stone-400 hover:text-stone-200">
          ← Republic
        </Link>
        <h1 className="mt-2 text-2xl font-semibold tracking-wide text-stone-100">Experiments</h1>
        <p className="mt-3 text-sm leading-relaxed text-stone-300">
          An experiment runs the same town several times: once as it is, and once for each change to its rules. It does
          so for several seeds, then compares how the towns ended up. All of them use the free mock model.
        </p>
      </header>
      {!presets ? (
        <p className="text-sm text-stone-400">
          {error ? `Can't reach the server at ${API_URL} (${error}). Trying again...` : "Connecting to the server..."}
        </p>
      ) : (
        <div className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_18rem]">
          <NewExperimentForm presets={presets} running={experiments.find((e) => e.state === "running")} />
          <ExperimentList experiments={experiments} />
        </div>
      )}
    </div>
  );
}

function NewExperimentForm({ presets, running }: { presets: ExperimentPreset[]; running?: ExperimentSummary }) {
  const [name, setName] = useState(presets[0]?.name ?? "");
  const preset = presets.find((p) => p.name === name);
  return (
    <div className="space-y-4">
      <Section title="The question">
        <Setting label="Experiment" help={preset?.description}>
          <select className={INPUT} value={name} onChange={(e) => setName(e.target.value)}>
            {presets.map((p) => (
              <option key={p.name} value={p.name}>
                {p.title}
              </option>
            ))}
          </select>
        </Setting>
        {preset && <p className="text-xs leading-relaxed text-stone-200">{preset.question}</p>}
      </Section>
      {/* The key fills in the settings of the experiment that was picked. */}
      {preset && <Settings key={preset.name} preset={preset} running={running} />}
    </div>
  );
}

function Settings({ preset, running }: { preset: ExperimentPreset; running?: ExperimentSummary }) {
  const router = useRouter();
  const [baseline, ...variants] = preset.arms;
  const [chosen, setChosen] = useState<string[]>(variants.map((a) => a.name));
  // Kept as text, so that a field can be empty while someone types.
  const [seeds, setSeeds] = useState(preset.seeds.join(", "));
  const [days, setDays] = useState(String(preset.days));
  const [population, setPopulation] = useState(String(preset.population));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const parsed = parseSeeds(seeds);
  const minDays = Math.max(1, ...variants.filter((a) => chosen.includes(a.name)).map((a) => a.min_days));
  const towns = (parsed?.length ?? 0) * (chosen.length + 1);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!parsed) return;
    setBusy(true);
    setError(null);
    try {
      const made = await api.startExperiment({
        preset: preset.name,
        arms: chosen,
        seeds: parsed,
        days: Number(days),
        population: Number(population),
      });
      router.push(experimentPath(made.id));
    } catch (err) {
      const said = err instanceof ApiError ? err.reason : null;
      setError(said ?? (err instanceof Error ? err.message : String(err)));
      setBusy(false);
    }
  };

  return (
    <form onSubmit={(e) => void submit(e)} className="space-y-4" aria-label="Set up an experiment">
      <Section title="Rules to compare">
        <fieldset className="space-y-2">
          <legend className="sr-only">Versions of the town</legend>
          {baseline && (
            <div className="rounded-md border border-stone-800 px-3 py-2 pl-9">
              <span className="block text-xs font-medium text-stone-100">
                {humanize(baseline.name)} <span className="font-normal text-stone-400">· always runs</span>
              </span>
              <span className="mt-0.5 block text-[11px] leading-relaxed text-stone-400">{baseline.description}</span>
            </div>
          )}
          {variants.map((a) => {
            const on = chosen.includes(a.name);
            return (
              <label
                key={a.name}
                className={cn(
                  "flex cursor-pointer gap-3 rounded-md border px-3 py-2",
                  on ? "border-amber-200/40 bg-amber-200/10" : "border-stone-800 hover:bg-stone-800/50",
                )}
              >
                <input
                  type="checkbox"
                  className="mt-0.5 self-start accent-amber-200"
                  checked={on}
                  onChange={() => setChosen(on ? chosen.filter((n) => n !== a.name) : [...chosen, a.name])}
                />
                <span>
                  <span className="block text-xs font-medium text-stone-100">{humanize(a.name)}</span>
                  <span className="mt-0.5 block text-[11px] leading-relaxed text-stone-400">{a.description}</span>
                </span>
              </label>
            );
          })}
        </fieldset>
      </Section>

      <Section title="The towns">
        <Setting
          label="Seeds"
          help={
            parsed ? (
              "Each seed is a different town, run once under every set of rules. Three or more are needed to tell a difference from chance. Write them as 1, 2, 7 or 1-5."
            ) : (
              <span className="text-rose-300">
                Write up to {MAX_SEEDS} whole numbers, such as 1, 2, 7 or 1-5.
              </span>
            )
          }
        >
          <input className={INPUT} value={seeds} aria-invalid={!parsed} onChange={(e) => setSeeds(e.target.value)} />
        </Setting>
        <div className="grid gap-4 sm:grid-cols-2">
          <Setting
            label="Days"
            help={
              minDays > 1
                ? `Simulated days. At least ${minDays}, so that every change gets to happen.`
                : "Simulated days each town runs for."
            }
          >
            <input
              className={INPUT}
              type="number"
              required
              min={minDays}
              max={365}
              value={days}
              onChange={(e) => setDays(e.target.value)}
            />
          </Setting>
          <Setting label="Citizens" help="How many people found each town.">
            <input
              className={INPUT}
              type="number"
              required
              min={2}
              max={500}
              value={population}
              onChange={(e) => setPopulation(e.target.value)}
            />
          </Setting>
        </div>
      </Section>

      {error && (
        <p role="alert" className="text-xs text-rose-300">
          Could not start the experiment. {error}
        </p>
      )}
      <div className="flex items-center gap-3">
        <Button type="submit" variant="default" size="md" disabled={busy || !parsed || running !== undefined}>
          {busy ? "Starting..." : "Start the experiment"}
        </Button>
        <p className="text-[11px] text-stone-400">
          {running ? (
            <>
              One at a time:{" "}
              <Link href={experimentPath(running.id)} className="text-amber-200 underline underline-offset-2">
                {running.title}
              </Link>{" "}
              is running.
            </>
          ) : (
            towns > 0 && `${towns} towns to run. One of 40 citizens over 60 days takes a minute or two.`
          )}
        </p>
      </div>
    </form>
  );
}

function ExperimentList({ experiments }: { experiments: ExperimentSummary[] }) {
  return (
    <aside>
      <h2 className="mb-2 text-[11px] font-semibold tracking-wider text-stone-400 uppercase">Your experiments</h2>
      {experiments.length === 0 ? (
        <p className="text-xs leading-relaxed text-stone-500">
          None yet. Results are kept, also those of experiments run on the command line.
        </p>
      ) : (
        <ul className="space-y-1">
          {experiments.map((e) => (
            <li key={e.id}>
              <Link
                href={experimentPath(e.id)}
                className="block rounded-md border border-stone-800 px-3 py-2 hover:bg-stone-800/60"
              >
                <span className="flex items-baseline justify-between gap-2">
                  <span className="truncate text-xs font-medium text-stone-100">{e.title}</span>
                  {e.state !== "finished" && (
                    <span className="shrink-0 text-[10px] text-amber-200">
                      {e.state === "running" ? `${e.runs_done} of ${e.runs_total}` : e.state}
                    </span>
                  )}
                </span>
                <span className="mt-0.5 block text-[10px] tabular-nums text-stone-400">
                  {e.arms.length} versions · {e.seeds.length} {e.seeds.length === 1 ? "seed" : "seeds"} · {e.days} days
                  {e.finished_at && ` · ${new Date(e.finished_at).toLocaleDateString("en-GB", { day: "numeric", month: "short" })}`}
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </aside>
  );
}
