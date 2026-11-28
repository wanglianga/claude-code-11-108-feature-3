"""积分、名次、台号等派生数据的计算与公共业务逻辑。"""
from __future__ import annotations

from sqlalchemy.orm import Session

from .models import Attendance, Event, Game, Player, Round, Tournament, utcnow

RESULT_POINTS = {"p1_win": (1.0, 0.0), "draw": (0.5, 0.5), "p2_win": (0.0, 1.0)}


def log_event(db: Session, actor: str, action: str, detail: dict | None = None) -> None:
    db.add(Event(actor=actor, action=action, detail=detail or {}))


def get_tournament(db: Session) -> Tournament:
    t = db.query(Tournament).order_by(Tournament.id).first()
    if t is None:
        raise LookupError("赛事不存在")
    return t


def current_round(db: Session, tournament_id: int) -> Round | None:
    return (
        db.query(Round)
        .filter(Round.tournament_id == tournament_id)
        .order_by(Round.number.desc())
        .first()
    )


def present_player_ids(db: Session, round_id: int) -> list[int]:
    rows = (
        db.query(Attendance)
        .filter(Attendance.round_id == round_id, Attendance.status == "present")
        .all()
    )
    return [r.player_id for r in rows]


def confirmed_games(db: Session, tournament_id: int) -> list[Game]:
    return (
        db.query(Game)
        .join(Round, Game.round_id == Round.id)
        .filter(Round.tournament_id == tournament_id, Game.status == "confirmed")
        .order_by(Round.number, Game.table_no)
        .all()
    )


def compute_points(db: Session, tournament_id: int) -> dict[int, float]:
    """确认积分 = 带入分 + 已确认对局得分 + 已确认轮空分。"""
    points = {p.id: float(p.carry_in) for p in db.query(Player).all()}
    for g in confirmed_games(db, tournament_id):
        if g.is_bye:
            points[g.player1_id] = points.get(g.player1_id, 0.0) + 1.0
        elif g.result in RESULT_POINTS:
            a, b = RESULT_POINTS[g.result]
            points[g.player1_id] = points.get(g.player1_id, 0.0) + a
            if g.player2_id is not None:
                points[g.player2_id] = points.get(g.player2_id, 0.0) + b
    return points


def met_pairs(db: Session, tournament_id: int, exclude_round_id: int | None = None):
    """已经相遇过的对阵（非轮空、非当前轮草稿）。"""
    q = (
        db.query(Game)
        .join(Round, Game.round_id == Round.id)
        .filter(
            Round.tournament_id == tournament_id,
            Game.is_bye.is_(False),
            Game.status != "draft",
        )
    )
    if exclude_round_id is not None:
        q = q.filter(Game.round_id != exclude_round_id)
    pairs = set()
    for g in q.all():
        if g.player2_id is not None:
            pairs.add(frozenset((g.player1_id, g.player2_id)))
    return pairs


def bye_used(db: Session, tournament_id: int) -> set[int]:
    rows = (
        db.query(Game)
        .join(Round, Game.round_id == Round.id)
        .filter(Round.tournament_id == tournament_id, Game.is_bye.is_(True))
        .all()
    )
    return {g.player1_id for g in rows}


def bye_counts(db: Session, tournament_id: int) -> dict[int, int]:
    counts: dict[int, int] = {}
    for g in confirmed_games(db, tournament_id):
        if g.is_bye:
            counts[g.player1_id] = counts.get(g.player1_id, 0) + 1
    return counts


def player_breakdown(db: Session, tournament_id: int, player: Player) -> list[dict]:
    """积分明细：带入分单列起始项，其后逐轮追加已确认项；待确认项仅提示不计分。"""
    items: list[dict] = [
        {"kind": "carry_in", "label": "带入分（起始项）", "points": player.carry_in,
         "round": None, "pending": False}
    ]
    games = (
        db.query(Game)
        .join(Round, Game.round_id == Round.id)
        .filter(
            Round.tournament_id == tournament_id,
            Game.status != "draft",
            (Game.player1_id == player.id) | (Game.player2_id == player.id),
        )
        .order_by(Round.number, Game.table_no)
        .all()
    )
    players_by_id = {p.id: p for p in db.query(Player).all()}
    for g in games:
        rnd = g.round.number
        if g.is_bye:
            items.append({
                "kind": "bye", "round": rnd, "pending": g.status != "confirmed",
                "label": f"第{rnd}轮 轮空",
                "points": 1.0 if g.status == "confirmed" else None,
            })
            continue
        opp_id = g.player2_id if g.player1_id == player.id else g.player1_id
        opp = players_by_id.get(opp_id)
        opp_name = opp.name if opp else "?"
        if g.status != "confirmed" or g.result not in RESULT_POINTS:
            items.append({
                "kind": "game", "round": rnd, "pending": True,
                "label": f"第{rnd}轮 台{g.table_no} 对 {opp_name}（待确认）",
                "points": None,
            })
            continue
        a, b = RESULT_POINTS[g.result]
        mine = a if g.player1_id == player.id else b
        word = "胜" if mine == 1.0 else ("和" if mine == 0.5 else "负")
        items.append({
            "kind": "game", "round": rnd, "pending": False,
            "label": f"第{rnd}轮 台{g.table_no} {word} {opp_name}",
            "points": mine,
        })
    return items


def current_table_map(db: Session, rnd: Round | None) -> dict[int, int | str]:
    """当前已发布轮次中每位选手应到的台号；轮空记为 'BYE'。"""
    if rnd is None or rnd.status != "published":
        return {}
    mapping: dict[int, int | str] = {}
    for g in rnd.games:
        if g.status == "draft":
            continue
        if g.is_bye:
            mapping[g.player1_id] = "BYE"
        else:
            mapping[g.player1_id] = g.table_no
            if g.player2_id is not None:
                mapping[g.player2_id] = g.table_no
    return mapping


def standings(db: Session) -> list[dict]:
    tournament = get_tournament(db)
    points = compute_points(db, tournament.id)
    byes = bye_counts(db, tournament.id)
    rnd = current_round(db, tournament.id)
    tables = current_table_map(db, rnd)
    players = db.query(Player).all()
    rows = []
    for p in players:
        rows.append({
            "player": p,
            "points": points.get(p.id, 0.0),
            "bye_count": byes.get(p.id, 0),
            "current_table": tables.get(p.id),
            "breakdown": player_breakdown(db, tournament.id, p),
        })
    # 名次：确认积分降序，同分按种子号升序
    rows.sort(key=lambda r: (-r["points"], r["player"].seed))
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    return rows


def check_round_completion(db: Session, rnd: Round) -> bool:
    """全部对局（含轮空）确认后，轮次自动完成。"""
    if rnd.status != "published":
        return False
    games = db.query(Game).filter(Game.round_id == rnd.id).all()
    if games and all(g.status == "confirmed" for g in games):
        rnd.status = "completed"
        log_event(db, "system", "round_completed", {"round": rnd.number})
        return True
    return False
