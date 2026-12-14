#!/usr/bin/env python3
"""Read a real PowerPoint template: size, masters, layouts, placeholders, theme.

Everything here is read-only and stdlib-only.  The point is to answer, from the
package itself, the questions a template adapter must answer before it is
allowed to place a single shape:

  * what canvas am I on (EMU, inches, aspect),
  * which master owns which layout, and which layout owns which placeholder,
  * what geometry does a placeholder get when the layout omits ``a:xfrm``
    (that is inheritance, and it must be resolved, not guessed),
  * what text size and colour a run inherits at level 1,
  * which fonts and colours the theme actually declares.

Nothing is written back here; ``tpl_pack`` does package surgery.
"""
import hashlib
import io
import json
import os
import re
import zipfile
import xml.etree.ElementTree as ET

EMU_IN = 914400.0
DEFAULT_SZ = {"title": 44.0, "ctrTitle": 44.0, "subTitle": 24.0, "body": 18.0,
              "obj": 18.0, "pic": 14.0, "dt": 12.0, "ftr": 12.0, "sldNum": 12.0}
PH_KIND = {"title": "title", "ctrTitle": "title", "subTitle": "subtitle",
           "body": "body", "obj": "body", "pic": "picture", "tbl": "table",
           "dt": "date", "ftr": "footer", "sldNum": "slidenum", "hdr": "header"}


# ---------------------------------------------------------------- xml helpers
def local(tag):
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def attr(el, name, default=None):
    if el is None:
        return default
    for key, value in el.attrib.items():
        if key.rsplit("}", 1)[-1] == name:
            return value
    return default


def child(el, name):
    for node in list(el or ()):
        if local(node.tag) == name:
            return node
    return None


def kids(el, name):
    if el is None:
        return []
    return [n for n in list(el) if local(n.tag) == name]


def find(el, *path):
    node = el
    for step in path:
        node = child(node, step)
        if node is None:
            return None
    return node


def find_all(el, *path):
    node = el
    for step in path[:-1]:
        node = child(node, step)
        if node is None:
            return []
    return kids(node, path[-1])


def int_attr(el, name, default=0):
    raw = attr(el, name)
    try:
        return int(round(float(raw)))
    except (TypeError, ValueError):
        return default


def emu(value):
    return round(float(value) / EMU_IN, 4)


def box_of(xfrm):
    if xfrm is None:
        return None
    off, ext = child(xfrm, "off"), child(xfrm, "ext")
    if off is None or ext is None:
        return None
    return {"x": int_attr(off, "x"), "y": int_attr(off, "y"),
            "w": int_attr(ext, "cx"), "h": int_attr(ext, "cy")}


def inches(box):
    if not box:
        return None
    return {"x": emu(box["x"]), "y": emu(box["y"]),
            "w": emu(box["w"]), "h": emu(box["h"])}


# ---------------------------------------------------------------- package io
class Package(object):
    """Read-only view over a .pptx zip with relationship resolution."""

    def __init__(self, path):
        self.path = path
        self.blob = open(path, "rb").read()
        self.sha256 = hashlib.sha256(self.blob).hexdigest()
        self.bytes = len(self.blob)
        self.zip = zipfile.ZipFile(io.BytesIO(self.blob))
        self.names = [n for n in self.zip.namelist() if not n.endswith("/")]
        self._rels = {}

    def read(self, name):
        try:
            return self.zip.read(name)
        except KeyError:
            return None

    def text(self, name):
        raw = self.read(name)
        return None if raw is None else raw.decode("utf-8", "replace")

    def xml(self, name):
        raw = self.read(name)
        if raw is None:
            return None
        try:
            return ET.fromstring(raw)
        except ET.ParseError:
            return None

    def rels(self, part):
        """Relationships of one part, keyed by Id -> (type, resolved target)."""
        if part in self._rels:
            return self._rels[part]
        folder, name = os.path.split(part)
        rel_name = (folder + "/_rels/" + name + ".rels") if folder else ("_rels/" + name + ".rels")
        out = []
        root = self.xml(rel_name)
        for rel in kids(root, "Relationship"):
            target = attr(rel, "Target") or ""
            mode = attr(rel, "TargetMode")
            if mode == "External":
                resolved = target
            else:
                resolved = os.path.normpath(os.path.join(folder, target)).replace("\\", "/")
            out.append({"id": attr(rel, "Id"), "type": attr(rel, "Type") or "",
                        "target": target, "resolved": resolved,
                        "external": mode == "External"})
        self._rels[part] = out
        return out

    def rel_of_type(self, part, suffix):
        for rel in self.rels(part):
            if rel["type"].endswith(suffix):
                return rel
        return None


