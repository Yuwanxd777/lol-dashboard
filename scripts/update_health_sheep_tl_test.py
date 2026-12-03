# -*- coding: utf-8 -*-
"""健檢「Sheep 直抓」那行改看「內嵌時間軸本身」的回歸測試（2026-12-03 主對話迴圈 #4145）。

背景（#4143）：X 的免登入內嵌時間軸從 11-19 起凍結，11-20 以後累積檔（transfers_sheep_src.json）裡的推文
是對話端人工補的。#3541 的哨兵拿「累積檔最新一則」當直抓的最新時間 ⇒ 被補資料騙成「26 小時前還有新的、
未達提醒門檻」。現在 fetch_sheep() 每次問到（200）會把時間軸本身的則數／最新一則 ID 記到
csv_cache/sheep_timeline.json，健檢有那份紀錄就拿它當 A。

兩段：
  F＝fetch_transfers.fetch_sheep() 寫紀錄（素材：#4143 探針存下來的真實時間軸頁面 autopilot/m4143/sheep_timeline.html，
     另加幾份照同一個形狀合成的頁面）。全假：_sheep_get 換成回固定位元組（不連外）、SHEEP_TL 指到暫存資料夾。
  H＝update_health 讀紀錄、判那一行（來源檔全放暫存資料夾、走 path 參數）。
沙盒紀律：接管前先 assert 模組層的路徑常數原本指著「那個模組自己的 ROOT」；結束時核對正本
（csv_cache/sheep_timeline.json／累積檔／transfers.js／健檢基準）存在與否、大小、mtime 都沒變；
放「只有沙盒才有」的證據（2031 年的推文）。每一組都有會翻面的正控制。
被測檔不是正本時（沙盒副本／舊版對照／突變）跳過「真的跑 main()」那一條。

用法：python scripts/update_health_sheep_tl_test.py [update_health.py 路徑] [fetch_transfers.py 路徑]
      （都不給＝測 scripts/ 底下的正本；exit 0＝全過）
"""
import calendar
import gc
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
P_UH = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(HERE, "update_health.py")
P_FT = os.path.abspath(sys.argv[2]) if len(sys.argv) > 2 else os.path.join(HERE, "fetch_transfers.py")
IS_REAL = os.path.normcase(P_UH) == os.path.normcase(os.path.join(HERE, "update_health.py"))

OK = [0]
NG = []


def eq(got, want, label):
    if got == want:
        OK[0] += 1
    else:
        NG.append("%s：得到 %r，應為 %r" % (label, got, want))


def section(label, fn):
    """一段炸了（舊版沒有那個函式…）只記一條失敗，後面照跑、最後一定印得出結果行。"""
    try:
        fn()
    except Exception as e:      # 只留訊息，不留例外物件（Windows 上 traceback 會握住沒關的檔 ⇒ 暫存資料夾刪不掉）
        NG.append("%s：整段中斷 %s %s" % (label, type(e).__name__, str(e)[:160]))


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


REAL_FILES = [os.path.join(REPO, "csv_cache", "sheep_timeline.json"), os.path.join(REPO, "transfers_sheep_src.json"),
              os.path.join(REPO, "transfers.js"), os.path.join(REPO, "autopilot", "UPDATE_BASELINE.json")]


def stat_all():
    return [(os.path.getsize(p), os.path.getmtime(p)) if os.path.exists(p) else None for p in REAL_FILES]


ST0 = stat_all()
TW_EPOCH_MS = 1288834974657
H = 3600.0


def sf(epoch):
    """時間 → 那一刻的推文 ID（snowflake，序號位元補 0）。"""
    return str((int(round(epoch * 1000)) - TW_EPOCH_MS) << 22)


def fmt(t):
    return time.strftime("%m-%d %H:%M", time.localtime(t))


T_REAL = "2123119301636825115"      # 真實：凍結的時間軸裡最新的一則（2026-11-19 02:21 台北，#4143 探針）
T_UTC = calendar.timegm((2026, 11, 18, 18, 21, 0))
NOW = calendar.timegm((2026, 12, 3, 1, 0, 0))       # 2026-12-03 09:00 台北（寫這支的時候）
FAR = calendar.timegm((2031, 1, 2, 3, 4, 0))        # 只有沙盒才有的證據

tmp = tempfile.mkdtemp(prefix="uh_sheep_tl_")
P_TL = os.path.join(tmp, "sheep_timeline.json")
P_SRC = os.path.join(tmp, "transfers_sheep_src.json")
P_JS = os.path.join(tmp, "transfers.js")


