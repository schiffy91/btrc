"""Direct records: a cached object named without preprocessing, and every change that must still miss."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from src.compiler.python.frontend.packages import NativeLinkPlan, PackageTarget
from src.runtime.link_plan.native_plan import (
    NativePlanBuilder,
    NativePlanError,
    _DirectRecords,
    _HeaderNames,
    _ObjectCache,
)
from tests.harness.toolchains import RUN_TIMEOUT, TOOL_TIMEOUT, host_c_compiler


@pytest.fixture(params=["preprocessed", "observed"])
def program(tmp_path, monkeypatch, request):
    """A one-unit program built through the real builder, its object cache and its tools.

    `build()` returns (program output, report); `commands` keeps every tool
    invocation of the last build, so a test can tell a preprocessing run
    (`-E`) and a compile (`-c`) apart from a direct hit, which runs neither.
    Its first object is named either by preprocessing the unit or by the
    files its compile reported (an observed compile); a record must answer
    the same way after either. A test's files are written just before it
    builds, so observed compiles here accept files changed up to the moment
    the compile starts."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("CPATH", raising=False)
    if request.param == "preprocessed":
        monkeypatch.setenv("BTRC_NATIVE_OBSERVED_COMPILES", "0")
    else:
        monkeypatch.delenv("BTRC_NATIVE_OBSERVED_COMPILES", raising=False)
        monkeypatch.setattr(_ObjectCache, "OBSERVED_SLACK_NS", 0)
    plan = tmp_path / "program.link.json"
    plan.write_text(NativeLinkPlan(PackageTarget.parse(None)).canonical_json())
    source = tmp_path / "program.c"
    output = tmp_path / "program"
    commands: list[list[str]] = []

    def run(command, **kwargs):
        commands.append(command)
        return subprocess.run(command, **kwargs)

    def build(**options):
        commands.clear()
        report = NativePlanBuilder(runner=run).build(
            plan_path=plan, generated_c=source, output=output, object_cache=tmp_path / "objects", **options
        )
        result = subprocess.run([str(output)], capture_output=True, text=True, check=True, timeout=RUN_TIMEOUT)
        return result.stdout, report

    def preprocessed() -> int:
        return sum("-E" in command and "-v" not in command for command in commands)

    def compiled() -> int:
        return sum("-c" in command for command in commands)

    class Program:
        pass

    state = Program()
    state.observed = request.param == "observed"
    state.tmp, state.source, state.commands = tmp_path, source, commands
    state.build, state.preprocessed, state.compiled = build, preprocessed, compiled
    return state


def _warm(program, expected, **options):
    """Build twice; the second build must reuse the object without preprocessing."""
    first, report = program.build(**options)
    assert first == expected
    assert report.direct_records == 1, "a compiled unit leaves a direct record"
    # An observed compile names the object without preprocessing the unit;
    # a compiler that cannot report its files preprocesses it.
    [status] = {unit.preprocessing_status for unit in report.units}
    assert status == "ordinary" or (program.observed and status == "observed")
    assert program.preprocessed() == (0 if status == "observed" else 2)
    second, report = program.build(**options)
    assert second == expected
    assert report.direct_hits == 1
    assert program.preprocessed() == 0 and program.compiled() == 0
    assert {unit.preprocessing_status for unit in report.units} == {"direct-hit"}


def _include_dirs(*directories: Path) -> tuple[str, ...]:
    return tuple(f"-I{directory}" for directory in directories)


def test_unchanged_build_names_its_object_without_preprocessing(program):
    program.source.write_text('#include <stdio.h>\nint main(void) { puts("one"); }\n')
    _warm(program, "one\n")


def test_source_edit_misses(program):
    program.source.write_text('#include <stdio.h>\nint main(void) { puts("one"); }\n')
    _warm(program, "one\n")
    program.source.write_text('#include <stdio.h>\nint main(void) { puts("two"); }\n')
    output, report = program.build()
    assert output == "two\n" and report.direct_hits == 0 and program.compiled() == 1


def test_header_edit_with_preserved_size_and_mtime_misses(program):
    header = program.tmp / "value.h"
    header.write_text("#define VALUE 41\n")
    program.source.write_text('#include <stdio.h>\n#include "value.h"\nint main(void) { printf("%d\\n", VALUE); }\n')
    _warm(program, "41\n")
    before = header.stat()
    header.write_text("#define VALUE 42\n")
    os.utime(header, ns=(before.st_atime_ns, before.st_mtime_ns))
    output, report = program.build()
    assert output == "42\n" and report.direct_hits == 0 and program.compiled() == 1


