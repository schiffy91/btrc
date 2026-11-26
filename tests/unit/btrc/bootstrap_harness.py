"""Stages of the bootstrap fixed-point gate in test_bootstrap.py.

The gate's process runner, its reference and self-hosted compile steps and
the immutable source snapshot every stage reads. test_bootstrap_harness.py
checks the process-boundary contracts here directly.
"""

from __future__ import annotations

import contextlib
import filecmp
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from src.compiler.build import HostCCompiler
from src.compiler.python.frontend.packages import NativeLinkPlan
from src.runtime.link_plan.native_plan import NativeBuildReport, NativePlanBuilder
from tests.harness.c_toolchains import configured_c_compiler, selfhost_link_flags
from tests.harness.process_limits import TOOL_TIMEOUT
from tests.harness.selfhost_cache import ENTRY, SelfhostCompilerCache, reference_compiler_flags

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
CC = configured_c_compiler()
CFLAGS = shlex.split(os.environ.get("BTRC_CFLAGS", "-std=c11 -Wall -Wextra -Werror -pedantic -O2"))


def _absolute_path_flags(flags: list[str]) -> list[str]:
    """Compiles run in scratch directories; repo-relative -I/-include/-isystem
    paths in BTRC_CFLAGS (the Windows compat layer) are resolved against the
    repository so they still land."""
    resolved: list[str] = []
    pending: str | None = None
    for flag in flags:
        if pending is not None:
            candidate = os.path.join(REPO, flag)
            resolved.append(candidate if not os.path.isabs(flag) and os.path.exists(candidate) else flag)
            pending = None
            continue
        if flag in ("-I", "-include", "-isystem"):
            resolved.append(flag)
            pending = flag
            continue
        for prefix in ("-I", "-isystem"):
            if flag.startswith(prefix) and len(flag) > len(prefix):
                path = flag[len(prefix) :]
                candidate = os.path.join(REPO, path)
                if not os.path.isabs(path) and os.path.exists(candidate):
                    flag = prefix + candidate
                break
        resolved.append(flag)
    return resolved


CFLAGS = _absolute_path_flags(CFLAGS)
LDLIBS = shlex.split(os.environ.get("BTRC_LDLIBS", "-lm" if os.name == "nt" else "-lm -lpthread"))
# BTRC_PYTHON overrides the interpreter (Windows CI sets it); otherwise the
# child compiler runs under the interpreter running this test.
PYTHON = shlex.split(os.environ["BTRC_PYTHON"]) if "BTRC_PYTHON" in os.environ else [sys.executable]
BOOTSTRAP_TIMEOUT = int(os.environ.get("BTRC_BOOTSTRAP_TIMEOUT_SECONDS", "1200"))
EXE_SUFFIX = ".exe" if os.name == "nt" else ""
COMPILER_ENTRYPOINT = os.path.join("cli", "WindowsMain.btrc") if os.name == "nt" else "BtrccMain.btrc"
if sys.platform == "darwin" and os.environ.get("BTRC_NATIVE_HEADER_READER"):
    COMPILER_ENTRYPOINT = os.path.join("cli", "MacOSMain.btrc")
REFERENCE_FLAGS = reference_compiler_flags()
COMPILER_HOST_TARGET = REFERENCE_FLAGS[REFERENCE_FLAGS.index("--target") + 1]
# What changes the first stage away from the suite's cached compiler: another interpreter, C flags or libraries.
STAGE_ONE_OVERRIDES = ("BTRC_PYTHON", "BTRC_CFLAGS", "BTRC_LDLIBS")


def terminate_process_tree(process: subprocess.Popen) -> None:
    """Kill the bounded command and every descendant it may have spawned."""
    if os.name == "posix":
        try:
            os.killpg(process.pid, signal.SIGKILL)
            return
        except ProcessLookupError:
            return
        except OSError:
            pass
    elif os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=TOOL_TIMEOUT,
        )
    with contextlib.suppress(ProcessLookupError):
        process.kill()


