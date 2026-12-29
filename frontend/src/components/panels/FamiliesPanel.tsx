"use client";

import { ArrowLeft, Heart, HeartCrack } from "lucide-react";
import { Fragment, type ReactNode, useEffect, useRef, useState } from "react";
import { Avatar } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { api } from "@/lib/api";
import type { CitizenIdentity, CoupleView, FamilyMember, FamilyOverview, FamilyTie } from "@/lib/types";
import { cn, humanize } from "@/lib/utils";

const REFRESH_MS = 2000;

/** What every part of the panel needs to draw a person and react to a click. */
interface Town {
  people: Map<string, FamilyMember>;
  identities: Map<string, CitizenIdentity>;
  onFocus: (id: string) => void;
}

const firstName = (p: FamilyMember) => p.name.split(" ")[0];
const unique = (ids: string[]) => [...new Set(ids)];

function find(town: Town, ids: string[]): FamilyMember[] {
  return ids.flatMap((id) => town.people.get(id) ?? []);
}

function ageOf(p: FamilyMember): string {
  if (!p.alive) return p.died_day === null ? "died" : `died day ${p.died_day + 1}`;
  return p.life_stage === "adult" ? `${p.age}` : `${p.age}, ${humanize(p.life_stage)}`;
}

function homeOf(p: FamilyMember): string {
  return p.homeless ? `sleeping rough at ${p.home_name}` : `at ${p.home_name}`;
}

/** A −1..1 opinion, drawn from the middle: likes to the right, dislikes to the left. */
function Opinion({ arrow, value, meaning }: { arrow: string; value: number; meaning: string }) {
  const width = `${Math.min(1, Math.abs(value)) * 50}%`;
  return (
    <span className="flex items-center gap-1 text-[10px] text-stone-400" title={`${meaning}: ${value.toFixed(2)}`}>
      <span aria-hidden>{arrow}</span>
      <span className="sr-only">{meaning}</span>
      <span className="relative h-1 flex-1 rounded bg-stone-800" aria-hidden>
        <span
          className={cn("absolute top-0 h-full rounded", value >= 0 ? "bg-emerald-400/80" : "bg-rose-400/80")}
          style={value >= 0 ? { left: "50%", width } : { right: "50%", width }}
        />
      </span>
      <span className="w-7 text-right tabular-nums">{value.toFixed(2)}</span>
    </span>
  );
}

/** One person in the tree, with how the person in focus and they see each other. */
function Tile({
  person,
  town,
  focus,
  note,
}: {
  person: FamilyMember;
  town: Town;
  focus?: FamilyMember;
  note?: string;
}) {
  const tie = focus?.ties.find((t) => t.person_id === person.id);
  // The dead keep no feelings, so for them only the other side is known.
  const back = tie ? tie.their_affinity : person.ties.find((t) => t.person_id === focus?.id)?.affinity;
  return (
    <button
      type="button"
      onClick={() => town.onFocus(person.id)}
      className="w-[108px] rounded-md border border-stone-800 bg-stone-900 p-1.5 text-left hover:border-stone-600 focus-visible:ring-1 focus-visible:ring-amber-200/60 focus-visible:outline-none"
    >
      <span className="flex items-center gap-1.5">
        <Avatar appearance={town.identities.get(person.id)?.appearance} alive={person.alive} />
        <span className="min-w-0">
          <span
            className={cn("block text-[11px] leading-tight", person.alive ? "text-stone-100" : "text-stone-400")}
          >
            {person.name}
          </span>
          <span className="block truncate text-[10px] text-stone-400">{ageOf(person)}</span>
        </span>
      </span>
      {note && <span className="mt-1 block text-[10px] leading-tight text-stone-400">{note}</span>}
      {focus && (
        <span className="mt-1 block">
          {tie && (
            <Opinion
              arrow="→"
              value={tie.affinity}
              meaning={`How ${firstName(focus)} feels about ${firstName(person)}`}
            />
          )}
          {typeof back === "number" && (
            <Opinion arrow="←" value={back} meaning={`How ${firstName(person)} feels about ${firstName(focus)}`} />
          )}
        </span>
      )}
    </button>
  );
}

/** How attached two people are to each other (0..1), marked at the level that matters. */
function Attachments({
  a,
  b,
  values,
  mark,
}: {
  a: FamilyMember;
  b: FamilyMember;
  values: [number, number];
  mark: number;
}) {
  return (
    <div className="space-y-0.5">
      {[a, b].map((p, i) => {
        const value = values[i] ?? 0;
        return (
          <div key={p.id} className="flex items-center gap-2 text-[10px] text-stone-400">
            <span className="w-16 shrink-0 truncate">{firstName(p)}</span>
            <span className="relative h-1.5 flex-1 rounded bg-stone-800" aria-hidden>
              <span
                className="absolute top-0 h-full rounded bg-pink-300/80"
                style={{ width: `${Math.min(1, value) * 100}%` }}
              />
              <span className="absolute top-[-3px] h-3 w-0.5 bg-stone-100" style={{ left: `${mark * 100}%` }} />
            </span>
            <span className="w-7 text-right tabular-nums">{value.toFixed(2)}</span>
          </div>
        );
      })}
    </div>
  );
}

