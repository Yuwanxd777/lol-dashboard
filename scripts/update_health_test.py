# -*- coding: utf-8 -*-
"""update_health.py 的回歸測試（2026-09-07 精進迴圈 #44）。

守著兩件事：
  ① `data_counts()` 要涵蓋**全部年份**——舊版 `[-3:]` 讓 2013~2023 共 11 年的縮水永遠測不到。
  ② 基準是「已知良好的高水位」——舊版無條件把本次數字存成基準，於是**縮水隔天就被吃掉**：
     第一輪報一次，存檔後基準跟著變小，之後每輪都看起來正常，問題還在卻再也不會被提醒。

每一組都配「正控制」（把條件改掉，斷言真的會翻面），否則綠燈沒有意義。
用法：python scripts\\update_health_test.py    （exit 0＝全過）
"""
import contextlib
import glob
import io
import json
import os
import re
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import update_health as uh          # noqa: E402

# ⚠ 這裡**不要**自己再包一層 stdout：update_health 匯入時已經做過
#   `sys.stdout = TextIOWrapper(sys.stdout.buffer, "utf-8")`；再包一次會讓前一層失去參照被回收，
#   TextIOWrapper 的解構順手把底層 buffer 關掉 ⇒ 之後每個 print 都 ValueError: I/O operation on closed file。

OK = [0]
NG = []


def eq(got, want, label):
    if got == want:
        OK[0] += 1
    else:
        NG.append("%s：得到 %r，應為 %r" % (label, got, want))


def state_of(rows, key):
    return {k: st for k, _, _, st in rows}.get(key)


# ── ⓪ 整份測試封網＋接管唯一的對外出口（2026-09-17 #164）──────────────────────
# #144 把逐聯賽落後接進 main() 之後，⑫⑮ 那幾次 uh.main() 都沒帶 --no-lag、也沒人接管 wiki_rows
# ⇒ 每跑一次這份測試就真的去打四次 Leaguepedia（每次含 sleep 2 秒）；_r48／_r49 每個突變都整份重跑
# ⇒ 單跑從 ~110s 拖到 ~210s、超過 suite 的 150s 逾時（#163 整批跑才發現，py-spy 停在 wiki_rows）。
# 兩層：①uh.wiki_rows 換成假出口（丟例外 ⇒ lag_problems 走 skip，main 照樣出結論）
#       ②六個網路出口全封死當保險絲。**被擋下的呼叫會被 wiki_days 的 except 吞掉、測試照樣綠**
#         ⇒ 光封網看不出漏接，所以每一次被擋都記進 NET_HITS，檔尾 assert 它是空的。
class BlockedNetwork(RuntimeError):
    pass


NET_HITS = []


def _blow(*a, **k):
    NET_HITS.append(repr(a)[:80])
    raise BlockedNetwork("測試沙箱禁止連外（有人漏接了一個網路出口）")


def block_network():
    """回傳 restore()。socket 層是保險絲：就算被測模組換用別的 http 函式庫也會在這裡炸。"""
    import socket
    import http.client
    import urllib.request
    saved = [(socket, "socket", socket.socket),
             (socket, "create_connection", socket.create_connection),
             (http.client, "HTTPSConnection", http.client.HTTPSConnection),
             (http.client, "HTTPConnection", http.client.HTTPConnection),
             (urllib.request, "urlopen", urllib.request.urlopen),
             (urllib.request, "build_opener", urllib.request.build_opener)]
    for mod, name, _ in saved:
        setattr(mod, name, _blow)

    def restore():
        for mod, name, orig in saved:
            setattr(mod, name, orig)
    return restore


WIKI_CALLS = []


def _wiki_takeover(since, timeout=90):
    WIKI_CALLS.append(since)
    raise IOError("測試接管：不連 Leaguepedia")


_restore_net_all = block_network()
_real_wiki_rows = uh.wiki_rows
uh.wiki_rows = _wiki_takeover
# #2450：班次留底是 #2438／#81b5afa1 起的證據來源，模組層常數在 import 時就綁死真實 repo，只換 uh.ROOT 接管不到
# ⇒ 真實環境連 2 班 dpm 熔斷時，「種齊的假 repo 應該乾淨」那 8 條全紅（被測程式沒壞）。整支共用一個空沙盒目錄。
_SHIFT_BOX = tempfile.mkdtemp(prefix="uh_shiftbox_")
uh.SHIFT_LOG_DIR = _SHIFT_BOX
# 正控制：封鎖器真的會擋、而且真的會記帳（否則檔尾「NET_HITS 是空的」可能只是記帳壞了）
try:
    import urllib.request as _ur0
    _ur0.urlopen("https://lol.fandom.com/")
    NG.append("⓪封鎖器沒作用：urlopen 居然通了")
except BlockedNetwork:
    eq(len(NET_HITS), 1, "⓪正控制：被擋下的呼叫有記進 NET_HITS")
del NET_HITS[:]
# 正控制：真出口 wiki_rows 在封網下一定會撞到封鎖器（證明「不接管就會被記帳」，不是它根本不連網）
try:
    _real_wiki_rows("2026-09-01", timeout=1)
    NG.append("⓪真的 wiki_rows 在封網下居然回傳了")
except BlockedNetwork:
    eq(len(NET_HITS) >= 1, True, "⓪正控制：真出口 wiki_rows 會撞封鎖器、被記帳")
except Exception as _e0:
    NG.append("⓪真的 wiki_rows 撞到的不是封鎖器：%s" % _e0)
del NET_HITS[:]


# ── ① is_hard：哪些項目「只會增不會減」──────────────────────────────────
for k in ("data_2013.js", "data_2026.js", "side_sel.games"):
    eq(uh.is_hard(k), True, "is_hard 硬性 %s" % k)
for k in ("soloq.players", "soloq.found", "soloq_matches.files"):
    eq(uh.is_hard(k), False, "is_hard 軟性 %s" % k)

# ── ② 硬性縮水：狀態＝shrink，且不寫回基準（高水位）─────────────────────
prev = {"data_2024.js": 19447, "side_sel.games": 2628, "soloq.players": 1091}
cur = {"data_2024.js": 19000, "side_sel.games": 2628, "soloq.players": 1091}
rows = uh.diff_counts(prev, cur)
eq(state_of(rows, "data_2024.js"), "shrink", "②縮水狀態")
eq(uh.merge_baseline(prev, cur)["data_2024.js"], 19447, "②縮水不寫回（保住高水位）")
# 正控制：--accept 才把較小值寫成新基準
eq(uh.merge_baseline(prev, cur, accept=True)["data_2024.js"], 19000, "②正控制：accept 寫回小值")

# ── ③ 本輪的核心回歸：縮水不可以「隔天被吃掉」───────────────────────────
# 模擬兩輪：22:00 的 run 讓 data_2024 掉了 447 列 → 第一輪報一次、存基準 →
# 第二輪再跑（資料還是壞的、數字沒變）→ **必須還是 shrink**。舊版會變成 ok。
base1 = uh.merge_baseline(prev, cur)                 # 第一輪存下的基準
rows2 = uh.diff_counts(base1, cur)                   # 第二輪再比一次
eq(state_of(rows2, "data_2024.js"), "shrink", "③第二輪仍然報縮水（不被吃掉）")
# 正控制：如果第一輪像舊版那樣無條件寫回，第二輪就變成 ok（＝問題被吃掉了）
old_style = dict(prev); old_style.update(cur)
eq(state_of(uh.diff_counts(old_style, cur), "data_2024.js"), "ok", "③正控制：舊寫法第二輪就變 ok")
# 資料恢復之後要自己回到 ok，不需要人工介入
eq(state_of(uh.diff_counts(base1, {"data_2024.js": 19447}), "data_2024.js"), "ok", "③恢復後自動回 ok")

# ── ④ 軟性減少：選手離隊／清孤兒逐場檔，合理，照常更新基準 ───────────────
prev4 = {"soloq.players": 1091, "soloq_matches.files": 428}
cur4 = {"soloq.players": 1080, "soloq_matches.files": 425}
rows4 = uh.diff_counts(prev4, cur4)
eq(state_of(rows4, "soloq.players"), "soft_down", "④軟性減少狀態")
eq(uh.merge_baseline(prev4, cur4), cur4, "④軟性減少照常寫回基準")

# ── ⑤ 讀不到（None）：不可以拿 None 蓋掉舊基準 ─────────────────────────
prev5 = {"data_2025.js": 16357}
cur5 = {"data_2025.js": None}
eq(state_of(uh.diff_counts(prev5, cur5), "data_2025.js"), "unreadable", "⑤讀不到狀態")
eq(uh.merge_baseline(prev5, cur5)["data_2025.js"], 16357, "⑤讀不到不覆蓋基準")
eq(uh.merge_baseline(prev5, cur5, accept=True)["data_2025.js"], 16357, "⑤accept 也不覆蓋")

# ── ⑥ 新項目與成長 ──────────────────────────────────────────────────
rows6 = uh.diff_counts({}, {"data_2027.js": 12})
eq(state_of(rows6, "data_2027.js"), "new", "⑥沒有基準＝新項目")
eq(uh.merge_baseline({}, {"data_2027.js": 12}), {"data_2027.js": 12}, "⑥新項目寫進基準")
eq(state_of(uh.diff_counts({"data_2026.js": 16370}, {"data_2026.js": 16400}), "data_2026.js"),
   "ok", "⑥成長＝ok")
eq(uh.merge_baseline({"data_2026.js": 16370}, {"data_2026.js": 16400})["data_2026.js"],
   16400, "⑥成長更新基準")
# 基準裡有、這次沒量到的項目要留著（不要因為少量一項就把歷史高水位丟掉）
eq(uh.merge_baseline({"側": 5}, {"data_2026.js": 1}), {"側": 5, "data_2026.js": 1}, "⑥舊項目保留")

# ── ⑦ 真實資料端到端：data_counts 要涵蓋 data/ 下**每一個**年份檔 ────────
years = sorted(os.path.basename(p) for p in glob.glob(os.path.join(ROOT, "data", "data_20*.js")))
dc = uh.data_counts()
eq([k for k in dc if k.startswith("data_")], years, "⑦涵蓋全部年份（不是只有最近 3 年）")
eq(len(years) >= 14, True, "⑦年份檔至少 14 個")
eq(all(isinstance(dc[y], int) and dc[y] > 0 for y in years), True, "⑦每年都讀得到列數")
eq("data_2013.js" in dc, True, "⑦最早那年也在（舊版 [-3:] 會漏）")

# ── ⑧ 真實資料：現況對現況比對不可以出現任何 shrink ─────────────────────
eq([k for k, _, _, st in uh.diff_counts(dc, dc) if st == "shrink"], [], "⑧自己比自己沒有縮水")

# ── ⑨ log_age_min：這份日誌有多舊（#47）────────────────────────────────
NOW = time.mktime(time.strptime("2026-09-07 22:30:00", "%Y-%m-%d %H:%M:%S"))
eq(round(uh.log_age_min("2026-09-07 22:00:00", None, NOW)), 30, "⑨用日誌裡 run_update 的開始時間")
# 關鍵：publish.bat 在健檢之後會 type 結論進 update_log.txt，mtime 因此永遠是「剛剛」。
# 只看 mtime 的話，一份 12 小時前的舊日誌會被當成新鮮的。
eq(round(uh.log_age_min("2026-09-07 10:00:00", NOW, NOW)), 750, "⑨內容優先於 mtime（mtime 剛被 type 更新過也騙不到）")
eq(round(uh.log_age_min(None, NOW - 3600, NOW)), 60, "⑨沒有時間戳才退回 mtime")
eq(uh.log_age_min(None, None, NOW), None, "⑨兩個都沒有＝年齡不明")
eq(uh.log_age_min("壞掉的時間戳", None, NOW), None, "⑨時間戳解析失敗又沒 mtime")
eq(uh.log_age_min("2026-09-08 00:00:00", None, NOW), 0.0, "⑨時鐘漂移的負值夾成 0")

# ── ⑩ run_problems：這一班到底有沒有真的跑（#47 的核心）──────────────────
FULL = {"runs": [("2026-09-07 22:00:01", "4")], "steps": [("a", 1.0, 0)]}
EMPTY = {"runs": [], "steps": []}
STARTED = {"runs": [("2026-09-07 22:00:01", "4")], "steps": []}
eq(uh.run_problems(FULL, 30, uh.FRESH_MIN), [], "⑩正常一班：沒問題")


def why(lg, age, fresh=uh.FRESH_MIN):
    """把訊息接成一條字串再比對——只斷言「有幾條」抓不到「報錯了原因」：
    2026-09-07 的突變對照就漏抓過一個（把「沒有 run_update」那條拿掉之後，
    空日誌照樣因為「0 個步驟」而報 1 條，數量沒變、原因全錯）。"""
    return "／".join(uh.run_problems(lg, age, fresh))


eq(why(EMPTY, 0), "日誌裡沒有 run_update（這一班的更新根本沒開始跑）", "⑩日誌裡沒有 run_update ⇒ 異常（且說得出是這個原因）")
eq(why(STARTED, 30), "run_update 有開始、卻一個步驟都沒跑完", "⑩有開始卻 0 個步驟 ⇒ 異常（且說得出是這個原因）")
eq(uh.run_problems(None, None, uh.FRESH_MIN), ["找不到 update_log.txt（這一班沒有寫出任何日誌）"],
   "⑩連日誌都沒有 ⇒ 異常")
# 這條就是 2026-09-06 10:00 的形狀：日誌整份是上一班的，內容完美無缺
eq("沒有寫新日誌" in why(FULL, 12 * 60), True, "⑩12 小時前的舊日誌 ⇒ 異常（不新鮮）")
eq(why(FULL, uh.FRESH_MIN - 1), "", "⑩剛好在門檻內：不報")
eq("沒有寫新日誌" in why(FULL, uh.FRESH_MIN + 1), True, "⑩剛好超過門檻：報")
eq("無法判斷" in why(FULL, None), True, "⑩年齡不明也算異常（publish 模式）")
# 手動跑（迴圈每輪查，常常落在兩班之間）不判新鮮度，但「有沒有跑」照樣要問
eq(why(FULL, 12 * 60, None), "", "⑩手動模式：舊日誌不報")
eq(why(FULL, None, None), "", "⑩手動模式：年齡不明不報")
eq("沒有 run_update" in why(EMPTY, 12 * 60, None), True, "⑩手動模式：沒有 run_update 還是要報")
eq(uh.FRESH_MIN > 94 + 30, True, "⑩門檻要大於最久那次（94 分退回循序）加緩衝")
eq(uh.FRESH_MIN < 12 * 60, True, "⑩門檻要小於兩班間隔 12 小時，否則舊日誌照樣過關")

# ── ⑫ 排程班次點名：publish.bat 整個沒被叫起來，也要有人出聲（#48）──────────
def T(s):
    return time.mktime(time.strptime(s, "%Y-%m-%d %H:%M:%S"))


def shift_at(now, boundary):
    eq(uh.last_shift_ts(T(now)), T(boundary), "⑫%s 的上一班＝%s" % (now[11:16], boundary[5:16]))


shift_at("2026-09-07 17:47:00", "2026-09-07 10:00:00")
shift_at("2026-09-07 09:59:00", "2026-09-06 22:00:00")     # 跨午夜要取到昨天 22:00
shift_at("2026-09-07 22:00:00", "2026-09-07 22:00:00")     # 剛好在班次時刻
shift_at("2026-09-08 00:30:00", "2026-09-07 22:00:00")


def swhy(start_at, now):
    """同⑩：把訊息接成字串再比對，只數「幾條」抓不到「報錯了原因」。"""
    return "／".join(uh.shift_problems(start_at, T(now))[0])


def snote(start_at, now):
    return uh.shift_problems(start_at, T(now))[1]


eq(swhy("2026-09-07 10:00:05", "2026-09-07 17:47:00"), "", "⑫這一班有跑：不報")
eq("✓ 已跑" in snote("2026-09-07 10:00:05", "2026-09-07 17:47:00"), True, "⑫說明行講得出已跑")
# 這條就是 #48 要補的洞：排程沒被叫起來 ⇒ 沒有新日誌、沒有 HEALTH_ALERT.txt、
# 手動健檢又不判年齡 ⇒ 從頭到尾沒有任何檢查出聲。
eq("上一班 09-07 10:00 沒跑" in swhy("2026-09-06 22:00:01", "2026-09-07 17:47:00"), True,
   "⑫排程沒跑（日誌還是上一班的）⇒ 異常，且指得出是哪一班")
eq("publish.bat 這一班沒被叫起來" in swhy("2026-09-06 22:00:01", "2026-09-07 17:47:00"), True,
   "⑫訊息要說出根因（不是只說日誌舊）")
# 寬限：剛過班次時間、或排程被 Windows「錯過就盡快補跑」延後，都不可以誤報
eq(swhy("2026-09-06 22:00:01", "2026-09-07 10:30:00"), "", "⑫班次後 30 分鐘（寬限內）：不報")
eq(swhy("2026-09-06 22:00:01", "2026-09-07 12:59:00"), "", "⑫剛好在寬限內：不報")
eq("沒跑" in swhy("2026-09-06 22:00:01", "2026-09-07 13:01:00"), True, "⑫剛好超過寬限：報")
eq(swhy("2026-09-07 09:57:00", "2026-09-07 17:47:00"), "", "⑫日誌早 3 分鐘（排程抖動）仍算這一班")
eq("沒有 run_update 時間戳" in swhy(None, "2026-09-07 17:47:00"), True, "⑫連時間戳都沒有＝沒跑")
eq(swhy(None, "2026-09-07 10:30:00"), "", "⑫沒有時間戳但還在寬限內：不報")
# 為什麼不能用 ⑩ 的固定年齡代替：迴圈每輪手動跑常落在兩班之間，
# 同一份「今天 10:00 跑過」的日誌，固定年齡會誤報、班次點名不會（正反對照）。
eq("沒有寫新日誌" in why(FULL, 11.9 * 60), True, "⑫對照：固定年齡對 11.9 小時前的日誌會報")
eq(swhy("2026-09-07 10:00:05", "2026-09-07 21:55:00"), "", "⑫同一份日誌用班次點名不報（手動跑不誤報）")
eq(uh.SHIFT_GRACE_MIN < 12 * 60, True, "⑫寬限要小於兩班間隔，否則永遠來不及在下一班前發現")
eq(uh.SHIFT_GRACE_MIN > 94, True, "⑫寬限要大於最久那次（94 分退回循序）")
eq(uh.start_ts("2026-09-07 10:00:05"), T("2026-09-07 10:00:05"), "⑫start_ts 正常解析")
eq(uh.start_ts("壞掉"), None, "⑫start_ts 壞格式回 None")
eq(uh.start_ts(None), None, "⑫start_ts 沒有值回 None")

# ── ⑪ 自我污染：健檢結論被 type 折進日誌後，下次 parse 不可以讀出新的 run／步驟 ──
_real_log, _real_console = uh.LOG, uh.CONSOLE
try:
    tmp = tempfile.mkdtemp(prefix="uh_test_")
    src = io.open(os.path.join(ROOT, "update_log.txt"), encoding="utf-8", errors="replace").read()
    uh.CONSOLE = os.path.join(tmp, "no_console.txt")
    uh.LOG = os.path.join(tmp, "log.txt")
    io.open(uh.LOG, "w", encoding="utf-8").write(src)
    before = uh.parse_log()
    verdict = ("═══ 資料更新健檢 2026-09-07 22:31 ═══\n"
               "日誌：2026-09-07 22:00:01（0.5 小時前）\n"
               "班次 09-07 22:00：✓ 已跑（日誌 2026-09-07 22:00:01）\n"
               "run_update：2026-09-07 22:00:01（並行 4）\n"
               "步驟 42 個、相加 28.2 分鐘；最久的 8 步：\n"
               "   fetch_soloq_matches            639.5s  ⚠ exit 3\n"
               "那一班的日誌快照（不是現況）：守門：✓／push：✓／lint 錯誤級：0\n"
               "可疑同名：0（現況重算；那一班日誌是 10，已經是舊帳）\n"
               # #197：軟性項變少時附的解釋行也會被折進來——不可以被 soft_explain 的規則撿回去。
               # 數字刻意用真日誌不可能有的 99421／99420：跟真日誌同一組數字的話，撿回來也會被去重吃掉、看不出來
               "   soloq.players          99420  比基準少（99421 → 99420）\n"
               "      └ 那一班日誌自己的解釋：比賽數據出場過濾：99462 → 99432 位（丟棄 30 位沒出場）｜帳號總數：99421 → 99420\n"
               "      └ 日誌收在 99420＝現值 ⇒ 這次變少是那一班管線自己做的，理由見上一行\n"
               "結論：⚠ 日誌是 7.5 小時前的（>240 分鐘）⇒ 這一班沒有寫新日誌\n")
    io.open(uh.LOG, "a", encoding="utf-8").write(verdict * 3)
    after = uh.parse_log()
    for k in ("runs", "steps", "start_at", "preflight_fail", "lint_err", "dup", "tracebacks", "soft"):
        eq(after[k], before[k], "⑪折進日誌三次後 %s 不變" % k)
    # 正控制：真的多一個步驟行就一定要被讀到，否則這組測試是死的
    io.open(uh.LOG, "a", encoding="utf-8").write("---- 假步驟（12.3s，exit 7）----\n")
    eq(len(uh.parse_log()["steps"]), len(before["steps"]) + 1, "⑪正控制：真的步驟行讀得到")
finally:
    uh.LOG, uh.CONSOLE = _real_log, _real_console
    shutil.rmtree(tmp, ignore_errors=True)

# ── ⑫⑮ 共用：一份種齊的乾淨假 repo（2026-09-17 #165）─────────────────────────────
# ⑫⑮ 以前讓 main() 讀**真的** repo（14 個年度檔 194MB＋真基準）：逐段量（autopilot/_m165_uht_sections.py）
# 這兩段佔整份 13.9 秒裡的 8.9 秒，而 _r48／_r49 每個突變都整份重跑 ⇒ _r48 117 秒、離 suite 的 150 秒只剩 22%。
# 這兩段測的是「接線」（班次點名／可疑同名有沒有進結論），真實資料端到端另有 ⑦⑧⑰⑲㉔ 負責。
# 照 #99「種一份乾淨的假 repo、只接管 ROOT／LOG／BASE」：不對 main 的內部簽名做任何假設；
# 基準也不手寫 JSON，由 main() 自己在沙盒存一次（格式跟著 main 走）。
# 只有沙盒才有的證據：data_2026.js 計數 4（表頭＋3 局）、步驟 3 步（真 repo 一萬多列、43 步）⇒ 斷言輸出裡是這兩個數，
# 證明 main 讀的是沙盒；真基準的 size＋mtime_ns 前後比對，證明沒被寫到。
SEED_STEPS = ["fetch_data", "fetch_soloq_auto", "zz_uht_probe_step_9942"]
_REAL_BASE_PATH = uh.BASE


def _stat_of(p):
    try:
        st = os.stat(p)
        return (st.st_size, st.st_mtime_ns)
    except OSError:
        return None


def _days_ago(n):
    return time.strftime("%Y-%m-%d", time.localtime(time.time() - n * 86400))


def seed_clean_repo(box):
    """健檢的每一個證據來源都種齊（照 autopilot/_m101_steps_test.seed_repo）；缺一個結論就恆紅。"""
    def w(rel, text):
        p = os.path.join(box, *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        io.open(p, "w", encoding="utf-8").write(text)
    body = [["league", "split", "date", "game", "patch"]] + [
        ["LPL", "S3", _days_ago(i), str(i), "16.17"] for i in range(3)]
    w("data/data_2026.js", "window.LOL_DATA=" + json.dumps({"tabs": {"RAW_DATA": body}}) + ";")
    w("soloq.js", "window.SOLOQ=" + json.dumps({"players": [{"found": True}]}) + ";")
    w("side_sel.js", "window.SIDE=[1,2,3];")
    for i in range(25):      # 積分逐場新鮮度：最新一局 <30h、>=20 個檔跟著動
        w("soloq_matches/p%02d.js" % i, 'window.SQM=[{"t":%d}];' % int((time.time() - 3600) * 1000))
    w("patches.js", 'window.LOL_PATCHES={"26.17":{"某英雄":["x"]}};')
    w("patches_en.js", 'window.LOL_PATCHES_EN={"26.17":{"Champ":["x"]}};')
    w("skills.js", "window.SKILLS=" + json.dumps({"v": "16.17.1", "d": {}}) + ";")
    w("assets.js", "window.ASSETS=" + json.dumps({"years": {"2026": "16.17.1"}}) + ";")
    w("csv_cache/patch_dates.json", json.dumps({"26.17": _days_ago(16)}))
    os.makedirs(os.path.join(box, "autopilot"), exist_ok=True)


def point_clean(box):
    uh.ROOT = box
    uh.BASE = os.path.join(box, "autopilot", "UPDATE_BASELINE.json")


_REAL_BASE_STAT = _stat_of(_REAL_BASE_PATH)
UHT_BOX = tempfile.mkdtemp(prefix="uh_clean_repo_")
seed_clean_repo(UHT_BOX)
_real_seed = (uh.ROOT, uh.BASE, uh.LOG, uh.CONSOLE, sys.argv)
try:
    point_clean(UHT_BOX)
    uh.LOG = os.path.join(UHT_BOX, "update_log.txt")
    uh.CONSOLE = os.path.join(UHT_BOX, "update_console.txt")
    io.open(uh.LOG, "w", encoding="utf-8").write(
        "==== run_update %s（並行 4）====\n" % time.strftime("%Y-%m-%d %H:%M:%S")
        + "".join("---- %s（1.0s，exit 0）----\n" % n for n in SEED_STEPS)
        + "文本體檢：掃描 1 條字串 → 錯誤 0、提醒 0\n未審定的可疑同名 0\n守門通過\n   1111111..2222222  main -> main\n")
    sys.argv = ["update_health.py", "--no-live"]          # 存檔模式：讓 main 自己在沙盒建基準
    _sbuf = io.StringIO()
    with contextlib.redirect_stdout(_sbuf):
        _seed_rc = uh.main()
    _seed_out = _sbuf.getvalue()
finally:
    uh.ROOT, uh.BASE, uh.LOG, uh.CONSOLE, sys.argv = _real_seed
eq(_seed_rc, 0, "⑫⑮前提：假 repo 種齊 ⇒ main 第一次跑就沒有異常（否則後面的「乾淨」斷言是空測）%s"
   % ("" if _seed_rc == 0 else "\n" + _seed_out))
eq(os.path.exists(os.path.join(UHT_BOX, "autopilot", "UPDATE_BASELINE.json")), True,
   "⑫⑮前提：基準存進了沙盒")
eq(uh.BASE, _REAL_BASE_PATH, "⑫⑮前提：種完之後 BASE 已還原")

# ── ⑬ 端到端：main() 真的把班次點名接進結論（純函式對了、接線斷了一樣沒人知道）──
# 不寫死時鐘：拿「上一班再往前一小時」當日誌時間（⇒ 一定不是這一班寫的），
# 然後斷言 main() 的結論**與 shift_problems 的判斷一致**——寬限期內就不該報，過了寬限就一定要報。
_real_log, _real_console, _real_argv, _real_grace = uh.LOG, uh.CONSOLE, sys.argv, uh.SHIFT_GRACE_MIN
_real_root12, _real_base12 = uh.ROOT, uh.BASE
try:
    tmp = tempfile.mkdtemp(prefix="uh_e2e_")
    uh.SHIFT_GRACE_MIN = 0        # 寬限歸零＝不管這一輪幾點跑，舊日誌一定要被判定成「沒跑」
    uh.CONSOLE = os.path.join(tmp, "no_console.txt")
    uh.LOG = os.path.join(tmp, "log.txt")
    point_clean(UHT_BOX)          # #165：讀種齊的假 repo（基準也是沙盒那份），不再讀 194MB 真資料
    sys.argv = ["update_health.py", "--no-save", "--no-live"]   # 這組測班次，不必真的去掃 26MB 算同名

    # 假日誌的步驟要**跟基準一致**（2026-09-10 #103）：原本只寫一步 fetch_x，
    # #101 的步驟哨兵上線並存進基準之後，這份日誌每次都被判「少了 43 步」⇒ 結論永遠帶著一大串噪音。
    # 這一段測的是班次點名，不該被別條哨兵的訊息干擾（＝#99「種一份乾淨的假 repo」同一個道理）。
    try:
        _base_steps = (json.load(io.open(uh.BASE, encoding="utf-8")).get("steps") or [])
    except Exception:
        _base_steps = []
    _steps = _base_steps or ["fetch_x"]

    def main_out(when_ts):
        s = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(when_ts))
        io.open(uh.LOG, "w", encoding="utf-8").write(
            "==== run_update %s（並行 4）====\n" % s
            + "".join("---- %s（1.0s，exit 0）----\n" % n for n in _steps)
            + "文本體檢：掃描 1 條字串 → 錯誤 0、提醒 0\n未審定的可疑同名 0\n守門通過\n   1111111..2222222  main -> main\n")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            uh.main()
        return s, buf.getvalue()

    b = uh.last_shift_ts(time.time())
    stale, out = main_out(b - 3600)                       # 上一班之前的舊日誌
    want_bad = bool(uh.shift_problems(stale, time.time())[0])
    eq(want_bad, True, "⑬前提：寬限 0 時舊日誌一定判沒跑（否則下一條是空測）")
    # ⑬b（2026-09-09 #96）：上面那條「寬限歸零」只有在**班次後 180 分鐘內**才分得出旗標有沒有生效
    # ——其餘時段 elapsed 早就超過 180，即使 monkeypatch 沒作用也會回 bad ⇒ 白天綠、晚上紅。
    # 這兩條不看時鐘：把寬限調到大到不可能過 ⇒ 一定「還不判」；調回 0 ⇒ 一定要報。
    # 舊寫法 `grace_min=SHIFT_GRACE_MIN` 是 import 當下綁死的預設值，這裡會直接紅。
    uh.SHIFT_GRACE_MIN = 10 ** 6
    eq(uh.shift_problems(stale, time.time())[0], [],
       "⑬b 寬限調到 10^6 分 ⇒ 不判（證明旗標是呼叫時才取，不是 import 綁死）")
    eq("還不判" in uh.shift_problems(stale, time.time())[1], True, "⑬b 說明行說「還不判」")
    uh.SHIFT_GRACE_MIN = 0
    eq(bool(uh.shift_problems(stale, time.time())[0]), True,
       "⑬b 正控制：寬限歸零又要報（證明上一條不是恆回空）")
    concl = [l for l in out.splitlines() if l.startswith("結論：")][0]
    eq(any(l.startswith("班次 ") for l in out.splitlines()), True, "⑬main() 有印出班次那一行")
    # 關鍵字用班次訊息自己的開頭「上一班 」，不用「沒跑」（2026-09-10 #103）：
    # #101 的步驟哨兵訊息尾巴就是「基準有、這一班**沒跑**到」⇒ 舊寫法在舊日誌那邊變成假綠
    # （綠的原因是步驟不見了，不是班次點名），在正控制那邊直接紅。DAILY.md #101 的 ⚠ 已預告這個撞名。
    eq("上一班 " in concl, want_bad, "⑬main() 的結論與班次點名一致（舊日誌）")
    # 正控制：日誌換成這一班寫的、步驟也齊 ⇒ 結論不可以再點班次，而且整份要乾淨
    fresh, out2 = main_out(b + 300)
    concl2 = [l for l in out2.splitlines() if l.startswith("結論：")][0]
    eq("上一班 " in concl2, False, "⑬正控制：這一班的日誌 ⇒ 結論不點班次")
    eq("✓ 已跑" in out2, True, "⑬正控制：說明行說已跑")
    eq("步驟不見了" in concl2, False, "⑬正控制：假日誌步驟已對齊基準 ⇒ 結論不該有步驟噪音")
    eq(bool(_base_steps), True, "⑬前提：基準裡真的有 steps（否則上一條是空測）")
    # #165：假 repo 種齊 ⇒ 這一班的日誌那次整份要乾淨（以前讀真 repo 只能斷言「不點班次」）
    eq(concl2, "結論：✓ 沒有異常", "⑬正控制：乾淨假 repo＋這一班的日誌 ⇒ 結論整份乾淨")
    eq(bool(re.search(r"data_2026\.js\s+4\s", out2)) and "data_2013.js" not in out2, True,
       "⑬沙盒證據：main 讀的是假 repo（data_2026.js 計數 4、沒有 2013 檔）")
    eq("基準 %d 個都在" % len(SEED_STEPS) in out2, True, "⑬沙盒證據：步驟基準是沙盒那 3 步（真基準是 43 步）")
