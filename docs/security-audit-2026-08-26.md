# Полный аудит безопасности ITAM Community Platform

**Дата проверки:** 26 августа 2026 года  
**Среда:** production и локальная рабочая копия  
**Режим:** первоначальный read-only аудит; затем отдельно согласованное усиление  
**Классификация:** внутренний документ

## 0. Выполненное усиление от 26 августа 2026 года

По отдельному решению владельца после read-only аудита выполнены следующие
изменения:

| Находка | Результат |
|---|---|
| SEC-02 | Zabbix Agent обновлён с 5.0.3rc1 до официального Zabbix Agent 7.0.30 LTS; allowlist серверов Timeweb сохранён |
| SEC-03 | каталоги локальных backup переведены в `700`, полные дампы — в `600`; backup-скрипт теперь создаёт новые файлы с `umask 077` |
| SEC-04 | создана отдельная роль `itam_runtime` без superuser, createdb, createrole, replication и bypassrls; bot/API фактически подключаются этой ролью, а миграции используют отдельную admin-role |
| SEC-05 | preview, count, enqueue, start, claim и legacy-рассылки фильтруют получателей по непросроченному согласию текущей версии; отозванные до отправки доставки получают статус `skipped` |
| SEC-06 | опубликована неизменяемая редакция `2026-08-26-v2`; БД сохраняет version, canonical URL, timestamp, source, update ID и SHA-256 документа |
| SEC-07 | общий пароль CMS удалён; вход подтверждается персональным Telegram-пользователем, роль и permission перепроверяются основным API на каждом CMS-запросе, audit получает реальный actor ID |
| SEC-08 | внешний nginx перезаписывает XFF значением `$remote_addr`; identity разбирает цепочку справа налево, ключи нормализованы по route bucket, при сбое Redis используется bounded local limiter |
| SEC-10 | production собран из Git-коммитов `9e06904` и `d499b94`; на сервере сохранены release archives, SHA-256, `DEPLOYED_RELEASE`, исходный state до переключения и rollback images |

Проверки после deployment: 155 unit tests, mypy для 164 Python-модулей,
production-сборки трёх веб-компонентов, backend CMS tests, `pip-audit`, три
`npm audit --omit=dev`, миграция и readiness/smoke HTTPS. Известных уязвимостей
в production dependency sets по этим проверкам не осталось.

Не менялись по прямому указанию владельца: MFA CMS и шифрование внешних копий.
Также не менялись SSH/IAM-доступы и роли Даниила Ефимова. Текст согласия требует
финальной проверки профильным юристом или ответственным за персональные данные.

## 1. Резюме

В ходе проверки не обнаружено подтверждённого активного взлома или готового
анонимного пути к удалённому выполнению кода в основном приложении. При этом
обнаружено несколько независимых проблем высокой серьёзности. Их сочетание
существенно увеличивает последствия компрометации одной учётной записи,
контейнера или секрета.

Самые срочные риски:

1. SSH доступен из интернета, разрешены парольный вход и вход `root`; у `root`
   установлен рабочий пароль.
2. Устаревший Zabbix Agent 5.0.3rc1 доступен на публичном TCP-порту 10050 и
   относится к диапазону версий, затронутых CVE-2023-32726.
3. Семь полных дампов PostgreSQL в `/home/onixx/backups` доступны на чтение
   любому локальному пользователю сервера.
4. Runtime-пользователь PostgreSQL, которым пользуется приложение, является
   суперпользователем кластера с правами создания ролей/БД, репликации и обхода
   RLS.
5. Массовые и адресные рассылки выбирают получателей без проверки актуального
   согласия на обработку персональных данных. На момент проверки актуальное
   согласие записано только у 4 из 2 484 Telegram-пользователей.
6. Страница согласия по указанной короткой ссылке ведёт на общий раздел
   документов НИТУ МИСИС, а не на неизменяемую конкретную редакцию согласия;
   в БД не сохраняется снимок или хеш документа.
7. CMS-админка защищена одним общим паролем без персональной идентичности и MFA.
   Доступ через CMS-token не проверяет текущую роль зафиксированного актёра.
8. Rate limit основного API обходится подменой первого значения
   `X-Forwarded-For`; limiter также работает fail-open при сбое Redis.
9. Резервные копии отправляются в Yandex Object Storage без настроенного
   шифрования бакета KMS и без клиентского шифрования. Это также расходится с
   ранее заданным архитектурным ограничением не использовать Yandex Cloud.
10. Текущее production-состояние почти полностью не воспроизводится из Git:
    десятки изменённых и неотслеживаемых файлов развёрнуты напрямую, а для
    `info-site` нет полноценного CI.

