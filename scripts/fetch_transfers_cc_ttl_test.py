# -*- coding: utf-8 -*-
"""fetch_transfers.py 的 Leaguepedia 查詢快取（_cargo_cached）：哪些表算「會變的」（5 分鐘）、哪些算歷史（6 小時）。
2026-12-03 #4149：原本用子字串比 CC_LIVE，"Players" 連 ScoreboardPlayers／TournamentPlayers 一起中，
11 個歷史查詢每班都重查。這支測試鎖住「比對完整表名」。

沙盒：一開跑就把 M.CC_PATH 指到暫存夾、時鐘換成假的、B.cargo 換成假的（不連網）；
收尾斷言真正的 csv_cache/cargo_tr_cache.json 沒被動到。
用法：python scripts/fetch_transfers_cc_ttl_test.py"""
import hashlib
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("ft_under_test", os.path.join(HERE, "fetch_transfers.py"))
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


def md5(p):
    try:
        return hashlib.md5(io.open(p, "rb").read()).hexdigest()
    except Exception:
        return None


REAL_CC = M.CC_PATH
REAL_MD5 = md5(REAL_CC)
TMP = tempfile.mkdtemp(prefix="cc_ttl_test_")
M.CC_PATH = os.path.join(TMP, "csv_cache", "cargo_tr_cache.json")


class Clock(object):
    """假的 time 模組：只有 time() 是假的，其餘照舊。"""
    def __init__(self, real):
        self._real = real
        self.now = 1_800_000_000.0

    def time(self):
        return self.now

    def __getattr__(self, k):
        return getattr(self._real, k)


CLK = Clock(M.time)
M.time = CLK
os.environ.pop("TR_NOCACHE", None)

LIVE, HIST = True, False

# ── 一：表名解析與分類 ─────────────────────────────────────────────
# 前 17 條＝2026-12-03 真的快取檔裡出現過的每一種 tables 寫法
CASES = [
    ("Players", LIVE), ("RosterChanges", LIVE), ("Tenures", LIVE), ("Tenures=T,RosterChanges=RC", LIVE),
    ("PlayerRedirects=PR,Players=P", LIVE), ("NewsItems", LIVE), ("Contracts", LIVE), ("PlayerRedirects", LIVE),
    ("ScoreboardPlayers=SP", HIST),                 # 出賽——原本被 "Players" 子字串誤中
    ("TournamentPlayers=TP", HIST),                 # 賽事名單——同上
    ("TournamentPlayers=TP,Tournaments=T", HIST),   # 同上
    ("TournamentResults", HIST), ("TeamRenames", HIST), ("Tournaments=T,TournamentRosters=TR", HIST),
    ("Teams", HIST), ("Tournaments=T", HIST), ("MatchSchedule", HIST),
    # 寫法變化
    ("ScoreboardPlayers=SP, Players=P", LIVE),      # 逗號後有空白、真的有 Players
    ("TournamentPlayers=TP, Tournaments=T", HIST),  # 逗號後有空白、沒有會變的表
    (" Players ", LIVE), ("Players=P", LIVE), ("ScoreboardPlayers", HIST), ("ScoreboardGames=SG,ScoreboardPlayers=SP", HIST),
    ("Contracts=C,ScoreboardPlayers=SP", LIVE),     # 歷史表跟會變的表併查 ⇒ 會變
    # 認不得的格式 ⇒ 退回子字串（偏短）
    ("Players P", LIVE), ("Players P, Teams", LIVE), ("Teams T", HIST), ("", HIST), (None, HIST),
]
for tb, want in CASES:
    ck(M.cc_is_live(tb) is want, f"cc_is_live({tb!r}) 應為 {'會變' if want else '歷史'}，實得 {M.cc_is_live(tb)!r}")
