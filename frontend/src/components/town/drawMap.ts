// Draws the static town (terrain and buildings) from the engine's grid and
// locations. All art is procedural: a small palette plus a deterministic
// per-tile hash for texture, so the same town always looks the same.

import { Graphics } from "pixi.js";
import type { Location } from "@/lib/types";

export interface MapData {
  width: number;
  height: number;
  rows: string[];
  locations: Location[];
}

export const TILE = 16;
const PX = 4; // one "pixel" of the pixel-art grid, in world units

export function hash(x: number, y: number, salt = 0): number {
  let h = (x * 374761393 + y * 668265263 + salt * 1442695041) | 0;
  h = Math.imul(h ^ (h >>> 13), 1274126177);
  return ((h ^ (h >>> 16)) >>> 0) / 4294967295;
}

function pick<T>(items: readonly T[], r: number): T {
  return items[Math.min(items.length - 1, Math.floor(r * items.length))] as T;
}

const GRASS = [0x4b663c, 0x506c40, 0x486139] as const;
const GRASS_SPECK = [0x5f7d48, 0x3f5734, 0x67844c] as const;
const ROAD = 0x6a6253;
const ROAD_SPECK = [0x756c5c, 0x5f584a] as const;
const PAVING = 0x857f72;
const PAVING_LINE = 0x766f63;
const SOIL = 0x5b4631;
const CROP = [0x7b8a3c, 0x8c9b45] as const;
const WOOD = [0x3a4f31, 0x3f5535, 0x364a2e] as const;
const PARK = [0x587a44, 0x5d7f48] as const;
const FLOWERS = [0xd8c37a, 0xc77d73, 0xb9a6d3, 0xe6e0d0] as const;
const WATER = 0x3d6275;
const WATER_HI = 0x5a8297;

function speckle(g: Graphics, tx: number, ty: number, colors: readonly number[], density: number, salt: number) {
  for (let py = 0; py < TILE / PX; py++) {
    for (let px = 0; px < TILE / PX; px++) {
      const r = hash(tx * 4 + px, ty * 4 + py, salt);
      if (r < density) {
        g.rect(tx * TILE + px * PX, ty * TILE + py * PX, PX, PX).fill(pick(colors, r / density));
      }
    }
  }
}

function drawTile(g: Graphics, t: string, x: number, y: number, rows: string[]) {
  const X = x * TILE;
  const Y = y * TILE;
  const r = hash(x, y);
  switch (t) {
    case "r": {
      g.rect(X, Y, TILE, TILE).fill(ROAD);
      speckle(g, x, y, ROAD_SPECK, 0.25, 3);
      // Darker kerb where the road meets something else.
      const edge = (dx: number, dy: number) => rows[y + dy]?.[x + dx] !== "r";
      if (edge(0, -1)) g.rect(X, Y, TILE, 1).fill({ color: 0x4a4438, alpha: 0.8 });
      if (edge(0, 1)) g.rect(X, Y + TILE - 1, TILE, 1).fill({ color: 0x4a4438, alpha: 0.8 });
      if (edge(-1, 0)) g.rect(X, Y, 1, TILE).fill({ color: 0x4a4438, alpha: 0.8 });
      if (edge(1, 0)) g.rect(X + TILE - 1, Y, 1, TILE).fill({ color: 0x4a4438, alpha: 0.8 });
      break;
    }
    case "s":
      g.rect(X, Y, TILE, TILE).fill(PAVING);
      g.rect(X, Y, TILE, 1).fill(PAVING_LINE);
      g.rect(X + ((y % 2) * TILE) / 2, Y, 1, TILE).fill(PAVING_LINE);
      if (r < 0.15) g.rect(X + 6, Y + 6, PX, PX).fill(0x938c7f);
      break;
    case "f":
      g.rect(X, Y, TILE, TILE).fill(SOIL);
      for (let i = 0; i < 4; i++) {
        g.rect(X, Y + i * PX + 1, TILE, 2).fill(pick(CROP, hash(x, y + i, 7)));
      }
      break;
    case "w":
      g.rect(X, Y, TILE, TILE).fill(pick(WOOD, r));
      speckle(g, x, y, [0x2f4128, 0x4b6340], 0.2, 5);
      break;
    case "p":
      g.rect(X, Y, TILE, TILE).fill(pick(PARK, r));
      speckle(g, x, y, FLOWERS, 0.06, 11);
      break;
    case "t": {
      const ground = rows[y]?.[x - 1] === "w" || rows[y]?.[x + 1] === "w" ? pick(WOOD, r) : pick(PARK, r);
      g.rect(X, Y, TILE, TILE).fill(ground);
      g.ellipse(X + 8, Y + 13, 6, 2.5).fill({ color: 0x000000, alpha: 0.25 });
      g.rect(X + 7, Y + 9, 2, 5).fill(0x4a3624);
      g.circle(X + 8, Y + 7, 6.5).fill(0x2c4528);
      g.circle(X + 6, Y + 5, 3.5).fill(0x3d5c33);
      g.rect(X + 9, Y + 3, PX / 2, PX / 2).fill(0x4f7240);
      break;
    }
    case "a":
      g.rect(X, Y, TILE, TILE).fill(WATER);
      if (r < 0.5) g.rect(X + 3, Y + 5, 6, 1).fill(WATER_HI);
      if (r > 0.3) g.rect(X + 8, Y + 11, 5, 1).fill(WATER_HI);
      break;
    case "b":
    case "e":
      g.rect(X, Y, TILE, TILE).fill(pick(GRASS, r));
      break;
    default:
      g.rect(X, Y, TILE, TILE).fill(pick(GRASS, r));
      speckle(g, x, y, GRASS_SPECK, 0.18, 1);
  }
}

