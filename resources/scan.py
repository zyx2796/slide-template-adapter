"""Read whatever the case actually contains, and keep where each block came from.

The evidence map is worth nothing if the locator is invented, so every block
carries the file it came from and the position inside that file: a page number
for a PDF, a line range and its nearest heading for Markdown/LaTeX, a paragraph
index for docx, a table name and row count for CSV.

Three text extractors are tried for PDFs, in order of fidelity, because the
container is not guaranteed to have any particular one: pypdf, then the
`pdftotext` binary, then a very small parser that decompresses content streams
and pulls the strings out of text operators.  The last one loses layout but
still gives real sentences, which is enough to quote from -- and it is reported
as the method used, so nobody mistakes it for a structured extraction.
"""

import io
import os
import re
import zipfile
import zlib

TEXT_EXT = {".md", ".markdown", ".txt", ".tex", ".rst", ".text"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".svg"}

# A run must never read its own output as if it were the paper.  When the input
# folder happens to sit next to (or contain) an output folder -- a user re-running
# on their own directory, a selftest with --keep -- these names are skipped, so
# EVIDENCE_MAP.md can never become a "source" for the next deck.
SKIP_DIRS = {"_out", "_work", "output", "outputs", "work", "stage", "__pycache__",
             ".git", "node_modules", ".venv", "venv"}
GENERATED = {"slide_plan.json", "evidence_map.json", "evidence_map.md",
             "speaker_notes.md", "change_log.md", "limits.md", "checks.json",
             "source_map.json", "result.json", "deck.pptx", "preview.pdf",
             "preview_slide01.png"}
TABLE_EXT = {".csv", ".tsv"}

HEADING = re.compile(r"^\s{0,3}(#{1,4})\s+(.+?)\s*$")
LATEX_SECTION = re.compile(r"^\s*\\(section|subsection|subsubsection)\*?\{([^}]*)\}")
PDF_OP_TEXT = re.compile(r"\((?:\\.|[^\\()])*\)")


# --------------------------------------------------------------- text ----
def read_text_file(path):
    for encoding in ("utf-8", "utf-8-sig", "gb18030", "latin-1"):
        try:
            with open(path, encoding=encoding, errors="strict") as handle:
                return handle.read(), encoding
        except (UnicodeDecodeError, LookupError):
            continue
    with open(path, encoding="utf-8", errors="replace") as handle:
        return handle.read(), "utf-8-replace"


def blocks_from_markup(text, path, kind="md"):
    """Paragraph blocks with line numbers and the heading they sit under."""
    blocks, section, buf, start = [], "", [], 0
    lines = text.splitlines()

    def flush(end):
        body = "\n".join(buf).strip()
        if body:
            blocks.append({"text": body, "path": path, "section": section,
                           "locator": "L%d-%d" % (start, end) if end > start
                                      else "L%d" % start,
                           "kind": kind})
        buf.clear()

    for index, line in enumerate(lines, 1):
        match = HEADING.match(line) or LATEX_SECTION.match(line)
        if match:
            flush(index - 1)
            title = match.group(2).strip().lstrip("#").strip()
            section = title
            blocks.append({"text": title, "path": path, "section": title,
                           "locator": "L%d" % index, "kind": "heading"})
            start = index + 1
            continue
        if not line.strip():
            flush(index - 1)
            start = index + 1
            continue
        if not buf:
            start = index
        buf.append(line)
    flush(len(lines))
    return blocks


def blocks_from_pdf(path):
    """Page blocks, with the extractor that produced them recorded.

    A caption is cut out as its own block.  PDF text arrives as one long run of
    lines with no blank-line structure, so splitting on blank lines alone would
    bury "Figure 2. ..." inside a page-sized paragraph and the registry would find
    no figures at all in an otherwise perfectly good paper.
    """
    text, method = _pdf_text(path)
    blocks = []
    for page_no, page_text in enumerate(text, 1):
        if not page_text:
            continue
        blocks.extend(_split_page(page_text, path, page_no))
    return blocks, method


SECTION_WORDS = {"abstract", "introduction", "background", "methods", "method",
                 "materials and methods", "results", "discussion", "conclusion",
                 "conclusions", "references", "acknowledgements", "figure captions",
                 "摘要", "引言", "方法", "结果", "讨论", "结论", "参考文献"}


