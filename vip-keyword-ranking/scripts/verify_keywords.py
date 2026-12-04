import json
import math
import sys
from collections import Counter
from pathlib import Path

import openpyxl


def convert(text):
    if not text:
        return None
    if text == "--":
        return text
    plain = text.replace(",", "")
    if plain.endswith("%"):
        return float(plain[:-1]) / 100
    return float(plain) if "." in plain else int(plain)


def check(path, source_path, reference_path):
    source = json.loads(Path(source_path).read_text(encoding="utf-8"))
    reference = openpyxl.load_workbook(reference_path)
    book = openpyxl.load_workbook(path)
    assert book.sheetnames == reference.sheetnames == [s["name"] for s in source["sheets"]]
    for tab, model, payload in zip(book, reference, source["sheets"]):
        expected_count = payload["total"]
        assert [c.value for c in tab[1][:9]] == [c.value for c in model[1][:9]]
        assert tab["J1"].value is None
        assert tab.auto_filter.ref == f"A1:J{expected_count + 1}", (tab.title, tab.auto_filter.ref)
        assert tab.sheet_view.showGridLines in (None, model.sheet_view.showGridLines, True)
        assert tab.freeze_panes == model.freeze_panes
        actual_count = 0
        growth_missing = 0
        keywords = Counter()
        for i, row in enumerate(tab.iter_rows(min_row=2, max_col=10), 1):
            actual = tuple(c.value for c in row)
            assert all(c.data_type not in ("e", "f") for c in row), (tab.title, i)
            if not any(value is not None for value in actual):
                continue
            assert i <= expected_count and actual[9] is None
            raw = payload["rows"][i-1]
            expected = [i, raw[1], raw[2], *map(convert, raw[3:])]
            assert expected[1] == payload["category"]
            for j, (observed, target) in enumerate(zip(actual, expected)):
                if isinstance(target, float):
                    assert isinstance(observed, (int, float)) and math.isclose(observed, target, abs_tol=1e-12), (tab.title, i, j)
                else:
                    assert observed == target and type(observed) is type(target), (tab.title, i, j, observed, target)
            assert "%" in row[4].number_format
            keywords[actual[2]] += 1
            growth_missing += actual[4] == "--"
            actual_count += 1
        assert actual_count == expected_count
        print(f"{tab.title}: {actual_count}, distinct={len(keywords)}, missing growth={growth_missing}, last rank={tab.cell(actual_count + 1, 1).value}")
    print(source["period"], source["comparison"], "checks passed")


if __name__ == "__main__":
    check(*sys.argv[1:])
