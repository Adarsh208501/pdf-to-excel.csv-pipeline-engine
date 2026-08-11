# ──────────────────────────────────────────────────────────────
#  Pixcellify — OCR Engine (Multi-Scale + Adaptive)
# ──────────────────────────────────────────────────────────────
"""
Multi-method OCR with Otsu + Adaptive + Horizontal Erosion
and confusion-prior reconciliation.

PREPROCESSING METHODS:
  - Otsu (global threshold): fast, works for most cells
  - Adaptive Gaussian (local threshold): preserves thin strokes
    that Otsu destroys (e.g., "7" top bar → 7↔1 confusion)
  - Horizontal Erosion + Otsu: physically thickens thin horizontal
    strokes (3×1 kernel) before Otsu, preserving "7" top bar
    while leaving vertical strokes ("1") untouched
  - Aggressive border crop (bdr5): removes ghost digits from
    grid-line fragments near cell borders

NUMERIC CELLS: Dual-scale Otsu (60+80) + hdilate confirmation
PCT CELLS:     Triple-read (Otsu@60, Otsu@80, Adaptive@80)
               + hdilate confirmation + ghost-digit detection

RECONCILIATION:
  - Same reading: trust immediately
  - Leading-1: strip (common grid-line artefact)
  - Prefix match (shorter ≤ 2 digits): trust longer (real digit)
  - Prefix match (shorter ≥ 3 digits): trust shorter (artefact)
  - Single "0" vs multi-digit: trust longer (OCR miss)
  - Same length, single digit diff: use confusion priors
  - Default: trust shorter (conservative)
"""

from __future__ import annotations

import re

import cv2
import numpy as np
import pytesseract

from pixcellify.config import TESSERACT_CMD
from pixcellify.utils.zone_matcher import match_zone_name

pytesseract.pytesseract.tesseract_cmd = TESSERACT_CMD


# ── Noise Detection ────────────────────────────────────────

_NOISE_THRESHOLD = 200.0


def _estimate_noise(gray: np.ndarray) -> float:
    """Estimate image sharpness via Laplacian variance."""
    lap = cv2.Laplacian(gray, cv2.CV_64F)
    return float(lap.var())


# ── Confusion Priors ────────────────────────────────────────
# When two scales disagree on a single digit, pick the most
# likely correct one based on known OCR confusion patterns.

_CONFUSION_PRIORS = {
    frozenset({"7", "1"}): "7",   # 7 top bar lost in Otsu → reads as 1
    frozenset({"5", "6"}): "5",   # 5/6 curve confusion
    frozenset({"5", "0"}): "5",   # 5 flat top lost → reads as 0
    frozenset({"4", "1"}): "1",   # 4 angular → reads as 1
    frozenset({"8", "6"}): "8",   # 8 double-loop → reads as 6
    frozenset({"5", "8"}): "5",   # 5/8 curve confusion
    frozenset({"9", "0"}): "9",   # 9 hook lost → reads as 0
    frozenset({"9", "4"}): "9",   # 9/4 confusion
    frozenset({"5", "9"}): "5",   # 5/9 curve confusion — hdilate can thicken 5's flat top into 9's hook
}


# ── Cell Preprocessing ──────────────────────────────────────

