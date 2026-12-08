#!/usr/bin/env python3
"""Evidence-first слой до G0: протокол раунда, факты и производный вид кандидатов.

Команды:
  new       создать пустой ROUND-NNN-slug;
  freeze    зафиксировать SHA манифеста после его отдельного Git-коммита;
  build     пересобрать candidates.csv из candidates.yaml;
  validate  проверить один или все раунды;
  --selfcheck  прогнать изолированные проверки на временном Git-репозитории.

Скрипт не создаёт идеи и не меняет GATES.yaml. Канон — ADR-042.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import io
import json
import math
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

try:
    import yaml
except ImportError:  # pragma: no cover — проект уже требует PyYAML
    yaml = None


REPO = Path(__file__).resolve().parents[2]
RADAR_REL = Path("03_RESEARCH/OPPORTUNITY_RADAR")
ROUNDS_REL = RADAR_REL / "rounds"

OBS_COLS = [
    "observation_id", "observed_at", "captured_at", "trigger", "user_role", "buyer_role",
    "payer_role", "current_action", "amount_usd", "time_cost_hours", "frequency_per_year",
    "vendor", "channel_hint", "sampling_frame", "source_ref", "source_date", "source_event_id",
    "measurement_type", "fact_or_inference", "claim", "notes",
]

CANDIDATE_KEYS = [
    "candidate_id", "title", "lane", "trigger", "user_role", "buyer_role", "payer_role", "job",
    "current_workaround", "outcome", "channel", "edge", "evidence_ids", "nearest_rejected_idea",
    "archive_search_ref", "difference_axes", "cheapest_falsifier", "status", "risk_summary",
    "rejection_reason",
]

CANDIDATE_CSV_COLS = [
    "candidate_id", "title", "lane", "trigger", "user_role", "buyer_role", "payer_role", "job",
    "current_workaround", "outcome", "channel", "edge", "evidence_ids", "evidence_count",
    "independent_sources", "max_measurement_type", "nearest_rejected_idea", "archive_search_ref",
    "difference_axes", "cheapest_falsifier", "status", "risk_summary", "rejection_reason",
]

TRIGGERS = {"breakdown", "change", "growth", "transaction", "recurring_admin", "obligation"}
PAYERS = {
    "recipient", "employer", "insurer_lender_landlord", "vendor_platform_manufacturer",
    "franchisor_association", "government",
}
LANES = {"white", "gray", "radical"}
STATUSES = {"draft", "rejected", "ready_for_g0"}
DIFFERENCE_AXES = {
    "trigger", "user", "buyer", "payer", "job", "workaround", "outcome", "channel", "edge", "geography",
}
LEVELS = {f"D{i}": i for i in range(7)}

ROUND_DIR_RE = re.compile(r"^(ROUND-(\d{3,}))-([a-z0-9]+(?:-[a-z0-9]+)*)$")
ROUND_ID_RE = re.compile(r"^ROUND-\d{3,}$")
OBS_ID_RE = re.compile(r"^OBS-\d{3,}$")
CANDIDATE_ID_RE = re.compile(r"^CAN-\d{3,}$")
CELL_ID_RE = re.compile(r"^CELL-\d{2,}$")
IDEA_ID_RE = re.compile(r"^IDEA-\d{3,}$")
OWNER_RE = re.compile(r"^(owner|agent:[A-Za-z0-9._-]+)$")
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)
PHONE_RE = re.compile(r"(?<!\d)(?:\+?1[ .-])?(?:\(\d{3}\)[ .-]?|\d{3}[ .-])\d{3}[ .-]\d{4}(?!\d)")


@dataclass
class Result:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def E(self, code: str, message: str):
        self.errors.append(f"[{code}] {message}")

    def W(self, code: str, message: str):
        self.warnings.append(f"[{code}] {message}")

    def merge(self, other: "Result"):
        self.errors.extend(other.errors)
        self.warnings.extend(other.warnings)


def setup_stdout():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass


def today_iso() -> str:
    return dt.date.today().isoformat()


def valid_date(value: str) -> bool:
    try:
        return dt.date.fromisoformat(str(value)).isoformat() == str(value)
    except (TypeError, ValueError):
        return False


def finite_number(value, *, integer: bool = False, minimum: float | None = None):
    if isinstance(value, bool):
        return None
    try:
        number = int(value) if integer else float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(float(number)) or (minimum is not None and number < minimum):
        return None
    if integer and str(value).strip() not in (str(number), f"{number}.0"):
        return None
    return number


def atomic_write(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def csv_text(columns: list[str], rows: list[dict]) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=columns, lineterminator="\n", extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow({key: row.get(key, "") for key in columns})
    return out.getvalue()


def read_csv(path: Path, columns: list[str], result: Result, label: str) -> list[dict]:
    if not path.is_file():
        result.E("FILE", f"{label}: нет {path.name}")
        return []
    try:
        reader = csv.DictReader(io.StringIO(path.read_text(encoding="utf-8-sig")))
    except OSError as exc:
        result.E("FILE", f"{label}: {type(exc).__name__}: {exc}")
        return []
    if reader.fieldnames != columns:
        result.E("CSV_SCHEMA", f"{label}: колонки {reader.fieldnames!r} != {columns!r}")
        return []
    rows = []
    for row in reader:
        if None in row:
            result.E("CSV_SCHEMA", f"{label}:{reader.line_num}: лишние значения")
            continue
        rows.append({key: (value or "").strip() for key, value in row.items()})
    return rows


def yaml_text(value) -> str:
    if yaml is None:
        raise RuntimeError("нет PyYAML")
    return yaml.safe_dump(value, allow_unicode=True, sort_keys=False, width=100)


def read_yaml(path: Path, result: Result, label: str):
    if yaml is None:
        result.E("DEPENDENCY", "нет PyYAML")
        return None
    if not path.is_file():
        result.E("FILE", f"{label}: нет {path.name}")
        return None
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        result.E("YAML", f"{label}: {type(exc).__name__}: {exc}")
        return None


def canonical_text_bytes(value: bytes) -> bytes:
    """Git может менять LF/CRLF на Windows; hash должен защищать смысловой текст, а не checkout-режим."""
    text = value.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    return text.encode("utf-8")


def manifest_sha(path: Path) -> str:
    return hashlib.sha256(canonical_text_bytes(path.read_bytes())).hexdigest()


def _git(root: Path, *args: str, binary: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, text=not binary,
        encoding=None if binary else "utf-8", errors=None if binary else "replace", timeout=60,
    )


def git_root_ok(root: Path) -> bool:
    try:
        proc = _git(root, "rev-parse", "--show-toplevel")
        return proc.returncode == 0 and Path(proc.stdout.strip()).resolve() == root.resolve()
    except (OSError, subprocess.SubprocessError):
        return False


def rel_posix(path: Path, root: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


def head_has(root: Path, relative: str) -> bool:
    return _git(root, "cat-file", "-e", f"HEAD:{relative}").returncode == 0


def head_file(root: Path, commit: str, relative: str) -> bytes | None:
    proc = _git(root, "show", f"{commit}:{relative}", binary=True)
    return proc.stdout if proc.returncode == 0 else None


def protocol_inputs_empty(root: Path, commit: str, round_dir: Path) -> bool:
    """В protocol_commit каркас уже существует, но ни одного факта/вывода ещё нет."""
    blobs = {}
    for name in ("observations.csv", "candidates.yaml", "candidates.csv"):
        blob = head_file(root, commit, rel_posix(round_dir / name, root))
        if blob is None:
            return False
        try:
            blobs[name] = canonical_text_bytes(blob).decode("utf-8")
        except UnicodeError:
            return False
    try:
        obs = list(csv.DictReader(io.StringIO(blobs["observations.csv"])))
        obs_header = next(csv.reader(io.StringIO(blobs["observations.csv"])), [])
        view = list(csv.DictReader(io.StringIO(blobs["candidates.csv"])))
        view_header = next(csv.reader(io.StringIO(blobs["candidates.csv"])), [])
        candidate_data = yaml.safe_load(blobs["candidates.yaml"])
    except (csv.Error, yaml.YAMLError):
        return False
    return (
        obs_header == OBS_COLS and not obs
        and view_header == CANDIDATE_CSV_COLS and not view
        and candidate_data == {"schema_version": 1, "candidates": []}
    )


def clean_against_head(root: Path, relative: str) -> bool:
    return _git(root, "diff", "--quiet", "HEAD", "--", relative).returncode == 0


def load_lock(path: Path, result: Result) -> dict | None:
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        result.E("LOCK_SCHEMA", f"{path.name}: {type(exc).__name__}: {exc}")
        return None
    if not isinstance(value, dict):
        result.E("LOCK_SCHEMA", f"{path.name}: нужен JSON-объект")
        return None
    return value


def validate_manifest(manifest, round_dir: Path, today: str, *, strict: bool) -> Result:
    result = Result()
    if not isinstance(manifest, dict):
        result.E("MANIFEST", "manifest.yaml: нужен YAML-объект")
        return result
    required = {
        "schema_version", "round_id", "title", "created", "owner", "timebox_hours", "max_cost_usd",
        "target_observations", "government_quota_max_share", "candidate_min_independent_sources",
        "failure_condition", "deduplication_rule", "privacy_policy", "cells",
    }
    missing = sorted(required - set(manifest))
    extra = sorted(set(manifest) - required)
    if missing:
        result.E("MANIFEST", f"нет полей: {', '.join(missing)}")
    if extra:
        result.E("MANIFEST", f"неизвестные поля: {', '.join(extra)}")
    if manifest.get("schema_version") != 1:
        result.E("MANIFEST", "schema_version должен быть 1")
    rid = str(manifest.get("round_id") or "")
    if not ROUND_ID_RE.fullmatch(rid) or not round_dir.name.startswith(rid + "-"):
        result.E("MANIFEST", f"round_id {rid!r} не совпадает с каталогом {round_dir.name!r}")
    if not str(manifest.get("title") or "").strip():
        result.E("MANIFEST", "title пуст")
    created = str(manifest.get("created") or "")
    if not valid_date(created) or created > today:
        result.E("DATE", f"created {created!r}: нужна настоящая дата не позже {today}")
    owner = str(manifest.get("owner") or "")
    if not OWNER_RE.fullmatch(owner):
        result.E("MANIFEST", f"owner {owner!r}: нужно owner или agent:<имя>")
    if manifest.get("privacy_policy") != "public_or_anonymized_only":
        result.E("PRIVACY", "privacy_policy должен быть public_or_anonymized_only")

    timebox = finite_number(manifest.get("timebox_hours"), minimum=0)
    cost = finite_number(manifest.get("max_cost_usd"), minimum=0)
    target = finite_number(manifest.get("target_observations"), integer=True, minimum=0)
    cap = finite_number(manifest.get("government_quota_max_share"), minimum=0)
    sources = finite_number(manifest.get("candidate_min_independent_sources"), integer=True, minimum=1)
    if timebox is None:
        result.E("MANIFEST", "timebox_hours: нужно число >= 0")
    if cost is None:
        result.E("MANIFEST", "max_cost_usd: нужно число >= 0")
    if target is None:
        result.E("MANIFEST", "target_observations: нужно целое >= 0")
    if cap is None or cap > 1:
        result.E("MANIFEST", "government_quota_max_share: нужно число 0..1")
    elif cap > 0.25:
        result.W("OBSERVABILITY", f"government_quota_max_share={cap:g} > 0.25 — публичная мода снова может доминировать")
    if sources is None:
        result.E("MANIFEST", "candidate_min_independent_sources: нужно целое >= 1")

    cells = manifest.get("cells")
    if not isinstance(cells, list):
        result.E("MANIFEST", "cells: нужен список")
        cells = []
    ids, total, gov, trigger_set, payer_set = set(), 0, 0, set(), set()
    for index, cell in enumerate(cells, 1):
        where = f"cells[{index}]"
        if not isinstance(cell, dict):
            result.E("CELL", f"{where}: нужен объект")
            continue
        expected = {"cell_id", "trigger", "payer", "quota", "source_plan"}
        if set(cell) != expected:
            result.E("CELL", f"{where}: поля {sorted(cell)} != {sorted(expected)}")
            continue
        cid = str(cell.get("cell_id") or "")
        if not CELL_ID_RE.fullmatch(cid) or cid in ids:
            result.E("CELL", f"{where}: cell_id {cid!r} неверен или повторяется")
        ids.add(cid)
        trigger, payer = str(cell.get("trigger") or ""), str(cell.get("payer") or "")
        if trigger not in TRIGGERS:
            result.E("CELL", f"{where}: trigger {trigger!r} не из {sorted(TRIGGERS)}")
        else:
            trigger_set.add(trigger)
        if payer not in PAYERS:
            result.E("CELL", f"{where}: payer {payer!r} не из {sorted(PAYERS)}")
        else:
            payer_set.add(payer)
        quota = finite_number(cell.get("quota"), integer=True, minimum=1)
        if quota is None:
            result.E("CELL", f"{where}: quota должна быть целым >= 1")
            quota = 0
        total += quota
        if trigger == "obligation" or payer == "government":
            gov += quota
        if not str(cell.get("source_plan") or "").strip():
            result.E("CELL", f"{where}: source_plan пуст")

    if strict:
        if not timebox or not target:
            result.E("PRECOMMIT", "до freeze нужны timebox_hours > 0 и target_observations > 0")
        if not str(manifest.get("failure_condition") or "").strip():
            result.E("PRECOMMIT", "failure_condition пуст")
        if not str(manifest.get("deduplication_rule") or "").strip():
            result.E("PRECOMMIT", "deduplication_rule пуст")
        if not cells:
            result.E("PRECOMMIT", "cells пуст")
        if target is not None and total != target:
            result.E("QUOTA", f"сумма quota {total} != target_observations {target}")
        if len(trigger_set) < 3:
            result.E("QUOTA", f"нужно >= 3 семейства trigger, сейчас {len(trigger_set)}")
        if len(payer_set) < 3:
            result.E("QUOTA", f"нужно >= 3 типа payer, сейчас {len(payer_set)}")
        if target and cap is not None and gov / target > cap + 1e-12:
            result.E("QUOTA", f"government/obligation quota {gov}/{target} > cap {cap:g}")
    return result


def source_ref_problem(root: Path, value: str) -> str | None:
    if value.startswith(("http://", "https://")):
        parsed = urlsplit(value)
        return None if parsed.netloc else "URL без host"
    if not value:
        return "пусто"
    if re.match(r"^[A-Za-z]:", value) or Path(value).is_absolute():
        return "абсолютный локальный путь запрещён"
    try:
        path = (root / value).resolve()
        if not path.is_relative_to(root.resolve()):
            return "путь выходит из проекта"
    except (OSError, ValueError):
        return "неверный путь"
    if not path.is_file():
        return "нет такого файла в проекте"
    return None


def parse_optional_number(value: str, *, positive: bool = False) -> float | None | str:
    if value == "":
        return None
    try:
        number = float(value)
    except ValueError:
        return "not-a-number"
    if not math.isfinite(number) or number < 0 or (positive and number <= 0):
        return "out-of-range"
    return number


def validate_observations(root: Path, rows: list[dict], today: str) -> Result:
    result = Result()
    ids, events = set(), set()
    scan_fields = {
        "trigger", "user_role", "buyer_role", "payer_role", "current_action", "vendor", "channel_hint",
        "sampling_frame", "claim", "notes",
    }
    for line, row in enumerate(rows, 2):
        where = f"observations.csv:{line}"
        oid = row["observation_id"]
        if not OBS_ID_RE.fullmatch(oid) or oid in ids:
            result.E("OBS_ID", f"{where}: observation_id {oid!r} неверен или повторяется")
        ids.add(oid)
        for key in ("observed_at", "captured_at", "source_date"):
            value = row[key]
            if not valid_date(value) or value > today:
                result.E("OBS_DATE", f"{where}: {key}={value!r}, нужна настоящая дата <= {today}")
        if all(valid_date(row[key]) for key in ("observed_at", "captured_at", "source_date")):
            if row["observed_at"] > row["captured_at"] or row["source_date"] > row["captured_at"]:
                result.E("OBS_DATE", f"{where}: observed_at/source_date позже captured_at")
        for key in (
            "trigger", "user_role", "buyer_role", "payer_role", "current_action", "channel_hint",
            "sampling_frame", "source_event_id", "claim",
        ):
            if not row[key]:
                result.E("OBS_FIELD", f"{where}: {key} пуст")
        if row["measurement_type"] not in LEVELS:
            result.E("OBS_LEVEL", f"{where}: measurement_type {row['measurement_type']!r}, нужно D0..D6")
        if row["fact_or_inference"] != "fact":
            result.E("FACT_INFERENCE", f"{where}: observations.csv принимает только fact; вывод — в candidates.yaml")
        problem = source_ref_problem(root, row["source_ref"])
        if problem:
            result.E("OBS_SOURCE", f"{where}: source_ref {row['source_ref']!r}: {problem}")
        event = (row["source_ref"], row["source_event_id"])
        if all(event) and event in events:
            result.E("OBS_DUPLICATE", f"{where}: повтор source_ref + source_event_id {event!r}")
        events.add(event)
        amount = parse_optional_number(row["amount_usd"])
        time_cost = parse_optional_number(row["time_cost_hours"])
        frequency = parse_optional_number(row["frequency_per_year"], positive=True)
        for key, value in (("amount_usd", amount), ("time_cost_hours", time_cost), ("frequency_per_year", frequency)):
            if isinstance(value, str):
                result.E("OBS_NUMBER", f"{where}: {key}={row[key]!r} — нужно пусто или допустимое число")
        level = LEVELS.get(row["measurement_type"], -1)
        if level == 3 and amount is None and time_cost is None:
            result.E("OBS_LEVEL", f"{where}: D3 требует amount_usd или time_cost_hours")
        if level >= 5 and (not isinstance(amount, float) or amount <= 0):
            result.E("OBS_LEVEL", f"{where}: D5–D6 требуют amount_usd > 0")
        text = " ".join(row[key] for key in scan_fields)
        if EMAIL_RE.search(text) or PHONE_RE.search(text):
            result.E("PRIVACY", f"{where}: найден e-mail или телефон; таблица должна быть обезличена")
    return result


def read_candidates(path: Path, result: Result) -> list[dict]:
    value = read_yaml(path, result, "candidates.yaml")
    if value is None:
        return []
    if not isinstance(value, dict) or set(value) != {"schema_version", "candidates"}:
        result.E("CANDIDATE_SCHEMA", "candidates.yaml: нужны только schema_version и candidates")
        return []
    if value.get("schema_version") != 1:
        result.E("CANDIDATE_SCHEMA", "candidates.yaml: schema_version должен быть 1")
    candidates = value.get("candidates")
    if not isinstance(candidates, list):
        result.E("CANDIDATE_SCHEMA", "candidates должен быть списком")
        return []
    return candidates


def validate_candidates(candidates: list[dict], observations: list[dict], manifest: dict) -> tuple[Result, list[dict]]:
    result, view = Result(), []
    obs = {row["observation_id"]: row for row in observations if OBS_ID_RE.fullmatch(row["observation_id"])}
    seen = set()
    min_sources = finite_number(manifest.get("candidate_min_independent_sources"), integer=True, minimum=1)
    min_sources = int(min_sources) if min_sources is not None else 1
    for index, candidate in enumerate(candidates, 1):
        where = f"candidates.yaml:candidates[{index}]"
        if not isinstance(candidate, dict):
            result.E("CANDIDATE_SCHEMA", f"{where}: нужен объект")
            continue
        missing, extra = set(CANDIDATE_KEYS) - set(candidate), set(candidate) - set(CANDIDATE_KEYS)
        if missing:
            result.E("CANDIDATE_SCHEMA", f"{where}: нет полей {sorted(missing)}")
        if extra:
            result.E("CANDIDATE_SCHEMA", f"{where}: неизвестные поля {sorted(extra)}")
        cid = str(candidate.get("candidate_id") or "")
        if not CANDIDATE_ID_RE.fullmatch(cid) or cid in seen:
            result.E("CANDIDATE_ID", f"{where}: candidate_id {cid!r} неверен или повторяется")
        seen.add(cid)
        status, lane = str(candidate.get("status") or ""), str(candidate.get("lane") or "")
        if status not in STATUSES:
            result.E("CANDIDATE_STATUS", f"{where}: status {status!r} не из {sorted(STATUSES)}")
        if lane not in LANES:
            result.E("CANDIDATE_LANE", f"{where}: lane {lane!r} не из {sorted(LANES)}")
        for key in (
            "title", "trigger", "user_role", "buyer_role", "payer_role", "job", "current_workaround",
            "outcome", "channel", "edge", "archive_search_ref", "cheapest_falsifier",
        ):
            if not str(candidate.get(key) or "").strip():
                result.E("CANDIDATE_FIELD", f"{where}: {key} пуст")
        evidence = candidate.get("evidence_ids")
        if not isinstance(evidence, list) or not evidence or not all(isinstance(x, str) for x in evidence):
            result.E("CANDIDATE_EVIDENCE", f"{where}: evidence_ids должен быть непустым списком строк")
            evidence = []
        if len(evidence) != len(set(evidence)):
            result.E("CANDIDATE_EVIDENCE", f"{where}: evidence_ids содержит повторы")
        missing_obs = sorted(set(evidence) - set(obs))
        if missing_obs:
            result.E("CANDIDATE_EVIDENCE", f"{where}: нет наблюдений {missing_obs}")
        evidence_rows = [obs[x] for x in evidence if x in obs]
        source_count = len({row["source_ref"] for row in evidence_rows})
        max_level = max((LEVELS.get(row["measurement_type"], -1) for row in evidence_rows), default=-1)
        nearest = str(candidate.get("nearest_rejected_idea") or "")
        if nearest != "NONE" and not IDEA_ID_RE.fullmatch(nearest):
            result.E("CANDIDATE_DEDUP", f"{where}: nearest_rejected_idea — IDEA-NNN или NONE")
        axes = candidate.get("difference_axes")
        if not isinstance(axes, list) or not all(isinstance(x, str) for x in axes):
            result.E("CANDIDATE_DEDUP", f"{where}: difference_axes должен быть списком строк")
            axes = []
        invalid_axes = sorted(set(axes) - DIFFERENCE_AXES)
        if invalid_axes or len(axes) != len(set(axes)):
            result.E("CANDIDATE_DEDUP", f"{where}: неверные/повторные difference_axes {invalid_axes or axes}")
        if status == "ready_for_g0":
            if max_level < 2:
                result.E("CANDIDATE_LEVEL", f"{where}: ready_for_g0 требует хотя бы D2")
            if source_count < min_sources:
                result.E("CANDIDATE_SOURCES", f"{where}: независимых source_ref {source_count} < {min_sources}")
            if nearest != "NONE" and len(axes) < 3:
                result.E("CANDIDATE_DEDUP", f"{where}: от ближайшей закрытой идеи нужно >= 3 осей отличия")
            for key in ("user_role", "buyer_role", "payer_role"):
                if str(candidate.get(key) or "").strip().upper() == "UNKNOWN":
                    result.E("CANDIDATE_FIELD", f"{where}: ready_for_g0 не может иметь {key}=UNKNOWN")
        if lane in {"gray", "radical"} and not str(candidate.get("risk_summary") or "").strip():
            result.E("CANDIDATE_RISK", f"{where}: lane={lane} требует risk_summary")
        if status == "rejected" and not str(candidate.get("rejection_reason") or "").strip():
            result.E("CANDIDATE_STATUS", f"{where}: rejected требует rejection_reason")
        scalar_text = " ".join(str(candidate.get(key) or "") for key in CANDIDATE_KEYS if key not in {"evidence_ids", "difference_axes"})
        if EMAIL_RE.search(scalar_text) or PHONE_RE.search(scalar_text):
            result.E("PRIVACY", f"{where}: найден e-mail или телефон")
        view.append({
            **{key: str(candidate.get(key) or "") for key in CANDIDATE_CSV_COLS},
            "evidence_ids": ";".join(evidence),
            "evidence_count": str(len(evidence_rows)),
            "independent_sources": str(source_count),
            "max_measurement_type": f"D{max_level}" if max_level >= 0 else "",
            "difference_axes": ";".join(axes),
        })
    view.sort(key=lambda row: row["candidate_id"])
    return result, view


def validate_lock(
    root: Path, round_dir: Path, manifest_path: Path, lock: dict, *, data_present: bool, require_git: bool,
) -> Result:
    result = Result()
    needed = {"schema_version", "round_id", "manifest_sha256", "protocol_commit", "frozen_at_utc"}
    if set(lock) != needed or lock.get("schema_version") != 1:
        result.E("LOCK_SCHEMA", f"protocol.lock.json: поля {sorted(lock)} != {sorted(needed)} или version != 1")
        return result
    if lock.get("round_id") != round_dir.name.split("-", 2)[0] + "-" + round_dir.name.split("-", 2)[1]:
        result.E("LOCK_SCHEMA", "protocol.lock.json: round_id не совпадает с каталогом")
    digest = manifest_sha(manifest_path)
    if lock.get("manifest_sha256") != digest:
        result.E("LOCK_HASH", "manifest.yaml изменён после freeze")
    commit = str(lock.get("protocol_commit") or "")
    if not re.fullmatch(r"[0-9a-fA-F]{40,64}", commit):
        result.E("LOCK_SCHEMA", f"protocol_commit {commit!r} не похож на Git hash")
    try:
        dt.datetime.fromisoformat(str(lock.get("frozen_at_utc") or "").replace("Z", "+00:00"))
    except ValueError:
        result.E("LOCK_SCHEMA", "frozen_at_utc не ISO-8601")
    if not require_git:
        return result
    if not git_root_ok(root):
        result.E("LOCK_GIT", "корень не является Git-репозиторием; precommit не проверен")
        return result
    manifest_rel = rel_posix(manifest_path, root)
    frozen = head_file(root, commit, manifest_rel) if commit else None
    if frozen is None or hashlib.sha256(canonical_text_bytes(frozen)).hexdigest() != lock.get("manifest_sha256"):
        result.E("LOCK_GIT", "protocol_commit не содержит ровно этот manifest.yaml")
    elif not protocol_inputs_empty(root, commit, round_dir):
        result.E("LOCK_GIT", "protocol_commit не содержит пустой каркас observations/candidates")
    lock_rel = rel_posix(round_dir / "protocol.lock.json", root)
    if data_present and (not head_has(root, lock_rel) or not clean_against_head(root, lock_rel)):
        result.E("LOCK_GIT", "до данных protocol.lock.json должен быть неизменённым файлом в HEAD")
    elif not head_has(root, lock_rel):
        result.W("LOCK_GIT", "protocol.lock.json ещё не в HEAD; закоммитьте его до сбора данных")
    return result


def result_file_check(path: Path, today: str) -> Result:
    result = Result()
    if not path.is_file():
        result.E("FILE", "нет RESULT.md")
        return result
    text = path.read_text(encoding="utf-8", errors="replace")
    match = re.search(r"(?mi)^-\s*status:\s*(DRAFT|COMPLETE|ABORTED)\s*$", text)
    if not match:
        result.E("RESULT", "RESULT.md: нужна строка `- status: DRAFT|COMPLETE|ABORTED`")
    date_match = re.search(r"(?mi)^-\s*completed_at:\s*(\S+)\s*$", text)
    if match and match.group(1) != "DRAFT":
        value = date_match.group(1) if date_match else ""
        if not valid_date(value) or value > today:
            result.E("RESULT", f"RESULT.md: completed_at {value!r} — настоящая дата <= {today}")
    return result


def validate_round(
    root: Path, round_dir: Path, today: str | None = None, *, require_git: bool = True, check_view: bool = True,
) -> Result:
    root, round_dir, today = Path(root), Path(round_dir), today or today_iso()
    result = Result()
    if not ROUND_DIR_RE.fullmatch(round_dir.name):
        result.E("ROUND_DIR", f"каталог {round_dir.name!r}: нужно ROUND-NNN-slug")
        return result
    manifest_path = round_dir / "manifest.yaml"
    manifest = read_yaml(manifest_path, result, "manifest.yaml")
    obs = read_csv(round_dir / "observations.csv", OBS_COLS, result, "observations.csv")
    candidates = read_candidates(round_dir / "candidates.yaml", result)
    lock = load_lock(round_dir / "protocol.lock.json", result)
    data_present = bool(obs or candidates)
    strict = lock is not None or data_present
    if manifest is not None:
        result.merge(validate_manifest(manifest, round_dir, today, strict=strict))
    if lock is None:
        if data_present:
            result.E("LOCK_MISSING", "есть данные, но протокол не заморожен")
        else:
            result.W("DRAFT", f"{round_dir.name}: черновик без protocol.lock.json")
    elif manifest is not None:
        result.merge(validate_lock(
            root, round_dir, manifest_path, lock, data_present=data_present, require_git=require_git,
        ))
    result.merge(validate_observations(root, obs, today))
    if isinstance(manifest, dict):
        candidate_result, view = validate_candidates(candidates, obs, manifest)
        result.merge(candidate_result)
    else:
        view = []
    view_path = round_dir / "candidates.csv"
    if not view_path.is_file():
        result.E("FILE", "нет candidates.csv")
    elif check_view:
        expected = csv_text(CANDIDATE_CSV_COLS, view)
        if view_path.read_text(encoding="utf-8-sig") != expected:
            result.E("CANDIDATE_VIEW", "candidates.csv устарел или изменён руками — запустите build")
    result.merge(result_file_check(round_dir / "RESULT.md", today))
    return result


def validate_all(root: Path, today: str | None = None, *, require_git: bool = True) -> Result:
    root, result = Path(root), Result()
    rounds = root / ROUNDS_REL
    if not rounds.is_dir():
        return result
    for path in sorted(rounds.iterdir()):
        if path.is_dir() and not path.name.startswith("."):
            one = validate_round(root, path, today, require_git=require_git)
            result.errors.extend(f"{path.name}: {message}" for message in one.errors)
            result.warnings.extend(f"{path.name}: {message}" for message in one.warnings)
    return result


def manifest_template(round_id: str, title: str, created: str, owner: str) -> dict:
    return {
        "schema_version": 1,
        "round_id": round_id,
        "title": title,
        "created": created,
        "owner": owner,
        "timebox_hours": 0,
        "max_cost_usd": 0,
        "target_observations": 0,
        "government_quota_max_share": 0.25,
        "candidate_min_independent_sources": 2,
        "failure_condition": "",
        "deduplication_rule": "Одна строка на source_ref + source_event_id.",
        "privacy_policy": "public_or_anonymized_only",
        "cells": [],
    }


def candidates_template() -> str:
    return """# Выводы агента, а не факты. candidates.csv строится из этого файла.\n""" + yaml_text({
        "schema_version": 1,
        "candidates": [],
    })


