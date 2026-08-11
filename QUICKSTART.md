# Quickstart

Get Tablix running in 2 minutes.

## Installation

```bash
# Clone
git clone https://github.com/Abhishekgupta1223/Tablix.git
cd Tablix

# Setup environment
python -m venv .venv
.venv\Scripts\activate      # Windows
# source .venv/bin/activate  # Linux/macOS

# Install
pip install -r requirements.txt
```

## Usage

### Command Line

```bash
# Convert a single PDF
python convert.py data/sample.pdf

# Convert all PDFs in data/
python convert.py --all

# Output goes to output/ folder
```

### Python API

```python
from convert import convert_pdf

convert_pdf("data/report.pdf", "output/report.xlsx")
```

### REST API

```bash
# Start server
python api.py

# POST a PDF
curl -X POST -F "file=@report.pdf" http://localhost:5000/pdf-to-exl --output result.xlsx
```

Or open http://localhost:5000 in browser for the web interface.

## Verify Installation

```bash
pytest tests/ -v
```

All 38 tests should pass.

## Next Steps

- See [README.md](README.md) for full documentation
- Check [ARCHITECTURE.md](ARCHITECTURE.md) for technical details
