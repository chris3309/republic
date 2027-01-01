"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useCallback, useState } from "react";
import { CitizenPanel } from "@/components/panels/CitizenPanel";
import { EconomyPanel } from "@/components/panels/EconomyPanel";
import { FailureBanner } from "@/components/panels/FailureBanner";
import { EventFeed } from "@/components/panels/EventFeed";
import { FamiliesPanel } from "@/components/panels/FamiliesPanel";
import { GovernmentPanel } from "@/components/panels/GovernmentPanel";
import { LocationPanel } from "@/components/panels/LocationPanel";
import { PerformancePanel } from "@/components/panels/PerformancePanel";
import { SocietyPanel } from "@/components/panels/SocietyPanel";
import { TopBar } from "@/components/panels/TopBar";
import { type Overlay, TownCanvas } from "@/components/town/TownCanvas";
import { Tabs } from "@/components/ui/tabs";
import { useSimulation } from "@/lib/useSimulation";
import { type Towns, useTowns } from "@/lib/useTowns";

type Tab = "inspect" | "events" | "economy" | "society" | "families" | "government" | "performance";

/** `?citizen=<id>` in the address begins with that citizen selected. */
export function Dashboard({ simId }: { simId: string }) {
  const towns = useTowns(simId);
  const first = useSearchParams().get("citizen");
  if (towns.loaded && !towns.towns.some((t) => t.id === simId)) {
    return (
      <div className="flex h-screen flex-col items-center justify-center gap-3 text-sm text-stone-400">
        <p>This town is not on the server any more.</p>
        <Link href="/" className="text-amber-200 underline underline-offset-2 hover:text-amber-100">
          Go to the start page
        </Link>
      </div>
    );
  }
  // The key makes another town start from scratch: no tab, selection or map of the last one.
  return <Town key={simId} simId={simId} towns={towns} first={first} />;
}

