"""团体轮 API：名单、披露协议、逐台对局、整队结果。

与个人积分赛独立：团体分单独保存于 team_results / team_boards，不并入个人积分。
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import (
    Team,
    TeamBoard,
    TeamLineup,
    TeamMatch,
    TeamPlayer,
    TeamResult,
    TeamSubstitution,
    User,
    utcnow,
)
from ..schemas import (
    AckIn,
    ProtocolAcceptIn,
    SubstitutionIn,
    TeamBoardResultIn,
    TeamBoardRuleIn,
    TeamLineupIn,
    TeamMatchIn,
    TeamPlayerApprovalIn,
    TeamPlayerIn,
)
from ..security import (
    get_optional_user,
    require_captain,
    require_chief,
    require_staff,
)
from ..services import get_tournament, log_event
from ..team_logic import (
    add_notice,
    boards_generated,
    compute_team_result,
    get_match_or_404,
    get_team_or_404,
    is_staff,
    latest_lineup,
    lineup_effective,
    lineup_invalid_reason,
    lineup_players,
    lineup_submitted,
    lineup_view,
    match_view,
    occupied_by_other_matches,
    opponent_team_id,
    ordering_label,
    record_acknowledgment,
    refresh_disclosure_state,
    team_out,
    team_player_out,
    validate_lineup_submission,
    viewer_team_id,
)

router = APIRouter(prefix="/api/team", tags=["team"])

ACTIVE = ("pending", "open", "revealed", "boards")


# ---------------------------------------------------------------------------
# 队伍与队员
# ---------------------------------------------------------------------------


@router.get("/teams")
def list_teams(db: Session = Depends(get_db)):
    teams = db.query(Team).order_by(Team.id).all()
    return [team_out(db, t) for t in teams]


@router.post("/teams/{team_id}/players", status_code=201)
def register_team_player(
    team_id: int,
    body: TeamPlayerIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_staff),
):
    """登记团体队员；默认未核准，须裁判核准后方可上台。"""
    team = get_team_or_404(db, team_id)
    if db.query(TeamPlayer).filter(TeamPlayer.code == body.code.strip()).first():
        raise HTTPException(409, "队员编号已存在")
    if (
        db.query(TeamPlayer)
        .filter(TeamPlayer.team_id == team.id, TeamPlayer.seed == body.seed)
        .first()
    ):
        raise HTTPException(409, "该队种子号已被占用")
    p = TeamPlayer(team_id=team.id, code=body.code.strip(), name=body.name.strip(),
                   seed=body.seed, approved=False)
    db.add(p)
    db.flush()
    log_event(db, user.display_name, "team_player_registered",
              {"team": team.name, "code": p.code, "name": p.name})
    db.commit()
    return team_player_out(p)


@router.post("/teams/{team_id}/players/{player_id}/approval")
def approve_team_player(
    team_id: int,
    player_id: int,
    body: TeamPlayerApprovalIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_chief),
):
    """裁判核准/撤回队员资格。撤回会让引用该队员的有效名单立即失效。"""
    team = get_team_or_404(db, team_id)
    p = db.get(TeamPlayer, player_id)
    if p is None or p.team_id != team.id:
        raise HTTPException(404, "队员不存在")
    if not body.approved:
        for match in (
            db.query(TeamMatch)
            .filter(TeamMatch.status.in_(ACTIVE), TeamMatch.id.in_(
                db.query(TeamLineup.match_id).filter(TeamLineup.status == "submitted")
            ))
            .all()
        ):
            lu = latest_lineup(db, match, team.id)
            if lineup_submitted(lu) and any(
                q.id == p.id for q in lineup_players(db, lu)
            ):
                lu.status = "void"  # type: ignore[union-attr]
                if match.status != "boards":
                    match.status = "open"
                add_notice(match, opponent_team_id(match, team.id), "eligibility_withdrawn",
                           f"{team.name} 队员 {p.name} 资格被撤回，名单失效，需重新提交")
                log_event(db, user.display_name, "team_lineup_voided",
                          {"match": match.number, "team": team.name, "player": p.name})
    p.approved = body.approved
    p.approved_by = user.display_name if body.approved else None
    log_event(db, user.display_name,
              "team_player_approved" if body.approved else "team_player_revoked",
              {"team": team.name, "code": p.code, "name": p.name})
    db.commit()
    return team_player_out(p)


# ---------------------------------------------------------------------------
# 团体对局列表与当前场次
# ---------------------------------------------------------------------------


@router.get("/matches")
def list_matches(
    db: Session = Depends(get_db), user: User | None = Depends(get_optional_user)
):
    tournament = get_tournament(db)
    matches = (
        db.query(TeamMatch).filter(TeamMatch.tournament_id == tournament.id)
        .order_by(TeamMatch.number.desc()).all()
    )
    rows = []
    for m in matches:
        mv = match_view(db, m, user)
        rows.append({
            "id": m.id, "number": m.number, "status": m.status,
            "protocol": m.protocol,
            "team_a": mv["teams"]["a"]["name"], "team_b": mv["teams"]["b"]["name"],
            "board_summary": mv["board_summary"], "team_result": mv["team_result"],
            "both_accepted": mv["both_accepted"],
        })
    return rows


@router.get("/matches/current")
def current_match(
    db: Session = Depends(get_db), user: User | None = Depends(get_optional_user)
):
    tournament = get_tournament(db)
    m = (
        db.query(TeamMatch).filter(TeamMatch.tournament_id == tournament.id)
        .order_by(TeamMatch.number.desc()).first()
    )
    return None if m is None else match_view(db, m, user)


@router.post("/matches", status_code=201)
def create_match(
    body: TeamMatchIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_staff),
):
    """裁判创建一场团体对局：两队各取已核准池，协议需双方随后接受。"""
    tournament = get_tournament(db)
    if body.team_a_id == body.team_b_id:
        raise HTTPException(422, "两队不能相同")
    a = get_team_or_404(db, body.team_a_id)
    b = get_team_or_404(db, body.team_b_id)
    for t in (a, b):
        approved = [p for p in db.query(TeamPlayer).filter(TeamPlayer.team_id == t.id).all()
                    if p.approved]
        if len(approved) < 4:
            raise HTTPException(422, f"{t.name} 已核准队员不足 4 人（当前 {len(approved)}），不能开始团体轮")
    if body.protocol == "sequential" and body.first_team_id not in (a.id, b.id):
        raise HTTPException(422, "顺序协议必须指定先交队为两队之一")
    if body.protocol == "simultaneous" and body.first_team_id is not None:
        raise HTTPException(422, "同时揭示协议没有先交/后交之分")
    # 允许多场团体对局并行；真正的互斥由提交名单时的“其他进行中对局占用”校验承担。
    number = (
        db.query(TeamMatch).filter(TeamMatch.tournament_id == tournament.id).count() + 1
    )
    match = TeamMatch(
        tournament_id=tournament.id, number=number,
        team_a_id=a.id, team_b_id=b.id, protocol=body.protocol,
        first_team_id=body.first_team_id if body.protocol == "sequential" else None,
        status="pending", protocol_acceptances={},
    )
    db.add(match)
    db.flush()
    log_event(db, user.display_name, "team_match_created",
              {"match": number, "a": a.name, "b": b.name, "protocol": body.protocol})
    db.commit()
    return match_view(db, match, user)


@router.get("/matches/{match_id}")
def get_match(
    match_id: int,
    db: Session = Depends(get_db),
    user: User | None = Depends(get_optional_user),
):
    match = get_match_or_404(db, match_id)
    return match_view(db, match, user)


# ---------------------------------------------------------------------------
# 披露协议：接受
# ---------------------------------------------------------------------------


def _require_party(match: TeamMatch, user: User) -> int:
    tid = viewer_team_id(user)
    if tid is None or tid not in (match.team_a_id, match.team_b_id):
        raise HTTPException(403, "只有本场两队队长可操作")
    return tid


@router.post("/matches/{match_id}/protocol_accept")
def accept_protocol(
    match_id: int,
    body: ProtocolAcceptIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_captain),
):
    """赛前双方接受披露顺序：一致后协议生效；不一致不得开始提交。"""
    match = get_match_or_404(db, match_id)
    if match.status not in ("pending", "open"):
        raise HTTPException(409, "对局已开始披露，不能更改协议")
    if boards_generated(db, match):
        raise HTTPException(409, "三盘已生成，不能更改协议")
    tid = _require_party(match, user)
    if body.protocol == "sequential" and body.first_team_id not in (match.team_a_id, match.team_b_id):
        raise HTTPException(422, "顺序协议必须指定先交队")
    if body.protocol == "simultaneous" and body.first_team_id is not None:
        raise HTTPException(422, "同时揭示协议没有先交/后交之分")
    acceptances = dict(match.protocol_acceptances or {})
    acceptances[str(tid)] = {
        "protocol": body.protocol,
        "first_team_id": body.first_team_id if body.protocol == "sequential" else None,
        "accepted_by": user.display_name,
        "at": utcnow().isoformat(),
    }
    match.protocol_acceptances = acceptances
    other = opponent_team_id(match, tid)
    other_accept = acceptances.get(str(other))
    if not other_accept:
        log_event(db, user.display_name, "protocol_accepted",
                  {"match": match.number, "team": tid, "protocol": body.protocol})
        db.commit()
        return {"ok": True, "waiting_for_opponent": True}
    if (
        other_accept["protocol"] != body.protocol
        or other_accept["first_team_id"] != acceptances[str(tid)]["first_team_id"]
    ):
        raise HTTPException(
            409, "双方接受的披露顺序不一致，需重新协商一致后才能提交名单"
        )
    # 双方一致：协议生效。若此前已有名单，撤回未生效的提交
    match.protocol = body.protocol
    match.first_team_id = acceptances[str(tid)]["first_team_id"]
    for t in (match.team_a_id, match.team_b_id):
        lu = latest_lineup(db, match, t)
        if lineup_submitted(lu) and not lu.was_public:  # type: ignore[union-attr]
            lu.status = "withdrawn"  # type: ignore[union-attr]
    match.status = "open"
    log_event(db, user.display_name, "protocol_agreed",
              {"match": match.number, "protocol": body.protocol,
               "first_team_id": match.first_team_id})
    db.commit()
    return {"ok": True, "waiting_for_opponent": False, "protocol": match.protocol}


# ---------------------------------------------------------------------------
# 名单提交 / 撤回 / 确认
# ---------------------------------------------------------------------------


def _check_protocol_ready(match: TeamMatch) -> None:
    if match.status not in ("pending", "open"):
        raise HTTPException(409, "对局已进入披露，不能修改名单")
    if boards_generated_by_status(match):
        raise HTTPException(409, "三盘已生成，不能再改名单（需走换人申请）")


def boards_generated_by_status(match: TeamMatch) -> bool:
    return match.status in ("boards", "completed")


@router.post("/matches/{match_id}/lineup")
def submit_lineup(
    match_id: int,
    body: TeamLineupIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_captain),
):
    """队长提交名单：3 人各占一台 + 1 替补。整体校验，任何一人不合格整单拒绝。"""
    match = get_match_or_404(db, match_id)
    tid = _require_party(match, user)
    if not match.protocol_acceptances or not all(
        (match.protocol_acceptances or {}).get(str(t)) for t in (match.team_a_id, match.team_b_id)
    ):
        raise HTTPException(409, "双方尚未接受披露协议，不能提交名单")
    if boards_generated(db, match):
        raise HTTPException(409, "三盘已生成，不能再提交名单")
    if match.status not in ("pending", "open", "revealed"):
        raise HTTPException(409, "名单已公开生效或对局已结束，不能整体覆盖；换人须队长申请并经裁判确认")
    team = db.get(Team, tid)
    assert team is not None
    boards_in = [{"board": s.board, "player_id": s.player_id} for s in body.boards]
    normalized, sub, players = validate_lineup_submission(
        db, match, team, boards_in, body.substitute_id
    )

    current = latest_lineup(db, match, tid)
    if current is not None and current.status == "submitted" and current.was_public:
        # 公开后的整体覆盖只允许顺序协议的先交队在生成三盘前更正；
        # 其余情形必须走换人申请。先交队更正后，后交队基于旧名单的确认会被重核。
        can_revise_public = match.protocol == "sequential" and tid == match.first_team_id
        if not can_revise_public:
            raise HTTPException(409, "名单已公开生效，不能整体覆盖；换人须队长申请并经裁判确认")

    # 顺序模式：后交队须确认先交队当前版本（先交队更正后，后交队的旧确认自动失效）
    if match.protocol == "sequential" and tid != match.first_team_id:
        first = latest_lineup(db, match, match.first_team_id or -1)
        if not lineup_submitted(first) or not lineup_effective(db, first):
            raise HTTPException(409, "顺序协议下，后交队须先看到先交队的有效名单并确认后再提交")
        acks = match.acknowledgments or {}
        ack = acks.get(str(tid)) or {}
        if body.seen_revision != first.revision or int(ack.get("revision", 0)) != first.revision:
            raise HTTPException(
                409,
                f"先交队名单为第 {first.revision} 版，请重新查看并确认后再提交"
                f"（你基于的版本为 {body.seen_revision or ack.get('revision') or '无'}）",
            )

    revision = 1
    revisions = [
        r[0] for r in
        db.query(TeamLineup.revision)
        .filter(TeamLineup.match_id == match.id, TeamLineup.team_id == tid)
        .all()
    ]
    if revisions:
        revision = max(revisions) + 1
    if current is not None and current.status == "submitted":
        current.status = "void"  # 被新提交替代的未公开旧版本
    lineup = TeamLineup(
        match_id=match.id, team_id=tid, boards=normalized,
        substitute_id=sub.id if sub else None, status="submitted",
        revision=revision, submitted_by=user.display_name,
    )
    db.add(lineup)
    db.flush()
    refresh_disclosure_state(db, match)
    log_event(db, user.display_name, "team_lineup_submitted",
              {"match": match.number, "team": team.name, "revision": revision,
               "boards": normalized, "public": lineup.was_public})
    db.commit()
    return {
        "ok": True, "lineup": lineup_view(db, match, tid, user),
        "match_status": match.status,
        "public": lineup.was_public,
        "ordering": ordering_label(match, tid),
    }


@router.post("/matches/{match_id}/acknowledge")
def acknowledge_lineup(
    match_id: int,
    body: AckIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_captain),
):
    """顺序模式：后交队确认先交队名单版本。先交队更正后须重新确认。"""
    match = get_match_or_404(db, match_id)
    if match.protocol != "sequential":
        raise HTTPException(422, "同时揭示协议无需版本确认")
    tid = _require_party(match, user)
    if tid == match.first_team_id:
        raise HTTPException(422, "先交队无需确认自己的名单")
    if body.lineup_team_id != match.first_team_id:
        raise HTTPException(422, "只能确认先交队的名单")
    first = latest_lineup(db, match, match.first_team_id or -1)
    if not lineup_submitted(first) or first.revision != body.revision:  # type: ignore[union-attr]
        raise HTTPException(409, "该版本名单不存在或已被更正，请刷新后重新确认")
    if not lineup_effective(db, first):
        raise HTTPException(409, "先交队名单已失效，不能确认")
    record_acknowledgment(match, tid, body.revision)
    refresh_disclosure_state(db, match)
    log_event(db, user.display_name, "lineup_acknowledged",
              {"match": match.number, "revision": body.revision})
    db.commit()
    return {"ok": True, "match_status": match.status}


@router.post("/matches/{match_id}/lineup/withdraw")
def withdraw_lineup(
    match_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_captain),
):
    """公开前按协议撤回未生效提交；已公开则只能走换人申请。"""
    match = get_match_or_404(db, match_id)
    tid = _require_party(match, user)
    lu = latest_lineup(db, match, tid)
    if not lineup_submitted(lu):
        raise HTTPException(409, "当前没有可撤回的提交")
    if lu.was_public:  # type: ignore[union-attr]
        raise HTTPException(409, "名单已公开生效，不能撤回；如需换人请提交换人申请")
    if boards_generated(db, match):
        raise HTTPException(409, "三盘已生成，不能撤回名单")
    lu.status = "withdrawn"  # type: ignore[union-attr]
    refresh_disclosure_state(db, match)
    log_event(db, user.display_name, "team_lineup_withdrawn",
              {"match": match.number, "team": tid, "revision": lu.revision})  # type: ignore[union-attr]
    db.commit()
    return {"ok": True, "match_status": match.status}


# ---------------------------------------------------------------------------
# 裁判：生成三盘
# ---------------------------------------------------------------------------


@router.post("/matches/{match_id}/boards")
def generate_boards(
    match_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_staff),
):
    """裁判据双方名单生成三盘；名单必须齐全、有效，公开状态须已按协议生效。"""
    match = get_match_or_404(db, match_id)
    if boards_generated(db, match):
        raise HTTPException(409, "三盘已生成")
    if match.status != "revealed":
        raise HTTPException(409, "双方名单尚未按披露协议公开，不能生成三盘")
    lineups = {t: latest_lineup(db, match, t) for t in (match.team_a_id, match.team_b_id)}
    for t, lu in lineups.items():
        if not lineup_submitted(lu):
            raise HTTPException(409, "有队伍尚未提交名单")
        if not lineup_effective(db, lu):
            raise HTTPException(409, f"名单无效：{lineup_invalid_reason(db, lu)}")
    for lu in lineups.values():
        if len(lu.boards or []) != 3:  # type: ignore[union-attr]
            raise HTTPException(409, "名单不足三台")
    created = []
    for bno in (1, 2, 3):
        a_pid = int(next(s["player_id"] for s in lineups[match.team_a_id].boards if int(s["board"]) == bno))  # type: ignore[union-attr]
        b_pid = int(next(s["player_id"] for s in lineups[match.team_b_id].boards if int(s["board"]) == bno))  # type: ignore[union-attr]
        board = TeamBoard(match_id=match.id, board_no=bno,
                          team_a_player_id=a_pid, team_b_player_id=b_pid, status="open")
        db.add(board)
        created.append(board)
    match.status = "boards"
    log_event(db, user.display_name, "team_boards_generated",
              {"match": match.number, "boards": len(created)})
    db.commit()
    return match_view(db, match, user)


# ---------------------------------------------------------------------------
# 逐台结果（裁判）
# ---------------------------------------------------------------------------


def _board_or_404(db: Session, match: TeamMatch, board_no: int) -> TeamBoard:
    board = (
        db.query(TeamBoard)
        .filter(TeamBoard.match_id == match.id, TeamBoard.board_no == board_no)
        .first()
    )
    if board is None:
        raise HTTPException(404, "该台尚未生成")
    return board


def _player_use_conflicts(db: Session, match: TeamMatch) -> None:
    """逐台记录前的重复占台校验：同一队员不得跨台出现。"""
    boards = db.query(TeamBoard).filter(TeamBoard.match_id == match.id).all()
    seen: dict[int, set[int]] = {}
    for b in boards:
        for pid in (b.team_a_player_id, b.team_b_player_id):
            seen.setdefault(pid, set()).add(b.board_no)
    cross = {pid: nos for pid, nos in seen.items() if len(nos) > 1}
    if cross:
        names = {p.id: p.name for p in db.query(TeamPlayer).all()}
        detail = "；".join(
            f"{names.get(pid, '#' + str(pid))} 同时出现在台{','.join(map(str, sorted(nos)))}"
            for pid, nos in cross.items()
        )
        raise HTTPException(409, f"存在重复占台：{detail}")


@router.post("/matches/{match_id}/boards/{board_no}/result")
def record_board_result(
    match_id: int,
    board_no: int,
    body: TeamBoardResultIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_staff),
):
    """裁判逐台记录并确认：仅当台已生成且未确认；重复提交同结果幂等。"""
    match = get_match_or_404(db, match_id)
    board = _board_or_404(db, match, board_no)
    if board.status == "confirmed":
        if board.result == body.result:
            return {**match_view(db, match, user)}
        raise HTTPException(409, "该台结果已确认；如需变更请走裁判长更正（改判）")
    _player_use_conflicts(db, match)
    board.result = body.result
    board.result_source = "referee_confirmed"
    board.status = "confirmed"
    board.confirmed_at = utcnow()
    result = compute_team_result(db, match)
    log_event(db, user.display_name, "team_board_result",
              {"match": match.number, "board": board_no, "result": body.result,
               "team_result_ready": result is not None})
    db.commit()
    return {"ok": True, "match": match_view(db, match, user),
            "note": None if result is not None else "尚有台次未确认，整队结果暂不计分"}


@router.post("/matches/{match_id}/boards/{board_no}/rule")
def rule_board_result(
    match_id: int,
    board_no: int,
    body: TeamBoardRuleIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_chief),
):
    """裁判长裁定/更正单台结果（保留记录），并重算整队结果。"""
    match = get_match_or_404(db, match_id)
    board = _board_or_404(db, match, board_no)
    if board.status == "confirmed" and board.result == body.result:
        return {"ok": True, "match": match_view(db, match, user), "note": "结果相同，未变更"}
    old = board.result
    board.result = body.result
    board.result_source = "chief_ruling" if board.status != "confirmed" else "chief_corrected"
    board.status = "confirmed"
    board.confirmed_at = board.confirmed_at or utcnow()
    compute_team_result(db, match)
    log_event(db, user.display_name, "team_board_ruled",
              {"match": match.number, "board": board_no, "old": old,
               "new": body.result, "reason": body.reason})
    db.commit()
    return {"ok": True, "match": match_view(db, match, user)}


# ---------------------------------------------------------------------------
# 公开后的换人：队长申请 → 裁判确认 → 通知对方；已开盘不得换人
# ---------------------------------------------------------------------------


def _substitution_conflict(
    db: Session, match: TeamMatch, player_ids: list[int]
) -> None:
    if len(player_ids) != len(set(player_ids)):
        raise HTTPException(409, "换入队员与现有台次重复")


@router.post("/matches/{match_id}/substitutions", status_code=201)
def request_substitution(
    match_id: int,
    body: SubstitutionIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_captain),
):
    """公开后换人：队长申请（未开盘），裁判确认后生效并通知对方。"""
    match = get_match_or_404(db, match_id)
    tid = _require_party(match, user)
    if match.status not in ("revealed", "boards"):
        raise HTTPException(409, "名单未公开，请直接撤回后重新提交名单")
    board = _board_or_404(db, match, body.board_no)
    # 已开盘不得删除/换人
    if board.status != "open":
        raise HTTPException(409, "该台已开盘/已确认，不能换人")
    team = db.get(Team, tid)
    assert team is not None
    new_p = db.get(TeamPlayer, body.new_player_id)
    if new_p is None or new_p.team_id != tid or not new_p.approved:
        raise HTTPException(422, "换入队员必须是本队已核准队员")
    current_pid = board.team_a_player_id if tid == match.team_a_id else board.team_b_player_id
    if new_p.id == current_pid:
        raise HTTPException(422, "换入队员与该台当前队员相同")
    used: list[int] = []
    for b in db.query(TeamBoard).filter(TeamBoard.match_id == match.id).all():
        used.extend([b.team_a_player_id, b.team_b_player_id])
    if new_p.id in used:
        raise HTTPException(409, "换入队员已出现在本场其他台次（重复占台）")
    # 替补未上台不计占用；一旦要换上某台，就须核其是否已被其他进行中对局占用
    other = occupied_by_other_matches(db, [new_p.id], match.id)
    if other:
        raise HTTPException(422, f"换入队员已在其他进行中对局占用：{other[0][1]}")
    pending_overlap = (
        db.query(TeamSubstitution)
        .filter(TeamSubstitution.match_id == match.id,
                TeamSubstitution.status == "pending",
                TeamSubstitution.new_player_id == new_p.id,
                TeamSubstitution.board_no != body.board_no)
        .count()
    )
    if pending_overlap:
        raise HTTPException(409, "该换入队员已在另一台的待确认换人申请中（重复占台）")
    pending = (
        db.query(TeamSubstitution)
        .filter(TeamSubstitution.match_id == match.id,
                TeamSubstitution.board_no == body.board_no,
                TeamSubstitution.status == "pending")
        .all()
    )
    if pending:
        raise HTTPException(409, "该台已有待确认的换人申请（重复换人确认）")
    sub = TeamSubstitution(
        match_id=match.id, team_id=tid, board_no=body.board_no,
        old_player_id=int(current_pid), new_player_id=new_p.id,
        reason=body.reason, requested_by=user.display_name,
    )
    db.add(sub)
    log_event(db, user.display_name, "substitution_requested",
              {"match": match.number, "board": body.board_no,
               "team": team.name, "new": new_p.name})
    db.commit()
    return {"ok": True, "substitution_id": sub.id, "status": sub.status,
            "note": "待裁判确认；确认后通知对方"}


@router.get("/matches/{match_id}/substitutions")
def list_substitutions(
    match_id: int,
    db: Session = Depends(get_db),
    user: User | None = Depends(get_optional_user),
):
    match = get_match_or_404(db, match_id)
    names = {p.id: p.name for p in db.query(TeamPlayer).all()}
    rows = (
        db.query(TeamSubstitution).filter(TeamSubstitution.match_id == match.id)
        .order_by(TeamSubstitution.id.desc()).all()
    )
    viewer_tid = viewer_team_id(user)
    out = []
    for s in rows:
        if is_staff(user):
            pass
        elif viewer_tid in (match.team_a_id, match.team_b_id):
            # 本方可见全部；对方仅见已确认的换人（待确认申请不提前泄露）
            if s.team_id != viewer_tid and s.status != "confirmed":
                continue
        else:
            continue  # 服务端限制读取：无关者不可见
        out.append({
            "id": s.id, "team_id": s.team_id, "board_no": s.board_no,
            "old_player": names.get(s.old_player_id), "new_player": names.get(s.new_player_id),
            "reason": s.reason, "status": s.status, "requested_by": s.requested_by,
            "decided_by": s.decided_by,
        })
    return out


@router.post("/matches/{match_id}/substitutions/{sub_id}/confirm")
def confirm_substitution(
    match_id: int,
    sub_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_staff),
):
    """裁判确认换人：改写该台双方队员，作废旧名单，并通知对方。

    同一申请重复确认会被 409 拒绝（不会二次改写台次）。
    """
    match = get_match_or_404(db, match_id)
    sub = db.get(TeamSubstitution, sub_id)
    if sub is None or sub.match_id != match.id:
        raise HTTPException(404, "换人申请不存在")
    if sub.status == "confirmed":
        raise HTTPException(409, "该换人已确认，重复换人确认被拒绝")
    board = _board_or_404(db, match, sub.board_no)
    if board.status != "open":
        raise HTTPException(409, "该台已开盘/已确认，不能换人（已开盘不能删除或换人）")
    team = db.get(Team, sub.team_id)
    assert team is not None
    current_pid = board.team_a_player_id if sub.team_id == match.team_a_id else board.team_b_player_id
    if int(current_pid) != sub.old_player_id:
        raise HTTPException(409, "该台当前队员已变，请重新发起换人申请")
    new_p = db.get(TeamPlayer, sub.new_player_id)
    if new_p is None or new_p.team_id != sub.team_id or not new_p.approved:
        raise HTTPException(422, "换入队员资格已不符")
    # 重复占台：换入者不得已在本场其他台出现
    others = [
        bd.team_a_player_id for bd in db.query(TeamBoard).filter(
            TeamBoard.match_id == match.id, TeamBoard.board_no != sub.board_no).all()
    ] + [
        bd.team_b_player_id for bd in db.query(TeamBoard).filter(
            TeamBoard.match_id == match.id, TeamBoard.board_no != sub.board_no).all()
    ]
    if new_p.id in others:
        raise HTTPException(409, "换入队员已在本场其他台次（重复占台）")
    if sub.team_id == match.team_a_id:
        board.team_a_player_id = new_p.id
    else:
        board.team_b_player_id = new_p.id
    subs = list(board.substitutions or [])
    subs.append({"old_player_id": sub.old_player_id, "new_player_id": sub.new_player_id,
                 "reason": sub.reason, "requested_by": sub.requested_by,
                 "confirmed_by": user.display_name, "at": utcnow().isoformat()})
    board.substitutions = subs
    sub.status = "confirmed"
    sub.decided_by = user.display_name
    sub.decided_at = utcnow()
    # 原提交名单保留（审计），实际台次以 board 上的换人记录为准
    add_notice(match, opponent_team_id(match, sub.team_id), "substitution",
               f"{team.name} 台{sub.board_no} 换人：{new_p.name} 已经裁判确认，替换原队员")
    log_event(db, user.display_name, "substitution_confirmed",
              {"match": match.number, "board": sub.board_no,
               "team": team.name, "new": new_p.name})
    db.commit()
    return {"ok": True, "match": match_view(db, match, user)}


@router.get("/standings")
def team_standings(db: Session = Depends(get_db)):
    """团体分榜：仅累加三台全部确认后的整队结果；与个人积分各自保存。"""
    tournament = get_tournament(db)
    teams = db.query(Team).order_by(Team.id).all()
    played: dict[int, int] = {t.id: 0 for t in teams}
    score: dict[int, float] = {t.id: 0.0 for t in teams}
    won: dict[int, int] = {t.id: 0 for t in teams}
    drawn: dict[int, int] = {t.id: 0 for t in teams}
    lost: dict[int, int] = {t.id: 0 for t in teams}
    for res in (
        db.query(TeamResult)
        .join(TeamMatch, TeamResult.match_id == TeamMatch.id)
        .filter(TeamMatch.tournament_id == tournament.id)
        .all()
    ):
        m = db.get(TeamMatch, res.match_id)
        if m is None:
            continue
        played[m.team_a_id] += 1
        played[m.team_b_id] += 1
        score[m.team_a_id] += res.a_score
        score[m.team_b_id] += res.b_score
        if res.outcome == "a_win":
            won[m.team_a_id] += 1
            lost[m.team_b_id] += 1
        elif res.outcome == "b_win":
            won[m.team_b_id] += 1
            lost[m.team_a_id] += 1
        else:
            drawn[m.team_a_id] += 1
            drawn[m.team_b_id] += 1
    rows = []
    for t in teams:
        rows.append({
            "team": {"id": t.id, "code": t.code, "name": t.name, "color": t.color},
            "played": played[t.id], "points": round(score[t.id], 1),
            "won": won[t.id], "drawn": drawn[t.id], "lost": lost[t.id],
        })
    rows.sort(key=lambda r: (-r["points"], -r["won"], r["team"]["id"]))
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    return rows
