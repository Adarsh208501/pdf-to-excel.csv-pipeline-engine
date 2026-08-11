"""
YIELD-LOSS ENGINE — Handles Power BI "Production Yield Loss Trend" pages.

Specifically targets pages with this shape (not covered by perfect_engine):
    - Title: "Report - 2.04D   Production Yield Loss Trend | CGL Wider (Monthly)"
    - TWO vertically-stacked tables on a single page under one Report anchor
    - Per-sub-table column-header strips (e.g. "Within Plant Control" /
      "Beyond Plant Control")
    - Name-only "section divider" rows (e.g. "Scrap (%)", "Non-Prime (%)")

This engine is OPT-IN and fingerprint-guarded: `looks_like_yield_loss_page()`
only returns True for pages containing the literal phrases "Production Yield
Loss" or "Within Plant Control". Neither phrase exists in any Sales Report
PDF currently in `data/`, so the fingerprint cannot fire on known-good inputs.

The public API is only two functions:
    looks_like_yield_loss_page(page) -> bool
    extract_yield_loss_page(page, ...) -> list[dict]

Everything else is private. This module makes NO changes to existing code
paths — the dispatch decision lives in `convert.py`.
"""

import re
import statistics
from collections import defaultdict
from typing import Dict, List, Optional, Tuple

import fitz

from .config import (
    TITLE_FONT_SIZE_THRESHOLD,
    OVERLAY_FONTS,
    HEADER_Y_THRESHOLD,
)
from .perfect_engine import (
    is_icon_character,
    clean_text,
    is_row_bold,
)


# ==============================================================================
# FINGERPRINT / DETECTOR
# ==============================================================================

# Phrases whose presence marks a page as a yield-loss layout.
# BOTH of these phrases are absent from every Sales Report PDF in the repo,
# which is what makes the fingerprint safe to enable by default.
YIELD_LOSS_FINGERPRINT_PHRASES = (
    'Production Yield Loss',
    'Within Plant Control',
)

# Minimum vertical gap (in points) between consecutive data rows that marks a
# split between two stacked tables on the same page.
TWO_TABLE_MIN_GAP_PT_DEFAULT = 25.0

# Maximum height (in points) of the column-header search window above a band's
# data start. Capping this prevents the engine from reaching back into the
# previous sub-table's content and double-picking month labels like M1/M2/M3.
# Set to 120pt: the GL Wider Reasons header strip spans ~88pt above the band
# start (Y≈476 to Y≈565), so 80pt was too narrow.  The `prev_band_bottom`
# floor already prevents double-picking from the previous sub-table, so
# widening this window is safe when 2+ bands are detected.
_HEADER_SEARCH_WINDOW_PT = 120.0


def looks_like_yield_loss_page(page) -> bool:
    """
    Page-shape fingerprint for yield-loss pages.

    Returns True ONLY if the page:
      1. Contains a 'Report - X.XX[A-Z]?' anchor (same regex as
         detect_table_boundaries), AND
      2. Contains at least one of the YIELD_LOSS_FINGERPRINT_PHRASES.

    Both conditions must hold. The phrase check is what isolates this engine
    from Sales Reports.
    """
    try:
        text = page.get_text('text') or ''
    except Exception:
        return False

    # Condition 1 — Report anchor
    has_report_anchor = bool(
        re.search(r'Report\s*-\s*\d+\.\d+\s*[A-Z]?', text)
    )
    if not has_report_anchor:
        return False

    # Condition 2 — fingerprint phrase
    has_fingerprint = any(
        phrase in text for phrase in YIELD_LOSS_FINGERPRINT_PHRASES
    )
    return has_fingerprint


# ==============================================================================
# SPAN COLLECTION
# ==============================================================================

