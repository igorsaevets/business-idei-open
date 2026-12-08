# WBS — Work Breakdown Structure (по NASA SP-3404)

> WBS = иерархическая декомпозиция проекта на управляемые куски. Цель: планировать, контролировать, мерить cost/schedule/technical. WBS baseline фиксируется в конце Phase B и меняется только через формальный Change Request (ADR).

## WBS Level 1 (весь проект)
```
1.0 Business_Idei — Поиск бизнеса в США
├── 1.1 Project Management (00_META)
├── 1.2 Business Discovery (01_BACKLOG + 02_IDEAS)
├── 1.3 Research & Intelligence (03_RESEARCH)
├── 1.4 Operations & Legal (04_OPERATIONS)
├── 1.5 Knowledge Management (06_KNOWLEDGE)
└── 1.6 System & Tools (07_SYSTEM)
```

## WBS Level 2–3 (детализация)

### 1.1 Project Management
- 1.1.1 Roadmap & Phases (`ROADMAP.md`, фазовые гейты G0–G6)
- 1.1.2 Decision Management (`DECISIONS.md`, ADR log, immutable)
- 1.1.3 Risk Management (`RISK_REGISTER.md`, 5×5 матрица)
- 1.1.4 WBS Baseline (этот файл)

### 1.2 Business Discovery
- 1.2.1 Backlog Management
  - 1.2.1.1 Intake (`INTAKE_TEMPLATE.md`)
  - 1.2.1.2 Scoring (`SCORING_MODEL.md`, VRIN+Market+Skill)
  - 1.2.1.3 Pipeline (`PIPELINE.md` — генерируется; гейты — `00_META/GATES.yaml`)
  - 1.2.1.4 Master List (`IDEAS.csv` + журнал `GATE_LOG.csv`; `IDEAS.md` — генерируется)
- 1.2.2 Idea Lifecycle (на каждую идею `02_IDEAS/IDEA-NNN/`)
  - 1.2.2.1 Card & Gate Status (`00_CARD.md`)
  - 1.2.2.2 Hypothesis (`01_HYPOTHESIS.md`, falsifiable)
  - 1.2.2.3 Market Research (`02_MARKET_RESEARCH.md`, TAM/SAM/SOM)
  - 1.2.2.4 Customer Discovery (`03_CUSTOMER_DISCOVERY.md`, JTBD интервью)
  - 1.2.2.5 Competitors (`04_COMPETITORS.md`, 5+5 анализ)
  - 1.2.2.6 Unit Economics (`05_UNIT_ECONOMICS.md`, LTV/CAC)
  - 1.2.2.7 Experiments (`06_EXPERIMENTS/EXP-*.md`, Build-Measure-Learn)
  - 1.2.2.8 Legal Risk (`07_LEGAL_RISK.md`, белый/серый/черный)
  - 1.2.2.9 Evidence (`07_EVIDENCE/`, скрины, записи, CSV)
  - 1.2.2.10 Decision (`DECISION.md`, Go/Pivot/Kill + learnings)

### 1.3 Research & Intelligence
- 1.3.1 USA Market (`03_RESEARCH/USA_MARKET/`, Census, BLS, IBISWorld, Trends)
- 1.3.2 Methodology (`03_RESEARCH/METHODOLOGY/`, Lean, JTBD, VRIN, TAM calc)
- 1.3.3 Papers (`03_RESEARCH/PAPERS/`, Consensus/Scholar выгрузки)

### 1.4 Operations & Legal
- 1.4.1 Legal USA (entity, tax)
- 1.4.2 Finance (`04_OPERATIONS/FINANCE.md`, banking, Stripe, tax nexus)
- 1.4.3 Go-to-Market Playbooks (`04_OPERATIONS/GTM/`)

### 1.5 Knowledge Management
- 1.5.1 Insights (`06_KNOWLEDGE/INSIGHTS.md`, переживает идеи)
- 1.5.2 Anti-Patterns (`06_KNOWLEDGE/ANTI_PATTERNS.md`)
- 1.5.3 Playbooks (`06_KNOWLEDGE/PLAYBOOKS/`)

### 1.6 System & Tools
- 1.6.1 Agent System (`07_SYSTEM/prompts/`, `07_SYSTEM/memory/`)
- 1.6.2 Scripts (`07_SYSTEM/scripts/`, scoring, parsers)
- 1.6.3 Config (`.opencode/`, `AGENTS.md`, `MEMORY.md`)

## WBS Dictionary (правила)
- **Нумерация:** `IDEA-NNN` где NNN = 001, 002... Никогда не переиспользуем номер (как NASA S/N).
- **Baseline:** этот WBS фиксируется после Phase A. Изменение → ADR в `DECISIONS.md`.
- **Traceability:** каждая папка идеи трассируется к реестру (`IDEAS.csv`, журнал `GATE_LOG.csv`), каждый эксперимент — к гипотезе (`01_HYPOTHESIS.md:H-3`).
- **Control Account:** каждая идея — control account с бюджетом (время + $ на тесты) и Gate-критериями.

## NASA уроки, которые применяем
1. **Pre-Phase A убивает большинство идей** — это норма, не провал (цифра «90%» не подтверждена). Чем раньше убил, тем дешевле.
2. **WBS — не тудушка.** Это продуктовая структура, не список задач. Задачи живут в `06_EXPERIMENTS/`.
3. **Formal Gate Review** — без ревью нет перехода. Даже если "очевидно".
4. **Risk как отдельный WBS-элемент** — а не "потом подумаем".

---
*Источник: NASA WBS Handbook SP-3404, NASA NPR 7120.8 Appendix I*
