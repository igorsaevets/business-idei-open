# Follow-up to smarts_era_proxy.py: permit-type split of LA County active facilities,
# facilities that should sample but reported no effluent results, and a statewide
# exceedance count for cross-checking. Aggregates only.
# Run: python -I smarts_era_proxy2.py <industrial_app.csv> <industrial_param.csv>
import collections
import csv
import sys

sys.path.insert(0, sys.argv[0].rsplit("/", 1)[0] if "/" in sys.argv[0] else ".")
from smarts_era_proxy import ANNUAL, INST, key_of, to_mgl  # noqa: E402


def main():
    app_path, param_path = sys.argv[1], sys.argv[2]
    county_of, ptype_of = {}, {}
    active = set()
    la_ptype = collections.Counter()
    with open(app_path, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            if (r.get("STATUS") or "").strip().lower() != "active":
                continue
            w = r["WDID"]
            active.add(w)
            c = (r.get("FACILITY_COUNTY") or r.get("COUNTY") or "").strip().lower()
            county_of[w] = c
            ptype_of[w] = (r.get("PERMIT_TYPE") or "").strip()
            if c == "los angeles":
                la_ptype[ptype_of[w]] += 1
    print("statewide active WDIDs:", len(active))
    print("LA active by PERMIT_TYPE:", la_ptype.most_common())
    print("statewide active by PERMIT_TYPE:", collections.Counter(ptype_of.values()).most_common())

    vals = collections.defaultdict(list)
    sampled = collections.defaultdict(set)
    with open(param_path, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            w = r["WDID"]
            if w not in active:
                continue
            if (r.get("MONITORING_LOCATION_TYPE") or "").strip().lower() != "effluent monitoring":
                continue
            try:
                ry = int(r["REPORTING_YEAR"])
            except (ValueError, KeyError):
                continue
            if ry not in (2022, 2023, 2024, 2025):
                continue
            sampled[ry].add(w)
            k = key_of(r.get("PARAMETER"))
            if not k:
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

    exc = collections.defaultdict(set)
    for (w, ry, k), xs in vals.items():
        if k == "ph":
            hit = sum(1 for x in xs if x < 6.0 or x > 9.0) >= 2
        else:
            hit = (k in ANNUAL and sum(xs) / len(xs) > ANNUAL[k]) or (k in INST and sum(1 for x in xs if x > INST[k]) >= 2)
        if hit:
            exc[(w, ry)].add(k)

    for ry in (2024, 2025):
        n = len(sampled[ry])
        e = [w for w in sampled[ry] if exc.get((w, ry))]
        l2 = [w for w in e if exc[(w, ry)] & (exc.get((w, ry - 1), set()) | exc.get((w, ry - 2), set()) | exc.get((w, ry - 3), set()))]
        by_c = collections.Counter(county_of.get(w, "") for w in e)
        print(f"statewide RY{ry}: sampled {n}, any exceedance {len(e)}, Level-2 proxy {len(l2)}; top counties {by_c.most_common(6)}")
    # LA facilities that are not NEC and reported no effluent results
    la_ind = [w for w in active if county_of.get(w) == "los angeles" and "nec" not in ptype_of.get(w, "").lower()]
    none_2425 = [w for w in la_ind if w not in sampled[2024] and w not in sampled[2025]]
    print("LA active non-NEC:", len(la_ind), "| with no effluent results in RY2024 and RY2025:", len(none_2425))


if __name__ == "__main__":
    main()