def result_template(round_id: str, title: str) -> str:
    return f"""# {round_id} — {title}\n\n- status: DRAFT\n- completed_at: —\n- decision: —\n\n## Sampling frame и знаменатели\n\n—\n\n## Покрытие клеток и пропуски\n\n—\n\n## Дубликаты и исключения\n\n—\n\n## Противоречащие факты\n\n—\n\n## Кандидаты и отклонения\n\n—\n\n## UNKNOWN и следующий фальсификатор\n\n—\n"""


def create_round(root: Path, slug: str, title: str, owner: str, created: str | None = None) -> Path:
    root, created = Path(root), created or today_iso()
    if not SLUG_RE.fullmatch(slug):
        raise ValueError("slug: только lower-kebab-case")
    if not title.strip():
        raise ValueError("title пуст")
    if not OWNER_RE.fullmatch(owner):
        raise ValueError("owner: нужно owner или agent:<имя>")
    if not valid_date(created):
        raise ValueError("created: нужна YYYY-MM-DD")
    rounds = root / ROUNDS_REL
    rounds.mkdir(parents=True, exist_ok=True)
    lock_path = rounds / ".create.lock"
    try:
        fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise RuntimeError(f"создание уже занято: {lock_path}; проверьте процесс и снимите lock вручную") from exc
    tmp = None
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(f"pid={os.getpid()} at={dt.datetime.now().isoformat(timespec='seconds')}\n")
        used = []
        for path in rounds.iterdir():
            match = ROUND_DIR_RE.fullmatch(path.name)
            if path.is_dir() and match:
                used.append(int(match.group(2)))
        number = max(used, default=0) + 1
        round_id = f"ROUND-{number:03d}"
        target = rounds / f"{round_id}-{slug}"
        tmp = Path(tempfile.mkdtemp(prefix=f".{round_id}-", dir=rounds))
        atomic_write(tmp / "manifest.yaml", yaml_text(manifest_template(round_id, title, created, owner)))
        atomic_write(tmp / "observations.csv", csv_text(OBS_COLS, []))
        atomic_write(tmp / "candidates.yaml", candidates_template())
        atomic_write(tmp / "candidates.csv", csv_text(CANDIDATE_CSV_COLS, []))
        atomic_write(tmp / "RESULT.md", result_template(round_id, title))
        os.rename(tmp, target)
        tmp = None
        return target
    finally:
        if tmp is not None and tmp.exists():
            shutil.rmtree(tmp)
        lock_path.unlink(missing_ok=True)


