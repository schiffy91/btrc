"""Static regression coverage for destructive and stale build behavior."""

from __future__ import annotations

import fnmatch
import json
import os
import platform
import re
import shlex
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from tests.harness.process_limits import TOOL_TIMEOUT, TRANSPILE_TIMEOUT

REPO_ROOT = Path(__file__).resolve().parents[3]
MAKEFILE = REPO_ROOT / "Makefile"
# The canonical targets are the root Makefile's; CI's shards, the per-platform
# release builds and the helper targets are in the fragment its last line includes.
CI_MAKEFILE = REPO_ROOT / ".github" / "ci" / "ci.mk"
# What `make help` lists, in the order the root Makefile defines them.
CANONICAL_TARGETS = (
    "all",
    "build",
    "package",
    "btrcc",
    "btrcc-dist",
    "gpu",
    "test",
    "test-fast",
    "test-e40",
    "test-nightly",
    "bootstrap",
    "test-c11",
    "generate",
    "generated-check",
    "lint",
    "format",
    "format-check",
    "bench",
    "docs",
    "lsp-catalog",
    "extension",
    "linux-ci",
    "devcontainer",
    "clean",
    "help",
)
_RULE = re.compile(r"(?m)^([a-zA-Z0-9_.-]+(?: [a-zA-Z0-9_.-]+)*):(?!=)(.*)$")


def _make_rules() -> str:
    """Every rule make reads: the root Makefile, then the fragment it includes."""
    return MAKEFILE.read_text() + CI_MAKEFILE.read_text()


def _rule_names(text: str) -> list[str]:
    """The targets `text` gives a rule, leaving out target-specific variable lines."""
    return [
        name
        for names, rest in _RULE.findall(text)
        if not re.match(r"\s*(?:private |export )*[A-Za-z0-9_]+\s*[:?+]?=", rest)
        for name in names.split()
        if not name.startswith(".")
    ]


FLAKE = REPO_ROOT / "flake.nix"
DEVCONTAINER_CONFIG = REPO_ROOT / "nix"


def _make_dry_run(*args: str) -> str:
    environment = os.environ.copy()
    for inherited_make_state in (
        "PYTEST_WORKERS",
        "PYTEST_ARGS",
        "PYTEST_SERIAL_ARGS",
        "PYTEST_FAST_ARGS",
        "FAST_WORKERS",
        "C11_SET",
        "C11_CORPUS_C",
        "E40_BURST_REPETITIONS",
        "E40_GATE_BURST_REPETITIONS",
        "SUITE_DISTRIBUTION",
        "UNIT_GUI_DELEGATED",
        "GUI_PYTEST_WORKERS",
        "MAKEFLAGS",
        "MFLAGS",
        "MAKEOVERRIDES",
    ):
        environment.pop(inherited_make_state, None)
    result = subprocess.run(
        ["make", "--dry-run", *args],
        cwd=REPO_ROOT,
        env=environment,
        check=True,
        capture_output=True,
        text=True,
        timeout=TRANSPILE_TIMEOUT,
    )
    return result.stdout


def test_help_lists_the_canonical_targets_and_nothing_else():
    result = subprocess.run(
        ["make", "help"],
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
        text=True,
        timeout=TRANSPILE_TIMEOUT,
    )
    listed = [re.sub(r"\x1b\[[0-9;]*m", "", line).split()[0] for line in result.stdout.splitlines() if line.strip()]

    # Names with digits are listed too: the pattern once dropped them.
    assert "test-c11" in listed and "test-e40" in listed
    assert listed == list(CANONICAL_TARGETS)
    assert 20 <= len(CANONICAL_TARGETS) <= 25


def test_the_root_makefile_holds_the_canonical_targets_and_ci_holds_the_rest():
    root, fragment = MAKEFILE.read_text(), CI_MAKEFILE.read_text()
    root_rules, ci_rules = _rule_names(root), _rule_names(fragment)

    # The fragment is read last, after every variable its rules expand at once.
    assert root.rstrip().splitlines()[-1] == "include .github/ci/ci.mk"
    assert root.count("\ninclude ") == 1 and "\ninclude " not in fragment
    # One rule per name, in one file.
    assert len(set(root_rules)) == len(root_rules) and len(set(ci_rules)) == len(ci_rules)
    assert not set(root_rules) & set(ci_rules)
    # Help text marks a canonical target, and only the root Makefile carries any.
    documented = [line.split(":", 1)[0] for line in root.splitlines() if re.match(r"[a-zA-Z0-9_-]+:.*## ", line)]
    assert documented == list(CANONICAL_TARGETS)
    assert " ## " not in fragment
    # Beside them the root Makefile keeps only the stages its own targets run.
    assert set(root_rules) - set(CANONICAL_TARGETS) == {
        "gpu-required",
        "btrcc-test",
        "test-suite",
        "test-boundaries",
        "compiler-codegen-check",
    }
    # What a hosted job, a CI script or a test invokes by name is still a rule.
    for target in (
        "test-shard-unit",
        "test-shard-btrc",
        "test-shard-corpus-python",
        "test-shard-corpus-btrc",
        "test-shard-bootstrap",
        "test-shard-gui",
        "test-shard-gui-macos",
        "test-native-gui",
        "test-c11-one",
        "test-c11-compiler",
        "test-e40-linux",
        "test-e40-macos",
        "skip-gate",
        "stdlib-dependencies",
        "bench-check",
        "btrcc-linux-x64",
        "btrcc-linux-arm64",
        "btrcc-macos-arm64",
        "btrcc-macos-x64",
        "btrcc-windows-x64",
    ):
        assert target in ci_rules, target
    # Every name either file declares phony has a rule in that file.
    for text, rules in ((root, root_rules), (fragment, ci_rules)):
        declared = re.search(r"(?ms)^\.PHONY:(.*?)\n\n", text).group(1).replace("\\\n", " ").split()
        assert sorted(declared) == sorted(rules), sorted(set(declared) ^ set(rules))


def test_all_does_not_install_extension_or_build_devcontainer():
    makefile = MAKEFILE.read_text()
    all_rule = next(line for line in makefile.splitlines() if line.startswith("all:"))

    assert "extension-install" not in all_rule
    assert "devcontainer" not in all_rule


def test_default_pytest_parallelism_is_bounded_and_configurable():
    default = _make_dry_run("test", "NIX=")
    constrained = _make_dry_run("test", "NIX=", "PYTEST_WORKERS=2")

    assert " -n 8" in default
    assert " -n auto" not in default
    assert " -n 2" in constrained


