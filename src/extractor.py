"""
PDF Text Extractor Module

Extracts structured table data from PDF pages using position-based text grouping.
Handles multi-line names, overlay filtering, and row continuation merging.
"""

import fitz
from collections import defaultdict
from typing import List, Dict, Any, Optional
import re

from .config import (
    COLUMN_BOUNDARIES,
    SUMMARY_COLUMN_BOUNDARIES,
    DETAIL_COLUMN_BOUNDARIES,
    OVERLAY_KEYWORDS,
    HEADER_Y_THRESHOLD,
    Y_GROUPING_TOLERANCE,
    SHEET_NAME_PATTERNS,
    SUMMARY_PAGE_INDICES,
)

# Import PERFECT algorithm functions
from .perfect_engine import (
    is_icon_character,
    clean_text,
    has_icon_characters,
    is_overlay_text as perfect_is_overlay,
    is_valid_name,
    group_spans_by_y,
    extract_name_from_row,
    extract_values_from_row,
    extract_sno_from_row,
    detect_page_type,
    is_row_bold,
    extract_page_perfect,
    extract_headers_from_page,
    get_simple_headers,
)

# Toggle for algorithm mode
USE_UNIVERSAL_ALGORITHMS = True  # Set to False to use old hardcoded boundaries


# Header-text spans that must NEVER survive into the rendered column headers.
# These are Power BI artifacts that ride alongside real headers in the PDF
# vector layer:
#   * `M\d+` — invisible data-bind slot codes ("M1", "M2", "M3") that Power BI
#              emits next to the visible "Mar 26 / Feb 26 / Jan 26" labels.
#              Filtering them keeps month columns clean.
#   * `\d+\s*LM` — "2 LM", "4 LM" sub-group labels that span multiple data
#              columns ("2 LM" above FEB+JAN). These belong in the GROUP
#              header row, not concatenated onto the column-header text;
#              dropping them from column headers keeps "FEB" / "JAN"
#              intact while the group row continues to carry the layout
#              context.  (If we ever need to surface "2 LM" we'll route it
#              through the group_headers path explicitly — never inline.)
#   * `Power BI` — Power BI Desktop watermark text that appears as a
#              footer/banner span and otherwise leaks into header cells.
_HEADER_NOISE_PATTERNS = (
    re.compile(r'^M\d+$'),
    re.compile(r'^\d+\s*LM$', re.IGNORECASE),
    re.compile(r'Power\s*BI', re.IGNORECASE),
)


def _is_header_noise(text: str) -> bool:
    """True if `text` is a Power BI placeholder or watermark to drop from headers."""
    t = (text or '').strip()
    if not t:
        return False
    return any(p.search(t) for p in _HEADER_NOISE_PATTERNS)


def _dedup_consecutive_strings(items: List[str]) -> List[str]:
    """Drop consecutive identical entries (case-insensitive) from a list of strings."""
    out: List[str] = []
    for t in items:
        if not out or out[-1].strip().lower() != t.strip().lower():
            out.append(t)
    return out


# Regex: matches pure numeric data values that should NOT appear in headers.
# Covers integers (652), decimals (3.14), percentages (38%), negatives (-1.26%).
_PURE_DATA_VALUE_RE = re.compile(
    r'^-?\d[\d,]*\.?\d*%?$'
)


def _is_pure_data_value(text: str) -> bool:
    """True if text is a pure numeric data value (not header text).
    
    Catches: '652', '38%', '0.02', '-1.26%', '1,488' etc.
    Does NOT catch: 'MOU FY 25-26', 'Last 3 Month Avg', 'Target' etc.
    """
    t = text.strip()
    if not t:
        return False
    return bool(_PURE_DATA_VALUE_RE.match(t))


# Regex: matches old-year month labels like "Mar '25", "Feb'25", "Jan '25"
# These appear in PowerBI two-line headers alongside current year labels.
_OLD_YEAR_MONTH_RE = re.compile(
    r"^(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)"
    r"\s*'?\d{2}$",
    re.IGNORECASE
)


def _is_old_year_month_label(text: str, all_texts_in_col: list) -> bool:
    """True if text is an old-year month label that should be dropped.
    
    Only drops it if there's ALSO a current-year label in the same column
    (e.g., 'Mar 26' alongside 'Mar '25').
    The old-year label has an apostrophe before the 2-digit year ('25),
    while the current-year label does NOT have an apostrophe (26).
    """
    t = text.strip()
    if not _OLD_YEAR_MONTH_RE.match(t):
        return False
    # It's a month+year label. Check if it has the apostrophe (old year)
    has_apostrophe = "'" in t
    if not has_apostrophe:
        return False  # This is the current year label, keep it
    
    # Check if there's a matching current-year label in the same column
    # e.g., if we have "Mar '25", look for "Mar 26" (same month, no apostrophe)
    month_prefix = t.split("'")[0].split()[0][:3].lower()
    for other in all_texts_in_col:
        other_s = other.strip()
        if other_s == t:
            continue
        if other_s.lower().startswith(month_prefix) and "'" not in other_s:
            # Found a current-year counterpart — this IS an old-year label
            return True
    return False


