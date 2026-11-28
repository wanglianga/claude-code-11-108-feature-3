"""编排引擎：生成可解释的候选对阵。

硬限制（绝不让步，软目标无权绕过）：
- 每位选手每轮最多一局；
- 历史已相遇者不得重配；
- 仅奇数出席时安排一人轮空（轮空得 1 分），且每人每届最多轮空一次。

软目标（可权衡，两个方向都允许批准）：
- 总分差最小；
- 同门（同俱乐部）对局最少。

引擎枚举全部合法对阵，计算每个候选的代价（总分差、同门场数），
保留帕累托前沿上互不占优的候选，并为每个候选生成中文说明。
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class EnginePlayer:
    id: int
    code: str
    name: str
    club: str
    seed: int
    points: float


@dataclass
class Candidate:
    pairs: list[tuple[int, int]]
    bye: int | None
    total_diff: float
    same_club: int
    label: str = ""
    explanation: str = ""


@dataclass
class EngineResult:
    candidates: list[Candidate]
    diagnostic: str = ""


def _enumerate_matchings(ordered: list[EnginePlayer], blocked: set[frozenset]):
    """枚举 ordered 的全部完美匹配（避开 blocked 对）。"""
    if not ordered:
        yield []
        return
    first = ordered[0]
    rest = ordered[1:]
    for i in range(len(rest)):
        second = rest[i]
        if frozenset((first.id, second.id)) in blocked:
            continue
        others = rest[:i] + rest[i + 1 :]
        for m in _enumerate_matchings(others, blocked):
            yield [(first.id, second.id)] + m


def _fmt(x: float) -> str:
    return f"{x:g}"


def generate_candidates(
    players: list[EnginePlayer],
    met_before: set[frozenset],
    bye_used: set[int],
    max_candidates: int = 6,
) -> EngineResult:
    players = sorted(players, key=lambda p: (-p.points, p.seed))
    n = len(players)
    if n < 2:
        return EngineResult([], "确认出席人数不足 2 人，无法编排，请裁判处理。")

    if n % 2 == 0:
        bye_options: list[EnginePlayer | None] = [None]
    else:
        eligible = [p for p in players if p.id not in bye_used]
        if not eligible:
            return EngineResult(
                [],
                "出席人数为奇数，但所有出席者本届都已轮空过（每人最多一次），"
                "无法安排轮空，请裁判处理（可调整出席名单）。",
            )
        # 轮空优先给排名靠后者（积分低、种子号大），但为生成多样候选全部尝试
        bye_options = sorted(eligible, key=lambda p: (p.points, -p.seed))

    by_id = {p.id: p for p in players}
    seen: set = set()
    pool_all: list[Candidate] = []
    for bye in bye_options:
        rest = [p for p in players if p.id != (bye.id if bye else None)]
        for pairs in _enumerate_matchings(rest, met_before):
            key = (
                tuple(sorted(tuple(sorted(pr)) for pr in pairs)),
                bye.id if bye else None,
            )
            if key in seen:
                continue
            seen.add(key)
            diff = sum(abs(by_id[a].points - by_id[b].points) for a, b in pairs)
            club = sum(1 for a, b in pairs if by_id[a].club == by_id[b].club)
            pool_all.append(
                Candidate(pairs=pairs, bye=bye.id if bye else None,
                          total_diff=diff, same_club=club)
            )

    if not pool_all:
        return EngineResult(
            [],
            "在当前出席名单与历史相遇记录下不存在任何合法对阵（硬限制无法满足），"
            "请裁判处理：调整出席名单或核对历史相遇记录。",
        )

    # 同一代价签名只保留轮空选择最优的一个，避免列表被等价方案淹没
    def bye_rank(c: Candidate):
        if c.bye is None:
            return (0.0, 0)
        p = by_id[c.bye]
        return (p.points, -p.seed)

    best_by_cost: dict[tuple[float, int], Candidate] = {}
    for c in pool_all:
        sig = (c.total_diff, c.same_club)
        cur = best_by_cost.get(sig)
        if cur is None or bye_rank(c) < bye_rank(cur):
            best_by_cost[sig] = c
    deduped = list(best_by_cost.values())

    # 帕累托前沿：总分差与同门场数互不占优
    pareto: list[Candidate] = []
    for c in deduped:
        dominated = any(
            o is not c
            and o.total_diff <= c.total_diff
            and o.same_club <= c.same_club
            and (o.total_diff < c.total_diff or o.same_club < c.same_club)
            for o in deduped
        )
        if not dominated:
            pareto.append(c)
    pareto.sort(key=lambda c: (c.total_diff, c.same_club, bye_rank(c)))

    if len(pareto) <= max_candidates:
        selected = pareto
    else:
        picked: list[Candidate] = []
        picked += pareto[:2]
        picked += sorted(pareto, key=lambda c: (c.same_club, c.total_diff))[:2]
        for c in pareto:
            if len(picked) >= max_candidates:
                break
            if c not in picked:
                picked.append(c)
        seen_ids = set()
        selected = []
        for c in picked:
            if id(c) not in seen_ids:
                seen_ids.add(id(c))
                selected.append(c)
        selected.sort(key=lambda c: (c.total_diff, c.same_club))

    for c in selected:
        # 台次按对阵双方积分和从高到低排列
        c.pairs.sort(key=lambda pr: (-(by_id[pr[0]].points + by_id[pr[1]].points),
                                     min(by_id[pr[0]].seed, by_id[pr[1]].seed)))
    _label_and_explain(selected, by_id)
    return EngineResult(selected)


def _label_and_explain(cands: list[Candidate], by_id: dict[int, EnginePlayer]) -> None:
    if not cands:
        return
    min_diff = min(c.total_diff for c in cands)
    min_club = min(c.same_club for c in cands)
    for idx, c in enumerate(cands, 1):
        tags = []
        if c.total_diff == min_diff:
            tags.append("总分差最小")
        if c.same_club == min_club:
            tags.append("同门对局最少")
        c.label = " · ".join(tags) if tags else "折中方案"
        head = f"方案{idx}（{c.label}）：共 {len(c.pairs)} 台对局"
        head += "，1 人轮空。" if c.bye else "，无轮空。"
        lines = [head]
        for t, (a, b) in enumerate(c.pairs, 1):
            pa, pb = by_id[a], by_id[b]
            d = abs(pa.points - pb.points)
            same = f"同门（同属{pa.club}）" if pa.club == pb.club else "跨俱乐部"
            lines.append(
                f"· 台{t}：{pa.name}（{_fmt(pa.points)}分/种子{pa.seed}/{pa.club}）vs "
                f"{pb.name}（{_fmt(pb.points)}分/种子{pb.seed}/{pb.club}）——分差 {_fmt(d)}，{same}"
            )
        lines.append(f"代价：总分差 {_fmt(c.total_diff)}；同门对局 {c.same_club} 场。")
        if c.bye:
            pb = by_id[c.bye]
            lines.append(
                f"轮空：{pb.name}（{_fmt(pb.points)}分/种子{pb.seed}），"
                f"在可轮空者中排名靠后且本届未轮空过，轮空得 1 分。"
            )
        trade = []
        if c.total_diff == min_diff and c.same_club > min_club:
            trade.append("本方案优先缩小分差，代价是出现同门对局")
        if c.same_club == min_club and c.total_diff > min_diff:
            trade.append("本方案优先避免同门对局，代价是总分差变大")
        if trade:
            lines.append("取舍说明：" + "；".join(trade) + "；两种取向均可批准。")
        lines.append("硬限制校验：本轮无人重复出战；已避开全部历史相遇；软目标绝不绕过硬限制。")
        c.explanation = "\n".join(lines)