def _collect_spans(page) -> List[Dict]:
    """
    Collect all non-icon, non-overlay-font text spans from a page.

    Each span dict has keys: x, y, x2, text, font, size, flags.
    """
    blocks = page.get_text('dict')['blocks']
    spans: List[Dict] = []

    for block in blocks:
        if 'lines' not in block:
            continue
        for line in block['lines']:
            for span in line['spans']:
                text = span.get('text', '').strip()
                if not text:
                    continue
                if is_icon_character(text):
                    continue
                font_name = span.get('font', '')
                # Filter overlay UI fonts (Power BI filter chrome etc.)
                if any(font_name.startswith(of) for of in OVERLAY_FONTS):
                    continue
                cleaned = clean_text(text)
                if not cleaned:
                    continue
                bbox = span['bbox']
                spans.append({
                    'x': bbox[0],
                    'y': bbox[1],
                    'x2': bbox[2],
                    'text': cleaned,
                    'font': font_name,
                    'size': span.get('size', 10),
                    'flags': span.get('flags', 0),
                })
    return spans


# ==============================================================================
# TABLE BAND DETECTION
# ==============================================================================

def _is_numeric_cell(text: str) -> bool:
    """Check if text is a numeric value (with optional %, comma, sign)."""
    if not text:
        return False
    clean = text.replace(',', '').replace('%', '').strip()
    if clean.startswith('-'):
        clean = clean[1:]
    if not clean:
        return False
    try:
        float(clean)
        return True
    except ValueError:
        return False


def _group_rows(spans: List[Dict], y_tolerance: float = 3.0) -> List[List[Dict]]:
    """Group spans into rows by Y coordinate."""
    if not spans:
        return []
    sorted_spans = sorted(spans, key=lambda s: s['y'])
    rows: List[List[Dict]] = [[sorted_spans[0]]]
    cur_y = sorted_spans[0]['y']
    for s in sorted_spans[1:]:
        if abs(s['y'] - cur_y) <= y_tolerance:
            rows[-1].append(s)
        else:
            rows.append([s])
            cur_y = s['y']
    return rows


def _row_has_numeric(row: List[Dict]) -> bool:
    """Row is a data row if it has >= 1 numeric cell."""
    return any(_is_numeric_cell(s['text']) for s in row)


