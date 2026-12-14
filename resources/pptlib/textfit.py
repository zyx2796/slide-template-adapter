"""Text measurement without a font engine.

The failure this module exists to prevent is stated in the task: a long sentence
dropped into a narrow text box either spills off the page or gets auto-shrunk by
the renderer into type nobody can read.  So we measure before we place, and we
refuse to place text we cannot fit at a readable size.

The metrics are advance-width approximations in em units, calibrated on Arial /
Helvetica and on the CJK convention that one ideograph occupies a full em.  An
approximation is enough because we keep a safety margin and, crucially, we
compare the *same* numbers at render time and at validation time -- a validator
that trusts a different ruler than the renderer proves nothing.
"""

import re
import unicodedata

# Advance widths, in em, for the characters that actually carry text.
_W_NARROW = set("iljtfrI.,;:'|!`()[]{}/\\ ")
_W_WIDE = set("mwMW@%")
_DIGITS = set("0123456789")
_UPPER = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ")

LINE_FACTOR = 1.20   # line advance as a multiple of the point size
PARA_GAP = 0.42      # space before a bullet, in line heights


def char_width(ch):
    if ch in _W_NARROW:
        return 0.30
    if ch in _W_WIDE:
        return 0.86
    if ch in _DIGITS:
        return 0.556
    if ch in _UPPER:
        return 0.68
    if unicodedata.east_asian_width(ch) in ("W", "F"):
        return 1.0
    if unicodedata.east_asian_width(ch) in ("A",):
        # ambiguous: CJK fonts render these wide, Latin fonts narrow; assume the
        # wide case, because over-measuring costs a smaller font while
        # under-measuring costs a spilled page
        return 0.72
    return 0.52


def text_width(text, size_pt):
    """Width in points of a single line."""
    return sum(char_width(ch) for ch in text) * size_pt


def wrap(text, width_pt, size_pt):
    """Greedy wrap that never breaks inside a Latin word and never splits a CJK
    character.  Returns the lines it would take."""
    if not text:
        return [""]
    limit = width_pt
    lines, current, current_w = [], "", 0.0
    tokens = _tokens(text)
    for token in tokens:
        w = text_width(token, size_pt)
        if current and current_w + w > limit:
            lines.append(current.rstrip())
            current, current_w = "", 0.0
            if token == " ":
                continue
        if w > limit and not current:
            # a single very long token (a URL, an identifier): break on any char
            for ch in token:
                cw = char_width(ch) * size_pt
                if current and current_w + cw > limit:
                    lines.append(current)
                    current, current_w = "", 0.0
                current += ch
                current_w += cw
            continue
        current += token
        current_w += w
    if current.strip():
        lines.append(current.rstrip())
    return lines or [""]


def _tokens(text):
    """Split into words, keeping spaces attached to the following word."""
    out, buf = [], ""
    for ch in text:
        if unicodedata.east_asian_width(ch) in ("W", "F"):
            if buf:
                out.append(buf)
                buf = ""
            out.append(ch)
        elif ch == " ":
            buf += ch
            out.append(buf)
            buf = ""
        else:
            buf += ch
    if buf:
        out.append(buf)
    return out


def block_height(paragraphs, width_pt, size_pt, sub_size_pt=None):
    """Height in points of a list of paragraphs, each with an optional level."""
    total = 0.0
    for index, para in enumerate(paragraphs):
        text = para["text"] if isinstance(para, dict) else para
        lvl = para.get("level", 0) if isinstance(para, dict) else 0
        indent = para.get("indent_pt", 0.0) if isinstance(para, dict) else 0.0
        size = size_pt if lvl == 0 else (sub_size_pt or size_pt - 1.5)
        lines = wrap(text, max(width_pt - indent, 24.0), size)
        total += len(lines) * size * LINE_FACTOR
        if index:
            total += size * LINE_FACTOR * PARA_GAP * (1.0 if lvl == 0 else 0.6)
    return total


def block_lines(paragraphs, width_pt, size_pt, sub_size_pt=None):
    """The wrapped lines, per paragraph.  The renderer writes exactly these."""
    out = []
    for para in paragraphs:
        text = para["text"] if isinstance(para, dict) else str(para)
        lvl = para.get("level", 0) if isinstance(para, dict) else 0
        indent = para.get("indent_pt", 0.0) if isinstance(para, dict) else 0.0
        size = size_pt if lvl == 0 else (sub_size_pt or size_pt - 1.5)
        out.append({"level": lvl, "size": size, "indent_pt": indent,
                    "lines": wrap(text, max(width_pt - indent, 24.0), size)})
    return out


def fits(paragraphs, box_w_pt, box_h_pt, size_pt, sub_size_pt=None, margin=0.92):
    """Does the block fit, with a safety margin?

    margin < 1 leaves head-room for the difference between our metric
    approximation and the real font, and for the renderer's own leading.
    """
    need = block_height(paragraphs, box_w_pt, size_pt, sub_size_pt)
    return need <= box_h_pt * margin, need


def fit_size(paragraphs, box_w_pt, box_h_pt, start_pt, floor_pt, step=0.5,
             margin=0.92):
    """Largest size in [floor, start] that fits.  None when even the floor fails.

    Returning None rather than shrinking further is the point: a page that only
    fits at 8 pt is a page whose content is wrong, not whose font is wrong.
    """
    size = float(start_pt)
    while size >= floor_pt:
        ok, need = fits(paragraphs, box_w_pt, box_h_pt, size,
                        sub_size_pt=max(size - 1.5, floor_pt - 1.0), margin=margin)
        if ok:
            return size, need
        size -= step
    ok, need = fits(paragraphs, box_w_pt, box_h_pt, floor_pt,
                    sub_size_pt=floor_pt - 1.0, margin=margin)
    return (floor_pt, need) if ok else (None, need)


def clean(text):
    """Normalise whitespace, drop control characters XML forbids."""
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", " ", str(text or ""))
    return re.sub(r"[ \t\u00a0]+", " ", text).strip()
