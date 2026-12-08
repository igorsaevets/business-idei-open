# HOW_TO — как добавить бизнес-идею

Процедура на 10 минут — `01_BACKLOG/INTAKE_TEMPLATE.md`. Коротко:

```powershell
python 07_SYSTEM/scripts/new_idea.py --slug mobile-car-detailing-austin --title "Мобильный детейлинг, Остин" --lane B2C --source "Semrush 2026-11-05"
python 07_SYSTEM/scripts/score.py --idea IDEA-005        # после заполнения карточки
python 07_SYSTEM/scripts/gate.py --help                  # решение по гейту
python 07_SYSTEM/scripts/validate.py                     # VERDICT: OK перед коммитом
```

Руками не правим `01_BACKLOG/IDEAS.csv`, `GATE_LOG.csv`, `IDEAS.md`, `PIPELINE.md`: их пишут скрипты, а `validate.py` ловит расхождения. Идея рождается одним файлом (`00_CARD.md`; у серой — ещё `07_LEGAL_RISK.md`), остальные файлы появляются при переходе гейтов. Правила — `00_META/GATES.yaml` (ADR-009).
