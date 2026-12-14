# Minimal example (interface illustration, not a case)

This is the smallest input/output pair that shows the interface. The template, the
paper and the numbers are synthetic. **The output below is an excerpt, labelled as
an example — it is not a case result and must not be read as one.**

## Input

`/input/case.json`

```json
{
  "case_id": "example-minimal",
  "title": "Rate controls grain size",
  "audience": "group meeting",
  "minutes": 4,
  "slide_count": 5,
  "min_font_pt": 12,
  "template": "template.pptx",
  "output_contract": {
    "presentation_path": "editable deck adapted to the template",
    "slide_evidence_map": "per-slide source locator",
    "template_fidelity_report": "master/layout/theme preservation",
    "status": "success | partial | failed"
  }
}
```

`/input/paper.md` (excerpt)

```markdown
## Results

We found that grain size decreased from 42 nm to 17 nm as the deposition rate
increased from 0.5 to 8.0 nm/s.

Figure 1. Grain size versus deposition rate for 120 nm films.

## Limitations

We did not test films thicker than 200 nm, so the trend cannot be extrapolated.
```

`/input/template.pptx` — a real package with one master, four layouts
(`title`, `secHead`, `obj` with title/body/pic/caption/footer/number, `tx`) and a
theme declaring `Arial` + `Microsoft YaHei`.

## Call

```bash
python3 main.py /input /app/output /app/work
```

## Output (excerpt, synthetic)

`/app/output/result.json`

```json
{
  "case_id": "example-minimal",
  "status": "partial",
  "contract_fields": {
    "presentation_path": "template_adapted.pptx",
    "slide_evidence_map": "evidence_map.json",
    "template_fidelity_report": "audit_report.json",
    "status": "partial"
  },
  "audit": {"ok": true, "counts": {"pass": 2, "warn": 1, "error": 0},
            "stats": {"slides": 5, "placeholders": 20, "geometry_inherited": 20,
                      "runs": 15, "runs_inheriting_type": 15}},
  "export": {"mode": "unavailable",
             "detail": "no office engine on this machine"},
  "uncertainty": ["no PDF/PNG preview: no office engine on this machine"]
}
```

`/app/output/evidence_map.json` (one row)

```json
{"slide": 2, "role": "result",
 "claim": "We found that grain size decreased from 42 nm to 17 nm",
 "locator": "L6-7",
 "verbatim": "We found that grain size decreased from 42 nm to 17 nm as the deposition rate increased from 0.5 to 8.0 nm/s.",
 "figure": "Figure 1", "figure_locator": "L9",
 "match": {"claim": "exact-prefix", "bullets_verbatim": "1/1"}}
```

`/app/output/audit_report.json` (excerpt)

```json
{"level": "pass", "check": "template_parts_preserved",
 "detail": "14 master/layout/theme part(s) byte-identical"}
```

The slide XML that produced that page carries no geometry on the placeholders and
no size on the runs:

```xml
<p:sp><p:nvSpPr><p:cNvPr id="3" name="Title"/>…<p:nvPr><p:ph type="title"/></p:nvPr></p:nvSpPr>
  <p:spPr/>
  <p:txBody><a:bodyPr wrap="square"><a:noAutofit/></a:bodyPr><a:lstStyle/>
    <a:p><a:pPr lvl="0"><a:buNone/></a:pPr>
      <a:r><a:rPr lang="en-US" dirty="0"/><a:t>We found that grain size decreased from 42 nm to 17 nm</a:t></a:r>
    </a:p>
  </p:txBody></p:sp>
```

No `a:xfrm`, no `sz`, no typeface: the title's box comes from the layout
placeholder and its size from the master's `titleStyle`, and the verifier counts
exactly that as inheritance.
