#!/usr/bin/env python3
"""Run the whole adaptation once, and write down what actually happened.

Order matters and is fixed: read the inputs -> fingerprint the template ->
plan inside the fixed counts -> fill real placeholders -> verify the package ->
export -> write the record.  Failure never ends in an empty output: a partial
deck, a failed status and a named reason are always written.
"""
import json
import os
import shutil
import traceback

import tpl_export
import tpl_fill
import tpl_pack
import tpl_plan
import tpl_read
import tpl_verify

VERSION = "1.0.0"


# ---------------------------------------------------------------- inputs
def _pptx_files(input_dir):
    out = []
    for root, dirs, names in os.walk(input_dir):
        dirs[:] = [d for d in dirs if d.lower() not in ("__pycache__", ".git")]
        for name in sorted(names):
            if name.lower().endswith((".pptx", ".ppt", ".potx")):
                out.append(os.path.join(root, name))
    return out


def _pick_template(paths, case):
    """Template vs starting deck, from the case first, from the package second."""
    named = ""
    for key in ("template", "template_pptx", "template_path", "模板"):
        node = case.get(key) if isinstance(case, dict) else None
        if isinstance(node, str):
            named = node
            break
    if named:
        for path in paths:
            if os.path.basename(path) == os.path.basename(named) or path.endswith(named):
                return path, [p for p in paths if p != path]
    if not paths:
        return None, []
    scored = []
    for path in paths:
        try:
            doc = tpl_read.inspect(path)
            scored.append((len(doc.get("layouts", [])), -len(doc.get("slides", [])), path))
        except Exception:
            scored.append((0, 0, path))
    scored.sort(reverse=True)
    return scored[0][2], [item[2] for item in scored[1:]]


def _deck_blocks(path):
    """Text and captioned figures from a starting deck, each with a locator."""
    pkg = tpl_read.Package(path)
    blocks, figures = [], []
    for order, rel in enumerate([r["resolved"] for r in pkg.rels("ppt/presentation.xml")
                                 if r["type"].endswith("/slide")], 1):
        root = pkg.xml(rel)
        if root is None:
            continue
        texts = []
        for sp in tpl_read.find_all(root, "cSld", "spTree", "sp"):
            body = tpl_read.child(sp, "txBody")
            if body is None:
                continue
            for para in tpl_read.find_all(body, "p"):
                line = "".join(t.text or "" for t in tpl_read.find_all(para, "r", "t"))
                if line.strip():
                    texts.append(line.strip())
        joined = "\n".join(texts)
        if joined:
            blocks.append({"kind": "paragraph", "text": joined, "level": 2,
                           "section": "", "path": os.path.basename(path),
                           "locator": "starting deck slide %d" % order})
        for pic in tpl_read.find_all(root, "cSld", "spTree", "pic"):
            blip = tpl_read.find(pic, "blipFill", "blip")
            rid = tpl_read.attr(blip, "embed") if blip is not None else None
            target = None
            for item in pkg.rels(rel):
                if item["id"] == rid:
                    target = item["resolved"]
            if not target:
                continue
            caption = next((line for line in texts if line.lower().startswith(("figure", "fig.", "图"))), "")
            if not caption:
                continue
            figures.append({"number": str(len(figures) + 1), "caption": caption,
                            "locator": "starting deck slide %d" % order,
                            "bytes": pkg.read(target),
                            "ext": os.path.splitext(target)[1].lstrip(".") or "png"})
    return blocks, figures


def _media_from_scan(scan, work_dir):
    media = {}
    for entry in (scan.get("images") or []):
        media[os.path.basename(entry["path"])] = entry
    return media


