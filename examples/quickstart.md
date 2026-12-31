# Quickstart — Wave-4 Split-Turn Offline Demo

This walkthrough demonstrates the complete offline Split-Turn workflow using the synthetic illustrative dataset under `examples/demo-case/` (perovskite-silicon tandem solar cell encapsulation — illustrative example only, not an official benchmark case).

## 1. Turn 1 — Deterministic Extraction & Chunking (`extract`)

```bash
python3 -B -X utf8 scripts/run_skill.py extract \
  --input examples/demo-case \
  --work /tmp/litmesh_demo/work \
  --out /tmp/litmesh_demo/output
```

Turn 1 immediately writes:
- `/tmp/litmesh_demo/work/lm4_manifest.md` (`<= 4,500 B`) and `/tmp/litmesh_demo/work/lm4_chunk_01.md`, ... (each `<= 6,000 B`)
- `/tmp/litmesh_demo/work/lm4_pipeline_ctx.json`
- Intermediate safety-net `/tmp/litmesh_demo/output/result.json` (`status="partial"`) plus baseline companion ledgers

## 2. Turn 2 & Turn 3A/3B — Read Chunks & Write Analysis + Synthesis

Inspect `lm4_manifest.md` and `lm4_chunk_*.md`, then copy the illustrative Turn-3A and Turn-3B samples (each strictly `<= 9,500 B`):
- `examples/demo-case/sample_screening_analysis.json` -> `/tmp/litmesh_demo/work/lm4_screening_analysis.json`
- `examples/demo-case/sample_synthesis_review.md` -> `/tmp/litmesh_demo/work/lm4_synthesis_review.md`

## 3. Turn 4 — Finalize & Upgrade to Terminal `status="answered"`

```bash
python3 -B -X utf8 scripts/run_skill.py finalize \
  --input examples/demo-case \
  --work /tmp/litmesh_demo/work \
  --out /tmp/litmesh_demo/output
```

Turn 4 validates quotes/DOIs/PRISMA closure, upgrades `/tmp/litmesh_demo/output/result.json` to terminal `status="answered"` (`<= 19,000 B`), updates all companion reports/CSVs/JSON ledgers, and prints `{"ok":true,"status":"answered","next_action":"DONE_STOP_NOW"}`.

## 4. Built-In Offline Self-Test

```bash
python3 -B -X utf8 scripts/run_skill.py --selftest
```
