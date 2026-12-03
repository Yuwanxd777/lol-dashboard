# -*- coding: utf-8 -*-
"""fetch_transfers 句型表「X's departure is confirmed.」（離隊）的回歸測試（2026-12-03 主對話迴圈 #4146）。

背景：每小時複查員連兩輪回報——Leaguepedia 12-03 FlyQuest 那則「Gakgos' departure is confirmed.」不在
VERB／WHOLE 句型表 ⇒ 轉會消息頁顯示英文原句、kind 判成 other（新隊欄空白，其他離隊是「–」）。
11-28 Cloud9 那則第二句「Thanatos and Tactical's departures are confirmed.」是同一型（複數、's）。

素材：R 開頭兩句是 2026-12-03 09:25 那一版 transfers.js 裡的原文（真的 Leaguepedia 句子，含連結記號與路線記號）；
其餘是照同一個形狀合成的。只叫純函式 to_zh()／kind_of()，不連外、不寫檔。
每一組都有會翻面的對照：正例（要翻）旁邊放長得像但不該翻的反例，以及原有句型不能被新的一型吃掉。

用法：python scripts/fetch_transfers_departure_test.py [fetch_transfers.py 路徑]   （不給＝測正本；exit 0＝全過）
"""
import importlib.util
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
P_FT = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(HERE, "fetch_transfers.py")

OK = [0]
NG = []


def eq(got, want, label):
    if got == want:
        OK[0] += 1
    else:
        NG.append("%s：得到 %r，應為 %r" % (label, got, want))


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


R_FLY = "§TOP§‹Gakgos|Gakgos›' departure is confirmed."
R_C9 = ("§SUP§‹Vulcan_%28Philippe_Laflamme%29|Vulcan› leaves. §TOP§‹Thanatos_%28Park_Seung-gyu%29|Thanatos› and "
        "§BOT§‹Tactical|Tactical›'s departures are confirmed.")


def main():
    try:
        FT = load(P_FT, "ft_departure_under_test")
    except Exception as e:
        print("載入失敗：%s %s" % (type(e).__name__, str(e)[:200]))
        print("結果：0 過／1 失敗")
        return 1
    z, k = FT.to_zh, FT.kind_of

    # ── T：翻譯 ─────────────────────────────────────────
    eq(z(R_FLY), "§TOP§‹Gakgos|Gakgos› 確認離隊。", "T1 真實句（FlyQuest，名字 s 結尾只有一撇）")
    eq(z(R_C9), "§SUP§‹Vulcan_%28Philippe_Laflamme%29|Vulcan› 離隊。 §TOP§‹Thanatos_%28Park_Seung-gyu%29|Thanatos›、"
                "§BOT§‹Tactical|Tactical› 確認離隊。", "T2 真實句（Cloud9，兩句、複數、's）")
    # 跟「leaves」同一套名單處理（職稱、頓號、連結記號）：把動詞換掉，其餘要逐字相同
    for i, (dep, lv) in enumerate([
        ("‹Kiin|Kiin›'s departure is confirmed.", "‹Kiin|Kiin› leaves."),
        ("§MID§‹Chovy|Chovy› and §BOT§‹Ruler_%28Park_Jae-hyuk%29|Ruler›'s departures are confirmed.",
         "§MID§‹Chovy|Chovy› and §BOT§‹Ruler_%28Park_Jae-hyuk%29|Ruler› leave."),
        ("‹A|A›, ‹B|B›, and ‹C|C›'s departures are confirmed.", "‹A|A›, ‹B|B›, and ‹C|C› leave."),
        ("‹Homme|Homme› (Head Coach)'s departure is confirmed.", "‹Homme|Homme› (Head Coach) leaves."),
        ("‹Homme|Homme› (Head Coach) and ‹Sin|Sin› (Coach)'s departures are confirmed.",
         "‹Homme|Homme› (Head Coach) and ‹Sin|Sin› (Coach) leave."),
        ("‹Nisqy|Nisqy›’s departure is confirmed.", "‹Nisqy|Nisqy› leaves."),      # 彎撇號
        ("‹Zeus|Zeus›' departure is confirmed.", "‹Zeus|Zeus› leaves."),
    ]):
        want = z(lv)
        eq(want.endswith(" 離隊。"), True, "T3.%d 對照句本身要翻成離隊（%r）" % (i, want))
        eq(z(dep), want[:-len("離隊。")] + "確認離隊。", "T3.%d 名單處理跟 leaves 一致" % i)
    # 長得像但不是這一型 ⇒ 保留英文原句（不硬翻）
    for i, s in enumerate([
        "‹A|A›'s departure is not confirmed.",
        "‹A|A›'s departure is confirmed by the team.",
        "‹A|A› announces their departure.",
        "‹A|A›'s arrival is confirmed.",
        "‹A|A›'s departure is rumored.",
        "The departure is confirmed of ‹A|A›.",
    ]):
        eq(z(s), s, "T4.%d 反例保留原句" % i)
    # 原有句型不能被新的一型吃掉
    eq(z("‹A|A› leaves."), "‹A|A› 離隊。", "T5.1 leaves")
    eq(z("‹A|A› joins."), "‹A|A› 加入。", "T5.2 joins")
    eq(z("‹A|A›'s contract is extended through 2028."), "‹A|A› 的合約延長到 2028 年。", "T5.3 合約延長")
    eq(z("‹A|A› is removed from the GCD."), "‹A|A› 的合約從 GCD 移除。", "T5.4 GCD 移除")
    eq(z("‹A|A› retires."), "‹A|A› 退役。", "T5.5 retires")
    eq(z("‹B|B› joins. ‹A|A›'s departure is confirmed."), "‹B|B› 加入。 ‹A|A› 確認離隊。", "T6 加入＋確認離隊兩句")

    # ── K：kind ─────────────────────────────────────────
    eq(k("", R_FLY), "leave", "K1 真實句（FlyQuest）")
    eq(k("", R_C9), "leave", "K2 真實句（Cloud9）")
    eq(k("", "‹A|A› and ‹B|B›'s departures are confirmed."), "leave", "K3 複數")
    eq(k("", "‹B|B› joins. ‹A|A›'s departure is confirmed."), "both", "K4 加入＋確認離隊")
    eq(k("rosterchange-join", R_FLY), "both", "K5 raw 帶加入記號")
    for i, s in enumerate([
        "‹A|A› announces their departure.",
        "‹A|A›'s departure is not confirmed.",
        "‹A|A›'s departure is rumored.",
        "‹A|A›'s contract is extended.",
        "‹A|A›'s arrival is confirmed.",
    ]):
        eq(k("", s), "other", "K6.%d 反例不是離隊" % i)
    eq(k("", "‹A|A› joins."), "join", "K7.1 joins")
    eq(k("", "‹A|A› leaves."), "leave", "K7.2 leaves")
    eq(k("", "‹A|A› retires."), "leave", "K7.3 retires")
    eq(k("rosterchange-leave", "‹A|A›'s contract is extended."), "leave", "K7.4 raw 帶離隊記號")
    eq(k("", "‹A|A› joins. ‹B|B› leaves."), "both", "K7.5 both")

    for s in NG:
        print("✗ " + s)
    print("結果：%d 過／%d 失敗（被測：%s）" % (OK[0], len(NG), P_FT))
    return 1 if NG else 0


if __name__ == "__main__":
    sys.exit(main())
