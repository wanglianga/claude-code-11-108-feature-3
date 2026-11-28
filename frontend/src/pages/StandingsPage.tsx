import { Fragment, useCallback, useEffect, useState } from "react";
import { api } from "../api";
import type { EventRow, StandingRow } from "../types";
import { fmt } from "../ui";

export default function StandingsPage() {
  const [rows, setRows] = useState<StandingRow[]>([]);
  const [events, setEvents] = useState<EventRow[]>([]);
  const [open, setOpen] = useState<number | null>(null);

  const reload = useCallback(async () => {
    const [st, ev] = await Promise.all([
      api<StandingRow[]>("/standings"),
      api<EventRow[]>("/events?limit=40"),
    ]);
    setRows(st);
    setEvents(ev);
  }, []);

  useEffect(() => {
    reload().catch(() => undefined);
    const timer = setInterval(() => reload().catch(() => undefined), 5000);
    return () => clearInterval(timer);
  }, [reload]);

  return (
    <div>
      <div className="panel">
        <h2>积分榜（确认积分降序 · 同分按种子号升序）</h2>
        <p className="hint">带入分单列起始项，不捏造胜局；点击行可展开逐轮明细。</p>
        <table>
          <thead>
            <tr>
              <th>名次</th><th>编号</th><th>姓名</th><th>俱乐部</th><th>种子</th>
              <th>确认积分</th><th>轮空</th><th>当前台号</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <Fragment key={r.player.id}>
                <tr style={{ cursor: "pointer" }}
                  onClick={() => setOpen(open === r.player.id ? null : r.player.id)}>
                  <td><strong>{r.rank}</strong></td>
                  <td>{r.player.code}</td>
                  <td>{r.player.name}</td>
                  <td>{r.player.club}</td>
                  <td>{r.player.seed}</td>
                  <td><strong>{fmt(r.points)}</strong></td>
                  <td>{r.bye_count}</td>
                  <td>
                    {r.current_table === "BYE" ? "轮空"
                      : r.current_table != null ? `台${r.current_table}` : "—"}
                  </td>
                </tr>
                {open === r.player.id && (
                  <tr>
                    <td colSpan={8}>
                      <ul className="breakdown">
                        {r.breakdown.map((b, i) => (
                          <li key={i} className={b.pending ? "pending" : ""}>
                            {b.label}：{b.points === null ? "待确认" : `+${fmt(b.points)}`}
                          </li>
                        ))}
                      </ul>
                    </td>
                  </tr>
                )}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>

      <div className="panel">
        <h2>赛事日志（最近 40 条）</h2>
        <div className="events-list">
          {events.map((e) => (
            <div key={e.id}>
              {new Date(e.ts).toLocaleString()} · {e.actor} · {e.action}
              {e.detail && Object.keys(e.detail).length > 0 && ` · ${JSON.stringify(e.detail)}`}
            </div>
          ))}
          {events.length === 0 && <div>暂无日志</div>}
        </div>
      </div>
    </div>
  );
}
