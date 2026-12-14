#!/usr/bin/env python3
"""Build a deck *inside* an existing template package.

The rule this module follows: the template is the authority.  Its master,
layouts, theme, notes master, media and property parts are carried through
byte-for-byte; only the slide list, the slides themselves and their
relationships are written.  That is what makes "the template was really
applied" checkable later: the verifier can hash those parts and compare.

Shapes are emitted in two flavours on purpose:

  * inherited  -- ``<p:spPr/>`` with no ``a:xfrm`` and runs with no ``sz``,
                  no ``typeface`` and no colour: geometry and type come from
                  the layout placeholder and the master's text styles.
  * explicit   -- a bounded ``a:xfrm`` or an explicit ``sz``, used only when
                  the inherited value would overflow; each one is recorded in
                  the deck plan's ``overrides`` so the deviation is auditable.
"""
import io
import os
import re
import zipfile

P = "http://schemas.openxmlformats.org/presentationml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
HEAD = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n')
NS = ('xmlns:a="%s" xmlns:r="%s" xmlns:p="%s"' % (A, R, P))
PM = "http://schemas.openxmlformats.org/package/2006/relationships"
SLIDE_CT = "application/vnd.openxmlformats-officedocument.presentationml.slide+xml"
NOTES_CT = "application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"
LAYOUT_REL = R + "/slideLayout"
NOTES_REL = R + "/notesSlide"
IMAGE_REL = R + "/image"


def esc(text):
    return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


# ---------------------------------------------------------------- xml pieces
def run_xml(text, sz=None, colour=None, bold=False, italic=False, font=None,
            baseline=None, lang="en-US"):
    attrs = ['lang="%s"' % lang, 'dirty="0"']
    if sz:
        attrs.append('sz="%d"' % int(round(sz * 100)))
    if bold:
        attrs.append('b="1"')
    if italic:
        attrs.append('i="1"')
    if baseline:
        attrs.append('baseline="%d"' % baseline)
    inner = ""
    if colour and str(colour).startswith("#"):
        inner += '<a:solidFill><a:srgbClr val="%s"/></a:solidFill>' % esc(colour[1:])
    elif colour and str(colour).startswith("scheme:"):
        inner += '<a:solidFill><a:schemeClr val="%s"/></a:solidFill>' % esc(str(colour)[7:])
    if font:
        inner += '<a:latin typeface="%s"/>' % esc(font)
    return "<a:r><a:rPr %s>%s</a:rPr><a:t>%s</a:t></a:r>" % (" ".join(attrs), inner, esc(text))


def para_xml(para, default_bullet=None):
    """One paragraph.  ``para`` keys: text/runs, lvl, sz, colour, bold, bullet, align."""
    lvl = int(para.get("lvl") or 0)
    ppr = ['lvl="%d"' % lvl]
    if para.get("align"):
        ppr.append('algn="%s"' % para["align"])
    bullet = para.get("bullet", default_bullet)
    ppr_inner = ""
    if bullet == "none":
        ppr_inner += "<a:buNone/>"
    elif para.get("sz"):
        ppr_inner += ('<a:defRPr sz="%d"/>' % int(round(para["sz"] * 100)))
    runs = para.get("runs")
    if runs:
        body = "".join(run_xml(r.get("text", ""), r.get("sz", para.get("sz")),
                               r.get("colour", para.get("colour")),
                               r.get("bold", para.get("bold")),
                               r.get("italic"), r.get("font"),
                               r.get("baseline"), r.get("lang", "en-US"))
                       for r in runs if r.get("text") != "")
    else:
        body = run_xml(para.get("text", ""), para.get("sz"), para.get("colour"),
                       para.get("bold"), para.get("italic"), para.get("font"),
                       para.get("baseline"), para.get("lang", "en-US"))
    end = '<a:endParaRPr lang="%s"/>' % para.get("lang", "en-US")
    return '<a:p><a:pPr %s>%s</a:pPr>%s%s</a:p>' % (" ".join(ppr), ppr_inner, body, end)


