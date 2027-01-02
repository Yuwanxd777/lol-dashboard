# -*- coding: utf-8 -*-
"""每日資料更新（10:00／22:00 publish.bat）的健檢——線 3「準確度與速度」的固定尺（2026-09-06）。

讀最近一次 update_log.txt 與產出的資料檔，印一份短報告，並把數字存進 autopilot/UPDATE_BASELINE.json
供下一次比對。**只讀**（只寫 UPDATE_BASELINE.json）。

看什麼：
  有跑  ‧ **這份日誌是不是這一班寫的**（2026-09-07 #47）——日誌裡有沒有 run_update、有沒有步驟、
          run 的開始時間距現在多久。publish.bat 呼叫時帶 --from-publish 才判新鮮度（手動跑只顯示）
  速度  ‧ run_update 開始時間、有沒有退回循序、各階段並行是否炸掉（traceback）
        ‧ 最久的 8 步、非零離開碼的步驟、管線總時長（run_update 開始 → 「資料更新時間」那行）
  準確  ‧ data_YYYY.js（**全部 14 年**）列數不可比基準少（縮水＝來源掛了或過濾壞了）
        ‧ 基準是「已知良好的高水位」：縮水不會寫回基準，會一直報到 --accept 認可為止
        ‧ **最新一場比賽是哪一天**（2026-09-10 #98）——列數只擋得住「變少」，擋不住「不再變多」：
          來源停更（OE 的 Drive CSV 沒再更新／service account 失效）時列數會**剛好等於基準**，
          舊版報告一路印「✓ 沒有異常」。現在多印一行「最新一場比賽 YYYY-MM-DD（N 天前）」，
          並在**日期倒退**（＝比賽被刪或解析壞了，硬性）或**超過 STALE_DAYS**時列為異常
        ‧ **遊戲版本有沒有往前走**（2026-09-10 #99）——同一種病的另一個入口：run_update 跑
          `fetch_patches --skip-discover`，新版本靠猜 URL slug 抓，官方換格式（26.04 換過一次）
          就會靜靜地抓不到，patches.js 停在舊版而列數一列不少。拿**獨立來源** DDragon
          （skills.js 的 v／assets.js 的 years，每班現抓 versions.json）對照版本改動最新版
        ‧ **根目錄 50 幾個資料檔的 bytes**（2026-09-10 #100）——上面那 18 個指標之外的
          career／wiki_patches／leaguepedia／soloq_builds／side_sel_20xx／skills／assets…
          一個都沒被量過；順帶補上「基準有、這次連鍵都不見了」＝**檔案整個消失**
        ‧ soloq.js 選手數／有排名數、side_sel.js 局數、lint_text 錯誤級
        ‧ **積分逐場有沒有往前走**（2026-09-16 #143）——上面那三個 soloq 指標全是數量的高水位，
          dpm.lol／Riot 那頭壞掉時（API 改版、帳號錯配、逐場抓到 0 筆又不報錯）一個都不會動：
          檔案還是 425 個、選手還是 1096 位，只是每個檔的最後一局永遠停在壞掉那天。
          拿逐場檔自己的 "t"（Riot 帶進來的開打時間＝獨立證人）看全庫最新一局幾小時前
          （>SQF_STALE_H）與「距那一局 24 小時內也有新局」的檔數（<SQF_THIN_MIN；窗口釘在最新一局
          而不是現在，否則漏一整班就誤報）；只讀每檔開頭 8192 位元組
          （0.02s），判定落後時自動整檔重掃再下結論
        ‧ **可疑同名走現況重算**（2026-09-07 #49），不是讀日誌快照——審定是人在班與班之間補的
        ‧ preflight 有沒有過、有沒有 push
        ‧ **OBGG 帳號連續幾班沒更新**（2026-10-28 #2179）——外站掛掉時 fetch_obgg_accounts exit 0、
          帳號檔沿用舊版，上面全不動；≥2 班只提醒、≥14 班（一週）才列異常（讀當班日誌＋autopilot/shift_logs/）
        ‧ **Sheep Esports 直抓來源有沒有過時**（2026-11-22 #3541）——X 的內嵌時間軸換成凍結的舊精選時
          fetch_transfers 照樣 exit 0、「新增 0 則」；拿經 PTT 轉貼進來的同帳號推文（transfers.js extra）
          對照直抓累積檔的最新一則，轉貼的明顯比較新就提醒（只告知、不進結論；本機、不連外）

        ‧ **逐聯賽有沒有落後**（2026-09-16 #140）——上面全是全站指標，單一聯賽整段沒收
          （LPL 停三天）會被別的聯賽蓋過去：列數照樣天天變多、「最新一場」照樣是今天，
          18 個指標一個都不會叫。拿 Leaguepedia Cargo 當真相，比對六個一級聯賽
          「wiki 有、我們沒有」的比賽日；這是整份健檢**唯一**會連外的一項（~3 秒），
          wiki 掛掉只降級成「略過」，不影響其餘結論
        ‧ **同一天有沒有少局**（2026-09-17 #168）——逐聯賽落後只比「有哪些比賽日」、門檻 2 天，
          某一天少幾局或只落後 1 天它都印 ✓（#167 回放：CBLOL 08-15 缺兩局 16.5 天、
          LEC／LCS 09-12 缺四局 3.5 天，當時全是 ✓）。跟逐聯賽落後共用同一個 wiki 請求，
          只比開賽滿 48 小時的局、wiki 比我們多才算；只報不補
        ‧ **一級聯賽的局有沒有被當成「世界賽後」切去隔年**（2026-09-21 #181）——fetch_data.split_spill
          的截止點算錯時（#180：OE 把區域資格賽標成 WLDs），當年的聯賽局會整段進 csv_cache/spill_{隔年}.json，
          上面只會看到「落後」這個症狀。直接看 spill 檔：一級聯賽被切走、而且跟當年最後一局只隔 <30 天就報（本機、不連外）

用法：python scripts/update_health.py           # 報告＋更新基準
      python scripts/update_health.py --no-save # 只報告
      python scripts/update_health.py --accept  # 認可縮水（資料真的變少時才用），把現值寫成新基準
      python scripts/update_health.py --from-publish   # publish.bat 用：日誌不新鮮＝異常
      python scripts/update_health.py --no-live        # 跳過可疑同名的現況重算（省 ~3 秒）
      python scripts/update_health.py --no-soloqfresh  # 跳過積分逐場新鮮度（便宜路徑 0.02s，平常不必跳）
      python scripts/update_health.py --no-lag         # 跳過逐聯賽落後＋同一天少局＋國際賽（唯一連外的幾項、共用一個請求，省 ~3 秒）
"""
import collections
import datetime
import glob
import io
import json
import os
import re
import subprocess
import sys
import time

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG = os.path.join(ROOT, "update_log.txt")
BASE = os.path.join(ROOT, "autopilot", "UPDATE_BASELINE.json")


def js_obj(path):
    h = io.open(path, encoding="utf-8", errors="replace").read()
    m = re.search(r"=\s*(\{.*\}|\[.*\]);?\s*$", h, re.S)
    return json.loads(m.group(1)) if m else None


CONSOLE = os.path.join(ROOT, "update_console.txt")   # run_update 的 console（摘要＋traceback）；2026-09-06 起與 update_log 分開


def parse_log():
    if not os.path.exists(LOG):
        return None
    t = io.open(LOG, encoding="utf-8", errors="replace").read()
    # 2026-09-06 10:00 的教訓：update.bat 不能把 run_update 的輸出導進它自己會開的 update_log.txt
    # （Windows 檔案鎖 → PermissionError → 整條沒跑）。console 另存一檔，健檢兩個都看。
    if os.path.exists(CONSOLE):
        t += "\n" + io.open(CONSOLE, encoding="utf-8", errors="replace").read()
    r = {"runs": re.findall(r"==== run_update (\S+ \S+)（並行 (\d+)）====", t),
         "fallback_whole": t.count("run_update.py failed - falling back to sequential"),
         "stage_fallback": re.findall(r"⚠ 【(.+?)】並行執行炸掉", t),
         "tracebacks": t.count("Traceback (most recent call last)"),
         "steps": [(n, float(s), int(c)) for n, s, c in re.findall(r"---- (\S+)（([\d.]+)s，exit (-?\d+)）----", t)],
         "preflight_ok": "守門通過" in t, "preflight_fail": "PREFLIGHT FAILED" in t,
         "preflight_restored": re.findall(r"⚠ 守門還原：(\S+?)（", t),
         "pushed": bool(re.search(r"\n\s*[0-9a-f]{7,}\.\.[0-9a-f]{7,}\s+\S+ -> \S+", t)) or "-> main" in t
                   or "Everything up-to-date" in t,
         "lint_err": None, "dup": None, "done_at": None, "start_at": None}
    # #208：守門通過之後那一段有沒有 git push 失敗的字樣。只看守門之後——抓取步驟自己也可能印 fatal。
    # 字樣涵蓋 publish.bat 四個「不等人」設定各自的失敗訊息（終端不問／GCM 不彈／低速斷線）與被拒。
    _seg = t[t.rfind("守門通過"):] if "守門通過" in t else ""
    r["push_fail"] = bool(re.search(
        r"(?m)^\s*!\s*\[rejected\]|error: failed to push|fatal: unable to access|Authentication failed"
        r"|terminal prompts disabled|Cannot prompt because|Operation too slow|could not read Username"
        r"|remote end hung up|fatal: could not read", _seg))
    m = re.search(r"資料更新時間：.*?→ (\d{4}-\d{2}-\d{2} \d{2}:\d{2})", t)
    if m:
        r["done_at"] = m.group(1)
    m = re.search(r"==== (\d{4}/\d{1,2}/\d{1,2}) .*?(\d{1,2}:\d{2}):\d{2}", t)
    if r["runs"]:
        r["start_at"] = r["runs"][0][0]
    # lint_text 的摘要行長這樣：「文本體檢：掃描 81574 條字串 → 錯誤 0、提醒 7284」
    m = re.search(r"文本體檢：.*?錯誤 (\d+)、提醒 (\d+)", t)
    if m:
        r["lint_err"] = int(m.group(1)); r["lint_warn"] = int(m.group(2))
    m = re.search(r"未審定的可疑同名 (\d+)", t)
    if m:
        r["dup"] = int(m.group(1))
    r["dup_unknown"] = parse_dup_unknown(t)      # #4137：check_player_dup 的「⚠ 賽事碼沒登記」那行（沒有＝""）
    # 軟性項變少時要附的「日誌自己的解釋行」（#197）；函式定義在下面，呼叫時才查名字
    r["soft"] = soft_explain(t)
    return r


# ── 日誌快照 vs 現況（2026-09-07 #49）──────────────────────────────────────────
# 「守門／push／lint 錯誤級／可疑同名」是**那一班日誌寫下來的快照**，下面的資料量卻是**現況**，
# 兩種時間基準用同一種語氣印出來 ⇒ 讀的人分不出哪個數字現在還算數。
# 真的踩到（2026-09-07 18:1x）：10:00 那班報「可疑同名 10」，15:28 審定完早就是 0，
# 健檢每輪照樣印 10，迴圈追了一輪才發現是舊帳。反過來更糟——那班之後資料變髒、
# 快照仍印 0 就是**假綠**（跟 #47 讀到上一班日誌是同一種病）。
# 可疑同名便宜（整份掃 ~3 秒）且**會被人在班與班之間改動**（審定檔 player_disambig.json），
# 所以直接重算現況；lint 錯誤級留快照（掃 8 萬條字串太貴，來源也只有管線會動），但那行明講是快照。
DUP_TIMEOUT = 180


def parse_dup_quiet(text):
    """check_player_dup.py --quiet 的輸出 → 未審定可疑同名數（認不得回 None）。"""
    m = re.search(r"未審定的可疑同名 (\d+)", text or "")
    return int(m.group(1)) if m else None


