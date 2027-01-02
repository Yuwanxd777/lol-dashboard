# -*- coding: utf-8 -*-
"""transfers_hourly.py「兩班不重疊」鎖的回歸（2026-12-03 #4139）。

  python scripts/transfers_hourly_lock_test.py              測 scripts/transfers_hourly.py
  python scripts/transfers_hourly_lock_test.py <某個.py>    測指定的檔（拿修之前的版本當正控制：[2][5][14] 等要翻紅）

背景：LOL_Transfers_Main（:10）與 LOL_Transfers_Site（:40）是兩個排程工作，互相管不到。複查拖過 30 分鐘時下一班疊上來
（2026-11-30 18:40／19:10、12-02 19:10／19:40），兩支 fetch_transfers.py 同時讀寫同一批檔、各自 commit／push。
修法是開始時留鎖檔（pid＋程序建立時間＋開始時刻）、收尾刪掉；下一班看到主人還活著就跳過。

這份測試最在意的是反方向：**鎖寫壞會讓每一班都跳過**。所以「不該擋」的情形比「該擋」的多——
  [1] 沒有鎖 ⇒ 照跑；跑的當下鎖在（pid／建立時間是自己的）；跑完鎖不在
  [2] 鎖的主人真的活著（真的子程序）⇒ main／site 兩種班都跳過、印原因、什麼都沒做、鎖檔一個位元組都沒變
  [3] 主人已經死了（殘留的鎖）⇒ 照跑、印「殘留」
  [4] pid 還活著、建立時間對不上（pid 被別的程序重用）⇒ 照跑
  [5] 主人活著但鎖超過 LOCK_MAX_AGE ⇒ 照跑、印「過期」；差一分鐘還沒過期 ⇒ 跳過（邊界對照）；時間在未來 ⇒ 照跑
  [6] 鎖檔看不懂（空檔／不是 JSON／缺鍵／born 是 null／是清單）⇒ 照跑
  [7] 班中丟例外（RuntimeError／SystemExit）⇒ 例外照樣傳出去、鎖不在、下一班照跑
  [8] 跑到一半鎖被別班接手 ⇒ 收尾不刪別人的鎖
  [9] skip_reason 說跳過（10／22 點）⇒ 不寫鎖、原有的鎖不動
  [10] 鎖檔寫不進去 ⇒ 照跑（只是擋不到下一班）
  [11] 連跑三班 ⇒ 三班都跑、沒有任何「跳過」
  [12] :40 班升級成整套 main ⇒ 一樣有鎖、收尾刪掉
  [13] _proc_start 對真的程序：自己／活的子程序（跟 PowerShell 查到的 StartTime 逐位元相等）／殺掉之後／不存在的 pid
  [14] 真的兩個程序：A 還在做事時起 B ⇒ B 跳過；A 收尾後起 C ⇒ 照跑；A2 被硬砍（finally 沒跑、鎖留著）後起 B2 ⇒ 照跑
  [15] 正本的鎖與日誌沒被這份測試碰到

沙盒：沿用 transfers_hourly_push_test.sandbox（run／subprocess／time／所有指著 repo 的路徑常數都接管，並 assert 沒有漏的）；
  另外接管 skip_reason（會起 powershell 問排程、而且 10／22 點會真的跳過）與 site_needs_main（會連 PTT、寫 transfers_ptt_src.json）。
  [14] 的子程序自己把 ROOT／LOG／LOCK／SITE 指到暫存資料夾、do_main／do_site 換成「睡幾秒」，不抓、不 commit、不部署。
"""
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import transfers_hourly_push_test as T   # noqa: E402  只借 load／sandbox（它 import 時不動 sys.stdout、不跑任何東西）

REAL_ROOT = os.path.dirname(HERE)
REAL_LOG = os.path.join(REAL_ROOT, "transfers_hourly_log.txt")
REAL_LOCK = os.path.join(REAL_ROOT, "csv_cache", "transfers_hourly.lock")
OK = [0]
NG = [0]
KIDS = []

