"""The stdlib requires first-party code, the target operating system and its optional platform features."""

import hashlib
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.harness.native import (
    POLICY,
    REPORT,
    RUNTIME,
    STDLIB,
    BinaryImports,
    DependencyAudit,
    DependencyPolicy,
)

ROOT = Path(__file__).resolve().parents[3]


def _copy(tmp_path: Path) -> tuple[Path, Path]:
    """A disposable copy of the library and runtime, laid out as in the tree."""
    stdlib = tmp_path / "src" / "stdlib"
    runtime = tmp_path / "src" / "runtime"
    shutil.copytree(STDLIB, stdlib)
    shutil.copytree(RUNTIME, runtime)
    return stdlib, runtime


def test_the_tree_has_no_unlisted_third_party_requirement() -> None:
    assert DependencyAudit().check() == []


def test_the_audit_document_is_current() -> None:
    assert REPORT.read_text() == DependencyAudit().report(), "run `python -m tests.harness.native report --write`"


def test_stdlib_has_no_general_third_party_exceptions() -> None:
    assert not DependencyPolicy().exceptions


def test_only_the_linux_gpu_bridge_can_load_the_wayland_display_library(tmp_path: Path) -> None:
    stdlib, runtime = _copy(tmp_path)
    directory = stdlib / "UI/Native/Linux/Wayland"
    directory.mkdir(exist_ok=True)
    for filename in ("GPUConnection.c", "OrdinaryWindow.c"):
        (directory / filename).write_text('void *bridge(void) { return dlopen("libwayland-client.so.0", 2); }\n')
    # A runtime load outside the GPU bridge must fail the dependency gate.
    ordinary = stdlib / "UI/Native/Linux/Wayland/Platform.c"
    ordinary.write_text(ordinary.read_text() + '\nvoid *direct(void) { return dlopen("libwayland-client.so.0", 2); }\n')
    audit = DependencyAudit(stdlib=stdlib, runtime=runtime)
    loads = {
        (r.source, audit._class(r))
        for r in audit.requirements()
        if r.target == "linux-x86_64" and r.name == "libwayland-client.so.0"
    }
    assert loads == {
        ("UI/Native/Linux/Wayland/GPUConnection.c", "feature"),
        ("UI/Native/Linux/Wayland/OrdinaryWindow.c", "third-party"),
        ("UI/Native/Linux/Wayland/Platform.c", "third-party"),
    }
    assert any(
        "UI/Native/Shim/Shim on target linux-x86_64 requires libwayland-client.so.0" in error for error in audit.check()
    )
    policy = audit.policy
    assert (
        policy.classify("macos", "loads", "libwayland-client.so.0", "UI/Native/Linux/Wayland/GPUConnection.c")[0]
        == "third-party"
    )
    assert policy.classify("linux", "binaries", "libwayland-client.so.0")[0] == "third-party"
    assert (
        policy.classify("linux", "loads", "libwayland-client.so.1", "UI/Native/Linux/Wayland/GPUConnection.c")[0]
        == "third-party"
    )


def test_normative_unicode_tables_and_license_are_exact_data(tmp_path: Path) -> None:
    stdlib = tmp_path / "src/stdlib"
    runtime = tmp_path / "src/runtime"
    runtime.mkdir(parents=True)
    policy = DependencyPolicy()
    pins = next(entry["sha256"] for entry in policy.standard_data if entry["name"].startswith("Unicode"))
    for relative in (path for entry in policy.standard_data for path in entry["sha256"]):
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / relative, target)
    audit = DependencyAudit(policy, stdlib, runtime)
    assert audit._bundled() == []
    directory = stdlib / "Core/Text/Unicode"
    table = directory / "GraphemeData.h"
    renamed = directory / "Extra.h"
    shutil.copyfile(table, renamed)
    (directory / "UNICODE-LICENSE.txt").unlink()
    table.write_bytes(b"int ordinary_function(void) { return 1; }\n")
    findings = audit._bundled()
    assert {item.name.rsplit("/", 1)[-1] for item in findings} == {renamed.name, table.name, "UNICODE-LICENSE.txt"}
    assert any(item.name.endswith(table.name) and "differs" in item.evidence for item in findings)
    pins[table.relative_to(tmp_path).as_posix()] = hashlib.sha256(table.read_bytes()).hexdigest()
    assert any("not a generated Unicode property table" in item.evidence for item in audit._bundled())