def live_dup(timeout=DUP_TIMEOUT):
    """現況重算未審定可疑同名。回 (數字或 None, 說明)。

    永遠不丟例外：健檢是每輪都要能跑完的尺，不能被一個附帶指標弄死；算不出來就退回快照。
    子程序的 stdout 強制 utf-8（Windows 預設 cp950 會把中文摘要打亂 ⇒ 認不得輸出）。
    """
    exe = os.path.join(ROOT, "scripts", "check_player_dup.py")
    if not os.path.exists(exe):
        return None, "找不到 check_player_dup.py"
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    try:
        p = subprocess.Popen([sys.executable, exe, "--quiet"], cwd=ROOT, env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        out = p.communicate(timeout=timeout)[0]
    except Exception as e:
        try:
            p.kill()
        except Exception:
            pass
        return None, "重算失敗：%s" % (e.__class__.__name__,)
    text = (out or b"").decode("utf-8", "replace")
    n = parse_dup_quiet(text)
    if n is None:
        return None, "重算的輸出認不得（exit %s）" % p.returncode
    # 第三個值（#4137）：「賽事碼沒登記」那行冒號後的字（沒有＝""）。main 只取前兩個也不會壞。
    return n, "", parse_dup_unknown(text)


def dup_line(snapshot, live, err):
    """可疑同名那一行的字（純函式，好測）。live 是現況、snapshot 是日誌快照。"""
    if live is None:
        return "可疑同名：%s（那一班日誌的舊數字；%s）" % (
            "？" if snapshot is None else snapshot, err or "現況算不出來")
    if snapshot is None or snapshot == live:
        return "可疑同名：%d（現況重算）" % live
    return "可疑同名：%d（現況重算；那一班日誌是 %d，已經是舊帳）" % (live, snapshot)


# ── 可疑同名那一行從來不進結論（2026-12-03 精進迴圈 #4137；純函式，scripts/update_health_test.py ㊴ 在測）──
# 跟 lint_verdict／gate_verdict 同一型、而且更徹底：main() 對這一行只有 print，一條 bad 都不加 ⇒
#   ‧ 數字 > 0（同一個 ID 底下混了兩個人，選手頁／對位全算在一起）⇒ 結論照樣「✓ 沒有異常」、不留 HEALTH_ALERT.txt；
#     lint 錯誤級 > 0 會進結論，這一項 DAILY「線 3 正確性」同樣點名卻沒人看。
#   ‧ 現況重算失敗、日誌裡也沒有摘要行 ⇒ 印「？」，一樣不進結論（解析不到 ≠ 0）。
#   ‧ check_player_dup 自己印的「⚠ 賽事碼沒登記」（#2453：新賽事碼會自成一個大區、遮掉真的跨區訊號
#     ⇒ **數字是 0 也不能信**）exit 0、健檢完全不讀。
# 判定：
#   有數字（現況優先、算不出來退回快照）> 0   ⇒ 進結論
#   兩邊都沒有數字：有重算（沒帶 --no-live）    ⇒ 進結論（算不出來）
#                   --no-live、日誌有那一步 exit 0 ⇒ 進結論（有跑卻讀不到）
#                   --no-live、沒那一步／exit≠0   ⇒ 不叫（--only 的手動跑；非零由「非零離開碼」點名）
#   賽事碼沒登記那行有字                        ⇒ 進結論
# 這幾句會被 publish.bat `type` 折進 update_log.txt ⇒ 字樣刻意避開 parse_log／parse_dup_unknown 的兩條規則
# （「未審定的…N」與「[check_player_dup] ⚠ 賽事碼沒登記」），否則下一次健檢把自己的話讀成快照（#49）。
def parse_dup_unknown(text):
    """check_player_dup 的輸出／日誌全文 → 「賽事碼沒登記」那行冒號後的字（例 "AC(12)、DCup(3)"）；沒有那行回 ""。"""
    m = re.search(r"\[check_player_dup\] ⚠ 賽事碼沒登記[^：\n]*：[ \t]*(\S[^\n]*)", text or "")
    return m.group(1).strip() if m else ""


def dup_verdict(snapshot, live, err, unknown="", no_live=False, lg=None):
    """回 [異常…]。snapshot＝日誌快照、live＝現況重算（None＝沒算／算不出來）、unknown＝parse_dup_unknown 的結果。"""
    bad = []
    n = live if live is not None else snapshot
    if n:
        bad.append("可疑同名 %d 個還沒審定（%s）⇒ 同一個 ID 底下可能混了兩個人；明細：python scripts/check_player_dup.py，"
                   "判定寫進 scripts/player_disambig.json" % (n, "現況重算" if live is not None else "那一班日誌的舊數字"))
    elif n is None:
        if not no_live:
            bad.append("可疑同名現況算不出來（%s）、日誌裡也沒有那一步的摘要行 ⇒ 數字不明、不是 0"
                       "；補看：python scripts/check_player_dup.py --quiet" % (err or "原因不明"))
        else:
            codes = [c for nm, _, c in ((lg or {}).get("steps") or []) if nm == "check_player_dup"]
            if codes and codes[-1] == 0:
                bad.append("check_player_dup 有跑（exit 0）卻讀不到摘要行 ⇒ 那一班的可疑同名數不明、不是 0"
                           "（輸出不是 UTF-8？摘要行字樣被改？）；現況補看：python scripts/check_player_dup.py --quiet")
    if unknown:
        bad.append("check_player_dup 報賽事碼未登記：%s ⇒ 會被當成獨立大區、可能遮掉真的跨區同名（上面的數字是 0 也不能信）"
                   "；登記進 scripts/check_player_dup.py 的 INTL 或 GROUP" % unknown)
    return bad


# ── 「這一班到底有沒有真的跑」（純函式；scripts/update_health_test.py 在測）──────────
# 正常一班：10:00 開始、25~30 分鐘跑完，最壞那次退回循序 94 分鐘；健檢緊接在 push 之後跑。
# 失效那一班：日誌是上一班寫的 ⇒ 至少差 12 小時（兩班間隔）。240 分鐘落在中間，兩邊都有很大餘裕。
FRESH_MIN = 240


def start_ts(start_at):
    """日誌裡 run_update 的開始時間字串 → timestamp（壞格式／None 回 None）。"""
    if not start_at:
        return None
    try:
        return time.mktime(time.strptime(start_at, "%Y-%m-%d %H:%M:%S"))
    except ValueError:
        return None


def log_age_min(start_at, log_mtime, now_ts):
    """日誌有多舊（分鐘）。優先用日誌裡 run_update 的開始時間，沒有才退回檔案 mtime。

    為什麼優先用內容而不是 mtime：publish.bat 在健檢跑完後會 `type` 健檢結論折進 update_log.txt，
    mtime 因此永遠是「剛剛」；而且日誌裡的時間才是這一班真的開始跑的時間。
    回 None＝兩個都沒有（檔案不存在）。時鐘漂移造成的負值夾成 0。
    """
    ts = start_ts(start_at)
    if ts is None:
        ts = log_mtime
    if ts is None:
        return None
    return max(0.0, (now_ts - ts) / 60.0)


def run_problems(lg, age_min, fresh_min):
    """這一班的更新到底有沒有跑起來 → bad 訊息 list（fresh_min=None＝手動跑，不判新鮮度）。

    2026-09-07 #47 補的洞：健檢只分析日誌裡「有什麼」，從來不問「這份日誌是不是這一班寫的」。
    `update.bat` 第一件事就是覆寫 update_log.txt，所以只要它沒跑到（publish.bat 被改壞、
    call 被跳過、cd /d 失敗），健檢讀到的是**上一班的完整日誌**：42 步全 exit 0、守門通過、
    資料量也沒變（因為根本沒更新）⇒ 結論「✓ 沒有異常」、不留 HEALTH_ALERT.txt。
    那正是 2026-09-06 10:00「一步都沒跑還照樣 push」的重演，而健檢就是為了抓它才做的。
    publish.bat 的註解本來就寫著「exit 1 = ... / no run at all」，程式碼裡卻沒有這條。
    """
    if lg is None:
        return ["找不到 update_log.txt（這一班沒有寫出任何日誌）"]
    out = []
    if not lg.get("runs"):
        out.append("日誌裡沒有 run_update（這一班的更新根本沒開始跑）")
    elif not lg.get("steps"):
        out.append("run_update 有開始、卻一個步驟都沒跑完")
    if fresh_min is None:
        return out                       # 手動跑（迴圈每輪查）：只問有沒有跑，不判新鮮度
    if age_min is None:
        out.append("日誌沒有時間戳，無法判斷是不是這一班寫的")
    elif age_min > fresh_min:
        out.append("日誌是 %.1f 小時前的（>%d 分鐘）⇒ 這一班沒有寫新日誌" % (age_min / 60.0, fresh_min))
    return out


# ── run_update 的步驟清單（2026-09-10 #101；純函式，scripts/update_health_test.py 在測）────
# 為什麼要有這段：#100 補的是「產物不見了／變小了」，這一條補的是**上游**——產出它的那一步
# 從此不再跑。`run_update.PLAN` 是一份靜態的 43 步清單，它被改壞（#96 才剛把 fetch_promo
# 換過階段、#72 動過 ③ 的順序）、某支腳本 import 失敗被執行器略過、或 `--only` 驗收把正式日誌
# 覆寫掉時，那一步就此從日誌上消失，而現有的每一條哨兵都看不到：
#   ‧ 產物檔還在、bytes 也不變（#100 量的是體積，沒重寫就沒有變化）
#   ‧ 列數等於基準（高水位，只擋得住變少）
#   ‧ #98 的比賽日期只看 data_*.js、#99 的版本只看 patches／DDragon
#     ⇒ soloq／career／side_sel／圖鑑那一整批的產出步驟消失，沒有任何人出聲
#   ⇒ 報告一路印「✓ 沒有異常」，資料其實從那天起就凍住了（跟 #47 讀到上一班日誌、#49 印舊快照、
#     #98 來源停更同一種病：**沒變化被讀成沒問題**）。
# 諷刺的是健檢本來就 parse 出了步驟名，卻只拿來印「步驟 43 個」，從不跟基準比；
# 存檔時還特地把 steps 丟掉（`{k: v for k, v in lg.items() if k != "steps"}`）。
# 缺席採高水位：不寫回基準，一直報到 `--accept`（跟 counts／sizes／latest／versions 同一個處置）。


def step_names(lg):
    """日誌裡跑過的步驟名：去重、保留首次出現的順序。

    去重是必要的——階段並行炸掉會退回循序把同一批步驟再跑一次（parse_log 的 stage_fallback），
    那時同一個名字在日誌裡出現兩次，不去重的話基準會被「跑幾次」污染。
    """
    seen, out = set(), []
    for n, _, _ in ((lg or {}).get("steps") or []):
        if n not in seen:
            seen.add(n)
            out.append(n)
    return out


# ── lint_text「有跑卻讀不到摘要行」（2026-12-03 精進迴圈 #4135）──────────────────────
# 12-02 22:00 那班（系統字碼頁變回 950，見 #4130）：lint_text 1.1 秒、exit 0，摘要行卻是 cp950 位元組
# ⇒ 日誌用 UTF-8 讀進來是一串 U+FFFD ⇒ parse_log 的「文本體檢：…錯誤 N」對不到 ⇒ lint_err＝None
# ⇒ 健檢印「lint 錯誤級：None」，而下面只有 `if lg["lint_err"]:` ⇒ **讀不到被當成 0**。
# 那一班有別的紅字（8 個 Traceback）才沒出事；單獨發生時（摘要行字樣被改、輸出編碼跑掉、
# lint 提早 return）就是一盞永遠不會紅的燈——CLAUDE.md 寫的「錯誤級要維持 0」沒人在看。
# 判定只看「這份日誌裡有沒有 lint_text 那一步」：
#   有摘要行           ⇒ 照舊（>0 進結論）
#   沒那一步           ⇒ 不叫（--only 的手動跑、舊日誌；整步不見由 step_problems 跟基準比）
#   有那一步、exit≠0   ⇒ 不重複叫（「非零離開碼」已經點名），但顯示「？」不顯示 None
#   有那一步、exit 0   ⇒ **進結論**：錯誤級不明
def lint_verdict(lg):
    """回 (「lint 錯誤級：」後面要印的字, [異常…])。"""
    err = (lg or {}).get("lint_err")
    if err is not None:
        return str(err), (["lint_text 錯誤級 %d（應為 0）" % err] if err else [])
    codes = [c for n, _, c in ((lg or {}).get("steps") or []) if n == "lint_text"]
    if not codes:
        return "–（這份日誌沒有 lint_text 那一步）", []
    if codes[-1] != 0:
        return "？（lint_text exit %d、沒有摘要行，見「非零離開碼」）" % codes[-1], []
    return ("？（有跑、exit 0，摘要行卻讀不到）",
            # 這句會被 publish.bat `type` 折進 update_log.txt：字樣刻意不含 parse_log 那條規則的開頭，
            # 否則下一次健檢可能把自己的結論讀成摘要行（#49 自我污染同一種病）
            ["lint_text 有跑（exit 0）卻讀不到摘要行（「掃描 N 條字串」那一行）⇒ 那一班的錯誤級不明、不是 0"
             "（輸出不是 UTF-8？摘要行字樣被改？）；現況補看：python scripts/lint_text.py --quiet"])


# ── 守門那格的「？」（2026-12-03 #4136；純函式，scripts/update_health_test.py ㊳ 在測）────────
# 跟上面 lint_verdict 同一型的洞：日誌裡兩種守門字樣都沒有時，那一格印「？」、結論照樣「✓ 沒有異常」。
# 而且「守門過了卻沒 push」那條檢查掛在 preflight_ok 底下、push 失敗字樣也只在「…通過」那行之後才找
# ⇒ 守門結論讀不到的那一班，**push 有沒有成功也跟著沒人看**。兩種真的會發生的來源：
#   ‧ publish.bat 跑到健檢了（--from-publish）卻沒有結論行：preflight_check.py 最後那句 print 的字樣被改、
#     或輸出不是 UTF-8（12-02 22:00 班 lint_text 那一行就是這樣不見的）。守門 exit≥1 一定會留 FAILED 那行，
#     所以這種情況是「exit 0 卻讀不到」。
#   ‧ 迴圈手動跑（不帶旗標）讀到一份「更新跑完、後面什麼都沒有」的日誌：publish.bat 在 update.bat 之後、
#     守門之前斷了（重開機／被砍／auto_fix 那行卡死），那一班沒有健檢、沒有 HEALTH_ALERT.txt、也沒 push。
#     手動模式不知道那一班是不是還在跑 ⇒ run_update 開始後 GATE_GRACE_MIN 分鐘內不判。
# 那句話會被 publish.bat `type` 折進 update_log.txt，而 parse_log 是用「字樣在不在整份日誌裡」判守門的
# ⇒ 訊息裡**不可以**出現那兩個字樣本身（否則下一次健檢把自己的話讀成守門結論，#49 自我污染）。
GATE_GRACE_MIN = 180       # 手動跑：run_update 開始後這麼久還沒有守門結論才判（一班最久跑過 94 分鐘）


def gate_verdict(lg, age_min, from_publish, grace_min=None):
    """回 (「守門：」後面要印的字, [異常…])。age_min＝日誌年齡（log_age_min）；from_publish＝publish.bat 叫的。"""
    if grace_min is None:
        grace_min = GATE_GRACE_MIN
    lg = lg or {}
    if lg.get("preflight_fail"):         # 失敗優先：兩種字樣都有（例如手動補跑過）時印 ✓ 會跟結論自相矛盾
        return "✗ FAILED", []
    if lg.get("preflight_ok"):
        return "✓", []
    if not lg.get("runs") or not lg.get("steps"):
        return "？", []                  # 「沒開始跑／一步都沒跑完」run_problems 已經報過，不重複
    if not from_publish and age_min is not None and age_min <= grace_min:
        return "？（run_update 開始才 %.0f 分鐘，可能還在跑；過 %d 分鐘還沒有結論才判）" % (age_min, grace_min), []
    push = ("日誌裡有 push 成功的字樣，但失敗字樣這一班沒人在找" if lg.get("pushed")
            else "也沒有 push 成功的字樣 ⇒ 線上多半還是上一班的資料")
    why = ("publish.bat 已經跑到健檢，守門那一步卻沒留下結論行（preflight_check.py 最後那句的字樣被改？輸出不是 UTF-8？）"
           if from_publish else
           "排程班＝publish.bat 在更新之後、守門之前斷了（重開機／被砍／卡死）；手動單跑 update.bat 也會這樣")
    return ("？（更新有跑，卻沒有守門結論）",
            ["更新有跑、日誌裡卻沒有守門的結論行（通過／FAILED 兩種字樣都沒有）⇒ 那一班守門不明；%s。%s"
             "；現況補看：python scripts/preflight_check.py、git status、git log origin/main..HEAD" % (push, why)])


def step_problems(prev, cur):
    """回 (要印的那一行, [異常…])。prev＝基準裡的步驟名（高水位聯集）、cur＝這一班跑過的。"""
    if not cur:
        # 「一個步驟都沒跑完」run_problems 已經報過了，這裡不重複；也不能拿空清單去比基準
        return ("步驟清單：這一班沒有跑完任何步驟（上面已報）", [])
    if not prev:
        return ("步驟清單：%d 個步驟（首次建立基準）" % len(cur), [])
    cs, ps = set(cur), set(prev)
    miss = [n for n in prev if n not in cs]
    new = [n for n in cur if n not in ps]
    bad = []
    if miss:
        bad.append("步驟不見了：%s（基準有、這一班沒跑到；PLAN 被改動或那一步被略過）"
                   % "、".join(miss))
    line = "步驟清單：%d 個步驟%s%s" % (
        len(cur),
        ("，⚠ 少了 %d 個：%s" % (len(miss), "、".join(miss))) if miss
        else ("，基準 %d 個都在" % len(ps)),
        ("；新增 %s" % "、".join(new)) if new else "")
    return (line, bad)


def merge_steps(prev, cur, accept=False):
    """步驟名也採高水位聯集：消失不寫回（不然第二輪就被吃掉，跟 merge_baseline 同一個洞）。

    cur 是空的（沒日誌／一步都沒跑完）時原封不動回舊基準——**不可以把基準清空**，
    否則「這一班整個沒跑」會順手把下一輪的比對對象也毀掉，變成永遠比不出缺席。
    """
    if not cur:
        return list(prev)
    if accept:
        return list(cur)
    return list(prev) + [n for n in cur if n not in set(prev)]


# ── 排程班次點名（2026-09-07 #48）────────────────────────────────────────────────
# 為什麼還要這一條：#47 的新鮮度只在 **publish.bat 真的跑起來** 時才判（--from-publish）。
# publish.bat 整個沒被叫起來——排程工作被停用／改名、電腦當時在睡、捷徑路徑壞掉——
# 就沒有任何人問「這一班有沒有跑」；而迴圈每輪手動跑刻意不判新鮮度（手動本來就落在兩班之間）。
# 結果：`autopilot/HEALTH_ALERT.txt` 不存在，DAILY.md 的檢查點把它讀成「上一班沒事」，
# 網站默默停在昨天的資料。這是 #47 那個洞往上一層的同一個形狀：**沒有壞消息 ≠ 有跑過**。
# 做法：不用固定年齡，改問「上一個排定的班次（10:00／22:00）有沒有留下它自己的日誌」，
# 所以手動在任何時刻跑都不會誤報。
SHIFTS = (10, 22)          # publish.bat 的排程時刻（工作 LOL_Dashboard_Update）
SHIFT_GRACE_MIN = 180      # 過了班次多久還沒日誌才算沒跑
SHIFT_SLACK_MIN = 5        # 日誌可以比班次早這麼多（排程提早觸發／時鐘漂移）


def last_shift_ts(now_ts, shifts=SHIFTS):
    """now 之前最近一個排定班次的 timestamp（跨午夜會取到昨天 22:00）。"""
    lt = time.localtime(now_ts)
    day0 = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))
    cand = [day0 + d * 86400 + h * 3600 for d in (0, -1) for h in shifts]
    return max(c for c in cand if c <= now_ts)


def shift_problems(start_at, now_ts, shifts=None, grace_min=None, slack_min=None):
    """上一個排定班次有沒有留下自己的日誌 → (bad 訊息 list, 給人看的一行說明)。

    三種結果：①日誌的 run 開始時間 ≥ 班次時刻 ⇒ 跑過了 ②還在寬限期內 ⇒ 不判
    （可能正在跑、或排程被 Windows 的「錯過就盡快補跑」延後）③過了寬限還是舊日誌 ⇒ 這一班沒跑。

    2026-09-09 #96：三個參數改成 None ＋ **呼叫時**才取模組常數。原本寫成
    `grace_min=SHIFT_GRACE_MIN` 這種預設值，Python 在 import 當下就把值綁死 ⇒
    測試 monkeypatch `uh.SHIFT_GRACE_MIN = 0`（⑬「寬限歸零」的前提）完全沒有作用。
    後果是時間相依的假紅：班次後 180 分鐘內（22:00~01:00、10:00~13:00，**正好是迴圈在跑的時段**）
    elapsed < 180 ⇒ 舊日誌被判「還不判」⇒ ⑬前提恆假，連帶 _r48_mutate／_r49_mutate
    因為「原版就沒過」整批放棄突變 ⇒ 一次 4 紅。
    """
    if shifts is None:
        shifts = SHIFTS
    if grace_min is None:
        grace_min = SHIFT_GRACE_MIN
    if slack_min is None:
        slack_min = SHIFT_SLACK_MIN
    b = last_shift_ts(now_ts, shifts)
    bl = time.strftime("%m-%d %H:%M", time.localtime(b))
    elapsed = (now_ts - b) / 60.0
    ts = start_ts(start_at)
    if ts is not None and ts >= b - slack_min * 60:
        return [], "班次 %s：✓ 已跑（日誌 %s）" % (bl, start_at)
    if elapsed < grace_min:
        return [], "班次 %s：才過 %.0f 分鐘（寬限 %d 分），還不判" % (bl, elapsed, grace_min)
    if ts is None:
        return (["上一班 %s 沒跑：日誌裡根本沒有 run_update 時間戳" % bl],
                "班次 %s：✗ 日誌沒有時間戳" % bl)
    return (["上一班 %s 沒跑：日誌最後一次 run_update 是 %s（%.1f 小時前）⇒ publish.bat 這一班沒被叫起來"
             % (bl, start_at, (now_ts - ts) / 3600.0)],
            "班次 %s：✗ 沒有這一班的日誌（最後 %s）" % (bl, start_at))


DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}")


def max_date(raw):
    """RAW_DATA（含表頭）→ 最新的一場比賽日期 'YYYY-MM-DD'；一筆都認不得就 None。

    欄位一律 hdr.index('date') 查（年度資料是白名單制的 88 欄，硬編偏移會在改白名單那天壞掉）。
    """
    hdr = raw[0]
    try:
        di = hdr.index("date")
    except ValueError:
        return None
    best = None
    for r in raw[1:]:
        v = r[di] if di < len(r) else None
        if not v:
            continue
        s = str(v)[:10]
        if DATE_RE.match(s) and (best is None or s > best):
            best = s
    return best


def data_counts(latest_out=None, stats_out=None, league_out=None):
    """列數；`latest_out` 給一個 dict 就順便填「每個年度檔的最新比賽日期」，
    `stats_out` 給一個 dict 就順便填「每個年度檔的逐選手 kills 有值格數」（#176），
    `league_out` 給一個 dict 就順便填「每個年度檔各聯賽最後一局的日期」（#181；讀不到的檔不填）。

    刻意做成選填的出參而不是改回傳值：`scripts/update_health_test.py` 的端到端那段
    直接 `uh.data_counts()` 拿 dict，改簽名會把既有測試打壞。日期與格數都在**同一次解析**裡算完，
    不會為了新增一個指標再讀一遍 194MB。
    """
    out = {}
    # 2026-09-07：本來是 [-3:]（只看最近三年），2013~2023 共 11 年的縮水永遠測不到。
    # 實測全部 14 年（194MB）解析只要 1.9 秒，沒有理由省。
    for f in sorted(glob.glob(os.path.join(ROOT, "data", "data_20*.js"))):
        try:
            d = js_obj(f)
            raw = d["tabs"]["RAW_DATA"]
            out[os.path.basename(f)] = len(raw)
            if latest_out is not None:
                latest_out[os.path.basename(f)] = max_date(raw)
            if stats_out is not None:
                stats_out[os.path.basename(f)] = stat_cells(raw)
            if league_out is not None:
                league_out[os.path.basename(f)] = league_last(raw)
        except Exception:
            out[os.path.basename(f)] = None
            if latest_out is not None:
                latest_out[os.path.basename(f)] = None
            if stats_out is not None:
                stats_out[os.path.basename(f)] = None
    try:
        s = js_obj(os.path.join(ROOT, "soloq.js"))
        ps = s.get("players", [])
        out["soloq.players"] = len(ps)
        out["soloq.found"] = sum(1 for p in ps if p.get("found"))
    except Exception:
        out["soloq.players"] = out["soloq.found"] = None
    try:
        out["side_sel.games"] = len(js_obj(os.path.join(ROOT, "side_sel.js")) or [])
    except Exception:
        out["side_sel.games"] = None
    try:
        out["soloq_matches.files"] = len(glob.glob(os.path.join(ROOT, "soloq_matches", "*.js")))
    except Exception:
        out["soloq_matches.files"] = None
    return out


# ── 基準比對（純函式；scripts/update_health_test.py 在測，不讀檔不印字）────────────
# 「硬性」項＝歷史比賽資料，只會增不會減。它變少一定是來源掛了或過濾壞了（DAILY.md 線 3），
# 不是資料真的變少。其餘（soloq 選手數、逐場檔數）本來就會因為換人／清孤兒而合理減少。
def is_hard(key):
    return key.startswith("data_") or key == "side_sel.games"


def diff_counts(prev, cur):
    """比對本次與基準 → [(key, 現值, 基準值, 狀態)]。

    狀態：ok／new（基準沒這項）／unreadable（讀不到）／soft_down（可以合理變少）／shrink（硬性縮水）。
    """
    rows = []
    for k, v in cur.items():
        pv = prev.get(k)
        if v is None:
            st = "unreadable"
        elif not isinstance(pv, int):
            st = "new"
        elif v < pv:
            st = "shrink" if is_hard(k) else "soft_down"
        else:
            st = "ok"
        rows.append((k, v, pv if isinstance(pv, int) else None, st))
    # 基準有、這次連鍵都算不出來＝**檔案整個不見了**（2026-09-10 #100）。舊版只迭代 cur，
    # data_2019.js 被刪掉時這裡靜靜少一行、結論照印「✓ 沒有異常」；preflight ① 也擋不住
    # （它是先用「檔案存在」過濾候選才 node --check，檔案一消失就從清單裡消失）。
    for k in sorted(prev):
        if k not in cur and isinstance(prev[k], int):
            rows.append((k, None, prev[k], "missing"))
    return rows


def merge_baseline(prev, cur, accept=False):
    """算出要寫回的基準。

    2026-09-07 的洞：舊版無條件把本次數字存成基準，於是**縮水第二天就被吃掉**——
    第一輪報一次「data_2024 縮水」，存檔後基準跟著變小，之後每一輪都看起來正常，
    問題還在但再也不會被提醒。改成硬性項採「已知良好的高水位」：縮水不寫回較小值，
    會一直報到有人用 `--accept` 認可（例如 OE 真的撤掉了幾場比賽）為止。
    軟性項與讀不到的項一律沿用舊值／新值，不受影響。
    """
    out = dict(prev)
    for k, v, pv, st in diff_counts(prev, cur):
        if st == "unreadable":
            continue                      # 讀不到就別把 None 蓋掉舊基準
        if st == "shrink" and not accept:
            continue                      # 保住高水位
        if st == "missing":
            if accept:
                out.pop(k, None)          # 認可＝那個檔真的不該存在了
            continue                      # 否則保住基準值，下一輪繼續報
        out[k] = v
    return out


