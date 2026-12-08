#!/usr/bin/env python3
"""publish_open.py — открытая копия проекта без личных данных владельца (ADR-046, ADR-047, ADR-048).

Usage:
  python 07_SYSTEM/scripts/publish_open.py build --out <новая папка вне репозитория>
  python 07_SYSTEM/scripts/publish_open.py scan <папка> [--git] [--email <адрес noreply>]
  python 07_SYSTEM/scripts/publish_open.py publish --repo <клон публичного репозитория> [--push] [--email ...] [--no-tests]
                                               [--replace-history]
Последняя строка вывода: VERDICT: OK или VERDICT: FAIL (КОД×n).

Автор копии — файл AUTHORS в корне (ADR-048): имя в нём публично по решению самого человека. Первая строка — от
этого имени коммиты копии (с адресом noreply); полные имена из AUTHORS не считаются находкой NAME в AUTHORS,
LICENSE и README*.md корня, но любое другое имя из списка в тех же строках — находка. LICENSE копии обязан назвать
первого автора (иначе AUTHOR). Нет AUTHORS в HEAD — CONFIG.

- build: берёт ЗАКОММИЧЕННОЕ состояние (HEAD) рабочего репозитория. Каждый файл обязан попасть под include или
  exclude манифеста 07_SYSTEM/public_copy/MANIFEST.yaml, иначе UNCLASSIFIED: новая папка не уйдёт в копию молча.
  exclude сильнее include; папка манифеста не выходит никогда (в нём исходные личные строки). Затем шаблоны вместо
  личных файлов, правки строк (исходная строка должна найтись ровно один раз, иначе EDIT) и скан результата.
- scan: имена из локального списка (подстрокой, без учёта регистра) и фамилия из git config user.name — NAME;
  пути с учётной записью — ACCT_PATH; e-mail, кроме example.* и users.noreply.github.com — EMAIL; телефоны, кроме
  вымышленных 555-01xx — PHONE; формы ключей — SECRET; слова из private_words манифеста — WORD; двоичный файл — BINARY.
  Строку, проверенную человеком, снимает allow манифеста по паре «путь + sha256 строки» (NAME и SECRET — никогда).
  С --git ещё все версии файлов, сообщения коммитов и автор/коммитер: только первый автор из AUTHORS и адрес
  noreply — IDENTITY.
- publish: build во временную папку рядом с клоном, синхронизация клона, коммит от первого автора с адресом noreply,
  с --push — push, свежий клон с GitHub, scan --git этого клона, validate.py и selftest.py в нём.
  --replace-history: вместо коммита поверх — один коммит без родителей на месте всей истории копии и push
  --force-with-lease (против origin/main клона: если на GitHub появился чужой коммит, push откажет). Проверяется
  история, которая уйдёт (HEAD), а после push — свежий клон. Разово, например при смене автора (ADR-048).
Значения не печатаются: только путь:строка, код, sha256 строки и строка с замаскированными именами и адресами.
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ideas_lib as L  # noqa: E402

MANIFEST_REL = "07_SYSTEM/public_copy/MANIFEST.yaml"
AUTHORS_REL = "AUTHORS"
FORCED_EXCLUDE = ("07_SYSTEM/public_copy/",)
SAFE_DOMAINS = ("example.invalid", "example.com", "example.org", "example.net", "users.noreply.github.com",
                "noreply.github.com", "anthropic.com")
PLACEHOLDER_USERS = {"<user>", "<username>", "<name>", "<you>", "user", "username", "%username%", "$env:username",
                     "you", "public", "default", "...", "…"}
NEVER_ALLOWED = {"NAME", "SECRET", "BINARY"}

ACCT_RX = re.compile(r"(?i)\b[a-z]:(?:\\\\|\\|/){1,2}users(?:\\\\|\\|/){1,2}([^\\/\s\"'`<>|*]+)"
                     r"|(?<![\w.])/[a-z]/users/([^/\s\"'`]+)")
EMAIL_RX = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})")
PHONE_RX = re.compile(r"(?<![\w.\-/])(?:\+?1[-.\s]?)?\(?[2-9]\d{2}\)?[-.\s](\d{3})[-.\s](\d{4})(?![\w\-])")
SECRET_RX = re.compile("|".join([
    r"(?<![A-Za-z0-9])sk-[A-Za-z0-9_\-]{20,}", r"\bgh[pousr]_[A-Za-z0-9]{30,}", r"\bgithub_pat_[A-Za-z0-9_]{20,}",
    r"\bAKIA[0-9A-Z]{16}\b", r"\bAIza[0-9A-Za-z_\-]{35}", r"\bxox[abprs]-[A-Za-z0-9-]{10,}",
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----", r"\bSAM-[0-9a-fA-F]{8}-[0-9a-fA-F]{4}", r"\btvly-[A-Za-z0-9]{10,}",
    r"\bjina_[A-Za-z0-9]{20,}", r"(?<![A-Za-z0-9])fc-[0-9a-f]{24,}", r"\bpplx-[A-Za-z0-9]{20,}",
    r"(?i:bearer)\s+[A-Za-z0-9._\-]{24,}", r"https?://[^\s:/@\"'`]+:[^\s@/\"'`]+@",
]))


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Finding:
    code: str
    where: str
    line: int
    sha: str
    text: str


def git(root: Path, *args: str, data: bytes | None = None, env: dict | None = None, check: bool = True) -> bytes:
    r = subprocess.run(["git", "-c", "core.autocrlf=false", "-c", "core.quotepath=off", "-C", str(root), *args],
                       input=data, capture_output=True, env=env, timeout=300)
    if check and r.returncode != 0:
        raise ConfigError(f"git {' '.join(args[:2])}: {r.stderr.decode('utf-8', 'replace').strip()[:300]}")
    return r.stdout


def line_sha(line: str) -> str:
    return hashlib.sha256(line.rstrip("\r\n").encode("utf-8")).hexdigest()


def matches(path: str, patterns) -> bool:
    return any(path.startswith(p) if p.endswith("/") else (path == p or fnmatch.fnmatchcase(path, p)) for p in patterns)


def load_manifest(root: Path, rel: str = MANIFEST_REL) -> dict:
    """Манифест берётся из HEAD, как и файлы копии: публикуется только закоммиченное и проверенное."""
    r = subprocess.run(["git", "-C", str(root), "show", f"HEAD:{rel}"], capture_output=True, timeout=60)
    if r.returncode != 0:
        raise ConfigError(f"нет манифеста {rel} в HEAD — закоммить его")
    disk = root / rel
    if disk.is_file() and disk.read_bytes().replace(b"\r\n", b"\n") != r.stdout.replace(b"\r\n", b"\n"):
        print(f"WARN  {rel} на диске отличается от HEAD — сборка идёт по HEAD")
    m = L.yaml.safe_load(r.stdout.decode("utf-8")) or {}
    for key in ("public_repo", "names_file", "private_words", "include", "exclude"):
        if not m.get(key):
            raise ConfigError(f"{rel}: нет ключа {key}")
    m.setdefault("templates", {})
    m.setdefault("edits", [])
    m.setdefault("allow", [])
    try:
        m["_words_rx"] = re.compile(m["private_words"])
    except re.error as e:
        raise ConfigError(f"{rel}: private_words — не регулярное выражение: {e}") from None
    for e in m["edits"]:
        if not isinstance(e, dict) or not e.get("path") or not isinstance(e.get("old"), str) or not e["old"] \
                or not isinstance(e.get("new"), str):
            raise ConfigError(f"{rel}: правка без path / old / new: {str(e)[:80]}")
    return m


def load_names(root: Path, m: dict) -> list[str]:
    p = root / m["names_file"]
    if not p.is_file():
        raise ConfigError(f"нет списка имён {m['names_file']} — без него публиковать нельзя")
    names = [s.strip() for s in p.read_text(encoding="utf-8").splitlines() if s.strip() and not s.strip().startswith("#")]
    who = subprocess.run(["git", "-C", str(root), "config", "user.name"], capture_output=True, text=True,
                         encoding="utf-8", errors="replace").stdout.split()
    if who and len(who[-1]) >= 3:
        names.append(who[-1])
    if not names:
        raise ConfigError(f"{m['names_file']}: список пуст")
    return names


def load_authors(root: Path) -> list[str]:
    """Авторы из AUTHORS в HEAD (ADR-048): строки без «#»; первая — автор коммитов копии."""
    r = subprocess.run(["git", "-C", str(root), "show", f"HEAD:{AUTHORS_REL}"], capture_output=True, timeout=60)
    if r.returncode != 0:
        raise ConfigError(f"нет файла {AUTHORS_REL} в HEAD — копия публикуется только с указанным автором (ADR-048)")
    names = [s.strip() for s in r.stdout.decode("utf-8", "replace").splitlines() if s.strip() and not s.strip().startswith("#")]
    if not names:
        raise ConfigError(f"{AUTHORS_REL}: нет ни одного имени")
    return names


