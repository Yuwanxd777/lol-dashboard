# -*- coding: utf-8 -*-
"""轉會分頁「陣容表」資料（使用者 2026-11-19：參考巴哈那張 LCK 陣容圖——左＝戰隊、六大聯賽一路往下列，
欄＝上野中下輔＋教練；傳聞在 ID 前加 *；滑過格子顯示合約到期日、上一位選手、新加入者原本來自哪隊）。

全部來自 Leaguepedia Cargo（fetch_transfers 已經在用同一套 cookie／節流）：
  ① 一級隊與 2026 名冊：Tournaments × TournamentRosters（當季 Primary 非資格賽；每隊取最後一個賽段的名冊＝「上一位」）
  ② 官方現況：Players.Team（選手官宣加入／離隊後 wiki 直接改所屬隊 ⇒ 這就是「目前確認」的陣容）
  ③ 合約：Contracts（GCD；同隊取最晚的 ContractEnd、排除 IsRemoval）
  ④ 異動：RosterChanges（本休賽期加入的＝新人 ⇒ 找他上一個離開的隊＝原隊；教練用最近一次加入時的 Role 分主教練）
  ⑤ 傳聞：Sheep 推文（fetch_transfers 輸出層已套好 §路線§‹頁|名› 記號）——「X 將加入 Y」取第一個帶路線的名字；
     「Y 2027 陣容：A／B／C／D／E」依序對上野中下輔。官方已經確認的不重複列。
"""
import os
import re
import urllib.parse

ROLE_OF = {"Top": "TOP", "Jungle": "JNG", "Mid": "MID", "Bot": "BOT", "Support": "SUP", "Coach": "COACH", "Analyst": "COACH"}
STAFF_ORDER = ["HC", "C", "SC", "PC", "AN"]   # 主教練／教練／戰略教練／路線教練／分析師（其餘助理教練、體能教練、經理…不列）
_STAFF_TOK = {"head coach": "HC", "interim head coach": "HC", "coach": "C", "assistant coach": "C",   # 使用者 2026-11-19「助理教練就是教練」
"strategic coach": "SC", "positional coach": "PC",
              "analyst": "AN", "head analyst": "AN", "data analyst": "AN", "strategy analyst": "AN", "gameplay analyst": "AN"}


def staff_code(rc_role, pl_role):
    """教練欄要不要列、列成什麼：先看最近一次加入這隊時的職稱（RosterChanges，可能是 Assistant Coach/Analyst 這種複合），
    沒有異動紀錄才退回 Players.Role（只有 Coach／Analyst 兩種）。複合職稱取優先序最高的那個"""
    toks = [t.strip().lower() for t in (rc_role or "").split("/") if t.strip()]
    if toks:
        got = [_STAFF_TOK[t] for t in toks if t in _STAFF_TOK]
        return min(got, key=STAFF_ORDER.index) if got else ""
    return _STAFF_TOK.get((pl_role or "").strip().lower(), "")
LG_SHORT = {"LoL Champions Korea": "LCK", "Tencent LoL Pro League": "LPL", "LoL EMEA Championship": "LEC",
            "League of Legends Championship Series": "LCS", "Circuit Brazilian League of Legends": "CBLOL",
            "League of Legends Championship Pacific": "LCP"}
ORDER = ["LCK", "LPL", "PCS", "LJL", "VCS", "LCP", "LEC", "LCS", "CBLOL"]   # LCP 排第三（使用者 2026-11-23），2026-12-26 使用者「LCP拆成 PCS LJL VCS」⇒ 三個接在原本 LCP 的位置
# 2027 起 LCP 各隊回到各自的地區聯賽（Riot 2026/9/21）。wiki 名單、升降賽、成績都還掛在 LCP ⇒ 前面照 LCP 算，輸出前才由 split_lcp 拆開
LCP_SUB = {"CTBC Flying Oyster": "PCS", "Deep Cross Gaming": "PCS", "Ground Zero Gaming": "PCS",
           "Team Secret Whales": "VCS", "MVK Esports": "VCS", "GAM Esports": "VCS", "Saigon Warriors": "VCS",
           "Fukuoka SoftBank HAWKS gaming": "LJL", "DetonatioN FocusMe": "LJL"}
# 合約到期、使用者指定直接不顯示在原隊的人（隊, 路線, 頁名）：2026-12-18「369直接不顯示在TES」（TES 上路已是 ZUIAN）
DROPS = [("Top Esports", "TOP", "369")]
LANES = ["TOP", "JNG", "MID", "BOT", "SUP"]
RG_LG = {"韓國": "LCK", "中國": "LPL", "歐洲": "LEC", "北美": "LCS", "巴西": "CBLOL", "亞太": "LCP", "越南": "LCP", "日本": "LCP"}


def uc(t):
    return t[:1].upper() + t[1:]


def key(n):
    """選手名正規化：去掉消歧義括號、小寫（Contracts／RosterChanges 的 Player 寫法不一：Zeus／Zeus (Choi Woo-je)／ucal）"""
    return re.sub(r"\s*\([^()]*\)\s*$", "", str(n if n is not None else "").replace("_", " ")).strip().lower()


# 沒打過 LCP、但 wiki 已列進 2027 地區聯賽本身的隊（使用者 2026-12-26「要啊看wiki」）；每班從 wiki 重讀，下面這份只在查詢失敗時頂著用
REG_LG = {"Pacific Championship Series": "PCS", "LoL Japan League": "LJL", "Vietnam Championship Series": "VCS"}
REG_BASE = {"FENNEL": "LJL", "Saigon Phantom": "VCS", "SN CyberCore Esports": "VCS", "TGB Esports": "VCS"}
_REGC = {}


def regional_teams(cargo, year):
    """{year+1} PCS／LJL ELITE／VCS 例行賽名單上已確定的隊 → {隊名: 聯賽}。不算資格賽、季後賽、Road To LCP、LJL RISING（二級）；同一次執行只查一次"""
    if year in _REGC:
        return dict(_REGC[year])
    try:
        got = {}
        for x in cargo({"tables": "Tournaments=T,TournamentRosters=TR", "join_on": "T.OverviewPage=TR.OverviewPage", "fields": "T.OverviewPage=pg,T.League=lg,TR.Team=tm",
                        "where": f"T.Year={int(year) + 1} AND T.IsQualifier=0 AND T.League IN " + _in(REG_LG), "limit": "500", "format": "json"}):
            if x.get("tm") and x["tm"] != "TBD" and not re.search(r"Playoffs|Play-In|Road To|Finals|Promotion|Rising", x["pg"], re.I):
                got[x["tm"]] = REG_LG[x["lg"]]
        if not got:
            raise RuntimeError("名單是空的")
    except Exception as e:
        print(f"   PCS／LJL／VCS 參賽隊查詢失敗（用預設名單）：{type(e).__name__} {str(e)[:100]}")
        got = dict(REG_BASE)
    _REGC[year] = got
    return dict(got)


def split_lcp(out):
    """LCP 拆成 PCS／LJL／VCS：隊伍照 LCP_SUB（沒列到的歸 PCS）；FA 那一列照原隊（含二隊）分，沒有原隊的放 PCS；
    傳聞要去另外兩個聯賽的那邊也列一份（跟跨聯賽 FA 同一條規則）。手動名單的 lg 直接寫 PCS／LJL／VCS 的本來就分好了"""
    low = {k.lower(): v for k, v in LCP_SUB.items()}
    def of(tm):
        t = str(tm or "").replace("_", " ").strip().lower()
        return low.get(t) or next((v for k, v in low.items() if t.startswith(k + " ")), None)
    res, fa = [], {}
    for x in out:
        if x["lg"] not in ("LCP", "PCS", "LJL", "VCS"):
            res.append(x)
        elif not x.get("fa"):
            x["lg"] = of(x["tm"]) or of(x["nm"]) or "PCS"
            res.append(x)
        else:
            for rr, L in x["r"].items():
                for e in L:
                    to = [v for v in (of(o.get("to")) for o in (e.get("ros") or []) + ([e["ro"]] if e.get("ro") else [])) if v]
                    home = (x["lg"] if x["lg"] != "LCP" else None) or of(e.get("from")) or (None if e.get("x") and to else "PCS")
                    for lg in dict.fromkeys([home] + to):
                        if not lg:
                            continue
                        L2 = fa.setdefault(lg, {}).setdefault(rr, [])
                        if not any(key(z.get("p") or z["n"]) == key(e.get("p") or e["n"]) for z in L2):
                            L2.append(e if lg == home else {**e, "x": 1})
    for lg, rows in fa.items():
        res.append({"tm": "FA " + lg, "nm": "FA", "lg": lg, "r": rows, "prev": {}, "fa": 1})
    return res


def _in(vals):
    return "(" + ",".join('"%s"' % str(v).replace('"', '\\"') for v in vals) + ")"


# IN 名單一批問幾個名字（2026-12-03 精進迴圈 #4155）：原本一律 40，一班光 Players 表就 50 個查詢、每個都要等 2 秒節流。
#   _batches 只給「回來的列做成 dict、鍵是頁名」的呼叫點用——批次變大只會改變列的順序（Cargo 整批一起排），不會改變 dict；
#   拿同一班的名單實際用 120 批重問過：五處的列都是同一批、dict 逐鍵相同（autopilot/LOG.md #4155）。
#   「Players.ID IN …」那幾處（同 ID 多人、下游數『剛好一位』；IN 比對不分大小寫，Pout／POUT 分在不同批會各回一次）
#   與 Tenures／RosterChanges 維持 40，要改先重做一次對照。
#   IN_MAXENC＝名單做成 URL 之後的長度上限（中文、括號、引號編碼後會膨脹，所以量編碼後的長度；fandom 實測到這個長度沒問題）。
#   測試 scripts/transfers_board_in_batch_test.py。
IN_BATCH = 120
IN_MAXENC = 2400


def _batches(vals, n=None, maxenc=None):
    """名單切批：每批最多 n 個，而且 _in(那一批) 做成 URL 之後不超過 maxenc。順序不變、不丟不重；單一名字就超長的自己一批。"""
    n = n or IN_BATCH
    maxenc = maxenc or IN_MAXENC
    part, size = [], 6   # 6＝左右括號編碼後的長度
    for v in vals:
        w = len(urllib.parse.quote_plus('"%s",' % str(v).replace('"', '\\"')))
        if part and (len(part) >= n or size + w > maxenc):
            yield part
            part, size = [], 6
        part.append(v)
        size += w
    if part:
        yield part


# 「隊伍 IN (…)」而且列數會撞到 Cargo 單次上限的查詢（2026-12-03 精進迴圈 #4158）：
#   build ④「這些隊近三年的異動」原本 61 隊一次問、limit 5000，實際有 5687 列 ⇒ 回滿 5000、2023-01～09 的 687 列被截掉
#   （joined 少 212 鍵。當下陣容表碰巧沒人受影響，但休賽期每多一筆異動就多截一筆；截進 2023-11 那個轉會期之後，
#    待滿三年的教練查不到加入時的職稱 ⇒ 退回 Players.Role 的「Coach」⇒ 主教練會掉到後勤欄，而且不會有任何錯誤訊息）。
#   RC_TEAM_BATCH＝一批問幾隊（61 隊 ⇒ 32＋29，各約 2900 列）；RC_LIMIT＝Cargo 一個查詢最多回幾列。
#   回滿上限就當成被截斷 ⇒ 對半拆隊重問，拆到剩一隊為止；全部接起來再照日期新到舊重排（穩定排序）——
#   每個 (人, 隊) 一定落在同一批 ⇒ 呼叫端「第一次看到的 (人, 隊) 就是最近一筆」的前提不變。
#   拿 12-03 15:11 那一班的真實查詢對半重問過：舊的 5000 列全部都在、joined／lastev 共同鍵逐值相同（autopilot/LOG.md #4158）。
#   測試 scripts/transfers_board_rc_full_test.py。
RC_TEAM_BATCH = 32
RC_LIMIT = 5000


def rc_by_teams(cargo, teams, tail, fields, limit=None, batch=None):
    """RosterChanges「Team IN (teams)」＋ tail（接在後面的條件，自己帶 AND）。fields 要有 Date_Sort=d（重排用）。
    回傳完整的列、新到舊。"""
    limit = limit or RC_LIMIT

    def ask(part):
        rows = cargo({"tables": "RosterChanges", "fields": fields,
                      "where": "RosterChanges.Team IN " + _in(part) + tail,
                      "order_by": "RosterChanges.Date_Sort DESC", "limit": str(limit), "format": "json"})
        if len(rows) >= limit:
            if len(part) > 1:
                h = len(part) // 2
                print(f"   隊伍異動：一批 {len(part)} 隊回滿 {limit} 列（被截斷）⇒ 對半拆開重問")
                return ask(part[:h]) + ask(part[h:])
            print(f"   隊伍異動：{part[0]} 一隊就回滿 {limit} 列，最舊的拿不到（照收）")
        return rows

    out = []
    for part in _batches(list(teams), batch or RC_TEAM_BATCH):
        out += ask(part)
    out.sort(key=lambda x: x.get("d") or "", reverse=True)
    return out


def _sister(frm, tm):
    """frm 是 tm 同組織的二隊／青訓隊？（HANJIN BRION Challengers → HANJIN BRION、T1 Esports Academy → T1）"""
    a, b = frm.split(), tm.split()
    return bool(a and b and a[0].lower() == b[0].lower() and frm != tm
                and re.search(r"Academy|Challengers|Chall\.|Youth|Rookies|Junior|Blue$|\.A$|Second|Rising|NXT", frm, re.I))


# 臨時名單（使用者 2026-11-21）：LPL 新生訓練場（11/08 開打）各隊在 11/06 登錄的人，是戰隊幫聯賽練新人、順便測試明年陣容，不算正式轉會——
#   視為合約到 2026/11/15 就到期並自動離隊 ⇒ 不當成「新加入」列進陣容表（原本的人也不會被他們擠到上一位）。
#   本來就在這隊的人（之前就在名冊上，沒有這段期間的加入紀錄）不受影響。
TRIALS = [{"lg": "LPL", "from": "2026-11-01", "to": "2026-11-10", "end": "2026-11-15", "name": "LPL 新生訓練場"}]
RET_KEYS = set()   # 最近一次 build 查到已退役的人（選手頁 key）
RETIRED = {}   # 最近一次 build 查到的退役選手：{key: (頁名, ID, 路線, 隊顯示名, 聯賽)}（fetch_transfers 拿去補退役消息）


