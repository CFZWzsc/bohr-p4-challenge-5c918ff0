#!/usr/bin/env python3
"""Unified 4-Turn Harbor-Strict CLI for LitMesh PRISMA Federator."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_ROOT = Path(__file__).resolve().parent
if str(SCRIPT_ROOT) not in sys.path:
    sys.path.insert(0, str(SCRIPT_ROOT))

from litmesh import LITMESH_VERSION, OverlayFinalizer, PipelineRunner, run_selftest_suite  # noqa: E402


def _build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=f"LitMesh PRISMA Federator CLI ({LITMESH_VERSION})")
    ap.add_argument(
        "command",
        nargs="?",
        choices=("run", "ingest", "prepare", "auto", "finalize", "merge", "audit"),
        default="run",
        help="Execution phase: 'run' (Turn-1 standalone complete) or 'finalize' (Turn-4 non-destructive merge)",
    )
    ap.add_argument("--input", dest="input_dir", default="/input", help="Input directory containing case.json / input.json / nested cases")
    ap.add_argument("--case", dest="case_file", default="", help="Explicit path to case.json or input.json")
    ap.add_argument("--work", dest="work_dir", default="", help="Working directory for brief.md and agent_overlay.json")
    ap.add_argument("--out", "--output", dest="output_target", default="/app/output", help="Output directory or explicit result.json path")
    ap.add_argument("--overlay", "--agent-json", dest="overlay_file", default="", help="Optional Turn-3 agent_overlay.json path")
    ap.add_argument("--autofix", action="store_true", help="Enable strict autofix guards during finalize")
    ap.add_argument("--selftest", action="store_true", help="Run built-in offline verification suite")
    return ap


def _resolve_output_targets(raw_target: str) -> tuple[Path, Path | None]:
    p = Path(raw_target)
    if p.suffix.lower() == ".json":
        return p.parent, p
    return p, None


def main(argv: list[str] | None = None) -> int:
    ns = _build_parser().parse_args(argv if argv is not None else sys.argv[1:])

    if ns.selftest:
        report = run_selftest_suite()
        sys.stdout.write(json.dumps(report, ensure_ascii=False, separators=(",", ":")) + "\n")
        return 0 if report.get("ok") else 1

    out_dir, result_override = _resolve_output_targets(ns.output_target)
    work_dir = Path(ns.work_dir) if ns.work_dir else (out_dir.parent / "work")
    explicit_case = Path(ns.case_file) if ns.case_file else None
    input_dir = None if explicit_case is not None else Path(ns.input_dir)
    overlay_path = Path(ns.overlay_file) if ns.overlay_file else None

    if ns.command in ("finalize", "merge", "audit"):
        summary = OverlayFinalizer().finalize(
            input_dir=input_dir,
            work_dir=work_dir,
            out_dir=out_dir,
            overlay_path=overlay_path,
            explicit_case=explicit_case,
            result_file_override=result_override,
            autofix=ns.autofix or True,
        )
    else:
        summary = PipelineRunner().run(
            input_dir=input_dir,
            work_dir=work_dir,
            out_dir=out_dir,
            explicit_case=explicit_case,
            result_file_override=result_override,
        )

    sys.stdout.write(json.dumps(summary, ensure_ascii=False, separators=(",", ":")) + "\n")
    return 0 if summary.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
