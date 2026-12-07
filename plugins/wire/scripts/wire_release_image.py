"""Authenticate the tools-image pin for a published Wire version."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import NamedTuple, cast
from urllib.request import urlopen

REPOSITORY = "VibeBB/wire-agent"
IMAGE = "ghcr.io/vibebb/wire-tools"
MANIFEST = "wire-tools-image.json"
BUNDLE = "wire-tools-image.bundle.jsonl"
MAX_BYTES = 1024 * 1024


class ReleaseImage(NamedTuple):
    digest: str
    commit: str


def _download(tag: str, asset: str) -> bytes:
    with urlopen(
        f"https://github.com/{REPOSITORY}/releases/download/{tag}/{asset}", timeout=30
    ) as response:
        data = response.read(MAX_BYTES + 1)
    if not 0 < len(data) <= MAX_BYTES:
        raise ValueError(f"invalid Wire release asset size: {asset}")
    return data


def _manifest(data: bytes, tag: str) -> ReleaseImage:
    raw: object = json.loads(data)
    if not isinstance(raw, dict):
        raise ValueError("invalid Wire release manifest")
    entry = cast(dict[str, object], raw)
    if entry.keys() != {"tag", "image", "digest", "commit"}:
        raise ValueError("invalid Wire release manifest")
    digest = entry["digest"]
    commit = entry["commit"]
    if (
        entry["tag"] != tag
        or entry["image"] != IMAGE
        or not isinstance(digest, str)
        or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
        or not isinstance(commit, str)
        or not re.fullmatch(r"[0-9a-f]{40}", commit)
    ):
        raise ValueError("invalid Wire release manifest")
    return ReleaseImage(digest, commit)


def resolve(plugin_json: Path) -> ReleaseImage:
    plugin: object = json.loads(plugin_json.read_text(encoding="utf-8"))
    version = cast(dict[str, object], plugin).get("version") if isinstance(plugin, dict) else None
    if not isinstance(version, str) or not re.fullmatch(
        r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)", version
    ):
        raise ValueError("invalid Wire plugin version")
    gh = shutil.which("gh")
    if gh is None:
        raise ValueError("GitHub CLI (gh) is required to verify Wire release metadata")
    tag = f"v{version}"
    data = _download(tag, MANIFEST)
    release = _manifest(data, tag)
    with tempfile.TemporaryDirectory(prefix="wire-release-") as temporary:
        manifest, bundle, root = (
            Path(temporary) / name for name in (MANIFEST, BUNDLE, "trusted-root.jsonl")
        )
        manifest.write_bytes(data)
        bundle.write_bytes(_download(tag, BUNDLE))
        root.write_bytes(subprocess.check_output([gh, "attestation", "trusted-root"], timeout=120))
        subprocess.run(
            [
                gh,
                "attestation",
                "verify",
                str(manifest),
                "--bundle",
                str(bundle),
                "--custom-trusted-root",
                str(root),
                "--repo",
                REPOSITORY,
                "--signer-workflow",
                f"{REPOSITORY}/.github/workflows/release.yml",
                "--source-ref",
                f"refs/tags/{tag}",
                "--source-digest",
                release.commit,
                "--signer-digest",
                release.commit,
                "--deny-self-hosted-runners",
            ],
            check=True,
            capture_output=True,
            timeout=120,
        )
    return release