def test_character_property_table_is_pinned_and_holds_only_literal_arrays(tmp_path: Path) -> None:
    policy = DependencyPolicy()
    runtime = tmp_path / "src/runtime"
    runtime.mkdir(parents=True)
    for entry in policy.standard_data:
        for relative in entry["sha256"]:
            target = tmp_path / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / relative, target)
    audit = DependencyAudit(policy, tmp_path / "src/stdlib", runtime)
    assert audit._bundled() == []
    key = "src/stdlib/Core/Text/CharacterProperties.btrc"
    pins = next(entry["sha256"] for entry in policy.standard_data if key in entry["sha256"])
    table = tmp_path / key
    original = table.read_text()
    edits = (
        original.replace("0x9LL, ", "0x9LL, helper(), ", 1),
        "extern int helper();\n" + original,
        original + "static const int extra[1] = { cp };\n",
        original.replace("//! Generated by", "//! Written by", 1),
    )
    for edited in edits:
        table.write_text(edited)
        assert any("differs" in item.evidence for item in audit._bundled())
        pins[key] = hashlib.sha256(table.read_bytes()).hexdigest()
        assert any("not a generated character property table" in item.evidence for item in audit._bundled())


def test_protocol_registry_rejects_unreviewed_files_and_code(tmp_path: Path) -> None:
    policy = DependencyPolicy()
    runtime = tmp_path / "src/runtime"
    runtime.mkdir(parents=True)
    for entry in policy.standard_data:
        for relative in entry["sha256"]:
            target = tmp_path / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / relative, target)
    audit = DependencyAudit(policy, tmp_path / "src/stdlib", runtime)
    assert audit._bundled() == []
    directory = tmp_path / "src/stdlib/UI/Native/Linux/Wayland"
    table = directory / "KeysymData.h"
    renamed = directory / "AnotherKeysymTable.h"
    shutil.copyfile(table, renamed)
    (directory / "KEYSYM-LICENSE.txt").unlink()
    for name, description in (("KeysymData.h", "keysym registry"), ("KeysymCaseData.h", "Unicode case table")):
        source = directory / name
        source.write_text(source.read_text() + "int registry_function(void) { return 0; }\n")
        assert any(item.name.endswith(name) and "differs" in item.evidence for item in audit._bundled())
        key = source.relative_to(tmp_path).as_posix()
        pins = next(entry["sha256"] for entry in policy.standard_data if key in entry["sha256"])
        pins[key] = hashlib.sha256(source.read_bytes()).hexdigest()
        assert any(item.name.endswith(name) and description in item.evidence for item in audit._bundled())
    findings = {item.name.rsplit("/", 1)[-1] for item in audit._bundled()}
    assert findings == {"KEYSYM-LICENSE.txt", "AnotherKeysymTable.h", "KeysymCaseData.h", "KeysymData.h"}


def test_every_pending_row_is_a_live_requirement_with_a_replacement() -> None:
    audit = DependencyAudit()
    live = {(item.dependency, item.module, item.operating_system) for item in audit.third_party()}
    for row in audit.policy.pending:
        assert row["resolution"].strip()
        for system in row["os"]:
            assert (row["dependency"], row["module"], system) in live


