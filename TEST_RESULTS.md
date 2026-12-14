# TEST_RESULTS — five synthetic cases

Everything below comes from `resources/selftest.py` and from the five case
directories built by `scratch/mk_case_tpl.py`. The paper text, the numbers and the
templates are **invented here** (the material says so). These are not organizer
cases, not answers, and not a score.

Command: `python resources/selftest.py` → `0 checks failed` (44 checks).

## What was run

| case | material | template | fixed count | what it exercises |
|---|---|---|---|---|
| `t1_en_169` | 1 md paper, 6 sentences of results, 2 captioned figures | 16:9, 4 layouts | 10 | the normal path: claims, figures, limitation, conclusion |
| `t2_zh_43` | Chinese paper, 12 sentences | 4:3, 4 layouts | 9 | CJK line breaking, 4:3 geometry, CJK title truncation |
| `t3_no_template` | same paper as t1 | **none supplied** | 8 | fallback template, non-compliance stated |
| `t4_broken_template` | same paper as t1 | **`not a zip file`** | 6 | exact package error, graceful rebuild |
| `t5_starting_deck` | a 3-slide old deck | 4:3, 4 layouts | 6 | deck→deck migration, thin material |

## Measured

| case | status | slides | placeholders | geometry inherited | runs | type inherited | overrides | overflow | audit errors | audit warnings |
|---|---|---|---|---|---|---|---|---|---|---|
| t1_en_169 | partial | 10/10 | 40 | 40 | 31 | 31 | 0 | 0 | 0 | 1 |
| t2_zh_43 | partial | 9/9 | 35 | 35 | 27 | 26 | 1 (shrink, logged) | 0 | 0 | 1 |
| t3_no_template | partial | 8/8 | 32 | 32 | 25 | 25 | 0 | 0 | 0 | 1 |
| t4_broken_template | partial | 6/6 | 23 | 23 | 18 | 18 | 0 | 0 | 0 | 1 |
| t5_starting_deck | partial | 6/6 | 22 | 22 | 17 | 17 | 0 | 0 | 0 | 1 |

The single warning in every case is `export_available`: this host has no
`soffice`/`libreoffice`, so no PDF was produced and none is claimed. That is also
why every status is `partial` — a deck without an export cannot be `success`
under this Skill's own rule.

Template fidelity, where a template existed: `template_parts.preserved = 14`
(master + 4 layouts + their rels + theme + notes master), `changed = 0`,
`missing = 0` in t1, t2, t5. In t3/t4 the comparison is against the generated
fallback and is labelled non-compliant in `LIMITS.md`.

## What the checks assert

`selftest.py` fails the run if any of these break, per case:

* `result.json` exists and the deck reopens through an independent reader;
* the deck has exactly the fixed slide count, and the plan has the same length;
* zero `error` findings from `tpl_verify`;
* ≥95% of placeholders inherit their geometry (measured: 100% in 5/5);
* ≥85% of text runs inherit their type (measured: 96–100%);
* master/layout/theme parts byte-identical whenever a real template was used;
* `evidence_map.json` has one row per slide, `speaker_notes.md` exists;
* a corrupt template is reported verbatim and the result is `partial`, never `success`.

## Defects this round actually fixed

These were real failures seen in this repository, not hypotheticals:

1. `fit_size()` was called with a `sub_size_pt` argument it does not accept → the
   whole pipeline fell back to `status=failed`. Fixed the call.
2. `tpl_read` resolved placeholder size from a layout's *sample run* (18 pt)
   before the master's `titleStyle` (30/44 pt), which made every title look
   oversized. Order is now layout `lstStyle` → master style → layout run → default.
3. Slide text read back as empty: the reader joined `a:r` elements instead of
   their `a:t` children. Fixed; text is now read per run and per field.
4. Long titles wrapped to two lines and collided with the body (measured
   `need 58 pt / box 56 pt`). Titles are now shortened to one measured line
   before any size reduction.
5. Chinese titles never shortened — `text.split()` yields one token — so five
   pages reported `overflow` at the floor. Now truncated per character until the
   wrap is one line.
6. A 4:3 template fixture produced title boxes 11.5 in wide on a 10 in canvas.
   Fixture scaling fixed; the audit had correctly flagged `shape_within_canvas`.
7. Material ran out before the last pages, leaving section dividers and gap
   pages. Pages now get a per-page budget that reserves one sentence each for the
   limitation and conclusion pages.
8. The abstract and the results section produced the same claim twice. Claims are
   now de-duplicated on a normalised 16-character identity.
9. Divider layouts (`secHead`, `tx`) have no `sldNum`/`ftr` placeholder, so those
   slides had no page number. The builder now borrows the donor layout's geometry
   and still writes a real `slidenum` field.

## What is still weak, honestly

* **One bullet per page** on these small synthetic papers: 16 usable sentences
  across 10 slides is a thin deck, and the budget spreads rather than invents.
  With a full paper the density rises; with a three-sentence deck it cannot.
* **No rendered inspection.** Without an office engine the Skill cannot see its
  own pages; it checks geometry, inheritance and type size, and says so. A real
  render may still reveal a collision that arithmetic cannot.
* **Fallback compliance.** If the case supplies no readable template, the deck is
  correct inside a generated package but it is not the organizer's template, and
  the report says `NOT template-compliant`.
