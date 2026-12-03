# -*- coding: utf-8 -*-
"""transfers_board.py 的 IN 名單切批（_batches／IN_BATCH／IN_MAXENC）。
2026-12-03 精進迴圈 #4155：Players 表「頁名 IN (…)」的五個呼叫點從每批 40 改成每批 120（一班少打約 19 個 Leaguepedia 查詢）。
這支鎖住：①切批不丟不重、順序不變 ②每批個數與「做成 URL 之後的長度」都有上限（兩條上限各有一個會咬的對照）
③上限不能悄悄調大（120 個／2400 是實際向 fandom 問過的範圍）④只有「頁名 IN」的呼叫點用 _batches——
「Players.ID IN …」同 ID 多人、下游要數「剛好一位」，批次一變結果可能跟著變，維持 40。

不連網、不讀寫任何資料檔（只 import 模組、讀它的原始碼）。
用法：python scripts/transfers_board_in_batch_test.py [要測的 transfers_board.py 路徑，預設同資料夾那一份]"""
import importlib.util
import io
import math
import os
import re
import sys
import urllib.parse

if (getattr(sys.stdout, "encoding", "") or "").lower().replace("-", "") != "utf8":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
SRC = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "transfers_board.py")
spec = importlib.util.spec_from_file_location("tb_under_test", SRC)
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)

OK = 0
BAD = []


def ck(cond, msg):
    global OK
    if cond:
        OK += 1
    else:
        BAD.append(msg)
        print("  ✗ " + msg)


def enc(part):
    return len(urllib.parse.quote_plus(M._in(part)))


