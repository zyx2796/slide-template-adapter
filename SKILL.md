---
name: slide-template-adapter
description: >-
  Put real academic content into a real PowerPoint template and prove it: read the
  template's own masters, layouts, placeholders, theme fonts and colours, bind every
  slide through the layout that the template declares, keep the fixed slide count,
  contain-fit figures without distortion, keep type above a legible floor, keep
  page numbers and footers consistent across the batch, export to PDF/PNG when a
  renderer exists, and report per-part whether the master, layouts and theme
  actually survived. Use when a case supplies a PPTX template (and often a starting
  deck) plus a paper, figures or slide plan, and asks for an adapted, still-editable
  deck with an inspectable template-fidelity and export record. Not for prose-only
  summaries, for inventing data, or for "restyling" that only paints a background.
---

# Slide template adapter

A deck can fail this task in two opposite ways, and both are defects here:

* **it only looks like the template** — a background image, a copied colour, no
  layout inheritance, every shape absolutely positioned;
* **it inherits correctly and is unreadable** — 9 pt text, figures squeezed or
  stretched, five ideas on one page, a hand-typed "7" on slide 8.

So the method is a loop with two independent proofs:

```
template ──read──▶ tokens ──bind──▶ deck ──verify──▶ parts + geometry + type
   (XML)          (measured)      (layouts)          (hash, EMU, pt)

deck ──export──▶ PDF/PNG ──look──▶ per-page defects ──fix──▶ deck
```

`TEMPLATE_FIDELITY` comes from the package (hashes and relationships).
`AUDIT` comes from the geometry and the plan. Neither substitutes for the other,
and this Skill never reports one as the other.

## Run it

```bash
python3 /skills/weekly-skill/main.py /input /app/output /app/work
# same thing, POSIX sh, for images without bash:
sh /skills/weekly-skill/run.sh /input /app/output /app/work
```

Exit code is 0 whenever `result.json` was written, including an honest
`partial` or `failed` result. The harness reads the file, not the exit code.

## Read the template before touching it

`resources/tpl_read.py` answers, from the package: canvas in EMU/inches/aspect,
which master owns which layout, which layout declares which placeholder (type,
idx, name, resolved geometry), where each placeholder's geometry really comes
from (`layout:xfrm` or `master:inherit`), the effective level-1 size and where it
was found (`layout:lstStyle` → `master:titleStyle|bodyStyle|otherStyle` →
`default`), the theme's major/minor latin-ea-cs faces and full colour scheme.

```bash
python3 resources/tpl_read.py /input/template.pptx /app/work/template_inspection.json
```

If a layout omits `a:xfrm`, the geometry is **inherited from the master
placeholder with the same type/idx**. Resolving that is the difference between
knowing the box and guessing it.

## Bind through the layout, not beside it

For every page the builder picks a layout by *semantic need* (`title`, `section`,
`content`, `content_pic`, `two`, `blank`) and matches it by layout type first,
then by the placeholder kinds it actually carries — never by index, because
indices differ between files.

Then, per placeholder:

| element | goes into | formatting |
|---|---|---|
| slide claim | `ph type="title"` / `ctrTitle` | inherited; `<p:spPr/>` with no `a:xfrm` |
| bullets | `ph type="body"/"obj"` | inherited size/colour/font; no `a:latin`, no `sz` |
| figure | `ph type="pic"` | inherit box when aspect matches within 2%, else centred contain-fit |
| caption | a caption-ish body placeholder, else a bounded shape inside content bounds | inherited, or 11 pt floor when added |
| footer, page number | `ph type="ftr"`, `ph type="sldNum"` | page number is `a:fld type="slidenum"`, never typed text |
| speaker notes | `notesSlide` | real notes part per slide |

A text run that carries no `sz`, no `color` and no typeface is not "unstyled" —
it is inheriting, and the verifier counts it as such. Explicit values are only
written when a measured overflow forces them, and every one is logged.

## Fit content like a designer, not a shrink ray

Order of resolution, fixed:

1. cut a bullet that does not carry the claim (never strengthen it);
2. shorten the title to one line (word boundary, no ellipsis inside a quote);
3. shrink type toward the floor: title 24 pt, body 14 pt, caption 11 pt,
   footer 10 pt — a template that already asks for less keeps its own size;
4. report `overflow` when even the floor does not fit. A page that only fits at
   8 pt is a page whose content is wrong.

Figures are **contain-fit**: one uniform scale, centred, aspect preserved within
3%. Distortion is an audit error, not a warning. Captions carry `Figure N · locator`.

## Then verify, per part and per page

```bash
python3 resources/tpl_verify.py /app/output/deck.pptx /input/template.pptx /app/output/deck_plan.json
```

The verifier reopens both packages and reports:

* master/layout/theme/notesMaster bytes identical to the template (SHA-256, per part);
* canvas equal to the template's `p:sldSz`;
* every slide's `slideLayout` relationship resolving to a layout that exists;
* placeholders the layout does not declare (a binding bug, not a warning);
* geometry within canvas, safe margins, title/body/picture overlap;
* picture aspect against the plan's source pixels;
* `slidenum` fields present and caching the right number on every slide after the cover;
* notes present and not a copy of the slide;
* type ladder and every size below the floor;
* export parity: PDF page count vs slide count, missing previews, font substitution.

