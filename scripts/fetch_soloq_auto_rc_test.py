# -*- coding: utf-8 -*-
"""fetch_soloq_auto 的離開碼（2026-12-02 精進迴圈 #4131）的沙盒測試。

為什麼有這支：12-02 22:00 那班 fetch_soloq.py 死在 cp950（exit 1，牌位整班沒更新），
外層 fetch_soloq_auto 卻一律 sys.exit(0) ⇒ run_update 記「exit 0」、健檢的非零清單少一條。
現在的規則：跳過（沒金鑰／過期／金鑰檔壞）＝0；真的起了 fetch_soloq.py＝它的離開碼。

沙盒手法：fetch_soloq_auto.py 的每一條路徑（金鑰檔、要起的 fetch_soloq.py、cwd）都從 __file__ 推出來，
所以把它**複製**到暫存的 <tmp>/scripts/ 底下，旁邊放一支假的 fetch_soloq.py，用子程序跑，量真正的離開碼。
假的那支會把「我被叫到了、cwd 在哪、拿到什麼金鑰」寫成 marker——
  ‧ 沒有 marker ＝ 根本沒起（跳過那幾條要的就是這個）
  ‧ marker 的 cwd 不在沙盒 ＝ 漏接，立刻紅
真實的 scripts/riot_key.local.json 與 soloq.js 前後量 mtime／大小，一個位元組都不准動。

用法：python scripts/fetch_soloq_auto_rc_test.py [被測檔路徑]
  不帶參數＝測 scripts/fetch_soloq_auto.py；帶路徑＝測那一份（看舊版會不會紅用）。
  對照組（釘 commit aa93a4c6＝改之前的版本）內建在最後一段：舊版在「裡面 exit 1」那條一定回 0。
"""
import io, os, sys, json, time, shutil, tempfile, subprocess

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
TARGET = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(HERE, "fetch_soloq_auto.py")
OLDREV = "aa93a4c6"     # 改之前最後一筆 commit（釘 commit、不釘 HEAD）

REAL = [os.path.join(HERE, "riot_key.local.json"), os.path.join(ROOT, "soloq.js"),
        os.path.join(HERE, "soloq_played.json")]


def snap():
    out = []
    for p in REAL:
        try:
            st = os.stat(p); out.append((p, st.st_mtime_ns, st.st_size))
        except OSError:
            out.append((p, None, None))
    return out


FAKE = '''# -*- coding: utf-8 -*-
import os, sys, json
here = os.path.dirname(os.path.abspath(__file__))
json.dump({"cwd": os.getcwd(), "key": os.environ.get("RIOT_API_KEY", ""), "argv": sys.argv[1:]},
          open(os.path.join(here, "_marker.json"), "w", encoding="utf-8"))
mode = open(os.path.join(here, "_mode.txt"), encoding="utf-8").read().strip()
if mode == "raise":
    raise UnicodeEncodeError("cp950", "x", 0, 1, "illegal multibyte sequence")
sys.exit(int(mode))
'''

RES = []


def check(name, cond, detail=""):
    RES.append(bool(cond))
    print("  %s %s%s" % ("✓" if cond else "✗", name, ("  ← " + detail) if (detail and not cond) else ""))


