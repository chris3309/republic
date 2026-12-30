"use client";

import Link from "next/link";
import { type ReactNode, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { Moment, StoryPersonRef, Timeline } from "@/lib/types";
import { storyPath } from "@/lib/useTowns";
import { clock, cn } from "@/lib/utils";

/** The text, with each person's name leading to their own story. */
function withLinks(simId: string, text: string, people: StoryPersonRef[]): ReactNode[] {
  const parts: ReactNode[] = [];
  let rest = text;
  for (;;) {
    const found = people.map((p) => ({ p, at: rest.indexOf(p.name) })).filter((f) => f.at >= 0);
    const next = found.sort((a, b) => a.at - b.at)[0];
    if (!next) return [...parts, rest];
    parts.push(
      rest.slice(0, next.at),
      <Link key={parts.length} href={storyPath(simId, next.p.id)} className="hover:text-amber-100 hover:underline">
        {next.p.name}
      </Link>,
    );
    rest = rest.slice(next.at + next.p.name.length);
  }
}

function MomentRow({ simId, m, newDay }: { simId: string; m: Moment; newDay: boolean }) {
  return (
    <li className="flex gap-3">
      <span className="w-12 shrink-0 pt-0.5 text-right text-[11px] tabular-nums text-stone-400">
        {newDay && `Day ${m.day}`}
      </span>
      <div className="relative flex-1 border-l border-stone-800 pb-3 pl-4">
        <span
          className={cn(
            "absolute top-1.5 -left-[4.5px] h-2 w-2 rounded-full",
            m.turning_point ? "bg-amber-200" : "border border-stone-500 bg-[#12110f]",
          )}
        />
        <p className={cn("text-xs leading-relaxed", m.turning_point ? "text-stone-100" : "text-stone-400")}>
          {withLinks(simId, m.text, m.people)}
        </p>
        <p className="mt-0.5 flex flex-wrap items-center gap-x-2 text-[10px] text-stone-500">
          <Badge className="border-stone-800 text-stone-400">{m.kind}</Badge>
          {m.seq >= 0 && <span className="tabular-nums">{clock(m.time)}</span>}
          {m.times > 1 && (
            <span>
              {m.times} times
              {m.until_day !== null && m.until_day > m.day && `, until day ${m.until_day}`}
            </span>
          )}
        </p>
        {m.remembered && <p className="mt-0.5 text-[11px] text-stone-400 italic">Remembers it as: “{m.remembered}”</p>}
      </div>
    </li>
  );
}

export function TimelineCard({ simId, timeline }: { simId: string; timeline: Timeline }) {
  const [all, setAll] = useState(true);
  const shown = timeline.moments.filter((m) => all || m.turning_point);
  const hidden = timeline.left_out;
  return (
    <Card>
      <CardHeader>
        <CardTitle>Timeline</CardTitle>
        <div className="flex gap-1">
          <Button variant={all ? "active" : "ghost"} aria-pressed={all} onClick={() => setAll(true)}>
            Everything
          </Button>
          <Button variant={all ? "ghost" : "active"} aria-pressed={!all} onClick={() => setAll(false)}>
            Turning points
          </Button>
        </div>
      </CardHeader>
      <CardContent className="pt-2">
        <ol>
          {shown.map((m, i) => (
            <MomentRow key={m.seq} simId={simId} m={m} newDay={shown[i - 1]?.day !== m.day} />
          ))}
        </ol>
        {all && hidden > 0 && (
          <p className="pl-16 text-[10px] text-stone-500">
            {hidden === 1 ? "One smaller moment is" : `${hidden} smaller moments are`} left out.
          </p>
        )}
      </CardContent>
    </Card>
  );
}
