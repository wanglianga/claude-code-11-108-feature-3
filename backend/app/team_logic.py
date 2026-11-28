"""团体赛业务逻辑：名单、披露协议、逐台对局、整队结果。

与个人积分赛完全独立：团体队员、台次与团体分均单独存储，不进入个人积分。
"""
from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy.orm import Session

from .models import (
    Team,
    TeamBoard,
    TeamLineup,
    TeamMatch,
    TeamPlayer,
    TeamResult,
    User,
    utcnow,
)

ACTIVE_MATCH_STATUSES = ("pending", "open", "revealed", "boards")
BOARD_POINTS = {"a_win": (1.0, 0.0), "draw": (0.5, 0.5), "b_win": (0.0, 1.0)}


# ---------------------------------------------------------------------------
# 基础查询与序列化
# ---------------------------------------------------------------------------


def get_match_or_404(db: Session, match_id: int) -> TeamMatch:
    match = db.get(TeamMatch, match_id)
    if match is None:
        raise HTTPException(404, "团体对局不存在")
    return match


def get_team_or_404(db: Session, team_id: int) -> Team:
    team = db.get(Team, team_id)
    if team is None:
        raise HTTPException(404, "队伍不存在")
    return team


def team_out(db: Session, team: Team) -> dict:
    members = (
        db.query(TeamPlayer)
        .filter(TeamPlayer.team_id == team.id)
        .order_by(TeamPlayer.seed)
        .all()
    )
    return {
        "id": team.id, "code": team.code, "name": team.name,
        "color": team.color, "captain_username": team.captain_username,
        "approved_count": len([m for m in members if m.approved]),
        "players": [team_player_out(m) for m in members],
    }


def team_player_out(p: TeamPlayer) -> dict:
    return {
        "id": p.id, "team_id": p.team_id, "code": p.code, "name": p.name,
        "seed": p.seed, "approved": p.approved, "approved_by": p.approved_by,
    }


def opponent_team_id(match: TeamMatch, team_id: int) -> int:
    return match.team_b_id if team_id == match.team_a_id else match.team_a_id


def viewer_team_id(user: User | None) -> int | None:
    return user.team_id if user is not None and user.role == "captain" else None


def is_staff(user: User | None) -> bool:
    return user is not None and user.role in ("chief", "referee")


def ordering_label(match: TeamMatch, team_id: int) -> str:
    if match.protocol != "sequential":
        return "同时揭示（双方提交后一起公开）"
    if team_id == match.first_team_id:
        return "先交队（提交即公开）"
    return "后交队（先看对方名单再交，须确认对方版本）"


# ---------------------------------------------------------------------------
# 名单有效性
# ---------------------------------------------------------------------------


def latest_lineup(db: Session, match: TeamMatch, team_id: int) -> TeamLineup | None:
    return (
        db.query(TeamLineup)
        .filter(TeamLineup.match_id == match.id, TeamLineup.team_id == team_id)
        .order_by(TeamLineup.revision.desc(), TeamLineup.id.desc())
        .first()
    )


def lineup_submitted(lineup: TeamLineup | None) -> bool:
    return lineup is not None and lineup.status == "submitted"


def lineup_players(db: Session, lineup: TeamLineup | None) -> list[TeamPlayer]:
    if lineup is None:
        return []
    ids = [int(b["player_id"]) for b in (lineup.boards or [])]
    if lineup.substitute_id:
        ids.append(lineup.substitute_id)
    rows = db.query(TeamPlayer).filter(TeamPlayer.id.in_(ids)).all() if ids else []
    by_id = {p.id: p for p in rows}
    return [by_id[i] for i in ids if i in by_id]


def lineup_effective(db: Session, lineup: TeamLineup | None) -> bool:
    """名单有效：已提交、未作废，且名单内（含替补）队员资格仍在。"""
    if not lineup_submitted(lineup):
        return False
    for p in lineup_players(db, lineup):  # type: ignore[arg-type]
        if not p.approved or p.team_id != lineup.team_id:  # type: ignore[union-attr]
            return False
    return True


def lineup_invalid_reason(db: Session, lineup: TeamLineup | None) -> str:
    if lineup is None:
        return "尚未提交名单"
    if lineup.status == "void":
        return "名单因队员资格撤回/名单失效而作废，需重新提交"
    if lineup.status == "withdrawn":
        return "名单已撤回，尚未生效"
    for p in lineup_players(db, lineup):
        if not p.approved:
            return f"队员 {p.name} 的资格已被撤回，名单失效"
        if p.team_id != lineup.team_id:
            return f"队员 {p.name} 不属于本队，名单无效"
    return ""


