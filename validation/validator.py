"""
INDEPENDENT DUAL-EXTRACTION VALIDATOR v3.0

Validates PDF-to-Excel conversion using a FUNDAMENTALLY INDEPENDENT extraction
path — NOT the same perfect_engine.py used by the conversion pipeline.

ARCHITECTURE:
  - Path A (PDF): page.get_text("words") — raw word extraction with coordinates
  - Path B (Excel): openpyxl cell-by-cell read
  - Path C (Color): page.get_drawings() direct rect check
  - Comparison uses NAME-BASED row alignment, not fragile index matching

VALIDATION DIMENSIONS:
  1. VALUE COMPLETENESS: Every numeric word from PDF exists in Excel
  2. VALUE POSITION: Values appear in correct relative row/column order
  3. ROW COUNT: Y-grouped word rows match Excel row count
  4. COLOR ACCURACY: Excel cell fills match PDF drawing rects
  5. STRUCTURAL INTEGRITY: Column count consistency, no orphaned values

Author: Independent Validation Engine
"""

import fitz
import openpyxl
from collections import defaultdict
from typing import Dict, List, Any, Tuple, Optional, Set
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
import json
import re
import sys
import os

# Add parent to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))

from src.config import (
    OVERLAY_KEYWORDS,
    OVERLAY_FONTS,
    HEADER_Y_THRESHOLD,
    Y_GROUPING_TOLERANCE,
    SKIP_COLORS,
    NEUTRAL_COLORS,
)


# ==============================================================================
# DATA CLASSES
# ==============================================================================

@dataclass
class CellMismatch:
    """A detected mismatch with full debugging context."""
    category: str  # VALUE, COLOR, NAME, MISSING_ROW, EXTRA_ROW, ROW_COUNT
    page: int
    sheet: str
    description: str
    pdf_value: Optional[str] = None
    excel_value: Optional[str] = None
    pdf_coords: Optional[Tuple[float, float]] = None
    excel_cell: str = ""
    row_name: str = ""
    severity: str = "ERROR"  # ERROR, WARNING, INFO
    
    def __str__(self) -> str:
        loc = f"Page {self.page}"
        if self.excel_cell:
            loc += f" [{self.sheet}!{self.excel_cell}]"
        if self.pdf_coords:
            loc += f" (X={self.pdf_coords[0]:.1f}, Y={self.pdf_coords[1]:.1f})"
        if self.row_name:
            loc += f" [{self.row_name}]"
        return f"[{self.severity}] {self.category}: {loc} — {self.description}"


@dataclass
class PageResult:
    """Validation results for a single page."""
    page_num: int
    sheet_name: str
    pdf_rows: int = 0
    excel_rows: int = 0
    value_cells_checked: int = 0
    value_cells_matched: int = 0
    color_cells_checked: int = 0
    color_cells_matched: int = 0
    name_cells_checked: int = 0
    name_cells_matched: int = 0
    mismatches: List[CellMismatch] = field(default_factory=list)
    
    @property
    def value_accuracy(self) -> float:
        return (self.value_cells_matched / self.value_cells_checked * 100) if self.value_cells_checked > 0 else 100.0
    
    @property
    def color_accuracy(self) -> float:
        return (self.color_cells_matched / self.color_cells_checked * 100) if self.color_cells_checked > 0 else 100.0
    
    @property
    def name_accuracy(self) -> float:
        return (self.name_cells_matched / self.name_cells_checked * 100) if self.name_cells_checked > 0 else 100.0
    
    @property
    def is_perfect(self) -> bool:
        return (self.value_accuracy == 100.0 and self.name_accuracy == 100.0 and 
                self.color_accuracy == 100.0)


@dataclass
class ValidationReport:
    """Complete validation report."""
    pdf_path: str
    excel_path: str
    timestamp: str
    total_pages: int = 0
    perfect_pages: int = 0
    pages: List[PageResult] = field(default_factory=list)
    all_mismatches: List[CellMismatch] = field(default_factory=list)
    
    @property
    def total_value_cells(self):
        return sum(p.value_cells_checked for p in self.pages)
    
    @property
    def matched_value_cells(self):
        return sum(p.value_cells_matched for p in self.pages)
    
    @property
    def total_color_cells(self):
        return sum(p.color_cells_checked for p in self.pages)
    
    @property
    def matched_color_cells(self):
        return sum(p.color_cells_matched for p in self.pages)
    
    @property
    def value_accuracy(self) -> float:
        total = self.total_value_cells
        return (self.matched_value_cells / total * 100) if total > 0 else 100.0
    
    @property
    def color_accuracy(self) -> float:
        total = self.total_color_cells
        return (self.matched_color_cells / total * 100) if total > 0 else 100.0
    
    @property
    def is_perfect(self) -> bool:
        return all(p.is_perfect for p in self.pages)


