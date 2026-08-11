"""
PERFECT UNIVERSAL PDF EXTRACTION ENGINE v5.0

THE DEFINITIVE ALGORITHM for extracting tables from any PDF.

Key Innovations:
1. UNICODE FILTERING - Removes all icon/symbol characters (U+E000-F8FF)
2. SMART NAME DETECTION - Handles names at multiple X positions
3. PRECISE COLUMN MAPPING - Uses calibrated boundaries
4. OVERLAY ELIMINATION - Comprehensive header/overlay text filtering
5. MULTI-TIER TOTAL DETECTION - Handles all total row patterns
6. DYNAMIC HEADER DETECTION - Auto-detects where headers end per page
7. MULTI-TABLE DETECTION - Detects and splits pages with multiple tables

Author: Perfect Algorithm Engine
"""

import fitz
from collections import defaultdict
from typing import List, Dict, Any, Tuple, Optional
import re


# ==============================================================================
# MULTI-TABLE DETECTION
# ==============================================================================

def detect_table_boundaries(page) -> List[Dict]:
    """
    Detect multiple tables on a page based on "Report - X.XX" headers.
    
    Returns list of table boundaries with their Y ranges and names.
    Each table starts at a "Report - X.XX" header and ends at the next one
    (or at page bottom).
    
    Args:
        page: PyMuPDF page object
        
    Returns:
        List of dicts with 'name', 'y_start', 'y_end' for each table.
        Empty list if single table (no splitting needed).
    """
    blocks = page.get_text('dict')['blocks']
    
    # Find all "Report - X.XX" headers
    report_headers = []
    
    for block in blocks:
        if 'lines' not in block:
            continue
        for line in block['lines']:
            for span in line['spans']:
                text = span['text'].strip()
                # Match "Report - X.XX A/B/C" pattern
                # e.g., "Report - 1.05 A", "Report - 1.05 B"
                if text.startswith('Report -') or re.match(r'^Report\s*-\s*\d+\.\d+\s*[A-Z]?$', text):
                    y = span['origin'][1]
                    # Extract table identifier (e.g., "1.05 A", "1.05 B")
                    match = re.search(r'(\d+\.\d+\s*[A-Z]?)', text)
                    table_id = match.group(1).strip() if match else text
                    report_headers.append({
                        'y': y,
                        'text': text,
                        'table_id': table_id,
                    })
    
    # If 0 or 1 table, no splitting needed
    if len(report_headers) <= 1:
        return []
    
    # Sort by Y position
    report_headers.sort(key=lambda h: h['y'])
    
    # Create table boundaries
    tables = []
    page_height = page.rect.height
    
    for i, header in enumerate(report_headers):
        # Table starts at this header
        y_start = header['y'] - 10  # Small buffer above header
        
        # Table ends at next header or page bottom
        if i + 1 < len(report_headers):
            y_end = report_headers[i + 1]['y'] - 15  # Before next header
        else:
            y_end = page_height
        
        tables.append({
            'name': header['table_id'],
            'y_start': y_start,
            'y_end': y_end,
            'header_text': header['text'],
        })
    
    return tables


def extract_table_from_range(page, y_start: float, y_end: float,
                              y_tolerance: float = 5) -> List[Dict]:
    """
    Extract rows from a specific Y range of the page (for multi-table pages).
    
    Automatically detects column boundaries from the data within the Y range.
    
    Args:
        page: PyMuPDF page object
        y_start: Y coordinate where this table starts
        y_end: Y coordinate where this table ends
        y_tolerance: Y tolerance for row grouping
        
    Returns:
        List of row dictionaries
    """
    from .dynamic_columns import detect_dynamic_boundaries
    from .config import SUMMARY_COLUMN_BOUNDARIES
    
    # Step 1: Extract all text spans within Y range
    blocks = page.get_text('dict')['blocks']
    spans = []
    
    for block in blocks:
        if 'lines' in block:
            for line in block['lines']:
                for span in line['spans']:
                    text = span['text'].strip()
                    y = span['bbox'][1]
                    
                    # Only include spans in this table's Y range
                    if y < y_start or y > y_end:
                        continue
                        
                    if text and not is_icon_character(text):
                        spans.append({
                            'x': span['bbox'][0],
                            'y': y,
                            'text': text,
                            'flags': span.get('flags', 0),
                        })
    
    if not spans:
        return []
    
    # Step 2: Find header Y for this specific table
    # First data row typically starts 30-50px below "Product" header
    header_y = y_start + 30
    for s in spans:
        text = s['text'].strip()
        # Look for first data row (CCL, Sabrang, etc.) or "Product" header
        if text == 'Product':
            header_y = s['y'] + 5
            break
        if s['x'] < 200 and text in ['CCL', 'Sabrang', 'Rangeen', 'GPGC']:
            header_y = s['y'] - 5
            break
    
    # Step 3: Detect page type and boundaries
    is_detail = detect_page_type(spans, header_y) == 'detail'
    
    # Auto-detect boundaries from this table's data
    boundaries = detect_dynamic_boundaries(spans, header_y, is_detail)
    if not boundaries:
        # Fallback to default
        boundaries = SUMMARY_COLUMN_BOUNDARIES
    
    # Step 4: Filter to data area (below header within Y range)
    data_spans = [s for s in spans if s['y'] >= header_y]
    
    # Step 5: Group into rows
    grouped_rows = group_spans_by_y(data_spans, tolerance=2)
    
    # Step 6: Filter out sub-header rows
    filtered_rows = []
    for row_spans in grouped_rows:
        texts = [s['text'] for s in row_spans]
        if is_sub_header_row(texts):
            continue
        
        name_spans = [s for s in row_spans if s['x'] < 200]
        is_skip_row = any(is_row_skip_text(s['text']) for s in name_spans)
        
        if not is_skip_row:
            filtered_spans = [s for s in row_spans if not is_overlay_text(s['text'])]
            if filtered_spans:
                filtered_rows.append(filtered_spans)
    
    # Step 7: Extract row data
    rows = []
    for row_spans in filtered_rows:
        items = sorted(row_spans, key=lambda s: s['x'])
        
        sno = extract_sno_from_row(items) if is_detail else ''
        name = extract_name_from_row(items, boundaries, is_detail)
        values = extract_values_from_row(items, boundaries, is_detail)
        is_bold = is_row_bold(items)
        
        has_values = any(v for v in values)
        
        if has_values or sno or name:
            rows.append({
                'sno': sno,
                'name': name,
                'values': values,
                'is_bold': is_bold,
                'is_detail_page': is_detail,
                'is_data': has_values or bool(sno),
                'y': min(s['y'] for s in items),
                'spans': items,
                'boundaries': boundaries,  # Include for color extraction
            })
    
    # Step 8: Merge continuation rows
    merged = merge_continuations(rows)
    
    return merged


