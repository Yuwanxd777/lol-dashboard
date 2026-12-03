# -*- coding: utf-8 -*-
"""fetch_dpm_soloq_accounts 的「查無負快取＋輪替」沙盒測試（2026-12-03 #4148）。

不上網、不碰真的 csv_cache：pg 是假物件、time.sleep 被接管、快取一律寫進暫存資料夾，
而且開跑前把 M.MISS_CACHE 指到暫存路徑、收尾時斷言真的 csv_cache/dpm_pros_miss.json 沒被動到。
main() 不跑（讀 26MB 年度資料、寫帳號檔），改用同一組函式（query_names／fetch_pros_batch／miss_plan／miss_update）
模擬連續好幾班，另外用原始碼層斷言 main() 真的接上了這組函式。

用法：python scripts/fetch_dpm_miss_cache_test.py
"""
import os, sys, re, json, tempfile, shutil, urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fetch_dpm_soloq_accounts as M

FAILS = []
N_OK = 0
REAL_CACHE = M.MISS_CACHE


def _sig(p):
    try:
        st = os.stat(p)
        return (st.st_size, st.st_mtime_ns)
    except OSError:
        return None


REAL_SIG = _sig(REAL_CACHE)
TMP = tempfile.mkdtemp(prefix="dpm_miss_test_")
M.MISS_CACHE = os.path.join(TMP, "dpm_pros_miss.json")     # 從這裡開始，模組常數不再指著真實 repo


def check(cond, msg):
    global N_OK
    if cond:
        N_OK += 1
    else:
        FAILS.append(msg)
        print("  ✗", msg)


class FakePG:
    """假 page：table 是 {URL: {"st":…, "j":…}}，沒列的 URL 回 404。calls 記每次 evaluate 送出的 URL。"""
    def __init__(self, table=None, fail_many=False):
        self.table = table or {}
        self.fail_many = fail_many
        self.urls = []

    def evaluate(self, js, arg=None):
        if js == M.JS_MANY:
            if self.fail_many:
                raise RuntimeError("evaluate 炸了")
            self.urls += list(arg)
            return [dict(self.table.get(u, {"st": 404, "j": None})) for u in arg]
        if js == M.JS_ONE:
            self.urls.append(arg)
            r = self.table.get(arg)
            return (r or {}).get("j") if r and r.get("st") == 200 else None
        raise AssertionError("未知的 js")


def U(v):
    return "/v1/pros/" + urllib.parse.quote(v, safe="")


def players(name):
    return {"players": [{"puuid": "pu-" + name, "gameName": name, "tagLine": "T1", "team": "X"}]}


def run_query(pg, names):
    """跟 main() 那段一樣：重設 → 逐批 fetch_pros_batch。time.sleep 接管不真睡。"""
    real = M.time.sleep
    M.time.sleep = lambda s: None
    try:
        M._BS[0] = M.BATCH
        M._last_batch_t[0] = 0.0
        M._stat_reset(); M._CLEAN_MISS.clear()
        out = {}
        for chunk in M._iter_batches(names):
            out.update(M.fetch_pros_batch(pg, chunk))
        return out
    finally:
        M.time.sleep = real


def all_urls(names):
    return sorted(U(v) for n in names for v in M._VARIANTS(n))


# ── 1. 乾淨查無的判定（_CLEAN_MISS）─────────────────────────────────────────
print("1. 乾淨查無的判定")
pg = FakePG({U("Hitme"): {"st": 200, "j": players("Hitme")},            # 第一變體就中
             U("Late"): {"st": 200, "j": players("Late")},              # 第二變體才中（名單裡是小寫 late）
             U("LIMITED"): {"st": 429, "j": None},                      # 退路裡有一個變體被限流
             U("zero"): {"st": 0, "j": None}})                          # 第一變體 fetch 例外（st 0），其餘 404
