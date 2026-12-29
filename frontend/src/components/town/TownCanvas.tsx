"use client";

import { Application, Container, Graphics, Rectangle, Text, TextureStyle } from "pixi.js";
import { useEffect, useRef, useState } from "react";
import type { CitizenIdentity, CitizenView, Location, SimulationSummary, Tile, WorldView } from "@/lib/types";
import { TILE, drawMap } from "./drawMap";

export type Overlay = "none" | "hunger" | "energy" | "social" | "wealth";

interface Props {
  world: WorldView;
  /** The current map; it changes when a business is built or closes. */
  rows: string[];
  locations: Location[];
  mapVersion: number;
  citizens: CitizenView[];
  identities: Map<string, CitizenIdentity>;
  summary: SimulationSummary | null;
  tickArrivedAt: number;
  /** Ticks this update covers, and where people were at the end of each before the last. */
  ticksInUpdate: number;
  trails: Map<string, Tile[]>;
  selectedCitizenId: string | null;
  selectedLocationId: string | null;
  overlay: Overlay;
  showLabels: boolean;
  onSelectCitizen: (id: string | null) => void;
  onSelectLocation: (id: string | null) => void;
}

// Draw (or redraw) the terrain, buildings and their invisible hit areas.
function paintMap(
  L: { container: Container; hits: Container },
  width: number,
  height: number,
  rows: string[],
  locations: Location[],
  onTap: (id: string) => void,
) {
  L.container.cacheAsTexture(false); // drop the old cached picture first
  for (const child of L.container.removeChildren()) child.destroy();
  for (const child of L.hits.removeChildren()) child.destroy();
  const map = new Graphics();
  drawMap(map, { width, height, rows, locations });
  L.container.addChild(map);
  L.container.cacheAsTexture(true);
  for (const loc of locations) {
    const h = new Graphics();
    h.rect(loc.x * TILE, loc.y * TILE, loc.width * TILE, loc.height * TILE).fill({ color: 0xffffff, alpha: 0.001 });
    h.eventMode = "static";
    h.cursor = "pointer";
    h.on("pointertap", () => onTap(loc.id));
    L.hits.addChild(h);
  }
}

interface Sprite {
  root: Container;
  body: Container;
  ring: Graphics;
  indicator: Graphics;
  label: Text;
  points: [number, number][];
  start: number;
  duration: number;
  display: [number, number];
  last: CitizenView | null;
}

const ACTIVITY_COLOURS: Record<string, number> = {
  working: 0xe0b84f,
  talking: 0x8fc3e0,
  eating: 0x8bc57a,
  shopping: 0xe09a4f,
  foraging: 0xa98154,
  seeking_work: 0xd4d4d4,
  reading_board: 0xc6b7e8,
  attending_meeting: 0xe8935a,
};

function hex(c: string): number {
  return parseInt(c.replace("#", ""), 16);
}

function lerpColour(a: number, b: number, t: number): number {
  const ar = (a >> 16) & 255, ag = (a >> 8) & 255, ab = a & 255;
  const br = (b >> 16) & 255, bg = (b >> 8) & 255, bb = b & 255;
  const r = Math.round(ar + (br - ar) * t), g = Math.round(ag + (bg - ag) * t), bl = Math.round(ab + (bb - ab) * t);
  return (r << 16) | (g << 8) | bl;
}

function drawPerson(identity: CitizenIdentity | undefined): Container {
  const c = new Container();
  const a = identity?.appearance ?? { skin: "#e0b48f", hair: "#4a3222", shirt: "#6b8f71", pants: "#3b3f4a" };
  const g = new Graphics();
  g.ellipse(0, 6, 4, 1.6).fill({ color: 0x000000, alpha: 0.35 });
  g.rect(-3, 1, 2.5, 5).fill(hex(a.pants));
  g.rect(0.5, 1, 2.5, 5).fill(hex(a.pants));
  g.rect(-3.5, -4, 7, 6).fill(hex(a.shirt));
  g.rect(-3.5, -4, 7, 1).fill({ color: 0xffffff, alpha: 0.12 });
  g.rect(-2.5, -9, 5, 5).fill(hex(a.skin));
  g.rect(-2.5, -9.5, 5, 2).fill(hex(a.hair));
  g.rect(-2.5, -8, 1, 2).fill(hex(a.hair));
  c.addChild(g);
  return c;
}