def test_deleted_header_misses_and_fails(program):
    header = program.tmp / "value.h"
    header.write_text("#define VALUE 41\n")
    program.source.write_text('#include <stdio.h>\n#include "value.h"\nint main(void) { printf("%d\\n", VALUE); }\n')
    _warm(program, "41\n")
    header.unlink()
    with pytest.raises(NativePlanError, match=r"value\.h"):
        program.build()


@pytest.mark.parametrize("spelling", ["<choice.h>", '"choice.h"', "<nested/choice.h>"])
def test_new_header_earlier_on_the_search_path_misses(program, spelling):
    early, late = program.tmp / "early", program.tmp / "late"
    name = spelling[1:-1]
    (late / name).parent.mkdir(parents=True)
    early.mkdir()
    (late / name).write_text("#define VALUE 1\n")
    program.source.write_text(
        f'#include <stdio.h>\n#include {spelling}\nint main(void) {{ printf("%d\\n", VALUE); }}\n'
    )
    flags = _include_dirs(early, late)
    _warm(program, "1\n", compile_flags=flags)
    (early / name).parent.mkdir(parents=True, exist_ok=True)
    (early / name).write_text("#define VALUE 2\n")
    output, report = program.build(compile_flags=flags)
    assert output == "2\n", "a header created earlier on the search path must shadow the cached one"
    assert report.direct_hits == 0 and program.compiled() == 1


def test_new_header_beside_the_includer_misses(program):
    # A quoted include looks in the including file's directory first.
    headers = program.tmp / "headers"
    headers.mkdir()
    (headers / "choice.h").write_text("#define VALUE 1\n")
    program.source.write_text('#include <stdio.h>\n#include "choice.h"\nint main(void) { printf("%d\\n", VALUE); }\n')
    flags = _include_dirs(headers)
    _warm(program, "1\n", compile_flags=flags)
    (program.tmp / "choice.h").write_text("#define VALUE 2\n")
    output, report = program.build(compile_flags=flags)
    assert output == "2\n" and report.direct_hits == 0


def test_shadowing_through_a_system_header_include_misses(program):
    # The new header is named only inside another header, not in the unit.
    early, late = program.tmp / "early", program.tmp / "late"
    early.mkdir()
    late.mkdir()
    (late / "outer.h").write_text("#include <inner.h>\n")
    (late / "inner.h").write_text("#define VALUE 1\n")
    program.source.write_text('#include <stdio.h>\n#include <outer.h>\nint main(void) { printf("%d\\n", VALUE); }\n')
    flags = _include_dirs(early, late)
    _warm(program, "1\n", compile_flags=flags)
    (early / "inner.h").write_text("#define VALUE 2\n")
    output, report = program.build(compile_flags=flags)
    assert output == "2\n" and report.direct_hits == 0


def test_has_include_probe_that_starts_to_succeed_misses(program):
    headers = program.tmp / "headers"
    headers.mkdir()
    program.source.write_text(
        "#include <stdio.h>\n"
        "#if __has_include(<optional.h>)\n#define VALUE 2\n#else\n#define VALUE 1\n#endif\n"
        'int main(void) { printf("%d\\n", VALUE); }\n'
    )
    flags = _include_dirs(headers)
    _warm(program, "1\n", compile_flags=flags)
    (headers / "optional.h").write_text("/* now present */\n")
    output, report = program.build(compile_flags=flags)
    assert output == "2\n" and report.direct_hits == 0


def test_search_directory_created_after_the_build_misses(program):
    # Clang drops a search directory that does not exist; creating it later
    # adds places to look.
    early, late = program.tmp / "early", program.tmp / "late"
    late.mkdir()
    (late / "choice.h").write_text("#define VALUE 1\n")
    program.source.write_text('#include <stdio.h>\n#include <choice.h>\nint main(void) { printf("%d\\n", VALUE); }\n')
    flags = _include_dirs(early, late)
    _warm(program, "1\n", compile_flags=flags)
    early.mkdir()
    (early / "choice.h").write_text("#define VALUE 2\n")
    output, report = program.build(compile_flags=flags)
    assert output == "2\n" and report.direct_hits == 0


