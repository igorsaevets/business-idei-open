# Proxy count of IGP ERA Level 1 / Level 2 facilities in Los Angeles County from the
# open SMARTS data on data.ca.gov (snapshot 2026-11-02). Prints aggregates only.
# NAL values: IGP Order 2014-0057-DWQ as amended, Table 2 (page 47 of the amended order).
# Exceedance rules (same order, finding 76/77 text): annual NAL - average of all results
# in a reporting year (Jul 1 - Jun 30) above the annual NAL; instantaneous NAL - two or
# more results above the instantaneous maximum (TSS 400, O&G 25) or outside pH 6.0-9.0.
# Non-detects are counted as 0 (conservative: fewer exceedances).
# Run from the project root WITHOUT a downloaded-data cwd:
#   python -P smarts_era_proxy.py <industrial_app.csv> <industrial_param.csv>
import collections
import csv
import re
import sys

ANNUAL = {
    "tss": 100.0, "og": 15.0, "zn": 0.26, "cu": 0.0332, "cn": 0.022, "pb": 0.262,
    "cod": 120.0, "al": 0.75, "fe": 1.0, "nn": 0.68, "tp": 2.0, "nh3": 2.14,
    "mg": 0.064, "as": 0.15, "cd": 0.0053, "ni": 1.02, "hg": 0.0014, "se": 0.005,
    "ag": 0.0183, "bod": 30.0,
}
INST = {"tss": 400.0, "og": 25.0}

PATTERNS = [
    ("tss", r"suspended solids"), ("og", r"oil|grease"), ("zn", r"^zinc"), ("cu", r"^copper"),
    ("cn", r"^cyanide"), ("pb", r"^lead"), ("cod", r"chemical oxygen"), ("al", r"^aluminum"),
    ("fe", r"^iron"), ("nn", r"nitrate.*nitrite|nitrite.*nitrate|n\+n"), ("tp", r"^phosphorus|total phosphorus"),
    ("nh3", r"^ammonia"), ("mg", r"^magnesium"), ("as", r"^arsenic"), ("cd", r"^cadmium"),
    ("ni", r"^nickel"), ("hg", r"^mercury"), ("se", r"^selenium"), ("ag", r"^silver"),
    ("bod", r"biochemical oxygen|^bod"), ("ph", r"^ph$|^ph\b"),
]
PAT = [(k, re.compile(p, re.I)) for k, p in PATTERNS]


def key_of(param):
    p = (param or "").strip()
    if re.search(r"dissolved", p, re.I):
        return None  # Table 2 metals are Total
    for k, rx in PAT:
        if rx.search(p):
            return k
    return None


def to_mgl(val, units):
    u = (units or "").strip().lower().replace("µ", "u")
    if u in ("ug/l", "ug/l as n", "ppb"):
        return val / 1000.0
    return val


def main():
    app_path, param_path = sys.argv[1], sys.argv[2]
    la_active, la_any, la_status = set(), set(), collections.Counter()
    with open(app_path, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            county = (r.get("FACILITY_COUNTY") or r.get("COUNTY") or "").strip().lower()
            if county != "los angeles":
                continue
            la_any.add(r["WDID"])
            la_status[(r.get("STATUS") or "").strip()] += 1
            if (r.get("STATUS") or "").strip().lower() == "active":
                la_active.add(r["WDID"])
    print("LA County facility rows by STATUS:", la_status.most_common(8))
    print("LA County active WDIDs:", len(la_active))

    vals = collections.defaultdict(list)       # (wdid, ry, key) -> [mg/L or pH]
    sampled = collections.defaultdict(set)     # ry -> wdids with any effluent result
    unk = collections.Counter()
    ry_dates = {}
    seen_types = collections.Counter()
    with open(param_path, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            w = r["WDID"]
            if w not in la_active:
                continue
            seen_types[(r.get("EVENT_TYPE"), r.get("MONITORING_LOCATION_TYPE"))] += 1
            if (r.get("MONITORING_LOCATION_TYPE") or "").strip().lower() != "effluent monitoring":
                continue
            try:
                ry = int(r["REPORTING_YEAR"])
            except (ValueError, KeyError):
                continue
            d = r.get("SAMPLE_DATE") or ""
            lo, hi = ry_dates.get(ry, (d, d))
            ry_dates[ry] = (min(lo, d), max(hi, d))
            k = key_of(r.get("PARAMETER"))
            if not k:
                unk[r.get("PARAMETER")] += 1
                continue
            q = (r.get("RESULT_QUALIFIER") or "").strip().upper()
            try:
                v = float(r.get("RESULT"))
            except (TypeError, ValueError):
                v = float("nan")
            if q in ("ND", "<", "DNQ") or v != v:
                if k == "ph":
                    continue
                v = 0.0
            else:
                v = v if k == "ph" else to_mgl(v, r.get("UNITS"))
            vals[(w, ry, k)].append(v)
            sampled[ry].add(w)

    print("event/location types seen (top):", seen_types.most_common(6))
    print("reporting-year date ranges (last 6):", sorted(ry_dates.items())[-6:])
    print("unmapped parameters (top 12):", unk.most_common(12))

    exc = collections.defaultdict(set)  # (wdid, ry) -> keys exceeded
    for (w, ry, k), xs in vals.items():
        hit = False
        if k == "ph":
            hit = sum(1 for x in xs if x < 6.0 or x > 9.0) >= 2
        else:
            if k in ANNUAL and sum(xs) / len(xs) > ANNUAL[k]:
                hit = True
            if k in INST and sum(1 for x in xs if x > INST[k]) >= 2:
                hit = True
        if hit:
            exc[(w, ry)].add(k)

    years = sorted(sampled)[-6:]
    print("RY | LA active facilities with effluent results | with any NAL exceedance | share")
    for ry in years:
        n = len(sampled[ry])
        e = sum(1 for w in sampled[ry] if exc.get((w, ry)))
        print(ry, n, e, f"{(e / n * 100 if n else 0):.0f}%", sep=" | ")
    # Level 2 proxy: same parameter exceeded in RY and in an earlier RY (any of the 3 prior)
    for ry in years[-3:]:
        l2 = 0
        for w in sampled[ry]:
            ks = exc.get((w, ry), set())
            if not ks:
                continue
            prior = set()
            for p in (ry - 1, ry - 2, ry - 3):
                prior |= exc.get((w, p), set())
            if ks & prior:
                l2 += 1
        print(f"RY {ry}: exceedance in a parameter also exceeded in one of the 3 prior RYs (Level 2 proxy): {l2}")
    top = collections.Counter()
    last = years[-1] if years else None
    for (w, ry), ks in exc.items():
        if ry == last:
            for k in ks:
                top[k] += 1
    print(f"RY {last} exceedances by parameter:", top.most_common(12))


if __name__ == "__main__":
    main()
