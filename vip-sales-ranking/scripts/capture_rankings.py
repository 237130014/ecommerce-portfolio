import argparse
import json
import re
import time
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from urllib.request import ProxyHandler, build_opener

from websocket import create_connection

BASE = ""
PORT = 0
DATES = ""
LOCAL_HTTP = build_opener(ProxyHandler({}))
PERIOD = "最近7天"
CATEGORIES = [
    ("silver-necklace", "银吊坠/项链"),
    ("silver-earrings", "银耳饰"),
    ("silver-bangles", "银手镯"),
    ("silver-bracelets", "银手链/脚链"),
    ("silver-rings", "银戒指"),
]
HEADINGS = ["排名","商品信息","品牌名称","商品标签","到手价","销售额指数","销售量指数",
            "购买转化率指数","浏览流量指数","CTR指数","加购人数指数","ARPU指数"]
PREFIX = "珠宝首饰 / 珠宝首饰 / "
STATE = r"""(() => {
  const vis=e=>{
    const r=e.getBoundingClientRect(),c=getComputedStyle(e);
    return r.width>0&&r.height>0&&c.visibility==='visible'&&c.display!=='none'&&Number(c.opacity)!==0;
  };
  const pager=[...document.querySelectorAll('.el-pagination')].find(vis);
  const totalText=pager?.querySelector('.el-pagination__total')?.innerText.trim()||'';
  const total=Number(totalText.match(/\d[\d,]*/)?.[0].replace(/,/g,'')||0);
  const sizeField=[...(pager?.querySelectorAll('input')||[])].find(e=>/条\s*\/\s*页/.test(e.value));
  const table=[...document.querySelectorAll('table tbody')].filter(vis).map(body=>
    [...body.querySelectorAll(':scope > tr')].filter(vis).map(tr=>
      [...tr.querySelectorAll(':scope > td')].map(td=>{
        const col={text:td.innerText.trim()};
        const images=[...td.querySelectorAll('img')].map(i=>({url:i.currentSrc||i.src||i.getAttribute('data-src'),alt:i.alt}));
        if(images.length)col.images=images;
        return col;
      })));
  const scope=[...document.querySelectorAll('.el-cascader input')].filter(vis)
    .map(x=>x.value.trim()).filter(v=>v.includes('珠宝'));
  return {
    route:location.hash.split('?')[0],
    dateRange:(document.body.innerText||'').split(/\r?\n/).map(t=>t.trim())
      .find(t=>/^\d{4}-\d{2}-\d{2}\s*~\s*\d{4}-\d{2}-\d{2}$/.test(t)),
    ranking:document.querySelector('.ad-tabs-active')?.innerText.trim(),
    period:document.querySelector('.date-type .el-dropdown-link')?.innerText.trim(),
    currentCategory:scope[0],
    total,totalText,size:Number(sizeField?.value.match(/\d+/)?.[0]||20),
    activePage:Number(pager?.querySelector('li.number.active')?.innerText.trim()||1),
    nextDisabled:!!pager?.querySelector('.btn-next')?.disabled,
    loading:[...document.querySelectorAll('.el-loading-mask,.ant-spin-spinning')].some(vis),
    headers:[...document.querySelectorAll('table th')].filter(vis).map(x=>x.innerText.trim()).filter(Boolean),
    groups:table
  };
})()"""

def http_json(endpoint):
    with LOCAL_HTTP.open(BASE + endpoint, timeout=8) as response:
        return json.load(response)

class PageDialog(Exception):
    pass

class BrowserPage:
    def __init__(self):
        ver=http_json("/json/version")
        if not ver.get("Browser","").startswith(("Chrome/","Edg/","Microsoft Edge/")):
            raise RuntimeError("Expected a dedicated Chrome or Edge session")
        tabs=[]
        for obj in http_json("/json/list"):
            u=urlsplit(obj.get("url",""))
            if (obj.get("type")=="page" and u.hostname=="compass.vip.com" and u.path=="/frontend/index.html"
                and u.fragment.split("?")[0]=="/industry/productList"):
                tabs.append(obj)
        if len(tabs)!=1:
            raise RuntimeError("Expected one Compass ranking tab")
        endpoint=tabs[0]["webSocketDebuggerUrl"]
        u=urlsplit(endpoint)
        if u.scheme!="ws" or u.netloc!=f"127.0.0.1:{PORT}":
            raise RuntimeError("Unexpected browser endpoint")
        self.socket=create_connection(endpoint,timeout=10,suppress_origin=True)
        self.seq=0
        self.call("Page.enable")

    def call(self,method,**args):
        self.seq+=1
        self.socket.send(json.dumps({"id":self.seq,"method":method,"params":args}))
        while True:
            reply=json.loads(self.socket.recv())
            if reply.get("method")=="Page.javascriptDialogOpening":
                raise PageDialog(reply.get("params",{}).get("message","")[:140])
            if reply.get("id")==self.seq:
                if "error" in reply:
                    raise RuntimeError(f"Chrome command failed: {method}")
                return reply.get("result",{})

    def read(self,script):
        reply=self.call("Runtime.evaluate",expression=script,returnByValue=True)
        if reply.get("exceptionDetails"):
            raise RuntimeError("Browser script could not read the ranking page")
        return reply["result"]["value"]

    def click(self,pos):
        if not pos:
            raise RuntimeError("Could not verify a clickable target")
        self.call("Input.dispatchMouseEvent",type="mousePressed",button="left",buttons=1,clickCount=1,**pos)
        self.call("Input.dispatchMouseEvent",type="mouseReleased",button="left",buttons=0,clickCount=1,**pos)

    def state(self):
        return self.read(STATE)

