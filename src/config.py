"""
Configuration settings for PDF to Excel Converter

This module contains all configuration constants used across the application.
Optimized for Jindal Sales Reports but adaptable to other PDF table formats.

CALIBRATED BOUNDARIES:
The column boundaries are calibrated X-coordinate ranges where values appear.
These were determined by analyzing actual PDF text positions.

For a UNIVERSAL approach:
1. Use src/algorithms.py RowAlgorithm for row grouping (works for any PDF)
2. Use these calibrated boundaries for accurate value extraction
3. To adapt for a new PDF, run debug_x_positions.py to find actual X positions

See ARCHITECTURE.md for full system documentation.
"""

from pathlib import Path

# =============================================================================
# PATH CONFIGURATION
# =============================================================================

# Base directory (project root - go up from src/)
BASE_DIR = Path(__file__).parent.parent

# Data directory for input PDFs
DATA_DIR = BASE_DIR / "data"

# Output directory for generated Excel files
OUTPUT_DIR = BASE_DIR / "output"

# Ensure directories exist
DATA_DIR.mkdir(exist_ok=True)
OUTPUT_DIR.mkdir(exist_ok=True)


# =============================================================================
# COLUMN CONFIGURATION
# =============================================================================

# Column X-coordinate boundaries (start, end) for 11 columns
# Calibrated for Jindal Sales Report PDF layout
# Summary pages don't have S.No., Detail pages do

# Summary page boundaries (no S.No. column)
# Based on actual PDF analysis:
#   Names end around X=60-80
#   Target starts at X=102
#   MOU starts at X=163
#   LastMonth at X=239
#   Sales Plan at X=300
#   Dispatch% at X=357
#   Order Booking MT at X=432
#   Order Booking% at X=501
#   Pending Order at X=575+
# NOTE: Extended column 9 to 1000 to handle wider pages (e.g., data.pdf has values at X=842)
SUMMARY_COLUMN_BOUNDARIES = {
    0: (0, 90),       # Column A: Buyer/Region Name (ends before Target)
    1: (90, 155),     # Column B: Target (X=102)
    2: (155, 225),    # Column C: MOU FY 24-25 (X=163-170)
    3: (225, 290),    # Column D: LastMonth Dispatch (X=239)
    4: (290, 350),    # Column E: Sales Plan (X=300)
    5: (350, 420),    # Column F: Dispatch (% of Sales Plan) (X=357)
    6: (420, 490),    # Column G: Order Booking (MT/Day) (X=432)
    7: (490, 560),    # Column H: Order Booking (MT/Day) (X=501)
    8: (560, 650),    # Column I: Order Booking (% of Sales Plan) (X=575)
    9: (650, 1000),   # Column J: Pending Order (extended for wider pages)
}

# Detail page boundaries (with S.No. column)
# Detail pages have wider layout with different X positions
# Based on actual X analysis:
#   Dispatch MT/DAY: X≈551-554, Dispatch%: X≈614-625
#   Order Booking MT/Day: X≈696-700, Order Booking%: X≈767-778
# NOTE: Extended column 9 to 1100 to handle wider pages
DETAIL_COLUMN_BOUNDARIES = {
    0: (60, 90),       # Column A: S.No. (serial number)
    1: (90, 310),      # Column B: Buyer Name
    2: (310, 390),     # Column C: MOU FY (X≈314-322)
    3: (390, 470),     # Column D: LastMonth Dispatch (X≈396-402)
    4: (470, 545),     # Column E: Sales Plan (X≈476-482)
    5: (545, 590),     # Column F: Dispatch (MT/DAY) (X≈551-554)
    6: (590, 690),     # Column G: Dispatch (% of Sales Plan) (X≈614-625)
    7: (690, 760),     # Column H: Order Booking (MT/Day) (X≈696-700)
    8: (760, 870),     # Column I: Order Booking (% of Sales Plan) (X≈767-778)
    9: (870, 1100),    # Column J: Pending Order (extended for wider pages)
}

