import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import type { TeamStandingRow } from "../types";
import { fmt } from "../ui";

export default function TeamStandingsPage() {
  const [rows, setRows] = useState<TeamStandingRow[]>([]);

  const reload = useCallback(async () => {
    setRows(await api<TeamStandingRow[]>("/team/standings"));
  }, []);

  useEffect(() => {
    reload().catch(() => undefined);
    const timer = setInterval(() => reload().catch(() => undefined), 5000);
    return () => clearInterval(timer);
  }, [reload]);

  return (
    <div>
      <div className="panel">
        <h2>团体分榜（仅计三台全部确认后的整队结果）</h2>
        <p className="hint">
          团体分与个人积分各自保存：本页只累加 team_results；个人名次请看「积分榜」。
          未全部确认的台次不按 0 计，一胜一和一负为 1.5 分团体和。
        </p>
        {rows.length === 0 ? <p className="hint">暂无已确认的团体对局。</p> : (
          <table>
            <thead>
              <tr><th>名次</th><th>队伍</th><th>场次</th><th>团体分</th><th>胜</th><th>和</th><th>负</th></tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.team.id}>
                  <td><strong>{r.rank}</strong></td>
                  <td><span className={`team-dot ${r.team.color}`} />{r.team.name}（{r.team.code}）</td>
                  <td>{r.played}</td>
                  <td><strong>{fmt(r.points)}</strong></td>
                  <td>{r.won}</td>
                  <td>{r.drawn}</td>
                  <td>{r.lost}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
