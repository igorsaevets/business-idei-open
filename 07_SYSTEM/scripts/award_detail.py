#!/usr/bin/env python3
"""award_detail.py — разбор одной ниши радара наград для G2 (промпт 20).

Читает те же zip-выгрузки USAspending, что и award_radar.py (только PrimeAwardSummaries), и даёт:
  dump      CUR_ZIP PREV_ZIP CODE OUT_CSV   — все награды ниши за оба окна в CSV (с именами победителей:
                                               файл только вне git, например в D:\\AI_Scratch\\...)
  managers  CUR_ZIP PREV_ZIP CODE           — доля наград у «посредников»: победитель за 24 месяца брал работы
                                               хотя бы в MIN_STATES штатах, кроме своего (только агрегаты, без имён)
  timeline  CUR_ZIP CODE                    — медианы дней: объявление → награда, награда → конец исполнения
  --selfcheck                               — проверки правил на синтетике

Запуск — с -I (данные недоверенные): python -I 07_SYSTEM/scripts/award_detail.py managers <cur.zip> <prev.zip> J020
"""
import csv
import io
import statistics
import sys
import zipfile
from collections import defaultdict
from datetime import date

sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)

MIN_STATES = 2  # правило «посредника» записано до подсчёта: 02_IDEAS/IDEA-017-*/02_MARKET_RESEARCH.md, раздел П

FIELDS = [
    "contract_award_unique_key", "award_id_piid", "total_obligated_amount", "number_of_offers_received",
    "awarding_agency_name", "awarding_office_code", "awarding_office_name", "recipient_uei", "recipient_name",
    "recipient_parent_name", "recipient_city_name", "recipient_state_code", "primary_place_of_performance_city_name",
    "primary_place_of_performance_state_code", "type_of_set_aside_code", "extent_competed_code",
    "solicitation_identifier", "solicitation_date", "award_base_action_date", "period_of_performance_start_date",
    "period_of_performance_current_end_date", "product_or_service_code", "naics_code",
    "contracting_officers_determination_of_business_size", "prime_award_base_transaction_description",
    "usaspending_permalink",
]


def iter_rows(zpath):
    with zipfile.ZipFile(zpath) as z:
        names = [n for n in z.namelist() if n.lower().endswith(".csv") and "primeawardsummaries" in n.lower()]
        if not names:
            raise SystemExit(f"FAIL: в {zpath} нет CSV PrimeAwardSummaries")
        for n in names:
            with z.open(n) as fh:
                yield from csv.DictReader(io.TextIOWrapper(fh, encoding="utf-8", newline=""))


def niche_rows(zpath, code):
    return [r for r in iter_rows(zpath) if (r.get("product_or_service_code") or "").strip() == code]


def winner_key(r):
    return ((r.get("recipient_uei") or "").strip() or (r.get("recipient_name") or "?").strip()).upper()


def managers(cur, prev, min_states=MIN_STATES):
    """cur, prev — строки наград. Посредник: число штатов исполнения вне своих штатов >= min_states (за оба окна).
    Возвращает словарь с числителями и знаменателями."""
    home = defaultdict(set)
    work = defaultdict(set)
    for r in cur + prev:
        w = winner_key(r)
        rs = (r.get("recipient_state_code") or "").strip()
        ps = (r.get("primary_place_of_performance_state_code") or "").strip()
        if rs:
            home[w].add(rs)
        if ps:
            work[w].add(ps)
    mgr = {w for w in work if len(work[w] - home[w]) >= min_states}
    n = len(cur)
    k = sum(1 for r in cur if winner_key(r) in mgr)
    usd = sum(float(r.get("total_obligated_amount") or 0) for r in cur)
    k_usd = sum(float(r.get("total_obligated_amount") or 0) for r in cur if winner_key(r) in mgr)
    away = sum(1 for r in cur
               if (r.get("primary_place_of_performance_state_code") or "").strip()
               and (r.get("primary_place_of_performance_state_code") or "").strip()
               not in home[winner_key(r)])
    cur_winners = {winner_key(r) for r in cur}
    return {"awards": n, "mgr_awards": k, "usd": usd, "mgr_usd": k_usd, "winners": len(cur_winners),
            "mgr_winners": len(cur_winners & mgr), "away_awards": away}


def _d(s):
    s = (s or "").strip()[:10]
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


