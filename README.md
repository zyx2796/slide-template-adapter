# tpl-skill — academic deck, adapted into a real template

A Skill for Agentic Science Playground challenge **`ppt-710fbc72`**
(学术 PPT 模板与格式适配 / Academic Presentation Template and Layout Adaptation).

It reads a supplied `.pptx` template, binds each slide through the template's own
layouts and placeholders, keeps the fixed slide count and a legible type floor,
contain-fits figures, exports PDF/PNG when a renderer exists, and **proves** what
it did: master/layout/theme bytes hashed per part, inheritance counted per
placeholder, every override listed.

## Quick start

```bash
python3 main.py /input /app/output /app/work      # or: sh run.sh /input /app/output /app/work
```

Inputs (from the case): `/input/case.json`, `/input/task.md`, a paper or
starting deck, and `template.pptx`. Outputs land in `/app/output`, with
`result.json` carrying `case_id` and every `output_contract` field.

Inspect a template on its own:

```bash
python3 resources/tpl_read.py template.pptx work/template_inspection.json
python3 resources/tpl_verify.py output/deck.pptx template.pptx output/deck_plan.json
```

## What it guarantees

| guarantee | evidence file |
|---|---|
| the template's master/layouts/theme are byte-identical in the output | `audit_report.json` → `template_parts` |
| every slide points at a layout that exists, placeholders it declares | `audit_report.json` → per-slide findings |
| geometry and type are inherited unless a measured overflow forced an override | `fill_report.json`, `audit_report.json` → `stats` |
| every claim and bullet is a prefix of a source sentence | `evidence_map.json` → `match` |
| nothing below the type floor, nothing outside the canvas | `audit_report.json` → `type_floor`, `shape_within_canvas` |
| the export is real or explicitly absent | `render_report.json` → `mode`, `detail` |

## Honest limits

* Without `soffice`/`libreoffice` there is **no PDF and no PNG**, and no file
  claims otherwise; the deck still reopens and is editable.
* Font substitution can only be checked where `fc-list` exists; elsewhere it is
  reported as `unknown`.
* Template compliance is never claimed for a fallback template (missing or
  corrupt input) — `LIMITS.md` says so in plain words.
* `tools/mk_template.py` builds synthetic templates for tests. They are fixtures,
  not organizer material, and not answers.

See `SKILL.md` for the method, `TEST_RESULTS.md` for what was measured, and
`SUBMISSION.md` for the problem/solution/effect summary.
