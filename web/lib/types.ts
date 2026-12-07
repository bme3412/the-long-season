export type Team = {
  abbr: string; name: string; location: string; conf: "E" | "W"; div: string; color: string; logo: string;
  w: number; l: number; home: string; away: string; last10: string; pts_diff_pg: number;
  rating: number; rating_pts: number; off: number | null; def: number | null;
  proj_w: number; proj_l: number; win_p10: number; win_p50: number; win_p90: number; win_p025: number; win_p975: number;
  win_hist: number[]; seed_probs: number[];
  p_top6: number; p_playin: number; p_playoffs: number; p_r2: number; p_cf: number; p_finals: number; p_champ: number;
  sos_remaining: number | null; games_remaining: number; injury_pts?: number | null;
  pathways: { round: string; opponents: { abbr: string; p: number }[] }[];
};

export type Upcoming = {
  game_id: string; date: string; start_utc: string; home: string; away: string; note: string | null;
  p_home: number; home_po_if_win: number; home_po_if_loss: number; away_po_if_win: number; away_po_if_loss: number;
  importance: number; champ_swing: number; most_affected: { abbr: string; d_po: number }[];
};

export type Run = {
  run_id: string; model: "elo" | "blend"; model_label: string; model_version: string; forecast_ts: string;
  data_cutoff: string | null; as_of: string | null; replay: boolean; last_completed_date: string;
  season_label: string; n_sims: number; seed: number; sigma_team: number; rating_label: string;
  completed_games: number; remaining_games: number; unresolved_slots: string[][];
  data_quality: { status: string }; mc_se_max: number; duration_s: number;
};

export type Snapshot = { run: Run; teams: Team[]; upcoming: Upcoming[] };

export type History = {
  model: string; dates: string[];
  teams: Record<string, { p_champ: number[]; p_playoffs: number[]; p_finals: number[]; proj_w: number[]; rating: number[]; w: number[]; l: number[] }>;
};

export type Status = {
  published_at: string; last_error: null | { stage: string; at: string; error: string };
  /** Optional stages (player data) that failed or were incomplete in the latest run. */
  warnings?: { stage: string; message: string; at: string }[];
  models: Record<string, { run_id: string; forecast_ts: string; data_cutoff: string; snapshots: string[] }>;
};

export type Injuries = { fetched_at: string; teams: Record<string, { player: string; status: string; injury: string | null; return_date: string | null; date: string }[]> };

export type ModelKey = "blend" | "elo";
export const MODEL_LABEL: Record<ModelKey, string> = { blend: "Adjusted strength", elo: "Elo" };
