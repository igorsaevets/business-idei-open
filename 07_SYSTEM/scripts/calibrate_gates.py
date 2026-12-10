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


def appended(prev: list[dict], rows: list[dict]) -> bool:
    """rows продолжает prev: старые строки те же по колонкам prev, а новые колонки у них пусты (журнал v2, ADR-055)."""
    if len(rows) < len(prev):
        return False
    return all(all(b.get(k) == v for k, v in a.items()) and not any(b.get(k) for k in b.keys() - a.keys())
               for a, b in zip(prev, rows))


def decisions(root: Path) -> list[tuple[str, dict]]:
    """(коммит, строка) для каждой строки журнала — в том коммите, который её дописал."""
    out, prev = [], []
    for sha in git(root, "log", "--reverse", "--format=%H", "--", LOG_REL).split():
        rows = rows_at(root, sha, LOG_REL)
        if not appended(prev, rows):
            raise RuntimeError(f"{sha[:7]}: журнал переписан, а не дописан — калибровка по нему недостоверна")
        out += [(sha, r) for r in rows[len(prev):]]
        prev = rows
    return out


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


def is_event(r: dict) -> bool:
    """Событие прогноза: деньги или подпись — G3 Go по маршруту paid, G4 Go по payments / po (ADR-055)."""
    return r["outcome"] == "Go" and (r["gate"], r.get("route", "")) in L.EVENT_ROUTES


def resolve(f: dict, log: list[dict], today: str):
    """Исход прогноза строки f: 1 — событие к сроку p_by; 0 — срок прошёл, идею не закрывали, события нет;
    "censored" — идею закрыли (Kill) до срока без события: исход не наблюдён, это не «нет»; "open" — срок не наступил."""
    iid, t = f["id"], f["p_by"]
    if any(r["id"] == iid and is_event(r) and f["date"] <= r["date"] <= t for r in log):
        return 1
    if today <= t:
        return "open"
    if any(r["id"] == iid and r["outcome"] == "Kill" and f["date"] <= r["date"] <= t for r in log):
        return "censored"
    return 0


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
    fs = [r for r in log if r.get("p_order")]
    res = [(float(r["p_order"]), resolve(r, log, today)) for r in fs]
    cnt = Counter(str(y) for _, y in res)
    out = ["## Прогнозы решений (журнал v2, ADR-055)", "",
           f"Прогнозов: {len(fs)}; событие «деньги или подпись» к сроку: {cnt['1']}; срок прошёл без события: {cnt['0']}; "
           f"цензурировано (закрыта до срока): {cnt['censored']}; срок не наступил: {cnt['open']}."]
    bs = brier([(p, y) for p, y in res if y in (0, 1)])
    if "why" in bs:
        out.append(f"Калибровка прогнозов: не откалибровано — {bs['why']}.")
    else:
        out.append(f"Brier {bs['brier']:.4f}; базовая частота {bs['base']:.3f}; Brier базовой частоты {bs['brier_base']:.4f}; "
                   f"skill {bs['skill']:+.3f} (> 0 — лучше базовой частоты), решённых {bs['n']}.")
    return out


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
    log = [row("A", "2026-01-01", "G1", "Go", "screen", "0.8", "2026-06-30"),
           row("A", "2026-03-01", "G4", "Go", "payments", "0.9", "2026-08-30"),     # событие к сроку
           row("B", "2026-01-01", "G1", "Go", "screen", "0.3", "2026-06-30"),       # срок прошёл, не закрыта → 0
           row("C", "2026-01-01", "G1", "Go", "screen", "0.5", "2026-06-30"),
           row("C", "2026-02-01", "G2", "Kill", "", "0.1", "2026-07-30"),           # закрыта до срока → цензура
           row("D", "2026-05-01", "G1", "Go", "screen", "0.2", "2026-12-31")]       # срок не наступил
    labels = [resolve(r, log, "2026-09-01") for r in log]
    res.append(("исходы прогнозов", labels == [1, 1, 0, "censored", "censored", "open"], f"{labels}"))
    bs = brier([(0.8, 1), (0.9, 1), (0.3, 0)])      # (0.04 + 0.01 + 0.09) / 3; база 2/3, её Brier 2/9
    res.append(("Brier против базовой частоты", abs(bs.get("brier", 9) - 0.14 / 3) < 1e-9
                and abs(bs.get("brier_base", 9) - 2 / 9) < 1e-9 and abs(bs.get("skill", 9) - 0.79) < 1e-9, f"{bs}"))
    res.append(("одни «нет» — не откалибровано", "why" in brier([(0.1, 0), (0.0, 0)]), ""))
    res.append(("одни «да» — не откалибровано", "why" in brier([(0.9, 1)]), ""))
    res.append(("журнал дописан с новыми колонками", appended([{"a": "1"}], [{"a": "1", "x": ""}, {"a": "2", "x": "y"}])
                and not appended([{"a": "1"}], [{"a": "1", "x": "z"}]) and not appended([{"a": "1"}], [{"a": "2", "x": ""}]), ""))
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
