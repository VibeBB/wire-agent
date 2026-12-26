# Operations

## AgentCanvas MCP workspace binding

Every MCP tool call requires the absolute path of a workspace registered in
`$HOME/.openhands/workspaces.json` by default. Custom deployments can set
`OH_PERSISTENCE_DIR` in the broker process through operator-controlled
configuration; the bundled MCP configuration does not expand it from
conversation secrets. The registry includes registered projects within the
state's `agent-canvas/workspaces` directory.
The launcher rejects missing, unregistered,
parent and symlink paths. The Docker worker binds only that workspace.
This binding is not authenticated per conversation: the model can name any
registered workspace. Do not register workspaces that this agent must not access.

## SBOM attestations

`publish-wire-images.yml` generates and attests a package-level SPDX-2.3 SBOM
for the published tools digest and uploads the full Syft SBOM as a 90-day
workflow-run artifact. The returned attestation URL is stored as
`sbom_attestation`; `locked-image-check.yml` verifies it when present and
warns while continuing when it is absent.
The attested SBOM omits file entries and relationships involving files to
stay below the 16 MiB limit.

## Verification stages

`scripts/verify_all.py` is the source of truth for verification stages;
enumerate with `--list`.

| Stage | Purpose |
| --- | --- |
| `docs` | markdown/link/ADR-index checks + `git diff --check` — doc-only changes |
| `fast` | `uv sync --locked`, ruff, format, pyright strict, pytest, docs — before every PR |
| `standard` | fast + plugin-load check + E2E authoring round-trip — contract or gate changes |

```bash
uv sync
uv run python scripts/verify_all.py --stage docs
uv run python scripts/verify_all.py --stage fast
uv run python scripts/verify_all.py --stage standard
```

pytest runs `-n auto --dist loadgroup` by default; `uv run pytest -n 0` for
single-test debugging. Parallel and sequential runs must produce identical
verdicts and artifact hashes.

### Partial runs

`--list` dumps each stage's commands as JSON. Run only the slice you touched
instead of a full stage — the groups are `lint`, `unit`, and `docker`
(standard/drawio stages):

```bash
uv run python scripts/verify_all.py --stage fast --group lint
uv run python scripts/verify_all.py --stage fast --match test_gates
uv run python scripts/verify_all.py --stage standard --group docker
```

CI uses the same flags for its matrix legs, so a local partial run reproduces
a failing check exactly. Run the full `fast` stage before submitting.

## Dependency policy

