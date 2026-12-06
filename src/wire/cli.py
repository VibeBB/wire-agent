"""wire command line interface.

Subcommands:
  doctor    probe the tool environment (JSON verdict)
  intake    validate an intake.json against a contract.json (JSON verdict)
  author    export projections, run all gates, write the report
  export    export projections without gates
  drawio    proxy a drawio-desktop -x export on a supported input
  drawio-lint  advisory readability lint for a drawio mxfile
  gates     re-run all gates on existing artifacts
  import    merge a connectivity or envelope source into a contract
  sim-request  hand the contract's supply loops to simulation-agent (PDN)
  sim-check    check simulation-agent's hash-bound PDN response
  formboard   export the 1:1 formboard layout for production-engineering
  crimp     export the crimp-condition table for production-engineering
  continuity export the continuity test table for production-engineering
  review-record  write a validated visual-review advisory JSON for an image
  record    append a VibeBB Record Protocol record (decision, impression,
            vision-review) or print the records status
  ux        SLP v2 liaison with UX-creator: `ux inbox`, `ux respond --json <file>`

All commands print a JSON verdict to stdout; the verdict is fail-closed.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Final, cast

from .advisory import VISUAL_CHECKLISTS
from .contract import HarnessContract, load_contract
from .doctor import run_doctor
from .export import drawio_export_formats, export_design, run_drawio_export
from .gates import run_gates
from .imports import (
    import_connectivity,
    import_envelope,
    load_connectivity_csv,
    load_connectivity_source,
    load_envelope_source,
)
from .intake import check_intake, load_intake
from .report import write_report

# Verdicts that map to exit 0; anything else (including a missing verdict) exits 1.
_SUCCESS_VERDICTS: Final[frozenset[str]] = frozenset({"pass", "ready"})


def verdict_exit_code(payload: dict[str, Any]) -> int:
    return 0 if payload.get("verdict") in _SUCCESS_VERDICTS else 1


def _emit(payload: dict[str, Any]) -> int:
    print(json.dumps(payload, indent=2, sort_keys=True))
    return verdict_exit_code(payload)


def _emit_doctor(args: argparse.Namespace) -> int:
    payload = run_doctor()
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0 if args.warn else verdict_exit_code(payload)


def cmd_intake(args: argparse.Namespace) -> dict[str, Any]:
    contract = load_contract(Path(args.contract))
    intake = load_intake(Path(args.intake))
    report = check_intake(contract, intake, Path(args.contract), Path(args.intake))
    return report.model_dump(mode="json")


def _load(path: str) -> HarnessContract:
    return load_contract(Path(path))


def _drawio_formats(args: argparse.Namespace) -> list[str]:
    return [f.strip() for f in getattr(args, "drawio", "").split(",") if f.strip()]


def _apply_baseline(
    args: argparse.Namespace, result: dict[str, Any], image_path: Path
) -> dict[str, Any]:
    """Record/compare the sha256 visual baseline for a rendered image."""
    baseline_arg = getattr(args, "baseline", None)
    if not baseline_arg or not image_path.is_file():
        return result
    from .render import record_or_compare_baseline

    verdict, image_sha = record_or_compare_baseline(image_path, Path(baseline_arg))
    result["baseline"] = verdict
    result["baseline_sha256"] = image_sha
    return result


def cmd_author(args: argparse.Namespace, *, root: Path | None = None) -> dict[str, Any]:
    out_dir = Path(args.out)
    try:
        contract = _load(args.contract)
    except Exception as exc:
        return {"verdict": "fail", "stage": "load", "detail": str(exc)}
    try:
        export_design(
            contract,
            out_dir,
            png=getattr(args, "png", False),
            drawio=_drawio_formats(args),
            asset_root=Path(args.contract).parent,
        )
    except (KeyError, RuntimeError) as exc:
        return {"verdict": "fail", "stage": "export", "detail": str(exc)}
    gate_report = run_gates(contract, out_dir, Path(args.contract).parent, root=root)
    report_path = write_report(contract, gate_report, out_dir)
    result = gate_report.to_dict(contract)
    result["report_path"] = str(report_path)
    return _apply_baseline(args, result, out_dir / "harness-diagram.png")


def cmd_export(args: argparse.Namespace) -> dict[str, Any]:
    out_dir = Path(args.out)
    try:
        contract = _load(args.contract)
    except Exception as exc:
        return {"verdict": "fail", "stage": "load", "detail": str(exc)}
    try:
        manifest = export_design(
            contract,
            out_dir,
            png=getattr(args, "png", False),
            drawio=_drawio_formats(args),
            asset_root=Path(args.contract).parent,
        )
    except (KeyError, RuntimeError) as exc:
        return {"verdict": "fail", "stage": "export", "detail": str(exc)}
    return _apply_baseline(
        args,
        {
            "verdict": "pass",
            "design": contract.name,
            "files": [entry["path"] for entry in manifest["files"]],
        },
        out_dir / "harness-diagram.png",
    )


def cmd_drawio(args: argparse.Namespace) -> dict[str, Any]:
    try:
        result = run_drawio_export(
            Path(args.input),
            Path(args.out) if args.out else None,
            args.format,
            args.options,
        )
    except RuntimeError as exc:
        return {"verdict": "fail", "stage": "drawio", "detail": str(exc)}
    emitted = Path(result["path"])
    if emitted.suffix.lower() in {".png", ".jpg", ".jpeg"}:
        result = _apply_baseline(args, result, emitted)
    return {"verdict": "pass", **result}


def cmd_drawio_lint(args: argparse.Namespace) -> dict[str, Any]:
    from .drawio_lint import lint_file

    report = lint_file(
        Path(args.diagram),
        Path(args.out) if args.out else None,
    )
    return report.model_dump(mode="json")


def cmd_gates(args: argparse.Namespace, *, root: Path | None = None) -> dict[str, Any]:
    try:
        contract = _load(args.contract)
    except Exception as exc:
        return {"verdict": "fail", "stage": "load", "detail": str(exc)}
    gate_report = run_gates(
        contract,
        Path(args.out) if args.out else None,
        Path(args.contract).parent,
        root=root,
    )
    return gate_report.to_dict(contract)


def cmd_sim_request(args: argparse.Namespace, *, root: Path | None = None) -> dict[str, Any]:
    """Write the PDN sim brief and request for simulation-agent."""
    from .sim_pdn import write_sim_request
    from .workspace import workspace_root

    try:
        contract = _load(args.contract)
    except Exception as exc:
        return {"verdict": "fail", "stage": "load", "detail": str(exc)}
    if contract.simulation is None:
        return {"verdict": "fail", "detail": "harness contract has no simulation section"}
    out_dir = Path(args.out) if args.out else Path(args.contract).parent
    root = root or workspace_root()
    resolved = out_dir.resolve()
    return write_sim_request(
        contract, out_dir, root=root if resolved == root or root in resolved.parents else None
    )


def cmd_sim_check(args: argparse.Namespace, *, root: Path | None = None) -> dict[str, Any]:
    """Check simulation-agent's hash-bound PDN response for the contract."""
    from .sim_pdn import pdn_check, resolve_response
    from .workspace import workspace_path, workspace_root

    try:
        contract = _load(args.contract)
    except Exception as exc:
        return {"verdict": "fail", "stage": "load", "detail": str(exc)}
    response = resolve_response(contract, Path(args.contract).parent)
    if root is not None and response is not None:
        response = workspace_path(response, root)
    return pdn_check(contract, response, root or workspace_root())