const ROOFS = [0x8a4b3d, 0x5b6a78, 0x7a5c3b, 0x6a4f62, 0x4f6a58, 0x806a4a] as const;

function drawHouse(g: Graphics, loc: Location) {
  const X = loc.x * TILE;
  const Y = loc.y * TILE;
  const W = loc.width * TILE;
  const H = loc.height * TILE;
  const roof = pick(ROOFS, hash(loc.x, loc.y, 21));
  const doorBottom = loc.entrance[1] === loc.y + loc.height - 1;
  g.rect(X + 2, Y + 4, W - 4, H - 4).fill({ color: 0x000000, alpha: 0.25 }); // shadow
  // Walls on the door side, roof on the rest.
  const wallH = 14;
  const wallY = doorBottom ? Y + H - wallH - 2 : Y + 2;
  const roofY = doorBottom ? Y + 1 : Y + wallH + 2;
  g.rect(X + 1, roofY, W - 2, H - wallH - 3).fill(roof);
  for (let i = 0; i < (H - wallH - 3) / PX; i++) {
    g.rect(X + 1, roofY + i * PX, W - 2, 1).fill({ color: 0x000000, alpha: 0.18 });
  }
  g.rect(X + 1, roofY + (H - wallH - 3) / 2 - 1, W - 2, 2).fill({ color: 0xffffff, alpha: 0.12 });
  g.rect(X + 2, wallY, W - 4, wallH).fill(0xb8a98d);
  g.rect(X + 2, wallY + wallH - 2, W - 4, 2).fill(0x8f8169);
  // Windows.
  g.rect(X + 6, wallY + 4, 6, 5).fill(0x3c4a52);
  g.rect(X + W - 12, wallY + 4, 6, 5).fill(0x3c4a52);
  // Door.
  const dx = loc.entrance[0] * TILE + 5;
  g.rect(dx, wallY + 3, 6, wallH - 3).fill(0x5a3d28);
  g.rect(dx + 4, wallY + 8, 1, 1).fill(0xd8c37a);
}

