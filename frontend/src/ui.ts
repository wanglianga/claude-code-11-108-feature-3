export const ROUND_STATUS: Record<string, string> = {
  preparing: "准备中（登记/编排）",
  published: "已发布",
  completed: "已完成",
};

export const GAME_STATUS: Record<string, string> = {
  draft: "草稿（未发布）",
  pending: "待选手确认",
  ready: "待开赛",
  started: "已开赛（已锁局）",
  reported: "结果待确认",
  disputed: "报分冲突·待裁定",
  confirmed: "已确认",
};

export const RESULT_LABEL: Record<string, string> = {
  p1_win: "先列方胜",
  draw: "和棋",
  p2_win: "后列方胜",
};

export const REPORTER_LABEL: Record<string, string> = {
  player1: "先列方选手",
  player2: "后列方选手",
  referee: "现场裁判",
};

export const SOURCE_LABEL: Record<string, string> = {
  players_agreed: "双方一致",
  chief_ruling: "裁判长裁定",
  chief_corrected: "裁判长更正",
  bye: "轮空",
};

export function fmt(n: number | null | undefined): string {
  if (n === null || n === undefined) return "-";
  return Number.isInteger(n) ? String(n) : n.toFixed(1);
}
