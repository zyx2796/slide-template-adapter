#!/usr/bin/env python3
"""Self-test: build synthetic cases, run the pipeline, assert the contract.

What this proves is software behaviour only: the same invariants a reviewer
would check by hand (fixed count, template parts untouched, placeholders bound
through the layout, no overflow at the floor, honest failure) hold on cases that
were invented here.  It says nothing about how the Skill does on the organizer's
material, and it must not be read as a score.
"""
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import tpl_compile  # noqa: E402
import tpl_read  # noqa: E402

FAILURES = []


def check(name, condition, detail=""):
    if condition:
        print("  ok   %s" % name)
    else:
        print("  FAIL %s %s" % (name, detail))
        FAILURES.append(name)


def build_cases(tmp):
    cases = os.path.join(tmp, "cases")
    subprocess.run([sys.executable, os.path.join(ROOT, "..", "scratch", "mk_case_tpl.py")],
                   capture_output=True)
    # mk_case_tpl writes next to itself; copy what it produced
    source = os.path.join(ROOT, "..", "scratch", "tplcases")
    if os.path.isdir(source):
        shutil.copytree(source, cases)
    return cases


def run_case(cases, name, out_root):
    src = os.path.join(cases, name)
    out = os.path.join(out_root, name, "out")
    work = os.path.join(out_root, name, "work")
    result = tpl_compile.run(src, out, work)
    return result, out, src


def main():
    tmp = os.path.join(ROOT, "..", "scratch", "selftest_tpl")
    if os.path.isdir(tmp):
        shutil.rmtree(tmp)
    os.makedirs(tmp)
    cases = build_cases(tmp)
    print("cases:", sorted(os.listdir(cases)))

    expected = {"t1_en_169": 10, "t2_zh_43": 9, "t3_no_template": 8,
                "t4_broken_template": 6}
    for name, count in sorted(expected.items()):
        print("\n== %s" % name)
        result, out, src = run_case(cases, name, os.path.join(tmp, "runs"))
        audit = json.load(open(os.path.join(out, "audit_report.json"), encoding="utf-8"))
        plan = json.load(open(os.path.join(out, "deck_plan.json"), encoding="utf-8"))
        deck = os.path.join(out, result.get("deck") or "")
        doc = tpl_read.inspect(deck)
        check("%s: result.json written" % name, os.path.exists(
            os.path.join(out, "result.json")))
        check("%s: deck opens" % name, bool(doc.get("readable")))
        check("%s: fixed slide count" % name, doc.get("slide_count") == count,
              "got %s want %s" % (doc.get("slide_count"), count))
        check("%s: plan count matches" % name, len(plan["slides"]) == count)
        errors = [f for f in audit["findings"] if f["level"] == "error"]
        check("%s: no audit errors" % name, not errors,
              "; ".join(f["check"] for f in errors[:3]))
        stats = audit["stats"]
        inherited = stats["geometry_inherited"] / float(max(stats["placeholders"], 1))
        check("%s: geometry inherited" % name, inherited >= 0.95,
              "%.0f%% inherited" % (100 * inherited))
        type_share = stats["runs_inheriting_type"] / float(max(stats["runs"], 1))
        check("%s: type inherited" % name, type_share >= 0.85,
              "%.0f%% inherited" % (100 * type_share))
        preserved = audit["template_parts"]
        if result.get("deck") and "fallback" not in result["deck"]:
            check("%s: template parts byte-identical" % name,
                  not preserved["changed"] and not preserved["missing"],
                  str(preserved)[:100])
        check("%s: evidence rows" % name, len(
            json.load(open(os.path.join(out, "evidence_map.json"),
                           encoding="utf-8"))["slides"]) == count)
        check("%s: notes written" % name, os.path.exists(
            os.path.join(out, "speaker_notes.md")))
        if name == "t4_broken_template":
            text = open(os.path.join(out, "LIMITS.md"), encoding="utf-8").read()
            check("t4: broken template reported", "could not be read" in text)
            check("t4: partial, not success", result["status"] == "partial")

    print("\n%d checks failed" % len(FAILURES))
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
