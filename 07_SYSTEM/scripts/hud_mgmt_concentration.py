"""IDEA-014 G2: who manages the properties that failed NSPIRE? (2026-11-22)

Joins HUD Physical Inspection Scores (multifamily, and public housing) with HUD's
"Multifamily Properties with Assistance & Section 8 Contracts" workbook (management agent per property).
Untrusted downloads: run with -I and pass paths as arguments.

    python -I hud_mgmt_concentration.py <pis_multifamily.xlsx> <mf_properties_sec8.xlsx> [<pis_public_housing.xlsx>] [--asof=2026-04-08]

Prints AGGREGATES only (counts and shares). No names of people; agent names are not printed at all.
Portfolio size of a management agent = number of properties it manages in the Section 8 workbook
(by mgmt_agent_participant_id). The card's "no" condition: more than 70% of failed properties are
managed by agents with >= 20 properties.
"""
import collections
import datetime as dt
import sys

import openpyxl


def rows(path):
    wb = openpyxl.load_workbook(path, read_only=True)
    ws = wb.worksheets[0]
    it = ws.iter_rows(values_only=True)
    head = [str(h).strip() if h is not None else "" for h in next(it)]
    for r in it:
        yield dict(zip(head, r))


def to_date(v):
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    s = str(v or "").strip()[:10]
    try:
        return dt.date.fromisoformat(s)
    except ValueError:
        return None


def to_int(v):
    try:
        return int(float(str(v).strip()))
    except (TypeError, ValueError):
        return None


def norm_id(v):
    s = str(v or "").strip()
    return s[:-2] if s.endswith(".0") else s


def share(k, n):
    return f"{k}/{n} = {k / n * 100:.0f}%" if n else f"{k}/0"


LEGAL = {"inc", "llc", "l", "c", "corp", "corporation", "co", "company", "ltd", "lp", "llp", "the", "of", "pc"}


def norm_name(v):
    """Method 2: one company may hold several participant ids; group by its name without legal suffixes."""
    s = "".join(ch if ch.isalnum() else " " for ch in str(v or "").lower())
    return " ".join(w for w in s.split() if w not in LEGAL)


