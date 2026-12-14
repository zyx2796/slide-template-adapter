"""What figures and tables the material actually has, and what each page cites.

The failure the task names -- "讲到第三页时引用的其实是不存在的图" -- is a
lookup failure, so this module keeps a registry built only from what the material
contains, and refuses to mint an id.  A slide may cite an entry of the registry;
it may not cite anything else.  References found in body text are resolved
against the registry too, which is how a mismatch (text says Fig. 3, the material
only has Figures 1-2) becomes a recorded uncertainty instead of a silent
invention.
"""

import re

CAPTION = re.compile(
    r"^\s*(?:(?:Supplementary|Extended|Supporting)\s+)?"
    r"(Fig(?:ure)?s?|Table|图|表)\s*[\.\s]*([0-9]+[A-Za-z]?|S[0-9]+)"
    r"\s*[.:：\-—–]?\s*(.*)$", re.I)

REFERENCE = re.compile(
    r"\b(Fig(?:ure)?s?|Tables?)\.?\s*((?:[0-9]+[A-Za-z]?)(?:\s*(?:,|and|&|–|-)\s*[0-9]+[A-Za-z]?)*)",
    re.I)

PANEL = re.compile(r"(?:^|\s)([A-H])(?:[\).:]\s|\s(?=[A-Z]))")

KIND_OF = {"fig": "figure", "figure": "figure", "figures": "figure", "figs": "figure",
           "table": "table", "tables": "table", "图": "figure", "表": "table"}


def _norm_number(raw):
    raw = str(raw).strip().rstrip(".")
    return raw


def build_registry(blocks, images):
    """Figures and tables named by the material, in document order."""
    entries = []
    for block in blocks:
        if block.get("kind") == "heading":
            continue
        text = (block.get("text") or "").strip()
        if not text or len(text) > 900:
            continue
        # a caption that wraps across lines is still one caption; without this
        # flatten, every multi-line legend in a markdown source was invisible
        # and the deck silently lost its exhibits
        match = CAPTION.match(re.sub(r"\s+", " ", text))
        if not match:
            continue
        word = match.group(1).lower()
        kind = KIND_OF.get(word, "figure")
        number = _norm_number(match.group(2))
        caption = re.sub(r"\s+", " ", match.group(3) or "").strip()
        # a bare "Figure 2" line with nothing after it is a cross-reference, not
        # a caption; requiring some text keeps the registry honest
        if len(caption) < 3:
            continue
        entries.append({"id": ("%s %s" % ("Figure" if kind == "figure" else "Table",
                                          number)),
                        "kind": kind, "number": number, "caption": caption,
                        "locator": block.get("locator", ""),
                        "path": block.get("path", ""),
                        "section": block.get("section", ""),
                        "panels": _panels(caption)})

    by_id = {}
    for entry in entries:
        by_id.setdefault(entry["id"], entry)

    # An image file can be tied to a figure when its name carries the number, or
    # when the case supplies exactly one image per figure.
    for image in images:
        stem = re.sub(r"[^a-z0-9]", "", image["path"].lower())
        for entry in by_id.values():
            token = re.sub(r"[^a-z0-9]", "", entry["number"].lower())
            if token and (("fig" + token) in stem or ("figure" + token) in stem
                          or ("table" + token) in stem):
                entry.setdefault("images", []).append(image["path"])
    orphans = [img for img in images
               if not any(img["path"] in entry.get("images", [])
                          for entry in by_id.values())]

    return {"entries": list(by_id.values()), "order": [e["id"] for e in by_id.values()],
            "orphan_images": orphans}


def _panels(caption):
    """Panel letters a caption actually defines, e.g. "(A) ... (B) ..."."""
    found = []
    for match in re.finditer(r"[\(（]\s*([A-H])\s*[\)）]", caption):
        if match.group(1) not in found:
            found.append(match.group(1))
    return found


def references_in(text, registry):
    """Figure/table ids named by a sentence, restricted to the registry."""
    known = {entry["id"].lower(): entry["id"] for entry in registry["entries"]}
    out, unknown = [], []
    for match in REFERENCE.finditer(text or ""):
        word = match.group(1).lower()
        kind = "table" if word.startswith("table") else "figure"
        for number in re.split(r"\s*(?:,|and|&|–|-)\s*", match.group(2)):
            number = _norm_number(number)
            if not number:
                continue
            label = ("%s %s" % ("Table" if kind == "table" else "Figure", number))
            if label.lower() in known:
                if label not in out:
                    out.append(known[label.lower()])
            elif label not in unknown:
                unknown.append(label)
    return out, unknown


def cite(registry, figure_id):
    for entry in registry["entries"]:
        if entry["id"] == figure_id:
            return entry
    return None


def first_available(registry, kind="figure"):
    for entry in registry["entries"]:
        if entry["kind"] == kind:
            return entry
    return None