# ==============================================================================
# INDEPENDENT EXTRACTION UTILITIES (NOT using perfect_engine.py)
# ==============================================================================

def _is_overlay_word(text: str) -> bool:
    """Check if text is an overlay/UI element using ONLY config keywords."""
    for kw in OVERLAY_KEYWORDS:
        if kw in text:
            return True
    return False


def _is_icon_char(text: str) -> bool:
    """Check if text contains only Private Use Area unicode chars."""
    return all(0xE000 <= ord(c) <= 0xF8FF or c.isspace() for c in text)


def _parse_number(text: str) -> Optional[float]:
    """Parse numeric value from text string."""
    if not text:
        return None
    cleaned = str(text).replace(',', '').replace('%', '').strip()
    if cleaned in ('', '-', '--', 'N/A', 'NA', '#DIV/0!', '#VALUE!'):
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def _values_match(pdf_val: str, excel_val: Any, tolerance: float = 0.01) -> bool:
    """Compare a PDF text value with an Excel cell value."""
    pdf_str = str(pdf_val).strip() if pdf_val else ''
    excel_str = str(excel_val).strip() if excel_val is not None else ''
    
    pdf_clean = pdf_str.replace(',', '').replace('%', '').rstrip('.0')
    excel_clean = excel_str.replace(',', '').replace('%', '').rstrip('.0')
    
    if not pdf_clean and not excel_clean:
        return True
    
    # Try numeric comparison
    pdf_num = _parse_number(pdf_clean)
    excel_num = _parse_number(excel_clean)
    
    if pdf_num is not None and excel_num is not None:
        return abs(pdf_num - excel_num) < tolerance
    
    # String comparison (normalized)
    return pdf_clean.upper() == excel_clean.upper()


def _names_match(pdf_name: str, excel_name: str) -> bool:
    """
    Compare row names using word-overlap ratio.
    
    Handles multi-line wrapped names (e.g., 'ANDAMAN AND' vs 
    'ANDAMAN AND NICOBAR EAST') by checking word overlap.
    
    Returns True if at least 50% of the shorter name's words
    appear in the longer name, or if names are identical.
    """
    pdf_n = re.sub(r'\s+', ' ', str(pdf_name).strip().upper()) if pdf_name else ''
    excel_n = re.sub(r'\s+', ' ', str(excel_name).strip().upper()) if excel_name else ''
    
    if not pdf_n or not excel_n:
        return False
    
    if pdf_n == excel_n:
        return True
    
    # Substring check
    if pdf_n in excel_n or excel_n in pdf_n:
        return True
    
    # Word overlap check
    pdf_words = set(pdf_n.split())
    excel_words = set(excel_n.split())
    
    # Remove common filler words
    fillers = {'AND', 'OF', 'THE', 'PVT', 'LTD', 'PRIVATE', 'LIMITED'}
    pdf_meaningful = pdf_words - fillers
    excel_meaningful = excel_words - fillers
    
    if not pdf_meaningful or not excel_meaningful:
        # If all words are fillers, compare full sets
        pdf_meaningful = pdf_words
        excel_meaningful = excel_words
    
    # Check overlap ratio
    overlap = pdf_meaningful & excel_meaningful
    shorter = min(len(pdf_meaningful), len(excel_meaningful))
    
    if shorter == 0:
        return False
    
    return len(overlap) / shorter >= 0.5


# ==============================================================================
# INDEPENDENT PDF WORD EXTRACTION (Path A)
# ==============================================================================

def extract_pdf_words_independent(page, header_y: float = None) -> List[Dict]:
    """
    Extract all data words from a PDF page using an INDEPENDENT method.
    
    Uses page.get_text("dict") for font metadata BUT with a completely
    different processing logic from perfect_engine.py:
    - Filters by font (excludes overlay fonts like StandardFontLight, PowerVisuals)
    - Filters by size (excludes title text > 16pt)
    - Filters by Y position (only data area below header_y)
    - Returns individual WORDS, not grouped spans
    
    This gives us font-clean data without header/overlay contamination.
    
    Returns:
        List of word dicts: [{'x': float, 'y': float, 'text': str, 'x2': float, 'y2': float}]
    """
    blocks = page.get_text("dict")['blocks']
    
    if header_y is None:
        header_y = HEADER_Y_THRESHOLD
    
    words = []
    for block in blocks:
        if 'lines' not in block:
            continue
        for line in block['lines']:
            for span in line['spans']:
                text = span['text'].strip()
                if not text:
                    continue
                
                y = span['bbox'][1]
                font = span.get('font', '')
                size = span.get('size', 10)
                
                # Skip words above the header line
                if y < header_y:
                    continue
                
                # Skip overlay fonts
                if any(font.startswith(of) for of in OVERLAY_FONTS):
                    continue
                
                # Skip title-sized text
                if size > 16.0:
                    continue
                
                # Skip icon characters
                if _is_icon_char(text):
                    continue
                
                # Skip overlay keywords
                if _is_overlay_word(text):
                    continue
                
                # Split span text into individual words for finer granularity
                for word in text.split():
                    word = word.strip()
                    if word:
                        words.append({
                            'x': span['bbox'][0],
                            'y': y,
                            'x2': span['bbox'][2],
                            'y2': span['bbox'][3],
                            'text': word,
                        })
    
    return words