finally:
    uh.LOG, uh.CONSOLE, sys.argv = _real_log, _real_console, _real_argv
    uh.ROOT, uh.BASE = _real_root12, _real_base12
    uh.SHIFT_GRACE_MIN = _real_grace
    shutil.rmtree(tmp, ignore_errors=True)

# ── ⑭ 可疑同名：日誌快照 vs 現況（#49 的純函式）─────────────────────────────
eq(uh.parse_dup_quiet("[check_player_dup] 選手 ID 4087 個，未審定的可疑同名 10 個（跑 … 看明細）"),
   10, "⑭parse：抓得到 10")
eq(uh.parse_dup_quiet("[check_player_dup] 選手 ID 4087 個，未審定的可疑同名 0 個"),
   0, "⑭parse：0 是數字不是 None（0 和「算不出來」不可以混為一談）")
eq(uh.parse_dup_quiet("Traceback (most recent call last)"), None, "⑭parse：認不得回 None")
eq(uh.parse_dup_quiet(None), None, "⑭parse：None 不炸")

eq(uh.dup_line(10, 0, ""), "可疑同名：0（現況重算；那一班日誌是 10，已經是舊帳）",
   "⑭line：今天真的發生過的那種（班後才審定）")
eq(uh.dup_line(0, 0, ""), "可疑同名：0（現況重算）", "⑭line：一樣就不囉嗦")
eq(uh.dup_line(0, 5, ""), "可疑同名：5（現況重算；那一班日誌是 0，已經是舊帳）",
   "⑭line：反向（快照 0、現況 5）＝假綠，一定要講")
eq(uh.dup_line(None, 3, ""), "可疑同名：3（現況重算）", "⑭line：沒有快照也照樣報現況")
eq(uh.dup_line(10, None, "重算逾時（>180s）"), "可疑同名：10（那一班日誌的舊數字；重算逾時（>180s））",
   "⑭line：算不出來要明講印的是舊數字")
eq(uh.dup_line(None, None, ""), "可疑同名：？（那一班日誌的舊數字；現況算不出來）", "⑭line：兩邊都沒有")

_real_root = uh.ROOT
try:
    uh.ROOT = tempfile.mkdtemp(prefix="uh_noroot_")     # 腳本不在 ⇒ 只能回 None，不可以丟例外
    _n, _e = uh.live_dup()
    eq((_n, bool(_e)), (None, True), "⑭live_dup：找不到 check_player_dup.py 回 None＋說明")
finally:
    shutil.rmtree(uh.ROOT, ignore_errors=True)
    uh.ROOT = _real_root

# ── ⑮ 端到端：main() 的可疑同名要走現況，不是印日誌快照（專打接線，#48 的教訓）──
_real_log, _real_console, _real_argv, _real_live = uh.LOG, uh.CONSOLE, sys.argv, uh.live_dup
_real_root15, _real_base15 = uh.ROOT, uh.BASE
_dup_outs = []
try:
    tmp = tempfile.mkdtemp(prefix="uh_dup_e2e_")
    uh.CONSOLE = os.path.join(tmp, "no_console.txt")
    uh.LOG = os.path.join(tmp, "log.txt")
    point_clean(UHT_BOX)          # #165：同 ⑫，讀種齊的假 repo
    io.open(uh.LOG, "w", encoding="utf-8").write(
        "==== run_update %s（並行 4）====\n---- fetch_x（1.0s，exit 0）----\n"
        "[check_player_dup] 選手 ID 4087 個，未審定的可疑同名 10 個\n守門通過\n   1111111..2222222  main -> main\n"
        % time.strftime("%Y-%m-%d %H:%M:%S"))
    uh.live_dup = lambda timeout=None: (0, "")          # 假現況：那一班之後已經審定完

    def dup_lines(argv):
        sys.argv = argv
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            uh.main()
        _dup_outs.append(buf.getvalue())
        return [l for l in buf.getvalue().splitlines() if l.startswith("可疑同名：")]

    eq(dup_lines(["update_health.py", "--no-save"]),
       ["可疑同名：0（現況重算；那一班日誌是 10，已經是舊帳）"], "⑮main() 印的是現況不是快照")
    # 正控制：--no-live 就該退回快照那個舊數字，否則上面那條可能是恆真的
    eq(dup_lines(["update_health.py", "--no-save", "--no-live"]),
       ["可疑同名：10（那一班日誌的舊數字；--no-live 跳過重算）"], "⑮正控制：--no-live 退回快照 10")
    eq([bool(re.search(r"data_2026\.js\s+4\s", o)) and "data_2013.js" not in o for o in _dup_outs],
       [True, True], "⑮沙盒證據：兩次 main 都讀假 repo（data_2026.js 計數 4、沒有 2013 檔）")
finally:
    uh.LOG, uh.CONSOLE, sys.argv, uh.live_dup = _real_log, _real_console, _real_argv, _real_live
    uh.ROOT, uh.BASE = _real_root15, _real_base15
    shutil.rmtree(tmp, ignore_errors=True)

# ── ⑫⑮ 收尾：真基準一個位元沒動、路徑常數都還原、沙盒刪掉 ─────────────────────────
eq(_stat_of(_REAL_BASE_PATH), _REAL_BASE_STAT, "⑫⑮真的 UPDATE_BASELINE.json 沒被寫到（size＋mtime_ns 前後一致）")
eq((uh.ROOT, uh.BASE), (ROOT, _REAL_BASE_PATH), "⑫⑮ ROOT／BASE 已還原成真 repo")
# 沒還原就強制拉回來：後面 ⑰⑲㉔ 讀真資料，指著已刪的沙盒會直接 KeyError 崩掉、
# 上面那條 NG 連印都印不出來（#165 突變實測）。
uh.ROOT, uh.BASE = ROOT, _REAL_BASE_PATH
shutil.rmtree(UHT_BOX, ignore_errors=True)

# ── ⑯ 最新一場比賽（#98）：列數擋「變少」，這一組擋「不再變多」──────────────
HDR = ["league", "date", "patch"]
eq(uh.max_date([HDR, ["LPL", "2026-09-08", "16.17"], ["LCK", "2026-09-01", "16.17"]]),
   "2026-09-08", "⑯取最大的日期不是最後一列")
eq(uh.max_date([HDR, ["LPL", "2026-09-08 12:00:00", "16.17"]]), "2026-09-08", "⑯帶時間也切得出日期")
eq(uh.max_date([HDR, ["LPL", "", "16.17"], ["LCK", None, "16.17"]]), None, "⑯全是空值＝None")
eq(uh.max_date([HDR, ["LPL", "不是日期", "16.17"]]), None, "⑯認不得的格式不當日期")
eq(uh.max_date([["league", "patch"], ["LPL", "16.17"]]), None, "⑯沒有 date 欄就 None（不是丟例外）")
# 欄位一律 hdr.index 查：把 date 換到別的位置，答案要一樣（正控制＝硬編偏移會在這裡翻面）
eq(uh.max_date([["patch", "league", "date"], ["16.17", "LPL", "2026-09-08"]]),
   "2026-09-08", "⑯正控制：date 換欄位照樣讀得到")

eq(uh.newest({"data_2025.js": "2025-11-09", "data_2026.js": "2026-09-08"}),
   ("data_2026.js", "2026-09-08"), "⑯newest 取全庫最新")
eq(uh.newest({"data_2026.js": None}), (None, None), "⑯newest 全空＝(None, None)")
NOW98 = time.mktime(time.strptime("2026-09-10 00:50:00", "%Y-%m-%d %H:%M:%S"))
eq(uh.days_since("2026-09-08", NOW98), 2, "⑯days_since")


def lp(prev, cur, now=NOW98, stale=uh.STALE_DAYS):
    line, bad = uh.latest_problems(prev, cur, now, stale)
    return (line, "／".join(bad))


FRESH = {"data_2026.js": "2026-09-08"}
eq(lp({"data_2026.js": "2026-09-08"}, FRESH)[1], "", "⑯沒往前不算異常（賽季空窗最長 69 天）")
eq(lp({"data_2026.js": "2026-09-08"}, FRESH)[0],
   "最新一場比賽：2026-09-08（data_2026.js，2 天前）；基準同一天（沒往前）", "⑯沒往前那一行照樣印出來")
eq(lp({"data_2026.js": "2026-09-07"}, FRESH)[0].endswith("基準 2026-09-07（+1 天）"), True, "⑯往前一天")
eq(lp({}, FRESH)[0].endswith("基準沒這項（新項目）"), True, "⑯第一次跑＝新項目")
# ① 倒退＝硬性異常（比賽被刪或 date 欄解析壞了），而且要指名是哪一年
eq(lp({"data_2026.js": "2026-09-08"}, {"data_2026.js": "2026-08-01"})[1],
   "data_2026.js 最新比賽日期倒退（基準 2026-09-08 → 現在 2026-08-01）", "⑯倒退＝異常")
# 別的年份倒退、最新那年沒事 ⇒ 照樣要抓到（不能只看 newest 那一個檔）
eq(lp({"data_2025.js": "2025-11-09", "data_2026.js": "2026-09-08"},
      {"data_2025.js": "2025-06-01", "data_2026.js": "2026-09-08"})[1],
   "data_2025.js 最新比賽日期倒退（基準 2025-11-09 → 現在 2025-06-01）", "⑯舊年份倒退也抓（正控制）")
# ② 超過 STALE_DAYS 才算停更：69 天（史上最長空窗）不報、76 天才報
eq(lp({}, {"data_2026.js": "2026-07-03"})[1], "", "⑯69 天不報（2022-11-06→2023-01-14 那種空窗）")
eq("來源可能停更" in lp({}, {"data_2026.js": "2026-06-26"})[1], True, "⑯76 天＝來源可能停更")
eq("date 欄解析壞了" in lp({}, {"data_2026.js": "2026-09-30"})[1], True, "⑯未來日期＝解析壞了")
eq(lp({}, {"data_2026.js": None})[1], "讀不到任何一場比賽的日期", "⑯讀不到日期＝異常")
# 正控制：門檻真的在作用（同一份資料，門檻調到 1 天就必須翻面）
eq("來源可能停更" in lp({}, FRESH, stale=1)[1], True, "⑯正控制：門檻 1 天時同一份資料會報")

# merge_latest 也是高水位：倒退不寫回，否則第二輪就被吃掉（跟 merge_baseline 同一個洞）
eq(uh.merge_latest({"data_2026.js": "2026-09-08"}, {"data_2026.js": "2026-08-01"}),
   {"data_2026.js": "2026-09-08"}, "⑯倒退不寫回基準")
eq(uh.merge_latest({"data_2026.js": "2026-09-08"}, {"data_2026.js": "2026-08-01"}, accept=True),
   {"data_2026.js": "2026-08-01"}, "⑯--accept 才認可倒退")
eq(uh.merge_latest({"data_2026.js": "2026-09-08"}, {"data_2026.js": "2026-09-09"}),
   {"data_2026.js": "2026-09-09"}, "⑯往前照常更新")
eq(uh.merge_latest({"data_2026.js": "2026-09-08"}, {"data_2026.js": None}),
   {"data_2026.js": "2026-09-08"}, "⑯讀不到就別把舊值蓋掉")

# ── ⑰ 真實資料端到端：data_counts 的出參要填滿每一年，而且日期都在合理範圍 ──
lt = {}
dc2 = uh.data_counts(lt)
eq(sorted(lt), years, "⑰latest_out 涵蓋全部年份")
eq(dc2, dc, "⑰帶出參不影響列數（跟 ⑦ 那次結果一樣）")
eq(all(isinstance(lt[y], str) and len(lt[y]) == 10 for y in years if dc[y] > 1), True, "⑰每年都讀得到日期")
eq(all(lt[y][:4] in (y[5:9], str(int(y[5:9]) - 1)) for y in years if lt[y]), True,
   "⑰日期年份＝檔名那年或前一年（跨年賽前賽）")
eq(uh.latest_problems(lt, lt, time.time())[1], [], "⑰現況對現況沒有異常")

# ── ⑱ 遊戲版本（#99）：列數擋「變少」、日期擋「比賽不再變多」，這一組擋「版本不再往前」──
# 病灶：run_update 跑 `fetch_patches --skip-discover`，新版本靠猜 URL slug 抓；官方換過格式
# （26.04 起 league-of-legends-patch-26-N-notes），再換一次就靜靜抓不到 ⇒ patches.js 停在舊版，
# 而列數一列不少、比賽日期照樣往前 ⇒ 舊版報告印「✓ 沒有異常」。
eq(uh.ver_key("26.09") < uh.ver_key("26.10"), True, "⑱ver_key 數字比大小")
eq(uh.ver_key("16.17.1") > uh.ver_key("16.17"), True, "⑱ver_key 位數不同也比得動")
eq(uh.ver_key("亂碼"), (0,), "⑱ver_key 認不得＝(0,)（不是丟例外）")
eq(uh.ver_key(None), (0,), "⑱ver_key None＝(0,)")

eq(uh.dd_to_pk("16.17.1"), "26.17", "⑱DDragon 16.17.1＝版本改動 26.17")
eq(uh.dd_to_pk("15.1.1"), "25.01", "⑱minor 補零：15.1.1＝25.01")
eq(uh.dd_to_pk("14.24.1"), "24.24", "⑱2024 年（序號版 14）也對得上")
eq(uh.dd_to_pk("26.3.1"), "26.03", "⑱萬一 DDragon 改年份版（major>20）就不再 +10")
eq(uh.dd_to_pk("abc"), None, "⑱認不得的版號＝None")
eq(uh.dd_to_pk("16"), None, "⑱只有 major 沒 minor＝None")

_sb = tempfile.mkdtemp(prefix="uh99_")
_pj = os.path.join(_sb, "p.js")
io.open(_pj, "w", encoding="utf-8").write(
    'window.LOL_PATCHES={"25.24":{"A":["x"]},"26.09":{"B":["y"]},"26.10":{"C":["z"]}};'
    'window.ITEM_REMOVED={"某道具":"14.20"};')
eq(uh.newest_pk(_pj), "26.10", "⑱newest_pk 取最新版本鍵")
io.open(_pj, "w", encoding="utf-8").write('window.LOL_PATCHES={};')
eq(uh.newest_pk(_pj), None, "⑱一個版本都沒有＝None")
eq(uh.newest_pk(os.path.join(_sb, "沒這個檔.js")), None, "⑱檔案不存在＝None（不是丟例外）")
shutil.rmtree(_sb, ignore_errors=True)

NOW99 = time.mktime(time.strptime("2026-09-10 01:30:00", "%Y-%m-%d %H:%M:%S"))
GOOD = {"patches": "26.17", "patches_en": "26.17", "ddragon": "16.17.1",
        "assets": "16.17.1", "patch_date": "2026-08-25"}


def vp(prev, cur, since=None, now=NOW99, grace=uh.VER_GRACE_H, stale=uh.PATCH_STALE_DAYS):
    line, bad, out = uh.version_problems(prev, cur, since, now, grace, stale)
    return (line, "／".join(bad), out)


eq(vp(GOOD, GOOD)[1], "", "⑱四個來源一致＝沒有異常")
eq(vp(GOOD, GOOD)[0].endswith("— 一致"), True, "⑱一致那一行照樣印出來")
eq("26.17（2026-08-25 發布，16 天前）" in vp(GOOD, GOOD)[0], True, "⑱印出版本與發布日")
eq(vp(GOOD, GOOD)[2], None, "⑱一致就把 since 清掉（不會卡住）")

# ★ 這一輪要抓的病：DDragon 已經 16.18（＝26.18），版本改動還停在 26.17
LAG = dict(GOOD, ddragon="16.18.1", assets="16.18.1")
eq(vp(GOOD, LAG)[1], "", "⑱剛發生的不一致不當異常（改版當天兩邊上線有時差）")
eq("⚠ 不一致" in vp(GOOD, LAG)[0], True, "⑱剛發生也要印在報告上")
eq("滿 24 小時才算異常" in vp(GOOD, LAG)[0], True, "⑱講清楚還在寬限內")
eq(vp(GOOD, LAG)[2], NOW99, "⑱第一次看到不一致＝記下時間")
eq(vp(GOOD, LAG, since=NOW99 - 3600)[2], NOW99 - 3600, "⑱已經在計時就沿用舊時間")
eq("版本不一致已 25.0 小時" in vp(GOOD, LAG, since=NOW99 - 25 * 3600)[1], True,
   "⑱撐過 24 小時＝異常")
eq("DDragon 16.18.1（＝26.18）≠ 版本改動 26.17" in vp(GOOD, LAG, since=NOW99 - 25 * 3600)[1], True,
   "⑱異常訊息要指名是哪兩邊對不上")
eq(vp(GOOD, LAG, grace=0)[1] != "", True, "⑱正控制：寬限 0 小時時同一份資料就翻紅")
eq(vp(GOOD, GOOD, since=NOW99 - 99 * 3600)[1], "", "⑱恢復一致就不再報（舊 since 不會賴著）")

# 英文版／圖鑑素材各自落後也算不一致（它們是不同支抓取，會單獨掛掉）
eq("英文 26.16 ≠ 繁中 26.17" in vp(GOOD, dict(GOOD, patches_en="26.16"), since=NOW99 - 25 * 3600)[1],
   True, "⑱英文版落後")
eq("圖鑑素材 16.16.1 ≠ 技能 16.17.1" in vp(GOOD, dict(GOOD, assets="16.16.1"),
                                       since=NOW99 - 25 * 3600)[1], True, "⑱圖鑑素材落後")

# ① 倒退＝硬性異常，四個來源都要抓，而且要指名
eq("patches.js 版本倒退（基準 26.17 → 現在 26.16）" in vp(GOOD, dict(GOOD, patches="26.16"))[1], True,
   "⑱版本改動倒退")
eq("skills.js（DDragon） 版本倒退（基準 16.17.1 → 現在 16.16.1）"
   in vp(GOOD, dict(GOOD, ddragon="16.16.1", assets="16.16.1"))[1], True, "⑱DDragon 倒退")
eq("patches_en.js 版本倒退" in vp(GOOD, dict(GOOD, patches_en="26.16"))[1], True, "⑱英文版倒退")
eq("assets.js（DDragon） 版本倒退" in vp(GOOD, dict(GOOD, assets="16.16.1"))[1], True, "⑱圖鑑素材倒退")
eq(vp({}, GOOD)[1], "", "⑱第一次跑（沒有基準）不算倒退")

# items.js（2026-10-07 #943）：fetch_items 遇 CDragon 暫時掛掉會沿用上一班 ⇒ 落後只能靠這裡看出來
eq(vp(GOOD, dict(GOOD, items="16.17.1"))[1], "", "⑱道具數值跟圖鑑素材同版＝沒異常")
eq("／道具 16.17.1" in vp(GOOD, dict(GOOD, items="16.17.1"))[0], True, "⑱道具版本印在那一行")
eq("道具數值 16.16.1 ≠ 圖鑑素材 16.17.1" in vp(GOOD, dict(GOOD, items="16.16.1"),
                                          since=NOW99 - 25 * 3600)[1], True, "⑱道具數值落後撐過寬限＝異常")
eq(vp(GOOD, dict(GOOD, items="16.16.1"))[1], "", "⑱道具數值剛落後在寬限內")
eq("items.js（CDragon） 版本倒退" in vp(dict(GOOD, items="16.17.1"), dict(GOOD, items="16.16.1"))[1], True,
   "⑱道具數值倒退")
eq(vp(dict(GOOD, items="16.17.1"), GOOD)[1], "", "⑱舊基準有 items、現在讀不到不算異常（不列入讀不到）")

# ② 讀不到＝異常（檔案被清空／格式改掉，舊版會安靜地什麼都不說）
eq("讀不到版本：patches.js" in vp(GOOD, dict(GOOD, patches=None))[1], True, "⑱讀不到 patches.js")
eq("讀不到版本：skills.js、assets.js" in vp(GOOD, dict(GOOD, ddragon=None, assets=None))[1], True,
   "⑱讀不到 DDragon 兩支")

# ③ 停更：門檻 80 天＝比史上最長間隔（71 天，24.24→25.04）再寬一點
eq(vp(GOOD, dict(GOOD, patch_date="2026-07-01"))[1], "", "⑱71 天不報（史上最長間隔）")
eq("版本改動停在 26.17 已經 101 天" in vp(GOOD, dict(GOOD, patch_date="2026-06-01"))[1], True,
   "⑱101 天＝可能停更")
eq(vp(GOOD, GOOD, stale=1)[1] != "", True, "⑱正控制：門檻 1 天時同一份新鮮資料會翻紅")
eq("發布日不明" in vp(GOOD, dict(GOOD, patch_date=None))[0], True, "⑱沒有發布日就明講不明")

# merge_versions 也是高水位（跟 merge_baseline／merge_latest 同一個洞）
eq(uh.merge_versions(GOOD, dict(GOOD, patches="26.16"))["patches"], "26.17", "⑱倒退不寫回基準")
eq(uh.merge_versions(GOOD, dict(GOOD, patches="26.16"), accept=True)["patches"], "26.16",
   "⑱--accept 才認可倒退")
eq(uh.merge_versions(GOOD, dict(GOOD, patches="26.18"))["patches"], "26.18", "⑱往前照常更新")
eq(uh.merge_versions(GOOD, dict(GOOD, ddragon=None))["ddragon"], "16.17.1", "⑱讀不到就別把舊值蓋掉")
eq(uh.merge_versions(GOOD, dict(GOOD, patch_date="2026-08-11"))["patch_date"], "2026-08-11",
   "⑱發布日跟著版本走、不做高水位（版本倒退已經有人擋）")

# ── ⑲ 真實資料端到端：現況必須讀得到、而且自己跟自己不會有異常 ──
gv = uh.game_versions()
eq(sorted(gv), ["assets", "ddragon", "items", "patch_date", "patches", "patches_en"], "⑲game_versions 六個鍵（含 items.js）")
eq(bool(re.match(r"\d+\.\d+\.\d+$", gv["items"] or "")), True, "⑲items.js 版本戳讀得到")
eq(bool(gv["patches"]) and bool(gv["patches_en"]), True, "⑲兩份版本改動都讀得到")
eq(bool(gv["ddragon"]) and bool(gv["assets"]), True, "⑲DDragon 兩個見證都讀得到")
# 不寫死「現在是 26.17」（正本會往前走，寫死＝下個版本就永久紅）：改用獨立方法算一次最大鍵
_txt = io.open(os.path.join(ROOT, "patches.js"), encoding="utf-8", errors="replace").read()
_pk2 = max(set(re.findall(r'"(\d{2}\.\d{2})":', _txt)), key=uh.ver_key)
eq(gv["patches"], _pk2, "⑲newest_pk 跟獨立算法算出同一個最新版")
eq(uh.version_problems({}, gv, None, time.time())[1], [], "⑲現況沒有異常（第一次跑）")
eq(uh.version_problems(gv, gv, None, time.time())[1], [], "⑲現況對自己的基準沒有異常")
eq(uh.version_problems(gv, gv, None, time.time())[2], None, "⑲現況四個來源一致")


# ── ⑳ 資料檔體積哨兵：分段門檻（2026-09-10 #100）─────────────────────
eq(uh.size_tol(1000000), 0.30, "⑳大檔用 30%")
eq(uh.size_tol(4096), 0.30, "⑳邊界 4096＝大檔")
eq(uh.size_tol(4095), 0.50, "⑳小檔用 50%")
eq(uh.size_tol(223), 0.50, "⑳lck_groups 那種 223B 也是小檔")

# ── ㉑ size_problems：三種異常各一組，每組都配「正控制會翻面」──────────
BIG = 1000000
sp = uh.size_problems
eq(sp({"a.js": BIG}, {"a.js": BIG})[1], [], "㉑沒變＝沒異常")
eq(sp({"a.js": BIG}, {"a.js": int(BIG * 1.4)})[1], [], "㉑變大＝沒異常")
# ① 縮水
eq(len(sp({"a.js": BIG}, {"a.js": int(BIG * 0.65)})[1]), 1, "㉑大檔縮 35%＝異常")
eq("a.js 體積縮水 35%" in sp({"a.js": BIG}, {"a.js": int(BIG * 0.65)})[1][0], True, "㉑異常訊息指名檔案與幅度")
eq(sp({"a.js": BIG}, {"a.js": int(BIG * 0.75)})[1], [], "㉑正控制：縮 25% 在門檻內＝不報")
eq(sp({"a.js": 1000}, {"a.js": 650})[1], [], "㉑正控制：同樣縮 35%，小檔不報（門檻 50%）")
eq(len(sp({"a.js": 1000}, {"a.js": 350})[1]), 1, "㉑小檔縮 65%＝異常")
eq(sp({"a.js": BIG}, {"a.js": int(BIG * 0.75)}, tol=0.1)[1] != [], True, "㉑tol 參數蓋得掉分段門檻")
# ② 檔案不見了（基準有、這次沒有）
eq(sp({"a.js": BIG, "b.js": 500}, {"a.js": BIG})[1], ["b.js 不見了（基準 500 bytes）"], "㉑檔案消失＝異常")
eq(sp({"a.js": BIG}, {"a.js": BIG, "b.js": 500})[1], [], "㉑正控制：反過來（新檔）不報")
eq(sp({"a.js": None}, {})[1], [], "㉑基準值不是數字就不算消失")
# ③ 讀不到
eq(sp({"a.js": BIG}, {"a.js": None})[1], ["a.js 讀不到"], "㉑讀不到＝異常")
eq(sp({}, {"a.js": None})[1], ["a.js 讀不到"], "㉑沒基準也照報讀不到")
# 新項目與怪基準不報
eq(sp({}, {"a.js": 10})[1], [], "㉑新項目先收基準不報")
eq(sp({"a.js": 0}, {"a.js": 10})[1], [], "㉑基準 0 不做除法")
# 摘要行
eq("資料檔體積：2 個檔" in sp({"a.js": BIG}, {"a.js": BIG, "b.js": 5})[0], True, "㉑摘要行有檔數")
eq("離門檻最近：a.js -10.0%" in sp({"a.js": BIG}, {"a.js": int(BIG * 0.9)})[0], True, "㉑摘要行報最接近的餘裕")
eq("沒有一個比基準小" in sp({"a.js": BIG}, {"a.js": BIG})[0], True, "㉑全部持平＝不印「-0.0%」")
eq("沒有一個比基準小" in sp({"a.js": BIG}, {"a.js": BIG * 2})[0], True, "㉑全部變大也是同一句")
eq("離門檻最近" in sp({}, {"a.js": BIG})[0], False, "㉑全新項目沒得比就不印那一段")
eq("⚠ 1 項有問題" in sp({"a.js": BIG}, {"a.js": 1})[0], True, "㉑有異常時摘要行也看得出來")

# ── ㉒ merge_sizes：高水位（跟 merge_baseline／merge_latest 同一個洞）────
ms = uh.merge_sizes
eq(ms({"a.js": 100}, {"a.js": 120}), {"a.js": 120}, "㉒變大寫回")
eq(ms({"a.js": 100}, {"a.js": 50}), {"a.js": 100}, "㉒縮水不寫回（保住高水位）")
eq(ms({"a.js": 100}, {"a.js": 50}, accept=True), {"a.js": 50}, "㉒正控制：accept 才寫回小值")
eq(ms({"a.js": 100}, {"a.js": None}), {"a.js": 100}, "㉒讀不到不覆蓋")
eq(ms({"a.js": 100, "b.js": 9}, {"a.js": 100}), {"a.js": 100, "b.js": 9}, "㉒消失的鍵留著（下一輪繼續報）")
eq(ms({"a.js": 100, "b.js": 9}, {"a.js": 100}, accept=True), {"a.js": 100}, "㉒正控制：accept 才把消失的鍵刪掉")
eq(ms({}, {"a.js": 7}), {"a.js": 7}, "㉒新檔寫進基準")
# 第二輪還會報（高水位真的有守住）
_b1 = ms({"a.js": BIG}, {"a.js": int(BIG * 0.5)})
eq(len(sp(_b1, {"a.js": int(BIG * 0.5)})[1]), 1, "㉒縮水第二輪仍然報")

# ── ㉓ 資料量：基準有、這次連鍵都不見了＝檔案整個消失 ───────────────────
_prevm = {"data_2019.js": 21673, "data_2026.js": 16406}
_curm = {"data_2026.js": 16406}
eq(state_of(uh.diff_counts(_prevm, _curm), "data_2019.js"), "missing", "㉓消失＝missing 狀態")
eq(uh.merge_baseline(_prevm, _curm)["data_2019.js"], 21673, "㉓消失不寫回基準（下一輪繼續報）")
eq("data_2019.js" in uh.merge_baseline(_prevm, _curm, accept=True), False, "㉓正控制：accept 才把鍵刪掉")
eq(state_of(uh.diff_counts({"data_2019.js": None}, _curm), "data_2019.js"), None,
   "㉓上次就讀不到（基準是 None）不算消失")
