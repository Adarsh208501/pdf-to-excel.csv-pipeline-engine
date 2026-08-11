# ──────────────────────────────────────────────────────────────
#  Pixcellify — CLI Entry-Point
# ──────────────────────────────────────────────────────────────
"""
Usage::

    # Convert a single image
    pixcellify data/1.jpeg -o output/1.xlsx

    # Convert all JPEG images in a directory
    pixcellify data/ -o output/

    # Run with verification against ground truth
    pixcellify data/ -o output/ --verify ground_truth/
"""

from __future__ import annotations

import argparse
import glob
import os
import sys
import time

from pixcellify.converter import PixcellifyConverter


def main(argv: list[str] | None = None) -> int:
    """CLI entry-point for pixcellify."""
    parser = argparse.ArgumentParser(
        prog="pixcellify",
        description="Convert structured tabular report screenshots to formatted Excel workbooks.",
    )
    parser.add_argument(
        "input",
        help="Path to a single image or a directory of images.",
    )
    parser.add_argument(
        "-o", "--output",
        default="output",
        help="Output directory for generated .xlsx files (default: output/).",
    )
    parser.add_argument(
        "--verify",
        metavar="GT_DIR",
        help="Run cell-by-cell verification against ground-truth .xlsx files.",
    )
    parser.add_argument(
        "-q", "--quiet",
        action="store_true",
        help="Suppress progress messages.",
    )

    args = parser.parse_args(argv)
    converter = PixcellifyConverter(verbose=not args.quiet)

    # Resolve input images
    if os.path.isdir(args.input):
        images = sorted(glob.glob(os.path.join(args.input, "*.jpeg")))
        images += sorted(glob.glob(os.path.join(args.input, "*.jpg")))
        images += sorted(glob.glob(os.path.join(args.input, "*.png")))
    elif os.path.isfile(args.input):
        images = [args.input]
    else:
        print(f"[ERR] Input not found: {args.input}", file=sys.stderr)
        return 1

    if not images:
        print(f"[ERR] No images found in: {args.input}", file=sys.stderr)
        return 1

    os.makedirs(args.output, exist_ok=True)
    total_start = time.time()

    for img_path in images:
        stem = os.path.splitext(os.path.basename(img_path))[0]
        out_path = os.path.join(args.output, f"{stem}.xlsx")

        start = time.time()
        try:
            converter.convert(img_path, out_path)
        except Exception as exc:
            print(f"[ERR] {os.path.basename(img_path)}: {exc}", file=sys.stderr)
            continue
        elapsed = time.time() - start
        print(f"  Time: {elapsed:.1f}s")

    total = time.time() - total_start
    print(f"\n{'=' * 60}")
    print(f"  All files processed in {total:.1f}s")
    print(f"{'=' * 60}")

    # Verification
    if args.verify:
        print(f"\n{'=' * 60}")
        print("  VERIFICATION")
        print(f"{'=' * 60}")

        from pixcellify.tools.verify import verify_all
        ok = verify_all(args.output, args.verify)
        return 0 if ok else 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
