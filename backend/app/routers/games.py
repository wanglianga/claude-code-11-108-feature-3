from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Game, Player, Report, Round, User, utcnow
from ..schemas import ConfirmIn, CorrectIn, PlayerReportIn, RefereeReportIn, RuleIn
from ..security import require_chief, require_staff
from ..services import RESULT_POINTS, check_round_completion, log_event

router = APIRouter(prefix="/api/games", tags=["games"])


def game_out(db: Session, g: Game) -> dict:
    players = {p.id: p for p in db.query(Player).all()}

    def pout(pid):
        p = players.get(pid)
        return None if p is None else {
            "id": p.id, "code": p.code, "name": p.name,
            "club": p.club, "seed": p.seed,
        }

    return {
        "id": g.id,
        "round_id": g.round_id,
        "round_number": g.round.number,
        "table_no": g.table_no,
        "is_bye": g.is_bye,
        "status": g.status,
        "result": g.result,
        "result_source": g.result_source,
        "p1_confirmed": g.p1_confirmed,
        "p2_confirmed": g.p2_confirmed,
        "player1": pout(g.player1_id),
        "player2": pout(g.player2_id),
        "reports": [
            {
                "reporter_type": r.reporter_type,
                "result": r.result,
                "reporter_name": r.reporter_name,
                "created_at": r.created_at.isoformat(),
            }
            for r in sorted(g.reports, key=lambda r: r.created_at)
        ],
    }


@router.get("/{game_id}")
def get_game(game_id: int, db: Session = Depends(get_db)):
    g = db.get(Game, game_id)
    if g is None:
        raise HTTPException(404, "对局不存在")
    return game_out(db, g)


@router.get("")
def list_games(round_id: int, db: Session = Depends(get_db)):
    games = (
        db.query(Game)
        .filter(Game.round_id == round_id)
        .order_by(Game.table_no)
        .all()
    )
    return [game_out(db, g) for g in games]


def _get_game_or_404(db: Session, game_id: int) -> Game:
    g = db.get(Game, game_id)
    if g is None:
        raise HTTPException(404, "对局不存在")
    return g


@router.post("/{game_id}/confirm")
def confirm_opponent(game_id: int, body: ConfirmIn, db: Session = Depends(get_db)):
    """选手确认本轮对手（发布后、开赛前）。"""
    g = _get_game_or_404(db, game_id)
    if g.is_bye:
        raise HTTPException(422, "轮空无需确认")
    if g.status not in ("pending", "ready"):
        raise HTTPException(409, f"当前状态（{g.status}）不能确认对手")
    if body.player_id == g.player1_id:
        g.p1_confirmed = True
    elif body.player_id == g.player2_id:
        g.p2_confirmed = True
    else:
        raise HTTPException(403, "您不是本局选手")
    if g.p1_confirmed and g.p2_confirmed:
        g.status = "ready"
    player = db.get(Player, body.player_id)
    log_event(db, player.name if player else str(body.player_id),
              "opponent_confirmed", {"game": g.id, "table": g.table_no})
    db.commit()
    return game_out(db, g)


@router.post("/{game_id}/start")
def start_game(
    game_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_staff),
):
    """现场真正开赛才锁局；开赛后不可重排删除。"""
    g = _get_game_or_404(db, game_id)
    if g.is_bye:
        raise HTTPException(422, "轮空无需开赛")
    if g.status == "started":
        return game_out(db, g)  # 幂等
    if g.status != "ready":
        raise HTTPException(409, "双方选手尚未全部确认对手，不能开赛")
    g.status = "started"
    log_event(db, user.display_name, "game_started",
              {"game": g.id, "table": g.table_no})
    db.commit()
    return game_out(db, g)


def _latest_reports(g: Game) -> dict[str, Report]:
    latest: dict[str, Report] = {}
    for r in sorted(g.reports, key=lambda r: r.created_at):
        latest[r.reporter_type] = r
    return latest


def _evaluate(g: Game) -> None:
    """双方一致则确认计分；双方冲突则进入争议待裁判长裁定。"""
    if g.status == "confirmed":
        return
    latest = _latest_reports(g)
    p1 = latest.get("player1")
    p2 = latest.get("player2")
    if p1 is not None and p2 is not None:
        if p1.result == p2.result:
            g.status = "confirmed"
            g.result = p1.result
            g.result_source = "players_agreed"
            g.confirmed_at = utcnow()
        else:
            g.status = "disputed"
    elif p1 is not None or p2 is not None or latest.get("referee") is not None:
        g.status = "reported"


