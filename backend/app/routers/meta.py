from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Event, Game, Player, User
from ..security import require_chief
from ..seed import reset_and_seed
from ..services import current_round, get_tournament

router = APIRouter(prefix="/api", tags=["meta"])


@router.get("/meta")
def meta(db: Session = Depends(get_db)):
    tournament = get_tournament(db)
    rnd = current_round(db, tournament.id)
    game_stats = {"total": 0, "confirmed": 0}
    if rnd is not None:
        games = db.query(Game).filter(Game.round_id == rnd.id, Game.is_bye.is_(False)).all()
        game_stats = {
            "total": len(games),
            "confirmed": len([g for g in games if g.status == "confirmed"]),
        }
    from ..models import TeamMatch

    tm = (
        db.query(TeamMatch)
        .filter(TeamMatch.tournament_id == tournament.id)
        .order_by(TeamMatch.number.desc())
        .first()
    )
    return {
        "tournament": {"id": tournament.id, "name": tournament.name},
        "round": None if rnd is None else {
            "id": rnd.id, "number": rnd.number, "status": rnd.status,
        },
        "players": db.query(Player).count(),
        "current_round_games": game_stats,
        "team_match": None if tm is None else {
            "id": tm.id, "number": tm.number, "status": tm.status,
            "protocol": tm.protocol,
        },
    }


@router.get("/events")
def events(limit: int = 100, db: Session = Depends(get_db)):
    rows = db.query(Event).order_by(Event.id.desc()).limit(min(limit, 500)).all()
    return [
        {"id": e.id, "ts": e.ts.isoformat(), "actor": e.actor,
         "action": e.action, "detail": e.detail}
        for e in rows
    ]


@router.post("/admin/reset")
def admin_reset(
    db: Session = Depends(get_db), user: User = Depends(require_chief)
):
    """清空并重新播种（演示用，仅裁判长）。"""
    reset_and_seed(db)
    return {"ok": True}
