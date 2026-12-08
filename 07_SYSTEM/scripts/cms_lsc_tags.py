#!/usr/bin/env python3
"""cms_lsc_tags.py — спрос по нарушениям пожарной безопасности домов престарелых (CMS Provider Data Catalog).

Набор CMS «Fire Safety Deficiencies» (ifjz-ge4w): нарушения Life Safety Code за три последних цикла проверок по каждому
дому престарелых — с названием, адресом и кодом нарушения (K-tag). Нарушение = учреждение обязано исправить и обычно
нанимает подрядчика: это спрос с поимённым списком покупателей. Знаменатель — «Provider Information» (4pq5-n9py).

Скачивает два CSV одним запросом каждый (curl: встроенный клиент Python CMS отклоняет с 403), печатает топ кодов по
числу учреждений и пишет сводку в --out. Usage:
  python 07_SYSTEM/scripts/cms_lsc_tags.py --work <папка вне репозитория> --out 03_RESEARCH/DEMAND_RADAR/data/cms_lsc_tags_<дата>.csv
"""
from __future__ import annotations

import argparse
import collections
import csv
import json
import subprocess
import sys
from pathlib import Path

META = "https://data.cms.gov/provider-data/api/1/metastore/schemas/dataset/items/{}"


def curl(url: str, out: Path | None = None) -> str:
    cmd = ["curl", "-sSf", "--max-time", "600", url] + (["-o", str(out)] if out else [])
    return subprocess.run(cmd, check=True, capture_output=True, text=out is None, timeout=660).stdout or ""


def download(dataset: str, work: Path) -> tuple[Path, str]:
    meta = json.loads(curl(META.format(dataset)))
    url = meta["distribution"][0]["downloadURL"]
    dst = work / url.rsplit("/", 1)[-1]
    if not dst.exists():
        curl(url, dst)
    return dst, meta.get("modified", "?")


def main(argv=None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--work", required=True, help="куда скачать CSV (вне репозитория: файлы по 70 МБ)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--top", type=int, default=25)
    a = ap.parse_args(argv)
    work = Path(a.work)
    work.mkdir(parents=True, exist_ok=True)
    fire, modified = download("ifjz-ge4w", work)
    prov, _ = download("4pq5-n9py", work)
    with open(prov, encoding="utf-8-sig", newline="") as f:
        homes = {r["CMS Certification Number (CCN)"] for r in csv.DictReader(f)}
    by_tag, cites, desc = collections.defaultdict(set), collections.Counter(), {}
    with open(fire, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            t, ccn = r["Deficiency Tag Number"], r["CMS Certification Number (CCN)"]
            by_tag[t].add(ccn)
            cites[t] += 1
            desc.setdefault(t, r["Deficiency Description"].strip())
    rows = sorted(by_tag.items(), key=lambda kv: -len(kv[1]))
    with open(a.out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["tag", "facilities", "share_of_all_homes", "citations", "description", "dataset_modified"])
        for t, s in rows:
            w.writerow([f"K{t}", len(s), f"{len(s) / len(homes):.3f}", cites[t], desc[t], modified])
    print(f"Домов престарелых: {len(homes)}; набор нарушений обновлён {modified}; кодов: {len(rows)}")
    for t, s in rows[: a.top]:
        print(f"K{t}: {len(s):>5} учреждений ({len(s) / len(homes):.1%}), {cites[t]:>5} нарушений | {desc[t][:90]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