# ── 軟性項變少：附上那一班日誌自己的解釋行（2026-09-22 #197；純函式，update_health_test ㉞ 在測）────
# 為什麼要有這段：軟性項（soloq.players／found／逐場檔數）變少不算異常、基準也當場跟著變小 ⇒
# 「比基準少（1136 → 1097）」**只印一次**（publish.bat 帶起來的那一次），而且只有數字、沒有理由。
# 09-21 22:00 班就是這樣：帳號少 39 筆，#195 用 git show 兩個 commit 逐筆比、花一整輪才追出來——
# 而答案就寫在同一份日誌裡（「比賽數據出場過濾：462 → 432 位」「帳號總數：1135 → 1096」
# 「人工帳號：…帳號總數 1097」「刪檔 p449.js（WBG|Medusa）：刪 87 場、剩 0 場」）。
# 這段把那幾行抄到數字底下，並拿**日誌收尾的數字**跟現值對帳：
#   對得上 ⇒ 這次變少是那一班管線自己做的，理由就是上面那幾行
#   對不上／找不到解釋行 ⇒ 變少發生在那一班之外（手動跑過？檔案被動過？），要人工追
# **只告知、不進結論**（軟性項「可以合理變少」的定義沒變；要不要升級成異常是另一個決定）。
# ⚠ 規則全部錨在行首：健檢的輸出會被 publish.bat `type` 折進 update_log.txt 尾端，下一次 parse 會讀到
#   自己印的字（⑪ 自我污染）——印出去的行一律以「└」開頭，所以不會被自己的規則撿回來。
SOFT_RULES = {
    "soloq.players": [
        (r"^比賽數據出場過濾：(\d+) → (\d+) 位（丟棄 (\d+) 位沒出場", "比賽數據出場過濾：%s → %s 位（丟棄 %s 位沒出場）"),
        (r"^[ \t]*帳號總數：(\d+) → (\d+)[ \t]*$", "帳號總數：%s → %s"),
        (r"^人工帳號：新增 (\d+)、補欄位 (\d+)；帳號總數 (\d+)", "人工帳號：新增 %s、補欄位 %s；帳號總數 %s"),
    ],
    "soloq.found": [
        (r"^完成：(\d+)/(\d+) 有排名", "牌位那一步收在「完成：%s/%s 有排名」"),
    ],
    "soloq_matches.files": [
        (r"^掃 (\d+) 個逐場檔（", "逐場對帳掃了 %s 個逐場檔"),
        (r"^[ \t]*刪檔 (p\d+\.js)（(.+?)）：刪 (\d+) 場、剩 (\d+) 場", "刪檔 %s（%s）：刪 %s 場、剩 %s 場"),
    ],
}
# 日誌收尾時「這一項應該是多少」：(規則, 第幾個括號)，取**最後一次**出現的（同一班 fetch_dpm 也會印一次索引重建）
SOFT_EXPECT = {
    "soloq.players": (r"^完成：(\d+)/(\d+) 有排名", 2),
    "soloq.found": (r"^完成：(\d+)/(\d+) 有排名", 1),
    "soloq_matches.files": (r"^索引重建：(\d+) 位", 1),
}
SOFT_MAX_LINES = 6      # 刪檔一次幾十個（09-06 帳號檔大搬風那種）時別把報告洗掉；超過的只印「…等 N 行」


def soft_explain(text):
    """日誌全文 → {軟性項: {"lines": [解釋行…], "expect": 日誌收尾時的數字或 None}}。

    lines 依日誌出現順序、去重（階段並行炸掉退回循序時同一步會印兩次）。永遠不丟例外。
    """
    out = {}
    text = text or ""
    for key, rules in SOFT_RULES.items():
        hits = []
        for pat, fmt in rules:
            for m in re.finditer(pat, text, re.M):
                hits.append((m.start(), fmt % m.groups()))
        lines = []
        for _, s in sorted(hits):
            if s not in lines:
                lines.append(s)
        exp = None
        pat, gi = SOFT_EXPECT[key]
        for m in re.finditer(pat, text, re.M):
            exp = int(m.group(gi))
        out[key] = {"lines": lines, "expect": exp}
    return out


def soft_explain_note(key, cur, info):
    """→ 要印在「比基準少」那一列底下的幾行（不含縮排；每行都以「└」開頭）。info＝soft_explain()[key] 或 None。"""
    info = info or {}
    lines = list(info.get("lines") or [])
    exp = info.get("expect")
    if key not in SOFT_RULES:
        return []
    out = []
    if lines:
        more = len(lines) - SOFT_MAX_LINES
        shown = lines[:SOFT_MAX_LINES] + (["…等 %d 行" % more] if more > 0 else [])
        out.append("└ 那一班日誌自己的解釋：" + "｜".join(shown))
    if exp is None:
        out.append("└ 日誌裡沒有收尾數字可以對帳%s ⇒ 要人工追（這次變少可能不是那一班管線造成的）"
                   % ("（上面那幾行只供參考）" if lines else "、也找不到解釋行"))
    elif exp == cur:
        out.append("└ 日誌收在 %d＝現值 ⇒ 這次變少是那一班管線自己做的%s"
                   % (exp, "，理由見上一行" if lines else "（但日誌沒講理由，要知道是誰就得翻那一步的輸出）"))
    else:
        out.append("└ 日誌收在 %d、現值 %s，對不上 ⇒ 變少不全是那一班管線造成的（班次之後手動跑過？檔案被動過？），要人工追"
                   % (exp, cur))
    return out


# ── 資料檔體積哨兵（2026-09-10 #100；純函式，scripts/update_health_test.py 在測）────────
# 為什麼要有這段：上面的「資料量」只有 18 個指標（14 年列數＋soloq 兩項＋side_sel＋逐場檔數），
# 而 index.html 真正載入的**根目錄資料檔有 50 幾個**——career.js（12.8MB 選手生涯）、
# wiki_patches.js（3.1MB）、leaguepedia.js（3.4MB）、soloq_builds.js、soloq_champ_games.js、
# side_sel_2018~2025.js（歷年，跟當年那支是不同檔）、skills／assets／items／jungle／masteries…
# **一個都沒被量**。它們寫壞（來源掛了寫出半個檔、過濾把整批丟掉）時：
#   ‧ preflight ① 只跑 node --check——內容剩一半照樣是合法 JS，過
#   ‧ 健檢的資料量看不到它們 ⇒ 報告照印「✓ 沒有異常」
# 用 bytes 而不是「解析後的元素數」的三個理由（2026-09-10 實測 57 個根目錄 .js）：
#   ① 零成本（getsize；要解析是 35MB／0.32 秒，而且每班都白讀一次）
#   ② patches.js／jungle.js／masteries.js／skill_keys.js／patch_line_fix.js／patch_dir_fix.js／
#      skill_alias.js 這 7 個是多 statement 或非 JSON 字面值，js_obj 根本解不開（JSONDecodeError），
#      「頂層容器大小」會把它們整批漏掉
#   ③ 頂層鍵數對包一層的檔沒有意義（career.js 只有 8 個頂層鍵、soloq.js 2 個）
# 門檻怎麼定的（照 #98 的規矩：先量才定）：跑 45 天 734 個 commit 的 git ls-tree，統計每個檔
# 「單次縮水最大幅度」——根目錄資料檔最大 26.25%（events_extra.js 26956→19881，格式重算）、
# 其次 22.83%（side_sel.js）、21.74%（skill_keys.js）。30% ＝比史上最大的正常縮水再留 4 個百分點。
# data/data_20*.js 刻意不放進來：它們已經有列數（更準），而且 2026-08 那次 88 欄白名單重寫讓
# bytes 一次掉 56%，放進來只會逼人每次 --accept。
SHRINK_TOL = 0.30       # 一般檔：縮到基準的 70% 以下才算異常
SMALL_BYTES = 4096      # 這麼小的檔一筆資料就佔好幾個百分點（lck_groups.js 223B、data.js 164B）
SMALL_TOL = 0.50
# 不是資料檔，別放進來：第三方庫、線 2 autopilot 專管的 UI 程式碼、每班重寫的時間戳
SIZE_SKIP = ("chart.umd.min.js", "bp_live_ui.js", "push_time.js")


def file_sizes():
    """根目錄每個資料檔的 bytes（讀不到＝None）。刻意在函式裡才用 ROOT 組路徑（#99）。"""
    out = {}
    for f in sorted(glob.glob(os.path.join(ROOT, "*.js"))):
        b = os.path.basename(f)
        if b in SIZE_SKIP:
            continue
        try:
            out[b] = os.path.getsize(f)
        except Exception:
            out[b] = None
    return out


def size_tol(base):
    """小檔用寬門檻：4KB 的檔少一筆資料就是好幾個百分點，用 30% 會每次改判例都吵。"""
    return SMALL_TOL if base < SMALL_BYTES else SHRINK_TOL


def size_problems(prev, cur, tol=None):
    """回 (要印的那一行, [異常…])。prev＝基準裡的高水位 bytes；tol 給值就蓋掉分段門檻（測試用）。

    三種異常：①**基準有、現在沒有**（檔案不見了）②讀不到 ③縮到基準的 (1-tol) 以下。
    正常時只印一行摘要（50 幾個檔逐行印會把報告淹掉，人就不看了）。
    """
    bad, worst = [], None
    for k in sorted(prev):
        if isinstance(prev[k], int) and k not in cur:
            bad.append("%s 不見了（基準 %d bytes）" % (k, prev[k]))
    for k in sorted(cur):
        v, pv = cur[k], prev.get(k)
        if v is None:
            bad.append("%s 讀不到" % k)
            continue
        if not isinstance(pv, int) or pv <= 0:
            continue                       # 新項目：先收基準，不報
        t = size_tol(pv) if tol is None else tol
        drop = (pv - v) / float(pv)
        if drop > t:
            bad.append("%s 體積縮水 %.0f%%（基準 %d → 現在 %d bytes）" % (k, drop * 100, pv, v))
        elif worst is None or drop > worst[1]:
            worst = (k, drop)
    if worst is None:
        tail = ""
    elif worst[1] > 0:
        tail = "；離門檻最近：%s -%.1f%%" % (worst[0], worst[1] * 100)
    else:
        tail = "；沒有一個比基準小"      # 全部持平或變大（每班的常態，不要印「-0.0%」讓人以為在掉）
    line = "資料檔體積：%d 個檔%s%s" % (
        len(cur), "" if not bad else "，⚠ %d 項有問題" % len(bad), tail)
    return (line, bad)


def merge_sizes(prev, cur, accept=False):
    """bytes 也採高水位：縮水與消失都不寫回基準（不然第二輪就被吃掉，跟 merge_baseline 同一個洞）。"""
    out = dict(prev)
    for k, v in cur.items():
        if v is None:
            continue                       # 讀不到就別把舊值蓋掉
        pv = prev.get(k)
        if isinstance(pv, int) and v < pv and not accept:
            continue
        out[k] = v
    if accept:
        for k in list(out):
            if k not in cur:
                del out[k]                 # 認可＝那個檔真的不該存在了
    return out


# ── 滾動視窗型的檔：跟「近 7 天的高水位」比，不跟全期高水位比（2026-09-21 #186；純函式，update_health_test.py ㉝ 在測）──
# 為什麼：上面的基準是**全期**最大值。對「內容本來就只有最近幾天」的檔，體積跟著淡旺季漲落——
# soloq_recent.js（職業選手最近 9 天的積分對局）8 月旺季 175560 bytes，9 月季後賽打完、沒進世界賽的隊伍
# 陸續放假，一路滑到 118296（-32.6%），**單次最大縮水只有 3.4%、沒有任何東西壞掉**
# （autopilot/_m186_size_hw_probe.py 掃 06-01 起 892 個 commit，留底 _m186_size_hw_probe.txt）。
# 基準 09-10 才建，所以 09-21 只 -14.2%；但照 09-09 → 09-21 每天約 1.6KB 的斜率，10 月初就會跨過 30% 誤報，
# 而且每年淡季都會再叫一次、逼人 --accept ⇒ 大家學會忽略它（#98 講的那種病）。
# 同一份掃描裡其他 55 個根目錄檔相對全期高水位最多掉 26.7%（events_extra.js，就是單次那次格式重算）⇒ 只有這一個需要。
# 改法：這些檔另記一份「近 ROLLING_DAYS 天的體積歷史」（基準的 size_hist），比的對象改成歷史裡的最大值——
#   ‧ 真的壞掉（來源掛了寫出半個檔）是一班之內掉一大截，近 7 天高水位照樣抓得到
#   ‧ 季節性下滑一週只有幾個百分點（09-14 → 09-21 是 -8%），碰不到 30%
# 高水位的兩個保護照留：①被判異常的那個值**不寫進歷史**（不然 7 天後視窗裡只剩壞值、自己變正常）；
# ②歷史全部過期也留最後一筆（不然 7 天後沒得比 ⇒ 靜音）⇒ 會一直報到 --accept 為止。
# 全期高水位（sizes）照樣更新、留作紀錄，只是這些檔不拿它來判；歷史還是空的（剛上線）就沿用它，跟改之前一模一樣。
ROLLING_SIZE = ("soloq_recent.js",)
ROLLING_DAYS = 7


def _hist_ts(s):
    """'YYYY-MM-DD HH:MM' → epoch 秒；格式不對回 None（壞一筆歷史不可以讓整個健檢炸掉）。"""
    try:
        return time.mktime(time.strptime(s, "%Y-%m-%d %H:%M"))
    except Exception:
        return None


def _hist_clean(h):
    return [[t, b] for t, b in (x for x in (h or []) if isinstance(x, (list, tuple)) and len(x) == 2)
            if isinstance(b, int) and b > 0 and _hist_ts(t) is not None]


def rolling_bases(sizes, hist, now_ts, days=ROLLING_DAYS, rolling=ROLLING_SIZE):
    """回 (給 size_problems 用的基準 dict, {檔名: (近 N 天高水位, 全期高水位)})。

    sizes＝全期高水位；hist＝{檔名: [["YYYY-MM-DD HH:MM", bytes], …]}（舊到新）。
    歷史裡沒有能用的紀錄（剛上線／新檔）就不動那個檔——沿用全期高水位。
    """
    eff = dict(sizes)
    used = {}
    for k in rolling:
        h = _hist_clean((hist or {}).get(k))
        if not h:
            continue
        win = [b for t, b in h if now_ts - _hist_ts(t) <= days * 86400]
        base = max(win) if win else h[-1][1]     # 全過期：拿最後一筆（merge_size_hist 會留它）
        used[k] = (base, sizes.get(k))
        eff[k] = base
    return eff, used


def merge_size_hist(hist, cur, eff, now_ts, accept=False, days=ROLLING_DAYS, rolling=ROLLING_SIZE):
    """滾動視窗檔的體積歷史。eff＝這一輪拿來判的基準（rolling_bases 的第一個回傳值）。

    被判縮水的值不寫進去（accept 才寫、而且把歷史換成只剩它）；同一個值只刷新時間
    （每輪手動健檢也會存基準，不要一輪一筆）；超過 days 天的丟掉，但至少留最後一筆。
    """
    out = {}
    stamp = time.strftime("%Y-%m-%d %H:%M", time.localtime(now_ts))
    for k in rolling:
        h = _hist_clean((hist or {}).get(k))
        v = cur.get(k)
        if isinstance(v, int) and v > 0:
            pv = eff.get(k)
            shrunk = isinstance(pv, int) and pv > 0 and (pv - v) / float(pv) > size_tol(pv)
            if shrunk:
                if accept:
                    h = [[stamp, v]]
            elif h and h[-1][1] == v:
                h[-1][0] = stamp
            else:
                h.append([stamp, v])
        keep = [x for x in h if now_ts - _hist_ts(x[0]) <= days * 86400]
        if not keep and h:
            keep = h[-1:]
        if keep:
            out[k] = keep
    return out


# ── 最新一場比賽（2026-09-10 #98；純函式，scripts/update_health_test.py 在測）──────────
# 為什麼門檻鬆到 75 天：**LOL 的空窗期本來就很長**，2026-09-10 實測全庫 3219 個比賽日，
# 最長的無比賽間隔是 69 天（2022-11-06 → 2023-01-14），其次 55、44、35、31。
# 而且空窗不只出現在冬季——2021-09-05 → 2021-10-05 中間 30 天（各賽區總決賽打完、世界賽還沒開打），
# **今天（2026-09-08 最後一場）正好又落在那個窗口**。所以「N 天沒新比賽」做不成靈敏的警報，
# 硬調嚴只會每年固定誤報好幾次、然後大家學會忽略它。
# 這裡的分工：
#   ‧ 日期**每一輪都印出來**（資訊性）——迴圈看得到「有沒有往前走」，這是舊版完全沒有的訊號
#   ‧ 只有兩種情況算異常：①日期**倒退**（硬性，比賽被刪或 date 欄解析壞了，跟列數縮水同一種病）
#     ②超過 STALE_DAYS＝比史上最長空窗還長 ⇒ 那時「來源停更」已經是唯一合理解釋
STALE_DAYS = 75
FUTURE_DAYS = 7      # 比今天還晚這麼多天＝日期解析壞了（時區差不可能有一週）


def newest(latest):
    """{檔名: 'YYYY-MM-DD'} → (檔名, 日期)，全庫最新的那一場；沒有可讀日期就 (None, None)。"""
    ok = [(v, k) for k, v in latest.items() if v]
    if not ok:
        return (None, None)
    v, k = max(ok)
    return (k, v)


def days_since(datestr, now_ts):
    y, m, d = (int(x) for x in datestr.split("-")[:3])
    return (datetime.date.fromtimestamp(now_ts) - datetime.date(y, m, d)).days


def latest_problems(prev, cur, now_ts, stale_days=STALE_DAYS):
    """回 (要印的那一行, [異常…])。prev＝基準裡的高水位日期，cur＝這次算出來的。"""
    k, v = newest(cur)
    if not v:
        return ("最新一場比賽：讀不到（date 欄壞了？）", ["讀不到任何一場比賽的日期"])
    bad = []
    # ① 倒退：逐檔比，跟列數縮水同一種病（某一年被刪光也照樣抓得到，即使別的年份還在往前走）
    for kk in sorted(cur):
        pv, cv = prev.get(kk), cur.get(kk)
        if cv and isinstance(pv, str) and cv < pv:
            bad.append("%s 最新比賽日期倒退（基準 %s → 現在 %s）" % (kk, pv, cv))
    n = days_since(v, now_ts)
    if n > stale_days:
        bad.append("最新一場比賽 %s 已經 %d 天前（>%d 天）——來源可能停更" % (v, n, stale_days))
    elif n < -FUTURE_DAYS:
        bad.append("最新一場比賽 %s 比今天還晚 %d 天——date 欄解析壞了？" % (v, -n))
    pv = prev.get(k)
    if not isinstance(pv, str):
        move = "基準沒這項（新項目）"
    elif pv == v:
        move = "基準同一天（沒往前）"
    elif v > pv:
        move = "基準 %s（+%d 天）" % (pv, days_since(pv, now_ts) - n)
    else:
        move = "⚠ 基準 %s（倒退）" % pv
    return ("最新一場比賽：%s（%s，%d 天前）；%s" % (v, k, n, move), bad)


def merge_latest(prev, cur, accept=False):
    """日期也採高水位：倒退不寫回基準（不然第二輪就被吃掉，跟 merge_baseline 同一個洞）。"""
    out = dict(prev)
    for k, v in cur.items():
        if not v:
            continue                      # 讀不到就別把舊值蓋掉
        pv = prev.get(k)
        if isinstance(pv, str) and v < pv and not accept:
            continue
        out[k] = v
    return out


# ── 逐選手數據覆蓋（2026-09-17 #176；純函式，scripts/update_health_test.py 在測）────────
# 為什麼要有這段：#174 發現 data_2013～2016 的逐選手 K/D/A／金錢從 07-31 23:56（80fabac2）起被靜靜洗掉 46 天——
# 上游把開賽時間改成合成時間，fetch_data.merge_stats 的配對鍵含時分 ⇒ 整批落空，而它「只填空欄位」⇒ 不報錯、只是沒填。
# 列數一列不少、日期沒倒退、體積（年度檔本來就不在體積哨兵裡）⇒ 健檢一路印「✓ 沒有異常」。
# 上面列數／日期量的都是「有幾列」，**量不到欄位被洗空**（#98／#142「沒變化被讀成沒問題」的另一個入口）。
# 量什麼：每個年度檔 blue_kills＋red_kills 有值的格數。K/D/A 與金錢是同一次合併一起填的，kills 當代表。
# 門檻怎麼定的（先量才定）：autopilot/_m176_kills_history_probe.py 掃 14 個年度檔的 git 歷史（1438 個 commit），
# 有值格數下降一共 12 次：
#   ‧ 列數沒跟著減的 8 次**全是配對鍵出事**（5ebcc752 −1、84de7f1f −140／−41／−49、80fabac2 −11499／−7960／−11538／−2580；
#     84de7f1f 那筆 −41 列數還 +6）
#   ‧ 其餘 4 次是去重（2026 −54／−5／−29 列、2015 327dccd0 −630 列），列數本身就會報縮水
# ⇒ 沒有「列數不減、格數合理變少」的案例，所以跟列數同一個標準：**少一格就是異常**、高水位、`--accept` 才認可。
STATS_COLS = ("blue_kills", "red_kills")


