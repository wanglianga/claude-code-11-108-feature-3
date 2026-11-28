from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Attendance, Game, Player, Round, User
from ..pairing import EnginePlayer, generate_candidates
from ..schemas import ApproveIn, CheckinIn
from ..security import require_chief, require_staff
from ..services import (
    bye_used,
    compute_points,
    current_round,
    get_tournament,
    log_event,
    met_pairs,
    present_player_ids,
)

router = APIRouter(prefix="/api/rounds", tags=["rounds"])


def round_out(db: Session, rnd: Round) -> dict:
    games = (
        db.query(Game)
        .filter(Game.round_id == rnd.id)
        .order_by(Game.table_no)
        .all()
    )
    return {
        "id": rnd.id,
        "number": rnd.number,
        "status": rnd.status,
        "approved_label": rnd.approved_label,
        "approved_explanation": rnd.approved_explanation,
        "cost_diff": rnd.cost_diff,
        "cost_club": rnd.cost_club,
        "game_counts": {
            "total": len([g for g in games if not g.is_bye]),
            "bye": len([g for g in games if g.is_bye]),
            "confirmed": len([g for g in games if g.status == "confirmed"]),
        },
    }


@router.get("/current")
def get_current(db: Session = Depends(get_db)):
    tournament = get_tournament(db)
    rnd = current_round(db, tournament.id)
    if rnd is None:
        raise HTTPException(404, "尚未创建轮次")
    present = present_player_ids(db, rnd.id)
    players = {p.id: p for p in db.query(Player).all()}
    return {
        "tournament": {"id": tournament.id, "name": tournament.name},
        "round": round_out(db, rnd),
        "attendance": [
            {
                "player_id": pid,
                "code": players[pid].code,
                "name": players[pid].name,
                "club": players[pid].club,
            }
            for pid in present
            if pid in players
        ],
    }


@router.post("/next", status_code=201)
def create_next_round(
    db: Session = Depends(get_db), user: User = Depends(require_chief)
):
    tournament = get_tournament(db)
    rnd = current_round(db, tournament.id)
    if rnd is None:
        number = 1
    else:
        if rnd.status != "completed":
            raise HTTPException(409, f"第{rnd.number}轮尚未完成，不能进入下一轮")
        number = rnd.number + 1
    new_round = Round(tournament_id=tournament.id, number=number, status="preparing")
    db.add(new_round)
    db.flush()
    log_event(db, user.display_name, "round_created", {"round": number})
    db.commit()
    return round_out(db, new_round)


def _get_round_or_404(db: Session, round_id: int) -> Round:
    rnd = db.get(Round, round_id)
    if rnd is None:
        raise HTTPException(404, "轮次不存在")
    return rnd


def _clear_draft_games(db: Session, rnd: Round, actor: str) -> None:
    drafts = db.query(Game).filter(Game.round_id == rnd.id, Game.status == "draft").all()
    if drafts:
        for g in drafts:
            db.delete(g)
        rnd.approved_label = None
        rnd.approved_explanation = None
        rnd.cost_diff = None
        rnd.cost_club = None
        rnd.snapshot_attendance = None
        rnd.snapshot_points = None
        log_event(db, actor, "draft_cleared", {"round": rnd.number})


@router.post("/{round_id}/checkin")
def checkin(
    round_id: int,
    body: CheckinIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_staff),
):
    rnd = _get_round_or_404(db, round_id)
    if rnd.status != "preparing":
        raise HTTPException(409, "轮次已发布，出席名单已锁定")
    player = db.get(Player, body.player_id)
    if player is None:
        raise HTTPException(404, "选手不存在")
    row = (
        db.query(Attendance)
        .filter(Attendance.round_id == rnd.id, Attendance.player_id == player.id)
        .first()
    )
    if row is None:
        db.add(Attendance(round_id=rnd.id, player_id=player.id, status="present"))
    else:
        row.status = "present"
    log_event(db, user.display_name, "checkin", {"round": rnd.number, "player": player.name})
    db.commit()
    return {"ok": True}


