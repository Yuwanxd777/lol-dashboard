# -*- coding: utf-8 -*-
"""手機寬度的只讀掃描（線 1，2026-11-04 精進迴圈 #2573）。

site_audit 只開 1920×1080、audit_text_overflow 只開 1920／1366，視窗寬 < 760 的版面沒有人掃。
這支用 390×844（可帶寬度參數）＋觸控模擬跑 12 分頁 × 繁中／英文，再驗兩個會切換狀態的控件：
  A 每個分頁：JS 例外、console.error、分頁空白、裁字（td/th 的 ellipsis）、
    超出視窗右緣又不在可捲容器裡的元素（html／body 不能橫捲，超出去的東西點不到）
  B 英雄表「精簡｜完整」：手機與 1920 都要切得動、欄數要變多
  C 預測頁目錄：按鈕要出現、點了要真的捲動（1920）

⚠ 開機後一定要 scheduleWarmup(1e9) 關預熱：預熱會自己巡分頁並藏起 #main，不關會量到「0 字」
  和「切換失效」，全是假象（#2573 第一版就這樣）。site_audit 也是這樣關。
⚠ html／body 不能橫捲 ⇒ documentElement.scrollWidth 不會變大，**不要拿它判斷溢出**
  （#2573 第一版的正控制抓到這點），要逐元素看 getBoundingClientRect。

正控制：塞一個超寬元素與一格被裁字的 td，兩個量測都要變大，否則印「掃描器有問題」。
⚠ 視窗寬 ≥ 760 時全站有 zoom＝視窗寬÷2560，超寬探針要比 2560 寬才超得出去（#2575：原本 2000px 在 768 寬只剩 600px，正控制紅）。
  D S17（年份下拉 2027，#4142）：積分、轉會的陣容表／說明浮層／消息／顯示更早（Tier 表鈕手機是隱藏的，看得見才量）。
    轉會當年的分頁籤是隱藏的，A 的清單（看得見的分頁籤）裡沒有它，只有這一趟走得到。轉會手機版面是 div 卡片，
    A 的裁字（td/th）與超出右緣（祖先 overflow 就跳過）在那裡是瞎的，所以這一趟另外量「文字被 overflow:hidden 外框切掉」
    與「容器要橫捲才看得完」，並在消息列（.trRow）裡放一次正控制。走不到任何一步、或沒量到轉會消息 ⇒ 離開碼 2。
選項：--s17（只跑 D，約 30 秒一種語言）；環境變數 AM_ROOT／AM_PORT／AM_LANGS（沙盒副本對真網站跑、只跑一種語言）。
離開碼：0＝沒有發現；1＝有發現；2＝掃描器壞了（分頁 ≤ 5、語言不足、正控制沒過、S17 那一趟走不到），不是「沒問題」。
只讀：不動 index.html 與資料檔，也不寫 SITE_FINDINGS。發現的處理跟線 1 一樣：彙報，使用者同意才改。
"""
import io
import json
import os
import subprocess
import sys
import time

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace", line_buffering=True)
ROOT = os.environ.get("AM_ROOT") or os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
PORT = int(os.environ.get("AM_PORT") or 8779)
LANGS = tuple(x for x in (os.environ.get("AM_LANGS") or "zh,en").split(",") if x)
TOC = {}   # #4240：各語言預測目錄按鈕數，main() 比對兩語言是否一致
SLOW = ("圖鑑", "積分", "預測", "模擬BP")
_ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
MOBILE_W = int(_ARGS[0]) if _ARGS else 390   # 可帶寬度：python scripts/audit_mobile.py 360
S17_ONLY = "--s17" in sys.argv               # 只跑 S17 那一趟（#4142，突變對照用）