def _split_page(page_text, path, page_no):
    """One page of PDF text into paragraphs, headings and caption blocks.

    PDF text has no blank-line structure, so a running head like "Methods" sits
    in the middle of a paragraph.  Left there it becomes a bullet on a slide
    ("Methods Retinal sections were prepared ..."), which is exactly the
    paragraph-slicing the task warns about.
    """
    from figs import CAPTION as CAPTION_LINE

    blocks, buf, caption_buf = [], [], []
    section = ""

    def flush_para():
        if buf:
            blocks.append({"text": " ".join(buf).strip(), "path": path,
                           "section": section, "locator": "p.%d" % page_no,
                           "kind": "pdf"})
            buf.clear()

    def flush_caption():
        if caption_buf:
            blocks.append({"text": " ".join(caption_buf).strip(), "path": path,
                           "section": section, "locator": "p.%d" % page_no,
                           "kind": "caption"})
            caption_buf.clear()

    for raw in page_text.splitlines():
        line = raw.strip()
        if not line:
            flush_para()
            flush_caption()
            continue
        if line.strip(". :：\t").lower() in SECTION_WORDS:
            flush_para()
            flush_caption()
            section = line.strip(". :：\t")
            blocks.append({"text": section, "path": path, "section": section,
                           "locator": "p.%d" % page_no, "kind": "heading"})
            continue
        if CAPTION_LINE.match(line):
            flush_para()
            flush_caption()
            caption_buf.append(line)
            continue
        if caption_buf:
            caption_buf.append(line)
            continue
        buf.append(line)
    flush_para()
    flush_caption()
    return blocks


def _pdf_text(path):
    try:
        from pypdf import PdfReader
        reader = PdfReader(path)
        pages = [(page.extract_text() or "") for page in reader.pages]
        if any(pages):
            return pages, "pypdf"
    except Exception:
        pass
    try:
        import PyPDF2
        reader = PyPDF2.PdfReader(path)
        pages = [(page.extract_text() or "") for page in reader.pages]
        if any(pages):
            return pages, "PyPDF2"
    except Exception:
        pass
    try:
        import subprocess
        out = subprocess.run(["pdftotext", "-layout", path, "-"], capture_output=True,
                             timeout=90)
        if out.returncode == 0 and out.stdout.strip():
            text = out.stdout.decode("utf-8", "replace")
            return text.split("\f"), "pdftotext"
    except Exception:
        pass
    return _pdf_text_fallback(path), "builtin-stream-parser"


def _pdf_text_fallback(path):
    """Decompress Flate streams and collect the strings inside text operators.

    Not a layout-aware extractor.  It exists so that a PDF still yields its
    sentences when every library is missing, and the method is reported.
    """
    with open(path, "rb") as handle:
        raw = handle.read()
    pages = []
    for match in re.finditer(rb"stream\r?\n(.*?)endstream", raw, re.S):
        blob = match.group(1)
        try:
            blob = zlib.decompress(blob)
        except Exception:
            continue
        if b"Tj" not in blob and b"TJ" not in blob:
            continue
        pieces = []
        for token in PDF_OP_TEXT.findall(blob.decode("latin-1", "replace")):
            inner = token[1:-1]
            inner = re.sub(r"\\([()\\])", r"\1", inner)
            inner = inner.replace("\\n", " ").replace("\\r", " ").replace("\\t", " ")
            pieces.append(inner)
        text = " ".join(pieces)
        text = re.sub(r"\s{2,}", " ", text).strip()
        if text:
            pages.append(text)
    return pages or [""]


def blocks_from_docx(path):
    blocks = []
    with zipfile.ZipFile(path) as zf:
        try:
            xml = zf.read("word/document.xml").decode("utf-8", "replace")
        except KeyError:
            return blocks
    for index, para in enumerate(re.findall(r"<w:p[ >].*?</w:p>", xml, re.S), 1):
        runs = re.findall(r"<w:t[^>]*>(.*?)</w:t>", para, re.S)
        text = re.sub(r"<[^>]+>", "", "".join(runs)).strip()
        if text:
            blocks.append({"text": text, "path": path, "section": "",
                           "locator": "¶%d" % index, "kind": "docx"})
    return blocks


