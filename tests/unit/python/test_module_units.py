"""Module units: one C unit per compilation group, reused by key across builds."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

from src.compiler.python.application.compiler import Compiler
from src.compiler.python.application.modules import (
    ForkedModuleUnitWorkers,
    ModuleUnitCompiler,
    ModuleUnitGraph,
    ModuleUnitRecord,
    SharedDeclarations,
    _GroupState,
)
from src.compiler.python.application.results import CompilerOptions
from src.compiler.python.application.pipeline import ForkedFunctionMap
from src.compiler.python.artifacts.cache import CompilerCache
from src.compiler.python.frontend.native.models import (
    NativeGeneratedSource,
    NativeHeaderSource,
)
from src.compiler.python.frontend.sources import (
    CompilationGroups,
    SourceDependencyGraph,
)
from src.compiler.python.ir.lowering.session import ModuleLoweringFacts
from src.compiler.python.ir.nodes import (
    CType,
    IRBlock,
    IRCall,
    IRExprStmt,
    IRFunctionDef,
    IRFunctionRef,
    IRGlobalDecl,
    IRHelperDecl,
    IRMacroDef,
    IRModule,
    IRObjectiveCClass,
    IRObjectiveCMethod,
    IRVar,
)
from src.compiler.python.ir.optimization.exceptions.effects import ErrorClause
from src.compiler.python.ir.optimization.optimizer import IROptimizer
from src.compiler.python.runtime.catalog import RuntimeHelperCatalog
from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.harness import runner
from tests.harness.native import NativeBindingPackage
from tests.harness.toolchains import (
    HOST_C_COMPILERS,
    HOST_CLANG,
    TOOL_TIMEOUT,
    host_c_compiler,
)
from tests.unit.btrc.runtime_ownership_harness import (
    require_sanitizers,
    sanitizer_environment,
)
from tests.unit.btrc.selfhost_snippet_harness import assert_runtime_exit
from tests.unit.python.core_audio_fixtures import (
    audio_provider_data_root,
    fault_package,
)
from tests.unit.python.native_import_fixtures import apple_environment
from tests.unit.python.native_import_fixtures import native_project as native_project
from tests.unit.python.pugixml_fixtures import pugixml_project as pugixml_project
from tests.unit.python.test_native_c_completions import (
    c_one_shot_project as c_one_shot_project,
)

ROOT = Path(__file__).resolve().parents[3]
FIXTURE = ROOT / "tests" / "native" / "modules"
C_COMPILER = host_c_compiler()


def test_groups_merge_import_cycles_and_reciprocal_includes(tmp_path):
    files = {
        name: str(tmp_path / f"{name}.btrc")
        for name in ("main", "a", "b", "c", "d", "leaf")
    }
    for path in files.values():
        Path(path).write_text("")
    graph = SourceDependencyGraph()
    graph.add_import(files["main"], files["a"])
    graph.add_import(files["a"], files["b"])
    graph.add_import(files["b"], files["a"])
    graph.add_import(files["main"], files["c"])
    graph.add_include(files["c"], files["d"])
    graph.add_import(files["d"], files["leaf"])
    groups = graph.compilation_groups(files["main"])
    canonical = {
        name: SourceDependencyGraph.canonical_file(path) for name, path in files.items()
    }
    members = [set(group) for group in groups.groups]
    assert {canonical["a"], canonical["b"]} in members
    assert {canonical["c"], canonical["d"]} in members
    order = {
        member: position
        for position, group in enumerate(groups.groups)
        for member in group
    }
    assert order[canonical["leaf"]] < order[canonical["c"]] < order[canonical["main"]]
    assert order[canonical["a"]] < order[canonical["main"]]
    assert groups.group_of(files["b"]) == groups.group_of(files["a"])
    assert groups.group_of(None) == CompilationGroups.PROGRAM
    assert groups.group_of("<stdlib>") == CompilationGroups.PROGRAM


def test_native_declarations_belong_to_the_program_unit(tmp_path):
    """What the native importer declares has no line in its binding's module.

    Native-header declarations and the classes the importer writes compare
    and hash equal to their binding module's path, but the program unit owns
    them: it alone carries the Objective-C and C++ adapter units into the link
    plan. The module's own declarations stay with its group, before and after.
    """
    module = tmp_path / "Bindings.btrc"
    module.write_text("")
    canonical = SourceDependencyGraph.canonical_file(str(module))
    groups = CompilationGroups(((canonical,),))
    # Resolve the plain path first, so a native stamp would hit its memo entry.
    assert groups.group_of(str(module)) == canonical
    header = NativeHeaderSource(str(module), "Bindings.h", language="objective-c")
    for stamp in (
        header,
        NativeGeneratedSource(header),
        NativeGeneratedSource(str(module)),
    ):
        assert stamp == str(module) and hash(stamp) == hash(str(module))
        assert groups.group_of(stamp) == CompilationGroups.PROGRAM
    assert groups.group_of(str(module)) == canonical


def test_record_round_trips_and_rejects_malformed_payloads():
    record = ModuleUnitRecord(
        group="/g",
        text="int x;\n",
        kept=True,
        exports=("f", "g"),
        has_raise=True,
        effect_clauses=(ErrorClause("T:f", "T:h"),),
        effect_reads={"T:h": True},
        releases_cyclable=False,
        defines_entry=True,
        program_release=True,
        helpers=("__btrc_arc_release",),
        realtime_roots=("f",),
        realtime_proofs={"f": ("g", "h"), "g": ()},
    )
    assert ModuleUnitRecord.from_text(record.to_text(), record.text, "/g") == record
    assert (
        ModuleUnitRecord.from_text(record.to_text(), record.text, "/elsewhere") is None
    )
    assert ModuleUnitRecord.from_text(record.to_text()[:-1], record.text, "/g") is None
    assert (
        ModuleUnitRecord.from_text(
            record.to_text().replace("flags\t1", "flags\ttrue"), record.text, "/g"
        )
        is None
    )


def test_unit_names_are_stable_and_distinct():
    first = ModuleUnitCompiler.unit_name("/work/app/Shapes/Shapes.btrc")
    assert first == ModuleUnitCompiler.unit_name("/work/app/Shapes/Shapes.btrc")
    assert first.startswith("unit-Shapes-")
    assert first != ModuleUnitCompiler.unit_name("/work/lib/Shapes/Shapes.btrc")


class _Workspace:
    """A private copy of the M11a fixture compiled through the public API."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.modules = root / "modules"
        shutil.copytree(FIXTURE, self.modules)
        self.cache = root / "cache"

    def edit(self, relative: str, old: str, new: str) -> None:
        path = self.modules / relative
        text = path.read_text()
        assert old in text
        path.write_text(text.replace(old, new))

    def build(self, entry: str, output: Path, monkeypatch, *, stdlib_strict=False):
        monkeypatch.setenv("BTRC_CACHE_DIR", str(self.cache))
        output.mkdir(parents=True, exist_ok=True)
        path = self.modules / entry
        result = Compiler(cache=CompilerCache()).compile(
            path.read_text(),
            str(path),
            CompilerOptions(
                units_prefix=str(output / "program"),
                module_units=True,
                stdlib_strict=stdlib_strict,
                generated_c_path=str(output / "program.c"),
            ),
        )
        assert result.failure is None, result.failure
        units = dict(zip(result.unit_names, result.c_units, strict=True))
        return result, units

    def run(self, result, output: Path) -> str:
        if C_COMPILER is None:
            pytest.skip("module-unit execution needs a C compiler")
        sources = [output / "program.c"]
        sources[0].write_text(result.c_source)
        for name, text in zip(result.unit_names, result.c_units, strict=True):
            sources.append(output / f"program.{name}.c")
            sources[-1].write_text(text)
        executable = output / "program"
        subprocess.run(
            [
                *C_COMPILER,
                "-std=c11",
                "-pedantic-errors",
                "-Wall",
                "-Wextra",
                "-Werror",
                f"-I{self.modules / 'Shapes'}",
                *map(str, sources),
                "-o",
                str(executable),
                "-lm",
                "-lpthread",
            ],
            check=True,
            capture_output=True,
            timeout=180,
        )
        return subprocess.run(
            [str(executable)], check=True, capture_output=True, text=True, timeout=30
        ).stdout


def _names(groups) -> set[str]:
    return {os.path.basename(group) for group in groups}


_SESSION_NAME = re.compile(r"\b(?:__[A-Za-z]\w*?\d+\w*|[A-Za-z]\w*_\d+)\b")
_FUNCTION_HEADER = re.compile(
    r"^[A-Za-z_][\w\s*]*?\b([A-Za-z_]\w*)\s*\([^;{}]*\)\s*\{$"
)


def _function_bodies(texts) -> dict[str, set[str]]:
    """Every function body in a program's C, independent of how it was split.

    Temporaries are numbered per lowering session and `#line` directives into
    the generated C name the file that holds them, so both are normalized away:
    what remains is the code each function runs.
    """
    bodies: dict[str, set[str]] = {}
    for text in texts:
        lines = text.split("\n")
        index = 0
        while index < len(lines):
            header = _FUNCTION_HEADER.match(lines[index])
            if header is None:
                index += 1
                continue
            end = lines.index("}", index + 1)
            body = "".join(
                line for line in lines[index + 1 : end] if not line.startswith("#line")
            )
            name = _SESSION_NAME.sub("_", header.group(1))
            bodies.setdefault(name, set()).add(
                re.sub(r"\s+", "", _SESSION_NAME.sub("_", body))
            )
            index = end + 1
    return bodies


def test_private_body_edit_relowers_only_its_group(tmp_path, monkeypatch):
    workspace = _Workspace(tmp_path)
    clean, clean_units = workspace.build(
        "CatalogMain.btrc", tmp_path / "clean", monkeypatch
    )
    assert {
        "Catalog.btrc",
        "CatalogMain.btrc",
        "Gallery.btrc",
        "Shapes.btrc",
    } <= _names(clean.module_units_lowered)
    assert not clean.module_units_reused
    assert workspace.run(clean, tmp_path / "clean") == (
        "catalog skipped empty shape of area 0\ncatalog total 15\ngallery value 1\n"
    )

    repeated, repeated_units = workspace.build(
        "CatalogMain.btrc", tmp_path / "repeat", monkeypatch
    )
    assert not repeated.module_units_lowered
    assert repeated_units == clean_units

    workspace.edit(
        "Catalog/Catalog.btrc",
        'print(f"catalog skipped {error}");',
        'print(f"catalog skip: {error}");',
    )
    edited, edited_units = workspace.build(
        "CatalogMain.btrc", tmp_path / "edit", monkeypatch
    )
    assert _names(edited.module_units_lowered) == {"Catalog.btrc"}
    changed = {
        name for name in edited_units if edited_units[name] != clean_units.get(name)
    }
    assert changed == {ModuleUnitCompiler.unit_name(edited.module_units_lowered[0])}
    assert workspace.run(edited, tmp_path / "edit").startswith(
        "catalog skip: empty shape"
    )

    # A clean build of the edited tree in a fresh cache is byte-identical.
    shutil.rmtree(workspace.cache)
    fresh, fresh_units = workspace.build(
        "CatalogMain.btrc", tmp_path / "fresh", monkeypatch
    )
    assert not fresh.module_units_reused
    assert fresh_units == edited_units
    assert fresh.c_source == edited.c_source


def test_interface_edit_and_corrupt_records_rebuild(tmp_path, monkeypatch):
    workspace = _Workspace(tmp_path)
    workspace.build("GalleryMain.btrc", tmp_path / "first", monkeypatch)
    workspace.edit(
        "Shapes/Shapes.btrc",
        "public string label() {",
        'public string title() { return "shape"; }\n\n\tpublic string label() {',
    )
    widened, _ = workspace.build("GalleryMain.btrc", tmp_path / "widened", monkeypatch)
    # The changed interface reaches its consumers, but not unrelated stdlib units.
    assert _names(widened.module_units_lowered) == {
        "Shapes.btrc",
        "Gallery.btrc",
        "GalleryMain.btrc",
    }
    assert _names(widened.module_units_reused) == {
        "Array.btrc",
        "Bytes.btrc",
        "CallSite.btrc",
        "DateTime.btrc",
        "Iterable.btrc",
        "JSON.btrc",
        "List.btrc",
        "Map.btrc",
        "Math.btrc",
        "Set.btrc",
        "StateCell.btrc",
        "StringBuilder.btrc",
        "Strings.btrc",
        "Timer.btrc",
        "Vector.btrc",
    }
    records = list(workspace.cache.glob("modules-v1/*/record.txt"))
    assert records
    for position, record in enumerate(records):
        # Truncated records and a checksum mismatch are both misses, never reuse.
        text = record.read_text()
        record.write_text(text[:-8] if position % 2 else text + "corrupt")
    rebuilt, _ = workspace.build("GalleryMain.btrc", tmp_path / "rebuilt", monkeypatch)
    assert not rebuilt.module_units_reused
    assert (
        workspace.run(rebuilt, tmp_path / "rebuilt")
        == "shape square measured 12\ngallery value 37\n"
    )


def _btrcc_build(
    btrcc, workspace: _Workspace, entry: str, output: Path
) -> tuple[dict[str, int], dict[str, str], str]:
    """Compile through the self-hosted CLI; return its unit counters and texts."""
    counters, units, primary, _ = _btrcc_build_logged(btrcc, workspace, entry, output)
    return counters, units, primary


def _btrcc_build_logged(
    btrcc,
    workspace: _Workspace,
    entry: str,
    output: Path,
    environment: dict[str, str] | None = None,
    *,
    stdlib_strict=False,
    jobs=None,
) -> tuple[dict[str, int], dict[str, str], str, str]:
    """`_btrcc_build`, also returning the compiler's diagnostic output."""
    output.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        [
            str(btrcc),
            entry,
            "-o",
            str(output / "program.c"),
            "--emit-units",
            str(output / "program"),
            "--module-units",
            *(["--stdlib-strict"] if stdlib_strict else []),
            *(["--jobs", str(jobs)] if jobs is not None else []),
        ],
        cwd=workspace.modules,
        env={
            **os.environ,
            "BTRC_HOME": str(ROOT / "src"),
            "BTRC_TIMING": "1",
            # The self-hosted cache requires a path without symbolic links.
            "BTRC_CACHE_DIR": str(workspace.cache.resolve()),
            **(environment or {}),
        },
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert result.returncode == 0, result.stderr
    counters = dict(
        (name, int(value))
        for name, value in (
            item.split(":")
            for item in result.stderr.split("module-units=", 1)[1].split()[0].split(",")
        )
    )
    units = {
        path.name: path.read_text() for path in sorted(output.glob("program.unit-*.c"))
    }
    return counters, units, (output / "program.c").read_text(), result.stderr


def _validation_records(stderr: str) -> dict[str, int]:
    """Replayed and journaled declaration counts from the timing report."""
    match = re.search(r"a-records-stored\(replayed=(\d+),journaled=(\d+)\)", stderr)
    assert match, stderr
    return {"replayed": int(match.group(1)), "journaled": int(match.group(2))}


def test_selfhost_private_body_edit_relowers_only_its_group(tmp_path, immutable_btrcc):
    if not os.environ.get("BTRC_NATIVE_HEADER_READER"):
        pytest.skip(
            "self-hosted artifact reuse needs the native header reader identity"
        )
    workspace = _Workspace(tmp_path.resolve())
    clean, clean_units, _ = _btrcc_build(
        immutable_btrcc, workspace, "CatalogMain.btrc", workspace.root / "clean"
    )
    assert clean == {"lowered": 19, "reused": 0}
    repeated, repeated_units, _ = _btrcc_build(
        immutable_btrcc, workspace, "CatalogMain.btrc", workspace.root / "repeat"
    )
    assert repeated == {"lowered": 0, "reused": 19}
    assert repeated_units == clean_units

    workspace.edit(
        "Catalog/Catalog.btrc",
        'print(f"catalog skipped {error}");',
        'print(f"catalog skip: {error}");',
    )
    edited, edited_units, edited_primary = _btrcc_build(
        immutable_btrcc, workspace, "CatalogMain.btrc", workspace.root / "edit"
    )
    assert edited == {"lowered": 1, "reused": 18}
    changed = {
        name for name in edited_units if edited_units[name] != clean_units.get(name)
    }
    assert len(changed) == 1 and next(iter(changed)).startswith("program.unit-Catalog-")

    shutil.rmtree(workspace.cache)
    fresh, fresh_units, fresh_primary = _btrcc_build(
        immutable_btrcc, workspace, "CatalogMain.btrc", workspace.root / "fresh"
    )
    assert fresh == {"lowered": 19, "reused": 0}
    assert fresh_units == edited_units
    assert fresh_primary == edited_primary


@pytest.mark.parametrize("frontend", ["python", "selfhost"])
@pytest.mark.parametrize("reverse", [False, True], ids=["forward", "reverse"])
@pytest.mark.parametrize("debug", [False, True], ids=["release", "debug"])
@pytest.mark.parametrize("change", ["delimiters", "working-directory"])
def test_module_cache_distinguishes_output_destinations(
    tmp_path, monkeypatch, request, frontend, reverse, debug, change
):
    """Debug lines belong to the resolved destination, including on cache hits."""
    if frontend == "selfhost" and os.name == "nt":
        pytest.skip("self-hosted artifact cache requires POSIX private directories")
    root = tmp_path.resolve()
    monkeypatch.chdir(root)
    source = root / "Main.btrc"
    source.write_text(
        'import "./Leaf.btrc";\nint main() { return answer() == 42 ? 0 : 1; }\n'
    )
    (root / "Leaf.btrc").write_text(
        "class Value { public int number; public Value(int number) { self.number = number; } }\n"
        "int answer() { var value = Value(42); return value.number; }\n"
    )
    prefix, middle, output = "units", "middle", "primary.c"
    configurations = [
        (root, prefix + ";output=" + middle, output),
        (root, prefix, middle + ";output=" + output),
    ]
    if change == "working-directory":
        configurations = [(root / name, prefix, output) for name in ("first", "second")]
    if reverse:
        configurations.reverse()
    btrcc = (
        request.getfixturevalue("immutable_btrcc") if frontend == "selfhost" else None
    )

    def build(configuration, cache):
        directory, prefix, output = configuration
        directory.mkdir(parents=True, exist_ok=True)
        monkeypatch.chdir(directory)
        monkeypatch.setenv("BTRC_CACHE_DIR", str(cache))
        if frontend == "python":
            result = Compiler(cache=CompilerCache()).compile(
                source.read_text(),
                str(source),
                CompilerOptions(
                    debug=debug,
                    module_units=True,
                    units_prefix=prefix,
                    generated_c_path=output,
                ),
            )
            assert result.failure is None, result.failure
            counts = (len(result.module_units_lowered), len(result.module_units_reused))
            return (
                counts,
                result.c_source,
                dict(zip(result.unit_names, result.c_units, strict=True)),
            )
        Path(prefix).parent.mkdir(parents=True, exist_ok=True)
        Path(output).parent.mkdir(parents=True, exist_ok=True)
        process = subprocess.run(
            [
                str(btrcc),
                str(source),
                "--module-units",
                "--jobs",
                "1",
                "--emit-units",
                prefix,
                "-o",
                output,
                *(["--debug"] if debug else []),
            ],
            env={**os.environ, "BTRC_HOME": str(ROOT / "src"), "BTRC_TIMING": "1"},
            capture_output=True,
            text=True,
            timeout=300,
        )
        assert process.returncode == 0, process.stderr
        match = re.search(r"module-units=lowered:(\d+),reused:(\d+)", process.stderr)
        assert match, process.stderr
        stem = Path(prefix).name + "."
        units = {
            path.name.removeprefix(stem): path.read_text()
            for path in Path(prefix).parent.glob(stem + "unit-*.c")
        }
        return (int(match[1]), int(match[2])), Path(output).read_text(), units

    first, _, _ = build(configurations[0], root / "shared-cache")
    warm, warm_primary, warm_units = build(configurations[1], root / "shared-cache")
    clean, clean_primary, clean_units = build(configurations[1], root / "fresh-cache")
    assert first == clean == (17, 0)
    assert len(warm_units) == len(clean_units) == 4
    assert warm_primary == clean_primary
    assert warm_units == clean_units
    assert warm == ((17, 0) if debug else (0, 17))
    if debug:
        assert "<btrc-generated>" not in clean_primary
        assert all("<btrc-generated>" not in text for text in clean_units.values())
        leaf_name = next(name for name in clean_units if name.startswith("unit-Leaf-"))
        directory, prefix, _output = configurations[1]
        leaf_path = directory / f"{prefix}.{leaf_name.removesuffix('.c')}.c"
        resets = re.findall(r'#line (\d+) "([^"\n]+)"', clean_units[leaf_name])
        assert any(path == str(leaf_path) for _line, path in resets)


def test_selfhost_unchanged_groups_replay_validation_records(tmp_path, immutable_btrcc):
    """Stage B: a body edit validates only its group; the others replay their
    records, and the build matches a fresh one byte for byte. Verify mode then
    validates everything live and requires every record to agree."""
    if not os.environ.get("BTRC_NATIVE_HEADER_READER"):
        pytest.skip(
            "self-hosted artifact reuse needs the native header reader identity"
        )
    workspace = _Workspace(tmp_path.resolve())
    _, clean_units, _, clean_log = _btrcc_build_logged(
        immutable_btrcc, workspace, "CatalogMain.btrc", workspace.root / "clean"
    )
    clean = _validation_records(clean_log)
    assert clean["replayed"] == 0 and clean["journaled"] > 0

    workspace.edit(
        "Catalog/Catalog.btrc",
        'print(f"catalog skipped {error}");',
        'print(f"catalog skip: {error}");',
    )
    _, edited_units, edited_primary, edited_log = _btrcc_build_logged(
        immutable_btrcc, workspace, "CatalogMain.btrc", workspace.root / "edit"
    )
    edited = _validation_records(edited_log)
    assert edited["replayed"] > 0 and edited["journaled"] > 0
    assert edited["replayed"] + edited["journaled"] == clean["journaled"]

    workspace.edit(
        "Catalog/Catalog.btrc",
        'print(f"catalog skip: {error}");',
        'print(f"catalog skip - {error}");',
    )
    _, _, _, verified_log = _btrcc_build_logged(
        immutable_btrcc,
        workspace,
        "CatalogMain.btrc",
        workspace.root / "verify",
        {"BTRC_VERIFY_VALIDATION_RECORDS": "1"},
    )
    assert _validation_records(verified_log) == {
        "replayed": 0,
        "journaled": clean["journaled"],
    }

    workspace.edit(
        "Catalog/Catalog.btrc",
        'print(f"catalog skip - {error}");',
        'print(f"catalog skip: {error}");',
    )
    shutil.rmtree(workspace.cache)
    _, fresh_units, fresh_primary, _ = _btrcc_build_logged(
        immutable_btrcc, workspace, "CatalogMain.btrc", workspace.root / "fresh"
    )
    assert fresh_units == edited_units
    assert fresh_primary == edited_primary
    assert clean_units.keys() == fresh_units.keys()


def test_selfhost_generation_references_stored_units(tmp_path, immutable_btrcc):
    """A stored generation names the module units the store already holds
    instead of copying their text; a referenced unit whose bytes changed makes
    the generation a miss, and the rebuild emits the same program."""
    if not os.environ.get("BTRC_NATIVE_HEADER_READER"):
        pytest.skip(
            "self-hosted artifact reuse needs the native header reader identity"
        )
    workspace = _Workspace(tmp_path.resolve())
    output = workspace.root / "out"
    output.mkdir()

    def build() -> tuple[str, dict[str, str], str]:
        result = subprocess.run(
            [
                str(immutable_btrcc),
                "CatalogMain.btrc",
                "-o",
                str(output / "program.c"),
                "--emit-units",
                str(output / "program"),
                "--module-units",
            ],
            cwd=workspace.modules,
            env={
                **os.environ,
                "BTRC_HOME": str(ROOT / "src"),
                "BTRC_TIMING": "1",
                "BTRC_CACHE_DIR": str(workspace.cache.resolve()),
            },
            capture_output=True,
            text=True,
            timeout=300,
        )
        assert result.returncode == 0, result.stderr
        units = {
            path.name: path.read_text()
            for path in sorted(output.glob("program.unit-*.c"))
        }
        return result.stderr, units, (output / "program.c").read_text()

    first_log, first_units, first_primary = build()
    assert "artifact-hit=" not in first_log
    manifest_path = next(workspace.cache.glob("selfhost-artifacts-v1/*/manifest.json"))
    manifest = json.loads(manifest_path.read_text())
    assert manifest["schema"] == 2
    referenced = [
        index for index, reference in enumerate(manifest["units"]) if reference
    ]
    assert referenced, manifest
    assert all(
        not (manifest_path.parent / f"part-{index}").exists() for index in referenced
    )

    hit_log, hit_units, hit_primary = build()
    assert "artifact-hit=" in hit_log
    assert (hit_units, hit_primary) == (first_units, first_primary)

    digest = manifest["hashes"][referenced[-1]]
    stored = [
        path
        for path in workspace.cache.glob("modules-v1/*/unit.c")
        if hashlib.sha256(path.read_bytes()).hexdigest() == digest
    ]
    assert stored
    for path in stored:
        path.write_text(path.read_text() + "/* changed */\n")
    miss_log, miss_units, miss_primary = build()
    assert "artifact-hit=" not in miss_log
    assert (miss_units, miss_primary) == (first_units, first_primary)


AUDIO = ROOT / "tests" / "native" / "audio"


