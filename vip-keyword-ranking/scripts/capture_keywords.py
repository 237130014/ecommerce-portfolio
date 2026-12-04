import argparse
import json
import math
import sys
import time
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from websocket import create_connection

SKILLS_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SKILLS_DIR / "vip-sales-ranking/scripts"))
import capture_rankings as ranking

ROUTE = "/industry/hotwords"
RANKING_URL = "https://compass.vip.com/frontend/index.html#" + ROUTE
BRAND = "唯一winy"
SHEETS = ["银项链", "银耳饰", "银手镯", "银手链", "银戒指"]
HEADERS = ["排名", "搜索词主分类", "关键词", "搜索UV指数", "搜索UV指数涨幅", "搜索点击率指数", "机会指数", "成交金额指数", "销售量指数"]
JS = r"""
const visible = e => {
  if (!e || !e.getClientRects().length) return false;
  const style = getComputedStyle(e);
  return style.visibility === 'visible' && style.display !== 'none' && Number(style.opacity) !== 0;
};
const all = (sel, root=document) => [...root.querySelectorAll(sel)].filter(visible);
const txt = e => e?.innerText.trim() || '';
"""
class KeywordPage(ranking.BrowserPage):
    def __init__(self, port, navigate=False):
        ranking.BASE = f"http://127.0.0.1:{port}"
        if not ranking.http_json("/json/version").get("Browser", "").startswith(("Chrome/", "Edg/")):
            raise RuntimeError("Expected dedicated browser session")
        compass_tabs = []
        ranking_tabs = []
        for tab in ranking.http_json("/json/list"):
            url = urlsplit(tab.get("url", ""))
            if (tab.get("type") == "page" and url.scheme == "https"
                    and url.netloc == "compass.vip.com" and url.path == "/frontend/index.html"):
                compass_tabs.append(tab)
                if url.fragment.split("?")[0] == ROUTE:
                    ranking_tabs.append(tab)
        tabs = ranking_tabs or (compass_tabs if navigate else [])
        if len(tabs) != 1:
            raise RuntimeError("Open exactly one authorized Compass tab or use its single search ranking tab")
        endpoint = tabs[0]["webSocketDebuggerUrl"]
        address = urlsplit(endpoint)
        if address.scheme != "ws" or address.netloc != f"127.0.0.1:{port}":
            raise RuntimeError("Unexpected browser endpoint")
        self.socket = create_connection(endpoint, timeout=10, suppress_origin=True)
        self.seq = 0
        self.call("Page.enable")
        if not ranking_tabs:
            self.call("Page.navigate", url=RANKING_URL)

    def js(self, body):
        return self.read("(() => {" + JS + body + "})()")

    def select(self, selector, label=None):
        body = f"const options=all({json.dumps(selector)});"
        if label is not None:
            body += f"const matches=options.filter(e=>txt(e)==={json.dumps(label)});"
        else:
            body += "const matches=options;"
        body += "if (matches.length!==1 || matches[0].disabled) return false; matches[0].click(); return true;"
        require(lambda: self.js(body), f"Control unavailable: {selector} {label}")

def require(fn, message, seconds=15, delay=0.15):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        result = fn()
        if result:
            return result
        time.sleep(delay)
    raise RuntimeError(message)

def out(data):
    print(json.dumps(data, ensure_ascii=False), flush=True)

STATE = r"""
const digits = e => Number(txt(e).replace(/[^\d]/g,''));
const pager = all('.el-pagination')[0];
const table = all('table.search-ranking-table')[0];
const types = [...document.querySelectorAll('.sw-select-div .el-select-dropdown__list')][0];
return {
  route: location.hash.slice(1).split('?')[0],
  brand: document.querySelector('input[placeholder="请选择品牌"]')?.value,
  dates: document.body.innerText.match(/\d{4}-\d\d-\d\d\s*~\s*\d{4}-\d\d-\d\d/g)?.slice(0,2) || [],
  period: all('.el-dropdown-link').map(txt),
  categories: all('.el-cascader__tags .el-tag span').map(txt).filter(Boolean),
  types: types ? [...types.querySelectorAll('li')].map(e=>[e.textContent.trim(),e.classList.contains('selected')]) : [],
  season: [...document.querySelectorAll('.sw-select-div .el-select-dropdown__list')][1]?.querySelectorAll('li.selected').length ?? 0,
  headers: table ? all('thead th',table).map(txt) : [],
  rows: table ? all('tbody tr',table).map(tr => [...tr.cells].slice(0,9).map(txt)) : [],
  page: pager ? digits(pager.querySelector('li.number.active')) : 0,
  size: pager ? Number(pager.querySelector('.el-pagination__sizes input')?.value.match(/^\d+/)?.[0] || 0) : 0,
  total: pager ? digits(pager.querySelector('.el-pagination__total')) : null,
  nextDisabled: pager?.querySelector('.btn-next')?.disabled,
  loading: all('.el-loading-mask').length !== 0
};
"""
def scope(state, dates):
    return (
        state["route"] == ROUTE and state["brand"] == BRAND
        and state["dates"] == dates and state["period"] == ["最近7天", "环比"]
        and len(state["types"]) == 8 and all(selected for _, selected in state["types"])
        and state["season"] == 0 and state["headers"][:9] == HEADERS
    )