def author_file(path: str) -> bool:
    """Файлы, где полное имя автора из AUTHORS — не находка: сам AUTHORS, LICENSE и README*.md в корне."""
    return path in (AUTHORS_REL, "LICENSE") or ("/" not in path and fnmatch.fnmatchcase(path, "README*.md"))


class Scanner:
    def __init__(self, names: list[str], allow: list[dict], words: re.Pattern, authors: list[str] | None = None):
        self.words = words
        self.names = [(i + 1, re.compile(re.escape(n), re.I)) for i, n in enumerate(names)]
        self.allow = {(a["path"], a["sha256"]) for a in allow if a.get("path") and a.get("sha256")}
        self.used_allow: set = set()
        self.authors = [a for a in (authors or []) if a]

    def mask(self, s: str) -> str:
        for i, rx in self.names:
            s = rx.sub(f"[N#{i}]", s)
        s = EMAIL_RX.sub(lambda mm: "***@" + mm.group(1)[:2] + "***", s)
        s = SECRET_RX.sub("[KEY]", s)
        return s.strip()[:200]

    def line_codes(self, line: str, where: str = "") -> list[str]:
        codes = []
        probe = line
        if self.authors and author_file(where):
            for a in self.authors:  # только точное полное имя из AUTHORS; фамилия отдельно или другое имя — находка
                probe = probe.replace(a, " ")
        if any(rx.search(probe) for _, rx in self.names):
            codes.append("NAME")
        for mm in ACCT_RX.finditer(line):
            u = (mm.group(1) or mm.group(2) or "").strip(".,;:)]}").lower()
            if u not in PLACEHOLDER_USERS and not u.startswith(("<", "$", "%", "{")):
                codes.append("ACCT_PATH")
                break
        if any(not mm.group(1).lower().endswith(SAFE_DOMAINS) for mm in EMAIL_RX.finditer(line)):
            codes.append("EMAIL")
        if any(not (mm.group(1) == "555" and mm.group(2).startswith("01")) for mm in PHONE_RX.finditer(line)):
            codes.append("PHONE")
        if SECRET_RX.search(line):
            codes.append("SECRET")
        if self.words.search(line):
            codes.append("WORD")
        return codes

    def text(self, where: str, data: bytes) -> list[Finding]:
        if b"\0" in data[:8000]:
            return [Finding("BINARY", where, 0, "", "двоичный файл: сканер его не читает")]
        out = []
        for n, line in enumerate(data.decode("utf-8", "replace").splitlines(), 1):
            codes = self.line_codes(line, where)
            if not codes:
                continue
            sha = line_sha(line)
            for code in codes:
                if code not in NEVER_ALLOWED and (where, sha) in self.allow:
                    self.used_allow.add((where, sha))
                    continue
                out.append(Finding(code, where, n, sha, self.mask(line)))
        return out


