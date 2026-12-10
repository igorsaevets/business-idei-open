#!/usr/bin/env python3
"""selftest.py — самопроверка операционки Business_Idei (ADR-009).

Usage: python 07_SYSTEM/scripts/selftest.py [--keep]   → последняя строка SELFTEST: OK (N/N) или SELFTEST: FAIL

Что делает (во временной папке; реальный реестр не трогается):
1. Строит синтетический проект из НАСТОЯЩИХ 00_META/GATES.yaml и 02_IDEAS/_TEMPLATE/: 200 идей во всех
   состояниях (входящие, кабинет, разговоры, проверка деньгами, пауза, запуск, 140 закрытых; максимальный
   номер — у закрытой). Чистый проект → validate.py должен сказать OK.
2. Подбрасывает по одному дефекту (дубль ID, переиспользованный номер закрытой идеи, нет доказательства,
   превышен WIP, 4 «да» из 10 при X = 5 % как «победа», прыжок через гейт, …) → validate.py должен назвать
   именно этот код.
3. Проверяет писателей: new_idea.py (1–2 файла при рождении, номера), score.py (диапазон счёта),
   gate.py (отказ без файлов, без владельца, при слабой выборке; файлы следующего гейта).
4. Сверяет Wilson с опубликованными значениями и запускает validate.py как CLI (VERDICT: OK / FAIL).
5. Отказы писателей и порча GATES.yaml: каждая проверка ловит свой дефект, а отказ приходит от предварительной
   проверки, а не от отката после записи. Защищена ли каждая проверка — mutation_check.py (ADR-011).
6. Пороги v3 (ADR-034): планка интервью из доли X, знаменатель у запросов, таблица публичных покупок, edge ≥ 4
   на G2, протокол G4 со знаменателем и бюджетом; проверки git и приватности — во временном git-репозитории.
7. Opportunity Radar (ADR-042): пустой черновик разрешён, а данные без замороженного протокола блокируют
   общий validate.py кодом OPPORTUNITY. Полная схема отдельно проверяется opportunity_radar.py --selfcheck.
8. Открытая копия (publish_open.py, ADR-047): файл вне манифеста, имя, путь, e-mail, телефон, ключ, слово из списка,
   двоичный файл, устаревшая правка — каждый ломает сборку; публикация в локальный bare-репозиторий от адреса noreply.
   ADR-048: автор из AUTHORS — имя прощается только в AUTHORS / LICENSE / README*.md и только полностью; смена
   автора поверх старых коммитов — IDENTITY; --replace-history заменяет историю, но не затирает чужой коммит (lease).
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import csv
import hashlib
import io
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ideas_lib as L  # noqa: E402
import validate as V  # noqa: E402
import opportunity_radar as O  # noqa: E402
import new_idea  # noqa: E402
import score  # noqa: E402
import gate  # noqa: E402
import cost_log  # noqa: E402


def gate_main(argv):
    """gate.py с прогнозом и «кто решил» по умолчанию (журнал v2, ADR-055): прежние случаи проверяют другие правила,
    а новые поля — случаи run_journal_v2, они зовут gate.main напрямую."""
    argv = list(argv)
    val = lambda k: argv[argv.index(k) + 1] if k in argv and argv.index(k) + 1 < len(argv) else None
    if "--no-forecast" in argv:         # строка после события: прогноза нет (ADR-056)
        argv.remove("--no-forecast")
    elif (val("--outcome") not in ("Resume", "Kill") and val("--route") not in ("paid", "payments", "po")
          and "--p-order" not in argv):
        argv += ["--p-order", "0.1"]
    if val("--reviewer") == "owner" and "--decided-by" not in argv:
        argv += ["--decided-by", "owner"]
    return gate.main(argv)


TODAY = "2026-11-02"          # фиксированная «сегодня»: тест не краснеет сам через месяц
JUST = "синтетика: источник S-1"
GOOD = {"value": "8", "speed": "7", "ceiling": "6", "channel": "7", "fit": "6", "edge": "5"}   # счёт 66, «?» = 0 (веса ADR-012)
DATES = {1: "2026-09-02", 2: "2026-09-05", 3: "2026-09-10", 4: "2026-09-20", 5: "2026-10-05", 6: "2026-10-10"}
HYP_NUMS = "- buyers_needed: 50\n- segment_size: 1000\n- target_price_usd: 100\n"     # X = 5 % → планка интервью 20 %
PP_COLS = ["date", "buyer", "in_segment", "vendor", "price_usd", "offers", "source"]
PP_REL = "07_EVIDENCE/2026-09-09-public-purchases.csv"
PP_GOOD = [["2024-01-15", "округ A", "yes", "Vendor 1", "120", "2", "синтетика: документ 1"],   # медиана цены 120 ≥ 100,
           ["2024-06-01", "округ B", "да", "Vendor 2", "150", "1", "синтетика: документ 2"],    # заявки известны у 3, медиана 2
           ["2025-03-10", "округ C", "yes", "Vendor 3", "100", "3", "синтетика: документ 3"],
           ["2025-11-20", "округ D", "yes", "Vendor 4", "$1,300", "", "синтетика: документ 4"],
           ["2026-02-20", "округ E", "yes", "Vendor 5", "110", "", "синтетика: документ 5"]]
PP_BAD = {   # шестая строка, которую скрипт НЕ должен засчитать (решение 2026-10-06, окно 36 мес.)
    "покупка старше 36 мес.": ["2022-01-15", "округ F", "yes", "Vendor 6", "130", "2", "синтетика: документ 6"],
    "покупка позже даты решения": ["2026-10-20", "округ F", "yes", "Vendor 6", "130", "2", "синтетика: документ 6"],
    "покупатель не из нашего сегмента": ["2025-05-05", "округ F", "no", "Vendor 6", "130", "2", "синтетика: документ 6"],
    "дата не настоящая": ["2025-02-30", "округ F", "yes", "Vendor 6", "130", "2", "синтетика: документ 6"],
    "нет исполнителя": ["2025-05-05", "округ F", "yes", "", "130", "2", "синтетика: документ 6"],
    "цена не число": ["2025-05-05", "округ F", "yes", "Vendor 6", "договорная", "2", "синтетика: документ 6"],
}
RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = ""):
    RESULTS.append((name, bool(ok), detail))


# ------------------------------------------------------------------ synthetic project
def seed(root: Path):
    (root / "00_META").mkdir(parents=True)
    g = L.load_gates(L.REPO)        # синтетика живёт в 2026-09…10: все её решения — по текущим порогам,
    g.update(effective_from="2000-01-01", history=[])     # версии проверяют run_policy / run_defects / run_versions
    (root / "00_META/GATES.yaml").write_text(L.yaml.safe_dump(g, allow_unicode=True, sort_keys=False), encoding="utf-8")
    shutil.copytree(L.REPO / "02_IDEAS/_TEMPLATE", root / "02_IDEAS/_TEMPLATE")
    (root / "01_BACKLOG").mkdir()
    shutil.copy2(L.REPO / "01_BACKLOG/SCORING_MODEL.md", root / "01_BACKLOG/SCORING_MODEL.md")
    (root / "MEMORY.md").write_text("# MEMORY (selftest)\n", encoding="utf-8")
    L.write_csv(root / "01_BACKLOG/IDEAS.csv", L.IDEA_COLS, [])
    L.write_csv(root / "01_BACKLOG/GATE_LOG.csv", L.LOG_COLS, [])


def set_card(root, g, idea, vals=None, ko=None, just=JUST):
    p = L.idea_folder(root, g, idea) / "00_CARD.md"
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        m = L.ROW_RE.match(line)
        if m:
            cells = [c.strip() for c in m.group(1).split("|")]
            key = cells[0]
            if key in L.KO_KEYS and ko is not None:
                line = f"| {key} | {cells[1]} | {ko.get(key, 'PASS')} | {just} |"
            elif vals is not None and key in vals:
                line = f"| {key} | {cells[1]} | {vals[key]} | {just if vals[key] != '?' else ''} |"
        out.append(line)
    p.write_text("\n".join(out) + "\n", encoding="utf-8")


def with_history(g: dict, until: str, effective_from: str, frm: str = "2026-09-01", g1_hi_min: float = 50) -> dict:
    """Прошлая версия порогов (ADR-039) = копия текущих маршрутов, но на G1 планка score_hi_min ниже."""
    gs = {f"G{n}": {k: copy.deepcopy(g["gates"][f"G{n}"][k]) for k in L.VERSIONED} for n in range(1, 7)}
    next(r for r in gs["G1"]["routes"] if r["id"] == "screen")["score_hi_min"] = g1_hi_min
    g.update(effective_from=effective_from,
             history=[{"version": int(g["version"]) - 1, "adr": "ADR-T", "from": frm, "until": until, "gates": gs}])
    return g


def write_gates(root: Path, fn):
    p = root / L.GATES_REL
    p.write_text(L.yaml.safe_dump(fn(L.yaml.safe_load(p.read_text(encoding="utf-8"))), allow_unicode=True,
                                  sort_keys=False), encoding="utf-8")


def fill(root, g, idea, rel, nums=True):
    L.instantiate(root, g, idea, [rel])
    p = L.idea_folder(root, g, idea) / rel
    extra = HYP_NUMS if nums and rel == L.HYP_FILE else ""
    p.write_text(p.read_text(encoding="utf-8") + "\nЗаполнено: синтетика.\n" + extra, encoding="utf-8")


def write_pp(path: Path, rows, cols=PP_COLS):
    """Таблица публичных покупок (маршрут G3 public_purchases)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(cols)
    w.writerows(rows)
    path.write_text(buf.getvalue(), encoding="utf-8")


def write_exp(root, g, idea, name="EXP-001-synthetic.md"):
    p = L.idea_folder(root, g, idea) / "06_EXPERIMENTS" / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("# EXP-001 — синтетика\n- registered_at: 2026-09-11\n- hypothesis: H-3, ревизия 1\n"
                 "- segment: владельцы салонов\n- channel: список из 40 салонов\n- denominator: отправленные предложения\n"
                 "- primary_metric: оплаты (маршрут payments)\n- decision_date: 2026-09-19\n- budget_usd: 150\n"
                 "- prior_attempts: нет\n", encoding="utf-8")
    return p


class Builder:
    def __init__(self, root: Path):
        self.root = root
        self.g = L.load_gates(root)
        self.ideas: list[dict] = []
        self.log: list[dict] = []
        self.by_profile: dict[str, list[str]] = {}
        self.idea_by_id: dict[str, dict] = {}

    def rel(self, idea, f):
        return f"{self.g['registry']['ideas_dir']}/{idea['id']}-{idea['slug']}/{f}"

    def add(self, n: int, profile: str):
        g, root = self.g, self.root
        iid = L.fmt_id(n, g)
        typ = "gray" if n % 7 == 3 else "white"
        idea = {c: "" for c in L.IDEA_COLS}
        idea.update(id=iid, slug=f"synthetic-{n}", title=f"Синтетическая идея {n}", type=typ,
                    lane=("B2B", "B2C", "B2G")[n % 3], source="selftest", created="2026-09-01",
                    owner="agent:synth", rev="1", next_action="—")
        L.idea_folder(root, g, idea).mkdir(parents=True)
        g0 = L.gate_spec(g, 0)
        L.instantiate(root, g, idea, g0["files_on_entry"] + (g0["files_on_entry_gray"] if typ == "gray" else []))
        if profile != "inbox":
            set_card(root, g, idea, vals=GOOD, ko={})
        card = L.read_card(root, g, idea)
        L.apply_card(idea, card)
        sc = dict(score_lo=idea["score_lo"], score_hi=idea["score_hi"], unknowns=idea["unknowns"], knockout=idea["knockout"])

        def row(gate_n, outcome, date, rev="1", reviewer="agent:synth", **kw):
            r = {c: "" for c in L.LOG_COLS}
            r.update(date=date, id=iid, rev=rev, gate=f"G{gate_n}", outcome=outcome, reviewer=reviewer, **kw)
            self.log.append(r)

        def pass_gate(k):
            spec = L.gate_spec(g, k)
            for f in [*spec.get("requires_files", []), *(spec.get("requires_files_gray", []) if typ == "gray" else [])]:
                if f != "00_CARD.md":
                    fill(root, g, idea, f)
            exp = write_exp(root, g, idea) if spec.get("requires_experiment") else None
            route, extra, ev, who = {
                1: ("screen", {}, "00_CARD.md", "agent:synth"),
                2: ("desk", {}, "02_MARKET_RESEARCH.md", "agent:synth"),
                3: ("interviews", {"k": "16", "n": "20"}, "03_CUSTOMER_DISCOVERY.md", "owner"),
                4: ("payments", {"k": "3", "n": "40"}, None, "owner"),
                5: ("review", {}, "05_UNIT_ECONOMICS.md", "owner"),
                6: ("review", {}, "DECISION.md", "owner"),
            }[k]
            evidence = exp.relative_to(root).as_posix() if exp else self.rel(idea, ev)
            if k == 3 and profile == "launched":       # без контакта: 5 публичных покупок, k пересчитывает скрипт
                write_pp(L.idea_folder(root, g, idea) / PP_REL, PP_GOOD)
                route, extra, evidence = "public_purchases", {"k": "5"}, f"{evidence};{self.rel(idea, PP_REL)}"
            elif k == 3 and profile == "kill_g4":      # письма: 3 запроса цены от 133 получивших предложение
                route, extra = "requests", {"k": "3", "n": "133"}
            row(k, "Go", DATES[k], reviewer=who, route=route, evidence=evidence,
                note="владелец 2026-09-01: «да»" if who == "owner" else "", **extra, **sc)
            if k < 6:
                L.instantiate(root, g, idea, L.gate_spec(g, k + 1).get("files_on_entry", []))

        upto = {"desk": 1, "discovery": 2, "validation": 3, "launched": 6, "hold_after_g1": 1, "kill_g2": 1,
                "kill_g3": 2, "kill_g4": 3, "pivot_kill_g3": 2}.get(profile, 0)
        for k in range(1, upto + 1):
            pass_gate(k)
        nxt = upto + 1
        d = "2026-10-20"
        if profile == "discovery" and not self.by_profile.get("discovery"):
            for _ in range(2):   # два Inconclusive подряд — ещё законно
                row(3, "Inconclusive", d, evidence=self.rel(idea, "03_CUSTOMER_DISCOVERY.md"), note="мало интервью")
        if profile in ("hold_g1", "hold_after_g1"):
            row(nxt, "Hold", d, review_by="2026-12-02", note="ждём ответ")
        if profile.startswith("kill") or profile == "pivot_kill_g3":
            lesson = nxt >= int(g["rules"]["lesson_file_from_gate"])
            if lesson:
                fill(root, g, idea, "DECISION.md")
            who = "owner" if L.gate_spec(g, nxt)["approver"] == "owner" else "agent:synth"
            ev = self.rel(idea, "DECISION.md" if lesson else "00_CARD.md")
            rev = "1"
            if profile == "pivot_kill_g3":
                row(nxt, "Pivot", "2026-10-15", reviewer=who, evidence=ev, note="сменили сегмент")
                rev = "2"
            row(nxt, "Kill", d, rev=rev, reviewer=who, evidence=ev, note="синтетика: не прошла")
            idea["rev"] = rev
        self.ideas.append(idea)
        self.idea_by_id[iid] = idea
        self.by_profile.setdefault(profile, []).append(iid)

    def save(self):
        L.write_csv(self.root / "01_BACKLOG/IDEAS.csv", L.IDEA_COLS, self.ideas)
        L.write_csv(self.root / "01_BACKLOG/GATE_LOG.csv", L.LOG_COLS, self.log)
        L.write_views(self.root, self.g, self.ideas, self.log, L.project(self.ideas, self.log, self.g))


PROFILES = (["inbox"] * 30 + ["inbox_scored"] * 10 + ["desk"] * 5 + ["discovery"] * 3 + ["validation"]
            + ["hold_g1"] * 5 + ["hold_after_g1"] * 5 + ["launched"] + ["kill_g2"] * 25 + ["kill_g3"] * 10
            + ["kill_g4"] * 5 + ["pivot_kill_g3"] + ["kill_g1"] * 99)   # 200; последний (макс. номер) — закрыт


# ------------------------------------------------------------------ defect helpers
@contextlib.contextmanager
def mutate(root: Path, rels: list[str]):
    saved = {}
    for rel in rels:
        p = root / rel
        saved[rel] = p.read_bytes() if p.is_file() else None
    try:
        yield
    finally:
        for rel, data in saved.items():
            p = root / rel
            if data is None:
                if p.is_dir():
                    shutil.rmtree(p)
                elif p.exists():
                    p.unlink()
            else:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(data)


IDEAS_CSV, LOG_CSV = "01_BACKLOG/IDEAS.csv", "01_BACKLOG/GATE_LOG.csv"