res = run_query(pg, ["Hitme", "late", "nobody", "limited", "zero", "123"])
check(res["Hitme"] and res["late"], "有結果的名字要拿到 plist")
check(res["nobody"] == [] and res["limited"] == [] and res["123"] == [], "查無的名字回空清單")
check("nobody" in M._CLEAN_MISS, "五個變體都 404 ⇒ 乾淨查無")
check("123" in M._CLEAN_MISS, "只有一個變體的名字（123）第一變體 404 ⇒ 乾淨查無")
check("limited" not in M._CLEAN_MISS, "退路裡有 429 ⇒ 不算乾淨查無（限流不可以記成查無）")
check("zero" not in M._CLEAN_MISS, "第一變體 st 0 而且重問還是 st 0 ⇒ 不算乾淨查無")
check("Hitme" not in M._CLEAN_MISS and "late" not in M._CLEAN_MISS, "有結果的名字不在乾淨查無裡")
pg = FakePG({}, fail_many=True)
run_query(pg, ["nobody", "nobody2"])
check(not M._CLEAN_MISS, "evaluate 整批例外 ⇒ 一個都不算乾淨查無（得到 %r）" % sorted(M._CLEAN_MISS))
pg = FakePG({U("nobody"): {"st": 500, "j": None}})
run_query(pg, ["nobody", "other"])
check("nobody" not in M._CLEAN_MISS and "other" in M._CLEAN_MISS, "第一變體 500 的那位不算、同批乾淨的那位照算")
pg = FakePG({U("zero2"): {"st": 0, "j": None}})                          # 只有第一變體第一次 st 0：表裡固定回 0 ⇒ 重問仍 0
pg2 = FakePG({})
st0 = {"n": 0}
_orig = pg2.evaluate


def _flaky(js, arg=None):                                                 # 第一次整批裡 zero3 回 st 0，之後都 404
    r = _orig(js, arg)
    if js == M.JS_MANY and st0["n"] == 0:
        st0["n"] = 1
        return [{"st": 0, "j": None} if u == U("zero3") else x for u, x in zip(arg, r)]
    return r


pg2.evaluate = _flaky
run_query(pg2, ["zero3"])
check("zero3" in M._CLEAN_MISS, "第一變體一次 fetch 例外、退路把五個變體全部重問都 404 ⇒ 乾淨查無")
check(sorted(pg2.urls) == sorted([U("zero3")] + [U(v) for v in M._VARIANTS("zero3")]), "st 0 的名字退路要連第一變體一起重問")

# ── 2. 計畫（miss_plan）──────────────────────────────────────────────────────
print("2. 計畫")
NAMES = ["ghost%02d" % i for i in range(60)]
ripe = {n: {"streak": M.MISS_STREAK, "slot": 1, "since": "2026-12-01", "last": "2026-12-02"} for n in NAMES}
check(M.miss_plan({}, NAMES, 100) == (set(), []), "快取是空的 ⇒ 沒有人被跳過、沒有人輪到（全部照舊問）")
young = {n: {"streak": M.MISS_STREAK - 1, "slot": 1} for n in NAMES}
check(M.miss_plan(young, NAMES, 100) == (set(), []), "次數還沒到門檻 ⇒ 全部照舊問")
seen_due = {n: 0 for n in NAMES}
sizes = []
for s in range(1000, 1000 + M.MISS_ROT):
    skip, due = M.miss_plan(ripe, NAMES, s)
    check(skip | set(due) == set(NAMES) and not (skip & set(due)), "時段 %d：跳過＋輪到＝全部達門檻的名字、互不重疊" % s)
    sizes.append(len(due))
    for n in due:
        seen_due[n] += 1
check(all(v == 1 for v in seen_due.values()), "連續 MISS_ROT 個時段裡，每個名字剛好輪到一次")
check(max(sizes) <= 20 and sum(sizes) == 60, "輪到的人數有分散開（每班 %r），不是同一班全部回來" % sizes)
skip, due = M.miss_plan(ripe, NAMES, 1000, exempt={"ghost00", "ghost01"})
check("ghost00" not in skip and "ghost01" not in skip and "ghost00" not in due, "exempt（S17 名單）的名字永遠照舊問")
check(M.miss_plan({"x": "壞掉"}, ["x"], 1) == (set(), []), "快取裡的值不是字典 ⇒ 當作沒有")
check(M.miss_plan({"x": {"streak": "abc"}}, ["x"], 1) == (set(), []), "streak 不是數字 ⇒ 當作 0")

# ── 3. 更新（miss_update）────────────────────────────────────────────────────
print("3. 更新")
c1 = M.miss_update({}, ["a", "b", "c"], clean={"a", "b"}, hit={"c"}, skip=set(), slot=10, today="2026-12-03")
check(c1 == {"a": {"streak": 1, "slot": 10, "since": "2026-12-03", "last": "2026-12-03"},
             "b": {"streak": 1, "slot": 10, "since": "2026-12-03", "last": "2026-12-03"}}, "第一次乾淨查無記 1 次；命中的不記（得到 %r）" % c1)