def _detect_table_bands(spans: List[Dict],
                        min_gap_pt: float = TWO_TABLE_MIN_GAP_PT_DEFAULT,
                        data_area_start_y: float = 0.0
                        ) -> List[Tuple[float, float]]:
    """
    Detect vertical bands that each contain one sub-table's data rows.

    Algorithm (statistical, not a fixed threshold):
      1. Group spans into rows by Y.
      2. Keep rows with >= 1 numeric value (candidate data rows).
      3. Compute consecutive Y-gaps between numeric rows. The MEDIAN of
         these gaps is the typical intra-table row spacing for this page.
      4. A gap is a table break iff BOTH hold:
           (a) gap > 2.0 × median row gap  -- substantially larger than typical
           (b) gap > min_gap_pt            -- absolute floor (default 25pt)
         This avoids the failure mode where intra-table spacing already
         exceeds a fixed 25pt threshold and every row becomes its own band
         (Power BI tables are spacious by default). The 2.0× multiplier is
         tuned so that even a section-divider row doubling the gap between
         two adjacent numeric rows is not mistaken for a table break.

    Returns (y_start, y_end) tuples top-down, padded with small margins so
    section-divider rows sitting just above/below a numeric row are included.
    """
    # Margins applied to the outer edges of each detected band so name-only
    # section-divider rows (e.g. "Scrap (%)") sitting directly above a
    # numeric row are captured.
    TOP_MARGIN = 20.0
    BOT_MARGIN = 10.0

    if not spans:
        return []

    rows = _group_rows(spans, y_tolerance=3.0)

    # We build TWO lists:
    #   * numeric_ys   — Y of rows that actually carry data values.
    #   * candidate_ys — Y of every "table row": numeric rows PLUS name-only
    #                    section-divider rows (e.g. "Scrap (%)").
    # Gap statistics come from `candidate_ys` so section dividers don't
    # manufacture oversized gaps inside a single table (which would
    # otherwise split e.g. the GL Wider Summary into 3+ bands).
    # The FIRST band's start is anchored to candidate_ys[0] (so a section
    # divider that precedes the first numeric row is still included in the
    # band).  Later band boundaries always split on numeric_ys gaps.
    numeric_ys = []
    candidate_ys = []
    for row in rows:
        if not row:
            continue
        if row[0]['y'] < data_area_start_y:
            continue
        avg_y = sum(s['y'] for s in row) / len(row)
        if _row_has_numeric(row):
            numeric_ys.append(avg_y)
            candidate_ys.append(avg_y)
        else:
            # Non-numeric row — include it in gap stats only if it looks
            # like a section divider. Column-header strips ("Reasons",
            # "Within Plant Control", etc.) are deliberately excluded so
            # the gap between two stacked tables stays large.
            combined = ' '.join(
                s['text'] for s in sorted(row, key=lambda s: s['x'])
            ).strip()
            if _is_section_divider_name(combined):
                candidate_ys.append(avg_y)

    if not numeric_ys:
        return []

    numeric_ys.sort()
    candidate_ys.sort()

    # Single numeric row → single band
    if len(numeric_ys) < 2:
        only = numeric_ys[0]
        return [(only - TOP_MARGIN, only + BOT_MARGIN)]

    # Consecutive Y-gaps over the FULL candidate set (data + dividers).
    # This keeps intra-table spacing uniform.
    if len(candidate_ys) >= 2:
        cand_gaps = [b - a for a, b in zip(candidate_ys, candidate_ys[1:])]
        median_gap = statistics.median(cand_gaps)
    else:
        median_gap = 0.0

    # Gap qualifies as an inter-table break only if it's substantially
    # larger than typical row spacing AND clears the absolute floor.
    # Using a 2.0× multiplier so that even if a section divider slipped
    # past the detector above, its doubled gap still wouldn't trigger.
    split_threshold = max(median_gap * 2.0, min_gap_pt)

    # Walk numeric rows. A break is only meaningful between data-bearing
    # rows; dividers live inside bands, not between them.
    #
    # IMPORTANT: anchor the FIRST band at candidate_ys[0] rather than
    # numeric_ys[0].  This ensures that section-divider rows that appear
    # before the first numeric row (e.g. "Target Yield Loss (%)") are
    # captured inside the band.  Without this, TOP_MARGIN (20pt) might not
    # reach back far enough to include them.  Later bands still split on
    # numeric_ys gaps; only the FIRST band start is adjusted.
    first_band_start = (
        candidate_ys[0]
        if candidate_ys and candidate_ys[0] < numeric_ys[0]
        else numeric_ys[0]
    )
    band_starts = [first_band_start]
    band_ends = []
    for prev, cur in zip(numeric_ys, numeric_ys[1:]):
        if cur - prev > split_threshold:
            band_ends.append(prev)
            band_starts.append(cur)
    band_ends.append(numeric_ys[-1])

    bands = []
    for y_s, y_e in zip(band_starts, band_ends):
        bands.append((y_s - TOP_MARGIN, y_e + BOT_MARGIN))

    return bands


# ==============================================================================
# DYNAMIC COLUMN CENTERS (PER BAND)
# ==============================================================================

def _detect_column_centers(band_spans: List[Dict],
                           min_freq: int = 2) -> List[float]:
    """
    Cluster the X positions of all numeric spans in this band to find column
    centers. Returns a sorted list of X centers (left to right).

    Strategy:
      1. Greedy cluster X positions with a 15-pt merge threshold.
      2. Accept clusters with >= min_freq members as "confirmed" columns.
      3. Also accept sparse clusters (even with just 1 numeric cell) if they
         sit BETWEEN two confirmed clusters — those are genuine columns that
         happen to be mostly blank (e.g. the "Beyond Plant Control" column
         in the Reasons sub-table, which only has a value on the Total row).
         Edge clusters (leftmost/rightmost) still require >= min_freq
         support so we don't turn stray row-name numerics or trailing noise
         into phantom columns.
    """
    numeric_x = [
        s['x'] for s in band_spans
        if _is_numeric_cell(s['text'])
    ]
    if not numeric_x:
        return []

    numeric_x.sort()
    # Greedy cluster
    clusters: List[List[float]] = [[numeric_x[0]]]
    MERGE_THRESHOLD = 15.0
    for x in numeric_x[1:]:
        if x - clusters[-1][-1] <= MERGE_THRESHOLD:
            clusters[-1].append(x)
        else:
            clusters.append([x])

    # Identify which clusters are "confirmed" (>= min_freq).
    confirmed_idx = [i for i, c in enumerate(clusters) if len(c) >= min_freq]

    if not confirmed_idx:
        # No confirmed clusters — fall back to all clusters (small table case)
        return sorted(statistics.median(c) for c in clusters)

    first_conf = confirmed_idx[0]
    last_conf = confirmed_idx[-1]

    # Determine the name-column right edge: if we have a confirmed cluster,
    # anything left of half its X is likely row-name territory.
    first_conf_x = statistics.median(clusters[first_conf])
    name_region_right = first_conf_x * 0.75  # generous threshold

    kept: List[float] = []
    for i, c in enumerate(clusters):
        med = statistics.median(c)
        if len(c) >= min_freq:
            kept.append(med)
        elif first_conf < i < last_conf:
            # Interior sparse cluster — keep it, likely a real mostly-blank column
            kept.append(med)
        elif med > name_region_right:
            # Edge sparse cluster, but clearly in the numeric zone (not row-name
            # noise).  E.g. "Within Plant Control" column (x≈633) which only has
            # a value on the Total row (freq=1) but sits far right of any name
            # column text.
            kept.append(med)
        # else: edge sparse cluster in name region — drop (row-name noise)

    return sorted(kept)