Итоговая оценка: **релиз функционально защищён лучше типичного MVP, но до
приемлемого production-уровня необходимо закрыть P0/P1 ниже**. Особенно важно
не рассматривать сильную Telegram-аутентификацию как компенсацию слабой
защиты сервера, CMS и базы данных.

## 2. Область аудита

Проверены:

- Telegram-бот, Mini App, FastAPI API и фоновые задачи;
- `info.itatmisis.ru`, публичная витрина и CMS-админка;
- Telegram `initData`, web sessions, роли и разрешения;
- регистрация, чекин, динамический QR, баллы и рассылки;
- профили, поиск пользователей, менторские заявки и групповые уведомления;
- согласия, публичность профилей, privacy requests и retention;
- PostgreSQL, Redis, Docker, nginx и systemd;
- открытые сетевые порты, SSH и Zabbix Agent;
- резервное копирование и выгрузка в Object Storage;
- зависимости Python/npm, тесты, CI/CD, секреты и Git-происхождение сборки;
- публичные HTTP-ответы, TLS, CORS, заголовки, OpenAPI и обработка путей.

Не проводились:

- destructive-тесты, подбор паролей, нагрузочная атака и эксплуатация CVE;
- сканирование или изменение сторонних приложений на общем сервере;
- удаление, отзыв или понижение чьих-либо IAM-ролей;
- восстановление production-БД поверх работающего сервиса;
- юридическое заключение. Правовые пункты ниже — техническая оценка
  доказуемости согласия и privacy-by-design; финальное решение должен проверить
  профильный юрист/ответственный за персональные данные.

## 3. Шкала

| Уровень | Значение |
|---|---|
| P0 / High | Реальная утечка, обход защиты или чрезмерный blast radius; исправить немедленно либо в течение 24 часов |
| P1 / Medium | Существенное ослабление защиты или эксплуатации; исправить в течение 7 дней |
| P2 / Low | Укрепление конфигурации, снижение раскрытия и операционного риска; исправить планово |

## 4. Реестр находок

| ID | Приоритет | Находка | Статус |
|---|---:|---|---|
| SEC-01 | P0 | Парольный SSH и вход `root` разрешены на публичном порту | Подтверждено |
| SEC-02 | P0 | Публичный устаревший Zabbix Agent в уязвимом диапазоне версий | Подтверждено |
| SEC-03 | P0 | Полные дампы БД читаются всеми локальными пользователями | Подтверждено |
| SEC-04 | P0 | Runtime-пользователь БД — PostgreSQL superuser | Подтверждено |
| SEC-05 | P0 | Рассылки не учитывают актуальное согласие | Подтверждено кодом и БД |
| SEC-06 | P0 | Невоспроизводимое доказательство согласия | Подтверждено |
| SEC-07 | P0 | Общий пароль CMS и фиксированный actor вместо персонального RBAC | Подтверждено |
| SEC-08 | P0 | Rate limit обходится через `X-Forwarded-For` и fail-open Redis | Подтверждено кодом/топологией |
| SEC-09 | P0 | Offsite-бэкапы без KMS/client-side encryption и вне принятой архитектуры | Подтверждено |
| SEC-10 | P0 | Production нельзя воспроизвести из проверенного Git-релиза | Подтверждено |
| SEC-11 | P1 | Накоплены обновления ОС, требуется перезагрузка | Подтверждено |
| SEC-12 | P1 | Один сервер и общий хост создают SPOF и широкий blast radius | Подтверждено |
| SEC-13 | P1 | Retention не утверждён и не исполняется | Подтверждено |
| SEC-14 | P1 | Privacy requests остаются в статусе `submitted` | Подтверждено |
| SEC-15 | P1 | Согласие на публичный профиль недостаточно детализировано | Подтверждено архитектурой |
| SEC-16 | P1 | Нет отдельного сценария отзыва согласия | Подтверждено кодом |
| SEC-17 | P1 | CMS login limiter создаёт общий удалённый lockout | Подтверждено топологией |
| SEC-18 | P1 | Нет регулярной ревизии ролей; сохраняются legacy-права | Подтверждено БД |
| SEC-19 | P1 | Redis без аутентификации, `protected-mode=no` | Подтверждено |
| SEC-20 | P1 | Контейнеры запускаются root без hardening | Подтверждено |
| SEC-21 | P1 | Невоспроизводимые зависимости и неприкреплённые image/action tags | Подтверждено |
| SEC-22 | P1 | Известные CVE в build/dev-зависимостях | Подтверждено аудитами |
| SEC-23 | P1 | Неполный набор HTTP security headers | Подтверждено production HTTP |
| SEC-24 | P1 | Чрезмерные лимиты HTTP-body создают DoS-риск до валидации | Подтверждено конфигурацией |
| SEC-25 | P1 | Непоследовательная проверка внешних URL | Подтверждено кодом |
| SEC-26 | P1 | Недостаточное тестирование CMS и нет CI для `info-site` | Подтверждено |
| SEC-27 | P2 | Production OpenAPI schema публична | Подтверждено |
| SEC-28 | P2 | Encoded traversal возвращает HTML shell с 200 вместо 4xx | Подтверждено; чтения файла нет |
| SEC-29 | P2 | `/admin` допускает годовой shared-cache shell | Подтверждено заголовками |