c1b = M.miss_update(c1, ["a", "b", "c"], clean={"a", "b"}, hit=set(), skip=set(), slot=10, today="2026-12-03")
check(c1b["a"]["streak"] == 1, "同一個時段重跑不重複加次數")
c2 = M.miss_update(c1, ["a", "b", "c"], clean={"a"}, hit=set(), skip=set(), slot=11, today="2026-12-04")
check(c2["a"]["streak"] == 2 and c2["a"]["since"] == "2026-12-03" and c2["a"]["last"] == "2026-12-04", "下一個時段 +1、since 不變、last 更新")
check(c2["b"] == c1["b"], "問了但不乾淨（限流）⇒ 原樣留著，不加也不歸零")
check("c" not in c2, "沒有紀錄、這班也不乾淨的名字不進快取")
c3 = M.miss_update(c2, ["a", "b"], clean=set(), hit={"a"}, skip={"b"}, slot=12, today="2026-12-04")
check("a" not in c3, "dpm 開始有這個人 ⇒ 從快取拿掉")
check(c3.get("b") == c2["b"], "這班跳過沒問的 ⇒ 原樣留著")
c4 = M.miss_update(c2, ["b"], clean={"b"}, hit=set(), skip=set(), slot=12, today="2026-12-04")
check("a" not in c4, "不在探索名單裡的名字（有帳號了／不再出場）⇒ 清掉")
check(c2["a"]["streak"] == 2 and c1["a"]["streak"] == 1, "miss_update 不可以改到傳進來的舊快取")

# ── 4. 讀寫（path=None 才讀模組常數）───────────────────────────────────────
print("4. 讀寫")
check(M.load_miss_cache() == {}, "檔不在 ⇒ 空字典")
M.save_miss_cache(c2)
check(os.path.isfile(os.path.join(TMP, "dpm_pros_miss.json")), "save_miss_cache() 不帶路徑 ⇒ 寫到呼叫當下的 M.MISS_CACHE（暫存夾）")
check(M.load_miss_cache() == c2, "寫了再讀回來內容相同")
check(not os.path.exists(M.MISS_CACHE + ".tmp"), "寫完不留 .tmp")
p2 = os.path.join(TMP, "other.json")
M.save_miss_cache({"z": {"streak": 9}}, p2)
check(M.load_miss_cache(p2) == {"z": {"streak": 9}} and M.load_miss_cache() == c2, "帶路徑就只動那個路徑")
for bad in ("{壞掉", "[1,2]", '"字串"', ""):
    with open(p2, "w", encoding="utf-8") as f:
        f.write(bad)
    check(M.load_miss_cache(p2) == {}, "快取內容 %r ⇒ 空字典（全部照舊問）" % bad)
with open(p2, "w", encoding="utf-8") as f:
    f.write('{"好": {"streak": 3}, "壞": 5}')
check(M.load_miss_cache(p2) == {"好": {"streak": 3}}, "值不是字典的鍵丟掉、其餘照收")

# ── 5. 連續十二班模擬：請求量與「晚幾班抓到」────────────────────────────────
print("5. 連續十二班模擬")
ROSTER = [("Known%02d" % i, "T1") for i in range(30)] + [(n, "NTH") for n in NAMES]
KNOWN_TABLE = {U("Known%02d" % i): {"st": 200, "j": players("Known%02d" % i)} for i in range(30)}
os.remove(M.MISS_CACHE)
base_pg = FakePG(dict(KNOWN_TABLE))
run_query(base_pg, [pl for pl, _ in ROSTER])                              # 對照：完全不經過負快取的請求集合
BASE = sorted(base_pg.urls)
check(BASE == sorted([U("Known%02d" % i) for i in range(30)] + all_urls(NAMES)) and len(BASE) == 30 + 60 * 3,
      "對照組：30 位第一變體就中＋60 位各問完全部變體（ghostNN 有 3 個不同變體）＝ %d 個請求" % len(BASE))
