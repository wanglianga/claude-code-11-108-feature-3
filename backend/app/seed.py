"""种子数据：人物、俱乐部与赛规均为虚构，不对应任何真实协会。"""
from sqlalchemy.orm import Session

from .models import Player, Round, Tournament, User
from .security import hash_password

USERS = [
    ("chief", "chief123", "chief", "裁判长·周衡"),
    ("ref1", "ref123", "referee", "裁判·吴启"),
    ("ref2", "ref123", "referee", "裁判·郑岚"),
]

PLAYERS = [
    # code, name, club, seed, carry_in
    ("P001", "沈青崖", "星澜棋社", 1, 2.0),
    ("P002", "顾云舟", "星澜棋社", 2, 2.0),
    ("P003", "苏映雪", "云杉棋苑", 3, 1.0),
    ("P004", "陆停云", "云杉棋苑", 4, 1.0),
    ("P005", "温故知", "磐石棋会", 5, 1.0),
    ("P006", "林见深", "磐石棋会", 6, 0.5),
    ("P007", "江晚吟", "星澜棋社", 7, 0.0),
    ("P008", "方既明", "云杉棋苑", 8, 0.0),
]

TOURNAMENT_NAME = "星澜杯·虚构积分编排赛（人物与赛规均为虚构）"


def seed(db: Session) -> None:
    for username, password, role, display in USERS:
        db.add(User(username=username, password_hash=hash_password(password),
                    role=role, display_name=display))
    for code, name, club, seed_no, carry in PLAYERS:
        db.add(Player(code=code, name=name, club=club, seed=seed_no, carry_in=carry))
    tournament = Tournament(name=TOURNAMENT_NAME)
    db.add(tournament)
    db.flush()
    db.add(Round(tournament_id=tournament.id, number=1, status="preparing"))
    db.commit()


def reset_and_seed(db: Session) -> None:
    from .models import Attendance, Event, Game, Report
    for model in (Report, Game, Attendance, Event, Round, Tournament, Player, User):
        db.query(model).delete()
    db.commit()
    seed(db)
