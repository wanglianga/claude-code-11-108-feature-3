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
    role: Mapped[str] = mapped_column(String(20))  # chief | referee
    display_name: Mapped[str] = mapped_column(String(50))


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