# 正控制：舊寫法（只迭代 cur）對同一份資料完全看不到這件事
_old_rows = [(k, v, _prevm.get(k), "ok") for k, v in _curm.items()]
eq(state_of(_old_rows, "data_2019.js"), None, "㉓正控制：舊寫法（只迭代 cur）看不到消失")

# ── ㉔ 真實資料端到端：現況自己跟自己不可以有異常 ───────────────────────
_fs = uh.file_sizes()
eq(len(_fs) >= 40, True, "㉔根目錄至少 40 個資料檔")
eq([k for k in uh.SIZE_SKIP if k in _fs], [], "㉔SIZE_SKIP 的三個檔真的沒被收進來")
eq([k for k, v in _fs.items() if not isinstance(v, int) or v <= 0], [], "㉔每個檔都讀得到 bytes")
eq([k for k in _fs if k.startswith("data_20")], [], "㉔年度檔不在體積哨兵裡（它們有列數）")
eq(sp(_fs, _fs)[1], [], "㉔現況對自己的基準沒有異常")
_hurt = dict(_fs)
_victim = sorted(_hurt, key=lambda k: -_hurt[k])[0]
_hurt[_victim] = _hurt[_victim] // 3
eq(len(sp(_fs, _hurt)[1]), 1, "㉔正控制：把最大的檔砍成三分之一就會被抓到")

# ── ㉕ 步驟清單哨兵（2026-09-10 #101）：#100 擋「產物變小／不見」，這一組擋「產出它的那一步不再跑」──
# 舊版唯一的訊號是「步驟 43 個」這個**沒有基準可比的數字**，所以 PLAN 少一步時報告一路綠。
def spn(prev, cur):
    return uh.step_problems(prev, cur)

_full = ["fetch_fill", "fetch_promo", "fetch_data", "fetch_side_sel", "build_soloq_builds"]
_less = [n for n in _full if n != "fetch_side_sel"]
_more = _full + ["fetch_newthing"]
eq(spn(_full, _full)[1], [], "㉕全到齊沒有異常")
eq("基準 5 個都在" in spn(_full, _full)[0], True, "㉕正常那行要講基準都在")
eq(len(spn(_full, _less)[1]), 1, "㉕少一步＝一條異常")
eq("fetch_side_sel" in spn(_full, _less)[1][0], True, "㉕異常訊息要指名是哪一步")
eq("不見了" in spn(_full, _less)[1][0], True, "㉕措辭含「不見了」才會觸發 main 的高水位提示句")
eq("少了 1 個" in spn(_full, _less)[0], True, "㉕摘要行要講少了幾個")
eq(len(spn(_full, [_full[0]])[1]), 1, "㉕少四步仍是一條（訊息裡列出全部）")
eq(spn(_full, [_full[0]])[1][0].count("、") >= 3, True, "㉕四個缺席的名字都要列出來")
eq(spn(_full, _more)[1], [], "㉕新增步驟不算異常（PLAN 加東西是常態）")
eq("新增 fetch_newthing" in spn(_full, _more)[0], True, "㉕新增要印出來給人看")
eq(spn(_full, [])[1], [], "㉕這一班沒跑完任何步驟時不重複報（run_problems 已報過）")
eq("上面已報" in spn(_full, [])[0], True, "㉕空清單那行講清楚為什麼不報")
eq(spn([], _full)[1], [], "㉕沒有基準時不報")
eq("首次建立基準" in spn([], _full)[0], True, "㉕首次那行講清楚")
# step_names：去重（階段並行炸掉會退回循序把同一批再跑一次）＋保序＋能吃 None
eq(uh.step_names({"steps": [("a", 1.0, 0), ("b", 2.0, 0), ("a", 3.0, 0)]}), ["a", "b"],
   "㉕step_names 去重且保留首次出現順序")
eq(uh.step_names(None), [], "㉕沒有日誌回空清單")
eq(uh.step_names({}), [], "㉕日誌沒有 steps 回空清單")
eq(uh.step_names({"steps": []}), [], "㉕steps 是空的回空清單")
# merge_steps：高水位（跟 merge_baseline／merge_sizes 同一個洞）
eq(uh.merge_steps(_full, _less), _full, "㉕缺席不寫回基準（下一輪繼續報）")
eq(uh.merge_steps(_full, _less, accept=True), _less, "㉕正控制：accept 才認可縮小後的清單")
eq(uh.merge_steps(_full, _more), _more, "㉕新增併進基準")
eq(uh.merge_steps(_full, []), _full, "㉕這一班沒步驟時不可以把基準清空")
eq(uh.merge_steps([], _full), _full, "㉕空基準吃下這一班")
eq(uh.merge_steps(_full, _less)[3], "fetch_side_sel", "㉕高水位保留原順序")
# 正控制：舊版存檔時特地把 steps 丟掉 ⇒ 連基準都沒有，缺席根本比不出來
_oldsave = {k: v for k, v in {"runs": [], "steps": [("a", 1.0, 0)]}.items() if k != "steps"}
eq("steps" in _oldsave, False, "㉕正控制：舊版基準裡根本沒有 steps 可比")
# 真實日誌端到端：現況自己跟自己零異常，拿掉一步一定要被抓到
_rl = uh.parse_log()
if _rl:
    _rn = uh.step_names(_rl)
    eq(len(_rn) >= 20, True, "㉕真實日誌至少 20 個步驟（少於這個數＝parse 壞了）")
    eq(spn(_rn, _rn)[1], [], "㉕真實日誌自己跟自己沒有異常")
    eq(len(spn(_rn, _rn[1:])[1]), 1, "㉕正控制：真實日誌拿掉一步就會被抓到")
    eq(len(set(_rn)), len(_rn), "㉕真實步驟名沒有重複（去重生效）")

# ── ㉖ 逐聯賽落後哨兵（2026-09-16 #140）：整組從 autopilot/_m139_lag_sentinel_test_draft.py 搬來 ──
# 上面那些哨兵都是全站指標，單一聯賽整段沒收會被蓋過去。這組把 Leaguepedia 出口接管掉，
# 六個網路出口全封死並附「封鎖器自己會擋」的正控制（#52：把來源清空不算隔離）。
import datetime as dt          # noqa: E402


def yes(cond, label):
    eq(bool(cond), True, label)

# 網路封鎖（BlockedNetwork／_blow／block_network）定義在檔頭 ⓪，整份測試全程封網；
# 這裡再包一層是 #140 原樣（巢狀呼叫無害：存下的「原版」本來就是已封死的那個）。

# ══ 合成資料入口：長得像 data_2026.js，但只有測試要的那幾欄有意義 ═════════
COLS = ["date", "league", "blue_teamname", "red_teamname", "game", "patch"]


_TMP = []


def make_data_js(rows, fetched_at="2026-09-16 08:00"):
    """rows = [(date_str, league, 第幾局), ...] → 寫出一個沙箱 data_2026.js，回傳路徑。

    路徑登記在 _TMP，收尾一律刪掉——每跑一次留十幾個 .js 在 %TEMP% 是慢性汙染。"""
    raw = [list(COLS)]
    for i, (d, lg, g) in enumerate(rows):
        # ⚠ 一定要**按欄名**擺，不可以按固定位置：⑨ 把 COLS 打亂就是要證明被測端用 hdr.index 查。
        #   若這裡也照位置填，打亂後表頭與值同步錯位，被測端硬編偏移也會「剛好」過關（假綠）。
        cell = {"date": d, "league": lg, "blue_teamname": "B%d" % i,
                "red_teamname": "R%d" % i, "game": g, "patch": "26.18"}
        raw.append([cell[c] for c in COLS])
    obj = {"fetched_at": fetched_at, "tabs": {"RAW_DATA": raw}}
    fd, path = tempfile.mkstemp(prefix="m139_data_", suffix=".js")
    os.close(fd)
    io.open(path, "w", encoding="utf-8").write(
        "window.LOL_DATA=" + json.dumps(obj, ensure_ascii=False) + ";")
    _TMP.append(path)
    return path


def wiki_stub(rows, filter_since=True):
    """rows = [(OverviewPage, DateTime_UTC), ...] → 一個 fetch(since, timeout) 假出口。

    filter_since=False 模擬「Cargo 沒照 where 過濾、回了視窗外的舊局」——
    判定端不可以因此誤報（見 SUITE 第 ⑧ 組）。"""
    def fetch(since, timeout=90):
        return [{"ov": ov, "dt": t} for ov, t in rows if (not filter_since) or t[:10] >= since]
    return fetch


def fetch_boom(since, timeout=90):
    raise IOError("HTTP Error 503: Service Unavailable")


# ══ 測試本體：同一組斷言可以套在參考實作或 update_health 上 ═══════════════
NOW140 = dt.datetime(2026, 9, 16, 8, 0)      # 固定「現在」，不吃系統時鐘


def SUITE(M, tag):
    """M 要提供 lag_problems / wiki_days / our_days / LAG_* 四個常數。"""
    def LP(**kw):
        return M.lag_problems(NOW140, kw.pop("data"), **kw)

    # ── ① 正例：wiki 有的我們都有 ⇒ ok ────────────────────────────────
    d_ok = make_data_js([("2026-09-14 10:00", "LPL", 1), ("2026-09-15 10:00", "LPL", 1),
                         ("2026-09-15 10:00", "LCK", 1)])
    w_ok = wiki_stub([("LPL/2026 Season/Split 3", "2026-09-14 10:00"),
                      ("LPL/2026 Season/Split 3", "2026-09-15 10:00"),
                      ("LCK/2026 Season/Split 3", "2026-09-15 10:00")])
    st, msgs = LP(data=d_ok, fetch=w_ok)
    eq(st, "ok", "%s ①正例：跟上 ⇒ ok" % tag)

    # ── ② 反例：LPL 三天沒收 ⇒ bad，而且訊息要點名是誰、差哪幾天 ──────
    w_lag = wiki_stub([("LPL/2026 Season/Split 3", "2026-09-13 10:00"),
                       ("LPL/2026 Season/Split 3", "2026-09-14 10:00"),
                       ("LPL/2026 Season/Split 3", "2026-09-15 10:00"),
                       ("LCK/2026 Season/Split 3", "2026-09-15 10:00")])
    d_lag = make_data_js([("2026-09-12 10:00", "LPL", 1), ("2026-09-15 10:00", "LCK", 1)])
    st, msgs = LP(data=d_lag, fetch=w_lag)
    eq(st, "bad", "%s ②反例：LPL 落後 3 天 ⇒ bad" % tag)
    yes(any("LPL 落後 3 個比賽日" in m for m in msgs), "%s ②訊息點名 LPL 與天數" % tag)
    yes(any("2026-09-13" in m and "2026-09-15" in m for m in msgs), "%s ②訊息列出缺的比賽日" % tag)
    yes(not any("LCK" in m and "異常" in m for m in msgs), "%s ②跟上的 LCK 不被連坐" % tag)

    # ── ③ 門檻真的在作用：落後 1 天不報；門檻改 1 同一份資料就翻紅 ─────
    w_one = wiki_stub([("LPL/2026 Season/Split 3", "2026-09-15 10:00")])
    d_one = make_data_js([("2026-09-14 10:00", "LPL", 1)])
    eq(LP(data=d_one, fetch=w_one)[0], "ok", "%s ③落後 1 天＜門檻 ⇒ ok" % tag)
    eq(LP(data=d_one, fetch=w_one, threshold=1)[0], "bad",
       "%s ③正控制：門檻 1 時同一份資料翻紅" % tag)
    # 邊界：我們「已經有」的那一天不可以被算進落後（比較要用 > 不是 >=，
    # 寫成 >= 的話下面這組真實落後 1 天會被灌成 2 天而誤報）
    w_edge = wiki_stub([("LPL/2026 Season/Split 3", "2026-09-14 10:00"),
                        ("LPL/2026 Season/Split 3", "2026-09-15 10:00")])
    d_edge = make_data_js([("2026-09-14 10:00", "LPL", 1)])
    eq(LP(data=d_edge, fetch=w_edge)[0], "ok", "%s ③邊界：我們已有的那天不算落後" % tag)
    eq(LP(data=d_edge, fetch=w_edge, threshold=1)[0], "bad",
       "%s ③正控制：門檻 1 時這組（真的落後 1 天）會叫" % tag)

    # ── ④ 寬限 6 小時：剛開賽的局不算「我們落後」（兩邊都釘 threshold=1，唯一變數是寬限）
    #    NOW140=09-16 08:00 ⇒ 寬限線 02:00；兩局 04:00／06:00 都還在寬限內
    w_fresh = wiki_stub([("LCK/2026 Season/Split 3", "2026-09-16 04:00"),
                         ("LCK/2026 Season/Split 3", "2026-09-16 06:00")])
    d_fresh = make_data_js([("2026-09-15 10:00", "LCK", 1)])
    eq(LP(data=d_fresh, fetch=w_fresh, threshold=1)[0], "ok",
       "%s ④寬限內剛開賽 ⇒ 不算落後" % tag)
    eq(LP(data=d_fresh, fetch=w_fresh, threshold=1, grace_h=0)[0], "bad",
       "%s ④正控制：只把寬限改成 0，同一份資料就翻紅" % tag)

    # ── ⑤ 白名單：PCS 落後五天也不該叫（我們本來就沒收那個賽段）──────────
    #    #137 wiki 探測：PCS/2026 Season/Summer Season 38 局是我們完全沒有的頁
    w_pcs = wiki_stub([("PCS/2026 Season/Summer Season", "2026-09-%02d 10:00" % d)
                       for d in (10, 11, 12, 13, 14)])
    d_pcs = make_data_js([("2026-09-15 10:00", "LCK", 1)])
    eq(LP(data=d_pcs, fetch=w_pcs)[0], "ok", "%s ⑤PCS 不在白名單 ⇒ 不叫" % tag)
    eq(LP(data=d_pcs, fetch=w_pcs, tier1=("LCK", "PCS"))[0], "bad",
       "%s ⑤正控制：把 PCS 加進白名單就會叫（證明資料真的餵進去了）" % tag)

    # ── ⑥ 降級：wiki 掛了 ⇒ skip，不是 bad、也不可以炸掉整個健檢 ─────────
    st, msgs = LP(data=d_lag, fetch=fetch_boom)
    eq(st, "skip", "%s ⑥wiki 失敗 ⇒ skip（不算異常）" % tag)
    yes(any("略過" in m for m in msgs), "%s ⑥訊息說明是略過" % tag)
    eq(LP(data=d_lag, fetch=w_lag)[0], "bad",
       "%s ⑥正控制：同一份資料在 fetch 正常時是 bad（skip 不是恆真）" % tag)
    # 空回應（Cargo 偶爾回 []）也要當查不到，不能當成「wiki 沒比賽 ⇒ 我們沒落後」
    eq(LP(data=d_lag, fetch=lambda s, timeout=90: [])[0], "skip",
       "%s ⑥空回應 ⇒ skip 而不是 ok" % tag)

    # ── ⑦ 兩邊都沒比賽（休賽期）⇒ 不叫，而且連一行都不要印 ──────────────
    #    只斷言狀態擋不住「把跳過拿掉」那種改動（沒比賽的聯賽 behind 本來就 0、狀態不會變），
    #    所以這裡順便釘訊息行數：六個聯賽只有 LCK 有比賽 ⇒ 只能有一行。
    d_idle = make_data_js([("2026-09-15 10:00", "LCK", 1)])
    st, msgs = LP(data=d_idle, fetch=wiki_stub([("LCK/2026 Season/Split 3", "2026-09-15 10:00")]))
    eq(st, "ok", "%s ⑦其餘聯賽兩邊都沒比賽 ⇒ 不叫" % tag)
    eq(len(msgs), 1, "%s ⑦休賽中的聯賽不佔訊息行（只剩 LCK 一行）" % tag)
    yes("LCK" in msgs[0], "%s ⑦那一行是 LCK" % tag)

    # ── ⑧ 視窗外的舊局不可以造成假警報 ────────────────────────────────
    #    我們這側 our_days 依 since 過濾，wiki 側如果不過濾就會「odays 空、wdays 一堆」
    #    ⇒ 整個停賽已久的聯賽天天被叫。這裡用「不照 where 過濾」的假出口逼出那個不對稱。
    w_old = wiki_stub([("LEC/2026 Season/Split 2", "2026-08-01 10:00"),
                       ("LEC/2026 Season/Split 2", "2026-08-02 10:00")], filter_since=False)
    eq(LP(data=make_data_js([("2026-09-15 10:00", "LCK", 1)]), fetch=w_old)[0], "ok",
       "%s ⑧伺服器回了視窗外的舊局也不誤報" % tag)
    eq(LP(data=make_data_js([("2026-09-15 10:00", "LCK", 1)]), fetch=w_old, window_d=60)[0],
       "bad", "%s ⑧正控制：視窗拉到 60 天（那兩天就進窗了）同一份資料會叫" % tag)

    # ── ⑨ 欄位一律 hdr.index 查（把欄序打亂，答案要一樣）──────────────
    #    欄序刻意讓偏移 0（game=整數 1）與偏移 1（patch="26.18"）兩個常見硬編都是錯的。
    #    斷言挑「ok」那一側：讀錯欄 ⇒ 全部列被視窗濾掉或聯賽對不上
    #    ⇒ odays 空 ⇒ wiki 那兩天全算落後 ⇒ 翻成 bad（測試就會紅）。
    global COLS
    _save = COLS
    COLS = ["game", "patch", "date", "league", "blue_teamname", "red_teamname"]
    try:
        d_mix = make_data_js([("2026-09-14 10:00", "LPL", 1), ("2026-09-15 10:00", "LPL", 1),
                              ("2026-09-15 10:00", "LCK", 1)])
    finally:
        COLS = _save
    eq(LP(data=d_mix, fetch=w_ok)[0], "ok", "%s ⑨欄序打亂照樣讀得到（沒有硬編偏移）" % tag)

    # ── ⑩ 常數要跟 #136／#137 定案一致（有人手滑改門檻就會紅）────────────
    eq(tuple(M.LAG_TIER1), ("LCK", "LPL", "LEC", "LCS", "CBLOL", "LCP"), "%s ⑩白名單六隊" % tag)
    eq(M.LAG_GRACE_H, 6, "%s ⑩寬限 6 小時" % tag)
    eq(M.LAG_THRESHOLD, 2, "%s ⑩門檻 2 個比賽日" % tag)
    eq(M.LAG_WINDOW_D, 14, "%s ⑩視窗 14 天" % tag)

    # ── ⑪ 出口點名：不給 fetch 時，走的一定是模組層的 wiki_rows ──────────
    called = []

    def spy(since, timeout=90):
        called.append(since)
        return [{"ov": "LPL/2026 Season/Split 3", "dt": "2026-09-15 10:00"}]
    _orig = M.wiki_rows
    M.wiki_rows = spy
    try:
        st, _ = LP(data=make_data_js([("2026-09-12 10:00", "LPL", 1)]))
        eq(len(called), 1, "%s ⑪預設出口＝模組層 wiki_rows（接管得到）" % tag)
        eq(called[0], "2026-09-02", "%s ⑪since 是 now−14 天" % tag)
    finally:
        M.wiki_rows = _orig

    # ── ⑫ 跨 UTC 午夜的系列賽不可以灌成兩個比賽日（#952 真實形狀：CBLOL 2026-10-06／07）──
    #    NOW=10-07 06:54 UTC ⇒ 寬限線 00:54，00:34 那局剛好進來。我們只到 10-05（OE 慢一天的常態）。
    N952 = dt.datetime(2026, 10, 7, 6, 54)
    CB = "CBLOL/2026 Season/Split 3"
    w_mid = wiki_stub([(CB, "2026-10-05 21:03:00"), (CB, "2026-10-05 23:22:00"),
                       (CB, "2026-10-06 21:04:00"), (CB, "2026-10-06 21:53:00"),
                       (CB, "2026-10-06 22:44:00"), (CB, "2026-10-06 23:47:00"),
                       (CB, "2026-10-07 00:34:00")])
    d_mid = make_data_js([("2026-10-05 21:03:00", "CBLOL", 1), ("2026-10-05 23:22:00", "CBLOL", 2)])
    st, msgs = M.lag_problems(N952, d_mid, fetch=w_mid)
    eq(st, "ok", "%s ⑫跨午夜的第五局併回 10-06 ⇒ 只落後 1 個比賽日、不叫" % tag)
    yes(any("2026-10-07" in m and "延續" in m for m in msgs), "%s ⑫訊息講明 10-07 是延續（不是靜靜吞掉）" % tag)
    eq(M.lag_problems(N952, d_mid, fetch=w_mid, threshold=1)[0], "bad",
       "%s ⑫正控制：門檻 1 時同一份資料會叫（那 1 天的落後還在）" % tag)
    _g = M.LAG_SERIES_GAP_H
    M.LAG_SERIES_GAP_H = 0
    try:
        eq(M.lag_problems(N952, d_mid, fetch=w_mid)[0], "bad",
           "%s ⑫正控制：併段間隔改 0（＝舊行為）同一份資料翻紅" % tag)
    finally:
        M.LAG_SERIES_GAP_H = _g
    # 真的連兩天（LCK 09-14、09-15 各一天，隔 20 多小時）不可以被併掉
    w_two = wiki_stub([("LCK/2026 Season/Split 3", "2026-09-14 08:00"),
                       ("LCK/2026 Season/Split 3", "2026-09-14 10:30"),
                       ("LCK/2026 Season/Split 3", "2026-09-15 08:00")])
    eq(LP(data=make_data_js([("2026-09-13 08:00", "LCK", 1)]), fetch=w_two)[0], "bad",
       "%s ⑫連兩個真正的比賽日照樣叫（間隔 21.5h 不併）" % tag)
    eq(M.series_roots(["2026-10-06 23:47", "2026-10-07 00:34", "2026-10-08 00:34"]),
       {"2026-10-06": "2026-10-06", "2026-10-07": "2026-10-06", "2026-10-08": "2026-10-08"},
       "%s ⑫series_roots：只併 ≤3h 的延續" % tag)


# 跑第 ㉖ 組（全程封網；先證明封鎖器真的會擋，否則「沒連到外面」可能只是根本沒呼叫）
_restore = block_network()
_hits_before26 = len(NET_HITS)     # 只清下面兩發故意撞的；前面 ⑫⑮ 真的漏接留著給檔尾抓
try:
    try:
        import urllib.request as _ur
        _ur.urlopen("https://lol.fandom.com/")
        NG.append("㉖⓪封鎖器沒作用：urlopen 居然通了")
    except BlockedNetwork:
        OK[0] += 1
    try:
        import socket as _sk
        _sk.socket()
        NG.append("㉖⓪封鎖器沒作用：socket 居然建得起來")
    except BlockedNetwork:
        OK[0] += 1
    # 上面兩發是故意撞的，不算漏接（檔尾會 assert NET_HITS 是空的）。
    # ⚠ 不可以 del NET_HITS[:] 整本清掉——那會把前面 ⑫⑮ 的真漏接一起抹掉（#164 突變 B 抓到的假綠）
    del NET_HITS[_hits_before26:]
    for _n in dir(uh):
        _v = getattr(uh, _n, None)
        if isinstance(_v, str) and _v.endswith("data_2026.js") and os.path.isabs(_v):
            NG.append("㉖模組層常數 %s 指著真實 data_2026.js（沙箱漏接）" % _n)
    SUITE(uh, "㉖")
finally:
    _restore()
    for _f in _TMP:
        try:
            os.remove(_f)
        except OSError:
            pass

# ══ ㉘ 逐聯賽落後：年度檔依時鐘選、讀不懂降級（2026-09-17 #164）══════════════════════
# #163 查到兩個真缺陷：main 寫死 data/data_2026.js（2027 賽季一開打就每班誤報六聯賽落後）、
# our_days 讀檔失敗直接把整份健檢炸掉（沒有結論、不存基準）。
import types as _types      # noqa: E402

_YR_DIRS = []


def _year_root(spec):
    """spec＝{年: [(date, league, game), …] 或 "BROKEN"} → 假 repo 根目錄（只有 data/）。"""
    r = tempfile.mkdtemp(prefix="uh_yr_")
    _YR_DIRS.append(r)
    os.makedirs(os.path.join(r, "data"))
    for y, rows in spec.items():
        p = os.path.join(r, "data", "data_%d.js" % y)
        if rows == "BROKEN":                       # 寫到一半的檔
            io.open(p, "w", encoding="utf-8").write('window.LOL_DATA={"tabs":{"RAW_DATA":[["date"')
            continue
        src = make_data_js(rows)                   # 借 ㉖ 的產生器（按欄名擺）
        io.open(p, "w", encoding="utf-8").write(io.open(src, encoding="utf-8").read())
        os.remove(src)
    return r


def _bn(paths):
    return [os.path.basename(p) for p in paths]


def _clock_shim(fake_utc):
    """換掉 uh.datetime 用的替身：只有 datetime.datetime.utcnow() 回假時鐘，其餘照真的。"""
    class _DT(dt.datetime):
        @classmethod
        def utcnow(cls):
            return fake_utc
    shim = _types.ModuleType("datetime_shim")
    for k in dir(dt):
        if not k.startswith("__"):
            setattr(shim, k, getattr(dt, k))
    shim.datetime = _DT
    return shim


N27 = dt.datetime(2027, 1, 20, 8, 0)
_real_root28, _real_dt28 = uh.ROOT, uh.datetime
_real_log28, _real_console28, _real_base28, _real_live28, _real_argv28 = (
    uh.LOG, uh.CONSOLE, uh.BASE, uh.live_dup, list(sys.argv))
try:
    R0 = _year_root({})
    eq(_bn(uh.lag_data_paths(N27, root=R0)), ["data_2027.js"], "㉘1/20 視窗 14 天只碰 2027")
    eq(_bn(uh.lag_data_paths(dt.datetime(2027, 1, 5, 8, 0), root=R0)), ["data_2026.js", "data_2027.js"],
       "㉘1/5 視窗跨年 ⇒ 兩年都讀（12 月底的局在前一年的檔）")
    eq(_bn(uh.lag_data_paths(NOW140, root=R0)), ["data_2026.js"], "㉘賽季中只讀當年")
    uh.ROOT = R0
    eq(os.path.dirname(os.path.dirname(uh.lag_data_paths(N27)[0])), R0,
       "㉘root 晚綁：沙盒換 ROOT 之後路徑跟著換（不是 import 當下焊死）")
    uh.ROOT = _real_root28

    # A. 定時炸彈本身：2027-01-20，2027 的局都在 data_2027.js ⇒ 不可以報落後
    w27 = wiki_stub([("LCK/2027 Season/Cup", "2027-01-15 08:00"), ("LCK/2027 Season/Cup", "2027-01-17 08:00"),
                     ("LCK/2027 Season/Cup", "2027-01-18 08:00"), ("LPL/2027 Season/Split 1", "2027-01-17 10:00")])
    RA = _year_root({2026: [("2026-11-02 08:00", "LCK", 1), ("2026-11-03 08:00", "LPL", 1)],
                     2027: [("2027-01-15 08:00", "LCK", 1), ("2027-01-17 08:00", "LCK", 1),
                            ("2027-01-18 08:00", "LCK", 1), ("2027-01-17 10:00", "LPL", 1)]})
    stA, msA = uh.lag_problems(N27, uh.lag_data_paths(N27, root=RA), fetch=w27)
    eq(stA, "ok", "㉘A 2027-01-20 依時鐘讀 data_2027.js ⇒ 跟上")
    eq(any("不存在" in m for m in msA), False, "㉘A 檔都在 ⇒ 不印「不存在」")
    eq(uh.lag_problems(N27, os.path.join(RA, "data", "data_2026.js"), fetch=w27)[0], "bad",
       "㉘A 正控制：照 #164 之前寫死讀 data_2026.js ⇒ 同一份資料誤報落後")

    # B. 真落後不可以被靜音：data_2027.js 還沒長出來、wiki 已有 3 個比賽日 ⇒ 照報，並講明哪個檔不存在
    RB = _year_root({2026: [("2026-11-02 08:00", "LCK", 1)]})
    stB, msB = uh.lag_problems(N27, uh.lag_data_paths(N27, root=RB), fetch=w27)
    eq(stB, "bad", "㉘B 新賽季的檔不存在、wiki 有 3 個比賽日 ⇒ 照報落後（不是略過）")
    eq(any("data_2027.js 不存在" in m for m in msB), True, "㉘B 訊息講明 data_2027.js 不存在")
    eq(any(m.startswith("異常：") and "LCK 落後 3 個比賽日" in m for m in msB), True, "㉘B 異常行點名 LCK 3 天")
    stB2, msB2 = uh.lag_problems(N27, uh.lag_data_paths(N27, root=RB),
                                 fetch=wiki_stub([("PCS/2027 Season/Spring", "2027-01-17 08:00")]))
    eq((stB2, msB2), ("ok", []), "㉘B 對照：wiki 也還沒開打 ⇒ ok、一行都不印（檔不存在不是噪音來源）")

    # C. 跨年視窗：1/5，12 月底的局在 data_2026.js、data_2027.js 還沒有 ⇒ 靠前一年的檔跟上
    N0105 = dt.datetime(2027, 1, 5, 8, 0)
    wC = wiki_stub([("LPL/2026 Season/Split 3", "2026-12-28 10:00"), ("LPL/2026 Season/Split 3", "2026-12-29 10:00")])
    RC = _year_root({2026: [("2026-12-28 10:00", "LPL", 1), ("2026-12-29 10:00", "LPL", 1)]})
    stC, msC = uh.lag_problems(N0105, uh.lag_data_paths(N0105, root=RC), fetch=wC)
    eq(stC, "ok", "㉘C 跨年視窗讀到前一年的檔 ⇒ 跟上")
    eq(any("不存在" in m for m in msC), False, "㉘C 沒落後時 data_2027.js 不存在不印（噪音）")
    eq(uh.lag_problems(N0105, [os.path.join(RC, "data", "data_2027.js")], fetch=wC)[0], "bad",
       "㉘C 正控制：只讀當年（2027 不存在）⇒ 同一份資料報落後 2 天（證明前一年的檔真的有被讀）")

    # D. 讀不懂的檔 ⇒ 略過並講原因，不可以丟例外
    RD = _year_root({2027: "BROKEN"})
    try:
        stD, msD = uh.lag_problems(N27, uh.lag_data_paths(N27, root=RD), fetch=w27)
    except Exception as e:
        stD, msD = "RAISED", ["%s: %s" % (type(e).__name__, e)]
    eq(stD, "skip", "㉘D 年度檔寫到一半 ⇒ skip（不是例外、也不是 bad）")
    eq(any("讀不懂" in m and "data_2027.js" in m for m in msD), True, "㉘D 訊息點名是哪個檔讀不懂")
    eq(uh.lag_problems(N27, uh.lag_data_paths(N27, root=RA), fetch=w27)[0], "ok",
       "㉘D 對照：同一份 wiki、檔案完好 ⇒ ok（skip 不是恆真）")

    # E. main() 端到端：假時鐘 2027-01-20＋假 repo（2026／2027 兩個檔）⇒ 逐聯賽落後那行要是 ✓
    #    NET：wiki 出口換成 w27；其餘證據來源（LOG／CONSOLE／BASE／live_dup）一併接管、--no-save 不寫基準。
    tmpE = tempfile.mkdtemp(prefix="uh_e28_")
    _YR_DIRS.append(tmpE)
    uh.LOG = os.path.join(tmpE, "log.txt")
    uh.CONSOLE = os.path.join(tmpE, "console.txt")
    uh.BASE = os.path.join(tmpE, "base.json")
    uh.live_dup = lambda timeout=None: (0, "")
    io.open(uh.LOG, "w", encoding="utf-8").write(
        "==== run_update %s（並行 4）====\n---- fetch_x（1.0s，exit 0）----\n守門通過\n   1111111..2222222  main -> main\n"
        % time.strftime("%Y-%m-%d %H:%M:%S"))
    sys.argv = ["update_health.py", "--no-save", "--no-live", "--no-soloqfresh"]

    def _main28(root, wiki, clock):
        uh.ROOT, uh.wiki_rows, uh.datetime = root, wiki, _clock_shim(clock)
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                rc = uh.main()
        except Exception as e:
            rc = "RAISED %s: %s" % (type(e).__name__, e)
        finally:
            uh.ROOT, uh.wiki_rows, uh.datetime = _real_root28, _wiki_takeover, _real_dt28
        out = buf.getvalue()
        lag = [l.strip() for l in out.splitlines() if l.strip().startswith("逐聯賽落後（近")]
        return rc, out, (lag[0] if lag else None)

    rcE, outE, lagE = _main28(RA, w27, N27)
    eq(isinstance(rcE, int), True, "㉘E main() 在假時鐘 2027-01-20 跑完（沒有例外）")
    eq((lagE or "").endswith("✓ 六個一級聯賽都跟上"), True, "㉘E main() 依時鐘讀 data_2027.js ⇒ 逐聯賽落後 ✓")
    eq("LCK 落後" in outE, False, "㉘E 結論沒有 LCK 落後")
    # 正控制：同一個 main、同一個假 repo，時鐘撥回 2026-09-16 ⇒ 讀 data_2026.js ⇒ wiki 那幾天全算落後
    #（證明假時鐘真的有接進 main 的年份選擇，不是 main 恰好沒去讀）。2027 檔照樣放著：
    # main 若無視時鐘去讀 2027，LCK 最後比賽日是 2027-01-18 ⇒ 不算落後 ⇒ 這條會紅。
    RE2 = _year_root({2026: [("2026-09-01 08:00", "LCK", 1)],
                      2027: [("2027-01-18 08:00", "LCK", 1)]})
    rcE2, outE2, lagE2 = _main28(RE2, wiki_stub([("LCK/2026 Season/Split 3", "2026-09-13 08:00"),
                                                ("LCK/2026 Season/Split 3", "2026-09-14 08:00"),
                                                ("LCK/2026 Season/Split 3", "2026-09-15 08:00")]),
                                 NOW140)
    eq((lagE2 or "").endswith("⚠ 有落後"), True, "㉘E 正控制：時鐘換成 2026 ⇒ 讀 2026 檔 ⇒ 真的落後會叫")

    # F. main() 在年度檔讀不懂時照樣出結論（#163：our_days 沒有 try ⇒ 整份健檢崩潰）
    rcF, outF, lagF = _main28(RD, w27, N27)
    eq(isinstance(rcF, int), True, "㉘F 年度檔壞掉 ⇒ main() 不崩潰（得到 %r）" % (rcF,))
    eq("結論：" in outF, True, "㉘F 照樣印出結論")
    eq((lagF or "").endswith("略過（原因見下一行）"), True, "㉘F 逐聯賽落後那行是略過")
    eq("讀不懂我們的年度檔 data_2027.js" in outF, True, "㉘F 下一行講明是哪個檔讀不懂")