function centre([x, y]: Tile): [number, number] {
  return [x * TILE + TILE / 2, y * TILE + TILE / 2 + 2];
}

function polyPoint(points: [number, number][], t: number): [number, number] {
  if (points.length === 1 || t >= 1) return points[points.length - 1] ?? [0, 0];
  const lens: number[] = [];
  let total = 0;
  for (let i = 1; i < points.length; i++) {
    const [ax, ay] = points[i - 1] as [number, number];
    const [bx, by] = points[i] as [number, number];
    const l = Math.hypot(bx - ax, by - ay);
    lens.push(l);
    total += l;
  }
  if (total === 0) return points[points.length - 1] as [number, number];
  let d = t * total;
  for (let i = 0; i < lens.length; i++) {
    const l = lens[i] as number;
    if (d <= l) {
      const [ax, ay] = points[i] as [number, number];
      const [bx, by] = points[i + 1] as [number, number];
      const f = l === 0 ? 1 : d / l;
      return [ax + (bx - ax) * f, ay + (by - ay) * f];
    }
    d -= l;
  }
  return points[points.length - 1] as [number, number];
}

function nightAlpha(time: string | undefined): number {
  if (!time) return 0;
  const d = new Date(time);
  const m = d.getHours() * 60 + d.getMinutes();
  if (m >= 22 * 60 || m < 5 * 60) return 0.42;
  if (m < 7 * 60) return 0.42 * (1 - (m - 5 * 60) / 120);
  if (m >= 19 * 60) return 0.42 * ((m - 19 * 60) / 180);
  return 0;
}

