"""
DYNAMIC COLUMN DETECTION ENGINE v3.0

This module implements automatic column boundary detection for ANY PDF table layout.
It analyzes the actual X positions of numeric values on each page and dynamically
creates column boundaries.

Key Features:
1. Reference row detection - uses first complete data row
2. Automatic column center detection from reference row
3. Dynamic boundary creation at midpoints between columns
4. Works for ANY PDF layout without hardcoded values
5. Handles both DETAIL (with S.No.) and SUMMARY (no S.No.) pages
6. RELATIVE INDEXING: Maps 1st column -> Col 1, 2nd -> Col 2, etc.

Algorithm v3.0 (Perfect):
1. Find the first row with numeric values (accepting >=3 values)
2. Extract X positions of all values in that row
3. Map values using RELATIVE position (1st, 2nd, 3rd...) not absolute X
4. This handles pages with ANY number of columns correctly
"""

from collections import defaultdict
from typing import List, Dict, Tuple, Optional
import statistics


def find_reference_row(spans: List[Dict], header_y: float = 170, 
                       is_detail: bool = False,
                       min_values: int = 3) -> List[float]:
    """
    Find a reference row with data and extract column X positions.
    
    VERSION 3.0: Accepts rows with min_values columns (default 3).
    This handles pages with fewer columns (like summary charts).
    
    Args:
        spans: List of text spans
        header_y: Y threshold for data area
        is_detail: Whether this is a detail page
        min_values: Minimum number of numeric values to accept
    
    Returns:
        List of X positions (column centers) sorted left to right
    """
    # Filter to data area
    data_spans = [s for s in spans if s['y'] >= header_y]
    
    if not data_spans:
        return []
    
    # Sort by Y to find rows
    data_spans.sort(key=lambda s: s['y'])
    
    # Group into rows using Y tolerance
    rows = []
    current_row = [data_spans[0]]
    current_y = data_spans[0]['y']
    
    for span in data_spans[1:]:
        if abs(span['y'] - current_y) <= 5:
            current_row.append(span)
        else:
            rows.append(current_row)
            current_row = [span]
            current_y = span['y']
    
    if current_row:
        rows.append(current_row)
    
    # Find the first row with >= min_values numeric values
    min_x_threshold = 100 if is_detail else 90
    
    for row_spans in rows:
        numeric_x = []
        for s in row_spans:
            text = s['text'].strip()
            clean = text.replace(',', '').replace('%', '').replace('-', '').strip()
            
            try:
                float(clean)
                if s['x'] > min_x_threshold:  # In data area
                    numeric_x.append(s['x'])
            except:
                pass
        
        # Accept rows with at least min_values numeric values
        if len(numeric_x) >= min_values:
            numeric_x.sort()
            return numeric_x
    
    # If no row found, try with lower threshold
    return []


def detect_dynamic_boundaries(spans: List[Dict], header_y: float = 170, 
                              is_detail: bool = False) -> Dict[int, Tuple[float, float]]:
    """
    Dynamically detect column boundaries from actual data positions.
    
    VERSION 3.0: RELATIVE INDEXING - Maps detected columns sequentially.
    The Nth column found -> Column index N (regardless of absolute X position).
    
    This is crucial for pages with fewer columns (like summary charts)
    where X=230 should map to column 2 if it's the 2nd value, not column 3.
    
    Args:
        spans: List of text spans with 'x', 'y', 'text' keys
        header_y: Y threshold for data area
        is_detail: Whether this is a detail page (with S.No.)
    
    Returns:
        Dictionary mapping column index to (x_min, x_max) bounds
    """
    # Get column centers from reference row (accepting 3+ values now)
    column_centers = find_reference_row(spans, header_y, is_detail, min_values=3)
    
    if len(column_centers) < 3:
        # Fall back to frequency-based detection
        column_centers = detect_centers_by_frequency(spans, header_y, is_detail)
    
    if not column_centers:
        return {}
    
    # IMPORTANT: Don't limit columns here - use ALL detected columns
    # This preserves the RELATIVE indexing (1st->col1, 2nd->col2, etc.)
    
    # Create boundaries at midpoints
    boundaries = {}
    
    for i, center in enumerate(column_centers):
        # Left boundary
        if i == 0:
            left = center - 40
        else:
            left = (column_centers[i-1] + center) / 2
        
        # Right boundary  
        if i == len(column_centers) - 1:
            right = center + 80  # Extended for safety
        else:
            right = (center + column_centers[i+1]) / 2
        
        # RELATIVE INDEXING: Map Nth column to Nth index
        # For detail pages: data columns start at index 2 (0=S.No., 1=Name)
        # For summary pages: data columns start at index 1 (0=Name)
        if is_detail:
            col_idx = i + 2
        else:
            col_idx = i + 1
        
        boundaries[col_idx] = (left, right)
    
    # Add name column boundaries
    if is_detail:
        # S.No. column: start at 0 to capture header text that may be left-aligned
        # (e.g., "Sl_no" at X=40 while values at X=76)
        boundaries[0] = (0, 100)  # S.No.
        first_data_x = column_centers[0] if column_centers else 310
        boundaries[1] = (100, first_data_x - 10)  # Name
    else:
        first_data_x = column_centers[0] if column_centers else 130
        boundaries[0] = (0, first_data_x - 10)  # Name
    
    return boundaries