@pytest.mark.parametrize(
    ("record", "expected"),
    [
        (
            '\n[[native.pkg-config]]\nname = "zlib"\nmodules = ["SHA256"]\nos = ["linux"]\n',
            "module Crypto/Hash/SHA256 on target linux-x86_64 requires zlib (pkg-config zlib",
        ),
        (
            '\n[[native.libraries]]\nname = "ssl"\nmodules = ["SHA256"]\nos = ["windows"]\n',
            "module Crypto/Hash/SHA256 on target windows-aarch64 requires ssl (libraries ssl",
        ),
        (
            '\n[[native.frameworks]]\nname = "Sparkle"\nmodules = ["SHA256"]\nos = ["macos"]\n',
            "module Crypto/Hash/SHA256 on target macos-aarch64 requires Sparkle (frameworks Sparkle",
        ),
    ],
)
def test_a_new_link_record_is_reported_with_module_target_and_dependency(
    tmp_path: Path, record: str, expected: str
) -> None:
    stdlib, runtime = _copy(tmp_path)
    manifest = stdlib / "Crypto" / "Hash" / "btrc.toml"
    manifest.write_text(manifest.read_text() + record)
    problems = DependencyAudit(stdlib=stdlib, runtime=runtime).check()
    assert problems
    assert any(expected in problem for problem in problems), problems
    assert all(problem.startswith("third-party requirement: module Crypto/Hash/SHA256") for problem in problems)


def test_a_toolkit_modules_records_and_sources_count_under_the_toolkit_on_its_systems(tmp_path: Path) -> None:
    stdlib, runtime = _copy(tmp_path)
    package = stdlib / "Crypto" / "Hash"
    (package / "Toolkits" / "Widgets").mkdir(parents=True)
    (package / "Toolkits" / "Widgets" / "Widgets.c").write_text("#include <widgets/widgets.h>\n")
    manifest = package / "btrc.toml"
    manifest.write_text(
        manifest.read_text()
        + '\n[[native.toolkits]]\nname = "widgets"\nos = ["linux"]\nmodules = ["SHA256"]\n'
        + 'sources = ["Toolkits/Widgets/Widgets.c"]\npkg-config = ["widgets"]\n'
    )
    problems = DependencyAudit(stdlib=stdlib, runtime=runtime).check()
    toolkit = "third-party requirement: module Crypto/Hash/Toolkits/widgets on target linux-"
    assert problems
    assert all(problem.startswith(toolkit) for problem in problems), problems
    assert any("(pkg-config widgets" in problem for problem in problems), problems
    assert any("(headers widgets/widgets.h" in problem for problem in problems), problems


def test_a_header_load_launch_and_bundled_notice_are_each_reported(tmp_path: Path) -> None:
    stdlib, runtime = _copy(tmp_path)
    header = stdlib / "Crypto" / "Hash" / "Apple" / "CommonDigest.h"
    header.write_text(
        header.read_text() + '\n#include <openssl/sha.h>\nvoid* probe(void) { return dlopen("libssl.so.3", 2); }\n'
    )
    module = stdlib / "Crypto" / "Hash" / "Fnv1a32.btrc"
    module.write_text(module.read_text() + '\nclass Fetch { class void now() { ChildProcess.run("wget", []); } }\n')
    (stdlib / "Crypto" / "Hash" / "Vendored.c").write_text("/* Copyright (c) 2001 Somebody Else */\nint vendored;\n")
    problems = "\n".join(DependencyAudit(stdlib=stdlib, runtime=runtime).check())
    assert (
        "module Crypto/Hash/Apple/NativeSHA256Provider on target macos-aarch64 requires openssl/sha.h (headers"
        in problems
    )
    assert "module Crypto/Hash/Apple/NativeSHA256Provider on target ios-aarch64 requires libssl.so.3 (loads" in problems
    assert "module Crypto/Hash/Fnv1a32 on target linux-x86_64 requires wget (programs wget" in problems
    assert "module Crypto/Hash/Fnv1a32 on target windows-x86_64 requires wget" in problems
    assert (
        "module Crypto/Hash/Vendored.c on target android-aarch64 requires bundled source src/stdlib/Crypto/Hash/Vendored.c"
        in problems
    )


