#!/usr/bin/env python3
"""md_table_to_csv.py — вынуть markdown-таблицу из файла в CSV (например, сводку ниш из расшифровки чата).

Берёт таблицу номер --index (с 1) — блок подряд идущих строк, начинающихся с «|», со строкой-разделителем «|---|»;
пишет её в --out с UTF-8 и дописывает колонки --add key=value (например, provenance=...).
Проверка: число колонок в каждой строке = числу колонок шапки; иначе VERDICT: FAIL и номер строки.

Usage:
  python -I 07_SYSTEM/scripts/md_table_to_csv.py --src <file.md> --index 1 --out <file.csv> \\
      --add "provenance=ChatGPT 2026-06-12, чат 6a2bab75"
"""
from __future__ import annotations

import argparse
import csv
import re
import sys

SEP = re.compile(r"^\|\s*:?-{3,}")


def cells(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def tables(lines: list[str]) -> list[tuple[int, list[str]]]:
    out, i = [], 0
    while i < len(lines) - 1:
        if lines[i].lstrip().startswith("|") and SEP.match(lines[i + 1].strip()):
            start, block = i + 1, [lines[i]]
            j = i + 2
            while j < len(lines) and lines[j].lstrip().startswith("|"):
                block.append(lines[j])
                j += 1
            out.append((start, block))
            i = j
        else:
            i += 1
    return out


def main(argv=None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--src", required=True)
    ap.add_argument("--index", type=int, default=1)
    ap.add_argument("--out", required=True)
    ap.add_argument("--add", action="append", default=[], help="key=value — дописать колонку с одним значением")
    a = ap.parse_args(argv)
    with open(a.src, encoding="utf-8") as f:
        lines = f.read().splitlines()
    found = tables(lines)
    if not 1 <= a.index <= len(found):
        print(f"таблиц в файле: {len(found)}; запрошена {a.index}\nVERDICT: FAIL")
        return 1
    start, block = found[a.index - 1]
    head = cells(block[0])
    extra = [kv.split("=", 1) for kv in a.add]
    bad = [start + k + 1 for k, row in enumerate(block[1:], start=1) if len(cells(row)) != len(head)]
    with open(a.out, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(head + [k for k, _ in extra])
        for row in block[1:]:
            w.writerow(cells(row) + [v for _, v in extra])
    print(f"таблица {a.index} (строка {start} файла): колонок {len(head)}, строк {len(block) - 1}")
    for b in bad:
        print(f"PROBLEM: строка {b} — число колонок не совпадает с шапкой")
    print("VERDICT:", "OK" if not bad else "FAIL")
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