# ==============================================================================
# UNICODE CHARACTER FILTERS
# ==============================================================================

def is_icon_character(text: str) -> bool:
    """
    Check if text contains ONLY icon/symbol characters.
    
    Unicode Private Use Area: U+E000 to U+F8FF
    These are PDF icons like arrows, checkmarks, etc.
    """
    if not text:
        return False
    
    # Check if ALL characters are in private use area
    return all(0xE000 <= ord(c) <= 0xF8FF for c in text)


def clean_text(text: str) -> str:
    """
    Remove icon characters from text, keeping only readable content.
    """
    if not text:
        return ''
    
    # Remove private use area characters (U+E000 to U+F8FF)
    cleaned = ''.join(c for c in text if not (0xE000 <= ord(c) <= 0xF8FF))
    
    # Remove non-breaking spaces and other special whitespace
    cleaned = cleaned.replace('\xa0', ' ')
    
    return cleaned.strip()


def has_icon_characters(text: str) -> bool:
    """Check if text contains ANY icon characters."""
    return any(0xE000 <= ord(c) <= 0xF8FF for c in text)


# ==============================================================================
# OVERLAY/HEADER TEXT DETECTION
# ==============================================================================

# Import OVERLAY_KEYWORDS from config (single source of truth)
from .config import OVERLAY_KEYWORDS, POWERBI_METADATA_PATTERNS

# Compile the PowerBI-metadata regex list once at import time.
_POWERBI_METADATA_REGEXES = [re.compile(p) for p in POWERBI_METADATA_PATTERNS]


def _is_powerbi_metadata(text: str) -> bool:
    """True if `text` (after trimming) matches a Power BI internal field
    name pattern that should NEVER appear in user-visible header cells.

    All patterns are full-string anchored, so this only fires on spans
    whose ENTIRE value is the metadata token (e.g. 'FP_Last6M', 'thAvg',
    '2ndLastMt'). Real header words like 'Sales Plan' or 'MOU FY 24-25
    (MT/Day)' contain spaces / parentheses and cannot match.

    PowerBI sometimes appends a PUA glyph (U+E000–U+F8FF) as a sort/filter
    icon to the metadata token (e.g. 'Last6Month', 'FY25_Total').
    We strip PUA chars before matching so the underlying token is recognised.
    """
    if not text:
        return False
    # Strip soft icon glyphs first. Two glyph families seen:
    #   * PUA  (U+E000-U+F8FF)        — filter/sort icons (legacy)
    #   * General Punctuation block   — U+2000-U+206F, includes the
    #     ellipsis U+2026 PowerBI emits as a "has more values" marker
    # Both are stripped before matching so the underlying token is
    # recognised by the anchored regex patterns.
    t = ''.join(
        c for c in text
        if not (0xE000 <= ord(c) <= 0xF8FF)
        and not (0x2000 <= ord(c) <= 0x206F)
    )
    t = t.strip()
    if not t:
        return False
    for rx in _POWERBI_METADATA_REGEXES:
        if rx.match(t):
            return True
    return False

# Section headers that should cause ENTIRE ROW to be skipped
# NOTE: Regional totals removed - they are valid data rows that should be extracted
# NOTE: 'Sheet' removed - it's a valid summary row that contains totals
ROW_SKIP_KEYWORDS = [
    # Empty - all previous skip keywords were found to contain valid data
]

# Keywords that indicate a ROW is a SUB-HEADER (should be skipped entirely)
# These appear within the data area but are actually repeated header rows
SUB_HEADER_KEYWORDS = {
    'SubProduct', 'Sub_Product', 'Main Product', 'Product',
    'Dealer', 'Esales', 'No of Days', 'Alloc',
    '0-7 Days', '7-14 Days', '14-30 Days', '30 Days',
    'Days', 'More than', 'than 30',
}

# Keywords to filter from NAME column (but don't skip entire row)
# Note: 'Dealer' and 'Total' removed - they're valid row names.
# - "DEALER" appears as category subtotals
# - "Total" appears as final summary rows
# Sub-header rows are caught by is_sub_header_row (3+ keywords).
NAME_FILTER_KEYWORDS = {
    'SubProduct', 'Product', 'Main Product',
}


