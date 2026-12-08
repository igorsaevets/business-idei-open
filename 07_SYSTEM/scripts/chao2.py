"""Chao2 — оценка общего числа конкурентов по нескольким независимым поискам (ADR-029, INSIGHTS №14).

Вход: CSV с колонками vendor и C1..Cm (1 — канал поиска нашёл фирму, 0 — нет).
Выход: S_obs, частоты Q1..Qm, оценка Chao2 (с поправкой на смещение) и 95 % интервал
(логнормальный, Chao 1987). Решение G1/G2 держится на нижней границе интервала.

Формулы (Chao 1987; Chao 2005, Encyclopedia of Statistical Sciences; EstimateS User's Guide):
  S = S_obs + ((m-1)/m) * Q1(Q1-1) / (2(Q2+1))
  var = A*Q1(Q1-1)/(2(Q2+1)) + A^2*Q1(2Q1-1)^2/(4(Q2+1)^2) + A^2*Q1^2*Q2(Q1-1)^2/(4(Q2+1)^4), A=(m-1)/m
  T = S - S_obs;  K = exp(1.96*sqrt(ln(1 + var/T^2)));  CI = [S_obs + T/K, S_obs + T*K]

Запуск (данные чужих сайтов — недоверенные, поэтому -I):
  python -I chao2.py <incidence.csv> [<incidence2.csv> ...]
  python -I chao2.py --counts S_obs m Q1 Q2
  python -I chao2.py --selfcheck
"""
import csv
import math
import sys


def chao2(s_obs, m, q1, q2):
    """Возвращает (оценка, нижняя граница, верхняя граница, sd)."""
    if m < 2:
        raise ValueError("нужно не меньше двух независимых поисков (m >= 2)")
    a = (m - 1) / m
    t = a * q1 * (q1 - 1) / (2 * (q2 + 1))
    s = s_obs + t
    if q1 <= 1 or t <= 0:
        return s, float(s_obs), s, 0.0
    var = (a * q1 * (q1 - 1) / (2 * (q2 + 1))
           + a * a * q1 * (2 * q1 - 1) ** 2 / (4 * (q2 + 1) ** 2)
           + a * a * q1 * q1 * q2 * (q1 - 1) ** 2 / (4 * (q2 + 1) ** 4))
    k = math.exp(1.959964 * math.sqrt(math.log(1 + var / (t * t))))
    return s, s_obs + t / k, s_obs + t * k, math.sqrt(var)


def read_incidence(path):
    """Читает CSV; дубликаты фирм (по имени без регистра) склеивает через ИЛИ."""
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        raise ValueError(f"{path}: пустой файл")
    cols = sorted((c for c in rows[0] if c and c.strip().upper().startswith("C") and c.strip()[1:].isdigit()),
                  key=lambda c: int(c.strip()[1:]))
    if len(cols) < 2:
        raise ValueError(f"{path}: нет колонок C1..Cm")
    vendors = {}
    for r in rows:
        name = (r.get("vendor") or "").strip()
        if not name:
            continue
        hits = [1 if str(r.get(c, "")).strip() in ("1", "1.0", "yes", "y", "x") else 0 for c in cols]
        key = " ".join(name.lower().split())
        old = vendors.get(key, [0] * len(cols))
        vendors[key] = [max(a, b) for a, b in zip(old, hits)]
    return cols, vendors


def summarize(path):
    cols, vendors = read_incidence(path)
    m = len(cols)
    found = {k: sum(v) for k, v in vendors.items() if sum(v) > 0}
    freq = [sum(1 for n in found.values() if n == j) for j in range(1, m + 1)]
    s_obs = len(found)
    zero = len(vendors) - s_obs
    q1, q2 = freq[0], freq[1] if m > 1 else 0
    s, lo, hi, sd = chao2(s_obs, m, q1, q2)
    per_channel = [sum(v[i] for v in vendors.values()) for i in range(m)]
    print(f"{path}")
    print(f"  каналов m={m}; фирм найдено S_obs={s_obs}" + (f" (строк без находок: {zero})" if zero else ""))
    print(f"  по каналам: " + ", ".join(f"{c}={n}" for c, n in zip(cols, per_channel)))
    print(f"  частоты: " + ", ".join(f"Q{j}={n}" for j, n in enumerate(freq, 1)))
    print(f"  Chao2 = {s:.1f}; 95 % интервал {lo:.1f}–{hi:.1f}; sd {sd:.1f}")
    if q2 == 0 and q1 > 1:
        print("  ВНИМАНИЕ: Q2=0 — оценка неустойчива, интервал очень широкий")
    return s, lo, hi


def selfcheck():
    ok = True
    # IDEA-014 (промпт 18): 19 фирм, 4 поиска, Q1=13, Q2=1 -> 48.25; интервал 26.5–132.9
    s, lo, hi, _ = chao2(19, 4, 13, 1)
    for label, got, want in (("оценка", s, 48.25), ("нижняя", lo, 26.5), ("верхняя", hi, 132.9)):
        if abs(got - want) > 0.15:
            print(f"FAIL {label}: {got:.2f}, ожидалось {want}")
            ok = False
    # без одиночек оценка = S_obs, интервал вырожден
    s, lo, hi, _ = chao2(10, 4, 0, 3)
    if not (s == 10 and lo == 10 and hi == 10):
        print(f"FAIL без одиночек: {s}, {lo}, {hi}")
        ok = False
    # больше одиночек при тех же S_obs -> оценка выше
    if not chao2(20, 4, 15, 2)[0] > chao2(20, 4, 5, 2)[0]:
        print("FAIL монотонность по Q1")
        ok = False
    print("SELFCHECK: OK" if ok else "SELFCHECK: FAIL")
    return 0 if ok else 1


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 2
    if argv[0] == "--selfcheck":
        return selfcheck()
    if argv[0] == "--counts":
        s_obs, m, q1, q2 = (int(x) for x in argv[1:5])
        s, lo, hi, sd = chao2(s_obs, m, q1, q2)
        print(f"Chao2 = {s:.1f}; 95 % интервал {lo:.1f}–{hi:.1f}; sd {sd:.1f}")
        return 0
    for p in argv:
        summarize(p)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
