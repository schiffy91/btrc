"""`[[native.toolkits]]`: shim toolkit modules in both compilers' plans and built by the plan builder.

docs/design/native-and-themed-ui.md, section 8.1. A package declares a toolkit module for Linux or
Windows; a program that reaches it carries one plan record per module, the same from both
compilers, and the plan builder links each into libbtrc-toolkit-NAME.so or btrc-toolkit-NAME.dll
beside the executable.
"""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder, NativePlanError, NativePlanReader
from tests.harness.toolchains import C_COMPILE_TIMEOUT, TRANSPILE_TIMEOUT, ZIG_CROSS_COMPILE_TIMEOUT

REPO = Path(__file__).resolve().parents[3]

MODULE = """\
#if defined(_WIN32)
#define EXPORT __declspec(dllexport)
#else
#define EXPORT __attribute__((visibility("default")))
#endif
EXPORT int fakeToolkitVersion(void);
EXPORT int fakeToolkitVersion(void) { return 7; }
"""


def run(command, **kwargs):
    zig_link = (
        Path(command[0]).stem == "zig" and len(command) > 1 and command[1] in {"cc", "c++"} and "-c" not in command
    )
    kwargs.setdefault("timeout", ZIG_CROSS_COMPILE_TIMEOUT if zig_link else C_COMPILE_TIMEOUT)
    kwargs["env"] = {**os.environ, "BTRC_HOME": str(REPO / "src")}
    return subprocess.run(command, **kwargs)


