# -*- coding: utf-8 -*-
"""積分逐場增量（Riot 官方 match-v5）。2027-01-02 起取代 fetch_soloq_update（dpm 自 2026-12-26 起明確封鎖，不繞過）。

  python scripts/fetch_soloq_riot.py [--no-rebuild] [--max-min 25] [--only 隊|人,…]

要抓誰：soloq.js 的勝敗場數跟上次抓完時（csv_cache/soloq_riot_state.json）不一樣的帳號 ⇒ 要排在 fetch_soloq_auto 後面。
起點：那個帳號的 pend（dpm 時期欠著的）或檔內最新一場；這支記下的 last。每場兩個請求（對局＋時間線），原始回應轉好就存
csv_cache/soloq_riot_games/（同一場多位選手共用、中斷可續），時間到就收工，沒抓完的帳號不更新狀態、下一班接著抓。
跟 dpm 版的差別：沒有 dpm 評分（sc／scr）與每場 LP（lp）⇒ 存 None，畫面顯示「–」。
額度：沿用 fetch_soloq 的逐主機節流（100 次／120 秒），三個大區各一條執行緒。
"""
import gzip
import json
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
OUTDIR = os.path.join(ROOT, "soloq_matches")
IDXP = os.path.join(ROOT, "soloq_match_index.js")
STATE = os.path.join(ROOT, "csv_cache", "soloq_riot_state.json")
CACHE = os.path.join(ROOT, "csv_cache", "soloq_riot_games")
CACHE_DAYS = 21
TRINKET = {1104, 3330, 3340, 3348, 3349, 3363, 3364, 3513, 6702}
PAIR = {"TOP": "JUNGLE", "JUNGLE": "MIDDLE", "MIDDLE": "JUNGLE", "BOTTOM": "UTILITY", "UTILITY": "BOTTOM"}
SEA = {"vn2", "tw2", "sg2", "ph2", "th2", "oc1"}


def arg(n, d=None):
    return sys.argv[sys.argv.index(n) + 1] if n in sys.argv and sys.argv.index(n) + 1 < len(sys.argv) else d


