# Changelog

All notable changes to Tablix will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]

### Added
- Nothing yet

### Changed
- Nothing yet

### Fixed
- Nothing yet

---

## [5.1.0] - 2026-04-22

### Added
- **Dynamic header Y detection** - Uses `detect_header_end_y()` instead of hardcoded threshold for accurate column boundary detection
- **Gray pixel saturation filtering** - Prevents gray pixels from falsely matching chromatic palette colors
- **2-decimal percentage support** - Values like 18.41% now use `0.00"%"` format

### Changed
- **Percentage format detection** - Now counts decimal places in source (0, 1, or 2) and applies matching format
- **Color voting algorithm** - Gray pixels (saturation < 30) no longer vote for chromatic colors (saturation > 40)

### Fixed
- False color detection where gray cells (E4E4E4) incorrectly matched light blue (B6D8F6) in palette
- Missing colors in last column of compact-header PDFs (3.pdf) due to wrong reference row selection
- Percentage rounding (18.41% displayed as 18.4%) - now preserves 2 decimal places
- Header Y boundary detection using 50% keyword ratio threshold

---

## [5.0.0] - 2026-04-19

### Added
- **Multi-table page detection** - Automatically splits pages with multiple tables into separate sheets
- **Pixel-based color extraction** - WYSIWYG color sampling for 100% accuracy
- **K-means header clustering (V4)** - Dynamic header detection using clustering algorithm
- **Font-signature filtering (V6)** - Filters overlay text by font metadata
- **Value-based percentage formatting** - Only formats values containing `%`
- **Dynamic value slot count** - Uses actual boundary count instead of hardcoded values
- **REST API endpoint** - Flask-based `/pdf-to-exl` endpoint for web integration
- **Structural validator** - Additional validation for Excel structure integrity
- **Web UI** - Browser-based upload interface (`templates/index.html`)

### Changed
- **Dynamic column detection V3** - Uses relative indexing (1st→Col1, 2nd→Col2)
- **Page type detection V2** - Header-aware detection checking "Sl_no" pattern
- **Y-tolerance** - Increased to 5px for robust row grouping
- **Header proximity window** - Configurable via `HEADER_PROXIMITY_WINDOW`

### Fixed
- Color bleeding between adjacent rows
- Extra empty columns from hardcoded slot counts
- Wrong percentage formatting on non-percentage columns
- Page type misdetection on pages with few rows

---

## [4.0.0] - 2026-04-15

### Added
- **Perfect Engine** - Complete rewrite of extraction algorithm
- **Drawing order awareness** - Later-drawn rectangles win in color matching
- **Neutral color blocking** - Light grays block bleeding but render as white
- **Multi-line header support** - 3-row header structure (Title, Group, Column)

### Changed
- Extraction pipeline now uses `perfect_engine.py` as core
- Color extraction uses per-cell matching instead of row-level

### Fixed
- Unicode icon characters appearing in names
- Overlay text from BI tools contaminating data
- Y-grouping artifacts from interleaved overlay text

---

## [3.0.0] - 2026-04-10

### Added
- **Dynamic column detection** - Auto-detects boundaries from reference row
- **Universal algorithm mode** - Toggle between dynamic and calibrated extraction
- **Validation module** - Cell-by-cell accuracy verification
- **Batch processing** - `--all` flag to process all PDFs in data folder

### Changed
- Column boundaries now auto-detected per page
- Validation runs independently of extraction pipeline

---

## [2.0.0] - 2026-04-05

### Added
- **Color extraction** - Preserves cell background colors in Excel
- **Bold detection** - Detects and applies bold formatting for totals
- **Multi-sheet output** - Each page becomes a separate Excel sheet
- **Detail vs Summary detection** - Different handling for page types

### Changed
- Excel output now includes styling (borders, fonts, alignment)
- Data columns are centered, name columns left-aligned

---

## [1.0.0] - 2026-04-01

### Added
- Initial release
- Basic PDF text extraction using PyMuPDF
- Position-based column mapping
- Excel output generation with openpyxl
- CLI interface via `convert.py`
- Configurable thresholds in `config.py`

---

## Version History Summary

| Version | Date | Highlights |
|---------|------|------------|
| 5.0.0 | 2026-04-19 | Multi-table, pixel colors, K-means headers |
| 4.0.0 | 2026-04-15 | Perfect Engine, drawing order, neutral blocking |
| 3.0.0 | 2026-04-10 | Dynamic columns, validation, batch processing |
| 2.0.0 | 2026-04-05 | Color extraction, bold detection, styling |
| 1.0.0 | 2026-04-01 | Initial release |

---

[Unreleased]: https://github.com/Abhishekgupta1223/Tablix/compare/v5.0.0...HEAD
[5.0.0]: https://github.com/Abhishekgupta1223/Tablix/compare/v4.0.0...v5.0.0
[4.0.0]: https://github.com/Abhishekgupta1223/Tablix/compare/v3.0.0...v4.0.0
[3.0.0]: https://github.com/Abhishekgupta1223/Tablix/compare/v2.0.0...v3.0.0
[2.0.0]: https://github.com/Abhishekgupta1223/Tablix/compare/v1.0.0...v2.0.0
[1.0.0]: https://github.com/Abhishekgupta1223/Tablix/releases/tag/v1.0.0