def toggle_category(page, label, selected):
    return page.js(f"""
const matches=all('.el-cascader-node').filter(e=>txt(e.querySelector('.el-cascader-node__label'))==={json.dumps(label)});
if (matches.length!==1) return false;
const node=matches[0], input=node.querySelector('input[type=checkbox]');
if (!input || input.disabled) return false;
if (input.checked!=={json.dumps(selected)}) node.querySelector('.el-checkbox__inner').click();
return true;
""")

def checked_categories(page):
    return page.js("""
return all('.el-cascader-node').filter(e=>!e.querySelector('.el-cascader-node__postfix') &&
    e.querySelector('.el-checkbox__original')?.checked).map(e=>txt(e.querySelector('.el-cascader-node__label')));
""")

def open_jewelry_branch(page, depth):
    return page.js(f"""
const menu=all('.el-cascader-menu')[{depth}];
if (!menu) return false;
const node=all('.el-cascader-node',menu).find(e=>txt(e.querySelector('.el-cascader-node__label'))==='珠宝首饰');
const branch=node?.querySelector('.el-cascader-node__postfix');
if (!branch) return false;
branch.click();
return true;
""")

def set_category(page, category):
    current = page.js(STATE)["categories"]
    full = ranking.PREFIX + category
    if current == [full]:
        return
    if current and not current[0].startswith(ranking.PREFIX):
        raise RuntimeError("Select one item under 珠宝首饰 → 珠宝首饰 before retrying")
    if not page.js("return all('.el-cascader-menu').length;"):
        page.select('.el-cascader .el-input__inner')
    if not page.js("return all('.el-cascader-menu').length === 3;"):
        require(lambda: open_jewelry_branch(page, 0), "Jewelry root category not available")
        require(lambda: open_jewelry_branch(page, 1), "Jewelry subcategory not available")
    require(lambda: page.js("return all('.el-cascader-menu').length === 3;"), "Jewelry leaves did not open")
    checked = checked_categories(page)
    require(lambda: toggle_category(page, category, True), f"Category checkbox missing: {category}")
    require(lambda: category in checked_categories(page), f"New category did not become selected: {category}")
    require(lambda: not page.js(STATE)["loading"], f"Category update did not finish: {category}")
    for old in checked:
        if old != category:
            require(lambda: toggle_category(page, old, False), f"Previous category checkbox missing: {old}")
    require(lambda: page.js(STATE)["categories"] == [full], f"Category selection did not commit: {category}")
    if page.js("return all('.el-cascader-menu').length;"):
        page.select('.el-cascader .el-input__inner')

def page_size(page):
    initial_size = page.js(STATE)["size"]
    if initial_size and initial_size != 100:
        if not page.js("return all('.el-select-dropdown__item').some(e=>txt(e)==='100条/页');"):
            page.select('.el-pagination__sizes input')
        page.select('.el-select-dropdown__item', '100条/页')
        require(lambda: page.js(STATE)["size"] == 100, "Page size did not become 100")

def settled(page, category, dates, number, total=None):
    previous = None
    latest = None

    def sample():
        nonlocal previous, latest
        latest = page.js(STATE)
        if latest["loading"] or not scope(latest, dates):
            previous = None
            return
        if latest["categories"] != [ranking.PREFIX + category] or latest["page"] != number or latest["size"] != 100:
            previous = None
            return
        count = latest["total"]
        if count is None or (total is not None and count != total):
            previous = None
            return
        first = (number - 1) * latest["size"] + 1
        last = min(number * latest["size"], count)
        rows = latest["rows"]
        if (
            len(rows) != max(0, last - first + 1)
            or latest["nextDisabled"] != (last == count)
            or (rows and all(row[4] == "--" for row in rows))
            or any(len(row) != 9 or row[0] != str(rank) or row[1] != category or not row[2]
                   for rank, row in enumerate(rows, first))
        ):
            previous = None
            return
        if rows == previous:
            return latest
        previous = rows

    try:
        return require(sample, f"Could not confirm complete ranking: {category}, page {number}",
                       seconds=25, delay=0.35)
    except RuntimeError:
        if latest:
            out({k: (v[:2] if k == "rows" else v) for k, v in latest.items()})
        raise

