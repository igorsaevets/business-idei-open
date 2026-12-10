#!/usr/bin/env python3
"""ideas_lib.py — общая логика реестра идей Business_Idei (ADR-009).

Правила: 00_META/GATES.yaml. Данные: 01_BACKLOG/IDEAS.csv (кто такая идея и что дальше) и
01_BACKLOG/GATE_LOG.csv (журнал решений, только дописывается). Текущий гейт и состояние идеи
нигде не хранятся — их вычисляет project() из журнала. IDEAS.md и PIPELINE.md генерирует
render_views(). Зависимости: stdlib + PyYAML. Пишут через этот модуль: new_idea.py, score.py,
gate.py, validate.py --write-views.
"""
from __future__ import annotations

import calendar
import csv
import datetime as dt
import hashlib
import io
import math
import os
import re
import statistics
import subprocess
import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

try:
    import yaml  # PyYAML
except ImportError:  # pragma: no cover
    yaml = None

REPO = Path(__file__).resolve().parents[2]
GATES_REL = "00_META/GATES.yaml"

IDEA_COLS = ["id", "slug", "title", "type", "lane", "source", "created", "owner", "rev",
             "parent", "score_lo", "score_hi", "unknowns", "knockout", "next_action", "notes"]
LOG_V2_COLS = ["decided_by", "inputs_sha256", "p_order", "p_by"]   # журнал v2 (ADR-055): кто решил, снимок входов, прогноз
LOG_COLS = ["date", "id", "rev", "gate", "outcome", "route", "k", "n", "score_lo", "score_hi",
            "unknowns", "knockout", "reviewer", "evidence", "review_by", "rollback_to", "note", *LOG_V2_COLS]
INPUTS_REL = "01_BACKLOG/DECISION_INPUTS"     # копии входов решения: <первые 16 знаков inputs_sha256>/MANIFEST.sha256 + файлы
INPUTS_MANIFEST = "MANIFEST.sha256"
INPUTS_MAX_BYTES = 5_000_000                  # входы одного решения; больше — доказательство не того размера (сводка, не выгрузка)
FORECAST_DAYS = 180                           # срок прогноза по умолчанию (gate.py --p-by)
FORECAST_MAX_DAYS = 730                       # срок дальше — прогноз годами не получит исхода (ADR-056)
EVENT_ROUTES = {("G3", "paid"), ("G4", "payments"), ("G4", "po")}   # событие прогноза: деньги или подпись (D5)
PRIVATE_MARKER = "07_SYSTEM/public_copy/MANIFEST.yaml"   # есть только в рабочем репозитории: открытая копия его не несёт
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
KO_KEYS = ["K1", "K2", "K3", "K4", "K5"]
KO_VALUES = ("PASS", "OPEN", "FAIL")
EXP_KEYS = ["registered_at", "hypothesis", "segment", "channel", "denominator",
            "primary_metric", "decision_date", "budget_usd", "prior_attempts"]
PLACEHOLDERS = {"", "?", "tbd", "—", "-", "...", "…", "yyyy-mm-dd"}
HYP_FILE = "01_HYPOTHESIS.md"
HYP_KEYS = ("buyers_needed", "segment_size", "target_price_usd")   # числа гипотезы XYZ (ADR-034)
TABLE_SEMANTIC = ("date", "in_segment", "price_usd", "offers")      # колонки, которые читает table_problems

ID_RE = re.compile(r"^IDEA-(\d{3,})$")
FOLDER_RE = re.compile(r"^IDEA-(\d{3,})(?:-(.+))?$")
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
REVIEWER_RE = re.compile(r"^(owner|agent:[A-Za-z0-9._-]+)$")
ROW_RE = re.compile(r"^\s*\|(.+)\|\s*$")
KV_RE = re.compile(r"^\s*[-*]?\s*`?([a-z_]+)`?\s*:\s*(.*?)\s*$")
GEN_BEGIN = "<!-- BEGIN GENERATED"
GEN_END = "<!-- END GENERATED -->"


class RegistryError(Exception):
    pass


def setup_stdout():
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


# ---------------------------------------------------------------- policy
def load_gates(root: Path) -> dict:
    if yaml is None:
        raise RegistryError("нет PyYAML (import yaml) — без него правила гейтов не прочитать")
    return yaml.safe_load((Path(root) / GATES_REL).read_text(encoding="utf-8"))


def gate_num(g: str) -> int:
    if not (isinstance(g, str) and re.fullmatch(r"G[0-6]", g)):
        raise ValueError(f"гейт {g!r}: нужно G0…G6")
    return int(g[1])


def gate_spec(gates: dict, n: int) -> dict:
    return gates["gates"].get(f"G{n}", {})


VERSIONED = ("knockout_allowed", "routes")   # что из гейта хранит history (ADR-039)


def rules_on(gates: dict, date: str) -> tuple[int | None, dict]:
    """Версия порогов в день решения (ADR-039): (номер, {"G1": {...}, ...}). С effective_from — текущие gates;
    раньше — запись history, в окно from…until которой попадает дата; ни то ни другое — (None, {})."""
    if str(date) >= str(gates.get("effective_from") or ""):
        return int(gates["version"]), gates["gates"]
    for h in gates.get("history") or []:
        if str(h["from"]) <= str(date) <= str(h["until"]):
            return int(h["version"]), h["gates"]
    return None, {}


def gate_spec_on(gates: dict, n: int, date: str) -> tuple[int | None, dict]:
    """Гейт для решения от date: knockout_allowed и routes — из версии на эту дату, остальное — текущее."""
    ver, gs = rules_on(gates, date)
    spec = dict(gate_spec(gates, n))
    if ver is not None and gs is not gates["gates"]:
        spec.update({k: gs.get(f"G{n}", {}).get(k, []) for k in VERSIONED})
    return ver, spec


def criteria(gates: dict) -> list[dict]:
    return gates["rubric"]["criteria"]


def wip_groups(gates: dict) -> dict[str, tuple[int, set[int]]]:
    return {name: (int(spec["limit"]), {gate_num(g) for g in spec["passed"]})
            for name, spec in gates["wip"].items()}


def group_of(passed: int, gates: dict) -> str | None:
    for name, (_, ps) in wip_groups(gates).items():
        if passed in ps:
            return name
    return None


# ---------------------------------------------------------------- CSV
def read_csv(path: Path, cols: list[str]) -> list[dict]:
    if not path.exists():
        raise RegistryError(f"нет файла {path}")
    text = path.read_text(encoding="utf-8-sig")
    rdr = csv.DictReader(io.StringIO(text))
    if rdr.fieldnames != cols:
        old = rdr.fieldnames and len(rdr.fieldnames) < len(cols) and rdr.fieldnames == cols[:len(rdr.fieldnames)]
        raise RegistryError(f"{path.name}: колонки {rdr.fieldnames} ≠ {cols} " + (
            f"(старый формат: нет колонок {', '.join(cols[len(rdr.fieldnames):])} — журнал v2, ADR-055; "
            "старые строки получают пустые значения в новых колонках, сами строки не меняются)" if old else
            "(Excel с русской локалью сохраняет через «;» — правьте скриптами)"))
    rows = []
    for r in rdr:
        if None in r:
            raise RegistryError(f"{path.name}:{rdr.line_num}: лишние значения в строке")
        row = {k: (v or "").strip() for k, v in r.items()}
        row["_line"] = rdr.line_num
        rows.append(row)
    return rows


