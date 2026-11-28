import { useCallback, useEffect, useState } from "react";
import { api, post } from "../api";
import type { BreakdownItem, CurrentRound, Game, Player, StandingRow } from "../types";
import { fmt, GAME_STATUS, RESULT_LABEL, ROUND_STATUS } from "../ui";

export default function ConfirmPage() {
  const [players, setPlayers] = useState<Player[]>([]);
  const [selected, setSelected] = useState<number | null>(null);
  const [current, setCurrent] = useState<CurrentRound | null>(null);
  const [games, setGames] = useState<Game[]>([]);
  const [breakdown, setBreakdown] = useState<BreakdownItem[]>([]);
  const [myRank, setMyRank] = useState<StandingRow | null>(null);
  const [msg, setMsg] = useState<{ text: string; err: boolean } | null>(null);

  const reload = useCallback(async () => {
    const [ps, cur, st] = await Promise.all([
      api<Player[]>("/players"),
      api<CurrentRound>("/rounds/current"),
      api<StandingRow[]>("/standings"),
    ]);
    setPlayers(ps);
    setCurrent(cur);
    const gs = await api<Game[]>(`/games?round_id=${cur.round.id}`);
    setGames(gs.filter((g) => g.status !== "draft"));
    if (selected !== null) {
      const detail = await api<{ breakdown: BreakdownItem[] }>(`/players/${selected}`);
      setBreakdown(detail.breakdown);
      setMyRank(st.find((r) => r.player.id === selected) ?? null);
    }
  }, [selected]);

  useEffect(() => {
    reload().catch(() => undefined);
  }, [reload]);

  const run = async (fn: () => Promise<unknown>, okText: string) => {
    setMsg(null);
    try {
      await fn();
      setMsg({ text: okText, err: false });
      await reload();
    } catch (e) {
      setMsg({ text: e instanceof Error ? e.message : "操作失败", err: true });
    }
  };

  const me = players.find((p) => p.id === selected) ?? null;
  const myGame = games.find(
    (g) => !g.is_bye && (g.player1?.id === selected || g.player2?.id === selected),
  );
  const myBye = games.find((g) => g.is_bye && g.player1?.id === selected);
  const present = current?.attendance.some((a) => a.player_id === selected);
  const iAmP1 = myGame?.player1?.id === selected;
  const myConfirmed = myGame ? (iAmP1 ? myGame.p1_confirmed : myGame.p2_confirmed) : false;
  const opponent = myGame ? (iAmP1 ? myGame.player2 : myGame.player1) : null;

  const myResultChoices = () => {
    if (!myGame) return [];
    return [
      { label: "我胜", result: iAmP1 ? "p1_win" : "p2_win" },
      { label: "和棋", result: "draw" },
      { label: "我负", result: iAmP1 ? "p2_win" : "p1_win" },
    ];
  };

  return (
    <div>
      <div className="panel">
        <h2>选手确认（免登录，选择本人即可操作）</h2>
        <p className="hint">
          发布后请确认本轮对手；开赛后可报分。结果在双方一致或裁判长裁定后才计分。
        </p>
        <div className="player-picker">
          {players.map((p) => (
            <button key={p.id}
              className={selected === p.id ? "active" : ""}
              onClick={() => setSelected(p.id)}>
              {p.name}
            </button>
          ))}
        </div>
        {msg && <div className={msg.err ? "message err" : "message"}>{msg.text}</div>}
      </div>

      {me && current && (
        <div className="panel">
          <h2>
            {me.name}（{me.code} · {me.club} · 种子{me.seed}）
            <span className="badge blue" style={{ marginLeft: 8 }}>
              第{current.round.number}轮 · {ROUND_STATUS[current.round.status]}
            </span>
          </h2>

          {current.round.status === "preparing" && (
            <div className="assignment">本轮尚未发布对阵，请留意现场公告。</div>
          )}

          {current.round.status !== "preparing" && !present && (
            <div className="assignment">您本轮未登记出席，无对阵安排。</div>
          )}

          {myBye && (
            <div className="assignment">本轮您<strong>轮空</strong>，得 1 分（每人最多一次）。</div>
          )}

          {myGame && opponent && (
            <div className="assignment">
              您本轮在 <strong>台{myGame.table_no}</strong>，对手：
              <strong>{opponent.name}</strong>（{opponent.club} · 种子{opponent.seed}）
              <div style={{ marginTop: 6, fontSize: 13 }}>
                状态：{GAME_STATUS[myGame.status]}；
                我方确认：{myConfirmed ? "✅ 已确认" : "⬜ 未确认"}；
                对方确认：{(iAmP1 ? myGame.p2_confirmed : myGame.p1_confirmed) ? "✅" : "⬜"}
              </div>
              {myGame.result && (
                <div style={{ marginTop: 4, fontSize: 13 }}>
                  已确认结果：{RESULT_LABEL[myGame.result]}
                </div>
              )}
            </div>
          )}

          {myGame && (myGame.status === "pending" || myGame.status === "ready") && !myConfirmed && (
            <button onClick={() => run(() => post(`/games/${myGame.id}/confirm`, { player_id: me.id }), "已确认本轮对手")}>
              确认对手
            </button>
          )}
          {myGame && (myGame.status === "started" || myGame.status === "reported" || myGame.status === "disputed") && (
            <div className="action-group">
              <span className="group-label">报告本局结果：</span>
              {myResultChoices().map((c) => (
                <button key={c.label} className="ghost"
                  onClick={() => run(() => post(`/games/${myGame.id}/player_report`, { player_id: me.id, result: c.result }), "已提交，等待双方一致或裁判长裁定")}>
                  {c.label}
                </button>
              ))}
            </div>
          )}

          <h3>我的积分明细（确认积分 {myRank ? fmt(myRank.points) : "-"}，名次 {myRank?.rank ?? "-"}）</h3>
          <ul className="breakdown">
            {breakdown.map((b, i) => (
              <li key={i} className={b.pending ? "pending" : ""}>
                {b.label}：{b.points === null ? "待确认" : `+${fmt(b.points)}`}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
