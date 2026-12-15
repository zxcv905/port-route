# Real review and bounded repair

Read the current source and workorder again, then open the actual `figure.png` and PDF (for edits also `before.png` and the original SVG/audit). Do not review only the IR or count quotes. For every component check the label and port names; for every flow check both endpoints on the declared ports, the arrowhead at the target end, the flow kind/line style, and the qualifier; for every step check order, parallel branches, feedback condition and that the loop is not silently linearised. Compare the component count and connection table against the source line by line.

Write `review.json` with actual hashes, the reviewer identity/method, and specific observations:

```
{
  "figure_sha256": "actual SHA-256 of output/figure.svg",
  "ir_sha256": "actual SHA-256 of output/figure_ir.json",
  "preview_sha256": "actual SHA-256 of output/figure.png",
  "reviewer": "same Agent / independent review, honestly described",
  "semantic_review": {"status":"supported", "items":[
    {"element_id":"actual IR ID", "status":"supported", "reason":"specific source locator and semantic judgement"}
  ]},
  "visual_review": {"status":"pass", "observations":["specific observed preview details"]},
  "coverage": {"status":"pass", "detail":"every required workorder element checked; explain unknowns"},
  "uncertainty": []
}
```

Items must cover every component, flow, step, step relation and edit target. Contradicted, ambiguous or not-reviewed items do not count as supported. A crossing is not a junction; verify the checker's crossing/junction report on the actual preview. Unsupported required claims or unreadable sources are blocking uncertainty. A disclosed unknown (e.g. signal analogue vs digital) can be non-blocking when the task allows it.

Never prefill a passing review before viewing outputs. Review binds the current SVG/IR/PNG; any rebuild requires reinspection and new hashes. A checker's quoted-text match does not establish meaning. Keep the reviewer identity/method accurate; do not fabricate a second model, human approval or an official baseline comparison.

For a failure, save prior real outputs under `work/revisions/round-N`, name the defective element and the exact fix, revise the IR or patch, rebuild and verify. Default maximum is two repair rounds. Stop with an honest incomplete delivery if the blocker remains, the budget expires, or a renderer cannot express the necessary figure. Do not silently drop labels, reverse edges, merge crossings, or manufacture exports to pass checks.
