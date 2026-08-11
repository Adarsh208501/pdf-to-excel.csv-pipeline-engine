# ──────────────────────────────────────────────────────────────
#  Pixcellify — Constants & Configuration
# ──────────────────────────────────────────────────────────────
"""
Centralized configuration, constants, column headers, and color
definitions used across the entire pipeline.

Template registry
-----------------
The pipeline supports multiple report templates. Each template is
described by a :class:`TemplateSpec`. The two templates shipped today:

  * ``"sales_report"``      — original SALES REPORT (11 cols, 59 rows)
  * ``"production_report"`` — Power BI Production Report (12 cols, 21 rows)

The legacy module-level constants ``HEADERS``, ``COL_WIDTHS`` and
``KNOWN_ZONES`` remain available as aliases of the SALES template's
fields, so any existing import path continues to work byte-for-byte.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Dict, List, Tuple


# ── Tesseract Path ───────────────────────────────────────────

def _default_tesseract_cmd() -> str:
    """Resolve Tesseract binary — env-var > Windows default > PATH."""
    env = os.environ.get("TESSERACT_CMD")
    if env:
        return env
    win_default = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
    if os.path.isfile(win_default):
        return win_default
    return "tesseract"  # rely on PATH


TESSERACT_CMD: str = _default_tesseract_cmd()


# ── SALES Template Constants (legacy, preserved verbatim) ───

_SALES_HEADERS: Tuple[str, ...] = (
    "Zone",
    "Target",
    "MOU FY 24-25\n(MT/Day)",
    "YTD_FY Dispatch\n(MT/Day)",
    "LastMonth Dispatch\n(MT/Day)",
    "Sales Plan\n(MT/Day)",
    "Dispatch\n(MT/Day)",
    "Dispatch\n(% of Sales Plan)",
    "Order Booking\n(MT/Day)",
    "Order Booking\n(% of Sales Plan)",
    "Pending Order\n(No of Days)",
)

_SALES_COL_WIDTHS: Dict[str, int] = {
    "A": 24, "B": 8,  "C": 12, "D": 12, "E": 12,
    "F": 11, "G": 11, "H": 13, "I": 13, "J": 15, "K": 13,
}

_SALES_KNOWN_ZONES: Tuple[str, ...] = (
    # Summary rows
    "EAST", "NORTH EAST", "SOUTH", "NORTH", "WEST",
    "DEALER", "E-SALE",
    "G. Total Zone", "G. Total East", "G. Total South",
    "G. Total North", "G. Total West", "Grand Total",
    # East states
    "BIHAR", "JHARKHAND", "WEST BENGAL", "ANDAMAN AND NICOBAR", "ODISHA",
    # North-East states
    "ASSAM", "ARUNACHAL PRADESH", "MANIPUR", "MEGHALAYA",
    "MIZORAM", "NAGALAND", "SIKKIM", "TRIPURA",
    # South states
    "TAMIL NADU", "KARNATAKA", "AP/TELANGANA",
    "DADRA AND NAGAR HAVELI", "KERALA", "PONDICHERRY",
    # North states
    "DELHI", "HARYANA", "UTTAR PRADESH", "PUNJAB",
    "JAMMU AND KASHMIR", "HIMACHAL PRADESH", "LADAKH", "UTTARAKHAND",
    # West states
    "RAJASTHAN", "MADHYA PRADESH", "MAHARASHTRA",
    "CHHATTISGARH", "GUJARAT", "GOA", "LAKSHADWEEP",
)


# ── PRODUCTION Template Constants (new) ─────────────────────

_PROD_HEADERS: Tuple[str, ...] = (
    "Sheet Div\nProdn Data",
    "UOM",
    "T",
    "21 Apr",
    "MTD/D",
    "% Achvd",
    "L Mnth",
    "Last 7D",
    "SSD",
    "Bal\nto Prod",
    "RM",
    "Remarks",
)

_PROD_COL_WIDTHS: Dict[str, int] = {
    "A": 14, "B": 5, "C": 7, "D": 7, "E": 7, "F": 8,
    "G": 7, "H": 8, "I": 6, "J": 9, "K": 5, "L": 32,
}

_PROD_KNOWN_ZONES: Tuple[str, ...] = (
    # Pickling line
    "Pickling-1", "Pickling-2", "Pickling-3", "Pickling Total",
    # Mill (CR) line
    "Mill-1 (N)", "Mill-2 (N)", "Mill-3 (N)", "Mill-4 (N)",
    "Mill-1 (W)", "Mill-2 (W)", "Mill-3 (W)", "Mill-4 (W)",
    "Mill-5 (W)", "Mill-6 (W)", "CR Total",
    # CGL (Coated) line
    "CGL-1 (N)", "CGL-2 (N)", "CGL-3 (N)", "CGL-4 (N)",
    "CGL-1 (W)", "CGL-2 (W)", "CGL-3 (W)", "CGL-4 (W)",
    "CGL-5 (W)", "CGL-6 (W)", "Coated Total",
    # CCL line
    "CCL-1 (N)", "CCL-2 (N)", "CCL-3 (N)",
    "CCL-1 (W)", "CCL-2 (W)", "CCL-3 (W)", "CCL Total",
)

# Aliases that the OCR may produce — mapped to their canonical name.
# Used by zone_matcher when an exact/fuzzy match misses (mainly for
# truncated cell text like "Pickling T..." in the source image).
_PROD_ZONE_ALIASES: Dict[str, str] = {
    "Pickling T": "Pickling Total",
    "Pickling T...": "Pickling Total",
    "Pickling To": "Pickling Total",
    "Pickling Tot": "Pickling Total",
    "Pickling Tota": "Pickling Total",
}

_PROD_SUBTOTAL_ZONES: Tuple[str, ...] = (
    "Pickling Total", "CR Total", "Coated Total", "CCL Total",
)


# ── PRODUCTION LINE-WISE Template Constants (new4) ──────────

_PROD_LINEWISE_HEADERS: Tuple[str, ...] = (
    "Sheet Div\nProdn Line",
    "T",
    "A",
    "Var",
    "Oprn\nLoss",
    "RM\nLoss",
    "Plan\nLoss",
    "3M\nAvg.",
    "YTD\nAvg.",
    "Best\nAchvd",
)

_PROD_LINEWISE_COL_WIDTHS: Dict[str, int] = {
    "A": 14, "B": 6, "C": 6, "D": 6, "E": 7,
    "F": 7, "G": 7, "H": 7, "I": 7, "J": 8,
}

_PROD_LINEWISE_KNOWN_ZONES: Tuple[str, ...] = (
    # HR Trimming line
    "HR Trimming-1", "HR Trimming-2", "HR Trimming-3",
    "HR Trimming Total",
    # Pickling line
    "Pickling-1 (N)", "Pickling-2 (N)", "Pickling-3 (N)",
    "Pickling Total",
    # Mill (CR) line
    "Mill-3 (N)", "Mill-4 (N)",
    "Mill-1 (W)", "Mill-5 (W)", "Mill-6 (W)",
    "CR Total",
    # CRT line
    "CRT-3 (N)", "CRT-4 (N)",
    "CRT-1 (W)", "CRT-5 (W)", "CRT-6 (W)",
    "CRT Total",
    # CGL (Coated) line
    "CGL-2 (N)", "CGL-3 (N)", "CGL-4 (N)",
    "CGL-1 (W)", "CGL-5 (W)", "CGL-6 (W)",
    "Coated Total",
    # CCL line
    "CCL-1 (W)", "CCL-2 (W)", "CCL-3 (W)",
    "CCL Total",
    # Finishing
    "Corrugation", "Profiling", "Plain Sheet",
    "Finishing Total",
)

_PROD_LINEWISE_ZONE_ALIASES: Dict[str, str] = {
    # Only match truncated forms of "...Total" — never bare prefixes
    # like "HR Trimming" which would also match "HR Trimming-1".
    "HR Trimming Total": "HR Trimming Total",    # exact (OCR noise guard)
    "HR Trimming Tota": "HR Trimming Total",
    "HR Trimming Tot": "HR Trimming Total",
    "HR Trimming To": "HR Trimming Total",
    "HR Trimming T": "HR Trimming Total",
    "HR Trimmin Total": "HR Trimming Total",     # missing 'g'
    "HR Trimmin Tota": "HR Trimming Total",
    "Pickling Total": "Pickling Total",
    "Pickling Tota": "Pickling Total",
    "Pickling Tot": "Pickling Total",
    "Pickling To": "Pickling Total",
    "Pickling T": "Pickling Total",
    "Finishing Total": "Finishing Total",
    "Finishing Tota": "Finishing Total",
    "Finishing Tot": "Finishing Total",
    "Finishing To": "Finishing Total",
    "Finishing T": "Finishing Total",
}

_PROD_LINEWISE_SUBTOTAL_ZONES: Tuple[str, ...] = (
    "HR Trimming Total", "Pickling Total", "CR Total",
    "CRT Total", "Coated Total", "CCL Total", "Finishing Total",
)


# ── CRM-6 PLAN vs ACTUAL Template Constants ─────────────────

_CRM_HEADERS: Tuple[str, ...] = (
    "Date", "Target", "Plan", "Actual", "Variance",
)

# Pixel ratio in source: 137/96/96/114/183 → Excel char widths
_CRM_COL_WIDTHS: Dict[str, int] = {
    "A": 14, "B": 10, "C": 10, "D": 12, "E": 14,
}

# Non-date labels that may appear in column 0
_CRM_KNOWN_ZONES: Tuple[str, ...] = ("MTD", "Average")

# Subtotal-style rows that get bold + special fill
_CRM_SUBTOTAL_ZONES: Tuple[str, ...] = ("MTD",)
# Average is bold-only (no fill) — handled in CRM writer directly


# ── Backward-compat module-level aliases (do NOT remove) ────
# These names are imported by other modules and external callers.

HEADERS: List[str] = list(_SALES_HEADERS)
COL_WIDTHS: Dict[str, int] = dict(_SALES_COL_WIDTHS)
KNOWN_ZONES: List[str] = list(_SALES_KNOWN_ZONES)


# ── Excel Color Codes ───────────────────────────────────────

EXCEL_COLORS: Dict[str, str] = {
    "blue_header": "004472C4",
    "light_blue":  "00D9E1F2",
    "light_green": "00E2EFDA",
    "yellow_gold": "00FFE699",
    "peach":       "00F8CBAD",   # PROD L Mnth column — Office "Tan B2 D25%"
    "red":         "00FF0000",
    "orange":      "00FFC000",
    "gray":        "00C8C8C8",  # Column K default (200,200,200)
    "light_gray":  "00D2D2D2",  # Columns F,I,J default (210,210,210)
    "light_gray2": "00F0F0F0",  # Columns G,H default (240,240,240)
    # ── CRM-6 Plan vs Actual palette ─────────────────────────
    "crm_green":      "00DAF2D0",  # Banner row (title + date)
    "crm_yellow":     "00FFFF00",  # Column header row (pure yellow)
    "crm_light_blue": "0083CCEB",  # MTD subtotal row
}


# ── Pipeline Tunables ───────────────────────────────────────

@dataclass(frozen=True)
class PipelineConfig:
    """Immutable configuration for the conversion pipeline.

    The ``template_id`` field selects one of the registered
    :class:`TemplateSpec` profiles (see :data:`TEMPLATES`).
    All other fields are template-agnostic OCR / grid tunables and
    keep their original SALES-tuned defaults so that every existing
    call-site behaves *exactly* as before.
    """

    # Template selector
    template_id: str = "sales_report"

    # Grid detection
    min_grid_rows: int = 20
    target_cols: int = 11
    target_data_rows: int = 59
    h_line_pct: float = 0.3           # min fraction of width for h-line
    v_line_pct: float = 0.2           # min fraction of height for v-line

    # Header detection
    header_height_ratio: float = 1.3  # header > median * this
    header_min_regular: int = 8       # required regular rows after header

    # Row splitting
    split_threshold_ratio: float = 1.8  # split if height > median * this

    # OCR preprocessing
    ocr_scale_target: int = 60
    ocr_border_px: int = 3
    ocr_padding: int = 10

    # Color classification
    white_brightness: float = 238
    white_max_sat: float = 22

    # Percentage column index (0-based)
    pct_columns: tuple = (7, 9)

    # Conditional-formatting thresholds for column H
    cond_orange_max: int = 0          # pct == 0 -> orange
    cond_red_max: int = 50            # 1 <= pct <= 50 -> red


# ── Template Specification ──────────────────────────────────

@dataclass(frozen=True)
class TemplateSpec:
    """Immutable per-template profile (geometry + semantics).

    Distinct from :class:`PipelineConfig` (which holds OCR tunables)
    so that we can register additional templates without touching
    the pipeline-config schema.
    """

    template_id: str
    target_cols: int
    target_data_rows: int

    headers: Tuple[str, ...]
    col_widths: Dict[str, int]

    known_zones: Tuple[str, ...]
    zone_aliases: Dict[str, str]
    subtotal_zones: Tuple[str, ...]

    # Column index sets (0-based)
    pct_columns: Tuple[int, ...]
    text_columns: Tuple[int, ...]      # OCR'd as free-text
    fraction_columns: Tuple[int, ...]  # OCR'd as digits + slash
    yellow_cond_cols: Tuple[int, ...]  # MTD/D-style yellow override
    peach_cond_cols: Tuple[int, ...]   # L Mnth-style peach override
    sales_cond_cols: Tuple[int, ...]   # H/K SALES-style red/orange

    # Title / sheet
    title_pattern: str                  # regex tried on banner OCR
    sheet_name_template: str            # Python format string ({title})
    title_bg: str                       # EXCEL_COLORS key
    title_fg_hex: str                   # font color hex (without #)

    # Row colour sampling — which cell indices form the consensus
    row_color_sample_cols: Tuple[int, ...]

    # Validator behaviour: "sales" runs current validator,
    # "none" skips it (for templates without known sum constraints).
    validator_mode: str

    # Whether to run the targeted re-OCR pass (constraint-driven).
    run_targeted_reocr: bool

    # Columns that may contain negative integers (leading minus sign).
    # These use ocr_signed_number instead of ocr_number.
    signed_columns: Tuple[int, ...] = ()


SALES_TEMPLATE = TemplateSpec(
    template_id="sales_report",
    target_cols=11,
    target_data_rows=59,
    headers=_SALES_HEADERS,
    col_widths=dict(_SALES_COL_WIDTHS),
    known_zones=_SALES_KNOWN_ZONES,
    zone_aliases={},
    subtotal_zones=(
        "G. Total Zone", "G. Total East", "G. Total South",
        "G. Total North", "G. Total West", "Grand Total",
    ),
    pct_columns=(7, 9),
    text_columns=(0,),
    fraction_columns=(),
    yellow_cond_cols=(),
    peach_cond_cols=(),
    sales_cond_cols=(7, 10),
    title_pattern=r"SALES\s+REPORT",
    sheet_name_template="{title}",      # current derive_sheet_name flow
    title_bg="blue_header",
    title_fg_hex="FFFFFF",
    row_color_sample_cols=(1, 2, 3, 4, 5, 6),
    validator_mode="sales",
    run_targeted_reocr=True,
)

PROD_TEMPLATE = TemplateSpec(
    template_id="production_report",
    target_cols=12,
    target_data_rows=21,
    headers=_PROD_HEADERS,
    col_widths=dict(_PROD_COL_WIDTHS),
    known_zones=_PROD_KNOWN_ZONES,
    zone_aliases=dict(_PROD_ZONE_ALIASES),
    subtotal_zones=_PROD_SUBTOTAL_ZONES,
    pct_columns=(5,),
    text_columns=(0, 1, 11),    # Sheet Div, UOM, Remarks
    fraction_columns=(8,),       # SSD ("0/2", "1/2", "2/2", "0")
    yellow_cond_cols=(),
    peach_cond_cols=(4, 6, 7),   # MTD/D, L Mnth, Last 7D
    sales_cond_cols=(),
    title_pattern=r"PRODUCTION\s+REPORT",
    sheet_name_template="Production Report 1.01",
    title_bg="light_blue",
    title_fg_hex="000000",
    # Sample cols 2,3,9 — pure-numeric, NOT yellow/peach — so a
    # subtotal row's full light-blue fill drives consensus, while
    # data rows return "none" (which excel_writer maps to white).
    row_color_sample_cols=(2, 3, 9),
    validator_mode="none",
    run_targeted_reocr=False,
)


PROD_LINEWISE_TEMPLATE = TemplateSpec(
    template_id="production_linewise_report",
    target_cols=10,
    target_data_rows=35,
    headers=_PROD_LINEWISE_HEADERS,
    col_widths=dict(_PROD_LINEWISE_COL_WIDTHS),
    known_zones=_PROD_LINEWISE_KNOWN_ZONES,
    zone_aliases=dict(_PROD_LINEWISE_ZONE_ALIASES),
    subtotal_zones=_PROD_LINEWISE_SUBTOTAL_ZONES,
    pct_columns=(),
    text_columns=(0,),
    fraction_columns=(),
    yellow_cond_cols=(4,),       # Oprn Loss
    peach_cond_cols=(5, 6),      # RM Loss + Plan Loss
    sales_cond_cols=(),
    title_pattern=r"PRODUCTION\s+LINE[\s\-]*WISE\s+REPORT",
    sheet_name_template="Production Line-Wise 1.02",
    title_bg="light_blue",
    title_fg_hex="000000",
    row_color_sample_cols=(1, 2, 3, 7, 8, 9),
    validator_mode="linewise",
    run_targeted_reocr=True,
    signed_columns=(3, 6),       # Var + Plan Loss can be negative
)


CRM_TEMPLATE = TemplateSpec(
    template_id="crm_plan_vs_actual",
    target_cols=5,
    target_data_rows=34,                    # 4 hist + MTD + remark + 27 fwd + Avg
    headers=_CRM_HEADERS,
    col_widths=dict(_CRM_COL_WIDTHS),
    known_zones=_CRM_KNOWN_ZONES,
    zone_aliases={},
    subtotal_zones=_CRM_SUBTOTAL_ZONES,     # MTD only — Average is bold-only
    pct_columns=(),
    text_columns=(0,),                       # Date col is text ("01/05/2026"|"MTD"|"Average")
    fraction_columns=(),
    yellow_cond_cols=(),
    peach_cond_cols=(),
    sales_cond_cols=(),
    # Banner reads "CRM-6 Plan vs Actual" — match either the CRM-N
    # prefix or the distinctive "PLAN VS ACTUAL" phrase.
    title_pattern=r"(CRM[-\s]?\d|PLAN\s+VS\s+ACTUAL)",
    sheet_name_template="Sheet1",
    title_bg="crm_green",
    title_fg_hex="000000",
    # Subtotal fill (MTD) spans all 5 cols → sample any of them
    row_color_sample_cols=(0, 1, 2, 3, 4),
    validator_mode="none",                   # no enforceable sum invariants
    run_targeted_reocr=False,
    signed_columns=(4,),                     # Variance is signed integer
)


TEMPLATES: Dict[str, TemplateSpec] = {
    SALES_TEMPLATE.template_id: SALES_TEMPLATE,
    PROD_TEMPLATE.template_id: PROD_TEMPLATE,
    PROD_LINEWISE_TEMPLATE.template_id: PROD_LINEWISE_TEMPLATE,
    CRM_TEMPLATE.template_id: CRM_TEMPLATE,
}


def get_template(template_id: str | None) -> TemplateSpec:
    """Return the :class:`TemplateSpec` for *template_id*.

    Falls back to :data:`SALES_TEMPLATE` when the id is unknown or
    ``None`` — so any code that forgets to set ``cfg.template_id``
    silently behaves like the locked SALES pipeline.
    """
    if not template_id:
        return SALES_TEMPLATE
    return TEMPLATES.get(template_id, SALES_TEMPLATE)


def sanitize_sheet_name(name: str) -> str:
    """Make *name* a valid Excel sheet name.

    Excel forbids: ``\\ / ? * [ ] :`` and >31 characters.
    This sanitiser replaces forbidden characters with a space
    and trims to 31 characters, preserving readability.
    """
    if not name:
        return "Sheet1"
    forbidden = "\\/?*[]:"
    cleaned = "".join(" " if ch in forbidden else ch for ch in name)
    cleaned = " ".join(cleaned.split())  # collapse whitespace
    return cleaned[:31] or "Sheet1"