def test_os_interface_declarations_are_not_bundled_code(tmp_path: Path) -> None:
    """A vendor's notice under an os-interfaces path is an OS interface; the same file elsewhere is bundled."""
    stdlib, runtime = _copy(tmp_path)
    rows = DependencyPolicy().os_interfaces
    assert [row["path"] for row in rows] == ["src/stdlib/GPU/Vulkan/khronos/"]
    declared = tmp_path / rows[0]["path"] / "vulkan_probe.h"
    declared.parent.mkdir(parents=True, exist_ok=True)
    declared.write_text(
        "/* Copyright 2015-2026 The Khronos Group Inc.\n * SPDX-License-Identifier: Apache-2.0 OR MIT */\n"
    )
    elsewhere = stdlib / "GPU" / "vulkan_probe.h"
    elsewhere.write_text(declared.read_text())
    findings = {item.name for item in DependencyAudit(stdlib=stdlib, runtime=runtime)._bundled()}
    assert "src/stdlib/GPU/vulkan_probe.h" in findings
    assert not any(name.startswith(rows[0]["path"]) for name in findings)


def test_a_removed_requirement_makes_its_pending_row_stale(tmp_path: Path) -> None:
    pending = DependencyPolicy().pending
    if not pending:
        pytest.skip("no pending dependency removals")
    row = pending[0]
    policy = tmp_path / POLICY.name
    policy.write_text(
        POLICY.read_text()
        + f'\n[[pending]]\ndependency = "{row["dependency"]}"\nmodule = "Crypto/Hash/SHA256"\nos = ["linux"]\nresolution = "none"\n'
    )
    problems = DependencyAudit(DependencyPolicy(policy)).check()
    assert problems == [
        f"stale pending row: module Crypto/Hash/SHA256 no longer requires {row['dependency']} on linux; remove it from {POLICY.name}"
    ]


def test_another_systems_header_in_a_shared_source_is_not_a_finding() -> None:
    """A shared source reaches <windows.h> only under its own conditional."""
    names = {
        (item.module, item.target, item.name) for item in DependencyAudit().third_party() if item.kind == "headers"
    }
    assert not any(name in ("windows.h", "pty.h", "util.h", "libproc.h") for _, _, name in names)


def test_literal_runtime_loads_follow_the_source_branch(tmp_path: Path) -> None:
    path = tmp_path / "driver.c"
    text = """#if defined(_WIN32)
LoadLibraryA("vendor.dll");
#elif defined(__linux__) && !defined(__ANDROID__)
dlopen("libvendor.so", 2);
#endif
dlopen("misplaced.dll", 2);
"""
    targets = ("windows-x86_64", "linux-x86_64", "android-aarch64")
    assert DependencyAudit._target_loads(text, path, targets) == {
        targets[0]: {"vendor.dll", "misplaced.dll"},
        targets[1]: {"libvendor.so", "misplaced.dll"},
        targets[2]: {"misplaced.dll"},
    }


def test_collective_fixture_flag_only_enables_nccl_in_test_builds() -> None:
    path = STDLIB / "GPU/Cuda/CudaCollective.c"
    audit = DependencyAudit()
    findings = audit._file(
        path, ("GPU/Cuda/CollectiveBinding",), ("linux-x86_64", "windows-x86_64"), frozenset(), set()
    )
    assert [(item.target, audit._class(item)) for item in findings if item.name == "libnccl.so.2"] == [
        ("linux-x86_64", "feature")
    ]


def test_misplaced_driver_load_is_still_a_third_party_dependency(tmp_path: Path) -> None:
    stdlib = tmp_path / "src/stdlib"
    source = stdlib / "GPU/Cuda/CudaDriver.c"
    source.parent.mkdir(parents=True)
    source.write_text('#if defined(__linux__)\ndlopen("nvcuda.dll", 2);\n#endif\n')
    audit = DependencyAudit(stdlib=stdlib, runtime=tmp_path / "src/runtime")
    findings = audit._file(source, ("GPU/GPUDevice",), ("linux-x86_64", "windows-x86_64"), frozenset(), set())
    assert [(item.target, item.name, audit._class(item)) for item in findings] == [
        ("linux-x86_64", "nvcuda.dll", "third-party")
    ]


