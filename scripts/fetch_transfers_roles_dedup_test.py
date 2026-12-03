# -*- coding: utf-8 -*-
"""fetch_transfers.player_roles：同一頁回來兩次不可以被當成「同名多人」。
2026-12-03 #4156：Cargo 的 IN 不分大小寫，名單裡同一個人有兩種寫法（Huhi／huhi）又切在不同批時，
兩批各把同一頁回一次 ⇒ by[id] 2 列 ⇒ 挑不出唯一 ⇒ 整個不標（Huhi、Kyeahoo、Climber、Maizijian、POUT 都中）。
這支測試鎖住：①同頁去重 ②結果不跟著批次怎麼切而變 ③真的同名多人照舊用賽區挑、挑不出就不標。

沙盒：不連網（cargo 是假的，照「IN 不分大小寫、一批裡同一列只回一次」回答）；只呼叫 player_roles／uniq_pages 兩個純函式，
不碰任何檔案。可以給第二個參數指定要測的 fetch_transfers.py（乾跑複本用）。
用法：python scripts/fetch_transfers_roles_dedup_test.py [fetch_transfers.py 的路徑]"""
import importlib.util
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TARGET = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "fetch_transfers.py")
sys.path.insert(0, HERE)
spec = importlib.util.spec_from_file_location("ft_roles_under_test", TARGET)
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


def row(i, pg, ro, tm, res, ret=0):
    return {"id": i, "pg": pg, "ro": ro, "tm": tm, "ret": ret, "res": res}


# 假的 Players 表（列的樣子照 12-03 14:13 那一班真的回應抄的）
TABLE = [
    row("huhi", "Huhi", "Support", "Sentinels", "North America"),
    row("kyeahoo", "Kyeahoo", "Mid", "Karmine Corp", "Korea"),
    row("Pout", "POUT", "Mid", None, "Korea"),
    row("HOYA", "HOYA", "Top", None, "Korea"),
    row("Hoya", "Hoya (Kim Hyeong-jun)", "Bot", None, "Korea", 1),
    row("Xiaobai", "Xiaobai", "Coach", None, "China"),
    row("xiaobai", "Xiaobai (Chinese Player)", "Bot", None, "China", 1),
    row("Valiant", "Valiant (Korean Player)", "Mid", None, "Korea"),
    row("Valiant", "Valiant (Norwegian Player)", "Top", "Some Team", "EMEA"),
    row("Solo", "Solo", "Top", "Team A", "North America"),
    row("Nobody", "Nobody", "", None, "Korea"),          # 沒有路線 ⇒ 不標
]
SENT = []


def fake_cargo(params):
    """IN 不分大小寫；同一批裡一列只回一次；列的順序照表（不照名單）"""
    names = [n.lower() for n in re.findall(r'"([^"]*)"', params["where"])]
    SENT.append(names)
    return [dict(r) for r in TABLE if str(r["id"]).lower() in names]


def run(names, regions=None):
    """names → 每個名字各寫成一則消息（‹頁|名字› 的寫法），賽區照 regions[名字]"""
    del SENT[:]
    items = [("‹x|%s›" % n, set((regions or {}).get(n, ()))) for n in names]
    return M.player_roles(fake_cargo, items, set())


# 各 125 個：比一批（#4157 起 120）多，兩種寫法才會真的落在不同批——下面每一段都有「對照」條在看這件事
FILL_UP = ["Aa%03dx" % i for i in range(125)]     # 排在 H 前面的填充名字（表裡沒有）
FILL_MID = ["Ma%03dx" % i for i in range(125)]    # 排在大寫 P 與小寫之間
FILL_LOW = ["ab%03dx" % i for i in range(125)]    # 排在大寫開頭與小寫 x 之間

# ── 1. 同一個人兩種寫法、切在不同批 ⇒ 兩種寫法都標得到 ─────────────────────────
names = ["Huhi", "huhi", "Kyeahoo", "kyeahoo", "POUT", "Pout"] + FILL_MID
out = run(names)
batch_of = {}
for bi, part in enumerate(SENT):
    for n in part:
        batch_of.setdefault(n, set()).add(bi)