def run_case(src, key, mode, fake=True):
    """key: None＝沒有金鑰檔；str＝原樣寫進去（測壞檔）；dict＝json。回傳 (rc, stdout, marker 或 None, 沙盒根)。"""
    tmp = tempfile.mkdtemp(prefix="fsa_rc_")
    sc = os.path.join(tmp, "scripts"); os.makedirs(sc)
    shutil.copyfile(src, os.path.join(sc, "fetch_soloq_auto.py"))
    if fake:
        io.open(os.path.join(sc, "fetch_soloq.py"), "w", encoding="utf-8").write(FAKE)
        io.open(os.path.join(sc, "_mode.txt"), "w", encoding="utf-8").write(str(mode))
    if key is not None:
        io.open(os.path.join(sc, "riot_key.local.json"), "w", encoding="utf-8").write(
            key if isinstance(key, str) else json.dumps(key))
    env = {k: v for k, v in os.environ.items() if k != "RIOT_API_KEY"}
    env["PYTHONUTF8"] = "1"
    p = subprocess.run([sys.executable, os.path.join(sc, "fetch_soloq_auto.py")], cwd=tmp, env=env,
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    mk = None
    mp = os.path.join(sc, "_marker.json")
    if os.path.exists(mp):
        mk = json.load(io.open(mp, encoding="utf-8"))
    return p.returncode, (p.stdout or "") + (p.stderr or ""), mk, tmp


def same_dir(a, b):
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


NOW = time.time()
FRESH = {"key": "RGAPI-sandbox-0000", "saved": NOW - 3600}
STALE = {"key": "RGAPI-sandbox-0000", "saved": NOW - 30 * 3600}
PERM = {"key": "RGAPI-sandbox-perm", "saved": NOW - 90 * 86400, "permanent": True}
TMPS = []

before = snap()
print("被測：%s" % TARGET)

print("【跳過＝exit 0，而且根本不起 fetch_soloq.py】")
for label, key in (("沒有金鑰檔", None), ("dev 金鑰 30 小時前存的", STALE),
                   ("金鑰檔不是 JSON", "{not json"), ("金鑰不是 RGAPI- 開頭", {"key": "abc", "saved": NOW})):
    rc, out, mk, tmp = run_case(TARGET, key, 1)      # 假的那支設成會 exit 1：要是被起了，離開碼會露餡
    TMPS.append(tmp)
    check("%s → exit 0" % label, rc == 0, "rc=%r" % rc)
    check("%s → 印了「跳過」" % label, "跳過" in out, out[-200:])
    check("%s → 沒有起 fetch_soloq.py" % label, mk is None, "marker=%r" % mk)

print("【起了 fetch_soloq.py＝照它的離開碼】")
for label, key, mode, want in (("新鮮金鑰、裡面 exit 0", FRESH, 0, 0),
                               ("長期金鑰（90 天前存）、裡面 exit 0", PERM, 0, 0),
                               ("裡面 exit 1", FRESH, 1, 1),
                               ("裡面 exit 3", FRESH, 3, 3),
                               ("裡面丟例外（12-02 22:00 那班的長相）", FRESH, "raise", 1)):
    rc, out, mk, tmp = run_case(TARGET, key, mode)
    TMPS.append(tmp)
    check("%s → exit %d" % (label, want), rc == want, "rc=%r\n%s" % (rc, out[-300:]))
    check("%s → 真的起了，而且 cwd 在沙盒" % label, mk is not None and same_dir(mk["cwd"], tmp), "marker=%r" % mk)
    check("%s → 金鑰用環境變數傳進去" % label, mk is not None and mk["key"] == key["key"], "marker=%r" % mk)
    if want:
        check("%s → 日誌有「失敗」字樣、沒有「結束（exit 0）」" % label,
              "失敗" in out and "結束（exit 0）" not in out, out[-300:])
    else:
        check("%s → 日誌是「結束（exit 0）」、沒有「失敗」" % label,
              "結束（exit 0）" in out and "失敗" not in out, out[-300:])

print("【要起的檔不存在＝非零（python 自己回 2），不是 0】")
rc, out, mk, tmp = run_case(TARGET, FRESH, 0, fake=False)
TMPS.append(tmp)
check("沒有 fetch_soloq.py → 非零", rc != 0, "rc=%r" % rc)
check("沒有 fetch_soloq.py → 離開碼在 1~255", 0 < rc <= 255, "rc=%r" % rc)

print("【對照組：改之前的版本（%s）在「裡面 exit 1」那條一定回 0——這套測試看得見那個病】" % OLDREV)
gs = subprocess.run(["git", "show", "%s:scripts/fetch_soloq_auto.py" % OLDREV], cwd=ROOT, capture_output=True)
if gs.returncode != 0 or not gs.stdout:
    check("拿得到 %s 那一版" % OLDREV, False, (gs.stderr or b"").decode("utf-8", "replace")[-200:])
else:
    od = tempfile.mkdtemp(prefix="fsa_old_"); TMPS.append(od)
    op = os.path.join(od, "fetch_soloq_auto.py"); io.open(op, "wb").write(gs.stdout)
    rc, out, mk, tmp = run_case(op, FRESH, 1)
    TMPS.append(tmp)
    check("舊版：裡面 exit 1、而且真的起了 → 外層卻回 0", rc == 0 and mk is not None, "rc=%r marker=%r" % (rc, mk))
    rc, out, mk, tmp = run_case(op, None, 1)
    TMPS.append(tmp)
    check("舊版：沒有金鑰檔 → 0（這條新舊一樣，不是整支都紅）", rc == 0 and mk is None, "rc=%r" % rc)

print("【沙盒有沒有漏】")
after = snap()
check("真實的 riot_key.local.json／soloq.js／soloq_played.json 一個位元組都沒動", before == after,
      "before=%r after=%r" % (before, after))

for t in TMPS:
    shutil.rmtree(t, ignore_errors=True)

n_ok, n = sum(RES), len(RES)
print("\n%d／%d 條通過%s" % (n_ok, n, "" if n_ok == n else "  ✗ 有 %d 條沒過" % (n - n_ok)))
sys.exit(0 if n_ok == n else 1)