def test_computed_include_follows_its_macro(program):
    early, late = program.tmp / "early", program.tmp / "late"
    early.mkdir()
    late.mkdir()
    (late / "config.h").write_text("#define VALUE 1\n")
    (late / "select.h").write_text("#define CONFIG_HEADER <config.h>\n")
    program.source.write_text(
        '#include <stdio.h>\n#include "select.h"\n#include CONFIG_HEADER\nint main(void) { printf("%d\\n", VALUE); }\n'
    )
    flags = _include_dirs(early, late)
    _warm(program, "1\n", compile_flags=flags)
    (early / "config.h").write_text("#define VALUE 2\n")
    output, report = program.build(compile_flags=flags)
    assert output == "2\n" and report.direct_hits == 0


@pytest.mark.parametrize(
    "flags",
    [("-DEXTRA=1",), ("-O1",), ("-Wno-unused-macros",)],
)
def test_changed_compile_flags_miss(program, flags):
    program.source.write_text('#include <stdio.h>\nint main(void) { puts("one"); }\n')
    _warm(program, "one\n")
    output, report = program.build(compile_flags=flags)
    assert output == "one\n" and report.direct_hits == 0 and program.compiled() == 1


def test_forced_include_reuses_the_first_build_and_tracks_header_changes(program):
    header = program.tmp / "forced.h"
    header.write_text('#define MESSAGE "one"\n')
    program.source.write_text("#include <stdio.h>\nint main(void) { puts(MESSAGE); }\n")
    flags = ("-include", str(header))
    output, first = program.build(compile_flags=flags)
    assert output == "one\n" and first.direct_records == 0
    output, second = program.build(compile_flags=flags)
    assert output == "one\n" and second.units[0].cache_status == "hit"
    header.write_text('#define MESSAGE "two"\n')
    output, third = program.build(compile_flags=flags)
    assert output == "two\n" and third.units[0].cache_status != "hit"


def test_changed_environment_misses(program, monkeypatch):
    headers = program.tmp / "headers"
    headers.mkdir()
    program.source.write_text('#include <stdio.h>\nint main(void) { puts("one"); }\n')
    _warm(program, "one\n")
    monkeypatch.setenv("CPATH", str(headers))
    output, report = program.build()
    assert output == "one\n" and report.direct_hits == 0


def test_changed_compiler_misses(program):
    if os.name == "nt":
        pytest.skip("this compiler-wrapper fixture uses a POSIX shell")
    compiler = host_c_compiler()
    if compiler is None:
        pytest.skip("a native C compiler is unavailable")
    wrapper = program.tmp / "compiler"
    script = f'#!/bin/sh\nexec {shlex.join(compiler)} "$@"\n'
    wrapper.write_text(script)
    wrapper.chmod(0o755)
    program.source.write_text('#include <stdio.h>\nint main(void) { puts("one"); }\n')
    _warm(program, "one\n", cc=str(wrapper))
    wrapper.write_text(script + "# a different compiler with the same --version\n")
    output, report = program.build(cc=str(wrapper))
    assert output == "one\n" and report.direct_hits == 0 and program.compiled() == 1


def test_clock_dependent_unit_gets_no_record(program):
    program.source.write_text('#include <stdio.h>\nint main(void) { puts(__DATE__ ? "one" : "two"); }\n')
    _, report = program.build()
    assert report.direct_records == 0
    if program.observed:
        # Only a record names an observed object: the unit moves to the
        # preprocessing path, which names its object without one.
        _, report = program.build()
        assert report.direct_hits == 0 and program.compiled() == 1 and program.preprocessed() == 2
    _, report = program.build()
    assert report.direct_hits == 0 and program.preprocessed() == 1 and program.compiled() == 0