# -------------------------------------------------------------- tables ----
def read_table(path):
    """CSV/TSV into header + rows, keeping every cell as text.

    Cells stay strings on purpose: a value is quoted from the source, never
    re-formatted through a float, so "62.0" cannot come back as "62".
    """
    with open(path, encoding="utf-8", errors="replace") as handle:
        raw = handle.read()
    try:
        import csv as _csv
        delimiter = "\t" if path.lower().endswith(".tsv") else ","
        rows = list(_csv.reader(io.StringIO(raw), delimiter=delimiter))
    except Exception:
        rows = [line.split(",") for line in raw.splitlines()]
    rows = [[cell.strip() for cell in row] for row in rows if any(c.strip() for c in row)]
    if not rows:
        return None
    width = max(len(row) for row in rows)
    rows = [row + [""] * (width - len(row)) for row in rows]
    # the literal first line, kept so a quote of the header is a quote and not a
    # re-rendering with a different separator
    raw_header = next((line.strip() for line in raw.splitlines() if line.strip()), "")
    return {"name": os.path.basename(path), "path": path, "header": rows[0],
            "raw_header": raw_header, "rows": rows[1:], "n": len(rows) - 1}


# -------------------------------------------------------------- images ----
def image_size(path):
    """Pixel size of a PNG/JPEG/GIF without decoding it."""
    with open(path, "rb") as handle:
        head = handle.read(64 * 1024)
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        import struct
        width, height = struct.unpack(">II", head[16:24])
        return width, height, "png"
    if head[:2] == b"\xff\xd8":
        import struct
        index = 2
        while index + 9 < len(head):
            if head[index] != 0xFF:
                index += 1
                continue
            marker = head[index + 1]
            if marker in (0xC0, 0xC1, 0xC2, 0xC3):
                height, width = struct.unpack(">HH", head[index + 5:index + 9])
                return width, height, "jpg"
            length = struct.unpack(">H", head[index + 2:index + 4])[0]
            index += 2 + max(length, 2)
        return 0, 0, "jpg"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        import struct
        width, height = struct.unpack("<HH", head[6:10])
        return width, height, "gif"
    return 0, 0, "bin"


# ---------------------------------------------------------------- scan ----
def scan(input_dir, work_dir=None):
    """Everything the rest of the pipeline is allowed to know about the input."""
    input_dir = os.path.abspath(input_dir)
    found = {"text": [], "images": [], "tables": [], "other": [], "blocks": [],
             "extractors": {}, "contract": None, "task": "", "case_id": ""}
    files = []
    for root, dirs, names in os.walk(input_dir):
        dirs[:] = [d for d in dirs if d.lower() not in SKIP_DIRS]
        for name in sorted(names):
            if name.lower() in GENERATED:
                continue
            files.append(os.path.join(root, name))

    for path in files:
        base = os.path.basename(path).lower()
        ext = os.path.splitext(base)[1]
        rel = os.path.relpath(path, input_dir)
        if base in ("case.json", "challenge.json", "config.json"):
            try:
                import json
                with open(path, encoding="utf-8") as handle:
                    data = json.load(handle)
                if isinstance(data, dict) and ("output_contract" in data or
                                               "case_id" in data or "id" in data):
                    found["contract"] = data
                    found["case_id"] = str(data.get("case_id") or data.get("id") or "")
                found["other"].append(rel)
            except Exception:
                found["other"].append(rel)
            continue
        if base in ("task.md", "task.txt", "prompt.md"):
            text, _enc = read_text_file(path)
            found["task"] = text
            found["text"].append({"path": rel, "chars": len(text)})
            continue
        if ext in TEXT_EXT:
            text, _enc = read_text_file(path)
            found["blocks"].extend(blocks_from_markup(text, rel,
                                                      "tex" if ext == ".tex" else "md"))
            found["text"].append({"path": rel, "chars": len(text)})
            continue
        if ext == ".pdf":
            blocks, method = blocks_from_pdf(path)
            for block in blocks:
                block["path"] = rel
            found["blocks"].extend(blocks)
            found["extractors"]["pdf:%s" % rel] = method
            found["text"].append({"path": rel, "chars": sum(len(b["text"]) for b in blocks)})
            continue
        if ext == ".docx":
            blocks = blocks_from_docx(path)
            for block in blocks:
                block["path"] = rel
            found["blocks"].extend(blocks)
            found["text"].append({"path": rel, "chars": sum(len(b["text"]) for b in blocks)})
            continue
        if ext in TABLE_EXT:
            table = read_table(path)
            if table:
                table["path"] = rel
                found["tables"].append(table)
            continue
        if ext in IMAGE_EXT:
            width, height, kind = image_size(path)
            found["images"].append({"path": rel, "abs": path, "ext": kind,
                                    "w": width, "h": height})
            continue
        found["other"].append(rel)

    found["files"] = [os.path.relpath(f, input_dir) for f in files]
    if not found["case_id"]:
        found["case_id"] = os.path.basename(input_dir.rstrip("/\\")) or "case"
    return found