def _make_boundaries(centers: List[float],
                     left_edge: float = 0.0,
                     right_padding: float = 80.0
                     ) -> Dict[int, Tuple[float, float]]:
    """
    Build a {col_idx: (x_min, x_max)} map from sorted column centers.
    Column 0 is the name column (from left_edge up to midpoint of first
    numeric column center).
    """
    if not centers:
        return {}
    boundaries: Dict[int, Tuple[float, float]] = {}
    # Name column
    first_center = centers[0]
    boundaries[0] = (left_edge, first_center - (first_center - left_edge) * 0.35)

    # Numeric columns
    for i, c in enumerate(centers):
        if i == 0:
            left = boundaries[0][1]
        else:
            left = (centers[i - 1] + c) / 2.0
        if i == len(centers) - 1:
            right = c + right_padding
        else:
            right = (c + centers[i + 1]) / 2.0
        boundaries[i + 1] = (left, right)
    return boundaries


# ==============================================================================
# SECTION-DIVIDER DETECTION
# ==============================================================================

# A section divider is a name-only row like "Scrap (%)" or "Non-Prime (%)" —
# it sits alone on its Y line with no numeric values and its text ends with
# a parenthesised suffix.
_SECTION_DIVIDER_RE = re.compile(
    r'^[A-Za-z][A-Za-z0-9\-/ ]{0,40}\s*\([^)]+\)\s*$'
)


def _is_section_divider_name(text: str) -> bool:
    if not text:
        return False
    return bool(_SECTION_DIVIDER_RE.match(text.strip()))


# ==============================================================================
# ROW EXTRACTION
# ==============================================================================

def _extract_name(row_spans: List[Dict],
                  boundaries: Dict[int, Tuple[float, float]]) -> str:
    """Concatenate non-numeric text spans that fall in the name column."""
    if 0 not in boundaries:
        return ''
    name_max = boundaries[0][1]
    parts = []
    for s in sorted(row_spans, key=lambda s: s['x']):
        if s['x'] >= name_max:
            continue
        if _is_numeric_cell(s['text']):
            continue
        parts.append(s['text'])
    return ' '.join(parts).strip()


def _extract_values(row_spans: List[Dict],
                    boundaries: Dict[int, Tuple[float, float]]) -> List[str]:
    """
    Map each numeric span to its column slot.
    Returns a list of length = number of numeric columns (sorted by col idx).
    """
    numeric_cols = sorted(k for k in boundaries.keys() if k >= 1)
    values = [''] * len(numeric_cols)
    for s in row_spans:
        if not _is_numeric_cell(s['text']):
            continue
        for col_idx in numeric_cols:
            x_min, x_max = boundaries[col_idx]
            if x_min <= s['x'] < x_max:
                values[col_idx - 1] = s['text']
                break
    return values


