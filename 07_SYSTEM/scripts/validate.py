#!/usr/bin/env python3
"""validate.py — проверка реестра идей Business_Idei по 00_META/GATES.yaml (ADR-009).

Usage:
  python 07_SYSTEM/scripts/validate.py                  # проверить → последняя строка VERDICT: OK / VERDICT: FAIL
  python 07_SYSTEM/scripts/validate.py --write-views    # сначала перегенерировать IDEAS.md, PIPELINE.md, блок SCORING_MODEL.md
  python 07_SYSTEM/scripts/validate.py --root <dir> --today 2026-11-02   # для selftest.py

Коды ошибок (ERROR [КОД]): POLICY правила; SCHEMA формат; ID_RESERVED / DUP_ID номера; LOG_ID журнал о
неизвестной идее; DATE_ORDER даты; GATE_ORDER прыжок через гейт; FINAL запись после Kill/запуска;
APPROVER решал не тот; EVIDENCE нет доказательства; NOTE нет причины; HOLD пауза без даты;
HOLD_OVERDUE пауза истекла; INCONCLUSIVE больше 2 подряд; THRESHOLD порог маршрута не выполнен;
KNOCKOUT нокауты; LESSON нет урока в DECISION.md; BLACK Go для black; FOLDER/ORPHAN папки;
CARD карточка; SCORE счёт в CSV ≠ карточке; JUSTIFY балл без обоснования; LEGAL серая без юр. файла;
FILES файлы пройденного гейта; EXPERIMENT протокол эксперимента; REV ревизия гипотезы; WIP лимит;
VIEWS виды устарели; MEMORY MEMORY.md больше лимита; GIT_IGNORED файл реестра, журнала или доказательства
скрыт .gitignore; PRIVATE_TRACKED в git файл из приватной папки; PRIVATE_NAME имя из локального списка в
отслеживаемом файле (печатается номер строки списка, а не имя) или сам список в git; полное имя из отслеживаемого
AUTHORS в README*.md корня — не находка (имя автора публично по его решению, ADR-048); INTERNAL проверка упала
(VERDICT всё равно печатается); OPPORTUNITY нарушен precommit, схема фактов или производный вид радара;
INPUTS копия входов строки v2 (ADR-055) или папка копий: папка без строки журнала, файл сверх MANIFEST (ADR-057);
COST строка учёта затрат COST_LOG.csv (cost_log.py); APPEND_ONLY старая строка GATE_LOG.csv или COST_LOG.csv изменена
или удалена: в рабочем репозитории — по истории git по первым родителям и рабочей копии, в открытой копии — HEAD против
рабочей копии (ADR-057).
WARN не меняет VERDICT: GIT (корень проекта — не корень git, проверки git
пропущены), FORCE_ADDED (файл в git, но подходит под правило .gitignore — нужно исключение «!путь»),
APPEND_ONLY (нет коммитов или файла ещё нет в истории — сверять не с чем).
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import math
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ideas_lib as L  # noqa: E402
import cost_log as CL  # noqa: E402
import opportunity_radar as O  # noqa: E402


class Ctx:
    def __init__(self, root: Path, today: str):
        self.root = Path(root)
        self.today = today
        self.errors: list[tuple[str, str]] = []
        self.warns: list[tuple[str, str]] = []
        self.g: dict = {}
        self.ideas: list[dict] = []
        self.log: list[dict] = []
        self.states: dict = {}
        self.loaded = False

    def E(self, code, msg):
        self.errors.append((code, msg))

    def W(self, code, msg):
        self.warns.append((code, msg))


def _f(x):
    """Число или None. NaN и бесконечность — не число: `nan < порог` = False, и порог молчал бы (V6, ADR-054)."""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _i(x):
    try:
        return int(x)
    except (TypeError, ValueError):
        return None


def check_policy(c: Ctx):
    g = c.g
    try:
        crit = L.criteria(g)
        w = sum(int(x["weight"]) for x in crit)
        if w != 100:
            c.E("POLICY", f"сумма весов рубрики {w} ≠ 100")
        keys = [x["key"] for x in crit]
        if len(set(keys)) != len(keys):
            c.E("POLICY", "дубли ключей рубрики")
        if set(g["knockouts"]) != set(L.KO_KEYS):
            c.E("POLICY", f"нокауты {sorted(g['knockouts'])} ≠ K1–K5")
        seen = {}
        for name, (_, ps) in L.wip_groups(g).items():
            for p in ps:
                if p in seen:
                    c.E("POLICY", f"G{p} сразу в WIP-группах {seen[p]} и {name}")
                seen[p] = name
        tdir = c.root / g["registry"]["template_dir"]
        for n in range(0, 7):
            s = g["gates"].get(f"G{n}")
            if s is None:
                c.E("POLICY", f"нет гейта G{n}")
                continue
            for rel in [*s.get("files_on_entry", []), *s.get("files_on_entry_gray", [])]:
                if not (tdir / rel).exists():
                    c.E("POLICY", f"G{n}: в шаблоне нет {rel}")
            if n == 0:
                continue
            if s.get("approver") not in ("agent", "owner"):
                c.E("POLICY", f"G{n}: approver {s.get('approver')!r}")
            check_gate_rules(c, g, keys, f"G{n}", s)
        check_versions(c, keys)
    except (KeyError, TypeError, ValueError) as e:
        c.E("POLICY", f"{L.GATES_REL}: структура: {e!r}")


def check_gate_rules(c: Ctx, g: dict, keys: list[str], where: str, s: dict):
    """Маршруты к Go и допустимые нокауты одного гейта — текущего или из history (ADR-039)."""
    if not s.get("routes"):
        c.E("POLICY", f"{where}: нет маршрутов к Go")
    for v in s.get("knockout_allowed", []):
        if v not in L.KO_VALUES:
            c.E("POLICY", f"{where}: knockout_allowed {v!r}")
    for r in s.get("routes") or []:
        t = r.get("type")
        if t not in ("score", "proportion", "count", "review"):
            c.E("POLICY", f"{where}.{r.get('id')}: тип {t!r}")
        if t == "proportion" and not (int(r.get("min_n", 0)) > 0 and 0 < float(r.get("lb_min", 0)) < 1):
            c.E("POLICY", f"{where}.{r['id']}: нужны min_n > 0 и 0 < lb_min < 1")
        if t == "count" and int(r.get("min_count", 0)) < 1:
            c.E("POLICY", f"{where}.{r['id']}: нужен min_count ≥ 1")
        check_route_fields(c, g, keys, f"{where}.{r.get('id')}", r)


def check_versions(c: Ctx, keys: list[str]):
    """Версии порогов (ADR-039): effective_from — дата; окна history идут подряд без дыр, номера растут."""
    g = c.g
    nxt = str(g.get("effective_from") or "")
    if not L.valid_date(nxt):
        c.E("POLICY", f"effective_from {nxt!r}: нужна дата YYYY-MM-DD — с неё действуют текущие пороги (ADR-039)")
        return
    hist = g.get("history") or []
    if not isinstance(hist, list):
        c.E("POLICY", "history: нужен список прошлых версий порогов (ADR-039)")
        return
    ver = int(g["version"])
    for h in reversed(hist):
        where = f"history v{h.get('version')}"
        a, b = str(h.get("from")), str(h.get("until"))
        if not (L.valid_date(a) and L.valid_date(b) and a <= b):
            c.E("POLICY", f"{where}: from {a} … until {b} — нужны настоящие даты и from ≤ until")
            return
        if dt.date.fromisoformat(b) + dt.timedelta(days=1) != dt.date.fromisoformat(nxt):
            c.E("POLICY", f"{where}: until {b} + 1 день ≠ {nxt} (начало следующей версии) — окна версий идут подряд")
            return
        if not (_int(h.get("version")) and h["version"] < ver):
            c.E("POLICY", f"{where}: номер должен быть меньше номера следующей версии (v{ver})")
            return
        gs = h.get("gates") or {}
        for n in range(1, 7):
            if f"G{n}" not in gs:
                c.E("POLICY", f"{where}: нет гейта G{n}")
                continue
            check_gate_rules(c, g, keys, f"{where}.G{n}", gs[f"G{n}"])
        nxt, ver = a, h["version"]


def _int(x) -> bool:
    return isinstance(x, int) and not isinstance(x, bool)


def check_route_fields(c: Ctx, g: dict, keys: list[str], where: str, r: dict):
    """Поля маршрутов v3 (ADR-034): min_k, lb_from_share, need_n, table_n, criteria_min, table."""
    if "min_k" in r and not (_int(r["min_k"]) and r["min_k"] >= 0):
        c.E("POLICY", f"{where}: min_k — целое ≥ 0")
    for key in ("lb_from_share", "need_n"):
        if key in r and not isinstance(r[key], bool):
            c.E("POLICY", f"{where}: {key} — true или false")
    tn = r.get("table_n")
    if tn is not None and not (isinstance(tn, list) and tn and all(_int(x) and x > 0 for x in tn)):
        c.E("POLICY", f"{where}: table_n — список целых > 0")
    cm = r.get("criteria_min")
    if cm is not None:
        if not (isinstance(cm, dict) and cm and set(cm) <= set(keys)):
            c.E("POLICY", f"{where}: criteria_min — ключи из рубрики ({', '.join(keys)})")
        elif not all(_int(v) and 0 <= v <= int(g["rubric"]["scale_max"]) for v in cm.values()):
            c.E("POLICY", f"{where}: criteria_min — целые баллы 0–{g['rubric']['scale_max']}")
    tb = r.get("table")
    if tb is None:
        return
    cols = tb.get("columns") if isinstance(tb, dict) else None
    if not (isinstance(cols, list) and len(set(cols)) == len(cols) and set(L.TABLE_SEMANTIC) <= set(cols)):
        c.E("POLICY", f"{where}: table.columns — список без повторов, в нём {', '.join(L.TABLE_SEMANTIC)}")
        return
    if not (isinstance(tb.get("required", []), list) and set(tb.get("required", [])) <= set(cols)):
        c.E("POLICY", f"{where}: table.required — только колонки из table.columns")
    if not (_int(tb.get("window_months")) and tb["window_months"] > 0):
        c.E("POLICY", f"{where}: table.window_months — целое > 0")
    if not (isinstance(tb.get("yes"), list) and tb["yes"] and tb.get("price_min_key") in L.HYP_KEYS
            and all(_int(tb.get(x)) and tb[x] >= 0 for x in ("offers_known_min", "offers_median_max"))):
        c.E("POLICY", f"{where}: table — нужны непустой yes, price_min_key из {', '.join(L.HYP_KEYS)}, "
                      "целые offers_known_min и offers_median_max ≥ 0")
    if "buyers_min" in tb and not (_int(tb["buyers_min"]) and tb["buyers_min"] >= 1):
        c.E("POLICY", f"{where}: table.buyers_min — целое ≥ 1 (сколько разных покупателей нужно)")


def check_ideas(c: Ctx):
    g = c.g
    floor = int(g["registry"]["id_floor"])
    ids = {i["id"] for i in c.ideas}
    seen: dict[str, int] = {}
    slugs: dict[str, str] = {}
    for i in c.ideas:
        loc = f"IDEAS.csv:{i['_line']}"
        n = L.id_num(i["id"])
        if n is None:
            c.E("SCHEMA", f"{loc}: id {i['id']!r} — нужно IDEA-NNN")
            continue
        if n <= floor:
            c.E("ID_RESERVED", f"{loc}: {i['id']} ≤ IDEA-{floor:03d}: номера заняты примерами (GATES.yaml id_floor)")
        if i["id"] in seen:
            c.E("DUP_ID", f"{loc}: {i['id']} уже есть в строке {seen[i['id']]} — номера не переиспользуются, даже после Kill")
        else:
            seen[i["id"]] = i["_line"]
        if not L.SLUG_RE.match(i["slug"]):
            c.E("SCHEMA", f"{loc}: slug {i['slug']!r} — нужно kebab-case латиницей")
        elif i["slug"] in slugs and slugs[i["slug"]] != i["id"]:
            c.W("DUP_SLUG", f"{loc}: slug {i['slug']} уже у {slugs[i['slug']]} — не дубль ли это идеи?")
        slugs.setdefault(i["slug"], i["id"])
        for col in ("title", "source", "owner"):
            if not i[col]:
                c.E("SCHEMA", f"{loc}: пустое поле {col}" + (" — откуда идея (AGENTS.md §12)" if col == "source" else ""))
        if i["type"] not in g["types"]:
            c.E("SCHEMA", f"{loc}: type {i['type']!r} не из {g['types']}")
        if i["lane"] not in g["lanes"]:
            c.E("SCHEMA", f"{loc}: lane {i['lane']!r} не из {g['lanes']}")
        if not L.valid_date(i["created"]):
            c.E("SCHEMA", f"{loc}: created {i['created']!r} — нужна настоящая дата YYYY-MM-DD")
        elif i["created"] > c.today:
            c.E("DATE_ORDER", f"{loc}: created {i['created']} в будущем (сегодня {c.today})")
        if not (i["rev"].isdigit() and int(i["rev"]) >= 1):
            c.E("SCHEMA", f"{loc}: rev {i['rev']!r}")
        if i["parent"] and i["parent"] not in ids:
            c.E("SCHEMA", f"{loc}: parent {i['parent']} нет в реестре")
        for col in ("score_lo", "score_hi"):
            if i[col] and _f(i[col]) is None:
                c.E("SCHEMA", f"{loc}: {col} {i[col]!r} не число")
        if i["unknowns"] and (_i(i["unknowns"]) is None or _i(i["unknowns"]) < 0):
            c.E("SCHEMA", f"{loc}: unknowns {i['unknowns']!r}")
        if i["knockout"] and i["knockout"] not in L.KO_VALUES:
            c.E("SCHEMA", f"{loc}: knockout {i['knockout']!r}")


def inputs_root(c: Ctx, r: dict) -> Path | None:
    """Папка копии входов строки v2, если она цела (MANIFEST есть, его хеш = inputs_sha256); иначе None —
    поломку копии сообщает check_v2_row (ADR-055)."""
    sha = r.get("inputs_sha256") or ""
    if not L.SHA256_RE.match(sha):
        return None
    folder = L.inputs_folder(c.root, sha)
    man = folder / L.INPUTS_MANIFEST
    return folder if man.is_file() and hashlib.sha256(man.read_bytes()).hexdigest() == sha else None


def check_v2_row(c: Ctx, r: dict, loc: str, idea: dict, had_event: bool, copies: bool):
    """Строка журнала v2 (ADR-055, ADR-056): кто решил, прогноз до исхода, копия входов. had_event — у идеи раньше
    уже было событие «деньги или подпись»; copies — папка копий входов есть (в открытой копии её нет)."""
    who = r["decided_by"]
    if not L.REVIEWER_RE.match(who):
        c.E("DECIDER", f"{loc}: decided_by {who!r} — нужно owner или agent:<имя>")
    elif r["reviewer"] != "owner" and who != r["reviewer"]:
        c.E("DECIDER", f"{loc}: decided_by {who} при reviewer {r['reviewer']}: агент записывает только своё решение; "
                       "решение или поручение владельца записывают с reviewer owner")
    if L.forecast_needed(c.g, had_event, r["gate"], r["outcome"], r["route"]):
        p = _f(r["p_order"])
        if p is None or not 0 < p < 1:
            c.E("FORECAST", f"{loc}: p_order {r['p_order']!r} — нужна вероятность строго между 0 и 1, записанная до исхода")
        last = (dt.date.fromisoformat(r["date"]) + dt.timedelta(days=L.FORECAST_MAX_DAYS)).isoformat()
        if not (L.valid_date(r["p_by"]) and r["date"] < r["p_by"] <= last):
            c.E("FORECAST", f"{loc}: p_by {r['p_by']!r} — нужна дата YYYY-MM-DD позже даты решения и не позже {last}")
    elif r["p_order"] or r["p_by"]:
        c.E("FORECAST", f"{loc}: p_order {r['p_order']!r}, p_by {r['p_by']!r} — у этой строки прогноза нет "
                        "(Resume, Kill, само событие или строка после события; ADR-056)")
    if not copies:
        return
    folder = L.idea_folder(c.root, c.g, idea).relative_to(c.root).as_posix()
    must = [f"{folder}/00_CARD.md", *(p.strip().replace("\\", "/") for p in r["evidence"].split(";") if p.strip())]
    for p in L.inputs_problems(c.root, r["inputs_sha256"], must, [f"{folder}/{L.HYP_FILE}"]):
        c.E("INPUTS", f"{loc}: {p}")


def check_go_row(c: Ctx, r: dict, n: int, spec: dict, loc: str, idea: dict, ver: int | None = None):
    """spec — гейт по версии порогов на дату решения (ideas_lib.gate_spec_on, ADR-039). Строку v2 сверяет
    по копии входов (ADR-055): карточка и гипотеза — на день решения, а не сегодняшние."""
    vt = f"пороги v{ver}" if ver is not None else "пороги"
    snap = inputs_root(c, r)
    routes = {x["id"]: x for x in spec.get("routes", [])}
    rt = routes.get(r["route"])
    if rt is None:
        c.E("THRESHOLD", f"{loc}: Go на G{n} без маршрута ({vt} на {r['date']}: {', '.join(routes)})")
        return
    if r["knockout"] not in spec.get("knockout_allowed", []):
        c.E("KNOCKOUT", f"{loc}: нокауты {r['knockout'] or '—'} при Go на G{n} (нужно {' / '.join(spec.get('knockout_allowed', []))}, {vt})")
    t = rt["type"]
    if t == "score":
        lo, hi, unk = _f(r["score_lo"]), _f(r["score_hi"]), _i(r["unknowns"])
        if lo is None or hi is None or unk is None:
            c.E("THRESHOLD", f"{loc}: в записи Go нет счёта (score_lo / score_hi / unknowns)")
            return
        if "score_hi_min" in rt and hi < float(rt["score_hi_min"]):
            c.E("THRESHOLD", f"{loc}: G{n} {rt['id']} ({vt}): оптимистичный счёт {hi:g} < {rt['score_hi_min']}")
        if "score_lo_min" in rt and lo < float(rt["score_lo_min"]):
            c.E("THRESHOLD", f"{loc}: G{n} {rt['id']} ({vt}): пессимистичный счёт {lo:g} < {rt['score_lo_min']}")
        if "unknown_max" in rt and unk > int(rt["unknown_max"]):
            c.E("THRESHOLD", f"{loc}: G{n} {rt['id']} ({vt}): «?» = {unk} > {rt['unknown_max']}")
        card = L.read_card(snap, c.g, idea) if snap is not None else None
        if card is not None:        # без копии (строки до v2) criteria_min не перепроверить: карточку правят после решения
            got: dict = {}
            L.apply_card(got, card)
            keys = ("score_lo", "score_hi", "unknowns", "knockout")
            if any(got[k] != r[k] for k in keys):
                c.E("INPUTS", f"{loc}: счёт строки {[r[k] for k in keys]} ≠ карточке из копии входов {[got[k] for k in keys]}")
            for p in L.criteria_min_problems(card, rt, c.g):
                c.E("THRESHOLD", f"{loc}: G{n} {rt['id']} ({vt}, карточка из копии входов): {p}")
    elif t in ("proportion", "count"):
        if snap is None and r["inputs_sha256"]:
            return      # строка v2 без целой копии входов: о копии сказал check_v2_row, сегодняшние файлы — не её входы (ADR-056)
        ev = [p.strip().replace("\\", "/") for p in r["evidence"].split(";") if p.strip()]
        for p in L.route_problems(snap or c.root, c.g, idea, rt, _i(r["k"]), _i(r["n"]), ev, r["date"]):
            c.E("THRESHOLD", f"{loc}: G{n} {rt['id']} ({vt}): {p}")


def check_log(c: Ctx):
    g, rules = c.g, c.g["rules"]
    by_id = {i["id"]: i for i in c.ideas}
    allowed = set(g["outcomes"]) | set(g.get("events", {}))
    rootr = c.root.resolve()
    last: dict[str, str] = {}
    v2_from = None          # первая строка журнала v2: все строки после неё — тоже v2 (ADR-055)
    copies = (c.root / L.INPUTS_REL).is_dir()
    if not copies and any(r[k] for r in c.log for k in L.LOG_V2_COLS):
        if (c.root / L.PRIVATE_MARKER).is_file():
            c.E("INPUTS", f"нет папки {L.INPUTS_REL}, а это рабочий репозиторий (есть {L.PRIVATE_MARKER}): копии входов "
                          "строк v2 удалены — верните их из git (ADR-056)")
        else:
            c.W("INPUTS", f"нет папки {L.INPUTS_REL} — открытая копия: копий входов в ней нет, их хеши не проверены")
    with_event: set[str] = set()       # идеи, у которых уже записано событие «деньги или подпись»
    for r in c.log:
        loc = f"GATE_LOG.csv:{r['_line']}"
        idea = by_id.get(r["id"])
        if idea is None:
            c.E("LOG_ID", f"{loc}: {r['id']!r} нет в IDEAS.csv")
            continue
        if not L.valid_date(r["date"]):
            c.E("SCHEMA", f"{loc}: date {r['date']!r} — нужна настоящая дата YYYY-MM-DD")
            continue
        if r["date"] < last.get(r["id"], idea["created"]):
            c.E("DATE_ORDER", f"{loc}: {r['date']} раньше предыдущей записи или даты создания идеи")
        if r["date"] > c.today:
            c.E("DATE_ORDER", f"{loc}: {r['date']} в будущем (сегодня {c.today})")
        last[r["id"]] = max(r["date"], last.get(r["id"], ""))
        out = r["outcome"]
        if out not in allowed:
            c.E("SCHEMA", f"{loc}: исход {out!r} не из GATES.yaml")
            continue
        if not L.REVIEWER_RE.match(r["reviewer"]):
            c.E("SCHEMA", f"{loc}: reviewer {r['reviewer']!r} — нужно owner или agent:<имя>")
        for col in ("score_lo", "score_hi"):           # в любой строке, не только в Go: NaN и inf — не число (V6)
            if r[col] and _f(r[col]) is None:
                c.E("SCHEMA", f"{loc}: {col} {r[col]!r} не число")
        for col in ("unknowns", "k", "n"):
            if r[col] and (_i(r[col]) is None or _i(r[col]) < 0):
                c.E("SCHEMA", f"{loc}: {col} {r[col]!r} — нужно целое ≥ 0")
        if any(r[k] for k in L.LOG_V2_COLS):
            v2_from = v2_from or loc
            check_v2_row(c, r, loc, idea, r["id"] in with_event, copies)
        elif v2_from:
            c.E("SCHEMA", f"{loc}: нет полей журнала v2 ({', '.join(L.LOG_V2_COLS)}), а строки v2 идут с {v2_from} (ADR-055)")
        if L.is_money_event(r):
            with_event.add(r["id"])
        try:
            n = L.gate_num(r["gate"])
        except ValueError as e:
            c.E("SCHEMA", f"{loc}: {e}")
            continue
        spec = L.gate_spec(g, n)
        if out in ("Go", "Pivot", "Kill") and spec.get("approver") == "owner" and r["reviewer"] != "owner":
            c.E("APPROVER", f"{loc}: {out} на G{n} решает владелец, а записано {r['reviewer']!r}")
        if out in rules["evidence_required_for"]:
            paths = [p.strip() for p in r["evidence"].split(";") if p.strip()]
            if not paths:
                c.E("EVIDENCE", f"{loc}: {out} на G{n} без evidence")
            for p in paths:
                pp = (c.root / p).resolve()
                if not pp.is_relative_to(rootr) or not pp.is_file():
                    c.E("EVIDENCE", f"{loc}: evidence {p!r} — нет такого файла в проекте (папка — не доказательство)")
        if out in rules["note_required_for"] and not r["note"]:
            c.E("NOTE", f"{loc}: {out} без note (причина)")
        elif r["reviewer"] == "owner" and not r["note"]:
            c.E("NOTE", f"{loc}: решение записано от имени владельца, а его слов в note нет")
        if out in rules["review_by_required_for"] and not (L.valid_date(r["review_by"]) and r["review_by"] > r["date"]):
            c.E("HOLD", f"{loc}: Hold без review_by позже даты решения")
        if out == "Go":
            if idea["type"] == "black":
                c.E("BLACK", f"{loc}: Go для black-идеи — такие только фиксируем и закрываем")
            ver, vspec = L.gate_spec_on(g, n, r["date"])     # пороги на дату решения, а не сегодняшние (ADR-039)
            if ver is None:
                c.E("THRESHOLD", f"{loc}: {r['date']} — ни одна версия порогов не действовала (effective_from и history в {L.GATES_REL})")
            else:
                check_go_row(c, r, n, vspec, loc, idea, ver)
        if out in ("Kill", "Pivot") and n >= int(rules["lesson_file_from_gate"]):
            if L.file_state(c.root, g, idea, "DECISION.md") != "filled":
                c.E("LESSON", f"{loc}: {out} на G{n} — нужен заполненный DECISION.md (урок)")
    if copies:      # на диске — только копии строк журнала и только файлы их MANIFEST (ADR-057)
        for p in L.inputs_disk_problems(c.root, {r["inputs_sha256"] for r in c.log if L.SHA256_RE.match(r["inputs_sha256"])}):
            c.E("INPUTS", p)


def check_cost(c: Ctx):
    """Учёт затрат 01_BACKLOG/COST_LOG.csv (C19, ADR-057): та же проверка строки, что у cost_log.py add."""
    for p in CL.file_problems(c.root, {i["id"] for i in c.ideas}, c.today):
        c.E("COST", p)


def check_state(c: Ctx):
    g = c.g
    unk = g["rubric"]["unknown"]
    reported = set()
    for i in c.ideas:
        st = c.states[i["id"]]
        if i["id"] not in reported:
            for code, msg in st.errors:
                c.E(code, msg)
            reported.add(i["id"])
        folder = L.idea_folder(c.root, g, i)
        rel = folder.relative_to(c.root).as_posix()
        if not folder.is_dir():
            c.E("FOLDER", f"{i['id']}: нет папки {rel}")
            continue
        card = L.read_card(c.root, g, i)
        if card is None:
            c.E("CARD", f"{i['id']}: нет {rel}/00_CARD.md")
            continue
        for e in card.errors:
            c.E("CARD", f"{i['id']} 00_CARD.md: {e}")
        if st.state == "killed":       # закрытую сверяем только по разбору карточки: счёт и файлы правят после решения (V3)
            continue
        if any(i[x] for x in ("score_lo", "score_hi", "unknowns", "knockout")):
            diff = []
            for col, val in (("score_lo", card.score_lo), ("score_hi", card.score_hi)):
                if _f(i[col]) is None or abs(_f(i[col]) - val) > 0.05:
                    diff.append(f"{col} {i[col] or '—'}≠{val:g}")
            if _i(i["unknowns"]) != card.unknowns:
                diff.append(f"unknowns {i['unknowns'] or '—'}≠{card.unknowns}")
            if i["knockout"] != card.knockout:
                diff.append(f"knockout {i['knockout'] or '—'}≠{card.knockout}")
            if diff:
                c.E("SCORE", f"{i['id']}: IDEAS.csv ≠ 00_CARD.md ({'; '.join(diff)}) — python 07_SYSTEM/scripts/score.py --idea {i['id']}")
        elif st.passed >= 1:
            c.E("SCORE", f"{i['id']}: пройден G{st.passed}, а счёта в реестре нет")
        for key, v in [*card.knockouts.items(), *card.rubric.items()]:
            scored = v.upper() in ("PASS", "FAIL") if key in L.KO_KEYS else v != unk
            if scored and len(card.justify.get(key, "").strip()) < 8:
                c.E("JUSTIFY", f"{i['id']} 00_CARD.md: {key} = {v} без обоснования с источником")
        if i["type"] == "gray" and not (folder / "07_LEGAL_RISK.md").exists():
            c.E("LEGAL", f"{i['id']}: серая идея без 07_LEGAL_RISK.md (ADR-003)")
        for n in range(1, st.passed + 1):
            spec = L.gate_spec(g, n)
            req = [*spec.get("requires_files", []), *(spec.get("requires_files_gray", []) if i["type"] == "gray" else [])]
            for f in req:
                fs = L.file_state(c.root, g, i, f)
                if fs != "filled":
                    c.E("FILES", f"{i['id']}: пройден G{n}, а {f} {'нет' if fs == 'missing' else 'не заполнен (= шаблон)'}")
            if spec.get("requires_experiment") and not list(folder.glob("06_EXPERIMENTS/EXP-*.md")):
                c.E("EXPERIMENT", f"{i['id']}: пройден G{n}, а в 06_EXPERIMENTS/ нет EXP-*.md")
        for p in sorted(folder.glob("06_EXPERIMENTS/EXP-*.md")):
            probs = L.experiment_problems(p, L.experiment_budget_max(g))
            if probs:
                c.E("EXPERIMENT", f"{i['id']}/{p.name}: протокол неполный — {', '.join(probs)}")
        if i["rev"] != str(st.rev):
            c.E("REV", f"{i['id']}: rev в IDEAS.csv = {i['rev']}, по журналу {st.rev} (каждый Pivot = rev+1)")
        if st.state == "active":
            if st.passed >= 1:
                ok = L.gate_spec(g, st.passed).get("knockout_allowed", [])
                if i["knockout"] and i["knockout"] not in ok:
                    c.E("KNOCKOUT", f"{i['id']}: нокауты {i['knockout']} после G{st.passed} (допустимо {' / '.join(ok)}) — запишите Hold или Kill")
            elif i["knockout"] == "FAIL":
                c.W("KNOCKOUT", f"{i['id']}: нокаут FAIL во входящих — на G1 это Kill или Hold")
            w = st.working
            tb = L.gate_spec(g, w).get("timebox_days") if w and w >= 2 else None
            if tb and L.valid_date(st.since):
                due = (dt.date.fromisoformat(st.since) + dt.timedelta(days=int(tb))).isoformat()
                if due < c.today:
                    c.W("TIMEBOX", f"{i['id']}: G{w} идёт с {st.since}, срок {tb} дн. истёк {due} — решение или Inconclusive")
        if st.state == "hold":         # пауза при нокауте, для которого GATES.yaml велит только Kill (on_fail, V19)
            only_kill = [k for k in L.KO_KEYS if card.knockouts.get(k, "").upper() == "FAIL"
                         and "Hold" not in g["knockouts"][k]["on_fail"]]
            if only_kill:
                c.E("KNOCKOUT", f"{i['id']}: на паузе, а {', '.join(only_kill)} = FAIL — по on_fail в GATES.yaml это Kill, не Hold")
        if st.state == "hold" and st.hold_review_by and st.hold_review_by < c.today:
            c.E("HOLD_OVERDUE", f"{i['id']}: пауза до {st.hold_review_by} истекла — Resume, Hold с новой датой или Kill")


def check_wip(c: Ctx):
    counts = L.wip_counts(c.states, c.g)
    for name, (lim, _) in L.wip_groups(c.g).items():
        if len(counts[name]) > lim:
            c.E("WIP", f"{name}: {len(counts[name])} активных при лимите {lim} ({', '.join(sorted(counts[name]))}) — Kill или Hold лишних")


def check_folders(c: Ctx):
    d = c.root / c.g["registry"]["ideas_dir"]
    known = {(i["id"], i["slug"]) for i in c.ideas}
    if not d.is_dir():
        c.E("FOLDER", f"нет папки {d}")
        return
    for child in sorted(d.iterdir()):
        m = L.FOLDER_RE.match(child.name)
        if child.is_dir() and m and (f"IDEA-{m.group(1)}", m.group(2)) not in known:
            c.E("ORPHAN", f"папка {child.name} без строки в IDEAS.csv — сбой new_idea.py? (new_idea.py --adopt или удалить после проверки)")


def check_views(c: Ctx):
    try:
        rendered = L.render_views(c.root, c.g, c.ideas, c.log, c.states)
    except L.RegistryError as e:
        c.E("VIEWS", str(e))
        return
    for path, text in rendered.items():
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            c.E("VIEWS", f"{path.relative_to(c.root).as_posix()} устарел или правлен руками — validate.py --write-views")


def check_memory(c: Ctx):
    reg = c.g["registry"]
    p = c.root / reg["memory_file"]
    if not p.exists():
        c.W("MEMORY", f"нет {reg['memory_file']}")
        return
    data = p.read_bytes()
    lines = len(data.decode("utf-8", "replace").splitlines())
    if lines > int(reg["memory_max_lines"]) or len(data) > int(reg["memory_max_bytes"]):
        c.E("MEMORY", f"{reg['memory_file']}: {lines} строк / {len(data)} байт > {reg['memory_max_lines']} / {reg['memory_max_bytes']} — детали в 07_SYSTEM/memory/")


def check_opportunity_radar(c: Ctx):
    """Раунды до G0: протокол в Git, обезличенные факты и воспроизводимый candidates.csv (ADR-042)."""
    checked = O.validate_all(c.root, c.today, require_git=True)
    for message in checked.errors:
        c.E("OPPORTUNITY", message)
    for message in checked.warnings:
        c.W("OPPORTUNITY", message)


NAMES_DEFAULT = "03_RESEARCH/CLAUDE_ARCHIVE/_sources/private_names.txt"
NAME_EXT = (".md", ".csv", ".py", ".yaml", ".yml", ".txt", ".json")


def _git(root: Path, *args: str, stdin: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(root), *args], input=stdin, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=120)


def _z(out: str) -> list[str]:
    return [x for x in out.split("\0") if x]


def check_git(c: Ctx):
    """Что git на самом деле хранит (E-895, ADR-013, ADR-034). Только если корень проекта — корень git-репозитория:
    самотест и мутационная проверка работают во временных папках, а над ними может оказаться чужой репозиторий."""
    skip = "проверки GIT_IGNORED / FORCE_ADDED / PRIVATE_* / APPEND_ONLY пропущены"
    if not (c.root / ".git").exists():
        c.W("GIT", f"корень проекта — не корень git-репозитория: {skip}")
        return
    try:
        top = _git(c.root, "rev-parse", "--show-toplevel")
    except (OSError, subprocess.SubprocessError) as e:
        c.W("GIT", f"git не запустился ({type(e).__name__}): {skip}")
        return
    if top.returncode != 0 or Path(top.stdout.strip()).resolve() != c.root.resolve():
        c.W("GIT", f"git rev-parse --show-toplevel ≠ корень проекта: {skip}")
        return
    reg = c.g["registry"]
    paths = {reg["ideas_csv"], reg["gate_log_csv"], L.GATES_REL, reg["memory_file"],
             *reg.get("views", []), *reg.get("generated_blocks", [])}
    for r in c.log:
        paths |= {p.strip().replace("\\", "/") for p in r["evidence"].split(";") if p.strip()}
        if L.SHA256_RE.match(r["inputs_sha256"]):          # копия входов строки v2 — тоже источник истины (ADR-057)
            paths |= set(L.inputs_paths(c.root, r["inputs_sha256"]))
    if (c.root / CL.COST_REL).is_file():
        paths.add(CL.COST_REL)
    check_append_only(c)
    ig = _git(c.root, "check-ignore", "-z", "--stdin", stdin="\0".join(sorted(paths)) + "\0")
    if ig.returncode not in (0, 1):
        c.W("GIT", f"git check-ignore: {ig.stderr.strip()[:200]}")
    for p in sorted(_z(ig.stdout)):
        c.E("GIT_IGNORED", f"{p}: скрыт .gitignore — git его не хранит; нужна строка «!{p}» в .gitignore (E-895)")
    for p in sorted(_z(_git(c.root, "ls-files", "-z", "-ci", "--exclude-standard").stdout)):
        c.W("FORCE_ADDED", f"{p}: в git, но подходит под правило .gitignore — нужна строка «!{p}», "
                           "иначе следующая версия файла молча не попадёт в git (E-895)")
    priv = [d.rstrip("/") for d in reg.get("private_dirs", [])]
    leaked = _z(_git(c.root, "ls-files", "-z", "--", *priv).stdout) if priv else []
    if leaked:
        c.E("PRIVATE_TRACKED", f"в git {len(leaked)} файл(ов) из приватных папок: {', '.join(leaked[:5])}"
                               f"{' …' if len(leaked) > 5 else ''} — git rm --cached (ADR-013)")
    check_private_names(c, reg)


def check_append_only(c: Ctx):
    """GATE_LOG.csv и COST_LOG.csv только дописываются (ADR-057). Рабочий репозиторий (есть PRIVATE_MARKER): версии
    из истории HEAD по первым родителям и рабочая копия — каждая дописывает последнюю принятую; правка, позже
    возвращённая, не в счёт, а неисправленная ловится и после коммита. Открытая копия: только HEAD против рабочей копии
    — правки текста при публикации законно меняют её старые строки."""
    walk = (c.root / L.PRIVATE_MARKER).is_file()
    for rel in (c.g["registry"]["gate_log_csv"], CL.COST_REL):
        p = c.root / rel
        vers = L.git_versions(c.root, rel)
        if vers is None:
            c.W("APPEND_ONLY", f"{rel}: git log не отработал (нет коммитов?) — дописывание не проверено")
            continue
        if not vers:
            if p.is_file():
                c.W("APPEND_ONLY", f"{rel}: файла нет в истории git — сверять не с чем; проверка начнётся после коммита")
            continue
        work = p.read_bytes() if p.is_file() else None
        _, broken = L.append_walk([(s[:7], L.csv_rows(b)) for s, b in (vers if walk else vers[-1:])]
                                  + [("рабочая копия", L.csv_rows(work))])
        if broken:
            ok_at, bad_at, i, cols = broken
            what = f"изменены поля {', '.join(cols)}" if cols else "записи нет"
            c.E("APPEND_ONLY", f"{rel}: запись №{i + 1} (строка {i + 2}) в версии «{bad_at}» не та, что в принятой «{ok_at}»: "
                               f"{what}. Файл только дописывается: верните прежнее значение, исправление — новой строкой")


def check_private_names(c: Ctx, reg: dict):
    """Имена из локального списка (вне git) и фамилия из git config в отслеживаемых файлах. Имя не печатается никогда."""
    rel = reg.get("private_names_file") or NAMES_DEFAULT
    lst = c.root / rel
    names: list[tuple[str, str]] = []
    if lst.is_file():
        for i, line in enumerate(lst.read_text(encoding="utf-8").splitlines(), 1):
            s = line.strip()
            if s and not s.startswith("#"):
                names.append((f"имя №{i} списка", s))
    else:
        c.W("PRIVATE_NAME", f"нет списка имён {rel} (вне git): проверяется только фамилия из git config user.name")
    who = _git(c.root, "config", "user.name").stdout.split()
    if who and len(who[-1]) >= 3:
        names.append(("фамилия из git config user.name", who[-1]))
    tracked = _z(_git(c.root, "ls-files", "-z").stdout)
    if rel in tracked:
        c.E("PRIVATE_NAME", f"{rel}: список имён в git — сам список личные данные: git rm --cached, папка должна быть в .gitignore")
    if not names:
        return
    # ADR-048: полные имена из отслеживаемого AUTHORS публичны по решению самих людей — только в README*.md корня
    authors = []
    if "AUTHORS" in tracked and (c.root / "AUTHORS").is_file():
        authors = [s.strip() for s in (c.root / "AUTHORS").read_text(encoding="utf-8", errors="replace").splitlines()
                   if s.strip() and not s.strip().startswith("#")]
    rx = re.compile("|".join(f"(?P<n{j}>(?<!\\w){re.escape(nm)}(?!\\w))" for j, (_, nm) in enumerate(names)), re.I)
    for p in tracked:
        if p == rel or not p.lower().endswith(NAME_EXT):
            continue
        try:
            text = (c.root / p).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if authors and "/" not in p and p.startswith("README") and p.endswith(".md"):
            for a in authors:  # пробелы той же длины: номера строк находок не сдвигаются
                text = text.replace(a, " " * len(a))
        hits = [f"{p}:{text.count(chr(10), 0, m.start()) + 1} — {names[int(m.lastgroup[1:])][0]}" for m in rx.finditer(text)]
        if hits:
            c.E("PRIVATE_NAME", "; ".join(hits[:10]) + (f"; … ещё {len(hits) - 10}" if len(hits) > 10 else ""))


def run_checks(root: Path, today: str | None = None, views: bool = True) -> Ctx:
    c = Ctx(root, today or L.today_iso())
    try:
        c.g = L.load_gates(c.root)
    except Exception as e:  # noqa: BLE001
        c.E("POLICY", f"{L.GATES_REL}: {e}")
        return c
    check_policy(c)
    if c.errors:
        return c
    reg = c.g["registry"]
    loaded = True
    for attr, rel, cols in (("ideas", reg["ideas_csv"], L.IDEA_COLS), ("log", reg["gate_log_csv"], L.LOG_COLS)):
        try:
            setattr(c, attr, L.read_csv(c.root / rel, cols))
        except L.RegistryError as e:
            c.E("SCHEMA", str(e))
            loaded = False
    if not loaded:
        return c
    try:
        c.states = L.project(c.ideas, c.log, c.g)
    except Exception as e:  # noqa: BLE001 — валидатор обязан дойти до VERDICT, а не упасть
        c.E("INTERNAL", f"project: {type(e).__name__}: {e}")
        return c
    c.loaded = True
    for name in ("check_ideas", "check_log", "check_cost", "check_state", "check_wip", "check_folders",
                 *(("check_views",) if views else ()), "check_memory", "check_opportunity_radar", "check_git"):
        try:
            globals()[name](c)
        except Exception as e:  # noqa: BLE001
            c.E("INTERNAL", f"{name}: {type(e).__name__}: {e} — проверка упала: мусор в данных или дефект validate.py")
    return c


def regressions(root: Path, today: str | None, before: set) -> tuple[list, Ctx]:
    """Постусловие писателя: какие ошибки появились после записи (before — set(run_checks(...).errors) до неё)."""
    after = run_checks(root, today)
    return [e for e in after.errors if e not in before], after


def report(c: Ctx, quiet: bool = False) -> int:
    if not quiet and c.loaded:
        st = list(c.states.values())
        cnt = {s: sum(1 for x in st if x.state == s) for s in ("active", "hold", "launched", "killed")}
        print(f"идей: {len(c.ideas)} (активных {cnt['active']}, пауза {cnt['hold']}, запущено {cnt['launched']}, "
              f"закрыто {cnt['killed']}); записей журнала: {len(c.log)}")
        counts = L.wip_counts(c.states, c.g)
        print("WIP: " + " · ".join(f"{n} {len(counts[n])}/{lim}" for n, (lim, _) in L.wip_groups(c.g).items()))
    for code, msg in c.errors:
        print(f"ERROR [{code}] {msg}")
    if not quiet:
        for code, msg in c.warns:
            print(f"WARN  [{code}] {msg}")
    if c.errors:
        codes: dict[str, int] = {}
        for code, _ in c.errors:
            codes[code] = codes.get(code, 0) + 1
        print("VERDICT: FAIL (" + ", ".join(f"{k}×{v}" for k, v in sorted(codes.items())) + ")")
        return 1
    print("VERDICT: OK")
    return 0


def main(argv=None) -> int:
    L.setup_stdout()
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", default=str(L.REPO))
    ap.add_argument("--today", help="YYYY-MM-DD (для тестов; по умолчанию сегодня)")
    ap.add_argument("--write-views", action="store_true", help="перегенерировать виды перед проверкой")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)
    root = Path(a.root)
    if a.write_views:
        try:
            repo = L.Repo(root)
            with L.RegistryLock(root, repo.gates):
                for p in L.write_views(root, repo.gates, repo.ideas, repo.log, repo.states()):
                    print(f"обновлён вид: {p.relative_to(root).as_posix()}")
        except L.RegistryError as e:
            print(f"ERROR [VIEWS] не удалось перегенерировать виды: {e}")
    return report(run_checks(root, a.today), a.quiet)


if __name__ == "__main__":
    raise SystemExit(main())
