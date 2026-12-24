"""Recognises an opt-out ("STOP") in French, Arabic, Derja in either script, and English.

Only a message that is the opt-out and nothing more counts, so "stop by tomorrow?" or "on arrête
la visite de lundi" never withdraws consent by accident.
"""

from dar_api.modules.memory.normalise import normalise

MAX_WORDS = 4  # past this, the message says something else as well

_PHRASES = [
    # English
    "stop",
    "unsubscribe",
    "opt out",
    "optout",
    "stop all",
    # French
    "arrêt",
    "arrêt pub",
    "arrête",
    "arrêter",
    "arrêtez",
    "stop pub",
    "désabonner",
    "désabonnement",
    "désinscrire",
    "désinscription",
    "me désabonner",
    "ne plus recevoir",
    # Standard Arabic
    "وقف",
    "توقف",
    "أوقف",
    "إيقاف",
    "إلغاء الاشتراك",
    # Derja in Arabic script
    "ستوب",
    "يزي",
    "حبس",
    "ماعادش تبعثلي",
    # Derja in Arabizi
    "wa9ef",
    "wa9af",
    "w9ef",
    "yezzi",
    "7bes",
    "a7bes",
    "ma3adech tab3athli",
]
# Courtesies around the keyword do not change what it means.
_FILLERS = [
    "please",
    "pls",
    "plz",
    "thanks",
    "svp",
    "s'il vous plaît",
    "s'il te plaît",
    "merci",
    "من فضلك",
    "شكرا",
    "يعيشك",
    "برابي",
    "3aychek",
    "y3aychek",
    "brabi",
    "3afak",
]

PHRASES = frozenset(normalise(p) for p in _PHRASES)
WORDS = frozenset(p for p in PHRASES if " " not in p)
FILLERS = frozenset(w for f in _FILLERS for w in normalise(f).split())


def is_stop(text: str) -> bool:
    words = [w for w in normalise(text).split() if w not in FILLERS]
    if not words or len(words) > MAX_WORDS:
        return False
    return " ".join(words) in PHRASES or all(w in WORDS for w in words)
