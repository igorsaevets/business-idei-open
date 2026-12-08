"""Федеральные контракты по ключевым словам (USAspending API v2, без ключа): сколько, у кого, почём, сколько заявок.

Промпт 17 (2026-11-21), сигналы P, C и $ для IDEA-009 (`03_RESEARCH/DEMAND_RADAR/NO_CONTACT_DEMAND_2026-11-21.md` §0.2).
Ответы API сохраняет в папку из аргумента (вне git); печатает итоги. Имя исполнителя печатает, только если в нём
есть признак компании (LLC, INC, CORP…); иначе — «[без признака компании]»: среди исполнителей бывают физлица.

Запуск:
    python -I usaspending_keyword_awards.py <out_dir> --kw="fire door inspection" [--kw="NFPA 80"] [--since=2022-01-01] [--until=2026-11-21]
"""
import json
import random
import re
import statistics
import sys
import time
import urllib.request
from pathlib import Path

API = "https://api.usaspending.gov/api/v2"
CORP_RE = re.compile(
    r"\b(LLC|L\.L\.C|INC|INCORPORATED|CORP|CORPORATION|CO|COMPANY|LTD|LP|LLP|PLLC|PC|GROUP|SERVICES?|"
    r"SOLUTIONS|ENTERPRISES?|INDUSTRIES|SYSTEMS|TECHNOLOG(Y|IES)|CONSTRUCTION|CONTRACTORS?|ASSOCIATES|"
    r"PARTNERS|HOLDINGS|INTERNATIONAL|ENGINEERING|FIRE|PROTECTION|SAFETY|DOOR|HARDWARE|SECURITY)\b",
    re.I,
)
DOORS_RE = re.compile(r"(\d[\d,]{0,6})\s*(?:fire[- ]rated\s+|fire\s+|rated\s+)?doors?\b", re.I)


def post(path, body):
    req = urllib.request.Request(
        API + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.load(r)


def get(path):
    with urllib.request.urlopen(API + path, timeout=90) as r:
        return json.load(r)


def who(name):
    name = (name or "").strip()
    return name if CORP_RE.search(name) else "[без признака компании]"


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    kws = [a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--kw=")]
    opts = dict(a[2:].split("=", 1) for a in sys.argv[1:] if a.startswith("--") and "=" in a and not a.startswith("--kw="))
    if len(args) != 1 or not kws:
        print(__doc__)
        sys.exit(2)
    out = Path(args[0])
    out.mkdir(parents=True, exist_ok=True)
    since, until = opts.get("since", "2022-01-01"), opts.get("until", "2026-11-21")
    fields = ["Award ID", "Recipient Name", "Award Amount", "Description", "Awarding Agency", "Awarding Sub Agency",
              "Start Date", "End Date", "generated_internal_id"]
    awards = {}
    for kw in kws:
        page = 1
        while True:
            body = {"filters": {"keywords": [kw], "award_type_codes": ["A", "B", "C", "D"],
                                "time_period": [{"start_date": since, "end_date": until}]},
                    "fields": fields, "page": page, "limit": 100, "sort": "Award Amount", "order": "desc"}
            res = post("/search/spending_by_award/", body)
            (out / f"search_{re.sub(r'[^A-Za-z0-9]+', '_', kw)}_p{page}.json").write_text(json.dumps(res), encoding="utf-8")
            for a in res.get("results", []):
                awards.setdefault(a["generated_internal_id"], a)
            if not res.get("page_metadata", {}).get("hasNext"):
                break
            page += 1
            time.sleep(random.uniform(1.0, 4.0))
        print(f"ключ «{kw}»: всего уникальных наград после него — {len(awards)}")
        time.sleep(random.uniform(1.0, 4.0))

    rows = []
    for gid, a in awards.items():
        time.sleep(random.uniform(0.5, 2.5))
        try:
            d = get(f"/awards/{gid}/")
        except Exception as e:  # noqa: BLE001 — сеть: печатаем и идём дальше
            print(f"  деталь не получена: {gid}: {e}")
            d = {}
        (out / f"award_{re.sub(r'[^A-Za-z0-9]+', '_', gid)}.json").write_text(json.dumps(d), encoding="utf-8")
        ltc = d.get("latest_transaction_contract_data") or {}
        desc = (a.get("Description") or "").strip()
        m = DOORS_RE.search(desc)
        doors = int(m.group(1).replace(",", "")) if m else None
        amt = a.get("Award Amount") or 0
        rows.append({
            "date": (a.get("Start Date") or "")[:10], "agency": a.get("Awarding Sub Agency") or a.get("Awarding Agency"),
            "vendor": who(a.get("Recipient Name")), "amount": amt, "doors": doors,
            "per_door": round(amt / doors, 2) if doors and amt else None,
            "offers": ltc.get("number_of_offers_received"), "set_aside": ltc.get("type_set_aside_description") or ltc.get("type_set_aside"),
            "pop_state": ((d.get("place_of_performance") or {}).get("state_code")), "desc": desc[:110],
        })
    rows.sort(key=lambda r: r["date"])
    print(f"\n== Наград: {len(rows)} ({since} — {until}); ключи: {kws}")
    print("дата | ведомство | штат | исполнитель | сумма $ | дверей | $/дверь | заявок | set-aside | описание")
    for r in rows:
        print(f"{r['date']} | {r['agency']} | {r['pop_state']} | {r['vendor']} | {r['amount']:,.0f} | {r['doors']} | "
              f"{r['per_door']} | {r['offers']} | {r['set_aside']} | {r['desc']}")
    offers = [int(r["offers"]) for r in rows if str(r["offers"] or "").isdigit()]
    per_door = [r["per_door"] for r in rows if r["per_door"]]
    sa = [r for r in rows if r["set_aside"] and not re.search(r"no set aside|^NONE$", str(r["set_aside"]), re.I)]
    print(f"\nитог: наград {len(rows)}; с числом заявок {len(offers)}, медиана заявок {statistics.median(offers) if offers else '—'}; "
          f"с ценой за дверь {len(per_door)}, медиана $/дверь {statistics.median(per_door) if per_door else '—'}; "
          f"с set-aside {len(sa)}; медиана суммы ${statistics.median([r['amount'] for r in rows]) if rows else 0:,.0f}")


if __name__ == "__main__":
    main()