def body_pr(anchor=None, wrap="square", autofit=None):
    attrs = ['wrap="%s"' % wrap]
    if anchor:
        attrs.append('anchor="%s"' % anchor)
    inner = ""
    if autofit == "norm":
        inner = "<a:normAutofit/>"
    elif autofit == "none":
        inner = "<a:noAutofit/>"
    return "<a:bodyPr %s>%s</a:bodyPr>" % (" ".join(attrs), inner)


def tx_body(paragraphs, anchor=None, default_bullet=None, autofit=None):
    return "%s<a:lstStyle/>%s" % (body_pr(anchor=anchor, autofit=autofit),
                                  "".join(para_xml(p, default_bullet) for p in paragraphs)
                                  or para_xml({"text": ""}))


XF = ('<a:xfrm><a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/></a:xfrm>')


def xfrm(box):
    return XF % (int(round(box["x"])), int(round(box["y"])),
                 int(round(box["w"])), int(round(box["h"])))


def ph_shape(sid, name, ph_type, ph_idx, paragraphs, box=None, anchor=None,
             default_bullet=None, autofit=None, locks=True):
    if ph_type:
        ph = '<p:ph type="%s"' % ph_type
        if ph_idx is not None and str(ph_idx) != "":
            ph += ' idx="%s"' % ph_idx
        ph += "/>"
    else:
        ph = "<p:ph/>" if ph_idx not in (None, "") else ""
    sp_pr = '<p:spPr>%s</p:spPr>' % (xfrm(box) if box else "")
    c_nv = ('<p:cNvSpPr><a:spLocks noGrp="1"%s/></p:cNvSpPr>' % ("" if locks else "")
            if locks else "<p:cNvSpPr/>")
    return ('<p:sp><p:nvSpPr><p:cNvPr id="%d" name="%s"/>%s<p:nvPr>%s</p:nvPr></p:nvSpPr>'
            '%s<p:txBody>%s</p:txBody></p:sp>'
            % (sid, esc(name), c_nv, ph, sp_pr,
               tx_body(paragraphs, anchor, default_bullet, autofit)))


def text_shape(sid, name, paragraphs, box, anchor=None, default_bullet=None,
               autofit=None, fill=None, line=None, font=None):
    fill_xml = ('<a:solidFill><a:srgbClr val="%s"/></a:solidFill>' % fill[1:]
                if fill and fill.startswith("#") else "")
    line_xml = ('<a:ln w="9525"><a:solidFill><a:srgbClr val="%s"/></a:solidFill></a:ln>'
                % line[1:] if line and line.startswith("#") else "")
    return ('<p:sp><p:nvSpPr><p:cNvPr id="%d" name="%s"/><p:cNvSpPr txBox="1"/><p:nvPr/>'
            '</p:nvSpPr><p:spPr>%s<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>%s%s</p:spPr>'
            '<p:txBody>%s</p:txBody></p:sp>'
            % (sid, esc(name), xfrm(box), fill_xml, line_xml,
               tx_body(paragraphs, anchor, default_bullet, autofit)))


def pic_shape(sid, name, rel_id, box, ph_type="pic", ph_idx=None, descr="",
              src_rect=None, crop=None):
    ph = ""
    if ph_type:
        ph = '<p:ph type="%s"%s/>' % (ph_type, (' idx="%s"' % ph_idx)
                                      if ph_idx not in (None, "") else "")
    src = ""
    if src_rect:
        src = ('<a:srcRect l="%d" t="%d" r="%d" b="%d"/>'
               % (int(src_rect.get("l", 0) * 1000), int(src_rect.get("t", 0) * 1000),
                  int(src_rect.get("r", 0) * 1000), int(src_rect.get("b", 0) * 1000)))
    return ('<p:pic><p:nvPicPr><p:cNvPr id="%d" name="%s" descr="%s"/>'
            '<p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr>'
            '<p:nvPr>%s</p:nvPr></p:nvPicPr>'
            '<p:blipFill><a:blip r:embed="%s"/>%s<a:stretch><a:fillRect/></a:stretch>'
            '</p:blipFill><p:spPr>%s<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>'
            % (sid, esc(name), esc(descr), ph, rel_id, src, xfrm(box)))


