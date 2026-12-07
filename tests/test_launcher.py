"""wire_launcher.py behavior checks (no docker required — argv/lock only)."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import subprocess
import sys
from email.message import Message
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any
from urllib.error import HTTPError

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parents[1] / "plugins" / "wire"
LAUNCHER = PLUGIN_ROOT / "scripts" / "wire_launcher.py"


def _development_checkout(_root: Path) -> bool:
    return True


def _installed_copy(_root: Path) -> bool:
    return False


def _load_launcher() -> ModuleType:
    spec = importlib.util.spec_from_file_location("wire_launcher_test", LAUNCHER)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_plugin_image_pin_ships_with_plugin() -> None:
    pin = PLUGIN_ROOT / "skills" / "wire-workflow" / "tools-image.json"
    assert pin.is_file()
    data = json.loads(pin.read_text(encoding="utf-8"))
    assert data["image"].endswith("/wire-tools")
    assert data["digest"].startswith("sha256:")
    assert data["tag"]
    assert data["published_at"]
    assert data["tools"]["python"]


def test_plugin_image_pin_matches_docker_lock() -> None:
    pin = PLUGIN_ROOT / "skills" / "wire-workflow" / "tools-image.json"
    lock = Path(__file__).resolve().parents[1] / "docker" / "image-digests.json"
    if not lock.is_file():
        pytest.skip("docker/image-digests.json not in checkout")
    pinned = json.loads(pin.read_text(encoding="utf-8"))
    locked = json.loads(lock.read_text(encoding="utf-8"))["wire_tools"]
    assert pinned["image"] == locked["image"]
    assert pinned["digest"] == locked["digest"]


@pytest.mark.parametrize("failure", ["missing", "invalid", "bundle", "no_opt_in"])
def test_installed_branch_only_falls_back_on_missing_manifest(
    monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    module = _load_launcher()

    def which(_name: str) -> str:
        return "/usr/bin/gh"

    monkeypatch.setattr(module, "_development_checkout", _installed_copy)
    monkeypatch.setattr(module, "_docker", lambda: "docker")
    monkeypatch.delenv("WIRE_TOOLS_IMAGE", raising=False)
    monkeypatch.setenv("WIRE_DEVELOPMENT_CHECKOUT", "0" if failure == "no_opt_in" else "1")
    monkeypatch.setenv("WIRE_VERIFY_ATTESTATION", "off")
    seen: list[str] = []

    def download(_tag: str, asset: str) -> bytes:
        if failure == "invalid":
            return b"{}"
        if failure == "bundle" and asset == module.wire_release_image.MANIFEST:
            return json.dumps(
                {
                    "tag": "v1.3.1",
                    "image": module.wire_release_image.IMAGE,
                    "digest": "sha256:" + "a" * 64,
                    "commit": "a" * 40,
                }
            ).encode()
        raise HTTPError("https://example.test", 404, "missing", Message(), None)

    def verify(pin: dict[str, Any], *, override: bool, required: bool = False) -> None:
        assert not override and required and pin["digest"]
        seen.append("verify")

    def inspect(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        seen.append("inspect")
        return subprocess.CompletedProcess(command, 0)

    def branch_source(root: Path) -> Path:
        return root.parents[1] / "src"

    monkeypatch.setattr(module.shutil, "which", which)
    monkeypatch.setattr(module.wire_release_image, "_download", download)
    monkeypatch.setattr(module, "_verify_attestation", verify)
    monkeypatch.setattr(module, "_installed_branch_source", branch_source)
    monkeypatch.setattr(module.subprocess, "run", inspect)
    if failure == "missing":
        image, source = module._ensure_image(PLUGIN_ROOT)
        assert image.startswith("ghcr.io/vibebb/wire-tools@sha256:")
        assert source == PLUGIN_ROOT.parents[1] / "src"
        assert seen == ["verify", "inspect"]
    else:
        with pytest.raises(RuntimeError, match="cannot verify the signed Wire release pin"):
            module._ensure_image(PLUGIN_ROOT)
        assert seen == []


@pytest.mark.parametrize(
    "state",
    [
        "missing",
        "trusted",
        "writable",
        "symlink",
        "unowned",
        "workspace",
        "etc_symlink",
        "etc_target_writable",
        "config_symlink",
    ],
)
def test_mcp_development_marker(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, state: str
) -> None:
    launcher = _load_launcher()
    tmp_path = tmp_path.resolve()
    etc = tmp_path / "etc"
    physical_etc = etc
    if state.startswith("etc_"):
        physical_etc = tmp_path / "private/etc"
        physical_etc.mkdir(parents=True)
        etc.symlink_to(physical_etc, target_is_directory=True)
    marker = physical_etc / "vibebb/wire-development-checkout"
    if state == "config_symlink":
        target_dir = tmp_path / "other-config"
        target_dir.mkdir()
        physical_etc.mkdir()
        marker.parent.symlink_to(target_dir, target_is_directory=True)
    else:
        marker.parent.mkdir(parents=True)
    if state == "symlink":
        target = tmp_path / "target"
        target.touch()
        marker.symlink_to(target)
    elif state != "missing":
        marker.touch()
        if state == "writable":
            marker.chmod(0o666)
    lstat = Path.lstat

    def trusted_owner(path: Path) -> SimpleNamespace:
        mode = lstat(path).st_mode if tmp_path in path.parents else 0o40755
        if path == physical_etc and state == "etc_target_writable":
            mode |= 0o002
        return SimpleNamespace(st_mode=mode, st_uid=int(path == marker and state == "unowned"))

    def registered(value: str) -> Path:
        if state == "workspace" and value == str(marker.parent):
            return marker.parent
        raise launcher.workspace_broker.WorkspaceError("not registered")

    monkeypatch.setattr(Path, "lstat", trusted_owner)
    monkeypatch.setattr(launcher, "_MCP_DEVELOPMENT_MARKER", etc / marker.relative_to(physical_etc))
    monkeypatch.setattr(launcher.workspace_broker, "registered_workspace", registered)
    assert launcher._mcp_development_enabled() is (state in {"trusted", "etc_symlink"})


@pytest.mark.parametrize("case", ["marker", "env_only", "wrong_source", "bad_attestation"])
def test_installed_mcp_branch_opt_in_keeps_verification(
    monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    launcher = _load_launcher()
    source = PLUGIN_ROOT.parents[1] / "src"
    seen: list[str] = []

    def missing_release(_path: Path) -> None:
        raise launcher.wire_release_image.ReleaseManifestUnavailable("no release")

    def resolve_branch(_path: Path) -> Path | None:
        seen.append("ref")
        return None if case == "wrong_source" else source

    def verify(pin: dict[str, Any], *, override: bool, required: bool) -> None:
        assert pin["digest"].startswith("sha256:")
        assert required and not override
        seen.append("verify")
        if case == "bad_attestation":
            raise RuntimeError("attestation failed")

    def inspect(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        seen.append("inspect")
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(launcher, "_docker", lambda: "docker")
    monkeypatch.setattr(launcher, "_development_checkout", _installed_copy)
    monkeypatch.setattr(launcher.wire_release_image, "resolve", missing_release)
    monkeypatch.setattr(launcher, "_mcp_development_enabled", lambda: case != "env_only")
    monkeypatch.setattr(launcher, "_installed_branch_source", resolve_branch)
    monkeypatch.setattr(launcher, "_verify_attestation", verify)
    monkeypatch.setattr(launcher.subprocess, "run", inspect)
    monkeypatch.delenv("WIRE_TOOLS_IMAGE", raising=False)
    monkeypatch.setenv("WIRE_DEVELOPMENT_CHECKOUT", "1" if case == "env_only" else "0")
    monkeypatch.setenv("WIRE_VERIFY_ATTESTATION", "off")
    if case == "marker":
        ref, resolved = launcher._ensure_image(PLUGIN_ROOT, mcp=True)
        assert ref.startswith("ghcr.io/vibebb/wire-tools@sha256:")
        assert resolved == source
        assert seen == ["ref", "verify", "inspect"]
    else:
        message, expected = {
            "env_only": ("cannot verify the signed Wire release pin", []),
            "wrong_source": ("requires the installed branch source", ["ref"]),
            "bad_attestation": ("attestation failed", ["ref", "verify"]),
        }[case]
        with pytest.raises(RuntimeError, match=message):
            launcher._ensure_image(PLUGIN_ROOT, mcp=True)
        assert seen == expected


@pytest.mark.parametrize("state_name", [".openhands", "custom state"])
@pytest.mark.parametrize("matches", [True, False])
def test_installed_branch_uses_only_the_cache_for_its_resolved_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, matches: bool, state_name: str
) -> None:
    launcher = _load_launcher()
    state = tmp_path / state_name
    plugin = state / "plugins/installed/wire"
    plugin.mkdir(parents=True)
    neighboring_source = state / "src/wire"
    neighboring_source.mkdir(parents=True)
    (neighboring_source / "__init__.py").touch()
    (plugin.parent / ".installed.json").write_text(
        json.dumps(
            {"extensions": {"wire": {"resolved_ref": "a" * 40, "install_path": str(plugin)}}}
        ),
        encoding="utf-8",
    )
    repo = state / "cache/extensions/wire-agent-test"
    source = repo / "src"
    (source / "wire").mkdir(parents=True)
    (source / "wire/__init__.py").touch()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("OH_PERSISTENCE_DIR", raising=False)

    def which(_name: str) -> str:
        return "/usr/bin/git"

    def rev_parse(
        argv: list[str], *_args: object, **_kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(argv, 0, ("a" if matches else "b") * 40 + "\n")

    monkeypatch.setattr(launcher.shutil, "which", which)
    monkeypatch.setattr(
        launcher,
        "_run_timed",
        rev_parse,
    )
    assert launcher._installed_branch_source(plugin) == (source if matches else None)


@pytest.mark.parametrize("verified", [True, False])
def test_development_lock_without_gh_login(monkeypatch: pytest.MonkeyPatch, verified: bool) -> None:
    module = _load_launcher()
    monkeypatch.setattr(module, "_development_checkout", _development_checkout)
    monkeypatch.setenv("WIRE_VERIFY_ATTESTATION", "require")
    monkeypatch.delenv("WIRE_TOOLS_IMAGE", raising=False)
    monkeypatch.setattr(module, "_docker", lambda: "docker")
    events: list[str] = []

    def which(_name: str) -> str:
        return "/usr/bin/gh"

    def no_login(
        command: list[str], *args: object, **kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        assert command == ["/usr/bin/gh", "auth", "status"]
        return subprocess.CompletedProcess(command, 1)

    def offline(gh: str, image: str, digest: str, workflow: str) -> None:
        events.append("verify")
        assert gh == "/usr/bin/gh"
        assert image == "ghcr.io/vibebb/wire-tools" and digest.startswith("sha256:")
        assert workflow == "VibeBB/wire-agent/.github/workflows/publish-wire-images.yml"
        if not verified:
            raise ValueError("invalid bundle")

    def inspect(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        events.append("inspect")
        assert command[:3] == ["docker", "image", "inspect"]
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(module, "_run_timed", no_login)
    monkeypatch.setattr(module.shutil, "which", which)
    monkeypatch.setattr(module.wire_release_image, "verify_development_image", offline)
    monkeypatch.setattr(module.subprocess, "run", inspect)
    if verified:
        assert module._ensure_image(PLUGIN_ROOT)[0].startswith("ghcr.io/vibebb/wire-tools@sha256:")
        assert events == ["verify", "inspect"]
    else:
        with pytest.raises(RuntimeError, match="public Wire development image attestation failed"):
            module._ensure_image(PLUGIN_ROOT)
        assert events == ["verify"]


@pytest.mark.parametrize("has_provenance", [True, False])
def test_public_verifier_skips_oversized_sibling_bundle(
    monkeypatch: pytest.MonkeyPatch, has_provenance: bool
) -> None:
    release = _load_launcher().wire_release_image
    pin = "sha256:" + "a" * 64
    media = release._ATTESTATION
    provenance = b" " * release.MAX_BYTES + b"{}"
    provenance_digest = "sha256:" + hashlib.sha256(provenance).hexdigest()
    layers = [{"mediaType": media, "size": len(provenance), "digest": provenance_digest}]
    if not has_provenance:
        layers.clear()
    layers.append(
        {"mediaType": media, "size": release._MAX_BUNDLE_BYTES + 1, "digest": "oversized"}
    )
    manifest = json.dumps({"subject": {"digest": pin}, "layers": layers}).encode()
    digest = "sha256:" + hashlib.sha256(manifest).hexdigest()
    index = json.dumps({"manifests": [{"artifactType": media, "digest": digest}]}).encode()
    responses = {
        "token": b'{"token":"test"}',
        pin.replace(":", "-"): index,
        digest: manifest,
        provenance_digest: provenance,
    }

    def urlopen(request: Any, **_kwargs: object) -> io.BytesIO:
        url = request if isinstance(request, str) else request.full_url
        return io.BytesIO(responses[url.split("?")[0].rsplit("/", 1)[-1]])

    verified: list[bool] = []

    def verify(argv: list[str], **_kwargs: object) -> None:
        assert argv[3] == f"oci://{release.IMAGE}@{pin}"
        assert Path(argv[argv.index("--bundle") + 1]).read_bytes() == b"{}\n"
        verified.append(True)

    monkeypatch.setattr(release, "urlopen", urlopen)

    def trusted_root(*_args: object, **_kwargs: object) -> bytes:
        return b"trust-root"

    monkeypatch.setattr(subprocess, "check_output", trusted_root)
    monkeypatch.setattr(subprocess, "run", verify)
    if has_provenance:
        release.verify_development_image("gh", release.IMAGE, pin, "workflow")
        assert verified == [True]
    else:
        with pytest.raises(ValueError, match="no public Wire image attestation bundle found"):
            release.verify_development_image("gh", release.IMAGE, pin, "workflow")
        assert not verified


def test_docker_argv_transient_state_env() -> None:
    """HOME/XDG point at /tmp inside the container (host HOME is unwritable)."""
    module = _load_launcher()
    argv = module._docker_argv(image="img", source=None, inner_argv=["doctor"])
    env = {
        argv[i + 1].split("=", 1)[0]: argv[i + 1].split("=", 1)[1]
        for i, arg in enumerate(argv)
        if arg == "-e"
    }
    assert env["HOME"] == "/tmp"
    assert env["XDG_CACHE_HOME"].startswith("/tmp/")
    assert env["XDG_CONFIG_HOME"].startswith("/tmp/")
    assert env["XDG_DATA_HOME"].startswith("/tmp/")


def test_docker_argv_does_not_forward_host_home(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HOME", "/home/somebody")
    module = _load_launcher()
    argv = module._docker_argv(image="img", source=None, inner_argv=["doctor"])
    env_pairs = [argv[i + 1] for i, arg in enumerate(argv) if arg == "-e"]
    assert not any(pair == "HOME=/home/somebody" for pair in env_pairs)


def test_docker_argv_forwards_project_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENHANDS_PROJECT_DIR", str(tmp_path))
    module = _load_launcher()
    argv = module._docker_argv(image="img", source=None, inner_argv=["mcp_server"])
    env_pairs = [argv[i + 1] for i, arg in enumerate(argv) if arg == "-e"]
    assert f"OPENHANDS_PROJECT_DIR={tmp_path}" in env_pairs
    assert argv[argv.index("-w") + 1] == str(tmp_path)


def test_image_from_lock_reads_skill_pin(tmp_path: Path) -> None:
    module = _load_launcher()
    skill_dir = tmp_path / "skills" / "wire-workflow"
    skill_dir.mkdir(parents=True)
    entry = {
        "image": "ghcr.io/x/wire-tools",
        "digest": "sha256:abc",
        "tag": "t1",
        "attestation": "https://github.com/VibeBB/wire-agent/attestations/example",
    }
    (skill_dir / "tools-image.json").write_text(json.dumps(entry), encoding="utf-8")
    assert module._image_from_lock(tmp_path) == {
        "ref": "ghcr.io/x/wire-tools@sha256:abc",
        "image": "ghcr.io/x/wire-tools",
        "digest": "sha256:abc",
        "attestation": "https://github.com/VibeBB/wire-agent/attestations/example",
    }


def test_ensure_image_warn_mode_never_pulls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """pull=False must report failure without running docker pull."""
    monkeypatch.delenv("WIRE_TOOLS_IMAGE", raising=False)
    module = _load_launcher()
    monkeypatch.setattr(module, "_development_checkout", _development_checkout)
    monkeypatch.setenv("WIRE_VERIFY_ATTESTATION", "off")
    # Point resolution at a pin whose image cannot exist locally.
    skill_dir = tmp_path / "skills" / "wire-workflow"
    skill_dir.mkdir(parents=True)
    (skill_dir / "tools-image.json").write_text(
        json.dumps({"image": "ghcr.io/x/definitely-not-pulled", "digest": "sha256:abc"}),
        encoding="utf-8",
    )
    if module._docker() is None:
        pytest.skip("docker not on PATH")
    with pytest.raises(RuntimeError, match="not pulled locally"):
        module._ensure_image(tmp_path, pull=False)


def test_inspect_timeout_fails_without_falling_through_to_pull(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ref = "ghcr.io/x/wire-tools@sha256:abc"
    monkeypatch.delenv("WIRE_TOOLS_IMAGE", raising=False)
    (tmp_path / "tools-image.json").write_text(
        json.dumps({"image": "ghcr.io/x/wire-tools", "digest": "sha256:abc"}),
        encoding="utf-8",
    )
    module = _load_launcher()
    monkeypatch.setattr(module, "_docker", lambda: "docker")
    monkeypatch.setattr(module, "_development_checkout", _development_checkout)
    monkeypatch.setenv("WIRE_VERIFY_ATTESTATION", "off")
    calls: list[tuple[list[str], float | None]] = []

    def timeout_run(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        timeout = kwargs["timeout"]
        calls.append((args, timeout))
        raise subprocess.TimeoutExpired(args, timeout)

    monkeypatch.setattr(module.subprocess, "run", timeout_run)
    with pytest.raises(RuntimeError, match="docker image inspect timed out after 30 seconds"):
        module._ensure_image(tmp_path)
    assert calls == [(["docker", "image", "inspect", ref], 30)]


def test_pull_timeout_fails_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ref = "ghcr.io/x/wire-tools@sha256:abc"
    monkeypatch.delenv("WIRE_TOOLS_IMAGE", raising=False)
    (tmp_path / "tools-image.json").write_text(
        json.dumps({"image": "ghcr.io/x/wire-tools", "digest": "sha256:abc"}),
        encoding="utf-8",
    )
    module = _load_launcher()
    monkeypatch.setattr(module, "_docker", lambda: "docker")
    monkeypatch.setattr(module, "_development_checkout", _development_checkout)
    monkeypatch.setenv("WIRE_VERIFY_ATTESTATION", "off")
    calls: list[tuple[list[str], float | None]] = []

    def timeout_pull(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        timeout = kwargs["timeout"]
        calls.append((args, timeout))
        if args[1:3] == ["image", "inspect"]:
            return subprocess.CompletedProcess(args, 1)
        raise subprocess.TimeoutExpired(args, timeout)

    monkeypatch.setattr(module.subprocess, "run", timeout_pull)
    with pytest.raises(RuntimeError, match="docker pull timed out after 900 seconds"):
        module._ensure_image(tmp_path)
    assert calls == [
        (["docker", "image", "inspect", ref], 30),
        (["docker", "pull", ref], 900),
    ]


def test_homes_includes_real_pw_dir() -> None:
    module = _load_launcher()
    import pwd as _pwd

    homes = module._homes()
    assert Path.home() in homes
    assert Path(_pwd.getpwuid(os.getuid()).pw_dir) in homes


def test_container_user_rootless(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rootless daemons get 0:0 — the host uid maps to an unusable subuid."""
    module = _load_launcher()
    monkeypatch.setattr(
        module,
        "_docker_info_security_options",
        lambda: '["name=seccomp,profile=builtin","name=rootless","name=cgroupns"]',
    )
    assert module._container_user() == "0:0"
    argv = module._docker_argv(image="img", source=None, inner_argv=["doctor"])
    assert argv[argv.index("--user") + 1] == "0:0"