def test_fast_tier_runs_without_the_selfhost_compiler_or_a_display():
    output = _make_dry_run("test-fast", "NIX=").replace("\\\n", " ")
    commands = [shlex.split(line) for line in output.splitlines() if "python3 -m pytest" in line]

    assert len(commands) == 1
    (command,) = commands
    # The session's display is taken away before pytest starts, so no GUI suite can reach a desktop.
    assert command[: command.index("python3")] == ["env", "-u", "DISPLAY", "-u", "WAYLAND_DISPLAY"]
    arguments = command[command.index("pytest") + 1 :]
    selected = [argument for argument in arguments if argument.startswith("tests/")]
    assert selected == ["tests/unit/python/", "tests/unit/lsp/", "tests/unit/formatter/", "tests/harness/runner.py"]
    assert "--fast" in arguments and "--compilers=python" in arguments
    assert arguments[arguments.index("-n") + 1] == "auto"
    assert arguments[arguments.index("--dist") + 1] == "worksteal"
    assert "--skip-report=build/skip-report-fast.json" in arguments
    gui = _make_dry_run("test-native-gui", "NIX=").replace("\\\n", " ")
    gui_command = shlex.split(next(line for line in gui.splitlines() if "-m pytest " in line))
    gui_suites = {argument for argument in gui_command if argument.startswith("tests/")}
    assert gui_suites and {f"--ignore={path}" for path in gui_suites} <= set(arguments)
    # Nothing builds the self-hosted compiler, and a tier is not a gate.
    assert "Built bin/btrcc" not in output and "compiler_build" not in output
    assert "skip-gate" not in output
    assert " -n 8" in _make_dry_run("test-fast", "NIX=", "FAST_WORKERS=8")


# Linux gates take the suite's compiler from its one cache. macOS shards keep the product
# build, whose entry point composes the SDK digest provider the hosted jobs qualify.
SUITE_COMPILER = REPO_ROOT / ("bin/btrcc" if platform.system() == "Darwin" else "build/btrcc-test/btrcc")
SUITE_COMPILER_BUILD = "Built bin/btrcc" if platform.system() == "Darwin" else "tests.harness.selfhost_cache ensure"


def test_unit_shard_builds_and_shares_the_selfhost_compiler():
    output = _make_dry_run("test-shard-unit", "NIX=", "--always-make")
    commands = output.splitlines()
    compiler = next(index for index, line in enumerate(commands) if SUITE_COMPILER_BUILD in line)
    tests = next(index for index, line in enumerate(commands) if "-m pytest " in line and " tests/" in line)

    assert compiler < tests
    assert f'BTRC_TEST_BTRCC="{SUITE_COMPILER}"' in commands[tests]
    assert "--ignore=tests/unit/btrc --ignore=tests/harness/runner.py --ignore=tests/targets" in output


@pytest.mark.parametrize(
    "target",
    [
        "test-shard-unit",
        "test-shard-btrc",
        "test-shard-corpus-btrc",
        "test-shard-gui",
        "test-native-gui",
        "test-c11-one",
        "test-c11",
        "test-e40-linux E40_FRONTEND=selfhost",
    ],
)
def test_every_gate_takes_its_selfhost_compiler_from_one_build(target):
    """On Linux that build is the suite's cache: no test target builds a second compiler into bin/."""

    output = _make_dry_run(*target.split(), "NIX=", "--always-make").replace("\\\n", " ")
    lines = output.splitlines()
    build = next(index for index, line in enumerate(lines) if SUITE_COMPILER_BUILD in line)
    if platform.system() != "Darwin":
        assert "Built bin/btrcc" not in output and "src.compiler.build" not in output
    if target == "test-c11":
        return  # Its cells are sub-makes; test-c11-one is the cell.
    consumer = next(index for index, line in enumerate(lines) if "BTRC_TEST_BTRCC=" in line)
    assert build < consumer
    assert f'BTRC_TEST_BTRCC="{SUITE_COMPILER}"' in lines[consumer]


def test_the_main_gate_resolves_the_same_cache_through_its_fixture():
    # `make test` hands pytest no compiler: the fixture builds or reuses the cache entry `btrcc-test` names.
    output = _make_dry_run("test", "NIX=")
    assert "BTRC_TEST_BTRCC" not in output and "Built bin/btrcc" not in output
    conftest = (REPO_ROOT / "tests/conftest.py").read_text()
    assert "SelfhostCompilerCache.configured().compiler_binary()" in conftest
    assert "src.compiler.python.main" not in conftest
    ensure = _make_dry_run("btrcc-test", "NIX=")
    assert "python3 -m tests.harness.selfhost_cache ensure" in ensure


@pytest.mark.parametrize("inherited_delegation", ["0", "1"])
def test_separate_gui_shard_owns_exactly_the_unit_exclusions(monkeypatch, inherited_delegation):
    monkeypatch.setenv("UNIT_GUI_DELEGATED", inherited_delegation)

    def pytest_arguments(target, *options):
        output = _make_dry_run(target, "NIX=", *options).replace("\\\n", "")
        command = next(line for line in output.splitlines() if "-m pytest " in line)
        return shlex.split(command)

    standalone = pytest_arguments("test-shard-unit")
    separated = pytest_arguments("test-shard-unit", "UNIT_GUI_DELEGATED=1")
    gui = pytest_arguments("test-native-gui")
    original_ignores = {arg for arg in standalone if arg.startswith("--ignore=")}
    separated_ignores = {arg for arg in separated if arg.startswith("--ignore=")}
    selectors = {arg for arg in gui if arg.startswith("tests/")}

    assert original_ignores == {
        "--ignore=tests/unit/btrc",
        "--ignore=tests/harness/runner.py",
        "--ignore=tests/targets",
    }
    assert separated_ignores - original_ignores == {f"--ignore={path}" for path in selectors}
    assert selectors and all((REPO_ROOT / path).is_file() for path in selectors)


def test_linux_gui_shard_bounds_compile_concurrency():
    output = _make_dry_run("test-shard-gui", "NIX=", "PYTEST_WORKERS=4")
    assert ' -n 4 -n 1 -m "not e40_qualification"' in output
    custom = _make_dry_run("test-shard-gui", "NIX=", "GUI_PYTEST_WORKERS=2")
    assert ' -n 8 -n 2 -m "not e40_qualification"' in custom