@router.post("/{round_id}/checkin_all")
def checkin_all(
    round_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_staff),
):
    rnd = _get_round_or_404(db, round_id)
    if rnd.status != "preparing":
        raise HTTPException(409, "轮次已发布，出席名单已锁定")
    players = db.query(Player).all()
    for p in players:
        row = (
            db.query(Attendance)
            .filter(Attendance.round_id == rnd.id, Attendance.player_id == p.id)
            .first()
        )
        if row is None:
            db.add(Attendance(round_id=rnd.id, player_id=p.id, status="present"))
        else:
            row.status = "present"
    log_event(db, user.display_name, "checkin_all", {"round": rnd.number})
    db.commit()
    return {"ok": True, "count": len(players)}


@router.post("/{round_id}/withdraw")
def withdraw(
    round_id: int,
    body: CheckinIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_staff),
):
    rnd = _get_round_or_404(db, round_id)
    if rnd.status != "preparing":
        raise HTTPException(409, "轮次已发布，不能再办理退赛（已开赛的对局不可重排删除）")
    row = (
        db.query(Attendance)
        .filter(Attendance.round_id == rnd.id, Attendance.player_id == body.player_id)
        .first()
    )
    if row is None or row.status != "present":
        raise HTTPException(404, "该选手本轮未登记出席")
    row.status = "withdrawn"
    player = db.get(Player, body.player_id)
    log_event(db, user.display_name, "withdraw",
              {"round": rnd.number, "player": player.name if player else body.player_id})
    db.commit()
    return {"ok": True}


@router.get("/{round_id}/attendance")
def attendance(round_id: int, db: Session = Depends(get_db)):
    rnd = _get_round_or_404(db, round_id)
    rows = db.query(Attendance).filter(Attendance.round_id == rnd.id).all()
    players = {p.id: p for p in db.query(Player).all()}
    return [
        {
            "player_id": r.player_id,
            "status": r.status,
            "code": players[r.player_id].code,
            "name": players[r.player_id].name,
            "club": players[r.player_id].club,
        }
        for r in rows
        if r.player_id in players
    ]


@router.post("/{round_id}/candidates")
def candidates(
    round_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_staff),
):
    """生成可解释候选对阵：枚举全部合法匹配，给出代价与取舍说明。"""
    rnd = _get_round_or_404(db, round_id)
    if rnd.status != "preparing":
        raise HTTPException(409, "轮次已发布，不能重新编排")
    tournament = get_tournament(db)
    present = present_player_ids(db, rnd.id)
    points = compute_points(db, tournament.id)
    players = {
        p.id: p for p in db.query(Player).filter(Player.id.in_(present)).all()
    }
    engine_players = [
        EnginePlayer(
            id=pid,
            code=players[pid].code,
            name=players[pid].name,
            club=players[pid].club,
            seed=players[pid].seed,
            points=points.get(pid, 0.0),
        )
        for pid in present
        if pid in players
    ]
    result = generate_candidates(
        engine_players,
        met_pairs(db, tournament.id, exclude_round_id=rnd.id),
        bye_used(db, tournament.id),
    )
    if not result.candidates:
        raise HTTPException(422, result.diagnostic or "无合法对阵，请裁判处理")
    log_event(db, user.display_name, "candidates_generated",
              {"round": rnd.number, "count": len(result.candidates)})
    db.commit()
    return {
        "candidates": [
            {
                "games": [[a, b] for a, b in c.pairs],
                "bye": c.bye,
                "total_diff": c.total_diff,
                "same_club": c.same_club,
                "label": c.label,
                "explanation": c.explanation,
            }
            for c in result.candidates
        ]
    }


