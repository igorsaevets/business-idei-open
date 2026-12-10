#!/usr/bin/env python3
"""mutation_check.py — какие проверки скриптов реестра на самом деле защищены selftest.py.

«SELFTEST: OK» говорит только, что тесты прошли, но не говорит, что будет, если проверку убрать.
Этот скрипт убирает по ОДНОЙ проверке за раз (заменяет оператор, который сообщает о проблеме, на `pass`)
в копии скриптов во временной папке и запускает selftest.py. Если самотест всё ещё зелёный, проверка
ничем не защищена: её можно сломать, и никто не заметит. Репозиторий не меняется.

Что считается проверкой: gate.py / new_idea.py / score.py / ideas_lib.py — `problems.append(...)` и
`problems += ...`; validate.py — `c.E(...)`; ideas_lib.py — ещё `st.errors.append(...)`.

Usage:
  python 07_SYSTEM/scripts/mutation_check.py              # 15–35 минут (~300 тестов, ~200 мест); VERDICT: OK / FAIL
  python 07_SYSTEM/scripts/mutation_check.py --workers 4

Запускать после правок gate.py, validate.py, ideas_lib.py, new_idea.py, score.py или selftest.py (ADR-011, ADR-054).
"""
from __future__ import annotations

import argparse
import ast
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
# Проверки, которые дублируют другую защиту ради понятного сообщения: их удаление не меняет поведения,
# поэтому самотест не может их «поймать». Совпадение — по тексту строки. Не добавлять сюда без объяснения.
REDUNDANT = (
    ("new_idea.py", "--adopt требует --id"),            # без --id номер — следующий свободный, а у него папки не бывает → «нет папки»
    ("new_idea.py", "уже есть (сбой прошлого запуска"),  # следующий номер пропускает занятые папки; ручной --id ловит «занят»
)
NEEDED = ["00_META/GATES.yaml", "01_BACKLOG/SCORING_MODEL.md", "02_IDEAS/_TEMPLATE", "07_SYSTEM/scripts"]
TARGETS = ("gate.py", "validate.py", "ideas_lib.py", "new_idea.py", "score.py", "cost_log.py")
SCRIPTS = "07_SYSTEM/scripts"


def sites(path: Path) -> list[tuple[int, int, int]]:
    """(первая строка, последняя строка, отступ) каждого оператора, который сообщает о проблеме."""
    out = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        hit = isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name) and node.target.id == "problems"
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Attribute):
            f = node.value.func
            base = f.value
            hit = hit or (f.attr == "append" and isinstance(base, ast.Name) and base.id == "problems")
            hit = hit or (f.attr == "E" and isinstance(base, ast.Name) and base.id == "c")
            hit = hit or (f.attr == "append" and isinstance(base, ast.Attribute) and base.attr == "errors")
        if hit:
            out.append((node.lineno, node.end_lineno, node.col_offset))
    return sorted(out)


def copy_tree(src: Path, dst: Path):
    for rel in NEEDED:
        s, d = src / rel, dst / rel
        d.parent.mkdir(parents=True, exist_ok=True)
        if s.is_dir():
            shutil.copytree(s, d, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            shutil.copy2(s, d)


def selftest_passes(tree: Path) -> bool:
    try:
        p = subprocess.run([sys.executable, "-X", "utf8", "-B", str(tree / SCRIPTS / "selftest.py")],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
    except subprocess.TimeoutExpired:
        return False
    return p.returncode == 0 and "SELFTEST: OK" in p.stdout


def main(argv=None) -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass
    ap = argparse.ArgumentParser(description="Мутационная проверка скриптов реестра")
    ap.add_argument("--workers", type=int, default=8, help="сколько копий гонять одновременно")
    ap.add_argument("--only", action="append", default=[], metavar="ФАЙЛ:СТРОКА",
                    help="проверить только эти места, например --only gate.py:71 (итог тогда выборочный)")
    a = ap.parse_args(argv)
    base = Path(tempfile.mkdtemp(prefix="bi-mutation-"))
    try:
        clean = base / "clean"
        copy_tree(REPO, clean)
        if not selftest_passes(clean):
            print("VERDICT: FAIL — selftest.py не проходит и без мутаций; сначала почините его")
            return 1
        jobs = [(name, *site) for name in TARGETS for site in sites(clean / SCRIPTS / name)]
        if a.only:
            jobs = [j for j in jobs if f"{j[0]}:{j[1]}" in set(a.only)]
            print(f"Выборочно: {len(jobs)} из {len(a.only)} указанных мест найдены")
            if not jobs:
                print("VERDICT: FAIL — ни одно из --only не совпало с проверкой")
                return 1
        free = [base / f"w{i}" for i in range(a.workers)]
        for tree in free:
            copy_tree(clean, tree)

        def one(job):
            name, lo, hi, col = job
            tree = free.pop()
            try:
                target = tree / SCRIPTS / name
                orig = target.read_text(encoding="utf-8")
                lines = orig.split("\n")
                lines[lo - 1:hi] = [" " * col + "pass"]
                target.write_text("\n".join(lines), encoding="utf-8", newline="\n")
                survived = selftest_passes(tree)
                target.write_text(orig, encoding="utf-8", newline="\n")
            finally:
                free.append(tree)
            return job, survived

        with ThreadPoolExecutor(max_workers=a.workers) as ex:
            results = list(ex.map(one, jobs))
        per: dict[str, list[int]] = {}
        open_checks, dup = [], []
        for (name, lo, _, _), survived in results:
            k = per.setdefault(name, [0, 0])
            k[1] += 1
            if survived:
                text = (clean / SCRIPTS / name).read_text(encoding="utf-8").split("\n")[lo - 1].strip()
                line = f"  {name}:{lo}  {text[:120]}"
                (dup if any(n == name and s in text for n, s in REDUNDANT) else open_checks).append(line)
            else:
                k[0] += 1
        for name, (k, t) in per.items():
            print(f"{name}: защищено {k} из {t}")
        total = sum(t for _, t in per.values())
        print(f"Всего: защищено {total - len(open_checks) - len(dup)} из {total}; дублирующих по замыслу: {len(dup)}")
        if dup:
            print("Дублирующие (список REDUNDANT в этом файле):")
            print("\n".join(dup))
        if open_checks:
            print("Не защищены (самотест не замечает, если убрать):")
            print("\n".join(open_checks))
            print(f"VERDICT: FAIL ({len(open_checks)} проверок без теста)")
            return 1
        print("VERDICT: OK")
        return 0
    finally:
        shutil.rmtree(base, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
