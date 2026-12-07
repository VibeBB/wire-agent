"""Resolve the wire package and tools image, then exec inside Docker.

Plugin installs update the assets under plugins/wire but do not reinstall
the `wire` Python package, and the host interpreter is not guaranteed to
carry the package dependencies. The launcher therefore runs every wire
module inside the pinned wire-tools image, mounting the resolved source
tree and the workspace so paths stay identical inside the container.

Source resolution order (first directory containing wire/__init__.py wins):
  1. $WIRE_SRC
  2. newest ~/.openhands/cache/extensions/wire-agent-*/src
  3. /opt/wire/src (wire-server image)
  4. <repo>/src when running from a repository checkout
  5. none found -> the image's own baked package is used

The OpenHands cache candidates are searched under both $HOME and the
account's real home directory: callers sometimes override HOME for the
tools container (the image runs as the host uid and its baked-in home is
not writable), and a redirected HOME must not blind the cache lookup.

Installed copies verify the signed release pin and run the image's baked
package. Development checkouts can use WIRE_TOOLS_IMAGE or the development
lock. A detached development checkout must opt in with
WIRE_DEVELOPMENT_CHECKOUT=1. The launcher never falls back to a local build.

Usage: mcp_server | prewarm | <wire cli args...>. Any argument other
than mcp_server/prewarm is forwarded to `python -m wire.cli` inside the
container. When `--warn` is present (SessionStart doctor mode), a failed
image resolution prints a warning and exits 0.

WIRE_VERIFY_ATTESTATION=auto|require|off only governs development locks.
"""

from __future__ import annotations

import contextlib
import json
import os
import pwd
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any, TypedDict, cast

sys.path.insert(0, str(Path(__file__).resolve().parent))
import wire_release_image
import workspace_broker

_MODULES = {
    "mcp_server": "wire.mcp_server",
}

_CONTAINER_SRC = "/plugin-src"
_ENV_PREFIXES = ("OPENHANDS_", "WIRE_")
_ENV_KEYS = ("TMPDIR",)
_INSPECT_TIMEOUT_S = 30
_PULL_TIMEOUT_S = 900
_ATTEST_TIMEOUT_S = 120
_GH_AUTH_TIMEOUT_S = 15
_DOCKER_INFO_TIMEOUT_S = 10
_VERIFY_ENV = "WIRE_VERIFY_ATTESTATION"
_MCP_DEVELOPMENT_MARKER = Path("/etc/vibebb/wire-development-checkout")
_REPOSITORY = "VibeBB/wire-agent"
_PUBLISH_FILE = ".github/workflows/publish-wire-images.yml"


class ImagePin(TypedDict):
    ref: str
    image: str | None
    digest: str | None
    attestation: str | None


# The container runs as the host uid, whose passwd entry and home do not
# exist inside the image: a forwarded HOME/XDG leaves fontconfig, ezdxf and
# friends without writable directories. Point the transient state at /tmp.
_CONTAINER_ENV = {
    "HOME": "/tmp",
    "TMPDIR": "/tmp",
    "XDG_CACHE_HOME": "/tmp/.cache",
    "XDG_CONFIG_HOME": "/tmp/.config",
    "XDG_DATA_HOME": "/tmp/.local/share",
}


def _homes() -> list[Path]:
    """$HOME first, then the account's real home (HOME may be overridden)."""
    homes = [Path.home()]
    try:
        real = Path(pwd.getpwuid(os.getuid()).pw_dir)
    except (KeyError, OSError):
        return homes
    if real != homes[0]:
        homes.append(real)
    return homes


def _candidates(plugin_root: Path, *, prefer_checkout: bool = False) -> list[Path]:
    candidates: list[Path] = []
    env_src = os.environ.get("WIRE_SRC")
    if env_src:
        candidates.append(Path(env_src))
    if prefer_checkout:
        candidates.append(plugin_root.parents[1] / "src")
    for home in _homes():
        cache = home / ".openhands" / "cache" / "extensions"
        try:
            if cache.is_dir():
                candidates.extend(
                    sorted(
                        cache.glob("wire-agent-*/src"),
                        key=lambda path: path.stat().st_mtime,
                        reverse=True,
                    )
                )
        except OSError:
            pass
    candidates.append(Path("/opt/wire/src"))
    candidates.append(plugin_root.parent.parent / "src")
    return candidates


