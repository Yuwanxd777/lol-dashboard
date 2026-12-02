# -*- coding: utf-8 -*-
"""soloq_key_server.py（儀表板「🔄 更新積分」「🔑 添加API」的本機服務）起子程序時的編碼沙盒測試。

病（2026-12-02 精進迴圈 #4132）：這支服務不經 update.bat／run_update.py，環境裡沒有 PYTHONUTF8；
它用 stdout=PIPE 起 fetch_soloq*.py，系統字碼頁是 950 時子程序一印 ✅／⏱／♻ 就 UnicodeEncodeError、exit 1。

做法：
- 把被測檔複製到 <tmp>/scripts/soloq_key_server.py，旁邊放 7 支假的子腳本（同名）。
  假腳本先把自己看到的環境寫成 marker（utf8_mode／stdout 編碼／open() 預設編碼／cwd／argv／有沒有金鑰），
  再印一行含 ✅ ✓ ⏱ ♻ ⏭ 的字（真腳本死的就是這些字元），印成功才寫第二個 marker。
- 用子程序 import 沙盒裡那份、直接叫 run_refresh()／run_update()（不起 HTTP 服務、不佔 8177），
  起子程序時把環境裡的 PYTHON* 全拿掉（＝ lolsoloq:// 由登錄檔起、或雙擊 .bat 的環境）。
- 沒 marker＝沒起；cwd 不在沙盒＝漏接；驅動程式在叫被測函式之前先確認 HERE／ROOT 都在沙盒裡，否則不跑。
- 真實的 soloq.js／riot_key.local.json／soloq_played.json／update_log.txt 前後 mtime＋大小不變。

用法：
    PYTHONUTF8=1 python scripts/soloq_key_server_utf8_test.py            # 測現在這份
    PYTHONUTF8=1 python scripts/soloq_key_server_utf8_test.py 某路徑.py  # 測別的版本（對照用）
內建對照組：git show <修之前的 commit>:scripts/soloq_key_server.py 跑同一套 ⇒ 子程序 utf8_mode 必須是 0
（這條在任何字碼頁的機器上都分得出新舊）；系統字碼頁不是 UTF-8 時還要重現 UnicodeEncodeError。
"""
import json, locale, os, shutil, subprocess, sys, tempfile

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
REAL = os.path.join(HERE, "soloq_key_server.py")
OLD_COMMIT = "ee1a142e"   # 修之前最後一版
CHILDREN = ["fetch_soloq.py", "fetch_soloq_auto.py", "fetch_soloq_update.py", "fetch_soloq_year.py",
            "clean_soloq_matches.py", "build_soloq_index.py", "build_soloq_builds.py"]
REFRESH_ORDER = [("fetch_soloq_auto.py", []),
                 ("fetch_soloq_update.py", ["--changed", "--no-rebuild", "--batch"]),
                 ("fetch_soloq_year.py", ["--missing", "--no-rebuild"]),
                 ("clean_soloq_matches.py", ["--apply"]),
                 ("build_soloq_index.py", []),
                 ("build_soloq_builds.py", [])]
GUARDED = [os.path.join(ROOT, "soloq.js"), os.path.join(HERE, "riot_key.local.json"),
           os.path.join(HERE, "soloq_played.json"), os.path.join(ROOT, "update_log.txt"),
           os.path.join(HERE, "soloq_key_server.log")]