def test_python_runtime_executes_native_callbacks() -> None:
    # Run out of process so a libffi trampoline abort is a test failure,
    # rather than a crash of the entire pytest worker.
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import ctypes; "
            "callback = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_int)(lambda n: n + 1); "
            "assert callback(41) == 42",
        ],
        capture_output=True,
        text=True,
        timeout=TOOL_TIMEOUT,
    )

    assert result.returncode == 0, result.stdout + result.stderr


def test_dev_shell_does_not_inject_fortify_into_strict_o0_tests() -> None:
    flake = FLAKE.read_text()
    assert 'hardeningDisable = [ "fortify" "fortify3" ];' in flake


def test_perf_target_pairs_the_host_c_and_cxx_drivers():
    # A clang build linked by GCC's c++ would mix two toolchains' runtimes.
    command = next(line for line in _make_dry_run("NIX=", "perf-self").splitlines() if "tests.benchmarks.perf" in line)
    cc, cxx = ("clang", "clang++") if platform.system() == "Darwin" else ("cc", "c++")
    assert f'--cc "{cc}" --cxx "{cxx}"' in command


def test_the_gate_runs_its_independent_stages_side_by_side_and_the_bursts_alone():
    output = _make_dry_run("test", "NIX=").replace("\\\n", " ")
    lines = output.splitlines()
    commands = [shlex.split(line) for line in lines if "python3 -m pytest" in line]

    assert len(commands) == 3
    for command in commands:
        pytest_index = command.index("pytest")
        assert command[pytest_index - 2 : pytest_index] == ["python3", "-m"]
    parallel, serial_bootstrap, e40 = [command[command.index("pytest") + 1 :] for command in commands]
    assert "tests/" in parallel
    assert "--ignore=tests/unit/btrc/test_bootstrap.py" in parallel
    assert parallel[parallel.index("-m") + 1] == "not e40_qualification"
    assert parallel[parallel.index("-n") + 1] == "8"
    # An idle worker takes waiting tests from a busy one: the long tests of one file do not queue behind each other.
    assert parallel[parallel.index("--dist") + 1] == "worksteal"
    assert "tests/unit/" in e40
    assert e40[e40.index("-m") + 1] == "e40_qualification and not nightly"
    assert e40[e40.index("-n") + 1] == "0"
    # The bootstrap is one process of its own beside the suite's workers, never one of them.
    assert "tests/unit/btrc/test_bootstrap.py" in serial_bootstrap
    assert "tests/" not in serial_bootstrap
    assert "-n" not in serial_bootstrap
    assert "-m" not in serial_bootstrap

    # One make runs the suite, the boundary check and the bootstrap together; the bursts follow in their own.
    stages, bursts = [shlex.split(line) for line in lines if line.startswith("make ")]
    assert stages[-3:] == ["test-suite", "test-boundaries", "bootstrap"] and "-j3" in stages
    assert bursts[-2:] == ["test-e40", "E40_BURST_REPETITIONS=25"] and not [
        flag for flag in bursts if flag.startswith("-j")
    ]
    burst_run = next(index for index, line in enumerate(lines) if "e40_qualification and not nightly" in line)
    assert all(
        index < burst_run for index, line in enumerate(lines) if "boundary-check" in line or "test_bootstrap" in line
    )
    assert lines[burst_run].startswith("env BTRC_E40_BURST_REPETITIONS=25 .github/ci/virtual-display.sh ")
    # The gate met the stages' prerequisites once; a stage's make does not check generated sources again.
    for invocation in (stages, bursts):
        skipped = [invocation[index + 1] for index, flag in enumerate(invocation) if flag == "-o"]
        assert skipped == ["generated-check", "compiler-codegen-check", "gpu-required", "gpu"]
    assert output.count("python3 -m src.compiler.codegen.main check") == 1
    # All three take the suite's one cached compiler: the check runs it, the bootstrap starts from it.
    # On macOS the shards' compiler is the product's host composition, which the cache does not hold, so the
    # check there builds its own as it always did.
    if platform.system() == "Darwin":
        assert "selfhost_cache ensure" not in output and "--selfhost-compiler" not in output
        assert "boundary-check --report build/boundary-report.json" in output
    else:
        assert "python3 -m tests.harness.selfhost_cache ensure" in output
        assert "boundary-check --report build/boundary-report.json --selfhost-compiler build/btrcc-test/btrcc" in output

    # Alone, the bursts repeat the qualification count, and so does the nightly set.
    alone = _make_dry_run("test-e40", "NIX=")
    assert "env BTRC_E40_BURST_REPETITIONS=100 .github/ci/virtual-display.sh " in alone
    nightly = _make_dry_run("test-nightly", "NIX=")
    assert "test-e40 E40_BURST_REPETITIONS=100" in nightly
    assert "env BTRC_E40_BURST_REPETITIONS=100 .github/ci/virtual-display.sh " in nightly
    fairness = (REPO_ROOT / "tests/unit/python/test_native_ui2_fairness_linux.py").read_text()
    assert 'BURST_REPETITIONS = int(os.environ.get("BTRC_E40_BURST_REPETITIONS", "100"))' in fairness
    assert "str(BURST_REPETITIONS)]" in fairness and '"100"]' not in fairness
    # A cell's evidence is only ever the full count.
    assert 'report["repetitions"] != 100' in (REPO_ROOT / "tests/harness/e40.py").read_text()

    bootstrap = _make_dry_run("bootstrap", "NIX=")
    bootstrap_command = next(line for line in bootstrap.splitlines() if "python3 -m pytest" in line)
    assert "tests/unit/btrc/test_bootstrap.py" in bootstrap_command
    assert " -n " not in bootstrap_command


def _collected(*arguments: str) -> set[str]:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-c",
            str(REPO_ROOT / "src/compiler/python/pyproject.toml"),
            "--rootdir=.",
            "--collect-only",
            "-q",
            "-p",
            "no:cacheprovider",
            *arguments,
        ],
        cwd=REPO_ROOT,
        env={**os.environ, "PYTEST_ADDOPTS": ""},
        capture_output=True,
        text=True,
        timeout=TRANSPILE_TIMEOUT,
    )
    assert result.returncode in (0, 5), result.stdout + result.stderr
    return {line for line in result.stdout.splitlines() if "::" in line}


