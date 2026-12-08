# -*- coding: utf-8 -*-
"""Сила конкурентов по протоколу `03_RESEARCH/METHODOLOGY/COMPETITOR_STRENGTH_2026-11-24.md` §1 (промпт 22б).

Вход: CSV выборки с колонками протокола (по строке на фирму). Печатает по каждой идее:
  - сколько 1 / 0 / ? у каждого признака; гистограммы осей A и B;
  - классы фирм (§1.3) и голову;
  - тип рынка по правилам §1.4 (первое сработавшее);
  - чувствительность (§1.6): «слабый» A ≤ 0/1/2 × доля 40/50/60 % × голова ≥ 2/3/4 из 5.
С --wayback сверяет B1 с годом первого снимка домена в Wayback (кэш JSON) — он же даёт год для правила 5.

  python 07_SYSTEM/scripts/competitor_strength.py <csv> [<csv> ...] [--leader=IDEA-015:0.007] [--free-program=IDEA-NNN]
                 [--wayback --cache=<json>] [--firms] [--screen]
  python 07_SYSTEM/scripts/competitor_strength.py --selfcheck

--leader  доля покупателей ниши у крупнейшего исполнителя, измеренная по реестру (правило 2); без неё — «не измерено».
--screen  ищет в колонках свидетельств адреса e-mail и телефоны (их в данных быть не должно, E-949).
"""
import csv
import itertools
import json
import random
import re
import sys
import time
import urllib.request

HEADER = ("idea,firm,origin,head_rank,domain,domain_source_url,service_trace,A1,A2,A3,A4,A5,B1,B2,B3,B4,F,"
          "A1_ev,A2_ev,A3_ev,A4_ev,A5_ev,B1_ev,B2_ev,B3_ev,B4_ev,F_ev,pages_checked,notes").split(",")
A = ("A1", "A2", "A3", "A4", "A5")
B = ("B1", "B2", "B3", "B4")
SIG = A + B + ("F",)
STRONG = ("сильный продавец", "сильный по связям")
OUT = ("нет следов услуги", "не измерен")
PRE = (1, 0.5, 3)  # записано в протоколе: «слабый» A ≤ 1, доля ≥ 50 %, голова ≥ 3 из 5
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
PHONE = re.compile(r"\(?\b\d{3}\)?[ .-]\d{3}[ .-]\d{4}\b")


def load(paths):
    rows, problems = [], []
    for p in paths:
        with open(p, encoding="utf-8-sig", newline="") as fh:
            rd = csv.DictReader(fh)
            if list(rd.fieldnames or []) != HEADER:
                problems.append(f"{p}: заголовок не совпадает с протоколом")
                continue
            for i, r in enumerate(rd, 2):
                for k in SIG + ("service_trace",):
                    if not (r[k] or "").strip():
                        r[k] = "?"  # пусто = не проверено (сайт не найден), по протоколу это «?»
                bad = [k for k in SIG + ("service_trace",) if r[k].strip() not in ("1", "0", "?")]
                if bad:
                    problems.append(f"{p}:{i}: {r['firm']}: значения не 1/0/? в {bad}")
                rows.append({k: (v or "").strip() for k, v in r.items()})
    return rows, problems


def score(r, keys):
    return sum(r[k] == "1" for k in keys), sum(r[k] == "?" for k in keys)


def firm_class(r, weak_cut=1):
    if r["service_trace"] == "0":
        return "нет следов услуги"
    a, a_unk = score(r, A)
    if a_unk >= 2:
        return "не измерен"
    b = score(r, B)[0]
    if a >= 3:
        return "сильный продавец"
    if b >= 2:
        return "сильный по связям"
    return "слабый" if a <= weak_cut else "средний"


def head(rows):
    return sorted((r for r in rows if r["head_rank"].isdigit() and 1 <= int(r["head_rank"]) <= 5),
                  key=lambda r: int(r["head_rank"]))


