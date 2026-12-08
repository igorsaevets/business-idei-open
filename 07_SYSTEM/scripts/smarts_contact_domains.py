"""Who is the SMARTS facility contact: the facility itself or a third-party consultant? (IDEA-011 re-check, 2026-11-22)

Run on the data.ca.gov SMARTS export "Industrial Discharge - Facility Information" (untrusted data):
    python -I smarts_contact_domains.py <industrial_application_specific_data.csv> [--counties="Los Angeles,Orange"] [--top=40]

Prints AGGREGATES only: counts of facilities, e-mail domains and contact titles. No person names, no e-mail
local parts, no phones. The top list shows firm DOMAINS (organisations, not people) for the operator's own
classification; it stays out of git (E-949).

Third-party heuristic: a corporate (non-webmail) domain that is the facility contact for >= 3 DIFFERENT
operators, and whose letters do not occur in any of those operator names, is counted as a consultant-like
domain. Webmail contacts are not classified (small consultants hide there: the count is a lower bound).
"""
import collections
import csv
import re
import sys

WEBMAIL = {
    "gmail.com", "yahoo.com", "hotmail.com", "aol.com", "outlook.com", "icloud.com", "att.net", "sbcglobal.net",
    "comcast.net", "msn.com", "live.com", "verizon.net", "cox.net", "me.com", "ymail.com", "earthlink.net",
    "charter.net", "pacbell.net", "mail.com", "protonmail.com", "roadrunner.com", "frontier.com", "juno.com",
}
TITLE_CLASSES = [
    ("consultant", re.compile(r"consult|qisp|contractor|agent|third.?party", re.I)),
    ("ehs/environmental", re.compile(r"environment|\behs\b|\bese\b|safety|compliance|regulatory|sustainab", re.I)),
    ("owner/executive", re.compile(r"owner|president|\bceo\b|\bcfo\b|\bcoo\b|principal|partner|founder|vice|\bvp\b|director|general manager|\bgm\b", re.I)),
    ("plant/operations", re.compile(r"plant|operation|facility|maintenance|superintend|supervisor|foreman|yard|warehouse|production|site", re.I)),
    ("office/admin", re.compile(r"office|admin|account|secretar|assistant|clerk|controller|bookkeep|\bhr\b|human", re.I)),
    ("engineer/manager", re.compile(r"engineer|manager|coordinator|specialist|analyst|technician", re.I)),
]


def letters(s):
    return re.sub(r"[^a-z]", "", (s or "").lower())


def title_class(t):
    for name, rx in TITLE_CLASSES:
        if rx.search(t or ""):
            return name
    return "empty/other"


def main():
    path = sys.argv[1]
    counties = {"los angeles", "orange"}
    top = 40
    for a in sys.argv[2:]:
        if a.startswith("--counties="):
            counties = {c.strip().lower() for c in a.split("=", 1)[1].split(",") if c.strip()}
        elif a.startswith("--top="):
            top = int(a.split("=", 1)[1])

    status = collections.Counter()
    rows = []
    with open(path, encoding="utf-8-sig", newline="") as f:
        rd = csv.DictReader(f)
        cols = rd.fieldnames or []
        for r in rd:
            if "industrial" not in (r.get("PERMIT_TYPE") or "").lower():
                continue
            county = (r.get("FACILITY_COUNTY") or r.get("COUNTY") or "").strip().lower()
            if county not in counties:
                continue
            status[(r.get("STATUS") or "").strip()] += 1
            if (r.get("STATUS") or "").strip().lower() != "active":
                continue
            rows.append(r)

    print("columns:", len(cols))
    print("rows in counties by STATUS:", status.most_common(6))
    print("active facilities:", len(rows))

    dom_fac = collections.Counter()
    dom_ops = collections.defaultdict(set)
    no_email = webmail = 0
    titles = collections.Counter()
    for r in rows:
        titles[title_class(r.get("FACILITY_TITLE"))] += 1
        e = (r.get("FACILITY_EMAIL") or "").strip().lower()
        if "@" not in e:
            no_email += 1
            continue
        d = e.rsplit("@", 1)[1].strip(" .;,>")
        if d in WEBMAIL:
            webmail += 1
            continue
        dom_fac[d] += 1
        dom_ops[d].add(letters(r.get("OPERATOR_NAME")))

    def own_domain(d):
        stem = letters(d.split(".")[0])
        return len(stem) >= 3 and any(stem in op for op in dom_ops[d])

    third = {d for d in dom_fac if len(dom_ops[d]) >= 3 and not own_domain(d)}
    served = sum(dom_fac[d] for d in third)
    corp = sum(dom_fac.values())
    print(f"contact e-mail: none {no_email}, webmail {webmail}, corporate {corp} on {len(dom_fac)} domains")
    print(f"consultant-like domains (>=3 operators, not the operator's own name): {len(third)}; "
          f"facilities they are the contact for: {served} ({served / max(len(rows), 1) * 100:.0f}% of active)")
    for k in (2, 5, 10):
        multi = sum(1 for d in dom_fac if len(dom_ops[d]) >= k and not own_domain(d))
        print(f"  domains with >= {k} different operators (not own name): {multi}")
    ranked = sorted(third, key=lambda d: (-dom_fac[d], d))
    for n in (5, 10, 20):
        s = sum(dom_fac[d] for d in ranked[:n])
        print(f"  top {n} consultant-like domains hold {s} facilities ({s / max(served, 1) * 100:.0f}% of consultant-served)")
    print("contact title classes:", titles.most_common())
    print(f"top {top} consultant-like domains (domain | facilities | operators):")
    for d in ranked[:top]:
        print(f"  {d} | {dom_fac[d]} | {len(dom_ops[d])}")


if __name__ == "__main__":
    main()
