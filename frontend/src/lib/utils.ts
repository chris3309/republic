import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";
import type { Sex, SimulationSummary } from "./types";

export function cn(...inputs: ClassValue[]): string {
  return twMerge(clsx(inputs));
}

export function credits(n: number | undefined): string {
  if (n === undefined || Number.isNaN(n)) return "–";
  return `${Math.round(n).toLocaleString("en-US")} cr`;
}

export function pct(n: number | undefined): string {
  if (n === undefined || Number.isNaN(n)) return "–";
  return `${Math.round(n * 100)}%`;
}

export function simTime(iso: string | undefined): string {
  if (!iso) return "–";
  const d = new Date(iso);
  return d.toLocaleString("en-GB", {
    weekday: "short",
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function clock(iso: string | undefined): string {
  if (!iso) return "–";
  return new Date(iso).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
}

/** The simulated time of day at a tick, worked out from the current one. */
export function clockAt(now: SimulationSummary, tick: number): string {
  const ms = Date.parse(now.time) - (now.tick - tick) * now.tick_minutes * 60_000;
  return new Date(ms).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
}

export function humanize(s: string): string {
  return s.replace(/_/g, " ");
}

/** "woman" or "man", or "girl" or "boy" before they come of age. */
export function sexWord(sex: Sex, lifeStage: string): string {
  const adult = lifeStage === "adult";
  if (sex === "female") return adult ? "woman" : "girl";
  return adult ? "man" : "boy";
}
