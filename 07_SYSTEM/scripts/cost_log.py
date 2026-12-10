#!/usr/bin/env python3
"""cost_log.py — учёт затрат по промптам и идеям (C19, ADR-057): одна строка на промпт в 01_BACKLOG/COST_LOG.csv.

Usage:
  python 07_SYSTEM/scripts/cost_log.py add --prompt 29г --ideas SYSTEM --tokens 250000 --usd 0 --note 'контекст 136K → 386K'
  python 07_SYSTEM/scripts/cost_log.py add --prompt 26 --ideas 'IDEA-009;IDEA-017' --tokens 180000 --usd 0.0862 --note '…'
  python 07_SYSTEM/scripts/cost_log.py report       # по промптам, по идеям, события «деньги или подпись» на 100K токенов

Колонки:
  date    — день промпта (по умолчанию сегодня);
  prompt  — номер промпта (29, 29г, 22б-2), один раз на файл;
  ideas   — SYSTEM (работа над системой) или IDEA-NNN;IDEA-MMM — идеи из IDEAS.csv;
  tokens  — рост контекста за промпт по context_meter.py (последний запрос минус первый после сжатия): мера нового
            материала, а не счёт подписки;
  usd     — платные вызовы (панели — сумма из REPORT.md, это нижняя граница), без «$»;
  note    — откуда числа.
Файл только дописывается (validate.py APPEND_ONLY): ошибку исправляет новая строка, а не правка старой. Текст с «$»
передавать только в одинарных кавычках (E-982). Строки проверяет validate.py (COST) той же функцией row_problems.
"""
from __future__ import annotations

import argparse
import csv
import io
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ideas_lib as L  # noqa: E402

COST_REL = "01_BACKLOG/COST_LOG.csv"
COST_COLS = ["date", "prompt", "ideas", "tokens", "usd", "note"]
SYSTEM = "SYSTEM"
PROMPT_RE = re.compile(r"^[0-9]+[0-9A-Za-zА-Яа-яЁё._-]*$")
TOKENS_RE = re.compile(r"^[0-9]+$")
USD_RE = re.compile(r"^[0-9]+(\.[0-9]{1,4})?$")


def row_problems(r: dict, known: set[str], today: str, prev: list[dict]) -> list[str]:
    """Что не так со строкой r; prev — строки файла до неё (даты не идут назад, номер промпта не повторяется)."""
    problems = []
    if not L.valid_date(r["date"]):
        problems.append(f"date {r['date']!r} — нужна настоящая дата YYYY-MM-DD")
    elif r["date"] > today:
        problems.append(f"date {r['date']} в будущем (сегодня {today})")
    elif prev and L.valid_date(prev[-1]["date"]) and r["date"] < prev[-1]["date"]:
        problems.append(f"date {r['date']} раньше предыдущей строки ({prev[-1]['date']}) — файл только дописывается")
    if not PROMPT_RE.match(r["prompt"]):
        problems.append(f"prompt {r['prompt']!r} — номер промпта: сначала цифры (29, 29г, 22б-2)")
    elif any(x["prompt"] == r["prompt"] for x in prev):
        problems.append(f"prompt {r['prompt']} уже записан — одна строка на промпт")
    ids = [x.strip() for x in r["ideas"].split(";")]
    if ids != [SYSTEM]:
        if not all(L.ID_RE.match(x) for x in ids) or len(set(ids)) != len(ids):
            problems.append(f"ideas {r['ideas']!r} — {SYSTEM} или IDEA-NNN;IDEA-MMM без повторов")
        else:
            problems += [f"ideas: {x} нет в IDEAS.csv" for x in ids if x not in known]
    if not TOKENS_RE.match(r["tokens"]):
        problems.append(f"tokens {r['tokens']!r} — целое ≥ 0 (рост контекста за промпт по context_meter.py)")
    if not USD_RE.match(r["usd"]):
        problems.append(f"usd {r['usd']!r} — число ≥ 0, не больше 4 знаков после точки, без «$»")
    if not r["note"].strip():
        problems.append("note пуст — запишите, откуда числа (замер контекста, REPORT.md панели)")
    return problems


def read(root: Path) -> list[dict] | None:
    """Строки COST_LOG.csv (значения без пробелов по краям); None — файла нет."""
    p = Path(root) / COST_REL
    return L.read_csv(p, COST_COLS) if p.is_file() else None


