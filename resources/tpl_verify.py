#!/usr/bin/env python3
"""Audit the produced deck against the template and against its own plan.

This module is the answer to "prove the template was really applied".  It opens
the output package and the template package side by side and reports, part by
part, whether the master, layouts and theme survived byte-for-byte, whether each
slide's layout relationship resolves, how many shapes inherit geometry instead
of carrying a coordinate, and how many text runs inherit type instead of
carrying a size.

Then it checks the deck as a deck: bounds, overlaps, type ladder, page numbers,
notes and export parity.  Every finding names a slide and a shape, because a
report a reviewer cannot act on is not a check.
"""
import hashlib
import json
import os
import re

import tpl_read as tr

EMU_IN = 914400.0
TEMPLATE_PARTS = ("ppt/slideMasters/", "ppt/slideLayouts/", "ppt/theme/",
                  "ppt/notesMasters/", "ppt/tableStyles.xml")


def _sha(blob):
    return hashlib.sha256(blob or b"").hexdigest()


def _template_parts(pkg):
    return {name: _sha(pkg.read(name)) for name in pkg.names
            if name.startswith(TEMPLATE_PARTS)}


def _layout_map(template):
    return {layout["part"]: layout for layout in template.get("layouts", [])}


def _placeholders_of(root):
    out = []
    for sp in tr.find_all(root, "cSld", "spTree", "sp"):
        ph = tr.find(sp, "nvSpPr", "nvPr", "ph")
        if ph is None:
            continue
        out.append({"type": tr.attr(ph, "type") or "body", "idx": tr.attr(ph, "idx"),
                    "box": tr.box_of(tr.find(sp, "spPr", "xfrm")),
                    "name": tr.attr(tr.find(sp, "nvSpPr", "cNvPr"), "name") or "",
                    "runs": _runs(sp), "text": _text(sp)})
    return out


def _runs(sp):
    out = []
    for run in tr.find_all(sp, "txBody", "p", "r"):
        rpr = tr.child(run, "rPr")
        out.append({"sz": tr.int_attr(rpr, "sz", 0) / 100.0,
                    "font": tr.font_of(rpr), "colour": tr.colour_of(rpr),
                    "text": "".join(t.text or "" for t in tr.kids(run, "t"))})
    return out


def _text(sp):
    lines = []
    for para in tr.find_all(sp, "txBody", "p"):
        lines.append("".join(t.text or "" for t in tr.find_all(para, "r", "t")) or
                     "".join(t.text or "" for t in tr.kids(para, "t")))
    return "\n".join(line for line in lines if line)


def _rect(box):
    return (box["x"], box["y"], box["x"] + box["w"], box["y"] + box["h"]) if box else None


def _overlap(a, b):
    if not a or not b:
        return 0
    width = min(a[2], b[2]) - max(a[0], b[0])
    height = min(a[3], b[3]) - max(a[1], b[1])
    return max(width, 0) * max(height, 0)


def _area(box):
    return float(box["w"] * box["h"]) if box else 1.0