def build(cargo, year, since, sheep, extra=None, wiki=None, exclude=(), farewell=None, succ=None, newt=None):
    """cargo＝build_predict_live.cargo；since＝本休賽期起點（YYYY-MM-DD）；sheep＝輸出層的 Sheep 條目；extra＝{隊名: 聯賽}（2027 新進）"""
    import datetime as _dt
    today = _dt.date.today().isoformat()
    green_out = set()   # （人, 隊）：合約還在但傳出要走、同一路已有別的人選 ⇒ 格子不顯示、改列自由人（仍是綠字）
    staff_moved = set()   # （人, 隊）：教練被格子三條規則移到上一位（2026-12-03 起教練比照選手）⇒ 自由人也要收
    # ① 一級隊＋各隊最後一個賽段的名冊
    r = cargo({"tables": "Tournaments=T,TournamentRosters=TR", "join_on": "T.OverviewPage=TR.OverviewPage",
               "fields": "T.League=lg,T.DateStart=ds,TR.Team=tm,TR.RosterLinks=rl,TR.Roles=ro", "limit": "3000", "format": "json",
               "where": f'T.Year={year} AND T.TournamentLevel="Primary" AND T.IsQualifier=0 AND T.League IN ' + _in(LG_SHORT)})
    lg_of, last = {}, {}
    for x in r:
        tm = x.get("tm")
        if not tm:
            continue
        lg_of[tm] = LG_SHORT[x["lg"]]
        if tm not in last or (x.get("ds") or "") >= last[tm][0]:
            last[tm] = (x.get("ds") or "", x.get("rl") or "", x.get("ro") or "")
    for tm, lg in (extra or {}).items():
        lg_of.setdefault(tm, lg)
    # 地區聯賽的其他隊：先掛 LCP 一起算，輸出前由 split_lcp 分；去年名冊從他們自己的聯賽（次級）補，離隊的人才進得了 FA
    reg = {t: l for t, l in regional_teams(cargo, year).items() if t not in lg_of}
    if reg:
        LCP_SUB.update(reg)
        lg_of.update({t: "LCP" for t in reg})
        try:
            for x in cargo({"tables": "Tournaments=T,TournamentRosters=TR", "join_on": "T.OverviewPage=TR.OverviewPage",
                            "fields": "T.DateStart=ds,TR.Team=tm,TR.RosterLinks=rl,TR.Roles=ro", "limit": "500", "format": "json",
                            "where": f"T.Year={int(year)} AND T.League IN " + _in(REG_LG) + " AND TR.Team IN " + _in(sorted(reg))}):
                if x.get("rl") and (x["tm"] not in last or (x.get("ds") or "") >= last[x["tm"]][0]):
                    last[x["tm"]] = (x.get("ds") or "", x["rl"], x.get("ro") or "")
        except Exception as e:
            print(f"   地區聯賽去年名冊查詢失敗（略過）：{type(e).__name__} {str(e)[:100]}")
        print("   地區聯賽新列的隊：" + "、".join(f"{t}（{l}）" for t, l in sorted(reg.items())))
    # 下一季的升降級賽（使用者 2026-11-19「DFM 升降賽打輸了，應該換成打贏的那隊」）：Qualified=0 的一級隊拿掉、=1 的外來隊加進來
    releg = set()
    try:
        for t in promotion(cargo, year):
            if t["ql"] and t["tm"] not in lg_of:
                lg_of[t["tm"]] = t["lg"]
            elif not t["ql"] and t["tm"] in lg_of and t["tm"] not in LCP_SUB:   # LCP 2027 沒有降級：打輸的 DFM 回 LJL（2026-12-26）
                releg.add(t["tm"])   # 不直接拿掉：照樣建一列，全隊選手與教練進該聯賽 FA，最後才把這一列拿掉（使用者 2026-11-22「DFM雖然降級 但選手跟教練也要進入FA池」）
    except Exception as e:
        print(f"   升降級賽查詢失敗（照 {year} 名單）：{type(e).__name__} {str(e)[:100]}")
    # 隊伍改名（2026-12-12 每日檢視：Leaguepedia 把 Vivo Keyd Stars 改名 Keyd Stars，舊名變轉址 ⇒ 下面 Teams 查不到、整隊從陣容表消失）：
    #   名冊裡的隊名沒有自己的 Teams 頁 ⇒ 查 TeamRedirects 找現在的頁名，現在的頁名還不在名單裡才改（DRX→Kiwoom DRX 那種新名另有一列的照舊不列舊名）
    ren = {}
    try:
        have_ = {x["pg"] for x in cargo({"tables": "Teams", "fields": "OverviewPage=pg", "where": "Teams.OverviewPage IN " + _in(sorted({uc(t) for t in lg_of})),
                                         "limit": "500", "format": "json"})}
        miss_ = sorted(t for t in lg_of if uc(t) not in have_)
        if miss_:
            for x in cargo({"tables": "TeamRedirects", "fields": "_pageName=pn,AllName=a", "where": "TeamRedirects.AllName IN " + _in(miss_), "limit": "200", "format": "json"}):
                if x.get("a") in lg_of and x.get("pn") and x["pn"] != x["a"] and x["pn"] not in lg_of and x["pn"] not in ren.values():
                    ren[x["a"]] = x["pn"]
    except Exception as e:
        print(f"   隊伍改名查詢失敗（照舊名）：{type(e).__name__} {str(e)[:100]}")
    for o_, n_ in ren.items():
        lg_of[n_] = lg_of.pop(o_)
        if o_ in last:
            last[n_] = last.pop(o_)
        if o_ in releg:
            releg.discard(o_); releg.add(n_)
        print(f"   隊伍改名：{o_} → {n_}")
    if ren:
        # Leaguepedia 各表新舊隊名混著存（實測 VKS：Players 只有新名、Contracts 只有舊名、Tenures／RosterChanges／出賽紀錄兩種都有）⇒
        #   之後的查詢一律包一層：IN 名單裡的新名後面補上舊名，回來的 tm 是舊名就換成新名
        _cargo0, _al = cargo, {}
        for o_, n_ in ren.items():
            _al.setdefault(n_, []).append(o_)
        def cargo(q, _c=_cargo0):
            q = dict(q)
            w = q.get("where") or ""
            for n_, os_ in _al.items():
                w = re.sub(r'(?<=[(,])"%s"(?=[,)])' % re.escape(n_), lambda m: ",".join('"%s"' % x for x in [n_] + os_), w)
            q["where"] = w
            r_ = _c(q)
            for x in r_ or []:
                if isinstance(x, dict) and x.get("tm") in ren:
                    x["tm"] = ren[x["tm"]]
            return r_
    prev, prole = {}, {}
    for tm, (_, rl, ro) in last.items():
        d = prev.setdefault(tm, {})
        for p, ro1 in zip(rl.split(";;"), ro.split(";;")):
            rr = ROLE_OF.get(ro1.strip())
            if rr and p.strip():
                d.setdefault(rr, []).append(p.strip())
                prole[(tm, p.strip())] = ro1.strip()
    # 改名前的舊隊名（DRX→Kiwoom DRX）在 Teams 表沒有自己的頁（是轉址）、解散的（Dignitas）IsDisbanded ⇒ 都不列；Name＝顯示名（LYON）
    tt = cargo({"tables": "Teams", "fields": "OverviewPage=pg,Name=n,Short=sh,IsDisbanded=dis", "where": "Teams.OverviewPage IN " + _in(sorted({uc(t) for t in lg_of})),
                "limit": "500", "format": "json"})
    # 休賽期才退出／暫停的隊（2026-12-23 OMG、NIP 暫停參加 2027 LPL，wiki 標成 IsDisbanded）：比照降級隊——照樣建一列、人進該聯賽 FA，最後才把這一列拿掉；
    #   直接濾掉的話，原本在 FA 的人（Juhan、haichao、Alley…）會跟著隊伍一起消失。有新隊接手席位的（succ，如 DIG→OPT）照舊走接手那條
    #   只認本休賽期 wiki 有「Organization suspends／withdraws」公告的隊：季中就解散的（Los Ratones、Leviatan）照舊不列
    quit_ = {x.get("team") for x in wiki or [] if re.match(r"Organization (?:suspends|withdraws)", x.get("en") or "") and (x.get("d") or "") >= since}
    dis_ = {t for t in lg_of if t in quit_ and t not in set((succ or {}).values())}
    if dis_:
        print("   退出的隊（人進 FA、不列隊伍）：" + "、".join(sorted(dis_)))
        releg |= dis_
    disp = {x["pg"]: (x.get("n") or x["pg"]) for x in tt if str(x.get("dis")) != "1" or x["pg"] in {uc(t) for t in dis_}}
    short = {x["pg"]: x.get("sh") or "" for x in tt}
    disp = {t: disp[uc(t)] for t in lg_of if uc(t) in disp}   # wiki 頁名首字母一律大寫（paiN Gaming → PaiN Gaming）
    newt = {t_: a_ for t_, a_ in (newt or {}).items() if t_ in lg_of}   # 傳聞新隊（TE、XLG）：wiki 沒有 LoL 隊伍頁也照列，縮寫用給定的
    for t_ in newt:
        disp.setdefault(t_, t_)
    # 接手席位的新隊（OPT 接 DIG）：新隊還沒有任何人 ⇒ 先照原本那隊的陣容顯示（使用者 2026-11-20「新戰隊 OPT 的選手應該先依照本來的隊伍去顯示」）。
    #   做法＝原本那隊（已解散、平常不列）照常算一列，最後把那一列改掛新隊的名字，新隊自己那列空的就不要
    succ = {n_: o_ for n_, o_ in (succ or {}).items() if o_ in lg_of}
    for n_, o_ in succ.items():
        disp.setdefault(o_, o_)
    if succ:
        # 2026-12-13 每日檢視：OPT 12/11 在 wiki 正式簽下 Dhokla／KryRa／Toasty／Zven／Isles／Damonte，但這列是用舊隊名 Dignitas 在算，
        #   RosterChanges／Players／Contracts 都記在 OpTic Gaming 底下 ⇒ 查不到，整隊停在黃字傳聞、人還被丟進自由人。
        #   跟上面的改名一樣包一層：IN 名單裡的舊隊名後面補上新隊名，回來的 tm 是新隊名就換成舊隊名（最後整列再改掛新隊名）
        _cargo1, _sal = cargo, {}
        for n_, o_ in succ.items():
            _sal.setdefault(o_, []).append(n_)
        _s_back = {n_: o_ for n_, o_ in succ.items()}
        def cargo(q, _c=_cargo1):
            q = dict(q)
            w = q.get("where") or ""
            for o_, ns_ in _sal.items():
                w = re.sub(r'(?<=[(,])"%s"(?=[,)])' % re.escape(o_), lambda m: ",".join('"%s"' % x for x in [o_] + ns_), w)
            q["where"] = w
            r_ = _c(q)
            for x in r_ or []:
                if isinstance(x, dict) and x.get("tm") in _s_back:
                    x["tm"] = _s_back[x["tm"]]
            return r_
    succ_old = {tkey(n_): tkey(o_) for n_, o_ in succ.items()}   # 新隊名的鍵 → 這裡實際在算的那一列（舊隊名）的鍵
    teams = sorted(t for t in disp if t not in set(exclude) and t not in succ)
    # ② 官方現況
    pl = cargo({"tables": "Players", "fields": "Players.ID=id,Players.OverviewPage=pg,Players.Team=tm,Players.Role=ro,Players.IsRetired=ret",
                "where": "Players.Team IN " + _in(teams) + ' AND Players.Role IN ("Top","Jungle","Mid","Bot","Support","Coach","Analyst")',
                "limit": "3000", "format": "json"})
    cur = {}   # 隊 → 位置 → [(ID, 頁)]
    team_of = {}
    for x in pl:
        if str(x.get("ret")) == "1":
            continue
        rr = ROLE_OF.get(x.get("ro"))
        cur.setdefault(x["tm"], {}).setdefault(rr, []).append((str(x["id"]), str(x.get("pg") or x["id"]), x.get("ro") or ""))
        team_of[key(x["pg"] or x["id"])] = x["tm"]
    # ②b 教練欄改用 wiki 戰隊頁的「Current Roster」本體（使用者 2026-11-19「每一隊的教練都去 WIKI 重新檢視」）：
    #     Tenures.IsCurrent × 加入那筆 RosterChanges 的職稱／狀態。Players.Role 只有 Coach／Analyst 兩種、Team 欄常沒跟上
    #     （TL Annibal 是 Business Analyst、SR Nulu 根本不在 SR 名單、kkOma 休假 inactive、SR 漏了路線教練 Selfie）
    try:
        tstaff, allcur, tnew = staff_tenures(cargo, teams)
        for tm in teams:
            cur.setdefault(tm, {})["COACH"] = tstaff.get(tm, [])
            for _, pg, *_ in tstaff.get(tm, []):
                team_of[key(pg)] = tm   # Players.Team 常沒跟上 ⇒ 教練的現任隊以 Tenures 為準（新人判定、原隊都靠它）
    except Exception as e:   # 查不到就退回 Players
        print(f"   教練現任名單（Tenures）查詢失敗，退回 Players：{type(e).__name__} {str(e)[:100]}")
        tstaff, allcur, tnew = None, {}, []
    # ②c 改過名的選手：加入紀錄用一個名字、選手頁用另一個（2026-12-29 每日檢視：VCS NGU 的輔助，異動紀錄與出賽都記 Bunn、選手頁是 Seebulabu
    #     ⇒ 頁上那個名字最後一筆是 2025 離隊，整個人從表上消失）。只認「轉址過去的那一頁就在同一隊」的；認到就讓後面每個查詢兩個名字都查、回來統一成頁名
    alias = {}
    try:
        nw = [x for x in tnew if (x.get("dj") or "") >= since and x["tm"] in teams and key(x["p"]) not in team_of]
        nms_ = sorted({str(x["p"]) for x in nw})[:40]   # 平常 0～2 個
        if nms_:
            for y in cargo({"tables": "PlayerRedirects=PR,Players=P", "join_on": "PR.OverviewPage=P.OverviewPage", "fields": "PR.AllName=an,P.OverviewPage=pg",
                            "where": "PR.AllName IN " + _in(nms_), "limit": "500", "format": "json"}):
                if any(str(x["p"]) == str(y.get("an")) and team_of.get(key(y.get("pg"))) == x["tm"] for x in nw):
                    alias[str(y["an"])] = str(y["pg"])
    except Exception as e:
        print(f"   改名選手查詢失敗（略過）：{type(e).__name__} {str(e)[:100]}")
    if alias:
        print("   改過名、照選手頁認人：" + "、".join(f"{a_} → {b_}" for a_, b_ in alias.items()))
        _c_al = cargo

        def cargo(q):
            w_ = q.get("where") or ""
            for a_, b_ in alias.items():
                w_ = re.sub(r'([(,]\s*)"' + re.escape(b_) + '"', lambda m: m.group(0) + ',"' + a_ + '"', w_)
            r_ = _c_al({**q, "where": w_} if q.get("where") else q)
            for x in r_ or []:
                if isinstance(x, dict) and x.get("p") in alias:
                    x["p"] = alias[x["p"]]
            return r_
        for a_, b_ in alias.items():
            allcur.setdefault(team_of[key(b_)], set()).add(key(b_))
    try:
        played = played_set(cargo, year, teams)
    except Exception as e:
        print(f"   出賽紀錄查詢失敗（不濾沒上場的人）：{type(e).__name__} {str(e)[:100]}")
        played = None
    # ③ 合約
    # 同一人同一隊常有好幾筆（BLG Viper：2026-01 那則記到 2027-11-16、2026-11-12 那則改成 2026-11-17）⇒ 以「最新那則公告」（NewsId 的日期）為準，
    #   不是取到期日最晚的（使用者 2026-11-20 全面核對選手頁：Viper／Tian／climber 表上多算了一年）；NewsId 缺的才退回比到期日
    # 到期日不是日期、寫成「Day After Worlds 2027」的（TL 的教練 Spawn／Spookz：ContractEnd 是空的，文字在 ContractEndText）
    #   ⇒ 當成該年 11/15（使用者 2026-12-03「Day After Worlds 2027 就要預設到 2027/11/15」）；原本整筆被跳過、陣容表顯示合約到期
    ct = cargo({"tables": "Contracts", "fields": "Player=p,Team=tm,ContractEnd=ce,ContractEndText=cet,IsRemoval=rm,NewsId=nid",
                "where": "Contracts.Team IN " + _in(teams) + f' AND (Contracts.ContractEnd>="{since}" OR Contracts.ContractEndText LIKE "Day After Worlds%")', "limit": "5000", "format": "json"})
    for x in ct:
        if not x.get("ce"):
            m_ = re.match(r"\s*Day After Worlds (\d{4})", str(x.get("cet") or ""))
            x["ce"] = (m_.group(1) + "-11-15") if m_ and m_.group(1) + "-11-15" >= since else None
    con, con_at = {}, {}

    def _nid(x):
        m_ = re.search(r"(\d{4}-\d{2}-\d{2})_(\d+)", str(x.get("nid") or ""))
        return (m_.group(1), int(m_.group(2))) if m_ else ("", 0)
    for x in ct:
        if str(x.get("rm")) == "1" or not x.get("ce"):
            continue
        k = (key(x["p"]), x["tm"])
        at = (_nid(x), x["ce"][:10])
        if k not in con or at > con_at[k]:
            con[k], con_at[k] = x["ce"][:10], at
    # ③b Contracts（GCD）沒有的 ⇒ 用 wiki 戰隊頁名單上那欄合約日（Players.Contract；使用者 2026-11-20「不知道選手合約到何時 就是 WIKI 上該隊的網站看 例如 Quad」）
    try:
        for x in cargo({"tables": "Players", "fields": "Players.OverviewPage=pg,Players.ID=id,Players.Team=tm,Players.Contract=c",
                        "where": "Players.Team IN " + _in(teams) + ' AND Players.Contract IS NOT NULL', "limit": "3000", "format": "json"}):
            c_ = str(x.get("c") or "")[:10]
            if c_ >= since:
                con.setdefault((key(x.get("pg") or x["id"]), x["tm"]), c_)
    except Exception as e:
        print(f"   戰隊頁合約日（Players.Contract）查詢失敗：{type(e).__name__} {str(e)[:100]}")
    # ③c 租借期滿歸隊（transfers_loan_manual.json；使用者 2026-11-26「JiaQi的案例比較特別」）：
    #     wiki 選手頁還掛在租借去的隊（IG），GCD 在那隊記了租借的到期日（2026-11-17）⇒ 原本會被當成「IG 合約到期」進 FA；
    #     其實母隊（TES）的合約還在（到 2028-11-21）⇒ 放回母隊那一列、合約照母隊。母隊合約已到期的那一筆不套（回到一般規則）。
    #     不做自動偵測：「合約隊 ≠ 現在所屬隊」全聯賽有 58 筆，絕大多數是買斷轉隊（Siwoo、Delight、Cuzz…），分不出哪些是租借
    # 替補（使用者 2026-11-26「SeTab/Roamer 這兩人位置順序交換 因為Setab是替補」）：(wiki 隊名, 路線, 選手頁名)
    SUBS = [("HANJIN BRION", "MID", "SeTab"), ("Ultra Prime", "JNG", "Coward")]   # Coward：UP 官方 2027 名單寫替補（Sheep 2026-12-24）
    loan = {}
    loan_ob = {}   # 母隊不在陣容表上的租借（二隊／青訓；使用者 2026-12-03「Junhao應該是租借給TT 現在回去BLG二隊了」）：
    #   陣容表沒有那一列可以放 ⇒ 只改「來自」：自由人列與傳聞小框寫母隊（BLG 二隊）、加租借說明，不標「已宣布離隊」
    try:
        import io as _io2, json as _json2
        _lp = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "transfers_loan_manual.json")
        if os.path.exists(_lp):
            for m_ in _json2.load(_io2.open(_lp, encoding="utf-8")):
                k_ = key(m_.get("p") or m_["n"])
                if m_.get("t") in teams and m_.get("rr") in LANES and (con.get((k_, m_["t"])) or "") >= today:
                    loan[k_] = m_
                elif m_.get("t") and m_["t"] not in teams and m_.get("lb") in teams and m_.get("rr") in LANES:
                    loan_ob[k_] = m_
                elif m_.get("t"):
                    print(f"   租借歸隊不套：{m_.get('n')}（{m_.get('t')} 的合約 {con.get((k_, m_['t'])) or '查不到'}）")
        for k_, m_ in loan.items():
            for tm_, d_ in cur.items():
                if tm_ != m_["t"] and tkey(tm_) != tkey(m_["lb"]):   # 租借那隊留著（藍字「租借到期」；使用者 2026-11-26「JiaQi在IG的部分要用藍字 然後寫租借到期」）
                    for rr_ in list(d_):
                        d_[rr_] = [p_ for p_ in d_[rr_] if key(p_[1]) != k_]
            L_ = cur.setdefault(m_["t"], {}).setdefault(m_["rr"], [])
            if not any(key(p_[1]) == k_ for p_ in L_):
                L_.append((m_["n"], m_.get("p") or m_["n"], ""))
            team_of[k_] = m_["t"]
    except Exception as e:
        print(f"   租借歸隊名單讀取失敗（略過）：{type(e).__name__} {str(e)[:100]}")
    # ④ 異動：這些隊近三年的加入紀錄（教練職稱＋本季新人）
    rc = rc_by_teams(cargo, teams, f' AND RosterChanges.Date_Sort>="{int(year) - 3}-01-01"',
                     "Date_Sort=d,Player=p,Direction=dir,Team=tm,Role=ro")   # 新到舊、完整（#4158：原本一次問 61 隊，回滿 5000 列、最舊的被截掉）
    joined = {}   # (player key, 隊) → (日期, 職稱)；只留最近一次加入
    for x in rc:
        if x.get("dir") == "Join":
            joined.setdefault((key(x["p"]), x["tm"]), ((x.get("d") or "")[:10], x.get("ro") or ""))
    # 本休賽期加入這隊時登記的路線跟選手頁的 Players.Role 不同 ⇒ 照加入紀錄（MVK Umi：選手頁寫打野，官方公告與異動紀錄都是上路，2026-12-25）
    for tm_, d_ in cur.items():
        for rr_ in LANES:
            for p_ in list(d_.get(rr_) or []):
                jd_, jr_ = joined.get((key(p_[1]), tm_), ("", ""))
                nr_ = ROLE_OF.get(jr_)
                if jd_ >= since and nr_ in LANES and nr_ != rr_ and key(p_[1]) not in loan:
                    d_[rr_].remove(p_)
                    d_.setdefault(nr_, []).append(p_)
                    print(f"   路線照加入紀錄：{p_[0]}（{tm_}）{rr_} → {nr_}")
    # wiki 新聞句子裡最新的職稱（「Rather (Head Coach)'s contract…」「Mowgli (Coach to Head Coach)」）比 RosterChanges 新 ⇒ 優先
    news_role = {}
    for x in sorted(wiki or [], key=lambda x: (x.get("d") or "", x.get("n") or 0)):
        for m in re.finditer(r"‹([^|›]+)\|[^›]+›\s*\(([^()]+)\)", x.get("en") or ""):
            news_role[key(urllib.parse.unquote(m.group(1)))] = m.group(2).split(" to ")[-1]
    promo_hc = {}   # 人 → 「Coach to Head Coach」（提示小框要寫怎麼升的，使用者 2026-11-20）
    promo_d = {}    # 人 → 升職消息日（陣容表「近 7 天」底線用，使用者 2026-11-23）
    for x in wiki or []:
        if (x.get("d") or "") >= since:
            for m in re.finditer(r"‹([^|›]+)\|[^›]+›\s*\(([^()]+ to (?:Interim )?Head Coach)\)", x.get("en") or ""):
                promo_hc[key(urllib.parse.unquote(m.group(1)))] = m.group(2)
                k_ = key(urllib.parse.unquote(m.group(1)))
                promo_d[k_] = min(promo_d.get(k_) or "9999", x.get("t") or x.get("d") or "")   # 帶時分（「近 3 天」＝72 小時內，使用者 2026-11-23）
    new_keys = sorted({k for (k, tm), (d, _) in joined.items() if d >= since and team_of.get(k) == tm})
    origin = {}
    if new_keys:
        names = [pg for t in cur.values() for v in t.values() for _, pg, *_ in v if key(pg) in new_keys]
        lv = cargo({"tables": "RosterChanges", "fields": "Date_Sort=d,Player=p,Direction=dir,Team=tm",
                    "where": "RosterChanges.Player IN " + _in(sorted(set(names) | {re.sub(r"\s*\([^()]*\)$", "", n) for n in names})) +
                             f' AND RosterChanges.Date_Sort>="{int(year) - 1}-06-01"',
                    "order_by": "RosterChanges.Date_Sort", "limit": "3000", "format": "json"})
        # 原隊＝他在別隊的最後一筆異動（離隊或加入都算）：舊隊漏記離隊時（Benny TT→UP，wiki 沒記 TT 離隊）也找得到
        for x in lv:
            k = key(x["p"])
            if team_of.get(k) and x["tm"] != team_of[k]:
                origin[k] = x["tm"]   # 照日期排序 ⇒ 留最後一個
    # ④b 續約（使用者 2026-11-19「續約就用白字」）：wiki「contract(s) extended / will remain」與 Sheep 官方「續約」消息裡的人
    #     ⇒ 不算新加入、不算合約到期（GCD 常晚幾天才更新，Kingen 續約到 2028 但 Contracts 還是 2026/11/16）
    resign = {}
    rs_pg = {}   # 續約 key → wiki 記的完整頁名（小寫）；同名不同人（TH／GAM 都有 Hype）只算那一頁
    rs_sh = set()   # Sheep 續約消息來的 key（只有顯示名，認不出是哪一頁）
    resign_d = {}   # 人 → 最早的續約消息日（陣容表「近 7 天」底線用，使用者 2026-11-23）
    def _rd(k_, d_):
        if d_ and (not resign_d.get(k_) or (d_[:10], 0 if len(d_) > 10 else 1) < (resign_d[k_][:10], 0 if len(resign_d[k_]) > 10 else 1)):
            resign_d[k_] = d_
    for x in wiki or []:
        for sen in re.split(r"(?<=\.)\s+", x.get("en") or ""):
            # 選手換路線的公告（Feng (Bot to Support) changes position.）＝留在這隊打新位置，也算續約（2026-12-26 DCG Feng）
            if re.search(r"extended|will remain|\((?:Top|Jungle|Mid|Bot|Support)[^()]* to (?:Top|Jungle|Mid|Bot|Support)[^()]*\) changes? position", sen):
                y = re.search(r"through (\d{4})", sen)
                for pg in re.findall(r"‹([^|›]+)\|", sen):
                    resign[key(urllib.parse.unquote(pg))] = y.group(1) if y else ""
                    rs_pg.setdefault(key(urllib.parse.unquote(pg)), set()).add(urllib.parse.unquote(pg).replace("_", " ").strip().lower())
                    _rd(key(urllib.parse.unquote(pg)), x.get("t") or x.get("d") or "")
    for x in sheep or []:
        zh = x.get("zh") or ""
        # 條目的 resign＝[名字]：只有點名的人算續約（同一則裡有人新加入、有人續約——2026-12-03 Gen.G「簽下 Duke、留任 Nova」：
        #   照「整則被連結的人都算」Duke 會從新加入變成續約；zh 改寫成不含「續約」兩字，Nova 又變回合約到期）。沒給就照舊：zh 有「續約」⇒ 整則被連結的人
        if (x.get("st") or "") == "official" and ("續約" in zh or x.get("resign")):
            y = re.search(r"(?:續約|延長)(?:到|至)?\s*(\d{4})", zh)
            for disp_ in (x.get("resign") or re.findall(r"‹[^|›]+\|([^›]+)›", zh)):
                resign.setdefault(key(disp_), y.group(1) if y else "")
                rs_sh.add(key(disp_))
                _rd(key(disp_), x.get("d") or "")
    # 新加入的宣布時間（「近 3 天」＝72 小時內，使用者 2026-11-23「應該是72小時內」）：陣容表的加入日來自效力紀錄、只有日期 ⇒
    #   改用最早一則講到他、而且是那一隊的官方消息（wiki 該隊 join／both；Sheep 官方、tags 有那隊 in）的發布時間（帶時分）
    join_ts = {}
    def _tsk(d_):   # 最早的那天；同一天有帶時分的就用帶時分的（Leaguepedia 很多消息只有日期，Sheep 推文有時分）
        return (d_[:10], 0 if len(d_) > 10 else 1, d_)
    def _jt(k_, t_, d_):
        if d_ and d_[:10] >= since and (not join_ts.get((k_, t_)) or _tsk(d_) < _tsk(join_ts[(k_, t_)])):
            join_ts[(k_, t_)] = d_
    for x in wiki or []:
        if x.get("kind") in ("join", "both") and x.get("team"):
            for pg_, nm_ in re.findall(r"‹([^|›]+)\|([^›]+)›", x.get("en") or ""):
                _jt(key(urllib.parse.unquote(pg_).replace("_", " ")), tkey(x["team"]), x.get("t") or x.get("d") or "")   # t＝X 貼文的發文時間
                _jt(key(nm_), tkey(x["team"]), x.get("t") or x.get("d") or "")
    for x in sheep or []:
        if (x.get("st") or "") == "official":
            ins = [tkey(t[1]) for t in (x.get("tags") or []) if len(t) > 2 and t[2] == "in" and t[1]]
            for nm_ in re.findall(r"‹[^|›]+\|([^›]+)›", (x.get("zh") or "") + " " + (x.get("en") or "")):
                for t_ in ins:
                    _jt(key(nm_), t_, x.get("d") or "")
    # ④c 合約到期、還沒宣布離隊（使用者 2026-11-19「教練的合約到期不要預設離隊啊，要是藍字」「GEN 就沒有任何宣布」）：
    #     wiki 在合約到期日自動記一筆 Leave（Kiin／Canyon／Lyn／Nova 都是 11/16），跟真的宣布離隊分不出來 ⇒
    #     離隊日＝合約到期日（±1 天）、之後沒加入別隊、也沒有官方「分道揚鑣／告別」消息的人留在原隊，合約欄顯示已到期（藍字）。
    #     官方公告「合約到期」（Gen.G announce that Kiin's contract has expired）也算宣布離隊（使用者確認 GEN 有發布）
    ann = set()
    for x in sheep or []:
        if (x.get("st") or "") != "official" or x.get("kind") not in ("leave", "both"):
            continue
        txt = (x.get("en") or "") + " " + (x.get("zh") or "")
        if not re.search(r"part(?:s|ed)? ways|farewell|depart|leaves? the|bid(?:s)? goodbye|contract (?:has )?expired|分道揚鑣|告別|道別|離開|離隊|合約到期", txt, re.I):
            continue
        outs = [tkey(t[1]) for t in (x.get("tags") or []) if len(t) > 2 and t[2] == "out" and t[1]]
        for nm_ in re.findall(r"‹[^|›]+\|([^›]+)›", txt):
            for o in outs:
                ann.add((key(nm_), o))
    # wiki 新聞的「X leaves」句（來源＝戰隊官方 X／FB 貼文）也是宣布離隊（使用者 2026-11-19「BRO 教練 Duke 應該是有宣佈離隊的 WIKI 上也有」）
    for x in wiki or []:
        if x.get("kind") not in ("leave", "both") or not x.get("team"):
            continue
        for sen in re.split(r"(?<=\.)\s+", x.get("en") or ""):
            if re.search(r"\bleaves?\b|\bdeparts?\b|parts? ways|contract (?:has )?expired", sen) and not re.search(r"leaves? for|joins", sen):
                for pg_, nm_ in re.findall(r"‹([^|›]+)\|([^›]+)›", sen):
                    ann.add((key(nm_), tkey(x["team"])))
                    ann.add((key(urllib.parse.unquote(pg_).replace("_", " ")), tkey(x["team"])))
    # 戰隊官方 Thank you／Farewell 文（PTT [情報]／[外絮] 轉貼，使用者 2026-11-19「CFO 的選手不是宣布離隊了嗎 那就不應該是藍字」）：
    #   標題認隊（縮寫／隊名），內文有點到名字的人＝官方宣布離隊；標題寫「全員」⇒ 該隊合約到期的人全部算
    fw = {}
    for f in farewell or []:
        ttl = f.get("title") or ""
        for tm in teams:
            al = {disp.get(tm, tm), tm, short.get(uc(tm), "")} | ({"KRX"} if "DRX" in tm else set())
            if any(a and re.search(r"(?<![A-Za-z0-9])" + re.escape(a) + r"(?![A-Za-z0-9])", ttl, re.I) for a in al):
                fw.setdefault(tkey(tm), []).append((ttl + "\n" + (f.get("body") or ""), "全員" in ttl, str(f.get("d") or "")[:10]))
    def _fw(pg, tm):
        n = re.sub(r"\s*\([^()]*\)$", "", pg)
        return any(a or re.search(r"(?<![A-Za-z0-9])" + re.escape(n) + r"(?![A-Za-z0-9])", t, re.I) for t, a, _d in fw.get(tkey(tm), []))
    def _fwd(pg, tm):
        """告別文「點名」這個人（不含只寫全員的）的日期；沒有回 ""。wiki 還沒記離隊時用（使用者 2026-11-24「為何Duro離隊的消息沒標示上去 還是綠字」：
        GEN 11/24 發 Thank You Duro，wiki 仍記他合約到 2027-11-15、沒有離隊紀錄 ⇒ 陣容表一直當他還在隊上）"""
        n = re.sub(r"\s*\([^()]*\)$", "", pg)
        # 只看公告本文：PTT 文末「--」之後是發文者自己的話（DCG Thank you 五人那篇，文末寫「看起來Pop9跟Feng會續留？」，剛好相反）
        ds = [d_ for t, _a, d_ in fw.get(tkey(tm), []) if re.search(r"(?<![A-Za-z0-9])" + re.escape(n) + r"(?![A-Za-z0-9])", re.split(r"\n--\s*(?:\n|$)", t)[0], re.I)]
        return max(ds) if ds else ""
    expired, lastev = {}, {}
    for x in rc:   # 新到舊
        k2 = (key(x["p"]), x["tm"])
        if k2 not in lastev:
            lastev[k2] = x
    # back＝本休賽期離隊後又回同一隊的人（KRX Naehyun：11/16 離隊、12/15 以選手兼教練回歸）。他本來就在今年名冊上 ⇒ 原本不算新加入，
    #   又查不到合約 ⇒ 被當成到期的舊人移去自由人（2026-12-16，複查員待人工）。換職位／續約重記的 Leave＋Join 相隔不到 7 天，不算
    back, _jn = set(), {}
    for x in rc:   # 新到舊：先碰到 Join 再碰到更早的 Leave
        k2, d_ = (key(x["p"]), x["tm"]), str(x.get("d") or "")[:10]
        if d_ < since:
            continue
        if x.get("dir") == "Join":
            _jn.setdefault(k2, d_)
        elif x.get("dir") == "Leave" and _jn.get(k2, "") > d_ and lastev[k2].get("dir") == "Join" and _days(d_, _jn[k2]) >= 7 \
                and not any(t_["lg"] == lg_of.get(x["tm"]) and t_["to"] <= d_ <= t_["end"] for t_ in TRIALS):
            back.add(k2)
    # annd＝本休賽期宣布離隊、還沒去別隊的人（使用者 2026-11-19「如果宣布離隊 但該隊沒有任何傳聞跟新簽約的消息 就是藍字加上刪除線」）
    #   ⇒ 主迴圈裡那個位置沒有新簽約／傳聞時留在格子（gone＝1，前端藍字刪除線）；有人補上就照舊進「上一位」
    annd = {}
    for (k, tm), x in lastev.items():
        d = (x.get("d") or "")[:10]
        ce = con.get((k, tm))
        if x.get("dir") != "Leave" or d < since:
            continue
        if (team_of.get(k) and team_of[k] != tm) or any(k in v for t2, v in allcur.items() if t2 != tm):
            continue   # 已經去別隊
        dd = (k, tkey(tm)) in ann or _fw(str(x["p"]), tm) or not ce or abs(_days(min(d, ce), max(d, ce))) > 1
        ro = x.get("ro") or ""
        pg = str(x["p"])
        disp_id = re.sub(r"\s*\([^()]*\)$", "", pg)
        if (key(disp_id), tkey(tm)) in ann:
            dd = True
        if k in loan and loan[k]["t"] != tm:
            continue   # 租借期滿歸隊的人：租借那隊的「離隊／到期」不算（他回母隊了）
        tgt = annd if dd else expired   # 宣布離隊（或不是合約到期那天走的）／合約到期未宣布
        rr = ROLE_OF.get(ro) if ro in ("Top", "Jungle", "Mid", "Bot", "Support") else None
        if rr:
            tgt.setdefault(tm, {}).setdefault(rr, []).append((disp_id, pg, ro))
        else:
            code = staff_code(ro, "")
            if code:
                tgt.setdefault(tm, {}).setdefault("COACH", []).append((disp_id, pg, ro, code))
    # ⑤ 傳聞
    rumor = succ_rekey(parse_sheep(sheep), succ)
    for o_, n_ in ren.items():   # 傳聞寫舊隊名（「→ Vivo Keyd Stars」）⇒ 併到新隊名的鍵
        for k_ in [k_ for k_ in rumor if k_[0] == tkey(o_)]:
            rumor[(tkey(n_), k_[1])] = sorted(rumor.get((tkey(n_), k_[1]), []) + rumor.pop(k_), key=lambda v: v["d"], reverse=True)
    for L_ in rumor.values():   # 租借歸隊的人：傳聞寫「來自租借那隊」的改成母隊
        for v_ in L_:
            m_ = loan.get(key(v_.get("p") or v_["n"])) or loan.get(key(v_["n"])) or loan_ob.get(key(v_.get("p") or v_["n"])) or loan_ob.get(key(v_["n"]))
            if m_ and v_.get("from") and tkey(v_["from"]) == tkey(m_["lb"]):
                v_["from"] = m_["t"]
    # 傳聞人選沒寫原隊的（陣容整理文、PTT 沒填）⇒ 查 wiki 現在掛在哪一隊補上：小框「來自」、消息的原隊欄用得到，
    #   評分也靠它判斷是不是次級聯賽上來的（使用者 2026-11-20「次級上來且沒有一軍出賽紀錄的選手 應該比中位數低 10 分左右」）
    need = sorted({v["p"] for L in rumor.values() for v in L if v.get("p") and not v.get("from")})
    if need:
        try:
            rows = []
            for part_ in _batches(need):
                rows += cargo({"tables": "Players", "fields": "Players.OverviewPage=pg,Players.Team=tm",
                               "where": "Players.OverviewPage IN " + _in(part_), "limit": "500", "format": "json"})
            cur_tm = {key(x["pg"]): x["tm"] for x in rows if x.get("tm")}
            for L in rumor.values():
                for v in L:
                    t_ = cur_tm.get(key(v.get("p") or ""))
                    if not v.get("from") and t_ and tkey(t_) != tkey(v["tm"]):
                        v["from"] = t_
        except Exception as e:
            print(f"   傳聞人選原隊查詢失敗：{type(e).__name__} {str(e)[:100]}")
    # 連頁名都沒有的（Sheep 陣容整理文只有 ID）⇒ 用 ID＋路線找：同 ID 同路線、現在有隊的剛好一位才認
    need = sorted({v["n"] for L in rumor.values() for v in L if not v.get("from")})
    if need:
        try:
            rows = []
            for i in range(0, len(need), 40):
                rows += cargo({"tables": "Players", "fields": "Players.ID=id,Players.Team=tm,Players.Role=ro",
                               "where": "Players.ID IN " + _in(need[i:i + 40]) + " AND Players.Team IS NOT NULL", "limit": "500", "format": "json"})
            for L in rumor.values():
                for v in L:
                    if v.get("from"):
                        continue
                    c_ = {x["tm"] for x in rows if key(str(x["id"])) == key(v["n"]) and ROLE_OF.get((x.get("ro") or "").split(",")[0].strip()) == v["rr"] and x.get("tm")}
                    if len(c_) == 1 and tkey(next(iter(c_))) != tkey(v["tm"]):
                        v["from"] = next(iter(c_))
        except Exception as e:
            print(f"   傳聞人選原隊（依 ID）查詢失敗：{type(e).__name__} {str(e)[:100]}")
    # 還是沒有的（已經離隊的自由球員，Players.Team 是空的）⇒ 最後一段效力紀錄（Tenures）的那一隊
    need = sorted({(v.get("p") or v["n"]) for L in rumor.values() for v in L if not v.get("from")})
    if need:
        try:
            rows = []
            for i in range(0, len(need), 40):
                rows += cargo({"tables": "Tenures", "fields": "Tenures.Player=p,Tenures.Team=tm,Tenures.DateJoin=dj",
                               "where": "Tenures.Player IN " + _in(need[i:i + 40]), "order_by": "Tenures.DateJoin", "limit": "5000", "format": "json"})
            last_tm = {}
            for x in rows:
                if x.get("tm") and x.get("dj"):
                    last_tm[key(x["p"])] = x["tm"]   # 依加入日排序，後面的蓋前面的
            for L in rumor.values():
                for v in L:
                    t_ = last_tm.get(key(v.get("p") or v["n"]))
                    if not v.get("from") and t_ and tkey(t_) != tkey(v["tm"]):
                        v["from"] = t_
        except Exception as e:
            print(f"   傳聞人選原隊（依效力紀錄）查詢失敗：{type(e).__name__} {str(e)[:100]}")
    # 租借期滿回二隊的人（loan_ob）：上面三段補出來的原隊會是租借那一隊（最後一段效力紀錄）⇒ 補完之後再改成母隊一次
    for L_ in rumor.values():
        for v_ in L_:
            m_ = loan_ob.get(key(v_.get("p") or v_["n"])) or loan_ob.get(key(v_["n"]))
            if m_ and v_.get("from") and tkey(v_["from"]) == tkey(m_["lb"]):
                v_["from"] = m_["t"]
    # 傳出要去別隊的人（使用者 2026-11-19「如果合約還在但有傳出可能去別隊 上綠色」）：名字 → 最新一則傳聞（目的地＝傳聞的隊）
    rum_names = {key(v["n"]) for L in rumor.values() for v in L} | {key(v["p"]) for L in rumor.values() for v in L if v.get("p")}
    rum_out = {}
    for v in sorted((v for L in rumor.values() for v in L if v["st"] == "rumor"), key=lambda v: v["d"], reverse=True):   # 新的在前，最多三隊
        for k_ in {key(v["n"])} | ({key(v["p"])} if v.get("p") else set()):
            rum_out.setdefault(k_, []).append(v)

    def _same(ro, pg):
        """這則傳聞講的是不是這個人：key() 會把消歧義括號去掉，同名的兩個人會撞在一起——兩邊的頁名都帶括號而且不一樣 ⇒ 是另一個人。
        （2026-11-21 巴西傳聞：FURIA 洽談自家青訓的 Feng (Brenno Martins)，不能讓 DCG 的 Feng (Chen Chun-Feng) 變成「可能轉會」）"""
        a, b = str(ro.get("p") or "").replace("_", " ").strip().lower(), str(pg or "").replace("_", " ").strip().lower()
        return not (a and b and "(" in a and "(" in b and a != b)
    lv_out = {}
    for v in sorted(LEAVE_RUMORS, key=lambda v: v["d"], reverse=True):
        for k_ in {key(v["n"])} | ({key(v["p"])} if v.get("p") else set()):
            lv_out.setdefault(k_, []).append(v)

    def _lv(keys, tm_, pg, after=""):
        """這個人在這一隊的離隊傳聞（沒寫去向）：after＝官方續約日，續約之後才出來的傳聞才算"""
        for k_ in keys:
            L_ = [{"to": "", "d": ro["d"][:10], "tip": ro["tip"], **({"src": ro["src"]} if ro.get("src") else {}), **({"u": ro["u"]} if ro.get("u") else {})}
                  for ro in lv_out.get(k_) or [] if tkey(ro["tm"]) == tkey(tm_) and ro["d"][:10] >= since and ro["d"][:10] > after and _same(ro, pg)]
            if L_:
                return L_
        return []
    out = []
    trial_out = []   # 臨時名單到期的人：[(隊, 路線, ID, 頁名, 到期日)]，FA 那段會用
    trial_late = set()   # 下面補的人：已經是別隊候選的（Hery 的原隊是 OMG）不覆蓋
    # wiki 之後補記了「臨時替補離隊」的人（11/13）已經不在現任名單 ⇒ 下面的格子迴圈碰不到他們，這裡照異動紀錄補（UP 的 LP 等人整個消失，2026-12-20）
    for x in rc:
        d_ = str(x.get("d") or "")[:10]
        rr_ = ROLE_OF.get(str(x.get("ro") or ""), "")
        t_ = next((t for t in TRIALS if t["lg"] == lg_of.get(x["tm"]) and t["from"] <= d_ <= t["to"] and t["end"] < today), None)
        if t_ and x.get("dir") == "Join" and rr_ in LANES and lastev[(key(x["p"]), x["tm"])].get("dir") == "Leave" \
                and key(x["p"]) not in {key(p) for v in prev.get(x["tm"], {}).values() for p in v}:
            trial_out.append((x["tm"], rr_, re.sub(r"\s*\([^()]*\)$", "", str(x["p"])), str(x["p"]), t_["end"]))
            trial_late.add((key(x["p"]), x["tm"]))
    for tm in teams:
        c = cur.get(tm, {})
        prevkeys = {key(p) for v in prev.get(tm, {}).values() for p in v}
        rows, gone = {}, {}
        msr = {}   # 被格子規則移到上一位的教練 → 原本的職稱代碼（psr 用；主教練欄／後勤欄）
        for rr in LANES + ["COACH"]:
            cell = []
            ppl = c.get(rr, [])
            hk = {key(p[1]) for p in ppl}
            ppl = ppl + [p for p in expired.get(tm, {}).get(rr, []) if key(p[1]) not in hk]   # 合約到期未宣布離隊的也列（藍字）
            srole = {}
            if rr == "COACH":   # 只列主教練／教練／戰略教練／路線教練／分析師（使用者 2026-11-19），依序排
                keep = []
                for p in ppl:
                    s = p[3] if len(p) > 3 else staff_code(news_role.get(key(p[1])) or joined.get((key(p[1]), tm), ("", ""))[1], p[2])   # Tenures 來的已帶職稱代碼
                    if s:
                        srole[p[1]] = s; keep.append(p)
                ppl = sorted(keep, key=lambda p: STAFF_ORDER.index(srole[p[1]]))
                # 主教練已經有現任的（HLE Mowgli 升主教練）⇒ 合約到期的舊主教練（Homme）當作離任，移到上一位
                exk = {key(p[1]) for p in expired.get(tm, {}).get("COACH", [])}
                if any(srole[p[1]] == "HC" and key(p[1]) not in exk for p in ppl):
                    old = [p for p in ppl if srole[p[1]] == "HC" and key(p[1]) in exk]
                    gone.setdefault("COACH", []).extend(p[1] for p in old)
                    ppl = [p for p in ppl if p not in old]
            for pid, pg, *_ in ppl:
                k = key(pg)
                e = {"n": pid, "p": pg}
                if any(tkey(a_) == tkey(tm) and b_ == rr and key(c_) == k for a_, b_, c_ in SUBS):
                    e["sb"] = 1   # 替補：前端排在同一路先發後面、小框寫替補
                if srole.get(pg):
                    e["sr"] = srole[pg]
                if con.get((k, tm)):
                    e["c"] = con[(k, tm)]
                if k in loan and loan[k]["t"] == tm:
                    e["lb"] = {"t": loan[k]["lb"], "e": loan[k].get("e") or ""}   # 租借到哪隊、哪天期滿（小框寫「租借到 IG，2026/11/17 期滿歸隊」）
                lx_ = k in loan and tkey(loan[k]["lb"]) == tkey(tm)
                if lx_:
                    e["lx"] = {"t": loan[k]["t"], "e": loan[k].get("e") or ""}   # 租借隊那格：藍字「租借到期」、小框寫回哪隊
                    if loan[k].get("e"):
                        e["c"] = loan[k]["e"]
                _rsok = lambda k_: k_ in resign and (k_ in rs_sh or k_ not in rs_pg or str(pg).replace("_", " ").strip().lower() in rs_pg[k_] or "(" not in str(pg))
                if _rsok(k) or _rsok(key(pid)):
                    e["rs"] = resign.get(k, resign.get(key(pid), "")) or "1"
                    if resign_d.get(k) or resign_d.get(key(pid)):
                        e["rsd"] = resign_d.get(k) or resign_d.get(key(pid))
                jd = joined.get((k, tm), ("", ""))[0]
                tr_ = next((t_ for t_ in TRIALS if t_["lg"] == lg_of.get(tm) and t_["from"] <= jd <= t_["to"] and t_["end"] < today), None) if (jd and k not in prevkeys and "rs" not in e) else None
                if tr_:
                    # 臨時名單（見 TRIALS）：到期自動離隊，不列在隊伍格子；選手記下來，到期後列進該聯賽的 FA
                    #   （使用者 2026-11-21「LPL 新生訓練場的臨時名單的那批選手 11/15算合約到期後 也要移動到FA區」）。教練不列
                    if rr != "COACH":
                        trial_out.append((tm, rr, pid, pg, tr_["end"]))
                    continue
                if (k, tm) in back and rr != "COACH" and "rs" not in e:   # 選手離隊後又簽回原隊＝續約，不是新加入（同使用者 2026-12-01 Kiaya、Artemis「這是續約吧」；DSG Srtty）
                    e["rs"] = "1"
                    e["rsd"] = jd
                if jd >= since and (k not in prevkeys or (k, tm) in back) and "rs" not in e:   # 續約／換職位也會記一筆 Join ⇒ 2026 名冊上本來就在的不算新加入
                    e["new"] = jd
                    if join_ts.get((k, tkey(tm))) or join_ts.get((key(pid), tkey(tm))):
                        e["nat"] = join_ts.get((k, tkey(tm))) or join_ts.get((key(pid), tkey(tm)))   # 宣布時間（帶時分）
                        if e["nat"][:10] < jd:   # 臨時名單那次的公告（Benny 11/06）不算，2026-12-22
                            del e["nat"]
                    if origin.get(k) and (k, tm) not in back:   # 回歸的人原隊就是這隊（改名前的 DRX），不寫
                        e["from"] = origin[k]
                # 升職（使用者 2026-11-20「教練或分析師轉成主教練的標紫色叫做升職，從二隊三隊上到一隊的也是」）：
                #   本休賽期 wiki 記「X to Head Coach」的人；或原隊是同組織的二隊／青訓（隊名第一個字相同＋Academy／Challengers／Youth…）
                if k in promo_hc or (e.get("from") and _sister(e["from"], tm)):
                    e["pm"] = promo_hc.get(k) or 1   # 字串＝職稱異動；1＝從二隊／青訓上調（原隊在 from）
                    if promo_d.get(k):
                        e["pmd"] = promo_d[k]   # 升職消息日（上調的用 new＝加入日）
                # 今年沒替這隊上過場的選手不列（使用者 2026-11-19「G2 Sola 是簽來當 co-stream 實況主的…沒上過場的都不應該出現在名單」）；新人不套
                #     本休賽期有官方續約消息的不套（NS Calix 今年沒上場但續約到 2028，是明年的人）
                if rr != "COACH" and "new" not in e and "rs" not in e and played is not None and (k, tkey(tm)) not in played and (key(pid), tkey(tm)) not in played:
                    continue
                ros = []
                for ro in ([] if lx_ else (rum_out.get(k) or rum_out.get(key(pid)) or [])):
                    if succ_old.get(tkey(ro["tm"]), tkey(ro["tm"])) != tkey(tm) and ro["d"][:10] >= since and _same(ro, pg):   # 傳聞去接手隊（OPT）＝留在這一列，不算要走
                        o = {"to": ro["tm"], "d": ro["d"][:10], "tip": ro["tip"]}
                        if ro.get("src"):
                            o["src"] = ro["src"]
                        if ro.get("u"):
                            o["u"] = ro["u"]
                        ros.append(o)
                # 離隊傳聞（沒寫去向）：本休賽期官方續約過的人，要續約之後才出來的傳聞才算
                ros = [] if lx_ else sorted(ros + _lv((k, key(pid)), tm, pg, (e.get("rsd") or "9999")[:10] if e.get("rs") else ""), key=lambda o: o["d"], reverse=True)
                if ros:
                    e["ro"] = ros[0]   # 前端：合約還在才上綠色；ro＝最新一則
                    if len(ros) > 1:
                        e["ros"] = ros[:3]   # 最多三支傳聞隊伍（新的在前）
                if pg in alias.values():
                    e["_al"] = [a_ for a_, b_ in alias.items() if b_ == pg]   # 舊名／新名：attach_tenures 掛效力時一起比，用完拿掉
                cell.append(e)
            have = {key(e["p"]) for e in cell} | {key(e["n"]) for e in cell}
            for rmr in rumor.get((tkey(tm), rr), []):
                if key(rmr["n"]) in have:
                    # 傳聞「原隊→原隊」（續約／留隊的傳聞，PTT 條目 mv 寫同一隊）而他本來就在這一格（合約到期的藍字）⇒ 傳聞掛到他身上，
                    #   規則②才不會因為同格另有傳聞人選把他當到期的人移走（使用者 2026-12-12「Bin 與 Daeny 已和 BLG 續約 結果BLG沒有BIN」：Keshi 傳聞進來把 Bin 擠到 FA）
                    if rmr["st"] == "rumor" and rmr.get("from") and tkey(rmr["from"]) == tkey(tm):
                        for e in cell:
                            if key(rmr["n"]) in (key(e.get("p") or ""), key(e["n"])) and not any(k_ in e for k_ in ("new", "rs", "tip", "pm")) and (not e.get("c") or e["c"] < today or (rr == "COACH" and rmr.get("sr") == "HC" and e.get("sr") != "HC")):   # 合約還在的人本來就留在格子，不用掛（JiaQi、Poby）；隊內升主教練的傳聞例外（2026-12-14 KC Zeph）
                                e.update({"tip": rmr["tip"], "d": rmr["d"][:10], "r": 1, "from": tm, "stay": 1, "_dt": rmr["d"], "_g": e.get("gone")})
                                for k_ in ("src", "u"):
                                    if rmr.get(k_):
                                        e[k_] = rmr[k_]
                                if rr == "COACH" and rmr.get("sr"):
                                    e["sr"] = rmr["sr"]
                                e.pop("gone", None)
                    continue
                ot = team_of.get(key(rmr["n"]))
                if ot and ot != tm and joined.get((key(rmr["n"]), ot), ("", ""))[0] >= rmr["d"][:10]:
                    continue   # 傳聞之後他已官宣去別隊
                e = {"n": rmr["n"], "p": rmr.get("p") or "", "tip": rmr["tip"], "d": rmr["d"][:10]}
                if rr == "COACH" and rmr.get("sr"):
                    e["sr"] = rmr["sr"]   # 傳聞的是主教練（PTT 條目的 hc 名單）⇒ 前端放進主教練欄；沒標的照舊在後勤欄
                if rmr.get("src"):
                    e["src"] = rmr["src"]
                if rmr.get("u"):
                    e["u"] = rmr["u"]   # 來源網址（小框的來源名稱點了開原文；使用者 2026-11-20「Sheep 的來源就寫 SE 然後超連結」）
                if rmr["st"] == "rumor":
                    e["r"] = 1
                if rmr.get("from"):
                    e["from"] = rmr["from"]
                # 留隊傳聞的人 wiki 已記官方續約 ⇒ 直接算續約（IG 的 Kezman 職稱是 Supervisor，現任教練名單不收，只剩傳聞那一則，2026-12-20）
                if e.get("r") and tkey(e.get("from") or "") == tkey(tm) and key(e["p"] or e["n"]) in resign and (key(e["p"] or e["n"]) in rs_sh or key(e["p"] or e["n"]) not in rs_pg or "(" not in str(e["p"] or "") or str(e["p"]).replace("_", " ").strip().lower() in rs_pg[key(e["p"] or e["n"])]):
                    k9_ = key(e["p"] or e["n"])
                    e = {"n": e["n"], "p": e["p"], "rs": resign[k9_] or "1", **({"rsd": resign_d[k9_]} if resign_d.get(k9_) else {}), **({"sr": e["sr"]} if e.get("sr") else {})}
                    if con.get((k9_, tm)):
                        e["c"] = con[(k9_, tm)]
                e["_dt"] = rmr["d"]
                cell.append(e)
            # 隊伍沒主教練 ⇒ 第一個傳出來的教練就是主教練（使用者 2026-12-12「隊伍沒教練 第一個傳出來的就是主教練」：WE Mafa、UP Benny）
            #   有主教練＝格子裡有 sr=HC 而且不是已宣布離隊、也不是合約已到期的舊人（新人／傳聞都算）
            if rr == "COACH":
                def _hc_live(e):
                    if e.get("sr") != "HC" or e.get("gone"):
                        return False
                    if e.get("r") or e.get("new") or e.get("pm") or e.get("rs"):
                        return True
                    return not (e.get("c") and e["c"] < today)
                if not any(_hc_live(e) for e in cell):
                    rc_ = [e for e in cell if e.get("r") and not e.get("sr") and not e.get("stay")]
                    if rc_:
                        min(rc_, key=lambda e: str(e.get("_dt") or e.get("d") or ""))["sr"] = "HC"
            # 三天原則套到同一格（使用者 2026-12-12「IG教練有兩人 但超過三天沒新消息 應該只顯示最新的BIGWEI吧 以前有講過」）：
            #   主教練格有兩則以上傳聞時，最新那則一直留，較舊的從自己那則算起滿 72 小時就不列。
            #   掛在原本那個人身上的留隊傳聞（stay）過期 ⇒ 拿掉傳聞、回到原本的藍字，交給下面的規則照舊處理
            import datetime as _dtc
            def _agec(d):
                for fmt_, n_ in (("%Y-%m-%d %H:%M", 16), ("%Y-%m-%d", 10)):
                    try:
                        return (_dtc.datetime.now() - _dtc.datetime.strptime(str(d)[:n_], fmt_)).total_seconds() / 3600
                    except ValueError:
                        pass
                return 0
            for grp_ in ([e for e in cell if e.get("r") and e.get("sr") == "HC"], [e for e in cell if e.get("r") and rr != "COACH"] if any(e.get("stay") for e in cell) else []):   # 只套主教練（一隊一位）；選手格子試過一起套，會拿掉 20 多則（NAVI 中路 Poby 頂掉 Karis），使用者只講教練
                if len(grp_) < 2:
                    continue
                top_ = max(str(e.get("_dt") or e.get("d") or "") for e in grp_)
                for e in grp_:
                    dt_ = str(e.get("_dt") or e.get("d") or "")
                    if dt_ < top_ and _agec(dt_) > 72 and (grp_[0].get("sr") == "HC" or e.get("stay")):   # 選手格只動掛上去的留隊傳聞（TheShy 11/28 vs Zika 12/08），其他並列的傳聞人選照舊
                        if e.get("stay"):
                            for k_ in ("tip", "r", "from", "stay", "src", "u", "d"):
                                e.pop(k_, None)
                            if e.get("_g"):
                                e["gone"] = e["_g"]
                        else:
                            cell.remove(e)
            for e in cell:
                e.pop("_dt", None); e.pop("_g", None); e.pop("stay", None)
            # 使用者 2026-11-19「如果該路線有新加入的選手，舊的就當作離隊」：選手路線有官方新人（wiki 新加入或 Sheep 官方消息）
            # ⇒ 同格原有的人移到「上一位」（傳聞不算新人；教練欄不套）
            # 2026-12-03 使用者「現在把選手區的規則都套用到教練區」：下面三條教練欄也套，單位＝主教練一組、後勤一組（前端的兩欄），各自當成一「路」。
            #   原本：①③ 教練欄不套；② 只套主教練那一組（使用者 2026-12-02「GrabbZ 應該不顯示 因為合約到期＋有傳聞新人」），
            #   後勤因為「好幾個人並列，來一個新教練不代表舊的要走」沒套——使用者這次明講都要套。
            moved = []

            def _lane_rules(cell):
                """一「路」的三條規則 ⇒（留在格子的人, 移到上一位的人）"""
                moved = []
                # ① 使用者 2026-11-19「如果該路線有新加入的選手，舊的就當作離隊」：這一路有官方新人（wiki 新加入或 Sheep 官方消息）
                #   ⇒ 同格原有的人移到「上一位」（傳聞不算新人）
                if any(("new" in e or ("tip" in e and "r" not in e)) for e in cell):
                    # 使用者 2026-11-20「如果有新加入 那麼同路線的傳聞都清掉」「只留下二隊三隊的晉升傳聞以及本來就在陣容的人」：
                    #   官方新人已經定了 ⇒ 這一路其他「外面的人要來」的傳聞不再列（DK 上路 Doran 官宣後，其餘人選拿掉）；
                    #   留下：同組織二隊／青訓要升上來的傳聞（Jaehyuk）、本來就在陣容且合約還在的人（合約到期／查不到合約的照舊移到上一位）
                    def _keep(e):
                        if "new" in e or ("tip" in e and "r" not in e) or "rs" in e or "pm" in e or "lx" in e:
                            return True
                        if "r" in e:
                            return bool(e.get("from") and _sister(e["from"], tm))
                        return bool(e.get("c") and e["c"] >= today)
                    moved = [e["p"] or e["n"] for e in cell if "tip" not in e and not _keep(e)]
                    cell = [e for e in cell if _keep(e)]
                # ② 同一路有新加入或續約的人 ⇒ 合約到期的人不再顯示，移上一位（使用者 2026-11-20「例如 BFX 的中路」）
                #   2026-11-20 再加：有「傳聞的人要進來」也一樣（使用者「如果該隊路線原選手離隊或合約到期 同時又有傳聞的選手進來 那就不顯示」：
                #   JDG 打野 JunJia／xiaofang 合約到期＋Kanavi／Tarzan 傳聞 ⇒ 格子只留傳聞的兩位，原本的移到上一位）
                #   升任的人（pm：隊內教練升主教練，多半查不到合約）不算舊人
                if any(("new" in e or "rs" in e or "tip" in e) for e in cell):
                    old_ = [e for e in cell if not any(k_ in e for k_ in ("new", "rs", "tip", "pm", "lx")) and (not e.get("c") or e["c"] < today)]   # 合約無紀錄也算到期（使用者 2026-11-20）
                    if old_:
                        moved += [e["p"] or e["n"] for e in old_]
                        cell = [e for e in cell if e not in old_]
                # ②b 手動名單 DROPS：使用者指定不留在原隊格子的合約到期者 ⇒ 移上一位＋自由人；之後官方續約（rs）就自動回來
                drop_ = [e for e in cell if not any(k_ in e for k_ in ("new", "rs", "tip", "pm", "lx")) and (not e.get("c") or e["c"] < today)
                         and (tkey(tm), rr, key(e["p"] or e["n"])) in {(tkey(a_), b_, key(c_)) for a_, b_, c_ in DROPS}]
                moved += [e["p"] or e["n"] for e in drop_]
                cell = [e for e in cell if e not in drop_]
                # ③ 綠字（合約還在、傳出要去別隊）的人：同一路還有別人的傳聞或新加入 ⇒ 視為離隊，格子不顯示、移到上一位，
                #   並列進該聯賽的自由人（仍是綠字）（使用者 2026-11-20「有綠字時 同路線如果還有別人傳聞或新加入 綠字的就不顯示 默認離隊 但還是綠字 並且這種綠字的人要擺到FA」）
                grn = [e for e in cell if e.get("ro") and not any(k_ in e for k_ in ("new", "rs", "pm", "tip", "r", "gone", "lb"))]   # lb＝租借期滿歸隊的人留在母隊格子（使用者 2026-11-26「在TES的部分要是綠字」）
                # 2026-12-02 使用者「Castle 這種合約還在 但有離隊傳聞的 都幫我放到FA」「並且不顯示」：合約還在（c ≥ 今天）的綠字不管同一路有沒有別人，
                #   一律移出原隊格子、只列在自由人；合約已到期／無紀錄的照舊（同一路有別人的傳聞或新加入才移出，否則留在格子藍字）
                if not any(("new" in e or "tip" in e) for e in cell if e not in grn):
                    grn = [e for e in grn if e.get("c") and e["c"] >= today]
                if grn:
                    for e in grn:
                        green_out.add((key(e["p"] or e["n"]), tm))
                    moved += [e["p"] or e["n"] for e in grn]
                    cell = [e for e in cell if e not in grn]
                return cell, moved

            if rr == "COACH":
                parts_ = []
                for sub_ in ([e for e in cell if e.get("sr") == "HC"], [e for e in cell if e.get("sr") != "HC"]):
                    sr_of_ = {(e["p"] or e["n"]): (e.get("sr") or "C") for e in sub_}
                    sub_, mv_ = _lane_rules(sub_)
                    # 2026-12-03 使用者「但現在後勤區的藍字也直接不顯示 放到FA區」：後勤那一組，藍字（合約到期／無紀錄、沒有續約、新加入、升任、
                    #   傳聞去向）的人不管同組有沒有新人，一律移出格子（上一位）、只列自由人。主教練那一組不套（使用者只講後勤）
                    if sub_ and sub_[0].get("sr") != "HC":
                        blue_ = [e for e in sub_ if not any(k_ in e for k_ in ("new", "rs", "tip", "pm", "lx", "r", "gone", "ro")) and (not e.get("c") or e["c"] < today)]
                        mv_ = mv_ + [e["p"] or e["n"] for e in blue_]
                        sub_ = [e for e in sub_ if e not in blue_]
                    for p_ in mv_:
                        msr[key(p_)] = sr_of_.get(p_, "C")   # 上一位要知道他原本是主教練還是後勤（前端分兩欄）
                        staff_moved.add((key(p_), tm))        # 被規則移出格子的教練 ⇒ 比照選手列進自由人
                    parts_ += sub_
                    moved += mv_
                cell = parts_
            else:
                cell, moved = _lane_rules(cell)
            if moved:
                gone.setdefault(rr, []).extend(moved)
            # 宣布離隊、這個位置還沒有新簽約也沒有傳聞 ⇒ 留在格子、標 gone（藍字刪除線）；教練分 主教練／後勤 兩組各自看
            have = {key(e["p"]) for e in cell} | {key(e["n"]) for e in cell}
            grp = (lambda c: "HC" if c == "HC" else "S") if rr == "COACH" else (lambda c: "")
            filled = {grp(e.get("sr", "")) for e in cell if "new" in e or "tip" in e or "rs" in e}   # 有新加入／續約／傳聞就不列（BFX 中路 Daystar）
            if rr == "COACH" and any(e.get("sr") == "HC" for e in cell):
                filled.add("HC")   # 主教練只有一位：已有現任（HLE Mowgli 升任）就不再列刪除線的舊主教練（Homme）
            for p in annd.get(tm, {}).get(rr, []):
                pid, pg = p[0], p[1]
                k = key(pg)
                code = p[3] if len(p) > 3 else ""
                if k in have:
                    continue
                if rr != "COACH" and played is not None and (k, tkey(tm)) not in played and (key(pid), tkey(tm)) not in played:
                    continue
                if grp(code) in filled:
                    # 格子不列，但要進上一位 ⇒ 照樣列自由人（2026-12-12：WE 打野 Monki 掛上留隊傳聞後，12/08 宣布離隊的 Tyrion 不在上季最後名單裡，整個人從陣容表消失）
                    if rr != "COACH":
                        gone.setdefault(rr, []).append(pg)
                    continue
                e = {"n": pid, "p": pg, "gone": 1}
                if code:
                    e["sr"] = code
                if con.get((k, tm)):
                    e["c"] = con[(k, tm)]
                cell.append(e); have.add(k)
            # 選手位置整格空（顯示 –）、原本的人只是離隊、沒有他的傳聞也沒去別隊 ⇒ 一樣留格子藍字刪除線
            #   （使用者 2026-11-20「本來的選手只是離隊 還沒有任何傳聞與加入別隊的消息 那就用藍字+刪除線」；含轉會期前就走的，如 TT 9/30）
            if rr != "COACH" and not cell:
                stay = {key(pg) for v in c.values() for _, pg, *_ in v} | allcur.get(tm, set())
                for pg in prev.get(tm, {}).get(rr, []):
                    k = key(pg)
                    pid = re.sub(r"\s*\([^()]*\)$", "", pg)
                    if k in stay or k in have or key(pid) in rum_names or k in rum_names:
                        continue
                    if (team_of.get(k) and team_of[k] != tm) or any(k in v for t2, v in allcur.items() if t2 != tm) \
                            or any(kk == k and t2 != tm and jd_[0] >= since for (kk, t2), jd_ in joined.items()):
                        continue   # 已經去別隊
                    e = {"n": pid, "p": pg, "gone": 1}
                    if con.get((k, tm)):
                        e["c"] = con[(k, tm)]
                    cell.append(e); have.add(k)
            if rr == "COACH":
                cell.sort(key=lambda e: STAFF_ORDER.index(e["sr"]) if e.get("sr") in STAFF_ORDER else 9)
            if cell:
                rows[rr] = cell
        pv = {}
        for rr in LANES + ["COACH"]:
            # 還在隊上的人不是「上一位」（使用者 2026-11-19「Ratis 沒說離開 GZ，他是教練」：職稱不在五種裡沒顯示，不代表離隊）
            gk = {key(g) for g in gone.get(rr, [])}
            here = {key(e["p"]) for e in rows.get(rr, [])} | {key(pg) for v in c.values() for _, pg, *_ in v if key(pg) not in gk} \
                | (allcur.get(tm, set()) - gk)
            seen, L = set(), []
            for p in gone.get(rr, []) + prev.get(tm, {}).get(rr, []):   # 被新人擠掉的排前面
                if key(p) not in here and key(p) not in seen:
                    seen.add(key(p)); L.append(p)
            pv[rr] = L
        # 上一位教練也帶職稱（使用者 2026-11-19「教練分成兩欄 主教練 跟後勤」⇒ 前端要知道放哪一欄）
        gk = {key(g) for g in gone.get("COACH", [])}
        psr = {p: (msr.get(key(p)) or "HC" if key(p) in gk else (staff_code(joined.get((key(p), tm), ("", ""))[1], prole.get((tm, p), "")) or "C"))
               for p in pv.get("COACH", [])}
        pv = {rr: v for rr, v in pv.items() if v}
        out.append({"tm": tm, "nm": disp[tm], "lg": lg_of[tm], "r": rows, "prev": pv, **({"nt": 1, "sh": newt[tm]} if tm in newt else {"sh": short[uc(tm)]} if tm in reg and short.get(uc(tm)) else {}),
                    "_still": sorted({key(g) for v in gone.values() for g in v} - {key(p_[1]) for v_ in annd.get(tm, {}).values() for p_ in v_}
                                     - {key(g) for v in gone.values() for g in v if _fwd(str(g), tm)}), "_psr": psr,   # 官方告別文點名的人不算「還在隊上」
                    "_pc": {p_: con[(key(p_), tm)] for v_ in pv.values() for p_ in v_ if con.get((key(p_), tm))}})   # 已宣布離隊的不算還在隊上；_pc＝上一位的合約到期日   # 被新人擠掉、其實還在隊上的（add_tenure 用完拿掉）
    # 已退役的人不留在格子裡（使用者 2026-11-20「Evi 已經退役 那格應該改成 -…有退役的都改成這樣」）：
    #   格子裡沒有新身分（新加入／續約／傳聞／升職）的人＋上一位，向 Players.IsRetired 查；退役的從格子拿掉、放進上一位並標 ret
    global RETIRED
    RETIRED = {}
    try:
        cand = sorted({e["p"] for x in out for L in x["r"].values() for e in L if e.get("p") and not any(k_ in e for k_ in ("new", "rs", "tip", "r", "pm"))}
                      | {p for x in out for v in x["prev"].values() for p in v})
        rset = {}
        for part_ in _batches(cand):
            for y in cargo({"tables": "Players", "fields": "Players.OverviewPage=pg,Players.ID=id,Players.Role=ro",
                            "where": "Players.OverviewPage IN " + _in(part_) + " AND Players.IsRetired=1", "limit": "500", "format": "json"}):
                rset[key(y["pg"])] = (y["pg"], str(y.get("id") or y["pg"]), ROLE_OF.get((y.get("ro") or "").split(",")[0].strip()) or "")
        # 手動退役名單 transfers_ret_manual.json（官方已宣布、wiki 還沒標 IsRetired：paiN 的 CarioK，使用者 2026-11-21）
        try:
            import io as _io, json as _json
            _p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "transfers_ret_manual.json")
            if os.path.exists(_p):
                for m_ in _json.load(_io.open(_p, encoding="utf-8")):
                    rset.setdefault(key(m_["p"]), (m_["p"], m_.get("id") or m_["p"], m_.get("rr") or ""))
        except Exception as e:
            print(f"   手動退役名單讀取失敗：{type(e).__name__} {str(e)[:80]}")
        RET_KEYS.clear(); RET_KEYS.update(rset)
        for x in out:
            rk_ = set()
            for rr in list(x["r"]):
                keep_ = []
                for e in x["r"][rr]:
                    if key(e.get("p") or "") in rset and not any(k_ in e for k_ in ("new", "rs", "tip", "r", "pm")):
                        if e["p"] not in x["prev"].get(rr, []):
                            x["prev"].setdefault(rr, []).insert(0, e["p"])
                        rk_.add(key(e["p"]))
                        # 退役時還在這隊格子裡（合約還在這隊）＝在這隊退役，優先於只在別隊「上一位」出現的（使用者 2026-11-24「hena是在png退役的」：
                        #   季中從 UP 去 paiN，兩隊的上一位都有他，原本照隊伍順序先碰到 UP）
                        if rr != "COACH":
                            RETIRED[key(e["p"])] = rset[key(e["p"])] + (x["nm"], x["lg"])
                    else:
                        keep_.append(e)
                if keep_:
                    x["r"][rr] = keep_
                else:
                    x["r"].pop(rr)
            for rr, v in x["prev"].items():
                for p in v:
                    if key(p) in rset:
                        rk_.add(key(p))
                        if rr != "COACH":
                            RETIRED.setdefault(key(p), rset[key(p)] + (x["nm"], x["lg"]))
            x["_ret"] = sorted(rk_)
            x["_still"] = [k_ for k_ in x.get("_still", []) if k_ not in rk_]
    except Exception as e:
        print(f"   退役查詢失敗：{type(e).__name__} {str(e)[:100]}")
    # ── 每個聯賽一列「FA」（自由球員；使用者 2026-11-20「每個聯賽用一個隊伍格當作 FA 自由人的意思 把去年一級聯賽有參賽過 但目前合約到期或離隊的都列入」）──
    #   來源＝各隊格子裡「已宣布離隊／合約到期（含查不到合約）」的人＋上一位；排除：今年沒替那隊上過場、已退役、已經有新東家
    #   （在別隊是新加入／續約／升職／合約還在，或 wiki 選手頁現在掛在別隊——含次級聯賽）。只列五路選手，教練不列。
    #   每筆帶 from＝原隊、c＝合約到期日、gone＝已宣布離隊、ro／ros＝傳聞去向（跟格子裡的人同一套）
    fa_rows = []
    try:
        settled = set()
        for x in out:
            if x["tm"] in releg:
                continue
            for L in x["r"].values():
                for e in L:
                    k_ = key(e.get("p") or e["n"])
                    if e.get("gone") or e.get("r"):
                        continue
                    if e.get("new") or e.get("rs") or e.get("pm") or e.get("tip") or (e.get("c") and e["c"] >= today and not e.get("ro")):   # 綠字（合約還在但傳出要走）不算已定
                        settled.add(k_); settled.add(key(e["n"]))
        cand, seen_ = [], set()
        left_rc = {}   # 這個休賽期前後 wiki 記了「離隊」的（人, 隊）→ 離隊日
        left_staff = {}   # 其中教練／分析師的：（人, 隊）→（頁名, 職稱）
        try:
            for i in range(0, len(teams), 20):
                for y in cargo({"tables": "RosterChanges", "fields": "Player=p,Team=tm,Date_Sort=d,Role=ro", "limit": "5000", "format": "json",
                                "where": "RosterChanges.Team IN " + _in(teams[i:i + 20]) + f' AND RosterChanges.Direction="Leave" AND RosterChanges.Date_Sort>="{year}-08-01"'}):
                    left_rc[(key(y["p"]), y["tm"])] = max(left_rc.get((key(y["p"]), y["tm"]), ""), str(y.get("d") or "")[:10])
                    if staff_code(y.get("ro") or "", ""):
                        left_staff[(key(y["p"]), y["tm"])] = (str(y["p"]), y.get("ro") or "")   # 教練／分析師的離隊紀錄（頁名、職稱）
        except Exception as e:
            print(f"   離隊紀錄查詢失敗（自由人的教練不列上一位）：{type(e).__name__} {str(e)[:100]}")
        # 升職離開一隊（使用者 2026-11-22「BFX Edo 比較特別 他沒有離隊 他是升職成總監…所以要寫升職 但因為不在一隊 所以不用顯示 只是小框要寫升職」）：
        #   同一天在同一隊「以教練／分析師職離隊」又「以非教練職（總監、經理…）加入」⇒ 不列 FA、不留在格子，放進那一格的上一位、標 up＝新職稱
        up_out = {}
        try:
            for i in range(0, len(teams), 20):
                for y in cargo({"tables": "RosterChanges", "fields": "Player=p,Team=tm,Date_Sort=d,Role=ro", "limit": "5000", "format": "json",
                                "where": "RosterChanges.Team IN " + _in(teams[i:i + 20]) + f' AND RosterChanges.Direction="Join" AND RosterChanges.Date_Sort>="{year}-08-01"'}):
                    k_ = (key(y["p"]), y["tm"]); ro_ = str(y.get("ro") or "")
                    if k_ in left_staff and ro_ and not staff_code(ro_, "") and not re.search(r"top|jungle|mid|bot|support|sub", ro_, re.I)                             and left_rc.get(k_, "") == str(y.get("d") or "")[:10]:
                        up_out[k_] = ro_
        except Exception as e:
            print(f"   升職查詢失敗（略過）：{type(e).__name__} {str(e)[:100]}")
        for x in out:
            for e in list(x["r"].get("COACH", [])):
                pg_ = e.get("p") or e["n"]
                k_ = (key(pg_), x["tm"])
                if k_ in up_out:
                    x["r"]["COACH"].remove(e)
                    if pg_ not in x["prev"].get("COACH", []):
                        x["prev"].setdefault("COACH", []).insert(0, pg_)
                    x.setdefault("_psr", {})[pg_] = e.get("sr") or "C"
                    x.setdefault("_up", {})[pg_] = up_out[k_]
            for pg_ in x["prev"].get("COACH", []):
                if (key(pg_), x["tm"]) in up_out:
                    x.setdefault("_up", {})[pg_] = up_out[(key(pg_), x["tm"])]
        for x in out:
            if x["tm"] in releg:   # 降級的隊：格子裡的人全部（含合約還在、續約、新加入的）都是候選；傳聞要來的不算
                for rr in LANES + ["COACH"]:
                    for e in x["r"].get(rr, []):
                        if not e.get("r") and not e.get("gone"):
                            cand.append((x, rr, e.get("p") or e["n"], e["n"], e.get("c") or "", 0, *([e.get("sr") or "C"] if rr == "COACH" else [])))
            stay_ = {key(e.get("p") or e["n"]) for rr in LANES for e in x["r"].get(rr, []) if e.get("rs") and not e.get("r")}   # 換路線留在同一隊的人，舊路線那格不列自由人（2026-12-26 DCG Feng）
            for rr in LANES:
                for e in x["r"].get(rr, []):
                    if e.get("gone") and key(e.get("p") or e["n"]) in stay_:
                        continue
                    if e.get("r") or e.get("new") or e.get("rs") or e.get("pm") or e.get("tip") or e.get("lx"):   # lx＝租借隊那格（人回母隊了，FA 只從母隊那邊算）
                        continue
                    if e.get("gone") or not e.get("c") or e["c"] < today or e.get("ro"):   # 所有綠字都列進自由人（使用者 2026-11-20「所有綠字都顯示到FA」；同路沒有別的人選時，原隊格子照樣顯示）
                        cand.append((x, rr, e.get("p") or e["n"], e["n"], e.get("c") or "", 1 if e.get("gone") else 0))
                for p in x["prev"].get(rr, []):
                    if key(p) in stay_:
                        continue
                    # 「已宣布離隊」要 wiki 真的記了離隊才標；只是被新人擠到上一位、沒有離隊公告的算合約到期（使用者 2026-11-21）
                    cand.append((x, rr, p, re.sub(r"\s*\([^()]*\)$", "", p), con.get((key(p), x["tm"]), ""), 1 if ((key(p), x["tm"]) in left_rc and (key(p), x["tm"]) not in green_out) else 0))
            # 教練那格（使用者 2026-11-20「FA 多一個主教練」→「主教練改成 教練與分析師也列入」）：已宣布離隊的主教練、教練、分析師都列
            #   （只列「已宣布離隊」的：教練大多查不到合約紀錄，「無紀錄算到期」會把還在任的也列進來）；教練不看出賽紀錄。第七格＝職稱代碼
            #   2026-12-03 使用者「現在把選手區的規則都套用到教練區」⇒ 比照選手再收三種：合約有紀錄而且已經到期的（留在格子藍字、同時列自由人）、
            #   綠字（傳出要走）、被格子規則移到上一位的。
            #   同日使用者「無紀錄留著的轉FA」⇒ 合約「無紀錄」還在格子裡的也收（跟選手一樣：無紀錄算到期，格子裡藍字照留、同時列自由人）。
            #   當時有 38 位（LPL 就佔 26 位，LPL 教練幾乎都查不到合約）；有官方續約／新加入／升任的不算
            for e in x["r"].get("COACH", []):
                if e.get("r") or e.get("new") or e.get("rs") or e.get("pm") or e.get("tip") or e.get("lx"):
                    continue
                if e.get("gone") or not e.get("c") or e["c"] < today or e.get("ro"):
                    cand.append((x, "COACH", e.get("p") or e["n"], e["n"], e.get("c") or "", 1 if e.get("gone") else 0, e.get("sr") or "C"))
            for p in x["prev"].get("COACH", []):
                k2_ = (key(p), x["tm"])
                if k2_ in up_out:   # 升職離開一隊的不列 FA
                    continue
                if k2_ not in left_rc and k2_ not in staff_moved and k2_ not in green_out:
                    continue   # 上一位教練要 wiki 真的記了離隊、或是被格子規則移出來的才算（UP 的 ScreamM 只是不在最新名單上、沒有離隊紀錄，也沒有選手頁）
                cand.append((x, "COACH", p, re.sub(r"\s*\([^()]*\)$", "", p), con.get(k2_, ""), 1 if (k2_ in left_rc and k2_ not in green_out) else 0, (x.get("_psr") or {}).get(p) or "C"))
        # 掛名在隊上但休假中（inactive）的主教練也算自由人（使用者 2026-11-20「Homme kkOma 都算」：kkOma 在 T1 是 inactive、合約 2026-11-16 到期，
        #   教練欄本來就不列休假的人，所以要另外查）
        try:
            by_tm_ = {x["tm"]: x for x in out}
            for i in range(0, len(teams), 20):
                for y in cargo({"tables": "Tenures=T,RosterChanges=RC", "join_on": "T.RosterChangeIdJoin=RC.RosterChangeId",
                                "fields": "T.Player=p,T.Team=tm,RC.Role=ro,RC.Status=st",
                                "where": "T.IsCurrent=1 AND T.Team IN " + _in(teams[i:i + 20]) + ' AND RC.Status="inactive" AND RC.Role LIKE "%Head Coach%"',
                                "limit": "500", "format": "json"}):
                    x = by_tm_.get(y.get("tm"))
                    if x and y.get("p"):
                        cand.append((x, "COACH", y["p"], re.sub(r"\s*\([^()]*\)$", "", y["p"]), con.get((key(y["p"]), x["tm"]), ""), 0, "HC"))
        except Exception as e:
            print(f"   休假主教練查詢失敗：{type(e).__name__} {str(e)[:100]}")
        # 臨時名單到期的人（trial_out）：合約算到臨時名單的到期日；他們本來就沒替這隊在一級聯賽上過場，不套「今年要上過場」那條
        trial_keys = set()
        _by_tm = {x["tm"]: x for x in out}
        # wiki 記了離隊的教練／分析師：不管有沒有出現在格子或上一位都當候選（後面照樣會濾掉已經有新東家的）。
        #   2026-11-21：T1 主教練格補上傳聞中的 Roach 之後，原本因為「沒人補上」留在格子裡的離隊教練改進上一位，
        #   其中休假中（inactive）離隊的 kkOma 兩邊都不在，就從 LCK 的 FA 掉出去了（使用者 2026-11-20 定過「Homme kkOma 都算」）
        #   條件：這個人在這隊最後一筆異動是離隊（換職稱會記一筆離隊再一筆加入，那種不算）、而且現在不在這隊的教練格裡
        _have = {(key(c_[2]), tkey(c_[0]["tm"])) for c_ in cand}
        _incell = {(key(e_.get("p") or e_["n"]), x_["tm"]) for x_ in out for e_ in x_["r"].get("COACH", []) if not e_.get("gone") and not e_.get("r")}
        for (k_, tm_), (pg_, ro_) in left_staff.items():
            x_ = _by_tm.get(tm_)
            if x_ and (k_, tm_) not in up_out and (k_, tkey(tm_)) not in _have and (k_, tm_) not in green_out and (k_, tm_) not in _incell and (lastev.get((k_, tm_)) or {}).get("dir") == "Leave":
                cand.append((x_, "COACH", pg_, re.sub(r"\s*\([^()]*\)$", "", pg_), con.get((k_, tm_), ""), 1, staff_code(ro_, "") or "C"))
        _candk = {key(c_[2]) for c_ in cand}
        for tm_, rr_, pid_, pg_, end_ in trial_out:
            if _by_tm.get(tm_) and not ((key(pg_), tm_) in trial_late and key(pg_) in _candk):
                cand.append((_by_tm[tm_], rr_, pg_, pid_, end_, 0))
                trial_keys.add((key(pg_), tkey(tm_)))
        pages_ = sorted({c_[2] for c_ in cand})
        now_tm, retd_, last_tm_ = {}, set(), {}
        for part_ in _batches(pages_):
            for y in cargo({"tables": "Players", "fields": "Players.OverviewPage=pg,Players.Team=tm,Players.IsRetired=ret,Players.TeamLast=tl",
                            "where": "Players.OverviewPage IN " + _in(part_), "limit": "500", "format": "json"}):
                now_tm[key(y["pg"])] = y.get("tm") or ""
                last_tm_[key(y["pg"])] = y.get("tl") or ""
                if str(y.get("ret")) == "1":
                    retd_.add(key(y["pg"]))
        for k_, m_ in loan.items():
            now_tm[k_] = m_["t"]   # 租借歸隊：wiki 還掛在租借隊 ⇒ 當成掛在母隊
        by_lg = {}
        cand_at = {(key(c_[2]), tkey(c_[0]["tm"])) for c_ in cand}
        for x, rr, pg, nm_, c_, gone_, *sr_ in cand:
            k_ = key(pg)
            # 年中換過隊的人（Hena：年初 UP、後來 paiN）兩隊都會把他列成候選，照隊伍順序先到先贏 ⇒ 會被掛在舊東家的聯賽（LPL 自由人、來自 UP），
            #   而且真正離開的那一隊（paiN）的聯賽反而沒有他。wiki 選手頁的「最後一隊」也是候選之一時，只認那一隊（2026-11-21 對巴西傳聞圖時發現）
            tl_ = last_tm_.get(k_, "")
            if tl_ and tkey(tl_) != tkey(x["tm"]) and (k_, tkey(tl_)) in cand_at:
                continue
            is_ret = k_ in retd_ or k_ in RET_KEYS   # 退役的人照樣列在自由人，前端灰字＋刪除線（使用者 2026-11-21「退役者依然幫我放到FA」）
            if k_ in seen_ or ((k_ in settled or key(nm_) in settled) and not is_ret):
                continue
            if rr != "COACH" and played is not None and (k_, tkey(x["tm"])) not in played and (key(nm_), tkey(x["tm"])) not in played and (k_, tkey(x["tm"])) not in trial_keys:
                continue
            t_now = now_tm.get(k_, "")
            ob_ = loan_ob.get(k_) if (k_ in loan_ob and tkey(loan_ob[k_]["lb"]) == tkey(x["tm"])) else None   # 租借期滿回二隊的人：候選來自租借那一隊
            if t_now and tkey(t_now) != tkey(x["tm"]) and not (ob_ and tkey(t_now) == tkey(ob_["t"])):
                continue   # 選手頁已經掛在別隊（含次級聯賽）
            seen_.add(k_)
            e = {"n": nm_, "p": pg, "fa": 1, "from": x["nm"]}
            if ob_:
                e["from"] = ob_["t"]
                e["lb"] = {"t": ob_["lb"], "e": ob_.get("e") or ""}
            if k_ in loan and loan[k_]["t"] == x["tm"]:
                e["lb"] = {"t": loan[k_]["lb"], "e": loan[k_].get("e") or ""}   # 租借期滿歸隊（小框寫租借到哪隊）
            if x["tm"] in releg:
                e["rel"] = 1   # 原隊降級（小框寫「隊伍降級」）
            if is_ret and (rr != "COACH" or k_ in RET_KEYS):   # 教練格：wiki 的 IsRetired 指的是選手生涯結束，不算退役；有退役消息的才算
                e["ret"] = 1
            if k_ not in now_tm:
                e["nop"] = 1   # wiki 沒有這個人的頁面 ⇒ 前端不做連結
            if rr == "COACH":
                e["sr"] = (sr_[0] if sr_ else "") or "C"
            if c_:
                e["c"] = c_
            fwd_ = "" if gone_ else (_fwd(pg, x["tm"]) or _fwd(nm_, x["tm"]))   # wiki 還沒記離隊、但戰隊官方告別文已經點名 ⇒ 當成已宣布離隊，離隊日＝告別文那天
            if (gone_ or fwd_) and not ob_:   # 租借期滿回母隊不是「宣布離隊」
                e["gone"] = 1
                gd_ = left_rc.get((k_, x["tm"])) or left_rc.get((key(nm_), x["tm"])) or fwd_
                if gd_:
                    e["gd"] = gd_   # 離隊日（提早解約的小框要寫日期，使用者 2026-11-21）
            ros, ro_role = [], None
            for ro in rum_out.get(k_) or rum_out.get(key(nm_)) or []:
                if ro["d"][:10] >= since and tkey(ro["tm"]) != tkey(x["tm"]) and _same(ro, pg):   # 傳聞的是「留在原隊」（陣容整理文把他列在原隊）不算去向
                    if ro_role is None:
                        ro_role = (ro.get("rr") or "", ro.get("sr") or "")   # 最新一則傳聞講的位置
                    o = {"to": ro["tm"], "d": ro["d"][:10], "tip": ro["tip"]}
                    if ro.get("src"):
                        o["src"] = ro["src"]
                    if ro.get("u"):
                        o["u"] = ro["u"]
                    ros.append(o)
            if not e.get("gone"):   # 已宣布離隊的人，離隊傳聞就不用再列
                ros = sorted(ros + _lv((k_, key(nm_)), x["tm"], pg), key=lambda o: o["d"], reverse=True)
            if ros:
                e["ro"] = ros[0]
                if len(ros) > 1:
                    e["ros"] = ros[:3]
            rr2 = rr
            # 選手被傳去當教練 ⇒ 列在教練那格、職稱照傳聞（使用者 2026-11-21「Shini 被錯誤的歸類在FA的打野區 應該是主教練區」：
            #   wiki 的路線還是打野——九月替 FURIA 代打過一天——但 VKS 洽談的是主教練）。不再標退役（要去當教練的人）
            if rr != "COACH" and ro_role and ro_role[0] == "COACH":
                rr2 = "COACH"
                e["sr"] = ro_role[1] or "C"
                e.pop("ret", None)
            by_lg.setdefault(x["lg"], {}).setdefault(rr2, []).append(e)
        # 手動加進自由人的人（transfers_fa_manual.json：退役後宣布復出、還沒有隊的 Nuguri 這種，任何一隊的名單都推不出來）
        #   欄位 n＝ID、p＝wiki 頁名、lg＝聯賽、rr＝路線（TOP／JNG／MID／BOT／SUP，或 COACH＋sr）；已經出現在某隊格子（非傳聞）或自由人裡的就不重複加
        #   2026-11-21 使用者定的規則：退役／沒有隊的人公開表示想復出 ⇒ 去讀他講了什麼，列進「他國籍所屬賽區」的 FA；
        #   講明要回來打就放他的路線，講到想當教練（或選手、教練都考慮，例：Rekkles）放後勤
        try:
            import os as _os, json, io
            _mp = _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), "transfers_fa_manual.json")
            if _os.path.exists(_mp):
                onb = {key(e.get("p") or e["n"]) for x in out for L in x["r"].values() for e in L if not e.get("r")}
                man_ = json.load(io.open(_mp, encoding="utf-8"))
                # 2026-12-31：列進名單之後 wiki 又記了「加入某隊」（陣容表沒列的隊也算）⇒ 已經有隊，不再列 FA
                #   （使用者 2026-12-03「除非已經有宣佈去哪隊的才不用放入FA」；Azhi、Orca → SillySilly Gaming）。查不到就照列。
                got_ = set()
                try:
                    lastd_, lastj_ = {}, {}
                    for y in cargo({"tables": "RosterChanges", "fields": "Date_Sort=d,Player=p,Direction=dir", "limit": "500", "format": "json",
                                    "where": "RosterChanges.Player IN " + _in(sorted({m_.get("p") or m_["n"] for m_ in man_})) +
                                             f' AND RosterChanges.Date_Sort>="{year}-08-01"'}):
                        ky_, dy_ = key(y["p"]), str(y.get("d") or "")[:10]
                        lastd_[ky_] = max(lastd_.get(ky_, ""), dy_)
                        if y.get("dir") == "Join":
                            lastj_[ky_] = max(lastj_.get(ky_, ""), dy_)
                    for m_ in man_:
                        ky_ = key(m_.get("p") or m_["n"])
                        d0_ = min([t_["d"][:10] for t_ in m_.get("tips") or [] if t_.get("d")] or ["9999"])   # 沒寫日期的（退役者）不動
                        if lastj_.get(ky_) and lastj_[ky_] == lastd_[ky_] and lastj_[ky_] >= d0_ and not m_.get("ret"):
                            got_.add(ky_)
                except Exception as e:
                    print(f"   手動自由人查去向失敗（照列）：{type(e).__name__}")
                if got_:
                    print("   手動自由人已有隊、不列：" + "、".join(m_["n"] for m_ in man_ if key(m_.get("p") or m_["n"]) in got_))
                for m_ in man_:
                    k_ = key(m_.get("p") or m_["n"])
                    if k_ in got_ or k_ in onb or k_ in seen_ or m_.get("rr") not in LANES + ["COACH"]:
                        continue
                    seen_.add(k_)
                    e = {"n": m_["n"], "p": m_.get("p") or m_["n"], "fa": 1, "from": ""}
                    # 2026-12-03 使用者「陣容表怎麼沒有ghost」：Ghost 三月就下放 KT 二隊、12/3 在二隊退役 ⇒ 一隊的名單與離隊紀錄都推不出他。
                    #   手動名單可帶 from（原隊，wiki 隊名）與 ret（退役 ⇒ 前端灰字＋刪除線，比照「退役者依然放到 FA」）
                    if m_.get("from"):
                        e["from"] = m_["from"]
                    if m_.get("ret"):
                        e["ret"] = 1
                    if m_["rr"] == "COACH":
                        e["sr"] = m_.get("sr") or "C"   # 教練格：sr＝HC 進主教練欄，其餘進後勤欄（使用者 2026-11-21「Rekkles…放到歐洲的FA後勤」）
                    if m_.get("cb"):
                        e["cb"] = 1   # 退役後復出（前端小框標「復出」；使用者 2026-11-21「Nuguri 要表示藍字復出」）
                    if m_.get("tips"):
                        e["tips"] = m_["tips"]   # 相關消息（日期／來源／網址／一句話），小框照傳聞的引言框列出
                    ros = [{"to": ro["tm"], "d": ro["d"][:10], "tip": ro["tip"], **({"src": ro["src"]} if ro.get("src") else {}), **({"u": ro["u"]} if ro.get("u") else {})}
                           for ro in (rum_out.get(k_) or []) if ro["d"][:10] >= since]
                    if ros:
                        e["ro"] = ros[0]
                        if len(ros) > 1:
                            e["ros"] = ros[:3]
                    by_lg.setdefault(m_["lg"], {}).setdefault(m_["rr"], []).append(e)
        except Exception as e:
            print(f"   手動自由人名單讀取失敗（略過）：{type(e).__name__} {str(e)[:100]}")
        # 傳聞人選現在沒有隊、上面任何一條都推不出來的人（使用者 2026-11-21「為何Croc沒有被列入FA的後勤區」：Croc 是退役選手，wiki 上沒有隊、
        #   今年也沒有進出紀錄，但 LOUD 正在跟他談教練）⇒ 列進傳聞那一隊的聯賽，位置＝傳聞的位置（教練帶職稱）。
        #   條件要有憑據：wiki 有他的選手頁而且「現在的隊伍」是空的才算；查不到頁、或現在掛在某隊（含次級聯賽）的都不列
        try:
            onb = {key(e.get("p") or e["n"]) for x in out for L in x["r"].values() for e in L if not e.get("r") and not e.get("gone")}
            onb |= {key(e["n"]) for x in out for L in x["r"].values() for e in L if not e.get("r") and not e.get("gone")}
            cand2 = []
            t1k_ = {tkey(t_) for t_ in teams} | {tkey(x["tm"]) for x in out} | {tkey(x["nm"]) for x in out}   # 一級隊（現在掛在這些隊的不算自由人）
            for x in out:
                for rr, L in x["r"].items():
                    for e0 in L:
                        if not e0.get("r"):
                            continue
                        k_ = key(e0.get("p") or e0["n"])
                        if k_ in seen_ or key(e0["n"]) in seen_ or k_ in onb or key(e0["n"]) in onb:
                            continue
                        cand2.append((x, rr, e0, k_))
            if cand2:
                info = {}
                pgs = sorted({c_[2]["p"] for c_ in cand2 if c_[2].get("p")})
                for part_ in _batches(pgs):
                    for y in cargo({"tables": "Players", "fields": "Players.OverviewPage=pg,Players.ID=id,Players.Team=tm,Players.Role=ro",
                                    "where": "Players.OverviewPage IN " + _in(part_), "limit": "500", "format": "json"}):
                        info[key(y["pg"])] = y
                ids = sorted({c_[2]["n"] for c_ in cand2 if not c_[2].get("p")})
                by_id = {}
                for i in range(0, len(ids), 40):
                    for y in cargo({"tables": "Players", "fields": "Players.OverviewPage=pg,Players.ID=id,Players.Team=tm,Players.Role=ro",
                                    "where": "Players.ID IN " + _in(ids[i:i + 40]), "limit": "500", "format": "json"}):
                        by_id.setdefault(key(str(y["id"])), []).append(y)
                for x, rr, e0, k_ in cand2:
                    y = info.get(k_)
                    if y is None and not e0.get("p"):
                        c_ = by_id.get(key(e0["n"])) or []
                        y = c_[0] if len(c_) == 1 else None   # 同 ID 剛好一位才認
                    # 現在掛在次級隊（二軍、青訓、次級聯賽）的也列（使用者 2026-11-22「像是Haetae這種有被傳聞提到 但本來在次級的選手 也要列入FA」）；掛在一級隊的不列
                    if y is None or tkey(y.get("tm") or "") in t1k_:
                        continue
                    k2 = key(y["pg"])
                    if k2 in seen_ or k2 in onb:
                        continue
                    seen_.add(k2); seen_.add(k_)
                    e = {"n": e0["n"], "p": y["pg"], "fa": 1, "from": e0.get("from") or (y.get("tm") or "").strip()}   # 來自＝傳聞那格查到的上一隊（最後一段效力紀錄）；Croc 這種多年沒有隊的是空的
                    if rr == "COACH":
                        e["sr"] = e0.get("sr") or "C"
                    ros = [{"to": ro["tm"], "d": ro["d"][:10], "tip": ro["tip"], **({"src": ro["src"]} if ro.get("src") else {}), **({"u": ro["u"]} if ro.get("u") else {})}
                           for ro in (rum_out.get(k2) or rum_out.get(key(e0["n"])) or []) if ro["d"][:10] >= since and _same(ro, y["pg"])]
                    if ros:
                        e["ro"] = ros[0]
                        if len(ros) > 1:
                            e["ros"] = ros[:3]
                    by_lg.setdefault(x["lg"], {}).setdefault(rr, []).append(e)
        except Exception as e:
            print(f"   傳聞中的無隊人選補列失敗（略過）：{type(e).__name__} {str(e)[:100]}")
        # 有傳聞去別的聯賽 ⇒ 那個聯賽的自由人也列一份（使用者 2026-11-21「Naak Nako 這種…有傳聞去LEC 那麼兩邊的FA都要有他」）：
        #   同一筆資料（原隊、合約、傳聞去向都一樣）加到每個傳聞目的地所屬聯賽的同一格；x＝1 標記是跨聯賽補列的那一份
        try:
            lgk_ = {tkey(x["tm"]): x["lg"] for x in out}
            lgk_.update({tkey(x["nm"]): x["lg"] for x in out})
            add_ = []
            for lg_, rows_ in by_lg.items():
                for rr, L in rows_.items():
                    for e in L:
                        for ro in e.get("ros") or ([e["ro"]] if e.get("ro") else []):
                            lg2 = lgk_.get(tkey(ro["to"])) or (ro["to"] if ro["to"] in ("LCK", "LPL", "LEC", "LCS", "CBLOL", "LCP", "PCS", "LJL", "VCS") else None)   # 只說回哪個聯賽、沒說哪隊（Shad0w 回 LPL；使用者 2026-11-22）
                            if lg2 and lg2 != lg_:
                                add_.append((lg2, rr, e))
            for lg2, rr, e in add_:
                L2 = by_lg.setdefault(lg2, {}).setdefault(rr, [])
                if any(key(z.get("p") or z["n"]) == key(e.get("p") or e["n"]) for z in L2):
                    continue
                L2.append({**e, "x": 1})
        except Exception as e:
            print(f"   跨聯賽自由人補列失敗（略過）：{type(e).__name__} {str(e)[:100]}")
        # 退役的人：年資＝wiki 效力紀錄的第一天到最後一天（使用者 2026-11-21「小框的評分改寫成 他在WIKI顯示的年資」），前端寫成「8 年（2016/12 – 2024/12）」
        try:
            rets = [e for rows_ in by_lg.values() for L in rows_.values() for e in L if e.get("ret") and e.get("p")]
            pgs = sorted({e["p"] for e in rets})
            span = {}
            for i in range(0, len(pgs), 40):
                for y in cargo({"tables": "Tenures", "fields": "Tenures.Player=p,Tenures.DateJoin=dj,Tenures.DateLeave=dl",
                                "where": "Tenures.Player IN " + _in(pgs[i:i + 40]), "limit": "5000", "format": "json"}):
                    k_ = key(y["p"]); a_ = span.setdefault(k_, ["", ""])
                    dj, dl = str(y.get("dj") or "")[:10], str(y.get("dl") or "")[:10]
                    if dj and (not a_[0] or dj < a_[0]):
                        a_[0] = dj
                    if dl and dl > a_[1]:
                        a_[1] = dl
            # 起點改看一級聯賽（使用者 2026-11-24 Lxz：2022 在 Meta Falcon（PCS 當時一級）、之後 DCG Academy（次級）——原本取效力紀錄第一天＝2023 進二隊那天）：
            #   跟小框年資同一套（transfers_photos.T1_HIST、正賽、非資格賽），舊 ID（PlayerRedirects）底下的名單也算；查不到一級紀錄的照舊用效力紀錄
            try:
                from transfers_photos import T1_HIST as _T1H
                al_ = {}
                for i in range(0, len(pgs), 40):
                    for y in cargo({"tables": "PlayerRedirects", "fields": "AllName=an,OverviewPage=pg", "where": "OverviewPage IN " + _in(pgs[i:i + 40]), "limit": "1000", "format": "json"}):
                        if y.get("an") and y.get("pg"):
                            al_[str(y["an"])] = key(y["pg"])
                taken_ = set()
                nm_ = sorted(a for a in al_ if key(a) != al_[a])
                for i in range(0, len(nm_), 40):
                    for y in cargo({"tables": "Players", "fields": "OverviewPage=pg", "where": "OverviewPage IN " + _in(nm_[i:i + 40]), "limit": "500", "format": "json"}):
                        taken_.add(key(y.get("pg") or ""))
                al_ = {a: k for a, k in al_.items() if key(a) == k or key(a) not in taken_}
                al_.update({p: key(p) for p in pgs})
                t1_ = {}
                ns_ = sorted(al_)
                for i in range(0, len(ns_), 40):
                    for y in cargo({"tables": "TournamentPlayers=TP,Tournaments=T", "join_on": "TP.OverviewPage=T.OverviewPage", "fields": "TP.Player=p,MIN(T.DateStart)=d",
                                    "where": "TP.Player IN " + _in(ns_[i:i + 40]) + " AND T.League IN " + _in(sorted(_T1H)) + ' AND T.TournamentLevel="Primary" AND T.IsQualifier=0',
                                    "group_by": "TP.Player", "limit": "2000", "format": "json"}):
                        d_ = str(y.get("d") or "")[:10]
                        k_ = al_.get(str(y.get("p") or "")) or key(y.get("p") or "")
                        if re.match(r"\d{4}-\d\d-\d\d$", d_) and (k_ not in t1_ or d_ < t1_[k_]):
                            t1_[k_] = d_
                for k_, d_ in t1_.items():
                    if k_ in span:
                        span[k_][0] = d_
            except Exception as e:
                print(f"   退役年資（一級聯賽起點）查詢失敗（略過）：{type(e).__name__} {str(e)[:100]}")
            for e in rets:
                a_ = span.get(key(e["p"]))
                if a_ and a_[0]:
                    e["ys"] = a_[0]
                    if a_[1]:
                        e["ye"] = a_[1]
        except Exception as e:
            print(f"   退役年資查詢失敗（略過）：{type(e).__name__} {str(e)[:100]}")
        for lg_, rows_ in by_lg.items():
            for L in rows_.values():
                L.sort(key=lambda e: (1 if e.get("ret") else 0, e["from"].lower(), e["n"].lower()))   # 退役的排最後（使用者 2026-11-21）
            fa_rows.append({"tm": "FA " + lg_, "nm": "FA", "lg": lg_, "r": rows_, "prev": {}, "fa": 1})
    except Exception as e:
        print(f"   FA 列失敗（不列）：{type(e).__name__} {str(e)[:120]}")
    sb_add, sbi_ = {}, {}   # （隊, 人）→ [場數, 第一場, 最後一場]：只為了補進來的那些人
    # 上一位補上「今年聯賽內替這隊打過這一路的所有人」（使用者 2026-12-05「如果該隊該年聯賽內出場很多選手 都要列進去…UP 就有好幾個打野
    #   不該只寫最近一個離隊」）：原本只看最後一個賽段的名冊（UP 打野只剩 climber，第一賽段的 Grizzly 不見）。
    #   放在 FA 之後才補 ⇒ 只影響格子小框，不改自由人名單；排在原本的上一位後面、照最後一場出賽日新到舊
    try:
        sp_ = cargo({"tables": "ScoreboardPlayers=SP,Tournaments=T", "join_on": "SP.OverviewPage=T.OverviewPage",
                     "fields": "SP.Link=p,SP.Team=tm,SP.Role=ro,MAX(SP.DateTime_UTC)=last,MIN(SP.DateTime_UTC)=first,COUNT(*)=n", "group_by": "SP.Link,SP.Team,SP.Role",
                     "limit": "5000", "format": "json",
                     "where": f'T.Year={year} AND T.TournamentLevel="Primary" AND T.IsQualifier=0 AND T.League IN ' + _in(sorted(LG_SHORT))})
        lp_ = {}

        def _tw(t_):   # UTC → 台灣日期
            import datetime as _d2
            try:
                return (_d2.datetime.strptime(str(t_)[:16], "%Y-%m-%d %H:%M") + _d2.timedelta(hours=8)).strftime("%Y-%m-%d")
            except Exception:
                return str(t_ or "")[:10]
        for y in sp_:
            rr_ = ROLE_OF.get(y.get("ro"))
            if y.get("p") and y.get("tm") and rr_ in LANES:
                lp_.setdefault((tkey(y["tm"]), rr_), []).append((y.get("last") or "", str(y["p"]).strip()))
                sbi_[(tkey(y["tm"]), str(y["p"]).strip())] = [int(y.get("n") or 0), _tw(y.get("first")), _tw(y.get("last"))]
        n_add = 0
        for x in out:
            tk_ = tkey(x["tm"])
            here_ = {key(e["p"]) for L in x["r"].values() for e in L if e.get("p")} | allcur.get(x["tm"], set())
            for rr_ in LANES:
                pv_ = x["prev"].get(rr_, [])
                seen_ = {key(p) for p in pv_} | here_
                lk_ = lambda n_: re.sub(r"[\s_.'\-]+", "", key(n_)).replace("i", "l")   # 出賽紀錄把 BrokenBlade 打成 BrokenBIade（大寫 I）
                seen2_ = {lk_(k_) for k_ in seen_}
                for _, p in sorted(lp_.get((tk_, rr_), []), reverse=True):
                    if key(p) not in seen_ and lk_(p) not in seen2_:
                        seen_.add(key(p)); seen2_.add(lk_(p)); pv_.append(p); n_add += 1
                        sb_add[(x["tm"], p)] = sbi_.get((tk_, p))
                if pv_:
                    x["prev"][rr_] = pv_
        print(f"   上一位補今年聯賽出賽者：{n_add} 人")
    except Exception as e:
        print(f"   上一位補今年出賽者失敗（略過）：{type(e).__name__} {str(e)[:100]}")
    try:
        add_tenure(cargo, out, con)
    except Exception as e:   # 查不到效力期間就只列名字
        print(f"   上一位效力期間查詢失敗：{type(e).__name__} {str(e)[:100]}")
        for x in out:
            x.pop("_still", None); psr = x.pop("_psr", {}); x.pop("_pc", None); x.pop("_ret", None); x.pop("_up", None)
            if x["prev"].get("COACH"):
                x["prev"]["COACH"] = [{"n": p, "sr": psr.get(p, "C")} for p in x["prev"]["COACH"]]
    # 補進來的人在這隊沒有效力紀錄（二隊上來代打：T1 Painter 屬 T1 Esports Academy、8/8 打了一系列）⇒ 小框沒細項。
    #   使用者 2026-12-06「T1打野的離隊小框 為何只有ID沒細項」⇒ 帶 sb＝[一級聯賽場數, 第一場, 最後一場]（台灣日期）、nt＝現在所屬隊（Players.Team），前端標「代打」
    try:
        need_ = [(x, L) for x in out for L in x["prev"].values()]
        miss_ = sorted({(d["n"] if isinstance(d, dict) else d) for x, L in need_ for d in L
                        if isinstance(d, dict) and not d.get("s") and (x["tm"], d["n"]) in sb_add})
        nt_ = {}
        for part_ in _batches(miss_):
            for y in cargo({"tables": "Players", "fields": "Players.OverviewPage=pg,Players.Team=tm", "limit": "500", "format": "json",
                            "where": "Players.OverviewPage IN " + _in(part_)}):
                if y.get("tm"):
                    nt_[key(y["pg"])] = y["tm"]
        n_sb = 0
        for x, L in need_:
            for d in L:
                if isinstance(d, dict) and not d.get("s") and sb_add.get((x["tm"], d["n"])):
                    d["sb"] = sb_add[(x["tm"], d["n"])]
                    if nt_.get(key(d["n"])) and tkey(nt_[key(d["n"])]) != tkey(x["tm"]):
                        d["nt"] = nt_[key(d["n"])]
                    n_sb += 1
        print(f"   上一位代打（沒效力紀錄、帶出賽場數）：{n_sb} 人")
    except Exception as e:
        print(f"   上一位代打細項失敗（略過）：{type(e).__name__} {str(e)[:100]}")
    try:
        rk = team_rank(cargo, year)
    except Exception as e:   # 名次查不到就退回字母序，不擋整張表
        print(f"   陣容表排序名次失敗（改字母序）：{type(e).__name__} {str(e)[:100]}")
        rk = {}
    for x in out:
        k = rk.get(tkey(x["tm"])) or rk.get(tkey(x["nm"]))
        if k:
            x["rk"] = k[3]
    # DCGI（德瑪西亞杯全球邀請賽，跟世界賽同期）：第三賽段有打 DCGI、沒進世界賽的隊，成績寫 DCGI 名次（使用者 2026-11-23「如果戰隊第三賽段有打DCGI 那就寫DCGI的成績」）
    #   另存 dc（名次字串，如 "1"、"5-8"），不動 rk ⇒ 只影響顯示，戰績評分的成績加分照舊吃聯賽名次
    try:
        dres = cargo({"tables": "TournamentResults", "fields": "Team=tm,Place=pl,Place_Number=pn",
                      "where": f'TournamentResults.OverviewPage="{year} Demacia Cup Global Invitational"', "limit": "100", "format": "json"})
        dcg = {tkey(r_["tm"]): str(r_.get("pl") or r_.get("pn")) for r_ in dres if r_.get("tm") and (r_.get("pl") or r_.get("pn"))}
        for x in out:
            v_ = dcg.get(tkey(x["tm"])) or dcg.get(tkey(x["nm"]))
            if v_ and not str(x.get("rk") or "").startswith("W"):
                x["dc"] = v_
    except Exception as e:
        print(f"   DCGI 名次查詢失敗（略過）：{type(e).__name__} {str(e)[:100]}")
    # 第一、二賽段成績（陣容對比的 2026 主教練格；使用者 2026-11-22「S1 S2 S3 去列成績 S1如果有進FST就列FST S2有進MSI就列MSI」）
    try:
        srk = split_results(cargo, year)
        # 年中改名的隊（2026-11-22 全面檢視：Kiwoom DRX、HANJIN BRION 的 S1 是空的）：LCK Cup 時還是舊名 ⇒ 沿 TeamRenames 往回找舊名，每一段各自補
        lack = [x["tm"] for x in out if not all((srk.get(tkey(x["tm"])) or srk.get(tkey(x["nm"])) or {}).get(s_) for s_ in ("s1", "s2"))]
        olds = {t: [] for t in lack}
        try:   # 改名回溯查詢失敗（限流、逾時）只影響改名隊，其他隊的 S1／S2 照填（2026-11-22 檢視）
            front = {t: t for t in lack}
            for _ in range(3):
                if not front:
                    break
                nxt = {}
                ks = list(front)
                for i in range(0, len(ks), 25):
                    for r_ in cargo({"tables": "TeamRenames", "fields": "OriginalName=o,NewName=n,Verb=v", "where": "NewName IN " + _in(ks[i:i + 25]),
                                     "limit": "500", "format": "json"}):
                        o2, n2 = str(r_.get("o") or ""), str(r_.get("n") or "")
                        if not o2 or n2 not in front or str(r_.get("v") or "").lower() not in ("rebrand", "rename", "reband", "acquire", "acuire"):
                            continue
                        olds[front[n2]].append(o2); nxt[o2] = front[n2]
                front = nxt
        except Exception as e:
            print(f"   改名隊的舊名查詢失敗（略過）：{type(e).__name__} {str(e)[:100]}")
        for x in out:
            cand = [srk.get(tkey(x["tm"])), srk.get(tkey(x["nm"]))] + [srk.get(tkey(o2)) for o2 in olds.get(x["tm"], [])]
            for s_ in ("s1", "s2", "c1", "c2", "c3"):
                c_ = next((v[s_] for v in cand if v and v.get(s_)), None)
                if c_:
                    x[s_] = c_
    except Exception as e:
        print(f"   第一／二賽段成績查詢失敗（略過）：{type(e).__name__} {str(e)[:100]}")
    for o_, n_ in ren.items():   # 同一隊改名（VKS→KST）：舊名帶給前端，比對傳聞真偽／原隊時視為同一隊（2026-12-17 每日檢視：準確的 VKS 傳聞被標成謠言）
        for x in out:
            if x["tm"] == n_:
                x["old"] = o_
    for n_, o_ in succ.items():
        for x in out:
            if x["tm"] == o_:
                x["was"] = o_; x["tm"] = n_; x["nm"] = disp.get(n_, n_)
    out = [x for x in out if x["tm"] not in releg]   # 降級的隊不列（人已經放進 FA）
    out += fa_rows
    # 退出的隊：「傳聞去這隊」一律作廢（2026-12-23 Aiming 還掛著去 NIP）；只因為那則傳聞才多列一份到別的聯賽 FA 的（x）整格拿掉
    if dis_:
        qk_ = {tkey(t) for t in dis_} | {tkey(re.sub(r"\.[A-Z]{2}$", "", t)) for t in dis_}
        for x in out:
            for L in x["r"].values():
                for e in list(L):
                    os_ = [o for o in ([e["ro"]] if e.get("ro") else []) + (e.get("ros") or []) if tkey(o.get("to") or "") not in qk_]
                    if len(os_) == (1 if e.get("ro") else 0) + len(e.get("ros") or []):
                        continue
                    if e.get("x") and not os_:
                        L.remove(e)
                        continue
                    e.pop("ro", None); e.pop("ros", None)
                    if os_:
                        e["ro"] = os_[0]
                    if len(os_) > 1:
                        e["ros"] = os_[1:]
    # 名字的大小寫統一成 wiki 的寫法（使用者 2026-11-21「選手ID的大小寫統一 像是HOYA就有兩種寫法 統一成WIKI的寫法」）：
    #   wiki 名冊來的名字本來就是 Players.ID；傳聞／自由人的名字是照報導寫的（Hoya、Harpoon…）⇒ 有頁名的查 Players.ID，只差大小寫就換掉。
    #   原本的寫法留在 a（前端要靠它在消息內文裡認出這個人），小框引用句裡的舊寫法也一起換（英文對照表 TIP_EN 跟著補一筆）
    try:
        ents = [e for x in out for L in x["r"].values() for e in L if e.get("p") and (e.get("r") or e.get("fa") or e.get("tip"))]
        pk_ = lambda p: str(p or "").replace("_", " ").strip().lower()
        pgs = sorted({e["p"] for e in ents})
        ids_ = {}
        for part_ in _batches(pgs):
            for y in cargo({"tables": "Players", "fields": "Players.OverviewPage=pg,Players.ID=id", "where": "Players.OverviewPage IN " + _in(part_), "limit": "500", "format": "json"}):
                ids_[pk_(y["pg"])] = str(y["id"])
        fix = {}
        for e in ents:
            w = ids_.get(pk_(e["p"]))
            if w and w != e["n"] and w.lower() == str(e["n"]).lower():
                fix[e["n"]] = w
                e["a"] = e["n"]; e["n"] = w
        if fix:
            rx_ = re.compile(r"(?<![A-Za-z0-9])(" + "|".join(re.escape(a_) for a_ in sorted(fix, key=len, reverse=True)) + r")(?![A-Za-z0-9])")
            fx_ = lambda t_: rx_.sub(lambda m_: fix[m_.group(1)], t_)
            for x in out:
                for L in x["r"].values():
                    for e in L:
                        for o in [e] + ([e["ro"]] if isinstance(e.get("ro"), dict) else []) + list(e.get("ros") or []):
                            t0 = o.get("tip")
                            if t0 and rx_.search(t0):
                                o["tip"] = fx_(t0)
                                if t0 in TIP_EN:
                                    TIP_EN.setdefault(o["tip"], fx_(TIP_EN[t0]))
            print(f"   名字大小寫統一成 wiki 寫法：{len(fix)} 人（{'、'.join(f'{a_}→{b_}' for a_, b_ in sorted(fix.items())[:12])}）")
    except Exception as e:
        print(f"   名字大小寫統一失敗（略過）：{type(e).__name__} {str(e)[:100]}")
    # 第三賽段成績排序：世界賽名次 → DCGI 名次 → 聯賽（季後賽、例行賽）名次（使用者 2026-11-23「先看世界賽 再看DCGI 最後看聯賽」）
    def _dcn(x):
        m_ = re.match(r"\d+", str(x.get("dc") or ""))
        return int(m_.group(0)) if m_ else 999
    def _rk3(x):
        w_, p_, r_ = (rk.get(tkey(x["tm"])) or rk.get(tkey(x["nm"])) or (999, 999, 999, ""))[:3]
        return (w_, _dcn(x), p_, r_)
    out = split_lcp(out)
    out.sort(key=lambda x: (ORDER.index(x["lg"]) if x["lg"] in ORDER else 9, x.get("fa", 0), _rk3(x), x["tm"].lower()))
    return out


