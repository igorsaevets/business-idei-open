# -*- coding: utf-8 -*-
"""Поток прошений FAA по 49 U.S.C. 44807 для сельхоз-дронов (промпт 16, 2026-11-21).

Источник — открытый API regulations.gov v4 (ключ DEMO_KEY: 30 запросов в час), поиск документов FAA
по словам «44807 agricultural» за период. Печатает только итоги: без названий заявителей
(среди них есть физические лица).

Запуск: python -I faa_44807_ag_flow.py <папка для json> [--since 2025-11-21] [--until 2026-11-21]
"""
import collections
import json
import os
import random
import sys
import time
import urllib.parse
import urllib.request

API = "https://api.regulations.gov/v4/documents"


def fetch(params, out_path):
    url = API + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        body = r.read()
    with open(out_path, "wb") as f:
        f.write(body)
    return json.loads(body)


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    out_dir = argv[0]
    since, until = "2025-11-21", "2026-11-21"
    for a in argv[1:]:
        if a.startswith("--since="):
            since = a.split("=", 1)[1]
        if a.startswith("--until="):
            until = a.split("=", 1)[1]
    docs, page = [], 1
    while True:
        params = {
            "filter[searchTerm]": "44807 agricultural",
            "filter[agencyId]": "FAA",
            "filter[postedDate][ge]": since,
            "filter[postedDate][le]": until,
            "page[size]": 250,
            "page[number]": page,
            "api_key": "DEMO_KEY",
        }
        d = fetch(params, os.path.join(out_dir, f"regs_44807_ag_p{page}.json"))
        docs += d.get("data", [])
        meta = d.get("meta", {})
        if not meta.get("hasNextPage"):
            break
        page += 1
        time.sleep(random.uniform(2, 9))
    print(f"период {since} … {until}: документов {meta.get('totalElements')}, получено {len(docs)}")
    dockets = collections.Counter(x["attributes"].get("docketId") for x in docs)
    print("уникальных дел (docket):", len(dockets))
    first = [x for x in docs if x["id"].endswith("-0001")]
    print("документов -0001 (обычно само прошение):", len(first))
    print("тип документа:", dict(collections.Counter(x["attributes"].get("documentType") for x in docs).most_common()))
    kinds = collections.Counter()
    for x in docs:
        t = (x["attributes"].get("title") or "").lower()
        if "grant" in t:
            kinds["в названии grant"] += 1
        elif "denial" in t or "deny" in t:
            kinds["в названии denial"] += 1
        elif "exemption/rulemaking" in t or "petition" in t:
            kinds["прошение"] += 1
        else:
            kinds["другое"] += 1
    print("вид по названию:", dict(kinds))
    biz = sum(1 for x in first if any(w in (x["attributes"].get("title") or "") for w in ("LLC", "Inc", "INC", "Corp", "Co.", "Company", "Ltd", "L.L.C")))
    print("из -0001 у заявителя в названии форма компании (LLC/Inc/…):", biz)
    months = collections.Counter((x["attributes"].get("postedDate") or "")[:7] for x in first)
    print("прошения (-0001) по месяцам:", dict(sorted(months.items())))


if __name__ == "__main__":
    main(sys.argv[1:])
