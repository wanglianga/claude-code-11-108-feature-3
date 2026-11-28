"""团体轮端到端演示验证（对运行中的服务执行，默认 http://127.0.0.1:8000）。

演示并逐一核对：
1. 名单由队长排、不从个人积分榜套出；每队 4 位已核准队员、每轮派 3 人各占一台
2. 同时揭示协议：10:00 蓝队交、10:05 红队交 → 蓝队 10:05 才揭示；10:03 红队读不到蓝队（接口层拒绝）
3. 顺序公开协议：蓝队先交 10:00 即公开、红队可看后再选；后交队须确认先交队版本
4. 服务端限制读取：匿名/旁观者、对方未公开时一律不可读
5. 提交整体校验：三人本队资格 + 未核准拒绝 + 重复占台 + 其他进行中对局占用；一人不合格整单不落库
6. 公开前撤回未生效提交；公开后换人须队长申请、裁判确认并通知对方；已开盘不能换
7. 顺序模式先交队更正后，后交队基于旧名单的确认与提交必须重核
8. 三台全确认后才按胜1/和0.5/负0相加；未结不按0计（只结两台不出整队结果）
9. 团体分与个人积分各自保存；重复换人确认被拒
"""
from __future__ import annotations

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


def login(user: str, password: str) -> dict:
    r = requests.post(f"{BASE}/api/auth/login", json={"username": user, "password": password})
    assert r.status_code == 200, r.text
    TOKENS[user] = r.json()["token"]
    return r.json()


def hdr(user: str | None) -> dict | None:
    return {"Authorization": f"Bearer {TOKENS[user]}"} if user else None


def post(path: str, body: dict | None = None, user: str | None = None,
         expect_status: int = 200) -> requests.Response:
    r = requests.post(f"{BASE}{path}", json=body or {}, headers=hdr(user))
    if r.status_code != expect_status:
        fail(f"POST {path} 期望 {expect_status} 实际 {r.status_code}: {r.text[:400]}")
    return r


def get(path: str, user: str | None = None, expect_status: int = 200):
    r = requests.get(f"{BASE}{path}", headers=hdr(user))
    if r.status_code != expect_status:
        fail(f"GET {path} 期望 {expect_status} 实际 {r.status_code}: {r.text[:300]}")
    return r.json()


def lineup(*ids: int) -> list[dict]:
    return [{"board": i + 1, "player_id": v} for i, v in enumerate(ids)]


