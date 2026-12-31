# Quickstart — Wave-4.5 Turn-1-Complete Offline Demo

This walkthrough demonstrates the complete offline 3-Step workflow using the synthetic illustrative dataset under `examples/demo-case/` (perovskite-silicon tandem solar cell encapsulation — illustrative example only, not an official benchmark case).

## 1. Step 1 — Turn-1 Complete Baseline (`run`)

```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/run_skill.py run \
  --input examples/demo-case \
  --work /tmp/litmesh_demo/work \
  --out /tmp/litmesh_demo/output
```

Step 1 immediately writes:
- Complete `/tmp/litmesh_demo/output/result.json` (`status="answered"`, `100..19,000 B`) plus all 9 publication-grade companion ledgers and reports
- High-density `/tmp/litmesh_demo/work/lm4_manifest.md` (`<= 4,200 B`) and optional `/tmp/litmesh_demo/work/lm4_chunk_01.md`, ... (each `<= 6,000 B`)
- Checkpoint `/tmp/litmesh_demo/work/lm4_pipeline_ctx.json`

## 2. Step 2 — Review Manifest & Write Enrichment (`<= 9,500 B`)

Read ONLY `/tmp/litmesh_demo/work/lm4_manifest.md`, then write a concise enrichment file at `/tmp/litmesh_demo/work/lm4_enrichment.json` matching its copy-ready template.

## 3. Step 3 — Lossless Finalize (`finalize --autofix`)

```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/run_skill.py finalize --autofix \
  --input examples/demo-case \
  --work /tmp/litmesh_demo/work \
  --out /tmp/litmesh_demo/output
```

Step 3 merges any valid enrichment, validates quotes/DOIs/PRISMA closure, preserves Turn-1 deliverables losslessly if enrichment is absent or malformed, maintains `status="answered"` (`<= 19,000 B`), and prints `{"ok":true,"status":"answered","next_action":"DONE_STOP_NOW"}`.

## 4. Built-In Offline Self-Test

```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/run_skill.py --selftest
```
