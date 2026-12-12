"""Strict-C warning contracts for structured IR and archive emission."""

import subprocess
import sys
from pathlib import Path

import pytest

import src.compiler.python.artifacts.stdlib as archive
from src.compiler.python import CompilerOptions
from src.compiler.python.application.compiler import Compiler
from src.compiler.python.application.pipeline import CompilationPipeline
from src.compiler.python.backend.c_emitter import CEmitter
from src.compiler.python.ir.nodes import (
    CType,
    IRBlock,
    IRExprStmt,
    IRFunctionDecl,
    IRFunctionDef,
    IRModule,
    IRParam,
    IRVar,
)
from src.compiler.python.ir.optimization.optimizer import IROptimizer
from tests.harness.toolchains import C_COMPILE_TIMEOUT, HOST_C_COMPILERS, RUN_TIMEOUT


def test_parameter_discards_run_after_function_dce_and_are_idempotent():
    main = IRFunctionDef(
        name="main",
        return_type=CType("void"),
        params=[
            IRParam(CType("int"), "used"),
            IRParam(CType("int"), "dead"),
        ],
        body=IRBlock(stmts=[IRExprStmt(expr=IRVar(name="used"))]),
    )
    module = IRModule(
        function_defs=[
            main,
            IRFunctionDef(
                name="dead",
                return_type=CType("void"),
                body=IRBlock(),
            ),
        ]
    )

    IROptimizer(module).optimize()
    IROptimizer(module).optimize()

    assert [function.name for function in module.function_defs] == ["main"]
    discards = [
        statement.expr.name
        for statement in main.body.stmts
        if (isinstance(statement, IRExprStmt) and isinstance(statement.expr, IRVar))
    ]
    assert discards == ["dead", "used"]
    assert [parameter.name for parameter in main.params] == ["used", "dead"]
    assert CEmitter().emit(module).count("(void)(dead);") == 1


def test_archive_exports_structured_callbacks_with_their_signatures():
    callback = IRFunctionDef(
        name="Node_visit",
        return_type=CType("void"),
        body=IRBlock(),
        is_static=True,
        archive_export=True,
    )
    module = IRModule(
        function_decls=[
            IRFunctionDecl(
                name="Node_visit",
                return_type=CType("void"),
                is_static=True,
            )
        ],
        function_defs=[callback],
    )

    CompilationPipeline().stdlib_archive.transform_module(module)

    assert not callback.is_static
    assert not module.function_decls[0].is_static
    assert CEmitter().emit(module).count("void Node_visit(void);") == 1


