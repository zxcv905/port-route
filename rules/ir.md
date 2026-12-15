# Agent-to-program IR (port-route)

Internal format, not the platform input schema. Write UTF-8 JSON. Required top-level keys: `schema_version:"1.0"`, `mode`, `sources`, `canvas`, `evidence`. A generation also has the mode-specific content below. Preserve `case_id` when supplied.

Modes: `apparatus` (components + flows), `route` (steps + step_relations), `combined` (both regions on one canvas), `edit` (`edit_source_id` + `edits`), `custom_svg` (`custom_svg_path` relative to work, copied only after safety validation; still needs the same source/evidence inventory).

Sources: `{id,path,sha256,version}`. Paths are input-relative and contained within the input root; compute SHA-256 from actual bytes. Evidence: `{id,source_id,locator,quote,basis,claim}`. Text locators have 1-based `line_start,line_end`; PDF `page` is the 1-based physical page; SVG `element_id`; quotes must occur at that actual location. OCR is uncertain transcription, not verbatim proof.

Canvas: `{width_mm,height_mm,dpi,language,color_space:"RGB",font_family:"DejaVu Sans"}`. `dpi` is the raster density; physical size and viewBox stay consistent. Optional `title` is task-derived or an explicit style description.

Components: `{id,label,kind,evidence_ids,x?,y?,width?,height?,ports[]}`. Each port is `{id,name,side,offset,kind,evidence_ids}` with `side` in N/S/E/W (or top/bottom/right/left) and `offset` 0–1 along that side. Ports are the only legal connection anchors: a flow never snaps to a component frame. Explicit x/y are SVG viewBox units (4 units/mm); when absent the renderer auto-grids. Long labels wrap on real font metrics.

Flows: `{id,source_component,source_port,target_component,target_port,kind,directed,qualifier?,evidence_ids}`. Kind in `material|energy|information|control|measurement|sequence|unknown`. Each kind has a fixed line style/colour and a legend entry. `directed` controls the arrowhead; undirected flows must not carry a marker. A qualifier is a short source-backed annotation, never the only evidence of meaning.

Steps: `{id,label,kind,evidence_ids}` with kind `step|decision|milestone`. Step relations: `{id,source_step,target_step,kind,condition?,evidence_ids}` with kind `sequence` (ordered prerequisite) or `feedback` (explicit loop back). `sequence` edges are layered with a topological-generation algorithm; a cycle among sequence edges is a conflict and blocks build. `feedback` edges are drawn as a separate orthogonal dashed path with the condition label and never participate in layering. Two steps in one generation only mean no stated ordering; do not claim simultaneity.

Edit: `edit_source_id` names the actual supplied SVG source; `edits` is a list of `{target_id,operation,evidence_ids,...}`:
- `move_component`: `{new_x,new_y}` — moves the component group, its body, label, ports and port labels, then re-routes every flow from the still-authoritative connection table; port bindings are preserved, only the local geometry changes.
- `set_text`: `{old_value,new_value}` on a leaf text/tspan.
- `set_attribute`: `{attribute,old_value,new_value}` for x/y/cx/cy/width/height/fill/stroke/stroke-width/font-size/font-family.
The patcher re-reads component positions from the existing SVG `data-*` attributes, applies the edits, re-routes incident flows, and verifies the canonical XML of every non-target element is unchanged. Foreign SVGs without `data-*` anchors support only `set_text`/`set_attribute`.

Extensions: `result_bindings` (JSON pointers to real generated results), `result_fields` (additional source-backed findings), `output_names` (`{"editable_source":..., "pdf":..., "png":...}`) are described in contract.md. `uncertainty` is `{element_id,detail,blocking,evidence_ids}`; blocking unknowns keep the case incomplete.

Every component/port/flow/step/relation and edit needs evidence. Style choices (positions, colours, canvas) are identified as such. The renderer never invents a port, reverses an arrow, or upgrades an undirected association into a directed flow.


## Additional supported fields

Use separate ports for distinct connectors. A port may declare polarity in in/out/both/unknown, capacity as an integer link limit and kind matching a supported flow type. Only supply constraints supported by evidence. accepts[] permits other documented flow types. Prefer unknown when unspecified. Place components with room for labels and port exits. Inspect interfaces.json for shared and unused ports and clearance.json for actual paths when flows exist. No automatic junction at a crossing. Inspect the physical diagram separately from step ordering. In an edit retain the existing bindings and non-target XML.