def fld_shape(sid, name, ph_type, ph_idx, field, text, box=None, size_pt=None,
              colour=None, align="r"):
    ph = ""
    if ph_type:
        ph = '<p:ph type="%s"%s/>' % (ph_type, (' idx="%s"' % ph_idx)
                                      if ph_idx not in (None, "") else "")
    rpr = ""
    if size_pt:
        rpr += ' sz="%d"' % int(round(size_pt * 100))
    fill = ""
    if colour and str(colour).startswith("#"):
        fill = '<a:solidFill><a:srgbClr val="%s"/></a:solidFill>' % colour[1:]
    sp_pr = '<p:spPr>%s</p:spPr>' % (xfrm(box) if box else "")
    return ('<p:sp><p:nvSpPr><p:cNvPr id="%d" name="%s"/><p:cNvSpPr><a:spLocks noGrp="1"/>'
            '</p:cNvSpPr><p:nvPr>%s</p:nvPr></p:nvSpPr>%s<p:txBody><a:bodyPr/><a:lstStyle/>'
            '<a:p><a:pPr algn="%s"/><a:fld id="{FFFF0000-0000-0000-0000-000000000000}" '
            'type="%s"><a:rPr lang="en-US"%s>%s</a:rPr><a:t>%s</a:t></a:fld>'
            '<a:endParaRPr lang="en-US"/></a:p></p:txBody></p:sp>'
            % (sid, esc(name), ph, sp_pr, align, field, rpr, fill, esc(text)))


def table_shape(sid, name, box, rows, col_widths, size_pt=12.0,
                header_fill=None, border="#BFBFBF"):
    total = float(sum(col_widths)) or 1.0
    widths = [int(round(box["w"] * w / total)) for w in col_widths]
    widths[-1] = box["w"] - sum(widths[:-1])
    trs = []
    for r, row in enumerate(rows):
        tcs = []
        for c, text in enumerate(row):
            fill = ('<a:solidFill><a:srgbClr val="%s"/></a:solidFill>'
                    % (header_fill[1:] if header_fill else "EDEDED")) if r == 0 else ""
            tcs.append('<a:tc><a:txBody><a:bodyPr/><a:lstStyle/><a:p><a:pPr algn="l"/>'
                       '<a:r><a:rPr lang="en-US" sz="%d" b="%s"/>'
                       '<a:t>%s</a:t></a:r></a:p></a:txBody>'
                       '<a:tcPr marL="45720" marR="45720" marT="27432" marB="27432">%s'
                       '<a:lnL w="9525"><a:solidFill><a:srgbClr val="%s"/></a:solidFill></a:lnL>'
                       '<a:lnR w="9525"><a:solidFill><a:srgbClr val="%s"/></a:solidFill></a:lnR>'
                       '<a:lnT w="9525"><a:solidFill><a:srgbClr val="%s"/></a:solidFill></a:lnT>'
                       '<a:lnB w="9525"><a:solidFill><a:srgbClr val="%s"/></a:solidFill></a:lnB>'
                       '</a:tcPr></a:tc>'
                       % (int(size_pt * 100), "1" if r == 0 else "0", esc(text), fill,
                          border[1:], border[1:], border[1:], border[1:]))
        trs.append('<a:tr h="%d">%s</a:tr>' % (int(round(box["h"] / max(len(rows), 1))), "".join(tcs)))
    grid = "".join('<a:gridCol w="%d"/>' % w for w in widths)
    return ('<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="%d" name="%s"/>'
            '<p:cNvGraphicFramePr><a:graphicFrameLocks noGrp="1"/></p:cNvGraphicFramePr>'
            '<p:nvPr/></p:nvGraphicFramePr><p:xfrm><a:off x="%d" y="%d"/>'
            '<a:ext cx="%d" cy="%d"/></p:xfrm><a:graphic><a:graphicData '
            'uri="http://schemas.openxmlformats.org/drawingml/2006/table">'
            '<a:tbl><a:tblPr firstRow="1" bandRow="1"/><a:tblGrid>%s</a:tblGrid>%s</a:tbl>'
            '</a:graphicData></a:graphic></p:graphicFrame>'
            % (sid, esc(name), int(box["x"]), int(box["y"]), int(box["w"]), int(box["h"]),
               grid, "".join(trs)))


