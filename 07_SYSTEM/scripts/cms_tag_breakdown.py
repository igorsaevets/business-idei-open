#!/usr/bin/env python3
"""cms_tag_breakdown.py — нарушения Life Safety Code домов престарелых по штатам, давности, повторам и сетям.

Для G2 идей IDEA-009 (двери, K0761) и IDEA-010 (журналы: K0712 учебные тревоги, K0918 генератор). Берёт те же два
набора CMS, что и `cms_lsc_tags.py` (Fire Safety Deficiencies ifjz-ge4w, Provider Information 4pq5-n9py), и считает:
- учреждения с нарушением за все три цикла и с даты --since (свежие — те, кто сейчас исправляет);
- повторы: учреждение получило код в двух и более разных проверках (хронически не справляется само);
- долю учреждений из сетей (Chain Name) — сеть может закупать централизованно;
- по штатам: учреждений всего, с нарушением с --since, доля.
Usage:
  python -I 07_SYSTEM/scripts/cms_tag_breakdown.py --work <папка вне репозитория> --tags 0761,0712,0918 \
      --since 2025-10-01 --out 03_RESEARCH/DEMAND_RADAR/data/cms_tag_states_<дата>.csv
"""
from __future__ import annotations

import argparse
import collections
import csv
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # -I убирает папку скрипта из sys.path
from cms_lsc_tags import download  # noqa: E402


def main(argv=None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--work", required=True, help="папка с CSV CMS (вне репозитория: файлы по 70 МБ)")
    ap.add_argument("--tags", required=True, help="коды без K через запятую, например 0761,0712,0918")
    ap.add_argument("--since", required=True, help="YYYY-MM-DD: свежие нарушения — с этой даты проверки")
    ap.add_argument("--out", required=True)
    ap.add_argument("--top", type=int, default=10)
    a = ap.parse_args(argv)
    tags = [t.strip().lstrip("Kk") for t in a.tags.split(",") if t.strip()]
    work = Path(a.work)
    work.mkdir(parents=True, exist_ok=True)
    fire, modified = download("ifjz-ge4w", work)
    prov, _ = download("4pq5-n9py", work)

    homes, state_of, chain, beds, owner = set(), {}, {}, {}, {}
    with open(prov, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            ccn = r["CMS Certification Number (CCN)"]
            homes.add(ccn)
            state_of[ccn] = r["State"]
            chain[ccn] = r["Chain Name"].strip()
            owner[ccn] = r["Ownership Type"].split(" - ")[0].strip() or "?"
            try:
                beds[ccn] = int(float(r["Number of Certified Beds"]))
            except ValueError:
                pass
    per_state = collections.Counter(state_of.values())

    dates_all, dates_by = [], collections.defaultdict(lambda: collections.defaultdict(set))
    with open(fire, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            d = r["Survey Date"]
            dates_all.append(d)
            t = r["Deficiency Tag Number"]
            if t in tags:
                dates_by[t][r["CMS Certification Number (CCN)"]].add(d)
    print(f"Домов престарелых: {len(homes)}; набор обновлён {modified}; даты проверок {min(dates_all)} … {max(dates_all)}")

    rows = []
    for t in tags:
        fac = dates_by[t]
        fresh = {c for c, ds in fac.items() if max(ds) >= a.since}
        repeat = {c for c, ds in fac.items() if len(ds) >= 2}
        in_chain = sum(1 for c in fresh if chain.get(c))
        b = [beds[c] for c in fresh if c in beds]
        print(f"K{t}: всего {len(fac)} учреждений; с {a.since} — {len(fresh)}; повтор в 2+ проверках — {len(repeat)}; "
              f"свежие в сетях — {in_chain} ({in_chain / max(len(fresh), 1):.0%}); медиана коек свежих — "
              f"{statistics.median(b) if b else '?'}")
        st = collections.Counter(state_of.get(c, "?") for c in fresh)
        top = ", ".join(f"{s} {n} ({n / per_state[s]:.0%})" for s, n in st.most_common(a.top) if per_state[s])
        print(f"   топ штатов (свежие, доля от домов штата): {top}")
        ch = collections.Counter(chain[c] for c in fresh if chain.get(c))
        big = sum(n for _, n in ch.most_common(10))
        print(f"   сети среди свежих: {len(ch)} разных; 10 крупнейших дают {big} учреждений "
              f"({big / max(len(fresh), 1):.0%}); самая большая — {ch.most_common(1)[0][1] if ch else 0}")
        own = collections.Counter(owner.get(c, "?") for c in fresh)
        print("   собственность свежих: " + ", ".join(f"{k} {v}" for k, v in own.most_common()))
        for s in sorted(per_state):
            rows.append([f"K{t}", s, per_state[s], st.get(s, 0), f"{st.get(s, 0) / per_state[s]:.3f}",
                         sum(1 for c in repeat if state_of.get(c) == s), a.since, modified])
    with open(a.out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["tag", "state", "homes", "cited_since", "share_since", "repeat_2plus", "since", "dataset_modified"])
        w.writerows(rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
