# ROUND_TEMPLATE — протокол opportunity-раунда

Команда `opportunity_radar.py new` создаёт рабочие файлы. До `freeze` заполнить
`manifest.yaml`; после просмотра наблюдений манифест не редактировать.

## Поля манифеста

```yaml
schema_version: 1
round_id: ROUND-001
title: Частные операционные триггеры
created: 2026-11-30
owner: agent:claude
timebox_hours: 16
max_cost_usd: 0
target_observations: 24
government_quota_max_share: 0.25
candidate_min_independent_sources: 2
failure_condition: >-
  Раунд не даёт кандидата ready_for_g0, если ни один кластер не имеет D2+
  из двух независимых источников и известного плательщика.
deduplication_rule: >-
  Одна строка на source_ref + source_event_id; перефраз одного события не
  считается новым наблюдением.
privacy_policy: public_or_anonymized_only
cells:
  - cell_id: CELL-01
    trigger: breakdown
    payer: recipient
    quota: 4
    source_plan: Публичные жалобы и документы о фактическом ремонте
```

Допустимые `trigger`: `breakdown`, `change`, `growth`, `transaction`,
`recurring_admin`, `obligation`.

Допустимые `payer`: `recipient`, `employer`,
`insurer_lender_landlord`, `vendor_platform_manufacturer`,
`franchisor_association`, `government`.

Сумма `quota` должна равняться `target_observations`. Нужны минимум три разных
семейства триггеров и три типа плательщика. Доля строк в клетках с плательщиком
`government` или триггером `obligation` не должна превышать заранее выбранный
`government_quota_max_share`; значение выше 25% допустимо только как явное
предупреждение, а не скрытый дефолт.

## Правила наблюдений

- Одна строка — одно наблюдаемое событие, действие или расход.
- Пустое числовое поле означает `UNKNOWN`. Ноль означает измеренный ноль.
- `source_event_id` — устойчивый ID записи источника либо точный locator
  (номер строки, объявления, документа и страницы), но не новый ID агента.
- `source_ref` — реально открытый `http(s)` URL либо существующий относительный
  путь внутри проекта. URL нельзя генерировать по памяти.
- `fact_or_inference` в таблице всегда `fact`. Интерпретация и кластеризация —
  в `candidates.yaml`.
- D0–D1 не доказывают поведение; D2 — действие; D3 — текущий расход; D4 —
  запрос; D5 — платёж; D6 — повтор.
- Повторяющиеся строки одной организации не становятся независимыми только
  из-за разных URL. Машина считает источники, но смысловую независимость обязан
  проверить исследователь.

## Выход

Кандидат в `candidates.yaml` имеет все поля ниже. Это **вывод**, поэтому каждый
`evidence_id` обязан ссылаться на факт в `observations.csv`:

```yaml
schema_version: 1
candidates:
  - candidate_id: CAN-001
    title: Пример гипотезы
    lane: white
    trigger: Смена программного обеспечения
    user_role: Оператор
    buyer_role: Руководитель операции
    payer_role: Работодатель
    job: Сверить данные после миграции
    current_workaround: Ручная сверка
    outcome: Снизить число ошибок и часы работы
    channel: Событие миграции
    edge: Узкий workflow и данные ошибок
    evidence_ids: [OBS-001, OBS-002]
    nearest_rejected_idea: IDEA-005
    archive_search_ref: 03_RESEARCH/CHATGPT_ARCHIVE/findings/stage1_ideas.md
    difference_axes: [trigger, payer, channel]
    cheapest_falsifier: Проверить пять последних миграций у владельцев процесса
    status: draft
    risk_summary: ""
    rejection_reason: ""
```

`status`: `draft`, `rejected` или `ready_for_g0`. `lane`: `white`, `gray` или
`radical`; последние две требуют `risk_summary`. Если ближайшая идея не найдена,
ставится `nearest_rejected_idea: NONE`, но `archive_search_ref` всё равно описывает,
где искали дубликат.

После правки YAML запустить `opportunity_radar.py build`; `candidates.csv` руками
не редактировать.

## Итоговый отчёт

В `RESULT.md` записать:

1. фактически просмотренный sampling frame и знаменатели;
2. сколько наблюдений найдено/не найдено по каждой клетке;
3. дубликаты и исключения;
4. противоречащие факты;
5. кандидаты `ready_for_g0`, отклонённые и причина;
6. что осталось `UNKNOWN`;
7. следующий самый дешёвый фальсификатор.

Создание `IDEA-NNN` остаётся отдельным действием через `new_idea.py`.