def head_files(root: Path) -> dict[str, bytes]:
    """Все файлы HEAD: путь → байты (через cat-file --batch, без рабочей копии)."""
    rows = [r for r in git(root, "ls-tree", "-r", "-z", "HEAD").decode("utf-8").split("\0") if r]
    meta = []
    for r in rows:
        info, path = r.split("\t", 1)
        mode, typ, sha = info.split()
        if typ == "blob":
            meta.append((path, sha))
    out: dict[str, bytes] = {}
    if not meta:
        return out
    batch = git(root, "cat-file", "--batch", data=("\n".join(s for _, s in meta) + "\n").encode())
    pos = 0
    for path, _sha in meta:
        nl = batch.index(b"\n", pos)
        size = int(batch[pos:nl].split()[2])
        out[path] = batch[nl + 1: nl + 1 + size]
        pos = nl + 1 + size + 1
    return out


def build_files(root: Path, m: dict, authors: list[str]) -> tuple[dict[str, bytes], list[Finding]]:
    src = head_files(root)
    errs: list[Finding] = []
    files: dict[str, bytes] = {}
    excl = list(m["exclude"]) + list(FORCED_EXCLUDE)
    for p in sorted(src):
        if matches(p, excl):
            continue
        if not matches(p, m["include"]):
            errs.append(Finding("UNCLASSIFIED", p, 0, "", "файл не попал ни в include, ни в exclude манифеста"))
            continue
        files[p] = src[p]
    for dest, frm in (m["templates"] or {}).items():
        if dest in files:
            errs.append(Finding("CONFLICT", dest, 0, "", f"шаблон {frm} и файл из репозитория с одним путём"))
        elif frm not in src:
            errs.append(Finding("TEMPLATE", dest, 0, "", f"шаблона {frm} нет в HEAD — закоммить его"))
        else:
            files[dest] = src[frm]
    for e in m["edits"]:
        p = e["path"]
        if p not in files:
            errs.append(Finding("EDIT", p, 0, "", "правка для файла, которого нет в копии"))
            continue
        t = files[p].decode("utf-8")
        n = t.count(e["old"])
        if n != 1:
            errs.append(Finding("EDIT", p, 0, "", f"исходная строка найдена {n} раз(а), нужно ровно 1 — текст изменился, проверь правку"))
            continue
        files[p] = t.replace(e["old"], e["new"]).encode("utf-8")
    if "LICENSE" in files and authors[0] not in files["LICENSE"].decode("utf-8", "replace"):
        errs.append(Finding("AUTHOR", "LICENSE", 0, "", f"LICENSE не называет первого автора из {AUTHORS_REL}"))
    return files, errs


