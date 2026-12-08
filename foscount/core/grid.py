"""Detection of the Bürker counting grid.

Approach
--------
1. Enhance thin line structures with a morphological top-hat / black-hat.
2. Estimate the grid rotation by searching the angle that makes the row and
   column projection profiles sharpest (lines then add up in a single bin while
   cells average out).
3. Deskew and find line positions as peaks in the projection profiles.
4. Fit alternating wide counting-square and narrow strip intervals in both
   axes, using projection and directional candidates. Reject uncertain fits.

All square coordinates are expressed in the *grid frame*: the image rotated by
``grid.angle_deg`` around ``grid.center``. Use :func:`to_grid_frame` and
:func:`from_grid_frame` to convert points.
"""

from __future__ import annotations

import cv2
import numpy as np
from scipy.ndimage import median_filter
from scipy.signal import find_peaks, peak_widths

from .fov import field_of_view, fill_outside
from .models import Chamber, Grid, Square
from .grid_fit import directional_lines, fit_axis


# ----------------------------------------------------------------- transforms
def _matrix(grid: Grid) -> np.ndarray:
    return cv2.getRotationMatrix2D(grid.center, grid.angle_deg, 1.0)


def to_grid_frame(grid: Grid, pts: np.ndarray) -> np.ndarray:
    """Image coordinates (N,2) -> grid frame coordinates (N,2)."""
    pts = np.asarray(pts, dtype=np.float64).reshape(-1, 2)
    m = _matrix(grid)
    return pts @ m[:, :2].T + m[:, 2]


def from_grid_frame(grid: Grid, pts: np.ndarray) -> np.ndarray:
    pts = np.asarray(pts, dtype=np.float64).reshape(-1, 2)
    inv = cv2.invertAffineTransform(_matrix(grid))
    return pts @ inv[:, :2].T + inv[:, 2]


def square_corners(grid: Grid, sq: Square) -> np.ndarray:
    """The 4 corners of a square in image coordinates (TL, TR, BR, BL)."""
    pts = np.array([[sq.x0, sq.y0], [sq.x1, sq.y0], [sq.x1, sq.y1], [sq.x0, sq.y1]])
    return from_grid_frame(grid, pts)


# ------------------------------------------------------------------ detection
def _to_gray(img: np.ndarray) -> np.ndarray:
    if img.ndim == 3:
        img = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    return img.astype(np.float32)


def _line_maps(gray: np.ndarray) -> list[np.ndarray]:
    k = max(7, int(round(min(gray.shape) * 0.015)) | 1)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (k, k))
    dark = cv2.morphologyEx(gray, cv2.MORPH_BLACKHAT, kernel)
    bright = cv2.morphologyEx(gray, cv2.MORPH_TOPHAT, kernel)
    return [dark, bright]


def _rotate(img: np.ndarray, angle: float, center: tuple[float, float]) -> tuple[np.ndarray, np.ndarray]:
    h, w = img.shape[:2]
    m = cv2.getRotationMatrix2D(center, angle, 1.0)
    rot = cv2.warpAffine(img, m, (w, h), flags=cv2.INTER_LINEAR, borderValue=0)
    valid = cv2.warpAffine(np.ones((h, w), np.float32), m, (w, h),
                           flags=cv2.INTER_NEAREST, borderValue=0)
    return rot, valid