ck(len(SENT) >= 2, "對照：這組名字真的被切成不只一批（%d 批）" % len(SENT))
ck(len(batch_of.get("huhi", ())) == 2, "對照：Huhi／huhi 真的落在兩批（不然這條測不到東西）")
ck(out.get("Huhi") == ["SUP", "Huhi", "huhi"], "Huhi 兩批各回一次 ⇒ 仍然標成輔助（拿到 %r）" % (out.get("Huhi"),))
ck(out.get("huhi") == ["SUP", "Huhi", "huhi"], "huhi（小寫寫法）也標得到（拿到 %r）" % (out.get("huhi"),))
ck(out.get("Kyeahoo") == ["MID", "Kyeahoo", "kyeahoo"], "Kyeahoo 標成中路（拿到 %r）" % (out.get("Kyeahoo"),))
ck(out.get("POUT") == ["MID", "POUT", "Pout"] and out.get("Pout") == ["MID", "POUT", "Pout"], "POUT／Pout 都標成中路、第三格是 wiki 的寫法")

# ── 2. 結果不跟著批次怎麼切而變 ─────────────────────────────────────────────
small = run(["Huhi", "huhi", "Kyeahoo", "kyeahoo", "POUT", "Pout"])
ck(len(SENT) == 1, "對照：六個名字一批問完")
ck({k: out.get(k) for k in small} == small and len(small) == 6, "切兩批與一批問完，這六個名字的結果相同")

# ── 3. 真的同名多人：照舊（去重不可以把不同頁併掉）──────────────────────────
out = run(["HOYA", "Hoya"] + FILL_UP, {"HOYA": {"韓國"}, "Hoya": {"韓國"}})
ck("HOYA" not in out and "Hoya" not in out, "HOYA／Hoya 是兩個韓國人、兩頁 ⇒ 挑不出唯一、不標")
out = run(["Xiaobai", "xiaobai"] + FILL_LOW, {"Xiaobai": {"中國"}, "xiaobai": {"中國"}})
ck(sum(1 for part in SENT if "xiaobai" in part) == 2, "對照：Xiaobai／xiaobai 真的落在兩批")
ck("Xiaobai" not in out and "xiaobai" not in out, "Xiaobai 兩頁都是中國、又切在兩批（各回兩次）⇒ 去重後還是 2 頁、不標")
out = run(["Valiant"], {"Valiant": {"韓國"}})
ck(out.get("Valiant") == ["MID", "Valiant (Korean Player)", "Valiant"], "Valiant 用消息的賽區（韓國）挑到韓國那一位")
out = run(["Valiant"], {"Valiant": {"歐洲"}})
ck(out.get("Valiant") == ["TOP", "Valiant (Norwegian Player)", "Valiant"], "Valiant 用消息的賽區（歐洲）挑到挪威那一位")
out = run(["Valiant"])
ck(out.get("Valiant") == ["TOP", "Valiant (Norwegian Player)", "Valiant"], "Valiant 沒有賽區 ⇒ 只有一位現在有隊 ⇒ 挑他")
out = run(["Solo", "Nobody", "Ghost"])
ck(out == {"Solo": ["TOP", "Solo", "Solo"]}, "一般情況：有路線的標、沒路線／查不到的不標（拿到 %r）" % (out,))

# ── 4. uniq_pages 本身 ──────────────────────────────────────────────────────
U = getattr(M, "uniq_pages", None)
ck(callable(U), "fetch_transfers 有 uniq_pages()")
if callable(U):
    a, b, c = row("x", "P1", "Top", None, ""), row("X", "P1", "Top", None, ""), row("x", "P2", "Mid", None, "")
    got = U([a, c, b, dict(c)])
    ck(got == [a, c], "同頁只留第一次、順序不變、不同頁不併")
    ck(U([]) == [], "空的進空的出")
    nopg = [{"id": "q"}, {"id": "q"}]
    ck(U(nopg) == nopg, "沒有 pg 的列原樣留著（不拿 None 當同一頁）")
    src = [a, b]
    U(src)
    ck(src == [a, b], "不改傳進來的那個 list")

