import type {
  Metrics,
  SimEvent,
  SimulationSummary,
  SnapshotInfo,
  WorldView,
} from "./types";

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export function wsUrl(simId: string): string {
  const base = API_URL.replace(/^http/, "ws");
  return `${base}/ws/simulations/${simId}`;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    cache: "no-store",
  });
  if (!res.ok) {
    throw new Error(`${init?.method ?? "GET"} ${path} failed: ${res.status}`);
  }
  return (await res.json()) as T;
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
  create: (body: { name: string; seed: number; population: number; speed: number }) =>
    request<SimulationSummary>("/api/simulations", { method: "POST", body: JSON.stringify(body) }),
};
