#!/usr/bin/env python3
"""gate.py — записать решение по гейту: единственный путь сменить гейт или состояние идеи (ADR-009).

Решение принимается по гейту, над которым идея работает сейчас (пройденный + 1); правила — 00_META/GATES.yaml.
Перед записью скрипт перечитывает карточку (score.py), проверяет нокауты, маршрут и порог, файлы, WIP и того,
кто решает. Ошибки карточки и нокаут FAIL (исход — только из on_fail нокаута) проверяются при любом исходе.
Не прошло — печатает причины и REFUSED; реестр, журнал и виды не меняются. Одно исключение: отказ в Kill или
Pivot с G3 без урока создаёт шаблон DECISION.md, чтобы было что заполнить (не при --dry-run). Прошло — дописывает
GATE_LOG.csv, обновляет IDEAS.csv, после Go создаёт файлы следующего гейта и пересобирает виды.
Журнал v2 (ADR-055): в строке — кто решил (--decided-by; при --reviewer owner обязателен: owner — решил сам,
agent:<имя> — поручил агенту), прогноз до исхода (--p-order: вероятность строго между 0 и 1 события «деньги или
подпись» к --p-by, по умолчанию +180 дней, не дальше 730; закрытие до срока — «нет», ADR-056; у Resume, Kill, самой
строки-события и строк после события прогноза нет) и sha256 входов; копия входов (карточка, гипотеза, доказательства)
— 01_BACKLOG/DECISION_INPUTS/<16 знаков хеша>/.

Usage:
  python 07_SYSTEM/scripts/gate.py --idea IDEA-005 --outcome Go --route screen --reviewer agent:claude \
      --evidence 02_IDEAS/IDEA-005-pet-sitting-austin/00_CARD.md --p-order 0.05
  python 07_SYSTEM/scripts/gate.py --idea IDEA-005 --outcome Kill --reviewer owner --decided-by agent:claude \
      --evidence ... --note "владелец 2026-11-22: «реши сам»"
  python 07_SYSTEM/scripts/gate.py --idea IDEA-005 --outcome Go --route interviews --k 16 --n 20 --reviewer owner \
      --decided-by owner --evidence 02_IDEAS/IDEA-005-pet-sitting-austin/03_CUSTOMER_DISCOVERY.md \
      --note "владелец 2026-11-20: «да»" --p-order 0.1
  python 07_SYSTEM/scripts/gate.py --idea IDEA-005 --outcome Hold --review-by 2026-12-01 --reviewer agent:claude \
      --note "ждём лицензию" --p-order 0.03
  python 07_SYSTEM/scripts/gate.py --idea IDEA-005 --outcome Kill --reviewer agent:claude --evidence ... --note "K4: только SDVOSB"
  python 07_SYSTEM/scripts/gate.py --idea IDEA-005 --outcome Resume --reviewer agent:claude
  --dry-run — только проверить. Исходы: Go Pivot Kill Inconclusive Hold; событие: Resume.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ideas_lib as L  # noqa: E402
import validate as V  # noqa: E402


def wip_busy(repo: L.Repo, group: str, iid: str) -> list[str] | None:
    """Кто занимает WIP-группу, если она полна (без самой идеи); None — место есть."""
    limit = L.wip_groups(repo.gates)[group][0]
    busy = [x for x in L.wip_counts(repo.states(), repo.gates)[group] if x != iid]
    return busy if len(busy) >= limit else None


def check(repo: L.Repo, idea: dict, st: L.IdeaState, a, problems: list[str]) -> int:
    """Проверки перед записью; возвращает номер гейта решения."""
    g, rules = repo.gates, repo.gates["rules"]
    root = repo.root
    n = st.passed + 1
    ver, spec = L.gate_spec_on(g, n, a.date)        # пороги на дату решения — те же, что потом проверит validate.py
    out = a.outcome
    today = a.today or L.today_iso()
    now = L.rules_on(g, today)[0]
    if out == "Go" and a.date < today and ver != now:
        problems.append(f"--date {a.date}: тогда действовали пороги v{ver}, сегодня — v{now}: Go задним числом "
                        "через смену порогов не записывается, решение — по текущим порогам (ADR-039)")
    if not L.REVIEWER_RE.match(a.reviewer):
        problems.append("--reviewer: owner или agent:<имя>")
    if out in ("Go", "Pivot", "Kill") and spec.get("approver") == "owner" and a.reviewer != "owner":
        problems.append(f"{out} на G{n} решает владелец: --reviewer owner и его ответ дословно в --note")
    if a.reviewer == "owner" and not a.note.strip():
        problems.append("решение от имени владельца: его слова дословно и дата — в --note; без них это решение агента")
    if a.decided_by is None and a.reviewer != "owner":
        a.decided_by = a.reviewer                       # решение агента: решил тот, кто записал
    elif a.decided_by is None:
        problems.append("--reviewer owner: кто решил — --decided-by owner (решил сам) или --decided-by agent:<имя> "
                        "(поручил агенту, его слова — в --note); ADR-055")
    elif not L.REVIEWER_RE.match(a.decided_by):
        problems.append("--decided-by: owner или agent:<имя>")
    elif a.reviewer != "owner" and a.decided_by != a.reviewer:
        problems.append(f"--decided-by {a.decided_by} при --reviewer {a.reviewer}: агент записывает только своё решение; "
                        "решение или поручение владельца записывают с --reviewer owner")
    had = any(r["id"] == idea["id"] and L.is_money_event(r) for r in repo.log)
    a.forecast = L.forecast_needed(g, had, f"G{n}", out, a.route or "")
    if a.forecast:          # прогноз — до исхода, пока исход не известен (ADR-055, ADR-056)
        if a.p_order is None:
            problems.append("--p-order: вероятность события «деньги или подпись» (G3 paid, G4 payments / po) к --p-by, "
                            "если вести идею по гейтам; закрытие идеи до срока — это «нет» (ADR-056)")
        elif not (math.isfinite(a.p_order) and 0 < a.p_order < 1):
            problems.append(f"--p-order {a.p_order}: нужно число строго между 0 и 1 (0 и 1 — уверенность, а не прогноз)")
        last = (dt.date.fromisoformat(a.date) + dt.timedelta(days=L.FORECAST_MAX_DAYS)).isoformat()
        if a.p_by is None:
            a.p_by = (dt.date.fromisoformat(a.date) + dt.timedelta(days=L.FORECAST_DAYS)).isoformat()
        if not (L.valid_date(a.p_by) and a.date < a.p_by <= last):
            problems.append(f"--p-by {a.p_by}: нужна дата YYYY-MM-DD позже даты решения и не позже {last} "
                            f"({L.FORECAST_MAX_DAYS} дней)")
    elif a.p_order is not None or a.p_by is not None:
        why = ("Resume — событие, а не решение" if out == "Resume" else "Kill закрывает идею — исход прогноза уже «нет»"
               if out == "Kill" else "событие «деньги или подпись» уже записано — исход прогноза известен")
        problems.append(f"--p-order / --p-by: у этой строки прогноза нет: {why} (ADR-056)")
    if st.state == "hold" and out not in ("Resume", "Kill", "Hold"):
        problems.append("идея на паузе: сначала --outcome Resume (или Kill / новый Hold)")
    if out == "Resume" and st.state != "hold":
        problems.append("Resume возможен только после Hold")
    if out in rules["evidence_required_for"] and not a.evidence:
        problems.append(f"{out}: нужен --evidence (путь к файлу в проекте)")
    rootr = root.resolve()
    for p in a.evidence:
        pp = (root / p).resolve()
        if not pp.is_relative_to(rootr) or not pp.is_file():
            problems.append(f"--evidence {p}: нет такого файла в проекте (папка — не доказательство)")
    if out in rules["note_required_for"] and not a.note.strip():
        problems.append(f"{out}: нужен --note (причина одной фразой)")
    if out == "Hold" and not (L.valid_date(a.review_by or "") and a.review_by > a.date):
        problems.append("Hold: нужен --review-by YYYY-MM-DD позже даты решения")
    elif out == "Hold" and a.review_by < (a.today or L.today_iso()):
        problems.append(f"Hold: --review-by {a.review_by} уже в прошлом — пауза была бы просрочена в момент записи")
    if out == "Inconclusive" and st.inconclusive + 1 > int(rules["max_inconclusive_in_row"]):
        problems.append(f"это был бы {st.inconclusive + 1}-й Inconclusive подряд на G{n}: решите Go / Pivot / Kill / Hold")
    card = L.read_card(root, g, idea)
    if card is None:
        problems.append("нет 00_CARD.md")
    else:
        L.apply_card(idea, card)
        problems += [f"00_CARD.md: {e}" for e in card.errors]     # при любом исходе: числа карточки уходят в строку журнала (V3)
        fails = [k for k in L.KO_KEYS if card.knockouts.get(k, "").upper() == "FAIL"]
        if out != "Go" and fails:      # Go при FAIL отклоняет knockout_allowed ниже
            ok = set.intersection(*(set(g["knockouts"][k]["on_fail"]) for k in fails))
            if out not in ok:
                problems.append(f"нокаут {', '.join(fails)} = FAIL: по on_fail в GATES.yaml допустимо только "
                                f"{' / '.join(sorted(ok)) or 'исправить карточку'} (V19); иной исход — после пересмотра нокаута в карточке")
    if out == "Go" and card is not None:
        if idea["type"] == "black":
            problems.append("black-идею не продвигают — только Kill с причиной")
        routes = {r["id"]: r for r in spec.get("routes", [])}
        rt = routes.get(a.route or "")
        if rt is None:
            problems.append(f"Go на G{n}: --route одно из {', '.join(routes)}")
        else:
            if card.knockout not in spec.get("knockout_allowed", []):
                problems.append(f"нокауты {card.knockout}, а для G{n} нужно {' / '.join(spec['knockout_allowed'])}")
            t = rt["type"]
            if t == "score":
                if "score_hi_min" in rt and card.score_hi < float(rt["score_hi_min"]):
                    problems.append(f"оптимистичный счёт {card.score_hi:g} < {rt['score_hi_min']}")
                if "score_lo_min" in rt and card.score_lo < float(rt["score_lo_min"]):
                    problems.append(f"пессимистичный счёт {card.score_lo:g} < {rt['score_lo_min']}")
                if "unknown_max" in rt and card.unknowns > int(rt["unknown_max"]):
                    problems.append(f"«?» в рубрике {card.unknowns} > {rt['unknown_max']}: сначала закрыть неизвестные")
                problems += L.criteria_min_problems(card, rt, g)      # только здесь: в журнале баллов критериев нет
            elif t in ("proportion", "count"):
                problems += L.route_problems(root, g, idea, rt, a.k, a.n, a.evidence, a.date)
        folder = L.idea_folder(root, g, idea)
        req = [*spec.get("requires_files", []), *(spec.get("requires_files_gray", []) if idea["type"] == "gray" else [])]
        for f in req:
            fs = L.file_state(root, g, idea, f)
            if fs != "filled":
                problems.append(f"{f}: {'нет файла' if fs == 'missing' else 'не заполнен (= шаблон)'}")
        if spec.get("requires_experiment"):
            exps = sorted(folder.glob("06_EXPERIMENTS/EXP-*.md"))
            if not exps:
                problems.append("нужен 06_EXPERIMENTS/EXP-*.md с протоколом (см. 06_EXPERIMENTS/_README.md)")
            for p in exps:
                problems += [f"{p.name}: {x}" for x in L.experiment_problems(p, spec.get("cost_usd_max"))]
        dest, cur = L.group_of(n, g), L.group_of(st.passed, g)
        if dest and dest != cur:
            busy = wip_busy(repo, dest, idea["id"])
            if busy is not None:
                problems.append(f"WIP {dest} занят ({', '.join(busy)}): сначала Kill / Hold / продвинуть")
    if out == "Resume":
        grp = L.group_of(st.passed, g)
        busy = wip_busy(repo, grp, idea["id"]) if grp else None
        if busy is not None:
            problems.append(f"WIP {grp} занят ({', '.join(busy)})")
    if out in ("Kill", "Pivot") and n >= int(rules["lesson_file_from_gate"]):
        if L.file_state(root, g, idea, "DECISION.md") != "filled":
            if not a.dry_run:
                L.instantiate(root, g, idea, ["DECISION.md"])
            problems.append("заполните DECISION.md (что проверили, цифры, урок), потом повторите команду")
    if out == "Pivot" and a.rollback_to:
        try:
            j = L.gate_num(a.rollback_to)
        except ValueError as e:
            problems.append(str(e))
        else:
            dest = L.group_of(j, g)
            if j > st.passed:
                problems.append(f"--rollback-to {a.rollback_to} выше пройденного G{st.passed}")
            elif dest and dest != L.group_of(st.passed, g):      # откат переносит идею в другую WIP-группу
                busy = wip_busy(repo, dest, idea["id"])
                if busy is not None:
                    problems.append(f"--rollback-to {a.rollback_to}: WIP {dest} занят ({', '.join(busy)})")
    return n


def main(argv=None) -> int:
    L.setup_stdout()
    ap = argparse.ArgumentParser(description="Решение по гейту (ADR-009)")
    ap.add_argument("--idea", required=True)
    ap.add_argument("--outcome", required=True, choices=["Go", "Pivot", "Kill", "Inconclusive", "Hold", "Resume"])
    ap.add_argument("--reviewer", required=True, help="owner или agent:<имя>")
    ap.add_argument("--decided-by", help="кто решил: owner или agent:<имя>; при --reviewer owner обязателен (поручение агенту — agent:<имя>)")
    ap.add_argument("--p-order", type=float, help="прогноз: вероятность 0–1 события «деньги или подпись» к --p-by (кроме Resume)")
    ap.add_argument("--p-by", help=f"срок прогноза YYYY-MM-DD (по умолчанию дата решения + {L.FORECAST_DAYS} дней)")
    ap.add_argument("--route", help="маршрут к Go из GATES.yaml (screen, desk, interviews, paid, ...)")
    ap.add_argument("--k", type=int, help="числитель: «да» / запросы цены / публичные покупки / оплаты / заказы")
    ap.add_argument("--n", type=int, help="знаменатель: интервью / получившие предложение / знаменатель протокола G4")
    ap.add_argument("--evidence", action="append", default=[], help="путь к доказательству (можно несколько раз)")
    ap.add_argument("--note", default="", help="причина; для решений владельца — его слова дословно")
    ap.add_argument("--review-by", help="для Hold: дата пересмотра")
    ap.add_argument("--rollback-to", help="для Pivot: какой гейт считать пройденным после отката. "
                                          "G1 = отбор остаётся пройденным, кабинетная проверка заново; G0 = заново с отбора")
    ap.add_argument("--next-action", help="следующий шаг для доски (иначе — по умолчанию)")
    ap.add_argument("--date", help="дата решения YYYY-MM-DD (по умолчанию сегодня)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--root", default=str(L.REPO))
    ap.add_argument("--today", help=argparse.SUPPRESS)      # для selftest.py: фиксированное «сегодня»
    a = ap.parse_args(argv)
    root = Path(a.root)
    today = a.today or L.today_iso()
    a.date = a.date or today
    a.evidence = [L.canonical_rel(root, p) for p in a.evidence]     # одна форма пути: копия входов не уйдёт за свою папку
    a.inputs = None
    a.forecast = False
    try:
        gates = L.load_gates(root)
        with L.RegistryLock(root, gates):
            repo = L.Repo(root)
            idea = repo.idea(a.idea)
            st = repo.states()[idea["id"]]
            problems: list[str] = []
            if st.errors:
                problems += [f"журнал уже противоречив [{c}] {m} — сначала validate.py" for c, m in st.errors]
            if st.state in ("killed", "launched"):
                problems.append(f"{idea['id']} в состоянии {st.state}: решений больше нет (возрождение — новая идея с --parent)")
            if not L.valid_date(a.date):
                problems.append(f"--date {a.date}: нужна настоящая дата YYYY-MM-DD")
            elif a.date < st.last_date:
                problems.append(f"--date {a.date}: раньше последней записи по идее ({st.last_date})")
            elif a.date > today:
                problems.append(f"--date {a.date}: в будущем (сегодня {today}) — решение записывают в день решения")
            n = st.passed + 1
            if not problems:
                n = check(repo, idea, st, a, problems)
            if not problems:    # снимок входов: карточка, гипотеза, доказательства — байты и хеш (журнал v2, ADR-055)
                try:
                    a.inputs = L.inputs_manifest(root, L.decision_inputs(root, repo.gates, idea, a.evidence))
                except L.RegistryError as e:
                    problems.append(str(e))
            if problems:
                for p in problems:
                    print(f"ERR: {p}")
                print("REFUSED")
                return 2
            spec_next = L.gate_spec(repo.gates, n + 1) if n < 6 else {}
            row = {c: "" for c in L.LOG_COLS}
            row.update(date=a.date, id=idea["id"], rev=str(st.rev), gate=f"G{n}", outcome=a.outcome,
                       route=a.route or "" if a.outcome == "Go" else "",
                       k="" if a.k is None else str(a.k), n="" if a.n is None else str(a.n),
                       score_lo=idea["score_lo"], score_hi=idea["score_hi"], unknowns=idea["unknowns"],
                       knockout=idea["knockout"], reviewer=a.reviewer, evidence=";".join(a.evidence),
                       review_by=a.review_by or "" if a.outcome == "Hold" else "",
                       rollback_to=a.rollback_to or "" if a.outcome == "Pivot" else "", note=a.note,
                       decided_by=a.decided_by or "", inputs_sha256=hashlib.sha256(a.inputs[0]).hexdigest(),
                       p_order=f"{a.p_order:g}" if a.forecast else "", p_by=a.p_by if a.forecast else "")
            if a.dry_run:
                print("DRY-RUN, запись была бы такой:")
                print(row)
                return 0
            before = set(V.run_checks(root, today).errors)      # для постусловия: что было не так ещё до записи
            snap = L.snapshot(root, repo.gates)
            folder = L.idea_folder(root, repo.gates, idea)
            entry = spec_next.get("files_on_entry", []) if a.outcome == "Go" and n < 6 else []
            made = [f for f in entry if not (folder / f).exists()]          # что создаст instantiate
            new_dirs = [d for d in {(folder / f).parent for f in entry} if not d.exists()]
            default_next = {
                "Go": f"G{n + 1} {spec_next.get('name', '')}: {spec_next.get('purpose', '')}" if n < 6 else "запущена",
                "Kill": "—", "Hold": f"пауза до {a.review_by}", "Resume": f"G{n}: продолжить",
                "Pivot": f"G{n} заново с ревизией {st.rev + 1}", "Inconclusive": f"G{n}: следующий тест",
            }[a.outcome]
            copied, copied_dirs = [], []        # копия входов, созданная этой записью: при откате — удалить
            try:
                _, copied, copied_dirs = L.write_inputs(root, *a.inputs)
                repo.log.append(row)
                if a.outcome == "Pivot":
                    idea["rev"] = str(st.rev + 1)
                L.instantiate(root, repo.gates, idea, entry)
                idea["next_action"] = L.one_line(a.next_action or default_next)
                repo.save()
            except Exception as e:  # noqa: BLE001 — сбой посреди записи (файл занят, диск): строка не должна остаться
                L.restore(snap, [folder / f for f in made] + copied, new_dirs + copied_dirs)
                print(f"ERR: запись не удалась: {type(e).__name__}: {e}")
                print("REFUSED: всё возвращено как было")
                return 2
            # Постусловие: решение не должно делать реестр противоречивым. Сработало — это дыра в check() выше:
            # возвращаем всё как было, а не оставляем журнал, который придётся править руками.
            new, after = V.regressions(root, today, before)
            if new:
                L.restore(snap, [folder / f for f in made] + copied, new_dirs + copied_dirs)
                for code, msg in new:
                    print(f"ERR: [{code}] {msg}")
                print("REFUSED: запись сделала бы реестр противоречивым — всё возвращено как было")
                return 2
    except L.RegistryError as e:
        print(f"ERR: {e}")
        print("REFUSED")
        return 2
    print(f"OK: {idea['id']} G{n} {a.outcome}" + (f"; созданы файлы: {', '.join(made)}" if made else ""))
    return V.report(after, quiet=True)


if __name__ == "__main__":
    raise SystemExit(main())