def _insert_report(db: Session, g: Game, reporter_type: str, result: str, name: str) -> bool:
    """插入一条报分；完全相同（同人同结果）的重复提交幂等忽略。返回是否为新记录。"""
    existing = (
        db.query(Report)
        .filter(
            Report.game_id == g.id,
            Report.reporter_type == reporter_type,
            Report.result == result,
        )
        .first()
    )
    if existing is not None:
        return False
    db.add(Report(game_id=g.id, reporter_type=reporter_type, result=result,
                  reporter_name=name))
    try:
        db.flush()
        return True
    except IntegrityError:
        # 并发下同内容提交撞唯一约束：重复结赛只计一次
        db.rollback()
        return False


@router.post("/{game_id}/player_report")
def player_report(game_id: int, body: PlayerReportIn, db: Session = Depends(get_db)):
    g = _get_game_or_404(db, game_id)
    if g.is_bye:
        raise HTTPException(422, "轮空无需报分")
    if g.status == "confirmed":
        return {**game_out(db, g), "note": "结果已确认，重复结赛只计一次"}
    if g.status not in ("started", "reported", "disputed"):
        raise HTTPException(409, "对局尚未开赛，不能报分")
    if body.player_id == g.player1_id:
        reporter = "player1"
    elif body.player_id == g.player2_id:
        reporter = "player2"
    else:
        raise HTTPException(403, "您不是本局选手")
    player = db.get(Player, body.player_id)
    _insert_report(db, g, reporter, body.result, player.name if player else "")
    g = db.get(Game, game_id)
    _evaluate(g)
    rnd = db.get(Round, g.round_id)
    check_round_completion(db, rnd)
    log_event(db, player.name if player else str(body.player_id), "player_report",
              {"game": g.id, "result": body.result, "status": g.status})
    db.commit()
    return game_out(db, g)


@router.post("/{game_id}/referee_report")
def referee_report(
    game_id: int,
    body: RefereeReportIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_staff),
):
    """现场裁判记录结果；两位裁判同时提交同一结果时幂等只记一次。"""
    g = _get_game_or_404(db, game_id)
    if g.is_bye:
        raise HTTPException(422, "轮空无需记录结果")
    if g.status == "confirmed":
        return {**game_out(db, g), "note": "结果已确认，重复结赛只计一次"}
    if g.status not in ("started", "reported", "disputed"):
        raise HTTPException(409, "对局尚未开赛，不能记录结果")
    fresh = _insert_report(db, g, "referee", body.result, user.display_name)
    g = db.get(Game, game_id)
    _evaluate(g)
    rnd = db.get(Round, g.round_id)
    check_round_completion(db, rnd)
    log_event(db, user.display_name, "referee_report",
              {"game": g.id, "result": body.result, "deduped": not fresh})
    db.commit()
    return {**game_out(db, g), "note": None if fresh else "相同记录已存在，只计一次"}


@router.post("/{game_id}/rule")
def chief_rule(
    game_id: int,
    body: RuleIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_chief),
):
    """裁判长裁定：报分冲突等情况下的最终确认。"""
    g = _get_game_or_404(db, game_id)
    if g.is_bye:
        raise HTTPException(422, "轮空无需裁定")
    if g.status == "confirmed":
        raise HTTPException(409, "结果已确认；如需变更请使用更正（改判）")
    if g.status not in ("started", "reported", "disputed"):
        raise HTTPException(409, "对局尚未开赛，不能裁定")
    g.status = "confirmed"
    g.result = body.result
    g.result_source = "chief_ruling"
    g.confirmed_at = utcnow()
    rnd = db.get(Round, g.round_id)
    check_round_completion(db, rnd)
    log_event(db, user.display_name, "chief_ruling",
              {"game": g.id, "result": body.result, "reason": body.reason})
    db.commit()
    return game_out(db, g)


@router.post("/{game_id}/correct")
def correct_game(
    game_id: int,
    body: CorrectIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_chief),
):
    """更正（改判）：保留原局记录，仅改结果并重算积分；
    下一轮发布后将锁定，且后续轮已实赛时不得回改更早轮次。"""
    g = _get_game_or_404(db, game_id)
    if g.is_bye:
        raise HTTPException(422, "轮空结果不可更正")
    if g.status != "confirmed":
        raise HTTPException(409, "仅已确认的结果可以更正")
    rnd = db.get(Round, g.round_id)
    later = (
        db.query(Round)
        .filter(Round.tournament_id == rnd.tournament_id, Round.number > rnd.number)
        .order_by(Round.number)
        .all()
    )
    for lr in later:
        if lr.status != "preparing":
            raise HTTPException(
                409,
                f"第{lr.number}轮已发布/进行，不能更正第{rnd.number}轮结果"
                "（后续已实赛的轮次不可静默变更）",
            )
    old = g.result
    g.result = body.result
    g.result_source = "chief_corrected"
    log_event(db, user.display_name, "result_corrected", {
        "game": g.id, "round": rnd.number, "old": old, "new": body.result,
        "reason": body.reason,
    })
    db.commit()
    return game_out(db, g)
