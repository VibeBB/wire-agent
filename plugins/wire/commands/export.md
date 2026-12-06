---
description: Export manufacturing projections from a harness contract.
argument-hint: <contract.json> <out_dir>
allowed-tools:
  - terminal
---
Inside OpenHands, wire commands run inside the pinned tools image via the
plugin launcher. Resolve the plugin root the same way the hooks do
(`$WIRE_PLUGIN_ROOT`, `${OPENHANDS_PROJECT_DIR}/plugins/wire`,
`~/.agents/plugins/wire`, `~/.openhands/plugins/installed/wire`) into
`$WIRE_PLUGIN`, then call `python3 "$WIRE_PLUGIN/scripts/wire_launcher.py"
<args>`. In a repo checkout, `uv run python -m wire <args>` is equivalent.


Run `python3 "$WIRE_PLUGIN/scripts/wire_launcher.py" export --contract <file> --out <dir>` to write
`wire-list.csv`, `cut-table.csv`, `bom.json`, `bom.csv`,
`harness-diagram.drawio.svg`, `route-plan.drawio.svg` when imported
mech anchors carry `position_mm`, `manifest.json`, and `provenance.json`.
The `.drawio.svg` is rendered by drawio-desktop itself — a WireViz-style
pin-table diagram that displays as SVG and embeds the editable drawio
model; opening it in diagrams.net exposes two layers (the `harness`
connector/cavity layer and a `wires` layer that can be locked or
hidden), edges bound to cavity cells, splice nodes, dashed twisted-pair
bands, physical insulation colors (`X/Y` codes draw a striped overlay),
and greyed unused cavities. Same-connector loops draw a small bump off
the channel-facing side. Export does not judge the design — run
`/wire:gates` or `wire_author` for a verdict.

`--drawio png,jpg,pdf,html,svg,xml` (also on `author`, and `drawio` on
the `wire_author` MCP tool) renders extra `harness-diagram.<ext>`
projections through `drawio -x` in the tools image: png/jpg are 2×
vision-review rasters (the FileEditorTool sends them to the vision LLM
directly), pdf/html/xml are review or interchange copies, and `svg` is
the same drawing without the embedded model. `--png` is a shorthand for
`--drawio png` and also writes `route-plan.png` when a route plan exists. Rendered bytes depend on the drawio/font versions on the
host, so treat them as review aids — the manifest records actual hashes.

Every rendered raster must then be vision-inspected — required, not
optional. A raster you inspect visually is an observation, not a
verdict: persist it as `review-visual-<slug>.advisory.json` with the
`review-record` subcommand (`--image`, `--model`, `--checklist`,
`--impression`, `--findings`, `--summary`), the same record `wire-review`
writes — never hand-assembled JSON. The impression is a substantive
multi-sentence reading (the validator rejects terse records). This
applies whether the review ran through `wire-review` or inline here.

For arbitrary drawio-desktop exports (vsdx/csv/mermaid inputs, page/layer
selection, layout passes), the `wire_drawio` MCP tool and
`python -m wire drawio` support the rendering flags below. The CLI also
allows arbitrary options; MCP calls require the selected absolute `workspace`
and take paths only through `input_path`, `output_path`, and `baseline_path`.
Useful flags:
`-l wires` exports just the wires layer, `--size page --crop` a
print-ready full-page PDF, `-u` an uncompressed (diffable) SVG/XML,
`--theme dark` a dark render, `-s`/`--width`/`--height` rescale, `-t`
transparent PNG/SVG, `-p`/`-g`/`-a` page selection, and `--layout
elkLayered` (or a preset like `organic`) an alternative auto-layout.
