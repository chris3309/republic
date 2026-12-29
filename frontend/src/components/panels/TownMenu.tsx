"use client";

import { ChevronDown, Plus } from "lucide-react";
import { type FormEvent, type ReactNode, useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import type { SimulationSummary } from "@/lib/types";
import type { Towns } from "@/lib/useTowns";

/** The town being looked at, the others on the server, and a form for a new one. */
export function TownMenu({ summary, towns }: { summary: SimulationSummary | null; towns: Towns }) {
  const [open, setOpen] = useState<"no" | "list" | "form">("no");
  const menu = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (open === "no") return;
    const close = (e: MouseEvent | KeyboardEvent) => {
      const outside = e instanceof MouseEvent && !menu.current?.contains(e.target as Node);
      if (outside || (e instanceof KeyboardEvent && e.key === "Escape")) setOpen("no");
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", close);
    };
  }, [open]);

  const toggle = () => {
    if (open === "no") void towns.refresh();
    setOpen(open === "no" ? "list" : "no");
  };

  return (
    <div ref={menu} className="relative">
      <button
        onClick={toggle}
        aria-expanded={open !== "no"}
        className="flex items-baseline gap-2 rounded px-1 py-0.5 hover:bg-stone-900"
        title="Switch towns or create one"
      >
        <span className="max-w-48 truncate text-sm font-semibold tracking-wide text-stone-100">
          {summary?.name ?? "Republic"}
        </span>
        <span className="text-[10px] text-stone-500">seed {summary?.seed ?? "–"}</span>
        <ChevronDown className="h-3 w-3 self-center text-stone-400" />
      </button>
      {open !== "no" && (
        <div className="absolute top-9 left-0 z-20 w-80 rounded-lg border border-stone-700 bg-stone-900 p-3 shadow-xl">
          {open === "list" ? (
            <TownList towns={towns} onDone={() => setOpen("no")} onNew={() => setOpen("form")} />
          ) : (
            <NewTownForm summary={summary} towns={towns} onCancel={() => setOpen("list")} />
          )}
        </div>
      )}
    </div>
  );
}

function TownList({ towns, onDone, onNew }: { towns: Towns; onDone: () => void; onNew: () => void }) {
  return (
    <>
      <ul className="mb-3 max-h-72 space-y-0.5 overflow-y-auto">
        {towns.towns.map((t) => (
          <li key={t.id}>
            <button
              onClick={() => {
                onDone();
                towns.choose(t.id);
              }}
              aria-current={t.id === towns.simId}
              className={`flex w-full items-baseline justify-between gap-3 rounded px-2 py-1.5 text-left text-xs ${
                t.id === towns.simId ? "bg-amber-200/15 text-amber-100" : "text-stone-200 hover:bg-stone-800"
              }`}
            >
              <span className="truncate">{t.name}</span>
              <span className="shrink-0 text-[10px] tabular-nums text-stone-400">
                seed {t.seed} · day {t.day + 1} · {t.running ? "running" : "paused"}
              </span>
            </button>
          </li>
        ))}
      </ul>
      <Button onClick={onNew}>
        <Plus className="h-3.5 w-3.5" /> New town
      </Button>
    </>
  );
}

const INPUT =
  "mt-1 w-full rounded-md border border-stone-700 bg-stone-950 px-2 py-1 text-xs text-stone-100 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-amber-200/60";

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="block text-[11px] text-stone-300">
      {label}
      {children}
    </label>
  );
}

function NewTownForm({
  summary,
  towns,
  onCancel,
}: {
  summary: SimulationSummary | null;
  towns: Towns;
  onCancel: () => void;
}) {
  const [name, setName] = useState("Republic");
  // Kept as text, so that a field can be empty while someone types.
  const [seed, setSeed] = useState("42");
  const [population, setPopulation] = useState("20");
  const [percent, setPercent] = useState(0);
  const [waits, setWaits] = useState(false);
  const [pause, setPause] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const minds = Math.round((percent / 100) * (Number(population) || 0));

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await towns.create(
        {
          name: name.trim() || "Republic",
          seed: Number(seed),
          population: Number(population),
          speed: summary?.speed ?? 2,
          model_share: percent / 100,
          minds_wait: percent > 0 && waits,
        },
        pause && summary?.running ? summary.id : null,
      );
      // The new town is shown now, and this menu is gone with the old one.
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setBusy(false);
    }
  };

  return (
    <form onSubmit={(e) => void submit(e)} className="space-y-3">
      <div className="text-[11px] font-semibold tracking-wider text-stone-400 uppercase">New town</div>
      <Field label="Name">
        <input className={INPUT} value={name} maxLength={60} onChange={(e) => setName(e.target.value)} />
      </Field>
      <div className="grid grid-cols-2 gap-3">
        <Field label="Citizens">
          <input
            className={INPUT}
            type="number"
            required
            min={2}
            max={500}
            value={population}
            onChange={(e) => setPopulation(e.target.value)}
          />
        </Field>
        <Field label="Seed">
          <input
            className={INPUT}
            type="number"
            required
            min={0}
            step={1}
            value={seed}
            onChange={(e) => setSeed(e.target.value)}
          />
        </Field>
      </div>
      <Field label={`Model minds: ${percent}% (${minds} of the founders)`}>
        <input
          className="mt-1 w-full accent-amber-200"
          type="range"
          min={0}
          max={100}
          step={5}
          value={percent}
          onChange={(e) => setPercent(Number(e.target.value))}
        />
      </Field>
      {percent > 0 && (
        <>
          <label className="flex items-start gap-2 text-[11px] text-stone-300">
            <input type="checkbox" className="mt-0.5" checked={waits} onChange={(e) => setWaits(e.target.checked)} />
            Wait for every answer
          </label>
          <p className="text-[10px] leading-relaxed text-stone-400">
            {waits
              ? "Each tick stops until the model has answered everything, spoken lines included. Slow with a model on your own computer."
              : "The town slows down just enough for the model to decide in time. If the model is slow, people speak by the rules."}{" "}
            The server settings choose the model; without them the free mock answers.
          </p>
        </>
      )}
      {summary?.running && (
        <label className="flex items-start gap-2 text-[11px] text-stone-300">
          <input type="checkbox" className="mt-0.5" checked={pause} onChange={(e) => setPause(e.target.checked)} />
          Pause {summary.name} meanwhile
        </label>
      )}
      {error && (
        <p role="alert" className="text-[11px] text-rose-300">
          Could not create the town. {error}
        </p>
      )}
      <div className="flex gap-2">
        <Button type="submit" variant="default" disabled={busy}>
          {busy ? "Creating..." : "Create town"}
        </Button>
        <Button onClick={onCancel} type="button" disabled={busy}>
          Back
        </Button>
      </div>
    </form>
  );
}
