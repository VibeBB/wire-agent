"""Expose the wire deterministic entry points over a stdio MCP transport.

Every tool returns a JSON text payload mirroring the CLI verdicts. The
transport never judges the design itself: observations carry no pass
authority beyond what the wrapped function returns.
"""

from __future__ import annotations

import asyncio
import base64
import json
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, cast

from jsonschema import Draft202012Validator
from mcp import types
from mcp.server import Server, ServerRequestContext
from mcp.server.lowlevel import NotificationOptions
from mcp.server.models import InitializationOptions
from mcp.server.stdio import stdio_server

from . import __version__, _vrp
from .contract import HarnessContract
from .doctor import run_doctor
from .liaison import RespondInput, inbox, respond
from .records import (
    DecisionInput,
    InsightStatusInput,
    ReadInput,
    ReconcileInput,
    SongReceiptInput,
    StageImpressionInput,
    VisionReviewInput,
    record_decision,
    record_impression,
    record_insight,
    record_read,
    record_reconcile,
    record_song_receipt,
    record_vision_review,
    records_digest,
    records_search,
    records_summary,
)
from .route_plan import ROUTE_PLAN_PNG
from .standards import CONNECTOR_FAMILIES, WIRE_SPECS
from .workspace import (
    reject_symlinks,
    selected_workspace,
    workspace_path,
    workspace_root,
    workspace_schema,
)

_SCHEMAS: dict[str, dict[str, Any]] = {
    "wire_record_decision": DecisionInput.model_json_schema(),
    "wire_record_impression": StageImpressionInput.model_json_schema(),
    "wire_record_vision_review": VisionReviewInput.model_json_schema(),
    "wire_record_reconcile": ReconcileInput.model_json_schema(),
    "wire_record_insight": InsightStatusInput.model_json_schema(),
    "wire_record_song_receipt": SongReceiptInput.model_json_schema(),
    "wire_record_read": ReadInput.model_json_schema(),
    "wire_records_status": {
        "type": "object",
        "properties": {},
        "additionalProperties": False,
    },
    "wire_records_digest": {
        "type": "object",
        "properties": {},
        "additionalProperties": False,
    },
    "wire_records_search": {
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "system": {"type": "string"},
            "kind": {"type": "string", "enum": ["stage_impression", "vision_review"]},
            "stage": {"type": "string"},
            "artifact": {"type": "string", "description": "path fragment or sha256"},
            "severity": {"type": "string", "enum": ["info", "warning", "error"]},
            "open_only": {"type": "boolean"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 200},
        },
        "additionalProperties": False,
    },
    "wire_ux_inbox": {
        "type": "object",
        "properties": {},
        "additionalProperties": False,
    },
    "wire_ux_respond": RespondInput.model_json_schema(),
    "wire_view_image": {
        "type": "object",
        "properties": {"image_path": {"type": "string"}},
        "required": ["image_path"],
        "additionalProperties": False,
    },
    "wire_doctor": {
        "type": "object",
        "properties": {},
        "additionalProperties": False,
    },
    "wire_standards": {
        "type": "object",
        "properties": {
            "kind": {
                "type": "string",
                "enum": ["wire_specs", "connector_families"],
            }
        },
        "required": ["kind"],
        "additionalProperties": False,
    },
    "wire_validate_contract": {
        "type": "object",
        "properties": {"contract": {"type": "object"}},
        "required": ["contract"],
        "additionalProperties": False,
    },
    "wire_intake": {
        "type": "object",
        "properties": {
            "contract_path": {"type": "string"},
            "intake_path": {"type": "string"},
        },
        "required": ["contract_path", "intake_path"],
        "additionalProperties": False,
    },
    "wire_author": {
        "type": "object",
        "properties": {
            "contract_path": {"type": "string"},
            "out_dir": {"type": "string"},
            "png": {"type": "boolean"},
            "drawio": {"type": "array", "items": {"type": "string"}},
            "baseline_path": {"type": "string"},
        },
        "required": ["contract_path", "out_dir"],
        "additionalProperties": False,
    },
    "wire_gates": {
        "type": "object",
        "properties": {
            "contract_path": {"type": "string"},
            "out_dir": {"type": "string"},
        },
        "required": ["contract_path"],
        "additionalProperties": False,
    },
    "wire_sim_pdn_request": {
        "type": "object",
        "properties": {
            "contract_path": {"type": "string"},
            "out_dir": {"type": "string"},
        },
        "required": ["contract_path"],
        "additionalProperties": False,
    },
    "wire_formboard_export": {
        "type": "object",
        "properties": {
            "contract_path": {"type": "string"},
            "out_dir": {"type": "string"},
        },
        "required": ["contract_path"],
        "additionalProperties": False,
    },
    "wire_crimp_export": {
        "type": "object",
        "properties": {
            "contract_path": {"type": "string"},
            "out_dir": {"type": "string"},
        },
        "required": ["contract_path"],
        "additionalProperties": False,
    },
    "wire_continuity_export": {
        "type": "object",
        "properties": {
            "contract_path": {"type": "string"},
            "out_dir": {"type": "string"},
        },
        "required": ["contract_path"],
        "additionalProperties": False,
    },
    "wire_sim_pdn_check": {
        "type": "object",
        "properties": {"contract_path": {"type": "string"}},
        "required": ["contract_path"],
        "additionalProperties": False,
    },
    "wire_import": {
        "type": "object",
        "properties": {
            "contract_path": {"type": "string"},
            "source_path": {"type": "string"},
            "kind": {"type": "string", "enum": ["circuit-json", "csv", "mech-envelope"]},
            "out_path": {"type": "string"},
        },
        "required": ["contract_path", "source_path", "kind"],
        "additionalProperties": False,
    },
    "wire_drawio": {
        "type": "object",
        "properties": {
            "input_path": {"type": "string"},
            "output_path": {"type": "string"},
            "format": {"type": "string"},
            "options": {"type": "array", "items": {"type": "string"}},
            "baseline_path": {"type": "string"},
        },
        "required": ["input_path"],
        "additionalProperties": False,
    },
    "wire_drawio_lint": {
        "type": "object",
        "properties": {
            "diagram_path": {"type": "string"},
            "output_path": {"type": "string"},
        },
        "required": ["diagram_path"],
        "additionalProperties": False,
    },
}


