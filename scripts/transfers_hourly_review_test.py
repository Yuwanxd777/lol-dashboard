# -*- coding: utf-8 -*-
"""transfers_hourly.py do_review() 的回歸：複查沒做成、資料檔也沒被改 ⇒ 不再多做一次空的「複查後」重抓發布（2026-12-03 #4144）。

  python scripts/transfers_hourly_review_test.py              測 scripts/transfers_hourly.py
  python scripts/transfers_hourly_review_test.py <某個.py>    測指定的檔（拿修之前的版本當正控制：[4][8][11][13] 要翻紅）

背景：2026-12-03 07:15、07:45 兩班「複查結束 → 1｜You've hit your 5-hour limit」（claude 三秒就回來）。do_review() 只要有叫 claude 就回 True
⇒ do_main 再做一次 重抓→匯出→commit（複查後）→守門→push→部署；那兩個「複查後」commit（34036bda、4f0ab7cb）只有 transfers.js 的時間那一行。

沙盒：不起任何子程序（claude／git／python／wrangler 都是假的）、不寫任何正本。
  接管的出口／入口：run、模組裡的 subprocess（claude 那一通＋publish 直接叫的 git diff／rev-list；其他一律「沙盒漏接」）、
  模組裡的 shutil.which（指到沙盒裡的假執行檔）、time.sleep、sys.argv、LOG／ROOT／SITE／REVIEW_STATE 與所有指著 repo 的路徑常數。
  開跑前 assert 模組層沒有任何路徑常數還指著真實 repo。
  [1] 沒有要複查的 ⇒ 不叫 claude、回 False、state 照存
  [2] 複查成功、有改資料檔 ⇒ True、state 存了（含新消息的鍵）
  [3] 複查成功、什麼都沒改 ⇒ True（成功的複查照舊重抓一次，這次不改）
  [4] 複查 rc=1、什麼都沒改 ⇒ **False**、state 沒存（下一班會再交辦同一則）、日誌有「複查沒做成」
  [5] 複查 rc=1、但改了 transfers_ptt_src.json ⇒ True（改到一半的照舊重抓發布）、state 沒存
  [6] 複查 rc=1、只改了 transfers_fa_manual.json ⇒ True
  [7] 複查 rc=1、只有 transfers.js 變了（複查員自己重算過）⇒ True
  [8] 複查逾時、什麼都沒改 ⇒ False
  [9] 複查逾時、有改 ⇒ True
  [10] 複查 rc=1、把 JSON 改壞 ⇒ SystemExit(1)（「讀不回來就不發布」那道閘仍然排在前面）
  [11] 複查 rc=1、資料檔被原樣重寫（時間變了、內容沒變）⇒ False（看內容不看時間）
  [12] 複查 rc=1、資料檔被刪掉／多出一個原本沒有的 ⇒ True
  [13] 整班 do_main、複查 rc=1 沒改 ⇒ fetch／匯出／部署各只有 1 次、沒有「複查後」；[14] 複查成功 ⇒ 各 2 次（正例對照）；[15] rc=1 有改 ⇒ 各 2 次
  [16] 快照讀不到某個檔（它是資料夾）⇒ 拿不準就照舊回 True
  [17] 正本的 transfers_review_state.json／transfers_hourly_log.txt 大小與時間沒變
"""
import gc
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
REAL_ROOT = os.path.dirname(HERE)
REAL = [os.path.join(REAL_ROOT, f) for f in ("transfers_hourly_log.txt", "transfers_review_state.json", "transfers_ptt_src.json",
                                             "transfers_fa_manual.json", "transfers.js")]
OK = [0]
NG = [0]
SRC4 = ("transfers_ptt_src.json", "transfers_official_src.json", "transfers_sheep_src.json", "transfers_fa_manual.json")


def ck(cond, msg):
    if cond:
        OK[0] += 1
        print("  ✓ " + msg)
    else:
        NG[0] += 1
        print("  ✗ " + msg)


