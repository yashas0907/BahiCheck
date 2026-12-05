"""Kannada-script -> Latin transliteration and a loose phonetic key for names.

Used only to recognise that a name heard in Kannada script (ರಮೇಶ್) and a name
saved in Latin script (Ramesh) are probably the same person. Matching across
scripts is always shown to the shopkeeper on the confirmation card; it is
never used to merge two Latin-script names that are merely similar.
"""
from __future__ import annotations

import re

_VOWELS = {
    "ಅ": "a", "ಆ": "aa", "ಇ": "i", "ಈ": "ii", "ಉ": "u", "ಊ": "uu", "ಋ": "ru",
    "ಎ": "e", "ಏ": "e", "ಐ": "ai", "ಒ": "o", "ಓ": "o", "ಔ": "au",
}
_CONSONANTS = {
    "ಕ": "k", "ಖ": "kh", "ಗ": "g", "ಘ": "gh", "ಙ": "n",
    "ಚ": "ch", "ಛ": "chh", "ಜ": "j", "ಝ": "jh", "ಞ": "n",
    "ಟ": "t", "ಠ": "th", "ಡ": "d", "ಢ": "dh", "ಣ": "n",
    "ತ": "t", "ಥ": "th", "ದ": "d", "ಧ": "dh", "ನ": "n",
    "ಪ": "p", "ಫ": "ph", "ಬ": "b", "ಭ": "bh", "ಮ": "m",
    "ಯ": "y", "ರ": "r", "ಱ": "r", "ಲ": "l", "ವ": "v",
    "ಶ": "sh", "ಷ": "sh", "ಸ": "s", "ಹ": "h", "ಳ": "l", "ೞ": "l",
}
_MATRAS = {
    "ಾ": "aa", "ಿ": "i", "ೀ": "ii", "ು": "u", "ೂ": "uu", "ೃ": "ru",
    "ೆ": "e", "ೇ": "e", "ೈ": "ai", "ೊ": "o", "ೋ": "o", "ೌ": "au",
}
_VIRAMA = "್"
_OTHER = {"ಂ": "n", "ಃ": "h"}


def has_kannada(text: str) -> bool:
    return any("ಀ" <= ch <= "೿" for ch in text)


def kannada_to_latin(text: str) -> str:
    out: list[str] = []
    inherent = False  # last output ends with a consonant's inherent "a"
    for ch in text:
        if ch in _CONSONANTS:
            out.append(_CONSONANTS[ch] + "a")
            inherent = True
            continue
        if ch in _MATRAS and inherent:
            out[-1] = out[-1][:-1] + _MATRAS[ch]
        elif ch == _VIRAMA and inherent:
            out[-1] = out[-1][:-1]
        elif ch in _VOWELS:
            out.append(_VOWELS[ch])
        elif ch in _OTHER:
            out.append(_OTHER[ch])
        elif ch not in _MATRAS and ch != _VIRAMA and ch not in "‌‍":
            out.append(ch)
        inherent = False
    return "".join(out)


def phonetic_key(name: str) -> str:
    """Spelling-insensitive key: ರಮೇಶ್, Ramesh and Ramesha all give 'rames'."""
    s = kannada_to_latin(name) if has_kannada(name) else name
    s = re.sub(r"[^a-z]", "", s.casefold())
    for a, b in (("ph", "p"), ("f", "p"), ("x", "ks"), ("z", "j"), ("q", "k"), ("w", "v")):
        s = s.replace(a, b)
    s = re.sub(r"([bcdgjklmnprstvy])h", r"\1", s)
    s = re.sub(r"m(?=[bp])", "n", s)  # ಎಂಬತ್ತು is written "enbattu" but said "embattu"; ಶಂಭು / Shambhu
    for a, b in (("aa", "a"), ("ee", "i"), ("ii", "i"), ("oo", "u"), ("uu", "u")):
        s = s.replace(a, b)
    s = re.sub(r"(.)\1+", r"\1", s)
    if len(s) > 3 and s.endswith("a"):
        s = s[:-1]
    return s


def same_script(a: str, b: str) -> bool:
    return has_kannada(a) == has_kannada(b)
