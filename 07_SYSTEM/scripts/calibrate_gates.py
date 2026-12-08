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


def decisions(root: Path) -> list[tuple[str, dict]]:
    """(коммит, строка) для каждой строки журнала — в том коммите, который её дописал."""
    out, prev = [], []
    for sha in git(root, "log", "--reverse", "--format=%H", "--", LOG_REL).split():
        rows = rows_at(root, sha, LOG_REL)
        if rows[:len(prev)] != prev:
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
    ok = got == want
    print(f"сетка порогов: {'OK' if ok else f'FAIL {got} != {want}'}")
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
    print(report(build(Path(a.root))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
