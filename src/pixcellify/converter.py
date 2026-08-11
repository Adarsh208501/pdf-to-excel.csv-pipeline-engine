# ──────────────────────────────────────────────────────────────
#  Pixcellify — Pipeline Orchestrator (template-aware)
# ──────────────────────────────────────────────────────────────
"""
High-level ``PixcellifyConverter`` class that chains every stage
of the image-to-Excel pipeline.

The orchestrator detects which report template the image follows
and dispatches to the matching pipeline path:

  * ``"sales_report"``      — original SALES pipeline (unchanged).
  * ``"production_report"`` — Power-BI Production-Report pipeline.

The SALES path is **byte-for-byte identical** to the locked v2.4.0
implementation. The PROD path is additive.
"""

from __future__ import annotations

import os
import re
from typing import Any, List, Tuple

import cv2
import numpy as np

from pixcellify.config import (
    PipelineConfig, get_template, TemplateSpec,
)
from pixcellify.core.grid_detector import detect_table_grid, split_tall_rows
from pixcellify.core.header_finder import find_header_row
from pixcellify.core.title_extractor import (
    extract_title_and_sheet, extract_prod_as_on_date,
)
from pixcellify.core.ocr_engine import (
    ocr_zone, ocr_number, ocr_percentage, ocr_text, ocr_fraction,
    ocr_signed_number, ocr_multiline_text, ocr_date, _cell_has_content,
)
from pixcellify.core.color_engine import (
    detect_cell_color, detect_row_color, detect_col_h_color,
    detect_cell_color_strict, detect_yellow_gold, detect_peach,
    sample_bg_rgb, median_rgb, rgb_to_excel_hex,
)
from pixcellify.core.excel_writer import generate_excel
from pixcellify.core.structural_validator import validate_and_correct
from pixcellify.core.template_detector import detect_template


# ── CRM Plan-vs-Actual module-level helpers ───────────────────

def _crm_clean_remark(text: str) -> str:
    """Post-process the multi-line Remark OCR output.

    Tesseract on the italic black text in the source image consistently
    misreads ``"b)"`` → ``"9)"`` / ``"|)"`` and ``"c)"`` → ``">)"`` /
    ``"€)"`` at the start of bullet lines, and replaces some
    closing parens with ``"}"``. We fix those at line-start only,
    so legitimate ``")"``/``"9"``/``">"`` mid-line are untouched.
    """
    if not text:
        return ""

    fixed_lines = []
    bullet_counter = 0
    for line in text.splitlines():
        stripped = line.lstrip()
        indent = line[: len(line) - len(stripped)]

        # ── Bullet-letter restoration ──────────────────────
        # OCR reliably reads "a)" but tends to mis-read "b)" → "9)" /
        # "|)" and "c)" → ">)" / "€)". After seeing the first "a)",
        # any subsequent line beginning with <non-letter> followed by
        # ")" / "}" / "]" is treated as the next bullet in sequence.
        if stripped.startswith("a)"):
            bullet_counter = 1
        elif bullet_counter > 0 and re.match(
                r"^[^A-Za-z\s][\)\}\]]", stripped):
            bullet_counter += 1
            letter = "abcdefghij"[min(bullet_counter - 1, 9)]
            stripped = letter + ")" + stripped[2:]
        elif stripped.startswith(("1.", "2.", "3.")):
            bullet_counter = 0
        elif re.match(r"^[A-Z]", stripped) and "Remark" in stripped:
            bullet_counter = 0

        # ── General cleanup (applied to EVERY line) ─────────
        # Trailing "}" or "]" — common Tesseract mis-read of ")".
        stripped = re.sub(r"\}", ")", stripped)
        stripped = re.sub(r"(\d)\]", r"\1)", stripped)
        # Smart-quote noise: U+FFFD (replacement) → straight apostrophe
        stripped = stripped.replace("�", "'").replace("’", "'")
        fixed_lines.append(indent + stripped)

    return "\n".join(fixed_lines)