def resolve_round(root: Path, value: str) -> Path:
    candidate = Path(value)
    if not candidate.is_absolute():
        direct = root / candidate
        candidate = direct if direct.is_dir() else root / ROUNDS_REL / value
    return candidate.resolve()


def freeze_round(root: Path, round_dir: Path, today: str | None = None) -> Result:
    root, round_dir, today = Path(root), Path(round_dir), today or today_iso()
    result = Result()
    if (round_dir / "protocol.lock.json").exists():
        result.E("FREEZE", "protocol.lock.json уже существует")
        return result
    manifest = read_yaml(round_dir / "manifest.yaml", result, "manifest.yaml")
    if manifest is None:
        return result
    result.merge(validate_manifest(manifest, round_dir, today, strict=True))
    observations = read_csv(round_dir / "observations.csv", OBS_COLS, result, "observations.csv")
    candidates = read_candidates(round_dir / "candidates.yaml", result)
    if observations or candidates:
        result.E("FREEZE", "freeze разрешён только до первой строки observations/candidates")
    empty_view = csv_text(CANDIDATE_CSV_COLS, [])
    view_path = round_dir / "candidates.csv"
    if not view_path.is_file() or view_path.read_text(encoding="utf-8-sig") != empty_view:
        result.E("FREEZE", "candidates.csv должен быть пустым генерируемым видом")
    if result.errors:
        return result
    if not git_root_ok(root):
        result.E("FREEZE_GIT", "корень не является Git-репозиторием")
        return result
    manifest_path = round_dir / "manifest.yaml"
    precommit_files = [manifest_path, round_dir / "observations.csv", round_dir / "candidates.yaml", round_dir / "candidates.csv"]
    relative = rel_posix(manifest_path, root)
    for path in precommit_files:
        item = rel_posix(path, root)
        if not head_has(root, item):
            result.E("FREEZE_GIT", f"{path.name} должен находиться в HEAD до freeze")
        elif not clean_against_head(root, item):
            result.E("FREEZE_GIT", f"{path.name} изменён после HEAD; сначала закоммитьте протокол и пустой каркас")
    if result.errors:
        return result
    head = _git(root, "rev-parse", "HEAD").stdout.strip()
    frozen = head_file(root, head, relative)
    digest = manifest_sha(manifest_path)
    if frozen is None or hashlib.sha256(canonical_text_bytes(frozen)).hexdigest() != digest:
        result.E("FREEZE_GIT", "байты manifest.yaml в HEAD не совпадают с рабочим файлом")
        return result
    if not protocol_inputs_empty(root, head, round_dir):
        result.E("FREEZE_GIT", "HEAD должен содержать пустые observations.csv, candidates.yaml и candidates.csv")
        return result
    lock = {
        "schema_version": 1,
        "round_id": manifest["round_id"],
        "manifest_sha256": digest,
        "protocol_commit": head,
        "frozen_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    }
    path = round_dir / "protocol.lock.json"
    try:
        with path.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(lock, ensure_ascii=False, indent=2) + "\n")
    except FileExistsError:
        result.E("FREEZE", "protocol.lock.json появился параллельно; ничего не перезаписано")
    return result