def main():
    # ── ① 一般名單：439 個頁名（跟 2026-12-03 那一班的退役查詢同量級），有消歧義括號的也有 ──
    names = sorted(["Player%03d" % i for i in range(300)] + ["Hoya (Yoon Yong-ho) %03d" % i for i in range(139)])
    bs = list(M._batches(names))
    ck([n for b in bs for n in b] == names, "切批之後接回去要等於原名單（不丟、不重、順序不變）")
    ck(all(0 < len(b) <= M.IN_BATCH for b in bs), f"每批 1～{M.IN_BATCH} 個，實得 {[len(b) for b in bs]}")
    ck(all(enc(b) <= M.IN_MAXENC for b in bs), f"每批編碼後 ≤ {M.IN_MAXENC}，實得 {[enc(b) for b in bs]}")
    ck(len(bs) < math.ceil(len(names) / 40), f"批數要比每批 40 個少（{len(bs)} 對 {math.ceil(len(names) / 40)}）——不然這次改動等於沒做")
    short = ["P%03d" % i for i in range(439)]
    ck([len(b) for b in M._batches(short)] == [120, 120, 120, 79], f"短名字只受個數上限管：439 個 ⇒ 120／120／120／79，實得 {[len(b) for b in M._batches(short)]}")
    # ── ② 個數上限會咬（對照：指定 n=40 就回到舊的切法）──
    ck([len(b) for b in M._batches(short, n=40)] == [40] * 10 + [39], "n=40 ⇒ 十批 40 個＋一批 39 個")
    ck(list(M._batches(short[:120])) == [short[:120]] and [len(b) for b in M._batches(short[:121])] == [120, 1], "剛好 120 個是一批、121 個是 120＋1")
    # ── ③ 長度上限會咬：中文名編碼後一個字 9 個字元，120 個絕對塞不進 2400 ──
    cjk = ["選手名字很長的那一位%03d" % i for i in range(200)]
    bc = list(M._batches(cjk))
    ck([n for b in bc for n in b] == cjk, "中文名：接回去等於原名單")
    ck(all(enc(b) <= M.IN_MAXENC for b in bc), f"中文名：每批編碼後 ≤ {M.IN_MAXENC}，實得最大 {max(enc(b) for b in bc)}")
    ck(max(len(b) for b in bc) < M.IN_BATCH, f"中文名：每批個數要被長度上限壓到 {M.IN_BATCH} 以下，實得最大 {max(len(b) for b in bc)}（＝長度上限真的有在管）")
    ck(enc(cjk[:M.IN_BATCH]) > M.IN_MAXENC, "對照：同一份中文名不切、直接取 120 個會超過長度上限（上一條不是白過）")
    tight = list(M._batches(short, maxenc=200))
    ck(all(enc(b) <= 200 for b in tight) and [n for b in tight for n in b] == short and len(tight) > 4, "maxenc=200 ⇒ 批數變多、每批 ≤ 200、內容不變")
    # ── ④ 邊界：空名單、單一名字就超長、名字裡有引號 ──
    ck(list(M._batches([])) == [], "空名單 ⇒ 一批都沒有（不會送出 IN () 這種查詢）")
    huge = "很" * 400
    bh = list(M._batches(["a", huge, "b"]))
    ck(bh == [["a"], [huge], ["b"]], f"單一名字就超長 ⇒ 自己一批，不丟、也不拖累前後，實得批數 {len(bh)}")
    q = ['Nick "The" Name %d' % i for i in range(130)]
    bq = list(M._batches(q))
    ck([n for b in bq for n in b] == q and all(enc(b) <= M.IN_MAXENC and len(b) <= M.IN_BATCH for b in bq), "名字裡有雙引號（_in 會加反斜線）：兩條上限照樣守住")
    ck(list(M._batches(iter(short))) == list(M._batches(short)), "傳產生器進來也一樣")
    # ── ⑤ 上限不能悄悄調大：120 個／2400 是 2026-12-03 實際向 fandom 問過的範圍，要調大先重做實測 ──
    ck(M.IN_BATCH <= 120, f"IN_BATCH={M.IN_BATCH} 超過實測過的 120")
    ck(M.IN_MAXENC <= 2400, f"IN_MAXENC={M.IN_MAXENC} 超過實測過的 2400")
    ck(M.IN_BATCH > 40, f"IN_BATCH={M.IN_BATCH} 沒有比舊的 40 大")
    # ── ⑥ 原始碼：用 _batches 的只能是「Players.OverviewPage IN」；Players.ID IN／Tenures／RosterChanges 維持原樣 ──
    src = io.open(SRC, encoding="utf-8").read()
    loops = [m.start() for m in re.finditer(r"for part_ in _batches\(", src)]
    ck(len(loops) == 5, f"用 _batches 的迴圈應該是 5 個，實得 {len(loops)}")
    for p in loops:
        seg = src[p:p + 420]
        w = re.search(r'"where": "([A-Za-z.]+) IN " \+ _in\(part_\)', seg)
        ck(bool(w) and w.group(1) == "Players.OverviewPage" and '"tables": "Players"' in seg,
           f"第 {src.count(chr(10), 0, p) + 1} 行的 _batches 迴圈要是 Players 表的「Players.OverviewPage IN」，實得 {w.group(1) if w else '找不到 where'}")
    ck(len(re.findall(r"_in\(part_\)", src)) == 5, "_in(part_) 只出現在那 5 個迴圈裡")
    idq = re.findall(r'"Players\.ID IN " \+ _in\((\w+)\[i:i \+ 40\]\)', src)
    ck(len(idq) == 2, f"「Players.ID IN」兩個呼叫點維持每批 40（同 ID 多人、數剛好一位），實得 {len(idq)} 個")
    ck(len(re.findall(r'"Tenures\.Player IN " \+ _in\(\w+\[i:i \+ 40\]\)', src)) == 3, "「Tenures.Player IN」三個呼叫點維持每批 40（還沒做對照）")
    print(f"transfers_board_in_batch_test：{OK} 過、{len(BAD)} 不過（測的是 {os.path.relpath(SRC, os.path.dirname(HERE))}）")
    return 1 if BAD else 0


if __name__ == "__main__":
    sys.exit(main())