PyPI dependencies are pinned in `pyproject.toml` and `uv.lock`. The
pinned OpenHands SDK version is `1.54.0` — the same pin as the sibling
plugins so a merged conversation sees one SDK. Diagram rendering and
all raster/PDF/SVG/HTML exports run the unmodified `drawio-desktop`
binary (`draw.io`) under `xvfb-run`, plus `fonts-ipafont` for CJK
coverage — installed in `docker/wire-tools.Dockerfile` from the
pinned, sha256-verified upstream `.deb` (`DRAWIO_DESKTOP_VERSION` /
`DRAWIO_DESKTOP_SHA256` ARGs) and invoked as a subprocess behind an
adapter, keeping Electron's code out of the import set; without it the
export fails closed — a missing drawio produces no partial diagram
artifact. When adding or removing a
dependency, update the checker targets in
`scripts/check_dependency_updates.py` and this document in the same change.
The weekly `check-dependency-updates` workflow reports candidates to a
"Dependency update check report" issue; deferrals are recorded with reason
and re-check deadline in `scripts/dependency_update_deferrals.json`. Fetch
failures are reported as unknown and keep the issue open until they resolve.
The checker covers: PyPI direct/dev pins against `uv.lock`, lock-file
transitive drift, the uv required-version, GitHub Actions `uses:` SHA pins
(including subpath actions such as `github/codeql-action/upload-sarif`,
which share the parent repo's tags), `uvx` tool pins, direct-download pins
inside workflows (the actionlint release tarball version + sha256, the
sha256-verified zizmor wheel, and `version:` inputs on aquasecurity
actions), Dockerfile ARG pins, the Docker base image tag, in-workflow
`git clone --branch` pins, and the CPython minor line.

## Vision support

Diagram review and photo intake are L2 aids. When the conversation model
is vision-capable, `FileEditorTool` sends raster renders
(`harness-diagram.png/.jpg`, pinout photos, manufactured-product photos)
to it directly. When it is not, wire-review and wire-brief declare the
builtin `inspect_image_with_vision` tool, which consults a saved
vision-capable LLM profile (`LLMProfileStore`, e.g. saved via
`store.save("vision", LLM(model="..."))` or the canvas settings UI). If
no vision-capable profile exists the agents skip vision rather than
guess — no degradation of gate authority either way. Workspace renders
reach the model inline from `wire_author`/`wire_drawio` or through
`wire_view_image`; see [records-and-vision.md](records-and-vision.md).

`python -m wire drawio` proxies the full `drawio -x` surface; the MCP
`wire_drawio` tool accepts rendering flags but takes paths only through its
workspace-scoped path arguments; see `plugins/wire/commands/export.md` for the flag cheat sheet
(layer selection, `--size page` print PDFs, `-u` uncompressed XML,
`--theme`, `--layout`).

## Intake attachments and evidence binding

User-attached images are materialized to `<workspace>/intake/attachments/`
by the `intake-attachments` hook (session_start, user_prompt_submit, stop;
ADR-0005). The hook scans the agent-canvas event store
`~/.openhands/agent-canvas/dev_conversations/<session_id>/events/` —
override with `$WIRE_AGENT_EVENTS_DIR` — decodes each `data:` image to
`<sha256[:12]>.<ext>`, and appends provenance to `manifest.jsonl`; the
output dir is overridable via `$WIRE_INTAKE_ATTACHMENTS_DIR`. When the
events directory is unreachable (remote runtimes) the hook exits quietly
and the fallback is dropping files into `intake/` manually. `Assumption`
and `OpenQuestion` records may bind such a file with an `evidence` field
(`kind`, `path`, `sha256`, `note`); `check_intake` verifies existence and
hash — fail-closed, same as the `contract_sha256` binding.

## OpenHands runtime surfaces

Runtime policy surfaces that the plugin declares but the host executes:

- `permission_mode: never_confirm` on every wire sub-agent. The SDK's
  task path (`openhands-tools` `task/manager.py`, verified 1.49.5 and
  upstream `main`) never attaches a `security_analyzer` to the child
  `LocalConversation`, so `confirm_risky` saw every action as `UNKNOWN`
  and auto-resumed — zero gating plus status churn. `never_confirm`
  declares the real behavior; revisit if the SDK propagates the parent's
  analyzer.
- `model:` resolves through `LLMProfileStore` (`~/.openhands/profiles/`).
  Authoring sub-agents (wire-brief, wire-design) use `vibebb-author`;
  wire-review uses `vibebb-review`. A missing profile raises `ValueError`
  at task spawn, so the `session_start` hook
  `hooks/scripts/ensure_llm_profiles.py` clones the conversation's
  `active_profile` into `vibebb-author.json`/`vibebb-review.json` when
  they are absent — edit those files afterwards to route the authoring
  or review lane at a different model. To fall back to the conversation
  model, set `model: inherit` locally.
- Secrets: `${VAR}` / `${VAR:-default}` in `mcp_config` expands through
  the conversation `SecretRegistry` before env, and `wire_launcher.py`
  forwards `OPENHANDS_*`/`WIRE_*` env into the tools container — a
  canvas-registered `WIRE_*` secret reaches `wire_*` tool code
  end-to-end. Bash commands also receive registry values when the key
  name appears in the command text.
- The tools container runs as the host uid, whose home does not exist
  inside the image: the launcher pins `HOME`/`TMPDIR`/`XDG_*` to `/tmp`
  instead of forwarding the host values so fontconfig, ezdxf and other
  cache-writing tools work. Source/image resolution still consults both
  `$HOME` and the account's real home for the OpenHands extension cache,
  so a `HOME` override applied to the container does not blind the
  launcher to `~/.openhands/cache/extensions/wire-agent-*`.
- The `safety-rail` `pre_tool_use` hook (`hooks/scripts/safety_rail.py`)
  denies a deterministic denylist on terminal commands: root/home `rm
  -rf`, block-device writes, power commands, and the git operations the
  working agreement bans. It is advisory depth — not a security
  analyzer — and passes everything it does not positively recognize.
- `.openhands/memory/MEMORY.md` seeds the project-tier persistent
  memory loaded when the host enables `AgentContext(load_memory)`
  (canvas "Settings > Agent Context"). The agent maintains the index;
  keep the seed to durable facts only.
- `StuckDetector` is on by default for every conversation including
  task sub-agents; `max_iteration_per_run` remains the repo-side bound.

## Releases

- Run `git ls-remote --exit-code --tags origin refs/tags/vX.Y.Z` with the
  intended version. Continue only if it finds no tag (exit status 2).
  If the tag exists, choose another version; if the lookup fails, resolve
  the error before proceeding.
- On a branch from `main`, run `uv run python scripts/bump_version.py X.Y.Z`
  locally with the new version. This updates the plugin manifest, package,
  skill frontmatter, and lockfile. Open a PR for the version changes and
  merge it after the required checks and any required reviews.
- From a verified `main` commit, push an unsigned `vX.Y.Z` tag matching
  the version files. No digest-lock PR is needed.
- The tag workflow resolves the exact public SHA-tagged tools candidate or
  an ancestor with identical image inputs. A candidate must carry
  provenance from **Publish wire images** on `main`, issued after its
  gates. If publication is still running, wait for it and use **Re-run
  failed jobs**. If no eligible candidate exists, investigate the image
  publish on `main`; the release does not fall back to `:latest`.
- `release.yml` checks the tag, candidate provenance, and `production`
  settings before verification, install smoke, and packaging. It writes
  the verified digest into the plugin ZIP and uses it to build the sample
  ZIP. Production must have reviewers, no administrator bypass, and only
  the `v*` deployment tag policy. After approval, the workflow rechecks
  the candidate and ZIPs, promotes the same digest, and publishes the
  GitHub Release. Tag releases in version order: an older tag cannot roll
  back `:latest`.
- An existing GitHub Release blocks publication before GHCR promotion.
  If an interrupted run left an unpublished draft for the tag, delete the
  draft (even if it has partial assets), keep the tag, and choose **Re-run
  failed jobs**. If already published, do not change it or rerun the publish
  job: verify the assets and checksums, and publish a new patch if needed.
- The release writes a fresh candidate lock into its build checkout and
  the plugin ZIP. Source installs and the scheduled locked-image checks
  still use the checked-in development pins. Install from the release ZIP
  to use the tools digest selected for that version.
- `publish-wire-images.yml` builds the public
  `ghcr.io/vibebb/wire-tools:<sha>-tools` candidate on main image-input
  changes and on manual dispatch from `main`. It does not push stable tags
  or open a PR. Its PR and `dry_run` rehearsals run the build, Trivy,
  SBOM, and smoke checks locally without publishing or attesting.
- `locked-image-check.yml` (main pushes, weekly, and manual dispatch)
  validates the image lock, prewarms the pinned tools image through
  `wire_launcher.py`, runs `doctor` and the shipped authoring example, and
  verifies available provenance and SBOM attestations. Existing pins without
  attestation metadata warn and continue. Emitted design reports are uploaded
  as a run artifact, including on smoke failure.

## CI

- `ci.yml` runs on pushes to main, pull requests, merge groups,
  `workflow_call`, and `workflow_dispatch`. Jobs are verify
  (Python 3.12/3.13), plugin-load
  against the pinned SDK, and a container smoke check when the tools image
  changes. The e2e and dockerfile-lint jobs are gated on the `changes`
  job's code-scope output, so docs-only pull requests skip them.
- `workflow-lint.yml` runs actionlint 1.7.12 and zizmor on every pull
  request, dispatched run, main push touching `.github/**`, and weekly;
  SARIF uploads to code scanning. zizmor runs from a sha256-verified
  wheel download (not an unpinned `uvx` fetch), with `GH_TOKEN` online
  audits except on `bot/update-image-digests-*` branches where it runs
  `--offline` because the branch may be deleted mid-run. A separate gate
  step fails the job on any SARIF result. `.github/actionlint.yaml` declares the
  `ubuntu-26.04` runner label so other unknown labels remain lint errors.
  Every `uses:` entry is pinned to a 40-character SHA with a `# vX.Y.Z`
  comment; checkout uses `persist-credentials: false` except in the image
  publish job (the lock-update PR needs push credentials); every job sets
  `timeout-minutes`.
- `dependency-review.yml` (shared) requires the repository's Dependency
  graph setting to be enabled (Settings → Advanced Security); the job
  fails with "Dependency review is not supported on this repository"
  otherwise — a one-time repo-settings prerequisite the workflow cannot
  self-check.
- `dependabot.yml` monitors GitHub Actions and Docker dependencies weekly,
  with seven-day cooldowns and GitHub Actions updates grouped together. The
  uv ecosystem is intentionally excluded (Dependabot's bundled uv cannot
  satisfy `[tool.uv] required-version`), so Python dependency updates stay
  covered by the weekly check-dependency-updates.yml report.

## Git

English commit messages. No `git add .`, no amend, no `--no-verify`, no
force push, no direct pushes to main, no destructive reset/clean/checkout.
Do not commit generated `out/` artifacts, secrets, or environment files.
Split dependent changes into bottom-up stacked PRs.

## Launcher-side verification

API/tag installs and Release ZIP installs download the same per-version
`wire-tools-image.json` and Sigstore bundle. The launcher verifies the
manifest against the public Sigstore trust root, the Wire Release workflow,
and the version's tag and commit before using the pin, even when Docker
already has the image. This requires GitHub CLI and network access, but no
GitHub login. Installations cannot select an image or source override.
For an unreleased branch install, opt into MCP fallback from a trusted host
administrator shell (not from an agent conversation):

```sh
sudo install -d -o root -g root -m 0755 /etc/vibebb
sudo install -o root -g root -m 0644 /dev/null /etc/vibebb/wire-development-checkout
```

Keep this directory outside all registered workspaces. The launcher accepts
only a regular, root-owned marker under root-owned directories, with no
group/other write permissions. The operating system's `/etc` alias is
resolved, but the marker and `vibebb` directory cannot be symlinks. The
opt-in does not use MCP environment interpolation. To disable it, remove the marker and
restart the MCP conversation. For CLI commands, continue to set
`WIRE_DEVELOPMENT_CHECKOUT=1` in the launcher's environment instead.

Only a 404 on the release manifest permits the fallback. The launcher
requires the bundled digest, a cached checkout matching the installed
revision, and a valid publisher attestation before using even a cached
image. The matching Python source is mounted read-only. An invalid release
or missing bundle fails closed.

`WIRE_VERIFY_ATTESTATION` accepts `auto` (the default), `require`, or `off`
only for development checkouts. A detached development checkout must set
`WIRE_DEVELOPMENT_CHECKOUT=1`. The launcher checks the lock entry
and publisher workflow before inspecting or pulling the development image.
`auto` prints one note and skips for an image override, missing attestation,
or missing `gh`. When GitHub login is unavailable, the launcher obtains the
public Sigstore bundle from GHCR and verifies it against the pinned digest,
repository, and publisher; a verification failure or timeout prevents use of
the image. `require` makes skip conditions errors,
while `off` never verifies development locks. A `--warn` doctor does not pull.

## Container hardening

Three layers were adopted after a comparative evaluation of Lynis,
`docker build --check`, Trivy, Grype, Dockle, and hadolint:

- **Dockerfile lint** (`dockerfile-lint` job in `ci.yml`): hadolint
  v2.15.1 via `hadolint-action` v3.5.0 plus `docker build --check`
  (BuildKit built-in). `.hadolint.yaml` allows only docker.io and
  ghcr.io registries and waives DL3008 (exact deb pins rot when archives
  drop them; downloaded tools are already version+sha256 pinned) and
  DL3066 (the `wire` account is intentionally named, uid 1000).
- **Image scan on publish** (`publish-wire-images.yml`): the build
  pushes only the immutable `<sha>-tools` tag. Trivy v0.75.0
  via `trivy-action` v0.36.0 then scans the pushed digest for
  CRITICAL/HIGH fixable vulnerabilities, secrets, and misconfiguration —
  a full JSON report first (always produced, even when the gate fails),
  then the gated SARIF scan (`exit-code 1`) uploaded to code scanning
  (`category: trivy-wire-tools`). The publisher attests provenance after
  the gates pass; only the separate, approved tag release can promote
  that digest to a version tag and `:latest`. The action is SHA-pinned and
  `version:` is explicit — the
  March 2026 Trivy supply-chain compromise made both non-negotiable.
- **Weekly audit** (`container-audit.yml`, Mondays 03:17 UTC): resolves the
  promoted `:latest` alias to a digest and verifies its build provenance
  from the main-branch image publisher. It fails if the alias or provenance
  is missing rather than falling back to the development lock. The audit
  pulls and scans that immutable digest with a fresh
  vulnerability DB (new CVEs against the frozen image), runs the Docker
  CIS compliance report, runs an informational in-image Lynis 3.1.7
  audit (cloned at tag `3.1.7` then checked out detached at the pinned
  commit `2e99f92265760b73fd6b139868eb8d4116624030`), aggregates
  `container-hardening.json` (artifact), and maintains a persistent
  "Container hardening report" issue edited in place (`--state all`
  lookup so the newest open *or* closed issue is reused). A new issue
  is created only when the gate has fixable HIGH/CRITICAL findings to
  track; an open issue closes when the gate reaches zero and a closed
  one reopens if they return — a green run with no existing issue
  writes nothing, so it never does the create+close dance. A
  `workflow_dispatch` `dry_run` input runs every scan and the report
  while skipping the issue write. The report tracks the unfixed
  CRITICAL/HIGH counts so the accepted exposure is visible between
  weekly runs. The Lynis Hardening Index is recorded as a trend metric
  only — its denominator shifts with container-skipped tests, so it
  never gates. The CIS aggregator (`scripts/container_hardening_report.py`)
  walks `Results` recursively for `MisconfSummary` nodes and fails the
  step when zero checks were evaluated, so dead telemetry cannot
  masquerade as coverage; the scan itself retries once keyed on that
  payload check rather than the exit code. All scans share a weekly
  `actions/cache` Trivy DB keyed `cache-trivy-<ISO year>-W<week>`
  (`TRIVY_CACHE_DIR` under `$RUNNER_TEMP`); this job owns the save and
  `publish-wire-images.yml` restores the same key read-only. The full
  scan skips vendored `boto3`/`googleapiclient` data files that produced
  ~620 zero-failure misconfig targets.

Not adopted, with reasons: `lynis audit dockerfile` (~6 greps, frozen
since 2018, subset of hadolint, hardening index always 1);
Dockle (v0.4.15 stale; its CIS-derived checks are covered by Trivy's
`--compliance docker-cis` report); Grype (equivalent for the SBOM path,
kept as fallback); checkov (redundant third linter); `cisofy/lynis`
Docker image (does not exist — Lynis runs from a pinned git clone);
non-root USER enforcement and HEALTHCHECK enforcement (CI tools images —
deferred policy decisions).

Changelog evaluation for the adopted pins is in the introducing PR.
Suppressions: `.hadolint.yaml` waivers above; `.trivyignore` holds
time-boxed finding IDs — entries must carry an `exp:` date and a
rationale line here when added.

The uv-managed CPython's bundled `pip` payload (vendored urllib3,
msgpack, setuptools — never invoked; dependencies install via `uv` and
the shipped venv is pip-less) is stripped in the `uv python install`
layer, so the publish gate stays clean without `.trivyignore` waivers.