def build_round(root: Path, round_dir: Path, today: str | None = None, *, require_git: bool = True) -> Result:
    result = validate_round(root, round_dir, today, require_git=require_git, check_view=False)
    if result.errors:
        return result
    local = Result()
    manifest = read_yaml(round_dir / "manifest.yaml", local, "manifest.yaml")
    observations = read_csv(round_dir / "observations.csv", OBS_COLS, local, "observations.csv")
    candidates = read_candidates(round_dir / "candidates.yaml", local)
    if local.errors or not isinstance(manifest, dict):
        result.merge(local)
        return result
    candidate_result, view = validate_candidates(candidates, observations, manifest)
    result.merge(candidate_result)
    if not result.errors:
        atomic_write(round_dir / "candidates.csv", csv_text(CANDIDATE_CSV_COLS, view))
    return result


def print_result(result: Result, *, quiet: bool = False) -> int:
    for message in result.errors:
        print(f"ERROR {message}")
    if not quiet:
        for message in result.warnings:
            print(f"WARN  {message}")
    print(f"VERDICT: {'FAIL' if result.errors else 'OK'}")
    return 1 if result.errors else 0


def _git_ok(root: Path, *args: str):
    proc = _git(root, *args)
    if proc.returncode:
        raise RuntimeError(f"git {' '.join(args)}: {proc.stderr.strip()}")


