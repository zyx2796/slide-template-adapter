#!/usr/bin/env python3
"""Fill a template's own placeholders with page content.

Two rules decide everything here.

1. **Bind to the layout placeholder, not to a coordinate.**  A title goes into
   the placeholder whose ``ph`` is ``title``; a figure goes into ``ph type="pic"``
   with the layout's own index.  Geometry and type come from the layout and the
   master unless a measured overflow forces an override, and every override is
   written down.
2. **Content gives way before type does.**  When a block does not fit, bullets
   are cut first (never strengthened), then the title is shortened, then the
   size drops toward the template's own size and stops at a floor.  A page that
   only fits below the floor is reported as an overflow, not quietly shrunk.
"""
import io
import os
import re
import struct

from pptlib import textfit

PT_PER_IN = 72.0
EMU_IN = 914400.0

# Floors are the honest minimum for a projected academic slide.  A template
# that already asks for less is respected in ``floor_of`` (never raised above
# the inherited size).
FLOOR = {"title": 24.0, "body": 14.0, "caption": 11.0, "footer": 10.0, "meta": 12.0}
INSETS = {"l": 7.2, "r": 7.2, "t": 3.6, "b": 3.6}   # 0.1 in / 0.05 in in points


# ---------------------------------------------------------------- helpers
def px_of(path_or_bytes):
    """(width_px, height_px) of a PNG or JPEG without any third-party library."""
    blob = path_or_bytes
    if isinstance(blob, str):
        blob = open(blob, "rb").read()
    if blob[:8] == b"\x89PNG\r\n\x1a\n":
        width, height = struct.unpack(">II", blob[16:24])
        return int(width), int(height)
    if blob[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(blob):
            if blob[i] != 0xFF:
                i += 1
                continue
            marker = blob[i + 1]
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB):
                height, width = struct.unpack(">HH", blob[i + 5:i + 9])
                return int(width), int(height)
            length = struct.unpack(">H", blob[i + 2:i + 4])[0]
            i += 2 + length
    return None


def box_pt(box):
    return (box["w"] / EMU_IN * PT_PER_IN, box["h"] / EMU_IN * PT_PER_IN)


def text_width_pt(box):
    width, height = box_pt(box)
    return max(width - INSETS["l"] - INSETS["r"], 24.0), max(height - INSETS["t"] - INSETS["b"], 18.0)


def floor_of(kind, inherited):
    base = FLOOR.get(kind, 12.0)
    return min(base, inherited)


def trim_quote(text, limit=190):
    """Shorten a verbatim sentence to a leading fragment, on a word boundary.

    The fragment stays a substring of the source sentence, which is what makes
    the evidence check ``exact`` rather than ``rewritten``.
    """
    text = textfit.clean(text)
    # a line-wrapped CJK source gains spaces at the break; they are not content
    text = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", text)
    if len(text) <= limit:
        return text
    cut = text[:limit]
    for sep in (". ", "; ", ", ", " — ", "—"):
        pos = cut.rfind(sep)
        if pos > limit * 0.55:
            return cut[:pos + (1 if sep.startswith(".") else 0)].strip()
    pos = cut.rfind(" ")
    return cut[:pos].strip() if pos > 0 else cut.strip()


def fit_title_text(text, width_pt, size_pt, min_words=4):
    """Shorten a title until it wraps to one line at ``size_pt``.

    A title that wraps is not a title: on a real template it collides with the
    body it was supposed to introduce.  The cut is on a word boundary and keeps
    the claim's leading words, so the page still states the finding.
    """
    text = textfit.clean(text)
    if not text:
        return text
    if len(textfit.wrap(text, width_pt, size_pt)) <= 1:
        return text
    words = text.split()
    if len(words) <= min_words:
        # CJK titles have no spaces to cut on: shorten by characters instead
        body = text
        while len(body) > 8 and len(textfit.wrap(body, width_pt, size_pt)) > 1:
            body = body[:-1]
        return body.rstrip("，,；;。.:：、 ")
    dangling = {"and", "or", "but", "with", "for", "of", "to", "in", "at", "by", "from",
                "that", "which", "while", "as", "the", "a", "an", "on", "versus", "vs"}
    while len(words) > min_words:
        words = words[:-1]
        while len(words) > min_words and words[-1].lower().strip(",;:—-") in dangling:
            words = words[:-1]
        candidate = " ".join(words).rstrip(",;:—-")
        if len(textfit.wrap(candidate, width_pt, size_pt)) <= 1:
            return candidate
    return " ".join(words)