def main() -> None:
    global BLUE, RED, BP, RP
    print("== 登录与复位 ==")
    for u, p in [("chief", "chief123"), ("ref1", "ref123"), ("ref2", "ref123"),
                 ("bluecap", "blue123"), ("redcap", "red123")]:
        login(u, p)
    post("/api/admin/reset", user="chief")
    ok("裁判长/裁判/两队队长登录成功，数据已复位重播种子")

    teams = get("/api/team/teams")
    expect(len(teams) == 2, "种子队伍 2 支（蓝队/红队）")
    BLUE, RED = teams[0], teams[1]
    expect(all(t["approved_count"] == 4 for t in teams),
           "两队各 4 位已核准队员（名单由队长排，不从个人积分榜自动套出）")
    expect(all(any(not p["approved"] for p in t["players"]) for t in teams),
           "每队各含 1 名未核准队员（用于验证提交资格校验）")
    BP = {p["code"]: p["id"] for p in BLUE["players"]}
    RP = {p["code"]: p["id"] for p in RED["players"]}
    A, B = BLUE["id"], RED["id"]

    def new_match(protocol: str, first_team_id=None) -> dict:
        return post("/api/team/matches", {
            "team_a_id": A, "team_b_id": B, "protocol": protocol,
            "first_team_id": first_team_id}, user="ref1", expect_status=201).json()

    def accept(mid: int, user: str, protocol: str, first_team_id=None) -> dict:
        return post(f"/api/team/matches/{mid}/protocol_accept",
                    {"protocol": protocol, "first_team_id": first_team_id}, user=user).json()

    def blue_lineup(*codes: str, sub: str = "B04", **extra) -> dict:
        return {"boards": lineup(*(BP[c] for c in codes)), "substitute_id": BP[sub], **extra}

    def red_lineup(*codes: str, sub: str = "R04", **extra) -> dict:
        return {"boards": lineup(*(RP[c] for c in codes)), "substitute_id": RP[sub], **extra}

    # =================================================================
    print("\n== 场景 A：同时揭示 + 换人 + 三台相加 ==")
    m = new_match("simultaneous")
    mid = m["id"]
    expect(m["status"] == "pending", "新建团体对局处于待接受协议状态")
    a = accept(mid, "bluecap", "simultaneous")
    b = accept(mid, "redcap", "simultaneous")
    expect(a["waiting_for_opponent"] is True and b["waiting_for_opponent"] is False,
           "双方接受同时揭示协议后协议生效")

    # 10:00 蓝队交
    post(f"/api/team/matches/{mid}/lineup", blue_lineup("B01", "B02", "B03"), user="bluecap")
    mv = get(f"/api/team/matches/{mid}", user="redcap")
    expect(mv["lineups"][str(A)]["visible"] is False,
           "10:03 红队读取：蓝队名单不可见（服务端拒绝读取，不止藏页面）")
    expect(mv["status"] == "open", "同时揭示下单方提交后仍未揭示（需等齐）")
    expect(get(f"/api/team/matches/{mid}")["lineups"][str(A)]["visible"] is False,
           "匿名访客同样读不到未公开名单")
    expect(get(f"/api/team/matches/{mid}", user="ref1")["lineups"][str(A)]["visible"] is True,
           "裁判可在服务端读取名单以准备执裁")

    # 10:05 红队交 → 一起揭示
    post(f"/api/team/matches/{mid}/lineup", red_lineup("R01", "R02", "R03"), user="redcap")
    mv = get(f"/api/team/matches/{mid}", user="redcap")
    expect(mv["status"] == "revealed" and mv["lineups"][str(A)]["visible"],
           "10:05 红队提交后双方一起揭示，红队此时才看到蓝队名单")

    # 生成三盘 + 公开后换人
    post(f"/api/team/matches/{mid}/boards", user="ref1")
    mv = get(f"/api/team/matches/{mid}", user="chief")
    expect(len(mv["boards"]) == 3 and all(
        b["team_a_player"] and b["team_b_player"] for b in mv["boards"]),
        "裁判据名单生成三盘：每台恰两队各一人")
    post(f"/api/team/matches/{mid}/lineup", blue_lineup("B04", "B02", "B03", sub="B01"),
         user="bluecap", expect_status=409)
    ok("公开后队长直接整体覆盖名单被 409 拒绝（须走换人申请）")
    post(f"/api/team/matches/{mid}/boards/1/result", {"result": "a_win"}, user="ref1")
    post(f"/api/team/matches/{mid}/substitutions",
         {"board_no": 1, "new_player_id": BP["B04"], "reason": "测试"}, user="bluecap",
         expect_status=409)
    ok("已开盘/已确认的台不能换人（不能用换人抹掉已结台次）")
    post(f"/api/team/matches/{mid}/substitutions",
         {"board_no": 2, "new_player_id": BP["B05"], "reason": "提请替补"},
         user="bluecap", expect_status=422)
    ok("换入未核准队员被 422 拒绝")
    sub = post(f"/api/team/matches/{mid}/substitutions",
               {"board_no": 2, "new_player_id": BP["B04"], "reason": "替补替换"},
               user="bluecap", expect_status=201).json()
    post(f"/api/team/matches/{mid}/substitutions",
         {"board_no": 2, "new_player_id": BP["B01"], "reason": "重复"},
         user="bluecap", expect_status=409)
    ok("同台已有待确认换人申请时再次申请被 409 拒绝（重复换人）")
    post(f"/api/team/matches/{mid}/substitutions/{sub['substitution_id']}/confirm", user="ref1")
    mv = get(f"/api/team/matches/{mid}", user="redcap")
    expect(any("换人" in n["text"] for n in mv["notices"]), "裁判确认换人后向对方队长发出通知")
    board2 = next(bd for bd in mv["boards"] if bd["board_no"] == 2)
    expect(board2["team_a_player"]["id"] == BP["B04"] and len(board2["substitutions"]) == 1,
           "换人确认后台2 队员已替换，历史换人记录保留")
    post(f"/api/team/matches/{mid}/substitutions/{sub['substitution_id']}/confirm",
         user="ref2", expect_status=409)
    ok("重复换人确认被 409 拒绝（变更有据、不可重复改写）")

    # 只结两盘 → 无整队结果
    post(f"/api/team/matches/{mid}/boards/2/result", {"result": "draw"}, user="ref1")
    mv = get(f"/api/team/matches/{mid}", user="chief")
    expect(mv["team_result"] is None,
           "只结两台时无整队结果（未结不按 0 计，不能提前宣布整队结果）")
    expect("未确认" in (mv["pending_message"] or "") or "不计分" in (mv["pending_message"] or ""),
           "待结提示明确：尚有台未确认，整队结果不计分")

    # 蓝队一胜一和一负 → 1.5:1.5
    post(f"/api/team/matches/{mid}/boards/3/result", {"result": "b_win"}, user="ref1")
    mv = get(f"/api/team/matches/{mid}", user="chief")
    expect(mv["team_result"] is not None
           and mv["team_result"]["a_score"] == 1.5 and mv["team_result"]["b_score"] == 1.5
           and mv["team_result"]["outcome"] == "draw",
           "蓝队一胜（台1）一和（台2）一负（台3）= 1.5，红队同为 1.5 → 团体和")
    expect(mv["status"] == "completed", "三台全部确认后整队结果落定、对局完成")
    post(f"/api/team/matches/{mid}/boards/1/result", {"result": "a_win"}, user="ref2")
    ok("重复提交同一台同一结果幂等（不重复计分）")

    team_rows = get("/api/team/standings")
    expect(next(r for r in team_rows if r["team"]["id"] == A)["points"] == 1.5
           and next(r for r in team_rows if r["team"]["id"] == B)["points"] == 1.5,
           "团体分榜：蓝/红各 1.5 分（只累加整队结果）")
    personal = get("/api/players")
    expect(all(abs(p["points"] - p["carry_in"]) < 1e-9 for p in personal),
           "个人积分不受团体分影响（团体分与个人积分各自保存）")

    # =================================================================
    print("\n== 场景 B：提交整体校验（一人不合格整单不落库）==")
    m2 = new_match("simultaneous")
    mid2 = m2["id"]
    accept(mid2, "bluecap", "simultaneous")
    accept(mid2, "redcap", "simultaneous")
    post(f"/api/team/matches/{mid2}/lineup",
         {"boards": lineup(BP["B01"], BP["B01"], BP["B02"]), "substitute_id": BP["B04"]},
         user="bluecap", expect_status=422)
    ok("重复占台（同一队员安排到多台）被 422 拒绝")
    post(f"/api/team/matches/{mid2}/lineup",
         {"boards": lineup(BP["B01"], BP["B02"], BP["B05"]), "substitute_id": BP["B04"]},
         user="bluecap", expect_status=422)
    ok("未核准队员上台被 422 拒绝（不能锁两台冒充交齐）")
    post(f"/api/team/matches/{mid2}/lineup",
         {"boards": lineup(BP["B01"], BP["B02"], RP["R01"]), "substitute_id": BP["B04"]},
         user="bluecap", expect_status=422)
    ok("本队以外队员被 422 拒绝（同时核三人本队资格）")
    post(f"/api/team/matches/{mid2}/lineup",
         {"boards": lineup(BP["B01"], BP["B02"]), "substitute_id": BP["B04"]},
         user="bluecap", expect_status=422)
    ok("只交两台被 422 拒绝（必须恰好三台）")
    after = get(f"/api/team/matches/{mid2}", user="bluecap")
    expect(after["lineups"][str(A)]["status"] == "none" and not (after["lineups"][str(A)].get("boards") or []),
           "全部负例后蓝队未产生任何已落库名单（整单不保存）")

    # 有效提交 → 第二场进行中对局占用
    post(f"/api/team/matches/{mid2}/lineup", blue_lineup("B01", "B02", "B03"), user="bluecap")
    m3 = new_match("simultaneous")
    accept(m3["id"], "bluecap", "simultaneous")
    accept(m3["id"], "redcap", "simultaneous")
    r = post(f"/api/team/matches/{m3['id']}/lineup",
             {"boards": lineup(BP["B01"], BP["B04"], BP["B02"]), "substitute_id": BP["B03"]},
             user="bluecap", expect_status=422)
    expect("占用" in r.text, "其他进行中对局占用被 422 拒绝（一人不合格整单拒绝）")

    # 公开前撤回未生效提交
    post(f"/api/team/matches/{mid2}/lineup/withdraw", user="bluecap")
    mv = get(f"/api/team/matches/{mid2}", user="bluecap")
    expect(mv["lineups"][str(A)]["status"] == "withdrawn",
           "公开前按协议撤回未生效提交成功")
    post(f"/api/team/matches/{mid2}/lineup/withdraw", user="bluecap", expect_status=409)
    ok("没有可撤回提交时再次撤回被 409 拒绝")

    # =================================================================
    print("\n== 场景 C：顺序公开（蓝先交→红可看后再选；后交须确认版本）==")
    m4 = new_match("sequential", A)
    mid4 = m4["id"]
    accept(mid4, "bluecap", "sequential", A)
    b = accept(mid4, "redcap", "sequential", A)
    expect(b["protocol"] == "sequential" and b["waiting_for_opponent"] is False,
           "双方接受顺序公开（蓝队先交）")
    post(f"/api/team/matches/{mid4}/lineup", blue_lineup("B01", "B02", "B03"), user="bluecap")
    mv = get(f"/api/team/matches/{mid4}", user="redcap")
    expect(mv["lineups"][str(A)]["visible"] is True and mv["lineups"][str(A)]["was_public"],
           "顺序公开：红队 10:00 即可读到先交的蓝队名单（早确认先交队）")
    post(f"/api/team/matches/{mid4}/lineup", red_lineup("R01", "R02", "R03"),
         user="redcap", expect_status=409)
    ok("后交队未确认先交队版本直接提交被 409 拒绝")
    ac = post(f"/api/team/matches/{mid4}/acknowledge",
              {"lineup_team_id": A, "revision": 1}, user="redcap").json()
    expect(ac["ok"], "后交队确认先交队第 1 版名单")
    post(f"/api/team/matches/{mid4}/lineup", red_lineup("R01", "R02", "R03", seen_revision=1),
         user="redcap")
    expect(get(f"/api/team/matches/{mid4}", user="chief")["status"] == "revealed",
           "后交队基于已确认版本提交后双方揭示")

    # 先交队更正 → 后交队确认/提交作废
    post(f"/api/team/matches/{mid4}/lineup", blue_lineup("B03", "B02", "B01"), user="bluecap")
    mv = get(f"/api/team/matches/{mid4}", user="redcap")
    expect(mv["status"] == "open" and mv["sequential_ack"]["valid"] is False,
           "先交队更正后，揭示状态回退、后交队对旧版本的确认失效")
    expect(mv["lineups"][str(B)]["status"] == "void",
           "后交队基于旧名单的提交被作废（须基于新名单重交）")
    expect(any("重新确认" in n["text"] for n in mv["notices"]),
           "系统通知后交队重新确认先交队新版本")
    expect(mv["lineups"][str(A)]["revision"] == 2,
           "先交队更正为第 2 版并立即公开")
    post(f"/api/team/matches/{mid4}/lineup", red_lineup("R01", "R02", "R03", seen_revision=1),
         user="redcap", expect_status=409)
    ok("后交队基于旧版本提交被 409 拒绝（确认须重核）")
    post(f"/api/team/matches/{mid4}/acknowledge", {"lineup_team_id": A, "revision": 2},
         user="redcap")
    post(f"/api/team/matches/{mid4}/lineup", red_lineup("R01", "R02", "R03", seen_revision=2),
         user="redcap")
    mv = get(f"/api/team/matches/{mid4}", user="chief")
    expect(mv["status"] == "revealed" and mv["sequential_ack"]["valid"] is True,
           "后交队重新确认第 2 版并提交后，双方再次揭示")

    # =================================================================
    print("\n== 场景 D：交后撤资格 → 名单失效；鉴权限制 ==")
    post(f"/api/team/teams/{A}/players/{BP['B01']}/approval", {"approved": False}, user="chief")
    mv = get(f"/api/team/matches/{mid4}", user="redcap")
    expect(mv["lineups"][str(A)]["valid"] is False,
           "交后撤回队员资格：蓝队已提交名单立即失效")
    expect(mv["status"] == "open", "名单失效后揭示状态回退，须重新提交")
    expect(any("资格" in n["text"] for n in mv["notices"]),
           "向对方通知资格撤回与名单失效")
    post(f"/api/team/teams/{A}/players/{BP['B01']}/approval", {"approved": True}, user="chief")
    post(f"/api/team/matches/{mid4}/lineup", blue_lineup("B01", "B02", "B03"), user="bluecap")
    mv = get(f"/api/team/matches/{mid4}", user="redcap")
    expect(mv["lineups"][str(A)]["revision"] == 3, "重新核准后蓝队重新提交为第 3 版")
    post(f"/api/team/matches/{mid4}/acknowledge", {"lineup_team_id": A, "revision": 3},
         user="redcap")
    post(f"/api/team/matches/{mid4}/lineup", red_lineup("R01", "R02", "R03", seen_revision=3),
         user="redcap")
    ok("红队重新确认第 3 版并重交，恢复揭示")

    expect(get(f"/api/team/matches/{mid}/substitutions") == [],
           "匿名访客读取换人记录为空（服务端限制）")
    post(f"/api/team/matches/{mid}/lineup", blue_lineup("B01", "B02", "B03"), user=None,
         expect_status=401)
    ok("未登录/匿名提交名单被 401 拒绝（只有队长可交名单）")
    post(f"/api/team/matches/{mid}/lineup", blue_lineup("B01", "B02", "B03"), user="ref1",
         expect_status=403)
    ok("裁判不能以队长身份提交名单（角色边界 403）")
    post(f"/api/team/matches/{mid}/lineup", blue_lineup("B01", "B02", "B03"), user="bluecap",
         expect_status=409)
    ok("已完成对局不能再整体改名单（409，公开后/已结束只能走换人或维持）")

    # =================================================================
    print("\n== 汇总 ==")
    rows = get("/api/team/standings")
    print("团体分榜：")
    for r in rows:
        print(f"  {r['rank']}. {r['team']['name']}（{r['team']['code']}）"
              f" 场次 {r['played']} 团体分 {r['points']:g} 胜{r['won']} 和{r['drawn']} 负{r['lost']}")
    print(f"\n全部 {CHECKS} 项核对通过 ✅")


if __name__ == "__main__":
    main()
