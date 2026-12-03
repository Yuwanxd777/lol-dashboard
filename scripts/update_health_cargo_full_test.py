# -*- coding: utf-8 -*-
"""update_health.cargo_full_problems 的回歸測試（2026-12-03 精進迴圈 #4160）。

fetch_transfers 的 Cargo 那行自 f6b59ad6 起印「Cargo 快取：命中 N、實際查詢 M、回滿上限 K 個」，
前面逐行列「  回滿上限的查詢：表｜limit N｜where…」。健檢要把 K 讀出來：K>0 列提醒＋明細（不進結論）。

每組都有正控制：K 改成 >0 時一定要翻成提醒、明細要帶得出來；舊格式不可誤判成 ✓ 0。
另跑一次 main()（日誌接管成沙盒檔、--no-save／--no-lag／--no-live／--no-soloqfresh），
確認那一行真的印在健檢輸出裡、結論不因提醒而變紅。
用法：python scripts\\update_health_cargo_full_test.py    （exit 0＝全過）
"""
import contextlib
import io
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import update_health as uh          # noqa: E402

FAIL = []
N = [0]


def ok(cond, label):
    N[0] += 1
    if cond:
        print("  ✓ " + label)
    else:
        FAIL.append(label)
        print("  ✗ " + label)


F = uh.cargo_full_problems

print("① 讀不到／沒有那行／舊格式")
l, d, b = F(None)
ok("讀不到日誌" in l and d == [] and b == [], "None ⇒ 讀不到日誌")
l, d, b = F("==== run_update 2026-12-03 10:00:01\nfoo\n")
ok("沒有 fetch_transfers 的 Cargo 快取那行" in l and b == [], "沒有 Cargo 行 ⇒ 明講")
l, d, b = F("x\nCargo 快取：命中 16、實際查詢 102\n")
ok("f6b59ad6 之前的版本" in l and "✓" not in l and "實際查詢 102" in l, "舊格式不可讀成 ✓ 0")

print("② K=0")
l, d, b = F("Cargo 快取：命中 27、實際查詢 67、回滿上限 0 個\n")
ok(l.startswith("Cargo 回滿上限：✓ 0 個") and "實際查詢 67" in l and d == [] and b == [], "K=0 ⇒ ✓")

print("③ K>0（正控制：同一行只把 0 改成 2 必須翻面）")
txt = ("  回滿上限的查詢：RosterChanges｜limit 5000｜Team IN ('A','B')\n"
       "  回滿上限的查詢：Players｜limit 500｜ID LIKE 'x%'\n"
       "Cargo 快取：命中 27、實際查詢 67、回滿上限 2 個\n")
l, d, b = F(txt)
ok(l.startswith("⚠ 提醒：Cargo 有 2 個查詢回滿上限"), "K=2 ⇒ 提醒")
ok(d == ["RosterChanges｜limit 5000｜Team IN ('A','B')", "Players｜limit 500｜ID LIKE 'x%'"], "明細兩行照順序帶出")
ok(b == [], "提醒級不進結論")

print("④ 多行 Cargo 取最後一行；明細只算最後那段")
txt2 = ("  回滿上限的查詢：Old｜limit 10｜a\n"
        "Cargo 快取：命中 1、實際查詢 2、回滿上限 1 個\n"
        "Cargo 快取：命中 5、實際查詢 0、回滿上限 0 個\n")
l, d, b = F(txt2)
ok("✓ 0 個" in l and d == [], "最後一行 K=0 ⇒ ✓，前一段的明細不算")
txt3 = ("Cargo 快取：命中 1、實際查詢 2、回滿上限 0 個\n"
        "  回滿上限的查詢：New｜limit 10｜b\n"
        "Cargo 快取：命中 5、實際查詢 3、回滿上限 1 個\n")
l, d, b = F(txt3)
ok("有 1 個" in l and d == ["New｜limit 10｜b"], "最後一行 K=1 ⇒ 只帶自己那段的明細")

print("⑤ 真實日誌（只讀）不丟例外")
try:
    real = io.open(uh.LOG, encoding="utf-8", errors="replace").read() if os.path.exists(uh.LOG) else ""
    l, d, b = F(real)
    ok(isinstance(l, str) and l and b == [], "真實 update_log.txt ⇒ %s" % l[:60])
except Exception as e:
    ok(False, "真實日誌丟例外：%r" % e)

print("⑥ main() 整合（日誌接管成沙盒檔）")
box = tempfile.mkdtemp(prefix="uh_cf_")
try:
    fake = os.path.join(box, "update_log.txt")
    src = io.open(uh.LOG, encoding="utf-8", errors="replace").read() if os.path.exists(uh.LOG) else ""
    io.open(fake, "w", encoding="utf-8").write(
        src + "\n  回滿上限的查詢：SandboxOnly｜limit 9｜z\nCargo 快取：命中 3、實際查詢 4、回滿上限 1 個\n")
    real_log, real_base = uh.LOG, uh.BASE
    ok(os.path.dirname(os.path.abspath(real_log)) == ROOT, "LOG 原本指在 repo（確認接管的是對的常數）")
    uh.LOG = fake
    uh.BASE = os.path.join(box, "baseline.json")      # 萬一 --no-save 失效也只會寫進沙盒
    old_argv = sys.argv
    sys.argv = ["update_health.py", "--no-save", "--no-lag", "--no-live", "--no-soloqfresh"]
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            uh.main()
    finally:
        sys.argv = old_argv
        uh.LOG, uh.BASE = real_log, real_base
    out = buf.getvalue()
    ok("⚠ 提醒：Cargo 有 1 個查詢回滿上限" in out, "健檢輸出有提醒行")
    ok("└ SandboxOnly｜limit 9｜z" in out, "明細是沙盒才有的那一條（證明讀的是接管後的日誌）")
    concl = [x for x in out.splitlines() if x.startswith("結論：")]
    ok(concl and "Cargo" not in concl[0], "結論不含 Cargo（提醒級）")
    ok(not os.path.exists(os.path.join(box, "baseline.json")), "--no-save 沒寫基準")
finally:
    shutil.rmtree(box, ignore_errors=True)

print("")
print("%d 條、失敗 %d" % (N[0], len(FAIL)))
sys.exit(1 if FAIL else 0)