# ── 5. 批次 120 與「回滿 limit 就對半重問」（#4157）──────────────────────────
ck(getattr(M, "ROLE_IN_BATCH", None) == 120, "ROLE_IN_BATCH＝120（拿到 %r；要再調大先重做一次真實名單對照）" % (getattr(M, "ROLE_IN_BATCH", None),))
ck(getattr(M, "ROLE_IN_LIMIT", None) == 500, "ROLE_IN_LIMIT＝500（Cargo 匿名查詢的上限）")
many = ["Qa%03dx" % i for i in range(300)] + ["Huhi", "huhi", "Solo"]
out = run(many)
ck(len(SENT) == 3, "303 個名字 ⇒ 3 個查詢（每批最多 120；拿到 %d 個）" % len(SENT))
ck(max(len(p) for p in SENT) <= 120 and sum(len(p) for p in SENT) == 303, "每批不超過 120、名字不丟不重")
ck(out == {"Huhi": ["SUP", "Huhi", "huhi"], "huhi": ["SUP", "Huhi", "huhi"], "Solo": ["TOP", "Solo", "Solo"]}, "大批次的結果跟小批次一樣（拿到 %r）" % (out,))

# 會截斷的假 cargo：照真的 API，最多只回 limit 列（列的順序照表）
BIG = []
for i in range(119):
    for j in range(5):                                     # 119 個常見 ID、各 5 頁 ⇒ 595 列
        BIG.append(row("Ca%03dx" % i, "Ca%03dx (%d)" % (i, j), "Top", None, "Korea"))
BIG.append(row("Wzz", "Wzz", "Jungle", "Team W", "Korea"))   # 排在最後一列（第 596 列）⇒ 沒有保護就被截掉
CUT = []


def cut_cargo(params):
    names_ = [n.lower() for n in re.findall(r'"([^"]*)"', params["where"])]
    hit = [dict(r) for r in BIG if str(r["id"]).lower() in names_]
    lim = int(params["limit"])
    CUT.append((len(names_), len(hit), lim))
    return hit[:lim]


big_names = sorted(["Ca%03dx" % i for i in range(119)] + ["Wzz"])
out = M.player_roles(cut_cargo, [("‹x|%s›" % n, set()) for n in big_names], set())
ck(CUT and CUT[0] == (120, 596, 500), "對照：第一個查詢真的是 120 個名字、該回 596 列、上限 500（拿到 %r）" % (CUT[:1],))
ck(len(CUT) == 3 and [c[0] for c in CUT[1:]] == [60, 60], "回滿 500 ⇒ 對半拆成 60＋60 重問（查詢的名字數 %r）" % ([c[0] for c in CUT],))
ck(out.get("Wzz") == ["JNG", "Wzz", "Wzz"], "被截掉的那一列（Wzz）靠重問補回來、標成打野（拿到 %r）" % (out.get("Wzz"),))
ck(not any(k.startswith("Ca") for k in out), "同名 5 頁的常見 ID 照舊不標")
RQ = getattr(M, "roles_query", None)
ck(callable(RQ), "fetch_transfers 有 roles_query()")
if callable(RQ):
    del CUT[:]
    got = RQ(cut_cargo, ["Ca000x"], 2)
    ck(len(CUT) == 1 and len(got) == 2, "只剩一個名字還是回滿 ⇒ 不再拆（不會無限遞迴），照收")
    del CUT[:]
    got = RQ(cut_cargo, ["Ca000x", "Ca001x", "Wzz"], 500)
    ck(len(CUT) == 1 and len(got) == 11, "沒回滿 ⇒ 只問一次、列原樣回來")
    del CUT[:]
    got = RQ(cut_cargo, ["Ca000x", "Ca001x", "Wzz"], 10)
    ck(sorted(set(r["pg"] for r in got)) == sorted(set(r["pg"] for r in BIG if r["id"] in ("Ca000x", "Ca001x", "Wzz"))),
       "上限 10、該回 11 列 ⇒ 拆開後 11 頁都拿到（%d 個查詢）" % len(CUT))

print("fetch_transfers_roles_dedup_test：%d 條通過、%d 條失敗" % (OK, len(BAD)))
sys.exit(1 if BAD else 0)