ck(M.cc_tables("ScoreboardPlayers=SP, Tournaments=T") == {"ScoreboardPlayers", "Tournaments"}, "cc_tables 取等號左邊的表名並去空白")
ck(M.cc_tables("Players") == {"Players"}, "cc_tables 沒有別名也行")
ck(M.cc_tables("Players P") is None, "cc_tables 認不得的格式回 None")
ck(M.cc_tables("") is None and M.cc_tables(None) is None, "cc_tables 空的回 None")
ck(isinstance(M.cc_is_live("Players"), bool) and isinstance(M.cc_is_live("Teams"), bool), "cc_is_live 回 bool")
ck("Players" in M.CC_LIVE and "ScoreboardPlayers" not in M.CC_LIVE and "TournamentPlayers" not in M.CC_LIVE,
   "CC_LIVE 名單本身沒有被改（Players 在、ScoreboardPlayers／TournamentPlayers 不在）")


# ── 二：經過 _cargo_cached 的實際行為 ──────────────────────────────
class FakeB(object):
    def __init__(self):
        self.calls = []
        self.fail = False

    def cargo(self, params):
        self.calls.append(json.dumps(params, sort_keys=True, ensure_ascii=False))
        if self.fail:
            raise RuntimeError("fandom 429")
        return [{"tb": params.get("tables"), "n": len(self.calls)}]


def Q(tb, where="x=1"):
    return {"tables": tb, "fields": "a", "where": where}


def session(B=None):
    """一次執行：回 (B, 包好的 cargo, save)。"""
    B = B or FakeB()
    B.cargo = FakeB.cargo.__get__(B)   # 還原成沒包過的
    save = M._cargo_cached(B)
    return B, B.cargo, save


def run(tbs, B=None):
    """跑一班：每個 tables 問一次，回這班實際打出去的表名清單。"""
    B, cargo, save = session(B)
    n0 = len(B.calls)
    out = [cargo(Q(tb)) for tb in tbs]
    buf = io.StringIO(); old = sys.stdout; sys.stdout = buf
    try:
        save()
    finally:
        sys.stdout = old
    return [json.loads(c)["tables"] for c in B.calls[n0:]], out, buf.getvalue()


ALL = ["Players", "RosterChanges", "NewsItems", "Contracts", "Tenures=T,RosterChanges=RC", "PlayerRedirects=PR,Players=P",
       "ScoreboardPlayers=SP", "TournamentPlayers=TP", "TournamentPlayers=TP,Tournaments=T",
       "TournamentResults", "TeamRenames", "Teams", "MatchSchedule"]
LIVE_TBS = ALL[:6]
HIST_TBS = ALL[6:]

T0 = CLK.now
sent, _, txt = run(ALL)
ck(sent == ALL, "第一班（快取是空的）13 個全部實查")
ck("命中 0、實際查詢 13" in txt, f"第一班印『命中 0、實際查詢 13』，實得 {txt.strip()!r}")
ck(os.path.exists(M.CC_PATH), "快取寫進暫存夾")

CLK.now = T0 + 4 * 60          # 同一班複查（4 分鐘後）：全部命中
sent, _, txt = run(ALL)
ck(sent == [], f"4 分鐘後全部命中，實查 {sent}")
ck("命中 13、實際查詢 0" in txt, f"4 分鐘後印『命中 13、實際查詢 0』，實得 {txt.strip()!r}")

CLK.now = T0 + 10 * 60         # 10 分鐘後：會變的 6 個重查，歷史 7 個命中（含 ScoreboardPlayers／TournamentPlayers）
sent, _, txt = run(ALL)
ck(sent == LIVE_TBS, f"10 分鐘後只重查會變的 6 個，實查 {sent}")
ck("ScoreboardPlayers=SP" not in sent, "10 分鐘後 ScoreboardPlayers（出賽）不重查")
ck("TournamentPlayers=TP" not in sent and "TournamentPlayers=TP,Tournaments=T" not in sent, "10 分鐘後 TournamentPlayers（賽事名單）不重查")
ck("Players" in sent and "PlayerRedirects=PR,Players=P" in sent, "10 分鐘後 Players（選手資料）照樣重查")
ck("命中 7、實際查詢 6" in txt, f"10 分鐘後印『命中 7、實際查詢 6』，實得 {txt.strip()!r}")

CLK.now = T0 + 60 * 60 + 10 * 60   # 下一個整點班：一樣只重查會變的
sent, _, _ = run(ALL)
ck(sent == LIVE_TBS, f"70 分鐘後只重查會變的 6 個，實查 {sent}")