def slide_xml(shapes_xml, name=""):
    sp_tree = ('<p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/>'
               '</p:nvGrpSpPr><p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
               '<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>%s</p:spTree>'
               % "".join(shapes_xml))
    c_sld = '<p:cSld%s>%s</p:cSld>' % ((' name="%s"' % esc(name)) if name else "", sp_tree)
    return HEAD + '<p:sld %s>%s<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>' % (NS, c_sld)


def notes_xml(text, notes_master=True):
    paras = "".join(para_xml({"text": line}) for line in str(text or "").split("\n")) \
        or para_xml({"text": ""})
    body = ('<p:sp><p:nvSpPr><p:cNvPr id="2" name="Notes Placeholder 1"/>'
            '<p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr><p:nvPr>'
            '<p:ph type="body" idx="1"/></p:nvPr></p:nvSpPr><p:spPr/>'
            '<p:txBody><a:bodyPr/><a:lstStyle/>%s</p:txBody></p:sp>' % paras)
    tree = ('<p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/>'
            '</p:nvGrpSpPr><p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
            '<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>%s</p:spTree>'
            % body)
    return HEAD + ('<p:notes %s><p:cSld>%s</p:cSld><p:clrMapOvr><a:masterClrMapping/>'
                   '</p:clrMapOvr></p:notes>' % (NS, tree))


# ---------------------------------------------------------------- packaging
def _rel_id_used(text):
    return set(int(x) for x in re.findall(r'Id="rId(\d+)"', text or ""))


def _next_rel_id(used):
    i = 1
    while i in used:
        i += 1
    used.add(i)
    return "rId%d" % i


def _slide_number(name):
    match = re.match(r"ppt/slides/slide(\d+)\.xml$", name)
    return int(match.group(1)) if match else None


def read_parts(path):
    blob = open(path, "rb").read()
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        return {n: zf.read(n) for n in zf.namelist() if not n.endswith("/")}


def _remove_slides(parts):
    """Drop every existing slide (and its notes) so the deck is exactly ours."""
    pres_rels_name = "ppt/_rels/presentation.xml.rels"
    rels_text = parts.get(pres_rels_name, b"").decode("utf-8")
    drop = set()
    for match in re.finditer(r'<Relationship[^>]*?/>', rels_text):
        tag = match.group(0)
        if re.search(r'relationships/slide"', tag):
            target = re.search(r'Target="([^"]+)"', tag).group(1)
            resolved = os.path.normpath(os.path.join("ppt", target)).replace("\\", "/")
            drop.add(resolved)
            rels_path = re.sub(r"([^/]+)$", r"_rels/\1.rels", resolved)
            slide_rels = parts.get(rels_path, b"").decode("utf-8", "replace")
            for sub in re.finditer(r'Target="([^"]*notesSlide[^"]*)"', slide_rels):
                notes = os.path.normpath(os.path.join(os.path.dirname(resolved),
                                                      sub.group(1))).replace("\\", "/")
                drop.add(notes)
                drop.add(re.sub(r"([^/]+)$", r"_rels/\1.rels", notes))
            drop.add(rels_path)
    for name in list(drop):
        parts.pop(name, None)
    # slide relationships out of presentation.xml.rels
    kept = [m.group(0) for m in re.finditer(r'<Relationship[^>]*?/>', rels_text)
            if not re.search(r'relationships/slide"', m.group(0))]
    new_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                '<Relationships xmlns="%s">%s</Relationships>' % (PM, "".join(kept)))
    parts[pres_rels_name] = new_rels.encode("utf-8")
    return parts