# ---------------------------------------------------------------- theme
def read_theme(pkg, part):
    root = pkg.xml(part)
    if root is None:
        return {"part": part, "readable": False}
    fonts = {"major": {}, "minor": {}}
    colors = {}
    scheme = find(root, "themeElements", "fontScheme")
    for role in ("major", "minor"):
        node = child(scheme, role + "Font")
        for slot in ("latin", "ea", "cs"):
            fonts[role][slot] = attr(child(node, slot), "typeface") or ""
    clr = find(root, "themeElements", "clrScheme")
    for slot in list(clr if clr is not None else ()):
        name = local(slot.tag)
        srgb = child(slot, "srgbClr")
        sysclr = child(slot, "sysClr")
        colors[name] = (attr(srgb, "val") if srgb is not None
                        else (attr(sysclr, "lastClr") or "") if sysclr is not None else "")
    return {"part": part, "readable": True, "name": attr(root, "name") or "",
            "fonts": fonts, "colors": colors}


def theme_font_set(theme):
    out = set()
    for role in ("major", "minor"):
        for slot in ("latin", "ea", "cs"):
            face = (theme.get("fonts", {}).get(role, {}) or {}).get(slot)
            if face:
                out.add(face)
    return sorted(out)


# ---------------------------------------------------------------- text style
def style_size(style_root):
    """Level-1 default size of a p:titleStyle / p:bodyStyle / p:otherStyle."""
    if style_root is None:
        return None
    lvl = child(style_root, "lvl1pPr")
    defrpr = child(lvl, "defRPr")
    size = int_attr(defrpr, "sz", 0)
    return (size / 100.0) if size else None


def placeholder_size(ph_el, master_styles, ph_type):
    """Effective level-1 size for a placeholder: layout body, layout run, master."""
    body = child(ph_el, "txBody")
    lst = child(body, "lstStyle")
    if lst is not None:
        defr = child(child(lst, "lvl1pPr"), "defRPr")
        size = int_attr(defr, "sz", 0)
        if size:
            return size / 100.0, "layout:lstStyle"
    key = "titleStyle" if ph_type in ("title", "ctrTitle") else (
        "otherStyle" if ph_type in ("ftr", "sldNum", "dt", "hdr") else "bodyStyle")
    size = style_size(master_styles.get(key))
    if size:
        return size, "master:" + key
    for para in kids(body, "p"):
        defr = child(child(para, "pPr"), "defRPr")
        size = int_attr(defr, "sz", 0)
        if size:
            return size / 100.0, "layout:pPr"
        for run in kids(para, "r"):
            size = int_attr(child(run, "rPr"), "sz", 0)
            if size:
                return size / 100.0, "layout:run"
    return DEFAULT_SZ.get(ph_type, 18.0), "default"


def colour_of(el):
    """Explicit colour on a run/defRPr, else the scheme slot it references."""
    if el is None:
        return None
    fill = child(el, "solidFill")
    if fill is not None:
        srgb = child(fill, "srgbClr")
        if srgb is not None:
            return "#" + (attr(srgb, "val") or "")
        scheme = child(fill, "schemeClr")
        if scheme is not None:
            return "scheme:" + (attr(scheme, "val") or "")
    return None