The weekly audit runs Lynis as container root (`--user 0`) with the
committed `docker/lynis-container.prf` profile, which skips tests that
are inapplicable inside a container (kernel/systemd/mounts/storage/
network/PAM/accounting are governed by the runtime flags below, not the
image fs). The profile raises the Hardening Index from ~58 to ~70 and
reduces the suggestion list to image-actionable items; remaining
suggestions are fixed in the Dockerfile (`UMASK 027` in login.defs) or
silenced only with a documented reason. Because the tightened umask
makes Lynis write its report and log 0640 root-owned, the audit step
`chmod 644`s both files so the runner-side grep can read the index.

`wire_launcher.py` applies the runtime-hardening flags the container
profile defers to: `--network none`, `--user uid:gid`,
`--cap-drop ALL`, `--security-opt no-new-privileges`. A `--read-only`
root filesystem stays an optional hardening for callers that supply
tmpfs for tools that need scratch space.

### CIS baseline

The Trivy CIS compliance scan reports `DS-0002` (image runs as root) and
`DS-0026` (no `HEALTHCHECK`) on every tools image. Both are waived with
`exp:` entries in `.trivyignore`: these are CI build/tool containers, not
deployed services — workflows that need a non-root UID already run the
image with `docker run --user`, and batch tooling has no health endpoint
to probe. The waivers renew or get re-fixed by Dockerfile changes when
they lapse.

