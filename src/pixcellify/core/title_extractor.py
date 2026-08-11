# ──────────────────────────────────────────────────────────────
#  Pixcellify — Title Extractor
# ──────────────────────────────────────────────────────────────
"""
Extracts the report title and derives the Excel sheet name
from the top banner of the screenshot image.
"""

from __future__ import annotations

import re

import cv2
import numpy as np
import pytesseract

from pixcellify.config import TESSERACT_CMD

pytesseract.pytesseract.tesseract_cmd = TESSERACT_CMD


def extract_title_and_sheet(
    image: np.ndarray,
    header_y: int,
    template_id: str = "sales_report",
) -> tuple[str, str]:
    """Return ``(title, sheet_name)`` from the top banner.

    The title is dark text on a light-gray (or light-blue) background,
    located in approximately the top 4–7 % of the image.

    Parameters
    ----------
    image : np.ndarray
        Full BGR image.
    header_y : int
        Pixel-y of the table header row (upper bound for the banner).
    template_id : str
        Either ``"sales_report"`` (default, original behaviour) or
        ``"production_report"`` — selects the regex / sheet-name flow.
    """
    h, w = image.shape[:2]

    if template_id == "crm_plan_vs_actual":
        return _extract_crm_title(image, header_y)

    if template_id in ("production_report", "production_linewise_report"):
        # PROD banner: top ~7% of the image, central 70% horizontally
        # (skip the left "Report - 1.01" pill and the right "As On"
        # date box). Title text is dark on light-blue background.
        title_y_end = min(int(h * 0.075), header_y) if header_y else int(h * 0.075)
        title_y_end = max(title_y_end, 25)
        x_start = int(w * 0.18)
        x_end = int(w * 0.82)
    else:
        title_y_end = min(65, int(h * 0.045), header_y)
        x_start = int(w * 0.13)  # skip logo
        x_end = int(w * 0.98)

    region = image[3:title_y_end, x_start:x_end]

    if region.size == 0:
        if template_id == "production_linewise_report":
            return "Production Line-Wise Report", "Production Line-Wise 1.02"
        if template_id == "production_report":
            return "Production Report", "Production Report 1.01"
        return "SALES REPORT", "Sheet1"

    gray = cv2.cvtColor(region, cv2.COLOR_BGR2GRAY)
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    if np.mean(binary) < 128:
        binary = 255 - binary

    scaled = cv2.resize(binary, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    padded = cv2.copyMakeBorder(scaled, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255)

    keyword_set = (
        ("PRODUCTION", "REPORT")
        if template_id in ("production_report", "production_linewise_report")
        else ("SALES", "REPORT")
    )

    best_text = ""
    for psm in [7, 6]:
        raw = pytesseract.image_to_string(padded, config=f"--psm {psm} --oem 3").strip()
        if psm == 6 and "\n" in raw:
            for line in raw.split("\n"):
                line = line.strip()
                if any(kw in line.upper() for kw in keyword_set):
                    raw = line
                    break
        if any(kw in raw.upper() for kw in keyword_set) and len(raw) > len(best_text):
            best_text = raw

    if not best_text:
        for psm in [7, 6]:
            raw = pytesseract.image_to_string(padded, config=f"--psm {psm} --oem 3").strip()
            if psm == 6 and "\n" in raw:
                raw = raw.split("\n")[0].strip()
            if len(raw) > len(best_text):
                best_text = raw

    if template_id == "production_linewise_report":
        title = _clean_prod_linewise_title(best_text)
        sheet = "Production Line-Wise 1.02"
        return title, sheet

    if template_id == "production_report":
        title = _clean_prod_title(best_text)
        sheet = "Production Report 1.01"
        return title, sheet

    title = _clean_title(best_text)
    sheet = _derive_sheet_name(title)
    return title, sheet


# ── Helpers ──────────────────────────────────────────────────

def _clean_title(raw: str) -> str:
    """Normalise OCR'd title to match ground-truth format."""
    t = raw.strip()
    t = re.sub(r"\s*Summary\s*$", "", t, flags=re.IGNORECASE)
    t = re.sub(r"(\d+)/(\d+)/(\d+)", r"\1-\2-\3", t)
    t = re.sub(r"[|;,]$", "", t).strip()
    t = re.sub(r"^[|;,.\s]+", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r"-\s*\.", "-", t)
    t = re.sub(r"\.\s*-", "-", t)
    return t


def _derive_sheet_name(title: str) -> str:
    """Derive a short Excel sheet name from the cleaned title."""
    match = re.search(
        r"SALES\s+REPORT\s*[-\u2013\u2014]\s*(.+?)\s+as\s+on",
        title,
        re.IGNORECASE,
    )
    if match:
        name = match.group(1).strip()
        name = re.sub(r"\s*-\s*", "-", name)
        return name.strip(" -")
    return "Sheet1"


def _clean_prod_title(raw: str) -> str:
    """Normalise OCR'd Production-Report banner text.

    The PROD banner only carries the centre title (left badge and
    right "As On" date are excluded by the cropping window), so we
    just normalise whitespace and force the canonical capitalisation
    ``"Production Report"`` if the keyword pair is present.
    """
    t = re.sub(r"\s+", " ", raw or "").strip()
    if re.search(r"PRODUCTION\s+REPORT", t, re.IGNORECASE):
        return "Production Report"
    return t or "Production Report"


# ── CRM Plan-vs-Actual helpers ──────────────────────────────

_CRM_TITLE_CFG = "--psm 7 --oem 3"
_CRM_DATE_CFG = (
    "--psm 7 --oem 3 -c tessedit_char_whitelist=0123456789/-"
)


def _extract_crm_title(image: np.ndarray, header_y: int) -> tuple[str, str]:
    """Extract title + sheet name for the CRM Plan-vs-Actual template.

    Banner layout (green ``#DAF2D0`` band, single grid row ~29px):
        ┌──────────────────────────────┬─────────────┐
        │ CRM-6 Plan vs Actual         │ 04/05/2026  │
        └──────────────────────────────┴─────────────┘
                       (cols 0-3)            (col 4)

    OCR'd separately so the title's text doesn't contaminate the
    date's digit recognition and vice versa.
    """
    h, w = image.shape[:2]

    # Banner is the first ~3% of the image (one grid row); cap at header_y.
    y_end = int(h * 0.035)
    if header_y and 0 < header_y < y_end:
        y_end = header_y
    y_end = max(y_end, 22)

    # Left ~72% is the title cell, right ~28% is the date cell.
    title_crop = image[1 : y_end - 1, 5 : int(w * 0.72)]
    date_crop = image[1 : y_end - 1, int(w * 0.72) : w - 2]

    raw_title = _ocr_banner(title_crop, _CRM_TITLE_CFG)
    raw_date = _ocr_banner(date_crop, _CRM_DATE_CFG)

    title_clean = _clean_crm_title(raw_title)
    date_clean = _clean_crm_date(raw_date)

    if date_clean:
        full_title = f"{title_clean}  {date_clean}"
    else:
        full_title = title_clean

    sheet = _derive_crm_sheet(title_clean, date_clean)
    return full_title, sheet


def _ocr_banner(region: np.ndarray, config: str) -> str:
    """Generic banner OCR — Otsu + 3× upscale + padding + multi-PSM retry."""
    if region.size == 0:
        return ""
    gray = cv2.cvtColor(region, cv2.COLOR_BGR2GRAY)
    _, binary = cv2.threshold(
        gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU,
    )
    if np.mean(binary) < 128:
        binary = 255 - binary
    scaled = cv2.resize(binary, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    padded = cv2.copyMakeBorder(
        scaled, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255,
    )
    best = ""
    for psm_cfg in (config, config.replace("--psm 7", "--psm 6")):
        try:
            raw = pytesseract.image_to_string(padded, config=psm_cfg).strip()
            if raw and len(raw) > len(best):
                best = raw
        except Exception:
            continue
    return best


def _clean_crm_title(raw: str) -> str:
    """Normalise OCR'd CRM banner title."""
    t = re.sub(r"\s+", " ", (raw or "").strip())
    # Strip leading/trailing punctuation noise
    t = re.sub(r"^[|;,.\s]+", "", t)
    t = re.sub(r"[|;,]+$", "", t).strip()
    # Common OCR fixes
    t = re.sub(r"\bCRM\s+(\d)", r"CRM-\1", t)        # "CRM 6" → "CRM-6"
    t = re.sub(r"\bPlan\s+vs\s+Actual\b", "Plan vs Actual",
               t, flags=re.IGNORECASE)
    t = re.sub(r"\bPIan\b", "Plan", t)               # I vs l confusion
    t = re.sub(r"\bvs\.\s+", "vs ", t)
    if not t or "Plan vs Actual" not in t:
        # Fall back to canonical name if OCR badly garbled
        m = re.match(r"\b(CRM-?\d)\b", t)
        prefix = m.group(1) if m else "CRM-6"
        t = f"{prefix} Plan vs Actual"
    return t


def _clean_crm_date(raw: str) -> str:
    """Normalise the date cell to ``dd/mm/yyyy`` form."""
    d = re.sub(r"[^0-9/]", "", (raw or "").strip())
    if not d:
        return ""
    # Common OCR artefacts: collapsed slashes like "01052026" or "01/052026"
    m = re.fullmatch(r"(\d{1,2})/?(\d{1,2})/?(\d{2,4})", d)
    if m:
        dd, mm, yyyy = m.groups()
        if len(yyyy) == 2:
            yyyy = "20" + yyyy
        return f"{dd.zfill(2)}/{mm.zfill(2)}/{yyyy}"
    # If the canonical pattern is already present, keep it as-is
    if re.fullmatch(r"\d{1,2}/\d{1,2}/\d{2,4}", d):
        return d
    return d  # last resort: whatever the OCR gave us


def _derive_crm_sheet(title: str, date: str) -> str:
    """Derive a 31-char Excel sheet name from CRM title + date.

    Output shape: ``"CRM-6 Prd 4 May 2026"`` matching the user's
    existing file-naming convention.
    """
    # Extract CRM-N prefix from title (default CRM-6 if missing)
    m = re.search(r"(CRM-?\d+)", title or "")
    prefix = m.group(1).replace(" ", "-") if m else "CRM-6"
    prefix = re.sub(r"^CRM(\d)", r"CRM-\1", prefix)

    if not date:
        return f"{prefix} Plan vs Actual"[:31]

    # Parse dd/mm/yyyy
    dm = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{2,4})", date)
    if not dm:
        return f"{prefix} {date}"[:31]
    dd, mm, yyyy = int(dm.group(1)), int(dm.group(2)), dm.group(3)
    if len(yyyy) == 2:
        yyyy = "20" + yyyy
    months = ["", "Jan", "Feb", "Mar", "Apr", "May", "Jun",
              "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    if not 1 <= mm <= 12:
        return f"{prefix} {date}"[:31]
    return f"{prefix} Prd {dd} {months[mm]} {yyyy}"[:31]


def extract_prod_as_on_date(
    image: np.ndarray,
    fallback: str = "21 Apr",
) -> str:
    """OCR the 'As On dd/mm/yyyy' box in the top-right corner of a
    Production Report image and return the date formatted as
    ``"DD Mon"`` to use as the dynamic column-4 header.

    The "As On" box is large and renders cleanly compared to the tiny
    two-line column-4 header itself ("03"/"May" stacked) which OCRs
    very unreliably. Reading the source-of-truth date once and
    reformatting is more robust than fighting tiny-text OCR.

    Returns the *fallback* string unchanged if:
      * The image is too small,
      * No date pattern can be parsed, or
      * The parsed date fails sanity checks (day 1-31, month 1-12).

    This means existing PROD images continue to produce ``"21 Apr"``
    on any OCR failure → no regression possible.
    """
    if image is None or image.size == 0:
        return fallback
    h, w = image.shape[:2]
    if h < 30 or w < 100:
        return fallback

    # Crop the top-right corner (≈ 10% of height × 17% of width).
    y_end = max(int(h * 0.10), 30)
    x_start = int(w * 0.83)
    box = image[0:y_end, x_start:w]
    if box.size == 0:
        return fallback

    try:
        gray = cv2.cvtColor(box, cv2.COLOR_BGR2GRAY)
        _, binary = cv2.threshold(
            gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU,
        )
        if np.mean(binary) < 128:
            binary = 255 - binary
        scaled = cv2.resize(
            binary, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC,
        )
        padded = cv2.copyMakeBorder(
            scaled, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255,
        )
    except Exception:
        return fallback

    months = ["", "Jan", "Feb", "Mar", "Apr", "May", "Jun",
              "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    date_re = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{2,4})")

    # Whitelist: digits, slash, the literal "As On" letters, and space.
    # Trying several PSMs catches both layouts (label + date as one
    # block vs. two separate text rows in the box).
    char_whitelist = "0123456789/-AsOn "
    for psm in (6, 4, 7, 11):
        cfg = (
            f"--psm {psm} --oem 3 -c "
            f"tessedit_char_whitelist={char_whitelist}"
        )
        try:
            raw = pytesseract.image_to_string(padded, config=cfg)
        except Exception:
            continue
        m = date_re.search(raw or "")
        if not m:
            continue
        try:
            dd = int(m.group(1))
            mm = int(m.group(2))
        except (TypeError, ValueError):
            continue
        if not (1 <= dd <= 31 and 1 <= mm <= 12):
            continue
        return f"{dd:02d} {months[mm]}"

    return fallback


def _clean_prod_linewise_title(raw: str) -> str:
    """Normalise OCR'd Production Line-Wise Report banner text.

    The banner carries the title between the left badge and right
    date box. We normalise whitespace and force the canonical
    capitalisation if the keyword group is present.
    """
    t = re.sub(r"\s+", " ", raw or "").strip()
    # Strip dot-leader and other OCR artefacts from ends
    t = re.sub(r"^[.\s]+|[.\s]+$", "", t)
    if re.search(r"PRODUCTION\s+LINE[\s\-]*WISE\s+REPORT", t, re.IGNORECASE):
        return "Production Line-Wise Report"
    return t or "Production Line-Wise Report"
