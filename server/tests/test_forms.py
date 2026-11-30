"""Forms (engines/forms.py): the printed boxes found on a drawn form, and the grid built from them and a reader's words."""
import os
import sys

from PIL import Image, ImageDraw

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from engines.common import Line, Word  # noqa: E402
from engines.forms import find_boxes, form_blocks  # noqa: E402

W, H = 1600, 1000
NAME = (300, 100, 1100, 180)  # a field to fill in, right of its label
NUMBER = (1200, 300, 1500, 380)  # a framed number, its label under it
CELLS = [(300 + 70 * k, 500, 370 + 70 * k, 590) for k in range(5)]  # five digit cells side by side
BANK = (100, 650, 500, 900)  # a panel with two lines in it


def drawn(angle=0.0):
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    for b in [NAME, NUMBER, BANK, *CELLS]:
        d.rectangle(b, outline="black", width=4)
    return img.rotate(angle, fillcolor="white", resample=Image.BICUBIC) if angle else img


def word(text, x0, x1, y0, y1):
    return Word(text, 95.0, (x0, y0, x1, y1))


def line(*words):
    return Line(list(words), min(w.box[0] for w in words), min(w.box[1] for w in words),
                max(w.box[2] for w in words), max(w.box[3] for w in words))


def inside(box, frame):
    return all(abs(a - b) < 12 for a, b in zip(box, frame))


def test_each_printed_box_is_found_a_digit_cell_each_also_on_a_crooked_photo():
    for angle in (0, 2):
        boxes = find_boxes(drawn(angle))
        assert len(boxes) == 8, (angle, boxes)
    boxes = find_boxes(drawn())
    for frame in [NAME, NUMBER, BANK, *CELLS]:
        assert any(inside(b, frame) for b in boxes), frame


def cell_of(table, text):
    for r, row in enumerate(table["rows"]):
        for c, segs in enumerate(row):
            if text in "".join(s["s"] for s in segs):
                return r, c
    raise AssertionError(text)


def test_the_form_keeps_each_box_and_label_in_its_place():
    boxes = find_boxes(drawn())
    lines = [
        line(word("الاسم:", 1150, 1260, 125, 160)),  # the name field's label, right of it
        line(word("420236826", 1250, 1450, 320, 360)),  # in the number's box
        line(word("رقم", 1400, 1460, 400, 430), word("المستند", 1250, 1390, 400, 430)),  # under it
        line(word("سلفية", 1300, 1400, 450, 480), word("فائدة", 700, 800, 450, 480)),  # two labels, one row
        line(word("حساب", 380, 470, 700, 740), word("البنك", 260, 370, 700, 740)),  # the panel's two lines
        line(word("فلسطين", 300, 450, 780, 820)),
    ]
    [t] = form_blocks(lines, boxes, 60, (W, H))
    assert t["form"] and len(t["colW"]) == len(t["rows"][0]) and abs(sum(t["colW"]) - 1) < 0.01

    r, c = cell_of(t, "420236826")
    assert t["cellLine"][r][c]  # the number stays in its box
    r2, c2 = cell_of(t, "رقم المستند")
    assert r2 > r and not t["cellLine"][r2][c2]  # its label is below it, unboxed
    assert c2 <= c < c2 + (t["cellSpan"][r2][c2] or [1])[0]  # and under the same columns

    a, b = cell_of(t, "سلفية"), cell_of(t, "فائدة")
    assert a[0] == b[0] and a[1] < b[1]  # two labels of one row: two cells, the right one first

    r, c = cell_of(t, "حساب البنك")
    assert "\n" in "".join(s["s"] for s in t["rows"][r][c]) and t["cellLine"][r][c]  # the panel's lines together

    empty = [(r, c) for r, row in enumerate(t["rows"]) for c, segs in enumerate(row) if t["cellLine"][r][c] and not segs]
    assert len(empty) >= 6  # the name field and the five digit cells stay boxes to fill in


def test_digits_across_their_cells_join_them_and_a_stray_mark_across_them_is_dropped():
    boxes = find_boxes(drawn())
    digits = [line(word("18112", 305, 645, 520, 570))]  # one character a cell
    [t] = form_blocks(digits, boxes, 60, (W, H))
    r, c = cell_of(t, "18112")
    x0, _, x1, _ = t["cellBoxes"][r][c]
    assert t["cellLine"][r][c] and x0 * W < 310 and x1 * W > 640  # one box over all five cells
    stray = [line(word("لا", 305, 645, 520, 570)), line(word("الاسم:", 1150, 1260, 125, 160))]
    [t] = form_blocks(stray, boxes, 60, (W, H))
    texts = ["".join(s["s"] for s in segs) for row in t["rows"] for segs in row]
    assert "لا" not in texts and "الاسم:" in texts