def test_sustained_loads_run_in_the_nightly_set_and_nothing_is_dropped():
    suite = "tests/unit/python/test_native_ui2_fairness_linux.py"
    qualification = _collected(suite, "-m", "e40_qualification")
    main_gate = _collected(suite, "-m", "e40_qualification and not nightly")
    nightly = _collected(suite, "-m", "e40_qualification and nightly")
    parallel = _collected(suite, "-m", "not e40_qualification")

    # Four ten-minute loads leave `make test`; the bursts and the ten-second form stay.
    assert nightly == {
        f"{suite}::test_linux_e40_sustained_load[{frontend}-{variant}]"
        for frontend in ("python", "selfhost")
        for variant in ("plain", "sanitized")
    }
    assert len(main_gate) == 64 and all("::test_linux_e40_repeated_bursts[" in node for node in main_gate)
    assert main_gate | nightly == qualification and not main_gate & nightly
    assert len(parallel) == 4 and all("::test_linux_e40_diagnostic[" in node for node in parallel)
    # Nothing else in the tree is nightly, so the two targets together run what `test-e40` ran.
    assert _collected("tests/unit/", "-m", "nightly") == nightly

    output = _make_dry_run("test-nightly", "NIX=").replace("\\\n", " ")
    lines = output.splitlines()
    (run,) = [line for line in lines if "python3 -m pytest" in line and "e40_qualification and nightly" in line]
    command = shlex.split(run)
    assert command[0] == ".github/ci/virtual-display.sh"
    arguments = command[command.index("pytest") + 1 :]
    assert "tests/unit/" in arguments
    assert arguments[arguments.index("-m") + 1] == "e40_qualification and nightly"
    assert arguments[arguments.index("-n") + 1] == "0"
    assert "--skip-report=build/skip-report-nightly-e40.json" in arguments
    gate = next(index for index, line in enumerate(lines) if "skip-gate build/skip-report-nightly-e40.json" in line)
    assert gate > lines.index(run)


def test_main_gate_runs_portable_boundaries_and_keeps_observed_proof_explicit():
    makefile = MAKEFILE.read_text()
    stages = next(line for line in makefile.splitlines() if line.startswith("TEST_STAGES :="))
    assert "test-boundaries" in stages.split()
    assert "test-boundaries-observed" not in stages

    portable = _make_dry_run("test-boundaries", "NIX=")
    assert "python3 -m src.compiler.codegen.main boundary-check" in portable
    assert "--require-observed" not in portable

    observed = _make_dry_run("test-boundaries-observed", "NIX=")
    assert "python3 -m src.compiler.codegen.main boundary-check --require-observed" in observed

    full = _make_dry_run("test", "NIX=")
    assert "--require-observed" not in full
    assert full.count("python3 -m src.compiler.codegen.main boundary-check") == 1


def test_podman_machine_matches_the_documented_host_capacity():
    agents = (REPO_ROOT / "AGENTS.md").read_text()
    row = next(line for line in agents.splitlines() if "`podman-machine-default`" in line)
    memory, cpus, disk = (int(value) for value in re.findall(r"(\d+) (?:GiB|CPUs|GB disk)", row))

    assert f"machine = {{ memory = {memory * 1024}; cpus = {cpus}; disk = {disk}; }};" in FLAKE.read_text()
    assert "test_*.c" not in (REPO_ROOT / ".gitignore").read_text()


def test_container_builds_never_prune_global_podman_state():
    build_sources = _make_rules() + (DEVCONTAINER_CONFIG / "host.nix").read_text()

    assert "image prune" not in build_sources
    assert "volume prune" not in build_sources


def test_devcontainer_policy_and_generated_output_are_unambiguously_filtered():
    assert {path.name for path in DEVCONTAINER_CONFIG.glob("*.nix")} == {
        "containerfile.nix",
        "default.nix",
        "devcontainer.nix",
        "embedded-web-shell.nix",
        "host.nix",
        # The .#platforms shell's additions, which the CI image never imports.
        "platforms.nix",
        "stdlib-windows-sdk.nix",
        "webview2-sdk-prebuilt.nix",
        "wgpu-native-prebuilt.nix",
    }
    assert "files = import ./nix" in (REPO_ROOT / "flake.nix").read_text()
    assert "nix/ /tmp/flake/nix/" in (DEVCONTAINER_CONFIG / "containerfile.nix").read_text()
    ignored = (REPO_ROOT / ".gitignore").read_text().splitlines()
    assert "/build/" not in ignored
    assert "/build/generated/" in ignored
    assert "/build/out/" in ignored


def test_devcontainer_context_excludes_repo_state_and_stages_lsp_runtime():
    ignored = (REPO_ROOT / ".dockerignore").read_text()
    containerfile = (DEVCONTAINER_CONFIG / "containerfile.nix").read_text()

    assert ignored.startswith("*\n")
    assert "!.git" not in ignored
    # The deny-all rule keeps build/ (generated C, test compilers, bundles)
    # out of the context; no rule may admit it back.
    assert "!build" not in ignored
    for local_state in (
        "**/.venv/",
        "**/.pytest_cache/",
        "**/.ruff_cache/",
        "**/.btrc-cache/",
        "**/.DS_Store",
    ):
        assert local_state in ignored
    for source in ("src/compiler/python/", "src/devex/lsp/", "src/language/", "src/stdlib/", "src/runtime/gpu/"):
        assert f"COPY --chown=${{uid}}:${{uid}} {source}" in containerfile
    assert "!src/compiler/**" not in ignored


def test_devcontainer_stages_the_gpu_runtime_its_dev_shell_builds():
    """The dev shell links btrc-gpu, built from gpuRuntimeSource inside the image's staged flake."""
    flake = FLAKE.read_text()
    containerfile = (DEVCONTAINER_CONFIG / "containerfile.nix").read_text()
    admitted = (REPO_ROOT / ".dockerignore").read_text().splitlines()
    subset = re.search(r"gpuRuntimeSource = sourceSubset \{\s*prefixes = \[(.*?)\];", flake, re.S)
    assert subset is not None
    prefixes = re.findall(r'"([^"]+)"', subset.group(1))

    assert prefixes
    for prefix in prefixes:
        assert f"COPY --chown=${{uid}}:${{uid}} {prefix} /tmp/flake/{prefix}" in containerfile
        assert f"!{prefix}**" in admitted
        parts = prefix.rstrip("/").split("/")
        for depth in range(1, len(parts) + 1):
            assert f"!{'/'.join(parts[:depth])}/" in admitted, prefix