def write_tree(files: dict[str, bytes], out: Path):
    for p, data in files.items():
        dst = out / p
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)


def scan_files(files: dict[str, bytes], sc: Scanner) -> list[Finding]:
    out = []
    for p in sorted(files):
        out += sc.text(p, files[p])
    return out


def tree_files(d: Path) -> dict[str, bytes]:
    return {x.relative_to(d).as_posix(): x.read_bytes() for x in sorted(d.rglob("*"))
            if x.is_file() and ".git" not in x.relative_to(d).parts}


def scan_git(repo: Path, sc: Scanner, author: str, email: str, revs: tuple[str, ...] = ("--all",)) -> list[Finding]:
    out: list[Finding] = []
    objs = git(repo, "rev-list", *revs, "--objects").decode("utf-8").splitlines()
    path_of = {}
    for ln in objs:
        parts = ln.split(" ", 1)
        if len(parts) == 2:
            path_of.setdefault(parts[0], parts[1])
    if path_of:
        types = git(repo, "cat-file", "--batch-check", data=("\n".join(path_of) + "\n").encode()).decode().splitlines()
        blobs = [t.split()[0] for t in types if t.split()[1] == "blob"]
        batch = git(repo, "cat-file", "--batch", data=("\n".join(blobs) + "\n").encode()) if blobs else b""
        pos, seen = 0, set()
        for sha in blobs:
            nl = batch.index(b"\n", pos)
            size = int(batch[pos:nl].split()[2])
            data = batch[nl + 1: nl + 1 + size]
            pos = nl + 1 + size + 1
            for f in sc.text(path_of[sha], data):
                key = (f.code, f.where, f.sha)
                if key not in seen:
                    seen.add(key)
                    out.append(f)
    log = git(repo, "log", *revs, "--format=%H%x00%an%x00%ae%x00%cn%x00%ce%x00%B%x01", check=False)
    for chunk in log.decode("utf-8", "replace").split("\x01"):
        parts = chunk.strip("\n").split("\x00")
        if len(parts) < 6:
            continue
        h, an, ae, cn, ce, body = parts[0], *parts[1:6]
        if (an, ae.lower(), cn, ce.lower()) != (author, email.lower(), author, email.lower()):
            out.append(Finding("IDENTITY", f"commit:{h[:12]}", 0, "", "автор или коммитер — не "
                               f"«{author}» с адресом noreply: {sc.mask(an)} / {sc.mask(ae)}"))
        for f in sc.text(f"commit:{h[:12]}", body.encode("utf-8")):
            out.append(f)
    return out


def verdict(findings: list[Finding]) -> int:
    for f in findings:
        loc = f"{f.where}:{f.line}" if f.line else f.where
        print(f"{f.code:12s} {loc}" + (f"  sha256={f.sha}" if f.sha else "") + f"  | {f.text}")
    if not findings:
        print("VERDICT: OK")
        return 0
    c = Counter(f.code for f in findings)
    print("VERDICT: FAIL (" + ", ".join(f"{k}×{v}" for k, v in sorted(c.items())) + ")")
    return 1