def _content_types(parts):
    name = "[Content_Types].xml"
    text = parts[name].decode("utf-8")
    text = re.sub(r'<Override[^>]*PartName="/ppt/slides/[^"]*"[^>]*/>', "", text)
    text = re.sub(r'<Override[^>]*PartName="/ppt/notesSlides/[^"]*"[^>]*/>', "", text)
    additions = []
    for part in parts:
        if part.startswith("ppt/slides/slide") and part.endswith(".xml"):
            additions.append('<Override PartName="/%s" ContentType="%s"/>' % (part, SLIDE_CT))
        if part.startswith("ppt/notesSlides/notesSlide") and part.endswith(".xml"):
            additions.append('<Override PartName="/%s" ContentType="%s"/>' % (part, NOTES_CT))
    for ext, ct in (("png", "image/png"), ("jpeg", "image/jpeg"), ("jpg", "image/jpeg"),
                    ("emf", "image/x-emf"), ("svg", "image/svg+xml")):
        if not re.search(r'<Default Extension="%s"' % ext, text, re.I):
            if any(p.lower().endswith("." + ext) for p in parts):
                additions.append('<Default Extension="%s" ContentType="%s"/>' % (ext, ct))
    text = text.replace("</Types>", "".join(additions) + "</Types>")
    parts[name] = text.encode("utf-8")


def _presentation(parts, slide_parts):
    name = "ppt/presentation.xml"
    text = parts[name].decode("utf-8")
    rels_name = "ppt/_rels/presentation.xml.rels"
    rels_text = parts[rels_name].decode("utf-8")
    used = _rel_id_used(rels_text)
    ids, links = [], []
    for order, part in enumerate(slide_parts, 1):
        rid = _next_rel_id(used)
        links.append('<Relationship Id="%s" Type="%s/slide" Target="%s"/>'
                     % (rid, R, part[len("ppt/"):]))
        ids.append('<p:sldId id="%d" r:id="%s"/>' % (255 + order, rid))
    block = "<p:sldIdLst>%s</p:sldIdLst>" % "".join(ids)
    if re.search(r"<p:sldIdLst>.*?</p:sldIdLst>", text, re.S):
        text = re.sub(r"<p:sldIdLst>.*?</p:sldIdLst>", block, text, flags=re.S)
    elif "<p:sldIdLst/>" in text:
        text = text.replace("<p:sldIdLst/>", block)
    else:
        text = re.sub(r"(<p:sldSz[^>]*/>)", r"\1" + block, text, count=1)
    parts[name] = text.encode("utf-8")
    parts[rels_name] = rels_text.replace(
        "</Relationships>", "".join(links) + "</Relationships>").encode("utf-8")


def _app_props(parts, n_slides):
    name = "docProps/app.xml"
    if name not in parts:
        return
    text = parts[name].decode("utf-8", "replace")
    for tag in ("Slides", "slides"):
        text = re.sub(r"<%s>\d+</%s>" % (tag, tag), "<%s>%d</%s>" % (tag, n_slides, tag), text)
    parts[name] = text.encode("utf-8")


def build(template, slides, out_path, title="", author=""):
    """Write ``slides`` (list of build specs) into a copy of ``template``."""
    parts = read_parts(template)
    parts = _remove_slides(parts)
    media_seen = {}
    slide_parts, written = [], []
    for index, spec in enumerate(slides, 1):
        xml, rels = _render_slide(spec, index, media_seen, parts)
        name = "ppt/slides/slide%d.xml" % index
        parts[name] = xml.encode("utf-8")
        if rels:
            parts["ppt/slides/_rels/slide%d.xml.rels" % index] = (
                ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                 '<Relationships xmlns="%s">%s</Relationships>' % (PM, "".join(rels)))
                .encode("utf-8"))
        slide_parts.append(name)
        written.append(index)
    _presentation(parts, slide_parts)
    _content_types(parts)
    _app_props(parts, len(slides))
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zf:
        order = ["[Content_Types].xml"] + sorted(n for n in parts if n != "[Content_Types].xml")
        for name in order:
            if name in parts:
                zf.writestr(name, parts[name])
    return {"path": os.path.abspath(out_path), "slides": len(slides),
            "bytes": os.path.getsize(out_path)}


