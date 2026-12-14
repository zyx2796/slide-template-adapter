#!/usr/bin/env python3
"""Entry point: adapt a deck into a supplied template and write the record.

    python3 main.py /input /app/output /app/work

Exit code is 0 whenever ``result.json`` was written, including an honest
``partial`` or ``failed`` result: the harness reads the file, not the code.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "resources"))


def main(argv):
    input_dir = argv[1] if len(argv) > 1 else os.environ.get("TPL_INPUT", "/input")
    output_dir = argv[2] if len(argv) > 2 else os.environ.get("TPL_OUTPUT", "/app/output")
    work_dir = argv[3] if len(argv) > 3 else os.environ.get("TPL_WORK", "/app/work")
    try:
        from tpl_compile import run
        result = run(input_dir, output_dir, work_dir)
    except Exception as error:  # never leave the output empty
        from tpl_compile import fallback
        result = fallback(input_dir, output_dir, work_dir, error)
    summary = {
        "status": result.get("status"),
        "case_id": result.get("case_id"),
        "deck": result.get("deck"),
        "audit": (result.get("audit") or {}).get("counts"),
        "export": (result.get("export") or {}).get("mode"),
    }
    if result.get("error"):
        summary["error"] = result["error"]
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