/** `first`: the citizen to show to begin with. */
function Town({ simId, towns, first }: { simId: string; towns: Towns; first: string | null }) {
  const { state, control } = useSimulation(simId);
  const [tab, setTab] = useState<Tab>(first ? "inspect" : "events");
  const [citizenId, setCitizenId] = useState<string | null>(first);
  const [locationId, setLocationId] = useState<string | null>(null);
  const [overlay, setOverlay] = useState<Overlay>("none");
  const [showLabels, setShowLabels] = useState(false);

  const selectCitizen = useCallback((id: string | null) => {
    setCitizenId(id);
    setLocationId(null);
    // While looking at families, picking someone on the map shows their tree.
    if (id) setTab((t) => (t === "families" ? t : "inspect"));
  }, []);
  const openCitizen = useCallback((id: string, where: "inspect" | "families") => {
    setCitizenId(id);
    setLocationId(null);
    setTab(where);
  }, []);
  const selectLocation = useCallback((id: string | null) => {
    setLocationId(id);
    setCitizenId(null);
    if (id) setTab("inspect");
  }, []);

  const onControl = useCallback(
    (a: "pause" | "resume" | "step" | "speed", extra?: { speed?: number; steps?: number }) => {
      void control(a, extra);
    },
    [control],
  );

  const world = state.world;
  const location = locationId ? state.locations.find((l) => l.id === locationId) : undefined;
  // The business trading here, or else the last one that did (closed premises).
  const here = location ? state.businesses.filter((b) => b.location_id === location.id) : [];
  const business = here.find((b) => b.status === "open") ?? here.at(-1);
  const property = location ? state.properties.find((p) => p.house_id === location.id) : undefined;

  return (
    <div className="flex h-screen flex-col overflow-hidden">
      <TopBar
        summary={state.summary}
        connected={state.connected}
        towns={towns}
        onControl={onControl}
        overlay={overlay}
        setOverlay={setOverlay}
        showLabels={showLabels}
        setShowLabels={setShowLabels}
      />
      {state.summary?.failure && <FailureBanner summary={state.summary} failure={state.summary.failure} />}
      <div className="flex min-h-0 flex-1">
        <main className="relative min-w-0 flex-1 bg-[#0c0f13]">
          {world ? (
            <TownCanvas
              world={world}
              rows={state.rows}
              locations={state.locations}
              mapVersion={state.mapVersion}
              citizens={state.citizens}
              identities={state.identities}
              summary={state.summary}
              tickArrivedAt={state.tickArrivedAt}
              ticksInUpdate={state.ticksInUpdate}
              trails={state.trails}
              selectedCitizenId={citizenId}
              selectedLocationId={locationId}
              overlay={overlay}
              showLabels={showLabels}
              onSelectCitizen={selectCitizen}
              onSelectLocation={selectLocation}
            />
          ) : (
            <div className="flex h-full items-center justify-center text-sm text-stone-500">
              {state.error ?? "Connecting to the simulation..."}
            </div>
          )}
          <div className="pointer-events-none absolute bottom-3 left-3 rounded-md border border-stone-800 bg-stone-950/80 px-2.5 py-1.5 text-[10px] text-stone-400">
            Drag to pan · scroll to zoom · click a citizen or building
          </div>
        </main>
        <aside className="flex w-[400px] shrink-0 flex-col border-l border-stone-800 bg-stone-950">
          <Tabs<Tab>
            value={tab}
            onChange={setTab}
            items={[
              { value: "inspect", label: "Inspect" },
              { value: "events", label: "Events" },
              { value: "economy", label: "Economy" },
              { value: "society", label: "Society" },
              { value: "families", label: "Families" },
              { value: "government", label: "Government" },
              { value: "performance", label: "Performance" },
            ]}
          />
          <div className="min-h-0 flex-1 overflow-y-auto">
            {tab === "inspect" && citizenId && (
              <CitizenPanel
                key={`${simId}:${citizenId}`}
                simId={simId}
                citizenId={citizenId}
                summary={state.summary}
                onSelectCitizen={selectCitizen}
                onShowFamily={(id) => openCitizen(id, "families")}
              />
            )}
            {tab === "inspect" && location && (
              <LocationPanel
                location={location}
                business={business}
                property={property}
                citizens={state.citizens}
                identities={state.identities}
                onSelectCitizen={selectCitizen}
              />
            )}
            {tab === "inspect" && !citizenId && !location && (
              <div className="p-4 text-xs leading-relaxed text-stone-500">
                Select a citizen or a building in the town to inspect it. Everything shown here comes from the
                simulation engine: needs, money, beliefs, memories and the utility scores behind each decision.
              </div>
            )}
            {tab === "events" && (
              <EventFeed
                simId={simId}
                liveEvents={state.events}
                identities={state.identities}
                selectedCitizenId={citizenId}
                onSelectCitizen={selectCitizen}
                currentTick={state.summary?.tick ?? 0}
              />
            )}
            {tab === "economy" && (
              <EconomyPanel
                metrics={state.metrics}
                history={state.history}
                citizens={state.citizens}
                businesses={state.businesses}
                properties={state.properties}
                cognitionProvider={state.summary?.cognition_provider ?? "mock"}
              />
            )}
            {tab === "families" && (
              <FamiliesPanel
                key={simId}
                simId={simId}
                summary={state.summary}
                identities={state.identities}
                focusId={citizenId}
                onFocus={selectCitizen}
                onInspect={(id) => openCitizen(id, "inspect")}
              />
            )}
            {tab === "government" && (
              <GovernmentPanel
                simId={simId}
                summary={state.summary}
                history={state.history}
                lastCivicEvent={state.events.find((e) => e.category === "politics" || e.category === "crime")?.seq ?? 0}
                onSelectCitizen={selectCitizen}
              />
            )}
            {tab === "performance" && (
              <PerformancePanel key={simId} simId={simId} identities={state.identities} />
            )}
            {tab === "society" && (
              <SocietyPanel
                simId={simId}
                summary={state.summary}
                history={state.history}
                selectedCitizenId={citizenId}
                onSelectCitizen={selectCitizen}
              />
            )}
          </div>
        </aside>
      </div>
    </div>
  );
}