finally:
    uh.ROOT, uh.datetime, uh.wiki_rows = _real_root28, _real_dt28, _wiki_takeover
    uh.LOG, uh.CONSOLE, uh.BASE, uh.live_dup = _real_log28, _real_console28, _real_base28, _real_live28
    sys.argv = _real_argv28
    for _d in _YR_DIRS:
        shutil.rmtree(_d, ignore_errors=True)

# ══ ㉗ 積分逐場新鮮度（#143；逐字抽自 autopilot/_m143_soloq_fresh_port.py）═══════════
def SQF_SUITE(uh, eq):
    """合成逐場目錄，直接問 uh.soloq_fresh()。NOW143 是固定的「現在」⇒ 跑在哪一天結果都一樣。"""
    import io as _io
    import os as _os
    import shutil as _sh
    import tempfile as _tf
    NOW143 = 1789000000000.0          # 固定的 epoch ms（2026-09-09 前後），素材全相對它算
    H = 3600000.0
    _dirs = []

    def mk(specs, pad=0):
        """specs＝[(檔名, [該檔的 t 們])]；pad>0 就在第一局塞這麼多位元組的填充，
        把後面的局推到便宜路徑（開頭 8192 位元組）讀不到的地方——用來測「新到舊」假設壞掉。"""
        d = _tf.mkdtemp(prefix="sqf_")
        _dirs.append(d)
        for name, ts in specs:
            recs = []
            for i, t in enumerate(ts):
                recs.append('{"t":%d,"pad":"%s"}' % (int(t), ("x" * pad) if (pad and i == 0) else ""))
            _io.open(_os.path.join(d, name), "w", encoding="utf-8").write(
                "window.SQM=[" + ",".join(recs) + "];")
        return d

    def sf(d, **kw):
        kw.setdefault("now_ms", NOW143)
        return uh.soloq_fresh(mdir=d, **kw)

    try:
        eq((uh.SQF_HEAD_BYTES, uh.SQF_STALE_H, uh.SQF_THIN_MIN, uh.SQF_THIN_H),
           (8192, 30, 20, 24), "㉗門檻常數＝探針實測那組（8192／30h／20 檔／24h 窗口）")
        # 新鮮：30 個檔，最後一局都在 1 小時前
        fresh = mk([("p%d.js" % i, [NOW143 - 1 * H, NOW143 - 50 * H]) for i in range(30)])
        st, line, bad = sf(fresh)
        eq((st, bad), ("ok", []), "㉗新鮮：30 個檔都在 1 小時前 ⇒ ok")
        eq("✓" in line and "跟著動 30" in line, True, "㉗新鮮那一行印 ✓ 與「跟著動」的檔數")
        # 停更：全部檔最後一局都在 40 小時前（>30h）
        stale = mk([("p%d.js" % i, [NOW143 - 40 * H]) for i in range(30)])
        st, line, bad = sf(stale)
        eq(st, "bad", "㉗停更：全庫最新一局 40 小時前 ⇒ bad")
        eq(any("沒往前" in b for b in bad), True, "㉗停更的異常訊息講「沒往前」")
        eq("⚠" in line, True, "㉗停更那一行印 ⚠")
        # 稀疏：最新一局很新，但只有 5 個檔在動
        thin = mk([("p%d.js" % i, [NOW143 - 1 * H]) for i in range(5)]
                  + [("q%d.js" % i, [NOW143 - 240 * H]) for i in range(25)])
        st, line, bad = sf(thin)
        eq(st, "bad", "㉗稀疏：只有 5 個檔跟著最新一局在動 ⇒ bad（最新一局再新也不算過）")
        eq(any("只有 5 個" in b for b in bad), True, "㉗稀疏的異常訊息點出 5 個檔")
        eq(any("沒往前" in b for b in bad), False, "㉗稀疏不該同時報「沒往前」")
        # 漏一整班（26 小時沒抓到新局）：STALE_H=30 刻意容許 ⇒ 不可以有任何異常。
        # 舊寫法把稀疏的窗口釘在「現在」，這一格 24h 內一個檔都沒有 ⇒ 當場誤報，
        # 30 小時的寬限形同不存在（真正把關的是 24 小時）。這一條就是那個缺陷的哨兵。
        miss = mk([("p%d.js" % i, [NOW143 - 26 * H]) for i in range(30)])
        st, line, bad = sf(miss)
        eq((st, bad), ("ok", []), "㉗漏一整班（26h）＝還在寬限內，稀疏不可以跟著誤報")
        # 空目錄：異常，不是「資料很新」
        st, line, bad = sf(mk([]))
        eq(st, "bad", "㉗空目錄＝異常（不是資料很新）")
        eq(any("一個 .js 都沒有" in b for b in bad), True, "㉗空目錄的訊息講「一個 .js 都沒有」")
        # 檔案在、但一個 t 都沒有（格式變了）
        not_j = mk([("p1.js", []), ("p2.js", [])])
        st, line, bad = sf(not_j)
        eq(st, "bad", "㉗一個 t 都沒有＝異常")
        eq(any("格式變了" in b for b in bad), True, "㉗沒有 t 的訊息講「格式變了」")
        # 「新到舊」假設壞掉：第一局最舊、新局被推到 8192 位元組之後
        # 便宜路徑會算出 40 小時前 ⇒ 必須自動整檔重掃 ⇒ 結論 ok（不誤報）
        scr = mk([("p%d.js" % i, [NOW143 - 40 * H, NOW143 - 1 * H]) for i in range(30)], pad=12000)
        st, line, bad = sf(scr)
        eq((st, bad), ("ok", []), "㉗排序假設壞掉：便宜路徑判落後 ⇒ 自動整檔重掃 ⇒ 仍是 ok")
        eq("整檔重掃" in line, True, "㉗升級整檔重掃要寫在那一行上（不然沒人知道它慢了）")
        eq(max(uh.sqf_scan(sorted(_os.path.join(scr, f) for f in _os.listdir(scr)),
                           True).values()) < NOW143 - 30 * H, True,
           "㉗對照：便宜路徑真的只讀開頭（掃到的最大 t 還是那個舊的）")
        # 正例會動的對照：同樣走升級路徑，但整檔掃之後**真的**還是舊的 ⇒ 仍要 bad
        scr2 = mk([("p%d.js" % i, [NOW143 - 40 * H, NOW143 - 900 * H]) for i in range(30)], pad=12000)
        st, line, bad = sf(scr2)
        eq(st, "bad", "㉗對照：升級整檔掃之後還是舊的 ⇒ 照樣 bad（升級不是無條件放過）")
        # 門檻邊界：剛好等於門檻算落後（寫成 > 的話真落後那一刻會漏掉一整班）
        eq(sf(mk([("p%d.js" % i, [NOW143 - 30 * H]) for i in range(30)]))[0], "bad",
           "㉗邊界：age 剛好 30h＝落後（>= 不是 >）")
        eq(sf(mk([("p%d.js" % i, [NOW143 - 29.5 * H]) for i in range(30)]))[0], "ok",
           "㉗邊界：29.5h 還不算落後")
        eq(sf(mk([("p%d.js" % i, [NOW143 - 1 * H]) for i in range(20)]))[0], "ok",
           "㉗邊界：跟著動的檔剛好 20 個＝過")
        eq(sf(mk([("p%d.js" % i, [NOW143 - 1 * H]) for i in range(19)]))[0], "bad",
           "㉗邊界：跟著動的檔 19 個＝不過")
        # 窗口是「距最新一局」多久，所以素材要相對 mx（這裡 mx＝1 小時前）算，不是相對現在
        eq(sf(mk([("p0.js", [NOW143 - 1 * H])]
                 + [("q%d.js" % i, [NOW143 - (1 + 24.1) * H]) for i in range(29)]))[0], "bad",
           "㉗窗口邊界：距最新一局 24.1 小時的檔不算在動（29 個也救不了）")
        eq(sf(mk([("p0.js", [NOW143 - 1 * H])]
                 + [("q%d.js" % i, [NOW143 - (1 + 23.9) * H]) for i in range(29)]))[0], "ok",
           "㉗窗口邊界：距最新一局 23.9 小時的檔算在動")
        # 分桶邊界
        bk = uh.sqf_buckets([NOW143 - 23.9 * H, NOW143 - 24.1 * H, NOW143 - 71.9 * H,
                             NOW143 - 72.1 * H, NOW143 - 167.9 * H, NOW143 - 168.1 * H,
                             NOW143 - 719.9 * H, NOW143 - 720.1 * H, 0], NOW143)
        eq((bk["<24h"], bk["<72h"], bk["<7d"], bk["<30d"], bk[">=30d"], bk["沒有對局"]),
           (1, 2, 2, 2, 1, 1), "㉗分桶邊界 24／72／168／720 小時各自落在對的桶")
        # 那一行印的分桶（#163）：互斥區間、六桶全印、相加＝檔數。
        # 舊格式「24h N／72h M／>=30d K」讀起來像累計、又漏印 3~7 天／7~30 天兩桶 ⇒ 下面三條舊版都紅。
        import re as _re
        mixed = mk([("a%d.js" % i, [NOW143 - 1 * H]) for i in range(20)]
                   + [("b%d.js" % i, [NOW143 - 30 * H]) for i in range(2)]
                   + [("c%d.js" % i, [NOW143 - 100 * H]) for i in range(3)]
                   + [("d%d.js" % i, [NOW143 - 300 * H]) for i in range(4)]
                   + [("e%d.js" % i, [NOW143 - 1000 * H]) for i in range(5)]
                   + [("f0.js", [])])
        st, line, bad = sf(mixed)
        got = _re.findall(r"(<24h|24~72h|3~7天|7~30天|≥30天|沒有對局) (\d+)", line.split("距現在：")[-1])
        eq([k for k, _ in got], ["<24h", "24~72h", "3~7天", "7~30天", "≥30天", "沒有對局"],
           "㉗那一行六個分桶照順序全印（不再漏 3~7 天／7~30 天）")
        eq([int(v) for _, v in got], [20, 2, 3, 4, 5, 1], "㉗那一行每一桶的數字＝互斥區間的檔數")
        eq(sum(int(v) for _, v in got), 35, "㉗那一行分桶相加＝檔數 35（不是累計、沒有漏桶）")
        eq(("跟著動 20" in line, st), (True, "ok"), "㉗對照：同一份素材「跟著動」仍是距最新一局 24h 內的 20 個")
        # 讀不到的檔算 0 而不是炸掉
        eq(uh.sqf_scan([_os.path.join(mk([]), "不存在.js")], True), {"不存在.js": 0},
           "㉗讀不到的檔算 0（不要讓整份健檢被一個壞檔打斷）")
        eq(uh.sqf_ts(0), "-", "㉗沒有 t 印「-」")
    finally:
        for d in _dirs:
            _sh.rmtree(d, ignore_errors=True)
SQF_SUITE(uh, eq)

# ══ ㉙ 同一天少局（2026-09-17 #168；突變驗收 autopilot/_m168_ctrl.py 會把 DC_SUITE 整段抽出去打改壞的模組）══
# 逐聯賽落後只比「有哪些比賽日」，某一天少幾局看不到（#167 回放：CBLOL 08-15 缺兩局 16.5 天、LEC／LCS 09-12 缺四局 3.5 天）。
# 這次局數有人讀 ⇒ 兩側的去重、±1 天合併、48h 寬限、我們側多收 slack（#171 起 5h）、留給逐聯賽落後叫的那幾天，每一條都配「拿掉就翻面」的對照。


def DC_SUITE(M, eq):
    import contextlib as _cl
    import datetime as _dt
    import io as _io
    import json as _json
    import os as _os
    import shutil as _sh
    import sys as _sys
    import tempfile as _tf
    import types as _ty

    NOW = _dt.datetime(2026, 9, 16, 8, 0)          # UTC；since 09-02、48h 那一刀 09-14 08:00、落後寬限 09-16 02:00
    dirs = []
    # 欄序刻意打亂、值按欄名擺（#139：按位置填會讓硬編偏移「剛好」過關）
    cols = ["patch", "game", "red_teamname", "participantid", "league", "date", "blue_teamname"]

    def mk(games, broken=False):
        """games＝[(date, league, 藍, 紅, 局號)] → 假 repo 根目錄；年度檔一局 6 列（跟真的一樣）。"""
        r = _tf.mkdtemp(prefix="uh_dc_")
        dirs.append(r)
        _os.makedirs(_os.path.join(r, "data"))
        p = _os.path.join(r, "data", "data_2026.js")
        if broken:
            _io.open(p, "w", encoding="utf-8").write('window.LOL_DATA={"tabs":{"RAW_DATA":[["date"')
            return r
        raw = [list(cols)]
        for d, lg, b, rd, g in games:
            for pid in (1, 2, 3, 4, 5, 100):
                cell = {"date": d, "league": lg, "blue_teamname": b, "red_teamname": rd,
                        "game": g, "participantid": pid, "patch": "26.18"}
                raw.append([cell[c] for c in cols])
        _io.open(p, "w", encoding="utf-8").write(
            "window.LOL_DATA=" + _json.dumps({"fetched_at": "2026-09-16 07:00", "tabs": {"RAW_DATA": raw}},
                                             ensure_ascii=False) + ";")
        return r

    def dp(r):
        return [_os.path.join(r, "data", "data_2026.js")]

    def wk(rows, filter_since=True):
        """rows＝[(OverviewPage, 開賽, 隊1, 隊2, 局號)]；局號給 None ⇒ 模擬舊出口只有 ov／dt。"""
        def fetch(since, timeout=90):
            out = []
            for ov, t, a, b, g in rows:
                if filter_since and t[:10] < since:
                    continue
                out.append({"ov": ov, "dt": t} if g is None else {"ov": ov, "dt": t, "t1": a, "t2": b, "g": g})
            return out
        return fetch

    def DC(r, fetch, **kw):
        try:
            return M.daycount_problems(NOW, dp(r) if isinstance(r, str) else r, fetch=fetch, **kw)
        except Exception as e:
            return "RAISED", ["%s: %s" % (type(e).__name__, e)]

    LCS = "LCS/2026 Season/Championship"
    try:
        # ① 基本正例：09-12 SR vs C9 三局我們一局都沒有（09-13 有）⇒ 報、指名、異常行
        W1 = wk([(LCS, "2026-09-12 20:00:00", "SR", "C9", "1"), (LCS, "2026-09-12 20:50:00", "SR", "C9", "2"),
                 (LCS, "2026-09-12 21:40:00", "SR", "C9", "3"), (LCS, "2026-09-13 20:00:00", "TL", "FLY", "1")])
        r1 = mk([("2026-09-13 20:01:10", "LCS", "TL", "FLY", 1)])
        st, ms = DC(r1, W1)
        eq(st, "bad", "㉙① 某一天少三局 ⇒ bad")
        eq(any("LCS 2026-09-12 少 3 局（wiki 3、我們 0；最早一局開賽 84 小時前）" in m for m in ms), True,
           "㉙① 訊息指名聯賽／日期／少幾局／wiki 與我們各幾局／最早一局幾小時前（得到 %r）" % (ms,))
        eq(sum(1 for m in ms if m.startswith("異常：")), 1, "㉙① 恰好一行「異常：」（main 靠它收進結論）")
        eq(sum(1 for m in ms if m.endswith("<< 異常")), 1, "㉙① 只指名少局的那一天（相鄰 09-13 局數對得上，不可以被合併牽連）")
        # ② 對照：三局都在 ⇒ ok、一行都不印
        r2 = mk([("2026-09-12 20:01:00", "LCS", "SR", "C9", 1), ("2026-09-12 20:51:00", "LCS", "SR", "C9", 2),
                 ("2026-09-12 21:41:00", "LCS", "SR", "C9", 3), ("2026-09-13 20:01:10", "LCS", "TL", "FLY", 1)])
        eq(DC(r2, W1), ("ok", []), "㉙② 對照：局數都對得上 ⇒ ok、不佔版面")
        # ③ 我們側去重：一局 6 列。wiki 5 局、我們 3 局（18 列）⇒ 仍要報（不去重會變成 18 > 5 而靜音）
        W3 = wk([(LCS, "2026-09-10 20:0%d:00" % i, "A", "B", str(i + 1)) for i in range(5)])
        r3 = mk([("2026-09-10 20:0%d:30" % i, "LCS", "A", "B", i + 1) for i in range(3)])
        eq(DC(r3, W3)[0], "bad", "㉙③ 我們側以局去重（一局 6 列）：wiki 5／我們 3 ⇒ 報")
        # ④ 我們比 wiki 多不報（PBFIX 人工補局）
        r4 = mk([("2026-09-10 20:0%d:30" % i, "LCS", "A", "B", i + 1) for i in range(5)] +
                [("2026-09-10 00:21:00", "LCS", "GEN", "DK", 1)])
        eq(DC(r4, W3), ("ok", []), "㉙④ 我們比 wiki 多（人工釘住的補局）⇒ 不報")
        # ⑤ wiki 側去重：同一局登錄兩次（LCP 08-13）⇒ 不報；同一分鐘但隊伍不同＝兩局 ⇒ 要報
        LCP = "LCP/2026 Season/Split 3"
        W5 = wk([(LCP, "2026-09-10 09:19:00", "DCG", "GAM", "1"), (LCP, "2026-09-10 09:19:00", "DCG", "GAM", "1"),
                 (LCP, "2026-09-10 10:26:00", "DCG", "GAM", "2"), (LCP, "2026-09-10 10:26:00", "DCG", "GAM", "2")])
        r5 = mk([("2026-09-10 09:20:00", "LCP", "DCG", "GAM", 1), ("2026-09-10 10:27:00", "LCP", "DCG", "GAM", 2)])
        eq(DC(r5, W5), ("ok", []), "㉙⑤ wiki 把同一局登錄兩次 ⇒ 去重後對得上、不報")
        W5b = wk([(LCP, "2026-09-10 09:00:00", "DCG", "GAM", "1"), (LCP, "2026-09-10 09:00:00", "CFO", "TSW", "1")])
        r5b = mk([("2026-09-10 09:01:00", "LCP", "DCG", "GAM", 1)])
        eq(DC(r5b, W5b)[0], "bad", "㉙⑤ 同一分鐘兩個不同系列＝兩局（去重鍵要含隊伍）⇒ 少一局要報")
        # ⑥ 舊出口只有 ov／dt（缺 t1／t2／g）⇒ 不丟例外，退成用開賽分鐘去重
        W6 = wk([(LCS, "2026-09-10 20:00:00", None, None, None), (LCS, "2026-09-10 20:00:00", None, None, None),
                 (LCS, "2026-09-10 21:00:00", None, None, None)])
        eq(DC(r3, W6)[0] in ("ok", "bad"), True, "㉙⑥ 缺欄的回應不丟例外")
        eq(DC(mk([("2026-09-10 20:00:30", "LCS", "A", "B", 1)]), W6)[1][:1],
           ["  LCS 2026-09-10 少 1 局（wiki 2、我們 1；最早一局開賽 132 小時前）  << 異常"],
           "㉙⑥ 缺欄時用開賽分鐘去重：同一分鐘兩筆算一局")
        # ⑦ 48h 寬限：開賽 46 小時前少一局 ⇒ 還不報；寬限改 0 ⇒ 報（證明寬限真的在作用）
        W7 = wk([(LCS, "2026-09-14 10:00:00", "A", "B", "1"), (LCS, "2026-09-14 11:00:00", "A", "B", "2"),
                 (LCS, "2026-09-15 10:00:00", "C", "D", "1")])
        r7 = mk([("2026-09-14 10:00:30", "LCS", "A", "B", 1), ("2026-09-15 10:00:30", "LCS", "C", "D", 1)])
        eq(DC(r7, W7), ("ok", []), "㉙⑦ 開賽未滿 48 小時的少局不報（OE 當天延遲是常態）")
        eq(DC(r7, W7, grace_h=0)[0], "bad", "㉙⑦ 正控制：寬限改 0 ⇒ 同一份資料報")
        # ⑧ 我們側多收 slack：同一局 wiki 07:58（剛好在那一刀前）、我們 08:03（刀後）⇒ 不報；多收改 0 ⇒ 誤報
        W8 = wk([(LCS, "2026-09-14 07:58:00", "A", "B", "1")])
        r8 = mk([("2026-09-14 08:03:00", "LCS", "A", "B", 1)])
        eq(DC(r8, W8), ("ok", []), "㉙⑧ 兩邊開賽時間跨在 48h 那一刀上 ⇒ 我們側多收 slack 吸掉、不誤報")
        eq(DC(r8, W8, slack_h=0)[0], "bad", "㉙⑧ 正控制：多收改 0 ⇒ 同一份資料誤報（證明 slack 在作用）")
        # ⑨ ±1 天合併：wiki 09-10 23:50、我們 09-11 00:05（跨午夜）⇒ 不報
        W9 = wk([(LCS, "2026-09-10 23:50:00", "A", "B", "1")])
        r9 = mk([("2026-09-11 00:05:00", "LCS", "A", "B", 1)])
        eq(DC(r9, W9), ("ok", []), "㉙⑨ 開賽時間跨午夜掉到隔天 ⇒ 相鄰天合併後對得上、不報")
        # ⑩ 視窗：伺服器回了 since 之前的局（08-15，視窗 30 天 ⇒ since 08-17）⇒ 不算；六聯賽以外（PCS）⇒ 不算
        W10 = wk([(LCS, "2026-08-15 20:00:00", "A", "B", "1"), ("PCS/2026 Season/Summer", "2026-09-10 10:00:00", "X", "Y", "1")],
                 filter_since=False)
        eq(DC(mk([]), W10), ("ok", []), "㉙⑩ 視窗外的舊局、非一級聯賽都不算（不誤報）")
        eq(DC(mk([]), W10, window_d=40)[0], "bad", "㉙⑩ 正控制：視窗拉到 40 天 ⇒ 同一局報（證明擋掉它的是 since）")
        # ⑪ 留給逐聯賽落後叫：我們最後 LPL 09-05、wiki 之後還有 3 天 ⇒ 這裡不叫（逐聯賽落後會叫）
        LPL = "LPL/2026 Season/Split 3"
        W11 = wk([(LPL, "2026-09-05 09:00:00", "A", "B", "1"), (LPL, "2026-09-08 09:00:00", "A", "B", "1"),
                  (LPL, "2026-09-09 09:00:00", "C", "D", "1"), (LPL, "2026-09-10 09:00:00", "E", "F", "1")])
        r11 = mk([("2026-09-05 09:00:30", "LPL", "A", "B", 1)])
        eq(DC(r11, W11), ("ok", []), "㉙⑪ 落後 3 個比賽日的那幾天留給逐聯賽落後、這裡不重複叫")
        eq(M.lag_problems(NOW, dp(r11), fetch=W11)[0], "bad", "㉙⑪ 前提：同一份資料逐聯賽落後確實會叫")
        # ⑫ 只落後 1 個比賽日、但已經超過 48h（逐聯賽落後門檻 2 不會叫）⇒ 歸這裡叫
        W12 = wk([(LPL, "2026-09-05 09:00:00", "A", "B", "1"), (LPL, "2026-09-10 09:00:00", "E", "F", "1"),
                  (LPL, "2026-09-16 03:00:00", "G", "H", "1")])     # 5 小時前那局在落後寬限 6h 內，不算落後
        st12, ms12 = DC(r11, W12)
        eq(st12, "bad", "㉙⑫ 只落後 1 天但已 >48h ⇒ 這裡叫")
        eq(any("LPL 2026-09-10 少 1 局" in m for m in ms12), True, "㉙⑫ 指名 LPL 09-10")
        eq(M.lag_problems(NOW, dp(r11), fetch=W12)[0], "ok", "㉙⑫ 前提：同一份資料逐聯賽落後不會叫（兩條不是都啞）")
        # ⑯ 視窗 30 天（#169）：CBLOL 08-15 缺了 16.5 天，14 天視窗會在它還缺著時滑出去、之後照印 ✓
        eq(M.DAYCOUNT_WINDOW_D, 30, "㉙⑯ 同一天少局的視窗 30 天（不借逐聯賽落後的 14 天）")
        W16 = wk([(LCS, "2026-08-28 20:00:00", "A", "B", "1"), (LCS, "2026-08-28 20:50:00", "A", "B", "2"),
                  (LCS, "2026-09-13 20:00:00", "C", "D", "1")])
        r16 = mk([("2026-08-28 20:00:30", "LCS", "A", "B", 1), ("2026-09-13 20:00:30", "LCS", "C", "D", 1)])
        st16, ms16 = DC(r16, W16)
        eq((st16, any("LCS 2026-08-28 少 1 局" in m for m in ms16)), ("bad", True),
           "㉙⑯ 19 天前少一局 ⇒ 預設視窗照報（得到 %r）" % (ms16,))
        eq(DC(r16, W16, window_d=14), ("ok", []), "㉙⑯ 正控制：同一份資料視窗 14 天 ⇒ 滑出去、不報")
        # ⑰ 兩個視窗不同時「留給逐聯賽落後」要照它自己的 14 天算：我們最後 LCS 08-27（20 天前），
        #    wiki 08-29 兩局（18 天前）＋09-13 一局 ⇒ 30 天內落後 2 天，但逐聯賽落後只看得到 09-13 那 1 天（不叫）
        W17 = wk([(LCS, "2026-08-27 20:00:00", "A", "B", "1"), (LCS, "2026-08-29 20:00:00", "C", "D", "1"),
                  (LCS, "2026-08-29 20:50:00", "C", "D", "2"), (LCS, "2026-09-13 20:00:00", "E", "F", "1")])
        r17 = mk([("2026-08-27 20:00:30", "LCS", "A", "B", 1)])
        eq(M.lag_problems(NOW, dp(r17), fetch=W17)[0], "ok", "㉙⑰ 前提：逐聯賽落後（14 天）只看到 1 天、不叫")
        st17, ms17 = DC(r17, W17)
        eq((st17, any("LCS 2026-08-29 少 2 局" in m for m in ms17), any("LCS 2026-09-13 少 1 局" in m for m in ms17)),
           ("bad", True, True), "㉙⑰ 兩條不可以都啞：逐聯賽落後不叫 ⇒ 這裡把 08-29／09-13 都叫出來（得到 %r）" % (ms17,))
        # ⑱ 停擺：逐聯賽落後會叫（14 天內落後 3 天）⇒ 我們最後比賽日之後**整段**讓給它，連 14 天以前的 08-29 也不重複叫
        W18 = wk([(LPL, "2026-08-27 09:00:00", "A", "B", "1"), (LPL, "2026-08-29 09:00:00", "C", "D", "1"),
                  (LPL, "2026-09-05 09:00:00", "E", "F", "1"), (LPL, "2026-09-08 09:00:00", "G", "H", "1"),
                  (LPL, "2026-09-10 09:00:00", "I", "J", "1")])
        r18 = mk([("2026-08-27 09:00:30", "LPL", "A", "B", 1)])
        eq(M.lag_problems(NOW, dp(r18), fetch=W18)[0], "bad", "㉙⑱ 前提：逐聯賽落後會叫")
        eq(DC(r18, W18), ("ok", []), "㉙⑱ 停擺整段讓給逐聯賽落後：14 天以前的 08-29 也不重複叫")
        # ⑳ ±1 天合併時相鄰天兩側同一刀（#170）。48h 那一刀 09-14 08:00、我們那一刀 09-14 13:00（slack 5h；#170 當時是 3h＝11:00）。
        #    重現 08-19 00:25 那班：當天真的少 2 局，隔天 3 局落在兩刀之間（我們收了、wiki 48h 還沒收）⇒ #168 寫法 5+1 ≤ 3+4 抵掉
        W20 = wk([(LCS, "2026-09-13 10:00:00", "A", "B", "1"), (LCS, "2026-09-13 11:00:00", "A", "B", "2"),
                  (LCS, "2026-09-13 12:00:00", "A", "B", "3"), (LCS, "2026-09-13 13:00:00", "C", "D", "1"),
                  (LCS, "2026-09-13 14:00:00", "C", "D", "2"), (LCS, "2026-09-14 07:00:00", "E", "F", "1"),
                  (LCS, "2026-09-14 08:30:00", "G", "H", "1"), (LCS, "2026-09-14 09:30:00", "G", "H", "2"),
                  (LCS, "2026-09-14 10:30:00", "G", "H", "3")])
        next4 = [("2026-09-14 07:00:30", "LCS", "E", "F", 1), ("2026-09-14 08:30:30", "LCS", "G", "H", 1),
                 ("2026-09-14 09:30:30", "LCS", "G", "H", 2), ("2026-09-14 10:30:30", "LCS", "G", "H", 3)]
        r20 = mk([("2026-09-13 1%d:00:30" % i, "LCS", "A", "B", i + 1) for i in range(3)] + next4)
        st20, ms20 = DC(r20, W20)
        eq((st20, any("LCS 2026-09-13 少 2 局（wiki 5、我們 3；最早一局開賽 70 小時前）" in m for m in ms20),
            sum(1 for m in ms20 if m.endswith("<< 異常"))), ("bad", True, 1),
           "㉙⑳ 相鄰天 slack 收進來的局不可以抵掉當天真的少局（得到 %r）" % (ms20,))
        r20b = mk([("2026-09-13 1%d:00:30" % i, "LCS", "A", "B", i + 1) for i in range(3)] +
                  [("2026-09-13 13:00:30", "LCS", "C", "D", 1), ("2026-09-13 14:00:30", "LCS", "C", "D", 2)] + next4)
        eq(DC(r20b, W20), ("ok", []), "㉙⑳ 對照：當天 5 局都在 ⇒ ok（上一條紅的只是那 2 局）")
        #    當天的少局仍照 48h 寬限算：wiki 09-14 00:05 那局我們掛到前一天 23:55（跨午夜）、09:00 那局開賽 47h 我們還沒有
        #    ⇒ 不報（09:00 那局在寬限內，不可以因為合併改用我們那一刀就被算成少局）
        W20c = wk([(LCS, "2026-09-14 00:05:00", "A", "B", "1"), (LCS, "2026-09-14 09:00:00", "C", "D", "1")])
        eq(DC(mk([("2026-09-13 23:55:30", "LCS", "A", "B", 1)]), W20c), ("ok", []),
           "㉙⑳ 跨午夜＋當天還在寬限內的一局 ⇒ 合併後不報")
        st20c, ms20c = DC(mk([]), W20c)
        eq((st20c, any("LCS 2026-09-14 少 1 局（wiki 1、我們 0；" in m for m in ms20c)), ("bad", True),
           "㉙⑳ 正控制：前一天沒有那局可抵 ⇒ 報少 1 局（寬限內那局不算，得到 %r）" % (ms20c,))
        # ㉑ 補檔局的假時鐘（#171）：fetch_fill 把 gol.gg 的局排成 min(9+3×系列序+局序, 23):局序×7:00，會比 wiki 晚好幾小時。
        #    實例 08-16 22:00 那班：LPL 08-14 JDG vs AL G3 我們 17:14:00、wiki 13:29（晚 3h45m）⇒ slack 3h 時誤報 45 分鐘。
        #    這裡用理論最大值那一級（晚 4h03m，LCK 09-13 第 1 系列 G4 的假時鐘差）：wiki 07:58（剛好在 48h 那一刀前）、我們 12:01:00。
        eq(M.DAYCOUNT_SLACK_H, 5, "㉙㉑ slack 5 小時（補檔假時鐘最多晚 4.03h，#171 量的）")
        LPLs = "LPL/2026 Season/Split 3"
        W21 = wk([(LPLs, "2026-09-14 07:58:00", "JDG", "AL", "3")])
        r21 = mk([("2026-09-14 12:01:00", "LPL", "JDG", "AL", 3)])
        eq(DC(r21, W21), ("ok", []), "㉙㉑ 補檔局假時鐘晚 4h03m ⇒ 預設 slack 吸掉、不誤報")
        st21, ms21 = DC(r21, W21, slack_h=4)
        eq((st21, any("LPL 2026-09-14 少 1 局（wiki 1、我們 0；" in m for m in ms21)), ("bad", True),
           "㉙㉑ 正控制：slack 4h ⇒ 同一份資料誤報（證明 4 不夠、擋下它的是 5；得到 %r）" % (ms21,))
        eq(DC(mk([]), W21)[0], "bad", "㉙㉑ 反例：那一局我們真的沒有 ⇒ 照報（slack 只放寬時間、不會把缺局吞掉）")
        # ⑬ 降級：wiki 查不到／回空／撞上限、年度檔讀不懂 ⇒ skip；檔不存在 ⇒ 當 0 局照報
        def boom(since, timeout=90):
            raise IOError("HTTP Error 503")
        s, m = DC(r1, boom)
        eq((s, any("查不到 Leaguepedia" in x for x in m)), ("skip", True), "㉙⑬ wiki 丟例外 ⇒ skip 並講原因")
        eq(DC(r1, lambda since, timeout=90: [])[0], "skip", "㉙⑬ wiki 回空陣列 ⇒ skip（不可當成沒少局）")
        full = [{"ov": "PCS/2026 Season/Summer", "dt": "2026-09-10 10:00:00"}] * M.LAG_LIMIT
        s, m = DC(r1, lambda since, timeout=90: full)
        eq((s, any("撞到上限" in x for x in m)), ("skip", True), "㉙⑬ 回滿 LAG_LIMIT 列 ⇒ skip（最新的局可能被截掉）")
        eq(DC(r1, lambda since, timeout=90: full[1:])[0], "ok", "㉙⑬ 對照：少一列就不算撞上限")
        eq(M.wiki_days("2026-09-02", fetch=lambda since: full)[0], False,
           "㉙⑬ 逐聯賽落後的 wiki_days 也把撞上限當查不到（不然被截掉的最新局會被讀成落後）")
        eq(M.wiki_days("2026-09-02", fetch=lambda since: full[1:])[0], True, "㉙⑬ 對照：wiki_days 少一列照常")
        s, m = DC(mk([], broken=True), W1)
        eq((s, any("讀不懂我們的年度檔 data_2026.js" in x for x in m)), ("skip", True),
           "㉙⑬ 年度檔寫到一半 ⇒ skip、點名檔案（不丟例外）")
        ghost = _os.path.join(mk([]), "data", "data_2099.js")
        eq(DC([ghost], W3)[0], "bad", "㉙⑬ 年度檔不存在＝我們 0 局 ⇒ 照報（不是略過；W3 只有一個比賽日，不會整段留給逐聯賽落後）")
        eq(DC([ghost], W1), ("ok", []), "㉙⑬ 年度檔不存在、wiki 有 2 個比賽日 ⇒ 整段留給逐聯賽落後叫（這裡不重複）")
        eq(DC([dp(r2)[0], ghost], W1), ("ok", []), "㉙⑬ 一串路徑：讀得到的那個有局 ⇒ 合併後對得上")

        # ⑭ main() 端到端：假 repo＋假時鐘＋假出口（記次數）
        real = (M.ROOT, M.wiki_rows, M.datetime, M.LOG, M.CONSOLE, M.BASE, M.live_dup, list(_sys.argv))
        CLOCK = [NOW]

        class _T(_dt.datetime):
            @classmethod
            def utcnow(cls):
                return CLOCK[0]
        shim = _ty.ModuleType("datetime_shim_dc")
        for k in dir(_dt):
            if not k.startswith("__"):
                setattr(shim, k, getattr(_dt, k))
        shim.datetime = _T
        tmp = _tf.mkdtemp(prefix="uh_dc_main_")
        dirs.append(tmp)
        _io.open(_os.path.join(tmp, "log.txt"), "w", encoding="utf-8").write(
            "==== run_update %s（並行 4）====\n---- fetch_x（1.0s，exit 0）----\n守門通過\n   1111111..2222222  main -> main\n"
            % _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))

        def run_main(root, fetch, extra=()):
            calls = []

            def spy(since, timeout=90):
                calls.append(since)
                return fetch(since)
            M.ROOT, M.wiki_rows, M.datetime = root, spy, shim
            M.LOG, M.CONSOLE, M.BASE = (_os.path.join(tmp, "log.txt"), _os.path.join(tmp, "console.txt"),
                                        _os.path.join(tmp, "base.json"))
            M.live_dup = lambda timeout=None: (0, "")
            _sys.argv = ["update_health.py", "--no-save", "--no-live", "--no-soloqfresh"] + list(extra)
            buf = _io.StringIO()
            try:
                with _cl.redirect_stdout(buf):
                    rc = M.main()
            except Exception as e:
                rc = "RAISED %s: %s" % (type(e).__name__, e)
            finally:
                (M.ROOT, M.wiki_rows, M.datetime, M.LOG, M.CONSOLE, M.BASE, M.live_dup) = real[:7]
                _sys.argv = list(real[7])
            out = buf.getvalue()
            line = [l.strip() for l in out.splitlines() if l.strip().startswith("同一天少局")]
            concl = [l for l in out.splitlines() if l.startswith("結論：")]
            return rc, out, (line[0] if line else None), (concl[0] if concl else ""), calls

        rc, out, line, concl, calls = run_main(r1, W1)
        eq(isinstance(rc, int), True, "㉙⑭ main() 跑完沒有例外（得到 %r）" % (rc,))
        eq(line, "同一天少局（近 30 天／開賽滿 48h／wiki 比我們多才算）：⚠ 有少局", "㉙⑭ main 印出同一天少局那行（⚠）")
        eq("LCS 2026-09-12 少 3 局" in concl, True, "㉙⑭ 少局收進結論（得到 %r）" % concl)
        # ⚠ 不斷言「離開碼 1」：這個假 repo 只有 data/，其他項一律「讀不到」⇒ 離開碼恆為 1、沒有鑑別力
        #   （#168 突變 N1「少局沒收進結論」時那條照樣綠＝假綠）。收進結論由上一條的結論字串證明。
        eq(len(calls), 1, "㉙⑭ 逐聯賽落後與同一天少局共用一個 wiki 請求（得到 %d 次）" % len(calls))
        eq(calls[:1], ["2026-08-17"], "㉙⑭ 共用的那個請求用兩個視窗裡較早的 since（30 天前；14 天會讓少局那項缺資料）")
        rc, out, line, concl, calls = run_main(r2, W1)
        eq((line or "").endswith("✓ 逐日局數都對得上"), True, "㉙⑭ 對照：局數都在 ⇒ ✓")
        eq("少 " in concl, False, "㉙⑭ 對照：結論沒有少局")
        rc, out, line, concl, calls = run_main(r1, W1, ["--no-lag"])
        eq(line, "同一天少局：（--no-lag 跳過）", "㉙⑭ --no-lag 一起跳過同一天少局")
        eq((len(calls), "少 " in concl), (0, False), "㉙⑭ --no-lag ⇒ 一個請求都不發、結論沒有少局")
        rc, out, line, concl, calls = run_main(r1, boom)
        eq((isinstance(rc, int), (line or "").endswith("略過（原因見下一行）"), len(calls)), (True, True, 1),
           "㉙⑭ wiki 掛掉 ⇒ main 照樣出結論、兩項都略過、失敗也只打一次（得到 rc=%r line=%r calls=%d）"
           % (rc, line, len(calls)))
        # ⑲ 跨年（#169）：2027-01-20 時逐聯賽落後的 14 天只碰 2027，同一天少局的 30 天要連 2026 的檔一起讀
        #    ——拿錯那串，12-28 那局在 data_2026.js 裡、卻會被讀成「我們 0 局」天天誤報到 1 月底。
        ry = _tf.mkdtemp(prefix="uh_dc_year_")
        dirs.append(ry)
        _os.makedirs(_os.path.join(ry, "data"))
        for yr, games in ((2026, [("2026-12-28 10:00:30", "LCK", "A", "B", 1)]),
                          (2027, [("2027-01-15 10:00:30", "LCK", "C", "D", 1)])):
            raw = [list(cols)]
            for d, lg, b, rd, g in games:
                for pid in (1, 2, 3, 4, 5, 100):
                    cell = {"date": d, "league": lg, "blue_teamname": b, "red_teamname": rd,
                            "game": g, "participantid": pid, "patch": "26.18"}
                    raw.append([cell[c] for c in cols])
            _io.open(_os.path.join(ry, "data", "data_%d.js" % yr), "w", encoding="utf-8").write(
                "window.LOL_DATA=" + _json.dumps({"fetched_at": "x", "tabs": {"RAW_DATA": raw}}) + ";")
        LCK = "LCK/2027 Season/Cup"
        W19 = wk([(LCK, "2026-12-28 10:00:00", "A", "B", "1"), (LCK, "2027-01-15 10:00:00", "C", "D", "1")])
        CLOCK[0] = _dt.datetime(2027, 1, 20, 8, 0)
        try:
            rc, out, line, concl, calls = run_main(ry, W19)
        finally:
            CLOCK[0] = NOW
        eq((line or "").endswith("✓ 逐日局數都對得上"), True,
           "㉙⑲ 跨年：少局那項讀到 data_2026.js 的 12-28 ⇒ ✓（得到 %r；%r）" % (line, concl))
        eq(calls[:1], ["2026-12-21"], "㉙⑲ 跨年時請求的 since 也是 30 天前（得到 %r）" % (calls,))
        eq(M.daycount_problems(_dt.datetime(2027, 1, 20, 8, 0), [_os.path.join(ry, "data", "data_2027.js")],
                               fetch=W19)[0], "bad",
           "㉙⑲ 正控制：同一份資料只給 data_2027.js ⇒ 12-28 那局被讀成我們 0 局（證明上一條靠的是讀對檔）")
    finally:
        for d in dirs:
            _sh.rmtree(d, ignore_errors=True)
