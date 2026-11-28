import { useCallback, useEffect, useState } from "react";
import { api, post } from "../api";
import type { AuthState, CurrentRound, Game } from "../types";
import { GAME_STATUS, REPORTER_LABEL, RESULT_LABEL, ROUND_STATUS, SOURCE_LABEL } from "../ui";

interface Props {
  auth: AuthState | null;
  onChanged: () => void;
}

function ResultButtons({
  game, label, onPick, disabled,
}: { game: Game; label: string; onPick: (result: string) => void; disabled: boolean }) {
  return (
    <div className="action-group">
      <span className="group-label">{label}：</span>
      <button className="small ghost" disabled={disabled}
        onClick={() => onPick("p1_win")}>{game.player1?.name} 胜</button>
      <button className="small ghost" disabled={disabled}
        onClick={() => onPick("draw")}>和棋</button>
      <button className="small ghost" disabled={disabled}
        onClick={() => onPick("p2_win")}>{game.player2?.name} 胜</button>
    </div>
  );
}

export default function GamesPage({ auth, onChanged }: Props) {
  const [current, setCurrent] = useState<CurrentRound | null>(null);
  const [games, setGames] = useState<Game[]>([]);
  const [msg, setMsg] = useState<{ text: string; err: boolean } | null>(null);

  const staff = auth !== null;
  const chief = auth?.role === "chief";

  const reload = useCallback(async () => {
    const cur = await api<CurrentRound>("/rounds/current");
    setCurrent(cur);
    const gs = await api<Game[]>(`/games?round_id=${cur.round.id}`);
    setGames(gs.filter((g) => g.status !== "draft"));
  }, []);

  useEffect(() => {
    reload().catch(() => undefined);
  }, [reload]);

  const run = async (fn: () => Promise<unknown>, okText: string) => {
    setMsg(null);
    try {
      await fn();
      setMsg({ text: okText, err: false });
      await reload();
      onChanged();
    } catch (e) {
      setMsg({ text: e instanceof Error ? e.message : "操作失败", err: true });
    }
  };

  const start = (g: Game) =>
    run(() => post(`/games/${g.id}/start`), `台${g.table_no} 已开赛并锁局`);

  const refereeReport = async (g: Game, result: string) => {
    setMsg(null);
    try {
      const r = await post<Game & { note?: string }>(`/games/${g.id}/referee_report`, { result });
      setMsg({
        text: r.note || `台${g.table_no} 结果已记录（待双方一致或裁判长裁定）`,
        err: false,
      });
      await reload();
      onChanged();
    } catch (e) {
      setMsg({ text: e instanceof Error ? e.message : "操作失败", err: true });
    }
  };

  const rule = (g: Game, result: string) => {
    const reason = window.prompt("裁定理由（必填）", "现场核实");
    if (reason === null) return;
    run(() => post(`/games/${g.id}/rule`, { result, reason }), `台${g.table_no} 已裁定计分`);
  };

  const correct = (g: Game, result: string) => {
    const reason = window.prompt(
      `更正理由（必填）。原结果：${g.result ? RESULT_LABEL[g.result] : "-"}`, "");
    if (reason === null || reason.trim() === "") return;
    run(() => post(`/games/${g.id}/correct`, { result, reason }),
      `台${g.table_no} 已更正，积分已重算`);
  };

  const nextRound = () =>
    run(() => post("/rounds/next"), "已进入下一轮，请到「登记」页核实出席");

  if (!current) return <div className="panel">加载中…</div>;
  const rnd = current.round;

  return (
    <div>
      <div className="panel">
        <h2>
          第{rnd.number}轮开结赛
          <span className="badge blue" style={{ marginLeft: 8 }}>{ROUND_STATUS[rnd.status]}</span>
        </h2>
        <p className="hint">
          双方确认对手后方可开赛；现场真正开赛才锁局。结果先待确认，
          双方一致或裁判长裁定后才计分；重复结赛只计一次；已确认结果可由裁判长更正（保留原局并重算积分）。
        </p>
        {msg && <div className={msg.err ? "message err" : "message"}>{msg.text}</div>}
        {rnd.status === "completed" && chief && (
          <button onClick={nextRound}>本轮已完成 · 进入下一轮</button>
        )}
        {rnd.status === "completed" && !chief && (
          <p className="hint">本轮已完成，等待裁判长开启下一轮。</p>
        )}
        {games.length === 0 && <p className="hint">本轮尚无已发布的对阵。</p>}
      </div>

      {games.length > 0 && (
        <div className="panel">
          <table>
            <thead>
              <tr>
                <th>台</th><th>对阵</th><th>选手确认</th><th>状态</th><th>结果</th>
                {staff && <th style={{ width: "38%" }}>操作</th>}
              </tr>
            </thead>
            <tbody>
              {games.map((g) => (
                <tr key={g.id} className="game-row">
                  <td>{g.is_bye ? "—" : g.table_no}</td>
                  <td>
                    {g.is_bye ? (
                      <span>{g.player1?.name} 轮空</span>
                    ) : (
                      <span>{g.player1?.name}（{g.player1?.club}） vs {g.player2?.name}（{g.player2?.club}）</span>
                    )}
                    {g.reports.length > 0 && (
                      <div className="reports-list">
                        {g.reports.map((r, i) => (
                          <div key={i}>
                            {REPORTER_LABEL[r.reporter_type] || r.reporter_type}
                            {r.reporter_name ? `·${r.reporter_name}` : ""}：{RESULT_LABEL[r.result]}
                          </div>
                        ))}
                      </div>
                    )}
                  </td>
                  <td>
                    {g.is_bye ? "—" : (
                      <>
                        <span className={`badge ${g.p1_confirmed ? "green" : ""}`}>
                          {g.player1?.name}{g.p1_confirmed ? "已确认" : "未确认"}
                        </span>
                        <span className={`badge ${g.p2_confirmed ? "green" : ""}`}>
                          {g.player2?.name}{g.p2_confirmed ? "已确认" : "未确认"}
                        </span>
                      </>
                    )}
                  </td>
                  <td>
                    <span className={`badge ${g.status === "confirmed" ? "green" : g.status === "disputed" ? "red" : "blue"}`}>
                      {GAME_STATUS[g.status]}
                    </span>
                  </td>
                  <td>
                    {g.is_bye ? "轮空 +1" : g.result
                      ? `${RESULT_LABEL[g.result]}${g.result_source ? `（${SOURCE_LABEL[g.result_source] || g.result_source}）` : ""}`
                      : "—"}
                  </td>
                  {staff && (
                    <td>
                      <div className="action-group" style={{ flexDirection: "column", alignItems: "flex-start", gap: 4 }}>
                        {g.status === "ready" && (
                          <button className="small" onClick={() => start(g)}>开赛并锁局</button>
                        )}
                        {(g.status === "started" || g.status === "reported" || g.status === "disputed") && (
                          <ResultButtons game={g} label="裁判记录" disabled={false}
                            onPick={(r) => refereeReport(g, r)} />
                        )}
                        {chief && (g.status === "started" || g.status === "reported" || g.status === "disputed") && (
                          <ResultButtons game={g} label="裁判长裁定" disabled={false}
                            onPick={(r) => rule(g, r)} />
                        )}
                        {chief && g.status === "confirmed" && !g.is_bye && (
                          <ResultButtons game={g} label="更正为" disabled={false}
                            onPick={(r) => correct(g, r)} />
                        )}
                      </div>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
