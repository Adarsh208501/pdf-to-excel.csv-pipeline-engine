# ──────────────────────────────────────────────────────────────
#  Pixcellify — Color Classification Engine
# ──────────────────────────────────────────────────────────────
"""
Detects cell background colors from image pixels and maps
zone names to deterministic structural colors.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import List

import cv2
import numpy as np

from pixcellify.config import PipelineConfig


# ── Public API ──────────────────────────────────────────────

def detect_cell_color(cell_img: np.ndarray) -> str:
    """Return the semantic colour name of a cell's background."""
    h, w = cell_img.shape[:2]
    if h < 4 or w < 4:
        return "none"

    my, mx = max(2, h // 4), max(2, w // 4)
    center = cell_img[my : h - my, mx : w - mx]
    if center.size == 0:
        return "none"

    rgb = cv2.cvtColor(center, cv2.COLOR_BGR2RGB)
    r = float(np.percentile(rgb[:, :, 0], 80))
    g = float(np.percentile(rgb[:, :, 1], 80))
    b = float(np.percentile(rgb[:, :, 2], 80))
    return _classify(r, g, b)


def detect_cell_color_strict(cell_img: np.ndarray) -> str:
    """
    Strict color detection using 95th percentile.
    Returns color only when confident, otherwise 'none'.
    """
    h, w = cell_img.shape[:2]
    if h < 4 or w < 4:
        return "none"

    # Sample from center, avoiding borders and text
    my, mx = max(3, h // 3), max(3, w // 3)
    center = cell_img[my : h - my, mx : w - mx]
    if center.size == 0:
        return "none"

    rgb = cv2.cvtColor(center, cv2.COLOR_BGR2RGB)
    # Use 95th percentile to get true background (ignoring text pixels)
    r = float(np.percentile(rgb[:, :, 0], 95))
    g = float(np.percentile(rgb[:, :, 1], 95))
    b = float(np.percentile(rgb[:, :, 2], 95))
    
    return _classify_strict(r, g, b)


def detect_row_color(
    row_cells: List[np.ndarray],
    sample_indices: List[int] | tuple | None = None,
) -> str:
    """
    Detect the background color for an entire row.

    Uses multiple cells and requires consensus for reliable detection.
    Returns 'none' if cells disagree or color is ambiguous.

    Parameters
    ----------
    row_cells : list of np.ndarray
        Per-cell BGR images for the row.
    sample_indices : iterable of int, optional
        0-based cell indices to sample. Defaults to ``[1..6]`` —
        the original SALES sampling window. PROD callers pass a
        narrower window that excludes their conditional-fill columns
        (yellow MTD/D, peach L Mnth) so a data row's colour
        consensus isn't poisoned by those overrides.
    """
    if not row_cells:
        return "none"

    if sample_indices is None:
        sample_indices = [i for i in range(1, min(7, len(row_cells)))]
    else:
        sample_indices = [i for i in sample_indices if 0 <= i < len(row_cells)]
    if not sample_indices:
        return "none"

    colors = []
    for idx in sample_indices:
        cell_img = row_cells[idx]
        color = detect_cell_color_strict(cell_img)
        colors.append(color)

    if not colors:
        return "none"

    # Count color occurrences
    counter = Counter(colors)

    # Get most common color
    most_common, count = counter.most_common(1)[0]

    # Require majority consensus (>50% of sampled cells)
    if count > len(colors) / 2:
        return most_common

    return "none"


# ── Production-template conditional detectors ───────────────

def sample_bg_rgb(cell_img: np.ndarray, percentile: int = 95) -> tuple[int, int, int] | None:
    """Sample a cell's *background* RGB.

    Uses the 95th percentile by default — bright pixels dominate
    over dark text strokes, so the result is the cell fill colour
    rather than the foreground text colour.

    Returns ``None`` when the cell is too small to sample.
    """
    h, w = cell_img.shape[:2]
    if h < 4 or w < 4:
        return None
    my, mx = max(3, h // 3), max(3, w // 3)
    center = cell_img[my:h - my, mx:w - mx]
    if center.size == 0:
        return None
    rgb = cv2.cvtColor(center, cv2.COLOR_BGR2RGB)
    r = int(round(float(np.percentile(rgb[:, :, 0], percentile))))
    g = int(round(float(np.percentile(rgb[:, :, 1], percentile))))
    b = int(round(float(np.percentile(rgb[:, :, 2], percentile))))
    return (r, g, b)


def median_rgb(samples: list[tuple[int, int, int]]) -> tuple[int, int, int] | None:
    """Return the per-channel median of a list of (R, G, B) samples."""
    if not samples:
        return None
    rs = sorted(s[0] for s in samples)
    gs = sorted(s[1] for s in samples)
    bs = sorted(s[2] for s in samples)
    n = len(samples)
    return (rs[n // 2], gs[n // 2], bs[n // 2])


def rgb_to_excel_hex(rgb: tuple[int, int, int]) -> str:
    """Format an (R, G, B) triple as an 8-char ARGB Excel hex code."""
    r, g, b = rgb
    return f"00{r:02X}{g:02X}{b:02X}"


def detect_yellow_gold(cell_img: np.ndarray) -> str:
    """Return ``"yellow_gold"`` if the cell background is a warm yellow.

    Tuned for Power-BI default highlight ``#FFE699`` and neighbours
    (R≈255, G≈190-230, B≈100-180). Returns ``"none"`` otherwise so
    the caller can fall back to the row colour.
    """
    h, w = cell_img.shape[:2]
    if h < 4 or w < 4:
        return "none"
    my, mx = max(3, h // 3), max(3, w // 3)
    center = cell_img[my:h - my, mx:w - mx]
    if center.size == 0:
        return "none"
    rgb = cv2.cvtColor(center, cv2.COLOR_BGR2RGB)
    r = float(np.percentile(rgb[:, :, 0], 95))
    g = float(np.percentile(rgb[:, :, 1], 95))
    b = float(np.percentile(rgb[:, :, 2], 95))

    # Yellow / pale-gold: R high, G high, B notably lower than R&G.
    if r > 230 and g > 190 and b < 200 and (r - b) > 30 and (g - b) > 20:
        return "yellow_gold"
    return "none"


def detect_peach(cell_img: np.ndarray) -> str:
    """Return ``"peach"`` if the cell background is a warm pink/peach.

    Tuned for the L Mnth column on the production report — a soft
    salmon/peach roughly ``#FCE4D6`` to ``#F4B084``: high R, mid-high G,
    mid-low B, with R clearly dominant over B.
    """
    h, w = cell_img.shape[:2]
    if h < 4 or w < 4:
        return "none"
    my, mx = max(3, h // 3), max(3, w // 3)
    center = cell_img[my:h - my, mx:w - mx]
    if center.size == 0:
        return "none"
    rgb = cv2.cvtColor(center, cv2.COLOR_BGR2RGB)
    r = float(np.percentile(rgb[:, :, 0], 95))
    g = float(np.percentile(rgb[:, :, 1], 95))
    b = float(np.percentile(rgb[:, :, 2], 95))

    # Peach / pink: R is dominant, G is mid, B is the lowest channel.
    # R-B gap >= 25 separates peach from neutral light gray (where R≈G≈B).
    # G must be reasonably warm (>170) to exclude lavender / blue tints.
    if r > 230 and g > 170 and b > 130 and (r - b) >= 25 and r >= g >= b:
        return "peach"
    return "none"


def detect_col_h_color(cell_img: np.ndarray) -> str:
    """
    Detect Column H conditional formatting color (RED/ORANGE).
    
    This detects the actual color from the image pixel data,
    not from value-based thresholds. Returns one of:
    - 'red': Strong red background
    - 'orange': Orange background
    - 'none': No conditional color (use row color instead)
    """
    h, w = cell_img.shape[:2]
    if h < 4 or w < 4:
        return "none"

    # Sample from center, avoiding borders
    my, mx = max(3, h // 3), max(3, w // 3)
    center = cell_img[my : h - my, mx : w - mx]
    if center.size == 0:
        return "none"

    rgb = cv2.cvtColor(center, cv2.COLOR_BGR2RGB)
    # Use 95th percentile to get background
    r = float(np.percentile(rgb[:, :, 0], 95))
    g = float(np.percentile(rgb[:, :, 1], 95))
    b = float(np.percentile(rgb[:, :, 2], 95))
    
    # RED: High R, low G and B (R > 200, G < 120, B < 100)
    if r > 200 and g < 120 and b < 100:
        return "red"
    
    # ORANGE: High R, medium G, low B (R > 200, 80 < G < 210, B < 100)
    # Includes cells like (255, 191, 37)
    if r > 200 and 80 < g < 210 and b < 100:
        return "orange"
    
    return "none"


def get_structural_color(zone_name: str) -> str:
    """Map a zone name to its structural background colour."""
    if zone_name in ("DEALER", "E-SALE"):
        return "light_blue"
    if zone_name.startswith("G. Total"):
        return "light_green"
    if zone_name == "Grand Total":
        return "yellow_gold"
    return "none"


def parse_pct_value(value) -> int:
    """Parse ``'82%'`` into the integer ``82``."""
    if isinstance(value, (int, float)):
        return int(value)
    digits = re.sub(r"[^0-9]", "", str(value).strip())
    return int(digits) if digits else 0


# ── Private ─────────────────────────────────────────────────

def _classify(r: float, g: float, b: float) -> str:
    """Classify an RGB triplet into a semantic colour category."""
    brightness = (r + g + b) / 3.0
    sat = max(r, g, b) - min(r, g, b)

    if brightness > 238 and sat < 22:
        return "none"
    if brightness < 175 and b > r and b > g and (b - r) > 25:
        return "blue_header"
    if r > 170 and g < 140 and b < 140 and (r - g) > 40 and sat > 60:
        return "red"
    if r > 190 and g > 130 and b < 120 and sat > 70:
        return "orange"
    if r > 220 and g > 200 and b > 100 and b < 200 and sat > 30:
        return "yellow_gold"

    if brightness > 195 and 6 < sat < 55:
        if b >= g and (b - r) > 5:
            return "light_blue"
        if g > b and g >= r:
            return "light_green"
        if r > g and r > b:
            return "yellow_gold"

    if brightness > 190 and 55 <= sat < 130:
        if r > 230 and g > 200 and b < 200:
            return "yellow_gold"


def _classify_strict(r: float, g: float, b: float) -> str:
    """
    Strict color classification - requires stronger color signals.
    
    Uses wider white threshold to avoid false positives.
    Only classifies as colored when signal is unambiguous.
    """
    brightness = (r + g + b) / 3.0
    sat = max(r, g, b) - min(r, g, b)
    
    # Check for balanced RGB (true white/gray has R≈G≈B)
    max_diff = max(abs(r-g), abs(g-b), abs(r-b))
    is_balanced = max_diff < 15  # RGB channels within 15 of each other
    
    # WIDE white threshold - but ONLY if RGB is balanced
    if brightness > 225 and sat < 35 and is_balanced:
        return "none"
    
    # Gray detection (no color, just brightness variation)
    if sat < 12 and is_balanced:
        return "none"
    
    # Blue header (dark blue)
    if brightness < 175 and b > r and b > g and (b - r) > 25:
        return "blue_header"
    
    # Strong RED (for conditional formatting)
    if r > 200 and g < 150 and b < 150 and (r - g) > 50 and sat > 80:
        return "red"
    
    # Strong ORANGE (for conditional formatting)
    if r > 220 and g > 150 and b < 100 and sat > 100:
        return "orange"
    
    # YELLOW/GOLD (Grand Total rows)
    # Requires: R > G > B, notable saturation
    if r > 235 and g > 200 and b < 180 and sat > 50:
        return "yellow_gold"
    
    # LIGHT GREEN (G. Total, DEALER, E-SALE rows)
    # Requires: G is dominant channel
    if g > r and g > b and (g - b) > 15 and sat > 20:
        if brightness > 180:
            return "light_green"
    
    # LIGHT BLUE (if needed)
    if b > g and b > r and (b - r) > 15 and sat > 20:
        if brightness > 190:
            return "light_blue"
    
    return "none"

    return "none"