## CI runner network auditing

Every job in the repo-specific workflows starts with
`step-security/harden-runner` in audit-only mode (the five shared
workflows stay byte-identical to the family canon and are not modified
locally). It observes network egress without blocking requests; per-run
insights are available in the GitHub Actions job summary.

## Candidate image verification

The candidate's public SHA tag is only a locator. Release verifies its
digest, source commit, and publisher workflow provenance before trusting it.
Candidate publication never updates the checked-in development pins.

SPDX generation prefers the GHCR registry source, writes temporary data under
the runner's temporary directory, and disables file metadata. The publisher
removes file entries and relationships involving files to produce the
package-level SPDX-2.3 SBOM. A guard reports disk space and the attested SBOM
size after transformation and fails above 16 MiB; the full Syft SBOM is
uploaded as a 90-day workflow-run artifact.

## Python canary promotion policy

The `3.15` canary leg in `ci.yml` is advisory: step-level
`continue-on-error` converts its failure into a `::warning::` signal so a
forward-incompatible interpreter never blocks the gate chain. Promote it
to a required matrix leg only when all of these hold:

1. The interpreter is a stable release — release candidates and earlier
   pre-releases stay advisory.
2. Every required dependency publishes wheels carrying the new ABI tag.
   The blockers seen so far are `cadquery-ocp-novtk` (no `cp315` wheels)
   and PyO3-based transitive pins such as `fastuuid` via the OpenHands
   SDK. The leg detects the landing itself: it goes green once wheels
   exist.
