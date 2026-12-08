# -*- coding: utf-8 -*-
"""Поток покупателей для идеи «подготовка к инспекциям HUD NSPIRE» (промпт 16, 2026-11-21).

Читает выгрузки HUD Physical Inspection Scores (huduser.gov/portal/datasets/pis.html):
снимок = последняя инспекция каждого объекта. Печатает только итоги (без названий и адресов).

Запуск (данные вне git, недоверенные):
  python -I hud_pis_flow.py <multifamily.xlsx> <public_housing.xlsx> [--asof YYYY-MM-DD]
Порог провала — 60 баллов, ниже 30 — передача в Departmental Enforcement Center (24 CFR 5.711).
"""
import sys
import datetime as dt
from collections import Counter

import openpyxl


def to_date(v):
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    if v is None:
        return None
    s = str(v).strip()
    for fmt in ("%m/%d/%Y", "%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%d-%b-%y"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


def to_score(v):
    if v is None:
        return None
    s = str(v).strip().rstrip("*abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ")
    try:
        return float(s)
    except ValueError:
        return None


def band(sc):
    if sc is None:
        return "нет балла"
    if sc < 30:
        return "<30"
    if sc < 60:
        return "30-59"
    if sc < 80:
        return "60-79"
    if sc < 90:
        return "80-89"
    return "90+"


def load(path):
    wb = openpyxl.load_workbook(path, read_only=True)
    ws = wb.worksheets[0]
    rows = ws.iter_rows(values_only=True)
    hdr = [str(h) for h in next(rows)]
    ix = {h: i for i, h in enumerate(hdr)}
    out = []
    for r in rows:
        out.append({
            "date": to_date(r[ix["INSPECTION_DATE"]]),
            "score": to_score(r[ix["INSPECTION_SCORE"]]),
            "raw_score": r[ix["INSPECTION_SCORE"]],
            "proto": str(r[ix["INSPECTION_PROTOCOL"]] or "").strip() or "—",
            "state": str(r[ix["STATE_CODE"]] or "").strip(),
            "pha": str(r[ix["PHA_CODE"]] or "").strip() if "PHA_CODE" in ix else "",
            "iid": r[ix["INSPECTION_ID"]],
        })
    return out


def report(name, recs, asof):
    print(f"\n=== {name}: объектов в снимке {len(recs)}")
    dates = [r["date"] for r in recs if r["date"]]
    print("даты инспекций:", min(dates), "…", max(dates), "| без даты:", len(recs) - len(dates))
    print("протокол:", dict(Counter(r["proto"] for r in recs).most_common()))
    unparsed = Counter(str(r["raw_score"]) for r in recs if r["score"] is None)
    print("балл не число:", sum(unparsed.values()), dict(unparsed.most_common(5)))
    by_year = {}
    for r in recs:
        if r["date"]:
            by_year.setdefault(r["date"].year, Counter())[band(r["score"])] += 1
    print("год последней инспекции → полосы баллов (снимок держит только последнюю инспекцию объекта):")
    for y in sorted(by_year):
        c = by_year[y]
        n = sum(c.values())
        fail = c["<30"] + c["30-59"]
        print(f"  {y}: {n:6d}  провал<60 {fail:5d} ({fail / n:6.2%})  <30 {c['<30']:4d}  60-79 {c['60-79']:5d}")
    lo = asof - dt.timedelta(days=365)
    last = [r for r in recs if r["date"] and lo < r["date"] <= asof]
    c = Counter(band(r["score"]) for r in last)
    fail = c["<30"] + c["30-59"]
    print(f"последние 12 мес ({lo} … {asof}): инспекций {len(last)}; провал <60: {fail}"
          f" (<30: {c['<30']}, 30-59: {c['30-59']}); 60-79: {c['60-79']}; 80-89: {c['80-89']}; 90+: {c['90+']}")
    pc = Counter(r["proto"] for r in last)
    print("  протокол за 12 мес:", dict(pc.most_common()))
    fails_now = [r for r in recs if r["score"] is not None and r["score"] < 60]
    print("провал <60 по последней инспекции (все годы):", len(fails_now))
    st = Counter(r["state"] for r in last if r["score"] is not None and r["score"] < 60)
    print("штаты по провалам за 12 мес (топ-8):", st.most_common(8))
    if any(r["pha"] for r in recs):
        phas = {r["pha"] for r in last if r["score"] is not None and r["score"] < 60}
        print("PHA с провалом за 12 мес:", len(phas))
    return last


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")  # консоль Windows — cp1251 (E-17); -I игнорирует PYTHONIOENCODING
    asof = dt.date(2026, 4, 8)
    args = [a for a in argv if not a.startswith("--asof")]
    for a in argv:
        if a.startswith("--asof="):
            asof = dt.date.fromisoformat(a.split("=", 1)[1])
    mf, ph = args[0], args[1]
    last_mf = report("Multifamily", load(mf), asof)
    last_ph = report("Public housing", load(ph), asof)
    tot = len(last_mf) + len(last_ph)
    fails = sum(1 for r in last_mf + last_ph if r["score"] is not None and r["score"] < 60)
    marg = sum(1 for r in last_mf + last_ph if r["score"] is not None and 60 <= r["score"] < 80)
    print(f"\nИТОГО за 12 мес: инспекций {tot}; провал <60: {fails}; 60-79 (повтор через год): {marg}")


if __name__ == "__main__":
    main(sys.argv[1:])
