"use client";

import { type KeyboardEvent, type PointerEvent, useState } from "react";
import type { DayBalance } from "@/lib/types";
import { credits } from "@/lib/utils";

const W = 380;
const H = 140;
const PAD = { l: 38, r: 10, t: 10, b: 18 };
const LINE = "#c08a2e";
const SURFACE = "#161412";

/** 1, 2 or 5 times a power of ten: the step between two round grid lines. */
function roundStep(max: number): number {
  const rough = Math.max(1, max / 3);
  const power = 10 ** Math.floor(Math.log10(rough));
  return power * ([1, 2, 5, 10].find((n) => n * power >= rough) ?? 10);
}

/** What someone had at the end of each day. Point at a day, or use the arrow keys, to read it. */
export function SavingsChart({ days }: { days: DayBalance[] }) {
  const [at, setAt] = useState<number | null>(null);
  const first = days[0];
  const last = days.at(-1);
  if (!first || !last || days.length < 2) {
    return <p className="py-2 text-[11px] text-stone-500">Too early to show how it changed.</p>;
  }
  const step = roundStep(Math.max(...days.map((d) => d.balance)));
  const top = Math.max(step, Math.ceil(Math.max(...days.map((d) => d.balance)) / step) * step);
  const grid = Array.from({ length: Math.round(top / step) + 1 }, (_, i) => i * step);
  const label = (v: number) => (top >= 10_000 && v > 0 ? `${v / 1000}K` : v.toLocaleString("en-US"));
  const x = (day: number) => PAD.l + ((day - first.day) / (last.day - first.day)) * (W - PAD.l - PAD.r);
  const y = (v: number) => PAD.t + (1 - v / top) * (H - PAD.t - PAD.b);
  const line = days.map((d) => `${x(d.day)},${y(d.balance)}`).join(" ");
  const shown = at === null ? null : days[at];

  const point = (e: PointerEvent<SVGSVGElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    const px = ((e.clientX - box.left) / box.width) * W;
    let nearest = 0;
    days.forEach((d, i) => {
      if (Math.abs(x(d.day) - px) < Math.abs(x(days[nearest]?.day ?? 0) - px)) nearest = i;
    });
    setAt(nearest);
  };
  const keys = (e: KeyboardEvent) => {
    const move = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (!move) return;
    e.preventDefault();
    setAt((i) => Math.min(days.length - 1, Math.max(0, (i ?? days.length - 1) + move)));
  };

  return (
    <div className="relative">
      <svg
        viewBox={`0 0 ${W} ${H}`}
        className="w-full touch-pan-y rounded focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-amber-200/60"
        role="img"
        aria-label={`Savings from day ${first.day}, ${credits(first.balance)}, to day ${last.day}, ${credits(last.balance)}`}
        tabIndex={0}
        onPointerMove={point}
        onPointerLeave={() => setAt(null)}
        onFocus={() => setAt((i) => i ?? days.length - 1)}
        onBlur={() => setAt(null)}
        onKeyDown={keys}
      >
        {grid.map((v) => (
          <g key={v}>
            <line x1={PAD.l} x2={W - PAD.r} y1={y(v)} y2={y(v)} stroke="#2a2724" strokeWidth={1} />
            <text x={PAD.l - 5} y={y(v) + 3} textAnchor="end" fontSize={9} fill="#a19a8e">
              {label(v)}
            </text>
          </g>
        ))}
        <text x={PAD.l} y={H - 4} fontSize={9} fill="#a19a8e">
          day {first.day}
        </text>
        <text x={W - PAD.r} y={H - 4} textAnchor="end" fontSize={9} fill="#a19a8e">
          day {last.day}
        </text>
        <polygon points={`${x(first.day)},${y(0)} ${line} ${x(last.day)},${y(0)}`} fill={LINE} opacity={0.1} />
        <polyline points={line} fill="none" stroke={LINE} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
        {shown && (
          <line x1={x(shown.day)} x2={x(shown.day)} y1={PAD.t} y2={y(0)} stroke="#6b645a" strokeWidth={1} />
        )}
        <circle
          cx={x((shown ?? last).day)}
          cy={y((shown ?? last).balance)}
          r={4}
          fill={LINE}
          stroke={SURFACE}
          strokeWidth={2}
        />
      </svg>
      {shown && (
        <div
          role="status"
          className="pointer-events-none absolute top-0 rounded border border-stone-700 bg-stone-950 px-2 py-1 text-[11px] whitespace-nowrap"
          style={
            x(shown.day) < W / 2
              ? { left: `${(x(shown.day) / W) * 100 + 2}%` }
              : { right: `${100 - (x(shown.day) / W) * 100 + 2}%` }
          }
        >
          <span className="font-semibold tabular-nums text-stone-100">{credits(shown.balance)}</span>{" "}
          <span className="text-stone-400">day {shown.day}</span>
        </div>
      )}
    </div>
  );
}