per_shift, found_at = [], None
APPEAR = 5                                                                 # 第 5 班起 dpm 開始有 ghost07
for k in range(12):
    slot = 5000 + k
    table = dict(KNOWN_TABLE)
    if k >= APPEAR:
        table[U("Ghost07")] = {"st": 200, "j": players("Ghost07")}
    cache = M.load_miss_cache()
    skip, due = M.miss_plan(cache, NAMES, slot)
    pg = FakePG(table)
    names = M.query_names(ROSTER, skip)
    res = run_query(pg, names)
    per_shift.append(len(pg.urls))
    if k == 0:
        check(sorted(pg.urls) == BASE, "快取檔不在的第一班：請求集合跟不經過負快取的對照組逐一相同")
    if k < M.MISS_STREAK:
        check(not skip and len(pg.urls) == len(BASE), "第 %d 班（次數還沒到門檻）：一個都不跳過、請求數同對照組" % (k + 1))
    check(all(pl in names for pl, tm in ROSTER if tm == "T1"), "第 %d 班：有帳號的人（不在探索名單）全部照問" % (k + 1))
    check(not any(U(v) in pg.urls for n in skip for v in M._VARIANTS(n)), "第 %d 班：被跳過的名字一個請求都沒送" % (k + 1))
    hit = {n for n in NAMES if res.get(n)}
    if hit and found_at is None:
        found_at = k
    M.save_miss_cache(M.miss_update(cache, NAMES, set(M._CLEAN_MISS), hit, skip, slot, "2026-12-%02d" % (3 + k // 2)))
check(per_shift[:3] == [len(BASE)] * 3, "前三班請求數不變（%r）" % per_shift[:3])
check(all(x <= 30 + 60 * 3 // 3 for x in per_shift[3:]), "第四班起請求數掉到對照組的三分之一以下（%r，對照 %d）" % (per_shift[3:], len(BASE)))
check(sum(per_shift[3:9]) - 30 * 6 >= 59 * 3, "進輪替後的六班裡，每個查無名字都還是被完整問過一輪（%r）" % per_shift[3:9])
check(found_at is not None and APPEAR <= found_at < APPEAR + M.MISS_ROT, "dpm 第 %d 班開始有 ghost07 ⇒ 最慢 MISS_ROT 班內抓到（第 %r 班抓到）" % (APPEAR + 1, None if found_at is None else found_at + 1))
check("ghost07" not in M.load_miss_cache() and len(M.load_miss_cache()) == 59, "抓到之後從快取拿掉、其餘 59 位還在")
skip, _ = M.miss_plan(M.load_miss_cache(), NAMES, 5012)
check("ghost07" not in skip, "抓到之後不再被跳過")

# ── 6. main() 有沒有真的接上（原始碼層）─────────────────────────────────────
print("6. main() 接線")
SRC = open(os.path.join(HERE, "fetch_dpm_soloq_accounts.py"), encoding="utf-8").read()
MAIN = SRC[SRC.index("def main():"):]
check("_names_all = query_names(roster, _skip)" in MAIN, "main() 要用 query_names(roster, _skip) 組這班要問的名字")
check("_names_all = [pl for pl, _ in roster]" not in MAIN, "main() 不可以還留著舊的「整份名單都問」")
check(re.search(r"_skip, _due = miss_plan\(_miss_cache, _explore, _slot, exempt=\{pl for pl, _ in s17_new\}\)", MAIN) is not None, "計畫要把 S17 名單補查的人列為 exempt")
check("_explore = [pl for pl, _ in new_players]" in MAIN, "負快取只管探索名單（new_players）")
check(re.search(r"if apply:\s+save_miss_cache\(_mc_new\)", MAIN) is not None, "只有 --apply 才寫快取")
check(MAIN.count("save_miss_cache(") == 1, "main() 裡寫快取的地方只有一處")
check('"--no-miss-cache" not in sys.argv' in MAIN and "load_miss_cache() if _mc_on else {}" in MAIN, "--no-miss-cache ⇒ 不讀快取（全部照舊問）")
check("_stat_reset(); _CLEAN_MISS.clear()" in MAIN, "查詢前要清空 _CLEAN_MISS")
check(MAIN.index("_skip, _due = miss_plan(") < MAIN.index("_names_all = query_names(") < MAIN.index("miss_update(_miss_cache"), "順序：先排計畫 → 查 → 更新快取")
check(M.MISS_SLOT_SEC == 43200 and M.miss_slot(1796263200) != M.miss_slot(1796263200 + 12 * 3600), "10:00 與 22:00 兩班落在不同時段")
check(M.miss_slot(1796263200) == M.miss_slot(1796263200 + 3600), "同一班前後一小時內重跑是同一個時段")

# ── 收尾：真的快取沒被動到、模組層沒有路徑還指著真實 repo 的快取 ─────────────
check(_sig(REAL_CACHE) == REAL_SIG, "真的 csv_cache/dpm_pros_miss.json 被這支測試動到了")
check(os.path.dirname(M.MISS_CACHE) == TMP, "M.MISS_CACHE 沒有指在暫存夾")
shutil.rmtree(TMP, ignore_errors=True)
print("\n%d 條通過、%d 條失敗" % (N_OK, len(FAILS)))
sys.exit(1 if FAILS else 0)
