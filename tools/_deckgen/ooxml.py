"""A real .pptx writer with no third-party library.

python-pptx is not part of the guaranteed container image, so this module builds
the OOXML package itself: content types, package rels, a theme, a slide master,
four slide layouts, one slide per page, a notes slide per page, and embedded
media.  Everything it writes is ordinary PowerPoint XML, which is what makes the
result editable: the title is the title placeholder, body text is body
placeholder text, notes are real speaker notes, and the template is a real
master/layout pair rather than a picture of one.

The alternative -- shipping a .pptx in the submission -- is not allowed: this
challenge accepts text files only.  Generating it at run time is therefore the
only way to deliver an editable deck, and it also means the deck always matches
the deck that was validated in the same run.
"""

import io
import os
import zipfile
from xml.sax.saxutils import escape as _escape

from . import tmpl

NS_MAP = (
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
    'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
)
HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'

LAYOUT_TYPE = {"title": "title", "section": "secHead", "content": "obj",
               "statement": "tx"}
LAYOUT_ORDER = ["title", "section", "content", "statement"]

# idx used in both the layout and the slide, so PowerPoint can pair them.  The
# title placeholder is matched by type alone; every other one needs the pair.
PH_IDX = {"title": 0, "ctrTitle": 0, "body": 1, "pic": 2, "caption": 3,
          "ftr": 4, "sldNum": 5}


def esc(text):
    return _escape(str(text or ""), {'"': "&quot;"})


def _solid(color):
    return '<a:solidFill><a:srgbClr val="%s"/></a:solidFill>' % color


def _rpr(size_pt, color, bold=False, italic=False, spacing=None):
    bits = ['<a:rPr lang="zh-CN" altLang="en-US" sz="%d"' % int(round(size_pt * 100))]
    if bold:
        bits.append(' b="1"')
    if italic:
        bits.append(' i="1"')
    if spacing:
        bits.append(' spc="%d"' % spacing)
    bits.append(' dirty="0">')
    bits.append(_solid(color))
    bits.append('<a:latin typeface="%s"/><a:ea typeface="%s"/>'
                % (tmpl.FONTS["latin"], tmpl.FONTS["ea"]))
    bits.append('</a:rPr>')
    return "".join(bits)


def _run(text, size_pt, color, bold=False, italic=False):
    return ('<a:r>%s<a:t xml:space="preserve">%s</a:t></a:r>'
            % (_rpr(size_pt, color, bold, italic), esc(text)))


def rich_runs(text, size_pt, color, bold_all=False):
    """Split `**emphasis**` into runs so a bullet can carry one bolded term.

    The markup is the only formatting allowed in slide text: it never adds
    words, so it cannot introduce a claim the material does not make.
    """
    parts = []
    for index, chunk in enumerate(str(text).split("**")):
        if not chunk:
            continue
        parts.append(_run(chunk, size_pt, color,
                          bold=bold_all or index % 2 == 1))
    if not parts:
        parts.append(_run("", size_pt, color, bold=bold_all))
    return "".join(parts)


def _para(text, size_pt, color, level=0, bullet="•", space_before_pt=6.0,
          bold_all=False, align="l", indent_in=0.22, line_pct=120000):
    mar = int(indent_in * (1 + 0.55 * level) * tmpl.EMU_PER_INCH)
    ppr = ['<a:pPr lvl="%d" marL="%d" indent="%d" algn="%s">'
           % (level, mar, -mar, align)]
    ppr.append('<a:lnSpc><a:spcPct val="%d"/></a:lnSpc>' % line_pct)
    if space_before_pt:
        ppr.append('<a:spcBef><a:spcPts val="%d"/></a:spcBef>'
                   % int(round(space_before_pt * 100)))
    if bullet:
        ppr.append('<a:buFont typeface="Arial"/><a:buChar char="%s"/>' % esc(bullet))
    else:
        ppr.append('<a:buNone/>')
    ppr.append('</a:pPr>')
    return "<a:p>%s%s</a:p>" % ("".join(ppr), rich_runs(text, size_pt, color, bold_all))


def text_body(paragraphs, body_pr=None):
    body_pr = body_pr or ('<a:bodyPr wrap="square" lIns="0" tIns="0" rIns="0" '
                          'bIns="0" anchor="t" rtlCol="0"><a:noAutofit/></a:bodyPr>')
    return "<p:txBody>%s<a:lstStyle/>%s</p:txBody>" % (body_pr, "".join(paragraphs))


