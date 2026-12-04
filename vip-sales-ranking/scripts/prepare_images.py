import argparse
import hashlib
import io
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from PIL import Image

HEADERS=[
    "排名","图片","商品信息","MID","品牌名称","商品标签","到手价","销售额指数","销售量指数",
    "购买转化率指数","浏览流量指数","CTR指数","加购人数指数","ARPU指数",
    "上周排名","排名增长","上周到手价","价格增长","PSPUID",
]
TYPES={"JPEG":("jpg","image/jpeg"),"PNG":("png","image/png")}

def is_image(url):
    parts=urlsplit(url)
    return bool(parts.scheme=="https" and re.fullmatch(r"[a-z0-9.-]+\.vpimg[0-9]+\.com",parts.hostname or ""))

def as_value(text):
    raw=text.replace(",","").replace("，","").strip()
    if re.fullmatch(r"-?\d+",raw):
        return int(raw)
    if re.fullmatch(r"-?\d+\.\d+",raw):
        return float(raw)
    if text in ("","--","—","-"):
        return text or None
    raise ValueError(f"Unexpected displayed numeric value: {text!r}")

def parse_product(product):
    assert len(product)==12
    rank=int(product[0]["text"])
    parts=[x.strip() for x in product[1]["text"].splitlines() if x.strip()]
    mid=[v for v in parts if re.fullmatch(r"MID:\s*\d+", v)]
    pspuid=[v.split(":",1)[1].strip() for v in parts if re.fullmatch(r"PSPUID:\s*\S+", v)]
    name=" ".join(v for v in parts if not re.match(r"^(MID|PSPUID):",v))
    if len(mid)!=1 or len(pspuid)>1 or not name or len(product[1]["images"])!=1:
        raise ValueError(f"Unexpected product structure at rank {rank}")
    url=product[1]["images"][0]["url"]
    if not is_image(url):
        raise ValueError(f"Unexpected product photo origin at rank {rank}")
    cells=[rank,None,name,mid[0],product[2]["text"] or None,product[3]["text"] or None,
           *[as_value(c["text"]) for c in product[4:]],None,None,None,None,pspuid[0] if pspuid else None]
    return rank,url,cells

def checked_image(raw,rank):
    if not 0<len(raw)<=12_000_000:
        raise ValueError(f"Invalid original image size: rank {rank}")
    with Image.open(io.BytesIO(raw)) as checked:
        width,height=checked.size
        if checked.format not in TYPES:
            raise ValueError(f"Unsupported original type {checked.format!r}: rank {rank}")
        extension,mime=TYPES[checked.format]
        checked.verify()
    return {"file":f"{rank:03}.{extension}","mime":mime,"width":width,"height":height,
            "sha256":hashlib.sha256(raw).hexdigest(),"sourceBytes":len(raw)}

def photo(data,folder):
    rank,url,_=data
    for ext,_ in TYPES.values():
        saved=folder/f"{rank:03}.{ext}"
        if saved.is_file():
            return checked_image(saved.read_bytes(),rank)
    request=Request(url,headers={"Referer":"https://compass.vip.com/","User-Agent":"Mozilla/5.0"})
    for attempt in range(3):
        try:
            with urlopen(request,timeout=14) as response:
                if not is_image(response.geturl()):
                    raise ValueError(f"Unexpected photo redirect at rank {rank}")
                raw=response.read(12_000_001)
            checked=checked_image(raw,rank)
            (folder/checked["file"]).write_bytes(raw)
            return checked
        except (URLError,TimeoutError,ConnectionError) as err:
            if attempt==2:
                raise RuntimeError(f"Image request timed out at rank {rank}") from err
            time.sleep(0.7*(attempt+1))

def prepare(work,dates,key,category):
    area=work/key
    incoming=area/"all-pages.json"
    manifest=area/"workbook-original-images-input.json"
    if manifest.is_file():
        d=json.loads(manifest.read_text(encoding="utf-8"))
        if (d["category"]!="珠宝首饰 / 珠宝首饰 / "+category or d["dateRange"]!=dates
            or len(d["values"])!=len(d["images"])):
            raise RuntimeError(f"Manifest mismatch for {category}")
        print(json.dumps({"category":category,"status":"images-already-ready","images":len(d["images"])},ensure_ascii=False),flush=True)
        return
    if not incoming.is_file():
        raise RuntimeError(f"Complete browser capture not found for {category}")
    source=json.loads(incoming.read_text(encoding="utf-8"))
    assert source["currentCategory"]=="珠宝首饰 / 珠宝首饰 / "+category and source["dateRange"]==dates
    assert source["ranking"]=="销售榜单" and source["period"]=="最近7天"
    expected=[HEADERS[0],HEADERS[2],*HEADERS[4:14]]
    assert source["keywordTitles"]==expected
    rows=[parse_product(row) for row in source["groups"][0]]
    assert [r[0] for r in rows]==list(range(1,source["total"]+1))
    assert len({r[2][3] for r in rows})==len(rows)
    folder=area/"original-product-images"
    folder.mkdir(exist_ok=True)
    ranked={}
    errors={}
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures={pool.submit(photo,r,folder):r for r in rows}
        for i,f in enumerate(as_completed(futures),1):
            row=futures[f]
            try:
                ranked[row[0]]=f.result()
            except Exception as err:
                errors[row[0]]=(row,err)
            if i%100==0:
                print(json.dumps({"category":category,"imagesReady":len(ranked),"total":len(rows)},ensure_ascii=False),flush=True)
    if errors:
        for rank,(row,err) in list(errors.items()):
            if not isinstance(err,RuntimeError):
                raise err
            ranked[rank]=photo(row,folder)
    photos=[ranked[r[0]] for r in rows]
    assert len(photos)==len(rows)
    sheet={"headers":HEADERS,"values":[r[2] for r in rows],"images":photos,
           "category":source["currentCategory"],"dateRange":dates,
           "imageFolder":folder.name,"pageCount":source["pageCount"]}
    pending=manifest.with_suffix(".pending")
    pending.write_text(json.dumps(sheet,ensure_ascii=False),encoding="utf-8")
    pending.replace(manifest)
    dims=sorted({(p["width"],p["height"]) for p in photos})
    print(json.dumps({"category":category,"status":"images-ready","pages":source["pageCount"],
                       "rows":len(rows),"images":len(photos),"dimensions":dims},ensure_ascii=False),flush=True)

def main():
    parser=argparse.ArgumentParser(description="Prepare original product pictures and typed ranking data")
    parser.add_argument("--run-dir",type=Path,required=True)
    args=parser.parse_args()
    work=args.run_dir.resolve()
    manifest=json.loads((work/"run.json").read_text(encoding="utf-8"))
    for record in manifest["categories"]:
        key,category=record["key"],record["category"]
        if not re.fullmatch(r"silver-[a-z]+",key):
            raise ValueError("Invalid category directory")
        prepare(work,manifest["dateRange"],key,category)

if __name__=="__main__":
    main()