def _validate_contract(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        contract = HarnessContract.model_validate(payload)
    except Exception as exc:
        return {"verdict": "fail", "stage": "schema", "detail": str(exc)}
    return {"verdict": "pass", "design": contract.name, "elements": len(contract.element_ids())}


def _text(payload: Any) -> list[types.ContentBlock]:
    return [
        types.TextContent(
            type="text", text=json.dumps(payload, indent=2, sort_keys=True, default=str)
        )
    ]


def _path_arg(value: str | None, root: Path | None) -> str | None:
    return str(workspace_path(value, root)) if value is not None else None


_IMAGE_MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}


def image_content(path: Path, *, renderer: bool = False) -> types.ImageContent | None:
    """Bind new renders to wire; a viewer preserves verified producer ancestry."""
    mime = _IMAGE_MIME.get(path.suffix.lower())
    if mime is None or not path.is_file():
        return None
    blob = path.read_bytes()
    return types.ImageContent(
        type="image",
        data=base64.b64encode(blob).decode("ascii"),
        mime_type=mime,
        _meta=(
            _vrp.rendered_image_metadata(path, blob, "wire")
            if renderer
            else _vrp.producer_image_metadata(path, blob, workspace_root())
        ),
    )


def tool_specs() -> list[types.Tool]:
    return [
        types.Tool(
            name=name,
            description=_DESCRIPTIONS[name],
            input_schema=workspace_schema(schema) if name in _SCOPED_TOOLS else schema,
            annotations=_ANNOTATIONS[name],
        )
        for name, schema in _SCHEMAS.items()
    ]


