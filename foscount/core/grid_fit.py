"""Directional line extraction and alternating square/strip lattice fitting.

All coordinates and measurements are in original-resolution deskewed pixels.
Only observed line endpoints may delimit a counted square.
"""
import cv2
import numpy as np
from scipy.signal import find_peaks
from scipy.ndimage import median_filter


def directional_lines(gray, valid):
    out = []
    for im, mask in ((gray, valid), (gray.T, valid.T)):
        r = im - cv2.GaussianBlur(im, (0, 0), sigmaX=4, sigmaY=.7)
        length = max(31, int(im.shape[0] * .08))
        kern = cv2.getStructuringElement(cv2.MORPH_RECT, (1, length))
        enh = np.maximum(cv2.morphologyEx(np.maximum(r, 0), cv2.MORPH_OPEN, kern),
                         cv2.morphologyEx(np.maximum(-r, 0), cv2.MORPH_OPEN, kern))
        profile = (enh * mask).sum(axis=0) / np.maximum(mask.sum(axis=0), 1)
        p = profile - median_filter(profile, size=31)
        noise = 1.4826 * np.median(np.abs(p - np.median(p))) + 1e-6
        peaks, props = find_peaks(p, distance=4, prominence=max(3 * noise, .015))
        strengths = props["prominences"]
        keep = (peaks > 12) & (peaks < im.shape[1] - 12)
        peaks, strengths = peaks[keep], strengths[keep]
        # Merge bright/dark edges of one physical line; strongest first.
        chosen = []
        for i in np.argsort(strengths)[::-1]:
            if all(abs(peaks[i] - peaks[j]) > 8 for j in chosen):
                chosen.append(i)
            if len(chosen) >= 40:
                break
        chosen = sorted(chosen, key=lambda i: peaks[i])
        out.append((peaks[chosen].astype(float), strengths[chosen]))
    return out


def fit_axis(lines, strengths, minimum, ratio):
    """Fit repeated wide/strip intervals, never infer missing endpoints.

    A hypothesis is anchored on an observed wide interval, and matched to
    alternating boundary positions across the whole axis. Strong unmatched
    internal lines rule out a purported wide square. Both a complete wide
    interval and a narrow strip must be observed. Missing lines can reduce
    the number of counted squares, but cannot create oversized squares.
    """
    if len(lines) < 3 or not 0 < ratio < 1:
        return []
    weights = np.asarray(strengths) / max(float(np.max(strengths)), 1e-12)
    fits = {}
    for i, a in enumerate(lines):
        for j in range(i + 1, len(lines)):
            side = lines[j] - a
            if side < minimum:
                continue
            if np.any(weights[i + 1:j] > .35):
                continue
            period = side * (1 + ratio)
            tol = max(3., side * .025)
            slots = {}
            for k, x in enumerate(lines):
                cycle = int(round((x - a) / period))
                options = [(abs(x - (a + n * period + t * side)), n, t)
                           for n in (cycle - 1, cycle, cycle + 1) for t in (0, 1)]
                err, n, t = min(options)
                if err <= tol:
                    key = (n, t)
                    score = weights[k] - .15 * err / tol
                    if key not in slots or score > slots[key][0]:
                        slots[key] = (score, k)
            wide, narrow, used = [], [], set()
            for (n, t), (_, k) in slots.items():
                if t != 0:
                    continue
                if (n, 1) in slots:
                    l = slots[n, 1][1]
                    if not np.any(weights[k + 1:l] > .35):
                        wide.append((float(lines[k]), float(lines[l])))
                        used.update((k, l))
                if (n - 1, 1) in slots:
                    l = slots[n - 1, 1][1]
                    narrow.append(float(lines[k] - lines[l]))
                    used.update((k, l))
            if not wide or not narrow:
                continue
            # The physical calibration is measured from wide boundaries only.
            size = float(np.median([b - a for a, b in wide]))
            if abs(size - side) > tol * 2:
                continue
            score = 2 * len(wide) + len(narrow) + sum(np.sqrt(weights[k]) for k in used)
            key = tuple(sorted(wide))
            fitted = sorted(float(lines[k]) for k in used)
            item = (score, size, sorted(wide), fitted, narrow)
            if key not in fits or score > fits[key][0]:
                fits[key] = item
    return sorted(fits.values(), key=lambda x: x[0], reverse=True)[:30]
