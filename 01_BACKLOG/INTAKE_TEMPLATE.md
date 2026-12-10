# INTAKE — как завести идею за 10 минут (ADR-009)

> Отдельного бланка больше нет: карточка идеи — `02_IDEAS/_TEMPLATE/00_CARD.md`, её создаёт скрипт. Гейт, состояние и счёт живут только в `01_BACKLOG/IDEAS.csv` и `01_BACKLOG/GATE_LOG.csv`; правила — `00_META/GATES.yaml`.

1. Проверьте, что такой идеи ещё нет: поиск slug и ключевых слов в `01_BACKLOG/IDEAS.md` и `06_KNOWLEDGE/REJECTED_ATTEMPTS/`.
2. Заведите идею:
   `python 07_SYSTEM/scripts/new_idea.py --slug <kebab-case> --title "<название>" --lane B2G|B2B|B2C --source "<откуда: файл, отчёт, чат с датой>" [--type gray]`
   Появятся `02_IDEAS/IDEA-NNN-<slug>/00_CARD.md` (у серой — ещё `07_LEGAL_RISK.md`) и строка в реестре.
3. Заполните карточку: §1–§3 коротко; §4 нокауты K1–K5 (PASS / OPEN / FAIL и обоснование); §5 рубрика (0–10 или «?»; у каждого балла — обоснование с источником).
4. `python 07_SYSTEM/scripts/score.py --idea IDEA-NNN` — счёт-диапазон попадёт в реестр.
5. Решение G1 «Отбор» (решает агент):
   `python 07_SYSTEM/scripts/gate.py --idea IDEA-NNN --outcome Go --route screen --reviewer agent:<имя> --evidence 02_IDEAS/IDEA-NNN-<slug>/00_CARD.md --p-order <строго между 0 и 1>` — прогноз до исхода: вероятность события «деньги или подпись» к сроку (по умолчанию +180 дней, не дальше 730; закрытие идеи до срока считается «нет»; ADR-055, ADR-056)
   либо `--outcome Kill --note "..."` (у Kill прогноза нет: исход уже известен), либо `--outcome Hold --review-by YYYY-MM-DD --note "..." --p-order <строго между 0 и 1>`.
6. `python 07_SYSTEM/scripts/validate.py` → `VERDICT: OK`, затем коммит.

Не заполняется за 10 минут — идея сырая: упростите её или оставьте «?» и OPEN. Число без источника не пишем: нет данных — «?» (AGENTS.md §12).