async def list_tools(
    ctx: ServerRequestContext | None, params: types.PaginatedRequestParams | None
) -> types.ListToolsResult:
    return types.ListToolsResult(tools=tool_specs())


_DESCRIPTIONS: dict[str, str] = {
    "wire_record_decision": (
        "Record a design decision (VibeBB Record Protocol): first principles, at least two "
        "options with pros/cons, the chosen option, a rationale of 200+ chars, evidence "
        "paths (hashed) or references, assumptions, unknowns, risks, revisit trigger. "
        "Record one for every non-trivial choice without being asked."
    ),
    "wire_record_impression": (
        "Record the impression that closes a stage: 400+ chars and 3+ sentences of prose, "
        "facets (observed, works, concerns with severity/about/anchor, maker and user "
        "feelings, next_actions), 2+ claims whose anchor is an exact token in the cited "
        "artifact, optional insights (testable hypotheses for any sister) and an upstream "
        "entry (adopted/deferred/disputed/noted + effect) for every sister impression you "
        "took in. Binds the artifacts by sha256; near copies of earlier impressions fail."
    ),
    "wire_record_vision_review": (
        "Record what you thought after looking at an image: the impression body (prose, "
        "facets, claims) plus findings and a lookback that re-checks every claim against "
        "the image. reviewer is primary, blind (independent, never shown the first review) "
        "or tiebreak. Bind to image_path (hashed) or a vision tool source_event_id."
    ),
    "wire_record_reconcile": (
        "Compare independent reviews of one image deterministically: [primary, blind] "
        "(round 1) or [primary, blind, tiebreak] (round 2, the last). A round-2 split is "
        "'unresolved' and counts as unknown; reviews are never re-asked beyond that."
    ),
    "wire_record_insight": (
        "Move an impression insight (hypothesis) through tried / adopted / rejected / "
        "deferred / superseded. Adopted needs a deterministic gate pass and a decision; "
        "rejected insights cannot be proposed again without 'revisits' and new evidence."
    ),
    "wire_record_song_receipt": (
        "Receive a bard song addressed to wire (liaison/<id>.bard-song.json): what it made "
        "you feel and whether it makes you look at the design again. Songs never feed a "
        "gate, and a receipt never asks bard for another song."
    ),
    "wire_record_read": (
        "Record that you took in a sister artifact; resolves the impressions bound to its "
        "bytes or cited in it. Imports do this automatically. Answer each resolved ref in "
        "the upstream field of your next impression."
    ),
    "wire_records_digest": (
        "Family-wide impression digest across observations/*: integrity per plugin, open "
        "concerns by severity, disputes, unanswered reads, insights and their status, "
        "split vision reviews and undelivered songs."
    ),
    "wire_records_search": (
        "Search every plugin's impressions by keyword, plugin, stage, artifact path or "
        "sha256, severity and open concerns. Logs with broken integrity are listed "
        "separately and never mixed into results."
    ),
    "wire_records_status": (
        "Counts of decision / impression / vision-review records and the last Stop-hook "
        "verdict listing records this session still owes."
    ),
    "wire_ux_inbox": (
        "List UX-creator SLP v2 requests in liaison/ that target wire, each with its state "
        "(new, answered, stale, blocked) and every malformed liaison file. Check it at "
        "session start and before answering."
    ),
    "wire_ux_respond": (
        "Write liaison/<request>.ux-response.json (SLP v2). Hashes the request inputs and "
        "the delivered artifacts; derives gate verdicts from design_reports. Refuses 'done' "
        "with a fail/unknown gate, on a stale or blocked request, without artifacts or an "
        "impression ref, and any decision/impression ref missing from the VRP logs."
    ),
    "wire_view_image": (
        "Return a workspace PNG/JPEG inline so a vision-capable model sees it (renders, "
        "intake photos, sister artifacts). Record a wire_record_vision_review afterwards."
    ),
    "wire_doctor": "Probe the wire tool environment; JSON verdict.",
    "wire_standards": "Return reference wire spec or connector family tables.",
    "wire_validate_contract": "Validate a harness contract JSON against the schema.",
    "wire_intake": "Run the intake/provenance gate between contract and intake files.",
    "wire_author": (
        "Export projections (optionally drawio-desktop renders: png, jpg, pdf, html, xml), "
        "run all gates, write the design report. png defaults to true so the harness "
        "diagram (and route plan, when mech anchors carry positions) come back inline."
    ),
    "wire_gates": "Re-run all deterministic gates on existing artifacts.",
    "wire_sim_pdn_request": (
        "Write the PDN sim brief and sim-request for the contract's simulation rails "
        "(default: next to the contract) for simulation-agent."
    ),
    "wire_formboard_export": (
        "Write <contract_id>.wire-formboard.json (route segment stations, anchors and the "
        "wires laid on each route with cut length and slack); fails when a wire is shorter "
        "than its route or no route is declared."
    ),
    "wire_crimp_export": (
        "Write <contract_id>.wire-crimp.json (crimp conditions with the wire ends they "
        "crimp) for production-engineering; fails when a termination lacks a condition."
    ),
    "wire_continuity_export": (
        "Write <contract_id>.wire-continuity.json (connector-cavity test points grouped "
        "by conductor, for the production continuity/isolation test); fails when a "
        "group mixes nets or has fewer than two test points."
    ),
    "wire_sim_pdn_check": (
        "Check simulation-agent's hash-bound PDN response for the contract; "
        "stale or tampered answers fail, missing ones are unknown."
    ),
    "wire_import": (
        "Merge a connectivity or envelope source file into a contract; writes "
        "<contract-stem>.merged.contract.json next to the contract when out_path "
        "is omitted."
    ),
    "wire_drawio": (
        "Export a drawio/vsdx/csv/mermaid file through drawio-desktop -x "
        "(pdf/svg/png/jpg/xml/html; options pass any extra drawio flags "
        "such as -l, --layout, --theme, --size, -u, -p, -g, -a)."
    ),
    "wire_drawio_lint": (
        "Advisory readability lint for a drawio mxfile; JSON report, never a gate verdict."
    ),
}


