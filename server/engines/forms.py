"""Forms: a page of printed boxes (fields to fill in, digit cells, framed panels) comes back as one grid, so each box
and each label keeps its place, whichever reader read the words.

The grid is a table without lines ("form"): a box is a cell with a border, merged over the columns and rows it
covers on the photo; a label is a cell widened into the free space around it, its text centred where it was.
blocks-doc.js shows it in the editor and docx-export.js writes it to Word.
shortcut: the boxes are found from their printed lines; a field printed only as a coloured patch (no frame) is not
a box, and its text comes back as a label.
"""
from __future__ import annotations

from .common import Line, Word, word_spans, words_to_segs

MIN_BOXES = 4  # free-standing boxes that make a page a form; a letter with a framed stamp or two stays a letter


def find_boxes(img, grids=()) -> list[tuple[float, float, float, float]]:
    """The framed boxes on the page, (x0, y0, x1, y1) in pixels: each closed frame's inside, so a row of digit cells
    gives one box per cell. Boxes inside a ruled table (tables.find_tables grids) are left to the table."""
    import cv2
    import numpy as np

    from .tables import ink_mask

    gray = np.asarray(img.convert("L"))
    H, W = gray.shape
    ink = ink_mask(gray)
    rect = cv2.getStructuringElement
    # straight strokes as long as a small box's side: shorter than the table finder's, as a digit cell is small
    horiz = cv2.morphologyEx(ink, cv2.MORPH_OPEN, rect(cv2.MORPH_RECT, (max(20, W // 40), 1)))
    vert = cv2.morphologyEx(ink, cv2.MORPH_OPEN, rect(cv2.MORPH_RECT, (1, max(15, H // 40))))
    frame = cv2.bitwise_or(cv2.dilate(horiz, rect(cv2.MORPH_RECT, (9, 3))), cv2.dilate(vert, rect(cv2.MORPH_RECT, (3, 9))))
    contours, tree = cv2.findContours(frame, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    found = []
    for c, (_, _, _, parent) in zip(contours, tree[0] if tree is not None else []):
        if parent < 0:  # a frame's outer edge; its inside is the hole within it
            continue
        x, y, w, h = cv2.boundingRect(c)
        (_, _), (rw, rh), _ = cv2.minAreaRect(c)  # its own rectangle, turned with it on a photo taken a little crooked
        if w < 0.02 * W or h < 0.025 * H or w * h > 0.5 * W * H or cv2.contourArea(c) < 0.85 * rw * rh:
            continue  # a speck, the whole sheet, or no rectangle
        box = (float(x), float(y), float(x + w), float(y + h))
        if any(g.xs[0] <= (x + w / 2) <= g.xs[-1] and g.ys[0] <= (y + h / 2) <= g.ys[-1] for g in grids):
            continue
        found.append(box)
    # a frame drawn around other frames is a panel of fields, not a field: keep the inner ones
    inside = lambda a, b: b[0] <= (a[0] + a[2]) / 2 <= b[2] and b[1] <= (a[1] + a[3]) / 2 <= b[3]
    return [b for b in found if not any(o is not b and inside(o, b) for o in found)]


def unframed(img, boxes):
    """A copy of the page with the boxes' frames painted white, for the readers: they skip text that touches a line
    (a number in its box, digits in their cells, the label under a field). Only dark pixels along each frame go, so a
    label beside a box keeps its letters; nothing moves."""
    import numpy as np
    from PIL import Image

    a = np.array(img.convert("RGB"))
    gray = a.mean(axis=2)
    H, W = gray.shape
    t = max(5, round(0.005 * W))  # a frame's stroke, and the photo's wobble around it
    for x0, y0, x1, y1 in boxes:
        x0, y0, x1, y1 = (round(v) for v in (x0, y0, x1, y1))
        for ys, xs in ((slice(y0 - t, y0 + t), slice(x0 - t, x1 + t)), (slice(y1 - t, y1 + t), slice(x0 - t, x1 + t)),
                       (slice(y0 - t, y1 + t), slice(x0 - t, x0 + t)), (slice(y0 - t, y1 + t), slice(x1 - t, x1 + t))):
            ys, xs = slice(max(0, ys.start), min(H, ys.stop)), slice(max(0, xs.start), min(W, xs.stop))
            band = a[ys, xs]
            band[gray[ys, xs] < 160] = 255
    out = Image.fromarray(a)
    return out if img.mode == "RGB" else out.convert(img.mode)


def _cluster(values: list[float], tol: float) -> list[float]:
    """Edges closer than tol are one edge (a box and the label under it share theirs, give or take the photo)."""
    out: list[list[float]] = []
    for v in sorted(values):
        if out and v - out[-1][-1] <= tol:
            out[-1].append(v)
        else:
            out.append([v])
    return [sum(g) / len(g) for g in out]


def _nearest(edges: list[float], v: float) -> int:
    return min(range(len(edges)), key=lambda k: abs(edges[k] - v))


def form_blocks(lines: list[Line], boxes: list, low_conf: float, size: tuple[int, int], marks: list = ()) -> list[dict]:
    """The page as one form table (see the module's note). lines: the reader's lines with word positions; boxes:
    find_boxes; marks: marks.split_marks (handwriting, signatures, stamps), each kept in its box or place."""
    W, H = size
    boxes = [list(b) for b in boxes]

    # a word written across several boxes (digits in their cells, read as one number) joins those boxes
    parent = list(range(len(boxes)))

    def root(k):
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    placed: list[tuple[int, int, Word, float, float]] = []  # (line, order, word, x0, x1)
    for li, ln in enumerate(lines):
        for wi, (w, span) in enumerate(zip(ln.words, word_spans(ln.words))):
            x0, x1 = span if span else (ln.x0, ln.x1)
            hit = [k for k, b in enumerate(boxes) if w.box and b[1] < (w.box[1] + w.box[3]) / 2 < b[3]
                   and min(x1, b[2]) - max(x0, b[0]) > 0.5 * (b[2] - b[0])]
            if len(w.text) < 0.8 * len(hit):  # not a character a cell: the empty cells' lines read as letters
                continue
            placed.append((li, wi, w, x0, x1))
            for k in hit[1:]:
                parent[root(k)] = root(hit[0])
    groups: dict[int, list] = {}
    for k, b in enumerate(boxes):
        groups.setdefault(root(k), []).append(b)
    items = [{"box": [min(b[0] for b in g), min(b[1] for b in g), max(b[2] for b in g), max(b[3] for b in g)],
              "words": [], "marks": [], "lined": True} for g in groups.values()]

    def holder(x, y):
        return next((it for it in items if it["lined"] and it["box"][0] <= x <= it["box"][2] and it["box"][1] <= y <= it["box"][3]), None)

    # each word into the box it stands in; the rest stay in their lines, cut into parts at wide gaps
    loose: dict[int, list] = {}
    for li, wi, w, x0, x1 in placed:
        cy = (w.box[1] + w.box[3]) / 2 if w.box else (lines[li].y0 + lines[li].y1) / 2
        it = holder((x0 + x1) / 2, cy)
        if it is not None:
            it["words"].append((li, wi, w))
        else:
            loose.setdefault(li, []).append((wi, w, x0, x1))
    # the words' height: a line's own box grows with the slant of a photo taken a little crooked
    heights = sorted(w.box[3] - w.box[1] for ln in lines for w in ln.words if w.box and w.box[3] > w.box[1]) or [20]
    h = heights[len(heights) // 2]
    for li, ws in loose.items():
        ln = lines[li]
        # cut where the words leave a gap: a form's labels stand closer together than a letter's parts
        # (common.lines_to_blocks: 3 lines' height). On each word's own place (word_spans), as a reader may box a
        # whole line at once.
        ws.sort(key=lambda t: -t[3])
        parts, left = [], None
        for _, w, x0, x1 in ws:
            if left is None or left - x1 > max(1.5 * h, 0.03 * W):
                parts.append([])
            parts[-1].append((w, x0, x1))
            left = x0 if left is None else min(left, x0)
        for part in parts:
            xs = [(x0, x1) for _, x0, x1 in part]
            part = [w for w, _, _ in part]
            ys = [(w.box[1], w.box[3]) for w in part if w.box] or [(ln.y0, ln.y1)]
            items.append({"box": [min(a for a, _ in xs), min(a for a, _ in ys), max(b for _, b in xs), max(b for _, b in ys)],
                          "words": [(li, k, w) for k, w in enumerate(part)], "marks": [], "lined": False})
    for m in marks:
        x0, y0, x1, y1 = m["box"]
        it = holder((x0 + x1) / 2, (y0 + y1) / 2)
        if it is None:
            it = {"box": [x0, y0, x1, y1], "words": [], "marks": [], "lined": False}
            items.append(it)
        it["marks"].append(m)
    if not items:
        return []

    # the grid: every item's edges, close ones taken as one
    xs = _cluster([v for it in items for v in (it["box"][0], it["box"][2])], 0.012 * W)
    ys = _cluster([v for it in items for v in (it["box"][1], it["box"][3])], 0.008 * H)
    if len(xs) < 2 or len(ys) < 2:
        return []
    C, R = len(xs) - 1, len(ys) - 1
    taken = [[None] * C for _ in range(R)]  # the item each cell belongs to (columns left to right here)

    def span(a, b, edges, n):
        i, j = _nearest(edges, a), _nearest(edges, b)
        if j <= i:  # narrower than the tolerance: one column or row, the nearest one
            i = min(i, n - 1)
            j = i + 1
        return i, j

    def free(r0, r1, c0, c1):
        return all(taken[r][c] is None for r in range(r0, r1) for c in range(c0, c1))

    # boxes first, as drawn; then the labels, top to bottom; a label that only overlaps a box's edge gives up that
    # row or column, and one that lands inside a box goes in with that box's text
    order = sorted(items, key=lambda it: (not it["lined"], it["box"][1], -it["box"][2]))
    for it in order:
        c0, c1 = span(it["box"][0], it["box"][2], xs, C)
        r0, r1 = span(it["box"][1], it["box"][3], ys, R)
        while not free(r0, r1, c0, c1) and (r1 - r0 > 1 or c1 - c0 > 1):
            busy = lambda rr, cc: sum(taken[r][c] is not None for r in rr for c in cc)
            trims = [(busy([r0], range(c0, c1)), "top"), (busy([r1 - 1], range(c0, c1)), "bottom"),
                     (busy(range(r0, r1), [c0]), "left"), (busy(range(r0, r1), [c1 - 1]), "right")]
            trims = [t for t in trims if (t[1] in ("top", "bottom") and r1 - r0 > 1) or (t[1] in ("left", "right") and c1 - c0 > 1)]
            side = max(trims)[1]
            if side == "top":
                r0 += 1
            elif side == "bottom":
                r1 -= 1
            elif side == "left":
                c0 += 1
            else:
                c1 -= 1
        if not free(r0, r1, c0, c1):
            host = next(taken[r][c] for r in range(r0, r1) for c in range(c0, c1) if taken[r][c] is not None)
            host["words"] += it["words"]
            host["marks"] += it["marks"]
            it["cells"] = None
            continue
        it["cells"] = (r0, r1, c0, c1)
        for r in range(r0, r1):
            for c in range(c0, c1):
                taken[r][c] = it
    # then each label gets room to either side, as much as both have, so its text stays centred where it was (after
    # all are placed: one label widened first would take the next one's place)
    for it in order:
        if it["lined"] or not it.get("cells"):
            continue
        r0, r1, c0, c1 = it["cells"]
        while c0 > 0 and c1 < C and free(r0, r1, c0 - 1, c0) and free(r0, r1, c1, c1 + 1):
            c0, c1 = c0 - 1, c1 + 1
            for r in range(r0, r1):
                taken[r][c0] = taken[r][c1 - 1] = it
        # still narrow (Word would break the label over lines): the side that has room gives some more
        want = 1.6 * (it["box"][2] - it["box"][0])
        while xs[c1] - xs[c0] < want:
            if c0 > 0 and free(r0, r1, c0 - 1, c0):
                c0 -= 1
                col = c0
            elif c1 < C and free(r0, r1, c1, c1 + 1):
                c1 += 1
                col = c1 - 1
            else:
                break
            for r in range(r0, r1):
                taken[r][col] = it
        it["cells"] = (r0, r1, c0, c1)

    def segs_of(it) -> list[dict]:
        out: list[dict] = []
        by_line: dict[int, list] = {}
        for li, wi, w in sorted(it["words"], key=lambda t: (t[0], t[1])):
            by_line.setdefault(li, []).append(w)
        texts = [words_to_segs(ws, low_conf, size) for _, ws in sorted(by_line.items(), key=lambda kv: lines[kv[0]].y0)]
        for m in sorted(it["marks"], key=lambda m: m["box"][1]):
            x0, y0, x1, y1 = m["box"]
            texts.append([{"s": m["label"], "note": m["note"], "box": [round(x0 / W, 4), round(y0 / H, 4), round(x1 / W, 4), round(y1 / H, 4)]}])
        for k, t in enumerate(t for t in texts if t):
            if k:
                out.append({"s": "\n"})
            out += t
        return out

    # columns right to left, as the other tables number them (tables.Grid.cell)
    rows = [[[] for _ in range(C)] for _ in range(R)]
    spans = [[None] * C for _ in range(R)]
    lined = [[False] * C for _ in range(R)]
    places = [[None] * C for _ in range(R)]
    for it in items:
        if not it.get("cells"):
            continue
        r0, r1, c0, c1 = it["cells"]
        a = C - c1  # the box's first column from the right
        for r in range(r0, r1):
            for c in range(C - c1, C - c0):
                spans[r][c] = 0  # covered by the item's first cell
        rows[r0][a] = segs_of(it)
        spans[r0][a] = [c1 - c0, r1 - r0] if (c1 - c0, r1 - r0) != (1, 1) else None
        lined[r0][a] = it["lined"]
        x0, y0, x1, y1 = it["box"]
        places[r0][a] = [round(x0 / W, 4), round(y0 / H, 4), round(x1 / W, 4), round(y1 / H, 4)]
    width = xs[-1] - xs[0]
    return [{"type": "table", "bold": False, "borderless": True, "form": True, "rows": rows,
             "colW": [round((xs[c + 1] - xs[c]) / width, 4) for c in reversed(range(C))],
             "rowH": [round((ys[r + 1] - ys[r]) / width, 4) for r in range(R)],
             "cellSpan": spans, "cellLine": lined, "cellBoxes": places, "textH": round(h / width, 4)}]
