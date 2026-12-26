# Dependency updates

## 2026-12-26 update (mcp 2.4.1, harden-runner v2.24.1)

mcp `2.3.0` -> `2.4.1`, harden-runner `v2.24.0` -> `v2.24.1`, and Python lockfiles were regenerated with uv 0.14.0, including checker-visible transitive maintenance updates. Heavyweight external artifacts were downloaded and hash-verified before pinning. The dependency checker reports zero non-deferred outdated rows after the sweep. Full changelog review: [dependency sweep 2026-12-26](research/dependency-sweep-2026-12-26.md).
Repo-specific updates: drawio-desktop `32.8.8` -> `33.0.9`.

## 2026-12-18 update (sdk 1.73.1, uv 0.14.0, codeql-action v4.39.7)

sdk/tools `==1.67.0` -> `==1.73.1`, uv `==0.13.13` -> `==0.14.0`,
pytest-xdist `3.8.0` -> `3.9.0`, ruff `0.17.6` -> `0.17.8`, and
codeql-action v4.39.6 -> v4.39.7. Python lockfiles were regenerated with
uv 0.14.0, including checker-visible transitive maintenance updates. The
dependency checker now parses uv dry-run update lines from stderr as well as
stdout because uv 0.14.0 emits those lines on stderr; this keeps the
transitive-drift surface exhaustive.
Full shared changelog review:
[SDK v1.73.1 feature evaluation](research/sdk-v1.73.1-feature-evaluation.md).

Repo-specific update: drawio-desktop `32.8.0` -> `32.8.8`. The 32.8.8 notes state that all desktop/core changes from 32.8.0 through 32.8.8 are included; Electron/security-fuse, CLI, export, layout, rotation, grid and print fixes are adopted implicitly. Managed/company configuration is not adopted because drawio remains a pinned export subprocess.

## 2026-12-10 update (sdk 1.67.0, codeql-action v4.39.6)

sdk/tools `==1.66.0` -> `==1.67.0`, codeql-action v4.39.5 -> v4.39.6.
Python lockfiles were regenerated without a broad transitive upgrade; the only
common package moves are the exact sdk-check pins.
Full changelog review:
[SDK v1.67.0 feature evaluation](research/sdk-v1.67.0-feature-evaluation.md).

## 2026-12-06 tooling update