3. Three consecutive green runs on main — weekly or push-triggered runs
   with no canary `::warning::` in their logs.

Promotion moves `3.15` into the required version list and drops the
`continue-on-error`/`::warning::` reporting step; record the adoption in
`docs/dependency-updates.md` where that file exists, otherwise in this
section. A regression after promotion is handled like any main CI
failure — the leg does not silently revert to advisory.

## Settings-level posture (recorded decisions)

The following live in repository Settings rather than code; they are
intentional for the solo-maintainer bot-merge workflow and are recorded
here so audits do not re-flag them:

- Branch protection does not require approving reviews, code owners, or
  "apply to administrators": automated merges of Devin PRs
  rely on the required checks, so required approvers would
  only add friction to a pipeline that already gates on the required-check
  set. OpenSSF Scorecard reports this as Branch-Protection 3 and
  Code-Review 0; that is the recorded trade-off, not an oversight.
- The Dependency graph must stay enabled for `dependency-review.yml` to
  evaluate pull requests.
- Before the first production release, check that the GHCR package grants
  this repository write access and repository
  artifact retention allows the release artifacts' 35-day retention.
  Only a version tag can trigger the build and install-smoke release path.

## Dependency update sweep procedure

When sweeping dependencies to latest releases:

1. Refresh `EXPECTED` hashes from the repo's actual canonical files
   (`sha256sum`); never copy a value from another repo.
