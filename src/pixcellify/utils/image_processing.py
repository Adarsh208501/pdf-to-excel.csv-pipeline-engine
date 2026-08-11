# ──────────────────────────────────────────────────────────────
#  Pixcellify — Image Processing Utilities
# ──────────────────────────────────────────────────────────────
"""
Low-level helper functions used across the pipeline:
position clustering, Levenshtein distance, cell preprocessing.
"""

from __future__ import annotations

import numpy as np


def cluster_positions(positions: np.ndarray, min_gap: int = 8) -> np.ndarray:
    """Cluster nearby pixel coordinates into representative centroids.

    Groups sequential positions that are within *min_gap* of each other
    and returns the mean of each cluster.
    """
    if len(positions) == 0:
        return np.array([], dtype=int)
    positions = np.sort(np.asarray(positions))
    clusters: list[int] = []
    current: list[int] = [int(positions[0])]

    for pos in positions[1:]:
        if pos - current[-1] <= min_gap:
            current.append(int(pos))
        else:
            clusters.append(int(np.mean(current)))
            current = [int(pos)]
    clusters.append(int(np.mean(current)))
    return np.array(clusters, dtype=int)


def levenshtein_distance(s1: str, s2: str) -> int:
    """Compute the Levenshtein edit-distance between two strings."""
    if len(s1) < len(s2):
        return levenshtein_distance(s2, s1)
    if len(s2) == 0:
        return len(s1)
    previous = list(range(len(s2) + 1))
    for i, c1 in enumerate(s1):
        current = [i + 1]
        for j, c2 in enumerate(s2):
            current.append(min(
                previous[j + 1] + 1,
                current[j] + 1,
                previous[j] + (c1 != c2),
            ))
        previous = current
    return previous[-1]
