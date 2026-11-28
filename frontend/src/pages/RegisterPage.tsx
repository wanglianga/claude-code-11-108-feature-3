import { useCallback, useEffect, useState } from "react";
import { api, post } from "../api";
import type { AttendanceRow, AuthState, CurrentRound, Player } from "../types";
import { fmt, ROUND_STATUS } from "../ui";

interface Props {
  auth: AuthState | null;
  onChanged: () => void;
}

export default function RegisterPage({ auth, onChanged }: Props) {
  const [players, setPlayers] = useState<Player[]>([]);
  const [current, setCurrent] = useState<CurrentRound | null>(null);
  const [attendance, setAttendance] = useState<AttendanceRow[]>([]);
  const [msg, setMsg] = useState<{ text: string; err: boolean } | null>(null);
  const [form, setForm] = useState({ code: "", name: "", club: "", seed: "", carry_in: "0" });

  const staff = auth !== null;

  const reload = useCallback(async () => {
    const [ps, cur] = await Promise.all([
      api<Player[]>("/players"),
      api<CurrentRound>("/rounds/current"),
    ]);
    setPlayers(ps);
    setCurrent(cur);
    const att = await api<AttendanceRow[]>(`/rounds/${cur.round.id}/attendance`);
    setAttendance(att);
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

  const attMap = new Map(attendance.map((a) => [a.player_id, a.status]));
  const presentCount = attendance.filter((a) => a.status === "present").length;
  const preparing = current?.round.status === "preparing";

  const addPlayer = (e: React.FormEvent) => {
    e.preventDefault();
    run(
      () =>
        post("/players", {
          code: form.code,
          name: form.name,
          club: form.club,
          seed: Number(form.seed),
          carry_in: Number(form.carry_in),
        }),
      "选手已登记",
    );
  };

  return (
    <div className="grid2">
      <div className="panel">
        <h2>选手名册（唯一身份 · 俱乐部 · 稳定种子号）</h2>
        <table>
          <thead>
            <tr>
              <th>编号</th><th>姓名</th><th>俱乐部</th><th>种子</th><th>带入分</th><th>确认积分</th>
            </tr>
          </thead>
          <tbody>
            {players.map((p) => (
              <tr key={p.id}>
                <td>{p.code}</td>
                <td>{p.name}</td>
                <td>{p.club}</td>
                <td>{p.seed}</td>
                <td>{fmt(p.carry_in)}</td>
                <td><strong>{fmt(p.points)}</strong></td>
              </tr>
            ))}
          </tbody>
        </table>
        {staff && (
          <form onSubmit={addPlayer} style={{ marginTop: 12 }}>
            <h3>登记新选手</h3>
            <div className="form-row">
              <input placeholder="编号 如 P009" value={form.code}
                onChange={(e) => setForm({ ...form, code: e.target.value })} required />
              <input placeholder="姓名" value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })} required />
              <input placeholder="俱乐部" value={form.club}
                onChange={(e) => setForm({ ...form, club: e.target.value })} required />
            </div>
            <div className="form-row">
              <input placeholder="种子号" type="number" value={form.seed}
                onChange={(e) => setForm({ ...form, seed: e.target.value })} required />
              <input placeholder="带入分" type="number" step="0.5" value={form.carry_in}
                onChange={(e) => setForm({ ...form, carry_in: e.target.value })} required />
              <button type="submit">登记</button>
            </div>
            <div className="hint">编号与种子号必须唯一；种子号登记后保持稳定。</div>
          </form>
        )}
      </div>

      <div className="panel">
        <h2>
          本轮出席核实
          {current && (
            <span className="badge blue" style={{ marginLeft: 8 }}>
              第{current.round.number}轮 · {ROUND_STATUS[current.round.status]}
            </span>
          )}
        </h2>
        <p className="hint">
          每轮只纳入确认出席者；已确认 <strong>{presentCount}</strong> 人。
          {preparing ? " 发布前可签到/退赛。" : " 轮次已发布，名单锁定。"}
        </p>
        {staff && preparing && current && (
          <div className="form-row">
            <button className="ghost small"
              onClick={() => run(() => post(`/rounds/${current.round.id}/checkin_all`), "已全部签到")}>
              全部签到
            </button>
          </div>
        )}
        {msg && <div className={msg.err ? "message err" : "message"}>{msg.text}</div>}
        <table>
          <thead>
            <tr><th>选手</th><th>俱乐部</th><th>状态</th>{staff && <th>操作</th>}</tr>
          </thead>
          <tbody>
            {players.map((p) => {
              const st = attMap.get(p.id);
              return (
                <tr key={p.id}>
                  <td>{p.name}（{p.code}）</td>
                  <td>{p.club}</td>
                  <td>
                    {st === "present" && <span className="badge green">已出席</span>}
                    {st === "withdrawn" && <span className="badge red">已退赛</span>}
                    {!st && <span className="badge">未登记</span>}
                  </td>
                  {staff && (
                    <td className="action-group">
                      {preparing && st !== "present" && (
                        <button className="small"
                          onClick={() => run(() => post(`/rounds/${current!.round.id}/checkin`, { player_id: p.id }), `${p.name} 已签到`)}>
                          签到
                        </button>
                      )}
                      {preparing && st === "present" && (
                        <button className="small danger"
                          onClick={() => run(() => post(`/rounds/${current!.round.id}/withdraw`, { player_id: p.id }), `${p.name} 已退赛`)}>
                          迟到退赛
                        </button>
                      )}
                      {!preparing && <span className="hint">已锁定</span>}
                    </td>
                  )}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