CLK.now = T0 + 5 * 3600 + 59 * 60  # 歷史的還差一分鐘到期
sent, _, _ = run(ALL)
ck(sent == LIVE_TBS, f"5 小時 59 分：歷史 7 個還在，實查 {sent}")

CLK.now = T0 + 6 * 3600 + 60       # 歷史的到期 ⇒ 歷史 7 個重查；會變的 6 個是 2 分鐘前（5 小時 59 分那班）才查的 ⇒ 命中
sent, _, _ = run(ALL)
ck(sent == HIST_TBS, f"6 小時又 1 分：歷史 7 個重查（會變的 2 分鐘前才查過），實查 {sent}")
CLK.now = T0 + 6 * 3600 + 10 * 60  # 再過 9 分鐘：會變的重查、歷史的剛查過
sent, _, _ = run(ALL)
ck(sent == LIVE_TBS, f"6 小時 10 分：只重查會變的 6 個，實查 {sent}")

# 會變的那邊的邊界：4 分 59 秒命中、5 分 1 秒重查
CLK.now += 10 * 3600
B = FakeB()
run(["Players", "ScoreboardPlayers=SP"], B)
t1 = CLK.now
CLK.now = t1 + 299
sent, _, _ = run(["Players", "ScoreboardPlayers=SP"], B)
ck(sent == [], f"4 分 59 秒：兩個都命中，實查 {sent}")
CLK.now = t1 + 301
sent, _, _ = run(["Players", "ScoreboardPlayers=SP"], B)
ck(sent == ["Players"], f"5 分 1 秒：只有 Players 重查，實查 {sent}")

# 同一張表、不同條件＝不同鍵
CLK.now += 10 * 3600
B, cargo, save = session()
cargo(Q("ScoreboardPlayers=SP", "a")); cargo(Q("ScoreboardPlayers=SP", "b")); cargo(Q("ScoreboardPlayers=SP", "a"))
ck(len(B.calls) == 2, f"同表不同 where 各查一次、同 where 第二次命中，實查 {len(B.calls)} 次")

# 命中回的是深拷貝（呼叫端會改回傳的列）
r1 = cargo(Q("ScoreboardPlayers=SP", "a")); r1[0]["tb"] = "被改了"
r2 = cargo(Q("ScoreboardPlayers=SP", "a"))
ck(r2[0]["tb"] == "ScoreboardPlayers=SP", "命中回深拷貝，改回傳值不會污染快取")

# 查詢失敗不存
CLK.now += 10 * 3600
B, cargo, save = session()
B.fail = True
try:
    cargo(Q("ScoreboardPlayers=SP", "boom")); raised = False
except RuntimeError:
    raised = True
B.fail = False
cargo(Q("ScoreboardPlayers=SP", "boom"))
ck(raised and len(B.calls) == 2, "查詢失敗照樣丟例外、而且不進快取（下一次照問）")

# TR_NOCACHE=1 ⇒ 整個略過
CLK.now += 10 * 3600
run(ALL)
os.environ["TR_NOCACHE"] = "1"
try:
    sent, _, _ = run(ALL)
finally:
    os.environ.pop("TR_NOCACHE", None)
ck(sent == ALL, f"TR_NOCACHE=1：13 個全部實查，實查 {len(sent)} 個")

# 快取檔壞掉 ⇒ 當成空的
CLK.now += 10 * 3600
io.open(M.CC_PATH, "w", encoding="utf-8").write("{壞掉")
sent, _, _ = run(ALL)
ck(sent == ALL, "快取檔壞掉 ⇒ 全部實查、不丟例外")

# ── 收尾：沒動到真的快取 ───────────────────────────────────────────
ck(os.path.normcase(os.path.abspath(M.CC_PATH)).startswith(os.path.normcase(os.path.abspath(TMP))), "測試全程 CC_PATH 在暫存夾")
ck(md5(REAL_CC) == REAL_MD5, "真正的 csv_cache/cargo_tr_cache.json 沒被動到")
shutil.rmtree(TMP, ignore_errors=True)

print(f"fetch_transfers_cc_ttl_test：{OK} 條通過、{len(BAD)} 條失敗")
sys.exit(1 if BAD else 0)