def resolve_source(plugin_root: Path, *, prefer_checkout: bool = False) -> Path | None:
    for candidate in _candidates(plugin_root, prefer_checkout=prefer_checkout):
        try:
            if (candidate / "wire" / "__init__.py").is_file():
                return candidate.resolve()
        except OSError:
            continue
    return None


def _repo_dirs(plugin_root: Path) -> list[Path]:
    """Directories that may carry docker/ build assets for this plugin."""
    dirs: list[Path] = []
    repo_checkout = plugin_root.parent.parent
    if (repo_checkout / "docker").is_dir():
        dirs.append(repo_checkout)
    for home in _homes():
        cache = home / ".openhands" / "cache" / "extensions"
        try:
            if cache.is_dir():
                dirs.extend(
                    sorted(
                        (p for p in cache.glob("wire-agent-*") if p.is_dir()),
                        key=lambda path: path.stat().st_mtime,
                        reverse=True,
                    )
                )
        except OSError:
            pass
    return dirs


def _lock_entry_ref(lock_path: Path, key: str | None) -> ImagePin | None:
    try:
        data: Any = json.loads(lock_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    data = cast(dict[str, Any], data)
    entry = data.get(key) if key else data
    if not isinstance(entry, dict):
        return None
    entry = cast(dict[str, Any], entry)
    image = entry.get("image")
    if not isinstance(image, str) or not image:
        return None
    digest = entry.get("digest")
    digest = digest if isinstance(digest, str) and digest else None
    tag = entry.get("tag")
    tag = tag if isinstance(tag, str) and tag else None
    if digest is None and tag is None:
        return None
    attestation = entry.get("attestation")
    return {
        "ref": f"{image}@{digest}" if digest else f"{image}:{tag}",
        "image": image,
        "digest": digest,
        "attestation": attestation if isinstance(attestation, str) and attestation else None,
    }


def _image_from_lock(plugin_root: Path) -> ImagePin | None:
    pin = _lock_entry_ref(plugin_root / "tools-image.json", None)
    if pin:
        return pin
    try:
        skill_pins = sorted(plugin_root.glob("skills/*/tools-image.json"))
    except OSError:
        skill_pins = []
    for pin in skill_pins:
        lock_pin = _lock_entry_ref(pin, None)
        if lock_pin:
            return lock_pin
    for repo_dir in _repo_dirs(plugin_root):
        lock_pin = _lock_entry_ref(repo_dir / "docker" / "image-digests.json", "wire_tools")
        if lock_pin:
            return lock_pin
    return None


def _docker() -> str | None:
    return shutil.which("docker")


def _inside_conversation_container() -> bool:
    """True when running inside an OpenHands docker conversation runtime.

    The runtime injects ``OH_PERSISTENCE_DIR``/``OH_RUNTIME_LAUNCHED_PROFILE``
    into each ``agent-server-conversation-*`` container, which carries no
    docker client — wire tools then have nowhere to launch the pinned
    tools image. ``OH_CONVERSATION_RUNTIME`` is not usable as the signal:
    the runtime sets it to ``local`` inside the container itself.
    """
    if os.environ.get("OH_PERSISTENCE_DIR") or os.environ.get("OH_RUNTIME_LAUNCHED_PROFILE"):
        return True
    with contextlib.suppress(OSError):
        return Path.home() == Path("/var/openhands/.openhands")
    return False


def _attestation_mode() -> str:
    mode = os.environ.get(_VERIFY_ENV, "auto")
    if mode not in {"auto", "require", "off"}:
        raise ValueError(
            f"{_VERIFY_ENV} must be auto, require, or off (got {mode!r}); "
            f"usage: {_VERIFY_ENV}=auto|require|off"
        )
    return mode


def _run_timed(
    command: list[str],
    operation: str,
    timeout: int,
    **kwargs: Any,
) -> subprocess.CompletedProcess[str]:
    try:
        return cast(
            subprocess.CompletedProcess[str],
            subprocess.run(command, timeout=timeout, **kwargs),
        )
    except OSError as exc:
        raise RuntimeError(f"{operation} failed: {exc}") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"{operation} timed out after {timeout}s") from exc