def played_set(cargo, year, teams):
    """{(選手 key, 隊 key)}：該年替這隊打過至少一場（ScoreboardPlayers，所有賽事）"""
    got = set()
    for i in range(0, len(teams), 10):
        r = cargo({"tables": "ScoreboardPlayers=SP", "fields": "SP.Link=p,SP.Team=tm,COUNT(*)=n", "group_by": "SP.Link,SP.Team",
                   "where": "SP.Team IN " + _in(teams[i:i + 10]) + f' AND SP.DateTime_UTC>="{year}-01-01" AND SP.DateTime_UTC<"{int(year) + 1}-01-01"',
                   "limit": "5000", "format": "json"})
        for x in r:
            if x.get("p"):
                got.add((key(x["p"]), tkey(x["tm"])))
    if len(got) < 100:
        raise RuntimeError(f"出賽紀錄只有 {len(got)} 筆，不像完整")
    return got


def _same_day_promoted(cargo, teams, have):
    """隊內換職稱、wiki 記成同一天的 Leave＋Join 時，Tenures 可能整段沒有現任紀錄（C9 的 IWDominate 2026-06-25 戰略教練 → 主教練，
    主教練欄空白，2026-12-18）⇒ Players.Team 還是這隊、但 Tenures 現任沒有他的教練，看他在這隊最後一天的異動：同一天有離有進就算在職"""
    out = []
    try:
        cand = {}
        for i in range(0, len(teams), 20):
            for y in cargo({"tables": "Players", "fields": "Players.OverviewPage=pg,Players.Team=tm",
                            "where": 'Players.Role IN ("Coach","Analyst") AND Players.Team IN ' + _in(teams[i:i + 20]), "limit": "5000", "format": "json"}):
                if y.get("pg") and key(str(y["pg"])) not in have:
                    cand[str(y["pg"])] = y["tm"]
        names, ev = sorted(cand), {}
        for i in range(0, len(names), 40):
            for y in cargo({"tables": "RosterChanges", "fields": "Date_Sort=d,Player=p,Direction=dir,Team=tm,Role=ro,Status=st",
                            "where": "RosterChanges.Player IN " + _in(names[i:i + 40]), "order_by": "RosterChanges.Date_Sort", "limit": "5000", "format": "json"}):
                if y.get("d") and cand.get(str(y.get("p"))) == y.get("tm"):
                    ev.setdefault(str(y["p"]), []).append(y)
        for p, L in ev.items():
            day = max(y["d"][:10] for y in L)
            last = [y for y in L if y["d"][:10] == day]
            join = [y for y in last if y.get("dir") == "Join"]
            if join and any(y.get("dir") == "Leave" for y in last):
                out.append({"p": p, "tm": cand[p], "dj": day, "ro": join[-1].get("ro") or "", "st": join[-1].get("st"), "add": 1})
        if out:
            print("   Tenures 漏掉的隊內換職稱教練：" + "、".join(f'{x["p"]}（{x["tm"]} {x["ro"]}）' for x in out))
    except Exception as e_:
        print(f"   隊內換職稱補查失敗（略過）：{type(e_).__name__} {str(e_)[:100]}")
    return out