`ok` means zero `error` findings. Warnings are printed, not swallowed.

## Export honestly

`resources/tpl_export.py` runs `soffice`/`libreoffice` headless with a private
profile, converts to PDF, then to PNG per page via `pdftoppm` or PyMuPDF.
It records `mode: ok | partial | unavailable`, the PDF page count, the preview
paths, and the fonts the theme declares but the machine lacks (`fc-list`).

* no engine → `unavailable`, **no PDF is claimed**, the pptx is still delivered;
* PDF but no rasteriser → `partial`, with the PDF path;
* font system absent → substitution reported `unknown`, never `none`.

A PDF drawn by this Skill would be a lie; the only PDF written is the renderer's.

## Outputs

| file | what it is |
|---|---|
| `presentation` (pptx) | the deck, built inside the template package |
| `deck_plan.json` | one row per slide: role, claim, layout part, binding, seconds, locator |
| `fill_report.json` | every placeholder: inherited size, used size, action (inherit / cut / shrink / at-floor / overflow) |
| `evidence_map.json` | per slide: source sentence, locator, figure, match state (`exact-prefix`, `reworded`, bullets verbatim n/m) |
| `audit_report.json` | the verifier's findings, per slide and per shape |
| `render_report.json` | export mode, PDF, previews, font substitutions |
| `template_inspection.json` | what the template declares |
| `speaker_notes.md`, `run_of_show.md`, `report.md`, `LIMITS.md` | the human record |
| `change_log.jsonl` | version, reason, files, slides affected, outcome |
| `result.json` | `case_id`, `status`, every `output_contract` field, uncertainty, sources |

`status`: `success` only when the audit has zero errors **and** a real export
exists. Otherwise `partial`, with the reason named in `LIMITS.md`. `failed` is
reserved for a pipeline that could not produce any deck at all.

## Hard rules

1. The template package is the authority: master, layouts, theme, notes master
   and media are carried through untouched — the verifier hashes them.
2. Never hand-place a title or body that the layout already declares.
3. Never scale an image on two axes independently; contain, then centre.
4. The fixed slide count is a constraint: the material is spread to fit it, and a
   slot with nothing to say is a named gap, not a silently dropped page.
5. Every slide claim and bullet is a prefix of a source sentence; no paraphrase.
6. Numbers come from the material only. A missing number is not estimated.
7. A page number is a field, not typed text; a footer is consistent across pages.
8. Below the floor means `overflow`, and `overflow` gets reported.
9. No renderer means no PDF claim, in every file that mentions the export.
10. A template that cannot be read is reported with its exact package error;
    the fallback deck is labelled non-compliant, and inheritance is not claimed.

## Failure handling

| situation | what happens |
|---|---|
| template missing | generated 16:9 template; `status=partial`; `template_source=fallback` |
| template corrupt / not a zip | exact error in `LIMITS.md` and `uncertainty`; rebuilt on a generated template; compliance not claimed |
| layout or placeholder absent | next compatible real layout; caption/footer/number added as bounded shapes at the donor layout's geometry |
| figure file missing or unreadable | picture placeholder left empty, `mode: missing` in the fill report, locator kept |
| text still overflows at the floor | `action: overflow` with the measured need and box height; never silently shrunk |
| no office engine | `render=unavailable`, no PDF/PNG claimed |
| theme font not installed | reported as substitution risk (`fc-list`), theme token kept |
| starting deck supplied | its text and captioned figures are read as material, with `starting deck slide N` locators |

## Files

```
main.py                    entry point (paths from argv or env)
run.sh                     POSIX sh wrapper
resources/tpl_read.py      template introspection (masters, layouts, theme, sizes)
resources/tpl_plan.py      page plan inside the fixed count, claims and budgets
resources/tpl_fill.py      placeholder binding, fit ladder, contain-fit
resources/tpl_pack.py      package surgery: slides, rels, content types
resources/tpl_verify.py    fidelity + layout + type + export audit
resources/tpl_export.py    soffice → PDF → PNG, font substitution check
resources/tpl_compile.py   the 9-step run and the written record
resources/scan.py          text/PDF/DOCX/table/image scanning
resources/claims.py        sentence roles, claims, verbatim quotes
resources/figs.py          figure/table registry from captions
resources/pptlib/          text metrics, PNG/PDF raster helpers
tools/mk_template.py       synthetic template fixture (tests only, not a case)
examples/minimal_example.md one synthetic input → output, labelled as an example
tests: resources/selftest.py
```

## Maintenance

`tpl_fill.FLOOR` holds the type floors; `tpl_fill.image_plan` holds the 2% aspect
tolerance; `tpl_verify` holds the 3% distortion tolerance and the 0.1 in safe
margin. Changing a tolerance means changing the check and the report together —
a tolerance that only exists in the builder is a tolerance nobody can audit.