def retry(fn, tries: int = 8):
    """Windows: антивирус или индексатор держат только что записанный файл долю секунды — повторить (до ~3,5 с)."""
    for i in range(tries):
        try:
            return fn()
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(min(0.05 * 2 ** i, 1.0))


def atomic_write(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    retry(lambda: tmp.write_text(text, encoding="utf-8", newline="\n"))
    try:
        retry(lambda: os.replace(tmp, path))
    except PermissionError as e:
        tmp.unlink(missing_ok=True)
        raise RegistryError(f"не могу заменить {path}: файл открыт другой программой (Excel?) — {e}")


def write_csv(path: Path, cols: list[str], rows: list[dict]):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=cols, lineterminator="\n", extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow({c: r.get(c, "") for c in cols})
    atomic_write(path, buf.getvalue())


class RegistryLock:
    """Один писатель за раз (opencode и Claude Code могут работать одновременно)."""

    def __init__(self, root: Path, gates: dict):
        self.path = Path(root) / "01_BACKLOG" / ".registry.lock"
        self.stale_s = float(gates["registry"].get("lock_stale_minutes", 10)) * 60

    def __enter__(self):
        for _ in range(2):
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                try:
                    age = time.time() - self.path.stat().st_mtime
                except FileNotFoundError:      # другой процесс снял замок между open и stat
                    continue
                if age > self.stale_s:
                    print(f"WARN: снимаю зависший замок {self.path} ({age / 60:.0f} мин)")
                    self.path.unlink(missing_ok=True)
                    continue
                raise RegistryError(f"реестр занят другим процессом ({self.path}); повторите через минуту")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(f"{os.getpid()} {dt.datetime.now().isoformat(timespec='seconds')}\n")
            return self
        raise RegistryError(f"не удалось взять замок {self.path}")

    def __exit__(self, *exc):
        self.path.unlink(missing_ok=True)


# ---------------------------------------------------------------- IDs
def id_num(iid: str) -> int | None:
    m = ID_RE.match(iid or "")
    return int(m.group(1)) if m else None


def fmt_id(n: int, gates: dict) -> str:
    reg = gates["registry"]
    return f"{reg['id_prefix']}{n:0{int(reg['id_width'])}d}"


def used_id_numbers(root: Path, gates: dict, ideas: list[dict], log: list[dict]) -> set[int]:
    """Все когда-либо занятые номера: реестр, журнал, папки идей и старый архив."""
    nums = {n for n in (id_num(r["id"]) for r in [*ideas, *log]) if n is not None}
    reg = gates["registry"]
    for d in [reg["ideas_dir"], *reg.get("legacy_dirs", [])]:
        p = Path(root) / d
        if p.is_dir():
            for child in p.iterdir():
                m = FOLDER_RE.match(child.name)
                if m and child.is_dir():
                    nums.add(int(m.group(1)))
    return nums


def next_id_number(root: Path, gates: dict, ideas: list[dict], log: list[dict]) -> int:
    floor = int(gates["registry"].get("id_floor", 0))
    return max(used_id_numbers(root, gates, ideas, log) | {floor}) + 1


def idea_folder(root: Path, gates: dict, idea: dict) -> Path:
    return Path(root) / gates["registry"]["ideas_dir"] / f"{idea['id']}-{idea['slug']}"


# ---------------------------------------------------------------- statistics
def wilson(k: int, n: int, z: float = 1.959964) -> tuple[float, float]:
    """95% интервал Уилсона для доли k/n."""
    if n <= 0:
        return 0.0, 1.0
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


def min_k_for(n: int, lb_min: float, z: float = 1.959964) -> int | None:
    for k in range(n + 1):
        if wilson(k, n, z)[0] >= lb_min:
            return k
    return None


# ---------------------------------------------------------------- templates & card
def knockout_table_md(gates: dict) -> str:
    return "\n".join(f"| {k} | {spec['name']} | OPEN |  |" for k, spec in gates["knockouts"].items())


def rubric_table_md(gates: dict) -> str:
    return "\n".join(f"| {c['key']} | {c['label']} ({c['weight']}%) | ? |  |" for c in criteria(gates))


def idea_ctx(idea: dict, gates: dict) -> dict[str, str]:
    return {"ID": idea["id"], "SLUG": idea["slug"], "TITLE": idea["title"], "TYPE": idea["type"],
            "LANE": idea["lane"], "SOURCE": idea["source"], "DATE": idea["created"],
            "KNOCKOUT_TABLE": knockout_table_md(gates), "RUBRIC_TABLE": rubric_table_md(gates)}


def render_template(text: str, ctx: dict[str, str]) -> str:
    for k, v in ctx.items():
        text = text.replace("{{" + k + "}}", v)
    return text


def _norm(text: str) -> str:
    return "\n".join(line.rstrip() for line in text.replace("\r\n", "\n").split("\n")).strip()


def instantiate(root: Path, gates: dict, idea: dict, rel_files: list[str]) -> list[str]:
    """Скопировать файлы шаблона в папку идеи (только отсутствующие). Возвращает созданные."""
    tdir = Path(root) / gates["registry"]["template_dir"]
    folder = idea_folder(root, gates, idea)
    ctx = idea_ctx(idea, gates)
    made = []
    for rel in rel_files:
        dst = folder / rel
        if dst.exists():
            continue
        src = tdir / rel
        if not src.exists():
            raise RegistryError(f"в шаблоне нет {src}")
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(render_template(src.read_text(encoding="utf-8"), ctx), encoding="utf-8", newline="\n")
        made.append(rel)
    return made


def file_state(root: Path, gates: dict, idea: dict, rel: str) -> str:
    """missing | template (не заполнен) | filled."""
    path = idea_folder(root, gates, idea) / rel
    if not path.exists():
        return "missing"
    src = Path(root) / gates["registry"]["template_dir"] / rel
    if not src.exists():
        return "filled"
    tpl = render_template(src.read_text(encoding="utf-8"), idea_ctx(idea, gates))
    return "template" if _norm(path.read_text(encoding="utf-8")) == _norm(tpl) else "filled"


@dataclass
class Card:
    knockouts: dict = field(default_factory=dict)
    rubric: dict = field(default_factory=dict)
    justify: dict = field(default_factory=dict)
    errors: list = field(default_factory=list)
    knockout: str = "OPEN"
    score_lo: float = 0.0
    score_hi: float = 100.0
    unknowns: int = 0


def parse_card(text: str, gates: dict) -> Card:
    card = Card()
    keys = {c["key"] for c in criteria(gates)}
    for line in text.splitlines():
        m = ROW_RE.match(line)
        if not m:
            continue
        cells = [c.strip() for c in m.group(1).split("|")]
        if len(cells) < 3:
            continue
        key = cells[0].strip("`* ")
        if key not in KO_KEYS and key not in keys:
            continue
        target = card.knockouts if key in KO_KEYS else card.rubric
        if key in target:
            card.errors.append(f"строка {key} встречается дважды")
            continue
        target[key] = cells[2].strip("`* ")
        card.justify[key] = cells[3] if len(cells) > 3 else ""
    vals = []
    for k in KO_KEYS:
        v = card.knockouts.get(k)
        if v is None:
            card.errors.append(f"нет строки нокаута {k}")
            v = "OPEN"
        elif v.upper() not in KO_VALUES:
            card.errors.append(f"{k}={v!r}: нужно PASS / OPEN / FAIL")
            v = "OPEN"
        vals.append(v.upper())
    card.knockout = "FAIL" if "FAIL" in vals else ("OPEN" if "OPEN" in vals else "PASS")
    mx = int(gates["rubric"]["scale_max"])
    unk = gates["rubric"]["unknown"]
    lo = hi = 0
    for c in criteria(gates):
        v = card.rubric.get(c["key"])
        w = int(c["weight"])
        if v is None:
            card.errors.append(f"нет строки рубрики {c['key']}")
        elif v != unk and not (re.fullmatch(r"\d{1,2}", v) and int(v) <= mx):
            card.errors.append(f"{c['key']}={v!r}: нужно целое 0–{mx} или «{unk}»")
        if v is not None and v != unk and re.fullmatch(r"\d{1,2}", v) and int(v) <= mx:
            lo += w * int(v)
            hi += w * int(v)
        else:
            card.unknowns += 1
            hi += w * mx
    card.score_lo = round(lo / mx, 1)
    card.score_hi = round(hi / mx, 1)
    return card


def read_card(root: Path, gates: dict, idea: dict) -> Card | None:
    p = idea_folder(root, gates, idea) / "00_CARD.md"
    if not p.exists():
        return None
    return parse_card(p.read_text(encoding="utf-8"), gates)


def apply_card(idea: dict, card: Card):
    idea["score_lo"] = f"{card.score_lo:g}"
    idea["score_hi"] = f"{card.score_hi:g}"
    idea["unknowns"] = str(card.unknowns)
    idea["knockout"] = card.knockout


def parse_kv(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        m = KV_RE.match(line)
        if m and m.group(1) not in out:
            out[m.group(1)] = m.group(2)
    return out


def num_value(s: str) -> float | None:
    """Число из значения ключа гипотезы: первое слово без `$` и `,`, дальше — только единица без цифр
    («$1,300 за дверь» → 1300). «2 doors x $650» → None: какое из чисел цена, скрипт не угадывает (V5). ≤ 0 — None."""
    words = (s or "").split()
    if not words or any(ch.isdigit() for ch in "".join(words[1:])):
        return None
    return num_cell(words[0])


def num_cell(s: str) -> float | None:
    """Число ячейки таблицы: всё значение — одно число (`$` и `,` можно); «2 doors x $650», «~100» → None (V5)."""
    try:
        x = float((s or "").strip().replace("$", "").replace(",", ""))
    except ValueError:
        return None
    return x if math.isfinite(x) and x > 0 else None


LEGAL_WORDS = {"llc", "inc", "incorporated", "corp", "corporation", "co", "company", "ltd", "limited",
               "lp", "llp", "plc", "pc", "pllc", "the"}


def name_key(s: str) -> str:
    """Ключ названия покупателя или исполнителя: регистр, знаки и форма собственности не различают
    («ACME Hotels, Inc.» = «acme hotels»). Сеть под разными названиями точек — одно имя пишет человек (07_EVIDENCE/README.md)."""
    return " ".join(w for w in re.findall(r"\w+", (s or "").casefold()) if w not in LEGAL_WORDS)


def experiment_budget_max(gates: dict) -> float | None:
    """Потолок `budget_usd` протокола эксперимента — cost_usd_max гейта, которому нужен эксперимент (G4)."""
    caps = [float(s["cost_usd_max"]) for s in gates["gates"].values()
            if s.get("requires_experiment") and s.get("cost_usd_max") is not None]
    return min(caps) if caps else None


def experiment_problems(path: Path, budget_max: float | None = None) -> list[str]:
    kv = parse_kv(path.read_text(encoding="utf-8"))
    problems = [f"нет `{k}:`" for k in EXP_KEYS if kv.get(k, "").strip().lower() in PLACEHOLDERS]
    ra, dd = kv.get("registered_at", ""), kv.get("decision_date", "")
    if DATE_RE.match(ra) and DATE_RE.match(dd) and dd < ra:
        problems.append("decision_date раньше registered_at")
    raw = kv.get("budget_usd", "").strip()
    if budget_max is not None and raw.lower() not in PLACEHOLDERS:
        b = num_value(raw)
        if b is None or b > float(budget_max):
            problems.append(f"budget_usd {raw!r}: нужно число ≤ {float(budget_max):g} (cost_usd_max гейта, лимит владельца)")
    return problems


# ---------------------------------------------------------------- route thresholds (ADR-034): gate.py и validate.py
def pct(x: float) -> str:
    """Доля в процентах без лишних нулей: 0.005 → 0.5%, 0.2 → 20%, 0.16817 → 16.82%."""
    return f"{x * 100:.2f}".rstrip("0").rstrip(".") + "%"


def hypothesis_numbers(root: Path, gates: dict, idea: dict) -> dict[str, float]:
    """Числа гипотезы XYZ из 01_HYPOTHESIS.md: ПОСЛЕДНЕЕ заполненное значение каждого ключа.

    Не parse_kv: та берёт первое значение, а первое — заглушка «?» из шаблона; новая ревизия пишет числа ниже.
    Последнее заполненное значение не число («2 doors x $650») — ключа нет, а не прежнее число молча (V5)."""
    p = idea_folder(root, gates, idea) / HYP_FILE
    out: dict[str, float] = {}
    if not p.is_file():
        return out
    for line in p.read_text(encoding="utf-8").splitlines():
        m = KV_RE.match(line)
        if m and m.group(1) in HYP_KEYS and m.group(2).strip().lower() not in PLACEHOLDERS:
            x = num_value(m.group(2))
            if x is None:
                out.pop(m.group(1), None)
            else:
                out[m.group(1)] = x
    return out


def share_bar(rt: dict, nums: dict[str, float]) -> tuple[float, list[str]]:
    """Планка нижней границы Wilson: lb_min, а при lb_from_share — max(lb_min, X), X = buyers_needed / segment_size."""
    floor = float(rt["lb_min"])
    problems: list[str] = []
    if not rt.get("lb_from_share"):
        return floor, problems
    b, s = nums.get("buyers_needed"), nums.get("segment_size")
    if b is None or s is None:
        problems.append(f"в {HYP_FILE} нет чисел гипотезы buyers_needed и segment_size (XYZ, пишутся до первого теста): "
                        f"без них планку max({pct(floor)}, X) не посчитать")
        return floor, problems
    if b > s:
        problems.append(f"buyers_needed {b:g} > segment_size {s:g}: идее не хватит даже всего сегмента — Pivot или Kill, а не Go")
        return floor, problems
    return max(floor, b / s), problems


def months_before(d: dt.date, months: int) -> dt.date:
    y, m = divmod(d.year * 12 + d.month - 1 - months, 12)
    return dt.date(y, m + 1, min(d.day, calendar.monthrange(y, m + 1)[1]))


def criteria_min_problems(card: Card, rt: dict, gates: dict) -> list[str]:
    """Нижняя планка балла критерия рубрики (G2 desk: edge ≥ 4). «?» = 0: без счёта конкурентов Go нет."""
    unk = gates["rubric"]["unknown"]
    problems: list[str] = []
    for key, need in (rt.get("criteria_min") or {}).items():
        v = card.rubric.get(key, unk)
        got = int(v) if re.fullmatch(r"\d{1,2}", v or "") else 0
        if got < int(need):
            problems.append(f"{key} = {v} < {need} («{unk}» = 0) — {rt['text']}")
    return problems


def table_problems(root: Path, gates: dict, idea: dict, rt: dict, k: int | None, evidence: list[str], date: str) -> list[str]:
    """Маршрут по таблице-доказательству (публичные покупки): k пересчитывает скрипт по .csv, а не человек."""
    spec = rt["table"]
    cols = [str(c) for c in spec["columns"]]
    problems: list[str] = []
    csvs = [p for p in evidence if p.lower().endswith(".csv")]
    if len(csvs) > 1:
        problems.append(f"маршрут {rt['id']}: среди доказательств {len(csvs)} таблицы .csv ({', '.join(csvs)}) — "
                        "считается одна: сведите покупки в один файл (V5)")
        return problems
    path = Path(root) / csvs[0] if csvs else None
    if path is None or not path.is_file():
        problems.append(f"маршрут {rt['id']}: среди доказательств нет таблицы .csv с колонками {','.join(cols)} (07_EVIDENCE/README.md)")
        return problems
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    head = [c.strip() for c in rows[0]] if rows else []
    if head != cols:
        problems.append(f"{csvs[0]}: колонки {','.join(head) or '—'} — нужно ровно {','.join(cols)}")
        return problems
    d = dt.date.fromisoformat(date)
    start = months_before(d, int(spec["window_months"]))
    yes = {str(x).strip().lower() for x in spec["yes"]}
    counted: list[dict] = []
    skipped: Counter = Counter()
    seen: dict[tuple, dict] = {}       # ключ покупки → первая строка: пять копий одной покупки — одна покупка (V5)
    for line, raw in enumerate(rows[1:], start=2):
        if not any(c.strip() for c in raw):
            continue
        r = dict(zip(cols, (c.strip() for c in raw)), _line=line)
        if len(raw) != len(cols):
            skipped["не та длина строки"] += 1
        elif r["in_segment"].lower() not in yes:
            skipped["не наш сегмент"] += 1
        elif not valid_date(r["date"]):
            skipped["дата не настоящая"] += 1
        elif not start.isoformat() <= r["date"] <= d.isoformat():
            skipped[f"вне окна {spec['window_months']} мес. до решения"] += 1
        elif any(not r[c] for c in spec.get("required", [])):
            skipped["пусто в " + "/".join(spec["required"])] += 1
        elif num_cell(r["price_usd"]) is None:
            skipped["цена не одно число > 0"] += 1
        elif r["offers"] and not (re.fullmatch(r"[0-9]+", r["offers"]) and int(r["offers"]) >= 1):
            skipped["заявок не целое число ≥ 1"] += 1
        else:
            key = (r["date"], name_key(r["buyer"]), name_key(r["vendor"]), num_cell(r["price_usd"]))
            first = seen.setdefault(key, r)
            if first is r:
                counted.append(r)
                continue
            skipped["повтор покупки (та же дата, покупатель, исполнитель, цена)"] += 1
            if first["offers"] and r["offers"] and int(first["offers"]) != int(r["offers"]):
                problems.append(f"{csvs[0]}: строки {first['_line']} и {line} — одна покупка, а заявок {first['offers']} и "
                                f"{r['offers']}: сверьте с первоисточником")
    buyers = {name_key(r["buyer"]) for r in counted} - {""}
    if k != len(counted):
        why = "; ".join(f"{w}: {c}" for w, c in sorted(skipped.items())) or "все строки засчитаны"
        problems.append(f"k = {'—' if k is None else k}, а по таблице {csvs[0]} засчитано {len(counted)} покупок у "
                        f"{len(buyers)} разных покупателей (не засчитано — {why})")
    if "buyers_min" in spec and len(buyers) < int(spec["buyers_min"]):
        problems.append(f"разных покупателей {len(buyers)} < {spec['buyers_min']}: одно название в разном написании "
                        "и строки без покупателя новых покупателей не дают")
    target = hypothesis_numbers(root, gates, idea).get(spec["price_min_key"])
    if target is None:
        problems.append(f"в {HYP_FILE} нет {spec['price_min_key']}: медиану цены публичных покупок не с чем сравнить")
    elif counted:
        med = statistics.median(num_cell(r["price_usd"]) for r in counted)
        if med < target:
            problems.append(f"медиана цены {med:g} < {spec['price_min_key']} {target:g}: сегмент платит меньше нашей цены")
    known = [int(r["offers"]) for r in counted if r["offers"]]
    if len(known) < int(spec["offers_known_min"]):
        problems.append(f"число заявок известно у {len(known)} засчитанных покупок < {spec['offers_known_min']}: конкуренцию не оценить")
    elif statistics.median(known) > float(spec["offers_median_max"]):
        problems.append(f"медиана заявок {statistics.median(known):g} > {spec['offers_median_max']}: за эти покупки конкурируют")
    return problems


def route_problems(root: Path, gates: dict, idea: dict, rt: dict, k: int | None, n: int | None,
                   evidence: list[str], date: str) -> list[str]:
    """Порог маршрута-доли или маршрута-счёта. Одни правила для gate.py (до записи) и validate.py (по журналу)."""
    z = float(gates["stats"]["z"])
    problems: list[str] = []
    t = rt["type"]
    if t == "proportion":
        if k is None or n is None or not (0 <= k <= n):
            problems.append("маршрут-доля: нужны целые k и n, 0 ≤ k ≤ n")
            return problems
        if n < int(rt["min_n"]):
            problems.append(f"n = {n} < {rt['min_n']}")
        if k < int(rt.get("min_k", 0)):
            problems.append(f"k = {k} < {rt['min_k']}")
        bar, why = share_bar(rt, hypothesis_numbers(root, gates, idea) if rt.get("lb_from_share") else {})
        problems += why
        lb = wilson(k, n, z)[0]
        if lb < bar:
            need = min_k_for(n, bar, z)
            problems.append(f"{k}/{n}: нижняя граница Wilson {pct(lb)} < {pct(bar)} (при n={n} нужно k ≥ "
                            f"{need if need is not None else 'больше n'}); честный исход — Inconclusive или Kill")
    elif t == "count":
        if k is None or k < int(rt["min_count"]):
            problems.append(f"маршрут-счёт: k = {'—' if k is None else k} < {rt['min_count']}")
        if rt.get("need_n") and (n is None or (k is not None and n < k)):
            problems.append(f"маршрут {rt['id']}: нужен n — знаменатель протокола эксперимента, n ≥ k")
        if rt.get("table"):
            problems += table_problems(root, gates, idea, rt, k, evidence, date)
    return problems


# ---------------------------------------------------------------- projection
@dataclass
class IdeaState:
    id: str
    passed: int = 0
    state: str = "active"          # active | hold | killed | launched
    rev: int = 1
    since: str = ""                # с какой даты идёт работа над текущим гейтом
    hold_review_by: str = ""
    inconclusive: int = 0
    last_outcome: str = ""
    last_date: str = ""
    last_note: str = ""
    kill_gate: int = 0
    errors: list = field(default_factory=list)

    @property
    def working(self) -> int | None:
        return None if self.state in ("killed", "launched") or self.passed >= 6 else self.passed + 1


def project(ideas: list[dict], log: list[dict], gates: dict) -> dict[str, IdeaState]:
    states = {r["id"]: IdeaState(id=r["id"], since=r["created"], last_date=r["created"]) for r in ideas}
    max_inc = int(gates["rules"]["max_inconclusive_in_row"])
    for r in log:
        st = states.get(r["id"])
        if st is None:
            continue
        loc = f"GATE_LOG.csv:{r.get('_line', '?')}"
        out = r["outcome"]
        try:
            g = gate_num(r["gate"])
        except ValueError as e:
            st.errors.append(("SCHEMA", f"{loc}: {e}"))
            continue
        if st.state in ("killed", "launched"):
            st.errors.append(("FINAL", f"{loc}: {out} {r['gate']} после состояния {st.state}"))
            continue
        if g != st.passed + 1:
            st.errors.append(("GATE_ORDER", f"{loc}: {out} на {r['gate']}, а {st.id} работает над G{st.passed + 1}"))
            continue
        if r["rev"] != str(st.rev):
            st.errors.append(("REV", f"{loc}: rev={r['rev']!r}, а текущая ревизия гипотезы {st.rev}"))
        if st.state == "hold" and out not in ("Resume", "Kill", "Hold"):
            st.errors.append(("HOLD", f"{loc}: {out} во время паузы — сначала Resume"))
            continue
        if out == "Go":
            st.passed, st.inconclusive, st.since = g, 0, r["date"]
            if g == 6:
                st.state = "launched"
        elif out == "Inconclusive":
            st.inconclusive += 1
            if st.inconclusive > max_inc:
                st.errors.append(("INCONCLUSIVE", f"{loc}: {st.inconclusive}-й Inconclusive подряд на {r['gate']} "
                                                  f"(максимум {max_inc}: решите Go / Pivot / Kill / Hold)"))
        elif out == "Pivot":
            st.rev += 1
            st.inconclusive, st.since = 0, r["date"]
            if r["rollback_to"]:
                try:
                    j = gate_num(r["rollback_to"])
                except ValueError as e:
                    st.errors.append(("SCHEMA", f"{loc}: rollback_to: {e}"))
                    j = st.passed
                if j > st.passed:
                    st.errors.append(("GATE_ORDER", f"{loc}: rollback_to {r['rollback_to']} выше пройденного G{st.passed}"))
                else:
                    st.passed = j
        elif out == "Kill":
            st.state, st.kill_gate = "killed", g
        elif out == "Hold":
            st.state, st.hold_review_by = "hold", r["review_by"]
        elif out == "Resume":
            if st.state != "hold":
                st.errors.append(("HOLD", f"{loc}: Resume без Hold"))
            st.state, st.hold_review_by, st.since = "active", "", r["date"]
        else:
            st.errors.append(("SCHEMA", f"{loc}: исход {out!r} не из GATES.yaml"))
            continue
        st.last_outcome, st.last_date, st.last_note = out, r["date"], r["note"]
    return states


def wip_counts(states: dict[str, IdeaState], gates: dict) -> dict[str, list[str]]:
    counts = {name: [] for name in gates["wip"]}
    for st in states.values():
        if st.state == "active":
            grp = group_of(st.passed, gates)
            if grp:
                counts[grp].append(st.id)
    return counts


# ---------------------------------------------------------------- views
def md_cell(s: str) -> str:
    return (s or "").replace("|", "\\|").replace("\r", " ").replace("\n", " ").strip()


def fmt_score(idea: dict) -> str:
    lo, hi = idea.get("score_lo", ""), idea.get("score_hi", "")
    if not lo and not hi:
        return "—"
    return lo if lo == hi else f"{lo}–{hi}"


def _mid(idea: dict) -> float:
    try:
        return (float(idea["score_lo"]) + float(idea["score_hi"])) / 2
    except (TypeError, ValueError):
        return -1.0


def _card_link(gates: dict, idea: dict) -> str:
    return f"[{idea['id']}](../{gates['registry']['ideas_dir']}/{idea['id']}-{idea['slug']}/00_CARD.md)"


def render_ideas_md(gates: dict, ideas: list[dict], states: dict[str, IdeaState]) -> str:
    by = {s: [i for i in ideas if states[i["id"]].state == s] for s in ("active", "hold", "launched", "killed")}
    gname = lambda n: f"G{n} {gate_spec(gates, n).get('name', '')}".strip()
    L = ["# IDEAS — реестр идей (сгенерировано, руками не править)", "",
         "> Источник: `01_BACKLOG/IDEAS.csv` + журнал `01_BACKLOG/GATE_LOG.csv`; правила — `00_META/GATES.yaml` (ADR-009).",
         "> Обновить: `python 07_SYSTEM/scripts/validate.py --write-views`. Новая идея: `python 07_SYSTEM/scripts/new_idea.py --help`.",
         "> Счёт — диапазон «?» = 0 … «?» = 10 (`00_META/GATES.yaml` → rubric); `?` — сколько критериев без данных.",
         f"> Идей: {len(ideas)} · активных {len(by['active'])} · на паузе {len(by['hold'])} · "
         f"запущено {len(by['launched'])} · закрыто {len(by['killed'])}", "",
         "## Активные — по середине диапазона счёта", ""]
    act = sorted(by["active"], key=lambda i: (-_mid(i), i["id"]))
    if act:
        L += ["| ID | Идея | Lane | Type | Пройден | Работа над | Счёт | ? | Нокауты | Rev | Следующий шаг |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
        for i in act:
            st = states[i["id"]]
            L.append(f"| {_card_link(gates, i)} | {md_cell(i['title'])} | {i['lane']} | {i['type']} | G{st.passed} | "
                     f"{gname(st.working)} | {fmt_score(i)} | {i['unknowns'] or '—'} | {i['knockout'] or '—'} | "
                     f"{st.rev} | {md_cell(i['next_action'])} |")
    else:
        L.append("(нет)")
    L += ["", "## На паузе (Hold)", ""]
    if by["hold"]:
        L += ["| ID | Идея | Пройден | Пересмотр до | Причина |", "|---|---|---|---|---|"]
        for i in sorted(by["hold"], key=lambda i: (states[i["id"]].hold_review_by, i["id"])):
            st = states[i["id"]]
            L.append(f"| {_card_link(gates, i)} | {md_cell(i['title'])} | G{st.passed} | {st.hold_review_by} | {md_cell(st.last_note)} |")
    else:
        L.append("(нет)")
    L += ["", "## Запущены (G6 Go)", ""]
    if by["launched"]:
        L += ["| ID | Идея | Дата |", "|---|---|---|"]
        for i in sorted(by["launched"], key=lambda i: i["id"]):
            L.append(f"| {_card_link(gates, i)} | {md_cell(i['title'])} | {states[i['id']].last_date} |")
    else:
        L.append("(нет)")
    L += ["", "## Закрыты (Kill) — база уроков", ""]
    if by["killed"]:
        L += ["| ID | Идея | Убита на | Дата | Причина |", "|---|---|---|---|---|"]
        for i in sorted(by["killed"], key=lambda i: i["id"]):
            st = states[i["id"]]
            L.append(f"| {_card_link(gates, i)} | {md_cell(i['title'])} | G{st.kill_gate} | {st.last_date} | {md_cell(st.last_note)} |")
    else:
        L.append("(нет)")
    return "\n".join(L) + "\n"


def render_pipeline_md(gates: dict, ideas: list[dict], log: list[dict], states: dict[str, IdeaState]) -> str:
    counts = wip_counts(states, gates)
    groups = wip_groups(gates)
    title = {i["id"]: i["title"] for i in ideas}
    L = ["# PIPELINE — доска воронки (сгенерировано, руками не править)", "",
         "> Гейты, исходы, WIP и пороги — `00_META/GATES.yaml` (ADR-009). Решение по гейту: `python 07_SYSTEM/scripts/gate.py --help`.",
         "> Порядок: G1 Отбор → G2 Кабинет → G3 Разговоры → G4 Деньги → G5 Экономика → G6 Запуск. Пауза и закрытые идеи WIP не занимают.", "",
         "WIP: " + " · ".join(f"{name} {len(counts[name])}/{groups[name][0]}" for name in groups), ""]
    for n in range(1, 7):
        spec = gate_spec(gates, n)
        grp = group_of(n - 1, gates)
        head = f"## Работа над G{n} «{spec.get('name', '')}» — решает {spec.get('approver', '?')}, срок {spec.get('timebox_days', '?')} дн."
        head += f" · WIP {grp} {len(counts[grp])}/{groups[grp][0]}" if grp else " · без WIP-лимита"
        L += [head, ""]
        here = sorted((s for s in states.values() if s.state == "active" and s.working == n), key=lambda s: s.id)
        L += [f"- {s.id} {md_cell(title[s.id])} — с {s.since}" for s in here] or ["- (пусто)"]
        L.append("")
    holds = sorted((s for s in states.values() if s.state == "hold"), key=lambda s: s.id)
    L += ["## На паузе", ""] + ([f"- {s.id} {md_cell(title[s.id])} — пройден G{s.passed}, пересмотр до {s.hold_review_by}" for s in holds] or ["- (пусто)"])
    outs = ["Go", "Pivot", "Kill", "Inconclusive", "Hold"]
    L += ["", "## Решения по гейтам (наблюдение, а не план)", "",
          "| Гейт | " + " | ".join(outs) + " |", "|---|" + "---|" * len(outs)]
    for n in range(1, 7):
        row = [sum(1 for r in log if r["gate"] == f"G{n}" and r["outcome"] == o) for o in outs]
        L.append(f"| G{n} | " + " | ".join(str(x) for x in row) + " |")
    return "\n".join(L) + "\n"


def render_rubric_block(gates: dict) -> str:
    z = float(gates["stats"]["z"])
    L = [f"{GEN_BEGIN}: rubric — validate.py --write-views из 00_META/GATES.yaml; руками не править -->",
         f"### {gates['rubric']['name']} — веса и якоря", "",
         "| Ключ | Критерий | Вес, % | 10 = | 0 = |", "|---|---|---|---|---|"]
    L += [f"| {c['key']} | {c['label']} | {c['weight']} | {c['ten']} | {c['zero']} |" for c in criteria(gates)]
    L += ["", f"Сумма весов: {sum(int(c['weight']) for c in criteria(gates))}. Балл — целое 0–{gates['rubric']['scale_max']} "
              f"или «{gates['rubric']['unknown']}» (нет данных).", "",
          "### Нокауты (смысл — `00_META/OWNER_PROFILE.md`)", "",
          "| Код | Фильтр | При FAIL |", "|---|---|---|"]
    L += [f"| {k} | {v['name']} | {' / '.join(v['on_fail'])} |" for k, v in gates["knockouts"].items()]
    L += ["", "### Пороги гейтов", "", "| Гейт | Название | Решает | Срок, дн. | Нокауты | Маршруты к Go |", "|---|---|---|---|---|---|"]
    for n in range(1, 7):
        s = gate_spec(gates, n)
        routes = "; ".join(f"`{r['id']}`: {r['text']}" for r in s.get("routes", []))
        L.append(f"| G{n} | {s['name']} | {s['approver']} | {s['timebox_days']} | {' / '.join(s['knockout_allowed'])} | {routes} |")
    L += ["", "### Сколько «да» нужно для маршрутов-долей (Wilson 95%, считает скрипт)", "",
          "| Гейт · маршрут | Нижняя граница ≥ | n → минимум k |", "|---|---|---|"]
    for n in range(1, 7):
        for r in gate_spec(gates, n).get("routes", []):
            if r["type"] != "proportion":
                continue
            base, lb, mk = int(r["min_n"]), float(r["lb_min"]), int(r.get("min_k", 0))
            ns = [int(x) for x in (r.get("table_n") or [base, int(base * 1.5), base * 2, base * 3])]
            need = lambda x: max(mk, min_k_for(x, lb, z) if min_k_for(x, lb, z) is not None else x + 1)
            cells = ", ".join(f"n={x} → k≥{need(x)}" for x in ns)
            if r.get("lb_from_share"):
                bar = f"max({pct(lb)}, X), X = buyers_needed / segment_size из 01_HYPOTHESIS.md; k — при X ≤ {pct(lb)}"
            else:
                bar = pct(lb) + (f" и k ≥ {mk}" if mk else "")
            L.append(f"| G{n} · {r['id']} | {bar} | {cells} |")
    L.append(GEN_END)
    return "\n".join(L)


def replace_block(text: str, block: str) -> str:
    b, e = text.find(GEN_BEGIN), text.find(GEN_END)
    if b < 0 or e < b:
        raise RegistryError("нет маркеров BEGIN/END GENERATED")
    return text[:b] + block + text[e + len(GEN_END):]


def render_views(root: Path, gates: dict, ideas: list[dict], log: list[dict], states: dict[str, IdeaState]) -> dict[Path, str]:
    root = Path(root)
    out = {root / "01_BACKLOG/IDEAS.md": render_ideas_md(gates, ideas, states),
           root / "01_BACKLOG/PIPELINE.md": render_pipeline_md(gates, ideas, log, states)}
    block = render_rubric_block(gates)
    for rel in gates["registry"].get("generated_blocks", []):
        p = root / rel
        if p.exists():
            out[p] = replace_block(p.read_text(encoding="utf-8"), block)
    return out


def write_views(root: Path, gates: dict, ideas: list[dict], log: list[dict], states: dict[str, IdeaState]) -> list[Path]:
    changed = []
    for path, text in render_views(root, gates, ideas, log, states).items():
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            atomic_write(path, text)
            changed.append(path)
    return changed


# ---------------------------------------------------------------- repo facade
class Repo:
    def __init__(self, root: Path | str = REPO):
        self.root = Path(root)
        self.gates = load_gates(self.root)
        reg = self.gates["registry"]
        self.ideas_path = self.root / reg["ideas_csv"]
        self.log_path = self.root / reg["gate_log_csv"]
        self.ideas = read_csv(self.ideas_path, IDEA_COLS)
        self.log = read_csv(self.log_path, LOG_COLS)

    def idea(self, iid: str) -> dict:
        hits = [i for i in self.ideas if i["id"] == iid]
        if len(hits) != 1:
            raise RegistryError(f"{iid}: в реестре {len(hits)} строк(и) с этим ID")
        return hits[0]

    def states(self) -> dict[str, IdeaState]:
        return project(self.ideas, self.log, self.gates)

    def save(self):
        write_csv(self.ideas_path, IDEA_COLS, self.ideas)
        write_csv(self.log_path, LOG_COLS, self.log)
        return write_views(self.root, self.gates, self.ideas, self.log, self.states())


def today_iso() -> str:
    return dt.date.today().isoformat()


def valid_date(s: str) -> bool:
    """YYYY-MM-DD, и такая дата есть в календаре (2026-02-30 и 2026-13-45 — нет)."""
    if not DATE_RE.match(s or ""):
        return False
    try:
        dt.date.fromisoformat(s)
    except ValueError:
        return False
    return True


def one_line(s: str) -> str:
    """Название и источник — одной строкой: перевод строки ломает заголовок карточки."""
    return " ".join((s or "").split())


# ---------------------------------------------------------------- undo for writers
def snapshot(root: Path, gates: dict) -> dict[Path, bytes | None]:
    """Байты реестра, журнала и видов перед записью — чтобы писатель мог вернуть всё как было."""
    reg = gates["registry"]
    rels = [reg["ideas_csv"], reg["gate_log_csv"], *reg.get("views", []), *reg.get("generated_blocks", [])]
    out = {}
    for rel in rels:
        p = Path(root) / rel
        out[p] = p.read_bytes() if p.is_file() else None
    return out


def restore(snap: dict[Path, bytes | None], created: list[Path] = (), new_dirs: list[Path] = ()):
    """Откат записи: файлы реестра — к снимку, созданные файлы и папки — удалить."""
    for p, data in snap.items():
        if data is None:
            retry(lambda p=p: p.unlink(missing_ok=True))
        else:
            retry(lambda p=p, data=data: p.write_bytes(data))
    for p in created:
        if p.is_file():
            retry(p.unlink)
    for d in sorted(new_dirs, key=lambda x: -len(x.parts)):
        try:
            d.rmdir()               # только пустую: чужое не трогаем
        except OSError:
            pass


# ---------------------------------------------------------------- decision inputs (журнал v2, ADR-055)
def decision_inputs(root: Path, gates: dict, idea: dict, evidence: list[str]) -> list[str]:
    """Входы решения: карточка, гипотеза (если есть) и доказательства — пути от корня проекта, без повторов, по порядку."""
    folder = idea_folder(root, gates, idea).relative_to(Path(root)).as_posix()
    rels = [f"{folder}/00_CARD.md"]
    if (Path(root) / folder / HYP_FILE).is_file():
        rels.append(f"{folder}/{HYP_FILE}")
    rels += [p.strip().replace("\\", "/") for p in evidence if p.strip()]
    return sorted(set(rels))


def is_money_event(r: dict) -> bool:
    """Событие прогноза: деньги или подпись — G3 Go по маршруту paid, G4 Go по payments / po (ADR-055)."""
    return r["outcome"] == "Go" and (r["gate"], r.get("route", "")) in EVENT_ROUTES


def forecast_needed(gates: dict, had_event: bool, gate: str, outcome: str, route: str) -> bool:
    """Нужен ли строке прогноз «деньги или подпись к p_by» (ADR-056). Да — у решения, пока исход не известен.
    Нет (p_order и p_by пусты): у Resume (событие, не решение), у Kill (идея закрыта — исход уже 0), у самой строки-события
    и у всех строк идеи после первого события (исход уже 1)."""
    if outcome not in gates["outcomes"] or outcome == "Kill" or had_event:
        return False
    return not is_money_event({"outcome": outcome, "gate": gate, "route": route})


def safe_rel(rel: str) -> bool:
    """Путь от корня проекта в форме «a/b/c»: без «\\», «:», ведущей «/», пустых частей, «.» и «..» —
    такой путь нельзя увести из папки копии входов (ADR-056)."""
    parts = rel.split("/")
    return bool(rel) and "\\" not in rel and ":" not in rel and all(x not in ("", ".", "..") for x in parts)


def canonical_rel(root: Path, p: str) -> str:
    """Путь доказательства в одной форме: от корня проекта, через «/». Абсолютный путь в проекте или «a/../b» —
    к ней; путь вне проекта — как есть (его отклонит проверка evidence)."""
    rootr = Path(root).resolve()
    pp = (rootr / p).resolve()
    return pp.relative_to(rootr).as_posix() if pp.is_relative_to(rootr) and pp != rootr else p.replace("\\", "/")


def inputs_manifest(root: Path, rels: list[str]) -> tuple[bytes, dict[str, bytes]]:
    """MANIFEST входов (строка «<sha256>  <путь>» на файл, по порядку путей) и байты файлов. Файла нет — пропуск:
    об этом уже говорят проверки карточки и evidence (второй отказ скрыл бы их от тестов, E-886).
    Всё вместе больше INPUTS_MAX_BYTES — RegistryError; путь не в форме safe_rel — RegistryError."""
    rootr = Path(root).resolve()
    files: dict[str, bytes] = {}
    for rel in rels:
        if not safe_rel(rel):
            raise RegistryError(f"вход решения {rel!r}: нужен путь от корня проекта через «/», без «..» и букв дисков")
        try:
            p = (rootr / rel).resolve()
            if p.is_relative_to(rootr) and p.is_file():
                files[rel] = p.read_bytes()
        except OSError as e:                # занят, нет прав: отказ с причиной, а не трейсбек (ADR-057)
            raise RegistryError(f"вход решения {rel}: не читается — {type(e).__name__}: {e.strerror or e}") from e
    total = sum(len(b) for b in files.values())
    if total > INPUTS_MAX_BYTES:
        raise RegistryError(f"входы решения — {total:,} байт > {INPUTS_MAX_BYTES:,}: доказательство — сводка, а не выгрузка")
    text = "".join(f"{hashlib.sha256(files[r]).hexdigest()}  {r}\n" for r in sorted(files))
    return text.encode("utf-8"), files


def inputs_folder(root: Path, sha: str) -> Path:
    return Path(root) / INPUTS_REL / sha[:16]


def write_inputs(root: Path, manifest: bytes, files: dict[str, bytes]) -> tuple[str, list[Path], list[Path]]:
    """Копия входов: папка повторяет пути проекта, MANIFEST пишется последним. Те же входы — та же папка, она уже есть.
    Возвращает (inputs_sha256, созданные файлы, созданные папки) — для отката (restore)."""
    sha = hashlib.sha256(manifest).hexdigest()
    folder = inputs_folder(root, sha)
    man = folder / INPUTS_MANIFEST
    if man.is_file():
        if man.read_bytes() != manifest:
            raise RegistryError(f"{folder.name}/{INPUTS_MANIFEST}: другой MANIFEST с тем же началом хеша — копию не перезаписываю")
        return sha, [], []
    created: list[Path] = []
    new_dirs: list[Path] = []
    fr = folder.resolve()
    for rel in files:
        if not (safe_rel(rel) and (fr / rel).resolve().is_relative_to(fr)):
            raise RegistryError(f"вход решения {rel!r}: копия легла бы вне папки {folder.name}")
    try:
        for rel, data in [*sorted(files.items()), (INPUTS_MANIFEST, manifest)]:
            p = folder / rel
            d = p.parent
            while not d.exists():
                new_dirs.append(d)
                d = d.parent
            p.parent.mkdir(parents=True, exist_ok=True)
            created.append(p)           # до записи: оборванная запись тоже уйдёт при откате
            retry(lambda p=p, data=data: p.write_bytes(data))
    except BaseException:
        restore({}, created, new_dirs)  # сбой посреди копии — убрать её здесь: вызывающий списков не получит (ADR-056)
        raise
    return sha, created, new_dirs


def read_manifest(data: bytes) -> list[tuple[str, str]] | None:
    """[(sha256, путь)] из MANIFEST; None — строка не в формате «<sha256>  <путь>\\n» или путь не в форме safe_rel."""
    text = data.decode("utf-8", errors="replace")
    if not text.endswith("\n"):
        return None
    out = []
    for line in text[:-1].split("\n"):
        m = re.fullmatch(r"([0-9a-f]{64})  (.+)", line)
        if not m or not safe_rel(m.group(2)):
            return None
        out.append((m.group(1), m.group(2)))
    return out


def inputs_problems(root: Path, sha: str, must: list[str], may: list[str] = ()) -> list[str]:
    """Копия входов строки журнала цела: MANIFEST есть, его хеш = inputs_sha256, у каждого файла хеш из MANIFEST,
    в копии есть must (карточка идеи и доказательства строки) и нет файлов кроме must и may (гипотеза)."""
    if not SHA256_RE.match(sha or ""):
        return [f"inputs_sha256 {sha!r} — нужно 64 знака 0-9a-f"]
    folder = inputs_folder(root, sha)
    man = folder / INPUTS_MANIFEST
    if not man.is_file():
        return [f"нет копии входов {INPUTS_REL}/{folder.name}/{INPUTS_MANIFEST}"]
    data = man.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha:
        return [f"{folder.name}/{INPUTS_MANIFEST}: хеш не равен inputs_sha256 — копию правили после решения"]
    entries = read_manifest(data)
    if entries is None:
        return [f"{folder.name}/{INPUTS_MANIFEST}: строка не в формате «<sha256>  <путь>»"]
    problems = []
    for h, rel in entries:
        p = folder / rel
        if not p.is_file():
            problems.append(f"{folder.name}/{rel}: нет файла копии")
        elif hashlib.sha256(p.read_bytes()).hexdigest() != h:
            problems.append(f"{folder.name}/{rel}: хеш не совпадает с MANIFEST — копию правили после решения")
    listed = {rel for _, rel in entries}
    problems += [f"{rel}: нет в копии входов {folder.name}" for rel in must if rel not in listed]
    problems += [f"{rel}: лишний файл в копии входов {folder.name} — не вход этой строки" for rel in sorted(listed)
                 if rel not in must and rel not in may]
    return problems


def inputs_paths(root: Path, sha: str) -> list[str]:
    """Пути копии входов от корня проекта: MANIFEST и файлы из него — для git check-ignore (E-895, ADR-057)."""
    base = f"{INPUTS_REL}/{sha[:16]}"
    man = inputs_folder(root, sha) / INPUTS_MANIFEST
    entries = read_manifest(man.read_bytes()) if man.is_file() else None
    return [f"{base}/{INPUTS_MANIFEST}", *(f"{base}/{rel}" for _, rel in entries or [])]


def inputs_disk_problems(root: Path, shas: set[str]) -> list[str]:
    """Папка копий на диске (ADR-057): запись без строки журнала (остаток сбоя или подкладка) и файл сверх MANIFEST своей
    папки. Целостность самих копий проверяет inputs_problems."""
    base = Path(root) / INPUTS_REL
    names = {s[:16] for s in shas}
    problems = []
    for d in (sorted(base.iterdir()) if base.is_dir() else []):
        if d.name not in names:
            problems.append(f"{INPUTS_REL}/{d.name}: {'папка' if d.is_dir() else 'файл'} без строки журнала — остаток "
                            "сбоя или подкладка; удалить после проверки")
            continue
        man = d / INPUTS_MANIFEST
        entries = read_manifest(man.read_bytes()) if man.is_file() else None
        if entries is None:
            continue                        # о поломке MANIFEST говорит inputs_problems
        listed = {INPUTS_MANIFEST, *(rel for _, rel in entries)}
        problems += [f"{INPUTS_REL}/{d.name}/{p.relative_to(d).as_posix()}: файл на диске сверх MANIFEST — не вход решения"
                     for p in sorted(d.rglob("*")) if p.is_file() and p.relative_to(d).as_posix() not in listed]
    return problems


# ---------------------------------------------------------------- журналы только дописываются (ADR-057)
def csv_rows(data: bytes | None) -> list[dict] | None:
    """Строки CSV как есть, без strip (сравнение версий); None — файла нет в этой версии."""
    if data is None:
        return None
    return [dict(r) for r in csv.DictReader(io.StringIO(data.decode("utf-8-sig", errors="replace")))]


def appended(prev: list[dict], rows: list[dict]) -> bool:
    """rows продолжает prev: старые строки те же по колонкам prev, а новые колонки у них пусты (журнал v2, ADR-055)."""
    if len(rows) < len(prev):
        return False
    return all(all(b.get(k) == v for k, v in a.items()) and not any(b.get(k) for k in b.keys() - a.keys())
               for a, b in zip(prev, rows))


def first_change(prev: list[dict], rows: list[dict]) -> tuple[int, list[str]]:
    """(номер первой записи prev, которой в rows нет такой, как была; изменённые колонки — пусто, если записи нет)."""
    for i, a in enumerate(prev):
        if i >= len(rows):
            return i, []
        b = rows[i]
        cols = {str(k) for k, v in a.items() if b.get(k) != v} | {str(k) for k in b.keys() - a.keys() if b.get(k)}
        if cols:
            return i, sorted(cols)
    return len(prev), []


def append_walk(versions: list[tuple[str, list[dict] | None]]) -> tuple[list[tuple[str, dict]], tuple | None]:
    """Версии журнала от старой к новой: [(метка, строки или None — файла нет)]. Принята версия, которая дописывает
    последнюю принятую (appended); правка, позже возвращённая, не в счёт. Возвращает (added, broken): added —
    [(метка версии, которая строку дописала, строка)]; broken — None, если последняя версия принята, иначе (метка
    последней принятой, метка первой непринятой после неё, номер записи, изменённые колонки)."""
    acc: list[dict] = []
    acc_label, added, bad = "", [], None
    for label, rows in versions:
        rows = rows or []
        if appended(acc, rows):
            added += [(label, r) for r in rows[len(acc):]]
            acc, acc_label, bad = rows, label, None
        elif bad is None:
            bad = (label, rows)
    if bad is None:
        return added, None
    i, cols = first_change(acc, bad[1])
    return added, (acc_label, bad[0], i, cols)


def git_versions(root: Path, rel: str) -> list[tuple[str, bytes | None]] | None:
    """Версии файла по первым родителям HEAD, от старой к новой: [(коммит, байты или None — файла нет)]; [] — файла нет
    в истории; None — git не отработал (нет git, нет коммитов). Два процесса git: log и cat-file --batch."""
    def run(args, data=None):
        return subprocess.run(["git", "-C", str(root), *args], input=data, capture_output=True, timeout=120)
    try:
        log = run(["log", "--first-parent", "--reverse", "--format=%H", "HEAD", "--", rel])
        if log.returncode != 0:
            return None
        shas = log.stdout.decode("ascii", "replace").split()
        if not shas:
            return []
        out = run(["cat-file", "--batch"], "".join(f"{s}:{rel}\n" for s in shas).encode("utf-8")).stdout
        res, i = [], 0
        for s in shas:
            j = out.index(b"\n", i)
            head, i = out[i:j].decode("utf-8", "replace").split(), j + 1
            if head[-1] == "missing":
                res.append((s, None))
                continue
            size = int(head[2])
            res.append((s, out[i:i + size]))
            i += size + 1
        return res
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None
