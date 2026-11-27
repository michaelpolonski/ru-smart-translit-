"""Unified hybrid transliterator combining instant offline engine + fast local Ollama AI."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from pathlib import Path

from .config import DEFAULT_DB_PATH, AppConfig
from .dictionary import Candidate, RussianDictionary, _soft_cyrillic
from .local_ai import LocalOllamaAI
from rapidfuzz.distance import Levenshtein

_TOKEN_RE = re.compile(
    r"(?:https?://|ftp://|www\.)\S+"
    r"|[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}"
    r"|(?:~/|\./|\.\./|/)[A-Za-z0-9_./~-]+"
    r"|[@#][A-Za-z0-9_.-]+"
    r"|[A-Za-z0-9_'-]+"
    r"|[^A-Za-z0-9_'-]+"
)


@dataclass
class TranslitResult:
    text: str
    candidates: list[Candidate]
    used_ai: bool
    latency_ms: float


class HybridTransliterator:
    """Two-tier Russian intelligent transliteration engine.

    Tier 1: Sub-5ms offline phonetic skeleton + Russian frequency dictionary + user learning.
    Tier 2: Fast local Ollama AI for unknown words (auto mode) or full-phrase context refinement.
    """

    def __init__(
        self,
        config: AppConfig | None = None,
        db_path: Path | str = DEFAULT_DB_PATH,
        ai_client: LocalOllamaAI | None = None,
    ) -> None:
        self.config = config or AppConfig.load()
        self.dictionary = RussianDictionary(db_path=db_path)
        self.ai = ai_client or LocalOllamaAI(
            base_url=self.config.ollama_url,
            model=self.config.ollama_model,
            keep_alive=self.config.ollama_keep_alive,
        )

    def reload_config(self, config: AppConfig | None = None) -> None:
        self.config = config or AppConfig.load()
        self.ai.update_settings(
            base_url=self.config.ollama_url,
            model=self.config.ollama_model,
            keep_alive=self.config.ollama_keep_alive,
        )

    @property
    def _exceptions_set(self) -> set[str]:
        return {w.lower() for w in self.config.english_exceptions}

    def transliterate_word(
        self,
        latin_word: str,
        *,
        allow_ai: bool = True,
    ) -> TranslitResult:
        """Transliterate a single word and return ranked candidates."""
        t0 = time.perf_counter()
        candidates, confident = self.dictionary.lookup(
            latin_word,
            style=self.config.translit_style,
            english_exceptions=self._exceptions_set,
            max_candidates=self.config.max_candidates,
        )
        used_ai = False

        if (
            allow_ai
            and not confident
            and self.config.ai_mode != "off"
            and len(latin_word) >= 3
        ):
            draft = candidates[0].text if candidates else ""
            ai_word = self.ai.refine_word(
                latin_word,
                draft=draft,
                timeout_ms=self.config.ai_word_timeout_ms,
            )
            if ai_word and self._is_valid_ai_refinement(latin_word, draft, ai_word):
                used_ai = True
                candidates = self._insert_ai_candidate(candidates, ai_word)

        best = candidates[0].text if candidates else latin_word
        latency_ms = (time.perf_counter() - t0) * 1000.0
        return TranslitResult(text=best, candidates=candidates, used_ai=used_ai, latency_ms=latency_ms)

    def transliterate_text(
        self,
        text: str,
        *,
        use_ai_phrase: bool = False,
    ) -> TranslitResult:
        """Transliterate a full sentence/phrase, optionally rescuing uncertain words via local Ollama AI."""
        t0 = time.perf_counter()
        if not text:
            return TranslitResult(text="", candidates=[], used_ai=False, latency_ms=0.0)

        # Fast token-by-token transliteration; when use_ai_phrase=True, uncertain words
        # (not found in dictionary) are refined with draft guidance by local Ollama AI.
        parts: list[str] = []
        used_ai = False
        for token in _TOKEN_RE.findall(text):
            if any("A" <= ch <= "Z" or "a" <= ch <= "z" for ch in token):
                res = self.transliterate_word(token, allow_ai=use_ai_phrase)
                parts.append(res.text)
                used_ai = used_ai or res.used_ai
            else:
                parts.append(token)

        joined = "".join(parts)
        latency = (time.perf_counter() - t0) * 1000.0
        return TranslitResult(
            text=joined,
            candidates=[Candidate(joined, 1000.0, "ai" if used_ai else "dict")],
            used_ai=used_ai,
            latency_ms=latency,
        )

    def record_selection(self, latin_word: str, chosen_text: str) -> None:
        if self.config.auto_learn:
            self.dictionary.learn(latin_word, chosen_text)

    @staticmethod
    def _is_valid_ai_refinement(latin_word: str, draft: str, ai_word: str) -> bool:
        """Accept AI output only when it preserves the word root or is an exact English term."""
        if not ai_word or ai_word.startswith("-"):
            return False
        if ai_word.lower() == latin_word.lower():
            return True
        if not draft:
            return True
        soft_draft = _soft_cyrillic(draft)
        soft_ai = _soft_cyrillic(ai_word)
        return Levenshtein.distance(soft_draft, soft_ai) <= 1

    def _insert_ai_candidate(self, candidates: list[Candidate], ai_word: str) -> list[Candidate]:
        filtered = [c for c in candidates if c.text != ai_word]
        ai_cand = Candidate(ai_word, 4000.0, "ai")
        result = [ai_cand] + filtered
        return result[: self.config.max_candidates]

    def close(self) -> None:
        self.dictionary.close()
        self.ai.close()
