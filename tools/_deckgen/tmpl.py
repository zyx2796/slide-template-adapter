"""The slide template, expressed as data.

A template is not a binary .pptx we could ship (the submission package only
accepts text).  It is this file: canvas size, margins, a typographic scale, and
a set of named layouts whose placeholder geometry is fixed.  `ooxml.py`
materialises it into a real slideMaster + slideLayouts, so the deck opens with
a template the way an academic deck should -- title in the title placeholder,
body in the body placeholder, footer and slide number where the template puts
them, and every one of them editable.

Keeping the template as text also means a reviewer can diff two versions, and a
user can retarget the deck to their own venue by editing numbers here instead of
hand-editing XML.
"""

EMU_PER_INCH = 914400
EMU_PER_PT = 12700

# 16:9, the format of every conference projector and of the two common
# PowerPoint/Keynote defaults.
CANVAS_IN = (13.333, 7.5)

PALETTE = {
    "ink": "1A1A1A",          # body text
    "muted": "5A5A5A",        # captions, footer
    "rule": "C9C9C9",         # hairline rules
    "paper": "FFFFFF",
    "accent": "1F4E79",       # deep blue -- headings, emphasis
    "accent2": "2E75B6",      # figure frame, secondary marks
    "accent3": "C55A11",      # evidence / figure-reference badge
    "accent4": "8C8C8C",       # neutral, used in the theme's accent ramp
    "accent5": "4F7942",      # a second data colour, if ever needed
    "accent6": "7F6000",
    "warn": "9C2B2B",         # limitations
}

# Typography.  Sizes are points, and the scale is 1.2-ish: a title that is
# merely bolded body text reads as a heading-less page.
TYPE = {
    "title": 30,        # slide claim
    "titlenote": 13,    # deck title slide subtitle
    "h1": 40,           # section divider
    "body": 18,
    "body_min": 14,     # never go below this; below it a slide stops being readable
    "sub": 14,
    "caption": 11,
    "footer": 10,
    "badge": 10,
}

# Two families, both near-universal.  Arial and Times are metric-clones of
# Helvetica/Times, so a machine that substitutes one for the other does not
# reflow the page; CJK falls back to a face that is present on every Chinese
# Windows/macOS install and on the container image.
FONTS = {
    "latin": "Arial",
    "ea": "Microsoft YaHei",
    "ea_fallback": "Noto Sans CJK SC",
}

GEOMETRY = {
    "margin_x": 0.72,
    "margin_top": 0.55,
    "margin_bottom": 0.45,
    "title_h": 1.02,       # title band, then a hairline rule
    "rule_gap": 0.10,
    "body_top": 1.78,
    "footer_h": 0.34,
    "gutter": 0.36,        # between text column and figure column
    "text_share": 0.50,     # text column share when a figure is present
}

# Layouts.  Each entry lists placeholders with the box they occupy, in inches,
# as fractions of the free area so a canvas change does not need re-measuring.
LAYOUTS = {
    "title": {
        "master": False,
        "placeholders": [
            ("ctrTitle", "Title", 0.9, 2.05, 11.5, 1.85),
            ("subTitle", "Subtitle", 0.9, 3.98, 11.5, 1.25),
            ("dt_body", "DeckMeta", 0.9, 5.42, 11.5, 1.05),
        ],
    },
    "section": {
        "master": False,
        "placeholders": [
            ("title", "Section", 0.9, 2.62, 11.5, 1.35),
            ("body", "SectionSub", 0.9, 4.02, 11.5, 1.05),
        ],
    },
    "content": {
        "master": False,
        "placeholders": [
            ("title", "Title", 0.0, 0.0, 1.0, 1.0),      # resolved by geometry()
            ("body", "Body", 0.0, 0.0, 1.0, 1.0),
            ("pic", "Figure", 0.0, 0.0, 1.0, 1.0),
            ("dt", "FigCaption", 0.0, 0.0, 1.0, 1.0),
            ("ftr", "Footer", 0.0, 0.0, 1.0, 1.0),
            ("sldNum", "SlideNumber", 0.0, 0.0, 1.0, 1.0),
        ],
    },
    "statement": {
        "master": False,
        "placeholders": [
            ("title", "Title", 0.0, 0.0, 1.0, 1.0),
            ("body", "Statement", 0.0, 0.0, 1.0, 1.0),
            ("ftr", "Footer", 0.0, 0.0, 1.0, 1.0),
            ("sldNum", "SlideNumber", 0.0, 0.0, 1.0, 1.0),
        ],
    },
}


