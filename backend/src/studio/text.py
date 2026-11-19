"""Romanian text helpers shared by the subtitles and the markers: diacritics, punctuation, fillers."""

import re
import unicodedata
from collections.abc import Sequence

DIACRITICS = str.maketrans({"ş": "ș", "ţ": "ț", "Ş": "Ș", "Ţ": "Ț"})
# A card ends after a word that ends with one of these (closing quotes aside).
BREAK_PUNCTUATION = ".,!?;:…"
CLOSING = "\"'”“»)]"
# Stripped from both ends of a word to compare it with a filler or a glossary term.
EDGES = "\"'„”“«»()[]-–—" + BREAK_PUNCTUATION


def normalize_diacritics(text: str) -> str:
    """ş ţ with a cedilla → ș ț with a comma below, as Romanian is written."""
    return text.translate(DIACRITICS)


def ends_with_a_break(text: str) -> bool:
    """True for "bine," or "bine.”": punctuation at the end, closing quotes aside."""
    last = text.rstrip(CLOSING)[-1:]
    return bool(last) and last in BREAK_PUNCTUATION


def core(text: str) -> str:
    """The word without the punctuation and quotes around it."""
    return text.strip(EDGES)


def fold(text: str) -> str:
    """For comparing only: lowercase, no diacritics, no spaces."""
    decomposed = unicodedata.normalize("NFD", text.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch) and not ch.isspace())


def filler_pattern(filler: str) -> re.Pattern[str]:
    """Every letter may be stretched: "ăă" also catches "ăăăă"."""
    return re.compile("".join(f"{re.escape(ch)}+" for ch in normalize_diacritics(filler).lower()))


class FillerMatcher:
    """Tells whether a transcript word is one of the fillers ("ăă", "mm"...), punctuation aside."""

    def __init__(self, fillers: Sequence[str]) -> None:
        self.patterns = [filler_pattern(filler) for filler in fillers if filler.strip()]

    def __call__(self, text: str) -> bool:
        word = core(normalize_diacritics(text)).lower()
        return bool(word) and any(pattern.fullmatch(word) for pattern in self.patterns)