def _verify_attestation(pin: ImagePin, *, override: bool, required: bool = False) -> None:
    mode = "require" if required else _attestation_mode()
    if mode == "off":
        return
    reason: str | None = None
    gh = shutil.which("gh")
    if override:
        reason = "tools image override has no lock attestation context"
    elif not pin["attestation"]:
        reason = "lock entry has no attestation"
    elif not pin["image"] or not pin["digest"]:
        reason = "lock entry has no digest"
    elif gh is None:
        reason = "gh is not on PATH"
    else:
        try:
            auth = _run_timed(
                [gh, "auth", "status"],
                "gh auth status",
                _GH_AUTH_TIMEOUT_S,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        except RuntimeError:
            reason = "gh auth status failed"
        else:
            if auth.returncode != 0:
                reason = "gh auth status failed"
    if reason == "gh auth status failed":
        assert gh is not None and pin["image"] is not None and pin["digest"] is not None
        try:
            wire_release_image.verify_development_image(
                gh, pin["image"], pin["digest"], f"{_REPOSITORY}/{_PUBLISH_FILE}"
            )
        except (KeyError, OSError, TypeError, ValueError, subprocess.SubprocessError) as exc:
            raise RuntimeError("public Wire development image attestation failed") from exc
        return
    if reason is not None:
        if mode == "require":
            raise RuntimeError(f"attestation verification required but {reason}")
        print(f"wire_launcher: attestation verification skipped: {reason}", file=sys.stderr)
        return
    assert gh is not None
    assert pin["image"] is not None and pin["digest"] is not None
    result = _run_timed(
        [
            gh,
            "attestation",
            "verify",
            f"oci://{pin['image']}@{pin['digest']}",
            "--repo",
            _REPOSITORY,
            "--signer-workflow",
            f"{_REPOSITORY}/{_PUBLISH_FILE}",
        ],
        "gh attestation verify",
        _ATTEST_TIMEOUT_S,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"attestation verification failed for {pin['image']}@{pin['digest']}")


def _development_checkout(plugin_root: Path) -> bool:
    repo = plugin_root.parent.parent
    if not (repo / ".git").exists() or not (repo / "docker/wire-tools.Dockerfile").is_file():
        return False
    if os.environ.get("WIRE_DEVELOPMENT_CHECKOUT") == "1":
        return True
    git = shutil.which("git")
    if git is None:
        return False
    branch = _run_timed(
        [git, "-C", str(repo), "symbolic-ref", "--quiet", "HEAD"],
        "git symbolic-ref",
        15,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return branch.returncode == 0


def _mcp_development_enabled() -> bool:
    marker = _MCP_DEVELOPMENT_MARKER
    try:
        system_config = marker.parents[1]
        if system_config.lstat().st_uid != 0:
            return False
        marker = system_config.resolve(strict=True) / marker.relative_to(system_config)
        info = marker.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
            return False
        for directory in marker.parents:
            info = directory.lstat()
            if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
                return False
            with contextlib.suppress(workspace_broker.WorkspaceError):
                workspace_broker.registered_workspace(str(directory))
                return False
    except (OSError, RuntimeError):
        return False
    return True


def _installed_branch_source(plugin_root: Path) -> Path | None:
    git = shutil.which("git")
    if git is None:
        return None
    try:
        index = json.loads((plugin_root.parent / ".installed.json").read_text(encoding="utf-8"))
        install = index["extensions"]["wire"]
        commit = install["resolved_ref"]
        if Path(install["install_path"]).resolve() != plugin_root:
            return None
    except (OSError, ValueError, KeyError, TypeError):
        return None
    cache = plugin_root.parents[2] / "cache" / "extensions"
    for repo in cache.glob("wire-agent-*"):
        source = repo / "src"
        if not (source / "wire" / "__init__.py").is_file():
            continue
        head = _run_timed(
            [git, "-C", str(repo), "rev-parse", "HEAD"],
            "git rev-parse",
            15,
            capture_output=True,
            text=True,
            check=False,
        )
        if head.returncode == 0 and head.stdout.strip() == commit:
            return source
    return None


def _ensure_image(
    plugin_root: Path, *, pull: bool = True, prewarm: bool = False, mcp: bool = False
) -> tuple[str, Path | None]:
    """Resolve the pinned tools image ref; fail when none is available.

    ``pull=False`` reports a missing local image without pulling it — the
    SessionStart doctor hook (--warn) must stay lightweight."""
    docker = _docker()
    if docker is None:
        detail = "docker not found on PATH (wire runs docker-only)"
        if _inside_conversation_container():
            detail += (
                " — this appears to be an OpenHands docker conversation "
                "container, which cannot launch tool containers; set the "
                "conversation runtime to local (Agent Canvas -> Settings -> "
                "Application) and start a new conversation"
            )
        raise RuntimeError(detail)

    development = _development_checkout(plugin_root)
    override_ref = os.environ.get("WIRE_TOOLS_IMAGE")
    source = None
    if not development:
        if override_ref:
            raise RuntimeError("WIRE_TOOLS_IMAGE is only supported in development checkouts")
        try:
            release = wire_release_image.resolve(plugin_root / ".plugin/plugin.json")
        except wire_release_image.ReleaseManifestUnavailable as exc:
            opted_in = (
                _mcp_development_enabled()
                if mcp
                else os.environ.get("WIRE_DEVELOPMENT_CHECKOUT") == "1"
            )
            if not opted_in:
                raise RuntimeError(f"cannot verify the signed Wire release pin: {exc}") from exc
            pin = _lock_entry_ref(plugin_root / "skills/wire-workflow/tools-image.json", None)
            if pin is None or pin["image"] != wire_release_image.IMAGE:
                raise RuntimeError("no bundled Wire development digest is pinned") from exc
            source = _installed_branch_source(plugin_root)
            if source is None:
                raise RuntimeError(
                    "Wire branch fallback requires the installed branch source"
                ) from exc
            _verify_attestation(pin, override=False, required=True)
            ref = pin["ref"]
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            raise RuntimeError(f"cannot verify the signed Wire release pin: {exc}") from exc
        else:
            ref = f"{wire_release_image.IMAGE}@{release.digest}"
    else:
        pin = (
            ImagePin(ref=override_ref, image=None, digest=None, attestation=None)
            if override_ref
            else _image_from_lock(plugin_root)
        )
        if pin is None:
            raise RuntimeError("no development Wire tools image is pinned")
        _verify_attestation(pin, override=bool(override_ref))
        ref = pin["ref"]
        source = resolve_source(plugin_root, prefer_checkout=mcp)
    try:
        inspect_result = subprocess.run(
            [docker, "image", "inspect", ref],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=_INSPECT_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            f"docker image inspect timed out after {_INSPECT_TIMEOUT_S} seconds"
        ) from exc
    if inspect_result.returncode == 0:
        return ref, source
    if not pull:
        raise RuntimeError(
            f"wire tools image {ref} not pulled locally; run 'wire_launcher.py prewarm' to fetch it"
        )
    print(f"wire_launcher: pulling tools image {ref}", file=sys.stderr)
    try:
        pull_result = subprocess.run(
            [docker, "pull", ref],
            check=False,
            stdout=subprocess.DEVNULL,
            timeout=_PULL_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"docker pull timed out after {_PULL_TIMEOUT_S} seconds") from exc
    if pull_result.returncode == 0:
        return ref, source
    raise RuntimeError(f"wire tools image {ref} not present locally and pull failed")


def _docker_info_security_options() -> str | None:
    """Return `docker info` security options, or None when unavailable."""
    docker = _docker()
    if docker is None:
        return None
    try:
        result = subprocess.run(
            [docker, "info", "-f", "{{json .SecurityOptions}}"],
            capture_output=True,
            text=True,
            timeout=_DOCKER_INFO_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout if result.returncode == 0 else None


def _container_user() -> str:
    """uid:gid to run the tools container as.

    On rootless Docker the host uid maps to an unmapped subuid inside the
    container user namespace, so bind-mounted workspace writes fail. There
    container root (0:0) maps back to the daemon's owner — the invoking
    user — so 0:0 keeps writes working without weakening isolation (the
    container stays read-only/cap-dropped). On rootful Docker keep the host
    uid so artifacts stay user-owned.
    """
    if "name=rootless" in (_docker_info_security_options() or ""):
        return "0:0"
    return f"{os.getuid()}:{os.getgid()}"


def _docker_argv(
    image: str,
    source: Path | None,
    inner_argv: list[str],
    *,
    broker: bool = False,
    workspace_path: Path | None = None,
) -> list[str]:
    workdir = os.environ.get("OPENHANDS_PROJECT_DIR") or os.getcwd()
    argv = [
        "docker",
        "run",
        "--rm",
        "--init",
        "-i",
        "--network",
        "none",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--user",
        _container_user(),
        *(
            workspace_broker.workspace_args(workspace_path)
            if broker
            else [
                "-v",
                f"{workdir}:{workdir}",
                "-w",
                workdir,
            ]
        ),
    ]
    if source is not None:
        argv += ["-v", f"{source}:{_CONTAINER_SRC}:ro", "-e", f"PYTHONPATH={_CONTAINER_SRC}"]
    for key, value in os.environ.items():
        if broker and key == "OPENHANDS_PROJECT_DIR":
            continue
        if key in _ENV_KEYS or any(key.startswith(p) for p in _ENV_PREFIXES):
            argv += ["-e", f"{key}={value}"]
    for key, value in _CONTAINER_ENV.items():
        argv += ["-e", f"{key}={value}"]
    argv.append(image)
    argv += inner_argv
    return argv


def _warn_or_die(message: str, module_args: list[str]) -> int:
    if "--warn" in module_args:
        print(f"warn: {message}", file=sys.stderr)
        print(json.dumps({"verdict": "fail", "detail": message}))
        return 0
    print(f"wire_launcher: {message}", file=sys.stderr)
    return 1


def _serve_mcp() -> int:
    plugin_root = Path(__file__).resolve().parents[1]

    def command(workspace: Path | None) -> list[str]:
        image, source = _ensure_image(plugin_root, mcp=True)
        return _docker_argv(
            image,
            source,
            ["python", *workspace_broker.worker_args(_MODULES["mcp_server"])],
            broker=True,
            workspace_path=workspace,
        )

    return workspace_broker.serve("wire", workspace_broker.plugin_version(plugin_root), command)


def main() -> int:
    argv = sys.argv[1:]
    if argv and argv[0] == "mcp_server":
        return _serve_mcp()
    if not argv:
        print("usage: wire_launcher.py {mcp_server|prewarm|<wire cli args...>}", file=sys.stderr)
        return 2

    try:
        _attestation_mode()
    except ValueError as exc:
        print(f"wire_launcher: {exc}", file=sys.stderr)
        return 2

    plugin_root = Path(__file__).resolve().parents[1]
    try:
        if argv[0] == "prewarm":
            image, source = _ensure_image(plugin_root, pull="--warn" not in argv, prewarm=True)
        else:
            image, source = _ensure_image(plugin_root, pull="--warn" not in argv)
    except RuntimeError as exc:
        return _warn_or_die(str(exc), argv)
    if argv[0] == "prewarm":
        print(f"wire_launcher: tools image ready: {image}")
        return 0

    if argv[0] in _MODULES:
        inner = ["python", "-m", _MODULES[argv[0]], *argv[1:]]
    else:
        inner = ["python", "-m", "wire.cli", *argv]
    os.execvp("docker", _docker_argv(image, source, inner))
    return 0


if __name__ == "__main__":
    sys.exit(main())
