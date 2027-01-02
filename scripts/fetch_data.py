# -*- coding: utf-8 -*-
"""
LOL 儀表板資料抓取 v2 — 直接從 Oracle's Elixir 官方 S3 下載並在本機處理
（處理邏輯 1:1 移植自 GS Apps Script v9，不再依賴 Google Sheets）

用法：
  python fetch_data.py            # 更新今年；歷史年份缺哪年補哪年
  python fetch_data.py 2025      # 強制重抓指定年份
  python fetch_data.py --force   # 全部年份強制重抓

輸出：data_{年}.js（各年 RAW_DATA）＋ data.js（年份清單 manifest）
"""
import collections, csv, io, json, os, re, sys, urllib.request
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # 專案根目錄（本腳本在 scripts\ 內）
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # 同目錄的 data_cols
# Oracle's Elixir 官方公開 Google Drive 資料夾（免認證）
OE_FOLDER = "1gLSw0RLjBbtaNy0dgnGQDAZOHIgCe-HH"
FIRST_YEAR = 2013   # 2013 起（使用者定案 2026-07-31：一級聯賽補到 2013；OE 沒有 2013→走 wiki）
NOW = datetime.now()
DEFAULT_YEAR = NOW.year


def keep_stamp(path, field):
    """沿用磁碟上既有的時間戳；檔案還不存在（第一次建）才寫當下時間。

    「資料時間」的語意＝**整條管線最後一次完整跑完**的時間（使用者 2026-07-31 定案），
    推進它是 stamp_updated.py（update.bat 最後一行）的職責，不是這裡。
    本檔只是管線第 3 步：在這裡寫 datetime.now() 會有兩個症狀——
      ①每天固定寫成排程啟動的整點（10:00），但整條管線還要再跑一個多小時
      ②管線中途失敗時，時間戳照樣往前跳，等於假裝更新過
    所以這裡一律原封不動，讓跑到一半的儀表板顯示「上一輪完成時間」而不是半真半假的時間。
    """
    try:
        with io.open(path, encoding="utf-8") as f:
            m = re.search(r'"%s"\s*:\s*"([^"]*)"' % field, f.read(300))
        if m and m.group(1):
            return m.group(1)
    except OSError:
        pass
    return NOW.strftime("%Y-%m-%d %H:%M")
YEARS = list(range(FIRST_YEAR, DEFAULT_YEAR + 1))

# 保留聯賽（None = 全部）。含 MSI / RR(洲際賽) 等國際賽。
# ── 一級聯賽分級表（依 Leaguepedia 各年賽制）：聯賽 → (一級起年, 迄年) ──
# 次級/學院/CS 一律不收；改制合併後舊聯賽自動失效（如 TCL 2023 併入 EMEA 後不再是一級）
TIER1_YEARS = {
    "LCS": [(2013, 2024), (2026, 2099)],   # 2025 併入 LTA N，2026 LTA 解散後回歸
    "LEC": (2013, 2099), "LCK": (2013, 2099), "LPL": (2013, 2099),
    "LMS": (2015, 2019), "GPL": (2013, 2015),
    "PCS": (2020, 2024), "VCS": (2018, 2024), "LJL": (2014, 2024),
    # 起始年往前推到 2013（使用者要求把一級聯賽補到 2013）：這些賽區 2013 就有自己的賽事，
    # 只是當年叫別的名字（巴西＝Riot Season 3 Brazilian Championship、大洋洲＝Riot Season 3
    # Oceanic Championship、CIS＝Regional CIS Championship、土耳其＝Riot Turkey Season 3…）。
    # 不放進來的話 league_ok 會把整批補進來的比賽丟掉（實測 process() 回 0 列）。
    "CBLOL": [(2013, 2024), (2026, 2099)], # 2025 併入 LTA S，2026 回歸
    "LLA": (2013, 2024), "LLN": (2017, 2018), "CLS": (2017, 2018),
    "TCL": (2013, 2022), "LCO": (2013, 2024), "LCL": (2013, 2022),  # LCO=OPL 改名(2021)，2025 併入 LCP
    "LCP": (2025, 2099), "LTA": (2025, 2025), "LTA N": (2025, 2025), "LTA S": (2025, 2025),
}
# 國際賽/盃賽不分級。IWCT＝2013-2015 的國際外卡賽（外卡賽區爭世界賽／MSI 名額），
# 不在 TIER1_YEARS 裡 → 不列進來的話整個賽事會被 league_ok 丟掉（wiki 抓到 17 局卻 0 列）
# 國際賽／盃賽（不分年份一律收）。「亞運」是國家隊賽事，OE 不收、只有 Leaguepedia 有
# （fetch_fill 的 wiki_only 那兩筆）；沒列在這裡的話 process() 會把整批列丟掉（2026-09-21）。
# 「DCup」＝德瑪西亞杯全球邀請賽（2026-10-04 使用者回報「已經開始了但沒有比賽資料」）：
# OE 歷年沒收過、gol.gg 到 10-04 也還沒建這個賽事，只有 Leaguepedia 有 ⇒ 同樣走 wiki 補檔，
# 也同樣得列在這裡，否則 process() 把整批列丟掉（跟亞運同一個坑）。
# 「AC」＝2026 Americas Cup（OE 代碼 AC；03-04～03-08 LCS／CBLOL 一級隊伍跨區賽）：OE 一直有收，只是不在這張表
#   ⇒ 整批被 league_ok 丟掉（使用者 2026-11-02：「這個是一級聯賽 算是小型國際賽」）。
INTL_LEAGUES = {"WLDS", "MSI", "EWC", "FST", "ENC", "KESPA", "IEM", "IWCT", "亞運", "DCUP", "AC"}
# 國際賽／盃賽的**起始日**：INTL_LEAGUES 裡的賽事預設不分年份一律收，列在這裡的只收這天起的局。
# DCUP 只收 2026-10-03 起（使用者 2026-10-04 兩段定案：先「只要今年這屆」，再「1 月那三局刪了」）。
#   擋掉兩批東西：
#   ①2016~2025 那九屆：OE 其實一直都有德瑪西亞杯（7932 列、約 1300 局），以前被 league_ok 擋著
#     沒人發現。10-04 把 DCUP 加進白名單是為了讓今年這屆（10-03 開打）的 wiki 補檔過得去，
#     **不是要把九屆歷史一起放進來**。少了這道關，下一次誰跑 --force 或缺哪年補哪年，那九屆
#     就會默默灌進 2016~2025 的資料檔，而且不會有任何訊息。
#   ②2025 那屆的尾巴：OE 2026 那份帶著 01-01~01-03 共 3 局（patch 25.24）。**年份窗擋不掉**
#     ——它們的年份就是 2026，所以這裡用起始日而不是年份（原本寫成 (2026, 2099) 的年份窗，
#     10-04 當天就被這三局打破）。
#   往後的屆數（2027…）都在這天之後，照收。要開歷史屆數就把這天往前調，然後重跑那幾年。
# AC 從 2026 起（第一屆；兩個字母的代碼怕撞到 OE 舊年份別的東西，先關在 2026 之後）
INTL_FROM = {"DCUP": "2026-10-03", "AC": "2026-01-01"}


def intl_from_ok(lg, date):
    """起始日關卡：早於 INTL_FROM 那天的局不收；沒列在 INTL_FROM 的賽事一律通過。"""
    d0 = INTL_FROM.get(str(lg or "").upper())
    return not d0 or str(date or "")[:10] >= d0


def league_ok(lg, year):
    if lg.upper() in INTL_LEAGUES:
        return True
    rng = TIER1_YEARS.get(lg)
    if not rng:
        return False
    ranges = rng if isinstance(rng, list) else [rng]
    return any(s <= year <= e for s, e in ranges)

FILTER_LEAGUES = ["LPL","LCK","CBLOL","LCP","LEC","LCS","LTA S","LTA N","LTA",
                  "FST","MSI","EWC","ENC","WLDs","KeSPA","LMS","EU LCS","NA LCS",
                  "OGN","IEM","OPL","TCL",   # （保留給舊碼參考；實際過濾改用 TIER1_YEARS）
                  "RR","IEM","MSC"]

# 選手 ID 大小寫變體 → 統一寫法（casefold 當 key，值取場次多的那個寫法）。
# 只收「同一支隊伍、時間相鄰」的組合＝確定是同一人，來源寫法不一致而已；
# 不同隊不同時期的同名異寫（ARK/Ark、bless/Bless、FATE/fate、Mountain/MounTain…）多半是**不同人**，
# 一律不併。不併的話生涯統計會被拆成兩份（2026-07-31 使用者提醒：選手生涯統計會漏）。
PLAYER_ALIAS = {
    "bigpomelo": "bigpomelo",       # Oh My God 2013
    "fzzf": "Fzzf",                 # EDward Gaming 2013-2014
    "imaqtpie": "Imaqtpie",         # Dignitas 2013-2014
    "miso": "MiSo",                 # Jin Air Falcons 2013-2014
    "noname": "NONAME",             # LMQ 2013-2014
    "puszu": "puszu",               # Fnatic 2013
    "tiphat": "Tiphat",             # GAM Esports 2026 DCup（OE 寫小寫；積分帳號與 Leaguepedia 都是 Tiphat，#2453）
    "san": "san",                   # Oh My God 2013-2015
    "watch": "Watch",               # NaJin 2013-2015
    "weiwei": "Weiwei",             # LNG/BLG 2019-2026
    "wuxx": "Wuxx",                 # Royal Never Give Up 2015-2017
    "xiaoweixiao": "xiaoweixiao",   # LMQ／Team Impulse 2013-2015
}

SHARED_COLS = ["league","split","date","game","result","patch","participantid"]
# 效能已非問題 → 全部留存。只刪「識別碼」與「已被 banlist/picklist/pid 取代」的冗欄。
# 其餘統計欄（含 @15、@20、@25、golddiff、opp_*、視野、補刀、野怪、小龍細分…）全部保留。
DELETE_COLS = {
  "gameid","datacompleteness","url","playerid","teamid","year","position","side","playoffs",
  "ban1","ban2","ban3","ban4","ban5","pick1","pick2","pick3","pick4","pick5",
}
SPLIT_MAP = {
  "Cup":"Split 1","Versus":"Split 1","Lock-In":"Split 1","Winter":"Split 1",
  "Rounds 1-2":"Split 2","Spring":"Split 2","Split 2 Placements":"Split 2","Split 2 Placement":"Split 2",
  "Rounds 3-4":"Split 3","Rounds 3-5":"Split 3","Summer":"Split 3",
}
CBLOL_SPLIT_MAP = {"Split 1":"Split 2","Split 2":"Split 3"}
# 2025 前的賽制統一為春季/夏季（Winter/Fall/Split 1-2 只是各地區稱法不同）
# Winter 是真的多打的一季（LCK 2013/2014 的 Champions、TCL 2013-2016、GPL 2014），
# 併進「春季」等於把兩個賽段的隊伍與戰績混在一起，圖鑑賽事也看不到冬季賽
#（2026-07-31 使用者回報 LCK 冬季賽沒出現）→ 獨立成「冬季」
OLD_SPLIT_MAP = {"Spring":"春季","Winter":"冬季","Split 1":"春季",
                 "Summer":"夏季","Fall":"夏季","Split 2":"夏季","Split 3":"夏季",
                 "Summer Placements":"夏季","Finals":"夏季","Championship":"夏季",
                 "Lock-In":"春季","Kickoff":"春季"}
# 季後賽起始日人工表（(年, OE聯賽碼, OE原始split) → 起始日；該日含以後的場次一律標成該賽段的季後賽）
# 用途：OE 對某些賽事整段不標 playoffs 欄位（開季盃賽最常見），導致「S1 季後賽」在儀表板查不到。
# 使用者定案：季後賽從 Play-In（含性質相同的 Last Chance）起算。日期＝比對 Leaguepedia 賽制頁與 OE 每日場次結構得出。
#   LCK 2026 Cup      小組賽 1/14–1/25（2 組各 5 隊、跨組 BO3，每天 2 系列）→ Play-In 1/28–2/01 → Playoffs 2/06–3/01
#                     https://lol.fandom.com/wiki/LCK/2026_Season/Cup
#   CBLOL 2026 Cup    單循環 BO1 1/17–2/01（8 隊 28 場）→ Play-In 2/02–2/03 → Playoffs 2/07–3/01
#                     https://lol.fandom.com/wiki/CBLOL/2026_Season/Cup
#   LCS 2026 Lock-In  瑞士制三輪 1/24–2/01 → Last Chance 2/02（第 6 種子加賽，等同 Play-In）→ Playoffs 2/07–3/02
#                     https://lol.fandom.com/wiki/LCS/2026_Season/Lock-In
PO_START = {
    # 2013-2014 的 Champions／GPL：wiki 的 MatchHistoryGame 沒有 playoffs 欄。
    # 分界是看得出來的——小組賽每天 4 隊（兩場 BO），季後賽每天只有 2 隊（單一系列賽）
    #（2026-07-31 使用者要求把 LCK 各季的季後賽標出來）
    (2013, "LCK",   "Winter"):  "2012-12-26",
    (2013, "LCK",   "Spring"):  "2013-05-08",
    (2013, "LCK",   "Summer"):  "2013-08-07",
    (2014, "LCK",   "Winter"):  "2013-12-25",
    (2014, "LCK",   "Spring"):  "2014-04-16",
    (2014, "LCK",   "Summer"):  "2014-07-16",
    (2014, "GPL",   "Winter"):  "2013-12-04",
    (2014, "GPL",   "Summer"):  "2014-07-16",
    (2026, "LCK",   "Cup"):     "2026-01-28",
    (2026, "CBLOL", "Cup"):     "2026-02-02",
    (2026, "LCS",   "Lock-In"): "2026-02-02",
    #   LCP 2026 Split 3  Swiss 7/25–8/13 → Seeding 8/14–8/16 → Playoffs（4 隊雙敗）8/20–8/30
    #                     8/20 CFO 3-0 MVK（QF）、8/21 TSW 3-1 GAM（QF）、8/22 MVK 3-2 GAM（敗部）、
    #                     8/23 CFO 0-3 TSW（SF）、8/29、8/30 決賽。OE 這一段整個不標 playoffs。
    #                     https://lol.fandom.com/wiki/LCP/2026_Season/Split_3
    (2026, "LCP",   "Split 3"): "2026-08-20",
}
LEAGUE_ORDER = {"LCK":0,"LPL":1,"LCP":2,"LEC":3,"LCS":4,"CBLOL":5}
PO_MAP = {1:1,2:2,3:2,4:3,5:3,6:4,7:5,8:6,9:6,10:7}
PO_TABLES = {("b",1):[1,4,5,8,9],("b",0):[2,3,6,7,10],("r",1):[2,3,6,7,10],("r",0):[1,4,5,8,9]}
POS5 = ["top","jng","mid","bot","sup"]