def _figure_media(plan, scan, extra_figures):
    """figure id -> bytes for every exhibit the plan actually uses."""
    by_id = {}
    images = {img["path"]: img for img in (scan.get("images") or [])}
    for entry in plan.get("registry", []):
        for rel in entry.get("images", []):
            item = images.get(rel)
            if not item:
                continue
            try:
                with open(item["abs"], "rb") as handle:
                    by_id[entry["id"]] = {"bytes": handle.read(),
                                          "ext": item.get("ext") or "png",
                                          "px": (item.get("w"), item.get("h"))}
            except OSError:
                continue
    for index, figure in enumerate(extra_figures, 1):
        fig_id = "Figure %d" % index
        if fig_id in by_id or not figure.get("bytes"):
            continue
        px = tpl_fill.px_of(figure["bytes"])
        by_id[fig_id] = {"bytes": figure["bytes"], "ext": figure.get("ext") or "png", "px": px}
    return by_id


def _inject_deck_figures(plan, extra_figures):
    """Attach starting-deck exhibits to result pages when the paper has none."""
    if not extra_figures:
        return 0
    added = 0
    queue = list(extra_figures)
    for page in plan["slides"]:
        if not queue:
            break
        if page["role"] in ("result", "mechanism") and not page.get("figure"):
            figure = queue.pop(0)
            order = len(plan.get("figures") or []) + 1
            fig_id = "Figure %d" % order
            page["figure"] = {"id": fig_id, "label": fig_id,
                              "locator": figure.get("locator"),
                              "caption": figure.get("caption", "")}
            page["layout_want"] = "content_pic"
            plan.setdefault("figures", []).append(fig_id)
            added += 1
    return added


# ---------------------------------------------------------------- fallback
def _fallback_template(work_dir):
    """A generated template, used only when the case supplies none.

    It is a real package with a master, four layouts and a theme, so the deck
    still inherits something — but it is not the organizer's template, and the
    report says so in those words.
    """
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(here)
    tool = os.path.join(root, "tools", "mk_template.py")
    if not os.path.exists(tool):
        return None
    import subprocess
    import sys
    out = os.path.join(work_dir, "fallback_template.pptx")
    try:
        subprocess.run([sys.executable, tool, out, "--aspect", "16:9"],
                       capture_output=True, timeout=180)
    except Exception:
        return None
    return out if os.path.exists(out) else None


# ---------------------------------------------------------------- record
def _docs(plan, template_doc, audit, render, out_dir, work_dir, extra):
    docs = {}
    docs["deck_plan.json"] = plan
    docs["template_inspection.json"] = template_doc
    docs["evidence_map.json"] = _evidence(plan)
    docs["audit_report.json"] = audit
    docs["render_report.json"] = render
    docs["run_of_show.md"] = _run_of_show(plan)
    docs["speaker_notes.md"] = _speaker_notes(plan)
    docs["LIMITS.md"] = _limits(plan, template_doc, audit, render, extra)
    docs["report.md"] = _report(plan, template_doc, audit, render, extra)
    for name, payload in docs.items():
        _write(os.path.join(out_dir, name), payload)
    return docs


def _write(path, payload):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    if isinstance(payload, str):
        open(path, "w", encoding="utf-8").write(payload)
    else:
        open(path, "w", encoding="utf-8").write(json.dumps(payload, ensure_ascii=False, indent=1))


def _evidence(plan):
    rows = []
    for page in plan["slides"]:
        source = page.get("source") or {}
        rows.append({
            "slide": page["index"], "role": page["role"], "claim": page.get("claim"),
            "locator": page.get("locator") or "",
            "verbatim": source.get("verbatim") or page.get("claim") or "",
            "bullets": page.get("bullets") or [],
            "figure": (page.get("figure") or {}).get("id"),
            "figure_locator": (page.get("figure") or {}).get("locator"),
            "strength": "primary" if page.get("locator") else "inferred",
            "match": _match(page),
        })
    return {"case_id": plan["constraints"].get("case_id"), "slides": rows,
            "note": "verbatim is the source sentence the claim was cut from; "
                    "bullets are prefixes of source sentences, not paraphrases"}


