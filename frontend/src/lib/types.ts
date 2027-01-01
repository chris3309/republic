// Mirrors backend/src/republic/api/schemas.py and the engine models it uses.
// Change both sides together.

export type Tile = [number, number];

/** A view of the town between two ticks. While a slow tick runs it shows the town before that tick. */
export interface FinishedTickView {
  /** Ticks finished when it was taken, like SimulationSummary.tick. */
  as_of_tick: number;
}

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
  /** Slower than `speed` at the moment, for the model to keep up with its questions. */
  held_back: boolean;
  /** The error that stopped the town for good. It can go on from a snapshot. */
  failure: string | null;
}

/** Mirrors `NewTownDefaults`: what the start page suggests for a new town. */
export interface NewTownDefaults {
  population: number;
  min_population: number;
  max_population: number;
  min_founder_age: number;
  max_founder_age: number;
  speed: number;
  /** Simulated minutes in one tick. */
  tick_minutes: number;
  model_share: number;
  minds_wait: boolean;
  /** Whether people can steal. */
  theft: boolean;
  /** Whether two people of the same sex can become partners (they can't have children). */
  same_sex_partners: boolean;
  /** Whether people pass on what they learned. */
  advice: boolean;
  /** Whether a council may pass laws that send thieves to jail, or to their death. */
  jail: boolean;
  executions: boolean;
  /** The provider and model a new town would use, e.g. "mock" or "ollama:llama3.2:3b". */
  cognition_provider: string;
  /** Why that provider cannot be set up on the server, if it can't. */
  cognition_problem: string | null;
}

/** What was picked for one founding citizen of a new town; null is "as drawn". */
export interface ChosenFounder {
  first_name: string | null;
  last_name: string | null;
  age: number | null;
  sex: Sex | null;
}

/** Someone a seed would put into a new town, before anything is picked for them. */
export interface DrawnFounder {
  first_name: string;
  last_name: string;
  age: number;
  sex: Sex;
  /** About what they would be called if the other sex were picked for them. */
  other_first_name: string;
  home: string;
}

/** Starting conditions for government (`government_preset` in the API). */
export type Government = "free" | "forbidden" | "off" | "philosopher_king" | "ruler";

export type LocationKind =
  | "house"
  | "grocery"
  | "farm"
  | "workshop"
  | "park"
  | "square"
  | "wilds"
  | "lot"
  | "vacant"
  | "jail";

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
  sex: Sex;
  life_stage: LifeStage;
  home_id: string;
  appearance: Appearance;
  mind: Mind;
}

/** Who makes a citizen's bigger decisions: the engine's rules or a language model. */
export type Mind = "rules" | "model";

/** How one decision was settled. "cache": an earlier answer of the model. */
export type DecidedBy = "rules" | "model" | "cache" | "fallback";

export type LifeStage = "infant" | "child" | "adolescent" | "adult";

/** Set at founding, arrival or birth. Decides who can have a child with whom, and who carries it. */
export type Sex = "female" | "male";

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
  decided_by: DecidedBy;
}

export type Metrics = Record<string, number>;

/** One house on the housing market (mirrors PropertyView). */
export interface PropertyView {
  house_id: string;
  name: string;
  owner_id: string;
  owner_name: string;
  owner_alive: boolean;
  owner_lives_here: boolean;
  residents: number;
  adults: number;
  capacity: number;
  vacant: boolean;
  rented: boolean;
  /** Agreed rent of the current lease, or the asking rent when not let. */
  rent_per_day: number;
  asking_rent_per_day: number;
  arrears: number;
  missed_payments: number;
  for_sale: boolean;
  asking_price: number;
  value: number;
  sales: number;
}

