"""端到端演示验证脚本（对运行中的服务执行，默认 http://127.0.0.1:8000）。

演示并逐一核对：
1. 两裁判同发同一结果 —— 幂等只记一次
2. 迟到退赛 —— 发布前复核出席，退赛后重排产生轮空
3. 重复对手 —— 硬限制，跨轮绝不重配
4. 一人多局 —— 每轮每人最多一局
5. 双方报分冲突 —— 进入争议，裁判长裁定后计分
6. 下轮发布前改判 —— 保留原局、重算积分；发布前复核积分快照拦截过期对阵
7. 重复结赛只计一次；开过的局不能重排删除；后续已实赛不能静默换人
8. 每轮核对：对阵、确认积分、轮空数、每个人当前应到的台
"""
from __future__ import annotations

import concurrent.futures
import os
import sys

import requests

BASE = os.getenv("API_BASE", "http://127.0.0.1:8000")
TOKENS: dict[str, str] = {}
CHECKS = 0


def ok(msg: str) -> None:
    global CHECKS
    CHECKS += 1
    print(f"  [PASS {CHECKS:02d}] {msg}")


def fail(msg: str) -> None:
    print(f"  [FAIL] {msg}")
    sys.exit(1)


def expect(cond: bool, msg: str) -> None:
    if not cond:
        fail(msg)
    ok(msg)


def login(user: str, password: str) -> None:
    r = requests.post(f"{BASE}/api/auth/login", json={"username": user, "password": password})
    assert r.status_code == 200, r.text
    TOKENS[user] = r.json()["token"]


def hdr(user: str) -> dict:
    return {"Authorization": f"Bearer {TOKENS[user]}"}


def post(path: str, body: dict | None = None, user: str | None = None,
         expect_status: int = 200) -> requests.Response:
    r = requests.post(f"{BASE}{path}", json=body or {},
                      headers=hdr(user) if user else None)
    if r.status_code != expect_status:
        fail(f"POST {path} 期望 {expect_status} 实际 {r.status_code}: {r.text[:300]}")
    return r


def get(path: str) -> dict:
    r = requests.get(f"{BASE}{path}")
    if r.status_code != 200:
        fail(f"GET {path} -> {r.status_code}: {r.text[:300]}")
    return r.json()