@pytest.mark.skipif(
    sys.platform != "darwin", reason="CoreAudio is available only on macOS"
)
def test_realtime_proofs_cross_units_into_native_adapters(
    compiler: str, tmp_path, request
):
    """A realtime root proves through another unit's native callback adapter.

    The adapter's unit publishes its native callee as realtime-safe; the proof
    rooted in a different unit must accept it, as whole-program lowering does.
    """
    if not os.environ.get("BTRC_NATIVE_SYSROOT") or not os.environ.get(
        "BTRC_NATIVE_TARGET"
    ):
        pytest.skip("CoreAudio units need the native SDK environment")
    prefix = tmp_path / "program"
    source = fault_package(tmp_path / "package", "CoreAudioUnitConformance.btrc")
    arguments = [
        "--strict-imports",
        "--target",
        "macos-arm64",
        str(source),
        "-o",
        f"{prefix}.c",
        "--emit-units",
        str(prefix),
        "--module-units",
    ]
    data_root = audio_provider_data_root((tmp_path / "btrc-home").resolve())
    if compiler == "python":
        command = [
            sys.executable,
            "-m",
            "tests.harness.gui",
            "provider",
            str(data_root),
            *arguments,
        ]
    else:
        command = [str(request.getfixturevalue("immutable_btrcc")), *arguments]
    environment = {
        **os.environ,
        "BTRC_HOME": str(data_root),
        # The self-hosted cache requires a path without symbolic links.
        "BTRC_CACHE_DIR": str((tmp_path / "cache").resolve()),
    }
    completed = subprocess.run(
        command, cwd=ROOT, env=environment, capture_output=True, text=True, timeout=300
    )
    assert completed.returncode == 0, completed.stderr
    units = sorted(tmp_path.glob("program.unit-*.c"))
    assert len(units) > 1
    # A unit includes a native binding header only when its C names something
    # the header declares, so the units' include sets differ; the link below
    # proves each unit still has every header it needs.
    includes = [
        frozenset(re.findall(r'^#include "([^"]+)"', unit.read_text(), re.M))
        for unit in units
    ]
    assert len(set(includes)) > 1
    host = {
        key: value
        for key, value in os.environ.items()
        if key not in {"DEVELOPER_DIR", "SDKROOT"}
    }
    executable = tmp_path / "program"
    built = subprocess.run(
        [
            "/usr/bin/clang",
            "-std=c11",
            "-O2",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-pedantic-errors",
            "-isysroot",
            os.environ["BTRC_NATIVE_SYSROOT"],
            "-target",
            os.environ["BTRC_NATIVE_TARGET"],
            "-include",
            str(AUDIO / "UnitFaults.h"),
            f"{prefix}.c",
            *map(str, units),
            str(AUDIO / "UnitFaults.c"),
            "-framework",
            "CoreAudio",
            "-framework",
            "CoreFoundation",
            "-framework",
            "AudioToolbox",
            "-o",
            str(executable),
        ],
        env=host,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert built.returncode == 0, built.stderr
    ran = subprocess.run(
        [str(executable)], env=host, capture_output=True, text=True, timeout=30
    )
    assert ran.returncode == 0, ran.stderr
    assert (
        ran.stdout
        == "PASS: BTRC CoreAudio unit preserves samples, clocks and retryable ownership\n"
    )


@dataclass(frozen=True)
class _NativeAdapters:
    """The generated unit a native project links, and adapters only it defines."""

    unit: str
    linker: str
    symbols: tuple[str, ...]


@pytest.fixture
def objective_c_units_project(native_project):
    """A class, a category of it and an AppKit constant from three binding modules.

    Each binding module is its own compilation group, so each would lower its
    own Objective-C adapters if a group owned them.
    """
    source, _sdk, _triple = native_project
    root = source.parent.parent
    (root / "Foundation.h").unlink()
    (source.parent / "Foundation.btrc").unlink()
    (root / "Base.h").write_text(
        "#pragma once\n#import <Foundation/Foundation.h>\n@interface NativeWidget : NSObject\n- (long)baseValue;\n@end\n",
        encoding="utf-8",
    )
    (root / "Extra.h").write_text(
        '#pragma once\n#import "Base.h"\n@interface NativeWidget (Extra)\n- (long)offsetValue:(long)value;\n@end\n',
        encoding="utf-8",
    )
    (root / "Modal.h").write_text(
        "#pragma once\n#import <AppKit/AppKit.h>\n", encoding="utf-8"
    )
    (root / "Native.m").write_text(
        '#import "Extra.h"\n@implementation NativeWidget\n- (long)baseValue { return 11; }\n@end\n'
        "@implementation NativeWidget (Extra)\n- (long)offsetValue:(long)value { return self.baseValue + value; }\n@end\n",
        encoding="utf-8",
    )
    manifest = 'manifest-version = 1\n[package]\nname = "nativeModuleUnits"\n'
    for module, header, symbols in (
        ("Alpha", "Base.h", ["+[NativeWidget new]", "-[NativeWidget baseValue]"]),
        (
            "Beta",
            "Extra.h",
            ["-[NativeWidget baseValue]", "-[NativeWidget offsetValue:]"],
        ),
        ("Gamma", "Modal.h", ["NSModalResponseOK"]),
    ):
        manifest += (
            f'[[native.bindings]]\nmodule = "{module}"\nheader = "{header}"\nlanguage = "objective-c"\n'
            f'standard = "c11"\nos = ["macos"]\nsymbols = {json.dumps(symbols)}\n'
        )
        (source.parent / f"{module}.btrc").write_text(
            "// Selected native declarations.\n", encoding="utf-8"
        )
    manifest += (
        '[[native.sources]]\npath = "Native.m"\nlanguage = "objective-c"\nstandard = "c11"\n'
        '[[native.frameworks]]\nname = "Foundation"\n[[native.frameworks]]\nname = "AppKit"\n'
    )
    (root / "btrc.toml").write_text(manifest, encoding="utf-8")
    source.write_text(
        "import ./Alpha.btrc;\nimport ./Beta.btrc;\nimport ./Gamma.btrc;\nint main() {\n"
        "\tvar widget = NativeWidget.new(); if (widget == null) { return 1; }\n"
        "\tif (widget.baseValue() != 11L || widget.offsetValue(7L) != 18L) { return 2; }\n"
        "\tif (NSModalResponseOK != 1L) { return 3; }\n"
        "\trelease widget; return 0;\n}\n",
        encoding="utf-8",
    )
    return source, _NativeAdapters(
        "ObjectiveCAdapters",
        "c",
        (
            "__btrc_objc_NativeWidget_retain",
            "__btrc_objc_NativeWidget_offsetValue",
            "__btrc_objc_address_NSModalResponseOK",
        ),
    )


@pytest.fixture
def cxx_units_project(pugixml_project):
    """pugixml's C++ owners, whose initializer outcome class the importer writes."""
    source, _sdk, _triple = pugixml_project
    return source, _NativeAdapters(
        "CxxAdapters",
        "c++",
        ("__btrc_cxx_PugiDocument_load_buffer", "__btrc_cxx_PugiNode_name"),
    )


def _native_unit_plan(
    command: list[str], source: Path, output: Path, *, module_units: bool
) -> dict:
    """Compile `source` through a compiler CLI; return its link plan with unit paths made relative."""
    output.mkdir(parents=True)
    completed = subprocess.run(
        [
            *command,
            "--no-cache",
            "--no-stdlib",
            "--strict-imports",
            "--target",
            "macos-arm64" if platform.machine() == "arm64" else "macos-x86_64",
            str(source),
            "-o",
            str(output / "program.c"),
            "--emit-units",
            str(output / "program"),
            "--emit-link-plan",
            str(output / "program.link.json"),
            *(["--module-units", "--jobs", "2"] if module_units else []),
        ],
        cwd=ROOT,
        env={**os.environ, "BTRC_HOME": str(ROOT / "src"), "PYTHONPATH": str(ROOT)},
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert completed.returncode == 0, completed.stderr
    plan = json.loads((output / "program.link.json").read_text(encoding="utf-8"))
    units = [
        Path(path) if Path(path).is_absolute() else ROOT / path
        for path in plan.get("emitted-units", [])
    ]
    # Each digest is this compiler's own C for that unit, and the two
    # compilers' unit bodies still differ (docs/design/compiler-parity.md), so
    # the digests are checked against the files here and left out of the plan.
    digests = plan.pop("emitted-unit-digests", None)
    if digests is not None:
        assert digests == [
            hashlib.sha256(unit.read_bytes()).hexdigest() for unit in units
        ]
    plan["emitted-units"] = [unit.name for unit in units]
    return plan


def _native_command(compiler: str, request) -> list[str]:
    if compiler == "python":
        return [sys.executable, "-m", "src.compiler.python.main"]
    return [str(request.getfixturevalue("immutable_btrcc"))]


@pytest.mark.parametrize("project", ["objective_c_units_project", "cxx_units_project"])
def test_module_unit_link_plans_carry_native_adapters(
    compiler: str, project: str, tmp_path, request
):
    """A module-unit build links the same adapter units as a whole-program build.

    The adapters belong to the program unit wherever their binding module
    is, so the plan names the generated Objective-C or C++ unit and its
    linker, every C unit only calls the adapters, and the program links.
    """
    source, expected = request.getfixturevalue(project)
    source = source.resolve()
    command = _native_command(compiler, request)
    whole = _native_unit_plan(command, source, tmp_path / "whole", module_units=False)
    plan = _native_unit_plan(command, source, tmp_path / "module", module_units=True)
    assert [unit["name"] for unit in plan.get("generated-units", [])] == [expected.unit]
    assert plan["linker-language"] == whole["linker-language"] == expected.linker
    assert plan["generated-units"] == whole["generated-units"]
    adapters = plan["generated-units"][0]["source"]
    units = [
        tmp_path / "module" / "program.c",
        *(tmp_path / "module" / name for name in plan["emitted-units"]),
    ]
    for symbol in expected.symbols:
        # A definition opens at column zero with its linkage and return type; a
        # call never does.
        definition = re.compile(
            rf'^(?:extern "C" )?[A-Za-z_][\w \t*]*\b{symbol}\([^;\n]*\)\s*\{{', re.M
        )
        assert definition.search(adapters), symbol
        assert not any(
            definition.search(unit.read_text(encoding="utf-8")) for unit in units
        ), symbol
    environment = apple_environment()

    def run(command, **kwargs):
        flags = ["-O1"] if command[0].endswith(("clang", "clang++")) else []
        return subprocess.run(
            [command[0], *flags, *command[1:]],
            env=apple_environment(kwargs.pop("env", environment)),
            **kwargs,
        )

    executable = tmp_path / "module" / "program"
    NativePlanBuilder(runner=run).build(
        plan_path=tmp_path / "module" / "program.link.json",
        generated_c=tmp_path / "module" / "program.c",
        output=executable,
        cc="/usr/bin/clang",
        cxx="/usr/bin/clang++",
        jobs=2,
    )
    ran = subprocess.run(
        [str(executable)], env=environment, capture_output=True, text=True, timeout=30
    )
    assert ran.returncode == 0, (ran.stdout, ran.stderr)
    assert not ran.stderr


@pytest.mark.parametrize("project", ["objective_c_units_project", "cxx_units_project"])
def test_module_unit_link_plans_match_across_compilers(project: str, tmp_path, request):
    """Both compilers give native declarations to the program unit, so their
    module-unit link plans name the same units, adapters and linker."""
    source, _expected = request.getfixturevalue(project)
    source = source.resolve()
    plans = {
        compiler: _native_unit_plan(
            _native_command(compiler, request),
            source,
            tmp_path / compiler,
            module_units=True,
        )
        for compiler in ("python", "btrc")
    }
    assert plans["python"] == plans["btrc"]


_ENUM_PROGRAM = {
    "Kinds.btrc": (
        "enum Shade { Light, Dark };\n\n"
        "enum class Mark {\n\tHit(int points),\n\tMiss\n}\n\n"
        "interface IShaded {\n\tShade shade();\n}\n"
    ),
    "Main.btrc": (
        "import ./Kinds.btrc;\n\n"
        "int main() {\n"
        "\tShade value = Shade.Dark;\n"
        "\tMark mark = Mark.Hit(3);\n"
        "\tprint(value.toString());\n"
        "\tprint(mark.toString());\n"
        "\treturn 0;\n"
        "}\n"
    ),
}


def test_enum_functions_belong_to_the_enums_unit(tmp_path, request):
    """An enum's `_toString` and variant constructors have program-wide names,
    so the enum's group defines them once with external linkage and every
    other unit declares them, in both compilers, even when only another
    group calls them (the declaring group then keeps a unit of its own)."""
    source = (tmp_path / "program").resolve()
    source.mkdir()
    for name, text in _ENUM_PROGRAM.items():
        (source / name).write_text(text)
    units: dict[str, dict[str, str]] = {}
    for compiler in ("python", "btrc"):
        output = tmp_path.resolve() / compiler
        output.mkdir()
        completed = subprocess.run(
            [
                *_native_command(compiler, request),
                "Main.btrc",
                "-o",
                str(output / "p.c"),
                "--emit-units",
                str(output / "p"),
                "--module-units",
                "--jobs",
                "1",
            ],
            cwd=source,
            env={
                **os.environ,
                "BTRC_HOME": str(ROOT / "src"),
                "PYTHONPATH": str(ROOT),
                "BTRC_CACHE_DIR": str(output / "cache"),
            },
            capture_output=True,
            text=True,
            timeout=300,
        )
        assert completed.returncode == 0, completed.stderr
        units[compiler] = {
            path.name: path.read_text() for path in sorted(output.glob("p*.c"))
        }
    assert sorted(units["python"]) == sorted(units["btrc"])
    kinds = ModuleUnitCompiler.unit_name(str(source / "Kinds.btrc"))
    main = ModuleUnitCompiler.unit_name(str(source / "Main.btrc"))
    for compiler, texts in units.items():
        assert f"p.{kinds}.c" in texts, compiler
        for symbol in ("Shade_toString", "Mark_toString", "Mark_Hit"):
            definition = re.compile(
                rf"^(static )?[A-Za-z_][\w \t*]*\b{symbol}\([^;\n]*\)\s*\{{", re.M
            )
            defining = [name for name, text in texts.items() if definition.search(text)]
            assert defining == [f"p.{kinds}.c"], (compiler, symbol, defining)
            assert not definition.search(texts[f"p.{kinds}.c"]).group(1), (
                compiler,
                symbol,
            )
            assert re.search(
                rf"^[^\n]*\b{symbol}\([^;\n]*\);$", texts[f"p.{main}.c"], re.M
            ), (compiler, symbol)
    if C_COMPILER is None:
        return
    for compiler in units:
        output = tmp_path.resolve() / compiler
        sources = sorted(str(path) for path in output.glob("p*.c"))
        executable = output / "program"
        subprocess.run(
            [
                *C_COMPILER,
                "-std=c11",
                "-pedantic-errors",
                "-Wall",
                "-Wextra",
                "-Werror",
                *sources,
                "-o",
                str(executable),
            ]
            + ["-lm", "-lpthread"],
            check=True,
            capture_output=True,
            timeout=180,
        )
        ran = subprocess.run(
            [str(executable)], capture_output=True, text=True, timeout=30
        )
        assert ran.returncode == 0 and ran.stdout == "Dark\nHit\n", (compiler, ran)


@pytest.mark.parametrize("rich", [False, True], ids=["plain", "rich"])
def test_module_enum_declarations_match_their_owning_group_order(
    tmp_path, request, rich
):
    if C_COMPILER is None:
        pytest.skip("module-unit execution needs a C compiler")
    sanitizer = require_sanitizers(tmp_path)
    source = tmp_path / "source"
    source.mkdir()
    if rich:
        shared = "enum class SharedKind { Value(int amount), Empty }\n"
        local = """
            enum class LocalKind { Mark(int amount), Missing }
            int main() {
                SharedKind shared = SharedKind.Value(5);
                LocalKind local = LocalKind.Mark(7);
                print(shared.toString());
                print(local.toString());
                print(shared.data.Value.amount + local.data.Mark.amount);
                return 0;
            }
        """
        expected = "Value\nMark\n12\n"
    else:
        shared = "enum SharedKind { low = 3, high = low + 2 };\n"
        local = """
            enum LocalKind { first = 6, here = first + 1 };
            int main() {
                SharedKind shared = SharedKind.high;
                LocalKind local = LocalKind.here;
                print(shared.toString());
                print(local.toString());
                print((int)shared + (int)local);
                return 0;
            }
        """
        expected = "high\nhere\n12\n"
    (source / "Shared.btrc").write_text(shared)
    (source / "Main.btrc").write_text("import ./Shared.btrc;\n" + local)
    declarations = {}
    enum_pattern = (
        r"^typedef enum ((?:SharedKind|LocalKind)(?:_Tag)?) \{\n([^{}]*)^\} \1;"
    )
    for compiler in ("python", "btrc"):
        output = tmp_path / compiler
        output.mkdir()
        completed = subprocess.run(
            [
                *_native_command(compiler, request),
                str(source / "Main.btrc"),
                "--no-cache",
                "--strict-imports",
                "--module-units",
                "--jobs",
                "1",
                "--emit-units",
                str(output / "program"),
                "-o",
                str(output / "program.c"),
            ],
            cwd=ROOT,
            env={**os.environ, "BTRC_HOME": str(ROOT / "src"), "PYTHONPATH": str(ROOT)},
            capture_output=True,
            text=True,
            timeout=300,
        )
        assert completed.returncode == 0, completed.stderr
        sources = sorted(output.glob("*.c"))
        main_unit = next(path for path in sources if ".unit-Main-" in path.name)
        declarations[compiler] = re.findall(enum_pattern, main_unit.read_text(), re.M)
        suffix = "_Tag" if rich else ""
        assert [name for name, _body in declarations[compiler]] == [
            f"LocalKind{suffix}",
            f"SharedKind{suffix}",
        ]
        shared_unit = next(path for path in sources if ".unit-Shared-" in path.name)
        shared_declarations = re.findall(enum_pattern, shared_unit.read_text(), re.M)
        assert shared_declarations == [declarations[compiler][1]]
        for mode in ("strict", "sanitized"):
            native_compiler = sanitizer.command if mode == "sanitized" else C_COMPILER
            flags = (
                ["-O1", "-fsanitize=address,undefined", "-fno-omit-frame-pointer"]
                if mode == "sanitized"
                else ["-O2"]
            )
            environment = sanitizer.environment if mode == "sanitized" else None
            executable = output / mode
            built = subprocess.run(
                [
                    *native_compiler,
                    "-std=c11",
                    "-pedantic-errors",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    *flags,
                    *map(str, sources),
                    "-lm",
                    "-lpthread",
                    "-o",
                    str(executable),
                ],
                env=environment,
                capture_output=True,
                text=True,
                timeout=180,
            )
            assert built.returncode == 0, built.stderr
            ran = subprocess.run(
                [str(executable)],
                env=sanitizer_environment(sanitizer) if mode == "sanitized" else None,
                capture_output=True,
                text=True,
                timeout=30,
            )
            assert ran.returncode == 0 and ran.stdout == expected, (compiler, mode, ran)
    assert declarations["python"] == declarations["btrc"]


def _cli_units(
    command: list[str], workspace: _Workspace, entry: str, output: Path, jobs: int
) -> dict[str, str]:
    """Compile `entry` through a compiler CLI with `jobs` workers; return every emitted C file."""
    output.mkdir(parents=True, exist_ok=True)
    completed = subprocess.run(
        [
            *command,
            entry,
            "-o",
            str(output / "program.c"),
            "--emit-units",
            str(output / "program"),
            "--module-units",
            "--jobs",
            str(jobs),
        ],
        cwd=workspace.modules,
        env={
            **os.environ,
            "BTRC_HOME": str(ROOT / "src"),
            "PYTHONPATH": str(ROOT),
            "BTRC_CACHE_DIR": str((output / "cache").resolve()),
        },
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert completed.returncode == 0, completed.stderr
    return {path.name: path.read_text() for path in sorted(output.glob("program*.c"))}


def test_worker_counts_emit_identical_units(compiler: str, tmp_path, request):
    """One worker and several forked workers run the same schedule to the same C."""
    if compiler == "python":
        command = [sys.executable, "-m", "src.compiler.python.main"]
    else:
        command = [str(request.getfixturevalue("immutable_btrcc"))]
    workspace = _Workspace(tmp_path.resolve())
    single = _cli_units(
        command, workspace, "CatalogMain.btrc", workspace.root / "single", 1
    )
    forked = _cli_units(
        command, workspace, "CatalogMain.btrc", workspace.root / "forked", 3
    )
    assert len(single) > 3
    # Debug-free output never names its directory, so the files compare directly.
    assert forked == single


@dataclass
class _TimedBuild:
    """One CLI module-unit compile's owner pid, timing lines and units."""

    pid: int
    owner: list[str]
    workers: list[str]
    stderr: str
    units: dict[str, str]


def _timed_cli_build(
    command: list[str],
    workspace: _Workspace,
    output: Path,
    jobs: int | None,
    *,
    timing: bool = True,
    cache: Path | None = None,
) -> _TimedBuild:
    """Compile CatalogMain through a compiler CLI, with BTRC_TIMING set or unset."""
    output.mkdir(parents=True, exist_ok=True)
    environment = {
        **os.environ,
        "BTRC_HOME": str(ROOT / "src"),
        "PYTHONPATH": str(ROOT),
        "BTRC_CACHE_DIR": str((cache or output / "cache").resolve()),
    }
    environment.pop("BTRC_TIMING", None)
    if timing:
        environment["BTRC_TIMING"] = "1"
    process = subprocess.Popen(
        [
            *command,
            "CatalogMain.btrc",
            "-o",
            str(output / "program.c"),
            "--emit-units",
            str(output / "program"),
            "--module-units",
            *(["--jobs", str(jobs)] if jobs is not None else []),
        ],
        cwd=workspace.modules,
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    _stdout, stderr = process.communicate(timeout=300)
    assert process.returncode == 0, stderr
    lines = stderr.splitlines()
    return _TimedBuild(
        process.pid,
        [line for line in lines if re.match(r"^(btrcpy|btrcc) timing: ", line)],
        [line for line in lines if re.match(r"^(btrcpy|btrcc) worker timing: ", line)],
        stderr,
        {path.name: path.read_text() for path in sorted(output.glob("program*.c"))},
    )


def _timing_command(compiler: str, request) -> list[str]:
    if compiler == "python":
        return [sys.executable, "-m", "src.compiler.python.main"]
    return [str(request.getfixturevalue("immutable_btrcc"))]


def _python_lowered_groups(workspace: _Workspace, output: Path) -> int:
    """How many groups a cold module-unit build of CatalogMain lowers."""
    path = workspace.modules / "CatalogMain.btrc"
    result = Compiler(cache=CompilerCache()).compile(
        path.read_text(),
        str(path),
        CompilerOptions(
            units_prefix=str(output / "program"), module_units=True, use_cache=False
        ),
    )
    assert result.failure is None, result.failure
    return len(result.module_units_lowered)


def test_forked_workers_report_timing_through_the_owner(
    compiler: str, tmp_path, request
):
    """A forked pool's workers each send the owner a report it prints last.

    The owner's line comes first and is unchanged, so `tests.benchmarks.perf` sums only
    the owner's phases; every worker reports once, from its own process, with
    no owner-only token, and together the workers lowered every group.
    """
    from tests.benchmarks import perf

    workspace = _Workspace(tmp_path.resolve())
    build = _timed_cli_build(
        _timing_command(compiler, request), workspace, workspace.root / "cold", 2
    )
    assert len(build.owner) == 1
    assert build.stderr.splitlines().index(build.owner[0]) < min(
        build.stderr.splitlines().index(line) for line in build.workers
    )
    owner = build.owner[0]
    if compiler == "python":
        count = 2
        lowered = _python_lowered_groups(workspace, workspace.root / "probe")
    else:
        count = int(re.search(r"\bmodule-unit-workers=(\d+)", owner).group(1))
        lowered = int(re.search(r"\bmodule-units=lowered:(\d+)", owner).group(1))
    assert count == 2
    assert len(build.workers) == count
    fields = [
        dict(item.partition("=")[::2] for item in line.split(": ", 1)[1].split())
        for line in build.workers
    ]
    assert sorted(int(field["worker"]) for field in fields) == list(range(count))
    pids = {int(field["pid"]) for field in fields}
    assert len(pids) == count and build.pid not in pids
    requests = [
        dict(entry.split(":") for entry in field["requests"].split(","))
        for field in fields
    ]
    assert all(set(entry) == {"lower", "realtime", "finish"} for entry in requests)
    assert sum(int(entry["lower"]) for entry in requests) == lowered
    for line in build.workers:
        assert "w-wait=" in line
        for token in (
            "grammar=",
            "analyze=",
            "u-plan=",
            "module-units=",
            "a-records-stored(",
            "artifact-hit=",
        ):
            assert token not in line
        if compiler == "btrc":
            assert "l-setup=" in line and "w-reply=" in line

    # `phase_times` cannot yet read btrcc's `a-records-stored(...)=` counter,
    # whose name holds an `=`; that token is the owner's either way.
    def summable(text: str) -> str:
        return re.sub(r"\S*\(\S*", "", text)

    assert perf.phase_times(summable(build.stderr)) == perf.phase_times(summable(owner))
    assert sorted(perf.worker_phase_times(build.stderr)) == list(range(count))
    # The owner reaps each worker and appends what that process used, last:
    # CPU time in microseconds and peak resident memory in KiB on every host.
    for line in build.workers:
        assert re.search(r" usage=user:\d+us,sys:\d+us,maxrss:\d+KiB$", line), line
    usage = perf.worker_usage(build.stderr)
    assert sorted(usage) == list(range(count))
    for used in usage.values():
        assert used["user"] + used["sys"] > 0
        # A worker's peak is at most hundreds of megabytes; the same figure
        # read in bytes would pass 16 GiB.
        assert 1024 <= used["maxrss_kib"] < 16 * 1024 * 1024


def test_inline_and_incremental_builds_print_no_worker_timing(
    compiler: str, tmp_path, request
):
    """Where the owner is the only worker its time is already the owner's."""
    command = _timing_command(compiler, request)
    workspace = _Workspace(tmp_path.resolve())
    inline = _timed_cli_build(command, workspace, workspace.root / "inline", 1)
    assert len(inline.owner) == 1 and not inline.workers
    assert not re.search(r"\bw-", inline.owner[0])
    assert "usage=" not in inline.stderr
    cache = workspace.root / "cache"
    _timed_cli_build(command, workspace, workspace.root / "cold", 2, cache=cache)
    # Timing keeps the artifact cache on in both compilers, so a no-op
    # rebuild of the same outputs is a hit, and both mark it.
    again = _timed_cli_build(
        command, workspace, workspace.root / "cold", 2, cache=cache
    )
    assert len(again.owner) == 1 and not again.workers
    assert re.search(r"\bartifact-hit=\d+us", again.owner[0]), again.owner[0]
    warm = _timed_cli_build(command, workspace, workspace.root / "warm", 2, cache=cache)
    assert len(warm.owner) == 1 and not warm.workers
    workspace.edit(
        "Catalog/Catalog.btrc",
        'print(f"catalog skipped {error}");',
        'print(f"catalog skip: {error}");',
    )
    edited = _timed_cli_build(
        command, workspace, workspace.root / "edited", 2, cache=cache
    )
    assert len(edited.owner) == 1 and not edited.workers


def test_default_worker_count_is_one_per_online_cpu_up_to_four(
    compiler: str, tmp_path, request
):
    """Without --jobs both compilers start the same pool: one worker per
    online CPU, at most four, and never more than the groups to lower."""
    workspace = _Workspace(tmp_path.resolve())
    build = _timed_cli_build(
        _timing_command(compiler, request), workspace, workspace.root / "cold", None
    )
    lowered = _python_lowered_groups(workspace, workspace.root / "probe")
    expected = min(os.sysconf("SC_NPROCESSORS_ONLN"), 4, lowered)
    assert len(build.workers) == (expected if expected > 1 else 0), build.stderr
    if compiler == "btrc":
        assert f"module-unit-workers={max(expected, 1)}" in build.owner[0]


def test_worker_timing_never_changes_the_units(compiler: str, tmp_path, request):
    """Without BTRC_TIMING nothing is reported, and the units are the same."""
    command = _timing_command(compiler, request)
    workspace = _Workspace(tmp_path.resolve())
    quiet = _timed_cli_build(
        command, workspace, workspace.root / "quiet", 2, timing=False
    )
    assert "timing:" not in quiet.stderr
    timed = _timed_cli_build(command, workspace, workspace.root / "timed", 2)
    assert timed.workers
    assert quiet.units == timed.units


def test_native_includes_are_include_once_blocks(compiler: str, tmp_path, request):
    """A module unit wraps each native include in a guard named for its header,
    so a precompiled prelude that already included it leaves the unit's copy
    out; system includes stay bare."""
    import hashlib

    if compiler == "python":
        command = [sys.executable, "-m", "src.compiler.python.main"]
    else:
        command = [str(request.getfixturevalue("immutable_btrcc"))]
    workspace = _Workspace(tmp_path.resolve())
    units = _cli_units(
        command, workspace, "CatalogMain.btrc", workspace.root / "out", 1
    )
    guard = "BTRC_INCLUDE_" + hashlib.sha256(b"ShapeScale.h").hexdigest()[:16].upper()
    block = f'#ifndef {guard}\n#define {guard}\n#include "ShapeScale.h"\n#endif\n'
    including = [text for text in units.values() if '#include "ShapeScale.h"' in text]
    assert including
    assert all(
        text.count('#include "ShapeScale.h"') == text.count(block) == 1
        for text in including
    )
    assert all(
        "BTRC_INCLUDE_" not in line
        for text in units.values()
        for line in text.split("\n")
        if "<" in line
    )


_CYCLE_PROGRAM = {
    "Model/Node.btrc": """import Library.Core.Collections.Vector;

int nodeCount = 0;

class Node {
	public int id;
	public Vector<Node> children;

	public Node(int id) {
		self.id = id;
		self.children = {};
		nodeCount++;
	}

	public void __del__() { nodeCount--; }
}
""",
    "Build.btrc": """import Library.Core.Collections.Vector;
import ./Model/Node.btrc;

int buildCycle() {
	Vector<Node> roots = [];
	Node a = new Node(1);
	Node b = new Node(2);
	a.children.push(b);
	b.children.push(a);
	roots.push(a);
	return roots.length;
}
""",
    "Main.btrc": """import ./Build.btrc;
import ./Model/Node.btrc;

int main() {
	int built = buildCycle();
	print(f"{built} {nodeCount}");
	return 0;
}
""",
}


def test_module_units_emit_the_whole_program_functions(
    compiler: str, tmp_path, request
):
    """A unit that uses a specialization another unit owns keeps its cycle visitor.

    `Build` holds a `Vector<Node>` whose specialization it does not lower; the
    descriptor it builds must still name the visitor, as a whole-program build
    does, so every function body matches and the cycle is reclaimed.
    """
    if compiler == "python":
        command = [sys.executable, "-m", "src.compiler.python.main"]
    else:
        command = [str(request.getfixturevalue("immutable_btrcc"))]
    source = (tmp_path / "program").resolve()
    for name, text in _CYCLE_PROGRAM.items():
        (source / name).parent.mkdir(parents=True, exist_ok=True)
        (source / name).write_text(text)

    def build(output: Path, *mode: str) -> list[Path]:
        output.mkdir(parents=True)
        completed = subprocess.run(
            [
                *command,
                "Main.btrc",
                "-o",
                str(output / "p.c"),
                "--emit-units",
                str(output / "p"),
                *mode,
            ],
            cwd=source,
            env={
                **os.environ,
                "BTRC_HOME": str(ROOT / "src"),
                "PYTHONPATH": str(ROOT),
                "BTRC_CACHE_DIR": str(output / "cache"),
            },
            capture_output=True,
            text=True,
            timeout=300,
        )
        assert completed.returncode == 0, completed.stderr
        return sorted(output.glob("p*.c"))

    whole = build(tmp_path.resolve() / "whole")
    units = build(tmp_path.resolve() / "units", "--module-units", "--jobs", "2")
    bodies = _function_bodies(path.read_text() for path in units)
    assert "buildCycle" in bodies
    assert bodies == _function_bodies(path.read_text() for path in whole)
    if C_COMPILER is None:
        pytest.skip("module-unit execution needs a C compiler")
    executable = tmp_path / "units" / "program"
    subprocess.run(
        [
            *C_COMPILER,
            "-std=c11",
            *map(str, units),
            "-o",
            str(executable),
            "-lm",
            "-lpthread",
        ],
        check=True,
        capture_output=True,
        timeout=180,
    )
    ran = subprocess.run(
        [str(executable)], check=True, capture_output=True, text=True, timeout=30
    )
    assert ran.stdout == "1 0\n"


_DEFINITION = re.compile(r"^([A-Za-z_][\w \t*]*?)\b(__btrc_\w+)\s*\(", re.MULTILINE)


def _runtime_definitions(text: str) -> dict[str, str]:
    """Top-level runtime helper function definitions in one unit, name to storage.

    A definition's signature may span lines, so each candidate header is read
    up to its first `;` or `{`: a `{` makes it a definition."""
    found = {}
    for match in _DEFINITION.finditer(text):
        rest = text[match.end() :]
        end = min(
            (index for index in (rest.find(";"), rest.find("{")) if index >= 0),
            default=-1,
        )
        if end >= 0 and rest[end] == "{" and "=" not in rest[:end]:
            found[match.group(2)] = match.group(1)
    return found


def test_runtime_helpers_are_compiled_once_in_the_runtime_unit(
    compiler: str, tmp_path, request
):
    """The runtime unit defines every runtime helper once, with external
    linkage; the group units only declare them, so the C compiler builds the
    runtime once per program rather than once per unit."""
    if compiler == "python":
        command = [sys.executable, "-m", "src.compiler.python.main"]
    else:
        command = [str(request.getfixturevalue("immutable_btrcc"))]
    source = (tmp_path / "program").resolve()
    for name, text in _CYCLE_PROGRAM.items():
        (source / name).parent.mkdir(parents=True, exist_ok=True)
        (source / name).write_text(text)
    output = tmp_path.resolve() / "units"
    output.mkdir()
    completed = subprocess.run(
        [
            *command,
            "Main.btrc",
            "-o",
            str(output / "p.c"),
            "--emit-units",
            str(output / "p"),
            "--module-units",
        ],
        cwd=source,
        env={
            **os.environ,
            "BTRC_HOME": str(ROOT / "src"),
            "PYTHONPATH": str(ROOT),
            "BTRC_CACHE_DIR": str(output / "cache"),
        },
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert completed.returncode == 0, completed.stderr
    runtime = output / "p.unit-runtime.c"
    others = [path for path in sorted(output.glob("p*.c")) if path != runtime]
    defined = _runtime_definitions(runtime.read_text())
    # The ARC release path and the try stack are always in a program with
    # cycles and exceptions; each is defined here and declared elsewhere.
    assert {
        "__btrc_arc_release",
        "__btrc_arc_release_locked_obj",
        "__btrc_error_raise",
    } <= defined.keys()
    assert not any(
        "static" in storage or "inline" in storage for storage in defined.values()
    )
    for path in others:
        text = path.read_text()
        assert not _runtime_definitions(text).keys() & defined.keys(), path.name
    assert any(
        "__btrc_error_raise(const char* message);" in path.read_text()
        for path in others
    )
    if C_COMPILER is None:
        pytest.skip("module-unit execution needs a C compiler")
    executable = output / "program"
    subprocess.run(
        [
            *C_COMPILER,
            "-std=c11",
            "-pedantic-errors",
            "-Wall",
            "-Wextra",
            "-Werror",
            *map(str, [runtime, *others]),
            "-o",
            str(executable),
            "-lm",
            "-lpthread",
        ],
        check=True,
        capture_output=True,
        timeout=180,
    )
    ran = subprocess.run(
        [str(executable)], check=True, capture_output=True, text=True, timeout=30
    )
    assert ran.stdout == "1 0\n"


def test_an_edit_replaces_only_the_changed_unit_files(compiler: str, tmp_path, request):
    """Units whose bytes are unchanged keep their files, inode and mtime included.

    Native preprocessing receipts are bound to that identity; rewriting every
    unit made each edit preprocess the whole program again.
    """
    if compiler == "python":
        command = [sys.executable, "-m", "src.compiler.python.main"]
    else:
        command = [str(request.getfixturevalue("immutable_btrcc"))]
    source = (tmp_path / "program").resolve()
    source.mkdir()
    for name, text in _EFFECTS_PROGRAM.items():
        (source / name).write_text(text)
    output = tmp_path.resolve() / "out"
    output.mkdir()
    environment = {
        **os.environ,
        "BTRC_HOME": str(ROOT / "src"),
        "PYTHONPATH": str(ROOT),
        "BTRC_CACHE_DIR": str(tmp_path.resolve() / "cache"),
        "BTRC_STATE_DIR": str(tmp_path.resolve() / "state"),
    }

    def build() -> dict[str, os.stat_result]:
        completed = subprocess.run(
            [
                *command,
                "Main.btrc",
                "-o",
                str(output / "p.c"),
                "--emit-units",
                str(output / "p"),
                "--module-units",
            ],
            cwd=source,
            env=environment,
            capture_output=True,
            text=True,
            timeout=300,
        )
        assert completed.returncode == 0, completed.stderr
        return {path.name: path.stat() for path in output.glob("p.unit-*.c")}

    before = build()
    main = source / "Main.btrc"
    main.write_text(
        main.read_text().replace(
            'print(f"{useFill()} {useGrow()}");', 'print(f"{useGrow()} {useFill()}");'
        )
    )
    after = build()
    assert after.keys() == before.keys() and len(after) >= 3
    replaced = {name for name in after if after[name].st_ino != before[name].st_ino}
    assert replaced == {name for name in after if "Main" in name}
    for name in after.keys() - replaced:
        assert after[name].st_mtime_ns == before[name].st_mtime_ns


# Each group's header reads a macro an earlier group defines and must not see
# one a later group defines, so a unit that put its own directives ahead of the
# other groups' fails to preprocess. Two groups repeat a macro and an include,
# and Probe imports a raw C source, which only Probe's unit may include.
_DIRECTIVE_PROGRAM = {
    "Config/Config.btrc": """#define CFG_SCALE 3
#define CFG_LABEL "cfg"
#define SHARED_FLAG 1
#include <iso646.h>

int configScale() {
	return CFG_SCALE;
}
""",
    "Probe/Probe.btrc": """import ../Config/Config.btrc;
import ./helper.c;
#include "probe.h"
#define SHARED_FLAG 1
#include <iso646.h>

extern int probeHelper(int value);

int probeValue() {
	return probeHelper(probeScaled(configScale()));
}
""",
    "Main.btrc": """import ./Config/Config.btrc;
import ./Probe/Probe.btrc;
#include "lib.h"
#define MAIN_OFFSET 10

int main() {
	int scaled = libScaled(2);
	print(f"{configScale()} {probeValue()} {scaled + MAIN_OFFSET}");
	return 0;
}
""",
    "Probe/helper.c": """int probeHelper(int value) {
    return value * 2;
}
""",
    "Probe/probe.h": """#ifndef CFG_SCALE
#error CFG_SCALE must precede probe.h
#endif
#ifdef MAIN_OFFSET
#error MAIN_OFFSET must follow probe.h
#endif
static inline int probeScaled(int value) { return value + CFG_SCALE; }
""",
    "lib.h": """#ifndef CFG_SCALE
#error CFG_SCALE must precede lib.h
#endif
#ifdef MAIN_OFFSET
#error MAIN_OFFSET must follow lib.h
#endif
static inline int libScaled(int value) { return value * CFG_SCALE; }
""",
}
# The whole program's source directives, in source order: the repeated macro
# stays twice, the repeated include once.
_DIRECTIVES = (
    "#define CFG_SCALE 3",
    '#define CFG_LABEL "cfg"',
    "#define SHARED_FLAG 1",
    "#include <iso646.h>",
    '#include "probe.h"',
    "#define SHARED_FLAG 1",
    '#include "lib.h"',
    "#define MAIN_OFFSET 10",
)


def _source_directives(text: str, directives: tuple[str, ...]) -> list[str]:
    return [line for line in text.split("\n") if line in directives]


def _c_source_includes(text: str) -> list[str]:
    return [
        line
        for line in text.split("\n")
        if line.startswith("#include") and line.endswith('helper.c"')
    ]


def test_every_unit_carries_the_whole_directive_list_in_source_order(
    compiler: str, tmp_path, request
):
    """A `#define` / `#include` pair split across groups keeps its order in every unit.

    Each unit, the runtime unit included, carries the whole program's directive
    list in source order, so it compiles as strict C11 and the program runs.
    Macros are never deduplicated, identical includes are, and an imported C
    source stays in its own group's unit. A warm build after a directive edit
    equals a cold one.
    """
    if compiler == "python":
        command = [sys.executable, "-m", "src.compiler.python.main"]
    else:
        command = [str(request.getfixturevalue("immutable_btrcc"))]
    source = (tmp_path / "program").resolve()
    for name, text in _DIRECTIVE_PROGRAM.items():
        (source / name).parent.mkdir(parents=True, exist_ok=True)
        (source / name).write_text(text)

    def build(output: Path, cache: Path, *mode: str) -> dict[str, str]:
        output.mkdir(parents=True)
        completed = subprocess.run(
            [
                *command,
                "Main.btrc",
                "-o",
                str(output / "p.c"),
                "--emit-units",
                str(output / "p"),
                *mode,
            ],
            cwd=source,
            env={
                **os.environ,
                "BTRC_HOME": str(ROOT / "src"),
                "PYTHONPATH": str(ROOT),
                "BTRC_CACHE_DIR": str(cache),
            },
            capture_output=True,
            text=True,
            timeout=300,
        )
        assert completed.returncode == 0, completed.stderr
        return {path.name: path.read_text() for path in sorted(output.glob("p*.c"))}

    def check(texts: dict[str, str], whole: str, directives: tuple[str, ...]) -> None:
        for name, text in texts.items():
            assert _source_directives(text, directives) == list(directives), name
        # Only Probe's unit includes the C source, at its place in the whole list.
        including = [name for name, text in texts.items() if _c_source_includes(text)]
        assert len(including) == 1 and ".unit-Probe-" in including[0], including
        expected = [
            line
            for line in whole.split("\n")
            if line in directives or line in _c_source_includes(whole)
        ]
        assert (
            _source_directives(
                texts[including[0]], (*directives, *_c_source_includes(whole))
            )
            == expected
        )

    root = tmp_path.resolve()
    whole = build(root / "whole", root / "whole-cache")
    assert list(whole) == ["p.c"]
    assert _source_directives(whole["p.c"], _DIRECTIVES) == list(_DIRECTIVES)
    assert len(_c_source_includes(whole["p.c"])) == 1
    units = build(root / "units", root / "cache", "--module-units")
    assert len([name for name in units if ".unit-" in name]) >= 3
    check(units, whole["p.c"], _DIRECTIVES)

    # Every key covers the directive text: a warm build after a directive edit
    # gives the same C as a cold build.
    main = source / "Main.btrc"
    main.write_text(
        main.read_text().replace("#define MAIN_OFFSET 10", "#define MAIN_OFFSET 20")
    )
    warm = build(root / "warm", root / "cache", "--module-units")
    assert warm == build(root / "cold", root / "cold-cache", "--module-units")
    edited = (*_DIRECTIVES[:-1], "#define MAIN_OFFSET 20")
    check(
        warm,
        whole["p.c"].replace("#define MAIN_OFFSET 10", "#define MAIN_OFFSET 20"),
        edited,
    )

    if not HOST_C_COMPILERS:
        pytest.skip("module-unit compilation needs a C compiler")
    for c_compiler in HOST_C_COMPILERS:
        objects = []
        for name in units:
            objects.append(root / "units" / f"{name}.{Path(c_compiler).name}.o")
            compiled = subprocess.run(
                [
                    c_compiler,
                    "-std=c11",
                    "-pedantic-errors",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    f"-I{source}",
                    f"-I{source / 'Probe'}",
                    "-c",
                    str(root / "units" / name),
                    "-o",
                    str(objects[-1]),
                ],
                capture_output=True,
                text=True,
                timeout=180,
            )
            assert compiled.returncode == 0, (c_compiler, name, compiled.stderr)
        executable = root / f"program-{Path(c_compiler).name}"
        linked = subprocess.run(
            [c_compiler, *map(str, objects), "-o", str(executable), "-lm", "-lpthread"],
            capture_output=True,
            text=True,
            timeout=180,
        )
        assert linked.returncode == 0, (c_compiler, linked.stderr)
        ran = subprocess.run(
            [str(executable)], check=True, capture_output=True, text=True, timeout=30
        )
        assert ran.stdout == "3 12 16\n", c_compiler


def test_package_defines_reach_headers_and_invalidate_units(
    compiler: str, tmp_path, request
):
    source = tmp_path / "source"
    source.mkdir()
    (source / "Main.btrc").write_text(
        'import "./Probe.btrc";\nint main() { return probe() == 8 ? 0 : 1; }\n'
    )
    (source / "Probe.btrc").write_text(
        '#include "Feature.h"\nextern int featureValue();\nint probe() { return featureValue(); }\n'
    )
    (source / "Feature.h").write_text(
        "#ifndef FEATURE_LEVEL\n#error missing package definition\n#endif\n"
        "#ifdef INACTIVE_FEATURE\n#error inactive target definition\n#endif\n"
        "static inline int featureValue(void) { return FEATURE_LEVEL + BARE_SWITCH; }\n"
    )
    manifest = source / "btrc.toml"

    def define(level):
        manifest.write_text(
            'manifest-version = 1\n[package]\nname = "features"\n'
            f'[[native.defines]]\nname = "FEATURE_LEVEL"\nvalue = "{level}"\nmodules = ["Probe"]\n'
            '[[native.defines]]\nname = "BARE_SWITCH"\nvalue = ""\nmodules = ["Probe"]\n'
            '[[native.defines]]\nname = "INACTIVE_FEATURE"\nvalue = "1"\nos = ["android"]\n'
        )

    def build(name, cache, module_units):
        output = tmp_path / name
        output.mkdir()
        result = subprocess.run(
            [
                *_timing_command(compiler, request),
                str(source / "Main.btrc"),
                "-o",
                str(output / "p.c"),
                "--emit-units",
                str(output / "p"),
                *(["--module-units", "--jobs", "1"] if module_units else []),
            ],
            cwd=source,
            env={
                **os.environ,
                "BTRC_HOME": str(ROOT / "src"),
                "PYTHONPATH": str(ROOT),
                "BTRC_CACHE_DIR": str(tmp_path / cache),
            },
            capture_output=True,
            text=True,
            timeout=300,
        )
        assert result.returncode == 0, result.stderr
        texts = {path.name: path.read_text() for path in sorted(output.glob("p*.c"))}
        for text in texts.values():
            assert text.index("#define FEATURE_LEVEL ") < text.index("#include")
            assert "#define BARE_SWITCH 1" in text
            assert "#define INACTIVE_FEATURE" not in text
        return output, texts

    define(7)
    whole, _ = build("whole", "whole-cache", False)
    units, _ = build("units", "cache", True)
    for output in (whole, units):
        executable = output / "program"
        compiled = subprocess.run(
            [
                *C_COMPILER,
                "-std=c11",
                "-pedantic-errors",
                "-Wall",
                "-Wextra",
                "-Werror",
                f"-I{source}",
                *map(str, sorted(output.glob("p*.c"))),
                "-o",
                str(executable),
                "-lm",
                "-lpthread",
            ],
            capture_output=True,
            text=True,
            timeout=180,
        )
        assert compiled.returncode == 0, compiled.stderr
        subprocess.run([str(executable)], check=True, timeout=30)
    define(11)
    _, warm = build("warm", "cache", True)
    _, cold = build("cold", "cold-cache", True)
    assert warm == cold
    assert all("#define FEATURE_LEVEL 11" in text for text in warm.values())


_DYING_WORKER = """
import os, sys
from pathlib import Path
from src.compiler.python.application.compiler import Compiler
from src.compiler.python.application.modules import ForkedModuleUnitWorkers
from src.compiler.python.application.results import CompilerOptions
from src.compiler.python.artifacts.cache import CompilerCache

start = ForkedModuleUnitWorkers.start.__func__

def dying(cls, count, handler):
    def answer(request):
        if request["op"] == "lower" and request["group"].endswith("Catalog.btrc"):
            os._exit(9)
        return handler(request)
    return start(cls, count, answer)

ForkedModuleUnitWorkers.start = classmethod(dying)
entry, output = Path(sys.argv[1]), Path(sys.argv[2])
result = Compiler(cache=CompilerCache()).compile(
    entry.read_text(),
    str(entry),
    CompilerOptions(units_prefix=str(output / "program"), module_units=True, module_jobs=3),
)
print(result.failure.message if result.failure is not None else "no failure")
try:
    os.waitpid(-1, os.WNOHANG)
    print("workers left behind")
except ChildProcessError:
    print("no workers left")
"""


def test_a_dying_worker_fails_the_compile_and_leaves_no_workers(tmp_path):
    """A worker that exits mid-compile fails the build; every worker is reaped."""
    workspace = _Workspace(tmp_path.resolve())
    output = workspace.root / "out"
    output.mkdir()
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            _DYING_WORKER,
            str(workspace.modules / "CatalogMain.btrc"),
            str(output),
        ],
        cwd=ROOT,
        env={
            **os.environ,
            "BTRC_CACHE_DIR": str(workspace.cache),
            "PYTHONPATH": str(ROOT),
        },
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert completed.returncode == 0, completed.stderr
    lines = completed.stdout.splitlines()
    assert lines[0] == "module-unit worker failed: worker exited with status 9"
    assert lines[1] == "no workers left"
    assert not list(output.glob("program*.c"))


_RAISING_WORKER = """
import os, sys
from pathlib import Path
from src.compiler.python.application.compiler import Compiler
from src.compiler.python.application.modules import ModuleUnitWorker
from src.compiler.python.application.results import CompilerOptions
from src.compiler.python.artifacts.cache import CompilerCache
from src.compiler.python.ir.lowering.types import CodegenError

answer = ModuleUnitWorker._answer

def raising(self, request):
    if request["op"] == "lower" and request["group"].endswith("Catalog.btrc"):
        raise CodegenError("probe diagnostic from Catalog")
    return answer(self, request)

ModuleUnitWorker._answer = raising
entry, output, jobs = Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3])
result = Compiler(cache=CompilerCache()).compile(
    entry.read_text(),
    str(entry),
    CompilerOptions(units_prefix=str(output / "program"), module_units=True, module_jobs=jobs, use_cache=False),
)
print(result.failure.message if result.failure is not None else "no failure")
"""


def test_a_raising_request_surfaces_its_own_diagnostic_from_any_pool(tmp_path):
    """What a worker's request raises reaches the owner unchanged, whether the
    worker is the owner itself or a forked process: the same failure text."""
    workspace = _Workspace(tmp_path.resolve())
    messages = []
    for jobs in (1, 3):
        output = workspace.root / f"out-{jobs}"
        output.mkdir()
        completed = subprocess.run(
            [
                sys.executable,
                "-c",
                _RAISING_WORKER,
                str(workspace.modules / "CatalogMain.btrc"),
                str(output),
                str(jobs),
            ],
            cwd=ROOT,
            env={
                **os.environ,
                "BTRC_CACHE_DIR": str(workspace.cache),
                "PYTHONPATH": str(ROOT),
            },
            capture_output=True,
            text=True,
            timeout=300,
        )
        assert completed.returncode == 0, completed.stderr
        messages.append(completed.stdout.splitlines()[0])
    assert "probe diagnostic from Catalog" in messages[0]
    assert messages[0] == messages[1]


def test_workers_never_fork_beside_another_thread():
    """A lock another thread held at the fork would stay held in the worker,
    so the pool refuses to start and the owner lowers inline instead."""
    release = threading.Event()
    thread = threading.Thread(target=release.wait, daemon=True)
    thread.start()
    try:
        assert ForkedModuleUnitWorkers.other_threads_running()
        assert ForkedModuleUnitWorkers.start(2, lambda request: request) is None
    finally:
        release.set()
        thread.join(timeout=10)


def test_suggested_worker_count_matches_the_self_hosted_pools():
    """btrcc's pools suggest one worker per online CPU, at most four."""
    assert ForkedModuleUnitWorkers.suggested_count() == max(
        1, min(os.sysconf("SC_NPROCESSORS_ONLN"), 4)
    )


# The forked function map runs in a fresh interpreter: a pool never forks
# beside another thread, and a pytest-xdist worker runs one.
_FUNCTION_MAP_PROBE = """
import json, os, sys
from src.compiler.python.application.modules import ForkedModuleUnitWorkers
from src.compiler.python.application.pipeline import ForkedFunctionMap
from src.compiler.python.ir.lowering.types import CodegenError

mode, jobs = sys.argv[1], int(sys.argv[2])
started = []
start = ForkedModuleUnitWorkers.start.__func__

def recorded(cls, count, handler):
    workers = start(cls, count, handler)
    started.append(count if workers is not None else 0)
    return workers

ForkedModuleUnitWorkers.start = classmethod(recorded)
minimum = ForkedFunctionMap.MINIMUM_FUNCTIONS_PER_WORKER
if mode == "order":
    functions = list(range(5 * minimum + 7))
    answers = ForkedFunctionMap(jobs)(functions, lambda function: (function * function, os.getpid()))
    report = {
        "squares": [square for square, _pid in answers] == [function * function for function in functions],
        "owner_answered": os.getpid() in {pid for _square, pid in answers},
        "processes": len({pid for _square, pid in answers}),
    }
elif mode == "raise":
    def analyze(function):
        if function in (3, 4, 200):
            raise CodegenError(f"function {function} failed")
        return function
    try:
        ForkedFunctionMap(jobs)(list(range(4 * minimum)), analyze)
        report = {"raised": None}
    except CodegenError as error:
        report = {"raised": str(error)}
else:
    from pathlib import Path
    from src.compiler.python.application.compiler import Compiler
    from src.compiler.python.application.results import CompilerOptions
    from src.compiler.python.artifacts.cache import CompilerCache
    path = Path(sys.argv[3])
    result = Compiler(cache=CompilerCache()).compile(
        path.read_text(), str(path), CompilerOptions(module_jobs=jobs, use_cache=False)
    )
    assert result.failure is None, result.failure
    report = {"c": result.c_source}
report["started"] = started
print(json.dumps(report))
"""


def _function_map_probe(mode: str, jobs: int, *arguments: str) -> dict:
    completed = subprocess.run(
        [sys.executable, "-c", _FUNCTION_MAP_PROBE, mode, str(jobs), *arguments],
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT)},
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert completed.returncode == 0, completed.stderr
    return json.loads(completed.stdout.splitlines()[-1])


@pytest.mark.parametrize("jobs", [1, 2, 3, 5])
def test_function_map_answers_in_function_order_for_any_worker_count(jobs):
    """Forked workers answer every n-th function; the owner puts each answer
    back at its function's place, so the list never depends on the count."""
    report = _function_map_probe("order", jobs)
    assert report["squares"]
    assert report["owner_answered"] == (jobs == 1)
    assert report["processes"] == jobs
    assert report["started"] == ([] if jobs == 1 else [jobs])


def test_function_map_stays_in_the_owner_for_few_functions():
    """Below the per-worker minimum a fork costs more than it saves."""
    functions = list(range(2 * ForkedFunctionMap.MINIMUM_FUNCTIONS_PER_WORKER - 1))
    answers = ForkedFunctionMap(4)(functions, lambda _function: os.getpid())
    assert set(answers) == {os.getpid()}


@pytest.mark.parametrize("jobs", [1, 2, 3])
def test_function_map_raises_the_first_failure_in_function_order(jobs):
    """Function 3 goes to the second worker and 4 to the first; whichever
    reports first, the owner raises function 3's error, as one process does."""
    report = _function_map_probe("raise", jobs)
    assert report["raised"] == "function 3 failed"
    assert report["started"] == ([] if jobs == 1 else [jobs])


def test_one_unit_compile_emits_the_same_c_for_any_worker_count():
    """--jobs without --module-units runs ARC elision's per-function analysis
    and the error-return protocol check on forked workers; the C is the same
    as with one worker."""
    program = str(ROOT / "tests/corpus/stdlib/ChildProcess.btrc")
    single = _function_map_probe("compile", 1, program)
    forked = _function_map_probe("compile", 3, program)
    assert single["started"] == []
    # ARC elision and error-guard verification each fork one pool.
    assert forked["started"] and set(forked["started"]) == {3}
    assert forked["c"] == single["c"]


_EFFECTS_PROGRAM = {
    "Lib.btrc": """import Library.Core.Collections.Vector;

void fill(Vector<int> values) { (void)values; }

void grow(Vector<int> values) {
	values.push(2);
	values.push(3);
}

void mayThrow(int count) {
	if (count > 100) { throw "too many"; }
}
""",
    "UseFill.btrc": """import Library.Core.Collections.Vector;

import ./Lib.btrc;

int useFill() {
	Vector<int> values = [];
	try {
		fill(values);
		mayThrow(values.length);
	} catch (string error) {
		return -1;
	}
	return values.length;
}
""",
    "UseGrow.btrc": """import Library.Core.Collections.Vector;

import ./Lib.btrc;

int useGrow() {
	Vector<int> values = [];
	try {
		grow(values);
		mayThrow(values.length);
	} catch (string error) {
		return -1;
	}
	return values.length;
}
""",
    "Main.btrc": """import ./UseFill.btrc;
import ./UseGrow.btrc;

int main() {
	print(f"{useFill()} {useGrow()}");
	return 0;
}
""",
}


@pytest.mark.parametrize("starts_throwing", [False, True])
def test_an_effect_changing_edit_matches_a_clean_build(
    compiler: str, tmp_path, request, starts_throwing
):
    """Only consumers of a changed callee effect need a new guard plan."""
    source = (tmp_path / "program").resolve()
    source.mkdir()
    for name, text in _EFFECTS_PROGRAM.items():
        (source / name).write_text(text)

    def build(
        output: Path, cache: Path, monkeypatch, module_units: bool = True
    ) -> tuple[dict[str, str], set[str]]:
        output.mkdir(parents=True)
        if compiler == "python":
            monkeypatch.setenv("BTRC_CACHE_DIR", str(cache))
            main = source / "Main.btrc"
            result = Compiler(cache=CompilerCache()).compile(
                main.read_text(),
                str(main),
                CompilerOptions(
                    units_prefix=str(output / "p"),
                    module_units=module_units,
                    generated_c_path=str(output / "p.c"),
                ),
            )
            assert result.failure is None, result.failure
            units = {
                "p.c": result.c_source,
                **dict(zip(result.unit_names, result.c_units, strict=True)),
            }
            return units, _names(result.module_units_lowered)
        completed = subprocess.run(
            [
                str(request.getfixturevalue("immutable_btrcc")),
                "Main.btrc",
                "-o",
                str(output / "p.c"),
                "--emit-units",
                str(output / "p"),
                *(["--module-units", "--jobs", "1"] if module_units else []),
            ],
            cwd=source,
            env={
                **os.environ,
                "BTRC_HOME": str(ROOT / "src"),
                "BTRC_TIMING": "1",
                "BTRC_CACHE_DIR": str(cache),
            },
            capture_output=True,
            text=True,
            timeout=300,
        )
        assert completed.returncode == 0, completed.stderr
        units = {path.name: path.read_text() for path in sorted(output.glob("p*.c"))}
        if not module_units:
            return units, {}
        lowered = {
            "lowered": int(
                completed.stderr.split("module-units=lowered:", 1)[1].split(",", 1)[0]
            )
        }
        return units, lowered

    monkeypatch = request.getfixturevalue("monkeypatch")
    cache = tmp_path.resolve() / "cache"
    lib = source / "Lib.btrc"
    clean_body = "void fill(Vector<int> values) { (void)values; }"
    throwing_body = (
        'void fill(Vector<int> values) { if (values.length > 2) { throw "too many"; } }'
    )
    original = lib.read_text()
    if starts_throwing:
        lib.write_text(original.replace(clean_body, throwing_body))
    build(tmp_path / "cold", cache, monkeypatch)
    lib.write_text(
        original if starts_throwing else original.replace(clean_body, throwing_body)
    )
    incremental, lowered = build(tmp_path / "incremental", cache, monkeypatch)
    if compiler == "python":
        assert lowered == {"Lib.btrc", "UseFill.btrc"}
    else:
        # The edited group and the consumer whose consulted summary moved.
        assert lowered == {"lowered": 2}
    clean, _ = build(
        tmp_path / "clean", tmp_path.resolve() / "fresh-cache", monkeypatch
    )
    assert incremental == clean
    whole, _ = build(
        tmp_path / "whole",
        tmp_path.resolve() / "whole-cache",
        monkeypatch,
        module_units=False,
    )
    bodies = _function_bodies(clean.values())
    whole_bodies = _function_bodies(whole.values())
    assert "useGrow" in bodies and "useFill" in bodies
    # Whole-program builds can stack-promote the local Vector<int> inside
    # useFill/useGrow because Vector_new and fill/grow share one TU, which
    # changes the ARC runtime helper subset too. Verify every other shared
    # function body matches verbatim and that useFill/useGrow carry the exact
    # same error-return guards as the whole-program build.
    for name in ("main", "fill", "grow", "mayThrow"):
        assert bodies[name] == whole_bodies[name], name
    shared = (bodies.keys() & whole_bodies.keys()) - {"useFill", "useGrow"}
    assert {name: bodies[name] for name in shared} == {
        name: whole_bodies[name] for name in shared
    }
    for name, call_prefix in (
        ("useFill", "fill(values));"),
        ("useGrow", "grow(values));"),
    ):
        module_body = next(iter(bodies[name]))
        whole_body = next(iter(whole_bodies[name]))
        assert (call_prefix + "if(_->error_pending)" in module_body) == (
            call_prefix + "if(_->error_pending)" in whole_body
        )
        assert ("mayThrow(" in module_body) and ("mayThrow(" in whole_body)
        assert ("_->error_pending)" in module_body) == (
            "_->error_pending)" in whole_body
        )


def test_native_plan_rebuilds_only_the_edited_unit(compiler: str, tmp_path, request):
    """The real CLI, link plan, native object cache and linker, clean then edited.

    A clean build compiles every unit; an unchanged rebuild compiles none; a
    private body edit recompiles only the edited group's unit and relinks,
    and the program runs with the edit.
    """
    clang = HOST_CLANG
    if clang is None:
        pytest.skip("the native plan builder needs clang")
    if compiler == "python":
        command = [sys.executable, "-m", "src.compiler.python.main"]
    else:
        command = [str(request.getfixturevalue("immutable_btrcc"))]
    from src.compiler.python.frontend.packages import PackageTarget

    target = PackageTarget.parse(None)
    workspace = _Workspace(tmp_path.resolve())
    output = workspace.root / "build"
    output.mkdir()
    environment = {
        **os.environ,
        "BTRC_HOME": str(ROOT / "src"),
        "PYTHONPATH": str(ROOT),
        "BTRC_CACHE_DIR": str(workspace.cache),
    }
    # The fixture's own header is a plain include, not a package binding.
    request.getfixturevalue("monkeypatch").setenv(
        "CPATH", str(workspace.modules / "Shapes")
    )

    def build() -> tuple[set[str], str]:
        transpiled = subprocess.run(
            [
                *command,
                "CatalogMain.btrc",
                "--target",
                f"{target.operating_system}-{target.architecture}",
                "-o",
                str(output / "program.c"),
                "--emit-units",
                str(output / "program"),
                "--emit-link-plan",
                str(output / "program.link.json"),
                "--module-units",
                "--jobs",
                "2",
            ],
            cwd=workspace.modules,
            env=environment,
            capture_output=True,
            text=True,
            timeout=300,
        )
        assert transpiled.returncode == 0, transpiled.stderr
        report = NativePlanBuilder().build(
            plan_path=output / "program.link.json",
            generated_c=output / "program.c",
            output=output / "program",
            cc=clang,
            object_cache=workspace.root / "objects",
        )
        compiled = {
            Path(unit.source).name
            for unit in report.units
            if unit.cache_status != "hit"
        }
        ran = subprocess.run(
            [str(output / "program")],
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )
        return compiled, ran.stdout

    compiled, stdout = build()
    assert "program.c" in compiled and len(compiled) > 3
    assert stdout.startswith("catalog skipped empty shape")
    assert build()[0] == set()
    workspace.edit(
        "Catalog/Catalog.btrc",
        'print(f"catalog skipped {error}");',
        'print(f"catalog skip: {error}");',
    )
    compiled, stdout = build()
    assert len(compiled) == 1 and next(iter(compiled)).startswith(
        "program.unit-Catalog-"
    )
    assert stdout.startswith("catalog skip: empty shape")


def test_cancelling_the_owner_leaves_no_workers(tmp_path, immutable_btrcc):
    """Terminating a compile mid-lowering ends its workers and publishes nothing.

    Workers see the end of their request pipe once the owner is gone, or fail
    writing a reply to it, and exit; no output or partial unit is written.
    """
    if shutil.which("pgrep") is None:
        pytest.skip("finding worker processes needs pgrep")
    from src.compiler.python.frontend.packages import PackageTarget

    host = PackageTarget.parse(None)
    output = tmp_path.resolve()
    owner = subprocess.Popen(
        [
            str(immutable_btrcc),
            "src/compiler/btrc/BtrccMain.btrc",
            # HostWorkerPools selects its provider by target, which btrcc
            # never infers.
            "--target",
            f"{host.operating_system}-{host.architecture}",
            "-o",
            str(output / "program.c"),
            "--emit-units",
            str(output / "program"),
            "--module-units",
            "--jobs",
            "2",
        ],
        cwd=ROOT,
        env={
            **os.environ,
            "BTRC_HOME": str(ROOT / "src"),
            "BTRC_CACHE_DIR": str(output / "cache"),
        },
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    def workers() -> list[str]:
        found = subprocess.run(
            ["pgrep", "-P", str(owner.pid)],
            capture_output=True,
            text=True,
            timeout=TOOL_TIMEOUT,
        )
        return found.stdout.split()

    try:
        deadline = time.monotonic() + 240
        while not workers():
            assert owner.poll() is None, (
                "the compile finished before its workers could be observed"
            )
            assert time.monotonic() < deadline, "no module-unit workers started"
            time.sleep(0.2)
        started = workers()
        owner.send_signal(signal.SIGTERM)
        owner.wait(timeout=30)
        deadline = time.monotonic() + 120
        alive = started
        while alive and time.monotonic() < deadline:
            time.sleep(0.5)
            alive = [
                pid
                for pid in started
                if subprocess.run(
                    ["kill", "-0", pid], capture_output=True, timeout=TOOL_TIMEOUT
                ).returncode
                == 0
            ]
        assert not alive, f"workers outlived their owner: {alive}"
    finally:
        if owner.poll() is None:
            owner.kill()
            owner.wait()
    assert not list(output.glob("program*.c"))


# Corpus programs that once failed only as module units: an enum whose members
# share an explicit value (its `_toString` was a switch with duplicate labels),
# and a program whose C type came from a runtime helper header that only another
# unit includes. The module-unit corpus run is opt-in, so these keep running.
_MODULE_UNIT_CORPUS_REGRESSIONS = (
    "enums/EnumDuplicateExplicitValues.btrc",
    "stdlib/ChildProcessClosedFds.btrc",
)


@pytest.mark.parametrize("program", _MODULE_UNIT_CORPUS_REGRESSIONS)
def test_module_unit_corpus_regressions_build_and_run(
    compiler: str, program: str, tmp_path, request
):
    """Each program builds as module units, links, runs and matches its golden."""
    path = os.path.join(runner.BTRC_TEST_DIR, program)
    if compiler == "python":
        units, warnings = runner._transpile_python_module_units(path, str(tmp_path))
    else:
        units, warnings = runner._transpile_btrc_module_units(
            request.getfixturevalue("btrcc_bin"), path, str(tmp_path)
        )
    if isinstance(units, runner.NativeCorpusBuild):
        assert (
            len(
                json.loads(units.plan.read_text(encoding="utf-8")).get(
                    "emitted-units", ()
                )
            )
            >= 1
        )
    else:
        assert len(units) > 1
    assert warnings == runner.expected_warnings(path)
    runner._compile_run_check(units, path, program)


def test_strict_stdlib_validation_has_separate_module_units(tmp_path, monkeypatch):
    workspace = _Workspace(tmp_path)
    normal, normal_units = workspace.build(
        "CatalogMain.btrc", tmp_path / "normal", monkeypatch
    )
    assert normal.module_units_lowered and not normal.module_units_reused
    strict, strict_units = workspace.build(
        "CatalogMain.btrc", tmp_path / "strict", monkeypatch, stdlib_strict=True
    )
    assert strict.module_units_lowered == normal.module_units_lowered
    assert not strict.module_units_reused
    repeated, repeated_units = workspace.build(
        "CatalogMain.btrc", tmp_path / "repeat", monkeypatch, stdlib_strict=True
    )
    assert repeated.module_units_reused and not repeated.module_units_lowered
    assert strict_units == repeated_units
    assert set(normal_units) <= set(strict_units)
    for group in ("Catalog-", "CatalogMain-", "Gallery-", "Shapes-"):
        normal_key = next(
            name for name in normal_units if name.startswith(f"unit-{group}")
        )
        strict_key = next(
            name for name in strict_units if name.startswith(f"unit-{group}")
        )
        assert normal_units[normal_key] == strict_units[strict_key]
    assert workspace.run(normal, tmp_path / "normal") == workspace.run(
        strict, tmp_path / "strict"
    )


def test_selfhost_strict_stdlib_validation_has_separate_records(
    tmp_path, immutable_btrcc
):
    if not os.environ.get("BTRC_NATIVE_HEADER_READER"):
        pytest.skip(
            "self-hosted artifact reuse needs the native header reader identity"
        )
    workspace = _Workspace(tmp_path.resolve())
    normal, normal_units, _, normal_log = _btrcc_build_logged(
        immutable_btrcc, workspace, "CatalogMain.btrc", workspace.root / "normal"
    )
    strict, strict_units, _, strict_log = _btrcc_build_logged(
        immutable_btrcc,
        workspace,
        "CatalogMain.btrc",
        workspace.root / "strict",
        stdlib_strict=True,
    )
    assert normal == strict == {"lowered": 19, "reused": 0}
    assert _validation_records(strict_log) == _validation_records(normal_log)
    assert _validation_records(strict_log)["replayed"] == 0
    repeated, repeated_units, _, repeated_log = _btrcc_build_logged(
        immutable_btrcc,
        workspace,
        "CatalogMain.btrc",
        workspace.root / "repeat",
        stdlib_strict=True,
    )
    assert repeated == {"lowered": 0, "reused": 19}
    assert _validation_records(repeated_log)["replayed"] > 0
    assert strict_units == repeated_units
    assert set(normal_units) <= set(strict_units)
    for group in ("Catalog-", "CatalogMain-", "Gallery-", "Shapes-"):
        normal_key = next(
            name for name in normal_units if name.startswith(f"program.unit-{group}")
        )
        strict_key = next(
            name for name in strict_units if name.startswith(f"program.unit-{group}")
        )
        assert normal_units[normal_key] == strict_units[strict_key]


def _compile_and_run_module_frontends(
    source, tmp_path, immutable_btrcc, expected_stdout
):
    sanitizer = require_sanitizers(tmp_path)
    generated = {}
    for frontend, command in (
        ("reference", [sys.executable, "-m", "src.compiler.python.main"]),
        ("selfhost", [str(immutable_btrcc)]),
    ):
        output = tmp_path.resolve() / frontend
        output.mkdir()
        compiled = subprocess.run(
            [
                *command,
                str(source / "Main.btrc"),
                "--strict-imports",
                "--no-cache",
                "--module-units",
                "--jobs",
                "1",
                "--emit-units",
                str(output / "program"),
                "-o",
                str(output / "program.c"),
            ],
            cwd=ROOT,
            env={**os.environ, "BTRC_HOME": str(ROOT / "src"), "PYTHONPATH": str(ROOT)},
            capture_output=True,
            text=True,
            timeout=300,
        )
        assert compiled.returncode == 0, compiled.stderr
        units = sorted(output.glob("program*.c"))
        generated[frontend] = {unit.name: unit.read_text() for unit in units}
        for mode, compiler, flags, environment in (
            ("strict", C_COMPILER, ["-O2"], None),
            (
                "sanitized",
                sanitizer.command,
                ["-O1", "-fsanitize=address,undefined", "-fno-omit-frame-pointer"],
                sanitizer.environment,
            ),
        ):
            assert compiler is not None, "module qualification requires a C compiler"
            executable = output / mode
            built = subprocess.run(
                [
                    *compiler,
                    "-std=c11",
                    "-pedantic-errors",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    *flags,
                    *map(str, units),
                    "-lm",
                    "-lpthread",
                    "-o",
                    str(executable),
                ],
                env=environment,
                capture_output=True,
                text=True,
                timeout=180,
            )
            assert built.returncode == 0, built.stderr
            ran = subprocess.run(
                [str(executable)],
                env=sanitizer_environment(sanitizer) if mode == "sanitized" else None,
                capture_output=True,
                text=True,
                timeout=30,
            )
            assert ran.returncode == 0, ran.stderr
            assert ran.stdout == expected_stdout
    return generated


@pytest.mark.parametrize(
    ("payload", "values", "macro"),
    [
        ("uint", "uint first = 1u; uint second = 7u;", "ATOMIC_INT_LOCK_FREE"),
        (
            "const int*",
            "int firstValue = 1; int secondValue = 7; const int* first = &firstValue; const int* second = &secondValue;",
            "ATOMIC_POINTER_LOCK_FREE",
        ),
    ],
)
def test_module_atomic_types_keep_their_lock_free_proofs(
    tmp_path, immutable_btrcc, payload, values, macro
):
    source = tmp_path.resolve() / "source"
    source.mkdir()
    (source / "Counter.btrc").write_text(
        f"{payload} readCounter(Atomic<{payload}>* counter) {{ return counter->load(MemoryOrder.ACQUIRE); }}\n"
    )
    (source / "Main.btrc").write_text(
        f"""
        #include <assert.h>
        import ./Counter.btrc;
        int main() {{
            {values}
            Atomic<{payload}> counter = Atomic(first);
            assert(readCounter(&counter) == first);
            counter.store(second, MemoryOrder.RELEASE);
            assert(readCounter(&counter) == second);
            print("PASS");
            return 0;
        }}
        """
    )
    generated = _compile_and_run_module_frontends(
        source, tmp_path, immutable_btrcc, "PASS\n"
    )
    for frontend, units in generated.items():
        atomic_units = [
            text
            for name, text in units.items()
            if ".unit-Main-" in name or ".unit-Counter-" in name
        ]
        assert len(atomic_units) == 2, frontend
        for text in atomic_units:
            assert text.count("__btrc_atomic_lock_free_") == 1, frontend
            assert f"{macro} == 2" in text, frontend


@pytest.mark.parametrize("generic", [False, True])
def test_shared_span_callback_layouts_keep_frontend_order(
    tmp_path, immutable_btrcc, generic
):
    source = tmp_path.resolve() / "source"
    source.mkdir()
    (source / "Shared.btrc").write_text(
        "typedef RealtimeFunction<int, Span<int>, Span<const int>> Processor;\n"
        "@realtime int process(Span<int> values, Span<const int> source) { return 0; }\n"
        "class Holder {\n"
        "    public Processor callback;\n"
        "    public int value;\n"
        "    public Holder(int value) { self.callback = process; self.value = value; }\n"
        "}\n"
    )
    local_type = "Box<int>" if generic else "Marker"
    declaration = (
        "class Box<T> { public T value; public Box(T value) { self.value = value; } }"
        if generic
        else "class Marker { public int value; public Marker(int value) { self.value = value; } }"
    )
    (source / "Local.btrc").write_text(
        "import ./Shared.btrc;\n" + declaration + "\n"
        "int sample() {\n"
        "    Holder holder = new Holder(15);\n"
        f"    {local_type} marker = new {local_type}(7);\n"
        "    return holder.value + marker.value;\n"
        "}\n"
    )
    (source / "Main.btrc").write_text(
        "import ./Local.btrc;\nint main() { print(sample()); return 0; }\n"
    )
    generated = _compile_and_run_module_frontends(
        source, tmp_path, immutable_btrcc, "22\n"
    )
    local_units = {
        frontend: next(text for name, text in units.items() if ".unit-Local-" in name)
        for frontend, units in generated.items()
    }
    for frontend, text in local_units.items():
        layouts = re.findall(r"^struct (\w+) \{", text, re.MULTILINE)
        spans = [
            name
            for name in layouts
            if name.startswith(("btrc_Span_", "btrc_ZQgb8_5370616e"))
        ]
        assert len(spans) == 2, (frontend, layouts)
        assert "const int* data;" in text and "int* data;" in text
    assert local_units["reference"] == local_units["selfhost"]


def _compile_and_run_native_frontends(
    source,
    tmp_path,
    immutable_btrcc,
    expected_stdout,
    *,
    module_units,
    no_stdlib=False,
    fatal_error=None,
    strict_compilers=None,
    strict_optimizations=(2,),
):
    NativeBindingPackage.require_reader()
    sanitizer = require_sanitizers(tmp_path)
    root = tmp_path.resolve()
    generated = {}
    for frontend, compiler in (
        ("reference", [sys.executable, "-m", "src.compiler.python.main"]),
        ("selfhost", [str(immutable_btrcc)]),
    ):
        output = root / frontend
        output.mkdir()
        c_source, plan = output / "program.c", output / "program.json"
        compiled = subprocess.run(
            [
                *compiler,
                str(source / "Main.btrc"),
                "--strict-imports",
                "--no-cache",
                *(["--no-stdlib"] if no_stdlib else []),
                *(
                    [
                        "--module-units",
                        "--jobs",
                        "1",
                        "--emit-units",
                        str(output / "program"),
                    ]
                    if module_units
                    else []
                ),
                "--emit-link-plan",
                str(plan),
                "-o",
                str(c_source),
            ],
            cwd=ROOT,
            env={**os.environ, "BTRC_HOME": str(ROOT / "src"), "PYTHONPATH": str(ROOT)},
            capture_output=True,
            text=True,
            timeout=300,
        )
        assert compiled.returncode == 0, compiled.stderr
        generated[frontend] = {
            path.name: path.read_bytes() for path in output.glob("program*.c")
        }
        for mode, compiler, optimization, flags, environment in (
            *(
                (f"strict-{index}-O{optimization}", compiler, optimization, [], None)
                for index, compiler in enumerate(strict_compilers or [C_COMPILER])
                for optimization in strict_optimizations
            ),
            (
                "sanitized",
                sanitizer.command,
                1,
                ["-fsanitize=address,undefined", "-fno-omit-frame-pointer"],
                sanitizer.environment,
            ),
        ):
            assert compiler is not None, (
                "native module qualification requires a C compiler"
            )

            def run_build(command, *, environment=environment, **kwargs):
                kwargs["timeout"] = 180
                if environment is not None:
                    kwargs["env"] = environment
                return subprocess.run(command, **kwargs)

            executable = output / mode
            NativePlanBuilder(runner=run_build).build(
                plan_path=plan,
                generated_c=c_source,
                output=executable,
                cc=compiler,
                optimization=optimization,
                jobs=1,
                compile_flags=[
                    "-pedantic-errors",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    *flags,
                ],
                link_flags=flags,
            )
            ran = subprocess.run(
                [str(executable)],
                env=sanitizer_environment(sanitizer) if mode == "sanitized" else None,
                capture_output=True,
                text=True,
                timeout=30,
            )
            assert_runtime_exit(ran, fatal_error)
            assert ran.stdout == expected_stdout, (
                frontend,
                mode,
                ran.stdout,
                ran.stderr,
            )
    return generated


@pytest.mark.parametrize(
    "header_order,symbol_order,resource_order",
    [
        (
            ("Gamma", "Beta", "Alpha"),
            ("Alpha", "Beta", "Gamma"),
            ("Beta", "Gamma", "Alpha"),
        ),
        (
            ("Alpha", "Beta", "Gamma"),
            ("Alpha", "Beta", "Gamma"),
            ("Beta", "Gamma", "Alpha"),
        ),
        (
            ("Gamma", "Beta", "Alpha"),
            ("Gamma", "Beta", "Alpha"),
            ("Beta", "Gamma", "Alpha"),
        ),
        (
            ("Gamma", "Beta", "Alpha"),
            ("Alpha", "Beta", "Gamma"),
            ("Alpha", "Gamma", "Beta"),
        ),
    ],
    ids=["mixed-order", "reverse-header", "reverse-symbols", "reverse-resources"],
)
def test_native_resource_shared_declarations_keep_frontend_order(
    tmp_path, immutable_btrcc, header_order, symbol_order, resource_order
):
    root = tmp_path.resolve()
    source = root / "src"
    source.mkdir()
    header = "#include <stdlib.h>\n#include <assert.h>\n"
    for resource in header_order:
        header += (
            f"typedef struct {resource}Storage {{ int references; int value; }} *{resource}Ref;\n"
            f"static inline {resource}Ref {resource}Create(int value) {{\n"
            f"    {resource}Ref item = malloc(sizeof(*item)); assert(item);\n"
            "    item->references = 1; item->value = value; return item;\n}\n"
            f"static inline void {resource}Retain({resource}Ref item) {{\n"
            "    assert(item && item->references > 0); ++item->references;\n}\n"
            f"static inline void {resource}Release({resource}Ref item) {{\n"
            "    assert(item && item->references > 0); if (--item->references == 0) { free(item); }\n}\n"
            f"static inline int {resource}Read({resource}Ref item) {{ assert(item); return item->value; }}\n"
        )
    (root / "Resources.h").write_text(header)
    symbols = [
        name + suffix
        for name in symbol_order
        for suffix in ("Ref", "Create", "Read", "Retain", "Release")
    ]
    manifest = (
        'manifest-version = 1\n[package]\nname = "nativeOrder"\n'
        '[[native.bindings]]\nmodule = "Resources"\nheader = "Resources.h"\n'
        'language = "c"\nstandard = "c11"\n'
        f"symbols = {json.dumps(symbols)}\n"
        f"owned-results = {json.dumps([name + 'Create' for name in symbol_order])}\n"
        f"borrowed-parameters = {json.dumps([name + 'Read.item' for name in symbol_order])}\n"
    )
    for resource in resource_order:
        manifest += (
            f"[native.bindings.resources.{resource}Ref]\n"
            'ownership = "reference-counted"\n'
            f'retain = "{resource}Retain"\nrelease = "{resource}Release"\n'
        )
    (root / "btrc.toml").write_text(manifest)
    (source / "Resources.btrc").write_text("// Declarations come from Resources.h.\n")
    (source / "Shared.btrc").write_text(
        "import ./Resources.btrc;\n"
        "class Holder {\n"
        "    public GammaRef? gamma; public BetaRef? beta; public AlphaRef? alpha; public int value;\n"
        "    public Holder() {\n"
        "        self.gamma = GammaCreate(7); self.beta = BetaCreate(15); self.alpha = AlphaCreate(20);\n"
        "        self.value = GammaRead(self.gamma) + BetaRead(self.beta) + AlphaRead(self.alpha);\n"
        "    }\n}\n"
        "Holder makeHolder() { return new Holder(); }\n"
    )
    (source / "Local.btrc").write_text(
        "import ./Shared.btrc;\nint sample() { Holder holder = makeHolder(); return holder.value; }\n"
    )
    (source / "Main.btrc").write_text(
        "import ./Local.btrc;\nint main() { print(sample()); return 0; }\n"
    )
    generated = _compile_and_run_native_frontends(
        source, tmp_path, immutable_btrcc, "42\n", module_units=True
    )
    local_units = {
        frontend: next(text for name, text in units.items() if ".unit-Local-" in name)
        for frontend, units in generated.items()
    }
    for text in local_units.values():
        forwards = re.findall(
            rb"^typedef struct (__btrc_native_\w+) ", text, re.MULTILINE
        )
        assert set(forwards) == {
            b"__btrc_native_AlphaRef",
            b"__btrc_native_BetaRef",
            b"__btrc_native_GammaRef",
        }
    assert local_units["reference"] == local_units["selfhost"]


@pytest.mark.parametrize("status_release", [False, True], ids=["void", "status"])
@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
def test_unique_resource_lifetime_helpers_match_frontends(
    tmp_path, immutable_btrcc, status_release, module_units
):
    folder = tmp_path.resolve()
    source = folder / "src"
    source.mkdir()
    close_type = "int" if status_release else "void"
    (folder / "Resource.h").write_text(
        "#ifndef RESOURCE_H\n#define RESOURCE_H\n"
        "typedef struct WidgetStorage { int value; } *WidgetRef;\n"
        "WidgetRef WidgetCreate(int value);\n"
        f"{close_type} WidgetRelease(WidgetRef widget);\n"
        "int WidgetRead(WidgetRef widget);\nint WidgetLive(void);\nint WidgetDestroyed(void);\n#endif\n"
    )
    (source / "Resource.c").write_text(
        '#include "../Resource.h"\n#include <assert.h>\n#include <stdlib.h>\n'
        "static int live = 0, destroyed = 0;\n"
        "WidgetRef WidgetCreate(int value) { if (value < 0) return NULL; WidgetRef widget = malloc(sizeof(*widget)); assert(widget); widget->value = value; ++live; return widget; }\n"
        f"{close_type} WidgetRelease(WidgetRef widget) {{ assert(widget && live > 0); --live; ++destroyed; free(widget);"
        + (" return -37;" if status_release else "")
        + " }\n"
        "int WidgetRead(WidgetRef widget) { return widget ? widget->value : -1; }\n"
        "int WidgetLive(void) { return live; }\nint WidgetDestroyed(void) { return destroyed; }\n"
    )
    (folder / "btrc.toml").write_text(
        'manifest-version = 1\n[package]\nname = "uniqueNames"\n'
        '[[native.sources]]\npath = "src/Resource.c"\nlanguage = "c"\nstandard = "c11"\nmodules = ["Resource"]\n'
        '[[native.bindings]]\nmodule = "Resource"\nheader = "Resource.h"\nlanguage = "c"\nstandard = "c11"\n'
        'symbols = ["WidgetRef", "WidgetCreate", "WidgetRelease", "WidgetRead", "WidgetLive", "WidgetDestroyed"]\n'
        'owned-results = ["WidgetCreate"]\nborrowed-parameters = ["WidgetRead.widget"]\n'
        '[native.bindings.resources.WidgetRef]\nownership = "unique"\nrelease = "WidgetRelease"\n'
        + (
            'release-consumption = "always"\ncleanup-status = "discard"\n'
            if status_release
            else ""
        )
    )
    (source / "Resource.btrc").write_text(
        "// Resource.h declarations with a manifest-owned implementation.\n"
    )
    (source / "Shared.btrc").write_text(
        "import ./Resource.btrc;\n"
        "class Holder { public WidgetRef? value; public Holder(int value) { self.value = WidgetCreate(value); } }\n"
        "Holder makeHolder(int value) { return new Holder(value); }\n"
    )
    close = (
        "assert(holder.value != null && holder.value.close() == -37 && alias.close() == -37);"
        if status_release
        else "if (holder.value != null) { holder.value.close(); } alias.close();"
    )
    (source / "Local.btrc").write_text(
        "import ./Resource.btrc;\nimport ./Shared.btrc;\n"
        "void sample() {\n"
        " for (int index = 0; index < 3; index++) { var holder = makeHolder(42); var alias = holder.value;\n"
        "  if (alias == null) { assert(false); return; }\n"
        "  assert(alias.isOpen() && WidgetRead(alias) == 42 && WidgetLive() == 1);\n"
        f"  {close}\n"
        "  assert(!alias.isOpen() && WidgetLive() == 0 && WidgetDestroyed() == index + 1);\n"
        " }\n"
        " assert(WidgetDestroyed() == 3);\n"
        " { var holder = makeHolder(7); assert(WidgetRead(holder.value) == 7 && WidgetLive() == 1); }\n"
        " assert(WidgetLive() == 0 && WidgetDestroyed() == 4);\n"
        ' try { var holder = makeHolder(8); assert(holder.value != null && holder.value.isOpen()); throw "expected"; }\n'
        ' catch (string error) { assert(error == "expected"); }\n'
        " assert(WidgetLive() == 0 && WidgetDestroyed() == 5);\n"
        " var absent = WidgetCreate(-1); assert(absent == null && WidgetRead(absent) == -1); WidgetCreate(9);\n"
        " assert(WidgetLive() == 0 && WidgetDestroyed() == 6);\n}\n"
    )
    (source / "Main.btrc").write_text(
        'import ./Local.btrc;\nint main() { sample(); print("PASS"); return 0; }\n'
    )
    generated = _compile_and_run_native_frontends(
        source, tmp_path, immutable_btrcc, "PASS\n", module_units=module_units
    )
    assert generated["reference"] == generated["selfhost"]


@pytest.mark.parametrize(
    "native_binding", [False, True], ids=["extern", "native-binding"]
)
@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
def test_c_only_imported_module_keeps_its_implementation(
    tmp_path, immutable_btrcc, native_binding, module_units
):
    source = tmp_path / "src"
    source.mkdir()
    (tmp_path / "Counter.h").write_text("int counterNext(void);\n")
    (source / "Counter.c").write_text(
        '#include "../Counter.h"\nstatic int count = 40;\nint counterNext(void) { return ++count; }\n'
    )
    (source / "Counter.btrc").write_text(
        "import ./Counter.c;\n"
        + ("" if native_binding else "extern int counterNext();\n")
    )
    manifest = 'manifest-version = 1\n[package]\nname = "cOnlyImport"\n'
    if native_binding:
        manifest += '[[native.bindings]]\nmodule = "Counter"\nheader = "Counter.h"\nlanguage = "c"\nstandard = "c11"\nsymbols = ["counterNext"]\n'
    (tmp_path / "btrc.toml").write_text(manifest)
    (source / "Shared.btrc").write_text(
        "import ./Counter.btrc;\nint sharedNext() { return counterNext(); }\n"
    )
    (source / "Main.btrc").write_text(
        'import ./Counter.btrc;\nimport ./Shared.btrc;\nint main() { assert(counterNext() == 41); assert(sharedNext() == 42); assert(counterNext() == 43); print("PASS"); return 0; }\n'
    )
    generated = _compile_and_run_native_frontends(
        source, tmp_path, immutable_btrcc, "PASS\n", module_units=module_units
    )
    for frontend, units in generated.items():
        includes = [
            name
            for name, content in units.items()
            if str((source / "Counter.c").resolve()).encode() in content
        ]
        assert len(includes) == 1, (frontend, includes)


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
@pytest.mark.parametrize("addressed", [False, True], ids=["function", "address"])
@pytest.mark.parametrize("generic", [False, True], ids=["class", "generic-class"])
def test_ordered_function_values_normalize_class_signatures(
    tmp_path, immutable_btrcc, module_units, addressed, generic
):
    source = tmp_path.resolve() / "source"
    source.mkdir()
    (tmp_path / "btrc.toml").write_text(
        'manifest-version = 1\n[package]\nname = "orderedCallback"\n'
    )
    declaration = "Item<T>" if generic else "Item"
    value_type = "T" if generic else "int"
    payload = "Item<int>" if generic else "Item"
    callback = "&receive" if addressed else "receive"
    (source / "Main.btrc").write_text(
        f"""
        class {declaration} {{
            public {value_type} value;
            public Item({value_type} value) {{ self.value = value; }}
        }}
        static int calls = 0;
        int next() {{ calls++; return calls; }}
        int receive({payload} value) {{ return value.value; }}
        int dispatch(int first, int second, CFunction<int, {payload}> callback, {payload} value) {{
            assert(first == 1 && second == 2);
            return callback(value);
        }}
        int main() {{
            var input = new {payload}(42);
            int output = dispatch(next(), next(), {callback}, input);
            assert(output == 42 && calls == 2);
            print("PASS");
            return 0;
        }}
        """
    )
    generated = _compile_and_run_native_frontends(
        source, tmp_path, immutable_btrcc, "PASS\n", module_units=module_units
    )
    assert generated["selfhost"] == generated["reference"]


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
@pytest.mark.parametrize("volatile", [False, True], ids=["plain", "volatile"])
@pytest.mark.parametrize(
    "declaration,local,argument",
    [
        ("", "Value value = 42;", "&value"),
        ("", "Value value = 42; Pointer pointer = &value;", "pointer"),
        (
            "",
            "Value value = 42; Pointer pointer = &value; Pointer* outer = &pointer;",
            "*outer",
        ),
        (
            "struct Record { Pointer output; };",
            "Value value = 42; Record record = {&value};",
            "record.output",
        ),
        (
            "Pointer read(Pointer value) { return value; }",
            "Value value = 42;",
            "read(&value)",
        ),
        (
            "",
            "Value value = 42; bool condition = true; Pointer first = &value; Pointer second = &value;",
            "condition ? first : second",
        ),
        ("", "Value values[2] = {42, 43};", "values"),
    ],
    ids=[
        "address",
        "identifier",
        "dereference",
        "field",
        "call-result",
        "conditional",
        "array",
    ],
)
def test_ordered_pointer_aliases_preserve_qualifiers(
    tmp_path, immutable_btrcc, module_units, volatile, declaration, local, argument
):
    source = tmp_path.resolve() / "source"
    source.mkdir()
    (tmp_path / "btrc.toml").write_text(
        'manifest-version = 1\n[package]\nname = "orderedPointer"\n'
    )
    value_type = "volatile int" if volatile else "unsigned long"
    (source / "Main.btrc").write_text(
        f"""
        typedef {value_type} Value;
        typedef Value* Pointer;
        {declaration}
        static int calls = 0;
        int next() {{ calls++; return calls; }}
        bool capture(int first, int second, Pointer input) {{
            assert(first == 1 && second == 2);
            return *input == 42;
        }}
        int main() {{
            {local}
            assert(capture(next(), next(), {argument}));
            assert(calls == 2);
            print("PASS");
            return 0;
        }}
        """
    )
    generated = _compile_and_run_native_frontends(
        source, tmp_path, immutable_btrcc, "PASS\n", module_units=module_units
    )
    assert generated["selfhost"] == generated["reference"]


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
@pytest.mark.parametrize(
    "local,argument",
    [
        ("", "&handle"),
        ("Slot* pointer = &handle;", "pointer"),
        (
            "Slot* first = &handle; Slot* second = &handle; bool condition = true;",
            "condition ? first : second",
        ),
    ],
    ids=["address", "identifier", "conditional"],
)
def test_ordered_const_handle_slots_preserve_mutable_pointees(
    tmp_path, immutable_btrcc, module_units, local, argument
):
    source = tmp_path.resolve() / "source"
    source.mkdir()
    (tmp_path / "btrc.toml").write_text(
        'manifest-version = 1\n[package]\nname = "orderedConstSlot"\n'
    )
    (source / "Main.btrc").write_text(
        f"""
        typedef int* Handle;
        typedef const Handle Slot;
        static int calls = 0;
        int next() {{ calls++; return calls; }}
        bool capture(int first, int second, Slot* input) {{
            assert(first == 1 && second == 2 && **input == 42);
            **input = 43;
            return true;
        }}
        int main() {{
            int value = 42;
            Slot handle = &value;
            {local}
            assert(capture(next(), next(), {argument}));
            assert(calls == 2 && value == 43);
            print("PASS");
            return 0;
        }}
        """
    )
    generated = _compile_and_run_native_frontends(
        source, tmp_path, immutable_btrcc, "PASS\n", module_units=module_units
    )
    assert generated["selfhost"] == generated["reference"]


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
@pytest.mark.parametrize("method", [False, True], ids=["function", "method"])
@pytest.mark.parametrize(
    "kind,collection,literal,assertion",
    [
        (
            "Vector",
            "Vector<string>",
            '["first", "second"]',
            'values.length == 2 && values.get(0) == "first" && values.get(1) == "second"',
        ),
        (
            "Map",
            "Map<string, int>",
            '{"first": 41, "second": 42}',
            'values.get("first") == 41 && values.get("second") == 42',
        ),
    ],
    ids=["vector", "map"],
)
def test_collection_construction_cleanup_matches_frontends(
    tmp_path,
    immutable_btrcc,
    module_units,
    method,
    kind,
    collection,
    literal,
    assertion,
):
    source = tmp_path.resolve() / "source"
    source.mkdir()
    (tmp_path / "btrc.toml").write_text(
        'manifest-version = 1\n[package]\nname = "collectionConstruction"\n'
    )
    declaration = f"{collection} makeValues() {{ return {literal}; }}"
    if method:
        declaration = "class Factory { public Factory() {} public " + declaration + " }"
    setup = "var factory = new Factory();" if method else ""
    call = "factory.makeValues()" if method else "makeValues()"
    (source / "Main.btrc").write_text(
        f"""
        import Library.Core.Collections.{kind};
        {declaration}
        int main() {{
            {setup}
            try {{
                for (int index = 0; index < 3; index++) {{
                    {collection} values = {call};
                    assert({assertion});
                }}
            }} catch (string error) {{ print(error); return 1; }}
            print("PASS");
            return 0;
        }}
        """
    )
    generated = _compile_and_run_native_frontends(
        source, tmp_path, immutable_btrcc, "PASS\n", module_units=module_units
    )
    if not module_units:
        assert generated["reference"] == generated["selfhost"]
        return
    function_name = "Factory_makeValues" if method else "makeValues"
    pattern = re.compile(
        rb"^\w+\* " + function_name.encode() + rb"\([^;\n]*\) \{\n.*?^\}",
        re.MULTILINE | re.DOTALL,
    )
    bodies = {}
    for frontend, units in generated.items():
        main = next(text for name, text in units.items() if ".unit-Main-" in name)
        match = pattern.search(main)
        assert match is not None, (frontend, function_name)
        bodies[frontend] = match.group()
    assert bodies["reference"] == bodies["selfhost"]


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
@pytest.mark.parametrize(
    "kind,collection,literal",
    [
        ("Vector", "Vector<Item>", "[new Item(), makeItem(iteration)]"),
        ("Map", "Map<int, Item>", "{1: new Item(), 2: makeItem(iteration)}"),
    ],
    ids=["vector", "map"],
)
def test_collection_construction_cleanup_survives_try_reentry(
    tmp_path, immutable_btrcc, module_units, kind, collection, literal
):
    source = tmp_path.resolve() / "source"
    source.mkdir()
    (tmp_path / "btrc.toml").write_text(
        'manifest-version = 1\n[package]\nname = "collectionReentry"\n'
    )
    (source / "Main.btrc").write_text(
        f"""
        import Library.Core.Collections.{kind};
        int alive = 0;
        class Item {{
            public Item() {{ alive++; }}
            public void __del__() {{ alive--; }}
        }}
        Item makeItem(int iteration) {{
            if (iteration == 1) {{ throw "expected"; }}
            return new Item();
        }}
        int main() {{
            int caught = 0;
            for (int iteration = 0; iteration < 3; iteration++) {{
                try {{
                    {collection} values = {literal};
                    assert(values.length == 2 && alive == 2);
                }} catch (string error) {{
                    assert(error == "expected");
                    caught++;
                }}
                assert(alive == 0);
            }}
            assert(caught == 1);
            print("PASS");
            return 0;
        }}
        """
    )
    _compile_and_run_native_frontends(
        source, tmp_path, immutable_btrcc, "PASS\n", module_units=module_units
    )


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
@pytest.mark.parametrize("reverse", [False, True], ids=["source", "reverse"])
@pytest.mark.parametrize("inherited", [False, True], ids=["independent", "inherited"])
def test_interface_declarations_preserve_source_order(
    tmp_path, immutable_btrcc, module_units, reverse, inherited
):
    source = tmp_path / "src"
    source.mkdir()
    (tmp_path / "btrc.toml").write_text(
        'manifest-version = 1\n[package]\nname = "interfaceOrder"\n'
    )
    parent = " extends IShort" if inherited else ""
    declarations = [
        "interface IShort { int read(); }",
        f"interface ILongName{parent} {{ int write(int value); }}",
    ]
    if reverse:
        declarations.reverse()
    (source / "Owners.btrc").write_text(
        "\n".join(declarations)
        + """
int alive = 0;
class Buffer implements IShort, ILongName {
    public int stored;
    public Buffer() { self.stored = 1; alive++; }
    public void __del__() { alive--; }
    public int read() { return self.stored; }
    public int write(int value) { self.stored = value; return value; }
}
"""
    )
    inherited_check = "assert(writer.read() == 41);" if inherited else ""
    (source / "Main.btrc").write_text(
        """import ./Owners.btrc;
int consume(IShort reader, ILongName writer) {
    int initial = reader.read();
    int changed = writer.write(41);
"""
        + inherited_check
        + """
    return initial + changed;
}
int main() {
    try {
        var buffer = new Buffer();
        IShort reader = buffer;
        ILongName writer = buffer;
        assert(consume(reader, writer) == 42);
        assert(reader.read() == 41 && alive == 1);
    } catch (string message) {
        assert(false);
    }
    assert(alive == 0);
    print("PASS");
    return 0;
}
"""
    )
    generated = _compile_and_run_native_frontends(
        source, tmp_path, immutable_btrcc, "PASS\n", module_units=module_units
    )
    assert generated["reference"] == generated["selfhost"]


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
@pytest.mark.parametrize("readonly", [False, True], ids=["mutable", "readonly"])
@pytest.mark.parametrize("effectful", [False, True], ids=["plain", "ordered"])
def test_span_construction_and_arguments_match_frontends(
    tmp_path, immutable_btrcc, module_units, readonly, effectful
):
    source = tmp_path / "src"
    source.mkdir()
    (tmp_path / "btrc.toml").write_text(
        'manifest-version = 1\n[package]\nname = "spanOrder"\n'
    )
    element = "const int" if readonly else "int"
    data = "selectData(values)" if effectful else "values"
    extent = "selectExtent()" if effectful else "(size_t)3"
    index = "nextIndex()" if effectful else "indexValue"
    output = "selectOutput()" if effectful else "&output"
    value = "nextValue()" if effectful else "41"
    writes = (
        ""
        if readonly
        else f"""
    trace = 0;
    assert(view.trySet({index}, {value}));
    assert(trace == {35 if effectful else 0} && values[1] == 41);
    indexValue = (size_t)3;
    trace = 0;
    assert(!view.trySet({index}, {value}));
    assert(trace == {35 if effectful else 0} && values[1] == 41);
    trace = 0;
    assert(!missing.trySet({index}, {value}));
    assert(trace == {35 if effectful else 0});
"""
    )
    (source / "Operations.btrc").write_text(
        """int trace = 0;
int output = 0;
size_t indexValue = (size_t)1;
int* selectData(int* storage) { trace = trace * 10 + 1; return storage; }
size_t selectExtent() { trace = trace * 10 + 2; return (size_t)3; }
size_t nextIndex() { trace = trace * 10 + 3; return indexValue; }
int* selectOutput() { trace = trace * 10 + 4; return &output; }
int nextValue() { trace = trace * 10 + 5; return 41; }
void probe() {
    int values[3] = {11, 13, 17};
"""
        + f"""    Span<{element}> view = Span(({element}*){data}, {extent});
    assert(trace == {12 if effectful else 0} && view.length() == (size_t)3);
    trace = 0;
    assert(view.tryGet({index}, {output}));
    assert(trace == {34 if effectful else 0} && output == 13);
    indexValue = (size_t)3;
    trace = 0;
    assert(!view.tryGet({index}, {output}));
    assert(trace == {34 if effectful else 0} && output == 13);
    Span<{element}> missing = Span(({element}*)null, (size_t)1);
    indexValue = (size_t)0;
    trace = 0;
    assert(!missing.tryGet({index}, {output}));
    assert(trace == {34 if effectful else 0} && output == 13);
    indexValue = (size_t)1;
"""
        + writes
        + """
    int fixed[2 + 1] = {7, 11, 19};
    Span<int> fixedView = Span(fixed);
    assert(fixedView.length() == (size_t)3);
    output = 0;
    assert(fixedView.tryGet((size_t)2, &output) && output == 19);
}
"""
    )
    (source / "Main.btrc").write_text(
        'import ./Operations.btrc;\nint main() { probe(); print("PASS"); return 0; }\n'
    )
    generated = _compile_and_run_native_frontends(
        source, tmp_path, immutable_btrcc, "PASS\n", module_units=module_units
    )
    assert generated["reference"] == generated["selfhost"]


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
@pytest.mark.parametrize(
    "backing, extent, index",
    [("values", 3, 1), ("values", 3, 3), ("null", 3, 1), ("values", 0, 0)],
    ids=["valid", "out-of-bounds", "null", "empty"],
)
def test_span_argument_exceptions_precede_bounds_checks(
    tmp_path, immutable_btrcc, module_units, backing, extent, index
):
    source = tmp_path / "src"
    source.mkdir()
    (tmp_path / "btrc.toml").write_text(
        'manifest-version = 1\n[package]\nname = "spanThrows"\n'
    )
    (source / "Operations.btrc").write_text(
        """int trace = 0;
int caught = 0;
int values[3] = {11, 13, 17};
int* selectData(int* storage) { trace = trace * 10 + 1; return storage; }
size_t throwingExtent() { trace = trace * 10 + 2; throw "extent"; }
int throwingValue() { trace = trace * 10 + 5; throw "value"; }
"""
        + f"size_t nextIndex() {{ trace = trace * 10 + 3; return (size_t){index}; }}\n"
        + """void probe() {
    try {
        Span<int> impossible = Span(selectData(values), throwingExtent());
        assert(impossible.length() == (size_t)3);
    } catch (string error) {
        assert(error == "extent" && trace == 12);
        caught++;
    }
    assert(caught == 1);
    trace = 0;
"""
        + f"    Span<int> view = Span((int*){backing}, (size_t){extent});\n"
        + """    try {
        bool stored = view.trySet(nextIndex(), throwingValue());
        assert(!stored);
    } catch (string error) {
        assert(error == "value");
        caught++;
    }
    assert(caught == 2 && trace == 35 && values[1] == 13);
}
"""
    )
    (source / "Main.btrc").write_text(
        'import ./Operations.btrc;\nint main() { probe(); print("PASS"); return 0; }\n'
    )
    _compile_and_run_native_frontends(
        source, tmp_path, immutable_btrcc, "PASS\n", module_units=module_units
    )


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
@pytest.mark.parametrize(
    "field_kind", ["scalar", "chain", "readonly-pointer", "managed"]
)
def test_owned_field_alias_storage_matches_frontends(
    tmp_path, immutable_btrcc, module_units, field_kind
):
    source = tmp_path / "src"
    source.mkdir()
    (tmp_path / "btrc.toml").write_text(
        'manifest-version = 1\n[package]\nname = "ownedFieldAlias"\n'
    )
    managed = field_kind == "managed"
    declarations = {
        "scalar": "typedef unsigned long long Value;\n",
        "chain": "typedef unsigned long long Token;\ntypedef Token Value;\n",
        "readonly-pointer": "typedef const int* Value;\nint storage = 41;\n",
        "managed": """int payloads = 0;
class Payload {
    public int number;
    public Payload(int number) { self.number = number; payloads++; }
    public void __del__() { payloads--; }
}
typedef Payload Value;
""",
    }[field_kind]
    value = (
        "new Payload(41)"
        if managed
        else "&storage"
        if field_kind == "readonly-pointer"
        else "41ULL"
    )
    (source / "Entries.btrc").write_text(
        declarations
        + """int alive = 0;
int calls = 0;
class Entry {
    public Value value;
    public Entry(Value value) { self.value = value; alive++; }
    public void __del__() { alive--; }
}
Entry createEntry(bool fail) {
    calls++;
"""
        + f"    Entry entry = new Entry({value});\n"
        + """    if (fail) { throw "factory"; }
    return entry;
}
"""
    )
    inspect = (
        "value.number == 41 && payloads == 1"
        if managed
        else "value == &storage && *value == 41"
        if field_kind == "readonly-pointer"
        else "value == 41ULL"
    )
    payload_check = "assert(payloads == 0);" if managed else ""
    (source / "Operations.btrc").write_text(
        "import ./Entries.btrc;\n"
        + """void probe() {
    for (int iteration = 0; iteration < 3; iteration++) {
        try {
            Value value = createEntry(iteration == 1).value;
"""
        + f"            assert({inspect});\n"
        + """            assert(alive == 0 && calls == iteration + 1);
            assert(iteration != 1);
        } catch (string message) {
            assert(message == "factory" && iteration == 1);
        }
        assert(alive == 0 && calls == iteration + 1);
"""
        + f"        {payload_check}\n"
        + """    }
}
"""
    )
    storage_import = (
        "import ./Entries.btrc;\n" if field_kind == "readonly-pointer" else ""
    )
    storage_check = "assert(storage == 41);" if field_kind == "readonly-pointer" else ""
    (source / "Main.btrc").write_text(
        "import ./Operations.btrc;\n"
        + storage_import
        + f'int main() {{ try {{ probe(); {storage_check} print("PASS"); }} '
        + "catch (string message) { assert(false); } return 0; }\n"
    )
    generated = _compile_and_run_native_frontends(
        source, tmp_path, immutable_btrcc, "PASS\n", module_units=module_units
    )
    assert generated["reference"] == generated["selfhost"]


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
@pytest.mark.parametrize("cyclic", [False, True], ids=["acyclic", "cycle"])
def test_alias_field_cycle_visitors_match_frontends(
    tmp_path, immutable_btrcc, module_units, cyclic
):
    source = tmp_path / "src"
    source.mkdir()
    (tmp_path / "btrc.toml").write_text(
        'manifest-version = 1\n[package]\nname = "visitorAlias"\n'
    )
    acyclic = """int alive = 0;
class Payload {
 public int number;
 public Payload(int value) { self.number = value; alive++; }
 public void __del__() { alive--; }
}
typedef Payload Value;
class Holder {
 public Value value;
 public Holder(Value value) { self.value = value; }
 public void replace(Value value) { self.value = value; }
}
void exercise() {
 var first = new Holder(new Payload(41));
 assert(first.value.number == 41 && alive == 1);
 first.replace(new Payload(42));
 assert(first.value.number == 42 && alive == 1);
}
"""
    cycle = """int alive = 0;
class Link {
 public LinkAlias? next;
 public Link() { alive++; }
 public void connect(LinkAlias value) { self.next = value; }
 public void __del__() { alive--; }
}
typedef Link LinkAlias;
void exercise() {
 var first = new Link();
 var second = new Link();
 first.connect(second);
 second.connect(first);
 assert(alive == 2 && first.next == second && second.next == first);
}
"""
    (source / "Operations.btrc").write_text(cycle if cyclic else acyclic)
    (source / "Main.btrc").write_text(
        'import ./Operations.btrc;\nint main() { try { exercise(); assert(alive == 0); print("PASS"); } '
        "catch (string error) { assert(false); } return 0; }\n"
    )
    generated = _compile_and_run_native_frontends(
        source, tmp_path, immutable_btrcc, "PASS\n", module_units=module_units
    )
    assert generated["reference"] == generated["selfhost"]


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
@pytest.mark.parametrize(
    "kind", ["independent", "dependent", "forward", "callback", "qualified"]
)
def test_owned_typedefs_precede_shared_aliases(
    tmp_path, immutable_btrcc, module_units, kind
):
    source = tmp_path / "src"
    source.mkdir()
    (tmp_path / "btrc.toml").write_text(
        'manifest-version = 1\n[package]\nname = "aliasOrder"\n'
    )
    imported = "typedef int ImportedCount;\nImportedCount increment(ImportedCount value) { return value + 1; }\n"
    local = {
        "independent": "typedef int LocalCount;",
        "dependent": "typedef ImportedCount LocalCount;",
        "forward": "typedef LocalTail LocalCount; typedef ImportedCount LocalTail;",
    }.get(kind, "")
    operation = (
        local
        + "\nLocalCount combine(ImportedCount value) { LocalCount result = increment(value); return result + 1; }\n"
    )
    setup = ""
    argument = "39"
    if kind == "callback":
        imported = "typedef CFunction<int, int> ImportedTransform;\nint twice(int value) { return value * 2; }\n"
        operation = (
            "typedef CFunction<int, int> LocalTransform;\n"
            "int combine(ImportedTransform callback) { LocalTransform local = callback; return local(20) + 1; }\n"
        )
        argument = "twice"
    elif kind == "qualified":
        imported = "typedef const int* ImportedPointer;\nImportedPointer identity(ImportedPointer value) { return value; }\n"
        operation = (
            "typedef const int* LocalPointer;\n"
            "int combine(ImportedPointer value) { LocalPointer local = identity(value); return *local + 1; }\n"
        )
        setup = "int storage = 40; "
        argument = "&storage"
    (source / "Imported.btrc").write_text(imported)
    (source / "Operations.btrc").write_text("import ./Imported.btrc;\n" + operation)
    (source / "Main.btrc").write_text(
        "import ./Imported.btrc;\nimport ./Operations.btrc;\n"
        f'int main() {{ {setup}assert(combine({argument}) == 41); print("PASS"); return 0; }}\n'
    )
    generated = _compile_and_run_native_frontends(
        source, tmp_path, immutable_btrcc, "PASS\n", module_units=module_units
    )
    assert generated["reference"] == generated["selfhost"]


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
@pytest.mark.parametrize(
    "record_order", [("Alpha", "Beta", "Gamma"), ("Beta", "Gamma", "Alpha")]
)
@pytest.mark.parametrize("nested", [False, True], ids=["independent", "nested"])
def test_native_record_input_declarations_match_frontends(
    tmp_path, immutable_btrcc, module_units, record_order, nested
):
    source = tmp_path / "src"
    source.mkdir()
    child = "const Gamma* child;" if nested else ""
    child_value = " + value->child->value" if nested else ""
    (tmp_path / "Records.h").write_text(
        "#pragma once\n"
        "typedef struct Gamma { int value; } Gamma;\n"
        f"typedef struct Alpha {{ int value; {child} }} Alpha;\n"
        "typedef struct Beta { int value; } Beta;\n"
        f"static inline int readAlpha(const Alpha* value) {{ return value->value{child_value}; }}\n"
        "static inline int readBeta(const Beta* value) { return value->value; }\n"
        "static inline int readGamma(const Gamma* value) { return value->value; }\n"
    )
    (tmp_path / "btrc.toml").write_text(
        'manifest-version = 1\n[package]\nname = "recordInputOrder"\n'
        '[[native.bindings]]\nmodule = "Records"\nheader = "Records.h"\nlanguage = "c"\nstandard = "c11"\n'
        'symbols = ["Alpha", "Beta", "Gamma", "readAlpha", "readBeta", "readGamma"]\n'
        f"owned-records = {json.dumps(record_order)}\n"
        'record-inputs = ["readAlpha.value", "readBeta.value", "readGamma.value"]\n'
        + (
            '[native.bindings.object-fields]\n"Alpha.child" = "Gamma"\n'
            if nested
            else ""
        )
    )
    (source / "Records.btrc").write_text("// Native record input projections.\n")
    initialize = "alpha.child = gamma;" if nested else ""
    expected = 49 if nested else 42
    (source / "Reader.btrc").write_text(
        "import ./Records.btrc;\n"
        "int read() {\n"
        "    var alpha = AlphaInput(); alpha.value = 20;\n"
        "    var beta = BetaInput(); beta.value = 15;\n"
        "    var gamma = GammaInput(); gamma.value = 7;\n"
        f"    {initialize}\n"
        "    return readAlpha(alpha) + readBeta(beta) + readGamma(gamma);\n}\n"
    )
    (source / "Main.btrc").write_text(
        f'import ./Reader.btrc;\nint main() {{ assert(read() == {expected}); print("PASS"); return 0; }}\n'
    )
    generated = _compile_and_run_native_frontends(
        source, tmp_path, immutable_btrcc, "PASS\n", module_units=module_units
    )
    assert generated["reference"] == generated["selfhost"]


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
@pytest.mark.parametrize(
    "dispatch", [False, True], ids=["field-only", "interface-call"]
)
def test_generic_interface_tables_retain_implementation_dependencies(
    tmp_path, immutable_btrcc, module_units, dispatch
):
    source = tmp_path / "src"
    source.mkdir()
    (source / "Box.btrc").write_text("""interface IValue { int read(); }
class Helper<T> {
 public T value;
 public Helper(T value) { self.value = value; }
 public int answer() { return 42; }
}
class Box<T> implements IValue {
 public T value;
 public Box(T value) { self.value = value; }
 public int read() {
  var helper = new Helper<T>(self.value);
  return helper.answer();
 }
}
""")
    use = (
        "IValue value = box; assert(value.read() == 42);"
        if dispatch
        else "assert(box.value == 7);"
    )
    (source / "Main.btrc").write_text(
        "import ./Box.btrc;\nint main() { var box = new Box<int>(7); "
        + use
        + ' print("PASS"); return 0; }\n'
    )
    generated = _compile_and_run_native_frontends(
        source, tmp_path, immutable_btrcc, "PASS\n", module_units=module_units
    )
    assert generated["reference"] == generated["selfhost"]


def test_generic_interface_demand_survives_validation_record_replay(
    tmp_path, immutable_btrcc
):
    NativeBindingPackage.require_reader()
    assert C_COMPILER is not None
    workspace = _Workspace(tmp_path.resolve())
    (workspace.modules / "Box.btrc").write_text("""interface IValue { int read(); }
class Box<T> implements IValue {
 public T value;
 public Box(T value) { self.value = value; }
 public int read() { return 42; }
}
""")
    (workspace.modules / "Version.btrc").write_text("int version() { return 0; }\n")
    (workspace.modules / "Main.btrc").write_text(
        "import ./Box.btrc;\nimport ./Version.btrc;\n"
        "int main() { IValue box = new Box<int>(7); assert(box.read() == 42); "
        'assert(version() == 0); print("PASS"); return 0; }\n'
    )
    previous = None
    for phase in ("cold", "edit", "verify", "fresh"):
        if phase == "edit":
            workspace.edit("Version.btrc", "return 0;", "return 1 - 1;")
        if phase == "fresh":
            shutil.rmtree(workspace.cache)
        output = workspace.root / phase
        _, units, primary, log = _btrcc_build_logged(
            immutable_btrcc,
            workspace,
            "Main.btrc",
            output,
            {"BTRC_VERIFY_VALIDATION_RECORDS": "1"} if phase == "verify" else None,
            jobs=1,
        )
        if phase == "edit":
            assert _validation_records(log)["replayed"] > 0
        if phase in {"verify", "fresh"}:
            assert (units, primary) == previous
        executable = output / "program"
        compiled = subprocess.run(
            [
                *C_COMPILER,
                "-std=c11",
                "-pedantic-errors",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-O2",
                *map(str, sorted(output.glob("program*.c"))),
                "-o",
                str(executable),
                "-lm",
                "-lpthread",
            ],
            capture_output=True,
            text=True,
            timeout=180,
        )
        assert compiled.returncode == 0, compiled.stderr
        ran = subprocess.run(
            [str(executable)], capture_output=True, text=True, timeout=30
        )
        assert ran.returncode == 0 and ran.stdout == "PASS\n", (
            phase,
            ran.stdout,
            ran.stderr,
        )
        previous = units, primary


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
@pytest.mark.parametrize("shape", ["cycle", "scalar", "phantom"])
def test_generic_interface_cycles_preserve_retained_owners(
    tmp_path, immutable_btrcc, module_units, shape
):
    source = tmp_path / "src"
    source.mkdir()
    argument, value = ("int", "7") if shape == "scalar" else ("Owner", "owner")
    field = "" if shape == "phantom" else "public T value;"
    initialize = "" if shape == "phantom" else "self.value = value;"
    (source / "Graph.btrc").write_text(f"""int destroyed = 0;
interface ILink {{ int tag(); }}
class Box<T> implements ILink {{
 public Box(T value) {{ {initialize} }}
 {field}
 public int tag() {{ return 1; }}
 public void __del__() {{ destroyed++; }}
}}
class Owner {{
 public ILink? edge = null;
 public void __del__() {{ destroyed++; }}
}}
Owner build() {{
 Owner owner = new Owner();
 Box<{argument}> link = new Box<{argument}>({value});
 owner.edge = link;
 return owner;
}}
void exercise() {{
 Owner retained = build();
 assert(destroyed == 0);
 assert(retained.edge != null && retained.edge.tag() == 1);
}}
""")
    (source / "Main.btrc").write_text(
        'import ./Graph.btrc;\nint main() { exercise(); assert(destroyed == 2); print("PASS"); return 0; }\n'
    )
    generated = _compile_and_run_native_frontends(
        source, tmp_path, immutable_btrcc, "PASS\n", module_units=module_units
    )
    assert generated["reference"] == generated["selfhost"]


@pytest.mark.parametrize("jobs", [1, 2])
def test_reference_generic_demand_tracks_cached_caller_edits(
    tmp_path, monkeypatch, jobs
):
    assert C_COMPILER is not None
    sanitizer = require_sanitizers(tmp_path)
    workspace = _Workspace(tmp_path.resolve())
    (workspace.modules / "Main.btrc").write_text(
        'import ./Operations.btrc;\nint main() { assert(probe() == 41); print("PASS"); return 0; }\n'
    )
    body = """import Library.Core.Collections.Map;
import Library.Core.Collections.Vector;
int probe() {
    try {
        Map<int, int> values = {7: 41, 9: 43};
        Vector<int>? spare = /* demand */;
        assert(spare == null || spare.length == 0);
        return values.get(7);
    } catch (string message) { assert(false); }
    return 0;
}
"""
    monkeypatch.setenv("BTRC_CACHE_DIR", str(workspace.cache))
    previous = None
    baseline = None
    observed = []
    expected_states = []
    for phase, demand, expected in (
        ("cold", False, {"lowered": 17, "reused": 0}),
        ("warm", False, {"lowered": 0, "reused": 17}),
        ("add", True, {"lowered": 2, "reused": 15}),
        ("added-warm", True, {"lowered": 0, "reused": 17}),
        ("remove", False, {"lowered": 1, "reused": 16}),
        ("removed-warm", False, {"lowered": 0, "reused": 17}),
    ):
        constructor = "new Vector<int>()" if demand else "null"
        (workspace.modules / "Operations.btrc").write_text(
            body.replace("/* demand */", constructor)
        )
        output = tmp_path / phase
        output.mkdir()
        entry = workspace.modules / "Main.btrc"
        result = Compiler(cache=CompilerCache()).compile(
            entry.read_text(),
            str(entry),
            CompilerOptions(
                units_prefix=str(output / "program"),
                module_units=True,
                module_jobs=jobs,
                generated_c_path=str(output / "program.c"),
            ),
        )
        assert result.successful, (result.failure, result.diagnostics)
        counters = {
            "lowered": len(result.module_units_lowered),
            "reused": len(result.module_units_reused),
        }
        units = {
            f"program.{name}.c": text
            for name, text in zip(result.unit_names, result.c_units, strict=True)
        }
        generated = {"program.c": result.c_source, **units}
        for name, text in generated.items():
            (output / name).write_text(text)
        if phase == "cold":
            baseline = generated
        if "warm" in phase:
            assert generated == previous
        if phase == "remove":
            assert generated == baseline
        vector = next(
            text
            for name, text in units.items()
            if name.startswith("program.unit-Vector-")
        )
        present = "btrc_Vector_int* btrc_Vector_int_new(void) {" in vector
        observed.append((phase, counters, present))
        expected_states.append((phase, expected, demand))
        for mode, compiler, flags, environment in (
            ("strict", C_COMPILER, ["-O2"], None),
            (
                "sanitized",
                sanitizer.command,
                ["-O1", "-fsanitize=address,undefined", "-fno-omit-frame-pointer"],
                sanitizer_environment(sanitizer),
            ),
        ):
            executable = output / mode
            compiled = subprocess.run(
                [
                    *compiler,
                    "-std=c11",
                    "-pedantic-errors",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    *flags,
                    *[str(output / name) for name in sorted(generated)],
                    "-o",
                    str(executable),
                    "-lm",
                    "-lpthread",
                ],
                env=environment,
                capture_output=True,
                text=True,
                timeout=180,
            )
            assert compiled.returncode == 0, compiled.stderr
            ran = subprocess.run(
                [str(executable)],
                env=environment,
                capture_output=True,
                text=True,
                timeout=30,
            )
            assert ran.returncode == 0 and ran.stdout == "PASS\n", (
                phase,
                mode,
                ran.stdout,
                ran.stderr,
            )
        if phase in {"add", "remove"}:
            with monkeypatch.context() as clean_environment:
                clean_environment.setenv(
                    "BTRC_CACHE_DIR", str(tmp_path / f"fresh-{phase}")
                )
                clean = Compiler(cache=CompilerCache()).compile(
                    entry.read_text(), str(entry), result.options
                )
            assert clean.successful, (clean.failure, clean.diagnostics)
            fresh = {
                "program.c": clean.c_source,
                **{
                    f"program.{name}.c": text
                    for name, text in zip(clean.unit_names, clean.c_units, strict=True)
                },
            }
            assert fresh == generated, phase
            assert (
                len(clean.module_units_lowered) == 17 and not clean.module_units_reused
            )
        previous = generated

    assert observed == expected_states


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
@pytest.mark.parametrize("member", ["keys", "values"])
def test_generic_method_sharing_a_field_name_matches_frontends(
    tmp_path, immutable_btrcc, module_units, member
):
    source = tmp_path / "source"
    source.mkdir()
    expected = "name" if member == "keys" else "value"
    (source / "Main.btrc").write_text(f"""import Library.Core.Collections.Map;
import Library.Core.Collections.Vector;
int main() {{
    Map<string, string> aliases = {{"name": "value"}};
    var names = aliases.{member}();
    assert(names.length == 1 && names.get(0) == "{expected}");
    print("PASS");
    return 0;
}}
""")
    generated = _compile_and_run_native_frontends(
        source, tmp_path, immutable_btrcc, "PASS\n", module_units=module_units
    )
    assert generated["reference"] == generated["selfhost"]


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
def test_contextual_nested_literals_retain_insertions_and_conversions(
    tmp_path, immutable_btrcc, module_units
):
    source = tmp_path / "source"
    source.mkdir()
    (source / "Main.btrc").write_text("""import Library.Core.Collections.Map;
import Library.Core.Collections.Vector;
class Token<T> {
 public T value;
 public Token(T value) { self.value = value; }
 public string toString() { return "token"; }
}
typedef Vector<Vector<string>> Nested;
class Holder {
 public Nested values = [[], [new Token<int>(1)]];
 public Holder() {}
}
class Factory<T> {
 public Factory() {}
 public Vector<Vector<T>> build(T value) { return [[], [value]]; }
}
Nested returned() { return [[], [new Token<int>(2)]]; }
void accept(Nested values = [[], [new Token<int>(3)]]) {
 assert(values.length == 2 && values.get(0).length == 0 && values.get(1).get(0) == "token");
}
int main() {
 Nested values = [[], [new Token<int>(4)]];
 accept(values);
 values = [[], [new Token<int>(5)]];
 accept(values);
 accept([[], [new Token<int>(6)]]);
 accept();
 accept(returned());
 accept(new Holder().values);
 accept(new Factory<string>().build("token"));
 Vector<Map<string, string>> maps = [{}, {new Token<int>(7): new Token<int>(8)}];
 assert(maps.get(1).get("token") == "token");
 Vector<Vector<float>> numbers = [[], [1.5, 2.5]];
 assert(numbers.get(1).get(0) == 1.5f && numbers.get(1).get(1) == 2.5f);
 print("PASS");
 return 0;
}
""")
    _compile_and_run_native_frontends(
        source, tmp_path, immutable_btrcc, "PASS\n", module_units=module_units
    )


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
@pytest.mark.parametrize("cycle", [False, True], ids=["acyclic", "cycle"])
def test_generic_class_method_demand_matches_frontends(
    tmp_path, immutable_btrcc, module_units, cycle
):
    source = tmp_path.resolve() / "source"
    source.mkdir()
    (tmp_path / "btrc.toml").write_text(
        'manifest-version = 1\n[package]\nname = "classDemand"\n'
    )
    (source / "Box.btrc").write_text(
        ("import ./Reader.btrc;\n" if cycle else "")
        + """
class Box<T> {
    public T value;
    public Box(T value) { self.value = value; }
    public T read() { return self.value; }
    public T unused() { return self.value; }
    public U select<U>(U value) { return value; }
}
"""
    )
    (source / "Reader.btrc").write_text("""import ./Box.btrc;
int readBox(Box<int> value) { return value.read(); }
int selected(Box<int> value) { return value.select(2); }
""")
    (source / "Main.btrc").write_text("""import ./Box.btrc;
import ./Reader.btrc;
int main() {
    var value = new Box<int>(40);
    CFunction<int, Box<int>> reader = readBox;
    assert(reader(value) + selected(value) == 42);
    print("PASS");
    return 0;
}
""")
    generated = _compile_and_run_native_frontends(
        source, tmp_path, immutable_btrcc, "PASS\n", module_units=module_units
    )
    bodies = {
        frontend: _function_bodies(text.decode() for text in units.values())
        for frontend, units in generated.items()
    }
    assert bodies["reference"] == bodies["selfhost"]
    assert not any("unused" in name for name in bodies["reference"])
    assert any("select" in name for name in bodies["reference"])
    assert generated["reference"] == generated["selfhost"]


def _instance_graph_record(graph, kept=frozenset()):
    return ModuleUnitRecord(
        group="owner",
        text="int marker;\n",
        kept=True,
        exports=tuple(graph.edges),
        releases_cyclable=False,
        defines_entry=False,
        program_release=False,
        helpers=(),
        realtime_roots=(),
        realtime_proofs={},
        graph=graph,
        kept_instances=kept,
    )


@pytest.mark.parametrize(
    "route", ["call", "callback", "global", "macro", "native-method"]
)
@pytest.mark.parametrize("cached", [False, True], ids=["lowered", "cached"])
@pytest.mark.parametrize("dce", [True, False], ids=["pruned", "all"])
def test_instance_demand_keeps_cross_unit_roots_and_cycles(route, cached, dce):
    consumer = IRModule()
    if route in {"call", "callback"}:
        reference = (
            IRCall("genericA")
            if route == "call"
            else IRCall("registerCallback", [IRFunctionRef("genericA")])
        )
        consumer.function_defs = [
            IRFunctionDef(
                "entry", CType("void"), body=IRBlock([IRExprStmt(IRCall("dispatch"))])
            ),
            IRFunctionDef(
                "dispatch",
                CType("void"),
                body=IRBlock([IRExprStmt(reference)]),
                is_static=True,
            ),
        ]
    elif route == "global":
        consumer.global_decls = [
            IRGlobalDecl(
                CType("Callback"),
                "registration",
                IRFunctionRef("genericA"),
                is_static=False,
            )
        ]
    elif route == "macro":
        consumer.preprocessor_decls = [
            IRMacroDef(name="REGISTERED", replacement="&genericA /* genericUnused */")
        ]
    else:
        consumer.objective_c_classes = [
            IRObjectiveCClass(
                "NativeOwner",
                "NSObject",
                methods=[
                    IRObjectiveCMethod(
                        "invoke",
                        CType("void"),
                        [],
                        IRBlock([IRExprStmt(IRCall("genericA"))]),
                    )
                ],
            )
        ]
    left = IRModule(
        function_defs=[
            IRFunctionDef(
                "genericA",
                CType("void"),
                body=IRBlock([IRExprStmt(IRCall("dispatch"))]),
            ),
            IRFunctionDef(
                "dispatch",
                CType("void"),
                body=IRBlock([IRExprStmt(IRCall("genericB"))]),
                is_static=True,
            ),
            IRFunctionDef("genericUnused", CType("void"), body=IRBlock()),
        ]
    )
    right = IRModule(
        function_defs=[
            IRFunctionDef(
                "genericB",
                CType("void"),
                body=IRBlock([IRExprStmt(IRCall("genericA"))]),
            ),
        ]
    )
    units = [consumer, left, right]
    facts = [
        ModuleLoweringFacts(),
        ModuleLoweringFacts({"genericA", "genericUnused", "dispatch"}),
        ModuleLoweringFacts({"genericB"}),
    ]
    states = []
    for name, unit, metadata in zip(
        ["consumer", "left", "right"], units, facts, strict=True
    ):
        graph = ModuleUnitGraph.from_unit(unit, metadata)
        state = _GroupState(
            name,
            name,
            stale=not cached,
            graph=graph if not cached else ModuleUnitGraph(),
        )
        if cached:
            record = replace(_instance_graph_record(graph), group=name)
            state.record = ModuleUnitRecord.from_text(
                record.to_text(), record.text, name
            )
            assert state.record is not None
        states.append(state)
    ModuleUnitCompiler._demand_instances(states, ModuleUnitGraph(), dce=dce)
    assert states[0].kept_instances == frozenset()
    assert states[1].kept_instances == (
        {"genericA"} if dce else {"genericA", "genericUnused"}
    )
    assert states[2].kept_instances == {"genericB"}
    for state, unit, metadata in zip(states, units, facts, strict=True):
        graph = ModuleUnitGraph.from_unit(unit, metadata)
        IROptimizer(
            unit,
            dce=dce,
            module_unit=True,
            unneeded_instances=graph.instances - state.kept_instances,
        ).optimize()
    assert {function.name for function in left.function_defs} == (
        {"genericA", "dispatch"} if dce else {"genericA", "dispatch", "genericUnused"}
    )
    assert {function.name for function in right.function_defs} == {"genericB"}


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("record\t7", "record\t6"),
        ("graph-roots\tgenericA\n", ""),
        ("graph-instances\tgenericA", "graph-instances\tmissing"),
        ("graph-instances\tgenericA", "graph-instances\tgenericA\tgenericA"),
        ("kept-instances\tgenericA", "kept-instances\tmissing"),
        ("kept-instances\tgenericA", "kept-instances\tgenericA\tgenericA"),
        ("@graph-edges\t1", "@graph-edges\t01"),
        ("@graph-edges\t1", "@graph-edges\tgarbage"),
        ("genericA\texternal", "genericA\t"),
    ],
)
def test_instance_graph_records_reject_invalid_cache_payloads(before, after):
    graph = ModuleUnitGraph(
        {"genericA": ("external",)}, ("genericA",), frozenset({"genericA"})
    )
    record = _instance_graph_record(graph, frozenset({"genericA"}))
    payload = record.to_text()
    assert ModuleUnitRecord.from_text(payload, record.text, "owner") == record
    assert before in payload
    assert (
        ModuleUnitRecord.from_text(payload.replace(before, after), record.text, "owner")
        is None
    )


@pytest.mark.parametrize("reference_kind", ["comment", "literal", "reference"])
def test_native_headers_follow_code_references(
    compiler, tmp_path, request, reference_kind
):
    NativeBindingPackage.require_reader()
    root = tmp_path.resolve()
    sources = root / "src"
    sources.mkdir()
    if reference_kind == "comment":
        # The string runtime's declaration comment says "Byte length".
        header = "typedef unsigned char Byte;\nstatic inline Byte nativeByte(void) { return 7; }\n"
        symbol, native_value, body = "nativeByte", "nativeByte()", 'return "hello";'
        expected = "hello\n"
    else:
        header = "enum { ProbeToken = 7 };\n"
        symbol, native_value = "ProbeToken", "ProbeToken"
        if reference_kind == "literal":
            body = r'return "prefix \"ProbeToken\" /* ProbeToken */";'
            expected = 'prefix "ProbeToken" /* ProbeToken */\n'
        else:
            body, expected = 'return f"{(int)ProbeToken}";', "7\n"
    (root / "Probe.h").write_text(header)
    (root / "btrc.toml").write_text(
        'manifest-version = 1\n[package]\nname = "headerReferences"\n'
        '[[native.bindings]]\nmodule = "Foundation"\nheader = "Probe.h"\n'
        f'language = "c"\nstandard = "c11"\nsymbols = ["{symbol}"]\n'
    )
    (sources / "Foundation.btrc").write_text("// Declarations come from Probe.h.\n")
    (sources / "Text.btrc").write_text(
        f"import ./Foundation.btrc;\nstring message() {{ {body} }}\n"
    )
    source = sources / "Main.btrc"
    source.write_text(
        "import ./Foundation.btrc;\nimport ./Text.btrc;\n"
        f"int main() {{ assert({native_value} == 7); print(message()); return 0; }}\n"
    )
    generated, plan = root / "Program.c", root / "Program.json"
    compiled = subprocess.run(
        [
            *_native_command(compiler, request),
            "--no-cache",
            "--strict-imports",
            "--module-units",
            "--jobs",
            "1",
            "--emit-units",
            str(root / "Program"),
            "--emit-link-plan",
            str(plan),
            "-o",
            str(generated),
            str(source),
        ],
        cwd=ROOT,
        env={**os.environ, "BTRC_HOME": str(ROOT / "src")},
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert compiled.returncode == 0, compiled.stderr
    units = list(root.glob("Program.unit-Text-*.c"))
    assert len(units) == 1
    text = units[0].read_text()
    executable = root / "program"
    NativePlanBuilder().build(
        plan_path=plan, generated_c=generated, output=executable, cc=C_COMPILER
    )
    ran = subprocess.run([str(executable)], capture_output=True, text=True, timeout=30)
    assert ran.returncode == 0 and ran.stdout == expected, ran.stdout + ran.stderr
    includes_probe = any(
        "Probe.h" in line for line in text.splitlines() if line.startswith("#include ")
    )
    assert includes_probe == (reference_kind == "reference")


@pytest.mark.parametrize("explicit_headers", [False, True])
def test_runtime_headers_follow_live_unit_dependencies(
    compiler: str, tmp_path, request, explicit_headers
):
    """Derived headers stay with their live uses; source includes stay in every unit."""
    workspace = _Workspace(tmp_path.resolve())
    (workspace.modules / "Leaf.btrc").write_text("int leaf() { return 7; }\n")
    (workspace.modules / "Work.btrc").write_text(
        'int checked(int value) { if (value < 0) { throw "negative"; } return value; }\n'
        "int work() { Atomic<uint> value = Atomic(5u);\n"
        "try { return checked((int)value.load(MemoryOrder.ACQUIRE)); }\n"
        "catch (string error) { return -1; } }\n"
    )
    (workspace.modules / "Main.btrc").write_text(
        ("#include <setjmp.h>\n#include <stdatomic.h>\n" if explicit_headers else "")
        + "import ./Leaf.btrc;\nimport ./Work.btrc;\n"
        + "int main() { return leaf() == 7 && work() == 5 ? 0 : 1; }\n"
    )
    output = workspace.root / "out"
    units = _cli_units(
        _timing_command(compiler, request), workspace, "Main.btrc", output, 1
    )
    if C_COMPILER is None:
        pytest.skip("module-unit execution needs a C compiler")
    executable = output / "program"
    build = subprocess.run(
        [
            *C_COMPILER,
            "-std=c11",
            "-pedantic-errors",
            "-Wall",
            "-Wextra",
            "-Werror",
            *(str(output / name) for name in units),
            "-o",
            str(executable),
            "-lm",
            "-lpthread",
        ],
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert build.returncode == 0, build.stderr
    ran = subprocess.run([str(executable)], capture_output=True, text=True, timeout=30)
    assert ran.returncode == 0, ran.stderr
    leaf = next(text for name, text in units.items() if ".unit-Leaf-" in name)
    work = next(text for name, text in units.items() if ".unit-Work-" in name)
    for header in ("setjmp.h", "stdatomic.h"):
        include = f"#include <{header}>"
        assert (include in leaf) == explicit_headers, (compiler, header, leaf)
        assert (include in work) == (explicit_headers or header != "setjmp.h")
        if explicit_headers:
            assert all(include in text for text in units.values())


@pytest.mark.parametrize("jobs", [1, 2])
def test_selfhost_generic_summaries_survive_demand_pruning(
    tmp_path, immutable_btrcc, jobs
):
    if not os.environ.get("BTRC_NATIVE_HEADER_READER"):
        pytest.skip(
            "self-hosted artifact reuse needs the native header reader identity"
        )
    assert C_COMPILER is not None
    sanitizer = require_sanitizers(tmp_path)
    workspace = _Workspace(tmp_path.resolve())
    (workspace.modules / "Main.btrc").write_text(
        'import ./Operations.btrc;\nint main() { assert(probe() == 41); print("PASS"); return 0; }\n'
    )
    body = """import Library.Core.Collections.Map;
import Library.Core.Collections.Vector;
int probe() {
    try {
        Map<int, int> values = {7: 41, 9: 43};
        Vector<int>? spare = /* demand */;
        assert(spare == null || spare.length == 0);
        return values.get(7);
    } catch (string message) { assert(false); }
    return 0;
}
"""
    previous = None
    baseline = None
    for phase, demand, expected in (
        ("cold", False, {"lowered": 17, "reused": 0}),
        ("warm", False, {"lowered": 0, "reused": 17}),
        ("add", True, {"lowered": 2, "reused": 15}),
        ("added-warm", True, {"lowered": 0, "reused": 17}),
        ("remove", False, {"lowered": 1, "reused": 16}),
        ("removed-warm", False, {"lowered": 0, "reused": 17}),
    ):
        constructor = "new Vector<int>()" if demand else "null"
        (workspace.modules / "Operations.btrc").write_text(
            body.replace("/* demand */", constructor)
        )
        output = tmp_path / phase
        counters, units, primary, _ = _btrcc_build_logged(
            immutable_btrcc, workspace, "Main.btrc", output, jobs=jobs
        )
        assert counters == expected, phase
        generated = {"program.c": primary, **units}
        if phase == "cold":
            baseline = generated
        if "warm" in phase:
            assert generated == previous
        if phase == "remove":
            assert generated == baseline
        vector = next(
            text
            for name, text in units.items()
            if name.startswith("program.unit-Vector-")
        )
        assert ("btrc_Vector_int* btrc_Vector_int_new(void) {" in vector) == demand
        for mode, compiler, flags, environment in (
            ("strict", C_COMPILER, ["-O2"], None),
            (
                "sanitized",
                sanitizer.command,
                ["-O1", "-fsanitize=address,undefined", "-fno-omit-frame-pointer"],
                sanitizer_environment(sanitizer),
            ),
        ):
            executable = output / mode
            compiled = subprocess.run(
                [
                    *compiler,
                    "-std=c11",
                    "-pedantic-errors",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    *flags,
                    *[str(output / name) for name in sorted(generated)],
                    "-o",
                    str(executable),
                    "-lm",
                    "-lpthread",
                ],
                env=environment,
                capture_output=True,
                text=True,
                timeout=180,
            )
            assert compiled.returncode == 0, compiled.stderr
            ran = subprocess.run(
                [str(executable)],
                env=environment,
                capture_output=True,
                text=True,
                timeout=30,
            )
            assert ran.returncode == 0 and ran.stdout == "PASS\n", (
                phase,
                mode,
                ran.stdout,
                ran.stderr,
            )
        previous = generated


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
@pytest.mark.parametrize(
    "reference_global", [False, True], ids=["literal", "reference"]
)
def test_literal_text_does_not_add_module_dependencies(
    tmp_path, immutable_btrcc, module_units, reference_global
):
    source = tmp_path / "src"
    source.mkdir()
    (source / "Data.btrc").write_text(
        "int argument = 7;\nint readArgument() { return argument; }\n"
    )
    (source / "Text.btrc").write_text(
        ("import ./Data.btrc;\n" if reference_global else "")
        + "void display() { "
        + ("assert(argument == 7); " if reference_global else "")
        + 'print("argument"); }\n'
    )
    (source / "Main.btrc").write_text(
        "import ./Data.btrc;\nimport ./Text.btrc;\nint main() { assert(readArgument() == 7); display(); return 0; }\n"
    )
    generated = _compile_and_run_native_frontends(
        source, tmp_path, immutable_btrcc, "argument\n", module_units=module_units
    )
    assert generated["reference"] == generated["selfhost"]


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
@pytest.mark.parametrize("allocated", [False, True], ids=["unused", "allocated"])
def test_module_arc_descriptors_follow_live_constructors(
    tmp_path, immutable_btrcc, module_units, allocated
):
    source = tmp_path / "src"
    source.mkdir()
    (source / "Cell.btrc").write_text(
        """
int alive = 0;
int destroyed = 0;
class Cell<T> {
    public T value;
    public Cell(T value) { self.value = value; alive++; }
    public void __del__() { alive--; destroyed++; }
    public T read() { return self.value; }
}
"""
    )
    initializer = "new Cell<int>(7)" if allocated else "null"
    result = 7 if allocated else 0
    (source / "Graph.btrc").write_text(
        "import ./Cell.btrc;\n"
        f"int exercise() {{ Cell<int>? value = {initializer}; "
        "if (value == null) { return 0; } return value.read(); }\n"
    )
    (source / "Main.btrc").write_text(
        "import ./Cell.btrc;\nimport ./Graph.btrc;\n"
        f"int main() {{ for (int i = 0; i < 20; i++) {{ assert(exercise() == {result}); "
        f"assert(alive == 0 && destroyed == {'i + 1' if allocated else '0'}); }} "
        'print("PASS"); return 0; }\n'
    )
    generated = _compile_and_run_native_frontends(
        source, tmp_path, immutable_btrcc, "PASS\n", module_units=module_units
    )
    assert generated["reference"] == generated["selfhost"]


@pytest.mark.parametrize(
    "helper_kind", ["canonical", "opaque", "catalog-name-override"]
)
@pytest.mark.parametrize("referenced", [False, True], ids=["unused", "referenced"])
def test_shared_declarations_ignore_canonical_helper_locals(helper_kind, referenced):
    shared = SharedDeclarations(
        IRModule(
            global_decls=[
                IRGlobalDecl(CType("int"), "destroyed", is_static=False, is_extern=True)
            ]
        )
    )
    helper = IRHelperDecl.from_runtime(
        RuntimeHelperCatalog().definition("__btrc_tls_state")
    )
    if helper_kind != "canonical":
        if helper_kind == "opaque":
            helper.name = "custom_helper"
        helper.c_source = "static int custom_helper(void) { return destroyed; }"
    unit = IRModule(helper_decls=[helper])
    if referenced:
        unit.function_defs.append(
            IRFunctionDef(
                name="read_destroyed",
                return_type=CType("int"),
                body=IRBlock([IRExprStmt(IRVar("destroyed"))]),
            )
        )

    shared.merge_into(unit)

    assert ("destroyed" in {declaration.name for declaration in unit.global_decls}) == (
        referenced or helper_kind != "canonical"
    )


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
@pytest.mark.parametrize("storage", ["field", "vector"])
def test_native_release_slots_have_no_arc_edges(
    tmp_path, native_project, immutable_btrcc, module_units, storage
):
    from tests.unit.python.native_import_fixtures import resource_project

    source, _sdk, _triple = resource_project.__wrapped__(native_project)
    header = tmp_path / "Foundation.h"
    text = header.read_text()
    counts = "static int widgetLive = 0, widgetDestroyed = 0;"
    assert text.count(counts) == 1
    header.write_text(text.replace(counts, "extern int widgetLive, widgetDestroyed;"))
    (source.parent / "Resource.c").write_text(
        "int widgetLive = 0, widgetDestroyed = 0;\n"
    )
    manifest = tmp_path / "btrc.toml"
    manifest.write_text(
        manifest.read_text()
        + '\n[[native.sources]]\npath = "src/Resource.c"\nlanguage = "c"\nstandard = "c11"\nmodules = ["Foundation"]\n'
    )
    declaration = (
        "class Holder { public WidgetRef? value; public Holder(WidgetRef? value) { self.value = value; } }\n"
        if storage == "field"
        else ""
    )
    operation = (
        "var holder = Holder(owner); release owner; release holder.value; "
        "assert(holder.value == null); release holder.value; release holder;"
        if storage == "field"
        else "Vector<WidgetRef> values = []; values.push(owner); release owner; values.free(); release values;"
    )
    source.write_text(
        "import ./Foundation.btrc;\n"
        + ("import Library.Core.Collections.Vector;\n" if storage == "vector" else "")
        + declaration
        + "int main() {\nfor (int index = 0; index < 4; index++) {\n"
        + "var owner = WidgetCreate(41); assert(owner != null); if (owner == null) { return 1; }\n"
        + operation
        + "\nassert(WidgetLive() == 0 && WidgetDestroyed() == index + 1);\n}\nreturn 0;\n}\n"
    )
    generated = _compile_and_run_native_frontends(
        source.parent, tmp_path, immutable_btrcc, "", module_units=module_units
    )
    assert generated["reference"] == generated["selfhost"]


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
@pytest.mark.parametrize("cyclic", [False, True], ids=["acyclic", "cycle"])
@pytest.mark.parametrize("receiver", ["self", "variable"])
@pytest.mark.parametrize("guarded", [False, True], ids=["plain", "unwind"])
def test_explicit_field_release_preserves_owner_and_cleanup(
    tmp_path, immutable_btrcc, module_units, cyclic, receiver, guarded
):
    source = tmp_path / "src"
    source.mkdir()
    edge = "public Owner? owner = null;" if cyclic else ""
    connect = "self.child.owner = self;" if cyclic else ""
    method = "public void clear() { release self.child; }" if receiver == "self" else ""
    clear = "owner.clear();" if receiver == "self" else "release owner.child;"
    operation = (
        f'try {{ {clear} throw "done"; }} catch (string error) {{ assert(error == "done"); }}'
        if guarded
        else clear
    )
    (source / "Owners.btrc").write_text(f"""
int children = 0;
int owners = 0;
class Child {{
    {edge}
    public Child() {{ children++; }}
    public void __del__() {{ children--; }}
}}
class Owner {{
    public Child? child = null;
    public Owner() {{ owners++; }}
    public void __del__() {{ owners--; }}
    public void attach() {{ self.child = new Child(); {connect} }}
    {method}
}}
void exercise() {{
    Owner owner = new Owner();
    owner.attach();
    assert(owners == 1 && children == 1);
    {operation}
    assert(owner.child == null && children == 0 && owners == 1);
}}
""")
    (source / "Main.btrc").write_text(
        "import ./Owners.btrc;\nint main() { for (int i = 0; i < 20; i++) { exercise(); "
        'assert(children == 0 && owners == 0); } print("PASS"); return 0; }\n'
    )
    generated = _compile_and_run_native_frontends(
        source, tmp_path, immutable_btrcc, "PASS\n", module_units=module_units
    )
    assert generated["reference"] == generated["selfhost"]


@pytest.mark.parametrize("kind", ["interface", "base"])
@pytest.mark.parametrize("static", [False, True], ids=["free", "class-method"])
def test_default_helpers_use_stabilized_argument_types(
    tmp_path, immutable_btrcc, kind, static
):
    source = tmp_path / "source"
    source.mkdir()
    parent = "IBackend" if kind == "interface" else "Base"
    declarations = (
        "interface IBackend { int number(); }\n"
        "class Backend implements IBackend { public int number() { return 42; } }\n"
        if kind == "interface"
        else "class Base { public int number() { return 42; } }\nclass Backend extends Base {}\n"
    )
    setup = (
        "class Setup {\n"
        f" public {parent}? backend; public string message;\n"
        f" public Setup({parent}? backend, string message) {{ self.backend = backend; self.message = message; }}\n"
    )
    method = f'Setup failed({parent}? backend, string message = "ok") {{ return Setup(backend, message); }}\n'
    (source / "Shared.btrc").write_text(
        declarations
        + setup
        + (" class " + method + "}\n" if static else "}\n" + method)
    )
    callee = "Setup.failed" if static else "failed"
    (source / "Main.btrc").write_text(
        "import ./Shared.btrc;\nint main() {\n"
        " Backend backend = new Backend();\n"
        f" Setup result = {callee}(backend);\n"
        " assert(result.backend != null && result.backend.number() == 42);\n"
        ' assert(result.message == "ok"); print("PASS"); return 0; }\n'
    )
    generated = _compile_and_run_module_frontends(
        source, tmp_path, immutable_btrcc, "PASS\n"
    )
    assert generated["reference"] == generated["selfhost"]


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
def test_default_helper_reads_prior_upcast_once(
    tmp_path, immutable_btrcc, module_units
):
    source = tmp_path / "source"
    source.mkdir()
    (source / "Values.btrc").write_text(
        "int evaluations = 0;\n"
        "class Base { public int value; }\n"
        "class Derived extends Base {}\n"
        "Derived nextValue() { evaluations++; Derived value = new Derived(); value.value = 21; return value; }\n"
        "int read(Base value, int fallback = value.value) { return value.value + fallback; }\n"
        "void exercise() { assert(read(nextValue()) == 42); assert(evaluations == 1); }\n"
    )
    (source / "Main.btrc").write_text(
        'import ./Values.btrc;\nint main() { exercise(); print("PASS"); return 0; }\n'
    )
    generated = _compile_and_run_native_frontends(
        source, tmp_path, immutable_btrcc, "PASS\n", module_units=module_units
    )
    assert generated["reference"] == generated["selfhost"]


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
@pytest.mark.parametrize(
    "shape", ["acyclic", "payload-cycle", "mutex-cycle", "shared-alias", "mixed-alias"]
)
def test_mutex_payload_calls_preserve_typed_ownership(
    tmp_path, immutable_btrcc, module_units, shape
):
    source = tmp_path / "src"
    source.mkdir()
    edge = {
        "acyclic": "",
        "payload-cycle": "public Payload? next = null;",
        "mutex-cycle": "public Mutex<Payload?> owner;",
        "shared-alias": "public Mutex<PayloadAlias?> owner;",
        "mixed-alias": "public Mutex<Payload?> owner;",
    }[shape]
    connect = "self.next = self;" if shape == "payload-cycle" else ""
    alias = shape in {"shared-alias", "mixed-alias"}
    payload = "PayloadAlias" if alias else "Payload"
    typedef = "typedef Payload PayloadAlias;" if alias else ""
    link = (
        "value.owner = self.slot;"
        if shape in {"mutex-cycle", "shared-alias", "mixed-alias"}
        else ""
    )
    (source / "Main.btrc").write_text(f"""
int alive = 0;
{typedef}
class Payload {{
 {edge}
 public int number = 7;
 public Payload() {{ alive++; {connect} }}
 public void __del__() {{ alive--; }}
}}
class Holder {{
 private Mutex<{payload}?> slot;
 public Holder() {{ {payload}? value = new Payload(); self.slot = Mutex(value); {link} }}
 public bool isOpen() {{ return self.slot.get() != null; }}
 public int read() {{ var value = self.slot.get(); if (value == null) {{ throw "closed"; }} return value.number; }}
 public void close() {{ self.slot.set(null); }}
}}
void exercise() {{
 Holder holder = new Holder();
 assert(alive == 1 && holder.isOpen() && holder.read() == 7);
 holder.close();
 assert(alive == 0 && !holder.isOpen());
 bool caught = false;
 try {{ holder.read(); }} catch (string error) {{ assert(error.equals("closed")); caught = true; }}
 assert(caught);
 holder.close();
}}
void abandon() {{ Holder holder = new Holder(); assert(alive == 1 && holder.read() == 7); }}
int main() {{ for (int i = 0; i < 20; i++) {{ exercise(); assert(alive == 0); abandon(); assert(alive == 0); }} print("PASS"); return 0; }}
""")
    generated = _compile_and_run_native_frontends(
        source, tmp_path, immutable_btrcc, "PASS\n", module_units=module_units
    )
    assert generated["reference"] == generated["selfhost"]


def test_external_prototypes_have_the_same_order_in_both_compilers(
    tmp_path, immutable_btrcc
):
    """Foreign class callables and cycle visitors have one declaration order."""
    workspace = _Workspace(tmp_path.resolve())
    (workspace.modules / "Model.btrc").write_text(
        "class Item { public Item? child; public int value;\n"
        "public Item(int value) { self.value = value; } }\n"
        "class Factory { public Item make(int value) { return new Item(value); } }\n"
    )
    (workspace.modules / "Use.btrc").write_text(
        "import ./Model.btrc;\n"
        "int zLocal(int value) { return value + 1; }\n"
        "int aLocal(int value) { return value + 1; }\n"
        "int use() { var factory = new Factory(); var item = factory.make(7); return aLocal(zLocal(item.value)); }\n"
    )
    (workspace.modules / "Main.btrc").write_text(
        "import ./Use.btrc;\nint main() { print(use()); return 0; }\n"
    )
    declarations = []
    for frontend, command in (
        ("reference", [sys.executable, "-m", "src.compiler.python.main"]),
        ("selfhost", [str(immutable_btrcc)]),
    ):
        output = workspace.root / frontend
        units = _cli_units(command, workspace, "Main.btrc", output, 1)
        if C_COMPILER is None:
            pytest.skip("module-unit execution needs a C compiler")
        executable = output / "program"
        built = subprocess.run(
            [
                *C_COMPILER,
                "-std=c11",
                "-pedantic-errors",
                "-Wall",
                "-Wextra",
                "-Werror",
                *(str(output / name) for name in units),
                "-o",
                str(executable),
                "-lm",
                "-lpthread",
            ],
            capture_output=True,
            text=True,
            timeout=180,
        )
        assert built.returncode == 0, built.stderr
        ran = subprocess.run(
            [str(executable)], capture_output=True, text=True, timeout=30
        )
        assert ran.returncode == 0 and ran.stdout == "9\n", (frontend, ran)
        use = next(text for name, text in units.items() if ".unit-Use-" in name)
        prototypes = [
            line
            for line in use.splitlines()
            if line.endswith(");") and line[0].isalpha()
        ]
        assert any("Factory_make(" in line for line in prototypes)
        assert any("__btrc_arc_visit_Item(" in line for line in prototypes)
        assert prototypes.index("int zLocal(int value);") < prototypes.index(
            "int aLocal(int value);"
        )
        declarations.append(prototypes)
    assert sorted(declarations[0]) == sorted(declarations[1])
    assert declarations[0] == declarations[1]


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
@pytest.mark.parametrize("generic", [False, True], ids=["ordinary", "generic"])
def test_cleanup_adapters_ignore_dead_generic_method_order(
    tmp_path, immutable_btrcc, module_units, generic
):
    source = tmp_path / "src"
    source.mkdir()
    (source / "Data.btrc").write_text("""int alive = 0;
int failure = 0;
class Payload { public Payload() { alive++; } public void __del__() { alive--; } }
class Model {
 private Payload payload;
 public Model() { alive++; self.payload = new Payload(); }
 public void __del__() { alive--; }
 public Payload read() { if (failure == 1) { throw "read"; } return self.payload; }
}
class Result {
 private Model model;
 private Payload payload;
 public Result(Model model, Payload payload) { alive++; self.model = model; self.payload = payload; }
 public void __del__() { alive--; }
 class Result done(Model model, Payload payload) { if (failure == 2) { throw "done"; } return new Result(model, payload); }
}
class Request {
 private Payload payload;
 public Request(Payload payload) { alive++; self.payload = payload; }
 public void __del__() { alive--; }
 public Payload read() { if (failure == 3) { throw "request"; } return self.payload; }
}
class Provider { public Request get(Model model) { return new Request(model.read()); } }
""")
    worker = """import ./Data.btrc;
class WorkerGENERIC {
 private PROVIDER provider;
 public Worker(PROVIDER provider) { self.provider = provider; }
 public Result start(Model model) { return self.complete(model, self.provider.get(model)); }
 public Result complete(Model model, Request input) {
  Payload local = model.read();
  assert(input.read() == local);
  return Result.done(model, input.read());
 }
}
"""
    worker = worker.replace("GENERIC", "<T>" if generic else "").replace(
        "PROVIDER", "T" if generic else "Provider"
    )
    (source / "Worker.btrc").write_text(worker)
    main = """import ./Data.btrc;
import ./Worker.btrc;
void exercise(int fail) {
 failure = fail;
 Model model = new Model(); Provider provider = new Provider(); WorkerINSTANCE worker = new WorkerINSTANCE(provider);
 bool caught = false;
 try { Result value = worker.complete(model, provider.get(model)); assert(alive == 3); }
 catch (string error) { caught = true; assert(error == (fail == 1 ? "read" : fail == 2 ? "done" : "request")); }
 assert(caught == (fail != 0));
 failure = 0;
 assert(alive == 2);
}
int main() { for (int i = 0; i < 8; i++) { for (int fail = 0; fail < 4; fail++) { exercise(fail); assert(alive == 0); } } print("PASS"); return 0; }
"""
    (source / "Main.btrc").write_text(
        main.replace("INSTANCE", "<Provider>" if generic else "")
    )
    generated = _compile_and_run_native_frontends(
        source, tmp_path, immutable_btrcc, "PASS\n", module_units=module_units
    )
    assert generated["reference"] == generated["selfhost"]


@pytest.mark.parametrize(
    "named_alias", [False, True], ids=["nested-callback", "named-alias"]
)
def test_callback_declaration_order_preserves_nested_dependencies(
    tmp_path, immutable_btrcc, named_alias
):
    source = tmp_path / "source"
    source.mkdir()
    transform = "Transform" if named_alias else "CFunction<int, int>"
    aliases = "typedef CFunction<int, int> Transform;\n" if named_alias else ""
    (source / "Shared.btrc").write_text(
        aliases
        + "class Alpha { public int value = 42; }\n"
        + "class Beta { public int value = 42; }\n"
        + "class Gamma { public int value = 42; }\n"
        + "class Handle<T> {\n"
        + " public T value; public CFunction<bool, T> callback;\n"
        + " public Handle(T value, CFunction<bool, T> callback) { self.value = value; self.callback = callback; }\n"
        + " public bool run() { return self.callback(self.value); }\n}\n"
        + "int increment(int value) { return value + 1; }\n"
        + f"{transform} identity({transform} callback) {{ return callback; }}\n"
    )
    main = "import ./Shared.btrc;\n"
    for name in ("Gamma", "Alpha", "Beta"):
        main += f"bool accept{name}({name} value) {{ return value.value == 42; }}\n"
    main += "int main() {\n"
    for name in ("Gamma", "Alpha", "Beta"):
        main += (
            f" var {name.lower()} = new Handle<{name}>(new {name}(), accept{name});\n"
        )
        main += f" assert({name.lower()}.run());\n"
    main += (
        f" CFunction<{transform}, {transform}> factory = identity;\n"
        f" {transform} callback = factory(increment);\n"
        ' assert(callback(41) == 42); print("PASS"); return 0; }\n'
    )
    (source / "Main.btrc").write_text(main)
    generated = _compile_and_run_module_frontends(
        source, tmp_path, immutable_btrcc, "PASS\n"
    )
    assert generated["reference"] == generated["selfhost"]


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
@pytest.mark.parametrize("shape", ["inline", "inferred", "explicit", "local-only"])
def test_span_declarations_follow_shared_catalog_order(
    tmp_path, immutable_btrcc, module_units, shape
):
    source = tmp_path.resolve() / "source"
    source.mkdir()
    (source / "Shared.btrc").write_text(
        "class Marker { public int value; public Marker(int value) { self.value = value; } }\n"
        + (
            ""
            if shape == "local-only"
            else "int consume(Span<const int> samples, Marker marker) {\n"
            " int value = 0; assert(samples.tryGet((size_t)0, &value)); return value + marker.value;\n}\n"
        )
    )
    span = "Span((const int*)values, (size_t)1)"
    if shape == "inline":
        statement = f"return consume({span}, marker);"
    elif shape == "local-only":
        statement = f"var view = {span}; int value = 0; assert(view.tryGet((size_t)0, &value)); return value + marker.value;"
    else:
        declaration = "var" if shape == "inferred" else "Span<const int>"
        statement = f"{declaration} view = {span}; return consume(view, marker);"
    (source / "Reader.btrc").write_text(
        "import ./Shared.btrc;\nint read() { int values[1] = {35}; var marker = new Marker(7); "
        + statement
        + " }\n"
    )
    (source / "Main.btrc").write_text(
        'import ./Reader.btrc;\nint main() { assert(read() == 42); print("PASS"); return 0; }\n'
    )
    generated = _compile_and_run_native_frontends(
        source, tmp_path, immutable_btrcc, "PASS\n", module_units=module_units
    )
    assert generated["reference"] == generated["selfhost"]


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
@pytest.mark.parametrize("kind", ["alias", "independent"])
@pytest.mark.parametrize("keep", [False, True], ids=["borrow", "keep"])
@pytest.mark.parametrize("throws", [False, True], ids=["plain", "throws"])
def test_hosted_string_arguments_preserve_borrow_and_keep(
    tmp_path, immutable_btrcc, module_units, kind, keep, throws
):
    source = tmp_path / "src"
    source.mkdir()
    expression = "strchr(raw, 'b')" if kind == "alias" else "strerror(1)"
    qualifier = "keep " if keep else ""
    call = f"observe({expression});"
    invoke = (
        (
            "try { "
            + call
            + ' assert(false); } catch (string error) { assert(error.equals("stop")); }'
        )
        if throws
        else call
    )
    (source / "Main.btrc").write_text(f"""
#include <string.h>
#include <stdlib.h>
size_t baseline = 0;
int observations = 0;
void observe({qualifier}string value) {{
    assert(value != null && strlen(value) > (size_t)0);
    assert(__btrc_string_live_count() == baseline + (size_t){1 if keep else 0});
    observations++;
    {'throw "stop";' if throws else ""}
}}
int main() {{
    baseline = __btrc_string_live_count();
    char* raw = (char*)"borrowed";
    (void)raw;
    for (int round = 0; round < 20; round++) {{
        {invoke}
        assert(__btrc_string_live_count() == baseline);
    }}
    assert(observations == 20);
    print("PASS");
    return 0;
}}
""")
    generated = _compile_and_run_native_frontends(
        source, tmp_path, immutable_btrcc, "PASS\n", module_units=module_units
    )
    assert generated["reference"] == generated["selfhost"]


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
@pytest.mark.parametrize("generic", [False, True], ids=["ordinary", "generic"])
def test_conditional_return_from_nullable_receiver_releases_result(
    tmp_path, immutable_btrcc, module_units, generic
):
    source = tmp_path / "src"
    source.mkdir()
    generic_parameters = "<T>" if generic else ""
    receiver_type = "T" if generic else "Holder"
    generic_arguments = "<Holder>" if generic else ""
    (source / "Main.btrc").write_text(f"""
int alive = 0;
class Item {{
 public Item() {{ alive++; }}
 public void __del__() {{ alive--; }}
 class Item idle() {{ return new Item(); }}
}}
class Holder {{ public Item read() {{ return new Item(); }} }}
class Choice{generic_parameters} {{
 private {receiver_type}? current;
 public Choice({receiver_type}? current) {{ self.current = current; }}
 public Item read(bool closed) {{
  {receiver_type}? optional = self.current;
  return closed || optional == null ? Item.idle() : optional.read();
 }}
}}
void visit(bool present, bool closed) {{
 Holder? holder = null;
 if (present) {{ holder = new Holder(); }}
 Choice{generic_arguments} choice = new Choice{generic_arguments}(holder);
 Item item = choice.read(closed);
 assert(alive == 1);
}}
int main() {{
 for(int i = 0; i < 12; i++) {{ visit(i % 2 == 0, i % 3 == 0); assert(alive == 0); }}
 print("PASS"); return 0;
}}
""")
    generated = _compile_and_run_native_frontends(
        source, tmp_path, immutable_btrcc, "PASS\n", module_units=module_units
    )
    assert generated["reference"] == generated["selfhost"]


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
@pytest.mark.parametrize("receiver", ["self", "variable", "keep"])
@pytest.mark.parametrize("default", [False, True], ids=["explicit", "default"])
@pytest.mark.parametrize("throws", [False, True], ids=["plain", "throws"])
def test_call_argument_pins_preserve_self_and_owned_bindings(
    tmp_path, immutable_btrcc, module_units, receiver, default, throws
):
    source = tmp_path.resolve() / "source"
    source.mkdir()
    (tmp_path / "btrc.toml").write_text(
        'manifest-version = 1\n[package]\nname = "selfArgumentPins"\n'
    )
    binding = "Owner alias = self;" if receiver == "variable" else ""
    argument = "alias" if receiver == "variable" else "self"
    later = "" if default else ", touch()"
    qualifier = "keep " if receiver == "keep" else ""
    effect = 'throw "later";' if throws else "return 7;"
    invoke = (
        'try { owner.exercise(); assert(false); } catch (string error) { assert(error.equals("later")); }'
        if throws
        else "owner.exercise();"
    )
    (source / "Main.btrc").write_text(
        f"""
        int alive = 0;
        int calls = 0;
        int observations = 0;
        int touch() {{ calls++; {effect} }}
        class Owner {{
            public int value = 9;
            public Owner() {{ alive++; }}
            public void __del__() {{ alive--; }}
            public void exercise() {{ {binding} observe({argument}{later}); assert(alive == 1); }}
        }}
        void observe({qualifier}Owner owner, int later = touch()) {{
            observations++;
            assert(owner.value == 9 && later == 7 && calls == 1);
        }}
        void exercise() {{
            calls = 0;
            observations = 0;
            Owner owner = new Owner();
            {invoke}
            assert(calls == 1 && alive == 1 && observations == {0 if throws else 1});
        }}
        int main() {{
            for (int round = 0; round < 20; round++) {{ exercise(); assert(alive == 0); }}
            print("PASS");
            return 0;
        }}
        """
    )
    generated = _compile_and_run_native_frontends(
        source, tmp_path, immutable_btrcc, "PASS\n", module_units=module_units
    )
    assert generated["reference"] == generated["selfhost"]


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
def test_stored_callback_prototypes_keep_declared_parameter_qualifiers(
    tmp_path, native_project, immutable_btrcc, module_units
):
    from tests.unit.python.test_native_objective_c_delegates import (
        stored_objective_c_project,
    )

    source = native_project[0].parent
    stored_objective_c_project.__wrapped__(native_project)
    generated = _compile_and_run_native_frontends(
        source, tmp_path, immutable_btrcc, "", module_units=module_units
    )
    expected = {
        "retain": "void* rawContext",
        "release": "void* rawContext",
        "0_invoke": "int argument0, void* argument1",
    }
    for frontend, units in generated.items():
        declarations = 0
        definitions = 0
        for text in units.values():
            for suffix, parameters in expected.items():
                pattern = (
                    rb"^.* __btrc_objc_NativeSubscription_listen_"
                    + suffix.encode()
                    + rb"\(([^)]*)\)([; {]+)$"
                )
                for match in re.finditer(pattern, text, re.MULTILINE):
                    if match[2] == b";":
                        assert match[1].decode() == parameters, (
                            frontend,
                            suffix,
                            match[0],
                        )
                        declarations += 1
                    else:
                        assert match[1].decode() == parameters, (
                            frontend,
                            suffix,
                            match[0],
                        )
                        definitions += 1
        assert definitions == 3, (frontend, definitions)
        if module_units:
            assert declarations >= 3, (frontend, declarations)
    if module_units:
        assert generated["reference"]["program.c"] == generated["selfhost"]["program.c"]


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
@pytest.mark.parametrize("shape", ["record", "array"], ids=["record", "array"])
@pytest.mark.parametrize("effects", [False, True], ids=["constants", "effects"])
def test_nested_aggregate_operands_preserve_order_and_shape(
    tmp_path, immutable_btrcc, module_units, shape, effects
):
    source = tmp_path / "src"
    source.mkdir()
    values = [f"nextValue({value})" if effects else str(value) for value in range(1, 5)]
    initializer = "{{" + ", ".join(values[:2]) + "}, {" + ", ".join(values[2:]) + "}}"
    declaration = "Frame frame" if shape == "record" else "Pair frame[2]"
    first = "frame.first" if shape == "record" else "frame[0]"
    second = "frame.second" if shape == "record" else "frame[1]"
    (source / "Shapes.btrc").write_text(
        "struct Pair { int left; int right; };\n"
        "struct Frame { Pair first; Pair second; };\n"
        "int trace = 0;\n"
        "int nextValue(int value) { trace = trace * 10 + value; return value; }\n"
        f"void exercise() {{ trace = 0; {declaration} = {initializer};\n"
        f" assert({first}.left == 1); assert({first}.right == 2);\n"
        f" assert({second}.left == 3); assert({second}.right == 4);\n"
        f" assert(trace == {1234 if effects else 0}); }}\n"
    )
    (source / "Main.btrc").write_text(
        'import ./Shapes.btrc;\nint main() { exercise(); print("PASS"); return 0; }\n'
    )
    generated = _compile_and_run_native_frontends(
        source, tmp_path, immutable_btrcc, "PASS\n", module_units=module_units
    )
    assert generated["reference"] == generated["selfhost"]


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
@pytest.mark.parametrize("record", [False, True], ids=["tuple", "record"])
def test_nested_tuple_operands_preserve_effects(
    tmp_path, immutable_btrcc, module_units, record
):
    source = tmp_path / "src"
    source.mkdir()
    declaration = "Frame frame" if record else "((int, int), (int, int)) frame"
    initializer = (
        "{(nextValue(1), nextValue(2)), (nextValue(3), nextValue(4))}"
        if record
        else "((nextValue(1), nextValue(2)), (nextValue(3), nextValue(4)))"
    )
    first, second = (
        ("frame.first", "frame.second") if record else ("frame._0", "frame._1")
    )
    (source / "Shapes.btrc").write_text(
        "struct Frame { (int, int) first; (int, int) second; };\n"
        "int trace = 0;\n"
        "int nextValue(int value) { trace = trace * 10 + value; return value; }\n"
        f"void exercise() {{ trace = 0; {declaration} = {initializer};\n"
        f" assert({first}._0 == 1 && {first}._1 == 2);\n"
        f" assert({second}._0 == 3 && {second}._1 == 4);\n"
        " assert(trace == 1234); }\n"
    )
    (source / "Main.btrc").write_text(
        'import ./Shapes.btrc;\nint main() { exercise(); print("PASS"); return 0; }\n'
    )
    generated = _compile_and_run_native_frontends(
        source, tmp_path, immutable_btrcc, "PASS\n", module_units=module_units
    )
    assert generated["reference"] == generated["selfhost"]


@pytest.mark.parametrize("future", [False, True], ids=["one-shot", "future"])
def test_native_completion_cleanup_matches_frontends(
    tmp_path, immutable_btrcc, c_one_shot_project, future
):
    from tests.unit.python.test_native_c_completions import (
        c_future_project,
        c_owned_completion_project,
    )

    source = c_one_shot_project
    if future:
        source = c_future_project.__wrapped__(
            c_owned_completion_project.__wrapped__(source)
        )
    # The callback adapter and caller are separate translation units. Both must
    # observe the same pending callback and live resource count.
    header = tmp_path / "Completion.h"
    header.write_text(
        header.read_text()
        .replace(
            "static Completion pending; static void *pendingContext;",
            "extern Completion pending; extern void *pendingContext;",
        )
        .replace("static int liveWidgets;", "extern int liveWidgets;")
    )
    (tmp_path / "Completion.c").write_text(
        '#include "Completion.h"\nCompletion pending; void *pendingContext;\n'
        + ("int liveWidgets;\n" if future else "")
    )
    manifest = tmp_path / "btrc.toml"
    manifest.write_text(
        manifest.read_text()
        + '\n[[native.sources]]\npath = "Completion.c"\nlanguage = "c"\nstandard = "c11"\n'
    )
    expected = (
        "PASS: claimed and abandoned native resource completions\n"
        if future
        else "PASS: C one-shot native completion and cancellation\n"
    )
    generated = _compile_and_run_native_frontends(
        source.parent, tmp_path, immutable_btrcc, expected, module_units=True
    )
    # Compare the complete unit that owns the native adapters. Imported generic
    # collection units have their own release-boundary parity coverage.
    assert generated["reference"]["program.c"] == generated["selfhost"]["program.c"]


@pytest.mark.parametrize("header_name", ["Extra", "Zeta"])
@pytest.mark.parametrize("in_flight", [False, True], ids=["normal", "in-flight"])
def test_realtime_native_declarations_match_frontends(
    tmp_path, native_project, immutable_btrcc, header_name, in_flight
):
    from tests.unit.python.native_import_fixtures import (
        resource_project,
        unique_project,
    )
    from tests.unit.python.test_native_realtime_callbacks import realtime_project

    source, _sdk, _triple = realtime_project.__wrapped__(
        unique_project.__wrapped__(resource_project.__wrapped__(native_project))
    )
    header = tmp_path / "Foundation.h"
    text = header.read_text()
    widget_counts = "static int widgetLive = 0, widgetDestroyed = 0;"
    assert text.count(widget_counts) == 1
    text = text.replace(widget_counts, "extern int widgetLive, widgetDestroyed;")
    definitions = ["int widgetLive, widgetDestroyed;"]
    for declaration in (
        "RenderRecord savedRender;",
        "long long stopResult;",
        "int stopCalls;",
        "int inputCalls;",
        "_Atomic int asyncEntered;",
        "_Atomic int asyncReleased;",
        "_Atomic int asyncEnabled;",
        "pthread_t renderThread;",
    ):
        assert text.count("static " + declaration) == 1
        text = text.replace("static " + declaration, "extern " + declaration)
        definitions.append(declaration)
    header.write_text(text)
    (tmp_path / "Render.c").write_text(
        '#include "Foundation.h"\n' + "\n".join(definitions) + "\n"
    )
    (tmp_path / (header_name + ".h")).write_text(
        "static inline int extraValue(void) { return 14; }\n"
    )
    (source.parent / (header_name + ".btrc")).write_text("")
    manifest = tmp_path / "btrc.toml"
    manifest.write_text(
        manifest.read_text()
        + '\n[[native.bindings]]\nmodule = "'
        + header_name
        + '"\nheader = "'
        + header_name
        + '.h"\nlanguage = "c"\nstandard = "c11"\nsymbols = ["extraValue"]\n'
        + '\n[[native.sources]]\npath = "Render.c"\nlanguage = "c"\nstandard = "c11"\n'
    )
    delivery = (
        "StartAsyncRender(); assert(scope.cancel() == CALLBACK_CANCELLATION_PENDING); "
        "assert(WidgetLive() == 1); ReleaseAsyncRender(); "
        "assert(scope.pollCompletion() == CALLBACK_CANCELLATION_COMPLETE);"
        if in_flight
        else "assert(scope.cancel() == CALLBACK_CANCELLATION_COMPLETE);"
    )
    source.write_text(
        "import ./Foundation.btrc;\nimport ./"
        + header_name
        + ".btrc;\n"
        + """import Library.Interop.Callback;
class Renderer implements IRender {
    public @realtime int invoke(RenderInvocation invocation, unsigned int frames, float* samples) {
        return invocation.input(frames, samples);
    }
}
@realtime int silence(unsigned int frames, float* samples) { samples[0] = 0.0f; return 0; }
int main() {
    assert(extraValue() == 14);
    var owner = WidgetCreate(7);
    if (owner == null) { return 1; }
    var scope = new CallbackScope();
    var receiver = new Renderer();
    var registration = installRender(owner, 1u, receiver, silence, scope);
    assert(registration.isOpen());
"""
        + delivery
        + """
    assert(scope.pendingCount() == 0);
    owner.close();
    assert(WidgetLive() == 0 && WidgetDestroyed() == 1);
    print("PASS");
    return 0;
}
"""
    )
    generated = _compile_and_run_native_frontends(
        source.parent, tmp_path, immutable_btrcc, "PASS\n", module_units=True
    )
    # The native adapter unit owns the declarations under test. Collection
    # release batching and the caller's cycle classification have separate tests.
    assert generated["reference"]["program.c"] == generated["selfhost"]["program.c"]


@pytest.mark.parametrize("mode", [0, 3], ids=["normal", "cancel-during-call"])
def test_scoped_super_native_unit_matches_frontends(
    tmp_path, native_project, immutable_btrcc, mode
):
    from tests.unit.python.test_native_objective_c_super_admission import (
        PROGRAM,
        admission_project,
    )

    source = admission_project.__wrapped__(native_project)
    source.write_text(PROGRAM.replace("MODE", str(mode)))
    generated = _compile_and_run_native_frontends(
        source.parent,
        tmp_path,
        immutable_btrcc,
        "after press\nnative released\nreceiver released\n",
        module_units=True,
    )
    assert generated["reference"]["program.c"] == generated["selfhost"]["program.c"]


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
@pytest.mark.parametrize("kind", ["Vector", "Map"])
@pytest.mark.parametrize("failure", ["none", "leaf", "constructor"])
def test_collection_literals_evaluate_leaves_before_construction(
    tmp_path, immutable_btrcc, module_units, kind, failure
):
    source = tmp_path / "src"
    source.mkdir()
    fail_leaf = 'if (value == 2) { throw "leaf"; }' if failure == "leaf" else ""
    fail_constructor = 'throw "constructor";' if failure == "constructor" else ""
    declarations = f"int trace = 0;\nint mark(int value) {{ trace = trace * 10 + value; {fail_leaf} return value; }}\n"
    if kind == "Vector":
        declarations += (
            "class Vector<T> { public T* data; public int len; public int cap; "
            f"public Vector() {{ trace = trace * 10 + 9; {fail_constructor} }} "
            "public void push(T value) { trace = trace * 10 + 8; self.len++; } }\n"
        )
        collection, literal = "Vector<int>", "[mark(1), mark(2)]"
        expected = {"none": 12988, "leaf": 12, "constructor": 129}[failure]
    else:
        declarations += (
            "class Map<K, V> { public K* keys; public V* values; public bool* occupied; "
            "public int len; public int cap; "
            f"public Map() {{ trace = trace * 10 + 9; {fail_constructor} }} "
            "public void put(K key, V value) { trace = trace * 10 + 8; self.len++; } }\n"
        )
        collection, literal = "Map<int, int>", "{mark(1): mark(2), mark(3): mark(4)}"
        expected = {"none": 1234988, "leaf": 12, "constructor": 12349}[failure]
    (source / "Graph.btrc").write_text(
        declarations
        + f"{collection} build() {{ return {literal}; }}\n"
        + f"void exercise() {{ {collection} values = build(); assert(values.len == 2); }}\n"
    )
    caught = "false" if failure == "none" else "true"
    (source / "Main.btrc").write_text(
        "import ./Graph.btrc;\nint main() { bool caught = false; "
        f'try {{ exercise(); }} catch (string error) {{ assert(error == "{failure}"); caught = true; }} '
        f'assert(caught == {caught} && trace == {expected}); print("PASS"); return 0; }}\n'
    )
    generated = _compile_and_run_native_frontends(
        source,
        tmp_path,
        immutable_btrcc,
        "PASS\n",
        module_units=module_units,
        no_stdlib=True,
    )
    assert generated["reference"] == generated["selfhost"]


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
@pytest.mark.parametrize("kind", ["Vector", "List", "Map"])
@pytest.mark.parametrize("operation", ["throwing-leaf", "borrowed-rebind"])
def test_collection_literal_operand_lifetimes(
    tmp_path, immutable_btrcc, module_units, kind, operation
):
    source = tmp_path / "src"
    source.mkdir()
    collection = f"{kind}<Box>" if kind != "Map" else "Map<int, Box>"
    leaves = (
        ["new Box(1)", "fail()"]
        if operation == "throwing-leaf"
        else ["holder.value", "replace(holder)"]
    )
    literal = (
        f"[{', '.join(leaves)}]"
        if kind != "Map"
        else f"{{0: {leaves[0]}, 1: {leaves[1]}}}"
    )
    declarations = f"""
import Library.Core.Collections.{kind};
int alive = 0;
int evaluations = 0;
class Box {{
    public int value;
    public Box(int value) {{ self.value = value; alive++; }}
    public void __del__() {{ alive--; }}
}}
class Holder {{
    public Box value;
    public Holder() {{ self.value = new Box(1); }}
}}
Box replace(Holder holder) {{ holder.value = new Box(2); return holder.value; }}
Box fail() {{ evaluations++; if (evaluations > 0) {{ throw "leaf"; }} return new Box(3); }}
"""
    if operation == "throwing-leaf":
        exercise = f"""
void exercise() {{
    bool caught = false;
    try {{ {collection} values = {literal}; (void)values; }}
    catch (string error) {{ assert(error == "leaf"); caught = true; }}
    assert(caught && alive == 0);
}}
"""
    else:
        exercise = f"""
void exercise() {{
    Holder holder = new Holder();
    {collection} values = {literal};
    assert(values.length == 2 && values.get(0).value == 1 && values.get(1).value == 2);
    assert(alive == 2);
}}
"""
    (source / "Graph.btrc").write_text(declarations + exercise)
    expected = 20 if operation == "throwing-leaf" else 0
    (source / "Main.btrc").write_text(
        "import ./Graph.btrc;\nint main() { for (int i = 0; i < 20; i++) { exercise(); assert(alive == 0); } "
        f'assert(evaluations == {expected}); print("PASS"); return 0; }}\n'
    )
    generated = _compile_and_run_native_frontends(
        source, tmp_path, immutable_btrcc, "PASS\n", module_units=module_units
    )
    assert generated["reference"] == generated["selfhost"]


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
@pytest.mark.parametrize("called", [False, True], ids=["unused", "called"])
def test_runtime_helper_locals_do_not_retain_application_prototypes(
    tmp_path, immutable_btrcc, module_units, called
):
    source = tmp_path / "src"
    source.mkdir()
    (source / "Graph.btrc").write_text(
        'int mark(int value) { return value; }\nvoid exercise(bool fail) { if (fail) { throw "leaf"; } }\n'
    )
    direct_call = "assert(mark(7) == 7);" if called else ""
    (source / "Main.btrc").write_text(
        "import ./Graph.btrc;\nint main() { bool caught = false; "
        'try { exercise(true); } catch (string error) { assert(error == "leaf"); caught = true; } '
        f'assert(caught); {direct_call} print("PASS"); return 0; }}\n'
    )
    generated = _compile_and_run_native_frontends(
        source, tmp_path, immutable_btrcc, "PASS\n", module_units=module_units
    )
    assert generated["reference"] == generated["selfhost"]


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
@pytest.mark.parametrize("generic", [False, True], ids=["ordinary", "generic"])
@pytest.mark.parametrize("volatile", [False, True], ids=["inferred", "explicit"])
def test_constructor_parameter_qualifiers_belong_to_each_function(
    tmp_path, immutable_btrcc, module_units, generic, volatile
):
    source = tmp_path / "src"
    source.mkdir()
    parameters = "<T>" if generic else ""
    instance = "Box<int>" if generic else "Box"
    qualifier = "volatile " if volatile else ""
    (source / "Main.btrc").write_text(f"""
int alive = 0;
class Payload {{ public Payload() {{ alive++; }} public void __del__() {{ alive--; }} }}
class Box{parameters} {{
 public int value = 0;
 public Payload? payload = null;
 public Box({qualifier}int number, Payload input) {{
  try {{ number++; throw "adjust"; }}
  catch (string error) {{ assert(error.equals("adjust")); self.value = number; }}
  self.payload = input;
 }}
}}
void exercise() {{
 Payload payload = new Payload();
 {instance} box = new {instance}(3, payload);
 assert(box.value == 4 && box.payload == payload && alive == 1);
}}
int main() {{
 for (int round = 0; round < 20; round++) {{ exercise(); assert(alive == 0); }}
 print("PASS"); return 0;
}}
""")
    generated = _compile_and_run_native_frontends(
        source,
        tmp_path,
        immutable_btrcc,
        "PASS\n",
        module_units=module_units,
        strict_compilers=[[compiler] for compiler in HOST_C_COMPILERS],
        strict_optimizations=(0, 1, 2, 3),
    )
    assert generated["reference"] == generated["selfhost"]


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
def test_anonymous_record_children_keep_value_and_array_boundaries(
    tmp_path, immutable_btrcc, module_units
):
    source = tmp_path / "src"
    source.mkdir()
    (source / "Records.btrc").write_text("""
struct Pair { int first; int second; };
struct Frame {
 union { struct { Pair pair; int values[2]; }; double unused; };
 int tail;
};
Frame globalFrames[1] = {{{{{1, 2}, {3, 4}}}, 5}};
int calls = 0;
int nextValue() { calls++; return calls; }
int sum(Frame frame) {
 return frame.pair.first + frame.pair.second + frame.values[0] + frame.values[1] + frame.tail;
}
void exercise() {
 static Frame staticFrames[1] = {{{{{1, 2}, {3, 4}}}, 5}};
 Frame constantFrames[1] = {{{{{1, 2}, {3, 4}}}, 5}};
 assert(sum(globalFrames[0]) == 15 && sum(staticFrames[0]) == 15 && sum(constantFrames[0]) == 15);
 Frame frame = {{{{nextValue(), nextValue()}, {nextValue(), nextValue()}}}, nextValue()};
 assert(frame.pair.first == 1 && frame.pair.second == 2);
 assert(frame.values[0] == 3 && frame.values[1] == 4 && frame.tail == 5);
 assert(sum(frame) == 15 && calls == 5);
 Frame frames[2] = {
  {{{{nextValue(), nextValue()}, {nextValue(), nextValue()}}}, nextValue()},
  {{{{nextValue(), nextValue()}, {nextValue(), nextValue()}}}, nextValue()}
 };
 assert(sum(frames[0]) == 40 && sum(frames[1]) == 65 && calls == 15);
 assert(sum({{{{nextValue(), nextValue()}, {nextValue(), nextValue()}}}, nextValue()}) == 90);
 assert(calls == 20);
}
""")
    (source / "Main.btrc").write_text(
        'import ./Records.btrc;\nint main() { exercise(); print("PASS"); return 0; }\n'
    )
    generated = _compile_and_run_native_frontends(
        source, tmp_path, immutable_btrcc, "PASS\n", module_units=module_units
    )
    assert generated["reference"] == generated["selfhost"]


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
@pytest.mark.parametrize(
    "aliases_first", [False, True], ids=["aliases-after", "aliases-before"]
)
def test_identity_typedefs_share_record_providers(
    tmp_path, immutable_btrcc, module_units, aliases_first
):
    source = tmp_path / "src"
    source.mkdir()
    aliases = "typedef struct Point Point; typedef union Number Number; typedef enum Color Color;\n"
    records = "struct Point { int x; }; union Number { int integer; float real; }; enum Color { RED, GREEN };\n"
    (source / "Records.btrc").write_text(
        (aliases + records if aliases_first else records + aliases)
        + "typedef struct Point Pair, *PairPtr;\n"
        + "int sum(Point point, Number number, Color color) { return point.x + number.integer + (int)color; }\n"
    )
    (source / "Main.btrc").write_text("""
import ./Records.btrc;
int main() {
 Pair point = {2}; PairPtr pointer = &point; Number number = {3}; Color color = GREEN;
 assert(pointer->x == 2 && sum(point, number, color) == 6);
 print("PASS"); return 0;
}
""")
    generated = _compile_and_run_native_frontends(
        source, tmp_path, immutable_btrcc, "PASS\n", module_units=module_units
    )
    assert generated["reference"] == generated["selfhost"]


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
@pytest.mark.parametrize("anonymous", [False, True], ids=["named", "anonymous"])
def test_record_pointer_array_operands_keep_source_order(
    tmp_path, immutable_btrcc, module_units, anonymous
):
    source = tmp_path / "src"
    source.mkdir()
    fields = "int* pointers[2];"
    if anonymous:
        fields = "struct { " + fields + " };"
    pair = "{nextPointer(), nextPointer()}"
    if anonymous:
        pair = "{" + pair + "}"
    initializer = "{" + pair + ", nextValue()}"
    (source / "Records.btrc").write_text(
        "struct Frame { " + fields + " int tail; };\n"
        "int values[12] = {}; int calls = 0;\n"
        "int* nextPointer() { values[calls] = calls + 1; calls++; return &values[calls - 1]; }\n"
        "int nextValue() { calls++; return calls; }\n"
        "int sum(Frame frame) { return *frame.pointers[0] + *frame.pointers[1] + frame.tail; }\n"
        "void exercise() { Frame frame = " + initializer + ";\n"
        "assert(*frame.pointers[0] == 1 && *frame.pointers[1] == 2 && frame.tail == 3);\n"
        "Frame frames[1] = {" + initializer + "};\n"
        "assert(*frames[0].pointers[0] == 4 && *frames[0].pointers[1] == 5 && frames[0].tail == 6);\n"
        "assert(sum(" + initializer + ") == 24 && calls == 9); }\n"
    )
    (source / "Main.btrc").write_text(
        'import ./Records.btrc;\nint main() { exercise(); print("PASS"); return 0; }\n'
    )
    generated = _compile_and_run_native_frontends(
        source, tmp_path, immutable_btrcc, "PASS\n", module_units=module_units
    )
    assert generated["reference"] == generated["selfhost"]


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
def test_hosted_scalar_storage_builds_across_a_caught_error(
    tmp_path, immutable_btrcc, module_units
):
    source = tmp_path / "src"
    source.mkdir()
    program = """
#include <sys/types.h>
#include <stdint.h>
class Barrier {
 public int entered = 0;
 public void require(bool condition) { if (!condition) { throw "barrier"; } }
 public int poll(int turn) { self.entered += (turn % 3 == 0 ? 1 : 0); return self.entered; }
}
int verify(int workers, int capacity, bool fail) {
 pid_t window = capacity == 1 ? 1 : (workers < capacity - 1 ? workers : capacity - 1);
 size_t attempts = (size_t)(capacity + 1);
 uint64_t stamp = (uint64_t)(workers + capacity);
 Barrier barrier = new Barrier();
 int outcome = 0;
 try {
  for (int turn = 0; turn < 9; turn++) { barrier.require(barrier.poll(turn) >= 0); }
  barrier.require(!fail && barrier.entered >= (int)window);
  outcome = (int)window;
 } catch (string error) { outcome = -(int)window; }
 assert(attempts == (size_t)(capacity + 1) && stamp == (uint64_t)(workers + capacity));
 return outcome;
}
int main() {
 assert(verify(2, 8, false) == 2 && verify(2, 8, true) == -2 && verify(4, 1, false) == 1);
 print("PASS");
 return 0;
}
"""
    scalar_type = "ptrdiff_t" if os.name == "nt" else "pid_t"
    if os.name == "nt":
        program = program.replace("sys/types.h", "stddef.h").replace(
            "pid_t", scalar_type
        )
    (source / "Main.btrc").write_text(program)
    generated = _compile_and_run_native_frontends(
        source,
        tmp_path,
        immutable_btrcc,
        "PASS\n",
        module_units=module_units,
        strict_compilers=[[compiler] for compiler in HOST_C_COMPILERS],
        strict_optimizations=(0, 1, 2, 3),
    )
    for units in generated.values():
        emitted = b"\n".join(units.values()).decode()
        assert f"{scalar_type} window =" in emitted
        assert "size_t attempts =" in emitted
        assert "uint64_t stamp =" in emitted


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
def test_collection_release_boundaries_preserve_reentrant_throwing_destructors(
    tmp_path, immutable_btrcc, module_units
):
    source = tmp_path / "src"
    source.mkdir()
    (source / "Main.btrc").write_text("""import Library.Core.Collections.Vector;
int phase = 0;
int destroyed = 0;
int expectedLength = 0;
int expectedFirst = 0;
bool shouldThrow = false;
bool reentered = false;
Vector<ReleaseNode>? observed = null;
class ReleaseNode {
    public int id;
    public ReleaseNode? next = null;
    public ReleaseNode(int id) { self.id = id; }
    public void __del__() {
        destroyed++;
        if (phase == 1 && self.id < 10) {
            Vector<ReleaseNode> values = current();
            assert(values.length == expectedLength + (reentered ? 1 : 0));
            if (expectedLength > 0) { assert(values.get(0).id == expectedFirst); }
            if (!reentered) {
                reentered = true;
                values.push(new ReleaseNode(99));
            }
            if (shouldThrow) { shouldThrow = false; throw "destructor"; }
        }
    }
}
Vector<ReleaseNode> current() {
    if (observed != null) { return observed; }
    throw "missing collection";
}
void populate(Vector<ReleaseNode> values, bool cyclic) {
    for (int index = 0; index < 3; index++) {
        ReleaseNode value = new ReleaseNode(index);
        if (cyclic) { value.next = value; }
        values.push(value);
    }
}
void exercise(int operation, bool cyclic, bool throwing) {
    phase = 0;
    Vector<ReleaseNode> values = [];
    observed = values;
    destroyed = 0;
    populate(values, cyclic);
    assert(destroyed == 0);
    expectedLength = operation < 2 ? 0 : (operation == 2 ? 2 : 3);
    expectedFirst = operation == 2 ? 1 : 3;
    shouldThrow = throwing;
    reentered = false;
    phase = 1;
    bool caught = false;
    try {
        if (operation == 0) { values.clear(); }
        else if (operation == 1) { values.free(); }
        else if (operation == 2) { values.remove(0); }
        else { values.set(0, new ReleaseNode(3)); }
    } catch (string error) { assert(error == "destructor"); caught = true; }
    assert(caught == throwing);
    assert(reentered && !shouldThrow);
    assert(destroyed == (operation < 2 ? 3 : 1));
    assert(values.length == expectedLength + 1);
    assert(values.get(values.length - 1).id == 99);
    phase = 0;
    values.free();
    assert(values.length == 0);
    assert(destroyed == (operation == 3 ? 5 : 4));
}
void exercisePop(bool cyclic) {
    phase = 0;
    Vector<ReleaseNode> values = [];
    observed = values;
    destroyed = 0;
    populate(values, cyclic);
    ReleaseNode result = values.pop();
    assert(result.id == 2 && values.length == 2 && destroyed == 0);
    release result;
    assert(destroyed == 1);
    values.free();
    assert(destroyed == 3);
}
int main() {
    for (int operation = 0; operation < 4; operation++) {
        exercise(operation, false, false);
        exercise(operation, true, false);
        exercise(operation, false, true);
        exercise(operation, true, true);
    }
    exercisePop(false);
    exercisePop(true);
    print("PASS");
    return 0;
}
""")
    generated = _compile_and_run_native_frontends(
        source,
        tmp_path,
        immutable_btrcc,
        "",
        module_units=module_units,
        fatal_error="destructor",
    )
    assert generated["reference"] == generated["selfhost"]


@pytest.mark.parametrize("module_units", [False, True], ids=["whole", "modules"])
@pytest.mark.parametrize(
    "operation",
    [
        "vector",
        "nullable-vector",
        "list-front",
        "list-back",
        "return-from-try",
        "no-mutation",
        "no-mutation-try",
    ],
)
def test_collection_return_owner_survives_throwing_epilogue(
    tmp_path, immutable_btrcc, module_units, operation
):
    source = tmp_path / "src"
    source.mkdir()
    mutates = not operation.startswith("no-mutation")
    custom = operation == "return-from-try" or not mutates
    collection = "List" if operation.startswith("list-") else "Vector"
    len_attr = "len" if custom else "length"
    declaration = (
        """
class Vector<T> {
    public T* data;
    public int len;
    public Vector() { self.data = (T*)malloc(sizeof(T) * (size_t)2); self.len = 0; }
    public void push(T value) { keep value; self.data[self.len] = value; self.len++; }
    public T popWithinTry() {
        try {
            self.len--;
            T value = self.data[self.len];
            release self.data[self.len];
            return value;
        } catch (string error) { methodCaught++; throw "method catch must stay exited"; }
    }
    public T firstAfterRelease() { release disposable; return self.data[0]; }
    public T firstWithinTry() {
        try { release disposable; return self.data[0]; }
        catch (string error) { methodCaught++; throw "method catch must stay exited"; }
    }
    public void free() {
        for (int index = 0; index < self.len; index++) { release self.data[index]; }
        free(self.data); self.data = null; self.len = 0;
    }
    public void __del__() { self.free(); }
}
"""
        if custom
        else ""
    )
    value_type = "ReturnNode?" if operation == "nullable-vector" else "ReturnNode"
    push = "pushBack" if collection == "List" else "push"
    pop = {
        "list-front": "popFront",
        "list-back": "popBack",
        "return-from-try": "popWithinTry",
        "no-mutation": "firstAfterRelease",
        "no-mutation-try": "firstWithinTry",
    }.get(operation, "pop")
    first, second = (2, 1) if operation == "list-front" else (1, 2)
    program = (
        ("" if custom else f"import Library.Core.Collections.{collection};\n")
        + """
#include <assert.h>
#include <stdlib.h>
int methodCaught = 0;
int destroyedFirst = 0;
int destroyedPopped = 0;
int destroyedBomb = 0;
class ReturnNode {
    public int id;
    public ReturnNode? next = null;
    public ReturnNode(int id) { self.id = id; }
    public void __del__() {
        if (self.id == 1) { destroyedFirst++; }
        if (self.id == 2) { destroyedPopped++; }
        if (self.id == 3) { destroyedBomb++; throw "pending cycle"; }
    }
}
ReturnNode? disposable = null;
"""
        + declaration
        + f"""
int main() {{
    {collection}<{value_type}> values = new {collection}<{value_type}>();
    values.{push}(new ReturnNode({first}));
    values.{push}(new ReturnNode({second}));
    {"ReturnNode held = new ReturnNode(4); disposable = held;" if not mutates else ""}
    ReturnNode? bomb = new ReturnNode(3);
    bomb.next = bomb;
    bomb = null;
    assert(destroyedBomb == 0);
    bool callerCaught = false;
    try {{
        {value_type} result = values.{pop}();
        assert(result != null);
        assert(false);
    }} catch (string error) {{
        assert(error == "pending cycle");
        callerCaught = true;
    }}
    assert(callerCaught && methodCaught == 0 && values.{len_attr} == {1 if mutates else 2});
    assert(destroyedFirst == 0 && destroyedPopped == {1 if mutates else 0} && destroyedBomb == 1);
    values.free();
    assert(values.{len_attr} == 0 && destroyedFirst == 1 && destroyedPopped == 1 && destroyedBomb == 1);
    print("PASS");
    return 0;
}}
"""
    )
    (source / "Main.btrc").write_text(program)
    generated = _compile_and_run_native_frontends(
        source,
        tmp_path,
        immutable_btrcc,
        "",
        module_units=module_units,
        fatal_error="pending cycle",
        no_stdlib=custom,
    )
    assert generated["reference"] == generated["selfhost"]


def test_kernel_only_modules_keep_the_unit_that_defines_their_descriptors(
    compiler: str, tmp_path, request
):
    """A module of nothing but @gpu kernels emits no C function, but it owns
    the shader descriptors its importers link against, so its unit survives
    and is the one place each descriptor is defined."""
    from types import SimpleNamespace

    if compiler == "python":
        command = [sys.executable, "-m", "src.compiler.python.main"]
    else:
        command = [str(request.getfixturevalue("immutable_btrcc"))]
    modules = tmp_path.resolve() / "modules"
    modules.mkdir()
    (modules / "Kernels.btrc").write_text(
        "@gpu(compute) void histogram(ElementIndex element, ReadWriteBuffer<Atomic<uint>> bins) {"
        " bins[element.index % 5].fetchAdd(1u); }\n"
    )
    (modules / "Main.btrc").write_text(
        """import Library.GPU.GPUDevice;
import Library.GPU.GPUCommandBatch;
import Library.GPU.GPUBuffer;
import ./Kernels.btrc;

int main() {
	if (!GPUDevice.isAvailable()) { return 77; }
	var device = GPUDevice.openForCompute();
	var bins = new GPUBuffer<uint>(device, 5);
	bins.clearZero();
	IGPUBuffer storage = bins;
	var batch = GPUCommandBatch.begin(device);
	batch.dispatch(histogram, 103, storage);
	batch.submitAndWait();
	return 0;
}
"""
    )
    units = _cli_units(
        command,
        SimpleNamespace(modules=modules),
        "Main.btrc",
        tmp_path.resolve() / "out",
        1,
    )
    definition = "\nconst BtrcGpuShaderDescriptor histogram__gpu = {"
    defining = [name for name, text in units.items() if definition in text]
    assert len(defining) == 1 and "Kernels" in defining[0], defining
    importing = [name for name, text in units.items() if "(&histogram__gpu)" in text]
    assert importing and defining[0] not in importing
    assert all(
        "extern const BtrcGpuShaderDescriptor histogram__gpu;" in units[name]
        for name in importing
    )
