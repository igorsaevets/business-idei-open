#!/usr/bin/env python3
"""calibrate_gates.py — калибровка G1 и G2 по журналу решений (ADR-009: «после 20 решений»; промпт 22, ADR-039).

Для каждой идеи берёт баллы рубрики из карточки 00_CARD.md в том коммите git, который дописал строку решения
в журнал (G1, затем G2), счёт из самой строки журнала и исходы G2 и G3. Затем — сетка порогов G1: сколько
ложных проходов (идея потом убита) отсеял бы порог и сколько живых идей (последний исход Go или Hold) он бы
потерял. Живая идея — не доказанно хорошая: верных решений в журнале пока нет ни одного.

Usage:
  python 07_SYSTEM/scripts/calibrate_gates.py              # таблицы markdown в stdout
  python 07_SYSTEM/scripts/calibrate_gates.py --selfcheck  # проверка сетки на синтетике → SELFCHECK: OK / FAIL
"""
from __future__ import annotations

import argparse
import csv
import io
import statistics
import subprocess
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ideas_lib as L  # noqa: E402

LOG_REL = "01_BACKLOG/GATE_LOG.csv"
IDEAS_REL = "01_BACKLOG/IDEAS.csv"
KEYS = ["value", "speed", "ceiling", "channel", "fit", "edge"]


def git(root: Path, *args: str) -> str:
    p = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8")
    if p.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {p.stderr.strip()}")
    return p.stdout


def rows_at(root: Path, sha: str, rel: str) -> list[dict]:
    return list(csv.DictReader(io.StringIO(git(root, "show", f"{sha}:{rel}"))))


appended = L.appended      # одна функция с validate.py APPEND_ONLY (ADR-057)


def decisions(root: Path) -> list[tuple[str, dict]]:
    """(коммит, строка) для каждой строки журнала — в том коммите, который её дописал. Обход истории — тот же, что у
    validate.py APPEND_ONLY (ADR-057): правка, позже возвращённая, не в счёт; неисправленная — отказ."""
    vers = L.git_versions(root, LOG_REL)
    if vers is None:
        raise RuntimeError(f"git log {LOG_REL} не отработал — истории журнала нет")
    added, broken = L.append_walk([(s, L.csv_rows(b)) for s, b in vers])
    if broken:
        raise RuntimeError(f"{broken[1][:7]}: журнал переписан, а не дописан (запись №{broken[2] + 1}) — калибровка по нему "
                           "недостоверна")
    return added


def card_values(root: Path, sha: str, iid: str, gates: dict) -> dict[str, str]:
    slug = {r["id"]: r["slug"] for r in rows_at(root, sha, IDEAS_REL)}.get(iid)
    try:
        text = git(root, "show", f"{sha}:02_IDEAS/{iid}-{slug}/00_CARD.md")
    except RuntimeError:
        return {}
    return L.parse_card(text, gates).rubric


def grid(items: list[dict], key: str, thresholds: list[float]) -> list[tuple[float, int, int, int, int]]:
    """(порог, прошли бы, из них потом убиты, отсеяно убитых, потеряно живых) по счёту key на G1."""
    out = []
    for t in thresholds:
        keep = [x for x in items if x[key] >= t]
        cut = [x for x in items if x[key] < t]
        out.append((t, len(keep), sum(x["dead"] for x in keep), sum(x["dead"] for x in cut),
                    sum(not x["dead"] for x in cut)))
    return out


def num(v: str | None) -> float | None:
    return float(v) if v and v.isdigit() else None


is_event = L.is_money_event
SKILL_MIN_N = 30          # меньше решённых прогнозов — skill шум (Wilks; ADR-056): печатаем только Brier и частоту


def resolve(i: int, log: list[dict], today: str):
    """Исход прогноза строки log[i] (ADR-056: конкурирующие исходы, «если вести идею по гейтам»). «Позже» — по порядку
    журнала, а не по датам: строку не подвинуть задним числом. 1 — событие «деньги или подпись» по идее позже прогноза и
    не позже p_by; 0 — позже прогноза и не позже p_by идею закрыли (Kill) без события, или срок прошёл без события
    (пауза — часть процесса, тоже 0); "open" — срок не наступил; None — не прогноз: сама строка-событие или строка
    после первого события (исход уже известен)."""
    f, t = log[i], log[i]["p_by"]
    if is_event(f) or any(r["id"] == f["id"] and is_event(r) for r in log[:i]):
        return None
    for r in log[i + 1:]:
        if r["id"] == f["id"] and r["date"] <= t:
            if is_event(r):
                return 1
            if r["outcome"] == "Kill":
                return 0
    return "open" if today <= t else 0


