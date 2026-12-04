import copy
import json
import re
import sys
from zipfile import ZipFile

from lxml import etree as ET


NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
FILTER_DB = "_xlnm._FilterDatabase"


def tag(name):
    return f"{{{NS}}}{name}"


def add_before(parent, element, following):
    for i, child in enumerate(parent):
        if ET.QName(child).localname in following:
            parent.insert(i, element)
            return
    parent.append(element)


def serialize(root):
    return ET.tostring(root, encoding="UTF-8", xml_declaration=True, standalone=True)


def preserve_filters(draft, path, template_path, source_path):
    with open(source_path, encoding="utf-8") as f:
        source = json.load(f)["sheets"]
    with ZipFile(draft) as current, ZipFile(template_path) as reference, ZipFile(path, "w") as output:
        for entry in current.infolist():
            data = current.read(entry)
            name = entry.filename
            if name == "xl/workbook.xml":
                root = ET.fromstring(data)
                model = ET.fromstring(reference.read(name))
                defined = root.find(tag("definedNames"))
                if defined is None:
                    defined = ET.Element(tag("definedNames"))
                    add_before(root, defined, {"calcPr", "oleSize", "customWorkbookViews", "pivotCaches", "extLst"})
                for previous in defined.findall(tag("definedName")):
                    if previous.get("name") == FILTER_DB:
                        defined.remove(previous)
                for original in model.findall(f"./{tag('definedNames')}/{tag('definedName')}"):
                    if original.get("name") == FILTER_DB:
                        item = copy.deepcopy(original)
                        index = int(item.get("localSheetId"))
                        sheet_name = source[index]["name"]
                        last_row = source[index]['total'] + 1
                        item.text = f"'{sheet_name}'!$A$1:$J${last_row}"
                        defined.append(item)
                calculation = root.find(tag("calcPr"))
                if calculation is None:
                    calculation = ET.Element(tag("calcPr"))
                    add_before(root, calculation, {"oleSize", "customWorkbookViews", "pivotCaches", "extLst"})
                calculation.attrib.update({
                    "calcMode": "autoNoTable", "iterate": "1",
                    "iterateCount": "100", "iterateDelta": "0.001",
                })
                data = serialize(root)
            elif match := re.fullmatch(r"xl/worksheets/sheet(\d+)\.xml", name):
                index = int(match.group(1)) - 1
                root = ET.fromstring(data)
                current_filter = root.find(tag("autoFilter"))
                if current_filter is None:
                    current_filter = ET.Element(tag("autoFilter"))
                    add_before(root, current_filter, {
                        "sortState", "dataConsolidate", "customSheetViews", "mergeCells",
                        "phoneticPr", "conditionalFormatting", "dataValidations", "hyperlinks",
                        "printOptions", "pageMargins", "pageSetup", "headerFooter", "rowBreaks",
                        "colBreaks", "drawing", "tableParts", "extLst",
                    })
                current_filter.set("ref", f"A1:J{source[index]['total'] + 1}")
                data = serialize(root)
            output.writestr(entry, data)


if __name__ == "__main__":
    preserve_filters(*sys.argv[1:])