def shorten_title(text, limit):
    text = textfit.clean(text)
    # a line-wrapped CJK source gains spaces at the break; they are not content
    text = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", text)
    if len(text) <= limit:
        return text
    words = text.split()
    out = []
    for word in words:
        if len(" ".join(out + [word])) > limit:
            break
        out.append(word)
    return " ".join(out) or text[:limit]


# ---------------------------------------------------------------- image fit
def contain_box(box, img_w, img_h):
    """Largest centred rect with the image's aspect inside ``box`` (EMU)."""
    target = box["w"] / float(box["h"] or 1)
    source = img_w / float(img_h or 1)
    if source >= target:
        width = box["w"]
        height = int(round(width / source))
    else:
        height = box["h"]
        width = int(round(height * source))
    return {"x": box["x"] + (box["w"] - width) // 2,
            "y": box["y"] + (box["h"] - height) // 2,
            "w": width, "h": height}


def image_plan(box, img_w, img_h, tolerance=0.02):
    """Decide between inheriting the placeholder box and an explicit contain box."""
    box_aspect = box["w"] / float(box["h"] or 1)
    img_aspect = img_w / float(img_h or 1)
    drift = abs(img_aspect - box_aspect) / box_aspect
    if drift <= tolerance:
        return {"box": None, "mode": "inherit", "drift": round(drift, 4)}
    inner = contain_box(box, img_w, img_h)
    return {"box": inner, "mode": "contain", "drift": round(drift, 4),
            "fill_ratio": round((inner["w"] * inner["h"]) /
                                float(box["w"] * box["h"] or 1), 3)}


# ---------------------------------------------------------------- fit report
class FitLog(object):
    def __init__(self):
        self.rows = []

    def add(self, slide, placeholder, kind, inherited, used, action, detail=""):
        self.rows.append({"slide": slide, "placeholder": placeholder, "kind": kind,
                          "inherited_pt": round(inherited, 1) if inherited else None,
                          "used_pt": round(used, 1) if used else None,
                          "action": action, "detail": detail})

    def overrides(self):
        return [r for r in self.rows if r["action"] not in ("inherit", "inherit-empty")]

    def summary(self):
        return {"placeholders": len(self.rows), "inherited": len(
            [r for r in self.rows if r["action"].startswith("inherit")]),
            "overrides": len(self.overrides()),
            "overflow": len([r for r in self.rows if r["action"] == "overflow"])}


def fit_block(paras, box, inherited, kind, min_bullets=1, slide=0, name="",
              log=None, allow_shrink=True):
    """Fit paragraphs into a placeholder box; returns (paras, size, action, note).

    Order: keep inherited size -> cut paragraphs down to ``min_bullets`` ->
    shrink to the floor.  Cutting first is deliberate: a bullet that has to go
    is a content decision, and it is visible in the log.
    """
    width, height = text_width_pt(box)
    floor = floor_of(kind, inherited)
    paras = [p for p in paras if (p.get("text") or "").strip()]
    if not paras:
        if log:
            log.add(slide, name, kind, inherited, inherited, "inherit-empty")
        return [], inherited, "inherit-empty", ""

    ok, need = textfit.fits(paras, width, height, inherited,
                            sub_size_pt=max(inherited - 1.5, floor - 1.0))
    if ok:
        if log:
            log.add(slide, name, kind, inherited, inherited, "inherit",
                    "need %.0f / box %.0f pt" % (need, height))
        return paras, inherited, "inherit", ""

    cut = list(paras)
    while len(cut) > min_bullets and not textfit.fits(
            cut, width, height, inherited, sub_size_pt=max(inherited - 1.5, floor - 1.0))[0]:
        cut.pop()
    ok, need = textfit.fits(cut, width, height, inherited,
                            sub_size_pt=max(inherited - 1.5, floor - 1.0))
    if ok:
        if log:
            log.add(slide, name, kind, inherited, inherited, "cut-to-%d" % len(cut),
                    "dropped %d paragraph(s) to keep inherited size" % (len(paras) - len(cut)))
        return cut, inherited, "cut", "%d bullet(s) dropped" % (len(paras) - len(cut))

    if not allow_shrink:
        if log:
            log.add(slide, name, kind, inherited, inherited, "overflow", "shrink disabled")
        return cut, inherited, "overflow", "did not fit at inherited size"

    size, need = textfit.fit_size(cut, width, height, inherited - 0.5, floor)
    if size is not None:
        if log:
            log.add(slide, name, kind, inherited, size, "shrink",
                    "need %.0f / box %.0f pt at %.1f" % (need, height, size))
        return cut, size, "shrink", ""

    size, need = textfit.fit_size(cut, width, height, floor, floor)
    if size is not None:
        if log:
            log.add(slide, name, kind, inherited, size, "at-floor",
                    "need %.0f / box %.0f pt" % (need, height))
        return cut, size, "at-floor", ""
    if log:
        log.add(slide, name, kind, inherited, None, "overflow",
                "needs %.0f pt height at floor %.0f, box is %.0f" % (need, floor, height))
    return cut, inherited, "overflow", "still overflows at %.0f pt" % floor


