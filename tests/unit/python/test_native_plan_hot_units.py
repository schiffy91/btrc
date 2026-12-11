"""Per-unit optimization levels: hot units compile at the hot level.

1. `HotUnits` finds `@realtime`, `@dsp` and `@gpu` declarations but not their
   mentions in comments or strings, and reads the `#line` sources of a unit.
2. A real module-unit debug build compiles the unit holding `@realtime` code
   at `-O1` and every other unit at `-O0`; `--hot-path` adds a unit, and
   `--workspace-path` adds every unit with no edited code. The program runs.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from src.runtime.link_plan.hot_units import HotUnits
from tests.harness.toolchains import HOST_CLANG

REPO = Path(__file__).resolve().parents[3]


@pytest.mark.parametrize(
    ("text", "hot"),
    [
        ("class A {\n\tclass @realtime float f(float x) { return x; }\n}\n", True),
        ("@dsp(elementwise) float g(float x) { return x; }\n", True),
        ("@dsp float h(float x) { return x; }\n", True),
        ("@gpu void kernel() {}\n", True),
        ("/// Shared @realtime helpers.\nclass A {}\n", False),
        ("//! @dsp kernels live elsewhere\n/* @gpu */\nclass A {}\n", False),
        ("string s = \"@realtime\";\nchar c = '@';\n", False),
        ("class @realtimeish float f() { return 0.0f; }\n", False),
    ],
)
def test_declares_hot_code_ignores_comments_and_strings(text: str, hot: bool) -> None:
    assert HotUnits.declares_hot_code(text) is hot


def test_line_sources_reads_btrc_directives_only() -> None:
    raw = (
        b'#line 4 "/w/src/Dsp.btrc"\n'
        b"int x;\n"
        b'#line 9 "/w/out/m.unit-Dsp.c"\n'
        b'#line 12 "/w/src/Quo\\"te.btrc"\n'
        b'  #line 3 "/w/src/Indented.btrc"\n'
    )
    assert HotUnits.line_sources(raw) == frozenset({"/w/src/Dsp.btrc", '/w/src/Quo"te.btrc'})


def test_hot_paths_cover_files_and_directories(tmp_path: Path) -> None:
    package = tmp_path / "engine"
    (package / "src").mkdir(parents=True)
    plain = package / "src" / "Plain.btrc"
    plain.write_text("class Plain {}\n")
    other = tmp_path / "Other.btrc"
    other.write_text("class Other {}\n")
    hot = HotUnits(1, [package])
    assert hot.source_is_hot(str(plain))
    assert not hot.source_is_hot(str(other))
    assert hot.native_is_hot(package / "src" / "shim.c")
    assert not hot.native_is_hot(tmp_path / "engine-sibling" / "shim.c")
    with pytest.raises(ValueError):
        HotUnits(4)


def test_workspace_makes_library_code_hot(tmp_path: Path) -> None:
    workspace, library = tmp_path / "app", tmp_path / "stdlib"
    (workspace / "src").mkdir(parents=True)
    library.mkdir()
    edited = workspace / "src" / "View.btrc"
    edited.write_text("class View {}\n")
    dsp = workspace / "src" / "Dsp.btrc"
    dsp.write_text("class Dsp {\n\tclass @dsp float f(float x) { return x; }\n}\n")
    vector = library / "Vector.btrc"
    vector.write_text("class Vector {}\n")
    hot = HotUnits(1, workspace=[workspace])
    assert hot.library_is_hot
    assert not hot.unit_is_hot([str(edited)])
    assert not hot.unit_is_hot([str(edited), str(vector)])
    assert hot.unit_is_hot([str(edited), str(dsp)])
    assert hot.unit_is_hot([str(vector)])
    assert hot.unit_is_hot([])
    assert hot.native_is_hot(library / "shim.c")
    assert not hot.native_is_hot(workspace / "src" / "shim.c")
    assert not HotUnits(1).library_is_hot
    assert not HotUnits(1).unit_is_hot([])


def _write_program(root: Path) -> Path:
    src = root / "src"
    src.mkdir(parents=True)
    (root / "btrc.toml").write_text('manifest-version = 1\n\n[package]\nname = "hot"\nexports = []\n')
    (src / "Dsp.btrc").write_text(
        "/// Gain stage.\nclass Dsp {\n"
        "\t/// Halves a sample.\n"
        "\tpublic class @realtime float gain(float x) { return x * 0.5f; }\n}\n"
    )
    (src / "Note.btrc").write_text(
        '/// Mentions @realtime only in a comment.\nclass Note {\n\t/// A label.\n\tpublic class string label() { return "note"; }\n}\n'
    )
    main = src / "Main.btrc"
    main.write_text(
        "import ./Dsp.btrc;\nimport ./Note.btrc;\n\n"
        'int main() {\n\tprint(f"{Dsp.gain(3.0f)} {Note.label()}");\n\treturn 0;\n}\n'
    )
    return main


def _levels(report: Path) -> dict[str, str]:
    """Each unit's source file name and the `-O` level it compiled at."""
    units = json.loads(report.read_text())["units"]
    return {
        Path(unit["source"]).name: next(argument for argument in unit["command"] if argument.startswith("-O"))
        for unit in units
    }