# Default boundaries (for backward compatibility)
COLUMN_BOUNDARIES = SUMMARY_COLUMN_BOUNDARIES

# Excel column headers
COLUMN_HEADERS = [
    'Buyer',
    'Target',
    'MOU FY 24-25',
    'LastMonth Dispatch',
    'Sales Plan',
    'Dispatch(MT/DAY)',
    'Dispatch (% of Sales Plan)',
    'Order Booking (MT/Day)',
    'Order Booking (% of Sales Plan)',
    'Pending Order'
]


# =============================================================================
# TEXT FILTERING CONFIGURATION
# =============================================================================

# Keywords to identify and filter out overlay/dropdown UI elements
# These appear in BI tool exports and should not be extracted as data
# SINGLE SOURCE OF TRUTH - imported by perfect_engine.py and validator.py
OVERLAY_KEYWORDS = [
    # BI tool UI elements
    'TargetMTD', 'MOU/Day', 'Measure', 'CombinedStates', 'Zone', 'Category',
    '_fp', '/Day_fp', 'MeasurenEW', 'AvgActQty', 'nEW_fp',
    'Sales\xa0Plan', 'Dispatch(MT', 'Dispatch\xa0',
    '\ue116', '\ue115',  # Unicode dropdown indicators
    # Headers (partial headers appearing mid-page on multi-table pages)
    'MOU FY', 'MT/Day', 'Sales Plan', 'LastMonth', 'Dispatch', 'Order Booking',
    'Pending Order', '% of', 'Target',
    'Dispatch (MT', 'Dispatch(%', '(No of Days)', 'Pending Order (',
    'Order Booking (M', 'Order Booking (%', '(% of Sales', '(MT/Day)',
    # Column header keywords
    'Sl_no', 'Buyer', 'FY 24', 'FY 25', '24-25', '25-26', 'rank',
    'LastMonth Dispatch',
    # Expanded patterns
    'Pending Order (No', 'Dispatch (% of S',
]