VISIBLE_AND_POINT=r"""
  const vis=e=>{
    if(!e)return false;
    const r=e.getBoundingClientRect(),c=getComputedStyle(e);
    return r.width>0&&r.height>0&&c.visibility==='visible'&&c.display!=='none'&&Number(c.opacity)!==0;
  };
  const point=e=>{
    if(!vis(e))return null;
    const r=e.getBoundingClientRect(),x=r.x+r.width/2,y=r.y+r.height/2;
    return e.contains(document.elementFromPoint(x,y))?{x,y}:null;
  };
"""
FIND_DROPDOWN=r"""(() => {
  """+VISIBLE_AND_POINT+r"""
  const inputs=[...document.querySelectorAll('.el-cascader input')].filter(e=>
    vis(e)&&e.value.includes('珠宝首饰')&&e.closest('.el-cascader')?.parentElement?.innerText.includes('品类'));
  const popups=[...document.querySelectorAll('.el-cascader__dropdown')].filter(vis);
  return {popups:popups.length,point:inputs.length===1?point(inputs[0]):null};
})()"""

def branch_info(page):
    return page.read(r"""(() => {
      """ + VISIBLE_AND_POINT + r"""
      const menus=[...document.querySelectorAll('.el-cascader__dropdown .el-cascader-menu')].filter(vis);
      const second=menus[1];
      if(!second)return {expanded:false,arrow:null};
      const branches=[...second.querySelectorAll('li.el-cascader-node')]
        .filter(e=>vis(e)&&e.querySelector('.el-cascader-node__label')?.innerText.trim()==='珠宝首饰');
      if(branches.length!==1)return {expanded:false,arrow:null};
      const branch=branches[0],arrow=branch.querySelector('.el-cascader-node__postfix.el-icon-arrow-right');
      return {expanded:branch.getAttribute('aria-expanded')==='true'&&menus.length>=3,arrow:point(arrow)};
    })()""")

def leaf_point(page,category):
    return page.read(r"""(() => {
      """ + VISIBLE_AND_POINT + r"""
      const menus=[...document.querySelectorAll('.el-cascader__dropdown .el-cascader-menu')].filter(vis);
      if(menus.length!==3)return null;
      const rows=[...menus[2].querySelectorAll('li.el-cascader-node')].filter(e=>vis(e)
        &&e.querySelector('.el-cascader-node__label')?.innerText.trim()===CATEGORY
        &&e.getAttribute('aria-disabled')!=='true'
        &&!e.classList.contains('is-disabled')
        &&!e.querySelector('.el-cascader-node__postfix'));
      if(rows.length!==1)return null;
      const radio=rows[0].querySelector('label.el-radio:not(.is-disabled) .el-radio__inner');
      return point(radio);
    })()""".replace("CATEGORY",json.dumps(category,ensure_ascii=False)))

def wait_for(fn,seconds=10,delay=.25):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        answer=fn()
        if answer:
            return answer
        time.sleep(delay)
    return None

def verify_scope(state):
    return (state["route"]=="#/industry/productList"
       and state.get("period")==PERIOD and state.get("dateRange")==DATES
       and state.get("ranking")=="销售榜单" and state["size"]>0)

def tab_rows(state):
    return state["groups"][0] if len(state["groups"])==1 else []

def signature(rows):
    return tuple((r[0]["text"],r[1]["text"]) for r in rows if len(r)>1)

