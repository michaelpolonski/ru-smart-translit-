"""Tests for fast local Ollama AI client (mocked HTTP, caching, fallback)."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock

import httpx

from ru_smart_translit.core.local_ai import LocalOllamaAI


class TestLocalOllamaAI(unittest.TestCase):
    def test_refine_word_and_cache(self) -> None:
        ai = LocalOllamaAI(base_url="http://127.0.0.1:11434", model="qwen2.5:1.5b")
        mock_resp = MagicMock()
        mock_resp.raise_for_status.return_value = None
        mock_resp.json.return_value = {"response": "«включает»\n"}
        ai._client.post = MagicMock(return_value=mock_resp)

        first = ai.refine_word("vkluchaet", draft="включает")
        second = ai.refine_word("vkluchaet", draft="включает")
        self.assertEqual(first, "включает")
        self.assertEqual(second, "включает")
        # Second call served from LRU cache without hitting Ollama again
        self.assertEqual(ai._client.post.call_count, 1)
        ai.close()

    def test_refine_phrase_strips_quotes_and_handles_timeout(self) -> None:
        ai = LocalOllamaAI(base_url="http://127.0.0.1:11434", model="qwen2.5:1.5b")
        mock_resp = MagicMock()
        mock_resp.raise_for_status.return_value = None
        mock_resp.json.return_value = {"response": '"Создай приложение для Fedora KDE 45"'}
        ai._client.post = MagicMock(return_value=mock_resp)

        out = ai.refine_phrase("Sozday prilojenie dla Fedora KDE 45")
        self.assertEqual(out, "Создай приложение для Fedora KDE 45")

        # Timeout returns None gracefully so offline engine takes over seamlessly
        ai._client.post = MagicMock(side_effect=httpx.TimeoutException("timeout"))
        self.assertIsNone(ai.refine_phrase("drugoe predlojenie"))
        ai.close()


if __name__ == "__main__":
    unittest.main()
