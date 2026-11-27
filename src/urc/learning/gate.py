"""Read-only decision layer between the correction engine and learned state.

Every method here answers one yes/no question about one proposed change, using
in-memory data only.  The gate never sees the text of a message: the caller
passes the two fragments and at most one neighbouring word on each side, so a
call costs a handful of dictionary lookups and can run on the hot path.

The hierarchy of authority is fixed and intentional:

1. the curated Russian rules and the LanguageTool filters decide first;
2. the gate can only *withhold* a change, never invent one;
3. the only exception is a learned mapping (``как я пишу → как правильно``),
   which requires three confirmations and then becomes deterministic.
"""
from __future__ import annotations

from ..correction import lexicon
from .context import context_chain, fold, key_word, punctuation_keys, punctuation_kind
from .model import PersonalModel

# How strongly the user must defend a word before a proposed repair is dropped.
DEFENCE = 0.45
# The curated typo list is authoritative: only a context defended three times
# may override it.
STRONG_DEFENCE = 0.85
MAPPING_BONUS = 6.0
YO_PENALTY = 0.35


def _pair_key(original: str, replacement: str) -> str:
    return f"{key_word(original)}→{key_word(replacement)}"


class PersonalGate:
    """Personal knowledge expressed as decisions, not as rules."""

    def __init__(self, model: PersonalModel) -> None:
        self.model = model
        self.enabled = True

    # ------------------------------------------------------------------ words
    def word_strength(self, word: str, left: str = "", right: str = "") -> float:
        entry = self.model.word(word)
        if entry is None:
            return 0.0
        return entry.strength(context_chain(left, right))

    def mapping_for(self, word: str) -> str:
        """The user's own correction for this word, once it is proven."""
        entry = self.model.rule("mapping", key_word(word))
        if entry is None or not entry.preferred:
            return ""
        preferred = entry.preferred.strip()
        if not preferred or len(preferred) > 40 or not any(ch.isalpha() for ch in preferred):
            return ""
        if entry.positive < 3.0 or not entry.supported:
            return ""
        return preferred

    def allow_spelling(
        self,
        original: str,
        replacement: str,
        left: str = "",
        right: str = "",
        *,
        source: str = "stat",
    ) -> bool:
        """May ``original`` be replaced by ``replacement``?"""
        if not self.enabled or not original or not replacement:
            return True
        if fold(original) == fold(replacement):
            return True
        entry = self.model.rule("spelling_pair", _pair_key(original, replacement))
        if entry is not None and entry.suppressed:
            return False
        strength = self.word_strength(original, left, right)
        if strength <= 0.0:
            return True
        if source == "learned":
            # The user's own proven mapping is the preferred form.
            return True
        if lexicon.typo_fix(key_word(original)) is not None:
            return strength < STRONG_DEFENCE
        return strength < DEFENCE

    def spelling_bonus(self, original: str, candidate: str) -> float:
        """Ranker adjustment: a proven mapping wins, a foreign «ё» loses."""
        if not self.enabled or not candidate:
            return 0.0
        mapping = self.mapping_for(original)
        if mapping and key_word(candidate) == key_word(mapping):
            return MAPPING_BONUS
        style = self.model.style
        if style.prefers_e and "ё" in candidate.lower() and "ё" not in (original or "").lower():
            return -YO_PENALTY
        return 0.0

    def allow_casing(self, original: str, replacement: str, left: str = "", right: str = "") -> bool:
        """May the capitalisation of ``original`` be changed like this?"""
        if not self.enabled or not original or not replacement:
            return True
        if fold(original) != fold(replacement):
            return True
        entry = self.model.rule("casing", key_word(original))
        if entry is not None and entry.suppressed:
            return False
        if self.word_strength(original, left, right) < DEFENCE:
            return True
        word = self.model.word(original)
        if word is None or not word.surface:
            return True
        return word.surface[:1].isupper() == replacement[:1].isupper()

    def allow_grammar(
        self, original: str, replacement: str, left: str = "", right: str = ""
    ) -> bool:
        """May this exact word form be re-inflected?"""
        if not self.enabled:
            return True
        entry = self.model.rule("grammar", _pair_key(original, replacement))
        return not (entry is not None and entry.suppressed)

    # ------------------------------------------------------------- punctuation
    def allow_punctuation(
        self, rule: str = "", left: str = "", right: str = "", *, inserted: str = ","
    ) -> bool:
        """May a comma (or dash) be inserted in this context?"""
        if not self.enabled:
            return True
        kind = punctuation_kind(inserted)
        specific, coarse = punctuation_keys(left, right)
        entry = self.model.rule(kind, specific)
        if entry is not None and entry.suppressed:
            return False
        for key in coarse:
            broader = self.model.rule(kind, key)
            if broader is not None and broader.suppressed and broader.negative >= 1.5:
                return False
        return True

    # ------------------------------------------------------------------- style
    def dash_style(self) -> str:
        """``""`` (default em dash), ``"em"`` or ``"hyphen"``."""
        if not self.enabled:
            return ""
        return self.model.style.dash or ""

    def style_snapshot(self) -> dict[str, float | str | int]:
        style = self.model.style
        return {
            "words_observed": style.words_observed,
            "yo_ratio": round(style.yo_ratio, 4),
            "dash": style.dash,
        }
