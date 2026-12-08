#!/usr/bin/env python3
"""atlassian_dc_gap.py — линза «спрос без предложения»: приложения Atlassian Data Center без облачной версии.

Atlassian закрывает Data Center (Jira, Jira Service Management, Confluence, Crowd): новым клиентам продажи закрыты
с 2026-03-30, существующим — с 2028-03-30, 2029-03-28 подписки и приложения Marketplace становятся «только чтение»
(https://www.atlassian.com/licensing/data-center-end-of-life, открыт 2026-11-16). Клиент, который держится за
приложение без облачной версии, должен найти замену в облаке — это спрос, которому пока некуда уйти.

Что делает (публичный REST API Marketplace, без ключа):
  1) список приложений с hosting=datacenter для jira / confluence / crowd;
  2) у кого активных установок ≥ --min-installs: есть ли облачная версия под тем же ключом;
  3) у кого её нет: платное ли приложение в DC и есть ли в облаке листинг того же вендора под другим ключом
     (поиск по названию) — иначе «облачной версии не нашли».
Ограничения: totalInstalls — счётчик Marketplace (может включать старые серверные установки); «нет версии под тем же
ключом» ≠ «нет замены»: замену может дать другой вендор — это проверяется руками по категории.

Usage: python 07_SYSTEM/scripts/atlassian_dc_gap.py --out 03_RESEARCH/DEMAND_RADAR/data/atlassian_dc_gap_2026-11-16.csv
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = "https://marketplace.atlassian.com"
UA = {"User-Agent": "business-research/1.0 (public marketplace API)", "Accept": "application/json"}
STATS = {"requests": 0}


def get(path: str, log) -> tuple[int, dict | None]:
    """GET с паузой случайной длины (не метроном), тайм-аутом 30 с и двумя повторами на 429/5xx."""
    for attempt in range(3):
        time.sleep(random.uniform(0.2, 0.9))
        STATS["requests"] += 1
        if STATS["requests"] % 50 == 0:
            print(f"... {STATS['requests']} запросов", file=log, flush=True)
        try:
            req = urllib.request.Request(BASE + path, headers=UA)
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and attempt < 2:
                time.sleep(random.uniform(3, 11))
                continue
            return e.code, None
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            if attempt < 2:
                time.sleep(random.uniform(3, 11))
                continue
            print(f"ERR {path}: {type(e).__name__}", file=log, flush=True)
            return 0, None
    return 0, None


def list_dc(app: str, log) -> list[dict]:
    out, offset = [], 0
    while True:
        q = urllib.parse.urlencode({"hosting": "datacenter", "application": app, "limit": 50, "offset": offset})
        st, d = get(f"/rest/2/addons?{q}", log)
        if st != 200 or not d:
            print(f"ERR список {app} offset={offset}: HTTP {st}", file=log, flush=True)
            break
        items = d.get("_embedded", {}).get("addons", [])
        for a in items:
            e = a.get("_embedded", {})
            dist, rev = e.get("distribution") or {}, e.get("reviews") or {}
            out.append({
                "app": app, "key": a.get("key", ""), "name": (a.get("name") or "").strip(),
                "vendor": ((e.get("vendor") or {}).get("name") or "").strip(),
                "installs": int(dist.get("totalInstalls") or 0), "downloads": int(dist.get("downloads") or 0),
                "stars": round(float(rev.get("averageStars") or 0), 2), "reviews": int(rev.get("count") or 0),
                "categories": "; ".join(c.get("name", "") for c in (e.get("categories") or [])),
                "url": BASE + ((a.get("_links") or {}).get("alternate") or {}).get("href", ""),
            })
        offset += len(items)
        if not items or offset >= int(d.get("count") or 0):
            break
    return out


def main(argv=None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apps", default="jira,confluence,crowd")
    ap.add_argument("--min-installs", type=int, default=1000)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    log = sys.stderr
    rows: dict[str, dict] = {}
    for app in a.apps.split(","):
        for r in list_dc(app.strip(), log):
            if r["key"] and r["key"] not in rows:
                rows[r["key"]] = r
    total = len(rows)
    big = [r for r in rows.values() if r["installs"] >= a.min_installs]
    print(f"DC-приложений: {total}; с установками ≥ {a.min_installs}: {len(big)}", file=log, flush=True)
    for r in big:
        st, _ = get(f"/rest/2/addons/{urllib.parse.quote(r['key'])}/versions/latest?hosting=cloud", log)
        r["cloud_same_key"] = {200: "yes", 404: "no"}.get(st, f"http {st}")
    for r in (x for x in big if x["cloud_same_key"] == "no"):
        st, _ = get(f"/rest/2/addons/{urllib.parse.quote(r['key'])}/pricing/datacenter/live", log)
        r["paid_dc"] = {200: "yes", 404: "no"}.get(st, f"http {st}")
        words = " ".join(r["name"].replace(" for Jira", "").replace(" for Confluence", "").split()[:4])
        q = urllib.parse.urlencode({"hosting": "cloud", "text": words, "limit": 10})
        st, d = get(f"/rest/2/addons?{q}", log)
        same_vendor = ""
        if st == 200 and d:
            for c in d.get("_embedded", {}).get("addons", []):
                v = ((c.get("_embedded", {}).get("vendor") or {}).get("name") or "").strip()
                if v and v == r["vendor"]:
                    same_vendor = c.get("key", "")
                    break
        r["cloud_other_key_same_vendor"] = same_vendor or ("no" if st == 200 else f"http {st}")
    cols = ["app", "key", "name", "vendor", "installs", "downloads", "stars", "reviews", "paid_dc",
            "cloud_same_key", "cloud_other_key_same_vendor", "categories", "url"]
    big.sort(key=lambda r: -r["installs"])
    with open(a.out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in big:
            w.writerow({c: r.get(c, "") for c in cols})
    gap = [r for r in big if r.get("cloud_same_key") == "no" and r.get("cloud_other_key_same_vendor") == "no"]
    print(f"Итог: DC-приложений {total}; ≥ {a.min_installs} установок — {len(big)}; без облачной версии под тем же "
          f"ключом — {sum(r.get('cloud_same_key') == 'no' for r in big)}; и без облачного листинга того же вендора — "
          f"{len(gap)} (из них платных в DC: {sum(r.get('paid_dc') == 'yes' for r in gap)}); запросов {STATS['requests']}")
    for r in gap[:30]:
        print(f"{r['installs']:>7} уст. | {r['stars']:.1f}★ {r['reviews']:>4} отз. | платное DC: {r.get('paid_dc')} | "
              f"{r['app']:<10} | {r['name'][:60]} | {r['vendor'][:30]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