def rows(root, rel):
    return L.read_csv(root / rel, L.IDEA_COLS if rel == IDEAS_CSV else L.LOG_COLS)


def save_rows(root, rel, rs):
    L.write_csv(root / rel, L.IDEA_COLS if rel == IDEAS_CSV else L.LOG_COLS, rs)


def append(root, rel, **kw):
    rs = rows(root, rel)
    base = {c: "" for c in (L.IDEA_COLS if rel == IDEAS_CSV else L.LOG_COLS)}
    base.update(kw)
    rs.append(base)
    save_rows(root, rel, rs)


def edit(root, rel, pred, **changes):
    rs = rows(root, rel)
    hit = [r for r in rs if pred(r)]
    assert hit, f"edit: нет строк в {rel}"
    hit[-1].update(changes)
    save_rows(root, rel, rs)


def codes(c: V.Ctx) -> set[str]:
    return {code for code, _ in c.errors}


def run_defects(root: Path, b: Builder):
    g = b.g
    P = b.by_profile
    desk, disc, val = P["desk"], P["discovery"], P["validation"][0]
    inbox_scored = P["inbox_scored"]
    gray_inbox = next(i for i in P["inbox"] if b.idea_by_id[i]["type"] == "gray")
    launched = b.idea_by_id[P["launched"][0]]
    max_id = b.ideas[-1]["id"]
    folder = lambda iid: L.idea_folder(root, g, b.idea_by_id[iid]).relative_to(root).as_posix()

    def clone_idea(iid, new_id, slug):
        src = b.idea_by_id[iid]
        new = dict(src, id=new_id, slug=slug)
        new.pop("_line", None)
        append(root, IDEAS_CSV, **{k: new[k] for k in L.IDEA_COLS})
        dst = L.idea_folder(root, g, new)
        dst.mkdir(parents=True)
        shutil.copy2(L.idea_folder(root, g, src) / "00_CARD.md", dst / "00_CARD.md")
        return dst.relative_to(root).as_posix()

    def go_row(iid, gate_n, **kw):
        idea = b.idea_by_id[iid]
        base = dict(date="2026-10-25", id=iid, rev="1", gate=f"G{gate_n}", outcome="Go", reviewer="agent:synth",
                    score_lo=idea["score_lo"], score_hi=idea["score_hi"], unknowns=idea["unknowns"],
                    knockout=idea["knockout"], evidence=f"{folder(iid)}/00_CARD.md")
        base.update(kw)
        return base

    cases = []

    def case(name, expect, rels, act, views=False, today=TODAY):
        """expect — множество кодов; Counter — когда важно, сколько раз (один дефект ловят две проверки)."""
        cases.append((name, expect if isinstance(expect, Counter) else set(expect), rels, act, views, today))

    dup_src = P["inbox"][0]
    case("дубль ID с другим slug", {"DUP_ID"}, [IDEAS_CSV, f"02_IDEAS/{dup_src}-other-slug"],
         lambda: clone_idea(dup_src, dup_src, "other-slug"))
    case("номер закрытой идеи (максимальный) выдан заново", {"DUP_ID"}, [IDEAS_CSV, f"02_IDEAS/{max_id}-reborn"],
         lambda: clone_idea(inbox_scored[0], max_id, "reborn"))
    case("зарезервированный номер IDEA-003", {"ID_RESERVED"}, [IDEAS_CSV, "02_IDEAS/IDEA-003-example"],
         lambda: clone_idea(inbox_scored[0], "IDEA-003", "example"))
    case("Go без доказательства (файла нет)", {"EVIDENCE"}, [LOG_CSV],
         lambda: edit(root, LOG_CSV, lambda r: r["id"] == desk[0] and r["outcome"] == "Go",
                      evidence=f"{folder(desk[0])}/no-such-file.md"))
    case("Go без доказательства (пусто)", {"EVIDENCE"}, [LOG_CSV],
         lambda: edit(root, LOG_CSV, lambda r: r["id"] == desk[1] and r["outcome"] == "Go", evidence=""))
    case("превышен WIP desk (6/5)", {"WIP"}, [LOG_CSV],
         lambda: append(root, LOG_CSV, **go_row(inbox_scored[1], 1, route="screen")))
    case("прыжок через гейт (G3 у идеи на G2)", {"GATE_ORDER"}, [LOG_CSV],
         lambda: append(root, LOG_CSV, **go_row(desk[2], 3, route="requests", k="3", n="133", reviewer="owner",
                                                note="владелец 2026-10-25: «да»")))
    case("G3 Go без владельца", {"APPROVER"}, [LOG_CSV],
         lambda: edit(root, LOG_CSV, lambda r: r["id"] == val and r["gate"] == "G3", reviewer="agent:synth"))
    case("4 «да» из 10 при X = 5 % записали как победу (Wilson 16.8 % < 20 %)", {"THRESHOLD"}, [LOG_CSV],
         lambda: edit(root, LOG_CSV, lambda r: r["id"] == val and r["gate"] == "G3", k="4", n="10"))
    case("G2 Go при пессимистичном счёте < 50", {"THRESHOLD"}, [LOG_CSV],
         lambda: edit(root, LOG_CSV, lambda r: r["id"] == disc[1] and r["gate"] == "G2", score_lo="40"))
    case("нокаут FAIL у активной идеи", {"KNOCKOUT"}, [IDEAS_CSV, f"{folder(desk[3])}/00_CARD.md"],
         lambda: (set_card(root, g, b.idea_by_id[desk[3]], ko={"K3": "FAIL"}),
                  edit(root, IDEAS_CSV, lambda r: r["id"] == desk[3], knockout="FAIL")))
    case("счёт в реестре правлен руками", {"SCORE"}, [IDEAS_CSV],
         lambda: edit(root, IDEAS_CSV, lambda r: r["id"] == desk[4], score_lo="99"))
    case("балл без обоснования", {"JUSTIFY"}, [f"{folder(desk[4])}/00_CARD.md"],
         lambda: set_card(root, g, b.idea_by_id[desk[4]], vals=GOOD, ko={}, just=""))
    case("IDEAS.md правлен руками", {"VIEWS"}, ["01_BACKLOG/IDEAS.md"],
         lambda: (root / "01_BACKLOG/IDEAS.md").write_text("правка руками\n", encoding="utf-8"), views=True)
    case("нет файла пройденного гейта", {"FILES"}, [f"{folder(disc[2])}/04_COMPETITORS.md"],
         lambda: (root / folder(disc[2]) / "04_COMPETITORS.md").unlink())
    case("серая идея без юр. файла", {"LEGAL"}, [f"{folder(gray_inbox)}/07_LEGAL_RISK.md"],
         lambda: (root / folder(gray_inbox) / "07_LEGAL_RISK.md").unlink())
    case("Hold без даты пересмотра", {"HOLD"}, [LOG_CSV],
         lambda: append(root, LOG_CSV, **dict(go_row(desk[0], 2), outcome="Hold", note="пауза", evidence="")))
    case("пауза истекла", {"HOLD_OVERDUE"}, [], lambda: None, today="2027-01-15")
    case("третий Inconclusive подряд", {"INCONCLUSIVE"}, [LOG_CSV],
         lambda: [append(root, LOG_CSV, **dict(go_row(desk[1], 2), outcome="Inconclusive", note="мало данных"))
                  for _ in range(3)])
    case("запись после Kill", {"FINAL"}, [LOG_CSV],
         lambda: append(root, LOG_CSV, **go_row(P["kill_g1"][0], 2, route="desk")))
    case("папка без строки в реестре", {"ORPHAN"}, ["02_IDEAS/IDEA-300-ghost"],
         lambda: (root / "02_IDEAS/IDEA-300-ghost").mkdir())
    case("неизвестный исход (ловят и журнал, и расчёт состояния)", Counter(SCHEMA=2), [LOG_CSV],
         lambda: edit(root, LOG_CSV, lambda r: r["id"] == desk[2] and r["gate"] == "G1", outcome="Maybe"))
    case("Pivot без rev+1 в реестре", {"REV"}, [LOG_CSV],
         lambda: append(root, LOG_CSV, **dict(go_row(desk[3], 2), outcome="Pivot", note="другой сегмент")))
    case("MEMORY.md длиннее 200 строк", {"MEMORY"}, ["MEMORY.md"],
         lambda: (root / "MEMORY.md").write_text("x\n" * 201, encoding="utf-8"))
    case("протокол эксперимента без даты регистрации", {"EXPERIMENT"},
         [f"{L.idea_folder(root, g, launched).relative_to(root).as_posix()}/06_EXPERIMENTS/EXP-001-synthetic.md"],
         lambda: write_exp(root, g, launched).write_text(
             write_exp(root, g, launched).read_text(encoding="utf-8").replace("- registered_at: 2026-09-11\n", ""),
             encoding="utf-8"))
    kg3 = b.idea_by_id[P["kill_g3"][0]]
    case("Kill на G3 без урока", {"LESSON"}, [f"{folder(kg3['id'])}/DECISION.md"],
         lambda: (root / folder(kg3["id"]) / "DECISION.md").write_text(
             L.render_template((root / "02_IDEAS/_TEMPLATE/DECISION.md").read_text(encoding="utf-8"), L.idea_ctx(kg3, g)),
             encoding="utf-8"))
    case("дата решения в будущем", {"DATE_ORDER"}, [LOG_CSV],
         lambda: edit(root, LOG_CSV, lambda r: r["id"] == launched["id"] and r["gate"] == "G6", date="2026-12-31"))
    case("Go для black-идеи", {"BLACK"}, [IDEAS_CSV],
         lambda: edit(root, IDEAS_CSV, lambda r: r["id"] == desk[0], type="black"))
    case("журнал о несуществующей идее", {"LOG_ID"}, [LOG_CSV],
         lambda: append(root, LOG_CSV, **dict(go_row(desk[0], 2), id="IDEA-999")))
    case("Kill без причины", {"NOTE"}, [LOG_CSV],
         lambda: edit(root, LOG_CSV, lambda r: r["id"] == P["kill_g1"][1] and r["outcome"] == "Kill", note=""))
    case("решение от имени владельца без его слов", {"NOTE"}, [LOG_CSV],
         lambda: edit(root, LOG_CSV, lambda r: r["id"] == val and r["gate"] == "G3", note=""))
    case("доказательство — папка, а не файл", {"EVIDENCE"}, [LOG_CSV],
         lambda: edit(root, LOG_CSV, lambda r: r["id"] == desk[0] and r["outcome"] == "Go", evidence=folder(desk[0])))
    case("невозможная дата в журнале (2026-02-30)", {"SCHEMA"}, [LOG_CSV],
         lambda: edit(root, LOG_CSV, lambda r: r["id"] == desk[2] and r["gate"] == "G1", date="2026-02-30"))
    case("невозможная дата создания идеи (2026-13-45)", {"SCHEMA"}, [IDEAS_CSV],
         lambda: edit(root, IDEAS_CSV, lambda r: r["id"] == P["inbox"][1], created="2026-13-45"))
    case("идея создана в будущем", {"DATE_ORDER"}, [IDEAS_CSV],
         lambda: edit(root, IDEAS_CSV, lambda r: r["id"] == P["inbox"][1], created="2026-12-31"))

    # --- каждая проверка validate.py — своим дефектом (мутационная проверка, ADR-011)
    isc = inbox_scored[3]
    card_rel = f"{folder(isc)}/00_CARD.md"
    card_path = root / card_rel
    card_edit = lambda fn: (lambda: card_path.write_text(fn(card_path.read_text(encoding="utf-8")), encoding="utf-8"))
    drop_row = lambda key: card_edit(lambda t: "\n".join(x for x in t.splitlines() if not x.startswith(f"| {key} |")) + "\n")
    set_val = lambda key, val: card_edit(lambda t: "\n".join(
        f"| {key} | x | {val} | {JUST} |" if x.startswith(f"| {key} |") else x for x in t.splitlines()) + "\n")
    case("строка рубрики дважды в карточке", {"CARD"}, [card_rel], card_edit(lambda t: t + f"| value | x | 5 | {JUST} |\n"))
    case("нет строки нокаута K5 в карточке", {"CARD", "SCORE"}, [card_rel], drop_row("K5"))
    case("нокаут не PASS / OPEN / FAIL", {"CARD", "SCORE"}, [card_rel], set_val("K1", "YES"))
    case("нет строки рубрики edge в карточке", {"CARD", "SCORE"}, [card_rel], drop_row("edge"))
    case("балл 11 при шкале 0–10", {"CARD", "SCORE"}, [card_rel], set_val("value", "11"))
    case("нет карточки 00_CARD.md", {"CARD"}, [card_rel], lambda: card_path.unlink())
    case("id не по формату IDEA-NNN", {"SCHEMA"}, [IDEAS_CSV, "02_IDEAS/IDEA-5x-bad-id"],
         lambda: clone_idea(inbox_scored[0], "IDEA-5x", "bad-id"))
    case("slug не kebab-case", {"SCHEMA"}, [IDEAS_CSV, "02_IDEAS/IDEA-301-Bad_Slug"],
         lambda: clone_idea(inbox_scored[0], "IDEA-301", "Bad_Slug"))
    ib = P["inbox"]
    row_of = lambda iid: (lambda r: r["id"] == iid)
    case("пустое название", {"SCHEMA"}, [IDEAS_CSV], lambda: edit(root, IDEAS_CSV, row_of(ib[2]), title=""))
    case("неизвестный type", {"SCHEMA"}, [IDEAS_CSV], lambda: edit(root, IDEAS_CSV, row_of(ib[3]), type="pink"))
    case("неизвестный lane", {"SCHEMA"}, [IDEAS_CSV], lambda: edit(root, IDEAS_CSV, row_of(ib[4]), lane="B2X"))
    case("rev = 0", {"SCHEMA", "REV"}, [IDEAS_CSV], lambda: edit(root, IDEAS_CSV, row_of(ib[5]), rev="0"))
    case("родителя нет в реестре", {"SCHEMA"}, [IDEAS_CSV], lambda: edit(root, IDEAS_CSV, row_of(ib[6]), parent="IDEA-900"))
    case("счёт не число", {"SCHEMA", "SCORE"}, [IDEAS_CSV], lambda: edit(root, IDEAS_CSV, row_of(isc), score_lo="abc"))
    case("число «?» не число", {"SCHEMA", "SCORE"}, [IDEAS_CSV], lambda: edit(root, IDEAS_CSV, row_of(isc), unknowns="x"))
    case("нокаут в реестре не PASS / OPEN / FAIL", {"SCHEMA", "SCORE"}, [IDEAS_CSV],
         lambda: edit(root, IDEAS_CSV, row_of(isc), knockout="MAYBE"))
    case("пройден G1, а счёта в реестре нет", {"SCORE"}, [IDEAS_CSV],
         lambda: edit(root, IDEAS_CSV, row_of(desk[0]), score_lo="", score_hi="", unknowns="", knockout=""))
    case("папка идеи не совпадает со slug в реестре", {"FOLDER", "ORPHAN"}, [IDEAS_CSV],
         lambda: edit(root, IDEAS_CSV, row_of(ib[7]), slug="renamed"))
    case("IDEAS.csv сохранён через «;»", {"SCHEMA"}, [IDEAS_CSV],
         lambda: (root / IDEAS_CSV).write_text("id;slug\n", encoding="utf-8"))
    case("GATES.yaml не читается", {"POLICY"}, ["00_META/GATES.yaml"],
         lambda: (root / "00_META/GATES.yaml").write_text("rubric: [\n", encoding="utf-8"))
    case("в SCORING_MODEL.md нет маркеров генерируемого блока", {"VIEWS"}, ["01_BACKLOG/SCORING_MODEL.md"],
         lambda: (root / "01_BACKLOG/SCORING_MODEL.md").write_text("без маркеров\n", encoding="utf-8"), views=True)
    go_of = lambda iid, gn: (lambda r: r["id"] == iid and r["gate"] == gn and r["outcome"] == "Go")
    case("Go без маршрута", {"THRESHOLD"}, [LOG_CSV], lambda: edit(root, LOG_CSV, go_of(desk[0], "G1"), route=""))
    case("Go на G2 при нокауте OPEN", {"KNOCKOUT"}, [LOG_CSV], lambda: edit(root, LOG_CSV, go_of(disc[0], "G2"), knockout="OPEN"))
    case("в записи Go нет счёта", {"THRESHOLD"}, [LOG_CSV], lambda: edit(root, LOG_CSV, go_of(desk[1], "G1"), score_lo=""))
    case("G1 Go при оптимистичном счёте 55", {"THRESHOLD"}, [LOG_CSV], lambda: edit(root, LOG_CSV, go_of(desk[2], "G1"), score_hi="55"))
    case("G1 Go при 4 «?»", {"THRESHOLD"}, [LOG_CSV], lambda: edit(root, LOG_CSV, go_of(desk[3], "G1"), unknowns="4"))
    # --- версии порогов (ADR-039): строку журнала судят по порогам на дату решения
    case("G1 Go 55 под прежней планкой 50 — не ошибка после подъёма порога", set(), [LOG_CSV, L.GATES_REL],
         lambda: (write_gates(root, lambda x: with_history(x, "2026-10-31", "2026-11-01")),
                  edit(root, LOG_CSV, go_of(desk[2], "G1"), score_hi="55")))
    case("G1 Go 55 после смены порогов — ошибка", {"THRESHOLD"}, [LOG_CSV, L.GATES_REL],
         lambda: (write_gates(root, lambda x: with_history(x, "2026-09-30", "2026-10-01")),
                  edit(root, LOG_CSV, go_of(desk[2], "G1"), score_hi="55", date="2026-10-05")))
    case("Go раньше первой версии порогов", {"THRESHOLD"}, [L.GATES_REL],
         lambda: write_gates(root, lambda x: with_history(x, "2026-09-30", "2026-10-01", frm="2026-09-05")))
    case("маршрут-доля без k", {"THRESHOLD"}, [LOG_CSV], lambda: edit(root, LOG_CSV, go_of(val, "G3"), k=""))
    case("маршрут-доля: n меньше минимума", {"THRESHOLD"}, [LOG_CSV], lambda: edit(root, LOG_CSV, go_of(val, "G3"), k="9", n="9"))
    case("маршрут-счёт: 2 оплаты вместо 3", {"THRESHOLD"}, [LOG_CSV], lambda: edit(root, LOG_CSV, go_of(launched["id"], "G4"), k="2"))
    # --- пороги v3 (ADR-034) в журнале: те же правила, что в gate.py (ideas_lib.route_problems)
    kg4 = P["kill_g4"][0]
    hyp_rel = f"{folder(val)}/{L.HYP_FILE}"
    pp_rel = f"{folder(launched['id'])}/{PP_REL}"
    case("числа гипотезы подогнаны после Go: buyers_needed > segment_size", {"THRESHOLD"}, [hyp_rel],
         lambda: (root / hyp_rel).write_text((root / hyp_rel).read_text(encoding="utf-8") + "- buyers_needed: 5000\n",
                                              encoding="utf-8"))
    case("requests: 2 запроса из 10 (нужно k ≥ 3)", {"THRESHOLD"}, [LOG_CSV], lambda: edit(root, LOG_CSV, go_of(kg4, "G3"), k="2", n="10"))
    case("requests: 3 из 300 (Wilson 0.34 % < 0.5 %)", {"THRESHOLD"}, [LOG_CSV], lambda: edit(root, LOG_CSV, go_of(kg4, "G3"), n="300"))
    case("публичные покупки: k в журнале ≠ пересчёту по таблице", {"THRESHOLD"}, [LOG_CSV],
         lambda: edit(root, LOG_CSV, go_of(launched["id"], "G3"), k="6"))
    case("публичные покупки: таблицу правили после решения (медиана цены 50 < 100)", {"THRESHOLD"}, [pp_rel],
         lambda: write_pp(root / pp_rel, [r[:4] + ["50"] + r[5:] for r in PP_GOOD]))
    case("G4 payments без n (знаменатель протокола)", {"THRESHOLD"}, [LOG_CSV],
         lambda: edit(root, LOG_CSV, go_of(launched["id"], "G4"), n=""))
    case("решение раньше предыдущего", {"DATE_ORDER"}, [LOG_CSV],
         lambda: edit(root, LOG_CSV, go_of(launched["id"], "G2"), date="2026-09-01"))
    case("reviewer не по формату", {"SCHEMA"}, [LOG_CSV], lambda: edit(root, LOG_CSV, go_of(desk[4], "G1"), reviewer="claude"))
    case("гейт G9 (ловят и журнал, и расчёт состояния)", Counter(SCHEMA=2), [LOG_CSV],
         lambda: edit(root, LOG_CSV, go_of(desk[4], "G1"), gate="G9"))
    exp_rel = f"{folder(launched['id'])}/06_EXPERIMENTS/EXP-001-synthetic.md"
    case("пройден G4, а протокола эксперимента нет", {"EXPERIMENT", "EVIDENCE"}, [exp_rel], lambda: (root / exp_rel).unlink())
    exp_edit = lambda old, new: (lambda: (root / exp_rel).write_text(
        (root / exp_rel).read_text(encoding="utf-8").replace(old, new), encoding="utf-8"))
    case("протокол: decision_date раньше registered_at", {"EXPERIMENT"}, [exp_rel],
         exp_edit("- decision_date: 2026-09-19", "- decision_date: 2026-09-01"))
    case("протокол: budget_usd 1500 больше потолка G4 1000", {"EXPERIMENT"}, [exp_rel],
         exp_edit("- budget_usd: 150\n", "- budget_usd: 1500\n"))
    case("Go во время паузы", {"HOLD"}, [LOG_CSV], lambda: append(root, LOG_CSV, **go_row(P["hold_g1"][0], 1, route="screen")))
    case("Resume без Hold", {"HOLD"}, [LOG_CSV],
         lambda: append(root, LOG_CSV, **dict(go_row(desk[1], 2), outcome="Resume", evidence="")))
    case("Pivot с откатом выше пройденного гейта", {"GATE_ORDER", "REV"}, [LOG_CSV],
         lambda: append(root, LOG_CSV, **dict(go_row(desk[2], 2), outcome="Pivot", rollback_to="G2", note="x")))
    case("Pivot с откатом на несуществующий гейт", {"SCHEMA", "REV"}, [LOG_CSV],
         lambda: append(root, LOG_CSV, **dict(go_row(desk[1], 2), outcome="Pivot", rollback_to="G9", note="x")))
    case("запись журнала с чужой ревизией гипотезы", {"REV"}, [LOG_CSV],
         lambda: append(root, LOG_CSV, **dict(go_row(desk[0], 2), outcome="Inconclusive", rev="2", note="мало данных")))
    nan_idea, k2, h1 = inbox_scored[2], P["kill_g2"][0], P["hold_g1"][0]       # ADR-054
    case("NaN в счёте реестра (V6)", {"SCHEMA", "SCORE"}, [IDEAS_CSV],
         lambda: edit(root, IDEAS_CSV, lambda r: r["id"] == nan_idea, score_hi="nan"))
    case("inf в счёте строки Go (V6)", {"SCHEMA", "THRESHOLD"}, [LOG_CSV],
         lambda: edit(root, LOG_CSV, go_of(desk[4], "G1"), score_hi="inf"))
    case("k не целое в строке Kill", {"SCHEMA"}, [LOG_CSV],
         lambda: edit(root, LOG_CSV, lambda r: r["id"] == k2 and r["outcome"] == "Kill", k="2.5"))
    case("карточка закрытой идеи не разбирается (V3)", {"CARD"}, [f"{folder(k2)}/00_CARD.md"],
         lambda: set_card(root, g, b.idea_by_id[k2], vals=dict(GOOD, value="11")))
    case("пауза при K1 = FAIL: по on_fail только Kill (V19)", {"KNOCKOUT"}, [IDEAS_CSV, f"{folder(h1)}/00_CARD.md"],
         lambda: (set_card(root, g, b.idea_by_id[h1], ko={"K1": "FAIL"}),
                  edit(root, IDEAS_CSV, lambda r: r["id"] == h1, knockout="FAIL")))

    for name, expect, rels, act, views, today in cases:
        with mutate(root, rels):
            act()
            errs = V.run_checks(root, today, views=views).errors
        if isinstance(expect, Counter):
            got = Counter(code for code, _ in errs)
            label = "/".join(f"{k}×{v}" for k, v in sorted(expect.items()))
            shown = dict(got) or "OK"
        else:
            got = {code for code, _ in errs}
            label = "/".join(sorted(expect))
            shown = sorted(got) or "OK"
        check(f"дефект «{name}» → {label}", got == expect, f"получено {shown}")
    orig = V.check_wip
    V.check_wip = lambda c: 1 / 0          # имитация: одна из проверок падает на мусоре в данных
    try:
        got = codes(V.run_checks(root, TODAY))
    finally:
        V.check_wip = orig
    check("дефект «проверка упала внутри validate» → INTERNAL, а не аварийный выход без VERDICT", got == {"INTERNAL"}, str(sorted(got)))
    orig = L.project
    L.project = lambda *args: 1 / 0         # имитация: упал расчёт состояния по журналу
    try:
        got = codes(V.run_checks(root, TODAY))
    finally:
        L.project = orig
    check("дефект «упал расчёт состояния» → INTERNAL", got == {"INTERNAL"}, str(sorted(got)))
    clean = V.run_checks(root, TODAY)
    check("после всех дефектов проект снова чистый (откат мутаций)", not clean.errors, str(clean.errors[:3]))


