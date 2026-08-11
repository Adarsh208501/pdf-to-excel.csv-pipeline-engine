# ──────────────────────────────────────────────────────────────
#  Pixcellify — Structural Validator
# ──────────────────────────────────────────────────────────────
"""
Post-OCR structural validation using the table's mathematical
constraints to detect and correct OCR errors.

DUPLICATE PAIRS (8 total):
  - EAST        : summary(row 0)  ↔ body subtotal(row ~13)
  - NORTH EAST  : summary(row 1)  ↔ body subtotal(row ~22)
  - SOUTH       : summary(row 2)  ↔ G.Total South
  - NORTH       : summary(row 3)  ↔ G.Total North
  - WEST        : summary(row 4)  ↔ G.Total West
  - DEALER      : summary(row 5)  ↔ DEALER(grand, near bottom)
  - E-SALE      : summary(row 6)  ↔ E-SALE(grand, near bottom)
  - G.Total Zone: row 7           ↔ Grand Total

ACTIVE LAYERS:

  Layer 0 — State-sum DIAGNOSTICS ONLY (corrections removed):
            5 regions × 7 integer columns.
            Logs mismatches for debugging / targeted re-OCR.

  Layer 1 — Duplicate Row Cross-Check (integer columns):
            For EAST/NE: state-sum breaks ties.
            For others: confusion-prior resolution.

  Layer 2 — G.Total Zone = sum(5 summaries):
            Cross-validates summary rows AND G.Total Zone.

  Layer 3 — Grand Total = sum(4 G.Total rows):
            Cross-validates G.Total and Grand Total.

  Layer 4 — Percentage Duplicate Check:
            All 8 duplicate pairs for % columns 7, 9.

SAFETY: Only high-confidence corrections applied.
        Column 10 (Pending Order) EXCLUDED — not additive.
        State-fix REMOVED — was 85.7% false positive rate.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from pixcellify.config import PipelineConfig, KNOWN_ZONES, get_template


# ── Table Structure ─────────────────────────────────────────

SUMMARY_ZONES = {"EAST", "NORTH EAST", "SOUTH", "NORTH", "WEST"}
SECTION_MARKERS = {
    "DEALER", "E-SALE",
    "G. Total Zone", "G. Total East", "G. Total South",
    "G. Total North", "G. Total West", "Grand Total",
}

# Integer columns that obey sum(states) == subtotal
NUMERIC_COLS = [1, 2, 3, 4, 5, 6, 8]

# Percentage columns (duplicate cross-check only)
PCT_COLS = [7, 9]


# ── Correction Patterns ─────────────────────────────────────

_DIGIT_SWAPS = [
    ("6", "5"), ("5", "6"),   # dominant confusion
    ("4", "1"), ("1", "4"),   # strong prior
    ("0", "5"), ("5", "0"),   # strong prior
    ("1", "7"), ("7", "1"),   # very common on clean images
    ("8", "5"), ("5", "8"),   # moderate prior
    ("6", "8"), ("8", "6"),   # moderate prior
    ("1", "2"),               # 1→2 (keep: needed for real fixes)
    # REMOVED: ("2","1"),("0","1"),("1","0") — weak priors, caused false fixes
]

# For PCT duplicate cross-check: when 2 readings disagree on
# a single digit, pick the most likely correct one.
_KNOWN_DIGIT_PAIRS = {
    frozenset({"6", "5"}): "5",
    frozenset({"4", "1"}): "1",
    frozenset({"0", "5"}): "5",
    frozenset({"7", "1"}): "7",
    frozenset({"8", "5"}): "5",
    frozenset({"8", "6"}): "8",
    frozenset({"0", "1"}): "0",
    frozenset({"2", "1"}): "2",
}


def _find_digit_corrections(
    value: int,
    needed_delta: int,
) -> List[int]:
    """Find all single-digit swaps on `value` that change it
    by exactly `needed_delta`. Returns list of corrected values."""
    if needed_delta == 0:
        return []

    s = str(value)
    results = []

    for pos in range(len(s)):
        for wrong, correct in _DIGIT_SWAPS:
            if s[pos] == wrong:
                corrected = s[:pos] + correct + s[pos + 1:]
                if len(corrected) > 1 and corrected[0] == "0":
                    continue
                delta = int(corrected) - value
                if delta == needed_delta:
                    results.append(int(corrected))

    return results


# ── PROD-LINEWISE Invariant Validator ───────────────────────

# Columns that obey section-sum == subtotal (0-based indices).
# Excludes col 8 (YTD Avg — rounding) and col 9 (Best Achvd — max, not sum).
_LINEWISE_SUM_COLS = (1, 2, 3, 4, 5, 6, 7)

# Col 6 (Plan Loss) tolerates ±1 rounding in the source image.
_LINEWISE_ROUNDING_COLS = frozenset({6})


def _detect_linewise_sections(
    data_rows: List[List[Any]],
    subtotal_zones: set,
) -> List[Dict]:
    """Detect section structures in a PROD-LINEWISE table.

    Walks rows top-to-bottom; when a row's zone name is in
    *subtotal_zones*, the preceding non-subtotal rows form
    that section's body.
    """
    sections: List[Dict] = []
    current_lines: List[int] = []

    for i, row in enumerate(data_rows):
        zone = str(row[0]).strip()
        if zone in subtotal_zones:
            if current_lines:
                sections.append({
                    "subtotal_idx": i,
                    "subtotal_zone": zone,
                    "line_indices": list(current_lines),
                })
            current_lines = []
        else:
            current_lines.append(i)

    return sections


def _validate_linewise(
    data_rows: List[List[Any]],
    cfg: PipelineConfig,
    verbose: bool = False,
) -> int:
    """Validate PROD-LINEWISE constraints and apply corrections.

    Invariant I1: Var = T − A  (every row, exact).
    Invariant I2: Subtotal[c] = Σ section_lines[c]  (cols 1-7).

    Only applies corrections when the fix is mathematically unique.
    Modifies *data_rows* in-place.  Returns correction count.
    """
    spec = get_template(cfg.template_id)
    subtotal_zones = set(spec.subtotal_zones)
    corrections = 0

    # ── I1: Var = T − A ─────────────────────────────────────
    for i, row in enumerate(data_rows):
        t_val = row[1]   # T
        a_val = row[2]   # A
        var_val = row[3]  # Var

        if not all(isinstance(v, (int, float))
                   for v in (t_val, a_val, var_val)):
            continue

        t = int(t_val)
        a = int(a_val)
        var = int(var_val)
        expected = t - a

        if var == expected:
            continue

        # Case 1: sign flip — magnitude correct, sign wrong
        if abs(var) == abs(expected) and var != expected:
            if verbose:
                print(f"  I1-SIGN {row[0]} Col4: {var} -> {expected}")
            row[3] = expected
            corrections += 1
            continue

        # Case 2: single-digit swap in Var
        needed = expected - var
        fixes = _find_digit_corrections(var, needed)
        if len(fixes) == 1 and fixes[0] == expected:
            if verbose:
                print(f"  I1-DSWAP {row[0]} Col4: {var} -> {expected}")
            row[3] = expected
            corrections += 1

    # ── I2: Subtotal = Σ section line items ─────────────────
    sections = _detect_linewise_sections(data_rows, subtotal_zones)

    for section in sections:
        sub_idx = section["subtotal_idx"]
        line_idxs = section["line_indices"]

        for col in _LINEWISE_SUM_COLS:
            subtotal = data_rows[sub_idx][col]
            if not isinstance(subtotal, (int, float)):
                continue
            subtotal = int(subtotal)

            line_sum = 0
            all_valid = True
            for li in line_idxs:
                v = data_rows[li][col]
                if isinstance(v, (int, float)):
                    line_sum += int(v)
                else:
                    all_valid = False
                    break

            if not all_valid or line_sum == subtotal:
                continue

            delta = line_sum - subtotal

            # Col 6 (Plan Loss): ±1 is image rounding, not OCR error
            if col in _LINEWISE_ROUNDING_COLS and abs(delta) <= 1:
                if verbose:
                    print(f"  I2-ROUND {section['subtotal_zone']} "
                          f"Col{col+1}: sub={subtotal} sum={line_sum} "
                          f"(±1 rounding, skipped)")
                continue

            # ±1 deltas in ANY column are inherently ambiguous between
            # OCR error and source-image rounding (PowerBI rounds line
            # items and subtotals independently). SALES disabled its
            # analogous Layer-0 state-fix for the same reason — see
            # the "85.7% FP rate" comment further down. Trust OCR.
            if abs(delta) <= 1:
                if verbose:
                    print(f"  I2-AMBIG {section['subtotal_zone']} "
                          f"Col{col+1}: sub={subtotal} sum={line_sum} "
                          f"(±1, OCR trusted)")
                continue

            # Strategy A: try fixing the subtotal cell
            needed = line_sum - subtotal
            fixes_sub = _find_digit_corrections(subtotal, needed)
            if len(fixes_sub) == 1 and fixes_sub[0] == line_sum:
                if verbose:
                    print(f"  I2-FIX {section['subtotal_zone']} "
                          f"Col{col+1}: {subtotal} -> {line_sum}")
                data_rows[sub_idx][col] = line_sum
                corrections += 1
                continue

            # Strategy B: try fixing exactly ONE line-item cell
            candidates: List[Tuple[int, int, int]] = []
            for li in line_idxs:
                v = data_rows[li][col]
                if not isinstance(v, (int, float)):
                    continue
                v_int = int(v)
                needed_val = subtotal - (line_sum - v_int)
                needed_delta = needed_val - v_int
                if needed_delta == 0:
                    continue
                fixes_li = _find_digit_corrections(v_int, needed_delta)
                if len(fixes_li) == 1 and fixes_li[0] == needed_val:
                    candidates.append((li, v_int, needed_val))

            if len(candidates) == 1:
                li, old, new = candidates[0]
                if verbose:
                    print(f"  I2-FIX {data_rows[li][0]} "
                          f"Col{col+1}: {old} -> {new}")
                data_rows[li][col] = new
                corrections += 1
            elif verbose and candidates:
                print(f"  I2-WARN {section['subtotal_zone']} "
                      f"Col{col+1}: {len(candidates)} ambiguous "
                      f"candidates, skipped")

    return corrections


# ── Structure Detection ─────────────────────────────────────

def _detect_regions(
    data_rows: List[List[Any]],
) -> List[Dict]:
    """Detect ALL 5 region structures."""
    zone_names = [row[0] for row in data_rows]
    regions = []

    zone_indices: Dict[str, List[int]] = {}
    for i, z in enumerate(zone_names):
        zone_indices.setdefault(z, []).append(i)

    # EAST / NORTH EAST: body subtotal = 2nd occurrence
    for zone in ["EAST", "NORTH EAST"]:
        idxs = zone_indices.get(zone, [])
        if len(idxs) >= 2:
            subtotal_idx = idxs[1]
            states = []
            for j in range(subtotal_idx - 1, -1, -1):
                zj = zone_names[j]
                if zj in SUMMARY_ZONES or zj in SECTION_MARKERS:
                    break
                states.insert(0, j)
            if states:
                regions.append({
                    "subtotal_idx": subtotal_idx,
                    "subtotal_zone": zone,
                    "state_indices": states,
                    "has_duplicate": True,
                })

    # SOUTH / NORTH / WEST: states between G.Total boundaries
    boundary_map = {
        "SOUTH": "G. Total East",
        "NORTH": "G. Total South",
        "WEST":  "G. Total North",
    }

    for zone, start_marker in boundary_map.items():
        summary_idxs = zone_indices.get(zone, [])
        marker_idxs = zone_indices.get(start_marker, [])
        if not summary_idxs or not marker_idxs:
            continue

        summary_idx = summary_idxs[0]
        marker_idx = marker_idxs[0]

        states = []
        for j in range(marker_idx + 1, len(zone_names)):
            zj = zone_names[j]
            if zj in SECTION_MARKERS or zj in SUMMARY_ZONES:
                break
            states.append(j)

        if states:
            regions.append({
                "subtotal_idx": summary_idx,
                "subtotal_zone": zone,
                "state_indices": states,
                "has_duplicate": False,
            })

    return regions


def _find_all_duplicate_pairs(
    data_rows: List[List[Any]],
) -> Dict[str, Tuple[int, int]]:
    """Find ALL duplicate row pairs (8 total).

    Returns {label: (idx_a, idx_b)} where both rows should
    have identical values in all columns.
    """
    zone_names = [row[0] for row in data_rows]
    pairs: Dict[str, Tuple[int, int]] = {}

    zone_indices: Dict[str, List[int]] = {}
    for i, z in enumerate(zone_names):
        zone_indices.setdefault(z, []).append(i)

    # 1. EAST and NORTH EAST: summary ↔ body subtotal
    for zone in ["EAST", "NORTH EAST"]:
        idxs = zone_indices.get(zone, [])
        if len(idxs) >= 2:
            pairs[zone] = (idxs[0], idxs[1])

    # 2. SOUTH ↔ G.Total South, NORTH ↔ G.Total North, WEST ↔ G.Total West
    gtotal_map = {
        "SOUTH": "G. Total South",
        "NORTH": "G. Total North",
        "WEST":  "G. Total West",
    }
    for zone, gt_name in gtotal_map.items():
        z_idxs = zone_indices.get(zone, [])
        g_idxs = zone_indices.get(gt_name, [])
        if z_idxs and g_idxs:
            pairs[f"{zone}"] = (z_idxs[0], g_idxs[0])

    # 3. DEALER: first ↔ last occurrence
    dealer_idxs = zone_indices.get("DEALER", [])
    if len(dealer_idxs) >= 2:
        pairs["DEALER"] = (dealer_idxs[0], dealer_idxs[-1])

    # 4. E-SALE: first ↔ last occurrence
    esale_idxs = zone_indices.get("E-SALE", [])
    if len(esale_idxs) >= 2:
        pairs["E-SALE"] = (esale_idxs[0], esale_idxs[-1])

    # 5. G.Total Zone ↔ Grand Total
    gtz_idxs = zone_indices.get("G. Total Zone", [])
    gt_idxs = zone_indices.get("Grand Total", [])
    if gtz_idxs and gt_idxs:
        pairs["G.Total Zone"] = (gtz_idxs[0], gt_idxs[0])

    return pairs


def _find_gtotal_rows(
    data_rows: List[List[Any]],
) -> Dict[str, int]:
    """Find G. Total and Grand Total row indices."""
    result = {}
    for i, row in enumerate(data_rows):
        zone = row[0]
        if zone in ("G. Total East", "G. Total South",
                     "G. Total North", "G. Total West",
                     "Grand Total", "G. Total Zone"):
            result[zone] = i
    return result


def _parse_pct(val) -> Optional[int]:
    """Parse '82%' -> 82."""
    if isinstance(val, str) and val.endswith("%"):
        digits = re.sub(r"[^0-9]", "", val)
        return int(digits) if digits else None
    return None


# ── Main Validator ───────────────────────────────────────────

def validate_and_correct(
    data_rows: List[List[Any]],
    cfg: PipelineConfig,
    verbose: bool = False,
) -> int:
    """Validate structural constraints and apply corrections.
    Modifies data_rows in-place. Returns correction count.

    Templates without known sum constraints (e.g. the production
    report) are skipped — the validator returns 0 immediately.
    SALES behaviour is unchanged.
    """
    # Template-aware dispatch.
    template = getattr(cfg, "template_id", "sales_report")
    if template == "production_linewise_report":
        return _validate_linewise(data_rows, cfg, verbose)
    if template != "sales_report":
        return 0

    regions = _detect_regions(data_rows)
    dup_pairs = _find_all_duplicate_pairs(data_rows)
    corrections = 0

    if verbose:
        print(f"  Validator: {len(regions)} regions, "
              f"{len(dup_pairs)} dup pairs")

    # ================================================================
    # LAYER 0: State-sum correction (BIDIRECTIONAL)
    # ================================================================
    for region in regions:
        sub_idx = region["subtotal_idx"]
        state_idxs = region["state_indices"]

        for col in NUMERIC_COLS:
            subtotal = data_rows[sub_idx][col]
            if not isinstance(subtotal, (int, float)):
                continue
            subtotal = int(subtotal)

            state_sum = 0
            for si in state_idxs:
                v = data_rows[si][col]
                if isinstance(v, (int, float)):
                    state_sum += int(v)

            if state_sum == subtotal:
                continue

            delta = subtotal - state_sum

            if verbose:
                print(f"  SUM {region['subtotal_zone']} Col{col+1}: "
                      f"ref={subtotal} sum={state_sum} d={delta}")

            # NOTE: ALL Layer-0 corrections REMOVED for clean images.
            #
            # State-fix was 12/14 wrong (85.7% false positive rate):
            #   - "Unique" swap candidate ≠ correct fix
            #   - Error may be in subtotal, not states
            #   - Small delta (±1) is inherently ambiguous
            #
            # The SUM diagnostic is still logged for debugging.
            # DUP-FIX (Layer 1) uses state_sum as tiebreaker and
            # remains 100% accurate.

    # ================================================================
    # LAYER 1: Duplicate Row Cross-Check (integer columns)
    # ================================================================
    # Build region lookup for EAST/NE (which have state-sum validation)
    region_map = {}
    for r in regions:
        region_map[r["subtotal_zone"]] = r

    for label, (idx_a, idx_b) in dup_pairs.items():
        for col in NUMERIC_COLS:
            val_a = data_rows[idx_a][col]
            val_b = data_rows[idx_b][col]

            if not isinstance(val_a, (int, float)):
                continue
            if not isinstance(val_b, (int, float)):
                continue

            val_a = int(val_a)
            val_b = int(val_b)

            if val_a == val_b:
                continue

            # For regions with state-sum: use state_sum as tiebreaker
            region = region_map.get(label)
            if region:
                state_sum = 0
                for si in region["state_indices"]:
                    v = data_rows[si][col]
                    if isinstance(v, (int, float)):
                        state_sum += int(v)

                if state_sum == val_a and state_sum != val_b:
                    data_rows[idx_b][col] = val_a
                    corrections += 1
                    if verbose:
                        print(f"  DUP-FIX {label} Col{col+1}: "
                              f"idx{idx_b} {val_b}->{val_a}")
                elif state_sum == val_b and state_sum != val_a:
                    data_rows[idx_a][col] = val_b
                    corrections += 1
                    if verbose:
                        print(f"  DUP-FIX {label} Col{col+1}: "
                              f"idx{idx_a} {val_a}->{val_b}")
                continue

            # For pairs WITHOUT state-sum: use confusion priors
            s_a = str(val_a)
            s_b = str(val_b)

            if len(s_a) == len(s_b):
                diffs = [(i, s_a[i], s_b[i])
                         for i in range(len(s_a))
                         if s_a[i] != s_b[i]]
                if len(diffs) == 1:
                    pos, d_a, d_b = diffs[0]
                    pair = frozenset({d_a, d_b})
                    if pair in _KNOWN_DIGIT_PAIRS:
                        correct_d = _KNOWN_DIGIT_PAIRS[pair]
                        correct_val = int(
                            s_a[:pos] + correct_d + s_a[pos+1:])
                        if val_a != correct_val:
                            data_rows[idx_a][col] = correct_val
                            corrections += 1
                        if val_b != correct_val:
                            data_rows[idx_b][col] = correct_val
                            corrections += 1
                        if verbose:
                            print(f"  DUP-PRIOR {label} Col{col+1}: "
                                  f"{val_a}/{val_b} -> {correct_val}")

    # ================================================================
    # LAYER 2: G.Total Zone = sum(5 summaries)
    # ================================================================
    gtotal_rows = _find_gtotal_rows(data_rows)
    gtz_idx = gtotal_rows.get("G. Total Zone")
    summary_zones_ordered = ["EAST", "NORTH EAST", "SOUTH", "NORTH", "WEST"]

    if gtz_idx is not None:
        summary_idxs = []
        for z in summary_zones_ordered:
            for i, row in enumerate(data_rows):
                if row[0] == z:
                    summary_idxs.append(i)
                    break

        if len(summary_idxs) == 5:
            for col in NUMERIC_COLS:
                gtz_val = data_rows[gtz_idx][col]
                if not isinstance(gtz_val, (int, float)):
                    continue
                gtz_val = int(gtz_val)

                summary_sum = 0
                all_valid = True
                for si in summary_idxs:
                    v = data_rows[si][col]
                    if isinstance(v, (int, float)):
                        summary_sum += int(v)
                    else:
                        all_valid = False
                        break

                if not all_valid or summary_sum == gtz_val:
                    continue

                # Try fixing G.Total Zone
                needed = summary_sum - gtz_val
                fixes = _find_digit_corrections(gtz_val, needed)
                if len(fixes) == 1 and fixes[0] == summary_sum:
                    data_rows[gtz_idx][col] = summary_sum
                    corrections += 1
                    if verbose:
                        print(f"  GTZ-FIX Col{col+1}: "
                              f"G.Total Zone {gtz_val}->{summary_sum}")

    # ================================================================
    # LAYER 3: Grand Total = sum(4 G.Total rows)
    # ================================================================
    gt_idx = gtotal_rows.get("Grand Total")
    component_keys = ["G. Total East", "G. Total South",
                      "G. Total North", "G. Total West"]
    component_idxs = [gtotal_rows.get(k) for k in component_keys]

    if gt_idx is not None and all(idx is not None for idx in component_idxs):
        for col in NUMERIC_COLS:
            gt_val = data_rows[gt_idx][col]
            if not isinstance(gt_val, (int, float)):
                continue
            gt_val = int(gt_val)

            comp_sum = 0
            all_valid = True
            for ci in component_idxs:
                v = data_rows[ci][col]
                if isinstance(v, (int, float)):
                    comp_sum += int(v)
                else:
                    all_valid = False
                    break

            if not all_valid or comp_sum == gt_val:
                continue

            needed = comp_sum - gt_val
            fixes = _find_digit_corrections(gt_val, needed)
            if len(fixes) == 1 and fixes[0] == comp_sum:
                data_rows[gt_idx][col] = comp_sum
                corrections += 1
                if verbose:
                    print(f"  GT-FIX Col{col+1}: "
                          f"Grand Total {gt_val}->{comp_sum}")

    # ================================================================
    # LAYER 4: Percentage Duplicate Check (ALL 8 pairs)
    # ================================================================
    for label, (idx_a, idx_b) in dup_pairs.items():
        for col in PCT_COLS:
            val_a = data_rows[idx_a][col]
            val_b = data_rows[idx_b][col]

            pct_a = _parse_pct(val_a)
            pct_b = _parse_pct(val_b)

            if pct_a is None or pct_b is None:
                continue
            if pct_a == pct_b:
                continue

            s_a = str(pct_a)
            s_b = str(pct_b)

            # Same length: single-digit confusion resolution
            if len(s_a) == len(s_b):
                diffs = [(i, s_a[i], s_b[i])
                         for i in range(len(s_a))
                         if s_a[i] != s_b[i]]
                if len(diffs) == 1:
                    pos, d_a, d_b = diffs[0]
                    pair = frozenset({d_a, d_b})
                    if pair in _KNOWN_DIGIT_PAIRS:
                        correct_d = _KNOWN_DIGIT_PAIRS[pair]
                        correct_val = int(
                            s_a[:pos] + correct_d + s_a[pos+1:])
                        correct_pct = f"{correct_val}%"
                        if pct_a != correct_val:
                            data_rows[idx_a][col] = correct_pct
                            corrections += 1
                            if verbose:
                                print(f"  PCT-FIX {label} "
                                      f"Col{col+1}: {val_a}"
                                      f"->{correct_pct}")
                        if pct_b != correct_val:
                            data_rows[idx_b][col] = correct_pct
                            corrections += 1
                            if verbose:
                                print(f"  PCT-FIX {label} "
                                      f"Col{col+1}: {val_b}"
                                      f"->{correct_pct}")

            # Length mismatch: artefact character inserted
            elif abs(len(s_a) - len(s_b)) == 1:
                longer_idx = idx_a if len(s_a) > len(s_b) else idx_b
                shorter_idx = idx_b if longer_idx == idx_a else idx_a
                longer_s = s_a if len(s_a) > len(s_b) else s_b
                shorter_s = s_b if longer_s == s_a else s_a

                # Try removing EACH character position from the longer
                # string.  If removing position X gives the shorter
                # string, that position was a ghost artefact.
                # Example: "116" → remove pos 0 → "16" = match!
                #
                # BUT: check confusion priors first!
                # If longer="71" and shorter="1", removing "7" at pos 0
                # gives "1" — but "7" vs "1" is a KNOWN confusion pair
                # where "7" is correct. Trust LONGER in this case!
                matched = False
                for pos in range(len(longer_s)):
                    candidate = longer_s[:pos] + longer_s[pos+1:]
                    if candidate == shorter_s:
                        removed_digit = longer_s[pos]
                        # Check: is the removed digit part of a known
                        # confusion pair? If so, the digit is REAL,
                        # not a ghost. Trust the LONGER value.
                        is_confusion = False
                        if pos < len(shorter_s):
                            adjacent_digit = shorter_s[pos]
                            pair = frozenset({removed_digit, adjacent_digit})
                            if pair in _KNOWN_DIGIT_PAIRS:
                                is_confusion = True
                        elif pos > 0 and pos - 1 < len(shorter_s):
                            adjacent_digit = shorter_s[pos - 1]
                            pair = frozenset({removed_digit, adjacent_digit})
                            if pair in _KNOWN_DIGIT_PAIRS:
                                is_confusion = True

                        if is_confusion:
                            # Trust LONGER: the "removed" digit is real
                            correct_val = int(longer_s)
                            correct_pct = f"{correct_val}%"
                            old_val = data_rows[shorter_idx][col]
                            data_rows[shorter_idx][col] = correct_pct
                            corrections += 1
                            matched = True
                            if verbose:
                                print(f"  PCT-LEN {label} Col{col+1}: "
                                      f"{old_val}->{correct_pct}")
                            break

                        # Ghost artefact: trust SHORTER
                        correct_val = int(shorter_s)
                        correct_pct = f"{correct_val}%"
                        old_val = data_rows[longer_idx][col]
                        data_rows[longer_idx][col] = correct_pct
                        corrections += 1
                        matched = True
                        if verbose:
                            print(f"  PCT-LEN {label} Col{col+1}: "
                                  f"{old_val}->{correct_pct}")
                        break

    return corrections
