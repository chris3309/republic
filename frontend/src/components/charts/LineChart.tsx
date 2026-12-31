// Small dependency-free SVG line chart for metrics series.

interface Series {
  label: string;
  colour: string;
  values: number[];
}

export function LineChart({
  series,
  xs,
  height = 90,
  format = (v: number) => v.toFixed(0),
  min,
  dots = false,
}: {
  series: Series[];
  xs: number[];
  height?: number;
  format?: (v: number) => string;
  min?: number;
  /** Mark every point, with its value on hover. For series of a few points. */
  dots?: boolean;
}) {
  const width = 320;
  const pad = { l: 34, r: 6, t: 6, b: 14 };
  const all = series.flatMap((s) => s.values).filter((v) => Number.isFinite(v));
  if (all.length < 2 || xs.length < 2) {
    return <div className="flex h-[90px] items-center justify-center text-[11px] text-stone-500">Collecting data...</div>;
  }
  let lo = min ?? Math.min(...all);
  let hi = Math.max(...all);
  if (hi === lo) {
    hi += 1;
    lo = min ?? lo - 1;
  }
  const x0 = xs[0] as number;
  const x1 = xs[xs.length - 1] as number;
  const sx = (x: number) => pad.l + ((x - x0) / Math.max(1e-9, x1 - x0)) * (width - pad.l - pad.r);
  const sy = (v: number) => pad.t + (1 - (v - lo) / (hi - lo)) * (height - pad.t - pad.b);
  return (
    <div>
      <svg viewBox={`0 0 ${width} ${height}`} className="w-full" role="img">
        {[0, 0.5, 1].map((f) => {
          const v = lo + (hi - lo) * f;
          return (
            <g key={f}>
              <line x1={pad.l} x2={width - pad.r} y1={sy(v)} y2={sy(v)} stroke="#2a2724" strokeWidth={1} />
              <text x={pad.l - 4} y={sy(v) + 3} textAnchor="end" fontSize={8} fill="#8a8378">
                {format(v)}
              </text>
            </g>
          );
        })}
        <text x={pad.l} y={height - 2} fontSize={8} fill="#8a8378">
          day {x0.toFixed(1)}
        </text>
        <text x={width - pad.r} y={height - 2} textAnchor="end" fontSize={8} fill="#8a8378">
          day {x1.toFixed(1)}
        </text>
        {series.map((s) => (
          <polyline
            key={s.label}
            fill="none"
            stroke={s.colour}
            strokeWidth={1.4}
            points={s.values.map((v, i) => `${sx(xs[i] ?? 0)},${sy(v)}`).join(" ")}
          />
        ))}
        {dots &&
          series.map((s) =>
            s.values.map((v, i) => (
              <g key={`${s.label}:${i}`}>
                <circle cx={sx(xs[i] ?? 0)} cy={sy(v)} r={2} fill={s.colour} />
                <circle cx={sx(xs[i] ?? 0)} cy={sy(v)} r={7} fill="transparent">
                  <title>{`${s.label}, day ${xs[i]}: ${format(v)}`}</title>
                </circle>
              </g>
            )),
          )}
      </svg>
      <div className="mt-0.5 flex flex-wrap gap-x-3 gap-y-0.5">
        {series.map((s) => (
          <span key={s.label} className="flex items-center gap-1 text-[10px] text-stone-400">
            <span className="inline-block h-1.5 w-2.5 rounded-sm" style={{ background: s.colour }} />
            {s.label} <span className="tabular-nums text-stone-300">{format(s.values.at(-1) ?? 0)}</span>
          </span>
        ))}
      </div>
    </div>
  );
}

export function Histogram({ values, bins = 10, label }: { values: number[]; bins?: number; label: string }) {
  if (!values.length) return null;
  const max = Math.max(...values, 1);
  const counts = new Array<number>(bins).fill(0);
  for (const v of values) {
    const i = Math.min(bins - 1, Math.floor((v / max) * bins));
    counts[i] = (counts[i] ?? 0) + 1;
  }
  const top = Math.max(...counts, 1);
  return (
    <div>
      <div className="flex h-16 items-end gap-0.5">
        {counts.map((c, i) => (
          <div key={i} className="flex-1 rounded-t-sm bg-amber-200/60" style={{ height: `${(c / top) * 100}%` }} title={`${c}`} />
        ))}
      </div>
      <div className="mt-1 flex justify-between text-[10px] text-stone-500">
        <span>0</span>
        <span>{label}</span>
        <span>{Math.round(max).toLocaleString()}</span>
      </div>
    </div>
  );
}