function tieTo(from: FamilyMember, to: FamilyMember): FamilyTie | undefined {
  return from.ties.find((t) => t.person_id === to.id);
}

function Name({ person, town }: { person: FamilyMember; town: Town }) {
  return (
    <button
      type="button"
      onClick={() => town.onFocus(person.id)}
      className="flex min-w-0 items-center gap-1.5 text-left hover:underline"
    >
      <Avatar appearance={town.identities.get(person.id)?.appearance} alive={person.alive} size={20} />
      <span className={cn("truncate text-[11px]", person.alive ? "text-stone-100" : "text-stone-400")}>
        {person.name} <span className="text-stone-400">({ageOf(person)})</span>
      </span>
    </button>
  );
}

function Couple({ couple, town, separation }: { couple: CoupleView; town: Town; separation: number }) {
  const [a, b] = find(town, couple.partner_ids);
  if (!a || !b) return null;
  const children = find(town, couple.children_ids);
  const together = couple.status === "together";
  const where = couple.same_home ? homeOf(a) : "living apart";
  return (
    <li className="space-y-1.5 border-t border-stone-800 py-2.5 first:border-t-0 first:pt-0 last:pb-0">
      <div className="flex gap-2">
        <div className="min-w-0 flex-1 space-y-1">
          <Name person={a} town={town} />
          <Name person={b} town={town} />
        </div>
        {together ? (
          <Heart aria-hidden className="size-4 shrink-0 fill-pink-300/80 text-pink-300" />
        ) : (
          <HeartCrack aria-hidden className="size-4 shrink-0 text-stone-500" />
        )}
      </div>
      {together && (
        <>
          <p className="text-[10px] text-stone-400">
            Together{couple.since_day !== null && ` since day ${couple.since_day + 1}`}, {where}
          </p>
          <Attachments
            a={a}
            b={b}
            values={[tieTo(a, b)?.attachment ?? 0, tieTo(b, a)?.attachment ?? 0]}
            mark={separation}
          />
        </>
      )}
      {couple.status === "apart" && <p className="text-[10px] text-stone-400">Separated</p>}
      {couple.status === "widowed" && (
        <p className="text-[10px] text-stone-400">{a.alive || b.alive ? "Parted by death" : "Both have died"}</p>
      )}
      {couple.expecting_due_day !== null && (
        <p className="text-[11px] text-pink-200">Expecting a child on day {couple.expecting_due_day + 1}</p>
      )}
      {children.length > 0 && (
        <ul className="ml-2.5 space-y-1 border-l border-stone-700 pl-3" aria-label="Children">
          {children.map((c) => (
            <li key={c.id}>
              <Name person={c} town={town} />
            </li>
          ))}
        </ul>
      )}
    </li>
  );
}

function Section({ title, hint, children }: { title: string; hint?: string; children: ReactNode }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
      </CardHeader>
      <CardContent>
        {hint && <p className="mb-2 text-[10px] leading-relaxed text-stone-400">{hint}</p>}
        {children}
      </CardContent>
    </Card>
  );
}

function AllFamilies({ data, town }: { data: FamilyOverview; town: Town }) {
  const couples = data.couples.filter((c) => c.status === "together");
  const past = data.couples.filter((c) => c.status !== "together");
  const list = (items: CoupleView[]) => (
    <ul>
      {items.map((c) => (
        <Couple key={c.partner_ids.join()} couple={c} town={town} separation={data.separation_attachment} />
      ))}
    </ul>
  );
  return (
    <>
      <Section
        title={`Couples · ${couples.length}`}
        hint={
          couples.length > 0
            ? `Bars show how attached each is to the other. A couple parts if either falls below the mark (${data.separation_attachment.toFixed(2)}).`
            : undefined
        }
      >
        {couples.length > 0 ? (
          list(couples)
        ) : (
          <p className="text-[11px] text-stone-400">
            No couples right now. People pair up once they have grown close, which can take a few weeks.
          </p>
        )}
      </Section>
      {data.growing_close.length > 0 && (
        <Section
          title="Growing close"
          hint={`Single people getting attached to each other. Both need to pass the mark (${data.partnership_attachment.toFixed(2)}), and like and trust each other, before they become partners.`}
        >
          <ul className="space-y-2.5">
            {data.growing_close.map((pair) => {
              const [a, b] = find(town, pair.person_ids);
              if (!a || !b) return null;
              return (
                <li key={pair.person_ids.join()} className="space-y-1">
                  <Name person={a} town={town} />
                  <Name person={b} town={town} />
                  <Attachments a={a} b={b} values={pair.attachments} mark={data.partnership_attachment} />
                </li>
              );
            })}
          </ul>
        </Section>
      )}
      {past.length > 0 && <Section title={`Past couples · ${past.length}`}>{list(past)}</Section>}
      {data.relatives.length > 0 && (
        <Section
          title="Related since the founding"
          hint="Founders who share a surname and a house. The town does not record exactly how they are related."
        >
          <ul className="space-y-2">
            {data.relatives.map((group) => (
              <li key={group[0]} className="space-y-1 border-l border-stone-700 pl-3">
                {find(town, group).map((p) => (
                  <Name key={p.id} person={p} town={town} />
                ))}
              </li>
            ))}
          </ul>
        </Section>
      )}
    </>
  );
}