def file_problems(root: Path, known: set[str], today: str) -> list[str]:
    """Проблемы всех строк файла — для validate.py (COST); файла нет — проблем нет (учёт ещё не начат)."""
    try:
        rows = read(root) or []
    except L.RegistryError as e:
        return [str(e)]
    problems = []
    for i, r in enumerate(rows):
        problems += [f"{Path(COST_REL).name}:{r['_line']}: {p}" for p in row_problems(r, known, today, rows[:i])]
    return problems


def cmd_add(a) -> int:
    root = Path(a.root)
    today = a.today or L.today_iso()
    repo = L.Repo(root)
    row = {"date": a.date or today, "prompt": a.prompt.strip(), "ideas": a.ideas.strip(), "tokens": a.tokens.strip(),
           "usd": a.usd.strip(), "note": L.one_line(a.note)}
    with L.RegistryLock(root, repo.gates):
        p = root / COST_REL
        try:
            rows = read(root) or []
        except L.RegistryError as e:
            print(f"ОТКАЗ: {e}\nничего не записано")
            return 2
        problems = row_problems(row, {i["id"] for i in repo.ideas}, today, rows)
        if problems:
            print("\n".join(f"ОТКАЗ: {x}" for x in problems) + "\nничего не записано")
            return 2
        old = p.read_bytes().decode("utf-8") if p.is_file() else ""
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=COST_COLS, lineterminator="\n")
        if not old:
            w.writeheader()
        w.writerow(row)
        # старые байты не переписываются: дописывается только новая строка (APPEND_ONLY сверяет версии с git)
        L.atomic_write(p, old + ("" if not old or old.endswith("\n") else "\n") + buf.getvalue())
    print(f"записано: {COST_REL} — промпт {row['prompt']}, {row['ideas']}, токенов {int(row['tokens']):,}, usd {row['usd']}")
    return 0


def cmd_report(a) -> int:
    root = Path(a.root)
    try:
        rows = read(root) or []
    except L.RegistryError as e:
        print(f"ERROR: {e}")
        return 1
    if not rows:
        print(f"{COST_REL}: строк нет — учёт затрат ещё не начат")
        return 0
    log = L.Repo(root).log
    out = ["## Затраты по промптам", "", "| дата | промпт | идеи | токенов (рост контекста) | usd |", "|---|---|---|---|---|"]
    out += [f"| {r['date']} | {r['prompt']} | {r['ideas']} | {int(r['tokens']):,} | {float(r['usd']):.4f} |" for r in rows]
    per: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
    for r in rows:
        ids = [x.strip() for x in r["ideas"].split(";")]
        for x in ids:                       # строка на несколько идей делится между ними поровну
            per[x][0] += int(r["tokens"]) / len(ids)
            per[x][1] += float(r["usd"]) / len(ids)
    tok, usd = sum(int(r["tokens"]) for r in rows), sum(float(r["usd"]) for r in rows)
    out += ["", "## Затраты по идеям", "", "| идея | токенов | usd | решений в журнале | событий «деньги или подпись» |",
            "|---|---|---|---|---|"]
    for x in sorted(per, key=lambda k: (k != SYSTEM, k)):
        mine = [r for r in log if r["id"] == x]
        dec = len(mine) if x != SYSTEM else "—"
        ev = sum(L.is_money_event(r) for r in mine) if x != SYSTEM else "—"
        out.append(f"| {x} | {per[x][0]:,.0f} | {per[x][1]:.4f} | {dec} | {ev} |")
    events = sum(L.is_money_event(r) for r in log)
    out += ["", f"Всего: промптов {len(rows)}, токенов {tok:,}, usd {usd:.4f} (нижняя граница: подписки не считаются); учёт "
                f"с {rows[0]['date']} — затраты раньше не записаны.",
            f"Событий «деньги или подпись» (G3 paid, G4 payments / po) в журнале: {events}; на 100K записанных токенов: "
            + (f"{events / (tok / 100_000):.3f}." if tok else "— (токенов 0).")]
    print("\n".join(out))
    return 0


def main(argv=None) -> int:
    L.setup_stdout()
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=["add", "report"])
    ap.add_argument("--root", default=str(L.REPO))
    ap.add_argument("--today", help="YYYY-MM-DD (для тестов; по умолчанию сегодня)")
    ap.add_argument("--date", help="день промпта (по умолчанию сегодня)")
    ap.add_argument("--prompt", default="")
    ap.add_argument("--ideas", default="")
    ap.add_argument("--tokens", default="")
    ap.add_argument("--usd", default="")
    ap.add_argument("--note", default="")
    a = ap.parse_args(argv)
    try:
        return cmd_add(a) if a.cmd == "add" else cmd_report(a)
    except L.RegistryError as e:
        print(f"ОТКАЗ: {e}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
