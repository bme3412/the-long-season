export type TeamOdds = { team_1: number; team_2: number; team_3?: number; any: number };
export type AwardOdds = Record<string, number | TeamOdds> & { mvp: number; all_nba: TeamOdds };

export type PlayerRow = {
  id: string; slug: string; name: string; team: string; team_name: string; team_color: string; pos: string | null;
  jersey: string | null; country?: string | null; country_code?: string | null; gp: number; mpg: number; ppg: number; rpg: number; apg: number; ts: number | null;
  impact: number; war: number; proj_war: [number, number, number]; awards: AwardOdds; can_miss: number;
  ineligible_65: boolean; injury: { status: string; return_date: string | null } | null; games_left: number; max_gp: number; min: number;
  spg?: number; bpg?: number; gs?: number; stocks100?: number; team_drtg?: number; d_ppg?: number; d_impact?: number;
  bench_share?: number; rookie?: boolean;
  /** Games so far that count for the 65-game rule, and the chance of finishing with 65. */
  gp65?: number; p65?: number | null;
};

export type PlayerRun = { season: number; as_of: string | null; forecast_ts: string; n_sims: number; run_id?: string;
  rating: { lam: number; k_pm: number; prior_poss: number; replacement: number; pts_per_win: number } };

export type PlayerIndex = { run: PlayerRun; players: PlayerRow[] };

export type PlayerDetail = PlayerRow & {
  dob: string | null; height_in: number | null; weight_lb: number | null; draft_year: number | null; draft_pick: number | null;
  experience: number | null; gs: number; spg: number; bpg: number; fg3_pct: number | null; ft_pct: number | null;
  impact_season: number; proj_gp: [number, number, number]; proj_ppg: number;
  percentiles: Record<string, number>; profile: { key: string; label: string; group: string; better: boolean | null }[];
  history: { season: number; impact: number; war: number; gp: number }[];
  comps: { id: string; name: string; season: number; similarity: number; seasons: { season: number; war: number }[] }[];
  game_log: { date: string; opp: string; min: number; pts: number; reb: number; ast: number; pm: number; dnp: boolean }[];
} & Record<string, unknown>;

export type AwardMeta = { label: string; short: string; kind: "single" | "teams" | "select"; teams: number; spots?: number; rules: string[];
  confidence: "normal" | "low"; ids: string[] };
/** `date`: the morning the live table forecasts from; `snapshots`: earlier mornings with a stored table. */
export type AwardsLatest = { run: PlayerRun; awards: Record<string, AwardMeta>; date?: string; snapshots?: string[] };
/** The award tables as they stood on an earlier morning, with the rows they show. */
export type SnapshotRow = Pick<PlayerRow, "id" | "slug" | "name" | "team" | "team_name" | "team_color" | "jersey" | "country" | "country_code"
  | "gp" | "gp65" | "p65" | "mpg" | "ppg" | "rpg" | "apg" | "impact" | "war" | "awards" | "can_miss" | "ineligible_65" | "games_left"
  | "stocks100" | "team_drtg" | "d_ppg" | "d_impact" | "bench_share">;
/** `players`: the rows the tables show that morning; `odds`: everyone else's award odds (missing = under 0.1%). */
export type AwardsSnapshot = { run: PlayerRun; awards: Record<string, AwardMeta>; players: SnapshotRow[]; odds?: Record<string, Partial<AwardOdds>> };
/** Odds if every player stays healthy from here (players already ruled out still miss those games). */
export type AwardsHealthy = { run: PlayerRun; players: Record<string, { awards: AwardOdds; p65: number }> };
export type AwardHistory = { dates: string[]; awards: Record<string, Record<string, { name: string; team: string; values: (number | null)[] }>> };