def test_header_created_while_the_unit_compiles_leaves_no_record(program):
    # The preprocessor has already passed over `early/choice.h` when it
    # appears; a record written now would wrongly say it was always there.
    early, late = program.tmp / "early", program.tmp / "late"
    early.mkdir()
    late.mkdir()
    (late / "choice.h").write_text("#define VALUE 1\n")
    program.source.write_text('#include <stdio.h>\n#include <choice.h>\nint main(void) { printf("%d\\n", VALUE); }\n')
    flags = _include_dirs(early, late)
    plan = program.tmp / "program.link.json"
    output = program.tmp / "program"

    def run(command, **kwargs):
        completed = subprocess.run(command, **kwargs)
        if "-c" in command:
            (early / "choice.h").write_text("#define VALUE 2\n")
        return completed

    report = NativePlanBuilder(runner=run).build(
        plan_path=plan,
        generated_c=program.source,
        output=output,
        object_cache=program.tmp / "objects",
        compile_flags=flags,
    )
    assert report.direct_records == 0
    result, report = program.build(compile_flags=flags)
    assert result == "2\n" and report.direct_hits == 0


@pytest.mark.parametrize("damage", ["record", "object", "manifest"])
def test_damaged_cache_entry_misses(program, damage):
    program.source.write_text('#include <stdio.h>\nint main(void) { puts("one"); }\n')
    _warm(program, "one\n")
    objects = program.tmp / "objects"
    if damage == "record":
        targets = [path for path in (objects / "direct-v1").glob("*.json") if not path.name.startswith("set-")]
    else:
        targets = list(objects.glob("*.o" if damage == "object" else "*.json"))
    assert len(targets) == 1
    targets[0].write_bytes(b"interrupted or corrupt cache entry")
    output, report = program.build()
    assert output == "one\n"
    assert {unit.preprocessing_status for unit in report.units} != {"direct-hit"}
    # A damaged record only costs the preprocessing it saved; a damaged entry
    # compiles again. A damaged object is found when it is restored: its
    # record still names it, but its bytes no longer match.
    # An observed object has no other name than its record's.
    assert program.compiled() == (0 if damage == "record" and not program.observed else 1)
    # Either way the next build is a direct hit again.
    output, report = program.build()
    assert output == "one\n" and report.direct_hits == 1 and program.compiled() == 0


@pytest.mark.parametrize(
    ("text", "names"),
    [
        (
            b'#include <a.h>\n# include "b.h"\n#import <c/d.h>\n',
            [("angle", "a.h"), ("quote", "b.h"), ("angle", "c/d.h")],
        ),
        (b"#include_next <e.h>\n#if 0\n#include <dead.h>\n#endif\n", [("angle", "e.h"), ("angle", "dead.h")]),
        (b'#if __has_include(<f.h>) || __has_include_next("g.h")\n#endif\n', [("angle", "f.h"), ("quote", "g.h")]),
        (b"#ifndef __has_include\n#define __has_include(x) 0\n#endif\n#if defined(__has_include)\n#endif\n", []),
        (b"#/* a null directive */\n#in\\\nclude <h.h>\n", [("angle", "h.h")]),
        # Comments read as spaces before directives are: these are directives.
        (b"/* x */ #include <i.h>\n/* a\n b */ # /* c */ include <j.h> // k\n", [("angle", "i.h"), ("angle", "j.h")]),
        (b"#\ninclude <not-a-directive.h>\nint include;\n", []),
        # A comment that mentions a directive is not one (glibc's limits.h).
        (b"/* every\n   #include's guard protects itself\n */\n#include <k.h>\n", [("angle", "k.h")]),
        (b"#error don't\n#include <l.h>\n", [("angle", "l.h")]),
        # A comment that spans lines inside a directive continues it.
        (b"# /* spans\n lines */ include <n.h>\n", [("angle", "n.h")]),
        (b'const char *open = "/*";\n#include <m.h>\n', [("angle", "m.h")]),
    ],
)
def test_header_names_are_read_from_every_branch(text, names):
    found = _HeaderNames.read(text)
    assert found is not None and list(found[0]) == names


@pytest.mark.parametrize(
    "text",
    [
        b"#include HEADER(x)\n",
        # A comment marker inside a literal does not hide what follows.
        b'const char *open = "/*";\n#include HEADER(x)\n',
        b'const char *raw = R"(/*)";\n#include HEADER(x)\n',
        b"%:include <a.h>\n",
        b"??=include <a.h>\n",
        b"#embed <data.bin>\n",
        b"#if __has_include(NAME)\n#endif\n",
        b'#pragma GCC dependency "other.c"\n',
        b"const char *built = __DATE__;\n",
        b"const char *built = __TIMESTAMP__;\n",
        b"@import Foundation;\n",
    ],
)
def test_header_names_refuse_what_they_cannot_name(text):
    assert _HeaderNames.read(text) is None


