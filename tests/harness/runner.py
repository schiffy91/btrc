"""Unified pytest runner: every .btrc language test runs through BOTH compilers.

For each PascalCase .btrc program under tests/corpus/ (the shared language corpus —
excluding the subtrees in corpus_files.NON_CORPUS_DIRECTORIES), and for each selected compiler
(--compilers, default "python,btrc"):

1. Transpile to C -- via the Python reference compiler's API, or by running the
   self-hosted btrc compiler (btrcc) binary on the same file.
2. Compile the C with the configured C compiler (C11).
3. Run it; assert exit code 0 and "PASS" in stdout.
4. Compare stdout against the required golden expected/<name>.stdout.
5. Require empty stderr, or compare it against expected/<name>.stderr when
   that explicit golden exists.
6. Require no analyzer warnings, or exactly the warnings in
   expected/<name>.warnings when that golden exists. Both compilers are held
   to the same file, so they report the same warnings at the same positions.

The same corpus and the same goldens hold both compilers to identical behavior,
so the self-hosted compiler is verified against the reference for free. Select a
single compiler with `pytest --compilers=python` (or `=btrc`); `make
test-shard-corpus-python` and `make test-btrc-selfhost` (.github/ci/ci.mk) wire
one each.
"""

import json
import os
import platform
import re
import shlex
import subprocess
import tempfile
from pathlib import Path

import pytest

from src.compiler.python import Compiler, CompilerOptions
from src.runtime.link_plan.native_plan import RuntimeObjects
from tests.harness.c_toolchains import configured_c_compiler
from tests.harness.c_toolchains import default_c_compiler as default_c_compiler  # re-exported for CI steps
from tests.harness.corpus_c_cache import CorpusCCache
from tests.harness.corpus_files import language_test_files
from tests.harness.line_coverage import LineCoverage
from tests.harness.native_build import NativeCorpusBuild
from tests.harness.process_limits import C_COMPILE_TIMEOUT, RUN_TIMEOUT, TRANSPILE_TIMEOUT
from tests.harness.runner_capabilities import (
    TARGET_CAPABILITIES,
    darwin_gpu_flags,
    declared_capabilities,
    loopback_listener_error,
    target_capability_error,
)

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
BTRC_TEST_DIR = os.path.join(_REPO_ROOT, "tests", "corpus")
_GPU_DIR = os.path.join(_REPO_ROOT, "src", "runtime", "gpu")
_GPU_BUILD = os.path.join(_REPO_ROOT, "build", "stdlib", "GPU")

# Compiler and flags configurable via environment; the compiler defaults to
# default_c_compiler() from tests/harness/c_toolchains.py.
BTRC_CC = configured_c_compiler()
BTRC_CFLAGS = shlex.split(os.environ.get("BTRC_CFLAGS", "-std=c11 -pedantic"))

_PYTHON_COMPILER = Compiler()

# Module-unit mode compiles every corpus program as one C unit per source
# compilation group (each stdlib module is its own group), linked together.
MODULE_UNITS = os.environ.get("BTRC_TEST_MODULE_UNITS") == "1"

# Generated C does not depend on the C compiler or its flags, so gates that
# differ only in those (the strict-C11 cells) share it: BTRC_TEST_CORPUS_C
# names the directory, and without it every run transpiles for itself.
CORPUS_C = CorpusCCache.configured()

# `make coverage` asks every reference-compiler program which BTRC lines it ran (tests/harness/line_coverage.py).
LINE_COVERAGE = LineCoverage.configured()


def _python_options() -> CompilerOptions:
    """How the corpus asks the reference compiler for C: with line directives when lines are being counted."""

    return CompilerOptions(map_stdlib_positions=True, use_cache=False, debug=LINE_COVERAGE is not None)


# The corpus limits are the shared test-process limits; the names stay here
# because test modules and the runner's own tests patch them on this module.
BTRC_TRANSPILE_TIMEOUT = TRANSPILE_TIMEOUT
BTRC_RUN_TIMEOUT = RUN_TIMEOUT


def get_btrc_test_files():
    """Recursively find every runnable program in the shared language corpus."""
    return language_test_files(BTRC_TEST_DIR)


def _require_test_capabilities(btrc_path):
    """Skip corpus cases whose explicitly declared host facility is absent."""
    required = declared_capabilities(btrc_path)
    if "loopback-listener" in required:
        if error := loopback_listener_error():
            pytest.skip(error)
    for capability in sorted(required & TARGET_CAPABILITIES):
        if error := target_capability_error(capability):
            pytest.skip(error)


# One rendered warning: the message, then the location line the reference
# CLI and btrcc both print.
_RENDERED_WARNING = re.compile(r"^warning: (.*)\n\s*--> (.*?):(\d+):(\d+)$", re.MULTILINE)