def test_devcontainer_image_build_survives_a_flaky_binary_cache():
    """CI lost runs to cache.nixos.org HTTP/2 framing errors and 416s inside the image build."""
    containerfile = (DEVCONTAINER_CONFIG / "containerfile.nix").read_text()
    install = containerfile[containerfile.index("determinate-nix-installer.sh install") :]
    install = install[: install.index("rm -f /tmp/determinate-nix-installer.sh")]

    for setting in (
        "experimental-features = nix-command flakes",
        "http2 = false",
        "download-attempts = 10",
        "connect-timeout = 15",
        "fallback = true",
    ):
        assert f'--extra-conf "{setting}"' in install, setting
    evaluation = containerfile[containerfile.index("RUN cd /tmp/flake") :]
    evaluation = evaluation[: evaluation.index("rm -rf /tmp/flake")]
    assert "for attempt in 1 2 3; do" in evaluation
    assert 'nix print-dev-env ${cfg.devShell or "."} > ${home}/.nix-devshell.sh && break;' in evaluation
    # The last failure still fails the build rather than leaving an empty shell file.
    assert '[ "$attempt" -lt 3 ] || exit 1;' in evaluation


def test_devcontainer_external_tools_are_version_and_digest_pinned():
    flake = (REPO_ROOT / "flake.nix").read_text()
    containerfile = (DEVCONTAINER_CONFIG / "containerfile.nix").read_text()

    assert (
        'baseImage = "alpine:3.24.1@sha256:28bd5fe8b56d1bd048e5babf5b10710ebe0bae67db86916198a6eec434943f8b";'
    ) in flake
    assert 'nixInstallerVersion = "v3.21.5";' in flake
    assert ('nixInstallerSha256 = "c9368f4bbfbc78ace32bf018cb15534344b33c0161468deddbfcc8a04f7c9a01";') in flake
    assert 'claudeCode = { enable = true; version = "2.1.207"; };' in flake
    assert "FROM alpine:latest" not in containerfile
    assert "https://install.determinate.systems/nix |" not in containerfile
    assert "https://install.determinate.systems/nix/tag/${cfg.nixInstallerVersion}" in containerfile
    assert "${cfg.nixInstallerSha256}  /tmp/determinate-nix-installer.sh" in containerfile
    assert "sha256sum -c -" in containerfile


def test_optional_native_backends_only_skip_missing_dependencies():
    makefile = MAKEFILE.read_text()
    flake = (REPO_ROOT / "flake.nix").read_text()

    assert makefile.count(" -E ") >= 1
    assert "$$CC" not in makefile
    assert makefile.count("$(CC)") >= 3
    assert '|| echo "GPU runtime skipped' not in makefile
    assert '|| echo "GUI window backend skipped' not in makefile
    assert '|| echo "GUI font backend skipped' not in makefile
    # Fonts use first-party BTRC readers and rasterizers with no freetype2
    # pkg-config record, flake dev-shell package, or font build shell variables.
    assert 'name = "freetype2"' not in (REPO_ROOT / "src/stdlib/UI/Native/btrc.toml").read_text()
    assert 'name = "freetype2"' not in (REPO_ROOT / "src/stdlib/UI/Fonts/btrc.toml").read_text()
    assert " freetype" not in flake
    assert "FONT_CFLAGS" not in flake and "FONT_LDFLAGS" not in flake


def test_macos_shell_supplies_the_native_provider_and_proof_sdks():
    """The reader implements a compiler provider only on Apple hosts (src/compiler/native_readers/NativeHeaderReader.cpp)."""
    flake = FLAKE.read_text()
    shell = flake.split("devShells = ", 1)[1].split("packages = eachSystem", 1)[0]
    darwin_packages = flake.split("pkgs.lib.optionals pkgs.stdenv.hostPlatform.isDarwin [", 1)[1].split("]", 1)[0]
    darwin_environment = shell.split("lib.optionalAttrs isDarwin {", 1)[1].split("} //", 1)[0]

    assert "pugixml sqlite.dev" in darwin_packages
    assert 'BTRC_NATIVE_PROVIDER_CC = "${pkgs.llvmPackages_21.stdenv.cc}/bin/clang";' in darwin_environment
    assert 'BTRC_NATIVE_PROVIDER_CXX = "${pkgs.llvmPackages_21.stdenv.cc}/bin/clang++";' in darwin_environment
    # The reader is built against the same drivers it accepts as a provider.
    assert "-DBTRC_NATIVE_CLANG_DRIVER='\"${pkgs.llvmPackages_21.stdenv.cc}/bin/clang\"'" in flake
    assert flake.count("BTRC_NATIVE_PROVIDER_CC") == 1


def test_dev_shell_links_the_patched_webgpu_library_once():
    flake = FLAKE.read_text()
    shell = flake.split("devShells = ", 1)[1].split("packages = eachSystem", 1)[0]

    assert "nixd wgpu-native" not in flake
    assert "self.packages.${system}.wgpu-native" in shell
    assert 'GPU_LDFLAGS = "-L${self.packages.${system}.wgpu-native}/lib' in shell
    assert "${pkgs.wgpu-native}/lib" not in shell


def test_webgpu_library_finds_a_vulkan_loader_without_a_driver_supplied_one():
    # A Mesa-only NixOS host (the Steam Deck) has drivers under the driver
    # prefix and no loader; nixpkgs' loader follows it on the runpath.
    assert "patchelf --add-rpath /run/opengl-driver/lib:${pkgs.vulkan-loader}/lib" in FLAKE.read_text()


def test_flake_exports_no_alias_outputs_or_unused_ports():
    flake = FLAKE.read_text()
    devcontainer = (DEVCONTAINER_CONFIG / "devcontainer.nix").read_text()

    assert "btrcpy = self.apps" not in flake
    assert "inherit btrcpy btrcc btrc-format btrc-lsp;" in flake
    assert "btrc-vscode-extension = btrc-vscode;" in flake
    assert "ports = [" not in flake and "forwardPorts" not in devcontainer


def test_ci_devcontainer_omits_claude_code():
    flake = FLAKE.read_text()
    containerfile = (DEVCONTAINER_CONFIG / "containerfile.nix").read_text()

    assert "claudeCode = cfg.claudeCode // { enable = false; };" in flake
    assert "share = cfg.share // { claude = false; };" in flake
    assert 'devcontainer-ci = devcontainerFiles "${cfg.name}-devcontainer-ci" ciFiles;' in flake
    assert 'devShell = ".#embedded-web";' in flake
    assert (DEVCONTAINER_CONFIG / "embedded-web-shell.nix").is_file()
    assert "COPY --chown=${uid}:${uid} nix/ /tmp/flake/nix/" in containerfile
    assert "!nix/*.nix" in (REPO_ROOT / ".dockerignore").read_text().splitlines()
    assert "lib.optionalString cfg.claudeCode.enable" in containerfile
    assert "nix build .#devcontainer-ci" in _make_dry_run("devcontainer", "CI=true")
    assert "nix build .#devcontainer " in _make_dry_run("devcontainer", "CI=")