# ════════ F：fetch_transfers.fetch_sheep() 寫紀錄 ════════
def page(tweets, extra_entries=()):
    """照真實頁面的形狀合成：<script id="__NEXT_DATA__"> 裡 props.pageProps.timeline.entries[].content.tweet"""
    ents = [{"type": "tweet", "content": {"tweet": {"id_str": i, "created_at": c, "full_text": x, "entities": {"urls": []}}}}
            for i, c, x in tweets] + list(extra_entries)
    return ('<html><script id="__NEXT_DATA__" type="application/json">'
            + json.dumps({"props": {"pageProps": {"timeline": {"entries": ents}}}}) + "</script></html>").encode("utf-8")


def cdate(epoch):
    return time.strftime("%a %b %d %H:%M:%S +0000 %Y", time.gmtime(epoch))


def read_tl():
    with io.open(P_TL, encoding="utf-8") as fh:
        return json.load(fh)


def part_f():
    ft = load(P_FT, "ft_under_test")
    root = os.path.dirname(os.path.dirname(P_FT))
    eq(getattr(ft, "SHEEP_TL", None), os.path.join(root, "csv_cache", "sheep_timeline.json"),
       "F1 SHEEP_TL 預設在那個模組自己的 csv_cache/")
    ft.SHEEP_TL = P_TL
    served = {}
    ft._sheep_get = lambda req, sleep=None: served["b"]
    eq(ft.SHEEP_TL.startswith(tmp), True, "F1 接管後 SHEEP_TL 在暫存資料夾")

    # F2 真實頁面：101 則、最新一則 11-19 02:21
    real = os.path.join(REPO, "autopilot", "m4143", "sheep_timeline.html")
    if os.path.exists(real):
        with open(real, "rb") as fh:
            served["b"] = fh.read()
        t0 = time.time()
        out = ft.fetch_sheep("2026-11-01")
        o = read_tl()
        eq((o.get("n"), o.get("newest_id")), (101, T_REAL), "F2 真實頁面：101 則、最新一則的 ID")
        eq(t0 - 2 <= o.get("at", 0) <= time.time() + 2, True, "F2 at＝問到的那一刻")
        eq(sorted(o), ["at", "n", "newest_id"], "F2 紀錄只有三個鍵")
        eq([x["id"] for x in out], [T_REAL], "F2 回傳值照舊（11-01 之後過得了轉會字眼的只有那一則）")
        eq(os.path.exists(P_TL + ".tmp"), False, "F2 沒有留下 .tmp")
    else:
        NG.append("F2 找不到真實頁面素材 autopilot/m4143/sheep_timeline.html")

    # F3 合成頁面：順序打亂、夾一筆沒有 tweet 的游標列；只有沙盒才有的 2031 年推文是最新一則
    tw = [(sf(FAR - 50 * H), cdate(FAR - 50 * H), "[SOURCES] A is set to join B"),
          (sf(FAR), cdate(FAR), "just a meme, nothing else"),
          (sf(FAR - 900 * H), cdate(FAR - 900 * H), "[OFFICIAL] C parts ways with D")]
    served["b"] = page(tw, extra_entries=[{"type": "cursor", "content": {"value": "x"}}, {"type": "tweet", "content": {}}])
    out = ft.fetch_sheep("2030-12-01")
    o = read_tl()
    eq((o.get("n"), o.get("newest_id")), (3, sf(FAR)), "F3 最新一則取 ID 最大的（不看順序、不看有沒有轉會字眼）；沒有 tweet 的列不算")
    eq([x["id"] for x in out], [sf(FAR - 50 * H)], "F3 回傳值照舊只有過濾後那一則")

    # F4 這次問不到（429 拋錯）⇒ 例外照舊往外丟、上一份紀錄原封不動
    with open(P_TL, "rb") as fh:
        before = fh.read()

    def boom(req, sleep=None):
        raise RuntimeError("HTTP Error 429")
    ft._sheep_get = boom
    try:
        ft.fetch_sheep("2030-12-01")
        raised = False
    except RuntimeError:
        raised = True
    with open(P_TL, "rb") as fh:
        after = fh.read()
    eq((raised, after == before), (True, True), "F4 問不到：例外照舊、紀錄不動")
    ft._sheep_get = lambda req, sleep=None: served["b"]

    # F5 紀錄寫不進去（資料夾不存在）⇒ 抓取照常、回傳值一樣、不留檔
    ft.SHEEP_TL = os.path.join(tmp, "no_such_dir", "sheep_timeline.json")
    out2 = ft.fetch_sheep("2030-12-01")
    eq(([x["id"] for x in out2], os.path.exists(os.path.dirname(ft.SHEEP_TL))), ([sf(FAR - 50 * H)], False),
       "F5 寫不進去不影響抓取")
    ft.SHEEP_TL = P_TL

    # F6 時間軸給了 200 但一則都沒有 ⇒ n=0、newest_id 空字串（健檢那邊讀成「沒有可用的紀錄」）
    served["b"] = page([])
    eq(ft.fetch_sheep("2030-12-01"), [], "F6 空時間軸：回傳空清單")
    o = read_tl()
    eq((o.get("n"), o.get("newest_id")), (0, ""), "F6 空時間軸：n=0")


