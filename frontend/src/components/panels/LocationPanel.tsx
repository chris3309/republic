"use client";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { BusinessView, CitizenIdentity, CitizenView, Location } from "@/lib/types";
import { credits, humanize } from "@/lib/utils";

function hours(m: number): string {
  return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
}

export function LocationPanel({
  location,
  business,
  citizens,
  identities,
  onSelectCitizen,
}: {
  location: Location;
  business: BusinessView | undefined;
  citizens: CitizenView[];
  identities: Map<string, CitizenIdentity>;
  onSelectCitizen: (id: string) => void;
}) {
  const here = citizens.filter((c) => c.alive && c.location_id === location.id);
  const residents = [...identities.values()].filter((i) => i.home_id === location.id);
  const staff = business ? citizens.filter((c) => c.employer_id === business.id) : [];
  const name = (id: string) => {
    const i = identities.get(id);
    return i ? `${i.first_name} ${i.last_name}` : id;
  };
  return (
    <div className="space-y-2 p-2">
      <Card>
        <CardContent className="pt-3">
          <div className="flex items-start justify-between">
            <div>
              <div className="text-sm font-semibold text-stone-100">{location.name}</div>
              <div className="text-[11px] text-stone-400">{humanize(location.kind)}</div>
            </div>
            <Badge>{here.length} here</Badge>
          </div>
          <div className="mt-1 text-[10px] text-stone-500">
            entrance ({location.entrance[0]}, {location.entrance[1]}) · {location.width}×{location.height} tiles
          </div>
        </CardContent>
      </Card>
      {business && (
        <Card>
          <CardHeader>
            <CardTitle>Business</CardTitle>
            <Badge className={business.staffed ? "text-emerald-200" : "text-stone-400"}>
              {business.staffed ? "open" : "closed"}
            </Badge>
          </CardHeader>
          <CardContent className="grid grid-cols-2 gap-x-3 gap-y-1 text-[11px]">
            <span className="text-stone-400">Operating balance</span>
            <span className="text-right tabular-nums text-stone-100">{credits(business.balance)}</span>
            <span className="text-stone-400">Sells</span>
            <span className="text-right">
              {humanize(business.product)} at {business.price} cr
            </span>
            <span className="text-stone-400">Wage</span>
            <span className="text-right tabular-nums">{business.wage_per_tick} cr / tick</span>
            <span className="text-stone-400">Shift</span>
            <span className="text-right tabular-nums">
              {hours(business.shift_start_minute)}–{hours(business.shift_end_minute)}
            </span>
            <span className="text-stone-400">Staff</span>
            <span className="text-right tabular-nums">
              {business.employees} / {business.max_employees} ({business.open_positions} open)
            </span>
            <span className="text-stone-400">Stock</span>
            <span className="text-right tabular-nums">
              {Object.entries(business.stock)
                .map(([k, v]) => `${v} ${humanize(k)}`)
                .join(", ")}
            </span>
          </CardContent>
        </Card>
      )}
      {staff.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Employees</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-wrap gap-1">
            {staff.map((c) => (
              <button key={c.id} onClick={() => onSelectCitizen(c.id)}>
                <Badge className="hover:border-stone-500">{name(c.id)}</Badge>
              </button>
            ))}
          </CardContent>
        </Card>
      )}
      {residents.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Residents</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-wrap gap-1">
            {residents.map((r) => (
              <button key={r.id} onClick={() => onSelectCitizen(r.id)}>
                <Badge className="hover:border-stone-500">
                  {r.first_name} {r.last_name}
                </Badge>
              </button>
            ))}
          </CardContent>
        </Card>
      )}
      <Card>
        <CardHeader>
          <CardTitle>Present now</CardTitle>
        </CardHeader>
        <CardContent className="space-y-0.5">
          {here.length === 0 && <p className="text-[11px] text-stone-500">Nobody.</p>}
          {here.map((c) => (
            <button
              key={c.id}
              onClick={() => onSelectCitizen(c.id)}
              className="flex w-full justify-between text-left text-[11px] hover:text-stone-100"
            >
              <span className="text-stone-300">{name(c.id)}</span>
              <span className="text-stone-500">{humanize(c.activity)}</span>
            </button>
          ))}
        </CardContent>
      </Card>
    </div>
  );
}