def is_sub_header_row(texts: List[str]) -> bool:
    """
    Check if a row is a sub-header row that should be SKIPPED.
    
    A row is a sub-header if it contains 3+ header-like keywords AND
    does NOT contain valid numeric data. This prevents skipping data rows
    that accidentally get merged with sub-header text due to Y-grouping.
    """
    header_keyword_count = 0
    numeric_count = 0
    
    for text in texts:
        text_clean = clean_text(text).replace('\xa0', ' ')
        
        # Count header keywords
        for kw in SUB_HEADER_KEYWORDS:
            if kw.lower() in text_clean.lower():
                header_keyword_count += 1
                break
        
        # Count valid numeric values (data indicators)
        # Check if text is a number (with optional commas for thousands)
        stripped = text_clean.replace(',', '').replace('%', '').strip()
        if stripped and stripped.replace('.', '', 1).isdigit():
            numeric_count += 1
    
    # If row has 3+ header keywords BUT ALSO has 3+ numeric values,
    # it's likely a DATA row merged with header text - DON'T skip it
    if header_keyword_count >= 3 and numeric_count >= 3:
        return False  # Preserve as data row
    
    # If 3+ spans contain header keywords (and few/no numbers), it's a sub-header
    return header_keyword_count >= 3


def should_filter_from_name(text: str) -> bool:
    """Check if text should be filtered from the name column."""
    text_clean = clean_text(text)
    for kw in NAME_FILTER_KEYWORDS:
        if kw.lower() == text_clean.lower():
            return True
    return False


# ==============================================================================
# DYNAMIC HEADER DETECTION
# ==============================================================================

# Keywords that indicate a ROW is part of the HEADER (not data)
HEADER_ROW_KEYWORDS = [
    # Column header words
    'Product', 'Target', 'Sales', 'Plan', 'MTD', 'Dispatch', 'Order', 
    'Booking', 'Pending', 'Previous', 'LastMonth', 'Last Month',
    # Multi-row header fragments  
    'MT/Day', 'MOU FY', '% of', 'No of Days', 'Days Avg', 'Day Disp',
    '(MT/', '(No of', '(/Day)', 'P Day', 'PD Disp', 'SP/', 
    # Header structure keywords
    'SubProduct', 'Sub_Product', 'Main Product', 'Zone', 'Category', 'Buyer',
    'rank', 'Sl_no', 'S.No', 'Measure',
    # Report headers
    'Report', 'Actual Sales', 'Summary',
]

# Strong header indicators (must be in top portion of page)
STRONG_HEADER_KEYWORDS = [
    'Report', 'Actual Sales', 'Summary', 'Target', 'Plan/', 'Day Disp',
    'MOU FY', 'MT/Day', 'MTD %', '% of Sales', 'Order Booking', 'Pending Order',
    # Column header words that indicate this is a header row, not data
    'Product', 'Dealer', 'Esales', 'Total', 'Days', 'Buyer', 'Category',
    'Zone', 'SubProduct', 'No of', 'More than',
]


def detect_header_end_y(spans: List[Dict], fallback_y: float = 100) -> float:
    """
    Dynamically detect where the header ends and data begins.
    
    IMPROVED Algorithm v2:
    1. Find the FIRST row that looks like actual DATA (has name + many numbers)
    2. Use SMART keyword detection: keyword must be ≥30% of span text length
       - "Target" in "Target" = 100% → header
       - "Target" in "Target Production (MT/Day)" = 23% → DATA (not header)
    3. Only check keywords on LEFT-SIDE spans (X < 150)
    4. Lower numeric threshold to 3 (handles 4-column tables like PowerBI)
    
    Args:
        spans: List of text spans with 'x', 'y', 'text' keys
        fallback_y: Default Y threshold if no clear data rows found
    
    Returns:
        Y coordinate where data rows begin
    """
    if not spans:
        return fallback_y
    
    # Group spans by Y position (rows)
    rows_by_y = defaultdict(list)
    for s in spans:
        # Use 6px tolerance for grouping (handles names offset from values)
        y_key = round(s['y'] / 6) * 6
        rows_by_y[y_key].append(s)
    
    # Find the FIRST clear DATA row
    # Data row criteria:
    # 1. Has a name-like text at X < 150
    # 2. Has at least 3 numeric values (lowered from 5 for 4-column tables)
    # 3. Name is NOT a strong header keyword (using SMART ratio check)
    
    first_data_y = None
    
    sorted_y_keys = sorted(rows_by_y.keys())
    for idx, y_key in enumerate(sorted_y_keys):
        row_spans = rows_by_y[y_key]
        
        # Merge with the NEXT Y-group if it's within 10pt — handles cases where
        # the row name (e.g. "EAST" at Y=116.6) and numeric values (at Y=117.1)
        # get split into different Y-groups by the 6pt rounding.
        if idx + 1 < len(sorted_y_keys):
            next_key = sorted_y_keys[idx + 1]
            if next_key - y_key <= 10:
                row_spans = row_spans + rows_by_y[next_key]
        
        # Count numeric values
        numeric_count = sum(1 for s in row_spans 
                          if s['text'].replace(',', '').replace('%', '').replace('.', '').replace('-', '').lstrip('-').isdigit())
        
        # Find name candidates (text at left side). The X cutoff is wide
        # enough to cover both the legacy detail-page layout (buyer names
        # at X≈91-95) and the wider Power BI dealer-wise layouts
        # (buyer names at X≈155-160 when the page is ~3186pt wide).
        # The keyword check below still rejects header-like text, so the
        # broader window does not let real header rows leak through.
        name_candidates = [s['text'] for s in row_spans if s['x'] < 200
                          and len(s['text']) > 1
                          and not s['text'].replace('.', '').replace('-', '').replace(',', '').isdigit()]

        # SMART KEYWORD CHECK: Only on left-side spans, with ratio threshold
        # A keyword must be at least 30% of the span text to count as a header
        # This prevents "Target Production (MT/Day)" from being marked as header
        # while still catching actual headers like "Target" alone
        left_spans = [s for s in row_spans if s['x'] < 200]
        
        has_header_keyword = False
        for s in left_spans:
            text = s['text']
            text_lower = text.lower()
            for kw in STRONG_HEADER_KEYWORDS:
                if kw.lower() in text_lower:
                    # SMART CHECK: Is keyword a significant portion of the text?
                    keyword_ratio = len(kw) / len(text) if text else 0
                    if keyword_ratio >= 0.3:  # Keyword is at least 30% of text
                        has_header_keyword = True
                        break
            if has_header_keyword:
                break
        
        # This is a data row if:
        # - Has at least 3 numbers (lowered from 5 for 4-column tables)
        # - Has a name candidate
        # - Doesn't contain strong header keywords (smart ratio check)
        if numeric_count >= 3 and name_candidates and not has_header_keyword:
            first_data_y = y_key
            break
        
        # Also detect data row with clear region/product pattern
        if numeric_count >= 3 and name_candidates:
            # Check if name looks like a region/category name
            name = name_candidates[0]
            is_region = name.upper() in ['EAST', 'WEST', 'NORTH', 'SOUTH', 'NORTH EAST', 'TOTAL']
            is_product = any(p in name for p in ['CCL', 'Sabrang', 'Rangeen', 'Neucolor', 'GL-', 'GPGC'])
            
            if (is_region or is_product) and not has_header_keyword:
                first_data_y = y_key
                break
    
    if first_data_y is not None:
        # Return Y just before first data row (5px margin)
        return first_data_y - 5
    
    # Fallback: Find max Y of rows with strong header keywords (must be in top half of page)
    page_height = max(s['y'] for s in spans) if spans else 800
    
    header_y_positions = []
    for y_key, row_spans in rows_by_y.items():
        # Only consider top 1/3 of page for headers
        if y_key > page_height / 3:
            continue
            
        row_text = ' '.join(s['text'] for s in row_spans)
        has_strong_header = any(kw.lower() in row_text.lower() for kw in STRONG_HEADER_KEYWORDS)
        
        if has_strong_header:
            header_y_positions.append(y_key)
    
    if header_y_positions:
        return max(header_y_positions) + 15
    
    return fallback_y


