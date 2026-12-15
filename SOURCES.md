# V4 design references

[NetworkX](https://github.com/networkx/networkx/blob/a4dde6c97addfaaffe2f4734208b666c09bbcd5a/networkx/algorithms/dag.py#L229-L242) at a4dde6c97addfaaffe2f4734208b666c09bbcd5a. BSD-3-Clause. Layout levels are derived from sequence edges. Return edges are audited against the reachable predecessors of each step.

[Markvis instructions](https://github.com/geekplux/markvis/blob/fd13ec9d6bda8b1d0aedd985550e9bc355c1c585/skills/markvis/SKILL.md#L14) at fd13ec9d6bda8b1d0aedd985550e9bc355c1c585. MIT. Its focus on editable source records informed the lookup instructions above the runbook. The implementation indexes SVG IDs and exact evidence references locally.

Design reading only. No upstream code, instructions, assets or new runtime dependencies included.

# Method provenance for the current revision

[cdelker/schemdraw / schemdraw/flow/flow.py](https://github.com/cdelker/schemdraw/blob/761f92d604003f35c6d9fecc70059bafac54ac8e/schemdraw/flow/flow.py#L45-L99) at 761f92d604003f35c6d9fecc70059bafac54ac8e, Git blob e7eb39892952e1447a9e34b16afeaa583e2d998f. MIT

Directional anchors informed the representation of port sides. Obstacle search and capacity checks are implemented here. Consulted for design only. No source files, fragments, prompts, assets or executable dependencies were imported from this repository. All new runtime logic was written locally. Runtime is offline.

## Earlier submission history (claims below refer to the earlier version only)

# Sources and independently implemented methods

Checked 2026-12-14. No third-party source, artwork, template or Skill text is copied into this package. The Python code is independently written. Installed libraries (Matplotlib, Pillow, fontTools, jsonschema, Poppler) are external runtime dependencies whose actual availability is recorded by `probe` in the runtime output.

| Inspected source / version | Actual files and license | Method adopted independently / destination | Limits and verification |
|---|---|---|---|
| [cdelker/schemdraw](https://github.com/cdelker/schemdraw/blob/761f92d604003f35c6d9fecc70059bafac54ac8e/schemdraw/flow/flow.py#L45-L99) · `flow.py` | `schemdraw/flow/flow.py` (named anchors/orientation); [MIT](https://github.com/cdelker/schemdraw/blob/761f92d604003f35c6d9fecc70059bafac54ac8e/LICENSE.txt) | Explicit per-component port registry (id, side, offset) and port-to-world coordinate recomputation after moves: `lib/route.py` | No schemdraw code, anchors or artwork copied; routing is an independent orthogonal polyline router with overlap/crossing scoring. |
| [networkx/networkx](https://github.com/networkx/networkx/blob/084e8148d82d40a5631f360e0d0e0b858a8c70fb/networkx/algorithms/dag.py#L283-L309) · `dag.py` | `networkx/algorithms/dag.py` topological_generations; [BSD-3-Clause](https://github.com/networkx/networkx/blob/084e8148d82d40a5631f360e0d0e0b858a8c70fb/LICENSE.txt) | Independent Kahn/generation layering for `sequence` step edges with cycle conflict detection and feedback separation: `lib/route.py` | No networkx code copied; same-layer steps are explicitly not asserted simultaneous. |

Also reused (with adaptation) from our own verified prior submission `scifigure-guard-task01` (same competition series, internal code, no external license): input isolation, evidence locators, contract adapter, safe-SVG parser and the strict Matplotlib SVG-DOM vector adapter in `lib/core.py` and `lib/route.py`. This reuse is limited to our own code as permitted by the task instructions.

No Anthropic PDF Skill was opened or derived from. No user archives or private guidance are distributed. Upstream links are attribution only, not this entry's GitHub bonus link; no public project URL is claimed here.

Verification notes: the two GitHub commits above were located via the links supplied with the task brief; exact upstream current HEAD was not re-fetched during this run. Local runtime versions are authoritative via `probe.json`; do not treat inspected commit IDs as installed versions.
