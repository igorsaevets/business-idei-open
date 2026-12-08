"""award_radar.py — узкий радар госзакупок по сырым наградам USAspending (промпт 4, 2026-11-23, ADR-031).

Зачем: у награды есть число предложений, покупатель и победитель — конкурентов видно по сделкам, а не по поиску.

Подкоманды:
  fetch   — заказывает выгрузку наград (Advanced Search download, ключ не нужен) с фильтрами нокаутов, ждёт файл,
            скачивает zip и пишет рядом manifest-<метка>.json (фильтры, время, HTTP-статусы, размер, sha256).
            Фильтры по умолчанию: новые награды за окно (date_type new_awards_only); типы B (purchase order) и
            D (definitive contract) — без заказов по чужим IDIQ и BPA; сумма от --min до --max (по умолчанию
            $25,000 — выше этого заказ обязан висеть на SAM.gov, FAR 5.101(a)(1); до $350,000 — порог SAT);
            set-aside только NONE / SBA / SBP (K4: 8(a), HUBZone, WOSB, SDVOSB, VOSB владельцу закрыты);
            конкурс A / D / F (full and open; после исключения источников; конкурс по SAP).
  analyze — по выгрузке текущего окна (и, по желанию, прошлого) считает по каждой нише (PSC или NAICS)
            числители и знаменатели: награды, закупки (solicitation), покупатели (офисы), повторные покупатели,
            победители, доли топ-1 и топ-5 победителей, предложения (с полем / с одним / медиана),
            «старожилы» (пара офис + победитель была в прошлом окне), штаты, сумма, тренд к прошлому окну.
            Имён исполнителей в CSV нет: среди них бывают физлица.
  header  — печатает только имена колонок выгрузки (без значений).
  screen  — применяет правила §0 из DAILY_2026-11-23.md к CSV ниш: воронка и первые ниши по сумме «одно предложение».
  samples — случайные описания наград одной ниши (ведомство, штат, сумма, предложения), без имён исполнителей.
  openness — по счётчику API: сколько наград B+D в диапазоне сумм есть в нише и сколько из них открыто владельцу.
  v2 (промпт 21, правила — DAILY_2026-11-23b.md §0):
  analyze2 — то же, что analyze, плюс: доля долларов наград с одним предложением у «вероятных производителей»
            (крупный победитель или слово из его имени в описании), доля флага manufacturer_of_goods, доля
            «посредников» (≥ 2 чужих штатов за 24 мес), срок до первого счёта (K2). Имён в CSV нет.
  screen2 — правила 1–7 (у услуг --low=1 — пониженный порог потока $1.65M), список по долларам «не у производителей».
  hand    — проверка правил v2 на 15 нишах, отсеянных вручную в промптах 4 и 20 (нужно отсеять ≥ 13).
  vehicles — по счётчику API: заказы A+C по чужим контрактам против B+D и доля открытых B+D (справочно).
  --selfcheck — подсчёты и правила на синтетических строках.

Запуск (выгрузка — недоверенные данные: только python -I, пути аргументами):
  python -I award_radar.py fetch <out_dir> --label=cur --start=2025-08-01 --end=2026-07-31
  python -I award_radar.py resume <out_dir> <имя_файла.zip> --label=cur --start=… --end=…   (после сетевого сбоя)
  python -I award_radar.py header <file.zip>
  python -I award_radar.py analyze <cur.zip> --prev=<prev.zip> --out=<niches.csv> [--by=psc|naics]
  python -I award_radar.py screen <niches.csv> [--by=psc|naics] [--top=15] [--kind=all|service|product]
  python -I award_radar.py samples <cur.zip> <код> [--k=8] [--by=psc|naics]
  python -I award_radar.py openness <код> [<код> …] [--by=psc|naics]
  python -I award_radar.py analyze2 <cur.zip> --prev=<prev.zip> --out=<niches_v2.csv> [--by=psc|naics]
  python -I award_radar.py screen2 <niches_v2.csv> [--by=psc|naics] [--top=20] [--kind=all|service|product] [--low=1]
  python -I award_radar.py hand <niches_v2_psc.csv>
  python -I award_radar.py vehicles <код> [<код> …] [--by=psc|naics]
  python -I award_radar.py --selfcheck
"""
import csv
import hashlib
import io
import json
import random
import re
import statistics
import sys
import time
import urllib.error
import urllib.request
import zipfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

API = "https://api.usaspending.gov/api/v2"
SET_ASIDE_OK = ["NONE", "SBA", "SBP"]
EXTENT_OK = ["A", "D", "F"]
AWARD_TYPES = ["B", "D"]


def _req(url, body=None, timeout=180, tries=6):
    """HTTP с повтором при сетевом сбое (2026-11-23: DNS-сбой getaddrinfo 11002 убил два 40-минутных ожидания).
    HTTP-ошибку сервера не повторяем: её код — ответ, а не «0 наград» (R-016)."""
    data = json.dumps(body).encode() if body is not None else None
    for i in range(tries):
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"},
                                     method="POST" if body is not None else "GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, r.read()
        except urllib.error.HTTPError:
            raise
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            if i == tries - 1:
                raise
            print(f"  сетевой сбой ({e}); повтор {i + 1}/{tries - 1}")
            time.sleep(random.uniform(5, 11) * (i + 1))