# ---------------------------------------------------------------------------
# 资格与占用校验（一次性整体校验，任何一人不合格即整单拒绝）
# ---------------------------------------------------------------------------


def occupied_by_other_matches(
    db: Session, player_ids: list[int], exclude_match_id: int
) -> list[tuple[int, str]]:
    """返回 (team_player_id, 占用描述)：该队员是否已在其他进行中的团体对局占用。

    个人赛与团体赛各自独立存储，不做跨赛制占用。
    """
    conflicts: list[tuple[int, str]] = []
    if not player_ids:
        return conflicts
    other_matches = (
        db.query(TeamMatch)
        .filter(
            TeamMatch.id != exclude_match_id,
            TeamMatch.status.in_(ACTIVE_MATCH_STATUSES),
        )
        .all()
    )
    for om in other_matches:
        for board in db.query(TeamBoard).filter(TeamBoard.match_id == om.id).all():
            for pid in (board.team_a_player_id, board.team_b_player_id):
                if pid in player_ids:
                    conflicts.append((pid, f"已在第{om.number}场团体对局台{board.board_no}"))
        for lu in db.query(TeamLineup).filter(
            TeamLineup.match_id == om.id, TeamLineup.status == "submitted"
        ).all():
            for slot in lu.boards or []:
                pid = int(slot["player_id"])
                if pid in player_ids:
                    conflicts.append((pid, f"已列入第{om.number}场团体对局名单"))
        # 替补不计占用：真正换上台时才核（见 confirm_substitution）
    return conflicts


def validate_lineup_submission(
    db: Session,
    match: TeamMatch,
    team: Team,
    boards: list[dict],
    substitute_id: int | None,
) -> tuple[list[dict], TeamPlayer | None, list[TeamPlayer]]:
    """整体校验：台次、本队资格、核准状态、重复占台、替补、其他进行中对局占用。

    任何一项不合格都直接抛 422，绝不落库，避免“一人不合格却锁两台冒充交齐”。
    """
    normalized: list[dict] = []
    if len(boards) != 3:
        raise HTTPException(422, f"名单必须恰好 3 人上台（当前 {len(boards)} 人），不能少台或多台")
    seen_boards: set[int] = set()
    seen_players: set[int] = set()
    for slot in boards:
        bno = int(slot["board"])
        pid = int(slot["player_id"])
        if bno in seen_boards:
            raise HTTPException(422, f"重复占台：台{bno} 被安排了不止一人")
        if bno not in (1, 2, 3):
            raise HTTPException(422, "台次必须是 1、2、3")
        if pid in seen_players:
            raise HTTPException(422, "重复占台：同一队员被安排到多台")
        seen_boards.add(bno)
        seen_players.add(pid)
        normalized.append({"board": bno, "player_id": pid})
    if seen_boards != {1, 2, 3}:
        raise HTTPException(422, "台次必须恰好覆盖 1、2、3 三台")
    if substitute_id is not None and substitute_id in seen_players:
        raise HTTPException(422, "替补不能与上台三人重复")

    all_ids = list(seen_players)
    if substitute_id is not None:
        all_ids.append(substitute_id)
    players = db.query(TeamPlayer).filter(TeamPlayer.id.in_(all_ids)).all()
    by_id = {p.id: p for p in players}
    problems: list[str] = []
    for pid in sorted(seen_players):
        p = by_id.get(pid)
        if p is None:
            problems.append(f"队员#{pid} 不存在")
            continue
        if p.team_id != team.id:
            problems.append(f"{p.name}（{p.code}）不是{team.name}队员")
        elif not p.approved:
            problems.append(f"{p.name}（{p.code}）尚未核准，不能上台")
    sub: TeamPlayer | None = None
    if substitute_id is not None:
        sub = by_id.get(substitute_id)
        if sub is None:
            problems.append(f"替补队员#{substitute_id} 不存在")
        elif sub.team_id != team.id:
            problems.append(f"替补 {sub.name} 不是{team.name}队员")
        elif not sub.approved:
            problems.append(f"替补 {sub.name} 尚未核准")
    if problems:
        raise HTTPException(422, "名单校验失败，整单未保存（一人不合格不能锁两台冒充交齐）："
                             + "；".join(problems))

    # 占用只核实际登台的三位（替补未上场不计占用；真正换上台时再核）
    conflicts = occupied_by_other_matches(db, sorted(seen_players), match.id)
    if conflicts:
        names = {p.id: p.name for p in players}
        detail = "；".join(f"{names.get(pid, '#' + str(pid))} {where}" for pid, where in conflicts)
        raise HTTPException(422, "名单校验失败，整单未保存：以下队员已在其他进行中的对局占用："
                             + detail)
    normalized.sort(key=lambda s: s["board"])
    return normalized, sub, [by_id[i] for i in sorted(seen_players)]


