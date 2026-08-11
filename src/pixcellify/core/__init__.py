"""Pixcellify core pipeline components."""

from pixcellify.core.grid_detector import detect_table_grid, split_tall_rows
from pixcellify.core.header_finder import find_header_row
from pixcellify.core.title_extractor import extract_title_and_sheet
from pixcellify.core.ocr_engine import ocr_zone, ocr_number, ocr_percentage
from pixcellify.core.color_engine import detect_cell_color, get_structural_color
from pixcellify.core.excel_writer import generate_excel

__all__ = [
    "detect_table_grid",
    "split_tall_rows",
    "find_header_row",
    "extract_title_and_sheet",
    "ocr_zone",
    "ocr_number",
    "ocr_percentage",
    "detect_cell_color",
    "get_structural_color",
    "generate_excel",
]