# ══ ㉙ 結束（_m168_ctrl.py 抽取到這一行為止）══


DC_SUITE(uh, eq)

# ── ㉚ 逐選手數據覆蓋哨兵（2026-09-17 #176）：列數／日期量「有幾列」，這一組擋「欄位被靜靜洗空」──
# 病灶（#174）：80fabac2 把早年開賽時間改成合成時間 ⇒ merge_stats 的配對鍵含時分、整批落空 ⇒
# data_2013 的 blue_kills 5818 列 → 0，列數一列不少、日期沒倒退 ⇒ 健檢 46 天都印「✓ 沒有異常」。
_H30 = ["league", "date", "blue_kills", "red_kills", "blue_deaths"]
_R30 = [_H30,
        ["LCK", "2013-05-01", 3, 0, 1],        # 0 殺也算有值
        ["LCK", "2013-05-01", "", None, 2],    # 空字串／None 不算；blue_deaths 不在量測欄
        ["LCK", "2013-05-02", 5],              # 短列（red_kills 那格根本不存在）不炸
        ["LCK", "2013-05-02", "7", "0", 4]]    # 字串數字也算
eq(uh.stat_cells(_R30), 5, "㉚stat_cells：0 與字串數字算有值、空字串／None／短列不算")
eq(uh.stat_cells([["league", "date"], ["LCK", "2013-05-01"]]), 0,
   "㉚stat_cells：表頭沒有 kills 欄＝0（欄被白名單拿掉也要被高水位抓到，不是 None）")
eq(uh.stat_cells([_H30]), 0, "㉚stat_cells：只有表頭＝0")
eq(uh.stat_cells(_R30, cols=("blue_deaths",)), 3, "㉚stat_cells 正控制：換欄位數字會跟著動（不是寫死 kills）")

_l, _b = uh.stats_problems({"data_2013.js": 11042, "data_2018.js": 47580},
                           {"data_2013.js": 11042, "data_2018.js": 47580},
                           {"data_2013.js": 8943, "data_2018.js": 23791})
eq(_b, [], "㉚持平：沒有異常")
eq(_l, "逐選手數據（kills 有值格數，高水位）：✓ 2 個年度檔都沒倒退；有值率未滿：2013 61.7%",
   "㉚持平：只列沒滿的年份（2018 滿了不列）")
_l, _b = uh.stats_problems({"data_2013.js": 11042}, {"data_2013.js": 11041}, {"data_2013.js": 8943})
eq(_b, ["data_2013.js 逐選手 kills 有值格數倒退（基準 11042 → 現在 11041，少 1 格）"], "㉚少一格就報（門檻 0，見原始碼註解的歷史實測）")
eq(_l.startswith("逐選手數據（kills 有值格數，高水位）：⚠ 1 個年度檔倒退"), True, "㉚倒退時那一行也是 ⚠")
_l, _b = uh.stats_problems({"data_2013.js": 5818}, {"data_2013.js": 0}, {"data_2013.js": 8943})
eq(len(_b) == 1 and "5818 → 現在 0" in _b[0], True, "㉚#174 原案：5818 → 0 一定報")
eq(uh.stats_problems({"data_2013.js": 11042}, {"data_2013.js": 11043})[1], [], "㉚變多：不報")
eq(uh.stats_problems({"data_2013.js": 11042}, {"data_2013.js": None})[1], [],
   "㉚讀不到：這裡不報（data_counts 已報讀不到，不重複）")
eq(uh.stats_problems({"data_2013.js": 11042}, {"data_2014.js": 16356})[1], [],
   "㉚基準有、這次沒這個檔：這裡不報（資料量那段報不見了）")
eq(uh.stats_problems({}, {"data_2027.js": 0})[1], [], "㉚新年度檔（基準沒有）：不報")
eq(uh.stats_problems({}, {})[0], "逐選手數據：讀不到任何年度檔", "㉚一個都讀不到：講出來")
eq(uh.stats_problems({}, {"data_2026.js": 33288}, {"data_2026.js": 16652})[0].endswith("2026 99.9%"), True,
   "㉚99.96% 無條件捨去成 99.9%（四捨五入會印 100.0% 跟「沒滿才列」矛盾）")
eq("有值率" in uh.stats_problems({}, {"data_2018.js": 47580}, {"data_2018.js": 23791})[0], False,
   "㉚滿的年份不列有值率")
eq("有值率" in uh.stats_problems({}, {"data_2018.js": 47580})[0], False, "㉚沒給列數就不算有值率（不炸）")

eq(uh.merge_stat_cells({"data_2013.js": 11042}, {"data_2013.js": 0}), {"data_2013.js": 11042}, "㉚倒退不寫回基準")
eq(uh.merge_stat_cells({"data_2013.js": 11042}, {"data_2013.js": 0}, accept=True), {"data_2013.js": 0},
   "㉚--accept 才認可倒退")
eq(uh.merge_stat_cells({"data_2013.js": 11042}, {"data_2013.js": 11050}), {"data_2013.js": 11050}, "㉚變多照常更新")
eq(uh.merge_stat_cells({"data_2013.js": 11042}, {"data_2013.js": None}), {"data_2013.js": 11042},
   "㉚讀不到別把舊值蓋掉")
eq(uh.merge_stat_cells({"x": 1}, {"data_2027.js": 0}), {"x": 1, "data_2027.js": 0}, "㉚新項目寫進、舊項目保留")

# ㉚ 真實資料：出參涵蓋每一年、不影響列數；格數不超過 2×資料列（兩側各一格）；自己比自己沒有異常。
# 刻意**不**斷言某一年的格數（#93：測試不可以把正本當下的狀態當成不變的前提）。
_sc30 = {}
eq(uh.data_counts(None, _sc30), dc, "㉚真實：帶 stats_out 不影響列數（跟 ⑦ 那次一樣）")
eq(sorted(_sc30), years, "㉚真實：stats_out 涵蓋全部年份")
eq(all(isinstance(_sc30.get(y), int) and 0 <= _sc30[y] <= 2 * (dc[y] - 1) for y in years), True,
   "㉚真實：每年都是整數、不超過 2×資料列")
eq(uh.stats_problems(_sc30, _sc30, dc)[1], [], "㉚真實：現況對現況沒有異常")

# ㉚ 端到端：main() 真的把哨兵接進結論與基準（純函式對了、接線斷了一樣沒人知道）。
# 假 repo 用 seed_clean_repo 種齊，另加一份有 kills 欄的 data_2013.js；**只有沙盒才有的證據**＝基準裡 data_2013.js 的格數 6。
_real30 = (uh.ROOT, uh.BASE, uh.LOG, uh.CONSOLE, sys.argv)
_box30 = tempfile.mkdtemp(prefix="uh_stats_e2e_")
_outs30 = []


def _w2013(cells):
    raw = [["league", "split", "date", "game", "patch", "blue_kills", "red_kills"]] + [
        ["LCK", "S", "2013-05-0%d" % (i + 1), "1", "3.5", b, r] for i, (b, r) in enumerate(cells)]
    io.open(os.path.join(_box30, "data", "data_2013.js"), "w", encoding="utf-8").write(
        "window.LOL_DATA=" + json.dumps({"tabs": {"RAW_DATA": raw}}) + ";")


def _main30(*flags):
    sys.argv = ["update_health.py", "--no-live", "--no-lag"] + list(flags)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = uh.main()
    out = buf.getvalue()
    _outs30.append(out)
    concl = [l for l in out.splitlines() if l.startswith("結論：")]
    line = [l.strip() for l in out.splitlines() if l.strip().startswith("逐選手數據")]
    return rc, (concl[0] if concl else ""), (line[0] if line else None), out


def _base30():
    return json.load(io.open(uh.BASE, encoding="utf-8"))


try:
    seed_clean_repo(_box30)
    _w2013([(3, 1), (0, 2), (4, 5)])                      # 6 格
    point_clean(_box30)
    uh.LOG = os.path.join(_box30, "update_log.txt")
    uh.CONSOLE = os.path.join(_box30, "update_console.txt")
    io.open(uh.LOG, "w", encoding="utf-8").write(
        "==== run_update %s（並行 4）====\n" % time.strftime("%Y-%m-%d %H:%M:%S")
        + "".join("---- %s（1.0s，exit 0）----\n" % n for n in SEED_STEPS)
        + "文本體檢：掃描 1 條字串 → 錯誤 0、提醒 0\n未審定的可疑同名 0\n守門通過\n   1111111..2222222  main -> main\n")
    rc, concl, line, out = _main30()
    eq((rc, concl), (0, "結論：✓ 沒有異常"), "㉚e2e 前提：種齊的假 repo 第一次跑沒有異常%s" % ("" if rc == 0 else "\n" + out))
    eq(_base30().get("stats"), {"data_2013.js": 6, "data_2026.js": 0},
       "㉚e2e：main 把格數存進基準（沙盒證據 6；data_2026 沒有 kills 欄＝0）")
    eq(line, "逐選手數據（kills 有值格數，高水位）：✓ 2 個年度檔都沒倒退；有值率未滿：2026 0.0%",
       "㉚e2e：main 印出哨兵那一行")
    _w2013([(3, 1), (0, ""), (4, 5)])                     # 同樣 3 列、洗掉一格
    rc, concl, line, out = _main30("--no-save")
    eq(rc, 1, "㉚e2e：洗掉一格 ⇒ main 離開碼 1")
    eq("data_2013.js 逐選手 kills 有值格數倒退（基準 6 → 現在 5，少 1 格）" in concl, True,
       "㉚e2e：結論點名倒退（得到 %r）" % concl)
    eq("縮水" in concl, False, "㉚e2e 對照：列數沒變 ⇒ 異常只來自新哨兵（不是列數那段順便報的）")
    eq("--accept" in out, True, "㉚e2e：倒退會印「--accept 才認可」的提示")
    rc, concl, line, out = _main30()                      # 存檔模式再跑一次：高水位要保住
    eq((rc, (_base30().get("stats") or {}).get("data_2013.js")), (1, 6), "㉚e2e：存檔模式倒退不寫回基準、下一輪繼續報")
    rc, concl, line, out = _main30("--accept")
    eq((_base30().get("stats") or {}).get("data_2013.js"), 5, "㉚e2e：--accept 才把 5 收進基準")
    rc, concl, line, out = _main30("--no-save")
    eq((rc, concl), (0, "結論：✓ 沒有異常"), "㉚e2e：認可之後不再報")
    eq(all("data_2013.js" in o for o in _outs30) and len(_outs30) == 5, True,
       "㉚e2e 沙盒證據：五次 main 都讀到假 repo 的 data_2013.js")
finally:
    uh.ROOT, uh.BASE, uh.LOG, uh.CONSOLE, sys.argv = _real30
    shutil.rmtree(_box30, ignore_errors=True)
eq((uh.ROOT, uh.BASE), (ROOT, _REAL_BASE_PATH), "㉚ ROOT／BASE 已還原成真 repo")
eq(_stat_of(_REAL_BASE_PATH), _REAL_BASE_STAT, "㉚真的 UPDATE_BASELINE.json 沒被寫到（size＋mtime_ns 前後一致）")

# ══ ㉛ 聯賽標籤交叉比對（2026-09-21 #178；突變驗收 autopilot/_m178_mutate.py 會把 XL_SUITE 整段抽出去打改壞的模組）══
# 真案：OE 把 `LPL/2026 Season/Regional Finals` 09-17～09-19 的 12 局標成 league=WLDs、split 空
# ⇒ 逐聯賽落後看不到 LPL 那三天 ⇒ 09-20 22:00 那班報「LPL 落後 3 個比賽日」，實際一局不差（#177 逐日隊名對過）。
# 放過的條件是**隊名對得上**，不是「聯賽名長得像資格賽」——同一份對照裡 LEC／LCS／CBLOL 09-19 是真的沒收
# （隊名一支都對不上），那種必須照報。每一條都配反面：拿掉交叉比對要誤報、隊名對不上要照報、
# 只對上一支不算、自己的標籤不算數、整天不在這個標籤底下才算（少一局那種不可以被吞）。