def font_of(el):
    if el is None:
        return None
    latin = child(el, "latin")
    return attr(latin, "typeface") if latin is not None else None


# ---------------------------------------------------------------- master
def read_master(pkg, part):
    root = pkg.xml(part)
    if root is None:
        return {"part": part, "readable": False, "layouts": []}
    styles = child(root, "txStyles")
    styles = {k: child(styles, k) for k in ("titleStyle", "bodyStyle", "otherStyle")}
    phs = []
    for sp in find_all(root, "cSld", "spTree", "sp"):
        ph = find(sp, "nvSpPr", "nvPr", "ph")
        if ph is None:
            continue
        phs.append({"type": attr(ph, "type") or "body", "idx": attr(ph, "idx"),
                    "name": attr(find(sp, "nvSpPr", "cNvPr"), "name") or "",
                    "box": box_of(find(sp, "spPr", "xfrm"))})
    theme_rel = pkg.rel_of_type(part, "/theme")
    layouts = []
    for node in find_all(root, "sldLayoutIdLst", "sldLayoutId"):
        rid = attr(node, "id")
        rel = None
        for item in pkg.rels(part):
            if item["id"] == attr(node, "id", "") or item["id"] == attr(node, "r:id", ""):
                rel = item
        layouts.append({"layoutId": rid, "rel": rel["resolved"] if rel else None})
    # sldLayoutId carries r:id in the relationship namespace; resolve by scanning
    ordered = []
    for node in find_all(root, "sldLayoutIdLst", "sldLayoutId"):
        rid = None
        for key, value in node.attrib.items():
            if key.rsplit("}", 1)[-1] == "id" and key != "id":
                rid = value
        if rid is None:
            rid = attr(node, "id")
        target = None
        for item in pkg.rels(part):
            if item["id"] == rid:
                target = item["resolved"]
        ordered.append(target)
    return {"part": part, "readable": True, "name": attr(find(root, "cSld"), "name") or "",
            "placeholders": phs, "styles": styles,
            "layouts": [x for x in ordered if x],
            "theme": theme_rel["resolved"] if theme_rel else None,
            "size_note": "EMU geometry from p:cSld/p:spTree"}


# ---------------------------------------------------------------- layout
def read_layout(pkg, part, master):
    root = pkg.xml(part)
    if root is None:
        return {"part": part, "readable": False, "placeholders": []}
    cSld = child(root, "cSld")
    master_ph = {}
    for ph in (master or {}).get("placeholders", []):
        master_ph[(ph["type"], ph.get("idx"))] = ph
    master_ph.setdefault(("title", None), master_ph.get(("title", None)))
    placeholders = []
    for sp in find_all(root, "cSld", "spTree", "sp"):
        ph = find(sp, "nvSpPr", "nvPr", "ph")
        if ph is None:
            continue
        ptype = attr(ph, "type") or "obj"
        idx = attr(ph, "idx")
        box = box_of(find(sp, "spPr", "xfrm"))
        source = "layout:xfrm" if box else None
        if box is None:
            inherited = master_ph.get((ptype, idx)) or master_ph.get((ptype, None))
            if inherited and inherited.get("box"):
                box, source = inherited["box"], "master:inherit"
        if box is None:
            box, source = {"x": 0, "y": 0, "w": 0, "h": 0}, "unresolved"
        size, size_src = placeholder_size(sp, (master or {}).get("styles", {}), ptype)
        placeholders.append({
            "type": ptype, "kind": PH_KIND.get(ptype, "body"), "idx": idx,
            "name": attr(find(sp, "nvSpPr", "cNvPr"), "name") or "",
            "box": box, "geometry_from": source,
            "size_pt": size, "size_from": size_src,
            "colour": colour_of(find(sp, "txBody", "lstStyle", "lvl1pPr", "defRPr")),
            "font": font_of(find(sp, "txBody", "lstStyle", "lvl1pPr", "defRPr")),
        })
    layout_type = attr(root, "type") or "custom"
    return {"part": part, "readable": True, "name": attr(cSld, "name") or "",
            "type": layout_type, "master": (master or {}).get("part"),
            "placeholders": placeholders,
            "shows_master_ph": attr(find(root, "cSld"), "showMasterSp") != "0"}