DRIVER = '''# -*- coding: utf-8 -*-
import importlib.util, os, sys, time
target, tmp, secs, mode, tag = sys.argv[1], sys.argv[2], float(sys.argv[3]), sys.argv[4], sys.argv[5]
spec = importlib.util.spec_from_file_location("th_child", target)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
m.ROOT = tmp
m.LOG = os.path.join(tmp, "log_" + tag + ".txt")
m.LOCK = os.path.join(tmp, "csv_cache", "transfers_hourly.lock")
m.SITE = os.path.join(tmp, "site")
m.skip_reason = lambda: ""
m.site_needs_main = lambda: ""
def boom(*a, **k):
    raise AssertionError("child sandbox leak")
def work():
    m.log("  (fake) working %s" % secs)
    t0 = time.time()
    while time.time() - t0 < secs and not os.path.exists(os.path.join(tmp, "stop_" + tag)):
        time.sleep(0.05)
m.do_main = work
m.do_site = work
m.run = boom
m.subprocess = None
sys.argv = ["transfers_hourly.py", mode, "--plain", "--now"]
m.main()
'''


def ck(cond, msg):
    if cond:
        OK[0] += 1
        print("  ✓ " + msg)
    else:
        NG[0] += 1
        print("  ✗ " + msg)


def case(title, fn):
    print(title)
    try:
        fn()
    except BaseException as e:   # 舊版沒有 other_shift／LOCK：要紅，不要整份測試炸掉
        if isinstance(e, KeyboardInterrupt):
            raise
        ck(False, "案例中途丟例外：%s %s" % (type(e).__name__, str(e)[:160]))


def sleeper(secs=120):
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(%d)" % secs])
    KIDS.append(p)
    return p


def ps_filetime(pid):
    r = subprocess.run(["powershell", "-NoProfile", "-Command", "(Get-Process -Id %d).StartTime.ToFileTimeUtc()" % pid],
                       capture_output=True, text=True, timeout=60)
    return int((r.stdout or "0").strip() or 0)


class Box(object):
    """一個獨立的沙盒 repo＋剛載入的被測模組。"""

    def __init__(self, target, tmp, name, needs_main=""):
        self.m = m = T.load(target)
        self.calls, self.sleeps, self.read_log = T.sandbox(m, os.path.join(tmp, name), {})
        self.root = os.path.join(tmp, name, "repo")
        self.lock = os.path.join(self.root, "csv_cache", "transfers_hourly.lock")
        m.time = types.SimpleNamespace(sleep=lambda s: self.sleeps.append(s), time=time.time)
        m.skip_reason = lambda: ""
        m.site_needs_main = lambda: needs_main
        self.seen = []
        self.ran = []
        for nm in ("do_main", "do_site"):
            setattr(m, nm, self._body(nm))

    def _body(self, nm):
        def f():
            self.ran.append(nm)
            self.seen.append(self.lock_now())
            self.m.log("  (假) %s" % nm)
        return f

    def lock_now(self):
        try:
            return json.load(io.open(self.lock, encoding="utf-8"))
        except Exception:
            return None

    def put(self, obj, raw=None):
        os.makedirs(os.path.dirname(self.lock), exist_ok=True)
        with io.open(self.lock, "w", encoding="utf-8") as f:
            f.write(raw if raw is not None else json.dumps(obj))
        return io.open(self.lock, "rb").read()

    def go(self, mode, *extra):
        argv0 = list(sys.argv)
        sys.argv = ["transfers_hourly.py", mode, "--now"] + list(extra)
        try:
            self.m.main()
        finally:
            sys.argv = argv0


def held(m, pid, born=None, ago=600, mode="main"):
    return {"pid": pid, "born": m._proc_start(pid) if born is None else born, "at": time.time() - ago, "start": "12-03 04:10", "mode": mode}