def XL_SUITE(M, eq):
    import datetime as _dt
    import io as _io
    import json as _json
    import os as _os
    import shutil as _sh
    import tempfile as _tf

    NOW = _dt.datetime(2026, 9, 16, 8, 0)   # UTC：落後視窗 09-02 起／寬限刀 09-16 02:00；少局 48h 刀 09-14 08:00
    cols = ["game", "blue_teamname", "league", "date", "red_teamname", "split", "patch"]   # 欄序刻意打亂
    dirs = []

    def mk(games):
        """games＝[(date, league, 藍, 紅, 局號)] → [假 repo 的 data/data_2026.js 路徑]（一局 6 列，跟真的一樣）。"""
        r = _tf.mkdtemp(prefix="uh_xl_")
        dirs.append(r)
        _os.makedirs(_os.path.join(r, "data"))
        p = _os.path.join(r, "data", "data_2026.js")
        raw = [list(cols)]
        for d, lg, b, rd, g in games:
            for _pid in range(6):
                cell = {"date": d, "league": lg, "blue_teamname": b, "red_teamname": rd,
                        "game": g, "split": "", "patch": "26.18"}
                raw.append([cell[c] for c in cols])      # 按欄名擺：硬編偏移不可以「剛好」過關
        _io.open(p, "w", encoding="utf-8").write(
            "window.LOL_DATA=" + _json.dumps({"fetched_at": "2026-09-16 07:00",
                                              "tabs": {"RAW_DATA": raw}}, ensure_ascii=False) + ";")
        return [p]

    def wk(rows):
        """rows＝[(OverviewPage, 開賽, 隊1, 隊2, 局號)] → fetch(since, timeout) 假出口。"""
        def fetch(since, timeout=90):
            return [{"ov": ov, "dt": t, "t1": a, "t2": b, "g": g}
                    for ov, t, a, b, g in rows if t[:10] >= since]
        return fetch

    def LP(paths, fetch, **kw):
        try:
            return M.lag_problems(NOW, paths, fetch=fetch, **kw)
        except Exception as e:
            return "RAISED", ["%s: %s" % (type(e).__name__, e)]

    def DC(paths, fetch, **kw):
        try:
            return M.daycount_problems(NOW, paths, fetch=fetch, **kw)
        except Exception as e:
            return "RAISED", ["%s: %s" % (type(e).__name__, e)]

    try:
        # ── ① 真案重放：wiki 的 LPL 資格賽三天，我們有、但掛 WLDs（隊名寫法也不一樣）⇒ 不算落後 ──
        W = [("LPL/2026 Season/Split 3", "2026-09-12 10:00", "JDG", "WE", "1"),
             ("LPL/2026 Season/Regional Finals", "2026-09-13 08:00", "Invictus Gaming", "Top Esports", "1"),
             ("LPL/2026 Season/Regional Finals", "2026-09-14 08:00", "Invictus Gaming", "Top Esports", "1"),
             ("LPL/2026 Season/Regional Finals", "2026-09-15 08:00", "Invictus Gaming", "Top Esports", "1")]
        base = [("2026-09-12 10:00", "LPL", "JDG", "WE", 1)]
        hid = [("2026-09-13 08:00", "WLDs", "invictus gaming", "TOP-ESPORTS", 1),
               ("2026-09-14 08:00", "WLDs", "invictus gaming", "TOP-ESPORTS", 1),
               ("2026-09-15 08:00", "WLDs", "invictus gaming", "TOP-ESPORTS", 1)]
        D_OK = mk(base + hid)
        st, ms = LP(D_OK, wk(W))
        eq(st, "ok", "㉛① 真案重放：三天掛 WLDs、隊名對得上 ⇒ 不算落後（得到 %r）" % (ms,))
        eq(sum(1 for m in ms if "掛 WLDs" in m and "不算落後" in m), 1,
           "㉛① 要印出來是怎麼放過的（靜靜吞掉就是 #47 那種病）")
        eq(all(d in "".join(ms) for d in ("2026-09-13", "2026-09-14", "2026-09-15")), True,
           "㉛① 那一行點名是哪幾天")

        # ── ② 反例：那三天我們全庫都沒有那兩支隊（LEC／LCS／CBLOL 09-19 的真情況）⇒ 照報 ──
        st2, ms2 = LP(mk(base), wk(W))
        eq(st2, "bad", "㉛② 真的沒收 ⇒ 照報落後（放過的條件是隊名，不是聯賽名長得像資格賽）")
        eq(any("LPL 落後 3 個比賽日" in m for m in ms2), True, "㉛② 三天都算落後")

        # ── ③ 反例：那三天我們有別的比賽（隊名對不上）⇒ 照報 ──
        other = [("2026-09-13 08:00", "WLDs", "G2 Esports", "Fnatic", 1),
                 ("2026-09-14 08:00", "WLDs", "G2 Esports", "Fnatic", 1),
                 ("2026-09-15 08:00", "WLDs", "G2 Esports", "Fnatic", 1)]
        eq(LP(mk(base + other), wk(W))[0], "bad", "㉛③ 同一天有局但隊名對不上 ⇒ 照報")

        # ── ④ 只對上一支不算（門檻 2）：一支隊名剛好同名就放過太鬆 ──
        half = [("2026-09-13 08:00", "WLDs", "invictus gaming", "Bilibili Gaming", 1),
                ("2026-09-14 08:00", "WLDs", "invictus gaming", "Bilibili Gaming", 1),
                ("2026-09-15 08:00", "WLDs", "invictus gaming", "Bilibili Gaming", 1)]
        eq(LP(mk(base + half), wk(W))[0], "bad", "㉛④ 只對上一支隊名 ⇒ 不放過（CROSS_MIN_TEAMS=2）")

        # ── ⑤ cross_label／norm_team 單元 ──
        eq(M.cross_label({"a", "b"}, {"WLDs": {"a", "b"}}), ("WLDs", 2), "㉛⑤ 兩支都對上 ⇒ 回 (標籤, 命中數)")
        eq(M.cross_label({"a", "b"}, {"WLDs": {"a", "z"}}), None, "㉛⑤ 只對上一支 ⇒ None")
        eq(M.cross_label({"a", "b"}, {"LPL": {"a", "b"}}, skip_label="LPL"), None,
           "㉛⑤ 自己的標籤不算數（不排除的話「當天少一局」會被自己吞掉）")
        eq(M.cross_label({"a", "b"}, None), None, "㉛⑤ 那天我們一局都沒有 ⇒ None，不可以炸")
        eq((M.cross_label({"a", "b"}, {"": {"a", "b"}}) or ("?",))[0], "(無標籤)",
           "㉛⑤ 空標籤也要印得出名字")   # or ("?",)：比對被改壞回 None 時要紅在這裡，不是丟 TypeError
        eq(M.cross_label({"a", "b"}, {"X": {"a"}, "Y": {"a", "b"}}, min_hit=1), ("Y", 2),
           "㉛⑤ 對上最多隊名的標籤優先")
        eq(M.norm_team("Top Esports"), M.norm_team("TOP-ESPORTS"), "㉛⑤ 隊名正規化：大小寫與標點不算差別")
        eq((M.norm_team(None), M.norm_team("")), ("", ""), "㉛⑤ 空隊名 ⇒ 空字串（不可以炸）")

        # ── ⑥ 同一天少局那條不可以接手誤報：09-13／09-14 過了 48h、掛 WLDs ⇒ ok，而且要印出來 ──
        dst, dms = DC(D_OK, wk(W))
        eq(dst, "ok", "㉛⑥ 少局那條也不算少局（得到 %r）" % (dms,))
        eq(sum(1 for m in dms if "不算少局" in m), 2, "㉛⑥ 兩天各印一行（09-15 還在 48h 寬限內，不算）")

        # ── ⑦ 少局那條的正控制：只缺一天（逐聯賽落後的門檻 2 吃不到）⇒ 掛錯標籤放過、隊名不同照報 ──
        one = [("2026-09-12 10:00", "LPL", "JDG", "WE", 1), ("2026-09-14 06:00", "LPL", "JDG", "WE", 1)]
        W1 = [("LPL/2026 Season/Split 3", "2026-09-12 10:00", "JDG", "WE", "1"),
              ("LPL/2026 Season/Regional Finals", "2026-09-13 08:00", "Invictus Gaming", "Top Esports", "1"),
              ("LPL/2026 Season/Split 3", "2026-09-14 06:00", "JDG", "WE", "1")]
        g_hid = [("2026-09-13 08:00", "WLDs", "invictus gaming", "TOP-ESPORTS", 1)]
        g_oth = [("2026-09-13 08:00", "WLDs", "G2 Esports", "Fnatic", 1)]
        eq(LP(mk(one + g_hid), wk(W1))[0], "ok", "㉛⑦ 前提：只缺一天 ⇒ 逐聯賽落後本來就不叫")
        eq(DC(mk(one + g_hid), wk(W1))[0], "ok", "㉛⑦ 掛 WLDs、隊名對得上 ⇒ 少局那條不叫")
        st7, ms7 = DC(mk(one + g_oth), wk(W1))
        eq(st7, "bad", "㉛⑦ 正控制：同一天有局但隊名對不上 ⇒ 少局照報（證明放過的是隊名不是「那天有東西」）")
        eq(any("LPL 2026-09-13 少 1 局" in m for m in ms7), True, "㉛⑦ 正控制點名是哪天少幾局")

        # ── ⑧ 整天不在這個標籤底下才算：當天我們本來就有這個聯賽的局、只是少一局 ⇒ 不可以被吞 ──
        part = [("2026-09-12 10:00", "LPL", "JDG", "WE", 1),
                ("2026-09-13 08:00", "LPL", "Invictus Gaming", "Top Esports", 1),
                ("2026-09-13 09:00", "LDL", "Invictus Gaming", "Top Esports", 1),   # 同名二隊，交叉比對會對上
                ("2026-09-14 06:00", "LPL", "JDG", "WE", 1)]
        W8 = [("LPL/2026 Season/Split 3", "2026-09-12 10:00", "JDG", "WE", "1"),
              ("LPL/2026 Season/Split 3", "2026-09-13 08:00", "Invictus Gaming", "Top Esports", "1"),
              ("LPL/2026 Season/Split 3", "2026-09-13 08:30", "Invictus Gaming", "Top Esports", "2"),
              ("LPL/2026 Season/Split 3", "2026-09-14 06:00", "JDG", "WE", "1")]
        st8, ms8 = DC(mk(part), wk(W8))
        eq(st8, "bad", "㉛⑧ 當天我們有這個聯賽的局、只是少一局 ⇒ 照報（交叉比對只處理「整天掛在別的標籤」）")
        eq(any("LPL 2026-09-13 少 1 局" in m for m in ms8), True, "㉛⑧ 點名少一局")

        # ── ⑨ 出參不改變回傳，而且**不限一級聯賽**（濾掉 WLDs 等於把答案丟掉）──
        p9 = D_OK[0]
        t9 = {}
        eq(M.our_days(p9, "2026-09-02"), M.our_days(p9, "2026-09-02", teams_out=t9),
           "㉛⑨ our_days 帶出參不影響回傳")
        eq(sorted(t9.get("2026-09-13", {})), ["WLDs"], "㉛⑨ our_days 的出參收得到 WLDs（不限 tier1）")
        eq(M.norm_team("Top Esports") in t9.get("2026-09-13", {}).get("WLDs", set()), True,
           "㉛⑨ 出參裡的隊名已正規化")   # 用 get：出參被改壞時要紅在這一條，不是丟 KeyError 把整組打斷
        c9 = {}
        eq(M.our_game_counts(p9, "2026-09-02", "2026-09-14 08:00"),
           M.our_game_counts(p9, "2026-09-02", "2026-09-14 08:00", teams_out=c9),
           "㉛⑨ our_game_counts 帶出參不影響回傳")
        eq(sorted(c9.get("2026-09-13", {})), ["WLDs"], "㉛⑨ our_game_counts 的出參也不限 tier1")
        w9 = {}
        eq(M.wiki_days("2026-09-02", fetch=wk(W)), M.wiki_days("2026-09-02", fetch=wk(W), teams_out=w9),
           "㉛⑨ wiki_days 帶出參不影響回傳")
        eq(M.norm_team("Invictus Gaming") in w9.get("LPL", {}).get("2026-09-13", set()), True,
           "㉛⑨ wiki 側出參也是正規化過的隊名")

        # ── ⑩ 自己不可以吞自己：我們那局在刀之後（少局那格算 0），但全庫當天有的正是它**自己**的標籤 ──
        #     （隊名出參不看那一刀 ⇒ 不排除自己就對得上自己 ⇒ ㉙ 的正控制「寬限改 0 要翻紅」會整組啞掉）
        late = [("2026-09-12 10:00", "LPL", "JDG", "WE", 1),
                ("2026-09-14 20:00", "LPL", "Invictus Gaming", "Top Esports", 1)]   # 晚於我們那一刀 09-14 13:00
        W10 = [("LPL/2026 Season/Split 3", "2026-09-12 10:00", "JDG", "WE", "1"),
               ("LPL/2026 Season/Split 3", "2026-09-14 07:00", "Invictus Gaming", "Top Esports", "1")]
        st10, ms10 = DC(mk(late), wk(W10))
        eq(st10, "bad", "㉛⑩ 當天這個聯賽算 0 局、而當天全庫有的是它自己的標籤 ⇒ 照報少局")
        eq(any("LPL 2026-09-14 少 1 局" in m for m in ms10), True, "㉛⑩ 點名少一局")
    finally:
        for _d in dirs:
            _sh.rmtree(_d, ignore_errors=True)


# ══ ㉛ 結束（_m178_mutate.py 抽取到這一行為止）══

XL_SUITE(uh, eq)

# ── ㉜ 世界賽截止點切錯（2026-09-21 #181；突變驗收 autopilot/_m181_mutate.py）──────────────────
# 真案（#180）：split_spill 把 LEC／LCS／CBLOL 09-19～20 的 120 列當世界賽後搬進 spill_2027.json，
# 日誌印了兩班「世界賽後 N 列 → 移入 2027 年」沒人讀、落後哨兵隔一班才叫症狀、#179 誤判成 OE 延遲。
# 隊名／聯賽用 Zz 開頭或真實名稱都行；日期全寫死（這組不牽涉「現在」）。
_H32 = ["league", "split", "date", "game", "blue_teamname", "red_teamname"]


def _t32(rows):
    return [_H32] + [[lg, "", d, "1", "A", "B"] for lg, d in rows]


eq(uh.league_last(_t32([("LEC", "2026-09-10"), ("LEC", "2026-09-18"), ("LEC", "2026-09-12"),
                        ("KeSPA", "2025-12-14"), ("LCS", ""), ("LCS", None)])),
   {"LEC": "2026-09-18", "KeSPA": "2025-12-14"},
   "㉜league_last：取最大值、空日期不算、沒有日期的聯賽不出現")
eq(uh.league_last([["league", "date"], ["LEC"], ["LEC", "2026-09-18"]]), {"LEC": "2026-09-18"},
   "㉜league_last：短列不炸")
eq(uh.league_last([["league", "patch"], ["LEC", "16.18"]]), {}, "㉜league_last：沒有 date 欄＝空（不炸）")
eq(uh.spill_leagues(_t32([("LEC", "2026-09-20"), ("LEC", "2026-09-19"), ("LEC", "2026-11-20"), ("LCS", "壞日期")])),
   {"LEC": [3, "2026-09-19", "2026-11-20"], "LCS": [1, None, None]},
   "㉜spill_leagues：列數＋第一局／最後一局（第一局取最小，不是第一列）；日期認不得只算列數")

_LAST32 = {"data_2026.js": {"LEC": "2026-09-18", "LCS": "2026-09-18", "CBLOL": "2026-09-13",
                            "KeSPA": "2025-12-14", "DCup": "2026-10-20"},
           "data_2014.js": {"LCS": "2014-09-12", "LEC": "2014-09-11"}}
_S32 = lambda rows: {"spill_2027.json": _t32(rows)}
_l, _b = uh.spill_problems({}, _LAST32)
eq((_l, _b), ("世界賽後切到隔年：沒有 spill 檔（fetch_data 還沒跑過？）", []), "㉜沒有 spill 檔：講出來、不報")
_l, _b = uh.spill_problems({"spill_2027.json": [_H32]}, _LAST32)
eq(_b, [], "㉜只有表頭：不報")
eq(_l.endswith("：✓ spill_2027.json 0 列"), True, "㉜只有表頭：那一行寫 0 列（得到 %r）" % _l)
# 真案的形狀（#180，數字照 csv_cache/spill_2027.json 09-21 10:00 那份）
_real_shape = [("LEC", "2026-09-19")] * 18 + [("LEC", "2026-09-20")] * 18 + [("LCS", "2026-09-19")] * 24 \
    + [("LCS", "2026-09-20")] * 18 + [("CBLOL", "2026-09-19")] * 18 + [("CBLOL", "2026-09-20")] * 24
_l, _b = uh.spill_problems(_S32(_real_shape), _LAST32)
eq(_b, ["CBLOL 被世界賽截止點切去隔年：data_2026.js 最後一局 2026-09-13、spill_2027.json 從 2026-09-19 起 42 列（只隔 6 天，<30）",
        "LCS 被世界賽截止點切去隔年：data_2026.js 最後一局 2026-09-18、spill_2027.json 從 2026-09-19 起 42 列（只隔 1 天，<30）",
        "LEC 被世界賽截止點切去隔年：data_2026.js 最後一局 2026-09-18、spill_2027.json 從 2026-09-19 起 36 列（只隔 1 天，<30）"],
   "㉜真案形狀：三個聯賽逐一點名（跟 09-21 10:00 那班實際的 spill 同數字）")
eq("⚠ 3 個一級聯賽被切走（先跑 autopilot/_m180_process_probe2.py" in _l, True, "㉜真案形狀：那一行是 ⚠ 並指路")
eq("spill_2027.json 120 列（CBLOL 42／LCS 42／LEC 36；2026-09-19～2026-09-20）" in _l, True,
   "㉜真案形狀：那一行列出組成（列數多的在前、同數照名字）與日期範圍（得到 %r）" % _l)
# 邊界：門檻 30 天（< 才報）
_l, _b = uh.spill_problems(_S32([("LEC", "2026-10-17")]), _LAST32)
eq(len(_b), 1, "㉜隔 29 天：報")
_l, _b = uh.spill_problems(_S32([("LEC", "2026-10-18")]), _LAST32)
eq(_b, [], "㉜隔 30 天：不報（門檻是 <30）")
eq(uh.spill_problems(_S32([("LEC", "2026-10-18")]), _LAST32, gap_d=31)[1] != [], True,
   "㉜正控制：gap_d 參數有作用（31 ⇒ 隔 30 天也報）")
# 歷史上正常的形狀：2014 LCS 賽季 09-12 → 升降賽 11-14（63 天）
_l, _b = uh.spill_problems({"spill_2015.json": _t32([("LCS", "2014-11-14"), ("LEC", "2014-11-21")])}, _LAST32)
eq(_b, [], "㉜2014 升降賽（隔 63／71 天）：不報")
eq(uh.spill_problems({"spill_2015.json": _t32([("LCS", "2014-11-14")])}, _LAST32, gap_d=100)[1] != [], True,
   "㉜正控制：同一份放寬到 100 天就會報（上一條的綠不是因為根本沒比）")
# 只看一級聯賽：世界賽進行中其他賽事會暫時被切（#180 已知），KeSPA 也不是一級聯賽
_l, _b = uh.spill_problems(_S32([("DCup", "2026-10-21"), ("KeSPA", "2026-12-06")]), _LAST32)
eq(_b, [], "㉜非一級聯賽隔 1 天（德瑪西亞杯被世界賽比賽日切開）：不報")
eq("DCup 1" in _l and "KeSPA 1" in _l, True, "㉜非一級聯賽仍列在那一行（只是不報）")
eq(uh.spill_problems(_S32([("DCup", "2026-10-21")]), _LAST32, tier1=("DCup",))[1] != [], True,
   "㉜正控制：tier1 參數有作用（把 DCup 算進去就報）")
# 對照的是 data_{隔年-1}.js，不是 data_{隔年}.js
eq(uh.spill_problems(_S32([("LEC", "2026-09-19")]), {"data_2027.js": {"LEC": "2026-09-18"}})[1], [],
   "㉜spill_2027 只對 data_2026（data_2027 有近的日期也不算）")
eq(uh.spill_problems(_S32([("LEC", "2026-09-19")]), {})[1], [], "㉜當年檔讀不到：不判（資料量那段已報）")
eq(uh.spill_problems(_S32([("LCP", "2026-09-19")]), _LAST32)[1], [], "㉜一級聯賽但當年一局都沒有：不判")
# 那一行只講最新的 spill 檔；讀不懂的 spill 講「讀不到」、不報
_l, _b = uh.spill_problems({"spill_2026.json": _t32([("KeSPA", "2025-12-06")]), "spill_2027.json": [_H32]}, _LAST32)
eq(_l.endswith("spill_2027.json 0 列"), True, "㉜那一行講最新的 spill 檔（得到 %r）" % _l)
_l, _b = uh.spill_problems({"spill_2027.json": None}, _LAST32)
eq((_b, _l.endswith("spill_2027.json 讀不到")), ([], True), "㉜spill 讀不懂：講讀不到、不報")
eq(uh.spill_problems({"spill_2015.json": _t32([("LCS", "2014-09-13")]), "spill_2027.json": [_H32]}, _LAST32)[1] != [],
   True, "㉜舊年份的 spill 切錯也報（不是只看最新那個）")

# ㉜ spill_tables：只收 spill_*.json、壞檔給 None、路徑呼叫時才用 ROOT（沙盒接管得到）
_box32 = tempfile.mkdtemp(prefix="uh_spill_tables_")
try:
    os.makedirs(os.path.join(_box32, "csv_cache"))
    for _n, _txt in (("spill_2027.json", json.dumps([_H32])), ("spill_2026.json", "{壞掉"),
                     ("spill_2025.json", json.dumps({"x": 1})), ("fill_2026.json", json.dumps([_H32]))):
        io.open(os.path.join(_box32, "csv_cache", _n), "w", encoding="utf-8").write(_txt)
    _tb = uh.spill_tables(_box32)
    eq(_tb, {"spill_2025.json": None, "spill_2026.json": None, "spill_2027.json": [_H32]},
       "㉜spill_tables：只收 spill_*.json、JSON 壞掉或不是表都給 None")
    _r32 = uh.ROOT
    try:
        uh.ROOT = _box32
        eq(sorted(uh.spill_tables()), ["spill_2025.json", "spill_2026.json", "spill_2027.json"],
           "㉜spill_tables：不給 root 時呼叫當下才讀 uh.ROOT（沙盒接管得到）")
    finally:
        uh.ROOT = _r32
finally:
    shutil.rmtree(_box32, ignore_errors=True)

# ㉜ 真實資料：歷史年份的 spill（2014～去年的世界賽後）一個都不報——這是門檻 30 天的真實反例。
# 刻意不斷言最新那個 spill 檔（#93：正本當下的狀態會變；09-21 10:00 那份就是真案，22:00 班之後會被覆寫）。
_ll32 = {}
eq(uh.data_counts(None, None, _ll32), dc, "㉜真實：帶 league_out 不影響列數")
eq(sorted(_ll32), years, "㉜真實：league_out 涵蓋全部年份")
_sp32 = uh.spill_tables()
_hist32 = {k: v for k, v in _sp32.items() if k != max(_sp32)} if _sp32 else {}
eq(len(_hist32) >= 10, True, "㉜真實前提：本機有 ≥10 個歷史 spill 檔（得到 %d 個）" % len(_hist32))
eq(uh.spill_problems(_hist32, _ll32)[1], [], "㉜真實：歷史 spill 一個都不報")
eq(uh.spill_problems(_hist32, _ll32, gap_d=100)[1] != [], True,
   "㉜真實正控制：同一份放寬到 100 天就會報（2014 LCS 63 天那組）——上一條不是空測")

# ㉜ 端到端：main() 真的把哨兵接進結論（純函式對了、接線斷了一樣沒人知道）。
# 假 repo 用 seed_clean_repo 種齊，另種 data_2025.js（日期寫死、不是最新年份 ⇒ 不影響「最新一場比賽」）與 spill_2026.json。
# 只有沙盒才有的證據：那一行講的是 spill_2026.json（真 repo 最新的是 spill_2027 以後）。
_real32 = (uh.ROOT, uh.BASE, uh.LOG, uh.CONSOLE, sys.argv)
_ebox32 = tempfile.mkdtemp(prefix="uh_spill_e2e_")


def _main32():
    sys.argv = ["update_health.py", "--no-live", "--no-lag", "--no-save"]
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = uh.main()
    out = buf.getvalue()
    concl = [l for l in out.splitlines() if l.startswith("結論：")]
    line = [l.strip() for l in out.splitlines() if l.strip().startswith("世界賽後切到隔年")]
    return rc, (concl[0] if concl else ""), (line[0] if line else None), out


def _wspill32(rows):
    io.open(os.path.join(_ebox32, "csv_cache", "spill_2026.json"), "w", encoding="utf-8").write(
        json.dumps(_t32(rows)))


try:
    seed_clean_repo(_ebox32)
    io.open(os.path.join(_ebox32, "data", "data_2025.js"), "w", encoding="utf-8").write(
        "window.LOL_DATA=" + json.dumps({"tabs": {"RAW_DATA": _t32([("LEC", "2025-09-10"), ("LEC", "2025-09-18")])}}) + ";")
    point_clean(_ebox32)
    uh.LOG = os.path.join(_ebox32, "update_log.txt")
    uh.CONSOLE = os.path.join(_ebox32, "update_console.txt")
    io.open(uh.LOG, "w", encoding="utf-8").write(
        "==== run_update %s（並行 4）====\n" % time.strftime("%Y-%m-%d %H:%M:%S")
        + "".join("---- %s（1.0s，exit 0）----\n" % n for n in SEED_STEPS)
        + "文本體檢：掃描 1 條字串 → 錯誤 0、提醒 0\n未審定的可疑同名 0\n守門通過\n   1111111..2222222  main -> main\n")
    rc, concl, line, out = _main32()
    eq((rc, concl, line), (0, "結論：✓ 沒有異常", "世界賽後切到隔年：沒有 spill 檔（fetch_data 還沒跑過？）"),
       "㉜e2e 前提：假 repo 沒有 spill 檔 ⇒ 乾淨、那一行講沒有 spill 檔%s" % ("" if rc == 0 else "\n" + out))
    _wspill32([("LEC", "2025-09-19"), ("LEC", "2025-09-19"), ("KeSPA", "2025-12-06")])
    rc, concl, line, out = _main32()
    eq(rc, 1, "㉜e2e：一級聯賽隔 1 天被切走 ⇒ main 離開碼 1")
    eq("LEC 被世界賽截止點切去隔年：data_2025.js 最後一局 2025-09-18、spill_2026.json 從 2025-09-19 起 2 列（只隔 1 天，<30）"
       in concl, True, "㉜e2e：結論點名（得到 %r）" % concl)
    eq("縮水" in concl or "落後" in concl, False, "㉜e2e 對照：異常只來自新哨兵")
    eq(line is not None and "spill_2026.json 3 列（LEC 2／KeSPA 1" in line, True,
       "㉜e2e 沙盒證據：那一行講的是沙盒的 spill_2026.json（得到 %r）" % line)
    _wspill32([("LEC", "2025-11-20"), ("KeSPA", "2025-12-06")])
    rc, concl, line, out = _main32()
    eq((rc, concl), (0, "結論：✓ 沒有異常"), "㉜e2e：隔 63 天（正常的世界賽後）⇒ 不報%s" % ("" if rc == 0 else "\n" + out))
finally:
    uh.ROOT, uh.BASE, uh.LOG, uh.CONSOLE, sys.argv = _real32
    shutil.rmtree(_ebox32, ignore_errors=True)
eq((uh.ROOT, uh.BASE), (ROOT, _REAL_BASE_PATH), "㉜ ROOT／BASE 已還原成真 repo")
eq(_stat_of(_REAL_BASE_PATH), _REAL_BASE_STAT, "㉜真的 UPDATE_BASELINE.json 沒被寫到（size＋mtime_ns 前後一致）")

# ── ㉝ 滾動視窗檔跟近 7 天的高水位比（2026-09-21 #186）─────────────────────────────
# 真實形狀取自 autopilot/_m186_size_hw_probe.txt：soloq_recent.js 全期高水位 175560（08-06），
# 09-18 → 09-21 從 128076 滑到 118296（-32.6% 對全期、單次最大 3.4%）——沒有任何東西壞掉。
_N33 = time.mktime(time.strptime("2026-09-21 10:05", "%Y-%m-%d %H:%M"))


def _ts33(days_ago, now=None):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime((_N33 if now is None else now) - days_ago * 86400))


R33 = "soloq_recent.js"
rb = uh.rolling_bases
msh = uh.merge_size_hist


def _g33(m):
    """取歷史但不炸（突變把 ROLLING_SIZE 清空時要看到 ✗、不是 KeyError 讓整份測試崩掉——崩潰≠紅，#184）。"""
    return (m or {}).get(R33) or []


_hw33 = {R33: 175560, "career.js": 12800000}
_h33 = {R33: [[_ts33(6.5), 128076], [_ts33(4), 124955], [_ts33(2), 122885], [_ts33(0.5), 120848]]}
_cur33 = {R33: 118296, "career.js": 12800000}
eq(uh.ROLLING_SIZE, ("soloq_recent.js",), "㉝常數：只有 soloq_recent.js 是滾動視窗（#186 掃 892 個 commit 定的）")
eq(uh.ROLLING_DAYS, 7, "㉝常數：視窗 7 天")
# ① 沒有歷史 ⇒ 跟改之前一模一樣（全期高水位）
eq(rb(_hw33, {}, _N33), (_hw33, {}), "㉝沒有歷史＝沿用全期高水位、used 空")
eq(rb(_hw33, None, _N33)[0], _hw33, "㉝hist 給 None 也不炸")
# ② 有歷史 ⇒ 基準＝視窗內最大值；非滾動檔原封不動
_e33, _u33 = rb(_hw33, _h33, _N33)
eq(_e33[R33], 128076, "㉝基準＝近 7 天最大值")
eq(_e33["career.js"], 12800000, "㉝非滾動檔沿用全期高水位")
eq(_u33, {R33: (128076, 175560)}, "㉝used 回（近 7 天高水位, 全期高水位）")
eq(rb(_hw33, _h33, _N33, rolling=())[0], _hw33, "㉝正控制：rolling 清空就退回全期高水位")
# ③ 真實形狀：季節性下滑 ⇒ 新版不報；同一份數字跟全期高水位比會報（＝這一輪要修的誤報）
eq(sp(_e33, _cur33)[1], [], "㉝真實形狀：跟近 7 天比（-7.6%）不報")
eq(len(sp(_hw33, _cur33)[1]), 1, "㉝正控制：同一份數字跟全期高水位比（-32.6%）會報＝舊版的誤報")
# ④ 真的壞掉（一班之內砍半）照樣抓得到
eq(len(sp(_e33, {R33: 60000, "career.js": 12800000})[1]), 1, "㉝真壞：砍半照報")
eq("soloq_recent.js 體積縮水 53%（基準 128076 → 現在 60000 bytes）" in sp(_e33, {R33: 60000, "career.js": 12800000})[1][0], True,
   "㉝真壞：訊息點名、基準是近 7 天高水位")
# ⑤ 視窗：超過 7 天的不算
_h33b = {R33: [[_ts33(8), 200000], [_ts33(3), 120000]]}
eq(rb(_hw33, _h33b, _N33)[0][R33], 120000, "㉝8 天前的 200000 不進視窗")
eq(rb(_hw33, _h33b, _N33, days=10)[0][R33], 200000, "㉝正控制：視窗放到 10 天就進來")
# ⑥ 全過期 ⇒ 用最後一筆（不回退全期高水位、也不靜音）
eq(rb(_hw33, {R33: [[_ts33(20), 150000], [_ts33(9), 130000]]}, _N33)[0][R33], 130000, "㉝全過期：用最後一筆")
# ⑦ 壞紀錄略過不炸
_h33d = {R33: [["昨天", 999999], [_ts33(1), "x"], [_ts33(1)], None, [_ts33(1), 121000]]}
eq(rb(_hw33, _h33d, _N33)[0][R33], 121000, "㉝壞紀錄略過、剩下的照用")
eq(rb(_hw33, {R33: [["昨天", 999999]]}, _N33), (_hw33, {}), "㉝全是壞紀錄＝當沒有歷史")
# ── merge_size_hist ──
_m33 = msh(_h33, _cur33, _e33, _N33)
eq((_g33(_m33) or [None])[-1], [_ts33(0), 118296], "㉝正常值寫進歷史（帶這一輪的時間）")
eq(len(_g33(_m33)), 5, "㉝原本 4 筆都在視窗內＋新的 1 筆")
eq(list(_m33), [R33], "㉝只記滾動檔（career.js 不進 size_hist）")
_n2 = _N33 + 1800
_m33b = msh(_m33, _cur33, rb(_hw33, _m33, _n2)[0], _n2)
eq((len(_g33(_m33b)), (_g33(_m33b) or [None])[-1]), (5, [_ts33(0, _n2), 118296]), "㉝同一個值只刷新時間、不多一筆")
# 被判縮水的值不寫進歷史 ⇒ 第二輪照報（跟 merge_sizes 同一個洞）
_bad33 = {R33: 50000, "career.js": 12800000}
_m33c = msh(_h33, _bad33, _e33, _N33)
eq(_g33(_m33c), _h33[R33], "㉝縮水的值不寫進歷史")
eq(len(sp(rb(_hw33, _m33c, _N33 + 43200)[0], _bad33)[1]), 1, "㉝縮水第二輪（12h 後）仍然報")
# 正控制：accept 才寫、而且歷史換成只剩它 ⇒ 下一輪不報
_m33d = msh(_h33, _bad33, _e33, _N33, accept=True)
eq(_g33(_m33d), [[_ts33(0), 50000]], "㉝accept：歷史換成只剩認可的值")
eq(sp(rb(_hw33, _m33d, _N33 + 43200)[0], _bad33)[1], [], "㉝accept 之後下一輪不報")
eq(msh(_h33, _cur33, _e33, _N33, accept=True), _m33, "㉝accept 對沒縮水的值沒有額外作用")
# 壞掉一直不修：過 10 天歷史全過期，仍留最後一筆好值 ⇒ 照報（不會因視窗過期而自己靜音）
_later33 = _N33 + 10 * 86400
_m33e = msh(_m33c, _bad33, rb(_hw33, _m33c, _later33)[0], _later33)
eq(_g33(_m33e), _h33[R33][-1:], "㉝全過期只留最後一筆好值")
eq(len(sp(rb(_hw33, _m33e, _later33)[0], _bad33)[1]), 1, "㉝壞了 10 天仍然報")
eq([b for t, b in _g33(msh({R33: [[_ts33(9), 130000], [_ts33(1), 121000]]}, _cur33, _e33, _N33))],
   [121000, 118296], "㉝超過 7 天的紀錄修剪掉")
