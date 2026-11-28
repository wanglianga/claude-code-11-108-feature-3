import { useCallback, useEffect, useMemo, useState } from "react";
import { api, post } from "../api";
import type {
  AuthState, SubstitutionRow, TeamInfo, TeamMatch, TeamPlayer,
} from "../types";
import {
  fmt, OUTCOME_LABEL, PROTOCOL_LABEL, TEAM_BOARD_RESULT, TEAM_BOARD_STATUS,
  TEAM_MATCH_STATUS,
} from "../ui";

interface Props {
  auth: AuthState | null;
  onChanged: () => void;
}

const EMPTY_SLOTS = [1, 2, 3];

export default function TeamPage({ auth, onChanged }: Props) {
  const [teams, setTeams] = useState<TeamInfo[]>([]);
  const [match, setMatch] = useState<TeamMatch | null>(null);
  const [subs, setSubs] = useState<SubstitutionRow[]>([]);
  const [msg, setMsg] = useState<{ text: string; err: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  // 换人表单（台号 + 新队员），避免用 window.prompt 暴露内部 id
  const [subBoard, setSubBoard] = useState<number | "">("");
  const [subNewPlayer, setSubNewPlayer] = useState<number | "">("");
  const [subReason, setSubReason] = useState("");

  // 新建对局表单
  const [newProtocol, setNewProtocol] = useState<"simultaneous" | "sequential">("simultaneous");
  const [firstTeam, setFirstTeam] = useState<number | "">("");
  // 接受协议表单
  const [acceptProtocol, setAcceptProtocol] = useState<"simultaneous" | "sequential">("simultaneous");
  const [acceptFirst, setAcceptFirst] = useState<number | "">("");
  // 名单编辑
  const [slotIds, setSlotIds] = useState<Record<number, number | "">>({});
  const [subId, setSubId] = useState<number | "">("");
  const staff = auth !== null && (auth.role === "chief" || auth.role === "referee");
  const chief = auth?.role === "chief";
  const captainTeamId = auth?.role === "captain" ? auth.team_id ?? null : null;

  const reload = useCallback(async () => {
    const ts = await api<TeamInfo[]>("/team/teams");
    setTeams(ts);
    const m = await api<TeamMatch | null>("/team/matches/current");
    setMatch(m);
    if (m) {
      setSubs(await api<SubstitutionRow[]>(`/team/matches/${m.id}/substitutions`));
    } else {
      setSubs([]);
    }
  }, []);

  useEffect(() => {
    reload().catch(() => undefined);
    const timer = setInterval(() => reload().catch(() => undefined), 5000);
    return () => clearInterval(timer);
  }, [reload]);

  const teamName = (id: number) => teams.find((t) => t.id === id)?.name ?? `#${id}`;
  const myTeam = captainTeamId ? teams.find((t) => t.id === captainTeamId) ?? null : null;
  const myLineup = match && captainTeamId
    ? match.lineups[String(captainTeamId)] ?? null
    : null;
  const firstTeamId = match?.first_team_id ?? null;
  const iAmFirst = match?.protocol === "sequential" && captainTeamId === firstTeamId;
  const iAmSecond = match?.protocol === "sequential" && captainTeamId !== null && captainTeamId !== firstTeamId;

  const run = async (fn: () => Promise<unknown>, okText: string) => {
    setMsg(null);
    setBusy(true);
    try {
      const r = await fn();
      const note =
        r && typeof r === "object" && "note" in r && (r as { note?: string }).note
          ? String((r as { note?: string }).note)
          : okText;
      setMsg({ text: note, err: false });
      await reload();
      onChanged();
    } catch (e) {
      setMsg({ text: e instanceof Error ? e.message : "操作失败", err: true });
    } finally {
      setBusy(false);
    }
  };

  const createMatch = () =>
    run(async () => {
      if (!match) return;
      return await post("/team/matches", {
        team_a_id: teams[0]?.id,
        team_b_id: teams[1]?.id,
        protocol: newProtocol,
        first_team_id: newProtocol === "sequential" ? Number(firstTeam) : null,
      });
    }, "团体对局已创建，等待两队接受披露协议");

  const acceptProtocolFn = () =>
    run(async () => {
      if (!match) return;
      return await post(`/team/matches/${match.id}/protocol_accept`, {
        protocol: acceptProtocol,
        first_team_id: acceptProtocol === "sequential" ? Number(acceptFirst) : null,
      });
    }, "已接受披露协议；双方一致后即可提交名单");

  const submitLineup = () =>
    run(async () => {
      if (!match) return;
      const boards = EMPTY_SLOTS.map((b) => ({ board: b, player_id: Number(slotIds[b] || 0) }));
      if (boards.some((b) => !b.player_id)) {
        throw new Error("三台都必须选择队员");
      }
      const seenRevision = iAmSecond && match.sequential_ack.recorded
        ? match.sequential_ack.recorded.revision
        : null;
      return await post(`/team/matches/${match.id}/lineup`, {
        boards,
        substitute_id: subId === "" ? null : Number(subId),
        seen_revision: seenRevision,
      });
    }, "名单已提交");

  const acknowledge = (revision: number) =>
    run(async () => {
      if (!match || firstTeamId === null) return;
      return await post(`/team/matches/${match.id}/acknowledge`, {
        lineup_team_id: firstTeamId, revision,
      });
    }, "已确认先交队名单版本");

  const withdrawLineup = () =>
    run(async () => {
      if (!match) return;
      return await post(`/team/matches/${match.id}/lineup/withdraw`);
    }, "未生效提交已撤回");

  const generateBoards = () =>
    run(async () => {
      if (!match) return;
      return await post(`/team/matches/${match.id}/boards`);
    }, "已据名单生成三盘");

  const boardResult = (boardNo: number, result: string, staffOnly: boolean) =>
    run(async () => {
      if (!match) return;
      const path = staffOnly
        ? `/team/matches/${match.id}/boards/${boardNo}/result`
        : `/team/matches/${match.id}/boards/${boardNo}/rule`;
      return await post(path, staffOnly
        ? { result }
        : { result, reason: window.prompt("裁定理由", "现场核实") || "现场核实" });
    }, `台${boardNo} 已确认`);

  const requestSub = () =>
    run(async () => {
      if (!match) return;
      if (!subBoard || !subNewPlayer) throw new Error("请选择台号与换入队员");
      if (!subReason.trim()) throw new Error("换人理由必填");
      const r = await post(`/team/matches/${match.id}/substitutions`, {
        board_no: Number(subBoard), new_player_id: Number(subNewPlayer), reason: subReason,
      });
      setSubBoard(""); setSubNewPlayer(""); setSubReason("");
      return r;
    }, "换人申请已提交，待裁判确认");

  const confirmSub = (id: number) =>
    run(async () => {
      if (!match) return;
      return await post(`/team/matches/${match.id}/substitutions/${id}/confirm`);
    }, "换人已确认并通知对方");

  const approveMember = (teamId: number, p: TeamPlayer, approved: boolean) =>
    run(async () => {
      return await post(`/team/teams/${teamId}/players/${p.id}/approval`, { approved });
    }, approved ? `${p.name} 已核准` : `${p.name} 资格已撤回`);

  const accepted = useMemo(() => match?.both_accepted ?? false, [match]);
  const lineupOpen = match?.status === "pending" || match?.status === "open" || match?.status === "revealed";
  // 第二队（顺序协议）必须先有效确认先交队当前版本，才能提交；被作废的旧名单可重交
  const ackReady = !iAmSecond || match?.sequential_ack.valid === true;
  const lockedPublic = myLineup?.status === "submitted" && myLineup?.was_public === true
    && !iAmFirst;
  const canSubmitNow = accepted && lineupOpen && ackReady && !lockedPublic;

  if (!match && teams.length === 0) return <div className="panel">加载中…</div>;

  return (
    <div>
      <div className="panel">
        <h2>团体轮（独立于个人赛：每队 4 位已核准队员，每轮派 3 人各占一台）</h2>
        <p className="hint">
          团体轮名单由队长排，不从个人积分榜自动套出。两队各交 3 台名单后按所选协议揭示：
          <strong>同时揭示</strong>减少“后交者看名单再调阵”，但需等齐；
          <strong>顺序公开</strong>赛前双方接受顺序，先交队提交即公开，后交队可看后再选，并须确认对方版本。
        </p>
        {msg && <div className={msg.err ? "message err" : "message"}>{msg.text}</div>}
        {staff && !match && teams.length >= 2 && (
          <div className="form-row">
            <select value={newProtocol}
              onChange={(e) => setNewProtocol(e.target.value as "simultaneous" | "sequential")}>
              <option value="simultaneous">同时揭示</option>
              <option value="sequential">顺序公开</option>
            </select>
            {newProtocol === "sequential" && (
              <select value={firstTeam} onChange={(e) => setFirstTeam(Number(e.target.value))}>
                <option value="">选择先交队</option>
                {teams.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
              </select>
            )}
            <button onClick={createMatch} disabled={busy}>创建团体对局（{teamName(teams[0]?.id)} vs {teamName(teams[1]?.id)}）</button>
          </div>
        )}
        {!staff && !match && <p className="hint">（创建团体对局需裁判登录）</p>}
      </div>

      {teams.length > 0 && (
        <div className="grid2">
          {teams.map((t) => (
            <div className="panel" key={t.id}>
              <h2>
                <span className={`team-dot ${t.color}`} />{t.name}（{t.code}）
                <span className="badge blue" style={{ marginLeft: 8 }}>已核准 {t.approved_count}/4</span>
              </h2>
              <table>
                <thead><tr><th>编号</th><th>姓名</th><th>种子</th><th>资格</th>{chief && <th>操作</th>}</tr></thead>
                <tbody>
                  {t.players.map((p) => (
                    <tr key={p.id}>
                      <td>{p.code}</td>
                      <td>{p.name}</td>
                      <td>{p.seed}</td>
                      <td>{p.approved
                        ? <span className="badge green">已核准</span>
                        : <span className="badge amber">未核准</span>}</td>
                      {chief && (
                        <td>
                          <button className="small ghost"
                            onClick={() => approveMember(t.id, p, !p.approved)} disabled={busy}>
                            {p.approved ? "撤回资格" : "核准"}
                          </button>
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
              {t.approved_count < 4 && (
                <p className="hint error-text">已核准不足 4 人，不能开始团体轮；未核准队员上台会被整单拒绝。</p>
              )}
            </div>
          ))}
        </div>
      )}

      {match && (
        <div className="panel">
          <h2>
            第{match.number}场团体对局：{match.teams.a.name} vs {match.teams.b.name}
            <span className="badge blue" style={{ marginLeft: 8 }}>
              {TEAM_MATCH_STATUS[match.status] || match.status}
            </span>
            <span className="badge">{PROTOCOL_LABEL[match.protocol] || match.protocol}</span>
          </h2>
          <p className="hint">
            {match.protocol === "sequential"
              ? `先交队：${teamName(firstTeamId ?? 0)}（提交即向对方公开）；后交队须先确认先交队当前版本再提交。`
              : "同时揭示：双方各交后一起公开；只交一队时对方（页面与接口）都读不到。"}
            {match.revealed_at && ` 揭示时间：${new Date(match.revealed_at).toLocaleString()}`}
          </p>

          <div className="grid2">
            {(["a", "b"] as const).map((key) => {
              const t = match.teams[key];
              const lu = match.lineups[String(t.id)];
              return (
                <div key={t.id} className="lineup-card">
                  <h3>{t.name} 名单
                    {lu?.visible && lu.status && (
                      <span className={`badge ${lu.valid ? "green" : "red"}`}>
                        第{lu.revision}版 · {lu.valid ? "有效" : "失效"}
                      </span>
                    )}
                  </h3>
                  {!lu?.visible ? (
                    <div className="hidden-lineup">
                      <span className="badge amber">未公开</span>
                      <p className="hint">{lu?.reason}</p>
                    </div>
                  ) : lu.boards && lu.boards.length > 0 ? (
                    <>
                      <table>
                        <tbody>
                          {lu.boards.map((slot) => (
                            <tr key={slot.board}>
                              <td style={{ width: 50 }}>台{slot.board}</td>
                              <td>{slot.player?.name ?? "—"}<span className="hint">（{slot.player?.code}）</span></td>
                            </tr>
                          ))}
                          <tr>
                            <td>替补</td>
                            <td>{lu.substitute ? `${lu.substitute.name}（${lu.substitute.code}）` : "无"}</td>
                          </tr>
                        </tbody>
                      </table>
                      {!lu.valid && <p className="hint error-text">{lu.invalid_reason}</p>}
                    </>
                  ) : (
                    <p className="hint">尚未提交名单。</p>
                  )}
                </div>
              );
            })}
          </div>

          {match.notices.length > 0 && captainTeamId !== null && (
            <div className="notices">
              {match.notices.map((n, i) => (
                <div key={i}>📣 {n.text}</div>
              ))}
            </div>
          )}
        </div>
      )}

      {match && match.status === "pending" && (
        <div className="panel">
          <h2>披露协议接受</h2>
          <p className="hint">双方需接受同一顺序；不一致时不能提交名单。接受后未生效的提交会被撤回。</p>
          <div className="form-row">
            <span className="hint">A 方：{match.protocol_acceptances[String(match.teams.a.id)]
              ? `${match.protocol_acceptances[String(match.teams.a.id)]?.protocol === "sequential" ? "顺序公开" : "同时揭示"}（已接受）` : "未接受"}</span>
            <span className="hint">B 方：{match.protocol_acceptances[String(match.teams.b.id)]
              ? `${match.protocol_acceptances[String(match.teams.b.id)]?.protocol === "sequential" ? "顺序公开" : "同时揭示"}（已接受）` : "未接受"}</span>
          </div>
          {captainTeamId !== null && (
            <div className="form-row">
              <select value={acceptProtocol}
                onChange={(e) => setAcceptProtocol(e.target.value as "simultaneous" | "sequential")}>
                <option value="simultaneous">同时揭示</option>
                <option value="sequential">顺序公开</option>
              </select>
              {acceptProtocol === "sequential" && (
                <select value={acceptFirst} onChange={(e) => setAcceptFirst(Number(e.target.value))}>
                  <option value="">选择先交队</option>
                  {[match.teams.a, match.teams.b].map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
                </select>
              )}
              <button onClick={acceptProtocolFn} disabled={busy}>接受该披露顺序</button>
            </div>
          )}
          {captainTeamId === null && <p className="hint">（需队长登录接受）</p>}
        </div>
      )}

      {match && accepted && lineupOpen && myTeam && (
        <div className="panel">
          <h2>提交名单（{myTeam.name}）
            <span className="badge blue">{iAmFirst ? "先交队" : match.protocol === "sequential" ? "后交队" : "同时揭示"}</span>
          </h2>
          {match.status === "revealed" && (
            <p className="hint">{iAmFirst ? "名单已公开，仍可更正；更正后对方须重新确认。" : "双方已揭示，名单已锁定；如需换人请提交换人申请。"}</p>
          )}
          {iAmSecond && (
            <div className="form-row">
              <span className="hint">
                先交队当前版本：第{match.sequential_ack.first_revision}版；
                你的确认：{match.sequential_ack.recorded
                  ? `第${match.sequential_ack.recorded.revision}版${match.sequential_ack.valid ? "（有效）" : "（已失效，需重新确认）"}`
                  : "无"}
              </span>
              <button className="small ghost" disabled={busy || match.sequential_ack.first_revision === 0}
                onClick={() => acknowledge(match.sequential_ack.first_revision)}>
                确认先交队第{match.sequential_ack.first_revision}版
              </button>
            </div>
          )}
          {canSubmitNow ? (
            <>
              {EMPTY_SLOTS.map((b) => (
                <div className="form-row" key={b}>
                  <label>台{b}</label>
                  <select value={slotIds[b] ?? ""}
                    onChange={(e) => setSlotIds({
                      ...slotIds,
                      [b]: e.target.value === "" ? "" : Number(e.target.value),
                    })}>
                    <option value="">选择队员</option>
                    {myTeam.players.filter((p) => p.approved).map((p) => (
                      <option key={p.id} value={p.id}>{p.name}（{p.code}）</option>
                    ))}
                  </select>
                </div>
              ))}
              <div className="form-row">
                <label>替补</label>
                <select value={subId}
                  onChange={(e) => setSubId(e.target.value === "" ? "" : Number(e.target.value))}>
                  <option value="">无</option>
                  {myTeam.players.filter((p) => p.approved).map((p) => (
                    <option key={p.id} value={p.id}>{p.name}（{p.code}）</option>
                  ))}
                </select>
                <button onClick={submitLineup} disabled={busy}>提交名单（3 台 + 替补）</button>
                {myLineup?.visible && myLineup.status === "submitted" && !myLineup.was_public && (
                  <button className="small danger" onClick={withdrawLineup} disabled={busy}>
                    撤回未生效提交
                  </button>
                )}
              </div>
              <p className="hint">
                提交时同时核三人本队资格与其他进行中对局占用；一人不合格整单拒绝，不会锁两台冒充交齐。
              </p>
            </>
          ) : (
            <p className="hint">
              {lockedPublic
                ? "你的名单已公开生效：如需换人请到下方“换人申请”。"
                : iAmSecond && !ackReady
                  ? "请先确认先交队当前版本名单（先交队更正后须重新确认）。"
                  : !accepted ? "等待双方接受披露协议。" : "当前状态不可提交。"}
            </p>
          )}
        </div>
      )}

      {match && match.revealed_at && (
        <div className="panel">
          <h2>逐台对局与整队结果
            <span className="badge blue">已确认 {match.board_summary.confirmed}/{match.board_summary.total || 3} 台</span>
          </h2>
          {match.boards.length === 0 ? (
            <div>
              <p className="hint">双方名单已揭示，等待裁判据名单生成三盘。</p>
              {staff && (
                <button onClick={generateBoards} disabled={busy}>据名单生成三盘</button>
              )}
            </div>
          ) : (
            <>
              <table>
                <thead><tr><th>台</th><th>{match.teams.a.name}</th><th>{match.teams.b.name}</th><th>状态</th><th>结果</th>{staff && <th>操作</th>}</tr></thead>
                <tbody>
                  {match.boards.map((b) => (
                    <tr key={b.id}>
                      <td>台{b.board_no}</td>
                      <td>{b.team_a_player.name}{b.substitutions.length > 0 && <span className="badge amber">已换人</span>}</td>
                      <td>{b.team_b_player.name}{b.substitutions.length > 0 && <span className="badge amber">已换人</span>}</td>
                      <td><span className={`badge ${b.status === "confirmed" ? "green" : "blue"}`}>{TEAM_BOARD_STATUS[b.status]}</span></td>
                      <td>{b.result ? `${TEAM_BOARD_RESULT[b.result]}（${b.result_source}）` : "未结"}</td>
                      {staff && (
                        <td>
                          <div className="action-group" style={{ flexDirection: "column", alignItems: "flex-start" }}>
                            {b.status === "open" && (
                              <>
                                <button className="small ghost" disabled={busy}
                                  onClick={() => boardResult(b.board_no, "a_win", true)}>{match.teams.a.name} 胜</button>
                                <button className="small ghost" disabled={busy}
                                  onClick={() => boardResult(b.board_no, "draw", true)}>和棋</button>
                                <button className="small ghost" disabled={busy}
                                  onClick={() => boardResult(b.board_no, "b_win", true)}>{match.teams.b.name} 胜</button>
                              </>
                            )}
                            {chief && (
                              <button className="small ghost" disabled={busy}
                                onClick={() => boardResult(b.board_no, b.result || "draw", false)}>裁判长裁定/更正</button>
                            )}
                          </div>
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
              {match.team_result ? (
                <div className="assignment" style={{ marginTop: 10 }}>
                  <strong>{match.team_result.team_a} {fmt(match.team_result.a_score)} : {fmt(match.team_result.b_score)} {match.team_result.team_b}</strong>
                  <div>整队结果：{OUTCOME_LABEL[match.team_result.outcome] || match.team_result.outcome}
                    （三台全确认后按胜 1 / 和 0.5 / 负 0 相加）</div>
                </div>
              ) : (
                <p className="hint" style={{ marginTop: 10 }}>
                  {match.pending_message}；未结台次不按 0 计，不能只凭一台确认就宣布整队结果。
                </p>
              )}
            </>
          )}
        </div>
      )}

      {match && match.revealed_at && (captainTeamId !== null || staff) && (
        <div className="panel">
          <h2>换人申请（公开后）</h2>
          <p className="hint">公开后换人须队长申请、裁判确认并通知对方；已开盘/已确认的台不能换。</p>
          {captainTeamId !== null && match.boards.some((b) => b.status === "open") && (
            <div className="form-row">
              <select value={subBoard} onChange={(e) => setSubBoard(e.target.value === "" ? "" : Number(e.target.value))}>
                <option value="">选择要换人的台</option>
                {match.boards.filter((b) => b.status === "open").map((b) => (
                  <option key={b.id} value={b.board_no}>台{b.board_no}</option>
                ))}
              </select>
              <select value={subNewPlayer}
                onChange={(e) => setSubNewPlayer(e.target.value === "" ? "" : Number(e.target.value))}>
                <option value="">选择换入队员</option>
                {(myTeam?.players ?? []).filter((p) => p.approved).map((p) => (
                  <option key={p.id} value={p.id}>{p.name}（{p.code}）</option>
                ))}
              </select>
              <input placeholder="换人理由（必填）" value={subReason}
                onChange={(e) => setSubReason(e.target.value)} />
              <button onClick={requestSub} disabled={busy}>提交换人申请</button>
            </div>
          )}
          {subs.length === 0 ? <p className="hint">暂无换人申请。</p> : (
            <table>
              <thead><tr><th>台</th><th>队伍</th><th>原队员 → 新队员</th><th>理由</th><th>状态</th><th>操作</th></tr></thead>
              <tbody>
                {subs.map((s) => (
                  <tr key={s.id}>
                    <td>台{s.board_no}</td>
                    <td>{teamName(s.team_id)}</td>
                    <td>{s.old_player} → {s.new_player}</td>
                    <td>{s.reason}</td>
                    <td><span className={`badge ${s.status === "confirmed" ? "green" : "amber"}`}>{s.status === "confirmed" ? "已确认" : "待确认"}</span></td>
                    <td>
                      {staff && s.status === "pending" && (
                        <button className="small" onClick={() => confirmSub(s.id)} disabled={busy}>裁判确认换人</button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}

      {match?.team_result && (
        <div className="panel">
          <h2>本场团体分与个人积分各自保存</h2>
          <p className="hint">
            团体对局结果保存在 team_results；个人积分仅来自个人赛对局，
            两者互不混算。请到 <strong>团体分</strong> 页查看团体分榜，到 <strong>积分榜</strong> 页查看个人名次。
          </p>
        </div>
      )}
    </div>
  );
}