def lineup_used_player_ids(db: Session, match: TeamMatch) -> set[int]:
    used: set[int] = set()
    for team_id in (match.team_a_id, match.team_b_id):
        lu = latest_lineup(db, match, team_id)
        if lineup_submitted(lu):
            for slot in lu.boards or []:  # type: ignore[union-attr]
                used.add(int(slot["player_id"]))
    for board in db.query(TeamBoard).filter(TeamBoard.match_id == match.id).all():
        used.add(board.team_a_player_id)
        used.add(board.team_b_player_id)
    return used


# ---------------------------------------------------------------------------
# 披露：公开状态、顺序确认
# ---------------------------------------------------------------------------


def _mark_public(lineup: TeamLineup) -> None:
    if lineup.status == "submitted":
        lineup.was_public = True


def lineup_visible(
    db: Session, match: TeamMatch, team_id: int, viewer_team: int | None, staff: bool
) -> tuple[bool, str]:
    """服务端可见性判定：不是只藏页面，接口层直接拒绝读取。

    可见范围：本队队长、对方队长（仅在该名单已按披露协议公开后）、裁判。
    公开也仅对交战双方与裁判生效，旁观者（含匿名）始终不可读。
    """
    if staff:
        return True, "裁判可查看"
    lineup = latest_lineup(db, match, team_id)
    if viewer_team == team_id:
        return True, "本队名单"
    if lineup is None:
        return False, "对方尚未提交名单"
    if lineup.was_public and viewer_team is not None and viewer_team == opponent_team_id(match, team_id):
        return True, "已按披露协议公开"
    if match.protocol == "simultaneous":
        return False, "同时揭示协议：需双方均提交后一起公开"
    return False, "顺序协议：对方尚未公开"


def acknowledgment_valid(db: Session, match: TeamMatch) -> bool:
    if match.protocol != "sequential":
        return True
    first = latest_lineup(db, match, match.first_team_id or -1)
    if first is None or first.status != "submitted":
        return False
    acks = match.acknowledgments or {}
    ack = acks.get(str(opponent_team_id(match, match.first_team_id)))  # type: ignore[arg-type]
    return bool(ack) and int(ack.get("revision", 0)) == first.revision


def refresh_disclosure_state(db: Session, match: TeamMatch) -> None:
    """按协议重算公开状态与“待公开/已揭示”。

    顺序协议要点：
    - 先交队提交即公开（其更正也立即公开，后交队必须基于新版本重新确认）；
    - 后交队须确认先交队当前版本后才能提交，双方有效名单齐备后才算“已揭示”；
    - 先交队更正或资格撤回，会让后交队基于旧名单的确认失效并作废其后交名单。
    """
    if match.status == "completed":
        return
    lineups = {tid: latest_lineup(db, match, tid) for tid in (match.team_a_id, match.team_b_id)}
    if match.protocol == "simultaneous":
        if all(lineup_submitted(lu) and lineup_effective(db, lu) for lu in lineups.values()):
            for lu in lineups.values():
                _mark_public(lu)  # type: ignore[arg-type]
            if match.status != "boards":
                match.status = "revealed"
            if match.revealed_at is None:
                match.revealed_at = utcnow()
        elif match.status == "revealed":
            match.status = "open"
        return

    first = match.first_team_id
    second = opponent_team_id(match, first) if first is not None else None
    first_lu = lineups.get(first) if first is not None else None
    second_lu = lineups.get(second) if second is not None else None
    if lineup_submitted(first_lu) and lineup_effective(db, first_lu):
        _mark_public(first_lu)  # type: ignore[arg-type]
    if lineup_submitted(second_lu) and lineup_effective(db, second_lu):
        _mark_public(second_lu)  # type: ignore[arg-type]

    # 先交队名单变更/失效 → 后交队基于旧版本的确认与提交一并失效
    if second is not None and lineup_submitted(second_lu):
        if not lineup_submitted(first_lu) or not lineup_effective(db, first_lu):
            second_lu.status = "void"  # type: ignore[union-attr]
            add_notice(match, second, "first_lineup_changed" if lineup_submitted(first_lu)
                       else "first_lineup_invalid",
                       "先交队名单已失效/更正，你在旧名单上的确认与提交已作废，请重新查看并确认")
        elif not acknowledgment_valid(db, match):
            second_lu.status = "void"  # type: ignore[union-attr]
            add_notice(match, second, "first_lineup_changed",
                       f"先交队名单已更新为第{first_lu.revision}版，你基于旧版本的确认已失效，请重新确认后再提交")  # type: ignore[union-attr]

    if (
        lineup_submitted(first_lu) and lineup_submitted(second_lu)
        and lineup_effective(db, first_lu) and lineup_effective(db, second_lu)
        and acknowledgment_valid(db, match)
    ):
        if match.status != "boards":
            match.status = "revealed"
        if match.revealed_at is None:
            match.revealed_at = utcnow()
    elif match.status == "revealed":
        match.status = "open"