def select_category(page,category,before):
    full=PREFIX+category
    if before.get("currentCategory")==full:
        return before,None
    initial=signature(tab_rows(before))
    dropdown=page.read(FIND_DROPDOWN)
    if dropdown["popups"]==0:
        page.click(dropdown["point"])
    branch=wait_for(lambda:(r if ((r:=branch_info(page))["expanded"] or r["arrow"]) else None))
    if not branch:
        raise RuntimeError("Jewelry branch did not appear")
    if not branch["expanded"]:
        page.click(branch["arrow"])
    choice=wait_for(lambda:leaf_point(page,category))
    if choice is None:
        raise RuntimeError(f"Category option not safely clickable: {category}")
    page.click(choice)
    filter_ready=wait_for(lambda:s if (s:=page.state()).get("currentCategory")==full and verify_scope(s) else None,12)
    if not filter_ready:
        raise RuntimeError(f"Category or date changed unexpectedly after choosing {category}")
    dropdown=page.read(FIND_DROPDOWN)
    if dropdown["popups"] and dropdown["point"]:
        page.click(dropdown["point"])
        if not wait_for(lambda:page.read(FIND_DROPDOWN)["popups"]==0):
            raise RuntimeError("Category menu did not close")
    return filter_ready,initial

def expected_rows(rows,number,total,size):
    first=(number-1)*size+1
    expected=list(range(first,min(first+size,total+1)))
    if len(rows)!=len(expected):
        return False
    for rank,row in zip(expected,rows):
        if len(row)!=12 or row[0]["text"]!=str(rank) or not re.search(r"\bMID:\s*\d+\b", row[1]["text"]):
            return False
        images=row[1].get("images",[])
        if len(images)!=1:
            return False
        image=urlsplit(images[0].get("url") or "")
        if image.scheme!="https" or not re.fullmatch(r"[a-z0-9.-]+\.vpimg[0-9]+\.com",image.hostname or ""):
            return False
    return True

def settled(page,category,target=None,total=None,exclude_sig=None,page_size=None):
    deadline=time.monotonic()+25
    previous=None
    while time.monotonic()<deadline:
        current=page.state()
        if not verify_scope(current) or current.get("currentCategory")!=PREFIX+category:
            raise RuntimeError(f"Filter identity changed while reading {category}")
        if page_size is not None and current["size"] != page_size:
            raise RuntimeError("Page size changed during capture")
        number=current["activePage"] if target is None else target
        rows=tab_rows(current)
        count=current["total"] if total is None else total
        if (not current["loading"] and count>0 and current["total"]==count
            and current["headers"]==HEADINGS and current["activePage"]==number
            and expected_rows(rows,number,count,current["size"])):
            now=signature(rows)
            if now!=exclude_sig and now==previous:
                return current,rows
            previous=now
        else:
            previous=None
        time.sleep(.3)
    raise RuntimeError(f"Ranking data did not settle: {category}, page {target or '?'}")

def next_page(page,category,number):
    js=r"""(() => {
      if(location.origin!=='https://compass.vip.com' ||
         location.hash.split('?')[0]!=='#/industry/productList' ||
         document.querySelector('.ad-tabs-active')?.innerText.trim()!=='销售榜单' ||
         document.querySelector('.date-type .el-dropdown-link')?.innerText.trim()!=='最近7天' ||
         ![...document.querySelectorAll('.el-cascader input')].some(e=>e.value.trim()===FILTER))
        return false;
      const pagers=[...document.querySelectorAll('.el-pagination')].filter(e=>e.getClientRects().length);
      if(pagers.length!==1||Number(pagers[0].querySelector('li.number.active')?.innerText)!==NUMBER)return false;
      const next=pagers[0].querySelector('button.btn-next');
      if(!next||next.disabled||next.getAttribute('aria-disabled')==='true')return false;
      next.click();
      return true;
    })()""".replace("FILTER",json.dumps(PREFIX+category,ensure_ascii=False)).replace("NUMBER",str(number))
    if not page.read(js):
        raise RuntimeError(f"Next page unavailable: {category}, page {number}")

def go_first(page,category):
    js=r"""(() => {
      if(location.origin!=='https://compass.vip.com' ||
         location.hash.split('?')[0]!=='#/industry/productList' ||
         ![...document.querySelectorAll('.el-cascader input')].some(e=>e.value.trim()===FILTER))
        return false;
      const first=[...document.querySelectorAll('.el-pagination li.number')].filter(
        e=>e.textContent.trim()==='1' && e.getClientRects().length);
      if(first.length!==1)return false;
      first[0].click();
      return true;
    })()""".replace("FILTER",json.dumps(PREFIX+category,ensure_ascii=False))
    if not page.read(js):
        raise RuntimeError(f"Could not return to page 1 for {category}")

def save_json(path,data):
    pending=path.with_suffix(".pending")
    pending.write_text(json.dumps(data,ensure_ascii=False),encoding="utf-8")
    pending.replace(path)