def _compile(tmp_path: Path, compiler: list[str], flags: list[str], output: str) -> Path | None:
    source = tmp_path / "probe.c"
    source.write_text(
        '#include <math.h>\n#include <stdio.h>\nint main(int c, char** v) { (void)v; printf("%f", sqrt((double)c)); return 0; }\n'
    )
    built = tmp_path / output
    command = [*compiler, str(source), *flags, "-o", str(built)]
    ran = subprocess.run(command, capture_output=True, text=True, timeout=240)
    return built if ran.returncode == 0 and built.is_file() else None


@pytest.mark.skipif(sys.platform != "linux", reason="reads an ELF program built by the host compiler")
def test_a_linux_programs_imports_are_read_and_classified(tmp_path: Path) -> None:
    if not shutil.which("cc"):
        pytest.skip("no C compiler")
    plain = _compile(tmp_path, ["cc"], ["-Wl,--no-as-needed", "-lm"], "plain")
    assert plain is not None
    imports = BinaryImports.read(plain)
    assert any(name.startswith("libc.so") for name in imports) and any(name.startswith("libm.so") for name in imports)
    assert DependencyAudit().binary_problems(plain, "linux-x86_64") == []
    # A library that is not the system's is named, with the program and target.
    foreign = tmp_path / "libforeign.so"
    stub = tmp_path / "foreign.c"
    stub.write_text("int foreign(void) { return 1; }\n")
    subprocess.run(["cc", "-shared", "-fPIC", str(stub), "-o", str(foreign)], check=True, timeout=240)
    linked = _compile(tmp_path, ["cc"], ["-Wl,--no-as-needed", f"-L{tmp_path}", "-lforeign", "-lm"], "linked")
    assert linked is not None
    assert DependencyAudit().binary_problems(linked, "linux-x86_64") == [
        "third-party requirement: linked on target linux-x86_64 imports libforeign.so"
    ]


@pytest.mark.parametrize(
    ("zig_target", "target", "output", "expected"),
    [
        ("x86_64-windows-gnu", "windows-x86_64", "probe.exe", "kernel32.dll"),
        ("aarch64-macos", "macos-aarch64", "probe-macos", "/usr/lib/libSystem.B.dylib"),
    ],
)
def test_windows_and_macos_import_tables_are_read(
    tmp_path: Path, zig_target: str, target: str, output: str, expected: str
) -> None:
    if not shutil.which("zig"):
        pytest.skip("zig is unavailable")
    built = _compile(tmp_path, ["zig", "cc", "-target", zig_target], [], output)
    if built is None:
        pytest.skip(f"zig cannot link {zig_target} here")
    imports = [name.lower() if target.startswith("windows") else name for name in BinaryImports.read(built)]
    assert expected in imports
    assert DependencyAudit().binary_problems(built, target) == []


VENDORED = "src/stdlib/Data/SQLite/Bundled/"
VENDORED_MODULE = "Data/SQLite/SQLiteDatabase"


def _vendored_policy(tmp_path: Path, edit) -> DependencyPolicy:
    """The policy with its vendored-sources rows rewritten by `edit`."""
    text = POLICY.read_text()
    start, end = text.index("[[vendored-sources]]"), text.index("[[decisions]]")
    policy = tmp_path / POLICY.name
    policy.write_text(text[:start] + edit(text[start:end]) + text[end:])
    return DependencyPolicy(policy)


def _outside(problems: list[str]) -> set[tuple[str, str]]:
    """The (module, target) of each use of vendored source outside its row."""
    found = set()
    for problem in problems:
        if problem.startswith("vendored source outside its row: module "):
            module, rest = problem.removeprefix("vendored source outside its row: module ").split(" on target ", 1)
            found.add((module, rest.split(" ", 1)[0]))
    return found


