"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import type { SimulationSummary } from "./types";

/** Where this browser remembers which town it looked at last. */
const REMEMBERED = "republic.town";

/** The town this browser looked at last, if storage allows. */
export function remembered(): string | null {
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
    // Then the start page just doesn't point it out.
  }
}

/** Where a town is shown. */
export function townPath(id: string): string {
  return `/town/${encodeURIComponent(id)}`;
}

/** The towns on the server, while looking at one of them (`simId`, from the address). */
export function useTowns(simId: string) {
  const router = useRouter();
  // null until the server has answered once.
  const [towns, setTowns] = useState<SimulationSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => remember(simId), [simId]);

  useEffect(() => {
    let cancelled = false;
    let retry: ReturnType<typeof setTimeout> | null = null;
    const load = async () => {
      try {
        const found = await api.simulations();
        if (cancelled) return;
        setError(null);
        setTowns(found);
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

  const choose = useCallback((id: string) => router.push(townPath(id)), [router]);

  return { towns: towns ?? [], loaded: towns !== null, simId, error, choose, refresh };
}

export type Towns = ReturnType<typeof useTowns>;