# ════════ H：update_health 讀紀錄、判那一行 ════════
def put_tl(newest_id, at, n=101, raw=None):
    with io.open(P_TL, "w", encoding="utf-8") as fh:
        fh.write(raw if raw is not None else json.dumps({"at": int(at), "n": n, "newest_id": newest_id}))


def put_src(ids, raw=None):
    acc = [{"id": i, "d": "x", "en": "[SOURCES] …", "url": "https://x.com/Sheep_Esports/status/%s" % i} for i in ids]
    with io.open(P_SRC, "w", encoding="utf-8") as fh:
        fh.write(raw if raw is not None else json.dumps(acc, ensure_ascii=False, indent=1))


def put_js(relay_ids):
    extra = [{"id": "M.1795237153.A.60B-%d" % k, "d": "2026-12-02 12:59", "zh": "…", "src": "Sheep Esports",
              "url": "https://x.com/Sheep_Esports/status/%s" % i} for k, i in enumerate(relay_ids)]
    extra.append({"id": "o1", "d": "2026-12-02 10:00", "src": "官方", "url": "https://x.com/Brionesports/status/" + sf(NOW - 5 * H)})
    with io.open(P_JS, "w", encoding="utf-8") as fh:
        fh.write("window.TRANSFERS=" + json.dumps({"at": "x", "from": "2026-11-01", "wiki": [], "sheep": [], "extra": extra},
                                                   ensure_ascii=False, separators=(",", ":")) + ";")


