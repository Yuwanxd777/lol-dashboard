"""把「待發布」的影片評價併進 transfers_takes_src.json（使用者 2026-12-12「12點會發布 到時候12點更新上網站」）。
transfers_takes_*_pending.json 格式：{"v": {影片ID: {d, ti, en}}, "t": {隊伍縮寫: [秒數, [中文重點], [英文重點]]}}；
一次性排程在影片公開時間跑這支，併完把待發布檔改名成 .done，之後每小時轉會主班（:10）照常 fetch_transfers → commit → push → 部署。"""
import glob, io, json, os, sys, datetime
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "transfers_takes_src.json")
LOG = os.path.join(ROOT, "transfers_hourly_log.txt")
d = json.load(io.open(SRC, encoding="utf-8"))
msg = []
for p in sorted(glob.glob(os.path.join(ROOT, "transfers_takes_*_pending.json"))):
    pd = json.load(io.open(p, encoding="utf-8"))
    for vid, v in (pd.get("v") or {}).items():
        d["v"][vid] = v
        for tm, (sec, s, e) in (pd.get("t") or {}).items():
            a = d["t"].setdefault(tm, [])
            a[:] = [x for x in a if x.get("v") != vid] + [{"v": vid, "t": sec, "s": s, "e": e}]
        msg.append(f"{vid} {len(pd.get('t') or {})} 隊")
    # news＝要一起上線的消息（PTT 來源檔格式，例：影片裡講的闢謠）；unmv＝[[條目 id, 名字]] 把那則傳聞裡這個人的 mv 拿掉（被闢謠，陣容表不再列）
    if pd.get("news") or pd.get("unmv"):
        PP = os.path.join(ROOT, "transfers_ptt_src.json")
        L = json.load(io.open(PP, encoding="utf-8"))
        have = {x.get("id") for x in L}
        L += [x for x in pd.get("news") or [] if x.get("id") not in have]
        for x in L:
            for id_, nm_ in pd.get("unmv") or []:
                if x.get("id") == id_ and x.get("mv"):
                    x["mv"] = [m for m in x["mv"] if m[0] != nm_]
                    x["zh_fix"] = (x.get("zh_fix") or "") + f"；{nm_} 的 mv 拿掉（{pd.get('_', '')[:20]}闢謠）"
        io.open(PP, "w", encoding="utf-8").write(json.dumps(L, ensure_ascii=False, indent=1))
        msg.append(f"消息 {len(pd.get('news') or [])} 則、拿掉傳聞 {len(pd.get('unmv') or [])} 人")
    io.open(SRC, "w", encoding="utf-8").write(json.dumps(d, ensure_ascii=False, indent=1))
    os.replace(p, p[:-len(".json")] + ".done.json")
line = f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} [takes] 待發布影片評價併入：{'、'.join(msg) or '沒有待發布檔'}\n"
io.open(LOG, "a", encoding="utf-8").write(line)
sys.stdout.reconfigure(encoding="utf-8"); print(line.strip())