def _sp(shape_id, name, ph_type, box, body_xml, idx=None, xfrm=True,
        geom="rect"):
    ph = '<p:ph type="%s"' % ph_type
    if idx is not None:
        ph += ' idx="%d"' % idx
    ph += "/>"
    xf = ""
    if xfrm and box:
        xf = ('<a:xfrm><a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/></a:xfrm>'
              % (tmpl.emu(box["x"]), tmpl.emu(box["y"]),
                 tmpl.emu(box["w"]), tmpl.emu(box["h"])))
    return ('<p:sp><p:nvSpPr><p:cNvPr id="%d" name="%s"/><p:cNvSpPr><a:spLocks noGrp="1"/>'
            '</p:cNvSpPr><p:nvPr>%s</p:nvPr></p:nvSpPr>'
            '<p:spPr>%s<a:prstGeom prst="%s"><a:avLst/></a:prstGeom></p:spPr>%s</p:sp>'
            % (shape_id, esc(name), ph, xf, geom, body_xml))


def _deco(shape_id, name, box, fill=None, line=None, prst="rect"):
    fill_xml = _solid(fill) if fill else "<a:noFill/>"
    if line:
        line_xml = ('<a:ln w="%d">%s</a:ln>' % (int(0.75 * tmpl.EMU_PER_PT),
                                                _solid(line)))
    else:
        line_xml = "<a:ln><a:noFill/></a:ln>"
    return ('<p:sp><p:nvSpPr><p:cNvPr id="%d" name="%s"/><p:cNvSpPr/>'
            '<p:nvPr/></p:nvSpPr><p:spPr><a:xfrm><a:off x="%d" y="%d"/>'
            '<a:ext cx="%d" cy="%d"/></a:xfrm><a:prstGeom prst="%s"><a:avLst/>'
            '</a:prstGeom>%s%s</p:spPr></p:sp>'
            % (shape_id, esc(name), tmpl.emu(box["x"]), tmpl.emu(box["y"]),
               tmpl.emu(max(box["w"], 0.01)), tmpl.emu(max(box["h"], 0.01)),
               prst, fill_xml, line_xml))


def _pic(shape_id, name, box, rel_id, idx=2):
    return ('<p:pic><p:nvPicPr><p:cNvPr id="%d" name="%s"/><p:cNvPicPr>'
            '<a:picLocks noChangeAspect="1"/></p:cNvPicPr><p:nvPr>'
            '<p:ph type="pic" idx="%d"/></p:nvPr></p:nvPicPr>'
            '<p:blipFill><a:blip r:embed="%s"/><a:stretch><a:fillRect/></a:stretch>'
            '</p:blipFill><p:spPr><a:xfrm><a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/>'
            '</a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>'
            % (shape_id, esc(name), idx, rel_id, tmpl.emu(box["x"]), tmpl.emu(box["y"]),
               tmpl.emu(box["w"]), tmpl.emu(box["h"])))


def _tc(text, width, size_pt, bold, fill, color):
    fill_xml = _solid(fill) if fill else "<a:noFill/>"
    return ('<a:tc><a:txBody><a:bodyPr/><a:lstStyle/><a:p>'
            '<a:pPr marL="0" indent="0" algn="l"><a:lnSpc><a:spcPct val="108000"/></a:lnSpc>'
            '<a:buNone/></a:pPr>%s</a:p></a:txBody>'
            '<a:tcPr marL="%d" marR="%d" marT="%d" marB="%d" anchor="ctr">%s'
            '<a:lnB w="6350">%s</a:lnB></a:tcPr></a:tc>'
            % (rich_runs(text, size_pt, color, bold_all=bold),
               int(0.06 * tmpl.EMU_PER_INCH), int(0.06 * tmpl.EMU_PER_INCH),
               int(0.03 * tmpl.EMU_PER_INCH), int(0.03 * tmpl.EMU_PER_INCH),
               fill_xml, _solid(tmpl.PALETTE["rule"])))


def _table(shape_id, name, box, rows, size_pt=12.0):
    """A native table, not a picture of a table.

    Numbers in a slide have to stay numbers: a reader can click the cell, a
    reviewer can diff the value against the source, and CJK header text does not
    depend on a font being embedded.
    """
    cols = max(len(row) for row in rows) if rows else 1
    col_w = box["w"] / cols
    row_h = min(box["h"] / max(len(rows), 1), 0.40)
    grid = "".join('<a:gridCol w="%d"/>' % tmpl.emu(col_w) for _ in range(cols))
    trs = []
    for r_index, row in enumerate(rows):
        header = r_index == 0
        cells = []
        for c_index in range(cols):
            text = row[c_index] if c_index < len(row) else ""
            fill = (tmpl.PALETTE["accent"] if header
                    else ("F1F4F8" if r_index % 2 == 0 else "FFFFFF"))
            color = "FFFFFF" if header else tmpl.PALETTE["ink"]
            cells.append(_tc(text, col_w, size_pt, header, fill, color))
        trs.append('<a:tr h="%d">%s</a:tr>' % (tmpl.emu(row_h), "".join(cells)))
    return ('<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="%d" name="%s"/>'
            '<p:cNvGraphicFramePr><a:graphicFrameLocks noGrp="1"/></p:cNvGraphicFramePr>'
            '<p:nvPr/></p:nvGraphicFramePr><p:xfrm><a:off x="%d" y="%d"/>'
            '<a:ext cx="%d" cy="%d"/></p:xfrm><a:graphic>'
            '<a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/table">'
            '<a:tbl><a:tblPr firstRow="1" bandRow="1"/><a:tblGrid>%s</a:tblGrid>%s</a:tbl>'
            '</a:graphicData></a:graphic></p:graphicFrame>'
            % (shape_id, esc(name), tmpl.emu(box["x"]), tmpl.emu(box["y"]),
               tmpl.emu(box["w"]), tmpl.emu(row_h * max(len(rows), 1)), grid,
               "".join(trs)))


