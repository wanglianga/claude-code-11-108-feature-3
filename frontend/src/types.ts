export interface Player {
  id: number;
  code: string;
  name: string;
  club: string;
  seed: number;
  carry_in: number;
  points?: number;
}

export interface Meta {
  tournament: { id: number; name: string };
  round: { id: number; number: number; status: string } | null;
  players: number;
  current_round_games: { total: number; confirmed: number };
}

export interface CurrentRound {
  tournament: { id: number; name: string };
  round: {
    id: number;
    number: number;
    status: string;
    approved_label: string | null;
    approved_explanation: string | null;
    cost_diff: number | null;
    cost_club: number | null;
    game_counts: { total: number; bye: number; confirmed: number };
  };
  attendance: { player_id: number; code: string; name: string; club: string }[];
}

export interface Candidate {
  games: [number, number][];
  bye: number | null;
  total_diff: number;
  same_club: number;
  label: string;
  explanation: string;
}

export interface GamePlayer {
  id: number;
  code: string;
  name: string;
  club: string;
  seed: number;
}

export interface Report {
  reporter_type: string;
  result: string;
  reporter_name: string;
  created_at: string;
}

export interface Game {
  id: number;
  round_id: number;
  round_number: number;
  table_no: number;
  is_bye: boolean;
  status: string;
  result: string | null;
  result_source: string | null;
  p1_confirmed: boolean;
  p2_confirmed: boolean;
  player1: GamePlayer | null;
  player2: GamePlayer | null;
  reports: Report[];
  note?: string | null;
}

export interface BreakdownItem {
  kind: string;
  label: string;
  points: number | null;
  round: number | null;
  pending: boolean;
}

export interface StandingRow {
  rank: number;
  player: Player;
  points: number;
  bye_count: number;
  current_table: number | string | null;
  breakdown: BreakdownItem[];
}

export interface AttendanceRow {
  player_id: number;
  status: string;
  code: string;
  name: string;
  club: string;
}

export interface EventRow {
  id: number;
  ts: string;
  actor: string;
  action: string;
  detail: Record<string, unknown>;
}

export interface AuthState {
  token: string;
  role: string;
  name: string;
}
