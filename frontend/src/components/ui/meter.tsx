import { cn } from "@/lib/utils";

/** A labelled 0..100 bar. `invert` colours high values as bad (hunger, social). */
export function Meter({ label, value, invert = false }: { label: string; value: number; invert?: boolean }) {
  const v = Math.max(0, Math.min(100, value));
  const good = invert ? 100 - v : v;
  const colour = good > 60 ? "bg-emerald-400/80" : good > 30 ? "bg-amber-300/80" : "bg-rose-400/80";
  return (
    <div className="flex items-center gap-2 text-[11px]">
      <span className="w-16 shrink-0 text-stone-400">{label}</span>
      <div className="h-1.5 flex-1 overflow-hidden rounded bg-stone-800">
        <div className={cn("h-full rounded", colour)} style={{ width: `${v}%` }} />
      </div>
      <span className="w-8 text-right tabular-nums text-stone-300">{Math.round(v)}</span>
    </div>
  );
}

/** A 0..1 trait bar. */
export function Trait({ label, value }: { label: string; value: number }) {
  return (
    <div className="flex items-center gap-2 text-[11px]">
      <span className="w-28 shrink-0 truncate text-stone-400">{label}</span>
      <div className="relative h-1.5 flex-1 rounded bg-stone-800">
        <div className="absolute top-0 h-full rounded bg-sky-300/70" style={{ width: `${value * 100}%` }} />
        <div className="absolute top-[-2px] h-2.5 w-px bg-stone-600" style={{ left: "50%" }} />
      </div>
      <span className="w-8 text-right tabular-nums text-stone-300">{value.toFixed(2)}</span>
    </div>
  );
}