def _extract_rows_for_band(band_spans: List[Dict],
                           boundaries: Dict[int, Tuple[float, float]]
                           ) -> List[Dict]:
    """
    Extract data rows (and section-divider rows) from the spans of one band.

    Returns a list of row dicts compatible with ExcelWriter.add_sheet:
        {
          'name': str,
          'values': list[str],
          'colors': list[None],
          'is_data': bool,
          'is_detail_page': False,
          'is_bold': bool,
          'y': float,
          'spans': list[dict],
        }
    """
    # Group this band's spans into rows
    row_groups = _group_rows(band_spans, y_tolerance=3.0)

    output: List[Dict] = []
    num_numeric_cols = len(
        [k for k in boundaries.keys() if k >= 1]
    )

    for row_spans in row_groups:
        if not row_spans:
            continue

        # Sort row spans by X
        items = sorted(row_spans, key=lambda s: s['x'])

        name = _extract_name(items, boundaries)
        values = _extract_values(items, boundaries)
        is_bold = is_row_bold(items)
        y = min(s['y'] for s in items)

        has_values = any(v for v in values)
        is_divider = (not has_values) and _is_section_divider_name(name)

        if not name and not has_values:
            # Empty row — skip
            continue

        # Special-case: skip rows whose name is just a numeric value or empty
        # (defensive against stray values getting picked up as names).
        if not has_values and not name:
            continue

        # Section dividers: emit as name-only rows (preserve structure)
        if is_divider:
            output.append({
                'name': name,
                'values': [''] * num_numeric_cols,
                'colors': [None] * (num_numeric_cols + 1),
                'is_data': False,
                'is_detail_page': False,
                'is_bold': is_bold,
                'y': y,
                'spans': items,
            })
            continue

        # Regular data row OR name-continuation row (rare here)
        output.append({
            'name': name,
            'values': values,
            'colors': [None] * (num_numeric_cols + 1),
            'is_data': has_values,
            'is_detail_page': False,
            'is_bold': is_bold,
            'y': y,
            'spans': items,
        })

    # Merge pure name-continuation rows (no values, not a divider) into the
    # previous data row. This keeps long names like "GL_Mix Def Sheet at CCL"
    # intact without losing section dividers.
    merged: List[Dict] = []
    for row in output:
        if row['is_data'] or _is_section_divider_name(row['name']):
            merged.append(row)
        else:
            # Name continuation: append to last non-divider data row
            target = None
            for prev in reversed(merged):
                if prev['is_data']:
                    target = prev
                    break
            if target is not None and row['name']:
                target['name'] = (target['name'] + ' ' + row['name']).strip()
            else:
                merged.append(row)

    return merged


# ==============================================================================
# COLUMN HEADER EXTRACTION
# ==============================================================================

# Power BI sometimes emits placeholder column codes like "M1", "M2", "M3" as
# invisible text spans alongside the visible month labels ("Mar 26", "Feb 26",
# "Jan 26").  These are internal data-bind slot names — never real headers —
# and must be filtered before bucketing so they don't pollute the second
# sub-table's "Mar 26 / Feb 26 / Jan 26" columns with stray "M1 M2 M3" tokens.
_PLACEHOLDER_LABEL_RE = re.compile(r'^M\d+$')


def _dedup_consecutive(items: List[str]) -> List[str]:
    """Drop consecutive identical entries (case-insensitive)."""
    out: List[str] = []
    for t in items:
        if not out or out[-1].strip().lower() != t.strip().lower():
            out.append(t)
    return out


# Month-year label pattern: "Mar '25", "Feb'25", "Jan 26", etc.
_MONTH_YEAR_RE = re.compile(
    r"^(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)"
    r"\s*'?\d{2}$",
    re.IGNORECASE
)


def _filter_old_year_months(texts: List[str]) -> List[str]:
    """Drop old-year month labels when a current-year counterpart exists.
    
    E.g., if a column has ["Mar '25", "Mar 26"], drop "Mar '25" (has apostrophe)
    and keep "Mar 26" (no apostrophe = current year).
    Only drops labels that have the apostrophe AND a matching current-year partner.
    """
    if len(texts) <= 1:
        return texts
    
    result = []
    for t in texts:
        ts = t.strip()
        if not _MONTH_YEAR_RE.match(ts) or "'" not in ts:
            result.append(t)
            continue
        # It's an old-year label (has apostrophe). Check for current-year partner.
        month_prefix = ts.split("'")[0].split()[0][:3].lower()
        has_partner = any(
            other.strip() != ts
            and other.strip().lower().startswith(month_prefix)
            and "'" not in other
            and _MONTH_YEAR_RE.match(other.strip())
            for other in texts
        )
        if not has_partner:
            result.append(t)  # No partner found, keep it
        # else: drop the old-year label
    return result