def market_type(rows, leader=None, free_program=False, first_year=None, weak_cut=1, share_min=0.5, head_min=3):
    """Правила §1.4 по порядку; возвращает (тип, пояснение)."""
    measured = [r for r in rows if firm_class(r) not in OUT]
    n = len(measured)
    if not n:
        return "не измерено", "нет измеренных фирм"
    free = sum(r["F"] == "1" for r in measured)
    if free_program or free / n >= 0.2:
        return "бесплатная замена", f"F=1 у {free} из {n}" + (", государственная программа" if free_program else "")
    if leader is not None and leader >= 0.25:
        return "сильный лидер", f"доля лидера {leader:.1%}"
    hd = [r for r in head(rows) if firm_class(r) not in OUT]
    strong_head = sum(firm_class(r, weak_cut) in STRONG for r in hd)
    if strong_head >= head_min:
        return "сильная голова", f"сильных в голове {strong_head} из {len(hd)}"
    weak = sum(firm_class(r, weak_cut) == "слабый" for r in measured)
    if n >= 10 and weak / n >= share_min:
        return "много слабых продавцов", f"слабых {weak} из {n}, сильных в голове {strong_head}"
    if first_year:
        young = sum((first_year.get(r["domain"].lower()) or 0) >= 2023 and r["A5"] != "1" for r in measured)
        if young / n >= 0.5:
            return "молодые стартапы", f"молодых без доказательств {young} из {n}"
    return "смешанный", f"слабых {weak} из {n}, сильных в голове {strong_head} из {len(hd)}"


def sensitivity(rows, **kw):
    grid = {}
    for wc, sh, hm in itertools.product((0, 1, 2), (0.4, 0.5, 0.6), (2, 3, 4)):
        grid[(wc, sh, hm)] = market_type(rows, weak_cut=wc, share_min=sh, head_min=hm, **kw)[0]
    base = grid[PRE]
    steps = [(0, 0.5, 3), (2, 0.5, 3), (1, 0.4, 3), (1, 0.6, 3), (1, 0.5, 2), (1, 0.5, 4)]
    flips = [s for s in steps if grid[s] != base]
    return grid, base, flips


