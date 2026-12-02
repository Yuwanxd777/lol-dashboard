# -*- coding: utf-8 -*-
"""文字溢出稽核（使用者 2026-09-05 回報「英文介面有些文字長度超出框」後建立）。

用法：python scripts/audit_text_overflow.py [en|zh|cn]（預設 en）
全站逐分頁＋說明浮層＋詳情頁＋圖鑑各分區，兩種視窗寬度各掃一遍。加語言就能比對
「改英文有沒有把中文弄壞」。

用 **Range 量真正畫出來的文字邊界**，不是只看 scrollWidth——
英文長字多半是 overflow:visible 的「疊出去」，不會被裁，scrollWidth 看不到。

三種判準：
  ① 文字比框寬：文字 Range 右緣超出元素的內容盒（overflow 不論可見與否）
  ② 被裁：scrollWidth > clientWidth 且該元素會裁切
  ③ 超出視窗：文字右緣超過視窗

⚠ 兩個踩過的坑（都寫在腳本裡防重犯）：
  ‧ 掃之前一定要 `scheduleWarmup(1e9)` 停掉背景預熱——預熱時 #main 是 visibility:hidden，
    掃描器會把整頁當隱藏跳過，掃出 0 筆假綠。
  ‧ 一定要放正控制（clip 版＋visible 版各一），掃不到就代表掃描器壞了。
  ‧ **點得到分頁籤不等於切過去了**（2026-12-03 #4141，跟 site_audit 的 #4140 同一個洞）：「轉會」從 2026-11-23 起只在
    S17（年份下拉 2027）顯示，當年那顆分頁籤是 display:none，JS 的 el.click() 照樣點得到，render() 卻把 curView 彈回
    總覽 ⇒ 十天裡量到的是總覽、記在「轉會」名下，輸出照寫「掃描清單 14 頁」「0 筆」。現在點完要 curView 真的等於那一頁
    才量；沒切過去的分頁要由 S17 那一趟（切到 2027 → 積分 → 轉會的陣容表／說明浮層／消息／顯示更早／Tier 表）補量到，
    否則離開碼 3。S17 那一趟在消息列（.trRow）裡再放一次正控制 ⇒ 證明量到的真的是消息模式的畫面。

選項：--tabs 轉會,積分（只量這幾頁；含「轉會」或沒給才跑 S17 那一趟）。
環境變數（沙盒副本對真網站跑用）：OF_ROOT＝網站根目錄、OF_PORT＝本機埠。
"""
import io, os, subprocess, sys, time

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
ROOT = os.environ.get("OF_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LANG = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] in ("en", "zh", "cn") else "en"
ONLY = sys.argv[sys.argv.index("--tabs") + 1].split(",") if "--tabs" in sys.argv[:-1] else None
PORT = int(os.environ.get("OF_PORT") or 8773)
srv = subprocess.Popen([sys.executable, "-m", "http.server", str(PORT), "--bind", "127.0.0.1"], cwd=ROOT,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(1.5)

SCAN = """() => {
  const out = [], seen = new Set();
  const textRect = el => {                 // 只量這個元素**自己的**文字（不含子元素）
    let best = null;
    for (const n of el.childNodes) {
      if (n.nodeType !== 3 || !n.textContent.trim()) continue;
      const rg = document.createRange(); rg.selectNodeContents(n);
      const r = rg.getBoundingClientRect();
      if (r.width < 1) continue;
      best = best ? { left: Math.min(best.left, r.left), right: Math.max(best.right, r.right),
                      top: Math.min(best.top, r.top), bottom: Math.max(best.bottom, r.bottom) } : r;
    }
    return best;
  };
  // 在橫向捲軸容器裡、容器本身沒超出視窗 ⇒ 使用者捲得到，不算超出（#2513：陣容橫式的角色池）
  const reachable = el => {
    for (let e = el.parentElement; e && e !== document.body; e = e.parentElement) {
      const ox = getComputedStyle(e).overflowX;
      if ((ox === 'auto' || ox === 'scroll') && e.scrollWidth > e.clientWidth + 1)
        return e.getBoundingClientRect().right <= document.documentElement.clientWidth + 1;
    }
    return false;
  };
  document.querySelectorAll('#main *, header *, nav *').forEach(el => {
    const own = [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim());
    if (!own) return;
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || +cs.opacity === 0) return;
    const box = el.getBoundingClientRect();
    if (box.width < 3 || box.height < 3) return;
    const tr = textRect(el);
    if (!tr) return;
    const txt = (el.textContent || '').trim().slice(0, 60);
    // ⚠ 單位：getComputedStyle 給的是**版面 px**，getBoundingClientRect 是**視覺 px**
    // （本站有 _zoomF 縮放，實測 1920 寬時 0.75）。不換算的話每個有 padding 的元素
    // 都會被誤判成溢出（2026-09-05 踩過：所有分頁籤固定報 11.1px）。
    const Z = window._zoomF || 1;
    const padR = (parseFloat(cs.paddingRight) || 0) * Z, padL = (parseFloat(cs.paddingLeft) || 0) * Z;
    const bwR = (parseFloat(cs.borderRightWidth) || 0) * Z, bwL = (parseFloat(cs.borderLeftWidth) || 0) * Z;
    const contentRight = box.right - bwR - padR;
    const contentLeft = box.left + bwL + padL;
    let kind = null, over = 0;
    if (tr.right - contentRight > 1.5) { kind = '字比框寬'; over = tr.right - contentRight; }
    else if (contentLeft - tr.left > 1.5) { kind = '字往左溢'; over = contentLeft - tr.left; }
    else if (el.scrollWidth > el.clientWidth + 1 && cs.overflowX !== 'visible') {
      kind = '被裁'; over = el.scrollWidth - el.clientWidth;
    } else if (tr.right > document.documentElement.clientWidth + 1 && !reachable(el)) {
      kind = '超出視窗'; over = tr.right - document.documentElement.clientWidth;
    }
    if (!kind || over < 2) return;
    const key = kind + '|' + el.tagName + '|' + (el.className || '') + '|' + txt.slice(0, 30);
    if (seen.has(key)) return;
    seen.add(key);
    out.push({ kind, over: +over.toFixed(1), tag: el.tagName,
               cls: String(el.className || '').slice(0, 34), txt });
  });
  return out.sort((a, b) => b.over - a.over);
}"""

PC = """() => {
  const m = document.getElementById('main');
  const a = document.createElement('div'); a.id = '__pc1';
  a.style.cssText = 'width:60px;overflow:hidden;white-space:nowrap;text-overflow:clip';
  a.textContent = 'PCLIP overflowing text that must be detected';
  const b = document.createElement('div'); b.id = '__pc2';
  b.style.cssText = 'width:60px;overflow:visible;white-space:nowrap';
  b.textContent = 'PVIS overflowing text that must be detected';
  m.appendChild(a); m.appendChild(b);
  window.__pcEls = [a, b];   // 留參照：預熱中的 render 可能把探針搬進快取 DOM，脫離文件後 getElementById 找不到
}"""

# 等 #main 的子節點連續 quiet 毫秒沒換（任何來源的延遲 render 都算：預熱收尾、lazyLoad 資料到了…），最多 cap 毫秒。
# 回傳實際等了幾毫秒；-1＝等到上限還在換。
QUIET = """([quiet, cap]) => new Promise(res => {
  const m = document.getElementById('main'), t0 = performance.now();
  let last = t0;
  const mo = new MutationObserver(() => { last = performance.now(); });
  mo.observe(m, { childList: true });
  const tick = () => { const now = performance.now();
    if (now - last >= quiet) { mo.disconnect(); res(Math.round(now - t0)); }
    else if (now - t0 >= cap) { mo.disconnect(); res(-1); }
    else setTimeout(tick, 50); };
  setTimeout(tick, 50);
})"""

# 用參照移除（不論探針還在不在文件裡），不靠 id
PC_RM = "() => { (window.__pcEls || []).forEach(e => e.remove()); window.__pcEls = null; }"


CMP_SET = """(want) => { const h = document.querySelector('#main h2.cmpH'); if (!h) return false;
    const b = h.nextElementSibling, ar = h.querySelector('.lbArr');
    if (!b || !ar || !b.classList.contains('cmpBody')) return false;
    if ((b.style.display !== 'none') !== want) ar.click();
    return (b.style.display !== 'none') === want; }"""
TABS = ["總覽", "英雄", "選手", "戰隊", "摘要", "陣容", "比賽BP", "模擬BP", "英雄Tier", "積分", "圖鑑", "預測", "轉會", "筆記"]  # 筆記＝本機限定（2026-11-08 #2777 補）；轉會＝2026-11-18 新分頁（#3358 補）
# 這幾頁不選隊只有空殼（#2513）。動作與 site_audit 的 ACT["combo"]／ACT["seg"] 同一套；
# 切不動算掃描器有問題（離開碼 3），不能當 0 筆。
COMBO_SET = """(id) => { const inp = document.getElementById(id), dl = document.getElementById(id + 'dl');
    if (!inp || !dl) return false; const o = dl.querySelector('option'); if (!o) return false;
    inp.value = o.value; inp.dispatchEvent(new Event('input', {bubbles: true}));
    inp.dispatchEvent(new Event('change', {bubbles: true})); return true; }"""
SEG_SET = """([id, v]) => { const el = document.getElementById(id); if (!el) return false;
    const b = [...el.querySelectorAll('button')].find(b => b.dataset.v === v); if (!b) return false;
    b.click(); return true; }"""
SUBSTATES = {
    "摘要": [("選隊", COMBO_SET, "vRecent", 2200)],
    "陣容": [("選隊", COMBO_SET, "vRoster", 2500),
             ("積分模式", SEG_SET, ["rosterModeSeg", "soloq"], 2500),
             ("生涯模式", SEG_SET, ["rosterModeSeg", "career"], 2500),
             ("橫排生涯", SEG_SET, ["rosterLaySeg", "h"], 1500),
             ("橫排積分", SEG_SET, ["rosterModeSeg", "soloq"], 2500),
             ("橫排比賽", SEG_SET, ["rosterModeSeg", "pro"], 1500),
             ("直排比賽", SEG_SET, ["rosterLaySeg", "v"], 1000)],
}
NAV_TABS = "() => [...document.querySelectorAll('nav .tab')].map(e => e.dataset.view || e.textContent.trim())"
# ---- #4141：分頁真的切過去了嗎＋S17（年份下拉 2027）那一趟。選擇器與 site_audit.py 的 SCN_S17 同一套 ----
ON_TAB = "(t) => typeof curView !== 'undefined' && curView === t"
TAB_CLICK = """(t) => { const el = [...document.querySelectorAll('nav .tab')]
    .find(e => e.dataset.view === t); if (!el) return false; el.click(); return true; }"""
YEAR_SET = """(v) => { const el = document.getElementById('yearSel'); if (!el) return false;
    if (![...el.options].some(o => o.value === v)) return false;
    el.value = v; el.dispatchEvent(new Event('change', {bubbles: true})); return true; }"""
SEL_CLICK = "(s) => { const el = document.querySelector(s); if (!el) return false; el.click(); return true; }"
S17_YEAR = "2027"
TR_MODE = '#main .trBar .sqLaneBtn[data-k="trMode"][data-v="%s"]'
# 正控制放進第一則消息列裡（不是 #main 尾巴）⇒ 量得到＝畫面真的是消息模式、而且那一列看得見
PC_ROW = """() => {
  const m = document.querySelector('#main .trRow'); if (!m) return false;
  const a = document.createElement('div');
  a.style.cssText = 'width:60px;flex:none;overflow:hidden;white-space:nowrap;text-overflow:clip';
  a.textContent = 'PCLIP overflowing text that must be detected';
  const b = document.createElement('div');
  b.style.cssText = 'width:60px;flex:none;overflow:visible;white-space:nowrap';
  b.textContent = 'PVIS overflowing text that must be detected';
  m.appendChild(a); m.appendChild(b);
  window.__pcEls = [a, b]; return true;
}"""
code = 1
bad_ctrl = []   # 正控制失敗或探針外洩的寬度 ⇒ 離開碼 3（掃描器不可信，不是「0 筆」）
try:
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        total = 0
        for W, H in ((1920, 1080), (1366, 768)):
            pg = br.new_page(viewport={"width": W, "height": H})
            pg.add_init_script("localStorage.setItem('lang',%r)" % LANG)
            pg.goto("http://127.0.0.1:%d/index.html?y=2026" % PORT, wait_until="load", timeout=120000)
            pg.wait_for_function("() => typeof GAMES !== 'undefined' && GAMES.length > 0", timeout=60000)
            pg.wait_for_timeout(2000)
            pg.evaluate("() => scheduleWarmup(1e9)")     # 見檔頭：不停預熱會掃出 0 筆假綠
            # 2026-09-24 #278：scheduleWarmup 只換序號，預熱要等「下一個 idle callback」的 step 才 finish()，
            # finish 會 render() 換掉 #main 的內容。冷啟動 step 慢，固定等 300ms 不夠 ⇒ 探針剛插就被沖掉
            # （#259–#277 en 1920 首掃正控制 ✗ 7 次）。改成等 _warming 真的落下再多等一拍。
            try:
                pg.wait_for_function("() => !window._warming", timeout=15000)
            except Exception:
                print("   ⚠ 預熱 15 秒內沒收尾（_warming 還是 true）")
            pg.wait_for_timeout(300)
            tab1 = pg.evaluate("() => ((document.querySelector('nav .tab')||{}).textContent||'').trim()")
            print("\n═════ %dx%d（首個分頁籤=%r）═════" % (W, H, tab1))
            # 清單是寫死的：導覽列多一頁（預測）或改名（近況→摘要）時以前會靜靜少掃（#2513）
            nav_tabs = pg.evaluate(NAV_TABS)
            print("   導覽列 %d 頁，掃描清單 %d 頁" % (len(nav_tabs), len(TABS)))
            unscanned = [t for t in nav_tabs if t not in TABS]
            if unscanned:
                print("   ⚠ 導覽列有、掃描清單沒有：" + "、".join(unscanned))
                bad_ctrl.append("%dx%d 分頁沒進掃描清單：%s" % (W, H, "、".join(unscanned)))
            for attempt in (1, 2):   # 2026-09-24 #252：偶發一次 1920 正控制 ✗、探針外洩到「選手」頁 ⇒ 重試一次
                qw = pg.evaluate(QUIET, [600, 8000])
                if qw < 0 or qw > 1500:
                    print("   （插探針前等 #main 靜止：%s）" % ("8 秒內沒靜止" if qw < 0 else "%dms" % qw))
                pg.evaluate(PC)
                pc = pg.evaluate(SCAN)
                g1 = any("PCLIP" in x["txt"] for x in pc)
                g2 = any("PVIS" in x["txt"] for x in pc)
                pg.evaluate(PC_RM)
                print("   正控制%s：裁切版 %s／可見溢出版 %s" % ("" if attempt == 1 else "（重試）",
                                                     "✓" if g1 else "✗", "✓" if g2 else "✗"))
                if g1 and g2:
                    break
                pg.wait_for_timeout(1500)
            if not (g1 and g2):
                print("   ⇒ 掃描器有問題，下面的結果不可信")
                bad_ctrl.append("%dx%d 正控制失敗" % (W, H))
            def scan(label):
                rs = pg.evaluate(SCAN)
                leak = [x for x in rs if x["txt"].startswith(("PCLIP ", "PVIS "))]
                if leak:
                    print("\n   ⚠【%s】正控制探針外洩 %d 筆（不算發現）" % (label, len(leak)))
                    bad_ctrl.append("%dx%d %s 探針外洩" % (W, H, label))
                    rs = [x for x in rs if x not in leak]
                if rs:
                    print("\n【%s】%d 筆" % (label, len(rs)))
                    for x in rs[:8]:
                        print("   %-6s 超出%6.1fpx  <%s class=%s>  %r"
                              % (x["kind"], x["over"], x["tag"].lower(), x["cls"], x["txt"]))
                return len(rs)

            tabs_off, tabs_alt, s17_done = [], [], []   # 點了沒切過去的分頁／S17 那一趟真的切過去量到的／S17 量了哪些畫面
            for tb in TABS:
                if ONLY and tb not in ONLY:
                    continue
                ok = pg.evaluate(TAB_CLICK, tb)
                if not ok:
                    print("\n   ⚠【%s】導覽列找不到這一頁" % tb)
                    bad_ctrl.append("%dx%d %s 導覽列找不到" % (W, H, tb))
                    continue
                pg.wait_for_timeout(2200)
                if not pg.evaluate(ON_TAB, tb):   # 當年隱藏的分頁：畫面是別頁的，量了就是記錯帳（#4141）
                    tabs_off.append(tb)
                    continue
                total += scan(tb)
                # 每頁再開「說明」浮層掃一次（英文說明最長）
                if pg.evaluate("() => { const b = document.getElementById('fHelp'); if (!b) return false; b.click(); return true; }"):
                    pg.wait_for_timeout(800)
                    total += scan(tb + "／說明浮層")
                    pg.evaluate("() => { const b = document.getElementById('fHelp'); if (b) b.click(); }")
                    pg.wait_for_timeout(300)
                # 對比卡預設收合，SCAN 跳過 display:none ⇒ 展開才掃得到（#2512）；切不動要算掃描器有問題，不能當 0 筆
                if tb in ("選手", "戰隊"):
                    if pg.evaluate(CMP_SET, True):
                        pg.wait_for_timeout(1000)
                        total += scan(tb + "／對比卡展開")
                        pg.evaluate(CMP_SET, False)
                        pg.wait_for_timeout(300)
                    else:
                        print("\n   ⚠【%s】對比卡展不開" % tb)
                        bad_ctrl.append("%dx%d %s 對比卡展不開" % (W, H, tb))
                for name, js, arg, wait in SUBSTATES.get(tb, []):
                    if pg.evaluate(js, arg):
                        pg.wait_for_timeout(wait)
                        total += scan(tb + "／" + name)
                    else:
                        print("\n   ⚠【%s／%s】切不過去" % (tb, name))
                        bad_ctrl.append("%dx%d %s／%s 切不過去" % (W, H, tb, name))
                # 子頁面：詳情頁、每日戰況、圖鑑各分區（英文最容易爆的地方）
                if tb == "英雄":
                    if pg.evaluate("() => { const a = document.querySelector('#main table tbody tr td:nth-child(2)');"
                                   " if (!a) return false; a.click(); return true; }"):
                        pg.wait_for_timeout(2800)
                        total += scan("英雄詳情")
                if tb == "選手":
                    if pg.evaluate("() => { const a = document.querySelector('#main table tbody tr td:nth-child(2)');"
                                   " if (!a) return false; a.click(); return true; }"):
                        pg.wait_for_timeout(2800)
                        total += scan("選手詳情")
                if tb == "積分":
                    pg.evaluate("() => { V.rankView = 'daily'; render(); }")
                    pg.wait_for_timeout(3200)
                    total += scan("積分／每日戰況")
                    pg.evaluate("() => { V.rankView = 'ladder'; render(); }")
                    pg.wait_for_timeout(1500)
                if tb == "圖鑑":
                    for sec in ("英雄", "道具", "符文", "物件", "賽事", "刷野速度", "版本"):
                        pg.evaluate("(s) => { V.dexSec = s; V.dexDetail = null; render(); }", sec)
                        pg.wait_for_timeout(2400)
                        total += scan("圖鑑／" + sec)

            # ---- S17（年份下拉 2027）：轉會只有這裡看得到（#4141）。任何一步走不到都算掃描器有問題，不是 0 筆 ----
            def wait_sel(sel, ms, state="attached"):
                try:
                    pg.wait_for_selector(sel, state=state, timeout=ms)
                    return True
                except Exception:
                    return False

            def s17_fail(what):
                print("\n   ⚠【S17】%s" % what)
                bad_ctrl.append("%dx%d S17 %s" % (W, H, what))

            def s17_scan(name):
                s17_done.append(name)
                return scan("S17／" + name)

            def s17_pass():
                n = 0
                ok = pg.evaluate(YEAR_SET, S17_YEAR)
                try:
                    pg.wait_for_function("() => typeof S17 !== 'undefined' && S17 === true && curView === '積分'", timeout=20000)
                except Exception:
                    ok = False
                if not ok:
                    s17_fail("年份切不到 %s（下拉沒有這一項，或切了沒進 S17）" % S17_YEAR)
                    return n
                pg.evaluate("() => scheduleWarmup(1e9)")
                pg.wait_for_timeout(3000)
                n += s17_scan("積分")
                if not (pg.evaluate(TAB_CLICK, "轉會") and wait_sel("#main .trBar", 20000)
                        and wait_sel("#main .tbRow", 10000) and pg.evaluate(ON_TAB, "轉會")):
                    s17_fail("轉會分頁切不過去")
                    return n
                tabs_alt.append("轉會")
                pg.wait_for_timeout(2000)
                n += s17_scan("轉會")
                if pg.evaluate(SEL_CLICK, "#fHelp"):
                    pg.wait_for_timeout(800)
                    n += s17_scan("轉會／說明浮層")
                    pg.evaluate(SEL_CLICK, "#fHelp")
                    pg.wait_for_timeout(300)
                else:
                    s17_fail("轉會的說明鈕找不到")
                if pg.evaluate(SEL_CLICK, TR_MODE % "news") and wait_sel("#main .trRow", 10000):
                    pg.wait_for_timeout(2000)
                    # 正控制放進消息列：量不到＝這個畫面其實沒在量（預熱把 #main 藏起來、模式沒切過去…）
                    g1 = g2 = False
                    if pg.evaluate(PC_ROW):
                        pc = pg.evaluate(SCAN)
                        g1 = any("PCLIP" in x["txt"] for x in pc)
                        g2 = any("PVIS" in x["txt"] for x in pc)
                        pg.evaluate(PC_RM)
                    print("   S17 正控制（轉會消息列內）：裁切版 %s／可見溢出版 %s" % ("✓" if g1 else "✗", "✓" if g2 else "✗"))
                    if not (g1 and g2):
                        s17_fail("轉會消息的正控制失敗")
                    n += s17_scan("轉會消息")
                    if pg.evaluate(SEL_CLICK, "#main .trMore") and wait_sel("#main .trMore", 10000, "detached"):
                        pg.wait_for_timeout(2500)
                        n += s17_scan("轉會消息更早")
                    else:
                        s17_fail("轉會消息的「顯示更早」點不到或點了沒展開")
                else:
                    s17_fail("轉會的消息模式切不過去")
                if pg.evaluate(SEL_CLICK, TR_MODE % "tier") and wait_sel("#main .tbTiRows", 10000):
                    pg.wait_for_timeout(2000)
                    n += s17_scan("轉會Tier表")
                else:
                    s17_fail("轉會的 Tier 表模式切不過去")
                return n

            if not ONLY or "轉會" in ONLY:
                total += s17_pass()
                print("   S17（年份 %s）量了 %d 個畫面：%s" % (S17_YEAR, len(s17_done), "、".join(s17_done) or "（無）"))
            miss = [t for t in tabs_off if t not in tabs_alt]
            cov = [t for t in tabs_off if t in tabs_alt]
            if cov:
                print("   當年隱藏、改由 S17 那一趟量到的分頁：" + "、".join(cov))
            if miss:
                print("   ⚠ 分頁籤點了沒切過去、也沒有別的路量到：" + "、".join(miss))
                bad_ctrl.append("%dx%d 分頁沒量到：%s" % (W, H, "、".join(miss)))
            pg.close()
        br.close()
        print("\n合計 %d 筆" % total)
        if bad_ctrl:
            print("⚠ 掃描器不可信：" + "；".join(bad_ctrl) + "（離開碼 3，重跑一次）")
            code = 3
        else:
            code = 0
finally:
    srv.kill()
sys.exit(code)
