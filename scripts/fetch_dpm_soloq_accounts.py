# -*- coding: utf-8 -*-
"""用 dpm.lol 職業頁 API 重建 soloq 帳號清單（使用者定案 2026-07-20）。
端點 /v1/pros/{選手名} → {"players":[{puuid, gameName, tagLine, displayName, team, lane, platform, ranks, lastMatchTimestamp}...]}
puuid 即 dpm 可用 puuid（=dpmPuuid，免再 resolve）；team 欄用來比對消歧（同名不同隊，如 TL Morgan vs BRION Morgan）。
路由（使用者定案）：LCS/LEC/CBLOL（dpm 職業聯賽）以 dpm 為主＝整個換成 dpm 帳號；其餘（LPL/LCK…）以 OBGG 為主＝保留現有再 union 補 dpm。
名單＝現有 soloq_accounts.json 的 (player, team)（即比賽數據出現過的隊伍/選手）。峡谷之巅 dpm 不收，天然過濾。
安全：預設寫到 soloq_accounts.preview.json 並印 diff，不碰現行檔（--apply 才覆寫、先備份 .bak）。best-effort：過不了 Cloudflare 就中止不動檔。
用法：python scripts\\fetch_dpm_soloq_accounts.py         # 產生 preview + diff
      python scripts\\fetch_dpm_soloq_accounts.py --apply # 確認後正式覆寫
"""
import io, sys, json, os, re, time, urllib.parse

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
ACCOUNTS = os.path.join(HERE, "soloq_accounts.json")
PREVIEW = os.path.join(HERE, "soloq_accounts.preview.json")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
DPM_LEAGUES = ["lcs", "lec", "cblol"]           # 以 dpm 為主的職業聯賽
PLAT = {"NA1": "na1", "KR": "kr", "KR1": "kr", "EUW1": "euw1", "EUN1": "eun1", "BR1": "br1",
        "LA1": "la1", "LA2": "la2", "OC1": "oc1", "TR1": "tr1", "RU": "ru", "JP1": "jp1"}
TODAY = time.strftime("%Y-%m-%d")   # 寫進每筆的 dpmSeen（dpm 選手檔今天確認過這個 riotId）
# 隊碼正規化（僅列已知差異；相同者不需列）。右邊一律是 **load_abbr() 的真縮寫**，一份表兩個用途：
#   ① dpm／OBGG 的隊碼 → 本清單隊碼（LOUD 在 dpm 叫 LLL、Team Liquid 叫 TLAW）
#   ② 清單裡殘留的舊隊碼 → 同一個真縮寫。不收斂的話 (選手,隊) 分組會把同一人拆成兩組互相
#      看不到，帳號各存一份、逐場各抓一份、積分排行榜出現重複列（實測 Aiming 6 列但只有 3 個帳號）。
# ⚠ 方向別寫反：真縮寫是 GEN／TL／KRX／DNS／LOUD（比賽資料 match_roster 給的就是這些），
#    GENG／TLAW／DRX／DNF 才是外來碼。前端 index.html 的 TEAM_ALIAS 是**顯示用**、方向相反
#    （KRX→DRX 顯示成 DRX），兩者不要混為一談。
TEAM_ALIAS = {"GENG": "GEN", "TLAW": "TL", "DRX": "KRX", "DNF": "DNS", "LLL": "LOUD"}
# 使用者本機(localStorage USER_TABBR)改過、但 STATIC_TABBR 仍是舊值的縮寫覆寫（Python 抓不到 localStorage，這裡補）；key=隊全名小寫
ABBR_OVERRIDE = {"fluxo w7m": "FX"}
# 積分頁不列/不抓的選手（已離隊且不再於一級聯賽出場、遭永久禁賽等）；正規化小寫名。
# ⚠ 只擋積分（排位）那一側，**比賽紀錄一律保留**——他打過的職業比賽是既成事實，
#    英雄/選手/戰隊/比賽BP/陣容職業賽都照常收。要同步改 index.html 的 RANK_BL。
# naiyou：2026-08-06 使用者指示，打假賽遭永久禁賽 → 積分與每日戰況都不列。
BLOCK_PLAYERS = {"castle", "naiyou"}


def norm(s):
    return re.sub(r"\s+", "", str(s or "")).lower()


def load_disowned_idx(path=None):
    """歸屬剔除名單（csv_cache/soloq_disowned.json）→ normalize 過的 rid 索引；讀不到回 {}（union 分支就不過濾）。"""
    try:
        import soloq_disowned
        return soloq_disowned.index(soloq_disowned.load(path))
    except Exception as _e:
        print(f"（歸屬剔除名單讀不到，union 分支不過濾：{_e}）", flush=True)
        return {}


def disowned_hit(dis_idx, rid, tm, pl):
    """union 分支：既有帳號 dpm 這次沒回報（沒 de），而名單記過「rid 曾從 tm|pl 剔除、其實是別人的」→ 回那筆紀錄。
    2026-09-08 #67：以前這種帳號只有帶 dpmPuuid 才會進 ORPHANS 去複查；③ OBGG 補回來的沒有 puuid ⇒ 複查看不到 ⇒ 留著 ⇒
    ⑤b 補到 puuid ⇒ ⑤d 用它抓幾百場別人的比賽 ⇒ 22:00 才剔除。名單有記就直接剔除，不必再等一班。
    只認 from == 隊|名（同名選手不牽連）；dpm 這次有回報（de）就是現行歸屬，名單自動失效（呼叫端不會問到這裡）。"""
    if not dis_idx:
        return None
    try:
        import soloq_disowned
        return soloq_disowned.disowned_from(dis_idx, rid, f"{tm}|{pl}")
    except Exception:
        return None


def _union_one(e, dbr, dbp, tm, pl, dpm_ents, dis_idx, diff_lines, ORPHANS):
    """union 分支逐隻既有帳號：回傳要保留的 dict（可能改了 riotId／puuid／dpmSeen），或 None＝剔除（名單已記是別人的）。
    #67 從 main() 原封抽出來好測；改名／錯配／ORPHANS 三條路一個字沒動，只多了名單那條。
    ⚠ 2026-08-17 全面檢視：帳號檔可能存著「名字對、puuid 卻是另一隻」的錯配（DNS Clozer 的 Maldives#0727 掛著
       舊帳號 인천물주먹 的 puuid → 逐場一直抓到 2025-10 就停、--missing 補回 0 場）。以前這裡只在缺 puuid 時才補，
       錯配永遠不會被修。改成 **dpm 今天回報的 name↔puuid 為準**：
       ① 我方 puuid 在 dpm 名下但名字不同 → 帳號改過名，riotId 回寫成 dpm 現名（舊名若 dpm 也另有一隻，呼叫端會補進來）
       ② 我方名字在 dpm 名下但 puuid 不同、且我方 puuid dpm 不認 → puuid 錯配，換成 dpm 的
       ③ 名字／puuid dpm 都不認 → 名單記過是別人的就剔除；否則留著（OBGG 才有的小號），但記下來給後面查歸屬（/v1/players/{puuid} 的 displayName）"""
    e = dict(e)
    de = dbr.get(norm(e["riotId"]))
    dp = dbp.get(e.get("dpmPuuid") or "")
    if dp and norm(dp["riotId"]) != norm(e["riotId"]):
        diff_lines.append(f"  [改名] {tm}|{pl}: {e['riotId']} → {dp['riotId']}（同 puuid，dpm 現名）")
        e["riotId"] = dp["riotId"]; e["platform"] = dp.get("platform") or e.get("platform")
        de = dp
    elif de and de.get("dpmPuuid") and e.get("dpmPuuid") and de["dpmPuuid"] != e["dpmPuuid"] and not dp:
        diff_lines.append(f"  [錯配] {tm}|{pl}: {e['riotId']} 的 puuid {e['dpmPuuid'][:10]}… ≠ dpm {de['dpmPuuid'][:10]}… → 換成 dpm 的")
        e["dpmPuuid"] = de["dpmPuuid"]
    if de:
        e["dpmSeen"] = de.get("dpmSeen")   # dpm 今天仍回報這個名字 → 蓋新日期（沒有 de 就留舊日期，改名回寫的守門自然失效）
        if de.get("dpmRank"):
            e["dpmRank"] = de["dpmRank"]
        if de.get("dpmPuuid") and not e.get("dpmPuuid"):
            e["dpmPuuid"] = de["dpmPuuid"]
        e.pop("dpmOwner", None)
    else:
        _dis = disowned_hit(dis_idx, e["riotId"], tm, pl)
        if _dis:
            diff_lines.append(f"  [歸屬] {tm}|{pl}: {e['riotId']} 名單已記是「{_dis.get('owner') or '?'}」的帳號"
                              f"（{str(_dis.get('at') or '')[:16]}）→ 剔除（不等 puuid 複查）")
            return None
        if e.get("dpmPuuid") and dpm_ents:      # dpm 有這位選手的檔卻不含這隻帳號 → 之後查歸屬
            ORPHANS.append(e)
    return e


