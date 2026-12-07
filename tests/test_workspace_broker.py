from __future__ import annotations

import importlib
import io
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest


@pytest.mark.parametrize(
    "selection",
    [
        "valid",
        "development_source",
        "checkout_source",
        "managed",
        "custom",
        "unregistered_managed",
        "other_state",
        "other",
        "missing",
        "invalid_type",
        "root",
        "home",
        "parent",
        "registry_parent",
        "configured_parent",
        "malformed",
        "symlink",
        "traversal",
        "unreadable",
    ],
)
def test_mcp_workspace_binding(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    selection: str,
) -> None:
    scripts = Path(__file__).resolve().parents[1] / "plugins/wire/scripts"
    monkeypatch.setattr(sys, "path", [str(scripts), *sys.path])
    module: ModuleType = importlib.import_module("wire_launcher")
    development = selection in {"development_source", "checkout_source"}

    def _development_checkout(_root: Path) -> bool:
        return development

    monkeypatch.setattr(module, "_development_checkout", _development_checkout)
    checkout = tmp_path / "checkout"
    if selection == "checkout_source":
        plugin = checkout / "plugins/wire"
        manifest = plugin / ".plugin/plugin.json"
        manifest.parent.mkdir(parents=True)
        manifest.write_text('{"version": "1.3.1"}', encoding="utf-8")
        monkeypatch.setattr(module, "__file__", str(plugin / "scripts/wire_launcher.py"))
        monkeypatch.delenv("WIRE_SRC", raising=False)
        cached_package = tmp_path / "home/.openhands/cache/extensions/wire-agent-old/src/wire"
        cached_package.mkdir(parents=True)
        (cached_package / "__init__.py").touch()
        source = checkout / "src"
    else:
        source = tmp_path / "override-src"
        monkeypatch.setenv("WIRE_SRC", str(source))
    package = source / "wire"
    package.mkdir(parents=True)
    (package / "__init__.py").touch()
    home = tmp_path / "home"
    workspace_parent = tmp_path / "projects"
    project = workspace_parent / "chosen workspace"
    other = workspace_parent / "other"
    state = tmp_path / "canvas-state" if selection == "custom" else home / ".openhands"
    registry_parent = state / "agent-canvas/workspaces"
    managed = registry_parent / "managed"
    unregistered_managed = registry_parent / "unregistered"
    other_state = home / ".openhands/plugins"
    for directory in (managed, unregistered_managed, other_state):
        directory.mkdir(parents=True)
    configured_parent = tmp_path / "configured-parent"
    for directory in (project, other, configured_parent):
        directory.mkdir(parents=True)
    alias = workspace_parent / "alias"
    alias.symlink_to(project, target_is_directory=True)
    registry = state / "workspaces.json"
    if selection != "unreadable":
        registry.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "workspaceParents": (
                        {"path": str(configured_parent)}
                        if selection == "malformed"
                        else [{"path": str(configured_parent)}]
                    ),
                    "workspaces": [
                        {"path": str(item)}
                        for item in (
                            project,
                            managed,
                            other_state,
                            home,
                            workspace_parent,
                            registry_parent,
                            configured_parent,
                            alias,
                            Path("/"),
                        )
                    ],
                }
            ),
            encoding="utf-8",
        )
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("OH_PERSISTENCE_DIR", raising=False)
    if selection == "custom":
        monkeypatch.setenv("OH_PERSISTENCE_DIR", str(state))
    monkeypatch.setenv("OPENHANDS_PROJECT_DIR", str(registry_parent))
    monkeypatch.chdir(registry_parent)
    choices: dict[str, object] = {
        "valid": str(project),
        "development_source": str(project),
        "checkout_source": str(project),
        "custom": str(managed),
        "managed": str(managed),
        "unregistered_managed": str(unregistered_managed),
        "other_state": str(other_state),
        "other": str(other),
        "invalid_type": 1,
        "root": "/",
        "home": str(home),
        "parent": str(workspace_parent),
        "registry_parent": str(registry_parent),
        "configured_parent": str(configured_parent),
        "malformed": str(project),
        "symlink": str(alias),
        "traversal": f"{project}/../{project.name}",
        "unreadable": str(project),
    }
    args = {} if selection == "missing" else {"workspace": choices[selection]}
    request = {
        "jsonrpc": "2.0",
        "id": 7,
        "method": "tools/call",
        "params": {"name": "probe", "arguments": args},
    }
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(request) + "\n"))
    monkeypatch.setattr(sys, "argv", ["wire_launcher.py", "mcp_server"])
    launched: list[list[str]] = []
    pin: dict[str, object] = {"ref": "tools:test", "release_verified": not development}

    def image(_root: Path, *, prefer_checkout: bool) -> tuple[str, Path | None]:
        return str(pin["ref"]), (
            module.resolve_source(_root, prefer_checkout=prefer_checkout) if development else None
        )

    def user(*_args: object) -> str:
        return "1000:1000"

    monkeypatch.setattr(module, "_ensure_image", image)
    monkeypatch.setattr(module, "_container_user", user)

    def run(command: list[str], message: dict[str, object]) -> dict[str, object]:
        launched.append(command)
        assert message["method"] == "tools/call"
        return {"content": []}

    monkeypatch.setattr(module.workspace_broker, "run_worker", run)
    assert module.main() == 0
    result = json.loads(capsys.readouterr().out)["result"]
    if selection in {"valid", "managed", "custom", "development_source", "checkout_source"}:
        project = managed if selection in {"managed", "custom"} else project
        assert result == {"content": []}
        [command] = launched
        assert command.count("--mount") == 1
        if development:
            container_source = module._CONTAINER_SRC
            assert command.count("-v") == 1
            assert command[command.index("-v") + 1] == f"{source}:{container_source}:ro"
            assert f"PYTHONPATH={container_source}" in command
        else:
            assert "-v" not in command
        assert (
            command[command.index("--mount") + 1] == f"type=bind,source={project},target={project}"
        )
        assert command[command.index("-w") + 1] == str(project)
        assert [item for item in command if item.startswith("OPENHANDS_PROJECT_DIR=")] == [
            f"OPENHANDS_PROJECT_DIR={project}"
        ]
        assert "wire.mcp_server" in command
    else:
        assert not launched
        assert result["isError"] is True
        assert result["structuredContent"]["error_type"] == "WorkspaceError"
