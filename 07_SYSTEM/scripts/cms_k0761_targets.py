#!/usr/bin/env python3
"""cms_k0761_targets.py — список домов престарелых для писем G3 у IDEA-009 (двери, K0761).

Берёт два набора CMS (Fire Safety Deficiencies ifjz-ge4w и Provider Information 4pq5-n9py; те же, что у
`cms_tag_breakdown.py`) и отбирает учреждения:
- K0761 получен в двух и более РАЗНЫХ проверках (повтор: нынешний способ проверки дверей не работает);
- не в сети (пустой Chain Name) — решение принимает сам дом, а не офис сети;
- последняя стандартная проверка была 8–12 месяцев назад, то есть следующая ожидается через 0–7 месяцев,
  чаще через 0–4 (CMS: не реже раза в 15 месяцев, в среднем по штату — раз в 12; дата — «Rating Cycle 1
  Standard Survey Health Date», проверка пожарной безопасности обычно идёт вместе с ней). Писать нужно до проверки, а не после
  нарушения: исправляют за ~36 дней, данные CMS выходят раз в месяц (G2, `02_MARKET_RESEARCH.md` §5).

Пишет CSV с названиями, адресами и телефонами учреждений — это контакты будущих клиентов, поэтому
--out обязан лежать ВНЕ репозитория (правило `07_EVIDENCE/README.md`); скрипт откажется писать внутрь.
В stdout — только счёт: всего, по штатам, флаг «вероятно город Лос-Анджелес» (там тестер нужен с
сертификатом LAFD, Chief's Regulation 4 — `07_LEGAL_RISK.md`; список районов приблизительный).

Usage:
  python -I 07_SYSTEM/scripts/cms_k0761_targets.py --work <папка с CSV CMS вне репозитория> \
      --asof 2026-11-21 --out <вне репозитория>/targets.csv
"""
from __future__ import annotations

import argparse
import collections
import csv
import datetime as dt
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

# Адреса внутри города Лос-Анджелес часто пишут районом, а не «Los Angeles». Список неполный —
# флаг только подсказка; перед письмом адрес проверять по карте города.
LA_CITY_AREAS = {
    "LOS ANGELES", "VAN NUYS", "SHERMAN OAKS", "NORTH HOLLYWOOD", "RESEDA", "TARZANA", "SAN PEDRO",
    "WILMINGTON", "SYLMAR", "PANORAMA CITY", "CANOGA PARK", "WOODLAND HILLS", "CHATSWORTH", "NORTHRIDGE",
    "GRANADA HILLS", "MISSION HILLS", "ENCINO", "STUDIO CITY", "VALLEY VILLAGE", "WEST HILLS", "WINNETKA",
    "SUN VALLEY", "TUJUNGA", "SUNLAND", "HARBOR CITY", "PACOIMA", "ARLETA", "PLAYA DEL REY", "VENICE",
    "HOLLYWOOD", "EAGLE ROCK", "HIGHLAND PARK", "LAKE BALBOA", "PORTER RANCH", "WEST LOS ANGELES",
    "NORTH HILLS", "LAKE VIEW TERRACE", "SHADOW HILLS", "WESTCHESTER", "BRENTWOOD",
}


def date(s: str) -> dt.date | None:
    try:
        return dt.date.fromisoformat((s or "").strip()[:10])
    except ValueError:
        return None


def months_between(a: dt.date, b: dt.date) -> float:
    return (b - a).days / 30.44