def _match(page):
    """How the slide text relates to the source sentence: prefix is exact evidence."""
    source = (page.get("source") or {}).get("verbatim") or ""
    claim = page.get("claim") or ""
    bullets = page.get("bullets") or []
    if source and claim and claim in source:
        state = "exact-prefix"
    elif source and claim:
        state = "reworded"
    else:
        state = "no-source"
    inside = [b in source for b in bullets] if source else []
    return {"claim": state, "bullets_verbatim": "%d/%d" % (sum(1 for x in inside if x), len(bullets))}


def _run_of_show(plan):
    lines = ["# Run of show", "",
             "Fixed count: %d slides · budget %d min · %s"
             % (plan["constraints"]["slide_count"], plan["constraints"]["minutes"],
                plan["constraints"]["audience"] or "audience not stated"),
             "", "| # | role | seconds | claim | locator |", "|---|---|---|---|---|"]
    for page in plan["slides"]:
        lines.append("| %d | %s | %.0f | %s | %s |"
                     % (page["index"], page["role"], page.get("seconds") or 0,
                        (page.get("claim") or "").replace("|", "/"),
                        page.get("locator") or "—"))
    lines += ["", "Total: %.0f seconds." % sum(p.get("seconds") or 0 for p in plan["slides"])]
    return "\n".join(lines)


def _speaker_notes(plan):
    out = ["# Speaker notes", ""]
    for page in plan["slides"]:
        out += ["## Slide %d — %s" % (page["index"], page.get("role")),
                "", page.get("notes") or "", ""]
    return "\n".join(out)


def _limits(plan, template_doc, audit, render, extra):
    lines = ["# Limits of this run", ""]
    lines.append("- Template: `%s` (%d layouts, canvas %.2fx%.2f in)."
                 % (os.path.basename(template_doc.get("path", "?")),
                    len(template_doc.get("layouts", [])),
                    template_doc.get("slide_size", {}).get("w_in", 0),
                    template_doc.get("slide_size", {}).get("h_in", 0)))
    if extra.get("template_error"):
        lines.append("- **The supplied template could not be read**: `%s`. The deck was "
                     "rebuilt on a generated template; template compliance is not claimed."
                     % extra["template_error"])
    if extra.get("template_source") == "fallback":
        lines.append("- **The case supplied no usable template.** The deck was built on a "
                     "generated 16:9 template; inheritance is real inside that package but "
                     "it is not the organizer's master. Treat the template item as unmet.")
    if extra.get("starting_deck"):
        lines.append("- Starting deck read for text and captioned figures: `%s`."
                     % os.path.basename(extra["starting_deck"]))
    else:
        lines.append("- No starting deck was supplied; pages were planned from the paper.")
    if render.get("mode") != "ok":
        lines.append("- **Export not produced**: %s" % (render.get("detail") or "unknown"))
        lines.append("  No PDF or PNG is claimed. The pptx itself is valid and reopens.")
    if render.get("font_check", {}).get("status") == "unknown":
        lines.append("- Font availability could not be checked (no font system on this host); "
                     "substitution is therefore unknown, not absent.")
    errors = [f for f in audit.get("findings", []) if f["level"] == "error"]
    if errors:
        lines.append("- %d audit error(s) remain:" % len(errors))
        for item in errors[:8]:
            lines.append("  - slide %s / %s: %s" % (item.get("slide"), item.get("check"),
                                                    item.get("detail")))
    if plan.get("released"):
        lines.append("- Slots released for lack of material: %s"
                     % ", ".join(str(item["slot"]) for item in plan["released"]))
    if extra.get("parse_notes"):
        for note in extra["parse_notes"]:
            lines.append("- %s" % note)
    return "\n".join(lines) + "\n"


