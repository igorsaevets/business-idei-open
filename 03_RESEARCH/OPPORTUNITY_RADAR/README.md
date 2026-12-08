# OPPORTUNITY_RADAR — наблюдения до идеи

Этот слой находится **до G0**. Он не создаёт `IDEA-NNN`, не меняет гейты и не
считает гипотезу подтверждённым спросом. Его задача — сначала сохранить
наблюдаемые события, расходы и действия покупателей, а уже потом сформулировать
кандидатов.

Канон принят ADR-042. Методологическое обоснование —
`codex/DEMAND_DISCOVERY_AND_VALIDATION.md`.

## Один раунд

Каждый раунд живёт в `rounds/ROUND-NNN-slug/`:

| Файл | Роль |
|---|---|
| `manifest.yaml` | протокол и квоты, записанные до сбора |
| `protocol.lock.json` | SHA-256 канонического UTF-8/LF манифеста и Git-коммит, где манифест и входы были пустыми |
| `observations.csv` | канонические факты D0–D6; одна строка — одно событие |
| `candidates.yaml` | гипотезы агента со ссылками на факты |
| `candidates.csv` | генерируемый вид; руками не править |
| `RESULT.md` | знаменатели, отрицательные результаты и решение раунда |

`observations.csv` и `candidates.csv` разрешены в `.gitignore` только внутри
этого каталога. Поэтому в них нельзя помещать имена людей, e-mail, телефоны,
адреса или исходные интервью. Для непубличного источника сначала создаётся
обезличенная квитанция доказательства без PII; `source_ref` указывает на неё.

## Порядок

```powershell
# 1. Создать пустой черновик.
python 07_SYSTEM/scripts/opportunity_radar.py new `
  --slug private-operations `
  --title "Частные операционные триггеры" `
  --owner agent:claude

# 2. Заполнить manifest.yaml по ROUND_TEMPLATE.md и закоммитить черновик.
python 07_SYSTEM/scripts/opportunity_radar.py validate --round ROUND-001-private-operations
git add 03_RESEARCH/OPPORTUNITY_RADAR/rounds/ROUND-001-private-operations
git commit -m "research: precommit opportunity round 001"

# 3. Заморозить протокол. Команда откажет, если manifest.yaml не в HEAD,
#    изменён после коммита или уже содержит наблюдения/кандидатов.
python 07_SYSTEM/scripts/opportunity_radar.py freeze --round ROUND-001-private-operations
git add 03_RESEARCH/OPPORTUNITY_RADAR/rounds/ROUND-001-private-operations/protocol.lock.json
git commit -m "research: freeze opportunity round 001"

# 4. Только теперь собирать observations.csv и писать hypotheses в candidates.yaml.
python 07_SYSTEM/scripts/opportunity_radar.py build --round ROUND-001-private-operations
python 07_SYSTEM/scripts/opportunity_radar.py validate --round ROUND-001-private-operations
python 07_SYSTEM/scripts/validate.py
```

`freeze` не является заменой Git-коммита: как только появились строки данных,
общий валидатор требует, чтобы и манифест, и lock уже находились в `HEAD`.

## Что проверяет машина

- протокол существовал в Git до первой строки данных и после этого не менялся;
- квоты сходятся с `target_observations`, а раунд охватывает не менее трёх
  семейств триггеров и трёх типов плательщика;
- `observation_id` уникален, как и пара `source_ref + source_event_id`;
- даты настоящие и не из будущего, ссылки имеют происхождение;
- D3 имеет наблюдаемый расход или время, D5–D6 — сумму платежа;
- в `observations.csv` находятся только факты; выводы живут в
  `candidates.yaml`;
- каждый кандидат ссылается на существующие наблюдения;
- `ready_for_g0` опирается как минимум на D2 и на заранее заданное число
  независимых источников;
- отличие от ближайшей закрытой идеи записано минимум по трём осям;
- серый и радикальный варианты имеют краткую запись риска;
- `candidates.csv` точно совпадает с производным представлением YAML.

Машина не умеет определить истинность источника, независимость компаний,
реальную готовность платить или законность схемы. Эти пределы явно записываются
в `RESULT.md`; кандидат `ready_for_g0` означает только «можно создать карточку и
начать G0», а не Go.