function Row({ label, paired = false, children }: { label: string; paired?: boolean; children: ReactNode }) {
  return (
    <div>
      <p className="mb-1 text-center text-[10px] text-stone-400">{label}</p>
      <div className={cn("mx-auto flex flex-wrap items-stretch justify-center gap-1.5", paired && "max-w-[230px]")}>
        {children}
      </div>
    </div>
  );
}

function Tree({
  person,
  data,
  town,
  onInspect,
}: {
  person: FamilyMember;
  data: FamilyOverview;
  town: Town;
  onInspect: (id: string) => void;
}) {
  const parents = find(town, person.parent_ids);
  const children = find(town, person.children_ids);
  const partner = person.partner_id ? town.people.get(person.partner_id) : undefined;
  const couple = data.couples.find((c) => c.status === "together" && c.partner_ids.includes(person.id));
  const late = data.couples
    .filter((c) => c.status === "widowed" && c.partner_ids.includes(person.id))
    .flatMap((c) => c.partner_ids.filter((id) => id !== person.id));
  const withLabel = (label: FamilyTie["label"]) =>
    person.ties.filter((t) => t.label === label).map((t) => t.person_id);

  const tiles = (ids: string[], note?: (p: FamilyMember) => string | undefined) =>
    find(town, ids).map((p) => <Tile key={p.id} person={p} town={town} focus={person} note={note?.(p)} />);
  /** Name the other parent when it is not the current partner. */
  const otherParent = (child: FamilyMember) => {
    const [other] = find(town, child.parent_ids.filter((id) => id !== person.id));
    return other && other.id !== partner?.id ? `with ${other.name}` : undefined;
  };

  // Two to a row keeps each parent's own parents side by side.
  const generations: { label: string; paired?: boolean; tiles: ReactNode[] }[] = [
    { label: "Grandparents", paired: true, tiles: tiles(unique(parents.flatMap((p) => p.parent_ids))) },
    { label: "Parents", tiles: tiles(person.parent_ids) },
    {
      label: partner ? "Partners" : "",
      tiles: [
        <div key={person.id} className="w-[108px] rounded-md border border-amber-200/50 bg-amber-200/10 p-1.5">
          <div className="flex items-center gap-1.5">
            <Avatar appearance={town.identities.get(person.id)?.appearance} alive={person.alive} />
            <div className="min-w-0">
              <div className="text-[11px] leading-tight text-stone-100">{person.name}</div>
              <div className="truncate text-[10px] text-stone-400">{ageOf(person)}</div>
            </div>
          </div>
        </div>,
        ...(partner
          ? [
              <Heart key="heart" aria-hidden className="size-4 self-center fill-pink-300/80 text-pink-300" />,
              ...tiles([partner.id]),
            ]
          : []),
      ],
    },
    { label: "Children", tiles: tiles(person.children_ids, otherParent) },
    { label: "Grandchildren", tiles: tiles(unique(children.flatMap((c) => c.children_ids))) },
  ].filter((g) => g.tiles.length > 0);

  const siblings = unique(parents.flatMap((p) => p.children_ids)).filter((id) => id !== person.id);
  const others: { label: string; ids: string[] }[] = [
    { label: "Brothers and sisters", ids: siblings },
    { label: "Related since the founding", ids: person.relative_ids },
    { label: person.alive ? "Late partner" : "Partner until death", ids: late },
    { label: "Former partners", ids: person.former_partner_ids },
    { label: "Closest friends", ids: withLabel("friend") },
    { label: "Rivals", ids: withLabel("rival") },
  ].filter((g) => g.ids.length > 0);

  return (
    <>
      <Card>
        <CardContent className="space-y-3 pt-3">
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0">
              <h2 className="truncate text-sm font-semibold text-stone-100">{person.name}</h2>
              <p className="text-[11px] text-stone-400">
                {ageOf(person)}
                {person.alive && person.life_stage === "adult" && ` · ${person.occupation}`}
                {person.alive && ` · ${homeOf(person)}`}
              </p>
            </div>
            <Button onClick={() => onInspect(person.id)}>Inspect</Button>
          </div>
          {person.alive && (
            <p className="text-[10px] leading-relaxed text-stone-400">
              → how {firstName(person)} feels about them. ← how they feel about {firstName(person)}. From −1
              (dislikes) to 1 (likes).
            </p>
          )}
          <div>
            {generations.map((g, i) => (
              <Fragment key={g.label}>
                {i > 0 && <div aria-hidden className="mx-auto my-1 h-3 w-px bg-stone-600" />}
                <Row label={g.label} paired={g.paired}>
                  {g.tiles}
                </Row>
              </Fragment>
            ))}
          </div>
          {couple && couple.expecting_due_day !== null && (
            <p className="text-center text-[11px] text-pink-200">
              Expecting a child on day {couple.expecting_due_day + 1}
            </p>
          )}
          {generations.length === 1 && !partner && (
            <p className="text-center text-[11px] text-stone-400">No partner, parents or children in town.</p>
          )}
        </CardContent>
      </Card>
      {others.length > 0 && (
        <Card>
          <CardContent className="space-y-3 pt-3">
            {others.map((g) => (
              <Row key={g.label} label={g.label}>
                {tiles(g.ids)}
              </Row>
            ))}
          </CardContent>
        </Card>
      )}
    </>
  );
}

