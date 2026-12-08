# DEMAND_SUPPLY_RADAR — Смена постановки задачи: ищем не отрасли, а buyer pull

> Источник: стратегия пользователя 2026-10-28 (входящий документ, 15 разделов). Сохранено дословно как канон. Дальше работаем по нему, а не по "100 прибыльных отраслей".

## Главная смена
Искать надо не **прибыльные/растущие отрасли**, а **рынки с доказуемым buyer pull**:

> покупатель уже поднял руку, у него есть конкретная проблема, деньги и срок — а рынок не может нормально закрыть потребность.

Измеряется автоматически через procurement failures.

## Сигналы (сила)

| Сигнал | Что значит | Сила |
|---|---|---|
| No bids / no responsive bids | покупатель не нашел исполнителя | ★★★★★ |
| Rebid / re-solicitation | первая закупка провалилась | ★★★★★ |
| 1–2 предложения | мало способных поставщиков | ★★★★★ |
| Emergency / urgent | ждать нельзя, боль | ★★★★★ |
| Sources Sought / RFI | покупатель ищет, кто вообще умеет | ★★★★☆ |
| Длинный lead time / backlog | мощности не хватает | ★★★★★ |
| Продление старого подрядчика (нет замены) | shortage / switching difficulty | ★★★★☆ |
| Sole source | иногда нехватка | ★★★☆☆ |
| Много вакансий на одну функцию | нет внутренней capacity | ★★★☆☆ |
| Просто много RFP | спрос есть, дефицит не доказан | ★★☆☆☆ |

Ключевые документы: FAR 10.001 (Sources Sought для market research) [Acquisition.gov], FAR 6.302-2 unusual and compelling urgency [Acquisition.gov], FPDS поле Number of Offers Received [FPDS], GSA Forecast Tool planned procurements до solicitation [GSA].

## Единица анализа
Не `Electrical contractor`, а:
- `transformer testing / oil-filled equipment inspection × Southern California × municipal utilities`
- `emergency switchgear repair × Midwest × hospitals/federal facilities`

## Формула Demand Stress Score 0–100

- 30% Buyer Pull — RFQ/RFP/ITB/Sources Sought на 100 поставщиков
- 20% Supply Friction — median offers + доля 0/1/2-offer + rebids
- 15% Urgency — emergency/urgent/short delivery/downtime
- 10% Budget certainty — бюджет/award/grant/capital plan есть
- 10% Growth — рост запросов 3/6/12 мес
- 10% Repeatability — recurring maintenance/inspection/multi-year/consumables
- 5% Price stress — рост цены, разброс bids, price > estimate
- Отдельно Entry Score: лицензия, CAPEX, страховка, работники, bonding, certification, время запуска

## Откуда брать данные (автоматизируемо)

| Источник | Что вынимаем |
|---|---|
| SAM.gov Contract Opportunities + API | RFI/Sources Sought/solicitations/sole-source/emergency (active daily, archived weekly) [GSA Open Technology] |
| FPDS / USAspending / GSA Forecast Tool / GSA Expiring Contracts | award $, incumbent, offers received, forecast до solicitation [GSA] |
| SBA SUBNet | prime ищет subcontractor |
| Cal eProcure / Texas ESBD / Texas VPTS (A–F оценки) / Virginia eVA / LA County | state/local opportunities, future procurements, vendor performance |
| PlanHub / ConstructConnect | стройка: views/downloads/bids per project (прямо мерим конкуренцию) [PlanHub] |
| MFG.com / SAP Business Network Discovery / Thomasnet | manufacturing RFQ, buying need vs qualified suppliers [MFG][SAP] |
| Census CBP / BLS JOLTS/OEWS | denominator suppliers по NAICS × география / labor shortage [Census][BLS] |

## Сильный источник — результаты тендеров (не только RFP)

Смотреть `bid tabulation / award recommendation / city council agenda / planholders list`:
- `RFP → 1 bidder → award` 
- `RFP → 0 bidders → cancelled → rebid`