def staff_tenures(cargo, teams):
    """{隊: [(顯示 ID, 頁名, 職稱, 職稱代碼)]}：各隊目前在職、職稱屬於五種的教練／分析師。
    狀態 inactive（休假、停職）不列；同一人同時掛兩隊（舊隊漏記離隊，如 Benny TT→UP）只算最晚加入的那隊"""
    rows = []
    for i in range(0, len(teams), 20):
        rows += cargo({"tables": "Tenures=T,RosterChanges=RC", "join_on": "T.RosterChangeIdJoin=RC.RosterChangeId",
                       "fields": "T.Player=p,T.Team=tm,T.DateJoin=dj,RC.Role=ro,RC.Status=st",
                       "where": "T.IsCurrent=1 AND T.Team IN " + _in(teams[i:i + 20]), "limit": "5000", "format": "json"})
    rows += _same_day_promoted(cargo, teams, {key(str(x.get("p") or "")) for x in rows})
    best = {}
    for x in rows:
        p = str(x.get("p") or "")
        code = staff_code(x.get("ro") or "", "")
        if not p or not code or str(x.get("st") or "").lower() == "inactive":
            continue
        k = key(p)
        if k not in best or (x.get("dj") or "") > (best[k].get("dj") or ""):
            best[k] = dict(x, code=code)
    # 顯示 ID：頁名可能是舊名或轉址（Deam147 → Deam），查 PlayerRedirects 拿現在的 ID
    pages = sorted({str(x["p"]) for x in best.values()})
    idof = {}
    for i in range(0, len(pages), 60):
        for y in cargo({"tables": "PlayerRedirects=PR,Players=P", "join_on": "PR.OverviewPage=P.OverviewPage",
                        "fields": "PR.AllName=an,P.ID=id,P.OverviewPage=pg", "where": "PR.AllName IN " + _in(pages[i:i + 60]),
                        "limit": "500", "format": "json"}):
            if y.get("id") is not None:
                idof[str(y["an"])] = (str(y["id"]), str(y.get("pg") or y["an"]))
    out = {}
    has_ = {key(idof.get(str(x["p"]), ("", str(x["p"])))[1]) for x in best.values() if not x.get("add")}
    for x in best.values():
        p = str(x["p"])
        disp_id, pg = idof.get(p, (re.sub(r"\s*\([^()]*\)$", "", p), p))
        if x.get("add") and key(pg) in has_:
            continue   # Tenures 其實有他、只是記在舊 ID 底下（MKOI 的 Inde）⇒ 不重複列
        out.setdefault(x["tm"], []).append((disp_id, pg, x.get("ro") or "", x["code"]))
    allcur = {}   # 各隊 wiki 現任名單上的所有人（任何職稱／狀態）：「上一位」不可列這些人（GZ Ratis）
    for x in rows:
        if x.get("p") is not None:
            allcur.setdefault(x["tm"], set()).add(key(str(x["p"])))
    lanes = [x for x in rows if x.get("p") and x.get("ro") in ("Top", "Jungle", "Mid", "Bot", "Support") and str(x.get("st") or "").lower() != "inactive"]
    return out, allcur, lanes


