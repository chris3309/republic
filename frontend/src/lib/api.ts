import type {
  Government,
  Metrics,
  ChosenFounder,
  DrawnFounder,
  ExperimentPreset,
  ExperimentSummary,
  ExperimentView,
  NewTownDefaults,
  SimEvent,
  SimulationSummary,
  SnapshotInfo,
  StorySummary,
  WorldView,
} from "./types";

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export function wsUrl(simId: string): string {
  const base = API_URL.replace(/^http/, "ws");
  return `${base}/ws/simulations/${simId}`;
}

/** The server refused. `reason` is what it said about it, if it did in words. */
export class ApiError extends Error {
  constructor(
    message: string,
    readonly reason: string | null,
  ) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    cache: "no-store",
  });
  if (!res.ok) {
    const why = await reason(res);
    const message = `${init?.method ?? "GET"} ${path} failed: ${res.status}`;
    throw new ApiError(why ? `${message} (${why})` : message, why);
  }
  return (await res.json()) as T;
}

/** What the server says went wrong, if it says so in words. */
async function reason(res: Response): Promise<string | null> {
  try {
    const { detail } = (await res.json()) as { detail?: unknown };
    if (typeof detail === "string") return detail;
    // Input that did not pass the checks comes back as a list of what is wrong with it.
    if (!Array.isArray(detail)) return null;
    const problems = (detail as { msg?: unknown }[]).map((d) => d.msg).filter((m) => typeof m === "string");
    return problems.map((m) => m.replace(/^Value error, /, "")).join("; ") || null;
  } catch {
    return null;
  }
}

/** Mirrors `CreateSimulation` in the API; what is left out keeps its default. */
export interface NewTown {
  name: string;
  seed: number;
  population: number;
  speed: number;
  /** Share (0..1) of the founders whose decisions a model makes. */
  model_share: number;
  /** Whether every tick waits for all of the model's answers. */
  minds_wait: boolean;
  /** Whether people can steal. */
  theft: boolean;
  /** Whether two people of the same sex can become partners. */
  same_sex_partners: boolean;
  /** Whether people pass on what they learned, and children learn from their parents. */
  advice?: boolean;
  /** Whether a council may send thieves to jail, or to their death. */
  jail: boolean;
  executions: boolean;
  /** Names and ages for the first founding citizens, in order. */
  founders?: ChosenFounder[];
  government?: Government;
  /** Whether it runs as soon as it exists (otherwise it waits, paused). */
  start?: boolean;
}

/** Mirrors `StartExperiment` in the API. The baseline always runs. */
export interface NewExperiment {
  preset: string;
  arms: string[];
  seeds: number[];
  days: number;
  population: number;
}

export interface EventFilters {
  citizenId?: string;
  types?: string[];
  sinceTick?: number;
  minImportance?: number;
  limit?: number;
}

export function eventQuery(filters: EventFilters): string {
  const q = new URLSearchParams();
  if (filters.citizenId) q.set("citizen_id", filters.citizenId);
  for (const t of filters.types ?? []) q.append("type", t);
  if (filters.sinceTick !== undefined) q.set("since_tick", String(filters.sinceTick));
  if (filters.minImportance !== undefined) q.set("min_importance", String(filters.minImportance));
  q.set("limit", String(filters.limit ?? 200));
  return q.toString();
}

export const api = {
  newTownDefaults: () => request<NewTownDefaults>("/api/new-town"),
  /** Who would found a town of this size with this seed, in order. */
  drawnFounders: (seed: string, population: number, signal: AbortSignal) =>
    request<DrawnFounder[]>(`/api/new-town/founders?seed=${seed}&population=${population}`, { signal }),
  simulations: () => request<SimulationSummary[]>("/api/simulations"),
  world: (id: string) => request<WorldView>(`/api/simulations/${id}/world`),
  /** What a panel shows, by its path below the simulation. Use it through `viewCache.ts`. */
  view: <T>(id: string, path: string, signal: AbortSignal) =>
    request<T>(`/api/simulations/${id}/${path}`, { signal }),
  metrics: (id: string, limit = 720) => request<Metrics[]>(`/api/simulations/${id}/metrics?limit=${limit}`),
  events: (id: string, filters: EventFilters) =>
    request<SimEvent[]>(`/api/simulations/${id}/events?${eventQuery(filters)}`),
  control: (id: string, action: "pause" | "resume" | "step" | "speed", extra?: { speed?: number; steps?: number }) =>
    request<SimulationSummary>(`/api/simulations/${id}/control`, {
      method: "POST",
      body: JSON.stringify({ action, ...extra }),
    }),
  snapshots: (id: string) => request<SnapshotInfo[]>(`/api/simulations/${id}/snapshots`),
  saveSnapshot: (id: string, label: string) =>
    request<SnapshotInfo>(`/api/simulations/${id}/snapshots`, {
      method: "POST",
      body: JSON.stringify({ label }),
    }),
  restore: (id: string, snapshotId: number) =>
    request<SimulationSummary>(`/api/simulations/${id}/restore`, {
      method: "POST",
      body: JSON.stringify({ snapshot_id: snapshotId }),
    }),
  /** Have someone's life summed up. Takes as long as the model needs. */
  writeBiography: (id: string, citizenId: string) =>
    request<StorySummary>(`/api/simulations/${id}/citizens/${citizenId}/story/summary`, { method: "POST" }),
  create: (body: NewTown) =>
    request<SimulationSummary>("/api/simulations", { method: "POST", body: JSON.stringify(body) }),
  experimentPresets: () => request<ExperimentPreset[]>("/api/experiments/presets"),
  experiments: () => request<ExperimentSummary[]>("/api/experiments"),
  experiment: (id: string) => request<ExperimentView>(`/api/experiments/${encodeURIComponent(id)}`),
  startExperiment: (body: NewExperiment) =>
    request<ExperimentSummary>("/api/experiments", { method: "POST", body: JSON.stringify(body) }),
  /** End a running experiment. Seeds finished in every version are kept. */
  stopExperiment: (id: string) =>
    request<ExperimentSummary>(`/api/experiments/${encodeURIComponent(id)}/stop`, { method: "POST" }),
};
