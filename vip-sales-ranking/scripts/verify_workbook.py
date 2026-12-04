import argparse
from pathlib import Path
from zipfile import ZipFile
import hashlib
import io
import json

import openpyxl
from PIL import Image
import re

parser=argparse.ArgumentParser(description="Verify row values and original embedded images")
parser.add_argument("--run-dir",type=Path,required=True)
parser.add_argument("--file",type=Path,required=True)
args=parser.parse_args()
out,work=args.file,args.run_dir.resolve()
config=json.loads((work/"run.json").read_text(encoding="utf-8"))
sheet_names={"银吊坠/项链":"银项链","银耳饰":"银耳饰","银手镯":"银手镯",
             "银手链/脚链":"银手链-脚链","银戒指":"银戒指"}
sources=[]
for entry in config["categories"]:
    key,category=entry["key"],entry["category"]
    if not re.fullmatch(r"silver-[a-z]+",key):
        raise ValueError("Invalid category directory")
    sources.append((sheet_names[category],key,category))
with ZipFile(out) as package:
    assert package.testzip() is None
    assert not any(p.startswith("xl/externalLinks/") for p in package.namelist())
book=openpyxl.load_workbook(out,data_only=False)
reports=[]
try:
    assert book.sheetnames==[s[0] for s in sources],book.sheetnames
    for name,key,category in sources:
        folder=work/key
        expected=json.loads((folder/"workbook-original-images-input.json").read_text(encoding="utf-8"))
        assert expected["dateRange"]==config["dateRange"]
        assert expected["category"]=="珠宝首饰 / 珠宝首饰 / "+category
        sheet=book[name]
        total=len(expected["values"])
        assert (sheet.max_row,sheet.max_column,sheet.freeze_panes)==(total+1,19,"A2"),name
        assert [c.value for c in sheet[1]]==expected["headers"],name
        values=[[c.value for c in row] for row in sheet.iter_rows(min_row=2,max_row=total+1,min_col=1,max_col=19)]
        assert values==expected["values"],name
        assert [r[0] for r in values]==list(range(1,total+1))
        assert len({r[3] for r in values})==total and all(isinstance(r[3],str) for r in values)
        assert sum(r[7] for r in values if isinstance(r[7],(int,float)))==\
            sum(r[7] for r in expected["values"] if isinstance(r[7],(int,float)))
        assert all(all(x is None for x in r[14:18]) for r in values)
        assert all(sheet.row_dimensions[i].height>=60 for i in range(2,total+2))
        pictures=sorted(sheet._images,key=lambda image:image.anchor._from.row)
        assert len(pictures)==len(expected["images"])==total,name
        assert [(i.anchor._from.row,i.anchor._from.col) for i in pictures]==[(i,1) for i in range(1,total+1)]
        sizes=set()
        for rank,(photo,asset) in enumerate(zip(pictures,expected["images"]),1):
            raw=photo._data()
            assert hashlib.sha256(raw).hexdigest()==asset["sha256"],(name,rank,"wrong original payload")
            with Image.open(io.BytesIO(raw)) as file:
                assert file.size==(asset["width"],asset["height"]),(name,rank,"wrong original size")
                sizes.add(file.size)
            box=photo.anchor.ext
            ratio=asset["width"]/asset["height"]
            assert abs(box.cx/box.cy-ratio)/ratio < 0.025,(name,rank,"display aspect")
        reports.append({"sheet":name,"category":category,"pages":expected["pageCount"],
          "rows":total,"originalImages":len(pictures),"sizes":sorted(sizes),
          "pspuidCount":sum(bool(r[18]) for r in values)})
finally:
    book.close()
with out.open("rb") as stream:
    checksum=hashlib.file_digest(stream,"sha256").hexdigest().upper()
print(json.dumps({"sheets":reports,"rows":sum(r["rows"] for r in reports),"originalImages":sum(r["originalImages"] for r in reports),
                  "dateRange":config["dateRange"],"bytes":out.stat().st_size,"sha256":checksum},ensure_ascii=False))
