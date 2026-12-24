"""網站基本檢查：python3 tests/smoke.py（需要 playwright 和 chromium）

數字全部是虛構的，而且用手就能驗算。改完任何一頁都要跑，全部 OK 才能給使用者看。
外部網路一律擋掉，匯率用假資料，所以離線也能跑。
"""
import json
import pathlib
import sys
import tempfile
from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
INDEX = (ROOT / "index.html").as_uri()
REBAL = (ROOT / "rebalance.html").as_uri()
FX_HOSTS = ("cdn.jsdelivr.net", "latest.currency-api.pages.dev", "open.er-api.com")
fails = []


def check(name, ok, got=""):
    print(("OK   " if ok else "FAIL ") + name + ("" if ok else f"  → 實際：{got}"))
    if not ok:
        fails.append(name)


def open_page(browser, url, key=None, state=None, width=390, fx=None, now=None):
    """fx=None 表示抓不到匯率；給數字就回傳那個匯率。now 是假裝今天是哪天。"""
    ctx = browser.new_context(viewport={"width": width, "height": 900}, timezone_id="Asia/Taipei")
    page = ctx.new_page()
    if now:
        page.clock.install(time=now)
    page.errors, page.outside = [], []
    page.on("pageerror", lambda e: page.errors.append(str(e)))

    def route(r):
        u = r.request.url
        if not u.startswith("http"):
            return r.continue_()
        page.outside.append(u)
        if fx:
            return r.fulfill(status=200, content_type="application/json",
                             headers={"access-control-allow-origin": "*"},
                             body=json.dumps({"date": "2026-01-02", "usd": {"twd": fx}}))
        return r.abort()

    page.route("**/*", route)
    if key:
        page.add_init_script("if(!localStorage.getItem(%s))localStorage.setItem(%s,%s)" % (
            json.dumps(key), json.dumps(key), json.dumps(json.dumps(state))))
    page.goto(url)
    page.wait_for_timeout(300)
    return page


def text(page, sel):
    return page.locator(sel).inner_text()


def raw(page, sel):
    """收起來的說明也讀得到"""
    return page.locator(sel).text_content()


def hold(name, amt, cur="TWD", buy=True, sp=""):
    return {"name": name, "cur": cur, "amt": amt, "buy": buy, "sp": sp}


def cat(name, kind, tgt, amt="", items=(), cur="TWD", sub=False):
    return {"name": name, "cur": cur, "kind": kind, "amt": amt, "tgt": tgt, "items": list(items), "sub": sub}


def rebal_state(mode="full", new="", sub=False):
    # 總資產 100 萬：活存 10 萬、台股 60 萬、美股 US$10,000（匯率 30 ＝ 30 萬）
    return {"mode": mode, "newMoney": new, "thr": "",
            "fx": {"rate": 30, "at": "", "src": "", "manual": True},
            "cats": [cat("台幣活存", "cash", 10, amt=100000),
                     cat("台股", "stock", 45, items=[hold("A", 600000)]),
                     cat("美股", "stock", 45, cur="USD", sub=sub,
                         items=[hold("B", 10000, "USD", True, 50), hold("C", 0, "TWD", False, 50)])]}


def retire_state(**kw):
    # 單人 65 歲已退休、算到 75 歲、利率和通膨都是 0、只有活存 120 萬 → 每月剛好可花 1 萬
    s = {"mode": "single", "name1": "", "name2": "", "endAge": 75, "dadAge": 65, "dadRet": 65,
         "momAge": "", "momRet": "", "cash": 1200000, "td": "", "stock": "", "incomes": [], "exps": [], "saves": [],
         "lp": {k: {"has": "no", "how": "est", "sal": "", "yrs": "", "age": "", "amt": ""} for k in ("dad", "mom")},
         "ltc": {"type": "", "cost": "", "yrs": ""}, "expPre": 10000, "expPreUnit": "m", "expPost": "",
         "expPostUnit": "m", "reserve": "", "legacy": "", "rCash": 0, "rTd": 0, "rStock": 0, "inf": 0,
         "real": True, "spendMode": "zero"}
    s.update(kw)
    return s