MEASURE = r"""() => {
  const W = innerWidth;
  const vis = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const inScroller = e => { for (let p = e.parentElement; p && p !== document.body; p = p.parentElement) {
      const o = getComputedStyle(p).overflowX; if (o === 'auto' || o === 'scroll' || o === 'hidden' || o === 'clip') return true; } return false; };
  const off = [];
  for (const e of document.querySelectorAll('body *')) {
    if (!vis(e) || e.closest('script,style')) continue;
    const r = e.getBoundingClientRect();
    if (r.right > W + 1 && !inScroller(e) && getComputedStyle(e).position !== 'fixed') {
      off.push({ t: e.tagName + (e.id ? '#' + e.id : '') + (typeof e.className === 'string' && e.className ? '.' + e.className.split(' ')[0] : ''),
                 right: Math.round(r.right) });
      if (off.length >= 200) break; }
  }
  off.sort((a, b) => b.right - a.right);
  const clip = [];
  for (const e of document.querySelectorAll('#main th,#main td')) {
    if (!vis(e) || !e.textContent.trim()) continue;
    const s = getComputedStyle(e);
    if (s.textOverflow === 'ellipsis' && s.overflow !== 'visible' && e.scrollWidth > e.clientWidth + 1)
      clip.push(e.textContent.trim().slice(0, 24));
  }
  const main = document.getElementById('main');
  return { W, off, clip, txt: main ? main.innerText.trim().length : 0 };
}"""

TH = "() => document.querySelectorAll('#main table th').length"

# ---- #4142：S17（年份下拉 2027）那一趟。選擇器與 site_audit.py 的 SCN_S17、audit_text_overflow.py 同一套 ----
S17_YEAR = "2027"
ON_TAB = "(t) => typeof curView !== 'undefined' && curView === t"
YEAR_SET = """(v) => { const el = document.getElementById('yearSel'); if (!el) return false;
    if (![...el.options].some(o => o.value === v)) return false;
    el.value = v; el.dispatchEvent(new Event('change', {bubbles: true})); return true; }"""
SEL_CLICK = "(s) => { const el = document.querySelector(s); if (!el) return false; el.click(); return true; }"
SEL_W = "(s) => { const el = document.querySelector(s); return el ? Math.round(el.getBoundingClientRect().width) : null; }"
TR_MODE = '#main .trBar .sqLaneBtn[data-k="trMode"][data-v="%s"]'
# 轉會的手機版面是 div 卡片（.tbRow overflow:hidden），MEASURE 的兩個量法在這裡都是瞎的：
#   裁字只看 td/th；「超出右緣」遇到祖先 overflow-x 是 hidden／auto 就跳過（.card 是 auto）。所以另外量兩樣：
# CUT＝文字的實際位置（Range rect）超出最近那個 overflow-x:hidden／clip 祖先的內框 ⇒ 字被切掉
CUT = r"""() => {
  const out = [], main = document.getElementById('main'); if (!main) return out;
  const ox = new Map(), oxOf = e => { let v = ox.get(e); if (v === undefined) { v = getComputedStyle(e).overflowX; ox.set(e, v); } return v; };
  const w = document.createTreeWalker(main, NodeFilter.SHOW_TEXT), rg = document.createRange(); let n;
  while ((n = w.nextNode())) {
    if (!n.textContent.trim()) continue;
    const el = n.parentElement; if (!el || el.closest('script,style')) continue;
    if (getComputedStyle(el).visibility === 'hidden') continue;
    let box = null;
    for (let a = el; a && a !== document.body; a = a.parentElement) { const o = oxOf(a);
      if (o === 'hidden' || o === 'clip') { box = a; break; } if (o === 'auto' || o === 'scroll') break; }
    if (!box) continue;
    const B = box.getBoundingClientRect(), L = B.left + box.clientLeft, R = L + box.clientWidth;
    rg.selectNodeContents(n);
    for (const q of rg.getClientRects()) {
      if (q.width > 0 && q.height > 0 && (q.right > R + 1 || q.left < L - 1)) {
        out.push({ txt: n.textContent.trim().slice(0, 24), over: Math.round(Math.max(q.right - R, L - q.left)),
                   box: box.tagName + (typeof box.className === 'string' && box.className ? '.' + box.className.split(' ')[0] : '') });
        break; } }
    if (out.length >= 60) break;
  }
  return out;
}"""
# HSCROLL＝#main 裡 overflow-x:auto／scroll 的容器內容比自己寬 ⇒ 手機上要橫捲才看得到（積分表本來就橫捲，那一頁不量這項）
HSCROLL = r"""() => {
  const out = [];
  for (const e of document.querySelectorAll('#main, #main *')) {
    if (!(e.clientWidth > 0)) continue;
    const o = getComputedStyle(e).overflowX;
    if ((o === 'auto' || o === 'scroll') && e.scrollWidth > e.clientWidth + 1)
      out.push({ t: e.tagName + (typeof e.className === 'string' && e.className ? '.' + e.className.split(' ')[0] : ''), sw: e.scrollWidth, cw: e.clientWidth });
    if (out.length >= 30) break;
  }
  return out;
}"""
# 正控制放進第一則消息列裡（不是 #main 尾巴）⇒ 量得到＝畫面真的是消息模式、而且兩個量法在這個版面裡看得見東西
PC_ROW = """() => {
  const m = document.querySelector('#main .trRow'); if (!m) return false;
  const a = document.createElement('div');
  a.style.cssText = 'width:60px;flex:none;overflow:hidden;white-space:nowrap';
  a.textContent = 'PCUT clipped text that must be detected';
  const b = document.createElement('div');
  b.style.cssText = 'width:6000px;min-width:6000px;flex:none;height:4px';   // 列是 flex／grid，沒有 flex:none 會被壓回列寬（#4142 第一版正控制就這樣紅）
  m.appendChild(a); m.appendChild(b);
  window.__pcEls = [a, b]; return true;
}"""
PC_RM = "() => { (window.__pcEls || []).forEach(e => e.remove()); window.__pcEls = []; }"