def stat_cells(raw, cols=STATS_COLS):
    """RAW_DATA（含表頭）→ cols 有值的格數（0 算有值；None／空字串不算）。

    欄位一律 hdr.index 查（88 欄白名單制）。表頭沒有這些欄就回 0——欄被白名單拿掉也是一種洗掉，要被高水位抓到。
    """
    hdr = raw[0]
    idx = [hdr.index(c) for c in cols if c in hdr]
    n = 0
    for r in raw[1:]:
        for i in idx:
            if i < len(r) and r[i] is not None and r[i] != "":
                n += 1
    return n


def stats_problems(prev, cur, rows=None):
    """回 (要印的那一行, [異常…])。prev＝基準高水位 {檔名: 格數}，cur＝這次算的，rows＝這次的列數（含表頭，算有值率用）。

    讀不到（None）與檔案不見了不在這裡報——data_counts 那段已經報過，重複只會讓結論變長。
    """
    bad = []
    for k in sorted(cur):
        pv, cv = prev.get(k), cur.get(k)
        if isinstance(cv, int) and isinstance(pv, int) and cv < pv:
            bad.append("%s 逐選手 kills 有值格數倒退（基準 %d → 現在 %d，少 %d 格）" % (k, pv, cv, pv - cv))
    ok = sorted(k for k in cur if isinstance(cur[k], int))
    if not ok:
        return ("逐選手數據：讀不到任何年度檔", bad)
    # 有值率只列沒滿的年份（2018～2025 都是 100%，全列只是噪音）；早年本來就只有部分場次有逐選手數據
    part = []
    for k in ok:
        n = (rows or {}).get(k)
        if isinstance(n, int) and n > 1 and cur[k] < 2 * (n - 1):
            # 無條件捨去：99.96% 四捨五入會印成「100.0%」，跟「沒滿才列」自相矛盾
            part.append("%s %.1f%%" % (k[5:9], int(1000.0 * cur[k] / (2 * (n - 1))) / 10.0))
    head = ("✓ %d 個年度檔都沒倒退" % len(ok)) if not bad else ("⚠ %d 個年度檔倒退" % len(bad))
    return ("逐選手數據（kills 有值格數，高水位）：%s%s" % (head, ("；有值率未滿：" + "／".join(part)) if part else ""),
            bad)


def merge_stat_cells(prev, cur, accept=False):
    """格數也採高水位：倒退不寫回基準（跟 merge_baseline／merge_latest 同一個洞）。"""
    out = dict(prev)
    for k, v in cur.items():
        if not isinstance(v, int):
            continue                      # 讀不到就別把舊值蓋掉
        pv = prev.get(k)
        if isinstance(pv, int) and v < pv and not accept:
            continue
        out[k] = v
    return out


# ── 世界賽截止點切錯（2026-09-21 #181；純函式，scripts/update_health_test.py 在測）──────────
# 病灶（#180）：fetch_data.split_spill 把「最後一場 WLDs 之後」的局當世界賽後、搬去 csv_cache/spill_{隔年}.json，
# OE 把 LPL 區域資格賽也標成 WLDs ⇒ 截止點落在 09-19 ⇒ LEC／LCS／CBLOL 09-19～20 的 20 局被搬走。
# 日誌兩班都印了「世界賽後 N 列 → 移入 2027 年」（世界賽還沒開打），沒有任何檢查在讀；逐聯賽落後隔一班才叫，
# 而且叫的是症狀（「落後 2 個比賽日」）⇒ #179 誤判成 OE 延遲。這一段直接看產物：spill 檔本身。
# 證據（不是長相，#178）：一級聯賽的賽季在世界賽前就打完，被切去隔年的列若是一級聯賽、而且跟同聯賽在當年檔的
# 最後一局只隔幾天 ⇒ 截止點切在賽季中間。先量才定（autopilot/_m181_spill_gap_probe.txt）：2014～2025 所有 spill 檔
# 同聯賽的間隔最小 63 天（LCS 2014 賽季 09-12 → 升降賽 11-14；非一級聯賽最小 67 天），這次的病是 1／1／6 天 ⇒ 門檻 30 天。
# 只看一級聯賽：世界賽進行中，其他賽事排在「目前最後一個世界賽比賽日」之後的局本來就會暫時被切走（#180 已知、沒改），
# 全部聯賽都看會在世界賽那五週天天叫。不存基準：每班從 spill 檔現況判（spill 檔每班覆寫）。
SPILL_GAP_D = 30


def league_last(raw):
    """RAW_DATA（含表頭）→ {聯賽: 最後一局的日期}。
    年度檔開頭併進來的「去年世界賽後」那幾列一定比當年的局早，取最大值不受影響（刻意不另外濾年份：
    那只會在「這個聯賽當年一局都沒有」時有差，而那時兩種寫法的間隔都是一年上下、結論相同＝死分支）。"""
    hdr = raw[0]
    try:
        il, idt = hdr.index("league"), hdr.index("date")
    except ValueError:
        return {}
    out = {}
    for r in raw[1:]:
        if max(il, idt) >= len(r):
            continue
        d = str(r[idt] or "")[:10]
        lg = r[il]
        if lg and DATE_RE.match(d) and (lg not in out or d > out[lg]):
            out[lg] = d
    return out


def spill_tables(root=None):
    """csv_cache/spill_*.json → {檔名: 表（含表頭），讀不懂就 None}。路徑呼叫時才用 ROOT 組（沙盒接管得到，#96）。"""
    root = ROOT if root is None else root
    out = {}
    for p in sorted(glob.glob(os.path.join(root, "csv_cache", "spill_*.json"))):
        try:
            t = json.load(io.open(p, encoding="utf-8"))
            out[os.path.basename(p)] = t if isinstance(t, list) and t and isinstance(t[0], list) else None
        except Exception:
            out[os.path.basename(p)] = None
    return out


def spill_leagues(table):
    """spill 表 → {聯賽: [列數, 第一局日期, 最後一局日期]}（日期認不得的列只算列數）。"""
    hdr = table[0]
    try:
        il, idt = hdr.index("league"), hdr.index("date")
    except ValueError:
        return {}
    out = {}
    for r in table[1:]:
        if max(il, idt) >= len(r):
            continue
        d = str(r[idt] or "")[:10]
        v = out.setdefault(r[il], [0, None, None])
        v[0] += 1
        if DATE_RE.match(d):
            v[1] = d if v[1] is None or d < v[1] else v[1]
            v[2] = d if v[2] is None or d > v[2] else v[2]
    return out


def spill_problems(spills, lasts, gap_d=None, tier1=None):
    """回 (要印的那一行, [異常…])。spills＝spill_tables()；lasts＝{年度檔名: league_last(...)}（data_counts 的出參）。

    spill_{Y+1}.json 對 data_{Y}.js。當年檔讀不到、或那個聯賽當年一局都沒有 ⇒ 不判（讀不到資料量那段已經報）。
    那一行只講最新的 spill 檔（歷史年份的 spill 是 08 月建檔時留下的，不會變）。"""
    gap_d = SPILL_GAP_D if gap_d is None else gap_d
    tier1 = LAG_TIER1 if tier1 is None else tier1
    bad = []
    if not spills:
        return ("世界賽後切到隔年：沒有 spill 檔（fetch_data 還沒跑過？）", bad)
    for fn in sorted(spills):
        t = spills[fn]
        if not t or len(t) <= 1:
            continue
        m = re.match(r"spill_(\d{4})\.json$", fn)
        if not m:
            continue
        dfn = "data_%d.js" % (int(m.group(1)) - 1)
        last = (lasts or {}).get(dfn) or {}
        for lg, (n, first, _) in sorted(spill_leagues(t).items()):
            k = last.get(lg)
            if lg not in tier1 or not k or not first:
                continue
            gap = (datetime.date(*map(int, first.split("-"))) - datetime.date(*map(int, k.split("-")))).days
            if gap < gap_d:
                bad.append("%s 被世界賽截止點切去隔年：%s 最後一局 %s、%s 從 %s 起 %d 列（只隔 %d 天，<%d）"
                           % (lg, dfn, k, fn, first, n, gap, gap_d))
    newest = max(spills)
    t = spills[newest]
    if t is None:
        desc = "讀不到"
    elif len(t) <= 1:
        desc = "0 列"
    else:
        sl = spill_leagues(t)
        ds = [v[1] for v in sl.values() if v[1]] + [v[2] for v in sl.values() if v[2]]
        desc = "%d 列（%s%s）" % (
            len(t) - 1, "／".join("%s %d" % (lg, v[0]) for lg, v in sorted(sl.items(), key=lambda x: (-x[1][0], x[0]))),
            ("；%s～%s" % (min(ds), max(ds))) if ds else "")
    head = "✓" if not bad else "⚠ %d 個一級聯賽被切走（先跑 autopilot/_m180_process_probe2.py 看切在哪）" % len(bad)
    return ("世界賽後切到隔年（一級聯賽跟當年最後一局只隔 <%d 天＝截止點切錯）：%s %s %s" % (gap_d, head, newest, desc),
            bad)


# ── 遊戲版本（2026-09-10 #99）───────────────────────────────────────────────
# 為什麼要有這段：patches.js 的版本改動來自官方 patch notes 頁，而 run_update 跑的是
# `fetch_patches --skip-discover`（不開 Playwright 掃 tag 頁），新版本是靠**猜 URL slug** 抓的。
# 官方換過一次格式（26.04 起變成 league-of-legends-patch-26-N-notes），再換一次就會靜靜地抓不到：
# patches.js 停在舊版、每個資料檔一列不少、日期也沒倒退 ⇒ 報告一路印「✓ 沒有異常」。
# 跟 #47（讀到上一班日誌）／#49（印舊快照）／#98（列數不再變多）是同一種病：**沒變化被讀成沒問題**。
# csv_cache/patch_dates.json 幫不上忙——`official_patch_dates()` 是「patches.js 的版本鍵都在快取裡
# 就直接 return」，它永遠看不到 patches.js 還不知道的版本（循環相依，不是獨立證人）。
# 唯一**獨立**的證人是 DDragon：fetch_skills（skills.js 的 v）與 fetch_assets（assets.js 的 years）
# 每一班都去 ddragon 的 versions.json 拿最新版號，跟 patch notes 頁是完全不同的來源。
# 所以這裡比的是「DDragon 說現在打的是哪一版」對「版本改動最新收到哪一版」。
PATCH_STALE_DAYS = 80   # 版本改動停在同一版超過這麼多天＝可能停更（史上最長間隔 71 天：24.24→25.04）
VER_GRACE_H = 24        # 不一致要撐過這麼久才算異常（改版當天兩邊上線本來就有時差，跨兩班才可疑）

PK_RE = re.compile(r'"(\d{2}\.\d{2})":\{')   # 與 build_soloq_builds.season_patches() 同一個慣用法


def ver_key(v):
    """版本字串 → 可比大小的數字元組；'26.9' < '26.10'、'16.17.1' > '16.17'。認不得就 (0,)。"""
    try:
        return tuple(int(x) for x in str(v).split(".") if x != "")
    except Exception:
        return (0,)


def newest_pk(path):
    """patches.js／patches_en.js 的最新版本鍵。只掃字串不 json.loads——那個檔是兩個 statement
    （window.LOL_PATCHES=…;window.ITEM_REMOVED=…），整份解析反而會炸。"""
    try:
        t = io.open(path, encoding="utf-8", errors="replace").read()
    except Exception:
        return None
    ks = set(PK_RE.findall(t))
    return max(ks, key=ver_key) if ks else None


def dd_to_pk(ver):
    """DDragon 版號 → 版本改動鍵：'16.17.1' → '26.17'。
    DDragon 一直用序號版（2026 年＝16.x），patch notes 從 2025 起改年份版（25.x／26.x）⇒ 差 10。
    萬一哪天 DDragon 也改成年份版（major 直接是 25、26…），major > 20 就當它已經是年份版
    ——DDragon 的 major 要漲到 21 是 2031 年，那時年份版早就是 31 了，兩邊不會撞。"""
    p = str(ver).split(".")
    if len(p) < 2:
        return None
    try:
        maj, mi = int(p[0]), int(p[1])
    except ValueError:
        return None
    return "%02d.%02d" % (maj if maj > 20 else maj + 10, mi)


def game_versions():
    """四個來源現在各自停在哪一版（讀不到就 None，不要讓例外把整份健檢打斷）。

    路徑**在函式裡才組**、不做成模組層常數（#96 寬限旗標晚綁的同一個道理）：沙盒測試接管的是
    `ROOT`，模組層常數會在 import 當下就把真實 repo 的路徑焊死，接管不到 ⇒ 測試看起來綠、
    其實讀的是正本（而且會被 `_m98_freshness_test` 的「模組層沒有字串指著真實 repo」那條抓出來）。
    """
    P = lambda *a: os.path.join(ROOT, *a)
    cur = {"patches": newest_pk(P("patches.js")), "patches_en": newest_pk(P("patches_en.js")),
           "ddragon": None, "assets": None, "patch_date": None}
    try:
        cur["ddragon"] = (js_obj(P("skills.js")) or {}).get("v")
    except Exception:
        pass
    try:
        yrs = (js_obj(P("assets.js")) or {}).get("years") or {}
        if yrs:
            cur["assets"] = yrs.get(max(yrs))
    except Exception:
        pass
    # items.js（道具正確數值）：版本戳 "16.19.1-09241000"。2026-10-07 起 fetch_items 遇到 CDragon
    # 暫時掛掉會沿用上一班、正常結束 ⇒ 它落後只能靠這裡跟圖鑑素材比出來（不列入「讀不到」：舊基準沒有這個鍵）
    try:
        m = re.search(r'ITEM_DESC_VER="([\d.]+)-', io.open(P("items.js"), encoding="utf-8").read())
        if m:
            cur["items"] = m.group(1)
    except Exception:
        pass
    try:
        if cur["patches"]:
            cur["patch_date"] = json.load(
                io.open(P("csv_cache", "patch_dates.json"), encoding="utf-8")).get(cur["patches"])
    except Exception:
        pass
    return cur


def version_problems(prev, cur, prev_since, now_ts,
                     grace_h=VER_GRACE_H, stale_days=PATCH_STALE_DAYS):
    """回 (要印的那一行, [異常…], 要存回基準的 since)。

    prev＝基準裡的高水位版本；cur＝這次讀到的；prev_since＝上次看到不一致的時間戳（沒有＝None）。
    三種異常：①版本**倒退**（硬性，跟列數縮水同一種病）②不一致**撐過 grace_h**
    （改版當天 DDragon 與公告有時差，當場報會每兩週固定誤報一次）③版本改動停在同一版超過 stale_days。
    """
    bad = []
    p, pe, dd, ast = cur.get("patches"), cur.get("patches_en"), cur.get("ddragon"), cur.get("assets")
    miss = [n for n, v in (("patches.js", p), ("patches_en.js", pe),
                           ("skills.js", dd), ("assets.js", ast)) if not v]
    if miss:
        bad.append("讀不到版本：" + "、".join(miss))
    # ① 倒退：四個來源逐一比基準（高水位）
    for k, label in (("patches", "patches.js"), ("patches_en", "patches_en.js"),
                     ("ddragon", "skills.js（DDragon）"), ("assets", "assets.js（DDragon）"),
                     ("items", "items.js（CDragon）")):
        pv, cv = prev.get(k), cur.get(k)
        if cv and isinstance(pv, str) and ver_key(cv) < ver_key(pv):
            bad.append("%s 版本倒退（基準 %s → 現在 %s）" % (label, pv, cv))
    # ② 不一致：DDragon 是獨立證人，它往前走了而版本改動沒有 ⇒ patch notes 沒抓到
    ddpk = dd_to_pk(dd) if dd else None
    mism = []
    if p and ddpk and p != ddpk:
        mism.append("DDragon %s（＝%s）≠ 版本改動 %s" % (dd, ddpk, p))
    if p and pe and p != pe:
        mism.append("英文 %s ≠ 繁中 %s" % (pe, p))
    if dd and ast and dd != ast:
        mism.append("圖鑑素材 %s ≠ 技能 %s" % (ast, dd))
    it = cur.get("items")
    if it and ast and it != ast:
        mism.append("道具數值 %s ≠ 圖鑑素材 %s" % (it, ast))
    since, hrs = prev_since, None
    if mism:
        if not isinstance(since, (int, float)):
            since = now_ts
        hrs = (now_ts - since) / 3600.0
        if hrs >= grace_h:
            bad.append("版本不一致已 %.1f 小時（>%d）：%s" % (hrs, grace_h, "；".join(mism)))
    else:
        since = None
    # ③ 停更：發布日距今太久（門檻 80 天＝比史上最長間隔 71 天再寬一點）
    n = None
    if cur.get("patch_date"):
        n = days_since(cur["patch_date"], now_ts)
        if n > stale_days:
            bad.append("版本改動停在 %s 已經 %d 天（>%d 天）——官方 URL 格式又變了？"
                       % (p, n, stale_days))
    dpart = "發布日不明" if n is None else "%s 發布，%d 天前" % (cur["patch_date"], n)
    line = "遊戲版本：版本改動 %s（%s）／英文 %s／DDragon %s＝%s／圖鑑 %s" % (
        p or "？", dpart, pe or "？", dd or "？", ddpk or "？", ast or "？")
    if it:
        line += "／道具 %s" % it
    if mism:
        line += "  ⚠ 不一致（%s）：已 %.1f 小時%s" % (
            "；".join(mism), hrs, "" if hrs >= grace_h else "（滿 %d 小時才算異常）" % grace_h)
    else:
        line += " — 一致"
    return (line, bad, since)


def merge_versions(prev, cur, accept=False):
    """版本也採高水位：倒退不寫回基準（不然第二輪就被吃掉，跟 merge_baseline／merge_latest 同一個洞）。"""
    out = dict(prev)
    for k, v in cur.items():
        if not v:
            continue
        pv = prev.get(k)
        if k != "patch_date" and isinstance(pv, str) and ver_key(v) < ver_key(pv) and not accept:
            continue
        out[k] = v
    return out


# ══ 逐聯賽落後哨兵（#136～#140）═══════════════════════════════════════════
# 為什麼要有這條：上面那些列數／體積／最新一場全是**全站**指標，單一聯賽整段沒收會被別的聯賽蓋過去
# ——LPL 停收三天，data_2026.js 的列數照樣天天變多、「最新一場比賽」也照樣是今天，18 個指標一個都不會叫。
# 真相來源＝Leaguepedia Cargo（ScoreboardGames），比對「wiki 有、我們沒有」的**比賽日**（不是局數：
# 局數對不上的原因太多——BO 還沒打完、重賽、頁面分割——比賽日才是「整天沒收」的可靠訊號）。
#   ‧ 白名單 LAG_TIER1：只問我們本來就在收的六個一級聯賽。不能用「wiki 有的我們都要有」當真相，
#     wiki 還有一堆我們沒收的頁（#137 探測：PCS/2026 Season/Summer Season 38 局），六個 prefix 已逐一證過對得上。
#   ‧ 寬限 LAG_GRACE_H：開賽後 6 小時內的局不算我們落後（#137：3h 拿 126 班歷史重放誤報 2 次，
#     6h 誤報 0 而且偵測力沒掉）。
#   ‧ 門檻 LAG_THRESHOLD：落後 >= 2 個比賽日才算異常（#136：127 班歷史誤報 0）。
#   ‧ wiki 掛掉／回空陣列 ⇒ 'skip'。既不可以炸掉整份健檢，也不可以當成「沒落後」——
#     空陣列當 ok 的話，Cargo 一改欄名這條哨兵就永遠安靜。
# 這是 update_health.py **唯一**的對外連線（其餘都讀本機檔），出口只有 wiki_rows 一支，
# 測試就是接管它（update_health_test.py 第 ㉖ 組：網路六個出口全封死 + 13 種突變）。
LAG_TIER1 = ("LCK", "LPL", "LEC", "LCS", "CBLOL", "LCP")
LAG_GRACE_H = 6
LAG_WINDOW_D = 14
LAG_THRESHOLD = 2
LAG_FORM = "https://lol.fandom.com/wiki/Special:CargoExport"
# ── 國際賽（#2445）：上面六個 prefix 碰不到世界賽／MSI／First Stand／EWC。世界賽期間一級聯賽全部休賽，
# 逐聯賽落後與同一天少局等於**整段沒有在看任何比賽**（只剩 75 天的 STALE_DAYS）。
# wiki 的頁名跟我們的聯賽標籤不同形（2026 Season World Championship/Main Event ↔ WLDs），所以 wiki_rows 回傳前
# 把 ov 改寫成「標籤/原頁名」，判定直接重用 lag_problems／daycount_problems(tier1=INTL_LEAGUES)，同一個請求。
# EWC 只認主賽頁：`Esports World Cup 2026/Online Qualifiers/*` 在我們這裡是 EWCQ區域，標籤不同。
# 門檻量過（autopilot/_m2445_replay.txt）：2026 四個國際賽期間 52 版 data_2026.js 回放，落後 0 次；
# 少局 11 次全是 EWC 07-15～19 真的缺局（07-18 起缺到 07-26 以後，當時沒有任何人叫）；WLDs／MSI／FST 0 次。
INTL_LEAGUES = ("WLDs", "MSI", "FST", "EWC")
INTL_PAGE_RE = (("WLDs", re.compile(r"^\d{4} Season World Championship(/|$)")),
                ("MSI", re.compile(r"^\d{4} Mid-Season Invitational(/|$)")),
                ("FST", re.compile(r"^\d{4} First Stand(/|$)")),
                ("EWC", re.compile(r"^Esports World Cup \d{4}$")))