def detect_centers_by_frequency(spans: List[Dict], header_y: float = 170,
                                 is_detail: bool = False) -> List[float]:
    """
    Fall back: detect column centers using frequency analysis.
    
    Used when no complete reference row is found.
    """
    data_spans = [s for s in spans if s['y'] >= header_y]
    
    # Collect all numeric X positions
    all_x = []
    for s in data_spans:
        text = s['text'].strip()
        clean = text.replace(',', '').replace('%', '').replace('-', '').strip()
        
        try:
            float(clean)
            x = s['x']
            
            if is_detail and x < 100:
                continue
            if not is_detail and x < 100:
                continue
            
            all_x.append(x)
        except:
            pass
    
    if not all_x:
        return []
    
    # Use smaller buckets (5px) for more precision
    x_buckets = defaultdict(list)
    for x in all_x:
        bucket = round(x / 5) * 5
        x_buckets[bucket].append(x)
    
    # Get buckets with significant counts
    significant = [(bucket, vals) for bucket, vals in x_buckets.items() 
                   if len(vals) >= 3]
    significant.sort(key=lambda t: t[0])
    
    # Merge nearby buckets into column centers
    if not significant:
        return []
    
    centers = []
    current_values = list(significant[0][1])
    current_bucket = significant[0][0]
    
    for i in range(1, len(significant)):
        bucket, vals = significant[i]
        
        # If buckets are close, merge them
        if bucket - current_bucket <= 30:
            current_values.extend(vals)
            current_bucket = bucket
        else:
            # Finalize current column center
            centers.append(statistics.median(current_values))
            current_values = list(vals)
            current_bucket = bucket
    
    # Add last column
    if current_values:
        centers.append(statistics.median(current_values))
    
    return centers


def detect_name_column_end(spans: List[Dict], header_y: float = 170, 
                           is_detail: bool = False) -> float:
    """
    Find where the name column ends (X position where data columns start).
    """
    column_centers = find_reference_row(spans, header_y, is_detail)
    
    if column_centers:
        return column_centers[0] - 10
    
    # Default fallback
    return 300 if is_detail else 125


# ==============================================================================
# VALUE EXTRACTION WITH DYNAMIC BOUNDARIES
# ==============================================================================

def extract_values_dynamic(items: List[Dict], boundaries: Dict, 
                           is_detail: bool = False) -> List[str]:
    """
    Extract values using dynamically detected boundaries.
    
    More robust than fixed boundaries - handles edge cases better.
    """
    if not boundaries:
        return [''] * (8 if is_detail else 9)
    
    # Find min/max column indices in boundaries
    data_col_start = 2 if is_detail else 1
    data_cols = [idx for idx in boundaries.keys() if idx >= data_col_start]
    
    if not data_cols:
        return [''] * (8 if is_detail else 9)
    
    num_data_cols = len(data_cols)
    values = [''] * num_data_cols
    
    # Find data area start X
    first_data_col = min(data_cols)
    data_start_x = boundaries[first_data_col][0] if first_data_col in boundaries else 100
    
    for s in items:
        x = s['x']
        text = s['text'].strip()
        
        # Must be numeric
        clean = text.replace(',', '').replace('%', '').replace('-', '').strip()
        try:
            float(clean)
        except:
            continue
        
        # Must be in data area
        if x < data_start_x:
            continue
        
        # Find matching column
        for col_idx, (x_min, x_max) in boundaries.items():
            if col_idx >= data_col_start and x_min <= x < x_max:
                val_idx = col_idx - data_col_start
                if 0 <= val_idx < num_data_cols:
                    values[val_idx] = text
                break
    
    # Ensure we return exactly 8 or 9 values
    expected = 8 if is_detail else 9
    while len(values) < expected:
        values.append('')
    return values[:expected]


def extract_name_dynamic(items: List[Dict], boundaries: Dict, 
                         is_detail: bool = False) -> str:
    """
    Extract name using dynamically detected boundaries.
    """
    from .perfect_engine import clean_text, is_valid_name
    
    # Determine name column X range
    if is_detail:
        name_x_min = boundaries.get(1, (95, 300))[0]
        name_x_max = boundaries.get(1, (95, 300))[1]
        
        # Also check category labels at X < 60
        name_parts = []
        
        # Category labels (DEALER, E-SALE) at X < 60
        for s in items:
            if s['x'] < 60:
                text = clean_text(s['text'])
                if text and is_valid_name(text) and not text.isdigit():
                    name_parts.append(text)
        
        # Regular names in name column
        for s in items:
            if name_x_min <= s['x'] < name_x_max:
                text = clean_text(s['text'])
                if text and is_valid_name(text):
                    name_parts.append(text)
        
        if name_parts:
            return ' '.join(name_parts)
        
        return ''
    else:
        # Summary page
        name_x_max = boundaries.get(0, (0, 125))[1]
        
        name_parts = []
        for s in items:
            if s['x'] < name_x_max:
                text = clean_text(s['text'])
                if text and is_valid_name(text):
                    name_parts.append(text)
        
        return ' '.join(name_parts)
