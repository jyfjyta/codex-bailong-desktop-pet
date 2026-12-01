"""Typing Companion mode for Bailong Desktop Pet (KuroCat-style chibi dragon companion)."""
from .controller import COMPANION_H, COMPANION_W, TypingCompanionController
from .skins import (
    BUILTIN_SKIN_ID,
    CLICK_EXPRESSION_CHOICES,
    DEFAULT_TRIGGER_EXPRESSIONS,
    EXPRESSION_CHOICES,
    TRIGGER_SPECS,
    ensure_skins_guide,
    import_skin,
    list_skins,
    normalize_trigger_expressions,
    resolve_skin,
)

__all__ = [
    'BUILTIN_SKIN_ID',
    'CLICK_EXPRESSION_CHOICES',
    'COMPANION_H',
    'COMPANION_W',
    'DEFAULT_TRIGGER_EXPRESSIONS',
    'EXPRESSION_CHOICES',
    'TRIGGER_SPECS',
    'TypingCompanionController',
    'ensure_skins_guide',
    'import_skin',
    'list_skins',
    'normalize_trigger_expressions',
    'resolve_skin',
]