# ---------------------------------------------------------------- slides
def read_slide(pkg, part):
    root = pkg.xml(part)
    if root is None:
        return {"part": part, "readable": False}
    shapes = []
    for sp in find_all(root, "cSld", "spTree", "sp"):
        ph = find(sp, "nvSpPr", "nvPr", "ph")
        texts = []
        for para in find_all(sp, "txBody", "p"):
            parts = []
            for node in list(para):
                if local(node.tag) in ("r", "fld"):
                    parts.extend(t.text or "" for t in kids(node, "t"))
            texts.append("".join(parts))
        explicit = []
        for run in find_all(sp, "txBody", "p", "r"):
            rpr = child(run, "rPr")
            explicit.append({"sz": int_attr(rpr, "sz", 0) / 100.0 or None,
                             "colour": colour_of(rpr), "font": font_of(rpr)})
        shapes.append({"name": attr(find(sp, "nvSpPr", "cNvPr"), "name") or "",
                       "placeholder": ({"type": attr(ph, "type") or "body", "idx": attr(ph, "idx")}
                                       if ph is not None else None),
                       "box": box_of(find(sp, "spPr", "xfrm")), "text": "\n".join(texts),
                       "runs": explicit})
    pics = []
    for pic in find_all(root, "cSld", "spTree", "pic"):
        blip = find(pic, "blipFill", "blip")
        pics.append({"name": attr(find(pic, "nvPicPr", "cNvPr"), "name") or "",
                     "box": box_of(find(pic, "spPr", "xfrm")),
                     "embed": attr(blip, "embed") if blip is not None else None})
    layout_rel = pkg.rel_of_type(part, "/slideLayout")
    notes_rel = pkg.rel_of_type(part, "/notesSlide")
    return {"part": part, "readable": True, "shapes": shapes, "pictures": pics,
            "layout": layout_rel["resolved"] if layout_rel else None,
            "notes": notes_rel["resolved"] if notes_rel else None}


# ---------------------------------------------------------------- entry point
def inspect(path):
    pkg = Package(path)
    pres = pkg.xml("ppt/presentation.xml")
    rels = pkg.rels("ppt/presentation.xml")
    size = child(pres, "sldSz")
    cx, cy = int_attr(size, "cx", 12192000), int_attr(size, "cy", 6858000)
    notes = child(pres, "notesSz")
    doc = {
        "path": os.path.abspath(path), "bytes": pkg.bytes, "sha256": pkg.sha256,
        "slide_size": {"cx": cx, "cy": cy, "w_in": emu(cx), "h_in": emu(cy),
                       "aspect": round(cx / float(cy or 1), 4)},
        "notes_size": ({"cx": int_attr(notes, "cx"), "cy": int_attr(notes, "cy")}
                       if notes is not None else None),
        "parts": len(pkg.names), "masters": [], "layouts": [], "slides": [],
        "media": sorted(n for n in pkg.names if n.startswith("ppt/media/")),
        "notes_master": any(r["type"].endswith("/notesMaster") for r in rels),
        "readable": pres is not None,
    }
    if pres is None:
        doc["error"] = "ppt/presentation.xml missing or unparsable"
        return doc

    master_parts = [r["resolved"] for r in rels if r["type"].endswith("/slideMaster")]
    themes = []
    for part in master_parts:
        master = read_master(pkg, part)
        if master.get("readable") and master.get("theme"):
            theme = read_theme(pkg, master["theme"])
            if theme.get("readable"):
                themes.append(theme)
                master["theme_name"] = theme.get("name")
        doc["masters"].append({k: v for k, v in master.items() if k != "styles"})
        for layout_part in master.get("layouts", []):
            layout = read_layout(pkg, layout_part, master)
            doc["layouts"].append(layout)
    doc["themes"] = themes
    doc["theme_fonts"] = sorted({f for t in themes for f in theme_font_set(t)})
    doc["theme_colours"] = (themes[0]["colors"] if themes else {})
    doc["fonts_declared"] = sorted(_fonts_in_package(pkg))

    for part in [r["resolved"] for r in rels if r["type"].endswith("/slide")]:
        doc["slides"].append(read_slide(pkg, part))
    doc["slide_count"] = len(doc["slides"])
    doc["layout_names"] = [l.get("name") or os.path.basename(l["part"])
                           for l in doc["layouts"]]
    return doc