# ---------------------------------------------------------------- binding
def _first(layout, kind, used):
    for ph in layout.get("placeholders", []):
        key = (ph["type"], ph["idx"])
        if ph["kind"] == kind and key not in used:
            return ph
    return None


def _caption_slot(layout, used):
    for ph in layout.get("placeholders", []):
        key = (ph["type"], ph["idx"])
        if key in used:
            continue
        name = (ph.get("name") or "").lower()
        if ph["kind"] == "body" and ("caption" in name or "source" in name or "note" in name):
            return ph
    return None


def _body_slots(layout, used):
    return [ph for ph in layout.get("placeholders", [])
            if ph["kind"] == "body" and (ph["type"], ph["idx"]) not in used]


def _donor_placeholder(template, kind):
    for layout in template.get("layouts", []):
        for ph in layout.get("placeholders", []):
            if ph["kind"] == kind and (ph.get("box") or {}).get("w"):
                return ph
    return None


def content_bounds(layout):
    """Union of the layout's content placeholders, minus a small safety ring."""
    boxes = [p["box"] for p in layout.get("placeholders", [])
             if p["kind"] in ("body", "picture", "table") and p["box"]["w"] and p["box"]["h"]]
    if not boxes:
        boxes = [p["box"] for p in layout.get("placeholders", []) if p["box"]["w"]]
    if not boxes:
        return {"x": int(0.5 * EMU_IN), "y": int(0.5 * EMU_IN),
                "w": int(12 * EMU_IN), "h": int(6 * EMU_IN)}
    x0 = min(b["x"] for b in boxes)
    y0 = min(b["y"] for b in boxes)
    x1 = max(b["x"] + b["w"] for b in boxes)
    y1 = max(b["y"] + b["h"] for b in boxes)
    pad = int(0.05 * EMU_IN)
    return {"x": x0 + pad, "y": y0, "w": x1 - x0 - 2 * pad, "h": y1 - y0 - pad}


def _paras(texts, size=None, bullet=True, colour=None):
    out = []
    for text in texts:
        if not str(text or "").strip():
            continue
        para = {"text": text, "lvl": 0}
        if size:
            para["sz"] = size
        if colour:
            para["colour"] = colour
        if not bullet:
            para["bullet"] = "none"
        out.append(para)
    return out


def build_slides(plan, template, media, opts=None):
    """Turn a page plan into ``tpl_pack`` build specs.

    ``template`` is the dict from ``tpl_read.inspect``.  ``media`` maps a figure
    id to {"bytes", "ext", "px": (w, h)}.  Returns (slides, report).
    """
    opts = opts or {}
    layouts = [l for l in template.get("layouts", []) if l.get("readable", True)]
    log = FitLog()
    slides, page_rows = [], []
    footer_text = opts.get("footer") or template.get("deck_title") or ""
    for page in plan.get("slides", []):
        index = page["index"]
        want = page.get("layout_want") or _want_for(page)
        layout = page.get("layout")
        if layout is None:
            from tpl_read import layout_choice
            layout = layout_choice(layouts, want)
        if layout is None:
            page_rows.append({"index": index, "error": "no layout in template"})
            continue
        spec, row = _one_page(page, layout, template, media, log, footer_text, opts)
        slides.append(spec)
        page_rows.append(row)
    report = {"fit": log.summary(), "overrides": log.overrides(),
              "pages": page_rows, "layouts_used": sorted({s["layout_part"] for s in slides})}
    return slides, report


