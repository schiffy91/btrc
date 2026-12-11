"""Production Make adapter proofs for compiler-emitted native plans."""

from __future__ import annotations

import ast
import contextlib
import hashlib
import json
import multiprocessing
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from src.compiler.python.abi.generated import TARGET_ROWS
from src.compiler.python.abi.hosted import TargetRepository
from src.compiler.python.artifacts.cache import CompilerGenerationPublisher, CompilerOutput
from src.compiler.python.artifacts.publication import ArtifactPublisher, PublicationLock, PublishedArtifact
from src.compiler.python.frontend.packages import NativeGeneratedUnit, NativeLinkPlan, PackageTarget
from src.runtime.link_plan.native_plan import (
    NativeBuildReport,
    NativePlanBuilder,
    NativePlanError,
    NativePlanReader,
    RuntimeObjects,
    _PreludeAccelerator,
    main,
)
from tests.harness.native import cross_target_environment
from tests.harness.toolchains import HOST_CLANG, RUN_TIMEOUT, TRANSPILE_TIMEOUT, default_toolchain, host_c_compiler
from tests.unit.python.native_plan_fixtures import publish_native_generation

REPO = Path(__file__).resolve().parents[3]
EXAMPLE = REPO / "tests/fixtures/native-package"
# Builds that run their output emit the host row: any other row is a cross
# build through that row's own toolchain.
HOST_LABEL = PackageTarget.parse(None).label


def generated_plan(source="int answer(void) { return 42; }\n", language="c", standard="c11", memory="manual"):
    return NativeLinkPlan(
        PackageTarget.parse(None),
        generated_units=(NativeGeneratedUnit("Adapter", language, standard, memory, source),),
    ).as_dict()


@pytest.mark.parametrize("participant", ["primary", "plan", "secondary"])
def test_pending_generation_rejects_build_before_tools(tmp_path, participant):
    directories = {name: tmp_path / name for name in ("primary", "plan", "secondary")}
    for directory in directories.values():
        directory.mkdir()
    primary = directories["primary"] / "main.c"
    secondary = directories["secondary"] / "part.c"
    plan = directories["plan"] / "plan.json"
    primary.write_text("int main(void) { return 0; }\n")
    secondary.write_text("int answer(void) { return 42; }\n")
    payload = NativeLinkPlan.empty(PackageTarget.parse(None)).as_dict()
    payload["emitted-units"] = [str(secondary)]
    plan.write_text(json.dumps(payload, separators=(",", ":"), sort_keys=True) + "\n")
    # An untrusted journal is evidence to stop, never authority to recover paths.
    marker = directories[participant] / ".unknown.publish.journal"
    marker.write_text('{"targets":["/outside/reader/authority"]}')
    before = {path: path.read_bytes() for path in (primary, secondary, plan, marker)}

    def never_run(*args, **kwargs):
        pytest.fail("a pending compiler generation reached a native build tool")

    with pytest.raises(NativePlanError, match="publication requires recovery"):
        NativePlanBuilder(runner=never_run).build(plan_path=plan, generated_c=primary, output=tmp_path / "program")
    assert {path: path.read_bytes() for path in before} == before


def test_receipt_requests_are_chunked_within_the_protocol_bound():
    """Hundreds of units with SDK-length commands still get batched receipts.

    One request for every unit exceeded the protocol bound, and the build then
    opened one reader session per unit.
    """
    from src.runtime.link_plan.native_plan import MAX_PLAN_BYTES, _PreprocessingReceipts

    arguments = ["clang", "-cc1", *(["-isystem", "/nix/store/" + "x" * 200] * 60)]
    requested = [(index, [*arguments, f"unit-{index}.c"]) for index in range(600)]
    chunks = list(_PreprocessingReceipts._chunks(requested))
    assert len(chunks) > 1
    assert [unit for chunk in chunks for unit in chunk] == requested
    for chunk in chunks:
        size = sum(len(json.dumps({"id": str(index), "cc1": cc1}).encode()) for index, cc1 in chunk)
        assert size <= MAX_PLAN_BYTES // 2
    assert list(_PreprocessingReceipts._chunks([])) == []
    # A small batch still spreads over the build's jobs, in order.
    spread = list(_PreprocessingReceipts._chunks(requested[:40], pieces=8))
    assert len(spread) == 8 and [unit for chunk in spread for unit in chunk] == requested[:40]


@pytest.mark.parametrize("faithful", [True, False])
def test_units_sharing_flags_share_one_verified_driver_expansion(tmp_path, faithful):
    """Only two driver runs per command shape, unless the derived job would differ."""
    from src.runtime.link_plan.native_plan import _PreprocessingReceipts

    receipts = _PreprocessingReceipts(tmp_path, (), subprocess.run)
    calls = []

    def expand(command, directory):
        calls.append(command)
        source = command[command.index("-c") + 1]
        name = Path(source).name
        # An unfaithful driver adds a per-unit detail the template cannot know.
        extra = [] if faithful else [f"-unit-{len(calls)}"]
        return ["clang", "-cc1", "-main-file-name", name, *extra, source, "-o", str(directory / "source.i")]

    receipts._expand = expand
    commands = [
        (
            ["clang", "-std=c11", "-c", str(tmp_path / f"unit-{index}.c"), "-o", str(tmp_path / f"unit-{index}.o")],
            tmp_path / f"unit-{index}.c",
        )
        for index in range(6)
    ]
    expanded = receipts._expand_all(commands, tmp_path, 4)
    assert len(calls) == (2 if faithful else 8)
    for (_, source), job in zip(commands, expanded, strict=True):
        assert job[3] == source.name and str(source) in job


def test_unchanged_generation_outputs_keep_their_files(tmp_path):
    """Only outputs whose bytes changed are replaced; the rest keep inode and mtime.

    Native preprocessing receipts are bound to a unit's inode and mtime, so a
    rewrite of an unchanged unit would force it to be preprocessed again.
    """
    publish_native_generation(tmp_path, 41)
    secondary, plan, primary = tmp_path / "secondary/part.c", tmp_path / "plan/plan.json", tmp_path / "primary/main.c"
    before = {path: path.stat() for path in (primary, secondary, plan)}
    state = tmp_path / "state"
    staged = primary.with_name("candidate-changed")
    staged.write_text("int answer(void); int main(void) { return answer() == 41 ? 0 : 2; }\n")
    unchanged = []
    for path in (secondary, plan):
        copy = path.with_name("candidate-same")
        copy.write_bytes(path.read_bytes())
        unchanged.append(copy)
    CompilerGenerationPublisher(state).publish(
        [
            CompilerOutput(staged, primary, "primary"),
            CompilerOutput(unchanged[0], secondary, "secondary"),
            CompilerOutput(unchanged[1], plan, "link-plan"),
        ]
    )
    after = {path: path.stat() for path in (primary, secondary, plan)}
    assert "? 0 : 2" in primary.read_text()
    assert after[primary].st_ino != before[primary].st_ino
    for path in (secondary, plan):
        assert (after[path].st_ino, after[path].st_mtime_ns) == (before[path].st_ino, before[path].st_mtime_ns)
    assert not any(copy.exists() for copy in unchanged)


@pytest.mark.parametrize("boundary", ["primary", "secondary", "commit"])
def test_crashed_generation_requires_owner_recovery_before_native_build(tmp_path, boundary):
    # The link plan is identical across both generations and is kept in place,
    # so the interrupted replacement is a unit whose bytes differ.
    publish_native_generation(tmp_path, 41)
    child = multiprocessing.get_context("spawn").Process(
        target=publish_native_generation, args=(tmp_path, 42), kwargs={"boundary": boundary}
    )
    child.start()
    child.join(20)
    try:
        assert child.exitcode == 91
        primary, plan = tmp_path / "primary/main.c", tmp_path / "plan/plan.json"

        def never_run(*args, **kwargs):
            pytest.fail("crashed generation reached a tool")

        with pytest.raises(NativePlanError, match="publication requires recovery"):
            NativePlanBuilder(runner=never_run).build(plan_path=plan, generated_c=primary, output=tmp_path / "program")
        CompilerGenerationPublisher(tmp_path / "state").recover(primary)
        NativePlanBuilder().build(plan_path=plan, generated_c=primary, output=tmp_path / "program")
        assert subprocess.run([str(tmp_path / "program")], timeout=15).returncode == 0
        assert f"== {42 if boundary == 'commit' else 41}" in primary.read_text()
    finally:
        if child.is_alive():
            child.terminate()
        child.join(10)


@pytest.mark.parametrize("cached", [False, True])
def test_native_build_holds_generation_through_compilation_and_link(tmp_path, cached):
    publish_native_generation(tmp_path, 41)
    context = multiprocessing.get_context("spawn")
    ready, done = context.Event(), context.Event()
    writer = context.Process(
        target=publish_native_generation, args=(tmp_path, 42), kwargs={"ready": ready, "done": done}
    )
    primary, plan = tmp_path / "primary/main.c", tmp_path / "plan/plan.json"
    output = tmp_path / "program"
    cache = tmp_path / "objects" if cached else None
    if cached:
        # Both builds use an injected runner and therefore ordinary validation.
        # Receipt admission intentionally requires the real subprocess capability.
        NativePlanBuilder(runner=lambda command, **kwargs: subprocess.run(command, **kwargs)).build(
            plan_path=plan, generated_c=primary, output=output, object_cache=cache
        )
    started = False

    def run(command, **kwargs):
        nonlocal started
        if not started:
            started = True
            writer.start()
            assert ready.wait(15), "writer did not reach the publication lock"
        assert not done.wait(0.1), "writer replaced an input during the native build"
        assert writer.is_alive()
        return subprocess.run(command, **kwargs)

    try:
        report = NativePlanBuilder(runner=run).build(
            plan_path=plan, generated_c=primary, output=output, object_cache=cache, jobs=1
        )
        assert started
        assert done.wait(15), "native builder failed to release its locks"
        writer.join(10)
        assert writer.exitcode == 0
        assert subprocess.run([str(output)], timeout=15).returncode == 0
        assert "== 42" in primary.read_text()
        if cached:
            assert all(unit.cache_status == "hit" for unit in report.units)
    finally:
        if started:
            if writer.is_alive():
                writer.terminate()
            writer.join(10)


def test_native_reader_rediscovers_changed_secondary_directories(tmp_path, monkeypatch):
    publish_native_generation(tmp_path, 41)
    read = ArtifactPublisher.read_directories
    attempts = []

    @contextlib.contextmanager
    def changed_between_locks(owner, directories):
        attempts.append(set(directories))
        with read(owner, directories):
            yield
        if len(attempts) == 1:
            publish_native_generation(tmp_path, 42, "moved")

    monkeypatch.setattr(ArtifactPublisher, "read_directories", changed_between_locks)
    output = tmp_path / "program"
    report = NativePlanBuilder().build(
        plan_path=tmp_path / "plan/plan.json", generated_c=tmp_path / "primary/main.c", output=output
    )
    assert len(attempts) == 3
    assert tmp_path / "moved" in attempts[-1]
    assert not (tmp_path / "secondary/part.c").exists()
    assert report.emitted_units == 2
    assert subprocess.run([str(output)], timeout=15).returncode == 0


@pytest.fixture
def aliased_generation(tmp_path):
    aliases = tmp_path / "aliases"
    aliases.mkdir()
    paths = {}
    for role, name in (("primary", "main.c"), ("secondary", "main.c.unit-1.c"), ("plan", "plan.json")):
        directory = tmp_path / role
        directory.mkdir()
        target = directory / name
        target.touch()
        alias = aliases / name
        alias.symlink_to(target)
        paths[role] = alias
    # Quoted includes must resolve beside the compiler's requested source path.
    (aliases / "config.h").write_text("#define EXPECTED 42\n")
    paths["primary"].write_text(
        '#include "config.h"\nint answer(void); int main(void) { return answer() == EXPECTED ? 0 : 1; }\n'
    )
    paths["secondary"].write_text("int answer(void) { return 42; }\n")
    payload = NativeLinkPlan.empty(PackageTarget.parse(None)).as_dict()
    payload["emitted-units"] = [str(paths["secondary"])]
    paths["plan"].write_text(json.dumps(payload, separators=(",", ":"), sort_keys=True) + "\n")
    return paths


@pytest.mark.parametrize("cached", [False, True])
def test_generated_aliases_build_with_requested_include_paths_and_all_locks(tmp_path, aliased_generation, cached):
    paths = aliased_generation
    directories = {p.parent for p in paths.values()} | {p.resolve().parent for p in paths.values()}
    commands = []

    def run(command, **kwargs):
        commands.append(command)
        if os.name != "nt":
            import fcntl

            for directory in directories:
                with (
                    (directory / ".btrc-publications.lock").open("r+b") as lock,
                    pytest.raises(BlockingIOError),
                ):
                    fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return subprocess.run(command, **kwargs)

    output = tmp_path / "program"
    builder = NativePlanBuilder(runner=run)
    options = dict(plan_path=paths["plan"], generated_c=paths["primary"], output=output, jobs=1)
    if cached:
        options["object_cache"] = tmp_path / "objects"
    builder.build(**options)
    assert subprocess.run([str(output)], timeout=15).returncode == 0
    assert all(p.is_symlink() for p in paths.values())
    if cached:
        commands.clear()
        report = builder.build(**options)
        assert all(unit.cache_status == "hit" for unit in report.units)
        assert not any("-c" in command for command in commands)


@pytest.mark.parametrize("participant", ["primary", "secondary", "plan"])
def test_generated_alias_target_journal_rejects_before_tools(tmp_path, aliased_generation, participant):
    paths = aliased_generation
    marker = paths[participant].resolve().parent / ".interrupted.publish.journal"
    marker.write_text("untrusted journal")

    def never_run(*args, **kwargs):
        pytest.fail("aliased pending generation reached a native tool")

    with pytest.raises(NativePlanError, match="publication requires recovery"):
        NativePlanBuilder(runner=never_run).build(
            plan_path=paths["plan"], generated_c=paths["primary"], output=tmp_path / "program"
        )
    assert marker.read_text() == "untrusted journal"


@pytest.mark.parametrize("participant", ["primary", "secondary", "plan"])
def test_generated_alias_retarget_between_lock_attempts_is_rediscovered(
    tmp_path, aliased_generation, monkeypatch, participant
):
    paths = aliased_generation
    replacement = tmp_path / "replacement" / paths[participant].name
    replacement.parent.mkdir()
    replacement.write_bytes(paths[participant].read_bytes())
    read = ArtifactPublisher.read_directories
    attempts = []

    @contextlib.contextmanager
    def retarget_between_locks(owner, directories):
        attempts.append(set(directories))
        with read(owner, directories):
            yield
        if len(attempts) == 1:
            paths[participant].unlink()
            paths[participant].symlink_to(replacement)

    monkeypatch.setattr(ArtifactPublisher, "read_directories", retarget_between_locks)
    with NativePlanReader().generation(paths["plan"], paths["primary"]) as plan:
        assert replacement.parent in attempts[-1]
        assert plan.emitted_paths == (paths["secondary"],)
        assert paths[participant].resolve() == replacement


