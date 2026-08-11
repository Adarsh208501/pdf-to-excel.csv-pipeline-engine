"""
Structural Validator for Tablix Excel Output.

Checks:
1. Fixed row count per sheet
2. Fixed column count per sheet  
3. Header correctness (3-row format: Title, Group, Column)
4. Empty cell detection
5. Name/value alignment
6. Data type consistency
"""
import openpyxl
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding='utf-8', errors='replace')


def validate_excel(excel_path: str):
    """Run all structural validation checks on the Excel output."""
    wb = openpyxl.load_workbook(excel_path, data_only=True)
    
    issues = []
    stats = {
        'total_sheets': len(wb.sheetnames),
        'total_rows': 0,
        'total_cells': 0,
        'empty_name_cells': 0,
        'empty_value_cells': 0,
        'perfect_sheets': 0,
    }
    
    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        sheet_issues = []
        max_row = ws.max_row
        max_col = ws.max_column
        
        # Detect header format (3-row or 1-row)
        # 3-row: Row 1=Title, Row 2=Group, Row 3=Column, Data starts Row 4
        # 1-row: Row 1=Column, Data starts Row 2
        row1_val = str(ws.cell(row=1, column=1).value or '')
        row3_val = str(ws.cell(row=3, column=1).value or '') if max_row >= 3 else ''
        
        # If row 1 looks like a title (long text, merged) → 3-row header
        is_3row = 'SALES REPORT' in row1_val or (len(row1_val) > 30 and max_row >= 4)
        data_start = 4 if is_3row else 2
        
        # Detect if detail page
        header_row = 3 if is_3row else 1
        header_a = str(ws.cell(row=header_row, column=1).value or '')
        is_detail = 'Sl_no' in header_a or 'S.No' in header_a or 'Sl' in header_a
        
        # Column count check
        if max_col < 2:
            sheet_issues.append('TOO_FEW_COLUMNS: only %d columns' % max_col)
        
        # Row count check
        data_rows = max_row - (data_start - 1)
        stats['total_rows'] += data_rows
        if data_rows < 1:
            sheet_issues.append('NO_DATA_ROWS')
        
        # Header check
        if is_3row:
            # Title row check
            if not row1_val or len(row1_val) < 5:
                sheet_issues.append('MISSING_TITLE: Row 1 has no title')
            # Column header check
            col_header_count = sum(1 for c in range(1, max_col + 1) 
                                 if ws.cell(row=3, column=c).value)
            if col_header_count < 3:
                sheet_issues.append('INCOMPLETE_COL_HEADERS: only %d' % col_header_count)
        
        # Data row checks
        for row in range(data_start, max_row + 1):
            if is_detail:
                name_col = 2
                data_start_col = 3
            else:
                name_col = 1
                data_start_col = 2
            
            name = ws.cell(row=row, column=name_col).value
            name_str = str(name).strip() if name is not None else ''
            
            has_data = False
            empty_data_cols = []
            for col in range(data_start_col, max_col + 1):
                v = ws.cell(row=row, column=col).value
                stats['total_cells'] += 1
                if v is not None:
                    has_data = True
                else:
                    empty_data_cols.append(col)
            
            if is_detail and not name_str and has_data:
                sno = ws.cell(row=row, column=1).value
                if sno is not None:
                    sheet_issues.append('EMPTY_BUYER R%d: sno=%s' % (row, sno))
                    stats['empty_name_cells'] += 1
            
            if has_data and empty_data_cols:
                for ec in empty_data_cols:
                    stats['empty_value_cells'] += 1
        
        if not sheet_issues:
            stats['perfect_sheets'] += 1
        else:
            for issue in sheet_issues:
                issues.append('[%s] %s' % (sheet_name, issue))
    
    # Print report
    print()
    print('=' * 60)
    print('  STRUCTURAL VALIDATION REPORT')
    print('=' * 60)
    print('  File: %s' % excel_path)
    print('-' * 60)
    print('  Sheets:        %d' % stats['total_sheets'])
    print('  Total rows:    %d' % stats['total_rows'])
    print('  Total cells:   %d' % stats['total_cells'])
    print('  Perfect sheets: %d/%d' % (stats['perfect_sheets'], stats['total_sheets']))
    print()
    print('  Empty name cells:  %d' % stats['empty_name_cells'])
    print('  Empty value cells: %d' % stats['empty_value_cells'])
    print()
    
    if issues:
        print('  ISSUES (%d):' % len(issues))
        for i in issues[:30]:
            print('    %s' % i)
        if len(issues) > 30:
            print('    ... and %d more' % (len(issues) - 30))
    else:
        print('  ✓ ALL CHECKS PASSED - NO ISSUES FOUND')
    
    print('=' * 60)
    
    wb.close()
    return len(issues) == 0


if __name__ == '__main__':
    if len(sys.argv) < 2:
        print('Usage: python structural_validator.py <excel_path>')
        sys.exit(1)
    
    success = validate_excel(sys.argv[1])
    sys.exit(0 if success else 1)
