# SCOPES — Universe нишевых scopes (NAICS × geo × клиент)

> Канон: `06_KNOWLEDGE/DEMAND_SUPPLY_RADAR.md:20` + `BUYER_PULL.md:1`. Единица — не отрасль, а `service × география × клиент`. LLM генерит из procurement descriptions, мы кураторим.

> ⚠️ 2026-11-02: список засеян сверху вниз (≈20 из 50 строк — электросети и трансформаторы, тема прошлого чата) — это смещение подтверждения. NAICS — примеры, не проверены. Следующий шаг — bottom-up: награды FY24–FY26 по ВСЕМ NAICS/PSC (USAspending без ключа или Tango) → доля full-and-open наград с 1 предложением → потом сравнить с этим списком.

> **Сверка с наградами 2026-11-23 (ADR-031, `DAILY_2026-11-23.md` §3).** Сверял 23 кода NAICS из этого списка по наградам USAspending за 12 месяцев. Брал только то, что открыто владельцу: $25K–350K, типы B и D, без 8(a)/HUBZone/WOSB/SDVOSB/VOSB, с конкурсом.
> - Все 5 правил прошли 2 кода: 541330 (инженерные услуги; строки 12, 19, 41) и 332999 (металлоизделия, производство; строка 32).
> - Ядро списка — электросети — не прошло правило о конкуренции: 541380 (испытания), 238210 (электромонтаж, медиана 5 предложений), 335311 (трансформаторы).
> - Приоритеты ниже — история; ниши теперь выбирает радар снизу вверх (`PIPELINE.md` v2.0).

## Приоритет A+ — гипотеза из чата ChatGPT (цитаты DOE подтверждены 2026-11-02; дефицит именно УСЛУГ тестирования данными не доказан — `DAILY_2026-10-28.md`)

| # | Scope (service) | NAICS (пример) | Гео | Клиент | Приоритет | Сигнал почему |
|---|---|---|---|---|---|---|
| 1 | transformer testing / DGA oil analysis | 541380 | Southern CA, TX, FL | municipal utilities, co-ops | A+ | DOE bottleneck + Pasadena 36→4 + Sources Sought VA |
| 2 | transformer refurbishment / rewinding | 335311 | TX, Midwest | utilities, industrial | A+ | limited domestic refurbishment capability [energy.gov] |
| 3 | transformer oil-filled equipment inspection | 541380 | CA, TX | Water & Power, utilities | A+ | Pasadena case |
| 4 | emergency switchgear repair | 238210 | Midwest, VA | hospitals, federal facilities | A+ | Sources Sought 7/23 окт 2026 [SAM.gov] |
| 5 | switchgear testing / commissioning | 238210 | Nationwide | federal, data centers | A+ | VA Sources Sought |
| 6 | substation maintenance / field service | 237130 | TX, Southeast | utilities, industrial | A+ | recurring critical + backlog |
| 7 | distribution transformer rental / temporary units | 532412 | TX, CA | utilities (emergency) | A+ | multi-year lead time 12–30 мес |
| 8 | transformer parts / bushings / sourcing used units | 335311 | Nationwide | utilities, contractors | A+ | supply chain |

## Приоритет A — recurring + buyer pull виден

| # | Scope | NAICS | Гео | Клиент | Приоритет | Сигнал |
|---|---|---|---|---|---|---|
| 9 | electrical testing / NETA acceptance testing | 541380 | CA, VA, TX | commercial, federal | A | recurring compliance |
| 10 | electrical inspection / IR thermography | 541380 | TX, FL, AZ | industrial, hospitals | A | reliability driven |
| 11 | fire alarm inspection / testing | 561621 | CA, TX, VA | commercial, schools | A | mandated periodic |
| 12 | wastewater controls / SCADA | 238210 / 541330 | CA, TX | municipalities | A | funded public projects, SUBNet |
| 13 | water/wastewater specialty subcontracting (coatings, piping) | 238120 / 237110 | CA, TX | prime contractors | A | SBA SUBNet pull |
| 14 | industrial coatings | 238320 | Gulf Coast, TX | industrial, utilities | A | PlanHub low bid density |
| 15 | generator load-bank testing | 541380 | FL, TX, CA | hospitals, data centers | A | recurring, emergency backup |
| 16 | NDT / weld inspection | 541380 | TX, Midwest | manufacturing, construction | A | qualified supply узкий |
| 17 | calibration / metrology lab | 541380 | CA, TX | manufacturing | A | cert required |
| 18 | electrical commissioning / startup | 238210 | Nationwide | construction primes | A | Controls commissioning 90/70 bids |