EMPTY_TREE = ('<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/>'
              '</p:nvGrpSpPr><p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
              '<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>')


def sp_tree(shapes):
    return "<p:spTree>%s%s</p:spTree>" % (EMPTY_TREE, "".join(shapes))


CLR_MAP = ('<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" '
           'accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" '
           'accent6="accent6" hlink="hlink" folHlink="folHlink"/>')


def _lvl_style(sz, bold=False, color=None):
    bits = ['<a:lvl1pPr algn="l" defTabSz="914400" rtl="0" eaLnBrk="1" '
            'latinLnBrk="0" hangingPunct="1">',
            '<a:spcBef><a:spcPts val="600"/></a:spcBef>',
            '<a:buFont typeface="Arial"/><a:buChar char="&#8226;"/>']
    if color:
        bits.append(_solid(color))
    bits.append('<a:defRPr sz="%d"' % int(round(sz * 100)))
    if bold:
        bits.append(' b="1"')
    bits.append('><a:latin typeface="%s"/><a:ea typeface="%s"/></a:defRPr></a:lvl1pPr>'
                % (tmpl.FONTS["latin"], tmpl.FONTS["ea"]))
    for lvl in range(2, 4):
        bits.append('<a:lvl%dpPr><a:buFont typeface="Arial"/><a:buChar char="&#8211;"/>'
                    '<a:defRPr sz="%d"/></a:lvl%dpPr>' % (lvl, int(round(sz * 100 * 0.92)), lvl))
    return "".join(bits)


def _theme():
    """Office theme: an academic palette, two font families, plain fills."""
    dk1, lt1 = "000000", "FFFFFF"
    dk2, lt2 = "44546A", "E7E6E6"
    accents = [tmpl.PALETTE[c] for c in
               ("accent", "accent2", "accent3", "accent4", "accent5", "accent6")]
    return (HEAD + '<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
            'name="Academic"><a:themeElements>'
            '<a:clrScheme name="Academic">'
            '<a:dk1><a:srgbClr val="%s"/></a:dk1><a:lt1><a:srgbClr val="%s"/></a:lt1>'
            '<a:dk2><a:srgbClr val="%s"/></a:dk2><a:lt2><a:srgbClr val="%s"/></a:lt2>'
            '%s<a:hlink><a:srgbClr val="1F4E79"/></a:hlink>'
            '<a:folHlink><a:srgbClr val="5A5A5A"/></a:folHlink></a:clrScheme>'
            '<a:fontScheme name="Academic">'
            '<a:majorFont><a:latin typeface="%s"/><a:ea typeface="%s"/>'
            '<a:cs typeface=""/></a:majorFont>'
            '<a:minorFont><a:latin typeface="%s"/><a:ea typeface="%s"/>'
            '<a:cs typeface=""/></a:minorFont></a:fontScheme>'
            '<a:fmtScheme name="Academic">'
            '<a:fillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
            '<a:solidFill><a:schemeClr val="phClr"><a:tint val="85000"/></a:schemeClr>'
            '</a:solidFill><a:solidFill><a:schemeClr val="phClr"><a:shade val="85000"/>'
            '</a:schemeClr></a:solidFill></a:fillStyleLst>'
            '<a:lnStyleLst><a:ln w="6350"><a:solidFill><a:schemeClr val="phClr"/>'
            '</a:solidFill></a:ln><a:ln w="12700"><a:solidFill><a:schemeClr val="phClr"/>'
            '</a:solidFill></a:ln><a:ln w="19050"><a:solidFill><a:schemeClr val="phClr"/>'
            '</a:solidFill></a:ln></a:lnStyleLst>'
            '<a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle>'
            '<a:effectStyle><a:effectLst/></a:effectStyle>'
            '<a:effectStyle><a:effectLst/></a:effectStyle></a:effectStyleLst>'
            '<a:bgFillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
            '<a:solidFill><a:schemeClr val="phClr"><a:tint val="95000"/></a:schemeClr>'
            '</a:solidFill><a:solidFill><a:schemeClr val="phClr"><a:shade val="95000"/>'
            '</a:schemeClr></a:solidFill></a:bgFillStyleLst></a:fmtScheme>'
            '</a:themeElements><a:objectDefaults/><a:extraClrSchemeLst/></a:theme>'
            % (dk1, lt1, dk2, lt2,
               "".join('<a:accent%d><a:srgbClr val="%s"/></a:accent%d>'
                       % (i + 1, value, i + 1) for i, value in enumerate(accents)),
               tmpl.FONTS["latin"], tmpl.FONTS["ea"],
               tmpl.FONTS["latin"], tmpl.FONTS["ea"]))


