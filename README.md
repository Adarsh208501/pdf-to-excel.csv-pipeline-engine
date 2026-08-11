<div align="center">

<img src="https://img.shields.io/badge/⚡-Tablix-blue?style=for-the-badge&labelColor=0a0a0a" alt="Tablix" height="40"/>

# Precision PDF Table Extraction

**Transform complex PDF tables into perfectly formatted Excel spreadsheets**

[![Accuracy](https://img.shields.io/badge/Color_Accuracy-100%25-28A745?style=for-the-badge&logo=checkmarx&logoColor=white)](output/sample_output.xlsx)
[![Value Accuracy](https://img.shields.io/badge/Value_Accuracy-100%25-28A745?style=for-the-badge)](output/sample_output.xlsx)

[![Python](https://img.shields.io/badge/Python-3.10+-3776AB?style=flat-square&logo=python&logoColor=white)](https://python.org)
[![PyMuPDF](https://img.shields.io/badge/PyMuPDF-1.23+-00A86B?style=flat-square)](https://pymupdf.readthedocs.io/)
[![Flask](https://img.shields.io/badge/Flask-REST_API-000000?style=flat-square&logo=flask)](https://flask.palletsprojects.com/)
[![License](https://img.shields.io/badge/License-MIT-F7DF1E?style=flat-square)](LICENSE)
[![Tests](https://img.shields.io/badge/Tests-38_Passing-28A745?style=flat-square)](tests/)

<br/>

[**Quick Start**](#-quick-start) · [**Features**](#-features) · [**REST API**](#-rest-api) · [**How It Works**](#-how-it-works)

</div>

<br/>

## 🎯 Overview

Tablix uses **position-based text extraction** to convert PDF tables to Excel with exceptional precision. Unlike OCR-based solutions that interpret images, Tablix directly reads the text layer — preserving exact values, formatting, and **100% accurate cell colors**.

**Key highlights:**
- 🎨 **10,890 colored cells** extracted with 100% accuracy
- 📑 **Intelligent sheet naming** from PDF page titles
- ⚡ **100+ sheets from 8 PDFs** with minimal memory footprint
- 📊 **Dynamic decimal precision** (0%, 5.0%, 18.41% all preserved)
- 🏭 **Yield-loss & PowerBI** report extraction

> 📥 **See it in action:** Run `python convert.py data/data.pdf` to generate a 30-page conversion with meaningful sheet names like "Sabrang Summary", "Neucolor+ EAST & N-E".

<br/>

## ✨ Features

<table>
<tr>
<td width="50%">

### 📐 Precision Extraction
- Direct text extraction (no OCR)
- X/Y coordinate mapping
- Dynamic column detection
- Multi-line text merging

</td>
<td width="50%">

### 🎨 100% Color Accuracy
- **Vector-based color extraction**
- Gray, green, yellow, orange, red tones
- TOTAL row highlighting preserved
- Multi-page color consistency

</td>
</tr>
<tr>
<td width="50%">

### 📑 Intelligent Sheet Naming
- Auto-parses PDF page titles
- Product + Zone naming: `"Sabrang EAST"`
- Zone abbreviations: `"N-E"` for NORTH-EAST
- Handles 31-char Excel limit

</td>
<td width="50%">

### ⚡ Performance
- ~2 seconds for 30 pages
- Under 100MB memory
- **100% value accuracy** validated
- 40+ specialized algorithms

</td>
</tr>
</table>

<br/>

## 🔄 How It Works

```mermaid
flowchart LR
    subgraph Input
        A[📄 PDF File]
    end
    
    subgraph Processing
        B[📖 PyMuPDF\nText Extraction]
        C[🔍 Perfect Engine\nParsing & Filtering]
        D[🎨 Perfect Colors\nVector Extraction]
        E[✅ Validator\nStructural Check]
    end
    
    subgraph Output
        F[📗 Excel File]
    end
    
    A --> B --> C --> D --> E --> F
    
    style A fill:#e3f2fd,stroke:#1976d2,stroke-width:2px
    style F fill:#e8f5e9,stroke:#388e3c,stroke-width:2px
    style B fill:#fff3e0,stroke:#f57c00
    style C fill:#fff3e0,stroke:#f57c00
    style D fill:#fff3e0,stroke:#f57c00
    style E fill:#fff3e0,stroke:#f57c00
```

<br/>

### 🧠 Core Pipeline

```mermaid
flowchart TB
    subgraph Stage1 [" 1️⃣ Extract "]
        A1[Read PDF with PyMuPDF] --> A2[Get text spans with positions]
        A2 --> A3[Extract colored rectangles]
    end
    
    subgraph Stage2 [" 2️⃣ Filter "]
        B1[Remove Unicode icons\nU+E000-F8FF] --> B2[Filter overlay text\nBI tool elements]
        B2 --> B3[Skip headers/footers\nY threshold]
    end
    
    subgraph Stage3 [" 3️⃣ Structure "]
        C1[Group by Y coordinate\n5px tolerance] --> C2[Detect column boundaries\nfrom reference row]
        C2 --> C3[Map text to columns\nX position matching]
    end
    
    subgraph Stage4 [" 4️⃣ Output "]
        D1[Match colors to cells] --> D2[Format Excel sheet]
        D2 --> D3[Save workbook]
    end
    
    Stage1 --> Stage2 --> Stage3 --> Stage4
    
    style Stage1 fill:#e3f2fd,stroke:#1976d2
    style Stage2 fill:#fce4ec,stroke:#c2185b
    style Stage3 fill:#fff8e1,stroke:#ffa000
    style Stage4 fill:#e8f5e9,stroke:#388e3c
```

<br/>

## 🚀 Quick Start

### Installation

```bash
git clone https://github.com/Abhishekgupta1223/Tablix.git
cd Tablix

# Create virtual environment
python -m venv .venv
.venv\Scripts\activate      # Windows
source .venv/bin/activate   # Linux/Mac

# Install dependencies
pip install -r requirements.txt
```

### CLI Usage

```bash
# Convert default (data/data.pdf → output/sample_output.xlsx)
python convert.py

# Convert specific PDF
python convert.py data/report.pdf -o output/report.xlsx

# Convert with validation (100% accuracy check)
python convert.py data/data.pdf -o output/sample_output.xlsx -v

# Convert ALL PDFs in data/ folder with validation
python convert.py --all -v

# Quiet mode (suppress progress)
python convert.py -q
```

**Sheet names are auto-generated from page titles:**
```
"SALES REPORT - CCL - Sabrang as on 2/2/2026 Summary"  →  "Sabrang Summary"
"SALES REPORT - GL - Neucolor+ as on 2/2/2026 EAST"   →  "Neucolor+ EAST"
```

### Command Flags

| Flag | Description |
|------|-------------|
| `-v, --validate` | Run validation after conversion |
| `-a, --all` | Process ALL PDFs in data/ folder |
| `-o, --output` | Specify output Excel path |
| `-q, --quiet` | Suppress progress output |

<br/>

## 🌐 REST API

```bash
# Start the server
python api.py

# POST a PDF, get Excel back
curl -X POST -F "file=@report.pdf" http://localhost:5000/pdf-to-exl -o result.xlsx
```

Or open **http://localhost:5000** for the web interface.

<br/>

## 🐍 Python API

```python
from convert import convert_pdf

# Simple conversion
stats = convert_pdf('data/data.pdf', 'output/result.xlsx')

# With validation
stats = convert_pdf(
    'data/report.pdf',
    output_path='output/report.xlsx',
    validate=True
)

print(f"✓ {stats['sheets']} sheets, {stats['total_rows']} rows, {stats['colored_cells']} colored cells")
```

<br/>

## 📁 Project Structure

```
Tablix/
│
├── convert.py              # 🚀 CLI entry point + sheet naming
├── api.py                  # 🌐 REST API server
├── requirements.txt        # 📦 Dependencies
│
├── src/                    # ⚙️ Core engine
│   ├── config.py           #    Settings & thresholds
│   ├── extractor.py        #    PDF orchestrator
│   ├── perfect_engine.py   #    Main extraction algorithm
│   ├── dynamic_columns.py  #    Auto column boundary detection
│   ├── yield_loss_engine.py#    Yield-loss & PowerBI reports
│   ├── perfect_colors.py   #    Vector-based color extraction
│   ├── pixel_colors.py     #    Fallback pixel sampling
│   ├── color_handler.py    #    Color utilities
│   └── excel_writer.py     #    Excel generation
│
├── validation/             # ✅ Accuracy verification
│   ├── validator.py        #    Cell-by-cell comparison
│   └── structural_validator.py  # Structure checks
│
├── templates/              # 🖥️ Web UI
│   └── index.html
│
├── tests/                  # 🧪 Test suite (38 tests)
│   ├── test_converter.py
│   └── test_yield_loss_engine.py
│
├── data/                   # 📥 Input PDFs
└── output/                 # 📤 Generated Excel files
```

<br/>

## ⚙️ Configuration

Edit `src/config.py` to customize:

```python
# Y position where data starts (skip headers)
HEADER_Y_THRESHOLD = 170

# Tolerance for grouping text into rows
Y_GROUPING_TOLERANCE = 5

# BI tool elements to filter out
OVERLAY_KEYWORDS = ['TargetMTD', 'MOU/Day', 'Category', ...]

# Background colors to ignore
SKIP_COLORS = {'FFFFFF', '000000', '0E1833', ...}
```

<br/>

## 🧪 Testing & Validation

```bash
# Run all tests
pytest tests/ -v

# With coverage
pytest tests/ --cov=src --cov-report=term-missing

# Validate single file
python convert.py data/data.pdf -v

# Validate ALL files at once
python convert.py --all -v
```

### Validation Output
```
================================================================================
VALIDATION SUMMARY
================================================================================
  Total Pages:    30
  Perfect Pages:  30
  Colored Cells:  6,406
  Value Accuracy: 8298/8298 (100.00%)
  Name Accuracy:  999/999 (100.00%)

PERFECT MATCH! All values and names validated successfully.
================================================================================
```

<br/>

## 📊 Supported Formats

| Input | Output |
|-------|--------|
| PDF with text layer | Excel (.xlsx) |
| Multi-page documents | Multi-sheet workbook |
| Colored cells | **100% preserved colors** |
| Tabular data | Structured rows/columns |

### 🎨 Supported Highlight Colors

| Color | Hex Code | Usage |
|-------|----------|-------|
| ⬜ Light Gray | `E6E6E6` | TOTAL rows (G.Total) |
| ⬜ Medium Gray | `D3D3D3` | DEALER/E-SALE totals |
| ⬜ Dark Gray | `CCCCCC` | Summary highlights |
| 🟢 Light Green | `CBECAC` | Positive indicators |
| 🟢 Pale Green | `ECFADF` | Achievement rows |
| 🟡 Yellow | `FEE69E` | Warnings |
| 🟠 Orange | `FFBE00` | Alerts |
| 🟠 Deep Orange | `FF7800` | Critical alerts |
| 🔴 Red | `FF2400` | Negative indicators |

> **Note:** Tablix works with text-based PDFs. Scanned documents require OCR preprocessing.

<br/>

## 🤝 Contributing

```bash
# Fork & clone
git clone https://github.com/YOUR_USERNAME/Tablix.git

# Create branch
git checkout -b feature/amazing-feature

# Make changes, then test
pytest tests/ -v

# Commit & push
git commit -m "Add amazing feature"
git push origin feature/amazing-feature

# Open Pull Request
```

<br/>

## 📄 License

MIT License — see [LICENSE](LICENSE) for details.

<br/>

---

<div align="center">

**Built with precision. Designed for accuracy.**

⚡ 100+ sheets • 8 PDFs • 38 tests • Precision extraction

<br/>

<sub>Made with ❤️ by Abhishek Gupta</sub>

</div>