def test_computed_include_names_its_macro():
    assert _HeaderNames.read(b"#include CONFIG_HEADER // chosen elsewhere\n") == ((), ("CONFIG_HEADER",))
    assert _HeaderNames.definitions(b"#define CONFIG_HEADER <config.h>\n", "CONFIG_HEADER") == [("angle", "config.h")]
    assert _HeaderNames.definitions(b"#define CONFIG_HEADER PICK(1)\n", "CONFIG_HEADER") == [None]
    assert _HeaderNames.definitions(b"#define CONFIG_HEADER(x) <x>\n", "CONFIG_HEADER") == [None]


@pytest.fixture
def private_directory(tmp_path):
    """A directory with no group- or world-writable ancestor, which the
    header reader needs before it keeps receipts (unlike /tmp)."""
    if sys.platform != "darwin":
        yield tmp_path
        return
    private = subprocess.run(
        ["/usr/bin/getconf", "DARWIN_USER_TEMP_DIR"], capture_output=True, text=True, check=False, timeout=TOOL_TIMEOUT
    ).stdout.strip()
    if not private:
        pytest.skip("the per-user temporary directory is unavailable")
    directory = Path(tempfile.mkdtemp(dir=private))
    try:
        yield directory
    finally:
        shutil.rmtree(directory, ignore_errors=True)


def test_receipt_provider_records_and_invalidates(private_directory, monkeypatch):
    monkeypatch.chdir(private_directory)
    # Exercise the platform preprocessing path even when observed builds are available.
    monkeypatch.setenv("BTRC_NATIVE_OBSERVED_COMPILES", "0")
    monkeypatch.delenv("CPATH", raising=False)
    plan = private_directory / "program.link.json"
    plan.write_text(NativeLinkPlan(PackageTarget.parse(None)).canonical_json())
    early, late = private_directory / "early", private_directory / "late"
    early.mkdir()
    late.mkdir()
    (late / "choice.h").write_text("#define VALUE 41\n")
    source = private_directory / "program.c"
    source.write_text('#include <stdio.h>\n#include <choice.h>\nint main(void) { printf("%d\\n", VALUE); }\n')
    output = private_directory / "program"

    def build():
        report = NativePlanBuilder().build(
            plan_path=plan,
            generated_c=source,
            output=output,
            object_cache=private_directory / "objects",
            compile_flags=_include_dirs(early, late),
        )
        result = subprocess.run([str(output)], capture_output=True, text=True, check=True, timeout=RUN_TIMEOUT)
        return result.stdout, report

    first, report = build()
    if sys.platform != "darwin":
        assert report.preprocessing_provider == "dependency-scan: host has no receipt provider"
    elif report.preprocessing_provider != "reader-receipts":
        pytest.skip(f"receipts are unavailable here: {report.preprocessing_provider}")
    assert first == "41\n" and report.direct_records == 1
    second, report = build()
    assert second == "41\n" and report.direct_hits == 1
    assert [unit.preprocessing_status for unit in report.units] == ["direct-hit"]
    # An edit that keeps size and mtime.
    header = late / "choice.h"
    before = header.stat()
    header.write_text("#define VALUE 42\n")
    os.utime(header, ns=(before.st_atime_ns, before.st_mtime_ns))
    third, report = build()
    assert third == "42\n" and report.direct_hits == 0 and report.direct_records == 1
    # A header created earlier on the search path.
    (early / "choice.h").write_text("#define VALUE 43\n")
    fourth, report = build()
    assert fourth == "43\n" and report.direct_hits == 0


def test_search_list_probe_keeps_the_source_language(tmp_path):
    seen = []

    def run(command, **kwargs):
        seen.append(command)
        return subprocess.CompletedProcess(command, 1, "", "")

    records = _DirectRecords(tmp_path, "host", lambda path: "")
    for name, flags in (("unit.cpp", []), ("unit.c", ["-xc"]), ("unit.inc", [])):
        source = tmp_path / name
        records._search(run, ["cc", *flags, "-c", str(source), "-o", "unit.o"], source)
    assert seen == [
        ["cc", "-x", "c++", os.devnull, "-E", "-v", "-o", os.devnull],
        ["cc", "-xc", os.devnull, "-E", "-v", "-o", os.devnull],
    ], "a source whose language the driver would guess from its name gets no record"