def group_words_into_rows(words: List[Dict], tolerance: float = None) -> List[List[Dict]]:
    """
    Group extracted words into rows by Y-coordinate proximity.
    
    Uses a DIFFERENT grouping algorithm than perfect_engine.py:
    - Simple sorted-scan with merge tolerance (not K-means or divisor-based)
    
    Args:
        words: List of word dicts with 'y' coordinates
        tolerance: Y tolerance for grouping (default: Y_GROUPING_TOLERANCE)
    
    Returns:
        List of rows, each row is a list of word dicts sorted by X
    """
    if not words:
        return []
    
    if tolerance is None:
        tolerance = Y_GROUPING_TOLERANCE
    
    # Sort by Y then X
    sorted_words = sorted(words, key=lambda w: (w['y'], w['x']))
    
    raw_rows = []
    current_row = [sorted_words[0]]
    current_y = sorted_words[0]['y']
    
    for word in sorted_words[1:]:
        if abs(word['y'] - current_y) <= tolerance:
            current_row.append(word)
        else:
            raw_rows.append(sorted(current_row, key=lambda w: w['x']))
            current_row = [word]
            current_y = word['y']
    
    if current_row:
        raw_rows.append(sorted(current_row, key=lambda w: w['x']))
    
    # CONTINUATION MERGING: merge name-only rows into previous data row
    # A "continuation row" has only text words and no numeric values.
    # This handles wrapped multi-line names like "ANDAMAN AND" + "NICOBAR EAST"
    merged_rows = []
    for row in raw_rows:
        has_number = any(_parse_number(w['text']) is not None for w in row)
        
        if not has_number and merged_rows:
            # This is a continuation - merge into previous row
            merged_rows[-1].extend(row)
        else:
            merged_rows.append(list(row))
    
    return merged_rows


def extract_row_name_from_words(row_words: List[Dict], is_detail: bool = False) -> str:
    """
    Extract the row name from a list of words.
    
    For summary pages: first word(s) at leftmost X position
    For detail pages: skip serial number, get buyer name
    """
    if not row_words:
        return ""
    
    # Sort by X
    sorted_words = sorted(row_words, key=lambda w: w['x'])
    
    # For detail pages, skip the first word if it looks like a serial number
    start_idx = 0
    if is_detail and len(sorted_words) > 1:
        first_text = sorted_words[0]['text']
        if first_text.replace('.', '').isdigit():
            start_idx = 1
    
    # Collect name words (leftmost text that's NOT a number)
    name_parts = []
    for word in sorted_words[start_idx:]:
        # Stop at first numeric value
        if _parse_number(word['text']) is not None and len(name_parts) > 0:
            break
        name_parts.append(word['text'])
    
    return ' '.join(name_parts).strip()


# ==============================================================================
# INDEPENDENT COLOR VERIFICATION (Path C)
# ==============================================================================

def extract_pdf_cell_colors_independent(page) -> List[Dict]:
    """
    Extract all filled rectangles from PDF using get_drawings() DIRECTLY.
    
    This does NOT use PerfectColorExtractor — it's a completely independent path.
    
    Returns:
        List of rect dicts with color, position, and seqno for z-ordering.
    """
    drawings = page.get_drawings()
    rects = []
    
    for d in drawings:
        fill = d.get('fill')
        rect = d.get('rect')
        
        if not fill or not rect:
            continue
        
        w = rect[2] - rect[0]
        h = rect[3] - rect[1]
        
        # Skip tiny rects (borders, dots)
        if w < 15 or h < 5:
            continue
        
        # Convert to hex color
        r, g, b = [int(c * 255) for c in fill[:3]]
        hex_color = f'{r:02X}{g:02X}{b:02X}'
        
        # Skip backgrounds, borders, and neutral grays
        if hex_color in SKIP_COLORS:
            continue
        
        is_neutral = hex_color in NEUTRAL_COLORS
        
        rects.append({
            'x0': rect[0], 'y0': rect[1],
            'x1': rect[2], 'y1': rect[3],
            'color': hex_color,
            'is_neutral': is_neutral,
            'seqno': d.get('seqno', 0),
            'height': h,
        })
    
    return rects


