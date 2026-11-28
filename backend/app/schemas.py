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


# ---------------------------------------------------------------------------
# 团体赛
# ---------------------------------------------------------------------------


class TeamPlayerIn(BaseModel):
    code: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1, max_length=50)
    seed: int


class TeamPlayerApprovalIn(BaseModel):
    approved: bool


class TeamMatchIn(BaseModel):
    team_a_id: int
    team_b_id: int
    protocol: str = Field(pattern="^(simultaneous|sequential)$")
    first_team_id: int | None = None


class ProtocolAcceptIn(BaseModel):
    protocol: str = Field(pattern="^(simultaneous|sequential)$")
    first_team_id: int | None = None


class BoardSlotIn(BaseModel):
    board: int = Field(ge=1, le=3)
    player_id: int


class TeamLineupIn(BaseModel):
    boards: list[BoardSlotIn]
    substitute_id: int | None = None
    seen_revision: int | None = None  # 顺序模式下对先交名单版本的确认


class AckIn(BaseModel):
    lineup_team_id: int
    revision: int


class TeamBoardResultIn(BaseModel):
    result: str = Field(pattern="^(a_win|draw|b_win)$")


class TeamBoardRuleIn(BaseModel):
    result: str = Field(pattern="^(a_win|draw|b_win)$")
    reason: str = Field(min_length=1)


class SubstitutionIn(BaseModel):
    board_no: int = Field(ge=1, le=3)
    new_player_id: int
    reason: str = Field(min_length=1)
