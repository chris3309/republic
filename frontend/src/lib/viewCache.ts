"use client";

import { useCallback, useEffect, useSyncExternalStore } from "react";
import { api } from "./api";
import type {
  CitizenDetail,
  CivicOverview,
  FamilyOverview,
  LifeStory,
  MindsView,
  PerformanceReport,
  RelationshipGraph,
  SimEvent,
} from "./types";

/**
 * What each tab showed last, kept outside React so that it outlives the tab.
 *
 * Opening a tab shows its last data at once and refreshes it in the background.
 * A panel has at most one request running, stops asking while the page is
 * hidden, and cancels its request when it closes.
 */

export interface View<T> {
  /** The latest data, also from before this panel was opened. Null until the first answer. */
  data: T | null;
  /** The last request failed; the panel keeps trying. */
  failed: boolean;
}

const NOTHING: View<unknown> = { data: null, failed: false };
/** Views kept in all, most recently updated last. */
const MAX_VIEWS = 60;
/** Give up on a request after this long and ask again. */
const REQUEST_TIMEOUT_MS = 60_000;
/** How soon to try again a view that is only loaded once. */
const RETRY_MS = 3000;

const views = new Map<string, View<unknown>>();
const watchers = new Map<string, Set<() => void>>();
/** The newest tick each simulation is known to have finished. */
const latestTick = new Map<string, number>();

function put(key: string, view: View<unknown>): void {
  views.delete(key); // so that setting it again moves it to the end
  views.set(key, view);
  for (const old of views.keys()) {
    if (views.size <= MAX_VIEWS) break;
    if (!watchers.has(old)) views.delete(old);
  }
  for (const notify of watchers.get(key) ?? []) notify();
}

/** Called with every live update, so that views already up to date are not asked for again. */
export function noteTick(simId: string, tick: number): void {
  latestTick.set(simId, tick);
}

/** The live updates have stopped, so how far the simulation is now is not known. */
export function forgetTick(simId: string): void {
  latestTick.delete(simId);
}

/** Forget everything about a simulation: its history was rewound. */
export function clearViews(simId: string): void {
  for (const key of [...views.keys()]) {
    if (!key.startsWith(`${simId}/`)) continue;
    views.delete(key);
    for (const notify of watchers.get(key) ?? []) notify();
  }
}

function isUpToDate(simId: string, key: string): boolean {
  const view = views.get(key);
  const data = view?.data;
  if (view?.failed || typeof data !== "object" || data === null || !("as_of_tick" in data)) return false;
  // Exactly: a later tick than we know of could be from before a rewind.
  return data.as_of_tick === latestTick.get(simId);
}

/**
 * One view of a simulation. `path` is its address below the simulation, or null
 * to load nothing. It is refreshed every `everyMs` (0: only when opened), and
 * at once when `refreshOn` changes.
 */
export function useView<T>(simId: string, path: string | null, everyMs: number, refreshOn = 0): View<T> {
  const key = path === null ? null : `${simId}/${path}`;

  const subscribe = useCallback(
    (notify: () => void) => {
      if (key === null) return () => {};
      const mine = watchers.get(key) ?? new Set();
      watchers.set(key, mine.add(notify));
      return () => {
        mine.delete(notify);
        if (mine.size === 0) watchers.delete(key);
      };
    },
    [key],
  );
  const read = () => ((key !== null && views.get(key)) || NOTHING) as View<T>;
  const view = useSyncExternalStore(subscribe, read, () => NOTHING as View<T>);

  useEffect(() => {
    if (key === null || path === null) return;
    const closed = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    let busy = false;

    async function refresh(viewKey: string, viewPath: string) {
      busy = true;
      if (!isUpToDate(simId, viewKey)) {
        try {
          const signal = AbortSignal.any([closed.signal, AbortSignal.timeout(REQUEST_TIMEOUT_MS)]);
          const data = await api.view<T>(simId, viewPath, signal);
          if (closed.signal.aborted) return;
          put(viewKey, { data, failed: false });
        } catch {
          if (closed.signal.aborted) return;
          // Keep showing what we have.
          put(viewKey, { data: views.get(viewKey)?.data ?? null, failed: true });
        }
      }
      busy = false;
      const wait = everyMs || (views.get(viewKey)?.failed ? RETRY_MS : 0);
      if (wait && !document.hidden) timer = setTimeout(() => void refresh(viewKey, viewPath), wait);
    }

    const onVisibility = () => {
      clearTimeout(timer);
      if (!document.hidden && !busy) void refresh(key, path);
    };
    if (!document.hidden) void refresh(key, path);
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      closed.abort();
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [simId, key, path, everyMs, refreshOn]);

  return view;
}

export const useCitizen = (simId: string, citizenId: string) =>
  useView<CitizenDetail>(simId, `citizens/${citizenId}`, 1000);
export const useStory = (simId: string, citizenId: string, written: number) =>
  useView<LifeStory>(simId, `citizens/${citizenId}/story`, 5000, written);
export const useCivics = (simId: string, lastCivicEvent: number) =>
  useView<CivicOverview>(simId, "civics", 6000, lastCivicEvent);
export const useRelationships = (simId: string) => useView<RelationshipGraph>(simId, "relationships", 8000);
export const useFamilies = (simId: string) => useView<FamilyOverview>(simId, "families", 2000);
export const useMinds = (simId: string) => useView<MindsView>(simId, "minds", 4000);
export const usePerformance = (simId: string) => useView<PerformanceReport>(simId, "performance", 1000);
export const useEvents = (simId: string, query: string | null) =>
  useView<SimEvent[]>(simId, query === null ? null : `events?${query}`, 0);