## 5. Подробные находки P0

### SEC-01. Публичный SSH допускает пароль и вход root

Эффективная конфигурация `sshd`:

```text
permitrootlogin yes
passwordauthentication yes
pubkeyauthentication yes
maxauthtries 6
x11forwarding yes
```

TCP/22 доступен извне. У `root` установлен действующий password hash; ещё две
пользовательские учётные записи допускают парольную аутентификацию. Fail2ban
зарегистрировал 48 180 неудачных попыток и 7 003 бана за время работы, то есть
сервис постоянно атакуется. UFW не активен, базовая nftables policy — accept.

**Риск:** подбор или reuse пароля сразу даёт интерактивный доступ, а в случае
`root` — полный контроль без дополнительного privilege escalation.

**Исправление:** проверить отдельной активной сессией рабочий key-based доступ и
путь восстановления, затем отключить `PasswordAuthentication`, установить
`PermitRootLogin no`, отключить X11 forwarding, ограничить SSH firewall-правилом
по административным IP/VPN. Ни один текущий доступ Даниила нельзя отзывать или
понижать без отдельного подтверждения непосредственно перед операцией.

### SEC-02. Публичный устаревший Zabbix Agent

`zabbix_agentd` слушает `0.0.0.0:10050`, порт подтверждён как доступный извне.
Версия — 5.0.3rc1, сборка 2020 года. Конфигурация ограничивает разрешённые
server IP адресами Timeweb, но TLS не настроен. Версия попадает в диапазон
Zabbix Agent 5.0.0–5.0.39, затронутый
[CVE-2023-32726](https://nvd.nist.gov/vuln/detail/CVE-2023-32726).

**Риск:** уязвимый сетевой демон находится на интернет-периметре; allowlist
снижает вероятность прямой эксплуатации, но не заменяет обновление и firewall.

**Исправление:** обновить на поддерживаемую исправленную ветку, закрыть TCP/10050
для всего интернета и разрешить только точные адреса monitoring server;
настроить TLS PSK/certificates либо перейти на активные проверки.

### SEC-03. Дампы PostgreSQL доступны всем локальным пользователям

Каталоги `/home/onixx/backups` и `/home/onixx/backups/itam-community` имеют mode
`755`, семь `.dump` — `644 root:root`. Любой локальный пользователь может
скопировать полную БД сообщества. Более новая система `/var/backups/server-apps`
использует корректные `700/600`.

**Риск:** утечка персональных данных, Telegram-идентификаторов, профилей,
посещаемости, заявок и коммуникационных данных при компрометации любой локальной
учётной записи. Риск усиливается включённым password SSH.

**Исправление:** после фиксации необходимой копии и владельца установить `700`
на каталоги и `600` на файлы, проверить группы/ACL, определить происхождение и
необходимость старых дампов, документировать удаление по retention. Оценить,
могли ли локальные пользователи уже получить копии.

### SEC-04. Приложение работает суперпользователем PostgreSQL

Для активного runtime-пользователя подтверждены `rolsuper`, `rolcreaterole`,
`rolcreatedb`, `rolreplication` и `rolbypassrls`.

**Риск:** SQL injection, компрометация контейнера API/бота или утечка DB URL
превращаются в полный захват PostgreSQL-кластера и обход любых row-level
ограничений.

**Исправление:** завести отдельную migration/admin role и отдельную runtime role.
Runtime должен иметь только `CONNECT`, `USAGE` schema, необходимый CRUD и доступ
к sequences для схемы приложения. После проверки нового подключения удалить
из runtime superuser/createdb/createrole/replication/bypassrls. Это изменение
нужно проводить отдельно с rollback-планом и не затрагивать персональные IAM
доступы владельца.

### SEC-05. Outbound-коммуникации обходят согласие

На момент проверки:

- Telegram users: 2 484;
- доступных для broadcast subscriptions: 2 484;
- активных согласий текущей версии: 4;
- заполненных community profiles: 486.

`get_broadcast_users`, preview/count и явные выборки event/series recipients не
соединяются с `personal_data_consents`. Middleware корректно останавливает
несогласованного пользователя в private-чате, но исходящие рассылки и
напоминания этим барьером не защищены.

Дополнительно consent gate действует только в private chat, а `UserMiddleware`
записывает `event_from_user` до handler/filter. Команда настройки mentorship
thread в группе может сохранить identity отправителя без согласия. Менторский
worker способен отправить имя, Telegram-контакт и свободный текст заявки
ментору, менеджеру и в групповой topic. Один ошибочно настроенный topic может
стать постоянным каналом утечки заявок.

**Исправление:** сделать проверку current consent/legal basis частью каждого
recipient query, а не только UI/middleware. До исправления приостановить
необязательные рассылки legacy-аудитории без доказанного согласия. Не сохранять
неавторизованных group senders до проверки; для групповых уведомлений применять
минимизацию, allowlist chat/topic, подтверждение назначения и тестовое сообщение
без персональных данных.

### SEC-06. Нельзя надёжно доказать содержание согласия

Позитивно: чекбокс не выбран по умолчанию; БД хранит дату, версию, источник,
текст и URL. Но `https://l.itatmisis.ru/consent-personal-data` перенаправляет на
общий раздел документов НИТУ МИСИС, где опубликовано несколько разных форм.
Текущая запись содержит короткую фразу и изменяемый URL, но не точный документ,
его snapshot или cryptographic hash.

**Риск:** невозможно доказать, какие цели, состав данных, действия, сроки,
получателей и порядок отзыва видел пользователь в момент акцепта.

**Исправление:** опубликовать отдельный неизменяемый документ по versioned URL,
зафиксировать оператора, цели, категории данных/субъектов, действия, сроки,
получателей/обработчиков и отзыв. Хранить `document_version`, canonical URL,
SHA-256 и желательно полный immutable snapshot. При изменении условий получать
новое согласие. Требования к конкретному, информированному и однозначному
согласию следует сверить с действующей редакцией
[152-ФЗ](https://ips.pravo.gov.ru/api/ips/legislation/document?baseid=None&hash=98490812b3409e2a8d78a11ca9010f434ea3d9250a11dbbdb78690cd5551bdd6).

### SEC-07. CMS использует общий пароль и фиксированного actor

`info-site` принимает один пароль без username и MFA. После входа выдаётся
12-часовой stateless signed cookie. Cookie имеет `HttpOnly`, `Secure` и
`SameSite=Strict`, что хорошо, но logout очищает только локальный cookie, а
украденная сессия остаётся валидной до TTL. Смена password hash сама по себе её
не отзывает.

Backend CMS обращается к API с общим `X-ITAM-CMS-Token`.
`get_cms_actor_id` проверяет токен и существование фиксированного actor, но не его
актуальную роль/permission. Все действия разных администраторов выглядят в audit
как действия одного человека. Отзыв роли пользователя в платформе не отзывает
знание общего пароля.

**Риск:** отсутствие персональной отчётности, простого отзыва одного
администратора и второго фактора; утечка одного общего секрета открывает весь CMS
и персональные данные.

**Исправление:** персональная Telegram/SSO-аутентификация с серверной проверкой
RBAC и MFA для чувствительных действий; revocable server-side sessions; в audit
писать реальный actor. Service token оставить только machine-to-machine,
передавая подписанную identity/scope и перепроверяя permission в основном API.
В качестве временной меры — сократить TTL, дать админке отдельный сетевой
allowlist/VPN и ротировать secrets после перехода.

### SEC-08. Rate limiting обходится и может работать fail-open

Публичный nginx дополняет пользовательский `X-Forwarded-For`, а
`request_identity()` доверяет первому элементу цепочки. Клиент может прислать
собственное первое значение и менять его на каждом запросе. Так обходятся
per-IP лимиты `/auth/telegram`, check-in и других API. При исключении Redis
limiter пишет ошибку в лог и пропускает запрос. Key включает raw path, поэтому
разные IDs/slugs дробят счётчик.

**Риск:** brute force/DoS и неконтролируемая нагрузка на наиболее дорогие и
чувствительные операции.

**Исправление:** на внешнем edge полностью перезаписывать XFF реальным
`$remote_addr`; доверять только точному reverse proxy, а не всей сети
`172.16.0.0/12`; использовать нормализованный route template; для auth/admin/
check-in применять bounded local fallback или fail-closed policy при сбое Redis.
Добавить тесты spoofed XFF и multi-proxy topology.

### SEC-09. Offsite-бэкапы не имеют подтверждённого шифрования

Hourly uploader отправляет DB/Redis/SQLite archive в Yandex Object Storage по
HTTPS. Versioning и lifecycle на 90 дней включены; публичных ACL grants нет.
Однако bucket encryption не настроено, а архив не шифруется на клиенте. Проверка
bucket policy/object lock недоступна текущей проверочной роли. Restore drill не
зафиксирован. Использование Yandex Object Storage противоречит ранее заданному
ограничению проекта работать без Yandex Cloud.

**Риск:** резервная копия содержит наиболее чувствительный концентрированный
набор данных; компрометация storage credentials/bucket policy даёт читаемый
архив. Наличие backup не доказывает возможность восстановления.

**Исправление:** согласовать целевой Timeweb S3 или явно пересмотреть
архитектурное решение; включить KMS server-side encryption или client-side
envelope encryption до upload; ограничить service account одним bucket/prefix,
проверить policy/public access/object lock; проводить и протоколировать
периодический restore drill. Официальная документация также рекомендует
[шифровать критичные данные](https://yandex.cloud/ru/docs/storage/concepts/encryption)
и описывает
[KMS encryption для бакета](https://yandex.cloud/ru/docs/storage/operations/buckets/encrypt).

### SEC-10. Production не воспроизводится из Git-релиза

В основном репозитории последний commit датирован 7 августа, при этом найдено
55 изменённых/отслеживаемых и 80 неотслеживаемых файлов, включая текущий код и
миграции. В production-копии бота нет `.git`. В `info-site` десятки изменённых,
удалённых и неотслеживаемых файлов; origin указывает прямо на директорию live
сервера. Текущие CI-проверки не доказывают качество реально развёрнутого кода.

**Риск:** нельзя достоверно установить, кто и когда внёс изменение, повторить
сборку, выполнить безопасный rollback или сопоставить incident с релизом.

**Исправление:** сначала сделать защищённый snapshot точного production state,
исключив secrets; затем собрать reviewed commits, migration history и release
tag. Деплоить immutable images по digest через CI/CD, хранить deployment manifest
и SBOM, запретить ручное редактирование live-кода.

## 6. Подробные находки P1

### SEC-11. ОС ожидает обновления и перезагрузки

Найдено 21 доступное обновление, включая Docker/containerd и системные
библиотеки. Установлены более новые ядра, но работает `6.8.0-136-generic`; файл
`/var/run/reboot-required` существует.

**Исправление:** maintenance window, проверенный backup/restore, обновление,
перезагрузка и smoke-test всех сервисов. Ввести ежемесячный patch SLA и отдельный
аварийный SLA для критических CVE.

### SEC-12. Single point of failure и общий blast radius

Бот, API, CMS, PostgreSQL, Redis, nginx и другие независимые сайты работают на
одном сервере. Ошибка хоста, диска, Docker или общего nginx одновременно
останавливает коммуникации, чекин, админку и данные.

**Исправление:** минимум — изолированные сети/пользователи/лимиты и внешнее
наблюдение. Затем отделить stateful DB/backups и публичные приложения, определить
RPO/RTO и задокументировать disaster recovery.

### SEC-13. Retention policy не действует

В БД есть шесть классов retention, но у всех `retention_days=NULL` и
`approved=false`; `retention_runs` пуст, timer/job не найден. 45 истёкших web
sessions не удалены/не отозваны. Политики не покрывают профили, свободный текст
менторских заявок, broadcasts/deliveries, uploads/photos, consent evidence и
attribution.

**Исправление:** утвердить сроки по каждому классу, добавить dry-run report,
потом scheduled deletion/anonymization с audit и alerting; синхронизировать
сроки live data и backups.

### SEC-14. Privacy requests не обработаны

На момент проверки в БД четыре заявки со статусом `submitted`, самая старая —
13 августа. Среди них могут быть тестовые записи, поэтому это не объявляется
нарушением, но требует triage.

**Исправление:** добавить owner, SLA, статусы `in_progress/completed/rejected`,
уведомления о просрочке, export/delete workflow и журнал доказательств исполнения.

### SEC-15. Публичность профиля требует отдельного consent design

Публичный каталог корректно фильтрует `public_profile=TRUE` и наличие времени
решения; БД по умолчанию приватна. Однако initial UI начинает с `true`, основной
CTA принимает публичность, а отказ визуально вторичен. Сохраняются только
boolean/date/source — без версии текста и выбора категорий публикуемых данных.

**Риск:** публичное распространение имени, клуба, курса, интересов и достижений
нуждается в отдельно доказуемом основании. Статья 10.1 152-ФЗ предусматривает
отдельное согласие и возможность определять категории/ограничения.

**Исправление:** отдельный versioned consent на распространение; явный перечень
полей и аудитории, preview публичного профиля, независимые controls по категориям,
равноценные CTA согласия/отказа и простой отзыв. Финальный текст согласовать с
юристом.

### SEC-16. Нет прямого отзыва согласия

Schema содержит `revoked_at`, repository умеет проверять/принимать согласие, но
отдельного API/UI действия отзыва нет. Privacy deletion request — другой
процесс и не заменяет отзыв.

**Исправление:** добавить подтверждённый withdrawal flow, немедленно ставить
`revoked_at`, прекращать необязательные outbound operations, объяснять последствия
и сохранять минимальное доказательство отзыва.

### SEC-17. CMS login rate limiter позволяет общий lockout

Express настроен `trust proxy = 1`, но запрос проходит через два nginx. В итоге
`req.ip` может стать общим адресом внутреннего proxy. In-memory limiter блокирует
после 10 ошибок на 15 минут; удалённый клиент с корректным Origin может заблокировать
вход всем администраторам. Состояние теряется при рестарте.

**Исправление:** настроить доверенные proxy по точной топологии согласно
[Express proxy guidance](https://expressjs.com/en/guide/behind-proxies.html),
использовать надёжный client IP и Redis-backed limiter; лимитировать по паре
account/IP, добавить CAPTCHA/step-up без создания глобального lockout.

### SEC-18. Роли не проходят периодическую ревизию

`role_access_reviews` пуст. В системе есть owner, platform admins и mentorship
manager, но также 38 legacy `is_admin` и десятки старых granular rights. Основная
авторизация scope-aware и содержит защиту последнего owner — это сильная сторона,
однако роли не имеют срока действия и формального подтверждения.

**Исправление:** немедленная ручная инвентаризация, затем ежеквартальная
аттестация, owner для каждой роли, reason/ticket, expiration для временных прав и
автоматическое напоминание. Не отзывать доступ Даниила без отдельного точного
подтверждения операции.

### SEC-19. Redis без аутентификации

Redis отвечает без пароля, default ACL user активен, `protected-mode=no`.
Порт на host привязан к loopback, поэтому прямого публичного доступа не найдено.
Но bot/API и Uptime Kuma используют host network: компрометация соседнего процесса
даёт возможность менять FSM, rate limits и transient state.

**Исправление:** ACL с отдельными пользователями/паролями, protected mode,
изолированная Docker network, запрет host networking, минимальные команды и
проверка persistence/backup requirements.

### SEC-20. Контейнеры работают root без hardening

Bot, API, Postgres, Redis, CMS frontend/backend/nginx используют root по
умолчанию, writable root filesystem, без `cap_drop`, `no-new-privileges`, PID и
явных memory limits. Привилегированных контейнеров не найдено.

**Исправление:** non-root UID/GID, read-only filesystem, tmpfs для временных
путей, `cap_drop: ALL` с точечным возвратом, `no-new-privileges`, healthchecks,
PID/memory/CPU limits и отдельные internal networks.

### SEC-21. Сборки не закреплены

Python requirements используют совместимые диапазоны без hash-lock; Docker
images заданы mutable tags (`node:22-alpine`, `python:3.12.3-alpine`,
`redis:7-alpine`, `postgres:15`, nginx), GitHub Actions — major tags. Нет
Dependabot/Renovate, CodeQL/SAST и SBOM pipeline.

**Исправление:** lockfiles/hashes, image digests, Actions по commit SHA,
dependency update bot, secret/SAST/container scan, SBOM и release attestations.

### SEC-22. Известные уязвимости build/dev tooling

В deployed Python image:

- `setuptools 70.0.0`: PYSEC-2025-49 и PYSEC-2026-3447;
- `wheel 0.43.0`: GHSA-8rrh-rw8j-w5fx.

Это инструменты сборки и не подтверждённые request-time пути, но их не следует
оставлять в runtime image. См.
[setuptools advisory](https://github.com/advisories/GHSA-5rjg-fvgr-3xxf) и
[wheel advisory](https://github.com/advisories/GHSA-8rrh-rw8j-w5fx).

Dev audit дополнительно нашёл уязвимые `pytest 8.3.5`, `black 23.12.1` и 12
уязвимостей dev-зависимостей `info-site/frontend` (включая high). Production npm
dependencies всех трёх приложений показали 0 известных уязвимостей.

**Исправление:** multi-stage build без setuptools/wheel в runtime, обновление
dev tools и автоматический audit в CI для всех workspace, включая `info-site`.

### SEC-23. Неполные HTTP security headers

Основной Mini App имеет CSP, `nosniff`, referrer и permissions policy, но не
отдаёт HSTS. `info.itatmisis.ru/admin` не отдаёт HSTS, CSP, `nosniff`, referrer
и permissions policy; nginx version раскрывается. CSP основного приложения можно
усилить `object-src 'none'`, `base-uri 'none'`, `form-action 'self'`.

**Исправление:** единый edge header baseline, HSTS после проверки всех
subdomains, CSP с `frame-ancestors`, `nosniff`, strict referrer/permissions
policy, скрыть version banner. См.
[OWASP HTTP Headers](https://cheatsheetseries.owasp.org/cheatsheets/HTTP_Headers_Cheat_Sheet.html)
и [OWASP CSP](https://cheatsheetseries.owasp.org/cheatsheets/Content_Security_Policy_Cheat_Sheet.html).

### SEC-24. Слишком большие HTTP request limits

Внешний nginx во многих locations разрешает до 100 MB, внутренний info nginx —
16 MB, app upload — 8 MB. Большинство JSON DTO намного меньше, но body
буферизуется до Pydantic/Express-валидации.

**Исправление:** per-location limit около 1 MB для JSON, 9 MB для media;
ограничить timeouts/connections, включить rate limiting до body processing и
проверить streaming/temp-file behaviour.

### SEC-25. Внешние URL валидируются непоследовательно

Knowledge/event cover URLs проверяют допустимые схемы, но mentor `photo_url` и
`source_url`, series `chat_url`, изображения достижений не везде используют ту
же строгую проверку схемы и отсутствия credentials. React escaping и
`react-markdown skipHtml` защищают от прямого HTML XSS, но stored URL остаются
риском опасной навигации и tracking.

**Исправление:** единый URL type/validator: только `https` и явно разрешённые
Telegram/internal deeplinks, запрет userinfo, localhost/private IP и опасных
redirects; CSP allowlist для изображений.

### SEC-26. CMS недостаточно тестируется

У `info-site/backend` найдены только два теста auth service; нет route,
CSRF/origin, login-limiter, CMS proxy и permission tests. У frontend тестов нет,
отдельного CI нет. Основной проект имеет 152 passed / 15 skipped и существенно
лучшее покрытие.

**Исправление:** integration tests для login/logout/session revocation,
Origin/CSRF, RBAC, XFF topology, uploads, mentorship PII и CMS CRUD; e2e smoke в
production-like compose; обязательный CI до deployment.

## 7. Находки P2

### SEC-27. Публичный OpenAPI

Swagger UI выключен, но `/community/openapi.json` отвечает 200 и перечисляет
118 paths. Это не уязвимость само по себе, но облегчает разведку приватного API.

**Исправление:** либо осознанно публиковать только public schema, либо закрыть
production schema административной аутентификацией/удалить.

### SEC-28. Неверный ответ на encoded traversal

Запрос с encoded `../` не прочитал `/etc/passwd`: сервер вернул landing HTML.
Однако status 200 вместо 400/404 затрудняет наблюдение, может засорять cache и
скрывать scanner signals.

**Исправление:** отклонять encoded slash/backslash и traversal patterns на edge,
возвращать 400/404, логировать security event без чувствительных данных.

### SEC-29. Долгий shared-cache для admin shell

`/admin` возвращает `s-maxage=31536000`. Authenticated API имеет `no-store`, но
годовое кэширование shell может оставить устаревший JS после security release.

**Исправление:** HTML shell — `no-cache`/короткий TTL с revalidation; hashed
immutable assets — годовой cache.

## 8. Подтверждённые сильные стороны

- Telegram `initData` проверяется по HMAC-SHA256 `WebAppData`, с constant-time
  comparison, жёстким parsing, запретом дублей и TTL 600 секунд — в соответствии
  с [Telegram Mini Apps validation](https://core.telegram.org/bots/webapps).
- Web-session token генерируется из 32 random bytes, в БД хранится SHA-256, TTL —
  1 час, есть server-side revoke и максимум пять активных сессий на пользователя.
- Чекбокс персонального согласия исходно выключен; сама consent interaction не
  отправляется в продуктовую аналитику.
- Публичный каталог показывает только профили с явным решением и
  `public_profile=TRUE`.
- SQL строится на asyncpg parameters; динамический audience column выбирается из
  закрытого allowlist. `eval`, runtime subprocess и `dangerouslySetInnerHTML` в
  активном коде не найдены.
- QR подписан HMAC, имеет TTL 15 секунд, nonce/version/open-session checks,
  транзакционный чекин и idempotent ledger.
- Upload ограничен 8 MB, проверяет magic bytes, не принимает SVG, сохраняет
  content-addressed SHA-256 filename и отдаётся с `nosniff`.
- Markdown использует `skipHtml`; внешние ссылки открываются с
  `noopener noreferrer`.
- Рассылки имеют preview/hash/idempotency/test-group/durable outbox и audit.
- RBAC поддерживает platform/community/campaign/series/event/club scopes,
  защищает последнего owner и аудитирует grants/revokes.
- CSV formula injection нейтрализуется префиксом перед опасными значениями.
- CORS использует точный allowlist: посторонний Origin отклоняется; TRACE не
  поддерживается.
- `.env` игнорируется Git и имеет mode 600; приватные ключи в текущей истории не
  обнаружены.
- Docker logs ротируются (`50m × 3`). Новая система local backup использует
  mode 700/600, checksums и SQLite integrity check.
- Основные тесты: 152 passed, 15 skipped. Typecheck и production build основного
  Mini App, info frontend и info backend проходят.
- Production npm audits для трёх приложений и актуальное разрешение Python
  application requirements не нашли известных runtime-уязвимостей.

## 9. План исправлений

### Первые 24 часа

1. Подготовить и проверить key-only emergency access; затем закрыть password/root
   SSH и ввести firewall allowlist.
2. Закрыть публичный 10050, обновить Zabbix Agent.
3. Ограничить permissions старого backup-каталога; провести exposure review.
4. Остановить необязательные рассылки пользователям без current consent;
   выпустить immutable consent document.
5. Исправить XFF chain и fail-open rate limiter; добавить regression tests.
6. Временно ограничить CMS по сети, сократить session TTL, начать переход на
   персональный RBAC/MFA.
7. Создать least-privileged DB runtime role и мигрировать приложение после
   отдельной проверки.
8. Включить backup encryption и согласовать перенос с Yandex Object Storage в
   разрешённое хранилище.
9. Зафиксировать точное production state как защищённый release snapshot.

### В течение 7 дней

1. Обновить ОС/Docker и перезагрузить сервер в maintenance window.
2. Добавить HSTS/CSP/header baseline и уменьшить body limits.
3. Включить Redis ACL и контейнерный hardening.
4. Утвердить retention, privacy request SLA и consent withdrawal flow.
5. Провести полную access review, не меняя доступ владельца без отдельного
   подтверждения.
6. Добавить CI/e2e CMS, dependency/SAST/container scans и lock/digest pinning.
7. Провести restore drill в изолированной среде и зафиксировать RPO/RTO.

### В течение 30 дней

1. Разнести публичные приложения и stateful data по независимым trust zones.
2. Перейти на immutable CI/CD release process с SBOM/attestation.
3. Внедрить отдельное granular consent на публичное распространение профиля.
4. Настроить мониторинг аномалий auth, role changes, exports, broadcasts,
   mentorship delivery и backup restore.
5. Провести повторный аудит и безопасный authenticated DAST после закрытия P0.

## 10. Критерии приёмки повторного аудита

- публично доступны только 80/443 и явно разрешённый admin access;
- SSH password/root login выключены, recovery подтверждён;
- Zabbix обновлён и недоступен для произвольного интернета;
- все backups mode 600/700, offsite encrypted, restore drill успешен;
- runtime DB role не имеет superuser/role/db/replication/bypassrls;
- ни один outbound recipient query не возвращает пользователя без допустимого
  consent/legal basis;
- consent record воспроизводит точный неизменяемый документ;
- у каждого CMS action есть реальный actor, permission и revocable session;
- spoofed XFF не меняет client identity, отказ Redis не открывает sensitive limits;
- все deployed artifacts связаны с reviewed commit и immutable digest;
- production dependencies не имеют известных High/Critical CVE;
- retention job и privacy request SLA проверяются тестами/мониторингом;
- все P0 regression tests входят в обязательный CI.

## 11. Выполненная верификация

- статический поиск auth, consent, RBAC, URL, SQL, upload и subprocess sinks;
- анализ OpenAPI security declarations: 118 paths, admin methods без bearer
  security не обнаружены; CMS methods без token header не обнаружены;
- production HTTP/TLS/CORS/header checks без destructive payloads;
- read-only inspection SSH, listeners, firewall, packages, Docker, systemd,
  Postgres roles, Redis ACL и backup metadata;
- npm production/full audit и Python vulnerability audit;
- typecheck/build и существующие test suites;
- проверка Git status/history и соответствия deployed workspace репозиториям.

Все выводы отражают состояние на момент проверки 26 августа 2026 года. В ходе
аудита production-конфигурация, данные пользователей, роли и IAM-доступы не
изменялись.
