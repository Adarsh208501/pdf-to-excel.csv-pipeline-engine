"""
Test Suite for PDF to Excel Converter

Tests extraction accuracy, color handling, and Excel generation.
"""

import pytest
import sys
from pathlib import Path

# Add parent to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from src.config import DATA_DIR, OUTPUT_DIR, COLUMN_BOUNDARIES
from src.extractor import PDFExtractor
from src.color_handler import ColorHandler
from src.excel_writer import ExcelWriter


class TestPDFExtractor:
    """Test PDF extraction functionality."""
    
    @pytest.fixture
    def sample_pdf(self):
        """Get path to sample PDF."""
        pdf_path = DATA_DIR / 'data.pdf'
        if not pdf_path.exists():
            pytest.skip("Sample PDF not found")
        return str(pdf_path)
    
    def test_extractor_opens_pdf(self, sample_pdf):
        """Test that extractor can open PDF."""
        with PDFExtractor(sample_pdf) as extractor:
            assert extractor.page_count > 0
    
    def test_extractor_page_count(self, sample_pdf):
        """Test page count matches expected."""
        with PDFExtractor(sample_pdf) as extractor:
            assert extractor.page_count == 30
    
    def test_extract_page_returns_rows(self, sample_pdf):
        """Test that page extraction returns data rows."""
        with PDFExtractor(sample_pdf) as extractor:
            rows = extractor.extract_page(0)
            assert len(rows) > 0
            assert any(r.get('is_data') for r in rows)
    
    def test_is_numeric(self):
        """Test numeric detection."""
        assert PDFExtractor.is_numeric('123') == True
        assert PDFExtractor.is_numeric('12.5') == True
        assert PDFExtractor.is_numeric('1,234') == True
        assert PDFExtractor.is_numeric('50%') == True
        assert PDFExtractor.is_numeric('abc') == False
        assert PDFExtractor.is_numeric('') == False
    
    def test_is_overlay_text(self):
        """Test overlay text detection."""
        assert PDFExtractor.is_overlay_text('TargetMTD') == True
        assert PDFExtractor.is_overlay_text('MOU/Day_fp') == True
        assert PDFExtractor.is_overlay_text('WEST BENGAL') == False
        assert PDFExtractor.is_overlay_text('123') == False
    
    def test_get_column_index(self):
        """Test column index mapping."""
        assert PDFExtractor.get_column_index(50) == 0   # Name column
        assert PDFExtractor.get_column_index(150) == 1  # Target
        assert PDFExtractor.get_column_index(200) == 2  # MOU FY
        assert PDFExtractor.get_column_index(900) == 9  # Extended boundary (up to 1000)
        assert PDFExtractor.get_column_index(1100) == -1  # Out of bounds


class TestColorHandler:
    """Test color handling functionality."""
    
    def test_hex_to_rgb(self):
        """Test hex to RGB conversion."""
        assert ColorHandler.hex_to_rgb('FF0000') == (255, 0, 0)
        assert ColorHandler.hex_to_rgb('00FF00') == (0, 255, 0)
        assert ColorHandler.hex_to_rgb('0000FF') == (0, 0, 255)
    
    def test_rgb_to_hex(self):
        """Test RGB to hex conversion."""
        assert ColorHandler.rgb_to_hex(255, 0, 0) == 'FF0000'
        assert ColorHandler.rgb_to_hex(0, 255, 0) == '00FF00'
        assert ColorHandler.rgb_to_hex(0, 0, 255) == '0000FF'
    
    def test_find_cell_color_empty(self):
        """Test finding color with no rectangles."""
        assert ColorHandler.find_cell_color([], 100, 100) is None
    
    def test_get_color_summary(self):
        """Test color summary generation."""
        rects = [
            {'rect': None, 'color': 'FF0000'},
            {'rect': None, 'color': 'FF0000'},
            {'rect': None, 'color': '00FF00'},
        ]
        summary = ColorHandler.get_color_summary(rects)
        assert summary == {'FF0000': 2, '00FF00': 1}