def _observed_program(program):
    assert program.observed
    header = program.tmp / "value.h"
    header.write_text("#define VALUE 41\n")
    program.source.write_text('#include <stdio.h>\n#include "value.h"\nint main(void) { printf("%d\\n", VALUE); }\n')
    return header


def _changing_during_compile(program, path: Path, text: str):
    """A runner that rewrites `path` while the unit's compile runs."""

    def run(command, **kwargs):
        program.commands.append(command)
        if "-c" in command:
            path.write_text(text)
        return subprocess.run(command, **kwargs)

    return run


@pytest.mark.parametrize("program", ["observed"], indirect=True)
def test_mutable_framework_search_reuses_the_first_compile(program, monkeypatch):
    header = _observed_program(program)
    frameworks = program.tmp / "Frameworks"
    frameworks.mkdir()
    parse = _DirectRecords._parse_search

    def with_framework(text):
        return parse(text.replace("End of search list.", f" {frameworks} (framework directory)\nEnd of search list."))

    monkeypatch.setattr(_DirectRecords, "_parse_search", staticmethod(with_framework))
    output, cold = program.build()
    assert output == "41\n" and program.compiled() == 1
    assert cold.units[0].preprocessing_status != "observed"
    output, warm = program.build()
    assert output == "41\n" and program.compiled() == 0 and warm.direct_hits == 0
    header.write_text("#define VALUE 42\n")
    assert program.build()[0] == "42\n" and program.compiled() == 1


@pytest.mark.parametrize("program", ["observed"], indirect=True)
def test_observed_compile_names_its_object_by_the_files_it_read(program):
    _observed_program(program)
    output, report = program.build()
    assert output == "41\n" and program.preprocessed() == 0 and program.compiled() == 1
    [unit] = report.units
    assert (unit.preprocessing_status, unit.publication_status) == ("observed", "stored")
    stored = json.loads((program.tmp / "objects" / f"{unit.cache_key}.json").read_bytes())["inputs"]
    assert stored["observed"] == "compile" and "preprocessed" not in stored
    assert {Path(row["path"]).name for row in stored["dependencies"]} >= {"program.c", "value.h", "stdio.h"}
    # A preprocessing probe of the same unit cannot name the observed object.
    _, report = program.build()
    assert report.direct_hits == 1 and program.compiled() == 0


@pytest.mark.parametrize("changed", ["source", "header"])
@pytest.mark.parametrize("program", ["observed"], indirect=True)
def test_an_input_changed_during_an_observed_compile_sends_it_to_the_preprocessing_path(program, changed):
    header = _observed_program(program)
    path, text = (
        (program.source, '#include <stdio.h>\n#include "value.h"\nint main(void) { printf("%d\\n", VALUE + 1); }\n')
        if changed == "source"
        else (header, "#define VALUE 52\n")
    )
    plan = program.tmp / "program.link.json"
    report = NativePlanBuilder(runner=_changing_during_compile(program, path, text)).build(
        plan_path=plan, generated_c=program.source, output=program.tmp / "program", object_cache=program.tmp / "objects"
    )
    # The observed object is not stored; the unit is compiled again on the
    # preprocessing path, whose scans see the changed file.
    [unit] = report.units
    assert unit.preprocessing_status == "ordinary"
    assert sum("-c" in command for command in program.commands) == 2
    output, _ = program.build()
    assert output == ("42\n" if changed == "source" else "52\n")


@pytest.mark.parametrize("program", ["observed"], indirect=True)
def test_observed_compile_falls_back_when_the_compiler_cannot_report(program, monkeypatch):
    _observed_program(program)
    monkeypatch.setattr(_ObjectCache, "observable", lambda self, command: False)
    output, report = program.build()
    assert output == "41\n" and report.units[0].preprocessing_status == "ordinary" and program.preprocessed() == 2


@pytest.mark.parametrize("program", ["observed"], indirect=True)
def test_failed_observed_compile_reports_the_units_own_command(program):
    _observed_program(program)
    program.source.write_text("int main(void) { return missing; }\n")
    with pytest.raises(NativePlanError) as failure:
        program.build()
    assert "-MD" not in str(failure.value) and "missing" in str(failure.value)