def zero_bound(n: int) -> float:
    """Верхняя граница 95 % для частоты события, если в n исходах событий 0: 1 − 0,05^(1/n) (точная, «правило трёх» ≈ 3/n)."""
    return 1 - 0.05 ** (1 / n)


def brier(pairs: list[tuple[float, int]]) -> dict:
    """Brier прогнозов против базовой частоты. Нет положительных или отрицательных исходов — не откалибровано:
    при одних «нет» Brier награждает прогноз «закрыть всё» (ADR-053 п. 2)."""
    n, pos = len(pairs), sum(y for _, y in pairs)
    if pos == 0 or pos == n:
        return {"n": n, "pos": pos, "why": f"{'положительных' if pos == 0 else 'отрицательных'} исходов 0 из {n}"}
    b = sum((p - y) ** 2 for p, y in pairs) / n
    base = pos / n
    ref = sum((base - y) ** 2 for _, y in pairs) / n
    return {"n": n, "pos": pos, "brier": b, "base": base, "brier_base": ref, "skill": 1 - b / ref}


def forecast_report(log: list[dict], today: str) -> list[str]:
    res = [(float(r["p_order"]), resolve(i, log, today), r) for i, r in enumerate(log) if r.get("p_order")]
    cnt = Counter(str(y) for _, y, _ in res)
    done = [(p, y, r) for p, y, r in res if y in (0, 1)]
    out = ["## Прогнозы решений (журнал v2, ADR-055, ADR-056)", "",
           f"Прогнозов: {len(res)}; событие «деньги или подпись» к сроку: {cnt['1']}; «нет» (закрыта до срока или срок "
           f"прошёл): {cnt['0']}; срок не наступил: {cnt['open']}; решённых идей: {len({r['id'] for _, _, r in done})} "
           "(прогнозы одной идеи не независимы)."]
    if cnt["None"]:
        out.append(f"Не прогнозы (строка-событие или после события): {cnt['None']} — validate.py такие поля запрещает.")
    bs = brier([(p, y) for p, y, _ in done])
    if not done:
        out.append("Калибровка прогнозов: не откалибровано — решённых прогнозов нет.")
    elif "why" in bs:
        mean = sum(p for p, _, _ in done) / len(done)
        line = f"Калибровка прогнозов: не откалибровано — {bs['why']}; средний прогноз {mean:.3f}"
        if bs["pos"] == 0:
            ub = zero_bound(len(done))
            line += (f", а при 0 событиях из {len(done)} частота не выше {ub:.3f} (95 %)"
                     + (" — прогнозы завышены." if mean > ub else " — завышения пока не видно."))
        out.append(line + ".")
    elif bs["n"] < SKILL_MIN_N:
        out.append(f"Brier {bs['brier']:.4f}; базовая частота {bs['base']:.3f}; Brier базовой частоты {bs['brier_base']:.4f}; "
                   f"решённых {bs['n']} < {SKILL_MIN_N} — skill не считаю: при такой выборке это шум.")
    else:
        out.append(f"Brier {bs['brier']:.4f}; базовая частота {bs['base']:.3f}; Brier базовой частоты {bs['brier_base']:.4f}; "
                   f"skill {bs['skill']:+.3f} (> 0 — лучше базовой частоты), решённых {bs['n']}.")
    if res:     # разрез (ADR-057): средний прогноз решённых против их частоты событий — описание, а не оценка
        out += ["", "| разрез | прогнозов | решено | событий | средний прогноз решённых |", "|---|---|---|---|---|"]
        for name, key in (("кто решил", decider), ("гейт", lambda r: r["gate"])):
            for k in sorted({key(r) for _, _, r in res}):
                grp = [(p, y) for p, y, r in res if key(r) == k]
                dn = [(p, y) for p, y in grp if y in (0, 1)]
                mean = f"{sum(p for p, _ in dn) / len(dn):.3f}" if dn else "—"
                out.append(f"| {name}: {k} | {len(grp)} | {len(dn)} | {sum(y for _, y in dn)} | {mean} |")
    return out


