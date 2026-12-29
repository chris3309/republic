"use client";

import { useCallback, useEffect, useState } from "react";
import { api, type NewTown } from "./api";
import type { SimulationSummary } from "./types";

/** Where this browser remembers which town it looked at last. */
const REMEMBERED = "republic.town";

function remembered(): string | null {
  try {
    return localStorage.getItem(REMEMBERED);
  } catch {
    return null; // storage can be switched off
  }
}

function remember(id: string): void {
  try {
    localStorage.setItem(REMEMBERED, id);
  } catch {
    // Then the first town is shown again next time.
  }
}

/** The towns on the server, and the one being looked at. */
export function useTowns() {
  const [towns, setTowns] = useState<SimulationSummary[]>([]);
  const [simId, setSimId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Start with the town looked at last, or else the first the server knows about.
  useEffect(() => {
    let cancelled = false;
    let retry: ReturnType<typeof setTimeout> | null = null;
    const load = async () => {
      try {
        const found = await api.simulations();
        if (cancelled) return;
        setError(null);
        setTowns(found);
        const last = remembered();
        const first = found.find((t) => t.id === last) ?? found[0];
        if (first) setSimId(first.id);
        else retry = setTimeout(load, 1500);
      } catch (e) {
        if (cancelled) return;
        setError(`Cannot reach the API (${String(e)}). Retrying...`);
        retry = setTimeout(load, 2000);
      }
    };
    void load();
    return () => {
      cancelled = true;
      if (retry) clearTimeout(retry);
    };
  }, []);

  const refresh = useCallback(async () => {
    try {
      setTowns(await api.simulations());
    } catch {
      // The list from before is still there.
    }
  }, []);

  const choose = useCallback((id: string) => {
    remember(id);
    setSimId(id);
  }, []);

  /** Create a town and look at it. `pause` is a town to pause once it exists. */
  const create = useCallback(
    async (town: NewTown, pause: string | null) => {
      const made = await api.create(town);
      // The new town is there whether or not the other one could be paused.
      if (pause) await api.control(pause, "pause").catch(() => undefined);
      await refresh();
      choose(made.id);
    },
    [choose, refresh],
  );

  return { towns, simId, error, choose, create, refresh };
}

export type Towns = ReturnType<typeof useTowns>;