def _warning_line(path, line, col, message):
    """A warning as a golden line, `<repository-relative file>:<line>:<col>: <message>`."""
    relative = os.path.relpath(os.path.join(_REPO_ROOT, path), _REPO_ROOT).replace(os.sep, "/")
    return f"{relative}:{line}:{col}: {message}"


def _python_warnings(result, btrc_path):
    """The reference compiler's warnings, located exactly as its CLI renders them."""
    lines = []
    for diagnostic in result.diagnostics:
        if diagnostic.severity != "warning":
            continue
        location = result.map_diagnostic(diagnostic)
        path, line = location if location is not None else (btrc_path, diagnostic.line)
        lines.append(_warning_line(path, line, diagnostic.col, diagnostic.message))
    return sorted(lines)


def _selfhost_warnings(stderr):
    """btrcc's warnings, parsed from the rendering it shares with the reference CLI."""
    return sorted(
        _warning_line(match.group(2), int(match.group(3)), int(match.group(4)), match.group(1))
        for match in _RENDERED_WARNING.finditer(stderr)
    )


def expected_warnings(btrc_path):
    """The program's warning golden, or none when it has no `.warnings` file."""
    stem = os.path.basename(btrc_path).removesuffix(".btrc")
    golden = os.path.join(os.path.dirname(btrc_path), "expected", stem + ".warnings")
    if not os.path.isfile(golden):
        return []
    with open(golden) as handle:
        return [line for line in handle.read().splitlines() if line]


def _transpile_python(btrc_path, btrc_file):
    """Transpile a .btrc file to C through the reference compiler's public API."""
    return _transpile_python_with_warnings(btrc_path, btrc_file)[0]


def _transpile_python_with_warnings(btrc_path, btrc_file, native_directory=None):
    """The reference compiler's C for a .btrc file, and its sorted warning lines."""
    with open(btrc_path) as f:
        source = f.read()
    result = _PYTHON_COMPILER.compile(source, btrc_path, _python_options())
    assert result.failure is None, f"{btrc_file}: compile failed: {result.failure}"
    assert result.analyzed is None or not result.analyzed.errors, f"Analyzer errors: {result.analyzed.errors}"
    assert result.c_source is not None, f"{btrc_file}: the compiler emitted no C"
    source = (
        result.c_source if native_directory is None else NativeCorpusBuild.from_result(result, Path(native_directory))
    )
    return source, _python_warnings(result, btrc_path)


def _transpile_python_module_units(btrc_path, directory):
    """Transpile through the public compiler API into module units, with the sorted warning lines."""
    with open(btrc_path) as f:
        source = f.read()
    prefix = os.path.join(directory, "program")
    options = CompilerOptions(
        map_stdlib_positions=True,
        use_cache=False,
        units_prefix=prefix,
        module_units=True,
    )
    result = _PYTHON_COMPILER.compile(source, btrc_path, options)
    assert result.failure is None, f"module-unit compile failed: {result.failure}"
    artifact = NativeCorpusBuild.from_result(result, Path(directory))
    return (
        artifact if isinstance(artifact, NativeCorpusBuild) else (result.c_source, *result.c_units)
    ), _python_warnings(result, btrc_path)


def _transpile_btrc(btrcc, btrc_path):
    """Transpile a .btrc file to C by running the self-hosted compiler binary."""
    return _transpile_btrc_with_warnings(btrcc, btrc_path)[0]


def _transpile_btrc_with_warnings(btrcc, btrc_path, native_directory=None):
    """btrcc's C for a .btrc file, and its sorted warning lines.

    btrcc composes the stdlib + resolves includes itself (default mode) and
    writes the C to stdout. The shared fixture supplies an explicit runtime data
    root; the repository cwd keeps test paths and diagnostics deterministic.
    """
    artifact = None
    outputs = []
    if native_directory is not None:
        directory = Path(native_directory)
        artifact = NativeCorpusBuild(directory / "program.c", directory / "program.json", (str(btrcc),))
        outputs = ["-o", str(artifact.primary), "--emit-link-plan", str(artifact.plan)]
    r = subprocess.run(
        [btrcc, btrc_path, *outputs],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=BTRC_TRANSPILE_TIMEOUT,
    )
    assert r.returncode == 0, f"btrcc failed to transpile:\nstderr: {r.stderr[:2000]}"
    source = (
        artifact
        if artifact is not None and artifact.required()
        else (artifact.primary.read_text(encoding="utf-8") if artifact is not None else r.stdout)
    )
    assert source, "btrcc emitted no C"
    return source, _selfhost_warnings(r.stderr)


