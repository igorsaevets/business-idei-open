"""Давление на предприятия IGP по открытым данным SMARTS: меры Water Board и нарушения по отчётным годам.

Промпт 17 (2026-11-21), условие N1 для IDEA-011 (`03_RESEARCH/DEMAND_RADAR/NO_CONTACT_DEMAND_2026-11-21.md` §0.3).
Печатает только итоги: ни названий предприятий, ни адресов, ни имён.

Запуск (данные недоверенные — с -I, пути аргументами):
    python -I smarts_enforcement_flow.py <violations.csv> <enforcement_actions.csv> [--county="Los Angeles"] [--permit=Industrial]

Данные: data.ca.gov, набор «stormwater-regulatory-including-enforcement-actions-information-and-water-quality-results»,
ресурсы Violations и Enforcement Actions (снимок 2026-11-02).
"""
import collections
import csv
import re
import sys
from datetime import date

csv.field_size_limit(10**9)

# Группы мер (Water Quality Enforcement Policy: устные, письма персонала и NOV — неформальные; приказы и штрафы — формальные).
INFORMAL = {"Verbal Communication", "SEL", "NNC", "1st NNC - AR", "2nd NNC - AR", "NTC"}
NOV = {"NOV"}
EXCLUDED_STATUS = {"Withdrawn", "Rescinded", "Draft"}

# Признаки ERA (уровни 1–2, NAL, QISP) в описании меры или нарушения.
ERA_RE = re.compile(
    r"\bERA\b|exceedance response|\blevel\s*(1|2|one|two|i{1,2})\b|\bNALs?\b|\bQISP\b|"
    r"action plan|technical report|numeric action level",
    re.I,
)


def to_date(s):
    s = (s or "").strip()
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return date(int(m[1]), int(m[2]), int(m[3]))
    m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if m:
        return date(int(m[3]), int(m[1]), int(m[2]))
    return None


def ry(d):
    """Отчётный год IGP: 1 июля — 30 июня; 2025-07-01 → '2025/26'."""
    if d is None:
        return None
    y = d.year if d.month >= 7 else d.year - 1
    return f"{y}/{str(y + 1)[2:]}"


def group(t):
    if t in INFORMAL:
        return "informal"
    if t in NOV:
        return "NOV"
    if t in ("Unknown", "", "NA"):
        return "unknown"
    return "formal"


def rows(path):
    with open(path, encoding="utf-8-sig", errors="replace", newline="") as f:
        yield from csv.DictReader(f)


