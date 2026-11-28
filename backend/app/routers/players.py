from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Player, User
from ..schemas import PlayerIn
from ..security import require_staff
from ..services import get_tournament, log_event, player_breakdown, standings

router = APIRouter(prefix="/api/players", tags=["players"])


def player_out(p: Player) -> dict:
    return {
        "id": p.id,
        "code": p.code,
        "name": p.name,
        "club": p.club,
        "seed": p.seed,
        "carry_in": p.carry_in,
    }


@router.get("")
def list_players(db: Session = Depends(get_db)):
    pts = {r["player"].id: r["points"] for r in standings(db)}
    players = db.query(Player).order_by(Player.seed).all()
    return [{**player_out(p), "points": pts.get(p.id, 0.0)} for p in players]


@router.post("", status_code=201)
def create_player(
    body: PlayerIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_staff),
):
    p = Player(code=body.code.strip(), name=body.name.strip(),
               club=body.club.strip(), seed=body.seed, carry_in=body.carry_in)
    db.add(p)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "编号或种子号已被占用（身份与种子号必须唯一且稳定）")
    log_event(db, user.display_name, "player_registered", {"code": p.code, "name": p.name})
    db.commit()
    return player_out(p)


@router.get("/{player_id}")
def player_detail(player_id: int, db: Session = Depends(get_db)):
    p = db.get(Player, player_id)
    if p is None:
        raise HTTPException(404, "选手不存在")
    tournament = get_tournament(db)
    return {**player_out(p), "breakdown": player_breakdown(db, tournament.id, p)}