def record_acknowledgment(match: TeamMatch, team_id: int, revision: int) -> None:
    acks = dict(match.acknowledgments or {})
    acks[str(team_id)] = {"revision": revision, "at": utcnow().isoformat()}
    match.acknowledgments = acks


def add_notice(match: TeamMatch, to_team_id: int, kind: str, text: str) -> None:
    notices = list(match.notices or [])
    notices.append({
        "ts": utcnow().isoformat(), "to_team_id": to_team_id,
        "kind": kind, "text": text,
    })
    match.notices = notices


def boards_generated(db: Session, match: TeamMatch) -> bool:
    return db.query(TeamBoard).filter(TeamBoard.match_id == match.id).count() > 0


# ---------------------------------------------------------------------------
# 逐台与整队结果
# ---------------------------------------------------------------------------


def board_out(db: Session, board: TeamBoard, players_by_id: dict[int, TeamPlayer]) -> dict:
    def pout(pid: int) -> dict:
        p = players_by_id.get(pid)
        return {"id": pid, "code": p.code if p else "?", "name": p.name if p else f"#{pid}"}

    return {
        "id": board.id, "board_no": board.board_no,
        "team_a_player": pout(board.team_a_player_id),
        "team_b_player": pout(board.team_b_player_id),
        "status": board.status, "result": board.result,
        "result_source": board.result_source,
        "substitutions": board.substitutions or [],
        "confirmed_at": board.confirmed_at.isoformat() if board.confirmed_at else None,
    }


def compute_team_result(db: Session, match: TeamMatch) -> TeamResult | None:
    """仅三台全部确认后才相加：胜 1、和 0.5、负 0；未结台次绝不计 0。"""
    boards = (
        db.query(TeamBoard)
        .filter(TeamBoard.match_id == match.id)
        .order_by(TeamBoard.board_no)
        .all()
    )
    if len(boards) != 3 or any(b.status != "confirmed" or b.result not in BOARD_POINTS for b in boards):
        return None
    a_score = b_score = 0.0
    for b in boards:
        a, c = BOARD_POINTS[b.result]
        a_score += a
        b_score += c
    a_score, b_score = round(a_score, 1), round(b_score, 1)
    outcome = "a_win" if a_score > b_score else ("b_win" if b_score > a_score else "draw")
    result = db.query(TeamResult).filter(TeamResult.match_id == match.id).first()
    if result is None:
        result = TeamResult(match_id=match.id, a_score=a_score, b_score=b_score, outcome=outcome)
        db.add(result)
    else:
        result.a_score, result.b_score, result.outcome = a_score, b_score, outcome
    if match.status != "completed":
        match.status = "completed"
    return result


def team_result_out(db: Session, match: TeamMatch, result: TeamResult | None) -> dict | None:
    if result is None:
        return None
    return {
        "a_score": result.a_score, "b_score": result.b_score,
        "outcome": result.outcome,
        "team_a": match.team_a.name if match.team_a else "",  # type: ignore[attr-defined]
        "team_b": match.team_b.name if match.team_b else "",  # type: ignore[attr-defined]
    }


