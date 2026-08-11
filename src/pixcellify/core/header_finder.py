# ──────────────────────────────────────────────────────────────
#  Pixcellify — Header Row Finder
# ──────────────────────────────────────────────────────────────
"""
Locates the table header row using a dual-signal approach:
height-pattern analysis + HSV blue-background verification.
"""

from __future__ import annotations

import cv2
import numpy as np

from pixcellify.config import PipelineConfig


def find_header_row(
    image: np.ndarray,
    row_bounds: np.ndarray,
    col_bounds: np.ndarray,
    cfg: PipelineConfig = PipelineConfig(),
) -> int:
    """Return the grid-row index of the header row.

    Strategy
    --------
    1. Find tall rows (> median * 1.3) followed by >=8 regular-height rows.
    2. Among candidates, verify blue background via HSV analysis.
    3. Pick the candidate with the **highest regularity score** to skip
       false-positive UI elements above the real table.
    """
    n_rows = len(row_bounds) - 1
    if n_rows < 10:
        return 0

    heights = [row_bounds[i + 1] - row_bounds[i] for i in range(n_rows)]
    median_h = sorted(heights)[len(heights) // 2]

    best_r: int | None = None
    best_regularity = -1

    for r in range(n_rows - 10):
        h = heights[r]
        if h <= median_h * cfg.header_height_ratio or h <= 25:
            continue

        check_count = min(15, n_rows - r - 1)
        next_heights = heights[r + 1 : r + 1 + check_count]
        regular = sum(
            1 for nh in next_heights if abs(nh - median_h) < median_h * 0.5
        )

        if regular >= cfg.header_min_regular and regular > best_regularity:
            if _row_has_blue_bg(image, row_bounds, col_bounds, r):
                best_regularity = regular
                best_r = r

    if best_r is not None:
        return best_r

    # Fallback: first blue-background row
    for r in range(n_rows):
        if _row_has_blue_bg(image, row_bounds, col_bounds, r):
            return r
    return 0


def _row_has_blue_bg(
    image: np.ndarray,
    row_bounds: np.ndarray,
    col_bounds: np.ndarray,
    r: int,
) -> bool:
    """Check whether grid row *r* has a blue header background (HSV)."""
    y1, y2 = row_bounds[r], row_bounds[r + 1]
    n_cols = min(len(col_bounds) - 1, 6)
    blue_count = 0

    for c in range(n_cols):
        x1, x2 = col_bounds[c], col_bounds[c + 1]
        cell = image[y1:y2, x1:x2]
        ch, cw = cell.shape[:2]
        if ch < 4 or cw < 4:
            continue

        hsv = cv2.cvtColor(cell, cv2.COLOR_BGR2HSV)
        blue_mask = cv2.inRange(
            hsv, np.array([90, 15, 40]), np.array([135, 255, 255])
        )
        if np.sum(blue_mask > 0) / (ch * cw) > 0.2:
            blue_count += 1

    return blue_count >= 3


# ── CRM Plan-vs-Actual helpers (yellow column header) ──────

def _row_has_yellow_bg(
    image: np.ndarray,
    row_bounds: np.ndarray,
    col_bounds: np.ndarray,
    r: int,
) -> bool:
    """Check whether grid row *r* has a pure-yellow background.

    Used only by the CRM Plan-vs-Actual template. The column header
    in those reports is filled with `#FFFF00` (pure yellow) — every
    other registered template uses dark blue. This helper deliberately
    targets a narrow HSV band (H≈30, S>180, V>200) so it cannot match
    the soft yellow_gold (#FFE699) used as a conditional fill in PROD
    or LINEWISE data cells.
    """
    y1, y2 = row_bounds[r], row_bounds[r + 1]
    n_cols = min(len(col_bounds) - 1, 5)
    yellow_count = 0
    total_cells = 0

    for c in range(n_cols):
        x1, x2 = col_bounds[c], col_bounds[c + 1]
        cell = image[y1:y2, x1:x2]
        ch, cw = cell.shape[:2]
        if ch < 4 or cw < 4:
            continue
        total_cells += 1

        hsv = cv2.cvtColor(cell, cv2.COLOR_BGR2HSV)
        # Pure yellow: H≈30°, full saturation, high value
        ymask = cv2.inRange(
            hsv, np.array([25, 180, 200]),
            np.array([35, 255, 255]),
        )
        if np.sum(ymask > 0) / (ch * cw) > 0.3:
            yellow_count += 1

    # Require ≥60% of sampled cells to be yellow (so a stray yellow
    # data cell in a different template can never accidentally match).
    return total_cells >= 3 and yellow_count >= max(3, int(total_cells * 0.6))


def find_header_row_yellow(
    image: np.ndarray,
    row_bounds: np.ndarray,
    col_bounds: np.ndarray,
    cfg: PipelineConfig = PipelineConfig(),
) -> int:
    """Locate the CRM column-header row (yellow background).

    CRM reports have a thin banner row first (green) and the column
    header on the very next row (yellow). The header height matches
    the data rows, so the height-based heuristic used by
    :func:`find_header_row` does not apply. We scan the first few
    rows and return the first yellow-bg row.

    Returns the grid-row index of the header, or 0 if no yellow row
    is found within the first 5 rows (defensive fallback — the CRM
    branch in `converter` will surface this as a warning).
    """
    n_rows = len(row_bounds) - 1
    if n_rows < 2:
        return 0
    for r in range(min(5, n_rows)):
        if _row_has_yellow_bg(image, row_bounds, col_bounds, r):
            return r
    return 0