def _keep_pinned(existing, dpm_ents, tm, pl, dis_idx, diff_lines, ORPHANS):
    """dpm 為主的隊整批換成 dpm 帳號時，留下 TTP／人工補的帳號（dpm 名下沒有的那些）。
    2026-11-03 #2520：SR Zeyzal 的 Cosgoat／Cosmoat 每班先被 [換] 洗掉、再被 ⑤a2 當成新增併回，⑤b 反查到的 dpmPuuid 也跟著丟，
    每班重查（11-02 22:00、11-03 22:00 碰上限流就查不到，這班逐場沒問到它）。而且 TTP 只補稽核有問題的選手，
    他一恢復正常就不會再併回，帳號會真的消失。
    dpm 也回報的（同名或同 puuid）不留，以 dpm 那筆為準；其餘走 _union_one，改名／錯配／歸屬名單／ORPHANS 照舊判。"""
    dbr = {norm(e["riotId"]): e for e in dpm_ents}
    dbp = {e["dpmPuuid"]: e for e in dpm_ents if e.get("dpmPuuid")}
    out = []
    for e in existing:
        if not (e.get("ttp") or e.get("manual")):
            continue
        if norm(e["riotId"]) in dbr or (e.get("dpmPuuid") or "") in dbp:
            continue
        k = _union_one(e, dbr, dbp, tm, pl, dpm_ents, dis_idx, diff_lines, ORPHANS)
        if k is not None:
            out.append(k)
    return out


def canon_team(t):
    return TEAM_ALIAS.get(t, t)


def dpm_rank(a):
    """dpm /v1/pros 每帳號附帶的牌位(ranks[0])→存起來；Riot account-v1 查不到舊 riotId(改名等)時，fetch_soloq.py 拿它當備援。"""
    rk = ((a.get("ranks") or [{}])[0]) or {}
    return {"tier": rk.get("tier"), "rank": rk.get("rank"), "lp": rk.get("leaguePoints")} if rk.get("tier") else None


def match_players():
    """比賽數據(data_2026.js)裡實際出場過的選手名(正規化 set)——只重抓這些人，教練/替補等沒出場的不抓（使用者定案 2026-07-20）。"""
    s = set()
    try:
        d0 = open(os.path.join(ROOT, "data", "data_2026.js"), encoding="utf-8", errors="replace").read()
        J = json.loads(re.sub(r";\s*$", "", re.search(r"window\.LOL_DATA\s*=\s*(\{.*)", d0, re.S).group(1)))
        raw = J["tabs"]["RAW_DATA"]; hdr = raw[0]; C = {h: i for i, h in enumerate(hdr)}
        bi, ri, pi = C.get("blue_playername"), C.get("red_playername"), C.get("participantid")
        for r0 in raw[1:]:
            try:
                if not (1 <= int(r0[pi]) <= 5):
                    continue
            except Exception:
                continue
            for i2 in (bi, ri):
                if i2 is not None and i2 < len(r0) and r0[i2]:
                    s.add(norm(r0[i2]))
    except Exception as e:
        print(f"（比賽數據出場名單載入失敗：{e}）", flush=True)
    return s


def load_abbr():
    """從 index.html 抽 STATIC_TABBR（隊全名→縮寫）＋ ABBR_OVERRIDE，供 Python 端算隊縮寫（localStorage 的 USER_TABBR 抓不到）。"""
    st, html = {}, ""
    # 用 regex 抽 "全名":"縮寫" 配對，**不要 json.loads**——STATIC_TABBR 內含 JS 註解(// …)，
    # json 會整塊解析失敗而靜默退回「壓縮全名前5字」，產生 TOPES/THUND/ANYON 這種假隊碼，
    # 使得那些帳號在前端永遠查不到（2026-07-29 修；每天的 update_log 其實都印了這行警告）。
    pair = lambda s: re.findall(r'"([^"]+)"\s*:\s*"([^"]*)"', s)
    try:
        html = open(os.path.join(ROOT, "index.html"), encoding="utf-8", errors="replace").read()
        m = re.search(r"const STATIC_TABBR=\{(.*?)\};", html, re.S)
        if m:
            st = {k.strip().lower(): v for k, v in pair(m.group(1)) if v}
    except Exception as e:
        print(f"（STATIC_TABBR 載入失敗：{e}）", flush=True)
    # 前端 abbrOf 是多層鏈（STATIC → PROMO → WIKI → LP），Python 端也要吃齊，否則涵蓋率遠不如前端
    for fn in ("promo_abbr.js", "team_abbr_wiki.js", "leaguepedia.js"):
        p = os.path.join(ROOT, fn)
        if not os.path.exists(p):
            continue
        try:
            body = open(p, encoding="utf-8", errors="replace").read()
            if fn == "leaguepedia.js":                       # 只取 LP_TABBR 那一段
                mm = re.search(r"LP_TABBR\s*=\s*\{(.*?)\};", body, re.S)
                body = mm.group(1) if mm else ""
            for k, v in pair(body):
                if v and len(v) <= 8:
                    st.setdefault(k.strip().lower(), v)
        except Exception as e:
            print(f"（{fn} 縮寫表載入失敗：{e}）", flush=True)
    # 國家隊（亞運／ENC／KeSPA 邀的國家隊）：前端另有一張 NAT_ABBR（IOC 三碼），
    # STATIC_TABBR 裡沒有 ⇒ Python 端原本只能退回「壓縮全名前 5 字」，把
    # South Korea (National Team) 算成 SOUTH、United States (National Team) 算成 UNITE，
    # 跟前端的 KOR／USA 對不上。只有「整年沒打俱樂部」的選手才會被 match_roster 指到國家隊，
    # 一指到就是前端查不到的孤兒列（2026-09-21 亞運補進主資料後才會踩到）。
    # 同樣從 index.html 抽 ⇒ 單一真相，不在 Python 另抄一份國名表。
    mn = re.search(r"const NAT_ABBR=\{(.*?)\};", html, re.S) if html else None
    if mn:
        body = mn.group(1)
        got = re.findall(r'"([^"]+)"\s*:\s*"([A-Z]{2,4})"', body)          # 多字國名一定有引號
        got += re.findall(r'(?:^|[,{\s])([A-Za-z\u00c0-\u024f]+)\s*:\s*"([A-Z]{2,4})"', body)
        n0 = len(st)
        for k, v in got:
            k = k.strip()
            if k and v:
                st.setdefault(("%s (national team)" % k).lower(), v)
        print(f"  國家隊縮寫（NAT_ABBR）：+{len(st) - n0} 筆", flush=True)
    st.update({k.lower(): v for k, v in ABBR_OVERRIDE.items()})
    print(f"  隊縮寫對照表：{len(st)} 筆", flush=True)
    return st


_AB_RAW_WARN = set()


def norm_ab(ab, warn=False):
    """隊碼正規化：對齊前端 abbrOf 的最後一步（大寫化＋去掉點）。
    ⚠ 縮寫鏈最後一層 team_abbr_wiki.js 存的是 **Leaguepedia 原始 Short**，會大小寫混寫
      （Invictus Gaming 的 Short 就是 "iG"）。前端 abbrOf 一律 toUpperCase 再去點，
      Python 端以前只有「查無 → 壓縮全名前5字」那條退路 upper()，查得到的直接照抄
      ⇒ 只要某隊在 STATIC_TABBR 缺席、只靠 LP 兜底，就會產生 "iG|Xun" 這種
      前端永遠對不上的隊碼（同一個坑讓 scripts/bplive/label_pending.py 2026-09-09 10:00 那班
      丟掉 41 張 IG 的 BP 樣本——它只讀 team_abbr_wiki.js、沒有 STATIC 那層擋著）。
    2026-09-09 精進迴圈 #80 實測：2025＋2026 主資料出現過的隊名，整條鏈 0 筆會被這裡改動
      ⇒ 純粹是「以後新隊只在 LP 表裡」的閂，不是修現況。
    warn=True 只給「真的要生一個隊碼出來」的呼叫點（match_roster／假隊碼自癒），
      真的改到會印一行（每個原值只印一次）；拿來當集合正規化（valid 那種掃全表 3400 筆、
      其中 480 筆本來就大小寫混寫）時不要開，否則整份日誌被洗版。"""
    s = (ab or "").upper().replace(".", "")
    if warn and ab and s != ab and ab not in _AB_RAW_WARN:
        _AB_RAW_WARN.add(ab)
        print(f"  （隊碼正規化：縮寫表給的 {ab!r} → {s!r}）", flush=True)
    return s


def fix_legacy_team_codes(acc, abbr, fullnames=None):
    """自癒：把過去因對照表載入失敗而寫進去的「全名前5字」假隊碼改回真縮寫。
    截斷碼是可反推的（同一套算法），唯一對應時才改，避免誤判。
    fullnames＝主資料實際出現過的隊全名；**只用這些來反推**，否則 wiki 表裡的青訓隊會造成歧義
    （Top Esports / Top Esports Challenger 前 5 字都是 TOPES → 不唯一就永遠修不掉）。"""
    valid = {norm_ab(v) for v in abbr.values() if v}   # 真正在用的縮寫，一律不動（GEN/TL/KRX/DNS 等都在裡面；GENG/TLAW/DRX/DNF 不在，那些走 TEAM_ALIAS）
    src = {f.lower(): abbr.get(f.lower()) for f in (fullnames or [])} if fullnames else abbr
    trunc = {}
    for full, ab in src.items():
        if not ab:
            continue
        t = re.sub(r"[^A-Za-z0-9]", "", full)[:5].upper()
        if len(t) == 5 and t not in valid and t != norm_ab(ab):   # 只認「長度剛好 5 且不是任何已知縮寫」的截斷碼
            trunc.setdefault(t, set()).add(ab)
    fixed = {}
    for a in acc:
        tm = str(a.get("team") or "")
        cand = trunc.get(tm.upper()) if len(tm) == 5 and tm.upper() not in valid else None
        if len(cand or ()) == 1:
            new = norm_ab(next(iter(cand)), warn=True)
            if new != tm:
                a["team"] = new
                fixed[tm] = new
    if fixed:
        print("  修正假隊碼：" + "、".join(f"{k}→{v}" for k, v in sorted(fixed.items())), flush=True)
    return acc