def s17_pass(pg, errs, lang, found, bad):
    """年份下拉切到 2027（S17）⇒ 量積分、轉會（陣容表／說明浮層／消息／顯示更早；Tier 表鈕看得見才量）。
    轉會當年（2026）的分頁籤是隱藏的，只有這裡走得到。任何一步走不到 ⇒ 記進 bad（離開碼 2），不是 0 筆。
    回傳量到的畫面名單。"""
    done = []
    tag = "%s／S17" % lang
    mark = [len(errs)]

    def fail(what):
        print("   ⚠【S17】%s" % what)
        bad.append("%s %s" % (tag, what))

    def wait_sel(sel, ms, state="attached"):
        try:
            pg.wait_for_selector(sel, state=state, timeout=ms)
            return True
        except Exception:
            return False

    def scan(name, hscroll=True):
        m = pg.evaluate(MEASURE)
        cut = pg.evaluate(CUT)
        hs = pg.evaluate(HSCROLL) if hscroll else []
        new = errs[mark[0]:]
        mark[0] = len(errs)
        done.append(name)
        print("   S17／%s 超出 %d 裁字 %d 切字 %d 橫捲 %s 文字 %d%s" % (
            name, len(m["off"]), len(m["clip"]), len(cut), len(hs) if hscroll else "–", m["txt"],
            "  例外／console %d" % len(new) if new else ""))
        where = "%s／%s" % (tag, name)
        if any("PCUT" in c["txt"] for c in cut):
            fail("【%s】正控制探針外洩（沒移乾淨）" % name)
        if m["off"]:
            found.append("%s：%d 個元素超出右緣（視窗 %d），最遠 %s right=%d" % (where, len(m["off"]), m["W"], m["off"][0]["t"], m["off"][0]["right"]))
        if m["clip"]:
            found.append("%s：裁字 %d 格，例：%s" % (where, len(m["clip"]), m["clip"][:3]))
        if cut:
            found.append("%s：%d 段文字被外框切掉，例：%s" % (where, len(cut), ["%s（多 %dpx，%s）" % (c["txt"], c["over"], c["box"]) for c in cut[:3]]))
        if hs:
            found.append("%s：%d 個容器要橫捲才看得完，例：%s" % (where, len(hs), ["%s 內容 %d／框 %d" % (h["t"], h["sw"], h["cw"]) for h in hs[:3]]))
        if m["txt"] < 30:
            found.append("%s：分頁幾乎空白（%d 字）" % (where, m["txt"]))
        for e in new:
            found.append("%s：%s" % (where, e))

    ok = pg.evaluate(YEAR_SET, S17_YEAR)
    try:
        pg.wait_for_function("() => typeof S17 !== 'undefined' && S17 === true && curView === '積分'", timeout=20000)
    except Exception:
        ok = False
    if not ok:
        fail("年份切不到 %s（下拉沒有這一項，或切了沒進 S17）" % S17_YEAR)
        return done
    pg.evaluate("() => scheduleWarmup(1e9)")
    pg.wait_for_timeout(3000)
    try:
        pg.wait_for_function("() => !window._warming", timeout=15000)
    except Exception:
        print("   ⚠ S17 預熱 15 秒內沒收尾（_warming 還是 true）")
    scan("積分", hscroll=False)
    if not (click_tab(pg, "轉會") and wait_sel("#main .trBar", 20000) and wait_sel("#main .tbRow", 10000)
            and pg.evaluate(ON_TAB, "轉會")):
        fail("轉會分頁切不過去")
        return done
    pg.wait_for_timeout(2000)
    scan("轉會")
    if pg.evaluate(SEL_CLICK, "#fHelp"):
        pg.wait_for_timeout(800)
        scan("轉會／說明浮層")
        pg.evaluate(SEL_CLICK, "#fHelp")
        pg.wait_for_timeout(300)
    else:
        fail("轉會的說明鈕找不到")
    if pg.evaluate(SEL_CLICK, TR_MODE % "news") and wait_sel("#main .trRow", 10000):
        pg.wait_for_timeout(2000)
        g1 = g2 = False
        h0 = len(pg.evaluate(HSCROLL))
        if pg.evaluate(PC_ROW):
            g1 = any("PCUT" in c["txt"] for c in pg.evaluate(CUT))
            g2 = len(pg.evaluate(HSCROLL)) > h0
            pg.evaluate(PC_RM)
        print("   S17 正控制（轉會消息列內）：切字 %s／橫捲 %s" % ("✓" if g1 else "✗", "✓" if g2 else "✗"))
        if not (g1 and g2):
            fail("轉會消息的正控制失敗")
        scan("轉會消息")
        if pg.evaluate(SEL_CLICK, "#main .trMore") and wait_sel("#main .trMore", 10000, "detached"):
            pg.wait_for_timeout(2500)
            scan("轉會消息更早")
        else:
            fail("轉會消息的「顯示更早」點不到或點了沒展開")
    else:
        fail("轉會的消息模式切不過去")
    tw = pg.evaluate(SEL_W, TR_MODE % "tier")
    if tw is None:
        fail("轉會的 Tier 表鈕不見了")
    elif tw > 0:   # 手機寬度這顆是隱藏的（Tier 表電腦版才有）；哪天手機也放出來，這裡會自己開始量
        if pg.evaluate(SEL_CLICK, TR_MODE % "tier") and wait_sel("#main .tbTiRows", 10000):
            pg.wait_for_timeout(2000)
            scan("轉會Tier表")
        else:
            fail("轉會的 Tier 表模式切不過去")
    else:
        print("   S17 Tier 表鈕在這個寬度是隱藏的（電腦版才有），不量")
    return done


