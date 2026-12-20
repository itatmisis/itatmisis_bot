# ITAM Community Platform — верификация P0 на 9 августа 2026 года

## Итог

Программная часть `AUG-001`–`AUG-010` реализована и развёрнута на текущем
сервере ITAM. Community API, бот, Mini App и `info.itatmisis.ru` работают после
миграции `0014_august_launch_foundation.sql`.

Это не означает автоматического разрешения массового фестивального запуска.
На 9 августа launch gate имеет статус **NO-GO** до завершения перечисленных ниже
организационных и инфраструктурных проверок: off-site копии, реальных iOS и
Android, очной репетиции 20–30 участников, пилота напоминаний, обучения двух
организаторов и утверждений владельца продукта/данных.

Во время разработки, тестирования и deployment:

- сообщения реальным пользователям не отправлялись;
- production broadcast и delivery job не создавались;
- статус production-коворкинга не менялся;
- удаление, отзыв или понижение существующих доступов не выполнялись.

## Статус P0

| Задача | Поставлено в коде и production | Что ещё нужно для приёмки |
|---|---|---|
| `AUG-001` | Канонические клубы/программы, партнёры, семестры, типы деятельности, `own/partner/external`, ведущий и участвующие клубы | Утвердить справочники и ответственных; завершить content backfill |
| `AUG-002` | Поля и validation в событиях, сериях и статьях; scoped access; preview, фильтры и bulk backfill | Контент-команде заполнить legacy `unknown` до launch gate |
| `AUG-003` | Единый versioned telemetry contract, `mentor_opened`, success/failure `checkin_attempted`, allowlist и regression tests | Проверить реальные Telegram WebView после появления production-like события |
| `AUG-004` | Безопасные `source/medium/campaign/content/delivery_id`, first-touch/session attribution, deep links и funnel | Провести согласованный тест каналов/QR на реальных клиентах Telegram |
| `AUG-005` | KPI dashboard, freshness, CSV, source/day/origin/type/club/partner filters, 14-day next step | Product owner утверждает targets либо период baseline; контрольная сверка на фестивальных данных |
| `AUG-006` | Remaining capacity, people/team counting, optional waitlist и транзакционные блокировки | Очная проверка конкретных форматов хакатонов |
| `AUG-007` | Preflight без jobs, test-to-self/group, повторное подтверждение, idempotency и terminal failures | Пилот на заранее утверждённой тестовой группе; массовая рассылка не тестировалась |
| `AUG-008` | Manifest/checksum backup, restore rehearsal, backup-age check, безопасные deploy/rollback скрипты, исправление stale nginx upstream | Настроить Timeweb S3/rclone и подтвердить физическую off-site копию; утвердить RPO/RTO и alert owner |
| `AUG-009` | Локальный browser E2E, 30 конкурентных repository check-in и замеры | Реальные iOS/Android, HTTP/device burst 20–30 человек, QR rehearsal, reminder pilot, обучение двух организаторов |
| `AUG-010` | Privacy notice, запросы/апелляции, dry-run retention, role review/export, reversal audit, incident runbook | Владелец данных и reviewer утверждают сроки retention и текст; назначить incident owner |

## Автоматические и браузерные проверки

- `79` unit/contract tests — passed;
- `13` PostgreSQL/Redis/web integration tests — passed;
- `mypy` — `143` source files без ошибок;
- Mini App TypeScript и production build — passed;
- info-site Next.js production build — passed;
- Compose validation и `bash -n` эксплуатационных скриптов — passed;
- production Telegram HMAC smoke — owner role и `15` user/admin API endpoint'ов;
- public smoke: Mini App, info-site, mentors, showcase API и readiness — HTTP 200;
- browser E2E в мобильном viewport `390×844`: участник и owner, события, план,
  статья и системный Back, каталог, 29 менторов с фото, менторская заявка,
  профиль, аналитика, атрибуция, роли, broadcast preflight и coworking confirm;