def match_roster(abbr):
    """比賽數據(data_2026.js)每位出場選手 → 我方隊縮寫。隊縮寫＝隊全名經 STATIC_TABBR 換算；取該選手**最後一次出場（依日期）**的隊。
    ⚠ 2026-08-17 修：以前用「列的先後」當最近，但主資料不是嚴格照日期排（KeSPA 盃 12 月的列在檔尾、gol.gg 補檔在後面），
       Flandre/fengyue/Jiwoo 會被指到早就離開的隊、Seany/Kati/RayFarky 被指到國家隊。改成比日期，
       且**國家隊（(National Team)／KeSPA 國家隊）只在該選手今年沒打任何俱樂部時才算**。回 {選手名: 隊縮寫}。"""
    out = {}
    try:
        d0 = open(os.path.join(ROOT, "data", "data_2026.js"), encoding="utf-8", errors="replace").read()
        J = json.loads(re.sub(r";\s*$", "", re.search(r"window\.LOL_DATA\s*=\s*(\{.*)", d0, re.S).group(1)))
        raw = J["tabs"]["RAW_DATA"]; hdr = raw[0]; Cc = {h: i for i, h in enumerate(hdr)}
        bp, rp, pi = Cc.get("blue_playername"), Cc.get("red_playername"), Cc.get("participantid")
        bt, rt, di = Cc.get("blue_teamname"), Cc.get("red_teamname"), Cc.get("date")
        best = {}   # 選手 → (是否俱樂部, 日期, 隊碼)：俱樂部優先、再比日期
        for r0 in raw[1:]:
            try:
                if not (1 <= int(r0[pi]) <= 5):
                    continue
            except Exception:
                continue
            d = str(r0[di] or "")[:16] if (di is not None and di < len(r0)) else ""
            for pcol, tcol in ((bp, bt), (rp, rt)):
                if pcol is None or tcol is None or pcol >= len(r0) or not r0[pcol]:
                    continue
                full = str(r0[tcol] if (tcol is not None and tcol < len(r0)) else "").strip()
                ab = norm_ab(abbr.get(full.lower(), ""), warn=True) or re.sub(r"[^A-Za-z0-9]", "", full)[:5].upper()
                club = 0 if re.search(r"national team|\(national\)|國家隊", full, re.I) else 1
                k = str(r0[pcol]).strip()
                cand = (club, d, ab)
                if k not in best or cand > best[k]:
                    best[k] = cand
        out = {k: v[2] for k, v in best.items()}
    except Exception as e:
        print(f"（match_roster 失敗：{e}）", flush=True)
    return out


def _rekey_files(mapping):
    """轉隊後把逐場檔（soloq_matches/pN.js）內部宣告的 "舊隊|選手" 鍵改成新隊，否則索引裡變孤兒
    （每日戰況同一人兩列、積分頁點不進去）。索引由檔案內部鍵重建，改鍵後跑 build_soloq_index 即可。"""
    import glob, subprocess
    outdir = os.path.join(ROOT, "soloq_matches")
    n = 0
    for fp in glob.glob(os.path.join(outdir, "p*.js")):
        try:
            with open(fp, encoding="utf-8") as f:
                head = f.read(400)
            m = re.match(r'window\.__sqLoad\((".*?"),', head, re.S)
            if not m:
                continue
            key = json.loads(m.group(1))
            if key not in mapping:
                continue
            body = open(fp, encoding="utf-8").read()
            new_head = "window.__sqLoad(" + json.dumps(mapping[key], ensure_ascii=False) + ","
            body = new_head + body[len(m.group(0)):]
            open(fp, "w", encoding="utf-8").write(body)
            n += 1
            print(f"  逐場檔改鍵：{os.path.basename(fp)} {key} → {mapping[key]}", flush=True)
        except Exception as e:
            print(f"  （逐場檔改鍵失敗 {os.path.basename(fp)}：{e}）", flush=True)
    if n:
        try:
            subprocess.run([sys.executable, os.path.join(HERE, "build_soloq_index.py")], check=False)
        except Exception as e:
            print(f"（索引重建失敗：{e}）", flush=True)


def _launch(p):
    for kw in ({"channel": "chrome"}, {"channel": "msedge"}, {}):
        try:
            return p.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled"], **kw)
        except Exception:
            continue
    raise RuntimeError("找不到可用瀏覽器")


def _goto_dpm(pg, tries=3):
    """開 dpm 首頁：逾時 60 秒、失敗重試（2026-09-26 精進迴圈 #390）。

    09-26 10:00 班這一步用 playwright 預設 30 秒，`Page.goto: Timeout 30000ms exceeded`
    整支崩掉（exit 1，那一班的新人帳號探索沒跑）。其他 dpm 腳本早就是 60 秒；
    這裡再加重試，最後一次仍失敗才照舊丟例外（保留非零離開碼＝健檢警示）。
    """
    for i in range(tries):
        try:
            return pg.goto("https://dpm.lol/", wait_until="domcontentloaded", timeout=60000)
        except Exception as e:
            if i == tries - 1:
                raise
            print(f"  dpm 首頁載入失敗（第 {i + 1} 次：{str(e).splitlines()[0][:80]}），5 秒後重試…", flush=True)
            time.sleep(5)

def _warm(pg):
    """先問一次再決定要不要等（2026-09-09 #81）。

    舊寫法是 `for wait in (4,14,25,20): sleep(wait); 問一次` ⇒ **一定先付 4 秒**，
    可是 dpm 的 Cloudflare 盤查多半 goto 之後第一問就通：唯讀探針
    `autopilot/_r81_warm_probe.txt` 三趟冷開機（各自新瀏覽器）第一次回 200 的時間是
    0.96／0.73／0.56 秒，都在第一問就過。所以第一問改成不睡就問（wait=0），
    真的被盤查才照舊遞增等——等待序列後面完全沒動（4→14→25→20，總等待上限一樣 63 秒，
    問的次數還多一次），過不了的那種情況行為不變。
    """
    for wait in (0, 4, 14, 25, 20):
        if wait:
            time.sleep(wait)
        try:
            st = pg.evaluate("async()=>{const r=await fetch('/v1/esport/soloq/top-teams',%s);return r.status;}" % _FT)
        except Exception:
            st = 0
        if st == 200:
            return True
        print(f"  Cloudflare 盤查中（{st}），續等…[{time.strftime('%H:%M:%S')}]", flush=True)
    return False


# ── 2026-09-06 線 3 提速 ─────────────────────────────────────────────────────
# 舊寫法 436 位逐一 evaluate 一次 fetch（~0.6s）再 sleep 0.5s ＝ 472 秒，其中 218 秒純睡覺。
# 新寫法：一次 evaluate 用 Promise.all 同時查一批的**第一個名字變體**；查無的才退回舊的逐變體路徑。
# 每個結果帶 HTTP 狀態，一批裡出現限流／伺服器錯誤就整批退回舊路徑重查，不會把限流記成查無。
# 2026-09-08 #66：BATCH 6 → 12、固定 sleep(0.5) 改「兩批開始時間最小間隔」。實測（autopilot/_r66_probe1.txt）
#   dpm 對 24 並發一批 0.7s 仍全 200、沒有 429；批 12 免睡 48 名 1.9s，舊寫法 7.9s。436 名預估 73 批×1.0s ≈ 72s → 37 批×0.5s ≈ 19s。
#   限流／伺服器錯誤那一批照舊整批退回逐一查，另外把之後的批次大小減半（最低 3），不會一路撞牆。
# 2026-09-09 #73：BATCH 12 → 24、退路批次化。唯讀探針（autopilot/_r73_batch_probe.txt，真實 435 名切 4 組互不重疊、冷名單、
#   交錯 12/24/12/24）：bs=12 每百名 5.5／4.8s、bs=24 每百名 3.0／3.8s，狀態全 200／404、沒有 429；
#   「第一變體查無」的名字 435 名裡 8 名，逐名逐變體退路每名 0.7s 共 5.5s，改成其餘變體一次 Promise.all 只要 0.9s。
#   09-08 22:00 那班這一步 45.1s，預估 → ~32s。
BATCH = 24
MIN_GAP = 0.5          # 兩批 evaluate 開始時間至少隔這麼久；批次本身 ≥ 這個數就不睡
_BS = [BATCH]          # 目前批次大小（限流時減半）
_last_batch_t = [0.0]
# 2026-09-23 #220：頁內 fetch 一律帶逾時。09-22 22:00 那班歸屬複查的 Promise.all 有一個 fetch 永遠沒回來
#   （pg.evaluate 沒有逾時參數，Playwright 的 default_timeout 管不到 evaluate）⇒ 這一步卡滿 run_update 的 1800 秒
#   被收掉（exit 124）、帳號檔維持上一班、整班牆鐘 40 分鐘。逾時後批次版回 st:0（本來就走「留給逐一重問」），
#   逐一版丟例外（呼叫端本來就 except → None）。20 秒是正常單次（<1s）的 20 倍以上。
FETCH_TIMEOUT_MS = 20000
_FT = "{signal:AbortSignal.timeout(%d)}" % FETCH_TIMEOUT_MS
JS_ONE = "async(u)=>{const r=await fetch(u,%s);return r.ok?await r.json():null;}" % _FT
# 2026-09-15 #115：①限流／伺服器錯誤那一批**只重查出事的那幾個名字**，200／404 的直接收（減半＋睡 5 照舊，那是對伺服器客氣）。
#   09-14 22:00 那班第一批 24 個裡 1 個 500 ⇒ 舊寫法把 23 個 200 的好結果整批丟掉、睡 5 秒、24 名逐一逐變體重查，之後 413 名全用批 12，
#   這一步 107.6s（10:00 班 22.0s）。②逐批計時分項印進日誌（以前只有每 25 人一行進度，85s 去了哪裡看不出來）。
_STAT = {"batch_n": 0, "batch_s": 0.0, "batch_max": 0.0, "rest_n": 0, "rest_s": 0.0, "seq_n": 0, "seq_s": 0.0,
         "limit_n": 0, "limit_sleep": 0.0, "pace_sleep": 0.0, "kept": 0, "retry": 0}