_folder_cache = None
def list_folder():
    """列出 OE 公開資料夾 → {年份: file_id}"""
    global _folder_cache
    if _folder_cache is not None:
        return _folder_cache
    import re
    url = f"https://drive.google.com/embeddedfolderview?id={OE_FOLDER}#list"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    html = urllib.request.urlopen(req, timeout=120).read().decode("utf-8", "replace")
    out = {}
    for fid, name in re.findall(r'id="entry-([\w-]+)".*?flip-entry-title">([^<]+)<', html, re.S):
        m = re.match(r"(\d{4})_LoL_esports_match_data", name)
        if m:
            out[int(m.group(1))] = fid
    _folder_cache = out
    return out


JSON_KEY = os.path.join(HERE, "..", "影片工作台", "字幕", "app", "mslol-500204-37d9f63f8b81.json")
_session = None
def drive_session():
    """service account 的 Drive API session（匿名下載常被額度擋，走 API 才穩）"""
    global _session
    if _session is None:
        from google.oauth2.service_account import Credentials
        from google.auth.transport.requests import AuthorizedSession
        creds = Credentials.from_service_account_file(
            JSON_KEY, scopes=["https://www.googleapis.com/auth/drive.readonly"])
        _session = AuthorizedSession(creds)
    return _session


CACHE_DIR = os.path.join(HERE, "csv_cache")
def download(year):
    # 歷史年份 CSV 快取在本機，改規則重算時不用重新下載
    cache = os.path.join(CACHE_DIR, f"{year}.csv")
    if year < DEFAULT_YEAR and os.path.exists(cache):
        print(f"  使用快取 {os.path.getsize(cache)//1048576} MB")
        with open(cache, encoding="utf-8") as f:
            return f.read()
    fid = list_folder().get(year)
    if fid is None:
        raise urllib.error.HTTPError("", 404, "no file for year", None, None)
    r = drive_session().get(
        f"https://www.googleapis.com/drive/v3/files/{fid}",
        params={"alt": "media"}, timeout=900)
    if r.status_code != 200:
        raise RuntimeError(f"Drive API {r.status_code}：{r.text[:200]}")
    data = r.content
    print(f"  下載 {len(data)//1048576} MB")
    text = data.decode("utf-8", errors="replace")
    if year < DEFAULT_YEAR:
        os.makedirs(CACHE_DIR, exist_ok=True)
        with open(cache, "w", encoding="utf-8") as f:
            f.write(text)
    return text


def calc_po(champ, picks, is_blue, first, ):
    try: slot = picks.index(champ)
    except ValueError: return 0
    po = PO_TABLES[("b" if is_blue else "r", first)][slot]
    return PO_MAP.get(po, 0)


EWC_MAPQ = {"LEC": "EWCQ歐洲", "LCK": "EWCQ韓國", "LPL": "EWCQ中國",
            "LCP": "EWCQ太平洋", "CBLOL": "EWCQ巴西", "LCS": "EWCQ北美"}


def label_ewc(rows, iL, iG, iT, iD):
    """2026+ EWC：同區對戰＝區域資格賽（EWCQ○○），跨區對戰＝正賽（維持 EWC）。原地改 rows 的聯賽欄。

    隊伍的賽區＝它在國內一級聯賽（LCK/LPL/LEC/LCS/CBLOL/LCP）出賽的那個聯賽；查不到的隊不算。
    **正賽開打日之後一律是正賽**：開打日＝最早一局「兩隊賽區都認得而且不同」的日期。
    2026-10-16 實查舊版（只看同區／跨區）錯了 12 局：07-17~19 正賽淘汰賽的 T1 vs HLE、Gen.G vs DK、
    Gen.G vs T1（同區碰頭）被標成 EWCQ韓國；OE 在正賽把 TSW 寫成「Team Secret」（國內聯賽叫
    Team Secret Whales ⇒ 查不到賽區，只剩對手的）⇒ 對 Sentinels、KC 的 4 局被標成 EWCQ北美／歐洲。
    各區資格賽最晚 06-14 打完，正賽 07-15 開打，中間不重疊。守門：fetch_data_ewc_split_test.py
    """
    dom = {}   # 隊伍 → 所屬國內一級聯賽
    for r in rows:
        if r[iL] in EWC_MAPQ:
            dom[r[iT]] = r[iL]
    by_game, gdate = {}, {}
    for r in rows:
        if r[iL] == "EWC":
            by_game.setdefault(r[iG], set()).add(dom.get(r[iT]))
            gdate[r[iG]] = str(r[iD] or "")[:10]
    main0 = min((gdate[g] for g, regs in by_game.items()
                 if None not in regs and len(regs) >= 2 and gdate.get(g)), default="9999")
    glabel = {}
    for g, regs in by_game.items():
        regs = {x for x in regs if x}
        glabel[g] = EWC_MAPQ[next(iter(regs))] if len(regs) == 1 and gdate.get(g, "") < main0 else "EWC"
    for r in rows:
        if r[iL] == "EWC":
            r[iL] = glabel.get(r[iG], "EWC")


