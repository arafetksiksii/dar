"""Folds the spellings of one word together, so a lexical search finds Derja however it was typed.

Derja has no standard spelling: "3andi", "andi" and "aandi" are one word, and so are "أنا" and
"انا". Embeddings miss these; this copy of the text lets full-text search catch them.
"""

import re
import unicodedata

# Arabizi uses digits for Arabic sounds Latin lacks: 3 ain, 7 haa, 9 qaf, 5 khaa, 2 hamza.
_ARABIZI = str.maketrans({"2": "a", "3": "a", "5": "kh", "7": "h", "9": "q"})
_ARABIC = str.maketrans(
    {
        "أ": "ا",
        "إ": "ا",
        "آ": "ا",
        "ٱ": "ا",
        "ى": "ي",
        "ة": "ه",
        "ـ": None,  # tatweel only stretches a word
    }
)
_WORD = re.compile(r"\w+")
_REPEATS = re.compile(r"(\D)\1+")


def _strip_marks(text: str) -> str:
    # Harakat and Latin accents are combining marks once decomposed; "café" and "cafe" meet.
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def _fold_word(word: str) -> str:
    # Digits stay digits in a number ("350000", "2"); only a word with letters is Arabizi.
    if any(c.isalpha() for c in word):
        word = word.translate(_ARABIZI)
    # Stretched and doubled letters ("barrrcha", "mriggel") carry no meaning in chat.
    return _REPEATS.sub(r"\1", word)


def normalise(text: str) -> str:
    folded = _strip_marks(text.lower()).translate(_ARABIC)
    return " ".join(_fold_word(w) for w in _WORD.findall(folded))
