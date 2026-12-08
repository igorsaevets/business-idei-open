# Bounds how many recent "S" ratings are upgrades of earlier C/U ratings:
# for ratings dated in the last 12 months, compares review_date with
# safety_rating_date (dates only, no carrier identifiers are fetched).
# Run: python -I fmcsa_upgrade_bound.py
import datetime as dt
import json
import random
import time
import urllib.parse
import urllib.request

BASE = "https://data.transportation.gov/resource/az4n-8mr2.json"


def q(params):
    url = BASE + "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=180) as r:
        data = json.load(r)
    time.sleep(random.uniform(0.5, 3.0))
    return data


def gap_days(r):
    try:
        a = dt.datetime.strptime(r["review_date"], "%Y%m%d")
        b = dt.datetime.strptime(r["safety_rating_date"], "%Y%m%d")
    except (KeyError, ValueError):
        return None
    return (b - a).days


def summarize(label, rows):
    gaps = [g for g in (gap_days(r) for r in rows) if g is not None]
    types = {}
    for r in rows:
        types[r.get("review_type")] = types.get(r.get("review_type"), 0) + 1
    buckets = {"<0": 0, "0-30": 0, "31-90": 0, "91-365": 0, ">365": 0}
    for g in gaps:
        if g < 0:
            buckets["<0"] += 1
        elif g <= 30:
            buckets["0-30"] += 1
        elif g <= 90:
            buckets["31-90"] += 1
        elif g <= 365:
            buckets["91-365"] += 1
        else:
            buckets[">365"] += 1
    gaps.sort()
    med = gaps[len(gaps) // 2] if gaps else None
    print(label, "rows", len(rows), "review_type", types, "gap review->rating days", buckets, "median", med)


def main():
    for rating in ("S", "C", "U"):
        rows = q({
            "$select": "review_type, review_date, safety_rating_date",
            "$where": f"safety_rating_date >= '20251121' AND safety_rating = '{rating}'",
            "$limit": "50000",
        })
        summarize(rating, rows)
    # review_date of recent compliance reviews regardless of rating date:
    rows = q({
        "$select": "safety_rating, count(*) as n",
        "$where": "review_date >= '20251121' AND review_type = 'C'",
        "$group": "safety_rating",
    })
    print("records with a compliance review (type C) dated in last 12 months, by current rating:",
          [(r.get("safety_rating"), r["n"]) for r in rows])
    rows = q({
        "$select": "review_type, count(*) as n",
        "$where": "review_date >= '20251121'",
        "$group": "review_type",
    })
    print("records with any review dated in last 12 months, by review_type:",
          [(r.get("review_type"), r["n"]) for r in rows])


if __name__ == "__main__":
    main()