def part_h():
    uh = load(P_UH, "uh_under_test")
    root = os.path.dirname(os.path.dirname(P_UH))
    eq(getattr(uh, "SHEEP_TL", None), os.path.join(root, "csv_cache", "sheep_timeline.json"), "H1 SHEEP_TL 預設在 csv_cache/")
    T = uh.snowflake_ts(T_REAL)
    eq(0 <= T - T_UTC < 60, True, "H1 真實 ID 解出來＝11-19 02:21 那一分鐘")

    def run(now=NOW, with_tl=True, **kw):
        tl = uh.sheep_timeline_state(P_TL) if with_tl else None
        return uh.sheep_problems(uh.sheep_direct_latest(P_SRC), uh.sheep_relay_tweets(P_JS), now,
                                 timeline=tl, direct=uh.sheep_direct_tweets(P_SRC), **kw)

    def warned(r):
        return (r[0].startswith("⚠ 提醒：Sheep 直抓來源過時"), r[1])

    # H2 讀紀錄
    put_tl(T_REAL, NOW - 1.5 * H)
    st = uh.sheep_timeline_state(P_TL)
    eq(st, {"at": float(int(NOW - 1.5 * H)), "n": 101, "newest": T}, "H2 讀得到紀錄")
    eq(uh.sheep_timeline_state(os.path.join(tmp, "nope.json")), None, "H2 檔案不在 ⇒ None")
    put_tl("", 0, raw="{壞掉")
    eq(uh.sheep_timeline_state(P_TL), None, "H2 JSON 壞掉 ⇒ None")
    put_tl("", NOW, n=0)
    eq(uh.sheep_timeline_state(P_TL), None, "H2 空時間軸（newest_id 空字串）⇒ None")
    put_tl("12345", NOW)
    eq(uh.sheep_timeline_state(P_TL), None, "H2 不是推文 ID ⇒ None")
    put_tl(T_REAL, 0)
    eq(uh.sheep_timeline_state(P_TL), None, "H2 at 是 0 ⇒ None")

    # H3 讀累積檔的每一則
    old = [sf(T - 400 * H), sf(T - 30 * H)]
    manual = [sf(T + 20 * H + k * 3 * H) for k in range(110)]       # 人工補的 110 則，最新一則＝NOW 前約 3.6 小時
    manual = [i for i in manual if uh.snowflake_ts(i) < NOW - 26 * H][:80] + [sf(NOW - 26.3 * H)]
    put_src(old + [T_REAL] + manual + ["M.123.A.456", ""])
    d = uh.sheep_direct_tweets(P_SRC)
    eq((len(d), max(d.values()) == uh.sheep_direct_latest(P_SRC)), (len(old) + 1 + len(manual), True), "H3 累積檔每一則（不是推文 ID 的跳過）")
    eq(uh.sheep_direct_tweets(os.path.join(tmp, "nope.json")), None, "H3 檔案不在 ⇒ None")
    put_src([], raw='{"not":"a list"}')
    eq(uh.sheep_direct_tweets(P_SRC), None, "H3 不是清單 ⇒ None")

    # H4 現況（正例）：時間軸停在 11-19，累積檔被人工補到 26 小時前，PTT 轉貼另有 2 則更新的
    relay = [sf(NOW - 24 * H), sf(NOW - 23 * H)]
    put_src(old + [T_REAL] + manual)
    put_js(relay)
    put_tl(T_REAL, NOW - 1.5 * H)
    r_old = run(with_tl=False)
    eq((warned(r_old)[0], "未達提醒門檻" in r_old[0]), (False, True), "H4 舊判法（沒有時間軸紀錄）被補資料騙到：不提醒（對照）")
    r = run()
    eq(warned(r), (True, []), "H4 有時間軸紀錄：提醒、不進結論")
    days = (NOW - T) / 86400.0
    eq(("內嵌時間軸本身最新一則 " + fmt(T)) in r[0], True, "H4 印的是時間軸本身最新一則")
    eq(("已凍結 %.1f 天" % days) in r[0], True, "H4 印凍結幾天")
    eq(("比它新的 Sheep_Esports 推文有 %d 則（累積檔 %d 則" % (len(manual) + 2, len(manual))) in r[0], True, "H4 累積檔裡比它新的算人工補的")
    eq(("經 PTT 轉貼 2 則；最新 " + fmt(NOW - 23 * H)) in r[0], True, "H4 轉貼則數與最新時間")
    eq(("上次問到 %s、共 101 則" % fmt(NOW - 1.5 * H)) in r[0] and "沒再問到" not in r[0], True, "H4 上次問到的時間（1.5 小時前，不註記）")
    eq(r[0].count("Sheep 直抓"), 1, "H4 一行裡只有一次「Sheep 直抓」")

    # H5 時間軸活著（反例）：最新一則 2 小時前、沒有比它新的
    live = sf(NOW - 2 * H)
    put_src(old + [T_REAL] + manual + [live])
    put_js([sf(NOW - 24 * H)])
    put_tl(live, NOW - 0.5 * H, n=98)
    r = run()
    eq((r[0].startswith("Sheep 直抓：✓ 內嵌時間軸本身最新一則 " + fmt(NOW - 2 * H)), r[1]), (True, []), "H5 時間軸活著 ⇒ ✓")
    eq("2.0 小時前" in r[0] and "共 98 則" in r[0] and "都沒有比它新的" in r[0], True, "H5 ✓ 那一行的數字")

    # H6 三個門檻（跟 #3541 同一組數字）：停多久／差多久／幾則
    a = NOW - 100 * H
    put_tl(sf(a), NOW - 1 * H)
    put_src([sf(a), sf(a + 30 * H)])
    put_js([sf(a + 40 * H)])
    eq(warned(run(now=a + 47 * H))[0], False, "H6 停 47h 不提醒")
    eq(warned(run(now=a + 49 * H)), (True, []), "H6 停 49h 提醒（正控制）")
    put_src([sf(a), sf(a + 10 * H)])
    put_js([sf(a + 20 * H)])
    r = run()
    eq((warned(r)[0], "未達提醒門檻" in r[0], "累積檔 1／PTT 轉貼 1" in r[0]), (False, True, True), "H6 最新的只差 20h 不提醒")
    put_js([sf(a + 25 * H)])
    eq(warned(run()), (True, []), "H6 差 25h 提醒（正控制）")
    one = sf(a + 30 * H)
    put_src([sf(a), one])
    put_js([one])
    r = run()
    eq((warned(r)[0], "推文有 1 則" in r[0]), (False, True), "H6 同一則同時在累積檔與轉貼＝1 則，不提醒")
    eq(warned(run(min_newer=1)), (True, []), "H6 門檻降到 1 就提醒（門檻真的有在用）")
    put_js([sf(a + 31 * H)])
    eq(warned(run()), (True, []), "H6 兩則不同的 ⇒ 提醒（正控制）")
    put_src([sf(a)])
    put_js([sf(a - 5 * H), sf(a - 9 * H)])
    r = run()
    eq(r[0].startswith("Sheep 直抓：✓"), True, "H6 比時間軸舊的不算")

    # H7 紀錄本身太久沒更新（一直 429）⇒ 註明
    put_tl(sf(a), NOW - 30 * H)
    put_js([sf(a + 31 * H), sf(a + 40 * H)])
    r = run()
    eq((warned(r)[0], "那已是 30 小時前、之後沒再問到" in r[0]), (True, True), "H7 30 小時沒問到 ⇒ 註明")
    put_tl(sf(a), NOW - 23 * H)
    eq("沒再問到" in run()[0], False, "H7 23 小時前問到的不註記")

    # H8 只有沙盒才有的證據：2031 年的時間軸與推文
    put_tl(sf(FAR), FAR + 1 * H)
    put_src([sf(FAR), sf(FAR + 60 * H)])
    put_js([sf(FAR + 70 * H)])
    r = run(now=FAR + 80 * H)
    eq((warned(r)[0], fmt(FAR) in r[0], fmt(FAR + 70 * H) in r[0]), (True, True, True), "H8 讀到的是沙盒（2031 年）")

    # H9 讀不到的兩種照舊優先；direct 沒給＝只看轉貼
    put_tl(sf(a), NOW - 1 * H)
    put_js([sf(a + 31 * H), sf(a + 40 * H)])
    put_src([sf(a)])
    r = uh.sheep_problems(uh.sheep_direct_latest(P_SRC), uh.sheep_relay_tweets(P_JS), NOW,
                          timeline=uh.sheep_timeline_state(P_TL), direct=None)
    eq((warned(r)[0], "累積檔 0 則" in r[0]), (True, True), "H9 direct=None ⇒ 只看轉貼")
    os.remove(P_SRC)
    r = run()
    eq(("讀不到 transfers_sheep_src.json" in r[0], r[1]), (True, []), "H9 累積檔不見 ⇒ 照舊印讀不到")
    put_src([sf(a)])
    with io.open(P_JS, "w", encoding="utf-8") as fh:
        fh.write("window.TRANSFERS={壞掉")
    eq("讀不到 transfers.js 的 extra" in run()[0], True, "H9 transfers.js 壞掉 ⇒ 照舊印讀不到")

    # H10 沒有紀錄時 sheep_problems 的輸出跟不帶新參數一模一樣（舊行為一個字都沒變）
    put_src(old + [T_REAL] + manual)
    put_js(relay)
    base = uh.sheep_problems(uh.sheep_direct_latest(P_SRC), uh.sheep_relay_tweets(P_JS), NOW)
    eq(run(with_tl=False), base, "H10 timeline=None ⇒ 跟舊呼叫法逐字相同")
    eq(base[0].startswith("Sheep 直抓：最新一則 "), True, "H10 舊那一行的開頭沒變")

    # H11 正本：main() 真的有印這一行、只印一行、提醒不進結論；有沒有紀錄都要說清楚
    if IS_REAL:
        p = subprocess.run([sys.executable, P_UH, "--no-save", "--no-live", "--no-lag", "--no-soloqfresh"],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        out = p.stdout.decode("utf-8", "replace")
        lines = [x for x in out.splitlines() if "Sheep 直抓" in x]
        eq(len(lines), 1, "H11 main() 印一行 Sheep 直抓")
        concl = [x for x in out.splitlines() if x.startswith("結論：")]
        eq(len(concl) == 1 and "Sheep" not in concl[0], True, "H11 提醒不進結論")
        has = uh.sheep_timeline_state() is not None
        if lines:
            eq(("內嵌時間軸本身" in lines[0], "還沒有時間軸本身的紀錄" in lines[0]), (has, not has),
               "H11 正本%s紀錄 ⇒ 那一行%s" % ("有" if has else "沒有", "看時間軸本身" if has else "註明看的是累積檔"))
            print("   正本現況：" + lines[0].strip())
    else:
        print("   （被測檔不是正本 scripts/update_health.py，H11 略過）")


try:
    section("F", part_f)
    section("H", part_h)
finally:
    gc.collect()
    shutil.rmtree(tmp, ignore_errors=True)

eq(os.path.exists(tmp), False, "Z 暫存資料夾收乾淨")
eq(stat_all(), ST0, "Z 正本四個檔（時間軸紀錄／累積檔／transfers.js／健檢基準）存在與否、大小、mtime 都沒變")

print("結果：update_health Sheep 時間軸本身：%d 過、%d 失敗（update_health＝%s｜fetch_transfers＝%s）" % (OK[0], len(NG), P_UH, P_FT))
for x in NG:
    print("  ✗ " + x)
sys.exit(1 if NG else 0)
