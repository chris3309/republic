"use client";

import { useMemo, useState } from "react";
import { Button } from "@/components/ui/button";
import { eventQuery } from "@/lib/api";
import type { CitizenIdentity, SimEvent } from "@/lib/types";
import { clock, humanize } from "@/lib/utils";
import { useEvents } from "@/lib/viewCache";

const CATEGORY_COLOURS: Record<string, string> = {
  economy: "text-amber-200",
  employment: "text-sky-200",
  needs: "text-rose-200",
  social: "text-emerald-200",
  life: "text-red-300",
  housing: "text-orange-200",
  cognition: "text-violet-200",
  politics: "text-orange-200",
  crime: "text-rose-300",
  system: "text-stone-400",
  movement: "text-stone-400",
};

const TYPES = [
  "food_purchased",
  "purchase_failed",
  "hired",
  "laid_off",
  "fired",
  "quit_job",
  "introduced",
  "conversation",
  "utterance",
  "gossip",
  "food_shared",
  "agreement_made",
  "promise_kept",
  "promise_broken",
  "foraged",
  "starving",
  "died",
  "price_changed",
  "wage_changed",
  "wages_unpaid",
  "stock_depleted",
  "cognition_decision",
  "goal_set",
  "goal_achieved",
  "goal_abandoned",
  "plan_made",
  "plan_ended",
  "reflected",
  "advice_taken",
  "lease_signed",
  "rent_missed",
  "evicted",
  "house_sold",
  "became_homeless",
  "drive_started",
  "institution_founded",
  "member_joined",
  "meeting_held",
  "leader_elected",
  "law_enacted",
  "law_repealed",
  "proposal_rejected",
  "tax_collected",
  "aid_paid",
  "theft",
  "theft_seen",
  "theft_discovered",
  "theft_punished",
  "theft_forgiven",
  "theft_warned",
  "left_jail",
  "execution_called_off",
  "guard_hired",
  "guard_left",
  "fell_ill",
  "recovered",
  "newcomer",
  "day_started",
];

export function EventFeed({
  simId,
  liveEvents,
  identities,
  selectedCitizenId,
  onSelectCitizen,
  currentTick,
}: {
  simId: string;
  liveEvents: SimEvent[];
  identities: Map<string, CitizenIdentity>;
  selectedCitizenId: string | null;
  onSelectCitizen: (id: string) => void;
  currentTick: number;
}) {
  const [onlySelected, setOnlySelected] = useState(false);
  const [type, setType] = useState<string>("");
  const [days, setDays] = useState<number>(0); // 0 = all
  const [minor, setMinor] = useState(false);
  // The tick when the time range was picked: "last day" counts back from there.
  const [pickedAt, setPickedAt] = useState(0);

  const citizenFilter = onlySelected ? selectedCitizenId : null;
  // Picking a type shows all of its events, small talk included.
  const minImportance = minor || type ? 0 : 0.2;
  const sinceTick = days > 0 ? Math.max(0, pickedAt - days * 96) : undefined;
  const filtered = Boolean(citizenFilter || type || days > 0 || minor);

  // Server-side query for the history behind the filters. What happens later arrives live.
  const query = filtered
    ? eventQuery({
        citizenId: citizenFilter ?? undefined,
        types: type ? [type] : undefined,
        sinceTick,
        minImportance,
        limit: 300,
      })
    : null;
  const { data: fetched, failed } = useEvents(simId, query);

  const events = useMemo(() => {
    if (!filtered) return liveEvents;
    const base = fetched ?? [];
    const newest = base[0]?.seq ?? -1;
    const live = liveEvents.filter(
      (e) =>
        e.seq > newest &&
        e.importance >= minImportance &&
        (!citizenFilter || e.actor_ids.includes(citizenFilter)) &&
        (!type || e.type === type),
    );
    return [...live, ...base].slice(0, 400);
  }, [filtered, fetched, liveEvents, citizenFilter, type, minImportance]);

  const renderMessage = (e: SimEvent) => {
    // Make citizen names clickable.
    let parts: (string | { id: string; name: string })[] = [e.message];
    for (const id of e.actor_ids) {
      const ident = identities.get(id);
      if (!ident) continue;
      const name = `${ident.first_name} ${ident.last_name}`;
      parts = parts.flatMap((p) => {
        if (typeof p !== "string" || !p.includes(name)) return [p];
        const [a, ...rest] = p.split(name);
        return [a ?? "", { id, name }, rest.join(name)];
      });
    }
    return parts.map((p, i) =>
      typeof p === "string" ? (
        <span key={i}>{p}</span>
      ) : (
        <button key={i} className="text-stone-100 underline-offset-2 hover:underline" onClick={() => onSelectCitizen(p.id)}>
          {p.name}
        </button>
      ),
    );
  };

  return (
    <div className="flex h-full flex-col">
      <div className="flex flex-wrap items-center gap-1.5 border-b border-stone-800 px-3 py-2">
        <Button
          variant={onlySelected ? "active" : "outline"}
          disabled={!selectedCitizenId}
          onClick={() => setOnlySelected((v) => !v)}
          title="Only events involving the selected citizen"
        >
          Selected citizen
        </Button>
        <select
          value={type}
          onChange={(e) => setType(e.target.value)}
          className="h-7 rounded-md border border-stone-700 bg-stone-900 px-1.5 text-xs text-stone-200"
        >
          <option value="">All types</option>
          {TYPES.map((t) => (
            <option key={t} value={t}>
              {humanize(t)}
            </option>
          ))}
        </select>
        <select
          value={days}
          onChange={(e) => {
            setDays(Number(e.target.value));
            setPickedAt(currentTick);
          }}
          className="h-7 rounded-md border border-stone-700 bg-stone-900 px-1.5 text-xs text-stone-200"
        >
          <option value={0}>Any time</option>
          <option value={1}>Last day</option>
          <option value={3}>Last 3 days</option>
          <option value={7}>Last week</option>
        </select>
        <label className="ml-auto flex items-center gap-1 text-[11px] text-stone-400">
          <input type="checkbox" checked={minor} onChange={(e) => setMinor(e.target.checked)} /> minor
        </label>
      </div>
      <ol className="min-h-0 flex-1 overflow-y-auto px-3 py-1 text-[12px] leading-snug">
        {failed && (
          <li role="alert" className="py-1.5 text-amber-200">
            Couldn’t load older events. Retrying…
          </li>
        )}
        {events.length === 0 && <li className="py-4 text-center text-stone-500">No events yet.</li>}
        {events.map((e) => (
          <li key={e.seq} className="flex gap-2 border-b border-stone-900 py-1.5">
            <span className="w-10 shrink-0 pt-px text-[10px] tabular-nums text-stone-500">{clock(e.time)}</span>
            <span className={CATEGORY_COLOURS[e.category] ?? "text-stone-300"}>{renderMessage(e)}</span>
          </li>
        ))}
      </ol>
    </div>
  );
}