def timeline(rows):
    sol, perf = [], []
    for r in rows:
        a, s, e = _d(r.get("award_base_action_date")), _d(r.get("solicitation_date")), _d(r.get("period_of_performance_current_end_date"))
        if a and s and s <= a:
            sol.append((a - s).days)
        if a and e and e >= a:
            perf.append((e - a).days)
    med = lambda xs: statistics.median(xs) if xs else None
    q = lambda xs: statistics.quantiles(xs, n=4) if len(xs) >= 4 else None
    return {"n": len(rows), "sol_n": len(sol), "sol_med": med(sol), "sol_q": q(sol),
            "perf_n": len(perf), "perf_med": med(perf), "perf_q": q(perf)}


def dump(cur_zip, prev_zip, code, out_csv):
    n = 0
    with open(out_csv, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["window"] + FIELDS)
        for label, zp in (("cur", cur_zip), ("prev", prev_zip)):
            for r in niche_rows(zp, code):
                w.writerow([label] + [(r.get(f) or "").strip() for f in FIELDS])
                n += 1
    print(f"OK: {n} наград {code} → {out_csv} (в файле имена победителей — держать вне git)")
    return 0


def selfcheck():
    ok = True

    def check(name, cond):
        nonlocal ok
        print(("  ok   " if cond else "  FAIL ") + name)
        ok = ok and cond

    def row(uei, rs, ps, amt=100.0, sol="", awd="2026-01-10", end="2026-03-01"):
        return {"recipient_uei": uei, "recipient_state_code": rs, "primary_place_of_performance_state_code": ps,
                "total_obligated_amount": str(amt), "solicitation_date": sol, "award_base_action_date": awd,
                "period_of_performance_current_end_date": end}

    # A — местный (работает только у себя), B — посредник (два чужих штата за 24 мес), C — один чужой штат
    cur = [row("A", "VA", "VA"), row("B", "VA", "AK", 300), row("C", "TX", "LA")]
    prev = [row("B", "VA", "WA")]
    m = managers(cur, prev)
    check("посредник: два чужих штата за оба окна → 1 из 3 наград", m["mgr_awards"] == 1 and m["awards"] == 3)
    check("посредник: доля долларов 300 из 500", m["mgr_usd"] == 300 and m["usd"] == 500)
    check("один чужой штат — ещё не посредник (C)", m["mgr_winners"] == 1)
    check("работ вне своего штата в текущем окне — 2 (B и C)", m["away_awards"] == 2)
    m1 = managers(cur, [])
    check("без прошлого окна B — не посредник (только AK)", m1["mgr_awards"] == 0)
    # свой штат из любой награды победителя не считается чужим
    m2 = managers([row("D", "FL", "FL"), row("D", "GA", "FL"), row("D", "GA", "GA")], [])
    check("несколько своих штатов не делают посредника", m2["mgr_awards"] == 0)
    t = timeline([row("A", "VA", "VA", sol="2026-01-01", awd="2026-01-11", end="2026-03-02"),
                  row("B", "VA", "VA", sol="", awd="2026-01-10", end="2026-01-20"),
                  row("C", "VA", "VA", sol="2026-02-01", awd="2026-01-10", end="2026-01-05")])
    check("объявление → награда: только где дата объявления есть и не позже награды", t["sol_n"] == 1 and t["sol_med"] == 10)
    check("исполнение: конец раньше награды не берём", t["perf_n"] == 2 and t["perf_med"] == (50 + 10) / 2)
    print("SELFCHECK: OK" if ok else "SELFCHECK: FAIL")
    return 0 if ok else 1


def main():
    a = sys.argv[1:]
    if a == ["--selfcheck"]:
        return selfcheck()
    if len(a) == 5 and a[0] == "dump":
        return dump(a[1], a[2], a[3], a[4])
    if len(a) == 4 and a[0] == "managers":
        cur, prev = niche_rows(a[1], a[3]), niche_rows(a[2], a[3])
        m = managers(cur, prev)
        print(f"{a[3]}: наград {m['awards']}, победителей {m['winners']}; посредников (≥{MIN_STATES} чужих штатов за 24 мес) "
              f"{m['mgr_winners']}, у них наград {m['mgr_awards']} ({m['mgr_awards'] / max(m['awards'], 1):.1%}), "
              f"долларов {m['mgr_usd']:,.0f} из {m['usd']:,.0f} ({m['mgr_usd'] / max(m['usd'], 1):.1%}); "
              f"наград вне своего штата {m['away_awards']}")
        return 0
    if len(a) == 3 and a[0] == "timeline":
        t = timeline(niche_rows(a[1], a[2]))
        print(f"{a[2]}: наград {t['n']}; объявление → награда: заполнено {t['sol_n']}, медиана {t['sol_med']} дн., "
              f"квартили {t['sol_q']}; награда → конец исполнения: {t['perf_n']}, медиана {t['perf_med']} дн., квартили {t['perf_q']}")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
