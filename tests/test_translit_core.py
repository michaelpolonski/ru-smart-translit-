"""Tests for offline phonetic transliteration core, dictionary, and performance."""

from __future__ import annotations

import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from ru_smart_translit.core.config import AppConfig
from ru_smart_translit.core.hybrid_engine import HybridTransliterator


class TestTranslitCore(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "test_dict.sqlite3"
        self.cfg = AppConfig(ai_mode="off")
        self.engine = HybridTransliterator(config=self.cfg, db_path=self.db_path)

    def tearDown(self) -> None:
        self.engine.close()
        self.tmp.cleanup()

    def test_user_prompt_words(self) -> None:
        cases = {
            "Sozday": "Создай",
            "prilojenie": "приложение",
            "kotoroe": "которое",
            "vkluchaet": "включает",
            "NA": "НА",
            "RUSSKOM": "РУССКОМ",
            "YAZYKE": "ЯЗЫКЕ",
            "DLA": "ДЛЯ",
            "VSEH": "ВСЕХ",
            "PRILOJENIY": "ПРИЛОЖЕНИЙ",
            "dlya": "для",
            "semya": "семья",
            "podezd": "подъезд",
            "shchuka": "щука",
        }
        for latin, expected in cases.items():
            with self.subTest(latin=latin):
                res = self.engine.transliterate_word(latin, allow_ai=False)
                self.assertEqual(res.text, expected, f"Candidates: {res.candidates}")

    def test_exceptions_and_urls_preserved(self) -> None:
        self.assertEqual(self.engine.transliterate_word("Fedora", allow_ai=False).text, "Fedora")
        self.assertEqual(self.engine.transliterate_word("KDE", allow_ai=False).text, "KDE")
        self.assertEqual(
            self.engine.transliterate_word("https://fedoraproject.org", allow_ai=False).text,
            "https://fedoraproject.org",
        )
        self.assertEqual(
            self.engine.transliterate_word("/home/pmichael/MyAI", allow_ai=False).text,
            "/home/pmichael/MyAI",
        )

    def test_full_sentence_and_adaptive_learning(self) -> None:
        sentence = "Sozday prilojenie, kotoroe vkluchaet transliteraciyu dlya Fedora KDE 45"
        res = self.engine.transliterate_text(sentence, use_ai_phrase=False)
        self.assertEqual(
            res.text,
            "Создай приложение, которое включает транслитерацию для Fedora KDE 45",
        )

        # Punctuation attached to English exceptions and Russian words must be preserved cleanly
        punct_sentence = "Eto rabotaet v Konsole. Kupili chaj."
        res2 = self.engine.transliterate_text(punct_sentence, use_ai_phrase=False)
        self.assertEqual(res2.text, "Это работает в Konsole. Купили чай.")

        # Soft-sign heuristic on -aln- adjectives
        self.assertEqual(
            self.engine.transliterate_word("intellektualnuyu", allow_ai=False).text,
            "интеллектуальную",
        )

        # Adaptive learning: teach custom mapping
        self.engine.record_selection("privetik", "приветик")
        learned = self.engine.transliterate_word("Privetik", allow_ai=False)
        self.assertEqual(learned.text, "Приветик")
        self.assertEqual(learned.candidates[0].source, "user")

    def test_offline_latency_under_5ms(self) -> None:
        words = ["Sozday", "prilojenie", "kotoroe", "vkluchaet", "transliteraciyu", "semya", "podezd"]
        # Warm up SQLite page cache
        for w in words:
            self.engine.transliterate_word(w, allow_ai=False)

        t0 = time.perf_counter()
        iters = 20
        for _ in range(iters):
            for w in words:
                self.engine.transliterate_word(w, allow_ai=False)
        avg_ms = ((time.perf_counter() - t0) * 1000.0) / (iters * len(words))
        self.assertLess(avg_ms, 5.0, f"Offline lookup too slow: {avg_ms:.2f} ms/word")


if __name__ == "__main__":
    unittest.main()
