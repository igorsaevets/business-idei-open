# -*- coding: utf-8 -*-
"""Поток покупателей для идеи «соответствие NERC для новых владельцев IBR, категория 2» (промпт 16, 2026-11-21).

Читает NERC Compliance Registry, лист «NCR Matrix (with Dates)» (nerc.com, файл
nerc_compliance_registry_matrix_excel.xlsx): строка = зарегистрированная организация, в ячейках функций —
код и дата регистрации, например «GO-1 (09/15/2026)». Печатает только итоги.

Запуск: python -I nerc_ncr_flow.py <nerc_compliance_registry_matrix_excel.xlsx> [--asof=YYYY-MM-DD]
"""
import datetime as dt
import re
import sys
from collections import Counter

import openpyxl

CELL = re.compile(r"([A-Z][A-Z\-]*\d?)\s*\((\d{2})/(\d{2})/(\d{4})\)")


def parse(cell):
    out = []
    for code, mm, dd, yyyy in CELL.findall(str(cell or "")):
        try:
            out.append((code, dt.date(int(yyyy), int(mm), int(dd))))
        except ValueError:
            pass
    return out


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    path = argv[0]
    asof = dt.date(2026, 11, 21)
    for a in argv[1:]:
        if a.startswith("--asof="):
            asof = dt.date.fromisoformat(a.split("=", 1)[1])
    lo = asof - dt.timedelta(days=365)
    wb = openpyxl.load_workbook(path, read_only=True)
    ws = wb["NCR Matrix (with Dates)"]
    rows = list(ws.iter_rows(values_only=True))
    hdr_i = next(i for i, r in enumerate(rows) if r and r[0] == "NCR ID")
    hdr = [str(h) if h is not None else "" for h in rows[hdr_i]]
    ix = {h: i for i, h in enumerate(hdr) if h}
    title = " ".join(str(c) for c in rows[2] if c)  # строка с датой актуальности
    print("заголовок файла:", title[:120])
    fcols = [h for h in hdr if h and h not in ("NCR ID", "Entity Name", "Regional Compliance Enforcement", "Jurisdiction")]
    ents = []
    for r in rows[hdr_i + 1:]:
        if not r or not r[0] or not str(r[0]).startswith("NCR"):
            continue
        funcs = {}
        for h in fcols:
            for code, d in parse(r[ix[h]]):
                funcs[h] = (code, d)
        ents.append({"region": r[ix.get("Regional Compliance Enforcement", 3)], "funcs": funcs})
    print("организаций в реестре:", len(ents))
    cat2 = [e for e in ents if "GO Category 2" in e["funcs"] or "GOP Category 2" in e["funcs"]]
    print("с GO-2 или GOP-2 (IBR категории 2):", len(cat2))
    only2 = [e for e in cat2 if set(e["funcs"]) <= {"GO Category 2", "GOP Category 2"}]
    print("  из них только категория 2, других функций нет (новички в NERC):", len(only2))
    d2 = Counter()
    for e in cat2:
        first = min(d for k, (c, d) in e["funcs"].items() if k in ("GO Category 2", "GOP Category 2"))
        d2[first.strftime("%Y-%m")] += 1
    print("  первая дата категории 2 по месяцам:", dict(sorted(d2.items())))
    new12 = [e for e in cat2 if any(lo < d <= asof for k, (c, d) in e["funcs"].items() if k in ("GO Category 2", "GOP Category 2"))]
    print(f"  категория 2 зарегистрирована за 12 мес ({lo} … {asof}):", len(new12))
    gocat1_new = [e for e in ents if any(lo < d <= asof for k, (c, d) in e["funcs"].items() if k in ("GO Category 1", "GOP Category 1"))]
    print("GO-1 или GOP-1 с датой за 12 мес (новые или переоформленные):", len(gocat1_new))
    print("регионы категории 2:", dict(Counter(e["region"] for e in cat2).most_common()))


if __name__ == "__main__":
    main(sys.argv[1:])