def decider(r: dict) -> str:
    """Кто решил (журнал v2): владелец сам, агент по поручению владельца или агент сам (ADR-055)."""
    d = r.get("decided_by") or ""
    if d == "owner":
        return "владелец"
    if d.startswith("agent:"):
        return "поручение" if r.get("reviewer") == "owner" else "агент"
    return "—"


def build(root: Path) -> list[dict]:
    gates = L.load_gates(root)
    by: dict[str, dict] = {}
    for sha, r in decisions(root):
        x = by.setdefault(r["id"], {"id": r["id"], "rows": []})
        x["rows"].append(r)
        if r["gate"] in ("G1", "G2") and f"{r['gate']}_card" not in x:
            x[f"{r['gate']}_card"] = card_values(root, sha, r["id"], gates)
            x[f"{r['gate']}_row"] = r
    items = []
    for x in by.values():
        g1 = x.get("G1_row")
        if g1 is None:
            continue
        last = x["rows"][-1]
        items.append({
            "id": x["id"], "g1_outcome": g1["outcome"], "lo": float(g1["score_lo"]), "hi": float(g1["score_hi"]),
            "unk": int(g1["unknowns"] or 0), "g1": x.get("G1_card", {}), "g2": x.get("G2_card", {}),
            "g2_outcome": x.get("G2_row", {}).get("outcome", "—"),
            "g3": " → ".join(r["outcome"] for r in x["rows"] if r["gate"] == "G3") or "—",
            "last": f"{last['gate']} {last['outcome']}", "dead": last["outcome"] == "Kill",
            "event": any(is_event(r) for r in x["rows"]),
        })
    return items


def report(items: list[dict]) -> str:
    out = ["## Таблица 1. Баллы на G1 → исход на G2 и G3", "",
           "Баллы — из карточки в коммите, который записал решение; счёт — из строки журнала. «→» — балл на G2.", "",
           "| Идея | G1 | счёт G1 (lo–hi, «?») | " + " | ".join(KEYS) + " | G2 | G3 | итог |",
           "|---|---|---|" + "---|" * len(KEYS) + "---|---|---|"]
    for x in sorted(items, key=lambda i: i["id"]):
        cells = []
        for k in KEYS:
            a, b = x["g1"].get(k, "—"), x["g2"].get(k)
            cells.append(a if b is None or b == a else f"{a}→{b}")
        sc = f"{x['lo']:g}" + ("" if x["hi"] == x["lo"] else f"–{x['hi']:g}") + f", {x['unk']}"
        out.append(f"| {x['id']} | {x['g1_outcome']} | {sc} | " + " | ".join(cells)
                   + f" | {x['g2_outcome']} | {x['g3']} | {x['last']}{' (убита)' if x['dead'] else ''} |")
    passed = [x for x in items if x["g1_outcome"] == "Go"]
    dead, alive = [x for x in passed if x["dead"]], [x for x in passed if not x["dead"]]
    out += ["", f"Прошли G1: {len(passed)}; потом убиты: {len(dead)} ({', '.join(x['id'] for x in dead)}); "
                f"живы (последний исход Go или Hold, не доказаны): {len(alive)} ({', '.join(x['id'] for x in alive)}).", ""]
    ev = [x["id"] for x in items if x.get("event")]
    out += [f"События «деньги или подпись» (G3 paid, G4 payments / po): {len(ev)}. Исход без такого события цензурирован "
            "(ADR-055): «потом убиты» — не «ложный проход», «живы» — не «верное решение»; таблицы 2–3 описывают процесс, "
            "а не точность порогов." + ("" if ev else " Калибровка порогов G1: не откалибровано — положительных исходов 0."), ""]
    for key, name in (("hi", "оптимистичный счёт G1 (так считает маршрут screen)"), ("lo", "пессимистичный счёт G1")):
        out += [f"## Таблица 2{'а' if key == 'hi' else 'б'}. Порог по полю «{name}» среди {len(passed)} прошедших G1", "",
                "| порог | прошли бы | из них потом убиты | отсеяно убитых | потеряно живых |", "|---|---|---|---|---|"]
        for t, keep, kd, cd, la in grid(passed, key, [60, 62.5, 65, 70, 75, 80]):
            out.append(f"| ≥ {t:g} | {keep} | {kd} | {cd} из {len(dead)} | {la} из {len(alive)} |")
        out.append("")
    out += ["## Таблица 3. Баллы критериев: G1 против G2 у одних и тех же идей", "",
            "| критерий | медиана G1 | медиана G2 | идей, где балл упал | упал на ≥ 3 | медиана G1 у убитых | у живых |",
            "|---|---|---|---|---|---|---|"]
    for k in KEYS:
        pairs = [(num(x["g1"].get(k)), num(x["g2"].get(k))) for x in passed]
        both = [(a, b) for a, b in pairs if a is not None and b is not None]
        g1d = [num(x["g1"].get(k)) for x in dead if num(x["g1"].get(k)) is not None]
        g1a = [num(x["g1"].get(k)) for x in alive if num(x["g1"].get(k)) is not None]
        med = lambda v: f"{statistics.median(v):g}" if v else "—"
        out.append(f"| {k} | {med([a for a, _ in both])} | {med([b for _, b in both])} | "
                   f"{sum(b < a for a, b in both)} из {len(both)} | {sum(a - b >= 3 for a, b in both)} | {med(g1d)} | {med(g1a)} |")
    return "\n".join(out)


