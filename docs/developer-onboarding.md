# Онбординг разработчика (`itatmisis_bot`)

Краткая инструкция: как поднять репозиторий локально за ≤15 минут, прогнать проверки и вливать изменения в `dev`.

---

## 1. Ветки и релизный цикл

- **`dev`** — основная рабочая ветка (туда сливаются фиксы и новые фичи; еженедельная выкатка `dev → master` на прод).
- **`master`** — прод-ветка, напрямую не коммитим.
- **Статус-трекер:** [GitHub Project #4](https://github.com/orgs/itatmisis/projects/4). Стартовые задачи размечены меткой `good first issue`.

---

## 2. Локальный запуск Backend (Python 3.13+)

```bash
git clone https://github.com/itatmisis/itatmisis_bot.git
cd itatmisis_bot
git checkout dev

python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# Linux / macOS:
# source .venv/bin/activate

pip install -r requirements.txt
```

### Быстрая проверка юнит-тестов (без внешних БД)
```bash
pytest tests/ -q
```

### Интеграционные тесты (с PostgreSQL и Redis)
Для запуска `integration_tests/` поднимите PostgreSQL + Redis (например, через `docker compose`) и укажите `DATABASE_URL` и `REDIS_URL` в `.env`, затем:
```bash
alembic -c postgres/alembic.ini upgrade head
pytest integration_tests/ -q
```

---

## 3. Локальный запуск Mini App (Frontend — React + TypeScript + Vite)

```bash
cd frontend
npm ci
npm run dev      # локальный dev-сервер
```

### Проверка сборки и фронтенд-тестов
```bash
node --test frontend/tests/*.test.mjs
npm run build    # tsc -b && vite build
```

---

## 4. Чек-лист перед коммитом / PR в `dev`

1. База ветки — свежий `origin/dev`.
2. Если менялся Python-код:
   - `pytest tests/ -q` — 0 падений;
   - добавлены юнит- и/или интеграционные тесты на новый кейс;
   - при изменении схемы БД добавлена миграция Alembic и проверен `tests/test_alembic_migrations.py`.
3. Если менялся `frontend/`:
   - `node --test frontend/tests/*.test.mjs` — зелёный;
   - `npm run build` (`tsc -b && vite build`) — 0 ошибок TypeScript/Vite.
4. Никаких секретов, `.env`, дампов БД или временных скриншотов в `git status`.
5. В коммите/PR указан номер задачи (например, `(#35)`).