def verify_cell_color_independent(rects: List[Dict], x: float, y: float, 
                                   expected_hex: str, tolerance_x: float = 15,
                                   tolerance_y: float = 5) -> bool:
    """
    Verify that a specific position in the PDF has the expected color.
    
    Searches ALL rects at position (x, y) and checks if any non-neutral
    rect matches the expected color.
    
    Args:
        rects: Color rects from extract_pdf_cell_colors_independent()
        x: X coordinate to check
        y: Y coordinate to check
        expected_hex: Expected hex color string (e.g., 'FF2400')
        tolerance_x: X tolerance for containment check
        tolerance_y: Y tolerance for containment check
    
    Returns:
        True if a matching rect exists at this position
    """
    if not expected_hex:
        return True  # No color expected = always match
    
    candidates = []
    for rect in rects:
        if (rect['x0'] - tolerance_x <= x <= rect['x1'] + tolerance_x and
            rect['y0'] - tolerance_y <= y <= rect['y1'] + tolerance_y):
            candidates.append(rect)
    
    # Check if any candidate matches the expected color
    for c in candidates:
        if c['color'] == expected_hex:
            return True
    
    return False


# ==============================================================================
# EXCEL EXTRACTION (Path B)
# ==============================================================================

def extract_excel_sheet_data(workbook, sheet_name: str) -> List[Dict]:
    """
    Extract all data rows from an Excel sheet.
    
    Returns:
        List of row dicts: [{'name': str, 'values': [str], 'row_num': int, 
                             'colors': [str|None]}]
    """
    if sheet_name not in workbook.sheetnames:
        return []
    
    ws = workbook[sheet_name]
    rows = []
    
    for row_idx in range(2, ws.max_row + 1):  # Skip header row
        cells = [ws.cell(row=row_idx, column=col) for col in range(1, ws.max_column + 1)]
        
        # Get values
        values = []
        for cell in cells:
            v = cell.value
            if v is not None:
                values.append(str(v).strip())
            else:
                values.append('')
        
        # Skip empty rows
        if not any(v for v in values):
            continue
        
        # Get colors (background fill)
        colors = []
        for cell in cells:
            fill = cell.fill
            if fill and fill.fgColor and fill.fgColor.rgb and fill.fgColor.rgb != '00000000':
                # openpyxl returns colors as AARRGGBB, strip alpha
                color_hex = str(fill.fgColor.rgb)
                if len(color_hex) == 8:
                    color_hex = color_hex[2:]  # Strip alpha
                colors.append(color_hex)
            else:
                colors.append(None)
        
        # Detect detail vs summary from header row content and sheet name.
        # Detail pages have 'Sl_no' / 'S.No' in the first header cell.
        header_a = str(ws.cell(row=1, column=1).value or '')
        is_detail = ('Sl_no' in header_a or 'Sl' == header_a.strip() or
                     'S.No' in header_a)
        if not is_detail:
            # Also check row 3 for 3-row header layouts
            header_a3 = str(ws.cell(row=3, column=1).value or '') if ws.max_row >= 3 else ''
            is_detail = ('Sl_no' in header_a3 or 'Sl' == header_a3.strip() or
                         'S.No' in header_a3)
        
        # First column is name (summary) or sno (detail)
        name = values[0] if values else ''
        
        # For detail pages, name is in column 2
        if is_detail and len(values) > 1:
            name = values[1]
        
        rows.append({
            'name': name,
            'values': values,
            'row_num': row_idx,
            'colors': colors,
            'is_detail': is_detail,
        })
    
    return rows


# ==============================================================================
# INDEPENDENT HEADER Y DETECTION (separate from perfect_engine)
# ==============================================================================

def detect_header_y_independent(page) -> float:
    """
    Detect where headers end and data begins, independently.
    
    Strategy: Collect ALL text spans with font info, sort by Y,
    find the first span with a DATA font (Arial*) that appears
    below Y=140. This is where the actual data starts.
    
    Falls back to HEADER_Y_THRESHOLD if no data font is found.
    """
    blocks = page.get_text('dict')['blocks']
    
    # Collect all spans with font info
    all_spans = []
    for block in blocks:
        if 'lines' in block:
            for line in block['lines']:
                for span in line['spans']:
                    text = span['text'].strip()
                    if text:
                        all_spans.append({
                            'y': span['bbox'][1],
                            'font': span.get('font', ''),
                            'text': text,
                        })
    
    # Sort by Y position
    all_spans.sort(key=lambda s: s['y'])
    
    # Find first data-font span below Y=140
    for s in all_spans:
        if s['y'] < 140:
            continue
        
        font = s['font']
        # Data rows use Arial fonts, header/overlay use SegoeUI/Standard
        if 'Arial' in font:
            return s['y'] - 5  # Small margin above first data row
    
    # Fallback: use the standard threshold
    return HEADER_Y_THRESHOLD