def collect(page,work,key,category):
    area=work/key
    area.mkdir(exist_ok=True)
    output=area/"all-pages.json"
    if output.is_file():
        done=json.loads(output.read_text(encoding="utf-8"))
        ranks=[int(r[0]["text"]) for r in done["groups"][0]]
        if done["currentCategory"]!=PREFIX+category or done["dateRange"]!=DATES or ranks!=list(range(1,done["total"]+1)):
            raise RuntimeError(f"Existing checkpoint is inconsistent: {category}")
        print(json.dumps({"category":category,"status":"already-captured","pages":done["pageCount"],"rows":done["total"]},ensure_ascii=False),flush=True)
        return
    before=page.state()
    if not verify_scope(before):
        raise RuntimeError("The current ranking is not the verified sales ranking and date interval")
    changed,old=select_category(page,category,before)
    current, first_rows=settled(page,category,exclude_sig=old)
    count,size,starting=current["total"],current["size"],current["activePage"]
    max_page=(count+size-1)//size
    if starting>1 and any(not (area/f"page-{number:02}.json").is_file() for number in range(1,starting)):
        go_first(page,category)
        current, first_rows=settled(page,category,target=1,total=count,page_size=size)
        starting=1
    collected=[]
    for number in range(1,starting):
        checkpoint=area/f"page-{number:02}.json"
        rows=json.loads(checkpoint.read_text(encoding="utf-8"))
        if not expected_rows(rows,number,count,size):
            raise RuntimeError(f"Corrupted resume data: {category}, page {number}")
        collected.extend(rows)
    for number in range(starting,max_page+1):
        if number==starting:
            latest,rows=current,first_rows
        else:
            latest,rows=settled(page,category,number,count,page_size=size)
        save_json(area/f"page-{number:02}.json",rows)
        collected.extend(rows)
        if number in {starting,10,20,max_page}:
            print(json.dumps({"category":category,"page":number,"pages":max_page,
                "rows":len(collected),"total":count},ensure_ascii=False),flush=True)
        if number<max_page:
            next_page(page,category,number)
    if [int(row[0]["text"]) for row in collected]!= list(range(1,count+1)) or not latest["nextDisabled"]:
        raise RuntimeError(f"Complete rank range was not confirmed: {category}")
    if len({re.search(r"\bMID:\s*(\d+)",r[1]["text"]).group(1) for r in collected})!=count:
        raise RuntimeError(f"Duplicate MID in source ranking: {category}")
    result=dict(latest,groups=[collected],keywordTitles=HEADINGS,pageCount=max_page)
    save_json(output,result)
    print(json.dumps({"category":category,"status":"captured","pages":max_page,"rows":count},ensure_ascii=False),flush=True)

def parse_dates(label):
    if not isinstance(label,str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2} ~ \d{4}-\d{2}-\d{2}",label):
        raise ValueError("Expected a visible date range in YYYY-MM-DD ~ YYYY-MM-DD form")
    start,end=(date.fromisoformat(v) for v in label.split(" ~ "))
    if (end-start).days!=6:
        raise ValueError("The displayed interval does not contain seven inclusive days")
    return label

def main():
    global BASE,PORT,DATES
    parser=argparse.ArgumentParser(description="Capture the authorized Vipshop Compass sales ranking")
    parser.add_argument("--port",type=int,required=True,help="Loopback debugging port for the dedicated browser")
    parser.add_argument("--output-dir",type=Path)
    parser.add_argument("--date-range",help="Expected visible range as YYYY-MM-DD ~ YYYY-MM-DD")
    parser.add_argument("--category",action="append",choices=[name for _,name in CATEGORIES])
    parser.add_argument("--inspect",action="store_true",help="Read current filter state without clicking")
    args=parser.parse_args()
    if not 1<=args.port<=65535:
        parser.error("port must be between 1 and 65535")
    if not args.inspect and args.output_dir is None:
        parser.error("--output-dir is required for capture")
    if args.category and len(args.category)!=len(set(args.category)):
        parser.error("a category may only be listed once")
    mapping={name:key for key,name in CATEGORIES}
    selected=[(mapping[name],name) for name in args.category] if args.category else CATEGORIES
    PORT=args.port
    BASE=f"http://127.0.0.1:{PORT}"
    page=BrowserPage()
    try:
        state=page.state()
        if args.inspect:
            keys=("route","ranking","period","dateRange","currentCategory","activePage","total","loading")
            print(json.dumps({k:state.get(k) for k in keys},ensure_ascii=False))
            return
        DATES=parse_dates(args.date_range or state.get("dateRange"))
        if not verify_scope(state):
            raise RuntimeError("Open the Sales Ranking page for the expected seven-day interval first")
        work=args.output_dir.resolve()
        work.mkdir(parents=True,exist_ok=True)
        config={"dateRange":DATES,"categories":[{"key":key,"category":name} for key,name in selected]}
        manifest=work/"run.json"
        if manifest.is_file():
            if json.loads(manifest.read_text(encoding="utf-8"))!=config:
                raise RuntimeError("Use the same dates and categories to resume this run")
        else:
            save_json(manifest,config)
        for key,category in selected:
            collect(page,work,key,category)
    finally:
        page.socket.close()

if __name__=="__main__":
    main()
