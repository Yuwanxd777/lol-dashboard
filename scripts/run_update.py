# -*- coding: utf-8 -*-
"""每日更新的執行器：**互不相干的步驟並行跑**，並逐步計時（2026-09-05）。

為什麼要它（使用者 2026-09-05：「需要加速每日 10 點跟 22 點的爬蟲」）：
`update.bat` 是嚴格循序跑 38 步，但那些步驟打的是**不同來源**（OE／wiki／DDragon／
CDragon／dpm／Riot），彼此不相依，而且幾乎全是**網路等待**——循序跑等於把等待時間相加。
並行不吃 CPU（都在等 socket），純賺牆鐘時間。

**設計上刻意保守**：只有「明確互不相干」的那一批並行，其餘維持原順序。
依賴關係逐條抄自 `update.bat` 的註解（fill 要在 data 前、career 要在 data 後、
clean_patch_text 要在兩支 patches 後、soloq 那串嚴格循序…）。看不出來的一律排循序。

另外一個附加價值：**以前完全不知道時間花在哪**（日誌沒有逐步計時）。
跑完會印一張「哪一步最久」的表，之後要再優化就有依據。

用法：
    python scripts/run_update.py                 # 照計畫跑（預設並行 4）
    python scripts/run_update.py --jobs 1        # 完全循序（跟舊 update.bat 一樣）
    python scripts/run_update.py --dry-run       # 只印計畫，不執行
    python scripts/run_update.py --only fetch_items,fetch_flags   # 只跑指定幾步（驗收用）
"""
import argparse
import io
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

# line_buffering：stdout 被 update.bat 導進 update_console.txt（區塊緩衝）⇒ 班次跑到一半時
# 那個檔幾乎是空的，從外面完全看不出「現在跑到哪一階段」（2026-09-07 #56 在 22:2x 撞到）。
# 逐行 flush 之後，管線進行中就能 tail 得到進度。
if (getattr(sys.stdout, "encoding", "") or "").lower().replace("-", "") != "utf8":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace",
                                  line_buffering=True)
else:
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except (AttributeError, ValueError):
        pass
# ── 每個子程序一律 UTF-8 模式（2026-12-02 精進迴圈 #4130）──
# 2026-12-02 15:18 重開機之前，這台機器的系統 ANSI 字碼頁是 65001，所以 python 不必交代就全程 UTF-8；
# 重開機後變回 950 ⇒ 22:00 那班有 7 步（沒有自己 reconfigure stdout、print 裡又有 ✅／✓／⏱ 的）
# 一印就 UnicodeEncodeError、exit 1：牌位（fetch_soloq）與逐場（fetch_soloq_update／_year）整班沒更新，
# 守門卻照過、照樣 push。PYTHONUTF8=1 等於把舊行為寫死：stdio **和** open() 的預設編碼都是 UTF-8
# （只設 PYTHONIOENCODING 管不到 open()——沒寫 encoding= 的讀寫會悄悄變 cp950，那種不會崩、只會寫壞）。
# 放在這裡而不只放 update.bat：手動 `run_update.py --only …` 補跑時也要一樣，不能看是誰起的。
# 子程序繼承 os.environ，所以下面的 Popen 不必另外帶 env。
os.environ["PYTHONUTF8"] = "1"
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PY = sys.executable

# ── 逐步逾時（2026-09-22 精進迴圈 #202）──
# 以前 run_one 是不帶 timeout 的 subprocess.run：任何一步卡死（Playwright 頁面掛住、socket 沒設逾時…）
# ⇒ 整班卡死 ⇒ publish.bat 走不到守門／push／健檢（連 HEALTH_ALERT.txt 都不會留），而排程工作是
# MultipleInstances=IgnoreNew＋ExecutionTimeLimit=PT72H ⇒ **後面最多 6 班整個被跳過**，沒有任何人出聲。
# 門檻先量才定：shift_logs 11 班裡單步最久 1682.8s（09-09 22:00 fetch_promo 限流退避，#95 已封頂），
# 其次 272.0s（fetch_soloq_auto）⇒ 取 1800s：歷來每一步都跑得完，而一班就算連掛好幾步也遠短於 12 小時的班距。
STEP_TMO_S = 1800   # 單一步驟最多跑幾秒（--step-timeout 可調；0＝不設上限＝舊行為）
TMO_RC = 124        # 逾時被收掉的步驟記這個離開碼（沿用 GNU timeout 的慣例）⇒ 健檢的「非零離開碼」會指名
KILL_WAIT_S = 20    # 收掉之後最多再等幾秒把已經印出來的輸出讀回來