def _anno(title: str, *, write: bool) -> types.ToolAnnotations:
    return types.ToolAnnotations(
        title=title,
        read_only_hint=not write,
        destructive_hint=write,
        idempotent_hint=True,
        open_world_hint=False,
    )


_ANNOTATIONS: dict[str, types.ToolAnnotations] = {
    "wire_record_decision": _anno("Record decision", write=True),
    "wire_record_impression": _anno("Record stage impression", write=True),
    "wire_record_vision_review": _anno("Record vision review", write=True),
    "wire_record_reconcile": _anno("Reconcile vision reviews", write=True),
    "wire_record_insight": _anno("Record insight status", write=True),
    "wire_record_song_receipt": _anno("Record song receipt", write=True),
    "wire_record_read": _anno("Record upstream read", write=True),
    "wire_records_status": _anno("Records status", write=False),
    "wire_records_digest": _anno("Records digest", write=False),
    "wire_records_search": _anno("Records search", write=False),
    "wire_ux_inbox": _anno("UX liaison inbox", write=False),
    "wire_ux_respond": _anno("UX liaison respond", write=True),
    "wire_view_image": _anno("View image", write=False),
    "wire_doctor": _anno("Wire doctor", write=False),
    "wire_standards": _anno("Wire standards", write=False),
    "wire_validate_contract": _anno("Validate harness contract", write=False),
    "wire_intake": _anno("Intake gate", write=False),
    "wire_author": _anno("Author harness design", write=True),
    "wire_gates": _anno("Re-run gates", write=False),
    "wire_sim_pdn_request": _anno("Simulation PDN request", write=True),
    "wire_sim_pdn_check": _anno("Simulation PDN check", write=False),
    "wire_formboard_export": _anno("Formboard export", write=True),
    "wire_crimp_export": _anno("Crimp condition export", write=True),
    "wire_continuity_export": _anno("Continuity table export", write=True),
    "wire_import": _anno("Import connectivity source", write=True),
    "wire_drawio": _anno("Drawio export", write=True),
    "wire_drawio_lint": _anno("Drawio lint", write=True),
}