def _render_slide(spec, index, media_seen, parts):
    shapes = []
    rels = []
    rid = 1
    rid_layout = "rId1"
    rels.append('<Relationship Id="rId1" Type="%s" Target="%s"/>'
                % (LAYOUT_REL, os.path.relpath(spec["layout_part"], "ppt/slides").replace("\\", "/")))
    rid = 2
    sid = 2
    for shape in spec.get("shapes", []):
        sid += 1
        kind = shape.get("kind", "ph")
        if kind == "ph":
            shapes.append(ph_shape(sid, shape.get("name") or ("Placeholder %d" % sid),
                                   shape.get("ph_type"), shape.get("ph_idx"),
                                   shape.get("paragraphs") or [{"text": ""}],
                                   box=shape.get("box"), anchor=shape.get("anchor"),
                                   default_bullet=shape.get("bullet", "none" if shape.get("no_bullet") else None),
                                   autofit=shape.get("autofit")))
        elif kind == "text":
            shapes.append(text_shape(sid, shape.get("name") or ("TextBox %d" % sid),
                                     shape.get("paragraphs") or [{"text": ""}],
                                     shape["box"], anchor=shape.get("anchor"),
                                     default_bullet=shape.get("bullet"),
                                     autofit=shape.get("autofit"), fill=shape.get("fill"),
                                     line=shape.get("line")))
        elif kind == "pic":
            key = shape.get("media_key") or ("pic%d" % sid)
            if key not in media_seen:
                ext = (shape.get("media_ext") or "png").lower().lstrip(".")
                existing = [n for n in parts if n.startswith("ppt/media/")]
                index_media = 1
                while "ppt/media/tplimage%d.%s" % (index_media, ext) in existing:
                    index_media += 1
                media_seen[key] = "tplimage%d.%s" % (index_media, ext)
                parts["ppt/media/" + media_seen[key]] = shape["media"]
            rid_now = "rId%d" % rid
            rels.append('<Relationship Id="%s" Type="%s" Target="../media/%s"/>'
                        % (rid_now, IMAGE_REL, media_seen[key]))
            rid += 1
            shapes.append(pic_shape(sid, shape.get("name") or ("Picture %d" % sid), rid_now,
                                    shape["box"],
                                    ph_type=shape.get("ph_type", "pic"),
                                    ph_idx=shape.get("ph_idx"),
                                    descr=shape.get("descr", "")))
        elif kind == "table":
            shapes.append(table_shape(sid, shape.get("name") or ("Table %d" % sid),
                                      shape["box"], shape["rows"], shape["col_widths"],
                                      size_pt=shape.get("size_pt", 12.0),
                                      header_fill=shape.get("header_fill")))
        elif kind == "fld":
            shapes.append(fld_shape(sid, shape.get("name") or ("Slide Number %d" % sid),
                                    shape.get("ph_type", "sldNum"), shape.get("ph_idx"),
                                    shape.get("field", "slidenum"), str(index),
                                    box=shape.get("box"), size_pt=shape.get("size_pt"),
                                    colour=shape.get("colour"), align=shape.get("align", "r")))
    notes = spec.get("notes")
    if notes is not None:
        parts["ppt/notesSlides/notesSlide%d.xml" % index] = notes_xml(notes).encode("utf-8")
        parts["ppt/notesSlides/_rels/notesSlide%d.xml.rels" % index] = (
            ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
             '<Relationships xmlns="%s">'
             '<Relationship Id="rId1" Type="%s" Target="../slides/slide%d.xml"/>'
             '</Relationships>' % (PM, R + "/slide", index)).encode("utf-8"))
        rels.append('<Relationship Id="rId%d" Type="%s" Target="../notesSlides/notesSlide%d.xml"/>'
                    % (rid, NOTES_REL, index))
    return slide_xml(shapes, spec.get("name") or ""), rels
