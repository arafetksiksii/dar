"""The line that tells a customer they are writing to an AI (EU AI Act Art. 50, for diaspora leads).

It opens the agent's first message in a conversation, in the customer's language and script.
"""

from dar_api.modules.customers.models import Language, Script

FALLBACK = "fr"
DEFAULTS = {
    "fr": "Vous échangez avec l'assistant IA de {agency}.",
    "en": "You are chatting with the AI assistant of {agency}.",
    "ar": "أنت تتواصل مع مساعد الذكاء الاصطناعي لوكالة {agency}.",
    "tn_derja_arabic": "راك تحكي مع المساعد الذكي (IA) متاع {agency}.",
    "tn_derja_latin": "Rak te7ki m3a l'assistant IA mta3 {agency}.",
}
KEYS = frozenset(DEFAULTS)


def disclosure_key(language: Language | None, script: Script | None) -> str:
    if language is Language.TN_DERJA:
        return f"tn_derja_{(script or Script.LATIN).value}"
    return language.value if language else FALLBACK


def disclosure_line(
    overrides: dict[str, str],
    language: Language | None,
    script: Script | None,
    agency: str,
) -> str:
    key = disclosure_key(language, script)
    template = overrides.get(key) or DEFAULTS[key]
    # replace, not format: an agency's own text may hold braces of its own.
    return template.replace("{agency}", agency)


def disclosed(text: str, line: str) -> str:
    return f"{line}\n\n{text}"