INTL_LIKE = ("% Season World Championship%", "% Mid-Season Invitational%", "% First Stand%", "Esports World Cup %")


def intl_relabel(rows):
    """把國際賽列的 ov 改寫成「我們的標籤/原頁名」；其餘列（含 EWC 線上資格賽）原樣，由 tier1 白名單濾掉。"""
    if not isinstance(rows, list):
        return rows
    out = []
    for r in rows:
        ov = (r.get("ov") or "") if isinstance(r, dict) else ""
        for lab, rx in INTL_PAGE_RE:
            if rx.match(ov):
                r = dict(r, ov=lab + "/" + ov)
                break
        out.append(r)
    return out


# 查詢只拉六個一級聯賽＋國際賽（#137 定案的寫法；#140 搬過來時漏了 LIKE ⇒ 二級聯賽一起回來）。
# order_by 是開賽時間**由舊到新** ⇒ 真撞到上限時被截掉的是**最新**的局 ⇒ 會被讀成「我們落後」。
# 所以回滿 LAG_LIMIT 列一律當「結果不完整」走略過，不拿來判定（#168）。
LAG_LIMIT = 2000
# 跨午夜的系列賽（#952）：比賽日是 UTC 日曆日 ⇒ 美洲賽區晚場 BO5 會跨過 UTC 午夜，一場系列賽變成「兩個比賽日」。
# 2026-10-07 14:53 實例：CBLOL 10-06 21:04～23:47 四局＋10-07 00:34 第五局 ⇒ OE 平常慢的那一天被灌成
# 「落後 2 個比賽日」而報異常（14:29 那輪 00:34 還在 6h 寬限內所以沒叫，24 分鐘後就叫了）。
# 判定改數「賽程段」：某天的第一局距前一個日曆日的最後一局 ≤ LAG_SERIES_GAP_H 小時 ⇒ 併進前一天那一段。
# 3 小時：同一系列賽局間 <1.5h；兩個真正不同的比賽日（LCK／LPL 連兩天）中間隔 15 小時以上。
LAG_SERIES_GAP_H = 3


def series_roots(times, gap_h=None):
    """[開賽時間字串] → {比賽日: 它所屬賽程段的第一天}（跨午夜的延續日指回前一天）。

    讀不懂的時間字串直接略過（那一天就自己當一段，等於舊行為）。"""
    gap = datetime.timedelta(hours=LAG_SERIES_GAP_H if gap_h is None else gap_h)
    first, last = {}, {}
    for t in times:
        try:
            x = datetime.datetime.strptime(str(t)[:16], "%Y-%m-%d %H:%M")
        except ValueError:
            continue
        d = x.strftime("%Y-%m-%d")
        first[d] = min(first.get(d, x), x)
        last[d] = max(last.get(d, x), x)
    root = {}
    for d in sorted(first):
        prev = (first[d] - datetime.timedelta(days=1)).strftime("%Y-%m-%d")
        root[d] = root[prev] if prev in last and first[d] - last[prev] <= gap else d
    return root

# ══ 聯賽標籤交叉比對（#178）═══════════════════════════════════════════════
# 為什麼要有：**OE 把「區域資格賽」標成 WLDs**。`LPL/2026 Season/Regional Finals` 09-17／18／19 各 4 局，
# 在我們的 data_2026.js 裡 league=`WLDs`、split 空 ⇒ 逐聯賽落後看不到 LPL 那三天 ⇒ 09-20 22:00 那班
# 報「LPL 落後 3 個比賽日」，但資料其實一局不差（#177 探針 autopilot/_m177_lag_probe.py 逐日隊名對過）。
# 2025-09-25～27、2024-08-31～09-02／09-12～14 也都掛 WLDs ⇒ 不是新壞掉，是哨兵（#136～#140）第一次碰到。
# 做法：某一天被判「缺」時，先拿 wiki 那天那個聯賽的隊名，去我們**全庫**（不限一級聯賽）同一天對一次，
#   對得上就當「有收，只是標籤不同」，而且**印出來**（「那天的局掛在 WLDs」）——靜靜吞掉就是 #47 那種病。
# **不可以整批放過標籤怪的日子**：#177 同一份對照裡 LEC／LCS／CBLOL 09-19 是真的還沒收（隊名一支都對不上），
#   那種必須照報。所以放過的條件是「隊名對得上」，不是「聯賽名長得像資格賽」。
# 門檻 CROSS_MIN_TEAMS=2：兩支隊名都對上才算同一場比賽。1 支太鬆——同一天別的聯賽剛好有同名戰隊
#   （同一組織在各區的隊伍常同名）就會把真的缺局吞掉。
CROSS_MIN_TEAMS = 2


def norm_team(s):
    """隊名正規化：只留英數小寫（`Top Esports`／`TOP ESPORTS`／`Top-Esports` 視為同一支）。"""
    return re.sub(r"[^0-9a-z]", "", str(s or "").lower())


def wiki_day_teams(rows, tier1=None):
    """{聯賽: {比賽日: {正規化隊名}}}——交叉比對用；`wiki_days` 與 `daycount_problems` 共用這一支。"""
    tier1 = tier1 or LAG_TIER1
    out = {}
    for r in rows or ():
        lg = (r.get("ov") or "").split("/")[0]
        if lg not in tier1:
            continue
        s = out.setdefault(lg, {}).setdefault(str(r.get("dt") or "")[:10], set())
        s.update(t for t in (norm_team(r.get("t1")), norm_team(r.get("t2"))) if t)
    return out


def cross_label(wteams, day_labels, min_hit=None, skip_label=None):
    """那天的局是不是其實有收、只是掛在**別的**聯賽標籤底下？

    wteams＝wiki 那天那個聯賽的隊名（已正規化）；day_labels＝我們那天的 {聯賽標籤: {隊名}}（全庫）。
    回 (標籤, 對上幾支) 或 None；對上最多隊名的那個標籤優先。

    `skip_label`＝正在檢查的那個聯賽自己，**一定要排除**（#178 寫完第一版被 update_health_test
    第 ㉙ 組七條打紅才發現）：同一天我們本來就有那個聯賽的局、只是少了其中一局時，
    隊名當然對得上自己 ⇒ 「少局」會被自己吞掉，連正控制（寬限改 0 應翻紅）都跟著啞。
    這條檢查要找的是「標籤掛錯」，跟自己比對沒有任何意義。"""
    min_hit = CROSS_MIN_TEAMS if min_hit is None else min_hit
    best = None
    for lab, ts in (day_labels or {}).items():
        if skip_label is not None and lab == skip_label:
            continue
        n = len(set(wteams) & set(ts))
        if n >= min_hit and (best is None or n > best[1]):
            best = (lab or "(無標籤)", n)
    return best


def wiki_rows(since, timeout=90):
    """打 Leaguepedia Cargo，回 [{"ov":…, "dt":…, "t1":…, "t2":…, "g":…}, …]。**唯一的對外出口**（測試接管這一支）。

    t1／t2／g（隊1／隊2／局號）是 #168 同一天少局拿來去重的（wiki 偶爾把同一局登錄兩次，LCP 08-13）；
    逐聯賽落後只讀 ov／dt。同一個請求，不多打。

    urllib 相關的 import 放在函式裡：健檢平常跑得很勤，模組層少載三個套件；
    測試把 urllib/socket 換掉時，函式內 import 拿到的仍是同一個（已被接管的）模組物件。"""
    import http.cookiejar
    import urllib.parse
    import urllib.request
    ua = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
          "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
          "Accept-Language": "en-US,en;q=0.9", "Referer": LAG_FORM}
    cj = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    try:                       # 先拿一次 cookie：直接打 CargoExport 偶爾被擋掉（#137）
        op.open(urllib.request.Request(LAG_FORM, headers=ua), timeout=30).read()
    except Exception:
        pass
    time.sleep(2)
    like = " OR ".join(['SG.OverviewPage LIKE "%s/%%"' % lg for lg in LAG_TIER1]
                       + ['SG.OverviewPage LIKE "%s"' % pat for pat in INTL_LIKE])
    p = {"tables": "ScoreboardGames=SG",
         "fields": "SG.OverviewPage=ov,SG.DateTime_UTC=dt,SG.Team1=t1,SG.Team2=t2,SG.N_GameInMatch=g",
         "where": 'SG.DateTime_UTC >= "%s" AND (%s)' % (since, like),
         "order_by": "SG.DateTime_UTC", "format": "json", "limit": str(LAG_LIMIT)}
    raw = op.open(urllib.request.Request(LAG_FORM + "?" + urllib.parse.urlencode(p),
                                         headers=ua), timeout=timeout).read()
    return intl_relabel(json.loads(raw.decode("utf-8", "replace")))


def wiki_days(since, fetch=None, tier1=None, teams_out=None):
    """回 (ok, {league: [開賽時間字串]}, why)。任何例外或空回應 → ok=False（呼叫端降級成略過）。

    `teams_out` 給一個 dict 就順便填 `{聯賽: {比賽日: {正規化隊名}}}`（#178 的聯賽標籤交叉比對要用）；
    回傳的形狀刻意不動，才不會把既有呼叫端與測試一起改掉。"""
    tier1 = tier1 or LAG_TIER1
    try:
        rows = (fetch or wiki_rows)(since)
        if not isinstance(rows, list) or not rows:
            return False, {}, "回應不是非空陣列"
        if len(rows) >= LAG_LIMIT:
            return False, {}, "回了 %d 列＝撞到上限，最新的局可能被截掉" % len(rows)
        if teams_out is not None:
            teams_out.update(wiki_day_teams(rows, tier1))
        out = collections.defaultdict(list)
        for r in rows:
            pref = (r.get("ov") or "").split("/")[0]
            if pref in tier1:
                out[pref].append(str(r.get("dt") or ""))
        return True, out, ""
    except Exception as e:
        return False, {}, "%s: %s" % (type(e).__name__, e)


def our_table(path):
    """回 (年度檔內容 dict, RAW_DATA 表)。spill_*.json 本身就是一張表（含表頭）⇒ dict 給空的。"""
    txt = io.open(path, encoding="utf-8").read()
    if path.endswith(".json"):
        return {}, json.loads(txt)
    D = json.loads(txt.split("=", 1)[1].strip().rstrip(";"))
    return D, D["tabs"]["RAW_DATA"]


def our_days(path, since, tier1=None, teams_out=None):
    """回 (fetched_at, {league: {比賽日字串}})——我們手上那幾天。

    `teams_out` 給一個 dict 就順便填 `{比賽日: {聯賽標籤: {正規化隊名}}}`，而且**不限 tier1**——
    交叉比對要找的就是「掛在別的標籤底下」的那些局（LPL 資格賽掛 WLDs），濾掉非一級聯賽等於把答案丟掉。

    只收「比賽日」不收局數：#137 的試跑版還帶著一組 (時間,藍,紅,局號) 去重，但判定從頭到尾
    只看「有哪些比賽日」⇒ 每日局數沒人讀 ⇒ 那是測不到的死分支（#139 突變測試：拿掉去重全套照樣全過）。
    欄位一律 hdr.index 查（年度資料是白名單制 88 欄，欄序會變，硬編偏移遲早讀到別欄）。"""
    tier1 = tier1 or LAG_TIER1
    D, R = our_table(path)
    ix = {n: i for i, n in enumerate(R[0])}
    out = collections.defaultdict(set)
    for r in R[1:]:
        d = str(r[ix["date"]] or "")
        if d[:10] < since:
            continue
        if teams_out is not None:
            s = teams_out.setdefault(d[:10], {}).setdefault(str(r[ix["league"]] or ""), set())
            s.update(t for t in (norm_team(r[ix["blue_teamname"]]),
                                 norm_team(r[ix["red_teamname"]])) if t)
        if r[ix["league"]] in tier1:
            out[r[ix["league"]]].add(d[:10])
    return D.get("fetched_at"), out


def lag_data_paths(now, window_d=None, root=None):
    """視窗 [now−window_d, now] 碰到的每一年的年度檔路徑（不管存不存在，由 lag_problems 判）。

    #164 之前 main 寫死 data/data_2026.js ⇒ 2027 賽季一開打，wiki 有 2027 的局、我們讀的 2026 檔
    不會再長 ⇒ 每班誤報六聯賽落後（定時炸彈）。年初視窗跨年時兩年都要讀（12 月底的局在前一年的檔）。
    root 晚綁（呼叫時才取 ROOT）：模組層常數會在 import 當下把真實 repo 焊死、沙盒接管不到（#96）。"""
    window_d = window_d or LAG_WINDOW_D
    root = ROOT if root is None else root
    since = now - datetime.timedelta(days=window_d)
    years = range(since.year, now.year + 1)
    out = [os.path.join(root, "data", "data_%d.js" % y) for y in years]
    # #2948：世界賽後的局（2026-11-10 LCP 升降賽 3 局）被 split_spill 搬去 csv_cache/spill_{隔年}.json，
    # 年度檔沒有、wiki 有 ⇒ 落後／少局兩條哨兵會把「我們有收、只是還沒併進隔年檔」報成少局
    # （重現：同一天少局在開賽滿 48h 的 11-12 22:00 班會報「LCP 少 3 局」）。隔年年度檔還沒長出來時，spill 就是我們手上的局；
    # 長出來之後 fetch_data 已把 spill 併進去，再讀一次會重複計數（相鄰天多的局還會抵掉真的少局）⇒ 只收前一種。
    for y in years:
        sp = os.path.join(root, "csv_cache", "spill_%d.json" % (y + 1))
        if os.path.exists(sp) and not os.path.exists(os.path.join(root, "data", "data_%d.js" % (y + 1))):
            out.append(sp)
    return out


def lag_problems(now, data_path, fetch=None, tier1=None,
                 grace_h=None, window_d=None, threshold=None):
    """回 (狀態, 訊息列表)；狀態 = "skip"（查不到）／"ok"／"bad"。

    data_path 可以是一個路徑或一串路徑（main 給 lag_data_paths 的結果）。
    **檔案不存在 ≠ 略過**：當成那一年我們一場都沒有。年初 data_2027.js 還沒長出來、wiki 已經有 2027 的局
    ⇒ 那是真的落後（管線沒收到新賽季），要照報、而且要講明是哪個檔不存在；靜靜略過就是 #47 那種病。
    **檔案在、但讀不懂**（寫到一半／JSON 壞掉）才略過——那已經有資料量那段的「讀不到」在報，
    這一項再叫只是重複；更重要的是不可以讓例外把整份健檢炸掉（#163 查到的：沒有結論、不存基準）。

    參數全部可注入是為了測試能把每個門檻單獨當變數推——正控制才有意義
    （「寬限改 0 就翻紅」證明的是寬限真的在作用，不是這組資料本來就會過）。"""
    tier1 = tier1 or LAG_TIER1
    grace_h = LAG_GRACE_H if grace_h is None else grace_h
    window_d = window_d or LAG_WINDOW_D
    threshold = LAG_THRESHOLD if threshold is None else threshold
    since = (now - datetime.timedelta(days=window_d)).strftime("%Y-%m-%d")
    cut = (now - datetime.timedelta(hours=grace_h)).strftime("%Y-%m-%d %H:%M")
    wt = {}
    ok, wk, why = wiki_days(since, fetch=fetch, tier1=tier1, teams_out=wt)
    if not ok:
        return "skip", ["查不到 Leaguepedia（%s）⇒ 略過逐聯賽落後檢查" % why]
    paths = [data_path] if isinstance(data_path, str) else list(data_path)
    od, missing, ot = collections.defaultdict(set), [], {}
    for p in paths:
        if not os.path.exists(p):
            missing.append(os.path.basename(p))
            continue
        try:
            _, one = our_days(p, since, tier1=tier1, teams_out=ot)
        except Exception as e:
            return "skip", ["讀不懂我們的年度檔 %s（%s: %s）⇒ 略過逐聯賽落後檢查"
                            % (os.path.basename(p), type(e).__name__, str(e)[:80])]
        for lg, ds in one.items():
            od[lg] |= set(ds)
    msgs, bad = [], []
    for lg in tier1:
        # since 這一刀不能只靠查詢的 where：伺服器若回了視窗外的舊局，我們這側 our_days 有濾、
        # wiki 側沒濾 ⇒ odays 空、wdays 一堆 ⇒ 停賽已久的聯賽天天被誤報（#139 沙箱第 ⑧ 組）。
        wdays = {t[:10] for t in wk.get(lg, []) if since <= t[:10] and t[:16] <= cut}
        odays = set(od.get(lg, {}))
        if not wdays and not odays:
            continue                       # 休賽中：連一行都不要佔（報告要短才有人看）
        # 用 > 不是 >=：我們「已經有」的那一天不可以再算進落後，否則真落後 1 天會被灌成 2 天
        gap = sorted(d for d in wdays if not odays or d > max(odays))
        # #178：被判缺的那幾天先逐日做聯賽標籤交叉比對——隊名對得上＝其實有收（掛在別的標籤），
        # 不算落後但要印出來；對不上的才是真的缺。
        behind, moved = [], []
        for d in gap:
            hit = cross_label(wt.get(lg, {}).get(d, set()), ot.get(d), skip_label=lg)
            (moved if hit else behind).append((d, hit))
        behind = [d for d, _ in behind]
        # #952：跨 UTC 午夜的延續日併回前一天那一段再數（訊息照列每一個日曆日，數的是賽程段）
        root = series_roots(wk.get(lg, []))
        sessions = sorted({root.get(d, d) for d in behind})
        tails = [d for d in behind if root.get(d, d) != d]
        line = "  %-6s 我們最後比賽日 %s｜wiki 之後還有 %d 個比賽日%s" % (
            lg, (max(odays) if odays else "(無)"), len(gap),
            ("：" + "、".join(gap)) if gap else "")
        if len(sessions) >= threshold:
            bad.append("%s 落後 %d 個比賽日（%s）" % (lg, len(sessions), "、".join(behind)))
            line += "  << 異常"
        msgs.append(line)
        if tails:
            msgs.append("         └ %s 是前一天那一系列賽跨過 UTC 午夜的延續（相隔 ≤ %dh）⇒ 併成同一個比賽日，算 %d 個"
                        % ("、".join(tails), LAG_SERIES_GAP_H, len(sessions)))
        if moved:
            msgs.append("         └ %s 其實有收、在我們這裡掛 %s（隊名對上 %d 支）⇒ 不算落後" % (
                "、".join(d for d, _ in moved),
                "、".join(sorted({h[0] for _, h in moved})),
                min(h[1] for _, h in moved)))
    if bad and missing:                    # 只在真的報落後時才講（沒落後時講「檔不存在」只是噪音）
        msgs.append("  （%s 不存在，當成那一年我們一場都沒有）" % "、".join(missing))
    return ("bad" if bad else "ok"), msgs + (["異常：" + "；".join(bad)] if bad else [])


