# SUBMISSION — slide template adapter (`ppt-710fbc72`)

## 好任务 / the real problem

Migrating an academic deck into someone else's template is not recolouring. The
template's master decides where a title may sit; its layouts decide which
placeholder a figure may occupy; its theme decides type and colour. A tool that
ignores that chain produces a deck that **looks** templated and breaks the moment
a page is edited: text boxes float outside the master, a figure is stretched to a
box it never belonged in, the cover is fixed and pages 4–12 are still the old
deck, and the exported PDF disagrees with the pptx after a font substitution.

This is a daily, expensive failure in real research groups, and it is exactly the
part that is hard to fake: inheritance either happened in the package XML or it
did not, and a reviewer can check it without trusting the author.

## 好作品 / what the Skill does

`main.py -> tpl_read -> tpl_plan -> tpl_fill -> tpl_pack -> tpl_verify -> tpl_export`

1. **Read the template as an authority.** Canvas in EMU, masters, layouts,
   placeholders (type, idx, name), resolved geometry — including the case where a
   layout omits `a:xfrm` and the box must be inherited from the master
   placeholder with the same type/idx — effective level-1 size and where it came
   from, theme fonts (major/minor × latin/ea/cs) and the full colour scheme.
2. **Plan inside the fixed count.** One page per content unit, role from a fixed
   vocabulary, claim = a sentence cut to a single title line, bullets = prefixes
   of source sentences, a figure per evidence page, locator per page. A material
   budget per page keeps the limitation and conclusion pages from being starved.
3. **Bind through the layout.** Shapes are emitted with `<p:spPr/>` and no
   `a:xfrm`, and runs with no `sz`, no colour and no typeface: geometry and type
   are inherited, not copied. Page numbers are `a:fld type="slidenum"`. Figures
   are contain-fit and centred; if the aspect already matches within 2% the
   placeholder box itself is inherited.
4. **Fit content before type.** Cut a bullet → shorten the title to one line →
   shrink toward the floor (title 24, body 14, caption 11, footer 10 pt) → report
   `overflow`. Never quiet 8 pt.
5. **Verify two independent things.** Package fidelity (SHA-256 per master,
   layout, theme part; slide→layout relationships; placeholder existence) and
   page geometry (canvas bounds, overlaps, picture aspect vs source pixels, type
   floor, page-number fields, notes). Findings name slide and shape.
6. **Export honestly.** `soffice` with a private profile → PDF → PNG per page via
   `pdftoppm`/PyMuPDF, plus font-substitution detection from `fc-list`. No engine
   means `unavailable`, and **no PDF is claimed anywhere**.

Package surgery keeps the template's own parts untouched and rewrites only the
slide list, the slides and their relationships — which is why byte-equality is a
meaningful proof rather than a coincidence.

## 好效果 / what changes against a base agent

The base behaviour on this class of task is easy to describe and was reproduced
in the self-tests: content pasted into absolute text boxes, one template page
reused, figures stretched to fill a placeholder, and a self-declared "done" with
no package-level evidence.

| dimension | base behaviour | this Skill |
|---|---|---|
| template inheritance | absolute shapes; template used as wallpaper | 100% of placeholders bound by (type, idx); geometry inherited (t1: 40/40, t2: 35/35); theme/master/layout bytes identical |
| type control | 9–12 pt to force fit | 0 overflow in 5/5 synthetic cases; every shrink logged with inherited vs used size |
| figures | stretch to box (distortion) | contain-fit; aspect checked against source pixels (3% tolerance) in the audit |
| batch consistency | cover fixed, rest stale | footer + `slidenum` field on every slide after the cover; feet and numbers added at donor geometry for layouts that omit them |
| traceability | "looks right" | `evidence_map.json` (claim ↔ source sentence, `exact-prefix`), `fill_report.json` (every binding action), `audit_report.json` (per-part hashes, per-page findings) |
| failure | silently produces something | named failure: corrupt template → exact package error + generated fallback, `status=partial`, compliance explicitly not claimed |
| export | PDF claimed, not produced | `render_report.json` states `ok/partial/unavailable`; no engine → no PDF claim |

Measured on five synthetic cases (`TEST_RESULTS.md`): 5/5 produce a deck that
reopens, 5/5 hit the fixed slide count exactly, 5/5 have zero audit errors, 0
overflow at the floor, and every case with an intact template keeps 100% of its
master/layout/theme parts byte-identical.

These numbers are software behaviour on invented cases. They are not a score, and
they say nothing about the organizer's three fixed cases.

## Files a reviewer should open first

1. `SKILL.md` — method, rules, failure table.
2. `resources/tpl_verify.py` — the checks, in code.
3. `TEST_RESULTS.md` — the five cases, one table.
4. `examples/minimal_example.md` — smallest input/output pair, labelled as an example.