def filters(start, end, lo, hi):
    return {
        "award_type_codes": AWARD_TYPES,
        "time_period": [{"start_date": start, "end_date": end, "date_type": "new_awards_only"}],
        "award_amounts": [{"lower_bound": lo, "upper_bound": hi}],
        "set_aside_type_codes": SET_ASIDE_OK,
        "extent_competed_type_codes": EXTENT_OK,
    }


def fetch(out_dir, label, start, end, lo, hi):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    f = filters(start, end, lo, hi)
    log = {"label": label, "requested_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "filters": f, "http": []}
    st, raw = _req(API + "/search/spending_by_award_count/", {"filters": f})
    expected = json.loads(raw)["results"]["contracts"]
    log["http"].append(["spending_by_award_count", st])
    log["expected_awards"] = expected
    print(f"[{label}] ожидаем наград по счётчику API: {expected}")
    st, raw = _req(API + "/download/awards/", {"filters": f, "file_format": "csv"})
    log["http"].append(["download/awards", st])
    job = json.loads(raw)
    status_url, file_url, name = job.get("status_url"), job.get("file_url"), job.get("file_name")
    if st != 200 or not status_url or not file_url:
        print(f"FAIL: download/awards вернул HTTP {st}, ответ без status_url/file_url — это НЕ «0 наград»")
        return 1
    print(f"[{label}] заказан файл {name}")
    log["file_url_job"] = file_url
    return wait_download(out, label, name, status_url, log)


def wait_download(out, label, name, status_url, log):
    t0, last = time.time(), None
    while True:
        time.sleep(random.uniform(5, 11))
        st, raw = _req(status_url)
        s = json.loads(raw)
        if s.get("status") != last:
            print(f"[{label}] статус: {s.get('status')} ({round(time.time() - t0)} с)")
            last = s.get("status")
        if s.get("status") == "finished":
            log["http"].append(["download/status finished", st])
            log["api_total_rows"] = s.get("total_rows")
            file_url = s.get("file_url") or log.get("file_url_job")
            break
        if s.get("status") == "failed" or time.time() - t0 > 3600:
            print(f"FAIL: статус выгрузки {s.get('status')}: {str(s.get('message'))[:300]}")
            return 1
    st, blob = _req(file_url, timeout=900)
    log["http"].append(["file", st])
    dest = out / name
    dest.write_bytes(blob)
    if st != 200 or not zipfile.is_zipfile(dest):
        print(f"FAIL: файл HTTP {st}, не zip")
        return 1
    log.update(file=name, bytes=len(blob), sha256=hashlib.sha256(blob).hexdigest(),
               finished_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    (out / f"manifest-{label}.json").write_text(json.dumps(log, indent=1), encoding="utf-8")
    print(f"[{label}] OK: {name}, {len(blob):,} байт, строк по API {log.get('api_total_rows')}, "
          f"ожидали {log.get('expected_awards')}")
    return 0


def resume(out_dir, label, name, start, end, lo, hi):
    """Дождаться уже заказанного файла (после сетевого сбоя), не заказывая новый."""
    f = filters(start, end, lo, hi)
    st, raw = _req(API + "/search/spending_by_award_count/", {"filters": f})
    log = {"label": label, "resumed_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "filters": f,
           "http": [["spending_by_award_count", st]], "expected_awards": json.loads(raw)["results"]["contracts"]}
    return wait_download(Path(out_dir), label, name, f"{API}/download/status/?file_name={name}", log)


def iter_rows(zpath):
    with zipfile.ZipFile(zpath) as z:
        # только сводки основных наград: в том же zip лежат субподряды (Contracts_Subawards_*.csv) — их не смешиваем
        names = [n for n in z.namelist() if n.lower().endswith(".csv") and "primeawardsummaries" in n.lower()]
        if not names:
            raise SystemExit(f"FAIL: в {zpath} нет CSV с контрактами: {z.namelist()}")
        for n in names:
            with z.open(n) as fh:
                yield from csv.DictReader(io.TextIOWrapper(fh, encoding="utf-8", newline=""))


def header(zpath):
    with zipfile.ZipFile(zpath) as z:
        for n in z.namelist():
            print(f"файл: {n}")
            if n.lower().endswith(".csv"):
                with z.open(n) as fh:
                    cols = next(csv.reader(io.TextIOWrapper(fh, encoding="utf-8", newline="")))
                print(f"  колонок {len(cols)}: " + ", ".join(cols))
    return 0


def offers_int(v):
    v = (v or "").strip()
    return int(v) if v.isdigit() and int(v) > 0 else None


def norm(row, by):
    """Одна награда → поля для подсчёта. Ключ ниши — PSC (4 знака) или NAICS (6 знаков)."""
    code = (row.get("product_or_service_code") if by == "psc" else row.get("naics_code")) or ""
    desc = (row.get("product_or_service_code_description") if by == "psc" else row.get("naics_description")) or ""
    office = row.get("awarding_office_code") or ("SUB:" + (row.get("awarding_sub_agency_code") or "?"))
    return {
        "niche": code.strip(), "niche_desc": desc.strip(),
        "office": office.strip(), "agency": (row.get("awarding_agency_name") or "").strip(),
        "winner": (row.get("recipient_uei") or row.get("recipient_name") or "?").strip().upper(),
        "amount": float(row.get("total_obligated_amount") or 0),
        "offers": offers_int(row.get("number_of_offers_received")),
        "sol": (row.get("solicitation_identifier") or "").strip(),
        "state": (row.get("primary_place_of_performance_state_code") or "").strip(),
        "set_aside": (row.get("type_of_set_aside_code") or "").strip(),
        "proc": (row.get("solicitation_procedures_code") or "").strip(),
    }


def wilson_lo(k, n, z=1.959964):
    if n == 0:
        return 0.0
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    a = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5)
    return (c - a) / d


def aggregate(cur, prev=None):
    """cur, prev — списки словарей norm(). Возвращает {ниша: метрики} с числителями и знаменателями."""
    prev_pairs = defaultdict(set)
    prev_n = Counter()
    for r in prev or []:
        prev_pairs[r["niche"]].add((r["office"], r["winner"]))
        prev_n[r["niche"]] += 1
    groups = defaultdict(list)
    for r in cur:
        groups[r["niche"]].append(r)
    out = {}
    for niche, rs in groups.items():
        n = len(rs)
        offices = Counter(r["office"] for r in rs)
        winners = Counter(r["winner"] for r in rs)
        offs = [r["offers"] for r in rs if r["offers"] is not None]
        one = sum(1 for o in offs if o == 1)
        sols = {r["sol"] for r in rs if r["sol"]}
        states = Counter(r["state"] for r in rs if r["state"])
        incumb = sum(1 for r in rs if (r["office"], r["winner"]) in prev_pairs.get(niche, set()))
        top = winners.most_common(5)
        out[niche] = {
            "niche": niche, "desc": rs[0]["niche_desc"][:80], "awards": n,
            "amount_usd": round(sum(r["amount"] for r in rs)),
            "median_usd": round(statistics.median(r["amount"] for r in rs)),
            "solicitations": len(sols), "awards_without_sol_id": sum(1 for r in rs if not r["sol"]),
            "buyers": len(offices), "repeat_buyers": sum(1 for c in offices.values() if c >= 2),
            "agencies": len({r["agency"] for r in rs}),
            "winners": len(winners), "top1_awards": top[0][1], "top5_awards": sum(c for _, c in top),
            "with_offers": len(offs), "one_offer": one,
            "one_offer_usd": round(sum(r["amount"] for r in rs if r["offers"] == 1)),
            "one_offer_wilson_lo": round(wilson_lo(one, len(offs)), 3),
            "median_offers": statistics.median(offs) if offs else None,
            "incumbent_awards": incumb if prev is not None else None,
            "states": len(states), "top_state_awards": states.most_common(1)[0][1] if states else 0,
            "sb_setaside_awards": sum(1 for r in rs if r["set_aside"] in ("SBA", "SBP")),
            "prev_awards": prev_n.get(niche, 0) if prev is not None else None,
        }
    return out


def analyze(cur_zip, prev_zip, out_csv, by):
    cur = [norm(r, by) for r in iter_rows(cur_zip)]
    prev = [norm(r, by) for r in iter_rows(prev_zip)] if prev_zip else None
    agg = aggregate(cur, prev)
    cols = list(next(iter(agg.values())).keys())
    with open(out_csv, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for k in sorted(agg, key=lambda k: -agg[k]["awards"]):
            w.writerow(agg[k])
    blank = sum(1 for r in cur if r["offers"] is None)
    print(f"наград в текущем окне: {len(cur)}; без числа предложений: {blank}; ниш ({by}): {len(agg)}")
    if prev is not None:
        print(f"наград в прошлом окне: {len(prev)}")
    print(f"записано: {out_csv}")
    return 0


def is_product(code, by):
    code = (code or "").strip()
    if by == "psc":
        return code[:1].isdigit()
    return code[:2] in ("31", "32", "33", "42")


def rules(m, by):
    """Правила §0 из DAILY_2026-11-23.md. Возвращает список (номер правила, прошло ли)."""
    f = lambda k: float(m[k]) if m.get(k) not in (None, "", "None") else None  # noqa: E731
    n = f("awards")
    flow_min = 10e6 if is_product(m["niche"], by) else 3.3e6
    prev = f("prev_awards")
    return [
        (1, n >= 50 and f("buyers") >= 20 and f("amount_usd") >= flow_min),
        (2, f("one_offer_wilson_lo") >= 0.30 and f("median_offers") is not None and f("median_offers") <= 2),
        (3, f("top5_awards") / n <= 0.40 and (f("incumbent_awards") is None or f("incumbent_awards") / n <= 0.50)),
        (4, prev is None or prev == 0 or n >= 0.7 * prev),
        (5, f("with_offers") / n >= 0.70),
    ]


def screen(niches_csv, by, top, kind="all"):
    rows = list(csv.DictReader(open(niches_csv, encoding="utf-8")))
    if kind != "all":  # services / products — отдельные списки, правила те же
        rows = [m for m in rows if is_product(m["niche"], by) == (kind == "product")]
    seq = [len(rows)]
    alive = rows
    for k in range(1, 6):
        alive = [m for m in alive if dict(rules(m, by))[k]]
        seq.append(len(alive))
    alone = [sum(1 for m in rows if dict(rules(m, by))[k]) for k in range(1, 6)]
    print(f"ниш всего: {seq[0]}; после правил 1…5 по очереди: {seq[1:]}; каждое правило отдельно: {alone}")
    alive.sort(key=lambda m: -float(m["one_offer_usd"]))
    print("код | описание | наград | покупателей | $млн | одно предл./с полем | медиана | топ-5 % | старожилы % | к прошлому | штатов | $млн с одним предл.")
    for m in alive[:top]:
        n = int(m["awards"])
        inc = f"{int(m['incumbent_awards']) / n:.0%}" if m["incumbent_awards"] not in ("", "None") else "—"
        tr = f"{n / int(m['prev_awards']):.2f}" if m["prev_awards"] not in ("", "None", "0") else "—"
        print(f"{m['niche']} | {m['desc'][:42]} | {n} | {m['buyers']} | {int(m['amount_usd']) / 1e6:.1f} | "
              f"{m['one_offer']}/{m['with_offers']} | {m['median_offers']} | {int(m['top5_awards']) / n:.0%} | {inc} | "
              f"{tr} | {m['states']} | {int(m['one_offer_usd']) / 1e6:.2f}")
    return 0


def samples(zpath, by, code, k, seed=20261123):
    """k случайных наград ниши: ведомство, штат, сумма, предложения, описание. Без имён исполнителей."""
    rows = [r for r in iter_rows(zpath)
            if ((r.get("product_or_service_code") if by == "psc" else r.get("naics_code")) or "").strip() == code]
    random.Random(seed).shuffle(rows)
    print(f"ниша {code}: наград {len(rows)}; примеры {min(k, len(rows))}")
    for r in rows[:k]:
        d = (r.get("prime_award_base_transaction_description") or r.get("transaction_description") or "")
        print(f"  {(r.get('awarding_sub_agency_name') or '')[:28]} | {r.get('primary_place_of_performance_state_code')} | "
              f"${float(r.get('total_obligated_amount') or 0):,.0f} | предл. {r.get('number_of_offers_received')} | "
              f"{' '.join(d.split())[:110]}")
    return 0


def openness(codes, start, end, lo, hi, by):
    """Сколько наград B+D в диапазоне сумм вообще есть в нише и сколько из них открыты владельцу (фильтры K4 и конкурс).
    Это и сверка: число открытых должно совпасть с подсчётом analyze по выгрузке."""
    key = "psc_codes" if by == "psc" else "naics_codes"
    print("код | всего B+D в диапазоне | открыто (set-aside NONE/SBA/SBP, конкурс A/D/F) | доля открытых")
    for code in codes:
        f = filters(start, end, lo, hi)
        allf = {k: v for k, v in f.items() if k not in ("set_aside_type_codes", "extent_competed_type_codes")}
        n_all = json.loads(_req(API + "/search/spending_by_award_count/", {"filters": dict(allf, **{key: [code]})})[1])
        n_open = json.loads(_req(API + "/search/spending_by_award_count/", {"filters": dict(f, **{key: [code]})})[1])
        a, o = n_all["results"]["contracts"], n_open["results"]["contracts"]
        print(f"{code} | {a} | {o} | {o / a:.0%}" if a else f"{code} | 0 | {o} | —")
        time.sleep(random.uniform(0.5, 2.0))
    return 0


# ---------- v2 (промпт 21): кто побеждает в наградах с одним предложением, срок до первого счёта ----------
# Правила и калибровка — DAILY_2026-11-23b.md §0 (записаны и закоммичены до подсчёта, коммит 979c089).
NAME_STOP = {"INC", "LLC", "CORP", "CORPORATION", "COMPANY", "TECHNOLOGIES", "TECHNOLOGY", "SOLUTIONS", "SYSTEMS",
             "SOFTWARE", "SERVICES", "SERVICE", "GROUP", "INTERNATIONAL", "GOVERNMENT", "FEDERAL", "ASSOCIATES",
             "AMERICA", "USA", "THE", "AND", "HOLDINGS", "INDUSTRY", "INDUSTRIES", "GLOBAL", "DATA", "NETWORK",
             "NETWORKS", "COMMUNICATIONS", "ENTERPRISES", "PARTNERS", "CONSULTING", "INFORMATION", "MANAGEMENT",
             "STRATEGIC", "SUPPORT", "INNOVATIONS", "RESOURCES", "TECHNICAL", "NATIONAL", "AMERICAN", "PUBLISHING",
             "SCIENTIFIC", "ACQUISITIONS", "CONTRACTING", "EMERGING", "MISCELLANEOUS", "FOREIGN", "AWARDEES",
             "FINANCIAL", "PRECISION", "HEALTHCARE", "MEDICAL", "INCORPORATED", "FUTURE", "LABORATORY",
             "MANUFACTURING", "INTELLIGENCE", "NORTH", "SOUTH", "EAST", "WEST", "MARINE", "ELECTRIC", "ELECTRICAL",
             "ELECTRONICS", "ENGINEERING", "EQUIPMENT", "PRODUCTS", "SUPPLY", "COMPANIES", "LIMITED", "TRADING",
             "REPAIR", "POWER", "DIESEL", "WORKS", "CONTROLS"}  # то же множество, что в калибровке p21 calib.py
MAKER_MAX = 0.40        # правило 6: доля долларов наград с одним предложением у «вероятных производителей»
K2_MAX = 90             # правило 7: дней до первого счёта
SAM_DAYS = 21           # регистрация в SAM (как в промпте 20)
SERVICE_FLOW_LOW = 1.65e6  # пониженный порог потока услуг (20 % потока = $330K выручки)
MIN_STATES = 2          # «посредник»: работал хотя бы в 2 штатах, кроме своих, за 24 мес
HAND_REJECTED = ["5340", "5998", "2040", "2090", "5999", "2540", "3010", "3020", "2510", "5895",
                 "6515", "J065", "J066", "7A21", "J020"]  # отсеяны вручную в промптах 4 и 20


def name_tokens(*names):
    out = set()
    for n in names:
        out |= {t for t in re.findall(r"[A-Z0-9]{4,}", (n or "").upper()) if t not in NAME_STOP and not t.isdigit()}
    return out


def brand_match(name, parent, desc):
    """Слово из имени победителя или его материнской фирмы есть в описании награды (начало слова)."""
    d = (desc or "").upper()
    return any(re.search(r"\b" + re.escape(t), d) for t in name_tokens(name, parent))


def _day(s):
    try:
        return datetime.strptime((s or "").strip()[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def first_invoice_days(period, product):
    """Дни от награды до первого счёта (правило 7): срочный договор услуг и годовой срок товара — 30 дней."""
    if product:
        return 30 if 350 <= period <= 380 else period
    return 30 if period >= 180 else period


def compact(row, by):
    """norm() плюс поля v2. Имя победителя идёт только в признак бренда и в вывод не попадает."""
    m = norm(row, by)
    desc = row.get("prime_award_base_transaction_description") or row.get("transaction_description") or ""
    m.update({
        "size": (row.get("contracting_officers_determination_of_business_size_code") or "").strip(),
        "mfg": (row.get("manufacturer_of_goods") or "").strip().lower() in ("t", "true"),
        "brand": brand_match(row.get("recipient_name"), row.get("recipient_parent_name"), desc) if m["offers"] == 1 else False,
        "sol_date": _day(row.get("solicitation_date")),
        "award_date": _day(row.get("award_base_action_date")),
        "end_date": _day(row.get("period_of_performance_current_end_date")),
        "home": (row.get("recipient_state_code") or "").strip(),
        # товар или услуга — по PSC самой награды (правило 7 «по каждой награде»), а не по коду ниши: в NAICS услуг
        # лежат и товары (488190: запчасти DLA с поставкой ~217 дней) — исправлено 2026-11-23 после ручной проверки
        "product": is_product(row.get("product_or_service_code"), "psc"),
    })
    return m


def manager_set(rows):
    home, work = defaultdict(set), defaultdict(set)
    for r in rows:
        if r["home"]:
            home[r["winner"]].add(r["home"])
        if r["state"]:
            work[r["winner"]].add(r["state"])
    return {w for w in work if len(work[w] - home[w]) >= MIN_STATES}


def sol_days(rs):
    return [(r["award_date"] - r["sol_date"]).days for r in rs
            if r["sol_date"] and r["award_date"] and r["sol_date"] <= r["award_date"]]


def v2_niche(rs, sol_global, mgr):
    one = [r for r in rs if r["offers"] == 1]
    usd1 = sum(r["amount"] for r in one)
    share = lambda pred: round(sum(r["amount"] for r in one if pred(r)) / usd1, 3) if usd1 else None  # noqa: E731
    maker = lambda r: r["size"] == "O" or r["brand"]  # noqa: E731
    sol = sol_days(rs)
    inv = [first_invoice_days((r["end_date"] - r["award_date"]).days, r["product"]) for r in rs
           if r["award_date"] and r["end_date"] and r["end_date"] >= r["award_date"]]
    sol_med = statistics.median(sol) if len(sol) >= 10 else sol_global
    inv_med = statistics.median(inv) if inv else None
    maker_usd = sum(r["amount"] for r in one if maker(r))
    return {
        "maker_share": share(maker), "mfg_share": share(lambda r: r["mfg"]),
        "small_nonmaker_share": share(lambda r: not maker(r) and not r["mfg"]),
        "mgr_one_share": round(sum(1 for r in one if r["winner"] in mgr) / len(one), 3) if one else None,
        "addressable_one_usd": round(usd1 - maker_usd),
        "sol_n": len(sol), "sol_med": sol_med, "sol_from_all": int(len(sol) < 10),
        "inv_n": len(inv), "inv_med": inv_med,
        "k2_days": round(SAM_DAYS + sol_med + inv_med) if inv_med is not None and sol_med is not None else None,
    }


def analyze2(cur_zip, prev_zip, out_csv, by):
    cur = [compact(r, by) for r in iter_rows(cur_zip)]
    prev = [compact(r, by) for r in iter_rows(prev_zip)] if prev_zip else []
    agg = aggregate(cur, prev if prev_zip else None)
    mgr = manager_set(cur + prev)
    sol_global = statistics.median(sol_days(cur))
    groups = defaultdict(list)
    for r in cur:
        groups[r["niche"]].append(r)
    for niche, rs in groups.items():
        agg[niche].update(v2_niche(rs, sol_global, mgr))
    cols = list(next(iter(agg.values())).keys())
    with open(out_csv, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for k in sorted(agg, key=lambda k: -agg[k]["awards"]):
            w.writerow(agg[k])
    print(f"наград: текущее окно {len(cur)}, прошлое {len(prev)}; ниш ({by}) {len(agg)}; «посредников» {len(mgr)} "
          f"из {len({r['winner'] for r in cur + prev})} победителей; медиана «объявление → награда» по всем {sol_global} дн. "
          f"(дата объявления есть у {len(sol_days(cur))} из {len(cur)})")
    print(f"записано: {out_csv}")
    return 0


def rules2(m, by, low=False):
    """Правила 1–7 из DAILY_2026-11-23b.md §0. low — пониженный порог потока услуг в правиле 1."""
    f = lambda k: float(m[k]) if m.get(k) not in (None, "", "None") else None  # noqa: E731
    out = rules(m, by)
    if low and not is_product(m["niche"], by):
        out[0] = (1, f("awards") >= 50 and f("buyers") >= 20 and f("amount_usd") >= SERVICE_FLOW_LOW)
    ms, k2 = f("maker_share"), f("k2_days")
    return out + [(6, ms is not None and ms <= MAKER_MAX), (7, k2 is not None and k2 <= K2_MAX)]


def screen2(niches_csv, by, top, kind="all", low=False):
    rows = list(csv.DictReader(open(niches_csv, encoding="utf-8")))
    if kind != "all":
        rows = [m for m in rows if is_product(m["niche"], by) == (kind == "product")]
    seq, alive = [len(rows)], rows
    for k in range(1, 8):
        alive = [m for m in alive if dict(rules2(m, by, low))[k]]
        seq.append(len(alive))
    alone = [sum(1 for m in rows if dict(rules2(m, by, low))[k]) for k in range(1, 8)]
    print(f"ниш: {seq[0]}; после правил 1…7 по очереди: {seq[1:]}; каждое правило отдельно: {alone}"
          + ("; порог потока услуг пониженный" if low else ""))
    alive.sort(key=lambda m: -float(m["addressable_one_usd"]))
    print("код | описание | наград | покуп. | $млн | одно/с полем | медиана | топ-5 | старож. | произв. (оценка) | "
          "флаг mfg | посредн. | K2 = 21+объявл.+счёт | $млн одно предл. не у произв.")
    for m in alive[:top]:
        n = int(m["awards"])
        inc = f"{int(m['incumbent_awards']) / n:.0%}" if m["incumbent_awards"] not in ("", "None") else "—"
        pc = lambda k: f"{float(m[k]):.0%}" if m[k] not in ("", "None") else "—"  # noqa: E731
        q = "?" if m["sol_from_all"] == "1" else ""
        print(f"{m['niche']} | {m['desc'][:38]} | {n} | {m['buyers']} | {int(m['amount_usd']) / 1e6:.1f} | "
              f"{m['one_offer']}/{m['with_offers']} | {m['median_offers']} | {int(m['top5_awards']) / n:.0%} | {inc} | "
              f"{pc('maker_share')} | {pc('mfg_share')} | {pc('mgr_one_share')} | "
              f"{m['k2_days']} = 21+{m['sol_med']}{q}+{m['inv_med']} | {int(m['addressable_one_usd']) / 1e6:.2f}")
    return 0


def hand(niches_csv):
    """Правила v2 против ручных решений промптов 4 и 20: из 15 ниш нужно отсеять ≥ 13."""
    rows = {m["niche"]: m for m in csv.DictReader(open(niches_csv, encoding="utf-8"))}
    out = 0
    for c in HAND_REJECTED:
        if c not in rows:
            print(f"  {c}: нет в CSV")
            continue
        res = rules2(rows[c], "psc", low=True)
        failed = [k for k, ok in res if not ok]
        out += bool(failed)
        m = rows[c]
        print(f"  {c}: " + (f"отсеяна правилами {failed}" if failed else "ПРОШЛА") +
              f" (произв. {m['maker_share']}, K2 {m['k2_days']} = 21+{m['sol_med']}+{m['inv_med']})")
    print(f"отсеяно {out} из {len(HAND_REJECTED)}: " + ("VERDICT: OK" if out >= 13 else "VERDICT: FAIL — правилам v2 не доверяю"))
    return 0 if out >= 13 else 1


def vehicles(codes, start, end, lo, hi, by):
    """Справочно: заказы A (BPA call) и C (delivery order) по чужим контрактам против B+D; доля открытых B+D."""
    key = "psc_codes" if by == "psc" else "naics_codes"

    def count(f):
        return json.loads(_req(API + "/search/spending_by_award_count/", {"filters": f})[1])["results"]["contracts"]

    print("код | A+C по чужим контрактам | B+D всего | B+D открыто владельцу | доля по чужим | доля открытых B+D")
    for code in codes:
        f = dict(filters(start, end, lo, hi), **{key: [code]})
        base = {k: v for k, v in f.items() if k not in ("set_aside_type_codes", "extent_competed_type_codes")}
        n_ac = count(dict(base, award_type_codes=["A", "C"]))
        time.sleep(random.uniform(0.4, 1.6))
        n_bd = count(base)
        time.sleep(random.uniform(0.4, 1.6))
        n_open = count(f)
        tot = n_ac + n_bd
        print(f"{code} | {n_ac} | {n_bd} | {n_open} | {n_ac / tot:.0%} | " + (f"{n_open / n_bd:.0%}" if n_bd else "—")
              if tot else f"{code} | 0 | 0 | 0 | — | —")
        time.sleep(random.uniform(0.5, 2.0))
    return 0


def selfcheck():
    def r(niche, office, winner, offers, amount=30000, sol="S1", state="CA", sa="NONE"):
        return {"niche": niche, "niche_desc": "d", "office": office, "agency": "A", "winner": winner,
                "amount": amount, "offers": offers, "sol": sol, "state": state, "set_aside": sa, "proc": "SP1"}
    cur = [r("X", "o1", "w1", 1, sol="a"), r("X", "o1", "w2", 3, sol="b"), r("X", "o2", "w1", 1, sol="b"),
           r("X", "o3", "w3", None, sol="", state="TX", sa="SBA"), r("Y", "o1", "w9", 2)]
    prev = [r("X", "o1", "w1", 1), r("X", "o9", "w9", 4), r("Y", "o1", "w8", 1)]
    a = aggregate(cur, prev)
    x = a["X"]
    checks = [
        (x["awards"], 4), (x["buyers"], 3), (x["repeat_buyers"], 1), (x["winners"], 3), (x["top1_awards"], 2),
        (x["with_offers"], 3), (x["one_offer"], 2), (x["median_offers"], 1), (x["solicitations"], 2),
        (x["awards_without_sol_id"], 1), (x["incumbent_awards"], 1), (x["prev_awards"], 2), (x["states"], 2),
        (x["sb_setaside_awards"], 1), (a["Y"]["incumbent_awards"], 0), (x["one_offer_usd"], 60000), (offers_int("0"), None), (offers_int(""), None),
        (offers_int("7"), 7), (round(wilson_lo(5, 10), 3), 0.237),
        (is_product("6515", "psc"), True), (is_product("J065", "psc"), False), (is_product("423450", "naics"), True),
    ]
    good = {"niche": "J065", "awards": "100", "buyers": "30", "amount_usd": "4000000", "one_offer_wilson_lo": "0.35",
            "median_offers": "1", "top5_awards": "30", "incumbent_awards": "40", "prev_awards": "120",
            "with_offers": "90"}
    checks.append((all(ok for _, ok in rules(good, "psc")), True))
    for key, val, rule_no in [("amount_usd", "3000000", 1), ("one_offer_wilson_lo", "0.29", 2), ("median_offers", "3", 2),
                              ("top5_awards", "41", 3), ("incumbent_awards", "51", 3), ("prev_awards", "150", 4),
                              ("with_offers", "69", 5), ("buyers", "19", 1)]:
        checks.append((dict(rules(dict(good, **{key: val}), "psc"))[rule_no], False))
    checks.append((dict(rules(dict(good, niche="6515"), "psc"))[1], False))
    # v2: признак производителя, срок до первого счёта, посредники, правила 6–7 и пониженный порог услуг
    checks += [
        (name_tokens("THERMO ELECTRON NORTH AMERICA LLC"), {"THERMO", "ELECTRON"}),
        (brand_match("DASSAULT SYSTEMES SOLIDWORKS CORP", "", "SOLIDWORKS LICENSE RENEWAL"), True),
        (brand_match("ACME SUPPLY LLC", "", "VALVE, GLOBE"), False),
        (brand_match("SMALL SHOP LLC", "BIGBRAND HOLDINGS INC", "BIGBRAND PUMP OVERHAUL"), True),
        (brand_match("SUPPLY SERVICES LLC", "", "SUPPLY OF SERVICES"), False),
        (first_invoice_days(50, False), 50), (first_invoice_days(179, False), 179), (first_invoice_days(180, False), 30),
        (first_invoice_days(365, True), 30), (first_invoice_days(210, True), 210), (first_invoice_days(381, True), 381),
    ]
    from datetime import date as _date, timedelta as _td

    def c(winner, offers, amount, size="S", brand=False, mfg=False, sol=None, awd=None, end=None, home="CA", state="CA",
          product=False):
        return {"winner": winner, "offers": offers, "amount": amount, "size": size, "brand": brand, "mfg": mfg,
                "sol_date": sol, "award_date": awd, "end_date": end, "home": home, "state": state, "product": product}
    d0 = _date(2026, 1, 1)
    rs = [c("A", 1, 100, size="O", sol=d0, awd=d0 + _td(10), end=d0 + _td(60)),
          c("B", 1, 300, brand=True, sol=d0, awd=d0 + _td(20), end=d0 + _td(220)),
          c("C", 1, 600, mfg=True, awd=d0, end=d0 + _td(30)), c("D", 2, 999, awd=d0, end=d0 + _td(5))]
    v = v2_niche(rs, 15, {"C"})
    checks += [(v["maker_share"], 0.4), (v["mfg_share"], 0.6), (v["small_nonmaker_share"], 0.0),
               (v["mgr_one_share"], 0.333), (v["addressable_one_usd"], 600), (v["sol_med"], 15),
               (v["sol_from_all"], 1), (v["inv_med"], 30), (v["k2_days"], 66)]
    v10 = v2_niche([c("E", 2, 1, sol=d0, awd=d0 + _td(5), end=d0 + _td(9), product=True) for _ in range(10)], 99, set())
    checks += [(v10["sol_med"], 5), (v10["sol_from_all"], 0), (v10["k2_days"], 21 + 5 + 4), (v10["maker_share"], None)]
    # товар внутри «услужной» ниши: 220 дней поставки остаются 220 (не 30), как у запчастей DLA в NAICS 488190
    vp = v2_niche([c("P", 2, 1, awd=d0, end=d0 + _td(220), product=True) for _ in range(3)], 10, set())
    checks.append((vp["inv_med"], 220))
    checks.append((compact({"product_or_service_code": "1680", "naics_code": "488190"}, "naics")["product"], True))
    checks.append((manager_set([c("W1", 1, 1, home="VA", state="AK"), c("W1", 1, 1, home="VA", state="WA"),
                                c("W2", 1, 1, home="TX", state="LA"), c("W3", 1, 1, home="FL", state="GA"),
                                c("W3", 1, 1, home="GA", state="FL")]), {"W1"}))
    good2 = dict(good, maker_share="0.40", k2_days="90")
    checks.append((all(ok for _, ok in rules2(good2, "psc")), True))
    for key, val, rule_no in [("maker_share", "0.41", 6), ("maker_share", "", 6), ("k2_days", "91", 7), ("k2_days", "None", 7)]:
        checks.append((dict(rules2(dict(good2, **{key: val}), "psc"))[rule_no], False))
    low_svc = dict(good2, amount_usd="2000000")
    checks += [(dict(rules2(low_svc, "psc"))[1], False), (dict(rules2(low_svc, "psc", low=True))[1], True),
               (dict(rules2(dict(low_svc, niche="6515"), "psc", low=True))[1], False),
               (dict(rules2(dict(good2, amount_usd="1600000"), "psc", low=True))[1], False)]
    bad = [(i, got, exp) for i, (got, exp) in enumerate(checks) if got != exp]
    print("SELFCHECK: OK" if not bad else f"SELFCHECK: FAIL {bad}")
    return 0 if not bad else 1


def main():
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    argv = sys.argv[1:]
    if argv == ["--selfcheck"]:
        return selfcheck()
    pos = [a for a in argv if not a.startswith("--")]
    opt = dict(a[2:].split("=", 1) for a in argv if a.startswith("--") and "=" in a)
    if len(pos) == 2 and pos[0] == "fetch":
        return fetch(pos[1], opt.get("label", "cur"), opt["start"], opt["end"],
                     int(opt.get("min", 25000)), int(opt.get("max", 350000)))
    if len(pos) == 3 and pos[0] == "resume":
        return resume(pos[1], opt.get("label", "cur"), pos[2], opt["start"], opt["end"],
                      int(opt.get("min", 25000)), int(opt.get("max", 350000)))
    if len(pos) == 2 and pos[0] == "header":
        return header(pos[1])
    if len(pos) == 2 and pos[0] == "analyze":
        return analyze(pos[1], opt.get("prev"), opt["out"], opt.get("by", "psc"))
    if len(pos) == 2 and pos[0] == "screen":
        return screen(pos[1], opt.get("by", "psc"), int(opt.get("top", 15)), opt.get("kind", "all"))
    if len(pos) >= 2 and pos[0] == "openness":
        return openness(pos[1:], opt.get("start", "2025-08-01"), opt.get("end", "2026-07-31"),
                        int(opt.get("min", 25000)), int(opt.get("max", 350000)), opt.get("by", "psc"))
    if len(pos) == 3 and pos[0] == "samples":
        return samples(pos[1], opt.get("by", "psc"), pos[2], int(opt.get("k", 8)))
    if len(pos) == 2 and pos[0] == "analyze2":
        return analyze2(pos[1], opt.get("prev"), opt["out"], opt.get("by", "psc"))
    if len(pos) == 2 and pos[0] == "screen2":
        return screen2(pos[1], opt.get("by", "psc"), int(opt.get("top", 20)), opt.get("kind", "all"), opt.get("low") == "1")
    if len(pos) == 2 and pos[0] == "hand":
        return hand(pos[1])
    if len(pos) >= 2 and pos[0] == "vehicles":
        return vehicles(pos[1:], opt.get("start", "2025-08-01"), opt.get("end", "2026-07-31"),
                        int(opt.get("min", 25000)), int(opt.get("max", 350000)), opt.get("by", "psc"))
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