export function TownCanvas(props: Props) {
  const host = useRef<HTMLDivElement>(null);
  const appRef = useRef<Application | null>(null);
  const layers = useRef<{ world: Container; people: Container; night: Graphics; selection: Graphics } | null>(null);
  const sprites = useRef(new Map<string, Sprite>());
  const latest = useRef(props);
  const dragged = useRef(false);
  const [ready, setReady] = useState(0);
  useEffect(() => {
    latest.current = props;
  });

  const { world } = props;
  const mapLayers = useRef<{ container: Container; hits: Container } | null>(null);

  // A building went up or a shop closed: redraw the map, keeping pan and zoom.
  const { rows, locations, mapVersion } = props;
  useEffect(() => {
    const L = mapLayers.current;
    if (!L || mapVersion === 0 || !rows.length) return;
    paintMap(L, world.width, world.height, rows, locations, (id) => {
      if (!dragged.current) latest.current.onSelectLocation(id);
    });
  }, [mapVersion, rows, locations, ready, world.width, world.height]);

  // Create the Pixi application and draw the static town once per world.
  useEffect(() => {
    const el = host.current;
    if (!el) return;
    let cancelled = false;
    TextureStyle.defaultOptions.scaleMode = "nearest";
    const app = new Application();
    const spriteMap = sprites.current;
    void (async () => {
      await app.init({ resizeTo: el, background: 0x0c0f13, antialias: false, autoDensity: true, resolution: window.devicePixelRatio || 1 });
      if (cancelled) {
        app.destroy(true);
        return;
      }
      el.appendChild(app.canvas);
      appRef.current = app;

      const worldLayer = new Container();
      app.stage.addChild(worldLayer);
      const mapContainer = new Container();
      worldLayer.addChild(mapContainer);
      // Invisible hit areas for selecting buildings and places.
      const hits = new Container();
      worldLayer.addChild(hits);
      mapLayers.current = { container: mapContainer, hits };
      paintMap(mapLayers.current, world.width, world.height, world.rows, world.locations, (id) => {
        if (!dragged.current) latest.current.onSelectLocation(id);
      });

      const selection = new Graphics();
      worldLayer.addChild(selection);
      const people = new Container();
      people.sortableChildren = true;
      worldLayer.addChild(people);
      const night = new Graphics();
      night.rect(0, 0, world.width * TILE, world.height * TILE).fill(0x0a1430);
      night.alpha = 0;
      night.eventMode = "none";
      worldLayer.addChild(night);
      layers.current = { world: worldLayer, people, night, selection };
      setReady((r) => r + 1);

      // Fit the town to the viewport.
      const fit = () => {
        const sx = app.screen.width / (world.width * TILE);
        const sy = app.screen.height / (world.height * TILE);
        const s = Math.max(0.5, Math.min(sx, sy) * 0.96);
        worldLayer.scale.set(s);
        worldLayer.position.set(
          (app.screen.width - world.width * TILE * s) / 2,
          (app.screen.height - world.height * TILE * s) / 2,
        );
      };
      fit();

      // Pan with drag, zoom with the wheel around the cursor.
      const canvas = app.canvas;
      let down: { x: number; y: number; wx: number; wy: number } | null = null;
      canvas.addEventListener("pointerdown", (e) => {
        down = { x: e.clientX, y: e.clientY, wx: worldLayer.x, wy: worldLayer.y };
        dragged.current = false;
      });
      window.addEventListener("pointermove", (e) => {
        if (!down) return;
        const dx = e.clientX - down.x;
        const dy = e.clientY - down.y;
        if (Math.abs(dx) + Math.abs(dy) > 4) dragged.current = true;
        if (dragged.current) worldLayer.position.set(down.wx + dx, down.wy + dy);
      });
      window.addEventListener("pointerup", () => {
        down = null;
      });
      canvas.addEventListener(
        "wheel",
        (e) => {
          e.preventDefault();
          const rect = canvas.getBoundingClientRect();
          const mx = e.clientX - rect.left;
          const my = e.clientY - rect.top;
          const old = worldLayer.scale.x;
          const next = Math.min(8, Math.max(0.4, old * (e.deltaY < 0 ? 1.12 : 1 / 1.12)));
          const wx = (mx - worldLayer.x) / old;
          const wy = (my - worldLayer.y) / old;
          worldLayer.scale.set(next);
          worldLayer.position.set(mx - wx * next, my - wy * next);
        },
        { passive: false },
      );
      app.stage.eventMode = "static";
      app.stage.hitArea = new Rectangle(0, 0, 1e5, 1e5);

      // Per-frame animation: walk citizens along their reported paths.
      app.ticker.add(() => {
        const now = performance.now();
        for (const s of spriteMap.values()) {
          const t = s.duration > 0 ? Math.min(1, (now - s.start) / s.duration) : 1;
          const [x, y] = polyPoint(s.points, t);
          s.display = [x, y];
          s.root.position.set(x, y);
          s.root.zIndex = y;
          const moving = t < 1 && s.points.length > 1;
          s.body.y = moving ? -Math.abs(Math.sin(now / 90)) * 1.2 : 0;
        }
        const L = layers.current;
        if (L) {
          const target = nightAlpha(latest.current.summary?.time);
          L.night.alpha += (target - L.night.alpha) * 0.05;
          const sel = latest.current.selectedCitizenId ? spriteMap.get(latest.current.selectedCitizenId) : undefined;
          L.selection.clear();
          if (sel) {
            L.selection.circle(sel.display[0], sel.display[1] + 5, 6).stroke({ width: 1.2, color: 0xffffff, alpha: 0.9 });
          }
          const locId = latest.current.selectedLocationId;
          const loc = locId ? latest.current.locations.find((l) => l.id === locId) : undefined;
          if (loc) {
            L.selection
              .rect(loc.x * TILE - 1, loc.y * TILE - 1, loc.width * TILE + 2, loc.height * TILE + 2)
              .stroke({ width: 1, color: 0xf3e3b0, alpha: 0.9 });
          }
        }
      });
    })();
    return () => {
      cancelled = true;
      spriteMap.clear();
      layers.current = null;
      if (appRef.current) {
        appRef.current.destroy(true, { children: true });
        appRef.current = null;
      }
    };
  }, [world]);

  // Update citizen sprites whenever a tick arrives.
  const { citizens, identities, summary, tickArrivedAt, ticksInUpdate, trails, overlay, showLabels } = props;
  useEffect(() => {
    const L = layers.current;
    if (!L) return;
    const byLoc = new Map<string, string[]>();
    const locById = new Map<string, Location>(locations.map((l) => [l.id, l]));
    for (const c of citizens) {
      if (c.alive && c.location_id && locById.get(c.location_id)?.is_building) {
        const list = byLoc.get(c.location_id) ?? [];
        list.push(c.id);
        byLoc.set(c.location_id, list);
      }
    }
    for (const list of byLoc.values()) list.sort();

    const target = (c: CitizenView): [number, number] => {
      const loc = c.location_id ? locById.get(c.location_id) : undefined;
      if (loc?.is_building) {
        const list = byLoc.get(loc.id) ?? [];
        const i = list.indexOf(c.id);
        const cols = Math.max(1, Math.floor((loc.width * TILE - 6) / 7));
        const rowsAvail = Math.max(1, Math.floor((loc.height * TILE - 10) / 7));
        const col = i % cols;
        const row = Math.floor(i / cols) % rowsAvail;
        return [loc.x * TILE + 6 + col * 7, loc.y * TILE + 9 + row * 7];
      }
      return centre([c.x, c.y]);
    };

    const tickMs = summary?.running ? Math.min(1200, Math.max(80, (ticksInUpdate * 1000) / (summary.speed || 1))) : 300;
    const ids = new Set<string>();
    for (const c of citizens) {
      ids.add(c.id);
      let s = sprites.current.get(c.id);
      if (!s) {
        const root = new Container();
        const ring = new Graphics();
        const body = drawPerson(identities.get(c.id));
        const indicator = new Graphics();
        const ident = identities.get(c.id);
        const label = new Text({
          text: ident ? ident.first_name : "",
          style: { fontFamily: "monospace", fontSize: 18, fill: 0xe8e3d6 },
        });
        label.scale.set(0.25);
        label.anchor.set(0.5, 0);
        label.position.set(0, 7);
        root.addChild(ring, body, indicator, label);
        root.eventMode = "static";
        root.cursor = "pointer";
        root.hitArea = new Rectangle(-5, -11, 10, 18);
        const id = c.id;
        root.on("pointertap", (e) => {
          e.stopPropagation();
          if (!dragged.current) latest.current.onSelectCitizen(id);
        });
        L.people.addChild(root);
        const start = target(c);
        s = { root, body, ring, indicator, label, points: [start], start: 0, duration: 0, display: start, last: null };
        sprites.current.set(c.id, s);
      }
      // Route from where the sprite is now, through the tiles walked since.
      const dest = target(c);
      let ahead = s.last?.path ?? [];
      const pts: [number, number][] = [s.display];
      const stops: Tile[] = [...(trails.get(c.id) ?? []), [c.x, c.y]];
      stops.forEach(([sx, sy], i) => {
        const k = ahead.findIndex(([x, y]) => x === sx && y === sy);
        if (k >= 0) {
          for (const tile of ahead.slice(0, k + 1)) pts.push(centre(tile));
          ahead = ahead.slice(k + 1);
        } else if (i < stops.length - 1) {
          pts.push(centre([sx, sy]));
        }
      });
      pts.push(dest);
      s.points = pts;
      s.start = tickArrivedAt;
      s.duration = tickMs;
      s.last = c;

      s.root.visible = c.alive;
      const inside = c.location_id ? locById.get(c.location_id)?.is_building : false;
      s.root.alpha = inside ? 0.6 : 1;
      // Children are drawn smaller, by life stage.
      const stage = identities.get(c.id)?.life_stage ?? "adult";
      const size = stage === "infant" ? 0.5 : stage === "child" ? 0.65 : stage === "adolescent" ? 0.85 : 1;
      s.root.scale.set((inside ? 0.8 : 1) * size);
      s.label.visible = showLabels && !inside;

      s.indicator.clear();
      if (c.activity === "sleeping") {
        s.indicator.rect(3, -14, 3, 1).fill(0xc6b7e8).rect(5, -13, 1, 1).fill(0xc6b7e8).rect(3, -12, 3, 1).fill(0xc6b7e8);
      } else {
        const col = ACTIVITY_COLOURS[c.activity];
        if (col !== undefined) s.indicator.rect(-1, -14, 2, 2).fill(col);
      }

      s.ring.clear();
      if (overlay !== "none") {
        let v = 0;
        if (overlay === "hunger") v = c.hunger / 100;
        else if (overlay === "social") v = c.social / 100;
        else if (overlay === "energy") v = 1 - c.energy / 100;
        else if (overlay === "wealth") v = 1 - Math.min(1, c.balance / 3000);
        s.ring.ellipse(0, 6, 5.5, 2.4).fill({ color: lerpColour(0x6fbf73, 0xd9534f, v), alpha: 0.85 });
      }
    }
    for (const [id, s] of sprites.current) {
      if (!ids.has(id)) {
        s.root.destroy();
        sprites.current.delete(id);
      }
    }
  }, [citizens, identities, summary, tickArrivedAt, ticksInUpdate, trails, overlay, showLabels, world, locations, ready]);

  return <div ref={host} className="absolute inset-0 touch-none select-none" />;
}