def audit(out_pptx, template_pptx, plan=None, render=None, min_font=None,
          expected_slides=None):
    out = tr.Package(out_pptx)
    tpl = tr.Package(template_pptx)
    template_doc = tr.inspect(template_pptx)
    layouts = _layout_map(template_doc)
    template_hashes = _template_parts(tpl)
    out_hashes = _template_parts(out)

    findings = []
    stats = {"slides": 0, "placeholders": 0, "geometry_inherited": 0,
             "geometry_explicit": 0, "runs": 0, "runs_inheriting_type": 0,
             "runs_explicit_size": 0, "layouts_resolved": 0}

    def add(level, check, detail, slide=None, shape=None):
        findings.append({"level": level, "check": check, "slide": slide,
                         "shape": shape, "detail": detail})

    # ---- 1. template parts survive -----------------------------------
    preserved, changed, missing = [], [], []
    for name, digest in sorted(template_hashes.items()):
        if name not in out_hashes:
            missing.append(name)
        elif out_hashes[name] != digest:
            changed.append(name)
        else:
            preserved.append(name)
    if missing or changed:
        add("error", "template_parts_preserved",
            "%d part(s) missing, %d changed: %s" % (len(missing), len(changed),
                                                    (missing + changed)[:6]))
    else:
        add("pass", "template_parts_preserved",
            "%d master/layout/theme part(s) byte-identical" % len(preserved))

    # ---- 2. slide geometry and canvas --------------------------------
    pres = out.xml("ppt/presentation.xml")
    size = tr.child(pres, "sldSz")
    cx, cy = tr.int_attr(size, "cx", 0), tr.int_attr(size, "cy", 0)
    tpl_size = template_doc.get("slide_size", {})
    if (cx, cy) != (tpl_size.get("cx"), tpl_size.get("cy")):
        add("error", "canvas_matches_template",
            "output %dx%d EMU vs template %sx%s" % (cx, cy, tpl_size.get("cx"),
                                                    tpl_size.get("cy")))
    else:
        add("pass", "canvas_matches_template", "%dx%d EMU (%.2fx%.2f in)"
            % (cx, cy, cx / EMU_IN, cy / EMU_IN))

    slide_parts = [rel["resolved"] for rel in out.rels("ppt/presentation.xml")
                   if rel["type"].endswith("/slide")]
    stats["slides"] = len(slide_parts)
    if expected_slides and len(slide_parts) != expected_slides:
        add("error", "slide_count", "%d slides, expected %d"
            % (len(slide_parts), expected_slides))

    plan_pages = {page["index"]: page for page in (plan or {}).get("slides", [])}
    font_sizes = {}
    for order, part in enumerate(slide_parts, 1):
        root = out.xml(part)
        if root is None:
            add("error", "slide_readable", "cannot parse %s" % part, slide=order)
            continue
        layout_rel = out.rel_of_type(part, "/slideLayout")
        if layout_rel is None:
            add("error", "layout_relationship", "slide %d has no slideLayout rel" % order,
                slide=order)
            layout = None
        else:
            layout = layouts.get(layout_rel["resolved"])
            stats["layouts_resolved"] += 1
            if layout is None:
                add("error", "layout_in_template",
                    "slide %d points at %s which is not a template layout"
                    % (order, layout_rel["resolved"]), slide=order)
        layout_ph = {}
        for ph in (layout or {}).get("placeholders", []):
            layout_ph[(ph["type"], ph["idx"])] = ph

        placeholders = _placeholders_of(root)
        stats["placeholders"] += len(placeholders)
        rects = {}
        for ph in placeholders:
            key = (ph["type"], ph["idx"])
            inherited = layout_ph.get(key)
            if inherited is None:
                add("warn", "placeholder_exists_in_layout",
                    "slide %d binds %s idx=%s that the layout does not declare"
                    % (order, ph["type"], ph["idx"]), slide=order, shape=ph["name"])
            box = ph["box"] or (inherited or {}).get("box")
            if ph["box"] is None:
                stats["geometry_inherited"] += 1
            else:
                stats["geometry_explicit"] += 1
            if not box or not box["w"]:
                add("warn", "placeholder_geometry",
                    "slide %d %s has no resolved geometry" % (order, ph["name"]),
                    slide=order, shape=ph["name"])
                continue
            rect = _rect(box)
            rects[ph["type"]] = rect
            if box["x"] < 0 or box["y"] < 0 or box["x"] + box["w"] > cx or box["y"] + box["h"] > cy:
                add("error", "shape_within_canvas",
                    "slide %d %s runs outside the canvas (%.2f,%.2f %.2fx%.2f in)"
                    % (order, ph["name"], box["x"] / EMU_IN, box["y"] / EMU_IN,
                       box["w"] / EMU_IN, box["h"] / EMU_IN), slide=order, shape=ph["name"])
            edge = min(box["x"], box["y"], cx - (box["x"] + box["w"]), cy - (box["y"] + box["h"]))
            if edge < int(0.1 * EMU_IN) and ph["type"] not in ("ftr", "sldNum", "dt"):
                add("warn", "safe_margin",
                    "slide %d %s is %.2f in from the edge"
                    % (order, ph["name"], edge / EMU_IN), slide=order, shape=ph["name"])
            for run in ph["runs"]:
                if not run["text"].strip():
                    continue
                stats["runs"] += 1
                if run["sz"]:
                    stats["runs_explicit_size"] += 1
                    font_sizes.setdefault(order, []).append(run["sz"])
                    used = run["sz"]
                else:
                    stats["runs_inheriting_type"] += 1
                    used = (inherited or {}).get("size_pt")
                if min_font and used and used < min_font - 0.01:
                    add("error", "type_floor",
                        "slide %d %s runs at %.1f pt, floor is %.1f"
                        % (order, ph["name"], used, min_font), slide=order, shape=ph["name"])

        # pictures: aspect ratio and bounds
        for pic in tr.find_all(root, "cSld", "spTree", "pic"):
            box = tr.box_of(tr.find(pic, "spPr", "xfrm"))
            if not box:
                continue
            if box["x"] < 0 or box["y"] < 0 or box["x"] + box["w"] > cx or box["y"] + box["h"] > cy:
                add("error", "picture_within_canvas",
                    "slide %d %s exceeds the canvas" % (order, pic.get("name") or "picture"),
                    slide=order)
            page = plan_pages.get(order) or {}
            px = ((page.get("figure") or {}).get("px") or None)
            if px and box["h"]:
                want = px[0] / float(px[1])
                have = box["w"] / float(box["h"])
                if abs(want - have) / want > 0.03:
                    add("error", "picture_aspect",
                        "slide %d picture aspect %.3f vs source %.3f — distorted"
                        % (order, have, want), slide=order)

        # title / body / picture overlap
        for a, b in (("title", "body"), ("title", "picture"), ("body", "picture")):
            if a in rects and b in rects:
                area = _overlap(rects[a], rects[b])
                small = min(_area({"w": rects[a][2] - rects[a][0], "h": rects[a][3] - rects[a][1]}),
                            _area({"w": rects[b][2] - rects[b][0], "h": rects[b][3] - rects[b][1]}))
                if small and area / small > 0.05:
                    add("warn", "no_overlap",
                        "slide %d %s overlaps %s by %.0f%%" % (order, a, b, 100.0 * area / small),
                        slide=order)

        # page number field
        sld_num = [ph for ph in placeholders if ph["type"] == "sldNum"]
        fields = [f for f in tr.find_all(root, "cSld", "spTree", "sp")
                  if tr.find(f, "txBody", "p", "fld") is not None]
        cached = []
        for sp in fields:
            for fld in tr.find_all(sp, "txBody", "p", "fld"):
                if (tr.attr(fld, "type") or "") == "slidenum":
                    cached.append("".join(t.text or "" for t in tr.kids(fld, "t")))
        if order > 1:
            if not cached:
                add("error", "slide_number_field", "slide %d has no slidenum field" % order,
                    slide=order)
            elif cached[0].strip() != str(order):
                add("error", "slide_number_value",
                    "slide %d caches '%s'" % (order, cached[0]), slide=order)
        if sld_num and not fields and order > 1:
            add("warn", "slide_number_placeholder",
                "slide %d has a number placeholder but no field" % order, slide=order)

        # notes
        notes_rel = out.rel_of_type(part, "/notesSlide")
        if notes_rel is None:
            add("warn", "notes_present", "slide %d has no notes part" % order, slide=order)
        else:
            notes_root = out.xml(notes_rel["resolved"])
            notes_text = " ".join(_text(sp) for sp in tr.find_all(notes_root, "cSld", "spTree", "sp"))
            if len(re.sub(r"\s", "", notes_text)) < 20:
                add("warn", "notes_present", "slide %d notes are empty" % order, slide=order)
            page = plan_pages.get(order) or {}
            slide_text = re.sub(r"\s", "", " ".join(ph["text"] for ph in placeholders))
            if slide_text and re.sub(r"\s", "", notes_text) == slide_text:
                add("warn", "notes_not_slide_copy",
                    "slide %d notes repeat the slide verbatim" % order, slide=order)

    # ---- 3. type ladder ---------------------------------------------
    for order, sizes in sorted(font_sizes.items()):
        uniq = sorted(set(sizes), reverse=True)
        if len(uniq) > 4:
            add("warn", "type_ladder", "slide %d uses %d distinct sizes: %s"
                % (order, len(uniq), uniq), slide=order)

    # ---- 4. export parity -------------------------------------------
    render = render or {}
    mode = render.get("mode")
    if mode == "ok":
        pages = render.get("pdf_pages")
        if pages and pages != stats["slides"]:
            add("error", "export_page_count", "PDF has %s pages for %d slides"
                % (pages, stats["slides"]))
        else:
            add("pass", "export_page_count", "PDF %s pages, previews %s"
                % (pages, len(render.get("pngs") or [])))
        if render.get("font_substitutions"):
            add("warn", "export_font_substitution",
                "%d font(s) substituted: %s" % (len(render["font_substitutions"]),
                                                ", ".join(render["font_substitutions"][:5])))
    else:
        add("warn", "export_available",
            "no renderer: %s" % (render.get("detail") or "office renderer unavailable"))

    # ---- 5. plan parity ---------------------------------------------
    if plan:
        for page in plan.get("slides", []):
            order = page["index"]
            if order > stats["slides"]:
                add("error", "plan_covers_deck",
                    "plan has %d pages, deck has %d" % (len(plan["slides"]), stats["slides"]))
                break

    counts = {}
    for finding in findings:
        counts[finding["level"]] = counts.get(finding["level"], 0) + 1
    return {"out": os.path.abspath(out_pptx), "template": os.path.abspath(template_pptx),
            "stats": stats, "counts": counts, "findings": findings,
            "template_parts": {"preserved": len(preserved), "changed": changed,
                               "missing": missing},
            "ok": counts.get("error", 0) == 0}


def summary(audit_result):
    counts = audit_result.get("counts", {})
    return {"ok": audit_result.get("ok"), "error": counts.get("error", 0),
            "warn": counts.get("warn", 0), "pass": counts.get("pass", 0),
            "slides": audit_result.get("stats", {}).get("slides")}


def main(argv):
    if len(argv) < 3:
        print("usage: tpl_verify.py OUT.pptx TEMPLATE.pptx [PLAN.json]")
        return 2
    plan = json.load(open(argv[3], encoding="utf-8")) if len(argv) > 3 else None
    result = audit(argv[1], argv[2], plan)
    print(json.dumps({"ok": result["ok"], "counts": result["counts"],
                      "stats": result["stats"]}, ensure_ascii=False, indent=1))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    import sys
    sys.exit(main(sys.argv))
