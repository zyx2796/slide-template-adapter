#!/usr/bin/env python3
"""Make a synthetic .pptx template (master + 4 layouts + theme, no slides).

The point is a fixture: the adapter and its tests need a real package whose
master/layout/theme chain can be inspected and hashed, without shipping any
organizer material.  Everything it writes is generated here, so it is safe to
redistribute.  It is *not* a case input and it is not an answer.

    python tools/mk_template.py work/template_169.pptx --aspect 16:9
    python tools/mk_template.py work/template_43.pptx --aspect 4:3 --accent 8C1B2F
"""
import argparse
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "resources"))

from _deckgen import ooxml, tmpl  # noqa: E402
import tpl_pack  # noqa: E402


def build(out_path, aspect="16:9", accent=None, paper=None, ink=None):
    width, height = (13.333, 7.5) if aspect == "16:9" else (10.0, 7.5)
    tmpl.CANVAS_IN = (width, height)
    scale = width / 13.333
    for name in ("title", "section"):
        tmpl.LAYOUTS[name]["placeholders"] = [
            (kind, label, x * scale, y, w * scale, h)
            for kind, label, x, y, w, h in tmpl.LAYOUTS[name]["placeholders"]]
    tmpl.GEOMETRY["margin_x"] = 0.72 * scale
    if accent:
        tmpl.PALETTE["accent"] = "#" + accent.lstrip("#")
    if paper:
        tmpl.PALETTE["paper"] = "#" + paper.lstrip("#")
    if ink:
        tmpl.PALETTE["ink"] = "#" + ink.lstrip("#")

    deck = ooxml.Deck(title="Synthetic academic template", author="tpl-skill fixture")
    deck.add_slide({"layout": "title", "title": "Template title", "chips": [],
                    "notes": ""})
    tmp = os.path.join(tempfile.mkdtemp(prefix="tplgen-"), "seed.pptx")
    deck.write(tmp, when="2026-01-01T00:00:00Z")

    parts = tpl_pack.read_parts(tmp)
    parts = tpl_pack._remove_slides(parts)
    tpl_pack._presentation(parts, [])
    tpl_pack._content_types(parts)
    tpl_pack._app_props(parts, 0)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    import zipfile
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in ["[Content_Types].xml"] + sorted(n for n in parts if n != "[Content_Types].xml"):
            zf.writestr(name, parts[name])
    return out_path


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--aspect", default="16:9", choices=["16:9", "4:3"])
    ap.add_argument("--accent", default=None)
    ap.add_argument("--paper", default=None)
    ap.add_argument("--ink", default=None)
    args = ap.parse_args(argv)
    path = build(args.out, args.aspect, args.accent, args.paper, args.ink)
    print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
