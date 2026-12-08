# Counts FMCSA safety ratings by rating year from the public Company Census File
# (data.transportation.gov/d/az4n-8mr2). Prints aggregates only: no carrier rows,
# no names, phones or emails. Run: python -I fmcsa_ratings_by_year.py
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


def main():
    latest = q({"$select": "max(safety_rating_date) as d"})
    print("latest safety_rating_date:", latest)
    print("year | S | C | U | C+U")
    for y in range(2015, 2027):
        rows = q({
            "$select": "safety_rating, count(*) as n",
            "$where": f"safety_rating_date >= '{y}0101' AND safety_rating_date <= '{y}1231'",
            "$group": "safety_rating",
        })
        d = {r.get("safety_rating"): int(r["n"]) for r in rows}
        print(y, d.get("S", 0), d.get("C", 0), d.get("U", 0), d.get("C", 0) + d.get("U", 0), sep=" | ")
    # last 12 months window (rating date >= 2025-11-21)
    rows = q({
        "$select": "safety_rating, count(*) as n",
        "$where": "safety_rating_date >= '20251121'",
        "$group": "safety_rating",
    })
    print("last 12 months (>=20251121):", {r.get("safety_rating"): int(r["n"]) for r in rows})
    # status of recent C/U (active or not) and review type
    rows = q({
        "$select": "safety_rating, status_code, count(*) as n",
        "$where": "safety_rating_date >= '20251121' AND safety_rating in ('C','U')",
        "$group": "safety_rating, status_code",
    })
    print("recent C/U by status_code:", [(r.get("safety_rating"), r.get("status_code"), r["n"]) for r in rows])
    rows = q({
        "$select": "review_type, count(*) as n",
        "$where": "safety_rating_date >= '20251121' AND safety_rating in ('C','U')",
        "$group": "review_type",
    })
    print("recent C/U by review_type:", [(r.get("review_type"), r["n"]) for r in rows])
    # fleet size of recent C/U (power_units is text; bucket in Python)
    rows = q({
        "$select": "power_units, count(*) as n",
        "$where": "safety_rating_date >= '20251121' AND safety_rating in ('C','U')",
        "$group": "power_units",
        "$limit": "5000",
    })
    buckets = {"0-1": 0, "2-5": 0, "6-10": 0, "11-50": 0, "51+": 0, "blank/bad": 0}
    for r in rows:
        n = int(r["n"])
        try:
            pu = int(float(r.get("power_units") or ""))
        except ValueError:
            buckets["blank/bad"] += n
            continue
        if pu <= 1:
            buckets["0-1"] += n
        elif pu <= 5:
            buckets["2-5"] += n
        elif pu <= 10:
            buckets["6-10"] += n
        elif pu <= 50:
            buckets["11-50"] += n
        else:
            buckets["51+"] += n
    print("recent C/U by power units:", buckets)
    # state split of recent C/U, top 10
    rows = q({
        "$select": "phy_state, count(*) as n",
        "$where": "safety_rating_date >= '20251121' AND safety_rating in ('C','U')",
        "$group": "phy_state",
        "$order": "n DESC",
        "$limit": "10",
    })
    print("recent C/U top states:", [(r.get("phy_state"), r["n"]) for r in rows])


if __name__ == "__main__":
    main()