def noreply_email(arg: str | None) -> str:
    if arg:
        return arg
    r = subprocess.run(["gh", "api", "user", "--jq", '"\\(.id)+\\(.login)@users.noreply.github.com"'],
                       capture_output=True, text=True, timeout=60)
    if r.returncode != 0 or not r.stdout.strip().endswith("@users.noreply.github.com"):
        raise ConfigError("не узнал адрес noreply через gh api user — передай --email")
    return r.stdout.strip()


def inside(a: Path, b: Path) -> bool:
    a, b = a.resolve(), b.resolve()
    return a == b or a.is_relative_to(b)


def cmd_build(root: Path, out: Path) -> int:
    if inside(out, root):
        raise ConfigError(f"--out {out} внутри рабочего репозитория — копия собирается только вне его")
    if out.exists() and any(out.iterdir()):
        raise ConfigError(f"--out {out} не пуст — нужна новая папка")
    m = load_manifest(root)
    authors = load_authors(root)
    sc = Scanner(load_names(root, m), m["allow"], m["_words_rx"], authors)
    files, errs = build_files(root, m, authors)
    write_tree(files, out)
    findings = errs + scan_files(files, sc)
    print(f"копия: {len(files)} файлов → {out}")
    return verdict(findings)


def cmd_scan(root: Path, target: Path, with_git: bool, email: str | None) -> int:
    m = load_manifest(root)
    authors = load_authors(root)
    sc = Scanner(load_names(root, m), m["allow"], m["_words_rx"], authors)
    findings = scan_files(tree_files(target), sc)
    if with_git:
        findings += scan_git(target, sc, authors[0], noreply_email(email))
    return verdict(findings)


def origin_name(repo: Path) -> str:
    url = git(repo, "config", "--get", "remote.origin.url", check=False).decode().strip()
    return re.split(r"[/:\\]", url.rstrip("/"))[-1].removesuffix(".git") if url else ""