def _extract_column_headers(spans: List[Dict],
                             band_top_y: float,
                             band_header_min_y: float,
                             boundaries: Dict[int, Tuple[float, float]]
                             ) -> List[str]:
    """
    Extract the column-header strip that sits in the Y band immediately above
    the data band [band_header_min_y, band_top_y].

    Spans in that strip are bucketed into columns using `boundaries`.

    Two defensive cleanups, both gated to header text only (data extraction
    is untouched):

      1. Drop Power BI placeholder labels matching `_PLACEHOLDER_LABEL_RE`
         (e.g. "M1", "M2", "M3") — these are invisible data-bind codes.
      2. Within each column, dedup consecutive identical span texts so a
         layout that emits the same label twice (visible header + axis
         tick, or a shared-strip overlap between stacked sub-tables)
         doesn't produce "Mar 26 Mar 26" in a single header cell.
    """
    if not boundaries:
        return []

    num_cols = max(boundaries.keys()) + 1
    col_texts: Dict[int, List[Tuple[float, str]]] = defaultdict(list)

    for s in spans:
        y = s['y']
        if not (band_header_min_y <= y < band_top_y):
            continue
        # Skip huge title fonts — that's the report title, not a column header
        if s['size'] > TITLE_FONT_SIZE_THRESHOLD:
            continue
        # Skip Power BI placeholder labels (M1/M2/M3 invisible data slots)
        if _PLACEHOLDER_LABEL_RE.match(s['text'].strip()):
            continue
        x_center = (s['x'] + s['x2']) / 2.0
        # Allocate to column
        for col_idx in range(num_cols):
            if col_idx not in boundaries:
                continue
            left, right = boundaries[col_idx]
            if left <= x_center < right:
                col_texts[col_idx].append((y, s['text']))
                break

    headers: List[str] = []
    for col_idx in range(num_cols):
        parts = col_texts.get(col_idx, [])
        parts.sort(key=lambda t: t[0])  # top-to-bottom
        ordered = [p[1] for p in parts]
        # Drop old-year month labels when a current-year label also exists.
        # E.g., "Mar '25" is dropped when "Mar 26" is in the same column.
        ordered = _filter_old_year_months(ordered)
        ordered = _dedup_consecutive(ordered)
        joined = ' '.join(ordered)
        headers.append(' '.join(joined.split()))
    return headers


# ==============================================================================
# TITLE EXTRACTION
# ==============================================================================

def _extract_title(spans: List[Dict]) -> str:
    """
    Pick the report-banner title. It's the top-most large-font text — usually
    the "Report - X.XX  …" line at size >= TITLE_FONT_SIZE_THRESHOLD.
    """
    if not spans:
        return ''

    # Find top-most rows with large font
    large_font_spans = [
        s for s in spans
        if s['size'] >= TITLE_FONT_SIZE_THRESHOLD * 0.5  # permissive — also catches 14-16pt titles
    ]
    if not large_font_spans:
        # Fall back: any span containing "Report -"
        large_font_spans = [s for s in spans if s['text'].startswith('Report')]

    if not large_font_spans:
        return ''

    # Take the top-most line (smallest Y)
    min_y = min(s['y'] for s in large_font_spans)
    top_line = sorted(
        [s for s in large_font_spans if abs(s['y'] - min_y) <= 5],
        key=lambda s: s['x'],
    )
    # Filter out single-char icon/decoration spans (Power BI nav dots)
    top_line = [s for s in top_line if len(s['text'].strip()) > 1 or s['text'].strip().isalnum()]
    title = ' '.join(s['text'] for s in top_line)
    # Strip leading Power BI breadcrumb dots/punctuation
    title = title.lstrip('. ')
    return ' '.join(title.split())


