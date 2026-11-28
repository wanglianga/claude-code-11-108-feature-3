from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..db import get_db
from ..services import standings

router = APIRouter(prefix="/api/standings", tags=["standings"])


@router.get("")
def get_standings(db: Session = Depends(get_db)):
    rows = standings(db)
    return [
        {
            "rank": r["rank"],
            "player": {
                "id": r["player"].id,
                "code": r["player"].code,
                "name": r["player"].name,
                "club": r["player"].club,
                "seed": r["player"].seed,
                "carry_in": r["player"].carry_in,
            },
            "points": r["points"],
            "bye_count": r["bye_count"],
            "current_table": r["current_table"],
            "breakdown": r["breakdown"],
        }
        for r in rows
    ]