def convert(M, T):
    """一場 → {puuid: 逐場列}（欄位跟 dpm 版同名同義）。T＝時間線，可為 None。"""
    I = M["info"]
    if I.get("queueId") != 420 or (I.get("gameDuration") or 0) < 600:
        return {}
    ps = I["participants"]
    at = {(p["teamId"], p.get("teamPosition")): p for p in ps}
    ev = {p["participantId"]: {"sk": [], "ib": [], "l2": None} for p in ps}
    fr = None
    if T:
        frames = T["info"]["frames"]
        fr = frames[15]["participantFrames"] if len(frames) > 15 else None
        for f in frames:
            for e in f["events"]:
                x = ev.get(e.get("participantId"))
                if not x:
                    continue
                if e["type"] == "SKILL_LEVEL_UP" and e.get("levelUpType") == "NORMAL":
                    x["sk"].append(e["skillSlot"])
                elif e["type"] == "ITEM_PURCHASED":
                    x["ib"].append([round(e["timestamp"] / 1000), e["itemId"]])
                elif e["type"] == "ITEM_UNDO" and e.get("beforeId") and not e.get("afterId"):   # 按復原＝沒買（dpm 也扣掉）
                    for j in range(len(x["ib"]) - 1, -1, -1):
                        if x["ib"][j][1] == e["beforeId"]:
                            del x["ib"][j]
                            break
                elif e["type"] == "LEVEL_UP" and e.get("level") == 2 and x["l2"] is None:
                    x["l2"] = e["timestamp"]
    out = {}
    for p in ps:
        pos, tm = p.get("teamPosition") or None, p["teamId"]
        foe = 300 - tm
        op = at.get((foe, pos)) if pos else None
        mate, dop = (at.get((t, PAIR.get(pos))) if pos else None for t in (tm, foe))
        x = ev[p["participantId"]]
        y = ev[op["participantId"]] if op else None
        st = {s["description"]: s for s in p["perks"]["styles"]}
        pr = [s["perk"] for s in st["primaryStyle"]["selections"]]
        sb = [s["perk"] for s in st["subStyle"]["selections"]]
        sp = p["perks"]["statPerks"]
        tk = sum(q["kills"] for q in ps if q["teamId"] == tm)
        a, b = (fr.get(str(p["participantId"])), fr.get(str(op["participantId"]))) if fr and op else (None, None)
        out[p["puuid"]] = {
            "t": I["gameCreation"], "d": I["gameDuration"], "c": p["championName"], "o": op["championName"] if op else None,
            "w": bool(p["win"]), "k": p["kills"], "de": p["deaths"], "a": p["assists"],
            "kp": round(100 * (p["kills"] + p["assists"]) / tk) if tk else 0, "sc": None, "scr": None, "pos": pos,
            "su": [p["summoner1Id"], p["summoner2Id"]], "r": pr[0], "rp": pr, "rs": [st["subStyle"]["style"]] + sb,
            "rst": [sp["offense"], sp["flex"], sp["defense"]], "sk": x["sk"],
            "du": mate["championName"] if mate else None, "dul": PAIR.get(pos), "duo": dop["championName"] if dop else None,
            "rid": "%s#%s" % (p.get("riotIdGameName") or "", p.get("riotIdTagline") or ""),
            "it": [i for i in (p["item%d" % n] for n in range(7)) if i and i not in TRINKET],
            "st": sorted(i for s, i in x["ib"] if s <= 60), "ib": x["ib"],
            "cs": p["totalMinionsKilled"] + p["neutralMinionsKilled"],
            "gd15": a["totalGold"] - b["totalGold"] if a and b else None,
            "dpm": round(p["totalDamageDealtToChampions"] / (I["gameDuration"] / 60), 3), "tr": None, "lp": None,
            "xd15": a["xp"] - b["xp"] if a and b else None,
            "fl2": (1 if x["l2"] < y["l2"] else 0) if y and x["l2"] and y["l2"] else None,
        }
    return out


def js_obj(path, prefix="{"):
    t = open(path, encoding="utf-8").read()
    return json.JSONDecoder().raw_decode(t[t.index(prefix):])[0]


def load_file(f):
    t = open(os.path.join(OUTDIR, f), encoding="utf-8").read()[len("window.__sqLoad("):]
    key, e = json.JSONDecoder().raw_decode(t)
    return key, json.JSONDecoder().raw_decode(t[e + 1:].lstrip())[0]


def put(path, txt):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(txt)
    for i in range(5):
        try:
            return os.replace(tmp, path)
        except PermissionError:   # 別支正在讀
            time.sleep(0.5)
    os.replace(tmp, path)


def save_file(f, key, data):
    put(os.path.join(OUTDIR, f), "window.__sqLoad(%s,%s);\n" % (json.dumps(key, ensure_ascii=False), json.dumps(data, ensure_ascii=False)))


def cluster_of(plat, base):
    return "sea" if plat in SEA else base.get(plat)


def start_of(st, pend, newest, now_ms):
    """這個帳號從哪一刻（毫秒）之後抓起：上次記下的 ＞ dpm 時期欠著的 ＞ 檔內最新一場 ＞ 近 30 天（新選手）。"""
    return st.get("since") or pend or newest or now_ms - 30 * 86400000


def merge(data, rows):
    """逐場併進檔案內容；同一場（t）以原本的為準。回新增幾場。"""
    have = {g["t"] for g in data["matches"]}
    add = [g for g in rows if g["t"] not in have]
    data["matches"] = sorted(data["matches"] + add, key=lambda g: g["t"], reverse=True)
    return len(add)


