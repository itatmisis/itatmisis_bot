# ITAM Community Platform — operations и запуск

## Локальный запуск

```bash
cp .env.template .env
make dev-db
make migrate
make dev-build
```

Для демонстрационных данных (только не production):

```bash
make seed-demo
```

Frontend: `http://localhost:5173/app/`, API docs: `http://localhost:8000/api/docs`.
Для авторизации вне Telegram задайте `VITE_DEV_INIT_DATA` только локально;
значение нельзя коммитить или печатать в CI.

На существующем сервере продукт публикуется под уже защищённым TLS-префиксом:
`https://itatmisis.ru/community/app/`. Nginx снимает `/community` перед
передачей в API; production image собирает frontend с
`VITE_BASE_PATH=/community/app/` и `VITE_API_BASE_URL=/community`.

## Production checklist

1. Создать backup PostgreSQL и проверить его чтение.
2. Заполнить HTTPS `MINI_APP_URL`, точный `CORS_ALLOWED_ORIGINS`,
   `COMMUNITY_OWNER_IDS` и случайный `SECRET`.
3. Оставить `MINI_APP_ENABLED=false` на первом deploy.
4. Слить недостающие несекретные настройки через
   `scripts/merge_env_defaults.py`, не перезаписывая существующий `.env`.
5. Выполнить `docker compose ... run --rm migrate`.
6. Поднять API и проверить `/health/live`, `/health/ready` и Mini App вручную.
7. Выдать тестовому организатору event-scoped роль, провести тестовый QR-чекин,
   ручной чекин, reversal и напоминание.
8. Включить `MINI_APP_ENABLED=true`, перезапустить bot и проверить menu button.

Production compose не публикует API наружу: `127.0.0.1:8008` должен быть
доступен только Nginx. Пример конфигурации —
`docker/nginx-community.conf.example`.

## Backup и restore

Для production используется `deploy/backup-community.sh`: он создаёт dump,
manifest контрольных количеств и checksum, затем проверяет все три файла в
off-site remote. Локальная копия без настроенного off-site завершается кодом 2
и не считается успешным backup.

Backup до миграции (низкоуровневый fallback):

```bash
docker compose -f docker/docker-compose-prod.yaml exec -T postgres \
  pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc > itam-before-community.dump
```

Restore репетируется в отдельную базу, а не поверх production:

```bash
createdb itam_restore_test
pg_restore --clean --if-exists --no-owner -d itam_restore_test \
  itam-before-community.dump
```

Штатная репетиция выполняется `deploy/restore-community-rehearsal.sh` и сама
сверяет users, events, attendance, строки и баланс ledger, broadcasts, roles и
migrations с manifest. Несовпадение завершает процедуру ошибкой. После этого
применить миграции к тестовой базе и запустить integration tests.

## Мониторинг

- внешний HTTPS `GET /community/health/live` — доступность Nginx/API;
- внутренний `GET http://127.0.0.1:8008/health/ready` — PostgreSQL + Redis;
- alerts: 5xx rate, failed `scheduled_jobs`, `completed_with_errors` broadcasts,
  размер очереди, свободное место диска, возраст последнего backup;
- не логировать Authorization, bot token, initData или QR token.

## Rollback

Миграции `0005–0008` additive и старый bot продолжает работать. При проблеме
выключить `MINI_APP_ENABLED`, оставить новые таблицы, откатить только image/API.
Не выполнять `DROP TABLE` и не восстанавливать старый dump поверх новых
attendance без отдельного решения владельца данных.
