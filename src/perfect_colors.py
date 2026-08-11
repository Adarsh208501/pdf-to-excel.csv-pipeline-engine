"""
PERFECT Color Extraction Algorithm (v5 - Drawing Order Aware)

Extracts cell colors by matching each text span directly to overlapping color rectangles.
Does NOT rely on column boundaries - uses actual text X,Y positions.

v5 Changes:
- Drawing order used: later-drawn rects (visually on top) win over earlier ones
- Y-tolerance symmetry: small tolerance on both top AND bottom of rect
- Dynamic array sizing: uses actual boundary keys instead of hardcoded 10
- Adaptive X tolerance: scales with column width from boundaries
- Config-driven height filtering: uses MIN/MAX_CELL_HEIGHT from config
"""

from typing import List, Dict, Any, Optional
from collections import defaultdict
from .config import (
    SKIP_COLORS,
    NEUTRAL_COLORS,
    MIN_CELL_HEIGHT,
    MAX_CELL_HEIGHT,
    HEADER_Y_THRESHOLD,
)


class PerfectColorExtractor:
    """
    Per-cell color extraction that matches colors based on actual text positions.
    
    Algorithm:
    1. Extract ALL colored rectangles from the PDF (with relaxed height filter)
    2. For each text span in a row, find the color rectangle that best contains it
    3. Use strict Y containment to prevent bleeding between rows
    4. Use drawing order to resolve ties (later drawn = visually on top = wins)
    5. Return colors indexed by column position in the row
    """
    
    @staticmethod
    def extract_all_colors(page, header_y: float = None,
                           y_end: float = None) -> List[Dict[str, Any]]:
        """
        Extract ALL colored rectangles from PDF page, with relaxed filtering.
        
        Key features:
        - Respects MIN_CELL_HEIGHT and MAX_CELL_HEIGHT from config (with headroom)
        - Only skip true backgrounds and borders
        - Dynamic header_y threshold (passed in, or use low default)
        - Optional y_end to limit extraction to a specific Y range (multi-table)
        - Tracks drawing order for correct layering
        
        Args:
            page: PyMuPDF page object
            header_y: Y coordinate where data starts (colors above this may be skipped)
                      If None, uses a low default (30px) to capture most colors
            y_end: Optional Y coordinate limit. Rects starting below this are excluded.
                   Used for multi-table pages to prevent cross-table bleeding.
        """
        paths = page.get_drawings()
        colored_rects = []
        
        # Use provided header_y or default to very low threshold
        # This ensures we capture colors for all pages regardless of header position
        effective_header_y = header_y if header_y is not None else 30
        
        # Height thresholds: use config values with generous headroom
        # Config MIN_CELL_HEIGHT/MAX_CELL_HEIGHT are for "typical" cells
        # We use wider range to capture edge cases (thin highlights, tall merged cells)
        min_h = max(MIN_CELL_HEIGHT - 4, 6)   # e.g., config=10 → min=6
        max_h = MAX_CELL_HEIGHT * 2.5          # e.g., config=32 → max=80
        
        # CRITICAL: Track drawing order - later drawn rects are ON TOP (visible)
        for draw_order, path in enumerate(paths):
            fill = path.get('fill')
            rect = path.get('rect')
            
            if not fill or not rect:
                continue
                
            # Skip rectangles clearly in title area only (very top)
            # Use dynamic threshold or very permissive default
            if rect.y0 < effective_header_y - 20 and effective_header_y > 50:
                continue
            
            # Skip rectangles below the y_end boundary (multi-table filtering)
            if y_end is not None and rect.y0 > y_end:
                continue
                
            # Width filter: must be a real cell, not a thin line
            if rect.width < 15:
                continue
                
            # Height filter: uses config-derived range
            if rect.height < min_h or rect.height > max_h:
                continue
            
            # Convert RGB to hex
            r, g, b = [int(c * 255) for c in fill[:3]]
            hex_color = f'{r:02X}{g:02X}{b:02X}'
            
            # Skip backgrounds and borders
            if hex_color in SKIP_COLORS:
                continue
                
            # Mark neutral colors but include them (for blocking)
            is_neutral = hex_color in NEUTRAL_COLORS
            
            colored_rects.append({
                'x0': rect.x0,
                'y0': rect.y0,
                'x1': rect.x1,
                'y1': rect.y1,
                'color': hex_color,
                'is_neutral': is_neutral,
                'height': rect.height,
                'width': rect.width,
                'order': draw_order,  # Drawing order - higher = drawn later = on top
            })
        
        return colored_rects
    
    @staticmethod
    def find_color_for_cell(colored_rects: List[Dict], x: float, y: float, 
                            tolerance_x: float = 10, tolerance_y: float = 3) -> Optional[str]:
        """
        Find the best matching color for a cell at position (x, y).
        
        ALGORITHM v9 — Drawing-Order-Aware Selection:
        
        PDFs have layered rectangles drawn in sequence:
        - BACKGROUNDS: drawn first (low order), large rects
        - ROW FILLS: drawn next, medium rects spanning a row
        - CELL FILLS: drawn last (high order), small rects for individual cells
        
        The LAST drawn rect at a position is what the user SEES.
        
        Selection strategy:
        1. Find all rects containing the point (x, y)
        2. Classify into "cell-sized" (height ≤ 40px) and "structure-sized" (> 40px)
        3. Among cell-sized candidates, the one with HIGHEST drawing order wins
           (it was drawn on top — it's what the user sees in the PDF)
        4. Prefer non-neutral over neutral when drawn at same order level
        5. Fall back to structure-sized rects only if no cell-sized candidates exist
        
        Args:
            colored_rects: List of colored rectangles
            x: X coordinate of the cell's text
            y: Y coordinate of the cell's text
            tolerance_x: X tolerance for matching
            tolerance_y: Y tolerance for containment (applied symmetrically)
            
        Returns:
            Hex color string, or None if no match or all neutral
        """
        candidates = []
        
        # Height threshold for strict Y matching (prevents row bleeding)
        STRICT_HEIGHT_THRESHOLD = 22  # Rects taller than this need stricter matching
        
        for rect in colored_rects:
            # Check X containment (with tolerance)
            if not (rect['x0'] - tolerance_x <= x <= rect['x1'] + tolerance_x):
                continue
            
            # Y containment - use STRICT matching for tall rects to prevent bleeding
            rect_height = rect['y1'] - rect['y0']
            
            if rect_height > STRICT_HEIGHT_THRESHOLD:
                # Large rect: require cell Y to be near rect center (within 40%)
                # This prevents tall rects from bleeding to adjacent rows
                rect_center_y = (rect['y0'] + rect['y1']) / 2
                rect_tolerance = rect_height * 0.4
                
                if not (rect_center_y - rect_tolerance <= y <= rect_center_y + rect_tolerance):
                    continue
            else:
                # Normal cell-sized rect: standard symmetric tolerance
                if not (rect['y0'] - tolerance_y <= y <= rect['y1'] + tolerance_y):
                    continue
            
            candidates.append({
                'color': rect['color'],
                'is_neutral': rect['is_neutral'],
                'height': rect['height'],
                'width': rect['width'],
                'order': rect['order'],  # Fix #2: Include drawing order
                'y0': rect['y0'],
                'y1': rect['y1'],
            })
        
        if not candidates:
            return None
        
        # Split into cell-sized and structure-sized rects
        # Cell-sized: height ≤ 40px (individual cell or row fills)  
        # Structure-sized: height > 40px (table backgrounds, grid blocks)
        CELL_HEIGHT_THRESHOLD = 40
        
        cell_candidates = [c for c in candidates if c['height'] <= CELL_HEIGHT_THRESHOLD]
        structure_candidates = [c for c in candidates if c['height'] > CELL_HEIGHT_THRESHOLD]
        
        # Use cell-sized candidates if available (they're more specific)
        working_set = cell_candidates if cell_candidates else structure_candidates
        
        if not working_set:
            return None
        
        # Sort by drawing order DESCENDING (highest order = drawn last = on top)
        working_set.sort(key=lambda c: c['order'], reverse=True)
        
        # The topmost drawn rect is the one the user sees
        top_rect = working_set[0]
        
        # If the topmost rect is non-neutral, that's our answer
        if not top_rect['is_neutral']:
            return top_rect['color']
        
        # The topmost rect is neutral — check if there's a non-neutral rect
        # drawn just below it (within the same "tier" — close in draw order)
        # This handles the case where a neutral overlay was drawn over a highlight
        # In that case, the neutral intentionally hides the highlight → return None
        
        # But also check: within similar-height rects, is there a non-neutral 
        # one with similar draw order? (Some PDFs draw row fills and cell fills
        # at adjacent positions in the drawing list)
        top_order = top_rect['order']
        ORDER_PROXIMITY = 5  # Consider rects drawn within 5 positions as "same level"
        
        nearby_non_neutral = [
            c for c in working_set 
            if not c['is_neutral'] and (top_order - c['order']) <= ORDER_PROXIMITY
        ]
        
        if nearby_non_neutral:
            # There's a non-neutral rect drawn very close to the neutral one
            # The non-neutral is likely the intended highlight
            return nearby_non_neutral[0]['color']
        
        # All top-level candidates are neutral (like gray column overlays)
        # → The cell intentionally has no highlight color
        return None
    
    @staticmethod
    def extract_row_colors(colored_rects: List[Dict], 
                          row_spans: List[Dict],
                          is_detail_page: bool,
                          boundaries: Dict = None) -> List[Optional[str]]:
        """
        Extract colors for all cells in a row using BOUNDARY-CENTER PROBING.
        
        ALGORITHM V9: Boundary-Center Probing
        
        Instead of matching text spans → columns → colors (which introduces
        alignment ambiguity), probe directly at EACH column boundary's center X
        and the row's Y position.
        
        This guarantees a 1:1 mapping between boundary columns and color positions.
        No span-matching needed. No X-tolerance ambiguity. No offset bugs.
        
        For each column boundary:
            center_x = (boundary_left + boundary_right) / 2
            color = find_color_for_cell(rects, center_x, row_y)
        
        This preserves per-cell conditional formatting (e.g., red/orange/green
        for % columns) because each probe point is independent.
        
        Args:
            colored_rects: List of colored rectangles
            row_spans: List of text spans in this row
            is_detail_page: Whether this is a detail page
            boundaries: Column boundary dictionary {col_idx: (left, right)}
            
        Returns:
            List of colors indexed by column. Size matches max boundary index + 1.
        """
        # Determine array size from actual boundaries
        if boundaries:
            max_col_idx = max(boundaries.keys())
            num_cols = max_col_idx + 1
        else:
            num_cols = 10
        
        colors = [None] * num_cols
        
        if not row_spans:
            return colors
        
        # Get the row's Y position (average of all spans)
        y_positions = [s['y'] for s in row_spans if s.get('y')]
        if not y_positions:
            return colors
        row_y = sum(y_positions) / len(y_positions)
        
        if boundaries:
            # BOUNDARY-CENTER PROBING: Direct 1:1 mapping
            for col_idx in sorted(boundaries.keys()):
                if col_idx >= num_cols:
                    break
                
                x_min, x_max = boundaries[col_idx]
                center_x = (x_min + x_max) / 2
                col_width = x_max - x_min
                
                # Adaptive X tolerance based on column width
                # Narrower columns need tighter tolerance to prevent cross-bleeding
                adaptive_x_tol = min(10, max(5, col_width * 0.15))
                
                color = PerfectColorExtractor.find_color_for_cell(
                    colored_rects, center_x, row_y,
                    tolerance_x=adaptive_x_tol
                )
                colors[col_idx] = color
        else:
            # Fallback: use span positions directly
            sorted_spans = sorted(
                [s for s in row_spans if s.get('text', '').strip()],
                key=lambda s: s['x']
            )
            for idx, span in enumerate(sorted_spans):
                if idx >= num_cols:
                    break
                color = PerfectColorExtractor.find_color_for_cell(
                    colored_rects, span['x'], span['y']
                )
                colors[idx] = color
        
        return colors


def extract_perfect_colors(page, row_y_positions: Dict[int, List[Dict]], 
                          is_detail_page: bool) -> Dict[int, List[Optional[str]]]:
    """
    Extract colors for all rows on a page.
    
    Args:
        page: PyMuPDF page object
        row_y_positions: Dict mapping row index to list of span positions
        is_detail_page: Whether this is a detail page
        
    Returns:
        Dict mapping row index to list of column colors
    """
    # Extract all colored rectangles
    colored_rects = PerfectColorExtractor.extract_all_colors(page)
    
    # Extract colors for each row
    result = {}
    for row_idx, spans in row_y_positions.items():
        colors = PerfectColorExtractor.extract_row_colors(
            colored_rects, spans, is_detail_page
        )
        result[row_idx] = colors
    
    return result
