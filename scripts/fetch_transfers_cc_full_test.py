# -*- coding: utf-8 -*-
"""fetch_transfers.py 的 Cargo 查詢快取（_cargo_cached）結尾那行「回滿上限 K 個」。
2026-12-03 #4158：陣容表 build ④ 的 RosterChanges 查詢回滿 limit 5000、靜靜截掉 687 列，
當時是靠臨時腳本翻 csv_cache/cargo_tr_cache.json 才看到 ⇒ #4159 把「回傳列數＝limit 的查詢有幾個」變成每班固定印的數字，
K>0 時在那行上面逐一列出（表｜limit｜where 開頭）。

沙盒：M.CC_PATH 指到暫存夾、B.cargo 換成假的（不連網）；收尾斷言真正的快取檔 md5 沒變。
正控制：同一套情境餵給 OLDREV（改之前那版），必須印不出「回滿上限」——證明這支測得出差別。
用法：python scripts/fetch_transfers_cc_full_test.py"""
import hashlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile

OLDREV = "6180fbfa"   # #4159 改動之前的 HEAD（不要寫 HEAD：commit 之後就變成新版對新版）
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
TMP = tempfile.mkdtemp(prefix="cc_full_test_")


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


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


class FakeB(object):
    """假 Cargo：回 min(limit, total) 列；total 由 where 裡的 n=數字 決定（沒寫就 3 列）。"""
    def __init__(self):
        self.calls = 0

    def cargo(self, params):
        self.calls += 1
        w = str(params.get("where") or "")
        total = int(w.split("n=")[1].split()[0]) if "n=" in w else 3
        lim = params.get("limit")
        try:
            lim = int(lim)
        except (TypeError, ValueError):
            lim = None
        n = total if lim is None else min(total, lim)
        return [{"i": i} for i in range(n)]


def sandbox(M):
    real = M.CC_PATH
    M.CC_PATH = os.path.join(TMP, M.__name__, "cargo_tr_cache.json")
    os.environ.pop("TR_NOCACHE", None)
    return real


def run(M, queries):
    """跑一班：queries＝[(tables, where, limit)]；回 (印出來的字, 假 Cargo 實際被叫幾次)。"""
    B = FakeB()
    B.cargo = FakeB.cargo.__get__(B)
    save = M._cargo_cached(B)
    for tb, wh, lim in queries:
        p = {"tables": tb, "fields": "a", "where": wh}
        if lim is not None:
            p["limit"] = lim
        B.cargo(p)
    buf = io.StringIO(); old = sys.stdout; sys.stdout = buf
    try:
        save()
    finally:
        sys.stdout = old
    return buf.getvalue(), B.calls


M = load(os.path.join(HERE, "fetch_transfers.py"), "ft_new")
REAL_CC = sandbox(M)
REAL_MD5 = md5(REAL_CC)
ck(os.path.normcase(REAL_CC).startswith(os.path.normcase(REPO)), "改之前 CC_PATH 指在 repo 裡（確認接管的是對的常數）")

# 情境一：沒有任何查詢回滿 ⇒ K=0、不列明細
txt, _ = run(M, [("Teams", "n=10", "500"), ("Players", "n=499", "500"), ("NewsItems", "x=1", None)])
last = txt.strip().splitlines()[-1]
ck("命中 0、實際查詢 3、回滿上限 0 個" in last, f"沒回滿：最後一行應是『命中 0、實際查詢 3、回滿上限 0 個』，實得 {last!r}")
ck("回滿上限的查詢" not in txt, "沒回滿時不列明細")

# 情境二：一個剛好回滿、一個超過上限（被截）、一個差一列 ⇒ K=2
txt, _ = run(M, [("RosterChanges", "Team IN (a) n=5687", "5000"),
                 ("Players", "n=500", "500"),
                 ("Tenures", "n=4999", "5000")])
lines = txt.strip().splitlines()
ck("回滿上限 2 個" in lines[-1], f"兩個回滿：最後一行要有『回滿上限 2 個』，實得 {lines[-1]!r}")
ck(lines[-1].startswith("Cargo 快取："), "Cargo 快取那行仍是最後一行（transfers_hourly 取尾巴）")
det = [l for l in lines if "回滿上限的查詢" in l]
ck(len(det) == 2, f"明細列 2 行，實得 {len(det)}")
ck(any("RosterChanges｜limit 5000｜Team IN (a) n=5687" in l for l in det), "明細有 RosterChanges｜limit 5000｜where 開頭")
ck(any("Players｜limit 500" in l for l in det), "明細有 Players｜limit 500")
ck(not any("Tenures" in l for l in det), "差一列（4999／5000）不算回滿")