def _rmtree(path: Path):
    """Удалить только созданное самопроверкой дерево; Git-файлы Windows бывают read-only."""
    def onexc(function, value, _exc):
        try:
            os.chmod(value, stat.S_IWRITE)
            function(value)
        except OSError:
            pass

    shutil.rmtree(path, onexc=onexc)


def _valid_manifest(path: Path):
    value = yaml.safe_load(path.read_text(encoding="utf-8"))
    value.update(
        timebox_hours=8,
        target_observations=6,
        failure_condition="Нет кандидата D2+ из двух независимых источников.",
        cells=[
            {"cell_id": "CELL-01", "trigger": "breakdown", "payer": "recipient", "quota": 2, "source_plan": "A"},
            {"cell_id": "CELL-02", "trigger": "change", "payer": "employer", "quota": 2, "source_plan": "B"},
            {"cell_id": "CELL-03", "trigger": "growth", "payer": "vendor_platform_manufacturer", "quota": 2, "source_plan": "C"},
        ],
    )
    atomic_write(path, yaml_text(value))


def selfcheck() -> int:
    base = Path(tempfile.mkdtemp(prefix="opportunity-radar-selfcheck-"))
    checks: list[tuple[str, bool, str]] = []

    def check(name: str, ok: bool, detail: str = ""):
        checks.append((name, bool(ok), detail))

    try:
        root = base / "repo"
        root.mkdir()
        _git_ok(root, "init", "-q")
        _git_ok(root, "config", "user.email", "selfcheck@example.invalid")
        _git_ok(root, "config", "user.name", "Opportunity Radar Selfcheck")
        round_dir = create_round(root, "synthetic", "Синтетический раунд", "agent:selfcheck", "2026-11-30")
        initial = validate_round(root, round_dir, "2026-11-30")
        check("пустой черновик не блокирует репозиторий", not initial.errors and any("DRAFT" in x for x in initial.warnings), str(initial.errors))

        _valid_manifest(round_dir / "manifest.yaml")
        _git_ok(root, "add", ".")
        _git_ok(root, "commit", "-qm", "precommit manifest")
        frozen = freeze_round(root, round_dir, "2026-11-30")
        check("freeze фиксирует committed manifest", not frozen.errors and (round_dir / "protocol.lock.json").is_file(), str(frozen.errors))

        rows = []
        for number, source in enumerate(("https://example.com/a", "https://example.org/b"), 1):
            row = {key: "" for key in OBS_COLS}
            row.update(
                observation_id=f"OBS-{number:03d}", observed_at="2026-11-29", captured_at="2026-11-30",
                trigger="software change", user_role="operator", buyer_role="manager", payer_role="employer",
                current_action="manual reconciliation", channel_hint="migration event", sampling_frame="public records",
                source_ref=source, source_date="2026-11-29", source_event_id=f"event-{number}",
                measurement_type="D2", fact_or_inference="fact", claim=f"Observed action {number}",
            )
            rows.append(row)
        atomic_write(round_dir / "observations.csv", csv_text(OBS_COLS, rows))
        before_lock_commit = validate_round(root, round_dir, "2026-11-30")
        check("данные запрещены до коммита lock", any("LOCK_GIT" in x for x in before_lock_commit.errors), str(before_lock_commit.errors))
        _git_ok(root, "add", rel_posix(round_dir / "protocol.lock.json", root))
        _git_ok(root, "commit", "-qm", "freeze protocol")

        candidate = {key: "" for key in CANDIDATE_KEYS}
        candidate.update(
            candidate_id="CAN-001", title="Synthetic candidate", lane="white", trigger="software change",
            user_role="operator", buyer_role="manager", payer_role="employer", job="reconcile records",
            current_workaround="manual reconciliation", outcome="fewer errors", channel="migration event",
            edge="workflow-specific evidence", evidence_ids=["OBS-001", "OBS-002"],
            nearest_rejected_idea="IDEA-001", archive_search_ref="synthetic archive search",
            difference_axes=["trigger", "payer", "channel"], cheapest_falsifier="five event-owner calls",
            status="ready_for_g0",
        )
        atomic_write(round_dir / "candidates.yaml", yaml_text({"schema_version": 1, "candidates": [candidate]}))
        built = build_round(root, round_dir, "2026-11-30")
        valid = validate_round(root, round_dir, "2026-11-30")
        check("валидный D2-кандидат строится из двух источников", not built.errors and not valid.errors, str(built.errors + valid.errors))
        _git_ok(root, "add", ".")
        _git_ok(root, "commit", "-qm", "collected data")
        data_commit = _git(root, "rev-parse", "HEAD").stdout.strip()
        check("коммит с данными нельзя выдать за protocol_commit", not protocol_inputs_empty(root, data_commit, round_dir))

        original_obs = (round_dir / "observations.csv").read_text(encoding="utf-8")
        duplicate = [rows[0], {**rows[1], "source_ref": rows[0]["source_ref"], "source_event_id": rows[0]["source_event_id"]}]
        atomic_write(round_dir / "observations.csv", csv_text(OBS_COLS, duplicate))
        bad = validate_round(root, round_dir, "2026-11-30", check_view=False)
        check("повтор source event обнаруживается", any("OBS_DUPLICATE" in x for x in bad.errors), str(bad.errors))
        atomic_write(round_dir / "observations.csv", original_obs)

        original_candidates = (round_dir / "candidates.yaml").read_text(encoding="utf-8")
        candidate["evidence_ids"] = ["OBS-999"]
        atomic_write(round_dir / "candidates.yaml", yaml_text({"schema_version": 1, "candidates": [candidate]}))
        bad = validate_round(root, round_dir, "2026-11-30", check_view=False)
        check("висячая ссылка на evidence обнаруживается", any("CANDIDATE_EVIDENCE" in x for x in bad.errors), str(bad.errors))
        atomic_write(round_dir / "candidates.yaml", original_candidates)

        original_manifest = (round_dir / "manifest.yaml").read_text(encoding="utf-8")
        changed = yaml.safe_load(original_manifest)
        changed["title"] = "Changed after freeze"
        atomic_write(round_dir / "manifest.yaml", yaml_text(changed))
        bad = validate_round(root, round_dir, "2026-11-30", check_view=False)
        check("изменение протокола после freeze обнаруживается", any("LOCK_HASH" in x for x in bad.errors), str(bad.errors))
        atomic_write(round_dir / "manifest.yaml", original_manifest)

        rows[0]["claim"] = "Contact test@example.com"
        atomic_write(round_dir / "observations.csv", csv_text(OBS_COLS, rows))
        bad = validate_round(root, round_dir, "2026-11-30", check_view=False)
        check("PII-маркер обнаруживается", any("PRIVACY" in x for x in bad.errors), str(bad.errors))
    finally:
        _rmtree(base)
    for name, ok, detail in checks:
        print(f"{'PASS' if ok else 'FAIL'}  {name}" + ("" if ok else f" — {detail}"))
    failed = [item for item in checks if not item[1]]
    print(f"SELFCHECK: {'OK' if not failed else 'FAIL'} ({len(checks) - len(failed)}/{len(checks)})")
    return 1 if failed else 0


