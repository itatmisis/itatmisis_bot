ALTER TABLE events
    ADD COLUMN IF NOT EXISTS registration_open BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN IF NOT EXISTS rejection_message TEXT NOT NULL DEFAULT '';

ALTER TABLE event_applications
    ADD COLUMN IF NOT EXISTS review_message TEXT NOT NULL DEFAULT '';

UPDATE events
SET rejection_message = 'Привет! К сожалению, твоя заявка на Шортхак отклонена. Но в этом семестре мы проведём ещё один хакатон, так что у тебя ещё будет шанс поучаствовать на площадке Университета МИСИС.\n\nАнонсы других хакатонов можно найти в Telegram-канале Хакатон-клуба и в боте TeamFinder:\n\nХакатон-клуб: https://t.me/hack_misis\nTeamFinder: https://t.me/teamfinder_hack_bot',
    updated_at = CURRENT_TIMESTAMP
WHERE lower(title) = 'шортхак'
   OR slug IN ('short-hack', 'short-hack-2026', 'shorthack');