@pytest.mark.parametrize("field", ["headers", "units"])
def test_generated_alias_support_keeps_package_files_no_follow(tmp_path, aliased_generation, field):
    paths = aliased_generation
    package = tmp_path / "package"
    package.mkdir()
    source = package / "source.c"
    source.write_text("int external(void) { return 7; }\n")
    alias = package / "alias.c"
    alias.symlink_to(source)
    payload = json.loads(paths["plan"].read_text())
    payload["packages"] = [{"dependencies": {}, "name": "Package", "root": str(package)}]
    record = {"package": "Package", "path": str(source)}
    if field == "units":
        record.update(language="c", standard="c11")
    payload[field] = [record]
    paths["plan"].write_text(json.dumps(payload, separators=(",", ":"), sort_keys=True) + "\n")
    # Establish that this exact plan is otherwise valid before substituting it.
    with NativePlanReader().generation(paths["plan"], paths["primary"]):
        pass
    record["path"] = str(alias)
    paths["plan"].write_text(json.dumps(payload, separators=(",", ":"), sort_keys=True) + "\n")

    def never_run(*args, **kwargs):
        pytest.fail("package symlink reached a native build tool")

    with pytest.raises(NativePlanError, match="real regular file"):
        NativePlanBuilder(runner=never_run).build(
            plan_path=paths["plan"], generated_c=paths["primary"], output=tmp_path / "program"
        )


@pytest.mark.parametrize("participant", ["primary", "secondary", "plan"])
def test_generated_alias_discovery_is_bounded_under_repeated_retargeting(
    tmp_path, aliased_generation, monkeypatch, participant
):
    paths = aliased_generation
    contents = paths[participant].read_bytes()
    read = ArtifactPublisher.read_directories
    attempts = 0

    @contextlib.contextmanager
    def change_after_acquisition(owner, directories):
        nonlocal attempts
        attempts += 1
        target = tmp_path / f"generation-{attempts}" / paths[participant].name
        target.parent.mkdir()
        target.write_bytes(contents)
        with read(owner, directories):
            paths[participant].unlink()
            paths[participant].symlink_to(target)
            yield

    monkeypatch.setattr(ArtifactPublisher, "read_directories", change_after_acquisition)
    with (
        pytest.raises(NativePlanError, match="keeps changing"),
        NativePlanReader().generation(paths["plan"], paths["primary"]),
    ):
        pytest.fail("unstable alias generation was accepted")
    assert attempts == 8
    # Exhausting discovery releases every lock and permits a later stable read.
    monkeypatch.setattr(ArtifactPublisher, "read_directories", read)
    with NativePlanReader().generation(paths["plan"], paths["primary"]):
        pass


def _publish_secondary(destination, ready, done):
    staged = destination.with_name("new-secondary.c")
    staged.write_text("int answer(void) { return 42; }\n")
    lock = PublicationLock._lock_descriptor

    def locking(owner):
        ready.set()
        return lock(owner)

    PublicationLock._lock_descriptor = locking
    try:
        ArtifactPublisher().publish("secondary", [PublishedArtifact(staged, destination)])
        done.set()
    finally:
        PublicationLock._lock_descriptor = lock


@pytest.mark.parametrize("fail_build", [False, True])
def test_secondary_only_publisher_waits_for_reader_and_failed_build_releases_it(tmp_path, fail_build):
    publish_native_generation(tmp_path, 41)
    context = multiprocessing.get_context("spawn")
    ready, done = context.Event(), context.Event()
    writer = context.Process(target=_publish_secondary, args=(tmp_path / "secondary/part.c", ready, done))
    started = False

    def run(command, **kwargs):
        nonlocal started
        if not started:
            started = True
            writer.start()
            assert ready.wait(15)
        assert not done.wait(0.1), "secondary input was unprotected"
        if fail_build:
            raise NativePlanError("injected compile failure")
        return subprocess.run(command, **kwargs)

    output = tmp_path / "program"
    output.write_bytes(b"old executable")
    try:
        expected = (
            pytest.raises(NativePlanError, match="injected compile failure") if fail_build else contextlib.nullcontext()
        )
        with expected:
            NativePlanBuilder(runner=run).build(
                plan_path=tmp_path / "plan/plan.json", generated_c=tmp_path / "primary/main.c", output=output, jobs=1
            )
        assert done.wait(15)
        writer.join(10)
        assert writer.exitcode == 0
        if fail_build:
            assert output.read_bytes() == b"old executable"
        else:
            assert subprocess.run([str(output)], timeout=15).returncode == 0
    finally:
        if started:
            if writer.is_alive():
                writer.terminate()
            writer.join(10)


@pytest.mark.parametrize("destination", ["output", "report"])
@pytest.mark.parametrize("name", [".btrc-publications.lock", ".example.publish.journal", ".example.publish.previous-0"])
def test_native_outputs_cannot_replace_publication_control_files(tmp_path, destination, name):
    primary = tmp_path / "main.c"
    plan = tmp_path / "plan.json"
    primary.write_text("int main(void) { return 0; }\n")
    plan.write_text(NativeLinkPlan.empty(PackageTarget.parse(None)).canonical_json())

    def never_run(*args, **kwargs):
        pytest.fail("publication control output reached a build tool")

    options = {"output": tmp_path / "program", "report_path": None}
    options["output" if destination == "output" else "report_path"] = tmp_path / name
    with pytest.raises(NativePlanError, match="publication control"):
        NativePlanBuilder(runner=never_run).build(plan_path=plan, generated_c=primary, **options)


def _native_plan_import_closure() -> set[str]:
    """Every repository file that importing and running src.runtime.link_plan.native_plan executes.

    Function-level imports count: the adapter imports the header reader's owner
    only while it keys cached objects. Package initializers count because
    importing a module runs each enclosing one. ``if TYPE_CHECKING:`` bodies
    never run, so they do not.
    """

    def module_file(module: str) -> Path | None:
        base = REPO.joinpath(*module.split("."))
        for candidate in (base.with_name(f"{base.name}.py"), base / "__init__.py"):
            if candidate.is_file():
                return candidate
        return None

    def executed_imports(tree: ast.AST) -> Iterator[ast.Import | ast.ImportFrom]:
        pending: list[ast.AST] = [tree]
        while pending:
            node = pending.pop()
            if isinstance(node, ast.If) and (
                (isinstance(node.test, ast.Name) and node.test.id == "TYPE_CHECKING")
                or (isinstance(node.test, ast.Attribute) and node.test.attr == "TYPE_CHECKING")
            ):
                pending.extend(node.orelse)
                continue
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                yield node
            pending.extend(ast.iter_child_nodes(node))

    closure: set[str] = set()
    visited: set[str] = set()
    pending = ["src.runtime.link_plan.native_plan"]
    while pending:
        module = pending.pop()
        if module in visited or module.split(".")[0] not in {"src", "tools"}:
            continue
        visited.add(module)
        parts = module.split(".")
        for depth in range(1, len(parts) + 1):
            executed = module_file(".".join(parts[:depth]))
            if executed is not None:
                closure.add(executed.relative_to(REPO).as_posix())
        source = module_file(module)
        if source is None:
            continue
        package = parts if source.name == "__init__.py" else parts[:-1]
        for node in executed_imports(ast.parse(source.read_text(), str(source))):
            if isinstance(node, ast.Import):
                pending.extend(alias.name for alias in node.names)
                continue
            anchor = package[: len(package) - node.level + 1] if node.level else []
            base = ".".join([*anchor, *([node.module] if node.module else [])])
            # ``from package import name`` imports name when it is a submodule.
            pending.extend([base, *(f"{base}.{alias.name}" for alias in node.names)])
    return closure


# The runtime objects RuntimeObjects builds, the GPU driver header directory, and
# the Windows overlay TargetToolchain force-includes: C assets the adapter reads, never imports.
NATIVE_PLAN_ASSET_PREFIXES = [
    "src/runtime/core/",
    "src/runtime/gpu/",
    "src/runtime/windows-win32/",
    "src/runtime/windows-posix/",
]


def _flake_native_plan_files(flake: str) -> set[str]:
    source = flake.split("nativePlanSource = sourceSubset", 1)[1].split("formatterSource", 1)[0]
    prefixes = re.search(r"prefixes = \[(.*?)\];", source, re.DOTALL)
    assert prefixes is not None
    # Exact modules only: a directory prefix would ship modules the adapter
    # never imports, so the prefixes allowed hold C assets only: the runtime
    # objects RuntimeObjects builds and the header-only Windows overlay.
    assert re.findall(r'"([^"\n]+)"', prefixes.group(1)) == NATIVE_PLAN_ASSET_PREFIXES
    listed = re.search(r"files = \[(.*?)\];", source, re.DOTALL)
    assert listed is not None
    files = set(re.findall(r'"([^"\n]+)"', listed.group(1)))
    for prefix in NATIVE_PLAN_ASSET_PREFIXES:
        shipped = [path for path in (REPO / prefix).rglob("*") if path.is_file()]
        assert shipped and not [path for path in shipped if path.suffix == ".py"], prefix
        files.update(path.relative_to(REPO).as_posix() for path in shipped)
    return files


def _flake_native_plan_modules(flake: str) -> set[str]:
    return {
        path
        for path in _flake_native_plan_files(flake)
        if not any(path.startswith(prefix) for prefix in NATIVE_PLAN_ASSET_PREFIXES)
    }


def test_runtime_object_rows_match_the_validated_manifest():
    """The adapter reads `[[external_objects]]` without the code generator;
    its rows must be exactly the ones `RuntimeManifest` validates."""
    from src.compiler.codegen.runtime import RuntimeManifest

    expected = RuntimeManifest.load(RuntimeObjects.DIRECTORY / "manifest.toml").external_objects
    rows = RuntimeObjects.rows()
    assert rows and len(rows) == len(expected)
    for row, spec in zip(rows, expected, strict=True):
        assert (row.source, row.helpers, row.dependencies) == (spec.source, spec.helpers, spec.dependencies)
        for operating_system in ("linux", "macos", "windows", "ios", "android"):
            assert row.libraries_for(operating_system) == spec.libraries_for(operating_system)
        assert RuntimeObjects.source_path(row.source).is_file()


def test_gpu_driver_header_directory_joins_only_units_that_include_it():
    """Generated C names the GPU driver ABI by its bare name (gpu-native.md, 4.3); other units build as before."""
    header = RuntimeObjects.GPU_DIRECTORY / RuntimeObjects.GPU_HEADER
    assert header.is_file()
    unit = '#include "btrc_gpu_driver.h"\nconst int value = 1;\n'
    assert RuntimeObjects.gpu_include_directories(["int main(void) { return 0; }", unit]) == (
        RuntimeObjects.GPU_DIRECTORY,
    )
    assert RuntimeObjects.gpu_include_directories(["int main(void) { return 0; }"]) == ()
    assert RuntimeObjects.gpu_include_directories(["/* btrc_gpu_driver.h */"]) == ()


def test_runtime_object_dependencies_link_once_and_track_cached_sources(tmp_path, monkeypatch):
    """The consumer mentions only the root; two hidden dependencies must link.

    A cycle and a shared dependency retain each object once. An unrelated
    object deliberately cannot compile, and changing a leaf invalidates only
    that cached object. No compiler or generated catalog is needed here.
    """
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    entries = []
    for name, dependencies in (
        ("leaf", ["root.c"]),
        ("middle", ["leaf.c"]),
        ("unused", []),
        ("root", ["middle.c", "leaf.c"]),
    ):
        entries.append(
            f'[[helpers]]\nname = "{name}"\nasset = "{name}.h"\n'
            f'[[external_objects]]\nsource = "{name}.c"\ndeclarations = "{name}.h"\n'
            f"dependencies = {json.dumps(dependencies)}\n"
            'libraries = [{ os = ["windows"], names = ["kernel32"] }]\n'
        )
    (runtime / "manifest.toml").write_text("\n".join(entries))
    (runtime / "leaf.c").write_text("int leaf(void) { return 21; }\n")
    (runtime / "middle.c").write_text("int leaf(void); int middle(void) { return leaf() * 2; }\n")
    (runtime / "root.c").write_text("int middle(void); int root(void) { return middle(); }\n")
    (runtime / "unused.c").write_text('#error "unselected object compiled"\n')
    monkeypatch.setattr(RuntimeObjects, "DIRECTORY", runtime)
    monkeypatch.setattr(RuntimeObjects, "_ROWS", None)
    assert RuntimeObjects.selected(['/* root */ const char *text = "root";']) == ()
    selected = RuntimeObjects.selected(["int root(void);"])
    assert [row.source for row in selected] == ["leaf.c", "middle.c", "root.c"]
    assert RuntimeObjects.library_flags(selected, "windows") == ["-lkernel32"]
    source = tmp_path / "main.c"
    source.write_text('#include <stdio.h>\nint root(void); int main(void) { printf("%d\\n", root()); return 0; }\n')
    plan = tmp_path / "program.link.json"
    plan.write_text(NativeLinkPlan.empty(PackageTarget.parse(None)).canonical_json())
    output = tmp_path / "program"
    for iteration, expected, counts in ((0, "42", (4, 0)), (1, "42", (0, 4)), (2, "44", (1, 3))):
        if iteration == 2:
            (runtime / "leaf.c").write_text("int leaf(void) { return 22; }\n")
        report = NativePlanBuilder().build(
            plan_path=plan, generated_c=source, output=output, object_cache=tmp_path / "objects"
        )
        result = subprocess.run([str(output)], capture_output=True, text=True, check=True, timeout=RUN_TIMEOUT)
        assert result.stdout.strip() == expected
        recorded = report.as_dict()
        assert (recorded["compiled_units"], recorded["reused_units"]) == counts


def test_standalone_native_plan_distribution_reuses_cached_objects(tmp_path):
    """The packaged closure alone keys, builds and then reuses a cached object."""
    distribution = tmp_path / "distribution"
    for relative in _flake_native_plan_files((REPO / "flake.nix").read_text()):
        target = distribution / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / relative, target)
    work = tmp_path / "work"
    work.mkdir()
    primary = work / "main.c"
    plan = work / "plan.json"
    primary.write_text("int main(void) { return 0; }\n")
    plan.write_text(NativeLinkPlan.empty(PackageTarget.parse(None)).canonical_json())
    output = work / "program"
    reports = []
    for run in (1, 2):
        report = work / f"report-{run}.json"
        # -P and a working directory outside the checkout: every import must
        # resolve from the distribution, as it does from the Nix store.
        completed = subprocess.run(
            [
                sys.executable,
                "-P",
                "-m",
                "src.runtime.link_plan.native_plan",
                "--plan",
                str(plan),
                "--generated-c",
                str(primary),
                "--output",
                str(output),
                "--object-cache",
                str(work / "objects"),
                "--report-json",
                str(report),
            ],
            cwd=work,
            env={**os.environ, "PYTHONPATH": str(distribution)},
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert completed.returncode == 0, completed.stderr
        assert subprocess.run([str(output)], timeout=15).returncode == 0
        reports.append(json.loads(report.read_text()))
    assert [(report["compiled_units"], report["reused_units"]) for report in reports] == [(1, 0), (0, 1)]


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="requires POSIX FIFO")
def test_native_plan_fifo_rejects_without_blocking(tmp_path):
    plan = tmp_path / "plan.json"
    os.mkfifo(plan)
    primary = tmp_path / "main.c"
    primary.write_text("int main(void) { return 0; }\n")
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "src.runtime.link_plan.native_plan",
            "--plan",
            str(plan),
            "--generated-c",
            str(primary),
            "--output",
            str(tmp_path / "program"),
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert completed.returncode == 1
    assert "regular file" in completed.stderr