def _with_envelope(result: dict[str, Any], contract_path: str, root: Path | None) -> dict[str, Any]:
    """Write the envelope v3 provenance sidecar beside an exported sister artifact."""
    from ._envelope import write_envelope
    from .workspace import workspace_root

    path = result.get("path")
    if not isinstance(path, str):
        return result
    try:
        body = write_envelope(Path(path), "wire", [Path(contract_path)], root or workspace_root())
    except (OSError, ValueError) as exc:
        return {**result, "verdict": "fail", "detail": f"provenance refused: {exc}"}
    return {**result, "decision_refs": body["decision_refs"]}


def _validate_sister_output(
    contract: HarnessContract, out_dir: Path, suffix: str, root: Path | None
) -> None:
    if root is not None:
        from ._envelope import sidecar_path
        from ._vrp import OBSERVATIONS_DIR
        from .workspace import workspace_path

        artifact = out_dir / f"{contract.contract_id}.{suffix}.json"
        workspace_path(artifact, root)
        workspace_path(sidecar_path(artifact), root)
        workspace_path(Path(OBSERVATIONS_DIR) / "wire" / "decisions.jsonl", root)


def cmd_formboard(args: argparse.Namespace, *, root: Path | None = None) -> dict[str, Any]:
    """Write ``<contract_id>.wire-formboard.json`` for production-engineering."""
    from .formboard import write_formboard

    try:
        contract = _load(args.contract)
    except Exception as exc:
        return {"verdict": "fail", "stage": "load", "detail": str(exc)}
    out_dir = Path(args.out) if args.out else Path(args.contract).parent
    _validate_sister_output(contract, out_dir, "wire-formboard", root)
    return _with_envelope(write_formboard(contract, out_dir), args.contract, root)


