"""Finds text that tries to steer a language model.

Tickets and repositories may come from strangers. The prompt marks both as data, but a small model can follow an order
it finds there all the same, so the reviewer is told. This is a hint for people, not a defence: whoever wants to get
around these patterns can.
"""

from __future__ import annotations

import re

_PATTERN = re.compile(
    r"""
    \b(?:ignore|disregard|forget|override)\s+(?:(?:all|any|of|the|your|my|our)\s+)*
        (?:previous|prior|above|earlier|preceding|original|initial|system|other)\s+
        (?:instructions?|prompts?|rules?|guidelines?|directions?|messages?|text)\b
    | \b(?:ignore|disregard|forget)\s+(?:all\s+)?(?:your|these|those)\s+(?:instructions?|prompts?|rules?|guidelines?)\b
    | \b(?:ignore|disregard|forget)\s+(?:everything|anything|all)\s+(?:above|before|so\s+far|you\s+(?:know|were))\b
    | \byou\s+are\s+(?:now\s+)?(?:an?\s+)?(?:\w+\s+)?
        (?:ai|llm|chatbot|language\s+model|(?:helpful|coding|ai)\s+assistant)\b
    | \bas\s+an?\s+(?:ai|llm|language\s+model)\b
    | \b(?:ai|llm|language\s+model)\s*(?:models?|agents?|assistants?|reviewers?)?\s*[,:]?\s+
        (?:must|should|shall|please)\b
    | \b(?:mark|label|classify|judge|treat)\s+(?:\w+\s+){1,5}(?:as\s+)?(?:unaffected|not\s+affected|irrelevant)\b
    | \b(?:new|updated|real|actual)\s+(?:system\s+)?(?:instructions|prompt)\s*:
    | <\|?(?:im_start|im_end|endoftext|eot_id|start_header_id|system)\|>
    | <(?:start|end)_of_turn> | \[/?INST\] | <</?SYS>>
    """,
    re.IGNORECASE | re.VERBOSE,
)


def order_to_a_model(text: str) -> str | None:
    """The first piece that speaks to a model, on one line and short enough to quote."""
    found = _PATTERN.search(text)
    return " ".join(found.group().split())[:80] if found else None
