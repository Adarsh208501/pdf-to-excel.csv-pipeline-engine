"""
Tablix - Precision Table Extraction v6.0

This package provides modules for converting PDF tables to Excel with high accuracy.

Core Modules:
    - extractor: PDF text extraction orchestrator
    - perfect_engine: Core extraction algorithm (Unicode, overlay, names)
    - dynamic_columns: Auto column boundary detection
    - yield_loss_engine: Yield-loss / PowerBI report extraction
    - color_handler: Cell color extraction from PDF shapes
    - perfect_colors: Per-cell color matching
    - pixel_colors: Fallback pixel-level color sampling
    - excel_writer: Excel file generation with formatting
    - config: Thresholds, keywords, and settings

Key Features:
    - Dynamic header detection per page
    - Unicode character filtering
    - Smart column boundary detection
    - Accurate cell color extraction
    - Yield-loss and PowerBI report support
"""

from .extractor import PDFExtractor
from .color_handler import ColorHandler
from .excel_writer import ExcelWriter
from .perfect_colors import PerfectColorExtractor

__all__ = [
    'PDFExtractor', 
    'ColorHandler', 
    'ExcelWriter',
    'PerfectColorExtractor',
]
__version__ = '6.0.0'