# Power BI internal data-binding field names that bleed into the header
# vector layer on newer (Arial-BoldMT) exports. The existing SegoeUI
# special-case in perfect_engine handles legacy exports of the same
# tokens; these regexes provide font-agnostic coverage for the new
# corpus (3_Pipe_retail_productWise.pdf, 5_ABC_Small_Dia_Dealer_Wise…).
#
# Every pattern is FULL-STRING anchored (^…$). They only match a span
# whose ENTIRE trimmed text is the metadata token, never a substring of
# a legitimate header word. Legacy header text always contains spaces /
# parentheses / slashes, so it cannot match these patterns.
#
# This list is *additive* — verified empirically against all 70 legacy
# header pages: zero accidental matches outside of spans that are
# already filtered by the SegoeUI font check.
POWERBI_METADATA_PATTERNS = [
    # Standalone metadata tokens — only the whole span is the field name
    r'^MeasurenE?W?(_fp)?$',         # MeasurenE / MeasurenEW / MeasurenEW_fp
    r'^FY\d{2}Avg$',                 # FY25Avg, FY26Avg
    r'^\d+(?:st|nd|rd|th)LastMt$',   # 2ndLastMt, 3rdLastMt, 4thLastMt
    r'^h?AvgOG$',                    # AvgOG, hAvgOG
    r'^hOG$',                        # hOG
    r'^thAvg(OG)?$',                 # thAvg, thAvgOG
    r'^AvgBase(Qty)?$',              # AvgBase, AvgBaseQty
    r'^AvgActQty$',
    r'^Last\d+thQtrAvg$',            # Last5thQtrAvg
    r'^FPDispatch%?Of$',             # FPDispatchOf, FPDispatch%Of
    r'^SalesPlan_?$',                # SalesPlan, SalesPlan_

    # "FP "-prefixed and "FP_"-prefixed spans — Power BI's data-binding
    # field group prefix. Verified empirically: no legacy header span
    # starts with "FP " or "FP_" (preflight script 21_fp_prefix_check.py
    # confirmed 0 legacy hits). These broad patterns catch the compound
    # forms PowerBI emits with trailing labels:
    #   "FP FY25Avg"             (FP space + measure)
    #   "FP MeasurenE Mar-26"    (FP space + measure + month)
    #   "FP_Apr23 to Mar24"      (FP_ + date range)
    #   "FP_FY26_Q4"             (FP_ + quarter ref)
    r'^FP\s+\S.*$',                  # "FP " (space) + non-empty tail
    r'^FP_\S.*$',                    # "FP_" + non-empty tail

    # Standalone Power BI fragments seen ONLY in the new corpus
    # (preflight 23_round2_preflight.py confirmed 0 legacy hits):
    r'^FP$',                         # bare 'FP' marker — repeated 3-4×/page
    r'^W$',                          # single 'W' suffix from 'thAvgOGW' wrap
    r'^Year$',                       # 'Year' fragment from FY25_Total Year split
    r'^Mar\d{2}$',                   # 'Mar24' (note: 'Mar-26' has dash → no match)
    r'^FY\d+_Total_?$',              # 'FY25_Total_' / 'FY25_Total'

    # Alternative measure labels — these are TWO labels for the same
    # data column in the new Trend report. PowerBI emits both:
    #   "Last 12"  (alternative label)  at y=161
    #   "Trailing 12"  (PowerBI standard)  at y=168
    # plus shared "Months" suffix at y=181 → column header concatenates
    # as "Last 12 Trailing 12 Months" instead of "Trailing 12 Months".
    # Filter only the new-corpus specific values; legacy has "Last 3"
    # / "Last 7" as legitimate full-header prefixes ("Last 7 Days Avg.",
    # "Last 3 Month Avg.") which must remain.
    r'^Last\s+12$',
    r'^Last\s+6$',

    # More dealer-wise report alternative labels (File 2). These have
    # the same legacy-safe property: legacy headers never use these
    # exact tokens (verified empirically by round-3 preflight script).
    r'^Last\s*\d+M$',                # Last 12M, Last6M (alt to Trailing N Months)
    r'^Last\s*\d+Month\??$',         # Last6Month, Last6Month? (alt with PUA glyph)
    r'^LastQtrAvg$',                 # PowerBI quarter-rollup field name
    r'^\d+(?:st|nd|rd|th)QTR$',      # 2ndQTR, 3rdQTR, 4thQTR
    r'^\d+thQtr$',                   # 5thQtr (mixed-case variant)
    r'^FY\d{2}_Total[?_]?$',         # FY25_Total, FY25_Total?, FY25_Total_

    # FY-N YTD alternative-year labels. New corpus has three labels at
    # the same column position: "FY25 YTD" and "FY26 YTD" (PowerBI
    # alternatives, size 12.32, dark-blue colour) and "FY27 YTD"
    # (visible header, size 10.66, lighter colour). Without font-aware
    # filtering, all three concatenate as "FY25 YTD FY27 YTD FY26 YTD".
    # We filter the two non-current-year forms by exact match; the
    # visible "FY27 YTD" stays. (Will need refresh when FY rolls over.)
    r'^FY25\s+YTD$',
    r'^FY26\s+YTD$',
]


# Font names used by BI tool overlays (filter dropdowns, UI chrome)
# Spans with these fonts should be EXCLUDED from header extraction
# They are NOT column headers — they are interactive UI elements
OVERLAY_FONTS = {
    'StandardFontLight',   # Power BI filter labels ("Year, Qtr, Month", "Date", etc.)
    'PowerVisuals',        # Power BI icon font (dropdown arrows, sort icons)
    'StandardFont',        # Power BI UI font variant
}

# Title text size threshold — spans with font size above this are title text,
# not column headers. Prevents "SALES REPORT - CCL..." from appearing in headers.
# Set to 24pt to properly separate titles (typically 46pt, 26pt) from headers (typically 20pt)
TITLE_FONT_SIZE_THRESHOLD = 24.0