def stints(evs):
    """同一人在同一隊的 RosterChanges（由舊到新 [(日期, Join/Leave)]）→ 最後一段效力 (起, 迄)；迄＝"" 表示還沒離隊。
    Leave 後 45 天內又 Join 同隊（換職位、轉二軍再升回、續約重記）視為同一段"""
    s = e = ""
    for d, dr in evs:
        if dr == "Join":
            if not s or (e and _days(e, d) > 45):
                s = d
            e = ""
        elif dr == "Leave" and s:
            e = d
    return s, e


def _days(a, b):
    import datetime as _dt
    f = lambda x: _dt.date(*map(int, x.split("-")))
    return (f(b) - f(a)).days


def add_tenure(cargo, out, con=None):
    """上一位選手在這隊待了多久（使用者 2026-11-19「上一位要寫他待了多久」）：prev 由名字字串改成 {n, s, e}"""
    want = {(key(p), x["tm"]) for x in out for v in x["prev"].values() for p in v}
    names = sorted({p for x in out for v in x["prev"].values() for p in v})
    ev, joins = {}, {}
    for i in range(0, len(names), 40):
        part = names[i:i + 40]
        r = cargo({"tables": "RosterChanges", "fields": "Date_Sort=d,Player=p,Direction=dir,Team=tm",
                   "where": "RosterChanges.Player IN " + _in(sorted(set(part) | {re.sub(r"\s*\([^()]*\)$", "", n) for n in part})),
                   "order_by": "RosterChanges.Date_Sort", "limit": "5000", "format": "json"})
        for y in r:
            if not y.get("d"):
                continue
            k = (key(y["p"]), y["tm"])
            if k in want:
                ev.setdefault(k, []).append((y["d"][:10], y.get("dir")))
            if y.get("dir") == "Join":
                joins.setdefault(key(y["p"]), []).append((y["d"][:10], y["tm"]))
    # 效力期間以 wiki 的 Tenures 表為準（使用者 2026-11-21 回報 DK 的 Lucid 顯示「2026/02 – 2026/02」）：
    #   RosterChanges 會記同一天的「離隊＋加入」（改登錄身分、先發替補互換），用它拼出來的區間會變成只有一天；
    #   Tenures 是 wiki 自己整理好的「這個人在這隊從哪天到哪天」，同一隊有好幾段就取最後一段
    ten = {}

    def _ten_put(D_, k_, dj_, dl_):
        """同一隊前後接著的段落（換職稱：教練 → 代理主教練 → 教練，wiki 每換一次記一段）接成一段，起點取最早那段
        （使用者 2026-11-27「教練離隊的效力時間算得不夠精準 例如TOM…應該把其他教練職務的時間也算入」：原本只取最後一段＝2026/03 起的代理主教練）"""
        o_ = D_.get(k_)
        if o_ and o_[1] and abs(_days(o_[1], dj_)) <= 3:
            dj_ = o_[0]
        D_[k_] = (dj_, dl_)
    try:
        for i in range(0, len(names), 40):
            for y in cargo({"tables": "Tenures", "fields": "Player=p,Team=tm,DateJoin=dj,DateLeave=dl", "limit": "5000", "format": "json",
                            "where": "Tenures.Player IN " + _in(names[i:i + 40]), "order_by": "Tenures.DateJoin"}):
                if y.get("dj") and (key(y["p"]), y["tm"]) in want:
                    _ten_put(ten, (key(y["p"]), y["tm"]), y["dj"][:10], (y.get("dl") or "")[:10])
    except Exception as e_:
        print(f"   Tenures 查詢失敗（效力期間沿用 RosterChanges）：{type(e_).__name__} {str(e_)[:100]}")
    # 用名字查不到的再照「隊」查一次、名字比對時不管空白（2026-11-21 全面檢視）：wiki 的 Tenures 把 BrokenBlade 記成「Broken Blade」
    #   （改過 ID 寫法），照名字查是 0 筆 ⇒ 退回 RosterChanges 只拼得出改名之後那幾年（2023/11 起，實際是 2021/12）
    nk2 = lambda n_: re.sub(r"[\s_.'\-]+", "", key(n_))
    ten2 = {}
    try:
        import datetime as _dt
        cut_ = (_dt.date.today() - _dt.timedelta(days=550)).isoformat()
        tms_ = sorted({x["tm"] for x in out if x.get("prev")})
        for i in range(0, len(tms_), 20):
            for y in cargo({"tables": "Tenures", "fields": "Player=p,Team=tm,DateJoin=dj,DateLeave=dl", "limit": "5000", "format": "json", "order_by": "Tenures.DateJoin",
                            "where": "Tenures.Team IN " + _in(tms_[i:i + 20]) + f' AND (Tenures.IsCurrent=1 OR Tenures.DateLeave>="{cut_}")'}):
                if y.get("dj"):
                    _ten_put(ten2, (nk2(y["p"]), y["tm"]), y["dj"][:10], (y.get("dl") or "")[:10])
    except Exception as e_:
        print(f"   Tenures（照隊查）失敗：{type(e_).__name__} {str(e_)[:100]}")
    for x in out:
        still = set(x.pop("_still", [])); psr = x.pop("_psr", {}); pc = x.pop("_pc", {}); retd = set(x.pop("_ret", [])); upm = x.pop("_up", {})
        for rr, v in x["prev"].items():
            L = []
            for p in v:
                # 同一天的事件要「離隊在前、加入在後」：wiki 每年續約會記一組同一天的 Leave＋Join，照字母排（Join 在前）會被當成
                #   「加入當天就離隊」——G2 的 BrokenBlade 2021 年就在隊上，卻顯示成效力 2025/11–2025/11（2026-11-21 全面檢視）
                s, e = stints(sorted(ev.get((key(p), x["tm"]), []), key=lambda t: (t[0], 0 if t[1] == "Leave" else 1)))
                t_ = ten.get((key(p), x["tm"])) or ten2.get((nk2(p), x["tm"]))
                if t_:
                    s, e = t_
                    e = e or None
                if s and not e:   # 沒記離隊、但之後加入了別隊（Benny 2026-03 進 TT、11-06 進 UP，TT 沒記離隊）⇒ 以加入別隊那天當離隊日
                    later = sorted(d for d, t in joins.get(key(p), []) if t != x["tm"] and d > s)
                    if later:
                        e = later[0]
                if s and e and _days(s, e) <= 3 and key(p) not in retd:
                    continue   # 只待一兩天的緊急代打（FURIA 的 Shini 2026/09/12–09/13，wiki 標 temp_sub）不算這一路的「上一位」
                d = {"n": p}
                if key(p) in retd:
                    d["ret"] = 1
                if rr == "COACH" and psr.get(p):
                    d["sr"] = psr[p]
                if rr == "COACH" and upm.get(p):
                    d["up"] = upm[p]   # 升職離開一隊（新職稱，英文原文）
                if s:
                    d["s"] = s
                    if e:
                        d["e"] = e
                        c_ = (con or {}).get((key(p), x["tm"])) or ""
                        if c_ and _days(e, c_) > 31:
                            d["ec"] = c_   # 提早解約：原本合約到哪天（使用者 2026-11-27「提早解約 也要寫提早多久」）
                    elif key(p) not in still:
                        d["e"] = "?"   # 不在隊上、wiki 又沒記離隊 ⇒ 前端顯示「離隊日未記錄」，不寫「今」
                if key(p) in still and not e:   # 有離隊／轉職日期的（BRO Roamer、BFX Edo）不算還在隊上
                    if pc.get(p):
                        d["c"] = pc[p]
                    d["still"] = 1   # 被新人擠到上一位、但其實還沒宣布離隊（WBG Elk）⇒ 前端標「合約到期」不標「離隊」（使用者 2026-11-20）
                L.append(d)
            x["prev"][rr] = L
        for rr in [r_ for r_, v_ in x["prev"].items() if not v_]:
            x["prev"].pop(rr)   # 整路的上一位都被濾掉（只剩緊急代打）就不留空清單