def load(path):
    spec = importlib.util.spec_from_file_location("transfers_hourly_under_test", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def kind(cmd):
    s = [os.path.basename(str(c)) for c in cmd]
    for name, k in (("export_transfer_site.py", "export"), ("preflight_check.py", "preflight"), ("fetch_transfers.py", "fetch"),
                    ("fetch_fan_polls.py", "polls"), ("fetch_team_logos_wiki.py", "logos"), ("wrangler", "wrangler"),
                    ("fetch_weibo.py", "weibo")):
        if name in s:
            return k
    if s[0].lower().startswith("git") and len(s) > 1:
        return "git " + s[1]
    raise AssertionError("沙盒漏接：run 收到不認得的指令 " + " ".join(s[:4]))


class R(object):
    def __init__(self, rc, out=""):
        self.returncode, self.stdout, self.stderr = rc, out, ""


def wjson(root, fn, obj):
    with io.open(os.path.join(root, fn), "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def wjs(root, news):
    with io.open(os.path.join(root, "transfers.js"), "w", encoding="utf-8") as f:
        f.write("window.TRANSFERS=" + json.dumps({"wiki": news, "sheep": [], "extra": []}, ensure_ascii=False) + ";\n")


def sandbox(m, tmp, review, pend=False, fresh=True):
    """review＝假 claude：review(root) 回離開碼，或丟 subprocess.TimeoutExpired；可以在裡面改沙盒的檔。
    回傳 (root, calls, 讀日誌, 讀 state)。calls 裡 claude 那一通記成 ("claude", …)。"""
    root = os.path.join(tmp, "repo")
    site = os.path.join(tmp, "site")
    os.makedirs(os.path.join(root, "autopilot"))
    os.makedirs(site)
    exe = os.path.join(tmp, "claude_fake.exe")
    io.open(exe, "w").close()
    base = m.ROOT
    nbase = os.path.normcase(base)
    for k, v in list(vars(m).items()):
        if k.startswith("__") or k == "HERE" or not isinstance(v, str):
            continue
        if os.path.normcase(v).startswith(nbase):
            setattr(m, k, os.path.join(root, os.path.relpath(v, base)) if os.path.normcase(v) != nbase else root)
    m.SITE = site
    outer = os.path.normcase(os.path.dirname(REAL_ROOT))
    for k, v in vars(m).items():
        if k.startswith("__") or k == "HERE":
            continue
        if isinstance(v, str) and os.path.normcase(v).startswith(outer):
            raise SystemExit("沙盒漏接：%s 還指著真實路徑（%s）" % (k, v))
    for k in ("LOG", "REVIEW_STATE", "ROOT"):
        if not os.path.normcase(getattr(m, k)).startswith(os.path.normcase(tmp)):
            raise SystemExit("沙盒漏接：%s 不在沙盒裡（%s）" % (k, getattr(m, k)))
    # 素材：一則舊消息（state 裡已經看過）＋一則新消息（fresh=True 才放）；PTT 一則已複查、一則待複查（pend=True 才放）
    news = [{"id": "w1", "d": "2026-12-01", "zh": "舊消息"}] + ([{"id": "w2", "d": "2026-12-03", "zh": "新消息"}] if fresh else [])
    wjs(root, news)
    wjson(root, "transfers_ptt_src.json", [{"id": "M.1", "title": "看過的", "zh_fix": "重寫"}] + ([{"id": "M.2", "title": "還沒看"}] if pend else []))
    wjson(root, "transfers_official_src.json", [])
    wjson(root, "transfers_sheep_src.json", [{"id": "1", "zh": "甲"}])
    wjson(root, "transfers_fa_manual.json", [{"n": "X"}])
    for f in m.FILES:
        p = os.path.join(root, f)
        if not os.path.exists(p):
            io.open(p, "w", encoding="utf-8").write("// sandbox " + f + "\n")
    wjson(root, "transfers_review_state.json", ["wiki:w1"])
    calls = []

    def fake_run(cmd, cwd=None, timeout=None):
        k = kind(cmd)
        calls.append((k, list(cmd), cwd, timeout))
        m.log("  (假) %s → 0" % k)
        return 0

    def fake_sp_run(cmd, **kw):
        s = [str(c) for c in cmd]
        if os.path.normcase(s[0]) == os.path.normcase(exe):
            calls.append(("claude", s + [kw.get("input") or ""], kw.get("cwd"), kw.get("timeout")))
            if os.path.normcase(str(kw.get("cwd"))) != os.path.normcase(root):
                raise AssertionError("沙盒漏接：claude 的 cwd 不在沙盒（%s）" % kw.get("cwd"))
            rc = review(root)
            return R(rc, "假 claude 的輸出 rc=%d" % rc)
        if "diff" in s and "--cached" in s:
            return R(1)
        if "rev-list" in s and "--count" in s:
            return R(0, "1\n")
        raise AssertionError("沙盒漏接：模組直接起了沒接管的子程序 " + " ".join(os.path.basename(x) for x in s[:4]))

    m.run = fake_run
    m.subprocess = types.SimpleNamespace(run=fake_sp_run, TimeoutExpired=subprocess.TimeoutExpired, DEVNULL=subprocess.DEVNULL)
    m.shutil = types.SimpleNamespace(which=lambda name: exe, copy2=shutil.copy2, rmtree=shutil.rmtree)
    m.REVIEW_HOUR = 0   # 幾點跑測試都一樣；時段那條自己另外測（[18]）
    m.time = types.SimpleNamespace(sleep=lambda s: None)

    def read_log():
        return io.open(m.LOG, encoding="utf-8").read() if os.path.exists(m.LOG) else ""

    def read_state():
        return json.load(io.open(m.REVIEW_STATE, encoding="utf-8"))

    return root, calls, read_log, read_state


def n(calls, k):
    return [c for c in calls if c[0] == k]


def stamp():
    return [(os.path.getsize(p), os.path.getmtime(p)) if os.path.exists(p) else None for p in REAL]


def timeout(root):
    raise subprocess.TimeoutExpired("claude", 1500)


def edit(fn, rc=1, tmo=False):
    def f(root):
        if fn == "transfers.js":
            wjs(root, [{"id": "w1", "d": "2026-12-01", "zh": "舊消息"}, {"id": "w2", "d": "2026-12-03", "zh": "新消息（複查員重算過）"}])
        else:
            wjson(root, fn, [{"id": "edited-by-review"}])
        if tmo:
            raise subprocess.TimeoutExpired("claude", 1500)
        return rc
    return f


def rewrite_same(root):
    for fn in SRC4 + ("transfers.js",):
        p = os.path.join(root, fn)
        b = open(p, "rb").read()
        with open(p, "wb") as f:
            f.write(b)
        t = os.path.getmtime(p) + 100
        os.utime(p, (t, t))
    return 1


def one(target, tmp, tag, review, **kw):
    m = load(target)
    root, calls, read_log, read_state = sandbox(m, os.path.join(tmp, tag), review, **kw)
    err = None
    try:
        rv = m.do_review()
    except SystemExit as e:
        # 只留離開碼：原本的例外物件帶著 traceback → do_review 的 frame → 還沒關的檔案物件（json.load(io.open(…)) 讀壞檔時），
        # 握到沙盒收尾會讓 Windows 刪不掉暫存資料夾（PermissionError，整支測試死在印結果之前）
        rv, err = None, SystemExit(e.code)
    gc.collect()
    return rv, err, calls, read_log(), read_state(), root


def main():
    target = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "transfers_hourly.py")
    print("被測檔：" + target)
    before = stamp()
    argv0 = list(sys.argv)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            sys.argv = ["transfers_hourly.py", "main"]
            print("[1] 沒有要複查的")
            rv, err, calls, lg, st, _ = one(target, tmp, "t1", lambda root: 0, fresh=False)
            ck(rv is False and not err, "回 False（實際 %r）" % (rv,))
            ck(not n(calls, "claude"), "沒有叫 claude")
            ck(st == ["wiki:w1"], "state 照存（實際 %s）" % st)

            print("[2] 複查成功、有改資料檔")
            rv, err, calls, lg, st, _ = one(target, tmp, "t2", edit("transfers_ptt_src.json", rc=0))
            ck(rv is True and not err, "回 True（實際 %r）" % (rv,))
            ck(len(n(calls, "claude")) == 1, "叫了 1 次 claude")
            ck("wiki:w2" in st, "state 存了新消息的鍵（實際 %s）" % st)
            ck("複查沒做成" not in lg, "日誌沒有「複查沒做成」")

            print("[3] 複查成功、什麼都沒改")
            rv, err, calls, lg, st, _ = one(target, tmp, "t3", lambda root: 0)
            ck(rv is True and not err, "回 True——成功的複查照舊重抓一次（實際 %r）" % (rv,))
            ck("wiki:w2" in st, "state 存了")
            ck("複查沒做成" not in lg, "日誌沒有「複查沒做成」")

            print("[4] 複查 rc=1、什麼都沒改")
            rv, err, calls, lg, st, _ = one(target, tmp, "t4", lambda root: 1)
            ck(len(n(calls, "claude")) == 1, "有叫 claude（這條不是因為沒叫才回 False）")
            ck(rv is False and not err, "回 False——不必重抓發布（實際 %r）" % (rv,))
            ck(st == ["wiki:w1"], "state 沒存 ⇒ 下一班會再交辦同一則（實際 %s）" % st)
            ck("複查結束 → 1" in lg, "日誌有「複查結束 → 1」")
            ck("複查沒做成" in lg and "下一班" in lg, "日誌有「複查沒做成…下一班重試」那行")

            print("[4b] 同上，但這一輪有待複查的 PTT 文")
            rv, err, calls, lg, st, _ = one(target, tmp, "t4b", lambda root: 1, pend=True, fresh=False)
            ck(len(n(calls, "claude")) == 1 and "M.2" in " ".join(n(calls, "claude")[0][1]), "claude 的交辦裡有那則 PTT 文")
            ck(rv is False and not err, "回 False（實際 %r）" % (rv,))

            print("[5] 複查 rc=1、改了 transfers_ptt_src.json")
            rv, err, calls, lg, st, _ = one(target, tmp, "t5", edit("transfers_ptt_src.json"))
            ck(rv is True and not err, "回 True——改到一半的照舊重抓發布（實際 %r）" % (rv,))
            ck(st == ["wiki:w1"], "state 沒存（實際 %s）" % st)
            ck("複查沒做成" not in lg, "日誌沒有「複查沒做成」")

            print("[6] 複查 rc=1、只改了 transfers_fa_manual.json")
            rv, err, calls, lg, st, _ = one(target, tmp, "t6", edit("transfers_fa_manual.json"))
            ck(rv is True and not err, "回 True（實際 %r）" % (rv,))
            for fn in ("transfers_official_src.json", "transfers_sheep_src.json"):
                rv, err, calls, lg, st, _ = one(target, tmp, "t6_" + fn[10:14], edit(fn))
                ck(rv is True and not err, "只改 %s 也回 True（實際 %r）" % (fn, rv))

            print("[7] 複查 rc=1、只有 transfers.js 變了")
            rv, err, calls, lg, st, _ = one(target, tmp, "t7", edit("transfers.js"))
            ck(rv is True and not err, "回 True（實際 %r）" % (rv,))

            print("[8] 複查逾時、什麼都沒改")
            rv, err, calls, lg, st, _ = one(target, tmp, "t8", timeout)
            ck(rv is False and not err, "回 False（實際 %r）" % (rv,))
            ck("複查逾時" in lg and "複查沒做成" in lg, "日誌有「複查逾時」與「複查沒做成」")
            ck(st == ["wiki:w1"], "state 沒存")

            print("[9] 複查逾時、有改")
            rv, err, calls, lg, st, _ = one(target, tmp, "t9", edit("transfers_sheep_src.json", tmo=True))
            ck(rv is True and not err, "回 True（實際 %r）" % (rv,))
            ck("複查逾時" in lg and "複查沒做成" not in lg, "日誌有「複查逾時」、沒有「複查沒做成」")

            print("[10] 複查 rc=1、把 JSON 改壞")

            def corrupt(root):
                io.open(os.path.join(root, "transfers_sheep_src.json"), "w", encoding="utf-8").write("[{壞掉")
                return 1
            rv, err, calls, lg, st, _ = one(target, tmp, "t10", corrupt)
            ck(err is not None and err.code == 1, "SystemExit(1)（實際 rv=%r err=%r）" % (rv, err))
            ck("讀不回來" in lg and "複查沒做成" not in lg, "日誌有「讀不回來」、沒有「複查沒做成」")

            print("[11] 複查 rc=1、資料檔被原樣重寫（時間 +100 秒、內容一樣）")
            rv, err, calls, lg, st, root = one(target, tmp, "t11", rewrite_same)
            ck(rv is False and not err, "回 False——看內容不看時間（實際 %r）" % (rv,))

            print("[12] 複查 rc=1、資料檔被刪掉／多出一個")

            def rm(root):
                os.remove(os.path.join(root, "transfers_fa_manual.json"))
                return 1
            rv, err, calls, lg, st, _ = one(target, tmp, "t12a", rm)
            ck(rv is True and not err, "刪掉 transfers_fa_manual.json ⇒ True（實際 %r）" % (rv,))
            m = load(target)
            root, calls, read_log, read_state = sandbox(m, os.path.join(tmp, "t12b"), edit("transfers_fa_manual.json"))
            os.remove(os.path.join(root, "transfers_fa_manual.json"))   # 複查前沒有這個檔，複查員建了它
            rv = m.do_review()
            ck(rv is True, "原本沒有、複查後多出來 ⇒ True（實際 %r）" % (rv,))
            m = load(target)
            root, calls, read_log, read_state = sandbox(m, os.path.join(tmp, "t12c"), lambda root: 1)
            os.remove(os.path.join(root, "transfers_fa_manual.json"))   # 前後都沒有這個檔 ⇒ 沒變
            rv = m.do_review()
            ck(rv is False, "前後都沒有那個檔 ⇒ 算沒變、False（實際 %r）" % (rv,))

            for tag, review, want, label in (("t13", lambda root: 1, 1, "[13] 整班 do_main：複查 rc=1 沒改"),
                                             ("t14", lambda root: 0, 2, "[14] 整班 do_main：複查成功（正例對照）"),
                                             ("t15", edit("transfers_ptt_src.json"), 2, "[15] 整班 do_main：複查 rc=1 但有改")):
                print(label)
                m = load(target)
                root, calls, read_log, read_state = sandbox(m, os.path.join(tmp, tag), review)
                e = ""
                try:
                    m.do_main()
                except Exception as ex:
                    e = "%s %s" % (type(ex).__name__, str(ex)[:120])
                ks = [c[0] for c in calls]
                ck(not e, "do_main 沒有丟例外%s" % ("（" + e + "）" if e else ""))
                ck(len(n(calls, "claude")) == 1, "叫了 1 次 claude")
                got = (len(n(calls, "fetch")), len(n(calls, "export")), len(n(calls, "git commit")), len(n(calls, "wrangler")))
                ck(got == (want,) * 4, "fetch／匯出／commit／部署各 %d 次（實際 %s）" % (want, got))
                ck(("複查後" in " ".join(str(x) for c in calls for x in c[1])) == (want == 2),
                   "%s「複查後」那次 commit" % ("有" if want == 2 else "沒有"))
                ck(ks.index("claude") > ks.index("wrangler"), "先送再查的順序沒變（初步發布與部署在複查之前）")
                ck("沙盒漏接" not in read_log(), "整班沒有任何步驟撞到「沙盒漏接」")

            print("[16] 快照讀不到某個檔（transfers_fa_manual.json 是資料夾）")
            m = load(target)
            root, calls, read_log, read_state = sandbox(m, os.path.join(tmp, "t16"), lambda root: 1)
            os.remove(os.path.join(root, "transfers_fa_manual.json"))
            os.makedirs(os.path.join(root, "transfers_fa_manual.json"))
            e = ""
            try:
                rv = m.do_review()
            except Exception as ex:
                rv, e = None, "%s %s" % (type(ex).__name__, str(ex)[:120])
            ck(not e, "沒有丟例外%s" % ("（" + e + "）" if e else ""))
            ck(rv is True, "拿不準就照舊回 True（實際 %r）" % (rv,))
            print("[18] 一天一次（2026-12-23）")
            m = load(target)
            root, calls, read_log, read_state = sandbox(m, os.path.join(tmp, "t18a"), lambda root: 0)
            ck(m.do_review() is True, "今天第一次 ⇒ 有複查")
            wjs(root, [{"id": "w3", "d": "2026-12-03", "zh": "後來的消息"}])
            ck(m.do_review() is False and len(n(calls, "claude")) == 1, "同一天再有新消息 ⇒ 不叫 claude")
            ck("wiki:w3" not in read_state(), "那則沒記成看過 ⇒ 留到明天")
            wjson(root, "csv_cache/transfers_review_day.json", {"day": "2000-01-01", "ok": True, "tries": 1})
            ck(m.do_review() is True and len(n(calls, "claude")) == 2 and "wiki:w3" in read_state(), "隔天 ⇒ 補看那則")
            m = load(target)
            root, calls, read_log, read_state = sandbox(m, os.path.join(tmp, "t18b"), lambda root: 1)
            for _ in range(5):
                m.do_review()
            ck(len(n(calls, "claude")) == 3, "沒做成會重試、一天最多 3 次（實際 %d）" % len(n(calls, "claude")))
            m = load(target)
            root, calls, read_log, read_state = sandbox(m, os.path.join(tmp, "t18c"), lambda root: 0)
            m.REVIEW_HOUR = 24
            ck(m.do_review() is False and not n(calls, "claude"), "還沒到時間 ⇒ 不叫 claude")
            m.REVIEW_HOUR = 0
            m.do_review()
            c = n(calls, "claude")[0][1]
            ck("--dangerously-skip-permissions" not in c and "--tools" in c and c[c.index("--permission-mode") + 1] == "dontAsk", "複查員的工具有鎖")
            m = None
            gc.collect()
    finally:
        sys.argv = argv0
    print("[17] 正本")
    ck(before == stamp(), "transfers_hourly_log.txt／transfers_review_state.json／三個資料檔正本沒被碰（大小與時間不變；剛好撞到每小時那一班在寫會誤報，重跑即可）")
    print("\n結果：✓ %d／✗ %d" % (OK[0], NG[0]))
    sys.exit(1 if NG[0] else 0)


if __name__ == "__main__":
    main()