eq(_g33(msh(_h33, {}, _e33, _N33)), _h33[R33], "㉝這一輪沒有這個檔：歷史原封不動")
eq(msh({}, {}, {}, _N33), {}, "㉝都沒有就是空的")
eq(msh({}, _cur33, {}, _N33), {R33: [[_ts33(0), 118296]]}, "㉝第一筆（剛上線）")

# ㉝ 端到端：main() 真的拿近 7 天高水位來判、印出放寬的那一行、把歷史寫進基準（沙盒的）。
# 只有沙盒才有的證據：soloq_recent.js 118296 bytes＋基準 175560／128076（真 repo 不是這些數）。
_real33 = (uh.ROOT, uh.BASE, uh.LOG, uh.CONSOLE, sys.argv)
_ebox33 = tempfile.mkdtemp(prefix="uh_roll_e2e_")


def _main33(*flags):
    sys.argv = ["update_health.py", "--no-live", "--no-lag"] + list(flags)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = uh.main()
    out = buf.getvalue()
    concl = [l for l in out.splitlines() if l.startswith("結論：")]
    roll = [l.strip() for l in out.splitlines() if l.strip().startswith("└ soloq_recent.js 是滾動視窗")]
    return rc, (concl[0] if concl else ""), (roll[0] if roll else None), out


def _w33(nbytes, hist):
    io.open(os.path.join(_ebox33, R33), "wb").write(b"//" + b"x" * (nbytes - 2))
    b = {"at": "2026-09-21 10:05", "sizes": {R33: 175560}}
    if hist is not None:
        b["size_hist"] = {R33: hist}
    json.dump(b, io.open(uh.BASE, "w", encoding="utf-8"))


try:
    seed_clean_repo(_ebox33)
    point_clean(_ebox33)
    uh.LOG = os.path.join(_ebox33, "update_log.txt")
    uh.CONSOLE = os.path.join(_ebox33, "update_console.txt")
    io.open(uh.LOG, "w", encoding="utf-8").write(
        "==== run_update %s（並行 4）====\n" % time.strftime("%Y-%m-%d %H:%M:%S")
        + "".join("---- %s（1.0s，exit 0）----\n" % n for n in SEED_STEPS)
        + "文本體檢：掃描 1 條字串 → 錯誤 0、提醒 0\n未審定的可疑同名 0\n守門通過\n   1111111..2222222  main -> main\n")
    _now33 = time.time()
    _hist33 = [[_ts33(3, _now33), 128076], [_ts33(1, _now33), 121000]]
    # A 對照：基準沒有 size_hist（＝改之前、或剛上線的第一班）⇒ 跟全期高水位比、報縮水
    _w33(118296, None)
    rc, concl, roll, out = _main33("--no-save")
    eq((rc, roll), (1, None), "㉝e2e A：沒有歷史 ⇒ 跟全期高水位比、沒有放寬那一行")
    eq("soloq_recent.js 體積縮水 33%（基準 175560 → 現在 118296 bytes）" in concl, True,
       "㉝e2e A：結論點名（得到 %r）" % concl)
    # B：有近 7 天歷史 ⇒ 不報，而且放寬要印出來
    _w33(118296, _hist33)
    rc, concl, roll, out = _main33("--no-save")
    eq((rc, concl), (0, "結論：✓ 沒有異常"), "㉝e2e B：跟近 7 天比不報%s" % ("" if rc == 0 else "\n" + out))
    eq(roll is not None and "跟近 7 天的高水位 128076 bytes 比、現在 118296；全期高水位 175560 只留作紀錄" in roll, True,
       "㉝e2e B：放寬那一行印出來（沙盒數字；得到 %r）" % roll)
    # C：存檔 ⇒ 沙盒基準多一筆 118296、全期高水位照留 175560
    rc, concl, roll, out = _main33()
    _sb = json.load(io.open(uh.BASE, encoding="utf-8"))
    eq([b for t, b in _sb.get("size_hist", {}).get(R33, [])], [128076, 121000, 118296], "㉝e2e C：歷史寫進（沙盒）基準")
    eq(_sb.get("sizes", {}).get(R33), 175560, "㉝e2e C：全期高水位照留")
    # D：砍半 ⇒ 報，基準是近 7 天高水位；存檔後歷史沒有吃進壞值
    io.open(os.path.join(_ebox33, R33), "wb").write(b"//" + b"x" * (50000 - 2))
    rc, concl, roll, out = _main33()
    eq(rc, 1, "㉝e2e D：砍半 ⇒ 離開碼 1")
    eq("soloq_recent.js 體積縮水 61%（基準 128076 → 現在 50000 bytes）" in concl, True, "㉝e2e D：結論點名（得到 %r）" % concl)
    _sb = json.load(io.open(uh.BASE, encoding="utf-8"))
    eq((_g33(_sb.get("size_hist")) or [[None, None]])[-1][1], 118296, "㉝e2e D：壞值沒寫進歷史（下一班照報）")
    rc, concl, roll, out = _main33("--no-save")
    eq(rc, 1, "㉝e2e D：第二輪照報")
finally:
    uh.ROOT, uh.BASE, uh.LOG, uh.CONSOLE, sys.argv = _real33
    shutil.rmtree(_ebox33, ignore_errors=True)
eq((uh.ROOT, uh.BASE), (ROOT, _REAL_BASE_PATH), "㉝ ROOT／BASE 已還原成真 repo")
eq(_stat_of(_REAL_BASE_PATH), _REAL_BASE_STAT, "㉝真的 UPDATE_BASELINE.json 沒被寫到（size＋mtime_ns 前後一致）")

# ── ㉞ 軟性項變少：附上那一班日誌自己的解釋行（2026-09-22 #197；突變驗收 autopilot/_m197_mutate.py）──
# 09-21 22:00 班「soloq.players 比基準少（1136 → 1097）」只有數字沒有理由，#195 花一整輪用 git show 逐筆比才追出來，
# 而答案就在同一份日誌裡。真實形狀＝那一班日誌的原文（含周圍雜訊行）；只有沙盒才有的證據＝9942 這組數字。
_L34 = (
    "---- fetch_dpm_soloq_accounts（42.1s，exit 0）----\n"
    "名單：462 位選手（1135 個現有帳號）\n"
    "比賽數據出場過濾：462 → 432 位（丟棄 30 位沒出場：['IG|Helper', 'IG|Fury', 'BLG|Daeny']）\n"
    "  逐場檔改鍵：p466.js DFM|Aria → SHG|Aria\n"
    "索引重建：450 位（302 位近 7 天有出賽）→ C:\\x\\soloq_match_index.js\n"
    "=== 變更摘要 ===\n"
    "  換帳號（dpm 主）: 0 位｜補帳號（union）: 2 位｜不變: 268 位\n"
    "  帳號總數：1135 → 1096\n"
    "---- apply_manual_accounts（0.0s，exit 0）----\n"
    "人工帳號：新增 1、補欄位 0；帳號總數 1097\n"
    "帳號清單 1097 筆，開始抓取…（依速率限制，約 45.7 分鐘）\n"
    "完成：766/1097 有排名 → 已寫入 C:\\x\\soloq.js\n"
    "---- clean_soloq_matches（1.5s，exit 0）----\n"
    "帳號檔：有效 riotId 1097 個、涵蓋 432 位選手\n"
    "掃 450 個逐場檔（0 個讀不動）：2 個檔混進別人的比賽，共 838 場\n"
    "  WBG|Medusa             p449.js   刪 87／共 87 場（自己剩 0）  ⚠ 刪光＝刪檔 ← 我锤石你德玛#2887＝LGD|Crisp〔現名〕×87\n"
    "  刪檔 p449.js（WBG|Medusa）：刪 87 場、剩 0 場\n"
    "  刪檔 p465.js（TW|BeanJ）：刪 751 場、剩 0 場\n"
    "---- build_soloq_index（3.4s，exit 0）----\n"
    "索引重建：448 位（310 位近 7 天有出賽）→ C:\\x\\soloq_match_index.js\n"
    "完成：173 英雄 / 98 道具 / 73 符文（掃 318781 場）→ C:\\x\\soloq_builds.js（2260 KB）\n")
_se34 = uh.soft_explain(_L34)
eq(sorted(_se34), ["soloq.found", "soloq.players", "soloq_matches.files"], "㉞三個軟性項都有一格")
eq(_se34.get("soloq.players", {}).get("lines"),
   ["比賽數據出場過濾：462 → 432 位（丟棄 30 位沒出場）", "帳號總數：1135 → 1096", "人工帳號：新增 1、補欄位 0；帳號總數 1097"],
   "㉞真實形狀：帳號數的三行解釋（依日誌順序；丟棄名單那一長串不抄）")
eq(_se34.get("soloq.players", {}).get("expect"), 1097, "㉞帳號數的收尾數字＝「完成：F/N 有排名」的 N")
eq(_se34.get("soloq.found", {}).get("lines"), ["牌位那一步收在「完成：766/1097 有排名」"],
   "㉞有牌位數的解釋行（「完成：173 英雄 / 98 道具」那行不可以被撿進來）")
eq(_se34.get("soloq.found", {}).get("expect"), 766, "㉞有牌位數的收尾數字＝F")
eq(_se34.get("soloq_matches.files", {}).get("lines"),
   ["逐場對帳掃了 450 個逐場檔", "刪檔 p449.js（WBG|Medusa）：刪 87 場、剩 0 場", "刪檔 p465.js（TW|BeanJ）：刪 751 場、剩 0 場"],
   "㉞逐場檔數的解釋行（「⚠ 刪光＝刪檔」那行是明細、不重複抄）")
eq(_se34.get("soloq_matches.files", {}).get("expect"), 448, "㉞逐場檔數的收尾數字取**最後一次**索引重建（450 是 fetch_dpm 中途那次）")
eq(uh.soft_explain(_L34.replace("索引重建：448 位", "索引重建：9942 位")).get("soloq_matches.files", {}).get("expect"), 9942,
   "㉞正控制：最後一次索引重建的數字一變、收尾數字跟著變")
# 去重與多次出現：退回循序時同一步印兩次 ⇒ 同字串只留一份；數字不同就兩份都留、收尾取最後
_dup34 = uh.soft_explain("  帳號總數：5 → 3\n  帳號總數：5 → 3\n完成：2/3 有排名\n  帳號總數：3 → 2\n完成：1/2 有排名\n")
eq(_dup34.get("soloq.players", {}).get("lines"), ["帳號總數：5 → 3", "帳號總數：3 → 2"], "㉞同一行印兩次只留一份、不同的照留")
eq((_dup34.get("soloq.players", {}).get("expect"), _dup34.get("soloq.found", {}).get("expect")), (2, 1), "㉞收尾數字取最後一次")
# 順序跟著日誌走、不是跟著規則表走（真實形狀那份剛好兩者同序、測不出來 ⇒ 這條是給 _m197_mutate 的 M4「不照日誌順序」用的）
eq(uh.soft_explain("人工帳號：新增 1、補欄位 0；帳號總數 4\n  帳號總數：4 → 3\n").get("soloq.players", {}).get("lines"),
   ["人工帳號：新增 1、補欄位 0；帳號總數 4", "帳號總數：4 → 3"], "㉞解釋行依日誌出現順序排（不是規則表的順序）")
# 自我污染（⑪ 同一種病）：健檢自己印的行被 type 折進日誌之後，不可以被自己的規則撿回來
_self34 = ("   soloq.players          1097  比基準少（1136 → 1097）\n"
           "      └ 那一班日誌自己的解釋：比賽數據出場過濾：462 → 432 位（丟棄 30 位沒出場）｜帳號總數：1135 → 1096"
           "｜人工帳號：新增 1、補欄位 0；帳號總數 1097\n"
           "      └ 日誌收在 1097＝現值 ⇒ 這次變少是那一班管線自己做的，理由見上一行\n"
           "      └ 那一班日誌自己的解釋：牌位那一步收在「完成：766/1097 有排名」\n"
           "      └ 那一班日誌自己的解釋：逐場對帳掃了 450 個逐場檔｜刪檔 p449.js（WBG|Medusa）：刪 87 場、剩 0 場\n")
eq(uh.soft_explain(_self34), {k: {"lines": [], "expect": None} for k in uh.SOFT_RULES}, "㉞健檢自己印的行一條都不會被撿回來")
eq(uh.soft_explain(_L34 + _self34 * 3), _se34, "㉞折進日誌三次後解釋行與收尾數字都不變")
eq(uh.soft_explain(_L34 + "  帳號總數：7 → 3\n").get("soloq.players", {}).get("lines", [])[-1:], ["帳號總數：7 → 3"],
   "㉞正控制：真的多一行帳號總數就一定讀得到")
eq(uh.soft_explain(""), {k: {"lines": [], "expect": None} for k in uh.SOFT_RULES}, "㉞空日誌：每項都是空的")
eq(uh.soft_explain(None), uh.soft_explain(""), "㉞None 不炸")

# soft_explain_note：五種形狀＋不認得的項＋行數上限
sen = uh.soft_explain_note
_n34 = sen("soloq.players", 1097, _se34.get("soloq.players"))
eq(len(_n34), 2, "㉞對得上：兩行（解釋＋對帳）")
eq(("帳號總數：1135 → 1096" in (_n34 or [""])[0], "日誌收在 1097＝現值" in (_n34 or ["", ""])[-1]), (True, True),
   "㉞對得上：第一行抄解釋、第二行講收尾數字＝現值")
_n34b = sen("soloq.players", 1090, _se34.get("soloq.players"))
eq(("日誌收在 1097、現值 1090，對不上" in (_n34b or [""])[-1], "＝現值" in (_n34b or [""])[-1]), (True, False),
   "㉞對不上：點名兩個數字、不可以講「＝現值」")
_n34c = sen("soloq.players", 5, {"lines": [], "expect": None})
eq((len(_n34c), "找不到解釋行" in (_n34c or [""])[0], "要人工追" in (_n34c or [""])[0]), (1, True, True), "㉞日誌沒講：一行、叫人去追")
eq(sen("soloq.players", 5, None), _n34c, "㉞info＝None（舊格式的 lg、或 parse_log 沒給）跟「日誌沒講」同一句")
_n34d = sen("soloq.players", 5, {"lines": ["帳號總數：9 → 5"], "expect": None})
eq((len(_n34d), "只供參考" in (_n34d or ["", ""])[-1]), (2, True), "㉞有解釋行但沒有收尾數字：照抄、但講明只供參考")
_n34e = sen("soloq.found", 5, {"lines": [], "expect": 5})
eq((len(_n34e), "日誌沒講理由" in (_n34e or [""])[0]), (1, True), "㉞收尾數字對得上但沒有解釋行：講明日誌沒講理由")
eq(sen("data_2026.js", 5, {"lines": ["x"], "expect": 5}), [], "㉞不認得的項（硬性項走縮水那條路）⇒ 什麼都不印")
_many34 = {"lines": ["掃"] + ["刪檔 p%d.js" % i for i in range(10)], "expect": 3}
_n34f = sen("soloq_matches.files", 3, _many34)
eq(((_n34f or [""])[0].count("｜"), "…等 %d 行" % (11 - uh.SOFT_MAX_LINES) in (_n34f or [""])[0]), (uh.SOFT_MAX_LINES, True),
   "㉞解釋行超過上限：只印前 %d 行＋「…等 N 行」" % uh.SOFT_MAX_LINES)
eq(all(l.startswith("└") for l in _n34 + _n34b + _n34c + _n34d + _n34e + _n34f), True,
   "㉞每一行都以「└」開頭（自我污染的保險就靠這個）")

# ㉞ 端到端：main() 真的在「比基準少」底下附上解釋行、只告知不進結論、基準存得進 JSON。
# 只有沙盒才有的證據：基準 9942 → 現值 1（假 repo 的 soloq.js 只有 1 位），日誌寫「帳號總數：9942 → 1」。
_real34 = (uh.ROOT, uh.BASE, uh.LOG, uh.CONSOLE, sys.argv)
_ebox34 = tempfile.mkdtemp(prefix="uh_soft_e2e_")
_HEAD34 = ("==== run_update %s（並行 4）====\n" % time.strftime("%Y-%m-%d %H:%M:%S")
           + "".join("---- %s（1.0s，exit 0）----\n" % n for n in SEED_STEPS)
           + "文本體檢：掃描 1 條字串 → 錯誤 0、提醒 0\n未審定的可疑同名 0\n守門通過\n   1111111..2222222  main -> main\n")
_EXP34 = "比賽數據出場過濾：9950 → 9 位（丟棄 9941 位沒出場：['ZZ|zz_probe_9942']）\n  帳號總數：9942 → 1\n完成：1/1 有排名 → x\n"


def _main34(log_body, counts, *flags):
    io.open(uh.LOG, "w", encoding="utf-8").write(_HEAD34 + log_body)
    json.dump({"at": "2026-09-21 22:07", "counts": counts}, io.open(uh.BASE, "w", encoding="utf-8"))
    sys.argv = ["update_health.py", "--no-live", "--no-lag"] + list(flags)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = uh.main()
    out = buf.getvalue()
    ls = out.splitlines()
    concl = [l for l in ls if l.startswith("結論：")]
    under = []                       # 「soloq.players」那一列底下緊接著的 └ 行
    for i, l in enumerate(ls):
        if l.strip().startswith("soloq.players"):
            for nx in ls[i + 1:]:
                if not nx.strip().startswith("└"):
                    break
                under.append(nx.strip())
    return rc, (concl[0] if concl else ""), under, out


try:
    seed_clean_repo(_ebox34)
    point_clean(_ebox34)
    uh.LOG = os.path.join(_ebox34, "update_log.txt")
    uh.CONSOLE = os.path.join(_ebox34, "update_console.txt")
    # A：變少＋日誌有解釋＋收尾數字對得上
    rc, concl, under, outA = _main34(_EXP34, {"soloq.players": 9942}, "--no-save")
    eq("比基準少（9942 → 1）" in outA, True, "㉞e2e A 前提：假 repo 真的讓 soloq.players 變少（否則後面是空測）")
    eq((rc, concl), (0, "結論：✓ 沒有異常"), "㉞e2e A：只告知、不進結論%s" % ("" if rc == 0 else "\n" + outA))
    eq(len(under), 2, "㉞e2e A：那一列底下緊接兩行 └（得到 %r）" % under)
    eq(("帳號總數：9942 → 1" in (under or [""])[0], "丟棄 9941 位沒出場）" in (under or [""])[0],
        "zz_probe_9942" in (under or [""])[0]), (True, True, False), "㉞e2e A：解釋行是沙盒日誌的數字、丟棄名單不抄")
    eq("日誌收在 1＝現值" in (under or [""])[-1], True, "㉞e2e A：對帳那行（得到 %r）" % (under or [""])[-1])
    # B 對照：同一個基準、日誌沒有解釋行 ⇒ 叫人去追
    rc, concl, under, out = _main34("", {"soloq.players": 9942}, "--no-save")
    eq((rc, len(under), "找不到解釋行" in (under or [""])[0]), (0, 1, True), "㉞e2e B：日誌沒講 ⇒ 一行「找不到解釋行」（得到 %r）" % under)
    # C：日誌收尾數字跟現值對不上（＝那一班之後有人動過）
    rc, concl, under, out = _main34(_EXP34.replace("完成：1/1", "完成：1/7"), {"soloq.players": 9942}, "--no-save")
    eq("日誌收在 7、現值 1，對不上" in (under or [""])[-1], True, "㉞e2e C：對不上要點名兩個數字（得到 %r）" % under)
    # D 對照：沒有變少 ⇒ 日誌有那幾行也不印（穩態每一班都有「帳號總數：A → B」，不可以每輪洗版）
    rc, concl, under, out = _main34(_EXP34, {"soloq.players": 1}, "--no-save")
    eq((under, "那一班日誌自己的解釋" in out), ([], False), "㉞e2e D：沒變少就不附解釋行")
    # E：自我污染端到端——把 A 的整份輸出折進日誌三次，附的那兩行跟 A 一字不差
    rc, concl, underE, out = _main34(_EXP34 + outA * 3, {"soloq.players": 9942}, "--no-save")
    rcA, _, underA, _ = _main34(_EXP34, {"soloq.players": 9942}, "--no-save")
    eq(underE, underA, "㉞e2e E：健檢輸出折進日誌三次，解釋行不長大")
    # F 對照：硬性項縮水照報、底下不附解釋行（那條路是 --accept，不是看日誌）
    rc, concl, under, out = _main34(_EXP34, {"data_2026.js": 9942, "soloq.players": 1}, "--no-save")
    eq((rc, "data_2026.js 縮水 9942 → 4" in concl, "那一班日誌自己的解釋" in out), (1, True, False), "㉞e2e F：硬性縮水照報、不附解釋行")
    # G：存檔模式 ⇒ 基準寫得進 JSON（lg 多了一格 dict），而且裡面是沙盒的數字
    rc, concl, under, out = _main34(_EXP34, {"soloq.players": 9942})
    _sb34 = json.load(io.open(uh.BASE, encoding="utf-8"))
    eq(_sb34.get("log", {}).get("soft", {}).get("soloq.players", {}).get("expect"), 1, "㉞e2e G：解釋資料跟著日誌快照存進（沙盒）基準")
    eq(_sb34.get("counts", {}).get("soloq.players"), 1, "㉞e2e G：軟性項照舊當場收進基準（定義沒變）")
finally:
    uh.ROOT, uh.BASE, uh.LOG, uh.CONSOLE, sys.argv = _real34
    shutil.rmtree(_ebox34, ignore_errors=True)
eq((uh.ROOT, uh.BASE), (ROOT, _REAL_BASE_PATH), "㉞ ROOT／BASE 已還原成真 repo")
eq(_stat_of(_REAL_BASE_PATH), _REAL_BASE_STAT, "㉞真的 UPDATE_BASELINE.json 沒被寫到（size＋mtime_ns 前後一致）")

# ── ㊱ 世界賽後切去隔年的局（spill）也算我們有（2026-11-11 #2948）──
# 真實案例：LCP 2026-11-10 升降賽 3 局在 spill_2027.json，年度檔沒有 ⇒ 開賽滿 48h 後少局哨兵誤報。
_N36 = dt.datetime(2026, 11, 12, 14, 10)
_LCP36 = "LCP/2026 Season/Promotion"
_GAMES36 = [("2026-11-10 08:00", 1), ("2026-11-10 08:49", 2), ("2026-11-10 09:49", 3)]


def _spill36(root, games, year=2027):
    """按欄名寫 spill 表（一局 6 列，跟真實檔同形狀；去重要真的有作用）。"""
    raw = [list(COLS)]
    for t, g in games:
        for _ in range(6):
            cell = {"date": t + ":50", "league": "LCP", "blue_teamname": "SW", "red_teamname": "TG",
                    "game": str(g), "patch": "26.22"}
            raw.append([cell[c] for c in COLS])
    os.makedirs(os.path.join(root, "csv_cache"), exist_ok=True)
    io.open(os.path.join(root, "csv_cache", "spill_%d.json" % year), "w", encoding="utf-8").write(
        json.dumps(raw, ensure_ascii=False))


def _wiki36(since, timeout=90):
    return [{"ov": _LCP36, "dt": t, "t1": "SW", "t2": "TG", "g": g} for t, g in _GAMES36 if t[:10] >= since]


_rows26 = [("2026-11-01 08:00", "LCK", 1)]
_R36A = _year_root({2026: _rows26})                # 沒有 spill：正控制（修之前的狀況）
_R36B = _year_root({2026: _rows26})
_spill36(_R36B, _GAMES36)
_R36C = _year_root({2026: _rows26})                # spill 只收到 1 局：真的少局不可以被蓋掉
_spill36(_R36C, _GAMES36[:1])
_R36D = _year_root({2026: _rows26, 2027: [("2027-01-15 08:00", "LCK", 1)]})     # 隔年檔已長出來
_spill36(_R36D, _GAMES36)
_paths36 = lambda r, w=None: uh.lag_data_paths(_N36, window_d=w or uh.DAYCOUNT_WINDOW_D, root=r)

eq(_bn(_paths36(_R36A)), ["data_2026.js"], "㊱沒有 spill 檔 ⇒ 路徑跟以前一樣")
eq(_bn(_paths36(_R36B)), ["data_2026.js", "spill_2027.json"], "㊱有 spill、data_2027 還沒長 ⇒ 兩個都讀")
eq(_bn(_paths36(_R36D)), ["data_2026.js"], "㊱data_2027 已存在（spill 已併入）⇒ 不再讀 spill，免重複計數")
_stA36, _msA36 = uh.daycount_problems(_N36, _paths36(_R36A), fetch=_wiki36)
eq(_stA36, "bad", "㊱正控制：沒有 spill ⇒ 少局哨兵照報")
eq(any("LCP 2026-11-10 少 3 局" in m for m in _msA36), True, "㊱正控制：報的是 LCP 少 3 局")
_stB36, _msB36 = uh.daycount_problems(_N36, _paths36(_R36B), fetch=_wiki36)
eq((_stB36, _msB36), ("ok", []), "㊱局在 spill ⇒ 不算少局（一局 6 列要去重成 1 局）")
_stC36, _msC36 = uh.daycount_problems(_N36, _paths36(_R36C), fetch=_wiki36)
eq(_stC36, "bad", "㊱spill 只有 1 局 ⇒ 真的少 2 局照報（spill 不是免死金牌）")
eq(any("少 2 局" in m for m in _msC36), True, "㊱少局數字算到 spill 的 1 局")
_lpB36 = uh.lag_data_paths(_N36, root=_R36B)
_stL36, _msL36 = uh.lag_problems(_N36, _lpB36, fetch=_wiki36)
eq(_stL36, "ok", "㊱局在 spill ⇒ 逐聯賽落後不叫")
eq(any("我們最後比賽日 2026-11-10" in m and "還有 0 個" in m for m in _msL36), True,
   "㊱逐聯賽落後那行看得到 spill 的比賽日（不是「(無)」）")
for _r36 in (_R36A, _R36B, _R36C, _R36D):
    shutil.rmtree(_r36, ignore_errors=True)

# ── ㊲ lint_text 有跑卻讀不到摘要行 ⇒ 錯誤級不明，不可以當成 0（2026-12-03 #4135）──
# 真實案例：12-02 22:00 班（系統字碼頁 950）lint_text exit 0，摘要行是 cp950 位元組 ⇒ 日誌用 UTF-8 讀是一串 U+FFFD
# ⇒ lint_err＝None ⇒ 舊版印「lint 錯誤級：None」而且不進結論。素材照同一個機制做（先 cp950 編、再 UTF-8 解），不手打亂碼。
_SUM37 = "文本體檢：掃描 82788 條字串 → 錯誤 0、提醒 6911"
_MOJ37 = _SUM37.encode("cp950").decode("utf-8", "replace")
eq(("文本體檢" in _MOJ37, "�" in _MOJ37), (False, True), "㊲素材：cp950 位元組當 UTF-8 讀 ⇒ 摘要行字樣不見、滿是 U+FFFD")
_ST37 = lambda c: [("fetch_data", 1.0, 0), ("lint_text", 1.1, c)]          # noqa: E731
eq(uh.lint_verdict({"lint_err": 0, "steps": _ST37(0)}), ("0", []), "㊲有摘要行、錯誤 0 ⇒ 印 0、不叫")
eq(uh.lint_verdict({"lint_err": 3, "steps": _ST37(1)}), ("3", ["lint_text 錯誤級 3（應為 0）"]), "㊲有摘要行、錯誤 3 ⇒ 照舊進結論")
_s37, _b37 = uh.lint_verdict({"lint_err": None, "steps": _ST37(0)})
eq((_s37[:1], len(_b37), "讀不到摘要行" in (_b37 or [""])[0]), ("？", 1, True), "㊲有跑 exit 0 卻沒有摘要行 ⇒ 進結論（得到 %r）" % (_b37,))
eq(bool(None), False, "㊲對照：舊寫法 `if lg['lint_err']:` 對 None 是假 ⇒ 同一份輸入舊版不叫（這就是那個洞）")
_s37, _b37 = uh.lint_verdict({"lint_err": None, "steps": _ST37(1)})
eq((_s37[:1], _b37), ("？", []), "㊲有跑但 exit 1、沒有摘要行 ⇒ 顯示？、不重複叫（非零離開碼已點名）")
_s37, _b37 = uh.lint_verdict({"lint_err": None, "steps": [("fetch_data", 1.0, 0)]})
eq((_s37[:1], _b37), ("–", []), "㊲日誌沒有 lint_text 那一步（--only 手動跑）⇒ 不叫")
eq((uh.lint_verdict(None)[1], uh.lint_verdict({})[1]), ([], []), "㊲lg 是 None／空 dict 不炸、不叫")
eq(re.search(r"文本體檢：.*?錯誤 (\d+)、提醒 (\d+)", "\n".join(uh.lint_verdict({"steps": _ST37(0)})[1])), None,
   "㊲自我污染：健檢自己那句話折進日誌後，不會被 parse_log 讀成摘要行")

# ㊲ 端到端：parse_log 讀檔 → main() 的那一行與結論。沙盒日誌的步驟＝SEED_STEPS＋lint_text。
_real37 = (uh.ROOT, uh.BASE, uh.LOG, uh.CONSOLE, sys.argv)
_box37 = tempfile.mkdtemp(prefix="uh_lint_e2e_")


def _main37(lint_code, lint_body, fold=""):
    """lint_code＝None 表示日誌裡沒有 lint_text 那一步。回 (rc, 結論行, 快照那一行, 整份輸出)。"""
    io.open(uh.LOG, "w", encoding="utf-8").write(
        "==== run_update %s（並行 4）====\n" % time.strftime("%Y-%m-%d %H:%M:%S")
        + "".join("---- %s（1.0s，exit 0）----\n" % n for n in SEED_STEPS)
        + ("" if lint_code is None else "---- lint_text（1.1s，exit %d）----\n" % lint_code)
        + lint_body + "\n未審定的可疑同名 0\n守門通過\n   1111111..2222222  main -> main\n" + fold)
    json.dump({"at": "2026-12-02 22:07", "counts": {"soloq.players": 1}}, io.open(uh.BASE, "w", encoding="utf-8"))
    sys.argv = ["update_health.py", "--no-live", "--no-lag", "--no-save"]
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = uh.main()
    out = buf.getvalue()
    concl = [l for l in out.splitlines() if l.startswith("結論：")]
    snap = [l for l in out.splitlines() if "lint 錯誤級：" in l]
    return rc, (concl[0] if concl else ""), (snap[0] if snap else ""), out