def _report(plan, template_doc, audit, render, extra):
    stats = audit.get("stats", {})
    lines = ["# Adaptation report", "",
             "- Case: `%s`" % plan["constraints"].get("case_id"),
             "- Template: `%s` — %d layouts, canvas %.2fx%.2f in"
             % (os.path.basename(template_doc.get("path", "?")),
                len(template_doc.get("layouts", [])),
                template_doc.get("slide_size", {}).get("w_in", 0),
                template_doc.get("slide_size", {}).get("h_in", 0)),
             "- Deck: %d slides, %.0f seconds planned"
             % (stats.get("slides", 0), sum(p.get("seconds") or 0 for p in plan["slides"])),
             "- Template parts preserved byte-for-byte: %s"
             % (audit.get("template_parts", {}).get("preserved"),),
             "- Placeholders bound through the layout: %d; geometry inherited: %d; explicit: %d"
             % (stats.get("placeholders", 0), stats.get("geometry_inherited", 0),
                stats.get("geometry_explicit", 0)),
             "- Text runs inheriting type: %d of %d (%d explicit size overrides)"
             % (stats.get("runs_inheriting_type", 0), stats.get("runs", 0),
                stats.get("runs_explicit_size", 0)),
             "- Audit: %s" % json.dumps(audit.get("counts", {}), ensure_ascii=False),
             "- Export: %s (%s)" % (render.get("mode"), render.get("detail") or ""),
             "- Template source: %s%s" % (extra.get("template_source"),
                                          " (%s)" % extra["template_error"]
                                          if extra.get("template_error") else ""),
             ""]
    lines.append("## Per-slide binding")
    lines.append("")
    lines.append("| # | role | layout | title action | body action | figure |")
    lines.append("|---|---|---|---|---|---|")
    for row in extra.get("pages", []):
        bound = row.get("bound", {})
        lines.append("| %s | %s | %s | %s | %s | %s |"
                     % (row.get("index"), row.get("role"), row.get("layout"),
                        (bound.get("title") or {}).get("action", "—"),
                        (bound.get("body") or {}).get("action", "—"),
                        (bound.get("picture") or {}).get("mode", "—")))
    lines += ["", "## Findings"]
    for finding in audit.get("findings", []):
        if finding["level"] == "pass":
            continue
        lines.append("- [%s] %s%s — %s" % (finding["level"], finding["check"],
                                           (" (slide %s)" % finding["slide"])
                                           if finding.get("slide") else "",
                                           finding["detail"]))
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- contract
def _contract_fields(contract):
    if isinstance(contract, dict):
        return list(contract.keys())
    if isinstance(contract, list):
        out = []
        for item in contract:
            if isinstance(item, str):
                out.append(item)
            elif isinstance(item, dict):
                out.append(item.get("name") or item.get("field") or item.get("key") or "")
        return [key for key in out if key]
    return []


def _resolve_field(name, artifacts):
    low = name.lower()
    table = (
        # most specific first: "slide_evidence_map" is evidence, not the deck
        (("status", "state", "状态"), artifacts["status"]),
        (("evidence", "source", "mapping", "证据", "定位", "来源"), artifacts["evidence"]),
        (("notes", "script", "讲稿", "备注"), artifacts["notes"]),
        (("template", "inherit", "master", "layout", "fidelity", "模板", "母版", "版式"),
         artifacts["template"]),
        (("audit", "check", "validation", "核验", "检查"), artifacts["audit"]),
        (("plan", "storyboard", "outline", "结构", "大纲"), artifacts["plan"]),
        (("version", "change", "log", "版本", "修改"), artifacts["change"]),
        (("uncertainty", "limit", "risk", "不确定", "限制"), artifacts["limits"]),
        (("pdf", "render", "preview", "导出", "渲染"), artifacts["pdf"]),
        (("figure", "chart", "图表"), artifacts["figures"]),
        (("time", "timing", "duration", "时间", "时长"), artifacts["timing"]),
        (("report", "summary", "报告", "说明"), artifacts["report"]),
        (("slide", "deck", "pptx", "presentation", "演示", "幻灯片"), artifacts["deck"]),
    )
    for keys, value in table:
        if any(key in low for key in keys):
            return value
    return artifacts["report"]