## Приоритет A- — vacancies + RFQ

| # | Scope | NAICS | Гео | Клиент | Приоритет |
|---|---|---|---|---|---|
| 19 | controls / PLC programming / integration | 541330 | Midwest, TX | factories | A- |
| 20 | industrial electrician / maintenance technician (managed service) | 238210 | TX, OH, MI | factories | A- |
| 21 | transformer technician (field) | 335311 | TX, CA | utilities, OEMs | A- |
| 22 | specialty industrial testing / QC lab | 541380 | CA, TX | manufacturers | A- |
| 23 | concrete / horizontal drilling / surveying (sub) | 237310 / 237110 | TX, CA | infra primes (Kiewit etc.) | A- |
| 24 | quality testing / inspection (sub) | 541380 | TX, CA | primes via SUBNet | A- |
| 25 | trucking / heavy haul for equipment | 484110 | TX, Southeast | utilities, construction | A- |

## Приоритет B+ / B — manufacturing RFQ + AI combo

| # | Scope | NAICS | Гео | Клиент | Приоритет |
|---|---|---|---|---|---|
| 26 | CNC machining specific size | 332710 | Midwest | OEMs | B+ |
| 27 | heat treatment | 332811 | Midwest, TX | manufacturers | B+ |
| 28 | coil winding / transformer components | 335311 | Nationwide | transformer OEMs | B+ |
| 29 | industrial control panels fabrication | 335314 | TX, CA | factories | B+ |
| 30 | precision welding / specialty metal fab | 332312 | TX, Midwest | construction/manufacturing | B+ |
| 31 | PCB assembly | 334418 | CA, TX | electronics | B+ |
| 32 | specialty manufacturing RFQ (broad) | 332999 | Nationwide | buyers MFG.com | B+ |
| 33 | AI + transformer field service (AI-assisted diagnostics) | 541512 + 335311 | CA, TX | utilities | B |
| 34 | AI + industrial inspections (drone + AI) | 541360 + 541380 | TX, CA | industrial | B |
| 35 | AI + water/wastewater operations | 541512 + 221320 | CA, TX | municipalities | B |

## Дополнительные (для 50)

| # | Scope | NAICS | Гео | Клиент | Приоритет |
|---|---|---|---|---|---|
| 36 | emergency electrical distribution repair | 238210 | Nationwide | federal, hospitals | A+ |
| 37 | substation relay testing / protection | 541380 | TX, Southeast | utilities | A |
| 38 | transformer recertification | 541380 | CA, TX | utilities | A+ |
| 39 | switchgear refurbishment | 335313 | TX, Midwest | industrial | A+ |
| 40 | oil sampling / lab analysis | 541380 | CA, TX | utilities | A |
| 41 | arc flash study / short circuit analysis | 541330 | CA, TX | commercial/industrial | A |
| 42 | electrical preventive maintenance (PM) | 238210 | FL, CA, TX | commercial | A |
| 43 | utility pole inspection / wood pole testing | 237130 | CA, TX | utilities | A- |
| 44 | cathodic protection | 238210 | Gulf Coast | utilities, pipeline | A- |
| 45 | HVAC controls / building automation | 238220 | CA, TX | commercial, schools | A- |
| 46 | fire sprinkler inspection | 561621 | CA, TX | commercial | A |
| 47 | elevator inspection / testing | 541380 | CA, NY | commercial | A- |
| 48 | environmental testing / lab | 541380 | CA, TX | industrial, water | B+ |
| 49 | AI + electrical field documentation | 541512 + 238210 | CA, TX | contractors | B |
| 50 | rental of mobile substation | 532412 | TX, Southeast | utilities emergency | A+ |

## Следующие 150 (заготовка, генерим LLM из SAM descriptions)

- Добавить: battery storage commissioning, EV charger maintenance, solar inverter service, storm response electrical, utility vegetation management, etc. — после первого SAM скана расширяем через LLM extraction из `title + description`.

---
*Создано 2026-10-28 — первые 50 из 200–500. Обновляется после каждого DAILY скана.*
