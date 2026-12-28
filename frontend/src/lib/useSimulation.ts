"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, wsUrl } from "./api";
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
  WorldView,
} from "./types";

const MAX_EVENTS = 600;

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
  /** Wall-clock ms when the latest tick arrived (for movement interpolation). */
  tickArrivedAt: number;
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
    const [history, events] = await Promise.all([
      api.metrics(id, 24 * 60),
      api.events(id, { minImportance: 0.2, limit: 300 }),
    ]);
    setState((s) => ({ ...s, history, events: events }));
  }, []);

  useEffect(() => {
    if (!simId) return;
    let closed = false;
    let retry: ReturnType<typeof setTimeout> | null = null;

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
        if (data.type === "hello") {
          lastTick.current = data.world.simulation.tick;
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
            tickArrivedAt: performance.now(),
          }));
          void loadHistory(simId);
        } else if (data.type === "tick") {
          if (data.simulation.tick < lastTick.current) {
            // History was rewound (snapshot restore): start over.
            ws.close();
            return;
          }
          lastTick.current = data.simulation.tick;
          setState((s) => {
            const history =
              data.metrics.tick !== undefined && s.history.at(-1)?.tick !== data.metrics.tick
                ? [...s.history, data.metrics].slice(-24 * 90)
                : s.history;
            const fresh = data.events.filter((e) => e.importance >= 0.2);
            const events = fresh.length ? [...fresh.reverse(), ...s.events].slice(0, MAX_EVENTS) : s.events;
            let identities = s.identities;
            if (data.identities.length) {
              identities = new Map(s.identities);
              for (const i of data.identities) identities.set(i.id, i);
            }
            const mapChanged = data.rows !== null && data.locations !== null;
            return {
              ...s,
              rows: mapChanged && data.rows ? data.rows : s.rows,
              locations: mapChanged && data.locations ? data.locations : s.locations,
              mapVersion: mapChanged ? s.mapVersion + 1 : s.mapVersion,
              identities,
              summary: data.simulation,
              citizens: data.citizens,
              businesses: data.businesses,
              properties: data.properties ?? [],
              metrics: data.metrics,
              history,
              events,
              tickArrivedAt: performance.now(),
            };
          });
        } else if (data.type === "status") {
          if (data.simulation.tick < lastTick.current) {
            ws.close();
            return;
          }
          setState((s) => ({ ...s, summary: data.simulation }));
        }
      };
    };
    connect();
    return () => {
      closed = true;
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