_BAD = lambda st: ((st or 0) in (429, 403)) or ((st or 0) >= 500)     # 限流／伺服器錯誤（0＝fetch 例外不算，走退路再問一次）


def _stat_reset():
    for k in list(_STAT):
        _STAT[k] = 0.0 if isinstance(_STAT[k], float) else 0


def _stat_line(total_s=None):
    s = _STAT
    ln = ("dpm /v1/pros 分項：批次 %d 次 %.1fs（最慢 %.1fs）／退路 %d 次 %.1fs／逐一 %d 名 %.1fs／限流 %d 次（睡 %.0fs、直接收 %d 名、只重查 %d 名）／節奏補睡 %.1fs"
          % (s["batch_n"], s["batch_s"], s["batch_max"], s["rest_n"], s["rest_s"], s["seq_n"], s["seq_s"],
             s["limit_n"], s["limit_sleep"], s["kept"], s["retry"], s["pace_sleep"]))
    if total_s is not None:
        ln += "；總耗時 %.1fs" % total_s
    return ln


def _pace():
    """把固定 sleep(0.5) 改成「兩批開始時間至少隔 MIN_GAP」：批次本身花 0.47s 時只補睡 0.03s。"""
    dt = time.time() - _last_batch_t[0]
    if dt < MIN_GAP:
        _STAT["pace_sleep"] += MIN_GAP - dt
        time.sleep(MIN_GAP - dt)
    _last_batch_t[0] = time.time()


def _iter_batches(names):
    """依「目前」批次大小切塊——中途被限流減半後，後面的塊跟著變小。"""
    k = 0
    while k < len(names):
        chunk = names[k:k + max(1, _BS[0])]
        k += len(chunk)
        yield chunk
JS_MANY = """async(us)=>Promise.all(us.map(async u=>{ try{ const r=await fetch(u,%s);
  return {st:r.status, j: r.ok ? await r.json() : null}; }catch(e){ return {st:0, j:null}; } }))""" % _FT
_VARIANTS = lambda pl: [v for v in dict.fromkeys([pl, pl[:1].upper() + pl[1:], pl.title(), pl.upper(), pl.lower()]) if v]
_OK = lambda j: [a for a in ((j or {}).get("players") or []) if a.get("puuid") and a.get("gameName") and a.get("tagLine")]

# ── 2026-12-03 #4148：查無名單的負快取＋輪替 ─────────────────────────────────
# 病（LOG #4147）：「探索新增」名單 11-15 22:00 起 41 → 60 位，幾乎全是 dpm 查無的二級聯賽／國家隊選手，每位每班問 5 個
#   大小寫變體 ≈ 300 個問不到東西的請求 ⇒ dpm 限流（封鎖約 9～10 分鐘）⇒ 歸屬複查、⑤b 盤查、⑤d fetch_soloq_update
#   （每班白等 360 秒）全部撞牆。60 班留底：之前 ⑤d 被擋 4／24 班、之後 29／36 班。
# 改法：探索名單（＝完全沒有帳號的人，跳過不問的結果跟查無一模一樣）裡，連續 MISS_STREAK 班「每個變體都乾淨回 200／404
#   而查無」的名字進負快取；之後每班只輪到 1／MISS_ROT 重問（crc32(名字)+時段 均勻分散，不會同一班全部回來），
#   其餘這班不問。代價：dpm 新收錄這種邊緣選手，最慢晚 MISS_ROT 班（3 天）才抓到。
# 保險：①限流／伺服器錯誤／evaluate 例外造成的查無**不算數**（_CLEAN_MISS 只收每個變體都拿到 200／404 的）；
#   ②同一個時段（12 小時）重跑不重複加次數；③快取檔不在／壞掉／--no-miss-cache ⇒ 全部照舊問；④有帳號的人、
#   S17 名單補查的人永遠照問；⑤只有 --apply 才寫快取。沙盒 scripts/fetch_dpm_miss_cache_test.py。
import zlib
MISS_CACHE = os.path.join(ROOT, "csv_cache", "dpm_pros_miss.json")
MISS_STREAK = 3        # 連續幾班乾淨查無才開始輪替
MISS_ROT = 6           # 進輪替後每幾班重問一次（一天兩班 ⇒ 3 天）
MISS_SLOT_SEC = 43200  # 時段長度：12 小時（UTC 整點切，本地 08:00／20:00 ⇒ 10:00 與 22:00 兩班各落在一格）
_CLEAN_MISS = set()    # 這次執行裡「每個變體都乾淨查無」的名字（fetch_pros_rest 記）