def main(argv=None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--work", required=True, help="папка с NH_FireSafetyCitations_*.csv и NH_ProviderInfo_*.csv")
    ap.add_argument("--asof", required=True, help="YYYY-MM-DD: от этой даты считаются месяцы с последней проверки")
    ap.add_argument("--min-months", type=float, default=8.0)
    ap.add_argument("--max-months", type=float, default=12.0)
    ap.add_argument("--out", required=True, help="CSV вне репозитория")
    a = ap.parse_args(argv)

    out = Path(a.out).resolve()
    if out == REPO or REPO in out.parents:
        print(f"ОТКАЗ: --out внутри репозитория ({out}); контакты учреждений в git не храним", file=sys.stderr)
        return 2
    asof = date(a.asof)
    if asof is None:
        print("ОТКАЗ: --asof не дата YYYY-MM-DD", file=sys.stderr)
        return 2
    work = Path(a.work)
    fire = sorted(work.glob("NH_FireSafetyCitations_*.csv"))
    prov = sorted(work.glob("NH_ProviderInfo_*.csv"))
    if len(fire) != 1 or len(prov) != 1:
        print(f"ОТКАЗ: в {work} нужен ровно один файл каждого набора (нашёл {len(fire)} и {len(prov)})", file=sys.stderr)
        return 2

    k761: dict[str, set[dt.date]] = collections.defaultdict(set)
    with fire[0].open(encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            if row["Deficiency Prefix"].strip() == "K" and row["Deficiency Tag Number"].strip().lstrip("0") == "761":
                d = date(row["Survey Date"])
                if d:
                    k761[row["CMS Certification Number (CCN)"].strip()].add(d)

    counts = collections.Counter()
    rows = []
    with prov[0].open(encoding="utf-8-sig", newline="") as fh:
        for p in csv.DictReader(fh):
            ccn = p["CMS Certification Number (CCN)"].strip()
            dates = k761.get(ccn)
            if not dates:
                continue
            counts["k0761_any"] += 1
            if len(dates) < 2:
                continue
            counts["repeat_2plus"] += 1
            if p["Chain Name"].strip():
                continue
            counts["repeat_independent"] += 1
            last_std = date(p["Rating Cycle 1 Standard Survey Health Date"])
            if last_std is None:
                counts["no_last_survey_date"] += 1
                continue
            m = months_between(last_std, asof)
            if not (a.min_months <= m <= a.max_months):
                continue
            counts["in_window"] += 1
            city = p["City/Town"].strip().upper()
            la_city = p["State"].strip() == "CA" and city in LA_CITY_AREAS
            rows.append({
                "ccn": ccn,
                "name": p["Provider Name"].strip(),
                "address": p["Provider Address"].strip(),
                "city": p["City/Town"].strip(),
                "state": p["State"].strip(),
                "zip": p["ZIP Code"].strip(),
                "phone": p["Telephone Number"].strip(),
                "ownership": p["Ownership Type"].strip(),
                "beds": p["Number of Certified Beds"].strip(),
                "k0761_surveys": len(dates),
                "last_k0761": max(dates).isoformat(),
                "last_standard_survey": last_std.isoformat(),
                "months_since_survey": f"{m:.1f}",
                "la_city_likely": "yes" if la_city else "",
            })

    rows.sort(key=lambda r: (-int(r["k0761_surveys"]), r["last_standard_survey"]))
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()) if rows else ["ccn"])
        w.writeheader()
        w.writerows(rows)

    by_state = collections.Counter(r["state"] for r in rows)
    by_own = collections.Counter(r["ownership"].split(" - ")[0] for r in rows)
    print(f"файлы: {fire[0].name}, {prov[0].name}; на дату {asof}; окно {a.min_months}-{a.max_months} мес. с последней проверки")
    for k in ("k0761_any", "repeat_2plus", "repeat_independent", "no_last_survey_date", "in_window"):
        print(f"{k}: {counts[k]}")
    print("в окне по штатам (топ-12):", ", ".join(f"{s} {n}" for s, n in by_state.most_common(12)))
    print("в окне по типу собственности:", ", ".join(f"{s} {n}" for s, n in by_own.most_common()))
    print(f"в окне, вероятно город Лос-Анджелес (нужен тестер LAFD): {sum(1 for r in rows if r['la_city_likely'])}")
    print(f"в окне, 3 и больше проверок с K0761: {sum(1 for r in rows if int(r['k0761_surveys']) >= 3)}")
    print(f"записано строк: {len(rows)} -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