def _want_for(page):
    role = page.get("role")
    if role in ("title", "section"):
        return role
    if page.get("figure"):
        return "content_pic"
    if role in ("limitation", "conclusion", "question"):
        return "statement"
    return "content"


def _one_page(page, layout, template, media, log, footer_text, opts):
    index = page["index"]
    used = set()
    shapes = []
    row = {"index": index, "role": page.get("role"), "layout": layout.get("name"),
           "layout_part": layout["part"], "bound": {}, "notes": bool(page.get("notes"))}
    title_ph = _first(layout, "title", used)
    caption_ph = None
    pic_ph = _first(layout, "picture", used)
    body_ph = _first(layout, "body", used)
    min_font = float(opts.get("min_font_pt") or 0)

    # ---- title -------------------------------------------------------
    if title_ph:
        used.add((title_ph["type"], title_ph["idx"]))
        text = page.get("claim") or page.get("title") or ""
        width_pt, _height_pt = text_width_pt(title_ph["box"])
        inherited = title_ph["size_pt"]
        text = fit_title_text(text, width_pt, inherited)
        paras = [{"text": text}]
        paras, size, action, note = fit_block(
            paras, title_ph["box"], inherited, "title", slide=index,
            name=title_ph.get("name") or "title", log=log)
        if not paras:
            paras = [{"text": text or " "}]
        if size < inherited:
            paras = [{"text": para["text"], "sz": size} for para in paras]
        shapes.append({"kind": "ph", "ph_type": title_ph["type"], "ph_idx": title_ph["idx"],
                       "name": title_ph.get("name") or "Title",
                       "paragraphs": paras, "no_bullet": True,
                       "autofit": "none" if action in ("inherit", "inherit-empty") else None})
        row["bound"]["title"] = {"text": text, "size": size, "action": action}

    # ---- body --------------------------------------------------------
    bullets = page.get("bullets") or []
    if body_ph and bullets:
        used.add((body_ph["type"], body_ph["idx"]))
        paras = _paras(bullets)
        paras, size, action, note = fit_block(
            paras, body_ph["box"], body_ph["size_pt"], "body",
            min_bullets=page.get("min_bullets", 2), slide=index,
            name=body_ph.get("name") or "body", log=log)
        if size < body_ph["size_pt"]:
            for para in paras:
                para["sz"] = size
        shapes.append({"kind": "ph", "ph_type": body_ph["type"], "ph_idx": body_ph["idx"],
                       "name": body_ph.get("name") or "Body", "paragraphs": paras,
                       "anchor": "t"})
        row["bound"]["body"] = {"count": len(paras), "size": size, "action": action}

    # ---- figure ------------------------------------------------------
    figure = page.get("figure")
    media_item = media.get(figure.get("id")) if figure else None
    if figure and pic_ph:
        used.add((pic_ph["type"], pic_ph["idx"]))
        if media_item and media_item.get("px"):
            img_w, img_h = media_item["px"]
            fit = image_plan(pic_ph["box"], img_w, img_h)
            shapes.append({"kind": "pic", "ph_type": pic_ph["type"],
                           "ph_idx": pic_ph["idx"], "name": figure.get("label") or "Figure",
                           "box": fit["box"], "media": media_item["bytes"],
                           "media_key": figure.get("id"),
                           "media_ext": media_item.get("ext") or "png",
                           "descr": "%s — %s" % (figure.get("label") or "Figure",
                                                 figure.get("locator") or "")})
            row["bound"]["picture"] = {"mode": fit["mode"], "drift": fit["drift"],
                                       "px": [img_w, img_h],
                                       "fill_ratio": fit.get("fill_ratio")}
        else:
            row["bound"]["picture"] = {"mode": "missing", "detail": figure.get("locator")}

    # ---- caption -----------------------------------------------------
    if figure:
        caption_text = "%s · %s" % (figure.get("label") or "Figure",
                                    figure.get("locator") or "")
        caption_ph = _caption_slot(layout, used) or (_first(layout, "body", used) if not bullets else None)
        if caption_ph:
            used.add((caption_ph["type"], caption_ph["idx"]))
            paras = [{"text": caption_text, "bullet": "none"}]
            paras, size, action, _note = fit_block(
                paras, caption_ph["box"], caption_ph["size_pt"], "caption",
                slide=index, name=caption_ph.get("name") or "caption", log=log)
            if size < caption_ph["size_pt"]:
                for para in paras:
                    para["sz"] = size
            shapes.append({"kind": "ph", "ph_type": caption_ph["type"],
                           "ph_idx": caption_ph["idx"],
                           "name": caption_ph.get("name") or "Caption", "paragraphs": paras})
            row["bound"]["caption"] = {"text": caption_text, "size": size}
        else:
            bounds = content_bounds(layout)
            box = {"x": bounds["x"], "y": bounds["y"] + bounds["h"] - int(0.42 * EMU_IN),
                   "w": bounds["w"], "h": int(0.36 * EMU_IN)}
            size = 11.0 if min_font < 11.0 else max(11.0, min_font)
            shapes.append({"kind": "text", "name": "Caption (bounded)",
                           "box": box,
                           "paragraphs": [{"text": caption_text, "sz": size,
                                           "bullet": "none"}]})
            row["bound"]["caption"] = {"text": caption_text, "size": size,
                                       "bounded": True}

    # ---- footer / slide number --------------------------------------
          # a divider layout often omits them; the deck still needs them, so the
    # geometry is borrowed from the first layout in the template that has it
    for kind, payload in (("footer", footer_text), ("slidenum", str(index))):
        if page.get("role") == "title":
            continue          # a cover carries neither footer nor number
        ph = _first(layout, kind, used)
        if ph is None:
            donor = _donor_placeholder(template, kind)
            if donor is None:
                continue
            if kind == "footer":
                shapes.append({"kind": "text", "name": "Footer (bounded)",
                               "box": donor["box"],
                               "paragraphs": [{"text": payload, "bullet": "none"}]})
            else:
                shapes.append({"kind": "fld", "ph_type": None, "ph_idx": None,
                               "field": "slidenum", "name": "Slide Number (bounded)",
                               "box": donor["box"], "size_pt": None, "align": "r"})
            row["bound"][kind] = "bounded"
            continue
        used.add((ph["type"], ph["idx"]))
        if kind == "footer":
            size = ph["size_pt"]
            shapes.append({"kind": "ph", "ph_type": ph["type"], "ph_idx": ph["idx"],
                           "name": ph.get("name") or "Footer",
                           "paragraphs": [{"text": payload, "bullet": "none", "sz": None}],
                           "no_bullet": True})
        else:
            shapes.append({"kind": "fld", "ph_type": ph["type"], "ph_idx": ph["idx"],
                           "field": "slidenum", "name": ph.get("name") or "Slide Number",
                           "size_pt": None, "align": "r"})
        row["bound"][kind] = True

    # ---- subtitle (title layout) ------------------------------------
    if page.get("role") == "title":
        for ph in _body_slots(layout, used):
            used.add((ph["type"], ph["idx"]))
            text = page.get("subtitle") or ""
            paras = [{"text": text, "bullet": "none"}]
            paras, size, action, _note = fit_block(
                paras, ph["box"], ph["size_pt"], "meta", slide=index,
                name=ph.get("name") or "subtitle", log=log)
            if size < ph["size_pt"]:
                paras = [{"text": text, "sz": size, "bullet": "none"}]
            shapes.append({"kind": "ph", "ph_type": ph["type"], "ph_idx": ph["idx"],
                           "name": ph.get("name") or "Subtitle", "paragraphs": paras})
            row["bound"]["subtitle"] = {"text": text, "size": size}
            break

    spec = {"layout_part": layout["part"], "name": page.get("claim") or page.get("role"),
            "shapes": shapes, "notes": page.get("notes") or ""}
    return spec, row