@pytest.mark.skipif(HOST_CLANG is None, reason="per-unit levels are proven with a host Clang")
def test_module_unit_build_compiles_only_hot_units_at_the_hot_level(tmp_path: Path) -> None:
    main = _write_program(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    env = {**os.environ, "PYTHONPATH": str(REPO)}
    compile_result = subprocess.run(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            "--strict-imports",
            "--no-cache",
            "--debug",
            "--module-units",
            "--emit-link-plan",
            str(out / "m.link.json"),
            "--emit-units",
            str(out / "m"),
            str(main),
            "-o",
            str(out / "m.c"),
        ],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=600,
    )
    assert compile_result.returncode == 0, compile_result.stderr

    def link(name: str, *extra: str) -> tuple[Path, dict[str, str], dict]:
        binary, report = out / name, out / f"{name}.json"
        result = subprocess.run(
            [
                sys.executable,
                "-P",
                "-m",
                "src.runtime.link_plan.native_plan",
                "--plan",
                str(out / "m.link.json"),
                "--generated-c",
                str(out / "m.c"),
                "--output",
                str(binary),
                "--cc",
                str(HOST_CLANG),
                "--optimization",
                "0",
                "--debug-info",
                "--hot-optimization",
                "1",
                "--report-json",
                str(report),
                *extra,
            ],
            cwd=REPO,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=600,
        )
        assert result.returncode == 0, result.stderr
        return binary, _levels(report), json.loads(report.read_text())

    binary, levels, report = link("annotated")
    dsp = next(name for name in levels if "unit-Dsp-" in name)
    note = next(name for name in levels if "unit-Note-" in name)
    main_unit = next(name for name in levels if "unit-Main-" in name)
    assert levels[dsp] == "-O1"
    assert levels[note] == "-O0"
    assert levels[main_unit] == "-O0"
    assert levels["m.c"] == "-O0"
    assert report["hot_optimization"] == 1
    assert report["hot_units"] == sum(level == "-O1" for level in levels.values())
    ran = subprocess.run([str(binary)], capture_output=True, text=True, check=False, timeout=60)
    assert ran.returncode == 0 and ran.stdout.strip() == "1.500000 note", ran

    _, levels, _ = link("with-path", "--hot-path", str(main.parent / "Note.btrc"))
    assert levels[dsp] == "-O1"
    assert levels[note] == "-O1"
    assert levels[main_unit] == "-O0"

    # With the workspace named, only its own code that is not hot stays at -O0;
    # the primary, runtime and standard-library units compile at -O1.
    binary, levels, _ = link("with-workspace", "--workspace-path", str(tmp_path))
    assert {name for name, level in levels.items() if level == "-O0"} == {note, main_unit}
    assert levels["m.c"] == "-O1"
    ran = subprocess.run([str(binary)], capture_output=True, text=True, check=False, timeout=60)
    assert ran.returncode == 0 and ran.stdout.strip() == "1.500000 note", ran


def test_hot_path_requires_hot_optimization(tmp_path: Path) -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-P",
            "-m",
            "src.runtime.link_plan.native_plan",
            "--plan",
            str(tmp_path / "p.json"),
            "--generated-c",
            str(tmp_path / "p.c"),
            "--output",
            str(tmp_path / "p"),
            "--hot-path",
            str(tmp_path),
        ],
        cwd=REPO,
        env={**os.environ, "PYTHONPATH": str(REPO)},
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert result.returncode == 2
    assert "--hot-path and --workspace-path require --hot-optimization" in result.stderr
