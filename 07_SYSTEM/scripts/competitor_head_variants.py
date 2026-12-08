"""Держится ли тип рынка без «головы» выдачи (вопрос владельца 2026-11-24 о рекламе и SEO; ADR-041).

Считает тип рынка по протоколу COMPETITOR_STRENGTH §1.4 тремя способами для каждой идеи:
  v1         — как записано в протоколе: в голове сильные = «сильный продавец» ИЛИ «сильный по связям», порог 3;
  без головы — правило 3 выключено (head_min=99): на чём держится решение, если голову не считать;
  продавцы   — в голове считаются только «сильные продавцы» (A ≥ 3); правило v4 из ADR-041
               (если сайтов фирм меньше 5, недостающие считаются несильными — порог 3 от этого не меняется).

Запуск: python 07_SYSTEM/scripts/competitor_head_variants.py <csv> [<csv> ...] [--leader=IDEA-015:0.007]
Данные — CSV сборщиков (недоверенные): запускать можно и с `python -I`.
"""
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import competitor_strength as cs  # noqa: E402

SELLER = "сильный продавец"
TIES = "сильный по связям"


def variants(rows, leader=None):
    """Возвращает словарь с тремя типами и числами, на которых они стоят."""
    v1 = cs.market_type(rows, leader=leader)
    no_head = cs.market_type(rows, leader=leader, head_min=99)
    hd = [r for r in cs.head(rows) if cs.firm_class(r) not in cs.OUT]
    sellers = sum(cs.firm_class(r) == SELLER for r in hd)
    ties = sum(cs.firm_class(r) == TIES for r in hd)
    measured = [r for r in rows if cs.firm_class(r) not in cs.OUT]
    weak = sum(cs.firm_class(r) == "слабый" for r in measured)
    return {
        "v1": v1[0], "no_head": no_head[0],
        "sellers_head": "сильная голова" if sellers >= 3 else no_head[0],
        "measured": len(measured), "weak": weak, "head_sites": len(hd), "head_sellers": sellers, "head_ties": ties,
        "price": sum(r["A2"] == "1" for r in measured), "fast": sum(r["A3"] == "1" for r in measured),
    }


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    leaders, paths = {}, []
    for a in argv:
        if a.startswith("--leader="):
            idea, share = a.split("=", 1)[1].split(":")
            leaders[idea] = float(share)
        else:
            paths.append(a)
    rows, problems = cs.load(paths)
    if problems:
        print("ПРОБЛЕМА:", *problems, sep="\n  ")
        return 1
    by_idea = defaultdict(list)
    for r in rows:
        by_idea[r["idea"]].append(r)
    for idea in sorted(by_idea):
        v = variants(by_idea[idea], leaders.get(idea))
        print(f"{idea}: измерено {v['measured']}; слабых {v['weak']} ({v['weak'] / v['measured']:.0%}); "
              f"голова: сайтов фирм {v['head_sites']}, сильных продавцов {v['head_sellers']}, "
              f"сильных по связям {v['head_ties']}; цена {v['price']}/{v['measured']}; быстрый путь {v['fast']}/{v['measured']}")
        print(f"  по протоколу: {v['v1']} | без головы: {v['no_head']} | голова из продавцов: {v['sellers_head']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