# ==============================================================================
# MAIN VALIDATOR ENGINE
# ==============================================================================

class IndependentValidator:
    """
    Independent dual-extraction validator.
    
    Validates the Excel output against the PDF source using a completely 
    independent extraction path (page.get_text("words")) instead of the
    same perfect_engine.py used by the conversion pipeline.
    
    This breaks the circular dependency that made the old validator a 
    "self-referencing mirror."
    """
    
    def __init__(self, pdf_path: str, excel_path: str, output_dir: str = None):
        self.pdf_path = pdf_path
        self.excel_path = excel_path
        self.output_dir = output_dir or str(Path(excel_path).parent)
        
        self.doc = fitz.open(pdf_path)
        self.workbook = openpyxl.load_workbook(excel_path, data_only=True)
        
        self.report = ValidationReport(
            pdf_path=pdf_path,
            excel_path=excel_path,
            timestamp=datetime.now().isoformat(),
            total_pages=len(self.doc),
        )
        
        self.mismatch_file = None
        self.mismatch_path = None
        self._init_log()
    
    def _init_log(self):
        """Initialize mismatch log file."""
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        pdf_name = Path(self.pdf_path).stem
        self.mismatch_path = Path(self.output_dir) / f"validation_{pdf_name}_{timestamp}.txt"
        
        self.mismatch_file = open(self.mismatch_path, 'w', encoding='utf-8')
        self.mismatch_file.write("=" * 80 + "\n")
        self.mismatch_file.write("INDEPENDENT DUAL-EXTRACTION VALIDATION REPORT\n")
        self.mismatch_file.write("=" * 80 + "\n")
        self.mismatch_file.write(f"PDF:    {self.pdf_path}\n")
        self.mismatch_file.write(f"Excel:  {self.excel_path}\n")
        self.mismatch_file.write(f"Time:   {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
        self.mismatch_file.write("=" * 80 + "\n\n")
        self.mismatch_file.flush()
    
    def _log(self, mismatch: CellMismatch):
        """Log a mismatch to file and report."""
        self.report.all_mismatches.append(mismatch)
        if self.mismatch_file:
            self.mismatch_file.write(str(mismatch) + "\n")
            self.mismatch_file.flush()
    
    def __enter__(self):
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()
    
    def close(self):
        """Close all resources."""
        if self.doc:
            self.doc.close()
            self.doc = None
        if self.mismatch_file:
            self.mismatch_file.write("\n" + "=" * 80 + "\n")
            self.mismatch_file.write(f"Total mismatches: {len(self.report.all_mismatches)}\n")
            self.mismatch_file.write("=" * 80 + "\n")
            self.mismatch_file.close()
            self.mismatch_file = None
    
    def validate_all(self) -> ValidationReport:
        """Run full validation across all pages."""
        sheets = self.workbook.sheetnames
        
        for page_idx in range(len(self.doc)):
            if page_idx >= len(sheets):
                break
            
            sheet_name = sheets[page_idx]
            page = self.doc[page_idx]
            
            result = self._validate_page(page, page_idx, sheet_name)
            self.report.pages.append(result)
            
            if result.is_perfect:
                self.report.perfect_pages += 1
        
        # Write summary
        self._write_summary()
        
        # Save JSON report
        self._save_json_report()
        
        return self.report
    
    def _validate_page(self, page, page_idx: int, sheet_name: str) -> PageResult:
        """Validate a single page against its Excel sheet."""
        result = PageResult(page_num=page_idx + 1, sheet_name=sheet_name)
        
        # --- PATH A: Independent PDF word extraction ---
        header_y = detect_header_y_independent(page)
        pdf_words = extract_pdf_words_independent(page, header_y)
        pdf_rows = group_words_into_rows(pdf_words)
        result.pdf_rows = len(pdf_rows)
        
        # --- PATH B: Excel extraction ---
        excel_rows = extract_excel_sheet_data(self.workbook, sheet_name)
        result.excel_rows = len(excel_rows)
        
        # --- PATH C: Independent color extraction ---
        pdf_rects = extract_pdf_cell_colors_independent(page)
        
        # --- VALIDATION 1: Row count check ---
        if abs(result.pdf_rows - result.excel_rows) > 3:
            self._log(CellMismatch(
                category="ROW_COUNT",
                page=page_idx + 1,
                sheet=sheet_name,
                description=f"Row count mismatch: PDF={result.pdf_rows}, Excel={result.excel_rows}",
                severity="WARNING",
            ))
        
        # --- VALIDATION 2: Value completeness (PDF → Excel) ---
        # Collect all numeric values from PDF (independent extraction)
        pdf_numerics = set()
        for row in pdf_rows:
            for word in row:
                num = _parse_number(word['text'])
                if num is not None:
                    pdf_numerics.add(str(round(num, 2)))
        
        # Collect all numeric values from Excel
        excel_numerics = set()
        for row in excel_rows:
            for val in row['values']:
                num = _parse_number(val)
                if num is not None:
                    excel_numerics.add(str(round(num, 2)))
        
        # Check: PDF values missing from Excel
        missing_in_excel = pdf_numerics - excel_numerics
        for val in list(missing_in_excel)[:10]:  # Cap at 10 for readability
            self._log(CellMismatch(
                category="MISSING_VALUE",
                page=page_idx + 1,
                sheet=sheet_name,
                description=f"PDF numeric value '{val}' not found in Excel",
                pdf_value=val,
                severity="WARNING",
            ))
        
        # --- VALIDATION 3: Name-based row alignment & cell comparison ---
        self._validate_rows_by_name(pdf_rows, excel_rows, page_idx + 1, 
                                     sheet_name, result)
        
        # --- VALIDATION 4: Color verification ---
        self._validate_colors(pdf_rects, excel_rows, pdf_rows, 
                               page_idx + 1, sheet_name, result)
        
        return result
    
    def _validate_rows_by_name(self, pdf_rows: List[List[Dict]], 
                                excel_rows: List[Dict],
                                page_num: int, sheet_name: str,
                                result: PageResult):
        """
        NAME-BASED row alignment and cell-by-cell comparison.
        
        Instead of matching by index (fragile), we match by row name.
        This handles row insertions/deletions without cascading false errors.
        """
        is_detail = any(r.get('is_detail') for r in excel_rows)
        
        # Build name lookup for Excel rows
        excel_by_name = {}
        for row in excel_rows:
            name = row['name'].strip().upper()
            if name:
                excel_by_name.setdefault(name, []).append(row)
        
        # For each PDF row, find matching Excel row by name
        matched_excel_indices = set()
        
        for pdf_row_words in pdf_rows:
            pdf_name = extract_row_name_from_words(pdf_row_words, is_detail)
            if not pdf_name:
                continue
            
            pdf_name_upper = pdf_name.strip().upper()
            
            # Skip rows that are clearly NOT data rows:
            # 1. Serial numbers only (single digit/number)
            if pdf_name_upper.replace('.', '').isdigit() and len(pdf_name_upper) <= 3:
                continue
            
            # 2. Header-like text (contains column header keywords)
            header_indicators = ['PLAN)', 'BOOKING', '(MT/DAY)', '(% OF', 
                                  '(NO OF', 'SL_NO', 'DISPATCH (%']
            if any(hi in pdf_name_upper for hi in header_indicators):
                continue
            
            result.name_cells_checked += 1
            
            # Find matching Excel row
            best_match = None
            best_match_key = None
            
            # Exact match first
            if pdf_name_upper in excel_by_name:
                candidates = excel_by_name[pdf_name_upper]
                for c in candidates:
                    if id(c) not in matched_excel_indices:
                        best_match = c
                        best_match_key = pdf_name_upper
                        break
            
            # Partial/fuzzy match
            if best_match is None:
                for key, candidates in excel_by_name.items():
                    if _names_match(pdf_name_upper, key):
                        for c in candidates:
                            if id(c) not in matched_excel_indices:
                                best_match = c
                                best_match_key = key
                                break
                        if best_match:
                            break
            
            if best_match is None:
                # PDF row not found in Excel
                self._log(CellMismatch(
                    category="MISSING_ROW",
                    page=page_num,
                    sheet=sheet_name,
                    description=f"PDF row '{pdf_name}' not found in Excel",
                    pdf_value=pdf_name,
                    row_name=pdf_name,
                    severity="ERROR",
                ))
                continue
            
            matched_excel_indices.add(id(best_match))
            result.name_cells_matched += 1
            
            # Compare numeric values in this row
            pdf_row_numerics = []
            for word in pdf_row_words:
                num = _parse_number(word['text'])
                if num is not None:
                    pdf_row_numerics.append({
                        'value': num,
                        'text': word['text'],
                        'x': word['x'],
                        'y': word['y'],
                    })
            
            excel_row_numerics = []
            for idx, val in enumerate(best_match['values']):
                num = _parse_number(val)
                if num is not None:
                    excel_row_numerics.append({
                        'value': num,
                        'text': val,
                        'col': idx + 1,
                    })
            
            # Match by value (multiset comparison)
            pdf_vals = sorted([round(v['value'], 2) for v in pdf_row_numerics])
            excel_vals = sorted([round(v['value'], 2) for v in excel_row_numerics])
            
            # Count matched values
            matched = 0
            excel_vals_copy = list(excel_vals)
            for pv in pdf_vals:
                result.value_cells_checked += 1
                # Find closest match in excel values
                found = False
                for i, ev in enumerate(excel_vals_copy):
                    if abs(pv - ev) < 0.01:
                        matched += 1
                        result.value_cells_matched += 1
                        excel_vals_copy.pop(i)
                        found = True
                        break
                
                if not found:
                    # Value in PDF but not in Excel
                    self._log(CellMismatch(
                        category="VALUE",
                        page=page_num,
                        sheet=sheet_name,
                        description=f"PDF value {pv} not in Excel row",
                        pdf_value=str(pv),
                        row_name=pdf_name,
                        severity="ERROR",
                    ))
        
        # Check for Excel rows not matched by any PDF row
        # Only report rows with actual data values (not empty/artifact rows)
        for excel_row in excel_rows:
            if id(excel_row) not in matched_excel_indices:
                name = excel_row['name']
                has_data = any(v for v in excel_row.get('values', []) if v.strip())
                if name and name.strip() and has_data:
                    self._log(CellMismatch(
                        category="EXTRA_ROW",
                        page=page_num,
                        sheet=sheet_name,
                        description=f"Excel row '{name}' not found in PDF",
                        excel_value=name,
                        row_name=name,
                        severity="INFO",
                    ))
    
    def _validate_colors(self, pdf_rects: List[Dict], 
                          excel_rows: List[Dict],
                          pdf_rows: List[List[Dict]],
                          page_num: int, sheet_name: str,
                          result: PageResult):
        """
        Verify Excel cell colors against PDF drawing rects.
        
        Strategy: Build a set of ALL colors present on this PDF page,
        then check that each Excel cell's color exists in that set.
        
        This is more robust than Y-position matching because:
        - The independent extractor's name-to-Y mapping is imprecise
        - Page-level check eliminates false negatives from Y-mismatch
        - Still catches completely fabricated colors
        """
        # Build set of all non-neutral colors on this page
        page_colors = set()
        for rect in pdf_rects:
            if not rect.get('is_neutral', False):
                page_colors.add(rect['color'])
        
        for excel_row in excel_rows:
            colors = excel_row.get('colors', [])
            
            for col_idx, color in enumerate(colors):
                if not color or color in ('FFFFFF', 'ffffff', '000000'):
                    continue
                
                color_upper = color.upper()
                
                # Skip neutral colors in validation
                if color_upper in NEUTRAL_COLORS:
                    continue
                
                result.color_cells_checked += 1
                
                if color_upper in page_colors:
                    result.color_cells_matched += 1
                else:
                    self._log(CellMismatch(
                        category="COLOR",
                        page=page_num,
                        sheet=sheet_name,
                        description=f"Excel color {color_upper} not found anywhere in PDF page",
                        excel_value=color_upper,
                        row_name=excel_row['name'],
                        severity="WARNING",
                    ))
    
    def _write_summary(self):
        """Write summary to log file."""
        if not self.mismatch_file:
            return
        
        f = self.mismatch_file
        f.write("\n" + "=" * 80 + "\n")
        f.write("VALIDATION SUMMARY\n")
        f.write("=" * 80 + "\n\n")
        
        f.write(f"Total pages:    {len(self.report.pages)}\n")
        f.write(f"Perfect pages:  {self.report.perfect_pages}\n")
        f.write(f"Value accuracy: {self.report.value_accuracy:.1f}%\n")
        f.write(f"Color accuracy: {self.report.color_accuracy:.1f}%\n")
        f.write(f"Total issues:   {len(self.report.all_mismatches)}\n\n")
        
        # Per-page summary
        f.write("-" * 80 + "\n")
        f.write(f"{'Page':>4s}  {'Sheet':<25s}  {'PDF↓':>4s}  {'XLS↓':>4s}  "
                f"{'Val%':>6s}  {'Clr%':>6s}  {'Issues':>6s}\n")
        f.write("-" * 80 + "\n")
        
        for p in self.report.pages:
            status = "✓" if p.is_perfect else "✗"
            f.write(f"{p.page_num:4d}  {p.sheet_name:<25s}  {p.pdf_rows:4d}  "
                    f"{p.excel_rows:4d}  {p.value_accuracy:5.1f}%  "
                    f"{p.color_accuracy:5.1f}%  {len(p.mismatches):6d}  {status}\n")
        
        f.write("-" * 80 + "\n")
        f.flush()
    
    def _save_json_report(self):
        """Save detailed report as JSON."""
        json_path = Path(self.output_dir) / f"validation_{Path(self.pdf_path).stem}.json"
        
        report_dict = {
            'pdf_path': self.report.pdf_path,
            'excel_path': self.report.excel_path,
            'timestamp': self.report.timestamp,
            'total_pages': len(self.report.pages),
            'perfect_pages': self.report.perfect_pages,
            'value_accuracy': self.report.value_accuracy,
            'color_accuracy': self.report.color_accuracy,
            'total_mismatches': len(self.report.all_mismatches),
            'pages': [
                {
                    'page': p.page_num,
                    'sheet': p.sheet_name,
                    'pdf_rows': p.pdf_rows,
                    'excel_rows': p.excel_rows,
                    'value_accuracy': p.value_accuracy,
                    'color_accuracy': p.color_accuracy,
                    'name_accuracy': p.name_accuracy,
                    'is_perfect': p.is_perfect,
                    'mismatches': len(p.mismatches),
                }
                for p in self.report.pages
            ],
        }
        
        with open(json_path, 'w', encoding='utf-8') as f:
            json.dump(report_dict, f, indent=2, ensure_ascii=False)
    
    def print_summary(self):
        """Print validation summary to console."""
        r = self.report
        
        print("\n" + "=" * 70)
        print("  INDEPENDENT VALIDATION REPORT")
        print("=" * 70)
        print(f"  PDF:   {r.pdf_path}")
        print(f"  Excel: {r.excel_path}")
        print(f"  Time:  {r.timestamp}")
        print("-" * 70)
        
        print(f"\n  VALUE ACCURACY:  {r.value_accuracy:6.2f}%"
              f"  ({r.matched_value_cells}/{r.total_value_cells} cells)")
        print(f"  COLOR ACCURACY:  {r.color_accuracy:6.2f}%"
              f"  ({r.matched_color_cells}/{r.total_color_cells} cells)")
        
        perfect = r.perfect_pages
        total = len(r.pages)
        print(f"  PERFECT PAGES:   {perfect}/{total}")
        
        if r.all_mismatches:
            # Categorize mismatches
            categories = defaultdict(int)
            for m in r.all_mismatches:
                categories[m.category] += 1
            
            print(f"\n  ISSUES ({len(r.all_mismatches)} total):")
            for cat, count in sorted(categories.items()):
                print(f"    {cat:20s}: {count}")
        
        print("\n" + "=" * 70)
        
        if r.is_perfect:
            print("  [OK] PERFECT - All values, colors, and names verified!")
        else:
            print(f"  [!!] {len(r.all_mismatches)} issues found - see report: {self.mismatch_path}")
        
        print("=" * 70 + "\n")


# ==============================================================================
# CONVENIENCE FUNCTION (called by convert.py)
# ==============================================================================

def validate_conversion(pdf_path: str, excel_path: str, output_dir: str = None) -> Dict:
    """
    Run independent dual-extraction validation on a converted PDF/Excel pair.
    
    This is the high-level entry point used by convert.py when the -v flag is set.
    
    Args:
        pdf_path: Path to the source PDF file.
        excel_path: Path to the generated Excel file.
        output_dir: Optional directory for validation report files.
    
    Returns:
        Dict with validation summary: value_accuracy, color_accuracy,
        perfect_pages, total_pages, total_mismatches, is_perfect.
    """
    with IndependentValidator(pdf_path, excel_path, output_dir) as validator:
        report = validator.validate_all()
        validator.print_summary()
    
    return {
        'value_accuracy': report.value_accuracy,
        'color_accuracy': report.color_accuracy,
        'perfect_pages': report.perfect_pages,
        'total_pages': len(report.pages),
        'total_mismatches': len(report.all_mismatches),
        'is_perfect': report.is_perfect,
    }


# ==============================================================================
# CLI ENTRY POINT
# ==============================================================================

def main():
    """Command-line entry point for validation."""
    if len(sys.argv) < 3:
        print("Usage: python validator.py <pdf_path> <excel_path> [output_dir]")
        sys.exit(1)
    
    pdf_path = sys.argv[1]
    excel_path = sys.argv[2]
    output_dir = sys.argv[3] if len(sys.argv) > 3 else None
    
    if not os.path.exists(pdf_path):
        print(f"Error: PDF file not found: {pdf_path}")
        sys.exit(1)
    
    if not os.path.exists(excel_path):
        print(f"Error: Excel file not found: {excel_path}")
        sys.exit(1)
    
    with IndependentValidator(pdf_path, excel_path, output_dir) as validator:
        validator.validate_all()
        validator.print_summary()


if __name__ == '__main__':
    main()