### Pasadena кейс (проверено):
Water & Power: 36 vendors скачали доки → 4 подали → 0 local → цены $154k/$173k/$578k/$997k → контракт $822k/5 лет [City of Pasadena AR 1 Feb 02 26]. Алгоритм ставит наверх: 36→4, 0 local, recurring critical.

## DOE подтверждает bottleneck (26 окт 2026)

- DOE: severe supply chain bottleneck по power/distribution transformers, multi-year lead times, limited domestic refurbishment capability [energy.gov]
- Lead time distribution transformers: 3–6 мес (2019) → 12–30 мес (2023) [energy.gov]
- Текущие SAM Sources Sought: Emergency Switchgear Repairs VA (7 окт 2026), Repair Electrical Distribution System Switchgear Air Force (23 окт 2026), Transformer Testing VA, Inspect & Test Power Distribution VA [SAM.gov]

**Вывод:** кластер `repair → refurbishment → testing → inspection → field service → switchgear → transformers → substations → emergency power distribution` — A+ приоритет. Экономика часто красивее вокруг дефицита (диагностика, DGA/oil testing, field repair, recertification, rental), а не производство.

## Как измерять construction/manufacturing

- PlanHub: Electrical 400 проектов / 1900 bids vs Controls commissioning 90/70 — видно где <1 bidder на opportunity.
- MFG/SAP: мерить RFQ / qualified suppliers / responses / promised lead time.
- Texas VPTS: контракт $1.8M → заканчивается 7 мес → incumbent D → 2 bids → future procurement объявлен = `деньги есть + поставщик не устраивает + скоро замена`.

## Pipeline исследования (5 шагов)

1. Universe 200–500 нишевых scopes (не NAICS) — LLM из procurement descriptions
2. 12–24 мес buyer-intent data (SAM API, awards, GSA forecast, state, SUBNet, PlanHub/MFG)
3. Supply-friction (offers received, rebid, no-bid, sole-source, emergency, extensions, price spread, фразы "unable to obtain"/"limited sources")
4. Supply denominator (Census CBP establishments 6-digit NAICS × state/county/MSA)
5. Ручное исследование только top 20 (лицензии, CAPEX, margin, bonding, availability-test)

Mystery shopping: 30 providers × 5 штатов → response rate / quote time / earliest date / willingness — сильнее reports.

Серые/законные хаки: `site:legistar.com "one bid"` + `filetype:pdf "bid tabulation" + transformer` — читать City Council agendas.

Вакансии как сигнал: controls engineer / PLC / transformer technician months open → capability пытаются купить внутри и не могут → шанс managed service.

## AI implementation

Спрос на generic AI consulting есть (ICE, VA, DOJ, FCC/USAC RFI/RFP [SAM.gov]), но shortage не доказан. Искать `AI + дефицитная физическая/регуляторная capability` (transformer field service, inspections, water/wastewater, QC lab, electrical documentation).

## Приоритеты для первых агентов

| Приоритет | Кластер |
|---|---|
| A+ | Transformer refurbishment/repair/testing |
| A+ | Switchgear/substation/emergency electrical service |
| A | Electrical testing/inspection/commissioning |
| A | Water/wastewater specialty subcontracting |
| A- | Controls/PLC/industrial electrical |
| A- | Specialty industrial testing / QC |
| B+ | Specialty manufacturing RFQ |
| B | Generic AI implementation |

## Следующий инструмент

Агент ежедневно читает SAM, state/local portals, bid tabs, agendas, SUBNet, PlanHub, manufacturing RFQ → выдает `17 ниш, где покупатели не могут найти поставщика` → Shortage Radar / B2B Opportunity Intelligence продукт (ценнее ручного перебора 100 отраслей).

---
*Сохранено 2026-10-28 как канон. Дальше — строить Demand/Supply Radar как pipeline, а не список идей.*