export interface WorldView {
  simulation: SimulationSummary;
  width: number;
  height: number;
  rows: string[];
  locations: Location[];
  identities: CitizenIdentity[];
  citizens: CitizenView[];
  businesses: BusinessView[];
  properties: PropertyView[];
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

/** One thing to do, in a stretch of one particular day. */
export interface PlanStep {
  kind: string;
  what: string;
  from_tick: number;
  to_tick: number;
  target: string | null;
  status: "planned" | "done" | "missed" | "dropped";
  /** Put off once already. */
  moved: boolean;
}

/** How a citizen means to get closer to a goal over the coming days. */
export interface Plan {
  approach: string;
  description: string;
  made_tick: number;
  until_tick: number;
  start_progress: number;
  steps: PlanStep[];
  /** When they expect to have the money they need, if they can tell. */
  expected_tick: number | null;
  /** Why this approach. */
  factors: Record<string, number>;
  decided_by: DecidedBy;
}

/** What became of an earlier plan for the same goal. */
export interface TriedPlan {
  approach: string;
  description: string;
  made_tick: number;
  ended_tick: number;
  outcome: "worked" | "no_headway" | "not_followed" | "overtaken";
  steps_done: number;
  steps_missed: number;
}

/** Something a citizen has set out to do, kept until reached or given up. */
export interface Goal {
  kind: string;
  description: string;
  /** "short" | "long" */
  horizon: string;
  adopted_tick: number;
  /** 0..1: how much it still matters to them. */
  commitment: number;
  start: number;
  target: number;
  current: number;
  progress: number;
  best_progress: number;
  /** Why they took it on. */
  factors: Record<string, number>;
  status: "active" | "achieved" | "abandoned";
  resolved_tick: number | null;
  plan: Plan | null;
  /** Earlier plans, oldest first. */
  tried: TriedPlan[];
  next_planning_tick: number;
  decided_by: DecidedBy;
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
  // Set if an experiment planted this belief in someone.
  planted: string | null;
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
  decided_by: DecidedBy;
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
  /** She is the one expecting the child. */
  carrying: boolean;
  family_plan: FamilyPlan | null;
}

/** How one person feels about another, and how much the other likes them. */
export interface FamilyTie {
  person_id: string;
  label: "partner" | "former partner" | "family" | "friend" | "rival";
  affinity: number;
  trust: number;
  /** Romantic; 0 outside couples. */
  attachment: number;
  /** Null when the other is dead. */
  their_affinity: number | null;
}

export interface FamilyMember {
  id: string;
  name: string;
  age: number;
  sex: Sex;
  alive: boolean;
  life_stage: LifeStage;
  occupation: string;
  home_name: string;
  /** Sleeping rough at `home_name`. */
  homeless: boolean;
  died_day: number | null;
  partner_id: string | null;
  former_partner_ids: string[];
  parent_ids: string[];
  children_ids: string[];
  /** Founders recorded as family; the exact relation is not known. */
  relative_ids: string[];
  ties: FamilyTie[];
}

export interface CoupleView {
  partner_ids: [string, string];
  status: "together" | "widowed" | "apart";
  /** Simulated day (0-based); only while together. */
  since_day: number | null;
  same_home: boolean;
  children_ids: string[];
  expecting_due_day: number | null;
}

export interface ClosePair {
  person_ids: [string, string];
  /** The first's attachment to the second, then the reverse. */
  attachments: [number, number];
}

export interface FamilyOverview extends FinishedTickView {
  people: FamilyMember[];
  couples: CoupleView[];
  growing_close: ClosePair[];
  /** Both must reach this to become partners. */
  partnership_attachment: number;
  /** Either falling below this ends a partnership. */
  separation_attachment: number;
  relatives: string[][];
}

export interface TermView {
  /** Written by the engine. */
  description: string;
  kind: "deliver" | "attend";
  status: "open" | "kept" | "broken" | "lapsed" | "void";
  owed_by_citizen: boolean;
  /** Whether the debtor meant it; only shown for the citizen's own terms. */
  sincere: boolean | null;
  /** Simulated time of the deadline, for deferred terms. */
  due: string | null;
  place: string | null;
}

export interface AgreementView {
  id: string;
  kind: string;
  description: string;
  outcome: "open" | "kept" | "broken" | "lapsed" | "void";
  made_tick: number;
  proposer: PersonRef;
  parties: PersonRef[];
  terms: TermView[];
}

export interface AgreementList extends FinishedTickView {
  agreements: AgreementView[];
}

export interface PromiseRecord {
  kept: number;
  broken: number;
  /** Mean trust others hold in this citizen. */
  trustworthiness: number;
  /** The Ring of Gyges experiment: broken promises cost them nothing. */
  reputation_immune: boolean;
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
  decided_by: DecidedBy;
}

export interface VentureView {
  decision: VentureDecision | null;
  plan: { day: number; business_kind: string; site_id: string } | null;
  ventures_failed: number;
}

export type Tenure = "owner" | "tenant" | "household" | "homeless";

export interface HousingPlan {
  day: number;
  tenure: Tenure;
  wants_move: boolean;
  move_probability: number;
  move_factors: Record<string, number>;
  options: Record<string, number>;
  choice: string | null;
  outcome: string | null;
  wants_investment: boolean;
  invest_probability: number;
  invest_factors: Record<string, number>;
  decided_by: DecidedBy;
}

export interface HousingView {
  /** null when the housing market is off. */
  tenure: Tenure | null;
  home_name: string;
  landlord: PersonRef | null;
  house_rent_per_day: number;
  rent_share_per_day: number;
  arrears: number;
  missed_payments: number;
  next_rent_day: number | null;
  owned: PropertyView[];
  plan: HousingPlan | null;
}

/** How something they did turned out. */
export interface Experience {
  topic: string;
  about: string | null;
  tick: number;
  /** -1 (a waste of time) to 1 (as good as it gets); 0 is what anyone would expect. */
  outcome: number;
  text: string;
}

/** What experience taught a citizen about one thing, or about all things of a kind. */
export interface Insight {
  topic: string;
  about: string | null;
  general: boolean;
  text: string;
  /** -1..1: how well it tends to go. */
  value: number;
  evidence: number;
  /** Experiences behind it so far. */
  times: number;
  formed_tick: number;
  revised_tick: number;
  /** The latest of those experiences, oldest first. */
  because: string[];
  /** 0..1: how sure they are of it. */
  confidence: number;
  /** Worded by a model mind instead of the engine. Untrusted text. */
  own_words: boolean;
  /** Of `evidence`, how much rests on what others told them. */
  heard: number;
  /** Who told them (citizen ids), with the tick they last did; earliest first. */
  advisers: Record<string, number>;
  /** Everyone whose word is part of `heard`, at first or second hand (citizen ids). */
  sources: string[];
  /** 0 when it rests on any experience of their own; else how many people it passed through. */
  hops: number;
  /** Names of the people who told them, latest last. */
  told_by: string[];
}

/** One time a citizen thought things over. */
export interface Reflection {
  tick: number;
  considered: number;
  /** What they had not thought before. */
  conclusions: string[];
  decided_by: DecidedBy;
}

export interface DayItem {
  kind: string;
  target: string | null;
  what: string;
  from_tick: number;
  to_tick: number;
  done: boolean;
}

export interface DayPlan {
  day: number;
  made_tick: number;
  items: DayItem[];
  /** The model's own sentence. Untrusted text. */
  why: string;
}

/** A question put to a citizen's model mind, and how it was settled. */
export interface MindDecision {
  tick: number;
  asked_tick: number;
  kind: string;
  question: string;
  choice: string;
  decided_by: DecidedBy;
  /** Why the rules stood in for the model. */
  reason: string | null;
  why: string;
  latency_ms: number;
}

/** Everyone with the same kind of mind, the dead included. */
export interface MindGroup {
  mind: Mind;
  people: number;
  outcomes: Record<string, number>;
}

export interface QueueKind {
  kind: string;
  label: string;
  waiting: number;
  asked: number;
  calls: number;
  model: number;
  cache: number;
  late: number;
  /** Times the rules stood in, by reason (late ones included). */
  fallback: Record<string, number>;
  mean_latency_ms: number;
}

export interface MindsView extends FinishedTickView {
  in_use: boolean;
  /** Whether ticks wait for the model's answers. */
  waits: boolean;
  groups: MindGroup[];
  waiting: number;
  asked: number;
  done: number;
  late: number;
  fallbacks: number;
  /** Of the last day: decisions settled, and those the model was too slow for. */
  lately: number;
  lately_too_slow: number;
  kinds: QueueKind[];
  lines: number;
  lines_by_model: number;
}

export interface StoryPersonRef {
  id: string;
  name: string;
  alive: boolean;
}

export type MomentKind =
  | "beginning"
  | "death"
  | "family"
  | "friendship"
  | "home"
  | "work"
  | "business"
  | "council"
  | "promise"
  | "crime"
  | "goal"
  | "lesson"
  | "hardship"
  | "kindness";

/** Something that happened to someone, in the words of the event log. */
export interface Moment {
  seq: number;
  tick: number;
  day: number;
  time: string;
  kind: MomentKind;
  text: string;
  /** Others who were part of it. */
  people: StoryPersonRef[];
  /** The same thing happened more often: how many times in all, and until when. */
  times: number;
  until_day: number | null;
  /** How they remember it, if they still do. */
  remembered: string | null;
  weight: number;
  turning_point: boolean;
}

export interface Timeline {
  /** Oldest first. */
  moments: Moment[];
  /** Smaller moments there was no room for. */
  left_out: number;
}

export interface ImportantPerson {
  person: StoryPersonRef;
  role: string;
  met_day: number | null;
  affinity: number;
  trust: number;
  their_affinity: number | null;
  reasons: string[];
  remembered: string | null;
  weight: number;
}

export interface MoneyFlow {
  reason: string;
  label: string;
  amount: number;
  times: number;
  first_day: number;
  last_day: number;
  /** Who it came from or went to, most first. */
  parties: { id: string; name: string; amount: number }[];
}

export interface DayBalance {
  day: number;
  balance: number;
}

/** Every credit they ever had: `before + total_in - total_out === balance`. */
export interface MoneyTrail {
  balance: number;
  total_in: number;
  total_out: number;
  /** What they had when the record begins. 0 unless part of the record is lost. */
  before: number;
  came_from: MoneyFlow[];
  went_to: MoneyFlow[];
  savings: DayBalance[];
}

export interface StoryLesson {
  text: string;
  /** Worded by their model mind, not by the engine. */
  own_words: boolean;
  value: number;
  confidence: number;
  times: number;
  since_day: number;
}

export interface StoryGoal {
  description: string;
  progress: number;
  since_day: number;
}

/** A short biography, written from the timeline alone. */
export interface StorySummary {
  text: string;
  /** The model that wrote it; "mock" for the rule-based template. */
  written_by: string;
  tick: number;
  day: number;
  /** Nothing has been added to the timeline since. */
  up_to_date: boolean;
}

export interface LifeStory extends FinishedTickView {
  as_of_time: string;
  id: string;
  first_name: string;
  last_name: string;
  age: number;
  sex: Sex;
  life_stage: string;
  appearance: Appearance;
  mind: Mind;
  character: string;
  occupation: string;
  home_name: string;
  alive: boolean;
  died_day: number | null;
  parents: StoryPersonRef[];
  children: StoryPersonRef[];
  timeline: Timeline;
  /** Who mattered most, first. */
  people: ImportantPerson[];
  money: MoneyTrail;
  lessons: StoryLesson[];
  goals: StoryGoal[];
  /** Set if what happened before that day is not on record any more. */
  record_from_day: number | null;
  summary: StorySummary | null;
}

/** Someone people firmly believe did it. */
export interface SuspectView {
  person: PersonRef;
  /** Adults, not counting the accused and the thief. */
  believers: number;
  /** What the engine knows and the believers may not. */
  guilty: boolean;
}

export type TheftOutcome =
  | "unpunished"
  /** There was no law against theft when it happened. */
  | "no_law"
  | "forgiven"
  | "warned"
  | "fined"
  | "jailed"
  /** Sentenced to death, and still waiting. */
  | "condemned"
  /** Sentenced to death, but it was never carried out. */
  | "reprieved"
  | "executed";

/** A theft as the engine recorded it, and what became of it. */
export interface TheftView {
  id: string;
  tick: number;
  /** 0 is the first day. */
  day: number;
  way: "shop" | "home" | "person";
  /** e.g. "3 portions of food". */
  goods: string;
  worth: number;
  /** Null: it is only a rumour, there was no theft. */
  thief: PersonRef | null;
  victim_id: string;
  victim_name: string;
  /** Otherwise it is a shop. */
  victim_is_citizen: boolean;
  seen_by: PersonRef[];
  /** Who saw it on duty. */
  guard: PersonRef | null;
  /** Whether the victim knows. */
  noticed: boolean;
  /** Most believed first. */
  suspects: SuspectView[];
  /** For someone who was both fined and jailed (or worse), the harshest counts. */
  outcome: TheftOutcome;
  /** Not always the thief. */
  punished: PersonRef | null;
  believers_then: number;
  fine: number;
  fine_paid: number;
  jail_days: number;
}

export interface GuardView {
  person: PersonRef;
  since_tick: number;
  paid: number;
}

export interface PrisonerView {
  person: PersonRef;
  /** Simulated times. */
  since: string;
  /** When they are let go, or executed. */
  until: string;
  to_die: boolean;
  /** Of what they were last sentenced for; null: too long ago to say. */
  guilty: boolean | null;
}

/** One citizen and theft: what they did, what was done to them, what others think. */
export interface CrimeRecord {
  thefts: number;
  times_robbed: number;
  fines_paid: number;
  /** People who believe they stole something lately. */
  thought_a_thief_by: number;
  /** Wears the Ring of Gyges. */
  never_named: boolean;
  /** Thefts they were found guilty of, rightly or not. */
  convictions: number;
  jail_terms: number;
  guard: GuardView | null;
  prisoner: PrisonerView | null;
  /** As thief, victim or accused, latest first. */
  recent: TheftView[];
}

export interface CrimeStats {
  thefts: number;
  food_taken: number;
  money_taken: number;
  worth_taken: number;
  detected: number;
  noticed: number;
  wrongly_blamed: number;
  fined: number;
  wrongly_fined: number;
  fines_paid: number;
  forgiven: number;
  warned: number;
  guard_wages: number;
  convicted: number;
  jailed: number;
  wrongly_jailed: number;
  condemned: number;
  executed: number;
  wrongly_executed: number;
  jail_food: number;
  archived: number;
}

export interface CrimeOverview {
  stats: CrimeStats;
  /** The punishments that are law, e.g. "thieves are fined 200 credits". */
  punishments: string[];
  /** How many must be sure of the same person for a punishment. */
  believers_needed: number;
  guards: GuardView[];
  prisoners: PrisonerView[];
  /** Latest first. */
  recent: TheftView[];
}

export interface CitizenDetail extends FinishedTickView {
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
  /** Reached or given up, latest first. */
  past_goals: Goal[];
  /** What weighs most on their choices first. */
  insights: Insight[];
  /** Latest first. */
  reflections: Reflection[];
  /** Not thought over yet, latest first. */
  experiences: Experience[];
  intention: string | null;
  relationships: RelationshipView[];
  memories: Memory[];
  beliefs: Belief[];
  decisions: DecisionRecord[];
  actions: ActionRecord[];
  reputation: number;
  died_tick: number | null;
  family: FamilyView;
  agreements: AgreementView[];
  promises: PromiseRecord;
  owns: BusinessRef[];
  venture: VentureView | null;
  housing: HousingView;
  civic: CivicView | null;
  /** Null where nobody steals. */
  crime: CrimeRecord | null;
  /** e.g. "Leader of the Town Council". */
  roles: string[];
  /** Model minds only: what they mean to do today. */
  day_plan: DayPlan | null;
  /** What the model decided for them, latest first. */
  mind_log: MindDecision[];
  /** Questions the model has not answered yet. */
  minds_waiting: string[];
}

// -- Civic life (backend/src/republic/institutions/) -------------------------

export interface CastVote {
  tick: number;
  title: string;
  /** "yes" | "no" | "abstain" | "decree", or the chosen candidate's id in an election. */
  vote: string;
  support: number;
  factors: Record<string, number>;
}

export interface CivicView {
  day: number;
  supports: boolean;
  probability: number;
  factors: Record<string, number>;
  recent_votes: CastVote[];
  organised_day: number;
  decided_by: DecidedBy;
  /** Model minds: whether they want to be on the council, and what they will propose. */
  joins: boolean | null;
  proposal: string | null;
}

export interface Law {
  id: string;
  rule_type: string;
  params: Record<string, number>;
  title: string;
  enacted_tick: number;
  proposer_id: string | null;
  votes_for: number;
  votes_against: number;
  collected: number;
  paid_out: number;
  repealed_tick: number | null;
}

export interface VoteView {
  tick: number;
  day: number;
  kind: "law" | "repeal" | "election" | "decree";
  title: string;
  proposer: PersonRef | null;
  rule_type: string | null;
  yes: PersonRef[];
  no: PersonRef[];
  abstained: number;
  attendance: number;
  members: number;
  passed: boolean;
  tally: { person: PersonRef; votes: number }[];
  winner: PersonRef | null;
  factors: Record<string, number>;
}

export interface InstitutionView {
  id: string;
  name: string;
  kind: string;
  procedure: "majority" | "decree";
  location_id: string;
  location_name: string;
  founded_tick: number;
  founded_day: number;
  founders: PersonRef[];
  members: PersonRef[];
  leader: PersonRef | null;
  leader_since_tick: number | null;
  next_election_day: number;
  quorum: number;
  treasury: number;
  treasury_food: number;
  laws: Law[];
  repealed: Law[];
  votes: VoteView[];
  meetings_held: number;
  meetings_failed: number;
  records: string[];
}

export interface DriveView {
  id: string;
  kind: string;
  organizer: PersonRef;
  signers: PersonRef[];
  needed: number;
  started_tick: number;
  expires_tick: number;
}

export interface CivicStats {
  drives_started: number;
  drives_lapsed: number;
  institutions_founded: number;
  votes_held: number;
  laws_enacted: number;
  laws_repealed: number;
  taxes_collected: number;
  aid_paid: number;
  food_aid_units: number;
  taxes_today: number;
  aid_today: number;
}

export interface CivicOverview extends FinishedTickView {
  enabled: boolean;
  founding_allowed: boolean;
  ruler_mode: string;
  meeting_minute: number;
  needed_signatures: number;
  institutions: InstitutionView[];
  drives: DriveView[];
  stats: CivicStats;
  rule_types: Record<string, string>;
  /** Null where nobody steals. */
  crime: CrimeOverview | null;
}

export interface RelationshipGraph extends FinishedTickView {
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
      properties: PropertyView[];
      events: SimEvent[];
      metrics: Metrics;
      /** Citizens born this tick or whose age, stage or home changed. */
      identities: CitizenIdentity[];
      /** Sent when the map changed (a business was built or closed). */
      rows: string[] | null;
      locations: Location[] | null;
    }
  | { type: "status"; simulation: SimulationSummary };

export interface RequestTiming {
  id: number;
  tick: number;
  citizen_id: string;
  kind: "decision" | "speech" | "mind" | "biography";
  trigger: string;
  status: "running" | "returned" | "failed" | "timeout";
  elapsed_ms: number;
  tokens_in: number | null;
  tokens_out: number | null;
}

export interface ModelPerformance {
  provider: string;
  active: RequestTiming[];
  recent: RequestTiming[];
  average_ms: number | null;
  p95_ms: number | null;
  failures: number;
}

/** How a list of durations is spread. Zeroes when there are none yet. */
export interface Spread {
  count: number;
  p50_ms: number;
  p95_ms: number;
  max_ms: number;
}

export interface TickTimings extends Spread {
  /** How long the tick now running has taken so far. */
  running_ms: number | null;
}

export interface EndpointTimings {
  endpoint: string;
  response: Spread;
  /** The part spent waiting for a tick to finish. */
  lock_wait: Spread;
}

export interface PerformanceReport extends ModelPerformance {
  /** Ticks finished. */
  tick: number;
  ticks: TickTimings;
  endpoints: EndpointTimings[];
}

/** One version of the town in a preset. The first is the baseline. */
export interface ExperimentArm {
  name: string;
  description: string;
  /** Shorter than this, its last change would never happen. */
  min_days: number;
}

export interface ExperimentPreset {
  name: string;
  title: string;
  question: string;
  description: string;
  population: number;
  days: number;
  seeds: number[];
  arms: ExperimentArm[];
}

export type ExperimentState = "running" | "finished" | "stopped" | "failed";

export interface ExperimentSummary {
  id: string;
  title: string;
  question: string;
  state: ExperimentState;
  population: number;
  days: number;
  seeds: number[];
  arms: string[];
  runs_done: number;
  runs_total: number;
  /** null once finished. */
  elapsed_seconds: number | null;
  finished_at: string | null;
  error: string | null;
}

/** One arm on one seed, done. */
export interface FinishedRun {
  arm: string;
  seed: number;
  population: number;
  runtime_seconds: number;
}

/** A metric on the last day, over the seeds. */
export interface Stat {
  n: number;
  mean: number;
  sd: number;
  min: number;
  max: number;
}

/** Variant minus baseline, seed by seed. */
export interface Difference {
  n: number;
  mean: number;
  se: number | null;
  /** At least twice its standard error, over three or more seeds. */
  clear: boolean;
}

/** The part of `ArmSummary` (experiments/report.py) the page uses. */
export interface ArmSummary {
  arm: string;
  description: string;
  stats: Record<string, Stat>;
  vs_baseline: Record<string, Difference>;
  /** Seed -> first day that differs from the baseline, or null if none does. */
  divergence: Record<string, number | null>;
  /** Metric -> day -> mean over the seeds. */
  trajectory: Record<string, Record<string, number>>;
  interventions: string[];
  invariant_violations: number;
}

/** The part of `Summary` (experiments/report.py) the page uses. */
export interface Comparison {
  description: string;
  baseline: string;
  metrics: string[];
  arms: ArmSummary[];
  /** Best first; empty if the experiment does not rank its arms. */
  ranking: string[];
  rank_by: string[];
  limitations: string[];
}

export interface ExperimentView {
  experiment: ExperimentSummary;
  /** While it runs: the runs that are done. */
  runs: FinishedRun[];
  /** Once finished. */
  comparison: Comparison | null;
  /** Metric -> its name in words. */
  labels: Record<string, string>;
  /** The whole report, as Markdown. */
  report: string | null;
}
