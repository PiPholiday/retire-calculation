"""網站基本檢查：python3 tests/smoke.py（需要 playwright 和 chromium）

數字全部是虛構的，而且用手就能驗算。改完任何一頁都要跑，全部 OK 才能給使用者看。
外部網路一律擋掉，匯率用假資料，所以離線也能跑。
"""
import json
import pathlib
import sys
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


def open_page(browser, url, key=None, state=None, width=390, fx=None):
    """fx=None 表示抓不到匯率；給數字就回傳那個匯率。"""
    ctx = browser.new_context(viewport={"width": width, "height": 900})
    page = ctx.new_page()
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

    p = open_page(b, REBAL, fx=31.5)
    check("匯率：自動抓取", p.locator("#fx").input_value() == "31.5" and "自動抓取" in text(p, "#fxSt"), text(p, "#fxSt"))
    check("連網：只連匯率來源", all(any(h in u for h in FX_HOSTS) for u in p.outside), p.outside)
    p = open_page(b, REBAL)
    check("匯率：抓不到時請使用者自己填", "自己填" in text(p, "#fxSt"), text(p, "#fxSt"))

    # ---- 退休試算 ----
    p = open_page(b, INDEX, "parents-retire-v1", retire_state())
    k = text(p, "#kpis")
    check("照平均走：120 萬撐 10 年＝每月 10,000", "10,000 元" in k, k)
    # 保守版股票每年少 2 個百分點：全部放股票、填 2% 就等於不賺不賠，答案和下面只有活存的一樣是 9,800
    ks = text(open_page(b, INDEX, "parents-retire-v1", retire_state(cash="", stock=1200000, rStock=2)), "#kpis")
    check("建議花費：股票少算 2 個百分點", "9,800 元" in ks, ks)
    # 保守版物價每年多 0.3%：1 ＋ 1.003 ＋ … ＋ 1.003^9 ＝ 10.136，120 萬 ÷ 12 ÷ 10.136 ＝ 9,866，取到百元
    check("建議花費：保守版每月 9,800", "9,800 元" in k, k)
    check("股市很差：沒有股票打 8 折＝8,000", "每月 8,000 元以內" in k, k)
    v = text(p, "#verdict")
    check("結論：只有照平均走才夠時，寫勉強夠用", "勉強夠用" in v and "降到 每月 9,800 元" in v, v)
    check("退休試算完全不連網", p.outside == [], p.outside)

    p = open_page(b, INDEX, "parents-retire-v1", retire_state(cash=200000, stock=1000000))
    a = text(p, "#alerts")
    check("有股票才提醒大跌隔年少花 1 成", "少花 1 成" in text(p, "#kpis") and "少花 1 成" not in k, k)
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
    check("股市很差：不低於已經在領的勞保 21,297", "每月 21,200 元以內" in text(p, "#kpis"), text(p, "#kpis"))

    p = open_page(b, INDEX, "parents-retire-v1", retire_state())
    n = p.locator("#book li").count()
    p.click("#bookAll")
    check("存摺內頁：每年都列＝10 筆", n < 10 and p.locator("#book li").count() == 10, n)
    p.click("#clearAll")
    check("清空：按一次還在", p.locator("#cash").input_value() == "1,200,000")
    p.click("#clearAll")
    check("清空：按兩次才清掉", p.locator("#cash").input_value() == "")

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
    p = open_page(b, INDEX)
    p.click(".pnav a >> text=資產再平衡")
    check("退休試算 → 再平衡", p.url.endswith("rebalance.html"), p.url)
    p.click(".pnav a >> text=退休金試算")
    check("再平衡 → 退休試算", p.url.endswith("index.html"), p.url)
    b.close()

print("\n全部通過" if not fails else f"\n{len(fails)} 項失敗")
sys.exit(1 if fails else 0)
