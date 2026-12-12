"""Static contracts for platform CI and release-bundle smoke tests."""

from __future__ import annotations

import fnmatch
import functools
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from src.compiler.python.abi.generated import TARGET_ROWS

REPO = Path(__file__).resolve().parents[3]
if str(REPO / ".github" / "ci") not in sys.path:
    sys.path.insert(0, str(REPO / ".github" / "ci"))

from local import LocalJobs, LocalPasses
from tiers import MANIFEST as TIER_MANIFEST
from tiers import TierManifest

WORKFLOWS = REPO / ".github/workflows"
UPLOAD_ARTIFACT = "actions/upload-artifact@043fb46d1a93c77aae656e7c1c64a875d1fc6a0a"
# Every repository that takes local passes reads them through this one workflow, pinned by commit.
LOCAL_PASSES = "schiffy91/ci-local/.github/workflows/local-passes.yml@46bebec22a3affc1be02f115640488afdbbcf31a"
SETUP_NODE = "actions/setup-node@48b55a011bda9f5d6aeb4c2d9c7362e8dae4041e"
SKIP_REPORTS = "build/skip-report*.json"

# Example changed paths for the plan cases. Each is a tracked file
# (`test_every_example_changed_path_is_tracked`): a case that names a path the
# repository no longer has keeps passing against a selector that is just as stale.
MACOS_GUI_SOURCE = "src/stdlib/UI/Native/MacOS/MacOSWindow.btrc"
LINUX_GUI_SOURCE = "src/stdlib/UI/Native/Linux/PortalFilePicker.btrc"
GUI_README = "src/stdlib/UI/Native/README.md"
CANVAS_SOURCE = "src/stdlib/UI/Canvas/Element.btrc"
HTTP_SOURCE = "src/stdlib/Net/HTTP/HTTPClient.btrc"
LINUX_AUDIO_SOURCE = "src/stdlib/Media/Audio/Linux/KernelPcm.btrc"
IMAGE_SOURCE = "src/stdlib/Media/Image/EncodedImage.btrc"
EXAMPLE_CHANGED_PATHS = (
    MACOS_GUI_SOURCE,
    LINUX_GUI_SOURCE,
    GUI_README,
    CANVAS_SOURCE,
    HTTP_SOURCE,
    LINUX_AUDIO_SOURCE,
    IMAGE_SOURCE,
)


def _workflow(name: str) -> str:
    return (WORKFLOWS / name).read_text(encoding="utf-8")


def _workflow_paths() -> list[Path]:
    return sorted((*WORKFLOWS.glob("*.yml"), *WORKFLOWS.glob("*.yaml")))


def _code(text: str) -> str:
    """Drop YAML comment lines, so prose about a command never counts as one."""
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))


def _job(workflow: str, name: str) -> str:
    match = re.search(
        rf"(?ms)^  {re.escape(name)}:\s*$.*?(?=^  [a-zA-Z0-9_-]+:\s*$|\Z)",
        workflow,
    )
    assert match is not None, f"workflow has no {name!r} job"
    return match.group()


def _step_containing(job: str, needle: str) -> str:
    lines = job.splitlines()
    needle_index = next((index for index, line in enumerate(lines) if needle in line), None)
    assert needle_index is not None, f"job has no step containing {needle!r}"
    starts = [index for index, line in enumerate(lines[: needle_index + 1]) if line.startswith("      - ")]
    assert starts, f"{needle!r} is not inside a workflow step"
    start = starts[-1]
    end = next(
        (index for index, line in enumerate(lines[start + 1 :], start + 1) if line.startswith("      - ")),
        len(lines),
    )
    return "\n".join(lines[start:end])


def _jobs(workflow: str) -> dict[str, str]:
    jobs = workflow.split("\njobs:\n", 1)[1]
    return {name: _job(workflow, name) for name in re.findall(r"(?m)^  ([a-zA-Z0-9_-]+):\s*$", jobs)}


def _steps(job: str) -> list[str]:
    lines = job.splitlines()
    starts = [index for index, line in enumerate(lines) if line.startswith("      - ")]
    # A job that calls a reusable workflow has no steps.
    ends = [*starts[1:], len(lines)] if starts else []
    return ["\n".join(lines[start:end]) for start, end in zip(starts, ends, strict=True)]


def _make_rules() -> str:
    """Every rule make reads: the root Makefile, then the CI fragment its last line includes."""

    root = (REPO / "Makefile").read_text(encoding="utf-8")
    assert root.rstrip().endswith("\ninclude .github/ci/ci.mk")
    return root + (REPO / ".github/ci/ci.mk").read_text(encoding="utf-8")


def _makefile_recipe(makefile: str, rule: str) -> str:
    match = re.search(rf"(?ms)^{re.escape(rule)}:.*?(?=^\S|\Z)", makefile)
    assert match is not None, f"Makefile has no {rule!r} rule"
    return match.group()


def _assert_archive_upload(job: str, archive: str) -> None:
    upload = _step_containing(job, UPLOAD_ARTIFACT)
    assert archive in upload
    assert f"{archive}.sha256" in upload
    assert "if-no-files-found: error" in upload


def _assert_linux_archive_smoke(job: str, target: str) -> None:
    archive = f"dist/btrcc-{target}.tar.gz"
    assert archive in job
    assert "tar -xzf" in job
    assert re.search(rf'compiler="\$[a-z_]+/btrcc-{re.escape(target)}/bin/btrcc"', job)
    assert f"dist/btrcc-{target}/bin/btrcc" not in job
    assert "unset BTRC_HOME" in job
    assert 'actual_stdlib=$(cd "$run" && "$compiler" --stdlib-dir)' in job
    assert 'test "$actual_stdlib" = "$expected_stdlib"' in job
    assert '(cd "$run" && "$compiler" "$source")' in job
    assert 'cmp "$run/program.stdout" "$expected"' in job
    _assert_archive_upload(job, archive)


def test_every_workflow_action_reference_is_pinned_to_a_commit() -> None:
    workflows = (*WORKFLOWS.glob("*.yml"), *WORKFLOWS.glob("*.yaml"))
    for workflow in workflows:
        for line in workflow.read_text(encoding="utf-8").splitlines():
            if not re.match(r"\s*(?:- )?uses:", line):  # the key, not a word that ends in it (statuses: read)
                continue
            reference = line.split("uses:", 1)[1].split("#", 1)[0].strip()
            if reference.startswith("./.github/workflows/"):
                # A reusable workflow of this repository runs at the caller's commit.
                assert (REPO / reference).is_file(), (workflow.name, reference)
                continue
            revision = reference.rsplit("@", 1)[-1]
            assert len(revision) == 40, (workflow.name, reference)
            assert all(character in "0123456789abcdef" for character in revision), (
                workflow.name,
                reference,
            )


def test_every_nix_cache_step_keeps_flakehub_off() -> None:
    # PLAN.md D26: there is no binary-cache account. At its default the action
    # tries FlakeHub first, and the failed login was the first error in every
    # Nix job's log (flakehub-auth-warning in docs/design/ci-health.md).
    steps = [
        _code(step)
        for path in _workflow_paths()
        for job in _jobs(path.read_text(encoding="utf-8")).values()
        for step in _steps(job)
        if "DeterminateSystems/magic-nix-cache-action@" in step
    ]
    assert steps
    for step in steps:
        assert re.search(r"(?m)^        with:\n(?:          .*\n)*?          use-flakehub: false$", step), step
        assert "vars.BTRC_CACHE_URL == ''" in step, step


def test_every_nix_installer_step_configures_btrc_substituter() -> None:
    steps = [
        _code(step)
        for path in _workflow_paths()
        for job in _jobs(path.read_text(encoding="utf-8")).values()
        for step in _steps(job)
        if "DeterminateSystems/determinate-nix-action@" in step or "cachix/install-nix-action@" in step
    ]
    assert steps
    for step in steps:
        assert "extra-substituters = ${{ vars.BTRC_CACHE_URL }}" in step, step
        assert "extra-trusted-public-keys = ${{ vars.BTRC_CACHE_PUBLIC_KEY }}" in step, step


def _yaml(text: str) -> object:
    """Parse the YAML subset the workflow files use.

    PyYAML is not in the dev shell, and these contracts read structure (the
    `on:` block, job conditions, a step's environment and script) rather than
    text. The subset is block mappings and sequences, one-line flow sequences
    and mappings, quoted and plain scalars, and `|` block scalars. Scalars stay
    strings, so `false` reads as "false".
    """

    lines = text.splitlines()
    value, index = _yaml_node(lines, 0, 0)
    index = _yaml_skip(lines, index)
    assert index == len(lines), f"unparsed workflow line {index + 1}: {lines[index]!r}"
    return value


def _yaml_skip(lines: list[str], index: int) -> int:
    while index < len(lines) and (not lines[index].strip() or lines[index].lstrip().startswith("#")):
        index += 1
    return index


def _yaml_indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _yaml_node(lines: list[str], index: int, indent: int) -> tuple[object, int]:
    index = _yaml_skip(lines, index)
    if index == len(lines) or _yaml_indent(lines[index]) < indent:
        return None, index
    indent = _yaml_indent(lines[index])
    if lines[index].lstrip().startswith("- "):
        return _yaml_sequence(lines, index, indent)
    return _yaml_mapping(lines, index, indent)


def _yaml_sequence(lines: list[str], index: int, indent: int) -> tuple[list[object], int]:
    items: list[object] = []
    while index < len(lines) and _yaml_indent(lines[index]) == indent and lines[index].lstrip().startswith("- "):
        rest = lines[index][indent + 2 :]
        if re.match(r"[A-Za-z0-9_-]+:(\s|$)", rest):
            # A mapping item: its first key continues on the dash's line.
            lines = [*lines[:index], " " * (indent + 2) + rest, *lines[index + 1 :]]
            item, index = _yaml_mapping(lines, index, indent + 2)
        else:
            item, index = _yaml_scalar(rest), index + 1
        items.append(item)
        index = _yaml_skip(lines, index)
    return items, index


def _yaml_mapping(lines: list[str], index: int, indent: int) -> tuple[dict[str, object], int]:
    mapping: dict[str, object] = {}
    while index < len(lines) and _yaml_indent(lines[index]) == indent and not lines[index].lstrip().startswith("- "):
        match = re.fullmatch(r"([^\s:#'\"][^:#]*?|\"[^\"]*\"|'[^']*'):(?:\s+(.*))?", lines[index].strip())
        assert match is not None, f"not a mapping entry: {lines[index]!r}"
        key, rest = (
            match.group(1)[1:-1] if match.group(1)[0] in "'\"" else match.group(1),
            _yaml_comment(match.group(2) or ""),
        )
        assert key != "<<", f"merge keys are outside the subset: {lines[index]!r}"
        assert key not in mapping, f"duplicate key {key!r}"
        if rest in ("|", "|-"):
            body = index + 1
            while body < len(lines) and (not lines[body].strip() or _yaml_indent(lines[body]) > indent):
                body += 1
            block = lines[index + 1 : body]
            margin = min(_yaml_indent(line) for line in block if line.strip())
            text = "\n".join(line[margin:] for line in block).rstrip("\n")
            mapping[key], index = text + ("" if rest == "|-" else "\n"), body
        elif rest:
            mapping[key], index = _yaml_scalar(rest), index + 1
        else:
            following = _yaml_skip(lines, index + 1)
            nested = following < len(lines) and (
                _yaml_indent(lines[following]) > indent
                or (_yaml_indent(lines[following]) == indent and lines[following].lstrip().startswith("- "))
            )
            mapping[key], index = _yaml_node(lines, following, indent) if nested else (None, index + 1)
        index = _yaml_skip(lines, index)
    return mapping, index


def _yaml_comment(text: str) -> str:
    quote = None
    for position, character in enumerate(text):
        if quote:
            quote = None if character == quote else quote
        elif character in "'\"":
            quote = character
        elif character == "#" and (position == 0 or text[position - 1] == " "):
            return text[:position].rstrip()
    return text.strip()