# ══ 同一天少局哨兵（#167 探針 autopilot/_m167_gamecount_probe.py／#168 落地）══════════════
# 逐聯賽落後只比「有哪些比賽日」、門檻 2 天 ⇒ 某一天少幾局、或只落後 1 天，它一律印 ✓。
# #167 回放 git 歷史找到兩批真的缺局，當時健檢全是 ✓：
#   ‧ CBLOL 08-15 LØS vs VKS 兩局缺 16.5 天（08-18 → 09-01 12:13 才進來）
#   ‧ LEC 09-12 第 5 局＋LCS 09-12 SR vs C9 三局缺 3.5 天（09-13 22:08 → 09-16 10:08，連五班）
# 兩批都是 OE 晚上架、管線照規矩跟 OE ⇒ 這條**只報不補**（要不要改從 Leaguepedia 補是使用者的決定）。
#   ‧ DAYCOUNT_GRACE_H＝48：只比開賽滿 48 小時的局。08-16～09-16 超過 36h 才進來的只有 09-12 那批
#     （76～79h），次慢 43～44h（autopilot/_m167_oe_lag_hist.txt）⇒ 過去一個月剛好只叫那兩件。
#   ‧ 我們這側多收 DAYCOUNT_SLACK_H 小時：同一局兩邊開賽時間不一樣、剛好跨在 48h 那一刀上時，
#     wiki 算進來、我們沒算 ⇒ 誤報一班。**5 小時是給補檔局的假時鐘**（#171 量的，autopilot/_m171_fill_time_probe.txt）：
#     OE 的局跟 wiki 差 ≤0.05h，但 gol.gg 補檔的開賽時間是 fetch_fill 的假時鐘（min(9+3×系列序+局序, 23):局序×7:00），
#     08-01 起 106 版實測最多晚 3.75h（LPL 08-14 JDG vs AL G3 17:14 vs wiki 13:29 ⇒ 08-16 22:00 那班誤報）、
#     套到 wiki 全部比賽日的理論最大 LPL +3.87h／LCK +4.03h。逐小時重放 772 點：slack 3 有那一點誤報，4／5／6 都 0、
#     真缺叫聲逐點相同（autopilot/_m171_replay_s*.txt）⇒ 取 5（理論最大值再留 1 小時）。
#     多收的代價：當天少局要等「那一局之後 slack 小時內沒有別局」才叫，實際上就是當天最後一局滿 48h 那班，幾乎沒差。
#   ‧ **wiki 比我們多才算**：我們多＝人工釘住的補局（fetch_fill 的 PBFIX，LCK 08-01）或 wiki 重複登錄
#     （LCP 08-13 兩局各兩筆 ⇒ wiki 側先用 (開賽分鐘, 隊1, 隊2, 局號) 去重）。
#   ‧ 相鄰 ±1 天合併後 wiki 仍比我們多才算：開賽時間跨午夜、補檔用佔位時間掛到前一天，都不該叫。
#     合併時相鄰天兩側都用我們那一刀（ocut）數（#170）：wiki 相鄰天若用 48h，slack 多收的局會被當成「我們多」
#     去抵當天的少局 ⇒ 真缺被抵掉。08-16 起每小時重放 772 點：補回 6 點真缺沒叫、已知以外 0（autopilot/_m170_slack_probe.txt）。
#   ‧ 不跟逐聯賽落後重複叫：「我們最後比賽日之後」那幾天若多到逐聯賽落後自己會叫（用它的寬限算、
#     >= LAG_THRESHOLD），就留給它；只落後 1 天卻已超過 48 小時的，歸這裡。
#   ‧ wiki 查不到／回空／撞上限、年度檔讀不懂 ⇒ skip（跟逐聯賽落後同一個降級）；年度檔不存在＝那一年 0 局。
#   ‧ 視窗 DAYCOUNT_WINDOW_D＝30 天，**不跟逐聯賽落後共用 14 天**（#169）：CBLOL 08-15 缺了 16.5 天，
#     14 天視窗在 08-30 12:17 起就滑出去、之後四班照印 ✓（資料其實缺到 09-01）。重放 08-16 起 65 版：
#     21／30／45／60／90 天叫聲完全相同（已知兩批以外 0、缺著卻沒叫只剩 48h 寬限內那兩班），
#     請求 90 天 731 列／3.0 秒＝跟 14 天一樣快（autopilot/_m169_window_probe.txt）。取 30＝最長真實案例的近兩倍。
#     代價：一局真的永遠補不回來時，會連叫約 30 天（每天兩班）才滑出去。
# 這次**局數有人讀**，所以兩側的去重都不是死分支（#139 那條教訓的反面，測試 ㉙ 有突變專打去重）。
DAYCOUNT_GRACE_H = 48
DAYCOUNT_SLACK_H = 5
DAYCOUNT_WINDOW_D = 30


def wiki_game_counts(rows, since, cut, tier1=None):
    """回 ({聯賽: Counter(日→局數)}, {(聯賽, 日): 當天最早開賽 "YYYY-MM-DD HH:MM"})。

    只收 since <= 開賽日、開賽分鐘 <= cut 的局；以 (聯賽, 開賽分鐘, 隊1, 隊2, 局號) 去重。
    舊的假出口（和 #168 之前的 wiki_rows）只有 ov／dt ⇒ 缺欄時等於用開賽分鐘去重，不可以丟例外。"""
    tier1 = tier1 or LAG_TIER1
    cnt, first, seen = collections.defaultdict(collections.Counter), {}, set()
    for r in rows:
        lg = (r.get("ov") or "").split("/")[0]
        t = str(r.get("dt") or "")
        if lg not in tier1 or t[:10] < since or t[:16] > cut:
            continue
        k = (lg, t[:16], r.get("t1"), r.get("t2"), str(r.get("g")))
        if k in seen:
            continue
        seen.add(k)
        cnt[lg][t[:10]] += 1
        if t[:16] < first.get((lg, t[:10]), "9999"):
            first[(lg, t[:10])] = t[:16]
    return cnt, first


def our_game_counts(path, since, cut, tier1=None, teams_out=None):
    """回 ({聯賽: Counter(日→局數)}, {聯賽: {視窗內所有比賽日}})。

    局數只收開賽分鐘 <= cut；比賽日集合不看 cut（給「我們最後比賽日」用，跟 our_days 同一個定義）。
    年度檔一局 6 列（5 名選手＋隊伍列）⇒ 以 (date, 藍隊, 紅隊, 局號) 去重。欄位一律 hdr.index 查。"""
    tier1 = tier1 or LAG_TIER1
    _, R = our_table(path)
    ix = {n: i for i, n in enumerate(R[0])}
    cnt, days, seen = collections.defaultdict(collections.Counter), collections.defaultdict(set), set()
    for r in R[1:]:
        lg = r[ix["league"]]
        d = str(r[ix["date"]] or "")
        if d[:10] < since:
            continue
        if teams_out is not None:   # #178 交叉比對用：**不限 tier1**（要找的就是掛在別的標籤那些局）
            s = teams_out.setdefault(d[:10], {}).setdefault(str(lg or ""), set())
            s.update(t for t in (norm_team(r[ix["blue_teamname"]]),
                                 norm_team(r[ix["red_teamname"]])) if t)
        if lg not in tier1:
            continue
        days[lg].add(d[:10])
        if d[:16] > cut:
            continue
        k = (lg, d, r[ix["blue_teamname"]], r[ix["red_teamname"]], str(r[ix["game"]]))
        if k in seen:
            continue
        seen.add(k)
        cnt[lg][d[:10]] += 1
    return cnt, days


def _shift_day(d, n):
    return (datetime.datetime.strptime(d, "%Y-%m-%d") + datetime.timedelta(days=n)).strftime("%Y-%m-%d")


def daycount_problems(now, data_path, fetch=None, tier1=None, grace_h=None, slack_h=None,
                      window_d=None, lag_grace_h=None, lag_threshold=None, lag_window_d=None):
    """回 (狀態, 訊息列表)；狀態 = "skip"／"ok"／"bad"。now 是 UTC（跟 lag_problems 同一個時鐘）。

    data_path 可以是一個路徑或一串（main 給 lag_data_paths(now, DAYCOUNT_WINDOW_D) 的結果——
    視窗 30 天，年初要讀到前一年的檔，不可以拿逐聯賽落後那串 14 天的）。參數全部可注入：
    測試把每個門檻單獨推一格當正控制（寬限改 0 就翻紅＝寬限真的在作用）。"""
    tier1 = tier1 or LAG_TIER1
    grace_h = DAYCOUNT_GRACE_H if grace_h is None else grace_h
    slack_h = DAYCOUNT_SLACK_H if slack_h is None else slack_h
    window_d = window_d or DAYCOUNT_WINDOW_D
    lag_grace_h = LAG_GRACE_H if lag_grace_h is None else lag_grace_h
    lag_threshold = LAG_THRESHOLD if lag_threshold is None else lag_threshold
    lag_window_d = lag_window_d or LAG_WINDOW_D
    fmt = "%Y-%m-%d %H:%M"
    since = (now - datetime.timedelta(days=window_d)).strftime("%Y-%m-%d")
    lsince = (now - datetime.timedelta(days=lag_window_d)).strftime("%Y-%m-%d")
    cut = (now - datetime.timedelta(hours=grace_h)).strftime(fmt)
    ocut = (now - datetime.timedelta(hours=grace_h - slack_h)).strftime(fmt)
    lcut = (now - datetime.timedelta(hours=lag_grace_h)).strftime(fmt)
    try:
        rows = (fetch or wiki_rows)(since)
    except Exception as e:
        return "skip", ["查不到 Leaguepedia（%s: %s）⇒ 略過同一天少局檢查" % (type(e).__name__, e)]
    if not isinstance(rows, list) or not rows:
        return "skip", ["查不到 Leaguepedia（回應不是非空陣列）⇒ 略過同一天少局檢查"]
    if len(rows) >= LAG_LIMIT:
        return "skip", ["Leaguepedia 回了 %d 列＝撞到上限、結果不完整 ⇒ 略過同一天少局檢查" % len(rows)]
    try:
        wc, first = wiki_game_counts(rows, since, cut, tier1)
        wl, _ = wiki_game_counts(rows, since, lcut, tier1)       # 逐聯賽落後那一刀：判「留給它叫」
        wo, _ = wiki_game_counts(rows, since, ocut, tier1)       # 我們那一刀：±1 天合併時相鄰天兩側同一刀
        wt = wiki_day_teams(rows, tier1)                         # #178 交叉比對：wiki 逐日隊名
    except Exception as e:
        return "skip", ["Leaguepedia 回應的形狀不對（%s: %s）⇒ 略過同一天少局檢查" % (type(e).__name__, e)]
    paths = [data_path] if isinstance(data_path, str) else list(data_path)
    oc, od = collections.defaultdict(collections.Counter), collections.defaultdict(set)
    ot = {}
    for p in paths:
        if not os.path.exists(p):
            continue                       # 不存在＝那一年我們一場都沒有（同逐聯賽落後）
        try:
            c, ds = our_game_counts(p, since, ocut, tier1, teams_out=ot)
        except Exception as e:
            return "skip", ["讀不懂我們的年度檔 %s（%s: %s）⇒ 略過同一天少局檢查"
                            % (os.path.basename(p), type(e).__name__, str(e)[:80])]
        for lg, cc in c.items():
            oc[lg].update(cc)
        for lg, dd in ds.items():
            od[lg] |= dd
    msgs, bad = [], []
    for lg in tier1:
        last = max(od[lg]) if od.get(lg) else ""
        # 「逐聯賽落後會不會叫」要照它自己的 14 天視窗重算一次（#169 視窗拉開成 30 天之後才分得出來）：
        # 我們最後比賽日 20 天前、wiki 在 18 天前和 3 天前各有一天 ⇒ 用 30 天數是 2 天（≥門檻、全部讓出去），
        # 逐聯賽落後卻只看得到 3 天前那 1 天（不叫）⇒ 兩條都啞。它真的會叫時，才把我們最後比賽日之後整段讓給它。
        llast = max((d for d in od.get(lg, ()) if d >= lsince), default="")
        # #178：讓出去的條件要跟逐聯賽落後**現在**的算法一致——它已經把「隊名對得上＝掛在別的標籤」
        # 那幾天扣掉了，這裡不扣的話會把整段讓給一個不會叫的哨兵 ⇒ 兩條都啞（#169 那種病）。
        lbehind = [d for d in wl.get(lg, {}) if d >= lsince and d > llast
                   and not (oc.get(lg, {}).get(d, 0) == 0
                            and cross_label(wt.get(lg, {}).get(d, set()), ot.get(d), skip_label=lg))]
        owned = {d for d in wl.get(lg, {}) if d > last} if len(lbehind) >= lag_threshold else set()
        W, O = wc.get(lg, collections.Counter()), oc.get(lg, collections.Counter())
        for d in sorted(W):
            if d in owned or W[d] <= O[d]:
                continue
            # #178：同一天的局整批掛在別的聯賽標籤（OE 把區域資格賽標成 WLDs）⇒ 我們這一格是 0，
            # 逐聯賽落後放過之後這裡會接著誤報「少 4 局」。隊名對得上就不算少局，但照樣印一行。
            xhit = (cross_label(wt.get(lg, {}).get(d, set()), ot.get(d), skip_label=lg)
                    if O[d] == 0 else None)
            if xhit:
                msgs.append("  %-6s %s wiki %d 局、我們 %d 局，但那天的局在我們這裡掛 %s"
                            "（隊名對上 %d 支）⇒ 不算少局" % (lg, d, W[d], O[d], xhit[0], xhit[1]))
                continue
            # 相鄰天「我們比 wiki 多」的局才抵得掉當天的少局，而相鄰天兩側要用同一刀（我們那一刀 ocut）數（#170）。
            # #168 的寫法 wiki 相鄰天用 48h、我們用 45h ⇒ slack 收進來的局被當成多的、抵掉真的少局
            # （CBLOL 08-15 少 2 局：隔天 3 局剛滿 45h ⇒ 08-18 22:00～08-19 01:00 啞了 4 小時；LCS 09-12 在 09-16 03:00 同一個病）。
            # 當天的少局仍照寬限算（W[d]，開賽未滿 48h 的不算少）。
            WO = wo.get(lg, collections.Counter())
            if W[d] - O[d] <= sum(O[x] - WO[x] for x in (_shift_day(d, -1), _shift_day(d, 1))):
                continue
            hrs = (now - datetime.datetime.strptime(first[(lg, d)], fmt)).total_seconds() / 3600.0
            s = "%s %s 少 %d 局（wiki %d、我們 %d；最早一局開賽 %d 小時前）" % (
                lg, d, W[d] - O[d], W[d], O[d], int(hrs))
            bad.append(s)
            msgs.append("  %s  << 異常" % s)
    return ("bad" if bad else "ok"), msgs + (["異常：" + "；".join(bad)] if bad else [])



# ══ 積分逐場「新鮮度」（#143；探針原型 autopilot/_m142_soloq_fresh_probe.py）═══════════
# 為什麼要有這一項：上面積分那三個指標（soloq.players／soloq.found／soloq_matches.files）
# 全是**數量**的高水位。dpm.lol／Riot 那頭一旦壞掉（API 改版、帳號檔錯配、逐場抓到 0 筆又不報錯），
# 這三個數字**一個都不會動**——檔案還是 425 個、選手還是 1096 位、有牌位還是 811 位，
# 只是每一個檔裡的最後一局永遠停在壞掉那一天 ⇒ 健檢一路印「✓ 沒有異常」。
# 跟 #47（讀到上一班日誌）／#49（印舊快照）／#98（列數不再變多）／#99（版本不再往前）
# 同一種病（**沒變化被讀成沒問題**）換到積分這個入口，而 ⑤c＋⑤d 每班 198 秒是整條管線最貴也最脆的一段。
# 真相來源＝逐場檔自己的 "t"（epoch ms，Riot 的對局資料帶進來的開打時間，不是我們算的）＝獨立證人。
SQF_HEAD_BYTES = 8192    # 便宜路徑每個檔只讀開頭這麼多（一局約 900 位元組，夠拿到第一局）
SQF_STALE_H = 30         # 全庫最新一局這麼久沒往前＝落後（30h＝連續兩班都沒抓到任何新局）
SQF_THIN_MIN = 20        # 「有在動」的檔少於這麼多＝總量還在、只剩零星幾個檔在動
SQF_THIN_H = 24          # 「有在動」的窗口——距**最新一局**這麼多小時內有新局就算在動
# ⚠ 稀疏那一項的窗口要釘在「最新一局」而不是「現在」（#143 寫邊界斷言時抓到的真缺陷）：
#   釘在現在的話，漏一整班（26 小時沒抓）時 24 小時內一個檔都沒有 ⇒ 稀疏當場誤報，
#   而 SQF_STALE_H=30（刻意容許「兩班之間 12h ＋ 一整班沒跑 12h ＋ 深夜空窗」）就變成一句空話：
#   真正把關的其實是 24 小時。釘在最新一局＝問「這條線上一次動的時候，有多少個帳號跟著動」，
#   兩種壞法才各自獨立：全部停了看 SQF_STALE_H，只剩零星在動看這裡。
SQF_T_RE = re.compile(r'"t":\s*(\d{10,16})')


def sqf_ts(ms):
    return "-" if not ms else datetime.datetime.fromtimestamp(ms / 1000.0).strftime("%Y-%m-%d %H:%M")


def sqf_scan(files, head_only, head_bytes=None):
    """回 {檔名: 該檔最大的 t}；head_only=True 只讀開頭 head_bytes 個字元（讀不到的檔算 0，不要炸）。"""
    hb = SQF_HEAD_BYTES if head_bytes is None else head_bytes
    out = {}
    for f in files:
        try:
            with io.open(f, encoding="utf-8", errors="replace") as fh:
                s = fh.read(hb) if head_only else fh.read()
        except Exception:
            out[os.path.basename(f)] = 0
            continue
        v = SQF_T_RE.findall(s)
        out[os.path.basename(f)] = max(int(x) for x in v) if v else 0
    return out


def sqf_buckets(vals, now_ms):
    """每個檔「最後一局距現在多久」的分佈（順序就是印出來的順序）。"""
    b = {"<24h": 0, "<72h": 0, "<7d": 0, "<30d": 0, ">=30d": 0, "沒有對局": 0}
    for m in vals:
        if not m:
            b["沒有對局"] += 1
            continue
        h = (now_ms - m) / 3600000.0
        if h < 24:
            b["<24h"] += 1
        elif h < 72:
            b["<72h"] += 1
        elif h < 168:
            b["<7d"] += 1
        elif h < 720:
            b["<30d"] += 1
        else:
            b[">=30d"] += 1
    return b