def process(text, year=DEFAULT_YEAR):
    rows = list(csv.reader(io.StringIO(text)))
    hdr = rows[0]
    width = len(hdr)
    idx = {h:i for i,h in enumerate(hdr)}
    gi = lambda n: idx.get(n, -1)
    iLeague=gi("league"); iSide=gi("side"); iGameid=gi("gameid"); iGame=gi("game")
    iPos=gi("position"); iChamp=gi("champion"); iPlayer=gi("playername")
    iBan1=gi("ban1"); iPick1=gi("pick1"); iSplit=gi("split"); iPlayoffs=gi("playoffs")
    iDate=gi("date")                      # 盃賽起始日關卡要用（見 INTL_FROM）
    iFBK=gi("firstbloodkill"); iFBA=gi("firstbloodassist"); iFB=gi("firstblood"); iPid=gi("participantid")

    # 官方 CSV 沒有 firstPick 時：藍方視為先選（標準 draft 藍方 B1）
    iFP = gi("firstPick")
    if iFP < 0:
        hdr = hdr + ["firstPick"]; idx["firstPick"] = width; iFP = width; width += 1
        print("  ⚠ 來源無 firstPick 欄，以藍方=先選補上")

    # 補齊短列 + 篩聯賽
    allowed = set(l.upper() for l in FILTER_LEAGUES) if FILTER_LEAGUES else None
    filtered = []
    for r in rows[1:]:
        if len(r) < width: r = r + [""]*(width-len(r))
        lg = (r[iLeague] or "").strip()
        if not lg: continue
        # 聯賽更名統一：NA LCS→LCS、EU LCS→LEC、OGN(韓國前身)→LCK
        # 「KeSPA Cup」＝OE 2026 七月那屆的寫法（2025-12 那屆寫 KeSPA）；不正名的話 league_ok 比對不到 KESPA → 整屆被丟掉
        # 「DCGI」＝OE 2026 起德瑪西亞杯的寫法（Demacia Cup Global Invitational；2025 那屆 1 月的尾巴仍寫 DCup）。
        #   沒正名的話 OE 那份帶逐選手數據的 71 局被 league_ok 丟掉、只剩 wiki 文字版（使用者 2026-11-02）
        RENAME = {"NA LCS": "LCS", "EU LCS": "LEC", "OGN": "LCK", "OPL": "LCO",
                  "KeSPA Cup": "KeSPA", "DCGI": "DCup"}
        if lg in RENAME:
            lg = RENAME[lg]; r[iLeague] = lg
        if not league_ok(lg, year): continue  # 只收該年度的一級聯賽與國際賽
        # 盃賽起始日：同一個聯賽碼底下的舊屆數不收（德瑪西亞杯只要 2026-10-03 這屆，見 INTL_FROM）
        if iDate >= 0 and not intl_from_ok(lg, r[iDate]): continue
        if iPlayer >= 0:                      # 選手 ID 大小寫統一（見 PLAYER_ALIAS）
            _pn = (r[iPlayer] or "").strip()
            if _pn and _pn.casefold() in PLAYER_ALIAS: r[iPlayer] = PLAYER_ALIAS[_pn.casefold()]
        # firstPick 空值一律補「藍方＝先選」（標準 draft 藍方 B1）。
        # **不可只在「本欄是新補的」時才填**（原本的 gi==width-1 條件，2026-08-02 修）：
        # 來源本身帶了這一欄但沒填值時就漏掉了，而空字串在 calc_po 是 int("") 例外 → first=0
        # → 藍方整批被當成後選方、順位左右對調。中招的是所有 wiki 來源的局（2013 全年 1490 局、
        # 2016 全年 3177 局），症狀是比賽BP 的金色順位數字全反，且不會報錯。
        if iFP >= 0 and len(r) > iFP and r[iFP] == "":
            r[iFP] = "1" if (r[iSide] or "").lower() == "blue" else "0"
        filtered.append(r)
    del rows

    # 2026+ EWC：同區對戰＝區域資格賽（EWCQ○○），跨區對戰＝正賽（維持 EWC）；見 label_ewc
    if year >= 2026:
        label_ewc(filtered, iLeague, gi("gameid"), gi("teamname"), gi("date"))

    # split 正規化 + 季後賽 PO 後綴（S1/S2/S3 制度 2025 才開始；之前用季名）
    _gi_date = gi("date")
    for r in filtered:
        lg = (r[iLeague] or "").strip().upper()
        orig = (r[iSplit] or "").strip()
        # OE 把德瑪西亞杯的賽段欄填成「Season」——那不是賽季、是填充值（實查 csv_cache：
        # 2014~2025 原檔的 DCup split 全部是空的，只有 2026 這份寫 Season）。留著的話賽季
        # 清單會長出一個「Season例行賽」跟 S1/S2/S3 並排，跟亞運熱身賽同一個坑（2026-10-01 才修）。
        # 清空 ⇒ 走盃賽通則依時間歸季；同一個年度並存的兩屆（2025 那屆的尾巴在 1 月、2026 這屆
        # 在 10 月）就跟 2026 的兩屆 KeSPA 杯一樣，不靠賽段欄分。
        if lg == "DCUP" and orig == "Season":
            orig = ""
        try: is_po = int(r[iPlayoffs] or 0) == 1
        except ValueError: is_po = False
        # OE 有些賽事整段沒標 playoffs（LCK 2026 Cup 全部 playoffs=0）→ 用人工「季後賽起始日」補。
        # **兩種寫法都查**：OE 的原始 split，以及正規化後的——各聯賽對同一個賽段的叫法不一樣
        # （Summer／Rounds 3-4／Split 3 正規化後都是 Split 3），只認原始字串很容易 key 對不上而白寫。
        _norm25 = (CBLOL_SPLIT_MAP.get(orig, SPLIT_MAP.get(orig, orig)) if lg == "CBLOL"
                   else SPLIT_MAP.get(orig, orig))
        _lgr = (r[iLeague] or "").strip()
        _ps = PO_START.get((year, _lgr, orig)) or PO_START.get((year, _lgr, _norm25))
        if _ps and (r[_gi_date] or "")[:10] >= _ps:
            is_po = True
        if year >= 2025:
            norm = _norm25
            final = (norm + " PO") if (is_po and norm) else norm
            r[iSplit] = final.replace("Split ", "S")
        else:
            norm = OLD_SPLIT_MAP.get(orig, orig)
            # 「錦標賽」是短期盃賽（Championship／Regional Finals，兩三天打完），
            # 整個賽事本來就是淘汰賽，沒有「例行賽 vs 季後賽」可分
            #（使用者定案 2026-07-31）→ 不加 PO 後綴
            r[iSplit] = (norm + " PO") if (is_po and norm and norm != "錦標賽") else norm

    # 升降賽標記：以 Leaguepedia 逐場資料為準（fetch_promo.py → promo_games.json）
    # 比對條件：兩隊配對（正規化名）＋日期±1天＋聯賽相符
    _pg_path = os.path.join(CACHE_DIR, "promo_games.json")
    if os.path.exists(_pg_path):
        import datetime as _dt
        _norm = lambda s: re.sub(r"[^0-9a-z一-鿿]", "", (s or "").lower())
        _pi = {}
        for g in json.load(open(_pg_path, encoding="utf-8")).get("games", []):
            _pi.setdefault(frozenset((_norm(g["t1"]), _norm(g["t2"]))), []).append(
                (g["lg"], g.get("d") or "", str(g.get("y") or "")))
        _gi_g, _gi_t, _gi_d = gi("gameid"), gi("teamname"), gi("date")
        _gteams, _gmeta = {}, {}
        for r in filtered:
            tn = _norm(r[_gi_t])
            if not tn: continue
            gid = r[_gi_g]
            _gteams.setdefault(gid, set()).add(tn)
            _gmeta[gid] = ((r[iLeague] or ""), (r[_gi_d] or "")[:10], (r[iSplit] or ""))
        def _near(d1, d2):
            try:
                return abs((_dt.date.fromisoformat(d1) - _dt.date.fromisoformat(d2)).days) <= 1
            except Exception:
                return False
        _hit = set()
        for gid, ts in _gteams.items():
            if len(ts) != 2: continue
            ent = _pi.get(frozenset(ts))
            if not ent: continue
            lg0, d0, _sp0 = _gmeta[gid]
            # 有日期→日期±1天；wiki 無日期→退用賽季年份比對（升降賽可能掛前一年檔，年份±1容忍）
            if any(lg == lg0 and (_near(d0, d) if d else abs(int(y or 0) - year) <= 1)
                   for lg, d, y in ent):
                _hit.add(gid)
        # 時間窗層：wiki/OE 隊名不同步（改名）時配對會漏 → 用該聯賽升降賽的日期範圍（±1天）
        # 補標窗內含「非正規隊」的場次（升降賽時間與聯賽賽程差很開，窗內不會有例行賽）
        _winmap = {}
        for g in json.load(open(_pg_path, encoding="utf-8")).get("games", []):
            if g.get("d"): _winmap.setdefault((g["lg"], str(g.get("y") or "")), []).append(g["d"])
        # 同一 (聯賽, 賽季年) 可能含春/夏兩次升降賽（相隔數月）——直接 min~max 會做出
        # 跨大半年的假窗把例行賽蓋進去 → 按日期聚類切窗（相鄰 ≤14 天視為同一窗）
        _windows = []
        for (lg2, _y2), ds in _winmap.items():
            ds = sorted(set(ds))
            a = b = ds[0]
            for x in ds[1:]:
                try:
                    gap = (_dt.date.fromisoformat(x) - _dt.date.fromisoformat(b)).days
                except Exception:
                    gap = 999
                if gap <= 14:
                    b = x
                else:
                    _windows.append((lg2, a, b)); a = b = x
            _windows.append((lg2, a, b))
        def _inwin(lg0, d0):
            for lg2, a, b in _windows:
                if lg2 != lg0: continue
                try:
                    da = _dt.date.fromisoformat(a) - _dt.timedelta(days=1)
                    db = _dt.date.fromisoformat(b) + _dt.timedelta(days=1)
                    if da <= _dt.date.fromisoformat(d0) <= db: return True
                except Exception:
                    pass
            return False
        _mainN = {}   # 聯賽 → 正規賽段隊伍（正規化名）
        _lgspan = {}  # 聯賽 → 例行賽日期範圍
        _seg, _segd = {}, {}
        for r in filtered:
            sp2 = r[iSplit] or ""
            if sp2 == "升降賽" or sp2.endswith("PO"): continue
            tn = _norm(r[_gi_t])
            if not tn: continue
            key2 = ((r[iLeague] or ""), sp2)
            _seg.setdefault(key2, {}).setdefault(tn, set()).add(r[_gi_g])
            d2 = (r[_gi_d] or "")[:10]
            if d2: _segd.setdefault(key2, []).append(d2)
        _mainSegs = set()  # 正規賽段 (聯賽, split)
        for (lg2, sp2), tm in _seg.items():
            cnts = sorted((len(g2) for g2 in tm.values()), reverse=True)
            if len(cnts) >= 6 and cnts[len(cnts)//3] >= 8:
                ds2 = _segd.get((lg2, sp2)) or []
                # 整段日期都落在該聯賽升降賽窗口內 → 是升降賽段，不是例行賽
                # （VCS 2024 升降＝6隊循環各9場，會誤過例行賽門檻）
                if ds2 and _inwin(lg2, min(ds2)) and _inwin(lg2, max(ds2)):
                    continue
                _mainN.setdefault(lg2, set()).update(tm.keys())
                _mainSegs.add((lg2, sp2))
                if ds2:
                    a0, b0 = _lgspan.get(lg2, ("9999", "0000"))
                    _lgspan[lg2] = (min(a0, min(ds2)), max(b0, max(ds2)))
        _cand = {}  # 窗內散段候選：(聯賽, split) → gid 集合
        for gid, ts in _gteams.items():
            if gid in _hit or len(ts) != 2: continue
            lg0, d0, sp0 = _gmeta[gid]
            if not d0 or not _inwin(lg0, d0): continue
            if sp0 == "升降賽" or sp0.endswith("PO"): continue      # 季後賽/已標者絕不動
            if (lg0, sp0) in _mainSegs: continue                    # 例行賽段不動
            _cand.setdefault((lg0, sp0), set()).add(gid)
        # 段級判定：窗內散段須含足量「非正規隊」才標升降（升降賽必有次級/改名隊；
        # 全是正規隊的散段是區域資格賽 gauntlet，日期恰與升降賽重疊也不能標）
        for (lg0, _sp0), gids in _cand.items():
            tset = set()
            for g2 in gids: tset |= _gteams.get(g2) or set()
            known = _mainN.get(lg0) or set()
            strangers = sum(1 for t in tset if t not in known)
            if strangers * 3 >= len(tset):
                _hit |= gids
        if _hit:
            for r in filtered:
                if r[_gi_g] in _hit:
                    r[iSplit] = "升降賽"
            print(f"  升降賽(wiki 比對)：{len(_hit)} 場")
        # 補漏層：wiki 場次不全時（如 LCP 升降賽前段輪次），小型賽段若 ≥60% 隊伍
        # 不屬於該聯賽正規隊 → 整段標升降賽（只影響 wiki 沒標到的場次）
        # 閘門：加盟制聯賽（LTA 等）沒有升降賽，不跑補漏（避免小賽段誤標）
        PROMO_OK = {
            "LCS": (2013, 2017), "LEC": (2013, 2018), "LCK": (2013, 2020), "LPL": (2013, 2017),
            "CBLOL": (2014, 2020), "LJL": (2014, 2019), "LMS": (2015, 2019),
            "TCL": (2015, 2022), "LCL": (2016, 2022), "LCO": (2015, 2020),
            "VCS": (2018, 2024), "PCS": (2020, 2024), "LCP": (2025, 2099),
            "LLN": (2017, 2018), "CLS": (2017, 2018), "GPL": (2013, 2014),
        }
        _grp2 = {}
        for r in filtered:
            lg2 = (r[iLeague] or "")
            rng2 = PROMO_OK.get(lg2)
            if not (rng2 and rng2[0] <= year <= rng2[1]): continue
            sp2 = r[iSplit] or ""
            if sp2 == "升降賽" or sp2.endswith("PO"): continue
            tn = (r[_gi_t] or "").strip()
            if not tn: continue
            _grp2.setdefault((lg2, sp2), {}).setdefault(tn, set()).add(r[_gi_g])
        _mainT = {}
        for (lg2, sp2), tm in _grp2.items():
            cnts = sorted((len(g) for g in tm.values()), reverse=True)
            if len(cnts) >= 6 and cnts[len(cnts)//3] >= 8:
                _mainT.setdefault(lg2, set()).update(tm.keys())
        _hit2 = set()
        for (lg2, sp2), tm in _grp2.items():
            cnts = sorted((len(g) for g in tm.values()), reverse=True)
            if len(cnts) >= 6 and cnts[len(cnts)//3] >= 8: continue
            mt = _mainT.get(lg2)
            if not mt: continue
            unk = sum(1 for t2 in tm if t2 not in mt)
            if unk >= max(2, len(tm)*0.6):
                for g in tm.values(): _hit2 |= g
        if _hit2:
            for r in filtered:
                if r[_gi_g] in _hit2:
                    r[iSplit] = "升降賽"
            print(f"  升降賽(補漏層)：{len(_hit2)} 場")

    # PID 1-5 合併 firstbloodkill+assist → firstblood
    if iFBK>=0 and iFBA>=0 and iFB>=0:
        for r in filtered:
            try: pid = int(r[iPid] or 0)
            except ValueError: pid = 0
            if 1 <= pid <= 5:
                fbk = int(float(r[iFBK] or 0)); fba = int(float(r[iFBA] or 0))
                r[iFB] = "1" if (fbk or fba) else "0"

    # 第一輪：team rows 建 picks / banlist / picklist（banlist 另存分邊版，供「對手 ban」統計）
    pick_map, ban_acc, pick_acc, ban_side = {}, {}, {}, {}
    for r in filtered:
        if (r[iPos] or "").lower() != "team": continue
        mk = (r[iGameid], r[iGame])
        side = (r[iSide] or "").lower()
        sk = mk + (side,)
        picks = [r[iPick1+k] if iPick1>=0 else "" for k in range(5)]
        pick_map[sk] = picks
        # **空 BAN 要保留位置**（2026-07-31 使用者回報 JDG 1-2 WE 第三局）：少見但確實會發生
        # （忘記按或戰術性空 BAN）。以前把空的濾掉 → 該手之後的 BAN 全部往前擠，順位就錯了；
        # 合併版 banlist 少一格更會讓前端「對半切」把少的那手記到對面隊上。
        # 分邊版保留空格（尾端的空 BAN 不留，免得平白多出空位）；合併版仍只收有值的（統計用）。
        bans_raw = [(r[iBan1+k] if iBan1 >= 0 else "") or "" for k in range(5)]
        while bans_raw and not bans_raw[-1]:
            bans_raw.pop()
        bans = [b for b in bans_raw if b]
        ban_acc.setdefault(mk, []).extend(bans)
        ban_side.setdefault(mk, {})[side] = bans_raw
        pick_acc.setdefault(mk, []).extend(p for p in picks if p)
    ban_str  = {k: "|"+"|".join(v)+"|" for k,v in ban_acc.items()}
    banb_str = {k: "|"+"|".join(d.get("blue") or [])+"|" for k,d in ban_side.items()}
    banr_str = {k: "|"+"|".join(d.get("red") or [])+"|" for k,d in ban_side.items()}
    pick_str = {k: "|"+"|".join(v)+"|" for k,v in pick_acc.items()}

    # 複製 picks 到個人列 + 建 blue/red map
    blue_map, red_map = {}, {}
    for r in filtered:
        if (r[iPos] or "").lower() != "team" and iPick1 >= 0:
            sk = (r[iGameid], r[iGame], (r[iSide] or "").lower())
            picks = pick_map.get(sk)
            if picks:
                for k in range(5): r[iPick1+k] = picks[k]
        key = (r[iGameid], r[iGame], r[iPos])
        if (r[iSide] or "").lower() == "blue": blue_map[key] = r
        else: red_map[key] = r

    # 組合 Map（各路英雄+選手）
    combo = {}
    for key, blue in blue_map.items():
        pos = (key[2] or "").lower()
        if pos not in POS5: continue
        mk = (key[0], key[1])
        e = combo.setdefault(mk, {p:["",""] for p in POS5} | {p+"_r":["",""] for p in POS5})
        e[pos] = [blue[iChamp] or "", blue[iPlayer] or ""]
        red = red_map.get(key)
        if red: e[pos+"_r"] = [red[iChamp] or "", red[iPlayer] or ""]

    shared_idx = [idx[c] for c in SHARED_COLS if c in idx]
    extra_idx  = [i for i,c in enumerate(hdr) if c not in set(SHARED_COLS) and c not in DELETE_COLS]
    merged_headers = ([c for c in SHARED_COLS if c in idx]
        + ["blue_"+hdr[i] for i in extra_idx] + ["red_"+hdr[i] for i in extra_idx]
        + ["blue_Lane","red_Lane","blue_po","red_po","banlist","picklist","blue_banlist","red_banlist"])
    p_patch = SHARED_COLS.index("patch"); p_res = SHARED_COLS.index("result"); p_pid = SHARED_COLS.index("participantid")

    merged = []
    for key, blue in blue_map.items():
        red = red_map.get(key)
        if red is None: continue
        row = [blue[i] for i in shared_idx] + [blue[i] for i in extra_idx] + [red[i] for i in extra_idx]
        try: row[p_patch] = f"{float(row[p_patch])+10:.2f}"
        except (ValueError, TypeError): pass
        try: row[p_res] = 1 if int(row[p_res]) == 1 else 2
        except (ValueError, TypeError): row[p_res] = 2
        mk = (blue[iGameid], blue[iGame])
        c = combo.get(mk, {p:["",""] for p in POS5} | {p+"_r":["",""] for p in POS5})
        try: pid = int(row[p_pid] or 0)
        except ValueError: pid = 0

        if pid in (4,5):
            bfp = "|".join([c["bot"][0], c["sup"][0], c["bot"][1], c["sup"][1]])
            rfp = "|".join([c["bot_r"][0], c["sup_r"][0], c["bot_r"][1], c["sup_r"][1]])
        elif pid in (2,3):
            bfp = "|".join([c["mid"][0], c["jng"][0], c["mid"][1], c["jng"][1]])
            rfp = "|".join([c["mid_r"][0], c["jng_r"][0], c["mid_r"][1], c["jng_r"][1]])
        elif pid == 100:
            bfp = "|" + "|".join([c[p][0] for p in POS5] + [c[p][1] for p in POS5]) + "|"
            rfp = "|" + "|".join([c[p+"_r"][0] for p in POS5] + [c[p+"_r"][1] for p in POS5]) + "|"
        else:
            bfp = rfp = ""
        row.append(bfp); row.append(rfp)

        try: first = 1 if int(blue[iFP]) == 1 else 0
        except (ValueError, TypeError): first = 0
        bpicks = [blue[iPick1+k] if iPick1>=0 else "" for k in range(5)]
        rpicks = [red[iPick1+k] if iPick1>=0 else "" for k in range(5)]
        if pid == 100:
            row.append("|".join(str(calc_po(c[p][0], bpicks, True, first)) for p in POS5))
            row.append("|".join(str(calc_po(c[p+"_r"][0], rpicks, False, first)) for p in POS5))
        else:
            row.append(calc_po(blue[iChamp] or "", bpicks, True, first))
            row.append(calc_po(red[iChamp] or "", rpicks, False, first))
        row.append(ban_str.get(mk, "||")); row.append(pick_str.get(mk, "||"))
        row.append(banb_str.get(mk, "||")); row.append(banr_str.get(mk, "||"))
        merged.append(row)

    # 排序
    d_lg = merged_headers.index("league"); d_dt = merged_headers.index("date")
    d_gm = merged_headers.index("game"); d_pid = merged_headers.index("participantid")
    def fnum(v):
        try: return float(v)
        except (ValueError, TypeError): return 0
    merged.sort(key=lambda r:(LEAGUE_ORDER.get(r[d_lg],99), str(r[d_dt]), fnum(r[d_gm]), fnum(r[d_pid])))

    # decider_winner
    d_bt = merged_headers.index("blue_teamname"); d_rt = merged_headers.index("red_teamname")
    series_max = {}
    for r in merged:
        k = (str(r[d_dt])[:10], *sorted([r[d_bt] or "", r[d_rt] or ""]))
        g = fnum(r[d_gm])
        if g > series_max.get(k, 0): series_max[k] = g
    merged_headers.append("decider_winner")
    for r in merged:
        k = (str(r[d_dt])[:10], *sorted([r[d_bt] or "", r[d_rt] or ""]))
        r.append(r[p_res] if fnum(r[d_gm]) == series_max.get(k) else 0)

    return [merged_headers] + merged


# ── 世界賽(WLDs)後的比賽（KeSPA盃等）歸入隔年：世界賽後大多換人 ──
# 截止點只認「真的世界賽」。OE 會把各賽區的區域資格賽也標成 WLDs（2022 起年年都有；2026 是
# LPL Regional Finals 09-17～19），舊寫法拿全部 WLDs 列的最晚日期當截止 ⇒ 真世界賽開打前，
# 截止點落在資格賽最後一天，之後的比賽全被當成「世界賽後」搬去隔年（2026-09-21 精進迴圈 #180：
# LEC／LCS／CBLOL 09-19～20 的 20 局進了 spill_2027.json，健檢報三個聯賽落後 2 個比賽日）。
# 區域資格賽的兩隊一定同一個主場聯賽，世界賽一定有跨賽區的對戰 ⇒ 有「藍紅兩隊主場聯賽不同」的
# WLDs 局才算世界賽開打了，截止點照舊＝WLDs 列的最晚日期（資格賽都在世界賽之前，不影響 max）；
# 一場跨賽區的都沒有＝還沒開打、不切。2014～2025 的 OE 原檔新舊寫法 keep／spill 逐列相同
# （autopilot/_m180_spill_probe.txt；2022～2025 也都有被標成 WLDs 的資格賽，只是真世界賽蓋過去了）。
# 已知、沒改：世界賽進行中，其他賽事排在「目前最後一個世界賽比賽日」之後的局會暫時被切走，
# 下一個世界賽比賽日一到就回來（每班從 OE 重算，spill 檔每班覆寫）——這是舊寫法就有的行為。
# 量過、不改（2026-09-21 精進迴圈 #182，autopilot/_m182_worlds_overlap_probe.txt）：2018～2025 世界賽
# 視窗裡 process() 留下的其他賽事只有 VCS 2023 的 55 局（最長消失 6.1 天）；VCS 2025 起不在 TIER1_YEARS，
# 現在留得下的只剩一級聯賽（世界賽那五週都不打）＋國際賽（MSI／EWC 在夏天；KeSPA 歷年在決賽後、2026 那屆 7～8 月）；亞運走 wiki 補檔
# （merge_fill 在切之後，切不到）⇒ 實際影響 0。德瑪西亞杯 2026-10-04 起也進了 INTL_LEAGUES，
# 賽期 10-03~10-17 跟世界賽 10-15 起重疊，但它同樣只有 wiki 那一份、同樣在切之後併入 ⇒ 也切不到。
# TIER1_YEARS／INTL_LEAGUES 哪天又收進會跟世界賽重疊的賽事，再回來改。
def team_home_leagues(hdr, rows):
    """隊名 → 主場聯賽（該隊在非國際賽列裡最常出現的聯賽）。只打國際賽的隊查不到。"""
    iL = hdr.index("league"); iB = hdr.index("blue_teamname"); iR = hdr.index("red_teamname")
    c = {}
    for r in rows:
        lg = r[iL]
        if str(lg).upper() in INTL_LEAGUES:
            continue
        for t in (r[iB], r[iR]):
            if t:
                cc = c.setdefault(t, {})
                cc[lg] = cc.get(lg, 0) + 1
    return {t: max(cc, key=cc.get) for t, cc in c.items()}


def worlds_cutoff(hdr, rows):
    """回 (截止點或 None, WLDs 列數, 跨賽區 WLDs 列數)。

    跨賽區＝藍紅兩隊的主場聯賽不同；查不到主場的隊（世界賽入圍賽的小賽區隊）對上查得到的也算，
    兩隊都查不到不算（None == None；區域資格賽的隊整季都在自己的聯賽，一定查得到）。"""
    iL = hdr.index("league"); iD = hdr.index("date")
    iB = hdr.index("blue_teamname"); iR = hdr.index("red_teamname")
    wr = [r for r in rows if r[iL] == "WLDs"]
    if not wr:
        return None, 0, 0
    home = team_home_leagues(hdr, rows)
    intl = [str(r[iD]) for r in wr if home.get(r[iB]) != home.get(r[iR])]
    if not intl:
        return None, len(wr), 0
    return max(str(r[iD]) for r in wr), len(wr), len(intl)


def split_spill(table):
    hdr = table[0]; rows = table[1:]
    iD = hdr.index("date")
    cutoff, n_w, n_intl = worlds_cutoff(hdr, rows)
    if cutoff is None:
        if n_w:
            print(f"  WLDs {n_w} 列全是同賽區對戰（區域資格賽）⇒ 世界賽還沒開打，不切世界賽後")
        return table, [hdr]
    keep  = [r for r in rows if str(r[iD]) <= cutoff]
    spill = [r for r in rows if str(r[iD]) >  cutoff]
    return [hdr] + keep, [hdr] + spill


def spill_path(year):
    return os.path.join(HERE, "csv_cache", f"spill_{year}.json")


def save_spill(year, table):
    os.makedirs(os.path.join(HERE, "csv_cache"), exist_ok=True)
    with open(spill_path(year), "w", encoding="utf-8") as f:
        json.dump(table, f, ensure_ascii=False)
    if len(table) > 1:
        print(f"  世界賽後 {len(table)-1} 列 → 移入 {year} 年")


def load_spill(year):
    p = spill_path(year)
    if not os.path.exists(p): return None
    try:
        with open(p, encoding="utf-8") as f: return json.load(f)
    except Exception: return None


def remap_rows(src_table, target_hdr):
    """跨年併入時，把去年的欄位順序對映到今年的表頭（缺欄補空）"""
    sh = src_table[0]; idx = {h: i for i, h in enumerate(sh)}
    out = []
    for r in src_table[1:]:
        out.append([r[idx[h]] if h in idx and idx[h] < len(r) else "" for h in target_hdr])
    return out


def write_year(year, table):
    # 只寫白名單欄位（見 scripts/data_cols.py）：原始表 294 欄裡全站只用得到 57 個欄名，
    # 砍到 88 欄後年度資料 gzip 6.0MB→2.4MB，首載、JSON.parse 與 heap 一起變小。
    from data_cols import trim as _trim_cols
    table = _trim_cols(table)
    path = os.path.join(HERE, "data", f"data_{year}.js")
    data = {"fetched_at": keep_stamp(path, "fetched_at"), "year": year,
            "sheet_title": f"Oracle's Elixir {year}", "tabs": {"RAW_DATA": table}}
    js = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    with open(path, "w", encoding="utf-8") as f:
        f.write("window.LOL_DATA=" + js + ";")
    print(f"  → data_{year}.js（{len(table)-1} 列，{os.path.getsize(path)//1024} KB）")


def _has_games(path):
    """年度檔裡有沒有比賽。2027-01-01：OE 元旦就放出只有表頭的 2027 檔 ⇒ 2027 變成預設年，首頁 0 場、S17 虛擬年（轉會分頁）消失。"""
    if os.path.getsize(path) > 100_000:
        return True
    with open(path, encoding="utf-8") as f:
        t = f.read()
    return len(json.loads(t[t.index("{"):].rstrip().rstrip(";"))["tabs"]["RAW_DATA"]) > 1


def write_manifest():
    # 還沒有比賽的年份不列入（開打後那一班自動出現）
    dd = os.path.join(HERE, "data")
    years = sorted(int(f[5:9]) for f in os.listdir(dd)
                   if f.startswith("data_") and f.endswith(".js") and f[5:9].isdigit() and _has_games(os.path.join(dd, f)))
    mf = os.path.join(HERE, "data.js")
    m = {"years": years, "default": DEFAULT_YEAR if DEFAULT_YEAR in years else (years[-1] if years else DEFAULT_YEAR),
         "updated": keep_stamp(mf, "updated")}
    with open(os.path.join(HERE, "data.js"), "w", encoding="utf-8") as f:
        f.write("window.LOL_MANIFEST=" + json.dumps(m) + ";")
    print(f"manifest：{years}")


# 一局的統計值指紋（時長＋雙方擊殺的無序對）與相容性判定：merge_wiki／merge_fill 的
# 「同陣容＝同一局」去重共用。擊殺用無序比是因為兩源可能藍紅顛倒（同隊名集合、同英雄集合）。
def _mk_gstats(hdr):
    iGL = hdr.index("blue_gamelength")
    iBK = hdr.index("blue_teamkills") if "blue_teamkills" in hdr else None
    iRK = hdr.index("red_teamkills") if "red_teamkills" in hdr else None

    def _num(v):
        v = str(v).strip()
        try:
            return float(v)
        except ValueError:
            return None

    def g(rs):
        gl = next((x for x in (_num(r[iGL]) for r in rs) if x is not None), None)
        bk = next((x for x in (_num(r[iBK]) for r in rs) if x is not None), None) if iBK is not None else None
        rk = next((x for x in (_num(r[iRK]) for r in rs) if x is not None), None) if iRK is not None else None
        ks = frozenset((bk, rk)) if bk is not None and rk is not None else None
        return (gl, ks)
    return g


def _stats_compat(a, b):
    (gl1, k1), (gl2, k2) = a, b
    if gl1 is not None and gl2 is not None and abs(gl1 - gl2) > 10:
        return False
    if k1 is not None and k2 is not None and k1 != k2:
        return False
    return True                                # 缺統計值（隊伍列）從寬當同一局


# 英雄名正規化鍵（2026-09-08 精進迴圈 #69）：去重用的「該局十隻英雄」集合跨源比對，
# 兩源拼法卻不一定一樣——Leaguepedia 09-08 白天把 Bel'Veth 寫成 Belveth，OE 是 Bel'Veth，
# 十隻英雄的集合對不上、隊名又是「Ninjas in Pyjamas.CN」對「Ninjas in Pyjamas」（位置鍵也對不上）
# ⇒ LPL 08-15 LNG vs NIP G3 在 10:00 那班收了兩份；晚上 wiki 拼法改回 Bel'Veth 才自動消掉。
# 只留小寫英數（撇號／空白／點／& 全去）＋三個改名別名；兩邊都經同一個鍵，對得起來就是同一局。
_CHAMP_ALIAS = {"monkeyking": "wukong", "nunuwillump": "nunu", "renataglasc": "renata"}


def _champ_key(s):
    k = re.sub(r"[^a-z0-9]", "", str(s).lower())
    return _CHAMP_ALIAS.get(k, k)


def merge_wiki(year, table):
    """併入 csv_cache/wikifill_{年}.json（scripts/fetch_wiki_mh.py 由 Leaguepedia 文字版 Match History 產生）。
    用途＝**OE 根本沒收錄的老賽季**（如 LPL 2016 春季以前、2013 全年）。
    與 fill_/patch_ 相同鐵則：同一局（聯賽+賽段+日期+兩隊+局號）OE 有就丟掉補充版。"""
    p = os.path.join(CACHE_DIR, f"wikifill_{year}.json")
    if not os.path.exists(p):
        return table
    try:
        with open(p, encoding="utf-8") as f:
            D = json.load(f)
    except Exception as e:
        print(f"  ⚠ wiki 補充資料讀取失敗（略過）：{e}"); return table
    if not D:
        return table
    hdr = table[0]
    iL, iS, iD = hdr.index("league"), hdr.index("split"), hdr.index("date")
    iG, iP = hdr.index("game"), hdr.index("participantid")
    iBT, iRT = hdr.index("blue_teamname"), hdr.index("red_teamname")
    # 去重鍵**不含 split**（2026-08-01 修）：OE 對盃賽的賽段欄是空的，wiki 版帶站名
    #（IEM 的「S9 世界賽」），把 split 算進鍵會判成兩場不同的比賽 → 2015~2017 的 IEM
    # 整批重複收錄（使用者要求分站後才發現）。兩隊用 frozenset 比，藍紅顛倒也算同一局。
    iBC, iRC = hdr.index("blue_champion"), hdr.index("red_champion")
    gkey = lambda r: (r[iL], str(r[iD])[:10],
                      frozenset((r[iBT] or "", r[iRT] or "")), str(r[iG]), str(r[iP]))
    # 第二層「同一局」判定：日期＋該局十個英雄。同一支隊兩邊寫法可能不同（wiki 的
    # GE Tigers ＝ OE 的 ROX Tigers），只靠隊名鍵會對不上而把同一局收兩份；而十個英雄
    # 的組合對一局來說是固定的，跟隊名、局號怎麼標都無關。**不能只用英雄不看局**——
    # 早年英雄池小，逐列比對（pid＋兩個英雄）會把同日不同場誤判成同一局（實測 2013 掉了
    # 1474 列）。所以先分組成局，再比整局的英雄集合。（2026-08-01）
    # ⚠ 分組鍵用**完整時間戳**不是日期（2026-08-05 修）：OE 自己也會撞號（IEM 2016-03-04
    # ESC/TSM 兩場都標 G1，fix_game_no 要到最後才重編），用日期+局號分組會把兩局黏成一組、
    # 識別集合變 15 隻英雄 → 誰都對不上，wiki 版整批漏進來變重複。同一局的列時間戳一定相同，
    # 拿它分組才能把撞號的局拆開；identity 鍵（oe_c）仍用日期，跨源時間戳本來就對不齊。
    def _by_game(rows):
        g = {}
        for r in rows:
            g.setdefault((r[iL], str(r[iD]), str(r[iG]),
                          frozenset((r[iBT] or "", r[iRT] or ""))), []).append(r)
        return g

    iPLc = hdr.index("picklist")

    def _cset(rs):
        s = {_champ_key(x) for r in rs for x in (r[iBC], r[iRC]) if x}
        # PB 補的局**只有隊伍列、沒有逐選手英雄** → 這裡會是空集合，去重就退回位置式比對
        # （聯賽+日期+兩隊+局號），而 gol.gg 只抓到系列中一局時局號本來就不可靠
        # → 曾把「真正缺的那局」當成重複砍掉、留下重複的那局（2026-08-03 實例：
        #   LCK 08-01 DK vs GEN，gol.gg 標成 G1 的其實是第 2 局）。
        # 隊伍列本身有 picklist（十隻英雄），拿它補算集合就對得起來了。
        if len(s) < 8:
            for r in rs:
                s |= {_champ_key(x) for x in str(r[iPLc]).split("|") if x.strip()}
        return frozenset(s)

    # 統計值防呆（2026-08-05 全庫掃描後加）：**同陣容再戰是真的會發生的**（重賽規則同
    # draft 重打、或兩隊真的重選同十隻，全庫 13 年有 18 例），只看英雄組合會把真局當
    # 重複丟掉。同一局的鐵證是統計值也一致：時長差 >10 秒、或雙方擊殺組合不同（無序比，
    # 避免兩源藍紅顛倒誤傷）就判不同局；缺統計值的（隊伍列）從寬當同一局。
    _gstats = _mk_gstats(hdr)
    _scomp = _stats_compat

    have = {gkey(r) for r in table[1:]}
    oe_c = {}
    for k, rs in _by_game(table[1:]).items():
        cs = _cset(rs)
        if len(cs) >= 8:                       # 十個英雄齊全才拿來當識別（有缺就不夠獨特）
            oe_c.setdefault((k[0], k[1][:10], cs), []).append(rs)
    for key, v in D.items():
        rows = remap_rows([v["header"]] + v["rows"], hdr)
        keep, filled, dup = [], 0, 0
        for k, rs in _by_game(rows).items():
            cs = _cset(rs)
            cands = oe_c.get((k[0], k[1][:10], cs), []) if len(cs) >= 8 else []
            old = next((o for o in cands if _scomp(_gstats(o), _gstats(rs))), None)
            # 位置式比對（聯賽+日期+兩隊+局號+pid）只在**英雄集合不可用**時才算數。
            # 十隻英雄齊全卻對不到任何既有局＝真的是另一局，不能因為局號撞到就丟掉：
            # 來源只抓到系列中一局時局號本來就不可靠（2026-08-03 實例：LCK 08-01 DK vs GEN，
            # gol.gg 標成 G1 的其實是第 2 局，真正缺的第 1 局因局號同為 1 被誤判成重複）。
            _gk_dup = all(gkey(r) in have for r in rs) and not (len(cs) >= 8 and not old)
            if old or _gk_dup:
                dup += len(rs)
                sp = next((str(r[iS]) for r in rs if str(r[iS]).strip()), "")
                if sp and old:                 # OE 沒填賽段（盃賽常見）→ 用 wiki 的站名補上
                    for o in old:
                        if not str(o[iS]).strip():
                            o[iS] = sp; filled += 1
                continue
            keep += rs
            for r in rs:
                have.add(gkey(r))
            if len(cs) >= 8:
                oe_c.setdefault((k[0], k[1][:10], cs), []).append(rs)
        if keep:
            table = table + keep
        if not keep:
            print(f"  wiki {key}：OE 已全數收錄 → 不併入"
                  + (f"（補上賽段 {filled} 列）" if filled else "")); continue
        print(f"  wiki {key}：+{len(keep)} 列（{v.get('src','?')}；OE 已有的 {dup} 列略過"
              + (f"，其中補上賽段 {filled} 列" if filled else "") + "）")
    return table


# 人工判定的幽靈局（來源殘留的假局）：刪除該局所有列，並把同系列剩餘局依時間重編 1..n。
# ⚠ 判定用**完整時間戳前綴**不用局號——這裡跑在 fix_game_no 之前，撞號還沒重編，
# 用局號會連真局一起殺（實測 game=1 會同時吃掉 gol.gg 殘局與 PB 真局 6 列）。
# 2026-08-05 教訓：LCK 08-01 DK vs GEN 的「多一局」其實是 gol.gg 與 OE 把**同一局**
# 各收一份（局號標得不同、位置鍵對不上），第一版誤把 wiki 補的真第 1 局（00:21，
# 只有隊伍列＋BP）當幽靈砍掉。真因已在 merge_fill 用英雄組合去重根治 → 這裡清空，
# 只留機制備用；再新增條目前先確認到底哪份才是假的（比對兩局內容是否一致）。
BAD_GAMES = []


def fix_bad_games(table):
    hdr = table[0]
    try:
        iL, iD, iG = hdr.index("league"), hdr.index("date"), hdr.index("game")
        iBT, iRT = hdr.index("blue_teamname"), hdr.index("red_teamname")
    except ValueError:
        return table
    out = [hdr]
    dropped = 0
    touched = set()
    for r in table[1:]:
        hit = next((b for b in BAD_GAMES
                    if r[iL] == b[0] and str(r[iD]).startswith(b[1])
                    and {str(r[iBT]), str(r[iRT])} == {b[2], b[3]}), None)
        if hit:
            dropped += 1
            touched.add((r[iL], str(r[iD])[:10], frozenset((str(r[iBT]), str(r[iRT])))))
            continue
        out.append(r)
    if not dropped:
        return table
    # 同系列（同日同兩隊）剩餘局依 (完整時間, 原局號) 重編 1..n，
    # 不然殘局剔除後局號從 2 起跳，選邊比對用的 gi 會全部落空。
    for grp in touched:
        rows = [r for r in out[1:] if (r[iL], str(r[iD])[:10], frozenset((str(r[iBT]), str(r[iRT])))) == grp]
        seq = sorted({(str(r[iD]), str(r[iG])) for r in rows})
        num = {k: i + 1 for i, k in enumerate(seq)}
        for r in rows:
            r[iG] = num[(str(r[iD]), str(r[iG]))]
    print(f"  幽靈局剔除 {dropped} 列（{len(touched)} 個系列重編局號）")
    return out


def fix_game_no(table):
    """同一天、同兩隊出現**重複局號**時，依實際時間先後重編。

    為什麼會撞號（2026-08-03 實例）：來源只收錄系列中的一局時，它的局號本來就不可靠——
    gol.gg 對 LCK 08-01 DK vs GEN 只有第 2 局，卻標成 G1；PB 補進真正的第 1 局後兩局都叫 G1。
    前端以 (日期,局號) 分辨小局，撞號會少算一局（等於白補）。
    只動「真的撞號」的組，其他一律不碰。
    """
    hdr = table[0]
    try:
        iL, iD, iG = hdr.index("league"), hdr.index("date"), hdr.index("game")
        iBT, iRT = hdr.index("blue_teamname"), hdr.index("red_teamname")
    except ValueError:
        return table
    grp = {}
    for r in table[1:]:
        k = (r[iL], str(r[iD])[:10], frozenset((str(r[iBT]), str(r[iRT]))))
        grp.setdefault(k, {}).setdefault((str(r[iD]), str(r[iG])), []).append(r)
    n = 0
    for k, games in grp.items():
        nums = [g for _, g in games]
        if len(set(nums)) == len(nums):
            continue                                   # 沒撞號
        for i, dtg in enumerate(sorted(games, key=lambda x: x[0]), 1):
            if str(games[dtg][0][iG]) != str(i):
                n += 1
            for r in games[dtg]:
                r[iG] = i
    if n:
        print(f"  局號重編 {n} 局（同日同兩隊撞號 → 依時間先後）")
    return table


def fix_pick_side(table):
    """picklist 兩半錯邊自動矯正：格式約定「前 5＝藍方、後 5＝紅方」，但來源會出錯——
    OE 把 2026-08-01 LCK NS vs BFX G3 兩隊的 pick 欄互填（ban 欄卻是對的），picklist
    前半變成紅方英雄 → calc_po 全查無、選序整局 0（2026-08-05 使用者回報）。
    判定：前 5 跟藍方實際上場英雄對不上、但**兩半互換後兩邊都對得上** → 換回來，
    並依現行 firstPick 重算 po。只動能雙向驗證的局，對不上又換了也對不上的不碰。"""
    hdr = table[0]
    try:
        iL, iD, iG = hdr.index("league"), hdr.index("date"), hdr.index("game")
        iBT, iRT = hdr.index("blue_teamname"), hdr.index("red_teamname")
        iPid, iPL = hdr.index("participantid"), hdr.index("picklist")
        iBP, iRP = hdr.index("blue_po"), hdr.index("red_po")
        iBC, iRC = hdr.index("blue_champion"), hdr.index("red_champion")
        iBL, iRL = hdr.index("blue_Lane"), hdr.index("red_Lane")
        iFP = hdr.index("blue_firstPick")
    except ValueError:
        return table
    lane5 = lambda v: [x for x in (str(v).split("|") + [""] * 7)[1:6] if x]
    games = {}
    for r in table[1:]:
        games.setdefault((r[iL], str(r[iD]), str(r[iG]),
                          frozenset((str(r[iBT]), str(r[iRT])))), []).append(r)
    n = 0
    for rs in games.values():
        r0 = next((r for r in rs if str(r[iPid]) == "100"), None)
        if r0 is None:
            continue
        pl = [x for x in str(r0[iPL]).split("|")]
        pl = pl[1:11] if len(pl) >= 12 else [x for x in pl if x.strip()]
        if len(pl) < 10:
            continue
        bset = set(lane5(r0[iBL])) or {str(r[iBC]) for r in rs if str(r[iBC]).strip()}
        rset = set(lane5(r0[iRL])) or {str(r[iRC]) for r in rs if str(r[iRC]).strip()}
        if len(bset) < 5 or len(rset) < 5:
            continue
        if set(pl[:5]) == bset:
            continue                                   # 正常
        if not (set(pl[5:10]) == bset and set(pl[:5]) == rset):
            continue                                   # 換了也對不上 → 別亂動
        fixed = "|" + "|".join(pl[5:10] + pl[:5]) + "|"
        for r in rs:
            r[iPL] = fixed
            try:
                first = 1 if int(r[iFP]) == 1 else 0
            except (ValueError, TypeError):
                first = 0
            bp, rp = pl[5:10], pl[:5]
            if str(r[iPid]) == "100":
                r[iBP] = "|".join(str(calc_po(c, bp, True, first)) for c in lane5(r[iBL]))
                r[iRP] = "|".join(str(calc_po(c, rp, False, first)) for c in lane5(r[iRL]))
            else:
                r[iBP] = calc_po(str(r[iBC] or ""), bp, True, first)
                r[iRP] = calc_po(str(r[iRC] or ""), rp, False, first)
        n += 1
    if n:
        print(f"  picklist 錯邊矯正 {n} 局（兩半互換＋po 重算）")
    return table


def fix_foreign_bp(table):
    """整組 BP 是別場比賽的 → 清空。判定：picklist 十隻齊、兩邊上場英雄也齊，但**怎麼換邊
    都對不上**（fix_pick_side 的雙向驗證都失敗）＝補檔來源把別場的 BP 接到這局
    （2021 LJL/PCS、2022 VCS/LCO/TCL 共 7 局，picklist 跟上場英雄完全無交集，
    有的還是同日另一場的陣容；2026-08-05 全庫掃描發現）。pick 是外來的，同組抓進來的
    ban 同樣不可信 → banlist／picklist／po 整組清空，前端會畫問號（＝來源沒收錄），
    比顯示錯的資料誠實。上場英雄（lane）是主資料自己的，不動。"""
    hdr = table[0]
    try:
        iL, iD, iG = hdr.index("league"), hdr.index("date"), hdr.index("game")
        iBT, iRT = hdr.index("blue_teamname"), hdr.index("red_teamname")
        iPid, iPL = hdr.index("participantid"), hdr.index("picklist")
        iBP, iRP = hdr.index("blue_po"), hdr.index("red_po")
        iBL, iRL = hdr.index("blue_Lane"), hdr.index("red_Lane")
        iBan = hdr.index("banlist")
        iBanB, iBanR = hdr.index("blue_banlist"), hdr.index("red_banlist")
    except ValueError:
        return table
    lane5 = lambda v: [x for x in (str(v).split("|") + [""] * 7)[1:6] if x]
    games = {}
    for r in table[1:]:
        games.setdefault((r[iL], str(r[iD]), str(r[iG]),
                          frozenset((str(r[iBT]), str(r[iRT])))), []).append(r)
    n = 0
    for rs in games.values():
        r0 = next((r for r in rs if str(r[iPid]) == "100"), None)
        if r0 is None:
            continue
        pl = [x for x in str(r0[iPL]).split("|")]
        pl = pl[1:11] if len(pl) >= 12 else [x for x in pl if x.strip()]
        bset, rset = set(lane5(r0[iBL])), set(lane5(r0[iRL]))
        if len(pl) < 10 or len(bset) < 5 or len(rset) < 5:
            continue
        if set(pl[:5]) == bset or set(pl[5:10]) == bset:
            continue                                   # 正向或換邊能對上 → 不是外來的
        for r in rs:
            r[iPL] = "||"
            r[iBan] = "||"
            r[iBanB] = "||"
            r[iBanR] = "||"
            r[iBP] = "0|0|0|0|0" if str(r[iPid]) == "100" else 0
            r[iRP] = "0|0|0|0|0" if str(r[iPid]) == "100" else 0
        n += 1
    if n:
        print(f"  外來 BP 清空 {n} 局（picklist 與上場英雄無交集）")
    return table


def fix_teamrow_side_wiki(table, year):
    """MH 文字版補的「只有隊伍列」的局，藍紅方是猜的（T1 當藍方）——文字版沒有藍紅欄、
    又沒有每邊英雄可對齊（2026-08-01 DK vs GEN G1：我們記 DK 藍方、wiki VODs 表記 GEN 藍方，
    選邊/先選欄整組掛在錯的隊上）。VODs 表（side_sel.js）有明確 Blue/Red 但寫縮寫 →
    先用同賽事頁「縮寫、全名都齊」的其他局解出縮寫→全名對照（縮寫的全名＝它每一局都
    同時出現的那個），再把對調確定的局整列藍紅欄互換（含 banlist/picklist 兩半與 result）。
    只動 2026+、只動全部列都是隊伍列且無分路資料的局；對照解不出來的不碰。"""
    if int(year) < 2026:
        return table
    sp = os.path.join(HERE, "side_sel.js")
    if not os.path.exists(sp):
        return table
    try:
        recs = json.loads(open(sp, encoding="utf-8").read().split("=", 1)[1].strip().rstrip(";"))
    except Exception:
        return table
    norm = lambda s: re.sub(r"cn$", "", re.sub(r"[^a-z0-9]", "", re.sub(r"\([^)]*\)", "", str(s or "")).lower()))
    # 縮寫→全名（每個賽事頁各自解）：縮寫 X 在該頁每局的 (t1,t2) 裡，恆常同場的全名就是它自己
    from collections import Counter
    co = {}
    for r in recs:
        for ab in (r.get("blue"), r.get("red")):
            if not ab:
                continue
            c = co.setdefault((r.get("ov"), str(ab)), Counter())
            c[norm(r.get("t1"))] += 1
            c[norm(r.get("t2"))] += 1
    ab_full = {}
    for k, c in co.items():
        top = c.most_common(2)
        if top and (len(top) == 1 or top[0][1] > top[1][1]):
            ab_full[k] = top[0][0]
    idx = {}
    for r in recs:
        # 只用有選邊的紀錄（2026-10-18 起 side_sel 也收沒選邊但有 VOD 的局，這裡維持原本的範圍不擴大）
        if r.get("blue") and r.get("red") and r.get("ss"):
            key = (str(r.get("d"))[:10], "|".join(sorted([norm(r.get("t1")), norm(r.get("t2"))])), str(r.get("gi") or ""))
            idx[key] = r
    hdr = table[0]
    iL, iD, iG = hdr.index("league"), hdr.index("date"), hdr.index("game")
    iBT, iRT = hdr.index("blue_teamname"), hdr.index("red_teamname")
    iPid, iBL = hdr.index("participantid"), hdr.index("blue_Lane")
    iRes = hdr.index("result")
    iBanM, iPkM = hdr.index("banlist"), hdr.index("picklist")
    pairs = [(i, hdr.index("red" + h[4:])) for i, h in enumerate(hdr)
             if h.startswith("blue_") and ("red" + h[4:]) in hdr]
    lane_empty = lambda v: not [x for x in str(v).split("|") if x.strip()]
    games = {}
    for r in table[1:]:
        games.setdefault((r[iL], str(r[iD]), str(r[iG]),
                          frozenset((str(r[iBT]), str(r[iRT])))), []).append(r)
    n = 0
    for rs in games.values():
        if not all(str(r[iPid]) == "100" and lane_empty(r[iBL]) for r in rs):
            continue
        r0 = rs[0]
        rec = idx.get((str(r0[iD])[:10], "|".join(sorted([norm(r0[iBT]), norm(r0[iRT])])), str(r0[iG])))
        if not rec:
            continue
        wb = ab_full.get((rec.get("ov"), str(rec.get("blue"))))
        if not wb:
            continue
        if wb == norm(r0[iBT]):
            continue                                   # 方向一致
        if wb != norm(r0[iRT]):
            continue                                   # 對照對不上任一隊 → 不動
        half = lambda v: ([x for x in str(v).split("|")][1:11] if len(str(v).split("|")) >= 12
                          else [x for x in str(v).split("|") if x.strip()])
        for r in rs:
            for a, b in pairs:
                r[a], r[b] = r[b], r[a]
            for col in (iBanM, iPkM):                  # 合併字串的前後半也是藍前紅後 → 跟著換
                p = half(r[col])
                if len(p) >= 10:
                    r[col] = "|" + "|".join(p[5:10] + p[:5]) + "|"
            try:
                r[iRes] = 2 if int(r[iRes]) == 1 else 1
            except (ValueError, TypeError):
                pass
        n += 1
    if n:
        print(f"  隊伍列藍紅方依 wiki 校正 {n} 局（整列對調）")
    return table


PB_REFRESH_GRACE_D = 3   # 對不上的局：PB 頁快取早於「那局日期＋N 天」才重抓（見 fix_draft_wiki）


def fix_draft_wiki(table, year):
    """選序殘缺的局用 Leaguepedia「Picks and Bans」頁整組修回（2026-08-05 使用者回報）。

    實例：LPL 07-24 JDG vs WE G3——OE 的 picklist 只有 9 隻且藍紅混雜、po 三個 0，
    前端選序模式整局標「缺場」；wiki PB 頁卻有完整記錄。另有 LEC／KeSPA／EWCQ 數局
    ban 少一「槽」（哪一手沒禁的位置資訊掉了）。

    判定「殘缺」一律看**槽位**不看隻數：空槽＝真的放棄禁用（wiki 寫 None），不算殘缺——
    pick 槽 ≠10 或有空槽、任一邊 ban 槽 ≠5、po 十值含 0，才算。
    修法：pb_of() 以「整局十隻上場英雄」對回 PB 頁真實順序（兩邊都吻合才用，
    對不上寧可不動），picklist／兩邊 banlist（保留空槽）／firstPick（T1＝先選方）
    整組重寫＋po 重算。ban 的英雄未必上過場 → 顯示名用全表出現過的正名反查。
    只動 2026 起：老年份 3 禁年代 ban<5 是常態，逐年展開要先各自查證。
    PB 頁有磁碟快取，修不到的局每次更新重試也不會重抓網路——**除非快取比那局還舊**：
    2026-09-16 #131 LCS 2026-08-16 G2 每班「對不到十隻」，實情是 Summer Season 的 PB 頁快取寫於 08-09
    （24 局），現況頁 64 局、那局在上面、ban 5+4 對得起來。快取一存在就永遠不重抓 ⇒ 快取寫入之後才打的
    殘缺局（進行中的賽段每一局都是）永遠修不到，「下次更新會再試」其實是讀同一份舊快取。
    現在對不上時，若快取 mtime 早於「那局日期＋PB_REFRESH_GRACE_D 天」且不是這一趟才抓的 ⇒ 該頁強制重抓
    一次（每頁每趟最多一次、只試一次不退避）；抓失敗／回來沒有表 ⇒ 沿用快取那份。重抓後 mtime＝現在，
    所以那局打完未滿寬限期的班次每班仍會重抓一次（wiki 常晚一兩天才補 PB 頁），快取寫入時間一過
    「那局＋寬限」就不再觸發 ⇒ 真的修不到的局，每頁最多多花「寬限期內的班次數」個請求（3 天 ≈ 6 班）。
    """
    if int(year) < 2026:
        return table
    hdr = table[0]
    try:
        iL, iSp, iD, iG = hdr.index("league"), hdr.index("split"), hdr.index("date"), hdr.index("game")
        iBT, iRT = hdr.index("blue_teamname"), hdr.index("red_teamname")
        iPid, iPL = hdr.index("participantid"), hdr.index("picklist")
        iBP, iRP = hdr.index("blue_po"), hdr.index("red_po")
        iBan = hdr.index("banlist")
        iBB, iRB = hdr.index("blue_banlist"), hdr.index("red_banlist")
        iBC, iRC = hdr.index("blue_champion"), hdr.index("red_champion")
        iBL, iRL = hdr.index("blue_Lane"), hdr.index("red_Lane")
        iFB, iFR = hdr.index("blue_firstPick"), hdr.index("red_firstPick")
    except ValueError:
        return table
    slots = lambda v: str(v or "").split("|")[1:-1]
    games = {}
    for r in table[1:]:
        games.setdefault((r[iL], str(r[iSp]), str(r[iD]), str(r[iG]),
                          frozenset((str(r[iBT]), str(r[iRT])))), []).append(r)
    broken = []
    for k, rs in games.items():
        r0 = next((r for r in rs if str(r[iPid]) == "100"), None)
        if r0 is None:
            continue
        pk, bb, rb = slots(r0[iPL]), slots(r0[iBB]), slots(r0[iRB])
        # 整局沒 BP 的也收（2026-08-06 使用者回報：KeSPA 08-04 匯入模擬BP 是空的）——
        # 原本讓給 gol.gg 補檔（merge_patch），但最新的比賽 gol.gg 往往還沒上，wiki PB 頁卻已經有了。
        # 下面用「整局十隻上場英雄」對回 PB 頁，對不上就不動，所以多收這一類不會誤填。
        po = str(r0[iBP]).split("|") + str(r0[iRP]).split("|")
        if (len(pk) == 10 and all(x.strip() for x in pk)
                and len(bb) == 5 and len(rb) == 5 and "0" not in po):
            continue                               # 槽位齊全 → 不是殘缺
        blue5 = [str(r[iBC]) for r in rs if str(r[iPid]) in ("1", "2", "3", "4", "5")]
        red5 = [str(r[iRC]) for r in rs if str(r[iPid]) in ("1", "2", "3", "4", "5")]
        if len([c for c in blue5 if c.strip()]) < 5 or len([c for c in red5 if c.strip()]) < 5:
            continue                               # 隊伍列局沒有十隻可對，pb_of 無從精準比對
        broken.append((k, rs, blue5, red5, any(x.strip() for x in pk + bb + rb)))
    if not broken:
        return table
    try:
        import fetch_wiki_mh as MH
        W = json.loads(io.open(os.path.join(HERE, "wiki_links.js"), encoding="utf-8")
                       .read().split("=", 1)[1].rstrip().rstrip(";"))
    except Exception as e:
        print(f"  ⚠ 選序修補略過（wiki 模組／連結載入失敗：{e}）")
        return table
    nk = MH.pbn
    disp = {}                                      # 正名反查：ban 的英雄未必在這局上過場
    for r in table[1:]:
        for v in (r[iBC], r[iRC]):
            if str(v or "").strip():
                disp.setdefault(nk(v), str(v))
        for v in slots(r[iBan]):
            if v.strip():
                disp.setdefault(nk(v), v)
    pbs, n, refreshed = {}, 0, set()
    for (lg, sp, d, g, _t), rs, blue5, red5, _had in broken:
        ov = (W.get(str(year), {}).get(str(lg), {}) or {}).get(sp)
        if not ov:
            print(f"  ⚠ 選序修補：{lg} {sp or '(無賽段)'} 查無 wiki 頁名 → 跳過"); continue
        if ov not in pbs:
            if MH.pb_cache_mtime(ov) is None:
                refreshed.add(ov)                  # 沒有快取 ⇒ 這一趟本來就打網路抓現況，不必再強制重抓
            pbs[ov] = MH.pb_orders(ov)
        od = MH.pb_of(pbs[ov], blue5, red5)
        if not od and ov not in refreshed:
            m = MH.pb_cache_mtime(ov)
            try:
                gd = datetime.strptime(str(d)[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()
            except ValueError:
                gd = None
            if m is not None and gd is not None and m < gd + PB_REFRESH_GRACE_D * 86400:
                refreshed.add(ov)
                old = pbs[ov]
                fresh = MH.pb_orders(ov, force=True, tries=1)
                if len(fresh) >= len(old):
                    pbs[ov] = fresh
                print(f"  選序修補：{lg} {str(d)[:10]} G{g} 對不上、PB 頁快取寫於 "
                      f"{datetime.fromtimestamp(m).strftime('%m-%d %H:%M')}（早於這局＋{PB_REFRESH_GRACE_D} 天）"
                      f"→ 重抓一次：{len(old)} → {len(fresh)} 局" + ("" if pbs[ov] is fresh else "（沒抓成，沿用快取）"))
                od = MH.pb_of(pbs[ov], blue5, red5)
        if not od:
            # 只有「原本有部分 BP」才值得警告；整局沒 BP 的多半是剛打完、wiki 也還沒收錄（下次更新會再試）
            if _had:
                print(f"  ⚠ 選序修補：{lg} {str(d)[:10]} G{g} 在 PB 頁對不到十隻 → 不動")
            continue
        mp = dict(disp); mp.update({nk(c): str(c) for c in blue5 + red5 if str(c).strip()})
        name = lambda c: "" if str(c).strip().lower() in ("", "none") else mp.get(nk(c), str(c))
        bp5, rp5 = [name(c) for c in od[0]], [name(c) for c in od[1]]
        bb5, rb5 = [name(c) for c in od[2]], [name(c) for c in od[3]]
        first = 1 if od[4] else 0
        pl_new = "|" + "|".join(bp5 + rp5) + "|"
        lane5 = lambda v: [x for x in (str(v).split("|") + [""] * 7)[1:6] if x]
        for r in rs:
            r[iPL] = pl_new
            r[iBB] = "|" + "|".join(bb5) + "|"
            r[iRB] = "|" + "|".join(rb5) + "|"
            r[iBan] = "|" + "|".join([c for c in bb5 + rb5 if c]) + "|"   # 合併欄慣例：空槽不進
            r[iFB], r[iFR] = str(first), str(1 - first)
            if str(r[iPid]) == "100":
                r[iBP] = "|".join(str(calc_po(c, bp5, True, first)) for c in lane5(r[iBL]))
                r[iRP] = "|".join(str(calc_po(c, rp5, False, first)) for c in lane5(r[iRL]))
            else:
                r[iBP] = calc_po(str(r[iBC] or ""), bp5, True, first)
                r[iRP] = calc_po(str(r[iRC] or ""), rp5, False, first)
        n += 1
        print(f"  選序修補：{lg} {str(d)[:10]} G{g} ← wiki PB（ban {sum(1 for x in bb5 if x)}+{sum(1 for x in rb5 if x)}、先選={'藍' if first else '紅'}方）")
    if n:
        print(f"  選序殘缺修補 {n} 局（wiki Picks and Bans 頁）")
    return table


def fix_po_missing(table):
    """po 全 0 但 picklist 十隻齊的列，收尾補算——前面的修復都有各自的觸發條件
    （fix_firstpick 只碰空 firstPick、fix_firstpick_wiki 只碰 wiki 不同意的），有 picklist
    卻沒人算 po 的局會漏下來（2026 實測 8 局＋DK vs GEN G1；2026-08-05 使用者回報）。
    有分路資料→照路線序算（跟主流程一致）；沒有→按選角手順算（前端會退回選角序顯示，
    前 5 藍後 5 紅，兩邊對齊）。"""
    hdr = table[0]
    try:
        iPid, iPL = hdr.index("participantid"), hdr.index("picklist")
        iBP, iRP = hdr.index("blue_po"), hdr.index("red_po")
        iBL, iRL = hdr.index("blue_Lane"), hdr.index("red_Lane")
        iBC, iRC = hdr.index("blue_champion"), hdr.index("red_champion")
        iFP = hdr.index("blue_firstPick")
    except ValueError:
        return table
    lane5 = lambda v: [x for x in (str(v).split("|") + [""] * 7)[1:6] if x]
    n = 0
    for r in table[1:]:
        if str(r[iBP]).replace("|", "").replace("0", "").strip():
            continue                                   # 已有 po 就不動
        pl = [x for x in str(r[iPL]).split("|")]
        pl = pl[1:11] if len(pl) >= 12 else [x for x in pl if x.strip()]
        if len(pl) < 10:
            continue
        try:
            first = 1 if int(r[iFP]) == 1 else 0
        except (ValueError, TypeError):
            first = 0
        bp, rp = pl[:5], pl[5:10]
        if str(r[iPid]) == "100":
            bl, rl = lane5(r[iBL]), lane5(r[iRL])
            r[iBP] = "|".join(str(calc_po(c, bp, True, first)) for c in (bl if len(bl) >= 5 else bp))
            r[iRP] = "|".join(str(calc_po(c, rp, False, first)) for c in (rl if len(rl) >= 5 else rp))
        else:
            if not str(r[iBC] or "").strip() and not str(r[iRC] or "").strip():
                continue
            r[iBP] = calc_po(str(r[iBC] or ""), bp, True, first)
            r[iRP] = calc_po(str(r[iRC] or ""), rp, False, first)
        n += 1
    if n:
        print(f"  po 缺值補算 {n} 列（有分路照路線序、無分路照選角序）")
    return table


def fix_firstpick(table):
    """收尾：補上仍為空的 firstPick，並依它把 po 重算一遍。

    為什麼還會有空的（2026-08-02）：補充來源（wikifill_／fill_ JSON）存的是**已經 process 過
    的列**，改了推導邏輯不會自動生效，要重跑該來源才會。但有些賽段的 Leaguepedia 賽事名
    已不可考（孤兒 key，2013 GPL 春夏／TESL、各區錦標賽等 427 局），根本無從重生 → 在這裡收尾。

    空字串在 calc_po 是 int("") 例外 → first=0 → **藍方整批被當成後選方，順位左右對調**，
    而且完全不會報錯。**2025 以前藍方固定先選**（使用者定案 2026-08-02），所以補藍方是正解；
    2026 起先選與藍紅脫鉤，真值只能來自來源，補不了的只好沿用藍方。
    po 必須跟著重算，否則 firstPick 補對了、po 還是照 first=0 算出來的（兩者互相矛盾）。
    """
    hdr = table[0]
    try:
        iFP, iRFP = hdr.index("blue_firstPick"), hdr.index("red_firstPick")
        iPid, iPL = hdr.index("participantid"), hdr.index("picklist")
        iBP, iRP = hdr.index("blue_po"), hdr.index("red_po")
        iBC, iRC = hdr.index("blue_champion"), hdr.index("red_champion")
        iBL, iRL = hdr.index("blue_Lane"), hdr.index("red_Lane")
    except ValueError:
        return table
    # 隊伍列(pid=100)的 po 是「|」串起來的**路線序**五個值 → 要用 blue_Lane 的路線序英雄去算，
    # 不能拿 picklist（選角序）當來源，順序會整組錯位。
    lane5 = lambda v: (str(v).split("|") + [""] * 7)[1:6]
    n = 0
    for r in table[1:]:
        if str(r[iFP]).strip():
            continue
        r[iFP], r[iRFP] = "1", "0"          # 藍方先選
        n += 1
        pl = [x for x in str(r[iPL]).split("|")]      # "|藍5|紅5|" → 去頭尾空元素
        pl = pl[1:11] if len(pl) >= 12 else [x for x in pl if x.strip()]
        if len(pl) < 10:
            continue
        bp, rp = pl[:5], pl[5:10]
        if str(r[iPid]) == "100":
            r[iBP] = "|".join(str(calc_po(c, bp, True, 1)) for c in lane5(r[iBL]))
            r[iRP] = "|".join(str(calc_po(c, rp, False, 1)) for c in lane5(r[iRL]))
        else:
            r[iBP] = calc_po(r[iBC] or "", bp, True, 1)
            r[iRP] = calc_po(r[iRC] or "", rp, False, 1)
    if n:
        print(f"  firstPick 收尾補值 {n} 列（藍方先選＋重算 po）")
    return table


def fix_firstpick_wiki(table, year):
    """2026 起：以 wiki「VODs & Match Links」的 Pick Sel 顏色（side_sel.js 的 pc）校正
    blue_firstPick／red_firstPick，並把 po 重算。

    為什麼需要（2026-08-03 使用者抓包 LGD）：OE 沒給 firstPick 的局，fix_firstpick 一律
    補「藍方先選」，但 2026 新制先選與藍紅脫鉤——實測 35 局與 wiki 官方紀錄相反
    （LPL 20／EWC 6／LCK 2…），而 po 就是照錯的先選方算的。前端已在顯示層以 wiki 覆寫
    先選/後選標籤，這裡把資料本體連 po 一起修，兩邊才不會互相矛盾（選擇欄寫後選、
    金字順位卻是先選那組）。

    對齊鍵與前端 ssRec 同一套：日期(前10碼)＋兩隊全名正規化(去括號註記/去非英數/去 CN 尾綴)
    排序＋局號。握選序權的隊＝選邊權(ss)的對面；pc=1 它先選、pc=2 它後選。
    """
    if int(year) < 2026:
        return table
    sp = os.path.join(HERE, "side_sel.js")
    if not os.path.exists(sp):
        return table
    try:
        recs = json.loads(open(sp, encoding="utf-8").read().split("=", 1)[1].strip().rstrip(";"))
    except Exception as e:
        print(f"  ⚠ side_sel.js 讀取失敗（{type(e).__name__}）→ 跳過 firstPick 校正")
        return table
    norm = lambda s: re.sub(r"cn$", "", re.sub(r"[^a-z0-9]", "", re.sub(r"\([^)]*\)", "", str(s or "")).lower()))
    truth = {}
    for r in recs:
        if r.get("ss") not in ("b", "r") or r.get("pc") not in (1, 2):
            continue
        pk_blue = r["ss"] == "r"                       # 選邊權在紅 → 選序權在藍
        first_blue = pk_blue == (r["pc"] == 1)         # 選序那隊 pc=1 先選／pc=2 後選
        key = (str(r.get("d"))[:10], "|".join(sorted([norm(r.get("t1")), norm(r.get("t2"))])), str(r.get("gi") or ""))
        truth[key] = "1" if first_blue else "0"
    if not truth:
        return table
    hdr = table[0]
    try:
        iFP, iRFP = hdr.index("blue_firstPick"), hdr.index("red_firstPick")
        iPid, iPL = hdr.index("participantid"), hdr.index("picklist")
        iBP, iRP = hdr.index("blue_po"), hdr.index("red_po")
        iBC, iRC = hdr.index("blue_champion"), hdr.index("red_champion")
        iBL, iRL = hdr.index("blue_Lane"), hdr.index("red_Lane")
        iBT, iRT = hdr.index("blue_teamname"), hdr.index("red_teamname")
        iD, iG = hdr.index("date"), hdr.index("game")
    except ValueError:
        return table
    lane5 = lambda v: (str(v).split("|") + [""] * 7)[1:6]
    n = 0
    for r in table[1:]:
        key = (str(r[iD])[:10], "|".join(sorted([norm(r[iBT]), norm(r[iRT])])), str(r[iG]).strip())
        fb = truth.get(key)
        if fb is None:
            continue
        cur = "1" if str(r[iFP]).strip() in ("1", "1.0") else "0"
        if cur == fb:
            continue
        r[iFP], r[iRFP] = fb, ("0" if fb == "1" else "1")
        first = 1 if fb == "1" else 0
        pl = [x for x in str(r[iPL]).split("|")]
        pl = pl[1:11] if len(pl) >= 12 else [x for x in pl if x.strip()]
        n += 1
        if len(pl) < 10:
            continue
        bp, rp = pl[:5], pl[5:10]
        if str(r[iPid]) == "100":
            r[iBP] = "|".join(str(calc_po(c, bp, True, first)) for c in lane5(r[iBL]))
            r[iRP] = "|".join(str(calc_po(c, rp, False, first)) for c in lane5(r[iRL]))
        else:
            r[iBP] = calc_po(r[iBC] or "", bp, True, first)
            r[iRP] = calc_po(r[iRC] or "", rp, False, first)
    if n:
        print(f"  firstPick 依 wiki 校正 {n} 列（含 po 重算）")
    return table


def unify_players(table):
    """選手 ID 大小寫統一（PLAYER_ALIAS）。

    必須排在 merge_fill／merge_wiki／merge_patch **之後**：那些補充來源存的是「process() 之後的列」，
    直接併進 table，不會經過 process() 裡那次正規化 → 只改 process() 的話，wiki 補回來的
    watch/San 之類仍會跟 OE 的 Watch/san 拆成兩份生涯（2026-07-31 實測）。
    """
    if not table or not PLAYER_ALIAS:
        return table
    ix = {n: i for i, n in enumerate(table[0])}
    cols = [ix[c] for c in ("blue_playername", "red_playername") if c in ix]
    if not cols:
        return table
    n = 0
    for r in table[1:]:
        for c in cols:
            v = str(r[c] or "").strip()
            t = PLAYER_ALIAS.get(v.casefold())
            if t and t != v:
                r[c] = t; n += 1
    if n:
        print(f"  選手 ID 大小寫統一：{n} 處")
    return table


def merge_patch(year, table):
    """併入 csv_cache/patch_{年}.json：OE 有這局、但某些欄位是空的（如 07-28 KeSPA BRO vs DNS 的 BP）
    → 由 scripts/fetch_bp_fill.py 從 gol.gg 補。**只填空欄位**，OE 已有值的一律不動（以 OE 為準）。
    OE 之後自己補上 → 該欄不再是空的，修補自然失效。"""
    p = os.path.join(CACHE_DIR, f"patch_{year}.json")
    if not os.path.exists(p):
        return table
    try:
        with open(p, encoding="utf-8") as f:
            P = json.load(f)
    except Exception as e:
        print(f"  ⚠ 修補資料讀取失敗（略過）：{e}")
        return table
    if not P:
        return table
    hdr = table[0]
    iL, iD = hdr.index("league"), hdr.index("date")
    iG = hdr.index("game")
    iBT, iRT = hdr.index("blue_teamname"), hdr.index("red_teamname")
    key = lambda r: "|".join([str(r[iL]), str(r[iD])[:10], str(r[iBT]), str(r[iRT]), str(r[iG])])
    used, filled = set(), 0
    for r in table[1:]:
        pv = P.get(key(r))
        if not pv:
            continue
        for col, val in pv.items():
            if col not in hdr or not val:
                continue
            j = hdr.index(col)
            if str(r[j] or "").strip(" |") == "":     # 只填空的
                r[j] = val; filled += 1
        used.add(key(r))
    if filled:
        print(f"  修補 {len(used)} 局／{filled} 欄（gol.gg；只填 OE 空著的欄位）")
    return table


def merge_stats(year, table):
    """併入 csv_cache/wikistats_{年}.json（scripts/fetch_wiki_stats.py 由 Leaguepedia
    Cargo 表 ScoreboardPlayers 產生）：**這局 OE／wiki 都有，但逐選手數據是空的**。

    為什麼需要：2013~2016 老賽季靠 merge_wiki 從 MatchHistoryGame 文字版補進來，
    那個來源只有選手與英雄，沒有 K/D/A、CS、金錢 → 這些欄位全空
    （實測空值率 2013 100%／2014 55%／2015 40%／2016 7%）。

    與 merge_patch 相同鐵則：**只填空欄位**，已有值的一律不動。
    配對（2026-09-17 精進迴圈 #175 起，**不含開賽時分**，見 `stats_pick`）：
    B 日+局號+選手+英雄 → C 日+選手+英雄 → C1 C 的前後一天；每一步都要 wiki 那邊唯一，歧義不填（寧缺勿錯）。
    舊版鍵含「開賽時間到分鐘」，80fabac2（07-31 系列賽時間重算）把 MH 來源局改成合成時間後整批對不上
    ⇒ 2013～2016 約 3.4 萬格 K/D/A 從 08-01 起靜靜變空、46 天沒人發現；所以現在不論有沒有補到都印一行，
    「kills 空著卻一格都沒對上」印 ⚠。wikistats 檔是舊格式（沒有 `_v: 2`）⇒ 印 ⚠ 並略過，不再靜默。"""
    import html as _html
    p = os.path.join(CACHE_DIR, f"wikistats_{year}.json")
    if not os.path.exists(p):
        return table
    try:
        with open(p, encoding="utf-8") as f:
            S = json.load(f)
    except Exception as e:
        print(f"  ⚠ 逐選手數據讀取失敗（略過）：{e}")
        return table
    if not S:
        return table
    if S.get("_v") != 2:
        print(f"  ⚠ wikistats_{year}.json 是舊格式（配對鍵含開賽時分，時間重算後對不上）→ 略過；"
              f"先跑 python scripts/fetch_wiki_stats.py --years {year}")
        return table
    hdr = table[0]
    ix = {n: i for i, n in enumerate(hdr)}
    iD, iG = ix.get("date"), ix.get("game")
    if iD is None or iG is None:
        return table
    _n = lambda s: re.sub(r"[^a-z0-9]", "", _html.unescape(str(s or "")).lower())
    filled = collections.Counter()
    how_n = collections.Counter()
    need = need_hit = 0
    for r in table[1:]:
        day, gm = str(r[iD])[:10], str(r[iG] or "").strip()
        for pre in ("blue", "red"):
            ip, ic = ix.get(pre + "_playername"), ix.get(pre + "_champion")
            if ip is None or ic is None:
                continue
            nm = _n(r[ip])
            if not nm:
                continue
            ik = ix.get(pre + "_kills")
            empty_k = ik is not None and str(r[ik] or "").strip() == ""
            how, v = stats_pick(S, day, gm, nm, _n(r[ic]))
            how_n[how] += 1
            need += empty_k
            if v is None:
                continue
            need_hit += empty_k
            for col, val in v.items():
                if not val:
                    continue
                # patch 是整列共用欄（非 blue_/red_）：wiki 早年賽事常沒填版本
                j = ix.get("patch") if col == "patch" else ix.get(f"{pre}_{col}")
                if j is None:
                    continue
                if str(r[j] or "").strip() == "":        # 只填空的
                    r[j] = val
                    filled[col] += 1
    tot = sum(filled.values())
    print(f"  逐選手數據（不含時分配對）：B {how_n['B']}／C {how_n['C']}／C1 {how_n['C1']}"
          f"／歧義不填 {how_n['歧義']}／沒有 {how_n['沒有']}；kills 空著 {need} 人次、對上 {need_hit}"
          f"／補 {tot} 欄" + ("：" + "、".join(f"{k} {v}" for k, v in filled.most_common()) if tot else ""))
    if need and not need_hit:
        print(f"  ⚠ kills 空著 {need} 人次卻一個都沒對上 wikistats_{year}.json——配對鍵可能又壞了")
    return table


def stats_pick(S, day, gm, nm, ch):
    """merge_stats 的配對：回 (方式, 數據 dict 或 None)，方式 ∈ B／C／C1／歧義／沒有。

    S 的值：dict＝wiki 只有這一局；整數＝不只一局（歧義）。鍵格式見 fetch_wiki_stats.py 檔頭。
    B 帶局號也帶英雄（舊主鍵不驗英雄，局號顛倒會配到同一天另一局）；B／C 任一步見到歧義就停，
    不往 C1 找（同一天就分不清了，隔天更不可能分得清）。C1 查前後一天、兩天合起來恰好一局才算
    （跨天的系列賽／UTC 與我們日期差一天）。"""
    import datetime as _dt
    b = S.get("|".join(("D", day, gm, nm, ch)))
    if isinstance(b, dict):
        return "B", b
    c = S.get("|".join(("D", day, "*", nm, ch)))
    if isinstance(c, dict):
        return "C", c
    if b is not None or c is not None:
        return "歧義", None
    try:
        dd = _dt.date.fromisoformat(day)
    except ValueError:
        return "沒有", None
    hit, n = None, 0
    for off in (-1, 1):
        x = S.get("|".join(("D", (dd + _dt.timedelta(days=off)).isoformat(), "*", nm, ch)))
        if isinstance(x, dict):
            hit, n = x, n + 1
        elif x is not None:
            n += int(x)
    if n == 1:
        return "C1", hit
    return ("歧義" if n else "沒有"), None


def fill_cup_split(year, table):
    """分站盃賽（IEM）OE 沒填賽段 → 用同一份資料裡已標好賽段的比賽日期範圍回填。

    merge_wiki 會逐局比對補一輪，但兩邊隊名寫法不同的對不上（wiki 寫 GE Tigers、
    OE 寫 ROX Tigers），那些列的賽段還是空的。各站的舉辦日期本來就不重疊，
    用日期落點判斷是安全的。（使用者要求 2026-08-01：IEM 每站站名都要標清楚）
    """
    hdr = table[0]
    iL, iS, iD = hdr.index("league"), hdr.index("split"), hdr.index("date")
    rng = {}
    for r in table[1:]:
        sp = str(r[iS] or "").strip()
        if r[iL] != "IEM" or not sp:
            continue
        d = str(r[iD])[:10]
        a = rng.get(sp)
        rng[sp] = (min(a[0], d), max(a[1], d)) if a else (d, d)
    if not rng:
        return table

    def _shift(d, k):                          # 日期前後挪一天（不引 datetime，字串夠用）
        import datetime as _dt
        try:
            return (_dt.date(*map(int, d.split("-"))) + _dt.timedelta(days=k)).isoformat()
        except Exception:
            return d

    # 範圍前後各放寬一天：OE 用 UTC、Leaguepedia 用當地日期，跨日的決賽會差一天
    #（IEM Oakland 2016 決賽 wiki 記 11-20、OE 記 11-21）
    rng = {sp: (_shift(a, -1), _shift(b, 1)) for sp, (a, b) in rng.items()}
    n = 0
    for r in table[1:]:
        if r[iL] != "IEM" or str(r[iS] or "").strip():
            continue
        d = str(r[iD])[:10]
        for sp, (a, b) in rng.items():
            if a <= d <= b:
                r[iS] = sp
                n += 1
                break
    if n:
        print(f"  IEM 賽段依日期回填 {n} 列")
    return table


def merge_patch_release(year, table):
    """用官方改版日期補空的 patch 欄（csv_cache/patch_release.json，
    由 scripts/fetch_patch_release.py 從 LoL wiki 的版本頁抓）。

    為什麼需要：早年 wiki 來源（MatchHistoryGame／Picks and Bans）都沒有版本欄，
    OE 對 2013~2015 本身也大量空缺（實測 2013 有 89%、2014 58%、2015 35% 的場次
    沒有版本號）。使用者定案 2026-07-31：**用改版日期回推**——比賽日期落在哪兩個
    改版之間，就算哪一版。

    只填空的，OE／wiki 已有的值一律不動。註：職業賽常鎖舊版，回推值與實際開打
    版本可能差一版（2013-07-19 那批回推是 3.9，同期 LPL 實際還在打 3.8），
    這是使用者選定的取捨。"""
    p = os.path.join(CACHE_DIR, "patch_release.json")
    if not os.path.exists(p):
        return table
    try:
        REL = json.load(open(p, encoding="utf-8"))
    except Exception as e:
        print(f"  ⚠ 改版日期表讀取失敗（版本欄留空）：{e}")
        return table
    if not REL:
        return table
    rel = sorted(((d, k) for k, d in REL.items() if d), reverse=True)   # 新→舊
    hdr = table[0]
    ix = {n: i for i, n in enumerate(hdr)}
    ip, idt = ix.get("patch"), ix.get("date")
    if ip is None or idt is None:
        return table
    n = 0
    for r in table[1:]:
        if str(r[ip] or "").strip():
            continue
        d = str(r[idt])[:10]
        for rd, k in rel:
            if rd <= d:
                r[ip] = k
                n += 1
                break
    if n:
        print(f"  版本補值 {n} 列（依官方改版日期）")
    return table


def merge_fill(year, table):
    """併入 csv_cache/fill_{年}.json：OE 尚未收錄的賽段補充資料（scripts/fetch_fill.py 由 gol.gg 產生）。

    使用者定案：**OE 有更新後就不再用補充資料**。這裡是第二道閘門——逐局比對，
    同一局（聯賽+賽段+日期+兩隊+局號）只要 OE 有，補充版一律丟掉；整段被 OE 追上時補充資料自然全數落空。
    （第一道在 fetch_fill.py：OE 局數追上就連抓都不抓。）
    """
    p = os.path.join(CACHE_DIR, f"fill_{year}.json")
    if not os.path.exists(p):
        return table
    try:
        with open(p, encoding="utf-8") as f:
            D = json.load(f)
    except Exception as e:
        print(f"  ⚠ 補充資料讀取失敗（略過）：{e}")
        return table
    if not D:
        return table
    hdr = table[0]
    iL, iS, iD = hdr.index("league"), hdr.index("split"), hdr.index("date")
    iG, iP = hdr.index("game"), hdr.index("participantid")
    iBT, iRT = hdr.index("blue_teamname"), hdr.index("red_teamname")
    gkey = lambda r: (r[iL], str(r[iS]).split(" PO")[0], str(r[iD])[:10],
                      frozenset((r[iBT] or "", r[iRT] or "")), str(r[iG]), str(r[iP]))
    # 第二層「同一局」判定＝日期＋該局十個英雄（跟 merge_wiki 同一招）：位置式鍵含局號，
    # 而來源只收到系列中一局時局號本來就不可靠——gol.gg 把 LCK 08-01 DK vs GEN 的第 2 局
    # 標成 G1，OE 自己收的是 G2 → 位置鍵對不上，同一局收了兩份、內容完全一致
    #（2026-08-05 使用者抓到：兩局資料一模一樣）。英雄組合跟局號怎麼標無關，拿它擋掉。
    iBC, iRC = hdr.index("blue_champion"), hdr.index("red_champion")
    iPLc = hdr.index("picklist")

    # 分組鍵用完整時間戳（同 merge_wiki 2026-08-05 修）：撞號的局用日期+局號分組會黏成一組
    def _by_game(rows):
        g = {}
        for r in rows:
            g.setdefault((r[iL], str(r[iD]), str(r[iG]),
                          frozenset((r[iBT] or "", r[iRT] or ""))), []).append(r)
        return g

    def _cset(rs):
        s = {_champ_key(x) for r in rs for x in (r[iBC], r[iRC]) if x}
        if len(s) < 8:
            for r in rs:
                s |= {_champ_key(x) for x in str(r[iPLc]).split("|") if x.strip()}
        return frozenset(s)

    _gstats = _mk_gstats(hdr)
    have = {gkey(r) for r in table[1:]}
    oe_c = {}
    for k, rs in _by_game(table[1:]).items():
        cs = _cset(rs)
        if len(cs) >= 8:                       # 十個英雄齊全才拿來當識別（有缺就不夠獨特）
            oe_c.setdefault((k[0], k[1][:10], cs), []).append(_gstats(rs))
    added = 0
    for key, v in D.items():
        rows = remap_rows([v["header"]] + v["rows"], hdr)
        keep, dup = [], 0
        for k, rs in _by_game(rows).items():
            cs = _cset(rs)
            cdup = len(cs) >= 8 and any(_stats_compat(s, _gstats(rs)) for s in oe_c.get((k[0], k[1][:10], cs), []))
            if cdup or all(gkey(r) in have for r in rs):
                dup += len(rs)
                continue
            keep += rs
            for r in rs:
                have.add(gkey(r))
            if len(cs) >= 8:
                oe_c.setdefault((k[0], k[1][:10], cs), []).append(_gstats(rs))
        if not keep:
            print(f"  補充 {key}：OE 已全數收錄 → 不併入")
            continue
        table = table + keep
        added += len(keep)
        print(f"  補充 {key}：+{len(keep)} 列（{v.get('src','?')}；OE 已有的 {dup} 列略過）")
    if added:
        d_lg, d_dt = hdr.index("league"), hdr.index("date")
        d_gm, d_pid = hdr.index("game"), hdr.index("participantid")
        fnum = lambda v: float(v) if str(v).replace(".", "", 1).replace("-", "", 1).isdigit() else 0
        table = [hdr] + sorted(table[1:], key=lambda r: (LEAGUE_ORDER.get(r[d_lg], 99), str(r[d_dt]),
                                                        fnum(r[d_gm]), fnum(r[d_pid])))
    return table


def main():
    args = [a for a in sys.argv[1:]]
    force_all = "--force" in args
    pick_years = [int(a) for a in args if a.isdigit()]
    targets = pick_years or YEARS
    for y in targets:
        out = os.path.join(HERE, "data", f"data_{y}.js")
        # 今年每天重抓；歷史年份有檔就跳過（除非 --force 或指定年份）
        if not force_all and not pick_years and y != DEFAULT_YEAR and os.path.exists(out):
            continue
        print(f"[{y}]")
        try:
            table = process(download(y), y)
        except urllib.error.HTTPError as e:
            # OE 沒有該年份（2013 及更早）→ 若有 wiki 補充資料就用它自己建表
            wp = os.path.join(CACHE_DIR, f"wikifill_{y}.json")
            if os.path.exists(wp):
                try:
                    with open(wp, encoding="utf-8") as f:
                        WD = json.load(f)
                    ks = list(WD.keys())
                    if ks:
                        table = [WD[ks[0]]["header"]]
                        print(f"  OE 無此年份（{e.code}）→ 改用 wiki 補充資料建表")
                    else:
                        raise ValueError("wiki 檔是空的")
                except Exception as e2:
                    print(f"  跳過（{e.code}；wiki 亦不可用：{e2}）"); continue
            else:
                print(f"  跳過（{e.code}，該年份可能無資料）"); continue
        except Exception as e:
            print(f"  失敗：{e}"); continue
        # 世界賽後的比賽切出去 → 存給隔年；並把去年切來的併進今年
        table, spill = split_spill(table)
        save_spill(y + 1, spill)
        prev = load_spill(y)
        if prev and len(prev) > 1:
            table = [table[0]] + remap_rows(prev, table[0]) + table[1:]
            print(f"  併入去年世界賽後 {len(prev)-1} 列")
        table = merge_fill(y, table)
        table = merge_wiki(y, table)
        table = merge_patch(y, table)      # OE 未收錄賽段的補充資料（OE 有的一律以 OE 為準）
        table = merge_stats(y, table)      # 老賽季逐選手 KDA/CS/金錢（wiki 文字版沒有 → 只填空欄位）
        table = merge_patch_release(y, table)   # 空的版本欄依官方改版日期回推
        table = fill_cup_split(y, table)   # 盃賽分站：OE 沒填的賽段依日期回填（見函式說明）
        table = fix_bad_games(table)       # 人工判定的幽靈局剔除＋該系列局號重編（要在 fix_game_no 前）
        table = fix_game_no(table)         # 同日同兩隊撞局號 → 依時間重編（要排在所有 merge 之後）
        table = fix_pick_side(table)       # picklist 兩半錯邊矯正（要在 firstpick 系列之前，po 才算得對）
        table = fix_foreign_bp(table)      # 別場比賽的 BP 整組清空（換邊也對不上＝外來資料）
        table = fix_teamrow_side_wiki(table, y)  # MH 隊伍列藍紅方依 wiki VODs 校正（要在 firstpick 系列之前）
        table = fix_draft_wiki(table, y)  # 選序殘缺依 wiki PB 頁整組修回（要在 firstpick 系列之前）
        table = fix_firstpick(table)       # 補充來源留下的空 firstPick 收尾（要排在所有 merge 之後）
        table = fix_firstpick_wiki(table, y)  # 2026+：wiki Pick Sel 顏色校正先選方＋po（要在 fix_firstpick 之後）
        table = fix_po_missing(table)      # 無分路局的 po 依選角序補齊（要在 firstPick 全部定案之後）
        table = unify_players(table)       # 選手 ID 大小寫統一（要排在所有 merge 之後，見下）
        write_year(y, table)
    write_manifest()
    print("完成")


if __name__ == "__main__":
    main()
