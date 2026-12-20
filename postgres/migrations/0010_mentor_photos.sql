-- Stable copies of the public mentor portraits are served by info.itatmisis.ru.
-- This removes expiring Notion URLs from the canonical CMS and lets both the
-- Telegram Mini App and the public showcase use the same photo_url.

UPDATE mentors AS mentor
SET photo_url = seed.photo_url,
    updated_at = CURRENT_TIMESTAMP
FROM (
    VALUES
        ('dariush-piskevich', 'https://info.itatmisis.ru/mentor-photos/dariush-piskevich.webp'),
        ('danila-artamonov', 'https://info.itatmisis.ru/mentor-photos/danila-artamonov.webp'),
        ('maksim-merzhanov', 'https://info.itatmisis.ru/mentor-photos/maksim-merzhanov.webp'),
        ('peter-ibragimov', 'https://info.itatmisis.ru/mentor-photos/peter-ibragimov.webp'),
        ('daniil-kuznetsov', 'https://info.itatmisis.ru/mentor-photos/daniil-kuznetsov.webp'),
        ('roman-merzlikin', 'https://info.itatmisis.ru/mentor-photos/roman-merzlikin.webp'),
        ('stanislav-kiselev', 'https://info.itatmisis.ru/mentor-photos/stanislav-kiselev.webp'),
        ('artem-luchnoy', 'https://info.itatmisis.ru/mentor-photos/artem-luchnoy.webp'),
        ('egor-tarasov', 'https://info.itatmisis.ru/mentor-photos/egor-tarasov.webp'),
        ('darya-petrova', 'https://info.itatmisis.ru/mentor-photos/darya-petrova.webp'),
        ('nikita-krylov', 'https://info.itatmisis.ru/mentor-photos/nikita-krylov.png'),
        ('gennadiy-alheev', 'https://info.itatmisis.ru/mentor-photos/gennadiy-alheev.webp'),
        ('ivan-pleshakov', 'https://info.itatmisis.ru/mentor-photos/ivan-pleshakov.webp'),
        ('daniil-volkov', 'https://info.itatmisis.ru/mentor-photos/daniil-volkov.webp'),
        ('nikolay-kalyazin', 'https://info.itatmisis.ru/mentor-photos/nikolay-kalyazin.webp'),
        ('daniil-strizhakov', 'https://info.itatmisis.ru/mentor-photos/daniil-strizhakov.webp'),
        ('maksim-afanasev', 'https://info.itatmisis.ru/mentor-photos/maksim-afanasev.webp'),
        ('arseniy-ivanov', 'https://info.itatmisis.ru/mentor-photos/arseniy-ivanov.webp'),
        ('kirill-kireev', 'https://info.itatmisis.ru/mentor-photos/kirill-kireev.webp'),
        ('timur-byazrov', 'https://info.itatmisis.ru/mentor-photos/timur-byazrov.webp'),
        ('asya-diveha', 'https://info.itatmisis.ru/mentor-photos/asya-diveha.webp'),
        ('margarita-bolgar', 'https://info.itatmisis.ru/mentor-photos/margarita-bolgar.webp'),
        ('ekaterina-hammatova', 'https://info.itatmisis.ru/mentor-photos/ekaterina-hammatova.webp'),
        ('arseniy-koveshnikov', 'https://info.itatmisis.ru/mentor-photos/arseniy-koveshnikov.webp'),
        ('aleksandr-surikov', 'https://info.itatmisis.ru/mentor-photos/aleksandr-surikov.webp'),
        ('vadim-porvatov', 'https://info.itatmisis.ru/mentor-photos/vadim-porvatov.jpg'),
        ('dmitriy-din', 'https://info.itatmisis.ru/mentor-photos/dmitriy-din.webp'),
        ('egor-konovalov', 'https://info.itatmisis.ru/mentor-photos/egor-konovalov.webp'),
        ('zahar-litvinchuk', 'https://info.itatmisis.ru/mentor-photos/zahar-litvinchuk.webp')
) AS seed(slug, photo_url)
WHERE mentor.slug = seed.slug
  AND EXISTS (
      SELECT 1
      FROM communities AS community
      WHERE community.id = mentor.community_id AND community.slug = 'itam'
  );
