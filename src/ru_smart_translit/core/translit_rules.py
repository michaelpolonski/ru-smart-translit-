"""Phonetic transliteration rules, skeleton indexing, and case preservation."""

from __future__ import annotations

import re
from typing import Iterable

# Patterns that should never be transliterated
_URL_RE = re.compile(r"^(https?://|ftp://|www\.|[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,})")
_PATH_RE = re.compile(r"^(/|~/|\./|\.\./|[A-Za-z]:\\)")
_HANDLE_RE = re.compile(r"^[@#][A-Za-z0-9_.-]+$")
_HAS_LATIN_RE = re.compile(r"[A-Za-z]")

# Ordered greedy multi-character -> Cyrillic mappings for direct rule-based fallback
_DIRECT_RULES_SMART: list[tuple[str, str]] = [
    ("shch", "щ"),
    ("sch", "щ"),
    ("sht", "щ"),
    ("zh", "ж"),
    ("ch", "ч"),
    ("sh", "ш"),
    ("kh", "х"),
    ("ts", "ц"),
    ("tz", "ц"),
    ("yo", "ё"),
    ("yu", "ю"),
    ("ya", "я"),
    ("ye", "е"),
    ("yi", "й"),
    ("iy", "ий"),
    ("yj", "ый"),
    ("ij", "ий"),
    ("''", "ъ"),
    ("'", "ь"),
    ("a", "а"),
    ("b", "б"),
    ("v", "в"),
    ("w", "в"),
    ("g", "г"),
    ("d", "д"),
    ("e", "е"),
    ("z", "з"),
    ("i", "и"),
    ("j", "ж"),
    ("k", "к"),
    ("l", "л"),
    ("m", "м"),
    ("n", "н"),
    ("o", "о"),
    ("p", "п"),
    ("r", "р"),
    ("s", "с"),
    ("t", "т"),
    ("u", "у"),
    ("f", "ф"),
    ("h", "х"),
    ("x", "кс"),
    ("c", "ц"),
    ("y", "ы"),
    ("q", "к"),
]

_DIRECT_RULES_GOST: list[tuple[str, str]] = [
    ("shh", "щ"),
    ("shch", "щ"),
    ("zh", "ж"),
    ("ch", "ч"),
    ("sh", "ш"),
    ("kh", "х"),
    ("cz", "ц"),
    ("yo", "ё"),
    ("yu", "ю"),
    ("ya", "я"),
    ("ye", "е"),
    ("``", "ъ"),
    ("`", "ь"),
    ("''", "ъ"),
    ("'", "ь"),
    ("a", "а"),
    ("b", "б"),
    ("v", "в"),
    ("g", "г"),
    ("d", "д"),
    ("e", "е"),
    ("z", "з"),
    ("i", "и"),
    ("j", "й"),
    ("k", "к"),
    ("l", "л"),
    ("m", "м"),
    ("n", "н"),
    ("o", "о"),
    ("p", "п"),
    ("r", "р"),
    ("s", "с"),
    ("t", "т"),
    ("u", "у"),
    ("f", "ф"),
    ("h", "х"),
    ("c", "ц"),
    ("y", "ы"),
    ("w", "в"),
    ("x", "х"),
    ("q", "я"),
]

# Cyrillic -> canonical phonetic skeleton character
_CYR_TO_SKEL: dict[str, str] = {
    "а": "a",
    "я": "a",
    "б": "b",
    "в": "v",
    "г": "g",
    "д": "d",
    "е": "e",
    "ё": "e",
    "э": "e",
    "ж": "j",
    "з": "z",
    "и": "i",
    "ы": "i",
    "й": "i",
    "к": "k",
    "л": "l",
    "м": "m",
    "н": "n",
    "о": "o",
    "п": "p",
    "р": "r",
    "с": "s",
    "т": "t",
    "у": "u",
    "ю": "u",
    "ф": "f",
    "х": "h",
    "ц": "c",
    "ч": "c",
    "ш": "S",
    "щ": "S",
    "ъ": "",
    "ь": "",
}

# Latin digraphs/trigraphs -> canonical phonetic skeleton character
_LAT_SKEL_RULES: list[tuple[str, str]] = [
    ("shch", "S"),
    ("sch", "S"),
    ("sht", "S"),
    ("shh", "S"),
    ("zh", "j"),
    ("ch", "c"),
    ("sh", "S"),
    ("kh", "h"),
    ("ts", "c"),
    ("tz", "c"),
    ("cz", "c"),
    ("ya", "a"),
    ("yu", "u"),
    ("yo", "e"),
    ("ye", "e"),
    ("yi", "i"),
    ("''", ""),
    ("'", ""),
    ("`", ""),
    ("a", "a"),
    ("b", "b"),
    ("v", "v"),
    ("w", "v"),
    ("g", "g"),
    ("d", "d"),
    ("e", "e"),
    ("z", "z"),
    ("i", "i"),
    ("y", "i"),
    ("j", "j"),
    ("k", "k"),
    ("q", "k"),
    ("l", "l"),
    ("m", "m"),
    ("n", "n"),
    ("o", "o"),
    ("p", "p"),
    ("r", "r"),
    ("s", "s"),
    ("t", "t"),
    ("u", "u"),
    ("f", "f"),
    ("h", "h"),
    ("x", "h"),
    ("c", "c"),
]