class TestExcelWriter:
    """Test Excel writing functionality."""
    
    def test_writer_creates_workbook(self):
        """Test that writer creates workbook."""
        writer = ExcelWriter()
        assert writer.workbook is not None
        assert writer.sheet_count == 0
    
    def test_add_sheet(self):
        """Test adding a sheet with data."""
        writer = ExcelWriter()
        rows = [
            {'name': 'Test Row', 'values': ['100', '200', '300'], 'colors': [], 'is_data': True}
        ]
        count = writer.add_sheet('TestSheet', rows)
        assert count == 1
        assert writer.sheet_count == 1
    
    def test_unique_sheet_names(self):
        """Test that duplicate sheet names are handled."""
        writer = ExcelWriter()
        rows = [{'name': 'Test', 'values': ['1'], 'colors': [], 'is_data': True}]
        
        writer.add_sheet('Sheet', rows)
        writer.add_sheet('Sheet', rows)
        writer.add_sheet('Sheet', rows)
        
        assert writer.sheet_count == 3
    
    def test_parse_value(self):
        """Test value parsing."""
        assert ExcelWriter._parse_value('123') == 123
        assert ExcelWriter._parse_value('12.5') == 12.5
        assert ExcelWriter._parse_value('1,234') == 1234
        assert ExcelWriter._parse_value('50%') == 50
        assert ExcelWriter._parse_value('abc') == 'abc'


class TestPerfectEngine:
    """Test perfect_engine.py filtering and extraction logic."""
    
    def test_is_valid_name_rejects_percentages(self):
        """Test that percentage values are not considered valid names."""
        from src.perfect_engine import is_valid_name
        
        # Percentages should NOT be valid names
        assert is_valid_name('43%') == False
        assert is_valid_name('88%') == False
        assert is_valid_name('100%') == False
        assert is_valid_name('0%') == False
        
        # Regular names should be valid
        assert is_valid_name('Sheet') == True
        assert is_valid_name('WEST') == True
        assert is_valid_name('CCL') == True
        assert is_valid_name('GL-Narrow') == True
    
    def test_is_valid_name_rejects_numbers(self):
        """Test that numeric values are not considered valid names."""
        from src.perfect_engine import is_valid_name
        
        # Numbers should NOT be valid names
        assert is_valid_name('123') == False
        assert is_valid_name('1234') == False
        assert is_valid_name('12.5') == False
        assert is_valid_name('1,234') == False
        
        # Mixed alphanumeric should be valid (e.g., product codes)
        assert is_valid_name('GL-Narrow') == True
        assert is_valid_name('Neucolor+') == True
    
    def test_is_row_skip_text_allows_sheet(self):
        """Test that 'Sheet' is NOT skipped (it's a valid summary row)."""
        from src.perfect_engine import is_row_skip_text
        
        # Sheet should NOT be skipped - it contains valid totals
        assert is_row_skip_text('Sheet') == False
        
        # Other row names should not be skipped
        assert is_row_skip_text('WEST') == False
        assert is_row_skip_text('CCL') == False
    
    def test_is_sub_header_row_preserves_data_rows(self):
        """Test that rows with numeric data are NOT skipped as sub-headers."""
        from src.perfect_engine import is_sub_header_row
        
        # Pure sub-header row (no data) - SHOULD be skipped
        subheader_only = ['Product', 'Dealer', 'Esales', 'Total', 'No of Days']
        assert is_sub_header_row(subheader_only) == True
        
        # Data row with some header keywords merged (Y-grouping issue)
        # Should NOT be skipped because it has numeric values
        merged_row = ['Product', 'Dealer', 'Total', 'WEST', '148', '0', '148', '15']
        assert is_sub_header_row(merged_row) == False
        
        # Pure data row - should NOT be skipped
        data_row = ['WEST', '148', '0', '148', '15', '0', '110', '0', '38']
        assert is_sub_header_row(data_row) == False