def test_the_vendored_sqlite_is_pinned_and_limited_to_the_targets_without_a_system_sqlite() -> None:
    audit = DependencyAudit()
    row = audit.policy.vendored_files[VENDORED + "sqlite3.c"]
    assert sorted(row["sha256"]) == [VENDORED + "sqlite3.c", VENDORED + "sqlite3.h"]
    assert 'HANDOFF_PLAN.md Section 5, Track W2-E, "system/bundled sqlite3"' in row["decision"]
    for name, digest in row["sha256"].items():
        assert hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == digest
    requirements = audit.requirements()
    vendored = {
        (item.name, item.module, item.operating_system, audit._class(item))
        for item in requirements
        if item.kind == "vendored"
    }
    assert vendored == {
        (VENDORED + name, VENDORED_MODULE, system, "vendored")
        for name in ("sqlite3.c", "sqlite3.h")
        for system in ("android", "linux", "web")
    }
    # The pin is the review: nothing the amalgamation includes is a requirement.
    assert not [item for item in requirements if item.source.startswith("Data/SQLite/Bundled/sqlite3")]
    system = {(item.operating_system, item.kind, item.name) for item in requirements if item.module == VENDORED_MODULE}
    assert {("macos", "libraries", "sqlite3"), ("ios", "libraries", "sqlite3")} <= system
    assert {("macos", "headers", "sqlite3.h"), ("ios", "headers", "sqlite3.h")} <= system
    assert ("windows", "loads", "winsqlite3.dll") in system
    assert not [entry for entry in system if entry[1] in ("libraries", "loads") and entry[0] in ("android", "web")]


