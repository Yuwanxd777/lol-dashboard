# -*- coding: utf-8 -*-
"""transfers_board.py 的 rc_by_teams（RC_TEAM_BATCH／RC_LIMIT）：「隊伍 IN (…)」的 RosterChanges 查詢不被 Cargo 單次上限截斷。
2026-12-03 精進迴圈 #4158：build ④「這些隊近三年的異動」61 隊一次問、limit 5000，實際 5687 列 ⇒ 最舊的 687 列一直被截掉
（joined 少 212 鍵；截進 2023-11 轉會期之後，待滿三年的主教練會查不到職稱、掉到後勤欄）。
這支鎖住：①沒撞到上限時跟一次問完全一樣 ②撞到上限會自己拆開重問、一列不少也不重複、結果新到舊
③拆到剩一隊還是滿的不會無限遞迴 ④對照——舊寫法（一次問）在同一份假資料上真的會掉最舊的加入紀錄
⑤build 的 ④ 真的走 rc_by_teams，而且原始碼裡沒有別的「RosterChanges.Team IN … limit 5000」直接問。

不連網、不讀寫任何資料檔（只 import 模組、讀它的原始碼）。
用法：python scripts/transfers_board_rc_full_test.py [要測的 transfers_board.py 路徑，預設同資料夾那一份]"""
import importlib.util
import io
import os
import re
import sys

if (getattr(sys.stdout, "encoding", "") or "").lower().replace("-", "") != "utf8":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
SRC = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "transfers_board.py")
spec = importlib.util.spec_from_file_location("tb_under_test", SRC)
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)

OK = 0
BAD = []


def ck(cond, msg):
    global OK
    if cond:
        OK += 1
    else:
        BAD.append(msg)
        print("  ✗ " + msg)


FIELDS = "Date_Sort=d,Player=p,Direction=dir,Team=tm,Role=ro"
TAIL = ' AND RosterChanges.Date_Sort>="2023-01-01"'