def package(root: Path, entries: str) -> Path:
    """A package whose Main.btrc reaches the module `Shell`, which the toolkit entries select."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "Toolkits").mkdir(exist_ok=True)
    (root / "Toolkits/Fake.c").write_text(MODULE)
    (root / "Toolkits/Other.c").write_text("int fakeToolkitOther(void);\nint fakeToolkitOther(void) { return 1; }\n")
    (root / "Shell.btrc").write_text("class Shell { class int answer() { return 1; } }\n")
    (root / "Unused.btrc").write_text("class Unused { class int answer() { return 2; } }\n")
    (root / "btrc.toml").write_text('manifest-version = 1\n[package]\nname = "ToolkitTest"\n' + entries)
    source = root / "Main.btrc"
    source.write_text("import ./Shell.btrc;\nint main() { return Shell.answer() - 1; }\n")
    return source


FAKE = (
    '[[native.toolkits]]\nname = "fake"\nos = ["linux", "windows"]\nmodules = ["Shell"]\n'
    'language = "c"\nstandard = "c11"\nsources = ["Toolkits/Other.c", "Toolkits/Fake.c"]\n'
)


def frontend_command(frontend: str, request) -> list[str]:
    if frontend == "reference":
        return [sys.executable, "-m", "src.compiler.python.main"]
    return [str(request.getfixturevalue("immutable_btrcc"))]


def compile_plan(source: Path, frontend: str, target: str, request) -> tuple[subprocess.CompletedProcess, Path]:
    plan = source.parent / f"{frontend}-{target}.json"
    result = run(
        [
            *frontend_command(frontend, request),
            str(source),
            "--target",
            target,
            "--no-cache",
            "-o",
            str(source.parent / f"{frontend}-{target}.c"),
            "--emit-link-plan",
            str(plan),
        ],
        capture_output=True,
        text=True,
        timeout=TRANSPILE_TIMEOUT,
    )
    return result, plan


@pytest.mark.parametrize("target", ["linux-x86_64", "windows-x86_64", "macos-aarch64"])
def test_both_compilers_write_the_same_toolkit_records(target, request, tmp_path):
    source = package(tmp_path, FAKE)
    plans = {}
    for frontend in ("reference", "selfhost"):
        result, plan = compile_plan(source, frontend, target, request)
        assert result.returncode == 0, result.stderr
        plans[frontend] = plan.read_text()
    assert plans["reference"] == plans["selfhost"]
    document = json.loads(plans["reference"])
    if target.startswith("macos"):
        assert "toolkits" not in document
        return
    root = os.path.realpath(tmp_path)
    assert document["toolkits"] == [
        {
            "language": "c",
            "libraries": [],
            "name": "fake",
            "package": "ToolkitTest",
            "pkg-config": [],
            "sources": [f"{root}/Toolkits/Fake.c", f"{root}/Toolkits/Other.c"],
            "standard": "c11",
        }
    ]
    assert not any(unit["path"].endswith("Fake.c") for unit in document["units"])
    NativePlanReader().read(plan)


def test_a_toolkit_follows_its_modules(request, tmp_path):
    source = package(tmp_path, FAKE.replace('modules = ["Shell"]', 'modules = ["Unused"]'))
    for frontend in ("reference", "selfhost"):
        result, plan = compile_plan(source, frontend, "linux-x86_64", request)
        assert result.returncode == 0, result.stderr
        assert "toolkits" not in json.loads(plan.read_text())


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (('name = "fake"', 'name = "Fake"'), "name must be 1 to 32 lowercase letters and digits"),
        (('os = ["linux", "windows"]', 'os = ["macos"]'), "must select os from linux and windows"),
        (('language = "c"', 'language = "objective-c"'), "language must be c or c++"),
        (('sources = ["Toolkits/Other.c", "Toolkits/Fake.c"]', "sources = []"), "sources"),
        (('sources = ["Toolkits/Other.c", "Toolkits/Fake.c"]', 'sources = ["../Fake.c"]'), "sources[0]"),
        (('standard = "c11"', 'standard = "c11"\nshell = true'), "shell"),
    ],
)
def test_both_compilers_refuse_a_bad_toolkit(change, message, request, tmp_path):
    source = package(tmp_path, FAKE.replace(*change))
    for frontend in ("reference", "selfhost"):
        result, _ = compile_plan(source, frontend, "linux-x86_64", request)
        assert result.returncode != 0 and message in result.stderr, (frontend, result.stderr)


def test_a_program_selects_each_toolkit_once(request, tmp_path):
    source = package(tmp_path, FAKE + FAKE.replace('sources = ["Toolkits/Other.c", ', "sources = ["))
    for frontend in ("reference", "selfhost"):
        result, _ = compile_plan(source, frontend, "linux-x86_64", request)
        assert result.returncode != 0 and "each toolkit module once" in result.stderr, (frontend, result.stderr)


def build(source: Path, target: str, request, tmp_path: Path):
    result, plan = compile_plan(source, "reference", target, request)
    assert result.returncode == 0, result.stderr
    output = tmp_path / ("program.exe" if target.startswith("windows") else "program")
    report = NativePlanBuilder(runner=run).build(
        plan_path=plan,
        generated_c=source.parent / f"reference-{target}.c",
        output=output,
        frontend=tuple(frontend_command("reference", request)),
        optimization=0,
        jobs=1,
    )
    return output, report


@pytest.mark.skipif(sys.platform != "linux", reason="requires Linux: a toolkit module is built for a Linux target")
def test_the_plan_builder_links_a_loadable_module_beside_the_executable(request, tmp_path):
    output, report = build(package(tmp_path / "package", FAKE), "linux-x86_64", request, tmp_path)
    module = output.parent / "libbtrc-toolkit-fake.so"
    assert report.toolkits == ["libbtrc-toolkit-fake.so"] and module.is_file()
    assert ctypes.CDLL(str(module)).fakeToolkitVersion() == 7
    assert subprocess.run([str(output)], timeout=C_COMPILE_TIMEOUT).returncode == 0


@pytest.mark.skipif(sys.platform != "linux", reason="requires Linux: a toolkit module is built for a Linux target")
def test_a_module_whose_packages_are_missing_is_reported_not_built(request, tmp_path):
    entries = FAKE.replace('standard = "c11"', 'standard = "c11"\npkg-config = ["btrc-no-such-package"]')
    output, report = build(package(tmp_path / "package", entries), "linux-x86_64", request, tmp_path)
    assert output.is_file() and not (output.parent / "libbtrc-toolkit-fake.so").exists()
    assert report.toolkits == []
    assert "toolkit fake not built: pkg-config cannot find btrc-no-such-package" in report.warnings


@pytest.mark.skipif(sys.platform == "win32", reason="cross-builds the Windows module with zig")
def test_the_plan_builder_links_a_windows_dll_beside_the_executable(request, tmp_path):
    output, report = build(package(tmp_path / "package", FAKE), "windows-x86_64", request, tmp_path)
    module = output.parent / "btrc-toolkit-fake.dll"
    assert report.toolkits == ["btrc-toolkit-fake.dll"] and module.read_bytes()[:2] == b"MZ"


def test_the_reader_refuses_toolkits_for_other_targets(request, tmp_path):
    source = package(tmp_path, FAKE)
    result, plan = compile_plan(source, "reference", "linux-x86_64", request)
    assert result.returncode == 0, result.stderr
    document = json.loads(plan.read_text())
    document["target"] = json.loads(compile_plan(source, "reference", "macos-aarch64", request)[1].read_text())[
        "target"
    ]
    document["toolchain"] = json.loads((tmp_path / "reference-macos-aarch64.json").read_text())["toolchain"]
    plan.write_text(json.dumps(document, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n")
    with pytest.raises(NativePlanError, match="toolkits require a linux or windows target"):
        NativePlanReader().read(plan)