- обычный участник не видит «Управление»; backend authorization дополнительно
  покрыт integration tests;
- ошибок browser console после финального локального прогона нет.

Нагрузочный repository-тест выполнил self-check для 30 уникальных участников:
`p50 = 0,0427 с`, `p95 = 0,0598 с`, одна attendance и одна ledger-запись на
участника. Это подтверждает транзакционную бизнес-логику, но не заменяет HTTP и
device rehearsal из `AUG-009`.

Единственное предупреждение тестов относится к внешней связке
Starlette TestClient/httpx; оно не является ошибкой приложения.

## Дефекты, найденные сквозной проверкой

1. `/api/v1/me/activity` возвращал 500 из-за литералов `{table}` и
   `{status_filter}` в составном SQL. Композиция исправлена, добавлен
   integration regression test.
2. Первый production migration-run остановился на legacy sequence `clubs`.
   Миграция теперь синхронизирует SERIAL с максимальным существующим ID. До
   повторной попытки она была проверена на восстановленной копии production.
3. `/api/v1/admin/privacy-requests` возвращал 500 из-за зарезервированного SQL
   alias `user`. Alias заменён, добавлен тест create/list/review, production
   smoke после исправления прошёл.
4. Первичный frontend healthcheck info-site обращался к `127.0.0.1`, тогда как
   Next standalone слушал container `HOSTNAME`. Probe исправлен; rollback
   сработал, затем backend/frontend/nginx стали healthy.
5. После смены аудитории broadcast preview инвалидировался, но старый status
   оставался на экране. Теперь вместе с preview очищается и status.

## Production evidence и rollback

Состояние после deployment:

- миграция: `0014_august_launch_foundation.sql`;
- `itam-prod-bot-api-1` — healthy;
- bot — polling `@itatmisis_bot` без restart/error;
- PostgreSQL и Redis — healthy;
- `infoitatmisisru-backend-1`, `frontend-1`, `nginx-1` — healthy;
- Uptime Kuma — healthy, restart count `0`, работает с 7 августа;
- broadcasts: `0`, scheduled jobs: `0`;
- коворкинг: `close`, подписчиков: `159`.

Перед deployment создан локальный production backup:

`/var/backups/server-apps/manual-itam-august-p0-20260809T1920Z/`

Dump и manifest прошли SHA-256 verification. Restore в отдельную БД занял
`3,868 с`; совпали контрольные количества users/events/attendance/ledger,
баланс ledger, broadcasts, roles и migrations. Временная БД удалена штатным
cleanup. Отдельно сохранены архивы исходников и rollback images приложения и
info-site.

Off-site storage не настроен: backup находится вне volume БД, но на том же
production-сервере. Для выполнения `AUG-008` требуется Timeweb S3 и rclone
remote в `ITAM_OFFSITE_RCLONE_REMOTE`.

## Оставшийся launch gate

До массового запуска необходимо:

1. Выдать реквизиты Timeweb S3, выполнить и проверить off-site copy, утвердить
   предлагаемые `RPO 15 минут`, `RTO 60 минут`, alert по возрасту backup `25 ч`.
2. Утвердить типы деятельности, канонические клубы/программы, KPI targets или
   baseline period, сроки retention, data owner, incident/go-no-go owner.
3. Завершить backfill всех фестивальных объектов; у каждого должны быть
   владелец, тип и происхождение.
4. Провести iOS/Android matrix, QR/error/reversal rehearsal и HTTP burst на
   20–30 реальных участниках; подтвердить `≥98%` успешного check-in максимум со
   второй попытки и `p95 ≤ 2 с`.
5. Провести reminder/reschedule/cancel pilot только на согласованной тестовой
   группе и обучить минимум двух организаторов.
6. Зафиксировать go/no-go, feature freeze и журнал launch incidents; закрыть
   все severity-1/2 дефекты.

До выполнения этих пунктов функции доступны для подготовки контента и
ограниченного пилота, но массовый фестивальный запуск не считается принятым.
