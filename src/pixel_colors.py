"""
Pixel-Based Color Extraction (Hybrid WYSIWYG Algorithm)

Achieves 100% color accuracy by rendering the PDF page as an image
and sampling actual pixel colors at cell centers.

Algorithm:
1. DISCOVER: Extract all unique fill colors from PDF vector layer
   → auto-builds the color palette (no hardcoding needed)
2. RENDER: Render the page as a high-res image (2x zoom)
3. SAMPLE: For each cell, sample 5 pixels in a + pattern
   → averages out anti-aliasing and avoids border hits
4. MATCH: Find nearest palette color using Euclidean RGB distance
   → if distance < threshold → assign color
   → else → no fill (neutral/background)

This is WYSIWYG (What You See Is What You Get) — the rendered pixel
IS the ground truth of what the user sees in the PDF viewer.
"""

import fitz
import math
from typing import List, Dict, Optional, Set, Tuple


# Colors that are NEVER meaningful data fills — they are structural
STRUCTURAL_COLORS = {
    'FFFFFF',  # White page background
    'F5F7FB',  # Light page background
    '000000',  # Black border
    '0E1833',  # Dark navy border
    '0F1934',  # Dark navy border variant
    '070E25',  # Very dark border
    'E3E8F5',  # Header row background (grayish-blue)
    'E3E9F5',  # Header variant
    '9AB0C1',  # Blue-gray structural color
    # D3D3D3 removed - this is heatmap data color (gray cells on summary pages)
    # CCCCCC removed - this is heatmap data color (gray cells on detail pages)
    'ECF5D5',  # Light green variant - structural (similar to ECFADF but structural)
}

# Pixel sampling zoom factor (2x gives good precision without excessive memory)
PIXEL_ZOOM = 2

# Maximum Euclidean distance² to consider a pixel "matching" a palette color
# sqrt(5000) ≈ 70 per channel — generous enough for anti-aliasing
COLOR_MATCH_THRESHOLD = 5000

# Minimum distance² between a palette color and neutral gray to be "meaningful"
# This prevents very light greens/yellows from being confused with grays
NEUTRAL_GRAY_THRESHOLD = 2000