def _yaml_scalar(text: str) -> object:
    text = _yaml_comment(text)
    assert not text.startswith(("&", "*", "!")), f"anchors, aliases and tags are outside the subset: {text!r}"
    if text in ("~", "null"):
        return None
    if text.startswith("'"):
        assert text.endswith("'"), text
        return text[1:-1].replace("''", "'")
    if text.startswith('"'):
        assert text.endswith('"'), text
        return text[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    if text.startswith("["):
        assert text.endswith("]"), text
        return [_yaml_scalar(part) for part in _yaml_flow_items(text[1:-1])]
    if text.startswith("{") and not text.startswith("{{"):
        assert text.endswith("}"), text
        pairs = (part.split(":", 1) for part in _yaml_flow_items(text[1:-1]))
        return {key.strip(): _yaml_scalar(value) for key, value in pairs}
    return text


def _yaml_flow_items(text: str) -> list[str]:
    items, depth, start = [], 0, 0
    for position, character in enumerate(text):
        depth += character in "[{"
        depth -= character in "]}"
        if character == "," and depth == 0:
            items.append(text[start:position])
            start = position + 1
    items.append(text[start:])
    return [item.strip() for item in items if item.strip()]


def _parsed(name: str) -> dict[str, object]:
    document = _yaml(_workflow(name))
    assert isinstance(document, dict), name
    return document


# The workflow classes (WORKSTREAMS.md §3.2). The core three gate every change
# and are what release.yml calls; a lane workflow belongs to one packet and
# runs when its paths change; a dispatch-only workflow is a probe someone
# starts by hand; release runs on dispatch, tags and the nightly schedule; a
# publishing workflow keeps something built from main fresh (the binary
# cache), so it runs on pushes to main, on a schedule and on dispatch, and
# never on a pull request, whose code must not reach its secrets.
CORE_WORKFLOWS = ("ci.yml", "macos.yml", "windows.yml")
PUBLISHING_WORKFLOWS = ("cache.yml",)
LANE_WORKFLOWS = ("host-*.yml", "windows-*.yml", "ios.yml", "android.yml", "stdlib.yml")
DISPATCH_ONLY_WORKFLOWS = ("windows-msvc-probe.yml", "acceptance-x86.yml", "docs.yml")
TAG_WORKFLOWS = ("release.yml",)


def _workflow_class(name: str) -> str | None:
    if name in CORE_WORKFLOWS:
        return "core"
    if name in DISPATCH_ONLY_WORKFLOWS:
        return "dispatch-only"
    if name in TAG_WORKFLOWS:
        return "tag"
    if name in PUBLISHING_WORKFLOWS:
        return "publishing"
    if any(fnmatch.fnmatchcase(name, pattern) for pattern in LANE_WORKFLOWS):
        return "lane"
    return None


def _dispatch_violations(dispatch: object, event: str = "workflow_dispatch") -> list[str]:
    if dispatch is None or (isinstance(dispatch, dict) and set(dispatch) <= {"inputs"}):
        return []
    return [f"{event} may carry only inputs: {dispatch!r}"]


def _trigger_violations(name: str, triggers: object) -> list[str]:
    """Every way `triggers` (a parsed `on:` block) breaks `name`'s class policy."""

    kind = _workflow_class(name)
    if kind is None:
        return [f"{name} is in no workflow class; name it in test_ci_workflow_contracts.py"]
    if not isinstance(triggers, dict):
        return [f"{name}'s on: block is not a mapping"]
    main = {"branches": ["main"]}
    if kind == "core":
        core = {"push", "pull_request", "workflow_dispatch", "workflow_call"}
        problems = [] if set(triggers) == core else [f"triggers {sorted(triggers)}"]
        problems += [f"{event} must be {main}" for event in ("push", "pull_request") if triggers.get(event) != main]
        return (
            problems
            + _dispatch_violations(triggers.get("workflow_dispatch"))
            + _dispatch_violations(triggers.get("workflow_call"), "workflow_call")
        )
    if kind == "dispatch-only":
        return (
            [] if set(triggers) == {"workflow_dispatch"} else [f"triggers {sorted(triggers)}"]
        ) + _dispatch_violations(triggers.get("workflow_dispatch"))
    if kind == "tag":
        push = triggers.get("push")
        allowed = {"push", "workflow_dispatch", "schedule"}
        problems = [] if set(triggers) <= allowed else [f"triggers {sorted(triggers)}"]
        if not (isinstance(push, dict) and set(push) == {"tags"} and push["tags"]):
            problems.append(f"push must name tags only: {push!r}")
        schedule = triggers.get("schedule", [])
        if not (
            isinstance(schedule, list) and all(isinstance(entry, dict) and set(entry) == {"cron"} for entry in schedule)
        ):
            problems.append(f"schedule must be a list of crons: {schedule!r}")
        return problems + _dispatch_violations(triggers.get("workflow_dispatch"))
    if kind == "publishing":
        problems = (
            []
            if {"push"} <= set(triggers) <= {"push", "schedule", "workflow_dispatch"}
            else [f"triggers {sorted(triggers)}"]
        )
        if triggers.get("push") != main:
            problems.append(f"push must be {main}: {triggers.get('push')!r}")
        schedule = triggers.get("schedule", [])
        if not (
            isinstance(schedule, list) and all(isinstance(entry, dict) and set(entry) == {"cron"} for entry in schedule)
        ):
            problems.append(f"schedule must be a list of crons: {schedule!r}")
        return problems + _dispatch_violations(triggers.get("workflow_dispatch"))
    required = {"push", "pull_request", "workflow_dispatch"}
    problems = [] if required <= set(triggers) <= required | {"workflow_call"} else [f"triggers {sorted(triggers)}"]
    for event in ("push", "pull_request"):
        rule = triggers.get(event)
        paths = rule.get("paths") if isinstance(rule, dict) else None
        if not (isinstance(rule, dict) and set(rule) == {"branches", "paths"} and rule["branches"] == ["main"]):
            problems.append(f"{event} must be branches [main] with a paths filter: {rule!r}")
        elif not (isinstance(paths, list) and paths and all(isinstance(path, str) for path in paths)):
            problems.append(f"{event}'s paths filter must be a list of patterns: {paths!r}")
        elif not _github_paths_match(paths, f".github/workflows/{name}"):
            problems.append(f"{event}'s paths filter must include .github/workflows/{name}")
    return problems + _dispatch_violations(triggers.get("workflow_dispatch"))


def _github_paths_match(patterns: list[str], path: str) -> bool:
    """Whether GitHub's `paths` filter selects `path`.

    `*` stays within one directory, `**` crosses them, and a later `!pattern`
    excludes what an earlier pattern included (GitHub's filter-pattern rules).
    """

    selected = False
    for pattern in patterns:
        negated = pattern.startswith("!")
        glob = re.escape(pattern.removeprefix("!"))
        glob = glob.replace(r"\*\*/", "(?:.*/)?").replace(r"\*\*", ".*").replace(r"\*", "[^/]*").replace(r"\?", "[^/]")
        if re.fullmatch(glob, path):
            selected = not negated
    return selected


def test_every_workflow_parses_and_follows_its_class_trigger_policy() -> None:
    # PLAN.md D4: the main session pushes main after each green batch gate and
    # there are no ci/** branches. Manual dispatch is how the hosted Windows,
    # Arm and macOS runners qualify a commit again without another push.
    names = [path.name for path in _workflow_paths()]
    assert set(CORE_WORKFLOWS) <= set(names)
    for name in names:
        document = _parsed(name)
        assert {"name", "on", "jobs"} <= set(document), name
        assert _trigger_violations(name, document["on"]) == [], name


@pytest.mark.parametrize(
    ("name", "on", "problems"),
    [
        (
            "ci.yml",
            "push:\n  branches: [main]\npull_request:\n  branches: [main]\nworkflow_dispatch:\nworkflow_call:\n",
            0,
        ),
        (
            "macos.yml",
            "push:\n  branches: [main]\npull_request:\n  branches: [main]\n"
            "workflow_dispatch:\n  inputs:\n    focus:\n      type: choice\n      options: [full, native-gui]\n"
            "workflow_call:\n  inputs:\n    tier:\n      type: string\n",
            0,
        ),
        ("ci.yml", "push:\n  branches: [main]\npull_request:\n  branches: [main]\nworkflow_dispatch:\n", 1),
        (
            "ci.yml",
            "push:\n  branches: [main, dev]\npull_request:\n  branches: [main]\nworkflow_dispatch:\n"
            "workflow_call:\n  secrets:\n    token:\n      required: true\n",
            2,
        ),
        ("windows.yml", "push:\n  branches: [main]\npull_request:\n  branches: [main]\nworkflow_call:\n", 1),
        (
            "host-linux.yml",
            "push:\n  branches: [main]\n  paths: [.github/workflows/host-linux.yml]\npull_request:\n  branches: [main]\n"
            "  paths:\n    - .github/workflows/host-linux.yml\n    - tests/targets/**\nworkflow_dispatch:\nworkflow_call:\n",
            0,
        ),
        (
            "host-linux.yml",
            "push:\n  branches: [main]\n  paths: ['*']\npull_request:\n  branches: [main]\n"
            "  paths: ['.github/**', '!.github/workflows/host-*.yml']\nworkflow_dispatch: ~\n",
            2,
        ),
        (
            "host-linux.yml",
            "push:\n  branches: [main]\n  paths: src/**\npull_request:\n  branches: [main]\n"
            "  paths: ['**/*.yml']\nworkflow_dispatch:\n",
            1,
        ),
        (
            "windows-x64.yml",
            "push:\n  branches: [main]\npull_request:\n  branches: [main]\n  paths: ['**']\nworkflow_dispatch:\n",
            1,
        ),
        (
            "ios.yml",
            "push:\n  branches: [main]\n  paths: ['.github/workflows/*.yml']\npull_request:\n  branches: [main]\n"
            "  paths: ['.github/workflows/*.yml', src/stdlib/UI/Native/IOS/**]\nworkflow_dispatch:\n",
            0,
        ),
        ("android.yml", "push:\n  branches: [main]\npull_request:\n  branches: [main]\nworkflow_dispatch:\n", 2),
        (
            "windows-arm64.yml",
            "push:\n  branches: [main]\n  paths: [.github/workflows/windows-arm64.yml]\npull_request:\n  branches: [main]\n"
            "  paths: [src/stdlib/**]\nworkflow_dispatch:\n",
            1,
        ),
        ("host-macos.yml", "pull_request:\n  branches: [main]\n  paths: [.github/workflows/host-macos.yml]\n", 2),
        ("windows-msvc-probe.yml", "workflow_dispatch:\n  inputs:\n    toolset:\n      default: v143\n", 0),
        ("acceptance-x86.yml", "workflow_dispatch:\npush:\n  branches: [main]\n", 1),
        ("release.yml", "push:\n  tags: ['v*']\nworkflow_dispatch:\n", 0),
        ("release.yml", "push:\n  tags: ['v*']\nschedule:\n  - cron: '23 8 * * *'\nworkflow_dispatch:\n", 0),
        ("release.yml", "push:\n  tags: ['v*']\nschedule: daily\nworkflow_call:\n", 2),
        ("release.yml", "push:\n  branches: [main]\n  tags: ['v*']\n", 1),
        ("cache.yml", "push:\n  branches: [main]\nschedule:\n  - cron: '41 6 * * 1'\nworkflow_dispatch:\n", 0),
        ("cache.yml", "push:\n  branches: [main]\npull_request:\n  branches: [main]\nworkflow_dispatch:\n", 1),
        ("cache.yml", "push:\n  tags: ['v*']\nschedule: weekly\n", 2),
        ("nightly.yml", "workflow_dispatch:\n", 1),
    ],
)
def test_the_trigger_policy_holds_each_workflow_class_to_its_shape(name: str, on: str, problems: int) -> None:
    assert len(_trigger_violations(name, _yaml(on))) == problems


def test_core_workflows_cancel_superseded_pull_request_runs_and_queue_main() -> None:
    # The literal prefix keeps them apart when release.yml calls all three:
    # a called workflow's github.workflow is its caller's name.
    for name in CORE_WORKFLOWS:
        stem = name.rsplit(".", 1)[0]
        assert _parsed(name)["concurrency"] == {
            "group": f"{stem}-${{{{ inputs.tier && format('call-{{0}}', github.run_id) || "
            "github.event_name == 'pull_request' && format('pr-{0}', github.head_ref) || "
            "github.event_name == 'push' && 'main' || format('dispatch-{0}', github.run_id) }}",
            "cancel-in-progress": "${{ github.event_name == 'pull_request' }}",
        }, name


def test_manual_android_and_windows_arm64_runs_survive_a_new_push() -> None:
    for stem in ("host-android", "windows-arm64"):
        assert _parsed(f"{stem}.yml")["concurrency"] == {
            "group": f"{stem}-${{{{ github.event_name == 'pull_request' && format('pr-{{0}}', github.head_ref) || "
            "github.event_name == 'push' && github.ref || format('dispatch-{0}', github.run_id) }}",
            "cancel-in-progress": "${{ github.event_name == 'pull_request' }}",
        }, stem


def _job_names(workflow: dict[str, object]) -> list[str]:
    jobs = workflow["jobs"]
    assert isinstance(jobs, dict)
    return list(jobs)


# A job runs the suite when a step calls pytest or a make target that does:
# test, test-<anything> (the shards, test-c11-one, test-native-gui) or linux-ci.
RUNS_PYTEST = re.compile(r"\bpytest\b|\bmake\b.*\s(?:test(?:-[a-z0-9-]+)?|linux-ci)(?:\s|$)")
TIERS = TierManifest.load(TIER_MANIFEST)
PLAN = "fromJSON(needs.scope.outputs.plan)"


def _plan_matrix(job: str) -> str:
    access = f".{job}" if re.fullmatch(r"[a-z]+", job) else f"['{job}']"
    return f"${{{{ {PLAN}.matrix{access} }}}}"


def _matrix_rows(matrix: object, workflow: str | None = None, job: str | None = None) -> list[dict[str, object]] | None:
    """The combinations a matrix expands to; None when an expression decides them.

    A matrix the scope job's plan supplies expands to every row .github/ci/tiers.toml
    lists for that job, with the pytest_addopts a pr-tier corpus row adds.
    """

    if matrix == _plan_matrix(job or "") and workflow is not None:
        tiered = next(entry for entry in TIERS.jobs if entry.reference == f"{workflow}/{job}")
        return [{**shard.row, "pytest_addopts": ""} for shard in TIERS.shards_of(tiered)]
    if not isinstance(matrix, dict):
        return None
    axes = {key: value for key, value in matrix.items() if key not in ("include", "exclude")}
    if any(not isinstance(value, list) for value in axes.values()) or "exclude" in matrix:
        return None
    rows: list[dict[str, object]] = [{}]
    for key, values in axes.items():
        rows = [{**row, key: value} for row in rows for value in values]
    include = matrix.get("include", [])
    if not isinstance(include, list):
        return None
    if not axes:
        return [dict(row) for row in include]
    return rows + [dict(row) for row in include if not any(row.items() <= base.items() for base in rows)]


def _job_commands(job: dict[str, object], workflow: str | None = None, name: str | None = None) -> list[str]:
    """Each step's script, once per matrix combination with its values filled in."""

    scripts = [_code(str(step.get("run", ""))) for step in job.get("steps", [])]
    rows = _matrix_rows(job.get("strategy", {}).get("matrix"), workflow, name) or [{}]
    return [
        re.sub(r"\$\{\{ matrix\.([a-z_]+) \}\}", lambda use, row=row: str(row.get(use.group(1), use.group(0))), script)
        for script in scripts
        for row in rows
    ]


def test_every_test_job_retains_its_skip_report_as_its_last_step() -> None:
    # Any job that runs the suite keeps the skip report its pytest sessions
    # write, even when a test failed, under a name unique within the run that
    # the workflow and job derive: skip-report-<workflow stem>-<job>, then one
    # `-${{ matrix.<key> }}` per key that tells the job's combinations apart.
    test_jobs = {
        (path.name, name): job
        for path in _workflow_paths()
        for name, job in _parsed(path.name)["jobs"].items()
        if "steps" in job and any(RUNS_PYTEST.search(command) for command in _job_commands(job, path.name, name))
    }
    assert {
        ("ci.yml", "static"),
        ("ci.yml", "tests"),
        ("ci.yml", "native-gui"),
        ("ci.yml", "linux-gui"),
        ("ci.yml", "linux-e40"),
        ("macos.yml", "tests"),
        ("macos.yml", "native-gui"),
        ("macos.yml", "macos-e40"),
        ("windows.yml", "windows"),
        ("windows.yml", "bootstrap"),
    } <= set(test_jobs)
    for (workflow, name), job in test_jobs.items():
        final = job["steps"][-1]
        assert final.get("if") == "always()", (workflow, name)
        assert final.get("uses") == UPLOAD_ARTIFACT, (workflow, name)
        upload = final["with"]
        assert upload["path"] == (
            "build/skip-report-gui-${{ matrix.cell }}.json"
            if (workflow, name) == ("ci.yml", "linux-gui")
            else "build/skip-report-native-gui-${{ matrix.cell }}.json"
            if (workflow, name) == ("macos.yml", "native-gui")
            else SKIP_REPORTS
        ), (workflow, name)
        assert upload["if-no-files-found"] == "warn", (workflow, name)
        base = f"skip-report-{workflow.rsplit('.', 1)[0]}-{name}"
        assert upload["name"].startswith(base), (workflow, name, upload["name"])
        keys = re.findall(r"-\$\{\{ matrix\.([a-z_]+) \}\}", upload["name"][len(base) :])
        assert upload["name"] == base + "".join(f"-${{{{ matrix.{key} }}}}" for key in keys), (workflow, name)
        assert len(set(keys)) == len(keys), (workflow, name)
        matrix = job.get("strategy", {}).get("matrix")
        if matrix is None:
            assert keys == [], (workflow, name)
            continue
        assert keys, f"{workflow} {name}: a matrix job needs a matrix suffix"
        rows = _matrix_rows(matrix, workflow, name)
        if rows is None:
            # An expression decides the combinations: name only its own axes.
            assert set(keys) <= set(matrix), (workflow, name, keys)
            continue
        names = [tuple(row.get(key) for key in keys) for row in rows]
        assert all(None not in values for values in names), (workflow, name, keys)
        assert len(set(names)) == len(rows), f"{workflow} {name}: skip-report names collide across the matrix"
        if workflow not in CORE_WORKFLOWS:
            # A lane workflow's test job (host-android.yml's JNI round trip) is
            # selected by its paths, not a tier, and no ledger bundle collects its
            # reports; only host-android.yml's corpus lane is tiered.
            assert not any(entry.reference == f"{workflow}/{name}" for entry in TIERS.jobs), (workflow, name)
            continue
        if (workflow, name) == ("macos.yml", "macos-e40-diagnostic"):
            assert job["if"] == "github.event_name == 'workflow_dispatch' && inputs.focus == 'e40-diagnostic'"
            assert not any(entry.reference == f"{workflow}/{name}" for entry in TIERS.jobs)
            continue
        # The tier manifest names the same reports, so the bundle expects them.
        tiered = next(entry for entry in TIERS.jobs if entry.reference == f"{workflow}/{name}")
        assert "skip-report" in tiered.reports, (workflow, name)
        if tiered.key is not None:
            assert keys == [tiered.key], (workflow, name)


def test_sharded_workflows_name_every_report_the_plan_expected_that_is_missing() -> None:
    """A lost runner never reaches its own upload, so a later job names the gap."""

    for workflow in ("ci.yml", "macos.yml"):
        job = _job(_workflow(workflow), "skip-reports")
        parsed = _parsed(workflow)["jobs"]["skip-reports"]
        assert parsed["needs"] == ["scope", "tests"], workflow
        assert parsed["if"] == (
            f"${{{{ !cancelled() && needs.scope.result == 'success' && contains({PLAN}.jobs, 'tests') }}}}"
        ), workflow
        assert re.search(r"(?m)^    timeout-minutes: \d+$", job), workflow
        assert "actions: read" in job, workflow
        step = _parsed(workflow)["jobs"]["skip-reports"]["steps"][-1]
        assert step["env"]["EXPECTED"] == f"${{{{ join({PLAN}.reports.tests, ' ') }}}}", workflow
        script = _code(step["run"])
        assert "/actions/runs/$GITHUB_RUN_ID/artifacts" in script, workflow
        # Job names carry release.yml's call prefix, so the plan names the shards.
        assert "/jobs" not in script, workflow
        assert 'grep -qx "$name"' in script, workflow
        assert "::warning::" in script and "GITHUB_STEP_SUMMARY" in script, workflow


def _scope_step(workflow: str, name: str = "Classify the change") -> dict[str, object]:
    steps = _parsed(workflow)["jobs"]["scope"]["steps"]
    return next(step for step in steps if step.get("name") == name)


def test_scope_runs_first_and_gates_every_other_job_by_the_tier_plan() -> None:
    scope = dict(_parsed("ci.yml")["jobs"]["scope"])
    assert (
        scope.pop("if")
        == "${{ github.event_name != 'workflow_dispatch' || (inputs.focus != 'bench-diagnostic' && inputs.focus != 'unit-diagnostic') }}"
    )
    for workflow in CORE_WORKFLOWS:
        document = _parsed(workflow)
        actual_scope = dict(document["jobs"]["scope"])
        if workflow == "ci.yml":
            actual_scope.pop("if")
        if workflow == "macos.yml":
            assert actual_scope.pop("if") == (
                "github.event_name != 'workflow_dispatch' || "
                "(inputs.focus != 'e40-diagnostic' && inputs.focus != 'collection-release-diagnostic' "
                "&& inputs.focus != 'host-controls')"
            )
        assert actual_scope == scope, workflow
        assert document["env"]["CI_WORKFLOW"] == workflow, workflow
        assert _job_names(document)[0] == "scope", workflow
        listed = {entry.job for entry in TIERS.jobs if entry.workflow == workflow}
        jobs = document["jobs"]
        untiered = {"scope", "local", "skip-reports"}
        if workflow == "ci.yml":
            untiered.update({"bench-diagnostic", "unit-diagnostic", "prepare"})
        if workflow == "macos.yml":
            untiered.update({"macos-e40-diagnostic", "collection-release-diagnostic", "macos-host-controls"})
        assert set(jobs) - untiered == listed, workflow
        for name in listed:
            job = jobs[name]
            expected_condition = f"contains({PLAN}.jobs, '{name}')"
            if (workflow, name) in (("ci.yml", "linux-gui-coverage"), ("macos.yml", "native-gui-coverage")):
                expected_condition = "${{ always() && needs.scope.result == 'success' && " + expected_condition + " }}"
            assert job["if"] == expected_condition, (workflow, name)
            tiered = next(entry for entry in TIERS.jobs if entry.reference == f"{workflow}/{name}")
            if job["needs"] != "scope":
                # A job may also wait on a producer job of its workflow that
                # the plan schedules on exactly the events it does.
                needs = job["needs"]
                assert isinstance(needs, list) and len(needs) > 1 and needs[0] == "scope", (workflow, name)
                conditions = (
                    [shard.condition for shard in TIERS.shards_of(tiered)] if tiered.key else [tiered.condition]
                )
                for producer in needs[1:]:
                    if (workflow, producer) == ("ci.yml", "prepare"):
                        # The run's one build is no tier's job: it runs whenever a job that restores it does.
                        assert f"contains({PLAN}.jobs, '{name}')" in jobs["prepare"]["if"], name
                        continue
                    assert producer in listed, (workflow, name, producer)
                    made = next(entry for entry in TIERS.jobs if entry.reference == f"{workflow}/{producer}")
                    if (workflow, name, producer) == ("windows.yml", "target-corpus", "target-corpus-build"):
                        assert made.key == tiered.key == "target"

                        def bundles(entry):
                            return [
                                (shard.row["target"], shard.row["label"], shard.condition)
                                for shard in TIERS.shards_of(entry)
                            ]

                        assert bundles(made) == bundles(tiered)
                        continue
                    if (workflow, name, producer) == ("ci.yml", "linux-gui-coverage", "linux-gui"):
                        assert made.key == "cell"
                        assert {shard.row["session"] for shard in TIERS.shards_of(made)} == {"wayland"}
                        assert all(shard.condition in conditions for shard in TIERS.shards_of(made))
                        continue
                    if (workflow, name, producer) == ("macos.yml", "native-gui-coverage", "native-gui"):
                        assert made.key == "cell"
                        assert {shard.row["cell"] for shard in TIERS.shards_of(made)} == {
                            f"macos-{index}" for index in range(4)
                        }
                        assert all(shard.condition in conditions for shard in TIERS.shards_of(made))
                        continue
                    assert made.key is None and all(condition == made.condition for condition in conditions), (
                        workflow,
                        name,
                        producer,
                    )
            matrix = job.get("strategy", {}).get("matrix")
            if tiered.key is None:
                assert matrix is None, (workflow, name)
            else:
                assert matrix == _plan_matrix(name), (workflow, name)
                assert job["strategy"]["fail-fast"] == "false", (workflow, name)
    assert scope["runs-on"] == "ubuntu-latest"
    # The statuses are the `local` job's to read; scope takes its list.
    assert scope["needs"] == "local"
    assert scope["permissions"] == {"contents": "read", "pull-requests": "read"}
    assert scope["outputs"] == {
        "tier": "${{ steps.classify.outputs.tier }}",
        "plan": "${{ steps.plan.outputs.plan }}",
    }
    plan = _scope_step("ci.yml", "Plan the tier's jobs")
    assert plan["env"] == {"TIER": "${{ steps.classify.outputs.tier }}"}
    assert (
        'python3 .github/ci/tiers.py --workflow "$CI_WORKFLOW" --tier "$TIER" '
        "--changed build/changed-files.txt" in plan["run"]
    )
    assert 'echo "plan=$plan" >> "$GITHUB_OUTPUT"' in plan["run"]
    # The classifier's tiers are the manifest's scheduled tiers.
    script = _scope_step("ci.yml")["run"]
    case = re.search(r"case \"\$tier\" in\n\s*(.+?)\) ;;", script)
    assert case is not None
    assert set(case.group(1).split(" | ")) == set(TIERS.scheduled_tiers())


def test_a_pr_tier_corpus_row_reaches_pytest_through_pytest_addopts() -> None:
    corpus = [shard for shard in TIERS.shards if shard.corpus_tiers]
    assert {shard.job for shard in corpus} == {"ci.yml/tests"}
    for workflow in ("ci.yml", "macos.yml"):
        suite = next(
            step for step in _parsed(workflow)["jobs"]["tests"]["steps"] if "matrix.target" in step.get("run", "")
        )
        options = (
            "${{ matrix.shard == 'unit' && format('--dist=loadgroup "
            "--failure-report=build/failure-report-unit.jsonl {0}', matrix.pytest_addopts) "
            "|| matrix.pytest_addopts }}"
        )
        expected = {"PYTEST_ADDOPTS": options}
        if workflow == "macos.yml":
            expected["UNIT_PARTITION"] = "${{ matrix.unit_partition }}"
            expected["PYTEST_ADDOPTS"] = options.replace("matrix.shard == 'unit'", "matrix.unit_partition")
        expected["UNIT_GUI_DELEGATED"] = "${{ matrix.unit_gui_delegated }}"
        assert suite["env"] == expected, workflow
    linux = next(step for step in _parsed("ci.yml")["jobs"]["tests"]["steps"] if "matrix.target" in step.get("run", ""))
    # ThreadSanitizer's tests need personality(), which the default seccomp profile refuses.
    assert (
        '-v "$PWD:/workspace" -e PYTEST_ADDOPTS -e UNIT_GUI_DELEGATED '
        "--security-opt seccomp=unconfined btrc-devcontainer:latest"
    ) in linux["run"]


def test_bootstrap_shards_keep_their_boundary_report_for_the_bundle() -> None:
    for workflow in ("ci.yml", "macos.yml"):
        steps = _parsed(workflow)["jobs"]["tests"]["steps"]
        upload = next(step for step in steps if step.get("name") == "Retain the boundary report")
        assert steps.index(upload) == len(steps) - 2, workflow
        assert upload["if"] == "always()" and upload["uses"] == UPLOAD_ARTIFACT, workflow
        stem = workflow.rsplit(".", 1)[0]
        assert upload["with"]["name"] == f"boundary-report-{stem}-tests-${{{{ matrix.shard }}}}", workflow
        assert upload["with"]["path"] == "build/boundary-report.json", workflow
        assert upload["with"]["if-no-files-found"] == "ignore", workflow
        bootstrap = [
            shard for shard in TIERS.shards if shard.job == f"{workflow}/tests" and "boundary-report" in shard.reports
        ]
        assert [shard.row["shard"] for shard in bootstrap] == ["bootstrap"], workflow
    # test-shard-bootstrap is what writes it.
    makefile = _make_rules()
    assert "test-boundaries" in _makefile_recipe(makefile, "test-shard-bootstrap")
    assert "--report build/boundary-report.json" in _makefile_recipe(makefile, "test-boundaries")


def test_release_runs_every_tiered_workflow_at_one_tier() -> None:
    release = _parsed("release.yml")
    assert release["on"]["workflow_dispatch"]["inputs"]["tier"]["options"] == ["release", "extended"]
    tier = "${{ github.event_name == 'schedule' && 'extended' || inputs.tier || 'release' }}"
    jobs = release["jobs"]
    calls = {name: job for name, job in jobs.items() if "uses" in job}
    assert {job["uses"] for job in calls.values()} == {f"./.github/workflows/{name}" for name in CORE_WORKFLOWS}
    for name, job in calls.items():
        assert job["with"] == {"tier": tier}, name
        # A called job may ask for no more than its caller grants: its `local` job lists statuses.
        assert job["permissions"] == {
            "contents": "read",
            "pull-requests": "read",
            "statuses": "read",
            "actions": "read",
        }, name
    # A called workflow plans its jobs for the tier it is given.
    for name in CORE_WORKFLOWS:
        assert _parsed(name)["on"]["workflow_call"] == {
            "inputs": {
                "tier": {"description": "The .github/ci/tiers.toml tier to run", "type": "string", "required": "true"}
            }
        }, name
    assert _scope_step("ci.yml")["env"]["TIER"] == "${{ inputs.tier }}"


def _compiler_import_closure() -> set[str]:
    """Every stdlib file the self-hosted compiler's sources import, transitively."""

    stdlib = REPO / "src/stdlib"
    imports = re.compile(r"(?m)^\s*import\s+Library\.([A-Za-z0-9_.]+)\s*;")
    seen: set[Path] = set()
    pending = list((REPO / "src/compiler/btrc").rglob("*.btrc"))
    while pending:
        for module in imports.findall(pending.pop().read_text(encoding="utf-8")):
            parts = module.split(".")
            candidates = (stdlib.joinpath(*parts).with_suffix(".btrc"), stdlib.joinpath(*parts, f"{parts[-1]}.btrc"))
            target = next((candidate for candidate in candidates if candidate.is_file()), None)
            assert target is not None, f"cannot resolve Library.{module}"
            if target not in seen:
                seen.add(target)
                pending.append(target)
    return {path.relative_to(REPO).as_posix() for path in seen}


def test_scope_full_paths_cover_the_compilers_and_their_stdlib_closure() -> None:
    full = re.compile(_scope_step("ci.yml")["env"]["FULL_PATHS"])
    closure = _compiler_import_closure()
    assert {"src/stdlib/Core/Collections/Vector.btrc", "src/stdlib/System/FileSystem/FileSystem.btrc"} <= closure
    uncovered = sorted(path for path in closure if not full.search(path))
    assert not uncovered, f"FULL_PATHS misses compiler imports: {uncovered}"
    for path in (
        "src/compiler/btrc/Compiler.btrc",
        "src/compiler/python/main.py",
        "src/language/grammar.ebnf",
        "src/runtime/core/core.c",
        "src/compiler/codegen/ast.py",
        "src/stdlib/Interop/Callback/Callback.btrc",
        "src/stdlib/System/Concurrency/Linux/ProcessThreadsProvider.btrc",
        "src/stdlib/System/CLI/CLI.btrc",
        "src/stdlib/Media/Realtime/SPSC.btrc",
        ".github/workflows/macos.yml",
        ".github/workflows/release.yml",
        ".github/ci/tiers.toml",
        ".github/ci/ci.mk",
        "Makefile",
        "flake.lock",
    ):
        assert full.search(path), path
        assert path in _tracked_files(), path
    for path in (
        MACOS_GUI_SOURCE,
        CANVAS_SOURCE,
        HTTP_SOURCE,
        "src/stdlib/Media/Realtime/RealtimeClock.btrc",
        "src/stdlib/btrc.toml",
        "src/stdlib/btrc.lock",
        "tests/unit/python/test_ci_workflow_contracts.py",
        ".github/ci/local.json",
        ".github/workflows/host-linux.yml",
        "docs/design/platform-parity.md",
    ):
        assert not full.search(path), path


def test_scope_counts_every_markdown_file_a_test_or_tool_reads_as_code() -> None:
    test_read = re.compile(_scope_step("ci.yml")["env"]["TEST_READ_MARKDOWN"])
    literal = re.compile(r"""["']([A-Za-z0-9_./-]*\.md)["']""")
    tracked = set(_tracked_files())
    read = {
        name
        for root in ("tests", "src/compiler/codegen", "src/runtime/link_plan")
        for path in (REPO / root).rglob("*.py")
        # This module's own cases name Markdown files the scope ignores.
        if path != Path(__file__).resolve()
        for name in literal.findall(path.read_text(encoding="utf-8"))
        if name in tracked
    }
    assert {"AGENTS.md", "docs/design/compiler-structure.md", "docs/design/stdlib-dependencies.md"} <= read
    assert sorted(name for name in read if not test_read.search(name)) == []
    for name in ("AGENTS.md", GUI_README, "docs/design/compiler-structure.md"):
        assert test_read.search(name), name
    for name in (
        "docs/notes.md",
        "docs/design/notes.md",
        "docs/design/ui-notes.md",
        "docs/user/guide.md",
    ):
        assert not test_read.search(name), name


@functools.cache
def _tracked_files() -> tuple[str, ...]:
    listing = subprocess.run(
        ["git", "-c", "safe.directory=*", "ls-files", "-z"], cwd=REPO, capture_output=True, check=True, timeout=60
    )
    return tuple(os.fsdecode(name) for name in listing.stdout.split(b"\0") if name)


def _selects_a_tracked_file(pattern: str) -> bool:
    """Whether one pattern of a `paths` filter, with its `!` dropped, matches a tracked file."""

    return any(_github_paths_match([pattern.removeprefix("!")], path) for path in _tracked_files())


def _tier_selectors() -> dict[str, list[str]]:
    """Every path glob of .github/ci/tiers.toml, with the entries that carry it."""

    selectors: dict[str, list[str]] = {}
    for index, rule in enumerate(TIERS.corpus):
        for pattern in rule.paths:
            selectors.setdefault(pattern, []).append(f"corpus[{index}]")
    for name, patterns in TIERS.paths.items():
        for pattern in patterns:
            selectors.setdefault(pattern, []).append(f"paths.{name}")
    for job in TIERS.jobs:
        for pattern in (*job.condition.changed_paths, *job.tests):
            selectors.setdefault(pattern, []).append(job.reference)
    for shard in TIERS.shards:
        for pattern in shard.condition.changed_paths:
            selectors.setdefault(pattern, []).append(shard.job)
    return selectors


def _workflow_path_filters() -> dict[str, list[str]]:
    """Every pattern of a workflow's `paths` and `paths-ignore` filters, with the triggers that carry it."""

    filters: dict[str, list[str]] = {}
    for path in _workflow_paths():
        triggers = _parsed(path.name).get("on")
        for event, rule in triggers.items() if isinstance(triggers, dict) else ():
            for key in ("paths", "paths-ignore"):
                patterns = rule.get(key, []) if isinstance(rule, dict) else []
                for pattern in patterns if isinstance(patterns, list) else [patterns]:
                    filters.setdefault(str(pattern), []).append(f"{path.name} on.{event}.{key}")
    return filters


def test_every_tier_selector_and_workflow_paths_filter_matches_a_tracked_file() -> None:
    selectors = _tier_selectors()
    filters = _workflow_path_filters()
    assert {"src/stdlib/UI/**", "!**/MacOS/**", "src/stdlib/System/Process/**"} <= set(selectors)
    assert {"src/stdlib/Interop/Java/**", ".github/workflows/host-android.yml"} <= set(filters)
    stale = {
        pattern: sorted(set(owners))
        for source in (selectors, filters)
        for pattern, owners in source.items()
        if not _selects_a_tracked_file(pattern)
    }
    assert not stale, f"path selectors that match no tracked file: {stale}"


def test_every_example_changed_path_is_tracked() -> None:
    assert sorted(set(EXAMPLE_CHANGED_PATHS) - set(_tracked_files())) == []


def _regex_group_end(pattern: str, opening: int) -> int:
    depth = 0
    index = opening
    while index < len(pattern):
        character = pattern[index]
        if character == "\\":
            index += 1
        elif character == "[":
            index = pattern.index("]", index + 1)
        elif character == "(":
            depth += 1
        elif character == ")":
            depth -= 1
            if depth == 0:
                return index
        index += 1
    raise AssertionError(f"unclosed group in {pattern!r}")


def _regex_branches(pattern: str) -> list[str]:
    """`pattern` with the alternation of every plain group expanded: one regex per branch."""

    finished: list[str] = []
    branches = [""]
    index = 0
    while index < len(pattern):
        character = pattern[index]
        if character == "|":
            finished += branches
            branches = [""]
            index += 1
            continue
        if character == "(":
            closing = _regex_group_end(pattern, index)
            assert pattern[index + 1] != "?" and pattern[closing + 1 : closing + 2] not in ("*", "+", "?", "{"), pattern
            inner = _regex_branches(pattern[index + 1 : closing])
            branches = [branch + alternative for branch in branches for alternative in inner]
            index = closing + 1
            continue
        width = 2 if character == "\\" else pattern.index("]", index + 1) - index + 1 if character == "[" else 1
        branches = [branch + pattern[index : index + width] for branch in branches]
        index += width
    return finished + branches


def test_regex_branches_expand_nested_alternations() -> None:
    assert _regex_branches(r"^(a/(b|c)/|d\.e$)|(^|/)f$") == ["^a/b/", "^a/c/", r"^d\.e$", "^f$", "/f$"]


@pytest.mark.parametrize("variable", ["FULL_PATHS", "TEST_READ_MARKDOWN"])
def test_every_branch_of_the_scope_path_regexes_matches_a_tracked_file(variable: str) -> None:
    patterns = {workflow: _scope_step(workflow)["env"][variable] for workflow in (*CORE_WORKFLOWS, "host-android.yml")}
    assert len(set(patterns.values())) == 1, f"{variable} differs between the scope jobs: {patterns}"
    branches = _regex_branches(patterns["ci.yml"])
    assert len(branches) > 5, branches
    compiled = [(branch, re.compile(branch)) for branch in branches]
    stale = [branch for branch, regex in compiled if not any(regex.search(path) for path in _tracked_files())]
    assert not stale, f"{variable} branches that match no tracked file: {stale}"


# A shell function, sourced before the step's script: it shadows any gh on
# PATH and needs no executable file (a test's tmp directory may be noexec).
FAKE_GH = """gh() {
  local argument endpoint
  for argument; do endpoint=$argument; done
  case "$endpoint" in
    */files\\?per_page=100)
      [[ " $* " == *" --paginate --slurp "* ]] || { echo "files need --paginate --slurp" >&2; return 2; }
      cat "$FAKE_GH/files.json" ;;
    */pulls/*) cat "$FAKE_GH/pull.json" ;;
    */commits/*/statuses\\?per_page=100)
      [[ " $* " == *" --paginate --slurp "* ]] || { echo "statuses need --paginate --slurp" >&2; return 2; }
      cat "$FAKE_GH/statuses.json" ;;
    *) echo "unexpected gh $*" >&2; return 2 ;;
  esac
}
"""


def _classify(tmp_path: Path, event: str, head: str = "", files: tuple[str, ...] = (), **pull: object) -> str:
    """Run the scope step's script against a stand-in `gh` that serves one pull request.

    A dispatch's `focus` input rides in `pull` as `focus`, a call's `tier` as
    `tier`. The script runs in `tmp_path`, where it leaves
    build/changed-files.txt for the plan step.
    """

    step = _scope_step("ci.yml")
    (tmp_path / "gh.sh").write_text(FAKE_GH, encoding="utf-8")
    rows = [
        {"filename": name.split(" <- ")[0], **({"previous_filename": name.split(" <- ")[1]} if " <- " in name else {})}
        for name in files
    ]
    pages = [rows[start : start + 100] for start in range(0, len(rows), 100)] or [[]]
    (tmp_path / "files.json").write_text(json.dumps(pages), encoding="utf-8")
    document = {
        "labels": [{"name": label} for label in pull.get("labels", ())],
        "changed_files": pull.get("changed_files", len(rows)),
    }
    (tmp_path / "pull.json").write_text(json.dumps(document), encoding="utf-8")
    output = tmp_path / "output"
    output.unlink(missing_ok=True)
    environment = {
        **os.environ,
        "FAKE_GH": str(tmp_path),
        "GITHUB_REPOSITORY": "schiffy91/btrc",
        "GITHUB_OUTPUT": str(output),
        "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
        "EVENT": event,
        "TIER": str(pull.get("tier", "")),
        "FOCUS": str(pull.get("focus", "")),
        "PULL_REQUEST": "21" if event == "pull_request" else "",
        "HEAD_REF": head,
        "FULL_PATHS": step["env"]["FULL_PATHS"],
        "TEST_READ_MARKDOWN": step["env"]["TEST_READ_MARKDOWN"],
    }
    completed = subprocess.run(
        ["bash", "-c", f'source "$FAKE_GH/gh.sh"\n{step["run"]}'],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    lines = output.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1 and lines[0].startswith("tier="), lines
    return lines[0].removeprefix("tier=")


def _plan(
    tmp_path: Path,
    workflow: str,
    tier: str,
    statuses: object = (),
    event: str = "pull_request",
    called_tier: str = "",
) -> dict[str, object]:
    """Run the scope job's local-pass and plan steps after `_classify`, as the job runs them.

    `statuses` is what the commit carries: pages of statuses, from which the
    `local` job's output is what the shared workflow would report, or None
    for a run in which that job gave no output.
    """

    local = _scope_step(workflow, "Take the owner's local passes")
    passed = "" if statuses is None else json.dumps(LocalPasses.accepted(statuses, "schiffy91"))
    step = _scope_step(workflow, "Plan the tier's jobs")
    output = tmp_path / "plan-output"
    output.unlink(missing_ok=True)
    (tmp_path / "build").mkdir(exist_ok=True)
    (tmp_path / ".github").mkdir(exist_ok=True)
    if not (tmp_path / ".github" / "ci").exists():
        (tmp_path / ".github" / "ci").symlink_to(REPO / ".github" / "ci")
    (tmp_path / "gh.sh").write_text(FAKE_GH, encoding="utf-8")
    (tmp_path / "statuses.json").unlink(missing_ok=True)
    if statuses is not None:
        (tmp_path / "statuses.json").write_text(json.dumps(statuses), encoding="utf-8")
    environment = {
        **os.environ,
        "PYTHONPATH": str(REPO),
        "FAKE_GH": str(tmp_path),
        "CI_WORKFLOW": workflow,
        "TIER": tier,
        "EVENT": event,
        "CALLED_TIER": called_tier,
        "PASSED": passed,
        "GITHUB_REPOSITORY": "schiffy91/btrc",
        "GITHUB_REPOSITORY_OWNER": "schiffy91",
        "GITHUB_SHA": "c" * 40,
        "GITHUB_OUTPUT": str(output),
        "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
    }
    completed = subprocess.run(
        ["bash", "-c", f'source "$FAKE_GH/gh.sh"\n{local["run"]}\n{step["run"]}'],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    lines = output.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1 and lines[0].startswith("plan="), lines
    return json.loads(lines[0].removeprefix("plan="))


@pytest.mark.parametrize(
    ("event", "head", "files", "pull", "expected"),
    [
        ("push", "", (), {}, "main"),
        ("workflow_dispatch", "", (), {}, "main"),
        ("workflow_dispatch", "", (), {"focus": "full"}, "main"),
        ("workflow_dispatch", "", (), {"focus": "native-gui"}, "native-gui"),
        ("workflow_dispatch", "", (), {"focus": "extended"}, "extended"),
        ("workflow_dispatch", "", (), {"tier": "release", "focus": ""}, "release"),
        ("push", "", (), {"tier": "extended"}, "extended"),
        ("pull_request", "codex/cx-uia-07", ("docs/design/notes.md", "docs/notes.md"), {}, "docs"),
        ("pull_request", "stage30/notes", ("docs/notes.md",), {}, "docs"),
        ("pull_request", "codex/cx-uia-07", ("docs/design/notes.md", "AGENTS.md"), {}, "lane"),
        ("pull_request", "codex/cx-stdlib-01", ("docs/user/guide.md",), {}, "docs"),
        ("pull_request", "stage30/notes", (GUI_README,), {}, "pr"),
        (
            "pull_request",
            "codex/ui0-catalog",
            ("docs/design/platform-parity.md", "tests/unit/python/test_target_provider_matrix.py"),
            {},
            "lane",
        ),
        (
            "pull_request",
            "codex/cx-p2-04",
            ("src/stdlib/System/FileSystem/Windows/Win32FileSystemProvider.btrc",),
            {},
            "main",
        ),
        (
            "pull_request",
            "codex/cx-uia-09",
            ("src/stdlib/UI/Native/Shim/ShimWindow.btrc", "src/stdlib/Core/Text/Strings.btrc"),
            {},
            "main",
        ),
        ("pull_request", "codex/cx-uia-09", ("tests/harness/moved.py <- src/compiler/python/main.py",), {}, "main"),
        ("pull_request", "codex/cx-uia-09", (LINUX_GUI_SOURCE,), {"labels": ("ci:full",)}, "main"),
        ("pull_request", "codex/cx-uia-09", (LINUX_GUI_SOURCE,), {"labels": ("ci:fast",)}, "lane"),
        ("pull_request", "codex/cx-uia-09", tuple(f"docs/n{i}.md" for i in range(150)), {}, "docs"),
        ("pull_request", "codex/cx-uia-09", ("docs/a.md",), {"changed_files": 3001}, "main"),
        ("pull_request", "stage30/ci-codex-lanes", ("tests/unit/python/test_x.py",), {}, "pr"),
        ("pull_request", "stage38/ci-tiers", (".github/ci/tiers.toml",), {}, "main"),
        ("pull_request", "stage38/ci-tiers", (".github/workflows/release.yml",), {}, "main"),
    ],
)
def test_scope_classifies_a_pull_requests_diff(
    tmp_path: Path, event: str, head: str, files: tuple[str, ...], pull: dict[str, object], expected: str
) -> None:
    assert shutil.which("jq") and shutil.which("bash"), "the dev shell provides jq and bash"
    assert _classify(tmp_path, event, head, files, **pull) == expected
    changed = (tmp_path / "build" / "changed-files.txt").read_text(encoding="utf-8").split()
    if event == "pull_request" and "changed_files" not in pull and "labels" not in pull:
        # Both sides of a rename, as the plan step reads them.
        assert changed == [part for name in files for part in name.split(" <- ")]
    elif event != "pull_request":
        assert changed == []


def test_a_docs_only_pull_request_runs_only_the_static_job(tmp_path: Path) -> None:
    files = ("docs/design/notes.md",)
    for workflow in CORE_WORKFLOWS:
        tier = _classify(tmp_path, "pull_request", "stage30/notes", files)
        plan = _plan(tmp_path, workflow, tier)
        assert plan["jobs"] == (["static"] if workflow == "ci.yml" else []), workflow


def test_a_compiler_pull_request_runs_the_full_main_matrix(tmp_path: Path) -> None:
    files = ("src/compiler/python/main.py", MACOS_GUI_SOURCE)
    tier = _classify(tmp_path, "pull_request", "stage38/ci-tiers", files)
    assert tier == "main"
    for workflow in CORE_WORKFLOWS:
        assert _plan(tmp_path, workflow, tier) == TIERS.plan(workflow, "main"), workflow
    assert len(TIERS.plan("ci.yml", "main")["matrix"]["tests"]["include"]) == 7


def test_a_plain_pull_request_plans_from_its_changed_paths(tmp_path: Path) -> None:
    files = ("tests/harness/toolchains.py", "tests/corpus/strings/Escapes.btrc")
    tier = _classify(tmp_path, "pull_request", "stage38/ci-tiers", files)
    assert tier == "pr"
    plan = _plan(tmp_path, "ci.yml", tier)
    assert plan["jobs"] == ["static", "tests"]
    rows = {row["shard"]: row for row in plan["matrix"]["tests"]["include"]}
    assert list(rows) == ["unit", "corpus-python", "corpus-btrc"]
    assert rows["corpus-btrc"]["pytest_addopts"] == '-k "python-strings/ or btrc-strings/"'
    assert _plan(tmp_path, "macos.yml", tier)["jobs"] == []
    assert _plan(tmp_path, "windows.yml", tier)["jobs"] == []


LANE_HEAVY_LINUX = ["static", "release", "tests", "bench", "linux-arm64-bundle"]
LANE_LIGHT_LINUX = ["static", "release", "tests"]
LANE_GUI_LINUX = [*LANE_HEAVY_LINUX, "linux-gui", "linux-gui-coverage", "linux-e40"]


@pytest.mark.parametrize(
    ("files", "linux", "macos"),
    [
        # A docs/unit packet: scope, the static gates, release and the unit shard only.
        (
            ("docs/design/platform-parity.md",),
            LANE_LIGHT_LINUX,
            [],
        ),
        (
            ("tests/unit/python/test_native_gui_appkit.py",),
            LANE_LIGHT_LINUX,
            ["native-bundle", "native-gui", "native-gui-coverage", "macos-e40"],
        ),
        (
            (MACOS_GUI_SOURCE,),
            LANE_HEAVY_LINUX,
            ["native-bundle", "native-gui", "native-gui-coverage", "macos-e40"],
        ),
        (
            (LINUX_GUI_SOURCE,),
            LANE_GUI_LINUX,
            ["native-bundle", "native-gui", "native-gui-coverage", "macos-e40"],
        ),
        ((HTTP_SOURCE,), LANE_HEAVY_LINUX, []),
        (
            ("tests/unit/python/test_native_gui_target.py",),
            [*LANE_LIGHT_LINUX, "linux-gui", "linux-gui-coverage", "linux-e40"],
            ["native-bundle", "native-gui", "native-gui-coverage", "macos-e40"],
        ),
        # A pull request with no listed file plans the whole lane selection.
        ((), LANE_GUI_LINUX, ["native-bundle", "native-gui", "native-gui-coverage", "macos-e40"]),
    ],
)
def test_a_lane_pull_request_runs_the_jobs_its_paths_select(
    tmp_path: Path, files: tuple[str, ...], linux: list[str], macos: list[str]
) -> None:
    tier = _classify(tmp_path, "pull_request", "codex/cx-uia-03", files)
    assert tier == "lane"
    ci = _plan(tmp_path, "ci.yml", tier)
    assert ci["jobs"] == linux
    shards = [row["shard"] for row in ci["matrix"]["tests"]["include"]]
    assert shards == ([name for name, _ in _tier_shards("ci.yml", "main")] if "bench" in linux else ["unit"])
    assert _plan(tmp_path, "macos.yml", tier)["jobs"] == macos
    expected_windows = ["win32-native-build", "win32-native"] if files == (HTTP_SOURCE,) else []
    assert _plan(tmp_path, "windows.yml", tier)["jobs"] == expected_windows


def test_a_lane_pull_request_too_large_to_list_fails_safe_to_the_main_tier(tmp_path: Path) -> None:
    files = ("docs/design/platform-parity.md",)
    tier = _classify(tmp_path, "pull_request", "codex/cx-uia-03", files, changed_files=3001)
    assert tier == "main"
    for workflow in CORE_WORKFLOWS:
        assert _plan(tmp_path, workflow, tier) == TIERS.plan(workflow, "main"), workflow


def test_linux_x64_ci_runs_and_uploads_the_archived_bundle() -> None:
    job = _job(_workflow("ci.yml"), "release")

    assert 'test "$(uname -m)" = x86_64' in job
    assert "make NIX= btrcc-linux-x64" in job
    assert "btrcc-dist" not in job
    assert "mktemp -d" in job
    assert "tests/corpus/strings/expected/BracesInCodeGen.stdout" in job
    assert "-std=c11 -pedantic-errors -Wall -Wextra -Werror" in job
    # The release job builds and smokes artifacts only; the suite runs as the
    # sharded `tests` job so no test shares a runner with a release build.
    assert "PYTEST_WORKERS" not in job
    assert job.count('podman run --rm --init -v "$PWD:/workspace"') == 3
    _assert_linux_archive_smoke(job, "linux-x64")


def test_linux_test_shards_partition_the_suite_across_parallel_jobs() -> None:
    job = _job(_workflow("ci.yml"), "tests")
    makefile = _make_rules()

    assert "fail-fast: false" in job
    shards = _tier_shards("ci.yml", "main")
    assert [shard for shard, _ in shards] == [
        "unit",
        "btrc",
        "corpus-python",
        "corpus-btrc",
        "bootstrap",
        "c11-gcc",
        "c11-clang",
    ]
    for _, target in shards:
        rule = target.split()[0]
        assert f"\n{rule}:" in makefile, target
    # One row per C compiler: its -O0 and -O2 cells run in sequence and share their generated C.
    assert [target for shard, target in shards if shard.startswith("c11-")] == [
        f"test-c11-compiler C11_CC={cc}" for cc in ("gcc", "clang")
    ]
    # -O1 and -O3 are nightly: the extended tier adds them, and a release runs every row.
    nightly = [f"c11-{cc}-nightly" for cc in ("gcc", "clang")]
    for tier in ("extended", "release"):
        added = [row for row in _tier_shards("ci.yml", tier) if row not in shards]
        assert added == [
            (f"c11-{cc}-nightly", f"test-c11-compiler C11_CC={cc} C11_SET=nightly") for cc in ("gcc", "clang")
        ]
    # Every shard restores the run's image and compiler and runs one make
    # target with the budgets the container needs: a helper driver is still
    # built against a cold cache, and the corpus's heaviest program does not
    # finish inside the default run budget at -O0.
    assert ".github/ci/ci-prepared.sh restore build/ci-prepared" in job and "make devcontainer" not in job
    assert job.count('podman run --rm --init -v "$PWD:/workspace"') == 1
    assert ("PYTEST_WORKERS=4 BTRC_TEST_TRANSPILE_TIMEOUT=600 BTRC_TEST_RUN_TIMEOUT=60 ${{ matrix.target }}") in job
    # The runner is headless: every shard runs under the virtual display and
    # software Vulkan, as `make linux-ci` does, so the GUI and adapter tests run.
    assert "btrc-devcontainer:latest .github/ci/virtual-display.sh make NIX=" in _code(job)
    assert ".github/ci/virtual-display.sh make NIX=" in (REPO / ".github/ci/linux-ci.sh").read_text(encoding="utf-8")
    # Every tier's rows are rows of this list; only the nightly C11 rows are added to it.
    for tier in TIERS.scheduled_tiers():
        assert {name for name, _ in _tier_shards("ci.yml", tier)} <= {*(name for name, _ in shards), *nightly}, tier


PREPARED_JOBS = ("tests", "bench", "native-gui", "linux-gui", "linux-e40")


def test_one_job_builds_the_image_and_the_compiler_for_every_linux_job_of_the_run() -> None:
    jobs = _parsed("ci.yml")["jobs"]
    prepare = jobs["prepare"]
    assert prepare["needs"] == "scope" and prepare["runs-on"] == "ubuntu-latest"
    # It runs exactly when a job that restores its artifact does.
    assert prepare["if"] == "${{ " + " || ".join(f"contains({PLAN}.jobs, '{name}')" for name in PREPARED_JOBS) + " }}"
    commands = [step["run"] for step in prepare["steps"] if "run" in step]
    # The runner's user makes the artifact's directory before the container's user creates the rest of
    # build/: the first hosted run failed at `save` with "mkdir: Permission denied".
    assert commands == [
        "make devcontainer",
        "mkdir -p build/ci-prepared",
        "chmod -R a+w .",
        'podman run --rm --init -v "$PWD:/workspace" btrc-devcontainer:latest make NIX= btrcc-test',
        ".github/ci/ci-prepared.sh save build/ci-prepared",
    ]
    upload = prepare["steps"][-1]
    assert upload["uses"] == UPLOAD_ARTIFACT
    assert upload["with"] == {
        "name": "ci-prepared",
        "path": "build/ci-prepared",
        "if-no-files-found": "error",
        "compression-level": "0",
        "retention-days": "3",
    }
    # Every job that used to build the image restores it instead, before its first container step.
    restored = set()
    for name, job in jobs.items():
        runs = [step.get("run", "") for step in job.get("steps", [])]
        if name in PREPARED_JOBS:
            assert job["needs"] == ["scope", "prepare"], name
            download = job["steps"][1]
            assert download["uses"].startswith("actions/download-artifact@"), name
            assert download["with"] == {"name": "ci-prepared", "path": "build/ci-prepared"}, name
            assert runs[2:4] == [".github/ci/ci-prepared.sh restore build/ci-prepared", "chmod -R a+w ."], name
            assert "make devcontainer" not in runs and not any(
                "nix-action@" in step.get("uses", "") for step in job["steps"]
            )
            restored.add(name)
        elif "make devcontainer" in runs:
            # The release job and the two diagnostics build their own: they run alone or on a dispatch.
            assert name in {"prepare", "release", "bench-diagnostic", "unit-diagnostic"}, name
    assert restored == set(PREPARED_JOBS)
    script = (REPO / ".github/ci/ci-prepared.sh").read_text(encoding="utf-8")
    assert os.access(REPO / ".github/ci/ci-prepared.sh", os.X_OK)
    assert "make devcontainer" in script and "podman load" in script and "podman save" in script


def _tier_shards(workflow: str, tier: str) -> list[tuple[str, str]]:
    """The (shard, target) rows .github/ci/tiers.toml gives a workflow's tests job in one tier."""

    matrix = TIERS.plan(workflow, tier)["matrix"].get("tests", {"include": []})
    return [(row["shard"], row["target"]) for row in matrix["include"]]


def test_linux_arm64_ci_runs_and_uploads_the_archived_bundle() -> None:
    job = _job(_workflow("ci.yml"), "linux-arm64-bundle")

    assert "runs-on: ubuntu-24.04-arm" in job
    assert 'test "$(uname -m)" = aarch64' in job
    assert "make NIX= btrcc-linux-arm64" in job
    _assert_linux_archive_smoke(job, "linux-arm64")


def test_macos_ci_matrix_runs_and_uploads_both_archived_bundles() -> None:
    workflow = _workflow("macos.yml")
    job = _job(workflow, "native-bundle")

    parsed = _parsed("macos.yml")["jobs"]["native-bundle"]
    assert parsed["runs-on"] == "macos-15"
    assert parsed["timeout-minutes"] == "45"
    assert job.count("nix develop .#macos-release --command") == 2
    assert "nix develop --command" not in job
    assert "macos-15-intel" not in job
    assert parsed["env"] == {
        "BUNDLE_MACHINE": "${{ matrix.target == 'macos-x64' && 'x86_64' || 'arm64' }}",
        "ROSETTA": "${{ matrix.target == 'macos-x64' }}",
    }
    assert "if: env.ROSETTA == 'true'" in job
    assert job.count('test "$(uname -m)" = arm64') >= 2
    assert 'lipo -archs "$compiler" | grep -qw "${{ env.BUNDLE_MACHINE }}"' in job
    assert "arch -x86_64" in job
    assert 'make NIX= "btrcc-${{ matrix.target }}"' in job
    assert "btrcc_bundle" not in job
    assert "dist/btrcc-${{ matrix.target }}.tar.gz" in job
    assert "tar -xzf" in job
    assert 'root="$work/btrcc-${{ matrix.target }}"' in job
    assert 'compiler="$root/bin/btrcc"' in job
    assert 'actual_stdlib=$(cd "$run" && "${compiler_command[@]}" --stdlib-dir)' in job
    assert '(cd "$run" && "${compiler_command[@]}" "$source")' in job
    assert 'test "$actual_stdlib" = "$expected_stdlib"' in job
    assert 'cmp "$run/program.stdout" "$expected"' in job
    _assert_archive_upload(job, "dist/btrcc-${{ matrix.target }}.tar.gz")


def test_macos_test_shards_run_the_native_suite_with_clang() -> None:
    job = _job(_workflow("macos.yml"), "tests")
    linux = dict(_tier_shards("ci.yml", "main"))
    makefile = _make_rules()

    assert "runs-on: macos-15" in job
    assert "fail-fast: false" in job
    shards = _tier_shards("macos.yml", "main")
    assert [shard for shard, _ in shards] == [
        "unit",
        "unit-2",
        "unit-3",
        "btrc",
        "corpus-python",
        "corpus-btrc",
        "bootstrap",
        "c11-clang-O0",
        "c11-clang-O2",
    ]
    # The extended tier adds clang's other two levels; it never adds gcc,
    # whose Objective-C support the native cases need.
    extended = _tier_shards("macos.yml", "extended")
    assert [shard for shard, _ in extended if shard not in dict(shards)] == ["c11-clang-O1", "c11-clang-O3"]
    shards = extended
    # The shards reuse Linux CI's Makefile targets. The bootstrap row differs:
    # test_bootstrap.py compiles with `cc`, which is GCC in the dev shell, not
    # through default_c_compiler(), so the macOS row names clang. The C11 rows
    # differ too: macOS keeps one row per cell, where a Linux row is one C
    # compiler's cells in sequence.
    targets = dict(shards)
    for shard, target in targets.items():
        assert f"\n{target.split()[0]}:" in makefile, target
        if shard == "bootstrap":
            assert target == f"{linux[shard]} BTRC_CC=clang"
        elif shard.startswith("c11-"):
            assert target == f"test-c11-one C11_CC=clang C11_OPT={shard.rsplit('-', 1)[1]}", shard
        elif shard.startswith("unit-"):
            assert target == linux["unit"]
        else:
            assert target == linux[shard], shard
    # The unit shard is where tests/unit/debug runs, so it alone needs lldb.
    unit = _makefile_recipe(makefile, "test-shard-unit")
    assert "tests/ " in unit and "--ignore=tests/unit/debug" not in unit

    reader = _step_containing(job, "nix build .#btrc-native-header")
    assert 'test "$(uname -s)" = Darwin' in reader
    assert 'test "$(uname -m)" = arm64' in reader
    assert "exported=$(nix develop --command printenv BTRC_NATIVE_HEADER_READER)" in reader
    assert 'test "$exported" = "$reader"' in reader
    clang = _step_containing(job, "from tests.harness.runner import default_c_compiler")
    assert 'test "$selected" = clang' in clang
    debugger = _step_containing(job, "sudo /usr/sbin/DevToolsSecurity -enable")
    assert "if: matrix.unit_partition" in debugger
    assert _code(debugger).rstrip().endswith('/usr/sbin/DevToolsSecurity -status | grep -q "currently enabled"')
    default_shell = _step_containing(job, "if pkg-config --exists btrc-jni")
    assert "if: matrix.shard == 'unit'" in default_shell and "without_jdk and reference" in default_shell
    suite = _step_containing(job, "make NIX=")
    assert _code(suite).strip() == (
        "- run: |\n"
        "          shell=.\n"
        '          if [ -n "$UNIT_PARTITION" ]; then shell=.#jni; fi\n'
        '          nix develop "$shell" --command make NIX= PYTEST_WORKERS=3 '
        "BTRC_TEST_TRANSPILE_TIMEOUT=600 BTRC_TEST_RUN_TIMEOUT=60 ${{ matrix.target }}\n"
        "        env:\n"
        "          UNIT_GUI_DELEGATED: ${{ matrix.unit_gui_delegated }}\n"
        "          UNIT_PARTITION: ${{ matrix.unit_partition }}\n"
        "          PYTEST_ADDOPTS: ${{ matrix.unit_partition && "
        "format('--dist=loadgroup --failure-report=build/failure-report-unit.jsonl {0}', "
        "matrix.pytest_addopts) || matrix.pytest_addopts }}"
    )
    assert "podman" not in job


def test_unit_shards_preserve_partial_failures_before_final_reports() -> None:
    for workflow in ("ci", "macos"):
        steps = _parsed(f"{workflow}.yml")["jobs"]["tests"]["steps"]
        upload = next(step for step in steps if step.get("name") == "Retain partial unit failures")
        condition = "matrix.unit_partition" if workflow == "macos" else "matrix.shard == 'unit'"
        shard = "${{ matrix.shard }}" if workflow == "macos" else "unit"
        assert upload["if"] == f"always() && {condition}"
        assert upload["uses"] == UPLOAD_ARTIFACT
        assert upload["with"] == {
            "name": f"failure-report-{workflow}-tests-{shard}",
            "path": "build/failure-report-unit.jsonl\nbuild/failure-report-unit.progress.json\n",
            "if-no-files-found": "ignore",
            "retention-days": "14",
        }
        assert steps.index(upload) > next(i for i, step in enumerate(steps) if "matrix.target" in step.get("run", ""))


def test_windows_ci_runs_and_uploads_the_extracted_zip() -> None:
    job = _job(_workflow("windows.yml"), "windows")

    assert SETUP_NODE in job
    assert 'node-version: "22.23.1"' in job
    assert "cache-dependency-path: src/devex/vscode/package-lock.json" in job
    extension = _step_containing(job, "npm test")
    assert "working-directory:" not in extension
    assert (
        "python -m src.compiler.build stage-package build/python-package && python -m pip install './build/python-package[dev]'"
        in extension
    )
    assert "node src/devex/vscode/packaging/prepare.js" in extension
    assert "cd build/devex/vscode" in extension
    assert "npm ci" in extension
    assert "npm run package" in extension
    assert 'ZipFile("dist/btrc.vsix")' in extension
    assert '"extension/out/extension.js"' in extension
    assert '"extension/server/src/devex/debug/__main__.py"' in extension
    assert '"extension/server/vendor/pygls/__init__.py"' in extension
    assert "python -m zipfile -e" in job
    assert "btrcc-windows-smoke" in job
    assert 'compiler="$bundle/bin/btrcc.exe"' in job
    assert '[sys.argv[1], "--stdlib-dir"]' in job
    assert "expected_stdlib = [str(Path(sys.argv[2]).resolve())]" in job
    assert "if actual_stdlib != expected_stdlib:" in job
    assert re.search(r"grep[^\n]*PASS", job) is None
    assert job.count("tests/corpus/strings/expected/BracesInCodeGen.stdout") >= 2
    assert "tests/corpus/stdlib/expected/PathWindowsLexical.stdout" in job
    # The bootstrap runs in its own job, which the pr and lane tiers leave out.
    assert "tests.unit.btrc.test_bootstrap" not in _code(job)
    bootstrap = _job(_workflow("windows.yml"), "bootstrap")
    assert "runs-on: windows-latest" in bootstrap
    assert (
        "python -m src.compiler.build stage-package build/python-package && python -m pip install './build/python-package[dev]'"
        in bootstrap
    )
    assert "zig-x86_64-windows-$ver.zip" in bootstrap and "$expectedSha256" in bootstrap
    assert 'BTRC_CC: "zig cc -target x86_64-windows-gnu"' in bootstrap
    assert 'BTRC_BOOTSTRAP_TIMEOUT_SECONDS: "3600"' in bootstrap
    # The bootstrap imports src.tests; as a script beside the installed wheel
    # it cannot, so it runs as a module from the checkout.
    assert "python -m unittest -v tests.unit.btrc.test_bootstrap" in _code(bootstrap)
    assert "python tests/unit/btrc/test_bootstrap.py" not in _code(bootstrap)
    assert "python -m tests.harness.skips skip-gate build/skip-report-windows-bootstrap-harness.json" in bootstrap
    # Logical-line equality tolerates Git's platform EOL checkout while still
    # rejecting any extra, missing, or otherwise changed output line.
    assert job.count(".splitlines()") >= 4
    _assert_archive_upload(job, "dist/btrcc-windows-x64.zip")


def test_linux_bench_job_guards_every_performance_indicator() -> None:
    job = _job(_workflow("ci.yml"), "bench")
    makefile = _make_rules()

    # One container run measures compile time, startup, emitted-C size, cc
    # time and generated-code speed, and fails on a regression against the
    # tracked baseline; the raw numbers are kept as an artifact either way.
    assert "\nbench-check:" in makefile and "\nbench-baseline:" in makefile
    assert 'podman run --rm --init -v "$PWD:/workspace" btrc-devcontainer:latest make NIX= bench-check' in job
    assert "if: always()" in job
    assert "name: bench-results" in job and "build/bench/results.json" in job


def test_windows_native_gui_dispatch_selects_builder_and_both_runtime_architectures() -> None:
    # The dispatch input previously classified correctly but selected no jobs,
    # producing a successful workflow with every native job skipped.
    plan = TIERS.plan("windows.yml", "native-gui")
    assert plan["jobs"] == ["win32-native-build", "win32-native"]
    assert plan["matrix"] == {
        "win32-native": {
            "include": [
                {"target": "windows-x64", "runner": "windows-latest"},
                {"target": "windows-arm64", "runner": "windows-11-arm"},
            ]
        }
    }
    assert plan["reports"]["win32-native"] == [
        "skip-report-windows-win32-native-windows-x64",
        "skip-report-windows-win32-native-windows-arm64",
    ]
    assert plan["reports"]["win32-native-build"] == ["skip-report-windows-win32-native-build"]


def test_a_focused_dispatch_runs_only_the_native_gui_jobs() -> None:
    # Each focused dispatch selects its native-GUI jobs and prerequisites;
    # Linux and macOS also include their serial E40 qualification jobs.
    for workflow in CORE_WORKFLOWS:
        document = _parsed(workflow)
        assert document["on"]["workflow_dispatch"] == {
            "inputs": {
                "focus": {
                    "description": "Which jobs to run",
                    "type": "choice",
                    "options": ["full", "native-gui", "extended"]
                    + (["bench-diagnostic", "unit-diagnostic"] if workflow == "ci.yml" else [])
                    + (
                        ["e40-diagnostic", "collection-release-diagnostic", "host-controls"]
                        if workflow == "macos.yml"
                        else []
                    ),
                    "default": "full",
                },
                **(
                    {
                        "diagnostic_trial": {
                            "description": "Native tracking route for the E40 diagnostic",
                            "type": "choice",
                            "options": ["slider", "resize"],
                            "default": "slider",
                        },
                        "diagnostic_runner": {
                            "description": "Native host for the E40 diagnostic",
                            "type": "choice",
                            "options": ["macos-15", "macos-15-intel"],
                            "default": "macos-15",
                        },
                    }
                    if workflow == "macos.yml"
                    else {}
                ),
            }
        }, workflow
        assert _scope_step(workflow)["env"]["FOCUS"] == "${{ inputs.focus }}", workflow
        expected = {
            "ci.yml": ["native-gui", "linux-gui", "linux-gui-coverage", "linux-e40"],
            "macos.yml": ["native-gui", "native-gui-coverage", "macos-e40"],
            "windows.yml": ["win32-native-build", "win32-native"],
        }[workflow]
        assert TIERS.plan(workflow, "native-gui")["jobs"] == expected, workflow

    linux = _job(_workflow("ci.yml"), "native-gui")
    assert _code(linux).count("make NIX=") == 1
    assert (
        'podman run --rm --init -v "$PWD:/workspace" -e PYTEST_ADDOPTS=--junitxml=build/junit/native-gui.xml '
        "btrc-devcontainer:latest .github/ci/virtual-display.sh make NIX= PYTEST_WORKERS=4 "
        "BTRC_TEST_TRANSPILE_TIMEOUT=600 BTRC_TEST_RUN_TIMEOUT=60 test-native-gui"
    ) in linux
    assert ".github/ci/ci-prepared.sh restore build/ci-prepared" in linux

    macos = _parsed("macos.yml")["jobs"]
    assert macos["native-gui"]["runs-on"] == "macos-15"
    reader = next(step for step in macos["tests"]["steps"] if step.get("name") == "Build the native header reader")
    steps = macos["native-gui"]["steps"]
    suite = next(index for index, step in enumerate(steps) if "test-shard-gui-macos" in step.get("run", ""))
    assert reader in steps[:suite], "the reader builds before the suite"
    assert steps[suite] == {
        "run": "nix develop --command make NIX= PYTEST_WORKERS=3 BTRC_TEST_TRANSPILE_TIMEOUT=600 "
        "BTRC_TEST_RUN_TIMEOUT=60 GUI_PARTITION=${{ matrix.index }} GUI_PARTITIONS=${{ matrix.count }} test-shard-gui-macos",
        "env": {
            "PYTEST_ADDOPTS": "--dist=loadgroup "
            "--progress-report=build/progress-report-native-gui.jsonl "
            "--failure-report=build/failure-report-native-gui.jsonl"
        },
    }

    assert macos["native-gui"]["timeout-minutes"] == "150"
    journals = next(step for step in steps if step.get("name") == "Retain test progress and failures")
    assert journals["if"] == "always()"
    assert journals["uses"] == UPLOAD_ARTIFACT
    assert journals["with"] == {
        "name": "test-journals-macos-native-gui-${{ matrix.cell }}",
        "path": "build/progress-report-native-gui.jsonl\nbuild/failure-report-native-gui.jsonl\nbuild/failure-report-native-gui.progress.json\n",
        "if-no-files-found": "warn",
        "retention-days": "14",
    }

    # Each keeps its JUnit results, then (the skip-report contract) its skip report.
    for workflow, stem in (("ci.yml", "ci"), ("macos.yml", "macos")):
        junit = _parsed(workflow)["jobs"]["native-gui"]["steps"][-2]
        assert junit["if"] == "always()", workflow
        suffix = "-${{ matrix.cell }}" if stem == "macos" else ""
        assert junit["with"]["name"] == f"junit-{stem}-native-gui{suffix}", workflow
        assert junit["with"]["path"] == (
            "build/macos-gui/${{ matrix.cell }}/junit.xml" if stem == "macos" else "build/junit/native-gui.xml"
        ), workflow


def test_mobile_host_workflows_wait_for_their_tooling_and_run_every_slice() -> None:
    # Claude writes the mobile host workflows Codex requested (D28). Each lands
    # before its host directory, so a guard job skips the device job on a
    # revision without the tooling instead of failing main.
    for workflow, tool, device in (
        ("host-ios.yml", "ios/executor.py", "simulator"),
        ("host-android.yml", "android/check.py", "emulator"),
    ):
        jobs = _parsed(workflow)["jobs"]
        assert f"tests/targets/{tool}" in _code(_job(_workflow(workflow), "tooling")), workflow
        assert jobs[device]["needs"] == "tooling", workflow
        assert jobs[device]["if"] == "needs.tooling.outputs.present == 'true'", workflow
        # Steps pipe into tee, so the job runs bash with pipefail.
        assert jobs[device]["defaults"] == {"run": {"shell": "bash"}}, workflow
        final = jobs[device]["steps"][-1]
        assert final["if"] == "always()" and final["uses"] == UPLOAD_ARTIFACT, workflow

    portable = _parsed("host-ios.yml")["jobs"]["portable"]
    assert portable["needs"] == "tooling" and portable["runs-on"] == "ubuntu-latest"
    assert "tests/targets/ios/test_executor.py" in _code(_job(_workflow("host-ios.yml"), "portable"))

    # CX-P1-05's request: sdkmanager installs exactly the pinned package list,
    # and the installed revisions are verified rather than trusted.
    android = _code(_job(_workflow("host-android.yml"), "emulator"))
    selection = "--api ${{ matrix.api }} --all-platforms"
    assert f"python3 -m tests.targets.android.sdk packages {selection} | tee build/android-sdk-packages.txt" in android
    assert '"$sdkmanager" --install "${packages[@]}"' in android
    assert f'python3 -m tests.targets.android.sdk verify --sdk "$ANDROID_SDK_ROOT" {selection}' in android
    # The emulator and platform-tools come from nix/android-repo-overlay.json's checksummed archives.
    assert 'python3 -m tests.targets.android.sdk install-archives --sdk "$ANDROID_SDK_ROOT"' in android
    assert ".#platforms" not in android
    assert _parsed("host-android.yml")["jobs"]["emulator"]["strategy"]["matrix"]["api"] == ["29", "36"]
    # CL-P2-09, interop step 4's exit: each emulator also round-trips a checked
    # JNI call through both compilers, where a missing prerequisite fails.
    for compiler in ("python", "btrc"):
        assert f"--compilers {compiler}" in android, compiler
    assert android.count("tests/unit/python/test_native_jni_android.py") == 2
    steps = _parsed("host-android.yml")["jobs"]["emulator"]["steps"]
    assert "android.sdk verify" in next(step["run"] for step in steps if step.get("id") == "sdk")
    for step in steps:
        if "python3 -m pytest" in step.get("run", ""):
            assert step["if"] == "${{ !cancelled() && steps.sdk.outcome == 'success' }}"
    assert 'echo "BTRC_ANDROID_JNI_REQUIRED=1"' in android


def test_windows_cross_build_reports_use_hosted_linux_and_enforce_runtime_only_skips() -> None:
    jobs = _parsed("windows.yml")["jobs"]
    build = jobs["win32-native-build"]
    assert build["runs-on"] == "ubuntu-latest"
    assert build["env"]["BTRC_TEST_RUNNER"] == "linux-hosted"
    steps = build["steps"]
    report = "build/skip-report-windows-win32-native-build.json"
    collected = next(index for index, step in enumerate(steps) if f"--skip-report={report}" in step.get("run", ""))
    gated = next(index for index, step in enumerate(steps) if f"skip-gate {report}" in step.get("run", ""))
    assert gated == collected + 1
    assert steps[gated]["run"] == f"nix develop --command python3 -m tests.harness.skips skip-gate {report}"
    assert "continue-on-error" not in steps[gated]
    native = jobs["win32-native"]
    assert native["needs"] == ["scope", "win32-native-build"]
    gui = next(step for step in native["steps"] if "test_native_ui_conformance_windows.py" in step.get("run", ""))
    assert gui["env"]["BTRC_UI_TOOLKIT"] == "win32"
    assert '-k "(case or windows_winui) and ${{ matrix.target }}"' in gui["run"]
    sessions = [step["run"] for step in native["steps"] if "--skip-report=" in step.get("run", "")]
    for filename, selector in (("test_native_ui_shell_windows.py", "runs"), ("test_windows_http.py", "preserved")):
        session = next(run for run in sessions if filename in run)
        assert f'-k "{selector} and ${{{{ matrix.target }}}}"' in session
        assert "python -m tests.harness.skips skip-gate" in session


def test_android_jni_reports_use_hosted_linux_and_gate_each_compiler() -> None:
    job = _parsed("host-android.yml")["jobs"]["emulator"]
    assert job["runs-on"] == "ubuntu-latest"
    assert job["env"]["BTRC_TEST_RUNNER"] == "linux-hosted"
    sessions = [
        step["run"] for step in job["steps"] if "tests/unit/python/test_native_jni_android.py" in step.get("run", "")
    ]
    assert len(sessions) == 2
    for compiler in ("python", "btrc"):
        session = next(run for run in sessions if f"--compilers {compiler}" in run)
        report = f"build/skip-report-android-jni-{compiler}.json"
        assert f"--skip-report={report}" in session
        gate = f"python3 -m tests.harness.skips skip-gate {report}"
        assert session.splitlines()[-1] == gate
        assert session.index(f"--skip-report={report}") < session.index(gate)


def test_windows_host_bundle_uses_direct_hosted_linux_provenance_and_skip_gate() -> None:
    job = _parsed("host-windows.yml")["jobs"]["bundle"]
    assert job["runs-on"] == "ubuntu-latest"
    assert job["env"]["BTRC_TEST_RUNNER"] == "linux-hosted"
    session = next(step["run"] for step in job["steps"] if step.get("name") == "Portable host tests")
    assert "tests/targets/windows/test_executor.py" in session
    report = "build/skip-report-host-windows.json"
    assert f"--skip-report={report}" in session
    assert session.splitlines()[-1] == f"nix develop --command python3 -m tests.harness.skips skip-gate {report}"


def test_ios_portable_uses_direct_hosted_linux_provenance_and_skip_gate() -> None:
    job = _parsed("host-ios.yml")["jobs"]["portable"]
    assert job["runs-on"] == "ubuntu-latest"
    assert job["env"]["BTRC_TEST_RUNNER"] == "linux-hosted"
    step = next(step for step in job["steps"] if step.get("name") == "Portable host tests")
    session = step["run"]
    assert "tests/targets/ios/test_executor.py" in session
    report = "build/skip-report-host-ios-portable.json"
    assert f"--skip-report={report}" in session
    assert session.splitlines()[-1] == f"nix develop --command python3 -m tests.harness.skips skip-gate {report}"
    assert "continue-on-error" not in step


def test_the_ios_corpus_runs_in_the_simulator_job_through_both_compilers() -> None:
    """CX-P1-08: the whole corpus on the hosted iOS simulator, on the fixtures' one macOS runner."""

    workflow = _parsed("host-ios.yml")
    for event in ("push", "pull_request"):
        paths = workflow["on"][event]["paths"]
        for path in (
            "tests/targets/ios/**",
            "tests/harness/runner.py",
            ".github/ci/target-applicability.toml",
        ):
            assert path in paths, (event, path)
    job = workflow["jobs"]["simulator"]
    text = _job(_workflow("host-ios.yml"), "simulator")
    # The bundle pins each program's deadline; the run admits it only with the same value.
    assert job["env"]["BTRC_TEST_RUN_TIMEOUT"] == "60"
    reader = _step_containing(text, "nix build .#btrc-native-header")
    assert 'nix develop --profile "$RUNNER_TEMP/btrc-dev-shell-root" --command true' in reader
    steps = {step.get("name"): step for step in job["steps"]}
    names = list(steps)
    # The toolchain is recorded before the compiler builds and the corpus runs.
    assert names.index("Record the Xcode and simulator inventory") < names.index("Build the self-hosted compiler")
    assert steps["Build the self-hosted compiler"]["run"] == "nix develop --command make NIX= btrcc"
    build = " ".join(
        steps["Cross-build every applicable corpus program for the simulator through both compilers"]["run"]
        .replace("\\\n", " ")
        .split()
    )
    assert (
        "nix develop --command python3 -m tests.harness.runner --target ios-aarch64-simulator --frontend both "
        "--compile-only --btrcc bin/btrcc --jobs 3 --output build/target-corpus/build || status=$?"
    ) in build
    # A program that fails to build is a result; only a runner error fails the build step.
    assert 'if [ "$status" -gt 1 ]; then' in build
    run = steps["Run every corpus program on the simulator through both compilers"]
    assert " ".join(run["run"].replace("\\\n", " ").split()) == (
        "nix develop --command python3 -m tests.harness.runner --execute-bundle build/target-corpus/build/bundle "
        "--executor ios-simulator --executor-option device_class=iphone "
        "--executor-option diagnostics=build/target-corpus/diagnostics --output build/target-corpus/run"
    )
    # The corpus gates: a program that fails on the simulator fails the step, and the step the job.
    assert "continue-on-error" not in run
    assert "continue-on-error" not in job
    summary = steps["Publish the corpus counts"]
    assert summary["if"] == "always()" and '>> "$GITHUB_STEP_SUMMARY"' in summary["run"]
    corpus = steps["Retain the corpus run"]
    assert corpus["if"] == "always()" and corpus["uses"] == UPLOAD_ARTIFACT
    assert corpus["with"]["name"] == "target-corpus-ios-simulator"
    # Everything but the bundle's executables.
    assert corpus["with"]["path"].split() == ["build/target-corpus/", "!build/target-corpus/build/bundle/"]
    # The executor the lane names is the one the runner's registry resolves.
    from tests.harness.runner import ExecutorRegistry

    assert ExecutorRegistry().spec("ios-simulator") == "tests.targets.ios.executor:IOSSimulatorExecutor"


@pytest.mark.parametrize("sdk_exit", [0, 7])
def test_android_license_acceptance_preserves_sdkmanager_status(sdk_exit: int) -> None:
    job = _parsed("host-android.yml")["jobs"]["emulator"]
    (command,) = [
        line.strip() for step in job["steps"] for line in step.get("run", "").splitlines() if "--licenses" in line
    ]
    bash = shutil.which("bash")
    assert bash, "the development shell provides bash"
    # sdkmanager consumes a finite set of answers; yes can then receive SIGPIPE.
    # Exercise the actual workflow command under GitHub's bash/pipefail settings.
    script = (
        'accept_sdk_licenses() { read -r answer; test "$answer" = y || return 9; '
        f"return {sdk_exit}; }}\n"
        "sdkmanager=accept_sdk_licenses\n"
        f"{command}\n"
    )
    result = subprocess.run([bash, "-e", "-o", "pipefail", "-c", script], capture_output=True, timeout=10)
    assert result.returncode == sdk_exit, result.stderr.decode(errors="replace")


def test_the_windows_corpus_lane_builds_on_linux_and_runs_each_row_natively() -> None:
    """CX-P1-07: the whole corpus, through both compilers, on hosted x64 and ARM64 Windows."""

    jobs = _parsed("windows.yml")["jobs"]
    build, run = jobs["target-corpus-build"], jobs["target-corpus"]
    assert build["runs-on"] == "ubuntu-latest"
    commands = _code("\n".join(step.get("run", "") for step in build["steps"]))
    assert "nix develop --command make NIX= btrcc" in commands
    assert build["strategy"] == {"fail-fast": "false", "matrix": _plan_matrix("target-corpus-build")}
    compile_step = next(step for step in build["steps"] if "--compile-only" in step.get("run", ""))
    assert compile_step["env"] == {"LABEL": "${{ matrix.label }}"}
    assert (
        'python3 -m tests.harness.runner --target "$LABEL" --frontend both '
        '\\\n  --compile-only --btrcc bin/btrcc --jobs 4 --output "build/target-corpus/$LABEL"'
    ) in commands
    # A program that fails to build is a result; only a runner error fails the build job.
    assert 'if [ "$status" -gt 1 ]; then' in commands
    uploads = {step["with"]["name"]: step["with"] for step in build["steps"] if step.get("uses") == UPLOAD_ARTIFACT}
    bundle = uploads["target-corpus-bundle-${{ matrix.label }}"]
    # bundle.json and the executables, never the linker's PDBs.
    assert bundle["path"].splitlines() == [
        "build/target-corpus/${{ matrix.label }}/bundle/bundle.json",
        "build/target-corpus/${{ matrix.label }}/bundle/*.exe",
    ]
    assert bundle["if-no-files-found"] == "error"
    assert "target-corpus-build-reports-${{ matrix.label }}" in uploads
    # Each row runs on a hosted runner of its own architecture with a native interpreter.
    rows = [shard.row for shard in TIERS.shards if shard.job == "windows.yml/target-corpus"]
    assert rows == [
        {
            "target": "windows-x64",
            "label": "windows-x86_64",
            "runner": "windows-latest",
            "python": "x64",
        },
        {
            "target": "windows-arm64",
            "label": "windows-aarch64",
            "runner": "windows-11-arm",
            "python": "arm64",
        },
    ]
    assert run["needs"] == ["scope", "target-corpus-build"]
    assert run["runs-on"] == "${{ matrix.runner }}"
    # Each row gates the run: a program that fails on its row fails the row's job.
    assert "continue-on-error" not in run
    # The bundle pins each program's deadline; admission refuses another value.
    assert build["env"]["BTRC_TEST_RUN_TIMEOUT"] == run["env"]["BTRC_TEST_RUN_TIMEOUT"]
    setup = next(step for step in run["steps"] if str(step.get("uses", "")).startswith("actions/setup-python@"))
    assert setup["with"]["architecture"] == "${{ matrix.python }}"
    download = next(step for step in run["steps"] if str(step.get("uses", "")).startswith("actions/download-artifact@"))
    assert download["with"] == {
        "name": "target-corpus-bundle-${{ matrix.label }}",
        "path": "build/target-corpus/bundle",
    }
    executed = _code("\n".join(step.get("run", "") for step in run["steps"]))
    assert (
        "python -m tests.harness.runner --execute-bundle build/target-corpus/bundle "
        "--executor windows-native --output build/target-corpus/run"
    ) in executed
    assert '>> "$GITHUB_STEP_SUMMARY"' in executed
    final = run["steps"][-1]
    assert final["if"] == "always()" and final["uses"] == UPLOAD_ARTIFACT
    assert final["with"]["name"] == "target-corpus-run-${{ matrix.target }}"
    assert final["with"]["path"] == "build/target-corpus/run/"
    # The executor the lane names is the one the runner's registry resolves.
    from tests.harness.runner import ExecutorRegistry

    assert ExecutorRegistry().spec("windows-native") == "tests.targets.windows.executor:WindowsNativeExecutor"


def test_the_android_corpus_lane_is_tiered_beside_untiered_fixture_jobs() -> None:
    """host-android.yml plans only its corpus jobs from .github/ci/tiers.toml, with the core workflows' scope job."""

    workflow = "host-android.yml"
    document = _parsed(workflow)
    jobs = document["jobs"]
    assert document["env"]["CI_WORKFLOW"] == workflow
    ci_scope = dict(_parsed("ci.yml")["jobs"]["scope"])
    assert (
        ci_scope.pop("if")
        == "${{ github.event_name != 'workflow_dispatch' || (inputs.focus != 'bench-diagnostic' && inputs.focus != 'unit-diagnostic') }}"
    )
    assert jobs["scope"] == ci_scope
    tiered = [entry for entry in TIERS.jobs if entry.workflow == workflow]
    listed = {entry.job for entry in tiered}
    assert listed == {"target-corpus-build", "target-corpus-compile", "target-corpus"}
    assert set(jobs) - listed == {"scope", "local", "tooling", "emulator"}
    assert jobs["local"] == {"uses": LOCAL_PASSES, "permissions": {"statuses": "read"}}
    for name in listed:
        assert jobs[name]["if"] == f"contains({PLAN}.jobs, '{name}')", name
        assert jobs[name]["needs"] in ("scope", ["scope", "target-corpus-build"]), name
    for name in ("tooling", "emulator"):
        assert "scope" not in str(jobs[name].get("needs")), name
    # Every change the plan would select must also start the workflow.
    # A matrix job's tiers are its shards'.
    conditions = [entry.condition for entry in tiered if entry.key is None]
    conditions += [shard.condition for shard in TIERS.shards if shard.job.startswith(f"{workflow}/")]
    for condition in conditions:
        assert set(condition.tiers) == {"main", "extended", "release"}, condition
        for event in ("push", "pull_request"):
            assert set(condition.changed_paths) <= set(document["on"][event]["paths"]), (event, condition)


def test_the_android_corpus_lane_builds_on_linux_and_runs_on_a_kvm_emulator() -> None:
    """CX-P1-09: the whole corpus, through both compilers, on a hosted Android emulator."""

    jobs = _parsed("host-android.yml")["jobs"]
    build, compile_only, run = jobs["target-corpus-build"], jobs["target-corpus-compile"], jobs["target-corpus"]
    for job, label in ((build, "android-x86_64"), (compile_only, "android-aarch64")):
        assert job["runs-on"] == "ubuntu-latest", label
        commands = _code("\n".join(step.get("run", "") for step in job["steps"]))
        assert "nix develop --command make NIX= btrcc" in commands, label
        assert '"$sdkmanager" --install "ndk;$ndk"' in commands, label
        assert 'echo "ANDROID_NDK_HOME=$ANDROID_SDK_ROOT/ndk/$ndk" >> "$GITHUB_ENV"' in commands, label
        assert f"python3 -m tests.harness.runner --target {label} --frontend both" in commands, label
        assert f"--compile-only --btrcc bin/btrcc --jobs 4 --output build/target-corpus/{label}" in commands, label
        # A program that fails to build is a result; only a runner error fails the build job.
        assert 'if [ "$status" -gt 1 ]; then' in commands, label
        assert f"python3 -m tests.targets.summary build/target-corpus/{label}/target-run.json" in commands, label
        final = job["steps"][-1]
        assert final["if"] == "always()" and final["uses"] == UPLOAD_ARTIFACT, label
        assert final["with"]["name"] == f"target-corpus-build-reports-{label}", label
    uploads = {step["with"]["name"]: step["with"] for step in build["steps"] if step.get("uses") == UPLOAD_ARTIFACT}
    bundle = uploads["target-corpus-bundle-android-x86_64"]
    assert bundle["path"] == "build/target-corpus/android-x86_64/bundle/"
    assert bundle["if-no-files-found"] == "error"
    # android-aarch64 has no hosted runner to execute on natively: compile-only, and no bundle leaves.
    assert not any("bundle" in step.get("with", {}).get("name", "") for step in compile_only["steps"])
    rows = [shard.row for shard in TIERS.shards if shard.job == "host-android.yml/target-corpus"]
    assert rows == [
        {
            "target": f"android-x64-api{api}",
            "label": "android-x86_64",
            "api": api,
            "runner": "ubuntu-latest",
        }
        for api in ("29", "36")
    ]
    assert run["needs"] == ["scope", "target-corpus-build"]
    assert run["runs-on"] == "${{ matrix.runner }}"
    assert run["strategy"]["matrix"] == _plan_matrix("target-corpus")
    assert run["strategy"]["fail-fast"] == "false"
    # Each row gates the run: a program that fails on its row fails the row's job.
    assert "continue-on-error" not in run
    # The bundle pins each program's deadline; admission refuses another value.
    assert build["env"]["BTRC_TEST_RUN_TIMEOUT"] == run["env"]["BTRC_TEST_RUN_TIMEOUT"]
    assert compile_only["env"]["BTRC_TEST_RUN_TIMEOUT"] == run["env"]["BTRC_TEST_RUN_TIMEOUT"]
    download = next(step for step in run["steps"] if str(step.get("uses", "")).startswith("actions/download-artifact@"))
    assert download["with"] == {
        "name": "target-corpus-bundle-${{ matrix.label }}",
        "path": "build/target-corpus/bundle",
    }
    executed = _code("\n".join(step.get("run", "") for step in run["steps"]))
    assert "sudo udevadm trigger --name-match=kvm" in executed
    assert "python3 -m tests.targets.android.sdk packages --api ${{ matrix.api }}" in executed
    assert 'python3 -m tests.targets.android.sdk install-archives --sdk "$ANDROID_SDK_ROOT"' in executed
    assert 'python3 -m tests.targets.android.sdk verify --sdk "$ANDROID_SDK_ROOT" --api ${{ matrix.api }}' in executed
    assert (
        "python -m tests.harness.runner --execute-bundle build/target-corpus/bundle --executor android-emulator"
    ) in executed
    for option in ("boot=true", "state=build/android-avds", "api=${{ matrix.api }}"):
        assert f"--executor-option {option}" in executed, option
    assert "--output build/target-corpus/run" in executed
    assert (
        'python -m tests.targets.summary build/target-corpus/run/target-run.json >> "$GITHUB_STEP_SUMMARY"' in executed
    )
    final = run["steps"][-1]
    assert final["if"] == "always()" and final["uses"] == UPLOAD_ARTIFACT
    assert final["with"]["name"] == "target-corpus-run-${{ matrix.target }}"
    assert final["with"]["path"].split() == [
        "build/target-corpus/run/",
        "build/android-avds/*.log",
        "build/android-avds/*-process.json",
    ]
    fixture_evidence = next(step for step in jobs["emulator"]["steps"] if step.get("name") == "Retain the results")
    assert fixture_evidence["if"] == "always()" and fixture_evidence["uses"] == UPLOAD_ARTIFACT
    assert "build/android-avds/**/*-process.json" in fixture_evidence["with"]["path"].split()
    # The executor the lane names is the one the runner's registry resolves.
    from tests.harness.runner import ExecutorRegistry

    assert ExecutorRegistry().spec("android-emulator") == "tests.targets.android.executor:AndroidEmulatorExecutor"


def test_windows_arm64_lane_keeps_cross_and_native_qualification_separate() -> None:
    workflow = _parsed("windows-arm64.yml")
    cross, native = workflow["jobs"]["cross"], workflow["jobs"]["native"]
    assert cross["runs-on"] == "ubuntu-latest"
    assert native["runs-on"] == "windows-11-arm" and native["needs"] == "cross"
    setup = next(step for step in native["steps"] if step.get("uses", "").startswith("actions/setup-python@"))
    assert setup["with"]["architecture"] == "arm64"
    commands = "\n".join(step.get("run", "") for step in native["steps"])
    assert (
        "python -m src.compiler.build stage-package build/python-package && python -m pip install './build/python-package[dev]'"
        in commands
    )
    assert "python -m unittest tests.targets.windows_toolchain.test_arm64 -v" in commands
    assert "./tests/targets/windows_toolchain/test_probe.ps1" in commands
    compiler = next(step for step in native["steps"] if "arm64 native --cross" in step.get("run", ""))
    assert compiler["timeout-minutes"] == "210"
    assert "--cross-summary build/windows-arm64-input/summary.json" in compiler["run"]
    assert "--out build/windows-arm64-native" in compiler["run"]
    probe = next(step for step in native["steps"] if "msvc_probe.ps1" in step.get("run", ""))
    assert probe["if"] == "${{ !cancelled() }}" and probe["timeout-minutes"] == "15"
    evidence = native["steps"][-1]
    assert evidence["if"] == "always()" and evidence["uses"] == UPLOAD_ARTIFACT
    assert set(evidence["with"]["path"].splitlines()) == {"build/windows-arm64-native", "build/windows-arm64-msvc"}


def test_windows_runtime_dispatch_requires_native_execution_without_compiler_builds() -> None:
    workflow = _parsed("windows-arm64.yml")
    jobs = workflow["jobs"]
    runtime = jobs["daemon-runtime"]
    assert jobs["cross"]["if"] == "github.event_name != 'workflow_dispatch' || inputs.focus == 'full'"
    assert runtime["needs"] == "daemon-build"
    assert jobs["daemon-build"]["if"] == (
        "github.event_name == 'workflow_dispatch' && (inputs.focus == 'daemon-corpus' || inputs.focus == 'daemon-posix')"
    )
    assert runtime["if"] == (
        "${{ !cancelled() && github.event_name == 'workflow_dispatch' && "
        "(inputs.focus == 'bootstrap-io' || inputs.focus == 'daemon-runtime' || "
        "(inputs.focus == 'daemon-corpus' && needs.daemon-build.result == 'success')) }}"
    )
    windows_targets = {
        row.zig_target: row.label
        for row in TARGET_ROWS
        if row.operating_system == "windows" and row.environment == "gnu"
    }
    assert {row["target"]: row["label"] for row in runtime["strategy"]["matrix"]["include"]} == windows_targets
    assert runtime["strategy"]["matrix"]["include"] == [
        {
            "runner": "windows-latest",
            "architecture": "X64",
            "target": "x86_64-windows-gnu",
            "python": "x64",
            "label": "windows-x86_64",
        },
        {
            "runner": "windows-11-arm",
            "architecture": "Arm64",
            "target": "aarch64-windows-gnu",
            "python": "arm64",
            "label": "windows-aarch64",
        },
    ]
    commands = "\n".join(step.get("run", "") for step in runtime["steps"])
    assert "ProcessArchitecture.ToString() -ne '${{ matrix.architecture }}'" in commands
    assert "Get-FileHash zig.zip -Algorithm SHA256" in commands
    assert "-std=c11 -pedantic-errors -Wall -Wextra -Werror" in commands
    assert "& ./build/windows-runtime/harness.exe @arguments" in commands
    assert "windows-launch-seam PASS" in commands and "windows-bootstrap-io PASS" in commands
    assert (
        "tests/unit/python/test_windows_daemon_image.py tests/unit/python/test_windows_daemon_transfer.py" in commands
    )
    assert "-k '${{ matrix.label }} and native'" in commands
    assert "len(t)==7" in commands and "('skipped','failure','error')" in commands
    assert "nix develop" not in commands
    for step in runtime["steps"]:
        if "btrcc" in step.get("run", ""):
            assert step["if"] == "${{ inputs.focus == 'daemon-corpus' }}"
    evidence = runtime["steps"][-2]
    assert evidence["if"] == "always()" and evidence["uses"] == UPLOAD_ARTIFACT
    assert evidence["with"]["path"] == "build/windows-runtime"


def test_windows_daemon_corpus_runs_both_frontends_with_build_receipts() -> None:
    workflow = _parsed("windows-arm64.yml")
    assert "daemon-corpus" in workflow["on"]["workflow_dispatch"]["inputs"]["focus"]["options"]
    assert "daemon-posix" in workflow["on"]["workflow_dispatch"]["inputs"]["focus"]["options"]
    steps = workflow["jobs"]["daemon-runtime"]["steps"]
    harness = next(step for step in steps if "zig cc -target" in step.get("run", "") and "harness.exe" in step["run"])
    assert harness["if"] == "${{ inputs.focus != 'daemon-corpus' }}"
    companion = next(step for step in steps if "test_windows_daemon_image.py" in step.get("run", ""))
    assert companion["if"] == "${{ !cancelled() && inputs.focus == 'daemon-runtime' }}"
    identity = next(step for step in steps if "compiler_digest or owned_unchanged_generation" in step.get("run", ""))
    assert identity["if"] == "${{ inputs.focus == 'daemon-corpus' }}"
    producer = workflow["jobs"]["daemon-build"]
    assert producer["runs-on"] == "ubuntu-latest"
    build = next(step for step in producer["steps"] if "src.compiler.build transpile" in step.get("run", ""))
    assert "--entry src/compiler/btrc/BtrccMain.btrc --target linux-x86_64" in build["run"]
    assert "src.compiler.build compile" in build["run"] and "-O0" in build["run"]
    assert "-std=c11 -pedantic-errors -Wall -Wextra -Werror" in build["run"]
    portable = next(step for step in producer["steps"] if "tests/harness/runner.py" in step.get("run", ""))
    assert 'BTRC_TEST_BTRCC="$PWD/build/windows-daemon/btrcc"' in portable["run"]
    assert "-k Daemon --compilers both" in portable["run"]
    assert "len(cases) == 6" in portable["run"]
    assert "('failure', 'error', 'skipped')" in portable["run"]
    linux_evidence = next(
        step for step in producer["steps"] if step.get("with", {}).get("name") == "daemon-corpus-linux"
    )
    assert linux_evidence["if"] == "always()" and linux_evidence["uses"] == UPLOAD_ARTIFACT
    assert "build/windows-daemon/linux" in linux_evidence["with"]["path"]
    bundle = next(step for step in producer["steps"] if "tests.harness.runner" in step.get("run", ""))
    assert bundle["if"] == "inputs.focus == 'daemon-corpus'"
    assert "for label in windows-x86_64 windows-aarch64" in bundle["run"]
    assert "--frontend both" in bundle["run"] and "--compile-only" in bundle["run"]
    assert "--program stdlib/Daemon.btrc --program stdlib/DaemonToken.btrc" in bundle["run"]
    downloads = [step for step in steps if step.get("uses", "").startswith("actions/download-artifact@")]
    assert len(downloads) == 1 and downloads[0]["with"]["name"] == "daemon-corpus-${{ matrix.label }}"
    assert downloads[0]["with"]["path"] == "build/windows-runtime/input"
    execute = next(step for step in steps if "tests.harness.runner" in step.get("run", ""))
    assert execute["if"] == "${{ inputs.focus == 'daemon-corpus' }}"
    assert "--frontend both" in execute["run"] and "--executor windows-native" in execute["run"]
    assert "--execute-bundle 'build/windows-runtime/input/${{ matrix.label }}/bundle'" in execute["run"]
    assert "len(r['results']) == 4" in execute["run"]
    assert "all(x['status'] == 'passed' for x in r['results'])" in execute["run"]
    assert "{'reference', 'selfhost'}" in execute["run"]


def test_the_linux_gui_shard_runs_each_session_and_keeps_its_evidence() -> None:
    """CL-UIA-11: the GUI and audio suites under native Wayland, gating every tier that runs them."""

    job = _parsed("ci.yml")["jobs"]["linux-gui"]
    assert job["name"] == "linux-gui (${{ matrix.cell }})"
    assert job["timeout-minutes"] == "120"
    assert job["runs-on"] == "ubuntu-latest"
    rows = [shard.row for shard in TIERS.shards if shard.job == "ci.yml/linux-gui"]
    # Native Wayland is Linux's shipping GUI provider and gates every GUI tier.
    assert rows == [
        {
            "cell": f"wayland-{index}",
            "session": "wayland",
            "index": str(index),
            "count": "6",
        }
        for index in range(6)
    ]
    assert "continue-on-error" not in job
    gating = [row for row in rows if row["session"] == "wayland"]
    assert TIERS.plan("ci.yml", "main")["matrix"]["linux-gui"]["include"] == gating
    for tier in ("extended", "release", "native-gui"):
        plan = TIERS.plan("ci.yml", tier)
        assert plan["matrix"]["linux-gui"]["include"] == rows, tier
    # A pull request or lane that touches a GUI path runs the gating Wayland session.
    for tier in ("pr", "lane"):
        touched = TIERS.plan("ci.yml", tier, [LINUX_AUDIO_SOURCE])
        assert touched["matrix"]["linux-gui"]["include"] == gating, tier
    assert "linux-gui" not in TIERS.plan("ci.yml", "docs")["jobs"]
    assert "linux-gui" not in TIERS.plan("ci.yml", "pr", [MACOS_GUI_SOURCE])["jobs"]
    assert "linux-gui" in TIERS.plan("ci.yml", "pr", [LINUX_AUDIO_SOURCE])["jobs"]
    for macos_only in (
        "tests/native/audio/CoreAudioDevice.btrc",
        "tests/native/gui/MacOSTextFieldConformance.btrc",
        "tests/unit/python/test_native_gui_appkit.py",
        "tests/unit/python/test_native_ui_shell_macos.py",
        "tests/unit/python/test_native_objective_c_blocks.py",
    ):
        assert "linux-gui" not in TIERS.plan("ci.yml", "pr", [macos_only])["jobs"], macos_only
    for linux in (IMAGE_SOURCE, "tests/unit/python/test_build_safety.py"):
        assert "linux-gui" in TIERS.plan("ci.yml", "pr", [linux])["jobs"], linux
    # One container run of the shard target per row, with the CI shard budgets.
    commands = _job_commands(job, "ci.yml", "linux-gui")
    for row in rows:
        assert (
            'podman run --rm --init -v "$PWD:/workspace" -e PYTEST_ADDOPTS btrc-devcontainer:latest make NIX= PYTEST_WORKERS=4 '
            f"BTRC_TEST_TRANSPILE_TIMEOUT=600 BTRC_TEST_RUN_TIMEOUT=60 GUI_SESSION={row['session']} "
            f"GUI_PARTITION={row['index']} GUI_PARTITIONS=6 test-shard-gui"
        ) in commands
    steps = job["steps"]
    evidence, junit, skips = steps[-3:]
    assert all(step["if"] == "always()" and step["uses"] == UPLOAD_ARTIFACT for step in (evidence, junit, skips))
    assert evidence["with"]["name"] == "gui-evidence-ci-linux-gui-${{ matrix.cell }}"
    for path in ("build/linux-gui/${{ matrix.cell }}/*.json", "build/ui-shell/"):
        assert path in evidence["with"]["path"], path
    assert junit["with"]["name"] == "junit-ci-linux-gui-${{ matrix.cell }}"
    assert junit["with"]["path"] == "build/linux-gui/${{ matrix.cell }}/junit.xml"
    # Each protocol runs its focused suite and AT-SPI dump in one headless session.
    makefile = _make_rules()
    recipe = _makefile_recipe(makefile, "test-shard-gui")
    assert ".github/ci/headless-session.sh --$(GUI_SESSION) --" in recipe
    assert (
        "python3 -m tests.harness.gui status-notifier-watcher -- python3 -m tests.harness.gui session-evidence"
        in recipe
    )
    assert "tests.harness.gui session-evidence --output $(GUI_SHARD_DIR)" in recipe
    assert "python3 -m tests.harness.gui run" in recipe
    assert "--selectors $(GUI_SHARD_TESTS) -- $(PYTEST_ARGS)" in recipe
    assert "--index $(GUI_PARTITION) --count $(GUI_PARTITIONS)" in recipe
    assert "BTRC_TEST_RUNNER=linux-devcontainer" in recipe
    assert "$(SKIP_GATE) build/skip-report-gui-$(GUI_CELL).json" in recipe
    # Both sessions run the same list: nothing in it is bound to one protocol.
    assert "GUI_SHARD_TESTS := $(NATIVE_GUI_TESTS)" in makefile.splitlines()
    assert "test_native_linux_providers.py" in makefile


@pytest.mark.parametrize("job_name", ["tests", "native-gui"])
def test_macos_reader_is_rooted_and_observed_through_job_failure(job_name: str) -> None:
    job = _job(_workflow("macos.yml"), job_name)
    build = _step_containing(job, "nix build .#btrc-native-header")
    assert '--out-link "$RUNNER_TEMP/btrc-native-header-root"' in build
    assert "--no-link" not in build
    assert 'test -x "$reader"' in build and 'test "$exported" = "$reader"' in build
    # The rest of the shell's closure is rooted too, before any test runs.
    assert 'nix develop --profile "$RUNNER_TEMP/btrc-dev-shell-root" --command true' in build
    pre = _step_containing(job, "--phase pre")
    post = _step_containing(job, "--phase post")
    for step in (pre, post):
        assert "/usr/bin/python3 -B .github/ci/toolchain.py" in step
        assert '--reader-root "$RUNNER_TEMP/btrc-native-header-root" --evidence build/native-reader' in step
        assert "timeout-minutes: 2" in step and "nix develop" not in step
    assert "if: always()" in post
    upload = _step_containing(job, "path: build/native-reader/")
    assert "if: always()" in upload and UPLOAD_ARTIFACT in upload
    assert "matrix.shard" in upload if job_name == "tests" else "native-reader-macos-native-gui" in upload
    assert job.index("--phase pre") < job.index("make NIX=") < job.index("--phase post")
    assert "nix-store --delete" not in job and "--gc" not in job


@pytest.mark.parametrize("optional_argument", ["", " -e"])
@pytest.mark.parametrize("missing", ["reader", "interpreter", "backend", "closure", "root", None])
def test_reader_evidence_distinguishes_missing_launch_dependencies(
    tmp_path: Path, missing: str | None, optional_argument: str
) -> None:
    from types import SimpleNamespace

    from toolchain import NativeReaderProbe

    store = tmp_path / "store"
    (store / "bin").mkdir(parents=True)
    interpreter = tmp_path / "bash"
    interpreter.write_text("interpreter bytes")
    interpreter.chmod(0o755)
    reader = store / "bin/btrc-native-header"
    reader.write_text(f"#! {interpreter}{optional_argument}\nexec wrapped\n")
    reader.chmod(0o755)
    backend = store / "bin/.btrc-native-header-wrapped"
    backend.write_text("native bytes")
    backend.chmod(0o755)
    dependency = tmp_path / "dependency"
    dependency.mkdir()
    root = tmp_path / "root"
    root.symlink_to(store)
    commands = []

    def query(command, **kwargs):
        commands.append(command)
        assert command == ["nix-store", "--query", "--requisites", str(store)]
        assert kwargs["timeout"] == 30 and kwargs["check"] is False
        return SimpleNamespace(returncode=0, stdout=f"{store}\n{dependency}\n", stderr="")

    evidence = tmp_path / "evidence"
    probe = NativeReaderProbe(root, evidence, query)
    assert probe.capture("pre") == 0
    before = json.loads((evidence / "pre.json").read_text())
    assert before["files"]["interpreter"]["path"] == str(interpreter)
    assert before["interpreter_arguments"] == (["-e"] if optional_argument else [])
    removed = {"reader": reader, "interpreter": interpreter, "backend": backend, "closure": dependency, "root": root}
    if missing is not None:
        path = removed[missing]
        if missing == "closure":
            path.rmdir()
        else:
            path.unlink()
    assert probe.capture("post") == (0 if missing is None else 1)
    report = json.loads((evidence / "post.json").read_text())
    assert len(commands) == 2 and report["store"] == str(store)
    if missing in ("reader", "interpreter", "backend"):
        assert report["files"][missing]["exists"] is False
    elif missing == "closure":
        assert report["closure"][str(dependency)] is False
    elif missing == "root":
        assert report["root"]["exists"] is False
    else:
        assert report["usable"] and report["unchanged"]


def test_reader_post_evidence_preserves_admitted_closure_when_query_fails(tmp_path: Path) -> None:
    from types import SimpleNamespace

    from toolchain import NativeReaderProbe

    evidence = tmp_path / "evidence"
    evidence.mkdir()
    lost = tmp_path / "lost-store-path"
    (evidence / "pre.json").write_text(json.dumps({"store": str(lost), "closure": {str(lost): True}}))

    def query(command, **kwargs):
        return SimpleNamespace(returncode=1, stdout="", stderr="path is not valid")

    assert NativeReaderProbe(tmp_path / "absent-root", evidence, query).capture("post") == 1
    report = json.loads((evidence / "post.json").read_text())
    assert report["closure"] == {str(lost): False}
    assert report["query"]["returncode"] == 1 and report["query"]["stderr"] == "path is not valid"


def test_linux_e40_has_serial_cells_and_complete_artifacts() -> None:
    job = _parsed("ci.yml")["jobs"]["linux-e40"]
    assert job["name"] == "linux-e40 (${{ matrix.cell }})"
    assert "continue-on-error" not in job
    assert job["timeout-minutes"] == "90"
    rows = [shard.row for shard in TIERS.shards if shard.job == "ci.yml/linux-e40"]
    expected = {
        ("wayland", frontend, variant, f"wayland-{frontend}-{variant}")
        for frontend in ("python", "selfhost")
        for variant in ("plain", "sanitized")
    }
    assert len(rows) == 4
    assert {(row["session"], row["frontend"], row["variant"], row["cell"]) for row in rows} == expected
    gating = [row for row in rows if row["session"] == "wayland"]
    assert TIERS.plan("ci.yml", "main")["matrix"]["linux-e40"]["include"] == gating
    for tier in ("extended", "release", "native-gui"):
        assert TIERS.plan("ci.yml", tier)["matrix"]["linux-e40"]["include"] == rows
    for tier in ("pr", "lane"):
        touched = TIERS.plan("ci.yml", tier, [LINUX_GUI_SOURCE])
        assert touched["matrix"]["linux-e40"]["include"] == gating
        assert "linux-e40" not in TIERS.plan("ci.yml", tier, [MACOS_GUI_SOURCE])["jobs"]
    assert "linux-e40" not in TIERS.plan("ci.yml", "docs")["jobs"]
    commands = _job_commands(job, "ci.yml", "linux-e40")
    executions = [command for command in commands if "test-e40-linux" in command]
    assert len(executions) == len(rows)
    expected_commands = {
        'podman run --rm --init -v "$PWD:/workspace" btrc-devcontainer:latest make NIX= '
        "BTRC_TEST_TRANSPILE_TIMEOUT=600 BTRC_TEST_RUNNER=linux-devcontainer "
        f"E40_SESSION={row['session']} E40_FRONTEND={row['frontend']} E40_VARIANT={row['variant']} test-e40-linux"
        for row in rows
    }
    assert set(executions) == expected_commands
    uploads = {step.get("name"): step for step in job["steps"] if step.get("uses") == UPLOAD_ARTIFACT}
    evidence = uploads["Retain native evidence and provenance"]
    assert evidence["if"] == "always()"
    assert evidence["with"]["if-no-files-found"] == "error"
    for suffix in ("json", "csv", "txt"):
        assert f"build/e40/${{{{ matrix.cell }}}}/**/*.{suffix}" in evidence["with"]["path"]
    assert uploads["Retain the JUnit results"]["with"]["path"] == "build/e40/${{ matrix.cell }}/junit.xml"
    assert uploads["Retain the skip report"]["with"]["path"] == SKIP_REPORTS


def test_e40_moves_from_parallel_stages_to_explicit_serial_full_test_stage() -> None:
    makefile = _make_rules()
    for target in ("test-suite", "test-unit", "test-shard-unit", "test-native-gui", "test-shard-gui"):
        body = makefile.split(f"\n{target}:", 1)[1].split("\n\n", 1)[0]
        assert '-m "not e40_qualification"' in body, target
    # The gate's parallel stages hold no E40 run; the bursts are its last line, in a make of their own.
    assert "TEST_STAGES := test-suite test-boundaries bootstrap\n" in makefile
    full = makefile.split("\ntest:", 1)[1].split("\n\n", 1)[0]
    assert full.rstrip().splitlines()[-1].startswith("\t$(MAKE) $(STAGE_FLAGS) test-e40 ")
    serial = makefile.split("\ntest-e40:", 1)[1].split("\n\n", 1)[0]
    assert '-m "e40_qualification and not nightly"' in serial and "$(PYTEST_SERIAL_ARGS) -n 0" in serial
    nightly = makefile.split("\ntest-nightly:", 1)[1].split("\n\n", 1)[0]
    assert '-m "e40_qualification and nightly"' in nightly and "$(PYTEST_SERIAL_ARGS) -n 0" in nightly
    assert "BTRC_UI2_HOSTED_E40" not in nightly and "CI=true" not in nightly
    assert "BTRC_UI2_HOSTED_E40" not in serial and "CI=true" not in serial
    linux = makefile.split("\ntest-e40-linux:", 1)[1].split("\n\n", 1)[0]
    assert "$(E40_BTRCC_BUILD)" in linux
    assert "E40_BTRCC_BUILD = $(if $(filter selfhost,$(E40_FRONTEND)),$(TEST_BTRCC_BUILD))" in makefile
    assert "python3 -m tests.harness.gui e40" in linux
    assert "test_native_ui_*.py tests/unit/python/test_native_ui2_*.py" in makefile


def test_macos_e40_runs_four_required_hosted_cells_with_retained_evidence() -> None:
    job = _parsed("macos.yml")["jobs"]["macos-e40"]
    assert job["runs-on"] == "macos-15"
    assert job["name"] == "macos-e40 (${{ matrix.cell }})"
    assert job["timeout-minutes"] == "90"
    assert "continue-on-error" not in job
    rows = [shard.row for shard in TIERS.shards if shard.job == "macos.yml/macos-e40"]
    assert len(rows) == 4
    assert {(row["frontend"], row["variant"], row["cell"]) for row in rows} == {
        (frontend, variant, f"macos-{frontend}-{variant}")
        for frontend in ("reference", "selfhost")
        for variant in ("plain", "sanitized")
    }
    for tier in ("main", "extended", "release", "native-gui"):
        assert TIERS.plan("macos.yml", tier)["matrix"]["macos-e40"]["include"] == rows
    for tier in ("pr", "lane"):
        assert "macos-e40" in TIERS.plan("macos.yml", tier, [MACOS_GUI_SOURCE])["jobs"]
        assert "macos-e40" not in TIERS.plan("macos.yml", tier, [HTTP_SOURCE])["jobs"]
    assert "macos-e40" not in TIERS.plan("macos.yml", "docs")["jobs"]
    executions = [command for command in _job_commands(job, "macos.yml", "macos-e40") if "test-e40-macos" in command]
    assert len(executions) == 4
    assert set(executions) == {
        "nix develop --command make NIX= BTRC_TEST_TRANSPILE_TIMEOUT=600 "
        f"E40_FRONTEND={row['frontend']} E40_VARIANT={row['variant']} test-e40-macos"
        for row in rows
    }
    execution = next(step for step in job["steps"] if "test-e40-macos" in step.get("run", ""))
    assert execution["env"] == {"CI": "true", "BTRC_UI2_HOSTED_E40": "1"}
    uploads = {step.get("name"): step for step in job["steps"] if step.get("uses") == UPLOAD_ARTIFACT}
    for suffix in ("json", "csv", "txt"):
        assert (
            f"build/e40/${{{{ matrix.cell }}}}/**/*.{suffix}"
            in uploads["Retain native evidence and provenance"]["with"]["path"]
        )
    assert uploads["Retain native evidence and provenance"]["with"]["if-no-files-found"] == "error"
    assert uploads["Retain the JUnit results"]["with"]["path"] == "build/e40/${{ matrix.cell }}/junit.xml"
    assert uploads["Retain the skip report"]["with"]["name"] == "skip-report-macos-macos-e40-${{ matrix.cell }}"


def test_e40_hosted_admission_is_confined_to_its_dedicated_workflow_step() -> None:
    document = _parsed("macos.yml")
    assert "BTRC_UI2_HOSTED_E40" not in document["env"]
    admitted = []
    for name, job in document["jobs"].items():
        assert "BTRC_UI2_HOSTED_E40" not in job.get("env", {})
        for step in job.get("steps", []):
            if "BTRC_UI2_HOSTED_E40" in step.get("env", {}):
                admitted.append((name, step))
    assert len(admitted) == 2 and {name for name, _ in admitted} == {"macos-e40", "macos-e40-diagnostic"}
    steps = dict(admitted)
    assert "test-e40-macos" in steps["macos-e40"]["run"]
    assert steps["macos-e40"]["env"] == {"CI": "true", "BTRC_UI2_HOSTED_E40": "1"}
    assert document["jobs"]["macos-e40-diagnostic"]["if"] == (
        "github.event_name == 'workflow_dispatch' && inputs.focus == 'e40-diagnostic'"
    )
    assert steps["macos-e40-diagnostic"]["name"] == "Observe exactly two existing native tracking cases"
    recipe = _makefile_recipe(_make_rules(), "test-e40-macos")
    assert "BTRC_UI2_HOSTED_E40" not in recipe and "CI=true" not in recipe
    assert "$(E40_BTRCC_BUILD)" in recipe
    assert "env $(E40_BTRCC) python3 -m tests.harness.gui e40 --provider macos" in recipe


def test_bench_diagnostic_is_manual_only_and_preserves_the_ordinary_guard() -> None:
    document = _parsed("ci.yml")
    job = document["jobs"]["bench-diagnostic"]
    assert job["if"] == "${{ github.event_name == 'workflow_dispatch' && inputs.focus == 'bench-diagnostic' }}"
    assert "needs" not in job
    assert job["runs-on"] == "ubuntu-latest"
    assert job["steps"][0]["with"]["fetch-depth"] == "0"
    assert all(entry.job != "bench-diagnostic" for entry in TIERS.jobs)
    run = next(step for step in job["steps"] if "tests.benchmarks.diagnostic" in step.get("run", ""))
    assert run["env"] == {"CANDIDATE": "${{ github.sha }}"}
    assert 'python3 -m tests.benchmarks.diagnostic --candidate "$CANDIDATE"' in run["run"]
    assert 'podman run --rm --init -v "$PWD:/workspace" btrc-devcontainer:latest' in run["run"]
    assert "podman image inspect" in run["run"]
    assert not re.search(r"(?:printenv|env >|--peak-tolerance|bench-baseline)", run["run"])
    upload = job["steps"][-1]
    assert upload["if"] == "always()"
    assert upload["with"]["path"] == "build/bench-diagnostic/"
    assert upload["with"]["if-no-files-found"] == "error"
    assert document["jobs"]["bench"]["if"] == f"contains({PLAN}.jobs, 'bench')"
    assert 'BENCH_ARGS="--repeat 3 --strict --timings relative"' in _job(_workflow("ci.yml"), "bench")


def test_mac_loop_diagnostic_is_opt_in_and_preserves_exact_native_trials() -> None:
    document = _parsed("macos.yml")
    job = document["jobs"]["macos-e40-diagnostic"]
    assert job["if"] == "github.event_name == 'workflow_dispatch' && inputs.focus == 'e40-diagnostic'"
    assert "needs" not in job and "strategy" not in job
    assert job["runs-on"] == "${{ inputs.diagnostic_runner || 'macos-15' }}"
    assert job["timeout-minutes"] == "30"
    installers = {step["uses"].split("@")[0]: step for step in job["steps"] if "nix-action@" in step.get("uses", "")}
    assert installers["DeterminateSystems/determinate-nix-action"]["if"] == (
        "inputs.diagnostic_runner != 'macos-15-intel'"
    )
    assert installers["cachix/install-nix-action"]["if"] == "inputs.diagnostic_runner == 'macos-15-intel'"
    assert installers["cachix/install-nix-action"]["with"]["install_url"] == (
        "https://releases.nixos.org/nix/nix-2.35.2/install"
    )
    reader = next(step["run"] for step in job["steps"] if step.get("name") == "Build the native header reader")
    assert "inputs.diagnostic_runner == 'macos-15-intel' && 'x86_64' || 'arm64'" in reader
    run = next(
        step for step in job["steps"] if step.get("name") == "Observe exactly two existing native tracking cases"
    )
    assert run["env"] == {
        "CI": "true",
        "BTRC_UI2_HOSTED_E40": "1",
        "BTRC_UI2_E40_TRACE": "1",
        "BTRC_UI2_E40_TRIAL": "${{ inputs.diagnostic_trial || 'slider' }}",
        "BTRC_UI2_E40_ARTIFACTS": "build/e40-diagnostic/native",
        "BTRC_TEST_TRANSPILE_TIMEOUT": "600",
    }
    script = run["run"]
    selection = script[script.index('case "$BTRC_UI2_E40_TRIAL"') : script.index("printf '%s\\n'")]
    for trial in ("slider", "resize", "bursts", "resize; exit 0"):
        result = subprocess.run(
            ["bash", "-eu", "-c", selection + "printf '%s\\n' \"${nodes[@]}\""],
            env={**os.environ, "BTRC_UI2_E40_TRIAL": trial},
            capture_output=True,
            text=True,
            timeout=10,
        )
        if trial not in {"slider", "resize"}:
            assert result.returncode == 2 and not result.stdout
            continue
        assert result.returncode == 0, result.stderr
        assert result.stdout.splitlines() == [
            f"tests/unit/python/test_native_ui2_macos_e40.py::test_macos_ui2_e40[sanitized-selfhost-{entry}-{trial}]"
            for entry in ("desktop", "host")
        ]
    assert "test-e40-macos" not in script and "tests.harness.gui e40" not in script
    assert "generated-check gpu btrcc" in script
    assert 'export BTRC_TEST_BTRCC="$PWD/bin/btrcc"' in script
    assert '"binary_sha256": hashlib.sha256(compiler.read_bytes()).hexdigest()' in script
    assert "--collect-only -q -n 0 -m e40_qualification" in script
    assert "pytest -c src/compiler/python/pyproject.toml --rootdir=. -vv -rs -n 0 -m e40_qualification" in script
    assert "assert actual == expected" in script
    assert 'assert [case.attrib["name"] for case in cases] == expected' in script
    assert 'assert not any(case.find("skipped") is not None for case in cases)' in script
    assert '"full_e40_qualification": False' in script
    assert 'exit "$native_status"' in script
    assert "skip-gate build/skip-report-e40-diagnostic.json" in script
    reader = next(
        step for step in document["jobs"]["macos-e40"]["steps"] if step.get("name") == "Build the native header reader"
    )
    diagnostic_reader = dict(reader)
    diagnostic_reader["run"] = reader["run"].replace(
        'test "$(uname -m)" = arm64',
        "test \"$(uname -m)\" = \"${{ inputs.diagnostic_runner == 'macos-15-intel' && 'x86_64' || 'arm64' }}\"",
    )
    assert diagnostic_reader in job["steps"]
    upload = next(
        step for step in job["steps"] if step.get("name") == "Retain diagnostic observations and generated symbols"
    )
    assert upload["if"] == "always()"
    assert "build/e40-diagnostic/native/" in upload["with"]["path"]


def test_unit_diagnostic_preserves_the_complete_shard_and_runner_limits() -> None:
    document = _parsed("ci.yml")
    job = document["jobs"]["unit-diagnostic"]
    assert job["if"] == "${{ github.event_name == 'workflow_dispatch' && inputs.focus == 'unit-diagnostic' }}"
    assert "needs" not in job and job["runs-on"] == "ubuntu-latest"
    assert job["timeout-minutes"] == "90"
    assert all(entry.job != "unit-diagnostic" for entry in TIERS.jobs)
    run = next(step for step in job["steps"] if "test-shard-unit" in step.get("run", ""))
    assert run["env"] == {
        "PYTEST_ADDOPTS": "--maxfail=1 --tb=short -vv --junitxml=build/unit-diagnostic/junit.xml",
        "PYTEST_DEBUG_TEMPROOT": "/workspace/build/unit-diagnostic/pytest",
    }
    assert "set -euo pipefail" in run["run"]
    assert (
        'podman run --rm --init -v "$PWD:/workspace" -e PYTEST_ADDOPTS -e PYTEST_DEBUG_TEMPROOT '
        "--security-opt seccomp=unconfined "
        "btrc-devcontainer:latest .github/ci/virtual-display.sh make NIX= PYTEST_WORKERS=4 "
        "BTRC_TEST_TRANSPILE_TIMEOUT=600 BTRC_TEST_RUN_TIMEOUT=60 test-shard-unit "
        "2>&1 | tee build/unit-diagnostic/console.log"
    ) in run["run"]
    assert "-k " not in run["run"] and "--ignore" not in run["run"]
    upload, skips = job["steps"][-2:]
    assert skips["if"] == "always()" and skips["uses"] == UPLOAD_ARTIFACT
    assert skips["with"]["name"] == "skip-report-ci-unit-diagnostic"
    assert skips["with"]["path"] == SKIP_REPORTS
    assert upload["if"] == "always()" and upload["uses"] == UPLOAD_ARTIFACT
    paths = set(upload["with"]["path"].splitlines())
    assert {
        "build/skip-report-unit.json",
        "build/unit-diagnostic/**/*.xml",
        "build/unit-diagnostic/**/*.json",
        "build/unit-diagnostic/**/*.stdout",
        "build/unit-diagnostic/**/*.stderr",
        "build/unit-diagnostic/**/*.log",
    } <= paths
    assert upload["with"]["if-no-files-found"] == "error"
    recipe = _makefile_recipe(_make_rules(), "test-shard-unit")
    assert "$(PYTEST) tests/" in recipe
    assert (
        "--ignore=tests/unit/btrc --ignore=tests/harness/runner.py --ignore=tests/targets --skip-report=build/skip-report-unit.json"
        in recipe
    )
    assert '-m "not e40_qualification"' in recipe
    assert "$(SKIP_GATE) build/skip-report-unit.json" in recipe


def test_linux_gui_union_is_required_for_wayland() -> None:
    job = _parsed("ci.yml")["jobs"]["linux-gui-coverage"]
    assert job["needs"] == ["scope", "linux-gui"]
    assert "always()" in job["if"]
    assert "continue-on-error" not in job
    rows = [shard.row for shard in TIERS.shards if shard.job == "ci.yml/linux-gui-coverage"]
    assert rows == [{"session": "wayland", "count": "6"}]
    producer = _parsed("ci.yml")["jobs"]["linux-gui"]
    proof = next(step for step in producer["steps"] if step.get("name") == "Retain the exact partition proof")
    assert proof["with"]["name"] == "gui-partition-ci-linux-gui-${{ matrix.cell }}"
    assert proof["with"]["path"].splitlines() == [
        f"build/linux-gui/${{{{ matrix.cell }}}}/{name}"
        for name in ("partition.json", "collection.json", "junit.xml", "skip-report.json")
    ]
    fetch = next(step for step in job["steps"] if "download-artifact@" in step.get("uses", ""))
    assert fetch["with"]["pattern"] == "gui-partition-ci-linux-gui-${{ matrix.session }}-*"
    assert "merge-multiple" not in fetch["with"]
    verify = next(step for step in job["steps"] if "tests.harness.gui aggregate" in step.get("run", ""))
    assert verify["if"] == "always()"
    assert '--count ${{ matrix.count }} --revision "$GITHUB_SHA"' in verify["run"]
    # The gating Wayland session's union is checked on every push and release tier.
    assert TIERS.plan("ci.yml", "main")["matrix"]["linux-gui-coverage"]["include"] == rows
    for tier in ("extended", "release", "native-gui"):
        assert TIERS.plan("ci.yml", tier)["matrix"]["linux-gui-coverage"]["include"] == rows, tier
    assert "continue-on-error" not in verify
    assert job["steps"][-1]["if"] == "always()"


@pytest.mark.parametrize("inspect_status", [0, 17])
def test_workflow_retains_raw_image_inspect_and_stops_on_failure(tmp_path: Path, inspect_status: int) -> None:
    job = _parsed("ci.yml")["jobs"]["bench-diagnostic"]
    script = next(step["run"] for step in job["steps"] if "CANDIDATE" in step.get("env", {}))
    image = [{"Id": "sha256:example", "RepoDigests": ["localhost/btrc@sha256:example"], "Architecture": "amd64"}]
    podman = tmp_path / "podman"
    podman.write_text(
        f"#!{sys.executable}\n"
        "import json, pathlib, sys\n"
        "with pathlib.Path('calls.jsonl').open('a') as stream:\n"
        "    stream.write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "if sys.argv[1:3] == ['image', 'inspect']:\n"
        "    assert sys.argv[3:] == ['btrc-devcontainer:latest'], sys.argv\n"
        f"    print({json.dumps(json.dumps(image))})\n"
        f"    sys.exit({inspect_status})\n"
        "assert sys.argv[1] == 'run', sys.argv\n"
    )
    podman.chmod(0o755)
    result = subprocess.run(
        ["bash", "-c", script],
        cwd=tmp_path,
        env={**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}", "CANDIDATE": "a" * 40},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == inspect_status, result.stderr
    calls = [json.loads(line) for line in (tmp_path / "calls.jsonl").read_text().splitlines()]
    assert calls[0] == ["image", "inspect", "btrc-devcontainer:latest"]
    assert len(calls) == (1 if inspect_status else 2)
    assert json.loads((tmp_path / "build/bench-diagnostic/image.json").read_text()) == image
    if not inspect_status:
        assert "python3 -m tests.benchmarks.diagnostic" in shlex.join(calls[1])


def test_collection_release_diagnostic_is_manual_and_separate_from_benchmark_budgets() -> None:
    document = _parsed("macos.yml")
    job = document["jobs"]["collection-release-diagnostic"]
    assert job["if"] == ("github.event_name == 'workflow_dispatch' && inputs.focus == 'collection-release-diagnostic'")
    assert "needs" not in job and "strategy" not in job
    assert job["runs-on"] == "macos-15"
    assert all(entry.job != "collection-release-diagnostic" for entry in TIERS.jobs)
    run = next(step["run"] for step in job["steps"] if "tests.benchmarks.collection_release" in step.get("run", ""))
    assert '--profile "$RUNNER_TEMP/btrc-dev-shell-root"' in run
    assert "--check-only" not in run and "--btrcc" not in run
    assert "--output build/collection-release-diagnostic" in run
    upload = job["steps"][-1]
    assert upload["if"] == "always()"
    assert upload["with"]["path"] == "build/collection-release-diagnostic/"
    assert upload["with"]["if-no-files-found"] == "error"
    assert _parsed("ci.yml")["jobs"]["bench"]["if"] == f"contains({PLAN}.jobs, 'bench')"


@pytest.mark.parametrize("delegated", [False, True])
def test_unit_make_recipe_reuses_the_compiler_and_preserves_gui_coverage(tmp_path, delegated):
    capture = tmp_path / "capture.py"
    output = tmp_path / "unit.json"
    capture.write_text(
        "import json, os, sys\n"
        "from pathlib import Path\n"
        f"Path({str(output)!r}).write_text(json.dumps({{'argv': sys.argv[1:], "
        "'compiler': os.environ.get('BTRC_TEST_BTRCC')}))\n"
    )
    selector_makefile = tmp_path / "selectors.mk"
    selector_makefile.write_text("print-gui-selectors:\n\t@echo $(GUI_SHARD_TESTS)\n")
    compiler = tmp_path / "shard-compiler"
    command = [
        "make",
        "--no-print-directory",
        "-s",
        "-f",
        str(REPO / "Makefile"),
        "-f",
        str(selector_makefile),
        # Exercise the actual unit recipe with a recording pytest executable.
        # These prerequisites build native products; this check only tests routing.
        "-o",
        "generated-check",
        "-o",
        "gpu",
        "-o",
        "btrcc",
        "-o",
        "btrcc-test",
        "NIX=",
        f"PYTEST={shlex.quote(sys.executable)} {shlex.quote(str(capture))}",
        "PYTEST_ARGS=",
        "SKIP_GATE=true",
        f"TEST_BTRCC={compiler}",
        "GUI_SESSION=wayland",
        "test-shard-unit",
        "print-gui-selectors",
    ]
    if delegated:
        command.append("UNIT_GUI_DELEGATED=1")
    environment = dict(os.environ)
    for name in ("UNIT_GUI_DELEGATED", "MAKEFLAGS", "MFLAGS", "MAKELEVEL", "MAKEOVERRIDES"):
        environment.pop(name, None)
    result = subprocess.run(command, cwd=REPO, env=environment, text=True, capture_output=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    invocation = json.loads(output.read_text())
    assert invocation["compiler"] == str(compiler)
    arguments = invocation["argv"]
    assert arguments[0] == "tests/"
    assert arguments[arguments.index("-m") + 1] == "not e40_qualification"
    assert "--skip-report=build/skip-report-unit.json" in arguments
    excluded = {argument.removeprefix("--ignore=") for argument in arguments if argument.startswith("--ignore=")}
    dedicated = set(result.stdout.split())
    gui_files = {selector for selector in dedicated if "::" not in selector}
    assert gui_files and all((REPO / path).is_file() for path in gui_files)
    assert excluded == {"tests/unit/btrc", "tests/harness/runner.py", "tests/targets"} | (
        gui_files if delegated else set()
    )
    assert "tests/unit/python/test_native_linux_providers.py" in dedicated
    recipe = _makefile_recipe(_make_rules(), "test-shard-unit")
    assert "$(TEST_BTRCC_BUILD)" in recipe.splitlines()[0].split("##")[0].split()


def test_only_planned_platform_unit_jobs_receive_gui_delegation():
    step = next(step for step in _parsed("ci.yml")["jobs"]["tests"]["steps"] if "podman run" in step.get("run", ""))
    assert "-e UNIT_GUI_DELEGATED" in step["run"]
    assert step["env"]["UNIT_GUI_DELEGATED"] == "${{ matrix.unit_gui_delegated }}"
    macos = next(
        step for step in _parsed("macos.yml")["jobs"]["tests"]["steps"] if "matrix.target" in step.get("run", "")
    )
    assert macos["env"]["UNIT_GUI_DELEGATED"] == "${{ matrix.unit_gui_delegated }}"
    assert "UNIT_GUI_DELEGATED" not in _job(_workflow("ci.yml"), "unit-diagnostic")


def test_macos_gui_cells_require_complete_coverage_and_retain_exact_evidence() -> None:
    jobs = _parsed("macos.yml")["jobs"]
    producer, coverage = jobs["native-gui"], jobs["native-gui-coverage"]
    rows = [shard.row for shard in TIERS.shards if shard.job == "macos.yml/native-gui"]
    assert rows == [{"cell": f"macos-{index}", "index": str(index), "count": "4"} for index in range(4)]
    for tier in ("main", "extended", "release", "native-gui", "lane"):
        plan = TIERS.plan("macos.yml", tier)
        assert "native-gui" in plan["jobs"] and "native-gui-coverage" in plan["jobs"]
        assert plan["matrix"]["native-gui"]["include"] == rows
    assert "continue-on-error" not in producer
    assert all("continue-on-error" not in step for step in producer["steps"])
    assert coverage["needs"] == ["scope", "native-gui"]
    assert "always()" in coverage["if"] and "continue-on-error" not in coverage
    proof = next(step for step in producer["steps"] if step.get("name") == "Retain the exact partition proof")
    assert proof["if"] == "always()"
    assert proof["with"]["name"] == "gui-partition-macos-native-gui-${{ matrix.cell }}"
    assert proof["with"]["path"].splitlines() == [
        f"build/macos-gui/${{{{ matrix.cell }}}}/{name}"
        for name in ("partition.json", "collection.json", "junit.xml", "skip-report.json")
    ]
    fetch = next(step for step in coverage["steps"] if "download-artifact@" in step.get("uses", ""))
    assert fetch["with"] == {"pattern": "gui-partition-macos-native-gui-macos-*", "path": "build/gui-partitions/macos"}
    verify = next(step for step in coverage["steps"] if "tests.harness.gui aggregate" in step.get("run", ""))
    assert verify["if"] == "always()"
    assert '--session macos --count 4 --revision "$GITHUB_SHA"' in verify["run"]
    assert coverage["steps"][-1]["if"] == "always()"
    makefile = _make_rules()
    recipe = _makefile_recipe(makefile, "test-shard-gui-macos")
    assert "--selectors $(NATIVE_GUI_TESTS)" in recipe
    assert '-- $(PYTEST_ARGS) -n $(PYTEST_WORKERS) -m "not e40_qualification"' in recipe
    assert "--session macos --index $(GUI_PARTITION) --count $(GUI_PARTITIONS)" in recipe
    assert "$(SKIP_GATE) build/skip-report-native-gui-macos-$(GUI_PARTITION).json" in recipe
    standalone = _makefile_recipe(makefile, "test-native-gui")
    assert "$(PYTEST) $(NATIVE_GUI_TESTS)" in standalone and "tests.harness.gui run" not in standalone


def test_linux_gui_retains_controller_journals_when_the_job_is_cancelled() -> None:
    steps = _parsed("ci.yml")["jobs"]["linux-gui"]["steps"]
    run = next(step for step in steps if "test-shard-gui" in step.get("run", ""))
    assert "-e PYTEST_ADDOPTS" in run["run"]
    assert run["env"]["PYTEST_ADDOPTS"] == (
        "--progress-report=build/linux-gui/${{ matrix.cell }}/progress.jsonl "
        "--failure-report=build/linux-gui/${{ matrix.cell }}/failures.jsonl"
    )
    upload = next(step for step in steps if step.get("name") == "Retain the session evidence")
    assert upload["if"] == "always()"
    assert "build/linux-gui/${{ matrix.cell }}/*.jsonl" in upload["with"]["path"].splitlines()


# ------------------------------------------------------------ blocking CI

# The steps that may fail without failing their job, and why. Each opens
# evidence a container wrote to the runner so the uploads after it can read it;
# the step that decides the job has already run.
QUIET_STEPS = {
    ("ci.yml", "unit-diagnostic", "Open diagnostic artifacts to the runner"): "permissions for the upload after it",
    ("ci.yml", "linux-gui", "Open the session evidence to the runner"): "permissions for the uploads after it",
    ("ci.yml", "linux-e40", "Open qualification evidence to the runner"): "permissions for the uploads after it",
}


def test_every_planned_job_gates_and_only_evidence_steps_may_fail_quietly() -> None:
    quiet: dict[tuple[str, str, str], dict[str, object]] = {}
    for path in _workflow_paths():
        assert "report_only" not in _workflow(path.name), path.name
        for name, job in _parsed(path.name)["jobs"].items():
            # A job that may fail without failing its run reports and does not gate.
            assert "continue-on-error" not in job, (path.name, name)
            for step in job.get("steps", []):
                if "continue-on-error" in step:
                    quiet[(path.name, name, str(step.get("name")))] = step
    assert set(quiet) == set(QUIET_STEPS)
    for key, step in quiet.items():
        assert QUIET_STEPS[key].strip(), key
        assert step["if"] == "always()" and "uses" not in step, key
        assert re.fullmatch(
            r"podman run --rm -v \S+ btrc-devcontainer:latest chmod -R a\+rX build/\S+(?: build/\S+)*", step["run"]
        ), key
        steps = _parsed(key[0])["jobs"][key[1]]["steps"]
        assert any("make NIX=" in str(earlier.get("run", "")) for earlier in steps[: steps.index(step)]), key
    # The manifest has no report-only row either, and refuses one (test_qualification_bundle.py).
    assert all("report_only" not in shard.row for shard in TIERS.shards)
    assert "report_only" not in (REPO / ".github/ci/tiers.toml").read_text(encoding="utf-8")


def test_no_job_asks_for_a_self_hosted_runner() -> None:
    """A lane that needs one is written up as open in docs/compiler/devex-and-ci.md, not added."""

    for path in _workflow_paths():
        for name, job in _parsed(path.name)["jobs"].items():
            if "uses" in job:
                continue
            # A list of labels is how a self-hosted runner is addressed.
            assert isinstance(job["runs-on"], str) and "self-hosted" not in job["runs-on"], (path.name, name)
            rows = job.get("strategy", {}).get("matrix", {})
            assert "self-hosted" not in json.dumps(rows), (path.name, name)
    assert all("self-hosted" not in shard.row.get("runner", "") for shard in TIERS.shards)


GPU_LANES = (
    ("ci.yml", "gpu-spirv", "ubuntu-latest", "tests/unit/python/test_gpu_spirv*.py"),
    ("ci.yml", "gpu-vulkan", "ubuntu-latest", "tests/unit/python/test_gpu_vulkan*.py"),
    ("macos.yml", "gpu-metal", "macos-latest", "tests/unit/python/test_gpu_metal*.py"),
)


@pytest.mark.parametrize(("workflow", "name", "runner", "selector"), GPU_LANES)
def test_a_gpu_lane_runs_the_tests_its_globs_select_and_gates_their_skips(
    workflow: str, name: str, runner: str, selector: str
) -> None:
    tiered = TIERS.job(workflow, name)
    # The manifest's globs are the lane's whole selection: a new file joins by its name.
    assert tiered.tests == (selector,) and tiered.key is None
    assert tiered.condition.tiers == ("main", "extended", "release")
    assert tiered.condition.changed_tiers == ("pr", "lane") and selector in tiered.condition.changed_paths
    if name in {"gpu-vulkan", "gpu-metal"}:
        assert "tests/harness/gpu.py" in tiered.condition.changed_paths
    assert tiered.reports == (("skip-report", "junit") if name == "gpu-vulkan" else ("skip-report",))
    selected = TIERS.test_files(tiered)
    assert selected == sorted(path for path in _tracked_files() if _github_paths_match([selector], path))
    assert selected

    document = _parsed(workflow)
    job = document["jobs"][name]
    assert job["runs-on"] == runner and "strategy" not in job
    # The skip gate reads the hosted runner's manifest, so a skip for a missing tool or device fails.
    runner_name = job.get("env", document["env"])["BTRC_TEST_RUNNER"]
    assert runner_name == {"ubuntu-latest": "linux-hosted", "macos-latest": "macos-hosted"}[runner]
    steps = job["steps"]
    select = next(step for step in steps if step.get("id") == "select")
    assert f'python3 .github/ci/tiers.py --workflow "$CI_WORKFLOW" --tests {name}' in select["run"]
    assert 'echo "tests=$tests" >> "$GITHUB_OUTPUT"' in select["run"]
    # The Vulkan lane cannot qualify an empty selection.
    severity = "::error::" if name == "gpu-vulkan" else "::warning::"
    if name == "gpu-vulkan":
        assert "exit 1" in select["run"]
    assert severity in select["run"] and '>> "$GITHUB_STEP_SUMMARY"' in select["run"]
    assert "if" not in select and "nix" not in select["run"]
    after = steps[steps.index(select) + 1 :]
    for step in after:
        if step.get("uses") == UPLOAD_ARTIFACT:
            assert step["if"] == "always()"
            continue
        if "DeterminateSystems/magic-nix-cache-action@" in step.get("uses", ""):
            assert step["if"] == "(steps.select.outputs.tests != '') && vars.BTRC_CACHE_URL == ''", step
            assert "continue-on-error" not in step
            continue
        assert step["if"] == "steps.select.outputs.tests != ''", step
        assert "continue-on-error" not in step
    report = f"build/skip-report-{name}.json"
    (run,) = [step for step in after if "-m pytest" in step.get("run", "")]
    # The selection reaches the shell as data, never as script text.
    assert run["env"] == {"TESTS": "${{ steps.select.outputs.tests }}"} and "${{" not in run["run"]
    assert (
        f"python3 -m pytest -c src/compiler/python/pyproject.toml --rootdir=. -q -rs $TESTS --skip-report={report}"
        in run["run"]
    )
    gate = after[after.index(run) + 1]
    assert gate["run"] == f"nix develop --command python3 -m tests.harness.skips skip-gate {report}"
    assert after[-1]["if"] == "always()" and after[-1]["uses"] == UPLOAD_ARTIFACT
    code = _code(_job(_workflow(workflow), name))
    if name == "gpu-spirv":
        # The validator comes from the flake's own nixpkgs and is on PATH before the tests start.
        assert "nix build --inputs-from . 'nixpkgs#spirv-tools^out' --out-link \"$RUNNER_TEMP/spirv-tools\"" in code
        assert 'test -x "$RUNNER_TEMP/spirv-tools/bin/spirv-val"' in code
        assert code.index('>> "$GITHUB_PATH"') < code.index("-m pytest")
    if name == "gpu-vulkan":
        assert 'export VK_DRIVER_FILES="$BTRC_LAVAPIPE_ICD"' in run["run"]
        assert 'test -f "$VK_DRIVER_FILES"' in run["run"]
        assert "--collect-only tests/unit/python/test_gpu_vulkan_driver.py" in run["run"]
        assert ".github/ci/virtual-display.sh python3 -m pytest" in run["run"]
        assert (
            "python3 -m tests.harness.gpu lavapipe build/gpu-vulkan-required.txt build/junit-gpu-vulkan.xml"
            in run["run"]
        )
        junit = after[-2]["with"]
        assert junit["name"] == "junit-ci-gpu-vulkan" and junit["if-no-files-found"] == "error"
        assert junit["path"].splitlines() == ["build/junit-gpu-vulkan.xml", "build/gpu-vulkan-required.txt"]


def test_the_tests_option_prints_a_lanes_selection(capsys: pytest.CaptureFixture[str]) -> None:
    from tiers import main as tiers_main

    for workflow, name, _, _ in GPU_LANES:
        assert tiers_main(["--workflow", workflow, "--tests", name]) == 0
        assert capsys.readouterr().out.split() == TIERS.test_files(TIERS.job(workflow, name))
    # A job that names no tests has no selection to print, and a selection is not a plan.
    assert tiers_main(["--workflow", "ci.yml", "--tests", "static"]) == 2
    assert "names no tests" in capsys.readouterr().err
    assert tiers_main(["--workflow", "ci.yml", "--tier", "main", "--tests", "gpu-spirv"]) == 2
    assert "plans nothing" in capsys.readouterr().err


LOCAL = LocalJobs(TIERS)
# The tiered Linux and macOS jobs no local pass may stand in for, and why.
NOT_LOCAL = {
    ("ci.yml", "static"): "no push runs it, and a push is the one run whose commit a machine can have passed",
    ("ci.yml", "native-gui"): "no push runs it: only the native-gui dispatch and a release, which read no pass",
    ("ci.yml", "release"): "its product is the uploaded Linux x64 archive, which a commit status cannot carry",
    ("ci.yml", "bench"): "it gates against a baseline recorded from the hosted runner's own results",
    ("ci.yml", "linux-arm64-bundle"): "it runs on an arm64 runner and its product is the uploaded archive",
    ("ci.yml", "linux-gui"): "the session's union check reads every partition's proof from the run's artifacts",
    ("ci.yml", "linux-gui-coverage"): "it aggregates the partitions' artifacts",
    ("macos.yml", "native-bundle"): "its product is the uploaded macOS archive",
    ("macos.yml", "native-gui"): "the union check reads every partition's proof from the run's artifacts",
    ("macos.yml", "native-gui-coverage"): "it aggregates the partitions' artifacts",
    (
        "ci.yml",
        "gpu-spirv",
    ): "a local job is a workflow job's unconditional steps, and its test steps wait on the selection",
    (
        "ci.yml",
        "gpu-vulkan",
    ): "a local job is a workflow job's unconditional steps, and its test steps wait on the selection",
    (
        "macos.yml",
        "gpu-metal",
    ): "a local job is a workflow job's unconditional steps, and its test steps wait on the selection",
}
RUNNER_PLATFORMS = {"ubuntu-latest": "linux-x86_64", "macos-15": "macos-arm64"}
UNIT_ADDOPTS = (
    "${{ matrix.shard == 'unit' && format('--dist=loadgroup --failure-report=build/failure-report-unit.jsonl {0}', "
    "matrix.pytest_addopts) || matrix.pytest_addopts }}"
)


def test_every_linux_and_macos_job_is_local_or_says_why_not() -> None:
    local = {(entry.workflow, entry.job) for entry in LOCAL.entries()}
    tiered = {(entry.workflow, entry.job) for entry in TIERS.jobs if entry.workflow in ("ci.yml", "macos.yml")}
    assert local | set(NOT_LOCAL) == tiered and not local & set(NOT_LOCAL)
    assert all(reason.strip() for reason in NOT_LOCAL.values())
    # No machine of the owner's runs Windows or the Android emulator lane.
    assert {entry.workflow for entry in TIERS.jobs if entry.local} == {"ci.yml", "macos.yml"}


def test_each_local_job_is_its_workflow_jobs_unconditional_steps() -> None:
    assert (REPO / ".github/ci/local.json").read_text(encoding="utf-8") == LOCAL.table()
    entries = LOCAL.entries()
    assert {entry.name for entry in entries} == set(json.loads(LOCAL.table())["jobs"])
    for entry in entries:
        document = _parsed(entry.workflow)
        job = document["jobs"][entry.job]
        row = dict(entry.row or {})
        display = job.get("name", entry.job)
        for field, value in row.items():
            display = display.replace(f"${{{{ matrix.{field} }}}}", value)
        assert entry.name == f"{document['name']} / {display}", entry.name
        assert entry.platform == RUNNER_PLATFORMS[job["runs-on"]], entry.name
        assert "env" not in job, entry.name
        # The row is the one a push to main runs, and the job reads its rows from the plan.
        if entry.row is None:
            assert "strategy" not in job, entry.name
        else:
            assert job["strategy"]["matrix"] == _plan_matrix(entry.job), entry.name
            assert entry.row in TIERS.plan(entry.workflow, "main")["matrix"][entry.job]["include"], entry.name
        # A step an `if` decides provisions the runner (developer mode) or keeps its evidence.
        steps = [step for step in job["steps"] if "run" in step and "if" not in step]
        commands = _job_commands({"steps": steps, "strategy": {"matrix": {"include": [row]}}})
        assert list(entry.steps) == commands and all(commands), entry.name
        expected = {"BTRC_TEST_RUNNER": "macos"} if entry.platform == "macos-arm64" else {}
        for step in steps:
            for name, value in step.get("env", {}).items():
                if value in (UNIT_ADDOPTS, UNIT_ADDOPTS.replace("matrix.shard == 'unit'", "matrix.unit_partition")):
                    addopts = "--dist=loadgroup --failure-report=build/failure-report-unit.jsonl "
                    expected[name] = addopts if row["target"] == "test-shard-unit" else ""
                elif match := re.fullmatch(r"\$\{\{ matrix\.([a-z_]+) \}\}", value):
                    expected[name] = row.get(match.group(1), "")
                else:
                    assert "${{" not in value, (entry.name, name)
                    expected[name] = value
        assert dict(entry.environment) == expected, entry.name
        assert shlex.split(entry.run) == [
            ".github/ci/ci-local-job.sh",
            *(f"{name}={value}" for name, value in entry.environment),
            "--",
            *commands,
        ], entry.name
    by_name = {entry.name: entry for entry in entries}
    assert dict(by_name["CI / tests (unit)"].environment) == {
        "UNIT_GUI_DELEGATED": "1",
        "PYTEST_ADDOPTS": "--dist=loadgroup --failure-report=build/failure-report-unit.jsonl ",
    }
    # In a fresh local clone nothing was downloaded, so the restore builds the image itself.
    assert by_name["CI / tests (unit)"].steps[:2] == (
        ".github/ci/ci-prepared.sh restore build/ci-prepared",
        "chmod -R a+w .",
    )
    e40 = by_name["macOS / macos-e40 (macos-selfhost-sanitized)"]
    assert dict(e40.environment) == {"BTRC_TEST_RUNNER": "macos", "CI": "true", "BTRC_UI2_HOSTED_E40": "1"}
    assert e40.steps[-1] == (
        "nix develop --command make NIX= BTRC_TEST_TRANSPILE_TIMEOUT=600 "
        "E40_FRONTEND=selfhost E40_VARIANT=sanitized test-e40-macos"
    )
    script = (REPO / ".github/ci/ci-local-job.sh").read_text(encoding="utf-8")
    assert os.access(REPO / ".github/ci/ci-local-job.sh", os.X_OK)
    assert 'export CI=true GITHUB_WORKSPACE="$PWD" GITHUB_SHA="$commit" RUNNER_TEMP="$work/temp"' in script
    assert 'git clone --quiet --no-hardlinks --no-checkout "$root" "$work/workspace"' in script
    assert 'bash -e -c "$step"' in script


def test_only_the_missing_report_job_consumes_a_job_a_local_pass_can_drop() -> None:
    """A dropped row leaves no artifact, so nothing that needs every row's artifact may wait on one."""

    local = {(entry.workflow, entry.job) for entry in LOCAL.entries()}
    for workflow in ("ci.yml", "macos.yml"):
        jobs = _parsed(workflow)["jobs"]
        consumers = {
            name: [producer for producer in job["needs"] if (workflow, producer) in local]
            for name, job in jobs.items()
            if isinstance(job.get("needs"), list)
        }
        assert {name: needs for name, needs in consumers.items() if needs} == {"skip-reports": ["tests"]}, workflow
        # That job names what the plan expected, and the plan expects nothing from a row it dropped.
        reports = jobs["skip-reports"]
        assert reports["if"] == (
            f"${{{{ !cancelled() && needs.scope.result == 'success' && contains({PLAN}.jobs, 'tests') }}}}"
        )
        step = reports["steps"][-1]
        assert step["env"]["EXPECTED"] == f"${{{{ join({PLAN}.reports.tests, ' ') }}}}", workflow
        assert step["env"]["LOCAL"] == f"${{{{ join({PLAN}.local, ', ') }}}}", workflow
        assert 'test -n "$EXPECTED"' in step["run"] and "No report is expected from what passed locally" in step["run"]
        # No job downloads an artifact a droppable job uploads.
        uploads = {
            step["with"]["name"].split("${{")[0]
            for name, job in jobs.items()
            if (workflow, name) in local
            for step in job["steps"]
            if step.get("uses") == UPLOAD_ARTIFACT
        }
        patterns = [
            str(step["with"].get("pattern", step["with"].get("name", "")))
            for job in jobs.values()
            for step in job.get("steps", [])
            if str(step.get("uses", "")).startswith("actions/download-artifact@") and "with" in step
        ]
        assert not any(pattern.startswith(prefix) for pattern in patterns for prefix in uploads), workflow


def test_the_shared_workflow_reads_the_owners_statuses_and_scope_takes_its_list() -> None:
    for workflow in CORE_WORKFLOWS:
        jobs = _parsed(workflow)["jobs"]
        # One reader for every repository that takes local passes, pinned by commit.
        assert jobs["local"] == {"uses": LOCAL_PASSES, "permissions": {"statuses": "read"}}, workflow
        assert jobs["scope"]["needs"] == "local", workflow
        assert "statuses" not in jobs["scope"]["permissions"], workflow
        # No workflow lists statuses itself any more.
        text = _workflow(workflow)
        assert "/statuses" not in text, workflow
        step = _scope_step(workflow, "Take the owner's local passes")
        assert step["env"] == {
            "PASSED": "${{ needs.local.outputs.passed }}",
            "EVENT": "${{ github.event_name }}",
            "CALLED_TIER": "${{ inputs.tier }}",
        }, workflow
        script = _code(step["run"])
        assert '[ -z "$CALLED_TIER" ] && { [ "$EVENT" = push ] || [ "$EVENT" = pull_request ]; }' in script
        assert "passed=${PASSED:-[]}" in script and "> build/local-passes.json" in script
        # A pull request's head commit is never read: only the commit this run tests.
        assert "pull_request.head" not in text and "head.sha" not in script
        steps = [step.get("name") for step in jobs["scope"]["steps"]]
        assert steps[-3:] == ["Classify the change", "Take the owner's local passes", "Plan the tier's jobs"]
        plan = _scope_step(workflow, "Plan the tier's jobs")["run"]
        assert "--changed build/changed-files.txt --local-passes build/local-passes.json" in plan
    assert (
        '((.local // [])[] | "Passed locally, not run here: `\\(.)`")'
        in _scope_step("ci.yml", "Plan the tier's jobs")["run"]
    )
    # release.yml lets its calls read statuses, which the nested job needs.
    assert _workflow("release.yml").count("      statuses: read") == 3


def _status(context: str, state: str = "success", login: str = "schiffy91", created: str = "2026-11-15T20:00:00Z"):
    return {"context": context, "state": state, "creator": {"login": login}, "created_at": created, "id": 1}


LOCAL_UNIT = "local/linux-x86_64/CI / tests (unit)"


def _plan_output(plan: dict[str, object]) -> str:
    return json.dumps(plan, separators=(",", ":"), sort_keys=True)


@pytest.mark.parametrize(
    ("statuses", "event", "called_tier"),
    [
        ([[]], "push", ""),
        (None, "push", ""),  # the local job gave no output: every job runs
        ([[_status(LOCAL_UNIT, login="someone-else")]], "push", ""),
        ([[_status(LOCAL_UNIT, "failure", created="2026-11-15T21:00:00Z"), _status(LOCAL_UNIT)]], "push", ""),
        (
            [[_status("local/macos-arm64/macOS / tests (unit)"), _status("local/macos-arm64/CI / tests (unit)")]],
            "push",
            "",
        ),
        (
            [[_status("local/linux-x86_64/CI / linux-gui (wayland-0)"), _status("local/linux-x86_64/CI / bench")]],
            "push",
            "",
        ),
        # A dispatch asks for the hosted jobs, and release.yml's bundle needs every report.
        ([[_status(LOCAL_UNIT)]], "workflow_dispatch", ""),
        ([[_status(LOCAL_UNIT)]], "push", "release"),
        ([[_status(LOCAL_UNIT)]], "schedule", "extended"),
    ],
)
def test_the_plan_is_unchanged_without_a_standing_pass_for_one_of_its_jobs(
    tmp_path: Path, statuses: object, event: str, called_tier: str
) -> None:
    assert _classify(tmp_path, "push") == "main"
    plan = _plan(tmp_path, "ci.yml", "main", statuses, event, called_tier)
    assert _plan_output(plan) == _plan_output(TIERS.plan("ci.yml", "main"))
    summary = (tmp_path / "summary").read_text(encoding="utf-8")
    assert "Passed locally" not in summary


def test_the_owners_pass_for_one_cell_drops_that_cell_alone(tmp_path: Path) -> None:
    e40 = "local/macos-arm64/macOS / macos-e40 (macos-reference-plain)"
    statuses = [[_status(LOCAL_UNIT), _status(e40), _status("local/linux-x86_64/CI / tests (btrc)", login="mallory")]]
    full = TIERS.plan("ci.yml", "main")
    assert _classify(tmp_path, "push") == "main"
    plan = _plan(tmp_path, "ci.yml", "main", statuses, "push")
    assert plan["local"] == [LOCAL_UNIT]
    assert [row["shard"] for row in plan["matrix"]["tests"]["include"]] == [
        row["shard"] for row in full["matrix"]["tests"]["include"] if row["shard"] != "unit"
    ]
    assert "skip-report-ci-tests-unit" not in plan["reports"]["tests"] and len(plan["reports"]["tests"]) == 7
    assert {name: plan[name] for name in ("tier", "jobs")} == {name: full[name] for name in ("tier", "jobs")}
    assert f"Passed locally, not run here: `{LOCAL_UNIT}`" in (tmp_path / "summary").read_text(encoding="utf-8")
    # The four required macOS E40 cells, minus the one with a local pass; Linux's pass drops nothing there.
    macos = _plan(tmp_path, "macos.yml", "main", statuses, "push")
    rows = [shard.row for shard in TIERS.shards if shard.job == "macos.yml/macos-e40"]
    assert macos["matrix"]["macos-e40"]["include"] == [row for row in rows if row["cell"] != "macos-reference-plain"]
    assert macos["local"] == [e40] and macos["matrix"]["tests"] == TIERS.plan("macos.yml", "main")["matrix"]["tests"]
    # A pull request's commit is its merge commit, but a pass for it would count the same way.
    assert _plan(tmp_path, "ci.yml", "main", statuses, "pull_request")["local"] == [LOCAL_UNIT]
    assert "local" not in _plan(tmp_path, "windows.yml", "main", statuses, "push")
