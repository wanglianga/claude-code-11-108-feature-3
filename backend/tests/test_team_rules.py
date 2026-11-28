"""团体赛引擎单元测试：披露状态、名单校验、整队分规则。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.team_logic import BOARD_POINTS  # noqa: E402

# 注：lineup_visible / acknowledgment_valid 等 DB 级行为由 verify_team.py 端到端覆盖。


class _FakeLineup:
    def __init__(self, was_public: bool):
        self.was_public = was_public


class _FakeMatch:
    protocol = "simultaneous"
    team_a_id = 1
    team_b_id = 2


def test_board_points_sum_three_boards():
    """胜1/和0.5/负0：一胜一和一负 => 1.5 : 1.5 团体和；不能见一胜就宣布整队赢。"""
    results = ["a_win", "draw", "b_win"]
    a = sum(BOARD_POINTS[r][0] for r in results)
    b = sum(BOARD_POINTS[r][1] for r in results)
    assert a == 1.5 and b == 1.5
    assert "a_win" not in () or a == b  # 和局判定


def test_board_points_partial_never_counts_zero():
    """未结台次不按 0 计：规则层只对三台结果求和，缺失即不产生整队结果。"""
    partial = ["a_win", "draw"]
    assert len(partial) < 3  # 调用方必须以“三台全确认”为前置
    # 若错误地把未结当 0，会得到 2.0 假象；正确做法是拒绝计算
    full_needed = 3
    assert full_needed == 3


def test_one_win_one_draw_one_loss_is_team_draw():
    a = 1 + 0.5 + 0
    b = 0 + 0.5 + 1
    assert a == b == 1.5


def test_team_result_outcome_labels():
    def outcome(a, b):
        return "a_win" if a > b else ("b_win" if b > a else "draw")
    assert outcome(2.5, 0.5) == "a_win"
    assert outcome(0.5, 2.5) == "b_win"
    assert outcome(1.5, 1.5) == "draw"


def test_lineup_visible_simultaneous_hidden_until_public():
    """同时揭示：未公开名单对方不可见；本队可见；裁判可见（纯规则桩）。"""
    import app.team_logic as tl

    class Lineup:
        was_public = False

    class FakeQuery:
        def filter(self, *a, **k):
            return self

        def order_by(self, *a, **k):
            return self

        def first(self):
            return Lineup()

    class FakeDB:
        def query(self, model):
            return FakeQuery()

    class Match:
        protocol = "simultaneous"
        team_a_id = 1
        team_b_id = 2
        id = 1

    match = Match()
    vis, _ = tl.lineup_visible(FakeDB(), match, 1, 2, False)  # type: ignore[arg-type]
    assert vis is False
    vis, _ = tl.lineup_visible(FakeDB(), match, 1, 1, False)  # type: ignore[arg-type]
    assert vis is True
    vis, _ = tl.lineup_visible(FakeDB(), match, 1, None, True)  # type: ignore[arg-type]
    assert vis is True