def _result_json(case_id, contract, status, artifacts, plan, audit, render, extra):
    fields = _contract_fields(contract)
    resolved = {name: _resolve_field(name, artifacts) for name in fields}
    payload = {
        "case_id": case_id,
        "status": status,
        "contract_fields": resolved,
        "deck": artifacts["deck"],
        "evidence_map": artifacts["evidence"],
        "template_fidelity": artifacts["template"],
        "audit": {"ok": audit.get("ok"), "counts": audit.get("counts"),
                  "stats": audit.get("stats")},
        "export": {"mode": render.get("mode"), "pdf": render.get("pdf"),
                   "pngs": render.get("pngs"), "detail": render.get("detail")},
        "plan_summary": {"slides": len(plan["slides"]),
                         "seconds": sum(p.get("seconds") or 0 for p in plan["slides"]),
                         "figures": plan.get("figures")},
        "uncertainty": extra.get("uncertainty") or [],
        "changes": extra.get("changes") or [],
        "sources": extra.get("sources") or [],
        "version": VERSION,
    }
    return payload


# ---------------------------------------------------------------- entry
def run(input_dir, output_dir, work_dir, options=None):
    options = options or {}
    os.makedirs(output_dir, exist_ok=True)
    os.makedirs(work_dir, exist_ok=True)
    artifacts = {"status": "partial", "deck": None, "pdf": None, "evidence": None,
                 "notes": None, "template": None, "audit": None, "plan": None,
                 "change": None, "limits": None, "report": None, "figures": None,
                 "timing": None}
    uncertainty, changes, sources, parse_notes = [], [], [], []

    import scan as scan_mod
    scanned = scan_mod.scan(input_dir, work_dir)
    case = scanned.get("contract") or {}
    constraints = tpl_plan.constraints(case, scanned.get("task") or "")

    pptx_paths = _pptx_files(input_dir)
    template_path, others = _pick_template(pptx_paths, case)
    starting_deck = others[0] if others else None
    template_source = "case"
    if not template_path:
        template_path = _fallback_template(work_dir)
        template_source = "fallback" if template_path else "none"
    if not template_path:
        raise RuntimeError("no template and no way to generate one")

    template_error = ""
    try:
        template_doc = tpl_read.inspect(template_path)
    except Exception as error:
        template_doc = {"readable": False, "error": str(error), "layouts": []}
    if not template_doc.get("readable"):
        template_error = template_doc.get("error") or "unreadable package"
        if template_source == "case":
            fallback_path = _fallback_template(work_dir)
            if fallback_path:
                template_path = fallback_path
                template_source = "fallback-after-error"
                template_doc = tpl_read.inspect(fallback_path)
        if not template_doc.get("readable"):
            raise RuntimeError("template unreadable: %s" % template_error)
        uncertainty.append("the supplied template could not be read (%s); the deck was "
                           "built on a generated template and is NOT template-compliant"
                           % template_error)
    template_doc["source"] = template_source
    if template_error:
        template_doc["template_error"] = template_error

    blocks = list(scanned.get("blocks") or [])
    extra_figures = []
    if starting_deck:
        deck_blocks, extra_figures = _deck_blocks(starting_deck)
        blocks += deck_blocks
        sources.append({"role": "starting_deck", "path": os.path.basename(starting_deck),
                        "blocks": len(deck_blocks), "figures": len(extra_figures)})
    scanned["blocks"] = blocks

    plan = tpl_plan.build(scanned, template_doc, {"constraints": constraints})
    if extra_figures:
        _inject_deck_figures(plan, extra_figures)
    plan["constraints"]["case_id"] = plan["constraints"].get("case_id") or scanned.get("case_id")

    media = _figure_media(plan, scanned, extra_figures)
    for page in plan["slides"]:
        figure = page.get("figure")
        if not figure:
            continue
        item = media.get(figure["id"])
        if item and item.get("px"):
            figure["px"] = list(item["px"])
        elif item:
            uncertainty.append("figure %s has no readable pixel size" % figure["id"])

    slides, fill_report = tpl_fill.build_slides(
        plan, template_doc, media,
        {"footer": constraints.get("footer") or plan.get("deck_title") or "",
         "min_font_pt": constraints.get("min_font_pt")})
    deck_path = os.path.join(output_dir, os.path.splitext(os.path.basename(template_path))[0]
                             + "_adapted.pptx")
    if not deck_path.lower().endswith(".pptx"):
        deck_path = os.path.join(output_dir, "presentation.pptx")
    tpl_pack.build(template_path, slides, deck_path,
                   title=plan.get("deck_title") or "",
                   author="tpl-skill %s" % VERSION)

    audit = tpl_verify.audit(deck_path, template_path, plan,
                             min_font=constraints.get("min_font_pt"),
                             expected_slides=constraints["slide_count"])
    render = tpl_export.render(deck_path, os.path.join(output_dir, "export"),
                               template_doc.get("theme_fonts") or [])

    artifacts.update({
        "deck": os.path.relpath(deck_path, output_dir).replace("\\", "/"),
        "pdf": (os.path.relpath(render["pdf"], output_dir).replace("\\", "/")
                if render.get("pdf") else None),
        "evidence": "evidence_map.json",
        "notes": "speaker_notes.md",
        "template": "audit_report.json",
        "audit": "audit_report.json",
        "plan": "deck_plan.json",
        "change": "change_log.jsonl",
        "limits": "LIMITS.md",
        "report": "report.md",
        "figures": plan.get("figures"),
        "timing": "run_of_show.md",
    })

    extra = {"template_source": template_source, "template_error": template_error,
             "starting_deck": starting_deck,
             "parse_notes": parse_notes, "pages": fill_report["pages"],
             "uncertainty": uncertainty, "changes": changes, "sources": sources}
    docs = _docs(plan, template_doc, audit, render, output_dir, work_dir, extra)
    _write(os.path.join(output_dir, "fill_report.json"), fill_report)

    changes.append({"version": VERSION, "reason": "initial adaptation",
                    "deck": os.path.basename(deck_path), "slides": len(slides),
                    "audit_ok": audit["ok"], "export": render["mode"]})
    _write(os.path.join(output_dir, "change_log.jsonl"),
           "\n".join(json.dumps(row, ensure_ascii=False) for row in changes) + "\n")

    if not audit["ok"]:
        uncertainty.append("audit reported %d error(s)" % audit["counts"].get("error", 0))
    if render["mode"] != "ok":
        uncertainty.append("no PDF/PNG preview: %s" % render.get("detail"))
    if template_source in ("fallback", "fallback-after-error"):
        uncertainty.append("template was generated by the Skill; the case supplied none usable")

    status = "success" if (audit["ok"] and render["mode"] == "ok") else "partial"
    if template_source == "fallback":
        status = "partial"
    artifacts["status"] = status

    result = _result_json(plan["constraints"].get("case_id") or scanned.get("case_id"),
                          case.get("output_contract"), status, artifacts, plan, audit, render,
                          extra)
    result["fill_report"] = fill_report["fit"]
    result["constraints"] = constraints
    _write(os.path.join(output_dir, "result.json"), result)
    return result


def fallback(input_dir, output_dir, work_dir, error):
    """Write something honest when the pipeline itself broke."""
    os.makedirs(output_dir, exist_ok=True)
    case = {}
    try:
        path = os.path.join(input_dir, "case.json")
        if os.path.exists(path):
            case = json.load(open(path, encoding="utf-8"))
    except Exception:
        case = {}
    payload = {
        "case_id": case.get("case_id") or case.get("id") or os.path.basename(input_dir),
        "status": "failed",
        "error": str(error),
        "traceback_tail": traceback.format_exc()[-2000:],
        "contract_fields": {name: None for name in _contract_fields(
            case.get("output_contract"))},
        "version": VERSION,
    }
    _write(os.path.join(output_dir, "result.json"), payload)
    _write(os.path.join(output_dir, "LIMITS.md"),
           "# Failed run\n\nThe pipeline raised before producing a deck.\n\n```\n%s\n```\n"
           % payload["traceback_tail"])
    return payload