2. Regenerate every lockfile (`uv.lock` plus language-specific locks).
3. Grep the whole repo for the previous version literals to catch a
   second hardcoded copy outside the checker's covered files.
4. Verify heavyweight pins end-to-end (download the artifact and run it);
   "latest" is not always adoptable.
5. Newly fixable Debian CVEs can land between PR CI and the publish
   gate; done means post-merge publish and CI runs are green.

- 2026-10-29: Added a `pull_request` dry-run rehearsal to
  `publish-wire-images.yml` and `scripts/trivy_gate_triage.py`.
- 2026-10-29: Added `scripts/lint_workflows_local.sh`, which runs
  the same pinned actionlint + zizmor checks as workflow-lint.yml locally
  before pushing workflow edits.

- 2026-11-14: Added `jsonschema>=4` as a runtime dependency.
  `src/wire/mcp_server.py` uses `Draft202012Validator` to restore the
  mcp 1.x request-layer inputSchema validation that mcp 2.x dropped —
  `call_tool` validates `arguments` against the tool's `input_schema`
  and returns an `Input validation error` `CallToolResult` on failure.
  The checker covers it as a direct PyPI dependency; no checker change
  needed.

- 2026-11-29: Dependency sweep. sdk/tools `==1.63.1` -> `==1.64.1`, uv `==0.13.9`
  -> `==0.13.10`, zizmor `1.32.0` -> `1.33.1`, codeql-action v4.39.5,
  anchore/sbom-action v0.24.4 where used. Repo-specific updates: packaging 26.3 -> 26.4.
  Full changelog review:
  [SDK v1.64.1 feature evaluation](research/sdk-v1.64.1-feature-evaluation.md).

