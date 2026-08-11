# ──────────────────────────────────────────────────────────────
#  Pixcellify — Zone Name Matcher
# ──────────────────────────────────────────────────────────────
"""
Fuzzy-matching of Tesseract OCR output to canonical zone names
using Levenshtein distance with adaptive thresholds.

The matcher accepts an optional ``zones`` argument so different
report templates can supply their own vocabulary. When omitted,
the SALES :data:`KNOWN_ZONES` list is used — preserving the
exact behaviour of the original API.

An optional ``aliases`` map handles known OCR-truncations such
as ``"Pickling T..." → "Pickling Total"`` that fuzzy distance
alone would miss because the source cell text is truncated.
"""

from __future__ import annotations

import re
from typing import Iterable, Mapping, Optional

from pixcellify.config import KNOWN_ZONES
from pixcellify.utils.image_processing import levenshtein_distance


def match_zone_name(
    ocr_text: str,
    zones: Optional[Iterable[str]] = None,
    aliases: Optional[Mapping[str, str]] = None,
) -> str:
    """Match raw OCR text to the closest known zone name.

    Parameters
    ----------
    ocr_text : str
        Raw Tesseract output for the zone cell.
    zones : iterable[str], optional
        Vocabulary of canonical zone names. Defaults to the SALES
        :data:`KNOWN_ZONES` list (backward compatible).
    aliases : mapping[str, str], optional
        Map of *known truncated forms* (case-insensitive lookup) to
        their canonical names. Checked BEFORE fuzzy matching.

    Returns
    -------
    str
        The canonical zone name, or the cleaned input if no
        match is within the edit-distance threshold.
    """
    if not ocr_text or not ocr_text.strip():
        return ""

    zones_seq = list(zones) if zones is not None else list(KNOWN_ZONES)
    if not zones_seq:
        return ocr_text.strip()

    text = ocr_text.upper().strip()
    text = re.sub(r"\s+", " ", text)
    text = text.replace("\n", " ").replace("\r", "")

    # 0. Alias match (case-insensitive) — used for OCR truncations
    if aliases:
        # exact alias hit (raw)
        for raw, canonical in aliases.items():
            if text == raw.upper():
                return canonical
        # contains-alias hit: useful when OCR appends garbage like "..."
        for raw, canonical in aliases.items():
            if raw.upper() in text:
                return canonical

    # 1. Exact match against the supplied vocabulary
    for zone in zones_seq:
        if text == zone.upper():
            return zone

    # 2. Prefix match — opt-in via `aliases`. We only enable this
    #    branch when the caller supplies an aliases map, which is
    #    the templates' way of saying "tolerate truncation". SALES
    #    callers pass aliases=None, keeping the original behaviour
    #    (no prefix matching → no regression where a short OCR
    #    like "E" might collide with both "EAST" and "E-SALE").
    if aliases is not None:
        # Only allow zones whose full uppercase form *starts with*
        # the OCR text (text is a prefix of zone). The reverse
        # direction (zone is prefix of text) is too permissive.
        prefix_hits = [
            z for z in zones_seq
            if z.upper().startswith(text) and len(text) >= 3
        ]
        if len(prefix_hits) == 1:
            return prefix_hits[0]
        if len(prefix_hits) > 1:
            # tie-break: longest match wins; equal lengths → first.
            prefix_hits.sort(key=len, reverse=True)
            return prefix_hits[0]

    # 3. Fuzzy match via Levenshtein
    best_match: str | None = None
    best_dist = float("inf")
    for zone in zones_seq:
        dist = levenshtein_distance(text, zone.upper())
        if dist < best_dist:
            best_dist = dist
            best_match = zone

    if best_match is None:
        return ocr_text.strip()

    max_allowed = max(3, len(best_match) * 0.4)
    if best_dist <= max_allowed:
        return best_match
    return ocr_text.strip()
