"""
Color Handler Module

Extracts cell background colors from PDF shape drawings.
Filters out border colors and non-cell backgrounds.
"""

from typing import List, Dict, Optional, Any

from .config import (
    SKIP_COLORS,
    NEUTRAL_COLORS,
    MIN_CELL_HEIGHT,
    MAX_CELL_HEIGHT,
    HEADER_Y_THRESHOLD,
    POSITION_TOLERANCE,
    COLUMN_BOUNDARIES,
    SUMMARY_COLUMN_BOUNDARIES,
    DETAIL_COLUMN_BOUNDARIES,
)


class ColorHandler:
    """
    Handles extraction and mapping of cell colors from PDF drawings.
    
    PDF shapes (rectangles) are analyzed to extract cell fill colors,
    filtering out borders and background elements.
    """
    
    @staticmethod
    def extract_cell_colors(page) -> List[Dict[str, Any]]:
        """
        Extract colored cell backgrounds from PDF page shapes.
        
        Args:
            page: PyMuPDF page object
            
        Returns:
            List of dictionaries with 'rect' and 'color' keys
        """
        paths = page.get_drawings()
        colored_rects = []
        
        for path in paths:
            fill = path.get('fill')
            rect = path.get('rect')
            
            # Filter criteria:
            # - Must have fill color
            # - Must be below header area
            # - Width > 20 (not thin lines)
            # - Height in cell range (not borders)
            if (fill and rect and 
                rect.y0 > HEADER_Y_THRESHOLD and 
                rect.width > 20 and 
                MIN_CELL_HEIGHT <= rect.height <= MAX_CELL_HEIGHT):
                
                # Convert RGB to hex
                r, g, b = [int(c * 255) for c in fill[:3]]
                hex_color = f'{r:02X}{g:02X}{b:02X}'
                
                # Skip only true backgrounds and borders
                # Keep neutral colors (they block bleeding but render as white)
                if hex_color not in SKIP_COLORS:
                    colored_rects.append({
                        'rect': rect,
                        'color': hex_color,
                        'is_neutral': hex_color in NEUTRAL_COLORS,
                        # Flattened coordinates for perfect_colors compatibility
                        'x0': rect.x0,
                        'x1': rect.x1,
                        'y0': rect.y0,
                        'y1': rect.y1,
                        'height': rect.height,
                        'width': rect.width,
                        'order': 0,  # Legacy API has no draw order tracking
                    })
        
        return colored_rects
    
    @staticmethod
    def find_cell_color(colored_rects: List[Dict], y: float, x: float) -> Optional[str]:
        """
        Find the color for a cell at the given position.
        
        Args:
            colored_rects: List of colored rectangles from extract_cell_colors
            y: Y coordinate of the cell
            x: X coordinate of the cell
            
        Returns:
            Hex color string or None if no color found
        """
        for cr in colored_rects:
            rect = cr['rect']
            # Check if point is inside rectangle with tolerance
            if (rect.y0 - POSITION_TOLERANCE <= y <= rect.y1 + POSITION_TOLERANCE and
                rect.x0 - POSITION_TOLERANCE <= x <= rect.x1 + POSITION_TOLERANCE):
                return cr['color']
        return None
    
    @staticmethod
    def find_row_colors(colored_rects: List[Dict], y_positions: List[float], 
                        boundaries: dict = None) -> List[Optional[str]]:
        """
        Find colors for all columns (including name column) based on row Y positions.
        
        IMPROVED ALGORITHM (v3):
        - For each column, finds ALL candidate rects
        - Picks the rect that BEST CONTAINS the text Y (not just overlaps)
        - Uses containment score and Y-center distance as tiebreakers
        - Prevents color bleeding from adjacent rows
        - Neutral colors (light grays) block bleeding but render as white
        
        Args:
            colored_rects: List of colored rectangles from extract_cell_colors
            y_positions: List of Y coordinates of text items in this row
            boundaries: Column boundaries to use (default: COLUMN_BOUNDARIES)
            
        Returns:
            List of colors (one per column, including name), None for no color
        """
        if boundaries is None:
            boundaries = COLUMN_BOUNDARIES
        
        num_columns = len(boundaries)
        
        if not y_positions:
            return [None] * num_columns
        
        # Calculate the representative Y for this row (median is more robust than min/max)
        y_sorted = sorted(y_positions)
        text_y = y_sorted[len(y_sorted) // 2]  # Median Y
        
        # Group colored rects by column
        column_candidates = {i: [] for i in range(num_columns)}
        
        for cr in colored_rects:
            rect = cr['rect']
            center_x = (rect.x0 + rect.x1) / 2
            
            # Find which column this rect belongs to
            for col_idx, (x_min, x_max) in boundaries.items():
                if x_min <= center_x < x_max:
                    # Calculate how well this rect "contains" the text Y
                    # A rect contains text_y if: rect.y0 <= text_y <= rect.y1
                    y_center = (rect.y0 + rect.y1) / 2
                    y_distance = abs(y_center - text_y)
                    
                    # Check containment: text_y should be INSIDE rect's Y range
                    # Allow tolerance on top (y0) but NOT on bottom (y1) to prevent
                    # color bleeding from adjacent rows above
                    is_contained = rect.y0 - 3 <= text_y <= rect.y1
                    
                    column_candidates[col_idx].append({
                        'color': cr['color'],
                        'rect': rect,
                        'y_distance': y_distance,
                        'is_contained': is_contained,
                        'is_neutral': cr.get('is_neutral', False),
                    })
                    break
        
        # For each column, pick the best matching rect
        colors = [None] * num_columns
        for col_idx in range(num_columns):
            candidates = column_candidates[col_idx]
            if not candidates:
                continue
            
            # Priority: contained rects first, then by Y-center distance
            # Filter to only contained rects if any exist
            contained = [c for c in candidates if c['is_contained']]
            if contained:
                # Pick the one with smallest Y distance (closest center)
                best = min(contained, key=lambda c: c['y_distance'])
                
                # If the best match is a neutral color, render as white (no color)
                # This prevents bleeding from adjacent rows
                if best['is_neutral']:
                    colors[col_idx] = None  # Neutral = white/no fill
                else:
                    colors[col_idx] = best['color']
            # Else: no contained rect = no color (strict, prevents bleeding)
        
        return colors
    
    @staticmethod
    def get_color_summary(colored_rects: List[Dict]) -> Dict[str, int]:
        """
        Get a summary of colors and their counts.
        
        Args:
            colored_rects: List of colored rectangles
            
        Returns:
            Dictionary mapping color hex codes to counts
        """
        color_counts = {}
        for cr in colored_rects:
            color = cr['color']
            color_counts[color] = color_counts.get(color, 0) + 1
        return color_counts
    
    @staticmethod
    def hex_to_rgb(hex_color: str) -> tuple:
        """
        Convert hex color to RGB tuple.
        
        Args:
            hex_color: Hex color string (e.g., 'FF2400')
            
        Returns:
            Tuple of (R, G, B) values 0-255
        """
        hex_color = hex_color.lstrip('#')
        return tuple(int(hex_color[i:i+2], 16) for i in (0, 2, 4))
    
    @staticmethod
    def rgb_to_hex(r: int, g: int, b: int) -> str:
        """
        Convert RGB values to hex color string.
        
        Args:
            r: Red value 0-255
            g: Green value 0-255
            b: Blue value 0-255
            
        Returns:
            Hex color string (e.g., 'FF2400')
        """
        return f'{r:02X}{g:02X}{b:02X}'
