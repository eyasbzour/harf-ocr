"""A phone photo of a sheet of paper, as a scanner would see it (drafts.py add_image, when a photo is added): find
the sheet's four corners and flatten it, when the sheet stands out from what is around it; then straighten what is
still slanted or bowed from the page's own lines (straighten), which also covers a page photographed edge to edge
or on a screen. A scan, or a page already square, stays as it is."""
from __future__ import annotations

import cv2
import numpy as np
from PIL import Image

WORK = 800  # the long side the sheet is looked for at
MIN_AREA, MAX_AREA = 0.2, 0.92  # the sheet's share of the photo: smaller is not the page, larger leaves nothing to cut
CONTRAST = 30  # how much brighter the paper is than what lies around it (0-255): a table's frame on white paper is not


def _order(q: np.ndarray) -> np.ndarray:
    """Top left, top right, bottom right, bottom left."""
    s, d = q.sum(1), np.diff(q, axis=1).ravel()
    return np.array([q[s.argmin()], q[d.argmin()], q[s.argmax()], q[d.argmax()]], dtype=np.float32)


def find_sheet(img: Image.Image) -> np.ndarray | None:
    """The sheet's corners in the photo's pixels (top left, top right, bottom right, bottom left), or None."""
    k = WORK / max(img.size)
    small = np.asarray(img.convert("L").resize((max(1, round(img.width * k)), max(1, round(img.height * k)))))
    blur = cv2.GaussianBlur(small, (5, 5), 0)
    _, bright = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    # the text and lines on the paper filled in, so the sheet is one bright shape
    bright = cv2.morphologyEx(bright, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (25, 25)))
    bright = cv2.morphologyEx(bright, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9)))
    contours, _ = cv2.findContours(bright, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    hull = cv2.convexHull(max(contours, key=cv2.contourArea))
    peri = cv2.arcLength(hull, True)
    quad = None
    for eps in (0.02, 0.03, 0.04, 0.05, 0.06):
        approx = cv2.approxPolyDP(hull, eps * peri, True)
        if len(approx) == 4:
            quad = approx.reshape(4, 2).astype(np.float32)
            break
    if quad is None:
        return None
    area = cv2.contourArea(quad) / (small.shape[0] * small.shape[1])
    if not MIN_AREA <= area <= MAX_AREA:
        return None
    quad = _order(quad)
    for i in range(4):  # every corner near a right angle: a sheet seen at a slant, not a sliver
        a, b, c = quad[i - 1], quad[i], quad[(i + 1) % 4]
        u, v = a - b, c - b
        cos = float(u @ v / (np.linalg.norm(u) * np.linalg.norm(v) + 1e-6))
        if abs(cos) > 0.5:  # outside 60 to 120 degrees
            return None
    inside = np.zeros_like(small)
    cv2.fillConvexPoly(inside, quad.astype(np.int32), 255)
    if np.median(small[inside > 0]) - np.median(small[inside == 0]) < CONTRAST:
        return None
    return quad / k


def flatten(img: Image.Image, corners: np.ndarray) -> Image.Image:
    """The sheet alone, square to the frame, at the size it has in the photo."""
    tl, tr, br, bl = corners
    w = round(max(np.linalg.norm(tr - tl), np.linalg.norm(br - bl)))
    h = round(max(np.linalg.norm(bl - tl), np.linalg.norm(br - tr)))
    m = cv2.getPerspectiveTransform(corners.astype(np.float32), np.float32([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]]))
    out = cv2.warpPerspective(np.asarray(img.convert("RGB")), m, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    return Image.fromarray(out)


BENT = 0.004  # how far a text line may bend or slope (a share of the page's height) before the page is straightened
SLANT = 0.01  # how much the text's margins may lean together (a share of its width) before they are stood upright


def _fit(y: np.ndarray, v: np.ndarray, wt: np.ndarray) -> np.ndarray:
    """v as a straight line in y (weighted least squares), refitted without the points far off it."""
    keep = np.ones(len(y), bool)
    for _ in range(2):
        A = np.stack([np.ones(keep.sum()), y[keep]], 1) * wt[keep, None]
        p = np.linalg.lstsq(A, v[keep] * wt[keep], rcond=None)[0]
        off = np.abs(v - (p[0] + p[1] * y))
        keep = off <= max(2.5 * off[keep].std(), 1e-9)
        if keep.sum() < 3:
            break
    return p


def straighten(img: Image.Image) -> Image.Image | None:
    """A page whose text lines bend or slope, or whose margins lean together (photographed at an angle, a page that
    bows near a fold): the page with its lines straight and level and its verticals upright; None when they already
    are (a scan, a flattened sheet). It works from the print itself, so it needs no sheet edge: a page photographed
    edge to edge, a form on a screen. Each text line (or printed rule) is fitted with a gentle curve, and how the
    curves change down the page is undone; then how the verticals (table and box sides, the text's margins) lean,
    which on a photo taken at an angle depends on where they stand across the page, is undone row by row."""
    rgb = np.asarray(img.convert("RGB"))
    H, W = rgb.shape[:2]
    k = min(1.0, 1600 / max(H, W))
    small = cv2.resize(cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY), None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    h, w = small.shape
    ink = cv2.adaptiveThreshold(small, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 25, 15)
    rect = cv2.getStructuringElement
    # a line's letters and words run together into one band; the lines above and below stay apart
    bands = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, rect(cv2.MORPH_RECT, (max(15, w // 40), 1)))
    bands = cv2.morphologyEx(bands, cv2.MORPH_OPEN, rect(cv2.MORPH_RECT, (max(9, w // 80), 1)))
    n, labels, stats, _ = cv2.connectedComponentsWithStats(bands)
    rows = []  # per line: its middle's height, its curve (y = c + b u + a u^2, u across the page), its ends, its width
    for i in range(1, n):
        x, y, bw, bh, _ = stats[i]
        if bw < 0.25 * w or bh > 0.08 * h:  # a short piece, or a block (a stamp, lines run together)
            continue
        band = labels[y:y + bh, x:x + bw] == i
        cols = np.flatnonzero(band.any(axis=0))[::max(1, bw // 60)]
        mid = np.array([np.flatnonzero(band[:, c]).mean() for c in cols]) + y
        u = (cols + x - w / 2) / w
        a, b, c = np.polyfit(u, mid, 2)
        if np.std(mid - (c + b * u + a * u * u)) > 0.35 * bh:
            continue
        ends = (np.array([x, x + bw]) - w / 2) / w
        span = np.linspace(ends[0], ends[1], 9)
        dev = np.ptp(b * span + a * span * span)  # how far the line strays from level along itself
        rows.append((c / h, a, b, x, x + bw, bw, dev))
    level = False
    if len(rows) >= 3:
        r = np.array(rows)
        ys, wt = r[:, 0], r[:, 5] / w
        pa, pb = _fit(ys, r[:, 1], wt), _fit(ys, r[:, 2], wt)
        # judged on the long lines only: a short one's curve is mostly the letters' ups and downs
        long = r[r[:, 5] >= 0.4 * w]
        level = len(long) >= 3 and float(np.median(long[:, 6])) > BENT * h
    # the verticals, each as x = m + d * (y / h): printed rules (a table's or a box's sides), and the text's margins
    # where full lines stand on them. Their lean d grows across the page (d = alpha + beta * m) on a photo taken at
    # an angle; a turn leans them all alike.
    vert = cv2.morphologyEx(ink, cv2.MORPH_OPEN, rect(cv2.MORPH_RECT, (1, max(15, h // 25))))
    vert = cv2.dilate(vert, rect(cv2.MORPH_RECT, (3, 1)))
    lines = []
    nv, vl, vs, _ = cv2.connectedComponentsWithStats(vert)
    for i in range(1, nv):
        x, y, bw, bh, _ = vs[i]
        if bh < 0.05 * h or bw > 0.05 * w:
            continue
        pts = np.argwhere(vl[y:y + bh, x:x + bw] == i)
        d, m = np.polyfit((pts[:, 0] + y) / h, pts[:, 1] + x, 1)
        lines.append((m, d, bh / h))
    if rows:
        r = np.array(rows)
        full = r[r[:, 5] >= 0.8 * r[:, 5].max()]
        if len(full) >= 3 and np.ptp(full[:, 0]) > 0.3:
            for col in (3, 4):
                d, m = np.polyfit(full[:, 0], full[:, col], 1)
                lines.append((m, d, np.ptp(full[:, 0])))
    upright = False
    if len(lines) >= 2:
        L = np.array(lines)
        if np.ptp(L[:, 0]) > 0.3 * w:
            alpha, beta = _fit(L[:, 0], L[:, 1], L[:, 2])
            upright = max(abs(alpha + beta * m) for m in (0, w)) > SLANT * w
        elif abs(np.median(L[:, 1])) > SLANT * w:  # verticals in one place only: a turn, no angle to tell
            alpha, beta, upright = np.median(L[:, 1]), 0.0, True
    if not level and not upright:
        return None
    Wo = W
    shift = 0.0
    if upright:
        # a vertical standing at x on the top row is found at x + (alpha + beta x) y lower down: on each row the page
        # is moved and scaled. Every row takes the top row's scale and place (in the work size: sx = at + x * scale),
        # and the picture grows sideways to hold them all, so nothing falls outside it.
        t = np.linspace(0, 1, 64)
        at_t, scale_t = alpha * t, 1 + beta * t
        top = min(1.0, scale_t.min())  # the narrowest row keeps its size; the others shrink to it
        lo, hi = ((0 - at_t) / scale_t * top).min(), ((w - at_t) / scale_t * top).max()
        shift, Wo = lo, int(round((hi - lo) / k))
    Y, X = np.mgrid[0:H, 0:Wo].astype(np.float32)
    yn = Y / H
    sx = X
    if upright:
        sx = (((alpha * yn) + (X * k + shift) / top * (1 + beta * yn)) / k).astype(np.float32)
    u = (sx * k - w / 2) / w
    sy = (Y + ((pa[0] + pa[1] * yn) * u * u + (pb[0] + pb[1] * yn) * u) / k).astype(np.float32) if level else Y
    out = cv2.remap(rgb, sx, sy, cv2.INTER_CUBIC, borderMode=cv2.BORDER_CONSTANT, borderValue=(255, 255, 255))
    return Image.fromarray(out)