def test_devcontainer_stages_the_packaged_formatter_source():
    """The shell's btrc-format is built from the staged flake, not the bind-mounted checkout."""
    containerfile = (DEVCONTAINER_CONFIG / "containerfile.nix").read_text()
    admitted = (REPO_ROOT / ".dockerignore").read_text().splitlines()

    assert "COPY --chown=${uid}:${uid} src/devex/formatter/ /tmp/flake/src/devex/formatter/" in containerfile
    assert "!src/devex/formatter/**" in admitted


def test_btrcc_c_rebuilds_for_every_input_category():
    representative_inputs = [
        "src/compiler/python/ir/lowering/lowerer.py",
        "src/compiler/btrc/ir/lowering/Lowerer.btrc",
        "src/stdlib/Core/Collections/Vector.btrc",
        "src/language/grammar.ebnf",
        "src/language/ast.asdl",
        "src/compiler/python/syntax/ast/generated.py",
        "src/compiler/btrc/generated/ast/Node.btrc",
    ]

    for source in representative_inputs:
        output = _make_dry_run("--what-if", source, "dist/btrcc.c")
        assert "python3 -m src.compiler.build transpile" in output, source


def test_native_btrcc_rebuilds_from_changed_selfhost_source():
    output = _make_dry_run(
        "--what-if",
        "src/compiler/btrc/frontend/Packages.btrc",
        "bin/btrcc",
        "NIX=",
    )

    assert "python3 -m src.compiler.build transpile" in output
    generated = "dist/btrcc-macos-native.c" if platform.system() == "Darwin" else "dist/btrcc.c"
    assert f"compile --input {generated} --output bin/btrcc --" in output


def test_windows_btrcc_builds_the_host_entrypoint_without_unix_reader():
    output = _make_dry_run("--what-if", "src/compiler/btrc/frontend/Models.btrc", "btrcc-windows-x64", "NIX=")
    assert "src/compiler/btrc/cli/WindowsMain.btrc" in output
    assert "src/compiler/btrc/BtrccMain.btrc" not in output
    assert "compile --input dist/btrcc-windows.c --output build/btrcc/windows-x64/btrcc.exe --" in output


def test_btrcc_checks_ast_dependencies_before_transpiling():
    output = _make_dry_run("--what-if", "src/language/ast.asdl", "dist/btrcc.c")

    generated_check = "python3 -m src.compiler.codegen.main check"
    transpile = "python3 -m src.compiler.build transpile"
    assert generated_check in output
    assert output.index(generated_check) < output.index(transpile)


def test_btrcc_release_targets_publish_bundles_not_raw_dist_binaries():
    linux = _make_dry_run("btrcc-linux-x64", "NIX=")
    windows = _make_dry_run("btrcc-windows-x64", "NIX=")

    assert "--output build/btrcc/linux-x64/btrcc --" in linux
    assert "--binary build/btrcc/linux-x64/btrcc --target linux-x64" in linux
    assert "--output build/btrcc/windows-x64/btrcc.exe --" in windows
    assert "--target windows-x64 --output-dir dist" in windows
    assert "src.compiler.codegen.main check" in linux + windows


# Each Unix bundle: its release C file, the row that file is generated for, the
# other row whose identity the gate proves, and the other OS's file it must not use.
RELEASE_C_BUNDLES = {
    "btrcc-linux-x64": ("dist/btrcc.c", "linux-x86_64", "linux-aarch64", "linux-x64", "dist/btrcc-macos.c"),
    "btrcc-linux-arm64": ("dist/btrcc.c", "linux-x86_64", "linux-aarch64", "linux-arm64", "dist/btrcc-macos.c"),
    "btrcc-macos-x64": ("dist/btrcc-macos.c", "macos-x86_64", "macos-aarch64", "macos-x64", "dist/btrcc.c"),
    "btrcc-macos-arm64": ("dist/btrcc-macos.c", "macos-x86_64", "macos-aarch64", "macos-arm64", "dist/btrcc.c"),
}


@pytest.mark.parametrize("bundle", sorted(RELEASE_C_BUNDLES))
def test_release_c_files_are_generated_for_their_rows_and_checked_per_row(bundle: str):
    """Each release C file is generated for an explicit row, never the host, and
    the gate proves it byte-identical for its other architecture through an
    incremental stamp (platform-target-contract.md §1.8)."""

    c_file, row, checked_row, build, other_file = RELEASE_C_BUNDLES[bundle]
    output = _make_dry_run("--always-make", bundle, "NIX=")
    stamp = f"build/btrcc/release-c/{checked_row}"

    assert f"BtrccMain.btrc --target {row} --output {c_file}" in output
    assert f"--target {checked_row} --output {stamp}.c" in output
    assert f"cmp -s {c_file} {stamp}.c" in output
    assert f"touch {stamp}.ok" in output
    assert f"compile --input {c_file} --output build/btrcc/{build}/btrcc --" in output
    assert other_file not in output


def test_windows_release_c_and_samples_are_generated_for_windows_x86_64():
    windows = _make_dry_run("--always-make", "test-windows", "NIX=")

    assert "WindowsMain.btrc --target windows-x86_64 --output dist/btrcc-windows.c" in windows
    assert "--no-cache --target windows-x86_64 -o dist/win_sample.c" in windows
    assert "--no-cache --target windows-x86_64 -o dist/win_paths.c" in windows


def test_explicit_generation_target_forces_regeneration_without_aliases():
    output = _make_dry_run("generate", "NIX=")

    assert "python3 -m src.compiler.codegen.main generate" in output
    # One target regenerates every catalog; the per-AST aliases and the longer name were removed.
    assert "\nast-generate" not in _make_rules()
    assert "\ncompiler-codegen-generate" not in _make_rules()


def test_clean_covers_generated_and_runtime_build_directories():
    output = _make_dry_run("clean")

    for path in [
        "dist/",
        "build/generated/",
        "build/out/",
        "build/btrcc/",
        "build/temp.*/",
        ".coverage.*",
        "coverage.json",
        "build/devex/vscode/",
        "build/stdlib/",
    ]:
        assert path in output
    assert "-name '*.dSYM'" in output
    assert "-name '*.o'" in output
    assert "find . -type" not in output
    assert "find src tests -type" in output
    # A find root that does not exist exits nonzero and stops make; every root
    # must name a tracked directory.
    for line in output.splitlines():
        if line.startswith("find "):
            roots = line.split(" -type", 1)[0].split()[1:]
            assert all((REPO_ROOT / root).is_dir() for root in roots), line
    assert "-C bench" not in output
    assert "test_*.c" not in output


