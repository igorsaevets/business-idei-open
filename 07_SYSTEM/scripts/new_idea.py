#!/usr/bin/env python3
"""new_idea.py — завести идею: следующий свободный номер, папка с 1–2 файлами, строка в IDEAS.csv, виды.

Usage:
  python 07_SYSTEM/scripts/new_idea.py --slug pet-sitting-austin --title "Догситтинг в Остине" --lane B2C \
      --source "03_RESEARCH/DEMAND_RADAR/DAILY_2026-11-05.md" [--type white|gray|black] [--owner agent:claude] [--parent IDEA-007]
  python 07_SYSTEM/scripts/new_idea.py --next-id                 # показать следующий номер и выйти
  python 07_SYSTEM/scripts/new_idea.py --adopt --id 12 --slug ... # папка IDEA-012-... осталась после сбоя — дописать реестр

Номер = максимум по реестру, журналу, папкам 02_IDEAS/ и 05_ARCHIVE/ и id_floor из GATES.yaml, плюс 1:
закрытые идеи свои номера не отдают. Карточка создаётся из 02_IDEAS/_TEMPLATE/00_CARD.md; серая идея —
ещё 07_LEGAL_RISK.md (ADR-003). Остальные файлы появятся при переходе гейтов (gate.py).
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ideas_lib as L  # noqa: E402
import validate as V  # noqa: E402


def main(argv=None) -> int:
    L.setup_stdout()
    ap = argparse.ArgumentParser(description="Завести идею в реестр (ADR-009)")
    ap.add_argument("--slug", help="kebab-case латиницей, напр. pet-sitting-austin")
    ap.add_argument("--title", help="короткое название по-русски")
    ap.add_argument("--lane", help="B2G / B2B / B2C (SMB = B2B)")
    ap.add_argument("--source", help="откуда идея: файл, отчёт, чат владельца с датой (обязательно)")
    ap.add_argument("--type", default="white", help="white / gray / black")
    ap.add_argument("--owner", default="agent", help="кто ведёт идею")
    ap.add_argument("--parent", default="", help="ID идеи-родителя (большой Pivot)")
    ap.add_argument("--id", type=int, help="номер вручную (только свободный и больше id_floor)")
    ap.add_argument("--adopt", action="store_true", help="папка уже есть (сбой прошлого запуска): дописать реестр")
    ap.add_argument("--next-id", action="store_true", help="показать следующий номер и выйти")
    ap.add_argument("--date", help="дата создания YYYY-MM-DD (по умолчанию сегодня)")
    ap.add_argument("--root", default=str(L.REPO))
    ap.add_argument("--today", help=argparse.SUPPRESS)      # для selftest.py: фиксированное «сегодня»
    a = ap.parse_args(argv)
    root = Path(a.root)
    today = a.today or L.today_iso()
    a.date = a.date or today
    a.title, a.source = L.one_line(a.title), L.one_line(a.source)
    try:
        gates = L.load_gates(root)
        with L.RegistryLock(root, gates):
            repo = L.Repo(root)
            g = repo.gates
            nxt = L.next_id_number(root, g, repo.ideas, repo.log)
            if a.next_id:
                print(L.fmt_id(nxt, g))
                return 0
            problems = []
            slug = re.sub(r"[^a-z0-9-]+", "-", (a.slug or "").lower()).strip("-")
            slug = re.sub(r"-{2,}", "-", slug)
            if not L.SLUG_RE.match(slug):
                problems.append("--slug: нужен kebab-case латиницей")
            for name in ("title", "lane", "source"):
                if not getattr(a, name):
                    problems.append(f"--{name} обязателен")
            if a.type not in g["types"]:
                problems.append(f"--type: одно из {g['types']}")
            if a.lane and a.lane not in g["lanes"]:
                problems.append(f"--lane: одно из {g['lanes']}")
            if a.parent and a.parent not in {i['id'] for i in repo.ideas}:
                problems.append(f"--parent {a.parent}: нет в реестре")
            if not L.valid_date(a.date):
                problems.append(f"--date {a.date}: нужна настоящая дата YYYY-MM-DD")
            elif a.date > today:
                problems.append(f"--date {a.date}: в будущем (сегодня {today})")
            used = L.used_id_numbers(root, g, repo.ideas, repo.log)
            floor = int(g["registry"]["id_floor"])
            n = a.id if a.id else nxt
            iid = L.fmt_id(n, g)
            in_registry = iid in {i["id"] for i in repo.ideas} or iid in {r["id"] for r in repo.log}
            if a.adopt:
                if not a.id:
                    problems.append("--adopt требует --id")
                if in_registry:
                    problems.append(f"{iid} уже в реестре или журнале — усыновлять нечего")
            elif a.id and (n <= floor or n in used):
                problems.append(f"{iid} занят или ≤ id_floor ({floor}); свободный: {L.fmt_id(nxt, g)}")
            idea = {c: "" for c in L.IDEA_COLS}
            idea.update(id=iid, slug=slug, title=a.title or "", type=a.type, lane=a.lane or "", source=a.source or "",
                        created=a.date, owner=a.owner, rev="1", parent=a.parent,
                        next_action="G1: заполнить нокауты K1–K5 и рубрику в 00_CARD.md, затем score.py")
            folder = L.idea_folder(root, g, idea)
            if a.adopt and not folder.is_dir():
                problems.append(f"--adopt: нет папки {folder}")
            if not a.adopt and folder.exists():
                problems.append(f"папка {folder} уже есть (сбой прошлого запуска? тогда --adopt --id {n})")
            if problems:
                for p in problems:
                    print(f"ERR: {p}")
                print("REFUSED")
                return 2
            before = set(V.run_checks(root, today).errors)      # для постусловия: что было не так ещё до записи
            snap = L.snapshot(root, g)
            new_dirs = [] if folder.exists() else [folder]
            g0 = L.gate_spec(g, 0)
            files = list(g0.get("files_on_entry", [])) + (list(g0.get("files_on_entry_gray", [])) if a.type == "gray" else [])
            made = [f for f in files if not (folder / f).exists()]          # что создаст instantiate
            try:
                folder.mkdir(parents=True, exist_ok=True)
                L.instantiate(root, g, idea, files)
                card = L.read_card(root, g, idea)
                if card is not None:
                    L.apply_card(idea, card)
                repo.ideas.append(idea)
                repo.save()
            except Exception as e:  # noqa: BLE001 — сбой посреди записи: вернуть всё как было
                L.restore(snap, [folder / f for f in made], new_dirs)
                print(f"ERR: запись не удалась: {type(e).__name__}: {e}")
                print("REFUSED: всё возвращено как было")
                return 2
            new, after = V.regressions(root, today, before)     # запись не должна делать реестр противоречивым
            if new:
                L.restore(snap, [folder / f for f in made], new_dirs)
                for code, msg in new:
                    print(f"ERR: [{code}] {msg}")
                print("REFUSED: запись сделала бы реестр противоречивым — всё возвращено как было")
                return 2
    except L.RegistryError as e:
        print(f"ERR: {e}")
        print("REFUSED")
        return 2
    rel = folder.relative_to(root).as_posix()
    print(f"OK: {iid} → {rel}/ (создано: {', '.join(made) or 'ничего, файлы уже были'})")
    print(f"Дальше: 1) заполнить {rel}/00_CARD.md — нокауты K1–K5 и рубрика («?», если данных нет)")
    print(f"        2) python 07_SYSTEM/scripts/score.py --idea {iid}")
    print(f"        3) решение G1: python 07_SYSTEM/scripts/gate.py --idea {iid} --outcome Go|Kill|Hold ...")
    return V.report(after, quiet=True)


if __name__ == "__main__":
    raise SystemExit(main())
