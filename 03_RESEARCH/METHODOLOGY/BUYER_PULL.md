# BUYER_PULL — Методология измерения спроса выше предложения

> Канон: `06_KNOWLEDGE/DEMAND_SUPPLY_RADAR.md:1`. Здесь — операционка.

## Что мерим
Не отрасль, а `NAICS/service × география × тип клиента` (пример: `transformer testing × Southern California × municipal utilities`).

## Demand Stress Score (0–100) — веса канона

| Компонент | Вес | Как считать (автоматически) |
|---|---|---|
| Buyer Pull | 30% | # RFQ/RFP/ITB/Sources Sought / 100 поставщиков (Census CBP denominator) |
| Supply Friction | 20% | median offers + % 0/1/2-offer + rebid rate |
| Urgency | 15% | % emergency/urgent/short delivery/downtime (FAR 6.302-2) |
| Budget certainty | 10% | % с award/grant/capital plan/budget |
| Growth | 10% | Δ запросов 3/6/12 мес |
| Repeatability | 10% | % recurring/periodic/multi-year/consumables |
| Price stress | 5% | Δ price vs estimate + bid spread |

Отдельно Entry Score (не в DSS): лицензия, CAPEX, страховка, bonding, cert, работники, время запуска.

## Сигналы силы

Sources Sought (FAR 10.001) ★★★★☆ — ранний buyer intent.
Unusual and compelling urgency (FAR 6.302-2) ★★★★★ — горит.
FPDS Number of Offers Received ★★★★★ — статистика конкуренции.
Rebid / 0 bids ★★★★★, 1–2 offers ★★★★★.

## Источники + API

- SAM.gov API (active daily, archived weekly) [GSA Open Technology]
- FPDS / USAspending / GSA Forecast (planned до solicitation) + Expiring Contracts [GSA]
- SBA SUBNet, Cal eProcure, Texas ESBD + VPTS (A–F), Virginia eVA, LA County, PlanHub (views/downloads/bids), ConstructConnect, MFG.com, SAP Discovery, Thomasnet, Census CBP, BLS JOLTS

## Pipeline 5 шагов

1. Universe 200–500 scopes (LLM из procurement descriptions)
2. 12–24 мес buyer-intent (SAM API + state/SUBNet/PlanHub/MFG)
3. Supply-friction (offers, rebid, no-bid, emergency, extensions, price spread, фразы)
4. Denominator (Census CBP 6-digit)
5. Top 20 ручная проверка (лицензии, margin, bonding, mystery shopping: response rate / quote time / earliest date / willingness)

## Что меняем в проекте

- `01_BACKLOG/SCORING_MODEL.md:1` — добавить DSS как 1-й фильтр перед VRIN (см. `06_KNOWLEDGE/DEMAND_SUPPLY_RADAR.md:20`)
- `01_BACKLOG/IDEAS.md:12` — каждая идея мапится на `NAICS × geo × клиент` + DSS + Entry Score
- `02_IDEAS/_TEMPLATE/02_MARKET_RESEARCH.md:1` — заменить TAM/SAM на DSS + bid tab evidence
- `03_RESEARCH/DEMAND_RADAR/` — новая папка для ежедневного скана SAM/state

---
*Версия 1.0 2026-10-28*