@pytest.mark.parametrize("adapter", [False, True])
def test_secondary_inventory_builds_from_another_working_directory(tmp_path, monkeypatch, adapter):
    primary = tmp_path / "main.c"
    function = "bridge" if adapter else "answer"
    primary.write_text(f"int {function}(void); int main(void) {{ return {function}() == 42 ? 0 : 1; }}\n")
    directory = tmp_path / "secondary units"
    directory.mkdir()
    secondary = directory / "part.c"
    secondary.write_text("int answer(void) { return 42; }\n")
    payload = (
        generated_plan("int answer(void); int bridge(void) { return answer(); }\n")
        if adapter
        else NativeLinkPlan.empty(PackageTarget.parse(None)).as_dict()
    )
    payload["emitted-units"] = [str(secondary)]
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps(payload, separators=(",", ":"), sort_keys=True) + "\n")
    monkeypatch.chdir(directory)
    output = tmp_path / "program"
    report = NativePlanBuilder().build(plan_path=plan, generated_c=primary, output=output)
    assert report.emitted_units == 2
    assert report.adapter_units == int(adapter)
    assert subprocess.run([str(output)], timeout=15).returncode == 0


@pytest.mark.parametrize(
    "damage",
    [
        "integer",
        "bool",
        "empty",
        "relative",
        "nul",
        "object",
        "duplicate",
        "hardlink",
        "symlink-duplicate",
        "symlink-dangling",
        "symlink-loop",
        "directory",
        "missing",
        "primary",
    ],
)
def test_invalid_secondary_inventory_never_invokes_tools(tmp_path, damage):
    primary = tmp_path / "main.c"
    primary.write_text("int main(void) { return 0; }\n")
    secondary = tmp_path / "part.c"
    secondary.write_text("int answer(void) { return 42; }\n")
    records = [str(secondary)]
    if damage in {"integer", "bool", "empty", "relative", "nul", "object"}:
        records = {
            "integer": 1,
            "bool": True,
            "empty": [],
            "relative": ["part.c"],
            "nul": ["bad\0path"],
            "object": [{}],
        }[damage]
    elif damage == "duplicate":
        records *= 2
    elif damage == "hardlink":
        alias = tmp_path / "alias.c"
        os.link(secondary, alias)
        records.append(str(alias))
    elif damage.startswith("symlink-"):
        alias = tmp_path / "alias.c"
        alias.symlink_to(alias if damage == "symlink-loop" else secondary)
        if damage == "symlink-duplicate":
            records.append(str(alias))
        else:
            records = [str(alias)]
            if damage == "symlink-dangling":
                secondary.unlink()
    elif damage == "directory":
        records = [str(tmp_path)]
    elif damage == "missing":
        secondary.unlink()
    elif damage == "primary":
        records = [str(primary)]
    payload = NativeLinkPlan.empty(PackageTarget.parse(None)).as_dict()
    payload["emitted-units"] = records
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps(payload, separators=(",", ":"), sort_keys=True) + "\n")

    def never_run(*args, **kwargs):
        pytest.fail("invalid secondary inventory reached a build tool")

    with pytest.raises(NativePlanError):
        NativePlanBuilder(runner=never_run).build(plan_path=plan, generated_c=primary, output=tmp_path / "program")


@pytest.mark.parametrize(
    "corruption",
    ["empty", "duplicate", "name", "language", "standard", "memory", "source", "flags", "linker", "schema"],
)
def test_generated_unit_invalid_plan_never_invokes_compiler(tmp_path, corruption):
    payload = generated_plan()
    unit = payload["generated-units"][0]
    if corruption == "empty":
        payload["generated-units"] = []
    elif corruption == "duplicate":
        payload["generated-units"].append(dict(unit))
    elif corruption == "name":
        unit["name"] = "../Escape"
    elif corruption == "language":
        unit["language"] = "c -include injected.h"
    elif corruption == "standard":
        unit["standard"] = "c89"
    elif corruption == "memory":
        unit["memory-management"] = "arc"
    elif corruption == "source":
        unit["source"] = "bad\0source"
    elif corruption == "flags":
        unit["flags"] = ["-include", "injected.h"]
    elif corruption == "linker":
        payload["linker-language"] = "c++"
    else:
        payload["schema"] = 1
    plan = tmp_path / "Program.link.json"
    plan.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n")

    def never_run(*args, **kwargs):
        pytest.fail("invalid generated plan reached a build tool")

    with pytest.raises(NativePlanError):
        NativePlanBuilder(runner=never_run).build(
            plan_path=plan, generated_c=tmp_path / "absent.c", output=tmp_path / "absent"
        )


@pytest.mark.parametrize(
    "language,standard,memory,source",
    [
        ("c", "c11", "manual", "int answer(void) { return 42; }\n"),
        (
            "c++",
            "c++17",
            "raii",
            '#include <string>\nextern "C" int answer(void) { try { throw std::string("forty two"); } catch (const std::string& text) { return text.size() == 9 ? 42 : 0; } }\n',
        ),
    ],
)
def test_generated_unit_build_isolated_from_source_tree(tmp_path, language, standard, memory, source):
    payload = generated_plan(source, language, standard, memory)
    plan = tmp_path / "Program.link.json"
    plan.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n")
    caller = tmp_path / "Caller.c"
    caller.write_text("int answer(void); int main(void) { return answer() == 42 ? 0 : 1; }\n")
    output = tmp_path / "Program"
    NativePlanBuilder().build(plan_path=plan, generated_c=caller, output=output)
    run = subprocess.run([str(output)], capture_output=True, text=True, timeout=15)
    assert run.returncode == 0, run.stderr
    locks = list(tmp_path.glob(".native-*.publish.lock"))
    assert len(locks) == 1
    assert {path.name for path in tmp_path.iterdir() if path not in locks} == {
        "Program.link.json",
        "Caller.c",
        "Program",
        ".btrc-publications.lock",
    }


def test_failed_generated_unit_preserves_output_and_removes_temporary_files(tmp_path):
    payload = generated_plan('#error "generated adapter failure"\n')
    plan = tmp_path / "Program.link.json"
    plan.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n")
    caller = tmp_path / "Caller.c"
    caller.write_text("int main(void) { return 0; }\n")
    output = tmp_path / "Program"
    output.write_bytes(b"previous output")
    with pytest.raises(NativePlanError, match="generated adapter failure"):
        NativePlanBuilder().build(plan_path=plan, generated_c=caller, output=output)
    assert output.read_bytes() == b"previous output"
    assert set(path.name for path in tmp_path.iterdir()) == {
        "Program.link.json",
        "Caller.c",
        "Program",
        ".btrc-publications.lock",
    }


def _emit_plan(root: Path, generated: Path, plan: Path, target: str = HOST_LABEL) -> None:
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            "--no-stdlib",
            "--no-cache",
            "--target",
            target,
            "--emit-link-plan",
            str(plan),
            str(root / "src/Main.btrc"),
            "-o",
            str(generated),
        ],
        cwd=REPO,
        env=cross_target_environment(generated.parent, target),
        capture_output=True,
        text=True,
        timeout=TRANSPILE_TIMEOUT,
    )
    assert completed.returncode == 0, completed.stderr


@pytest.mark.parametrize("optimization", [None, 0, 1, 2, 3])
def test_builder_compiles_only_plan_units_and_runs(tmp_path: Path, optimization: int | None) -> None:
    project = tmp_path / "project"
    shutil.copytree(EXAMPLE, project, ignore=shutil.ignore_patterns(".btrc-cache", "build"))
    poison = project / "packages/middle/native/not-declared.c"
    poison.write_text('#error "a native-plan consumer must not scan source directories"\n')
    generated = tmp_path / "program.c"
    plan = tmp_path / "program.link.json"
    output = tmp_path / "program"
    _emit_plan(project, generated, plan)

    commands: list[list[str]] = []

    def run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        commands.append(command)
        return subprocess.run(command, **kwargs)

    options = {} if optimization is None else {"optimization": optimization}
    NativePlanBuilder(runner=run).build(plan_path=plan, generated_c=generated, output=output, **options)

    compiles = [command for command in commands if "-c" in command]
    assert len(compiles) == 1 + len(json.loads(plan.read_text())["units"])
    for command in compiles:
        assert [flag for flag in command if flag.startswith("-O")] == [
            f"-O{2 if optimization is None else optimization}"
        ]
        assert "-Werror" in command

    completed = subprocess.run([str(output)], capture_output=True, check=True, text=True, timeout=RUN_TIMEOUT)
    assert completed.stdout == "PASS: native package graph\n"
    assert poison.is_file()


@pytest.mark.parametrize("optimization", [-1, 4, True, 2.0, "2 -ffast-math"])
def test_builder_rejects_invalid_optimization_before_build(tmp_path: Path, optimization: object) -> None:
    with pytest.raises(NativePlanError, match="optimization must be an integer from 0 through 3"):
        NativePlanBuilder().build(
            plan_path=tmp_path / "absent.link.json",
            generated_c=tmp_path / "absent.c",
            output=tmp_path / "must-not-exist",
            optimization=optimization,
        )
    assert not (tmp_path / "must-not-exist").exists()


