"""编排引擎单元测试：硬限制绝不让步，软目标可权衡。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.pairing import EnginePlayer, generate_candidates


def P(id, points, club, seed):
    return EnginePlayer(id=id, code=f"P{id:03d}", name=f"选手{id}",
                        club=club, seed=seed, points=points)


def test_abcd_tradeoff_both_approvable():
    """题目场景：A、B 带入分 2 同属 X；C、D 带入分 1 同属 Y；无历史相遇。
    AB/CD 分差总和 0 但两场同门；AC/BD 分差总和 2 但无同门。两种均应可批准。"""
    players = [P(1, 2.0, "X", 1), P(2, 2.0, "X", 2),
               P(3, 1.0, "Y", 3), P(4, 1.0, "Y", 4)]
    result = generate_candidates(players, set(), set())
    costs = {(c.total_diff, c.same_club) for c in result.candidates}
    assert (0.0, 2) in costs, "应存在分差0、同门2场的候选（AB/CD）"
    assert (2.0, 0) in costs, "应存在分差2、同门0场的候选（AC/BD）"
    ab_cd = next(c for c in result.candidates if (c.total_diff, c.same_club) == (0.0, 2))
    ac_bd = next(c for c in result.candidates if (c.total_diff, c.same_club) == (2.0, 0))
    assert sorted(map(sorted, ab_cd.pairs)) == [[1, 2], [3, 4]]
    assert sorted(map(sorted, ac_bd.pairs)) == [[1, 3], [2, 4]]
    assert "总分差最小" in ab_cd.label
    assert "同门对局最少" in ac_bd.label
    assert "分差" in ab_cd.explanation and "同门" in ab_cd.explanation


def test_repeat_meeting_is_hard_constraint():
    """软目标绝不能绕过重复相遇：即使分差最优解是重复对阵，也不得出现。"""
    players = [P(1, 2.0, "X", 1), P(2, 2.0, "Y", 2),
               P(3, 0.0, "X", 3), P(4, 0.0, "Y", 4)]
    met = {frozenset((1, 2))}  # 1-2 已相遇；分差最优恰好是 1-2 + 3-4
    result = generate_candidates(players, met, set())
    assert result.candidates, "应存在其他合法候选"
    for c in result.candidates:
        for a, b in c.pairs:
            assert frozenset((a, b)) not in met


def test_one_game_per_player():
    players = [P(i, float(i % 3), "XY"[i % 2], i) for i in range(1, 9)]
    result = generate_candidates(players, set(), set())
    assert result.candidates
    for c in result.candidates:
        flat = [pid for pair in c.pairs for pid in pair]
        assert len(flat) == len(set(flat)) == 8


def test_bye_at_most_once_and_prefers_lowest():
    players = [P(1, 3.0, "X", 1), P(2, 2.0, "Y", 2), P(3, 1.0, "Z", 3)]
    # 选手3 已轮空过 → 轮空只能给 1 或 2
    result = generate_candidates(players, set(), bye_used={3})
    assert result.candidates
    for c in result.candidates:
        assert c.bye in (1, 2)
        assert c.bye != 3
    # 同一代价签名下，轮空应给排名靠后者（积分低、种子号大）
    players_eq = [P(1, 1.0, "X", 1), P(2, 1.0, "Y", 2), P(3, 1.0, "Z", 3)]
    result_eq = generate_candidates(players_eq, set(), bye_used={3})
    assert result_eq.candidates
    assert all(c.bye == 2 for c in result_eq.candidates)


def test_no_legal_pairing_goes_to_referee():
    """三人两两都已相遇：奇数需轮空一人，剩下两人已相遇 → 无合法对阵，交裁判处理。"""
    players = [P(1, 1.0, "X", 1), P(2, 1.0, "Y", 2), P(3, 1.0, "Z", 3)]
    met = {frozenset((1, 2)), frozenset((1, 3)), frozenset((2, 3))}
    result = generate_candidates(players, met, set())
    assert result.candidates == []
    assert "裁判" in result.diagnostic


def test_all_bye_used_goes_to_referee():
    players = [P(1, 1.0, "X", 1), P(2, 1.0, "Y", 2), P(3, 1.0, "Z", 3)]
    result = generate_candidates(players, set(), bye_used={1, 2, 3})
    assert result.candidates == []
    assert "轮空" in result.diagnostic


def test_explanation_mentions_cost_and_constraints():
    players = [P(1, 2.0, "X", 1), P(2, 2.0, "X", 2),
               P(3, 1.0, "Y", 3), P(4, 1.0, "Y", 4)]
    result = generate_candidates(players, set(), set())
    for c in result.candidates:
        assert "代价" in c.explanation
        assert "硬限制" in c.explanation
        assert "历史相遇" in c.explanation