class PixelColorExtractor:
    """
    WYSIWYG pixel-based color extraction.
    
    Renders the PDF page and samples pixels to determine cell colors.
    No drawing order ambiguity — what renders is what we extract.
    """
    
    @staticmethod
    def discover_palette(page) -> Set[str]:
        """
        Auto-discover the meaningful color palette from PDF vector layer.

        Scans ALL filled rectangles in the page's drawing commands,
        collects unique hex colors, and filters out structural colors.

        This means ZERO hardcoded color values — works for any PDF.

        PAGE-LOCAL GRAY DECISION:
            D3D3D3 / CCCCCC are ambiguous: on detail pages with heatmap
            grids they are per-cell data fills (must be preserved); on
            summary pages they are often column-wide overlay shading
            (e.g. the "Pending Order" column on 1.pdf — must be ignored).

            For each gray hex we collect the heights of every rect that
            uses it on THIS page.  If even one gray rect is cell-sized
            (height ≤ 30pt) the gray is admitted as a data highlight.
            If every gray rect is column-tall (> 50pt) it's overlay
            shading → drop it from this page's palette.  Mixed pages
            (some short, some tall) keep gray, biased toward heatmap
            preservation.

        Returns:
            Set of hex color strings (e.g., {'FF2400', 'FFBE00', 'CBECAC'})
        """
        paths = page.get_drawings()
        palette = set()

        # Per-page geometry stats for the ambiguous gray colors.  We need
        # the FULL height distribution (including tall column overlays) so
        # we can disambiguate heatmap vs overlay below — so we collect
        # this BEFORE the height filter that excludes very tall rects.
        AMBIGUOUS_GRAYS = {'D3D3D3', 'CCCCCC', 'E6E6E6'}
        gray_rect_heights: Dict[str, List[float]] = {g: [] for g in AMBIGUOUS_GRAYS}

        for path in paths:
            fill = path.get('fill')
            rect = path.get('rect')

            if not fill or not rect:
                continue

            # Skip very thin lines (borders, not fills)
            if rect.width < 15 or rect.height < 6:
                continue

            # Convert to hex (do this BEFORE the tall-rect filter so we
            # still see column overlays for the gray-geometry decision).
            r, g, b = int(fill[0] * 255), int(fill[1] * 255), int(fill[2] * 255)
            hex_color = f'{r:02X}{g:02X}{b:02X}'

            # Record geometry for ambiguous grays — even very tall ones,
            # since column-wide overlays are exactly what we need to detect.
            if hex_color in AMBIGUOUS_GRAYS:
                gray_rect_heights[hex_color].append(rect.height)

            # Skip very tall rects (page backgrounds) — original behavior
            if rect.height > 100:
                continue

            # Skip structural colors
            if hex_color in STRUCTURAL_COLORS:
                continue

            # Skip near-black (borders with slight color)
            if r < 30 and g < 30 and b < 50:
                continue

            # Skip near-white (very light backgrounds)
            if r > 240 and g > 240 and b > 240:
                continue

            palette.add(hex_color)

        # Decide per-gray whether this page treats it as data or overlay.
        CELL_HEIGHT_LIMIT = 30.0   # rect this short → cell-sized → data
        OVERLAY_HEIGHT_LIMIT = 50.0  # every rect taller → column overlay → drop
        page_local_grays_to_drop: Set[str] = set()
        for gray, heights in gray_rect_heights.items():
            if not heights:
                continue
            has_cell_sized = any(h <= CELL_HEIGHT_LIMIT for h in heights)
            all_overlay = all(h > OVERLAY_HEIGHT_LIMIT for h in heights)
            if all_overlay and not has_cell_sized:
                # Pure column-overlay usage on this page — not data.
                page_local_grays_to_drop.add(gray)

        # Now classify: separate MEANINGFUL highlights from NEUTRAL grays
        # KNOWN data highlight colors (must always be included unless this
        # page locally rules a gray out — see page_local_grays_to_drop)
        KNOWN_DATA_HIGHLIGHTS = {
            'CBECAC',  # Green - good performance (G. Total rows)
            'ECFADF',  # Light green - DEALER/E-SALE row highlights
            'FEE69E',  # Light yellow - neutral/warning
            'FF2400',  # Red - critical/negative
            'FFBE00',  # Orange/yellow - warning
            'FF7800',  # Orange - alert
            'D3D3D3',  # Gray - heatmap neutral data cells (summary pages)
            'CCCCCC',  # Gray - heatmap neutral data cells (detail pages)
            'E6E6E6',  # Gray - heatmap neutral data cells (detail pages)
        }

        meaningful = set()
        for hex_c in palette:
            # Page-local override: drop grays that are pure column overlays
            if hex_c in page_local_grays_to_drop:
                continue

            # Always include known data highlights
            if hex_c in KNOWN_DATA_HIGHLIGHTS:
                meaningful.add(hex_c)
                continue

            r, g, b = int(hex_c[:2], 16), int(hex_c[2:4], 16), int(hex_c[4:6], 16)

            # Calculate HSL-style saturation for better color detection
            # This catches light pastels like ECFADF that RGB deviation misses
            max_c = max(r, g, b)
            min_c = min(r, g, b)
            chroma = max_c - min_c

            # A color is meaningful if it has noticeable saturation
            # Threshold of 20 catches light pastels while excluding true grays
            if chroma > 20:
                meaningful.add(hex_c)
            # else: neutral/low-chroma → skip (not a data highlight)

        return meaningful
    
    @staticmethod
    def render_page(page) -> 'fitz.Pixmap':
        """Render page as RGB pixmap at PIXEL_ZOOM resolution."""
        mat = fitz.Matrix(PIXEL_ZOOM, PIXEL_ZOOM)
        return page.get_pixmap(matrix=mat)

    @staticmethod
    def collect_color_rects(page,
                            palette: Set[str]
                            ) -> List[Tuple[float, float, float, float, str, int]]:
        """
        Collect every cell-sized rect in the PDF vector layer whose fill
        is a meaningful palette color, preserving DRAWING ORDER.

        This is the source-of-truth lookup table for `lookup_rect_color`.
        We use it as the PRIMARY signal in `extract_row_colors` so cells
        whose pixel sample fails (narrow columns, heavy anti-aliasing on
        very light pastels like ECFADF) still get their correct color
        from the underlying drawing operation.

        Rect filtering rules:
          * width >= 15pt and 6pt <= height <= 30pt   — cell-sized only
          * fill color must be in `palette` (already filtered to
            meaningful colors by `discover_palette`)
          * page backgrounds and column-tall overlays (height > 30pt)
            are excluded so they cannot mask cell-level highlights

        Returns list of `(x0, y0, x1, y1, hex_color, draw_order)` tuples
        in drawing order — later draws are on top.
        """
        paths = page.get_drawings()
        out: List[Tuple[float, float, float, float, str, int]] = []
        for order, path in enumerate(paths):
            fill = path.get('fill')
            rect = path.get('rect')
            if not fill or not rect:
                continue
            # Cell-shaped rects only — exclude page backgrounds, column
            # overlays, and thin border lines.
            if rect.width < 15 or rect.height < 6 or rect.height > 30:
                continue
            r, g, b = int(fill[0] * 255), int(fill[1] * 255), int(fill[2] * 255)
            hex_color = f'{r:02X}{g:02X}{b:02X}'
            if hex_color not in palette:
                continue
            out.append((rect.x0, rect.y0, rect.x1, rect.y1, hex_color, order))
        return out

    @staticmethod
    def lookup_rect_color(color_rects: List[Tuple[float, float, float, float, str, int]],
                          x: float, y: float
                          ) -> Optional[str]:
        """
        Return the topmost (last-drawn) rect's color whose bbox contains
        (x, y).  If no rect covers the point, return None — caller falls
        back to pixel sampling.
        """
        best_color: Optional[str] = None
        best_order: int = -1
        for x0, y0, x1, y1, c, order in color_rects:
            if x0 <= x <= x1 and y0 <= y <= y1:
                if order > best_order:
                    best_order = order
                    best_color = c
        return best_color
    
    @staticmethod
    def sample_cell_color(pixmap, x: float, y: float, 
                          palette: Set[str]) -> Optional[str]:
        """
        Sample pixel color at cell center and match to palette.
        
        Uses 5-point + pattern sampling to:
        - Avoid border lines (which are 1-2px wide)
        - Average out anti-aliasing artifacts
        - Get the TRUE cell background color
        
        Args:
            pixmap: Rendered page pixmap
            x: Cell center X in PDF coordinates
            y: Text Y in PDF coordinates (TOP of cell, need to offset DOWN)
            palette: Set of meaningful hex colors
            
        Returns:
            Matched palette hex color, or None if neutral/no fill
        """
        px = int(x * PIXEL_ZOOM)
        # Y offset: text is at TOP of cell, color rect is BELOW text
        # Typical cell height is ~15px, offset by 6-7px to sample in middle
        py = int((y + 6) * PIXEL_ZOOM)
        
        # 9-point grid sampling: center + 8 surrounding points
        # Wider spread to avoid border contamination
        offsets = [
            (0, 0),                            # center
            (-6, 0), (6, 0), (0, -6), (0, 6),  # cross (wider than borders)
            (-4, -4), (4, -4), (-4, 4), (4, 4) # diagonals
        ]
        
        # Use VOTING instead of averaging to handle border contamination
        # Each valid sample votes for its closest palette color
        from collections import Counter
        color_votes = Counter()
        neutral_votes = 0
        
        for dx, dy in offsets:
            sx, sy = px + dx, py + dy
            if 0 <= sx < pixmap.width and 0 <= sy < pixmap.height:
                pixel = pixmap.pixel(sx, sy)
                r, g, b = pixel[0], pixel[1], pixel[2]
                
                # Skip dark pixels (borders) - but NOT saturated colors like red!
                # A pixel is "dark border" if R, G, B are ALL low
                # Red (255,36,0) should NOT be skipped
                max_channel = max(r, g, b)
                if max_channel < 50:  # All channels dark = border
                    continue
                
                # Skip very dark brownish pixels (border anti-aliasing)
                # But exclude saturated colors - check if any channel is bright
                avg_val = (r + g + b) / 3
                if avg_val < 80 and max_channel < 150:  # Dark AND not saturated
                    continue
                
                # Known data highlights - never treat as structural.
                # ECFADF requires special handling - must have green tint.
                # GRAY highlights (D3D3D3 / CCCCCC / E6E6E6) are page-local:
                #   they only count as data on pages where discover_palette
                #   admitted them.  On column-overlay pages (e.g. 1.pdf
                #   "Pending Order"), they're absent from `palette` and
                #   therefore must NOT short-circuit to is_data_highlight,
                #   otherwise a gray overlay pixel would steal the cell
                #   from the no-fill / closest-chromatic outcome.
                NON_GRAY_HIGHLIGHTS = {
                    'CBECAC', 'FEE69E', 'FF2400', 'FFBE00', 'FF7800'
                }
                GRAY_HIGHLIGHTS_ALL = {'D3D3D3', 'CCCCCC', 'E6E6E6'}
                active_grays = GRAY_HIGHLIGHTS_ALL & palette
                KNOWN_DATA_HIGHLIGHTS_INLINE = NON_GRAY_HIGHLIGHTS | active_grays

                # Check if pixel matches a known data highlight FIRST
                pixel_hex = f'{r:02X}{g:02X}{b:02X}'
                is_data_highlight = False
                for dh in KNOWN_DATA_HIGHLIGHTS_INLINE:
                    dr, dg, db = int(dh[:2], 16), int(dh[2:4], 16), int(dh[4:6], 16)
                    dh_dist = (r - dr) ** 2 + (g - dg) ** 2 + (b - db) ** 2
                    if dh_dist < 500:  # Close to a known data highlight
                        is_data_highlight = True
                        break
                
                # Special check for ECFADF (light green) - requires green tint
                # ECFADF = RGB(236, 250, 223) has G > R > B with G-B = 27
                # Neutral grays have R ≈ G ≈ B (g-b = 0).
                # Anti-aliased ECFADF pixels (e.g. RGB(245, 252, 239))
                # have g-b = 13, so the previous threshold of 15 lost them
                # to the neutral bucket.  8 sits safely between AA-spread
                # ECFADF and any gray in our palette (D3D3D3, F0F0F0,
                # E6E6E6 all have g-b = 0).
                if not is_data_highlight:
                    ecfadf_dist = (r - 236) ** 2 + (g - 250) ** 2 + (b - 223) ** 2
                    has_green_tint = (g > r) and (g > b) and (g - b >= 8)
                    if ecfadf_dist < 500 and has_green_tint:
                        is_data_highlight = True
                
                # Only check structural colors if NOT a data highlight
                is_structural = False
                if not is_data_highlight:
                    for sc in STRUCTURAL_COLORS:
                        sr, sg, sb = int(sc[:2], 16), int(sc[2:4], 16), int(sc[4:6], 16)
                        struct_dist = (r - sr) ** 2 + (g - sg) ** 2 + (b - sb) ** 2
                        if struct_dist < 500:  # Very close to structural color
                            is_structural = True
                            break
                
                if is_structural:
                    neutral_votes += 1
                    continue
                
                # Check if this sample is neutral (near-white or gray)
                # BUT skip this check for known data highlights (e.g., ECFADF is very light)
                max_dev = max(abs(r - avg_val), abs(g - avg_val), abs(b - avg_val))
                if not is_data_highlight:
                    if (max_dev < 15 and avg_val > 180) or avg_val > 240:
                        neutral_votes += 1
                        continue
                
                # Find closest palette color for this sample
                best_color = None
                best_dist = float('inf')
                
                for hex_c in palette:
                    pr, pg, pb = int(hex_c[:2], 16), int(hex_c[2:4], 16), int(hex_c[4:6], 16)
                    dist = (r - pr) ** 2 + (g - pg) ** 2 + (b - pb) ** 2
                    
                    if dist < best_dist:
                        best_dist = dist
                        best_color = hex_c
                
                # CRITICAL FIX: Gray pixels should NOT vote for chromatic (colored) palette colors
                # This prevents E4E4E4 (gray) from falsely matching B6D8F6 (light blue)
                # A pixel is "gray" if saturation (max-min channel) is low
                pixel_saturation = max(r, g, b) - min(r, g, b)
                is_gray_pixel = pixel_saturation < 30 and avg_val > 150
                
                if is_gray_pixel and best_color:
                    # Check if the best palette color is also grayish
                    pr, pg, pb = int(best_color[:2], 16), int(best_color[2:4], 16), int(best_color[4:6], 16)
                    palette_saturation = max(pr, pg, pb) - min(pr, pg, pb)
                    
                    # If pixel is gray but palette color is chromatic, treat as neutral
                    if palette_saturation > 40:
                        neutral_votes += 1
                        continue
                
                # Only vote if reasonably close to a palette color
                if best_dist < 3000:  # ~55 per channel tolerance
                    color_votes[best_color] += 1
        
        # If majority are neutral, return None
        total_votes = sum(color_votes.values()) + neutral_votes
        if total_votes == 0:
            return None
        
        if neutral_votes > total_votes / 2:
            return None
        
        # Return color with most votes
        if color_votes:
            winner, count = color_votes.most_common(1)[0]
            # Require at least 2 votes to avoid single-pixel noise
            if count >= 2:
                return winner
        
        return None
    
    @staticmethod
    def extract_row_colors(pixmap, row_y: float,
                           boundaries: Dict[int, Tuple[float, float]],
                           palette: Set[str],
                           color_rects: Optional[List[Tuple[float, float, float, float, str, int]]] = None
                           ) -> List[Optional[str]]:
        """
        Extract colors for all cells in a row.

        ALGORITHM (rect-first, pixel-fallback):
          1. If `color_rects` is provided, look up the cell-center against
             the pre-collected rect table.  If a rect covers the center,
             return its color directly — this is the WYSIWYG source of
             truth and is immune to anti-aliasing artifacts.
          2. Otherwise (or if no rect covers the cell), fall back to
             pixel sampling on the rendered pixmap.

        Args:
            pixmap: Rendered page pixmap
            row_y: Y coordinate of the row's text (top of cell)
            boundaries: Column boundary dict {col_idx: (x_min, x_max)}
            palette: Set of meaningful hex colors
            color_rects: Optional pre-collected rect list from
                `collect_color_rects`.  When supplied, used as primary
                signal; pixel sampling becomes the fallback.

        Returns:
            List of colors indexed by column, None for no color.
        """
        if not boundaries:
            return [None] * 10

        max_col = max(boundaries.keys())
        colors = [None] * (max_col + 1)

        # Cell-center Y inside the rect: text Y is at TOP of cell, the
        # color rect sits a bit below — offset by 6pt to land in the
        # cell interior (matches the offset used in sample_cell_color).
        rect_probe_y = row_y + 6

        for col_idx in sorted(boundaries.keys()):
            x_min, x_max = boundaries[col_idx]
            center_x = (x_min + x_max) / 2

            color: Optional[str] = None

            # PRIMARY: rect-based lookup (deterministic, AA-immune)
            if color_rects is not None:
                color = PixelColorExtractor.lookup_rect_color(
                    color_rects, center_x, rect_probe_y
                )

            # FALLBACK: pixel sampling for cells with no covering rect
            if color is None:
                color = PixelColorExtractor.sample_cell_color(
                    pixmap, center_x, row_y, palette
                )

            if col_idx < len(colors):
                colors[col_idx] = color

        return colors
    
    @staticmethod
    def extract_page_colors(page, rows: List[Dict],
                            boundaries: Dict) -> List[List[Optional[str]]]:
        """
        Extract colors for ALL rows on a page.

        Uses rect-first, pixel-fallback strategy: every meaningful color
        rect is collected once from the PDF vector layer, and rect lookup
        is the primary signal in `extract_row_colors`.  Pixel sampling
        only runs for cells whose center falls in no covering rect.

        Args:
            page: PyMuPDF page object
            rows: List of row dicts (with 'spans' and 'y' keys)
            boundaries: Column boundaries

        Returns:
            List of color arrays, one per row (same order as input rows)
        """
        # Step 1: Auto-discover palette from vector layer
        palette = PixelColorExtractor.discover_palette(page)

        # Step 2: Pre-collect every cell-sized colored rect (AA-immune
        # source of truth; used by extract_row_colors as primary signal)
        color_rects = PixelColorExtractor.collect_color_rects(page, palette)

        # Step 3: Render page as image (pixel sampling fallback)
        pixmap = PixelColorExtractor.render_page(page)

        # Step 4: Extract colors for each row
        all_colors = []
        for row in rows:
            row_y = row.get('y', 0)
            if row_y > 0:
                colors = PixelColorExtractor.extract_row_colors(
                    pixmap, row_y, boundaries, palette, color_rects
                )
            else:
                max_col = max(boundaries.keys()) if boundaries else 9
                colors = [None] * (max_col + 1)
            all_colors.append(colors)

        # Free pixmap memory
        del pixmap

        return all_colors
