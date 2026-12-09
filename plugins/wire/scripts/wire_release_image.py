"""Authenticate the tools-image pin for a published Wire version."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, NamedTuple, cast
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

REPOSITORY = "VibeBB/wire-agent"
IMAGE = "ghcr.io/vibebb/wire-tools"
MANIFEST = "wire-tools-image.json"
BUNDLE = "wire-tools-image.bundle.jsonl"
MAX_BYTES = 1024 * 1024
_MAX_BUNDLE_BYTES = 8 * MAX_BYTES
_ATTESTATION = "application/vnd.dev.sigstore.bundle.v0.3+json"


class ReleaseImage(NamedTuple):
    digest: str
    commit: str


class ReleaseManifestUnavailable(ValueError):
    pass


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


def verify_development_image(gh: str, image: str, digest: str, signer_workflow: str) -> None:
    if image != IMAGE or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise ValueError("invalid Wire development image pin")
    host, _, package = IMAGE.partition("/")
    base = f"https://{host}"
    query = urlencode({"service": host, "scope": f"repository:{package}:pull"})
    with urlopen(f"{base}/token?{query}", timeout=15) as response:
        token: object = json.loads(response.read(MAX_BYTES + 1))["token"]
    if not isinstance(token, str):
        raise ValueError("invalid registry pull credential")

    def fetch(path: str, media: str, expected: str | None = None, limit: int = MAX_BYTES) -> bytes:
        if expected is not None and not re.fullmatch(r"sha256:[0-9a-f]{64}", expected):
            raise ValueError("invalid registry descriptor digest")
        request = Request(
            f"{base}/v2/{package}/{path}",
            headers={"Accept": media, "Authorization": f"Bearer {token}"},
        )
        with urlopen(request, timeout=30) as response:
            data = response.read(limit + 1)
        if not 0 < len(data) <= limit:
            raise ValueError("invalid registry artifact size")
        if expected is not None and f"sha256:{hashlib.sha256(data).hexdigest()}" != expected:
            raise ValueError("registry artifact digest mismatch")
        return data

    referrers = digest.replace(":", "-")
    index: dict[str, Any] = json.loads(
        fetch(f"manifests/{referrers}", "application/vnd.oci.image.index.v1+json")
    )
    bundles: list[bytes] = []
    for descriptor in index["manifests"]:
        if descriptor.get("artifactType") != _ATTESTATION:
            continue
        reference: str = descriptor["digest"]
        manifest: dict[str, Any] = json.loads(
            fetch(f"manifests/{reference}", "application/vnd.oci.image.manifest.v1+json", reference)
        )
        if manifest.get("subject", {}).get("digest") != digest:
            continue
        for layer in manifest["layers"]:
            if (
                layer.get("mediaType") == _ATTESTATION
                and type(layer.get("size")) is int
                and 0 < layer["size"] <= _MAX_BUNDLE_BYTES
            ):
                reference = layer["digest"]
                data = fetch(f"blobs/{reference}", _ATTESTATION, reference, layer["size"])
                if len(data) != layer["size"]:
                    raise ValueError("registry artifact size mismatch")
                bundles.append(json.dumps(json.loads(data)).encode())
        if len(bundles) > 16:
            raise ValueError("too many Wire image attestation bundles")
    if not bundles:
        raise ValueError("no public Wire image attestation bundle found")

    with tempfile.TemporaryDirectory(prefix="wire-development-") as temporary:
        bundle, root = (Path(temporary) / name for name in (BUNDLE, "trusted-root.jsonl"))
        bundle.write_bytes(b"\n".join(bundles) + b"\n")
        root.write_bytes(subprocess.check_output([gh, "attestation", "trusted-root"], timeout=120))
        subprocess.run(
            [
                gh,
                "attestation",
                "verify",
                f"oci://{image}@{digest}",
                "--bundle",
                str(bundle),
                "--custom-trusted-root",
                str(root),
                "--repo",
                REPOSITORY,
                "--signer-workflow",
                signer_workflow,
                "--source-ref",
                "refs/heads/main",
                "--deny-self-hosted-runners",
                "--predicate-type",
                "https://slsa.dev/provenance/v1",
            ],
            check=True,
            capture_output=True,
            timeout=120,
        )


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
    try:
        data = _download(tag, MANIFEST)
    except HTTPError as exc:
        if exc.code != 404:
            raise
        raise ReleaseManifestUnavailable(f"no Wire release manifest for {tag}") from exc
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