try:
    seed_clean_repo(_box37)
    point_clean(_box37)
    uh.LOG = os.path.join(_box37, "update_log.txt")
    uh.CONSOLE = os.path.join(_box37, "update_console.txt")
    rc, concl, snap, outA37 = _main37(0, _SUM37)
    eq((rc, concl, snap.endswith("lint 錯誤級：0")), (0, "結論：✓ 沒有異常", True),
       "㊲e2e A 前提：摘要行正常 ⇒ 乾淨（否則後面的紅字不知道是誰的）%s" % ("" if rc == 0 else "\n" + outA37))
    rc, concl, snap, outB37 = _main37(0, _MOJ37)
    eq((rc, "讀不到摘要行" in concl, "lint 錯誤級：？" in snap, "None" in snap), (1, True, True, False),
       "㊲e2e B：同一份日誌、只把摘要行換成 cp950 亂碼 ⇒ 進結論、那一行印？不印 None（得到 %r／%r）" % (concl, snap))
    rc, concl, snap, out = _main37(0, "")
    eq((rc, "讀不到摘要行" in concl), (1, True), "㊲e2e B2：lint_text exit 0 但什麼都沒印 ⇒ 一樣進結論")
    rc, concl, snap, out = _main37(1, "Traceback 之類的（這裡不放真的 Traceback 字樣，免得多一條紅字）")
    eq((rc, "非零離開碼：lint_text(1)" in concl, "讀不到摘要行" in concl, "lint 錯誤級：？" in snap), (1, True, False, True),
       "㊲e2e C：exit 1 沒有摘要行 ⇒ 只由非零離開碼點名一次（得到 %r）" % concl)
    rc, concl, snap, out = _main37(None, "")
    eq((rc, concl, "lint 錯誤級：–" in snap), (0, "結論：✓ 沒有異常", True), "㊲e2e D：日誌沒有 lint_text 那一步 ⇒ 不叫（得到 %r）" % concl)
    rc, concl, snap, out = _main37(1, _SUM37.replace("錯誤 0", "錯誤 2"))
    eq((rc, "lint_text 錯誤級 2（應為 0）" in concl, snap.endswith("lint 錯誤級：2")), (1, True, True), "㊲e2e E：錯誤 2 照舊進結論")
    rc, conclF, snapF, out = _main37(0, _MOJ37, fold=outB37 * 3)
    rcB, conclB, snapB, _ = _main37(0, _MOJ37)
    eq((rc, conclF, snapF), (rcB, conclB, snapB), "㊲e2e F：B 的整份輸出折進日誌三次，結論與那一行一字不差（不自我污染）")
finally:
    uh.ROOT, uh.BASE, uh.LOG, uh.CONSOLE, sys.argv = _real37
    shutil.rmtree(_box37, ignore_errors=True)
eq((uh.ROOT, uh.BASE), (ROOT, _REAL_BASE_PATH), "㊲ ROOT／BASE 已還原成真 repo")
eq(_stat_of(_REAL_BASE_PATH), _REAL_BASE_STAT, "㊲真的 UPDATE_BASELINE.json 沒被寫到（size＋mtime_ns 前後一致）")

# ── ㊳ 更新有跑、日誌裡卻沒有守門結論 ⇒ 守門／push 都不明，不可以只印「？」（2026-12-03 #4136）──
# 跟 ㊲ 同一型：舊版那一格印「？」、結論照樣「✓ 沒有異常」，而且「守門過了卻沒 push」那條掛在 preflight_ok 底下
# ⇒ 守門結論讀不到的那一班 push 也沒人看。_GOK38／_GNG38＝parse_log 拿來判守門的那兩個字樣。
_GOK38 = "守門" + "通過"
_GNG38 = "PREFLIGHT " + "FAILED"
_LG38 = lambda **k: dict({"runs": [("2026-12-03 10:00:01", "4")], "steps": [("fetch_data", 1.0, 0)],      # noqa: E731
                          "preflight_ok": False, "preflight_fail": False, "pushed": False}, **k)
eq(uh.gate_verdict(_LG38(preflight_ok=True), 30, True), ("✓", []), "㊳有通過字樣 ⇒ ✓、不叫")
eq(uh.gate_verdict(_LG38(preflight_fail=True), 30, True), ("✗ FAILED", []), "㊳有 FAILED 字樣 ⇒ ✗（「preflight 失敗、沒有 push」由 main 原本那條叫，不重複）")
eq(uh.gate_verdict(_LG38(preflight_ok=True, preflight_fail=True), 30, False)[0], "✗ FAILED", "㊳兩種字樣都有 ⇒ 失敗優先（照舊）")
_s38, _b38 = uh.gate_verdict(_LG38(), 30, True)
eq((_s38[:1], len(_b38), "沒有守門的結論行" in (_b38 or [""])[0]), ("？", 1, True),
   "㊳publish.bat 叫的、更新有跑、兩種字樣都沒有 ⇒ 進結論（得到 %r）" % (_b38,))
_s38, _b38 = uh.gate_verdict(_LG38(), 30, False)
eq((_s38[:1], _b38, "可能還在跑" in _s38), ("？", [], True), "㊳手動跑、run_update 才開始 30 分鐘 ⇒ 可能還在跑，不判（但那一格講明原因）")
_s38, _b38 = uh.gate_verdict(_LG38(), uh.GATE_GRACE_MIN + 1, False)
eq((len(_b38), "斷了" in (_b38 or [""])[0]), (1, True), "㊳手動跑、過了寬限還沒有結論 ⇒ 進結論，並指出是 publish.bat 中途斷了那一型")
eq(len(uh.gate_verdict(_LG38(), None, False)[1]), 1, "㊳手動跑、日誌年齡不明 ⇒ 證明不了還在跑，照樣進結論")
_keep38 = uh.GATE_GRACE_MIN
uh.GATE_GRACE_MIN = 0
eq(len(uh.gate_verdict(_LG38(), 1, False)[1]), 1, "㊳寬限是呼叫時才取模組常數（歸零後 1 分鐘就判；#96 的教訓）")
uh.GATE_GRACE_MIN = _keep38
eq(len(uh.gate_verdict(_LG38(), 1, False, grace_min=0)[1]), 1, "㊳grace_min 參數可以直接給")
eq((uh.gate_verdict(_LG38(runs=[]), 999, True)[1], uh.gate_verdict(_LG38(steps=[]), 999, True)[1]), ([], []),
   "㊳沒開始跑／一步都沒跑完 ⇒ 不重複叫（run_problems 已經報了）")
eq((uh.gate_verdict(None, 999, True), uh.gate_verdict({}, None, False)), (("？", []), ("？", [])), "㊳lg 是 None／空 dict 不炸、不叫")
_m38a = (uh.gate_verdict(_LG38(), 999, True)[1] or [""])[0]
_m38b = (uh.gate_verdict(_LG38(pushed=True), 999, True)[1] or [""])[0]
eq(("也沒有 push 成功的字樣" in _m38a, "日誌裡有 push 成功的字樣" in _m38b, _m38a != _m38b), (True, True, True),
   "㊳訊息分得出「連 push 都沒有」（多半是班次斷了）和「有 push」（多半是結論行讀不到）")
_all38 = "\n".join(uh.gate_verdict(_LG38(pushed=p), a, f)[0] + "\n".join(uh.gate_verdict(_LG38(pushed=p), a, f)[1])
                   for p in (True, False) for a in (1, 999, None) for f in (True, False))
eq((_GOK38 in _all38, _GNG38 in _all38, "-> main" in _all38), (False, False, False),
   "㊳自我污染：健檢自己那幾句話折進日誌後，不會被 parse_log 讀成守門結論或 push 成功")

# ㊳ 端到端：parse_log 讀檔 → main() 的那一行與結論。
_real38 = (uh.ROOT, uh.BASE, uh.LOG, uh.CONSOLE, sys.argv)
_box38 = tempfile.mkdtemp(prefix="uh_gate_e2e_")
_PUSH38 = "   1111111..2222222  main -> main\n"


def _main38(gate_text, push=True, ago_min=0, from_publish=True, fold=""):
    """gate_text＝守門那一步在日誌裡留下的字（""＝什麼都沒有）。回 (rc, 結論行, 快照那一行, 整份輸出)。"""
    io.open(uh.LOG, "w", encoding="utf-8").write(
        "==== run_update %s（並行 4）====\n" % time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - ago_min * 60))
        + "".join("---- %s（1.0s，exit 0）----\n" % n for n in SEED_STEPS)
        + "---- lint_text（1.1s，exit 0）----\n" + _SUM37 + "\n未審定的可疑同名 0\n"
        + gate_text + "\n" + (_PUSH38 if push else "") + fold)
    json.dump({"at": "2026-12-02 22:07", "counts": {"soloq.players": 1}}, io.open(uh.BASE, "w", encoding="utf-8"))
    sys.argv = ["update_health.py", "--no-live", "--no-lag", "--no-save"] + (["--from-publish"] if from_publish else [])
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = uh.main()
    out = buf.getvalue()
    concl = [l for l in out.splitlines() if l.startswith("結論：")]
    snap = [l for l in out.splitlines() if "lint 錯誤級：" in l]
    return rc, (concl[0] if concl else ""), (snap[0] if snap else ""), out


try:
    seed_clean_repo(_box38)
    point_clean(_box38)
    uh.LOG = os.path.join(_box38, "update_log.txt")
    uh.CONSOLE = os.path.join(_box38, "update_console.txt")
    _TICK38 = "✓ %s，可以推送。" % _GOK38                    # preflight_check.py 最後那句 print 的原樣
    rc, concl, snap, outA38 = _main38(_TICK38)
    eq((rc, concl, "守門：✓／push：✓" in snap), (0, "結論：✓ 沒有異常", True),
       "㊳e2e A 前提：結論行正常 ⇒ 乾淨（否則後面的紅字不知道是誰的）%s" % ("" if rc == 0 else "\n" + outA38))
    rc, concl, snap, outB38 = _main38("✓ 檢查都過了，可以推送。")
    eq((rc, "沒有守門的結論行" in concl, "守門：？" in snap, "日誌裡有 push 成功的字樣" in concl), (1, True, True, True),
       "㊳e2e B：同一份日誌、只把結論行的字樣改掉（有人改了 preflight 最後那句）⇒ 進結論（得到 %r／%r）" % (concl, snap))
    _MOJ38 = (_GOK38 + "，可以推送。").encode("cp950").decode("utf-8", "replace")
    eq((_GOK38 in _MOJ38, "�" in _MOJ38), (False, True), "㊳素材：cp950 位元組當 UTF-8 讀 ⇒ 字樣不見、滿是 U+FFFD")
    rc, concl, snap, out = _main38(_MOJ38)
    eq((rc, "沒有守門的結論行" in concl), (1, True), "㊳e2e B2：結論行是 cp950 亂碼 ⇒ 一樣進結論")
    rc, concl, snap, outB3_38 = _main38("", push=False)
    eq((rc, "沒有守門的結論行" in concl, "也沒有 push 成功的字樣" in concl), (1, True, True),
       "㊳e2e B3：publish.bat 叫的、守門與 push 什麼都沒留 ⇒ 進結論，並講明連 push 都沒有（得到 %r）" % concl)
    rc, concl, snap, out = _main38("", push=False, from_publish=False)
    eq((rc, concl, "可能還在跑" in snap), (0, "結論：✓ 沒有異常", True),
       "㊳e2e C：手動跑、run_update 剛開始、還沒有守門 ⇒ 不叫（那一班可能還在跑；得到 %r）" % concl)
    rc, concl, snap, out = _main38("", push=False, ago_min=uh.GATE_GRACE_MIN + 20, from_publish=False)
    eq((rc, "沒有守門的結論行" in concl, "斷了" in concl), (1, True, True),
       "㊳e2e D：手動跑、同一份日誌但 run_update 是 %d 分鐘前 ⇒ 進結論（班次中途斷了那一型；得到 %r）" % (uh.GATE_GRACE_MIN + 20, concl))
    rc, concl, snap, out = _main38(_TICK38, ago_min=uh.GATE_GRACE_MIN + 20, from_publish=False)
    eq(("沒有守門的結論行" in concl, "守門：✓" in snap), (False, True),
       "㊳e2e D 對照：同樣是 %d 分鐘前、但有結論行 ⇒ 這一條不叫（D 的紅字是守門那格的，不是日誌太舊）" % (uh.GATE_GRACE_MIN + 20))
    rc, concl, snap, out = _main38(_GNG38 + " - push skipped. see update_log.txt", push=False)
    eq((rc, "preflight 失敗、沒有 push" in concl, "沒有守門的結論行" in concl, "守門：✗ FAILED" in snap), (1, True, False, True),
       "㊳e2e E：守門擋下 ⇒ 照舊只由原本那條叫一次（得到 %r）" % concl)
    rc, conclF, snapF, out = _main38("", push=False, fold=(outB38 + outB3_38) * 3)
    rcB, conclB, snapB, _ = _main38("", push=False)
    eq((rc, conclF, snapF), (rcB, conclB, snapB), "㊳e2e F：B 與 B3 的整份輸出折進日誌三次，結論與那一行一字不差（不自我污染）")
finally:
    uh.ROOT, uh.BASE, uh.LOG, uh.CONSOLE, sys.argv = _real38
    shutil.rmtree(_box38, ignore_errors=True)
eq((uh.ROOT, uh.BASE), (ROOT, _REAL_BASE_PATH), "㊳ ROOT／BASE 已還原成真 repo")
eq(_stat_of(_REAL_BASE_PATH), _REAL_BASE_STAT, "㊳真的 UPDATE_BASELINE.json 沒被寫到（size＋mtime_ns 前後一致）")

# ── ㊴ 可疑同名那一行要進結論：>0／算不出來／賽事碼沒登記（2026-12-03 #4137）──
# 舊版 main() 對這一行只有 print、bad 一條都不加。getattr 墊片＝舊版沒有這兩支時要「紅」不要「炸」（#4136 的教訓）。
_dv39 = getattr(uh, "dup_verdict", lambda *a, **k: [])
_pu39 = getattr(uh, "parse_dup_unknown", lambda t: "")
_UNKHEAD39 = "[check_player_dup] ⚠ 賽事碼" + "沒登記"
_UNK39 = _UNKHEAD39 + "（既不在 GROUP 也不在 INTL，會被當成獨立大區）：ZZQ(12)、DCup(3)"
_DUP39 = lambda n: "[check_player_dup] 選手 ID 4125 個，未審定的可疑同名 %d 個" % n        # noqa: E731
eq(_pu39(_UNK39 + "\n" + _DUP39(0)), "ZZQ(12)、DCup(3)", "㊴parse：賽事碼沒登記那行 ⇒ 冒號後的字")
eq((_pu39(_DUP39(0)), _pu39(""), _pu39(None)), ("", "", ""), "㊴parse：沒有那行／空字串／None ⇒ 空字串、不炸")
eq(_pu39(_UNKHEAD39 + "（…）：\n" + _DUP39(0)), "", "㊴parse：冒號後面是空的 ⇒ 不會把下一行吞進來")
eq((_dv39(0, 0, ""), _dv39(10, 0, ""), _dv39(None, 0, "")), ([], [], []), "㊴現況 0 ⇒ 不叫（快照 10 是舊帳、沒有快照也一樣）")
_b39 = _dv39(0, 3, "")
eq((len(_b39), "可疑同名 3 個還沒審定" in (_b39 or [""])[0], "現況重算" in (_b39 or [""])[0]), (1, True, True),
   "㊴現況 3（快照 0）⇒ 進結論，並講明是現況（得到 %r）" % (_b39,))
_b39 = _dv39(4, None, "重算逾時（>180s）")
eq((len(_b39), "可疑同名 4 個還沒審定" in (_b39 or [""])[0], "那一班日誌的舊數字" in (_b39 or [""])[0]), (1, True, True),
   "㊴現況算不出來、快照 4 ⇒ 退回快照照樣進結論（得到 %r）" % (_b39,))
eq(_dv39(0, None, "重算逾時（>180s）"), [], "㊴現況算不出來、快照 0 ⇒ 不叫（那一行自己會講是舊數字）")
_b39 = _dv39(None, None, "重算失敗：OSError")
eq((len(_b39), "算不出來" in (_b39 or [""])[0], "重算失敗：OSError" in (_b39 or [""])[0]), (1, True, True),
   "㊴有重算卻失敗、日誌也沒有摘要行 ⇒ 數字不明進結論，帶上失敗原因（得到 %r）" % (_b39,))
_STEP39 = lambda c: {"steps": [("fetch_data", 1.0, 0), ("check_player_dup", 2.9, c)]}        # noqa: E731
_b39 = _dv39(None, None, "", "", True, _STEP39(0))
eq((len(_b39), "讀不到摘要行" in (_b39 or [""])[0]), (1, True), "㊴--no-live、日誌有那一步 exit 0 卻沒有摘要行 ⇒ 進結論（得到 %r）" % (_b39,))
eq((_dv39(None, None, "", "", True, _STEP39(1)), _dv39(None, None, "", "", True, {"steps": [("fetch_data", 1.0, 0)]}),
    _dv39(None, None, "", "", True, None)), ([], [], []),
   "㊴--no-live：那一步 exit≠0（非零離開碼已點名）／沒那一步（--only 的手動跑）／lg 是 None ⇒ 不叫、不炸")
eq(len(_dv39(5, None, "", "", True, _STEP39(0))), 1, "㊴--no-live、快照 5 ⇒ 進結論")
_b39 = _dv39(0, 0, "", "ZZQ(12)、DCup(3)")
eq((len(_b39), "賽事碼未登記：ZZQ(12)、DCup(3)" in (_b39 or [""])[0]), (1, True), "㊴數字是 0 但賽事碼沒登記 ⇒ 進結論（得到 %r）" % (_b39,))
eq(len(_dv39(2, 2, "", "ZZQ(1)")), 2, "㊴兩件事同時成立 ⇒ 兩條都叫")
_all39 = "\n".join("\n".join(_dv39(s, l, e, u, nl, _STEP39(0)))
                   for s in (None, 0, 7) for l in (None, 0, 7) for e in ("", "重算逾時（>180s）")
                   for u in ("", "ZZQ(12)") for nl in (True, False))
eq((uh.parse_dup_quiet(_all39), _pu39(_all39), len(_all39) > 200), (None, "", True),
   "㊴自我污染：健檢自己那幾句話折進日誌後，不會被讀成可疑同名的快照或賽事碼沒登記那行")

# ㊴ 素材取自真的 check_player_dup.main()（只把 scan／score／審定檔換成假的；兩句 print 是原樣）——
# 手打的樣本跟真的輸出對不上時，上面那些條全綠也沒有意義。
# check_player_dup 一 import 就會看 sys.stdout 的編碼、不是 UTF-8 就拿 sys.stdout.buffer 重包一層；
# 突變對照（autopilot/_r48_mutate.py／_r49_mutate.py）是把整份測試包在 redirect_stdout(StringIO) 裡跑的，
# StringIO 沒有 .buffer ⇒ 這一行直接 AttributeError、原版基線就紅、15 個突變全部「被抓到」卻沒有意義（#4137 中斷前留下的狀態）。
# import 那一下先換成一個 UTF-8 的假 stdout（它就不會重包），import 完原樣還回去——哪一種跑法 sys.stdout 都不會被它換掉。
_so39 = sys.stdout
sys.stdout = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
try:
    import check_player_dup as _cpd39          # noqa: E402
finally:
    sys.stdout = _so39
eq(sys.stdout is _so39, True, "㊴ import check_player_dup 前後 sys.stdout 是同一個（沒被它重包）")
_real_cpd39 =(_cpd39.scan, _cpd39.score, _cpd39.load_disambig, list(sys.argv))


def _cpd_out39(lgs, sc):
    _cpd39.scan = lambda: dict(("P%d" % i, {"segs": [{"lg": g}], "sameday": []}) for i, g in enumerate(lgs))
    _cpd39.score = lambda name, info: (sc, ["測試"])
    _cpd39.load_disambig = lambda: ({}, set())
    sys.argv = ["check_player_dup.py", "--quiet"]
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        _cpd39.main()
    return buf.getvalue()


try:
    _o39 = _cpd_out39(["LCK", "ZZQ9", "ZZQ9", "WLDs"], 0)
    eq((uh.parse_dup_quiet(_o39), _pu39(_o39)), (0, "ZZQ9(2)"), "㊴真輸出：沒登記的賽事碼 ZZQ9 ⇒ 數字 0、那一行讀得到（輸出 %r）" % _o39)
    _o39 = _cpd_out39(["LCK", "LPL"], 99)
    eq((uh.parse_dup_quiet(_o39), _pu39(_o39)), (2, ""), "㊴真輸出對照：賽事碼都登記了、兩位可疑 ⇒ 數字 2、沒有那一行（輸出 %r）" % _o39)
finally:
    _cpd39.scan, _cpd39.score, _cpd39.load_disambig = _real_cpd39[:3]
    sys.argv = _real_cpd39[3]

# ㊴ 端到端：parse_log 讀檔 → main() 的那一行與結論。live＝假的現況出口（None＝帶 --no-live）。
_real39 = (uh.ROOT, uh.BASE, uh.LOG, uh.CONSOLE, sys.argv, uh.live_dup)
_box39 = tempfile.mkdtemp(prefix="uh_dup_e2e_")
_LIVE_CALLS39 = []


def _main39(dup_text, live=None, step=True, fold=""):
    """dup_text＝check_player_dup 那一步在日誌裡留下的字。回 (rc, 結論行, 可疑同名那一行, 整份輸出)。"""
    io.open(uh.LOG, "w", encoding="utf-8").write(
        "==== run_update %s（並行 4）====\n" % time.strftime("%Y-%m-%d %H:%M:%S")
        + "".join("---- %s（1.0s，exit 0）----\n" % n for n in SEED_STEPS)
        + ("---- check_player_dup（2.9s，exit 0）----\n" if step else "") + dup_text + "\n"
        + "---- lint_text（1.1s，exit 0）----\n" + _SUM37 + "\n"
        + "✓ %s，可以推送。\n" % _GOK38 + _PUSH38 + fold)
    json.dump({"at": "2026-12-02 22:07", "counts": {"soloq.players": 1}}, io.open(uh.BASE, "w", encoding="utf-8"))
    sys.argv = ["update_health.py", "--no-lag", "--no-save", "--from-publish"] + (["--no-live"] if live is None else [])

    def _fake(timeout=None):
        _LIVE_CALLS39.append(live)
        # 舊版 main() 寫的是 `_live, _err = live_dup()`：給它三個值會丟 ValueError（炸）而不是紅 ⇒ 對照組只給前兩個
        return live if hasattr(uh, "dup_verdict") else live[:2]
    uh.live_dup = _fake
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = uh.main()
    out = buf.getvalue()
    concl = [l for l in out.splitlines() if l.startswith("結論：")]
    line = [l for l in out.splitlines() if l.startswith("可疑同名：")]
    return rc, (concl[0] if concl else ""), (line[0] if line else ""), out


try:
    seed_clean_repo(_box39)
    point_clean(_box39)
    uh.LOG = os.path.join(_box39, "update_log.txt")
    uh.CONSOLE = os.path.join(_box39, "update_console.txt")
    rc, concl, line, outA39 = _main39(_DUP39(0), live=(0, "", ""))
    eq((rc, concl, line), (0, "結論：✓ 沒有異常", "可疑同名：0（現況重算）"),
       "㊴e2e A 前提：日誌 0、現況 0 ⇒ 乾淨（否則後面的紅字不知道是誰的）%s" % ("" if rc == 0 else "\n" + outA39))
    rc, concl, line, outB39 = _main39(_DUP39(0), live=(3, "", ""))
    eq((rc, "可疑同名 3 個還沒審定" in concl), (1, True), "㊴e2e B：那一班之後現況變成 3 ⇒ 進結論（得到 %r）" % concl)
    rc, concl, line, out = _main39(_DUP39(3), live=(0, ""))
    eq((rc, concl), (0, "結論：✓ 沒有異常"), "㊴e2e B 對照：日誌 3、現況已審定完是 0 ⇒ 舊帳不叫（假出口只回兩個值也不炸；得到 %r）" % concl)
    rc, concl, line, outC39 = _main39(_DUP39(3))
    eq((rc, "可疑同名 3 個還沒審定" in concl, "那一班日誌的舊數字" in concl), (1, True, True),
       "㊴e2e C：--no-live、日誌 3 ⇒ 進結論並講明是舊數字（得到 %r）" % concl)
    rc, concl, line, outD39 = _main39("", live=(None, "重算逾時（>180s）"))
    eq((rc, "可疑同名現況算不出來" in concl, line[:6]), (1, True, "可疑同名：？"),
       "㊴e2e D：重算失敗、日誌也沒有摘要行 ⇒ 那一行印「？」而且進結論（得到 %r／%r）" % (concl, line))
    rc, concl, line, out = _main39(_DUP39(0), live=(None, "重算逾時（>180s）"))
    eq((rc, concl, "那一班日誌的舊數字" in line), (0, "結論：✓ 沒有異常", True),
       "㊴e2e D 對照：重算失敗但日誌有 0 ⇒ 退回快照、不叫（得到 %r）" % concl)
    _MOJ39 = _DUP39(0).encode("cp950", "replace").decode("utf-8", "replace")
    eq(uh.parse_dup_quiet(_MOJ39), None, "㊴素材：摘要行的 cp950 位元組當 UTF-8 讀 ⇒ 讀不到數字")
    rc, concl, line, outE39 = _main39(_MOJ39)
    eq((rc, "check_player_dup 有跑（exit 0）卻讀不到摘要行" in concl), (1, True),
       "㊴e2e E：--no-live、那一步 exit 0、摘要行是亂碼 ⇒ 進結論（得到 %r）" % concl)
    rc, concl, line, out = _main39("", step=False)
    eq((rc, concl, line[:6]), (0, "結論：✓ 沒有異常", "可疑同名：？"),
       "㊴e2e E 對照：--no-live、日誌根本沒有那一步 ⇒ 不叫（得到 %r）" % concl)
    rc, concl, line, outF39 = _main39(_DUP39(0), live=(0, "", "ZZQ(12)"))
    eq((rc, "賽事碼未登記：ZZQ(12)" in concl, "└ ⚠" in outF39), (1, True, True),
       "㊴e2e F：現況 0 但賽事碼沒登記 ⇒ 進結論、那一行底下也印（得到 %r）" % concl)
    rc, concl, line, outF2_39 = _main39(_UNK39 + "\n" + _DUP39(0))
    eq((rc, "賽事碼未登記：ZZQ(12)、DCup(3)" in concl), (1, True), "㊴e2e F2：--no-live、日誌裡有那一行 ⇒ 進結論（得到 %r）" % concl)
    rc, concl, line, out = _main39(_UNK39 + "\n" + _DUP39(0), live=(0, "", ""))
    eq((rc, concl), (0, "結論：✓ 沒有異常"), "㊴e2e F 對照：日誌裡有那一行、但現況已經登記好 ⇒ 只信現況、不叫（得到 %r）" % concl)
    rc, concl, line, out = _main39(_UNK39 + "\n", live=(None, "重算逾時（>180s）"))
    eq((rc, "賽事碼未登記" in concl, "可疑同名現況算不出來" in concl), (1, True, True),
       "㊴e2e F3：重算失敗 ⇒ 賽事碼那一行退回日誌快照，兩條都叫（得到 %r）" % concl)
    _fold39 = (outB39 + outC39 + outD39 + outE39 + outF39 + outF2_39) * 3
    rc, conclG, lineG, out = _main39("", step=False, fold=_fold39)
    eq((rc, conclG, lineG[:6]), (0, "結論：✓ 沒有異常", "可疑同名：？"),
       "㊴e2e G：六份紅的輸出折進日誌三次（日誌本身沒有那一步）⇒ 快照仍是「？」、結論仍乾淨（不自我污染；得到 %r）" % conclG)
    eq(len([x for x in _LIVE_CALLS39 if x is not None]) >= 6, True, "㊴假的現況出口真的有被 main() 走到（得到 %d 次）" % len(_LIVE_CALLS39))
finally:
    uh.ROOT, uh.BASE, uh.LOG, uh.CONSOLE, sys.argv, uh.live_dup = _real39
    shutil.rmtree(_box39, ignore_errors=True)
eq((uh.ROOT, uh.BASE), (ROOT, _REAL_BASE_PATH), "㊴ ROOT／BASE 已還原成真 repo")
eq(_stat_of(_REAL_BASE_PATH), _REAL_BASE_STAT, "㊴真的 UPDATE_BASELINE.json 沒被寫到（size＋mtime_ns 前後一致）")

# ── ⓪ 收尾：整份測試沒有任何一次撞到封鎖器（被 wiki_days 的 except 吞掉的也算），
#    而且假出口真的有被 main() 走到（⑫⑮ 都沒帶 --no-lag）——否則上一條可能只是 main 根本沒接逐聯賽落後。
eq(NET_HITS, [], "⓪整份測試沒有任何一次真的去連外（有人漏接了出口）")
eq(len(WIKI_CALLS) >= 4, True, "⓪⑫⑮ 那四次 main() 都走到接管的 wiki 出口（得到 %d 次）" % len(WIKI_CALLS))
uh.wiki_rows = _real_wiki_rows
# ── ㉟ 班次留底目錄真的被接管（2026-11-02 #2450）──
eq(os.path.abspath(uh.SHIFT_LOG_DIR).lower().startswith(os.path.abspath(ROOT).lower()), False,
   "㉟SHIFT_LOG_DIR 沒有指著真實 repo")
_fail35 = ("---- fetch_soloq_update（86.5s，exit 0）----\n"
           "⏱ 批次預抓 14s：435 個帳號\n⚡ dpm 熔斷小結：432 個帳號這一班沒問（223 位選手）\n")
eq(uh.obgg_shift_states(state_of=uh.dpm_fuse_state), [], "㉟沙盒一開始是空的（真實留底有 60 班，漏接這裡就不是空的）")
for _k35 in ("20991231_1000", "20991231_2200"):
    io.open(os.path.join(_SHIFT_BOX, "update_log_%s.txt" % _k35), "w", encoding="utf-8").write(_fail35)
_line35, _bad35 = uh.dpm_fuse_problems(uh.obgg_shift_states(state_of=uh.dpm_fuse_state))
eq(any("20991231_1000" in str(x) for x in _bad35), True, "㉟正例：只有沙盒才有的 2 班熔斷，預設路徑讀得到")
shutil.rmtree(_SHIFT_BOX, ignore_errors=True)

_restore_net_all()

print("update_health 回歸測試：通過 %d 條" % OK[0] + ("" if not NG else "，失敗 %d 條" % len(NG)))
for m in NG:
    print("   ✗ " + m)
sys.exit(1 if NG else 0)