@router.post("/{round_id}/approve")
def approve(
    round_id: int,
    body: ApproveIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_staff),
):
    """批准一个候选：服务端重新校验全部硬限制后落库为草稿对局。"""
    rnd = _get_round_or_404(db, round_id)
    if rnd.status != "preparing":
        raise HTTPException(409, "轮次已发布，不能重新编排")
    tournament = get_tournament(db)
    present = set(present_player_ids(db, rnd.id))
    if not present:
        raise HTTPException(422, "当前无人确认出席，无法批准对阵")

    flat = [pid for pair in body.games for pid in pair]
    if body.bye is not None:
        flat.append(body.bye)
    if len(flat) != len(set(flat)):
        raise HTTPException(422, "同一选手被安排了多局（硬限制：每人每轮最多一局）")
    if set(flat) != present:
        raise HTTPException(422, "候选未恰好覆盖全部确认出席者，请重新生成候选")
    if len(present) % 2 == 0 and body.bye is not None:
        raise HTTPException(422, "出席人数为偶数，不应安排轮空")
    if len(present) % 2 == 1 and body.bye is None:
        raise HTTPException(422, "出席人数为奇数，必须安排一人轮空")
    if body.bye is not None and body.bye in bye_used(db, tournament.id):
        raise HTTPException(422, "该选手本届已轮空过（硬限制：每人最多一次）")
    met = met_pairs(db, tournament.id, exclude_round_id=rnd.id)
    for a, b in body.games:
        if a == b:
            raise HTTPException(422, "不能与自己对阵")
        if frozenset((a, b)) in met:
            raise HTTPException(422, "存在历史已相遇对阵（硬限制：不得重配）")

    points = compute_points(db, tournament.id)
    players = {p.id: p for p in db.query(Player).all()}
    total_diff = sum(abs(points.get(a, 0.0) - points.get(b, 0.0)) for a, b in body.games)
    same_club = sum(1 for a, b in body.games if players[a].club == players[b].club)

    _clear_draft_games(db, rnd, user.display_name)
    ordered = sorted(
        body.games,
        key=lambda pr: (-(points.get(pr[0], 0.0) + points.get(pr[1], 0.0)),
                        min(players[pr[0]].seed, players[pr[1]].seed)),
    )
    for table_no, (a, b) in enumerate(ordered, 1):
        db.add(Game(round_id=rnd.id, table_no=table_no, player1_id=a,
                    player2_id=b, is_bye=False, status="draft"))
    if body.bye is not None:
        db.add(Game(round_id=rnd.id, table_no=len(ordered) + 1, player1_id=body.bye,
                    player2_id=None, is_bye=True, status="draft"))
    rnd.approved_label = body.label or "人工提交方案"
    rnd.approved_explanation = body.note
    rnd.cost_diff = total_diff
    rnd.cost_club = same_club
    rnd.snapshot_attendance = sorted(present)
    rnd.snapshot_points = {str(pid): points.get(pid, 0.0) for pid in present}
    log_event(db, user.display_name, "candidate_approved", {
        "round": rnd.number, "games": len(body.games), "bye": body.bye,
        "total_diff": total_diff, "same_club": same_club,
    })
    db.commit()
    return {"ok": True, "total_diff": total_diff, "same_club": same_club}


@router.post("/{round_id}/publish")
def publish(
    round_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_chief),
):
    """发布前复核出席与积分快照；发布后选手确认对手，轮空即时确认得分。"""
    rnd = _get_round_or_404(db, round_id)
    if rnd.status != "preparing":
        raise HTTPException(409, "本轮已发布")
    drafts = db.query(Game).filter(Game.round_id == rnd.id, Game.status == "draft").all()
    if not drafts:
        raise HTTPException(422, "尚未批准任何候选对阵")

    tournament = get_tournament(db)
    present = sorted(present_player_ids(db, rnd.id))
    if rnd.snapshot_attendance is not None and present != list(rnd.snapshot_attendance):
        raise HTTPException(409, "出席名单在批准候选后发生变化，请重新生成并批准候选")
    points = compute_points(db, tournament.id)
    current_snapshot = {str(pid): points.get(pid, 0.0) for pid in present}
    if rnd.snapshot_points is not None and current_snapshot != dict(rnd.snapshot_points):
        raise HTTPException(409, "确认积分在批准候选后发生变化（可能有改判），请重新生成并批准候选")

    # 发布前再校验一次硬限制
    met = met_pairs(db, tournament.id, exclude_round_id=rnd.id)
    seen: set[int] = set()
    for g in drafts:
        if g.is_bye:
            continue
        for pid in (g.player1_id, g.player2_id):
            if pid in seen:
                raise HTTPException(409, "存在一人多局，禁止发布")
            seen.add(pid)
        if frozenset((g.player1_id, g.player2_id)) in met:
            raise HTTPException(409, "存在历史已相遇对阵，禁止发布")

    for g in drafts:
        if g.is_bye:
            g.status = "confirmed"
            g.result = "p1_win"
            g.result_source = "bye"
            from ..models import utcnow
            g.confirmed_at = utcnow()
        else:
            g.status = "pending"
    rnd.status = "published"
    log_event(db, user.display_name, "round_published", {"round": rnd.number})
    db.commit()
    return round_out(db, rnd)