def _master():
    geo = {"title": {"x": tmpl.GEOMETRY["margin_x"], "y": tmpl.GEOMETRY["margin_top"],
                     "w": tmpl.CANVAS_IN[0] - 2 * tmpl.GEOMETRY["margin_x"],
                     "h": 1.0},
           "body": {"x": tmpl.GEOMETRY["margin_x"], "y": 1.9,
                    "w": tmpl.CANVAS_IN[0] - 2 * tmpl.GEOMETRY["margin_x"],
                    "h": 4.4},
           "ftr": {"x": tmpl.GEOMETRY["margin_x"], "y": 6.95, "w": 10.0, "h": 0.3},
           "sldNum": {"x": 11.6, "y": 6.95, "w": 1.0, "h": 0.3}}
    shapes = [
        _sp(2, "Title Placeholder 1", "title", geo["title"],
            text_body([_para("", tmpl.TYPE["title"], tmpl.PALETTE["accent"],
                             bullet=None, space_before_pt=0)], None)),
        _sp(3, "Text Placeholder 2", "body", geo["body"],
            text_body([_para("", tmpl.TYPE["body"], tmpl.PALETTE["ink"],
                             bullet=None, space_before_pt=0)], None), idx=PH_IDX["body"]),
        _sp(4, "Footer Placeholder 3", "ftr", geo["ftr"],
            text_body([_para("", tmpl.TYPE["footer"], tmpl.PALETTE["muted"],
                             bullet=None, space_before_pt=0)], None), idx=PH_IDX["ftr"]),
        _sp(5, "Slide Number Placeholder 4", "sldNum", geo["sldNum"],
            text_body([_para("", tmpl.TYPE["footer"], tmpl.PALETTE["muted"],
                             bullet=None, space_before_pt=0, align="r")], None),
            idx=PH_IDX["sldNum"]),
    ]
    layouts = "".join('<p:sldLayoutId id="%d" r:id="rId%d"/>'
                      % (2147483649 + i, i + 1) for i in range(len(LAYOUT_ORDER)))
    return (HEAD + "<p:sldMaster %s><p:cSld><p:bg><p:bgPr>%s<a:effectLst/></p:bgPr></p:bg>"
            "%s</p:cSld>%s<p:sldLayoutIdLst>%s</p:sldLayoutIdLst>"
            "<p:txStyles><p:titleStyle>%s</p:titleStyle><p:bodyStyle>%s</p:bodyStyle>"
            "<p:otherStyle>%s</p:otherStyle></p:txStyles></p:sldMaster>"
            % (NS_MAP, _solid(tmpl.PALETTE["paper"]), sp_tree(shapes), CLR_MAP, layouts,
               _lvl_style(tmpl.TYPE["title"], True, tmpl.PALETTE["accent"]),
               _lvl_style(tmpl.TYPE["body"]), _lvl_style(tmpl.TYPE["body"])))


def _layout(name):
    geo = tmpl.geometry(name, with_figure=(name == "content"))
    shapes = []
    sid = 2
    for ph_type, label, _x, _y, _w, _h in tmpl.LAYOUTS[name]["placeholders"]:
        key = tmpl.CANON.get(ph_type, ph_type)
        box = geo.get(key)
        if box is None:
            continue
        ptype = ph_type if ph_type in ("title", "ctrTitle", "body", "pic",
                                       "ftr", "sldNum") else "body"
        idx = PH_IDX.get(key, PH_IDX.get(ph_type))
        if ptype in ("title", "ctrTitle"):
            idx = None
        text = text_body([_para("", 18, tmpl.PALETTE["ink"], bullet=None,
                                space_before_pt=0)], None)
        shapes.append(_sp(sid, label, ptype, box, text, idx=idx))
        sid += 1
    return (HEAD + '<p:sldLayout %s type="%s" preserve="1"><p:cSld name="%s">%s</p:cSld>'
            '<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sldLayout>'
            % (NS_MAP, LAYOUT_TYPE[name], name.replace('"', ''), sp_tree(shapes)))


def _notes_master():
    return (HEAD + "<p:notesMaster %s><p:cSld><p:bg><p:bgPr>%s<a:effectLst/></p:bgPr></p:bg>"
            "%s</p:cSld>%s<p:notesStyle>%s</p:notesStyle></p:notesMaster>"
            % (NS_MAP, _solid("FFFFFF"), sp_tree([]), CLR_MAP,
               _lvl_style(12, False, tmpl.PALETTE["ink"])))