def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    asof = dt.date(2026, 4, 8)
    for a in argv:
        if a.startswith("--asof="):
            asof = dt.date.fromisoformat(a.split("=", 1)[1])
    pis_mf, sec8 = args[0], args[1]
    pis_ph = args[2] if len(args) > 2 else None
    start = asof - dt.timedelta(days=365)

    agent_of, units_of, owner_of, name_of = {}, {}, {}, {}
    agent_size = collections.Counter()
    name_size = collections.Counter()
    owner_size = collections.Counter()
    agent_type = {}
    n_sec8 = 0
    for r in rows(sec8):
        pid = norm_id(r.get("property_id"))
        if not pid:
            continue
        n_sec8 += 1
        ag = norm_id(r.get("mgmt_agent_participant_id"))
        ow = norm_id(r.get("owner_participant_id"))
        nm = norm_name(r.get("mgmt_agent_org_name")) or ("id:" + ag if ag else "")
        agent_of[pid] = ag
        owner_of[pid] = ow
        name_of[pid] = nm
        units_of[pid] = to_int(r.get("property_total_unit_count"))
        if ag:
            agent_size[ag] += 1
            agent_type[ag] = str(r.get("mgmt_agent_company_type") or "").strip()
        if nm:
            name_size[nm] += 1
        if ow:
            owner_size[ow] += 1
    print(f"method 2 (by agent name without legal suffixes): {len(name_size)} names; "
          f">=20 properties: {sum(1 for n in name_size if name_size[n] >= 20)} names hold "
          f"{sum(name_size[n] for n in name_size if name_size[n] >= 20)} properties")
    print(f"Section 8 workbook: {n_sec8} properties, {len(agent_size)} management agents, {len(owner_size)} owners")
    print("agents by portfolio size:", {b: sum(1 for a in agent_size if lo <= agent_size[a] <= hi)
                                       for b, lo, hi in (("1", 1, 1), ("2-4", 2, 4), ("5-19", 5, 19), ("20-49", 20, 49), ("50+", 50, 10 ** 9))})
    print("properties by agent portfolio:", {b: sum(agent_size[a] for a in agent_size if lo <= agent_size[a] <= hi)
                                            for b, lo, hi in (("1", 1, 1), ("2-4", 2, 4), ("5-19", 5, 19), ("20-49", 20, 49), ("50+", 50, 10 ** 9))})
    print("agent company types:", collections.Counter(agent_type.values()).most_common(6))

    bands = {"fail<60": (0, 59), "60-79": (60, 79), "80+": (80, 100)}
    stat = {b: collections.Counter() for b in bands}
    n12 = 0
    for r in rows(pis_mf):
        d = to_date(r.get("INSPECTION_DATE"))
        sc = to_int(r.get("INSPECTION_SCORE"))
        if d is None or sc is None or not (start < d <= asof):
            continue
        n12 += 1
        b = next(k for k, (lo, hi) in bands.items() if lo <= sc <= hi)
        pid = norm_id(r.get("PROPERTY_ID"))
        st = stat[b]
        st["n"] += 1
        if pid not in agent_of:
            st["not_in_sec8"] += 1
            continue
        st["in_sec8"] += 1
        ag = agent_of[pid]
        size = agent_size.get(ag, 0) if ag else 0
        if not ag:
            st["no_agent"] += 1
        elif size >= 50:
            st["agent50+"] += 1
        elif size >= 20:
            st["agent20-49"] += 1
        elif size >= 5:
            st["agent5-19"] += 1
        else:
            st["agent1-4"] += 1
        if owner_size.get(owner_of.get(pid), 0) >= 20:
            st["owner20+"] += 1
        if name_size.get(name_of.get(pid), 0) >= 20:
            st["name20+"] += 1
        u = units_of.get(pid)
        if u:
            st["units"] += u
    print(f"\nMultifamily inspections {start} .. {asof}: {n12}")
    for b, st in stat.items():
        big = st["agent20-49"] + st["agent50+"]
        print(f"  {b}: {st['n']} | matched to Section 8 workbook {share(st['in_sec8'], st['n'])} | "
              f"agent >=20 properties {share(big, st['in_sec8'])} (50+: {st['agent50+']}, 20-49: {st['agent20-49']}, "
              f"5-19: {st['agent5-19']}, 1-4: {st['agent1-4']}, no agent: {st['no_agent']}) | "
              f"method 2, agent name >=20: {share(st['name20+'], st['in_sec8'])} | owner >=20: {st['owner20+']} | "
              f"units in matched: {st['units']}")

    if pis_ph:
        pha_size = collections.Counter()
        recs = []
        for r in rows(pis_ph):
            pid = norm_id(r.get("PROPERTY_ID") or r.get("DEVELOPMENT_ID"))
            pha = pid[:5] if len(pid) >= 5 else pid
            pha_size[pha] += 1
            recs.append((pha, to_date(r.get("INSPECTION_DATE")), to_int(r.get("INSPECTION_SCORE"))))
        ph = {b: collections.Counter() for b in bands}
        for pha, d, sc in recs:
            if d is None or sc is None or not (start < d <= asof):
                continue
            b = next(k for k, (lo, hi) in bands.items() if lo <= sc <= hi)
            ph[b]["n"] += 1
            ph[b]["pha20+" if pha_size[pha] >= 20 else "pha<20"] += 1
        print(f"\nPublic housing (PHA = first 5 chars of PROPERTY_ID; projects per PHA in snapshot): {len(pha_size)} PHAs")
        for b, st in ph.items():
            print(f"  {b}: {st['n']} | PHA with >=20 projects {share(st['pha20+'], st['n'])}")


if __name__ == "__main__":
    main(sys.argv[1:])