def main():
    kf = os.path.join(HERE, "riot_key.local.json")
    if not os.path.exists(kf):
        print("沒有 Riot 金鑰（積分頁「添加API」），跳過")
        return 0
    os.environ["RIOT_API_KEY"] = json.load(open(kf, encoding="utf-8"))["key"]
    import fetch_soloq as R
    import soloq_src
    from fetch_soloq_update import _accnorm, comp_roles, write_acc_lastgame
    import socket
    guard = socket.socket()   # 同時只准一支：佔住本機埠，程序一結束系統就釋放，不會留殘鎖
    try:
        guard.bind(("127.0.0.1", 48177))
    except OSError:
        print("另一支逐場補抓還在跑，這一班跳過（進度都有存）")
        return 0
    t0, end = time.time(), time.time() + float(arg("--max-min", "25")) * 60
    now_ms = int(t0 * 1000)
    os.makedirs(CACHE, exist_ok=True)
    for f in os.scandir(CACHE):
        if t0 - f.stat().st_mtime > CACHE_DAYS * 86400:
            os.remove(f.path)
    try:
        state = json.load(open(STATE, encoding="utf-8"))
    except FileNotFoundError:
        state = {}
    idx = js_obj(IDXP, '{"')["players"]
    sq = js_obj(os.path.join(ROOT, "soloq.js"), '{"')["players"]
    accs = json.load(open(os.path.join(HERE, "soloq_accounts.json"), encoding="utf-8"))
    bad = {_accnorm(a.get("riotId")) for a in accs if a.get("bad")}
    dpu, byk = {}, {}
    for a in accs:
        k = "%s|%s" % (a.get("team", ""), a.get("player", ""))
        byk.setdefault(k, []).append(a)
        dpu[(k, _accnorm(a.get("riotId")))] = a.get("dpmPuuid")
    tok = {"top": "TOP", "jungle": "JUNGLE", "middle": "MIDDLE", "bottom": "BOTTOM", "utility": "UTILITY"}
    crole = {k: tok.get(v, v) for k, v in comp_roles().items()}
    track = {x["puuid"] for x in sq if x.get("puuid")}
    only = set(filter(None, arg("--only", "").split(",")))
    files, jobs, seen = {}, {}, set()
    for x in sq:
        k, pu = "%s|%s" % (x.get("team", ""), x.get("player", "")), x.get("puuid")
        if not pu or not x.get("found") or (k, pu) in seen or _accnorm(x.get("riotId")) in bad or (only and k not in only):
            continue
        seen.add((k, pu))
        sid, wl = k + "|" + pu, (x.get("wins") or 0) + (x.get("losses") or 0)
        st = state.setdefault(sid, {"since": now_ms - 30 * 86400000})   # 沒見過的帳號（新增／換隊）往回看 30 天
        role = idx[k].get("role") if k in idx else crole.get(x.get("player", "").strip().lower())
        cl = cluster_of(x.get("platform"), R.CLUSTER)
        if st.get("wl") == wl or not cl or not role or not wl:
            continue
        if k not in files:
            files[k] = load_file(idx[k]["f"])[1] if k in idx else {"role": role, "src": {"v": 1, "at": "", "full": False, "acc": [], "obs": {}}, "matches": []}
        ms = files[k]["matches"]
        d = dpu.get((k, _accnorm(x.get("riotId"))))
        st["since"] = start_of(st, (files[k].get("pend") or {}).get(d), ms[0]["t"] if ms else 0, now_ms)
        jobs.setdefault(cl, []).append((k, x, sid, wl, role, d))
    files.clear()   # 只是為了看起點；寫檔時重讀
    lk, tot, lastg = threading.Lock(), {"new": 0, "acc": 0, "left": 0, "err": 0}, {}

    def save_state():
        put(STATE, json.dumps(state, ensure_ascii=False))

    save_state()
    print("要抓 %d 個帳號：%s" % (sum(map(len, jobs.values())), "、".join("%s %d" % (c, len(v)) for c, v in jobs.items())), flush=True)

    def game(cl, mid):
        """一場的 {puuid: 列}（只留收錄選手）；拿不到回 None。"""
        cp = os.path.join(CACHE, mid + ".json.gz")
        if os.path.exists(cp):
            try:
                return json.load(gzip.open(cp, "rt", encoding="utf-8"))
            except Exception:
                pass
        u = "https://%s.api.riotgames.com/lol/match/v5/matches/%s" % (cl, mid)
        c, M = R.riot_get(u)
        if c == 404:
            return {}
        if c != 200:
            return None
        T = None
        if M["info"].get("queueId") == 420 and (M["info"].get("gameDuration") or 0) >= 600:
            c, T = R.riot_get(u + "/timeline")
            if c not in (200, 404):
                return None
        rows = {p: g for p, g in convert(M, T).items() if p in track}
        with gzip.open(cp + ".tmp", "wt", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False)
        os.replace(cp + ".tmp", cp)
        return rows

    def one(cl, job):
        k, x, sid, wl, role, d = job
        pu, since, ids = x["puuid"], state[sid]["since"], []
        while True:
            c, got = R.riot_get("https://%s.api.riotgames.com/lol/match/v5/matches/by-puuid/%s/ids?queue=420&startTime=%d&start=%d&count=100"
                                % (cl, pu, since // 1000 + 1, len(ids)))
            if c != 200:
                return "err"
            ids += got
            if len(got) < 100:
                break
        rows = []
        for mid in reversed(ids):   # 舊的先
            if time.time() > end:
                return "left"
            g = game(cl, mid)
            if g is None:
                return "err"
            if pu in g:
                rows.append(g[pu])
        keep = [g for g in rows if g["pos"] == role and g["t"] > since]
        with lk:
            if keep:
                f = idx[k]["f"] if k in idx else None
                if f is None:
                    n = 1 + max([int(q[1:-3]) for q in os.listdir(OUTDIR) if q[:1] == "p" and q.endswith(".js") and q[1:-3].isdigit()], default=-1)
                    f = "p%d.js" % n
                    idx[k] = {"f": f, "role": role}
                    data = {"role": role, "src": {"v": 1, "at": "", "full": False, "acc": [], "obs": {}}, "matches": []}
                else:
                    data = load_file(f)[1]
                n = merge(data, keep)
                s = soloq_src.get_src(data)
                soloq_src.set_accounts(s, byk.get(k, []))
                soloq_src.note(s, d, keep)
                if d and data.get("pend"):
                    data["pend"].pop(d, None)
                    if not data["pend"]:
                        del data["pend"]
                save_file(f, k, data)
                tot["new"] += n
                print("  %s %s +%d（共 %d）" % (k, x.get("riotId"), n, len(data["matches"])), flush=True)
            if rows:
                lastg[_accnorm(x.get("riotId"))] = max(g["t"] for g in rows)
            state[sid] = {"wl": wl, "since": max([g["t"] for g in rows] + [since])}
            tot["acc"] += 1
            save_state()
        return "ok"

    def work(cl):
        for i, j in enumerate(jobs[cl]):
            if time.time() > end:
                with lk:
                    tot["left"] += len(jobs[cl]) - i
                return
            try:
                r = one(cl, j)
            except Exception as e:
                r = "err"
                print("  %s 出錯 %s %s" % (j[0], type(e).__name__, str(e)[:100]), flush=True)
            if r != "ok":
                with lk:
                    tot[r] += 1

    th = [threading.Thread(target=work, args=(c,)) for c in jobs]
    [t.start() for t in th]
    [t.join() for t in th]
    if lastg:
        write_acc_lastgame(lastg)
    print("⏱ Riot 逐場：完成 %d 個帳號、新增 %d 場；時間到留給下一班 %d 個、失敗 %d 個；%.0f 分鐘" % (tot["acc"], tot["new"], tot["left"], tot["err"], (time.time() - t0) / 60))
    if "--no-rebuild" not in sys.argv:
        import subprocess
        for f in ("build_soloq_index.py", "build_soloq_builds.py"):
            subprocess.run([sys.executable, os.path.join(HERE, f)], check=False)
    return 1 if tot["err"] and not tot["acc"] else 0


if __name__ == "__main__":
    sys.exit(main())