def click_tab(pg, v):
    return pg.evaluate("""(t) => { const el = [...document.querySelectorAll('nav .tab')].find(e => (e.dataset.view || e.textContent.trim()) === t);
        if (!el) return false; el.click(); return true; }""", v)


def boot(br, lang, w, h, mobile):
    ctx = br.new_context(viewport={"width": w, "height": h}, is_mobile=mobile, has_touch=mobile)
    pg = ctx.new_page()
    errs = []
    pg.on("pageerror", lambda e: errs.append("例外 " + str(e)[:160]))
    transient = ("ERR_ADDRESS_IN_USE", "ERR_CONNECTION_REFUSED", "ERR_NETWORK_CHANGED", "ERR_ABORTED")
    pg.on("console", lambda m: errs.append("console " + m.text[:160])
          if m.type == "error" and not any(k in m.text for k in transient) else None)
    pg.add_init_script("localStorage.setItem('lang',%r)" % lang)
    pg.goto("http://127.0.0.1:%d/index.html?y=2026" % PORT, wait_until="load", timeout=120000)
    pg.wait_for_function("() => typeof GAMES !== 'undefined' && GAMES.length > 0", timeout=90000)
    pg.wait_for_timeout(1500)
    pg.evaluate("() => scheduleWarmup(1e9)")
    pg.wait_for_timeout(1500)
    try:   # #2644：固定 1.5 秒通常夠，但預熱的 finish() 會把 curView 蓋回去，保險起見等 _warming 真的落下
        pg.wait_for_function("() => !window._warming", timeout=15000)
    except Exception:
        print("   ⚠ 預熱 15 秒內沒收尾（_warming 還是 true）")
    return ctx, pg, errs


