"""MCP tool metadata checks."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

import mcp.types
import pytest

import wire.mcp_server as mcp_server
from helpers import EXAMPLE_CONTRACT
from wire.mcp_server import call_tool, dispatch_tool, image_content, tool_specs

DRAWIO_PRESENT = shutil.which("drawio") is not None and shutil.which("xvfb-run") is not None

EXPECTED = {
    "wire_doctor": False,
    "wire_standards": False,
    "wire_validate_contract": False,
    "wire_intake": False,
    "wire_author": True,
    "wire_gates": False,
    "wire_sim_pdn_request": True,
    "wire_sim_pdn_check": False,
    "wire_formboard_export": True,
    "wire_crimp_export": True,
    "wire_continuity_export": True,
    "wire_import": True,
    "wire_drawio": True,
    "wire_drawio_lint": True,
    "wire_record_decision": True,
    "wire_record_impression": True,
    "wire_record_vision_review": True,
    "wire_record_reconcile": True,
    "wire_record_insight": True,
    "wire_record_song_receipt": True,
    "wire_record_read": True,
    "wire_records_status": False,
    "wire_records_digest": False,
    "wire_records_search": False,
    "wire_ux_inbox": False,
    "wire_ux_respond": True,
    "wire_view_image": False,
}


def test_tool_annotations() -> None:
    tools: list[mcp.types.Tool] = tool_specs()
    assert {tool.name for tool in tools} == set(EXPECTED)
    for tool in tools:
        annotations = tool.annotations
        assert annotations is not None
        assert annotations.title
        assert annotations.read_only_hint is (not EXPECTED[tool.name])
        assert annotations.destructive_hint is EXPECTED[tool.name]
        assert annotations.idempotent_hint is True
        assert annotations.open_world_hint is False
        if EXPECTED[tool.name] or tool.name == "wire_gates":
            assert "workspace" in tool.input_schema["required"]


def _call(name: str, args: dict[str, Any]) -> list[mcp.types.ContentBlock]:
    return asyncio.run(dispatch_tool(name, args))


def _call_result(name: str, args: dict[str, Any]) -> mcp.types.CallToolResult:
    async def invoke() -> mcp.types.CallToolResult:
        result = await call_tool(None, mcp.types.CallToolRequestParams(name=name, arguments=args))
        assert isinstance(result, mcp.types.CallToolResult)
        return result

    return asyncio.run(invoke())


def _payload(result: mcp.types.CallToolResult) -> dict[str, Any]:
    assert isinstance(result.content[0], mcp.types.TextContent)
    return json.loads(result.content[0].text)


def test_image_content_rejects_non_image(tmp_path: Path) -> None:
    assert image_content(tmp_path / "missing.png") is None
    svg = tmp_path / "diagram.svg"
    svg.write_bytes(b"<svg/>")
    assert image_content(svg) is None


def test_image_content_attaches_png(tmp_path: Path) -> None:
    png = tmp_path / "x.png"
    data = b"\x89PNG-fake"
    png.write_bytes(data)
    block = image_content(png)
    assert isinstance(block, mcp.types.ImageContent)
    assert block.mime_type == "image/png"
    assert base64.b64decode(block.data) == data


@pytest.mark.parametrize("other_source", [False, True])
def test_wire_import_and_gates_use_selected_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, other_source: bool
) -> None:
    monkeypatch.setenv("OPENHANDS_PROJECT_DIR", str(tmp_path))
    selected = tmp_path / "selected"
    selected.mkdir()
    shutil.copyfile(EXAMPLE_CONTRACT, selected / "example.contract.json")
    source = selected / "board.connectivity.json"
    source.write_text(
        json.dumps({"schema_version": 1, "system": "circuit", "connectors": [], "nets": []}),
        encoding="utf-8",
    )
    contract_path = selected / "example.contract.json"
    contract = json.loads(contract_path.read_text(encoding="utf-8"))
    existing = source
    if other_source:
        existing = selected / "selected" / source.name
        existing.parent.mkdir()
        existing.write_text(source.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    contract["imported_sources"] = [
        {
            "id": "I1",
            "system": "circuit",
            "ref": f"selected/{source.name}",
            "sha256": hashlib.sha256(existing.read_bytes()).hexdigest(),
        }
    ]
    contract_path.write_text(json.dumps(contract), encoding="utf-8")
    blocks = _call(
        "wire_import",
        {
            "workspace": str(selected),
            "contract_path": "example.contract.json",
            "source_path": source.name,
            "kind": "circuit-json",
        },
    )
    imported = json.loads(next(b.text for b in blocks if isinstance(b, mcp.types.TextContent)))
    assert imported["verdict"] == "pass", imported
    sources = imported["merged_contract"]["imported_sources"]
    assert [(item["id"], item["ref"]) for item in sources] == (
        [("I1", f"selected/{source.name}"), ("I2", source.name)]
        if other_source
        else [("I1", source.name)]
    )
    assert (selected / "observations/wire/reads.jsonl").is_file()
    assert not (tmp_path / "observations").exists()
    blocks = _call(
        "wire_gates",
        {"workspace": str(selected), "contract_path": Path(imported["out_path"]).name},
    )
    gates = json.loads(next(b.text for b in blocks if isinstance(b, mcp.types.TextContent)))
    assert "checks" in gates, gates
    freshness = [check for check in gates["checks"] if check["id"] == "import_freshness"]
    assert freshness and all(check["status"] == "pass" for check in freshness)


def test_wire_default_export_checks_only_its_destinations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENHANDS_PROJECT_DIR", str(tmp_path))
    contract = tmp_path / "example.contract.json"
    shutil.copyfile(EXAMPLE_CONTRACT, contract)
    (tmp_path / "unrelated-link").symlink_to(tmp_path / "unused")
    args = {"workspace": str(tmp_path), "contract_path": contract.name}
    assert not _call_result("wire_formboard_export", args).is_error
    artifact = next(tmp_path.glob("*.wire-formboard.json"))
    sidecar = artifact.with_suffix(".provenance.json")
    sidecar.unlink()
    sidecar.symlink_to(tmp_path / "unused")
    assert _call_result("wire_formboard_export", args).is_error
    assert not (tmp_path / "unused").exists()


def test_wire_sister_export_rejects_symlinked_decision_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENHANDS_PROJECT_DIR", str(tmp_path))
    selected = tmp_path / "workspace"
    selected.mkdir()
    contract = selected / "example.contract.json"
    shutil.copyfile(EXAMPLE_CONTRACT, contract)
    records = selected / "observations/wire"
    records.mkdir(parents=True)
    outside_log = tmp_path / "decisions.jsonl"
    outside_log.write_text("", encoding="utf-8")
    (records / "decisions.jsonl").symlink_to(outside_log)
    response = _call_result(
        "wire_formboard_export", {"workspace": str(selected), "contract_path": contract.name}
    )
    assert response.is_error
    assert "symlink" in _payload(response)["detail"]
    assert not list(selected.glob("*.wire-formboard.json"))


def test_wire_author_attaches_png(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    if not DRAWIO_PRESENT:
        pytest.skip("drawio-desktop/xvfb not installed")
    shutil.copyfile(EXAMPLE_CONTRACT, tmp_path / "example.contract.json")
    monkeypatch.setenv("OPENHANDS_PROJECT_DIR", str(tmp_path))
    blocks = _call(
        "wire_author",
        {
            "workspace": str(tmp_path),
            "contract_path": "example.contract.json",
            "out_dir": "out",
            "png": True,
        },
    )
    kinds = [type(block) for block in blocks]
    assert mcp.types.ImageContent in kinds
    assert issubclass(kinds[0], mcp.types.TextContent)


def test_wire_author_baseline_records_and_matches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if not DRAWIO_PRESENT:
        pytest.skip("drawio-desktop/xvfb not installed")
    shutil.copyfile(EXAMPLE_CONTRACT, tmp_path / "example.contract.json")
    monkeypatch.setenv("OPENHANDS_PROJECT_DIR", str(tmp_path))
    baseline = tmp_path / "baseline.json"
    args = {
        "workspace": str(tmp_path),
        "contract_path": "example.contract.json",
        "out_dir": "out",
        "png": True,
        "baseline_path": "baseline.json",
    }
    text = next(b for b in _call("wire_author", args) if isinstance(b, mcp.types.TextContent))
    payload = json.loads(text.text)
    assert payload["baseline"] == "recorded"
    assert baseline.is_file()

    text = next(b for b in _call("wire_author", args) if isinstance(b, mcp.types.TextContent))
    payload = json.loads(text.text)
    assert payload["baseline"] == "match"


def test_unknown_tool_returns_error_result() -> None:
    result = _call_result("wire_missing", {})
    assert result.is_error is True
    assert _payload(result) == {
        "verdict": "fail",
        "detail": "wire_missing error: unknown tool wire_missing",
    }


def test_raised_handler_returns_error_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def broken_dispatch(
        _name: str, _arguments: dict[str, Any]
    ) -> list[mcp.types.ContentBlock]:
        raise RuntimeError("handler failed")

    monkeypatch.setattr(mcp_server, "dispatch_tool", broken_dispatch)
    result = _call_result("wire_broken", {})
    assert result.is_error is True
    assert _payload(result) == {
        "verdict": "fail",
        "detail": "wire_broken error: handler failed",
    }


def test_validation_failure_is_not_a_transport_error() -> None:
    result = _call_result("wire_validate_contract", {"contract": {}})
    assert result.is_error is False
    assert _payload(result)["verdict"] == "fail"


def test_mcp_rejects_path_outside_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENHANDS_PROJECT_DIR", str(tmp_path))
    result = _call_result(
        "wire_intake",
        {"contract_path": "../outside.contract.json", "intake_path": "intake.json"},
    )
    assert result.is_error is True
    assert "path is outside the workspace" in _payload(result)["detail"]


def test_mcp_accepts_relative_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENHANDS_PROJECT_DIR", str(tmp_path))
    captured: dict[str, str] = {}

    def capture_intake(arguments: Any) -> dict[str, str]:
        captured["contract"] = arguments.contract
        captured["intake"] = arguments.intake
        return {"verdict": "unknown"}

    monkeypatch.setattr("wire.cli.cmd_intake", capture_intake)
    result = _call_result(
        "wire_intake",
        {"contract_path": "fixtures/contract.json", "intake_path": "intake.json"},
    )
    assert result.is_error is False
    assert captured == {
        "contract": str(tmp_path / "fixtures" / "contract.json"),
        "intake": str(tmp_path / "intake.json"),
    }


def test_wire_view_image_returns_inline_image(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENHANDS_PROJECT_DIR", str(tmp_path))
    (tmp_path / "photo.jpg").write_bytes(b"\xff\xd8fake")
    blocks = _call("wire_view_image", {"image_path": "photo.jpg"})
    assert isinstance(blocks[1], mcp.types.ImageContent)
    assert blocks[1].mime_type == "image/jpeg"
    result = _call_result("wire_view_image", {"image_path": "notes.txt"})
    assert result.is_error


def test_wire_ux_inbox_over_mcp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENHANDS_PROJECT_DIR", str(tmp_path))
    selected = tmp_path / "selected"
    selected.mkdir()
    assert _call_result("wire_ux_inbox", {}).is_error
    assert _call_result("wire_ux_inbox", {"workspace": str(tmp_path.parent)}).is_error
    payload = _payload(_call_result("wire_ux_inbox", {"workspace": str(selected)}))
    assert payload["requests"] == []


def test_vrp_v2_read_tools_over_mcp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENHANDS_PROJECT_DIR", str(tmp_path))
    workspace = {"workspace": str(tmp_path)}
    status = _payload(_call_result("wire_records_status", workspace))
    assert "verdict" in status
    digest = _payload(_call_result("wire_records_digest", workspace))
    assert "systems" in digest
    search = _payload(_call_result("wire_records_search", {**workspace, "query": "W1"}))
    assert search["results"] == []
    bad = _call_result("wire_record_insight", {**workspace, "insight": {}})
    assert bad.is_error


def test_vrp_v2_tools_are_listed() -> None:
    names = {spec.name for spec in tool_specs()}
    assert {
        "wire_record_reconcile",
        "wire_record_insight",
        "wire_record_song_receipt",
        "wire_record_read",
        "wire_records_digest",
        "wire_records_search",
    } <= names


def test_drawio_lint_writes_only_in_selected_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENHANDS_PROJECT_DIR", str(tmp_path))
    workspace = tmp_path / "selected"
    workspace.mkdir()
    (workspace / "input.drawio").write_text("<mxfile/>", encoding="utf-8")
    args = {"diagram_path": "input.drawio", "output_path": "report.json"}
    assert _call_result("wire_drawio_lint", args).is_error
    scoped = {**args, "workspace": str(workspace)}
    assert _call_result("wire_drawio_lint", {**scoped, "output_path": "../report.json"}).is_error
    assert not _call_result("wire_drawio_lint", scoped).is_error
    assert (workspace / "report.json").is_file()
    assert not (tmp_path / "report.json").exists()


def test_drawio_rejects_external_output_in_raw_options(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENHANDS_PROJECT_DIR", str(tmp_path))
    for flag in ("-o", "--output", "--output=../export.png"):
        result = _call_result(
            "wire_drawio",
            {"workspace": str(tmp_path), "input_path": "input.drawio", "options": [flag]},
        )
        assert result.is_error
        assert "unsupported wire_drawio option" in _payload(result)["detail"]
