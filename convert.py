#!/usr/bin/env python3
"""
Tablix - Precision Table Extraction

Converts PDF tables to Excel with high accuracy.
Preserves cell colors and exact formatting.

Usage:
    python convert.py                           # Uses default data/data.pdf
    python convert.py input.pdf                 # Convert specific PDF
    python convert.py input.pdf -o output.xlsx  # Specify output file
    python convert.py -v                        # Validate after conversion
    python convert.py --all -v                  # Convert ALL PDFs with validation

Example:
    python convert.py data/report.pdf -o output/report.xlsx --validate
    python convert.py --all --validate          # Process all PDFs in data/
"""

import argparse
import logging
import re
import sys
from pathlib import Path
from datetime import datetime
import fitz

from src.config import DATA_DIR, OUTPUT_DIR, ENABLE_YIELD_LOSS_ENGINE, TWO_TABLE_MIN_GAP_PT
from src.extractor import PDFExtractor
from src.color_handler import ColorHandler
from src.perfect_colors import PerfectColorExtractor
from src.excel_writer import ExcelWriter
from src.perfect_engine import detect_table_boundaries, extract_table_from_range
from src.yield_loss_engine import (
    looks_like_yield_loss_page,
    extract_yield_loss_page,
)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


def get_sheet_name_from_page(page, used_names: set, suffix: str = None) -> str:
    """
    Extract a meaningful sheet name from page title.
    
    Parses titles like:
        'SALES REPORT - CCL - Sabrang as on 2/2/2026 Summary'
        -> 'Sabrang Summary'
        
        'SALES REPORT - CCL - Neucolor+ as on 2/2/2026 EAST & NORTH-EAST ZONE'
        -> 'Neucolor+ EAST & N-E'
    
    Args:
        page: PyMuPDF page object
        used_names: Set of already used sheet names (for deduplication)
        suffix: Optional suffix for multi-table pages (e.g., '_1', '_2')
    
    Returns:
        Sanitized sheet name (max 31 chars, unique)
    """
    # Extract title from page header area
    rect = fitz.Rect(0, 0, page.rect.width, 100)
    text = page.get_text('text', clip=rect).strip().split('\n')

    title = None
    # Accept both the legacy "SALES REPORT" header and the newer
    # "SALES TREND REPORT" variant. Scan a few extra lines because some
    # Power BI exports stack a chrome line ("Report - 5.A.1 Power BI Desktop")
    # above the real title.
    for line in text[:8]:
        line_norm = line.strip()
        line_upper = line_norm.upper()
        if 'SALES REPORT' in line_upper or 'SALES TREND REPORT' in line_upper:
            cleaned = re.sub(r'Power\s*BI\s*Desktop', '', line_norm, flags=re.IGNORECASE)
            cleaned = re.sub(r'^\s*Report\s*-\s*\d+(?:\.\w+)*\s+', '', cleaned)
            title = cleaned.strip()
            break

    if not title:
        # Fallback to first line or page number
        title = text[0].strip() if text else ''

    # Clean Power BI dot-leader artifacts (". . " sequences)
    title = re.sub(r'(?:\. ?){2,}', '', title).strip()

    # Parse the title format: SALES REPORT - {Category} - {Product} as on {date} {Zone}
    # Categories: CCL, GL, GPGC
    # For GPGC, product may be empty: "SALES REPORT - GPGC - as on ..."

    # Try pattern with product first
    match = re.match(r'SALES REPORT - (\w+) - (.+?) as on \d+/\d+/\d+ (.+)', title)

    if match:
        category = match.group(1).strip()
        product = match.group(2).strip()
        zone = match.group(3).strip()

        zone = zone.replace('NORTH-EAST', 'N-E')
        zone = zone.replace(' ZONE', '')

        if product and product != category:
            name = f"{product} {zone}"
        else:
            name = f"{category} {zone}"
    else:
        match_no_product = re.match(r'SALES REPORT - (\w+) - as on \d+/\d+/\d+ (.+)', title)
        if match_no_product:
            category = match_no_product.group(1).strip()
            zone = match_no_product.group(2).strip()

            zone = zone.replace('NORTH-EAST', 'N-E')
            zone = zone.replace(' ZONE', '')

            name = f"{category} {zone}"
        else:
            # New "SALES TREND REPORT - {Product} AS ON {DD-Mon-YY} {Zone}" format.
            # Product may itself contain " - " (e.g. "GI Beam - Thrie Beam"); the
            # non-greedy capture ends at the literal " AS ON" delimiter so the
            # whole product string is preserved.
            match_trend = re.match(
                r'SALES\s+TREND\s+REPORT\s*-\s*(.+?)\s+AS\s+ON\s+'
                r'\d{1,2}-[A-Za-z]{3}-\d{2,4}\s+(.+)',
                title, re.IGNORECASE,
            )
            if match_trend:
                product = match_trend.group(1).strip().rstrip('-').strip()
                zone = match_trend.group(2).strip()
                zone = re.sub(r'\s*Power\s*BI\s*Desktop\s*$', '',
                              zone, flags=re.IGNORECASE).strip()
                zone = zone.replace('NORTH-EAST', 'N-E')
                zone = zone.replace(' ZONE', '').strip()
                name = f"{product} {zone}".strip() if product else (zone or 'Sheet')
            else:
                name = title[:25] if title else 'Sheet'
    
    # Add suffix for multi-table pages
    if suffix:
        name = f"{name}{suffix}"
    
    # Sanitize: remove invalid Excel characters
    invalid_chars = r'[\\/*?:\[\]]'
    name = re.sub(invalid_chars, '', name)
    
    # Truncate to 31 characters (Excel limit)
    if len(name) > 31:
        name = name[:31]
    
    # Handle duplicates by appending number
    base_name = name
    counter = 1
    while name in used_names:
        suffix_num = f' ({counter})'
        max_base = 31 - len(suffix_num)
        name = base_name[:max_base] + suffix_num
        counter += 1
    
    used_names.add(name)
    return name