def test_container_user_rootful(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rootful daemons keep the invoking uid:gid so artifacts stay user-owned."""
    module = _load_launcher()
    monkeypatch.setattr(
        module,
        "_docker_info_security_options",
        lambda: '["name=seccomp,profile=builtin"]',
    )
    assert module._container_user() == f"{os.getuid()}:{os.getgid()}"


def test_container_user_docker_info_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    """docker absent/failing -> keep the current uid:gid behavior."""
    module = _load_launcher()
    monkeypatch.setattr(module, "_docker_info_security_options", lambda: None)
    assert module._container_user() == f"{os.getuid()}:{os.getgid()}"


def test_run_in_locked_image_container_user(monkeypatch: pytest.MonkeyPatch) -> None:
    """scripts/run_in_locked_image.py shares the same rootless rule."""
    repo_root = Path(__file__).resolve().parents[1]
    monkeypatch.setattr(sys, "path", [str(repo_root / "scripts"), *sys.path])
    spec = importlib.util.spec_from_file_location(
        "run_in_locked_image_test", repo_root / "scripts" / "run_in_locked_image.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "_docker_info_security_options", lambda: '["name=rootless"]')
    assert module._container_user() == "0:0"
    monkeypatch.setattr(module, "_docker_info_security_options", lambda: None)
    assert module._container_user() == f"{os.getuid()}:{os.getgid()}"


def test_main_cli_argv_is_module_string(monkeypatch: pytest.MonkeyPatch) -> None:
    """CLI still execs the plugin module with string arguments."""
    module = _load_launcher()
    captured: list[list[str]] = []

    def fake_execvp(file: str, args: list[str]) -> None:
        captured.append([file, *args])

    def fake_ensure_image(_root: Path, *, pull: bool = True) -> tuple[str, Path | None]:
        return "img@sha256:abc", None

    monkeypatch.setattr(module, "_ensure_image", fake_ensure_image)
    monkeypatch.setattr(os, "execvp", fake_execvp)
    monkeypatch.setattr(sys, "argv", ["wire_launcher.py", "check", "--extra"])
    assert module.main() == 0
    assert len(captured) == 1
    argv = captured[0]
    assert argv[0] == "docker"
    assert all(isinstance(arg, str) for arg in argv)
    assert argv[-5:] == ["python", "-m", "wire.cli", "check", "--extra"]


def test_warn_fallback_json_matches_doctor_key(capsys: pytest.CaptureFixture[str]) -> None:
    """The --warn fallback payload uses the same top-level key as wire.doctor."""
    module = _load_launcher()
    assert module._warn_or_die("boom", ["doctor", "--warn"]) == 0
    payload = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert payload == {"verdict": "fail", "detail": "boom"}