def _collapse_doubles(text: str) -> str:
    """Collapse consecutive identical characters (e.g. 'll' -> 'l', 'ii' -> 'i')."""
    if len(text) < 2:
        return text
    out = [text[0]]
    for ch in text[1:]:
        if ch != out[-1]:
            out.append(ch)
    return "".join(out)


def cyrillic_skeleton(word: str) -> str:
    """Compute canonical phonetic skeleton for a Russian Cyrillic word."""
    low = word.lower().strip()
    mapped = "".join(_CYR_TO_SKEL.get(ch, ch) for ch in low)
    return _collapse_doubles(mapped)


def latin_skeletons(word: str) -> list[str]:
    """Compute primary (and optional alternate) phonetic skeletons for a Latin word."""
    low = word.lower().strip()
    primary = _latin_to_skel(low, j_as_i=False, w_as_sh=False, x_as_ks=False)
    results = [primary]

    # Alternate interpretations for ambiguous Latin letters (j -> й, w -> ш/щ, x -> кс)
    if "j" in low:
        alt = _latin_to_skel(low, j_as_i=True, w_as_sh=False, x_as_ks=False)
        if alt not in results:
            results.append(alt)
    if "w" in low:
        alt = _latin_to_skel(low, j_as_i=False, w_as_sh=True, x_as_ks=False)
        if alt not in results:
            results.append(alt)
    if "x" in low:
        alt = _latin_to_skel(low, j_as_i=False, w_as_sh=False, x_as_ks=True)
        if alt not in results:
            results.append(alt)
    if "c" in low and "ch" not in low:
        # Handle 'c' typed as 'к' or 'с' (e.g. 'computer', 'class')
        alt_k = primary.replace("c", "k")
        alt_s = primary.replace("c", "s")
        for alt in (alt_k, alt_s):
            if alt not in results:
                results.append(alt)

    return results


def _latin_to_skel(low: str, *, j_as_i: bool, w_as_sh: bool, x_as_ks: bool) -> str:
    out: list[str] = []
    i = 0
    n = len(low)
    while i < n:
        if j_as_i:
            # Alternate European/GOST style: ja->a, ju->u, jo/je->e, j->i
            if low.startswith("ja", i):
                out.append("a")
                i += 2
                continue
            if low.startswith("ju", i):
                out.append("u")
                i += 2
                continue
            if low.startswith("jo", i) or low.startswith("je", i):
                out.append("e")
                i += 2
                continue
        matched = False
        for src, dst in _LAT_SKEL_RULES:
            if low.startswith(src, i):
                if src == "j" and j_as_i:
                    out.append("i")
                elif src == "w" and w_as_sh:
                    out.append("S")
                elif src == "x" and x_as_ks:
                    out.append("ks")
                else:
                    out.append(dst)
                i += len(src)
                matched = True
                break
        if not matched:
            out.append(low[i])
            i += 1
    return _collapse_doubles("".join(out))


def should_skip_word(word: str, english_exceptions: Iterable[str] = ()) -> bool:
    """Return True if token should remain untouched in Latin."""
    if not word or not _HAS_LATIN_RE.search(word):
        return True
    if _URL_RE.match(word) or _PATH_RE.match(word) or _HANDLE_RE.match(word):
        return True
    if word.lower() in english_exceptions:
        return True
    return False


def apply_case(source: str, target: str) -> str:
    """Mirror capitalization pattern of source Latin word onto Russian target."""
    if not source or not target:
        return target
    letters = [ch for ch in source if ch.isalpha()]
    if not letters:
        return target
    if len(letters) > 1 and all(ch.isupper() for ch in letters):
        return target.upper()
    if letters[0].isupper():
        return target[0].upper() + target[1:]
    return target.lower()


def rule_transliterate(word: str, style: str = "smart") -> str:
    """Deterministic rule-based Latin -> Russian Cyrillic transliteration."""
    rules = _DIRECT_RULES_GOST if style == "gost" else _DIRECT_RULES_SMART
    low = word.lower()
    out: list[str] = []
    i = 0
    n = len(low)
    while i < n:
        # Handle common word-initial 'e' -> 'э' (eto, ekran, elektro, etc.)
        if i == 0 and low.startswith(("eto", "ekr", "elek", "eks", "etap", "etaj")):
            out.append("э")
            i += 1
            continue
        matched = False
        for src, dst in rules:
            if low.startswith(src, i):
                # Contextual refinement: 'y' at word end after vowel -> 'й' (e.g. sozday -> создай)
                if src == "y" and i == n - 1 and i > 0 and low[i - 1] in "aeiou":
                    out.append("й")
                elif src == "j" and i == n - 1 and i > 0 and low[i - 1] in "aeiouy":
                    out.append("й")
                else:
                    out.append(dst)
                i += len(src)
                matched = True
                break
        if not matched:
            out.append(low[i])
            i += 1
    result = "".join(out)
    # Common Russian adjective/noun suffix soft-sign heuristic (-альн-)
    if style == "smart":
        result = re.sub(r"алн(ый|ая|ое|ые|ую|ого|ому|ым|ых|ыми|о|ость|ости)$", r"альн\1", result)
    return apply_case(word, result)
