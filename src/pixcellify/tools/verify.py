#!/usr/bin/env python3
# ──────────────────────────────────────────────────────────────
#  Pixcellify — Ground-Truth Verification
# ──────────────────────────────────────────────────────────────
"""
Cell-by-cell comparison of generated Excel files against
ground-truth references. Reports per-file and aggregate accuracy.
"""

from __future__ import annotations

import os
import sys

import openpyxl


def extract_cell_info(ws, row: int, col: int):
    """Return ``(value, bg_color, bold, h_align)`` for a cell."""
    cell = ws.cell(row=row, column=col)
    value = cell.value if cell.value is not None else ""

    bg = "none"
    try:
        if cell.fill and cell.fill.start_color and cell.fill.start_color.rgb:
            rgb = cell.fill.start_color.rgb
            if rgb != "00000000":
                bg = rgb
    except Exception:
        pass

    bold = bool(cell.font and cell.font.bold)
    h_align = cell.alignment.horizontal if cell.alignment else None
    return value, bg, bold, h_align


def compare_files(output_path: str, gt_path: str):
    """Compare output vs ground-truth. Returns ``(total, matches, mismatches)``."""
    wb_out = openpyxl.load_workbook(output_path)
    wb_gt = openpyxl.load_workbook(gt_path)
    ws_out, ws_gt = wb_out.active, wb_gt.active

    total = matches = 0
    mismatches = []

    for row in range(2, ws_gt.max_row + 1):
        for col in range(1, ws_gt.max_column + 1):
            total += 1
            gt_val, gt_bg, gt_bold, gt_align = extract_cell_info(ws_gt, row, col)
            out_val, out_bg, out_bold, out_align = extract_cell_info(ws_out, row, col)

            gt_v  = str(gt_val).strip()  if gt_val  is not None else ""
            out_v = str(out_val).strip() if out_val is not None else ""

            if gt_v == out_v and gt_bg == out_bg and gt_bold == out_bold and gt_align == out_align:
                matches += 1
            else:
                issues = []
                if gt_v != out_v:
                    issues.append(f"VALUE: expected={gt_v!r} got={out_v!r}")
                if gt_bg != out_bg:
                    issues.append(f"COLOR: expected={gt_bg} got={out_bg}")
                if gt_bold != out_bold:
                    issues.append(f"BOLD: expected={gt_bold} got={out_bold}")
                if gt_align != out_align:
                    issues.append(f"ALIGN: expected={gt_align} got={out_align}")
                mismatches.append({"row": row, "col": col, "issues": issues})

    wb_out.close()
    wb_gt.close()
    return total, matches, mismatches


def verify_all(output_dir: str = "output", gt_dir: str = "ground_truth") -> bool:
    """Run verification on all 6 file pairs. Returns ``True`` if perfect."""
    grand_total = grand_matches = 0
    all_ok = True

    for i in range(1, 7):
        output_path = os.path.join(output_dir, f"{i}.xlsx")
        gt_path = os.path.join(gt_dir, f"gt_{i}.xlsx")

        if not os.path.exists(output_path):
            print(f"\n[MISS] Missing output: {output_path}")
            all_ok = False
            continue
        if not os.path.exists(gt_path):
            print(f"\n[MISS] Missing ground truth: {gt_path}")
            all_ok = False
            continue

        total, matches, mismatches = compare_files(output_path, gt_path)
        grand_total += total
        grand_matches += matches
        accuracy = (matches / total * 100) if total > 0 else 0

        status = "PASS" if accuracy == 100.0 else "FAIL"
        print(f"\n[{status}] File {i}: {matches}/{total} cells correct ({accuracy:.1f}%)")

        if mismatches:
            all_ok = False
            for mm in mismatches[:15]:
                issues = " | ".join(mm["issues"])
                print(f"    Row {mm['row']}, Col {mm['col']}: {issues}")
            if len(mismatches) > 15:
                print(f"    ... and {len(mismatches) - 15} more mismatches")

    overall = (grand_matches / grand_total * 100) if grand_total > 0 else 0
    print(f"\n{'=' * 60}")
    print(f"  OVERALL: {grand_matches}/{grand_total} cells correct ({overall:.2f}%)")
    print(f"{'=' * 60}")
    return all_ok


if __name__ == "__main__":
    output_dir = sys.argv[1] if len(sys.argv) > 1 else "output"
    gt_dir = sys.argv[2] if len(sys.argv) > 2 else "ground_truth"
    ok = verify_all(output_dir, gt_dir)
    raise SystemExit(0 if ok else 1)