def cmd_publish(root: Path, repo: Path, push: bool, email: str | None, tests: bool, replace: bool = False) -> int:
    m = load_manifest(root)
    authors = load_authors(root)
    author = authors[0]
    if not (repo / ".git").exists():
        raise ConfigError(f"{repo} — не клон git")
    if inside(repo, root) or inside(root, repo):
        raise ConfigError("клон публичной копии и рабочий репозиторий вложены друг в друга")
    if origin_name(repo) != m["public_repo"]:
        print(f"WRONG_REMOTE  origin клона — «{origin_name(repo)}», а манифест публикует «{m['public_repo']}»")
        print("VERDICT: FAIL (WRONG_REMOTE×1)")
        return 1
    if git(repo, "status", "--porcelain").strip():
        raise ConfigError(f"{repo}: в клоне есть незакоммиченные изменения (клон сделан без -c core.autocrlf=false? "
                          "тогда Windows переписала LF в CRLF — клонируй заново с этим ключом)")
    addr = noreply_email(email)
    lease = ""
    if replace:
        lease = git(repo, "rev-parse", "-q", "--verify", "refs/remotes/origin/main", check=False).decode().strip()
        if not lease:
            raise ConfigError(f"{repo}: нет origin/main — --replace-history нечего заменять")
    sc = Scanner(load_names(root, m), m["allow"], m["_words_rx"], authors)
    files, errs = build_files(root, m, authors)
    findings = errs + scan_files(files, sc)
    if findings:
        print("сборка не прошла проверку — в клоне ничего не менял")
        return verdict(findings)
    for p in git(repo, "ls-files", "-z").decode("utf-8").split("\0"):
        if p:
            (repo / p).unlink(missing_ok=True)
    write_tree(files, repo)
    git(repo, "add", "-A", "-f", "--", ".")
    staged = [p for p in git(repo, "diff", "--cached", "--name-only", "-z").decode("utf-8").split("\0") if p]
    src_sha = git(root, "rev-parse", "--short=12", "HEAD").decode().strip()
    env = {**os.environ, "GIT_AUTHOR_NAME": author, "GIT_AUTHOR_EMAIL": addr,
           "GIT_COMMITTER_NAME": author, "GIT_COMMITTER_EMAIL": addr}
    msg = f"Publish the public copy ({date.today().isoformat()})\n\nSource: working repository commit {src_sha}\n"
    if replace:
        msg += "History: this commit replaces all earlier commits of the copy.\n"
        tree = git(repo, "write-tree").decode().strip()
        new = git(repo, "commit-tree", tree, "-m", msg, env=env).decode().strip()
        git(repo, "reset", "-q", "--soft", new)
        print(f"история копии заменена одним коммитом {new[:12]} (было: origin/main {lease[:12]}), источник {src_sha}")
    elif staged:
        git(repo, "commit", "-q", "--no-verify", "-m", msg, env=env)
        print(f"коммит: {len(staged)} изменённых путей, источник {src_sha}")
    else:
        print("изменений нет — коммит не нужен")
    tracked = {p for p in git(repo, "ls-files", "-z").decode("utf-8").split("\0") if p}
    if tracked != set(files):
        findings.append(Finding("SYNC", str(repo), 0, "", f"в клоне {len(tracked)} файлов, в сборке {len(files)}"))
    # при замене истории уходит только HEAD; старый origin/main клона в неё не входит и не проверяется
    findings += scan_git(repo, sc, author, addr, ("HEAD",) if replace else ("--all",))
    if findings or not push:
        return verdict(findings)
    if replace:
        git(repo, "push", "-q", f"--force-with-lease=refs/heads/main:{lease}", "origin", "HEAD:refs/heads/main")
    else:
        git(repo, "push", "-q", "origin", "HEAD:refs/heads/main")
    url = git(repo, "config", "--get", "remote.origin.url").decode().strip()
    fresh = Path(tempfile.mkdtemp(prefix="publish-fresh-", dir=repo.parent)) / m["public_repo"]
    try:
        # без core.autocrlf=false клон на Windows перепишет LF в CRLF, и побайтная сверка со сборкой не сойдётся
        subprocess.run(["git", "clone", "-q", "-c", "core.autocrlf=false", url, str(fresh)], check=True,
                       capture_output=True, timeout=600)
        got = tree_files(fresh)
        if set(got) != set(files) or any(got[p] != files[p] for p in files if p in got):
            findings.append(Finding("FRESH_CLONE", url, 0, "", "свежий клон не совпал со сборкой побайтно"))
        findings += scan_files(got, sc) + scan_git(fresh, sc, author, addr)
        if tests:
            for script in ("validate.py", "selftest.py"):
                r = subprocess.run([sys.executable, str(fresh / "07_SYSTEM/scripts" / script)], cwd=fresh,
                                   capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1200)
                last = (r.stdout.strip().splitlines() or ["(пусто)"])[-1]
                print(f"свежий клон: {script} → {last}")
                if r.returncode != 0:
                    findings.append(Finding("FRESH_TESTS", script, 0, "", last))
        print(f"свежий клон проверен: {len(got)} файлов")
    finally:
        shutil.rmtree(fresh.parent, ignore_errors=True)
    return verdict(findings)


def main(argv=None) -> int:
    L.setup_stdout()
    ap = argparse.ArgumentParser(description="Открытая копия без личных данных (ADR-046, ADR-047, ADR-048)")
    ap.add_argument("--root", default=str(L.REPO), help="рабочий репозиторий (по умолчанию — этот)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--out", required=True)
    s = sub.add_parser("scan")
    s.add_argument("target")
    s.add_argument("--git", action="store_true")
    s.add_argument("--email")
    p = sub.add_parser("publish")
    p.add_argument("--repo", required=True)
    p.add_argument("--push", action="store_true")
    p.add_argument("--email")
    p.add_argument("--no-tests", action="store_true")
    p.add_argument("--replace-history", action="store_true",
                   help="один коммит без родителей вместо всей истории копии, push --force-with-lease (ADR-048)")
    a = ap.parse_args(argv)
    root = Path(a.root)
    try:
        if a.cmd == "build":
            return cmd_build(root, Path(a.out))
        if a.cmd == "scan":
            return cmd_scan(root, Path(a.target), a.git, a.email)
        return cmd_publish(root, Path(a.repo), a.push, a.email, not a.no_tests, a.replace_history)
    except ConfigError as e:
        print(f"CONFIG  {e}")
        print("VERDICT: FAIL (CONFIG×1)")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