class TestRowExtraction:
    """Test that specific rows are correctly extracted."""
    
    @pytest.fixture
    def pdf_4(self):
        """Get path to data/4.pdf."""
        pdf_path = DATA_DIR / '4.pdf'
        if not pdf_path.exists():
            pytest.skip("data/4.pdf not found")
        return str(pdf_path)
    
    @pytest.fixture
    def pdf_3(self):
        """Get path to data/3.pdf."""
        pdf_path = DATA_DIR / '3.pdf'
        if not pdf_path.exists():
            pytest.skip("data/3.pdf not found")
        return str(pdf_path)
    
    def test_sheet_rows_extracted(self, pdf_4):
        """Test that Sheet summary rows are extracted from PDF."""
        import fitz
        
        # Count Sheet rows in PDF
        doc = fitz.open(pdf_4)
        pdf_sheet_count = 0
        for page_num in range(len(doc)):
            page = doc[page_num]
            blocks = page.get_text('dict')['blocks']
            for block in blocks:
                if 'lines' in block:
                    for line in block['lines']:
                        for span in line['spans']:
                            if span['text'].strip() == 'Sheet' and span['bbox'][0] < 50:
                                pdf_sheet_count += 1
        doc.close()
        
        # Count Sheet rows in extraction
        with PDFExtractor(pdf_4) as extractor:
            excel_sheet_count = 0
            for page_num in range(extractor.page_count):
                rows = extractor.extract_page(page_num)
                for row in rows:
                    if row.get('name') == 'Sheet':
                        excel_sheet_count += 1
        
        assert excel_sheet_count == pdf_sheet_count, \
            f"Expected {pdf_sheet_count} Sheet rows, got {excel_sheet_count}"
    
    def test_west_rows_extracted(self, pdf_4):
        """Test that all WEST rows are extracted (including Y-merge edge case)."""
        import fitz
        
        # Count WEST rows in PDF
        doc = fitz.open(pdf_4)
        pdf_west_count = 0
        for page_num in range(len(doc)):
            page = doc[page_num]
            blocks = page.get_text('dict')['blocks']
            for block in blocks:
                if 'lines' in block:
                    for line in block['lines']:
                        for span in line['spans']:
                            if span['text'].strip() == 'WEST' and span['bbox'][0] < 50:
                                pdf_west_count += 1
        doc.close()
        
        # Count WEST rows in extraction
        with PDFExtractor(pdf_4) as extractor:
            excel_west_count = 0
            for page_num in range(extractor.page_count):
                rows = extractor.extract_page(page_num)
                for row in rows:
                    if row.get('name') == 'WEST':
                        excel_west_count += 1
        
        assert excel_west_count == pdf_west_count, \
            f"Expected {pdf_west_count} WEST rows, got {excel_west_count}"
    
    def test_sheet_name_not_polluted_by_values(self, pdf_3):
        """Test that Sheet row name doesn't include percentage values."""
        with PDFExtractor(pdf_3) as extractor:
            for page_num in range(extractor.page_count):
                rows = extractor.extract_page(page_num)
                for row in rows:
                    name = row.get('name', '')
                    if 'Sheet' in name:
                        # Name should be exactly 'Sheet', not 'Sheet 43%'
                        assert name == 'Sheet', \
                            f"Sheet row name polluted: '{name}'"


class TestIntegration:
    """Integration tests for full conversion."""
    
    @pytest.fixture
    def sample_pdf(self):
        """Get path to sample PDF."""
        pdf_path = DATA_DIR / 'data.pdf'
        if not pdf_path.exists():
            pytest.skip("Sample PDF not found")
        return str(pdf_path)
    
    def test_full_conversion(self, sample_pdf, tmp_path):
        """Test full PDF to Excel conversion."""
        output_path = tmp_path / 'test_output.xlsx'
        
        with PDFExtractor(sample_pdf) as extractor:
            writer = ExcelWriter()
            
            for page_num in range(min(3, extractor.page_count)):  # Test first 3 pages
                page = extractor.get_page(page_num)
                colored_rects = ColorHandler.extract_cell_colors(page)
                rows = extractor.extract_page(page_num, colored_rects)
                
                if rows:
                    sheet_name = extractor.get_sheet_name(page_num)
                    writer.add_sheet(sheet_name, rows)
            
            writer.save(str(output_path))
        
        assert output_path.exists()
        assert output_path.stat().st_size > 0


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
