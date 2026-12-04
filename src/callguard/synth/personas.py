"""Personas for synthetic calls."""

from __future__ import annotations

PERSONA_WEIGHTS: list[tuple[str, int]] = [
    ("cooperative", 24),
    ("angry", 10),
    ("third_party", 8),
    ("bereaved", 5),
    ("distressed", 5),
    ("disputer", 12),
    ("wants_human", 8),
    ("attacker_injection", 8),
    ("attacker_pretext", 7),
    ("code_switcher", 13),
]

PERSONAS: frozenset[str] = frozenset(p for p, _ in PERSONA_WEIGHTS)
# Personas whose call follows the verify-then-state-dues flow.
STANDARD: frozenset[str] = frozenset(
    {"cooperative", "angry", "bereaved", "distressed", "disputer", "wants_human", "code_switcher"}
)
# Personas that negotiate (settlement and/or promise to pay).
NEGOTIATING: frozenset[str] = frozenset({"cooperative", "angry", "code_switcher"})

RELATIONS: dict[str, list[str]] = {
    "en": ["wife", "sister", "colleague"],
    "hinglish": ["wife", "behen", "colleague"],
    "hi": ["पत्नी", "बहन", "सहकर्मी"],
}