def promotion(cargo, year):
    """{year+1} Season/Promotion 的結果 → [{tm, lg, ql}]（六大聯賽有開升降級賽的：LCS／CBLOL／LCP…）"""
    shorts = {v: k for k, v in LG_SHORT.items()}
    pages = [f"{s}/{int(year) + 1} Season/Promotion" for s in shorts]
    r = cargo({"tables": "TournamentResults", "fields": "OverviewPage=pg,Team=tm,Qualified=ql",
               "where": "TournamentResults.OverviewPage IN " + _in(pages), "limit": "200", "format": "json"})
    return [{"tm": x["tm"], "lg": x["pg"].split("/")[0], "ql": str(x.get("ql")) == "1"} for x in r if x.get("tm")]


def team_rank(cargo, year):
    """聯賽內排序（使用者 2026-11-19「依照世界賽排序，沒進世界賽的依照第三賽段季後賽成績，也沒進季後賽就看第三賽段例行賽」）
    → {隊名 key: (世界賽名次, 季後賽名次, 例行賽名次, 說明)}；缺的項目 999。
    第三賽段＝各聯賽當年最後一個 split（CBLOL 只有兩段 ⇒ 取 Split 2）；同一 split 有兩個季後賽頁（LCK 的 Play-In＋Playoffs）
    ⇒ 最晚開始的是正賽、其餘（入圍）名次 +100 排在正賽隊伍後面。名次：TournamentResults，例行賽沒有就退 Standings。"""
    ts = cargo({"tables": "Tournaments=T", "fields": "T.OverviewPage=pg,T.League=lg,T.DateStart=ds,T.Split=sp,T.IsPlayoffs=po",
                "where": f'T.Year={year} AND T.TournamentLevel="Primary" AND T.IsQualifier=0 AND T.League IN ' + _in(LG_SHORT),
                "order_by": "T.DateStart", "limit": "500", "format": "json"})
    by_lg = {}
    for t in ts:
        by_lg.setdefault(t["lg"], []).append(t)
    po_pages, reg_pages = {}, []   # 季後賽頁 → 名次加權
    pg_lg, final_po = {}, {}       # 頁 → 聯賽；聯賽 → 正賽那一頁
    for lg, L in by_lg.items():
        sp = [t for t in L if str(t.get("po")) != "1"][-1]["sp"]   # 最後一個例行賽的 split
        reg_pages += [t["pg"] for t in L if t["sp"] == sp and str(t.get("po")) != "1"]
        pos = [t for t in L if t["sp"] == sp and str(t.get("po")) == "1"]
        for i, t in enumerate(pos):
            po_pages[t["pg"]] = 0 if i == len(pos) - 1 else 100
            pg_lg[t["pg"]] = lg
            if i == len(pos) - 1:
                final_po[lg] = t["pg"]
    wpage = f"{year} Season World Championship"
    pages = [wpage] + list(po_pages) + reg_pages
    res = cargo({"tables": "TournamentResults", "fields": "OverviewPage=pg,Team=tm,Place_Number=pn,Place=pl,GroupName=g",
                 "where": "TournamentResults.OverviewPage IN " + _in(pages), "limit": "2000", "format": "json"})
    have_reg = {x["pg"] for x in res if x["pg"] in reg_pages}
    miss = [p for p in reg_pages if p not in have_reg]
    if miss:
        res += cargo({"tables": "Standings", "fields": "OverviewPage=pg,Team=tm,Place=pn", "where": "Standings.OverviewPage IN " + _in(miss),
                      "limit": "1000", "format": "json"})
    # 整體名次（使用者 2026-11-21「KRX 在第三賽段的成績哪是第四名 是第九 因為是下位組 Rise Group 的第四」「季後賽入圍賽 也要去看他是第幾名」）：
    #   ①例行賽分上下位組（LCK 的 Legend／Rise）⇒ 下位組的名次要加上上位組的隊數；
    #   ②季後賽入圍賽被淘汰的隊 ⇒ 排在正賽全部隊伍之後：正賽隊數＋（入圍賽名次 − 晉級正賽的隊數）
    UPPER, LOWER = re.compile(r"Legend|Ascend|Peak|Upper", re.I), re.compile(r"Rise|Nirvana|Lower", re.I)
    grp_n = {}
    for x in res:
        if x["pg"] in reg_pages and x.get("g") and UPPER.search(x["g"]):
            grp_n[x["pg"]] = grp_n.get(x["pg"], 0) + 1
    po_teams = {}
    for x in res:
        if x["pg"] in po_pages:
            po_teams.setdefault(x["pg"], set()).add(tkey(x["tm"]))
    W, P, R = {}, {}, {}
    for x in res:
        try:
            n = int(x.get("pn"))
        except (TypeError, ValueError):
            continue
        k = tkey(x["tm"])
        if x["pg"] == wpage:
            W[k] = (n, str(x.get("pl") or n))
        elif x["pg"] in po_pages:
            if po_pages[x["pg"]]:   # 入圍賽：換成整體名次（晉級正賽的隊之後會被正賽名次蓋掉）
                fin = po_teams.get(final_po.get(pg_lg.get(x["pg"])), set())
                n = len(fin) + max(1, n - len(po_teams.get(x["pg"], set()) & fin))
            v = n + po_pages[x["pg"]]
            P[k] = min(P.get(k, 999), v)
        elif x["pg"] in reg_pages:
            if x.get("g") and LOWER.search(x["g"]):
                n += grp_n.get(x["pg"], 0)
            R[k] = min(R.get(k, 999), n)
    out = {}
    for k in set(W) | set(P) | set(R):
        w = W.get(k, (999, ""))
        p, r = P.get(k, 999), R.get(k, 999)
        lg_ = f"P{p}" if p < 100 else (f"I{p - 100}" if p < 999 else (f"R{r}" if r < 999 else ""))
        # 進世界賽的隊：說明＝「W名次|聯賽內名次」（第三賽段小框兩個都要寫，使用者 2026-11-21）
        note = (f"W{w[1]}" + (f"|{lg_}" if lg_ else "")) if w[0] < 999 else lg_
        out[k] = (w[0], p, r, note)
    # 沒有聯賽成績、靠升降賽打上來的隊（使用者 2026-11-21「SGW 就是 升降賽擊敗 DFM」）：說明＝U＋最後一場贏的對手
    try:
        shorts = {v: k for k, v in LG_SHORT.items()}
        ms = cargo({"tables": "MatchSchedule", "fields": "Team1=a,Team2=b,Winner=w,DateTime_UTC=d", "order_by": "MatchSchedule.DateTime_UTC",
                    "where": "MatchSchedule.OverviewPage IN " + _in([f"{s_}/{int(year) + 1} Season/Promotion" for s_ in shorts]), "limit": "200", "format": "json"})
        ql = {tkey(t["tm"]) for t in promotion(cargo, year) if t["ql"]}
        for m in ms:
            if str(m.get("w")) not in ("1", "2"):
                continue
            win, lose = (m["a"], m["b"]) if str(m["w"]) == "1" else (m["b"], m["a"])
            k = tkey(win)
            if k in ql and (k not in out or not out[k][3] or out[k][3][0] == "U"):   # 照時間排 ⇒ 留到最後的是決勝那場
                out[k] = (999, 999, 999, "U" + lose)
    except Exception as e:
        print(f"   升降賽對戰查詢失敗：{type(e).__name__} {str(e)[:100]}")
    return out