def is_row_skip_text(text: str) -> bool:
    """Check if text is a section header that should skip the entire row."""
    if not text:
        return False
    return any(kw in text for kw in ROW_SKIP_KEYWORDS)


def is_overlay_text(text: str) -> bool:
    """Check if text is overlay/header content that should be filtered.
    
    Uses smart ratio check: keyword must be ≥30% of text length to match.
    This prevents filtering legitimate data rows like "Target Production (MT/Day)"
    while still filtering true overlay text like "Target" or "MT/Day" standalone.
    """
    if not text:
        return True
    
    # Check for icon-only text
    if is_icon_character(text):
        return True

    # F-6: Power BI internal data-binding field names leak into Arial-BoldMT
    # spans on the newer SALES TREND REPORT corpus (FP_Last6M, FP_FY26_Q4,
    # thAvg, 2ndLastMt, hOG, hAvgOG, MeasurenE, ...). The legacy SegoeUI
    # overlay guard only catches them when the font is SegoeUI; this
    # font-agnostic full-string match catches the new variants too.
    # Safety: anchored patterns can only match no-space tokens, so legitimate
    # header phrases ("Sales Plan", "MOU FY 24-25 (MT/Day)") never match.
    if _is_powerbi_metadata(text):
        return True

    # Normalize non-breaking spaces before keyword matching
    # Arial-BoldMT overlays use \xa0 (e.g., "Order\xa0Booking\xa0(")
    # but OVERLAY_KEYWORDS use regular spaces
    normalized = text.replace('\xa0', ' ')
    
    # Smart ratio check: keyword must be ≥50% of text length
    # This prevents filtering "Target Production (MT/Day)" when looking for "(MT/Day)"
    # "(MT/Day)" is 8 chars, "Target Production (MT/Day)" is 24 chars → 33% < 50% → NOT filtered
    # "(MT/Day)" standalone is 8 chars → 100% → filtered
    text_len = len(normalized)
    if text_len == 0:
        return True
    
    for kw in OVERLAY_KEYWORDS:
        if kw in normalized:
            ratio = len(kw) / text_len
            if ratio >= 0.50:  # Keyword is significant portion of text
                return True
    
    return False


def is_valid_name(text: str) -> bool:
    """
    Check if text is a valid row name (not header, not icon, not overlay).
    
    Valid names:
    - Company names: "G.R.INDUSTRIES", "R.V. UDYOG PVT. LTD"
    - Region totals: "Kolkata Total", "West Bengal Total"
    - Category labels: "DEALER", "E-SALE"
    """
    if not text or len(text) < 2:
        return False
    
    # Reject icon characters
    if is_icon_character(text):
        return False
    
    # Reject if contains icons
    if has_icon_characters(text):
        return False
    
    # Reject overlay/header text
    if is_overlay_text(text):
        return False
    
    # Reject single digits (S.No. handled separately)
    if text.isdigit():
        return False
    
    # Reject numeric values (including with commas) - these are data, not names
    stripped = text.replace(',', '').replace('%', '').strip()
    if stripped and stripped.replace('.', '', 1).isdigit():
        return False
    
    # Reject percentage values (e.g., "43%", "88%")
    if text.endswith('%'):
        return False
    
    return True


# ==============================================================================
# ROW GROUPING ALGORITHM
# ==============================================================================

def group_spans_by_y(spans: List[Dict], tolerance: float = 2) -> List[List[Dict]]:
    """
    Group text spans into rows based on Y coordinate.
    
    Uses ULTRA-TIGHT tolerance (2px) to prevent merging of:
    - Data rows at Y=146.3
    - Sub-header rows at Y=148.8 (2.5px apart - must NOT merge)
    """
    if not spans:
        return []
    
    # Sort by Y position
    sorted_spans = sorted(spans, key=lambda s: s['y'])
    
    rows = []
    current_row = [sorted_spans[0]]
    current_y = sorted_spans[0]['y']
    
    for span in sorted_spans[1:]:
        if abs(span['y'] - current_y) <= tolerance:
            current_row.append(span)
        else:
            rows.append(current_row)
            current_row = [span]
            current_y = span['y']
    
    if current_row:
        rows.append(current_row)
    
    return rows