function drawShop(g: Graphics, loc: Location, kind: "grocery" | "workshop" | "farm") {
  const X = loc.x * TILE;
  const Y = loc.y * TILE;
  const W = loc.width * TILE;
  const H = loc.height * TILE;
  const palette = {
    grocery: { wall: 0xc7b796, roof: 0x5b6b5a, trim: 0x8f8169 },
    workshop: { wall: 0x8b7559, roof: 0x45474d, trim: 0x5e4f3b },
    farm: { wall: 0x8a3c2f, roof: 0x5a2a22, trim: 0xe0d6c2 },
  }[kind];
  g.rect(X + 3, Y + 5, W - 4, H - 4).fill({ color: 0x000000, alpha: 0.28 });
  const doorTop = loc.entrance[1] === loc.y;
  const wallH = 22;
  const wallY = doorTop ? Y + H - wallH - 1 : Y + 1;
  if (kind === "farm") {
    // Barn: big gabled roof with a door on the west wall.
    g.rect(X + 1, Y + 1, W - 2, H - 2).fill(palette.wall);
    g.rect(X + 1, Y + 1, W - 2, H / 2).fill(palette.roof);
    for (let i = 0; i < W / 8; i++) g.rect(X + 1 + i * 8, Y + H / 2, 1, H / 2 - 1).fill({ color: 0x000000, alpha: 0.2 });
    g.rect(X + 1, Y + H / 2, W - 2, 2).fill(palette.trim);
    const ey = loc.entrance[1] * TILE;
    g.rect(X + 1, ey + 2, 6, 12).fill(0x3e2a1d);
    g.rect(X + 1, ey + 2, 6, 1).fill(palette.trim);
    return;
  }
  // Roof (back) and wall (front, facing the street).
  if (doorTop) {
    g.rect(X + 1, Y + 1, W - 2, H - 2).fill(palette.roof);
    for (let i = 0; i < H / PX; i++) g.rect(X + 1, Y + 1 + i * PX, W - 2, 1).fill({ color: 0x000000, alpha: 0.15 });
    g.rect(X + 2, Y + 1, W - 4, wallH - 6).fill(palette.wall);
  } else {
    g.rect(X + 1, Y + 1, W - 2, H - 2).fill(palette.roof);
    g.rect(X + 2, wallY, W - 4, wallH).fill(palette.wall);
  }
  const frontY = doorTop ? Y + 1 : wallY;
  if (kind === "grocery") {
    // Striped awning above the shopfront.
    for (let i = 0; i < (W - 4) / 6; i++) {
      g.rect(X + 2 + i * 6, frontY + 9, 6, 4).fill(i % 2 ? 0xe6dcc2 : 0xa4553f);
    }
    g.rect(X + 6, frontY + 2, 10, 5).fill(0x3c4a52);
    g.rect(X + W - 16, frontY + 2, 10, 5).fill(0x3c4a52);
    // Crates of produce.
    g.rect(X + 4, frontY + 13, 5, 3).fill(0x7b8a3c);
    g.rect(X + W - 9, frontY + 13, 5, 3).fill(0xc77d4a);
  } else {
    // Workshop: log pile and sawdust.
    g.rect(X + W - 18, frontY + 4, 14, 3).fill(0x6a4a2c);
    g.rect(X + W - 16, frontY + 1, 10, 3).fill(0x7a5634);
    g.circle(X + W - 17, frontY + 5.5, 1.5).fill(0xb08a5a);
    g.rect(X + 6, frontY + 3, 8, 5).fill(0x2f3338);
  }
  const dx = loc.entrance[0] * TILE + 4;
  g.rect(dx, frontY + 2, 8, 12).fill(0x4e3524);
}

function drawSquare(g: Graphics, loc: Location) {
  const [cx, cy] = loc.entrance;
  const X = cx * TILE;
  const Y = cy * TILE;
  // Notice board on two posts.
  g.ellipse(X + 8, Y + 14, 8, 2).fill({ color: 0x000000, alpha: 0.25 });
  g.rect(X + 2, Y + 6, 1, 8).fill(0x4a3624);
  g.rect(X + 13, Y + 6, 1, 8).fill(0x4a3624);
  g.rect(X, Y, 16, 8).fill(0x6b4f35);
  g.rect(X + 2, Y + 2, 4, 3).fill(0xe6e0d0);
  g.rect(X + 7, Y + 1, 3, 4).fill(0xd8c37a);
  g.rect(X + 11, Y + 2, 3, 3).fill(0xe6e0d0);
}

function drawLot(g: Graphics, loc: Location) {
  // Empty building land: a fenced, mown plot with a "for sale" post.
  const X = loc.x * TILE;
  const Y = loc.y * TILE;
  const W = loc.width * TILE;
  const H = loc.height * TILE;
  g.rect(X + 2, Y + 2, W - 4, H - 4).fill({ color: 0x5f7d48, alpha: 0.35 });
  for (let i = 0; i < W / 8; i++) {
    g.rect(X + 2 + i * 8, Y + 2, 2, 1).fill(0x8f8169);
    g.rect(X + 2 + i * 8, Y + H - 3, 2, 1).fill(0x8f8169);
  }
  for (let i = 0; i < H / 8; i++) {
    g.rect(X + 2, Y + 2 + i * 8, 1, 2).fill(0x8f8169);
    g.rect(X + W - 3, Y + 2 + i * 8, 1, 2).fill(0x8f8169);
  }
  const [ex, ey] = loc.entrance;
  g.rect(ex * TILE + 7, ey * TILE + 3, 1, 10).fill(0x4a3624);
  g.rect(ex * TILE + 3, ey * TILE + 2, 9, 5).fill(0xe6e0d0);
}

