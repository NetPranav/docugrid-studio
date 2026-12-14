from __future__ import annotations

import math
import re
from collections import defaultdict
from dataclasses import dataclass
from typing import Callable, Optional

import cv2
import numpy as np

from .models import BBox, ExtractedPage, OCRLine, TableCell, TableData, normalize_grid


@dataclass
class HSegment:
    col: int
    y_mid: float
    y_left: float
    y_right: float
    x_min: int
    x_max: int
    coverage: float


def _make_rotated_line_kernel(length: int, angle_deg: float, thickness: int = 1) -> np.ndarray:
    """Create a small binary morphology kernel with a rotated line segment."""
    size = length if length % 2 == 1 else length + 1
    kernel = np.zeros((size, size), dtype=np.uint8)
    cx = cy = size // 2
    rad = math.radians(angle_deg)
    half = (size - 1) / 2.0
    dx = math.cos(rad) * half
    dy = math.sin(rad) * half
    p1 = (int(round(cx - dx)), int(round(cy - dy)))
    p2 = (int(round(cx + dx)), int(round(cy + dy)))
    cv2.line(kernel, p1, p2, 1, thickness=thickness)
    return kernel


def _detect_line_masks(bw: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Extract multi-angle horizontal and vertical line masks from adaptive binary mask."""
    h, w = bw.shape
    len_h = max(28, w // 28)
    len_v = max(28, h // 35)

    h_mask = np.zeros_like(bw)
    for angle in (-5.0, -2.5, 0.0, 2.5, 5.0):
        k = _make_rotated_line_kernel(len_h, angle)
        opened = cv2.morphologyEx(bw, cv2.MORPH_OPEN, k)
        h_mask = np.maximum(h_mask, opened)
    h_mask = cv2.morphologyEx(h_mask, cv2.MORPH_CLOSE, np.ones((2, 5), np.uint8))

    v_mask = np.zeros_like(bw)
    for angle in (-7.0, -3.5, 0.0, 3.5, 7.0):
        k = _make_rotated_line_kernel(len_v, 90.0 + angle)
        opened = cv2.morphologyEx(bw, cv2.MORPH_OPEN, k)
        v_mask = np.maximum(v_mask, opened)
    v_mask = cv2.morphologyEx(v_mask, cv2.MORPH_CLOSE, np.ones((5, 2), np.uint8))

    return h_mask, v_mask


def _find_table_components(
    h_mask: np.ndarray, v_mask: np.ndarray
) -> list[tuple[int, int, int, int, np.ndarray]]:
    """Find connected table grid bounding boxes and masks sorted top-to-bottom."""
    img_h, img_w = h_mask.shape
    grid_raw = cv2.bitwise_or(h_mask, v_mask)
    grid_dil = cv2.dilate(grid_raw, np.ones((3, 3), np.uint8), iterations=1)
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(grid_dil, connectivity=8)

    intersections = cv2.bitwise_and(
        cv2.dilate(h_mask, np.ones((3, 3), np.uint8)),
        cv2.dilate(v_mask, np.ones((3, 3), np.uint8)),
    )

    candidates: list[tuple[int, int, int, int, np.ndarray]] = []
    min_area = 0.03 * img_w * img_h
    min_w = 0.25 * img_w
    min_h = 0.10 * img_h

    for lbl in range(1, num_labels):
        x, y, w, h, area = stats[lbl]
        if area < min_area or w < min_w or h < min_h:
            continue
        comp_mask = (labels == lbl).astype(np.uint8)
        inter_in_comp = cv2.bitwise_and(intersections, intersections, mask=comp_mask)
        n_inter, _, _, _ = cv2.connectedComponentsWithStats(inter_in_comp, connectivity=8)
        if (n_inter - 1) >= 12:
            candidates.append((int(x), int(y), int(w), int(h), comp_mask))

    candidates.sort(key=lambda t: (t[1], t[0]))
    return candidates


def _trace_vertical_curves(
    v_mask: np.ndarray, comp_mask: np.ndarray, table_bbox: tuple[int, int, int, int]
) -> tuple[list[Callable[[float], float]], int, int]:
    """Trace vertical column boundary curves V_c(y) across the table height."""
    tx, ty, tw, th = table_bbox
    img_h, img_w = v_mask.shape
    v_comp = cv2.bitwise_and(v_mask, v_mask, mask=comp_mask)

    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(v_comp, connectivity=8)
    min_seg_h = max(20, int(0.08 * th))

    pieces: list[dict] = []
    for lbl in range(1, num_labels):
        x, y, w, h, _ = stats[lbl]
        if h < min_seg_h or w > max(40, int(0.08 * tw)):
            continue
        ys, xs = np.where(labels[y : y + h, x : x + w] > 0)
        if len(ys) < 10:
            continue
        ys_abs = ys + y
        xs_abs = xs + x

        # Sample median x in y-bins
        bin_h = max(6, h // 24)
        sample_y: list[float] = []
        sample_x: list[float] = []
        for y0 in range(y, y + h, bin_h):
            m = (ys_abs >= y0) & (ys_abs < y0 + bin_h)
            if np.any(m):
                sample_y.append(float(np.mean(ys_abs[m])))
                sample_x.append(float(np.median(xs_abs[m])))
        if len(sample_y) < 2:
            continue

        sy_arr = np.array(sample_y, dtype=np.float64)
        sx_arr = np.array(sample_x, dtype=np.float64)
        # Linear fit x = slope * y + intercept for extrapolation
        if np.ptp(sy_arr) > 4:
            slope, intercept = np.polyfit(sy_arr, sx_arr, 1)
        else:
            slope, intercept = 0.0, float(np.mean(sx_arr))

        pieces.append(
            {
                "y_min": int(y),
                "y_max": int(y + h),
                "sy": sy_arr,
                "sx": sx_arr,
                "slope": float(slope),
                "intercept": float(intercept),
                "x_mid": float(slope * (ty + th / 2.0) + intercept),
            }
        )

    if not pieces:
        return [], ty, ty + th

    # Group aligned vertical pieces into full column curves
    pieces.sort(key=lambda p: p["x_mid"])
    x_tol = max(12.0, 0.015 * img_w)
    groups: list[list[dict]] = []

    for p in pieces:
        placed = False
        for grp in groups:
            # Extrapolate group's average x at p's mid y
            p_mid_y = 0.5 * (p["y_min"] + p["y_max"])
            grp_xs = [g["slope"] * p_mid_y + g["intercept"] for g in grp]
            p_x = p["slope"] * p_mid_y + p["intercept"]
            if abs(float(np.mean(grp_xs)) - p_x) <= x_tol:
                grp.append(p)
                placed = True
                break
        if not placed:
            groups.append([p])

    y_top = ty
    y_bot = ty + th
    curves: list[tuple[float, Callable[[float], float]]] = []

    for grp in groups:
        # Compute vertical span coverage (union of intervals)
        intervals = sorted((g["y_min"], g["y_max"]) for g in grp)
        merged_len = 0
        cur_s, cur_e = intervals[0]
        for s, e in intervals[1:]:
            if s <= cur_e + 4:
                cur_e = max(cur_e, e)
            else:
                merged_len += cur_e - cur_s
                cur_s, cur_e = s, e
        merged_len += cur_e - cur_s
        if merged_len < 0.35 * th:
            continue

        all_y = np.concatenate([g["sy"] for g in grp])
        all_x = np.concatenate([g["sx"] for g in grp])
        order = np.argsort(all_y)
        all_y = all_y[order]
        all_x = all_x[order]

        # Deduplicate y samples for smooth interpolation
        uniq_y: list[float] = []
        uniq_x: list[float] = []
        i = 0
        while i < len(all_y):
            j = i + 1
            while j < len(all_y) and all_y[j] - all_y[i] < 4.0:
                j += 1
            uniq_y.append(float(np.mean(all_y[i:j])))
            uniq_x.append(float(np.median(all_x[i:j])))
            i = j

        uy = np.array(uniq_y, dtype=np.float64)
        ux = np.array(uniq_x, dtype=np.float64)

        # End slopes for linear extrapolation outside observed y-range
        n_end = min(6, len(uy))
        if n_end >= 2 and np.ptp(uy[:n_end]) > 2:
            top_slope, top_int = np.polyfit(uy[:n_end], ux[:n_end], 1)
        else:
            top_slope, top_int = 0.0, float(ux[0])
        if n_end >= 2 and np.ptp(uy[-n_end:]) > 2:
            bot_slope, bot_int = np.polyfit(uy[-n_end:], ux[-n_end:], 1)
        else:
            bot_slope, bot_int = 0.0, float(ux[-1])

        def make_fn(
            _uy: np.ndarray = uy,
            _ux: np.ndarray = ux,
            _ts: float = float(top_slope),
            _ti: float = float(top_int),
            _bs: float = float(bot_slope),
            _bi: float = float(bot_int),
        ) -> Callable[[float], float]:
            def fn(y_val: float) -> float:
                if y_val < _uy[0]:
                    return _ts * y_val + _ti
                if y_val > _uy[-1]:
                    return _bs * y_val + _bi
                return float(np.interp(y_val, _uy, _ux))

            return fn

        fn = make_fn()
        curves.append((fn(ty + th / 2.0), fn))

    curves.sort(key=lambda item: item[0])
    # Deduplicate any vertical curves closer than 12px
    dedup: list[Callable[[float], float]] = []
    prev_x = -9999.0
    for x_mid, fn in curves:
        if x_mid - prev_x >= 12.0:
            dedup.append(fn)
            prev_x = x_mid

    return dedup, y_top, y_bot


def _extract_column_h_segments(
    h_mask: np.ndarray,
    comp_mask: np.ndarray,
    col_curves: list[Callable[[float], float]],
    y_top: int,
    y_bot: int,
) -> list[list[HSegment]]:
    """Detect horizontal wall segments inside each column c in 0..C-1."""
    img_h, img_w = h_mask.shape
    num_cols = len(col_curves) - 1
    h_comp = cv2.bitwise_and(h_mask, h_mask, mask=comp_mask)

    ys_grid = np.arange(img_h, dtype=np.float64)[:, None]
    segments_by_col: list[list[HSegment]] = []

    y_lo = max(0, y_top - 6)
    y_hi = min(img_h, y_bot + 6)

    for c in range(num_cols):
        v_left_arr = np.array([col_curves[c](float(y)) for y in range(img_h)], dtype=np.float64)
        v_right_arr = np.array([col_curves[c + 1](float(y)) for y in range(img_h)], dtype=np.float64)
        col_w_med = float(np.median(v_right_arr[y_lo:y_hi] - v_left_arr[y_lo:y_hi]))
        margin = max(3.0, 0.10 * col_w_med)

        # Build mask of pixels strictly inside column c
        x_coords = np.arange(img_w, dtype=np.float64)[None, :]
        inside = (x_coords >= (v_left_arr[:, None] + margin)) & (x_coords <= (v_right_arr[:, None] - margin))
        inside[:y_lo, :] = False
        inside[y_hi:, :] = False

        col_h = np.where(inside, h_comp, 0).astype(np.uint8)
        num_lbl, _, stats, _ = cv2.connectedComponentsWithStats(col_h, connectivity=8)

        col_segs: list[HSegment] = []
        inner_w_ref = max(8.0, col_w_med - 2.0 * margin)

        for lbl in range(1, num_lbl):
            x, y, w, h, _ = stats[lbl]
            if w < 0.42 * inner_w_ref or h > max(26, int(0.03 * img_h)):
                continue
            patch = col_h[y : y + h, x : x + w]
            pys, pxs = np.where(patch > 0)
            if len(pxs) < 6:
                continue
            pxs_abs = (pxs + x).astype(np.float64)
            pys_abs = (pys + y).astype(np.float64)

            if np.ptp(pxs_abs) > 6.0:
                slope, intercept = np.polyfit(pxs_abs, pys_abs, 1)
                # Guard against bogus steep slopes
                if abs(slope) > 0.25:
                    slope = 0.0
                    intercept = float(np.median(pys_abs))
            else:
                slope = 0.0
                intercept = float(np.median(pys_abs))

            y_est_mid = float(np.median(pys_abs))
            xl = col_curves[c](y_est_mid)
            xr = col_curves[c + 1](y_est_mid)
            xm = 0.5 * (xl + xr)

            y_mid = float(slope * xm + intercept)
            y_left = float(slope * xl + intercept)
            y_right = float(slope * xr + intercept)
            cov = float(w) / inner_w_ref

            col_segs.append(
                HSegment(
                    col=c,
                    y_mid=y_mid,
                    y_left=y_left,
                    y_right=y_right,
                    x_min=int(x),
                    x_max=int(x + w),
                    coverage=min(1.0, cov),
                )
            )

        col_segs.sort(key=lambda s: s.y_mid)
        # Merge duplicate double-lines within 6px vertically inside the same column
        merged_col: list[HSegment] = []
        for seg in col_segs:
            if merged_col and abs(seg.y_mid - merged_col[-1].y_mid) < 6.0:
                prev = merged_col[-1]
                if seg.coverage > prev.coverage:
                    merged_col[-1] = seg
            else:
                merged_col.append(seg)

        segments_by_col.append(merged_col)

    return segments_by_col


def _build_2d_row_mesh(
    segments_by_col: list[list[HSegment]],
    col_curves: list[Callable[[float], float]],
    img_h: int,
    y_top: int,
    y_bot: int,
) -> tuple[np.ndarray, list[list[Optional[HSegment]]]]:
    """Link horizontal segments across columns to build a tilt/curl-aware 2D Y_border[r, c] mesh."""
    num_cols = len(segments_by_col)
    link_tol = max(8.0, 0.008 * img_h)

    # Adjacent mutual nearest matches (c, i) <-> (c+1, j)
    matched_edges: list[tuple[tuple[int, int], tuple[int, int]]] = []
    delta_models: list[tuple[float, float]] = []  # (slope, intercept) for dy(y_c) = y_{c+1} - y_c

    for c in range(num_cols - 1):
        segs_a = segments_by_col[c]
        segs_b = segments_by_col[c + 1]
        best_b_for_a: dict[int, tuple[int, float]] = {}
        best_a_for_b: dict[int, tuple[int, float]] = {}

        for i, sa in enumerate(segs_a):
            for j, sb in enumerate(segs_b):
                diff = abs(sa.y_right - sb.y_left)
                if diff <= link_tol:
                    if i not in best_b_for_a or diff < best_b_for_a[i][1]:
                        best_b_for_a[i] = (j, diff)
                    if j not in best_a_for_b or diff < best_a_for_b[j][1]:
                        best_a_for_b[j] = (i, diff)

        ys_a: list[float] = []
        dys: list[float] = []
        for i, (j, _) in best_b_for_a.items():
            if best_a_for_b.get(j, (-1, 0.0))[0] == i:
                matched_edges.append(((c, i), (c + 1, j)))
                ys_a.append(segs_a[i].y_mid)
                dys.append(segs_b[j].y_mid - segs_a[i].y_mid)

        if len(ys_a) >= 3 and np.ptp(ys_a) > 20.0:
            s, b = np.polyfit(np.array(ys_a), np.array(dys), 1)
            delta_models.append((float(s), float(b)))
        elif ys_a:
            delta_models.append((0.0, float(np.median(dys))))
        else:
            delta_models.append((0.0, 0.0))

    def step_y(y_val: float, from_col: int, to_col: int) -> float:
        cur_y = y_val
        if to_col > from_col:
            for cc in range(from_col, to_col):
                s, b = delta_models[cc]
                cur_y = cur_y + (s * cur_y + b)
        elif to_col < from_col:
            for cc in range(from_col - 1, to_col - 1, -1):
                s, b = delta_models[cc]
                # Invert cur_y = prev_y * (1 + s) + b
                denom = 1.0 + s if abs(1.0 + s) > 0.2 else 1.0
                cur_y = (cur_y - b) / denom
        return cur_y

    # Choose reference column with the richest horizontal lines (typically Subject/Pd)
    c_ref = int(np.argmax([len(segs) for segs in segments_by_col]))

    # Build connected components of linked segments
    adj: dict[tuple[int, int], list[tuple[int, int]]] = defaultdict(list)
    for u, v in matched_edges:
        adj[u].append(v)
        adj[v].append(u)

    visited: set[tuple[int, int]] = set()
    tracks: list[dict] = []

    for c in range(num_cols):
        for i, seg in enumerate(segments_by_col[c]):
            node = (c, i)
            if node in visited:
                continue
            stack = [node]
            visited.add(node)
            comp_nodes: list[tuple[int, int]] = []
            while stack:
                cur = stack.pop()
                comp_nodes.append(cur)
                for nxt in adj[cur]:
                    if nxt not in visited:
                        visited.add(nxt)
                        stack.append(nxt)

            # Project each node in component to c_ref
            proj_ys = [step_y(segments_by_col[nc][ni].y_mid, nc, c_ref) for nc, ni in comp_nodes]
            y_ref = float(np.median(proj_ys))
            tracks.append({"y_ref": y_ref, "nodes": comp_nodes})

    if not tracks:
        # Degenerate fallback
        return np.array([[float(y_top)] * num_cols, [float(y_bot)] * num_cols]), [[None] * num_cols, [None] * num_cols]

    tracks.sort(key=lambda t: t["y_ref"])

    # Cluster tracks whose projected y_ref are closer than min_row_h
    min_row_h = max(13.0, 0.011 * img_h)
    clustered: list[list[dict]] = []
    for tr in tracks:
        if clustered and abs(tr["y_ref"] - float(np.mean([x["y_ref"] for x in clustered[-1]]))) < min_row_h:
            clustered[-1].append(tr)
        else:
            clustered.append([tr])

    num_borders = len(clustered)
    y_border = np.zeros((num_borders, num_cols), dtype=np.float64)
    seg_grid: list[list[Optional[HSegment]]] = [[None] * num_cols for _ in range(num_borders)]

    for r, grp in enumerate(clustered):
        present_cols: dict[int, HSegment] = {}
        for tr in grp:
            for nc, ni in tr["nodes"]:
                seg = segments_by_col[nc][ni]
                if nc not in present_cols or seg.coverage > present_cols[nc].coverage:
                    present_cols[nc] = seg

        for c in range(num_cols):
            if c in present_cols:
                seg_grid[r][c] = present_cols[c]
                y_border[r, c] = present_cols[c].y_mid
            else:
                # Propagate from nearest column that has a segment in this border
                nearest_c = min(present_cols.keys(), key=lambda pc: abs(pc - c))
                y_border[r, c] = step_y(present_cols[nearest_c].y_mid, nearest_c, c)

    # Enforce strict monotonic ordering per column
    for c in range(num_cols):
        for r in range(1, y_border.shape[0]):
            if y_border[r, c] <= y_border[r - 1, c] + 4.0:
                y_border[r, c] = y_border[r - 1, c] + 4.0

    return y_border, seg_grid


def _line_coverage_h(
    h_mask: np.ndarray, x0: float, x1: float, y0: float, y1: float, band: int = 3
) -> float:
    """Measure fraction of x-columns along line (x0,y0)->(x1,y1) containing h_mask pixels within +-band."""
    img_h, img_w = h_mask.shape
    ix0 = max(0, int(round(x0)))
    ix1 = min(img_w - 1, int(round(x1)))
    if ix1 <= ix0 + 2:
        return 0.0
    xs = np.arange(ix0, ix1 + 1, dtype=np.float64)
    t = (xs - x0) / max(1.0, x1 - x0)
    ys = y0 + t * (y1 - y0)

    hits = 0
    for xi, yi in zip(xs.astype(int), np.round(ys).astype(int)):
        ya = max(0, yi - band)
        yb = min(img_h, yi + band + 1)
        if np.any(h_mask[ya:yb, xi] > 0):
            hits += 1
    return hits / float(len(xs))


def _line_coverage_v(
    v_mask: np.ndarray, v_curve: Callable[[float], float], y0: float, y1: float, band: int = 3
) -> float:
    """Measure fraction of y-rows along vertical curve v_curve(y) containing v_mask pixels within +-band."""
    img_h, img_w = v_mask.shape
    iy0 = max(0, int(round(y0)))
    iy1 = min(img_h - 1, int(round(y1)))
    if iy1 <= iy0 + 2:
        return 0.0
    hits = 0
    total = iy1 - iy0 + 1
    for yi in range(iy0, iy1 + 1):
        xi = int(round(v_curve(float(yi))))
        xa = max(0, xi - band)
        xb = min(img_w, xi + band + 1)
        if np.any(v_mask[yi, xa:xb] > 0):
            hits += 1
    return hits / float(total)


def _detect_centered_dash(
    bw: np.ndarray, x0: int, y0: int, x1: int, y1: int
) -> bool:
    """Check if an OCR-empty cell contains a single centered '-' hyphen stroke."""
    w = x1 - x0
    h = y1 - y0
    if w < 12 or h < 10:
        return False

    px0 = max(0, x0 + int(0.22 * w))
    px1 = min(bw.shape[1], x1 - int(0.22 * w))
    py0 = max(0, y0 + int(0.22 * h))
    py1 = min(bw.shape[0], y1 - int(0.22 * h))
    if px1 <= px0 + 4 or py1 <= py0 + 4:
        return False

    patch = bw[py0:py1, px0:px1]
    ph, pw = patch.shape
    ink_ratio = float(np.count_nonzero(patch)) / float(ph * pw)
    if not (0.0 < ink_ratio < 0.12):
        return False

    num_lbl, _, stats, centroids = cv2.connectedComponentsWithStats(patch, connectivity=8)
    dash_cands = []
    other_large = 0
    for lbl in range(1, num_lbl):
        cw = int(stats[lbl, cv2.CC_STAT_WIDTH])
        ch = int(stats[lbl, cv2.CC_STAT_HEIGHT])
        area = int(stats[lbl, cv2.CC_STAT_AREA])
        cx, cy = float(centroids[lbl][0]), float(centroids[lbl][1])
        is_centered = (0.30 * pw <= cx <= 0.70 * pw) and (0.25 * ph <= cy <= 0.75 * ph)
        is_dash_shape = (
            cw >= 5
            and area >= 10
            and ch <= max(8, int(0.35 * h))
            and (cw / float(max(1, ch))) >= 1.25
        )
        if is_centered and is_dash_shape:
            dash_cands.append((cw, ch, area))
        elif area >= 22 and 0.15 * pw <= cx <= 0.85 * pw:
            other_large += 1
    return len(dash_cands) == 1 and other_large == 0


def _join_cell_lines(lines: list[tuple[float, float, str]]) -> str:
    """Sort OCR lines inside a cell top-to-bottom, left-to-right and join cleanly."""
    if not lines:
        return ""
    lines_sorted = sorted(lines, key=lambda item: (round(item[0], 1), item[1]))
    # Group lines on roughly the same y baseline
    grouped: list[list[tuple[float, float, str]]] = []
    for item in lines_sorted:
        if grouped and abs(item[0] - grouped[-1][0][0]) <= 8.0:
            grouped[-1].append(item)
        else:
            grouped.append([item])

    row_strs: list[str] = []
    for grp in grouped:
        grp.sort(key=lambda item: item[1])
        row_strs.append(" ".join(item[2].strip() for item in grp if item[2].strip()))

    # Preserve newline only for explicit bulleted/numbered lists
    if len(row_strs) > 1 and all(re.match(r"^(?:[-•*]|\d+[.)])\s+", s) for s in row_strs[1:]):
        joined = "\n".join(row_strs)
    else:
        joined = " ".join(row_strs)

    joined = re.sub(r"\s{2,}", " ", joined).strip()
    return joined


def extract_ruled_tables(
    img_bgr: np.ndarray, ocr_lines: list[OCRLine]
) -> tuple[list[TableData], list[tuple[float, float, float, float]], set[int]]:
    """Reconstruct ruled tables using 2D curve-following grid mesh."""
    img_h, img_w = img_bgr.shape[:2]
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    enhanced = clahe.apply(gray)
    bw = cv2.adaptiveThreshold(
        enhanced, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 31, 10
    )

    h_mask, v_mask = _detect_line_masks(bw)
    table_comps = _find_table_components(h_mask, v_mask)
    if not table_comps:
        return [], [], set()

    tables: list[TableData] = []
    table_boxes_px: list[tuple[float, float, float, float]] = []
    consumed_indices: set[int] = set()

    for tx, ty, tw, th, comp_mask in table_comps:
        col_curves, y_top, y_bot = _trace_vertical_curves(v_mask, comp_mask, (tx, ty, tw, th))
        if len(col_curves) < 3:  # need at least 2 columns -> 3 vertical borders
            continue

        num_cols = len(col_curves) - 1
        segments_by_col = _extract_column_h_segments(h_mask, comp_mask, col_curves, y_top, y_bot)
        y_border, seg_grid = _build_2d_row_mesh(segments_by_col, col_curves, img_h, y_top, y_bot)
        num_rows = y_border.shape[0] - 1
        if num_rows < 2:
            continue

        # 1. Detect cell walls
        has_h_wall = np.zeros((num_rows + 1, num_cols), dtype=bool)
        h_cov_grid = np.zeros((num_rows + 1, num_cols), dtype=np.float64)
        has_h_wall[0, :] = True
        has_h_wall[num_rows, :] = True
        h_cov_grid[0, :] = 1.0
        h_cov_grid[num_rows, :] = 1.0

        for r in range(1, num_rows):
            for c in range(num_cols):
                ym = 0.5 * (y_border[r, c] + y_border[r, c])
                xl = col_curves[c](ym)
                xr = col_curves[c + 1](ym)
                cw = xr - xl
                # Interpolate left/right y endpoints from neighboring column centers if available
                y_l = y_border[r, c]
                y_r = y_border[r, c]
                if c > 0:
                    y_l = 0.5 * (y_border[r, c - 1] + y_border[r, c])
                if c + 1 < num_cols:
                    y_r = 0.5 * (y_border[r, c] + y_border[r, c + 1])
                cov = _line_coverage_h(h_mask, xl + 0.15 * cw, xr - 0.15 * cw, y_l, y_r, band=3)
                h_cov_grid[r, c] = cov
                has_h_wall[r, c] = (seg_grid[r][c] is not None) or (cov >= 0.45)

        has_v_wall = np.zeros((num_rows, num_cols + 1), dtype=bool)
        has_v_wall[:, 0] = True
        has_v_wall[:, num_cols] = True
        for c in range(1, num_cols):
            for r in range(num_rows):
                yt = 0.5 * (y_border[r, c - 1] + y_border[r, c])
                yb = 0.5 * (y_border[r + 1, c - 1] + y_border[r + 1, c])
                ch = yb - yt
                cov = _line_coverage_v(v_mask, col_curves[c], yt + 0.15 * ch, yb - 0.15 * ch, band=3)
                has_v_wall[r, c] = cov >= 0.45

        # 2. Assign OCR lines to grid coordinates (r, c)
        cell_ocr: dict[tuple[int, int], list[tuple[float, float, str]]] = defaultdict(list)
        for line_idx, line in enumerate(ocr_lines):
            cx = (line.bbox.x + 0.5 * line.bbox.w) * img_w
            cy = (line.bbox.y + 0.5 * line.bbox.h) * img_h

            # Locate column c
            c_found = -1
            if col_curves[0](cy) - 10.0 <= cx <= col_curves[-1](cy) + 10.0:
                for c in range(num_cols):
                    xl = col_curves[c](cy) - (10.0 if c == 0 else 0.0)
                    xr = col_curves[c + 1](cy) + (10.0 if c == num_cols - 1 else 0.0)
                    if xl <= cx <= xr:
                        c_found = c
                        break
            if c_found == -1:
                continue

            if not (y_border[0, c_found] - 6.0 <= cy <= y_border[num_rows, c_found] + 6.0):
                continue

            r_found = num_rows - 1
            for r in range(num_rows):
                if cy < y_border[r + 1, c_found] or r == num_rows - 1:
                    r_found = r
                    break
            cell_ocr[(r_found, c_found)].append((cy, cx, line.text))
            consumed_indices.add(line_idx)

        # 3. Over-merge split guard & spurious crease guard
        for c in range(num_cols):
            r = 0
            while r < num_rows:
                r_end = r + 1
                while r_end < num_rows and not has_h_wall[r_end, c]:
                    r_end += 1
                if r_end - r > 1:
                    populated = [rr for rr in range(r, r_end) if cell_ocr.get((rr, c))]
                    if len(populated) >= 2:
                        # Check if distinct group labels (e.g. Day 2 & Day 3) or >=2 rows apart
                        day_rows = [
                            rr
                            for rr in populated
                            if any(re.match(r"^(?:Day|Week|Phase|Module)\s*\d+", t[2], re.I) for t in cell_ocr[(rr, c)])
                        ]
                        if len(day_rows) >= 2:
                            for rr in day_rows[1:]:
                                has_h_wall[rr, c] = True
                        elif populated[-1] - populated[0] >= 2:
                            for rr in populated[1:]:
                                if rr - populated[0] >= 2:
                                    has_h_wall[rr, c] = True
                r = r_end

        # Spurious crease guard on column 0 when >= 3 cells match group labels (Day 1, Day 2...)
        col0_group_hits = sum(
            1
            for r in range(num_rows)
            if any(re.match(r"^(?:Day|Week|Phase|Module|Part)\b", t[2], re.I) for t in cell_ocr.get((r, 0), []))
        )
        if col0_group_hits >= 3:
            for r in range(2, num_rows):
                if has_h_wall[r, 0] and not cell_ocr.get((r, 0)) and h_cov_grid[r, 0] < 0.70:
                    has_h_wall[r, 0] = False

        # 4. Build maximal non-overlapping merged cells
        visited = np.zeros((num_rows, num_cols), dtype=bool)
        cells: list[TableCell] = []

        for r in range(num_rows):
            for c in range(num_cols):
                if visited[r, c]:
                    continue
                # Expand right while no vertical wall blocks
                cs = 1
                while c + cs < num_cols and not has_v_wall[r, c + cs] and not visited[r, c + cs]:
                    cs += 1

                # Expand down while no horizontal wall across any col in [c..c+cs-1]
                # and vertical borders match
                rs = 1
                while r + rs < num_rows:
                    if any(has_h_wall[r + rs, cc] for cc in range(c, c + cs)):
                        break
                    if any(visited[r + rs, cc] for cc in range(c, c + cs)):
                        break
                    if c > 0 and not has_v_wall[r + rs, c]:
                        # Ensure left boundary is consistent across the block
                        pass
                    if any(has_v_wall[r + rs, cc] for cc in range(c + 1, c + cs)):
                        break
                    rs += 1

                for dr in range(rs):
                    for dc in range(cs):
                        visited[r + dr, c + dc] = True

                # Gather OCR lines across all sub-cells in span
                span_lines: list[tuple[float, float, str]] = []
                for dr in range(rs):
                    for dc in range(cs):
                        span_lines.extend(cell_ocr.get((r + dr, c + dc), []))

                text = _join_cell_lines(span_lines)

                y_cell_top = float(min(y_border[r, cc] for cc in range(c, c + cs)))
                y_cell_bot = float(max(y_border[r + rs, cc] for cc in range(c, c + cs)))
                x_cell_left = float(min(col_curves[c](y_cell_top), col_curves[c](y_cell_bot)))
                x_cell_right = float(max(col_curves[c + cs](y_cell_top), col_curves[c + cs](y_cell_bot)))

                if not text and rs == 1 and cs == 1:
                    if _detect_centered_dash(
                        bw,
                        int(round(x_cell_left)),
                        int(round(y_cell_top)),
                        int(round(x_cell_right)),
                        int(round(y_cell_bot)),
                    ):
                        text = "-"

                bbox = BBox(
                    x=max(0.0, min(1.0, x_cell_left / img_w)),
                    y=max(0.0, min(1.0, y_cell_top / img_h)),
                    w=max(0.0, min(1.0, (x_cell_right - x_cell_left) / img_w)),
                    h=max(0.0, min(1.0, (y_cell_bot - y_cell_top) / img_h)),
                )

                cells.append(
                    TableCell(
                        row=r,
                        col=c,
                        rowspan=rs,
                        colspan=cs,
                        text=text,
                        is_header=(r == 0),
                        bbox=bbox,
                    )
                )

        # Compute column width ratios at table vertical midpoint
        ym = 0.5 * (y_border[0, 0] + y_border[num_rows, 0])
        col_px = [max(1.0, col_curves[c + 1](ym) - col_curves[c](ym)) for c in range(num_cols)]
        tot_w = sum(col_px)
        ratios = [w / tot_w for w in col_px]

        tables.append(
            normalize_grid(
                TableData(
                    num_rows=num_rows,
                    num_cols=num_cols,
                    has_header=True,
                    col_widths_ratio=ratios,
                    cells=cells,
                )
            )
        )
        table_boxes_px.append(
            (
                float(col_curves[0](ym)),
                float(np.min(y_border[0])),
                float(col_curves[-1](ym)),
                float(np.max(y_border[num_rows])),
            )
        )

    return tables, table_boxes_px, consumed_indices


def _estimate_skew_angle(ocr_lines: list[OCRLine]) -> float:
    """Estimate document skew angle (radians) from OCR quad baselines."""
    angles: list[float] = []
    for line in ocr_lines:
        if line.bottomLeft and line.bottomRight:
            dx = line.bottomRight.x - line.bottomLeft.x
            dy = line.bottomRight.y - line.bottomLeft.y
            if dx > 0.04:
                angles.append(math.atan2(dy, dx))
    if not angles:
        return 0.0
    return float(np.median(angles))


def _rotate_pt(x: float, y: float, angle: float) -> tuple[float, float]:
    c = math.cos(-angle)
    s = math.sin(-angle)
    dx = x - 0.5
    dy = y - 0.5
    return dx * c - dy * s + 0.5, dx * s + dy * c + 0.5


def extract_borderless_or_document(
    img_bgr: np.ndarray, ocr_lines: list[OCRLine]
) -> tuple[list[str], list[TableData], list[str], str]:
    """Fallback extractor for borderless tables or general prose documents."""
    if not ocr_lines:
        return [], [], [], "document"

    angle = _estimate_skew_angle(ocr_lines)
    deskewed: list[tuple[float, float, float, float, OCRLine]] = []
    for line in ocr_lines:
        cx = line.bbox.x + 0.5 * line.bbox.w
        cy = line.bbox.y + 0.5 * line.bbox.h
        rx, ry = _rotate_pt(cx, cy, angle)
        deskewed.append((ry, rx - 0.5 * line.bbox.w, rx + 0.5 * line.bbox.w, line.bbox.h, line))

    deskewed.sort(key=lambda item: (item[0], item[1]))

    # Group into visual horizontal lines
    visual_rows: list[list[tuple[float, float, float, float, OCRLine]]] = []
    for item in deskewed:
        if visual_rows:
            prev_y = float(np.mean([p[0] for p in visual_rows[-1]]))
            prev_h = float(np.mean([p[3] for p in visual_rows[-1]]))
            if abs(item[0] - prev_y) <= max(0.010, 0.55 * prev_h):
                visual_rows[-1].append(item)
                continue
        visual_rows.append([item])

    for row in visual_rows:
        row.sort(key=lambda p: p[1])

    multi_col_rows = [r for r in visual_rows if len(r) >= 2]
    if len(multi_col_rows) >= 3:
        # Cluster x-starts into columns
        all_starts = sorted(p[1] for r in multi_col_rows for p in r)
        col_anchors: list[float] = []
        for xs in all_starts:
            if not col_anchors or xs - col_anchors[-1] > 0.06:
                col_anchors.append(xs)
            else:
                col_anchors[-1] = 0.5 * (col_anchors[-1] + xs)

        if len(col_anchors) >= 2:
            headers: list[str] = []
            table_rows: list[list[tuple[int, str, BBox]]] = []
            started = False
            for r in visual_rows:
                if not started and len(r) == 1:
                    txt = r[0][4].text.strip()
                    if not re.fullmatch(r"\d{1,2}", txt):
                        headers.append(txt)
                    continue
                started = True
                row_items: list[tuple[int, str, BBox]] = []
                for _, x0, _, _, orig in r:
                    col_idx = min(range(len(col_anchors)), key=lambda idx: abs(col_anchors[idx] - x0))
                    row_items.append((col_idx, orig.text.strip(), orig.bbox))
                table_rows.append(row_items)

            if table_rows:
                num_cols = len(col_anchors)
                num_rows = len(table_rows)
                cells: list[TableCell] = []
                for r_idx, r_items in enumerate(table_rows):
                    by_col: dict[int, list[str]] = defaultdict(list)
                    bbox_col: dict[int, BBox] = {}
                    for ci, txt, bb in r_items:
                        by_col[ci].append(txt)
                        bbox_col[ci] = bb
                    for c_idx in range(num_cols):
                        cells.append(
                            TableCell(
                                row=r_idx,
                                col=c_idx,
                                text=" ".join(by_col.get(c_idx, [])),
                                is_header=(r_idx == 0),
                                bbox=bbox_col.get(c_idx),
                            )
                        )
                table = normalize_grid(
                    TableData(
                        num_rows=num_rows,
                        num_cols=num_cols,
                        has_header=True,
                        col_widths_ratio=[1.0 / num_cols] * num_cols,
                        cells=cells,
                    )
                )
                return headers, [table], [], "borderless_grid"

    # General prose document fallback -> 1-column structured table + headers
    lines_text = [" ".join(item[4].text.strip() for item in row) for row in visual_rows]
    lines_text = [t for t in lines_text if t]
    headers = lines_text[:2] if len(lines_text) > 2 else []
    body = lines_text[2:] if len(lines_text) > 2 else lines_text
    cells = [
        TableCell(row=idx, col=0, text=txt, is_header=False, bbox=None)
        for idx, txt in enumerate(body)
    ]
    table = normalize_grid(
        TableData(
            num_rows=max(1, len(cells)),
            num_cols=1,
            has_header=False,
            col_widths_ratio=[1.0],
            cells=cells or [TableCell(row=0, col=0, text="")],
        )
    )
    return headers, [table], [], "document"


def _extract_headers_and_footers(
    ocr_lines: list[OCRLine],
    table_boxes_px: list[tuple[float, float, float, float]],
    img_w: int,
    img_h: int,
    consumed_indices: set[int] | None = None,
) -> tuple[list[str], list[str], int, str]:
    """Extract document headers above first table, footers below last table, page order hint, and sheet title."""
    if not table_boxes_px:
        return [], [], 9999, "Page"

    consumed = consumed_indices or set()
    mid_top_tbl = 0.5 * (table_boxes_px[0][1] + table_boxes_px[0][3])
    mid_bot_tbl = 0.5 * (table_boxes_px[-1][1] + table_boxes_px[-1][3])
    skew_angle = _estimate_skew_angle(ocr_lines)

    header_candidates: list[tuple[float, float, OCRLine]] = []
    footer_candidates: list[tuple[float, float, OCRLine]] = []
    page_num_hint: Optional[int] = None

    for idx, line in enumerate(ocr_lines):
        if idx in consumed:
            continue
        cy = (line.bbox.y + 0.5 * line.bbox.h) * img_h
        txt = line.text.strip()
        if not txt:
            continue

        cx_norm = line.bbox.x + 0.5 * line.bbox.w
        cy_norm = line.bbox.y + 0.5 * line.bbox.h
        rx, ry = _rotate_pt(cx_norm, cy_norm, skew_angle)

        if cy < mid_top_tbl:
            # Check for isolated small page number centered near top
            if line.bbox.y < 0.10 and 0.35 <= cx_norm <= 0.65 and re.fullmatch(r"\d{1,2}", txt):
                page_num_hint = int(txt)
                continue
            header_candidates.append((ry, rx, line))
        elif cy > mid_bot_tbl:
            if line.bbox.y > 0.93 and re.fullmatch(r"\d{1,2}", txt):
                if page_num_hint is None:
                    page_num_hint = int(txt)
                continue
            footer_candidates.append((ry, rx, line))

    def group_lines(cands: list[tuple[float, float, OCRLine]]) -> list[str]:
        if not cands:
            return []
        cands_sorted = sorted(cands, key=lambda item: (item[0], item[1]))
        groups: list[list[tuple[float, float, OCRLine]]] = []
        for item in cands_sorted:
            if groups and abs(item[0] - groups[-1][0][0]) <= 0.015:
                groups[-1].append(item)
            else:
                groups.append([item])
        out: list[str] = []
        for g in groups:
            g.sort(key=lambda item: item[1])
            out.append(" ".join(item[2].text.strip() for item in g if item[2].text.strip()))
        return out

    headers = group_lines(header_candidates)
    footers = group_lines(footer_candidates)

    # Derive order hint and concise sheet title
    order_hint = 9999
    sheet_title = ""
    for h_txt in headers:
        m_week = re.search(r"(\d+(?:st|nd|rd|th)?\s+WEEK)", h_txt, re.IGNORECASE)
        if m_week:
            sheet_title = m_week.group(1)
            # Normalize casing e.g. "1st WEEK"
            m_num = re.match(r"(\d+)(st|nd|rd|th)?\s+week", sheet_title, re.IGNORECASE)
            if m_num:
                n = int(m_num.group(1))
                suffix = {1: "st", 2: "nd", 3: "rd"}.get(n if n < 20 else n % 10, "th")
                if 11 <= n <= 13:
                    suffix = "th"
                sheet_title = f"{n}{suffix} WEEK"
                order_hint = n
            break

    if order_hint == 9999 and page_num_hint is not None:
        order_hint = page_num_hint
        sheet_title = f"Page {page_num_hint}"

    if not sheet_title and headers:
        sheet_title = headers[0][:28]

    return headers, footers, order_hint, sheet_title


def extract_page_from_image(
    img_bgr: np.ndarray,
    ocr_lines: list[OCRLine],
    page_id: str,
    filename: str,
    file_hash: str,
    image_url: str,
) -> ExtractedPage:
    """Run full extraction pipeline on a normalized image + Vision OCR lines."""
    img_h, img_w = img_bgr.shape[:2]
    tables, table_boxes_px, consumed_indices = extract_ruled_tables(img_bgr, ocr_lines)

    if tables:
        headers, footers, order_hint, sheet_title = _extract_headers_and_footers(
            ocr_lines, table_boxes_px, img_w, img_h, consumed_indices=consumed_indices
        )
        mode = "ruled_grid"
    else:
        headers, tables, footers, mode = extract_borderless_or_document(img_bgr, ocr_lines)
        order_hint = 9999
        sheet_title = ""
        for h_txt in headers:
            m_week = re.search(r"(\d+(?:st|nd|rd|th)?\s+WEEK)", h_txt, re.IGNORECASE)
            if m_week:
                sheet_title = m_week.group(1)
                m_num = re.match(r"(\d+)", sheet_title)
                if m_num:
                    order_hint = int(m_num.group(1))
                break

    if not sheet_title:
        stem = re.sub(r"\.[^.]+$", "", filename).strip()
        sheet_title = stem[:28] or "Sheet"

    confs = [l.confidence for l in ocr_lines] if ocr_lines else [1.0]
    avg_conf = round(float(sum(confs) / len(confs)), 4)

    return ExtractedPage(
        id=page_id,
        filename=filename,
        file_hash=file_hash,
        image_url=image_url,
        width=img_w,
        height=img_h,
        page_order_hint=order_hint,
        sheet_title=sheet_title,
        headers=headers,
        tables=tables,
        footers=footers,
        confidence=avg_conf,
        extraction_mode=mode,
    )