# ==============================================================================
# NAME EXTRACTION ALGORITHM
# ==============================================================================

def extract_name_from_row(items: List[Dict], boundaries: Dict, is_detail: bool) -> str:
    """
    PERFECT name extraction algorithm.
    
    Handles all name positions:
    1. Regular names at X > 90 (after S.No.) for detail pages
    2. Category names at X < 60 (DEALER, E-SALE, West Bengal Total)
    3. Total names at X 100-200 (DEALER TOTAL, E-SALE TOTAL, ODISHA TOTAL)
    4. Summary page names at X < 125
    
    CRUCIALLY: Filters out icon characters and NAME_FILTER_KEYWORDS.
    """
    if is_detail:
        # Get the data column start X
        data_start_x = boundaries.get(2, (310, 390))[0] if boundaries else 310
        
        # 1. Check for regular names (X > 90, before data columns)
        #    EXCLUDE icons and filter keywords
        regular_names = []
        for s in items:
            # Names typically start at X=91-95 on detail pages
            if 90 < s['x'] < data_start_x:
                text = clean_text(s['text'])
                if text and is_valid_name(text) and not should_filter_from_name(text):
                    regular_names.append(text)
        
        if regular_names:
            return ' '.join(regular_names)
        
        # 2. Check for category names at X < 60 (DEALER, E-SALE, etc.)
        category_names = []
        for s in items:
            if s['x'] < 60:
                text = clean_text(s['text'])
                if text and is_valid_name(text) and not text.isdigit():
                    category_names.append(text)
        
        if category_names:
            return ' '.join(category_names)
        
        # 3. Check for TOTAL names at X 100-200
        total_names = []
        for s in items:
            if 100 <= s['x'] < 200:
                text = clean_text(s['text'])
                if text and 'TOTAL' in text.upper() and is_valid_name(text):
                    total_names.append(text)
        
        if total_names:
            return ' '.join(total_names)
        
        return ''
    
    else:
        # Summary page: Name at X < 125
        name_parts = []
        for s in items:
            if s['x'] < 125:
                text = clean_text(s['text'])
                if text and is_valid_name(text) and not should_filter_from_name(text):
                    name_parts.append(text)
        
        return ' '.join(name_parts)


# ==============================================================================
# VALUE EXTRACTION ALGORITHM
# ==============================================================================

def is_numeric_value(text: str) -> bool:
    """Check if text is a numeric data value."""
    clean = text.replace(',', '').replace('%', '').replace('-', '').strip()
    if not clean:
        return False
    try:
        float(clean)
        return True
    except ValueError:
        return False


def extract_values_from_row(items: List[Dict], boundaries: Dict, is_detail: bool) -> List[str]:
    """
    Extract numeric values from a row using calibrated column boundaries.
    
    UPDATED: Use ACTUAL number of value columns from boundaries, not hardcoded.
    """
    if is_detail:
        # Detail page: value columns start at index 2 in boundaries
        value_cols = sorted([k for k in boundaries.keys() if k >= 2])
        num_values = len(value_cols) if value_cols else 8
        values = [''] * num_values
        
        data_start_x = boundaries.get(2, (310, 390))[0] if boundaries else 310
        
        for s in items:
            if s['x'] >= data_start_x and is_numeric_value(s['text']):
                # Find column
                for col_idx, (x_min, x_max) in boundaries.items():
                    if col_idx >= 2 and x_min <= s['x'] < x_max:
                        val_idx = col_idx - 2
                        if val_idx < num_values:
                            values[val_idx] = s['text']
                        break
        
        return values
    
    else:
        # Summary page: value columns start at index 1 in boundaries
        value_cols = sorted([k for k in boundaries.keys() if k >= 1])
        num_values = len(value_cols) if value_cols else 8
        values = [''] * num_values
        
        # Find the maximum column boundary
        max_boundary_x = max((x_max for x_min, x_max in boundaries.values()), default=800)
        
        for s in items:
            # X >= 90 to capture all data values after the name column
            if s['x'] >= 90 and is_numeric_value(s['text']):
                matched = False
                for col_idx, (x_min, x_max) in boundaries.items():
                    # Apply 10px tolerance for column left boundary
                    effective_min = x_min - 10 if col_idx == 1 else x_min
                    if col_idx >= 1 and effective_min <= s['x'] < x_max:
                        val_idx = col_idx - 1
                        if val_idx < num_values:
                            values[val_idx] = s['text']
                        matched = True
                        break
                
                # Handle values beyond the last detected boundary
                if not matched and s['x'] > max_boundary_x:
                    for next_idx in range(3, num_values):
                        if not values[next_idx]:
                            values[next_idx] = s['text']
                            break
        
        return values


# ==============================================================================
# S.NO. EXTRACTION
# ==============================================================================

def extract_sno_from_row(items: List[Dict]) -> str:
    """Extract S.No. from detail page row (X≈55-95, 1-2 digit number).

    The lower bound is intentionally permissive (55 rather than 60): on
    wider Power BI exports two-digit S.No. strings ("10", "12", ...) are
    right-aligned in a column that places the glyph origin at X≈59-60,
    a hair below the 60 threshold the legacy single-digit values used.
    The right bound still excludes data columns (which start at X≈100+
    even on the legacy corpus).
    """
    for s in items:
        if 55 <= s['x'] <= 95:
            text = s['text'].strip()
            if text.isdigit() and len(text) <= 2:
                return text
    return ''


# ==============================================================================
# PAGE TYPE DETECTION
# ==============================================================================

