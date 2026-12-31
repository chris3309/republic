"use client";

import Link from "next/link";
import { useState } from "react";
import { BiographyCard } from "@/components/story/BiographyCard";
import { MoneyTrailCard } from "@/components/story/MoneyTrailCard";
import { TimelineCard } from "@/components/story/TimelineCard";
import { Loading } from "@/components/ui/as-of";
import { Avatar } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { ImportantPerson, LifeStory, StoryGoal, StoryLesson, StoryPersonRef } from "@/lib/types";
import { storyPath, townPath } from "@/lib/useTowns";
import { pct, sexWord, simTime } from "@/lib/utils";
import { useStory } from "@/lib/viewCache";

function PersonLink({ simId, p }: { simId: string; p: StoryPersonRef }) {
  return (
    <Link href={storyPath(simId, p.id)} className="text-stone-100 hover:text-amber-100 hover:underline">
      {p.name}
      {!p.alive && <span className="text-stone-500"> (died)</span>}
    </Link>
  );
}

function Relatives({ simId, label, people }: { simId: string; label: string; people: StoryPersonRef[] }) {
  if (people.length === 0) return null;
  return (
    <p className="text-[11px] text-stone-400">
      {label}{" "}
      {people.map((p, i) => (
        <span key={p.id}>
          {i > 0 && ", "}
          <PersonLink simId={simId} p={p} />
        </span>
      ))}
    </p>
  );
}

function Header({ simId, s, failed }: { simId: string; s: LifeStory; failed: boolean }) {
  return (
    <header className="flex gap-4">
      <Avatar appearance={s.appearance} alive={s.alive} size={64} />
      <div className="min-w-0 flex-1">
        <h1 className="text-xl font-semibold text-stone-100">
          {s.first_name} {s.last_name}
        </h1>
        <p className="text-xs text-stone-300">
          {s.alive
            ? `${s.age}-year-old ${sexWord(s.sex, s.life_stage)} · ${s.occupation} · lives at ${s.home_name}`
            : `Died on day ${s.died_day}, aged ${s.age}`}
          {s.mind === "model" && <span className="text-sky-200"> · model mind</span>}
        </p>
        <p className="mt-1 text-[11px] text-stone-400">At the start: “{s.character}”</p>
        <Relatives simId={simId} label="Child of" people={s.parents} />
        <Relatives simId={simId} label="Parent of" people={s.children} />
        <p className="mt-1 text-[10px] tabular-nums text-stone-500">
          As of {simTime(s.as_of_time)}
          {failed && (
            <span role="alert" className="text-amber-200">
              {" "}
              · couldn’t refresh, retrying…
            </span>
          )}
        </p>
      </div>
    </header>
  );
}

function PeopleCard({ simId, people }: { simId: string; people: ImportantPerson[] }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Who mattered most</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        {people.length === 0 && <p className="text-[11px] text-stone-500">Nobody has come to matter yet.</p>}
        {people.map((p) => (
          <div key={p.person.id} className="text-[11px]">
            <p className="flex items-center justify-between gap-2 text-xs">
              <PersonLink simId={simId} p={p.person} />
              <Badge>{p.role}</Badge>
            </p>
            <p className="text-stone-400">
              {[p.met_day === null ? null : `met on day ${p.met_day}`, ...p.reasons].filter(Boolean).join(" · ")}
            </p>
            <p className="text-[10px] tabular-nums text-stone-500">
              affection {p.affinity.toFixed(2)} · trust {p.trust.toFixed(2)}
              {p.their_affinity !== null && ` · affection in return ${p.their_affinity.toFixed(2)}`}
            </p>
            {p.remembered && <p className="mt-0.5 text-stone-400 italic">“{p.remembered}”</p>}
          </div>
        ))}
      </CardContent>
    </Card>
  );
}

function LessonsCard({ lessons, goals }: { lessons: StoryLesson[]; goals: StoryGoal[] }) {
  if (lessons.length === 0 && goals.length === 0) return null;
  return (
    <Card>
      <CardHeader>
        <CardTitle>What they learned and want</CardTitle>
      </CardHeader>
      <CardContent className="space-y-1.5 text-[11px]">
        {lessons.map((l) => (
          <p key={`${l.text}-${l.since_day}-${l.value}`} className="flex justify-between gap-3">
            <span className="text-stone-200">{l.own_words ? `“${l.text}”` : l.text}</span>
            <span className="shrink-0 text-[10px] text-stone-500">since day {l.since_day}</span>
          </p>
        ))}
        {goals.map((g) => (
          <p key={g.description} className="flex justify-between gap-3">
            <span className="text-stone-200">Wants to {g.description}</span>
            <span className="shrink-0 text-[10px] tabular-nums text-stone-500">
              {pct(g.progress)} there, since day {g.since_day}
            </span>
          </p>
        ))}
      </CardContent>
    </Card>
  );
}

export function LifeStoryPage({ simId, citizenId }: { simId: string; citizenId: string }) {
  const [written, setWritten] = useState(0);
  const view = useStory(simId, citizenId, written);
  const s = view.data;
  return (
    <div className="mx-auto max-w-5xl space-y-4 p-4">
      <Link
        href={townPath(simId, citizenId)}
        className="text-[11px] text-amber-200 underline underline-offset-2 hover:text-amber-100"
      >
        Back to the town
      </Link>
      {!s ? (
        <Loading view={view} what="this life story" />
      ) : (
        <>
          <Header simId={simId} s={s} failed={view.failed} />
          {s.record_from_day !== null && (
            <p className="rounded-lg border border-stone-800 px-3 py-2 text-[11px] text-stone-300">
              What happened before day {s.record_from_day} is not on record. This town was branched from another one,
              which has since been taken back to an earlier day.
            </p>
          )}
          <BiographyCard
            simId={simId}
            citizenId={citizenId}
            summary={s.summary}
            onWritten={() => setWritten((n) => n + 1)}
          />
          <div className="grid gap-4 lg:grid-cols-[3fr_2fr]">
            <TimelineCard simId={simId} timeline={s.timeline} />
            <div className="space-y-4">
              <PeopleCard simId={simId} people={s.people} />
              <MoneyTrailCard money={s.money} />
              <LessonsCard lessons={s.lessons} goals={s.goals} />
            </div>
          </div>
        </>
      )}
    </div>
  );
}
