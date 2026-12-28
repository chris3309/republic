// Mirrors backend/src/republic/api/schemas.py and the engine models it uses.
// Change both sides together.

export type Tile = [number, number];

export interface SimulationSummary {
  id: string;
  name: string;
  seed: number;
  population: number;
  tick: number;
  time: string;
  day: number;
  running: boolean;
  speed: number;
  tick_minutes: number;
  parent_id: string | null;
  cognition_provider: string;
}

export type LocationKind =
  | "house"
  | "grocery"
  | "farm"
  | "workshop"
  | "park"
  | "square"
  | "wilds"
  | "lot"
  | "vacant";

export interface Location {
  id: string;
  kind: LocationKind;
  name: string;
  x: number;
  y: number;
  width: number;
  height: number;
  entrance: Tile;
  is_building: boolean;
  capacity: number;
  business_id: string | null;
  /** Street address of a building plot (lots and premises built on them). */
  address: string | null;
}

export interface Appearance {
  skin: string;
  hair: string;
  shirt: string;
  pants: string;
}

export interface CitizenIdentity {
  id: string;
  first_name: string;
  last_name: string;
  age: number;
  life_stage: LifeStage;
  home_id: string;
  appearance: Appearance;
}

export type LifeStage = "infant" | "child" | "adolescent" | "adult";

export interface CitizenView {
  id: string;
  x: number;
  y: number;
  activity: string;
  location_id: string | null;
  path: Tile[];
  hunger: number;
  energy: number;
  social: number;
  health: number;
  balance: number;
  food: number;
  employer_id: string | null;
  alive: boolean;
  intention: string | null;
}

export interface BusinessView {
  id: string;
  name: string;
  kind: "grocery" | "farm" | "workshop";
  location_id: string;
  balance: number;
  price: number;
  product: string;
  wage_per_tick: number;
  employees: number;
  max_employees: number;
  open_positions: number;
  stock: Record<string, number>;
  shift_start_minute: number;
  shift_end_minute: number;
  staffed: boolean;
  status: "open" | "closed";
  owner_id: string | null;
  owner_name: string | null;
  founder_name: string | null;
  founded_day: number | null;
  closed_day: number | null;
  closure_reason: string | null;
  capital_invested: number;
  owner_drawn: number;
  arrears: number;
  insolvent_days: number;
  profit_yesterday: number;
  pricing: PricingChoice | null;
}

export interface PricingChoice {
  day: number;
  choice: "hold" | "raise" | "cut" | "undercut";
  old_price: number;
  new_price: number;
  options: Record<string, number>;
  factors: Record<string, number>;
}

export type Metrics = Record<string, number>;

export interface WorldView {
  simulation: SimulationSummary;
  width: number;
  height: number;
  rows: string[];
  locations: Location[];
  identities: CitizenIdentity[];
  citizens: CitizenView[];
  businesses: BusinessView[];
  metrics: Metrics;
}

export interface SimEvent {
  seq: number;
  tick: number;
  time: string;
  type: string;
  category: string;
  message: string;
  actor_ids: string[];
  location_id: string | null;
  data: Record<string, number | string | boolean | null>;
  importance: number;
}

export interface Personality {
  openness: number;
  conscientiousness: number;
  extraversion: number;
  agreeableness: number;
  neuroticism: number;
  ambition: number;
  risk_tolerance: number;
  honesty: number;
  empathy: number;
  patience: number;
  greed: number;
  curiosity: number;
  loyalty: number;
  aggressiveness: number;
  status_desire: number;
}

export interface Needs {
  hunger: number;
  energy: number;
  social: number;
  health: number;
  purpose: number;
}

export interface Goal {
  kind: string;
  description: string;
  priority: number;
  horizon: string;
}

export interface RelationshipView {
  target_id: string;
  name: string;
  label: string;
  familiarity: number;
  affinity: number;
  trust: number;
  their_affinity: number | null;
  interactions: number;
}

export interface Memory {
  id: string;
  tick: number;
  kind: string;
  description: string;
  importance: number;
  emotional_significance: number;
  confidence: number;
  source: string;
  source_citizen_id: string | null;
  associated_citizen_ids: string[];
}

export interface Belief {
  key: string;
  value: number | string | boolean;
  confidence: number;
  source: string;
  source_citizen_id: string | null;
  learned_tick: number;
  origin_tick: number;
  hops: number;
}

export interface CandidateScore {
  kind: string;
  target: string | null;
  utility: number;
  probability: number;
  factors: Record<string, number>;
}

export interface DecisionRecord {
  tick: number;
  tier: number;
  trigger: string;
  chosen: string;
  target: string | null;
  candidates: CandidateScore[];
  top_factors: [string, number][];
  rationale: string | null;
}

export interface ActionRecord {
  tick: number;
  action: string;
  outcome: string;
  detail: string | null;
}

export interface PersonRef {
  id: string;
  name: string;
  age: number;
  alive: boolean;
}

export interface FamilyPlan {
  day: number;
  wants_child: boolean;
  probability: number;
  factors: Record<string, number>;
}

export interface FamilyView {
  life_stage: LifeStage;
  generation: number;
  home_name: string;
  partner: PersonRef | null;
  parents: PersonRef[];
  children: PersonRef[];
  /** Simulated day (0-based) the expected child is due, if expecting. */
  expecting_due_day: number | null;
  family_plan: FamilyPlan | null;
}

export interface BusinessRef {
  id: string;
  name: string;
  open: boolean;
  /** False when they founded it but it passed to someone else or closed. */
  owner: boolean;
}

export interface VentureDecision {
  day: number;
  wants_venture: boolean;
  probability: number;
  business_kind: string;
  site_id: string;
  funds_needed: number;
  factors: Record<string, number>;
}

export interface VentureView {
  decision: VentureDecision | null;
  plan: { day: number; business_kind: string; site_id: string } | null;
  ventures_failed: number;
}

export interface CitizenDetail {
  identity: CitizenIdentity;
  biography: string;
  occupation: string;
  view: CitizenView;
  location_name: string | null;
  personality: Personality;
  needs: Needs;
  emotion: { valence: number; arousal: number };
  balance: number;
  inventory: Record<string, number>;
  income_today: number;
  income_yesterday: number;
  spent_today: number;
  skills: Record<string, number>;
  days_employed: number;
  days_unemployed: number;
  goals: Goal[];
  intention: string | null;
  relationships: RelationshipView[];
  memories: Memory[];
  beliefs: Belief[];
  decisions: DecisionRecord[];
  actions: ActionRecord[];
  reputation: number;
  died_tick: number | null;
  family: FamilyView;
  owns: BusinessRef[];
  venture: VentureView | null;
}

export interface RelationshipGraph {
  nodes: { id: string; name: string; alive: boolean }[];
  edges: { source: string; target: string; affinity: number; familiarity: number; label: string }[];
}

export interface SnapshotInfo {
  id: number;
  tick: number;
  label: string;
}

export type ServerMessage =
  | { type: "hello"; world: WorldView }
  | {
      type: "tick";
      simulation: SimulationSummary;
      citizens: CitizenView[];
      businesses: BusinessView[];
      events: SimEvent[];
      metrics: Metrics;
      /** Citizens born this tick or whose age, stage or home changed. */
      identities: CitizenIdentity[];
      /** Sent when the map changed (a business was built or closed). */
      rows: string[] | null;
      locations: Location[] | null;
    }
  | { type: "status"; simulation: SimulationSummary };