def selfcheck() -> int:
    items = [{"id": "A", "hi": 82.5, "lo": 62.5, "dead": False}, {"id": "B", "hi": 63, "lo": 63, "dead": True},
             {"id": "C", "hi": 75, "lo": 75, "dead": True}, {"id": "D", "hi": 60, "lo": 60, "dead": False}]
    got = grid(items, "hi", [60, 65, 80])
    want = [(60, 4, 2, 0, 0), (65, 2, 1, 1, 1), (80, 1, 0, 2, 1)]
    res = [("сетка порогов", got == want, f"{got} != {want}")]
    row = lambda i, d, gt, o, rt, p, t: {"id": i, "date": d, "gate": gt, "outcome": o, "route": rt, "p_order": p, "p_by": t}
    log = [row("A", "2026-01-01", "G1", "Go", "screen", "0.8", "2026-06-30"),      # событие позже, к сроку → 1
           row("A", "2026-03-01", "G4", "Go", "payments", "", ""),                  # само событие — не прогноз
           row("B", "2026-01-01", "G1", "Go", "screen", "0.3", "2026-06-30"),       # срок прошёл, не закрыта → 0
           row("C", "2026-01-01", "G1", "Go", "screen", "0.5", "2026-06-30"),       # закрыта до срока → 0 (ADR-056)
           row("C", "2026-02-01", "G2", "Kill", "", "", ""),
           row("D", "2026-05-01", "G1", "Go", "screen", "0.2", "2026-12-31"),       # срок не наступил
           row("E", "2026-01-01", "G1", "Go", "screen", "0.4", "2026-03-31"),       # закрыта после срока → 0
           row("E", "2026-05-01", "G2", "Kill", "", "", ""),
           row("F", "2026-04-01", "G3", "Go", "paid", "", ""),
           row("F", "2026-04-01", "G4", "Hold", "", "0.9", "2026-09-30"),           # после события — не прогноз
           row("G", "2026-01-01", "G1", "Go", "screen", "0.6", "2026-02-28"),       # событие после срока → 0
           row("G", "2026-03-15", "G3", "Go", "paid", "", "")]
    labels = [resolve(i, log, "2026-09-01") for i, r in enumerate(log) if r["p_order"]]
    res.append(("исходы прогнозов: закрытие — «нет», событие — по порядку журнала",
                labels == [1, 0, 0, "open", 0, None, 0], f"{labels}"))
    bs = brier([(0.8, 1), (0.3, 0), (0.5, 0), (0.4, 0), (0.6, 0)])     # 0,90 / 5 = 0,18; база 0,2, её Brier 0,16
    res.append(("Brier решённых прогнозов журнала", abs(bs.get("brier", 9) - 0.18) < 1e-9
                and abs(bs.get("brier_base", 9) - 0.16) < 1e-9 and abs(bs.get("skill", 9) + 0.125) < 1e-9, f"{bs}"))
    rep = "\n".join(forecast_report(log, "2026-09-01"))
    res.append(("отчёт: решённых 5 < 30 — skill не печатается", "skill не считаю" in rep and "решённых идей: 5" in rep, rep[-160:]))
    zero = [row(x, "2026-01-01", "G1", "Go", "screen", "0.5", "2026-03-31") for x in "HIJKLMNOPQ"]
    rep0 = "\n".join(forecast_report(zero, "2026-09-01"))
    res.append(("0 событий из 10: граница 1 − 0,05^(1/10) ≈ 0,259 < среднего 0,5 — прогнозы завышены",
                abs(zero_bound(10) - 0.2589) < 1e-4 and "прогнозы завышены" in rep0, rep0[-160:]))
    bs = brier([(0.8, 1), (0.9, 1), (0.3, 0)])      # (0.04 + 0.01 + 0.09) / 3; база 2/3, её Brier 2/9
    res.append(("Brier против базовой частоты", abs(bs.get("brier", 9) - 0.14 / 3) < 1e-9
                and abs(bs.get("brier_base", 9) - 2 / 9) < 1e-9 and abs(bs.get("skill", 9) - 0.79) < 1e-9, f"{bs}"))
    res.append(("одни «нет» — не откалибровано", "why" in brier([(0.1, 0), (0.0, 0)]), ""))
    res.append(("одни «да» — не откалибровано", "why" in brier([(0.9, 1)]), ""))
    res.append(("журнал дописан с новыми колонками", appended([{"a": "1"}], [{"a": "1", "x": ""}, {"a": "2", "x": "y"}])
                and not appended([{"a": "1"}], [{"a": "1", "x": "z"}]) and not appended([{"a": "1"}], [{"a": "2", "x": ""}]), ""))
    v = lambda *a: [{"a": x} for x in a]
    _, ok = L.append_walk([("c1", v("1")), ("c2", v("9", "2")), ("c3", v("1", "2", "3"))])
    _, bad = L.append_walk([("c1", v("1", "2")), ("c2", v("1", "7")), ("c3", v("1", "7", "3"))])
    res.append(("история: правка, позже возвращённая, не в счёт; неисправленная — запись и версия",
                ok is None and bad == ("c1", "c2", 1, ["a"]), f"{ok} | {bad}"))
    split = [dict(row("S", "2026-01-01", "G1", "Go", "screen", "0.3", "2026-03-31"), reviewer="agent:a", decided_by="agent:a"),
             dict(row("T", "2026-01-01", "G2", "Go", "desk", "0.4", "2026-03-31"), reviewer="owner", decided_by="agent:a"),
             dict(row("U", "2026-01-01", "G2", "Hold", "", "0.2", "2026-12-31"), reviewer="owner", decided_by="owner")]
    rep2 = "\n".join(forecast_report(split, "2026-09-01"))
    want2 = ["| кто решил: агент | 1 | 1 | 0 | 0.300 |", "| кто решил: поручение | 1 | 1 | 0 | 0.400 |",
             "| кто решил: владелец | 1 | 0 | 0 | — |", "| гейт: G2 | 2 | 1 | 0 | 0.400 |"]
    res.append(("разрез прогнозов по «кто решил» и гейту", all(x in rep2 for x in want2), rep2[-300:]))
    for name, ok, why in res:
        print(f"{name}: {'OK' if ok else 'FAIL ' + why}")
    ok = all(x[1] for x in res)
    print("SELFCHECK: OK" if ok else "SELFCHECK: FAIL")
    return 0 if ok else 1


def main(argv=None) -> int:
    L.setup_stdout()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=str(L.REPO))
    ap.add_argument("--selfcheck", action="store_true")
    a = ap.parse_args(argv)
    if a.selfcheck:
        return selfcheck()
    root = Path(a.root)
    print(report(build(root)))
    print("\n" + "\n".join(forecast_report(L.Repo(root).log, L.today_iso())))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
