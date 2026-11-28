"""种子数据：人物、俱乐部与赛规均为虚构，不对应任何真实协会。"""
from sqlalchemy.orm import Session

from .models import Player, Round, Team, TeamPlayer, Tournament, User
from .security import hash_password

USERS = [
    ("chief", "chief123", "chief", "裁判长·周衡", None),
    ("ref1", "ref123", "referee", "裁判·吴启", None),
    ("ref2", "ref123", "referee", "裁判·郑岚", None),
    ("bluecap", "blue123", "captain", "蓝队队长·蓝澈", "BLUE"),
    ("redcap", "red123", "captain", "红队队长·红砺", "RED"),
]

TEAMS = [
    # code, name, color, captain_username
    ("BLUE", "蓝队", "blue", "bluecap"),
    ("RED", "红队", "red", "redcap"),
]

TEAM_PLAYERS = [
    # team code, code, name, seed, approved
    ("BLUE", "B01", "蓝川", 1, True),
    ("BLUE", "B02", "蓝屿", 2, True),
    ("BLUE", "B03", "蓝汀", 3, True),
    ("BLUE", "B04", "蓝砚", 4, True),
    ("BLUE", "B05", "蓝棹", 5, False),  # 未核准：提交名单时必须被拒
    ("RED", "R01", "红叶", 1, True),
    ("RED", "R02", "红岩", 2, True),
    ("RED", "R03", "红枫", 3, True),
    ("RED", "R04", "红烛", 4, True),
    ("RED", "R05", "红缨", 5, False),  # 未核准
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
    teams: dict[str, Team] = {}
    for code, name, color, captain in TEAMS:
        team = Team(code=code, name=name, color=color, captain_username=captain)
        db.add(team)
        teams[code] = team
    db.flush()
    for username, password, role, display, team_code in USERS:
        db.add(User(username=username, password_hash=hash_password(password),
                    role=role, display_name=display,
                    team_id=teams[team_code].id if team_code else None))
    for code, name, club, seed_no, carry in PLAYERS:
        db.add(Player(code=code, name=name, club=club, seed=seed_no, carry_in=carry))
    for team_code, code, name, seed_no, approved in TEAM_PLAYERS:
        db.add(TeamPlayer(team_id=teams[team_code].id, code=code, name=name,
                          seed=seed_no, approved=approved,
                          approved_by="裁判长·周衡" if approved else None))
    tournament = Tournament(name=TOURNAMENT_NAME)
    db.add(tournament)
    db.flush()
    db.add(Round(tournament_id=tournament.id, number=1, status="preparing"))
    db.commit()


def reset_and_seed(db: Session) -> None:
    from .models import (
        Attendance, Event, Game, Report, TeamBoard, TeamLineup, TeamMatch, TeamResult,
        TeamSubstitution,
    )
    for model in (Report, Game, Attendance, TeamResult, TeamSubstitution, TeamBoard,
                  TeamLineup, TeamMatch, Event, Round, Tournament, TeamPlayer, Player,
                  User, Team):
        db.query(model).delete()
    db.commit()
    seed(db)