@pytest.mark.skipif(not HOST_C_COMPILERS or sys.platform == "win32", reason="requires a hosted C11 compiler")
@pytest.mark.parametrize("c_compiler", HOST_C_COMPILERS, ids=lambda path: Path(path).name)
def test_stdlib_archive_is_warning_clean_under_strict_c11(tmp_path: Path, c_compiler: str):
    output = tmp_path / "stdlib"
    compiler = Compiler(CompilationPipeline(archive_repository=archive.StdlibArtifactRepository()))
    assert compiler.build_stdlib_archive(str(output)).successful

    subprocess.run(
        [
            c_compiler,
            "-std=c11",
            "-pedantic-errors",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-c",
            str(output / archive.IMPL_NAME),
            "-o",
            str(output / "btrc_stdlib.o"),
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=C_COMPILE_TIMEOUT,
    )


# One call each, so the C compiler inlines the runtime search into main and
# sees the constant start: gcc reported a false -Warray-bounds for the built-in
# form from -O1 and for Strings.find from -O2.
_FIND_PAST_END_PROGRAMS = {
    "builtin": 'int main() {\n    if ("abc".find("c", 9) != -1) { return 1; }\n    return 0;\n}\n',
    "strings": (
        "import Library.Core.Text.Strings;\n\n"
        'int main() {\n    if (Strings.find("abc", "c", 9) != -1) { return 1; }\n    return 0;\n}\n'
    ),
}


@pytest.mark.skipif(not HOST_C_COMPILERS or sys.platform == "win32", reason="requires a hosted C11 compiler")
@pytest.mark.parametrize("c_compiler", HOST_C_COMPILERS, ids=lambda path: Path(path).name)
@pytest.mark.parametrize("form", sorted(_FIND_PAST_END_PROGRAMS))
def test_find_with_a_constant_start_past_the_end_is_warning_clean(tmp_path: Path, c_compiler: str, form: str):
    source = _FIND_PAST_END_PROGRAMS[form]
    program = tmp_path / "FindPastEnd.btrc"
    program.write_text(source)
    result = Compiler().compile(source, str(program), CompilerOptions(use_cache=False))
    assert result.successful, result.failure or result.diagnostics
    generated = tmp_path / "FindPastEnd.c"
    generated.write_text(result.c_source)
    for level in ("-O1", "-O2", "-O3"):
        executable = tmp_path / f"find{level}"
        build = subprocess.run(
            [
                c_compiler,
                "-std=c11",
                "-pedantic-errors",
                "-Wall",
                "-Wextra",
                "-Werror",
                level,
                str(generated),
                "-o",
                str(executable),
                "-lm",
            ],
            capture_output=True,
            text=True,
            timeout=C_COMPILE_TIMEOUT,
        )
        assert build.returncode == 0, f"{level}: {build.stderr}"
        assert subprocess.run([str(executable)], timeout=RUN_TIMEOUT).returncode == 0, level


# The batch runtime the native btrcc build uses (BTRC_SINGLE_THREADED with
# BTRC_BATCH_FAST_RUNTIME), with a literal short enough that GCC inlines the
# string helpers into main and sees its size. GCC 16 at -O2 reported a false
# -Warray-bounds for the tail read past 64 bytes in __btrc_string_length, and a
# false -Wfree-nonheap-object for the large-string free in
# __btrc_string_release, and a false -Warray-bounds for the copy in __btrc_trim.
_FAST_RUNTIME_LITERAL_PROGRAMS = {
    "length": "int main() {\n    string s = \"abcde\";\n    if (s.charAt(2) != 'c') { return 1; }\n    return 0;\n}\n",
    "release": 'int main() {\n    string s = "hello world";\n    if (!s.contains("world")) { return 1; }\n    return 0;\n}\n',
    "trim": 'int main() {\n    string s = "  hello  ";\n    if (s.trim().length != 5) { return 1; }\n    return 0;\n}\n',
}


@pytest.mark.skipif(not HOST_C_COMPILERS or sys.platform == "win32", reason="requires a hosted C11 compiler")
@pytest.mark.parametrize("c_compiler", HOST_C_COMPILERS, ids=lambda path: Path(path).name)
@pytest.mark.parametrize("form", sorted(_FAST_RUNTIME_LITERAL_PROGRAMS))
def test_fast_string_runtime_on_a_literal_is_warning_clean(tmp_path: Path, c_compiler: str, form: str):
    source = _FAST_RUNTIME_LITERAL_PROGRAMS[form]
    program = tmp_path / "FastLiteral.btrc"
    program.write_text(source)
    result = Compiler().compile(source, str(program), CompilerOptions(use_cache=False))
    assert result.successful, result.failure or result.diagnostics
    generated = tmp_path / "FastLiteral.c"
    generated.write_text(result.c_source)
    for level in ("-O1", "-O2", "-O3"):
        executable = tmp_path / f"fast{level}"
        build = subprocess.run(
            [
                c_compiler,
                "-std=c11",
                "-pedantic-errors",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-DBTRC_SINGLE_THREADED=1",
                "-DBTRC_BATCH_FAST_RUNTIME=1",
                level,
                str(generated),
                "-o",
                str(executable),
                "-lm",
            ],
            capture_output=True,
            text=True,
            timeout=C_COMPILE_TIMEOUT,
        )
        assert build.returncode == 0, f"{level}: {build.stderr}"
        assert subprocess.run([str(executable)], timeout=RUN_TIMEOUT).returncode == 0, level


# Platform.openPath and revealPath on Linux go through the desktop portal's
# D-Bus helpers in os.c. GCC 16 at -O3, with or without AddressSanitizer,
# reported a false -Wstringop-overflow for the header field write in
# __btrc_dbus_hdr_u32. The program is only compiled: running it would ask the
# desktop to open a file manager.
_DESKTOP_OPEN_PROGRAM = (
    "import Library.System.Platform;\n\n"
    "int main() {\n"
    '    if (!Environment.has("BTRC_NEVER_SET_DESKTOP_PATH")) { return 0; }\n'
    '    string path = Environment.get("BTRC_NEVER_SET_DESKTOP_PATH", "");\n'
    "    return Platform.openPath(path) && Platform.revealPath(path) ? 0 : 1;\n"
    "}\n"
)


@pytest.mark.skipif(not HOST_C_COMPILERS or sys.platform != "linux", reason="the D-Bus desktop helpers are Linux's")
@pytest.mark.parametrize("c_compiler", HOST_C_COMPILERS, ids=lambda path: Path(path).name)
@pytest.mark.parametrize("sanitized", [False, True], ids=["plain", "asan"])
def test_desktop_open_dbus_helpers_are_warning_clean(tmp_path: Path, c_compiler: str, sanitized: bool):
    program = tmp_path / "DesktopOpen.btrc"
    program.write_text(_DESKTOP_OPEN_PROGRAM)
    result = Compiler().compile(_DESKTOP_OPEN_PROGRAM, str(program), CompilerOptions(use_cache=False))
    assert result.successful, result.failure or result.diagnostics
    assert "__btrc_dbus_hdr_u32" in result.c_source
    generated = tmp_path / "DesktopOpen.c"
    generated.write_text(result.c_source)
    sanitizer = ["-fsanitize=address"] if sanitized else []
    for level in ("-O1", "-O2", "-O3"):
        build = subprocess.run(
            [
                c_compiler,
                "-std=c11",
                "-pedantic-errors",
                "-Wall",
                "-Wextra",
                "-Werror",
                level,
                *sanitizer,
                "-c",
                str(generated),
                "-o",
                str(tmp_path / f"desktop{level}.o"),
            ],
            capture_output=True,
            text=True,
            timeout=C_COMPILE_TIMEOUT,
        )
        assert build.returncode == 0, f"{level}: {build.stderr}"