def miss_slot(now=None):
    return int((time.time() if now is None else now) // MISS_SLOT_SEC)


def load_miss_cache(path=None):
    """讀不到／不是 {名字: {…}} ⇒ 空字典＝全部照舊問。path=None 才讀模組常數（測試好接管）。"""
    path = MISS_CACHE if path is None else path
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        return {}
    if not isinstance(d, dict):
        return {}
    return {k: v for k, v in d.items() if isinstance(v, dict)}


def save_miss_cache(cache, path=None):
    path = MISS_CACHE if path is None else path
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(tmp, path)


def _streak(e):
    try:
        return int((e or {}).get("streak") or 0)
    except (TypeError, ValueError, AttributeError):
        return 0


def miss_plan(cache, explore, slot, exempt=()):
    """回 (這班跳過不問的名字 set, 這班輪到重問的名字 list)。沒達門檻／exempt 的兩邊都不在＝照舊問。"""
    skip, due = set(), []
    for n in dict.fromkeys(explore):
        if n in exempt or _streak(cache.get(n)) < MISS_STREAK:
            continue
        if (zlib.crc32(n.encode("utf-8")) + slot) % MISS_ROT == 0:
            due.append(n)
        else:
            skip.add(n)
    return skip, due


def miss_update(cache, explore, clean, hit, skip, slot, today):
    """算新的快取內容（不寫檔）。只留還在探索名單裡的名字：
    跳過的原樣留；dpm 有回選手的（hit）拿掉；乾淨查無的次數 +1（同一時段只加一次）；問了但不乾淨的（限流…）原樣留。"""
    new = {}
    for n in dict.fromkeys(explore):
        e = cache.get(n)
        e = dict(e) if isinstance(e, dict) else {}
        if n in skip:
            if e:
                new[n] = e
            continue
        if n in hit:
            continue
        if n in clean:
            if e.get("slot") != slot:
                e["streak"] = _streak(e) + 1
            e["slot"] = slot
            e.setdefault("since", today)
            e["last"] = today
            new[n] = e
        elif e:
            new[n] = e
    return new


def query_names(roster, skip=()):
    """這班真的要去問 /v1/pros 的名字（名單順序不變，只拿掉負快取說這班不問的）。"""
    return [pl for pl, _ in roster if pl not in skip]


def fetch_pro_seq(pg, pl):
    """舊路徑：逐個名字變體查，第一個有結果的就用。"""
    _t0 = time.time()
    _STAT["seq_n"] += 1
    try:
        for _v in _VARIANTS(pl):
            try:
                j = pg.evaluate(JS_ONE, "/v1/pros/" + urllib.parse.quote(_v, safe=""))
            except Exception:
                j = None
            plist = _OK(j)
            if plist:
                return plist
        return []
    finally:
        _STAT["seq_s"] += time.time() - _t0


def fetch_pros_batch(pg, names):
    """新路徑：同時查一批的第一個變體；回 {名字: plist}。
    限流／伺服器錯誤（429／403／5xx）：批次減半＋睡 5 秒照舊，但**只重查出事的那幾個名字**，200／404 的直接收（#115；
    以前整批丟掉逐一重查）。evaluate 例外／回傳形狀不對 → 整批退回逐一（照舊，不減半）。"""
    urls = ["/v1/pros/" + urllib.parse.quote(_VARIANTS(n)[0], safe="") for n in names]
    _pace()
    _t0 = time.time()
    try:
        res = pg.evaluate(JS_MANY, urls)
    except Exception:
        res = None
    _dt = time.time() - _t0
    _STAT["batch_n"] += 1; _STAT["batch_s"] += _dt; _STAT["batch_max"] = max(_STAT["batch_max"], _dt)
    out = {}
    if not isinstance(res, list) or len(res) != len(names):
        res = None
    if res is None:
        _STAT["limit_sleep"] += 5
        time.sleep(5)
        for n in names:
            out[n] = fetch_pro_seq(pg, n)
        return out
    bad = {n for n, r in zip(names, res) if _BAD((r or {}).get("st"))}
    if bad:
        _BS[0] = max(3, _BS[0] // 2)
        _STAT["limit_n"] += 1; _STAT["kept"] += len(names) - len(bad); _STAT["retry"] += len(bad); _STAT["limit_sleep"] += 5
        print("  ⚠ 這一批 %d 個裡 %d 個限流／伺服器錯誤（%s）→ 其餘 %d 個直接收、睡 5 秒只重查那 %d 個；之後批次縮成 %d"
              % (len(names), len(bad), sorted({(r or {}).get("st") for r in res}), len(names) - len(bad), len(bad), _BS[0]), flush=True)
        time.sleep(5)
    missed, st_by = [], {}
    for n, r in zip(names, res):
        if n in bad:
            out[n] = fetch_pro_seq(pg, n)
            continue
        plist = _OK((r or {}).get("j"))
        if plist:
            out[n] = plist
        else:
            missed.append(n); st_by[n] = (r or {}).get("st")
    if missed:
        out.update(fetch_pros_rest(pg, missed, st_by))     # #73：第一個變體查無 → 其餘變體一次問完（以前逐名逐變體）
    return out


def fetch_pros_rest(pg, names, st_by=None):
    """#73 退路批次化：第一變體查無的名字，其餘變體（_VARIANTS 順序）一次 Promise.all 問完；同一名字取**第一個**有結果的變體，
    跟 fetch_pro_seq 的語意相同。第一變體的狀態不是 200／404（0＝fetch 例外之類）的，把第一變體也再問一次。
    URL 依目前批次大小切塊；一塊裡有限流／伺服器錯誤 → 減半＋睡 5，**只有出事的那幾個名字**退回 fetch_pro_seq、其餘照收（#115）；
    evaluate 例外 → 那一塊還沒定案的名字全退回，但不減半。"""
    out = {}
    pairs = []
    _want, _got = {}, {}     # #4148：每個名字該問幾個變體／實際拿到的狀態（全是 200／404 才算乾淨查無）
    for n in names:
        vs = _VARIANTS(n)
        st = (st_by or {}).get(n)
        _mine = [(n, v) for v in (vs[1:] if st in (200, 404) else vs)]
        _want[n] = len(_mine)
        pairs += _mine
    k = 0
    while k < len(pairs):
        chunk = pairs[k:k + max(1, _BS[0])]
        k += len(chunk)
        _pace()
        _t0 = time.time()
        try:
            res = pg.evaluate(JS_MANY, ["/v1/pros/" + urllib.parse.quote(v, safe="") for _, v in chunk])
        except Exception:
            res = None
        _STAT["rest_n"] += 1; _STAT["rest_s"] += time.time() - _t0
        if not isinstance(res, list) or len(res) != len(chunk):
            res = None
        if res is None:
            _STAT["limit_sleep"] += 5
            time.sleep(5)
            for n in dict.fromkeys(n for n, _ in chunk):
                if n not in out:
                    out[n] = fetch_pro_seq(pg, n)
            continue
        for (n, _), r in zip(chunk, res):
            _got.setdefault(n, []).append((r or {}).get("st"))
        badn = {n for (n, _), r in zip(chunk, res) if _BAD((r or {}).get("st"))}
        if badn:
            _BS[0] = max(3, _BS[0] // 2)
            _alln = list(dict.fromkeys(n for n, _ in chunk))
            _STAT["limit_n"] += 1; _STAT["kept"] += len(_alln) - len(badn); _STAT["retry"] += len(badn); _STAT["limit_sleep"] += 5
            print("  ⚠ 退路這一塊 %d 名裡 %d 名限流／伺服器錯誤（%s）→ 其餘直接收、睡 5 秒只重查那 %d 名；之後批次縮成 %d"
                  % (len(_alln), len(badn), sorted({(r or {}).get("st") for r in res}), len(badn), _BS[0]), flush=True)
            time.sleep(5)
        for (n, _), r in zip(chunk, res):
            if n in out:
                continue
            if n in badn:
                out[n] = fetch_pro_seq(pg, n)
                continue
            plist = _OK((r or {}).get("j"))
            if plist:
                out[n] = plist
    for n in names:
        # #4148：沒走逐一退路（走了 out 裡就有）、該問的變體全問到、狀態全是 200／404 ⇒ 乾淨查無
        if n not in out and len(_got.get(n, [])) == _want.get(n, -1) and all(s in (200, 404) for s in _got.get(n, [])):
            _CLEAN_MISS.add(n)
        out.setdefault(n, [])
    return out


# 2026-09-08 #66：歸屬複查以前另開第二個瀏覽器（launch＋goto＋_warm 睡 4s）再 26 隻逐一問、每隻睡 0.25s ≈ 20 秒；
#   現在沿用第一個 page、一次 Promise.all 問完（實測 24 隻 0.3s）。限流／錯誤／例外的那幾隻才睡 5 秒逐一重問。
OWNER_BATCH = 24
OWNER_RETRY_BUDGET = 120   # #220：逐一重問的總秒數上限
# 2026-11-04 #2565（實驗）：/v1/pros 問完後先停一下再問歸屬。60 班留底裡，第一個 429 有 6 次全落在歸屬複查
#   （/v1/pros 那約 20 秒 0 次，歸屬複查不到 1 秒），之後整個 dpm 被擋約 10~13 分鐘，⑤d 要等到 600 秒。
#   原因還沒證實：可能是累積請求量，也可能是 /v1/players 這波併發。看 autopilot/_m2565_hist2.py 的「沒問到」欄：
#   接下來 6 班都是 0 才留（10-30 22:00 起 10 班有 6 班中）；再中 2 班就拿掉，它每班固定多花這 60 秒。
OWNER_COOLDOWN = 60
JS_OWNERS ="""async(us)=>Promise.all(us.map(async u=>{ try{ const r=await fetch(u,%s);
  const j = r.ok ? await r.json() : null;
  return {st:r.status, dn:(j && typeof j==='object' && j.displayName) ? j.displayName : null}; }catch(e){ return {st:0, dn:null}; } }))""" % _FT


def _owner_cooldown():
    """問歸屬之前先停 OWNER_COOLDOWN 秒，並印牆鐘時間，方便跟之後的 429 對時間。"""
    print(f"  歸屬複查：先停 {OWNER_COOLDOWN} 秒再問 [{time.strftime('%H:%M:%S')}]", flush=True)
    time.sleep(OWNER_COOLDOWN)


def _owners_of(pg, puuids):
    """/v1/players/{puuid} → displayName（dpm 掛牌的職業選手名；404／沒掛牌 → None）。回 {puuid: name|None}。"""
    puuids = list(dict.fromkeys(pu for pu in puuids if pu))
    out = {}
    for _k in range(0, len(puuids), OWNER_BATCH):
        chunk = puuids[_k:_k + OWNER_BATCH]
        _pace()
        try:
            res = pg.evaluate(JS_OWNERS, ["/v1/players/" + pu for pu in chunk])
        except Exception:
            res = None
        if not isinstance(res, list) or len(res) != len(chunk):
            continue                                  # 整批留給下面逐一
        for pu, r in zip(chunk, res):
            st = (r or {}).get("st", 0) or 0
            if st in (429, 403) or st >= 500 or st == 0:
                continue                              # 這隻留給下面逐一
            out[pu] = (r or {}).get("dn") or None
    retry = [pu for pu in puuids if pu not in out]
    if retry:
        print(f"  歸屬複查：{len(retry)} 隻批次沒問到（限流／錯誤）→ 睡 5 秒逐一重查 [{time.strftime('%H:%M:%S')}]", flush=True)
        time.sleep(5)
        _t0 = time.time()
        for _i, pu in enumerate(retry):
            if time.time() - _t0 > OWNER_RETRY_BUDGET:   # #220：沒問到的當「沒掛牌」＝留著（跟例外同一個處置）
                print(f"  歸屬複查：逐一重問超過 {OWNER_RETRY_BUDGET} 秒，其餘 {len(retry) - _i} 隻這班不問（帳號留著）", flush=True)
                break
            try:
                j = pg.evaluate(JS_ONE, "/v1/players/" + pu)
            except Exception:
                j = None
            out[pu] = ((j or {}).get("displayName") if isinstance(j, dict) else None) or None
            time.sleep(0.25)
    return out


def main():
    apply = "--apply" in sys.argv
    acc = json.load(open(ACCOUNTS, encoding="utf-8"))
    ABBR = load_abbr()
    _fulls = set()
    try:      # 主資料出現過的隊全名（反推截斷碼用；避免青訓隊造成前 5 字歧義）
        _d0 = open(os.path.join(ROOT, "data", "data_2026.js"), encoding="utf-8", errors="replace").read()
        _J = json.loads(re.sub(r";\s*$", "", re.search(r"window\.LOL_DATA\s*=\s*(\{.*)", _d0, re.S).group(1)))
        _raw = _J["tabs"]["RAW_DATA"]; _h = _raw[0]
        _bt, _rt = _h.index("blue_teamname"), _h.index("red_teamname")
        for _r in _raw[1:]:
            for _i in (_bt, _rt):
                if _r[_i]:
                    _fulls.add(str(_r[_i]).strip())
    except Exception as _e:
        print(f"（隊全名清單載入失敗：{_e}）", flush=True)
    acc = fix_legacy_team_codes(acc, ABBR, _fulls)   # 先把舊的假隊碼(TOPES/THUND…)改回真縮寫，否則同一選手會被拆成兩隊
    # 舊隊碼收斂（2026-08-07）：同一隊在清單裡有兩個碼(DNF/DNS、KRX/DRX)時，下面的 (選手,隊)
    # 分組會把同一人拆成兩組互相看不到 → 帳號各存一份、逐場各抓一份、積分排行榜出現重複列
    # （實測 DRX Aiming 6 列但其實只有 3 個帳號）。只在目標是 load_abbr() 的真縮寫時才換，
    # 對照表寫錯也只會是 no-op。
    _valid_ab = {norm_ab(v) for v in ABBR.values() if v}
    _ren = {}
    for a in acc:
        t0 = str(a.get("team") or "")
        t1 = canon_team(t0)
        if t1 != t0 and t1.upper() in _valid_ab:
            a["team"] = t1
            _ren[t0] = t1
    if _ren:
        print("  舊隊碼收斂：" + "、".join(f"{k}→{v}" for k, v in sorted(_ren.items())), flush=True)
    # ── 轉隊跟著比賽資料走（2026-08-17 全面檢視發現 5 位：Ceos SR→PNG、Kaze/Rabelo RED→LOUD、Kaiwing VKS→GZ、Aria DFM→SHG）──
    #    帳號檔只記「第一次抓到時的隊」，選手季中換隊後名單分組還是 (選手,舊隊)，dpm 也就一直用舊隊碼寫回；
    #    積分頁的隊伍欄／賽區篩選都拿帳號檔的隊碼 → 顯示在舊隊底下＝抓錯隊。
    #    規則：該選手在比賽資料裡「最後出賽的隊」≠帳號檔的隊 → 整批改到新隊；只在**同名選手全站唯一**時做
    #    （同名不同人如 TL Morgan／BRION Morgan 各自有自己的隊，不動）。逐場檔的鍵在寫檔後一併改（見 _rekey_files）。
    _mr0 = match_roster(ABBR)
    _mr_ci = {}
    for _pl, _ab in _mr0.items():
        _mr_ci.setdefault(norm(_pl), set()).add(_ab)
    _acc_teams = {}
    for a in acc:
        _acc_teams.setdefault(norm(a.get("player")), set()).add(str(a.get("team") or ""))
    REKEY = {}   # "舊隊|選手" → "新隊|選手"（逐場檔改鍵用）
    for a in acc:
        n0 = norm(a.get("player")); t0 = str(a.get("team") or "")
        cur = _mr_ci.get(n0)
        if not cur or len(cur) != 1 or len(_acc_teams.get(n0, ())) != 1:
            continue                                   # 今年沒出場／同名多隊／帳號檔同名多隊 → 不猜
        t1 = next(iter(cur))
        if not t1 or canon_team(t1) == canon_team(t0):
            continue
        a["team"] = t1
        REKEY[t0 + "|" + a.get("player")] = t1 + "|" + a.get("player")
    if REKEY:
        print("  轉隊改隊碼：" + "、".join(f"{k}→{v.split('|')[0]}" for k, v in sorted(REKEY.items())), flush=True)
    # 名單＝現有 (player, team)（比賽數據出現過的）；記住既有帳號供 union / 保留
    roster = []
    seen_pt = set()
    exist_by_pt = {}
    for a in acc:
        pl, tm = a.get("player"), a.get("team")
        if not pl or not tm:
            continue
        exist_by_pt.setdefault((pl, tm), []).append(a)
        if (pl, tm) not in seen_pt:
            seen_pt.add((pl, tm)); roster.append((pl, tm))
    print(f"名單：{len(roster)} 位選手（{len(acc)} 個現有帳號）", flush=True)

    KEEP_WL = {"theshy"}  # 特例白名單：復出中/沒出場也保留（使用者判例，與 index.html 積分顯示 _WL 一致）
    # 【2026-07-29 收回】曾用 OBGG 現役名冊(csv_cache/obgg_roster.json)豁免「今年沒出賽」的替補，
    # 但 OBGG 的隊伍名單會留著已離開職業的人（TW BeanJ／Glory 今年 0 場仍掛在隊上），
    # 導致他們被抓進積分資料、出現在每日戰況。使用者定案：**今年沒打職業就不該列**。
    # 替補一旦上場，隔天排程的「探索新增」就會自動補帳號，不需要預先保留。
    mp = match_players()
    # S17（2027）名單（轉會陣容表「確定＋留隊」，使用者 2026-11-23）：今年沒在比賽出場、但已確定是 S17 一級聯賽先發／留隊的人
    #   （Deft 回 NS、新人上調…）也要保留帳號，積分頁 S17 模式才查得到。讀不到 transfers.js ⇒ 空集合＝舊行為。
    try:
        import s17_roster
        S17R = s17_roster.roster()
    except Exception as _e:
        print(f"（S17 名單讀不到，不補：{_e}）", flush=True); S17R = []
    S17N = {norm(r["player"]) for r in S17R}
    if mp:
        def _played(pl):
            n = norm(pl)
            if n in mp or n in KEEP_WL or n in S17N:
                return True
            return norm(re.sub(r"\s*\(.*\)\s*$", "", pl)) in mp   # 去「(VN)」等後綴再比對，免誤丟
        before = len(roster)
        dropped = [pt for pt in roster if not _played(pt[0])]
        roster = [pt for pt in roster if _played(pt[0])]
        print(f"比賽數據出場過濾：{before} → {len(roster)} 位（丟棄 {len(dropped)} 位沒出場："
              f"{[t + '|' + p for p, t in dropped][:20]}{'…' if len(dropped) > 20 else ''}）", flush=True)
    else:
        print("⚠ 比賽數據出場名單空 → 不過濾（保險）", flush=True)

    # ── 探索抓取（根因修正）：以前名單只含既有帳號→沒帳號的隊(Fluxo/LOUD/多數 LCS/LEC/LTA)永遠漏抓。
    #    這裡把「比賽出場但目前完全沒帳號」的選手補進名單，DPM 逐一查 /v1/pros 補帳號 ──
    # ABBR 已於開頭載入
    mr = match_roster(ABBR)  # {選手名: 我方隊縮寫}
    covered = {norm(a.get("player")) for a in acc}
    roster = [pt for pt in roster if norm(pt[0]) not in BLOCK_PLAYERS]   # 封鎖名單(已離隊/退出一級)不抓
    new_players = []
    for pl, ab in mr.items():
        n = norm(pl)
        if n in covered or n in BLOCK_PLAYERS:
            continue
        pt = (pl, ab)
        if pt in seen_pt:
            continue
        seen_pt.add(pt); roster.append(pt); new_players.append(pt)
    # S17 名單裡完全沒帳號的人：用 S17 的隊（隊全名 → 本清單縮寫）補進名單，DPM 一樣逐一查 /v1/pros
    s17_new = []
    for r in S17R:
        n = norm(r["player"])
        if n in covered or n in BLOCK_PLAYERS or any(norm(pt[0]) == n for pt in new_players):
            continue
        ab = norm_ab(ABBR.get(str(r["team"]).lower(), ""), warn=True) or re.sub(r"[^A-Za-z0-9]", "", r["team"])[:5].upper()
        pt = (r["player"], canon_team(ab))
        if pt in seen_pt:
            continue
        seen_pt.add(pt); roster.append(pt); new_players.append(pt); s17_new.append(pt)
    if s17_new:
        print(f"S17 名單補查 {len(s17_new)} 位：{[t + '|' + p for p, t in s17_new]}", flush=True)
    print(f"探索新增 {len(new_players)} 位無帳號的出場選手：{[t + '|' + p for p, t in new_players][:30]}{'…' if len(new_players) > 30 else ''}", flush=True)

    # #4148 查無負快取＋輪替：探索名單裡連續查無的名字，這班只輪到一部分重問（說明在 MISS_CACHE 那段）
    _mc_on = "--no-miss-cache" not in sys.argv
    _explore = [pl for pl, _ in new_players]
    _slot = miss_slot()
    _miss_cache = load_miss_cache() if _mc_on else {}
    _skip, _due = miss_plan(_miss_cache, _explore, _slot, exempt={pl for pl, _ in s17_new})
    if _skip or _due:
        print(f"查無負快取：探索名單 {len(_explore)} 位裡 {len(_skip) + len(_due)} 位已連續 ≥{MISS_STREAK} 班乾淨查無 ⇒ "
              f"這班輪到 {len(_due)} 位重問、跳過 {len(_skip)} 位（每位約 {MISS_ROT // 2} 天重問一次；--no-miss-cache 全問）", flush=True)

    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        print("（未安裝 playwright，略過）"); return

    dpm_by_pt = {}      # (player, team) -> [dpm 帳號 entries]
    dpm_primary = set()  # dpm 為主的隊碼（本清單碼）
    # 2026-09-08 #66：瀏覽器不在這個區塊結束時關——後面的歸屬複查沿用同一個 page（以前另開第二個、再睡 4 秒過 Cloudflare）。
    p = sync_playwright().start()
    b = None
    _done = [False]

    def _shutdown():
        if _done[0]:
            return
        _done[0] = True
        for _f in ((b.close if b is not None else None), p.stop):
            try:
                if _f: _f()
            except Exception:
                pass
    try:
        b = _launch(p); pg = b.new_page(user_agent=UA)
        _goto_dpm(pg)
        if not _warm(pg):
            print("✗ 過不了 Cloudflare，中止（不動檔）"); _shutdown(); return

        for lg in DPM_LEAGUES:
            try:
                tt = pg.evaluate(JS_ONE,
                                 f"/v1/esport/soloq/top-teams?league={lg}")
            except Exception:
                tt = None
            for t in (tt or []):
                dpm_primary.add(canon_team(t.get("team")))
        print(f"dpm 為主隊伍（{len(dpm_primary)}）：{sorted(dpm_primary)}", flush=True)

        # --ab N：前 N 位新舊兩條路各查一次，逐位比對（驗收用，不寫檔）
        if "--ab" in sys.argv:
            _n = 30
            for _i, _a9 in enumerate(sys.argv):
                if _a9 == "--ab" and _i + 1 < len(sys.argv):
                    try: _n = int(sys.argv[_i + 1])
                    except ValueError: pass
            _names = [pl for pl, _ in roster][:_n]
            _t0 = time.time(); _new = {}
            for _chunk in _iter_batches(_names):
                _new.update(fetch_pros_batch(pg, _chunk))
            _tb = time.time() - _t0
            _t0 = time.time(); _old = {n: fetch_pro_seq(pg, n) for n in _names}; _ts = time.time() - _t0
            _same = sum(1 for n in _names if json.dumps(_new.get(n), sort_keys=True) == json.dumps(_old.get(n), sort_keys=True))
            for n in _names:
                if json.dumps(_new.get(n), sort_keys=True) != json.dumps(_old.get(n), sort_keys=True):
                    print(f"   ✗ {n}: 批次 {len(_new.get(n) or [])} 筆 vs 逐一 {len(_old.get(n) or [])} 筆")
            print(f"🔎 --ab：{_same}/{len(_names)} 位內容相同；批次 {_tb:.0f}s vs 逐一 {_ts:.0f}s")
            _shutdown(); return

        n_hit = n_miss = 0
        # 先整批查完（dpm /v1/pros 區分大小寫：比賽數據常是小寫(ceo/xyno)但 dpm 顯示名是 Ceo/Xyno
        # → 第一個變體查無時 fetch_pros_batch 會退回逐變體路徑）
        _names_all = query_names(roster, _skip)     # #4148：負快取說這班不問的名字不送（結果等同查無）
        _plist_by = {}
        _stat_reset(); _CLEAN_MISS.clear(); _tq0 = time.time()
        for _chunk in _iter_batches(_names_all):
            _plist_by.update(fetch_pros_batch(pg, _chunk))
        print("  " + _stat_line(time.time() - _tq0), flush=True)     # #115：逐批分項（限流那一批只重查出事的名字）
        for i, (pl, tm) in enumerate(roster, 1):
            plist = _plist_by.get(pl, [])
            teams_seen = {canon_team(a.get("team")) for a in plist}
            if tm in teams_seen:
                use_as = [a for a in plist if canon_team(a.get("team")) == tm]   # 精確隊碼相符優先
            elif len(teams_seen) == 1:
                use_as = plist                                                   # 同名只有一位職業選手→直接採用(縮寫跟 DPM 對不上也抓得到)
            else:
                use_as = []                                                      # 同名跨多隊且無一相符→無法安全消歧，跳過(避免抓錯人)
            # dpmSeen＝dpm 選手檔（/v1/pros）今天確認過「這個 riotId 現在就是他的名字」。
            # 用途見 fetch_soloq_update.py / fetch_soloq.py 的改名回寫：那兩支拿到的名字來源
            # 是「某一場比賽的參賽者名」或「用舊 puuid 反查」，都可能是過期快照，不可以蓋掉
            # 今天才由選手檔確認過的名字（Zeus 改名後被蓋回舊名就是這樣來的）。
            ents = [{"player": pl, "team": tm,
                     "platform": PLAT.get(a.get("platform"), str(a.get("platform") or "").lower()),
                     "riotId": f"{a.get('gameName')}#{a.get('tagLine')}", "dpmPuuid": a.get("puuid"),
                     "dpmRank": dpm_rank(a), "dpmSeen": TODAY} for a in use_as]
            # 去重（同 riotId）
            uniq = {}
            for e in ents:
                uniq.setdefault(norm(e["riotId"]), e)
            dpm_by_pt[(pl, tm)] = list(uniq.values())
            if uniq:
                n_hit += 1
            else:
                n_miss += 1
            if i % 25 == 0:
                print(f"  ...{i}/{len(roster)}（命中 {n_hit}）", flush=True)
    except BaseException:
        _shutdown(); raise
    _mc_note = f"（其中 {len(_skip)} 位是查無負快取跳過、這班沒問）" if _skip else ""
    print(f"dpm /v1/pros：命中 {n_hit} 位、查無 {n_miss} 位{_mc_note}", flush=True)
    if _mc_on:
        try:
            _mc_new = miss_update(_miss_cache, _explore, set(_CLEAN_MISS), {n for n in _explore if _plist_by.get(n)},
                                  _skip, _slot, TODAY)
            if apply:
                save_miss_cache(_mc_new)
            print(f"  查無負快取{'已更新' if apply else '（乾跑不寫）'}：記 {len(_mc_new)} 位、達門檻 "
                  f"{sum(1 for _e9 in _mc_new.values() if _streak(_e9) >= MISS_STREAK)} 位；這班探索名單乾淨查無 "
                  f"{len(_CLEAN_MISS & set(_explore))} 位", flush=True)
        except Exception as _e:
            print(f"（查無負快取寫入失敗，不影響帳號檔：{_e}）", flush=True)

    # 重建：dpm 為主隊→整換 dpm；其餘→union（保留現有再補 dpm）
    new_acc = []
    replaced = added = kept = 0
    relisted = 0                    # #67：union 分支裡「名單已記是別人的」直接剔除的既有帳號數
    DIS_IDX = load_disowned_idx()   # #67：csv_cache/soloq_disowned.json（歸屬複查／跨選手剔除留下的證據）
    diff_lines = []
    ORPHANS = []   # union 分支裡「dpm 有這位選手的檔、卻不含這隻帳號」的既有帳號 → 用 /v1/players/{puuid} 查 dpm 認為它是誰的
    for (pl, tm) in roster:
        existing = exist_by_pt.get((pl, tm), [])   # 探索新增的選手沒有既有帳號→空清單(union 分支會把 dpm 帳號整批補上)
        dpm_ents = dpm_by_pt.get((pl, tm), [])
        old_rids = {norm(e["riotId"]) for e in existing}
        if tm in dpm_primary and dpm_ents:
            use = dpm_ents + _keep_pinned(existing, dpm_ents, tm, pl, DIS_IDX, diff_lines, ORPHANS)
            # dpm 偶爾回 platform=null（2026-08-18 LOS Feisty「LOS Feisty#LOS」）：空 platform 會讓 fetch_soloq.py
            # 組出 https://.api.riotgames.com → idna 錯誤重試白跑；dpm 為主隊伍每天整批覆寫，所以要在這裡沿用既有值
            _oldp = {}
            for _e in existing:
                if _e.get("platform"):
                    _oldp[norm(_e["riotId"])] = _e["platform"]
                    if _e.get("dpmPuuid"): _oldp[_e["dpmPuuid"]] = _e["platform"]
            for _e in use:
                if not _e.get("platform"):
                    _e["platform"] = _oldp.get(_e.get("dpmPuuid") or "") or _oldp.get(norm(_e["riotId"])) or ""
                    if not _e["platform"]:
                        diff_lines.append(f"  [缺區] {tm}|{pl}: {_e['riotId']} dpm 沒給 platform（fetch_soloq.py 會用 Riot 區域端點補）")
            new_rids = {norm(e["riotId"]) for e in use}
            if old_rids != new_rids:
                replaced += 1
                diff_lines.append(f"  [換] {tm}|{pl}: {sorted(old_rids)} → {[e['riotId'] for e in use]}")
        else:
            dbr = {norm(e["riotId"]): e for e in dpm_ents}
            dbp = {e["dpmPuuid"]: e for e in dpm_ents if e.get("dpmPuuid")}
            use = []
            for e in existing:                     # union：保留舊帳號，但同帳號若 dpm 也有→補上新的 dpmRank/dpmPuuid(舊帳號常缺)
                e = _union_one(e, dbr, dbp, tm, pl, dpm_ents, DIS_IDX, diff_lines, ORPHANS)   # 改名／錯配／ORPHANS／#67 名單剔除
                if e is None:
                    relisted += 1
                    continue
                use.append(e)
            seen = {norm(e["riotId"]) for e in use}
            seen_pu = {e.get("dpmPuuid") for e in use if e.get("dpmPuuid")}
            addl = [e for e in dpm_ents if norm(e["riotId"]) not in seen and e.get("dpmPuuid") not in seen_pu]
            if addl:
                use += addl; added += 1
                diff_lines.append(f"  [補] {tm}|{pl}: +{[e['riotId'] for e in addl]}（保留 {len(existing)} 舊）")
            else:
                kept += 1
        # 同一個 dpmPuuid 只留一筆（2026-08-07 修）：改名後 dpm 回的是**新** riotId，
        # 但既有清單裡還留著舊的，而上面只比對 riotId → 兩筆並存。後果：
        #   ・fetch_soloq.py 會拿舊 ID 去查牌位，查到的是「接手舊名的別人」→ found:false 的雜訊
        #     （HLE Zeus 就是這樣：zeus#glgl 與 Athene#lll 同一個 dpmPuuid，牌位掛在舊的那筆上）
        #   ・fetch_soloq_update.py 會用同一個 puuid 白抓兩次（合併時靠時間戳去重才沒重複計算）
        # 保留規則：優先留「dpm 這次回報的 riotId」＝當前名字。
        if use:
            dpm_rids = {norm(e["riotId"]) for e in dpm_ents}
            byp, nopu, dropped = {}, [], []
            for e in use:
                pu = e.get("dpmPuuid")
                if not pu:
                    nopu.append(e); continue
                if pu not in byp:
                    byp[pu] = e; continue
                a0, b0 = byp[pu], e
                keep = b0 if (norm(b0["riotId"]) in dpm_rids and norm(a0["riotId"]) not in dpm_rids) else a0
                byp[pu] = keep; dropped.append(b0 if keep is a0 else a0)
            if dropped:
                diff_lines.append(f"  [併] {tm}|{pl}: 同 puuid 去重 −{[e['riotId'] for e in dropped]}"
                                  f"（留 {[byp[e['dpmPuuid']]['riotId'] for e in dropped]}）")
            use = list(byp.values()) + nopu
        new_acc.extend(use)

    # ── 帳號歸屬複查（2026-08-17）：dpm 有這位選手的檔、卻不含這隻帳號 → 問 dpm 這個 puuid 是誰的
    #    （/v1/players/{puuid} 回 displayName＝dpm 掛牌的職業選手名）。displayName 是**別的職業選手** → 就是張冠李戴
    #    （OBGG／舊搜尋配錯），直接剔除；displayName 空（一般玩家帳號）或就是本人 → 留著。
    if ORPHANS:
        owner_of = {}
        _owner_cooldown()
        try:
            owner_of = _owners_of(pg,[e.get("dpmPuuid") for e in ORPHANS])   # #66：同一個瀏覽器、一次 Promise.all
        except Exception as _e:
            print(f"（歸屬複查略過：{_e}）", flush=True)
        bad_owner = []
        for e in ORPHANS:
            o = owner_of.get(e.get("dpmPuuid"))
            if o and norm(o) != norm(e.get("player")) and norm(re.sub(r"\s*\(.*\)\s*$", "", e.get("player") or "")) != norm(o):
                bad_owner.append((e, o))
        if bad_owner:
            _ids = {id(e) for e, _ in bad_owner}
            new_acc = [e for e in new_acc if id(e) not in _ids]
            for e, o in bad_owner:
                diff_lines.append(f"  [歸屬] {e['team']}|{e['player']}: {e['riotId']} dpm 掛牌是「{o}」的帳號 → 剔除")
            # 把「這隻帳號其實是誰的」寫成持久證據：帳號從這裡剔除之後，用它抓回來的幾百場
            # 還留在逐場檔裡，而帳號檔已經查不到這個 riotId ⇒ clean_soloq_matches 的判定一命不中。
            # 名單留給它當判定三用（2026-09-07 #36：NIP|Care 356 場全是 Beichuan 的就是這樣卡住的）。
            # 只有 --apply（真的動帳號檔）才記名單：乾跑不可以留下會讓 clean 去刪比賽的副作用
            if apply:
                try:
                    import soloq_disowned
                    _nd = soloq_disowned.add([(e["riotId"], f"{e['team']}|{e['player']}", o, "dpm 掛牌")
                                              for e, o in bad_owner])
                    if _nd:
                        print(f"  歸屬剔除已記入 soloq_disowned.json（新增 {_nd} 筆，供逐場對帳判定三）", flush=True)
                except Exception as _e:
                    print(f"（歸屬剔除紀錄寫入失敗，不影響帳號檔：{_e}）", flush=True)
            else:
                print(f"  （乾跑：{len(bad_owner)} 筆歸屬剔除不寫進 soloq_disowned.json）", flush=True)
        print(f"  歸屬複查：{len(ORPHANS)} 隻帳號 dpm 選手檔沒列 → 查到掛牌 {sum(1 for v in owner_of.values() if v)} 隻、其中別人的 {len(bad_owner)} 隻已剔除", flush=True)
    _shutdown()   # #66：網路的事到此結束，後面全是純計算與寫檔

    # ── 跨選手清理（2026-08-07 使用者定案）。上面的去重只在同一個 (選手,隊) 內做，
    #    抓錯人造成的「同一個帳號掛在兩位不同選手名下」它看不到。
    #    ① 同 riotId 跨選手 ＝ 其中一位抓錯人。判準＝dpm 這次把它回報在誰名下，只留那位。
    #       實例：May#KR43 同時掛 GZ|Betty 與 OMG|Starry，dpm 只回報給 Betty →
    #       Starry 積分頁顯示的其實是 Betty 的對局（兩人逐場檔都是 381 場）。
    #       Starry 自己的帳號是 May#0411，是靠名字相近被誤配的。
    #    ② 不同 riotId 卻共用同一個 dpmPuuid ＝ 不同帳號不可能是同一個 dpm 身分，
    #       必有一邊是 resolve_obgg_dpmpuuid.py 的 best-effort 搜尋配錯。判不出是哪邊時
    #       **兩邊都清掉** 讓它下一輪重解——留著錯的會讓兩人的逐場互相混入。
    #       實例：KRX|Willer 김정현#Kjh1 與 KT|Bdd 파피몬#1111 共用一個 puuid，兩個名字 dpm 都已不回報。
    cross_lines = []
    _disown = []          # (rid, 被剔除的 key, dpm 說的真主, 理由) → soloq_disowned.json

    def _dpm_has(e):
        return norm(e["riotId"]) in {norm(x["riotId"]) for x in dpm_by_pt.get((e["player"], e["team"]), [])}

    def _pkey(e):
        return e["team"] + "|" + e["player"]

    by_rid = {}
    for e in new_acc:
        by_rid.setdefault(norm(e["riotId"]), []).append(e)
    drop = []
    for _rid, es in by_rid.items():
        if len({e["player"] for e in es}) < 2:
            continue
        ok = [e for e in es if _dpm_has(e)]
        if len(ok) != 1:
            cross_lines.append(f"  [跨] ⚠ 同 riotId {es[0]['riotId']} 跨選手 {[_pkey(x) for x in es]}"
                               f"：dpm 確認 {len(ok)} 筆 → 判不出歸屬，保留不動")
            continue
        rest = [e for e in es if e is not ok[0]]
        # 安全閥：刪到某人一個帳號都不剩就不刪（寧可留著重複也不要讓他整個消失）
        left = {_pkey(e): 0 for e in rest}
        for e in new_acc:
            if _pkey(e) in left and not any(e is r for r in rest):
                left[_pkey(e)] += 1
        if any(v == 0 for v in left.values()):
            cross_lines.append(f"  [跨] ⚠ 同 riotId {es[0]['riotId']} 跨選手 {[_pkey(x) for x in es]}"
                               f"：刪掉會讓 {[k for k, v in left.items() if v == 0]} 沒有任何帳號 → 保留不動")
            continue
        drop += rest
        cross_lines.append(f"  [跨] 同 riotId {es[0]['riotId']} 跨選手 → 留 {_pkey(ok[0])}（dpm 現行歸屬）、"
                           f"刪 {[_pkey(x) for x in rest]}")
        _disown += [(x["riotId"], _pkey(x), _pkey(ok[0]), "跨選手：dpm 現行歸屬") for x in rest]
    if drop:
        new_acc = [e for e in new_acc if not any(e is d for d in drop)]
    if _disown and apply:   # 同上：帳號被拿走了，逐場檔還在，留證據給 clean_soloq_matches 的判定三
        try:
            import soloq_disowned
            _nd = soloq_disowned.add(_disown)
            if _nd:
                print(f"  跨選手剔除已記入 soloq_disowned.json（新增 {_nd} 筆，供逐場對帳判定三）", flush=True)
        except Exception as _e:
            print(f"（跨選手剔除紀錄寫入失敗，不影響帳號檔：{_e}）", flush=True)
    elif _disown:
        print(f"  （乾跑：{len(_disown)} 筆跨選手剔除不寫進 soloq_disowned.json）", flush=True)

    by_pu = {}
    for e in new_acc:
        if e.get("dpmPuuid"):
            by_pu.setdefault(e["dpmPuuid"], []).append(e)
    for pu, es in by_pu.items():
        if len({e["player"] for e in es}) < 2 or len({norm(e["riotId"]) for e in es}) < 2:
            continue
        ok = [e for e in es if _dpm_has(e)]
        victims = [e for e in es if not any(e is o for o in ok)] if len(ok) == 1 else es
        for e in victims:
            e.pop("dpmPuuid", None)
        cross_lines.append(f"  [跨] 不同 riotId 共用 dpmPuuid {pu[:16]}…："
                           f"{[_pkey(x) + ' ' + x['riotId'] for x in es]} → 清掉 {len(victims)} 筆的 dpmPuuid 待重解")

    out = PREVIEW if not apply else ACCOUNTS
    if apply:
        json.dump(acc, open(ACCOUNTS + ".bak", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump(new_acc, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if apply and REKEY:
        _rekey_files(REKEY)
    print(f"\n=== 變更摘要 ===", flush=True)
    print(f"  換帳號（dpm 主）: {replaced} 位｜補帳號（union）: {added} 位｜不變: {kept} 位", flush=True)
    print(f"  帳號總數：{len(acc)} → {len(new_acc)}", flush=True)
    if relisted:
        print(f"  歸屬名單剔除（union 既有帳號、不等 puuid 複查）: {relisted} 隻", flush=True)
    for ln in diff_lines[:80]:
        print(ln, flush=True)
    if len(diff_lines) > 80:
        print(f"  …還有 {len(diff_lines) - 80} 條變更", flush=True)
    for ln in cross_lines:      # 跨選手清理筆數少但每一條都要看到，不隨 diff_lines 被截斷
        print(ln, flush=True)
    print(f"\n{'已覆寫 soloq_accounts.json（備份 .bak）' if apply else '→ 寫到 soloq_accounts.preview.json（現行檔未動）。確認後跑 --apply'}", flush=True)


if __name__ == "__main__":
    main()