FAKE_CHILD = '''# -*- coding: utf-8 -*-
import json, locale, os, sys, time
here = os.path.dirname(os.path.abspath(__file__)); root = os.path.dirname(here)
name = os.path.basename(__file__)
mk = os.path.join(root, "markers"); os.makedirs(mk, exist_ok=True)
seq = len([f for f in os.listdir(mk) if f.endswith(".json")])
info = {"name": name, "seq": seq, "argv": sys.argv[1:], "cwd": os.getcwd(),
        "utf8_mode": sys.flags.utf8_mode, "stdout_enc": (sys.stdout.encoding or "").lower(),
        "open_enc": locale.getpreferredencoding(False).lower(),
        "has_key": bool(os.environ.get("RIOT_API_KEY")),
        "key_is_sandbox": os.environ.get("RIOT_API_KEY") == "RGAPI-00000000-0000-0000-0000-sandbox00000"}
with open(os.path.join(mk, name + ".json"), "w", encoding="utf-8") as f:
    json.dump(info, f)
print("\\u2705 \\u2713 \\u23f1 \\u267b \\u23ed 沙盒子程序 " + name)   # 真腳本死的就是這幾個字元
sys.stdout.flush()
with open(os.path.join(mk, name + ".printed"), "w", encoding="utf-8") as f:
    f.write("ok")
if name == "fetch_soloq.py":      # run_update() 要看到 soloq.js 被寫過才算成功
    with open(os.path.join(os.getcwd(), "soloq.js"), "w", encoding="utf-8") as f:
        f.write("// sandbox %f" % time.time())
rcf = os.path.join(here, "rc_" + name + ".txt")
sys.exit(int(open(rcf, encoding="utf-8").read().strip()) if os.path.exists(rcf) else 0)
'''

DRIVER = '''# -*- coding: utf-8 -*-
import json, os, sys
sb = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(sb, "scripts"))
import soloq_key_server as m
def inside(p):
    return os.path.normcase(os.path.abspath(p)).startswith(os.path.normcase(sb) + os.sep)
if not (inside(m.HERE) and inside(m.ROOT + os.sep + "x")):
    sys.stderr.write("LEAK: HERE/ROOT not in sandbox\\n"); sys.exit(9)
mode = sys.argv[1]
if mode == "refresh":
    m.run_refresh()
elif mode == "update":
    m.run_update("RGAPI-00000000-0000-0000-0000-sandbox00000")
sys.stdout.flush()
with open(os.path.join(sb, "result.json"), "w", encoding="utf-8") as f:
    json.dump({"ST": m.ST, "HERE": m.HERE, "ROOT": m.ROOT, "env_utf8": os.environ.get("PYTHONUTF8")}, f)
'''

PASS = FAIL = 0


def ck(cond, msg):
    global PASS, FAIL
    if cond:
        PASS += 1; print("  ✓ " + msg)
    else:
        FAIL += 1; print("  ✗ " + msg)
    return cond


def stat(p):
    return (os.path.getmtime(p), os.path.getsize(p)) if os.path.exists(p) else None


def make_sandbox(target_src, rc=None):
    sb = tempfile.mkdtemp(prefix="sqks_utf8_")
    os.makedirs(os.path.join(sb, "scripts"))
    shutil.copyfile(target_src, os.path.join(sb, "scripts", "soloq_key_server.py"))
    for c in CHILDREN:
        with open(os.path.join(sb, "scripts", c), "w", encoding="utf-8") as f:
            f.write(FAKE_CHILD)
    for name, code in (rc or {}).items():
        with open(os.path.join(sb, "scripts", "rc_" + name + ".txt"), "w", encoding="utf-8") as f:
            f.write(str(code))
    with open(os.path.join(sb, "driver.py"), "w", encoding="utf-8") as f:
        f.write(DRIVER)
    return sb


