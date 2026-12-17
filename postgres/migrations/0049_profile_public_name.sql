-- Keep the existing full name private. Never copy it into the public name.
ALTER TABLE profiles ADD COLUMN IF NOT EXISTS public_name VARCHAR(256);