def make_table(n_teams, per_team):
    """假的 RosterChanges：每隊 per_team 列，日期從 2023-01-01 往後排（一天一列、隊跟隊錯開），Join／Leave 交替。
    每隊最舊那一列一定是 Join「Head Coach」（＝被截斷時第一個掉的那種紀錄）。"""
    rows = []
    for t in range(n_teams):
        tm = "Team %02d" % t
        for i in range(per_team):
            day = i * 3 + (t % 3)
            y, m, d = 2023 + day // 336, 1 + (day % 336) // 28, 1 + day % 28
            rows.append({"d": "%04d-%02d-%02d 00:00:00" % (y, m, d), "p": "P%02d_%03d" % (t, i // 2) if i else "Boss%02d" % t,
                         "dir": "Join" if i % 2 == 0 else "Leave", "tm": tm, "ro": "Head Coach" if i == 0 else "Top"})
    return rows


def make_cargo(table, log):
    """照 Cargo 的行為：where 裡 IN 的隊、日期下限、order_by DESC、limit 截斷（截掉的是最舊的）。"""
    def cargo(params):
        w = params["where"]
        cut = w.index(" AND ") if " AND " in w else len(w)
        teams = set(re.findall(r'"([^"]*)"', w[:cut]))
        lo = re.search(r'Date_Sort>="([^"]+)"', w)
        rows = [dict(x) for x in table if x["tm"] in teams and (not lo or x["d"] >= lo.group(1))]
        rows.sort(key=lambda x: x["d"], reverse=True)
        lim = int(params["limit"])
        log.append((len(teams), len(rows), lim, params.get("order_by"), params.get("tables"), params.get("fields")))
        return rows[:lim]
    return cargo


def ser(rows):
    return sorted("%s|%s|%s|%s|%s" % (x["d"], x["p"], x["dir"], x["tm"], x["ro"]) for x in rows)


def joined_of(rows):
    j = {}
    for x in rows:
        if x.get("dir") == "Join":
            j.setdefault((M.key(x["p"]), x["tm"]), (x["d"][:10], x.get("ro") or ""))
    return j


def main():
    has = hasattr(M, "rc_by_teams")
    ck(has, "transfers_board 要有 rc_by_teams")
    if not has:
        return
    # ── ① 沒撞到上限：61 隊 × 20 列＝1220 列，切兩批問，結果跟一次問完全一樣（含順序上「每個 (人, 隊) 的第一筆」） ──
    small = make_table(61, 20)
    teams = sorted({x["tm"] for x in small})
    log = []
    got = M.rc_by_teams(make_cargo(small, log), teams, TAIL, FIELDS)
    one = make_cargo(small, [])({"where": "RosterChanges.Team IN " + M._in(teams) + TAIL, "limit": "5000"})
    ck(len(got) == 1220 and ser(got) == ser(one), f"沒撞上限：1220 列一列不少，實得 {len(got)}")
    ck(joined_of(got) == joined_of(one), "沒撞上限：joined（每個 (人, 隊) 最近一次加入）跟一次問相同")
    ck([x["d"] for x in got] == sorted((x["d"] for x in got), reverse=True), "結果是新到舊")
    ck([g[0] for g in log] == [32, 29], f"61 隊 ⇒ 兩批 32＋29，實得 {[g[0] for g in log]}")
    ck(all(g[2] == M.RC_LIMIT == 5000 and g[3] == "RosterChanges.Date_Sort DESC" and g[4] == "RosterChanges" and g[5] == FIELDS for g in log),
       "每個查詢都帶 limit 5000、新到舊、RosterChanges、原樣的 fields")
    # ── ② 撞到上限：61 隊 × 95 列＝5795 列（跟實際的 5687 同量級）。每批 32 隊＝3040 列沒滿 ⇒ 兩個查詢就完整 ──
    big = make_table(61, 95)
    log = []
    got = M.rc_by_teams(make_cargo(big, log), teams, TAIL, FIELDS)
    ck(len(got) == 5795 and ser(got) == ser(big), f"5795 列一列不少也不重複，實得 {len(got)}")
    ck(len(log) == 2 and all(g[1] < 5000 for g in log), f"兩個查詢、各自都沒滿，實得 {[(g[0], g[1]) for g in log]}")
    jn = joined_of(got)
    ck(all(("boss%02d" % t, "Team %02d" % t) in jn and jn[("boss%02d" % t, "Team %02d" % t)][1] == "Head Coach" for t in range(61)),
       "每隊最舊的那筆「Head Coach」加入紀錄都在")
    # ── ④ 對照：舊寫法（61 隊一次問、limit 5000）在同一份資料上真的會掉最舊的加入紀錄 ──
    one = make_cargo(big, [])({"where": "RosterChanges.Team IN " + M._in(teams) + TAIL, "limit": "5000"})
    jo = joined_of(one)
    lost = [t for t in range(61) if ("boss%02d" % t, "Team %02d" % t) not in jo]
    ck(len(one) == 5000 and len(lost) == 61, f"對照：一次問只回 5000 列、61 位「Head Coach」的加入紀錄全掉，實得 {len(one)} 列、掉 {len(lost)} 位")
    ck(all(jo[k] == jn[k] for k in jo), "對照：一次問拿得到的鍵，值跟新寫法逐鍵相同（新寫法只多不變）")
    # ── ②b 一批自己就滿：把上限調小（limit 700、每批 32 隊＝3040 列）⇒ 一路對半拆到每批 < 700 列，結果仍完整 ──
    log = []
    got = M.rc_by_teams(make_cargo(big, log), teams, TAIL, FIELDS, limit=700)
    ck(len(got) == 5795 and ser(got) == ser(big), f"limit 700：拆開重問後仍是 5795 列不少不重，實得 {len(got)}")
    ck(any(g[1] >= 700 for g in log) and len(log) > 2, f"limit 700：真的有查詢回滿而被拆開（查詢數 {len(log)}）")
    ck(joined_of(got) == jn, "limit 700：joined 跟沒被拆的那次逐鍵相同（拆法不影響結果）")
    ck([x["d"] for x in got] == sorted((x["d"] for x in got), reverse=True), "limit 700：結果仍是新到舊")
    # ── ③ 剩一隊還是滿的：不無限遞迴，照收那一隊拿得到的（最新的 limit 列） ──
    log = []
    got = M.rc_by_teams(make_cargo(big, log), teams[:3], TAIL, FIELDS, limit=50)
    ck(len(got) == 150 and len(log) == 5, f"3 隊、每隊 95 列、limit 50 ⇒ 3→1＋2→1＋1 共 5 個查詢、收 150 列，實得 {len(log)} 個查詢 {len(got)} 列")
    ck(M.rc_by_teams(make_cargo(big, []), [], TAIL, FIELDS) == [], "空名單 ⇒ 不送查詢、回空")
    # ── ①b 同一個 (人, 隊) 同一天有兩筆（續約＝同日 Leave＋Join）：切批與重排不改變誰先誰後 ──
    same = [{"d": "2026-11-20 00:00:00", "p": "Kingen", "dir": "Join", "tm": "Team 40", "ro": "Top"},
            {"d": "2026-11-20 00:00:00", "p": "Kingen", "dir": "Leave", "tm": "Team 40", "ro": "Top"}]
    tbl = same + make_table(61, 4)
    got = M.rc_by_teams(make_cargo(tbl, []), teams, TAIL, FIELDS)
    first = next(x for x in got if x["p"] == "Kingen")
    one = make_cargo(tbl, [])({"where": "RosterChanges.Team IN " + M._in(teams) + TAIL, "limit": "5000"})
    ck(first["dir"] == next(x for x in one if x["p"] == "Kingen")["dir"], "同日兩筆：先看到的那一筆跟一次問相同（穩定排序）")
    # ── ⑤ 原始碼：build 的 ④ 走 rc_by_teams；沒有別的地方直接問「RosterChanges.Team IN … limit 5000」 ──
    src = io.open(SRC, encoding="utf-8").read()
    ck(len(re.findall(r"\brc = rc_by_teams\(cargo, teams, ", src)) == 1, "build 的 ④（rc = …）走 rc_by_teams")
    direct = re.findall(r'"where": "RosterChanges\.Team IN " \+ _in\(teams\) \+ f\' AND RosterChanges\.Date_Sort>=', src)
    ck(not direct, f"④ 那個「61 隊一次問」的直接查詢不該還在，實得 {len(direct)} 處")
    ck(M.RC_TEAM_BATCH <= 32, f"RC_TEAM_BATCH={M.RC_TEAM_BATCH}：一批的隊數不能悄悄調大（32 隊約 2900 列，上限 5000）")


main()
print("通過 %d 條／失敗 %d 條" % (OK, len(BAD)))
sys.exit(1 if BAD else 0)