def _profiles(enh: np.ndarray, valid: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    col_n = valid.sum(axis=0)
    row_n = valid.sum(axis=1)
    col = enh.sum(axis=0) / np.maximum(col_n, 1)
    row = enh.sum(axis=1) / np.maximum(row_n, 1)
    # ignore columns/rows that are mostly outside the (rotated) field
    col[col_n < 0.4 * col_n.max()] = 0
    row[row_n < 0.4 * row_n.max()] = 0
    return col, row


def _sharpness(profile: np.ndarray) -> float:
    p = profile[profile > 0]
    if p.size < 10:
        return 0.0
    return float(np.std(p) / (np.mean(p) + 1e-6))


def estimate_angle(enh: np.ndarray, max_angle: float = 12.0) -> tuple[float, float]:
    """Return (angle_deg, score) maximising projection sharpness."""
    h, w = enh.shape
    s = min(1.0, 700.0 / max(h, w))
    small = cv2.resize(enh, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
    c = (small.shape[1] / 2.0, small.shape[0] / 2.0)

    def score(a: float) -> float:
        rot, valid = _rotate(small, a, c)
        col, row = _profiles(rot, valid)
        return _sharpness(col) + _sharpness(row)

    angles = np.arange(-max_angle, max_angle + 1e-9, 0.5)
    scores = [score(a) for a in angles]
    best = float(angles[int(np.argmax(scores))])
    for step in (0.1, 0.02):
        fine = np.arange(best - 5 * step, best + 5 * step + 1e-9, step)
        fs = [score(a) for a in fine]
        best = float(fine[int(np.argmax(fs))])
    return best, max(scores)


def find_lines(profile: np.ndarray, min_sep: int) -> tuple[np.ndarray, float]:
    """Line positions (sub-pixel) as peaks in a projection profile, plus the
    median full width of the lines at 25 % of their height."""
    p = profile.astype(np.float64)
    nz = p > 0
    if nz.sum() < 10:
        return np.array([]), 0.0
    base = median_filter(p, size=max(15, 4 * min_sep) | 1, mode="nearest")
    d = p - base
    d[~nz] = 0
    noise = 1.4826 * np.median(np.abs(d[nz] - np.median(d[nz]))) + 1e-9
    peaks, props = find_peaks(d, distance=max(2, min_sep), prominence=6 * noise)
    if peaks.size == 0:
        return peaks.astype(float), 0.0
    # keep only peaks clearly above the typical peak height (rejects texture)
    # grid lines span the whole image, so they are by far the strongest peaks;
    # cells (especially dark, stained ones) only make small bumps
    strong = props["prominences"] >= 0.3 * props["prominences"].max()
    peaks = peaks[strong]
    width = float(np.median(peak_widths(d, peaks, rel_height=0.75)[0]))
    # sub-pixel refinement by parabola fit
    out = []
    for i in peaks:
        if 0 < i < len(d) - 1:
            a, b, c = d[i - 1], d[i], d[i + 1]
            den = a - 2 * b + c
            off = 0.5 * (a - c) / den if den != 0 else 0.0
            out.append(i + float(np.clip(off, -0.5, 0.5)))
        else:
            out.append(float(i))
    return np.array(out), width


def square_is_visible(grid: Grid, q: Square, shape, fov=None) -> bool:
    """The entire square polygon must lie inside the image and illuminated field."""
    h, w = shape[:2]
    pts = np.round(square_corners(grid, q)).astype(np.int32)
    if not all(0 <= x < w and 0 <= y < h for x, y in pts):
        return False
    if fov is None:
        return True
    x0, y0 = pts.min(axis=0)
    x1, y1 = pts.max(axis=0)
    mask = np.zeros((y1-y0+1, x1-x0+1), np.uint8)
    cv2.fillConvexPoly(mask, pts - [x0, y0], 1)
    return bool(np.all(fov[y0:y1+1, x0:x1+1][mask > 0]))


def detect_grid(img: np.ndarray, chamber: Chamber | None = None,
                max_angle: float = 12.0, *, diagnostics=None) -> Grid | None:
    """Fit an observed Bürker lattice. Unconfirmed geometry returns None.

    Optional diagnostics records candidate positions and strengths, the chosen
    method and angle. No partial or inferred squares are selected.
    """
    chamber = chamber or Chamber()
    gray = _to_gray(img)
    h, w = gray.shape
    center = (w / 2.0, h / 2.0)
    fov = field_of_view(gray)
    gray = fill_outside(gray, fov)
    best = None
    best_score = -1.
    chosen = None
    attempts = []
    ratio = chamber.strip_mm / chamber.square_side_mm
    for enh in _line_maps(gray):
        if fov is not None:
            enh = enh * fov
        angle, sharp = estimate_angle(enh, max_angle)
        rot, valid = _rotate(enh, angle, center)
        if fov is not None:
            valid = valid * _rotate(fov.astype(np.float32), angle, center)[0]
        col, row = _profiles(rot, valid)
        sep = max(3, int(min(h, w) * .004))
        v, vw = find_lines(col, sep)
        hl, hw = find_lines(row, sep)
        rg, _ = _rotate(gray, angle, center)
        methods = [
            ("projection", ((v, np.ones(len(v))), (hl, np.ones(len(hl)))), max(vw, hw)),
            ("directional", directional_lines(rg, valid), max(3., min(12., max(vw, hw)))),
        ]
        for method, (vx, hx), width in methods:
            fx = fit_axis(*vx, .08 * min(h, w), ratio)
            fy = fit_axis(*hx, .08 * min(h, w), ratio)
            attempt = dict(angle=angle, method=method, v=vx[0].tolist(), h=hx[0].tolist(),
                           v_strength=vx[1].tolist(), h_strength=hx[1].tolist())
            attempts.append(attempt)
            for x in fx:
                for y in fy:
                    if not .95 <= x[1] / y[1] <= 1.05:
                        continue
                    squares = [Square(x0, y0, x1, y1, r, c)
                               for r, (y0, y1) in enumerate(y[2])
                               for c, (x0, x1) in enumerate(x[2])]
                    grid = Grid(angle_deg=angle, center=center,
                                px_per_mm=(x[1] + y[1]) / (2 * chamber.square_side_mm),
                                v_lines=x[3], h_lines=y[3], line_width_px=width,
                                strips_found=True, calibration_source="pattern",
                                calibration_side_mm=chamber.square_side_mm)
                    grid.squares = [q for q in squares if square_is_visible(grid, q, gray.shape, fov)]
                    if not grid.squares:
                        continue
                    score = (x[0] + y[0] + .5 * len(grid.squares)
                             + (1.5 if method == "projection"
                                else 1.5 * np.log1p(sum(vx[1]) + sum(hx[1]))))
                    if score > best_score:
                        best, best_score, chosen = grid, score, attempt
    if diagnostics is not None:
        diagnostics.update(attempts=attempts, chosen=chosen)
    return best


def add_manual_square(grid: Grid, img: np.ndarray, rect, side_mm: float) -> Square:
    """Validate a user-confirmed full square; establish per-image calibration.

    rect contains x0, y0, x1, y1 in original image pixels. The caller must
    confirm the known physical side; never reuse it on a different image.
    """
    if not np.isfinite(side_mm) or side_mm <= 0:
        raise ValueError("Confirm a positive physical square side.")
    x0, y0, x1, y1 = rect
    pts = to_grid_frame(grid, np.array([[x0,y0],[x1,y0],[x1,y1],[x0,y1]]))
    gx0, gy0 = pts.min(axis=0)
    gx1, gy1 = pts.max(axis=0)
    width, height = gx1-gx0, gy1-gy0
    if min(width, height) < 8 or not .9 <= width/height <= 1.1:
        raise ValueError("Draw one complete near-square region, not a strip or partial square.")
    q = Square(float(gx0), float(gy0), float(gx1), float(gy1), row=-1, col=len(grid.squares))
    if not square_is_visible(grid, q, img.shape, field_of_view(_to_gray(img))):
        raise ValueError("The square must be completely within the illuminated image.")
    measured = (width + height) / 2
    if grid.px_per_mm:
        if grid.calibration_side_mm is not None and not np.isclose(grid.calibration_side_mm, side_mm):
            raise ValueError("The chamber side changed. Re-analyse or clear the grid before calibrating again.")
        if abs(measured / (grid.px_per_mm * side_mm) - 1) > .10:
            raise ValueError("The drawn square does not match the calibrated full-square size.")
    for other in grid.squares:
        overlap = max(0, min(q.x1, other.x1)-max(q.x0, other.x0)) * max(0, min(q.y1, other.y1)-max(q.y0, other.y0))
        if overlap > .02 * min(width*height, (other.x1-other.x0)*(other.y1-other.y0)):
            raise ValueError("This region overlaps an existing square. Use Select squares instead.")
    if not grid.px_per_mm:
        grid.px_per_mm = float(measured / side_mm)
        grid.calibration_source = "manual"
        grid.calibration_side_mm = side_mm
    grid.squares.append(q)
    return q


def empty_grid(img_shape: tuple[int, ...]) -> Grid:
    h, w = img_shape[:2]
    return Grid(angle_deg=0.0, center=(w / 2.0, h / 2.0))


def line_mask(grid: Grid, shape: tuple[int, ...], width: int = 3) -> np.ndarray:
    """Binary mask (uint8) of detected grid lines in image coordinates."""
    h, w = shape[:2]
    mask = np.zeros((h, w), np.uint8)
    big = 2 * max(h, w)
    for x in grid.v_lines:
        p = from_grid_frame(grid, np.array([[x, -big], [x, big]]))
        cv2.line(mask, tuple(np.round(p[0]).astype(int)), tuple(np.round(p[1]).astype(int)), 255, width)
    for y in grid.h_lines:
        p = from_grid_frame(grid, np.array([[-big, y], [big, y]]))
        cv2.line(mask, tuple(np.round(p[0]).astype(int)), tuple(np.round(p[1]).astype(int)), 255, width)
    return mask
