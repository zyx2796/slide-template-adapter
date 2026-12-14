#!/usr/bin/env python3
"""Export the final deck and say honestly what happened.

The rule: a PDF that was produced by a real office engine is evidence; a PDF we
drew ourselves is a layout proof and is labelled as one.  The two never share a
filename, and ``render_report.json`` always says which is which.

Font substitution is detected by comparing the theme's declared faces with the
faces the font system actually has.  When there is no font system to ask, the
check reports ``unknown`` instead of guessing.
"""
import os
import re
import shutil
import subprocess

TIMEOUT = 180


def which(*names):
    for name in names:
        path = shutil.which(name)
        if path:
            return path
    return None


def office_binary():
    for candidate in (os.environ.get("OFFICE_RENDER_PATH"), "soffice", "libreoffice",
                      "soffice.bin"):
        if not candidate:
            continue
        path = shutil.which(candidate) if os.path.basename(candidate) == candidate else candidate
        if path and os.path.exists(path):
            return path
    for path in ("/usr/bin/soffice", "/usr/lib/libreoffice/program/soffice",
                 "/opt/libreoffice/program/soffice",
                 r"C:\Program Files\LibreOffice\program\soffice.exe"):
        if os.path.exists(path):
            return path
    return None


def installed_fonts():
    lister = which("fc-list")
    if not lister:
        return None
    try:
        out = subprocess.run([lister, ":", "family"], capture_output=True, text=True,
                             timeout=30)
    except Exception:
        return None
    families = set()
    for line in (out.stdout or "").splitlines():
        for part in line.split(","):
            part = part.strip()
            if part:
                families.add(part)
    return families


def font_substitutions(declared):
    have = installed_fonts()
    if have is None:
        return {"status": "unknown", "detail": "no font system (fc-list) available",
                "substituted": []}
    missing = [face for face in declared if face and face not in have
               and face.lower() not in {f.lower() for f in have}]
    return {"status": "checked", "detail": "%d of %d theme faces present"
            % (len([f for f in declared if f]) - len(missing), len([f for f in declared if f])),
            "substituted": missing}


def pdf_pages(path):
    if not os.path.exists(path):
        return None
    blob = open(path, "rb").read()
    count = len(re.findall(rb"/Type\s*/Page[^s]", blob))
    if count:
        return count
    match = re.search(rb"/Count\s+(\d+)", blob)
    return int(match.group(1)) if match else None


def render(pptx, out_dir, declared_fonts=None, want_png=True, max_png=60):
    """Return {"mode": "ok"|"partial"|"unavailable", ...} with real paths."""
    os.makedirs(out_dir, exist_ok=True)
    fonts = font_substitutions(declared_fonts or [])
    binary = office_binary()
    report = {"mode": "unavailable", "pdf": None, "pdf_pages": None, "pngs": [],
              "font_substitutions": fonts.get("substituted") or [],
              "font_check": fonts, "detail": "", "engine": None, "isolated_profile": False}
    if not binary:
        report["detail"] = ("no office engine on this machine (soffice/libreoffice not "
                            "found); the deck was not exported and no PDF is claimed")
        return report
    report["engine"] = binary
    profile = os.path.join(out_dir, "_lo_profile")
    env = dict(os.environ)
    env.update({"HOME": profile, "TMPDIR": profile, "TMP": profile, "TEMP": profile,
                "SAL_USE_VCLPLUGIN": "svp"})
    cmd = [binary, "--headless", "--norestore", "--nologo",
           "-env:UserInstallation=file://" + profile.replace("\\", "/"),
           "--convert-to", "pdf", "--outdir", out_dir, pptx]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=TIMEOUT, env=env)
        report["isolated_profile"] = True
        report["stdout"] = (proc.stdout or "")[-600:]
        report["returncode"] = proc.returncode
    except Exception as error:
        report["detail"] = "office conversion failed: %s" % error
        return report
    produced = os.path.join(out_dir, os.path.splitext(os.path.basename(pptx))[0] + ".pdf")
    if not os.path.exists(produced):
        report["detail"] = "office ran but produced no PDF (%s)" % report["stdout"][-200:]
        return report
    report["pdf"] = produced
    report["pdf_pages"] = pdf_pages(produced)
    report["mode"] = "partial"
    report["detail"] = "PDF exported; PNG previews not produced"

    if want_png:
        pngs = _pdf_to_png(produced, out_dir, max_png)
        if pngs:
            report["pngs"] = pngs
            report["mode"] = "ok"
            report["detail"] = "PDF and %d page previews exported" % len(pngs)
    if report["mode"] == "ok":
        return report
    # a PDF alone still beats nothing, but call it partial on purpose
    return report


def _pdf_to_png(pdf, out_dir, limit):
    png_dir = os.path.join(out_dir, "previews")
    os.makedirs(png_dir, exist_ok=True)
    tool = which("pdftoppm")
    if tool:
        try:
            subprocess.run([tool, "-r", "110", "-png", pdf, os.path.join(png_dir, "slide")],
                           capture_output=True, timeout=TIMEOUT)
        except Exception:
            pass
        found = sorted(f for f in os.listdir(png_dir) if f.lower().endswith(".png"))
        if found:
            return [os.path.join(png_dir, name) for name in found[:limit]]
    try:
        import fitz  # type: ignore
    except Exception:
        return []
    out = []
    try:
        doc = fitz.open(pdf)
        for index, page in enumerate(doc, 1):
            if index > limit:
                break
            pix = page.get_pixmap(dpi=110)
            path = os.path.join(png_dir, "slide-%03d.png" % index)
            pix.save(path)
            out.append(path)
    except Exception:
        return out
    return out
