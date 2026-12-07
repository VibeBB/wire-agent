"""Plugin asset consistency checks for plugins/wire."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[1] / "plugins" / "wire"
REQUIRED_FRONTMATTER = ("name:", "description:")


def test_plugin_manifest() -> None:
    data = json.loads((PLUGIN_ROOT / ".plugin" / "plugin.json").read_text(encoding="utf-8"))
    assert data["name"] == "wire"
    assert data["license"] == "BSD-3-Clause"
    assert data["version"]


def test_mcp_config() -> None:
    data = json.loads((PLUGIN_ROOT / ".mcp.json").read_text(encoding="utf-8"))
    wire = data["mcpServers"]["wire"]
    assert wire["command"] == "sh"
    joined = " ".join(wire["args"])
    assert "wire_launcher.py" in joined
    assert "mcp_server" in joined


def test_hooks_config() -> None:
    data = json.loads((PLUGIN_ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))
    assert set(data) >= {"session_start", "pre_tool_use", "stop"}
    for groups in data.values():
        for group in groups:
            for hook in group["hooks"]:
                assert hook["type"] == "command"
                assert hook["command"]


def test_skill_frontmatter() -> None:
    skills = sorted((PLUGIN_ROOT / "skills").glob("*/SKILL.md"))
    assert {s.parent.name for s in skills} == {
        "wire-workflow",
        "wire-contract",
        "wire-gates",
        "wire-connectivity",
        "wire-contract-rules",
        "wire-out-rules",
    }
    for skill in skills:
        head = skill.read_text(encoding="utf-8")[:600]
        for marker in REQUIRED_FRONTMATTER:
            assert marker in head, f"{skill.name} missing {marker}"


def test_contract_rule_is_path_triggered() -> None:
    head = (PLUGIN_ROOT / "skills" / "wire-contract-rules" / "SKILL.md").read_text(
        encoding="utf-8"
    )[:600]
    assert "paths:" in head
    assert "triggers:" not in head


def test_contract_skill_reference_asset() -> None:
    reference = PLUGIN_ROOT / "skills" / "wire-contract" / "references" / "example-contract.json"
    assert reference.is_file()
    data = json.loads(reference.read_text(encoding="utf-8"))
    assert data["schema_version"] == 1


def test_agent_definitions() -> None:
    agents = {a.stem for a in (PLUGIN_ROOT / "agents").glob("*.md")}
    assert agents == {"wire-brief", "wire-design", "wire-review", "wire-blind-review"}


def test_commands() -> None:
    commands = {c.stem for c in (PLUGIN_ROOT / "commands").glob("*.md")}
    assert commands >= {"design", "doctor", "gates", "export"}


def _hook_env() -> dict[str, str]:
    env = dict(os.environ)
    env["WIRE_PLUGIN_ROOT"] = str(PLUGIN_ROOT)
    return env


def test_protect_generated_blocks_artifact(tmp_path: Path) -> None:
    script = PLUGIN_ROOT / "hooks" / "scripts" / "protect_generated.py"
    payload = json.dumps(
        {
            "tool_name": "file_editor",
            "tool_input": {"command": "write", "path": str(tmp_path / "wire-list.csv")},
        }
    )
    proc = subprocess.run(
        [sys.executable, str(script)],
        input=payload,
        capture_output=True,
        text=True,
        env=_hook_env(),
        check=False,
    )
    assert proc.returncode == 2


def test_protect_generated_blocks_drawio(tmp_path: Path) -> None:
    script = PLUGIN_ROOT / "hooks" / "scripts" / "protect_generated.py"
    payload = json.dumps(
        {
            "tool_name": "file_editor",
            "tool_input": {
                "command": "write",
                "path": str(tmp_path / "harness-diagram.drawio.svg"),
            },
        }
    )
    proc = subprocess.run(
        [sys.executable, str(script)],
        input=payload,
        capture_output=True,
        text=True,
        env=_hook_env(),
        check=False,
    )
    assert proc.returncode == 2


def test_protect_generated_blocks_png(tmp_path: Path) -> None:
    script = PLUGIN_ROOT / "hooks" / "scripts" / "protect_generated.py"
    payload = json.dumps(
        {
            "tool_name": "file_editor",
            "tool_input": {
                "command": "write",
                "path": str(tmp_path / "harness-diagram.png"),
            },
        }
    )
    proc = subprocess.run(
        [sys.executable, str(script)],
        input=payload,
        capture_output=True,
        text=True,
        env=_hook_env(),
        check=False,
    )
    assert proc.returncode == 2


def test_protect_generated_allows_readonly(tmp_path: Path) -> None:
    script = PLUGIN_ROOT / "hooks" / "scripts" / "protect_generated.py"
    payload = json.dumps(
        {
            "tool_name": "terminal",
            "tool_input": {"command": f"grep foo {tmp_path}/wire-list.csv"},
        }
    )
    proc = subprocess.run(
        [sys.executable, str(script)],
        input=payload,
        capture_output=True,
        text=True,
        env=_hook_env(),
        check=False,
    )
    assert proc.returncode == 0


def test_protect_generated_allows_contract(tmp_path: Path) -> None:
    script = PLUGIN_ROOT / "hooks" / "scripts" / "protect_generated.py"
    payload = json.dumps(
        {
            "tool_name": "file_editor",
            "tool_input": {
                "command": "write",
                "path": str(tmp_path / "d.contract.json"),
            },
        }
    )
    proc = subprocess.run(
        [sys.executable, str(script)],
        input=payload,
        capture_output=True,
        text=True,
        env=_hook_env(),
        check=False,
    )
    assert proc.returncode == 0


def test_report_design_status_no_output(tmp_path: Path) -> None:
    script = PLUGIN_ROOT / "hooks" / "scripts" / "report_design_status.py"
    proc = subprocess.run(
        [sys.executable, str(script)],
        input="{}",
        capture_output=True,
        text=True,
        cwd=tmp_path,
        env=_hook_env(),
        check=False,
    )
    assert proc.returncode == 0


def test_report_design_status_reads_report(tmp_path: Path) -> None:
    script = PLUGIN_ROOT / "hooks" / "scripts" / "report_design_status.py"
    report = {
        "schema_version": 1,
        "verdict": "pass",
        "checks": [{"id": "x", "status": "pass", "subject": "s"}],
        "summary": {"pass": 1, "fail": 0, "unknown": 0},
    }
    (tmp_path / "design-report.json").write_text(json.dumps(report), encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, str(script)],
        input="{}",
        capture_output=True,
        text=True,
        cwd=tmp_path,
        env=_hook_env(),
        check=False,
    )
    assert proc.returncode == 0
    assert "pass" in proc.stdout.lower() or "design" in proc.stdout.lower()


def test_ensure_llm_profiles_provisions(tmp_path: Path) -> None:
    """The session_start hook clones active_profile into vibebb-* slots."""
    script = PLUGIN_ROOT / "hooks" / "scripts" / "ensure_llm_profiles.py"
    assert script.is_file()
    home = tmp_path / "home"
    profiles = home / ".openhands" / "profiles"
    profiles.mkdir(parents=True)
    (home / ".openhands" / "settings.json").write_text(
        json.dumps({"active_profile": "test-model"}), encoding="utf-8"
    )
    template = {"schema_version": 1, "model": "test-model", "auth_type": "api_key"}
    (profiles / "test-model.json").write_text(json.dumps(template), encoding="utf-8")
    env = _hook_env()
    env["HOME"] = str(home)
    proc = subprocess.run(
        [sys.executable, str(script)],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert proc.returncode == 0
    out = json.loads(proc.stdout)
    assert out["missing"] == []
    assert (
        json.loads((profiles / "vibebb-author.json").read_text(encoding="utf-8"))["model"]
        == "test-model"
    )
    assert (
        json.loads((profiles / "vibebb-review.json").read_text(encoding="utf-8"))["model"]
        == "test-model"
    )
    # Idempotent: a second run provisions nothing and still reports ok.
    proc2 = subprocess.run(
        [sys.executable, str(script)],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    sdk_probe = subprocess.run(
        [sys.executable, "-c", "from openhands.sdk.llm import LLM"],
        capture_output=True,
        env=env,
        check=False,
    )
    if sdk_probe.returncode == 0:
        expected_findings = [
            "vibebb-review is not vision-capable (unsupported); rendered-image "
            "review is text-only — point ~/.openhands/profiles/vibebb-review.json "
            "at a vision-capable model"
        ]
    else:
        expected_findings = [
            "vibebb-review vision capability unverified "
            "(SDK not importable in the hook environment)"
        ]
    assert json.loads(proc2.stdout)["findings"] == expected_findings


def test_ensure_llm_profiles_tolerates_missing_settings(tmp_path: Path) -> None:
    script = PLUGIN_ROOT / "hooks" / "scripts" / "ensure_llm_profiles.py"
    env = _hook_env()
    env["HOME"] = str(tmp_path / "nohome")
    proc = subprocess.run(
        [sys.executable, str(script)],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert proc.returncode == 0
    assert json.loads(proc.stdout)["missing"] == ["vibebb-author", "vibebb-review", "oracle"]


def test_launcher_resolves() -> None:
    launcher = PLUGIN_ROOT / "scripts" / "wire_launcher.py"
    env = _hook_env()
    env["WIRE_SRC"] = str(PLUGIN_ROOT.parent.parent / "src")
    env["WIRE_DEVELOPMENT_CHECKOUT"] = "1"
    proc = subprocess.run(
        [sys.executable, str(launcher), "doctor", "--warn"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["verdict"] in {"pass", "fail"}


def _safety_rail_rc(command: str) -> int:
    script = PLUGIN_ROOT / "hooks" / "scripts" / "safety_rail.py"
    payload = json.dumps({"tool_name": "terminal", "tool_input": {"command": command}})
    proc = subprocess.run(
        [sys.executable, str(script)],
        input=payload,
        capture_output=True,
        text=True,
        env=_hook_env(),
        check=False,
    )
    return proc.returncode


def test_safety_rail_denies_denylist() -> None:
    for command in (
        "rm -rf /",
        "rm -fr ~",
        "dd if=x of=/dev/sda",
        "mkfs.ext4 /dev/sda1",
        "shutdown now",
        "git push origin main",
        "git push --force origin feat",
        "git reset --hard",
        "git clean -fd",
        "git checkout -- src/wire/gates.py",
        "git stash drop",
        "git add .",
        "git add -A",
        "git add --all",
        "git commit --amend",
        "git commit --no-verify",
    ):
        assert _safety_rail_rc(command) == 2, command


def test_safety_rail_allows_normal_commands() -> None:
    for command in (
        "rm -rf out/artifacts",
        "git push --force-with-lease origin feat",
        "git push origin feat",
        "git add src/wire/gates.py docs",
        "git commit -m message",
        "python -m wire gates",
        "echo hi > out.txt",
        "find . -name '*.svg'",
    ):
        assert _safety_rail_rc(command) == 0, command
