"use client";

import { Pause, Play, Settings, SkipForward, Users } from "lucide-react";
import { useState } from "react";
import { TownMenu } from "@/components/panels/TownMenu";
import { Button } from "@/components/ui/button";
import type { Overlay } from "@/components/town/TownCanvas";
import type { SimulationSummary } from "@/lib/types";
import type { Towns } from "@/lib/useTowns";
import { simTime } from "@/lib/utils";

/** Ticks per real second that the speed buttons offer (the start page too). */
export const SPEEDS = [0.5, 1, 2, 4, 8, 16, 32];

export function TopBar({
  summary,
  connected,
  towns,
  onControl,
  overlay,
  setOverlay,
  showLabels,
  setShowLabels,
}: {
  summary: SimulationSummary | null;
  connected: boolean;
  towns: Towns;
  onControl: (a: "pause" | "resume" | "step" | "speed", extra?: { speed?: number; steps?: number }) => void;
  overlay: Overlay;
  setOverlay: (o: Overlay) => void;
  showLabels: boolean;
  setShowLabels: (v: boolean) => void;
}) {
  const [settingsOpen, setSettingsOpen] = useState(false);
  return (
    <header className="relative flex h-12 shrink-0 items-center gap-4 border-b border-stone-800 bg-stone-950 px-4">
      <TownMenu summary={summary} towns={towns} />
      <div className="h-5 w-px bg-stone-800" />
      <div className="text-xs tabular-nums text-stone-200">
        <span className="text-stone-500">Day {(summary?.day ?? 0) + 1} · </span>
        {simTime(summary?.time)}
      </div>
      <div className="flex items-center gap-1 text-xs text-stone-300">
        <Users className="h-3.5 w-3.5 text-stone-500" />
        <span className="tabular-nums">{summary?.population ?? "–"}</span>
      </div>
      <div className="ml-auto flex items-center gap-1.5">
        {summary?.running && summary.held_back && (
          <span
            className="mr-2 text-[11px] text-amber-200"
            title="Ticks come more slowly than the speed you set, so that the model can answer in time."
          >
            Waiting for the model
          </span>
        )}
        <span
          className={`mr-2 inline-block h-2 w-2 rounded-full ${connected ? "bg-emerald-400" : "bg-rose-500"}`}
          title={connected ? "Live" : "Disconnected"}
        />
        {summary?.running ? (
          <Button onClick={() => onControl("pause")} title="Pause">
            <Pause className="h-3.5 w-3.5" /> Pause
          </Button>
        ) : (
          <Button variant="default" onClick={() => onControl("resume")} disabled={!!summary?.failure} title="Play">
            <Play className="h-3.5 w-3.5" /> Play
          </Button>
        )}
        <Button onClick={() => onControl("step")} disabled={!!summary?.failure} title="Advance one tick">
          <SkipForward className="h-3.5 w-3.5" /> Step
        </Button>
        <div className="ml-2 flex items-center gap-0.5 rounded-md border border-stone-800 p-0.5">
          {SPEEDS.map((s) => (
            <button
              key={s}
              onClick={() => onControl("speed", { speed: s })}
              className={`rounded px-1.5 py-0.5 text-[10px] tabular-nums ${
                summary?.speed === s ? "bg-amber-200/20 text-amber-100" : "text-stone-400 hover:text-stone-200"
              }`}
              title={`${s} ticks per second`}
            >
              {s}×
            </button>
          ))}
        </div>
        <Button variant="ghost" size="icon" onClick={() => setSettingsOpen((o) => !o)} title="Settings">
          <Settings className="h-4 w-4" />
        </Button>
      </div>
      {settingsOpen && (
        <div className="absolute top-12 right-3 z-20 w-64 rounded-lg border border-stone-700 bg-stone-900 p-3 shadow-xl">
          <div className="mb-2 text-[11px] font-semibold tracking-wider text-stone-400 uppercase">View</div>
          <label className="mb-3 flex items-center gap-2 text-xs text-stone-300">
            <input type="checkbox" checked={showLabels} onChange={(e) => setShowLabels(e.target.checked)} />
            Show citizen names
          </label>
          <div className="mb-1 text-[11px] text-stone-400">Overlay</div>
          <div className="flex flex-wrap gap-1">
            {(["none", "hunger", "energy", "social", "wealth"] as Overlay[]).map((o) => (
              <Button key={o} variant={overlay === o ? "active" : "outline"} onClick={() => setOverlay(o)}>
                {o}
              </Button>
            ))}
          </div>
          <p className="mt-3 text-[10px] leading-relaxed text-stone-500">
            One tick is {summary?.tick_minutes ?? 15} simulated minutes. Speed is ticks per real second. Snapshots are
            saved every simulated day.
          </p>
        </div>
      )}
    </header>
  );
}
