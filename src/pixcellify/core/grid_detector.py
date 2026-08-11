# ──────────────────────────────────────────────────────────────
#  Pixcellify — Morphological Grid Detector
# ──────────────────────────────────────────────────────────────
"""
Detects table row & column boundaries from a screenshot image
using adaptive thresholding + morphological line extraction.
"""

from __future__ import annotations

import cv2
import numpy as np

from pixcellify.config import PipelineConfig
from pixcellify.utils.image_processing import cluster_positions


def detect_table_grid(
    image: np.ndarray,
    cfg: PipelineConfig = PipelineConfig(),
) -> tuple[np.ndarray, np.ndarray]:
    """Return ``(row_bounds, col_bounds)`` arrays of pixel positions.

    Performs a parameter sweep over adaptive-threshold settings and
    chooses the combination that best matches the expected grid
    dimensions (11 columns, ~60 rows).

    Raises
    ------
    RuntimeError
        If no valid grid can be detected.
    """
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    img_h, img_w = gray.shape

    best_rows, best_cols, best_score = None, None, -1

    for block_size in [15, 11, 21]:
        for thresh_c in [10, 8, 12, 6]:
            binary = cv2.adaptiveThreshold(
                gray, 255,
                cv2.ADAPTIVE_THRESH_MEAN_C,
                cv2.THRESH_BINARY_INV,
                block_size, thresh_c,
            )

            # ── Horizontal lines ─────────────────────────────
            h_klen = max(img_w // 20, 40)
            h_kernel = np.ones((1, h_klen), np.uint8)
            h_lines = cv2.morphologyEx(binary, cv2.MORPH_OPEN, h_kernel)
            h_proj = np.sum(h_lines, axis=1).astype(float) / 255
            h_peaks = np.where(h_proj > img_w * cfg.h_line_pct)[0]
            row_bounds = cluster_positions(h_peaks, min_gap=5)

            if len(row_bounds) < cfg.min_grid_rows:
                continue

            table_top = row_bounds[0]
            table_bot = row_bounds[-1]
            table_h = table_bot - table_top
            if table_h < img_h * 0.3:
                continue

            # ── Vertical lines ───────────────────────────────
            v_klen = max(table_h // 15, 20)
            v_kernel = np.ones((v_klen, 1), np.uint8)
            v_lines = cv2.morphologyEx(binary, cv2.MORPH_OPEN, v_kernel)
            v_region = v_lines[table_top:table_bot, :]
            v_proj = np.sum(v_region, axis=0).astype(float) / 255
            v_peaks = np.where(v_proj > table_h * cfg.v_line_pct)[0]
            col_bounds = cluster_positions(v_peaks, min_gap=5)

            n_cols = len(col_bounds) - 1
            n_rows = len(row_bounds) - 1

            # ── Scoring ──────────────────────────────────────
            col_score = 100 if n_cols == cfg.target_cols else max(0, 50 - abs(n_cols - cfg.target_cols) * 15)
            row_score = max(0, 100 - abs(n_rows - 60) * 2)
            score = col_score * 3 + row_score

            if score > best_score:
                best_score = score
                best_rows = row_bounds
                best_cols = col_bounds

            if n_cols == cfg.target_cols and 58 <= n_rows <= 68:
                return row_bounds, col_bounds

    if best_rows is None:
        raise RuntimeError("Failed to detect table grid in image")
    return best_rows, best_cols


def split_tall_rows(
    image: np.ndarray,
    row_bounds: np.ndarray,
    header_idx: int,
    cfg: PipelineConfig = PipelineConfig(),
) -> list[int]:
    """Split data rows that are too tall (weak-gridline recovery).

    Uses Sobel edge detection to locate a hidden horizontal line
    inside an overly tall row, then inserts a boundary at that
    position.
    """
    row_bounds = list(row_bounds)
    data_start = header_idx + 1
    if data_start >= len(row_bounds) - 1:
        return row_bounds

    data_heights = [
        row_bounds[r + 1] - row_bounds[r]
        for r in range(data_start, len(row_bounds) - 1)
    ]
    if not data_heights:
        return row_bounds
    median_h = sorted(data_heights)[len(data_heights) // 2]
    split_threshold = median_h * cfg.split_threshold_ratio

    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    insertions: list[tuple[int, int]] = []

    for r in range(data_start, len(row_bounds) - 1):
        h = row_bounds[r + 1] - row_bounds[r]
        if h <= split_threshold:
            continue

        y1, y2 = row_bounds[r], row_bounds[r + 1]
        strip = gray[y1:y2, :]

        # Sobel vertical-gradient → peak = hidden gridline
        sobel = cv2.Sobel(strip, cv2.CV_64F, 0, 1, ksize=3)
        h_proj = np.mean(np.abs(sobel), axis=1)
        margin = int(h * 0.2)
        search = h_proj[margin:h - margin]
        if len(search) == 0:
            continue

        peak_local = int(np.argmax(search)) + margin
        split_y = y1 + peak_local

        h_top, h_bot = split_y - y1, y2 - split_y
        if median_h * 0.5 < h_top < median_h * 2.0 and \
           median_h * 0.5 < h_bot < median_h * 2.0:
            insertions.append((r + 1, split_y))

    for idx, y_val in reversed(insertions):
        row_bounds.insert(idx, y_val)

    return row_bounds