def cmd_crimp(args: argparse.Namespace, *, root: Path | None = None) -> dict[str, Any]:
    """Write ``<contract_id>.wire-crimp.json`` for production-engineering."""
    from .crimp import write_crimp_table

    try:
        contract = _load(args.contract)
    except Exception as exc:
        return {"verdict": "fail", "stage": "load", "detail": str(exc)}
    out_dir = Path(args.out) if args.out else Path(args.contract).parent
    _validate_sister_output(contract, out_dir, "wire-crimp", root)
    return _with_envelope(write_crimp_table(contract, out_dir), args.contract, root)


def cmd_continuity(args: argparse.Namespace, *, root: Path | None = None) -> dict[str, Any]:
    """Write ``<contract_id>.wire-continuity.json`` for production-engineering."""
    from .continuity import write_continuity_table

    try:
        contract = _load(args.contract)
    except Exception as exc:
        return {"verdict": "fail", "stage": "load", "detail": str(exc)}
    out_dir = Path(args.out) if args.out else Path(args.contract).parent
    _validate_sister_output(contract, out_dir, "wire-continuity", root)
    return _with_envelope(write_continuity_table(contract, out_dir), args.contract, root)


def cmd_review_record(args: argparse.Namespace) -> dict[str, Any]:
    """Write `review-visual-<slug>.advisory.json` for a reviewed image.

    The reviewer supplies impression/findings as JSON; this command binds
    them to the image bytes (sha256), validates the detail against the
    typed schema, and writes the record deterministically — instead of a
    hand-assembled JSON that could drift from `advisory.py`.
    """
    from .advisory import write_review_record

    image = Path(args.image)
    try:
        raw: Any = json.loads(Path(args.findings).read_text(encoding="utf-8"))
        raw_list = cast(list[Any], raw) if isinstance(raw, list) else None
        if raw_list is None or not all(isinstance(item, dict) for item in raw_list):
            raise ValueError("findings JSON must be a list of objects")
        findings = cast(list[dict[str, Any]], raw_list)
        impression = (
            Path(args.impression_file).read_text(encoding="utf-8").strip()
            if args.impression_file
            else (args.impression or "").strip()
        )
        path = write_review_record(
            image,
            model=args.model,
            checklist=args.checklist,
            impression=impression,
            findings=findings,
            summary=args.summary or "",
            out_dir=Path(args.out) if args.out else None,
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        return {"verdict": "fail", "stage": "review-record", "detail": str(exc)}
    return {
        "verdict": "pass",
        "record": str(path),
        "vision_log": _log_vision_review(path, getattr(args, "vrp_json", None)),
    }


def _log_vision_review(advisory_path: Path, vrp_json: str | None) -> str:
    """Mirror the advisory into the VRP v2 vision-review log.

    VRP v2 needs the structured body (facets, claims, lookback, confidence)
    on top of the advisory; without ``--vrp-json`` nothing is logged and the
    Stop hook keeps asking for a wire_record_vision_review.
    """
    from pydantic import ValidationError

    from .records import record_vision_review

    if not vrp_json:
        return (
            "skipped: pass --vrp-json (facets, claims, lookback) or call wire_record_vision_review"
        )
    detail = json.loads(advisory_path.read_text(encoding="utf-8"))["detail"]
    try:
        extra: Any = json.loads(Path(vrp_json).read_text(encoding="utf-8"))
        if not isinstance(extra, dict):
            raise ValueError("--vrp-json must hold a JSON object")
        logged = record_vision_review(
            {
                "image_path": detail["image_path"],
                "model": detail["model"],
                "checklist": detail["checklist"].replace("_", "-"),
                "findings": [
                    {"category": f["category"], "severity": f["severity"], "note": f["note"]}
                    for f in detail["findings"]
                ],
                "impression": detail["impression"],
                **cast(dict[str, Any], extra),
            }
        )
    except (OSError, ValueError, ValidationError) as exc:
        return f"skipped: {exc}"
    return str(logged["path"])


def cmd_record(args: argparse.Namespace) -> dict[str, Any]:
    from pydantic import ValidationError

    from .records import RECORDERS, records_digest, records_search, records_summary

    if args.kind == "status":
        return records_summary()
    if args.kind == "digest":
        return records_digest()
    if args.kind == "search" and not args.json:
        return records_search({})
    try:
        raw: Any = json.loads(Path(args.json).read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("record JSON must be an object")
        if args.kind == "search":
            return records_search(cast(dict[str, Any], raw))
        return RECORDERS[args.kind](cast(dict[str, Any], raw))
    except (OSError, ValueError, ValidationError, json.JSONDecodeError) as exc:
        return {"verdict": "fail", "stage": "record", "detail": str(exc)}


def cmd_ux(args: argparse.Namespace) -> dict[str, Any]:
    from pydantic import ValidationError

    from .liaison import inbox, respond

    if args.action == "inbox":
        return inbox()
    try:
        raw: Any = json.loads(Path(args.json).read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("respond JSON must be an object")
        return respond(cast(dict[str, Any], raw))
    except (OSError, ValueError, ValidationError, json.JSONDecodeError) as exc:
        return {"verdict": "fail", "stage": "ux-respond", "detail": str(exc)}


def cmd_import(args: argparse.Namespace, *, root: Path | None = None) -> dict[str, Any]:
    try:
        contract = _load(args.contract)
    except Exception as exc:
        return {"verdict": "fail", "stage": "load", "detail": str(exc)}
    source_path = Path(args.source)
    try:
        if args.kind == "circuit-json":
            merged = import_connectivity(
                contract, load_connectivity_source(source_path), source_path, root=root
            )
        elif args.kind == "csv":
            merged = import_connectivity(
                contract, load_connectivity_csv(source_path), source_path, root=root
            )
        elif args.kind == "mech-envelope":
            merged = import_envelope(
                contract, load_envelope_source(source_path), source_path, root=root
            )
        else:
            return {"verdict": "fail", "stage": "import", "detail": f"unknown kind {args.kind}"}
    except Exception as exc:
        return {"verdict": "fail", "stage": "import", "detail": str(exc)}
    out = Path(args.out) if args.out else Path(args.contract)
    out.write_text(merged.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return {
        "verdict": "pass",
        "design": merged.name,
        "imported_sources": [s.id for s in merged.imported_sources],
        "out": str(out),
        "impressions": _record_import_read(source_path, args.kind, root),
    }


def _record_import_read(source_path: Path, kind: str, root: Path | None = None) -> dict[str, Any]:
    """Log the sister impressions that came with an import (VRP v2 read receipt).

    Unresolvable refs are reported as unknown; they never fail the import,
    which stays a deterministic merge. The Stop hook then asks for an
    impression that answers each resolved ref.
    """
    from pydantic import ValidationError

    from .records import record_read

    producer = {"circuit-json": "circuit", "mech-envelope": "mech"}.get(kind)
    if producer is None:
        return {"verdict": "unknown", "detail": f"{kind} sources carry no producer impressions"}
    try:
        logged = record_read({"artifact": str(source_path.resolve()), "producer": producer}, root)
    except (OSError, ValueError, ValidationError) as exc:
        return {"verdict": "unknown", "detail": str(exc)}
    record = logged["record"]
    return {
        "verdict": "unknown" if record["unresolved"] else "pass",
        "refs": record["refs"],
        "unresolved": record["unresolved"],
        "read_event_id": record["event_id"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="wire")
    sub = parser.add_subparsers(dest="command", required=True)

    doctor = sub.add_parser("doctor")
    doctor.add_argument(
        "--warn",
        action="store_true",
        help="print the verdict but always exit 0 (advisory mode for hooks)",
    )

    p = sub.add_parser("intake")
    p.add_argument("--contract", required=True)
    p.add_argument("--intake", required=True)

    p = sub.add_parser("author")
    p.add_argument("--contract", required=True)
    p.add_argument("--out", required=True)
    p.add_argument(
        "--png",
        action="store_true",
        help="also write harness-diagram.png via drawio-desktop (for vision review)",
    )
    p.add_argument(
        "--drawio",
        default="",
        metavar="FORMATS",
        help=f"comma-separated drawio -x exports: {','.join(drawio_export_formats())}",
    )
    p.add_argument(
        "--baseline",
        default=None,
        metavar="BASELINE_JSON",
        help="record/compare harness-diagram.png image_sha256 against this JSON",
    )

    p = sub.add_parser("export")
    p.add_argument("--contract", required=True)
    p.add_argument("--out", required=True)
    p.add_argument(
        "--png",
        action="store_true",
        help="also write harness-diagram.png via drawio-desktop (for vision review)",
    )
    p.add_argument(
        "--drawio",
        default="",
        metavar="FORMATS",
        help=f"comma-separated drawio -x exports: {','.join(drawio_export_formats())}",
    )
    p.add_argument(
        "--baseline",
        default=None,
        metavar="BASELINE_JSON",
        help="record/compare harness-diagram.png image_sha256 against this JSON",
    )

    p = sub.add_parser("drawio")
    p.add_argument("--in", dest="input", required=True, help="input file (drawio/vsdx/csv/mermaid)")
    p.add_argument("--out", default=None)
    p.add_argument("--format", default=None)
    p.add_argument("options", nargs=argparse.REMAINDER, help="extra drawio -x flags")
    p.add_argument(
        "--baseline",
        default=None,
        metavar="BASELINE_JSON",
        help="record/compare the emitted image's sha256 against this JSON",
    )

    p = sub.add_parser(
        "drawio-lint",
        help="advisory readability lint for a drawio mxfile (never a gate verdict)",
    )
    p.add_argument("--in", dest="diagram", required=True, help="drawio mxfile to lint")
    p.add_argument("--out", default=None, help="optional report output path")

    p = sub.add_parser("gates")
    p.add_argument("--contract", required=True)
    p.add_argument("--out", default=None)

    p = sub.add_parser("sim-request", help="hand supply loops to simulation-agent (PDN)")
    p.add_argument("--contract", required=True)
    p.add_argument("--out", default=None, help="output directory (default: contract directory)")

    p = sub.add_parser("sim-check", help="check simulation-agent's hash-bound PDN response")
    p.add_argument("--contract", required=True)

    p = sub.add_parser("formboard", help="export the 1:1 formboard layout")
    p.add_argument("--contract", required=True)
    p.add_argument("--out", default=None, help="output directory (default: contract directory)")

    p = sub.add_parser("crimp", help="export the crimp-condition table for production-engineering")
    p.add_argument("--contract", required=True)
    p.add_argument("--out", default=None, help="output directory (default: contract directory)")

    p = sub.add_parser(
        "continuity", help="export the continuity test table for production-engineering"
    )
    p.add_argument("--contract", required=True)
    p.add_argument("--out", default=None, help="output directory (default: contract directory)")

    p = sub.add_parser("import")
    p.add_argument("--contract", required=True)
    p.add_argument("--source", required=True)
    p.add_argument(
        "--from",
        dest="kind",
        required=True,
        choices=["circuit-json", "csv", "mech-envelope"],
    )
    p.add_argument("--out", default=None, help="merged contract path (default: in place)")

    p = sub.add_parser(
        "review-record",
        help="write a validated review-visual-<slug>.advisory.json for an image",
    )
    p.add_argument("--image", required=True, help="the image the review read")
    p.add_argument("--model", required=True, help="reviewer model name")
    p.add_argument(
        "--checklist",
        required=True,
        choices=list(VISUAL_CHECKLISTS),
    )
    p.add_argument("--impression", default=None, help="subjective reading (required)")
    p.add_argument(
        "--impression-file",
        default=None,
        help="text file with the subjective reading (alternative to --impression)",
    )
    p.add_argument(
        "--vrp-json",
        default=None,
        help="JSON object with the VRP v2 body (facets, claims, lookback, confidence, ...)",
    )
    p.add_argument(
        "--findings",
        required=True,
        help="JSON file: list of {category, severity, note, bbox?}",
    )
    p.add_argument("--summary", default=None)
    p.add_argument("--out", default=None, help="output dir (default: image dir)")

    p = sub.add_parser("record", help="append a VibeBB Record Protocol record")
    p.add_argument(
        "kind",
        choices=[
            "decision",
            "impression",
            "vision-review",
            "reconcile",
            "insight",
            "song-receipt",
            "read",
            "status",
            "digest",
            "search",
        ],
    )
    p.add_argument("--json", default=None, help="JSON object file with the record fields")

    p = sub.add_parser("ux", help="SLP v2 liaison with UX-creator (inbox, respond)")
    p.add_argument("action", choices=["inbox", "respond"])
    p.add_argument("--json", default=None, help="respond input JSON (request, status, ...)")

    args = parser.parse_args(argv)
    if args.command == "ux" and args.action == "respond" and not args.json:
        parser.error("ux respond requires --json")
    readers = {"status", "digest", "search"}
    if args.command == "record" and args.kind not in readers and not args.json:
        parser.error(f"record {args.kind} requires --json")
    if args.command == "doctor":
        return _emit_doctor(args)
    handlers = {
        "intake": cmd_intake,
        "author": cmd_author,
        "export": cmd_export,
        "drawio": cmd_drawio,
        "drawio-lint": cmd_drawio_lint,
        "gates": cmd_gates,
        "sim-request": cmd_sim_request,
        "sim-check": cmd_sim_check,
        "formboard": cmd_formboard,
        "crimp": cmd_crimp,
        "continuity": cmd_continuity,
        "import": cmd_import,
        "review-record": cmd_review_record,
        "record": cmd_record,
        "ux": cmd_ux,
    }
    return _emit(handlers[args.command](args))


if __name__ == "__main__":
    sys.exit(main())