def soloq_fresh(now_ms=None, mdir=None, files=None,
                stale_h=None, thin_min=None, thin_h=None, head_bytes=None):
    """回 (state, 要印的那一行, [異常…])；state＝"ok"／"bad"。

    **便宜路徑與它的保險**（#142）：實測 425 個逐場檔都是新到舊排序（第一局就是最大的 t），
    所以只讀每個檔開頭 SQF_HEAD_BYTES 就夠（0.02s，整檔掃是冷 3.9s／熱 0.6s）。
    但「新到舊」是對產出端的**假設**——所以便宜路徑一旦判定落後，**先整檔重掃再下結論**：
    假設哪天壞掉只會讓這一項變慢，不會誤報。（要逐檔比對兩條路徑就跑那支探針的 --full。）

    「一個 .js 都沒有」算**異常**而不是「資料很新」：這一項存在的理由就是「沒變化被讀成沒問題」。
    """
    now_ms = time.time() * 1000 if now_ms is None else now_ms
    mdir = os.path.join(ROOT, "soloq_matches") if mdir is None else mdir
    stale_h = SQF_STALE_H if stale_h is None else stale_h
    thin_min = SQF_THIN_MIN if thin_min is None else thin_min
    thin_h = SQF_THIN_H if thin_h is None else thin_h
    files = sorted(glob.glob(os.path.join(mdir, "*.js"))) if files is None else files
    if not files:
        return ("bad", "積分逐場新鮮度：⚠ %s 一個 .js 都沒有（不是「資料很新」）" % mdir,
                ["積分逐場目錄一個 .js 都沒有（%s；不是資料很新）" % mdir])
    head = sqf_scan(files, True, head_bytes)
    mx = max(head.values())
    up = ""
    if mx and (now_ms - mx) / 3600000.0 >= stale_h:
        head = sqf_scan(files, False, head_bytes)
        mx = max(head.values())
        up = "（便宜路徑判定落後 ⇒ 已整檔重掃）"
    if not mx:
        return ("bad", "積分逐場新鮮度：⚠ %d 個檔一個 t 都沒有（格式變了？）" % len(files),
                ["積分逐場 %d 個檔一個 t 都沒有（逐場檔格式變了？）" % len(files)])
    age_h = (now_ms - mx) / 3600000.0
    bk = sqf_buckets(head.values(), now_ms)
    moved = sum(1 for m in head.values() if m and (mx - m) / 3600000.0 < thin_h)
    bad = []
    if age_h >= stale_h:
        bad.append("積分逐場最新一局已經 %.1f 小時沒往前（>%dh）——dpm.lol／Riot 那頭可能壞了，"
                   "檔數與選手數不會動" % (age_h, stale_h))
    if moved < thin_min:
        bad.append("積分逐場距最新一局 %d 小時內有新局的檔只有 %d 個（<%d）——總量還在、只剩零星檔在動"
                   % (thin_h, moved, thin_min))
    # 分桶是互斥區間、六桶全印（相加＝檔數）。#163 之前印「24h 171／72h 74／>=30d 50」：
    # 讀起來像累計（72h 比 24h 還少？），而且漏掉 3~7 天／7~30 天兩桶，加起來對不上檔數。
    line = ("積分逐場新鮮度：%s 最新一局 %s（%.1f 小時前）；%d 個檔裡跟著動 %d（距最新一局 %dh 內）"
            "；各檔最後一局距現在：<24h %d／24~72h %d／3~7天 %d／7~30天 %d／≥30天 %d／沒有對局 %d%s"
            % ("⚠" if bad else "✓", sqf_ts(mx), age_h, len(files), moved, thin_h,
               bk["<24h"], bk["<72h"], bk["<7d"], bk["<30d"], bk[">=30d"], bk["沒有對局"], up))
    return ("bad" if bad else "ok"), line, bad


# ── OBGG 帳號連續幾班沒更新（2026-10-28 主對話迴圈 #2179）───────────────────────
# #2178 才發現：www.obgg.net 從 10-27 10:00 起 TCP 直接逾時，fetch_obgg_accounts 連續 4 班
# 「zone 9 全失敗 → 不更新 soloq_accounts.json」，但那支 exit 0、帳號檔沿用舊版（沒被寫壞）、
# 列數高水位一個都沒動 ⇒ 健檢連 4 班印「✓ 沒有異常」，前幾輪 LOG 只記了「最久 199.8s」沒追。
# 這是外站掛掉、我們修不了，所以 ≥OBGG_WARN_SHIFTS 班只印提醒（不進結論、不留 HEALTH_ALERT，
# 否則外站停擺幾天就天天亮警示檔）；連到 ≥OBGG_BAD_SHIFTS 班（一週，LPL/LCK 帳號真的會過時）才列異常。
# 證據：當班 update_log.txt ＋ shift_log_archive 留底的 autopilot/shift_logs/update_log_YYYYMMDD_HHMM.txt
# （publish.bat 先跑健檢再歸檔 ⇒ 當班要讀 update_log.txt 本身；同一班兩邊都有時以當班為準）。
OBGG_WARN_SHIFTS = 2
OBGG_BAD_SHIFTS = 14
SHIFT_LOG_DIR = os.path.join(ROOT, "autopilot", "shift_logs")


def obgg_state(text):
    """一班日誌裡 fetch_obgg_accounts 的結果：'ok'（有寫出帳號檔）／'fail'（拒絕更新）／None（這班沒跑這步）。"""
    if not text:
        return None
    i = text.find("---- fetch_obgg_accounts（")
    if i < 0:
        return None
    j = text.find("\n---- ", i + 1)
    blk = text[i:] if j < 0 else text[i:j]
    if "不更新 soloq_accounts.json" in blk:
        return "fail"
    if "OBGG 帳號更新：" in blk:
        return "ok"
    return None


def shift_key_of(start_at):
    """run_update 開始時間 → 班次鍵 YYYYMMDD_HHMM（跟歸檔檔名同一套；中午前算 10:00 班，之後算 22:00 班）。"""
    ts = start_ts(start_at)
    if ts is None:
        return None
    lt = time.localtime(ts)
    return time.strftime("%Y%m%d", lt) + ("_1000" if lt.tm_hour < 16 else "_2200")


def obgg_streak(states):
    """states：[(班次鍵, 'ok'|'fail'|None)]，任意順序。從最新一班往回數連續 'fail' 幾班
    （None＝那班沒跑這步，跳過不算也不中斷）。回 (連續班數, 最早那班的鍵)。"""
    n, since = 0, None
    for k, st in sorted(states, key=lambda x: x[0], reverse=True):
        if st is None:
            continue
        if st != "fail":
            break
        n, since = n + 1, k
    return n, since


def obgg_shift_states(cur_text=None, cur_start=None, log_dir=None, state_of=None):
    d = SHIFT_LOG_DIR if log_dir is None else log_dir
    state_of = obgg_state if state_of is None else state_of
    got = {}
    for f in glob.glob(os.path.join(d, "update_log_*_*.txt")):
        m = re.search(r"update_log_(\d{8}_\d{4})\.txt$", f)
        if m:
            try:
                got[m.group(1)] = state_of(io.open(f, encoding="utf-8", errors="replace").read())
            except Exception:
                pass
    k = shift_key_of(cur_start)
    if k and cur_text is not None:
        got[k] = state_of(cur_text)
    return sorted(got.items())


def obgg_problems(states, warn=None, bad_n=None):
    """回 (印出的那一行, 進結論的異常清單)。"""
    warn = OBGG_WARN_SHIFTS if warn is None else warn
    bad_n = OBGG_BAD_SHIFTS if bad_n is None else bad_n
    known = [x for x in states if x[1] is not None]
    if not known:
        return "OBGG 帳號：（找不到任何一班有跑 fetch_obgg_accounts 的日誌）", []
    n, since = obgg_streak(states)
    if n == 0:
        return "OBGG 帳號：✓ 最近一班有更新 soloq_accounts.json", []
    msg = "OBGG 帳號：連續 %d 班「不更新 soloq_accounts.json」（從 %s 那班起；帳號檔沿用舊版、沒被寫壞）" % (n, since)
    if n >= bad_n:
        return "⚠ " + msg + " ⇒ 已滿 %d 班，LPL/LCK 帳號會過時，要人工看（換來源／確認 OBGG 是否改址）" % bad_n,             ["OBGG 連續 %d 班沒更新帳號（從 %s）" % (n, since)]
    if n >= warn:
        return "⚠ 提醒：" + msg + "；外站連不上我們修不了，只告知、不進結論（滿 %d 班才列異常）" % bad_n, []
    return msg + "（單班失敗先觀察）", []


# ── dpm 逐場連續幾班熔斷（2026-11-02 主對話迴圈 #2438）──────────────────────────
# #2437：11-01 22:00／11-02 10:00 連兩班 ⑤d「⚡ dpm 熔斷」、432 個帳號整班沒問，全庫最新一局停在 24.6 小時前；
# 那支 exit 0、列數高水位不動，SQF_STALE_H=30 要第三班才叫 ⇒ 兩班都印「✓ 沒有異常」，
# 而積分頁預設「昨天」範圍已經沒有任何可點的選手（使用者看得到的壞）。
# 門檻量過：2026-10-04～11-02 共 60 班留底，熔斷 3 班、連兩班只有這一次 ⇒ 2 班列異常不會變狼來了。
# 跟 OBGG 不同（那邊 14 班才異常）：帳號檔舊一週還能用，逐場停一天使用者就看到空表。
# 單班只印不列：下一班會從原 newestT 補，不丟資料。
DPM_FUSE_BAD_SHIFTS = 2


def dpm_fuse_block(text):
    """一班日誌裡 fetch_soloq_update 那一段；沒跑這步回 None。"""
    if not text:
        return None
    i = text.find("---- fetch_soloq_update（")
    if i < 0:
        return None
    j = text.find("\n---- ", i + 1)
    return text[i:] if j < 0 else text[i:j]


def dpm_fuse_state(text):
    """'fail'（熔斷）／'ok'（有跑批次預抓、沒熔斷）／None（這班沒跑這步，或沒走到預抓）。"""
    if text and "⏱ Riot 逐場：完成" in text:   # 2027-01-02 起逐場改走 Riot 官方 API（fetch_soloq_riot）
        return "ok"
    blk = dpm_fuse_block(text)
    if blk is None:
        return None
    if "⚡ dpm 熔斷小結" in blk:
        return "fail"
    return "ok" if "批次預抓" in blk else None


def dpm_fuse_problems(states, cur_text=None, bad_n=None):
    """回 (印出的那一行, 進結論的異常清單)。cur_text 只用來附「這班限流等了多久」。"""
    bad_n = DPM_FUSE_BAD_SHIFTS if bad_n is None else bad_n
    if not [x for x in states if x[1] is not None]:
        return "dpm 逐場：（找不到任何一班有跑批次預抓的日誌）", []
    n, since = obgg_streak(states)
    if n == 0:
        m = re.search(r"限流等待 (\d+) 次共 (\d+)s", dpm_fuse_block(cur_text) or "")
        return "dpm 逐場：✓ 最近一班沒有熔斷" + ("（有被限流，等待 %s 次共 %ss 後問到）" % m.groups() if m else ""), []
    msg = "dpm 逐場：連續 %d 班熔斷（從 %s 那班起；那幾班多數帳號沒問到新局）" % (n, since)
    if n >= bad_n:
        return "⚠ " + msg + " ⇒ 積分頁會開始缺人；已手動補抓的話，下一班沒熔斷就自動解除",             ["dpm 連續 %d 班熔斷（從 %s）" % (n, since)]
    return msg + "（單班先觀察，下一班會從原 newestT 補）", []


# ── Sheep Esports 直抓來源過時（2026-11-22 主對話迴圈 #3541）────────────────────
# #3540：X 的免登入內嵌時間軸從 11-19 晚上起整份換成凍結的舊精選（101 則裡 100 則是 2023～2025 年的），
# fetch_sheep() 照 start 日期濾完剩 0 ⇒ 日誌只有「新增 0 則」、exit 0、則數不變，跟「今天真的沒消息」
# 長得一模一樣，44 小時沒有任何指標出聲。判「來源死了沒」要拿另一條獨立進來的同源消息當對照：
#   A＝transfers_sheep_src.json（直抓累積檔）最新一則推文的時間
#   B＝transfers.js extra 裡網址是 x.com/Sheep_Esports/status/… 的推文（PTT 轉貼、每小時複查掛上來的）
# 兩邊都從推文 ID（snowflake）解時間＝同一把鐘，不靠各自的 d 欄（extra 的 d 是 PTT 發文時間）。
# 三個條件都成立才提醒：A 距現在 > SHEEP_STALE_H、比 A 新的轉貼推文 ≥ SHEEP_MIN_NEWER 則、
# 其中最新的比 A 新 > SHEEP_GAP_H。（沒有比 A 新的＝可能真的沒消息；只有 1 則＝可能是直抓的轉會字眼
# 過濾本來就不收的那種推文。）只認同一個帳號：SheepEsportsBR 是另一條時間軸，直抓本來就不抓。
# 2026-11-22 01:13 現況：A＝11-19 22:39（50.6 小時前）、比它新的轉貼 5 則、最新 11-21 06:12 ⇒ 會提醒。
# 外站不給、我們修不了 ⇒ 只告知、不進結論（跟 OBGG 的提醒級同一個等級）；換來源是使用者的決定。
SHEEP_SRC = os.path.join(ROOT, "transfers_sheep_src.json")
TRANSFERS_JS = os.path.join(ROOT, "transfers.js")
SHEEP_HANDLE = "Sheep_Esports"
SHEEP_STALE_H = 48
SHEEP_GAP_H = 24
SHEEP_MIN_NEWER = 2
TW_EPOCH_MS = 1288834974657
# 2026-12-03 #4145：A 改看「內嵌時間軸本身」。累積檔 11-20 以後的則數是對話端人工補的（e6360bc9 補 102 則、之後每日補），
# 拿它當 A 會被補資料騙成「26 小時前還有新的」；時間軸自己其實停在 11-19 02:21。fetch_sheep() 每次問到（200）
# 會把時間軸本身的則數／最新一則 ID 記在 SHEEP_TL，有那份紀錄就拿它當 A，對照組＝累積檔裡比它新的＋PTT 轉貼的。
# 還沒有紀錄（檔案不在／讀不到）⇒ 照舊看累積檔，並在行尾註明。
SHEEP_TL = os.path.join(ROOT, "csv_cache", "sheep_timeline.json")
SHEEP_TL_ASK_STALE_H = 24     # 紀錄本身多久沒更新（一直 429 沒問到）就在那一行註明


def snowflake_ts(tid):
    """推文 ID（snowflake）→ 發文時間（epoch 秒）；不是 snowflake 長相的回 None。"""
    s = str(tid or "")
    if not s.isdigit() or len(s) < 15:
        return None
    return ((int(s) >> 22) + TW_EPOCH_MS) / 1000.0