def cli(args: list[str]) -> tuple[int, str]:
    p = subprocess.run([sys.executable, str(HERE / "validate.py"), *args], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    lines = [x for x in p.stdout.splitlines() if x.strip()]
    return p.returncode, (lines[-1] if lines else "")


def run_writers(base: Path):
    root = base / "writers"
    root.mkdir()
    seed(root)
    r = str(root)
    quiet = lambda fn, argv: _quiet(fn, [*argv, "--today", TODAY])     # писатели не смотрят на настоящие часы
    rc = quiet(new_idea.main, ["--root", r, "--slug", "Pet Sitting Austin", "--title", "Догситтинг", "--lane", "B2C",
                               "--source", "selftest", "--date", "2026-10-30"])
    g = L.load_gates(root)
    a = L.Repo(root).idea("IDEA-005")
    files = sorted(p.name for p in L.idea_folder(root, g, a).iterdir())
    check("new_idea: первый номер после id_floor — IDEA-005, slug нормализован", rc == 0 and a["slug"] == "pet-sitting-austin")
    check("new_idea: белая идея рождается одним файлом", files == ["00_CARD.md"], str(files))
    rc = quiet(new_idea.main, ["--root", r, "--slug", "grey-arb", "--title", "Серая", "--lane", "B2B", "--type", "gray",
                               "--source", "selftest", "--date", "2026-10-30"])
    gi = L.Repo(root).idea("IDEA-006")
    files = sorted(p.name for p in L.idea_folder(root, g, gi).iterdir())
    check("new_idea: серая идея рождается двумя файлами (карточка + юр. риск)", rc == 0 and files == ["00_CARD.md", "07_LEGAL_RISK.md"], str(files))
    rc = quiet(new_idea.main, ["--root", r, "--id", "5", "--slug", "again", "--title", "x", "--lane", "B2C", "--source", "s"])
    check("new_idea: занятый номер вручную — отказ", rc == 2)
    set_card(root, g, a, vals={"value": "8", "speed": "6", "ceiling": "?", "channel": "7", "fit": "5", "edge": "4"}, ko={})
    rc = quiet(score.main, ["--root", r, "--idea", "IDEA-005"])
    a = L.Repo(root).idea("IDEA-005")
    # независимая арифметика (веса ADR-012): (8·25 + 6·15 + 7·15 + 5·5 + 4·20)/10 = 50; + ceiling 10·20/10 = 70
    check("score: диапазон 50–70, «?» = 1, нокауты PASS",
          (a["score_lo"], a["score_hi"], a["unknowns"], a["knockout"]) == ("50", "70", "1", "PASS"),
          str((a["score_lo"], a["score_hi"], a["unknowns"], a["knockout"])))
    m = re.search(r"Счёт (\d+(?:\.\d+)?)–(\d+(?:\.\d+)?), «\?» = (\d+)",
                  (root / "01_BACKLOG/SCORING_MODEL.md").read_text(encoding="utf-8"))
    check("SCORING_MODEL.md: пример посчитан по нынешним весам GATES.yaml (V13)",
          m is not None and m.groups() == (a["score_lo"], a["score_hi"], a["unknowns"]),
          m.group(0) if m else "в документе нет строки «Счёт A–B, «?» = N»")
    ev = f"02_IDEAS/IDEA-005-pet-sitting-austin/00_CARD.md"
    rc = quiet(gate_main, ["--root", r, "--idea", "IDEA-005", "--outcome", "Go", "--route", "screen",
                           "--reviewer", "agent:selftest", "--evidence", ev, "--date", "2026-10-31"])
    folder = L.idea_folder(root, g, a)
    made = all((folder / f).exists() for f in ["02_MARKET_RESEARCH.md", "04_COMPETITORS.md", "07_LEGAL_RISK.md"])
    check("gate: G1 Go записан, файлы G2 созданы", rc == 0 and made and len(L.Repo(root).log) == 1)
    log_before = (root / LOG_CSV).read_bytes()
    rc = quiet(gate_main, ["--root", r, "--idea", "IDEA-005", "--outcome", "Go", "--route", "desk",
                           "--reviewer", "agent:selftest", "--evidence", ev, "--date", "2026-11-01"])
    check("gate: G2 Go с незаполненными файлами — отказ, журнал не тронут", rc == 2 and (root / LOG_CSV).read_bytes() == log_before)
    for f in ["02_MARKET_RESEARCH.md", "04_COMPETITORS.md", "07_LEGAL_RISK.md"]:
        p = folder / f
        p.write_text(p.read_text(encoding="utf-8") + "\nЗаполнено.\n", encoding="utf-8")
    rc = quiet(gate_main, ["--root", r, "--idea", "IDEA-005", "--outcome", "Go", "--route", "desk",
                           "--reviewer", "agent:selftest", "--evidence", f"{folder.relative_to(root).as_posix()}/02_MARKET_RESEARCH.md",
                           "--date", "2026-11-01"])
    check("gate: G2 Go после заполнения — записан, файлы G3 созданы",
          rc == 0 and (folder / "01_HYPOTHESIS.md").exists() and (folder / "07_EVIDENCE/README.md").exists())
    disc = f"{folder.relative_to(root).as_posix()}/03_CUSTOMER_DISCOVERY.md"
    for f in ["01_HYPOTHESIS.md", "03_CUSTOMER_DISCOVERY.md"]:
        p = folder / f
        p.write_text(p.read_text(encoding="utf-8") + "\nЗаполнено.\n" + (HYP_NUMS if f == L.HYP_FILE else ""), encoding="utf-8")
    rc = quiet(gate_main, ["--root", r, "--idea", "IDEA-005", "--outcome", "Go", "--route", "interviews", "--k", "16",
                           "--n", "20", "--reviewer", "agent:selftest", "--evidence", disc, "--date", "2026-11-02"])
    check("gate: G3 Go от агента — отказ (решает владелец)", rc == 2)
    rc = quiet(gate_main, ["--root", r, "--idea", "IDEA-005", "--outcome", "Go", "--route", "interviews", "--k", "4",
                           "--n", "10", "--reviewer", "owner", "--evidence", disc, "--note", "да", "--date", "2026-11-02"])
    check("gate: 4 «да» из 10 при X = 5 % — отказ (нижняя граница Wilson 16.8% < 20%)", rc == 2)
    rc = quiet(gate_main, ["--root", r, "--idea", "IDEA-005", "--outcome", "Inconclusive", "--reviewer", "agent:selftest",
                           "--evidence", disc, "--note", "6 из 10 — мало", "--date", "2026-11-02"])
    check("gate: Inconclusive от агента — записан", rc == 0 and L.Repo(root).log[-1]["outcome"] == "Inconclusive")
    rc = quiet(gate_main, ["--root", r, "--idea", "IDEA-006", "--outcome", "Kill", "--reviewer", "agent:selftest",
                           "--evidence", "02_IDEAS/IDEA-006-grey-arb/00_CARD.md", "--note", "K1", "--date", "2026-11-01"])
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        new_idea.main(["--root", r, "--next-id"])
    check("new_idea: после Kill максимального номера следующий — IDEA-007 (номер не переиспользуется)",
          rc == 0 and out.getvalue().strip() == "IDEA-007", out.getvalue().strip())
    (root / "05_ARCHIVE/IDEA-020-old-scheme").mkdir(parents=True)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        new_idea.main(["--root", r, "--next-id"])
    check("new_idea: папка старой схемы в 05_ARCHIVE занимает номер → IDEA-021", out.getvalue().strip() == "IDEA-021", out.getvalue().strip())
    c = V.run_checks(root, TODAY)
    check("writers: после всех команд validate — OK", not c.errors, str(c.errors[:3]))


def run_policy(root: Path):
    """Каждая проверка 00_META/GATES.yaml ловит свою порчу (остальное в правилах цело)."""
    base = L.load_gates(root)

    def bad(name, fn):
        g = copy.deepcopy(base)
        fn(g)
        c = V.Ctx(root, TODAY)
        c.g = g
        V.check_policy(c)
        check(f"правила: {name} → POLICY×1", [code for code, _ in c.errors] == ["POLICY"], str(c.errors[:2]))

    crit = lambda g: g["rubric"]["criteria"]
    gt = lambda g, n: g["gates"][f"G{n}"]
    bad("сумма весов рубрики 101", lambda g: crit(g)[0].update(weight=int(crit(g)[0]["weight"]) + 1))
    bad("два критерия с одним ключом", lambda g: crit(g)[1].update(key=crit(g)[0]["key"]))
    bad("нокаутов не пять", lambda g: g["knockouts"].pop("K5"))
    bad("G1 сразу в двух WIP-группах", lambda g: g["wip"]["discovery"]["passed"].append("G1"))
    bad("нет гейта G6", lambda g: g["gates"].pop("G6"))
    bad("файла гейта нет в шаблоне", lambda g: gt(g, 3)["files_on_entry"].append("NO_SUCH.md"))
    bad("решает не agent и не owner", lambda g: gt(g, 2).update(approver="board"))
    bad("у гейта нет маршрутов", lambda g: gt(g, 5).update(routes=[]))
    bad("статус нокаута не из PASS / OPEN / FAIL", lambda g: gt(g, 1)["knockout_allowed"].append("MAYBE"))
    bad("маршрут неизвестного типа", lambda g: gt(g, 2)["routes"][0].update(type="vibes"))
    rt = lambda g, n, rid: next(r for r in gt(g, n)["routes"] if r["id"] == rid)
    tb = lambda g: rt(g, 3, "public_purchases")["table"]
    bad("маршрут-доля с min_n 0", lambda g: rt(g, 3, "interviews").update(min_n=0))
    bad("маршрут-счёт с min_count 0", lambda g: rt(g, 3, "paid").update(min_count=0))
    bad("min_k = −1", lambda g: rt(g, 3, "requests").update(min_k=-1))
    bad("lb_from_share не true / false", lambda g: rt(g, 3, "interviews").update(lb_from_share="yes"))
    bad("table_n с нулём", lambda g: rt(g, 3, "requests").update(table_n=[0, 133]))
    bad("criteria_min с ключом не из рубрики", lambda g: rt(g, 2, "desk").update(criteria_min={"moat": 4}))
    bad("criteria_min 11 при шкале 0–10", lambda g: rt(g, 2, "desk").update(criteria_min={"edge": 11}))
    bad("таблица без колонки in_segment", lambda g: tb(g)["columns"].remove("in_segment"))
    bad("table.buyers_min 0 (нужно целое ≥ 1)", lambda g: tb(g).update(buyers_min=0))
    bad("table.required не из колонок", lambda g: tb(g)["required"].append("invoice"))
    bad("table.window_months 0", lambda g: tb(g).update(window_months=0))
    bad("table.price_min_key не из чисел гипотезы", lambda g: tb(g).update(price_min_key="price"))
    bad("структура сломана (rubric пуст)", lambda g: g.update(rubric=None))
    hist = lambda g: with_history(g, "2026-09-30", "2026-10-01")
    h0 = lambda g: hist(g)["history"][0]
    c = V.Ctx(root, TODAY)
    c.g = hist(copy.deepcopy(base))
    V.check_policy(c)
    check("правила: история версий порогов без порчи — без ошибок", not c.errors, str(c.errors[:2]))
    bad("effective_from не дата", lambda g: g.update(effective_from="скоро"))
    bad("history не список", lambda g: hist(g).update(history={"v2": {}}))
    bad("history: from позже until", lambda g: h0(g).update({"from": "2026-10-15"}))
    bad("history: дыра между версиями", lambda g: h0(g).update(until="2026-09-29"))
    bad("history: номер версии не меньше текущей", lambda g: h0(g).update(version=int(g["version"])))
    bad("history: нет гейта G6", lambda g: h0(g)["gates"].pop("G6"))
    bad("history: у гейта нет маршрутов", lambda g: h0(g)["gates"]["G2"].update(routes=[]))
    bad("history: маршрут неизвестного типа", lambda g: h0(g)["gates"]["G1"]["routes"][0].update(type="vibes"))
    c = V.Ctx(root.parent / "no-such-project", TODAY)
    c.g = base
    V.check_folders(c)
    check("нет папки 02_IDEAS → FOLDER×1", [code for code, _ in c.errors] == ["FOLDER"], str(c.errors[:2]))


def run_versions(base: Path):
    """gate.py и смена порогов (ADR-039): Go задним числом через смену версии — отказ до записи, а не откат."""
    root = base / "versions"
    root.mkdir()
    seed(root)
    r = str(root)
    q = lambda fn, argv: _quiet(fn, [*argv, "--today", TODAY])
    q(new_idea.main, ["--root", r, "--slug", "old-bar", "--title", "Порог", "--lane", "B2B", "--source", "selftest",
                      "--date", "2026-10-01"])
    g = L.load_gates(root)
    idea = L.Repo(root).idea("IDEA-005")
    set_card(root, g, idea, vals={"value": "7", "speed": "6", "ceiling": "5", "channel": "5", "fit": "5", "edge": "5"}, ko={})
    q(score.main, ["--root", r, "--idea", "IDEA-005"])       # (7·25 + 6·15 + 5·20 + 5·15 + 5·5 + 5·20)/10 = 56.5
    write_gates(root, lambda x: with_history(x, "2026-11-01", TODAY))     # до вчера планка G1 50, с сегодня — текущая 60
    ev = f"{L.idea_folder(root, g, idea).relative_to(root).as_posix()}/00_CARD.md"
    go = ["--root", r, "--idea", "IDEA-005", "--outcome", "Go", "--route", "screen", "--reviewer", "agent:selftest", "--evidence", ev]
    rc = q(gate_main, [*go, "--date", TODAY])
    check("gate: счёт 56.5 при текущей планке G1 60 — отказ", rc == 2)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = gate_main([*go, "--date", "2026-11-01", "--today", TODAY])
    text = out.getvalue()
    check("gate: тот же Go задним числом под прежней планкой 50 — отказ до записи (ADR-039)",
          rc == 2 and "задним числом" in text and "противоречивым" not in text and not L.Repo(root).log, text[-300:])
    c = V.run_checks(root, TODAY)
    check("versions: после отказов validate — OK", not c.errors, str(c.errors[:3]))


def run_refusals(base: Path):
    """Каждый отказ писателей: команда возвращает 2, а реестр, журнал и виды не меняются ни на байт."""
    root = base / "refusals"
    root.mkdir()
    seed(root)
    (base / "outside.md").write_text("файл вне проекта\n", encoding="utf-8")
    g = L.load_gates(root)
    said = [""]                       # что напечатала последняя команда
    NET = "противоречивым"            # слово из сообщения постусловия (второй слой защиты)

    def w(fn, *argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = fn(["--root", str(root), "--today", TODAY, *argv])
        said[0] = buf.getvalue()
        return rc

    state = lambda: L.snapshot(root, g)
    G2F = ["02_MARKET_RESEARCH.md", "04_COMPETITORS.md", "07_LEGAL_RISK.md"]
    G3F = ["01_HYPOTHESIS.md", "03_CUSTOMER_DISCOVERY.md"]
    DISC = "03_CUSTOMER_DISCOVERY.md"
    OWN = ["--note", "владелец 2026-10-06: «да, идём дальше»"]

    def refused(name, fn, *argv, why=None):
        """Отказать должна предварительная проверка (с понятной причиной и до записи), а не откат после записи.
        why — слова из причины: отказ должен быть именно этим отказом, а не другим (E-886)."""
        before = state()
        rc = w(fn, *argv)
        check(f"отказ: {name}", rc == 2 and state() == before and NET not in said[0] and (why is None or why in said[0]),
              f"rc={rc}, реестр {'не тронут' if state() == before else 'ИЗМЕНЁН'}"
              + (", сработал только откат после записи" if NET in said[0] else "")
              + (f", в причине нет «{why}»" if why and why not in said[0] else ""))

    def ok(name, fn, *argv):
        rc = w(fn, *argv)
        check(f"принято: {name}", rc == 0, f"rc={rc}: " + " | ".join(said[0].strip().splitlines()[-4:]))

    def new(slug, typ="white"):
        w(new_idea.main, "--slug", slug, "--title", slug, "--lane", "B2B", "--source", "selftest", "--type", typ, "--date", "2026-10-01")
        return L.Repo(root).ideas[-1]

    def card(idea, vals=GOOD, ko=None):
        set_card(root, g, idea, vals=vals, ko=ko or {})
        w(score.main, "--idea", idea["id"])

    def ga(idea, outcome, *extra, reviewer="agent:selftest", date="2026-10-02", f="00_CARD.md"):
        ev = ["--evidence", f"02_IDEAS/{idea['id']}-{idea['slug']}/{f}"] if f else []
        return ["--idea", idea["id"], "--outcome", outcome, "--reviewer", reviewer, "--date", date, *extra, *ev]

    ni = ["--title", "x", "--lane", "B2B", "--source", "s"]
    refused("new_idea: невозможная дата 2026-02-30", new_idea.main, "--slug", "x", *ni, "--date", "2026-02-30")
    refused("new_idea: дата в будущем", new_idea.main, "--slug", "x", *ni, "--date", "2026-12-31")
    refused("new_idea: нет источника идеи", new_idea.main, "--slug", "x", "--title", "x", "--lane", "B2B")
    refused("new_idea: неизвестный lane", new_idea.main, "--slug", "x", "--title", "x", "--lane", "B2X", "--source", "s")
    refused("new_idea: неизвестный type", new_idea.main, "--slug", "x", *ni, "--type", "grey")
    refused("new_idea: slug не латиницей", new_idea.main, "--slug", "идея", *ni)
    refused("new_idea: родителя нет в реестре", new_idea.main, "--slug", "x", *ni, "--parent", "IDEA-900")
    refused("new_idea: --adopt без --id", new_idea.main, "--slug", "x", *ni, "--adopt")

    a = new("alpha")
    num_a = str(L.id_num(a["id"]))
    refused("new_idea: --adopt номера, который уже в реестре", new_idea.main, "--slug", "alpha", *ni, "--adopt", "--id", num_a)
    refused("new_idea: номер из зарезервированных (≤ id_floor)", new_idea.main, "--slug", "x", *ni, "--id", "3")
    refused("new_idea: номер уже занят", new_idea.main, "--slug", "x", *ni, "--id", num_a)
    refused("new_idea: --adopt, а папки нет", new_idea.main, "--slug", "zeta", *ni, "--adopt", "--id", "900")
    go1 = lambda *extra, **kw: ga(a, "Go", "--route", "screen", *extra, **kw)
    refused("G1 Go с незаполненной карточкой (6 «?»)", gate_main, *go1())
    card(a, vals=dict(GOOD, value="?", speed="?", ceiling="?", channel="?"))
    refused("G1 Go при 4 «?» (допустимо 3)", gate_main, *go1())
    card(a, vals={k: "1" for k in GOOD})
    refused("G1 Go при оптимистичном счёте 10 < 60", gate_main, *go1())
    card(a, ko={"K4": "FAIL"})
    refused("G1 Go при нокауте FAIL", gate_main, *go1())
    refused("Hold при K4 = FAIL: по on_fail только Kill (V19)", gate_main,
            *ga(a, "Hold", "--note", "ждём", "--review-by", "2026-11-20", f=None), why="on_fail")
    card(a)
    refused("Go без маршрута", gate_main, *ga(a, "Go"))
    refused("Go с маршрутом чужого гейта", gate_main, *ga(a, "Go", "--route", "desk"))
    refused("reviewer не по формату", gate_main, *go1(reviewer="claude"))
    refused("Go без доказательства", gate_main, *go1(f=None))
    refused("доказательство — несуществующий файл", gate_main, *go1("--evidence", "02_IDEAS/nope.md", f=None))
    refused("доказательство — папка", gate_main, *go1("--evidence", "02_IDEAS", f=None))
    refused("доказательство вне проекта", gate_main, *go1("--evidence", "../outside.md", f=None))
    refused("дата решения в будущем", gate_main, *go1(date="2026-12-31"))
    refused("невозможная дата решения 2026-13-45", gate_main, *go1(date="2026-13-45"))
    refused("дата решения раньше создания идеи", gate_main, *go1(date="2026-09-01"))
    refused("Kill без причины", gate_main, *ga(a, "Kill"))
    refused("Hold без даты пересмотра", gate_main, *ga(a, "Hold", "--note", "ждём", f=None))
    refused("Hold с датой пересмотра не позже решения", gate_main, *ga(a, "Hold", "--note", "ждём", "--review-by", "2026-10-02", f=None))
    refused("Resume без Hold", gate_main, *ga(a, "Resume", f=None))
    refused("Pivot с откатом выше пройденного гейта", gate_main, *ga(a, "Pivot", "--note", "x", "--rollback-to", "G3"))
    refused("Pivot с несуществующим гейтом отката", gate_main, *ga(a, "Pivot", "--note", "x", "--rollback-to", "G9"))
    card(a, vals=dict(GOOD, value="11"))
    refused("Go при ошибке в карточке (балл 11)", gate_main, *go1())
    refused("Hold при ошибке в карточке (балл 11): её числа уходят в строку журнала (V3)", gate_main,
            *ga(a, "Hold", "--note", "ждём", "--review-by", "2026-11-20", f=None), why="00_CARD.md: value")
    before = state()
    rc = w(score.main, "--idea", a["id"])
    check("score.py при ошибке карточки: код 1, REFUSED, реестр не тронут (V18)",
          rc == 1 and "REFUSED" in said[0] and state() == before, f"rc={rc}, реестр {'не тронут' if state() == before else 'ИЗМЕНЁН'}")
    card(a)
    cp = L.idea_folder(root, g, a) / "00_CARD.md"
    kept = cp.read_bytes()
    cp.unlink()
    before = state()
    rc = w(score.main, "--idea", a["id"])
    check("score.py без 00_CARD.md: код 1, REFUSED, реестр не тронут", rc == 1 and "REFUSED" in said[0] and state() == before, f"rc={rc}")
    refused("Go без карточки 00_CARD.md", gate_main, *go1("--evidence", "01_BACKLOG/IDEAS.csv", f=None))
    cp.write_bytes(kept)
    refused("решение по неизвестной идее", gate_main, "--idea", "IDEA-900", "--outcome", "Kill", "--reviewer", "agent:selftest", "--note", "x")

    blk = new("black-one", "black")
    card(blk)
    refused("Go для black-идеи", gate_main, *ga(blk, "Go", "--route", "screen"))
    ok("Kill black-идеи агентом на G1", gate_main, *ga(blk, "Kill", "--note", "black: не делаем"))
    refused("решение по закрытой идее", gate_main, *ga(blk, "Hold", "--note", "x", "--review-by", "2026-11-20", f=None, date="2026-10-03"))

    refused("Hold с датой пересмотра, которая уже прошла", gate_main, *ga(a, "Hold", "--note", "ждём", "--review-by", "2026-10-20", f=None))
    ok("Hold агентом", gate_main, *ga(a, "Hold", "--note", "ждём ответ", "--review-by", "2026-11-20", f=None))
    refused("Go во время паузы", gate_main, *go1(date="2026-10-03"))
    card(a, ko={"K2": "FAIL"})
    refused("Resume при K2 = FAIL: по on_fail только Kill / Hold (V19)", gate_main, *ga(a, "Resume", f=None, date="2026-10-03"),
            why="on_fail")
    card(a)
    ok("Resume", gate_main, *ga(a, "Resume", f=None, date="2026-10-03"))
    ok("G1 Go", gate_main, *go1(date="2026-10-04"))
    go2 = lambda: ga(a, "Go", "--route", "desk", date="2026-10-05", f="02_MARKET_RESEARCH.md")
    refused("G2 Go с незаполненными файлами гейта", gate_main, *go2())
    for f in G2F:
        fill(root, g, a, f)
    card(a, vals=dict(GOOD, ceiling="?", channel="?", fit="?"))
    refused("G2 Go при 3 «?» и пессимистичном счёте 40.5 < 50", gate_main, *go2())
    card(a, ko={"K5": "OPEN"})
    refused("G2 Go при нокауте OPEN (нужно PASS)", gate_main, *go2())
    card(a, vals=dict(GOOD, value="2", speed="2"))
    refused("G2 Go при пессимистичном счёте 43.5 < 50 (без «?», edge 5)", gate_main, *go2())
    card(a, vals=dict(GOOD, edge="2"))
    refused("G2 Go при edge 2 < 4 (больше 25 конкурентов, доминант или бесплатная замена)", gate_main, *go2())
    card(a, vals=dict(GOOD, edge="?"))
    refused("G2 Go при edge «?» (= 0: конкуренты не посчитаны)", gate_main, *go2())
    card(a)
    ok("G2 Go", gate_main, *go2())

    def hyp(idea, **nums):
        """Дописать числа гипотезы XYZ: скрипт берёт последнее заполненное значение каждого ключа."""
        p = L.idea_folder(root, g, idea) / L.HYP_FILE
        p.write_text(p.read_text(encoding="utf-8") + "".join(f"- {k}: {v}\n" for k, v in nums.items()), encoding="utf-8")

    for f in G3F:
        fill(root, g, a, f, nums=False)                    # 01_HYPOTHESIS.md пока без чисел XYZ
    g3 = lambda *extra, **kw: ga(a, *extra, date="2026-10-06", f=DISC, **kw)
    I10 = ("--route", "interviews", "--k", "10", "--n", "10")
    refused("G3 interviews: в 01_HYPOTHESIS.md нет чисел XYZ", gate_main, *g3("Go", *I10, *OWN, reviewer="owner"))
    hyp(a, buyers_needed=2000, segment_size=1000)
    refused("G3 interviews: buyers_needed > segment_size — не хватит всего сегмента", gate_main, *g3("Go", *I10, *OWN, reviewer="owner"))
    hyp(a, buyers_needed=400)                              # X = 40 % → при n = 10 нужно 8
    refused("G3 interviews: 6 из 10 при X = 40 % (Wilson 31.3 % < 40 %)", gate_main,
            *g3("Go", "--route", "interviews", "--k", "6", "--n", "10", *OWN, reviewer="owner"))
    hyp(a, buyers_needed=50)                               # X = 5 % → планка 20 %
    refused("G3 Go от агента (решает владелец)", gate_main, *g3("Go", *I10))
    refused("G3 Go от имени владельца без его слов", gate_main, *g3("Go", *I10, reviewer="owner"))
    refused("G3: 9 интервью — меньше минимума 10", gate_main, *g3("Go", "--route", "interviews", "--k", "9", "--n", "9", *OWN, reviewer="owner"))
    refused("G3: k больше n", gate_main, *g3("Go", "--route", "interviews", "--k", "11", "--n", "10", *OWN, reviewer="owner"))
    refused("G3: маршрут-доля без чисел", gate_main, *g3("Go", "--route", "interviews", *OWN, reviewer="owner"))
    refused("G3 interviews: 4 из 10 при X = 5 % (Wilson 16.8 % < 20 %)", gate_main,
            *g3("Go", "--route", "interviews", "--k", "4", "--n", "10", *OWN, reviewer="owner"))
    refused("G3: 2 оплаты — меньше 3", gate_main, *g3("Go", "--route", "paid", "--k", "2", *OWN, reviewer="owner"))
    refused("G3 requests: 2 запроса из 10 — нужно k ≥ 3", gate_main,
            *g3("Go", "--route", "requests", "--k", "2", "--n", "10", *OWN, reviewer="owner"))
    refused("G3 requests: 3 из 300 — Wilson 0.34 % < 0.5 %", gate_main,
            *g3("Go", "--route", "requests", "--k", "3", "--n", "300", *OWN, reviewer="owner"))
    pp_file = "07_EVIDENCE/2026-10-05-public-purchases.csv"
    pp_path = L.idea_folder(root, g, a) / pp_file
    pp = lambda k, f=pp_file: ga(a, "Go", "--route", "public_purchases", "--k", str(k), *OWN, reviewer="owner",
                                 date="2026-10-06", f=f)
    write_pp(pp_path, PP_GOOD)
    refused("G3 public_purchases: среди доказательств нет таблицы .csv", gate_main, *pp(5, f=DISC))
    refused("G3 public_purchases: нет target_price_usd в 01_HYPOTHESIS.md", gate_main, *pp(5))
    hyp(a, target_price_usd=100)
    write_pp(pp_path, [r[:5] + r[6:] for r in PP_GOOD], cols=[c for c in PP_COLS if c != "offers"])
    refused("G3 public_purchases: в таблице не те колонки (нет offers)", gate_main, *pp(5))
    for why, row6 in PP_BAD.items():
        write_pp(pp_path, PP_GOOD + [row6])
        refused(f"G3 public_purchases: {why} — строка не засчитана, k 6 ≠ пересчёту 5", gate_main, *pp(6))
    write_pp(pp_path, [r[:4] + [p] + r[5:] for r, p in zip(PP_GOOD, ["50", "60", "70", "80", "90"])])
    refused("G3 public_purchases: медиана цены 70 < target_price_usd 100", gate_main, *pp(5))
    write_pp(pp_path, [r[:5] + [o] + r[6:] for r, o in zip(PP_GOOD, ["2", "1", "", "", ""])])
    refused("G3 public_purchases: заявок известно у 2 покупок < 3", gate_main, *pp(5))
    write_pp(pp_path, [r[:5] + [o] + r[6:] for r, o in zip(PP_GOOD, ["4", "4", "5", "", ""])])
    refused("G3 public_purchases: медиана заявок 4 > 3", gate_main, *pp(5))
    write_pp(pp_path, PP_GOOD[:4] + [PP_GOOD[4][:4] + ["2 doors x $650"] + PP_GOOD[4][5:]])      # ADR-054, V5
    refused("G3 public_purchases: цена «2 doors x $650» не засчитана — не одно число", gate_main, *pp(5),
            why="цена не одно число")
    write_pp(pp_path, [PP_GOOD[0]] * 5)
    refused("G3 public_purchases: пять копий одной покупки — одна покупка", gate_main, *pp(5), why="повтор покупки")
    write_pp(pp_path, PP_GOOD + [PP_GOOD[0][:5] + ["4"] + PP_GOOD[0][6:]])
    refused("G3 public_purchases: одна покупка дважды с разным числом заявок — сверить с первоисточником", gate_main,
            *pp(5), why="одна покупка, а заявок")
    write_pp(pp_path, PP_GOOD)
    pp2 = "07_EVIDENCE/2026-10-05-public-purchases-2.csv"
    write_pp(L.idea_folder(root, g, a) / pp2, PP_GOOD)
    refused("G3 public_purchases: две таблицы .csv в доказательствах — считается одна", gate_main, *pp(5),
            "--evidence", f"02_IDEAS/{a['id']}-{a['slug']}/{pp2}", why="таблицы .csv")
    hyp(a, target_price_usd="2 doors x $650")
    refused("G3 public_purchases: target_price_usd «2 doors x $650» — не число, планки нет", gate_main, *pp(5),
            why="нет target_price_usd")
    hyp(a, target_price_usd=100)
    pp_tb = lambda gg: next(r for r in gg["gates"]["G3"]["routes"] if r["id"] == "public_purchases")["table"]
    chain = ["Acme Hotels LLC", "ACME HOTELS, INC.", "acme hotels", "The Acme Hotels", "Acme  Hotels"]
    write_pp(pp_path, [r[:1] + [b] + r[2:] for r, b in zip(PP_GOOD, chain)])
    write_gates(root, lambda gg: (pp_tb(gg).update(buyers_min=2), gg)[1])
    refused("G3 public_purchases: одна сеть под пятью написаниями — один покупатель < buyers_min 2", gate_main, *pp(5),
            why="разных покупателей 1")
    write_gates(root, lambda gg: (pp_tb(gg).pop("buyers_min"), gg)[1])
    refused("G3 Pivot агентом (решает владелец)", gate_main, *g3("Pivot", "--note", "другой сегмент"))
    refused("G3 Kill без урока в DECISION.md", gate_main, *g3("Kill", *OWN, reviewer="owner"))
    check("после отказа в Kill на G3 создан шаблон DECISION.md", (L.idea_folder(root, g, a) / "DECISION.md").exists())
    ok("Inconclusive №1", gate_main, *g3("Inconclusive", "--note", "мало интервью"))
    ok("Inconclusive №2", gate_main, *g3("Inconclusive", "--note", "мало интервью"))
    refused("третий Inconclusive подряд", gate_main, *g3("Inconclusive", "--note", "мало интервью"))

    bs = [new(f"beta-{i}") for i in range(5)]
    for b in bs:
        card(b)
        ok(f"G1 Go {b['id']} (desk)", gate_main, *ga(b, "Go", "--route", "screen", date="2026-10-07"))
    c = new("gamma")
    card(c)
    refused("G1 Go при заполненном WIP desk (5/5)", gate_main, *ga(c, "Go", "--route", "screen", date="2026-10-07"))
    fill(root, g, a, "DECISION.md")
    refused("Pivot с откатом в заполненную WIP-группу desk", gate_main,
            *ga(a, "Pivot", "--rollback-to", "G1", *OWN, reviewer="owner", date="2026-10-08", f="DECISION.md"))
    ok("G3 Go владельцем: 5 из 10 при X = 5 % (Wilson 23.7 % ≥ 20 %)", gate_main,
       *ga(a, "Go", "--route", "interviews", "--k", "5", "--n", "10", *OWN, reviewer="owner", date="2026-10-08", f=DISC))

    g4 = lambda *extra: ga(a, "Go", *extra, *OWN, reviewer="owner", date="2026-10-09", f="06_EXPERIMENTS/_README.md")
    P3 = ("--route", "payments", "--k", "3", "--n", "40")
    refused("G4 Go без протокола эксперимента", gate_main, *g4(*P3))
    p = write_exp(root, g, a)
    p.write_text(p.read_text(encoding="utf-8").replace("- budget_usd: 150\n", "- budget_usd: TBD\n"), encoding="utf-8")
    refused("G4 Go с неполным протоколом (бюджет не указан)", gate_main, *g4(*P3))
    p.write_text(p.read_text(encoding="utf-8").replace("- budget_usd: TBD\n", "- budget_usd: 1500\n"), encoding="utf-8")
    refused("G4: протокол с budget_usd 1500 больше потолка G4 1000", gate_main, *g4(*P3))
    write_exp(root, g, a)
    refused("G4: 0 заказов по маршруту po", gate_main, *g4("--route", "po", "--k", "0"))
    refused("G4 payments: без n (знаменатель протокола)", gate_main, *g4("--route", "payments", "--k", "3"))
    refused("G4 payments: n = 2 меньше k = 3", gate_main, *g4("--route", "payments", "--k", "3", "--n", "2"))
    refused("G4: маршрута conversion больше нет (ADR-034)", gate_main, *g4("--route", "conversion", "--k", "8", "--n", "400"))

    b0 = bs[0]
    for f in G2F:
        fill(root, g, b0, f)
    ok("G2 Go второй идеи", gate_main, *ga(b0, "Go", "--route", "desk", date="2026-10-09", f="02_MARKET_RESEARCH.md"))
    for f in G3F:
        fill(root, g, b0, f)
    b3 = lambda **kw: ga(b0, "Go", "--route", "interviews", "--k", "9", "--n", "10", date="2026-10-10", f=DISC, **kw)
    refused("G3 Go при занятом WIP validation (1/1)", gate_main, *b3(reviewer="owner"), *OWN)

    card(bs[1], ko={"K2": "FAIL"})
    ok("Hold идеи из desk при K2 = FAIL: on_fail допускает Hold", gate_main,
       *ga(bs[1], "Hold", "--note", "пауза", "--review-by", "2026-11-20", f=None, date="2026-10-10"))
    card(bs[1])
    ok("G1 Go в освободившееся место", gate_main, *ga(c, "Go", "--route", "screen", date="2026-10-10"))
    d = new("delta")
    card(d)
    ok("G1 Go: desk снова 5/5", gate_main, *ga(d, "Go", "--route", "screen", date="2026-10-10"))
    refused("Resume в заполненную WIP-группу", gate_main, *ga(bs[1], "Resume", f=None, date="2026-10-11"))
    with mutate(root, [LOG_CSV, "01_BACKLOG/IDEAS.md", "01_BACKLOG/PIPELINE.md"]):
        append(root, LOG_CSV, date="2026-10-11", id=d["id"], rev="1", gate="G2", outcome="Resume", reviewer="agent:selftest")
        refused("решение, когда журнал по идее уже противоречив", gate_main,
                *ga(d, "Inconclusive", "--note", "мало данных", date="2026-10-12"))

    tree = lambda: sorted(x.relative_to(root).as_posix() for d in ("02_IDEAS", L.INPUTS_REL) for x in (root / d).rglob("*"))
    before, files = state(), tree()
    orig = gate.check
    gate.check = lambda repo, idea, st, args, problems: st.passed + 1     # имитация дыры в предварительных проверках
    try:
        rc = w(gate_main, *b3())                                          # G3 Go от агента при занятом WIP
    finally:
        gate.check = orig
    check("постусловие: запись, которую пропустили проверки, откатывается целиком (CSV, виды, созданные файлы)",
          rc == 2 and NET in said[0] and state() == before and tree() == files, f"rc={rc}")
    def busy(*args, **kw):
        raise L.RegistryError("имитация: вид открыт другой программой")

    for name, fn, argv in (
            ("gate.py", gate_main, ga(c, "Hold", "--note", "пауза", "--review-by", "2026-11-20", f=None, date="2026-10-12")),
            ("new_idea.py", new_idea.main, ["--slug", "omega", "--title", "omega", "--lane", "B2B", "--source", "selftest",
                                            "--date", "2026-10-12"])):
        before, files = state(), tree()
        orig = L.write_views
        L.write_views = busy                 # сбой посреди записи: CSV уже записаны, виды — нет
        try:
            rc = w(fn, *argv)
        finally:
            L.write_views = orig
        check(f"сбой посреди записи ({name}): реестр, журнал и файлы возвращены, команда — REFUSED",
              rc == 2 and state() == before and tree() == files, f"rc={rc}")
    end = V.run_checks(root, TODAY)
    check("отказы: в конце реестр без ошибок", not end.errors, str(end.errors[:3]))


def run_journal_v2(base: Path):
    """Журнал v2 (ADR-055): кто решил, прогноз до исхода, копия входов — отказы gate.py и дефекты validate.py."""
    root = base / "journal_v2"
    root.mkdir()
    seed(root)
    g = L.load_gates(root)
    said = [""]

    def w(fn, *argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = fn(["--root", str(root), "--today", TODAY, *argv])
        said[0] = buf.getvalue()
        return rc

    snaps = lambda: sorted(x.as_posix() for x in (root / L.INPUTS_REL).rglob("*")) if (root / L.INPUTS_REL).exists() else []
    state = lambda: (L.snapshot(root, g), snaps())

    def refused(name, *argv, why):
        before = state()
        rc = w(gate.main, *argv)
        check(f"журнал v2, отказ: {name}", rc == 2 and state() == before and why in said[0] and "противоречивым" not in said[0],
              f"rc={rc}; " + " | ".join(said[0].strip().splitlines()[-3:]))

    def defect(name, code, txt, fn, rels=(LOG_CSV,)):
        with mutate(root, list(rels)):
            fn()
            errs = V.run_checks(root, TODAY).errors
        check(f"журнал v2, дефект «{name}» → {code}", any(c == code and txt in m for c, m in errs),
              f"ошибки: {[(c, m[:90]) for c, m in errs][:4]}")

    w(new_idea.main, "--slug", "vtwo", "--title", "vtwo", "--lane", "B2B", "--source", "selftest", "--date", "2026-10-01")
    idea = L.Repo(root).ideas[-1]
    rel = lambda f: f"02_IDEAS/{idea['id']}-{idea['slug']}/{f}"
    set_card(root, g, idea, vals=GOOD, ko={})
    w(score.main, "--idea", idea["id"])
    go = ["--idea", idea["id"], "--outcome", "Go", "--route", "screen", "--reviewer", "agent:selftest",
          "--date", "2026-10-02", "--evidence", rel("00_CARD.md")]
    refused("Go без прогноза", *go, why="--p-order: вероятность")
    refused("прогноз 1.5", *go, "--p-order", "1.5", why="--p-order 1.5: нужно число строго между 0 и 1")
    refused("прогноз nan", *go, "--p-order", "nan", why="строго между 0 и 1")
    refused("прогноз 0 — уверенность, а не прогноз", *go, "--p-order", "0", why="--p-order 0.0: нужно число строго")
    refused("прогноз −0.1", *go, "--p-order", "-0.1", why="--p-order -0.1: нужно число строго")
    refused("срок прогноза не позже даты решения", *go, "--p-order", "0.2", "--p-by", "2026-10-02", why="--p-by 2026-10-02")
    refused("срок прогноза — не дата", *go, "--p-order", "0.2", "--p-by", "2026-13-45", why="--p-by 2026-13-45")
    refused("срок прогноза дальше 730 дней", *go, "--p-order", "0.2", "--p-by", "2028-10-02", why="не позже 2028-10-01")
    refused("решение владельца при --reviewer агента", *go, "--p-order", "0.2", "--decided-by", "owner",
            why="записывают с --reviewer owner")
    refused("агент записал решение другого агента", *go, "--p-order", "0.2", "--decided-by", "agent:other",
            why="агент записывает только своё решение")
    bad_lines = [b"", b"x" * 64 + b"  a.md\n", b"0" * 64 + b"  a.md", b"0" * 64 + b"  ../a.md\n",
                 b"0" * 64 + b"  C:/a.md\n", b"0" * 64 + b"  a\\b.md\n", b"0" * 64 + b"  /a.md\n", b"0" * 64 + b"  a//b.md\n"]
    check("журнал v2: MANIFEST — только «<sha256>  путь\\n», путь без «..», «\\», диска и ведущей «/»",
          L.read_manifest(b"0" * 64 + b"  a/b.md\n") == [("0" * 64, "a/b.md")]
          and all(L.read_manifest(x) is None for x in bad_lines[1:]), "")
    try:
        L.inputs_manifest(root, ["02_IDEAS/../00_META/GATES.yaml"])
        unsafe = "принят"
    except L.RegistryError as e:
        unsafe = str(e)
    try:
        L.write_inputs(root, b"m\n", {"../escape.md": b"x"})
        escape = "записано"
    except L.RegistryError as e:
        escape = str(e)
    check("журнал v2: вход с «..» не попадает в MANIFEST, а копия — за папку копии",
          "без «..»" in unsafe and "вне папки" in escape and not (root / "01_BACKLOG/escape.md").exists(), f"{unsafe} | {escape}")
    big = root / rel("08_BIG.md")
    big.write_bytes(b"x" * (L.INPUTS_MAX_BYTES + 1))
    refused("входы решения больше предела", *go, "--p-order", "0.2", "--evidence", rel("08_BIG.md"), why="сводка, а не выгрузка")
    big.unlink()
    real_rb = Path.read_bytes

    def locked(self):                   # карточка занята другой программой: чтение входа падает (ADR-057)
        if self.name == "00_CARD.md" and L.INPUTS_REL not in self.as_posix():
            raise PermissionError(13, "файл занят (selftest)")
        return real_rb(self)
    Path.read_bytes = locked
    try:
        refused("вход решения не читается — отказ с причиной, а не трейсбек", *go, "--p-order", "0.2", why="не читается")
    except OSError as e:                # старый код: трейсбек вместо отказа — FAIL, а не обрыв всего набора
        check("журнал v2, отказ: вход решения не читается — отказ с причиной, а не трейсбек", False, f"{type(e).__name__}: {e}")
    finally:
        Path.read_bytes = real_rb

    card0 = (root / rel("00_CARD.md")).read_bytes()
    rc = w(gate.main, *go[:-1], str((root / rel("00_CARD.md")).resolve()), "--p-order", "0.2")   # путь — абсолютный
    r = rows(root, LOG_CSV)[-1]
    snap = L.inputs_folder(root, r["inputs_sha256"] or "-")
    man = (snap / L.INPUTS_MANIFEST).read_bytes() if (snap / L.INPUTS_MANIFEST).is_file() else b""
    check("журнал v2: Go пишет кто решил, прогноз со сроком +180 дней и копию входов с хешами; абсолютный путь "
          "доказательства записан от корня проекта, живая карточка цела",
          rc == 0 and r["evidence"] == rel("00_CARD.md") and (root / rel("00_CARD.md")).read_bytes() == card0
          and r["decided_by"] == "agent:selftest" and r["p_order"] == "0.2" and r["p_by"] == "2027-03-31"
          and hashlib.sha256(man).hexdigest() == r["inputs_sha256"] and (snap / rel("00_CARD.md")).read_bytes() == card0
          and f"{hashlib.sha256(card0).hexdigest()}  {rel('00_CARD.md')}\n" in man.decode("utf-8"),
          f"rc={rc}; {said[0].strip()[-200:]}")
    set_card(root, g, idea, vals=dict(GOOD, edge="2"))         # карточку правят после решения
    w(score.main, "--idea", idea["id"])
    errs = V.run_checks(root, TODAY).errors
    check("журнал v2: правка карточки после решения не ломает строку — её входы в копии", not errs, f"{errs[:3]}")
    set_card(root, g, idea, vals=GOOD)
    w(score.main, "--idea", idea["id"])

    hold = ["--idea", idea["id"], "--outcome", "Hold", "--reviewer", "owner", "--note", "владелец 2026-10-03: «реши сам»",
            "--review-by", "2026-11-20", "--date", "2026-10-03", "--p-order", "0.05"]
    refused("--reviewer owner без --decided-by", *hold, why="--decided-by owner (решил сам)")
    refused("--decided-by не по формату", *hold, "--decided-by", "claude", why="--decided-by: owner или agent:<имя>")
    rc = w(gate.main, *hold, "--decided-by", "agent:selftest")
    r = rows(root, LOG_CSV)[-1]
    check("журнал v2: решение, порученное владельцем агенту, отличимо от решения владельца",
          rc == 0 and r["reviewer"] == "owner" and r["decided_by"] == "agent:selftest", f"rc={rc}; {said[0].strip()[-200:]}")
    resume = ["--idea", idea["id"], "--outcome", "Resume", "--reviewer", "agent:selftest", "--date", "2026-10-04"]
    refused("прогноз у Resume", *resume, "--p-order", "0.1", why="Resume — событие, а не решение")
    rc = w(gate.main, *resume)
    r = rows(root, LOG_CSV)[-1]
    check("журнал v2: Resume — событие: без прогноза, но с копией входов",
          rc == 0 and r["p_order"] == r["p_by"] == "" and bool(L.SHA256_RE.match(r["inputs_sha256"])), f"rc={rc}")
    for f in ("02_MARKET_RESEARCH.md", "04_COMPETITORS.md", "07_LEGAL_RISK.md"):
        fill(root, g, idea, f)
    g2go = ["--idea", idea["id"], "--outcome", "Go", "--route", "desk", "--reviewer", "agent:selftest",
            "--date", "2026-10-05", "--evidence", rel("02_MARKET_RESEARCH.md"), "--p-order", "0.1"]
    real_wb, calls = Path.write_bytes, [0]

    def flaky(self, data):              # вторая запись в копию входов падает: «диск полон»
        if L.INPUTS_REL in self.as_posix():
            calls[0] += 1
            if calls[0] == 2:
                raise RuntimeError("сбой записи копии (selftest)")
        return real_wb(self, data)
    before = state()
    Path.write_bytes = flaky
    try:
        rc = w(gate.main, *g2go)
    finally:
        Path.write_bytes = real_wb
    check("журнал v2: сбой посреди записи копии входов — копия убрана, всё как было",
          rc == 2 and calls[0] >= 2 and state() == before and "всё возвращено как было" in said[0],
          f"rc={rc}; calls={calls[0]}; {said[0].strip()[-160:]}")
    rc = w(gate.main, *g2go)
    check("журнал v2: G2 Go принят", rc == 0, said[0].strip()[-200:])

    w(new_idea.main, "--slug", "vkill", "--title", "vkill", "--lane", "B2B", "--source", "selftest", "--date", "2026-10-01")
    idea2 = L.Repo(root).ideas[-1]
    set_card(root, g, idea2, vals=GOOD, ko={})
    w(score.main, "--idea", idea2["id"])
    kill = ["--idea", idea2["id"], "--outcome", "Kill", "--reviewer", "agent:selftest", "--date", "2026-10-02",
            "--evidence", f"02_IDEAS/{idea2['id']}-{idea2['slug']}/00_CARD.md", "--note", "синтетика: K4"]
    refused("прогноз у Kill", *kill, "--p-order", "0.1", why="Kill закрывает идею")
    rc = w(gate.main, *kill)
    r = rows(root, LOG_CSV)[-1]
    check("журнал v2: Kill без прогноза — исход «нет» уже известен (ADR-056)",
          rc == 0 and r["outcome"] == "Kill" and r["p_order"] == r["p_by"] == "" and r["decided_by"] == "agent:selftest",
          f"rc={rc}; {said[0].strip()[-200:]}")

    is_go = lambda gn: (lambda r: r["gate"] == gn and r["outcome"] == "Go")
    g1 = [x for x in rows(root, LOG_CSV) if is_go("G1")(x)][0]
    s1 = L.inputs_folder(root, g1["inputs_sha256"])
    s1rel = s1.relative_to(root).as_posix()
    defect("копию карточки правили после решения", "INPUTS", "хеш не совпадает с MANIFEST",
           lambda: (s1 / rel("00_CARD.md")).write_bytes(b"edge 10"), rels=[f"{s1rel}/{rel('00_CARD.md')}"])
    defect("MANIFEST копии правили", "INPUTS", "хеш не равен inputs_sha256",
           lambda: (s1 / L.INPUTS_MANIFEST).write_bytes(man + b"\n"), rels=[f"{s1rel}/{L.INPUTS_MANIFEST}"])
    defect("файл копии удалён", "INPUTS", "нет файла копии",
           lambda: (s1 / rel("00_CARD.md")).unlink(), rels=[f"{s1rel}/{rel('00_CARD.md')}"])
    gone = s1.with_name(s1.name + "-x")
    os.replace(s1, gone)
    try:
        errs = V.run_checks(root, TODAY).errors
    finally:
        os.replace(gone, s1)
    check("журнал v2, дефект «нет папки копии входов» → INPUTS", any(c == "INPUTS" and "нет копии входов" in m for c, m in errs), f"{errs[:3]}")
    defect("доказательства строки нет в копии", "INPUTS", "нет в копии входов",
           lambda: edit(root, LOG_CSV, is_go("G1"), evidence=f"{rel('00_CARD.md')};{rel('02_MARKET_RESEARCH.md')}"))
    defect("счёт строки не равен карточке из копии", "INPUTS", "счёт строки",
           lambda: edit(root, LOG_CSV, is_go("G1"), score_lo="61"))
    defect("прогноз nan", "FORECAST", "p_order", lambda: edit(root, LOG_CSV, is_go("G1"), p_order="nan"))
    defect("прогноз 1.2", "FORECAST", "p_order", lambda: edit(root, LOG_CSV, is_go("G1"), p_order="1.2"))
    defect("срок прогноза раньше решения", "FORECAST", "p_by", lambda: edit(root, LOG_CSV, is_go("G1"), p_by="2026-09-30"))
    defect("решил владелец, а записал агент", "DECIDER", "decided_by owner", lambda: edit(root, LOG_CSV, is_go("G1"), decided_by="owner"))
    defect("decided_by не по формату", "DECIDER", "нужно owner или agent", lambda: edit(root, LOG_CSV, is_go("G1"), decided_by="claude"))
    defect("строка без полей v2 после строк v2", "SCHEMA", "нет полей журнала v2",
           lambda: append(root, LOG_CSV, date="2026-10-06", id=idea["id"], rev="1", gate="G3", outcome="Hold",
                          reviewer="agent:selftest", review_by="2026-11-20", note="без полей v2"))
    defect("прогноз 0", "FORECAST", "строго между 0 и 1", lambda: edit(root, LOG_CSV, is_go("G1"), p_order="0"))
    defect("срок прогноза = дата решения", "FORECAST", "p_by '2026-10-02'", lambda: edit(root, LOG_CSV, is_go("G1"), p_by="2026-10-02"))
    defect("срок прогноза дальше 730 дней", "FORECAST", "не позже 2028-10-01",
           lambda: edit(root, LOG_CSV, is_go("G1"), p_by="2028-10-02"))
    defect("прогноз у Kill", "FORECAST", "прогноза нет", lambda: edit(root, LOG_CSV, lambda x: x["outcome"] == "Kill", p_order="0.1"))
    defect("агент записал решение другого агента", "DECIDER", "агент записывает только своё решение",
           lambda: edit(root, LOG_CSV, is_go("G1"), decided_by="agent:other"))
    defect("доказательство убрали из строки — в копии лишний файл", "INPUTS", "лишний файл в копии входов",
           lambda: edit(root, LOG_CSV, is_go("G2"), evidence=rel("00_CARD.md")))
    g2r = [x for x in rows(root, LOG_CSV) if is_go("G2")(x)][0]
    ev_row = dict(date="2026-10-06", id=idea["id"], rev="1", gate="G3", outcome="Go", route="paid", k="3",
                  reviewer="owner", decided_by="owner", note="владелец 2026-10-06: «да»",
                  evidence=rel("02_MARKET_RESEARCH.md"), inputs_sha256=g2r["inputs_sha256"])
    defect("прогноз у самой строки-события", "FORECAST", "прогноза нет",
           lambda: append(root, LOG_CSV, **ev_row, p_order="0.5", p_by="2027-01-01"))
    defect("прогноз после события", "FORECAST", "прогноза нет",
           lambda: (append(root, LOG_CSV, **ev_row),
                    append(root, LOG_CSV, **dict(ev_row, date="2026-10-07", gate="G4", outcome="Hold", route="", k="",
                                                 review_by="2026-11-20", p_order="0.5", p_by="2027-01-01"))))
    inputs = root / L.INPUTS_REL
    away = inputs.with_name(inputs.name + "-away")
    with mutate(root, [LOG_CSV]):       # G3 по доле: k = 0 из 20 — порог не пройден ни по копии, ни по сегодняшним файлам
        append(root, LOG_CSV, **dict(ev_row, route="interviews", k="0", n="20", p_order="0.2", p_by="2027-01-01"))
        priv = V.run_checks(root, TODAY)
        os.replace(inputs, away)
        try:
            pub = V.run_checks(root, TODAY)
            (root / L.PRIVATE_MARKER).parent.mkdir(parents=True, exist_ok=True)
            (root / L.PRIVATE_MARKER).write_text("selftest\n", encoding="utf-8")
            lost = V.run_checks(root, TODAY)
        finally:
            (root / L.PRIVATE_MARKER).unlink(missing_ok=True)
            os.replace(away, inputs)
    th = lambda cx: [m for c, m in cx.errors if c == "THRESHOLD" and "interviews" in m]
    check("журнал v2: строку v2 по доле проверяют по копии входов, а без папки копий (открытая копия) — не по "
          "сегодняшним файлам: одно предупреждение, без ошибок INPUTS",
          bool(th(priv)) and not th(pub) and not [c for c, _ in pub.errors if c == "INPUTS"]
          and sum(c == "INPUTS" for c, _ in pub.warns) == 1, f"{th(priv)[:1]} | {th(pub)[:1]} | {pub.warns[:2]}")
    check("журнал v2: в рабочем репозитории (есть приватный MANIFEST.yaml) нет папки копий → INPUTS",
          any(c == "INPUTS" and "рабочий репозиторий" in m for c, m in lost.errors), f"{lost.errors[:3]}")

    def forged_edge():                  # копия входов, где у карточки edge 3: G2 desk требует ≥ 4
        set_card(root, g, idea, vals=dict(GOOD, edge="3"))
        m, files = L.inputs_manifest(root, [rel("00_CARD.md"), rel("02_MARKET_RESEARCH.md")])
        sha, made, dirs = L.write_inputs(root, m, files)
        forged.extend([made, dirs])
        edit(root, LOG_CSV, is_go("G2"), inputs_sha256=sha)
    forged: list = []
    defect("в копии карточки edge 3 < 4 (criteria_min G2 — по копии, а не по сегодняшней карточке)", "THRESHOLD",
           "карточка из копии входов", forged_edge, rels=[LOG_CSV, rel("00_CARD.md")])
    if forged:
        L.restore({}, forged[0], forged[1])
    orphan = f"{L.INPUTS_REL}/0123456789abcdef"
    defect("папка копии входов без строки журнала (остаток сбоя)", "INPUTS", "без строки журнала",
           lambda: ((root / orphan).mkdir(), (root / orphan / "x.md").write_bytes(b"x")), rels=[orphan])
    extra = f"{s1rel}/{rel('99_EXTRA.md')}"
    defect("файл на диске в копии входов сверх MANIFEST", "INPUTS", "сверх MANIFEST",
           lambda: (root / extra).write_bytes(b"x"), rels=[extra])

    p = root / LOG_CSV
    old = p.read_bytes()
    try:
        L.write_csv(p, L.LOG_COLS[:-len(L.LOG_V2_COLS)], [])
        try:
            L.read_csv(p, L.LOG_COLS)
            msg = ""
        except L.RegistryError as e:
            msg = str(e)
    finally:
        p.write_bytes(old)
    check("журнал старого формата (без колонок v2) → отказ с подсказкой", "старый формат" in msg and "ADR-055" in msg, msg[:120])
    errs = V.run_checks(root, TODAY).errors
    check("журнал v2: после всех дефектов проект снова чист", not errs, f"{errs[:3]}")
    import calibrate_gates as CG
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = CG.selfcheck()
    check("calibrate_gates: цензура, Brier против базовой частоты, «не откалибровано» (selfcheck)", rc == 0,
          buf.getvalue().strip()[-200:])


def run_opportunity(root: Path):
    """Интеграция отдельного радара в общий validate.py; детали схемы — его --selfcheck."""
    radar = root / O.RADAR_REL
    try:
        round_dir = O.create_round(root, "synthetic", "Синтетический opportunity-раунд", "agent:selftest", TODAY)
        draft = V.run_checks(root, TODAY)
        warn_codes = {code for code, _ in draft.warns}
        check("opportunity: пустой черновик — WARN, не ERROR",
              not draft.errors and "OPPORTUNITY" in warn_codes, f"{draft.errors[:2]} {draft.warns[:2]}")

        row = {key: "" for key in O.OBS_COLS}
        row.update(
            observation_id="OBS-001", observed_at="2026-11-01", captured_at=TODAY,
            trigger="synthetic change", user_role="operator", buyer_role="manager", payer_role="employer",
            current_action="manual work", channel_hint="change event", sampling_frame="synthetic frame",
            source_ref="https://example.com/source", source_date="2026-11-01", source_event_id="event-1",
            measurement_type="D2", fact_or_inference="fact", claim="Observed synthetic action",
        )
        O.atomic_write(round_dir / "observations.csv", O.csv_text(O.OBS_COLS, [row]))
        broken = V.run_checks(root, TODAY)
        check("opportunity: данные без freeze → OPPORTUNITY",
              {code for code, _ in broken.errors} == {"OPPORTUNITY"}, str(broken.errors[:3]))
    finally:
        if radar.exists():
            shutil.rmtree(radar)


def run_git(base: Path):
    """Проверки git в validate.py (ADR-034, E-895): во временном git-репозитории каждая ловит свой дефект, имён не печатает."""
    c = V.run_checks(base / "synthetic", TODAY)
    check("git: корень проекта не в git — только WARN GIT, без ошибок",
          not c.errors and "GIT" in {w for w, _ in c.warns}, f"{c.errors[:2]} {c.warns[:2]}")
    if shutil.which("git") is None:
        check("git: нет git в PATH — проверки GIT_IGNORED / PRIVATE_* не протестированы", False)
        return
    root = base / "gitrepo"
    root.mkdir()
    seed(root)
    r = str(root)
    q = lambda fn, *argv: _quiet(fn, ["--root", r, "--today", TODAY, *argv])
    q(new_idea.main, "--slug", "git-case", "--title", "git", "--lane", "B2B", "--source", "selftest", "--date", "2026-10-01")
    g = L.load_gates(root)
    idea = L.Repo(root).ideas[-1]
    set_card(root, g, idea, vals=GOOD, ko={})
    q(score.main, "--idea", idea["id"])
    folder = L.idea_folder(root, g, idea).relative_to(root).as_posix()
    pp = f"{folder}/07_EVIDENCE/2026-10-01-public-purchases.csv"
    write_pp(root / pp, PP_GOOD)
    rc = q(gate_main, "--idea", idea["id"], "--outcome", "Go", "--route", "screen", "--reviewer", "agent:selftest",
           "--evidence", f"{folder}/00_CARD.md", "--evidence", pp, "--date", "2026-10-02")
    check("git: проект создан писателями (G1 Go с таблицей .csv среди доказательств)", rc == 0)
    names_rel = g["registry"]["private_names_file"]
    names = "# синтетический список\nТестимя\nZorblax\n"
    secrets = ("Тестимя", "тестимя", "Zorblax", "Quuxowner")
    ignore = ("*.csv\n!01_BACKLOG/IDEAS.csv\n!01_BACKLOG/GATE_LOG.csv\n!01_BACKLOG/DECISION_INPUTS/**\n"
              "!02_IDEAS/*/07_EVIDENCE/*public-purchases*.csv\n"
              + "".join(f"{d}\n" for d in g["registry"]["private_dirs"]))
    (root / names_rel).parent.mkdir(parents=True, exist_ok=True)
    git = lambda *a: subprocess.run(["git", "-C", r, *a], capture_output=True, text=True, encoding="utf-8", errors="replace")
    made: list[Path] = []

    def reset():
        for p in made:
            p.unlink(missing_ok=True)
        made.clear()
        (root / ".gitignore").write_text(ignore, encoding="utf-8")
        (root / names_rel).write_text(names, encoding="utf-8")
        git("rm", "-r", "-q", "--cached", ".")
        git("add", "-A")

    git("init", "-q")
    git("config", "user.name", "Synth Quuxowner")
    git("config", "user.email", "selftest@example.invalid")
    git("config", "core.autocrlf", "false")
    reset()
    MINE = {"GIT", "FORCE_ADDED", "PRIVATE_NAME"}
    c = V.run_checks(root, TODAY)
    check("git: чистый репозиторий — validate OK, без WARN GIT / FORCE_ADDED / PRIVATE_NAME",
          not c.errors and not MINE & {w for w, _ in c.warns}, f"{c.errors[:2]} {c.warns[:3]}")

    def hide(rel):
        with (root / ".gitignore").open("a", encoding="utf-8") as f:
            f.write(rel + "\n")
        git("rm", "-q", "--cached", rel)

    def force(rel, text="x\n"):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        made.append(p)
        git("add", "-f", rel)

    def gcase(name, expect, act, warn=None):
        act()
        c = V.run_checks(root, TODAY)
        got, warns = codes(c), {w for w, _ in c.warns}
        said = " ".join(m for _, m in c.errors + c.warns)
        leaked = any(s in said for s in secrets)
        check(f"git: {name} → {'/'.join(sorted(expect)) or 'OK'}{' + WARN ' + warn if warn else ''}",
              got == set(expect) and (warn is None or warn in warns) and not leaked,
              f"получено {sorted(got) or 'OK'}, WARN {sorted(warns)}" + (" — НАПЕЧАТАНО ИМЯ" if leaked else ""))
        reset()

    gcase("журнал решений скрыт .gitignore", {"GIT_IGNORED"}, lambda: hide(g["registry"]["gate_log_csv"]))
    sha = L.Repo(root).log[-1]["inputs_sha256"]          # копия таблицы .csv из входов G1 — последняя строка MANIFEST
    copy_rel = f"{L.INPUTS_REL}/{sha[:16]}/" + (L.inputs_folder(root, sha) / L.INPUTS_MANIFEST).read_text(
        encoding="utf-8").splitlines()[-1].split("  ", 1)[1]
    gcase("файл копии входов скрыт .gitignore (E-895)", {"GIT_IGNORED"}, lambda: hide(copy_rel))
    gcase("таблица-доказательство .csv скрыта .gitignore", {"GIT_IGNORED"}, lambda: hide(pp))
    gcase("git add -f файла из _derived/", {"PRIVATE_TRACKED"}, lambda: force("03_RESEARCH/CLAUDE_ARCHIVE/_derived/chat.md"))
    gcase("имя из списка (другой регистр) в отслеживаемом .md", {"PRIVATE_NAME"}, lambda: force("notes.md", "встреча: тестимя одобрил\n"))
    gcase("фамилия из git config user.name в отслеживаемом .py", {"PRIVATE_NAME"}, lambda: force("07_SYSTEM/x.py", "# автор: Quuxowner\n"))
    gcase("имя внутри другого слова — не совпадение", set(), lambda: force("notes.md", "Тестимяшка и ZorblaxCorp\n"))
    gcase("список имён в git", {"PRIVATE_NAME", "PRIVATE_TRACKED"}, lambda: git("add", "-f", names_rel))
    gcase("git add -f скрытого файла — только WARN", set(), lambda: force("03_RESEARCH/data.csv", "a,b\n"), warn="FORCE_ADDED")
    gcase("нет списка имён — только WARN", set(), lambda: (root / names_rel).unlink(), warn="PRIVATE_NAME")

    def untracked(rel, text):
        p = root / rel
        p.write_text(text, encoding="utf-8")
        made.append(p)

    # ADR-048: полное имя из отслеживаемого AUTHORS публично только в README*.md корня
    gcase("полное имя из AUTHORS в README.md корня — не находка", set(),
          lambda: (force("AUTHORS", "Synth Quuxowner\n"), force("README.md", "Автор: Synth Quuxowner\n")))
    gcase("то же имя из AUTHORS в другом файле", {"PRIVATE_NAME"},
          lambda: (force("AUTHORS", "Synth Quuxowner\n"), force("notes.md", "Автор: Synth Quuxowner\n")))
    gcase("AUTHORS не в git — имя в README.md не прощается", {"PRIVATE_NAME"},
          lambda: (untracked("AUTHORS", "Synth Quuxowner\n"), force("README.md", "Автор: Synth Quuxowner\n")))


def run_cost(base: Path):
    """Учёт затрат (C19, ADR-057): cost_log.py add проверяет строку до записи, validate.py COST — каждую строку файла."""
    root = base / "cost"
    root.mkdir()
    seed(root)
    _quiet(new_idea.main, ["--root", str(root), "--today", TODAY, "--slug", "cost", "--title", "cost", "--lane", "B2B",
                           "--source", "selftest", "--date", "2026-10-01"])
    iid = L.Repo(root).ideas[-1]["id"]
    p, out = root / cost_log.COST_REL, [""]

    def w(cmd, *argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cost_log.main([cmd, "--root", str(root), "--today", TODAY, *argv])
        out[0] = buf.getvalue()
        return rc

    def args(**kw):
        d = {"prompt": "8", "ideas": iid, "tokens": "5000", "usd": "0", "note": "синтетика", "date": "2026-10-03", **kw}
        return [x for k, v in d.items() for x in (f"--{k}", v)]

    rc = w("add", *args(prompt="7", ideas="SYSTEM", tokens="120000", usd="0.0862", note="синтетика: панель", date="2026-10-02"))
    check("учёт затрат: add пишет заголовок и строку", rc == 0 and p.read_text(encoding="utf-8").splitlines()
          == ["date,prompt,ideas,tokens,usd,note", "2026-10-02,7,SYSTEM,120000,0.0862,синтетика: панель"], out[0][-200:])

    def refused(name, why, **kw):
        before = p.read_bytes()
        rc = w("add", *args(**kw))
        check(f"учёт затрат, отказ: {name}", rc == 2 and p.read_bytes() == before and why in out[0]
              and "ничего не записано" in out[0], f"rc={rc}; {out[0].strip()[-200:]}")
    refused("промпт уже записан", "уже записан", prompt="7")
    refused("идеи нет в IDEAS.csv", "IDEA-999 нет в IDEAS.csv", ideas="IDEA-999")
    refused("SYSTEM вместе с идеей", "без повторов", ideas=f"SYSTEM;{iid}")
    refused("usd со знаком доллара", "без «$»", usd="$5")
    refused("tokens не целое", "целое ≥ 0", tokens="-1")
    refused("note пуст", "note пуст", note=" ")
    refused("дата в будущем", "в будущем", date="2026-12-01")
    refused("дата раньше предыдущей строки", "раньше предыдущей строки", date="2026-10-01")
    refused("номер промпта не по формату", "сначала цифры", prompt="abc")
    refused("дата — не дата", "настоящая дата", date="2026-13-45")
    rc = w("add", *args())
    check("учёт затрат: строка на идею принята", rc == 0, out[0][-200:])
    rc = w("report")
    check("учёт затрат: report — по промптам, по идеям, события на 100K токенов",
          rc == 0 and "| 2026-10-02 | 7 | SYSTEM | 120,000 | 0.0862 |" in out[0] and f"| {iid} | 5,000 | 0.0000 | 0 | 0 |" in out[0]
          and "на 100K записанных токенов: 0.000." in out[0], out[0][-300:])
    check("учёт затрат: чистый файл — validate без COST", "COST" not in codes(V.run_checks(root, TODAY)))

    def vdef(name, why, text):
        with mutate(root, [cost_log.COST_REL]):
            p.write_bytes(p.read_bytes() + text.encode("utf-8"))
            errs = V.run_checks(root, TODAY).errors
        check(f"учёт затрат, дефект «{name}» → COST", any(c == "COST" and why in m for c, m in errs), f"{errs[:3]}")
    vdef("usd nan, дописано руками", "usd 'nan'", "2026-10-04,9,SYSTEM,1,nan,руками\n")
    vdef("повтор промпта, дописано руками", "8 уже записан", "2026-10-04,8,SYSTEM,1,0,руками\n")
    with mutate(root, [cost_log.COST_REL]):
        p.write_text("date;prompt;ideas;tokens;usd;note\n", encoding="utf-8")
        errs = V.run_checks(root, TODAY).errors
    check("учёт затрат, дефект «заголовок через ;» → COST", any(c == "COST" and "колонки" in m for c, m in errs), f"{errs[:3]}")


def run_append_only(base: Path):
    """Журнал решений и учёт затрат только дописываются (ADR-057): validate.py сверяет их с историей git."""
    if shutil.which("git") is None:
        check("дописывание: нет git в PATH — APPEND_ONLY не протестирован", False)
        return
    root = base / "append"
    root.mkdir()
    seed(root)
    r = str(root)
    q = lambda fn, *argv: _quiet(fn, ["--root", r, "--today", TODAY, *argv])
    q(new_idea.main, "--slug", "app", "--title", "app", "--lane", "B2B", "--source", "selftest", "--date", "2026-10-01")
    g = L.load_gates(root)
    idea = L.Repo(root).ideas[-1]
    set_card(root, g, idea, vals=GOOD, ko={})
    q(score.main, "--idea", idea["id"])
    card = f"{L.idea_folder(root, g, idea).relative_to(root).as_posix()}/00_CARD.md"
    q(gate_main, "--idea", idea["id"], "--outcome", "Go", "--route", "screen", "--reviewer", "agent:selftest",
      "--evidence", card, "--date", "2026-10-02")
    _quiet(cost_log.main, ["add", "--root", r, "--today", TODAY, "--prompt", "1", "--ideas", "SYSTEM", "--tokens", "1000",
                           "--usd", "0", "--note", "синтетика", "--date", "2026-10-02"])
    git = lambda *a: subprocess.run(["git", "-C", r, *a], capture_output=True, text=True, encoding="utf-8", errors="replace")
    for a in (("init", "-q"), ("config", "user.name", "Synth Zyxappend"), ("config", "user.email", "selftest@example.invalid"),
              ("config", "core.autocrlf", "false")):
        git(*a)
    COST = cost_log.COST_REL
    ap = lambda c: [m for code, m in c.errors if code == "APPEND_ONLY"]
    c = V.run_checks(root, TODAY)
    check("дописывание: коммитов нет — только WARN APPEND_ONLY", not ap(c) and "APPEND_ONLY" in {x for x, _ in c.warns},
          f"{c.errors[:2]} {c.warns[:3]}")
    git("add", "-A")
    git("commit", "-q", "-m", "s1")
    c = V.run_checks(root, TODAY)
    check("дописывание: после коммита — validate чист, без WARN APPEND_ONLY",
          not c.errors and "APPEND_ONLY" not in {x for x, _ in c.warns}, f"{c.errors[:2]} {c.warns[:3]}")

    def case(name, act, want, rels=(LOG_CSV, COST)):
        with mutate(root, list(rels)):
            act()
            got = ap(V.run_checks(root, TODAY))
        ok = all(any(x in m for m in got) for x in want) if want else not got
        check(f"дописывание: {name} → {'APPEND_ONLY' if want else 'без APPEND_ONLY'}", ok, f"{got[:2]}")
    case("правка прогноза в старой строке журнала", lambda: edit(root, LOG_CSV, lambda x: True, p_order="0.3"),
         ["GATE_LOG.csv: запись №1 (строка 2) в версии «рабочая копия»", "изменены поля p_order"])
    case("последняя строка журнала удалена", lambda: save_rows(root, LOG_CSV, rows(root, LOG_CSV)[:-1]),
         ["GATE_LOG.csv: запись №1", "записи нет"])
    case("новая строка дописана в конец", lambda: append(root, LOG_CSV, date="2026-10-03", id=idea["id"], rev="1",
                                                             gate="G2", outcome="Hold", reviewer="agent:selftest"), [])
    case("правка старой строки учёта затрат", lambda: (root / COST).write_bytes((root / COST).read_bytes().replace(b",1000,", b",999,")),
         ["COST_LOG.csv: запись №1", "изменены поля tokens"])
    case("учёт затрат удалён", lambda: (root / COST).unlink(), ["COST_LOG.csv: запись №1", "записи нет"])
    edit(root, LOG_CSV, lambda x: True, p_order="0.3")
    git("commit", "-q", "-am", "s2: правка старой строки без validate")
    marker = root / L.PRIVATE_MARKER
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("selftest\n", encoding="utf-8")
    try:
        work = ap(V.run_checks(root, TODAY))
        marker.unlink()
        public = ap(V.run_checks(root, TODAY))
        marker.write_text("selftest\n", encoding="utf-8")
        git("revert", "--no-edit", "HEAD")
        fixed = ap(V.run_checks(root, TODAY))
    finally:
        marker.unlink(missing_ok=True)
    s1 = git("rev-parse", "--short=7", "HEAD~2").stdout.strip()
    check("дописывание: правка уже в коммите — рабочий репозиторий ловит её по истории git",
          any(f"принятой «{s1}»" in m and "изменены поля p_order" in m for m in work), f"{work[:2]}")
    check("дописывание: открытая копия (нет приватного MANIFEST.yaml) сверяет только HEAD — правки публикации не ошибка",
          not public, f"{public[:2]}")
    check("дописывание: правка возвращена следующим коммитом (git revert) — ошибки нет", not fixed, f"{fixed[:2]}")


def run_publish(base: Path):
    """publish_open.py (ADR-047): белый список, правки строк, скан и публикация в локальный bare-репозиторий."""
    import publish_open as P
    names_rel, mail = "secret/names.txt", "1+synth@users.noreply.github.com"
    manifest = {"version": 1, "public_repo": "business-idei-open",
                "names_file": names_rel, "private_words": "(?i)тайнослов",
                "include": ["README.md", "AGENTS.md", "AUTHORS", "docs/"], "exclude": ["secret/", "MEMORY.md"],
                "templates": {"LICENSE": "07_SYSTEM/public_copy/LICENSE", "MEMORY.md": "07_SYSTEM/public_copy/MEMORY.md"},
                "edits": [{"path": "AGENTS.md", "old": "риск: штраф, тайнослово", "new": "риск: штраф"}], "allow": []}
    base_files = {"README.md": "# синтетика\nзвоните (213) 555-0199; https://www.epa.gov/risk-management-perchloroethylene-pce\n",
                  "AGENTS.md": "риск: штраф, тайнослово\nпуть: C:\\Users\\<user>\\x\n", "docs/a.md": "почта x@example.invalid\n",
                  "MEMORY.md": "личная память\n", "secret/notes.md": "Тестимя и тайнослово\n",
                  "AUTHORS": "# авторы (ADR-048)\nSynth Quuxowner\n",
                  "07_SYSTEM/public_copy/LICENSE": "MIT\nCopyright (c) 2026 Synth Quuxowner\n",
                  "07_SYSTEM/public_copy/MEMORY.md": "# MEMORY (шаблон)\n"}
    n = [0]

    def g(d: Path, *a):
        return subprocess.run(["git", "-C", str(d), *a], capture_output=True, text=True, encoding="utf-8", check=True)

    def src_repo(extra=None, man=None, names=True, drop=()) -> Path:
        n[0] += 1
        src = base / f"pub-src-{n[0]}"
        m = copy.deepcopy(manifest)
        m.update(man or {})
        files = {**base_files, **(extra or {}), "07_SYSTEM/public_copy/MANIFEST.yaml":
                 L.yaml.safe_dump(m, allow_unicode=True, sort_keys=False)}
        for rel in drop:
            files.pop(rel)
        for rel, text in files.items():
            (src / rel).parent.mkdir(parents=True, exist_ok=True)
            (src / rel).write_text(text, encoding="utf-8", newline="\n")
        subprocess.run(["git", "init", "-q", str(src)], check=True)
        for k, v in (("user.name", "Synth Quuxowner"), ("user.email", "synth@example.invalid"), ("core.autocrlf", "false")):
            g(src, "config", k, v)
        g(src, "add", "-A")
        g(src, "commit", "-q", "-m", "synthetic")
        if names:
            (src / names_rel).write_text("# список\nТестимя\n", encoding="utf-8")
        return src

    def run(argv) -> tuple[int, str, set]:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = P.main(argv)
        lines = [x for x in buf.getvalue().splitlines() if x.strip()]
        codes = {x.split()[0] for x in lines if x.split()[0].isupper() and x.split()[0] not in ("VERDICT:", "WARN")}
        return rc, (lines[-1] if lines else ""), codes

    def build(src: Path, expect: set, name: str, out: Path | None = None):
        out = out or base / f"pub-out-{n[0]}"
        rc, last, codes = run(["--root", str(src), "build", "--out", str(out)])
        check(f"publish_open build: {name}", codes == expect and (rc == 0) == (not expect), f"rc {rc}, {sorted(codes)}, {last}")
        return out

    out = build(src_repo(), set(), "чистая копия — VERDICT OK")
    check("publish_open: исключённое не вышло, шаблоны и правка на месте, манифест не в копии",
          not (out / "secret").exists() and not (out / "07_SYSTEM/public_copy").exists()
          and (out / "LICENSE").read_text(encoding="utf-8") == "MIT\nCopyright (c) 2026 Synth Quuxowner\n"
          and (out / "MEMORY.md").read_text(encoding="utf-8") == "# MEMORY (шаблон)\n"
          and "тайнослов" not in (out / "AGENTS.md").read_text(encoding="utf-8"))
    build(src_repo({"new/x.md": "x\n"}), {"UNCLASSIFIED"}, "файл вне include и exclude")
    build(src_repo({"docs/b.md": "встреча: ТЕСТИМЯшка\n"}), {"NAME"}, "имя из списка внутри слова, другой регистр")
    build(src_repo({"docs/b.md": "# автор: quuxowner\n"}), {"NAME"}, "фамилия из git config user.name")
    # образцы собираются при запуске: целиком в тексте теста они сами были бы находками сканера копии
    build(src_repo({"docs/b.md": "C:\\Users\\" + "quux\\file.md\n"}), {"ACCT_PATH"}, "путь с учётной записью")
    build(src_repo({"docs/b.md": "пишите a.b@" + "gmail.com\n"}), {"EMAIL"}, "настоящий e-mail")
    build(src_repo({"docs/b.md": "(310) 555-" + "1234\n"}), {"PHONE"}, "телефон не из вымышленного 555-01xx")
    build(src_repo({"docs/b.md": "token ghp_" + "a" * 36 + "\n"}), {"SECRET"}, "форма ключа GitHub")
    build(src_repo({"docs/b.md": "это тайнослово\n"}), {"WORD"}, "слово из private_words")
    build(src_repo({"docs/b.md": "это тайнослово\n"}, {"allow": [{"path": "docs/b.md", "sha256": P.line_sha("это тайнослово")}]}),
          set(), "то же слово в строке из allow (путь + sha256)")
    build(src_repo({"docs/b.md": "Тестимя\n"}, {"allow": [{"path": "docs/b.md", "sha256": P.line_sha("Тестимя")}]}),
          {"NAME"}, "allow не снимает имя")
    build(src_repo({"AGENTS.md": "риск: другой\n"}), {"EDIT"}, "исходной строки правки нет")
    build(src_repo(man={"include": ["README.md", "AGENTS.md", "AUTHORS", "docs/", "MEMORY.md"], "exclude": ["secret/"]}),
          {"CONFLICT"}, "шаблон и файл с одним путём")
    build(src_repo(man={"include": ["README.md", "AGENTS.md", "AUTHORS", "docs/", "07_SYSTEM/"]}), set(),
          "папка манифеста не выходит даже из include")
    build(src_repo({"docs/x.bin": "a\0b"}), {"BINARY"}, "двоичный файл")
    s = src_repo()
    build(s, {"CONFIG"}, "--out внутри рабочего репозитория", out=s / "copy")
    build(src_repo(names=False), {"CONFIG"}, "нет списка имён — не собирает")
    # ADR-048: полное имя из AUTHORS прощается только в AUTHORS, LICENSE и README*.md корня, и только оно само
    build(src_repo({"README.md": "лицензия MIT, автор — Synth Quuxowner\n"}), set(), "полное имя автора из AUTHORS в README.md")
    build(src_repo({"docs/b.md": "автор — Synth Quuxowner\n"}), {"NAME"}, "имя автора из AUTHORS в другом файле")
    build(src_repo({"README.md": "автор — Synth Quuxowner, ревью — Тестимя\n"}), {"NAME"}, "другое имя в строке с автором")
    build(src_repo({"README.md": "автор — Quuxowner\n"}), {"NAME"}, "фамилия автора без полного имени")
    build(src_repo({"07_SYSTEM/public_copy/LICENSE": "MIT\n"}), {"AUTHOR"}, "LICENSE не называет автора из AUTHORS")
    build(src_repo(drop=("AUTHORS",)), {"CONFIG"}, "нет AUTHORS — не собирает")
    s = src_repo()
    for remote_name, expect in (("other.git", {"WRONG_REMOTE"}), ("business-idei-open.git", set())):
        bare, clone = base / "pub-remote" / remote_name, base / f"pub-clone-{remote_name}" / "copy"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
        subprocess.run(["git", "clone", "-q", str(bare), str(clone)], check=True, capture_output=True)
        rc, last, codes = run(["--root", str(s), "publish", "--repo", str(clone), "--push", "--email", mail, "--no-tests"])
        check(f"publish_open publish: origin {remote_name}", codes == expect and (rc == 0) == (not expect), f"rc {rc}, {sorted(codes)}, {last}")
    who = g(bare, "log", "-1", "--format=%an <%ae> / %cn <%ce>").stdout.strip()
    check("publish_open: в «GitHub» один коммит от автора из AUTHORS с адресом noreply",
          who == f"Synth Quuxowner <{mail}> / Synth Quuxowner <{mail}>"
          and g(bare, "rev-list", "--count", "main").stdout.strip() == "1", who)
    g(clone, "-c", "user.name=X", "-c", "user.email=x@example.invalid", "commit", "-q", "--allow-empty", "-m", "чужой коммит")
    rc, last, codes = run(["--root", str(s), "scan", str(clone), "--git", "--email", mail])
    check("publish_open scan --git: коммит от другого автора — IDENTITY", codes == {"IDENTITY"} and rc == 1, f"{sorted(codes)}, {last}")
    # ADR-048: смена автора. Публикация поверх коммита прежнего автора падает IDENTITY; --replace-history заменяет
    # всю историю одним коммитом и не затирает чужой коммит, появившийся на «GitHub» после последнего fetch
    s2 = src_repo({"AUTHORS": "Synth Newauthor\n", "07_SYSTEM/public_copy/LICENSE": "MIT\nCopyright (c) 2026 Synth Newauthor\n"})
    clone2, other = base / "pub-clone-2" / "copy", base / "pub-clone-3" / "copy"
    for d in (clone2, other):  # без core.autocrlf=false Windows перепишет LF в CRLF, и клон покажется грязным
        subprocess.run(["git", "clone", "-q", "-c", "core.autocrlf=false", str(bare), str(d)], check=True, capture_output=True)

    def pub(*extra):  # весь вывод: отказ должен быть именно отказом push, а не другой ошибкой (E-886)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = P.main(["--root", str(s2), "publish", "--repo", str(clone2), "--push", "--email", mail, "--no-tests", *extra])
        text = buf.getvalue()
        got = {x.split()[0] for x in text.splitlines() if x.strip() and x.split()[0].isupper() and x.split()[0] not in ("VERDICT:", "WARN")}
        return rc, text, got

    rc, last, codes = pub()
    # NAME — имя прежнего автора в старых LICENSE и AUTHORS: в AUTHORS его больше нет, значит, оно снова личное
    check("publish_open publish: новый автор поверх коммита прежнего — IDENTITY и NAME, push не было",
          codes == {"IDENTITY", "NAME"} and rc == 1 and g(bare, "rev-list", "--count", "main").stdout.strip() == "1", f"{sorted(codes)}, {last[-300:]}")
    g(other, "-c", "user.name=X", "-c", "user.email=x@example.invalid", "commit", "-q", "--allow-empty", "-m", "чужой коммит на GitHub")
    g(other, "push", "-q", "origin", "HEAD:refs/heads/main")
    rc, last, codes = pub("--replace-history")
    check("publish_open --replace-history: на «GitHub» чужой коммит после fetch — push отклонён (lease)",
          codes == {"CONFIG"} and rc == 2 and "CONFIG  git push" in last
          and g(bare, "log", "-1", "--format=%s", "main").stdout.strip() == "чужой коммит на GitHub", f"rc {rc}, {sorted(codes)}, {last[-300:]}")
    g(clone2, "fetch", "-q", "origin")
    rc, last, codes = pub("--replace-history")
    who = g(bare, "log", "--format=%an <%ae> / %cn <%ce>", "main").stdout.strip()
    check("publish_open --replace-history: после fetch — VERDICT OK, на «GitHub» один коммит нового автора",
          rc == 0 and not codes and who == f"Synth Newauthor <{mail}> / Synth Newauthor <{mail}>", f"rc {rc}, {sorted(codes)}, {who}")


def _rmtree(path: Path):
    """Удалить временную папку; файлы .git в Windows бывают только для чтения."""
    def onexc(fn, p, exc):
        try:
            os.chmod(p, stat.S_IWRITE)
            fn(p)
        except OSError:
            pass
    shutil.rmtree(path, onexc=onexc)


def _quiet(fn, argv) -> int:
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(argv)


def main(argv=None) -> int:
    L.setup_stdout()
    ap = argparse.ArgumentParser(description="Самопроверка операционки")
    ap.add_argument("--keep", action="store_true", help="не удалять временную папку")
    a = ap.parse_args(argv)
    for (k, n), (lo, hi) in {(5, 100): (0.02154, 0.11175), (6, 10): (0.3127, 0.8318), (16, 20): (0.5840, 0.9193)}.items():
        w = L.wilson(k, n)
        check(f"Wilson {k}/{n} = [{lo:.1%}, {hi:.1%}] (эталон: SciPy binomtest wilson, сверено 2026-11-02)", abs(w[0] - lo) < 6e-4 and abs(w[1] - hi) < 6e-4,
              f"{w[0]:.4f}–{w[1]:.4f}")
    base = Path(tempfile.mkdtemp(prefix="bi-selftest-"))
    try:
        root = base / "synthetic"
        root.mkdir()
        seed(root)
        b = Builder(root)
        for i, profile in enumerate(PROFILES):
            b.add(int(b.g["registry"]["id_floor"]) + 1 + i, profile)
        b.save()
        c = V.run_checks(root, TODAY)
        st = L.project(b.ideas, b.log, b.g)
        cnt = {s: sum(1 for x in st.values() if x.state == s) for s in ("active", "hold", "launched", "killed")}
        check(f"синтетика: 200 идей ({cnt}), журнал {len(b.log)} записей — validate OK", len(b.ideas) == 200 and not c.errors,
              str(c.errors[:5]))
        check("синтетика: максимальный номер у закрытой идеи, следующий свободный — +1",
              st[b.ideas[-1]["id"]].state == "killed"
              and L.next_id_number(root, b.g, b.ideas, b.log) == L.id_num(b.ideas[-1]["id"]) + 1)
        v1 = L.render_views(root, b.g, b.ideas, b.log, st)
        v2 = L.render_views(root, b.g, b.ideas, b.log, L.project(b.ideas, b.log, b.g))
        check("виды детерминированы (два рендера совпадают)", v1 == v2)
        rc, last = cli(["--root", str(root), "--today", TODAY])
        check("CLI на чистой синтетике: VERDICT: OK", rc == 0 and last == "VERDICT: OK", last)
        with mutate(root, [LOG_CSV, "01_BACKLOG/IDEAS.md", "01_BACKLOG/PIPELINE.md"]):
            append(root, LOG_CSV, **dict(date="2026-10-25", id=b.by_profile["inbox_scored"][2], rev="1", gate="G1",
                                         outcome="Go", route="screen", reviewer="agent:synth", score_lo="67.5",
                                         score_hi="67.5", unknowns="0", knockout="PASS",
                                         evidence=L.idea_folder(root, b.g, b.idea_by_id[b.by_profile["inbox_scored"][2]])
                                         .relative_to(root).as_posix() + "/00_CARD.md"))
            rc, last = cli(["--root", str(root), "--today", TODAY, "--write-views"])
        check("CLI на синтетике с превышенным WIP: VERDICT: FAIL (WIP×1)", rc == 1 and last == "VERDICT: FAIL (WIP×1)", last)
        run_defects(root, b)
        run_writers(base)
        run_refusals(base)
        run_versions(base)
        run_journal_v2(base)
        run_cost(base)
        run_policy(root)
        run_opportunity(root)
        run_git(base)
        run_append_only(base)
        run_publish(base)
    finally:
        if a.keep:
            print(f"временная папка оставлена: {base}")
        else:
            _rmtree(base)
    bad = [x for x in RESULTS if not x[1]]
    for name, ok, detail in RESULTS:
        print(f"{'PASS' if ok else 'FAIL'}  {name}" + ("" if ok else f"  — {detail}"))
    print(f"SELFTEST: {'OK' if not bad else 'FAIL'} ({len(RESULTS) - len(bad)}/{len(RESULTS)})")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