def test_cli_rejects_free_form_optimization(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as failure:
        main(
            [
                "--plan",
                str(tmp_path / "absent.link.json"),
                "--generated-c",
                str(tmp_path / "absent.c"),
                "--output",
                str(tmp_path / "must-not-exist"),
                "--optimization",
                "2 -ffast-math",
            ]
        )
    assert failure.value.code == 2


def test_builder_rejects_non_schema_flags_before_build(tmp_path: Path) -> None:
    project = tmp_path / "project"
    shutil.copytree(EXAMPLE, project, ignore=shutil.ignore_patterns(".btrc-cache", "build"))
    generated = tmp_path / "program.c"
    plan = tmp_path / "program.link.json"
    _emit_plan(project, generated, plan)
    payload = json.loads(plan.read_text())
    payload["cflags"] = ["-include", "/tmp/injected.h"]
    plan.write_text(
        json.dumps(payload, allow_nan=False, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n"
    )

    with pytest.raises(NativePlanError, match="must contain exactly"):
        NativePlanBuilder().build(
            plan_path=plan,
            generated_c=generated,
            output=tmp_path / "must-not-exist",
        )

    assert not (tmp_path / "must-not-exist").exists()


def test_reader_compares_real_paths_for_package_containment(tmp_path: Path) -> None:
    project = tmp_path / "project"
    shutil.copytree(EXAMPLE, project, ignore=shutil.ignore_patterns(".btrc-cache", "build"))
    generated = tmp_path / "program.c"
    plan = tmp_path / "program.link.json"
    _emit_plan(project, generated, plan)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "escaped.c").write_text("int escaped(void) { return 0; }\n")
    escape = project / "packages/leaf/native/escape"
    try:
        escape.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlink containment proof is unavailable on this host")
    payload = json.loads(plan.read_text())
    payload["units"].append(
        {
            "language": "c",
            "package": "leaf",
            "path": str(escape / "escaped.c"),
            "standard": "c11",
        }
    )
    payload["units"].sort(key=lambda unit: (unit["package"], unit["path"], unit["language"]))
    plan.write_text(
        json.dumps(payload, allow_nan=False, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n"
    )

    with pytest.raises(NativePlanError, match="escapes package root"):
        NativePlanReader().read(plan)


def test_reader_rejects_frameworks_for_non_apple_target(tmp_path: Path) -> None:
    project = tmp_path / "project"
    shutil.copytree(EXAMPLE, project, ignore=shutil.ignore_patterns(".btrc-cache", "build"))
    generated = tmp_path / "program.c"
    plan = tmp_path / "program.link.json"
    _emit_plan(project, generated, plan, "linux-x64")
    payload = json.loads(plan.read_text())
    payload["frameworks"] = [{"name": "Cocoa", "package": "middle"}]
    plan.write_text(
        json.dumps(payload, allow_nan=False, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n"
    )

    with pytest.raises(NativePlanError, match="frameworks require a macos or ios target, not linux-x86_64"):
        NativePlanReader().read(plan)


def test_example_makefile_realizes_the_canonical_plan(tmp_path: Path) -> None:
    toolchain = default_toolchain()
    make = shutil.which("make")
    if toolchain is None or make is None:
        pytest.skip("native Make proof needs make, C, and C++ compilers")
    environment = cross_target_environment(tmp_path, HOST_LABEL, {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    try:
        completed = subprocess.run(
            [
                make,
                "-C",
                str(EXAMPLE),
                "clean",
                "run",
                f"TARGET={HOST_LABEL}",
                f"PYTHON={sys.executable}",
                f"CC={toolchain[0]}",
                f"CXX={toolchain[1]}",
            ],
            cwd=REPO,
            capture_output=True,
            text=True,
            env=environment,
            timeout=TRANSPILE_TIMEOUT,
        )
        assert completed.returncode == 0, completed.stderr
        assert "PASS: native package graph" in completed.stdout
        plan = EXAMPLE / "build/native-package.link.json"
        assert plan.is_file()
        assert json.loads(plan.read_text())["units"][1]["language"] == "c++"
    finally:
        shutil.rmtree(EXAMPLE / "build", ignore_errors=True)


def test_adapter_has_no_shell_or_source_discovery_surface() -> None:
    source = (REPO / "src/runtime/link_plan/native_plan.py").read_text()

    assert "shell=False" in source
    assert ".glob(" not in source
    assert ".rglob(" not in source
    assert "os.walk(" not in source
    marker = "ROOT_FIELDS = frozenset("
    start = source.index(marker)
    end = source.index("LEGACY_ROOT_FIELDS", start)
    assert '"cflags"' not in source[start:end]


def test_flake_installs_adapter_and_runs_native_plan_check() -> None:
    flake = (REPO / "flake.nix").read_text()

    assert 'name = "btrc-native-plan";' in flake
    closure = _native_plan_import_closure()
    # The lazily imported header reader owner is what the package once lacked.
    assert "src/compiler/python/frontend/native_imports.py" in closure
    assert _flake_native_plan_modules(flake) == closure
    # The devcontainer evaluates this flake from a copied subset of the tree.
    copied = [
        source
        for line in (REPO / "nix" / "containerfile.nix").read_text().splitlines()
        if line.strip().startswith("COPY ")
        for source in line.split()[2:-1]
    ]
    assert not [
        file
        for file in closure
        if not any(file == source or (source.endswith("/") and file.startswith(source)) for source in copied)
    ]
    launcher = flake.split("nativePlan = pkgs.writeShellApplication", 1)[1].split("nativeHeaderReader", 1)[0]
    assert 'export PYTHONPATH="${nativePlanSource}"' in launcher
    assert "python3 -P -m src.runtime.link_plan.native_plan" in launcher
    assert "btrc = pkgs.symlinkJoin" in flake
    assert "native-package-plan = pkgs.runCommand" in flake
    assert "NATIVE_PLAN=${self.packages.${system}.btrc-native-plan}/bin/btrc-native-plan" in flake
    check = flake.split("native-package-plan = pkgs.runCommand", 1)[1]
    # The sandbox HOME is read-only, and both compilers publish through state.
    assert 'export BTRC_STATE_DIR="$TMPDIR/btrc-state"' in check
    assert "--object-cache build/objects" in check
    assert "for run in 1 2; do" in check
    assert "jq -e '.compiled_units == 0 and .reused_units == (.units | length)'" in check


def test_object_cache_skips_unchanged_compiles(tmp_path: Path) -> None:
    project = tmp_path / "project"
    shutil.copytree(EXAMPLE, project, ignore=shutil.ignore_patterns(".btrc-cache", "build"))
    generated = tmp_path / "program.c"
    plan = tmp_path / "program.link.json"
    output = tmp_path / "program"
    cache = tmp_path / "objects"
    _emit_plan(project, generated, plan)

    commands: list[list[str]] = []

    def run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        commands.append(command)
        return subprocess.run(command, **kwargs)

    builder = NativePlanBuilder(runner=run)
    builder.build(plan_path=plan, generated_c=generated, output=output, object_cache=cache)
    first = [command for command in commands if "-c" in command]
    assert len(first) == 1 + len(json.loads(plan.read_text())["units"])
    assert len(list(cache.glob("*.o"))) == len(first)

    commands.clear()
    output.unlink()
    builder.build(plan_path=plan, generated_c=generated, output=output, object_cache=cache)
    assert [command for command in commands if "-c" in command] == []
    assert (
        subprocess.run([str(output)], capture_output=True, check=True, text=True, timeout=RUN_TIMEOUT).stdout
        == "PASS: native package graph\n"
    )

    generated.write_text(generated.read_text().replace("PASS: native package graph", "PASS: edited"))
    commands.clear()
    builder.build(plan_path=plan, generated_c=generated, output=output, object_cache=cache, optimization=0)
    recompiled = [command for command in commands if "-c" in command]
    assert len(recompiled) == 1 + len(json.loads(plan.read_text())["units"]), "new flags miss for every source"
    commands.clear()
    builder.build(plan_path=plan, generated_c=generated, output=output, object_cache=cache)
    assert [command[command.index("-c") + 1] for command in commands if "-c" in command] == [str(generated)]
    assert (
        subprocess.run([str(output)], capture_output=True, check=True, text=True, timeout=RUN_TIMEOUT).stdout
        == "PASS: edited\n"
    )


def test_object_cache_reports_the_receipt_path_it_took(tmp_path: Path) -> None:
    """Off Darwin the object cache stands on its dependency scan and every build relinks."""
    project = tmp_path / "project"
    shutil.copytree(EXAMPLE, project, ignore=shutil.ignore_patterns(".btrc-cache", "build"))
    generated = tmp_path / "program.c"
    plan = tmp_path / "program.link.json"
    output = tmp_path / "program"
    _emit_plan(project, generated, plan)
    options = {"plan_path": plan, "generated_c": generated, "output": output, "object_cache": tmp_path / "objects"}
    cold = NativePlanBuilder().build(**options)
    warm = NativePlanBuilder().build(**options)
    assert warm.as_dict()["compiled_units"] == 0 and warm.as_dict()["reused_units"] == len(warm.units)
    if sys.platform == "darwin":
        assert cold.preprocessing_provider != "none"
    else:
        for report in (cold, warm):
            assert report.preprocessing_provider == "dependency-scan: host has no receipt provider"
            assert report.link_cache_status == "host-unsupported" and report.links == 1
        # The cold build names each object by the files its compile reported;
        # the warm one names every object from its direct record.
        assert {unit.preprocessing_status for unit in cold.units} == {"observed"}
        assert {unit.preprocessing_status for unit in warm.units} == {"direct-hit"}
    assert NativePlanBuilder().build(plan_path=plan, generated_c=generated, output=output).preprocessing_provider == (
        "none"
    )


@pytest.mark.parametrize(
    ("system", "runner", "drivers", "environment", "reason"),
    [
        ("linux", subprocess.run, ("/nix/store/x/bin/clang",), {}, "host has no receipt provider"),
        ("darwin", subprocess.check_output, ("/nix/store/x/bin/clang",), {}, "injected runner"),
        ("darwin", subprocess.run, ("/usr/bin/clang",), {}, "drivers outside the store"),
        ("darwin", subprocess.run, (), {}, "drivers outside the store"),
        (
            "darwin",
            subprocess.run,
            ("/nix/store/x/bin/clang",),
            {"BTRC_NATIVE_PREPROCESS_RECEIPTS": "0"},
            "BTRC_NATIVE_PREPROCESS_RECEIPTS=0",
        ),
        ("darwin", subprocess.run, ("/nix/store/x/bin/clang",), {}, None),
    ],
)
def test_preprocessing_receipts_name_why_a_build_cannot_use_them(
    monkeypatch, system, runner, drivers, environment, reason
):
    from src.runtime.link_plan.native_plan import _PreprocessingReceipts

    monkeypatch.delenv("BTRC_NATIVE_PREPROCESS_RECEIPTS", raising=False)
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    found = _PreprocessingReceipts.unavailable(drivers, runner, system)
    assert found == (None if reason is None else f"dependency-scan: {reason}")


@pytest.fixture
def cached_program(tmp_path):
    """Exercise the real build adapter and executable, retaining every tool invocation."""
    plan = tmp_path / "program.link.json"
    plan.write_text(NativeLinkPlan(PackageTarget.parse(None)).canonical_json())
    source = tmp_path / "program.c"
    output = tmp_path / "program"
    commands = []

    def run(command, **kwargs):
        commands.append(command)
        return subprocess.run(command, **kwargs)

    def build(**options):
        commands.clear()
        NativePlanBuilder(runner=run).build(
            plan_path=plan,
            generated_c=options.pop("generated_c", source),
            output=output,
            object_cache=tmp_path / "objects",
            **options,
        )
        return subprocess.run([str(output)], capture_output=True, text=True, check=True, timeout=RUN_TIMEOUT).stdout

    return source, output, commands, build


def test_object_cache_tracks_transitive_headers_and_removal(cached_program):
    source, output, commands, build = cached_program
    header = source.parent / "value.h"
    nested = source.parent / "nested.h"
    source.write_text('#include <stdio.h>\n#include "value.h"\nint main(void) { printf("%d\\n", VALUE); }\n')
    header.write_text('#include "nested.h"\n')
    nested.write_text("#define VALUE 41\n")
    assert build() == "41\n"
    assert build() == "41\n"
    assert not any("-c" in command for command in commands)
    original_times = nested.stat()
    nested.write_text("#define VALUE 42\n")
    os.utime(nested, ns=(original_times.st_atime_ns, original_times.st_mtime_ns))
    assert build() == "42\n", "same-size, same-mtime transitive header edit must invalidate"
    assert sum("-c" in command for command in commands) == 1
    previous = output.read_bytes()
    nested.unlink()
    with pytest.raises(NativePlanError, match=r"nested\.h"):
        build()
    assert output.read_bytes() == previous


def test_object_cache_rescans_include_resolution(cached_program, monkeypatch):
    source, _, commands, build = cached_program
    early, late = source.parent / "early", source.parent / "late"
    early.mkdir()
    late.mkdir()
    monkeypatch.setenv("CPATH", os.pathsep.join(map(str, (early, late))))
    source.write_text('#include <stdio.h>\n#include <choice.h>\nint main(void) { printf("%d\\n", VALUE); }\n')
    (late / "choice.h").write_text("#define VALUE 1\n")
    assert build() == "1\n"
    (early / "choice.h").write_text("#define VALUE 2\n")
    assert build() == "2\n", "a new earlier include did not exist in the old dependency list"
    assert sum("-c" in command for command in commands) == 1
    monkeypatch.setenv("CPATH", str(late))
    assert build() == "1\n"


def test_object_cache_preserves_observable_source_path(cached_program):
    source, _, commands, build = cached_program
    source.write_text("#include <stdio.h>\nint main(void) { puts(__FILE__); }\n")
    assert build().strip() == str(source)
    moved = source.parent / "moved.c"
    shutil.copyfile(source, moved)
    assert build(generated_c=moved).strip() == str(moved)
    assert sum("-c" in command for command in commands) == 1


@pytest.mark.parametrize("damage", ["object", "manifest"])
def test_object_cache_rebuilds_corrupt_entries(cached_program, damage):
    source, _, commands, build = cached_program
    source.write_text("int main(void) { return 0; }\n")
    build()
    suffix = ".o" if damage == "object" else ".json"
    records = list((source.parent / "objects").glob(f"*{suffix}"))
    assert len(records) == 1
    records[0].write_bytes(b"interrupted or corrupt cache entry")
    build()
    assert sum("-c" in command for command in commands) == 1


def test_object_cache_hashes_compiler_executable(cached_program):
    if os.name == "nt":
        pytest.skip("this compiler-wrapper fixture uses a POSIX shell")
    import shlex

    source, _, commands, build = cached_program
    source.write_text("int main(void) { return 0; }\n")
    wrapper = source.parent / "compiler"
    compiler = host_c_compiler()
    if compiler is None:
        pytest.skip("a native C compiler is unavailable")
    script = f'#!/bin/sh\nexec {shlex.join(compiler)} "$@"\n'
    wrapper.write_text(script)
    wrapper.chmod(0o755)
    build(cc=str(wrapper))
    build(cc=str(wrapper))
    assert not any("-c" in command for command in commands)
    wrapper.write_text(script + "# replacement with identical --version output\n")
    build(cc=str(wrapper))
    assert sum("-c" in command for command in commands) == 1


def test_object_cache_handles_make_escaped_header_paths(cached_program, monkeypatch):
    source, _, commands, build = cached_program
    headers = source.parent / "header space $ #"
    headers.mkdir()
    header = headers / "values.h"
    header.write_text("#define VALUE 10\n")
    monkeypatch.setenv("CPATH", str(headers))
    source.write_text('#include <stdio.h>\n#include <values.h>\nint main(void) { printf("%d\\n", VALUE); }\n')
    assert build() == "10\n"
    assert build() == "10\n"
    assert not any("-c" in command for command in commands), "escaped paths must permit validated hits"
    header.write_text("#define VALUE 20\n")
    assert build() == "20\n"


def test_object_cache_validates_system_headers(cached_program, monkeypatch):
    source, _, commands, build = cached_program
    header = source.parent / "system-value.h"
    header.write_text("#define VALUE 31\n")
    # C_INCLUDE_PATH is a system-header search path, unlike ordinary -I/CPATH.
    monkeypatch.setenv("C_INCLUDE_PATH", str(source.parent))
    source.write_text('#include <stdio.h>\n#include <system-value.h>\nint main(void) { printf("%d\\n", VALUE); }\n')
    assert build() == "31\n"
    header.write_text("#define VALUE 32\n")
    assert build() == "32\n"
    assert sum("-c" in command for command in commands) == 1


def test_object_cache_does_not_publish_inputs_changed_during_compile(tmp_path, monkeypatch):
    # The preprocessing path's own check; an observed compile that sees the
    # change takes this path (test_native_direct_records.py).
    monkeypatch.setenv("BTRC_NATIVE_OBSERVED_COMPILES", "0")
    plan = tmp_path / "program.link.json"
    plan.write_text(NativeLinkPlan(PackageTarget.parse(None)).canonical_json())
    source = tmp_path / "program.c"
    header = tmp_path / "value.h"
    source.write_text('#include <stdio.h>\n#include "value.h"\nint main(void) { printf("%d\\n", VALUE); }\n')
    header.write_text("#define VALUE 1\n")
    output = tmp_path / "program"
    cache = tmp_path / "objects"

    def run(command, **kwargs):
        completed = subprocess.run(command, **kwargs)
        if "-c" in command:
            header.write_text("#define VALUE 2\n")
        return completed

    NativePlanBuilder(runner=run).build(plan_path=plan, generated_c=source, output=output, object_cache=cache)
    assert not list(cache.glob("*.json")), "changed dependencies cannot publish the pre-compile key"
    NativePlanBuilder().build(plan_path=plan, generated_c=source, output=output, object_cache=cache)
    assert (
        subprocess.run([str(output)], capture_output=True, text=True, check=True, timeout=RUN_TIMEOUT).stdout == "2\n"
    )


def test_object_cache_publication_supports_concurrent_builds(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    plan = tmp_path / "program.link.json"
    plan.write_text(NativeLinkPlan(PackageTarget.parse(None)).canonical_json())
    source = tmp_path / "program.c"
    source.write_text("int main(void) { return 0; }\n")
    cache = tmp_path / "objects"

    def build(index):
        output = tmp_path / f"program-{index}"
        NativePlanBuilder().build(plan_path=plan, generated_c=source, output=output, object_cache=cache)
        subprocess.run([str(output)], check=True, timeout=RUN_TIMEOUT)

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(build, range(8)))
    assert len(list(cache.glob("*.o"))) == len(list(cache.glob("*.json"))) == 1
    assert not list(cache.glob(".*")), "completed scans and publications leave no temporary entries"


def test_object_cache_unavailable_directory_does_not_prevent_build(cached_program):
    source, _, commands, build = cached_program
    source.write_text("int main(void) { return 0; }\n")
    (source.parent / "objects").write_text("not a directory")
    build()
    assert sum("-c" in command for command in commands) == 1


@pytest.mark.parametrize("frontend", ["python", "selfhost"])
@pytest.mark.parametrize("aliased", [False, True])
def test_emitted_native_plan_cache_through_both_frontends(tmp_path, request, frontend, aliased):
    project = tmp_path / "project"
    shutil.copytree(EXAMPLE, project, ignore=shutil.ignore_patterns(".btrc-cache", "build"))
    generated = tmp_path / "program.c"
    plan = tmp_path / "program.link.json"
    output = tmp_path / "program"
    secondary = tmp_path / "secondary units"
    secondary.mkdir()
    prefix = secondary / "parts"
    aliases = (generated, plan, Path(f"{prefix}.unit-1.c")) if aliased else ()
    for index, alias in enumerate(aliases):
        directory = tmp_path / f"storage-{index}"
        directory.mkdir()
        target = directory / alias.name
        target.touch(mode=0o640)
        alias.symlink_to(target)
    driver = (
        [sys.executable, "-m", "src.compiler.python.main", "--no-cache"]
        if frontend == "python"
        else [str(request.getfixturevalue("immutable_btrcc"))]
    )
    emitted = subprocess.run(
        [
            *driver,
            "--no-stdlib",
            "--strict-imports",
            "--target",
            HOST_LABEL,
            "--emit-link-plan",
            str(plan),
            "--emit-units",
            str(prefix),
            str(project / "src/Main.btrc"),
            "-o",
            str(generated),
        ],
        cwd=REPO,
        env=cross_target_environment(tmp_path, HOST_LABEL, {**os.environ, "BTRC_UNIT_LINES": "1"}),
        capture_output=True,
        text=True,
        timeout=TRANSPILE_TIMEOUT,
    )
    assert emitted.returncode == 0, emitted.stderr
    assert all(alias.is_symlink() for alias in aliases)
    assert len(json.loads(plan.read_text())["emitted-units"]) >= 1
    commands = []

    def run(command, **kwargs):
        commands.append(command)
        return subprocess.run(command, **kwargs)

    builder = NativePlanBuilder(runner=run)
    cache = tmp_path / "objects"
    builder.build(plan_path=plan, generated_c=generated, output=output, object_cache=cache)
    commands.clear()
    builder.build(plan_path=plan, generated_c=generated, output=output, object_cache=cache)
    assert not any("-c" in command for command in commands)
    assert (
        subprocess.run([str(output)], check=True, capture_output=True, text=True, timeout=RUN_TIMEOUT).stdout
        == "PASS: native package graph\n"
    )


@pytest.mark.parametrize("kind", ["native", "adapter"])
@pytest.mark.parametrize("jobs", [1, 2])
@pytest.mark.parametrize("fail_native", [False, True])
def test_all_translation_units_share_bounded_workers(tmp_path, kind, jobs, fail_native):
    import threading

    source = tmp_path / "main.c"
    source.write_text("int answer(void); int main(void) { return answer() == 42 ? 0 : 1; }\n")
    adapter = 'extern "C" int answer(void) { return 42; }\n'
    if fail_native:
        adapter += "#error worker failure\n"
    if kind == "adapter":
        payload = generated_plan(adapter, "c++", "c++17", "raii")
    else:
        package = tmp_path / "package"
        package.mkdir()
        native = package / "answer.cpp"
        native.write_text(adapter)
        payload = NativeLinkPlan.empty(PackageTarget.parse(None)).as_dict()
        payload["packages"] = [{"dependencies": {}, "name": "Package", "root": str(package)}]
        payload["units"] = [{"package": "Package", "path": str(native), "language": "c++", "standard": "c++17"}]
        payload["linker-language"] = "c++"
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n")
    output = tmp_path / "program"
    output.write_bytes(b"previous executable")
    barrier = threading.Barrier(2)
    lock = threading.Lock()
    active = maximum = 0
    completed = []

    def run(command, **kwargs):
        nonlocal active, maximum
        if "-c" not in command:
            assert active == 0 and len(completed) == 2, "link began before every unit completed"
            return subprocess.run(command, **kwargs)
        with lock:
            active += 1
            maximum = max(maximum, active)
        try:
            if jobs == 2:
                barrier.wait(timeout=15)
            result = subprocess.run(command, **kwargs)
            with lock:
                completed.append(command)
            return result
        finally:
            with lock:
                active -= 1

    expected = pytest.raises(NativePlanError, match="worker failure") if fail_native else contextlib.nullcontext()
    with expected:
        report = NativePlanBuilder(runner=run).build(plan_path=plan, generated_c=source, output=output, jobs=jobs)
    assert maximum == jobs
    assert active == 0 and len(completed) == 2
    assert not list(tmp_path.glob(".btrc-native-*")), "worker inputs outlived the build"
    if fail_native:
        assert output.read_bytes() == b"previous executable"
        return
    assert report.as_dict()["compiled_units"] == 2
    assert report.units[0].source == str(source)
    assert "-std=c++17" in report.units[1].command
    subprocess.run([output], check=True, timeout=15)


def test_native_build_report_covers_generated_cpp_adapter_and_link(tmp_path):
    payload = generated_plan('extern "C" int answer(void) { return 42; }\n', "c++", "c++17", "raii")
    plan = tmp_path / "program.link.json"
    plan.write_text(json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n")
    source = tmp_path / "program.c"
    source.write_text("int answer(void); int main(void) { return answer() == 42 ? 0 : 1; }\n")
    output = tmp_path / "program"
    report_path = tmp_path / "report.json"
    assert (
        main(
            [
                "--plan",
                str(plan),
                "--generated-c",
                str(source),
                "--output",
                str(output),
                "--report-json",
                str(report_path),
                "--jobs",
                "2",
            ]
        )
        == 0
    )
    report = json.loads(report_path.read_text())
    assert report["emitted_units"] == report["adapter_units"] == report["links"] == 1
    assert report["compiled_units"] == 2 and report["reused_units"] == 0
    assert report["native_units"] == 0
    assert len(report["units"]) == 2
    assert "-fexceptions" in report["units"][1]["command"]
    # The CLI ran without --cxx, so the link uses the builder's default C++ driver.
    from src.runtime.link_plan.native_plan import TargetToolchain

    expected_cxx = TargetToolchain(_row(HOST_LABEL)).drivers["cxx"][0]
    assert Path(report["link_command"][0]).name == Path(expected_cxx).name
    assert report["wall_s"] >= report["link_s"] > 0
    subprocess.run([str(output)], check=True, timeout=RUN_TIMEOUT)


@pytest.mark.parametrize("target", ["program.c", "program.link.json", "program"])
def test_native_report_cannot_overwrite_build_inputs_or_output(tmp_path, target):
    plan = tmp_path / "program.link.json"
    plan.write_text(NativeLinkPlan(PackageTarget.parse(None)).canonical_json())
    source = tmp_path / "program.c"
    source.write_text("int main(void) { return 0; }\n")
    output = tmp_path / "program"
    output.write_bytes(b"previous executable")
    before = {path: path.read_bytes() for path in (plan, source, output)}
    assert (
        main(
            [
                "--plan",
                str(plan),
                "--generated-c",
                str(source),
                "--output",
                str(output),
                "--report-json",
                str(tmp_path / target),
            ]
        )
        == 1
    )
    assert all(path.read_bytes() == content for path, content in before.items())


@pytest.mark.parametrize("language", ["c", "c++"])
def test_generated_adapter_cache_keeps_real_source_path_and_relative_headers(tmp_path, language):
    header = tmp_path / "value.h"
    header.write_text("#define VALUE 41\n")
    linkage = 'extern "C" ' if language == "c++" else ""
    source_text = (
        '#include "../value.h"\n'
        + linkage
        + "int answer(void) { return VALUE; }\n"
        + linkage
        + "const char *origin(void) { return __FILE__; }\n"
    )
    payload = generated_plan(
        source_text, language, "c++17" if language == "c++" else "c11", "raii" if language == "c++" else "manual"
    )
    plan = tmp_path / "program.link.json"
    plan.write_text(json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n")
    source = tmp_path / "program.c"
    source.write_text(
        '#include <stdio.h>\nint answer(void); const char *origin(void); int main(void) { printf("%d %s\\n", answer(), origin()); }\n'
    )
    output = tmp_path / "program"
    options = dict(
        plan_path=plan, generated_c=source, output=output, object_cache=tmp_path / "objects", debug_info=True
    )
    cold = NativePlanBuilder().build(**options)
    adapter = Path(cold.units[-1].source)
    assert adapter.read_text() == source_text, "debugger-visible source must survive the build"
    assert (
        subprocess.run([output], capture_output=True, text=True, check=True, timeout=RUN_TIMEOUT).stdout
        == f"41 {adapter}\n"
    )
    warm = NativePlanBuilder().build(**options)
    assert warm.units[-1].source == str(adapter)
    assert warm.as_dict()["compiled_units"] == 0
    assert warm.as_dict()["reused_units"] == 2
    assert warm.adapter_source_status == "retained"
    header.write_text("#define VALUE 42\n")
    changed = NativePlanBuilder().build(**options)
    assert changed.as_dict()["compiled_units"] == 1
    assert (
        subprocess.run([output], capture_output=True, text=True, check=True, timeout=RUN_TIMEOUT).stdout
        == f"42 {adapter}\n"
    )


def test_generated_adapter_generations_do_not_replace_each_other(tmp_path):
    plan = tmp_path / "program.link.json"
    source = tmp_path / "program.c"
    source.write_text('#include <stdio.h>\nint answer(void); int main(void) { printf("%d\\n", answer()); }\n')
    output = tmp_path / "program"
    paths = []
    for answer, expected_compiles in [(41, 2), (42, 1), (41, 0)]:
        payload = generated_plan(f"int answer(void) {{ return {answer}; }}\n")
        plan.write_text(json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n")
        report = NativePlanBuilder().build(
            plan_path=plan, generated_c=source, output=output, object_cache=tmp_path / "objects"
        )
        assert report.as_dict()["compiled_units"] == expected_compiles
        assert (
            subprocess.run([output], capture_output=True, text=True, check=True, timeout=RUN_TIMEOUT).stdout
            == f"{answer}\n"
        )
        paths.append(Path(report.units[-1].source))
    assert paths[0] == paths[2] != paths[1]
    assert paths[0].read_text() == "int answer(void) { return 41; }\n"
    assert paths[1].read_text() == "int answer(void) { return 42; }\n"


@pytest.mark.parametrize("damage", ["source", "manifest", "missing", "extra", "symlink", "directory-symlink"])
def test_generated_adapter_corruption_falls_back_without_mutating_shared_generation(tmp_path, damage):
    plan = tmp_path / "program.link.json"
    plan.write_text(json.dumps(generated_plan(), sort_keys=True, separators=(",", ":")) + "\n")
    source = tmp_path / "program.c"
    source.write_text("int answer(void); int main(void) { return answer() == 42 ? 0 : 1; }\n")
    output = tmp_path / "program"
    options = dict(plan_path=plan, generated_c=source, output=output, object_cache=tmp_path / "objects")
    first = NativePlanBuilder().build(**options)
    adapter = Path(first.units[-1].source)
    directory = adapter.parent
    if damage == "source":
        adapter.write_text("int answer(void) { return 0; }\n")
    elif damage == "manifest":
        (directory / "manifest.json").write_text("{}\n")
    elif damage == "missing":
        adapter.unlink()
    elif damage == "extra":
        (directory / "unplanned.h").write_text("#error unexpected source neighbor\n")
    elif damage == "symlink":
        other = tmp_path / "foreign.c"
        other.write_text("int answer(void) { return 0; }\n")
        adapter.unlink()
        adapter.symlink_to(other)
    else:
        other = tmp_path / "foreign-directory"
        directory.rename(other)
        directory.symlink_to(other, target_is_directory=True)
    # Corrupt/foreign contents are never repaired in place or removed while a
    # concurrent reader might still have the generation open.
    before = {path.name: path.read_bytes() for path in directory.iterdir()}
    report = NativePlanBuilder().build(**options)
    assert report.adapter_source_status == "fallback"
    assert report.as_dict()["compiled_units"] == 1
    subprocess.run([output], check=True, timeout=RUN_TIMEOUT)
    assert before == {path.name: path.read_bytes() for path in directory.iterdir()}
    assert not Path(report.units[-1].source).exists()


def test_generated_adapter_publication_failure_preserves_normal_build(tmp_path, monkeypatch):
    plan = tmp_path / "program.link.json"
    plan.write_text(json.dumps(generated_plan(), sort_keys=True, separators=(",", ":")) + "\n")
    source = tmp_path / "program.c"
    source.write_text("int answer(void); int main(void) { return answer() == 42 ? 0 : 1; }\n")
    original = Path.rename

    def fail_source_publication(self, target):
        if Path(target).name.startswith(".btrc-adapters-"):
            raise OSError("injected publication failure")
        return original(self, target)

    monkeypatch.setattr(Path, "rename", fail_source_publication)
    output = tmp_path / "program"
    report = NativePlanBuilder().build(
        plan_path=plan, generated_c=source, output=output, object_cache=tmp_path / "objects"
    )
    assert report.adapter_source_status == "fallback"
    subprocess.run([output], check=True, timeout=RUN_TIMEOUT)
    assert {path.name for path in tmp_path.glob(".btrc-*")} == {".btrc-publications.lock"}


def test_generated_adapter_publication_supports_concurrent_builds(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    plan = tmp_path / "program.link.json"
    plan.write_text(json.dumps(generated_plan(), sort_keys=True, separators=(",", ":")) + "\n")
    source = tmp_path / "program.c"
    source.write_text("int answer(void); int main(void) { return answer() == 42 ? 0 : 1; }\n")
    cache = tmp_path / "objects"

    def build(index):
        output = tmp_path / f"program-{index}"
        report = NativePlanBuilder().build(plan_path=plan, generated_c=source, output=output, object_cache=cache)
        subprocess.run([output], check=True, timeout=RUN_TIMEOUT)
        return report

    with ThreadPoolExecutor(max_workers=4) as pool:
        reports = list(pool.map(build, range(8)))
    paths = {report.units[-1].source for report in reports}
    assert len(paths) == 1
    assert all(report.adapter_source_status == "retained" for report in reports)
    assert len(list(tmp_path.glob(".btrc-adapters-*"))) == 1
    assert not list(tmp_path.glob(".btrc-native-*"))
    warm = build(8)
    assert warm.as_dict()["compiled_units"] == 0
    assert warm.as_dict()["reused_units"] == 2


def test_native_report_cannot_modify_retained_adapter_generation(tmp_path):
    plan = tmp_path / "program.link.json"
    plan.write_text(json.dumps(generated_plan(), sort_keys=True, separators=(",", ":")) + "\n")
    source = tmp_path / "program.c"
    source.write_text("int answer(void); int main(void) { return answer() == 42 ? 0 : 1; }\n")
    options = dict(plan_path=plan, generated_c=source, output=tmp_path / "program", object_cache=tmp_path / "objects")
    first = NativePlanBuilder().build(**options)
    path = Path(first.units[-1].source)
    original = path.read_bytes()
    with pytest.raises(NativePlanError, match="outside generated adapter directories"):
        NativePlanBuilder().build(**options, report_path=path)
    assert path.read_bytes() == original


@pytest.mark.parametrize("operation", ["cache-directory", "generation-metadata"])
def test_generated_adapter_inaccessible_cache_does_not_prevent_build(tmp_path, monkeypatch, operation):
    plan = tmp_path / "program.link.json"
    plan.write_text(json.dumps(generated_plan(), sort_keys=True, separators=(",", ":")) + "\n")
    source = tmp_path / "program.c"
    source.write_text("int answer(void); int main(void) { return answer() == 42 ? 0 : 1; }\n")
    cache = tmp_path / "objects"
    cache.mkdir()
    method = "is_dir" if operation == "cache-directory" else "exists"
    original = getattr(Path, method)

    def inaccessible(self, *args, **kwargs):
        if self == cache or self.name.startswith(".btrc-adapters-"):
            raise PermissionError("injected cache metadata denial")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, method, inaccessible)
    output = tmp_path / "program"
    report = NativePlanBuilder().build(plan_path=plan, generated_c=source, output=output, object_cache=cache)
    assert report.adapter_source_status in {"temporary", "fallback"}
    subprocess.run([output], check=True, timeout=RUN_TIMEOUT)


def _guarded_include(header: Path) -> str:
    """The include-once block a module-unit program emits for a native header."""
    import hashlib

    guard = "BTRC_INCLUDE_" + hashlib.sha256(str(header).encode()).hexdigest()[:16].upper()
    return f'#ifndef {guard}\n#define {guard}\n#include "{header}"\n#endif\n'


def _build_units_sharing_a_prologue(tmp_path: Path, header_text: str, first_unit_tail: str = "") -> NativeBuildReport:
    """Build a program of MINIMUM_UNITS + 4 emitted units that share one
    prologue -- a feature macro, system includes and a guarded native header
    holding `header_text` -- each returning SHARED_BASE plus its index."""
    native = tmp_path / "native"
    native.mkdir()
    header = native / "Shared.h"
    header.write_text(header_text)
    count = _PreludeAccelerator.MINIMUM_UNITS + 4
    prologue = "#define _DEFAULT_SOURCE\n#include <stdio.h>\n#include <stdlib.h>\n" + _guarded_include(header)
    units = []
    for index in range(count):
        unit = tmp_path / f"program.unit-{index}.c"
        unit.write_text(
            f'/* Generated by btrc */\n#pragma GCC diagnostic ignored "-Wunused-function"\n{prologue}\n'
            f"int part{index}(void);\nint part{index}(void) {{ return SHARED_BASE + {index}; }}\n"
            + ("" if index else first_unit_tail)
        )
        units.append(unit)
    primary = tmp_path / "program.c"
    calls = " + ".join(f"part{index}()" for index in range(count))
    declarations = "".join(f"int part{index}(void);\n" for index in range(count))
    primary.write_text(f'#include <stdio.h>\n{declarations}int main(void) {{ printf("%d\\n", {calls}); return 0; }}\n')
    payload = NativeLinkPlan.empty(PackageTarget.parse(None)).as_dict()
    payload["emitted-units"] = [str(unit) for unit in units]
    plan = tmp_path / "program.json"
    plan.write_text(json.dumps(payload, separators=(",", ":"), sort_keys=True) + "\n")
    return NativePlanBuilder().build(
        plan_path=plan,
        generated_c=primary,
        output=tmp_path / "program",
        cc="clang",
        cxx="clang++",
        optimization=0,
        debug_info=True,
        jobs=4,
    )


@pytest.mark.skipif(HOST_CLANG is None, reason="precompiled preludes need Clang")
@pytest.mark.parametrize(
    "rewrite",
    ["", "#undef _DEFAULT_SOURCE\n#define _DEFAULT_SOURCE 1\n"],
    ids=["plain", "header-rewrites-feature-macro"],
)
def test_units_sharing_a_prologue_compile_with_one_precompiled_prelude(tmp_path: Path, rewrite: str) -> None:
    """Many units that begin with the same includes compile with one precompiled
    header of them, and run exactly as without it. The shared native header
    has no include guard of its own: the emitted include-once block is what
    lets the unit's copy stand beside the prelude's. A prologue header may
    rewrite the feature macro the unit defined before it, as glibc's
    features.h makes `_DEFAULT_SOURCE` 1; the unit's own definition, read
    again after the prelude, must still not be a redefinition."""
    report = _build_units_sharing_a_prologue(tmp_path, f"{rewrite}enum SharedValue {{ SHARED_BASE = 100 }};\n")
    count = _PreludeAccelerator.MINIMUM_UNITS + 4
    assert report.prelude_status == "built-1"
    assert report.as_dict()["prelude_units"] == count
    ran = subprocess.run([str(tmp_path / "program")], capture_output=True, text=True, check=True, timeout=30)
    assert ran.stdout == f"{sum(100 + index for index in range(count))}\n"


@pytest.mark.skipif(HOST_CLANG is None, reason="precompiled preludes need Clang")
def test_a_prelude_does_not_hide_a_real_feature_macro_redefinition(tmp_path: Path) -> None:
    """A unit that redefines a prologue feature macro after its prologue is
    rejected with a prelude exactly as without one."""
    with pytest.raises(NativePlanError, match="'_DEFAULT_SOURCE' macro redefined"):
        _build_units_sharing_a_prologue(
            tmp_path, "enum SharedValue { SHARED_BASE = 100 };\n", first_unit_tail="#define _DEFAULT_SOURCE 2\n"
        )


def test_prelude_prologue_takes_only_whole_guarded_absolute_includes(tmp_path: Path) -> None:
    """A prologue ends before anything a precompiled header could not stand for:
    a relative include, which would resolve against the header, a native
    include outside its include-once block, or a block cut short."""
    header = tmp_path / "Native.h"
    guarded = _guarded_include(header).rstrip("\n").split("\n")
    system = ["#define _DEFAULT_SOURCE", "#include <stdio.h>"]
    cases = {
        "whole": (system + guarded + ["int x;"], system + guarded),
        "relative": (system + [guarded[0], guarded[1], '#include "Native.h"', "#endif"], system),
        "unguarded": (system + [f'#include "{header}"'] + guarded, system),
        "cut-short": (system + guarded[:3] + ["int x;"], system),
    }
    for name, (lines, expected) in cases.items():
        source = tmp_path / f"{name}.c"
        source.write_text(
            '/* Generated by btrc */\n#pragma GCC diagnostic ignored "-Wunused-function"\n' + "\n".join(lines) + "\n"
        )
        assert _PreludeAccelerator.prologue(source) == tuple(expected), name


def test_unwritten_schema_three_link_plans_are_rejected(tmp_path):
    # Neither compiler ever wrote schema 3 (a bare emitted-unit count).
    payload = NativeLinkPlan.empty(PackageTarget.parse(None)).as_dict()
    payload.update(schema=3)
    payload["emitted-units"] = 1
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps(payload, separators=(",", ":"), sort_keys=True) + "\n")

    with pytest.raises(NativePlanError, match="schema must be integer 1, 2, 4 or 5"):
        NativePlanReader().read(plan)


@pytest.mark.parametrize("digests", ["absent", "matching", "short", "uppercase", "missing-unit"])
def test_emitted_unit_digests_name_one_sha256_per_unit(tmp_path, digests):
    """Plans record each secondary unit's digest; older plans omit the field."""
    units = [tmp_path / "program.unit-1.c", tmp_path / "program.unit-2.c"]
    for unit in units:
        unit.write_text(f"int {unit.stem.replace('.', '_').replace('-', '_')}(void) {{ return 0; }}\n")
    plan = NativeLinkPlan.empty(PackageTarget.parse(None)).with_emitted_units(
        str(tmp_path / "program"), 2, tuple(unit.read_text() for unit in units)
    )
    payload = plan.as_dict()
    assert payload["emitted-unit-digests"] == [hashlib.sha256(unit.read_bytes()).hexdigest() for unit in units]
    if digests == "absent":
        del payload["emitted-unit-digests"]
    elif digests == "short":
        payload["emitted-unit-digests"][0] = payload["emitted-unit-digests"][0][:63]
    elif digests == "uppercase":
        payload["emitted-unit-digests"][1] = payload["emitted-unit-digests"][1].upper()
    elif digests == "missing-unit":
        payload["emitted-unit-digests"].pop()
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(payload, separators=(",", ":"), sort_keys=True) + "\n")

    if digests in ("absent", "matching"):
        assert NativePlanReader().read(path).emitted_paths == tuple(units)
    else:
        with pytest.raises(NativePlanError, match="emitted-unit-digests must give one SHA-256 per emitted unit"):
            NativePlanReader().read(path)


@pytest.mark.parametrize("identities", [[], [("a" * 40, "Application"), ("b" * 40, "Application")]])
def test_codesign_missing_or_ambiguous_identity_fails_closed(tmp_path, identities):
    from src.runtime.link_plan.native_plan import DarwinSigning, _DarwinSigner

    tool = tmp_path / "codesign"
    tool.write_text("signer")
    tool.chmod(0o755)
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        listing = "\n".join(
            f'  {index}) {fingerprint} "{name}"' for index, (fingerprint, name) in enumerate(identities, 1)
        )
        return subprocess.CompletedProcess(command, 0, listing, "")

    with pytest.raises(NativePlanError, match="exactly one certificate"):
        _DarwinSigner(DarwinSigning("Application", tool=str(tool)), run)
    assert calls == [["/usr/bin/security", "find-identity", "-p", "codesigning"]]


@pytest.mark.parametrize("requested", ["Application", "A" * 40])
def test_codesign_resolves_exact_certificate_and_verifies_it(tmp_path, requested):
    from src.runtime.link_plan.native_plan import DarwinSigning, _DarwinSigner

    tool, keychain, staged = tmp_path / "codesign", tmp_path / "keychain", tmp_path / "program"
    for path in (tool, keychain, staged):
        path.write_text("fixture")
    tool.chmod(0o755)
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, f'  1) {"A" * 40} "Application"\n', "")

    signer = _DarwinSigner(DarwinSigning(requested, keychain=keychain, identifier="org.btrc.app", tool=str(tool)), run)
    signer.sign(staged)
    signing = next(command for command in calls if "--force" in command)
    assert signing == [
        str(tool),
        "--force",
        "--sign",
        "a" * 40,
        "--keychain",
        str(keychain),
        "--identifier",
        "org.btrc.app",
        str(staged),
    ]
    verification = next(command for command in calls if "--verify" in command)
    assert verification[-2] == '=certificate leaf = H"' + "a" * 40 + '" and identifier "org.btrc.app"'
    assert signer.context["certificate"] == "a" * 40


def test_codesign_identity_changed_during_build_is_not_signed(tmp_path):
    from src.runtime.link_plan.native_plan import DarwinSigning, _DarwinSigner

    tool = tmp_path / "codesign"
    tool.write_text("fixture")
    tool.chmod(0o755)
    fingerprint = "a" * 40

    def run(command, **kwargs):
        assert command[0] == "/usr/bin/security"
        return subprocess.CompletedProcess(command, 0, f'  1) {fingerprint} "Application"\n', "")

    signer = _DarwinSigner(DarwinSigning("Application", tool=str(tool)), run)
    fingerprint = "b" * 40
    with pytest.raises(NativePlanError, match="configuration changed"):
        signer.sign(tmp_path / "program")


def test_codesign_options_require_an_identity(tmp_path):
    with pytest.raises(SystemExit) as failure:
        main(["--plan", "p", "--generated-c", "c", "--output", "o", "--codesign-identifier", "org.btrc.app"])
    assert failure.value.code == 2


@pytest.mark.parametrize("host,target", [("linux", "macos-arm64"), ("darwin", "linux-x86_64")])
def test_codesign_rejects_other_hosts_or_targets_before_tools(tmp_path, monkeypatch, host, target):
    from src.runtime.link_plan.native_plan import DarwinSigning

    source, plan = tmp_path / "main.c", tmp_path / "plan.json"
    source.write_text("int main(void) { return 0; }\n")
    plan.write_text(
        json.dumps(NativeLinkPlan.empty(PackageTarget.parse(target)).as_dict(), separators=(",", ":"), sort_keys=True)
        + "\n"
    )

    def never_run(*args, **kwargs):
        pytest.fail("unsupported signing reached a tool")

    monkeypatch.setattr("src.runtime.link_plan.native_plan.sys.platform", host)
    with pytest.raises(NativePlanError, match="Darwin host and macOS target"):
        NativePlanBuilder(runner=never_run).build(
            plan_path=plan, generated_c=source, output=tmp_path / "program", signing=DarwinSigning("-")
        )


@pytest.mark.parametrize("requested", ["BTRSmith Build Signing", "D3D5AA4395E93CC694C136DD3F327DB4DA18D703"])
def test_codesign_resolves_existing_local_certificate_without_global_trust(tmp_path, requested):
    from src.runtime.link_plan.native_plan import DarwinSigning, _DarwinSigner

    tool = tmp_path / "codesign"
    tool.write_text("fixture")
    tool.chmod(0o755)
    fingerprint = "d3d5aa4395e93cc694c136dd3f327db4da18d703"
    listing = (
        "Policy: Code Signing\n  Matching identities\n"
        f'  1) {fingerprint.upper()} "BTRSmith Build Signing" (CSSMERR_TP_NOT_TRUSTED)\n'
        "     1 identities found\n\n  Valid identities only\n     0 valid identities found\n"
    )
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, listing if command[0] == "/usr/bin/security" else "", "")

    signer = _DarwinSigner(DarwinSigning(requested, tool=str(tool)), run)
    signer.sign(tmp_path / "program")
    assert signer.context["certificate"] == fingerprint
    assert all("-v" not in command for command in calls if command[0] == "/usr/bin/security")
    signing = next(command for command in calls if "--sign" in command)
    assert signing[signing.index("--sign") + 1] == fingerprint
    verification = next(command for command in calls if "--verify" in command)
    assert "--strict" in verification
    assert verification[verification.index("--test-requirement") + 1] == f'=certificate leaf = H"{fingerprint}"'


# Link-plan schema 5 and the target-aware builder (platform-target-contract.md
# section 4.2): exact field sets, legacy plans on their host row only, the row
# rules for frameworks and pkg-config, the sysroot identity and the drivers.


def _write_plan(path: Path, payload: dict) -> Path:
    path.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n")
    return path


def _row(label: str):
    return PackageTarget.parse(label).row


def _cross_zig_row():
    """A row zig builds that is not this host's."""
    return next(row for row in TARGET_ROWS if row.zig_target and row.compiler_host and row.label != HOST_LABEL)


def _never_run(*args, **kwargs):
    pytest.fail("a refused plan reached a build tool")


def test_schema_five_plan_records_the_row_and_toolchain():
    payload = NativeLinkPlan.empty(PackageTarget.parse("ios-arm64-simulator")).as_dict()
    assert payload["schema"] == 5
    assert payload["target"] == {
        "arch": "aarch64",
        "environment": "simulator",
        "label": "ios-aarch64-simulator",
        "minimum": "17.0",
        "os": "ios",
        "triple": "arm64-apple-ios17.0.0-simulator",
    }
    assert payload["toolchain"] == {
        "sysroot": {"identity": "", "kind": "xcrun", "name": "iphonesimulator"},
        "target-arguments": ["--target=arm64-apple-ios17.0.0-simulator"],
    }
    assert "generated-units" not in payload and "emitted-units" not in payload
    assert NativeLinkPlan.empty(PackageTarget.parse(None)).with_sysroot_identity("a" * 64).as_dict()["toolchain"][
        "sysroot"
    ]["identity"] == ("a" * 64)


@pytest.mark.parametrize(
    ("damage", "message"),
    [
        ("no-toolchain", "must contain exactly"),
        ("legacy-toolchain", "must contain exactly"),
        ("target-field", "target must contain exactly"),
        ("unknown-label", "unsupported native link plan target linux-riscv64"),
        ("alias-label", "unsupported native link plan target macos-arm64"),
        ("triple", "does not match the linux-x86_64 row"),
        ("environment", "does not match the linux-x86_64 row"),
        ("sysroot-kind", "toolchain.sysroot does not match the linux-x86_64 row"),
        ("empty-arguments", "target-arguments must be the linux-x86_64 row's"),
        ("host-arguments", "target-arguments must be the linux-x86_64 row's"),
        ("identity", "identity must be empty or one SHA-256"),
        ("digests-alone", "emitted-unit-digests requires emitted-units"),
        ("schema", "schema must be integer 1, 2, 4 or 5"),
    ],
)
def test_schema_five_field_sets_are_exact(tmp_path, damage, message):
    payload = NativeLinkPlan.empty(PackageTarget.parse("linux-x86_64")).as_dict()
    if damage == "no-toolchain":
        del payload["toolchain"]
    elif damage == "legacy-toolchain":
        payload.update(schema=1, target={"arch": "x86_64", "os": "linux"})
    elif damage == "target-field":
        payload["target"]["vendor"] = "unknown"
    elif damage == "unknown-label":
        payload["target"]["label"] = "linux-riscv64"
    elif damage == "alias-label":
        # A plan spells the canonical label, never an alias.
        payload["target"]["label"] = "macos-arm64"
    elif damage == "triple":
        payload["target"]["triple"] = "x86_64-linux-gnu"
    elif damage == "environment":
        payload["target"]["environment"] = ""
    elif damage == "sysroot-kind":
        payload["toolchain"]["sysroot"]["kind"] = "zig-mingw"
    elif damage == "empty-arguments":
        payload["toolchain"]["target-arguments"] = []
    elif damage == "host-arguments":
        payload["toolchain"]["target-arguments"] = ["--target=aarch64-unknown-linux-gnu"]
    elif damage == "identity":
        payload["toolchain"]["sysroot"]["identity"] = "A" * 64
    elif damage == "digests-alone":
        payload["emitted-unit-digests"] = ["0" * 64]
    else:
        payload["schema"] = 6
    plan = _write_plan(tmp_path / "plan.json", payload)
    with pytest.raises(NativePlanError, match=re.escape(message)):
        NativePlanReader().read(plan)


@pytest.mark.parametrize("schema", [1, 2, 4])
def test_legacy_plans_build_only_on_their_host_row(tmp_path, monkeypatch, schema):
    primary = tmp_path / "main.c"
    primary.write_text("int main(void) { return 0; }\n")
    secondary = tmp_path / "part.c"
    secondary.write_text("int answer(void) { return 42; }\n")
    host = PackageTarget.parse(None)
    payload = {
        key: value
        for key, value in NativeLinkPlan.empty(host).as_dict().items()
        if key not in {"toolchain", "schema", "target"}
    }
    payload.update(schema=schema, target={"arch": host.architecture, "os": host.operating_system})
    if schema == 2:
        payload["generated-units"] = generated_plan()["generated-units"]
    elif schema == 4:
        payload["emitted-units"] = [str(secondary)]
    plan = _write_plan(tmp_path / "plan.json", payload)
    assert NativePlanReader().read(plan).label == host.label
    other = next(row for row in TARGET_ROWS if row.compiler_host and row.label != host.label)
    payload["target"] = {"arch": other.architecture, "os": other.operating_system}
    _write_plan(plan, payload)
    expected = (
        f"legacy native link plan for {other.operating_system}-{other.architecture} cannot be built on host "
        f"{host.label}; regenerate it as schema 5"
    )
    with pytest.raises(NativePlanError, match=re.escape(expected)):
        NativePlanBuilder(runner=_never_run).build(plan_path=plan, generated_c=primary, output=tmp_path / "program")
    # A host that no row names builds no legacy plan.
    monkeypatch.setattr(TargetRepository, "host", classmethod(lambda cls, system=None, machine=None: None))
    payload["target"] = {"arch": host.architecture, "os": host.operating_system}
    _write_plan(plan, payload)
    with pytest.raises(NativePlanError, match="regenerate it as schema 5"):
        NativePlanReader().read(plan)


def test_legacy_host_plan_still_builds_and_runs(tmp_path):
    primary = tmp_path / "main.c"
    primary.write_text("int main(void) { return 0; }\n")
    host = PackageTarget.parse(None)
    payload = {
        key: value
        for key, value in NativeLinkPlan.empty(host).as_dict().items()
        if key not in {"toolchain", "schema", "target"}
    }
    payload.update(schema=1, target={"arch": host.architecture, "os": host.operating_system})
    plan = _write_plan(tmp_path / "plan.json", payload)
    report = NativePlanBuilder().build(plan_path=plan, generated_c=primary, output=tmp_path / "program")
    assert report.target == host.label
    assert subprocess.run([str(tmp_path / "program")], timeout=RUN_TIMEOUT).returncode == 0


@pytest.mark.parametrize(
    "label", ["ios-aarch64", "ios-aarch64-simulator", "android-aarch64", "web-wasm32", "windows-aarch64-msvc"]
)
def test_pkg_config_is_refused_where_the_row_has_no_search_path(tmp_path, label):
    root = tmp_path / "package"
    root.mkdir()
    payload = NativeLinkPlan.empty(PackageTarget.parse(label)).as_dict()
    payload["packages"] = [{"dependencies": {}, "name": "app", "root": str(root)}]
    payload["pkg-config"] = [{"name": "zlib", "package": "app"}]
    plan = _write_plan(tmp_path / "plan.json", payload)
    with pytest.raises(NativePlanError, match=f"pkg-config is unavailable for {label}"):
        NativePlanReader().read(plan)


def test_plan_libraries_link_after_the_objects(tmp_path):
    # Packages name system libraries (Library.COM's ole32 on Windows); each links once.
    root = tmp_path / "package"
    root.mkdir()
    payload = NativeLinkPlan.empty(PackageTarget.parse(None)).as_dict()
    payload["packages"] = [{"dependencies": {}, "name": "app", "root": str(root)}]
    payload["libraries"] = [{"name": "m", "package": "app"}]
    plan = _write_plan(tmp_path / "plan.json", payload)
    assert NativePlanReader().read(plan).libraries == ("m",)
    source = tmp_path / "program.c"
    source.write_text(
        "#include <math.h>\nint main(int count, char** values) { (void)values; return (int)sqrt((double)count) - 1; }\n"
    )
    output = tmp_path / "program"
    report_path = tmp_path / "report.json"
    assert (
        main(
            [
                "--plan",
                str(plan),
                "--generated-c",
                str(source),
                "--output",
                str(output),
                "--report-json",
                str(report_path),
            ]
        )
        == 0
    )
    command = json.loads(report_path.read_text())["link_command"]
    objects = [index for index, part in enumerate(command) if part.endswith(".o")]
    # The plan's libraries come straight after the objects, before the runtime's own.
    assert objects and command[max(objects) + 1] == "-lm"
    subprocess.run([str(output)], check=True, timeout=RUN_TIMEOUT)
    payload["libraries"] = []
    with pytest.raises(NativePlanError, match="libraries must not be empty"):
        NativePlanReader().read(_write_plan(tmp_path / "empty.json", payload))


@pytest.mark.parametrize("label", ["macos-aarch64", "ios-aarch64", "ios-aarch64-simulator"])
def test_frameworks_are_accepted_on_apple_rows(tmp_path, label):
    root = tmp_path / "package"
    root.mkdir()
    payload = NativeLinkPlan.empty(PackageTarget.parse(label)).as_dict()
    payload["packages"] = [{"dependencies": {}, "name": "app", "root": str(root)}]
    payload["frameworks"] = [{"name": "Foundation", "package": "app"}]
    plan = _write_plan(tmp_path / "plan.json", payload)
    assert NativePlanReader().read(plan).frameworks == ("Foundation",)


@pytest.mark.parametrize(
    ("label", "environment", "reason"),
    [
        (None, {"PATH": ""}, "zig is not on PATH"),
        ("android-aarch64", {}, "neither ANDROID_NDK_HOME nor ANDROID_HOME/ndk/29.0.14206865 names an NDK"),
        ("android-x86_64", {"ANDROID_NDK_HOME": "/nonexistent/ndk"}, "the NDK at /nonexistent/ndk has no clang"),
        ("web-wasm32", {"PATH": ""}, "emcc is not on PATH"),
        ("windows-aarch64-msvc", {}, "no Windows SDK environment"),
    ],
)
def test_cross_rows_never_fall_back_to_the_host_compiler(tmp_path, monkeypatch, label, environment, reason):
    label = label or _cross_zig_row().label
    for name in ("ANDROID_NDK_HOME", "ANDROID_HOME", "EMSDK", "EM_CONFIG", "WindowsSdkDir", "VCToolsInstallDir"):
        monkeypatch.delenv(name, raising=False)
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    primary = tmp_path / "main.c"
    primary.write_text("int main(void) { return 0; }\n")
    plan = _write_plan(tmp_path / "plan.json", NativeLinkPlan.empty(PackageTarget.parse(label)).as_dict())
    with pytest.raises(NativePlanError, match=re.escape(f"no toolchain for {label}: {reason}")):
        NativePlanBuilder(runner=_never_run).build(
            plan_path=plan, generated_c=primary, output=tmp_path / "program", cc=sys.executable, cxx=sys.executable
        )


def test_host_row_keeps_the_callers_compiler_and_flags(tmp_path):
    from src.runtime.link_plan.native_plan import TargetToolchain

    host = TargetToolchain(_row(HOST_LABEL), cc="cc", cxx="c++")
    assert host.host and host.arguments == [] and host.generated_arguments == []
    assert host.drivers == {"cc": [shutil.which("cc")], "cxx": [shutil.which("c++")]}
    # The host compiler finds its own SDK, so no identity is checked there.
    host.verify_identity("0" * 64)
    with pytest.raises(NativePlanError, match="C compiler is unavailable"):
        TargetToolchain(_row(HOST_LABEL), cc="btrc-no-such-cc")


def test_zig_rows_take_the_zig_target_and_the_windows_overlay(tmp_path):
    from src.runtime.link_plan.native_plan import TargetToolchain

    zig = tmp_path / "bin" / "zig"
    zig.parent.mkdir()
    zig.write_text("#!/bin/sh\nexit 0\n")
    zig.chmod(0o755)
    environment = {"PATH": str(zig.parent)}
    for label in ("linux-x86_64", "linux-aarch64", "windows-x86_64", "windows-aarch64"):
        if label == HOST_LABEL:
            continue
        row = _row(label)
        toolchain = TargetToolchain(row, environment=environment)
        assert toolchain.drivers == {"cc": [str(zig), "cc"], "cxx": [str(zig), "c++"]}
        # zig never receives clang's --target spelling.
        assert toolchain.arguments == ["-target", row.zig_target]
        overlay = TargetToolchain.WINDOWS_OVERLAY
        assert toolchain.generated_arguments == (
            ["-I", str(overlay), "-include", str(overlay / "btrc_win_compat.h")]
            if row.operating_system == "windows"
            else []
        )
        assert toolchain.runtime_libraries() == (["-lm"] if row.operating_system == "windows" else ["-lm", "-pthread"])
        command = toolchain.compile_command(Path("/in.c"), Path("/out.o"), flags=["-O2"])
        assert command[:5] == [str(zig), "cc", "-x", "c", "-std=c11"] and command[-4:] == [
            "-c",
            "/in.c",
            "-o",
            "/out.o",
        ]


def test_xcrun_and_ndk_rows_take_their_sdk_driver_and_sysroot(tmp_path, monkeypatch):
    from src.runtime.link_plan.native_plan import TargetToolchain

    sdk = tmp_path / "iPhoneSimulator.sdk"
    sdk.mkdir()
    clang = tmp_path / "xcode" / "clang"
    clang.parent.mkdir()
    clang.write_text("")
    (clang.parent / "clang++").write_text("")
    xcrun = tmp_path / "xcrun"
    xcrun.write_text("")
    monkeypatch.setattr(TargetToolchain, "SYSTEM_XCRUN", xcrun)
    asked = []

    def discovery(command, **kwargs):
        asked.append((command, kwargs["env"]))
        answer = {"--show-sdk-path": str(sdk), "clang": str(clang), "clang++": str(clang) + "++"}[command[-1]]
        return subprocess.CompletedProcess(command, 0, answer + "\n", "")

    nix = {"PATH": "", "DEVELOPER_DIR": "/nix/store/x-apple-sdk", "SDKROOT": "/nix/store/x-apple-sdk/MacOSX.sdk"}
    row = _row("ios-aarch64-simulator")
    toolchain = TargetToolchain(row, runner=discovery, environment=nix)
    assert toolchain.drivers == {"cc": [str(clang)], "cxx": [str(clang) + "++"]}
    assert toolchain.arguments == [*row.target_arguments, "-isysroot", str(sdk)]
    assert toolchain.deployment_target() == "17.0" and toolchain.deployment_warning() is None
    # Xcode answers for the platform SDKs; the shell's pinned macOS SDK cannot.
    assert {command[0] for command, _ in asked} == {str(xcrun)}
    assert all(command[1:3] == ["--sdk", "iphonesimulator"] for command, _ in asked)
    assert all("DEVELOPER_DIR" not in env and "SDKROOT" not in env for _, env in asked)

    ndk = tmp_path / "ndk"
    prebuilt = ndk / "toolchains" / "llvm" / "prebuilt" / TargetToolchain.NDK_HOSTS.get(sys.platform, "unknown")
    (prebuilt / "bin").mkdir(parents=True)
    (prebuilt / "sysroot").mkdir()
    (prebuilt / "bin" / "clang").write_text("")
    row = _row("android-aarch64")
    if sys.platform not in TargetToolchain.NDK_HOSTS:
        pytest.skip("the NDK ships no prebuilt toolchain for this build host")
    toolchain = TargetToolchain(
        row, environment={"ANDROID_HOME": str(tmp_path / "unused"), "ANDROID_NDK_HOME": str(ndk)}
    )
    assert toolchain.drivers == {"cc": [str(prebuilt / "bin" / "clang")], "cxx": [str(prebuilt / "bin" / "clang++")]}
    assert toolchain.arguments == [*row.target_arguments, f"--sysroot={prebuilt / 'sysroot'}"]
    assert toolchain.deployment_target() == "29"


def _stub_mingw(root: Path, version: str) -> Path:
    headers = root / "include" / "any-windows-any"
    headers.mkdir(parents=True)
    (headers / "windows.h").write_text("/* stub */\n")
    (headers / "_mingw_mac.h").write_text(f"#define __MINGW64_VERSION_MAJOR {version}\n")
    return root


def test_sysroot_identity_changed_since_the_plan_was_emitted_is_refused(tmp_path, monkeypatch):
    from src.compiler.python.frontend.native_imports import NativeSysroot

    if not shutil.which("zig"):
        pytest.skip("the windows-gnu driver is zig, which the dev shell provides")
    row = _row("windows-x86_64")
    if row.label == HOST_LABEL:
        pytest.skip("the host row's compiler finds its own sysroot")
    emitted = _stub_mingw(tmp_path / "emitted", "13")
    current = _stub_mingw(tmp_path / "current", "14")
    identity = NativeSysroot(row, str(emitted)).validate()
    plan = _write_plan(
        tmp_path / "plan.json",
        NativeLinkPlan.empty(PackageTarget.parse(row.label)).with_sysroot_identity(identity).as_dict(),
    )
    primary = tmp_path / "main.c"
    primary.write_text("int main(void) { return 0; }\n")
    # The build names the sysroot for this row's triple, as it did for the compile.
    monkeypatch.setenv("BTRC_NATIVE_TARGET", row.triple)
    monkeypatch.setenv("BTRC_NATIVE_SYSROOT", str(current))
    with pytest.raises(NativePlanError, match=re.escape("sysroot identity changed since the plan was emitted")):
        NativePlanBuilder(runner=_never_run).build(plan_path=plan, generated_c=primary, output=tmp_path / "program")
    monkeypatch.setenv("BTRC_NATIVE_SYSROOT", str(emitted))
    from src.runtime.link_plan.native_plan import TargetToolchain

    TargetToolchain(row).verify_identity(identity)


def test_native_build_report_names_the_label_and_deployment_target(tmp_path, monkeypatch):
    from src.runtime.link_plan.native_plan import TargetToolchain

    primary = tmp_path / "main.c"
    primary.write_text("int main(void) { return 0; }\n")
    plan = _write_plan(tmp_path / "plan.json", NativeLinkPlan.empty(PackageTarget.parse(None)).as_dict())
    row = _row(HOST_LABEL)
    if row.operating_system == "macos":
        monkeypatch.setenv("MACOSX_DEPLOYMENT_TARGET", "15.0")
    report = NativePlanBuilder().build(plan_path=plan, generated_c=primary, output=tmp_path / "program")
    assert report.target == HOST_LABEL == report.as_dict()["target"]
    if row.operating_system == "macos":
        # A host build keeps the toolchain's own minimum and only warns (Q1).
        assert report.deployment_target == "15.0"
        assert report.warnings == [f"{HOST_LABEL} objects target 15.0, not the row minimum 14.0"]
    else:
        assert report.deployment_target == "" and report.warnings == []
    macos = TargetToolchain(_row(HOST_LABEL), environment={"MACOSX_DEPLOYMENT_TARGET": "14.0.0"})
    assert macos.deployment_warning() is None


@pytest.mark.parametrize(
    "label",
    [label for label in ("windows-x86_64", "windows-aarch64", "linux-x86_64", "linux-aarch64") if label != HOST_LABEL],
)
def test_zig_rows_cross_build_through_the_plan(tmp_path, label):
    if not shutil.which("zig"):
        pytest.skip("cross rows build with zig, which the dev shell provides")
    primary = tmp_path / "main.c"
    primary.write_text('#include <stdio.h>\nint main(void) { printf("cross\\n"); return 0; }\n')
    plan = _write_plan(tmp_path / "plan.json", NativeLinkPlan.empty(PackageTarget.parse(label)).as_dict())
    commands = []

    def run(command, **kwargs):
        commands.append(command)
        return subprocess.run(command, **kwargs)

    output = tmp_path / "program"
    report = NativePlanBuilder(runner=run).build(plan_path=plan, generated_c=primary, output=output)
    assert report.target == label
    row = _row(label)
    assert all(command[:2] == [shutil.which("zig"), "cc"] and row.zig_target in command for command in commands)
    assert output.read_bytes().startswith(b"MZ" if row.operating_system == "windows" else b"\x7fELF")


def test_ios_simulator_row_builds_through_xcode(tmp_path):
    from src.runtime.link_plan.native_plan import TargetToolchain

    row = _row("ios-aarch64-simulator")
    try:
        TargetToolchain(row)
    except NativePlanError as error:
        # Off a Mac with Xcode the row is refused, never built by the host compiler.
        assert str(error).startswith("no toolchain for ios-aarch64-simulator: xcrun finds no clang")
        if sys.platform == "darwin":
            pytest.skip(f"Xcode's iPhoneSimulator SDK is not installed: {error}")
        return
    primary = tmp_path / "main.c"
    primary.write_text("int main(void) { return 0; }\n")
    plan = _write_plan(tmp_path / "plan.json", NativeLinkPlan.empty(PackageTarget.parse(row.label)).as_dict())
    output = tmp_path / "program"
    report = NativePlanBuilder().build(plan_path=plan, generated_c=primary, output=output)
    assert report.deployment_target == "17.0"
    assert report.link_command[1] == row.target_arguments[0] and "-isysroot" in report.link_command
    # LC_BUILD_VERSION names platform 7, the iOS simulator.
    described = subprocess.run(["/usr/bin/otool", "-l", str(output)], capture_output=True, text=True, timeout=60)
    assert "platform 7" in described.stdout, described.stdout


def test_host_default_driver_honors_cc_cxx_and_prefers_clang_on_darwin():
    from src.runtime.link_plan.native_plan import TargetToolchain

    assert TargetToolchain.default_host_driver("cc", {"CC": "clang -v"}) == ["clang", "-v"]
    assert TargetToolchain.default_host_driver("cxx", {"CXX": "clang++"}) == ["clang++"]
    if sys.platform == "darwin" and shutil.which("clang") and shutil.which("clang++"):
        assert TargetToolchain.default_host_driver("cc", {}) == "clang"
        assert TargetToolchain.default_host_driver("cxx", {}) == "clang++"
    elif sys.platform != "darwin":
        assert TargetToolchain.default_host_driver("cc", {}) == "cc"
        assert TargetToolchain.default_host_driver("cxx", {}) == "c++"


def test_macos_host_uses_clang_for_objective_c_when_cc_is_gnu_gcc(tmp_path):
    from src.runtime.link_plan.native_plan import TargetToolchain

    if sys.platform != "darwin":
        pytest.skip("requires a macOS host")
    gcc = shutil.which("gcc")
    clang = shutil.which("clang")
    if gcc is None or clang is None:
        pytest.skip("requires both gcc and clang on PATH")
    toolchain = TargetToolchain(_row(HOST_LABEL), cc=gcc, cxx="c++")
    assert toolchain.driver_for("c") == [gcc]
    c_frameworks = toolchain.driver_for("c", frameworks=True)
    assert Path(c_frameworks[0]).name == "clang"
    assert c_frameworks[0] != gcc
    objc = toolchain.driver_for("objective-c")
    assert Path(objc[0]).name == "clang"
    assert objc[0] != gcc
    command = toolchain.compile_command(tmp_path / "Probe.m", tmp_path / "Probe.o", language="objective-c")
    assert command[0] == objc[0] and command[1:3] == ["-x", "objective-c"]


def test_darwin_asan_environment_sanitizes_apple_clang_and_leaves_others_untouched():
    from src.runtime.link_plan.native_plan import TargetToolchain

    poisoned = {
        "PATH": "/usr/bin:/bin",
        "HOME": "/Users/tester",
        "DEVELOPER_DIR": "/nix/store/fake-apple-sdk/Developer",
        "SDKROOT": "/nix/store/fake-apple-sdk/SDKs/MacOSX.sdk",
        "NIX_LDFLAGS": "-L/nix/store/fake-compiler-rt/lib",
        "LIBRARY_PATH": "/nix/store/fake-compiler-rt/lib",
        "BTRC_TEST_KEEP": "preserved",
    }

    sanitized = TargetToolchain.darwin_asan_environment(
        ["/usr/bin/clang", "-O1", "-fsanitize=address,undefined", "main.c", "-o", "out"],
        poisoned,
        platform="darwin",
    )
    assert sanitized is not None
    assert "DEVELOPER_DIR" not in sanitized
    assert "SDKROOT" not in sanitized
    assert "NIX_LDFLAGS" not in sanitized
    assert "LIBRARY_PATH" not in sanitized
    assert sanitized["PATH"] == "/usr/bin:/bin"
    assert sanitized["BTRC_TEST_KEEP"] == "preserved"

    # Non-ASan, non-Darwin, and non-Apple-Clang invocations keep caller environment unchanged.
    assert (
        TargetToolchain.darwin_asan_environment(
            ["/usr/bin/clang", "-O2", "main.c", "-o", "out"],
            poisoned,
            platform="darwin",
        )
        is None
    )
    assert (
        TargetToolchain.darwin_asan_environment(
            ["/nix/store/abc-clang/bin/clang", "-fsanitize=address", "main.c"],
            poisoned,
            platform="darwin",
        )
        is None
    )
    assert (
        TargetToolchain.darwin_asan_environment(
            ["/usr/bin/clang", "-fsanitize=address", "main.c"],
            poisoned,
            platform="linux",
        )
        is None
    )


def test_native_plan_builder_sanitizes_env_for_darwin_apple_clang_asan(tmp_path, monkeypatch):
    if sys.platform != "darwin" or not Path("/usr/bin/clang").is_file():
        pytest.skip("requires macOS with /usr/bin/clang")
    monkeypatch.setenv("DEVELOPER_DIR", "/nix/store/00000000000000000000000000000000-fake-dev")
    monkeypatch.setenv("SDKROOT", "/nix/store/00000000000000000000000000000000-fake-sdk")
    monkeypatch.setenv("NIX_LDFLAGS", "-L/nix/store/00000000000000000000000000000000-fake-rt/lib")
    monkeypatch.setenv("LIBRARY_PATH", "/nix/store/00000000000000000000000000000000-fake-rt/lib")
    monkeypatch.setenv("BTRC_ASAN_ENV_SENTINEL", "ok")

    primary = tmp_path / "main.c"
    primary.write_text(
        "#include <stdlib.h>\nint main(void) { int *p = malloc(sizeof(int)); *p = 7; int r = *p - 7; free(p); return r; }\n"
    )
    plan = _write_plan(tmp_path / "plan.json", NativeLinkPlan.empty(PackageTarget.parse(HOST_LABEL)).as_dict())
    output = tmp_path / "asan_prog"

    observed_envs: list[dict[str, str] | None] = []

    def tracking_runner(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        observed_envs.append(kwargs.get("env"))  # type: ignore[arg-type]
        return subprocess.run(command, **kwargs)

    NativePlanBuilder(runner=tracking_runner).build(
        plan_path=plan,
        generated_c=primary,
        output=output,
        cc="/usr/bin/clang",
        cxx="/usr/bin/clang++",
        compile_flags=["-fsanitize=address"],
        link_flags=["-fsanitize=address"],
    )
    assert observed_envs
    for env in observed_envs:
        assert env is not None
        assert "DEVELOPER_DIR" not in env
        assert "SDKROOT" not in env
        assert "NIX_LDFLAGS" not in env
        assert "LIBRARY_PATH" not in env
        assert env.get("BTRC_ASAN_ENV_SENTINEL") == "ok"

    clean_env = {
        k: v for k, v in os.environ.items() if k not in ("DEVELOPER_DIR", "SDKROOT", "NIX_LDFLAGS", "LIBRARY_PATH")
    }
    otool = subprocess.run(
        ["/usr/bin/otool", "-L", str(output)],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
        env=clean_env,
    )
    assert "@rpath/libclang_rt.asan_osx_dynamic.dylib" in otool.stdout, otool.stdout
    assert "/nix/store/" not in otool.stdout, otool.stdout

    ran = subprocess.run([str(output)], capture_output=True, text=True, timeout=30, env=clean_env)
    assert ran.returncode == 0, ran.stderr


def test_native_plan_cli_forwards_compile_and_link_flags(tmp_path, monkeypatch):
    """CLI --compile-flag and --link-flag accept repeatable space- and equals-separated dash flags."""
    import types

    captured: list[tuple[str, tuple[str, ...], tuple[str, ...]]] = []

    def fake_build(self, **kwargs):
        captured.append(("build", tuple(kwargs["compile_flags"]), tuple(kwargs["link_flags"])))
        return types.SimpleNamespace(warnings=())

    def fake_build_library(self, **kwargs):
        captured.append(("library", tuple(kwargs["compile_flags"]), tuple(kwargs["link_flags"])))
        return types.SimpleNamespace(warnings=())

    monkeypatch.setattr(NativePlanBuilder, "build", fake_build)
    monkeypatch.setattr(NativePlanBuilder, "build_library", fake_build_library)

    plan = tmp_path / "plan.json"
    gen_c = tmp_path / "main.c"
    out = tmp_path / "app"
    rc = main(
        [
            "--plan",
            str(plan),
            "--generated-c",
            str(gen_c),
            "--output",
            str(out),
            "--compile-flag",
            "-fsanitize=address",
            "--compile-flag=-fno-omit-frame-pointer",
            "--link-flag",
            "-fsanitize=address",
            "--link-flag=-Wl,-dead_strip",
        ]
    )
    assert rc == 0
    assert captured[-1] == (
        "build",
        ("-fsanitize=address", "-fno-omit-frame-pointer"),
        ("-fsanitize=address", "-Wl,-dead_strip"),
    )

    rc_lib = main(
        [
            "--plan",
            str(plan),
            "--generated-c",
            str(gen_c),
            "--output",
            str(tmp_path / "libapp.a"),
            "--library",
            "static",
            "--compile-flag",
            "-fPIC",
            "--link-flag=-lm",
        ]
    )
    assert rc_lib == 0
    assert captured[-1] == ("library", ("-fPIC",), ("-lm",))


def test_native_plan_cli_compile_flag_end_to_end(tmp_path):
    """End-to-end CLI invocation applies --compile-flag macros during real C compilation."""
    compiler = host_c_compiler()
    if compiler is None:
        pytest.skip("a native C compiler is unavailable")
    primary = tmp_path / "cli_flags_main.c"
    primary.write_text("int main(void) { return (BTRC_CLI_A + BTRC_CLI_B) == 42 ? 0 : 1; }\n")
    plan = _write_plan(tmp_path / "plan.json", NativeLinkPlan.empty(PackageTarget.parse(HOST_LABEL)).as_dict())
    output = tmp_path / "cli_flags_prog"
    rc = main(
        [
            "--plan",
            str(plan),
            "--generated-c",
            str(primary),
            "--output",
            str(output),
            "--cc",
            compiler[0],
            "--compile-flag",
            "-DBTRC_CLI_A=17",
            "--compile-flag=-DBTRC_CLI_B=25",
        ]
    )
    assert rc == 0
    ran = subprocess.run([str(output)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert ran.returncode == 0, ran.stderr
