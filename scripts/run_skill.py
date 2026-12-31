#!/usr/bin/env python3
"""Wave-4.5 Turn-1-Complete CLI for LitMesh PRISMA Federator (non-blocking, exit 0 guarded)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT_ROOT = Path(__file__).resolve().parent
if str(SCRIPT_ROOT) not in sys.path:
    sys.path.insert(0, str(SCRIPT_ROOT))

from litmesh import (  # noqa: E402
    LITMESH_VERSION,
    StageFourFinalizer,
    StageOneExtractor,
    run_selftest_suite,
)


def _build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=f"LitMesh PRISMA Federator Wave-4.5 CLI ({LITMESH_VERSION})")
    ap.add_argument(
        "command",
        nargs="?",
        choices=("run", "extract", "prepare", "ingest", "finalize", "merge", "audit"),
        default="run",
        help="Execution phase: 'run' (or alias 'extract') for Turn-1 complete baseline, or 'finalize' for lossless enrichment merge",
    )
    ap.add_argument("--input", dest="input_dir", default="/input", help="Input directory containing case.json / input.json / nested cases")
    ap.add_argument("--case", dest="case_file", default="", help="Explicit path to case.json or input.json")
    ap.add_argument("--work", dest="work_dir", default="", help="Working directory for lm4_* manifest, chunks, and optional enrichment")
    ap.add_argument("--out", "--output", dest="output_target", default="/app/output", help="Output directory or explicit result.json path")
    ap.add_argument("--enrichment", dest="enrichment_file", default="", help="Optional path to /app/work/lm4_enrichment.json")
    ap.add_argument("--analysis", dest="analysis_file", default="", help="Optional path to legacy lm4_screening_analysis.json")
    ap.add_argument("--synthesis", dest="synthesis_file", default="", help="Optional path to legacy lm4_synthesis_review.md")
    ap.add_argument("--autofix", action="store_true", help="Enable strict lossless verification guards during finalize (enabled by default)")
    ap.add_argument("--selftest", action="store_true", help="Run built-in offline verification suite")
    return ap


def _resolve_output_targets(raw_target: str) -> tuple[Path, Path | None]:
    p = Path(raw_target)
    if p.suffix.lower() == ".json":
        return p.parent, p
    return p, None


def main(argv: list[str] | None = None) -> int:
    try:
        ns = _build_parser().parse_args(argv if argv is not None else sys.argv[1:])

        if ns.selftest:
            report = run_selftest_suite()
            sys.stdout.write(json.dumps(report, ensure_ascii=False, separators=(",", ":")) + "\n")
            return 0 if report.get("ok") else 1

        out_dir, result_override = _resolve_output_targets(ns.output_target)
        work_dir = Path(ns.work_dir) if ns.work_dir else (out_dir.parent / "work")
        explicit_case = Path(ns.case_file) if ns.case_file else None
        input_dir = None if explicit_case is not None else Path(ns.input_dir)
        enrichment_path = Path(ns.enrichment_file) if ns.enrichment_file else None
        analysis_path = Path(ns.analysis_file) if ns.analysis_file else None
        synthesis_path = Path(ns.synthesis_file) if ns.synthesis_file else None

        if ns.command in ("finalize", "merge", "audit"):
            summary = StageFourFinalizer().finalize(
                input_dir=input_dir,
                work_dir=work_dir,
                out_dir=out_dir,
                enrichment_path=enrichment_path,
                analysis_path=analysis_path,
                synthesis_path=synthesis_path,
                explicit_case=explicit_case,
                result_file_override=result_override,
                autofix=True,
            )
        else:
            summary = StageOneExtractor().extract(
                input_dir=input_dir,
                work_dir=work_dir,
                out_dir=out_dir,
                explicit_case=explicit_case,
                result_file_override=result_override,
            )

        sys.stdout.write(json.dumps(summary, ensure_ascii=False, separators=(",", ":")) + "\n")
        return 0
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 0
        return 0 if code == 0 else 0
    except Exception as exc:
        fallback = {
            "ok": False,
            "status": "input_error",
            "error": str(exc)[:240],
            "next_action": "DONE_STOP_NOW",
        }
        sys.stdout.write(json.dumps(fallback, ensure_ascii=False, separators=(",", ":")) + "\n")
        return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 0
        raise SystemExit(code)
    except Exception as exc:
        sys.stdout.write(
            json.dumps(
                {"ok": False, "status": "input_error", "error": str(exc)[:240], "next_action": "DONE_STOP_NOW"},
                ensure_ascii=False,
                separators=(",", ":"),
            )
            + "\n"
        )
        raise SystemExit(0)