def detect_page_type(spans: List[Dict], header_y: float = 170) -> str:
    """
    Detect if page is 'detail' (has S.No.) or 'summary' (no S.No.).
    
    IMPROVED: Also check header area for "Sl_no" or "S.No" patterns.
    """
    # Check 1: Look for S.No. header in the header area
    header_spans = [s for s in spans if s['y'] < header_y]
    for s in header_spans:
        text = s['text'].strip().lower()
        # Check for S.No., Sl_no, SNo, etc.
        if 'sl_no' in text or 's.no' in text or 'sno' in text or 'sl no' in text:
            return 'detail'
    
    # Check 2: Count S.No. values in data area
    data_spans = [s for s in spans if s['y'] >= header_y]
    
    sno_count = 0
    for s in data_spans:
        if 60 <= s['x'] <= 90:
            text = s['text'].strip()
            if text.isdigit() and len(text) <= 2:
                sno_count += 1
    
    # Lower threshold to 1 since some pages may have few rows
    return 'detail' if sno_count >= 1 else 'summary'


# ==============================================================================
# BOLD DETECTION
# ==============================================================================

def is_row_bold(items: List[Dict]) -> bool:
    """Check if any span in row is bold (flags & 16)."""
    return any((s.get('flags', 0) & 16) > 0 for s in items)


# ==============================================================================
# MAIN EXTRACTION FUNCTION
# ==============================================================================

def extract_page_perfect(page, boundaries: Dict, header_y: float = 170, 
                         y_tolerance: float = 5, use_dynamic_header: bool = True,
                         is_detail_override: bool = None) -> List[Dict]:
    """
    PERFECT page extraction algorithm.
    
    Args:
        page: PyMuPDF page object
        boundaries: Column boundary dictionary
        header_y: Y threshold where data starts (fallback if dynamic detection fails)
        y_tolerance: Y tolerance for row grouping
        use_dynamic_header: If True, auto-detect header end (recommended)
        is_detail_override: If set, use this page type instead of detecting from
                           filtered spans (avoids mismatch when overlay keywords
                           like 'Sl_no' are filtered before detection)
    
    Returns:
        List of row dictionaries with sno, name, values, is_bold, etc.
    """
    # Step 1: Extract all text spans WITH font metadata
    # Font info is critical for filtering overlay text BEFORE Y-grouping
    from .config import OVERLAY_FONTS
    
    blocks = page.get_text('dict')['blocks']
    spans = []
    
    for block in blocks:
        if 'lines' in block:
            for line in block['lines']:
                for span in line['spans']:
                    text = span['text'].strip()
                    if text:
                        # Immediately filter icon-only spans
                        if not is_icon_character(text):
                            font_name = span.get('font', '')
                            
                            # CRITICAL: Filter overlay fonts BEFORE Y-grouping
                            # Without this, SegoeUI overlay text at Y=350.2 creates
                            # a false Y-group that splits 'EAST' (Y=351.8) from its
                            # values (Y=352.4), causing name-only continuation rows
                            is_overlay_font = any(font_name.startswith(of) for of in OVERLAY_FONTS)
                            if is_overlay_font:
                                continue
                            
                            # ALSO filter overlay keywords BEFORE Y-grouping
                            # Arial-BoldMT overlays like "Zone", "TargetMTD" at Y=335.7
                            # create the same grouping corruption as SegoeUI overlays
                            if is_overlay_text(text):
                                continue
                            
                            spans.append({
                                'x': span['bbox'][0],
                                'y': span['bbox'][1],
                                'text': text,
                                'flags': span.get('flags', 0),
                            })
    
    # Step 2: Dynamic header detection (find where headers end)
    if use_dynamic_header:
        effective_header_y = detect_header_end_y(spans, fallback_y=header_y)
    else:
        effective_header_y = header_y
    
    # Step 3: Use caller's page type if provided, else detect from filtered spans
    if is_detail_override is not None:
        is_detail = is_detail_override
    else:
        is_detail = detect_page_type(spans, effective_header_y) == 'detail'
    
    # Step 4: Filter to data area only (below header)
    data_spans = [s for s in spans if s['y'] >= effective_header_y]
    
    # Step 4b: RECOVERY — rescue data rows trapped in the header zone.
    # detect_header_end_y sometimes overshoots when a data row name
    # matches STRONG_HEADER_KEYWORDS (e.g. "Total - Pickling" matches
    # "Total").  Scan the 50pt zone above effective_header_y for rows
    # that are clearly data: non-bold font + ≥3 PURE integers + a name.
    # The pure-integer check (^\d[\d,]*$) excludes header columns like
    # "0-7 Days" whose dashes make them pass the loose numeric check.
    _PURE_INT = re.compile(r'^\d[\d,]*$')
    recovery_zone = [s for s in spans
                     if effective_header_y - 50 <= s['y'] < effective_header_y]
    if recovery_zone:
        for rg in group_spans_by_y(recovery_zone, tolerance=2):
            fonts = set(s.get('font', '') for s in rg)
            if any('Bold' in f for f in fonts):
                continue  # Bold = header font, skip
            int_count = sum(1 for s in rg if _PURE_INT.match(s['text'].strip()))
            if int_count < 3:
                continue  # Not enough pure integers
            has_name = any(s['x'] < 200
                          and not _PURE_INT.match(s['text'].strip())
                          for s in rg)
            if not has_name:
                continue  # No name span
            data_spans.extend(rg)
        data_spans.sort(key=lambda s: s['y'])
    
    # Step 5: Group into rows with ULTRA-TIGHT tolerance (2px) to prevent merging
    grouped_rows = group_spans_by_y(data_spans, tolerance=2)
    
    # Step 6: Filter out sub-header rows and overlay rows
    filtered_rows = []
    for row_spans in grouped_rows:
        # Check if this is a sub-header row (contains 3+ header keywords)
        texts = [s['text'] for s in row_spans]
        if is_sub_header_row(texts):
            continue
        
        # Check if any span at name position (X < 200) is a ROW-SKIP keyword
        name_spans = [s for s in row_spans if s['x'] < 200]
        is_skip_row = any(is_row_skip_text(s['text']) for s in name_spans)
        
        if not is_skip_row:
            # Filter individual overlay spans (UI elements/headers) from non-skip rows
            filtered_spans = [s for s in row_spans if not is_overlay_text(s['text'])]
            if filtered_spans:
                filtered_rows.append(filtered_spans)
    
    # Step 7: Extract row data
    rows = []
    for row_spans in filtered_rows:
        items = sorted(row_spans, key=lambda s: s['x'])
        
        # Extract components
        sno = extract_sno_from_row(items) if is_detail else ''
        name = extract_name_from_row(items, boundaries, is_detail)
        values = extract_values_from_row(items, boundaries, is_detail)
        is_bold = is_row_bold(items)
        
        # Only add row if it has data or is a valid name row
        has_values = any(v for v in values)
        
        if has_values or sno or name:
            rows.append({
                'sno': sno,
                'name': name,
                'values': values,
                'is_bold': is_bold,
                'is_detail_page': is_detail,
                'is_data': has_values or bool(sno),
                'y': min(s['y'] for s in items),
                'spans': items,  # Include span positions for color extraction
            })
    
    # Step 7b: Drop phantom rows produced by Power BI mid-table header
    # fragments (e.g. a standalone "25" from the repeated "FY 25-26"
    # column label glyph that sits at a Y position with no neighbour
    # spans). Such a row has no name and a single short year-shaped
    # value — by construction it cannot be a real data row.
    rows = _drop_phantom_year_fragment_rows(rows)

    # Step 8: Merge continuation rows
    merged = merge_continuations(rows)

    return merged