- [Draw.io Desktop 32.8.0](https://github.com/jgraph/drawio-desktop/releases/tag/v32.8.0):
  adopt the Electron update and export fixes for percent characters, invalid
  formats and concurrent exports. Keep current PNG/SVG output and framing;
  JSON export, SVG optimization, and all-layer bounds are not needed.

- [uv 0.13.11](https://github.com/astral-sh/uv/releases/tag/0.13.11),
  [0.13.12](https://github.com/astral-sh/uv/releases/tag/0.13.12), and
  [0.13.13](https://github.com/astral-sh/uv/releases/tag/0.13.13): adopt
  credential selection/redaction, archive extraction, and resolver fixes
  through the existing required version. Keep preview indexes and lockfile
  features disabled; no package-index migration or Pyodide build is needed.
  The managed Python refresh does not change the selected Python minor.
- [Harden-Runner v2.24.0](https://github.com/step-security/harden-runner/releases/tag/v2.24.0):
  adopt the network attribution, DNS, and cache-mode fixes without changing
  network policy or enabling the enterprise Secure Registry.
- [setup-uv v10.4.1](https://github.com/astral-sh/setup-uv/releases/tag/v10.4.1)
  and [v10.4.2](https://github.com/astral-sh/setup-uv/releases/tag/v10.4.2):
  adopt the checksum refresh and version-manifest mirror fix. Keep the current
  mirror policy and resolve the version from the project pin where configured.

- [Trivy 0.77.0](https://github.com/aquasecurity/trivy/compare/v0.76.2...v0.77.0):
  adopt containerd image export, Node lockfile parsing, and secret detection
  fixes through the binary update. Keep existing scanners, severities, and
  exception handling; the new crypto scanner is not enabled.
- [OpenHands SDK and tools 1.67.0](https://github.com/OpenHands/software-agent-sdk/releases/tag/v1.67.0):
  adopt the pause and condensation fixes for SDK conversations, URL-safe
  Fernet derivation, and fail-closed settings reads in server builds. Existing
  encrypted tokens retain the same key bytes. Keep the configured models and
  gateway metadata behavior; this update does not deploy the remote server.

This document records the pinned versions in use, where they come from, and
the adoption decision for each. Update it in the same change that touches
`pyproject.toml`, a workflow pin, or a new external source.

## 2026-11-30 update (sdk 1.65.0)

sdk/tools `==1.64.1` -> `==1.65.0`. Python lockfiles were regenerated
with current compatible transitive versions. No GitHub Actions, uv, zizmor,
or workflow pins moved in this round. Full changelog review:
[SDK v1.65.0 feature evaluation](research/sdk-v1.65.0-feature-evaluation.md).

## 2026-11-29 update (sdk 1.64.1, uv 0.13.10, zizmor 1.33.1, codeql v4.39.5)

sdk/tools `==1.63.1` -> `==1.64.1`, uv `==0.13.9` -> `==0.13.10`,
zizmor `1.32.0` -> `1.33.1`, codeql-action v4.39.4 -> v4.39.5,
anchore/sbom-action v0.24.3 -> v0.24.4 where used. Python lockfiles were
regenerated with current transitive versions. Repo-specific updates: packaging 26.3 -> 26.4.
Full changelog review:
[SDK v1.64.1 feature evaluation](research/sdk-v1.64.1-feature-evaluation.md).

## 2026-11-21 update (sdk 1.63.1, uv 0.13.9, actions v5.0.1/v2.6.0/v4.39.4/v2.23.0/v10.4.0)

| Component | From -> to | Changelog review decision |
| --- | --- | --- |
| openhands-sdk / openhands-tools | 1.62.0 -> 1.63.1 | All PRs in `v1.62.0..v1.63.1` reviewed ([evaluation](research/sdk-v1.63.1-feature-evaluation.md)). Plugin-hook dedupe on double load, disabled-plugin cleanup on resume, parent secret sources into task sub-agents, image-loss rejection, MCP auto-negotiation, and the litellm 1.108.3 import fix adopted implicitly. Experimental-features/reactions/factories flags not adopted (no agent-server wiring). |
| uv | 0.13.8 -> 0.13.9 | Adopted across `required-version`, Dockerfile ARG+digest, setup-uv `version:` input, THIRD_PARTY_NOTICES. |
| GitHub Actions | harden-runner v2.23.0, setup-uv v10.4.0, codeql-action v4.39.4, dependency-review-action v5.0.1, scorecard-action v2.6.0 | Adopted as pin bumps; `EXPECTED` in `check_shared_workflows.py` refreshed from the canonical files. setup-uv `require-checksums` and scorecard `fail_on_publish_error` evaluated, not adopted. |
| filelock override | `filelock>=4.2.1` -> dropped | litellm 1.108.3 (SDK constraint-dependencies pin) allows filelock<5; lock resolves 4.2.12. |
| pydantic / ruff / transitive drift | -> 2.14.4 / 0.17.5-0.17.6 | Lock drift via `uv lock --upgrade`. |
| drawio desktop | 32.6.10 -> 32.7.4 | Adopted; deb sha256 verified locally. |

## Runtime dependencies (pyproject.toml + uv.lock)

| Package | Pin | Source | Decision |
| --- | --- | --- | --- |
| pydantic | `>=2` | PyPI | Floor pin — v2 API only (`model_validate`, `model_dump`). |
| mcp | `>=2` | PyPI | stdio server boundary; v2 runtime adopted in the 2026-11-14 sweep. |

## SDK check group (plugin-load / install smoke only)

| Package | Pin | Source | Decision |
| --- | --- | --- | --- |
| openhands-sdk | `==1.73.1` | PyPI | Exact pin — plugin API contract; same pin as the sibling plugins so a merged conversation sees one SDK. |
| openhands-tools | `==1.73.1` | PyPI | Exact pin — matches SDK. |

The `sdk-check` group is installed by default (`tool.uv default-groups`) so
pyright strict can type `check_plugin_load.py`; the Docker image excludes it
via `uv export --no-dev --no-group sdk-check`.

## Dev dependencies (dev group)

| Package | Pin | Notes |
| --- | --- | --- |
| packaging | `>=26` | Used by `scripts/check_dependency_updates.py` |
| pyright | `>=1.1.414` | strict mode |
| pytest | `>=9` | suite runner |
| pytest-xdist | `>=3` | `-n auto --dist loadgroup` |
| ruff | `>=0.16` | lint + format |

## Tooling pins

| Tool | Pin | Where |
| --- | --- | --- |
| uv | `==0.14.0` | `[tool.uv] required-version` |
| Python | `>=3.12`, CI matrix 3.12/3.13/3.14 (+3.15 canary leg) | pyproject `requires-python` |
| zizmor | `1.33.1` (sha256-verified wheel) | `workflow-lint.yml` |
| actionlint | `v1.7.12` (sha256-verified tarball) | `workflow-lint.yml` |
| trivy | `v0.76.2` (`version:` input) | `container-audit.yml`, `publish-wire-images.yml` |

## GitHub Actions pins

All `uses:` entries are pinned to a 40-char SHA with a `# vX.Y.Z` comment:

| Action | Pinned version |
| --- | --- |
| actions/checkout | v7.0.1 |
| astral-sh/setup-uv | v10.4.0 |
| actions/upload-artifact | v7.0.2 |
| github/codeql-action/upload-sarif | v4.39.5 |
| anchore/sbom-action | v0.24.4 |
| aquasecurity/setup-trivy | v0.3.1 |

## Docker image pins

| Item | Pin | Where |
| --- | --- | --- |
| debian base image | `13-slim` | `docker/wire-tools.Dockerfile` `FROM` |
| uv | `0.14.0` | `docker/wire-tools.Dockerfile` `ARG UV_VERSION` (must equal `[tool.uv] required-version`) |
| Python in image | `3.14` | `uv python install` inside the Dockerfile |

## Workflow git clone pins

| Item | Pin | Where |
| --- | --- | --- |
| CISOfy/lynis | `3.1.7` | `git clone --depth 1 --branch` in `container-audit.yml` |

The checker treats `git clone --branch <ref>` pins inside workflows as a
`git-clone` surface and compares the ref against the upstream repo's
highest semver tag, so a new Lynis release surfaces in the weekly report.

## Checked by `scripts/check_dependency_updates.py`

- PyPI dependencies (runtime + dev + sdk-check), resolved against latest
  PyPI release.
- uv required-version against PyPI `uv`.
- GitHub Actions `uses:` SHA pins against latest repo tag.
- `uvx` tool pins in workflows against PyPI.
- Dockerfile `ARG UV_VERSION` against the latest `astral-sh/uv` tag.
- Dockerfile `FROM debian:N-slim` against the newest Debian `N-slim` tag on
  Docker Hub (a `ubuntu:YY.MM` base is also understood and compared against
  the newest Ubuntu `YY.04` LTS tag).
- Workflow `git clone --branch` pins (e.g. CISOfy/lynis in
  `container-audit.yml`) against the upstream repo's latest semver tag.
- Direct-download tool pins in workflows: GitHub `releases/download` URLs
  (e.g. the actionlint tarball) and trivy `version:` inputs on
  aquasecurity actions, against the upstream repo's latest semver tag.
- Python minor pins: pyproject `requires-python`, Dockerfile
  `uv python install` / `uv venv --python` / `python3.X` pins,
  `.python-version`, and `python-version` pins in every workflow, against
  the latest stable CPython minor.

The weekly workflow posts the report to the "Dependency update check
report" issue. Deferred candidates are recorded in
`scripts/dependency_update_deferrals.json` with a re-check deadline.

## 2026-11-14 update (sdk 1.62.0, mcp 2.3.0, uv 0.13.8, drawio-desktop 32.6.10)

sdk `==1.59.0` -> `==1.62.0` (sdk + tools), uv `==0.13.6` -> `==0.13.8`,
ruff `0.17.3` -> `0.17.5`, mcp `>=1.29,<2` -> `>=2` (the mcp-2.x deferral
was consumed: SDK 1.62.0 requires fastmcp>=4 whose fastmcp-slim[client]
pins mcp>=2, making the `<2` cap unsatisfiable; `mcp_server.py` and its
tests migrated to the v2 API), trivy `v0.76.1` -> `v0.76.2`, codeql-action
v4.39.1 -> v4.39.3, harden-runner v2.22.3 -> v2.22.4, docker/login-action
v4.7.0 -> v4.8.0, zizmor `1.31.1` -> `1.32.0`; `pydantic` floated to
2.14.3 in the lock. Full changelog review:
[SDK v1.62.0 feature evaluation](research/sdk-v1.62.0-feature-evaluation.md).
Deferrals: mcp entry removed (adopted); Python 3.15 default and Tauri
3.0.0-alpha where applicable remain.

drawio-desktop `32.6.1` -> `32.6.10` (deb downloaded and sha256-verified).
Base image `debian:13-slim` digest re-pinned to the current tag digest.

## 2026-10-29 update (sdk 1.59.0, uv 0.13.6, drawio-desktop 32.6.1)

sdk `==1.55.1` -> `==1.59.0` (sdk + tools), uv `==0.13.1` -> `==0.13.6`,
pytest `9.1.1` -> `9.2.0`, ruff `0.17.x` -> `0.17.3` (lock), trivy
`v0.76.0` -> `v0.76.1`, codeql-action v4.39.0 -> v4.39.1, harden-runner
v2.22.1 -> v2.22.3, setup-uv v10.3.0 -> v10.3.3, docker/login-action
v4.6.0 -> v4.7.0. Full changelog review:
[SDK v1.59.0 feature evaluation](research/sdk-v1.59.0-feature-evaluation.md).
Deferrals unchanged (mcp 2.x, Python 3.15 default, Tauri 3.0.0-alpha where
applicable); the mcp deferral reason now cites SDK 1.59.0.

drawio-desktop `32.4.1` -> `32.6.1` (deb downloaded and sha256-verified).
Base image `debian:13-slim` digest re-pinned to the current tag digest.

## 2026-10-18 update (sdk 1.55.1, uv 0.13.1)

sdk `==1.54.0` -> `==1.55.1` (sdk + tools), uv `==0.13.0` -> `==0.13.1`,
zizmor `1.30.1` -> `1.31.1`, trivy `v0.75.0` -> `v0.76.0`, codeql-action
v4.38.3 -> v4.39.0. Full changelog review:
[SDK v1.55.1 feature evaluation](research/sdk-v1.55.1-feature-evaluation.md).
Deferrals unchanged (mcp 2.x, Python 3.15 default, Tauri 3.0.0-alpha where
applicable); reasons refreshed to cite SDK 1.55.1.

## Procedure

1. Run `uv run python scripts/check_dependency_updates.py` locally.
2. For each candidate, read the upstream release notes: record used APIs,
   defaults, breaking changes, and the adoption decision in this file.
3. Bump the pin in the same change (pyproject/uv.lock via `uv lock`,
   workflow SHA + comment, or `uvx` pin).
4. Run `verify_all.py --stage fast`.
5. If deferring: add `{name, reason, deadline}` to
   `scripts/dependency_update_deferrals.json`.

## Not covered

- Transitive dependencies (uv.lock is the record; bumps ride direct bumps).
- The wire-tools image digest lock (written only by the publish workflow,
  planned — see `docs/operations.md`).
