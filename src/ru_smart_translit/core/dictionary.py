"""SQLite-backed Russian phonetic dictionary with adaptive user learning."""

from __future__ import annotations

import math
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from rapidfuzz.distance import Levenshtein

from .builtin_vocab import get_builtin_vocab
from .config import DEFAULT_DB_PATH
from .translit_rules import (
    apply_case,
    cyrillic_skeleton,
    latin_skeletons,
    rule_transliterate,
    should_skip_word,
)

_SOFT_FOLD = str.maketrans({
    "э": "е",
    "ё": "е",
    "я": "а",
    "ю": "у",
    "ы": "и",
    "й": "и",
    "ь": "",
    "ъ": "",
})


def _soft_cyrillic(word: str) -> str:
    return word.lower().translate(_SOFT_FOLD)


@dataclass(frozen=True)
class Candidate:
    text: str
    score: float
    source: str  # "user" | "dict" | "rule" | "ai" | "raw"


class RussianDictionary:
    """Fast O(1) phonetic-skeleton SQLite dictionary with user adaptation."""

    def __init__(self, db_path: Path | str = DEFAULT_DB_PATH) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA synchronous=NORMAL;")
        self._init_schema()
        self._ensure_seeded()

    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS words (
                word TEXT PRIMARY KEY,
                skeleton TEXT NOT NULL,
                freq INTEGER NOT NULL DEFAULT 100
            );
            CREATE INDEX IF NOT EXISTS idx_words_skeleton ON words(skeleton);

            CREATE TABLE IF NOT EXISTS user_words (
                latin TEXT NOT NULL,
                target TEXT NOT NULL,
                count INTEGER NOT NULL DEFAULT 1,
                PRIMARY KEY (latin, target)
            );
            CREATE INDEX IF NOT EXISTS idx_user_latin ON user_words(latin);
            """
        )
        self._conn.commit()

    def _ensure_seeded(self) -> None:
        cur = self._conn.execute("SELECT COUNT(*) FROM words")
        count = cur.fetchone()[0]
        if count == 0:
            self.bulk_insert_words(get_builtin_vocab())

    def bulk_insert_words(self, entries: list[tuple[str, int]]) -> int:
        """Insert or update (word, freq) pairs with precomputed phonetic skeletons."""
        rows = [(w.lower(), cyrillic_skeleton(w), int(freq)) for w, freq in entries if w.strip()]
        self._conn.executemany(
            """
            INSERT INTO words(word, skeleton, freq)
            VALUES (?, ?, ?)
            ON CONFLICT(word) DO UPDATE SET freq = MAX(words.freq, excluded.freq)
            """,
            rows,
        )
        self._conn.commit()
        return len(rows)

    def word_count(self) -> int:
        return int(self._conn.execute("SELECT COUNT(*) FROM words").fetchone()[0])

    def learn(self, latin: str, chosen: str) -> None:
        """Record a user selection so future lookups prioritize it."""
        lat = latin.strip().lower()
        tgt = chosen.strip()
        if not lat or not tgt:
            return
        self._conn.execute(
            """
            INSERT INTO user_words(latin, target, count)
            VALUES (?, ?, 1)
            ON CONFLICT(latin, target) DO UPDATE SET count = user_words.count + 1
            """,
            (lat, tgt),
        )
        # Also ensure Cyrillic word is in words table if it has Cyrillic chars
        if any("\u0400" <= ch <= "\u04ff" for ch in tgt):
            low_tgt = tgt.lower()
            self._conn.execute(
                """
                INSERT INTO words(word, skeleton, freq)
                VALUES (?, ?, 500)
                ON CONFLICT(word) DO UPDATE SET freq = words.freq + 50
                """,
                (low_tgt, cyrillic_skeleton(low_tgt)),
            )
        self._conn.commit()

    def list_user_words(self, limit: int = 200) -> list[tuple[str, str, int]]:
        cur = self._conn.execute(
            "SELECT latin, target, count FROM user_words ORDER BY count DESC, latin ASC LIMIT ?",
            (limit,),
        )
        return [(r[0], r[1], int(r[2])) for r in cur.fetchall()]

    def delete_user_word(self, latin: str, target: str) -> None:
        self._conn.execute(
            "DELETE FROM user_words WHERE latin = ? AND target = ?",
            (latin.lower(), target),
        )
        self._conn.commit()

    def lookup(
        self,
        latin_word: str,
        *,
        style: str = "smart",
        english_exceptions: set[str] | None = None,
        max_candidates: int = 5,
    ) -> tuple[list[Candidate], bool]:
        """Return (ranked_candidates, is_confident_dict_hit) for a Latin token."""
        if not latin_word:
            return [], True

        exceptions = english_exceptions or set()
        if should_skip_word(latin_word, exceptions):
            return [Candidate(latin_word, 1000.0, "raw")], True

        low = latin_word.lower()
        rule_guess = rule_transliterate(latin_word, style=style)
        rule_low = rule_guess.lower()

        scored: dict[str, Candidate] = {}

        # 1. Exact user-learned mappings (highest priority)
        cur = self._conn.execute(
            "SELECT target, count FROM user_words WHERE latin = ? ORDER BY count DESC LIMIT 5",
            (low,),
        )
        user_hit = False
        for target, cnt in cur.fetchall():
            user_hit = True
            cased = apply_case(latin_word, target) if target.islower() else target
            score = 5000.0 + min(cnt * 200.0, 2000.0)
            scored[cased] = Candidate(cased, score, "user")

        # 2. Phonetic skeleton lookup in Russian frequency dictionary
        skeletons = latin_skeletons(low)
        placeholders = ",".join("?" for _ in skeletons)
        cur = self._conn.execute(
            f"SELECT word, freq FROM words WHERE skeleton IN ({placeholders}) ORDER BY freq DESC LIMIT 40",
            skeletons,
        )
        dict_rows = cur.fetchall()
        dict_hit = len(dict_rows) > 0

        for word, freq in dict_rows:
            # Rank using phonetic-softened similarity + exact similarity + log frequency
            soft_word = _soft_cyrillic(word)
            soft_rule = _soft_cyrillic(rule_low)
            soft_dist = Levenshtein.distance(soft_rule, soft_word)
            soft_sim = 1.0 - (soft_dist / max(len(soft_rule), len(soft_word), 1))

            exact_dist = Levenshtein.distance(rule_low, word)
            exact_sim = 1.0 - (exact_dist / max(len(rule_low), len(word), 1))

            sim = soft_sim * 0.75 + exact_sim * 0.25
            freq_bonus = math.log10(max(freq, 1) + 1) * 180.0
            score = sim * 1000.0 + freq_bonus
            if abs(len(word) - len(rule_low)) <= 1:
                score += 60.0
            cased = apply_case(latin_word, word)
            prev = scored.get(cased)
            if prev is None or score > prev.score:
                scored[cased] = Candidate(cased, score, "dict")

        # 3. Rule-based fallback candidate
        if rule_guess not in scored:
            scored[rule_guess] = Candidate(rule_guess, 250.0, "rule")

        # Sort candidates descending by score
        ranked = sorted(scored.values(), key=lambda c: c.score, reverse=True)

        # Trim to max_candidates - 1 and append raw Latin as final escape hatch
        top = ranked[: max(1, max_candidates - 1)]
        if all(c.text != latin_word for c in top):
            top.append(Candidate(latin_word, 10.0, "raw"))

        is_confident = user_hit or dict_hit
        return top[:max_candidates], is_confident

    def close(self) -> None:
        self._conn.close()