def test_linux_ci_script_defaults_to_the_makefile_targets_as_separate_words():
    script = (REPO_ROOT / ".github" / "ci" / "linux-ci.sh").read_text()
    default = next(line for line in MAKEFILE.read_text().splitlines() if line.startswith("LINUX_CI_TARGETS ?="))
    targets = default.split("?=", 1)[1].split()

    # "${@:-a b}" expands to the single word "a b", which make takes as one
    # target name.
    assert '"${@:-' not in script
    assert f"  set -- {' '.join(targets)}\n" in script
    assert script.rstrip().endswith('"$@"')
    assert "Four things differ" in script


def test_linux_ci_script_keeps_the_containers_bin_off_the_host_checkout():
    """A Linux bin/btrcc built in the container never replaces the host's (a Mach-O on the Mac)."""
    script = (REPO_ROOT / ".github" / "ci" / "linux-ci.sh").read_text()
    code = "\n".join(line for line in script.splitlines() if not line.lstrip().startswith("#"))

    assert 'mkdir -p "$private/bin"' in code
    assert 'mounts+=(-v "$private/bin:/workspace/bin")' in code
    # The private bin/ is mounted over the workspace, so it follows it.
    assert code.index('mounts=(-v "$repo:/workspace")') < code.index('"$private/bin:/workspace/bin"')


def test_ast_generation_is_validated_before_atomic_replacement():
    makefile = _make_rules()
    verification = (REPO_ROOT / "src" / "compiler" / "codegen" / "verification.py").read_text()

    assert "tempfile.mkstemp" in verification
    assert "os.replace(temporary, target)" in verification
    assert "> src/compiler/python/syntax/ast/generated.py" not in makefile
    assert "> src/compiler/btrc/generated/ast/Node.btrc" not in makefile


def test_extension_build_uses_locked_dependencies():
    makefile = MAKEFILE.read_text()
    manifest_text = (REPO_ROOT / "src" / "devex" / "vscode" / "package.json").read_text()
    manifest = json.loads(manifest_text)

    assert "node src/devex/vscode/packaging/prepare.js" in makefile
    assert "cd build/devex/vscode && npm ci && npm test && npm run package" in makefile
    assert manifest["scripts"]["typecheck"] == "tsc --noEmit"
    assert manifest["scripts"]["test"] == (
        "npm run typecheck && npm run compile && npm run esbuild-test-modules "
        "&& node --test ../../../tests/unit/vscode/*.test.js"
    )
    assert manifest["engines"]["vscode"] == "^1.85.0"
    assert manifest["devDependencies"]["@types/vscode"] == "1.85.0"
    assert manifest["devDependencies"]["@types/node"].startswith("^18.")
    assert (REPO_ROOT / "src" / "devex" / "vscode" / "package-lock.json").exists()
    output = _make_dry_run("extension")
    assert output.index("src.compiler.codegen.main check") < output.index("npm ci")
    assert "python3 -m src.compiler.codegen.main check" in output


def test_python_wheel_preserves_import_namespace_and_runtime_sources():
    config = tomllib.loads((REPO_ROOT / "src/compiler/python/pyproject.toml").read_text())
    setuptools = config["tool"]["setuptools"]
    discovery = setuptools["packages"]["find"]
    package_data = setuptools["package-data"]["*"]

    assert config["project"]["readme"] == "README.md"
    assert discovery["where"] == ["."]
    assert "src*" in discovery["include"]
    assert "src.devex.vscode*" in discovery["exclude"]
    assert {"*.asdl", "*.btrc", "*.ebnf", "btrc.lock", "btrc.symbols"} <= set(package_data)
    assert "exclude-package-data" not in setuptools
    # Every tracked runtime input under a packaged directory reaches the wheel.
    tracked = subprocess.run(
        ["git", "ls-files", "src"], cwd=REPO_ROOT, check=True, capture_output=True, text=True, timeout=TOOL_TIMEOUT
    ).stdout.split()
    unpackaged = [
        path
        for path in tracked
        if not path.startswith("src/devex/vscode/")
        and path != "src/compiler/python/pyproject.toml"
        and not path.endswith(".py")
        and not any(fnmatch.fnmatch(path.rsplit("/", 1)[-1], pattern) for pattern in package_data)
    ]
    assert unpackaged == []
    for target in ("wheel", "package"):
        output = _make_dry_run(target, "NIX=")
        check = next(line for line in output.splitlines() if "zipfile.ZipFile" in line)
        required = check.replace("\\", "").split(" dist/btrc-*.whl ", 1)[1].split()
        assert {"src/language/grammar.ebnf", "src/stdlib/btrc.lock", "src/stdlib/btrc.symbols"} <= set(required)
        # A required path the tree no longer tracks fails every packaging run.
        assert sorted(set(required) - set(tracked)) == []
    hosted_tables = REPO_ROOT / "src/compiler/btrc/generated/hosted_abi/Tables.btrc"
    assert hosted_tables.is_file()
    hosted_source = hosted_tables.read_text()
    assert "class GeneratedHostedAbi" in hosted_source
    assert '#include "' not in hosted_source


def test_nix_runtime_packages_use_the_filtered_runtime_source():
    flake = (REPO_ROOT / "flake.nix").read_text()

    assert 'export PYTHONPATH="${runtimeSource}' in flake
    # The compiler's package holds what the compiler imports and no more: every
    # program a consumer builds has it among its inputs, so the language server
    # in it would rebuild them all on an editor-only commit.
    compiler = flake[flake.index("btrcpy = pkgs.writeShellApplication") : flake.index("btrccExecutable = ")]
    assert 'export PYTHONPATH="${compilerSource}' in compiler and "runtimeSource" not in compiler
    prefixes = flake[flake.index("compilerPrefixes = [") : flake.index("runtimePrefixes = ")]
    assert '"src/compiler/python/"' in prefixes and "src/devex" not in prefixes
    imported = {
        line.split()[1].split(".")[1]
        for path in (REPO_ROOT / "src" / "compiler" / "python").rglob("*.py")
        for line in path.read_text().splitlines()
        if line.startswith(("from src.", "import src."))
    }
    assert imported <= {"compiler", "language", "runtime", "stdlib"}, imported
    assert "runtimeInputs = [ pkgs.python314 pkgs.git ];" in flake
    assert "runtimeInputs = [ lspPython pkgs.git ];" in flake
    assert '"src/compiler/python/"' in flake
    assert '"src/devex/lsp/"' in flake
    assert '"src/compiler/python/tests/"' not in flake
    assert '"src/devex/lsp/tests/"' not in flake