function drawSmallPremises(g: Graphics, loc: Location, kind: "grocery" | "workshop" | "farm" | "vacant") {
  // A citizen-built shop on a 3x3 plot, drawn like a house with a shopfront.
  const X = loc.x * TILE;
  const Y = loc.y * TILE;
  const W = loc.width * TILE;
  const H = loc.height * TILE;
  const palette = {
    grocery: { wall: 0xc7b796, roof: 0x5b6b5a, sign: 0xa4553f },
    workshop: { wall: 0x8b7559, roof: 0x45474d, sign: 0x6a4a2c },
    farm: { wall: 0xa88f63, roof: 0x5a2a22, sign: 0x7b8a3c },
    vacant: { wall: 0x7d776c, roof: 0x4a4640, sign: 0x3c3a36 },
  }[kind];
  const doorBottom = loc.entrance[1] === loc.y + loc.height - 1;
  g.rect(X + 2, Y + 4, W - 4, H - 4).fill({ color: 0x000000, alpha: 0.25 });
  const wallH = 18;
  const wallY = doorBottom ? Y + H - wallH - 2 : Y + 2;
  const roofY = doorBottom ? Y + 1 : Y + wallH + 2;
  g.rect(X + 1, roofY, W - 2, H - wallH - 3).fill(palette.roof);
  for (let i = 0; i < (H - wallH - 3) / PX; i++) {
    g.rect(X + 1, roofY + i * PX, W - 2, 1).fill({ color: 0x000000, alpha: 0.18 });
  }
  g.rect(X + 2, wallY, W - 4, wallH).fill(palette.wall);
  if (kind === "vacant") {
    // Boarded windows.
    g.rect(X + 5, wallY + 4, 9, 6).fill(0x6b5a44);
    g.rect(X + W - 14, wallY + 4, 9, 6).fill(0x6b5a44);
    g.rect(X + 5, wallY + 6, 9, 1).fill(0x4a3d2d);
    g.rect(X + W - 14, wallY + 6, 9, 1).fill(0x4a3d2d);
  } else {
    // Sign board and a shop window.
    g.rect(X + 4, wallY + 1, W - 8, 3).fill(palette.sign);
    g.rect(X + 5, wallY + 6, 9, 6).fill(0x3c4a52);
    g.rect(X + W - 14, wallY + 6, 9, 6).fill(0x3c4a52);
    if (kind === "grocery") {
      g.rect(X + 5, wallY + 13, 4, 3).fill(0x7b8a3c);
      g.rect(X + W - 9, wallY + 13, 4, 3).fill(0xc77d4a);
    } else if (kind === "farm") {
      // Vegetable beds beside the shop.
      g.rect(X + 4, roofY + 3, 3, H - wallH - 9).fill(0x7b8a3c);
    } else {
      g.rect(X + W - 12, wallY + 13, 8, 2).fill(0x7a5634);
    }
  }
  const dx = loc.entrance[0] * TILE + 5;
  g.rect(dx, wallY + 5, 6, wallH - 5).fill(kind === "vacant" ? 0x3e352b : 0x5a3d28);
}

/** The town jail: grey stone, a flat roof and bars before the windows. */
function drawJail(g: Graphics, loc: Location) {
  const X = loc.x * TILE;
  const Y = loc.y * TILE;
  const W = loc.width * TILE;
  const H = loc.height * TILE;
  const doorBottom = loc.entrance[1] === loc.y + loc.height - 1;
  g.rect(X + 2, Y + 4, W - 4, H - 4).fill({ color: 0x000000, alpha: 0.25 });
  const wallH = 20;
  const wallY = doorBottom ? Y + H - wallH - 2 : Y + 2;
  const roofY = doorBottom ? Y + 1 : Y + wallH + 2;
  g.rect(X + 1, roofY, W - 2, H - wallH - 3).fill(0x55585c);
  g.rect(X + 4, roofY + 3, W - 8, H - wallH - 9).fill(0x484b4f);
  g.rect(X + 2, wallY, W - 4, wallH).fill(0x8a8b8a);
  // Courses of stone.
  for (let i = 1; i < wallH / 5; i++) {
    g.rect(X + 2, wallY + i * 5, W - 4, 1).fill({ color: 0x000000, alpha: 0.15 });
  }
  for (const x of [X + 5, X + W - 14]) {
    g.rect(x, wallY + 5, 9, 7).fill(0x23272b);
    for (let i = 1; i < 9; i += 3) g.rect(x + i, wallY + 5, 1, 7).fill(0xb9bdc0);
  }
  g.rect(loc.entrance[0] * TILE + 5, wallY + 6, 6, wallH - 6).fill(0x34383c);
}

export function drawMap(g: Graphics, world: MapData) {
  const { rows } = world;
  for (let y = 0; y < world.height; y++) {
    const row = rows[y] ?? "";
    for (let x = 0; x < world.width; x++) {
      drawTile(g, row[x] ?? "g", x, y, rows);
    }
  }
  for (const loc of world.locations) {
    if (loc.kind === "house") drawHouse(g, loc);
    else if (loc.kind === "lot") drawLot(g, loc);
    else if (loc.kind === "vacant") drawSmallPremises(g, loc, "vacant");
    else if (loc.kind === "jail") drawJail(g, loc);
    else if (loc.kind === "grocery" || loc.kind === "workshop" || loc.kind === "farm") {
      // Citizen-built premises sit on a house-sized plot.
      if (loc.width <= 3) drawSmallPremises(g, loc, loc.kind);
      else drawShop(g, loc, loc.kind);
    } else if (loc.kind === "square") drawSquare(g, loc);
  }
}
