from pydantic import BaseModel, Field


class LoginIn(BaseModel):
    username: str
    password: str


class PlayerIn(BaseModel):
    code: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1, max_length=50)
    club: str = Field(min_length=1, max_length=50)
    seed: int
    carry_in: float = 0.0


class CheckinIn(BaseModel):
    player_id: int


class ApproveIn(BaseModel):
    games: list[tuple[int, int]]  # 每台的两位选手 id
    bye: int | None = None
    label: str = ""
    note: str = ""


class ConfirmIn(BaseModel):
    player_id: int


class PlayerReportIn(BaseModel):
    player_id: int
    result: str = Field(pattern="^(p1_win|draw|p2_win)$")


class RefereeReportIn(BaseModel):
    result: str = Field(pattern="^(p1_win|draw|p2_win)$")


class RuleIn(BaseModel):
    result: str = Field(pattern="^(p1_win|draw|p2_win)$")
    reason: str = ""


class CorrectIn(BaseModel):
    result: str = Field(pattern="^(p1_win|draw|p2_win)$")
    reason: str = Field(min_length=1)
