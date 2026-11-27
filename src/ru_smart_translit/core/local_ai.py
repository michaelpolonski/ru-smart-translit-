"""Fast local Ollama AI client for Russian transliteration refinement."""

from __future__ import annotations

import time
from collections import OrderedDict
from dataclasses import dataclass

import httpx

_NUM_CTX = 1024

_WORD_SYSTEM_PROMPT = (
    "Исправь русскую транслитерацию одного слова. Дано: латиница и черновик кириллицей. "
    "Исправь только ошибки (ь, ъ, ё, окончания). Если это английский термин (Fedora, KDE, Git) — верни латиницей. "
    "Примеры:\n"
    "intellektualnuyu | интеллектуалную -> интеллектуальную\n"
    "podezd | подезд -> подъезд\n"
    "Konsole | Консоле -> Konsole\n"
    "Ответь ТОЛЬКО одним итоговым словом без кавычек и пояснений."
)

_PHRASE_SYSTEM_PROMPT = (
    "Исправь только орфографические ошибки (ь, ъ, ё, э/е, опечатки) в русском тексте после транслитерации. "
    "Сохраняй смысл, порядок слов, числа и английские слова (Fedora, KDE, Firefox, Konsole) без изменений. "
    "Верни ТОЛЬКО исправленный текст."
)


@dataclass
class OllamaStatus:
    available: bool
    models: list[str]
    latency_ms: float | None = None
    error: str = ""


class LocalOllamaAI:
    """Persistent keep-alive HTTP client for ultra-fast local Ollama inference."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:11434",
        model: str = "qwen2.5:1.5b",
        keep_alive: str = "30m",
        cache_size: int = 512,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.keep_alive = keep_alive
        self._cache_size = cache_size
        self._word_cache: OrderedDict[tuple[str, str, str], str] = OrderedDict()
        self._phrase_cache: OrderedDict[tuple[str, str], str] = OrderedDict()
        self._client = httpx.Client(
            base_url=self.base_url,
            limits=httpx.Limits(max_keepalive_connections=4, max_connections=8),
        )

    def update_settings(self, *, base_url: str, model: str, keep_alive: str = "30m") -> None:
        new_url = base_url.rstrip("/")
        if new_url != self.base_url:
            self.base_url = new_url
            self._client.close()
            self._client = httpx.Client(
                base_url=self.base_url,
                limits=httpx.Limits(max_keepalive_connections=4, max_connections=8),
            )
        self.model = model
        self.keep_alive = keep_alive

    def check_status(self, timeout_s: float = 1.5) -> OllamaStatus:
        """Check whether local Ollama is running and list installed models."""
        t0 = time.perf_counter()
        try:
            resp = self._client.get("/api/tags", timeout=timeout_s)
            resp.raise_for_status()
            data = resp.json()
            models = [m.get("name", "") for m in data.get("models", []) if m.get("name")]
            latency = (time.perf_counter() - t0) * 1000.0
            return OllamaStatus(available=True, models=models, latency_ms=latency)
        except Exception as exc:
            return OllamaStatus(available=False, models=[], error=str(exc))

    def warmup(self, timeout_s: float = 15.0) -> tuple[bool, float]:
        """Load model into GPU VRAM with keep_alive and consistent num_ctx."""
        t0 = time.perf_counter()
        try:
            resp = self._client.post(
                "/api/generate",
                json={
                    "model": self.model,
                    "prompt": "privet | привет ->",
                    "system": _WORD_SYSTEM_PROMPT,
                    "stream": False,
                    "keep_alive": self.keep_alive,
                    "options": {"temperature": 0.0, "num_predict": 8, "num_ctx": _NUM_CTX},
                },
                timeout=timeout_s,
            )
            resp.raise_for_status()
            return True, (time.perf_counter() - t0) * 1000.0
        except Exception:
            return False, (time.perf_counter() - t0) * 1000.0

    def refine_word(self, latin_word: str, draft: str = "", timeout_ms: int = 600) -> str | None:
        """Fast single-word AI transliteration with draft guidance, strict timeout, and LRU cache."""
        key = (self.model, latin_word, draft)
        cached = self._word_cache.get(key)
        if cached is not None:
            self._word_cache.move_to_end(key)
            return cached

        prompt = f"{latin_word} | {draft} ->" if draft else latin_word
        try:
            resp = self._client.post(
                "/api/generate",
                json={
                    "model": self.model,
                    "prompt": prompt,
                    "system": _WORD_SYSTEM_PROMPT,
                    "stream": False,
                    "keep_alive": self.keep_alive,
                    "options": {
                        "temperature": 0.0,
                        "top_p": 0.9,
                        "num_predict": 16,
                        "num_ctx": _NUM_CTX,
                    },
                },
                timeout=max(0.05, timeout_ms / 1000.0),
            )
            resp.raise_for_status()
            raw = resp.json().get("response", "").strip()
            cleaned = self._clean_single_word(raw)
            if not cleaned:
                return None
            self._put_cache(self._word_cache, key, cleaned)
            return cleaned
        except Exception:
            return None

    def refine_phrase(self, text: str, timeout_ms: int = 2500) -> str | None:
        """Context-aware phrase/sentence refinement via local Ollama."""
        stripped = text.strip()
        if not stripped:
            return stripped

        key = (self.model, stripped)
        cached = self._phrase_cache.get(key)
        if cached is not None:
            self._phrase_cache.move_to_end(key)
            return cached

        try:
            resp = self._client.post(
                "/api/generate",
                json={
                    "model": self.model,
                    "prompt": stripped,
                    "system": _PHRASE_SYSTEM_PROMPT,
                    "stream": False,
                    "keep_alive": self.keep_alive,
                    "options": {
                        "temperature": 0.0,
                        "top_p": 0.9,
                        "num_predict": max(32, len(stripped) * 2),
                        "num_ctx": _NUM_CTX,
                    },
                },
                timeout=max(0.2, timeout_ms / 1000.0),
            )
            resp.raise_for_status()
            raw = resp.json().get("response", "").strip()
            cleaned = self._clean_phrase(raw)
            if not cleaned:
                return None
            self._put_cache(self._phrase_cache, key, cleaned)
            return cleaned
        except Exception:
            return None

    def _put_cache(self, cache: OrderedDict, key: tuple, val: str) -> None:
        cache[key] = val
        cache.move_to_end(key)
        while len(cache) > self._cache_size:
            cache.popitem(last=False)

    @staticmethod
    def _clean_single_word(raw: str) -> str:
        if not raw:
            return ""
        first_line = raw.splitlines()[0].strip()
        first_token = first_line.split()[0] if first_line.split() else ""
        return first_token.strip("`\"'«».,:;!?()[]{}")

    @staticmethod
    def _clean_phrase(raw: str) -> str:
        if not raw:
            return ""
        cleaned = raw.strip()
        if len(cleaned) >= 2 and cleaned[0] in "\"'«`" and cleaned[-1] in "\"'»`":
            cleaned = cleaned[1:-1].strip()
        return cleaned

    def close(self) -> None:
        self._client.close()
