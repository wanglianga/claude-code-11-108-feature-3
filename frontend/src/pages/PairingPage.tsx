import { useCallback, useEffect, useState } from "react";
import { api, post } from "../api";
import type { AuthState, Candidate, CurrentRound, Game, Player } from "../types";
import { fmt, GAME_STATUS, ROUND_STATUS } from "../ui";

interface Props {
  auth: AuthState | null;
  onChanged: () => void;
}

export default function PairingPage({ auth, onChanged }: Props) {
  const [current, setCurrent] = useState<CurrentRound | null>(null);
  const [players, setPlayers] = useState<Player[]>([]);
  const [candidates, setCandidates] = useState<Candidate[] | null>(null);
  const [games, setGames] = useState<Game[]>([]);
  const [msg, setMsg] = useState<{ text: string; err: boolean } | null>(null);
  const [busy, setBusy] = useState(false);

  const staff = auth !== null;
  const chief = auth?.role === "chief";

  const reload = useCallback(async () => {
    const cur = await api<CurrentRound>("/rounds/current");
    setCurrent(cur);
    const [ps, gs] = await Promise.all([
      api<Player[]>("/players"),
      api<Game[]>(`/games?round_id=${cur.round.id}`),
    ]);
    setPlayers(ps);
    setGames(gs);
  }, []);

  useEffect(() => {
    reload().catch(() => undefined);
  }, [reload]);

  const nameOf = (id: number) => players.find((p) => p.id === id)?.name ?? `#${id}`;
  const clubOf = (id: number) => players.find((p) => p.id === id)?.club ?? "";

  const run = async (fn: () => Promise<unknown>, okText: string) => {
    setMsg(null);
    setBusy(true);
    try {
      await fn();
      setMsg({ text: okText, err: false });
      await reload();
      onChanged();
    } catch (e) {
      setMsg({ text: e instanceof Error ? e.message : "操作失败", err: true });
    } finally {
      setBusy(false);
    }
  };

  const generate = () =>
    run(async () => {
      const r = await post<{ candidates: Candidate[] }>(
        `/rounds/${current!.round.id}/candidates`,
      );
      setCandidates(r.candidates);
    }, "候选已生成");

  const approve = (c: Candidate) =>
    run(async () => {
      await post(`/rounds/${current!.round.id}/approve`, {
        games: c.games,
        bye: c.bye,
        label: c.label,
        note: c.explanation,
      });
      setCandidates(null);
    }, `已批准【${c.label}】，待裁判长发布`);

  const publish = () =>
    run(async () => {
      await post(`/rounds/${current!.round.id}/publish`);
      setCandidates(null);
    }, "本轮对阵已发布，等待选手确认对手");

  if (!current) return <div className="panel">加载中…</div>;
  const rnd = current.round;
  const preparing = rnd.status === "preparing";
  const drafts = games.filter((g) => g.status === "draft");
  const publishedGames = games.filter((g) => g.status !== "draft");

  return (
    <div>
      <div className="panel">
        <h2>
          第{rnd.number}轮编排
          <span className="badge blue" style={{ marginLeft: 8 }}>{ROUND_STATUS[rnd.status]}</span>
        </h2>
        <p className="hint">
          确认出席 <strong>{current.attendance.length}</strong> 人。
          硬限制：每人最多一局、已相遇者不得重配、轮空每人最多一次；
          软目标：缩小分差 / 减少同门，可权衡，两种取向均可批准。
        </p>
        {msg && <div className={msg.err ? "message err" : "message"}>{msg.text}</div>}
        {staff && preparing && (
          <div className="form-row">
            <button onClick={generate} disabled={busy}>
              {candidates ? "重新生成候选对阵" : "生成候选对阵"}
            </button>
            {current.attendance.length === 0 && (
              <span className="error-text">请先在「登记」页核实出席</span>
            )}
          </div>
        )}
        {!staff && <p className="hint">（编排操作需裁判登录）</p>}
      </div>

      {candidates && candidates.length > 0 && (
        <div className="panel">
          <h2>候选对阵（含代价与取舍说明，任选其一批准）</h2>
          {candidates.map((c, i) => (
            <div className="candidate-card" key={i}>
              <div>
                <span className="badge blue">{c.label}</span>
                <span className="badge">总分差 {fmt(c.total_diff)}</span>
                <span className="badge">同门 {c.same_club} 场</span>
                <span className="badge">
                  {c.bye ? `轮空：${nameOf(c.bye)}` : "无轮空"}
                </span>
              </div>
              <table style={{ marginTop: 8 }}>
                <tbody>
                  {c.games.map(([a, b], t) => (
                    <tr key={t}>
                      <td style={{ width: 60 }}>台{t + 1}</td>
                      <td>{nameOf(a)}（{clubOf(a)}）</td>
                      <td style={{ width: 30 }}>vs</td>
                      <td>{nameOf(b)}（{clubOf(b)}）</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <pre>{c.explanation}</pre>
              {staff && preparing && (
                <button onClick={() => approve(c)} disabled={busy}>批准此方案</button>
              )}
            </div>
          ))}
        </div>
      )}

      {preparing && drafts.length > 0 && (
        <div className="panel">
          <h2>已批准方案（草稿，待发布）</h2>
          {rnd.approved_label && <p><span className="badge blue">{rnd.approved_label}</span>
            <span className="badge">总分差 {fmt(rnd.cost_diff)}</span>
            <span className="badge">同门 {rnd.cost_club ?? "-"} 场</span></p>}
          <table>
            <thead><tr><th>台</th><th>对阵</th><th>状态</th></tr></thead>
            <tbody>
              {drafts.map((g) => (
                <tr key={g.id}>
                  <td>{g.is_bye ? "—" : g.table_no}</td>
                  <td>
                    {g.is_bye
                      ? `${g.player1?.name} 轮空（得 1 分）`
                      : `${g.player1?.name}（${g.player1?.club}） vs ${g.player2?.name}（${g.player2?.club}）`}
                  </td>
                  <td>{GAME_STATUS[g.status]}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {chief ? (
            <div className="form-row" style={{ marginTop: 10 }}>
              <button onClick={publish} disabled={busy}>复核并发布本轮对阵</button>
              <span className="hint">发布前将重新核对出席名单与确认积分快照</span>
            </div>
          ) : (
            <p className="hint">（发布需裁判长操作）</p>
          )}
        </div>
      )}

      {publishedGames.length > 0 && (
        <div className="panel">
          <h2>本轮对阵（已发布）</h2>
          <table>
            <thead><tr><th>台</th><th>对阵</th><th>状态</th></tr></thead>
            <tbody>
              {publishedGames.map((g) => (
                <tr key={g.id}>
                  <td>{g.is_bye ? "—" : g.table_no}</td>
                  <td>
                    {g.is_bye
                      ? `${g.player1?.name} 轮空（得 1 分）`
                      : `${g.player1?.name}（${g.player1?.club}） vs ${g.player2?.name}（${g.player2?.club}）`}
                  </td>
                  <td><span className="badge green">{GAME_STATUS[g.status]}</span></td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="hint">选手确认对手与开赛请到「开结赛」页；选手请到「选手确认」页确认。</p>
        </div>
      )}
    </div>
  );
}