def main():
    target = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "transfers_hourly.py")
    print("被測檔：" + target)

    def real_state():
        try:
            lk = io.open(REAL_LOCK, "rb").read()
        except Exception:
            lk = None
        try:
            with io.open(REAL_LOG, "rb") as f:
                f.seek(max(0, os.path.getsize(REAL_LOG) - 200000))
                tail = f.read()
            fake = tail.count("(假)".encode("utf-8")) + tail.count(b"(fake)")
        except Exception:
            fake = -1
        return lk, fake

    before = real_state()
    tmp = tempfile.mkdtemp(prefix="th_lock_")
    try:
        def c1():
            b = Box(target, tmp, "c1")
            ck(os.path.normcase(getattr(b.m, "LOCK", "")) == os.path.normcase(b.lock), "LOCK 常數落在沙盒的 csv_cache 裡")
            b.go("site", "--plain")
            log = b.read_log()
            ck(b.ran == ["do_site"], "照跑（實際 %s）" % b.ran)
            s = b.seen[0] if b.seen else None
            ck(bool(s) and s.get("pid") == os.getpid(), "跑的當下鎖在、pid 是自己（實際 %r）" % (s,))
            ck(bool(s) and isinstance(s.get("born"), int) and s["born"] == b.m._proc_start(os.getpid()), "鎖裡的建立時間＝自己的")
            ck(bool(s) and s.get("mode") == "site" and abs(time.time() - float(s.get("at", 0))) < 30, "鎖裡有 mode 與開始時刻")
            ck(not os.path.exists(b.lock), "跑完鎖不在")
            ck("[site] 開始" in log and "[site] 結束" in log and "跳過" not in log, "日誌有開始／結束、沒有跳過")
            ck(not [x for x in os.listdir(os.path.dirname(b.lock)) if x.endswith(".tmp")], "沒有留下 .tmp")

        def c2():
            kid = sleeper()
            for mode in ("main", "site"):
                b = Box(target, tmp, "c2" + mode)
                raw = b.put(held(b.m, kid.pid))
                b.go(mode)
                log = b.read_log()
                ck(b.ran == [] and b.calls == [], "[%s] 什麼都沒做（實際 %s）" % (mode, b.ran))
                ck(("[%s] 跳過：上一班還在跑" % mode) in log and ("pid %d" % kid.pid) in log, "[%s] 日誌印跳過原因與 pid" % mode)
                ck("開始" not in log.replace("04:10 開始", "") and "結束" not in log, "[%s] 沒有開始／結束" % mode)
                ck(io.open(b.lock, "rb").read() == raw, "[%s] 鎖檔一個位元組都沒變" % mode)

        def c3():
            kid = sleeper()
            b = Box(target, tmp, "c3")
            b.put(held(b.m, kid.pid))
            kid.kill()
            kid.wait()   # Popen 物件還握著 handle ⇒ OpenProcess 會成功，要靠離開碼判
            b.go("main")
            log = b.read_log()
            ck(b.ran == ["do_main"], "照跑（實際 %s）" % b.ran)
            ck("殘留" in log and "跳過" not in log, "日誌印「殘留」、沒有跳過")
            ck(log.find("[main] 開始") < log.find("殘留"), "「殘留」那行排在「開始」之後（才會歸在這一班）")
            ck(not os.path.exists(b.lock), "跑完鎖不在")

        def c4():
            kid = sleeper()
            b = Box(target, tmp, "c4")
            b.put(held(b.m, kid.pid, born=b.m._proc_start(kid.pid) + 1))
            b.go("main")
            ck(b.ran == ["do_main"] and "跳過" not in b.read_log(), "pid 活著但建立時間差 1 ⇒ 照跑（實際 %s）" % b.ran)
            b = Box(target, tmp, "c4b")
            b.put(held(b.m, os.getppid(), born=12345))
            b.go("site", "--plain")
            ck(b.ran == ["do_site"], "鎖指著父程序的 pid、建立時間亂填 ⇒ 照跑（實際 %s）" % b.ran)

        def c5():
            kid = sleeper()
            b = Box(target, tmp, "c5a")
            mx = b.m.LOCK_MAX_AGE
            ck(1800 <= mx <= 4 * 3600, "LOCK_MAX_AGE 在 30 分鐘～4 小時之間（實際 %s 秒；太短擋不住複查那 25 分鐘、太長卡死的班會擋很久）" % mx)
            b.put(held(b.m, kid.pid, ago=mx + 60))
            b.go("main")
            ck(b.ran == ["do_main"] and "過期" in b.read_log(), "主人活著但超過上限 1 分鐘 ⇒ 照跑、印「過期」（實際 %s）" % b.ran)
            b = Box(target, tmp, "c5b")
            b.put(held(b.m, kid.pid, ago=mx - 60))
            b.go("main")
            ck(b.ran == [] and "跳過" in b.read_log(), "差 1 分鐘還沒過期 ⇒ 跳過（實際 %s）" % b.ran)
            b = Box(target, tmp, "c5c")
            b.put(held(b.m, kid.pid, ago=-1800))
            b.go("main")
            ck(b.ran == ["do_main"], "鎖的時間在 30 分鐘後（時鐘被調過）⇒ 照跑（實際 %s）" % b.ran)
            b = Box(target, tmp, "c5d")
            b.put(held(b.m, kid.pid, ago=1500))
            b.go("site")
            ck(b.ran == [] and "跳過" in b.read_log(), "25 分鐘前開始、還活著（複查中）⇒ :40 班跳過（實際 %s）" % b.ran)

        def c6():
            kid = sleeper()
            b0 = Box(target, tmp, "c6x")
            good = held(b0.m, kid.pid)
            bads = [("空檔", ""), ("不是 JSON", "{pid: 1"), ("缺 born", json.dumps({"pid": kid.pid, "at": good["at"]})),
                    ("born 是 null", json.dumps(dict(good, born=None))), ("是清單", json.dumps([kid.pid, good["born"]])),
                    ("pid 是字串垃圾", json.dumps(dict(good, pid="abc"))), ("缺 at", json.dumps({"pid": kid.pid, "born": good["born"]}))]
            for i, (nm, raw) in enumerate(bads):
                b = Box(target, tmp, "c6_%d" % i)
                b.put(None, raw=raw)
                b.go("main")
                ck(b.ran == ["do_main"] and "跳過" not in b.read_log() and "[main] 結束" in b.read_log(), "%s ⇒ 照跑（實際 %s）" % (nm, b.ran))
            b = Box(target, tmp, "c6ok")
            b.put(good)
            b.go("main")
            ck(b.ran == [], "對照：同一份鎖內容完整時 ⇒ 跳過（上面那幾條不是因為子程序死了才放行）")

        def c7():
            for i, exc in enumerate((RuntimeError("炸了"), SystemExit(1))):
                b = Box(target, tmp, "c7_%d" % i)

                def bad(exc=exc, b=b):
                    b.seen.append(b.lock_now())
                    raise exc
                b.m.do_main = bad
                got = None
                try:
                    b.go("main")
                except BaseException as e:
                    got = e
                ck(got is exc, "%s 照樣傳出去（實際 %r）" % (type(exc).__name__, got))
                ck(bool(b.seen and b.seen[0]) and not os.path.exists(b.lock), "出事前鎖在、出事後鎖不在")
                b.m.do_main = b._body("do_main")
                b.go("main")
                ck(b.ran == ["do_main"] and "跳過" not in b.read_log(), "下一班照跑")

        def c8():
            kid = sleeper()
            b = Box(target, tmp, "c8")
            other = held(b.m, kid.pid, ago=5)

            def body():
                b.ran.append("do_main")
                b.put(other)
            b.m.do_main = body
            b.go("main")
            ck(b.lock_now() == other, "收尾沒有刪掉別班的鎖")
            ck("[main] 結束" in b.read_log(), "這一班自己正常結束")

        def c9():
            kid = sleeper()
            b = Box(target, tmp, "c9")
            b.m.skip_reason = lambda: "10／22 點由 publish.bat 那班更新"
            b.go("main")
            ck(b.ran == [] and not os.path.exists(b.lock), "被 skip_reason 跳過的班不寫鎖")
            ck("[main] 跳過：10／22 點由 publish.bat 那班更新" in b.read_log(), "日誌印的是原本的原因")
            raw = b.put(held(b.m, kid.pid))
            b.go("main")
            ck(io.open(b.lock, "rb").read() == raw and b.read_log().count("上一班") == 0, "原有的鎖不動、原因仍是 skip_reason 的")
            b2 = Box(target, tmp, "c9s")
            b2.m.skip_reason = lambda: "不該被問到"
            b2.go("site", "--plain")
            ck(b2.ran == ["do_site"], "site 班不問 skip_reason（原行為不變；實際 %s）" % b2.ran)

        def c10():
            b = Box(target, tmp, "c10")
            with io.open(os.path.join(b.root, "csv_cache"), "w") as f:   # csv_cache 是檔案 ⇒ 鎖讀不到也寫不進去
                f.write("x")
            b.go("main")
            log = b.read_log()
            ck(b.ran == ["do_main"] and "[main] 結束" in log, "照跑到結束（實際 %s）" % b.ran)
            ck("鎖檔寫不進去" in log, "日誌印「鎖檔寫不進去」")
            b.go("main")
            ck(b.ran == ["do_main", "do_main"], "下一班也照跑")

        def c11():
            b = Box(target, tmp, "c11")
            b.go("main")
            b.go("site", "--plain")
            b.go("main")
            log = b.read_log()
            ck(b.ran == ["do_main", "do_site", "do_main"], "三班都跑（實際 %s）" % b.ran)
            ck(log.count("開始") == 3 and log.count("結束") == 3 and "跳過" not in log and "殘留" not in log, "三組開始／結束、沒有跳過、沒有殘留")
            ck(all(s and s["pid"] == os.getpid() for s in b.seen), "每一班跑的當下鎖都是自己的")

        def c12():
            b = Box(target, tmp, "c12", needs_main="PTT 待複查 1 則（新 1）")
            b.go("site")
            log = b.read_log()
            ck(b.ran == ["do_main"] and "這班改跑整套 main" in log, ":40 班升級成 main（實際 %s）" % b.ran)
            ck(bool(b.seen[0]) and b.seen[0]["pid"] == os.getpid() and not os.path.exists(b.lock), "升級的班一樣有鎖、收尾刪掉")
            ck("[site] 開始" in log and "[main] 結束" in log, "開始／結束的字樣跟原本一樣（[site] 開始 … [main] 結束）")

        def c13():
            m = T.load(target)
            a, a2 = m._proc_start(os.getpid()), m._proc_start(os.getpid())
            ck(isinstance(a, int) and a > 0 and a == a2, "自己：整數、兩次相同（%r）" % (a,))
            kid = sleeper()
            k1 = m._proc_start(kid.pid)
            ref = ps_filetime(kid.pid)
            ck(isinstance(k1, int) and k1 == ref, "活的子程序：跟 PowerShell 的 StartTime.ToFileTimeUtc() 相等（%r／%r）" % (k1, ref))
            ck(isinstance(k1, int) and k1 != a, "子程序的建立時間跟自己的不同")
            kid.kill()
            kid.wait()
            ck(m._proc_start(kid.pid) is None, "殺掉之後（handle 還握著）⇒ None")
            ck(m._proc_start(0x7FFFFFF0) is None, "不存在的 pid ⇒ None")
            ck(m._proc_start("abc") is None, "不是數字 ⇒ None（不丟例外）")

        def c14():
            d = os.path.join(tmp, "c14")
            os.makedirs(d)
            drv = os.path.join(tmp, "driver.py")
            with io.open(drv, "w", encoding="utf-8") as f:
                f.write(DRIVER)
            lock = os.path.join(d, "csv_cache", "transfers_hourly.lock")
            env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")

            def spawn(tag, secs, mode):
                p = subprocess.Popen([sys.executable, drv, target, d, str(secs), mode, tag], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env=env)
                KIDS.append(p)
                return p

            def rd(tag):
                p = os.path.join(d, "log_%s.txt" % tag)
                return io.open(p, encoding="utf-8").read() if os.path.exists(p) else ""

            def wait_lock(sec=20):
                t0 = time.time()
                while time.time() - t0 < sec:
                    if os.path.exists(lock):
                        return True
                    time.sleep(0.1)
                return False

            a = spawn("A", 90, "main")   # 做到看見 stop_A 才收（最多 90 秒）：機器忙的時候 B 起得慢，不能靠「A 睡幾秒」賭時間
            ck(wait_lock(), "A 開始後鎖出現")
            b = spawn("B", 1, "site")
            rb = b.wait(60)
            lb = rd("B")
            ck(rb == 0 and "[site] 跳過：上一班還在跑" in lb and ("pid %d" % a.pid) in lb, "B（A 還在做事）⇒ 跳過，原因指名 A 的 pid（B 的日誌：%s）" % lb.strip()[-90:])
            ck("working" not in lb, "B 沒有做事")
            ck(a.poll() is None, "B 收工時 A 還在跑（不是 A 先結束才放行）")
            io.open(os.path.join(d, "stop_A"), "w").close()
            ra = a.wait(60)
            ck(ra == 0 and "[main] 結束" in rd("A") and not os.path.exists(lock), "A 正常結束、鎖不在")
            c = spawn("C", 0.2, "main")
            rc = c.wait(60)
            ck(rc == 0 and "working" in rd("C") and "跳過" not in rd("C"), "C（A 收尾後）⇒ 照跑")
            a2 = spawn("A2", 90, "main")
            ck(wait_lock(), "A2 開始後鎖出現")
            a2.kill()
            a2.wait()
            ck(os.path.exists(lock), "A2 被硬砍 ⇒ finally 沒跑、鎖留著")
            b2 = spawn("B2", 0.2, "main")
            rb2 = b2.wait(60)
            ck(rb2 == 0 and "working" in rd("B2") and "殘留" in rd("B2") and "跳過" not in rd("B2"), "B2 ⇒ 判成殘留、照跑（日誌：%s）" % rd("B2").strip()[-120:].replace("\n", "｜"))
            ck(not os.path.exists(lock), "B2 收尾後鎖不在")
            errs = [(p.stderr.read() or b"").decode("utf-8", "replace").strip()[-200:] for p in (a, b, c, b2)]
            ck(not any(errs), "子程序都沒有 stderr%s" % ("（" + "｜".join(e for e in errs if e) + "）" if any(errs) else ""))

        case("[1] 沒有鎖", c1)
        case("[2] 鎖的主人真的活著", c2)
        case("[3] 主人已經死了（殘留的鎖）", c3)
        case("[4] pid 活著、建立時間對不上（pid 被重用）", c4)
        case("[5] 過期與邊界", c5)
        case("[6] 鎖檔看不懂", c6)
        case("[7] 班中丟例外", c7)
        case("[8] 跑到一半鎖被別班接手", c8)
        case("[9] skip_reason 說跳過", c9)
        case("[10] 鎖檔寫不進去", c10)
        case("[11] 連跑三班", c11)
        case("[12] :40 班升級成整套 main", c12)
        case("[13] _proc_start 對真的程序", c13)
        case("[14] 真的兩個程序", c14)
    finally:
        for p in KIDS:
            try:
                if p.poll() is None:
                    p.kill()
                p.wait(10)
                if p.stderr:
                    p.stderr.close()
            except Exception:
                pass
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)
    print("[15] 正本")
    after = real_state()
    mine = {os.getpid()} | {p.pid for p in KIDS}
    try:
        owner = json.loads(after[0].decode("utf-8")).get("pid") if after[0] else None
    except Exception:
        owner = "看不懂"
    ck(owner not in mine and owner != "看不懂", "正本的鎖不是這份測試留下的（現在的主人：%r）" % (owner,))
    ck(before[1] == after[1] == 0, "transfers_hourly_log.txt 正本沒有多出假步驟的行（前 %s／後 %s）" % (before[1], after[1]))
    print("\n結果：✓ %d／✗ %d" % (OK[0], NG[0]))
    sys.exit(1 if NG[0] else 0)


if __name__ == "__main__":
    main()