def kill_tree(p):
    """把步驟連同它起的孫程序一起收掉。

    只 p.kill() 不夠：Playwright 的 node／chromium 是孫程序，會繼承 stdout／stderr 管線，
    它們還活著的話 communicate() 永遠等不到 EOF（Windows 上 subprocess.run(timeout=…) 就是卡在這）。
    taskkill /T 靠父子 PID 走訪，所以要在父程序還活著時先下，p.kill() 只是保險。"""
    if os.name == "nt":
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True,
                           stdin=subprocess.DEVNULL, timeout=30)
        except Exception:
            pass
    try:
        p.kill()
    except Exception:
        pass


def S(name, *args):
    """一個步驟：腳本名（不含 .py）＋參數。"""
    return (name, [PY, os.path.join(HERE, name + ".py")] + list(args))


def SB(name, *args):
    """scripts/bplive/ 底下的步驟（本機工具，可能不存在 ⇒ 自動跳過）。"""
    p = os.path.join(HERE, "bplive", name + ".py")
    return (name, [PY, p] + list(args)) if os.path.exists(p) else None


# ── 階段計畫：階段之間循序、階段之內並行 ────────────────────────────────
# 每一階段的註解寫的是「為什麼這幾步可以同時跑」與「為什麼要等上一階段」。
PLAN = [
    # 補件資料要先寫好，fetch_data 寫 data_{year}.js 時會把它併進去（update.bat 原註解）
    # 2026-09-09 #96：fetch_promo 從 ① 搬到 ①b，**循序排在 fetch_fill 之後**（不再跟它並行）。
    #   兩支都打 lol.fandom.com 的 Cargo，共用同一個匿名 IP 額度。9/9 22:00 那班 fetch_fill 抓了
    #   LPL_2026_S3 167 局/1002 列（51s、大量 Cargo 查詢），fetch_promo 剛好滿 30 天觸發全量重抓，
    #   **從第一個查詢就吃到 ratelimited**，燒掉 1682.8s（#95 已把退避封頂到 90s，但那只是止血）。
    #   探針證據（#95）：22:30 用 limit=5 探針 0.36s 正常回 5 列；跑完 --force 之後 limit=5 與
    #   limit=500 兩個都 ratelimited ⇒ 是**全域匿名額度的懲罰視窗**，不是某個查詢太貴。
    #   代價幾乎為零：30 天裡有 29 天 fetch_promo 只花 0.1s 就被「30 天門檻／失敗戳記」擋掉，
    #   真的要抓的那一天才會多花 ①b 這一段，而那一天拿到的是乾淨的額度。
    # 2026-09-14 #113：上面「乾淨的額度」不成立——api.php?action=cargoquery 對匿名存取連 limit=1 都擋，
    #   跟 fetch_fill 用不用無關（50 分鐘沒人碰也一樣）。fetch_promo 已改走 Special:CargoExport（跟 fetch_side_sel／
    #   fetch_wiki_stats 同一條通道，--force 實跑 44.6s 成功）。留在 ①b 循序的理由只剩「別跟 ③ 的 CargoExport 併發」。
    ("① 補件", [S("fetch_fill")]),
    # ①b 升降級賽：跟 ① 打同一個 Leaguepedia 匿名額度 ⇒ 不並行，等 fetch_fill 收工再跑
    ("①b 補件：升降級賽", [S("fetch_promo")]),
    # 主資料：後面一堆東西都讀它，自己一階段
    ("② 主資料", [S("fetch_data")]),
    # 這一批全部打不同來源、彼此不讀對方的產物 ⇒ 可以一起跑
    # 2026-09-09 #72：**最長的兩步排最前面**。執行器是 ThreadPoolExecutor.map，照清單順序派工（4 個工人），
    #   原本 fetch_obgg_accounts（22:00 那班 64.4s）排第 20 個、fetch_side_sel（55.0s）第 19 個，
    #   要等前面 16 個小步驟騰出工人才起跑 ⇒ ③ 78.7s（＝64.4 ＋ 等了 14s）。長桿先起跑，
    #   剩下 18 步（合計 63s）由另外 2 個工人分掉、遠在 64s 內做完 ⇒ ③ 預估 ≈ 64~66s。
    #   其餘步驟保持原本相對順序（fetch_champ_icons 會讀 fetch_rune_icons 寫的 rune_icons.js，別對調）。
    ("③ 各來源抓取（互不相干）", [
        S("fetch_obgg_accounts"),    # soloq 那串的第一步，先跑完才能進 ⑤；③ 的長桿，先起跑
        S("fetch_side_sel"),         # ③ 第二長，先起跑
        S("build_career"),           # 讀 data/data_*.js（上一階段已寫完）
        S("fetch_patches"), S("fetch_patches_en"),
        S("fetch_skills"), S("fetch_items"),
        S("fetch_jungle"), S("fetch_release"), S("fetch_assets"),
        S("fetch_wiki_objectives"), S("fetch_obj_stats"),
        S("fetch_masteries"), S("fetch_old_runes"), S("fetch_rune_icons"),
        S("fetch_champ_icons"), S("fetch_team_logos"), S("fetch_flags"),
        S("fetch_worlds_tier1"),
        # fetch_events_extra 2026-09-15 #124 搬去 ⑤c，見那裡的註解
    ]),
    # 這三步各自依賴上面某一步的產物
    ("④ 後處理", [
        S("build_wiki_patches_en"),  # wiki 英文原文（英文模式的歷年改動）：只讀 csv_cache/wiki*，不連外
        S("clean_patch_text"),       # 要 patches + patches_en 都寫完
        S("fetch_item_nostore"),     # 要 items
        S("fetch_skills_en"),        # 英文技能數值：跟 fetch_skills 打同一個 CDragon，排到這一階段錯開（2026-11-11）
        S("fit_team_logos"),         # 要 fetch_team_logos：裁透明邊＋補正方形（純本機，已正規化的跳過）
        S("build_league_struct"),    # 讀 Leaguepedia 快取
    ]),
    # ── soloq 這一串**嚴格循序**，而且順序在 2026-09-05 依使用者的判斷倒過來了 ──
    # 舊順序：帳號 → 逐場（貴）→ 補新人 → 牌位（便宜）
    # 新順序：帳號 → **牌位（便宜，全掃）** → 逐場（貴，只抓勝敗有變的）→ 補新人
    # 理由（實測）：逐場每位 ~1.4 秒（Playwright 開真 Chrome 過 Cloudflare），431 位＝10 分鐘，
    # **而且沒人打過也要花滿 10 分鐘**；牌位是普通 HTTP、回應本來就帶 wins/losses
    # ⇒ 讓便宜的先跑、用「勝敗場數有沒有變」這個權威訊號決定貴的要抓誰。
    # 2027-01-02：dpm 從 2026-12-26 22:00 起明確封鎖（Cloudflare「you have been blocked」）⇒ 不再問、也不繞過。
    #   拿掉三步：fetch_dpm_soloq_accounts --apply（⑤ 帳號）、resolve_obgg_dpmpuuid（⑤b）、fetch_soloq_year --missing（⑤e）；
    #   ⑤d 從 fetch_soloq_update 換成 fetch_soloq_riot（Riot 官方 match-v5）。帳號來源剩 OBGG（③）＋人工＋TTP。哪天 dpm 開放了照這段加回來。
    # ⑤a 人工釘住的帳號：**一定要排在帳號那兩步之後**（③ 的 fetch_obgg_accounts 與 ⑤ 的
    #    fetch_dpm_soloq_accounts 都會整份重寫 soloq_accounts.json，先加會被洗掉），
    #    而且要排在 ⑤b 之前——這樣新號當班就能補到 dpmPuuid、⑤c 的牌位也抓得到。
    #    選手換號之後 dpm／OBGG 常常好幾週不更新，這是使用者自己補的那條路（#補查 2026-09-21）。
    ("⑤a 人工帳號（循序）", [S("apply_manual_accounts")]),
    # ⑤a2 TTP（trackingthepros.com 選手頁）補帳號：只查稽核有問題的選手、頁面快取 3 天；同 ⑤a 只加不刪（使用者 2026-10-18）
    ("⑤a2 TTP 帳號（循序）", [S("fetch_ttp_accounts")]),
    # 2026-09-09 #72：label_pending（BP 待標樣本入佇列，22:00 那班 26.0s、⑥ 的長桿）搬來跟牌位並行。
    #   它讀 data/data_YYYY.js（② 寫完）＋ team_abbr_wiki.js（④ build_league_struct 與 ⑤ fetch_dpm_soloq_accounts
    #   會改寫 ⇒ 不能再往前放）、只寫 scripts/bplive/variants/_autoq/；fetch_soloq_auto 讀寫 soloq.js／
    #   soloq_accounts.json，兩邊檔案零重疊。牌位那步幾乎全在等 Riot 額度、CPU 是空的 ⇒ 26s 整段被吸掉。
    #   順便解掉原本 ⑥ 裡「label_pending 讀 data_*.js 的同時 trim_data_cols --apply 在改寫它」的併行讀寫。
    # 2026-09-15 #124：fetch_events_extra 從 ③ 搬來這裡。它排 ③ 最後一個派工（#72 只把兩根長桿提前），
    #   而 #121 之後它每班固定抓今年 5 個賽事 ≈ 23s ⇒ 要等前面 19 步騰出工人、17.8s 才起跑 ⇒ ③ 41.0s
    #   （22:00 那班；派工模擬 40.9s 對得上）。拿掉之後 ③ 模擬 25.4s（長桿回到 fetch_obgg_accounts）；
    #   歷史賽事到期那班（09-15 10:00 它 62.9s）③ 84.5s → 24.2s。放 ⑤c 不放 ③ 前排的理由：
    #   ③ 前排會跟 fetch_side_sel 的 Cargo 與 fetch_worlds_tier1 同時打 lol.fandom.com（現行派工剛好錯開，#96 的規矩是別併發），
    #   ⑤c 這兩步只打 Riot API／本機 CPU ⇒ 零 fandom 重疊，而且 162s 的牌位把它整段吸掉（⑤c 牆鐘不變）。
    #   相依：只讀 data/data_*.js（② 寫完；label_pending 也是只讀）＋自己的 events_extra.js／meta；
    #   管線裡沒有步驟讀 events_extra.js，只有 ⑥ build_font_subset 掃根目錄 *.js ⇒ 仍在它之前。
    # 2026-11-14 #3145：label_pending 改成**背景階段**——在 ⑤c 同時起跑，但不擋 ⑤c 收尾，一路跑到 ⑥ 開始前才收。
    #   實測它是 ⑤c 的長桿（11-14 兩班 151.5／148.9s，牌位 63.5／68.3s）⇒ ⑤c 每班白等 ~80s。
    #   ⑤d～⑤h2 都不讀它的產物（只寫 scripts/bplive/variants/_autoq/），也沒有一步寫它讀的
    #   data/data_*.js／team_abbr_wiki.js（那兩個檔的寫入者是 ②／④／⑤，都在它之前；⑥ trim_data_cols 會改年度檔 ⇒ ⑥ 前收）。
    #   10:00 那班 ⑤d～⑤h2 合計 ~93s ≥ 剩下的 ~81s ⇒ 整段被吸掉；--jobs 1 時照舊就地循序跑。
    ("⑤c 牌位（便宜，全掃）＋賽事名單（互不相干）",
     [S("fetch_soloq_auto"), S("fetch_events_extra")]),
    ("⑤c2 背景：BP 待標樣本（跟 ⑤c～⑤h2 並行，⑥ 前收）",
     [SB("label_pending", "--apply")], {"bg": True, "until": "⑥ 收尾（互不相干）"}),
    # 2026-11-21 #3518：fetch_transfers 從 ⑤h2 後面搬來這裡當**背景階段**——跟 ⑤d～⑤h 並行，⑤h2 開始前收。
    #   11-21 10:00 班它循序跑 170.0s（幾乎全在等 Cargo 節流與 X／PTT），而 ⑤d 678.1s 裡有 360s 是在等 dpm 限流
    #   （兩邊都是在等網路、CPU 是空的）⇒ 整段被 ⑤d 吸掉，牆鐘少約 170s。
    #   相依：只讀 data/data_YYYY.js（② 寫完；下一個寫入者是 ⑥ trim_data_cols）與自己的 transfers_*.json／
    #   csv_cache/transfers_intl.json；寫 transfers.js（讀它的只有 ⑤h4 補隊徽、⑥c 匯出，都在收的位置之後）。
    #   ⑤d～⑤h 讀寫的是 soloq*／逐場檔，零重疊。
    #   **為什麼從 ⑤d 才起跑、⑤h2 前就收**：它跟 fetch_events_extra（⑤c）、build_predict_live（⑤h2）共用同一套
    #   Cargo cookie／節流、都打 lol.fandom.com（#96 的規矩是別併發）；⑤d～⑤h 沒有一步打 fandom。
    #   --jobs 1 時照舊就地循序跑；要退回舊行為＝把這一項搬回 ⑤h2 後面並拿掉選項。沙盒 scripts/run_update_bg_test.py。
    ("⑤h3 背景：轉會消息（跟 ⑤d～⑤h 並行，⑤h2 前收）",
     [S("fetch_transfers")], {"bg": True, "until": "⑤h2 預測本屆補兵／MVP"}),
    # --batch（2026-09-08 #68）：逐帳號改一次問一批（Promise.all），10:00 那班逐人 267s 預估 → 60~70s；
    # 沒命中的帳號自動退回逐一問，拿掉旗標＝回到舊行為。沙盒 scripts/fetch_soloq_update_batch_test.py。
    # 批次大小由 fetch_soloq_update.BATCH_NEW 決定（#68 8 → #71 24 → #83 48，實測 10:00 那班批次 29s 預估 → 13~16s）；要臨時改用 --batch-size N。
    # --rl-waits（2026-11-02 #2437）：整批 429 分鐘級等待後再問，不要 14 秒就熔斷整班；拿掉旗標＝回到舊行為。
    # #2462 加第五段 300（最多共 15 分鐘，低於逐步逾時 1800s）：11-02 22:00 第一次實測，第三次重問（約 22:10）仍 429、
    # 第四次（約 22:14）才過，舊預算在最後一次才過、沒有餘裕；再長就白等到熔斷，也只多花這 5 分鐘。
    ("⑤d 逐場（貴，只抓有動的）", [S("fetch_soloq_riot", "--no-rebuild", "--max-min", "25")]),
    # 2026-09-07：帳號歸屬複查把帳號從 A 剔除後，A 的舊逐場檔沒人回收（索引是掃檔重建、檔自己帶 key）
    # ⇒ 積分頁上 A 顯示的是別人的比賽（實測 6 檔 777 場，4 位是整頁別人的）。
    # 排在這裡：⑤ 的帳號檔已定案、⑤d/⑤e 也寫完了，而 ⑤f/⑤g 都是掃逐場檔重建 ⇒ 清完才會生效。
    ("⑤e2 逐場對帳（刪掉別人的比賽）", [S("clean_soloq_matches", "--apply")]),
    # 2026-09-06：索引與出裝聚合（掃 30 萬場）原本 ⑤d 與 ⑤e 的尾端各跑一次＝每次管線兩遍；
    # 而 ⑤e 沒有新選手時會提早 return、連一次都不跑。改成獨立階段：**永遠恰好一次**。
    ("⑤f 積分索引（一次）", [S("build_soloq_index")]),
    ("⑤g 出裝聚合（一次）", [S("build_soloq_builds")]),
    # 2026-10-11：「預測」分頁的積分版本趨勢（世界賽版本沒有職業比賽 ⇒ 看選手積分的使用率變化），讀 ⑤e2 清完的逐場
    ("⑤h 預測用積分版本趨勢", [S("build_predict_sq")]),
    # 2026-10-17：預測分頁「本屆」欄的補兵（Q13）與各場 MVP 路線（Q14）——主資料沒收這兩樣，從 Leaguepedia Cargo 拿（兩個請求）
    ("⑤h2 預測本屆補兵／MVP", [S("build_predict_live")]),
    # 2026-11-18：「轉會」分頁（Leaguepedia News 的 Cargo 一個請求＋@Sheep_Esports 內嵌時間軸一個請求，失敗都沿用舊資料）
    #   2026-11-21 #3518：這一步搬到 ⑤d 前面當背景階段（見上），在 ⑤h2 開始前收。
    # 2026-11-19：轉會分頁出現的新隊（含沒有縮寫的二三級隊）缺隊徽 ⇒ 從 Leaguepedia 補（使用者「缺的隊徽都幫我抓近來」）。
    #   讀 ⑤h3 的 transfers.js；寫 img/teams／csv_cache 的 alias／own／miss，結尾自己跑 fit_team_logos＋build_img_manifest
    #   （⑥ 還會再跑一次 manifest，冪等）。查不到的 30 天內不重查 ⇒ 平常只多一次無頭開頁算縮寫。
    ("⑤h4 補隊徽（Leaguepedia）", [S("fetch_team_logos_wiki")]),
    # 收尾：彼此不相干，但都要等前面資料齊（build_font_subset 掃根目錄全部 *.js ⇒ 要等 ⑤g 的四個輸出檔寫完；
    # build_patch_dates 讀 ⑤g 快取的 patch_dates.json）。label_pending 2026-09-09 #72 搬去 ⑤c 並行，見上。
    ("⑥ 收尾（互不相干）", [
        S("build_patch_dates"),
        S("build_img_manifest"),       # 隊徽／國旗清單（fetch_team_logos／fetch_flags 之後）
        S("build_lp_hist"),            # 每天 10:00 API 牌位快照 → 近期戰況「牌位(+N)」準確增減（讀工作區 soloq.js＋git 歷史；使用者 2026-10-18）
        S("build_img_b64"),            # 本機圖 → data URI（📸 截圖在 file://／離線也畫得出英雄圖、隊徽；使用者 2026-10-18）
        S("trim_data_cols", "--apply"),
        S("build_font_subset"),
        S("lint_text", "--quiet"),
        S("check_player_dup", "--quiet"),
    ]),
    # 2026-10-21：本機 file:// 快速讀取檔（年度資料包成 JSON 字串，F5 載入 1.56s → 0.14s）；要等 ⑥ trim_data_cols 改完年度檔
    ("⑥b 本機快速讀取檔", [S("build_local_data")]),
    # 2026-11-20：轉會網站（lol-transfer.pages.dev，只有轉會分頁）要的兩個檔：評分／隊徽／說明＋抽出來的轉會分頁程式（無頭開一次本機頁）
    ("⑥c 轉會網站匯出", [S("export_transfer_site")]),
    # 時間戳要蓋在所有寫資料的步驟之後
    ("⑦ 時間戳與健檢", [S("stamp_updated")]),
    ("⑧", [S("check_keys")]),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=4, help="階段內同時跑幾步（預設 4；1＝完全循序）")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--only", default="", help="逗號分隔的步驟名，只跑這幾步（驗收用）")
    ap.add_argument("--log", default=os.path.join(ROOT, "update_log.txt"))
    ap.add_argument("--step-timeout", type=float, default=STEP_TMO_S,
                    help="單一步驟最多跑幾秒，超過就連孫程序一起收掉、記 exit %d（預設 %d；0＝不設上限）"
                         % (TMO_RC, STEP_TMO_S))
    A = ap.parse_args()
    only = {x.strip() for x in A.only.split(",") if x.strip()}

    # PLAN 的每一項是 (階段名, 步驟) 或 (階段名, 步驟, 選項)。
    # 選項 {"bg": True, "until": "某階段名"}（#3145）＝背景階段：起跑後不等它，直接進下一階段；
    # 在 until 那一階段（以 PLAN 原本的位置算，被 --only 濾掉也照位置）開始之前收。until 沒寫／找不到＝跑到最後才收。
    # --jobs 1 時背景階段照舊就地循序跑（「完全循序」的語意不變）。
    names = [e[0] for e in PLAN]
    plan = []
    for i, e in enumerate(PLAN):
        stage, steps = e[0], e[1]
        opt = e[2] if len(e) > 2 else {}
        keep = [s for s in steps if s and (not only or s[0] in only)]
        if keep:
            until = opt.get("until")
            join_at = names.index(until) if opt.get("bg") and until in names else len(PLAN)
            plan.append((i, stage, keep, bool(opt.get("bg")) and A.jobs > 1, join_at))
    if A.dry_run:
        for _, stage, steps, bg, join_at in plan:
            print("%s（%d 步，%s）" % (stage, len(steps),
                                      ("背景，%s 前收" % (PLAN[join_at][0] if join_at < len(PLAN) else "最後"))
                                      if bg else
                                      "並行" if len(steps) > 1 and A.jobs > 1 else "循序"))
            for n, cmd in steps:
                print("    " + n + (" " + " ".join(cmd[2:]) if len(cmd) > 2 else ""))
        return 0

    log = io.open(A.log, "a", encoding="utf-8", errors="replace")
    log.write("\n==== run_update %s（並行 %d）====\n"
              % (time.strftime("%Y-%m-%d %H:%M:%S"), A.jobs))
    times = []
    t_all = time.time()

    def emit(s):
        """同時印到 stdout 與寫進 update_log.txt。

        2026-09-07 #56：階段牆鐘與收尾摘要以前**只** print 到 stdout ⇒ 只落在
        update_console.txt，而那個檔每一班被 update.bat 重寫 ⇒ 隔天想回頭比
        「③ 這一階段幾秒」根本沒得比（#55 量關鍵路徑時是趁當班還沒被覆寫才抄到的）。
        update_log.txt 每班留一份完整的，時間資料要放在那裡才追得了趨勢。
        """
        print(s)
        log.write(s + "\n")

    def run_one(step):
        name, cmd = step
        t0 = time.time()
        try:
            p = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                 encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
            try:
                so, se = p.communicate(timeout=A.step_timeout if A.step_timeout > 0 else None)
                out, rc = (so or "") + (se or ""), p.returncode
            except subprocess.TimeoutExpired:
                kill_tree(p)
                try:
                    so, se = p.communicate(timeout=KILL_WAIT_S)
                except subprocess.TimeoutExpired:
                    so, se = "", "（收掉之後管線仍沒關 ⇒ 已印出來的輸出讀不回來）\n"
                out = (so or "") + (se or "")
                out += ("" if not out or out.endswith("\n") else "\n") + (
                    "⏱ 逐步逾時：%s 跑超過 %.0f 秒 ⇒ 連孫程序一起收掉、記 exit %d；上面是收掉之前已經印出來的輸出"
                    "（這一步沒做完，它的產物維持上一班的樣子）\n" % (name, A.step_timeout, TMO_RC))
                rc = TMO_RC
        except Exception as e:
            out, rc = "執行失敗：%s: %s" % (type(e).__name__, e), -1
        return name, time.time() - t0, rc, out

    def run_stage(stage, steps):
        # 2026-09-06：昨晚 22:00 並行在第②階段之後整支炸掉 → update.bat 退回**整條**循序（94 分鐘）。
        # 改成「哪一階段並行出事，就只把那一階段改循序重跑」，traceback 寫進日誌，其餘階段照常並行。
        # RUN_UPDATE_FAULT=1 是給測試用的故障注入（並行路徑故意炸），正式跑不會設。
        try:
            if A.jobs > 1 and len(steps) > 1:
                if os.environ.get("RUN_UPDATE_FAULT") == "1":
                    raise RuntimeError("故障注入：模擬並行階段崩潰")
                with ThreadPoolExecutor(max_workers=min(A.jobs, len(steps))) as ex:
                    return list(ex.map(run_one, steps))
            return [run_one(s) for s in steps]
        except Exception:
            import traceback
            tb = traceback.format_exc()
            with log_lock:
                log.write("\n" + "⚠ 【%s】並行執行炸掉，改循序重跑這一階段：" % stage + "\n" + tb + "\n")
                log.flush()
            print("   ⚠ 這一階段並行炸掉（%s）→ 改循序重跑這一階段（traceback 在日誌）"
                  % tb.strip().splitlines()[-1][:80])
            return [run_one(s) for s in steps]

    def write_stage(stage, res, t0, note=""):
        # 寫日誌時照計畫順序，不照完成順序（日誌要能跟舊版對照著看）
        with log_lock:
            for name, el, rc, out in res:
                times.append((el, name, rc))
                log.write("\n---- %s（%.1fs，exit %d）----\n" % (name, el, rc))
                log.write(out if out.endswith("\n") else out + "\n")
                print("   %-26s %6.1fs  exit %d" % (name, el, rc))
            emit("   （【%s】這一階段 %.1fs）%s" % (stage, time.time() - t0, note))
            log.flush()

    # 背景階段（#3145）：起跑後不等它，pending 裡放 (收的位置, 階段名, future, 起跑時刻)；
    # 每一階段開始前先收「收的位置 ≤ 這一階段」的背景，迴圈跑完再把剩下的全收掉。
    # 背景階段的日誌區塊寫在「收的那一刻」（⑥ 之前），階段行另註「背景；收的時候多等了 N 秒」。
    log_lock = threading.Lock()
    pending = []
    bg_ex = ThreadPoolExecutor(max_workers=2)

    def join_bg(upto):
        for item in [x for x in pending if x[0] <= upto]:
            pending.remove(item)
            _, stage, fut, t0 = item
            tw = time.time()
            try:
                res = fut.result()
            except Exception as e:   # run_one 已自己接住例外；這裡是保險
                res = [("（背景階段）", 0.0, -1, "執行失敗：%s: %s\n" % (type(e).__name__, e))]
            waited = time.time() - tw
            print("\n【%s】收背景（多等了 %.1fs）" % (stage, waited))
            write_stage(stage, res, t0, "（背景；收的時候多等了 %.1fs）" % waited)

    for i, stage, steps, bg, join_at in plan:
        join_bg(i)
        if bg:
            print("\n【%s】%d 步（背景起跑，%s 前收）"
                  % (stage, len(steps), PLAN[join_at][0] if join_at < len(PLAN) else "最後"))
            pending.append((join_at, stage, bg_ex.submit(run_stage, stage, steps), time.time()))
            continue
        print("\n【%s】%d 步%s" % (stage, len(steps), "（並行）" if len(steps) > 1 and A.jobs > 1 else ""))
        t0 = time.time()
        write_stage(stage, run_stage(stage, steps), t0)
    join_bg(len(PLAN))
    bg_ex.shutdown(wait=True)

    # 2026-09-07 #56：這裡原本是
    #     print("合計 %.1f 分鐘（步驟時間相加 %.1f 分鐘——差額就是並行省下來的）"
    #           % (sum(...)/60.0, sum(...)/60.0))
    # **兩個參數是同一個算式** ⇒ 兩個數字永遠相等、「差額」永遠 0，
    # 看起來像「並行一秒都沒省到」（22:00 那班印的是「合計 28.8（相加 28.8）」，
    # 實際牆鐘 24.9 分、省了 3.9 分）。合計要用牆鐘＝總經過時間。
    wall = time.time() - t_all
    add = sum(t for t, _, _ in times)
    emit("\n═══ 最久的 10 步 ═══")
    for el, name, rc in sorted(times, reverse=True)[:10]:
        emit("   %-26s %6.1fs%s" % (name, el, "" if rc == 0 else "   ⚠ exit %d" % rc))
    emit("合計 %.1f 分鐘（牆鐘 %.1fs）；步驟時間相加 %.1f 分鐘（%.1fs）"
         "——差額 %.1fs 是並行省下來的" % (wall / 60.0, wall, add / 60.0, add, add - wall))
    bad = [(n, rc) for _, n, rc in times if rc != 0]
    if bad:
        emit("⚠ 非零離開碼：" + "、".join("%s(%d)" % x for x in bad))
    log.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
