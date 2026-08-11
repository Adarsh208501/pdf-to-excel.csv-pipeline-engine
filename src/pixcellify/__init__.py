"""
Pixcellify — High-precision image-to-Excel converter
=====================================================

Convert structured tabular report screenshots into fully-formatted
Excel workbooks using morphological grid detection, Tesseract OCR,
and deterministic colour formatting.

Quick Start
-----------
>>> from pixcellify import PixcellifyConverter
>>> converter = PixcellifyConverter()
>>> converter.convert("report.jpeg", "report.xlsx")
"""

from __future__ import annotations

__version__ = "2.6.0"
__author__ = "Abhishek Gupta"

from pixcellify.converter import PixcellifyConverter
from pixcellify.config import PipelineConfig

__all__ = [
    "PixcellifyConverter",
    "PipelineConfig",
    "__version__",
]
