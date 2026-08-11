"""
Excel Writer Module

Generates formatted Excel workbooks from extracted PDF data.
Handles cell styling, colors, borders, and column formatting.
Matches PDF styling exactly: fonts, alignment, widths, number formats.
"""

import openpyxl
from openpyxl.styles import PatternFill, Font, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from typing import List, Dict, Any, Optional
from pathlib import Path

from .config import (
    COLUMN_HEADERS_MULTILINE,
    SUMMARY_HEADERS_MULTILINE,
    DETAIL_HEADERS_MULTILINE,
    COLUMN_WIDTHS,
    HEADER_BG_COLOR,
    HEADER_FONT_COLOR,
    PERCENTAGE_COLUMNS,
    SUMMARY_PAGE_INDICES,
    FONT_NAME,
    FONT_SIZE_DATA,
    FONT_SIZE_HEADER,
    HEADER_ROW_HEIGHT,
)


class ExcelWriter:
    """
    Generates formatted Excel workbooks from extracted PDF data.
    
    Handles:
    - Workbook and sheet creation
    - Header styling with multi-line text
    - Cell border formatting
    - Color preservation from PDF
    - Column width optimization matching PDF
    - Different styling for Summary vs Detail pages
    - Percentage formatting for specific columns
    """
    
    def __init__(self):
        """Initialize the Excel writer with a new workbook."""
        self.workbook = openpyxl.Workbook()
        # Remove default sheet
        self.workbook.remove(self.workbook.active)
        self.sheet_names_used = set()
        self.page_counter = 0  # Track page index for styling
        
        # Define border style
        self.thin_border = Border(
            left=Side(style='thin'),
            right=Side(style='thin'),
            top=Side(style='thin'),
            bottom=Side(style='thin')
        )
    
    def add_sheet(self, sheet_name: str, rows: List[Dict[str, Any]], 
                  page_idx: int = None, headers: List[str] = None,
                  header_layers: Dict = None) -> int:
        """
        Add a new sheet with data rows.
        
        Args:
            sheet_name: Desired sheet name (will be made unique if needed)
            rows: List of row data dictionaries
            page_idx: Page index (0-based) for determining styling
            headers: Optional list of header strings (backward compat)
            header_layers: Optional dict with 'title', 'group_headers', 'column_headers'
            
        Returns:
            Number of data rows written
        """
        # Use internal counter if page_idx not provided
        if page_idx is None:
            page_idx = self.page_counter
        self.page_counter += 1
        
        # Determine if this is a summary page (different styling)
        is_summary = page_idx in SUMMARY_PAGE_INDICES
        
        # Detect if this is a detail page (has S.No.) from first data row
        is_detail_page = False
        for row in rows:
            if row.get('is_data'):
                is_detail_page = row.get('is_detail_page', False)
                break
        
        # Ensure unique sheet name
        unique_name = self._get_unique_sheet_name(sheet_name)
        
        # Create sheet
        ws = self.workbook.create_sheet(title=unique_name[:31])  # Excel 31 char limit
        
        # Write headers (use header_layers if provided)
        if header_layers:
            data_start_row = self._write_header_layers(ws, header_layers, is_detail_page)
        elif headers:
            self._write_headers(ws, is_detail_page, headers)
            data_start_row = 2
        else:
            self._write_headers(ws, is_detail_page)
            data_start_row = 2
        
        # Write data rows with page-specific styling
        row_count = self._write_data_rows(ws, rows, is_summary, is_detail_page, 
                                          start_row=data_start_row)
        
        # Set column widths to match PDF
        self._set_column_widths(ws, is_detail_page)
        
        return row_count
    
    def _get_unique_sheet_name(self, base_name: str) -> str:
        """
        Generate a unique sheet name.
        
        Args:
            base_name: Desired base name
            
        Returns:
            Unique sheet name (may have suffix like _1, _2)
        """
        name = base_name
        counter = 1
        while name in self.sheet_names_used:
            name = f"{base_name}_{counter}"
            counter += 1
        self.sheet_names_used.add(name)
        return name
    
    def _write_header_layers(self, ws, header_layers: Dict, 
                              is_detail_page: bool = False) -> int:
        """
        Write multi-row header structure: Title, [Subtitle], Group Headers, Column Headers.
        
        Returns:
            The row number where data should start
        """
        from openpyxl.utils import get_column_letter
        
        title = header_layers.get('title', '')
        subtitle = header_layers.get('subtitle', '')
        group_headers = header_layers.get('group_headers', [])
        column_headers = header_layers.get('column_headers', [])
        
        num_cols = max(len(column_headers), len(group_headers), 1)
        current_row = 1
        
        # --- ROW 1: TITLE (merged, centered, dark navy matching PDF border) ---
        title_fill = PatternFill(start_color='0E1934', end_color='0E1934', fill_type='solid')
        title_font = Font(name=FONT_NAME, size=12, color='FFFFFF', bold=True)
        title_align = Alignment(horizontal='center', vertical='center', wrap_text=True)
        
        if title:
            ws.merge_cells(start_row=current_row, start_column=1, end_row=current_row, end_column=num_cols)
            title_cell = ws.cell(row=current_row, column=1, value=title)
            title_cell.fill = title_fill
            title_cell.font = title_font
            title_cell.alignment = title_align
            title_cell.border = self.thin_border
            # Apply border to merged area
            for col in range(2, num_cols + 1):
                c = ws.cell(row=current_row, column=col)
                c.border = self.thin_border
        else:
            # Even without title, put a placeholder
            for col in range(1, num_cols + 1):
                c = ws.cell(row=current_row, column=col)
                c.fill = title_fill
                c.border = self.thin_border
        
        ws.row_dimensions[current_row].height = 25
        current_row += 1
        
        # --- OPTIONAL: SUBTITLE ROW (e.g. "Report - 4.01") ---
        if subtitle:
            subtitle_fill = PatternFill(start_color='1A2744', end_color='1A2744', fill_type='solid')
            subtitle_font = Font(name=FONT_NAME, size=10, color='FFFFFF', bold=True)
            subtitle_align = Alignment(horizontal='left', vertical='center', wrap_text=True)
            
            ws.merge_cells(start_row=current_row, start_column=1, end_row=current_row, end_column=num_cols)
            sub_cell = ws.cell(row=current_row, column=1, value=subtitle)
            sub_cell.fill = subtitle_fill
            sub_cell.font = subtitle_font
            sub_cell.alignment = subtitle_align
            sub_cell.border = self.thin_border
            for col in range(2, num_cols + 1):
                c = ws.cell(row=current_row, column=col)
                c.border = self.thin_border
            
            ws.row_dimensions[current_row].height = 20
            current_row += 1
        
        # --- GROUP HEADERS (PDF grayish-blue #E3E9F5) — skip if empty ---
        has_group_content = any(h.strip() for h in group_headers if h)
        if has_group_content:
            group_fill = PatternFill(start_color='E3E9F5', end_color='E3E9F5', fill_type='solid')
            group_font = Font(name=FONT_NAME, size=FONT_SIZE_HEADER, color='333333', bold=True)
            group_align = Alignment(horizontal='center', vertical='center', wrap_text=True)
            
            for col_idx, header in enumerate(group_headers[:num_cols], 1):
                cell = ws.cell(row=current_row, column=col_idx, value=header if header else '')
                cell.fill = group_fill
                cell.font = group_font
                cell.alignment = group_align
                cell.border = self.thin_border
            # Fill remaining cols
            for col_idx in range(len(group_headers) + 1, num_cols + 1):
                cell = ws.cell(row=current_row, column=col_idx)
                cell.fill = group_fill
                cell.border = self.thin_border
            
            ws.row_dimensions[current_row].height = 22
            current_row += 1
        
        # --- COLUMN HEADERS ---
        header_fill = PatternFill(
            start_color=HEADER_BG_COLOR,
            end_color=HEADER_BG_COLOR,
            fill_type='solid'
        )
        header_font = Font(
            name=FONT_NAME,
            size=FONT_SIZE_HEADER,
            color=HEADER_FONT_COLOR,
            bold=True
        )
        header_align = Alignment(
            horizontal='center',
            vertical='center',
            wrap_text=True
        )
        
        for col_idx, header in enumerate(column_headers[:num_cols], 1):
            cell = ws.cell(row=current_row, column=col_idx, value=header)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = header_align
            cell.border = self.thin_border
        # Fill remaining cols
        for col_idx in range(len(column_headers) + 1, num_cols + 1):
            cell = ws.cell(row=current_row, column=col_idx)
            cell.fill = header_fill
            cell.border = self.thin_border
        
        ws.row_dimensions[current_row].height = HEADER_ROW_HEIGHT
        current_row += 1
        
        return current_row  # data starts at this row
    
    def _write_headers(self, ws, is_detail_page: bool = False, 
                       dynamic_headers: List[str] = None) -> None:
        """
        Write formatted header row with multi-line text matching PDF.
        (Legacy single-row format)
        """
        # Use dynamic headers if provided and sufficient, else fall back to defaults
        if dynamic_headers and len(dynamic_headers) >= 5:
            headers = dynamic_headers
        else:
            # Fallback to hardcoded headers
            headers = DETAIL_HEADERS_MULTILINE if is_detail_page else SUMMARY_HEADERS_MULTILINE
        
        # Header styling
        header_fill = PatternFill(
            start_color=HEADER_BG_COLOR,
            end_color=HEADER_BG_COLOR,
            fill_type='solid'
        )
        header_font = Font(
            name=FONT_NAME,
            size=FONT_SIZE_HEADER,
            color=HEADER_FONT_COLOR,
            bold=True
        )
        header_align = Alignment(
            horizontal='center',
            vertical='center',
            wrap_text=True
        )
        
        for col, header in enumerate(headers, 1):
            cell = ws.cell(row=1, column=col, value=header)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = header_align
            cell.border = self.thin_border
        
        # Set header row height for wrapped text
        ws.row_dimensions[1].height = HEADER_ROW_HEIGHT
    
    def _write_data_rows(self, ws, rows: List[Dict], is_summary: bool, 
                         is_detail_page: bool = False, start_row: int = 2) -> int:
        """
        Write data rows with formatting matching PDF style.
        
        Args:
            ws: Worksheet object
            rows: List of row data dictionaries
            is_summary: True for summary pages (bold, centered)
            is_detail_page: True if this is a detail page (has S.No. column)
            start_row: Row number to start writing data (default 2, or 4 with 3-row headers)
            
        Returns:
            Number of data rows written
        """
        # Define fonts for summary vs detail pages
        if is_summary:
            data_font = Font(name=FONT_NAME, size=FONT_SIZE_DATA, bold=True)
            name_font = Font(name=FONT_NAME, size=FONT_SIZE_DATA, bold=True)
        else:
            data_font = Font(name=FONT_NAME, size=FONT_SIZE_DATA, bold=False)
            name_font = Font(name=FONT_NAME, size=FONT_SIZE_DATA, bold=False)
        
        # ALL data values should be CENTERED (matches PDF styling)
        data_align = Alignment(horizontal='center', vertical='center')
        
        # Bold versions for total rows (detected from PDF)
        bold_data_font = Font(name=FONT_NAME, size=FONT_SIZE_DATA, bold=True)
        bold_name_font = Font(name=FONT_NAME, size=FONT_SIZE_DATA, bold=True)
        
        name_align = Alignment(horizontal='left', vertical='center')
        sno_align = Alignment(horizontal='center', vertical='center')
        
        excel_row = start_row  # Start after header rows
        
        for row in rows:
            # Skip title rows
            if row.get('is_title'):
                continue
            
            # Check if this row should be bold (total rows)
            row_is_bold = row.get('is_bold', False)
            cur_data_font = bold_data_font if row_is_bold else data_font
            cur_name_font = bold_name_font if row_is_bold else name_font
            
            if is_detail_page:
                # Detail page: S.No. in Col A, Buyer in Col B, Data in Cols C-J
                # Write S.No. column (Column A)
                sno = row.get('sno', '')
                sno_cell = ws.cell(row=excel_row, column=1, value=sno if sno else '')
                sno_cell.border = self.thin_border
                sno_cell.font = cur_data_font
                sno_cell.alignment = sno_align
                
                # Apply color to S.No. column if present (colors[0] is S.No. column)
                colors = row.get('colors', [])
                if len(colors) > 0 and colors[0]:
                    sno_cell.fill = PatternFill(
                        start_color=colors[0],
                        end_color=colors[0],
                        fill_type='solid'
                    )
                
                # Write name column (Column B)
                name = row.get('name', '').strip()
                name_cell = ws.cell(row=excel_row, column=2, value=name)
                name_cell.border = self.thin_border
                name_cell.font = cur_name_font
                name_cell.alignment = name_align
                
                # Apply color to name column if present
                if len(colors) > 1 and colors[1]:  # colors[1] is buyer column for detail
                    name_cell.fill = PatternFill(
                        start_color=colors[1],
                        end_color=colors[1],
                        fill_type='solid'
                    )
                
                # Write data columns (start at column C). For the legacy
                # 10-column corpus `values` is length 8 so behavior is
                # unchanged; for wide layouts the actual extracted length
                # (e.g. 30) is honored.
                values = row.get('values', [])

                for col_idx, value in enumerate(values):
                    cell = ws.cell(row=excel_row, column=col_idx + 3)  # Start at col 3
                    
                    # Set value with proper formatting
                    if value:
                        # Check if original value has % BEFORE parsing
                        original_str = str(value)
                        has_percent = '%' in original_str
                        parsed_value = self._parse_value(value, col_idx)
                        cell.value = parsed_value
                        
                        # Apply % format ONLY if original value had %
                        # Check ORIGINAL STRING for decimal places (e.g., "5.0%" vs "5%" vs "18.41%")
                        # This preserves the source PDF formatting exactly
                        if has_percent and isinstance(parsed_value, (int, float)):
                            decimal_part = original_str.replace('%', '').split('.')
                            if len(decimal_part) == 2 and decimal_part[1]:
                                num_decimals = len(decimal_part[1])
                                if num_decimals >= 2:
                                    cell.number_format = '0.00"%"'
                                else:
                                    cell.number_format = '0.0"%"'
                            else:
                                cell.number_format = '0"%"'
                    
                    # Apply formatting
                    cell.border = self.thin_border
                    cell.font = data_font
                    cell.alignment = data_align
                    
                    # Apply color if present
                    color_idx = col_idx + 2  # Offset by 2 (S.No. and Buyer)
                    if color_idx < len(colors) and colors[color_idx]:
                        cell.fill = PatternFill(
                            start_color=colors[color_idx],
                            end_color=colors[color_idx],
                            fill_type='solid'
                        )
            else:
                # Summary page: Buyer in Col A, Data in Cols B-J
                # Write name column (Column A)
                name = row.get('name', '').strip()
                name_cell = ws.cell(row=excel_row, column=1, value=name)
                name_cell.border = self.thin_border
                name_cell.font = cur_name_font
                name_cell.alignment = name_align
                
                # Apply color to name column if present (colors[0] is for name column)
                colors = row.get('colors', [])
                if len(colors) > 0 and colors[0]:
                    name_cell.fill = PatternFill(
                        start_color=colors[0],
                        end_color=colors[0],
                        fill_type='solid'
                    )
                
                # Write data columns (Columns B-J)
                values = row.get('values', [])
                
                for col_idx, value in enumerate(values):
                    cell = ws.cell(row=excel_row, column=col_idx + 2)
                    
                    # Set value with proper formatting
                    if value:
                        # Check if original value has % BEFORE parsing
                        original_str = str(value)
                        has_percent = '%' in original_str
                        parsed_value = self._parse_value(value, col_idx)
                        cell.value = parsed_value
                        
                        # Apply % format ONLY if original value had %
                        # Check ORIGINAL STRING for decimal places (e.g., "5.0%" vs "5%" vs "18.41%")
                        # This preserves the source PDF formatting exactly
                        if has_percent and isinstance(parsed_value, (int, float)):
                            decimal_part = original_str.replace('%', '').split('.')
                            if len(decimal_part) == 2 and decimal_part[1]:
                                num_decimals = len(decimal_part[1])
                                if num_decimals >= 2:
                                    cell.number_format = '0.00"%"'
                                else:
                                    cell.number_format = '0.0"%"'
                            else:
                                cell.number_format = '0"%"'
                    
                    # Apply formatting
                    cell.border = self.thin_border
                    cell.font = cur_data_font
                    cell.alignment = data_align
                    
                    # Apply color if present (colors[col_idx+1] because colors[0] is name column)
                    color_idx = col_idx + 1
                    if color_idx < len(colors) and colors[color_idx]:
                        cell.fill = PatternFill(
                            start_color=colors[color_idx],
                            end_color=colors[color_idx],
                            fill_type='solid'
                        )
            
            excel_row += 1
        
        return excel_row - start_row  # Return count of data rows
    
    @staticmethod
    def _parse_value(value: str, col_idx: int = None) -> Any:
        """
        Parse string value to appropriate type.
        
        Args:
            value: String value from PDF
            col_idx: Column index (for special formatting)
            
        Returns:
            Integer, float, or original string
        """
        # Remove commas and percentage for parsing
        clean = value.replace(',', '').replace('%', '').strip()
        
        try:
            if '.' in clean:
                return float(clean)
            return int(clean)
        except ValueError:
            return value
    
    def _set_column_widths(self, ws, is_detail_page: bool = False) -> None:
        """
        Set column widths to match PDF proportions.
        
        Args:
            ws: Worksheet object
            is_detail_page: True if this is a detail page (different column layout)
        """
        if is_detail_page:
            # Detail page widths: S.No., Buyer, and 8 data columns
            # Wider widths to avoid truncation and match PDF
            detail_widths = {
                0: 6,     # S.No. - narrow
                1: 30,    # Buyer - wider for full names like "West Bengal Total"
                2: 14,    # MOU FY
                3: 14,    # LastMonth Dispatch
                4: 12,    # Sales Plan
                5: 13,    # Dispatch (MT/DAY)
                6: 15,    # Dispatch % of Sales Plan
                7: 14,    # Order Booking (MT/Day)
                8: 15,    # Order Booking % of Sales Plan
                9: 13,    # Pending Order
            }
            for col_idx, width in detail_widths.items():
                col_letter = get_column_letter(col_idx + 1)
                ws.column_dimensions[col_letter].width = width
        else:
            # Summary page widths
            for col_idx, width in COLUMN_WIDTHS.items():
                col_letter = get_column_letter(col_idx + 1)
                ws.column_dimensions[col_letter].width = width
    
    def save(self, output_path: str) -> str:
        """
        Save the workbook to file.
        
        Args:
            output_path: Path for the output Excel file
            
        Returns:
            Absolute path of saved file
        """
        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.workbook.save(str(path))
        return str(path.absolute())
    
    @property
    def sheet_count(self) -> int:
        """Return the number of sheets in the workbook."""
        return len(self.workbook.sheetnames)
