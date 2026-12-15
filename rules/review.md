# Current review protocol

Use the generated /app/output/review_template.json as the complete list of fields and element IDs. Copy it to /app/work/review.json only after rendering. Preserve all four hashes including proof_sha256. Open the real PNG, thumbnail and PDF (pdf-view.png is its local raster when available). For edits open original XML, before PNG/PDF, edit audit and the delta. Compare each ID with actual evidence in trace.json and original materials.
Record reviewer, review_method, semantic_review.status and one item per listed ID with concrete reason and source location. Only supported items can pass. Record visual_review, pdf_review and, for edits, before_review with status and specific observations arrays. Set coverage.status and coverage.detail against the requested outputs. Disclose uncertainty. A clean review uses supported for semantics and pass for checked views and coverage. Leave incomplete work unresolved. Never auto-sign. The first build deliberately awaits review. Run verify after inspection. A changed source, render, map or evidence file requires a fresh build, inspection and review. Use an empty output directory after archiving a prior build to work/revisions/.

# Real review and bounded repair

Read the current source and workorder again, then open the actual `figure.png` and PDF (for edits also `before.png` and the original SVG/audit). Do not review only the IR or count quotes. For every component check the label and port names; for every flow check both endpoints on the declared ports, the arrowhead at the target end, the flow kind/line style, and the qualifier; for every step check order, parallel branches, feedback condition and that the loop is not silently linearised. Compare the component count and connection table against the source line by line.

Write `review.json` with actual hashes, the reviewer identity/method, and specific observations:

Use every field in the emitted review_template.json, including proof_sha256, pdf_review and the edit-specific before_review.

Items must cover every component, flow, step, step relation and edit target. Contradicted, ambiguous or not-reviewed items do not count as supported. A crossing is not a junction; verify the checker's crossing/junction report on the actual preview. Unsupported required claims or unreadable sources are blocking uncertainty. A disclosed unknown (e.g. signal analogue vs digital) can be non-blocking when the task allows it.

Never prefill a passing review before viewing outputs. Review binds the current SVG/IR/PNG; any rebuild requires reinspection and new hashes. A checker's quoted-text match does not establish meaning. Keep the reviewer identity/method accurate; do not fabricate a second model, human approval or an official baseline comparison.

For a failure, save prior real outputs under `work/revisions/round-N`, name the defective element and the exact fix, revise the IR or patch, rebuild and verify. Default maximum is two repair rounds. Stop with an honest incomplete delivery if the blocker remains, the budget expires, or a renderer cannot express the necessary figure. Do not silently drop labels, reverse edges, merge crossings, or manufacture exports to pass checks.