def main(argv=None) -> int:
    setup_stdout()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--selfcheck", action="store_true", help="изолированная самопроверка")
    ap.add_argument("--root", default=str(REPO), help="корень проекта")
    sub = ap.add_subparsers(dest="command")

    new = sub.add_parser("new", help="создать пустой раунд")
    new.add_argument("--slug", required=True)
    new.add_argument("--title", required=True)
    new.add_argument("--owner", default="agent:claude")
    new.add_argument("--created")

    for name in ("freeze", "build"):
        parser = sub.add_parser(name)
        parser.add_argument("--round", required=True)
        parser.add_argument("--today")

    validate = sub.add_parser("validate")
    validate.add_argument("--round", help="имя/путь раунда; без него — все")
    validate.add_argument("--today")
    validate.add_argument("--quiet", action="store_true")

    args = ap.parse_args(argv)
    if args.selfcheck:
        return selfcheck()
    root = Path(args.root).resolve()
    if args.command == "new":
        try:
            path = create_round(root, args.slug, args.title, args.owner, args.created)
        except (OSError, RuntimeError, ValueError) as exc:
            print(f"ERROR [NEW] {exc}")
            print("VERDICT: FAIL")
            return 1
        print(f"создан черновик: {path.relative_to(root).as_posix()}")
        print("следующий шаг: заполнить manifest.yaml по ROUND_TEMPLATE.md и закоммитить его до freeze")
        print("VERDICT: OK")
        return 0
    if args.command == "freeze":
        round_dir = resolve_round(root, args.round)
        result = freeze_round(root, round_dir, args.today)
        if not result.errors:
            print(f"протокол заморожен: {rel_posix(round_dir / 'protocol.lock.json', root)}")
            print("закоммитьте protocol.lock.json до первой строки observations.csv")
        return print_result(result)
    if args.command == "build":
        round_dir = resolve_round(root, args.round)
        result = build_round(root, round_dir, args.today)
        if not result.errors:
            print(f"обновлён вид: {rel_posix(round_dir / 'candidates.csv', root)}")
        return print_result(result)
    if args.command == "validate":
        result = (
            validate_round(root, resolve_round(root, args.round), args.today)
            if args.round else validate_all(root, args.today)
        )
        return print_result(result, quiet=args.quiet)
    ap.error("нужна команда new/freeze/build/validate или --selfcheck")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