# ---------------------------------------------------------------------------
# 视图（按请求者做服务端可见性裁剪）
# ---------------------------------------------------------------------------


def lineup_view(
    db: Session, match: TeamMatch, team_id: int, viewer: User | None
) -> dict:
    lineup = latest_lineup(db, match, team_id)
    visible, reason = lineup_visible(db, match, team_id, viewer_team_id(viewer), is_staff(viewer))
    if not visible:
        return {"team_id": team_id, "visible": False, "reason": reason}
    players_by_id = {p.id: p for p in lineup_players(db, lineup)} if lineup else {}
    return {
        "team_id": team_id,
        "visible": True,
        "reason": reason,
        "status": lineup.status if lineup else "none",
        "revision": lineup.revision if lineup else 0,
        "was_public": bool(lineup.was_public) if lineup else False,
        "valid": lineup_effective(db, lineup),
        "invalid_reason": lineup_invalid_reason(db, lineup),
        "submitted_at": lineup.submitted_at.isoformat() if lineup else None,
        "submitted_by": lineup.submitted_by if lineup else None,
        "boards": [
            {
                "board": int(slot["board"]),
                "player": team_player_out(players_by_id[int(slot["player_id"])])
                if int(slot["player_id"]) in players_by_id else None,
            }
            for slot in (lineup.boards or [])  # type: ignore[union-attr]
        ] if lineup else [],
        "substitute": team_player_out(players_by_id[lineup.substitute_id])
        if lineup and lineup.substitute_id in players_by_id else None,
    }


def match_view(db: Session, match: TeamMatch, viewer: User | None) -> dict:
    a, b = match.team_a, match.team_b  # type: ignore[misc]
    acceptances = match.protocol_acceptances or {}
    viewer_tid = viewer_team_id(viewer)
    boards = (
        db.query(TeamBoard).filter(TeamBoard.match_id == match.id)
        .order_by(TeamBoard.board_no).all()
    )
    board_players = {p.id: p for p in db.query(TeamPlayer).all()}
    result = db.query(TeamResult).filter(TeamResult.match_id == match.id).first()
    lineups = {tid: latest_lineup(db, match, tid) for tid in (match.team_a_id, match.team_b_id)}
    first_lu = lineups.get(match.first_team_id) if match.first_team_id else None
    ack = (match.acknowledgments or {}).get(
        str(opponent_team_id(match, match.first_team_id)) if match.first_team_id else ""
    )
    confirmed = [bd for bd in boards if bd.status == "confirmed"]
    pending = [bd for bd in boards if bd.status != "confirmed"]
    # 通知只对裁判与接收方队长可见
    notices = [
        n for n in (match.notices or [])
        if is_staff(viewer)
        or (viewer_tid is not None and viewer_tid in (match.team_a_id, match.team_b_id)
            and n.get("to_team_id") == viewer_tid)
    ]
    return {
        "id": match.id,
        "number": match.number,
        "status": match.status,
        "protocol": match.protocol,
        "first_team_id": match.first_team_id,
        "revealed_at": match.revealed_at.isoformat() if match.revealed_at else None,
        "teams": {"a": team_out(db, a), "b": team_out(db, b)},
        "protocol_acceptances": {
            tid: (acceptances.get(str(tid)) or None) for tid in (match.team_a_id, match.team_b_id)
        },
        "both_accepted": all(acceptances.get(str(tid)) for tid in (match.team_a_id, match.team_b_id)),
        "viewer_team_id": viewer_tid,
        "lineups": {
            str(tid): lineup_view(db, match, tid, viewer)
            for tid in (match.team_a_id, match.team_b_id)
        },
        "sequential_ack": {
            "required": match.protocol == "sequential",
            "valid": acknowledgment_valid(db, match),
            "first_revision": first_lu.revision if first_lu else 0,
            "recorded": ack,
        },
        "boards": [board_out(db, bd, board_players) for bd in boards],
        "board_summary": {
            "total": len(boards), "confirmed": len(confirmed), "pending": len(pending),
        },
        "team_result": team_result_out(db, match, result),
        "pending_message": (
            None if result is not None else
            f"尚有 {len(pending)} 台未确认，整队结果不计分（未结台次不按 0 计）"
            if boards else "裁判尚未根据名单生成三盘"
        ),
        "notices": notices,
    }