def main() -> None:
    print("== 登录与复位 ==")
    login("chief", "chief123")
    login("ref1", "ref123")
    login("ref2", "ref123")
    post("/api/admin/reset", user="chief")
    ok("裁判长/裁判登录成功，数据已复位重播种子")

    players = get("/api/players")
    by_code = {p["code"]: p for p in players}
    pid = {code: p["id"] for code, p in by_code.items()}
    expect(len(players) == 8, "种子选手 8 人，唯一身份+俱乐部+稳定种子号")
    expect(len({p["seed"] for p in players}) == 8, "种子号全员唯一（稳定种子号）")

    expected = {p["id"]: float(p["carry_in"]) for p in players}
    met_pairs: set[frozenset] = set()
    bye_of: dict[int, int] = {}  # player_id -> 轮空次数

    def current_round_id() -> int:
        return get("/api/rounds/current")["round"]["id"]

    def games_of(round_id: int) -> list[dict]:
        return get(f"/api/games?round_id={round_id}")

    def standings() -> list[dict]:
        return get("/api/standings")

    def check_no_repeat_and_single_game(round_games: list[dict], label: str) -> None:
        seen: set[int] = set()
        for g in round_games:
            if g["is_bye"]:
                continue
            a, b = g["player1"]["id"], g["player2"]["id"]
            expect(a not in seen and b not in seen,
                   f"{label}：{g['player1']['name']}、{g['player2']['name']} 本轮最多一局（一人多局检查）")
            seen.add(a)
            seen.add(b)
            expect(frozenset((a, b)) not in met_pairs,
                   f"{label}：{g['player1']['name']} vs {g['player2']['name']} 非历史相遇（重复对手检查）")
        for g in round_games:
            if not g["is_bye"]:
                met_pairs.add(frozenset((g["player1"]["id"], g["player2"]["id"])))

    def confirm_start_finish(round_id: int, plan: dict[int, str],
                             special=None) -> None:
        """plan: table_no -> result；special: 回调处理特殊局。"""
        for g in games_of(round_id):
            if g["is_bye"]:
                continue
            post(f"/api/games/{g['id']}/confirm", {"player_id": g["player1"]["id"]})
            post(f"/api/games/{g['id']}/confirm", {"player_id": g["player2"]["id"]})
        for g in games_of(round_id):
            if not g["is_bye"]:
                g2 = get(f"/api/games/{g['id']}")
                assert g2["status"] == "ready", g2
                post(f"/api/games/{g['id']}/start", user="ref1")
        for g in games_of(round_id):
            if g["is_bye"]:
                continue
            t = g["table_no"]
            if special and t in special:
                special[t](g)
            else:
                result = plan[t]
                post(f"/api/games/{g['id']}/player_report",
                     {"player_id": g["player1"]["id"], "result": result})
                post(f"/api/games/{g['id']}/player_report",
                     {"player_id": g["player2"]["id"], "result": result})
                apply_result(g, result)

    def apply_result(g: dict, result: str) -> None:
        pts = {"p1_win": (1.0, 0.0), "draw": (0.5, 0.5), "p2_win": (0.0, 1.0)}[result]
        expected[g["player1"]["id"]] += pts[0]
        expected[g["player2"]["id"]] += pts[1]

    def check_standings(label: str) -> None:
        rows = standings()
        for row in rows:
            p = row["player"]
            exp = round(expected[p["id"]], 1)
            got = round(row["points"], 1)
            if abs(exp - got) > 1e-9:
                fail(f"{label}：{p['name']} 积分期望 {exp} 实际 {got}")
            if row["breakdown"][0]["kind"] != "carry_in" or \
                    abs(row["breakdown"][0]["points"] - p["carry_in"]) > 1e-9:
                fail(f"{label}：{p['name']} 带入分未单列起始项")
        pts_sorted = [(-r["points"], r["player"]["seed"]) for r in rows]
        if pts_sorted != sorted(pts_sorted):
            fail(f"{label}：名次未按确认积分降序、同分种子升序")
        ok(f"{label}：确认积分、带入分起始项、名次排序全部正确")

    # ================= 第 1 轮 =================
    print("\n== 第1轮：登记、编排（含 AB/CD 权衡）、发布、开结赛 ==")
    r1 = current_round_id()
    post(f"/api/rounds/{r1}/checkin_all", user="ref1")
    att = get(f"/api/rounds/{r1}/attendance")
    expect(len([a for a in att if a["status"] == "present"]) == 8, "第1轮 8 人确认出席")

    cands = post(f"/api/rounds/{r1}/candidates", user="ref1").json()["candidates"]
    expect(len(cands) >= 2, f"生成 {len(cands)} 个可解释候选（含代价与取舍说明）")
    costs = {(round(c["total_diff"], 1), c["same_club"]) for c in cands}
    min_diff = min(c[0] for c in costs)
    min_club = min(c[1] for c in costs)
    cand_min_diff = next(c for c in cands if round(c["total_diff"], 1) == min_diff)
    cand_min_club = next(c for c in cands if c["same_club"] == min_club)
    expect(min_club < cand_min_diff["same_club"],
           f"权衡成立：分差最小方案同门 {cand_min_diff['same_club']} 场，"
           f"另有同门最少方案仅 {min_club} 场（两种均可批准）")
    expect("代价" in cand_min_diff["explanation"] and "硬限制" in cand_min_diff["explanation"],
           "候选说明包含代价与硬限制校验（为什么这么排）")
    for c in cands:
        flat = [x for pair in c["games"] for x in pair] + ([c["bye"]] if c["bye"] else [])
        assert len(flat) == len(set(flat)) == 8, "候选必须恰好覆盖全部出席者且无人多局"
    ok("全部候选均满足：每人最多一局、恰好覆盖出席者")

    # 批准“同门最少”方案（演示软目标权衡的另一种取向同样可批准）
    chosen = cand_min_club
    post(f"/api/rounds/{r1}/approve",
         {"games": chosen["games"], "bye": chosen["bye"],
          "label": chosen["label"], "note": chosen["explanation"]}, user="ref1")
    ok(f"批准候选【{chosen['label']}】：总分差 {chosen['total_diff']}，同门 {chosen['same_club']} 场")

    post(f"/api/rounds/{r1}/publish", user="chief")
    post(f"/api/rounds/{r1}/publish", user="chief", expect_status=409)
    ok("第1轮发布成功；重复发布被 409 拒绝")

    r1_games = games_of(r1)
    check_no_repeat_and_single_game(r1_games, "第1轮")

    # 两裁判同发同一结果（并发）——幂等只记一次
    g1 = next(g for g in r1_games if not g["is_bye"] and g["table_no"] == 1)
    post(f"/api/games/{g1['id']}/confirm", {"player_id": g1["player1"]["id"]})
    post(f"/api/games/{g1['id']}/confirm", {"player_id": g1["player2"]["id"]})
    post(f"/api/games/{g1['id']}/start", user="ref1")
    with concurrent.futures.ThreadPoolExecutor(2) as ex:
        futs = [ex.submit(requests.post, f"{BASE}/api/games/{g1['id']}/referee_report",
                          json={"result": "p1_win"}, headers=hdr(u)) for u in ("ref1", "ref2")]
        codes = [f.result().status_code for f in futs]
    g1_after = get(f"/api/games/{g1['id']}")
    ref_reports = [r for r in g1_after["reports"] if r["reporter_type"] == "referee"]
    expect(codes == [200, 200] and len(ref_reports) == 1,
           "两裁判同发同一结果：均 200，记录只记一次（幂等）")

    # 双方选手一致报分 → 确认计分
    post(f"/api/games/{g1['id']}/player_report",
         {"player_id": g1["player1"]["id"], "result": "p1_win"})
    post(f"/api/games/{g1['id']}/player_report",
         {"player_id": g1["player2"]["id"], "result": "p1_win"})
    g1_done = get(f"/api/games/{g1['id']}")
    expect(g1_done["status"] == "confirmed" and g1_done["result"] == "p1_win",
           "双方报分一致 → 结果确认计分")
    apply_result(g1, "p1_win")

    # 重复结赛只计一次
    before = standings()
    dup = post(f"/api/games/{g1['id']}/referee_report", {"result": "p1_win"}, user="ref1")
    after = standings()
    expect(dup.json().get("note") is not None and before == after,
           "已确认对局重复结赛：返回幂等提示且积分不变（只计一次）")

    # 其余对局：台2 双方冲突 → 裁判长裁定；其余一致
    def special_round1(g):
        post(f"/api/games/{g['id']}/player_report",
             {"player_id": g["player1"]["id"], "result": "p1_win"})
        post(f"/api/games/{g['id']}/player_report",
             {"player_id": g["player2"]["id"], "result": "p2_win"})
        st = get(f"/api/games/{g['id']}")
        expect(st["status"] == "disputed", "双方报分冲突 → 进入争议待裁定")
        post(f"/api/games/{g['id']}/rule",
             {"result": "draw", "reason": "现场记录核对为和棋"}, user="chief")
        st2 = get(f"/api/games/{g['id']}")
        expect(st2["status"] == "confirmed" and st2["result"] == "draw",
               "裁判长裁定后计分（和棋各 0.5）")
        apply_result(g, "draw")

    remaining = [g for g in games_of(r1) if not g["is_bye"] and g["table_no"] != 1]
    for g in remaining:
        post(f"/api/games/{g['id']}/confirm", {"player_id": g["player1"]["id"]})
        post(f"/api/games/{g['id']}/confirm", {"player_id": g["player2"]["id"]})
        post(f"/api/games/{g['id']}/start", user="ref2")
    for g in remaining:
        if g["table_no"] == 2:
            special_round1(g)
        else:
            post(f"/api/games/{g['id']}/player_report",
                 {"player_id": g["player1"]["id"], "result": "p1_win"})
            post(f"/api/games/{g['id']}/player_report",
                 {"player_id": g["player2"]["id"], "result": "p1_win"})
            apply_result(g, "p1_win")

    meta = get("/api/meta")
    expect(meta["round"]["status"] == "completed", "第1轮全部确认后自动完成")
    check_standings("第1轮结束后")

    # 已发布轮次不得重排
    post(f"/api/rounds/{r1}/candidates", user="ref1", expect_status=409)
    ok("已发布轮次重新编排被 409 拒绝（开过的局不能重排删除）")

    # ================= 第 2 轮 =================
    print("\n== 第2轮：迟到退赛 → 轮空；发布前复核出席 ==")
    r2 = post("/api/rounds/next", user="chief", expect_status=201).json()["id"]
    post(f"/api/rounds/{r2}/checkin_all", user="ref1")
    cands2 = post(f"/api/rounds/{r2}/candidates", user="ref1").json()["candidates"]
    post(f"/api/rounds/{r2}/approve",
         {"games": cands2[0]["games"], "bye": cands2[0]["bye"],
          "label": cands2[0]["label"]}, user="ref1")
    # 迟到退赛：P008 退赛（批准候选之后、发布之前）
    post(f"/api/rounds/{r2}/withdraw", {"player_id": pid["P008"]}, user="ref1")
    ok("P008 迟到退赛，出席 8 → 7")
    post(f"/api/rounds/{r2}/publish", user="chief", expect_status=409)
    ok("退赛后直接发布被 409 拦截（发布前复核出席名单）")
    cands2 = post(f"/api/rounds/{r2}/candidates", user="ref1").json()["candidates"]
    expect(all(c["bye"] is not None for c in cands2), "奇数出席：每个候选恰有一人轮空")
    chosen2 = cands2[0]
    bye_pid = chosen2["bye"]
    post(f"/api/rounds/{r2}/approve",
         {"games": chosen2["games"], "bye": bye_pid,
          "label": chosen2["label"], "note": chosen2["explanation"]}, user="ref1")
    post(f"/api/rounds/{r2}/publish", user="chief")
    ok("重新生成并批准候选后发布成功")
    expected[bye_pid] += 1.0
    bye_of[bye_pid] = bye_of.get(bye_pid, 0) + 1
    bye_name = next(p["name"] for p in players if p["id"] == bye_pid)
    ok(f"轮空给 {bye_name}，即时确认得 1 分")

    r2_games = games_of(r2)
    expect(all(g["player1"]["id"] != pid["P008"] and
               (g["player2"] is None or g["player2"]["id"] != pid["P008"])
               for g in r2_games), "退赛选手本轮无任何对局与台号")
    check_no_repeat_and_single_game(r2_games, "第2轮")
    rows2 = standings()
    t2 = {r["player"]["id"]: r["current_table"] for r in rows2}
    expect(t2[pid["P008"]] is None, "退赛选手当前无应到台号")
    expect(t2[bye_pid] == "BYE", "轮空选手当前台号标记为轮空")
    ok("第2轮各人当前应到的台核对无误")

    confirm_start_finish(r2, {1: "p1_win", 2: "draw", 3: "p1_win"})
    meta = get("/api/meta")
    expect(meta["round"]["status"] == "completed", "第2轮全部确认后自动完成")
    check_standings("第2轮结束后")

    # ================= 改判（第3轮发布前） =================
    print("\n== 改判：下轮发布前更正，保留原局并重算积分 ==")
    r3 = post("/api/rounds/next", user="chief", expect_status=201).json()["id"]
    post(f"/api/rounds/{r3}/checkin_all", user="ref1")
    cands3 = post(f"/api/rounds/{r3}/candidates", user="ref1").json()["candidates"]
    post(f"/api/rounds/{r3}/approve",
         {"games": cands3[0]["games"], "bye": cands3[0]["bye"],
          "label": cands3[0]["label"]}, user="ref1")

    g_r2_t1 = next(g for g in games_of(r2) if not g["is_bye"] and g["table_no"] == 1)
    post(f"/api/games/{g_r2_t1['id']}/correct",
         {"result": "draw", "reason": "录像复核：实为和棋"}, user="chief")
    expected[g_r2_t1["player1"]["id"]] -= 0.5
    expected[g_r2_t1["player2"]["id"]] += 0.5
    g_corr = get(f"/api/games/{g_r2_t1['id']}")
    expect(g_corr["result"] == "draw" and g_corr["result_source"] == "chief_corrected",
           "改判保留原局记录，仅更正结果")
    check_standings("改判后积分重算")

    post(f"/api/rounds/{r3}/publish", user="chief", expect_status=409)
    ok("改判后旧候选直接发布被 409 拦截（发布前复核积分快照）")

    # ================= 第 3 轮 =================
    print("\n== 第3轮：按改判后积分重排；后续锁定规则 ==")
    cands3 = post(f"/api/rounds/{r3}/candidates", user="ref1").json()["candidates"]
    chosen3 = cands3[0]
    post(f"/api/rounds/{r3}/approve",
         {"games": chosen3["games"], "bye": chosen3["bye"],
          "label": chosen3["label"], "note": chosen3["explanation"]}, user="ref1")
    post(f"/api/rounds/{r3}/publish", user="chief")
    ok("按改判后积分重新生成候选并发布成功")

    post(f"/api/games/{g_r2_t1['id']}/correct",
         {"result": "p1_win", "reason": "试图回改"}, user="chief", expect_status=409)
    ok("第3轮发布后，改判第2轮结果被 409 拒绝（后续已发布不可回改）")
    post(f"/api/rounds/{r3}/withdraw", {"player_id": pid["P008"]}, user="ref1",
         expect_status=409)
    ok("第3轮发布后办理退赛被 409 拒绝（已实赛轮次不能静默换人）")

    r3_games = games_of(r3)
    check_no_repeat_and_single_game(r3_games, "第3轮")
    rows3 = standings()
    table_of = {row["player"]["id"]: row["current_table"] for row in rows3}
    tables: dict[int, list[str]] = {}
    for row in rows3:
        t = row["current_table"]
        assert t is not None and t != "BYE", "第3轮 8 人出席，人人都应有台号"
        tables.setdefault(t, []).append(row["player"]["name"])
    expect(sorted(tables.keys()) == [1, 2, 3, 4] and
           all(len(v) == 2 for v in tables.values()),
           f"第3轮每台恰两人、台号 1-4：{tables}")

    confirm_start_finish(r3, {1: "p2_win", 2: "p1_win", 3: "draw", 4: "p1_win"})
    meta = get("/api/meta")
    expect(meta["round"]["status"] == "completed", "第3轮全部确认后自动完成")
    check_standings("第3轮结束后（含改判重算）")

    # ================= 汇总核对 =================
    print("\n== 汇总核对 ==")
    rows = standings()
    total_byes = sum(r["bye_count"] for r in rows)
    expect(total_byes == 1 and max(r["bye_count"] for r in rows) == 1,
           "全程轮空共 1 次且无人轮空超过一次")
    expect(all(r["breakdown"][0]["kind"] == "carry_in" for r in rows),
           "所有选手带入分均单列起始项（不捏造胜局）")
    print("\n最终积分榜（台号为第3轮发布时各人应到的台）：")
    for r in rows:
        p = r["player"]
        print(f"  {r['rank']}. {p['name']}（{p['club']}/种子{p['seed']}）"
              f" 确认积分 {r['points']:g} 轮空 {r['bye_count']} 第3轮台号 {table_of.get(p['id'])}")
        for item in r["breakdown"]:
            pts = "待确认" if item["points"] is None else f"+{item['points']:g}"
            print(f"      - {item['label']}：{pts}")
    print(f"\n全部 {CHECKS} 项核对通过 ✅")


if __name__ == "__main__":
    main()
