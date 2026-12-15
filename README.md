# 实验装置与技术路线图

按端口和图中连线分别记录物理连接与先后关系。检查端口方向、容量和流类型，搜索避开设备的正交路径，复读 SVG 路径检查穿越。核对 interfaces.json 和 clearance.json。密集图须检查交叉和相邻标签，指定锚点后重新布图。

Use the generated /app/output/review_template.json as the complete list of fields and element IDs. Copy it to /app/work/review.json only after rendering. Preserve all four hashes including proof_sha256. Open the real PNG, thumbnail and PDF (pdf-view.png is its local raster when available). For edits open original XML, before PNG/PDF, edit audit and the delta. Compare each ID with actual evidence in trace.json and original materials.
Record reviewer, review_method, semantic_review.status and one item per listed ID with concrete reason and source location. Only supported items can pass. Record visual_review, pdf_review and, for edits, before_review with status and specific observations arrays. Set coverage.status and coverage.detail against the requested outputs. Disclose uncertainty. A clean review uses supported for semantics and pass for checked views and coverage. Leave incomplete work unresolved. Never auto-sign. The first build deliberately awaits review. Run verify after inspection. A changed source, render, map or evidence file requires a fresh build, inspection and review. Use an empty output directory after archiving a prior build to work/revisions/.

# port-route

Offline Skill for experimental apparatus diagrams and technical route (workflow) diagrams: native Agent semantic extraction → evidence-linked IR → deterministic layout with explicit ports and typed flows → editable layered SVG + real PDF/PNG → independent port-anchor/direction/cycle checks and native review → source-preserving edits that reroute lines when components move.

It is not a scientific knowledge model, not an auto-labeller, and not a statistical tool. It does not judge whether an experimental design is correct; it keeps the diagram faithful to the material and verifiable against it.

## Invocation

Load `SKILL.md` in the Agent. Python 3.10+ is required; dependencies are host-installed (see `requirements.txt`). Production paths: input `/input/case.json` and `/input/task.md` + attachments, work `/app/work`, output `/app/output`, skill installed at `/skills/weekly-skill`.

```bash
python /skills/weekly-skill/run.py prepare --case /input/case.json --work /app/work --out /app/output
# Agent reads materials.json + probe.json, writes /app/work/figure_ir.json
python /skills/weekly-skill/run.py build --case /input/case.json --ir /app/work/figure_ir.json --work /app/work --out /app/output
# Agent opens figure.png + PDF, writes /app/work/review.json
python /skills/weekly-skill/run.py verify --case /input/case.json --work /app/work --out /app/output --review /app/work/review.json
```

Exit codes: 0 complete (prepare succeeded, or reviewed case complete), 1 real incomplete delivery, 2 blocked/failed. Actual artifacts survive late failures; `run_history.json` records measured seconds and exact argv per invocation.

## Outputs

- `figure.svg` editable layered SVG (layers: background/components/steps/flows/ports/labels/legends) with stable IDs and `data-*` evidence anchors; `figure.pdf` and `figure.png` real exports.
- `component_manifest.json`, `connection_table.json`, `step_dependencies.json` (when steps exist).
- `diagnostics.json` (full checks), `result.json` (contract-adapted result), `export_report.json`, `artifact_manifest.json`.
- Edit mode also emits `original.svg`, `before.png`, `before.pdf` and `edit_audit.json` (before/after connection diff, non-target preservation). `check` emits `check_report.json`.

## Minimal synthetic example

The `examples/` directory is invented interface documentation only, never an official-case answer:

```bash
python ABSOLUTE_SKILL/run.py prepare --case ABSOLUTE_SKILL/examples/case.json --work LOCAL_WORK --out LOCAL_OUTPUT
python ABSOLUTE_SKILL/run.py build --case ABSOLUTE_SKILL/examples/case.json --ir ABSOLUTE_SKILL/examples/ir.json --work LOCAL_WORK --out LOCAL_OUTPUT
```

Then open `LOCAL_OUTPUT/figure.png`, write a hash-bound review per `rules/review.md`, and run `verify`.

## Dependencies and limits

Tested complete path: Python 3.12.4, Matplotlib 3.10.9, Pillow 12.2.0, fontTools 4.62.1, jsonschema 4.25.1, Poppler `pdfinfo`/`pdffonts`. The Matplotlib strict SVG-DOM adapter renders the generated subset (paths, rects, circles, polygons, explicit-position text/tspans, markers, basic transforms) and produces vector PDF + raster PNG; it rejects unsupported appearance rather than silently dropping it. Font discovery checks cmap coverage and records substitution; missing glyph coverage is a failure, not a translation. No font binaries are bundled.

Orthogonal routing is deterministic and reroutes from port anchors when components move; crossings are reported separately from junctions and undeclared merges. Auto-layout handles apparatus grids and layered routes; complex custom geometry can be authored as `custom_svg`. Nested containment and arbitrary foreign-SVG re-routing are not supported (foreign SVGs support text/attribute edits only). CMYK/ICC and non-SVG formats need a genuinely available converter and are otherwise reported partial. Official harness behaviour, baselines and quality gains are not certified from local runs.