def test_a_changed_byte_and_a_use_outside_the_row_fail_the_check(tmp_path: Path) -> None:
    stdlib, runtime = _copy(tmp_path)
    amalgamation = stdlib / "Data/SQLite/Bundled/sqlite3.c"
    data = bytearray(amalgamation.read_bytes())
    data[len(data) // 2] ^= 1
    amalgamation.write_bytes(bytes(data))
    apple = stdlib / "Data/SQLite/Apple/SystemSQLite.c"
    apple.write_text(apple.read_text() + '\n#include "../Bundled/sqlite3.h"\n')
    (stdlib / "Crypto/Hash/Borrowed.c").write_text('#include "../../Data/SQLite/Bundled/sqlite3.h"\nint borrowed;\n')
    audit = DependencyAudit(stdlib=stdlib, runtime=runtime)
    problems = audit.check()
    text = "\n".join(problems)
    assert (
        f"module {VENDORED_MODULE} on target linux-x86_64 requires unverified vendored source {VENDORED}sqlite3.c "
        f"(bundled {VENDORED}sqlite3.c: differs from the reviewed vendored source)"
    ) in text
    assert _outside(problems) == {
        (VENDORED_MODULE, "macos-aarch64"),
        (VENDORED_MODULE, "macos-x86_64"),
        (VENDORED_MODULE, "ios-aarch64"),
        (VENDORED_MODULE, "ios-aarch64-simulator"),
        *(("Crypto/Hash/Borrowed.c", target[0]) for target in audit.targets),
    }
    outside = [problem for problem in problems if problem.startswith("vendored source outside its row")]
    assert all(f"uses {VENDORED}sqlite3.h" in problem for problem in outside)
    assert all(f"allows {VENDORED_MODULE} on android, linux, web" in problem for problem in outside)
    assert "Data/SQLite/Apple/SystemSQLite.c includes it" in text and "Crypto/Hash/Borrowed.c includes it" in text


def test_a_system_the_vendored_row_does_not_list_fails_the_check(tmp_path: Path) -> None:
    policy = _vendored_policy(tmp_path, lambda rows: rows.replace('os = ["android", "linux", "web"]', 'os = ["linux"]'))
    problems = [problem for problem in DependencyAudit(policy).check() if "vendored" in problem]
    assert problems and all(problem.startswith("vendored source outside its row") for problem in problems)
    assert {target for _, target in _outside(problems)} == {"android-aarch64", "android-x86_64", "web-wasm32"}
    assert all(f"allows {VENDORED_MODULE} on linux" in problem for problem in problems)


def test_a_module_the_vendored_row_does_not_list_fails_the_check(tmp_path: Path) -> None:
    policy = _vendored_policy(
        tmp_path, lambda rows: rows.replace(f'modules = ["{VENDORED_MODULE}"]', 'modules = ["Data/SQLite/SQLiteRow"]')
    )
    problems = [problem for problem in DependencyAudit(policy).check() if "vendored" in problem]
    assert problems and {module for module, _ in _outside(problems)} == {VENDORED_MODULE}
    assert all(problem.startswith("vendored source outside its row") for problem in problems)


def test_removing_the_vendored_row_removes_it_from_the_report_and_fails_the_check(tmp_path: Path) -> None:
    listed = DependencyAudit().report()
    section = listed[listed.index("## Reviewed vendored source") : listed.index("## Owner decisions")]
    assert "### SQLite 3.53.3 amalgamation" in section
    assert 'HANDOFF_PLAN.md Section 5, Track W2-E, "system/bundled sqlite3"' in section
    assert f"- Allowed for: `{VENDORED_MODULE}` on android, linux, web" in section
    assert f"- Used by: `{VENDORED_MODULE}` on android, linux, web" in section
    for name, digest in DependencyPolicy().vendored_files[VENDORED + "sqlite3.c"]["sha256"].items():
        assert f"- `{name}` SHA-256 `{digest}`" in section

    audit = DependencyAudit(_vendored_policy(tmp_path, lambda rows: ""))
    assert not audit.policy.vendored_sources
    removed = audit.report()
    assert "Reviewed vendored source" not in removed and "SQLite 3.53.3" not in removed
    # Without the row the amalgamation is ordinary source, scanned include by include.
    problems = "\n".join(audit.check())
    assert f"third-party requirement: module {VENDORED_MODULE} on target linux-x86_64 requires" in problems
    assert "Data/SQLite/Bundled/sqlite3.c includes it" in problems


def test_a_missing_vendored_file_and_an_unused_pin_are_reported(tmp_path: Path) -> None:
    stdlib, runtime = _copy(tmp_path)
    audit = DependencyAudit(stdlib=stdlib, runtime=runtime)
    assert audit._vendored_pins() == []
    wrapper = stdlib / "Data/SQLite/Bundled/BundledSQLite.c"
    wrapper.write_text(wrapper.read_text().replace('#include "sqlite3.h"\n', ""))
    assert [problem for problem in audit.check() if "vendored" in problem] == [
        f"stale vendored pin: no native source includes {VENDORED}sqlite3.h; remove it from {POLICY.name}"
    ]
    header = stdlib / "Data/SQLite/Bundled/sqlite3.h"
    header.unlink()
    assert {(item.module, item.operating_system, item.name, item.evidence) for item in audit._vendored_pins()} == {
        (VENDORED_MODULE, system, VENDORED + "sqlite3.h", "reviewed vendored source is missing")
        for system in ("android", "linux", "web")
    }
    header.symlink_to(ROOT / VENDORED / "sqlite3.h")
    assert {item.evidence for item in audit._vendored_pins()} == {"differs from the reviewed vendored source"}


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (lambda rows: rows.replace("decision = ", "note = "), "lacks 'decision'"),
        (lambda rows: rows.replace('os = ["android", "linux", "web"]', "os = []"), "lacks 'os'"),
        (lambda rows: rows.replace('"linux", "web"]', '"linux", "plan9"]'), "unknown systems ['plan9']"),
        (lambda rows: rows.replace('sqlite3.c" = "8', 'sqlite3.c" = "X'), "bad pin"),
        (lambda rows: rows.replace(f'"{VENDORED}sqlite3.h"', '"tests/sqlite3.h"'), "bad pin"),
        (lambda rows: rows + rows, "is pinned twice"),
    ],
)
def test_a_malformed_vendored_row_is_refused(tmp_path: Path, edit, message: str) -> None:
    with pytest.raises(ValueError, match=r"vendored-sources|pinned twice") as refused:
        _vendored_policy(tmp_path, edit)
    assert message in str(refused.value)


def test_the_command_reports_and_fails(tmp_path: Path) -> None:
    ran = subprocess.run(
        [sys.executable, "-m", "tests.harness.native", "check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.startswith("stdlib dependencies: no unlisted third-party requirement")