_WORKSPACE_HANDLERS: dict[str, Callable[[dict[str, Any], Path], dict[str, Any]]] = {
    "wire_record_decision": record_decision,
    "wire_record_impression": record_impression,
    "wire_record_vision_review": record_vision_review,
    "wire_record_reconcile": record_reconcile,
    "wire_record_insight": record_insight,
    "wire_record_song_receipt": record_song_receipt,
    "wire_record_read": record_read,
    "wire_records_status": lambda _payload, root: records_summary(root),
    "wire_records_digest": lambda _payload, root: records_digest(root),
    "wire_records_search": records_search,
    "wire_ux_inbox": lambda _payload, root: inbox(root),
    "wire_ux_respond": respond,
}

_SCOPED_TOOLS = (
    set(_WORKSPACE_HANDLERS)
    | {name for name, annotation in _ANNOTATIONS.items() if annotation.destructive_hint}
    | {"wire_gates", "wire_sim_pdn_check"}
)

_DRAWIO_VALUE_OPTIONS = {
    "-l",
    "--layers",
    "-s",
    "--scale",
    "--width",
    "--height",
    "-p",
    "--page-index",
    "-g",
    "--page-range",
    "--size",
    "--theme",
    "--layout",
    "-q",
    "--quality",
    "-b",
    "--border",
    "--timeout",
}
_DRAWIO_SWITCHES = {
    "--crop",
    "-u",
    "--uncompressed",
    "-t",
    "--transparent",
    "-a",
    "--all-pages",
    "-e",
    "--embed-diagram",
    "--embed-svg-metadata",
}


def _drawio_options(options: list[str]) -> list[str]:
    tokens = iter(options)
    for flag in tokens:
        if flag in _DRAWIO_SWITCHES:
            continue
        if flag in _DRAWIO_VALUE_OPTIONS:
            value = next(tokens, "")
            if value and not value.startswith("-"):
                continue
        raise ValueError(f"unsupported wire_drawio option: {flag}")
    return options


