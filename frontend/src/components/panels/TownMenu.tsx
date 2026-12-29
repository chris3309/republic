"use client";

import { ChevronDown, Plus } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import type { SimulationSummary } from "@/lib/types";
import type { Towns } from "@/lib/useTowns";

/** The town being looked at, the others on the server, and the way to the start page for a new one. */
export function TownMenu({ summary, towns }: { summary: SimulationSummary | null; towns: Towns }) {
  const [open, setOpen] = useState(false);
  const menu = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent | KeyboardEvent) => {
      const outside = e instanceof MouseEvent && !menu.current?.contains(e.target as Node);
      if (outside || (e instanceof KeyboardEvent && e.key === "Escape")) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", close);
    };
  }, [open]);

  const toggle = () => {
    if (!open) void towns.refresh();
    setOpen(!open);
  };

  return (
    <div ref={menu} className="relative">
      <button
        onClick={toggle}
        aria-expanded={open}
        className="flex items-baseline gap-2 rounded px-1 py-0.5 hover:bg-stone-900"
        title="Switch towns or create one"
      >
        <span className="max-w-48 truncate text-sm font-semibold tracking-wide text-stone-100">
          {summary?.name ?? "Republic"}
        </span>
        <span className="text-[10px] text-stone-500">seed {summary?.seed ?? "–"}</span>
        <ChevronDown className="h-3 w-3 self-center text-stone-400" />
      </button>
      {open && (
        <div className="absolute top-9 left-0 z-20 w-80 rounded-lg border border-stone-700 bg-stone-900 p-3 shadow-xl">
          <TownList towns={towns} onDone={() => setOpen(false)} />
        </div>
      )}
    </div>
  );
}

function TownList({ towns, onDone }: { towns: Towns; onDone: () => void }) {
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
      <Link
        href="/"
        onClick={onDone}
        className="inline-flex h-7 items-center gap-1.5 rounded-md border border-stone-700 px-2.5 text-xs font-medium text-stone-200 hover:bg-stone-800 focus-visible:ring-1 focus-visible:ring-amber-200/60 focus-visible:outline-none"
      >
        <Plus className="h-3.5 w-3.5" /> New town
      </Link>
    </>
  );
}