def test_wheel_target_removes_stale_setuptools_outputs_before_building():
    output = _make_dry_run("wheel")

    assert "rm -rf build/lib/ build/bdist.*/ build/python-package/ btrc.egg-info/ src/btrc.egg-info/" in output
    assert "rm -f dist/btrc-*.whl dist/btrc-*.tar.gz" in output
    assert "src.compiler.codegen.main check" in output
    assert "python3 -m build --wheel --no-isolation" in output


def test_package_target_builds_wheel_from_sdist():
    output = _make_dry_run("package")

    assert "rm -rf build/lib/ build/bdist.*/ build/python-package/ btrc.egg-info/ src/btrc.egg-info/" in output
    assert "src.compiler.codegen.main check" in output
    assert "rm -f dist/btrc-*.whl dist/btrc-*.tar.gz" in output
    # With no --wheel/--sdist selector, `build` creates the sdist first and
    # builds the wheel from that clean source artifact.
    assert "python3 -m build --no-isolation" in output


def test_strict_c11_target_treats_extensions_as_errors():
    flags = "-std=c11 -pedantic-errors -Wall -Wextra -Werror -$(C11_OPT)"
    # The cell is CI's target; `make test-c11` runs it once per configuration.
    assert flags in CI_MAKEFILE.read_text()


def _c11_cells(output: str) -> list[tuple[str, str]]:
    return re.findall(r"--skip-report=build/skip-report-c11-([a-z]+)-(O[0-3])\.json", output)


def test_c11_gate_runs_each_ci_configuration_through_the_shard_target():
    """make test-c11 is the CI c11 cells in order, not a second copy of their recipe."""
    output = _make_dry_run("test-c11", "NIX=")

    assert "make --no-print-directory test-c11-one C11_CC=$cc C11_OPT=$opt" in output
    assert _c11_cells(output) == [(cc, opt) for cc in ("gcc", "clang") for opt in ("O0", "O2")]
    assert _make_rules().count("-std=c11 -pedantic-errors -Wall -Wextra -Werror") == 1


def test_c11_cells_at_o1_and_o3_run_in_the_nightly_set_and_none_is_dropped():
    gate = _c11_cells(_make_dry_run("test-c11", "NIX="))
    nightly = _c11_cells(_make_dry_run("test-nightly", "NIX="))

    assert nightly == [(cc, opt) for cc in ("gcc", "clang") for opt in ("O1", "O3")]
    # Together they are the eight cells `make test-c11` used to run.
    assert sorted(gate + nightly) == sorted((cc, opt) for cc in ("gcc", "clang") for opt in ("O0", "O1", "O2", "O3"))
    # A CI row is one C compiler's cells in sequence: the gate's, or the nightly ones.
    assert _c11_cells(_make_dry_run("test-c11-compiler", "NIX=", "C11_CC=clang")) == [("clang", "O0"), ("clang", "O2")]
    row = _make_dry_run("test-c11-compiler", "NIX=", "C11_CC=clang", "C11_SET=nightly")
    assert _c11_cells(row) == [("clang", "O1"), ("clang", "O3")]


def test_c11_cells_of_one_run_share_their_generated_c():
    shared = f'BTRC_TEST_CORPUS_C="{REPO_ROOT / "build/corpus-c"}"'
    for target in (("test-c11",), ("test-c11-compiler", "C11_CC=gcc"), ("test-nightly",)):
        output = _make_dry_run(*target, "NIX=").replace("\\\n", " ")
        cells = [line for line in output.splitlines() if "BTRC_CFLAGS=" in line]
        assert len(cells) >= 2 and all(shared in line for line in cells), target
    # A cell run on its own, and every gate that is not a C11 cell, transpiles for itself.
    for target in ("test-c11-one", "test-shard-corpus-python", "test-shard-corpus-btrc", "test"):
        assert "BTRC_TEST_CORPUS_C" not in _make_dry_run(target, "NIX="), target


def test_plain_pytest_includes_debug_adapter_tests():
    config = tomllib.loads((REPO_ROOT / "src/compiler/python/pyproject.toml").read_text())

    assert "tests" in config["tool"]["pytest"]["ini_options"]["testpaths"]
    # No test module is named *_test.py; the glob only widened collection.
    assert config["tool"]["pytest"]["ini_options"]["python_files"] == ["test_*.py", "runner.py"]
    assert "src/devex/debug/tests" not in config["tool"]["pytest"]["ini_options"]["testpaths"]


def test_ci_builds_installable_artifacts_and_pins_external_actions():
    ci = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text()
    windows = (REPO_ROOT / ".github" / "workflows" / "windows.yml").read_text()

    assert "make NIX= package extension" in ci
    assert (
        "nix build .#btrc .#btrc-lsp .#btrc-vscode-extension .#checks.x86_64-linux.gpu-runtime-package "
        ".#checks.x86_64-linux.native-package-plan .#checks.x86_64-linux.build-package "
        ".#checks.x86_64-linux.formatter-starts --no-link"
    ) in ci
    # After the release builds, the generator's own check and a clean tree
    # stand in for a hand-kept list of generated paths that went stale.
    verify = ci.split("Verify release builds did not mutate", 1)[1].split("\n\n", 1)[0]
    assert "nix develop --command make NIX= generated-check" in verify
    assert 'test -z "$(git status --porcelain --untracked-files=all)"' in verify
    assert "paths=(" not in verify
    assert "@main" not in ci + windows
    assert "actions/checkout@de0fac2e4500dabe0009e67214ff5f5447ce83dd" in ci
    assert "actions/checkout@de0fac2e4500dabe0009e67214ff5f5447ce83dd" in windows
    assert "actions/setup-python@a309ff8b426b58ec0e2a45f0f869d46889d02405" in windows
    assert "DeterminateSystems/determinate-nix-action@c70cb8ae92d68c66953db28a26a63db1665bc837" in ci
    assert "DeterminateSystems/magic-nix-cache-action@908b263ff629f4cc17666315b7fd3ec127c6244d" in ci
    assert '$ver = "0.16.0"' in windows
    assert "68659eb5f1e4eb1437a722f1dd889c5a322c9954607f5edcf337bc3684a75a7e" in windows
    assert "Get-FileHash -Algorithm SHA256 zig.zip" in windows