def _derive_product_label(title: str) -> str:
    """
    Extract a human-friendly product label from the report banner.

    Examples:
        'Report - 2.04D   Production Yield Loss Trend | CGL Wider (Monthly)'
        -> 'GL Wider'
        'Report - 2.04D Production Yield Loss Trend | HR (Weekly)'
        -> 'HR'
    """
    # Look for "| <product> (..." pattern
    m = re.search(r'\|\s*([^|()]+?)\s*\(', title)
    if m:
        prod = m.group(1).strip()
        # Strip leading 'C' if pattern is CGL/CCL/CPS followed by space
        prod_clean = re.sub(r'^C(GL|CL|PS)\b', lambda mm: mm.group(1), prod)
        return prod_clean
    # Fallback
    return 'Yield Loss'


# ==============================================================================
# DATA-AREA START DETECTION
# ==============================================================================

def _compute_data_area_start_y(spans: List[Dict]) -> float:
    """
    Find the Y coordinate below which actual table data begins on a yield-loss
    page — i.e., the bottom of the page-title banner at the TOP of the page.

    CRITICAL CONSTRAINT: only treat the "Report -" banner as a page title
    (and use its bottom as the data-start boundary) when it appears near the
    TOP of the page (min Y < 200 pt).  On some Power BI exports the "Report -"
    text sits in the MIDDLE of the page — between two stacked sub-tables —
    where it acts as a visual separator, NOT as a page header.  Using its
    bottom as data_area_start_y in that case wrongly discards all of the first
    sub-table whose spans lie above the banner.

    When the banner is mid-page or absent we return 0.0, letting the band
    detector work on all spans (non-numeric, non-section-divider rows are
    ignored by the band detector anyway, so returning 0 is safe).
    """
    # Threshold: a banner with min-Y above this is treated as a page title.
    # Banners further down are inter-table separators — do not filter by them.
    TOP_OF_PAGE_Y_LIMIT = 200.0

    # Pass 1: look for the "Report - X.XX" banner
    report_spans = [
        s for s in spans
        if re.search(r'Report\s*[-–]', s['text'])
    ]
    if report_spans:
        min_report_y = min(s['y'] for s in report_spans)
        if min_report_y < TOP_OF_PAGE_Y_LIMIT:
            # Banner is near the top — use its bottom as the data-start boundary
            title_bottom = max(s['y'] + s['size'] * 1.2 for s in report_spans)
            return title_bottom + 10.0
        # Banner is mid-page — it's a separator, not a page title; include all data
        return 0.0

    # Pass 2: fallback — STRICTLY LARGER than column-header size (24pt) means it
    # is a page-title font.  Use `>` not `>=` because column-header strips are
    # exactly TITLE_FONT_SIZE_THRESHOLD (24pt) and must not be treated as the
    # page title — doing so includes their bottom Y (Y≈530) in title_bottom and
    # pushes data_area_start_y to ~569, cutting off all of sub-table 1.
    large_spans = [s for s in spans if s['size'] > TITLE_FONT_SIZE_THRESHOLD]
    if large_spans:
        min_large_y = min(s['y'] for s in large_spans)
        if min_large_y < TOP_OF_PAGE_Y_LIMIT:
            title_bottom = max(s['y'] + s['size'] * 1.2 for s in large_spans)
            return title_bottom + 10.0
        return 0.0

    # Last resort — no title found; include all spans
    return 0.0


# ==============================================================================
# PUBLIC API
# ==============================================================================