def hero_toggle(pg, where, found):
    click_tab(pg, "英雄")
    pg.wait_for_timeout(1200)
    lite = pg.evaluate(TH)
    ok = pg.evaluate("() => { const b = document.querySelector('#heroColSeg button[data-v=full]'); if (!b) return false; b.click(); return true; }")
    pg.wait_for_timeout(1200)
    full = pg.evaluate(TH)
    on = pg.evaluate("() => { const b = document.querySelector('#heroColSeg button.on'); return b ? b.dataset.v : null; }")
    m = pg.evaluate(MEASURE)
    print("   %s 英雄表 精簡 %d 欄 → 完整 %d 欄（on=%s）裁字 %d" % (where, lite, full, on, len(m["clip"])))
    if not ok or on != "full" or full <= lite:
        found.append("%s／英雄表：切完整失敗（按鈕 %s，%d→%d 欄，on=%s）" % (where, ok, lite, full, on))
    if m["clip"]:
        found.append("%s／英雄表完整：裁字 %d 格，例：%s" % (where, len(m["clip"]), m["clip"][:3]))


def s17_run(pg, errs, lang, found, bad, off_tabs):
    s17 = s17_pass(pg, errs, lang, found, bad)
    print("   S17（年份 %s）量了 %d 個畫面：%s" % (S17_YEAR, len(s17), "、".join(s17) or "（無）"))
    if "轉會消息" not in s17 and not any(b.startswith("%s／S17" % lang) for b in bad):
        bad.append("%s／S17 那一趟沒量到轉會消息" % lang)   # 這一趟被拿掉或提早回來時不可以靜靜變回「0 筆」
    miss = [t for t in off_tabs if t not in s17]
    if miss:
        print("   ⚠ 分頁籤點了沒切過去、也沒有別的路量到：" + "、".join(miss))
        bad.append("%s 分頁沒量到：%s" % (lang, "、".join(miss)))