class PDFExtractor:
    """
    Extracts structured table data from PDF files.
    
    Uses position-based text grouping to accurately extract tabular data
    from PDF documents, handling multi-line names and filtering overlay text.
    """
    
    def __init__(self, pdf_path: str):
        """
        Initialize the PDF extractor.
        
        Args:
            pdf_path: Path to the PDF file to extract data from
        """
        self.pdf_path = pdf_path
        self.doc = fitz.open(pdf_path)
        
    def __enter__(self):
        return self
        
    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()
        
    def close(self):
        """Close the PDF document."""
        if self.doc:
            self.doc.close()
    
    @property
    def page_count(self) -> int:
        """Return the number of pages in the PDF."""
        return len(self.doc)
    
    @staticmethod
    def is_overlay_text(text: str) -> bool:
        """
        Check if text is an overlay/dropdown UI element.
        
        Uses smart ratio check: keyword must be ≥50% of text length.
        This prevents filtering legitimate data rows like "Target Production (MT/Day)"
        while still filtering true overlay text like "Target" standalone.
        
        Args:
            text: Text string to check
            
        Returns:
            True if text matches any overlay keyword pattern significantly
        """
        if not text:
            return True
        
        # Normalize non-breaking spaces
        normalized = text.replace('\xa0', ' ')
        text_len = len(normalized)
        if text_len == 0:
            return True
        
        # Smart ratio check: keyword must be ≥50% of text length
        for kw in OVERLAY_KEYWORDS:
            if kw in normalized:
                ratio = len(kw) / text_len
                if ratio >= 0.50:
                    return True
        
        return False
    
    @staticmethod
    def is_numeric(text: str) -> bool:
        """
        Check if text represents a numeric value.
        
        Args:
            text: Text string to check
            
        Returns:
            True if text can be parsed as a number
        """
        clean = text.replace(',', '').replace('%', '').replace('-', '').strip()
        if not clean:
            return False
        try:
            float(clean)
            return True
        except ValueError:
            return False
    
    @staticmethod
    def get_column_index(x: float, boundaries: dict = None) -> int:
        """
        Get column index from X coordinate position.
        
        Args:
            x: X coordinate of text position
            boundaries: Column boundaries to use (default: COLUMN_BOUNDARIES)
            
        Returns:
            Column index (0-9) or -1 if not in any column
        """
        if boundaries is None:
            boundaries = COLUMN_BOUNDARIES
        for col_idx, (x_min, x_max) in boundaries.items():
            if x_min <= x < x_max:
                return col_idx
        return -1
    
    @staticmethod
    def is_detail_page(spans: list) -> bool:
        """
        Detect if page is a detail page (has S.No. column).
        
        Detail pages have serial numbers at X ≈ 70-90 followed by buyer names at X > 90.
        Summary pages have buyer names starting at X ≈ 9.
        
        Args:
            spans: List of text spans with x, y, text
            
        Returns:
            True if this is a detail page with S.No. column
        """
        sno_count = 0
        for span in spans:
            if 60 <= span['x'] <= 90:
                text = span['text'].strip()
                if text.isdigit() and len(text) <= 2:
                    sno_count += 1
        return sno_count >= 5  # At least 5 S.No. entries indicates detail page
    
    def extract_page_universal(self, page_num: int, colored_rects: Optional[List[Dict]] = None) -> List[Dict[str, Any]]:
        """
        Extract page data using DYNAMIC COLUMN DETECTION.
        
        This method uses:
        - Dynamic column boundary detection (works for ANY layout)
        - Perfect UNICODE filtering (removes icon characters)
        - Perfect NAME extraction (handles all X positions)
        - Perfect VALUE extraction with detected boundaries
        """
        page = self.doc[page_num]
        
        # Detect page type and collect spans
        blocks = page.get_text('dict')['blocks']
        spans = []
        for block in blocks:
            if 'lines' in block:
                for line in block['lines']:
                    for span in line['spans']:
                        text = span['text'].strip()
                        if text:
                            spans.append({
                                'x': span['bbox'][0],
                                'y': span['bbox'][1],
                                'text': text,
                                'flags': span.get('flags', 0),
                            })
        
        is_detail = detect_page_type(spans, HEADER_Y_THRESHOLD) == 'detail'
        
        # DYNAMIC COLUMN DETECTION - analyze actual X positions on this page
        from .dynamic_columns import detect_dynamic_boundaries
        from .perfect_engine import detect_header_end_y
        
        # Use dynamic header detection instead of hardcoded threshold
        # This is critical for PDFs with compact headers like 3.pdf (header ends at Y=115)
        simple_spans = [{'x': s['x'], 'y': s['y'], 'text': s['text']} for s in spans]
        dynamic_header_y = detect_header_end_y(simple_spans, HEADER_Y_THRESHOLD)
        
        dynamic_boundaries = detect_dynamic_boundaries(spans, dynamic_header_y, is_detail)
        
        # If dynamic detection fails, fall back to calibrated boundaries
        if not dynamic_boundaries or len(dynamic_boundaries) < 3:
            col_boundaries = DETAIL_COLUMN_BOUNDARIES if is_detail else SUMMARY_COLUMN_BOUNDARIES
        else:
            col_boundaries = dynamic_boundaries
        
        # Calculate expected number of value columns from boundaries
        if is_detail:
            expected_value_count = len([k for k in col_boundaries.keys() if k >= 2])
        else:
            expected_value_count = len([k for k in col_boundaries.keys() if k >= 1])
        
        # Use PERFECT extraction algorithm with detected boundaries
        # Pass is_detail to avoid re-detection from filtered spans (which may
        # miss 'Sl_no' filtered as overlay keyword, causing type mismatch)
        extracted_rows = extract_page_perfect(page, col_boundaries, HEADER_Y_THRESHOLD, Y_GROUPING_TOLERANCE,
                                              is_detail_override=is_detail)
        
        # Convert to expected format (without colors first)
        rows = []
        for row_data in extracted_rows:
            # Prepare values array - use ACTUAL detected column count, not hardcoded
            values = row_data['values']
            
            # Pad to expected length if needed
            while len(values) < expected_value_count:
                values.append('')
            # Trim to expected length
            values = values[:expected_value_count]
            
            rows.append({
                'sno': row_data.get('sno', ''),
                'name': row_data.get('name', '').strip(),
                'values': values,
                'colors': [None] * (expected_value_count + 2),  # placeholder
                'is_data': row_data.get('is_data', True),
                'is_detail_page': is_detail,
                'is_bold': row_data.get('is_bold', False),
                'y': row_data.get('y', 0),
                'spans': row_data.get('spans', []),  # keep for pixel sampling
            })
        
        # PIXEL-BASED COLOR EXTRACTION (WYSIWYG, rect-first)
        # 1. Discover the meaningful color palette from the vector layer.
        # 2. Pre-collect every cell-sized colored rect — this is the
        #    deterministic, anti-aliasing-immune source of truth.
        # 3. Render the page once for pixel-sampling fallback.
        # extract_row_colors uses rect lookup as PRIMARY and pixel
        # sampling only as fallback for cells with no covering rect.
        from .pixel_colors import PixelColorExtractor

        palette = PixelColorExtractor.discover_palette(page)
        color_rects = PixelColorExtractor.collect_color_rects(page, palette)
        pixmap = PixelColorExtractor.render_page(page)

        for row in rows:
            row_y = row.get('y', 0)
            if row_y > 0:
                pixel_colors = PixelColorExtractor.extract_row_colors(
                    pixmap, row_y, col_boundaries, palette, color_rects
                )
                row['colors'] = pixel_colors

        del pixmap  # free memory
        
        # POST-PROCESSING: Zero-fill TOTAL rows
        # The PDF text layer sometimes omits zero values for section totals
        # (e.g., "NORTH EAST TOTAL" only has 2 of 8 values in the text layer).
        # Since a total of empty subsections is always 0, fill empty slots.
        # Detect which columns are percentage columns from surrounding rows.
        pct_cols = set()
        for r in rows:
            for i, v in enumerate(r.get('values', [])):
                if isinstance(v, str) and '%' in v:
                    pct_cols.add(i)
        
        for r in rows:
            name = r.get('name', '').upper()
            if 'TOTAL' in name:
                values = r.get('values', [])
                has_any = any(v for v in values)
                if has_any:
                    # Fill empty slots with '0' or '0%' for percentage columns
                    for i in range(len(values)):
                        if not values[i]:
                            values[i] = '0%' if i in pct_cols else '0'
        
        return rows
    
    def extract_page(self, page_num: int, colored_rects: Optional[List[Dict]] = None) -> List[Dict[str, Any]]:
        """
        Extract structured data from a single PDF page.
        
        Args:
            page_num: Page number (0-indexed)
            colored_rects: Optional list of colored rectangles for color mapping
            
        Returns:
            List of row dictionaries with 'sno', 'name', 'values', 'colors', etc.
        """
        # Use universal algorithms if enabled
        if USE_UNIVERSAL_ALGORITHMS:
            return self.extract_page_universal(page_num, colored_rects)
        
        # Original hardcoded method below...
        page = self.doc[page_num]
        blocks = page.get_text('dict')['blocks']
        
        # Collect all text spans with positions and font info (including bold flag)
        spans = []
        for block in blocks:
            if 'lines' in block:
                for line in block['lines']:
                    for span in line['spans']:
                        text = span['text'].strip()
                        if text:
                            spans.append({
                                'x': span['bbox'][0],
                                'y': span['bbox'][1],
                                'text': text,
                                'flags': span.get('flags', 0),  # Flag 16 = bold
                            })
        
        # Filter out overlay text BEFORE Y-grouping to prevent grouping artifacts
        # Overlay text (dropdown menus) can appear between data rows and disrupt grouping
        spans = [s for s in spans if not self.is_overlay_text(s['text'])]
        
        # Detect page type and select appropriate boundaries
        is_detail = self.is_detail_page(spans)
        if is_detail:
            col_boundaries = DETAIL_COLUMN_BOUNDARIES
        else:
            col_boundaries = SUMMARY_COLUMN_BOUNDARIES
        
        # Group spans by Y coordinate using tolerance-based clustering
        # Sort by Y, then group items within Y_GROUPING_TOLERANCE of each other
        sorted_spans = sorted(spans, key=lambda s: s['y'])
        y_groups = defaultdict(list)
        
        if sorted_spans:
            current_group_y = sorted_spans[0]['y']
            for span in sorted_spans:
                # If this span is close to current group, add to same group
                if abs(span['y'] - current_group_y) <= Y_GROUPING_TOLERANCE:
                    y_groups[current_group_y].append(span)
                else:
                    # Start a new group with this span's Y
                    current_group_y = span['y']
                    y_groups[current_group_y].append(span)
        
        # Process each Y group into rows
        rows = []
        for y_key in sorted(y_groups.keys()):
            items = y_groups[y_key]
            
            # Skip header area
            if y_key < HEADER_Y_THRESHOLD:
                texts = [s['text'] for s in items]
                combined = ' '.join(texts)
                if 'SALES REPORT' in combined or 'CCL' in combined:
                    rows.append({
                        'sno': '',
                        'name': combined,
                        'values': [],
                        'colors': [],
                        'is_title': True,
                        'is_detail_page': is_detail
                    })
                continue
            
            # Sort items by X position
            items = sorted(items, key=lambda s: s['x'])
            
            # Filter out overlay text
            has_overlay = any(self.is_overlay_text(s['text']) for s in items)
            if has_overlay:
                items = [s for s in items if not self.is_overlay_text(s['text'])]
                if not items:
                    continue
            
            # Handle detail pages (with S.No.) vs summary pages
            sno = ''
            name = ''
            
            if is_detail:
                # Detail page: S.No. at X 60-90, Name at X > 90
                sno_items = [s for s in items if 60 <= s['x'] <= 90 and s['text'].isdigit()]
                name_items = [s for s in items if 90 < s['x'] < col_boundaries[2][0]]
                data_items = [s for s in items if s['x'] >= col_boundaries[2][0]]
                
                if sno_items:
                    sno = sno_items[0]['text']
                
                name = ' '.join(
                    s['text'] for s in name_items 
                    if not self.is_overlay_text(s['text'])
                )
            else:
                # Summary page: No S.No., Name at X < 125
                name_items = [s for s in items if s['x'] < col_boundaries[0][1]]
                data_items = [s for s in items if s['x'] >= col_boundaries[0][1]]
                
                name = ' '.join(
                    s['text'] for s in name_items 
                    if not self.is_overlay_text(s['text'])
                )
            
            numeric_data = [s for s in data_items if self.is_numeric(s['text'])]
            
            if numeric_data or (is_detail and sno):
                # This is a data row
                values = [''] * 9
                colors = [None] * 10
                
                # Extract values using appropriate boundaries
                for span in numeric_data:
                    col = self.get_column_index(span['x'], col_boundaries)
                    # For detail pages, columns 2-9 map to values[0-7] (no Target column)
                    # For summary pages, columns 1-9 map to values[0-8]
                    if is_detail:
                        if 2 <= col <= 9:
                            values[col - 2] = span['text']
                    else:
                        if 1 <= col <= 9:
                            values[col - 1] = span['text']
                
                # Extract colors
                if colored_rects:
                    from .color_handler import ColorHandler
                    y_positions = [s['y'] for s in items]
                    colors = ColorHandler.find_row_colors(colored_rects, y_positions, col_boundaries)
                
                # Detect if row is bold (any item has bold flag)
                is_bold = any((s.get('flags', 0) & 16) > 0 for s in items)
                
                rows.append({
                    'sno': sno,
                    'name': name.strip(),
                    'values': values,
                    'colors': colors,
                    'is_data': True,
                    'is_detail_page': is_detail,
                    'is_bold': is_bold,
                    'y': y_key
                })
            elif name_items if not is_detail else (name_items or sno_items):
                # This is a name continuation row
                if name and rows:
                    rows.append({
                        'sno': '',
                        'name': name.strip(),
                        'values': [],
                        'colors': [],
                        'is_continuation': True,
                        'is_detail_page': is_detail,
                        'y': y_key
                    })
        
        # Merge continuation rows with their parent data rows
        return self._merge_continuations(rows)
    
    def _merge_continuations(self, rows: List[Dict]) -> List[Dict]:
        """
        Merge continuation rows into their parent data rows.
        
        Args:
            rows: List of extracted rows including continuations
            
        Returns:
            List of merged rows without continuations
        """
        merged = []
        for row in rows:
            if row.get('is_title'):
                merged.append(row)
            elif row.get('is_continuation'):
                # Find last data row and append name
                for r in reversed(merged):
                    if r.get('is_data'):
                        existing = r.get('name', '')
                        r['name'] = (existing + ' ' + row['name']).strip()
                        break
            elif row.get('is_data'):
                row['name'] = row.get('name', '').strip()
                merged.append(row)
        return merged
    
    def get_sheet_name(self, page_num: int) -> str:
        """
        Extract appropriate sheet name from page content.
        
        Args:
            page_num: Page number (0-indexed)
            
        Returns:
            Sheet name based on page content
        """
        page = self.doc[page_num]
        text = page.get_text()
        lines = text.split('\n')
        
        for line in lines[:5]:
            for pattern, (summary_name, west_name) in SHEET_NAME_PATTERNS.items():
                if re.search(pattern, line, re.IGNORECASE):
                    return west_name if 'West' in line else summary_name
        
        return f'Page_{page_num + 1}'
    
    def get_page(self, page_num: int):
        """
        Get a page object for color extraction.
        
        Args:
            page_num: Page number (0-indexed)
            
        Returns:
            PyMuPDF page object
        """
        return self.doc[page_num]
    
    def get_headers(self, page_num: int, num_data_cols: int = None) -> List[str]:
        """
        Extract column headers from PDF page (backward-compatible).
        Returns just the column header strings.
        """
        layers = self.get_header_layers(page_num, num_data_cols)
        return layers.get('column_headers', [])
    
    def get_header_layers(self, page_num: int, num_data_cols: int = None) -> Dict:
        """
        Extract ALL header layers from PDF page using font-signature + Y-gap analysis.
        
        Separates:
        - Title: "SALES REPORT - CCL - Sabrang as on 2/2/2026 Summary"
        - Group headers: "January" / "Feb" / "Dispatch upto: 02.02.26"
        - Column headers: "Buyer" / "Target" / "MOU FY 24-25 (MT/Day)"
        
        Returns:
            Dict with 'title', 'group_headers', 'column_headers' keys
        """
        page = self.doc[page_num]
        blocks = page.get_text('dict')['blocks']
        
        # Collect ALL spans with font metadata
        all_spans = []
        for block in blocks:
            if 'lines' in block:
                for line in block['lines']:
                    for span in line['spans']:
                        text = span['text'].strip()
                        if text:
                            all_spans.append({
                                'x': span['bbox'][0],
                                'y': span['bbox'][1],
                                'x2': span['bbox'][2],  # Include right edge for boundary detection
                                'text': text,
                                'font': span.get('font', ''),
                                'size': span.get('size', 0),
                            })
        
        # Detect page type and boundaries
        simple_spans = [{'x': s['x'], 'y': s['y'], 'text': s['text']} for s in all_spans]
        is_detail = detect_page_type(simple_spans, HEADER_Y_THRESHOLD) == 'detail'
        
        from .dynamic_columns import detect_dynamic_boundaries
        boundaries = detect_dynamic_boundaries(simple_spans, HEADER_Y_THRESHOLD, is_detail)
        
        # Find data start Y (first data row Y position)
        from .perfect_engine import detect_header_end_y
        data_start_y = detect_header_end_y(simple_spans, HEADER_Y_THRESHOLD)
        
        # === LAYER EXTRACTION ===
        # Collect pre-data spans, excluding known noise fonts and
        # Power BI overlay artifacts (SegoeUI field-name spans like
        # "MOU/Day_fp", "AvgActQty_fp" that pollute header layers).
        from .perfect_engine import _is_powerbi_metadata
        noise_fonts = {'PowerVisuals', 'FabricMDL2Assets'}
        pre_data = []
        for s in all_spans:
            if s['y'] < data_start_y and s['font'] not in noise_fonts:
                if is_icon_character(s['text']):
                    continue
                # Filter Power BI overlay field names (SegoeUI spans
                # with _fp suffix or known overlay markers)
                if s['font'] == 'SegoeUI' and any(
                    ind in s['text']
                    for ind in ('_fp', 'nEW_fp', 'AvgActQty', 'MeasurenEW',
                                'No rows to di')
                ):
                    continue
                # F-6: Filter Power BI internal data-binding field names
                # regardless of font (new corpus emits them in Arial-BoldMT).
                if _is_powerbi_metadata(s['text']):
                    continue
                pre_data.append(s)
        
        pre_data.sort(key=lambda s: s['y'])
        
        # Group into Y-layers (gap > 12pt = new layer)
        layers = []
        cur_layer = []
        last_y = -100
        for s in pre_data:
            if s['y'] - last_y > 12:
                if cur_layer:
                    layers.append(cur_layer)
                cur_layer = []
            cur_layer.append(s)
            last_y = s['y']
        if cur_layer:
            layers.append(cur_layer)
        
        # === CLASSIFY LAYERS ===
        title = ""
        subtitle = ""
        group_headers = []
        column_headers = []
        
        title_layer = None
        filter_ui_layers = []
        content_layers = []
        
        from .config import TITLE_FONT_SIZE_THRESHOLD
        
        for layer in layers:
            avg_y = sum(s['y'] for s in layer) / len(layer)
            fonts = set(s['font'] for s in layer)
            avg_size = sum(s['size'] for s in layer) / len(layer)
            
            # Filter UI: StandardFontLight (dropdown/filter controls)
            if 'StandardFontLight' in fonts and len(fonts) <= 2:
                filter_ui_layers.append(layer)
                continue
            
            # Title detection: use position + font characteristics + text content.
            # Title is typically the FIRST non-UI layer in top 100pt with:
            # - Calibri-Bold font (common title font), OR
            # - StandardFont (some PDFs use this), OR
            # - Font size > 15pt (larger than typical headers), OR
            # - A regex match on the layer's combined text against known
            #   report-title patterns (covers AFD-style titles whose font
            #   is plain Arial 12-14pt and would otherwise fall through
            #   into the column-header layer).
            layer_text = ' '.join(s['text'] for s in layer)
            matches_title_pattern = bool(re.search(
                r'(Trend Summary Report|Report\s+for\b|'
                r'Production\s+(Trend|Yield\s+Loss)|'
                r'Sales\s+Report|Report\s*-\s*\d+\.\d+)',
                layer_text, re.IGNORECASE,
            ))
            is_title_candidate = (
                not title and  # Only set title once
                avg_y < 100 and  # Must be near top of page
                (
                    'Calibri-Bold' in fonts or
                    'StandardFont' in fonts or  # Some PDFs use this for titles
                    avg_size > 15 or
                    matches_title_pattern
                )
            )

            if is_title_candidate:
                title_texts = [s['text'] for s in sorted(layer, key=lambda s: s['x'])]
                title = ' '.join(title_texts)
                # Clean Power BI dot-leader artifacts (e.g.
                # ". . Production Trend" → "Production Trend")
                title = re.sub(r'(?:\. ?){2,}', '', title).strip()
                title_layer = layer
                continue

            # Drop entire layers that are pure Power BI watermarks / footers.
            # "Power BI Desktop" appears as a single-span footer near the
            # bottom of every Power BI export and otherwise leaks into
            # column header cells when its Y happens to fall in the
            # pre-data Y window.
            if all(_is_header_noise(s['text']) for s in layer):
                continue

            # Everything else is content (group headers or column headers)
            content_layers.append((avg_y, layer))
        
        # The last content layer(s) closest to data = column headers
        # Content layer(s) before that = group headers
        if content_layers:
            content_layers.sort(key=lambda x: x[0])  # sort by Y
            
            # Find the boundary: layers within 150pt of data_start_y = column headers
            # (Multi-line headers can span ~100pt vertically)
            # Also use font as a discriminator: Arial-BoldMT = column headers
            # Layers further above (>150pt) = group headers
            col_header_layers = []
            group_header_layers = []
            
            for avg_y, layer in content_layers:
                dist_to_data = data_start_y - avg_y
                fonts = set(s['font'] for s in layer)
                
                # Column headers: close to data (<150pt) with Arial-BoldMT font
                if dist_to_data < 150 and 'Arial-BoldMT' in fonts:
                    col_header_layers.append((avg_y, layer))
                elif dist_to_data < 70:  # Fallback for other fonts very close to data
                    # Guard against leaked data rows: if more than half the
                    # layer's spans are pure numeric values, it's a data row
                    # that slipped into the header zone (e.g. "Total - Pickling
                    # 1999 6 6 6 6 4 6" at Y=231 when data_start_y=259).
                    layer_texts = [s['text'] for s in layer]
                    numeric_count = sum(1 for t in layer_texts if _is_pure_data_value(t))
                    if numeric_count > len(layer_texts) / 2:
                        pass  # Skip — this is a leaked data row, not a header
                    else:
                        col_header_layers.append((avg_y, layer))
                else:
                    group_header_layers.append(layer)
            
            # FIX 1b: Detect leaked data rows among column-header layers.
            # When multiple layers are classified as column headers, a layer
            # that is VERY close to the data boundary (within 20pt) AND has a
            # large Y-gap from the nearest other header layer (>20pt) is
            # almost certainly a data row that leaked into the header zone.
            # E.g., 3.pdf Zone page: real headers at Y≈62-89, leaked "EAST"
            # row at Y=117, data_start_y=133 → EAST layer (dist=16pt) is
            # 28pt away from the header cluster and should be excluded.
            if len(col_header_layers) > 1:
                col_header_layers_sorted = sorted(col_header_layers, key=lambda t: t[0])
                main_cluster_max_y = col_header_layers_sorted[-2][0]
                
                cleaned = []
                for avg_y, layer in col_header_layers:
                    dist_to_data = data_start_y - avg_y
                    gap_from_cluster = avg_y - main_cluster_max_y
                    # FIX 1b: Remove leaked data rows near the boundary
                    if dist_to_data < 20 and gap_from_cluster > 20:
                        continue
                    cleaned.append((avg_y, layer))
                col_header_layers = cleaned
            else:
                col_header_layers = [(y, l) for y, l in col_header_layers]
            
            # FIX 2: Separate group headers from column headers.
            # When col_header_layers contain a mix of group-like and column-like
            # layers with a large consecutive Y-gap (>30pt), split them.
            # Only split when the column block after the gap is a SINGLE layer
            # (simple headers like data.pdf). Multi-layer blocks (like 4.2.pdf)
            # are multi-line column headers that should stay together.
            if len(col_header_layers) > 1:
                col_header_layers_sorted = sorted(col_header_layers, key=lambda t: t[0])

                max_gap = 0
                max_gap_idx = -1
                for j in range(1, len(col_header_layers_sorted)):
                    gap = col_header_layers_sorted[j][0] - col_header_layers_sorted[j-1][0]
                    if gap > max_gap:
                        max_gap = gap
                        max_gap_idx = j

                col_block_layers = len(col_header_layers_sorted) - max_gap_idx

                if max_gap > 30 and max_gap_idx > 0 and col_block_layers == 1:
                    for avg_y, layer in col_header_layers_sorted[:max_gap_idx]:
                        group_header_layers.append(layer)
                    col_header_layers = [layer for _, layer in col_header_layers_sorted[max_gap_idx:]]
                else:
                    col_header_layers = [layer for _, layer in col_header_layers]
            else:
                col_header_layers = [layer for _, layer in col_header_layers]

            # FIX 2b (F-6 round-3): "Largest-layer anchor" rule.
            # Power BI Trend reports place GROUP headers (Mar-26 / Feb-26 /
            # FY26 Q4 / FY-26 / etc.) in Arial-BoldMT — same font as the
            # column-header row below them — so the dist-to-data + font check
            # above admits all of them as column headers. Result: group +
            # column header text concatenates into one XLSX cell, e.g.
            # "Mar-26 3 to 8." instead of "Mar-26" (group row) over "3 to 8."
            # (column row).
            #
            # Heuristic: the COLUMN-header layer has ≈ one span per data
            # column, so its span count is much larger than any group-header
            # layer above it. Find the layer with the most spans; layers
            # ABOVE it (smaller avg_y) with ≤ 1/3 of that count are GROUP
            # headers, not column headers.
            #
            # Legacy 4.2.pdf and 4.pdf have multi-row column headers where
            # the TOP layer carries the most spans (9, 11) and rows below
            # have continuations (5/1, 6/1). The top is its own max, so no
            # upper layers exist to move — legacy is unchanged.
            f6_2b_fired_layers = []  # initialised here so it's always in scope
            if len(col_header_layers) > 1:
                indexed = [(sum(s['y'] for s in l) / len(l), l)
                          for l in col_header_layers]
                indexed.sort(key=lambda t: t[0])
                max_count_idx = max(range(len(indexed)),
                                   key=lambda i: len(indexed[i][1]))
                max_count = len(indexed[max_count_idx][1])
                upper = indexed[:max_count_idx]
                # Only fire when the column-header layer is DRAMATICALLY
                # larger than any upper layer. Thresholds chosen so that:
                #   * File 2 dealer-wise page 1: max=43, upper=8 → fires
                #   * Legacy data.pdf GL-Narrow:  max=24, upper=4 → does NOT
                #     fire (24 < 30 abs threshold). Preserves legacy
                #     bit-identical guarantee.
                # Thresholds chosen empirically:
                #   * max >= 30 absolute: rules out data.pdf GL-Narrow
                #     (max=24, upper=4) which has a polluted but legacy
                #     bit-identical output the contract requires us to
                #     preserve.
                #   * ratio >= 3: enough signal to confirm the largest
                #     layer is the column-header row, not a continuation.
                #
                # X-overlap discriminator: only upper layers that OVERLAP
                # the largest layer's X-range are group headers. Upper
                # layers whose spans are at X-positions NOT covered by
                # the largest layer are column-header continuations for
                # those untouched columns (e.g. File 2 page 1 L2 has
                # 'FY26 Q3, FY-26, FY-25, FY-24' at x=2307-2971; L3
                # ends at x=2262. L2 covers the rightmost data columns
                # that L3 doesn't reach, so it's a column-header
                # extension, not a group header.).
                if (upper
                        and max_count >= 30
                        and max_count >= 3 * max(len(l) for _, l in upper)):
                    max_layer = indexed[max_count_idx][1]
                    lx_min = min(s['x'] for s in max_layer)
                    lx_max = max(s.get('x2', s['x'] + 30) for s in max_layer)
                    new_upper_groups = []
                    keep_in_col = []
                    for upper_y, upper_layer in upper:
                        ux_min = min(s['x'] for s in upper_layer)
                        ux_max = max(s.get('x2', s['x'] + 30) for s in upper_layer)
                        overlap = max(0, min(lx_max, ux_max) - max(lx_min, ux_min))
                        upper_w = ux_max - ux_min
                        overlap_frac = (overlap / upper_w) if upper_w > 0 else 0
                        if overlap_frac >= 0.5:
                            new_upper_groups.append(upper_layer)
                        else:
                            keep_in_col.append(upper_layer)
                    if new_upper_groups:
                        for l in new_upper_groups:
                            group_header_layers.append(l)
                            f6_2b_fired_layers.append(l)
                        col_header_layers = keep_in_col + [l for _, l in indexed[max_count_idx:]]
            
            # FIX 4: Extract subtitle from group header layers.
            # A subtitle is a small layer (≤2 spans) with a UNIQUE font that
            # differs from the majority font in the remaining group layers.
            # E.g., 1.pdf: "Report - 4.01" in SegoeUI-Bold (1 span) vs
            # "January"/"Feb" in SegoeUI-Semibold (4+ spans).
            subtitle = ''
            if len(group_header_layers) >= 2:
                # Collect all fonts across group layers
                layer_info = []
                for layer in group_header_layers:
                    fonts = set(s['font'] for s in layer)
                    layer_info.append((len(layer), fonts, layer))
                
                # Find the majority font (from layers with >2 spans)
                majority_fonts = set()
                for span_count, fonts, _ in layer_info:
                    if span_count > 2:
                        majority_fonts |= fonts
                
                if majority_fonts:
                    new_group = []
                    for span_count, fonts, layer in layer_info:
                        # Subtitle: ≤2 spans AND no font overlap with majority
                        if span_count <= 2 and not (fonts & majority_fonts):
                            # Extract subtitle text
                            subtitle_parts = [s['text'] for s in sorted(layer, key=lambda s: s['x'])]
                            subtitle = ' '.join(subtitle_parts)
                        else:
                            new_group.append(layer)
                    group_header_layers = new_group
            
            # Extract group header text into column positions
            if group_header_layers:
                group_spans = []
                for layer in group_header_layers:
                    group_spans.extend(layer)
                # Don't filter by overlay keywords here — these ARE headers.
                # Group headers span MERGED regions ("Dispatch upto: 02.02.26"
                # covers ~3 data cols), so we let the function derive
                # boundaries from the first row of group spans.
                #
                # Pre-merge: when group has multiple Y-layers (e.g., 
                # "Dispatch upto:" at Y=231 and "02.02.26" at Y=253),
                # merge vertically-adjacent spans into single spans so
                # boundary detection works correctly.
                if len(group_header_layers) > 1:
                    # Sort spans by X, then group by X proximity
                    group_spans.sort(key=lambda s: (s['x'], s['y']))
                    merged = []
                    used = set()
                    for i, span in enumerate(group_spans):
                        if i in used:
                            continue
                        sx = span['x']
                        # Collect all spans at similar X (within 30pt) and
                        # different Y (within 40pt) — these are vertically
                        # stacked parts of the same column header.
                        group = [(span['y'], span['text'])]
                        for j, other in enumerate(group_spans):
                            if j <= i or j in used:
                                continue
                            if abs(other['x'] - sx) < 30 and abs(other['y'] - span['y']) < 40:
                                group.append((other['y'], other['text']))
                                used.add(j)
                        used.add(i)
                        # Sort by Y (top-to-bottom) so "YTD" (Y=150) comes
                        # before "Avg." (Y=177) → "YTD Avg.", not "Avg. YTD"
                        group.sort(key=lambda t: t[0])
                        text = ' '.join(t for _, t in group)
                        merged.append({**span, 'text': text})
                    # Normalize Y so boundary derivation treats all as one row
                    if merged:
                        min_y = min(s['y'] for s in merged)
                        merged = [{**s, 'y': min_y} for s in merged]
                    group_spans = merged
                
                # F-6 2b: if our largest-layer rule moved layers here,
                # bin the group spans into the DATA column boundaries
                # (so e.g. "Mar-26" lands at the data column whose data
                # falls under "Mar-26", not at a sequentially-packed
                # group-bucket position). Legacy data.pdf doesn't trigger
                # this — its group_header_layers come from the legacy
                # SegoeUI-Semibold + dist>150 branch and go through
                # the legacy _spans_to_columns path below.
                if f6_2b_fired_layers and any(l in f6_2b_fired_layers
                                             for l in group_header_layers):
                    f6_group_headers = [''] * (max(boundaries.keys()) + 1)
                    for layer in group_header_layers:
                        if layer not in f6_2b_fired_layers:
                            continue
                        for s in layer:
                            x_center = (s['x'] + s.get('x2', s['x'] + 30)) / 2
                            for col_idx, (left, right) in boundaries.items():
                                if left <= x_center < right:
                                    if f6_group_headers[col_idx]:
                                        f6_group_headers[col_idx] += ' ' + s['text']
                                    else:
                                        f6_group_headers[col_idx] = s['text']
                                    break
                    # If any other group layers exist (e.g. SegoeUI-Semibold
                    # legacy groups also in this list), run the legacy
                    # function and merge non-empty cells.
                    legacy_layers = [l for l in group_header_layers
                                     if l not in f6_2b_fired_layers]
                    if legacy_layers:
                        legacy_spans = [s for l in legacy_layers for s in l]
                        legacy_headers = self._spans_to_columns(
                            legacy_spans, boundaries, is_detail, anchor='group'
                        )
                        for i, h in enumerate(legacy_headers):
                            if i < len(f6_group_headers) and h and not f6_group_headers[i]:
                                f6_group_headers[i] = h
                    group_headers = f6_group_headers
                else:
                    group_headers = self._spans_to_columns(
                        group_spans, boundaries, is_detail, anchor='group'
                    )

            # Extract column header text into column positions
            if col_header_layers:
                col_spans = []
                for layer in col_header_layers:
                    col_spans.extend(layer)
                # Don't filter by overlay keywords — 'Sales Plan', 'Order Booking' etc.
                # are legitimate header text.  Column headers are 1:1 with
                # data columns, so we MUST use the original data boundaries
                # — deriving from the first header row collapses everything
                # into the wider group-header buckets and produces
                # "Dispatch upto: 02.02.26 Dispatch (% Dispatch of …" in
                # one cell.
                column_headers = self._spans_to_columns(
                    col_spans, boundaries, is_detail, anchor='column'
                )
        
        # Fallback: if column headers are empty/bad, use simple headers
        overlay_indicators = ['_fp', 'MeasurenEW', 'No rows', 'nEW_fp', 'AvgActQty']
        has_overlay = any(any(ind in h for ind in overlay_indicators) for h in column_headers if h)
        has_content = any(len(h) > 3 for h in column_headers if h)
        
        if has_overlay or not has_content:
            column_headers = get_simple_headers(page, boundaries=boundaries, num_data_cols=num_data_cols)
            # Try to clean "January" prefix from simple headers
            # (won't separate but at least cleans)
        
        # Pad to expected column count
        expected = len(boundaries) if boundaries else 10
        while len(column_headers) < expected:
            column_headers.append('')
        while len(group_headers) < expected:
            group_headers.append('')
        
        return {
            'title': title,
            'subtitle': subtitle,
            'group_headers': group_headers[:expected],
            'column_headers': column_headers[:expected],
        }
    
    def _spans_to_columns(self, spans: list, boundaries: dict,
                          is_detail: bool, anchor: str = 'group') -> list:
        """
        Map text spans to column positions.

        Two anchoring modes:

          * anchor='group' (default, legacy behavior):
              Group headers span MERGED regions ("Dispatch upto: 02.02.26"
              covers several data cols).  We derive boundaries from the
              first row of spans so each merged group lands in one bucket.

          * anchor='column':
              Column headers are 1:1 with data columns.  We MUST use the
              original data `boundaries` and skip first-row derivation —
              otherwise a 3-span first row produces 3 wide buckets and
              every subsequent header line collapses into them, producing
              concatenated cells like "Dispatch upto: 02.02.26 Dispatch
              (% Dispatch of …" in one column.
        """
        if not spans:
            return []

        # Drop Power BI placeholder labels and watermark spans BEFORE bucketing
        # so they never appear in any header cell.  This is the chokepoint for
        # all legacy header-text bucketing — both group and column anchors —
        # so a single filter here covers every Sales Report PDF and every
        # PowerBI_Combined_*.pdf "Production Trend" page.
        spans = [s for s in spans if not _is_header_noise(s.get('text', ''))]
        if not spans:
            return []

        if not boundaries:
            return [s['text'] for s in sorted(spans, key=lambda s: s['x'])]

        # Group spans by Y to find the first row
        y_values = sorted(set(s['y'] for s in spans))

        if anchor == 'group' and y_values:
            first_y = y_values[0]
            # Get spans from the first row (tolerance of 3pt for same line)
            first_row = sorted([s for s in spans if abs(s['y'] - first_y) < 3],
                               key=lambda s: s['x'])

            # If first row has enough spans, derive boundaries from it
            if len(first_row) >= 2:
                header_boundaries = {}
                for i, span in enumerate(first_row):
                    # Estimate span width (use 30pt if x2 not available)
                    x2 = span.get('x2', span['x'] + 30)

                    if i == 0:
                        left = 0
                    else:
                        prev_x2 = first_row[i-1].get('x2', first_row[i-1]['x'] + 30)
                        left = (prev_x2 + span['x']) / 2

                    if i == len(first_row) - 1:
                        right = 1500  # Large enough for page width
                    else:
                        next_x = first_row[i+1]['x']
                        right = (x2 + next_x) / 2

                    header_boundaries[i] = (left, right)

                # Use header-derived boundaries instead of data boundaries
                boundaries = header_boundaries
        # anchor == 'column' → keep the data `boundaries` as passed in.
        
        # Map spans to boundaries using x_center, BUT keep them ordered by Y
        # so multi-line headers like "MOU FY 25-26\n(MT/Day)" stay in
        # natural top-to-bottom reading order.
        col_texts: Dict[int, List[Tuple[float, str]]] = {
            i: [] for i in boundaries.keys()
        }
        for s in spans:
            x = s['x']
            x2 = s.get('x2', x + 30)
            x_center = (x + x2) / 2

            # FIX 1: Skip pure numeric data values that leaked into the
            # header zone (e.g., '652', '38%' from 3.pdf Zone page where
            # the first data row sits at nearly the same Y as headers).
            if _is_pure_data_value(s.get('text', '')):
                continue

            # Find which column this span belongs to
            for col_idx, (left, right) in boundaries.items():
                if left <= x_center < right:
                    col_texts[col_idx].append((s.get('y', 0.0), s['text']))
                    break

        # FIX 3: Drop old-year month labels ("Mar '25") when a current-year
        # label ("Mar 26") also exists in the same column.  This prevents
        # PowerBI two-line month headers from concatenating as
        # "Mar '25 Mar 26" — only "Mar 26" survives.
        for col_idx in col_texts:
            all_texts = [t for _, t in col_texts[col_idx]]
            col_texts[col_idx] = [
                (y, t) for y, t in col_texts[col_idx]
                if not _is_old_year_month_label(t, all_texts)
            ]

        # Build result — join multi-line header text in top-to-bottom order
        # and drop consecutive duplicate texts within each column.  The dedup
        # collapses cases where Power BI emits the same label twice (e.g.
        # visible "Mar 26" + axis-tick "Mar 26") which previously rendered
        # as "Mar 26 Mar 26" in one cell.
        max_col = max(boundaries.keys()) if boundaries else 0
        result = []
        for i in range(max_col + 1):
            if i in col_texts:
                ordered = sorted(col_texts[i], key=lambda t: t[0])
                texts = _dedup_consecutive_strings([t for _, t in ordered])
                result.append(' '.join(texts))
            else:
                result.append('')
        
        return result