async def dispatch_tool(name: str, arguments: dict[str, Any]) -> list[types.ContentBlock]:
    from .cli import (
        cmd_author,
        cmd_continuity,
        cmd_crimp,
        cmd_drawio,
        cmd_formboard,
        cmd_gates,
        cmd_import,
        cmd_intake,
        cmd_sim_check,
        cmd_sim_request,
    )

    if name == "wire_doctor":
        return _text(run_doctor())
    root = selected_workspace(arguments.get("workspace")) if name in _SCOPED_TOOLS else None
    if name in _WORKSPACE_HANDLERS:
        assert root is not None
        scoped = dict(arguments)
        scoped.pop("workspace", None)
        return _text(_WORKSPACE_HANDLERS[name](scoped, root))
    if name == "wire_view_image":
        image_path = workspace_path(arguments["image_path"])
        image = image_content(image_path)
        if image is None:
            raise ValueError(f"not a readable PNG/JPEG: {arguments['image_path']}")
        return [*_text({"verdict": "pass", "image_path": str(image_path)}), image]
    if name == "wire_standards":
        kind = arguments["kind"]
        if kind == "wire_specs":
            return _text({key: vars(row) for key, row in sorted(WIRE_SPECS.items())})
        return _text(dict(sorted(CONNECTOR_FAMILIES.items())))
    if name == "wire_validate_contract":
        return _text(_validate_contract(arguments["contract"]))
    if name == "wire_intake":
        return _text(
            cmd_intake(
                _ns(
                    contract=str(workspace_path(arguments["contract_path"])),
                    intake=str(workspace_path(arguments["intake_path"])),
                )
            )
        )
    if name == "wire_author":
        contract_path = str(workspace_path(arguments["contract_path"], root))
        output = workspace_path(arguments["out_dir"], root)
        reject_symlinks(output)
        out_dir = str(output)
        result = cmd_author(
            _ns(
                contract=contract_path,
                out=out_dir,
                png=arguments.get("png", True),
                drawio=",".join(arguments.get("drawio", [])),
                baseline=_path_arg(arguments.get("baseline_path"), root),
            ),
            root=root,
        )
        images: list[types.ContentBlock] = []
        shown: list[str] = []
        for raster in ("harness-diagram.png", ROUTE_PLAN_PNG):
            image = image_content(Path(out_dir) / raster, renderer=True)
            if image is not None:
                images.append(image)
                shown.append(str(Path(out_dir) / raster))
        result["images"] = shown
        return [*_text(result), *images]
    if name == "wire_gates":
        return _text(
            cmd_gates(
                _ns(
                    contract=str(workspace_path(arguments["contract_path"], root)),
                    out=_path_arg(arguments.get("out_dir"), root),
                ),
                root=root,
            )
        )
    if name == "wire_sim_pdn_request":
        contract_file = workspace_path(arguments["contract_path"], root)
        out_dir = _path_arg(arguments.get("out_dir"), root) or str(Path(contract_file).parent)
        reject_symlinks(Path(out_dir))
        return _text(cmd_sim_request(_ns(contract=str(contract_file), out=out_dir), root=root))
    if name == "wire_formboard_export":
        contract_file = workspace_path(arguments["contract_path"], root)
        out_dir = _path_arg(arguments.get("out_dir"), root) or str(Path(contract_file).parent)
        reject_symlinks(Path(out_dir))
        return _text(cmd_formboard(_ns(contract=str(contract_file), out=out_dir), root=root))
    if name == "wire_crimp_export":
        contract_file = workspace_path(arguments["contract_path"], root)
        out_dir = _path_arg(arguments.get("out_dir"), root) or str(Path(contract_file).parent)
        reject_symlinks(Path(out_dir))
        return _text(cmd_crimp(_ns(contract=str(contract_file), out=out_dir), root=root))
    if name == "wire_continuity_export":
        contract_file = workspace_path(arguments["contract_path"], root)
        out_dir = _path_arg(arguments.get("out_dir"), root) or str(Path(contract_file).parent)
        reject_symlinks(Path(out_dir))
        return _text(cmd_continuity(_ns(contract=str(contract_file), out=out_dir), root=root))
    if name == "wire_sim_pdn_check":
        return _text(
            cmd_sim_check(
                _ns(contract=str(workspace_path(arguments["contract_path"], root))), root=root
            )
        )
    if name == "wire_import":
        contract_path = Path(workspace_path(arguments["contract_path"], root))
        if arguments.get("out_path"):
            out_path = workspace_path(arguments["out_path"], root)
        else:
            stem = contract_path.stem.removesuffix(".contract")
            out_path = workspace_path(contract_path.with_name(f"{stem}.merged.contract.json"), root)
        result = cmd_import(
            _ns(
                contract=str(contract_path),
                source=str(workspace_path(arguments["source_path"], root)),
                kind=arguments["kind"],
                out=str(out_path),
            ),
            root=root,
        )
        if result.get("verdict") == "pass":
            result["merged_contract"] = json.loads(out_path.read_text(encoding="utf-8"))
            result["out_path"] = str(out_path)
        return _text(result)
    if name == "wire_drawio":
        input_path = workspace_path(arguments["input_path"], root)
        fmt = arguments.get("format")
        if fmt is not None and (not isinstance(fmt, str) or not fmt.isalnum()):
            raise ValueError("format must be a file extension")
        output_path = workspace_path(
            arguments.get("output_path") or input_path.with_suffix(f".{fmt or 'pdf'}"),
            root,
        )
        reject_symlinks(output_path)
        result = cmd_drawio(
            _ns(
                input=str(input_path),
                out=str(output_path),
                format=fmt,
                options=_drawio_options(arguments.get("options", [])),
                baseline=_path_arg(arguments.get("baseline_path"), root),
            )
        )
        drawio_content: list[types.ContentBlock] = list(_text(result))
        emitted = result.get("path")
        if isinstance(emitted, str):
            image = image_content(Path(emitted), renderer=True)
            if image is not None:
                drawio_content.append(image)
        return drawio_content
    if name == "wire_drawio_lint":
        from .drawio_lint import lint_file

        report = lint_file(
            workspace_path(arguments["diagram_path"], root),
            workspace_path(arguments["output_path"], root)
            if arguments.get("output_path")
            else None,
        )
        return _text(report.model_dump(mode="json"))
    raise ValueError(f"unknown tool {name}")