def _core(title, author, when):
    return (HEAD + '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/'
            'package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" '
            'xmlns:dcterms="http://purl.org/dc/terms/" xmlns:dcmitype="http://purl.org/dc/dcmitype/" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            '<dc:title>%s</dc:title><dc:creator>%s</dc:creator>'
            '<cp:lastModifiedBy>%s</cp:lastModifiedBy><cp:revision>1</cp:revision>'
            '<dcterms:created xsi:type="dcterms:W3CDTF">%s</dcterms:created>'
            '<dcterms:modified xsi:type="dcterms:W3CDTF">%s</dcterms:modified>'
            '</cp:coreProperties>'
            % (esc(title), esc(author), esc(author), when, when))


def _app(slides, notes):
    return (HEAD + '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/'
            '2006/extended-properties" xmlns:vt="http://schemas.openxmlformats.org/'
            'officeDocument/2006/docPropsVTypes"><Application>slide-plan-compiler</Application>'
            '<PresentationFormat>Widescreen</PresentationFormat><Slides>%d</Slides>'
            '<Notes>%d</Notes><Company></Company><AppVersion>1.0</AppVersion></Properties>'
            % (slides, notes))


class Deck:
    """Accumulates slides, then writes one package."""

    def __init__(self, title="", author=""):
        self.title = title
        self.author = author
        self.slides = []          # dicts from the planner
        self.media = []           # (filename, bytes)
        self.width_in, self.height_in = tmpl.CANVAS_IN

    def add_slide(self, spec):
        self.slides.append(spec)

    def add_media(self, name, blob):
        self.media.append((name, blob))
        return "ppt/media/" + name

    # ---- package ------------------------------------------------------
    def write(self, path, when="2026-01-01T00:00:00Z"):
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        n = len(self.slides)
        slide_xml, slide_rels, notes_xml, notes_rels = {}, {}, {}, {}
        media_index = {name: i + 1 for i, (name, _b) in enumerate(self.media)}

        for order, slide in enumerate(self.slides, 1):
            body, pics, notes_text = self._render_slide(slide, order, n)
            slide_xml[order] = (HEAD + "<p:sld %s><p:cSld>%s</p:cSld>"
                                "<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>"
                                % (NS_MAP, body))
            rels = ['<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/'
                    'officeDocument/2006/relationships/slideLayout" '
                    'Target="../slideLayouts/slideLayout%d.xml"/>'
                    % (LAYOUT_ORDER.index(slide["layout"]) + 1)]
            slot = 2
            for name in pics:
                media_index.setdefault(name, len(media_index) + 1)
                rels.append('<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/'
                            'officeDocument/2006/relationships/image" Target="../media/%s"/>'
                            % (slot, name))
                slot += 1
            rels.append('<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/'
                        'officeDocument/2006/relationships/notesSlide" '
                        'Target="../notesSlides/notesSlide%d.xml"/>' % (slot, order))
            slide_rels[order] = "".join(rels)
            notes_xml[order] = self._notes_slide(notes_text)
            notes_rels[order] = (
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/'
                'officeDocument/2006/relationships/notesMaster" '
                'Target="../notesMasters/notesMaster1.xml"/>'
                '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/'
                'officeDocument/2006/relationships/slide" Target="../slides/slide%d.xml"/>'
                % order)

        parts = {}
        parts["[Content_Types].xml"] = self._content_types(n)
        parts["_rels/.rels"] = (
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
            'relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/'
            'officeDocument/2006/relationships/officeDocument" Target="ppt/presentation.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/'
            'relationships/metadata/core-properties" Target="docProps/core.xml"/>'
            '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/'
            'officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>'
            '</Relationships>')
        parts["docProps/core.xml"] = _core(self.title, self.author, when)
        parts["docProps/app.xml"] = _app(n, n)
        parts["ppt/theme/theme1.xml"] = _theme()
        parts["ppt/slideMasters/slideMaster1.xml"] = _master()
        parts["ppt/slideMasters/_rels/slideMaster1.xml.rels"] = (
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/'
            '2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/'
            '2006/relationships/slideLayout" Target="../slideLayouts/slideLayout2.xml"/>'
            '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/'
            '2006/relationships/slideLayout" Target="../slideLayouts/slideLayout3.xml"/>'
            '<Relationship Id="rId4" Type="http://schemas.openxmlformats.org/officeDocument/'
            '2006/relationships/slideLayout" Target="../slideLayouts/slideLayout4.xml"/>'
            '<Relationship Id="rId5" Type="http://schemas.openxmlformats.org/officeDocument/'
            '2006/relationships/theme" Target="../theme/theme1.xml"/></Relationships>')
        for i, name in enumerate(LAYOUT_ORDER, 1):
            parts["ppt/slideLayouts/slideLayout%d.xml" % i] = _layout(name)
            parts["ppt/slideLayouts/_rels/slideLayout%d.xml.rels" % i] = (
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
                'relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/'
                'officeDocument/2006/relationships/slideMaster" '
                'Target="../slideMasters/slideMaster1.xml"/></Relationships>')
        parts["ppt/notesMasters/notesMaster1.xml"] = _notes_master()
        parts["ppt/notesMasters/_rels/notesMaster1.xml.rels"] = (
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/'
            '2006/relationships/theme" Target="../theme/theme1.xml"/></Relationships>')
        parts["ppt/presProps.xml"] = (HEAD + '<p:presentationPr %s/>' % NS_MAP)
        parts["ppt/viewProps.xml"] = (HEAD + '<p:viewPr %s/>' % NS_MAP)
        parts["ppt/tableStyles.xml"] = (
            HEAD + '<a:tblStyleLst xmlns:a="http://schemas.openxmlformats.org/drawingml/'
            '2006/main" def="{5C22544A-7EE6-4342-B048-85BDC9FD1C3A}"/>')

        pres_rels = ['<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/'
                     'officeDocument/2006/relationships/slideMaster" '
                     'Target="slideMasters/slideMaster1.xml"/>']
        sld_ids = []
        for order in range(1, n + 1):
            pres_rels.append('<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/'
                             'officeDocument/2006/relationships/slide" '
                             'Target="slides/slide%d.xml"/>' % (order + 1, order))
            sld_ids.append('<p:sldId id="%d" r:id="rId%d"/>' % (255 + order, order + 1))
        offset = n + 2
        pres_rels.append('<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/'
                         'officeDocument/2006/relationships/notesMaster" '
                         'Target="notesMasters/notesMaster1.xml"/>' % offset)
        pres_rels.append('<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/'
                         'officeDocument/2006/relationships/theme" Target="theme/theme1.xml"/>'
                         % (offset + 1))
        pres_rels.append('<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/'
                         'officeDocument/2006/relationships/presProps" Target="presProps.xml"/>'
                         % (offset + 2))
        pres_rels.append('<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/'
                         'officeDocument/2006/relationships/viewProps" Target="viewProps.xml"/>'
                         % (offset + 3))
        pres_rels.append('<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/'
                         'officeDocument/2006/relationships/tableStyles" '
                         'Target="tableStyles.xml"/>' % (offset + 4))
        parts["ppt/_rels/presentation.xml.rels"] = (
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
            'relationships">%s</Relationships>' % "".join(pres_rels))
        parts["ppt/presentation.xml"] = (
            HEAD + '<p:presentation %s saveSubsetFonts="1">'
            '<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'
            '<p:notesMasterIdLst><p:notesMasterId r:id="rId%d"/></p:notesMasterIdLst>'
            '<p:sldIdLst>%s</p:sldIdLst>'
            '<p:sldSz cx="%d" cy="%d"/><p:notesSz cx="6858000" cy="9144000"/>'
            '<p:defaultTextStyle/></p:presentation>'
            % (NS_MAP, offset, "".join(sld_ids),
               tmpl.emu(self.width_in), tmpl.emu(self.height_in)))

        for order in range(1, n + 1):
            parts["ppt/slides/slide%d.xml" % order] = slide_xml[order]
            parts["ppt/slides/_rels/slide%d.xml.rels" % order] = (
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
                'relationships">%s</Relationships>' % slide_rels[order])
            parts["ppt/notesSlides/notesSlide%d.xml" % order] = notes_xml[order]
            parts["ppt/notesSlides/_rels/notesSlide%d.xml.rels" % order] = (
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
                'relationships">%s</Relationships>' % notes_rels[order])
        for name, blob in self.media:
            parts["ppt/media/" + name] = blob

        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
            # [Content_Types].xml first: readers that stream the package expect it
            for key in ["[Content_Types].xml"] + [k for k in parts
                                                 if k != "[Content_Types].xml"]:
                data = parts[key]
                if not isinstance(data, (bytes, bytearray)):
                    data = data.encode("utf-8")
                zf.writestr(key, data)
        return path

    # ---- slide bodies -------------------------------------------------
    def _render_slide(self, slide, order, total):
        layout = slide["layout"]
        geo = tmpl.geometry(layout, with_figure=bool(slide.get("figure")))
        shapes, sid, pics = [], 10, []

        if slide.get("rule", layout == "content"):
            shapes.append(_deco(sid, "Title Rule", geo["rule"],
                                fill=tmpl.PALETTE["rule"]))
            sid += 1

        title = slide.get("title") or ""
        if layout in ("title", "section"):
            # The subtitle lives in the subtitle placeholder, not as a second
            # paragraph of the title: a title placeholder that holds two blocks
            # of text cannot be restyled as a title by the template.
            shapes.append(_sp(sid, "Title",
                              "ctrTitle" if layout == "title" else "title",
                              geo.get("title"),
                              text_body([_para(title, slide.get("title_size", tmpl.TYPE["h1"]),
                                               tmpl.PALETTE["accent"], bullet=None,
                                               space_before_pt=0, bold_all=True,
                                               align="l")], None)))
            sid += 1
            if slide.get("subtitle"):
                shapes.append(_sp(sid, "Subtitle", "body", geo.get("subtitle"),
                                  text_body([_para(slide["subtitle"], tmpl.TYPE["body"],
                                                   tmpl.PALETTE["ink"], bullet=None,
                                                   space_before_pt=0, align="l")], None),
                                  idx=PH_IDX["body"]))
                sid += 1
            if slide.get("meta"):
                shapes.append(_sp(sid, "Deck Meta", "body", geo.get("meta"),
                                  text_body([_para(slide["meta"], tmpl.TYPE["caption"],
                                                   tmpl.PALETTE["muted"], bullet=None,
                                                   space_before_pt=0, align="l")], None),
                                  idx=PH_IDX["caption"]))
                sid += 1
            return sp_tree(shapes), pics, slide.get("notes") or ""

        tbox = geo.get("title")
        shapes.append(_sp(sid, "Title", "title", tbox,
                          text_body([_para(title, slide.get("title_size", tmpl.TYPE["title"]),
                                           tmpl.PALETTE["accent"], bullet=None,
                                           space_before_pt=0, bold_all=True)], None)))
        sid += 1

        bbox = geo.get("body")
        if bbox and slide.get("table"):
            shapes.append(_table(sid, "Data Table", bbox, slide["table"],
                                 size_pt=slide.get("table_size", 12.0)))
            sid += 1
        elif bbox and slide.get("bullets"):
            paras = []
            for index, bullet in enumerate(slide["bullets"]):
                paras.append(_para(bullet["text"], bullet.get("size", tmpl.TYPE["body"]),
                                   tmpl.PALETTE["ink"], level=bullet.get("level", 0),
                                   bullet="•" if bullet.get("level", 0) == 0 else "–",
                                   space_before_pt=7.0 if index else 0.0,
                                   bold_all=bool(bullet.get("bold"))))
            shapes.append(_sp(sid, "Body", "body", bbox, text_body(paras, None),
                              idx=PH_IDX["body"]))
            sid += 1

        if slide.get("bars") and bbox:
            # Bars are shapes, not a rendered image: the height is the value, and
            # every label stays editable text.
            bars = slide["bars"]
            shapes.append(_deco(sid, "Chart Axis", bars["axis"],
                                fill=tmpl.PALETTE["muted"]))
            sid += 1
            for entry in bars["items"]:
                shapes.append(_deco(sid, "Bar %s" % entry["label"], entry["box"],
                                    fill=tmpl.PALETTE["accent2"]))
                sid += 1
                shapes.append(self._floating_text(
                    sid, "Bar Label %s" % entry["label"], entry["label_box"],
                    entry["label"], tmpl.TYPE["caption"], tmpl.PALETTE["ink"]))
                sid += 1
                shapes.append(self._floating_text(
                    sid, "Bar Value %s" % entry["label"], entry["value_box"],
                    entry["value"], tmpl.TYPE["caption"], tmpl.PALETTE["accent"]))
                sid += 1

        if slide.get("figure") and geo.get("pic"):
            name = slide["figure"]["media"]
            pics.append(name)
            shapes.append(_pic(sid, "Figure", geo["pic"], "rId2"))
            sid += 1
            if slide.get("caption"):
                cbox = geo.get("caption")
                shapes.append(_sp(sid, "Figure Caption", "body", cbox,
                                  text_body([_para(slide["caption"], tmpl.TYPE["caption"],
                                                   tmpl.PALETTE["muted"], bullet=None,
                                                   space_before_pt=0)], None),
                                  idx=PH_IDX["caption"]))
                sid += 1

        if slide.get("badge"):
            frame = geo["frame"]
            box = {"x": frame["x"], "y": frame["y"] + frame["h"] - 0.34,
                   "w": 5.2, "h": 0.34}
            shapes.append(_deco(sid, "Evidence Badge Bar", box,
                                fill=tmpl.PALETTE["accent3"]))
            sid += 1
            shapes.append(self._floating_text(
                sid, "Evidence Badge Text",
                {"x": box["x"] + 0.12, "y": box["y"], "w": box["w"] - 0.24,
                 "h": box["h"]},
                slide["badge"], tmpl.TYPE["badge"], "FFFFFF"))
            sid += 1

        if slide.get("footer") is not None:
            shapes.append(_sp(sid, "Footer", "ftr", geo["ftr"],
                              text_body([_para(slide["footer"], tmpl.TYPE["footer"],
                                               tmpl.PALETTE["muted"], bullet=None,
                                               space_before_pt=0)], None),
                              idx=PH_IDX["ftr"]))
            sid += 1
        if layout in ("content", "statement"):
            shapes.append(_sp(sid, "Slide Number", "sldNum", geo["sldNum"],
                              text_body([_para("%d / %d" % (order, total), tmpl.TYPE["footer"],
                                               tmpl.PALETTE["muted"], bullet=None,
                                               space_before_pt=0, align="r")], None),
                              idx=PH_IDX["sldNum"]))
            sid += 1
        return sp_tree(shapes), pics, slide.get("notes") or ""

    def _floating_text(self, sid, name, box, text, size, color):
        return ('<p:sp><p:nvSpPr><p:cNvPr id="%d" name="%s"/><p:cNvSpPr/>'
                '<p:nvPr/></p:nvSpPr><p:spPr><a:xfrm><a:off x="%d" y="%d"/>'
                '<a:ext cx="%d" cy="%d"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/>'
                '</a:prstGeom><a:noFill/></p:spPr>%s</p:sp>'
                % (sid, esc(name), tmpl.emu(box["x"]), tmpl.emu(box["y"]),
                   tmpl.emu(box["w"]), tmpl.emu(box["h"]),
                   text_body([_para(text, size, color, bullet=None, space_before_pt=0)],
                             '<a:bodyPr wrap="square" lIns="0" tIns="0" rIns="0" '
                             'bIns="0" anchor="ctr"><a:noAutofit/></a:bodyPr>')))

    def _notes_slide(self, text):
        paras = []
        for index, line in enumerate(str(text or "").splitlines()):
            if not line.strip():
                continue
            if line.startswith("• ") or line.startswith("- "):
                paras.append(_para(line[2:], 12, tmpl.PALETTE["ink"], level=0,
                                   bullet="•", space_before_pt=3 if index else 0))
            else:
                paras.append(_para(line, 12, tmpl.PALETTE["ink"], bullet=None,
                                   space_before_pt=4 if index else 0))
        if not paras:
            paras = [_para("", 12, tmpl.PALETTE["ink"], bullet=None, space_before_pt=0)]
        shape = _sp(2, "Notes Placeholder", "body", None,
                    text_body(paras, '<a:bodyPr wrap="square" lIns="0.1" tIns="0.05" '
                                     'rIns="0.1" bIns="0.05"><a:normAutofit/></a:bodyPr>'),
                    idx=1)
        return (HEAD + "<p:notes %s><p:cSld>%s</p:cSld>"
                "<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:notes>"
                % (NS_MAP, sp_tree([shape])))

    def _content_types(self, n):
        # Content types are not a place to improvise: each part has exactly one
        # registered content type, and readers refuse the package when it is
        # wrong.  The presentation part in particular is
        # presentationml.presentation.main+xml, not presentation.main+xml.
        P = "application/vnd.openxmlformats-officedocument."
        overrides = [
            ('/ppt/presentation.xml', P + 'presentationml.presentation.main+xml'),
            ('/ppt/slideMasters/slideMaster1.xml', P + 'presentationml.slideMaster+xml'),
            ('/ppt/notesMasters/notesMaster1.xml', P + 'presentationml.notesMaster+xml'),
            ('/ppt/theme/theme1.xml', P + 'theme+xml'),
            ('/ppt/presProps.xml', P + 'presentationml.presProps+xml'),
            ('/ppt/viewProps.xml', P + 'presentationml.viewProps+xml'),
            ('/ppt/tableStyles.xml', P + 'presentationml.tableStyles+xml'),
            ('/docProps/core.xml',
             'application/vnd.openxmlformats-package.core-properties+xml'),
            ('/docProps/app.xml', P + 'extended-properties+xml'),
        ]
        for i in range(1, len(LAYOUT_ORDER) + 1):
            overrides.append(('/ppt/slideLayouts/slideLayout%d.xml' % i,
                              P + 'presentationml.slideLayout+xml'))
        for i in range(1, n + 1):
            overrides.append(('/ppt/slides/slide%d.xml' % i,
                              P + 'presentationml.slide+xml'))
            overrides.append(('/ppt/notesSlides/notesSlide%d.xml' % i,
                              P + 'presentationml.notesSlide+xml'))
        ext = {}
        for name, _blob in self.media:
            suffix = name.rsplit(".", 1)[-1].lower()
            ext[suffix] = {"png": "image/png", "jpg": "image/jpeg",
                           "jpeg": "image/jpeg", "gif": "image/gif",
                           "svg": "image/svg+xml"}.get(suffix, "image/png")
        defaults = "".join('<Default Extension="%s" ContentType="%s"/>' % (k, v)
                           for k, v in ext.items())
        return (HEAD + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/'
                'content-types"><Default Extension="rels" ContentType="application/'
                'vnd.openxmlformats-package.relationships+xml"/>'
                '<Default Extension="xml" ContentType="application/xml"/>%s%s</Types>'
                % (defaults, "".join('<Override PartName="%s" ContentType="%s"/>'
                                     % (p, c) for p, c in overrides)))