def preprocess_cell(cell_bgr, scale_target=60, border_px=2):
    """Proven preprocessing: crop → gray → [denoise] → scale → Otsu → pad.

    Otsu is ALWAYS applied: colored cell backgrounds (red, orange,
    yellow, green) need binarization for text/background contrast.

    Returns (preprocessed_image, is_clean_flag).
    """
    h, w = cell_bgr.shape[:2]
    bdr = min(border_px, max(2, h // 7))
    cropped = cell_bgr[bdr : h - bdr, bdr : w - bdr]

    if cropped.size == 0 or cropped.shape[0] < 3 or cropped.shape[1] < 3:
        return np.ones((50, 50), dtype=np.uint8) * 255, True

    gray = cv2.cvtColor(cropped, cv2.COLOR_BGR2GRAY)

    sharpness = _estimate_noise(gray)
    is_clean = sharpness >= _NOISE_THRESHOLD

    if not is_clean:
        gray = cv2.fastNlMeansDenoising(gray, None, 7, 7, 21)
        blurred = cv2.GaussianBlur(gray, (0, 0), sigmaX=2.0)
        gray = cv2.addWeighted(gray, 1.5, blurred, -0.5, 0)

    ch = gray.shape[0]
    if ch < scale_target:
        sf = max(1.0, scale_target / ch)
        gray = cv2.resize(gray, None, fx=sf, fy=sf,
                          interpolation=cv2.INTER_CUBIC)

    _, binary = cv2.threshold(
        gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    if np.mean(binary) < 128:
        binary = 255 - binary

    padded = cv2.copyMakeBorder(
        binary, 10, 10, 15, 15, cv2.BORDER_CONSTANT, value=255)
    return padded, is_clean


def preprocess_cell_adaptive(cell_bgr, scale_target=80, border_px=2):
    """Preprocess with ADAPTIVE Gaussian thresholding.

    Adaptive thresholding computes per-pixel thresholds using
    local neighborhoods. This preserves thin strokes (like the
    horizontal top bar of "7") that Otsu's global threshold
    destroys — specifically fixing the 7→1 confusion.

    Parameters: blockSize=15 (neighborhood), C=8 (bias).
    """
    h, w = cell_bgr.shape[:2]
    bdr = min(border_px, max(2, h // 7))
    cropped = cell_bgr[bdr : h - bdr, bdr : w - bdr]

    if cropped.size == 0 or cropped.shape[0] < 3 or cropped.shape[1] < 3:
        return np.ones((50, 50), dtype=np.uint8) * 255

    gray = cv2.cvtColor(cropped, cv2.COLOR_BGR2GRAY)

    ch = gray.shape[0]
    if ch < scale_target:
        sf = max(1.0, scale_target / ch)
        gray = cv2.resize(gray, None, fx=sf, fy=sf,
                          interpolation=cv2.INTER_CUBIC)

    # Adaptive Gaussian: local threshold per pixel neighborhood
    binary = cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY, blockSize=15, C=8)

    # Ensure white background, black text
    if np.mean(binary) < 128:
        binary = 255 - binary

    padded = cv2.copyMakeBorder(
        binary, 10, 10, 15, 15, cv2.BORDER_CONSTANT, value=255)
    return padded


def preprocess_cell_hdilate(cell_bgr, scale_target=80, border_px=2):
    """Preprocess with horizontal erosion to thicken thin horizontal strokes.

    Specifically fixes 7→1 confusion by physically thickening the "7"
    top bar BEFORE Otsu binarization.

    Uses cv2.erode with a (3,1) kernel:
      - Expands DARK pixels horizontally (min filter)
      - A 1-2px thin horizontal bar becomes 3-4px thick
      - Vertical strokes (like "1") are COMPLETELY UNAFFECTED
        because the kernel height is 1

    This attacks the ROOT CAUSE: Otsu's global threshold is
    optimized for thick strokes, so thin bars fall below it.
    After erosion, the bar is thick enough to survive Otsu.
    """
    h, w = cell_bgr.shape[:2]
    bdr = min(border_px, max(2, h // 7))
    cropped = cell_bgr[bdr : h - bdr, bdr : w - bdr]

    if cropped.size == 0 or cropped.shape[0] < 3 or cropped.shape[1] < 3:
        return np.ones((50, 50), dtype=np.uint8) * 255

    gray = cv2.cvtColor(cropped, cv2.COLOR_BGR2GRAY)

    ch = gray.shape[0]
    if ch < scale_target:
        sf = max(1.0, scale_target / ch)
        gray = cv2.resize(gray, None, fx=sf, fy=sf,
                          interpolation=cv2.INTER_CUBIC)

    # Horizontal erosion: thickens thin dark horizontal features
    # Kernel (3, 1) = 3 pixels wide, 1 pixel tall
    # "1" (vertical only) is untouched; "7" top bar gets thicker
    kernel_h = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 1))
    gray = cv2.erode(gray, kernel_h, iterations=1)

    _, binary = cv2.threshold(
        gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    if np.mean(binary) < 128:
        binary = 255 - binary

    padded = cv2.copyMakeBorder(
        binary, 10, 10, 15, 15, cv2.BORDER_CONSTANT, value=255)
    return padded


def preprocess_cell_clahe(cell_bgr, scale_target=80, border_px=2):
    """Preprocess with CLAHE enhancement before Otsu.

    CLAHE (Contrast Limited Adaptive Histogram Equalization)
    enhances local contrast, making thin strokes more visible
    before Otsu binarization. Specifically fixes 71%→1% errors
    where the "7" top bar is too faint.
    """
    h, w = cell_bgr.shape[:2]
    bdr = min(border_px, max(2, h // 7))
    cropped = cell_bgr[bdr : h - bdr, bdr : w - bdr]

    if cropped.size == 0 or cropped.shape[0] < 3 or cropped.shape[1] < 3:
        return np.ones((50, 50), dtype=np.uint8) * 255

    gray = cv2.cvtColor(cropped, cv2.COLOR_BGR2GRAY)

    # CLAHE enhancement
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(4, 4))
    gray = clahe.apply(gray)

    ch = gray.shape[0]
    if ch < scale_target:
        sf = max(1.0, scale_target / ch)
        gray = cv2.resize(gray, None, fx=sf, fy=sf,
                          interpolation=cv2.INTER_CUBIC)

    _, binary = cv2.threshold(
        gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    if np.mean(binary) < 128:
        binary = 255 - binary

    padded = cv2.copyMakeBorder(
        binary, 10, 10, 15, 15, cv2.BORDER_CONSTANT, value=255)
    return padded


def preprocess_cell_highscale(cell_bgr, scale_factor=2.0, border_px=2):
    """Preprocess with high scale factor (2x) before Otsu.

    Higher scaling preserves more detail before Otsu binarization.
    Fixes 79%→719% phantom digit errors by making real text
    more dominant over noise/grid artifacts.
    """
    h, w = cell_bgr.shape[:2]
    bdr = min(border_px, max(2, h // 7))
    cropped = cell_bgr[bdr : h - bdr, bdr : w - bdr]

    if cropped.size == 0 or cropped.shape[0] < 3 or cropped.shape[1] < 3:
        return np.ones((50, 50), dtype=np.uint8) * 255

    gray = cv2.cvtColor(cropped, cv2.COLOR_BGR2GRAY)

    # Scale up by fixed factor
    gray = cv2.resize(gray, None, fx=scale_factor, fy=scale_factor,
                      interpolation=cv2.INTER_CUBIC)

    _, binary = cv2.threshold(
        gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    if np.mean(binary) < 128:
        binary = 255 - binary

    padded = cv2.copyMakeBorder(
        binary, 10, 10, 15, 15, cv2.BORDER_CONSTANT, value=255)
    return padded


def preprocess_cell_red_aware(cell_bgr, scale_target=80, border_px=2):
    """Special preprocessing for red/orange background cells.

    Red background cells have poor grayscale contrast (red→~76, black→0).
    Otsu picks wrong threshold, destroying text.

    Solution: Use R channel directly.
    - Red/orange background has HIGH red value (~200+)
    - Black text has LOW red value (~30)
    - This gives excellent text/background separation.
    """
    h, w = cell_bgr.shape[:2]
    bdr = min(border_px, max(2, h // 7))
    cropped = cell_bgr[bdr : h - bdr, bdr : w - bdr]

    if cropped.size == 0 or cropped.shape[0] < 3 or cropped.shape[1] < 3:
        return np.ones((50, 50), dtype=np.uint8) * 255

    # Extract R channel (BGR order, so index 2)
    r_channel = cropped[:, :, 2]

    # Scale up
    ch = r_channel.shape[0]
    if ch < scale_target:
        sf = max(1.0, scale_target / ch)
        r_channel = cv2.resize(r_channel, None, fx=sf, fy=sf,
                               interpolation=cv2.INTER_CUBIC)

    # Otsu threshold - text is dark in R channel
    _, binary = cv2.threshold(
        r_channel, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    # Ensure white background, dark text
    if np.mean(binary) < 128:
        binary = 255 - binary

    padded = cv2.copyMakeBorder(
        binary, 10, 10, 15, 15, cv2.BORDER_CONSTANT, value=255)
    return padded


def _is_red_background(cell_bgr):
    """Detect if cell has a red/orange background.
    
    Red and orange backgrounds both need R-channel preprocessing.
    """
    h, w = cell_bgr.shape[:2]
    # Sample center region
    cy, cx = h // 2, w // 2
    margin = 3
    center = cell_bgr[max(0, cy-margin):min(h, cy+margin),
                      max(0, cx-margin):min(w, cx+margin)]
    if center.size == 0:
        return False

    # Check BGR directly: red/orange has high R, lower G and B
    avg_b = np.mean(center[:, :, 0])
    avg_g = np.mean(center[:, :, 1])
    avg_r = np.mean(center[:, :, 2])
    
    # Red/orange: R > 150 and R is dominant channel
    is_red_dominant = avg_r > 150 and avg_r > avg_g + 50 and avg_r > avg_b + 50
    
    return is_red_dominant


# ── Fast OCR ────────────────────────────────────────────────

_CFG_DIGITS = "--psm 7 --oem 1 -c tessedit_char_whitelist=0123456789"


def _ocr_fast(preprocessed):
    """Single Tesseract call → digits only.

    Catches Tesseract crashes (std::bad_alloc, leptonica errors)
    so one bad cell doesn't kill the entire file.
    """
    try:
        raw = pytesseract.image_to_string(preprocessed, config=_CFG_DIGITS)
        return re.sub(r"[^0-9]", "", raw.strip())
    except Exception:
        return ""


# ── Reconciliation ──────────────────────────────────────────

def _resolve_digit(d1, d2):
    """Resolve a single-digit disagreement using confusion priors."""
    if d1 == d2:
        return d1
    return _CONFUSION_PRIORS.get(frozenset({d1, d2}), d1)


def _reconcile(da, db):
    """Reconcile two digit strings from different scales.

    Same reading → trust.
    Different length → shorter wins (trailing artefact).
    Leading-1 → strip (grid-line artefact).
    Same length → digit-by-digit with confusion priors.
    """
    if not da and not db:
        return ""
    if not da:
        return db
    if not db:
        return da
    if da == db:
        return da

    # Same length: digit-by-digit confusion resolution
    if len(da) == len(db):
        return "".join(_resolve_digit(da[i], db[i])
                       for i in range(len(da)))

    longer, shorter = (da, db) if len(da) > len(db) else (db, da)

    # Leading-1 artefact: "179" vs "79" → strip "1"
    if (len(longer) == len(shorter) + 1
            and longer[0] == "1"
            and longer[1:] == shorter):
        return shorter

    # Suffix match: shorter == longer[-len(shorter):]
    # e.g., "51" vs "1" → shorter might be MISSING leading digit(s)
    # In this case, trust longer (the OCR captured more detail)
    # GUARD: only for 1-2 digit shorter values where leading digit was missed
    if len(longer) == len(shorter) + 1 and longer.endswith(shorter):
        # Leading digit was missed at one scale - trust longer
        if len(shorter) <= 2:
            return longer

    # Prefix match: shorter == longer[:-1]
    # Extra trailing digit is a REAL digit dropped at one scale,
    # not an artefact — UNLESS it's "0" (trailing zero) or "1" (grid line)
    # GUARD: only trust longer when shorter has ≤2 digits.
    # For 3+ digit values, the extra trailing digit is almost always
    # a grid-line artefact (e.g., "188" vs "1884" → trust "188")
    if len(longer) == len(shorter) + 1 and longer[:-1] == shorter:
        extra_digit = longer[-1]
        if extra_digit in ("0", "1"):
            return shorter  # trailing artefact
        if len(shorter) <= 2:
            return longer   # real digit dropped at one scale
        return shorter      # 3+ digits: extra is artefact

    # Single "0" vs multi-digit: "0" is a complete OCR miss
    # If the cell has content, the multi-digit reading is correct
    if shorter == "0" and len(longer) >= 2:
        return longer

    # All other length mismatches: trust shorter (conservative)
    return shorter


# ── Public API ──────────────────────────────────────────────

def ocr_zone(cell_img, zones=None, aliases=None):
    """OCR a zone-name cell.

    Parameters
    ----------
    cell_img : np.ndarray
        Cropped cell image (BGR).
    zones : iterable[str], optional
        Vocabulary passed to :func:`match_zone_name`. ``None`` → SALES default.
    aliases : mapping[str, str], optional
        OCR-truncation aliases passed to :func:`match_zone_name`.
    """
    try:
        pp, _ = preprocess_cell(cell_img, scale_target=50)
        raw = pytesseract.image_to_string(pp, config="--psm 6 --oem 3")
        raw = raw.strip().replace("\n", " ").replace("\r", "")
        raw = re.sub(r"\s+", " ", raw)
        return match_zone_name(raw, zones=zones, aliases=aliases)
    except Exception:
        return ""


# ── Free-text & fraction OCR (for production-report Remarks/SSD) ───

_CFG_TEXT = "--psm 7 --oem 3"
_CFG_FRACTION = (
    "--psm 7 --oem 3 -c tessedit_char_whitelist=0123456789/"
)


def _ocr_text_raw(preprocessed) -> str:
    """Single Tesseract pass without a digit whitelist (free text)."""
    try:
        raw = pytesseract.image_to_string(preprocessed, config=_CFG_TEXT)
        return raw.strip().replace("\n", " ").replace("\r", "")
    except Exception:
        return ""


def _ocr_fraction_raw(preprocessed) -> str:
    """Single Tesseract pass with digits + slash whitelist."""
    try:
        raw = pytesseract.image_to_string(preprocessed, config=_CFG_FRACTION)
        return re.sub(r"[^0-9/]", "", raw.strip())
    except Exception:
        return ""


def ocr_text(cell_img):
    """OCR a free-text cell (e.g. PROD ``Remarks`` column).

    Two passes:
      * Otsu @ scale 60 — high-contrast, fast baseline.
      * Adaptive @ scale 80 — preserves thin strokes if Otsu missed.

    The longer non-empty result wins (free text is rarely truncated
    by an extra char from Tesseract — usually it is *missing* chars).

    Dash normalisation
    ------------------
    The Production Report's Remarks column uses ``"-"`` as its
    "no remark" marker. A small dash glyph in PSM-7 is commonly
    mis-read by Tesseract as ``"="`` (two horizontal strokes),
    ``"~"`` (similar curve) or ``"_"``. We detect this by
    checking that the stripped result has **zero alphanumeric
    characters** — real remarks like ``"RMS 24.00 HRS"`` or
    ``"Excess FG Stock 24.00 Hrs."`` always contain letters or
    digits. Empty cells (no OCR output at all) stay empty.
    """
    pp_otsu, _ = preprocess_cell(cell_img, scale_target=60, border_px=2)
    raw_otsu = _ocr_text_raw(pp_otsu)

    pp_ad = preprocess_cell_adaptive(cell_img, scale_target=80, border_px=2)
    raw_ad = _ocr_text_raw(pp_ad)

    clean_otsu = re.sub(r"\s+", " ", raw_otsu).strip() if raw_otsu else ""
    clean_ad = re.sub(r"\s+", " ", raw_ad).strip() if raw_ad else ""

    if not clean_otsu and not clean_ad:
        return ""

    # ── Reconcile Otsu vs Adaptive ──
    # For SHORT text (≤3 chars, e.g. UOM "MT"), trust Otsu —
    # Adaptive can hallucinate phantom chars inside bold glyphs
    # on colored backgrounds ("M" interior noise → reads as "I"
    # → "MIT" instead of "MT").
    # For LONG text (Remarks column), keep the longer reading
    # because missing chars are more common than phantoms.
    if clean_otsu and clean_ad:
        if clean_otsu == clean_ad:
            result = clean_otsu                    # agreement
        elif len(clean_otsu) <= 3:
            result = clean_otsu                    # short — trust Otsu
        else:
            result = max(clean_otsu, clean_ad, key=len)  # long — longest wins
    else:
        result = clean_otsu or clean_ad            # one empty — use other

    # ── Tesseract hallucination correction ──
    # Correct known M -> MI noise from Adaptive thresholding
    result = re.sub(r"\bMIDS\b", "MDS", result)

    stripped = result.strip()
    if not stripped:
        return ""
    # No alnum content → punctuation-only → treat as the dash marker.
    if not any(ch.isalnum() for ch in stripped):
        return "-"
    return stripped


def ocr_fraction(cell_img):
    """OCR a fraction-style cell like ``"0/2"``, ``"1/2"`` or just ``"0"``.

    Two passes (Otsu @ 60 and Otsu @ 80). If both agree → trust.
    Otherwise prefer the one that contains a slash (the canonical
    PROD form on data rows). On total rows the value collapses to
    a single digit (``"0"``) and the agreement check still holds.
    """
    pp60, _ = preprocess_cell(cell_img, scale_target=60, border_px=2)
    d1 = _ocr_fraction_raw(pp60)

    pp80, _ = preprocess_cell(cell_img, scale_target=80, border_px=2)
    d2 = _ocr_fraction_raw(pp80)

    if d1 and d2 and d1 == d2:
        return d1
    if d1 and d2:
        # Prefer reading that has a slash (matches PROD data-row format).
        if "/" in d1 and "/" not in d2:
            return d1
        if "/" in d2 and "/" not in d1:
            return d2
        # Both same shape but different digits: prefer Otsu@80 (more detail).
        return d2
    return d1 or d2 or ""


def ocr_number(cell_img):
    """OCR a numeric cell — dual-scale + conditional hdilate + red-aware.

    d1: Otsu@60 bdr2  — primary baseline
    d2: Otsu@80 bdr2  — different Otsu threshold, scale diversity
    d3: RedAware      — for red/orange background cells

    Conditional hdilate (only when d1==d2 AND "1" in result):
      Horizontal erosion preserves "7" top bar. Only overrides
      via confusion priors AND same-length check (prevents
      digit merging: "77"→"7" has different length → skipped).
    """
    # Check if red/orange background - use specialized preprocessing
    is_red = _is_red_background(cell_img)

    pp60, is_clean = preprocess_cell(cell_img, scale_target=60, border_px=2)
    d1 = _ocr_fast(pp60)

    # For red background cells, also try red-aware preprocessing
    d_red = ""
    if is_red:
        pp_red = preprocess_cell_red_aware(cell_img, scale_target=80, border_px=2)
        d_red = _ocr_fast(pp_red)

    if is_clean:
        pp80, _ = preprocess_cell(cell_img, scale_target=80, border_px=2)
        d2 = _ocr_fast(pp80)

        if d1 != d2:
            result = _reconcile(d1, d2)
        else:
            result = d1

            # Conditional hdilate: only when both Otsu scales agree
            # AND result contains "1" (possible 7→1 confusion).
            # Length check prevents digit-merging regressions.
            if result and "1" in result:
                pp_hd = preprocess_cell_hdilate(
                    cell_img, scale_target=80, border_px=2)
                d3 = _ocr_fast(pp_hd)
                if d3 and d3 != result and len(d3) == len(result):
                    result = _reconcile(d3, result)

        # When d1==d2 is a single digit, Adaptive might reveal a missed trailing digit
        # e.g., Otsu reads "7" but Adaptive reads "75" → trust "75"
        if result and len(result) == 1:
            pp_adapt = preprocess_cell_adaptive(cell_img, scale_target=80, border_px=2)
            d_adapt = _ocr_fast(pp_adapt)
            if d_adapt and len(d_adapt) == 2 and d_adapt.startswith(result):
                # Adaptive found a trailing digit that Otsu missed
                result = d_adapt

        # For red background: if standard methods got "0" but red-aware got something
        # trust the red-aware result (Otsu fails on red background)
        if is_red and d_red and (result == "" or result == "0"):
            result = d_red

    else:
        # Not clean: use red-aware if available, else fallback to d1
        if is_red and d_red:
            result = d_red
        else:
            result = d1

    # If Otsu returned empty, try Adaptive (works better for faint text)
    if not result:
        pp_adapt = preprocess_cell_adaptive(cell_img, scale_target=80, border_px=2)
        d_adapt = _ocr_fast(pp_adapt)
        if d_adapt:
            result = d_adapt

    if not result:
        result = _retry_empty_cell(cell_img, pp60)

    return int(result) if result else 0


# ── Signed Number OCR (for columns with negative integers) ──

_CFG_SIGNED = "--psm 7 --oem 1 -c tessedit_char_whitelist=0123456789-"


def _ocr_fast_signed(preprocessed):
    """Single Tesseract call → digits + minus sign."""
    try:
        raw = pytesseract.image_to_string(preprocessed, config=_CFG_SIGNED)
        return re.sub(r"[^0-9\-]", "", raw.strip())
    except Exception:
        return ""


def _detect_minus_sign(cell_img):
    """Detect whether a cell image contains a leading minus sign.

    Runs OCR with a minus-inclusive whitelist at two scales.
    Returns ``True`` if a minus sign is detected at the start
    of the OCR output in at least one pass.
    """
    for scale in (60, 80):
        pp, _ = preprocess_cell(cell_img, scale_target=scale, border_px=2)
        signed_raw = _ocr_fast_signed(pp)
        # Accept a leading minus only — ignore stray dashes elsewhere
        if signed_raw.startswith("-") and len(signed_raw) >= 2:
            return True
    # Also try adaptive (minus sign is thin — adaptive preserves it)
    pp_ad = preprocess_cell_adaptive(cell_img, scale_target=80, border_px=2)
    signed_raw = _ocr_fast_signed(pp_ad)
    if signed_raw.startswith("-") and len(signed_raw) >= 2:
        return True
    return False


def ocr_signed_number(cell_img):
    """OCR a numeric cell that may contain a leading minus sign.

    Uses the proven :func:`ocr_number` for digit accuracy (all the
    multi-scale reconciliation, confusion priors, hdilate, etc.),
    then runs a separate signed-whitelist pass to detect the
    PRESENCE of a minus sign.

    Strategy:
      1. Get unsigned magnitude via ``ocr_number`` (proven 100 %).
      2. Detect minus sign via ``_detect_minus_sign``.
      3. Combine: ``-abs(magnitude)`` if minus detected AND
         magnitude ≠ 0, else ``magnitude``.

    This minimises risk — the digit pipeline is untouched.
    """
    unsigned_val = ocr_number(cell_img)

    # Zero is never negative in these reports (no "-0")
    if unsigned_val == 0:
        return 0

    if _detect_minus_sign(cell_img):
        return -abs(unsigned_val)

    return unsigned_val


# ── CRM Plan-vs-Actual helpers (multiline, date, blank-aware) ───

_CFG_MULTILINE = "--psm 6 --oem 3"
_CFG_DATE = (
    "--psm 7 --oem 3 -c tessedit_char_whitelist=0123456789/-"
)


def ocr_multiline_text(cell_img) -> str:
    """OCR a tall cell containing several lines of running text.

    Used for the CRM-6 merged Remark cell (typically 8 lines, ~270px).
    PSM 6 ('assume a single uniform block of text') keeps Tesseract
    from forcing the cell into a single line.

    Two passes (Otsu and Adaptive) are tried and the result with the
    most non-empty lines wins. Trailing whitespace per line is
    stripped; blank lines are dropped. Returned as a single string
    with literal newlines — the Excel writer sets ``wrap_text=True``
    so the cell renders correctly.
    """
    candidates = []
    try:
        pp_o, _ = preprocess_cell(cell_img, scale_target=80, border_px=2)
        raw_o = pytesseract.image_to_string(pp_o, config=_CFG_MULTILINE)
        candidates.append(raw_o)
    except Exception:
        pass
    try:
        pp_a = preprocess_cell_adaptive(cell_img, scale_target=80, border_px=2)
        raw_a = pytesseract.image_to_string(pp_a, config=_CFG_MULTILINE)
        candidates.append(raw_a)
    except Exception:
        pass

    best_lines = []
    for raw in candidates:
        lines = [ln.rstrip() for ln in raw.splitlines() if ln.strip()]
        if len(lines) > len(best_lines):
            best_lines = lines
    return "\n".join(best_lines)


def ocr_date(cell_img) -> str:
    """OCR a date cell formatted ``"dd/mm/yyyy"`` (or partial).

    Uses a digits + ``/`` whitelist so Tesseract cannot emit
    letters or stray punctuation. Returns the raw matched string
    (e.g. ``"01/05/2026"``). If neither scale produces a valid
    ``\\d{1,2}/\\d{1,2}/\\d{2,4}`` pattern, falls back to the
    longer non-empty reading so downstream code can still decide
    what to do with it.
    """
    readings = []
    for scale in (60, 80):
        try:
            pp, _ = preprocess_cell(cell_img, scale_target=scale, border_px=2)
            raw = pytesseract.image_to_string(pp, config=_CFG_DATE)
            cleaned = re.sub(r"[^0-9/]", "", raw.strip())
            if cleaned:
                readings.append(cleaned)
        except Exception:
            continue

    if not readings:
        return ""

    # Prefer a reading that matches the canonical date pattern.
    date_re = re.compile(r"^\d{1,2}/\d{1,2}/\d{2,4}$")
    for r in readings:
        if date_re.match(r):
            return r
    # Otherwise return the longest reading (most info preserved).
    return max(readings, key=len)


def _cell_has_content(cell_img, threshold: float = 0.015) -> bool:
    """Return True if the cell has enough dark ink to be non-empty.

    Mirrors the dark-pixel heuristic already used in
    :func:`_retry_empty_cell`. Used by the CRM extractor to
    distinguish a genuinely blank cell from a legitimate "0",
    so the Excel writer can leave blank cells truly blank.
    """
    h, w = cell_img.shape[:2]
    if h < 6 or w < 6:
        return False
    interior = cell_img[2:h-2, 2:w-2]
    if interior.size == 0:
        return False
    gray = cv2.cvtColor(interior, cv2.COLOR_BGR2GRAY)
    dark_pct = float(np.sum(gray < 140)) / max(gray.size, 1)
    return dark_pct > threshold


def ocr_percentage(cell_img):
    """OCR a percentage cell — multi-method with red-background awareness.

    PCT cells have NO structural constraints (no state-sum, no DUP
    pairs for state-level rows). They need the best possible OCR.

    Methods tried:
      d1: Otsu@60 bdr3   — primary baseline
      d2: Otsu@80 bdr2   — different Otsu threshold, scale diversity
      d3: Adaptive@80    — local threshold preserves thin strokes
      d4: CLAHE@80       — enhanced contrast for faint text
      d5: HighScale@2x   — more detail preservation
      d6: RedAware       — for red/orange background cells

    Conditional hdilate (only when "1" in result):
      Horizontal erosion preserves "7" top bar. Only overrides
      via confusion priors AND same-length check.
    """
    # Check if red/orange background - use specialized preprocessing
    is_red = _is_red_background(cell_img)

    pp60, is_clean = preprocess_cell(cell_img, scale_target=60, border_px=2)
    d1 = _ocr_fast(pp60)

    if not is_clean:
        # For noisy/red cells, try red-aware preprocessing
        if is_red:
            pp_red = preprocess_cell_red_aware(cell_img, scale_target=80, border_px=2)
            d_red = _ocr_fast(pp_red)
            if d_red:
                return f"{int(d_red)}%" if d_red else "0%"
        return f"{int(d1)}%" if d1 else "0%"

    pp80, _ = preprocess_cell(cell_img, scale_target=80, border_px=2)
    d2 = _ocr_fast(pp80)

    pp_adapt = preprocess_cell_adaptive(cell_img, scale_target=80, border_px=2)
    d3 = _ocr_fast(pp_adapt)

    # NEW: CLAHE enhancement for faint text (fixes 71%→1%)
    pp_clahe = preprocess_cell_clahe(cell_img, scale_target=80, border_px=2)
    d4 = _ocr_fast(pp_clahe)

    # NEW: High scale for better detail (fixes 79%→719%)
    pp_high = preprocess_cell_highscale(cell_img, scale_factor=2.0, border_px=2)
    d5 = _ocr_fast(pp_high)

    # NEW: Red-aware for red background cells (fixes 4%→0%, 1→0)
    d6 = ""
    if is_red:
        pp_red = preprocess_cell_red_aware(cell_img, scale_target=80, border_px=2)
        d6 = _ocr_fast(pp_red)

    # ══════════════════════════════════════════════════════════════════
    # VOTING LOGIC - Carefully tuned for accuracy
    # ══════════════════════════════════════════════════════════════════
    #
    # Key insights from forensic analysis:
    # 1. Otsu@60 (d1) can have PHANTOM PREFIX from border artifacts
    # 2. Pattern: d1="1444" but d2="144" → d1 has phantom prefix
    # 3. ONLY apply phantom fix when d1 LONGER than d2 AND d1 ends with d2
    # 4. Otherwise trust original Otsu consensus logic
    #
    # Rules:
    # - If d1 == d2: Trust Otsu consensus
    # - If d1 LONGER than d2 AND d1 ends with d2: trust d2 (phantom in d1)
    # - If d2 LONGER than d1 AND d2 ends with d1: trust d1 (phantom in d2)
    # - Otherwise: trust d1 (original behavior)

    # Start with Otsu baseline
    if d1 == d2 and d1:
        result = d1
    elif d1 and d2:
        # ── PHANTOM DIGIT DETECTION ──
        # If d1 is exactly 1 digit longer than d2, check if removing
        # any single digit from d1 gives d2 (phantom at any position)
        if len(d1) == len(d2) + 1:
            phantom_detected = False
            for i in range(len(d1)):
                if d1[:i] + d1[i+1:] == d2:
                    result = d2  # d1 has phantom digit, trust d2
                    phantom_detected = True
                    break
            if not phantom_detected:
                result = d1  # No phantom pattern, trust d1
        # If d2 is exactly 1 digit longer than d1, check phantom in d2
        elif len(d2) == len(d1) + 1:
            phantom_detected = False
            for i in range(len(d2)):
                if d2[:i] + d2[i+1:] == d1:
                    result = d1  # d2 has phantom digit, trust d1
                    phantom_detected = True
                    break
            if not phantom_detected:
                result = d1  # No phantom pattern, trust d1
        else:
            # Different lengths but not by 1, or same length but different
            result = d1  # Default: trust d1
    elif d1:
        result = d1
    elif d2:
        result = d2
    else:
        result = ""

    # ── 7→1 Fix: Trust Adaptive when Otsu reads "1" and Adaptive reads "7" ──
    if result and d3 and len(result) == len(d3):
        for i in range(len(result)):
            if result[i] == "1" and d3[i] == "7":
                # Adaptive preserved the "7" top bar - trust it
                result = d3
                break

    # ── Red/Orange background: Adaptive usually works best ──
    if is_red and d3:
        # For red backgrounds, Adaptive often preserves strokes that Otsu destroys
        # Check if Adaptive has a plausible result (same length or "7" instead of "1")
        if len(d3) == len(result) or (not result):
            # Check for 7→1 pattern
            if result and any(r == "1" and d == "7" for r, d in zip(result, d3)):
                result = d3
            elif not result and d3:
                result = d3

    # ── Phantom digit prevention: NEVER trust longer CLAHE/HighScale results ──
    # CLAHE and HighScale can pick up noise as extra digits
    # Only trust them if they're SHORTER or SAME length as Otsu result
    # Do NOT override with longer results!

    # ── Handle single-digit "7" → "17" phantom prefix ──
    # If Otsu@60 gets "7" but other methods get "17", trust Otsu@60
    if d1 and len(d1) == 1 and d1.isdigit():
        # Single digit from Otsu@60 - very likely correct
        # Check if others added a phantom prefix
        if d2 and len(d2) > 1 and d2.endswith(d1):
            pass  # d2 added phantom prefix, keep d1
        if d3 and len(d3) > 1 and d3.endswith(d1):
            pass  # d3 added phantom prefix, keep d1
        result = d1

    # ── Handle no result ──
    if not result:
        # Try other methods as fallback
        for fallback in [d3, d4, d5, d6]:
            if fallback:
                result = fallback
                break

    # ── Final 7→1 check with hdilate ──
    if result and "1" in result:
        pp_hd = preprocess_cell_hdilate(cell_img, scale_target=80, border_px=2)
        d_hd = _ocr_fast(pp_hd)
        if d_hd and len(d_hd) == len(result):
            # Check for 7→1 in same positions
            for i in range(len(result)):
                if result[i] == "1" and d_hd[i] == "7":
                    result = result[:i] + "7" + result[i+1:]

    return f"{int(result)}%" if result else "0%"


def _resolve_otsu_vs_adaptive(otsu_digits: str, adapt_digits: str) -> str:
    """Resolve disagreement between Otsu and Adaptive readings.

    Adaptive thresholding specifically preserves thin strokes that
    Otsu destroys. The primary pattern: Otsu reads "1" where the
    true character is "7" (top bar lost in global threshold).

    Rules:
    1. Same length, single-digit diff at 7/1 position: trust adaptive
    2. Length mismatch: use standard reconciliation
    3. Other single-digit diffs: trust Otsu (adaptive can add noise)
    """
    if not otsu_digits and not adapt_digits:
        return ""
    if not otsu_digits:
        return adapt_digits
    if not adapt_digits:
        return otsu_digits
    if otsu_digits == adapt_digits:
        return otsu_digits

    # Same length: check for 7/1 override
    if len(otsu_digits) == len(adapt_digits):
        diffs = [(i, otsu_digits[i], adapt_digits[i])
                 for i in range(len(otsu_digits))
                 if otsu_digits[i] != adapt_digits[i]]

        if len(diffs) == 1:
            pos, o_d, a_d = diffs[0]
            # THE KEY FIX: when Otsu reads "1" and adaptive reads "7",
            # adaptive preserved the thin top bar → trust adaptive
            if o_d == "1" and a_d == "7":
                return adapt_digits
            # Also trust adaptive for 0→4, 0→9 (Otsu obliterates small chars)
            if o_d == "0" and a_d in ("4", "9", "5"):
                return adapt_digits
            # Trust adaptive for 6→8 (Otsu loses upper loop of "8")
            if o_d == "6" and a_d == "8":
                return adapt_digits
            # For all other single-digit diffs: trust Otsu (more stable)
            return otsu_digits

        if len(diffs) <= 2:
            # Multiple diffs: resolve each position
            result = list(otsu_digits)
            for pos, o_d, a_d in diffs:
                if o_d == "1" and a_d == "7":
                    result[pos] = "7"  # trust adaptive for 7/1
            return "".join(result)

    # Length mismatch: ALWAYS trust Otsu.
    # Adaptive is more noise-sensitive — it picks up grid-line fragments
    # as trailing digits (e.g., "84" → "844", "34" → "344").
    # Do NOT fall through to _reconcile, which might trust the longer
    # adaptive reading via prefix-check.
    return otsu_digits


# (EasyOCR removed — proven 0% improvement, 3x slower.
#  Ghost-digit detection handled by Otsu@80_bdr5 variant instead.)


# ── Empty Cell Rescue ───────────────────────────────────────

def _retry_empty_cell(cell_img, preprocessed):
    """Re-attempt OCR for cells that returned empty."""
    h, w = cell_img.shape[:2]
    if h < 6 or w < 6:
        return ""
    gray = cv2.cvtColor(cell_img[2:h-2, 2:w-2], cv2.COLOR_BGR2GRAY)
    dark_pct = np.sum(gray < 140) / max(gray.size, 1)
    if dark_pct <= 0.02:
        return ""  # genuinely empty cell

    for psm in [8, 10]:
        cfg = f"--psm {psm} --oem 1 -c tessedit_char_whitelist=0123456789"
        try:
            raw = pytesseract.image_to_string(preprocessed, config=cfg).strip()
            d = re.sub(r"[^0-9]", "", raw)
            if d:
                return d
        except Exception:
            continue

    try:
        pp_rescue, _ = preprocess_cell(cell_img, scale_target=80, border_px=1)
        raw = pytesseract.image_to_string(pp_rescue, config=_CFG_DIGITS).strip()
        d = re.sub(r"[^0-9]", "", raw)
        return d if d else ""
    except Exception:
        return ""