def sweep(br, lang, found, bad):
    ctx, pg, errs = boot(br, lang, MOBILE_W, 844, True)
    if S17_ONLY:
        print("── %s 手機 %d×844：只跑 S17 那一趟（--s17）" % (lang, MOBILE_W))
        s17_run(pg, errs, lang, found, bad, [])
        ctx.close()
        return 99, True
    off_tabs = []
    tabs = pg.evaluate("() => [...document.querySelectorAll('nav .tab')].filter(e => e.getBoundingClientRect().width > 0).map(e => e.dataset.view || e.textContent.trim())")
    print("── %s 手機 %d×844：%d 個分頁" % (lang, MOBILE_W, len(tabs)))
    for v in tabs:
        n0 = len(errs)
        click_tab(pg, v)
        pg.wait_for_timeout(1800 if v in SLOW else 900)
        if not pg.evaluate(ON_TAB, v):   # #4142：點了沒切過去就不量（量到的會是別頁），留給 S17 那一趟或報掃描器壞了
            off_tabs.append(v)
            print("   %s ⚠ 分頁籤點了沒切過去（curView=%s），不量" % (v, pg.evaluate("() => typeof curView !== 'undefined' ? curView : null")))
            continue
        m = pg.evaluate(MEASURE)
        print("   %s 超出 %d 裁字 %d 文字 %d%s" % (v, len(m["off"]), len(m["clip"]), m["txt"], "  例外／console %d" % (len(errs) - n0) if len(errs) > n0 else ""))
        where = "%s／%s" % (lang, v)
        if m["off"]:
            found.append("%s：%d 個元素超出右緣（視窗 %d），最遠 %s right=%d" % (where, len(m["off"]), m["W"], m["off"][0]["t"], m["off"][0]["right"]))
        if m["clip"]:
            found.append("%s：裁字 %d 格，例：%s" % (where, len(m["clip"]), m["clip"][:3]))
        if m["txt"] < 30:
            found.append("%s：分頁幾乎空白（%d 字）" % (where, m["txt"]))
        for e in errs[n0:]:
            found.append("%s：%s" % (where, e))
    base = pg.evaluate(MEASURE)
    pg.evaluate("""() => { const d = document.createElement('div'); d.id = 'zzProbe9942'; d.style.cssText = 'width:6000px;height:5px'; document.body.appendChild(d);
        const t = document.createElement('table'); t.id = 'zzProbeT'; t.style.cssText = 'width:30px;table-layout:fixed';
        t.innerHTML = '<tr><td>' + 'x'.repeat(80) + '</td></tr>'; document.getElementById('main').appendChild(t); }""")
    probe = pg.evaluate(MEASURE)
    pg.evaluate("() => { document.getElementById('zzProbe9942').remove(); document.getElementById('zzProbeT').remove(); }")
    pc = len(probe["off"]) > len(base["off"]) and len(probe["clip"]) > len(base["clip"])
    print("   正控制 %s（超出 %d→%d，裁字 %d→%d）" % ("✓" if pc else "✗", len(base["off"]), len(probe["off"]), len(base["clip"]), len(probe["clip"])))
    hero_toggle(pg, lang + "／手機", found)
    s17_run(pg, errs, lang, found, bad, off_tabs)   # #4142：轉會只有 S17 看得到；放最後，年份切走不影響前面
    ctx.close()

    ctx, pg, errs = boot(br, lang, 1920, 1080, False)
    hero_toggle(pg, lang + "／桌機", found)
    click_tab(pg, "預測")
    pg.wait_for_timeout(3000)
    n = pg.evaluate("() => document.querySelectorAll('.pdToc button').length")
    # #4240：舊判定「點了 scrollY 有沒有變」是量法假陽性——目標卡本來就在定位點（冠軍之路卡緊貼模型卡）時
    # dy=0 但按鈕是好的（zh／en 都會報、而且跟前一顆點到哪有關）。改問「點完之後目標卡有沒有停在定位點」：
    # 卡頂落在 sticky 目錄列底（-6px）到 scroll-margin-top（+12px）之間；或頁面已捲到底、卡在目錄列下方的畫面內。
    # 目標卡 id 不存在（no target）＝按鈕點了沒反應。
    moved, miss = 0, []
    for i in range(n):
        pg.evaluate("(i) => document.querySelectorAll('.pdToc button')[i].click()", i)
        pg.wait_for_timeout(1000)
        r = pg.evaluate("""(i) => { const b = document.querySelectorAll('.pdToc button')[i];
            const m = /pdTocGo\\((\\d+)\\)/.exec(b.getAttribute('onclick') || ''); const e = m && document.getElementById('pdT' + m[1]);
            if (!e) return {ok: false, why: (b.textContent || '').trim() + ' 找不到目標卡 pdT' + (m ? m[1] : '?') + '（點了沒反應）'};
            const top = e.getBoundingClientRect().top, smt = parseFloat(getComputedStyle(e).scrollMarginTop) || 0;
            const tb = document.querySelector('.pdToc').getBoundingClientRect().bottom;
            const atEnd = scrollY >= document.documentElement.scrollHeight - innerHeight - 2;
            return {ok: (top >= tb - 6 && top <= smt + 12) || (atEnd && top >= tb - 6 && top < innerHeight),
                    why: (b.textContent || '').trim() + ' top=' + Math.round(top) + ' 目錄列底=' + Math.round(tb) + ' 定位點=' + Math.round(smt)}; }""", i)
        if r["ok"]:
            moved += 1
        else:
            miss.append(r["why"])
    print("   %s／桌機 預測目錄 %d 顆，點了停在目標卡 %d 顆%s" % (lang, n, moved, ("（沒到：%s）" % "；".join(miss)) if miss else ""))
    TOC[lang] = n
    if not n or moved < n:
        found.append("%s／預測目錄：%d 顆按鈕只有 %d 顆會停到目標卡（%s）" % (lang, n, moved, "；".join(miss)))
    for e in errs:
        found.append("%s／桌機控件：%s" % (lang, e))
    ctx.close()
    return len(tabs), pc


def main():
    from playwright.sync_api import sync_playwright
    srv = subprocess.Popen([sys.executable, "-m", "http.server", str(PORT), "--bind", "127.0.0.1"], cwd=ROOT,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.5)
    found, bad = [], []
    try:
        with sync_playwright() as pw:
            br = pw.chromium.launch(headless=True)
            for lang in LANGS:
                n, pc = sweep(br, lang, found, bad)
                if n <= 5:
                    bad.append("%s 只有 %d 個分頁" % (lang, n))
                if not pc:
                    bad.append("%s 正控制沒過" % lang)
            br.close()
    finally:
        srv.terminate()
    # #4240：目錄是依「標籤文字」分組，某語言兩類標籤撞名（en 冠軍之路卡與英雄題都叫 Champion）就會併成一顆、
    # 另一類在那個語言沒有入口；兩語言的分組數應該一樣。
    if len(TOC) == 2 and len(set(TOC.values())) > 1:
        found.append("預測目錄分組數兩語言不同（%s）：有標籤在某語言撞名併組" % "／".join("%s %d 顆" % kv for kv in sorted(TOC.items())))
    print("═══ 手機掃描：發現 %d 筆" % len(found))
    for f in found:
        print(" ·", f)
    if bad:
        print("掃描器有問題：" + "；".join(bad))
        return 2
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