# 情境三：同一班同一個查詢問兩次（第二次命中快取）⇒ 只算 1 個；命中快取的回滿也要算
txt, calls = run(M, [("Contracts", "n=9000", "5000"), ("Contracts", "n=9000", "5000")])
ck(calls == 1, f"同一查詢問兩次只真的打 1 次網路（第二次走快取），實得 {calls}")
ck("命中 1、實際查詢 1、回滿上限 1 個" in txt, f"同一查詢兩次只算 1 個，實得 {txt.strip().splitlines()[-1]!r}")
txt, _ = run(M, [("Contracts", "n=9000", "5000")])   # 下一班 4 分鐘內：純命中
ck("命中 1、實際查詢 0、回滿上限 1 個" in txt, f"純命中快取的回滿也算，實得 {txt.strip().splitlines()[-1]!r}")

# 情境四：limit 寫法怪（空、非數字、0）不丟例外、不算
txt, _ = run(M, [("Teams", "n=3", ""), ("Teams", "n=4", "abc"), ("Teams", "n=0", "0"), ("Teams", "n=5", 7)])
ck("回滿上限 0 個" in txt, f"怪 limit 不算回滿，實得 {txt.strip().splitlines()[-1]!r}")
txt, _ = run(M, [("Teams", "n=9", 7)])
ck("回滿上限 1 個" in txt, "limit 是整數型別也認得（7 列／limit 7）")

# 情境五：where 很長 ⇒ 明細只留 70 字、多個空白壓成一個
txt, _ = run(M, [("Players", "ID IN (" + ",   ".join(f"'p{i}'" for i in range(80)) + ") n=600", "500")])
det = [l for l in txt.splitlines() if "回滿上限的查詢" in l]
ck(len(det) == 1 and len(det[0].split("｜", 2)[2]) <= 70 and "  " not in det[0].split("｜", 2)[2],
   f"長 where 截到 70 字且壓空白：{det!r}")

# 情境六：舊的三條斷言格式不變（fetch_transfers_cc_ttl_test 用子字串比）
ck("命中 0、實際查詢 3" in run(M, [("Teams", "a n=1", "5"), ("Teams", "b n=1", "5"), ("Teams", "c n=1", "5")])[0],
   "『命中 N、實際查詢 M』子字串仍在（舊測試與人眼都靠它）")

# ── 正控制：改之前那版 ───────────────────────────────────────────
try:
    old_src = subprocess.run(["git", "-C", REPO, "show", f"{OLDREV}:scripts/fetch_transfers.py"],
                             capture_output=True, check=True).stdout
    p = os.path.join(TMP, "fetch_transfers_old.py")
    io.open(p, "wb").write(old_src)
    sys.path.insert(0, HERE)
    O = load(p, "ft_old")
    sandbox(O)
    txt, _ = run(O, [("RosterChanges", "n=5687", "5000"), ("Players", "n=500", "500")])
    ck("回滿上限" not in txt, f"正控制：舊版印不出回滿上限（實得 {txt.strip()!r}）")
    ck("命中 0、實際查詢 2" in txt, "正控制：舊版的基本那行照常（確認真的跑到舊版）")
    ck("def note_full" not in old_src.decode("utf-8"), f"正控制：{OLDREV} 裡沒有 note_full（釘對了版本）")
except subprocess.CalledProcessError as e:
    ck(False, f"正控制拉不出 {OLDREV}：{e}")

# ── 收尾 ───────────────────────────────────────────────────────────
ck(os.path.normcase(os.path.abspath(M.CC_PATH)).startswith(os.path.normcase(os.path.abspath(TMP))), "全程 CC_PATH 在暫存夾")
ck(md5(REAL_CC) == REAL_MD5, "真正的 csv_cache/cargo_tr_cache.json 沒被動到")
shutil.rmtree(TMP, ignore_errors=True)

print(f"fetch_transfers_cc_full_test：{OK} 條通過、{len(BAD)} 條失敗")
sys.exit(1 if BAD else 0)