def convert_pdf(pdf_path: str, output_path: str = None, validate: bool = False) -> dict:
    """
    Convert a PDF file to Excel.
    
    Args:
        pdf_path: Path to input PDF file
        output_path: Path for output Excel file (optional)
        validate: Whether to run validation after conversion
        
    Returns:
        Dictionary with conversion statistics
    """
    pdf_path = Path(pdf_path)
    
    # Validate input
    if not pdf_path.exists():
        raise FileNotFoundError(f"PDF file not found: {pdf_path}")
    
    # Set default output path
    if output_path is None:
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        output_path = OUTPUT_DIR / f"{pdf_path.stem}_{timestamp}.xlsx"
    else:
        output_path = Path(output_path)
    
    logger.info("=" * 60)
    logger.info("TABLIX - Precision Table Extraction")
    logger.info("=" * 60)
    logger.info(f"Input:  {pdf_path}")
    logger.info(f"Output: {output_path}")
    logger.info("")
    
    # Initialize components
    stats = {
        'input_file': str(pdf_path),
        'output_file': str(output_path),
        'pages': 0,
        'sheets': 0,
        'total_rows': 0,
        'colored_cells': 0,
    }
    
    with PDFExtractor(str(pdf_path)) as extractor:
        writer = ExcelWriter()
        
        stats['pages'] = extractor.page_count
        logger.info(f"Processing {extractor.page_count} pages...")
        logger.info("")
        
        # Track used sheet names to avoid duplicates
        used_sheet_names = set()
        
        for page_num in range(extractor.page_count):
            # Get page object
            page = extractor.get_page(page_num)

            # ------------------------------------------------------------------
            # YIELD-LOSS DISPATCH (opt-in, fingerprint-guarded)
            # ------------------------------------------------------------------
            # Narrow extractor for Power BI "Production Yield Loss" pages that
            # stack two tables under one Report anchor. The fingerprint check
            # in looks_like_yield_loss_page() requires BOTH a Report-X.XX
            # anchor AND a phrase like "Production Yield Loss" / "Within Plant
            # Control" — neither phrase appears in any Sales Report PDF, so
            # this block is inert on the existing corpus.
            #
            # On any failure we fall through to the legacy path, so worst case
            # this block is a no-op.
            if ENABLE_YIELD_LOSS_ENGINE and looks_like_yield_loss_page(page):
                try:
                    sub_tables = extract_yield_loss_page(
                        page, min_gap_pt=TWO_TABLE_MIN_GAP_PT
                    )
                except Exception as e:
                    logger.warning(
                        f"Page {page_num + 1}: yield-loss extractor raised "
                        f"{type(e).__name__}: {e}; falling back to legacy path"
                    )
                    sub_tables = None

                if sub_tables:
                    for tbl in sub_tables:
                        tbl_rows = tbl.get('rows') or []
                        if not tbl_rows:
                            continue

                        # Color pipeline — identical to the multi-table path,
                        # scoped to this sub-table's Y range.
                        colored_rects = PerfectColorExtractor.extract_all_colors(
                            page,
                            header_y=tbl['y_start'],
                            y_end=tbl['y_end'],
                        )
                        boundaries = tbl.get('boundaries') or {}
                        for row in tbl_rows:
                            if row.get('spans'):
                                row['colors'] = PerfectColorExtractor.extract_row_colors(
                                    colored_rects,
                                    row['spans'],
                                    row.get('is_detail_page', False),
                                    boundaries,
                                )

                        # Build sheet name from product label + suffix, then
                        # dedupe against used_sheet_names.
                        base = (
                            f"{tbl.get('product_label', '').strip()} "
                            f"{tbl.get('sheet_suffix', '').strip()}"
                        ).strip() or f"Page {page_num + 1}"
                        # Sanitize for Excel
                        base = re.sub(r'[\\/*?:\[\]]', '', base)[:31]
                        sheet_name = base
                        counter = 1
                        while sheet_name in used_sheet_names:
                            suf = f' ({counter})'
                            sheet_name = base[:31 - len(suf)] + suf
                            counter += 1
                        used_sheet_names.add(sheet_name)

                        row_count = writer.add_sheet(
                            sheet_name,
                            tbl_rows,
                            page_idx=page_num,
                            header_layers={
                                'title': tbl.get('title', ''),
                                'subtitle': '',
                                'group_headers': [],
                                'column_headers': tbl.get('column_headers', []),
                            },
                        )

                        stats['total_rows'] += row_count
                        stats['colored_cells'] += len(colored_rects)
                        logger.info(
                            f"Page {page_num + 1:2d} [yield-loss]: "
                            f"{row_count:3d} rows -> {sheet_name}"
                        )
                    # Dispatch handled — skip the legacy path for this page.
                    continue
            # ------------------------------------------------------------------

            # Check for multiple tables on this page
            table_boundaries = detect_table_boundaries(page)
            
            if table_boundaries:
                # Multi-table page: extract each table as a separate sheet
                for table_idx, table_info in enumerate(table_boundaries):
                    # Extract cell colors for this table's Y range only
                    # Pass y_end to prevent cross-table color bleeding (Fix #5)
                    colored_rects = PerfectColorExtractor.extract_all_colors(
                        page, 
                        header_y=table_info['y_start'],
                        y_end=table_info['y_end']
                    )
                    
                    # Extract rows for this specific table (auto-detects boundaries)
                    rows = extract_table_from_range(
                        page,
                        y_start=table_info['y_start'],
                        y_end=table_info['y_end']
                    )
                    
                    if not rows:
                        continue
                    
                    # Attach colors to rows using boundaries from first row
                    boundaries = rows[0].get('boundaries', {}) if rows else {}
                    for row in rows:
                        if row.get('spans'):
                            row_colors = PerfectColorExtractor.extract_row_colors(
                                colored_rects, row['spans'],
                                row.get('is_detail_page', False),
                                boundaries
                            )
                            row['colors'] = row_colors
                    
                    # Create sheet name from page title with table suffix
                    sheet_name = get_sheet_name_from_page(page, used_sheet_names, suffix=f'_{table_idx + 1}')
                    
                    # Get headers for this table
                    headers = extractor.get_headers(page_num, num_data_cols=9)
                    
                    # Add to Excel
                    row_count = writer.add_sheet(sheet_name, rows, page_idx=page_num, headers=headers)
                    
                    stats['total_rows'] += row_count
                    stats['colored_cells'] += len(colored_rects)
                    
                    logger.info(f"Page {page_num + 1:2d}.{table_idx + 1}: {row_count:3d} rows -> {sheet_name}")
            else:
                # Single-table page: normal extraction
                colored_rects = PerfectColorExtractor.extract_all_colors(page)
                
                # Extract data rows
                rows = extractor.extract_page(page_num, colored_rects)
                
                if not rows:
                    logger.warning(f"Page {page_num + 1}: No data rows found")
                    continue
                
                # Sheet name from page title
                sheet_name = get_sheet_name_from_page(page, used_sheet_names)
                
                # Count columns in data for header extraction
                first_data_row = next((r for r in rows if r.get('is_data')), rows[0] if rows else None)
                if first_data_row:
                    num_cols = 1 + len(first_data_row.get('values', [])) + (1 if first_data_row.get('sno') else 0)
                else:
                    num_cols = 9
                
                # Extract header layers (title, group headers, column headers)
                header_layers = extractor.get_header_layers(page_num, num_data_cols=num_cols)
                
                # Add to Excel with 3-row header structure
                row_count = writer.add_sheet(sheet_name, rows, page_idx=page_num, 
                                             header_layers=header_layers)
                
                stats['total_rows'] += row_count
                stats['colored_cells'] += len(colored_rects)
                
                logger.info(f"Page {page_num + 1:2d}: {row_count:3d} rows -> {sheet_name}")
        
        # Save workbook
        saved_path = writer.save(str(output_path))
        stats['sheets'] = writer.sheet_count
    
    logger.info("")
    logger.info("=" * 60)
    logger.info("CONVERSION COMPLETE")
    logger.info("=" * 60)
    logger.info(f"  Pages processed: {stats['pages']}")
    logger.info(f"  Sheets created:  {stats['sheets']}")
    logger.info(f"  Total rows:      {stats['total_rows']}")
    logger.info(f"  Colored cells:   {stats['colored_cells']}")
    logger.info(f"  Output:          {saved_path}")
    logger.info("=" * 60)
    
    # Run validation if requested
    if validate:
        logger.info("")
        logger.info("Running validation...")
        from validation.validator import validate_conversion
        validation_result = validate_conversion(str(pdf_path), saved_path)
        stats['validation'] = validation_result
    
    return stats