def num(s):
    try:
        v = float(s)
        return 0.0 if v != v else v  # NaN → 0
    except (TypeError, ValueError):
        return 0.0


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    opts = dict(a[2:].split("=", 1) for a in sys.argv[1:] if a.startswith("--") and "=" in a)
    if len(args) != 2:
        print(__doc__)
        sys.exit(2)
    vpath, epath = args
    county = opts.get("county", "Los Angeles")
    permit = opts.get("permit", "Industrial")
    years = ["2021/22", "2022/23", "2023/24", "2024/25", "2025/26", "2026/27"]

    # --- Меры ---
    acts = collections.Counter()          # (ry, group)
    wdids = collections.defaultdict(set)  # (ry, group) -> WDID
    era_acts = collections.Counter()
    era_wdids = collections.defaultdict(set)
    types = collections.Counter()         # (ry, type)
    money = collections.defaultdict(lambda: [0.0, 0.0, 0])  # ry -> [assessed, received, n with money]
    era_tmpl = collections.Counter()
    excluded = collections.Counter()
    nodate = 0
    for r in rows(epath):
        if r.get("PERMIT_TYPE") != permit or r.get("PLACE_COUNTY") != county:
            continue
        if r.get("ENFORCEMENT_STATUS") in EXCLUDED_STATUS:
            excluded[r.get("ENFORCEMENT_STATUS")] += 1
            continue
        y = ry(to_date(r.get("ISSUANCE_DATE")))
        if y is None:
            nodate += 1
            continue
        t = r.get("ENFORCEMENT_TYPE", "")
        g = group(t)
        acts[(y, g)] += 1
        wdids[(y, g)].add(r.get("WDID"))
        types[(y, t)] += 1
        a, rec = num(r.get("TOTAL_ASSESSMENT")), num(r.get("RECEIVED_AMOUNT"))
        if a or rec:
            m = money[y]
            m[0] += a
            m[1] += rec
            m[2] += 1
        text = f"{r.get('DESCRIPTION', '')} {r.get('CORRECTIVE_ACTION', '')}"
        if ERA_RE.search(text):
            era_acts[(y, g)] += 1
            era_wdids[(y, g)].add(r.get("WDID"))
            era_tmpl[re.sub(r"\s+", " ", (r.get("DESCRIPTION") or "").strip())[:80]] += 1

    print(f"== Меры (Enforcement Actions): {permit}, округ {county}; исключены по статусу {dict(excluded)}, без даты {nodate}")
    print("отчётный год | неформальные | NOV | формальные | неизв. | NOV и выше: мер / предприятий")
    for y in years:
        inf, nv, fm, un = (acts[(y, g)] for g in ("informal", "NOV", "formal", "unknown"))
        hi = wdids[(y, "NOV")] | wdids[(y, "formal")]
        print(f"{y} | {inf} | {nv} | {fm} | {un} | {nv + fm} / {len(hi)}")
    print("формальные меры по типам (без NOV):")
    for y in years:
        lst = sorted(((t, c) for (yy, t), c in types.items() if yy == y and group(t) == "formal"), key=lambda x: -x[1])
        print(f"  {y}: {lst}")
    print("деньги по мерам (TOTAL_ASSESSMENT / RECEIVED_AMOUNT, $; мер с суммой):")
    for y in years:
        a, rec, n = money[y]
        print(f"  {y}: начислено {a:,.0f} / получено {rec:,.0f} / мер {n}")
    print("меры с признаками ERA (уровни 1–2, NAL, QISP) — мер / предприятий:")
    for y in years:
        parts = []
        for g in ("informal", "NOV", "formal", "unknown"):
            if era_acts[(y, g)]:
                parts.append(f"{g} {era_acts[(y, g)]}/{len(era_wdids[(y, g)])}")
        print(f"  {y}: {', '.join(parts) or '0'}")
    print("частые описания мер с признаками ERA (шаблоны, ≥3 одинаковых):")
    for d, c in era_tmpl.most_common(12):
        if c >= 3:
            print(f"  {c:5d} | {d}")

    # --- Нарушения ---
    vt = collections.Counter()
    vw = collections.defaultdict(set)
    era_v = collections.Counter()
    era_vw = collections.defaultdict(set)
    for r in rows(vpath):
        if r.get("PERMIT_TYPE") != permit or r.get("PLACE_COUNTY") != county:
            continue
        if r.get("VIOLATION_STATUS") == "Dismissed":
            continue
        y = ry(to_date(r.get("OCCURRENCE_DATE")) or to_date(r.get("DISCOVERY_DATE")))
        if y is None:
            continue
        t = r.get("VIOLATION_TYPE", "")
        vt[(y, t)] += 1
        vw[y].add(r.get("WDID"))
        if ERA_RE.search(f"{r.get('DESCRIPTION', '')} {r.get('MEMO', '')}"):
            era_v[y] += 1
            era_vw[y].add(r.get("WDID"))
    print(f"\n== Нарушения (Violations, без Dismissed): {permit}, округ {county}")
    for y in years:
        lst = sorted(((t, c) for (yy, t), c in vt.items() if yy == y), key=lambda x: -x[1])[:6]
        print(f"  {y}: предприятий {len(vw[y])}; с признаками ERA {era_v[y]} (предприятий {len(era_vw[y])}); типы {lst}")


if __name__ == "__main__":
    main()