def _crm_classify_row_kind(date_value: str, row_cells: list) -> str:
    """Return ``"subtotal"`` for MTD-coloured rows, else ``"average"``
    for the Average label, else ``"data"``."""
    label = (date_value or "").upper().strip()
    if label == "MTD":
        return "subtotal"
    if "AVERAGE" in label:
        return "average"

    # Fallback: sample the first cell's background — if it's
    # noticeably bluish, treat as subtotal even if OCR mis-read
    # the "MTD" text.
    if row_cells:
        cell = row_cells[0]
        h, w = cell.shape[:2]
        if h >= 4 and w >= 4:
            my, mx = max(2, h // 4), max(2, w // 4)
            center = cell[my:h - my, mx:w - mx]
            if center.size:
                rgb = cv2.cvtColor(center, cv2.COLOR_BGR2RGB)
                r = float(np.percentile(rgb[:, :, 0], 80))
                g = float(np.percentile(rgb[:, :, 1], 80))
                b = float(np.percentile(rgb[:, :, 2], 80))
                # CRM MTD blue is roughly RGB(131, 204, 235)
                if 100 <= r <= 180 and 180 <= g <= 230 and 210 <= b <= 250:
                    return "subtotal"
    return "data"


class PixcellifyConverter:
    """Converts structured tabular report screenshots into formatted
    Excel workbooks.

    Parameters
    ----------
    config : PipelineConfig, optional
        Pipeline tuning parameters (border sizes, thresholds, etc.).
        When ``config.template_id`` is left at its default
        (``"sales_report"``) the converter still runs template
        auto-detection on the image — the explicit setting is only
        a forced override for callers who already know the template.
    verbose : bool
        If ``True`` (default), print progress messages to stdout.
    """

    def __init__(
        self,
        config: PipelineConfig | None = None,
        verbose: bool = True,
    ) -> None:
        self.cfg = config or PipelineConfig()
        self.verbose = verbose

    # ── Public API ───────────────────────────────────────────

    def convert(
        self,
        image_path: str,
        output_path: str,
    ) -> Tuple[List[List[Any]], List[List[str]]]:
        """Run the full conversion pipeline."""
        self._log(f"\n{'=' * 60}")
        self._log(f"  Processing: {os.path.basename(image_path)}")
        self._log(f"{'=' * 60}")

        image = cv2.imread(image_path)
        if image is None:
            raise FileNotFoundError(f"Cannot read image: {image_path}")
        img_h, img_w = image.shape[:2]
        self._log(f"  Image size: {img_w} x {img_h}")

        # ── Template detection ─────────────────────────────────
        template_id = detect_template(image, self.cfg)
        self._log(f"  Template:   {template_id}")

        spec = get_template(template_id)

        # Build a per-template effective cfg without losing any
        # OCR/grid tunables the caller may have customised.
        eff_cfg = PipelineConfig(
            template_id=template_id,
            min_grid_rows=self.cfg.min_grid_rows,
            target_cols=spec.target_cols,
            target_data_rows=spec.target_data_rows,
            h_line_pct=self.cfg.h_line_pct,
            v_line_pct=self.cfg.v_line_pct,
            header_height_ratio=self.cfg.header_height_ratio,
            header_min_regular=self.cfg.header_min_regular,
            split_threshold_ratio=self.cfg.split_threshold_ratio,
            ocr_scale_target=self.cfg.ocr_scale_target,
            ocr_border_px=self.cfg.ocr_border_px,
            ocr_padding=self.cfg.ocr_padding,
            white_brightness=self.cfg.white_brightness,
            white_max_sat=self.cfg.white_max_sat,
            pct_columns=spec.pct_columns,
            cond_orange_max=self.cfg.cond_orange_max,
            cond_red_max=self.cfg.cond_red_max,
        )

        if template_id == "crm_plan_vs_actual":
            return self._convert_crm(image, output_path, eff_cfg, spec)
        if template_id in ("production_report", "production_linewise_report"):
            return self._convert_production(image, output_path, eff_cfg, spec)
        return self._convert_sales(image, output_path, eff_cfg)

    # ── SALES pipeline (unchanged behaviour) ────────────────

    def _convert_sales(
        self,
        image: np.ndarray,
        output_path: str,
        cfg: PipelineConfig,
    ) -> Tuple[List[List[Any]], List[List[str]]]:
        # 1. Grid detection
        row_bounds, col_bounds = detect_table_grid(image, cfg)
        self._log(f"  Raw grid: {len(row_bounds)-1} rows x {len(col_bounds)-1} cols")

        # 2. Header detection
        header_idx = find_header_row(image, row_bounds, col_bounds, cfg)
        n_data = len(row_bounds) - 1 - header_idx - 1
        self._log(f"  Header at grid row: {header_idx}")
        self._log(f"  Data rows below header: {n_data} (expected {cfg.target_data_rows})")

        # 3. Title extraction
        title, sheet_name = extract_title_and_sheet(
            image, row_bounds[header_idx], template_id="sales_report"
        )
        self._log(f"  Title: {title}")
        self._log(f"  Sheet: {sheet_name}")

        # 4. Weak-gridline recovery (split tall rows)
        row_bounds = split_tall_rows(image, row_bounds, header_idx, cfg)
        n_data = len(row_bounds) - 1 - header_idx - 1
        self._log(f"  Data rows after split: {n_data} (expected {cfg.target_data_rows})")

        # 5. Per-cell OCR
        self._log("  Extracting cell data via OCR...")
        data_rows, detected_colors, col_h_colors, col_k_colors = self._extract_cells_sales(
            image, row_bounds, col_bounds, header_idx, cfg,
        )
        self._log(f"  Extracted {len(data_rows)} data rows (expected {cfg.target_data_rows})")

        # 6. Structural validation
        n_fixes = validate_and_correct(data_rows, cfg, verbose=self.verbose)
        if n_fixes:
            self._log(f"  Structural validator applied {n_fixes} corrections")

        # 6b. Targeted re-OCR
        n_reocr = self._targeted_reocr(
            data_rows, image, row_bounds, col_bounds, header_idx, cfg,
        )
        if n_reocr:
            self._log(f"  Targeted re-OCR applied {n_reocr} corrections")
            n_fixes2 = validate_and_correct(data_rows, cfg, verbose=False)
            if n_fixes2 and self.verbose:
                self._log(f"  Post-reocr validator applied {n_fixes2} corrections")

        # 7. Generate Excel
        generate_excel(
            output_path, title, sheet_name, data_rows, detected_colors,
            cfg, col_h_colors, col_k_colors,
        )
        self._log(f"  [OK] Saved: {output_path}")
        return data_rows, detected_colors

    def _extract_cells_sales(
        self,
        image: np.ndarray,
        row_bounds,
        col_bounds,
        header_idx: int,
        cfg: PipelineConfig,
    ) -> Tuple[List[List[Any]], List[List[str]], List[str], List[str]]:
        """OCR every cell below the header row (SALES path)."""
        data_rows: List[List[Any]] = []
        detected_colors: List[List[str]] = []
        col_h_colors: List[str] = []
        col_k_colors: List[str] = []
        pct_cols = set(cfg.pct_columns)

        for r in range(header_idx + 1, len(row_bounds) - 1):
            y1, y2 = row_bounds[r], row_bounds[r + 1]
            row_data: List[Any] = []
            row_cell_images: List[np.ndarray] = []

            for c in range(min(len(col_bounds) - 1, cfg.target_cols)):
                x1, x2 = col_bounds[c], col_bounds[c + 1]
                cell_img = image[y1:y2, x1:x2]
                row_cell_images.append(cell_img)

                if c == 0:
                    value = ocr_zone(cell_img)
                elif c in pct_cols:
                    value = ocr_percentage(cell_img)
                else:
                    value = ocr_number(cell_img)

                row_data.append(value)

            row_color = detect_row_color(row_cell_images)

            col_h_color = "none"
            if len(row_cell_images) > 7:
                col_h_color = detect_col_h_color(row_cell_images[7])
            col_h_colors.append(col_h_color)

            col_k_color = "none"
            if len(row_cell_images) > 10:
                col_k_color = detect_col_h_color(row_cell_images[10])
                if col_k_color == "none":
                    col_k_color = detect_cell_color_strict(row_cell_images[10])
            col_k_colors.append(col_k_color)

            row_colors = [row_color] * len(row_data)

            while len(row_data) < cfg.target_cols:
                row_data.append(0)
                row_colors.append(row_color)

            data_rows.append(row_data)
            detected_colors.append(row_colors)

            if self.verbose and len(data_rows) <= 5:
                zone = str(row_data[0])
                print(f"    R{len(data_rows):02d}: {zone:25s} | {row_data[1:]}")

        return data_rows, detected_colors, col_h_colors, col_k_colors

    # ── PRODUCTION pipeline (new) ──────────────────────────

    def _convert_production(
        self,
        image: np.ndarray,
        output_path: str,
        cfg: PipelineConfig,
        spec: TemplateSpec,
    ) -> Tuple[List[List[Any]], List[List[str]]]:
        # 1. Grid detection
        row_bounds, col_bounds = detect_table_grid(image, cfg)
        self._log(f"  Raw grid: {len(row_bounds)-1} rows x {len(col_bounds)-1} cols")

        # 2. Header detection
        header_idx = find_header_row(image, row_bounds, col_bounds, cfg)

        # 2b. Multi-row header: some templates (e.g. PROD-LINEWISE)
        #     have a header band split across 2+ grid rows. Advance
        #     header_idx past any consecutive blue rows so that
        #     header-continuation rows don't leak into data.
        #     Safe for PROD (new3): its header is a single tall row
        #     so _row_has_blue_bg on header_idx+1 returns False → no skip.
        from pixcellify.core.header_finder import _row_has_blue_bg
        while (header_idx + 1 < len(row_bounds) - 1
               and _row_has_blue_bg(image, row_bounds, col_bounds, header_idx + 1)):
            header_idx += 1
            self._log(f"  Skipping header-continuation row {header_idx}")

        n_data = len(row_bounds) - 1 - header_idx - 1
        self._log(f"  Header at grid row: {header_idx}")
        self._log(f"  Data rows below header: {n_data} (expected {cfg.target_data_rows})")

        # 3. Title extraction
        title, sheet_name = extract_title_and_sheet(
            image, row_bounds[header_idx], template_id=cfg.template_id,
        )
        self._log(f"  Title: {title}")
        self._log(f"  Sheet: {sheet_name}")

        # 4. Weak-gridline recovery
        row_bounds = split_tall_rows(image, row_bounds, header_idx, cfg)
        n_data = len(row_bounds) - 1 - header_idx - 1
        self._log(f"  Data rows after split: {n_data}")

        # 5. Per-cell OCR (PROD) + per-cell color sampling
        self._log("  Extracting cell data via OCR (production)…")
        (
            data_rows, detected_colors, col_specials,
            runtime_colors,
        ) = self._extract_cells_production(
            image, row_bounds, col_bounds, header_idx, cfg, spec,
        )
        self._log(f"  Extracted {len(data_rows)} data rows")
        if runtime_colors:
            for k, v in runtime_colors.items():
                self._log(f"    runtime color {k:14s}= #{v[2:]}")

        # 6. Structural validation
        n_fixes = validate_and_correct(data_rows, cfg, verbose=self.verbose)
        if n_fixes:
            self._log(f"  Structural validator applied {n_fixes} corrections")

        # 6b. Targeted re-OCR (constraint-driven)
        if spec.run_targeted_reocr:
            n_reocr = self._targeted_reocr_linewise(
                data_rows, image, row_bounds, col_bounds,
                header_idx, cfg, spec,
            )
            if n_reocr:
                self._log(f"  Targeted re-OCR applied {n_reocr} corrections")
                # Re-run validator after re-OCR in case new values
                # unlock previously-ambiguous fixes.
                n2 = validate_and_correct(data_rows, cfg, verbose=False)
                if n2 and self.verbose:
                    self._log(f"  Post-reocr validator applied {n2} corrections")

        # 6c. Dynamic column-4 date header (PROD only; LINEWISE col 4
        #     is the static "Var" label so we leave it alone).
        if cfg.template_id == "production_report":
            fallback_header = spec.headers[3]   # canonical "21 Apr"
            dyn_date = extract_prod_as_on_date(
                image, fallback=fallback_header,
            )
            if dyn_date and dyn_date != fallback_header:
                self._log(
                    f"  Dynamic col-4 header: "
                    f"{fallback_header!r} -> {dyn_date!r}"
                )
                col_specials["__dynamic_header_3__"] = dyn_date

        # 7. Generate Excel
        generate_excel(
            output_path, title, sheet_name, data_rows, detected_colors,
            cfg, None, None,
            col_specials=col_specials,
            runtime_colors=runtime_colors,
        )
        self._log(f"  [OK] Saved: {output_path}")
        return data_rows, detected_colors

    def _extract_cells_production(
        self,
        image: np.ndarray,
        row_bounds,
        col_bounds,
        header_idx: int,
        cfg: PipelineConfig,
        spec: TemplateSpec,
    ):
        """OCR every cell below the header row (PROD path).

        While extracting cells we ALSO sample the actual background
        RGB of every yellow MTD/D cell, peach L Mnth cell, and full-row
        light-blue subtotal cell. The medians become the runtime colour
        overrides — pixel-accurate match to the source image.
        """
        data_rows: List[List[Any]] = []
        detected_colors: List[List[str]] = []

        pct_cols = set(spec.pct_columns)
        text_cols = set(spec.text_columns)
        fraction_cols = set(spec.fraction_columns)
        yellow_cols = set(spec.yellow_cond_cols)
        peach_cols = set(spec.peach_cond_cols)
        signed_cols = set(getattr(spec, 'signed_columns', ()))
        sample_cols = list(spec.row_color_sample_cols)
        subtotal_zones = set(spec.subtotal_zones)
        n_cols = spec.target_cols

        # col_specials[col_idx] -> list of per-row override colour names
        col_specials: dict[int, list[str]] = {
            c: [] for c in (yellow_cols | peach_cols)
        }

        # Colour samples (raw RGB triples) collected per category
        yellow_samples: list[tuple[int, int, int]] = []
        peach_samples: list[tuple[int, int, int]] = []
        subtotal_samples: list[tuple[int, int, int]] = []

        # Sample the header row (row 2 dark blue) once.
        header_blue_rgb: tuple[int, int, int] | None = None
        if 0 <= header_idx < len(row_bounds) - 1:
            hy1, hy2 = row_bounds[header_idx], row_bounds[header_idx + 1]
            # Use a non-text column window so dark text strokes don't
            # bias the 95th-percentile background read. Cols 2 and 3
            # ("T", "21 Apr") are narrow numeric headers — safe.
            for c_h in (2, 3, 4):
                if c_h + 1 < len(col_bounds):
                    hx1, hx2 = col_bounds[c_h], col_bounds[c_h + 1]
                    sample = sample_bg_rgb(image[hy1:hy2, hx1:hx2], percentile=50)
                    # Header is DARK on white text → use median (50th
                    # percentile) so dark background dominates over
                    # bright text strokes.
                    if sample is not None:
                        header_blue_rgb = sample
                        break

        for r in range(header_idx + 1, len(row_bounds) - 1):
            y1, y2 = row_bounds[r], row_bounds[r + 1]
            row_data: List[Any] = []
            row_cell_images: List[np.ndarray] = []

            for c in range(min(len(col_bounds) - 1, n_cols)):
                x1, x2 = col_bounds[c], col_bounds[c + 1]
                cell_img = image[y1:y2, x1:x2]
                row_cell_images.append(cell_img)

                if c == 0:
                    value = ocr_zone(
                        cell_img,
                        zones=spec.known_zones,
                        aliases=spec.zone_aliases,
                    )
                elif c in text_cols:
                    value = ocr_text(cell_img)
                elif c in pct_cols:
                    value = ocr_percentage(cell_img)
                elif c in fraction_cols:
                    value = ocr_fraction(cell_img)
                elif c in signed_cols:
                    value = ocr_signed_number(cell_img)
                else:
                    value = ocr_number(cell_img)

                row_data.append(value)

            # Row colour: sample non-conditional cells only
            row_color = detect_row_color(
                row_cell_images, sample_indices=sample_cols
            )

            zone_label = str(row_data[0]) if row_data else ""
            is_subtotal = zone_label in subtotal_zones

            # ── Subtotal auto-correction ──────────────────────────
            # Ground truth: if the IMAGE shows a light-blue row
            # (subtotal fill), but OCR produced a non-subtotal zone
            # name (e.g. "HR Trimming-1" when "..." was misread as
            # "-1"), override the zone label to the best-matching
            # subtotal.  The pixel colour never lies.
            if not is_subtotal and row_color == "light_blue" and zone_label:
                # Find subtotal zone sharing the longest prefix
                best_sub = None
                best_prefix_len = 0
                zone_upper = zone_label.upper()
                for sub in subtotal_zones:
                    sub_upper = sub.upper()
                    # Find common prefix length (word-level)
                    sub_base = sub_upper.replace(" TOTAL", "").strip()
                    zone_base = zone_upper.split("-")[0].split("(")[0].strip()
                    if sub_base and zone_base and sub_base.startswith(zone_base[:5]):
                        plen = len(zone_base)
                        if plen > best_prefix_len:
                            best_prefix_len = plen
                            best_sub = sub
                if best_sub:
                    if self.verbose:
                        print(f"    SUBTOTAL-FIX: '{zone_label}' → '{best_sub}' "
                              f"(row color=light_blue)")
                    zone_label = best_sub
                    row_data[0] = best_sub
                    is_subtotal = True

            # Per-column overrides for yellow / peach conditional fills.
            # ALSO collect RGB samples for runtime colour calibration.
            for col_idx in yellow_cols:
                if col_idx < len(row_cell_images):
                    cell_img = row_cell_images[col_idx]
                    cls = detect_yellow_gold(cell_img)
                    # Fallback: if detect_yellow_gold misses (new4 has
                    # a lighter shade), try the general classifier
                    if cls == "none" and not is_subtotal:
                        from pixcellify.core.color_engine import detect_cell_color
                        gen = detect_cell_color(cell_img)
                        if gen == "yellow_gold":
                            cls = "yellow_gold"
                    col_specials[col_idx].append(cls)
                    # Sample background RGB from ALL non-subtotal data
                    # cells in the column (even if detection missed) so
                    # runtime_colors always reflects the true image shade.
                    if not is_subtotal:
                        s = sample_bg_rgb(cell_img, percentile=95)
                        if s is not None:
                            yellow_samples.append(s)
                else:
                    col_specials[col_idx].append("none")

            for col_idx in peach_cols:
                if col_idx < len(row_cell_images):
                    cell_img = row_cell_images[col_idx]
                    cls = detect_peach(cell_img)
                    col_specials[col_idx].append(cls)
                    if not is_subtotal:
                        s = sample_bg_rgb(cell_img, percentile=95)
                        if s is not None:
                            peach_samples.append(s)
                else:
                    col_specials[col_idx].append("none")

            # Subtotal rows: sample several non-text cells to nail
            # the exact light-blue used by the source image.
            if is_subtotal:
                for c_sub in sample_cols:
                    if c_sub < len(row_cell_images):
                        s = sample_bg_rgb(row_cell_images[c_sub], percentile=95)
                        if s is not None:
                            subtotal_samples.append(s)

            # Pad to template column count
            while len(row_data) < n_cols:
                row_data.append("")

            row_colors = [row_color] * len(row_data)

            data_rows.append(row_data)
            detected_colors.append(row_colors)

            if self.verbose and len(data_rows) <= 5:
                zone = str(row_data[0])
                print(f"    R{len(data_rows):02d}: {zone:20s} | {row_data[1:]}")

        # Aggregate per-category medians into Excel ARGB hex codes.
        runtime_colors: dict[str, str] = {}
        y_med = median_rgb(yellow_samples)
        if y_med is not None:
            runtime_colors["yellow_gold"] = rgb_to_excel_hex(y_med)
        p_med = median_rgb(peach_samples)
        if p_med is not None:
            runtime_colors["peach"] = rgb_to_excel_hex(p_med)
        s_med = median_rgb(subtotal_samples)
        if s_med is not None:
            runtime_colors["light_blue"] = rgb_to_excel_hex(s_med)
        if header_blue_rgb is not None:
            runtime_colors["blue_header"] = rgb_to_excel_hex(header_blue_rgb)

        return data_rows, detected_colors, col_specials, runtime_colors

    # ── PROD-LINEWISE targeted re-OCR ──────────────────────

    def _targeted_reocr_linewise(
        self,
        data_rows,
        image,
        row_bounds,
        col_bounds,
        header_idx: int,
        cfg: PipelineConfig,
        spec: TemplateSpec,
    ) -> int:
        """Re-OCR cells guided by I1/I2 mismatches (PROD-LINEWISE).

        Fires only when the validator found a mismatch but could not
        produce a unique digit-swap fix.  Uses five alternative
        preprocessing methods (same as the SALES re-OCR pass) and
        picks the reading that exactly satisfies the constraint.
        """
        from pixcellify.core.ocr_engine import (
            preprocess_cell, preprocess_cell_adaptive,
            preprocess_cell_hdilate, _ocr_fast,
        )
        from pixcellify.core.structural_validator import (
            _detect_linewise_sections, _LINEWISE_SUM_COLS,
            _LINEWISE_ROUNDING_COLS,
        )

        corrections = 0
        subtotal_zones = set(spec.subtotal_zones)

        def _alt_readings(cell_img):
            """Generate alternative OCR readings for a cell."""
            readings = []
            for scale in [100, 120]:
                pp, _ = preprocess_cell(
                    cell_img, scale_target=scale, border_px=2)
                d = _ocr_fast(pp)
                readings.append((int(d) if d else 0, f"Otsu@{scale}"))
            pp_a = preprocess_cell_adaptive(
                cell_img, scale_target=80, border_px=2)
            d = _ocr_fast(pp_a)
            readings.append((int(d) if d else 0, "Adapt@80"))
            pp_b5, _ = preprocess_cell(
                cell_img, scale_target=80, border_px=5)
            d = _ocr_fast(pp_b5)
            readings.append((int(d) if d else 0, "Otsu@80_b5"))
            pp_hd = preprocess_cell_hdilate(
                cell_img, scale_target=80, border_px=2)
            d = _ocr_fast(pp_hd)
            readings.append((int(d) if d else 0, "HorizEro@80"))
            return readings

        def _cell_img(data_row_idx, col):
            r = header_idx + 1 + data_row_idx
            if r >= len(row_bounds) - 1 or col >= len(col_bounds) - 1:
                return None
            y1, y2 = row_bounds[r], row_bounds[r + 1]
            x1, x2 = col_bounds[col], col_bounds[col + 1]
            return image[y1:y2, x1:x2]

        # ── I1 re-OCR: Var = T - A ──
        for i, row in enumerate(data_rows):
            t_val, a_val, var_val = row[1], row[2], row[3]
            if not all(isinstance(v, (int, float))
                       for v in (t_val, a_val, var_val)):
                continue
            t, a, var = int(t_val), int(a_val), int(var_val)
            expected = t - a
            if var == expected:
                continue

            ci = _cell_img(i, 3)  # Var column
            if ci is None:
                continue
            for alt_val, method in _alt_readings(ci):
                if alt_val == expected:
                    if self.verbose:
                        print(f"  RE-OCR I1: {row[0]} Col4: "
                              f"{var} -> {alt_val} ({method})")
                    row[3] = alt_val
                    corrections += 1
                    break

        # ── I2 re-OCR: Subtotal = Σ section lines ──
        sections = _detect_linewise_sections(data_rows, subtotal_zones)

        for section in sections:
            sub_idx = section["subtotal_idx"]
            line_idxs = section["line_indices"]

            for col in _LINEWISE_SUM_COLS:
                subtotal = data_rows[sub_idx][col]
                if not isinstance(subtotal, (int, float)):
                    continue
                subtotal = int(subtotal)

                line_sum = 0
                for li in line_idxs:
                    v = data_rows[li][col]
                    if isinstance(v, (int, float)):
                        line_sum += int(v)

                if line_sum == subtotal:
                    continue
                if (col in _LINEWISE_ROUNDING_COLS
                        and abs(line_sum - subtotal) <= 1):
                    continue
                # Mirror validator: ±1 deltas are ambiguous (image
                # rounding vs OCR error); never re-OCR these — trust
                # what the cell already says.
                if abs(line_sum - subtotal) <= 1:
                    continue

                # Try re-OCR on subtotal cell
                ci = _cell_img(sub_idx, col)
                if ci is not None:
                    for alt_val, method in _alt_readings(ci):
                        if alt_val == line_sum:
                            if self.verbose:
                                print(
                                    f"  RE-OCR I2 sub: "
                                    f"{section['subtotal_zone']} "
                                    f"Col{col+1}: {subtotal} -> "
                                    f"{alt_val} ({method})")
                            data_rows[sub_idx][col] = alt_val
                            subtotal = alt_val
                            corrections += 1
                            break

                if line_sum == subtotal:
                    continue

                # Try re-OCR on each line-item cell
                candidates = []
                for li in line_idxs:
                    v = data_rows[li][col]
                    if not isinstance(v, (int, float)):
                        continue
                    original = int(v)
                    ci = _cell_img(li, col)
                    if ci is None:
                        continue
                    for alt_val, method in _alt_readings(ci):
                        if alt_val != original:
                            new_sum = line_sum - original + alt_val
                            if new_sum == subtotal:
                                candidates.append(
                                    (li, original, alt_val, method))

                unique = set((c[0], c[2]) for c in candidates)
                if len(unique) == 1:
                    li, old, new, method = candidates[0]
                    data_rows[li][col] = new
                    corrections += 1
                    if self.verbose:
                        print(
                            f"  RE-OCR I2 line: {data_rows[li][0]} "
                            f"Col{col+1}: {old} -> {new} ({method})")

        return corrections

    # ── CRM Plan-vs-Actual pipeline (new template) ─────────

    def _convert_crm(
        self,
        image: np.ndarray,
        output_path: str,
        cfg: PipelineConfig,
        spec: TemplateSpec,
    ) -> Tuple[List[List[Any]], List[List[str]]]:
        from pixcellify.core.header_finder import find_header_row_yellow

        # 1. Grid detection (5 cols × 36 rows for the reference image)
        row_bounds, col_bounds = detect_table_grid(image, cfg)
        self._log(
            f"  Raw grid: {len(row_bounds)-1} rows x {len(col_bounds)-1} cols"
        )

        # 2. Header detection — YELLOW row (not the blue MTD subtotal)
        header_idx = find_header_row_yellow(image, row_bounds, col_bounds, cfg)
        n_data = len(row_bounds) - 1 - header_idx - 1
        self._log(f"  Header at grid row: {header_idx}")
        self._log(f"  Data rows below header: {n_data}")

        # 3. Title extraction
        header_y = int(row_bounds[header_idx]) if header_idx else 0
        title, sheet_name = extract_title_and_sheet(
            image, header_y, template_id="crm_plan_vs_actual",
        )
        self._log(f"  Title: {title}")
        self._log(f"  Sheet: {sheet_name}")

        # 4. No row-split for CRM — the merged Remark cell is a TRUE
        #    merged region, not a weak gridline. split_tall_rows would
        #    leave it intact anyway (Sobel finds no hidden line) but
        #    we skip the call entirely to keep the row index stable.

        # 5. Per-cell OCR with blank-vs-zero awareness + merged-remark
        #    detection.
        self._log("  Extracting cell data via OCR (CRM)...")
        data_rows, detected_colors, row_kinds = self._extract_cells_crm(
            image, row_bounds, col_bounds, header_idx, cfg, spec,
        )
        self._log(f"  Extracted {len(data_rows)} data rows")

        # 6. Generate Excel
        generate_excel(
            output_path, title, sheet_name, data_rows, detected_colors,
            cfg, None, None,
            col_specials={"__row_kinds__": row_kinds},
        )
        self._log(f"  [OK] Saved: {output_path}")
        return data_rows, detected_colors

    def _extract_cells_crm(
        self,
        image: np.ndarray,
        row_bounds,
        col_bounds,
        header_idx: int,
        cfg: PipelineConfig,
        spec: TemplateSpec,
    ):
        """OCR every cell below the CRM column header.

        Returns ``(data_rows, detected_colors, row_kinds)`` where
        ``row_kinds[i]`` is one of:
          * ``"data"``     — normal day row
          * ``"subtotal"`` — MTD row (light-blue fill, bold)
          * ``"average"``  — Average row (bold, white)
          * ``"remark"``   — merged-cell row spanning all 5 cols
        """
        data_rows: List[List[Any]] = []
        detected_colors: List[List[str]] = []
        row_kinds: List[str] = []
        n_cols = spec.target_cols

        # Median data-row height — used to spot the merged remark row
        data_heights = [
            int(row_bounds[r + 1] - row_bounds[r])
            for r in range(header_idx + 1, len(row_bounds) - 1)
        ]
        if not data_heights:
            return data_rows, detected_colors, row_kinds
        median_h = sorted(data_heights)[len(data_heights) // 2]
        merged_thresh = max(median_h * 1.8, median_h + 10)

        for r in range(header_idx + 1, len(row_bounds) - 1):
            y1, y2 = int(row_bounds[r]), int(row_bounds[r + 1])
            h = y2 - y1
            row_cells = [
                image[y1:y2, int(col_bounds[c]):int(col_bounds[c + 1])]
                for c in range(min(len(col_bounds) - 1, n_cols))
            ]

            # ── Merged Remark detection ─────────────────────
            if h >= merged_thresh:
                full_strip = image[y1:y2, 5:int(col_bounds[-1]) - 5]
                remark = ocr_multiline_text(full_strip)
                remark = _crm_clean_remark(remark)
                row = [remark, "", "", "", ""]
                data_rows.append(row)
                detected_colors.append(["none"] * n_cols)
                row_kinds.append("remark")
                continue

            # ── Date column (col 0): may be date OR "MTD" / "Average"
            date_cell = row_cells[0]
            raw_text = ocr_date(date_cell)
            if not re.match(r"^\d{1,2}/\d{1,2}/\d{2,4}$", raw_text or ""):
                # Probably a label — re-OCR as free text
                raw_text = ocr_text(date_cell)
                # Fuzzy snap to known labels
                upper = (raw_text or "").upper().strip()
                if upper.startswith("MTD"):
                    raw_text = "MTD"
                elif "AVERAGE" in upper or "AVG" in upper:
                    raw_text = "Average"
            date_value = raw_text or ""

            # ── Numeric columns 1-3 (Target, Plan, Actual): blank-aware
            numeric_vals: List[Any] = []
            for c_idx in (1, 2, 3):
                cell = row_cells[c_idx]
                if not _cell_has_content(cell, threshold=0.005):
                    numeric_vals.append("")
                else:
                    numeric_vals.append(ocr_number(cell))

            # ── Variance column 4: signed integer, blank-aware
            var_cell = row_cells[4]
            if not _cell_has_content(var_cell, threshold=0.005):
                var_value: Any = ""
            else:
                var_value = ocr_signed_number(var_cell)

            row = [date_value, *numeric_vals, var_value]
            data_rows.append(row)

            # ── Classify the row kind from its background colour ──
            kind = _crm_classify_row_kind(date_value, row_cells)
            row_kinds.append(kind)
            if kind == "subtotal":
                detected_colors.append(["crm_light_blue"] * n_cols)
            else:
                detected_colors.append(["none"] * n_cols)

            if self.verbose and len(data_rows) <= 6:
                print(f"    R{len(data_rows):02d} [{kind:8s}]: {row}")

        return data_rows, detected_colors, row_kinds

    # ── Internal helpers (SALES targeted re-OCR) ───────────

    def _log(self, msg: str) -> None:
        if self.verbose:
            print(msg)

    def _targeted_reocr(
        self,
        data_rows,
        image: np.ndarray,
        row_bounds,
        col_bounds,
        header_idx: int,
        cfg: PipelineConfig,
    ) -> int:
        """Re-OCR cells guided by state-sum mismatches (SALES only)."""
        # Skip the entire pass for non-SALES templates — there are
        # no structural constraints to drive it.
        if getattr(cfg, "template_id", "sales_report") != "sales_report":
            return 0

        from pixcellify.core.structural_validator import (
            _detect_regions, NUMERIC_COLS, SUMMARY_ZONES, SECTION_MARKERS,
        )
        from pixcellify.core.ocr_engine import (
            preprocess_cell, preprocess_cell_adaptive,
            preprocess_cell_hdilate, _ocr_fast,
        )

        regions = _detect_regions(data_rows)
        corrections = 0

        def _alt_readings(cell_img):
            """Generate alternative OCR readings for a cell."""
            readings = []
            for scale in [100, 120]:
                pp, _ = preprocess_cell(
                    cell_img, scale_target=scale, border_px=2)
                d = _ocr_fast(pp)
                readings.append((int(d) if d else 0, f"Otsu@{scale}"))
            pp_a = preprocess_cell_adaptive(
                cell_img, scale_target=80, border_px=2)
            d = _ocr_fast(pp_a)
            readings.append((int(d) if d else 0, "Adapt@80"))
            pp_b5, _ = preprocess_cell(
                cell_img, scale_target=80, border_px=5)
            d = _ocr_fast(pp_b5)
            readings.append((int(d) if d else 0, "Otsu@80_b5"))
            pp_hd = preprocess_cell_hdilate(
                cell_img, scale_target=80, border_px=2)
            d = _ocr_fast(pp_hd)
            readings.append((int(d) if d else 0, "HorizEro@80"))
            return readings

        for region in regions:
            sub_idx = region["subtotal_idx"]
            state_idxs = region["state_indices"]

            for col in NUMERIC_COLS:
                subtotal = data_rows[sub_idx][col]
                if not isinstance(subtotal, (int, float)):
                    continue
                subtotal = int(subtotal)

                state_sum = 0
                for si in state_idxs:
                    v = data_rows[si][col]
                    if isinstance(v, (int, float)):
                        state_sum += int(v)

                if state_sum == subtotal:
                    continue

                delta = subtotal - state_sum

                if abs(delta) > 5:
                    r_sub = header_idx + 1 + sub_idx
                    if r_sub < len(row_bounds) - 1:
                        y1, y2 = row_bounds[r_sub], row_bounds[r_sub + 1]
                        x1, x2 = col_bounds[col], col_bounds[col + 1]
                        cell_img = image[y1:y2, x1:x2]

                        for alt_val, method in _alt_readings(cell_img):
                            if alt_val != subtotal:
                                new_delta = alt_val - state_sum
                                if abs(new_delta) < abs(delta) / 2:
                                    old = subtotal
                                    data_rows[sub_idx][col] = alt_val
                                    subtotal = alt_val
                                    delta = new_delta
                                    corrections += 1
                                    if self.verbose:
                                        zone = data_rows[sub_idx][0]
                                        print(
                                            f"  RE-OCR sub: {zone} "
                                            f"Col{col+1}: {old} -> "
                                            f"{alt_val} ({method})")
                                    break

                if state_sum == subtotal:
                    continue

                candidates = []
                for si in state_idxs:
                    v = data_rows[si][col]
                    if not isinstance(v, (int, float)):
                        continue
                    original = int(v)

                    r_state = header_idx + 1 + si
                    if r_state >= len(row_bounds) - 1:
                        continue
                    y1, y2 = row_bounds[r_state], row_bounds[r_state + 1]
                    x1, x2 = col_bounds[col], col_bounds[col + 1]
                    cell_img = image[y1:y2, x1:x2]

                    for alt_val, method in _alt_readings(cell_img):
                        if alt_val != original:
                            if abs(alt_val - original) <= 1:
                                continue
                            new_sum = state_sum - original + alt_val
                            if new_sum == subtotal:
                                candidates.append(
                                    (si, original, alt_val, method))

                unique = set((c[0], c[2]) for c in candidates)
                if len(unique) == 1:
                    si, old, new, method = candidates[0]
                    data_rows[si][col] = new
                    corrections += 1
                    if self.verbose:
                        zone = data_rows[si][0]
                        print(
                            f"  RE-OCR state: {zone} "
                            f"Col{col+1}: {old} -> "
                            f"{new} ({method})")

        # ── PASS C: DEALER / E-SALE sum-check ──
        zone_names = [row[0] for row in data_rows]
        zone_indices = {}
        for i, z in enumerate(zone_names):
            zone_indices.setdefault(z, []).append(i)

        for label in ["DEALER", "E-SALE"]:
            idxs = zone_indices.get(label, [])
            if len(idxs) < 2:
                continue

            summary_idx = idxs[0]
            regional_idxs = idxs[1:-1] if len(idxs) > 2 else []
            grand_idx = idxs[-1]

            if not regional_idxs:
                continue

            for col in NUMERIC_COLS:
                summary_val = data_rows[summary_idx][col]
                if not isinstance(summary_val, (int, float)):
                    continue
                summary_val = int(summary_val)

                reg_sum = 0
                for ri in regional_idxs:
                    v = data_rows[ri][col]
                    if isinstance(v, (int, float)):
                        reg_sum += int(v)

                if reg_sum == summary_val:
                    continue

                delta = summary_val - reg_sum
                if abs(delta) <= 1:
                    continue

                candidates = []
                for ri in regional_idxs:
                    v = data_rows[ri][col]
                    if not isinstance(v, (int, float)):
                        continue
                    original = int(v)

                    r_row = header_idx + 1 + ri
                    if r_row >= len(row_bounds) - 1:
                        continue
                    y1, y2 = row_bounds[r_row], row_bounds[r_row + 1]
                    x1, x2 = col_bounds[col], col_bounds[col + 1]
                    cell_img = image[y1:y2, x1:x2]

                    for alt_val, method in _alt_readings(cell_img):
                        if alt_val != original:
                            new_sum = reg_sum - original + alt_val
                            if new_sum == summary_val:
                                candidates.append(
                                    (ri, original, alt_val, method))

                unique = set((c[0], c[2]) for c in candidates)
                if len(unique) == 1:
                    ri, old, new, method = candidates[0]
                    data_rows[ri][col] = new
                    corrections += 1
                    if self.verbose:
                        zone = data_rows[ri][0]
                        print(
                            f"  RE-OCR {label}: {zone} "
                            f"Col{col+1}: {old} -> "
                            f"{new} ({method})")

        return corrections