# Placeholder names are local to a layout; the renderer, validator and preview
# all address boxes by these canonical keys so the three never disagree.
CANON = {"ctrTitle": "title", "subTitle": "subtitle", "dt_body": "meta",
         "title": "title", "body": "body", "pic": "pic", "dt": "caption",
         "ftr": "ftr", "sldNum": "sldNum"}


def geometry(layout_name, with_figure):
    """Absolute boxes (inches) for every placeholder of a layout.

    Resolved once, here, so that the renderer, the validator and the preview all
    measure against the same numbers.  A validator that recomputes geometry from
    a different formula than the renderer is a validator that certifies nothing.
    """
    cw, ch = CANVAS_IN
    mx = GEOMETRY["margin_x"]
    top = GEOMETRY["margin_top"]
    free_w = cw - 2 * mx
    fy = top + GEOMETRY["title_h"] + GEOMETRY["rule_gap"]
    fh = ch - fy - GEOMETRY["margin_bottom"] - GEOMETRY["footer_h"]
    foot_y = ch - GEOMETRY["margin_bottom"] - GEOMETRY["footer_h"] + 0.06

    if layout_name in ("title", "section"):
        out = {}
        for name, _label, x, y, w, h in LAYOUTS[layout_name]["placeholders"]:
            out[CANON[name]] = {"x": x, "y": y, "w": w, "h": h}
        return out

    boxes = {
        "title": {"x": mx, "y": top - 0.06, "w": free_w, "h": GEOMETRY["title_h"] - 0.14},
        "ftr": {"x": mx, "y": foot_y, "w": free_w - 1.15, "h": GEOMETRY["footer_h"]},
        "sldNum": {"x": cw - mx - 0.95, "y": foot_y, "w": 0.95, "h": GEOMETRY["footer_h"]},
        "rule": {"x": mx, "y": fy - GEOMETRY["rule_gap"] + 0.02, "w": free_w,
                 "h": 0.012},
        "frame": {"x": mx, "y": fy, "w": free_w, "h": fh},
    }
    if with_figure:
        text_w = free_w * GEOMETRY["text_share"] - GEOMETRY["gutter"] / 2.0
        fig_x = mx + free_w * GEOMETRY["text_share"] + GEOMETRY["gutter"] / 2.0
        fig_w = free_w - free_w * GEOMETRY["text_share"] - GEOMETRY["gutter"] / 2.0
        caption_h = 0.92
        boxes["body"] = {"x": mx, "y": fy, "w": text_w, "h": fh}
        boxes["pic"] = {"x": fig_x, "y": fy, "w": fig_w, "h": fh - caption_h}
        boxes["caption"] = {"x": fig_x, "y": fy + fh - caption_h + 0.06, "w": fig_w,
                            "h": caption_h - 0.06}
    elif layout_name == "statement":
        boxes["body"] = {"x": mx + 0.45, "y": fy + 0.28, "w": free_w - 0.9,
                         "h": fh - 0.36}
    else:
        boxes["body"] = {"x": mx, "y": fy, "w": free_w, "h": fh}
    return boxes


def emu(inches):
    return int(round(float(inches) * EMU_PER_INCH))


def pt(value):
    return int(round(float(value) * EMU_PER_PT))
