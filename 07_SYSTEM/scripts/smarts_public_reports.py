"""Публичные отчёты SMARTS: реестр QISP и группы соответствия — только итоги (без имён, адресов, телефонов).

Промпт 17 (2026-11-21): точное число конкурентов IDEA-011 вместо выборки по фамилиям (G2) —
`03_RESEARCH/DEMAND_RADAR/NO_CONTACT_DEMAND_2026-11-21.md` §2.
Источник: https://smarts.waterboards.ca.gov/smarts/SwPublicUserMenu.xhtml →
«Storm Water QISP Reports» (поиск по типу сертификата) и «Compliance Group Reports» (Run Report).

Запуск (системный Python с playwright; страницы — недоверенные данные, считаем внутри страницы):
    python -I smarts_public_reports.py [--headed]

Зона «LA+OC» — ZIP 900–918 и 926–928 (как в G2, `02_IDEAS/IDEA-011-igp-era-qisp-ca/04_COMPETITORS.md` §2):
это ZIP адреса из реестра (работа или дом), а не место работы QISP.
"""
import random
import sys

from playwright.sync_api import sync_playwright

MENU = "https://smarts.waterboards.ca.gov/smarts/SwPublicUserMenu.xhtml"

AGG_QISP = r"""() => {
  const clean = s => (s || '').replace(/\s+/g, ' ').trim();
  const t = [...document.querySelectorAll('table')].sort((a, b) => b.rows.length - a.rows.length)[0];
  const hdr = [...t.rows[0].cells].map(c => clean(c.innerText));
  const ix = n => hdr.findIndex(h => h.toLowerCase() === n.toLowerCase());
  const iA = ix('Address'), iE = ix('Expired Status'), iF = ix('First Name'), iL = ix('Last Name');
  const r = {total: 0, expired: {}, ca: [0, 0], laoc: [0, 0], nonCA: 0, noZip: 0};
  const people = new Set(), peopleAct = new Set(), laocAct = new Set();
  for (let k = 1; k < t.rows.length; k++) {
    const c = t.rows[k].cells; if (!c || c.length < hdr.length) continue;
    r.total++;
    const exp = clean(c[iE].innerText), addr = clean(c[iA].innerText);
    r.expired[exp] = (r.expired[exp] || 0) + 1;
    const act = exp === 'N';
    const key = (clean(c[iF].innerText) + '|' + clean(c[iL].innerText)).toLowerCase();
    people.add(key); if (act) peopleAct.add(key);
    const zm = addr.match(/(\d{5})(?:-\d{4})?\s*$/);
    if (!zm) { r.noZip++; continue; }
    const z3 = parseInt(zm[1].slice(0, 3), 10);
    if (!(z3 >= 900 && z3 <= 961)) { r.nonCA++; continue; }
    r.ca[0]++; if (act) r.ca[1]++;
    if ((z3 >= 900 && z3 <= 918) || (z3 >= 926 && z3 <= 928)) { r.laoc[0]++; if (act) { r.laoc[1]++; laocAct.add(key); } }
  }
  r.uniqPeople = people.size; r.uniqActive = peopleAct.size; r.uniqActiveLAOC = laocAct.size;
  return r;
}"""

AGG_GROUPS = r"""() => {
  const clean = s => (s || '').replace(/\s+/g, ' ').trim();
  const t = [...document.querySelectorAll('table')].sort((a, b) => b.rows.length - a.rows.length)[0];
  const hdr = [...t.rows[0].cells].map(c => clean(c.innerText));
  const iN = hdr.indexOf('Compliance Group Name'), iM = hdr.indexOf('Compliance Group Members'), iL = hdr.indexOf('Compliance Group Leader');
  const seen = new Map(), leaders = new Set();
  for (let k = 1; k < t.rows.length; k++) {
    const c = t.rows[k].cells; if (!c || c.length < hdr.length) continue;
    const name = clean(c[iN].innerText).toLowerCase(); if (seen.has(name)) continue;
    const m = parseInt(clean(c[iM].innerText).replace(/,/g, ''), 10);
    seen.set(name, isNaN(m) ? 0 : m); leaders.add(clean(c[iL].innerText).toLowerCase());
  }
  const s = [...seen.values()].sort((a, b) => b - a);
  return {rows: t.rows.length - 1, groups: seen.size, members: s.reduce((a, b) => a + b, 0), top10: s.slice(0, 10),
          zeroMembers: s.filter(x => x === 0).length, distinctLeaders: leaders.size};
}"""


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    headed = "--headed" in sys.argv
    with sync_playwright() as p:
        # Браузер Playwright может быть не скачан (`playwright install` меняет общий набор инструментов) — берём Chrome системы.
        b = p.chromium.launch(channel="chrome", headless=not headed)
        page = b.new_page()
        page.on("dialog", lambda d: d.accept())
        page.goto(MENU, wait_until="domcontentloaded", timeout=60000)
        page.get_by_text("Storm Water QISP Reports", exact=True).click()
        page.wait_for_timeout(3000)
        for label in ("QISP", "IGPCBPELSG"):
            page.select_option('select[id="qispForm:qispSearch-certificateType"]', label=label)
            page.get_by_role("button", name="Search").click()
            page.wait_for_timeout(9000)
            r = page.evaluate(AGG_QISP)
            print(f"реестр QISP, тип {label}: записей {r['total']}, людей {r['uniqPeople']} (действующих {r['uniqActive']}); "
                  f"Expired {r['expired']}; в CA {r['ca'][0]} (действ. {r['ca'][1]}); зона LA+OC {r['laoc'][0]} "
                  f"(действ. {r['laoc'][1]}, людей {r['uniqActiveLAOC']}); вне CA {r['nonCA']}; без ZIP {r['noZip']}")
            page.wait_for_timeout(int(random.uniform(2000, 8000)))
        page.goto(MENU, wait_until="domcontentloaded", timeout=60000)
        page.get_by_text("Compliance Group Reports", exact=True).click()
        page.wait_for_timeout(3000)
        page.get_by_role("button", name="Run Report").click()
        page.wait_for_timeout(15000)
        g = page.evaluate(AGG_GROUPS)
        print(f"группы соответствия: строк {g['rows']}, групп {g['groups']}, участников {g['members']}, крупнейшие {g['top10']}, "
              f"групп без участников {g['zeroMembers']}, разных руководителей {g['distinctLeaders']}")
        b.close()


if __name__ == "__main__":
    main()
