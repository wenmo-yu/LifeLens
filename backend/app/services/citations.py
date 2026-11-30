"""Validate model-authored Evidence references before showing them to users."""

import re

_INLINE_CITATION = re.compile(r"\[Evidence:\s*([^\]\n]+)\]")
_QUOTE = re.compile(r"「([^」\n]+)」\s*$")


def validated_citations(
    texts: list[str], requested_ids: list[str], allowed_ids: set[str]
) -> list[str]:
    """Return allowed IDs in first-seen order, rejecting fabricated inline references."""
    inline_ids = [
        match.group(1).strip() for value in texts for match in _INLINE_CITATION.finditer(value)
    ]
    if any(evidence_id not in allowed_ids for evidence_id in inline_ids):
        raise ValueError("Model answer contains an unknown Evidence citation")
    return list(
        dict.fromkeys(
            evidence_id
            for evidence_id in [*inline_ids, *requested_ids]
            if evidence_id in allowed_ids
        )
    )


def supported_references(text: str, originals: dict[str, str]) -> list[dict]:
    """Validate each referenced quotation against the current Evidence text."""
    validated_citations([text], [], set(originals))
    references = []
    for line in text.splitlines():
        for match in _INLINE_CITATION.finditer(line):
            evidence_id = match.group(1).strip()
            quote = _QUOTE.search(line[:match.start()])
            excerpt = quote.group(1) if quote else ""
            claim = " ".join(line[:match.start()].split())
            evidence = " ".join(originals[evidence_id].split())
            verified = bool(excerpt and " ".join(excerpt.split()) in evidence)
            references.append({
                "evidence_id": evidence_id,
                "claim": claim[:500],
                "quote": excerpt[:500] if verified else "",
                "support": "exact_quote" if verified else "reference_only",
            })
    return references