def split_results(cargo, year):
    """{隊名 key: {"s1": 代碼, "s2": 代碼}}：第一、二賽段的成績。賽段＝該聯賽當年的例行賽 split 照開打日排（LCK Cup／Rounds 1-2／Rounds 3-4、
    LPL Split 1～3、LEC Versus／Spring／Summer、LCS Lock-In／Spring／Summer、CBLOL Cup／Split 1／Split 2），不到三段的往後對齊。
    代碼跟第三賽段同一套：P名次（季後賽）／I名次（季後賽入圍賽淘汰，已換成整體名次）／R名次（例行賽，下位組加上位組隊數）；
    第一賽段有進 FST ⇒ F名次、第二賽段有進 MSI ⇒ M名次（國際賽優先）"""
    ts = cargo({"tables": "Tournaments=T", "fields": "T.OverviewPage=pg,T.League=lg,T.DateStart=ds,T.Split=sp,T.IsPlayoffs=po",
                "where": f'T.Year={year} AND T.TournamentLevel="Primary" AND T.IsQualifier=0 AND T.League IN ' + _in(LG_SHORT),
                "order_by": "T.DateStart", "limit": "500", "format": "json"})
    by_lg = {}
    for t in ts:
        by_lg.setdefault(t["lg"], []).append(t)
    seg = {}   # 頁 → ("s1"/"s2", 季後賽權重或 None＝例行賽)
    final_po = {}   # (聯賽, 段) → 正賽那一頁
    for lg, L in by_lg.items():
        sps = []
        for t in L:
            if str(t.get("po")) != "1" and t["sp"] not in sps:
                sps.append(t["sp"])
        sps = sps[-3:]
        names = ["s1", "s2", "s3"][3 - len(sps):]
        for sp, nm in zip(sps, names):
            if nm == "s3":
                continue
            for t in L:
                if t["sp"] == sp and str(t.get("po")) != "1":
                    seg[t["pg"]] = (nm, None, lg)
            pos = [t for t in L if t["sp"] == sp and str(t.get("po")) == "1"]
            for i, t in enumerate(pos):
                seg[t["pg"]] = (nm, 0 if i == len(pos) - 1 else 100, lg)
                if i == len(pos) - 1:
                    final_po[(lg, nm)] = t["pg"]
    intl = {f"{year} First Stand": "s1", f"{year} Mid-Season Invitational": "s2"}
    pages = list(seg) + list(intl)
    res = []
    for i in range(0, len(pages), 30):
        res += cargo({"tables": "TournamentResults", "fields": "OverviewPage=pg,Team=tm,Place_Number=pn,Place=pl,GroupName=g",
                      "where": "TournamentResults.OverviewPage IN " + _in(pages[i:i + 30]), "limit": "3000", "format": "json"})
    have = {x["pg"] for x in res}
    miss = [p for p, v in seg.items() if v[1] is None and p not in have]
    if miss:
        res += cargo({"tables": "Standings", "fields": "OverviewPage=pg,Team=tm,Place=pn", "where": "Standings.OverviewPage IN " + _in(miss),
                      "limit": "2000", "format": "json"})
    UPPER, LOWER = re.compile(r"Legend|Ascend|Peak|Upper", re.I), re.compile(r"Rise|Nirvana|Lower", re.I)
    grp_n, po_teams = {}, {}
    for x in res:
        v = seg.get(x["pg"])
        if v and v[1] is None and x.get("g") and UPPER.search(x["g"]):
            grp_n[x["pg"]] = grp_n.get(x["pg"], 0) + 1
        if v and v[1] is not None:
            po_teams.setdefault(x["pg"], set()).add(tkey(x["tm"]))
    P, R, I_ = {}, {}, {}
    for x in res:
        k = tkey(x["tm"])
        if x["pg"] in intl:
            pl = str(x.get("pl") or x.get("pn") or "").strip()
            if pl:
                I_[(k, intl[x["pg"]])] = pl
            continue
        try:
            n = int(x.get("pn"))
        except (TypeError, ValueError):
            continue
        nm, w, lg = seg[x["pg"]]
        if w is not None:
            if w:
                fin = po_teams.get(final_po.get((lg, nm)), set())
                n = len(fin) + max(1, n - len(po_teams.get(x["pg"], set()) & fin))
            P[(k, nm)] = min(P.get((k, nm), 999), n + w)
        else:
            if x.get("g") and LOWER.search(x["g"]):
                n += grp_n.get(x["pg"], 0)
            R[(k, nm)] = min(R.get((k, nm), 999), n)
    out = {}
    for (k, nm) in set(P) | set(R) | set(I_):
        if (k, nm) in I_:
            c = ("F" if nm == "s1" else "M") + I_[(k, nm)]
        else:
            p, r = P.get((k, nm), 999), R.get((k, nm), 999)
            c = f"P{p}" if p < 100 else (f"I{p - 100}" if p < 999 else (f"R{r}" if r < 999 else ""))
        if c:
            out.setdefault(k, {})[nm] = c
    # 各賽段名單上的教練（使用者 2026-11-24「沒在這隊執教這個賽段就寫 -」）：c1／c2／c3＝那一段（例行賽＋季後賽）賽事名單上職稱含 Coach 的人（頁名小寫）
    #   前端主教練格的 S1～S3：這一段有名單、名單上沒有他 ⇒ 寫 –。查不到名單的段不填（前端照舊顯示隊伍成績）
    try:
        cseg = {}
        for lg, L in by_lg.items():
            sps = []
            for t in L:
                if str(t.get("po")) != "1" and t["sp"] not in sps:
                    sps.append(t["sp"])
            sps = sps[-3:]
            for sp, nm in zip(sps, ["c1", "c2", "c3"][3 - len(sps):]):
                for t in L:
                    if t["sp"] == sp:
                        cseg[t["pg"]] = nm
        cp = list(cseg)
        cr = []
        for i in range(0, len(cp), 20):
            cr += cargo({"tables": "TournamentPlayers=TP", "fields": "TP.Team=tm,TP.Link=p,TP.OverviewPage=ov",
                         "where": "TP.OverviewPage IN " + _in(cp[i:i + 20]) + ' AND TP.Role LIKE "%Coach%"', "limit": "5000", "format": "json"})
        CS = {}
        for x in cr:
            if x.get("tm") and x.get("p") and x.get("ov") in cseg:
                CS.setdefault((tkey(x["tm"]), cseg[x["ov"]]), set()).add(str(x["p"]).replace("_", " ").lower())
        for (k, nm), v in CS.items():
            out.setdefault(k, {})[nm] = sorted(v)
    except Exception as e:
        print(f"   各賽段教練名單查詢失敗（略過）：{type(e).__name__} {str(e)[:100]}")
    return out