export function FamiliesPanel({
  simId,
  identities,
  focusId,
  onFocus,
  onInspect,
}: {
  simId: string;
  identities: Map<string, CitizenIdentity>;
  focusId: string | null;
  onFocus: (id: string | null) => void;
  onInspect: (id: string) => void;
}) {
  const [data, setData] = useState<FamilyOverview | null>(null);
  const [failed, setFailed] = useState(false);
  const top = useRef<HTMLDivElement>(null);

  // One request at a time, also while paused, so the view always catches up.
  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function refresh() {
      try {
        const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)]);
        const overview = await api.families(simId, signal);
        if (controller.signal.aborted) return;
        setData(overview);
        setFailed(false);
      } catch {
        if (controller.signal.aborted) return;
        setFailed(true);
      }
      timer = setTimeout(refresh, REFRESH_MS);
    }
    void refresh();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [simId]);

  // Start each tree (and the list) from the top. Only the side panel scrolls:
  // scrollIntoView would move the whole page.
  useEffect(() => {
    top.current?.parentElement?.scrollTo({ top: 0 });
  }, [focusId]);

  const people = new Map((data?.people ?? []).map((p) => [p.id, p]));
  const town: Town = { people, identities, onFocus };
  const focus = focusId ? people.get(focusId) : undefined;
  const byName = [...people.values()].sort((a, b) => a.name.localeCompare(b.name));
  const minors = byName.filter((p) => p.alive && p.life_stage !== "adult").length;
  const options = (alive: boolean) =>
    byName
      .filter((p) => p.alive === alive)
      .map((p) => (
        <option key={p.id} value={p.id}>
          {p.name}
        </option>
      ));

  return (
    <div ref={top} className="space-y-2 p-2">
      {failed && (
        <p role="alert" className="p-2 text-xs text-amber-200">
          Couldn’t refresh families. Retrying… {data && "Showing the last update."}
        </p>
      )}
      {!data && !failed && <p className="p-2 text-xs text-stone-400">Loading families…</p>}
      {data && (
        <>
          <div className="flex items-center justify-between gap-2">
            {focus ? (
              <Button variant="ghost" onClick={() => onFocus(null)}>
                <ArrowLeft aria-hidden className="size-3.5" /> All families
              </Button>
            ) : (
              <p className="px-1 text-[11px] text-stone-400">
                {minors} {minors === 1 ? "child" : "children"} in town
              </p>
            )}
            <select
              aria-label="Show someone’s family"
              value={focus?.id ?? ""}
              onChange={(e) => onFocus(e.target.value || null)}
              className="h-7 max-w-[190px] rounded-md border border-stone-700 bg-stone-950 px-1.5 text-xs text-stone-200"
            >
              <option value="">Find someone…</option>
              <optgroup label="Living">{options(true)}</optgroup>
              {byName.some((p) => !p.alive) && <optgroup label="Died">{options(false)}</optgroup>}
            </select>
          </div>
          {focus ? (
            <Tree person={focus} data={data} town={town} onInspect={onInspect} />
          ) : (
            <AllFamilies data={data} town={town} />
          )}
        </>
      )}
    </div>
  );
}