async def call_tool(
    ctx: ServerRequestContext | None, params: types.CallToolRequestParams
) -> types.CallToolResult:
    name, arguments = params.name, params.arguments or {}
    spec = next((tool for tool in tool_specs() if tool.name == name), None)
    if spec is not None:
        errors = sorted(
            Draft202012Validator(spec.input_schema).iter_errors(  # pyright: ignore[reportUnknownMemberType]
                arguments
            ),
            key=lambda error: list(error.absolute_path),
        )
        if errors:
            first = errors[0]
            key = ".".join(str(part) for part in first.absolute_path)
            message = first.message if not key else f"'{key}': {first.message}"
            return types.CallToolResult(
                content=_with_image_metadata(
                    [types.TextContent(type="text", text=f"Input validation error: {message}")]
                ),
                is_error=True,
            )
    try:
        content = await dispatch_tool(name, arguments)
    except Exception as exc:
        return types.CallToolResult(
            content=_with_image_metadata(
                _text({"verdict": "fail", "detail": f"{name} error: {exc}"})
            ),
            is_error=True,
        )
    return types.CallToolResult(content=_with_image_metadata(content), is_error=False)


server: Server = Server(f"wire-mcp/{__version__}", on_list_tools=list_tools, on_call_tool=call_tool)


def _ns(**kwargs: Any) -> Any:
    import argparse

    return argparse.Namespace(**kwargs)


async def _run() -> None:
    async with stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream,
            write_stream,
            InitializationOptions(
                server_name=f"wire-mcp/{__version__}",
                server_version=__version__,
                capabilities=server.get_capabilities(
                    notification_options=NotificationOptions(),
                    experimental_capabilities={},
                ),
            ),
        )


def main() -> None:
    asyncio.run(_run())


def _with_image_metadata(content: Sequence[types.ContentBlock]) -> list[types.ContentBlock]:
    """Keep producer identity in text because SDK image conversion can omit metadata."""
    inline_images: list[dict[str, object]] = []
    for block in content:
        if not isinstance(block, types.ImageContent):
            continue
        identity: object = (block.meta or {}).get("vibebb_image_identity")
        if not isinstance(identity, dict):
            continue
        claim = cast(dict[str, object], identity)
        inline_images.append(
            {
                "path": claim.get("path"),
                "sha256": claim.get("sha256"),
                "attached": True,
                "identity_status": "bound",
                "image_identity": claim,
            }
        )
    if not inline_images:
        return list(content)
    return [
        *content,
        types.TextContent(type="text", text=json.dumps({"inline_images": inline_images})),
    ]


if __name__ == "__main__":
    main()
