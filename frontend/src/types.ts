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
  team_match?: { id: number; number: number; status: string; protocol: string } | null;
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
  team_id?: number | null;
}

// ---------------------------------------------------------------------------
// 团体赛
// ---------------------------------------------------------------------------

export interface TeamPlayer {
  id: number;
  team_id: number;
  code: string;
  name: string;
  seed: number;
  approved: boolean;
  approved_by: string | null;
}

export interface TeamInfo {
  id: number;
  code: string;
  name: string;
  color: string;
  captain_username: string;
  approved_count: number;
  players: TeamPlayer[];
}

export interface LineupSlot {
  board: number;
  player: TeamPlayer | null;
}

export interface LineupView {
  team_id: number;
  visible: boolean;
  reason: string;
  status?: string;
  revision?: number;
  was_public?: boolean;
  valid?: boolean;
  invalid_reason?: string;
  submitted_at?: string | null;
  submitted_by?: string | null;
  boards?: LineupSlot[];
  substitute?: TeamPlayer | null;
}

export interface TeamBoard {
  id: number;
  board_no: number;
  team_a_player: { id: number; code: string; name: string };
  team_b_player: { id: number; code: string; name: string };
  status: string;
  result: string | null;
  result_source: string | null;
  substitutions: {
    old_player_id: number;
    new_player_id: number;
    reason: string;
    requested_by: string;
    confirmed_by: string;
    at: string;
  }[];
  confirmed_at: string | null;
}

export interface Notice {
  ts: string;
  to_team_id: number;
  kind: string;
  text: string;
}

export interface TeamResult {
  a_score: number;
  b_score: number;
  outcome: string;
  team_a: string;
  team_b: string;
}

export interface TeamMatch {
  id: number;
  number: number;
  status: string;
  protocol: string;
  first_team_id: number | null;
  revealed_at: string | null;
  teams: { a: TeamInfo; b: TeamInfo };
  protocol_acceptances: Record<string, { protocol: string; first_team_id: number | null; accepted_by: string; at: string } | null>;
  both_accepted: boolean;
  viewer_team_id: number | null;
  lineups: Record<string, LineupView>;
  sequential_ack: {
    required: boolean;
    valid: boolean;
    first_revision: number;
    recorded: { revision: number; at: string } | null;
  };
  boards: TeamBoard[];
  board_summary: { total: number; confirmed: number; pending: number };
  team_result: TeamResult | null;
  pending_message: string | null;
  notices: Notice[];
}

export interface TeamStandingRow {
  rank: number;
  team: { id: number; code: string; name: string; color: string };
  played: number;
  points: number;
  won: number;
  drawn: number;
  lost: number;
}

export interface SubstitutionRow {
  id: number;
  team_id: number;
  board_no: number;
  old_player: string | null;
  new_player: string | null;
  reason: string;
  status: string;
  requested_by: string;
  decided_by: string | null;
}