def main():
    """Main entry point for CLI."""
    parser = argparse.ArgumentParser(
        description='Convert PDF tables to Excel with high accuracy',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python convert.py                           # Convert default data/data.pdf
  python convert.py report.pdf                # Convert specific PDF
  python convert.py report.pdf -o result.xlsx # Specify output file
  python convert.py -v                        # Validate after conversion
  python convert.py --all -v                  # Convert ALL PDFs in data/ with validation
        """
    )
    
    parser.add_argument(
        'pdf',
        nargs='?',
        default=None,
        help='Path to input PDF file (default: data/data.pdf)'
    )
    
    parser.add_argument(
        '-o', '--output',
        help='Path for output Excel file (default: auto-generated in output/)'
    )
    
    parser.add_argument(
        '-v', '--validate',
        action='store_true',
        help='Run validation after conversion'
    )
    
    parser.add_argument(
        '-a', '--all',
        action='store_true',
        help='Process ALL PDF files in data/ folder'
    )
    
    parser.add_argument(
        '-q', '--quiet',
        action='store_true',
        help='Suppress progress output'
    )
    
    args = parser.parse_args()
    
    # Set logging level
    if args.quiet:
        logging.getLogger().setLevel(logging.WARNING)
    
    try:
        # Process all PDFs if --all flag is set
        if args.all:
            pdf_files = list(DATA_DIR.glob('*.pdf'))
            if not pdf_files:
                logger.error(f"No PDF files found in {DATA_DIR}")
                sys.exit(1)
            
            logger.info(f"\n{'='*60}")
            logger.info(f"BATCH MODE: Processing {len(pdf_files)} PDF files")
            logger.info(f"{'='*60}\n")
            
            results = []
            for pdf_path in sorted(pdf_files):
                logger.info(f"\n{'='*60}")
                logger.info(f"Processing: {pdf_path.name}")
                logger.info(f"{'='*60}")
                
                stats = convert_pdf(str(pdf_path), None, args.validate)
                results.append({
                    'file': pdf_path.name,
                    'stats': stats,
                    'success': True
                })
            
            # Print summary
            logger.info(f"\n{'='*60}")
            logger.info("BATCH COMPLETE - SUMMARY")
            logger.info(f"{'='*60}")
            for r in results:
                status = "✓ PERFECT" if r['stats'].get('validation', {}) else "✓ Done"
                if args.validate and r['stats'].get('validation'):
                    v = r['stats']['validation']
                    if v.get('is_perfect', False):
                        status = "✓ 100% PERFECT"
                    else:
                        status = "✗ ISSUES"
                logger.info(f"  {r['file']}: {status}")
            logger.info(f"{'='*60}")
        
        else:
            # Single file mode
            pdf_path = args.pdf or str(DATA_DIR / 'data.pdf')
            stats = convert_pdf(pdf_path, args.output, args.validate)
            
            if args.validate:
                validation = stats.get('validation')
                if validation and not validation.get('is_perfect', False):
                    if validation.get('total_mismatches', 0) > 0:
                        sys.exit(1)
            
    except FileNotFoundError as e:
        logger.error(str(e))
        sys.exit(1)
    except Exception as e:
        logger.error(f"Conversion failed: {e}")
        sys.exit(1)


if __name__ == '__main__':
    main()