def _transpile_btrc_module_units(btrcc, btrc_path, directory):
    """Transpile with the self-hosted compiler into module units."""
    primary = os.path.join(directory, "program.c")
    plan = os.path.join(directory, "program.json")
    r = subprocess.run(
        [
            btrcc,
            "--no-cache",
            btrc_path,
            "-o",
            primary,
            "--emit-units",
            os.path.join(directory, "program"),
            "--module-units",
            # Forked workers, but few: the corpus already runs in parallel.
            "--jobs",
            "2",
            "--emit-link-plan",
            plan,
        ],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=BTRC_TRANSPILE_TIMEOUT,
    )
    assert r.returncode == 0, f"btrcc failed to transpile module units:\nstderr: {r.stderr[:2000]}"
    with open(plan) as plan_file:
        units = json.load(plan_file).get("emitted-units", [])
    texts = []
    for path in (primary, *units):
        with open(path) as unit_file:
            texts.append(unit_file.read())
    artifact = NativeCorpusBuild(Path(primary), Path(plan), (str(btrcc),))
    return (artifact if artifact.required() else tuple(texts)), _selfhost_warnings(r.stderr)


def _gcc_flags(c_source, c_path, bin_path, *, native=False):
    """Build the emitted-C command, including the compiler-only compute runtime
    and any separately compiled runtime object the emitted C retains."""
    runtime_objects = RuntimeObjects.selected([c_source])
    host = {"Windows": "windows", "Darwin": "macos"}.get(platform.system(), "linux")
    # Counting lines takes an unoptimised, instrumented build, whatever the gate's own flags ask for.
    c_flags = [*BTRC_CFLAGS, *(LineCoverage.FLAGS if LINE_COVERAGE is not None else ())]
    gcc_flags = [
        *BTRC_CC,
        *c_flags,
        c_path,
        *(str(source) for source in RuntimeObjects.sources(runtime_objects)),
        "-o",
        bin_path,
        "-lm",
        *RuntimeObjects.library_flags(runtime_objects, host),
    ]
    if "pthread.h" in c_source:
        gcc_flags.append("-lpthread")
    dependency_start = len(gcc_flags)
    if "btrc_gpu_compute_internal.h" in c_source:
        if not os.path.isfile(os.path.join(_GPU_BUILD, "libbtrc_gpu.a")):
            pytest.skip("Compute runtime not built (run make gpu)")
        gcc_flags.extend([f"-I{_GPU_DIR}", f"-L{_GPU_BUILD}", "-lbtrc_gpu"])
        dependency_cflags = os.environ.get("GPU_CFLAGS")
        dependency_ldflags = os.environ.get("GPU_LDFLAGS")
        if bool(dependency_cflags) != bool(dependency_ldflags):
            pytest.skip("WebGPU toolchain is unavailable: GPU_CFLAGS and GPU_LDFLAGS must be set together")
        if dependency_cflags and dependency_ldflags:
            gcc_flags.extend(shlex.split(dependency_cflags))
            gcc_flags.extend(shlex.split(dependency_ldflags))
        elif platform.system() == "Darwin":
            platform_flags, error = darwin_gpu_flags()
            if error:
                pytest.skip(error)
            gcc_flags.extend(platform_flags)
        elif platform.system() == "Linux":
            gcc_flags.extend(["-lwgpu_native", "-lpthread"])
        else:
            pytest.skip(f"WebGPU toolchain is unavailable on {platform.system()}: set GPU_CFLAGS and GPU_LDFLAGS")
    if native:
        compile_flags, link_flags = NativeCorpusBuild.split_dependency_flags(gcc_flags[dependency_start:])
        return [*c_flags, *compile_flags], [*c_flags, *link_flags]
    return gcc_flags


