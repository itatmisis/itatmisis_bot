-- Store the optional Telegram Mini App profile photo URL received in signed
-- initData. The value is private account data and is not exposed publicly.

ALTER TABLE telegram_users
    ADD COLUMN IF NOT EXISTS photo_url TEXT;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'telegram_users_photo_url_ck'
          AND conrelid = 'telegram_users'::regclass
    ) THEN
        ALTER TABLE telegram_users
            ADD CONSTRAINT telegram_users_photo_url_ck
            CHECK (
                photo_url IS NULL
                OR (
                    length(photo_url) <= 2048
                    AND left(photo_url, 8) = 'https://'
                )
            ) NOT VALID;
    END IF;
END
$$;

ALTER TABLE telegram_users
    VALIDATE CONSTRAINT telegram_users_photo_url_ck;