def run_process(cmd, *, cwd=REPO, timeout, **kwargs):
    """Run one bootstrap stage with a hard, descendant-aware deadline."""
    group_options = (
        {"start_new_session": True}
        if os.name == "posix"
        else {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
        if os.name == "nt"
        else {}
    )
    process = subprocess.Popen(cmd, cwd=cwd, **group_options, **kwargs)
    timed_out = False
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        terminate_process_tree(process)
        stdout, stderr = process.communicate()
        timed_out = True
    except BaseException:
        terminate_process_tree(process)
        process.communicate()
        raise
    if timed_out:
        args = process.args
        # A Windows Popen retains the native process handle until the object is
        # released.  Do that before propagating the timeout: the caller may be
        # a TemporaryDirectory context that immediately removes the executable.
        del process
        raise subprocess.TimeoutExpired(
            args,
            timeout,
            output=stdout,
            stderr=stderr,
        ) from None
    return subprocess.CompletedProcess(process.args, process.returncode, stdout, stderr)


def run_stage(cmd, *, cwd=REPO, timeout, **kwargs):
    return run_process(
        cmd,
        cwd=cwd,
        timeout=timeout,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        **kwargs,
    )


def private_state_dir(directory: str) -> str:
    """Create and enforce a 0700 BTRC_STATE_DIR inside `directory`.

    ``BtrccGenerationOwner`` requires a private 0700 state directory. Under
    pytest ``conftest.py`` supplies one; under ``python -m unittest`` (such as
    Windows CI) the harness supplies one inside each stage's scratch directory.
    """
    state_dir = os.path.join(os.path.realpath(directory), ".btrc-state")
    os.makedirs(state_dir, mode=0o700, exist_ok=True)
    if os.name != "nt":
        os.chmod(state_dir, 0o700)
    return state_dir


def _split_cflags_for_native_builder(flags: Sequence[str]) -> tuple[int, tuple[str, ...]]:
    """Extract optimization level and extra compile flags not owned by NativePlanBuilder."""
    optimization = 2
    extra: list[str] = []
    skip_next = False
    owned_exact = {"-Wall", "-Wextra", "-Werror", "-pedantic", "-pedantic-errors"}
    for flag in flags:
        if skip_next:
            extra.append(flag)
            skip_next = False
            continue
        if flag in ("-I", "-include", "-isystem", "-D"):
            extra.append(flag)
            skip_next = True
            continue
        if flag.startswith("-std="):
            continue
        if flag in owned_exact:
            continue
        if len(flag) == 3 and flag.startswith("-O") and flag[2] in "0123":
            optimization = int(flag[2])
            continue
        extra.append(flag)
    return optimization, tuple(extra)


def _extra_link_flags(ldlibs: Sequence[str], *, compiler: bool) -> tuple[str, ...]:
    flags = list(selfhost_link_flags()) if compiler else []
    for flag in ldlibs:
        if flag not in ("-lm", "-lpthread", "-pthread"):
            flags.append(flag)
    return tuple(flags)


def _paired_cxx_compiler(cc: Sequence[str]) -> list[str]:
    """Select a C++ driver matching `cc` so TargetToolchain validates cleanly."""
    if len(cc) >= 2 and os.path.basename(cc[0]).startswith("zig") and cc[1] == "cc":
        return [cc[0], "c++", *cc[2:]]
    head = os.path.basename(cc[0])
    parent = os.path.dirname(cc[0])
    for src, dst in (("clang", "clang++"), ("gcc", "g++"), ("cc", "c++")):
        if head == src or head.startswith(f"{src}-"):
            candidate = dst + head[len(src) :]
            resolved = os.path.join(parent, candidate) if parent else candidate
            if shutil.which(resolved):
                return [resolved, *cc[1:]]
    default_cxx = HostCCompiler.default_cxx()
    if shutil.which(default_cxx):
        return [default_cxx]
    return list(cc)


def _verify_emitted_units(link_plan_path: str, prefix: str, context: str) -> None:
    with open(link_plan_path, encoding="utf-8") as handle:
        plan = json.load(handle)
    emitted = plan.get("emitted-units")
    digests = plan.get("emitted-unit-digests")
    assert isinstance(emitted, list) and emitted, f"{context}: missing emitted-units in {link_plan_path}"
    assert isinstance(digests, list) and len(digests) == len(emitted), (
        f"{context}: emitted-unit-digests mismatch in {link_plan_path}"
    )
    expected_head = NativeLinkPlan.output_prefix(prefix) + "."
    for unit_path in emitted:
        assert isinstance(unit_path, str) and unit_path.startswith(expected_head), (
            f"{context}: unexpected emitted unit path {unit_path!r}"
        )
        assert os.path.isfile(unit_path), f"{context}: missing emitted unit {unit_path}"


def transpile_with_python_units(
    project_root: str,
    data_root: str,
    in_btrc: str,
    out_prefix: str,
    *,
    jobs: int | None = None,
) -> tuple[str, str]:
    """Stage 1 fallback: reference compiler emits module-unit C + link plan."""
    prefix = os.path.abspath(out_prefix)
    parent = os.path.dirname(prefix)
    os.makedirs(parent, exist_ok=True)
    state_dir = private_state_dir(parent)
    out_c = f"{prefix}.c"
    link_plan = f"{prefix}.link.json"
    # Use the platform command (overridable with BTRC_PYTHON), not
    # sys.executable: under xdist the worker can be a Nix env-wrapper path that
    # is not directly executable from a subprocess.
    r = run_stage(
        [
            *PYTHON,
            "-m",
            "src.compiler.python.main",
            in_btrc,
            *REFERENCE_FLAGS,
            "-o",
            out_c,
            "--emit-units",
            prefix,
            "--module-units",
            *(["--jobs", str(jobs)] if jobs is not None else []),
            "--emit-link-plan",
            link_plan,
        ],
        cwd=project_root,
        env={**os.environ, "BTRC_HOME": data_root, "BTRC_STATE_DIR": state_dir, "PYTHONPATH": project_root},
        timeout=BOOTSTRAP_TIMEOUT,
    )
    assert r.returncode == 0 and os.path.exists(out_c) and os.path.exists(link_plan), (
        f"btrcpy failed to transpile btrcc:\n{r.stderr[:2000]}"
    )
    # The compiler's own sources analyze clean, as its C builds with -Werror.
    assert "warning:" not in r.stderr, r.stderr[:2000]
    _verify_emitted_units(link_plan, prefix, "btrcpy")
    return out_c, link_plan


def shares_the_cached_first_stage() -> bool:
    """Whether stage 1 of this run is the build the suite's cache holds.

    The cache builds the same entry point with the same reference-compiler
    flags and the product's C flags, keyed by every input. A run that names
    another interpreter, other C flags or libraries, or whose entry point is
    a host composition the cache does not build, makes its own.
    """

    entry = os.path.normpath(os.path.join("src", "compiler", "btrc", COMPILER_ENTRYPOINT))
    return entry == os.path.normpath(ENTRY) and not any(name in os.environ for name in STAGE_ONE_OVERRIDES)


def reference_built_compiler(project_root: str, data_root: str, compiler_source: str, directory: str) -> str:
    """Stage 1: the compiler the reference compiler builds from the compiler's own source.

    That is the suite's cached compiler when this run builds it the same way
    (it is built here, once, if no gate built it yet); otherwise it is
    transpiled as module units and compiled in parallel under `directory/stage1`.
    """

    if shares_the_cached_first_stage():
        return str(SelfhostCompilerCache.configured().compiler_binary())
    stage1_dir = os.path.join(directory, "stage1")
    os.makedirs(stage1_dir, exist_ok=True)
    prefix = os.path.join(stage1_dir, "btrcc1")
    binary = os.path.join(stage1_dir, f"btrcc1{EXE_SUFFIX}")
    primary_c, link_plan = transpile_with_python_units(project_root, data_root, compiler_source, prefix)
    compile_units(primary_c, link_plan, binary, compiler=True)
    return binary


def compile_units(
    primary_c: str,
    link_plan: str,
    out_bin: str,
    *,
    compiler: bool = False,
    jobs: int | None = None,
) -> NativeBuildReport:
    """Compile a primary C file and its emitted unit C files in parallel."""
    optimization, extra_compile_flags = _split_cflags_for_native_builder(CFLAGS)
    extra_link_flags = _extra_link_flags(LDLIBS, compiler=compiler)
    output_path = Path(out_bin).parent.resolve() / Path(out_bin).name
    return NativePlanBuilder().build(
        plan_path=Path(link_plan),
        generated_c=Path(primary_c),
        output=output_path,
        cc=CC,
        cxx=_paired_cxx_compiler(CC),
        optimization=optimization,
        jobs=jobs,
        compile_flags=extra_compile_flags,
        link_flags=extra_link_flags,
    )


def compile_c(src_c: str, out_bin: str, *, workdir: str, compiler: bool = False) -> None:
    r = run_stage(
        [*CC, *CFLAGS, src_c, "-o", out_bin, *(selfhost_link_flags() if compiler else []), *LDLIBS],
        cwd=workdir,
        timeout=BOOTSTRAP_TIMEOUT,
    )
    assert r.returncode == 0 and os.path.exists(out_bin), (
        f"{' '.join(CC)} failed to build {os.path.basename(src_c)}:\n{r.stderr[:3000]}"
    )


def run_btrcc_units(
    binary: str,
    in_btrc: str,
    out_prefix: str,
    *,
    data_root: str,
    workdir: str,
    jobs: int | None = None,
) -> tuple[str, str]:
    """Run a btrcc binary in module-unit mode, emitting primary C, units, and link plan."""
    prefix = os.path.abspath(out_prefix)
    parent = os.path.dirname(prefix)
    os.makedirs(parent, exist_ok=True)
    state_dir = private_state_dir(parent)
    out_c = f"{prefix}.c"
    link_plan = f"{prefix}.link.json"
    r = run_stage(
        [
            binary,
            "--strict-imports",
            "--target",
            COMPILER_HOST_TARGET,
            "--no-cache",
            "-o",
            out_c,
            "--emit-units",
            prefix,
            "--module-units",
            *(["--jobs", str(jobs)] if jobs is not None else []),
            "--emit-link-plan",
            link_plan,
            in_btrc,
        ],
        cwd=workdir,
        env={**os.environ, "BTRC_HOME": data_root, "BTRC_STATE_DIR": state_dir},
        timeout=BOOTSTRAP_TIMEOUT,
    )
    assert r.returncode == 0 and os.path.isfile(out_c) and os.path.getsize(out_c) > 0, (
        f"{os.path.basename(binary)} failed on {in_btrc}:\n{r.stderr[:2000]}"
    )
    assert os.path.isfile(link_plan) and os.path.getsize(link_plan) > 0, (
        f"{os.path.basename(binary)} did not write link plan {link_plan}"
    )
    # btrcc reports the reference analyzer's warnings, so compiling itself is warning-free too.
    assert "warning:" not in r.stderr, r.stderr[:2000]
    _verify_emitted_units(link_plan, prefix, os.path.basename(binary))
    return out_c, link_plan


def assert_units_identical(prefix2: str, prefix3: str) -> int:
    """Assert byte-for-byte fixed-point identity across primary C, normalized link plan, and all units."""
    p2 = os.path.abspath(prefix2)
    p3 = os.path.abspath(prefix3)
    c2, c3 = f"{p2}.c", f"{p3}.c"
    assert filecmp.cmp(c2, c3, shallow=False), (
        f"bootstrap not at a fixed point: primary {c2} != {c3} (the self-built compiler does not reproduce itself)"
    )

    plan2_path = f"{p2}.link.json"
    plan3_path = f"{p3}.link.json"
    raw2 = Path(plan2_path).read_text(encoding="utf-8")
    raw3 = Path(plan3_path).read_text(encoding="utf-8")
    plan2 = json.loads(raw2)
    plan3 = json.loads(raw3)

    units2 = plan2.get("emitted-units")
    units3 = plan3.get("emitted-units")
    digests2 = plan2.get("emitted-unit-digests")
    digests3 = plan3.get("emitted-unit-digests")
    assert isinstance(units2, list) and units2, "stage 2 link plan has empty emitted-units"
    assert isinstance(units3, list) and units3, "stage 3 link plan has empty emitted-units"
    assert isinstance(digests2, list) and len(digests2) == len(units2), (
        "stage 2 link plan has missing or mismatched emitted-unit-digests"
    )
    assert isinstance(digests3, list) and len(digests3) == len(units3), (
        "stage 3 link plan has missing or mismatched emitted-unit-digests"
    )
    assert digests2 == digests3, "bootstrap not at a fixed point: emitted-unit-digests differ"

    head2 = NativeLinkPlan.output_prefix(p2) + "."
    head3 = NativeLinkPlan.output_prefix(p3) + "."
    suffixes2: list[str] = []
    for path in units2:
        assert isinstance(path, str) and path.startswith(head2) and path.endswith(".c"), (
            f"unexpected stage 2 unit path {path!r} (expected prefix {head2!r})"
        )
        suffixes2.append(path[len(head2) :])
    suffixes3: list[str] = []
    for path in units3:
        assert isinstance(path, str) and path.startswith(head3) and path.endswith(".c"), (
            f"unexpected stage 3 unit path {path!r} (expected prefix {head3!r})"
        )
        suffixes3.append(path[len(head3) :])
    assert len(set(suffixes2)) == len(suffixes2), "stage 2 emitted-units contains duplicate unit suffixes"
    assert suffixes2 == suffixes3, (
        f"bootstrap not at a fixed point: emitted unit sets differ ({suffixes2} != {suffixes3})"
    )

    normalized2 = {**plan2, "emitted-units": [f"<STAGE_PREFIX>.{s}" for s in suffixes2]}
    normalized3 = {**plan3, "emitted-units": [f"<STAGE_PREFIX>.{s}" for s in suffixes3]}
    assert normalized2 == normalized3, "bootstrap not at a fixed point: normalized link plans differ"

    esc_head2 = json.dumps(head2)[1:-1]
    esc_head3 = json.dumps(head3)[1:-1]
    assert raw2.replace(esc_head2, "<STAGE_PREFIX>.") == raw3.replace(esc_head3, "<STAGE_PREFIX>."), (
        "bootstrap not at a fixed point: normalized link plan bytes differ"
    )

    for suffix, unit2, unit3 in zip(suffixes2, units2, units3, strict=True):
        assert os.path.isfile(unit2), f"missing stage 2 unit {unit2}"
        assert os.path.isfile(unit3), f"missing stage 3 unit {unit3}"
        assert filecmp.cmp(unit2, unit3, shallow=False), (
            f"bootstrap not at a fixed point: unit {suffix} differs ({unit2} != {unit3})"
        )

    return len(units2)


def run_btrcc(binary: str, in_btrc: str, out_c: str, *, data_root: str, workdir: str) -> None:
    """Run a btrcc binary on a .btrc file, streaming emitted C to out_c."""
    output = os.path.join(REPO, out_c)
    with open(output, "w") as generated:
        r = run_process(
            [binary, "--strict-imports", "--target", COMPILER_HOST_TARGET, in_btrc],
            cwd=workdir,
            env={**os.environ, "BTRC_HOME": data_root},
            stdout=generated,
            stderr=subprocess.PIPE,
            text=True,
            timeout=BOOTSTRAP_TIMEOUT,
        )
    assert r.returncode == 0 and os.path.getsize(output) > 0, (
        f"{os.path.basename(binary)} failed on {in_btrc}:\n{r.stderr[:2000]}"
    )
    # btrcc reports the reference analyzer's warnings, so compiling itself is warning-free too.
    assert "warning:" not in r.stderr, r.stderr[:2000]


def snapshot_compiler_inputs(tmp_dir: str) -> tuple[str, str, str]:
    """Copy one immutable, local source snapshot for every bootstrap stage."""
    project_root = os.path.join(tmp_dir, "snapshot")
    source_root = os.path.join(project_root, "src")
    ignored = shutil.ignore_patterns("__pycache__", "*.pyc", "build")
    for relative in (
        os.path.join("compiler", "btrc"),
        os.path.join("compiler", "python"),
        "language",
        "stdlib",
        "runtime",
    ):
        source = os.path.join(REPO, "src", relative)
        destination = os.path.join(source_root, relative)
        os.makedirs(os.path.dirname(destination), exist_ok=True)
        shutil.copytree(source, destination, ignore=ignored)
    compiler = os.path.join(source_root, "compiler", "btrc", COMPILER_ENTRYPOINT)
    return project_root, source_root, compiler