def _compile_run_check(c_source, btrc_path, btrc_file):
    """Compile emitted C, run it, assert PASS + exit 0, and match the golden.

    `c_source` is one translation unit, or a tuple whose first unit is the
    primary and whose others are linked with it."""
    native = c_source if isinstance(c_source, NativeCorpusBuild) else None
    units = native.sources() if native is not None else (c_source if isinstance(c_source, tuple) else (c_source,))
    c_source = "\n".join(units)
    with tempfile.NamedTemporaryFile(suffix=".c", delete=False, mode="w") as f:
        f.write(units[0])
        c_path = f.name
    unit_paths = []
    for index, unit in enumerate(units[1:], start=1):
        unit_paths.append(f"{c_path}.unit-{index}.c")
        with open(unit_paths[-1], "w") as unit_file:
            unit_file.write(unit)
    bin_path = c_path.removesuffix(".c")
    try:
        gcc_flags = _gcc_flags(c_source, c_path, bin_path)
        if unit_paths:
            gcc_flags[gcc_flags.index(c_path) + 1 : gcc_flags.index(c_path) + 1] = unit_paths
        # A native plan's objects are gone once it is linked: counting lines keeps gcov's notes, and has the
        # program write its data beside them.
        native_lines = native.primary.parent / "gcov" if native is not None and LINE_COVERAGE is not None else None
        if native is not None:
            compile_flags, link_flags = _gcc_flags(c_source, c_path, bin_path, native=True)
            native.build(
                Path(bin_path),
                cc=BTRC_CC,
                compile_flags=compile_flags,
                link_flags=link_flags,
                runner=LineCoverage.keeping_notes(native_lines, NativeCorpusBuild.run_tool) if native_lines else None,
            )
        else:
            compile_result = subprocess.run(gcc_flags, capture_output=True, text=True, timeout=C_COMPILE_TIMEOUT)
            assert compile_result.returncode == 0, (
                f"gcc failed:\nstdout: {compile_result.stdout}\nstderr: {compile_result.stderr}"
            )
        _require_test_capabilities(btrc_path)
        run_result = subprocess.run(
            [bin_path],
            capture_output=True,
            text=True,
            timeout=BTRC_RUN_TIMEOUT,
            env={**os.environ, "GCOV_PREFIX": str(native_lines)} if native_lines else None,
        )
        if LINE_COVERAGE is not None and not LINE_COVERAGE.record(
            Path(bin_path), *((native_lines,) if native_lines else ())
        ):
            LINE_COVERAGE.unrecorded(btrc_file)  # it ended without exiting, so gcov wrote nothing
        assert run_result.returncode == 0, (
            f"Program exited with {run_result.returncode}:\nstdout: {run_result.stdout}\nstderr: {run_result.stderr}"
        )
        assert "PASS" in run_result.stdout, f"No PASS in output:\n{run_result.stdout}"
        test_dir = os.path.dirname(btrc_path)
        test_name = os.path.basename(btrc_file).replace(".btrc", ".stdout")
        expected_dir = os.path.join(test_dir, "expected")
        expected_stdout_path = os.path.join(expected_dir, test_name)
        assert os.path.isfile(expected_stdout_path), (
            f"Runnable corpus case is missing its stdout golden: {expected_stdout_path}"
        )
        with open(expected_stdout_path) as expected_file:
            expected_stdout = expected_file.read()
        assert run_result.stdout == expected_stdout, (
            f"Stdout mismatch vs golden file:\nExpected:\n{expected_stdout}\nGot:\n{run_result.stdout}"
        )

        expected_stderr_path = expected_stdout_path.removesuffix(".stdout") + ".stderr"
        expected_stderr = ""
        if os.path.isfile(expected_stderr_path):
            with open(expected_stderr_path) as expected_file:
                expected_stderr = expected_file.read()
        assert run_result.stderr == expected_stderr, (
            f"Stderr mismatch vs golden file:\nExpected:\n{expected_stderr}\nGot:\n{run_result.stderr}"
        )
    finally:
        for p in [c_path, bin_path, *unit_paths]:
            if os.path.exists(p):
                os.unlink(p)


def _corpus_c(compiler, btrc_file, request, tmp_path):
    """One program's generated C and warning lines through `compiler`.

    A single translation unit comes from the shared generation when
    BTRC_TEST_CORPUS_C names one that holds it, and is kept there otherwise.
    """
    btrc_path = os.path.join(BTRC_TEST_DIR, btrc_file)
    btrcc = request.getfixturevalue("btrcc_bin") if compiler == "btrc" else None
    shared = None if MODULE_UNITS else CORPUS_C
    if shared is not None:
        kept = shared.load(compiler, btrc_file, btrcc)
        if kept is not None:
            return kept
    if compiler == "python" and MODULE_UNITS:
        c_source, warnings = _transpile_python_module_units(btrc_path, str(tmp_path))
    elif compiler == "python":
        c_source, warnings = _transpile_python_with_warnings(btrc_path, btrc_file, tmp_path)
    elif MODULE_UNITS:
        c_source, warnings = _transpile_btrc_module_units(btrcc, btrc_path, str(tmp_path))
    else:
        c_source, warnings = _transpile_btrc_with_warnings(btrcc, btrc_path, tmp_path)
    if shared is not None and isinstance(c_source, str):
        shared.store(compiler, btrc_file, c_source, warnings, btrcc)
    return c_source, warnings


@pytest.mark.parametrize("btrc_file", get_btrc_test_files())
def test_btrc_file(compiler, btrc_file, request, tmp_path):
    """Run one language test through the selected compiler."""
    btrc_path = os.path.join(BTRC_TEST_DIR, btrc_file)
    c_source, warnings = _corpus_c(compiler, btrc_file, request, tmp_path)
    assert warnings == expected_warnings(btrc_path), f"{compiler} warnings differ from the program's warning golden"
    _compile_run_check(c_source, btrc_path, btrc_file)
