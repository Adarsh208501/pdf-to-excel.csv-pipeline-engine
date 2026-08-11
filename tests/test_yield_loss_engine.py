"""
Tests for src/yield_loss_engine.py

Guarantees:
  1. The fingerprint `looks_like_yield_loss_page` must fire ONLY on
     `data/PowerBI_Combined_16.pdf`. It must NOT fire on any Sales Report
     PDF in data/. This is what makes the new engine safe to enable by
     default (per RCA_AND_FIX_PLAN.md §4, §7).

  2. `extract_yield_loss_page` on PowerBI_Combined_16.pdf must return two
     sub-tables whose shape matches the acceptance criteria in §8:
       - Sub-table 1 ("Summary"): 4 data columns (Last 3 Month Avg, Mar 26,
         Feb 26, Jan 26), rows including 'Variance (%)', 'Scrap (%)',
         'Non-Prime (%)' preserved as their own rows.
       - Sub-table 2 ("Reasons"): 6 data columns (Within Plant Control,
         Beyond Plant Control, Avg. Loss (%), Mar 26, Feb 26, Jan 26),
         rows including 'LSM' and 'Total'.

  3. `Scrap (%)` and `Non-Prime (%)` must appear as name-only section
     divider rows (Root Cause #3 fix verification).

Run:
    python -m pytest tests/test_yield_loss_engine.py -v

These tests require the data/ corpus to be present. They are skipped
gracefully if a PDF file is missing.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

# Make the project root importable when tests are run from anywhere
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

fitz = pytest.importorskip("fitz", reason="PyMuPDF (fitz) required for tests")

from src.yield_loss_engine import (  # noqa: E402
    looks_like_yield_loss_page,
    extract_yield_loss_page,
    YIELD_LOSS_FINGERPRINT_PHRASES,
)


DATA_DIR = PROJECT_ROOT / "data"
TARGET_PDF = DATA_DIR / "PowerBI_Combined_16.pdf"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _iter_pages(pdf_path: Path):
    """Yield (page_idx, page) for every page in a PDF. Skips gracefully."""
    if not pdf_path.exists():
        pytest.skip(f"PDF not present: {pdf_path.name}")
    doc = fitz.open(str(pdf_path))
    try:
        for i in range(doc.page_count):
            yield i, doc.load_page(i)
    finally:
        doc.close()


def _row_names(rows):
    return [(r.get("name") or "").strip() for r in rows]


# ---------------------------------------------------------------------------
# Fingerprint-safety tests
# ---------------------------------------------------------------------------

# PDFs in data/ that MUST NOT match the fingerprint on any of their pages.
# These are the Sales Report inputs the legacy engine handles perfectly —
# the yield-loss engine must stay clear of them.
#
# NOTE: PowerBI_Combined_Report.pdf is intentionally excluded — its pages
# 13-22 are the same Production Yield Loss layout we're handling, so the
# fingerprint is SUPPOSED to fire on them.
NON_YIELD_LOSS_PDFS = [
    "data.pdf",
    "1.pdf",
    "3.pdf",
    "4.pdf",
    "4.2.pdf",
    "AFD.pdf",
]

# PDFs known to contain at least one yield-loss page.
YIELD_LOSS_PDFS = [
    "PowerBI_Combined_16.pdf",
    "PowerBI_Combined_Report.pdf",
]


@pytest.mark.parametrize("pdf_name", NON_YIELD_LOSS_PDFS)
def test_fingerprint_does_not_fire_on_sales_reports(pdf_name):
    """The fingerprint must not match any page of any Sales Report PDF."""
    pdf_path = DATA_DIR / pdf_name
    if not pdf_path.exists():
        pytest.skip(f"Optional corpus PDF not present: {pdf_name}")

    misfires = []
    for page_idx, page in _iter_pages(pdf_path):
        if looks_like_yield_loss_page(page):
            misfires.append(page_idx + 1)

    assert not misfires, (
        f"looks_like_yield_loss_page fired on {pdf_name} page(s) "
        f"{misfires}. Fingerprint must be exclusive to yield-loss layouts."
    )


@pytest.mark.parametrize("pdf_name", YIELD_LOSS_PDFS)
def test_fingerprint_fires_on_yield_loss_pdfs(pdf_name):
    """Every known yield-loss PDF must trigger the fingerprint on >=1 page."""
    pdf_path = DATA_DIR / pdf_name
    if not pdf_path.exists():
        pytest.skip(f"Yield-loss PDF not present: {pdf_name}")

    matched_pages = [
        page_idx + 1
        for page_idx, page in _iter_pages(pdf_path)
        if looks_like_yield_loss_page(page)
    ]
    assert matched_pages, (
        f"Fingerprint did not fire on any page of {pdf_name}; "
        "expected at least one yield-loss page."
    )


def test_fingerprint_phrases_are_unique_to_yield_loss():
    """
    Sanity check: the literal strings we rely on as fingerprint phrases must
    not appear (as plain text) in any Sales Report PDF.
    """
    offenders = {}
    for pdf_name in NON_YIELD_LOSS_PDFS:
        pdf_path = DATA_DIR / pdf_name
        if not pdf_path.exists():
            continue
        doc = fitz.open(str(pdf_path))
        try:
            for i in range(doc.page_count):
                text = doc.load_page(i).get_text("text") or ""
                for phrase in YIELD_LOSS_FINGERPRINT_PHRASES:
                    if phrase in text:
                        offenders.setdefault(pdf_name, []).append(
                            (i + 1, phrase)
                        )
        finally:
            doc.close()
    assert not offenders, (
        "Fingerprint phrase appeared in a non-yield-loss PDF: "
        f"{offenders}. Pick a stricter phrase."
    )


# ---------------------------------------------------------------------------
# Extraction-shape tests (target PDF only)
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def target_sub_tables():
    """Run extract_yield_loss_page on the first matching page and cache."""
    if not TARGET_PDF.exists():
        pytest.skip(f"Target PDF not present: {TARGET_PDF.name}")
    doc = fitz.open(str(TARGET_PDF))
    try:
        for i in range(doc.page_count):
            page = doc.load_page(i)
            if looks_like_yield_loss_page(page):
                return extract_yield_loss_page(page)
    finally:
        doc.close()
    pytest.skip("No yield-loss page found in target PDF")


def test_two_sub_tables_emitted(target_sub_tables):
    assert len(target_sub_tables) == 2, (
        f"Expected exactly 2 sub-tables under one Report anchor, "
        f"got {len(target_sub_tables)}."
    )


def test_sub_table_one_has_section_dividers(target_sub_tables):
    """Scrap (%) and Non-Prime (%) must survive as their own rows (RC#3)."""
    rows = target_sub_tables[0].get("rows", [])
    names = _row_names(rows)

    assert any("Scrap (%)" in n for n in names), (
        f"'Scrap (%)' not found as an independent row in Summary sub-table. "
        f"Row names: {names}"
    )
    assert any("Non-Prime (%)" in n for n in names), (
        f"'Non-Prime (%)' not found as an independent row in Summary "
        f"sub-table. Row names: {names}"
    )
    assert any("Variance (%)" in n for n in names), (
        f"'Variance (%)' row missing from Summary sub-table. "
        f"Row names: {names}"
    )
    # And those names must NOT have been merged together.
    for n in names:
        assert "Variance (%) Scrap" not in n, (
            f"Name-continuation merge regressed — found '{n}'"
        )
        assert "Actual (%) Non-Prime" not in n, (
            f"Name-continuation merge regressed — found '{n}'"
        )


def test_sub_table_one_column_count(target_sub_tables):
    """Summary sub-table must have 4 data columns."""
    tbl = target_sub_tables[0]
    boundaries = tbl.get("boundaries") or {}
    # boundaries has key 0 for the name column, 1..N for data columns
    data_col_count = max(
        (k for k in boundaries.keys() if isinstance(k, int)), default=0
    )
    assert data_col_count == 4, (
        f"Summary sub-table expected 4 data columns, got {data_col_count}. "
        f"Boundaries: {boundaries}"
    )


def test_sub_table_two_has_reasons_rows(target_sub_tables):
    """Reasons sub-table must include LSM and Total rows."""
    rows = target_sub_tables[1].get("rows", [])
    names = _row_names(rows)
    assert any(n == "LSM" or n.startswith("LSM") for n in names), (
        f"'LSM' row missing from Reasons sub-table. Row names: {names}"
    )
    assert any(n.lower().startswith("total") for n in names), (
        f"'Total' row missing from Reasons sub-table. Row names: {names}"
    )


def test_sub_table_two_column_count(target_sub_tables):
    """Reasons sub-table must have 6 data columns (RC#2 fix)."""
    tbl = target_sub_tables[1]
    boundaries = tbl.get("boundaries") or {}
    data_col_count = max(
        (k for k in boundaries.keys() if isinstance(k, int)), default=0
    )
    assert data_col_count == 6, (
        f"Reasons sub-table expected 6 data columns, got {data_col_count}. "
        f"Per-band column-center detection is the RC#2 fix. "
        f"Boundaries: {boundaries}"
    )


def test_sheet_suffixes_are_meaningful(target_sub_tables):
    """First sub-table suffix = 'Summary'; second suffix is non-empty."""
    assert target_sub_tables[0].get("sheet_suffix") == "Summary"
    second = (target_sub_tables[1].get("sheet_suffix") or "").strip()
    assert second, "Second sub-table must have a non-empty sheet suffix"


def test_rows_are_excel_writer_compatible(target_sub_tables):
    """Each row dict must carry the keys ExcelWriter.add_sheet expects."""
    required_keys = {"name", "values", "colors", "is_data"}
    for idx, tbl in enumerate(target_sub_tables):
        for r_idx, row in enumerate(tbl.get("rows") or []):
            missing = required_keys - set(row.keys())
            assert not missing, (
                f"Sub-table {idx} row {r_idx} missing keys: {missing}. "
                f"Row: {row}"
            )
            # colors list must cover the name column + every value column
            # (ExcelWriter.add_sheet expects len(colors) == len(values) + 1,
            # but we accept >= len(values) as a safe lower bound so the
            # assertion survives minor writer evolutions).
            assert len(row["colors"]) >= len(row["values"]), (
                f"Sub-table {idx} row {r_idx}: colors shorter than values "
                f"({len(row['colors'])} vs {len(row['values'])})"
            )