with sync_playwright() as pw:
    b = pw.chromium.launch()

    # ---- 再平衡 ----
    p = open_page(b, REBAL, "rebalance-v3", rebal_state())
    plan = text(p, "#plan")
    check("賣多買少：台股 60%→45%，賣 15 萬", "賣 15 萬" in plan, plan)
    check("賣多買少：美股買 15 萬，只分給有勾「買」的 B（US$5,000）", "US$5,000" in plan and "不買" in plan, plan)

    p = open_page(b, REBAL, "rebalance-v3", rebal_state("new", 100000))
    plan = text(p, "#plan")
    check("只用新資金：10 萬全給最不足的美股，沒有任何賣出", "買 10 萬" in plan and "賣 " not in plan, plan)
    check("只用新資金：買完仍超標要提醒", "還超出容許範圍" in text(p, "#alerts"), text(p, "#alerts"))

    p = open_page(b, REBAL, "rebalance-v3", rebal_state("full", "", sub=True))
    plan = text(p, "#plan")
    # 美股調整後 45 萬，B、C 各半 22.5 萬：B 從 30 萬賣 7.5 萬（US$2,500），C 買 22.5 萬
    check("類別內也設比例：照各檔比例分", "US$2,500" in plan and "買 22.5 萬" in plan, plan)

    # 小類別：黃金目標 5%、只剩 2%。差 3 點沒超過 ±5，但超過目標的一半（±2.5），要補 3 萬回到 5 萬
    st = rebal_state()
    st["cats"] = [cat("台幣活存", "cash", 45, amt=480000), cat("台股", "stock", 50, items=[hold("A", 500000)]),
                  cat("黃金", "stock", 5, items=[hold("G", 20000)])]
    p = open_page(b, REBAL, "rebalance-v3", st)
    check("小類別：目標 5% 只剩 2% 就要提醒，補 3 萬", "建議調整" in text(p, "#verdict") and "買 3 萬" in text(p, "#plan"),
          text(p, "#verdict") + text(p, "#plan"))

    # 台股 52% 超過 45%±5，但投入 10 萬後是 52÷110＝47.3%，補得回來就不用賣
    st = rebal_state("full", 100000)
    st["cats"][1]["items"][0]["amt"] = 520000
    st["cats"][2]["items"][0]["amt"] = 380000 / 30
    p = open_page(b, REBAL, "rebalance-v3", st)
    check("先用新的錢：補得回來就不叫人賣", "不用賣" in text(p, "#verdict") and "賣 " not in text(p, "#plan"),
          text(p, "#verdict") + text(p, "#plan"))

    # 活存 10 萬 → 目標 10%（10.1 萬），只差 1,000 元，提醒可以先不動
    st = rebal_state()
    st["cats"][1]["items"][0]["amt"] = 610000
    p = open_page(b, REBAL, "rebalance-v3", st)
    check("太小的買賣：提醒可以先不動", "「台幣活存」的買賣不到 3,000 元" in text(p, "#alerts"), text(p, "#alerts"))

    p = open_page(b, REBAL, fx=31.5)
    check("匯率：自動抓取", p.locator("#fx").input_value() == "31.5" and "自動抓取" in text(p, "#fxSt"), text(p, "#fxSt"))
    check("連網：只連匯率來源", all(any(h in u for h in FX_HOSTS) for u in p.outside), p.outside)
    p = open_page(b, REBAL)
    check("匯率：抓不到時請使用者自己填", "自己填" in text(p, "#fxSt"), text(p, "#fxSt"))

    # ---- 退休試算 ----
    p = open_page(b, INDEX, "parents-retire-v1", retire_state())
    k, k2, n0 = text(p, "#kpis"), raw(p, "#kpis2"), raw(p, "#notes")
    check("照平均走：120 萬撐 10 年＝每月 10,000", "10,000 元" in k2, k2)
    # 保守版股票每年少 2 個百分點：全部放股票、填 2% 就等於不賺不賠，答案和下面只有活存的一樣是 9,800
    ks = text(open_page(b, INDEX, "parents-retire-v1", retire_state(cash="", stock=1200000, rStock=2)), "#kpis")
    check("建議花費：股票少算 2 個百分點", "9,800 元" in ks, ks)
    # 保守版物價每年多 0.3%：1 ＋ 1.003 ＋ … ＋ 1.003^9 ＝ 10.136，120 萬 ÷ 12 ÷ 10.136 ＝ 9,866，取到百元
    check("建議花費：保守版每月 9,800", "9,800 元" in k, k)
    check("股市很差：沒有股票打 8 折＝8,000", "每月 8,000 元以內" in k2, k2)
    v = text(p, "#verdict")
    check("結論：只有照平均走才夠時，寫勉強夠用", "勉強夠用" in v and "降到 每月 9,800 元" in v, v)
    check("退休試算完全不連網", p.outside == [], p.outside)

    p = open_page(b, INDEX, "parents-retire-v1", retire_state(cash=200000, stock=1000000))
    a = text(p, "#alerts")
    check("有股票才提醒大跌隔年少花 1 成", "先少花 1 成" in raw(p, "#notes") and "先少花 1 成" not in n0, n0)
    check("提醒最多露出三則", p.locator("#alerts > .alert").count() <= 3, a)
    check("股票比例高：有提醒，而且連到再平衡", p.locator("#alerts a[href='rebalance.html']").count() == 1, a)

    lp = retire_state()["lp"]
    lp["dad"] = {"has": "yes", "how": "est", "sal": 45800, "yrs": 30, "age": 65, "amt": ""}
    p = open_page(b, INDEX, "parents-retire-v1", retire_state(lp=lp))
    check("勞保：45,800 × 30 年 × 1.55% ＝ 21,297", "21,297" in text(p, "#lpWrap"), text(p, "#lpWrap"))

    # 提早退休要扣勞保年資。60 歲、每月花 2 萬、0 利率、算到 75 歲，原定 65 歲退休、年資 30 年。
    # 現在就退休：年資剩 25 年，月領 17,748，領勞保後每年補（20,000－17,748）× 12 ＝ 27,024
    # 物價每年 0.3%：前 5 年 24 萬 × 5.030 ＋ 後 10 年 27,024 × 10.289 ＝ 約 1,485,300（照平均走只要 1,470,240）
    for cash, ok in ((1480000, False), (1490000, True)):
        p = open_page(b, INDEX, "parents-retire-v1", retire_state(dadAge=60, dadRet=65, cash=cash, expPre=20000, lp=lp))
        v = text(p, "#verdict")
        check(f"提早退休：{cash:,} 元{'夠' if ok else '不夠'}現在就退休", ("現在就退休" in v) == ok, v)

    p = open_page(b, INDEX, "parents-retire-v1", retire_state(cash=1000000, expPre=24000, lp=lp, endAge="", rCash="", rTd="", rStock="", inf=""))
    check("股市很差：不低於已經在領的勞保 21,297", "每月 21,200 元以內" in raw(p, "#kpis2"), raw(p, "#kpis2"))

    p = open_page(b, INDEX, "parents-retire-v1", retire_state())
    n = p.locator("#book li").count()
    p.click("#bookAll")
    check("存摺內頁：每年都列＝10 筆", n < 10 and p.locator("#book li").count() == 10, n)
    p.click("#clearAll")
    check("清空：按一次還在", p.locator("#cash").input_value() == "1,200,000")
    p.click("#clearAll")
    check("清空：按兩次才清掉", p.locator("#cash").input_value() == "")

    # 想留下 60 萬：保守版物價 10 年漲到 1.003^10 ＝ 1.0304 倍，要留 618,250，剩 581,750 ÷ 12 ÷ 10.136 ＝ 4,782，取到百元
    p = open_page(b, INDEX, "parents-retire-v1", retire_state(legacy=600000, expPre=4700))
    k, v = text(p, "#kpis"), text(p, "#verdict")
    check("想留下的錢：建議花費有先留起來，跟結論一致", "4,700 元" in k and "錢可以用到 75 歲" in v, k + v)
    st = retire_state(dadAge=60, lp=lp, incomes=[{"kind": "work", "name": "薪水", "amt": 40000, "unit": "m", "who": "dad"}])
    check("還在上班、沒填勞退：說明還沒算", "還沒算勞退" in text(open_page(b, INDEX, "parents-retire-v1", st), "#kpis"))

    # 60 歲、65 歲退休、有 10 萬、預備金 20 萬、收支打平：退休前就低於預備金，不能同時說「不夠」又說「有餘裕」
    st = retire_state(dadAge=60, dadRet=65, cash=100000, reserve=200000, expPre=10000, expPost=100,
                      incomes=[{"kind": "other", "name": "房租", "amt": 11000, "unit": "m", "who": "dad", "from": "", "to": ""}])
    p = open_page(b, INDEX, "parents-retire-v1", st)
    check("退休前就動到預備金：不寫有餘裕", "可能不夠" in text(p, "#verdict") and "問題是退休前" in text(p, "#kpis"), text(p, "#verdict") + text(p, "#kpis"))

    # ---- 記一筆、跟上次比、備份 ----
    BOOK = "()=>JSON.parse(localStorage.getItem('retire-book-v1')||'null')"
    rec, saved = lambda pg, t: pg.click(f"#rec button >> text={t}"), lambda pg: (pg.evaluate(BOOK) or {"list": []})["list"]
    p = open_page(b, INDEX, "parents-retire-v1", retire_state(name1="<img src=x>"), now="2026-12-24T10:00:00+08:00")
    check("還沒記過：先看到表單，沒有自動記", p.locator("#cash").is_visible() and saved(p) == [])
    rec(p, "記一筆")
    li, r1 = text(p, "#recs li"), saved(p)
    check("記一筆：總額 120 萬、每月最多 9,800、打算花 10,000", len(r1) == 1 and r1[0]["r"]["total"] == 1200000
          and all(x in li for x in ("2026 年 12 月", "120 萬", "9,800", "打算花 10,000")), li)
    check("記完：表單收起來，提醒要備份", not p.locator("#cash").is_visible() and "還沒備份" in text(p, "#rec"), text(p, "#rec"))
    rec(p, "更新數字")
    p.fill("#cash", "1100000")
    rec(p, "記一筆")
    check("同一個月再記：先問，不會直接蓋掉", "這個月已經記過一筆" in text(p, "#rec") and len(saved(p)) == 1, text(p, "#rec"))
    rec(p, "更新那筆")
    check("更新那筆：還是一筆，數字換新", [x["r"]["total"] for x in saved(p)] == [1100000], saved(p))
    rec(p, "更新數字")
    p.fill("#cash", "1200000")
    rec(p, "記一筆")
    rec(p, "另外記一筆")
    check("另外記一筆：兩筆都在", [x["r"]["total"] for x in saved(p)] == [1100000, 1200000], saved(p))

    # 一年後：66 歲、130 萬。130 萬 ÷ 12 ÷（1 ＋ … ＋ 1.003^8 ＝ 9.1085）＝ 11,893，取到百元，比上次多 2,000
    # 上次估一年後是 120 萬 － 12 萬 ＝ 108 萬
    p.clock.set_system_time("2027-12-24T12:00:00+08:00")
    p.reload()
    p.wait_for_timeout(300)
    check("一年後回來：先看狀況，表單收著", "1 年前" in text(p, "#resSub") and not p.locator("#cash").is_visible(), text(p, "#resSub"))
    rec(p, "更新今年的數字")
    check("一年後更新：年紀自動加 1", p.locator("#dadAge").input_value() == "66" and "加 1 歲" in text(p, "#ageNote"), text(p, "#ageNote"))
    check("更新時旁邊寫上次多少", "上次 120 萬" in text(p, "[data-wan=cash]"), text(p, "[data-wan=cash]"))
    p.fill("#cash", "1300000")
    c = text(p, "#cmp")
    check("跟上次比：總額多 10 萬、每月多 2,000", "多 10 萬" in c and "多 2,000 元" in c, c)
    c = raw(p, "#cmp details")
    check("跟上次比：列出改了哪些、上次估多少", "1,200,000 元 → 1,300,000 元" in c and "會有 108 萬，實際是 130 萬" in c, c)
    check("算法沒改就不提", "改過算法" not in c, c)
    rec(p, "記一筆")
    check("新的一筆排在最後", "130 萬" in p.locator("#recs li").last.inner_text() and len(saved(p)) == 3)

    # 備份：兩頁一起存，換一台讀回來要一模一樣
    p.evaluate("s=>localStorage.setItem('rebalance-v3',JSON.stringify(s))", rebal_state())
    with p.expect_download() as d:
        rec(p, "存備份檔")
    bk = pathlib.Path(tempfile.mkdtemp()) / "backup.json"
    d.value.save_as(bk)
    check("備份檔名有日期", d.value.suggested_filename == "退休存摺備份-2027-12-24.json", d.value.suggested_filename)
    check("備份後記下日期", "備份 2027/12/24" in text(p, "#resSub"), text(p, "#resSub"))
    rec(p, "沒看到檔案")
    check("沒看到檔案：不能當成備份過", "還沒備份" in text(p, "#resSub") and "沒存成" in text(p, "#rec"), text(p, "#rec"))
    KEYS = "()=>['parents-retire-v1','retire-book-v1','rebalance-v3'].map(k=>{const o=JSON.parse(localStorage.getItem(k));if(o)delete o.bk;return o})"
    p.wait_for_timeout(500)
    want = p.evaluate(KEYS)
    q = open_page(b, INDEX, now="2027-12-25T10:00:00+08:00")
    q.set_input_files("#impFile", bk)
    q.wait_for_timeout(200)
    check("讀回：先說裡面有什麼，還沒動資料", "3 筆紀錄" in text(q, "#impBox") and saved(q) == [], text(q, "#impBox"))
    q.click("#impBox >> text=讀回來")
    q.wait_for_timeout(600)
    check("讀回：兩頁的資料和紀錄都一樣", q.evaluate(KEYS) == want, q.evaluate(KEYS))
    check("讀回後：直接看到狀況", "備份 2027/12/24" in text(q, "#resSub") and "130 萬" in text(q, "#recs"), text(q, "#resSub"))
    check("名字裡的符號只當文字", q.locator("main img").count() == 0)
    q.goto(REBAL)
    q.wait_for_timeout(300)
    check("讀回後：再平衡頁照常", "賣 15 萬" in text(q, "#plan"), text(q, "#plan"))
    q.goto(INDEX)
    for name, body in (("不是備份的檔案", "hello"), ("別的 JSON", '{"a":1}'), ("內容壞掉的", '{"app":"retire-calculation","fmt":1,"at":1800000000000,"data":{"parents-retire-v1":{"x":1}}}')):
        bad = bk.with_name("bad.json")
        bad.write_text(body, encoding="utf-8")
        q.set_input_files("#impFile", bad)
        q.wait_for_timeout(150)
        check(f"讀回{name}：說讀不到，資料不動", "讀不到" in text(q, "#impBox") and q.evaluate(KEYS) == want, text(q, "#impBox"))
    q.set_input_files("#impFile", bk)
    q.wait_for_timeout(150)
    check("已經有資料時：說清楚會蓋掉什麼", "蓋掉這台裝置的現在填的數字、3 筆紀錄（最新是 2027 年 12 月 24 日）、資產再平衡的資料" in text(q, "#impBox"), text(q, "#impBox"))
    with q.expect_download():
        q.click("#impBox >> text=先備份現在的")
    check("讀回前可以先備份現在的，資料不動", q.evaluate(KEYS) == want and q.locator("#impBox").is_visible())
    q.click("#impBox >> text=先不要")

    # 清空只清填的數字；重填到一半表單不能自己收起來
    q.click("#clearAll")
    q.click("#clearAll")
    q.wait_for_timeout(500)
    check("清空：紀錄還在", len(saved(q)) == 3 and q.locator("#cash").is_visible())
    q.click("[data-seg=mode] [data-v=single]")
    for i, x in (("dadAge", "66"), ("dadRet", "66"), ("cash", "1000000"), ("expPre", "9000")):
        q.fill("#" + i, x)
    check("清空後重填：填完表單還開著", q.locator("#cash").is_visible() and "多" in text(q, "#cmp"), text(q, "#cmp"))
    q.click("#updBack")
    check("用回上次的：130 萬", "130 萬" in text(q, "#recs") and "還沒記下來" not in text(q, "#rec"), text(q, "#rec"))
    q.click("#recEdit")
    q.locator("#recs .rm").first.click()
    check("刪紀錄：按一次還在", len(saved(q)) == 3)
    q.locator("#recs .rm").first.click()
    check("刪紀錄：按兩次才刪", len(saved(q)) == 2)
    check("記錄和備份都不連網、沒有程式錯誤", p.outside == [] and not p.errors + q.errors, (p.outside, p.errors, q.errors))
    for w in (360, 1280):
        q.set_viewport_size({"width": w, "height": 900})
        q.wait_for_timeout(250)
        check(f"有紀錄 {w}px：沒有左右捲動", q.evaluate("document.documentElement.scrollWidth") <= w)

    p = open_page(b, REBAL, "rebalance-v3", rebal_state())
    check("匯率：舊資料沒有填寫日期也能用", "不知道是哪天" in text(p, "#fxSt") and p.locator("#fx").input_value() == "30", text(p, "#fxSt"))

    # ---- 版面 ----
    TOPS = "ids => new Set(ids.map(i => Math.round(document.getElementById(i).getBoundingClientRect().top))).size"
    p = open_page(b, INDEX, "parents-retire-v1", retire_state(mode="couple", momAge=60, momRet=65), width=860)
    check("對齊：存款、定存、股票三格同高", p.evaluate(TOPS, ["cash", "td", "stock"]) == 1)
    check("對齊：預備金和另外留下的錢同高", p.evaluate("()=>{document.getElementById('more').open=true}") is None
          and p.evaluate(TOPS, ["reserve", "legacy"]) == 1)
    p = open_page(b, INDEX, "parents-retire-v1", retire_state(lp=lp), width=360)
    check("對齊：手機上兩個年齡同一排", p.evaluate(TOPS, ["dadAge", "dadRet"]) == 1)
    has_how = "()=>{const l=JSON.parse(localStorage.getItem('parents-retire-v1')).lp.dad;return l.has+'/'+l.how}"
    got = []
    for v in ("no", "known", "est"):
        p.click(f"#lpWrap .src [data-v={v}]")
        p.wait_for_timeout(500)
        got.append(p.evaluate(has_how) + "/" + str(p.locator("#lpWrap .lpbody").is_visible()))
    check("勞保三選一：存法跟以前一樣", got == ["no/est/False", "yes/known/True", "yes/est/True"], got)
    check("勞保三選一：切回估算，數字還在", "21,297" in text(p, "#lpWrap"), text(p, "#lpWrap"))
    # ---- 兩頁共通 ----
    for name, url, key, st in (("退休試算", INDEX, "parents-retire-v1", retire_state(cash=200000, stock=1000000)),
                               ("再平衡", REBAL, "rebalance-v3", rebal_state())):
        for w in (360, 390, 860):
            p = open_page(b, url, key, st, width=w)
            sw = p.evaluate("document.documentElement.scrollWidth")
            check(f"{name} {w}px：沒有左右捲動、沒有程式錯誤", sw <= w and not p.errors, (sw, p.errors))
        p.reload()
        p.wait_for_timeout(300)
        check(f"{name}：重新整理後資料還在", "已載入" in text(p, "#saved"), text(p, "#saved"))
        check(f"{name}：上方切換連結都在", p.locator(".pnav a").count() == 2)
        p.emulate_media(color_scheme="dark")
        bg = p.evaluate("getComputedStyle(document.body).backgroundColor")
        check(f"{name}：裝置開深色模式也維持亮色", bg == "rgb(221, 174, 187)", bg)
    p = open_page(b, INDEX)
    p.click(".pnav a >> text=資產再平衡")
    check("退休試算 → 再平衡", p.url.endswith("rebalance.html"), p.url)
    p.click(".pnav a >> text=退休存摺")
    check("再平衡 → 退休試算", p.url.endswith("index.html"), p.url)
    b.close()

print("\n全部通過" if not fails else f"\n{len(fails)} 項失敗")
sys.exit(1 if fails else 0)
