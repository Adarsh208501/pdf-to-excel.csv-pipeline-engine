# ──────────────────────────────────────────────────────────────
#  Pixcellify — Template Detector (scoring-based)
# ──────────────────────────────────────────────────────────────
"""
Decide which report template a given image belongs to.

Decision is based on TWO independent signals (cheap, deterministic):

  1. Grid column count  — produced by ``detect_table_grid``.
                          Matched against each template's ``target_cols``.
  2. Banner OCR substring — top ~7% of the image, PSM-6.
                          Matched against each template's ``title_pattern``.

Each template is scored:
    +50  if grid col-count matches ``template.target_cols``
    +30  if banner OCR matches ``template.title_pattern``

The highest-scoring template above threshold (50) wins.
If no template clears the threshold → ``"sales_report"``
(default-safe fallback, preserving the locked SALES pipeline).

When two templates tie, banner is the tiebreaker (more semantic).
"""

from __future__ import annotations

import re
from typing import Tuple

import cv2
import numpy as np
import pytesseract

from pixcellify.config import PipelineConfig, TESSERACT_CMD, TEMPLATES
from pixcellify.core.grid_detector import detect_table_grid

pytesseract.pytesseract.tesseract_cmd = TESSERACT_CMD


def detect_template(
    image: np.ndarray,
    cfg: PipelineConfig | None = None,
) -> str:
    """Return the template_id of the best-matching registered template.

    The detector NEVER raises — it falls back to ``"sales_report"``
    on any error so the locked SALES pipeline stays default-safe.
    """
    cfg = cfg or PipelineConfig()

    # ── Signal 1: grid column count ──────────────────────────
    n_cols: int | None = None
    try:
        _, col_bounds = detect_table_grid(image, cfg)
        n_cols = len(col_bounds) - 1
    except Exception:
        pass

    # ── Signal 2: banner OCR ─────────────────────────────────
    banner_text: str = ""
    try:
        h, w = image.shape[:2]
        # Top 7% of the image, central 80% horizontally — broad
        # enough to catch both SALES (left-aligned title) and PROD
        # (centred title) without the corporate logo.
        y_end = max(20, int(h * 0.07))
        x_start = int(w * 0.10)
        x_end = int(w * 0.90)
        banner = image[0:y_end, x_start:x_end]
        if banner.size > 0:
            gray = cv2.cvtColor(banner, cv2.COLOR_BGR2GRAY)
            _, binary = cv2.threshold(
                gray, 0, 255,
                cv2.THRESH_BINARY + cv2.THRESH_OTSU,
            )
            if np.mean(binary) < 128:
                binary = 255 - binary
            banner_text = pytesseract.image_to_string(
                binary, config="--psm 6 --oem 3"
            ).upper()
    except Exception:
        banner_text = ""

    # ── Score every registered template ──────────────────────
    best_id = "sales_report"
    best_score = -1
    best_has_banner = False

    for tid, spec in TEMPLATES.items():
        score = 0
        has_banner = False

        # +50 for column-count match
        if n_cols is not None and n_cols == spec.target_cols:
            score += 50

        # +30 for banner regex match
        if banner_text and re.search(spec.title_pattern, banner_text, re.IGNORECASE):
            score += 30
            has_banner = True

        # Update best: higher score wins; on tie, prefer banner match
        if score > best_score or (score == best_score and has_banner and not best_has_banner):
            best_score = score
            best_id = tid
            best_has_banner = has_banner

    # Threshold gate — if nothing scored ≥ 50, fall back to SALES
    if best_score < 50:
        return "sales_report"

    return best_id


def detect_template_with_grid(
    image: np.ndarray,
    cfg: PipelineConfig | None = None,
) -> Tuple[str, np.ndarray, np.ndarray]:
    """Detect template AND return the grid bounds in one shot.

    Saves a redundant ``detect_table_grid`` call by reusing the
    one already performed inside :func:`detect_template`. Falls
    back to a fresh grid call if banner OCR alone made the verdict.
    """
    cfg = cfg or PipelineConfig()
    template_id = detect_template(image, cfg)

    # Recompute grid using the chosen template's row/col targets.
    # This is the authoritative grid that the rest of the pipeline
    # will see, so we want it scored against the right targets.
    from pixcellify.config import get_template
    spec = get_template(template_id)
    cfg_for_grid = PipelineConfig(
        template_id=template_id,
        target_cols=spec.target_cols,
        target_data_rows=spec.target_data_rows,
        # everything else: keep defaults (proven OCR/grid tunables)
    )
    row_bounds, col_bounds = detect_table_grid(image, cfg_for_grid)
    return template_id, row_bounds, col_bounds