def extract_yield_loss_page(page,
                            min_gap_pt: float = TWO_TABLE_MIN_GAP_PT_DEFAULT
                            ) -> List[Dict]:
    """
    Extract all sub-tables from a yield-loss page.

    Returns a list (in top-down order) of dicts, one per sub-table:
        {
            'sheet_suffix': str,        # e.g. 'Summary' or first header text
            'title': str,               # report banner
            'column_headers': [...],    # one string per column slot
            'rows': [...],              # ExcelWriter-compatible row dicts
            'y_start': float,
            'y_end': float,
        }

    Colors are NOT attached here — the caller is responsible for calling
    PerfectColorExtractor.extract_row_colors(...) on each row after this
    function returns, so we can reuse the same color pipeline the rest of
    the app uses.
    """
    spans = _collect_spans(page)
    if not spans:
        return []

    title = _extract_title(spans)
    product_label = _derive_product_label(title)

    # Find the Y at which data starts — compute it dynamically from the bottom
    # of the report-title banner.  Using a static HEADER_Y_THRESHOLD (170pt)
    # caused the engine to drop the first sub-table's column-header strip AND
    # its topmost data rows (e.g. "Target Yield Loss (%)") whenever the Power
    # BI layout places them above y=170.
    data_area_start_y = _compute_data_area_start_y(spans)

    bands = _detect_table_bands(
        spans,
        min_gap_pt=min_gap_pt,
        data_area_start_y=data_area_start_y,
    )
    if not bands:
        return []

    sub_tables: List[Dict] = []
    prev_band_bottom = 0.0

    for idx, (y_start, y_end) in enumerate(bands):
        # Spans belonging to this band's data rows
        band_spans = [s for s in spans if y_start <= s['y'] <= y_end]
        if not band_spans:
            continue

        # Column centers from this band's numeric positions
        centers = _detect_column_centers(band_spans, min_freq=2)
        if not centers:
            # No numeric content — skip
            continue
        boundaries = _make_boundaries(centers)

        # Column-header strip: the narrow window just above this band's first
        # data row.  We cap the search to _HEADER_SEARCH_WINDOW_PT (80pt)
        # above the data start so we don't reach back into the previous
        # sub-table's content and double-pick month labels like M1/M2/M3
        # (which caused the "extra M1, M2, M3" bug in the second sheet).
        header_max_y = y_start + 2  # small overlap into band top
        header_min_y = max(
            prev_band_bottom,                        # never above prev band's bottom
            data_area_start_y - 10,                  # never above data area start
            header_max_y - _HEADER_SEARCH_WINDOW_PT, # cap window height
        )

        # FIX: Supplement column centers with month-label X positions from
        # the header strip.  Some Power BI pages (e.g. CCL) render numeric
        # data in only 2 merged columns but have separate "Mar 26",
        # "Feb 26", "Jan 26" header labels at distinct X positions.
        # Without this, boundaries have only 2 numeric cols → headers
        # like "Last 3 Month Avg Mar 26" get concatenated into one cell.
        header_spans = [
            s for s in spans
            if header_min_y <= s['y'] < header_max_y
            and s['size'] <= TITLE_FONT_SIZE_THRESHOLD
            and not _PLACEHOLDER_LABEL_RE.match(s['text'].strip())
        ]
        month_centers = []
        for s in header_spans:
            if _MONTH_YEAR_RE.match(s['text'].strip()):
                cx = (s['x'] + s['x2']) / 2.0
                # Only add if not already near an existing center
                if not any(abs(cx - ec) < 50 for ec in centers):
                    month_centers.append(cx)
        if month_centers:
            centers = sorted(set(centers) | set(month_centers))
            boundaries = _make_boundaries(centers)

        column_headers = _extract_column_headers(
            spans, header_max_y, header_min_y, boundaries,
        )

        # Extract rows
        rows = _extract_rows_for_band(band_spans, boundaries)

        # Sheet-suffix naming: first table = 'Summary', later tables use their
        # first-column header (cleaned) so the sheet names are meaningful
        # ('GL Wider Summary' + 'GL Wider Reasons').
        first_header = (column_headers[0] if column_headers else '').strip()
        if idx == 0:
            sheet_suffix = 'Summary'
        elif first_header:
            # Keep the first header text (e.g. 'Reasons')
            sheet_suffix = first_header
        else:
            sheet_suffix = f'Table_{idx + 1}'

        sub_tables.append({
            'sheet_suffix': sheet_suffix,
            'product_label': product_label,
            'title': title,
            'column_headers': column_headers,
            'rows': rows,
            'y_start': y_start,
            'y_end': y_end,
            'boundaries': boundaries,
        })

        prev_band_bottom = y_end + 2

    return sub_tables


__all__ = [
    'YIELD_LOSS_FINGERPRINT_PHRASES',
    'TWO_TABLE_MIN_GAP_PT_DEFAULT',
    'looks_like_yield_loss_page',
    'extract_yield_loss_page',
]