# Maximum distance (in points) above header_end_y to search for header text.
# Real column headers are always within this window above the first data row.
# Wider windows capture overlay text; narrower ones may miss multi-line headers.
HEADER_PROXIMITY_WINDOW = 85


# =============================================================================
# COLOR CONFIGURATION
# =============================================================================

# Colors to completely skip (page backgrounds, borders, and neutral grays)
# These will NOT be applied to Excel cells - they render as white/no fill
SKIP_COLORS = {
    # True white backgrounds (page level)
    'FFFFFF',
    'F5F7FB',
    # Border colors (dark)
    '000000',
    '0E1833',
    '070E25',
    '0F1934',  # Dark navy border variant
    # Header row backgrounds (not data highlights)
    'E3E8F5',  # Grayish-blue header background
    'E3E9F5',  # Header variant
    # Light green structural fills (column/row backgrounds, NOT data highlights)
    # ECFADF removed - it's a data highlight for total rows
    'ECF5D5',  # Light green variant - structural fill
    # Gray/neutral colors
    '999999',  # Dark gray - structural
    'B3B3B3',  # Medium gray - structural
    # CCCCCC removed - this is heatmap data color (gray cells on detail pages)
    # D3D3D3 removed - this is heatmap data color (gray cells on summary pages)
    '9AB0C1',  # Blue-gray structural color
}

# Neutral cell colors - these are REAL cell backgrounds that mean "no highlight"
# They should be extracted to BLOCK color bleeding from adjacent rows
# but render as WHITE (no fill) in Excel
NEUTRAL_COLORS = {
    'F0F0F0',  # Light gray - neutral/no highlight
    # E6E6E6 removed - this is heatmap data color (gray cells on detail pages)
    'EEEEEE',  # Light gray
    'F9F9F9',  # Very light gray
}

# Cell fill height range (to distinguish from border rectangles)
MIN_CELL_HEIGHT = 10  # Lowered from 15 to capture 14px colored rows (like totals)
MAX_CELL_HEIGHT = 32  # Increased from 30 to capture multi-line cell backgrounds


# =============================================================================
# EXTRACTION PARAMETERS
# =============================================================================

# Y-coordinate threshold for data rows (skip header area)
# Headers end around Y=165, first data row at Y=181
HEADER_Y_THRESHOLD = 170

# Y-coordinate grouping tolerance (for merging text on same row)
# Items within this many pixels of each other vertically are grouped together
# Names at Y=181.3 and data at Y=182.1 should be in same row (diff=0.8px)
# But some rows have Y differences up to 4px (e.g., Y=385.5->386.2)
# Using 5px tolerance ensures all row elements stay together
Y_GROUPING_TOLERANCE = 5  # Max Y difference to group items together
Y_GROUPING_DIVISOR = 8    # Fallback divisor (not used with tolerance-based grouping)

# Column detection tolerance (X-coordinate matching)
POSITION_TOLERANCE = 5


# =============================================================================
# EXCEL STYLING
# =============================================================================

# Header style colors (grayish-blue matching PDF exactly)
HEADER_BG_COLOR = 'E3E9F5'
HEADER_FONT_COLOR = '333333'

# Column widths (calibrated to match PDF proportions)
# PDF total width ~800pts, Excel standard column ~8.43 chars = 64px
# Wider widths to prevent truncation and improve readability
COLUMN_WIDTHS = {
    0: 26,    # Buyer (Name) - wider for text like "West Bengal Total"
    1: 9,     # Target
    2: 14,    # MOU FY 24-25
    3: 14,    # LastMonth Dispatch
    4: 12,    # Sales Plan
    5: 13,    # Dispatch (MT/DAY)
    6: 15,    # Dispatch (% of Sales Plan)
    7: 14,    # Order Booking (MT/Day)
    8: 15,    # Order Booking (% of Sales Plan)
    9: 13,    # Pending Order
}

