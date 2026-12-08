#!/usr/bin/env python3
"""score.py — счёт идеи по рубрике из 00_META/GATES.yaml (Custom Opportunity Rubric v2, ADR-009).

Счёт берётся из таблиц нокаутов и рубрики в 00_CARD.md идеи и записывается в IDEAS.csv
(score_lo, score_hi, unknowns, knockout); виды пересобираются. «?» в рубрике = нет данных:
score_lo считает «?» как 0, score_hi — как 10, поэтому счёт — диапазон, а не выдуманное число.

Usage:
  python 07_SYSTEM/scripts/score.py --idea IDEA-005          # пересчитать одну идею
  python 07_SYSTEM/scripts/score.py --all                    # все незакрытые
  python 07_SYSTEM/scripts/score.py --what-if value=8 speed=6 ceiling=? channel=7 fit=5 edge=4   # только расчёт
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ideas_lib as L  # noqa: E402


def breakdown(card: L.Card, gates: dict) -> list[str]:
    mx = int(gates["rubric"]["scale_max"])
    out = []
    for c in L.criteria(gates):
        v = card.rubric.get(c["key"], "?")
        if v.isdigit():
            part = f"{int(v) * int(c['weight']) / mx:5.1f}"
        else:
            part = f"0…{int(c['weight']):g}"
        out.append(f"  {c['key']:8s} {v:>2s} × {int(c['weight']):3d}% → {part}   {c['label']}")
    out.append(f"  счёт {card.score_lo:g}–{card.score_hi:g} · «?» {card.unknowns} · нокауты {card.knockout}")
    return out


def main(argv=None) -> int:
    L.setup_stdout()
    ap = argparse.ArgumentParser(description="Счёт идеи из её карточки")
    ap.add_argument("--idea")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--what-if", nargs="+", metavar="key=value")
    ap.add_argument("--root", default=str(L.REPO))
    ap.add_argument("--today", help=argparse.SUPPRESS)      # для selftest.py: фиксированное «сегодня»
    a = ap.parse_args(argv)
    root = Path(a.root)
    try:
        gates = L.load_gates(root)
        if a.what_if:
            pairs = dict(x.split("=", 1) for x in a.what_if if "=" in x)
            rows = [f"| {k} | x | PASS | what-if |" for k in L.KO_KEYS]
            rows += [f"| {c['key']} | x | {pairs.get(c['key'], '?')} | what-if |" for c in L.criteria(gates)]
            card = L.parse_card("\n".join(rows), gates)
            for e in card.errors:
                print(f"ERR: {e}")
            print("\n".join(breakdown(card, gates)))
            return 1 if card.errors else 0
        if not (a.idea or a.all):
            ap.error("нужно --idea, --all или --what-if")
        with L.RegistryLock(root, gates):
            repo = L.Repo(root)
            states = repo.states()
            targets = [repo.idea(a.idea)] if a.idea else [i for i in repo.ideas if states[i["id"]].state != "killed"]
            bad = 0
            for idea in targets:
                card = L.read_card(root, repo.gates, idea)
                if card is None:
                    print(f"ERR: {idea['id']}: нет 00_CARD.md")
                    bad += 1
                    continue
                print(f"{idea['id']} {idea['title']}")
                print("\n".join(breakdown(card, repo.gates)))
                for e in card.errors:
                    print(f"  ERR: {e}")
                bad += bool(card.errors)
                L.apply_card(idea, card)
            repo.save()
    except L.RegistryError as e:
        print(f"ERR: {e}")
        return 2
    import validate  # noqa: E402
    rc = validate.report(validate.run_checks(root, a.today), quiet=True)
    return 1 if bad else rc


if __name__ == "__main__":
    raise SystemExit(main())