def inspect_page(page):
    state = require(lambda: page.js(STATE) if page.js(
        "return location.hash.slice(1).split('?')[0]==='/industry/hotwords' && !!document.querySelector('input[placeholder=请选择品牌]');"
    ) else None, "Search ranking filters did not load; check the authorized Compass session")
    return {key: value for key, value in state.items() if key != "rows"}

def select_week(page):
    initial = inspect_page(page)
    if initial.get("brand") != BRAND:
        raise RuntimeError(f"Expected brand {BRAND}; found {initial.get('brand')}")
    if initial["period"] and initial["period"][0] != "最近7天":
        page.select(".el-dropdown-link", initial["period"][0])
        page.select(".el-dropdown-menu__item", "最近7天")
    return require(
        lambda: state if (state := inspect_page(page))["period"] == ["最近7天", "环比"] and len(state["dates"]) == 2 else None,
        "Expected 最近7天 and 环比; check the comparison selector",
    )

def collect(page, run_dir):
    initial = select_week(page)
    dates = initial["dates"]
    if len(dates) != 2 or not scope(initial, dates):
        raise RuntimeError("Expected existing seven-day, all-keyword ranking for 唯一winy")
    current_dates, comparison_dates = [
        [date.fromisoformat(part.strip()) for part in period.split('~')] for period in dates
    ]
    if any((end - start).days != 6 for start, end in (current_dates, comparison_dates)) or (
        current_dates[0] - comparison_dates[1]
    ).days != 1:
        raise RuntimeError(f"Expected consecutive, non-overlapping seven-day intervals: {dates}")
    if page.js("return all('.el-cascader-menu').length;"):
        page.select('.el-cascader .el-input__inner')
    result = {"brand": BRAND, "period": dates[0], "comparison": dates[1], "sheets": []}
    run_dir.mkdir(parents=True, exist_ok=True)
    checkpoint = run_dir / "capture.json"
    if checkpoint.exists():
        saved = json.loads(checkpoint.read_text(encoding="utf-8"))
        if any(saved[key] != result[key] for key in ("brand", "period", "comparison")):
            raise RuntimeError("Checkpoint and current ranking have different filters")
        result["sheets"] = saved["sheets"]

    for index, ((_, category), sheet) in enumerate(zip(ranking.CATEGORIES, SHEETS)):
        if index < len(result["sheets"]):
            entry = result["sheets"][index]
            if entry["name"] != sheet or entry["category"] != category or entry["total"] != len(entry["rows"]) or any(
                row[0] != str(rank) or row[1] != category for rank, row in enumerate(entry["rows"], 1)
            ):
                raise RuntimeError(f"Invalid category checkpoint: {category}")
            out({"sheet": sheet, "total": entry["total"], "status": "verified-checkpoint"})
            continue
        set_category(page, category)
        page_size(page)
        pager = page.js(STATE)
        if pager["page"] != 1:
            page.select('.el-pagination li.number', '1')
        current = settled(page, category, dates, 1)
        count = current["total"]
        pages = max(1, math.ceil(count / current["size"]))
        data = current["rows"][:]
        out({"sheet": sheet, "page": 1, "pages": pages, "rows": len(data), "total": count})
        for number in range(2, pages + 1):
            page.select('.el-pagination button.btn-next:not(:disabled)')
            current = settled(page, category, dates, number, count)
            data.extend(current["rows"])
            out({"sheet": sheet, "page": number, "pages": pages, "rows": len(data), "total": count})
        if len(data) != count:
            raise RuntimeError(f"Row count disagrees with the page total: {category}")
        result["sheets"].append({"name": sheet, "category": category, "total": count, "rows": data})
        ranking.save_json(checkpoint, result)

def main():
    parser = argparse.ArgumentParser(description="Capture authorized Vipshop search keyword rankings")
    parser.add_argument("--port", type=int, required=True, help="Verified local Chrome or Edge debugging port")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--open", action="store_true", help="Open the search ranking and verify its filters")
    mode.add_argument("--inspect", action="store_true", help="Read the current search ranking filters")
    mode.add_argument("--run-dir", type=Path, help="Capture all five categories to this run directory")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    with_page = KeywordPage(args.port, navigate=not args.inspect)
    try:
        if args.run_dir:
            collect(with_page, args.run_dir)
        else:
            out(inspect_page(with_page))
    finally:
        with_page.socket.close()


if __name__ == "__main__":
    main()
