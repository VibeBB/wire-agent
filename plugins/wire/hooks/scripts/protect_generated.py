#!/usr/bin/env python3
"""Reject writes to generated harness artifacts and design reports.

Generated files (wire-list.csv, cut-table.csv, bom.*,
harness-diagram.drawio.svg, manifest.json, provenance.json,
design-report.*, kbl.xml, vec.xml) are projections of the contract.
Editing them by hand breaks the input-files-are-truth invariant; they
must be regenerated from the contract.

Only path-bearing arguments decide the verdict: file bodies such as
file_text/new_str may legitimately mention artifact names, so payload
content is never scanned. For the terminal, writes are detected from
shell-level operators (redirects, tee, cp/mv destinations, dd, sed -i, rm,
mkdir, chmod, ...) instead of any mention of a protected path, so
read-only commands like `find` or `grep` on the artifacts are allowed.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
from pathlib import Path
from typing import Any, cast

ARTIFACT_SUFFIXES = (".svg", ".kbl", ".vec")
ARTIFACT_NAMES = (
    "decisions.jsonl",
    "impressions.jsonl",
    "vision-reviews.jsonl",
    "reads.jsonl",
    "insights.jsonl",
    "reconciles.jsonl",
    "song-receipts.jsonl",
    "records-status.json",
    "vision-tool-events.jsonl",
    "image-observations.jsonl",
    "route-plan.drawio.svg",
    "route-plan.png",
    "wire-list.csv",
    "cut-table.csv",
    "bom.json",
    "bom.csv",
    "harness-diagram.svg",
    "harness-diagram.drawio.svg",
    "harness-diagram.drawio",
    "harness-diagram.drawio_lint.json",
    "harness-diagram.png",
    "harness-diagram.jpg",
    "harness-diagram.pdf",
    "harness-diagram.html",
    "kbl.xml",
    "vec.xml",
    "manifest.json",
    "provenance.json",
    "design-report.json",
    "design-report.md",
)
WRITE_TOOLS = {"file_editor", "apply_patch"}
VIEW_ACTIONS = {"view", "read", "undo_edit"}
WRITE_ACTIONS = {"create", "str_replace", "insert", "edit", "write"}
PATH_KEYS = ("path", "file_path", "paths", "target_file", "old_path", "new_path")
COMMAND_SEPARATORS = {"|", "||", "&&", "&", ";", "(", ")"}
WRAPPER_COMMANDS = {
    "sudo",
    "doas",
    "env",
    "nice",
    "time",
    "ionice",
    "taskset",
    "stdbuf",
}
LAST_OPERAND_WRITES = {"cp", "mv", "install", "rsync", "ln", "scp", "cpio"}
ANY_OPERAND_WRITES = {
    "tee",
    "rm",
    "rmdir",
    "touch",
    "mkdir",
    "chmod",
    "chown",
    "chgrp",
    "truncate",
    "shred",
}


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [item for child in cast(dict[str, Any], value).values() for item in _strings(child)]
    if isinstance(value, list):
        return [item for child in cast(list[Any], value) for item in _strings(child)]
    return []


def _path_values(tool_input: dict[str, Any]) -> list[str]:
    values: list[str] = []
    for key in PATH_KEYS:
        if key in tool_input:
            values.extend(_strings(tool_input[key]))
    return values


def _patch_paths(tool_input: dict[str, Any]) -> list[str]:
    prefixes = (
        "*** Update File:",
        "*** Add File:",
        "*** Delete File:",
        "*** Move to:",
        "+++ b/",
        "--- a/",
    )
    patch = tool_input.get("patch")
    paths = _path_values(tool_input)
    if isinstance(patch, str):
        paths.extend(
            line[len(prefix) :].strip()
            for line in patch.splitlines()
            for prefix in prefixes
            if line.startswith(prefix)
        )
    return paths


def _owns_liaison_response(value: str, root: Path) -> bool:
    path = Path(value.replace("\\", "/"))
    if path.parent.name != "liaison" or not path.name.endswith(".ux-response.json"):
        return False
    stem = path.name.removesuffix(".ux-response.json")
    for candidate, field in (
        (path.with_name(f"{stem}.ux-request.json"), "target_agent"),
        (path, "responder"),
    ):
        try:
            candidate = (root / candidate).resolve()
            candidate.relative_to(root.resolve())
            envelope: object = json.loads(candidate.read_text(encoding="utf-8"))
        except (OSError, ValueError, RuntimeError):
            continue
        if isinstance(envelope, dict):
            owner = cast(dict[str, object], envelope).get(field)
            if isinstance(owner, str):
                return owner == "wire"
    return False


def _is_protected(value: str, root: Path) -> bool:
    if _owns_liaison_response(value, root):
        return True
    normalized = value.replace("\\", "/").lower()
    base = normalized.rsplit("/", 1)[-1]
    parts = normalized.strip("/").split("/")
    if base.endswith(".jsonl") or base == "records-status.json":
        return parts[-3:-1] == ["observations", "wire"]
    if base in {
        "manifest.json",
        "provenance.json",
        "design-report.json",
        "design-report.md",
        "bom.json",
        "bom.csv",
    }:
        directory = (root / Path(value.replace("\\", "/"))).parent
        return "wire" in parts[:-1] or (directory / "wire-list.csv").is_file()
    if base in ARTIFACT_NAMES:
        return True
    # Projected artifacts live under an export directory; contract/intake
    # inputs are never protected, so suffixes apply only to generated names.
    return base.endswith(ARTIFACT_SUFFIXES) and base.startswith(("harness-", "kbl", "vec"))


def _is_artifact_write(payload: dict[str, Any], root: Path) -> bool:
    tool_name = payload.get("tool_name")
    if tool_name not in WRITE_TOOLS:
        return False
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict):
        return False
    tool_input = cast(dict[str, Any], tool_input)
    if tool_name == "apply_patch":
        return any(_is_protected(value, root) for value in _patch_paths(tool_input))
    if not any(_is_protected(value, root) for value in _path_values(tool_input)):
        return False
    action = tool_input.get("command") or tool_input.get("action")
    if isinstance(action, str):
        if action in VIEW_ACTIONS:
            return False
        if action in WRITE_ACTIONS:
            return True
    return any(key in tool_input for key in ("file_text", "new_str", "content", "insert_text"))


def _operands(tokens: list[str]) -> list[str]:
    return [token for token in tokens if not token.startswith("-")]


def _command_name(token: str) -> str:
    return token.rsplit("/", 1)[-1]


def _terminal_write_target(command: str, root: Path) -> str | None:
    try:
        tokens = shlex.split(command, posix=True)
    except ValueError:
        tokens = command.split()
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if token in COMMAND_SEPARATORS:
            i += 1
            continue
        if token in {">", ">>", "1>", "1>>", "2>", "2>>", "&>", "&>>"}:
            if i + 1 < len(tokens) and _is_protected(tokens[i + 1], root):
                return tokens[i + 1]
            i += 2
            continue
        redirect = re.match(r"^(\d*|&)>(>?)([^&].*)?$", token)
        if redirect is not None:
            target = redirect.group(3) or (tokens[i + 1] if i + 1 < len(tokens) else "")
            if _is_protected(target, root):
                return target
            i += 2 if not redirect.group(3) else 1
            continue
        name = _command_name(token)
        if name in WRAPPER_COMMANDS:
            i += 1
            while i < len(tokens) and "=" in tokens[i] and not tokens[i].startswith("-"):
                i += 1
            continue
        if name == "dd":
            j = i + 1
            while j < len(tokens) and tokens[j] not in COMMAND_SEPARATORS:
                if tokens[j].startswith("of=") and _is_protected(tokens[j][3:], root):
                    return tokens[j][3:]
                j += 1
            i = j
            continue
        if name == "sed":
            j = i + 1
            args: list[str] = []
            in_place = False
            while j < len(tokens) and tokens[j] not in COMMAND_SEPARATORS:
                if tokens[j] == "-i" or tokens[j].startswith("-i"):
                    in_place = True
                else:
                    args.append(tokens[j])
                j += 1
            if in_place:
                for operand in _operands(args):
                    if _is_protected(operand, root):
                        return operand
            i = j
            continue
        if name in LAST_OPERAND_WRITES or name in ANY_OPERAND_WRITES:
            j = i + 1
            args = []
            while j < len(tokens) and tokens[j] not in COMMAND_SEPARATORS:
                args.append(tokens[j])
                j += 1
            operands = _operands(args)
            if name in LAST_OPERAND_WRITES:
                operands = operands[-1:] if operands else []
            for operand in operands:
                if _is_protected(operand, root):
                    return operand
            i = j
            continue
        i += 1
    return None


def _is_terminal_write(payload: dict[str, Any], root: Path) -> str | None:
    if payload.get("tool_name") != "terminal":
        return None
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict):
        return None
    tool_input = cast(dict[str, Any], tool_input)
    command = tool_input.get("command")
    if not isinstance(command, str):
        return None
    return _terminal_write_target(command, root)


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, OSError) as exc:
        print(f"invalid hook input: {exc}", file=sys.stderr)
        return 2
    if not isinstance(payload, dict):
        print("invalid hook input: not an object", file=sys.stderr)
        return 2
    payload = cast(dict[str, Any], payload)
    root = Path(
        str(payload.get("working_dir") or os.environ.get("OPENHANDS_PROJECT_DIR") or ".")
    ).resolve()
    if _is_artifact_write(payload, root):
        print(
            "generated artifacts (wire-list/cut-table/bom/diagram,"
            " design-report.json) are projections of the contract;"
            " regenerate them via wire_author or `python -m wire author`,"
            " never edit them directly",
            file=sys.stderr,
        )
        return 2
    target = _is_terminal_write(payload, root)
    if target is not None:
        print(
            f"generated artifacts may not be written through the terminal: {target}",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
