from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(20))  # chief | referee | captain
    display_name: Mapped[str] = mapped_column(String(50))
    team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id"), nullable=True)


class Player(Base):
    __tablename__ = "players"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(20), unique=True, index=True)  # 唯一身份
    name: Mapped[str] = mapped_column(String(50))
    club: Mapped[str] = mapped_column(String(50))
    seed: Mapped[int] = mapped_column(Integer, unique=True)  # 稳定种子号
    carry_in: Mapped[float] = mapped_column(Float, default=0.0)  # 带入分（起始项）
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Tournament(Base):
    __tablename__ = "tournaments"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    rounds: Mapped[list["Round"]] = relationship(back_populates="tournament")


class Round(Base):
    __tablename__ = "rounds"
    __table_args__ = (UniqueConstraint("tournament_id", "number"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tournament_id: Mapped[int] = mapped_column(ForeignKey("tournaments.id"))
    number: Mapped[int] = mapped_column(Integer)
    # preparing -> published -> completed
    status: Mapped[str] = mapped_column(String(20), default="preparing")
    # 批准候选时留下的快照与说明（发布前复核用）
    approved_label: Mapped[str | None] = mapped_column(String(100), nullable=True)
    approved_explanation: Mapped[str | None] = mapped_column(Text, nullable=True)
    cost_diff: Mapped[float | None] = mapped_column(Float, nullable=True)
    cost_club: Mapped[int | None] = mapped_column(Integer, nullable=True)
    snapshot_attendance: Mapped[list | None] = mapped_column(JSON, nullable=True)
    snapshot_points: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    tournament: Mapped[Tournament] = relationship(back_populates="rounds")
    games: Mapped[list["Game"]] = relationship(back_populates="round")


class Attendance(Base):
    __tablename__ = "attendance"
    __table_args__ = (UniqueConstraint("round_id", "player_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    round_id: Mapped[int] = mapped_column(ForeignKey("rounds.id"))
    player_id: Mapped[int] = mapped_column(ForeignKey("players.id"))
    status: Mapped[str] = mapped_column(String(20), default="present")  # present | withdrawn
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class Game(Base):
    __tablename__ = "games"

    id: Mapped[int] = mapped_column(primary_key=True)
    round_id: Mapped[int] = mapped_column(ForeignKey("rounds.id"))
    table_no: Mapped[int] = mapped_column(Integer)
    player1_id: Mapped[int] = mapped_column(ForeignKey("players.id"))
    player2_id: Mapped[int | None] = mapped_column(ForeignKey("players.id"), nullable=True)
    is_bye: Mapped[bool] = mapped_column(Boolean, default=False)
    # draft -> pending -> ready -> started -> reported/disputed -> confirmed
    status: Mapped[str] = mapped_column(String(20), default="draft")
    result: Mapped[str | None] = mapped_column(String(20), nullable=True)  # p1_win|draw|p2_win
    result_source: Mapped[str | None] = mapped_column(String(30), nullable=True)
    p1_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    p2_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    round: Mapped[Round] = relationship(back_populates="games")
    reports: Mapped[list["Report"]] = relationship(back_populates="game")


class Report(Base):
    __tablename__ = "reports"
    __table_args__ = (UniqueConstraint("game_id", "reporter_type", "result"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    game_id: Mapped[int] = mapped_column(ForeignKey("games.id"))
    reporter_type: Mapped[str] = mapped_column(String(20))  # player1 | player2 | referee
    result: Mapped[str] = mapped_column(String(20))  # p1_win | draw | p2_win
    reporter_name: Mapped[str] = mapped_column(String(50), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    game: Mapped[Game] = relationship(back_populates="reports")


class Event(Base):
    __tablename__ = "events"

    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    actor: Mapped[str] = mapped_column(String(60))
    action: Mapped[str] = mapped_column(String(60))
    detail: Mapped[dict | None] = mapped_column(JSON, nullable=True)


# ---------------------------------------------------------------------------
# 团体赛（独立于个人积分赛）：队伍、已核准队员、团体对局、名单与台次
# ---------------------------------------------------------------------------


class Team(Base):
    __tablename__ = "teams"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(20), unique=True)
    name: Mapped[str] = mapped_column(String(50))
    color: Mapped[str] = mapped_column(String(20), default="blue")
    captain_username: Mapped[str] = mapped_column(String(50), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class TeamPlayer(Base):
    """团体队员：资格由裁判核准；与个人赛选手是独立数据。"""

    __tablename__ = "team_players"
    __table_args__ = (UniqueConstraint("team_id", "seed"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"))
    code: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(50))
    seed: Mapped[int] = mapped_column(Integer)
    approved: Mapped[bool] = mapped_column(Boolean, default=True)
    approved_by: Mapped[str | None] = mapped_column(String(50), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class TeamMatch(Base):
    """一场团体对局（两队各 4 人核准池，每轮派 3 人各占一台）。"""

    __tablename__ = "team_matches"
    __table_args__ = (UniqueConstraint("tournament_id", "number"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tournament_id: Mapped[int] = mapped_column(ForeignKey("tournaments.id"))
    number: Mapped[int] = mapped_column(Integer)
    team_a_id: Mapped[int] = mapped_column(ForeignKey("teams.id"))
    team_b_id: Mapped[int] = mapped_column(ForeignKey("teams.id"))
    # 披露协议：simultaneous（双方各交后一起揭示）| sequential（先公告顺序后交）
    protocol: Mapped[str] = mapped_column(String(20), default="simultaneous")
    # 顺序模式：先交队；按披露规则在两端公开。
    first_team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id"), nullable=True)
    # pending | revealed | boards | completed
    status: Mapped[str] = mapped_column(String(20), default="pending")
    revealed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # 双方对披露协议的接受记录与确认记录（JSON，键为队伍 id 字符串）
    protocol_acceptances: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    acknowledgments: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    notices: Mapped[list | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    team_a: Mapped[Team] = relationship(foreign_keys=[team_a_id])
    team_b: Mapped[Team] = relationship(foreign_keys=[team_b_id])
    lineups: Mapped[list["TeamLineup"]] = relationship(back_populates="match")


class TeamLineup(Base):
    """队长提交的名单：3 位首发 + 1 位替补，按台次顺序。保留各版本修订记录。"""

    __tablename__ = "team_lineups"
    __table_args__ = (UniqueConstraint("match_id", "team_id", "revision"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("team_matches.id"))
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"))
    # 台次：[{"board":1,"player_id":X},{"board":2,...},{"board":3,...}]
    boards: Mapped[list] = mapped_column(JSON)
    substitute_id: Mapped[int | None] = mapped_column(ForeignKey("team_players.id"), nullable=True)
    # submitted（有效提交）| void（资格撤回/撤下后失效）；open 见 update 逻辑
    status: Mapped[str] = mapped_column(String(20), default="submitted")
    revision: Mapped[int] = mapped_column(Integer, default=1)
    # 是否已按披露协议对外公开（一旦公开，历史内容保留可读）
    was_public: Mapped[bool] = mapped_column(Boolean, default=False)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    submitted_by: Mapped[str] = mapped_column(String(50), default="")

    match: Mapped[TeamMatch] = relationship(back_populates="lineups")


class TeamBoard(Base):
    """裁判据名单生成的逐台对局：每台恰两人。"""

    __tablename__ = "team_boards"
    __table_args__ = (UniqueConstraint("match_id", "board_no"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("team_matches.id"))
    board_no: Mapped[int] = mapped_column(Integer)  # 1..3
    team_a_player_id: Mapped[int] = mapped_column(ForeignKey("team_players.id"))
    team_b_player_id: Mapped[int] = mapped_column(ForeignKey("team_players.id"))
    # open -> confirmed（逐台）；整队结果需三台全部确认后才计算
    status: Mapped[str] = mapped_column(String(20), default="open")
    result: Mapped[str | None] = mapped_column(String(20), nullable=True)  # a_win|draw|b_win
    result_source: Mapped[str | None] = mapped_column(String(30), nullable=True)
    # 本台被换人时记录：原队员 → 新队员（需队长申请、裁判确认）
    substitutions: Mapped[list | None] = mapped_column(JSON, nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TeamResult(Base):
    """整队结果：三台全部确认后按胜1/和0.5/负0相加；与个人积分各自保存。"""

    __tablename__ = "team_results"
    __table_args__ = (UniqueConstraint("match_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("team_matches.id"))
    a_score: Mapped[float] = mapped_column(Float, default=0.0)
    b_score: Mapped[float] = mapped_column(Float, default=0.0)
    outcome: Mapped[str] = mapped_column(String(20))  # a_win|b_win|draw
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class TeamSubstitution(Base):
    """公开后的换人申请：队长提出、裁判确认、通知对方；已开盘不得换人。"""

    __tablename__ = "team_substitutions"

    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("team_matches.id"))
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"))
    board_no: Mapped[int] = mapped_column(Integer)  # 1..3
    old_player_id: Mapped[int] = mapped_column(ForeignKey("team_players.id"))
    new_player_id: Mapped[int] = mapped_column(ForeignKey("team_players.id"))
    reason: Mapped[str] = mapped_column(Text)
    requested_by: Mapped[str] = mapped_column(String(50))
    # pending | confirmed
    status: Mapped[str] = mapped_column(String(20), default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    decided_by: Mapped[str | None] = mapped_column(String(50), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
