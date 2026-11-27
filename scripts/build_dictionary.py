#!/usr/bin/env python3
"""Build or expand the RuSmartTranslit SQLite Russian frequency dictionary."""

from __future__ import annotations

import re
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from ru_smart_translit.core.config import DEFAULT_DB_PATH
from ru_smart_translit.core.dictionary import RussianDictionary

_CYR_WORD_RE = re.compile(r"^[а-яёА-ЯЁ-]+$")
_FREQ_URL = "https://raw.githubusercontent.com/hermitdave/FrequencyWords/master/content/2018/ru/ru_50k.txt"


def import_hunspell(dictionary: RussianDictionary) -> int:
    """Import Russian words from local hunspell dictionary if installed."""
    candidates = [
        Path("/usr/share/hunspell/ru_RU.dic"),
        Path("/usr/share/myspell/ru_RU.dic"),
    ]
    total = 0
    for path in candidates:
        if not path.exists():
            continue
        entries: list[tuple[str, int]] = []
        for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines()[1:]:
            word = raw.split("/", 1)[0].strip().lower()
            if len(word) >= 2 and _CYR_WORD_RE.match(word):
                entries.append((word, 150))
        if entries:
            total += dictionary.bulk_insert_words(entries)
            print(f"[OK] Imported {len(entries)} words from {path}")
            break
    return total


def import_frequency_words_online(dictionary: RussianDictionary) -> int:
    """Download open-source Russian 50k frequency wordlist for optimal ranking."""
    import httpx

    print(f"Downloading Russian 50k frequency list from {_FREQ_URL} ...")
    try:
        resp = httpx.get(_FREQ_URL, timeout=15.0, follow_redirects=True)
        resp.raise_for_status()
    except Exception as exc:
        print(f"[WARN] Could not download online wordlist (offline?): {exc}")
        return 0

    entries: list[tuple[str, int]] = []
    for line in resp.text.splitlines():
        parts = line.strip().split()
        if len(parts) < 2:
            continue
        word = parts[0].lower()
        if not _CYR_WORD_RE.match(word):
            continue
        try:
            freq = int(parts[1])
        except ValueError:
            continue
        # Normalize large corpus counts into a clean integer range
        scaled = max(50, min(100000, freq))
        entries.append((word, scaled))

    if entries:
        dictionary.bulk_insert_words(entries)
        print(f"[OK] Imported {len(entries)} Russian frequency words into {dictionary.db_path}")
    return len(entries)


def main() -> None:
    dictionary = RussianDictionary(db_path=DEFAULT_DB_PATH)
    before = dictionary.word_count()
    import_hunspell(dictionary)
    import_frequency_words_online(dictionary)
    after = dictionary.word_count()
    print(f"Dictionary ready at {dictionary.db_path}: {before} -> {after} Russian words.")
    dictionary.close()


if __name__ == "__main__":
    main()