def wayback_first(domains, cache_path):
    try:
        with open(cache_path, encoding="utf-8") as fh:
            cache = json.load(fh)
    except (OSError, ValueError):
        cache = {}
    todo = [d for d in sorted(set(domains)) if d and d not in cache]
    random.shuffle(todo)
    for d in todo:
        url = f"http://web.archive.org/cdx/search/cdx?url={d}&limit=1&output=json&fl=timestamp"
        try:
            with urllib.request.urlopen(url, timeout=40) as resp:
                data = json.loads(resp.read().decode("utf-8") or "[]")
            cache[d] = int(data[1][0][:4]) if len(data) > 1 else None
        except Exception as e:  # сеть или ответ — год остаётся неизвестным
            cache[d] = f"ошибка: {type(e).__name__}"
        with open(cache_path, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(cache, fh, ensure_ascii=False, indent=1)
        time.sleep(random.uniform(1.0, 6.0))
    return {d: (y if isinstance(y, int) else None) for d, y in cache.items()}


def apply_fixes(rows, fixes):
    """Правки аудита (§1.6): CSV idea,firm,field,value,source. Возвращает число применённых правок."""
    n = 0
    for f in fixes:
        for r in rows:
            if r["idea"] == f["idea"] and r["firm"] == f["firm"] and f["field"] in r:
                r[f["field"]] = f["value"]
                if f["field"] in SIG and f.get("source"):
                    r[f["field"] + "_ev"] = f["source"]
                n += 1
    return n


def apply_wayback(rows, first_year):
    """B1 по протоколу — «хотя бы одно из двух»: год основания ≤ 2016 ИЛИ первый снимок Wayback ≤ 2016."""
    n = 0
    for r in rows:
        y = first_year.get(r["domain"].lower()) if first_year else None
        if y is not None and y <= 2016 and r["B1"] != "1":
            r["B1"], r["B1_ev"] = "1", f"Wayback: первый снимок домена {y}"
            n += 1
    return n


def report(rows, leaders, free_programs, first_year, show_firms):
    for idea in sorted({r["idea"] for r in rows}):
        rs = [r for r in rows if r["idea"] == idea]
        print(f"\n=== {idea}: фирм в выборке {len(rs)} "
              f"(рамка {sum(r['origin'] == 'frame' for r in rs)}, голова {sum(r['origin'] == 'head' for r in rs)}, "
              f"новый канал {sum(r['origin'] == 'new' for r in rs)})")
        print("признаки 1/0/?: " + "; ".join(
            f"{k} {sum(r[k] == '1' for r in rs)}/{sum(r[k] == '0' for r in rs)}/{sum(r[k] == '?' for r in rs)}" for k in SIG))
        meas = [r for r in rs if firm_class(r) not in OUT]
        print("ось A (0..5) у измеренных:", [sum(score(r, A)[0] == i for r in meas) for i in range(6)],
              "| ось B (0..4):", [sum(score(r, B)[0] == i for r in meas) for i in range(5)])
        cls = {}
        for r in rs:
            cls.setdefault(firm_class(r), []).append(r["firm"])
        print("классы:", "; ".join(f"{k} {len(v)}" for k, v in sorted(cls.items())))
        print("голова:", "; ".join(f"{r['head_rank']}. {r['firm']} — {firm_class(r)}" for r in head(rs)) or "нет")
        kw = dict(leader=leaders.get(idea), free_program=idea in free_programs, first_year=first_year)
        t, why = market_type(rs, **kw)
        print(f"ТИП РЫНКА (протокол): {t} — {why}; лидер: "
              + (f"{leaders[idea]:.1%}" if idea in leaders else "не измерено"))
        grid, base, flips = sensitivity(rs, **kw)
        counts = {}
        for v in grid.values():
            counts[v] = counts.get(v, 0) + 1
        print("чувствительность (27 сочетаний):", "; ".join(f"{k} {v}" for k, v in sorted(counts.items())),
              "| на шаг от записанного:", "тип тот же" if not flips else
              "меняется при " + ", ".join(f"A≤{s[0]}/{int(s[1]*100)}%/голова≥{s[2]}" + f" → {grid[s]}" for s in flips))
        if first_year:
            agree = dis = unk = 0
            for r in rs:
                y = first_year.get(r["domain"].lower())
                if y is None or r["B1"] == "?":
                    unk += 1
                    continue
                way = "1" if y <= 2016 else "0"
                if way == r["B1"]:
                    agree += 1
                elif r["B1"] == "0" and way == "1" or r["B1"] == "1" and way == "0":
                    dis += 1
                    print(f"  B1 расходится: {r['firm']} — кодировка {r['B1']}, Wayback {y}")
            print(f"B1 и Wayback: совпало {agree}, расходится {dis}, не с чем сравнить {unk}")
        if show_firms:
            for r in sorted(rs, key=lambda r: r["firm"].lower()):
                a, au = score(r, A)
                print(f"  {r['firm']} | {r['origin']} | A={a}{'?' * au} B={score(r, B)[0]} F={r['F']} | {firm_class(r)}")


def selfcheck():
    def row(firm, a="00000", b="0000", f="0", rank="", trace="1", origin="frame", idea="IDEA-T", dom=None):
        r = dict.fromkeys(HEADER, "")
        r.update(idea=idea, firm=firm, origin=origin, head_rank=rank, service_trace=trace, F=f,
                 domain=dom or firm.lower() + ".com")
        r.update({k: v for k, v in zip(A, a)})
        r.update({k: v for k, v in zip(B, b)})
        return r

    fails = []

    def check(name, got, want):
        if got != want:
            fails.append(f"{name}: получено {got!r}, ожидалось {want!r}")

    check("класс: A=3 — сильный продавец", firm_class(row("x", "11100")), "сильный продавец")
    check("класс: A=2, B=2 — по связям", firm_class(row("x", "11000", "1100")), "сильный по связям")
    check("класс: A=1, B=1 — слабый", firm_class(row("x", "10000", "1000")), "слабый")
    check("класс: A=2, B=1 — средний", firm_class(row("x", "11000", "1000")), "средний")
    check("класс: два ? по A — не измерен", firm_class(row("x", "1??00")), "не измерен")
    check("класс: нет следов услуги", firm_class(row("x", trace="0")), "нет следов услуги")
    check("класс: weak_cut=0, A=1 — средний", firm_class(row("x", "10000"), weak_cut=0), "средний")
    weak10 = [row(f"w{i}") for i in range(10)]
    check("10 слабых — много слабых", market_type(weak10)[0], "много слабых продавцов")
    check("9 слабых — мало фирм, смешанный", market_type(weak10[:9])[0], "смешанный")
    half = [row(f"w{i}") for i in range(5)] + [row(f"m{i}", "11000") for i in range(5)]
    check("ровно 50 % слабых — много слабых", market_type(half)[0], "много слабых продавцов")
    less = [row(f"w{i}") for i in range(4)] + [row(f"m{i}", "11000") for i in range(6)]
    check("40 % слабых — смешанный", market_type(less)[0], "смешанный")
    check("40 % слабых при пороге 40 % — много слабых", market_type(less, share_min=0.4)[0], "много слабых продавцов")
    strong3 = [row(f"s{i}", "11100", rank=str(i + 1)) for i in range(3)] + [row(f"w{i}") for i in range(9)]
    check("3 сильных в голове — сильная голова", market_type(strong3)[0], "сильная голова")
    strong2 = [row(f"s{i}", "11100", rank=str(i + 1)) for i in range(2)] + [row(f"w{i}") for i in range(10)]
    check("2 сильных в голове и 10 слабых — много слабых", market_type(strong2)[0], "много слабых продавцов")
    free = [row(f"f{i}", f="1") for i in range(2)] + [row(f"w{i}") for i in range(8)]
    check("F у 20 % — бесплатная замена", market_type(free)[0], "бесплатная замена")
    check("лидер 25 % — сильный лидер", market_type(weak10, leader=0.25)[0], "сильный лидер")
    check("лидер 24.9 % — правило не срабатывает", market_type(weak10, leader=0.249)[0], "много слабых продавцов")
    young = [row(f"y{i}", "11000") for i in range(10)]
    years = {f"y{i}.com": 2024 for i in range(10)}
    check("молодые без доказательств — стартапы", market_type(young, first_year=years)[0], "молодые стартапы")
    check("без годов правило 5 молчит", market_type(young)[0], "смешанный")
    proven = [row(f"y{i}", "11001") for i in range(10)]
    check("молодые с доказательствами — не стартапы", market_type(proven, first_year=years)[0], "смешанный")
    gone = weak10 + [row(f"n{i}", trace="0") for i in range(30)]
    check("нет следов услуги не входит в долю", market_type(gone)[0], "много слабых продавцов")
    grid, base, flips = sensitivity(half)
    check("чувствительность: 50 % на границе меняется при 60 %", ((1, 0.6, 3) in flips, base),
          (True, "много слабых продавцов"))
    bad = dict(row("x"), A2="yes")
    check("заголовок: значения проверяются", [k for k in SIG if bad[k] not in ("1", "0", "?")], ["A2"])
    check("экран: e-mail найден", bool(EMAIL.search("write to info@example.com")), True)
    check("экран: телефон найден", bool(PHONE.search("call (213) 555-0199 today")), True)
    check("экран: год и цена не телефон", bool(PHONE.search("since 1998, $4,000 per report")), False)
    wb = [row("old", "10000", "0000"), row("new", "10000", "0000")]
    check("Wayback ≤ 2016 ставит B1 = 1", (apply_wayback(wb, {"old.com": 2016, "new.com": 2017}), wb[0]["B1"],
                                            wb[1]["B1"]), (1, "1", "0"))
    fx = [row("a", "10000")]
    check("правка аудита применяется", (apply_fixes(fx, [dict(idea="IDEA-T", firm="a", field="A3", value="1",
                                                               source="u | q")]), fx[0]["A3"], fx[0]["A3_ev"]),
          (1, "1", "u | q"))
    for f in fails:
        print("FAIL", f)
    print("SELFCHECK:", "OK" if not fails else f"FAIL ({len(fails)})")
    return 0 if not fails else 1


def main(argv):
    if "--selfcheck" in argv:
        return selfcheck()
    paths = [a for a in argv if not a.startswith("--")]
    opts = dict(a[2:].split("=", 1) if "=" in a else (a[2:], "") for a in argv if a.startswith("--"))
    rows, problems = load(paths)
    for p in problems:
        print("ПРОБЛЕМА:", p)
    leaders = {}
    for item in filter(None, opts.get("leader", "").split(",")):
        idea, share = item.split(":")
        leaders[idea] = float(share)
    free_programs = set(filter(None, opts.get("free-program", "").split(",")))
    if opts.get("fix"):
        with open(opts["fix"], encoding="utf-8-sig", newline="") as fh:
            print("правок аудита применено:", apply_fixes(rows, list(csv.DictReader(fh))))
    first_year = None
    if "wayback" in opts:
        first_year = wayback_first([r["domain"].lower() for r in rows], opts.get("cache", "wayback_cache.json"))
        print("B1 поднято по Wayback (≤ 2016):", apply_wayback(rows, first_year))
    if opts.get("write"):
        with open(opts["write"], "w", encoding="utf-8", newline="") as fh:
            wr = csv.DictWriter(fh, fieldnames=HEADER, lineterminator="\n")
            wr.writeheader()
            wr.writerows(rows)
        print("записано строк:", len(rows), "→", opts["write"])
    if "screen" in opts:
        hits = [(r["idea"], r["firm"], k) for r in rows for k in HEADER if k.endswith("_ev") or k == "notes"
                if EMAIL.search(r[k]) or PHONE.search(r[k])]
        print("экран e-mail и телефонов:", "чисто" if not hits else hits)
    report(rows, leaders, free_programs, first_year, "firms" in opts)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
