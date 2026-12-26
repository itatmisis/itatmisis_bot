from __future__ import annotations

import unittest

from pydantic import ValidationError

from community.collaboration import normalize_selection
from community.profiles import ProfileUpdate
from utils.profanity import contains_profanity, validate_clean_text


class ProfanityFilterTests(unittest.TestCase):
    def test_none_and_empty_inputs_are_clean(self) -> None:
        self.assertFalse(contains_profanity(None))
        self.assertFalse(contains_profanity(""))
        self.assertFalse(contains_profanity("   \t\n  "))
        self.assertIsNone(validate_clean_text(None))
        self.assertEqual(validate_clean_text(""), "")

    def test_validate_clean_text_returns_unchanged_string(self) -> None:
        original = "  Иван Петров (БИВТ-24-1)  "
        self.assertEqual(validate_clean_text(original, field_label="ФИО"), original)

    def test_validate_clean_text_raises_value_error_with_field_label(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            validate_clean_text("полный пиздец", field_label="Описание профиля")
        self.assertEqual(str(ctx.exception), "Описание профиля содержит недопустимую лексику")

    def test_validate_clean_text_default_field_label(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            validate_clean_text("fuck")
        self.assertEqual(str(ctx.exception), "Поле содержит недопустимую лексику")

    def test_russian_core_khuy_variants(self) -> None:
        for word in ("хуй", "хуя", "хуевый", "хуёвый", "хуило", "нахуй", "похуй", "охуеть", "нихуя"):
            with self.subTest(word=word):
                self.assertTrue(contains_profanity(word))

    def test_russian_core_pizd_variants(self) -> None:
        for word in ("пизда", "пиздец", "спиздить", "распиздяй", "пиздюк"):
            with self.subTest(word=word):
                self.assertTrue(contains_profanity(word))

    def test_russian_core_eb_variants(self) -> None:
        for word in (
            "ебать",
            "еблан",
            "ебучий",
            "ебнутый",
            "ёб",
            "ёбнуть",
            "ебырь",
            "ебись",
            "заебал",
            "выебон",
            "проебал",
            "долбоеб",
            "долбоёб",
            "въебал",
            "съебись",
            "отъебись",
            "подъеб",
        ):
            with self.subTest(word=word):
                self.assertTrue(contains_profanity(word))

    def test_russian_core_blya_variants(self) -> None:
        for word in ("бля", "блять", "блядь", "блядский", "блядство", "выблядок"):
            with self.subTest(word=word):
                self.assertTrue(contains_profanity(word))

    def test_russian_other_core_roots(self) -> None:
        for word in (
            "мудак",
            "мудила",
            "гандон",
            "гондон",
            "шлюха",
            "сука",
            "сучка",
            "пидор",
            "пидарас",
            "залупа",
            "дрочить",
            "подрочить",
        ):
            with self.subTest(word=word):
                self.assertTrue(contains_profanity(word))

    def test_english_core_profanity(self) -> None:
        for word in (
            "fuck",
            "fucking",
            "motherfucker",
            "shit",
            "bullshit",
            "bitch",
            "cunt",
            "asshole",
            "dickhead",
        ):
            with self.subTest(word=word):
                self.assertTrue(contains_profanity(word))

    def test_case_insensitivity_and_yo_normalization(self) -> None:
        for text in ("ХУЙ", "БлЯдЬ", "ЁБНУТЫЙ", "FuCkInG", "ПизДеЦ"):
            with self.subTest(text=text):
                self.assertTrue(contains_profanity(text))

    def test_latin_and_digit_lookalikes_in_cyrillic_tokens(self) -> None:
        for text in (
            "xуй",
            "xyй",
            "6ля",
            "6лядь",
            "пи3дец",
            "eбать",
            "cука",
            "г0ндон",
            "мудaк",
            "пидop",
        ):
            with self.subTest(text=text):
                self.assertTrue(contains_profanity(text))

    def test_english_leetspeak(self) -> None:
        for text in ("sh1t", "b1tch", "a55hole", "assh0le"):
            with self.subTest(text=text):
                self.assertTrue(contains_profanity(text))

    def test_obfuscation_separators_inside_words(self) -> None:
        for text in ("х*й", "б.л.я", "п_и_з_д", "п_и_з_д_а", "х-у-й", "f.u.c.k", "f*ck", "sh*t", "б*ять"):
            with self.subTest(text=text):
                self.assertTrue(contains_profanity(text))

    def test_repeated_letters_collapse(self) -> None:
        for text in ("бляяядь", "бляяяя", "хуууй", "пиззздец", "fuuuuck", "asssshole", "shiiiit"):
            with self.subTest(text=text):
                self.assertTrue(contains_profanity(text))

    def test_invisible_unicode_and_nfkc_obfuscation(self) -> None:
        self.assertTrue(contains_profanity("х\u200bуй"))
        self.assertTrue(contains_profanity("б\u00adлядь"))
        self.assertTrue(contains_profanity("ｆｕｃｋ"))

    def test_profanity_inside_sentences_and_punctuation(self) -> None:
        self.assertTrue(contains_profanity("Привет, ты мудак!"))
        self.assertTrue(contains_profanity("Изучаю Python, но это пиздец."))
        self.assertTrue(contains_profanity("(блядь)"))
        self.assertTrue(contains_profanity("test_бля"))

    def test_zero_false_positives_required_eb_whitelist(self) -> None:
        safe_words = (
            "ребёнок",
            "ребенок",
            "небо",
            "себе",
            "тебе",
            "мебель",
            "хлеб",
            "хлебать",
            "колебать",
            "стебель",
            "требование",
            "учебный",
            "серебро",
            "дебаг",
            "дебют",
            "вебинар",
            "веб",
            "веб-разработка",
            "веб-аналитика",
            "себастьян",
            "судебный",
            "лечебный",
            "волшебный",
        )
        for word in safe_words:
            with self.subTest(word=word):
                self.assertFalse(contains_profanity(word))

    def test_zero_false_positives_required_blya_whitelist(self) -> None:
        safe_words = (
            "употреблять",
            "оскорблять",
            "гребля",
            "сабля",
            "вобла",
            "таблица",
            "облако",
            "проблема",
            "рубли",
            "публика",
            "библиотека",
            "корабля",
            "рубля",
            "ансамбля",
        )
        for word in safe_words:
            with self.subTest(word=word):
                self.assertFalse(contains_profanity(word))

    def test_zero_false_positives_other_russian_whitelist(self) -> None:
        safe_words = (
            "страхование",
            "подстраховать",
            "страхуй",
            "застрахует",
            "психует",
            "скипидар",
            "шибать",
            "ошибаться",
            "прищепка",
            "суббота",
            "команда",
            "анализ",
            "класс",
            "ассистент",
            "компас",
            "черепаха",
            "кибербезопасность",
            "барсука",
            "бляха",
            "шлюз",
            "шлюпка",
        )
        for word in safe_words:
            with self.subTest(word=word):
                self.assertFalse(contains_profanity(word))

    def test_zero_false_positives_english_student_it_words(self) -> None:
        safe_words = (
            "class",
            "assistant",
            "compass",
            "analysis",
            "password",
            "assignment",
            "document",
            "Scunthorpe",
            "debug",
            "webinar",
            "cybersecurity",
            "library",
            "shiitake",
            "mishit",
            "profile_user",
        )
        for word in safe_words:
            with self.subTest(word=word):
                self.assertFalse(contains_profanity(word))

    def test_realistic_clean_student_profile_bio(self) -> None:
        bio = (
            "Студент БИВТ-24-1. Интересуюсь кибербезопасностью, дебагом на Python, "
            "вебинарами по ML, анализом данных и библиотеками. Люблю греблю и шахматы."
        )
        self.assertFalse(contains_profanity(bio))
        self.assertEqual(validate_clean_text(bio, field_label="О себе"), bio)

    def test_realistic_clean_educational_group_and_fio(self) -> None:
        for text in ("БИВТ-24-3", "БПМ-23-1", "Хлебников Глеб Сергеевич", "Серебров Илья"):
            with self.subTest(text=text):
                self.assertFalse(contains_profanity(text))

    def test_mixed_clean_and_profane_communication_topics(self) -> None:
        topics = ["Алгоритмы", "Кибербезопасность", "Веб-разработка"]
        for topic in topics:
            self.assertEqual(validate_clean_text(topic, field_label="Тема общения"), topic)

        with self.assertRaises(ValueError):
            validate_clean_text("Х*йня какая-то", field_label="Тема общения")

    def test_long_clean_sentence_with_all_tricky_words(self) -> None:
        sentence = (
            "Ребёнок и ребенок, употреблять, оскорблять, хлебать, колебать, страхование, "
            "подстраховать, скипидар, шибать, ошибаться, прищепка, рубли, публика, суббота, "
            "команда, анализ, класс, ассистент, компас, стебель, небо, себе, тебе, мебель, "
            "хлеб, черепаха, гребля, сабля, вобла, таблица, облако, проблема, требование, "
            "учебный, серебро, дебаг, дебют, вебинар, кибербезопасность, библиотека."
        )
        self.assertFalse(contains_profanity(sentence))

    def test_masked_word_not_triggered_by_normal_punctuation(self) -> None:
        for text in ("c++", "node.js", "v2.0", "test@misis.ru", "a*b=c", "x*y"):
            with self.subTest(text=text):
                self.assertFalse(contains_profanity(text))

    def test_profile_update_model_rejects_profanity_and_accepts_clean(self) -> None:
        clean = ProfileUpdate(
            public_name="Хлебников Глеб",
            fio="Хлебников Глеб Сергеевич",
            educational_group="БИВТ-24-1",
            bio="Люблю вебинары, дебаг и кибербезопасность",
            communication_topics=["Python", "Веб-разработка"],
        )
        self.assertEqual(clean.public_name, "Хлебников Глеб")

        for field, bad_val in (
            ("public_name", "Х*йня"),
            ("fio", "Иван Блядь"),
            ("educational_group", "ПИЗДЕЦ-24"),
            ("bio", "Полный fuck"),
            ("communication_topics", ["Алгоритмы", "Мудак"]),
        ):
            with self.subTest(field=field):
                with self.assertRaises(ValidationError):
                    ProfileUpdate(**{field: bad_val})

    def test_pr4_safe_city_ebook_and_asian_surnames_in_fio(self) -> None:
        for safe_text in ("Ебург", "ебуржский", "ebook", "Ebook reader"):
            with self.subTest(safe_text=safe_text):
                self.assertFalse(contains_profanity(safe_text))

        # Non-strict mode in FIO allows legitimate Asian surnames while keeping bio strict.
        clean_fio = ProfileUpdate(fio="Хуй Ли")
        self.assertEqual(clean_fio.fio, "Хуй Ли")
        clean_fio2 = ProfileUpdate(fio="Хуей Чжан")
        self.assertEqual(clean_fio2.fio, "Хуей Чжан")
        with self.assertRaises(ValidationError):
            ProfileUpdate(bio="Хуй Ли")

    def test_pr4_spaced_runs_prefixed_masks_and_custom_tags(self) -> None:
        for bad_text in ("х у й", "б л я д ь", "f u c k", "на*уй", "п**дец", "б**дь"):
            with self.subTest(bad_text=bad_text):
                self.assertTrue(contains_profanity(bad_text))

        clean_tags = normalize_selection(
            ["custom:Веб-дизайн", "custom:Ебург"],
            options={"designer": "Дизайнера"},
        )
        self.assertEqual(clean_tags, ["custom:Веб-дизайн", "custom:Ебург"])
        with self.assertRaises(ValueError):
            normalize_selection(
                ["custom:блядь"],
                options={"designer": "Дизайнера"},
            )


if __name__ == "__main__":
    unittest.main()
