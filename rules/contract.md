# Actual input and result contract

Read the current case, task and attachments. `prepare` indexes declared material paths and preserves an early incomplete status; it does not interpret natural language. Use native tools for real PDFs/spreadsheets/images; preserve physical pages/rows/element IDs. Never infer missing source content.

The contract adapter supports a `{properties,required}` JSON Schema, a field-name/description mapping, a list of field names or named descriptors, and a `{fields:[...]}` wrapper. JSON Schema constraints are checked with installed jsonschema. Remote schema references are never fetched. Unknown structures, missing real values, unavailable validators or invalid types are explicit violations. A strict schema keeps only declared fields plus `case_id`; full diagnostics remain in `diagnostics.json`.

Core result includes: `case_id`, `parse`, `case_status`, `artifact`, `evidence`, `sources`, `verification`, `change_log`, `missing_information`, `uncertainty`, `errors`, plus `component_manifest`, `connection_table`, `step_dependencies` and `edit_audit` paths when produced. The native Agent maps actual requested names with `result_bindings` (e.g. `{"drawing":"/artifact/editable_source"}`) or supplies `result_fields` for additional source-backed findings; neither can overwrite engine evidence/status/verification. Provide correct types and source-linked content; do not fill unknown fields with descriptions or speculative values.

`output_names:{"editable_source":"requested.svg","pdf":"requested.pdf","png":"requested.png"}` creates checked output-contained relative aliases after rendering. Canonical `figure.svg`/`figure.pdf`/`figure.png` remain for verification. Report any unmet filename/format requirement; do not promise arbitrary schema automation.

CLI paths are configurable and independent of cwd. Defaults: `--case /input/case.json --work /app/work --out /app/output`. Production installed skill is `/skills/weekly-skill`. Runtime never installs dependencies or connects to the network. Material paths must be relative, contained, symlink-free, without parent traversal or external XML resources.

Commands and exit codes:
- `prepare` → exit 0 with an incomplete delivery and `probe.json`/`materials.json`.
- `build` → renders from the IR; exit 0 means rendered and every structural/export/port check passed (native review still pending), 1 means real incomplete output, 2 means blocked/failed (bad IR, evidence mismatch, sequence cycle, patch precondition mismatch, export failure).
- `check` → runs the independent port-anchor/direction/connectivity/cycle validation on `out/figure.svg` against the IR and writes `check_report.json`; exit 0 when every check passes. Use it on tampered copies to prove the checker catches a wrong port or reversed arrow.
- `verify` → re-evaluates from actual files, adds the native review, contract and artifact-integrity checks; exit 0 only when the case is complete.

Status is honest: input parse completion alone never implies scientific success. Existing artifacts and failure reasons are retained; partial deliverables survive late failures. If an official status enum differs, adapt final results explicitly and retain engine diagnostics.
