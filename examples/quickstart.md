# Quickstart — Offline Four-Turn Demo

This walkthrough demonstrates the complete offline workflow using the synthetic illustrative dataset under `examples/demo-case/` (synthetic perovskite-silicon tandem solar cell encapsulation records — illustrative example only, not an official benchmark case).

## 1. Turn-1 Standalone Complete Run

```bash
python3 -B -X utf8 scripts/run_skill.py run \
  --input examples/demo-case \
  --work /tmp/litmesh_demo/work \
  --out /tmp/litmesh_demo/output
```

Turn 1 immediately generates:
- `/tmp/litmesh_demo/output/result.json` (minified, `<= 18,500 B`, `status="answered"`, verbatim-grounded)
- `/tmp/litmesh_demo/output/search-strategy-report.md` & `federated-search-report.md`
- `/tmp/litmesh_demo/output/federated-queries.json` & `prisma-flow-ledger.json`
- `/tmp/litmesh_demo/output/dedup-overlap-matrix.csv` & `merged-candidates.csv`
- `/tmp/litmesh_demo/output/run-review.md` & `anomaly-report.json`
- `/tmp/litmesh_demo/work/brief.md` (`<= 4,500 B`)

## 2. Optional Turn-3 Overlay & Turn-4 Non-Destructive Merge

Copy `examples/demo-case/sample_overlay.json` to `/tmp/litmesh_demo/work/agent_overlay.json`, then finalize:

```bash
python3 -B -X utf8 scripts/run_skill.py finalize --autofix \
  --input examples/demo-case \
  --work /tmp/litmesh_demo/work \
  --out /tmp/litmesh_demo/output
```

## 3. Built-In Offline Self-Test

```bash
python3 -B -X utf8 scripts/run_skill.py --selftest
```