- 2026-11-30: Dependency sweep. sdk/tools `==1.64.1` -> `==1.65.0`;
  Python lockfiles regenerated with current compatible transitive versions.
  Full changelog review:
  [SDK v1.65.0 feature evaluation](research/sdk-v1.65.0-feature-evaluation.md).

- 2026-12-10: Dependency sweep. sdk/tools `==1.66.0` -> `==1.67.0`,
  codeql-action v4.39.5 -> v4.39.6; Python lockfiles regenerated without a
  broad transitive upgrade.
  Full changelog review:
  [SDK v1.67.0 feature evaluation](research/sdk-v1.67.0-feature-evaluation.md).

- 2026-12-26: Dependency sweep. mcp `2.3.0` -> `2.4.1`, harden-runner `v2.24.0` -> `v2.24.1`, and Python lockfiles were regenerated with uv 0.14.0, including checker-visible transitive maintenance updates. Heavyweight external artifacts were downloaded and hash-verified before pinning. The dependency checker reports zero non-deferred outdated rows after the sweep. Full changelog review: [dependency sweep 2026-12-26](research/dependency-sweep-2026-12-26.md).
  Repo-specific updates: drawio-desktop `32.8.8` -> `33.0.9`.

- 2026-12-18: Dependency sweep. sdk/tools `==1.67.0` -> `==1.73.1`,
  uv `==0.13.13` -> `==0.14.0`, pytest-xdist `3.8.0` -> `3.9.0`,
  ruff `0.17.6` -> `0.17.8`, and codeql-action v4.39.6 -> v4.39.7.
  Python lockfiles were regenerated with uv 0.14.0, including checker-visible
  transitive maintenance updates.
  The dependency checkers now parse uv dry-run update lines from stderr as well
  as stdout because uv 0.14.0 emits those lines on stderr; this keeps the
  transitive-drift surface exhaustive.
  Full shared changelog review:
  [SDK v1.73.1 feature evaluation](research/sdk-v1.73.1-feature-evaluation.md).
  Repo-specific update: drawio-desktop `32.8.0` -> `32.8.8`. The
  32.8.8 notes state that all desktop/core changes from 32.8.0 through
  32.8.8 are included. Adopted implicitly are Electron 45.7.0/security-fuse
  updates, relative-path and missing-file CLI handling fixes, CLI export and
  layout fixes, rotation/grid/export/print fixes, and the upstream regression
  coverage. Company/managed configuration is available but not adopted because
  the harness runs drawio only as a pinned export subprocess. No output size,
  framing, format, or CLI argument change is made.

2026-12-18 publish-cache hardening: the tools-image publish build now passes a
per-run `SECURITY_UPDATE_CACHE_BUSTER` build argument and the Dockerfile uses it
in the final apt security-refresh layer. This preserves cache reuse for heavy
toolchain/dependency layers while preventing a stale cached apt layer from
hiding security fixes that were published after the pinned base digest. Local
builds keep the deterministic `local` default.