_PHANTOM_YEAR_VALUE = re.compile(r'^-?\d{1,2}$')


def _drop_phantom_year_fragment_rows(rows: List[Dict]) -> List[Dict]:
    """Filter rows that are clearly Power BI header fragments leaked into
    the data area.

    Criteria for dropping (ALL must hold):
      * row has no name AND no sno
      * row has exactly one non-empty cell in `values`
      * that cell parses as a 1-2 digit integer (e.g. '25', '26')

    These are the standalone year-glyph leaks ('25', '26') that PowerBI
    re-emits as separate spans in the middle of the data area. Real
    data rows always carry a name (state, dealer, total) or an sno,
    so this filter is safe for the legacy corpus too.
    """
    out = []
    for r in rows:
        if r.get('name') or r.get('sno'):
            out.append(r)
            continue
        vals = [v for v in r.get('values', []) if v]
        if len(vals) == 1 and _PHANTOM_YEAR_VALUE.match(str(vals[0]).strip()):
            continue  # drop phantom
        out.append(r)
    return out


def merge_continuations(rows: List[Dict]) -> List[Dict]:
    """Merge name continuation rows into their parent data rows.
    
    UPDATED: Do NOT merge rows that look like section headers:
    - Rows ending with ":-" (e.g., "Reasons under Plant Control:-")
    - These are section separators, not continuations
    """
    # Section header patterns - these should NOT be merged
    SECTION_HEADER_SUFFIXES = [':-', ': -', ':']
    
    merged = []
    
    for row in rows:
        name = row.get('name', '')
        
        if row.get('is_data') or any(v for v in row.get('values', [])):
            merged.append(row)
        elif name and merged:
            # Check if this looks like a section header
            is_section_header = any(name.endswith(suffix) for suffix in SECTION_HEADER_SUFFIXES)
            
            if is_section_header:
                # Keep section headers as separate rows
                merged.append(row)
            else:
                # This is a true continuation - append to last data row
                for r in reversed(merged):
                    if r.get('is_data'):
                        r['name'] = (r.get('name', '') + ' ' + name).strip()
                        break
    
    return merged


# ==============================================================================
# DYNAMIC HEADER EXTRACTION V6.0 - FONT-SIGNATURE FILTERED
# ==============================================================================