def sheep_direct_latest(path=None):
    """直抓累積檔最新一則的時間（epoch 秒）；檔案讀不到／沒有任何可解的 ID 回 None。"""
    path = SHEEP_SRC if path is None else path
    try:
        acc = json.load(io.open(path, encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(acc, list):
        return None
    ts = [snowflake_ts(x.get("id")) for x in acc if isinstance(x, dict)]
    ts = [t for t in ts if t]
    return max(ts) if ts else None


def sheep_relay_tweets(path=None, handle=None):
    """transfers.js extra 裡同帳號的推文 {推文 ID: 時間}。
    檔案讀不到／沒有 extra 回 None（跟「讀到了、一則都沒有」的 {} 分開）。"""
    path = TRANSFERS_JS if path is None else path
    handle = (SHEEP_HANDLE if handle is None else handle).lower()
    try:
        ex = js_obj(path).get("extra")
    except Exception:
        return None
    if not isinstance(ex, list):
        return None
    out = {}
    for it in ex:
        if not isinstance(it, dict):
            continue
        m = re.search(r"(?:x|twitter)\.com/([^/?#\s]+)/status/(\d+)", str(it.get("url") or ""))
        if m and m.group(1).lower() == handle:
            t = snowflake_ts(m.group(2))
            if t:
                out[m.group(2)] = t
    return out


def sheep_direct_tweets(path=None):
    """直抓累積檔裡每一則 {推文 ID: 時間}；檔案讀不到／不是清單回 None。"""
    path = SHEEP_SRC if path is None else path
    try:
        with io.open(path, encoding="utf-8") as fh:
            acc = json.load(fh)
    except Exception:
        return None
    if not isinstance(acc, list):
        return None
    out = {}
    for x in acc:
        t = snowflake_ts(x.get("id")) if isinstance(x, dict) else None
        if t:
            out[str(x.get("id"))] = t
    return out


def sheep_timeline_state(path=None):
    """fetch_sheep() 最近一次問到（200）時，內嵌時間軸「本身」的狀態：
    {"at": 問到的時間, "n": 時間軸給了幾則, "newest": 其中最新一則的時間}（都是 epoch 秒）。
    檔案不在／讀不到／最新一則的 ID 解不出時間 回 None。"""
    path = SHEEP_TL if path is None else path
    try:
        with io.open(path, encoding="utf-8") as fh:
            o = json.load(fh)
        at, n, newest = float(o["at"]), int(o["n"]), snowflake_ts(o["newest_id"])
    except Exception:
        return None
    if not newest or at <= 0:
        return None
    return {"at": at, "n": n, "newest": newest}


def _sheep_tl_line(tl, relay, direct, now, stale_h, gap_h, min_newer):
    """有時間軸本身的紀錄時印的那一行：A＝時間軸最新一則；比它新的＝累積檔裡的（人工補的）∪ PTT 轉貼的（同一則只算一次）。"""
    f = lambda t: time.strftime("%m-%d %H:%M", time.localtime(t))
    a = tl["newest"]
    age_h = (now - a) / 3600.0
    ask_h = (now - tl["at"]) / 3600.0
    head = "內嵌時間軸本身最新一則 %s（%s；上次問到 %s、共 %d 則%s）" % (
        f(a), ("%.1f 小時前" % age_h) if age_h <= 72 else ("%.1f 天前" % (age_h / 24.0)), f(tl["at"]), tl["n"],
        ("，那已是 %.0f 小時前、之後沒再問到" % ask_h) if ask_h > SHEEP_TL_ASK_STALE_H else "")
    src_new = dict((i, t) for i, t in direct.items() if t > a)
    rel_new = dict((i, t) for i, t in relay.items() if t > a)
    both = dict(src_new)
    both.update(rel_new)
    newer = sorted(both.values())
    if not newer:
        return ("Sheep 直抓：✓ %s；累積檔 %d 則、經 PTT 轉貼的 %s 推文 %d 則，都沒有比它新的"
                % (head, len(direct), SHEEP_HANDLE, len(relay)))
    gap = (newer[-1] - a) / 3600.0
    if age_h > stale_h and len(newer) >= min_newer and gap > gap_h:
        return ("⚠ 提醒：Sheep 直抓來源過時：%s，但比它新的 %s 推文有 %d 則（累積檔 %d 則＝不是時間軸抓到的，是人工補的；"
                "經 PTT 轉貼 %d 則；最新 %s）⇒ 內嵌時間軸已凍結 %.1f 天、沒在給新推文（fetch_transfers 照樣 exit 0、「新增 0 則」），"
                "沒人補、PTT 也沒人貼的會漏；外站不給我們修不了，只告知、不進結論（查法：python autopilot/_m4143_sheep_probe.py）"
                % (head, SHEEP_HANDLE, len(newer), len(src_new), len(rel_new), f(newer[-1]), age_h / 24.0))
    return ("Sheep 直抓：%s；比它新的 %s 推文有 %d 則（累積檔 %d／PTT 轉貼 %d，最新 %s，差 %.1f 小時）"
            "——未達提醒門檻（時間軸停 >%dh、比它新的 ≥%d 則、差 >%dh），先觀察"
            % (head, SHEEP_HANDLE, len(newer), len(src_new), len(rel_new), f(newer[-1]), gap, stale_h, min_newer, gap_h))


def sheep_problems(direct_ts, relay, now, stale_h=None, gap_h=None, min_newer=None, timeline=None, direct=None):
    """回 (印出的那一行, 進結論的異常清單)。提醒級：清單永遠是空的（只告知）。
    timeline＝sheep_timeline_state()、direct＝sheep_direct_tweets()（#4145）：有時間軸本身的紀錄就拿它當 A；
    timeline 是 None ⇒ 照舊拿累積檔最新一則當 A（人工補資料也會讓它變新，main() 會在行尾註明）。"""
    stale_h = SHEEP_STALE_H if stale_h is None else stale_h
    gap_h = SHEEP_GAP_H if gap_h is None else gap_h
    min_newer = SHEEP_MIN_NEWER if min_newer is None else min_newer
    if direct_ts is None:
        return "Sheep 直抓：（讀不到 transfers_sheep_src.json，略過）", []
    if relay is None:
        return "Sheep 直抓：（讀不到 transfers.js 的 extra，略過）", []
    if timeline:
        return _sheep_tl_line(timeline, relay, direct or {}, now, stale_h, gap_h, min_newer), []
    f = lambda t: time.strftime("%m-%d %H:%M", time.localtime(t))
    age_h = (now - direct_ts) / 3600.0
    head = "最新一則 %s（%.1f 小時前）" % (f(direct_ts), age_h)
    newer = sorted(t for t in relay.values() if t > direct_ts)
    if not newer:
        return "Sheep 直抓：✓ %s；經 PTT 轉貼的 %s 推文 %d 則，沒有比它新的" % (head, SHEEP_HANDLE, len(relay)), []
    gap = (newer[-1] - direct_ts) / 3600.0
    if age_h > stale_h and len(newer) >= min_newer and gap > gap_h:
        return ("⚠ 提醒：Sheep 直抓來源過時：直抓%s，但經 PTT 轉貼進來的 %s 推文已到 %s、比它新的有 %d 則"
                " ⇒ 內嵌時間軸沒在給新推文（fetch_transfers 照樣 exit 0、「新增 0 則」），PTT 沒人貼的會漏；"
                "外站不給我們修不了，只告知、不進結論（查法：python autopilot/m3540/probe_sheep.py）"
                % (head, SHEEP_HANDLE, f(newer[-1]), len(newer))), []
    return ("Sheep 直抓：%s；經 PTT 轉貼的 %s 推文有 %d 則比它新（最新 %s，差 %.1f 小時）"
            "——未達提醒門檻（直抓停 >%dh、比它新的 ≥%d 則、差 >%dh），先觀察"
            % (head, SHEEP_HANDLE, len(newer), f(newer[-1]), gap, stale_h, min_newer, gap_h)), []


# Cargo 回滿上限（#4160）：fetch_transfers 的 Cargo 那行自 f6b59ad6 起固定印「回滿上限 K 個」，
# K＝回傳列數 ≥ limit 的查詢數（被截斷的嫌疑）。#4158 的截斷（RosterChanges 回滿 5000）是靠臨時腳本翻快取才看到的。
# 只提醒、不進結論：呼叫端有「回滿就拆半重問」的（player_roles、rc_by_teams），拆之前那一把也算 ⇒ K>0 不等於掉資料。
CARGO_LINE_RE = re.compile(r"Cargo 快取：命中 (\d+)、實際查詢 (\d+)(?:、回滿上限 (\d+) 個)?")
CARGO_FULL_RE = re.compile(r"回滿上限的查詢：(.+)")


def cargo_full_problems(text):
    """回 (印出的那一行, 明細行清單, 進結論的異常清單)。提醒級：異常清單永遠是空的。
    日誌裡有好幾行 Cargo 快取（手動補跑過）時取最後一行，明細只取那一行之前、上一個 Cargo 行之後的。"""
    if not text:
        return "Cargo 回滿上限：（讀不到日誌）", [], []
    lines = text.splitlines()
    idx = [i for i, ln in enumerate(lines) if CARGO_LINE_RE.search(ln)]
    if not idx:
        return "Cargo 回滿上限：（這一班日誌沒有 fetch_transfers 的 Cargo 快取那行——那一步沒跑到或輸出沒進日誌）", [], []
    last = idx[-1]
    m = CARGO_LINE_RE.search(lines[last])
    if m.group(3) is None:
        return ("Cargo 回滿上限：（這一班的 fetch_transfers 是 f6b59ad6 之前的版本，那行沒有回滿上限；"
                "命中 %s、實際查詢 %s）" % (m.group(1), m.group(2))), [], []
    k = int(m.group(3))
    lo = idx[-2] + 1 if len(idx) > 1 else 0
    det = [d.group(1).strip() for d in (CARGO_FULL_RE.search(ln) for ln in lines[lo:last]) if d]
    if k == 0:
        return "Cargo 回滿上限：✓ 0 個（命中 %s、實際查詢 %s）" % (m.group(1), m.group(2)), [], []
    return ("⚠ 提醒：Cargo 有 %d 個查詢回滿上限（命中 %s、實際查詢 %s）——可能被截斷；"
            "呼叫端有拆半重問的（player_roles、rc_by_teams）不算掉資料，看明細是哪個查詢；只告知、不進結論"
            % (k, m.group(1), m.group(2))), det, []


def main():
    lg = parse_log()
    lt = {}
    sc = {}
    ll = {}
    dc = data_counts(lt, sc, ll)
    prev = {}
    try:
        prev = json.load(io.open(BASE, encoding="utf-8"))
    except Exception:
        pass
    print("═══ 資料更新健檢 %s ═══" % time.strftime("%Y-%m-%d %H:%M"))
    bad = []
    # 先問「這份日誌是不是這一班寫的」，再談日誌裡的內容（#47）
    fresh_min = FRESH_MIN if "--from-publish" in sys.argv else None
    age = log_age_min((lg or {}).get("start_at"),
                      os.path.getmtime(LOG) if os.path.exists(LOG) else None, time.time())
    print("日誌：%s（%s%s）" % (
        (lg or {}).get("start_at") or "沒有 run_update 時間戳",
        "年齡不明" if age is None else "%.1f 小時前" % (age / 60.0),
        "" if fresh_min else "，手動跑不判新鮮度"))
    bad += run_problems(lg, age, fresh_min)
    # 排程班次點名（#48）：手動跑不判「年齡」，但一定要判「上一個 10:00／22:00 有沒有留下日誌」，
    # 否則 publish.bat 整個沒被叫起來時，沒有任何檢查會出聲（--from-publish 的新鮮度也跟著沒跑）。
    sp, snote = shift_problems((lg or {}).get("start_at"), time.time())
    print(snote)
    if fresh_min is None:                # publish 模式已有 FRESH_MIN 那條，不重複報同一件事
        bad += sp
    if lg:
        print("run_update：%s" % ("、".join("%s（並行 %s）" % x for x in lg["runs"]) or "（日誌裡沒有 run_update）"))
        if lg["fallback_whole"]:
            bad.append("整條退回循序 %d 次" % lg["fallback_whole"])
        if lg["stage_fallback"]:
            bad.append("階段並行炸掉：" + "、".join(lg["stage_fallback"]))
        if lg["tracebacks"]:
            bad.append("日誌裡 %d 個 Traceback" % lg["tracebacks"])
        st = lg["steps"]
        if st:
            tot = sum(s for _, s, _ in st)
            print("步驟 %d 個、相加 %.1f 分鐘；最久的 8 步：" % (len(st), tot / 60))
            for n, s, c in sorted(st, key=lambda x: -x[1])[:8]:
                print("   %-28s %7.1fs%s" % (n, s, "" if c == 0 else "  ⚠ exit %d" % c))
            nz = [(n, c) for n, _, c in st if c != 0]
            if nz:
                bad.append("非零離開碼：" + "、".join("%s(%d)" % x for x in nz))
        # 步驟清單（#101）：上面那行只印「幾個」，不跟基準比就看不出某一步從此不再跑
        _stl, _stb = step_problems(prev.get("steps") or [], step_names(lg))
        print(_stl)
        bad += _stb
        # 失敗優先：日誌萬一同時有兩種字樣（例如手動補跑過），印 ✓ 會跟下面的結論自相矛盾
        # lint 錯誤級：讀不到摘要行不等於 0（#4135，見 lint_verdict）
        _lint_shown, _lint_bad = lint_verdict(lg)
        # 守門：兩種字樣都沒有不等於沒事（#4136，見 gate_verdict）
        _gate_shown, _gate_bad = gate_verdict(lg, age, fresh_min is not None)
        print("那一班的日誌快照（不是現況）：守門：%s／push：%s／lint 錯誤級：%s" % (
            _gate_shown,
            "✗ 失敗" if lg.get("push_fail") else ("✓" if lg["pushed"] else "？"), _lint_shown))
        bad += _gate_bad
        bad += _lint_bad
        if lg.get("preflight_restored"):
            # #4046：守門把「index.html 會載入、卻被刪掉」的檔從 HEAD 還原了——線上沒壞，但這班那個檔沒更新、
            # 而且一定有東西在刪它（12-01 是 Defender 誤判隔離 img_b64.js）
            bad.append("守門從 HEAD 還原了被刪掉的載入檔：%s（那個檔這班沒更新；查 Get-MpThreatDetection／是哪一步刪的）"
                       % "、".join(lg["preflight_restored"]))
        if lg["preflight_fail"]:
            bad.append("preflight 失敗、沒有 push")
        elif lg["preflight_ok"] and (lg.get("push_fail") or not lg["pushed"]):
            # #208：publish.bat 讓 git 不等人之後，認證壞掉／連線停滯會「快速失敗」而不是卡死——
            # 但那只是把「卡死」換成「靜靜沒推」，除非健檢把它列成異常。守門通過卻沒有 push 成功的
            # 那一班，線上還是上一班的資料。
            bad.append("守門通過卻沒有 push 成功（git push 失敗／被切斷／沒跑到 ⇒ 線上還是上一班的資料）")
    else:
        print("（找不到 update_log.txt）")
    # 可疑同名走現況重算（#49；--no-live 可跳過，例如管線正在跑、不想再讀一次 26MB 年度資料）
    # 這一行原本只有 print：數字 >0／算不出來／賽事碼沒登記都不進結論（#4137，見 dup_verdict）
    if "--no-live" in sys.argv:
        print("可疑同名：%s（那一班日誌的舊數字；--no-live 跳過重算）"
              % ("？" if (lg or {}).get("dup") is None else lg["dup"]))
        _dbad = dup_verdict((lg or {}).get("dup"), None, "", (lg or {}).get("dup_unknown") or "", True, lg)
    else:
        _lr = tuple(live_dup()) + ("",)          # 第三個值＝賽事碼沒登記（舊寫法／測試的假出口只回兩個）
        _live, _err, _unk = _lr[0], _lr[1], _lr[2]
        print(dup_line((lg or {}).get("dup"), _live, _err))
        # 現況算得出來就只信現況的那一行（登記好了就該消）；算不出來才退回日誌快照
        _dbad = dup_verdict((lg or {}).get("dup"), _live, _err,
                            _unk if _live is not None else ((lg or {}).get("dup_unknown") or ""), False, lg)
    for _m in _dbad:
        if "賽事碼未登記" in _m:
            print("   └ ⚠ " + _m)
    bad += _dbad
    pc = prev.get("counts", {})
    accept = "--accept" in sys.argv
    print("資料量（基準＝已知良好的高水位，%s）：" % (prev.get("at") or "尚無基準"))
    for k, v, pv, st in diff_counts(pc, dc):
        flag = {"ok": ("  （基準 %s）" % pv) if pv is not None else "",
                "new": "  （新項目）",
                "unreadable": "  ⚠ 讀不到",
                "soft_down": "  比基準少（%s → %s）" % (pv, v),
                "shrink": "  ⚠ 縮水（基準 %s → 現在 %s）" % (pv, v),
                "missing": "  ⚠ 不見了（基準 %s）" % pv}[st]
        if st == "unreadable":
            bad.append("%s 讀不到" % k)
        elif st == "shrink":
            bad.append("%s 縮水 %d → %d" % (k, pv, v))
        elif st == "missing":
            bad.append("%s 不見了（基準 %d，檔案被刪或路徑改了）" % (k, pv))
        print("   %-22s %s%s" % (k, "－" if v is None else v, flag))
        if st == "soft_down":
            # 軟性項變少只印這一次（基準當場跟著變小）⇒ 理由要在這一次就附上（#197；只告知、不進結論）
            for _ln in soft_explain_note(k, v, ((lg or {}).get("soft") or {}).get(k)):
                print("      " + _ln)
    # 資料檔體積（#100）：上面 18 個指標之外，根目錄那 50 幾個資料檔一個都沒被量過
    fs = file_sizes()
    # 滾動視窗檔（#186）跟近 7 天的高水位比；放寬了就要印出來（#178：沒聲音的放過＝假綠）
    _snow = time.time()
    szb, szroll = rolling_bases(prev.get("sizes") or {}, prev.get("size_hist") or {}, _snow)
    sline, sbad = size_problems(szb, fs)
    print("   " + sline)
    for _k, (_b, _hw) in sorted(szroll.items()):
        print("   └ %s 是滾動視窗（內容只有最近幾天、體積跟著淡旺季走）⇒ 跟近 %d 天的高水位 %d bytes 比、現在 %s；"
              "全期高水位 %s 只留作紀錄" % (_k, ROLLING_DAYS, _b, fs.get(_k), _hw))
    bad += sbad
    # 最新一場比賽（#98）：列數擋「變少」，這行擋「不再變多」
    lline, lbad = latest_problems(prev.get("latest") or {}, lt, time.time())
    print("   " + lline)
    bad += lbad
    # 逐選手數據覆蓋（#176）：列數／日期量的都是「有幾列」，欄位被靜靜洗空量不到（#174 早年 K/D/A 洗掉 46 天）
    kline, kbad = stats_problems(prev.get("stats") or {}, sc, dc)
    print("   " + kline)
    bad += kbad
    # 世界賽截止點切錯（#181）：一級聯賽的局被 split_spill 搬去隔年，列數／日期只會看起來像「落後」（#180）
    xline, xbad = spill_problems(spill_tables(), ll)
    print("   " + xline)
    bad += xbad
    # 積分逐場新鮮度（#143）：上面 soloq 那三個指標全是**數量**，抓壞了一個都不會動（#142）
    if "--no-soloqfresh" in sys.argv:
        print("   積分逐場新鮮度：（--no-soloqfresh 跳過）")
    else:
        _sqst, _sqline, _sqbad = soloq_fresh()
        print("   " + _sqline)
        bad += _sqbad
    # OBGG 帳號連續失敗（#2179）：外站掛掉時 fetch_obgg_accounts exit 0、帳號檔沿用舊版，上面一個指標都不動
    _cur_txt = None
    try:
        _cur_txt = io.open(LOG, encoding="utf-8", errors="replace").read()
    except Exception:
        pass
    oline, obad = obgg_problems(obgg_shift_states(_cur_txt, (lg or {}).get("start_at")))
    print("   " + oline)
    bad += obad
    # dpm 逐場連續熔斷（#2438）：exit 0、列數不動，SQF_STALE_H 又要第三班才叫
    dline, dbad = dpm_fuse_problems(obgg_shift_states(_cur_txt, (lg or {}).get("start_at"), state_of=dpm_fuse_state), _cur_txt)
    print("   " + dline)
    bad += dbad
    # Sheep 直抓來源過時（#3541）：端點回 200 但內容是舊精選時「新增 0 則」、exit 0，上面一個指標都不動
    _shtl = sheep_timeline_state()
    _shl, _shb = sheep_problems(sheep_direct_latest(), sheep_relay_tweets(), time.time(),
                                timeline=_shtl, direct=sheep_direct_tweets())
    print("   " + _shl + ("" if _shtl else "｜（還沒有時間軸本身的紀錄 csv_cache/sheep_timeline.json：這一行看的是累積檔，"
                                          "人工補資料也會讓它變新；fetch_transfers 下一次問到 200 就會有）"))
    bad += _shb
    # Cargo 回滿上限（#4160）：轉會表靠 Cargo 查詢，回滿 limit 就可能被截斷，exit 0、列數不一定動
    _cfl, _cfd, _cfb = cargo_full_problems(_cur_txt)
    print("   " + _cfl)
    for _d in _cfd:
        print("      └ " + _d)
    bad += _cfb
    # 遊戲版本（#99）：比賽資料以外，patch notes／DDragon 也會靜靜地停在舊版
    gv = game_versions()
    vline, vbad, vsince = version_problems(prev.get("versions") or {}, gv,
                                           prev.get("version_mismatch_since"), time.time())
    print("   " + vline)
    bad += vbad
    # 逐聯賽落後（#140）：上面全是全站指標，單一聯賽整段沒收會被別的聯賽蓋過去。
    # 這是整份健檢唯一會連外的一項（~3 秒）；wiki 掛掉只降級成「略過」，不影響其餘結論。
    if "--no-lag" in sys.argv:
        print("   逐聯賽落後：（--no-lag 跳過）")
        print("   同一天少局：（--no-lag 跳過）")
        print("   國際賽：（--no-lag 跳過）")
    else:
        _lnow = datetime.datetime.utcnow()
        _lpaths = lag_data_paths(_lnow)
        _dpaths = lag_data_paths(_lnow, window_d=DAYCOUNT_WINDOW_D)
        # 兩項視窗不同（14／30 天，#169），請求一律用較早的那個 since 拉；兩項各自在本機濾自己的視窗
        # （lag_problems 與 wiki_game_counts 都有濾 since，#139 ①）。
        _wsince = (_lnow - datetime.timedelta(days=max(LAG_WINDOW_D, DAYCOUNT_WINDOW_D))).strftime("%Y-%m-%d")
        _wiki_memo = {}

        def _wiki_once(since):
            # 逐聯賽落後與同一天少局（#168）共用同一個請求；失敗也記住，不重打第二次。
            # 裡面叫的是模組層 wiki_rows（呼叫時才查名字）⇒ 測試接管 uh.wiki_rows 照樣接得到。
            since = min(since, _wsince)
            if "rows" not in _wiki_memo:
                try:
                    _wiki_memo["rows"] = (True, wiki_rows(since))
                except Exception as e:
                    _wiki_memo["rows"] = (False, e)
            _ok, _v = _wiki_memo["rows"]
            if not _ok:
                raise _v
            return _v

        _lst, _lmsgs = lag_problems(_lnow, _lpaths, fetch=_wiki_once)
        print("   逐聯賽落後（近 %d 天／寬限 %dh／門檻 %d 個比賽日）：%s" % (
            LAG_WINDOW_D, LAG_GRACE_H, LAG_THRESHOLD,
            {"skip": "略過（原因見下一行）", "ok": "✓ 六個一級聯賽都跟上", "bad": "⚠ 有落後"}[_lst]))
        for _m in _lmsgs:
            print("   " + _m)
        if _lst == "bad":
            bad += [_m[3:] for _m in _lmsgs if _m.startswith("異常：")]
        # 同一天少局（#168）：上面只比「有哪些比賽日」，某一天少幾局看不到
        _dst, _dmsgs = daycount_problems(_lnow, _dpaths, fetch=_wiki_once)
        print("   同一天少局（近 %d 天／開賽滿 %dh／wiki 比我們多才算）：%s" % (
            DAYCOUNT_WINDOW_D, DAYCOUNT_GRACE_H,
            {"skip": "略過（原因見下一行）", "ok": "✓ 逐日局數都對得上", "bad": "⚠ 有少局"}[_dst]))
        for _m in _dmsgs:
            print("   " + _m)
        if _dst == "bad":
            bad += [_m[3:] for _m in _dmsgs if _m.startswith("異常：")]
        # 國際賽（#2445）：同兩條判定、同一個請求，只是聯賽白名單換成 INTL_LEAGUES
        _ist, _imsgs = lag_problems(_lnow, _lpaths, fetch=_wiki_once, tier1=INTL_LEAGUES)
        _ict, _icmsgs = daycount_problems(_lnow, _dpaths, fetch=_wiki_once, tier1=INTL_LEAGUES)
        _ibad = [_m[3:] for _m in _imsgs + _icmsgs if _m.startswith("異常：")]
        print("   國際賽（%s；落後＋同一天少局，視窗與門檻同上）：%s" % (
            "／".join(INTL_LEAGUES),
            "⚠ 有落後或少局" if _ibad else
            ("略過（原因見下一行）" if "skip" in (_ist, _ict) else "✓ 比賽日與局數都對得上")))
        for _m in _imsgs + _icmsgs:
            print("   " + _m)
        bad += ["國際賽 " + _m for _m in _ibad]
    print("")
    print("結論：" + ("✓ 沒有異常" if not bad else "⚠ " + "；".join(bad)))
    if any(("縮水" in b or "不見了" in b or "有值格數倒退" in b) for b in bad):
        print("（縮水／不見了／有值格數倒退的項目**不會**寫回基準，會一直報到你確認為止；"
              "確認資料真的變少就跑 python scripts\\update_health.py --accept）")
    if "--no-save" not in sys.argv:
        os.makedirs(os.path.dirname(BASE), exist_ok=True)
        json.dump({"at": time.strftime("%Y-%m-%d %H:%M"),
                   "counts": merge_baseline(pc, dc, accept),
                   "latest": merge_latest(prev.get("latest") or {}, lt, accept),
                   "stats": merge_stat_cells(prev.get("stats") or {}, sc, accept),
                   "last_stats": sc,
                   "sizes": merge_sizes(prev.get("sizes") or {}, fs, accept),
                   "size_hist": merge_size_hist(prev.get("size_hist") or {}, fs, szb, _snow, accept),
                   "steps": merge_steps(prev.get("steps") or [], step_names(lg), accept),
                   "last_steps": step_names(lg),
                   "last_sizes": fs,
                   "last": dc,
                   "last_latest": lt,
                   "versions": merge_versions(prev.get("versions") or {}, gv, accept),
                   "version_mismatch_since": vsince,
                   "last_versions": gv,
                   "log": {k: v for k, v in (lg or {}).items() if k != "steps"},
                   "bad": bad}, io.open(BASE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("（基準已存 autopilot/UPDATE_BASELINE.json%s）" % ("，--accept：縮水已認可" if accept else ""))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
