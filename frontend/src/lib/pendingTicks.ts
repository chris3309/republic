import type { LiveState } from "./useSimulation";
import type { CitizenIdentity, Location, Metrics, ServerMessage, SimEvent, Tile } from "./types";

/**
 * Ticks can arrive 32 times a second. Drawing each one keeps the browser busy
 * for nothing, so the ticks since the last render are merged into one update.
 */

export type TickUpdate = Extract<ServerMessage, { type: "tick" }>;

export interface PendingTicks {
  /** Everything that a later tick simply replaces. */
  latest: TickUpdate;
  count: number;
  /** Newest first. */
  events: SimEvent[];
  history: Metrics[];
  identities: CitizenIdentity[];
  map: { rows: string[]; locations: Location[] } | null;
  /** Where people were at the end of each tick but the last. */
  trails: Map<string, Tile[]>;
}

const MAX_EVENTS = 600;
const MAX_HISTORY = 24 * 90;
const MAX_TRAIL = 32;
const MIN_IMPORTANCE = 0.2;

export function addTick(pending: PendingTicks | null, tick: TickUpdate): PendingTicks {
  const events = tick.events.filter((e) => e.importance >= MIN_IMPORTANCE).reverse();
  const map = tick.rows && tick.locations ? { rows: tick.rows, locations: tick.locations } : null;
  if (!pending) {
    return {
      latest: tick,
      count: 1,
      events,
      history: [tick.metrics],
      identities: tick.identities,
      map,
      trails: new Map(),
    };
  }
  const trails = pending.trails;
  for (const c of pending.latest.citizens) {
    const trail = trails.get(c.id) ?? [];
    if (trail.length < MAX_TRAIL) trails.set(c.id, [...trail, [c.x, c.y]]);
  }
  const repeated = pending.history.at(-1)?.tick === tick.metrics.tick;
  return {
    latest: tick,
    count: pending.count + 1,
    events: [...events, ...pending.events].slice(0, MAX_EVENTS),
    // Metrics are worked out once an hour and sent again with every tick in between.
    history: repeated ? pending.history : [...pending.history, tick.metrics],
    identities: [...pending.identities, ...tick.identities],
    map: map ?? pending.map,
    trails,
  };
}

/** Anything that did not change keeps its identity, so memoised parts of the page skip the render. */
export function applyTicks(s: LiveState, pending: PendingTicks): LiveState {
  const { latest, map } = pending;
  const newest = s.history.at(-1)?.tick ?? -1;
  const history = pending.history.filter((m) => m.tick !== undefined && m.tick > newest);
  let identities = s.identities;
  if (pending.identities.length) {
    identities = new Map(s.identities);
    for (const i of pending.identities) identities.set(i.id, i);
  }
  return {
    ...s,
    summary: latest.simulation,
    citizens: latest.citizens,
    businesses: latest.businesses,
    properties: latest.properties ?? [],
    metrics: latest.metrics,
    rows: map ? map.rows : s.rows,
    locations: map ? map.locations : s.locations,
    mapVersion: map ? s.mapVersion + 1 : s.mapVersion,
    identities,
    history: history.length ? [...s.history, ...history].slice(-MAX_HISTORY) : s.history,
    events: pending.events.length ? [...pending.events, ...s.events].slice(0, MAX_EVENTS) : s.events,
    trails: pending.trails,
    ticksInUpdate: pending.count,
    tickArrivedAt: performance.now(),
  };
}

/** Put the history fetched from the server under whatever has arrived live since. */
export function withHistory(s: LiveState, history: Metrics[], events: SimEvent[]): LiveState {
  const lastTick = history.at(-1)?.tick ?? -1;
  const lastSeq = events[0]?.seq ?? -1;
  return {
    ...s,
    history: [...history, ...s.history.filter((m) => (m.tick ?? -1) > lastTick)].slice(-MAX_HISTORY),
    events: [...s.events.filter((e) => e.seq > lastSeq), ...events].slice(0, MAX_EVENTS),
  };
}