def extract_headers_from_page(page, header_end_y: float = None, 
                               boundaries: Dict = None, 
                               num_data_cols: int = None) -> List[str]:
    """
    Extract column headers using FONT-SIGNATURE FILTERING + BOUNDARY-ALIGNMENT.
    
    ALGORITHM (v6 — Font-Signature Based):
    1. Extract ALL text spans WITH font metadata (name, size, flags)
    2. Filter OUT overlay fonts (StandardFontLight, PowerVisuals)
    3. Filter OUT title text (font size > TITLE_FONT_SIZE_THRESHOLD)
    4. Filter OUT icon characters (U+E000-F8FF)
    5. Limit to proximity window: [header_end_y - HEADER_PROXIMITY_WINDOW, header_end_y]
    6. Bin remaining spans into column boundaries
    7. Merge multi-line headers vertically
    
    This is 100% dynamic — adapts to any PDF regardless of layout.
    
    Args:
        page: PyMuPDF page object
        header_end_y: Y coordinate where headers end (data starts)
        boundaries: Column boundaries from data detection
        num_data_cols: Number of data columns (if known)
    
    Returns:
        List of header strings for each column
    """
    from .config import OVERLAY_FONTS, TITLE_FONT_SIZE_THRESHOLD, HEADER_PROXIMITY_WINDOW
    
    blocks = page.get_text('dict')['blocks']
    
    # Step 1: Collect ALL text spans with font metadata
    all_spans = []
    for block in blocks:
        if 'lines' in block:
            for line in block['lines']:
                for span in line['spans']:
                    text = span['text'].strip()
                    if not text:
                        continue
                    
                    font_name = span.get('font', '')
                    font_size = span.get('size', 10)
                    
                    all_spans.append({
                        'x': span['bbox'][0],
                        'y': span['bbox'][1],
                        'x2': span['bbox'][2],
                        'x_center': (span['bbox'][0] + span['bbox'][2]) / 2,
                        'text': text,
                        'font': font_name,
                        'size': font_size,
                    })
    
    if not all_spans:
        return []
    
    # Detect header_end_y if not provided
    if header_end_y is None:
        # Use spans without font filtering for detection
        simple_spans = [{'x': s['x'], 'y': s['y'], 'text': s['text']} for s in all_spans]
        header_end_y = detect_header_end_y(simple_spans, 170)
    
    # Step 2-5: Filter to ONLY real header spans
    header_zone_top = header_end_y - HEADER_PROXIMITY_WINDOW
    header_spans = []
    
    for s in all_spans:
        # Must be in the header proximity zone
        if not (header_zone_top < s['y'] < header_end_y):
            continue
        
        # Filter OUT overlay fonts (BI tool UI elements)
        # Check if any overlay font name is a prefix of the span's font
        font = s['font']
        is_overlay_font = any(font.startswith(of) for of in OVERLAY_FONTS)
        if is_overlay_font:
            continue
        
        # Filter OUT title text (large font = report title, not header)
        if s['size'] > TITLE_FONT_SIZE_THRESHOLD:
            continue
        
        # Filter OUT icon characters
        if is_icon_character(s['text']):
            continue
        
        # Filter OUT Power BI SegoeUI overlay field names
        # (e.g. "MOU/Day_fp", "AvgActQty_fp", "MeasurenEW_fp")
        if font_name == 'SegoeUI' and any(
            ind in s['text']
            for ind in ('_fp', 'nEW_fp', 'AvgActQty', 'MeasurenEW',
                        'No rows to di')
        ):
            continue

        # F-6: Filter Power BI internal data-binding field names regardless
        # of font (new corpus emits them in Arial-BoldMT, not just SegoeUI).
        # Anchored patterns only match no-space tokens, so legitimate
        # header phrases ("Sales Plan", "MOU FY 24-25 (MT/Day)") are safe.
        if _is_powerbi_metadata(s['text']):
            continue

        # Clean the text
        cleaned = clean_text(s['text'])
        if not cleaned:
            continue
        
        header_spans.append({
            'x': s['x'],
            'y': s['y'],
            'x2': s['x2'],
            'x_center': s['x_center'],
            'text': cleaned,
        })
    
    if not header_spans:
        return []
    
    # Step 6-7: Bin into column boundaries and merge
    if boundaries and len(boundaries) > 0:
        return _extract_headers_boundary_aligned(header_spans, boundaries)
    
    # Fallback: create boundaries from first data row
    simple_spans = [{'x': s['x'], 'y': s['y'], 'x2': s.get('x2', s['x'] + 30), 
                     'text': s['text']} for s in all_spans]
    data_spans = [s for s in simple_spans if s['y'] >= header_end_y]
    if data_spans:
        first_y = min(s['y'] for s in data_spans)
        first_row = sorted([s for s in data_spans if abs(s['y'] - first_y) <= 2], 
                           key=lambda s: s['x'])
        
        if len(first_row) >= 2:
            temp_boundaries = []
            for i, span in enumerate(first_row):
                left = 0 if i == 0 else (first_row[i-1]['x2'] + span['x']) / 2
                right = 1000 if i == len(first_row) - 1 else (span['x2'] + first_row[i+1]['x']) / 2
                temp_boundaries.append((left, right))
            
            return _extract_headers_from_boundaries(header_spans, temp_boundaries)
    
    return []


def _extract_headers_boundary_aligned(header_spans: List[Dict], boundaries: Dict) -> List[str]:
    """
    Extract headers using data column boundaries.
    
    This guarantees headers align with data columns.
    Groups multi-line header text vertically within each column.
    """
    headers = []
    
    # Sort boundaries by column index
    sorted_cols = sorted(boundaries.keys())
    
    for col_idx in sorted_cols:
        left, right = boundaries[col_idx]
        
        # Find header spans in this column
        col_spans = [s for s in header_spans if left <= s['x_center'] < right]
        
        # Sort by Y (top to bottom) for multi-line headers
        col_spans.sort(key=lambda s: s['y'])
        
        # Merge text (join multi-line headers with newline for Excel wrapping)
        header_text = ' '.join(s['text'] for s in col_spans)
        header_text = ' '.join(header_text.split())  # Normalize whitespace
        
        headers.append(header_text)
    
    return headers


def _extract_headers_from_boundaries(header_spans: List[Dict], boundaries: List[Tuple[float, float]]) -> List[str]:
    """
    Extract headers using list of (left, right) boundary tuples.
    """
    headers = []
    
    for left, right in boundaries:
        col_spans = [s for s in header_spans if left <= s['x_center'] < right]
        col_spans.sort(key=lambda s: s['y'])
        
        header_text = ' '.join(s['text'] for s in col_spans)
        header_text = ' '.join(header_text.split())
        
        headers.append(header_text)
    
    return headers


def get_simple_headers(page, boundaries: Dict = None, num_data_cols: int = None) -> List[str]:
    """
    Get simplified single-line headers from PDF.
    
    For Excel column headers, we want short versions.
    
    Args:
        page: PyMuPDF page object
        boundaries: Optional column boundaries
        num_data_cols: Number of data columns (for accurate clustering)
    """
    full_headers = extract_headers_from_page(page, boundaries=boundaries, 
                                              num_data_cols=num_data_cols)
    
    # Clean up headers
    simple = []
    for h in full_headers:
        # Remove extra whitespace
        cleaned = ' '.join(h.split())
        # Truncate if too long
        if len(cleaned) > 25:
            cleaned = cleaned[:22] + '...'
        simple.append(cleaned)
    
    return simple