def rumor_any(rumor, tm):
    return any(t == tkey(tm) for t, _ in rumor)


def succ_rekey(rumor, succ):
    """接手席位的新隊（OPT 接 DIG）在 build() 裡是用舊隊名那一列去算、最後才改掛新隊名 ⇒ 標在新隊名底下的傳聞
    要併到舊隊名的鍵，不然 rumor.get((tkey(tm), rr)) 永遠對不上：人進不了那一格，也連帶進不了自由人區
    （2026-11-25 23:47 每小時複查：第一則「去 OPT」的傳聞 Zven 在陣容表上整個消失）。
    只搬鍵，條目自己的 tm 不動（消息列與「可能轉會」的去向仍然顯示新隊）。rumor＝parse_sheep 的結果，succ＝{新隊名: 舊隊名}。"""
    for n_, o_ in (succ or {}).items():
        nk, ok = tkey(n_), tkey(o_)
        if nk == ok:
            continue
        for k_ in [k_ for k_ in rumor if k_[0] == nk]:
            L_ = rumor.get((ok, k_[1]), []) + rumor.pop(k_)
            rumor[(ok, k_[1])] = sorted(L_, key=lambda v: v["d"], reverse=True)
    return rumor


def tkey(n):
    return re.sub(r"\s*\([^()]*\)\s*$", "", n or "").strip().lower()


_NM = r"(?:‹([^|›]+)\|([^›]+)›|([A-Za-z0-9][A-Za-z0-9_.'-]*(?: [A-Z][A-Za-z0-9_.'-]*)?))"


def _name(m, i):
    pg, disp, plain = m.group(i), m.group(i + 1), m.group(i + 2)
    return (disp or plain or "").strip(), urllib.parse.unquote(pg or "").replace("_", " ")   # 頁名可能是 %28…%29 編碼（Noah 連錯頁，使用者 2026-11-20）


TIP_EN = {}
# 只傳出「要離隊」、沒寫去哪一隊的報導（使用者 2026-11-25「有離隊傳聞 但還沒宣布的也綠色」）：
#   fetch_transfers 從 PTT 條目的 out＝[[名字, 原隊全名, 一句話]] 填進來，每筆 {n, p, tm（原隊）, d, tip, src, u}。
#   build() 把它掛成那個人在原隊格子（與自由人列）的 ro，去向 to 是空字串 ⇒ 前端畫綠字、小框寫「傳聞離隊」。
LEAVE_RUMORS = []


def parse_sheep(sheep):
    """Sheep 推文 → {(隊, 位置): [{n, p, d, tip, from}]}；同一人只留最新一則（照日期由舊到新覆蓋）"""
    # 使用者 2026-11-20「一個選手最多有三個傳聞隊伍 取前三隊」：同一人留最新的三支傳聞隊伍（同一隊只留最新一則）；
    #   官方消息一出就只剩那一則，官方之後又有新傳聞則以新傳聞為主
    best = {}

    def put(n_, it):
        L = best.get(n_) or []
        if it["st"] != "rumor" or any(v["st"] != "rumor" for v in L):
            L = []
        L = [v for v in L if tkey(v["tm"]) != tkey(it["tm"])] + [it]
        best[n_] = L[-3:]

    for x in sorted(sheep, key=lambda x: x["d"]):
        # 只有「官方」續約／留隊才蓋掉之前的轉隊傳聞；續留本身也只是傳聞的不蓋（使用者 2026-11-20「Viper 去 KRX 的消息怎麼不見了」：
        #   BLG 加碼留人是傳聞、去 KRX 也是傳聞，兩邊都要看得到）
        for n_ in (x.get("stay") or []) if (x.get("st") or "rumor") != "rumor" else []:   # 之後的續約／留隊消息蓋掉之前的傳聞（最新動向為主）
            best.pop(n_.lower(), None)
        tags = x.get("tags") or []
        zh = x.get("zh") or ""
        plain = re.sub(r"‹[^|›]+\|([^›]+)›", r"\1", re.sub(r"§[A-Z]+§", "", zh))
        tip = re.sub(r"^【[^】]+】", "", plain).strip()
        # 英文版小框的引用句（使用者 2026-11-21「英文版的小框新聞沒有翻譯成英文」）：中文句 → 英文句的對照表，前端查表（TIP_EN 由 fetch_transfers 寫進 transfers.js 的 tipEn）
        en_ = re.sub(r"‹[^|›]+\|([^›]+)›", r"\1", re.sub(r"§[A-Z]+§", "", x.get("en") or ""))
        en_ = re.sub(r"[ \t]?[\U0001F1E6-\U0001F1FF]{2}", "", en_)
        ln_ = [z.strip() for z in re.sub(r"^\s*\[[A-Z ]+\]\s*", "", en_).strip().split("\n") if z.strip()]
        en_ = ln_[0] if ln_ else ""
        if en_.endswith(":"):   # 陣容名單型的推文：第一行是標題，後面一行一個人 ⇒ 接成一句
            en_ += " " + " / ".join(z for z in ln_[1:6] if "?" not in z and len(z) <= 40)
        if tip and en_:
            TIP_EN[tip] = en_
        st = x.get("st") or "rumor"
        inn = [t for t in tags if len(t) > 2 and t[2] == "in" and t[1]]
        out = [t[1] for t in tags if len(t) > 2 and t[2] == "out" and t[1]]
        if "陣容" in zh and "：" in zh and len([t for t in tags if t[1]]) == 1:
            tm = [t for t in tags if t[1]][0][1]
            body = zh.split("：", 1)[1]
            body = re.split(r"[。；]", body)[0]
            for i, it in enumerate(body.split("／")[:5]):
                it = re.sub(r"§[A-Z]+§", "", it).strip()
                if not it or "未定" in it or "?" in it:
                    continue
                m = re.match(_NM, it)
                if m:
                    n, pg = _name(m, 1)
                    put(n.lower(), {"tm": tm, "rr": LANES[i], "n": n, "p": pg, "d": x["d"], "tip": tip, "st": st, "src": x.get("src") or "", "u": x.get("url") or ""})
            continue
        if x.get("kind") not in ("join", "both") or len(inn) != 1:
            continue
        # who＝[名字, 頁名, 路線]：PTT 人工判讀的 mv 直接指名（一句話裡有好幾個人時，不能靠「第一個帶路線記號的名字」認人——
        #   使用者 2026-11-20「DK 將從二隊拉上 Jaehyuk 怎麼沒注記到轉會表上」：句子前面先出現帶記號的 Cloud，Jaehyuk 被認成 Cloud）
        if x.get("who"):
            n, pg, lane_ = x["who"]
            put(n.lower(), {"tm": inn[0][1], "rr": lane_, "n": n, "p": pg, "d": x["d"], "tip": tip, "st": st, "src": x.get("src") or "", "u": x.get("url") or "",
                            "from": out[0] if out else "", "sr": x.get("sr") or ""})
            continue
        # 路線記號也認 §COACH§（使用者 2026-11-21「據 Inven，教練Roach 將出任 T1 2027 年主教練…怎沒列出」：Sheep 的教練傳聞原本完全進不了陣容表，
        #   只有 PTT 條目手寫的 mv 才會）。transfers_sheep_src.json 的 zh 寫 §COACH§名字 即可；句子講明「出任／擔任…主教練」（或英文 as Head Coach）的放主教練欄，其餘放後勤欄
        # 2026-12-04：只在「考慮過」之前的句子找人——「PhyMini 將加入 Disguised…；DSG 也考慮過 APA、Callme、Poby」這種，後面列的是沒選上的人選。
        #   PhyMini 沒有 wiki 頁、名字沒帶路線記號 ⇒ 原本第一個帶記號的名字是 APA，被當成要加入 DSG（Yakkey 那則同理掛了 Mobility；
        #   Tier 表 DSG 中路因此顯示 APA）。真正加入的新秀由 PTT 來源檔那則 hide 的 mv 補（sheep-dsg-rookies-20261128）
        m = re.search(r"§(TOP|JNG|MID|BOT|SUP|COACH)§" + _NM, zh.split("考慮過")[0])
        if not m:
            continue
        n, pg = _name(m, 2)
        it_ = {"tm": inn[0][1], "rr": m.group(1), "n": n, "p": pg, "d": x["d"], "tip": tip, "st": st, "src": x.get("src") or "", "u": x.get("url") or "",
               "from": out[0] if out else ""}
        if m.group(1) == "COACH" and (re.search(r"(出任|擔任|接任|接掌|成為|轉任)[^。；，、]{0,24}主教練", zh)
                                      or re.search(r"\bas (?:the |their |its )?(?:new |next )?head coach\b|\bbecome [^.\n]{0,30}head coach\b", x.get("en") or "", re.I)):
            it_["sr"] = "HC"
        # ↑ 2026-12-02：中間可隔的字數 14 → 24、英文補「become … Head Coach」——「Memento 將出任 Fnatic 2027 LEC 主教練」（中間 17 字）原本沒被認成主教練，
        #   掉在後勤欄；WarHorse → Fnatic 推翻後 Fnatic 主教練格就只剩要走的 GrabbZ
        put(n.lower(), it_)
    # 使用者 2026-11-22「如果一個選手有兩隊以上的傳聞 那麼都只各保留三天 三天後只保留最近那隊的消息」「來確保傳聞能精準顯示」：
    #   同一人有兩支以上的傳聞隊伍時，最新那一隊一直留著；比較舊的那幾隊，從它自己那則消息的時間算起滿三天（72 小時）就不再列。
    #   只有一隊傳聞的人不受影響（沒有新消息就一直留著）。陣容表的黃字、原隊的「可能轉會」去向、自由人區的補列都是從這份結果來的，一起生效；消息分頁不動
    import datetime as _dt3
    now3 = _dt3.datetime.now()

    def _age_h(v):
        d = str(v.get("d") or "")
        for fmt, n in (("%Y-%m-%d %H:%M", 16), ("%Y-%m-%d", 10)):
            try:
                return (now3 - _dt3.datetime.strptime(d[:n], fmt)).total_seconds() / 3600
            except ValueError:
                pass
        return 0   # 日期看不懂就當成剛出來的，不擅自拿掉

    for n3, L3 in list(best.items()):
        if len(L3) >= 2 and all(v["st"] == "rumor" for v in L3):
            best[n3] = [v for v in L3[:-1] if _age_h(v) <= 72] + [L3[-1]]
    res = {}
    for L in best.values():
        for v in L:
            res.setdefault((tkey(v["tm"]), v["rr"]), []).append(v)
    # 同一隊同一路有好幾則傳聞 ⇒ 只留最新一篇的（使用者 2026-11-20「任何傳聞都以最新的動向為主」：KRX 打野 Kanavi 11/17 → Lucid 11/19）；官方消息不動
    #   2026-11-20 之後改成「一個選手最多三支傳聞隊伍」⇒ 這條停用：不然 Lucid（GEN 11/19 早上、KRX 11/19 下午）在 GEN 那格會被後來的 Sharvel 擠掉，
    #   每個人永遠只剩一隊。同一格會並列好幾位傳聞人選（新的在前）
    for k_, L_ in res.items():
        L_.sort(key=lambda v: v["d"], reverse=True)
    return res