# Legacy compatibility
NAME_COLUMN_WIDTH = 22
DATA_COLUMN_WIDTH = 12

# Multi-line headers for SUMMARY pages (no S.No.)
SUMMARY_HEADERS_MULTILINE = [
    'Buyer',
    'Target',
    'MOU FY 24-25\n(MT/Day)',
    'LastMonth\nDispatch\n(MT/Day)',
    'Sales Plan\n(MT/Day)',
    'Dispatch\n(MT/DAY)',
    'Dispatch\n(% of Sales\nPlan)',
    'Order Booking\n(MT/Day)',
    'Order Booking\n(% of Sales\nPlan)',
    'Pending\nOrder\n(No of Days)'
]

# Multi-line headers for DETAIL pages (with S.No.)
DETAIL_HEADERS_MULTILINE = [
    'S.No.',
    'Buyer',
    'MOU FY 24-25\n(MT/Day)',
    'LastMonth\nDispatch\n(MT/Day)',
    'Sales Plan\n(MT/Day)',
    'Dispatch\n(MT/DAY)',
    'Dispatch\n(% of Sales\nPlan)',
    'Order Booking\n(MT/Day)',
    'Order Booking\n(% of Sales\nPlan)',
    'Pending\nOrder\n(No of Days)'
]

# Default headers (backward compatibility)
COLUMN_HEADERS_MULTILINE = SUMMARY_HEADERS_MULTILINE

# Simple headers (fallback)
COLUMN_HEADERS = [
    'Buyer',
    'Target',
    'MOU FY 24-25',
    'LastMonth Dispatch',
    'Sales Plan',
    'Dispatch(MT/DAY)',
    'Dispatch (% of Sales Plan)',
    'Order Booking (MT/Day)',
    'Order Booking (% of Sales Plan)',
    'Pending Order'
]

# Columns that should show percentage format (0-indexed from data columns)
PERCENTAGE_COLUMNS = {5, 7}  # Columns 6 and 8 in Excel (0-indexed: 5, 7)

# Summary page indices (0-indexed) - these have BOLD font and CENTER align
# Pages: 1, 6, 11, 16, 21, 26 (1-indexed) = 0, 5, 10, 15, 20, 25 (0-indexed)
SUMMARY_PAGE_INDICES = {0, 5, 10, 15, 20, 25}

# Font settings
FONT_NAME = 'Arial'
FONT_SIZE_DATA = 10
FONT_SIZE_HEADER = 10
HEADER_ROW_HEIGHT = 45  # Height for wrapped header text


# =============================================================================
# YIELD-LOSS ENGINE (opt-in, narrow-fingerprint extractor)
# =============================================================================

# Enables the yield_loss_engine dispatch in convert.py. The engine is
# fingerprint-guarded and will only fire on pages containing the phrase
# "Production Yield Loss" or "Within Plant Control" (see
# src/yield_loss_engine.py). Setting this to False restores the legacy
# single-engine behavior for every page (useful as a rollback switch).
ENABLE_YIELD_LOSS_ENGINE = True

# Minimum vertical gap (in PDF points) between consecutive data rows to treat
# as a break between two stacked tables on the same page. Only consulted by
# the yield-loss engine.
TWO_TABLE_MIN_GAP_PT = 25


# =============================================================================
# SHEET NAMING PATTERNS
# =============================================================================

# Product/Report type patterns for sheet naming
SHEET_NAME_PATTERNS = {
    'Sabrang': ('Sabrang_Summary', 'Sabrang_West'),
    'Rangeen': ('Rangeen_Summary', 'Rangeen_West'),
    'Neucolor': ('Neucolor_Summary', 'Neucolor_West'),
    'GL.*Narrow': ('GL_Narrow_Summary', 'GL_Narrow_West'),
    'GL.*Wider': ('GL_Wider_Summary', 'GL_Wider_West'),
    'GPGC': ('GPGC_Summary', 'GPGC_West'),
}
