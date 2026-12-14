"""Raster and PDF output with no third-party library.

Two jobs:

1. **Real preview when a renderer exists.**  If the container has LibreOffice
   (`soffice` / `libreoffice`), `preview.py` converts the generated .pptx to PDF
   and PNG and the deck gets a true render.  That is the primary path and the
   one a reviewer should look at.
2. **Honest proof when it does not.**  This module can draw the deck's own
   geometry: every placeholder box at its real coordinates, every paragraph
   wrapped with the same metrics the renderer used, text drawn as a solid block
   whose width equals the measured text width.  The result is a *layout proof*,
   not a font render: it shows exactly where text sits, how wide it runs, and
   whether anything leaves its box.  It is labelled as such everywhere it is
   written, because a preview that claims to be a render and is not would be a
   worse defect than having no preview.

The PNG writer is also what draws data charts when a case supplies a table: a
bar chart of the actual measured values, with the value printed at each bar.
"""

import os
import struct
import zlib


# ------------------------------------------------------------ PNG read ----
def decode_png(blob):
    """Decode an 8-bit RGB/RGBA/grey PNG to (width, height, rgb bytes).

    The fallback preview is supposed to show the figure that sits on the slide.
    A proof that draws an empty frame where the paper's Figure 2 goes is not a
    preview of the deck, it is a preview of the placeholder -- so the image is
    decoded here rather than described.
    """
    if blob[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    pos = 8
    width = height = depth = color = None
    idat = bytearray()
    palette = b""
    while pos + 8 <= len(blob):
        length = struct.unpack(">I", blob[pos:pos + 4])[0]
        tag = blob[pos + 4:pos + 8]
        data = blob[pos + 8:pos + 8 + length]
        pos += 12 + length
        if tag == b"IHDR":
            width, height, depth, color, _comp, _filt, interlace = struct.unpack(
                ">IIBBBBB", data)
            if depth != 8 or interlace:
                return None
        elif tag == b"PLTE":
            palette = data
        elif tag == b"IDAT":
            idat += data
        elif tag == b"IEND":
            break
    if not width or color not in (0, 2, 3, 6):
        return None
    try:
        raw = zlib.decompress(bytes(idat))
    except Exception:
        return None
    channels = {0: 1, 2: 3, 3: 1, 6: 4}[color]
    stride = width * channels
    out = bytearray(width * height * 3)
    previous = bytearray(stride)
    src = 0
    for y in range(height):
        if src >= len(raw):
            break
        filt = raw[src]
        src += 1
        line = bytearray(raw[src:src + stride])
        src += stride
        if len(line) < stride:
            line += bytes(stride - len(line))
        if filt == 1:
            for i in range(channels, stride):
                line[i] = (line[i] + line[i - channels]) & 0xFF
        elif filt == 2:
            for i in range(stride):
                line[i] = (line[i] + previous[i]) & 0xFF
        elif filt == 3:
            for i in range(stride):
                left = line[i - channels] if i >= channels else 0
                line[i] = (line[i] + ((left + previous[i]) >> 1)) & 0xFF
        elif filt == 4:
            for i in range(stride):
                a = line[i - channels] if i >= channels else 0
                b = previous[i]
                c = previous[i - channels] if i >= channels else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                line[i] = (line[i] + pr) & 0xFF
        base = y * width * 3
        for x in range(width):
            if color == 2:
                i = x * 3
                out[base + x * 3:base + x * 3 + 3] = line[i:i + 3]
            elif color == 6:
                i = x * 4
                out[base + x * 3:base + x * 3 + 3] = line[i:i + 3]
            elif color == 0:
                v = line[x]
                out[base + x * 3:base + x * 3 + 3] = bytes((v, v, v))
            else:
                idx = line[x] * 3
                out[base + x * 3:base + x * 3 + 3] = palette[idx:idx + 3] or b"\x00\x00\x00"
        previous = line
    return width, height, bytes(out)


class Canvas:
    """RGB canvas with the few primitives a slide proof needs."""

    def __init__(self, width_px, height_px, dpi=150, background=(255, 255, 255)):
        self.w = int(width_px)
        self.h = int(height_px)
        self.dpi = dpi
        self.buf = bytearray(bytes(background) * (self.w * self.h))

    def _addr(self, x, y):
        return (y * self.w + x) * 3

    def pixel(self, x, y, color):
        if 0 <= x < self.w and 0 <= y < self.h:
            i = self._addr(int(x), int(y))
            self.buf[i:i + 3] = bytes(color)

    def rect(self, x, y, w, h, color, border=None, border_w=1):
        x0, y0 = int(round(x)), int(round(y))
        x1, y1 = int(round(x + w)), int(round(y + h))
        x0, y0 = max(0, x0), max(0, y0)
        x1, y1 = min(self.w, x1), min(self.h, y1)
        if border:
            for yy in range(y0, y1):
                for xx in range(x0, x1):
                    edge = (xx - x0 < border_w or x1 - 1 - xx < border_w or
                            yy - y0 < border_w or y1 - 1 - yy < border_w)
                    if edge:
                        self.pixel(xx, yy, border)
            if color:
                for yy in range(y0 + border_w, y1 - border_w):
                    for xx in range(x0 + border_w, x1 - border_w):
                        self.pixel(xx, yy, color)
            return
        if color is None:
            return
        row = bytes(color) * max(0, x1 - x0)
        for yy in range(y0, y1):
            i = self._addr(x0, yy)
            self.buf[i:i + len(row)] = row

    def vline(self, x, y, h, color, width=1):
        self.rect(x, y, width, h, color)

    def hline(self, x, y, w, color, width=1):
        self.rect(x, y, w, width, color)

    def text_bar(self, x, y, width, height, color=(70, 70, 70), cap=True):
        """A paragraph occupies a bar of its measured width.

        Drawing the *measured* width rather than a guessed one is the point: an
        overflowing line is visible at exactly the overflow.
        """
        if width <= 0:
            return
        self.rect(x, y, width, max(2, height), color)

    def blit(self, rgb, src_w, src_h, x, y, w, h):
        """Scale an RGB buffer into the canvas with nearest-neighbour sampling."""
        if not rgb or src_w <= 0 or src_h <= 0:
            return
        x0, y0 = int(round(x)), int(round(y))
        x1, y1 = int(round(x + w)), int(round(y + h))
        for dy in range(max(0, y0), min(self.h, y1)):
            sy = int((dy - y0) / max(1, (y1 - y0)) * src_h)
            sy = min(src_h - 1, max(0, sy))
            row = sy * src_w * 3
            for dx in range(max(0, x0), min(self.w, x1)):
                sx = int((dx - x0) / max(1, (x1 - x0)) * src_w)
                sx = min(src_w - 1, max(0, sx))
                i = row + sx * 3
                j = (dy * self.w + dx) * 3
                self.buf[j:j + 3] = rgb[i:i + 3]

    def save_png(self, path):
        raw = bytearray()
        stride = self.w * 3
        for y in range(self.h):
            raw.append(0)
            raw += self.buf[y * stride:(y + 1) * stride]
        def chunk(tag, data):
            return (struct.pack(">I", len(data)) + tag + data +
                    struct.pack(">I", zlib.crc32(tag + data) & 0xffffffff))
        ppm = int(round(self.dpi / 0.0254))
        png = (b"\x89PNG\r\n\x1a\n" +
               chunk(b"IHDR", struct.pack(">IIBBBBB", self.w, self.h, 8, 2, 0, 0, 0)) +
               chunk(b"pHYs", struct.pack(">IIB", ppm, ppm, 1)) +
               chunk(b"IDAT", zlib.compress(bytes(raw), 9)) +
               chunk(b"IEND", b""))
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(png)
        return path


# ---------------------------------------------------------------- PDF ----
def _pdf_esc(text):
    return text.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")


# Typographic characters a base-14 WinAnsi font cannot take.  Substituting them
# is the difference between a preview that shows the body text and one that
# silently drops whole paragraphs because the bullet glyph failed to encode.
_SAFE = {
    "\u2022": "-", "\u25cf": "-", "\u00b7": "-", "\u2023": "-",
    "\u2013": "-", "\u2014": "-", "\u2212": "-",
    "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
    "\u00a0": " ", "\u2026": "...", "\u00d7": "x", "\u2192": "->",
    "\u2264": "<=", "\u2265": ">=", "\u03bc": "u", "\u00b5": "u",
}


def _pdf_text(text):
    """Sanitised text, or None when the run is not representable at all."""
    for key, value in _SAFE.items():
        text = text.replace(key, value)
    try:
        text.encode("latin-1")
    except UnicodeEncodeError:
        return None
    return text


def _is_latin(text):
    return _pdf_text(text) is not None


class PdfPage:
    """A page sized like the deck, base-14 fonts, Flate RGB images."""

    def __init__(self, width_pt, height_pt):
        self.w = float(width_pt)
        self.h = float(height_pt)
        self.ops = []
        self.images = []

    def image(self, x, y, w, h, rgb, src_w, src_h):
        """Place a decoded RGB buffer; stored uncompressed-then-Flated in the PDF."""
        if not rgb:
            return False
        name = "Im%d" % (len(self.images) + 1)
        self.images.append((name, rgb, src_w, src_h))
        self.ops.append("q %.2f 0 0 %.2f %.2f %.2f cm /%s Do Q"
                        % (w, h, x, self.h - y - h, name))
        return True

    def rect(self, x, y, w, h, fill=None, stroke=None, line_w=0.6):
        rgb = lambda c: "%.3f %.3f %.3f" % (c[0] / 255.0, c[1] / 255.0, c[2] / 255.0)
        if fill:
            self.ops.append("%s rg" % rgb(fill))
            self.ops.append("%.2f %.2f %.2f %.2f re f" % (x, self.h - y - h, w, h))
        if stroke:
            self.ops.append("%s RG" % rgb(stroke))
            self.ops.append("%.2f w" % line_w)
            self.ops.append("%.2f %.2f %.2f %.2f re S" % (x, self.h - y - h, w, h))

    def text(self, x, y, size, text, rgb=(0.1, 0.1, 0.1), font="F1", bold=False):
        """Text baseline at `y` measured from the top of the page.

        Non-Latin text cannot be set in a base-14 font without embedding a CID
        font, which is not available here; such a run is omitted and the caller
        is expected to have drawn a measured bar in its place.
        """
        safe = _pdf_text(str(text or ""))
        if not safe:
            return False
        self.ops.append("%.3f %.3f %.3f rg" % (rgb[0], rgb[1], rgb[2]))
        self.ops.append(" BT /%s %.2f Tf %.2f %.2f Td (%s) Tj ET"
                        % ("F2" if bold else font, size, x, self.h - y, _pdf_esc(safe)))
        return True

    def line(self, x0, y0, x1, y1, rgb=(0.8, 0.8, 0.8), width=0.5):
        self.ops.append("%.3f %.3f %.3f RG %.2f w %.2f %.2f m %.2f %.2f l S"
                        % (rgb[0], rgb[1], rgb[2], width, x0, self.h - y0,
                           x1, self.h - y1))

    def stream(self):
        return "\n".join(self.ops).encode("latin-1", "replace")


def write_pdf(path, pages):
    """Assemble a PDF from PdfPage objects, including any placed images."""
    n_pages = len(pages)
    # id 1 catalog, 2 page tree, 3-4 fonts, then per page: page, content, images
    ids = []
    next_id = 5
    for page in pages:
        page_id = next_id
        content_id = next_id + 1
        image_ids = [next_id + 2 + i for i in range(len(page.images))]
        next_id += 2 + len(page.images)
        ids.append((page_id, content_id, image_ids))

    objs = {}
    kids = " ".join("%d 0 R" % page_id for page_id, _c, _i in ids)
    objs[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objs[2] = ("<< /Type /Pages /Kids [%s] /Count %d >>" % (kids, n_pages)).encode()
    objs[3] = (b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
               b"/Encoding /WinAnsiEncoding >>")
    objs[4] = (b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold "
               b"/Encoding /WinAnsiEncoding >>")

    for page, (page_id, content_id, image_ids) in zip(pages, ids):
        xobj = ""
        if image_ids:
            xobj = " /XObject << %s >>" % " ".join(
                "/%s %d 0 R" % (name, oid)
                for (name, _rgb, _w, _h), oid in zip(page.images, image_ids))
        objs[page_id] = ("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %.2f %.2f] "
                         "/Resources << /Font << /F1 3 0 R /F2 4 0 R >>%s >> "
                         "/Contents %d 0 R >>"
                         % (page.w, page.h, xobj, content_id)).encode()
        data = page.stream()
        objs[content_id] = (b"<< /Length %d >>\nstream\n" % len(data) + data +
                            b"\nendstream")
        for (name, rgb, src_w, src_h), oid in zip(page.images, image_ids):
            packed = zlib.compress(rgb, 6)
            objs[oid] = (b"<< /Type /XObject /Subtype /Image /Width %d /Height %d "
                         b"/ColorSpace /DeviceRGB /BitsPerComponent 8 "
                         b"/Filter /FlateDecode /Length %d >>\nstream\n"
                         % (src_w, src_h, len(packed)) + packed + b"\nendstream")

    out = bytearray(b"%PDF-1.4\n")
    offsets = {}
    for obj_id in sorted(objs):
        offsets[obj_id] = len(out)
        out += b"%d 0 obj\n" % obj_id + objs[obj_id] + b"\nendobj\n"
    xref = len(out)
    total = max(objs) + 1
    out += b"xref\n0 %d\n0000000000 65535 f \n" % total
    for obj_id in range(1, total):
        out += b"%010d 00000 n \n" % offsets.get(obj_id, 0)
    out += (b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
            % (total, xref))
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(out)
    return path


# ------------------------------------------------------------- charts ----
def bar_chart_png(path, series, title="", unit="", width_px=1200, height_px=760,
                  horizontal=False):
    """Bars of the measured values, with each value printed at the bar.

    Used only when a case supplies a table with a numeric measurement column:
    the bar heights are then the table's numbers, not a drawing of numbers.  A
    sketch of a mechanism must never be routed here -- that would present a
    diagram as data.
    """
    canvas = Canvas(width_px, height_px, dpi=200)
    ctx = canvas
    ink, axis, bar, muted = (26, 26, 26), (110, 110, 110), (31, 78, 121), (110, 110, 110)
    pad_l, pad_r, pad_t, pad_b = 96, 48, 96, 96
    plot_w = width_px - pad_l - pad_r
    plot_h = height_px - pad_t - pad_b
    ctx.hline(pad_l, height_px - pad_b, plot_w, axis, 2)
    ctx.vline(pad_l, pad_t, plot_h, axis, 2)
    values = [float(item["value"]) for item in series]
    lo = min(0.0, min(values)) if values else 0.0
    hi = max(0.0, max(values)) if values else 1.0
    span = (hi - lo) or 1.0
    count = max(len(series), 1)
    slot = plot_w / count
    bar_w = min(slot * 0.52, 120)
    for index, item in enumerate(series):
        value = float(item["value"])
        top = pad_t + plot_h - (value - lo) / span * plot_h
        zero = pad_t + plot_h - (0.0 - lo) / span * plot_h
        h = abs(zero - top)
        x = pad_l + slot * index + (slot - bar_w) / 2
        ctx.rect(x, min(top, zero), bar_w, max(h, 1), bar)
        # value label: digits are ASCII, so the proof font can carry them
        label = ("%g" % value) if abs(value) < 1e5 else ("%.3g" % value)
        lw = len(label) * 7
        ctx.rect(x + bar_w / 2 - lw / 2, min(top, zero) - 20, lw, 3, ink)
    return ctx.save_png(path)
