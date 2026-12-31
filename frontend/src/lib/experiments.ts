/** Where one experiment is shown. */
export function experimentPath(id: string): string {
  return `/experiments/${encodeURIComponent(id)}`;
}

/** The most seeds the server takes. */
export const MAX_SEEDS = 20;

/** Seeds as people write them: "1, 2, 7" or "1-5". null if it can't be read as that. */
export function parseSeeds(text: string): number[] | null {
  const seeds = new Set<number>();
  for (const part of text.split(/[\s,]+/).filter(Boolean)) {
    const found = /^(\d{1,15})(?:-(\d{1,15}))?$/.exec(part);
    if (!found) return null;
    const from = Number(found[1]);
    const to = Number(found[2] ?? found[1]);
    if (to < from || to - from >= MAX_SEEDS) return null;
    for (let s = from; s <= to; s++) seeds.add(s);
  }
  return seeds.size > 0 && seeds.size <= MAX_SEEDS ? [...seeds] : null;
}

/** A number as the report writes it (`fmt` in experiments/report.py). */
export function figure(x: number): string {
  if (x === 0) return "0";
  const a = Math.abs(x);
  if (a >= 100) return Math.round(x).toLocaleString("en-US");
  return x.toFixed(a >= 10 ? 1 : a >= 1 ? 2 : 3);
}

export function duration(seconds: number): string {
  const s = Math.round(seconds);
  return s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${s % 60} s`;
}