def _fonts_in_package(pkg):
    out = set()
    for name in pkg.names:
        if not name.endswith(".xml"):
            continue
        if not (name.startswith("ppt/slides") or name.startswith("ppt/slideLayouts")
                or name.startswith("ppt/slideMasters") or name.startswith("ppt/theme")):
            continue
        text = pkg.text(name) or ""
        for match in re.finditer(r'<a:latin[^>]*typeface="([^"]*)"', text):
            if match.group(1):
                out.add(match.group(1))
        for match in re.finditer(r'typeface="([^"]*)"', text):
            if match.group(1):
                out.add(match.group(1))
    return out


def layout_choice(layouts, want):
    """Pick a layout by semantic need, never by index.

    ``want`` is one of title / section / content / content_pic / two / blank.
    Matching is by layout type first, then by the placeholder kinds the layout
    actually carries, so a renamed layout still resolves.
    """
    def kinds(layout):
        return [p["kind"] for p in layout.get("placeholders", [])]

    def has(layout, *ks):
        return all(k in kinds(layout) for k in ks)

    if want == "title":
        for layout in layouts:
            if layout.get("type") == "title" or "title" in kinds(layout) and "subtitle" in kinds(layout):
                return layout
    if want == "section":
        for layout in layouts:
            if layout.get("type") == "secHead":
                return layout
        for layout in layouts:
            if "title" in kinds(layout) and "body" in kinds(layout) and "picture" not in kinds(layout) \
                    and layout.get("type") in ("obj", "tx", "custom"):
                return layout
    if want in ("content_pic", "picture"):
        for layout in layouts:
            if has(layout, "title", "picture"):
                return layout
        for layout in layouts:
            if layout.get("type") == "picTx":
                return layout
    if want == "two":
        for layout in layouts:
            if layout.get("type") in ("twoObj", "twoTxTwoObj", "objTx"):
                return layout
        body_count = [l for l in layouts
                      if len([p for p in l.get("placeholders", []) if p["kind"] == "body"]) >= 2]
        if body_count:
            return body_count[0]
    if want in ("content", "content_pic", "two"):
        for layout in layouts:
            if layout.get("type") in ("obj", "tx", "titleOnly"):
                return layout
        for layout in layouts:
            if "title" in kinds(layout) and "body" in kinds(layout):
                return layout
    if want == "blank":
        for layout in layouts:
            if layout.get("type") == "blank":
                return layout
        return layouts[-1] if layouts else None
    for layout in layouts:
        if layout.get("type") == "obj" and "title" in kinds(layout):
            return layout
    return layouts[0] if layouts else None


def main(argv):
    if len(argv) < 2:
        print("usage: tpl_read.py TEMPLATE.pptx [report.json]")
        return 2
    doc = inspect(argv[1])
    out = argv[2] if len(argv) > 2 else ""
    text = json.dumps(doc, ensure_ascii=False, indent=1)
    if out:
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        open(out, "w", encoding="utf-8").write(text)
        print("wrote %s (%d layouts, %d slides, canvas %.2fx%.2f in)"
              % (out, len(doc["layouts"]), doc["slide_count"],
                 doc["slide_size"]["w_in"], doc["slide_size"]["h_in"]))
    else:
        print(text)
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main(sys.argv))
