"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, wsUrl } from "./api";
import { type PendingTicks, addTick, applyTicks, withHistory } from "./pendingTicks";
import type {
  BusinessView,
  CitizenIdentity,
  CitizenView,
  Location,
  Metrics,
  PropertyView,
  ServerMessage,
  SimEvent,
  SimulationSummary,
  Tile,
  WorldView,
} from "./types";
import { clearViews, noteTick } from "./viewCache";

/** Draw at most four updates a second, however fast the ticks arrive. */
const RENDER_EVERY_MS = 250;

export interface LiveState {
  summary: SimulationSummary | null;
  world: WorldView | null;
  identities: Map<string, CitizenIdentity>;
  citizens: CitizenView[];
  businesses: BusinessView[];
  /** The map as it is now: buildings go up and shops close during a run. */
  rows: string[];
  locations: Location[];
  mapVersion: number;
  properties: PropertyView[];
  metrics: Metrics;
  history: Metrics[];
  events: SimEvent[];
  connected: boolean;
  error: string | null;
  /** When the latest update was drawn, and the ticks it covers (for movement interpolation). */
  tickArrivedAt: number;
  ticksInUpdate: number;
  /** Where people were in between, when an update covers several ticks. */
  trails: Map<string, Tile[]>;
}

const empty: LiveState = {
  summary: null,
  world: null,
  identities: new Map(),
  citizens: [],
  businesses: [],
  rows: [],
  locations: [],
  mapVersion: 0,
  properties: [],
  metrics: {},
  history: [],
  events: [],
  connected: false,
  error: null,
  tickArrivedAt: 0,
  ticksInUpdate: 1,
  trails: new Map(),
};

export function useSimulation() {
  const [simId, setSimId] = useState<string | null>(null);
  const [state, setState] = useState<LiveState>(empty);
  const wsRef = useRef<WebSocket | null>(null);
  const lastTick = useRef<number>(-1);

  // Pick the first simulation the server knows about.
  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      try {
        const sims = await api.simulations();
        if (!cancelled && sims[0]) setSimId(sims[0].id);
        else if (!cancelled) setTimeout(load, 1500);
      } catch (e) {
        if (!cancelled) {
          setState((s) => ({ ...s, error: `Cannot reach the API (${String(e)}). Retrying...` }));
          setTimeout(load, 2000);
        }
      }
    };
    void load();
    return () => {
      cancelled = true;
    };
  }, []);

  const loadHistory = useCallback(async (id: string) => {
    try {
      const [history, events] = await Promise.all([
        api.metrics(id, 24 * 60),
        api.events(id, { minImportance: 0.2, limit: 300 }),
      ]);
      setState((s) => withHistory(s, history, events));
    } catch {
      // The live feed goes on without it; reconnecting asks again.
    }
  }, []);

  useEffect(() => {
    if (!simId) return;
    let closed = false;
    let retry: ReturnType<typeof setTimeout> | null = null;
    // Ticks not drawn yet, and the timer that will draw them.
    let pending: PendingTicks | null = null;
    let render: ReturnType<typeof setTimeout> | null = null;
    let renderedAt = 0;

    const drawNow = () => {
      if (render) clearTimeout(render);
      render = null;
      const ticks = pending;
      pending = null;
      if (!ticks) return;
      renderedAt = performance.now();
      setState((s) => applyTicks(s, ticks));
    };
    const dropPending = () => {
      if (render) clearTimeout(render);
      render = null;
      pending = null;
    };

    const connect = () => {
      const ws = new WebSocket(wsUrl(simId));
      wsRef.current = ws;
      ws.onopen = () => setState((s) => ({ ...s, connected: true, error: null }));
      ws.onclose = () => {
        setState((s) => ({ ...s, connected: false }));
        if (!closed) retry = setTimeout(connect, 1500);
      };
      ws.onerror = () => setState((s) => ({ ...s, error: "Live connection lost. Reconnecting..." }));
      ws.onmessage = (msg: MessageEvent<string>) => {
        const data = JSON.parse(msg.data) as ServerMessage;
        const tick = data.type === "hello" ? data.world.simulation.tick : data.simulation.tick;
        const rewound = tick < lastTick.current;
        if (rewound && data.type !== "hello") {
          // History was rewound (snapshot restore): start over.
          ws.close();
          return;
        }
        if (rewound) clearViews(simId); // they are from a future that never happened
        lastTick.current = tick;
        noteTick(simId, tick);
        if (data.type === "hello") {
          dropPending();
          setState((s) => ({
            ...s,
            summary: data.world.simulation,
            world: data.world,
            identities: new Map(data.world.identities.map((i) => [i.id, i])),
            citizens: data.world.citizens,
            businesses: data.world.businesses,
            rows: data.world.rows,
            locations: data.world.locations,
            mapVersion: s.mapVersion + 1,
            properties: data.world.properties ?? [],
            metrics: data.world.metrics,
            history: rewound ? [] : s.history,
            events: rewound ? [] : s.events,
            trails: new Map(),
            ticksInUpdate: 1,
            tickArrivedAt: performance.now(),
          }));
          void loadHistory(simId);
        } else if (data.type === "tick") {
          pending = addTick(pending, data);
          const wait = renderedAt + RENDER_EVERY_MS - performance.now();
          if (wait <= 0) drawNow();
          else render ??= setTimeout(drawNow, wait);
        } else if (data.type === "status") {
          drawNow(); // so that a pause does not leave the last ticks undrawn
          setState((s) => ({ ...s, summary: data.simulation }));
        }
      };
    };
    connect();
    return () => {
      closed = true;
      dropPending();
      if (retry) clearTimeout(retry);
      wsRef.current?.close();
    };
  }, [simId, loadHistory]);

  const control = useCallback(
    async (action: "pause" | "resume" | "step" | "speed", extra?: { speed?: number; steps?: number }) => {
      if (!simId) return;
      const summary = await api.control(simId, action, extra);
      setState((s) => ({ ...s, summary }));
    },
    [simId],
  );

  return { simId, state, control };
}