def run(sb, mode, extra_env=None):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PYTHON")}   # 登錄檔／雙擊 .bat 起的環境
    env.pop("RIOT_API_KEY", None)
    env.update(extra_env or {})
    r = subprocess.run([sys.executable, os.path.join(sb, "driver.py"), mode], cwd=sb, env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    out = r.stdout.decode("utf-8", "replace")
    res = None
    rp = os.path.join(sb, "result.json")
    if os.path.exists(rp):
        res = json.load(open(rp, encoding="utf-8"))
    marks = {}
    mk = os.path.join(sb, "markers")
    if os.path.isdir(mk):
        for f in os.listdir(mk):
            if f.endswith(".json"):
                d = json.load(open(os.path.join(mk, f), encoding="utf-8"))
                d["printed"] = os.path.exists(os.path.join(mk, d["name"] + ".printed"))
                marks[d["name"]] = d
    return r.returncode, out, res, marks


def in_sb(sb, p):
    return os.path.normcase(os.path.realpath(p)) == os.path.normcase(os.path.realpath(sb))


def suite(target, label):
    print("== 被測：%s ==" % label)
    # ── A：🔄 更新積分，六步全過 ──
    sb = make_sandbox(target)
    try:
        rc, out, res, marks = run(sb, "refresh")
        print(" A. run_refresh（環境沒有任何 PYTHON*）")
        ck(rc == 0 and res is not None, "驅動程式跑完（rc=%s）" % rc)
        ck(res is not None and in_sb(os.path.join(sb, "scripts"), res["HERE"]) and in_sb(sb, res["ROOT"]), "模組的 HERE／ROOT 都在沙盒裡")
        ck(len(marks) == 6 and "fetch_soloq.py" not in marks, "起了 6 支（不含 fetch_soloq.py；實際 %d）" % len(marks))
        order = [n for n, _ in sorted(((n, d["seq"]) for n, d in marks.items()), key=lambda x: x[1])]
        ck(order == [n for n, _ in REFRESH_ORDER], "順序＝牌位→逐場→補新人→對帳→索引→出裝")
        for name, argv in REFRESH_ORDER:
            d = marks.get(name) or {}
            ck(d.get("argv") == argv, "%s 參數 %s" % (name, argv))
            ck(d.get("utf8_mode") == 1, "%s 子程序 utf8_mode=1（實際 %s）" % (name, d.get("utf8_mode")))
            ck(d.get("stdout_enc") in ("utf-8", "utf8"), "%s stdout 編碼 utf-8（實際 %s）" % (name, d.get("stdout_enc")))
            ck(d.get("open_enc") in ("utf-8", "utf8"), "%s open() 預設編碼 utf-8（實際 %s）" % (name, d.get("open_enc")))
            ck(d.get("printed") is True, "%s 印得出 ✅ ✓ ⏱ ♻ ⏭" % name)
            ck(in_sb(sb, d.get("cwd", "")), "%s 的 cwd 在沙盒" % name)
            ck(d.get("has_key") is False, "%s 沒有拿到金鑰環境變數" % name)
        log = (res or {}).get("ST", {}).get("log", "")
        ck((res or {}).get("ST", {}).get("ok") is True, "ST.ok＝True")
        ck("UnicodeEncodeError" not in log and "Traceback" not in log, "彈窗日誌沒有 UnicodeEncodeError／Traceback")
        ck(log.count("✅ ✓ ⏱ ♻ ⏭") == 6, "彈窗日誌裡六行符號原樣收到（%d）" % log.count("✅ ✓ ⏱ ♻ ⏭"))
        ck("exit" not in log, "彈窗日誌沒有「⚠ … exit N」")
        ck((res or {}).get("ST", {}).get("busy") is False and (res or {}).get("ST", {}).get("done") is True, "busy=False／done=True")
    finally:
        shutil.rmtree(sb, ignore_errors=True)

    # ── B：其中一步真的失敗（exit 3）⇒ ok=False、後面照跑（不是「永遠綠」）──
    sb = make_sandbox(target, rc={"fetch_soloq_update.py": 3})
    try:
        rc, out, res, marks = run(sb, "refresh")
        print(" B. run_refresh，逐場那步 exit 3")
        log = (res or {}).get("ST", {}).get("log", "")
        ck((res or {}).get("ST", {}).get("ok") is False, "ST.ok＝False")
        ck("逐場（只抓有動的） exit 3" in log, "日誌有「⚠ 逐場（只抓有動的） exit 3」")
        ck(log.count(" exit ") == 1, "只有那一步被標失敗（%d）" % log.count(" exit "))
        ck(len(marks) == 6 and all(d["printed"] for d in marks.values()), "六支都有起、都印得出來")
    finally:
        shutil.rmtree(sb, ignore_errors=True)

    # ── C：🔑 添加API（run_update(key)）──
    sb = make_sandbox(target)
    try:
        rc, out, res, marks = run(sb, "update")
        print(" C. run_update(key)")
        d = marks.get("fetch_soloq.py") or {}
        ck(list(marks) == ["fetch_soloq.py"], "只起 fetch_soloq.py（實際 %s）" % sorted(marks))
        ck(d.get("utf8_mode") == 1, "子程序 utf8_mode=1（實際 %s）" % d.get("utf8_mode"))
        ck(d.get("printed") is True, "印得出 ✅ ✓ ⏱ ♻ ⏭")
        ck(d.get("key_is_sandbox") is True, "金鑰經環境變數傳到（沙盒假金鑰）")
        ck(in_sb(sb, d.get("cwd", "")), "cwd 在沙盒")
        ck((res or {}).get("ST", {}).get("ok") is True, "ST.ok＝True")
        ck(os.path.exists(os.path.join(sb, "soloq.js")), "soloq.js 寫在沙盒")
        ck("RGAPI" not in out and "RGAPI" not in (res or {}).get("ST", {}).get("log", ""), "金鑰沒有出現在輸出／日誌")
    finally:
        shutil.rmtree(sb, ignore_errors=True)

    # ── D：外面明講 PYTHONUTF8=0 也一樣（寫死，不看誰起的）──
    sb = make_sandbox(target)
    try:
        rc, out, res, marks = run(sb, "refresh", {"PYTHONUTF8": "0"})
        print(" D. run_refresh，外層環境 PYTHONUTF8=0")
        ck(len(marks) == 6 and all(d.get("utf8_mode") == 1 for d in marks.values()), "六支子程序仍是 utf8_mode=1")
        ck((res or {}).get("ST", {}).get("ok") is True, "ST.ok＝True")
    finally:
        shutil.rmtree(sb, ignore_errors=True)


def control():
    """修之前的版本跑同一個 A 劇本：子程序 utf8_mode 一定是 0；系統字碼頁不是 UTF-8 時還要死在 UnicodeEncodeError。"""
    global PASS, FAIL
    print("== 對照組：%s 的 soloq_key_server.py ==" % OLD_COMMIT)
    try:
        src = subprocess.run(["git", "show", OLD_COMMIT + ":scripts/soloq_key_server.py"], cwd=ROOT,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
    except Exception as e:
        print("  （跳過：git 起不來 %s）" % e); return
    if src.returncode != 0 or b"REFRESH_STEPS" not in src.stdout:
        print("  （跳過：拿不到 %s 的舊版——倉庫瘦身後歷史會不見，屬正常）" % OLD_COMMIT); return
    tmpd = tempfile.mkdtemp(prefix="sqks_old_")
    try:
        oldp = os.path.join(tmpd, "old_soloq_key_server.py")
        with open(oldp, "wb") as f:
            f.write(src.stdout)
        sb = make_sandbox(oldp)
        try:
            rc, out, res, marks = run(sb, "refresh")
            ck(len(marks) == 6 and all(d.get("utf8_mode") == 0 for d in marks.values()), "舊版：六支子程序 utf8_mode=0（測得出新舊）")
            acp = locale.getpreferredencoding(False).lower() if not sys.flags.utf8_mode else None
            probe = subprocess.run([sys.executable, "-c", "import locale;print(locale.getpreferredencoding(False))"],
                                   env={k: v for k, v in os.environ.items() if not k.upper().startswith("PYTHON")},
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=30).stdout.decode("ascii", "replace").strip().lower()
            log = (res or {}).get("ST", {}).get("log", "")
            if probe in ("utf-8", "utf8", "cp65001"):
                print("  （這台機器的系統字碼頁是 UTF-8（%s）⇒ 舊版不會崩，行為面的對照略過）" % probe)
            else:
                ck((res or {}).get("ST", {}).get("ok") is False, "舊版（系統字碼頁 %s）：ST.ok＝False" % probe)
                ck("UnicodeEncodeError" in log, "舊版：彈窗日誌有 UnicodeEncodeError（重現）")
                ck(not any(d.get("printed") for d in marks.values()), "舊版：沒有一支印得出符號")
        finally:
            shutil.rmtree(sb, ignore_errors=True)
    finally:
        shutil.rmtree(tmpd, ignore_errors=True)


def main():
    target = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else REAL
    before = {p: stat(p) for p in GUARDED}
    suite(target, os.path.relpath(target, ROOT) if target.startswith(ROOT) else target)
    if target == REAL:
        control()
    print("== 真實檔案沒被碰 ==")
    for p in GUARDED:
        ck(stat(p) == before[p], os.path.relpath(p, ROOT) + (" 不變" if before[p] else " 仍不存在"))
    print("\n結果：%d／%d" % (PASS, PASS + FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
