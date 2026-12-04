"""Tests for the compiler driver (main.py): CLI flags, include/import
resolution, stdlib selection, error formatting, and IR dumping."""

import json
import os
import pickle
import re
import subprocess
import sys
from pathlib import Path

import pytest

import src.compiler.python.frontend.sources as frontend_stdlib_owner
from src.compiler.python import Compiler
from src.compiler.python.analyzer.analyzer import SemanticAnalyzer
from src.compiler.python.cli.compiler import CompilerCommand, CompilerDiagnostics
from src.compiler.python.frontend.packages import IncludeResolutionError
from src.compiler.python.frontend.sources import StdlibAstCache, StdlibRepository
from src.compiler.python.frontend.stage import FrontendStage
from src.compiler.python.main import main as compiler_main
from tests.harness.toolchains import C_COMPILE_TIMEOUT, RUN_TIMEOUT, TRANSPILE_TIMEOUT, host_c_compiler

RESOLVER = FrontendStage().resolver
STDLIB = StdlibRepository()

# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------


def write(path, content):
    with open(path, "w") as f:
        f.write(content)
    return str(path)


def run_main(monkeypatch, argv):
    monkeypatch.setattr(sys, "argv", ["btrcpy", *argv])
    compiler_main()


HELLO = 'int main() { print("PASS"); return 0; }\n'
BARE = "int main() { return 0; }\n"


# --------------------------------------------------------------------------
# end-to-end driver flags
# --------------------------------------------------------------------------


def test_default_compile_writes_output(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    src = write(tmp_path / "a.btrc", HELLO)
    run_main(monkeypatch, [src, "-o", str(tmp_path / "a.c")])
    out = capsys.readouterr().out
    assert "Transpiled" in out
    assert os.path.exists(tmp_path / "a.c")
    assert "int main" in (tmp_path / "a.c").read_text()


def test_default_output_name(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    src = write(tmp_path / "prog.btrc", HELLO)
    run_main(monkeypatch, [src])
    assert os.path.exists(tmp_path / "prog.c")


def test_cached_second_run(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    src = write(tmp_path / "c.btrc", HELLO)
    run_main(monkeypatch, [src, "-o", str(tmp_path / "c.c")])
    capsys.readouterr()
    run_main(monkeypatch, [src, "-o", str(tmp_path / "c.c")])
    assert "(cached)" in capsys.readouterr().out


def test_cached_default_output(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    src = write(tmp_path / "d.btrc", HELLO)
    run_main(monkeypatch, [src])
    capsys.readouterr()
    run_main(monkeypatch, [src])  # cache hit, default output path branch
    assert "(cached)" in capsys.readouterr().out


@pytest.mark.parametrize("flag", ["--no-cache"])
def test_cli_explicit_pipeline_run_bypasses_directive_storage(tmp_path, monkeypatch, flag):
    from src.compiler.python.artifacts.cache import CompilerCache

    monkeypatch.setenv("BTRC_CACHE_DIR", str(tmp_path / "cache"))
    src = write(tmp_path / "Main.btrc", "import ./Value.btrc;\nint main() { return value(); }\n")
    write(tmp_path / "Value.btrc", "int value() { return 7; }\n")
    run_main(monkeypatch, [src, "-o", str(tmp_path / "program.c")])
    assert len(list((tmp_path / "cache").glob("*.directives.json"))) == 2

    def unexpected_cache_access(*_args, **_kwargs):
        raise AssertionError("explicit full pipeline runs must not use directive storage")

    monkeypatch.setattr(CompilerCache, "load_directives", unexpected_cache_access)
    monkeypatch.setattr(CompilerCache, "store_directives", unexpected_cache_access)
    run_main(monkeypatch, [flag, src, "-o", str(tmp_path / "program.c")])


def test_cli_profile_reads_directive_storage(tmp_path, monkeypatch):
    """Profiling measures the build a user gets, so it keeps directive
    storage, as btrcc's BTRC_TIMING does."""
    from src.compiler.python.artifacts.cache import CompilerCache

    monkeypatch.setenv("BTRC_CACHE_DIR", str(tmp_path / "cache"))
    src = write(tmp_path / "Main.btrc", "import ./Value.btrc;\nint main() { return value(); }\n")
    write(tmp_path / "Value.btrc", "int value() { return 8; }\n")
    run_main(monkeypatch, [src, "-o", str(tmp_path / "program.c")])
    loads = []
    load = CompilerCache.load_directives

    def counted(self, *args, **kwargs):
        loads.append(args)
        return load(self, *args, **kwargs)

    monkeypatch.setattr(CompilerCache, "load_directives", counted)
    # Another output path misses the artifact cache, so the run resolves.
    run_main(monkeypatch, ["--profile", src, "-o", str(tmp_path / "other.c")])
    assert loads


def test_emit_tokens(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    src = write(tmp_path / "t.btrc", BARE)
    run_main(monkeypatch, [src, "--emit-tokens"])
    out = capsys.readouterr().out
    assert "Token" in out


def test_emit_ast(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    src = write(tmp_path / "t.btrc", BARE)
    run_main(monkeypatch, [src, "--emit-ast"])
    assert "FunctionDecl" in capsys.readouterr().out


def test_emit_ir(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    src = write(
        tmp_path / "t.btrc",
        "enum Color { RED, GREEN = 5 };\n"
        "struct Point { int x; int y; };\n"
        "int add(int a, int b) { return a + b; }\n"
        "int main() { return add(1, 2); }\n",
    )
    run_main(monkeypatch, [src, "--emit-ir"])
    out = capsys.readouterr().out
    assert '"$format": "btrc-ir-v1"' in out
    assert '"$type": "IREnumDef"' in out
    assert '"$type": "IRStructDef"' in out
    assert '"$type": "IRFunctionDef"' in out


def test_emit_optimized_ir(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    src = write(tmp_path / "t.btrc", BARE)
    run_main(monkeypatch, [src, "--emit-optimized-ir"])
    assert '"$format": "btrc-ir-v1"' in capsys.readouterr().out


def test_no_stdlib(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    src = write(tmp_path / "n.btrc", BARE)
    run_main(monkeypatch, [src, "--no-stdlib", "-o", str(tmp_path / "n.c")])
    assert os.path.exists(tmp_path / "n.c")


def test_debug_line_directives(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    src = write(tmp_path / "dbg.btrc", HELLO)
    run_main(monkeypatch, [src, "--debug", "-o", str(tmp_path / "dbg.c")])
    assert os.path.exists(tmp_path / "dbg.c")


def test_no_cache(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    src = write(tmp_path / "nc.btrc", HELLO)
    run_main(monkeypatch, [src, "--no-cache", "-o", str(tmp_path / "nc.c")])
    assert os.path.exists(tmp_path / "nc.c")


def test_profile(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    src = write(tmp_path / "p.btrc", HELLO)
    # --no-cache: profiling needs the full pipeline, and the session-shared
    # disk cache may already hold this source from an earlier test.
    run_main(monkeypatch, [src, "--no-cache", "--profile", "-o", str(tmp_path / "p.c")])
    err = capsys.readouterr().err
    assert "btrc profile" in err
    assert "total" in err


def test_profile_keeps_the_compiled_c_cache(tmp_path, monkeypatch, capsys):
    """Profiling measures the build a user gets, cache included, as btrcc's
    BTRC_TIMING does: a hit is reported and marked `artifact-hit`."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("BTRC_CACHE_DIR", str(tmp_path / "cache"))
    src = write(tmp_path / "profile-cache.btrc", BARE)
    output = str(tmp_path / "profile-cache.c")

    run_main(monkeypatch, [src, "--no-stdlib", "-o", output])
    capsys.readouterr()
    run_main(monkeypatch, [src, "--no-stdlib", "--profile", "-o", output])
    captured = capsys.readouterr()

    assert "(cached)" in captured.out
    assert "btrc profile" in captured.err
    assert re.search(r"^btrcpy timing: .*\bartifact-hit=\d+us", captured.err, re.MULTILINE)


# --------------------------------------------------------------------------
# true end-to-end: source → CLI → C → compile → run
# --------------------------------------------------------------------------


def test_cli_end_to_end_compiles_and_runs(tmp_path, monkeypatch, capsys):
    """The whole pipeline: drive main() to emit C, compile it with a real C
    compiler, run the binary, and assert its computed output — proving the CLI
    produces a correct, runnable program (not just that a .c file is written)."""
    cc = host_c_compiler()
    if cc is None:
        pytest.skip("no C compiler available")
    monkeypatch.chdir(tmp_path)
    prog = (
        "int fib(int n) { if (n < 2) { return n; } return fib(n - 1) + fib(n - 2); }\n"
        'int main() { if (fib(10) != 55) { return 1; } print("E2E_OK"); return 0; }\n'
    )
    src = write(tmp_path / "e2e.btrc", prog)
    out_c = str(tmp_path / "e2e.c")
    run_main(monkeypatch, [src, "-o", out_c])
    assert "Transpiled" in capsys.readouterr().out

    binp = str(tmp_path / "e2e_bin")
    subprocess.run([*cc, "-std=c11", out_c, "-o", binp, "-lm", "-lpthread"], check=True, timeout=C_COMPILE_TIMEOUT)
    result = subprocess.run([binp], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert result.returncode == 0, result.stderr
    assert "E2E_OK" in result.stdout


# --------------------------------------------------------------------------
# error paths
# --------------------------------------------------------------------------


def test_file_not_found(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit):
        run_main(monkeypatch, [str(tmp_path / "nope.btrc")])
    assert "not found" in capsys.readouterr().err


def test_invalid_utf8_input_reports_a_clean_error(tmp_path, monkeypatch, capsys):
    source = tmp_path / "invalid.btrc"
    source.write_bytes(b"int main() { return 0; }\xff")
    with pytest.raises(SystemExit) as stopped:
        run_main(monkeypatch, [str(source)])
    captured = capsys.readouterr()
    assert stopped.value.code == 1
    assert "not valid UTF-8" in captured.err
    assert "Traceback" not in captured.err


def test_lexer_error(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    # An unterminated string is a lexer error.
    src = write(tmp_path / "le.btrc", 'int main() { string s = "unterminated;\n return 0; }\n')
    with pytest.raises(SystemExit):
        run_main(monkeypatch, [src, "--no-cache"])
    assert "error:" in capsys.readouterr().err


def test_parser_error(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    src = write(tmp_path / "pe.btrc", "class { int x; }\n")  # missing class name
    with pytest.raises(SystemExit):
        run_main(monkeypatch, [src, "--no-cache"])
    assert "error:" in capsys.readouterr().err


def test_analyzer_error_with_location(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    src = write(
        tmp_path / "ae.btrc",
        "class Box { private int x; public Box() { self.x = 0; } }\nint main() { Box b = Box(); return b.x; }\n",
    )  # private field access
    with pytest.raises(SystemExit):
        run_main(monkeypatch, [src, "--no-cache"])
    assert "error:" in capsys.readouterr().err


def test_analyzer_error_fallback_format(tmp_path, monkeypatch, capsys):
    """An analyzer error without a ' at line:col' suffix uses the plain branch."""
    monkeypatch.chdir(tmp_path)
    src = write(tmp_path / "af.btrc", BARE)

    real = SemanticAnalyzer.analyze

    def fake(self, program, *, prune_stdlib=False, **kwargs):
        result = real(self, program, prune_stdlib=prune_stdlib, **kwargs)
        result.errors.append("a bare error with no location")
        return result

    monkeypatch.setattr(SemanticAnalyzer, "analyze", fake)
    with pytest.raises(SystemExit):
        run_main(monkeypatch, [src, "--no-cache"])
    assert "a bare error with no location" in capsys.readouterr().err


def test_analyzer_error_bad_location(tmp_path, monkeypatch, capsys):
    """A ' at x:y' suffix with non-integer coords falls through to plain print."""
    monkeypatch.chdir(tmp_path)
    src = write(tmp_path / "ab.btrc", BARE)
    real = SemanticAnalyzer.analyze

    def fake(self, program, *, prune_stdlib=False, **kwargs):
        result = real(self, program, prune_stdlib=prune_stdlib, **kwargs)
        result.errors.append("bad loc at foo:bar")
        return result

    monkeypatch.setattr(SemanticAnalyzer, "analyze", fake)
    with pytest.raises(SystemExit):
        run_main(monkeypatch, [src, "--no-cache"])
    assert "bad loc" in capsys.readouterr().err


def test_analyzer_warning(tmp_path, monkeypatch, capsys):
    """Warnings are printed (with and without location) but do not abort."""
    monkeypatch.chdir(tmp_path)
    src = write(tmp_path / "w.btrc", HELLO)
    real = SemanticAnalyzer.analyze

    def fake(self, program, *, prune_stdlib=False, **kwargs):
        result = real(self, program, prune_stdlib=prune_stdlib, **kwargs)
        result.warnings.append("located warning at 1:1")
        result.warnings.append("plain warning no loc")
        result.warnings.append("bad warning at x:y")
        return result

    monkeypatch.setattr(SemanticAnalyzer, "analyze", fake)
    run_main(monkeypatch, [src, "--no-cache", "-o", str(tmp_path / "w.c")])
    err = capsys.readouterr().err
    assert "warning:" in err
    assert os.path.exists(tmp_path / "w.c")


# --------------------------------------------------------------------------
# _format_error
# --------------------------------------------------------------------------


def test_format_error_normal():
    out = CompilerDiagnostics().format_error(
        "line one\nline two\n",
        "f.btrc",
        "boom",
        2,
        3,
    )
    assert "boom" in out and "f.btrc:2:3" in out and "line two" in out and "^" in out


def test_format_error_out_of_range():
    out = CompilerDiagnostics().format_error(
        "only line\n",
        "f.btrc",
        "boom",
        99,
        1,
    )
    assert out == "error: boom\n --> f.btrc:99:1"
    out2 = CompilerDiagnostics().format_error("x", "f.btrc", "boom", 0, 1)
    assert "--> f.btrc:0:1" in out2


# --------------------------------------------------------------------------
# include / import resolution
# --------------------------------------------------------------------------


def test_resolve_hash_include(tmp_path):
    write(tmp_path / "lib.btrc", "int helper() { return 7; }\n")
    main_src = '#include "lib.btrc"\nint main() { return helper(); }\n'
    p = write(tmp_path / "m.btrc", main_src)
    resolved = RESOLVER.resolve_includes(main_src, p)
    assert "int helper" in resolved


def test_resolve_missing_include(tmp_path, capsys):
    main_src = '#include "ghost.btrc"\nint main() { return 0; }\n'
    p = write(tmp_path / "m.btrc", main_src)
    with pytest.raises(SystemExit):
        RESOLVER.resolve_includes(main_src, p)
    assert "not found" in capsys.readouterr().err


def test_resolve_invalid_utf8_include_reports_resolution_error(tmp_path):
    included = tmp_path / "invalid.btrc"
    included.write_bytes(b"int helper() { return 1; }\xff")
    source = '#include "invalid.btrc"\nint main() { return 0; }\n'
    root = write(tmp_path / "Main.btrc", source)
    with pytest.raises(IncludeResolutionError, match="not valid UTF-8"):
        RESOLVER.resolve_includes(source, root, exit_on_error=False)


def test_resolve_circular_include(tmp_path):
    a = tmp_path / "a.btrc"
    b = tmp_path / "b.btrc"
    a.write_text('#include "b.btrc"\nint a() { return 1; }\n')
    b.write_text('#include "a.btrc"\nint b() { return 2; }\n')
    resolved = RESOLVER.resolve_includes(a.read_text(), str(a))
    assert "int a" in resolved and "int b" in resolved  # no infinite loop


def test_resolve_symlink_cycle_uses_canonical_identity(tmp_path):
    source = '#include "loop/a.btrc"\nint a() { return 1; }\n'
    path = tmp_path / "a.btrc"
    path.write_text(source)
    try:
        (tmp_path / "loop").symlink_to(tmp_path, target_is_directory=True)
    except OSError as error:
        pytest.skip(f"directory symlinks unavailable: {error}")

    resolved = RESOLVER.resolve_includes(source, str(path))
    assert resolved.count("int a()") == 1


def test_import_stdlib_single(tmp_path):
    src = "import Library.Core.Math;\nint main() { return 0; }\n"
    p = write(tmp_path / "m.btrc", src)
    resolved = RESOLVER.resolve_includes(src, p)
    assert "class Math" in resolved or "Math" in resolved


def test_import_stdlib_brace(tmp_path):
    src = "import Library.{Core.Math, Core.Data.JSON};\nint main() { return 0; }\n"
    p = write(tmp_path / "m.btrc", src)
    resolved = RESOLVER.resolve_includes(src, p)
    assert "Math" in resolved and "JSON" in resolved


def test_import_stdlib_glob(tmp_path):
    src = "import Library.*;\nint main() { return 0; }\n"
    p = write(tmp_path / "m.btrc", src)
    resolved = RESOLVER.resolve_includes(src, p)
    assert "class Vector" in resolved


def test_import_stdlib_not_found(tmp_path, capsys):
    src = "import Library.nonexistent_module;\nint main() { return 0; }\n"
    p = write(tmp_path / "m.btrc", src)
    with pytest.raises(SystemExit):
        RESOLVER.resolve_includes(src, p)
    assert "not found" in capsys.readouterr().err


def test_import_relative_file(tmp_path):
    write(tmp_path / "rel.btrc", "int rel() { return 1; }\n")
    src = "import ./rel.btrc;\nint main() { return 0; }\n"
    p = write(tmp_path / "m.btrc", src)
    resolved = RESOLVER.resolve_includes(src, p)
    assert "int rel" in resolved


def test_import_relative_quoted(tmp_path):
    write(tmp_path / "rel.btrc", "int relq() { return 1; }\n")
    src = 'import "./rel.btrc";\nint main() { return 0; }\n'
    p = write(tmp_path / "m.btrc", src)
    resolved = RESOLVER.resolve_includes(src, p)
    assert "int relq" in resolved


def test_import_directory_direct_glob(tmp_path):
    d = tmp_path / "mods"
    d.mkdir()
    write(d / "one.btrc", "int one() { return 1; }\n")
    write(d / "two.btrc", "int two() { return 2; }\n")
    src = "import ./mods/*;\nint main() { return 0; }\n"
    p = write(tmp_path / "m.btrc", src)
    resolved = RESOLVER.resolve_includes(src, p)
    assert "int one" in resolved and "int two" in resolved


def test_import_directory_recursive_glob(tmp_path):
    d = tmp_path / "deep" / "nested"
    d.mkdir(parents=True)
    write(d / "x.btrc", "int deepx() { return 1; }\n")
    src = "import ./deep/**;\nint main() { return 0; }\n"
    p = write(tmp_path / "m.btrc", src)
    resolved = RESOLVER.resolve_includes(src, p)
    assert "int deepx" in resolved


def test_import_directory_not_found(tmp_path, capsys):
    src = "import ./missing_dir/*;\nint main() { return 0; }\n"
    p = write(tmp_path / "m.btrc", src)
    with pytest.raises(SystemExit):
        RESOLVER.resolve_includes(src, p)
    assert "not found" in capsys.readouterr().err


def test_import_plain_directory(tmp_path):
    d = tmp_path / "plain"
    d.mkdir()
    write(d / "a.btrc", "int plaina() { return 1; }\n")
    src = "import ./plain;\nint main() { return 0; }\n"
    p = write(tmp_path / "m.btrc", src)
    resolved = RESOLVER.resolve_includes(src, p)
    assert "int plaina" in resolved


def test_import_c_file(tmp_path):
    write(tmp_path / "native.c", "int native(void) { return 1; }\n")
    src = "import ./native.c;\nint main() { return 0; }\n"
    p = write(tmp_path / "m.btrc", src)
    resolved = RESOLVER.resolve_includes(src, p)
    assert '#include "' in resolved and "native.c" in resolved


def test_repeated_c_import_is_emitted_once_by_canonical_identity(tmp_path):
    native = tmp_path / "native.c"
    write(native, "int native(void) { return 1; }\n")
    try:
        (tmp_path / "native_alias.c").symlink_to(native)
    except OSError as error:
        pytest.skip(f"file symlinks unavailable: {error}")
    source = "import ./native.c;\nimport ./native_alias.c;\nint main() { return native(); }\n"
    root = write(tmp_path / "Main.btrc", source)
    resolved = RESOLVER.resolve_includes(source, root)
    assert resolved.count("#include") == 1


@pytest.mark.parametrize("unsafe", ['bad"name.c', "bad\nname.c", "bad??/name.c"])
def test_c_import_rejects_paths_that_c11_cannot_quote_safely(unsafe):
    with pytest.raises(IncludeResolutionError, match="cannot import C file"):
        RESOLVER.imports.render_c_include(unsafe)


def test_c_import_preserves_spaces_and_backslashes():
    path = r"C:\source tree\native.c"
    assert RESOLVER.imports.render_c_include(path) == f'#include "{path}"'


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------


def _parse_one(src: str):
    """Parse a snippet and return its single top-level declaration."""
    from src.compiler.python.lexer.lexer import Lexer
    from src.compiler.python.parser.parser import Parser

    return Parser(Lexer(src).tokenize()).parse().declarations[0]


def test_quoted_import_strips_quotes():
    # Quote stripping moved from the frontend regex into the parser.
    from src.compiler.python.syntax.ast.generated import QuotedPath

    spec = _parse_one('import "std/Math.btrc";').spec
    assert isinstance(spec, QuotedPath)
    assert spec.path == "std/Math.btrc"


def test_brace_import_expands_into_names():
    # Brace expansion moved from the frontend regex into the parser.
    from src.compiler.python.syntax.ast.generated import LibraryModules

    spec = _parse_one("import Library.{a, b};").spec
    assert isinstance(spec, LibraryModules)
    assert spec.names == ["a", "b"]
    single = _parse_one("import Library.Core.Math;").spec
    assert isinstance(single, LibraryModules)
    assert single.names == ["Core.Math"]


def test_discover_stdlib_files():
    files = STDLIB.discover_files()
    assert files[0] == "Core/Collections/Vector.btrc"  # foundation first
    assert "Core/Text/Strings.btrc" in files


def test_root_stdlib_modules_form_a_closed_prelude():
    # Core/btrc.toml prelude modules import only Core modules, so
    # the relaxed unit and the core archive stay self-contained.
    root = Path(STDLIB.directory())
    prelude = {name for name in STDLIB.relaxed_files()}
    for name in sorted(prelude):
        source = (root / name).read_text(encoding="utf-8")
        for imported in re.findall(r"^import Library\.([A-Za-z0-9_.]+);", source, re.M):
            resolved = STDLIB.resolve_module_path(imported)
            assert resolved is not None, f"{name} imports missing Library.{imported}"
            rel = Path(resolved).relative_to(root).as_posix()
            assert rel.startswith("Core/"), f"{name} imports Library.{imported} ({rel}) outside Core"
        assert not re.search(r"^import \./", source, re.M), f"{name} imports a nested source graph"


def test_native_adapters_live_outside_relaxed_composition():
    # Non-prelude domain facades resolve by name through their package, while
    # relaxed composition includes only Core prelude modules.
    grouped_modules = (
        "System.Concurrency",
        "Net.IPC",
        "UI.Native",
        "Media.Image.SystemImageDecoder",
        "System.FileSystem",
        "Net.HTTP",
    )
    relaxed = STDLIB.relaxed_files()

    for module in grouped_modules:
        resolved = STDLIB.resolve_module_path(module)
        assert resolved is not None
        assert Path(resolved).relative_to(STDLIB.directory()).as_posix() not in relaxed
    assert "Core/Collections/Vector.btrc" in relaxed

    source = STDLIB.source("")
    assert "class BackgroundJobExecutor" not in source
    assert "class UIElement" not in source
    assert "class UIAppSession" not in source
    assert "class SystemImageDecoder" not in source
    assert "SystemImageDecoderProvider" not in source


def test_get_stdlib_source_skips_redefined():
    # User redefining Vector means Vector.btrc is skipped → shorter output.
    full = STDLIB.source("")
    skipped = STDLIB.source("class Vector<T> { public int len; }\n")
    assert len(skipped) < len(full)


def test_get_stdlib_source_skips_redefined_interface():
    skipped = STDLIB.source("interface Iterable<T> { bool hasNext(); }\n")
    assert "interface Iterable" not in skipped


def test_relaxed_native_import_keeps_its_source_identity(tmp_path):
    native = tmp_path / "Native.c"
    native.write_text("int native_value(void) { return 1; }\n")
    (tmp_path / "Stream.btrc").write_text("import ./Native.c;\nextern int native_value();\n")
    repository = StdlibRepository(directory=str(tmp_path))
    first = repository.source_mapped()
    assert f'#include "{native.resolve()}"' in first.source
    before = next(identity for identity in first.input_identities if identity.canonical == str(native.resolve()))
    native.write_text("int native_value(void) { return 200; }\n")
    second = repository.source_mapped()
    after = next(identity for identity in second.input_identities if identity.canonical == str(native.resolve()))
    assert not before.same_version(after.version)


def test_find_stdlib_file_subdir():
    # UI/Native/Native.btrc lives in a nested package; module path resolution finds it.
    path = STDLIB.resolve_module_path("UI.Native")
    assert path is not None and path.endswith("Native.btrc")


def test_cached_stdlib_decls_roundtrip(tmp_path, monkeypatch):
    cache_dir = tmp_path / "cache"
    monkeypatch.setenv("BTRC_CACHE_DIR", str(cache_dir))
    stdlib_src = "class Tiny { public int x; public Tiny(int x) { self.x = x; } }\n"
    first = STDLIB.cached_declarations(stdlib_src)
    assert first  # parsed
    cache_files = list(cache_dir.glob("stdlib-*.ast.json"))
    assert len(cache_files) == 1
    assert json.loads(cache_files[0].read_text())["schema"] == StdlibAstCache.SCHEMA

    def unexpected_parse(_self):
        raise AssertionError("cache hit reparsed the stdlib")

    monkeypatch.setattr(frontend_stdlib_owner.Parser, "parse", unexpected_parse)
    second = STDLIB.cached_declarations(stdlib_src)
    assert second == first


def test_lexer_error_cached_path(tmp_path, monkeypatch, capsys):
    """Lexer error on the default (ast-cache) path hits its own except arm."""
    monkeypatch.chdir(tmp_path)
    src = write(tmp_path / "lec.btrc", 'int main() { string s = "oops;\n return 0; }\n')
    with pytest.raises(SystemExit):
        run_main(monkeypatch, [src])  # default flags → use_ast_cache path
    assert "error:" in capsys.readouterr().err


def test_parser_error_cached_path(tmp_path, monkeypatch, capsys):
    """Parser error on the default (ast-cache) path hits its own except arm."""
    monkeypatch.chdir(tmp_path)
    src = write(tmp_path / "pec.btrc", "class { int x; }\n")
    with pytest.raises(SystemExit):
        run_main(monkeypatch, [src])
    assert "error:" in capsys.readouterr().err


def test_codegen_error_is_reported_without_a_traceback(tmp_path, monkeypatch, capsys):
    src = write(
        tmp_path / "unsupported_directive.btrc",
        "#line 1\nint main() { return 0; }\n",
    )
    with pytest.raises(SystemExit) as stopped:
        run_main(monkeypatch, ["--no-cache", "--no-stdlib", src])
    captured = capsys.readouterr()
    assert stopped.value.code == 1
    assert "unsupported preprocessor directive '#line'" in captured.err
    assert "Traceback" not in captured.err


def test_cached_stdlib_decls_write_failure(tmp_path, monkeypatch):
    """A failed atomic cache write is swallowed; declarations still return."""
    monkeypatch.setenv("BTRC_CACHE_DIR", str(tmp_path / "cache"))

    def boom(*a, **k):
        raise OSError("disk full")

    ast_cache = StdlibAstCache()
    monkeypatch.setattr(ast_cache, "_write_json", boom)
    repository = StdlibRepository(ast_cache=ast_cache)
    decls = repository.cached_declarations("class TinyW { public int x; public TinyW(int x) { self.x = x; } }\n")
    assert decls


def test_cached_stdlib_decls_unavailable_cache_still_parses():
    class UnavailableDirectory:
        def resolve(self, _input_path=None):
            raise PermissionError("read-only cache root")

    repository = StdlibRepository(cache_directory=UnavailableDirectory())
    decls = repository.cached_declarations("class Cacheless { public int x; public Cacheless() { self.x = 1; } }\n")
    assert decls


def test_disk_cache_write_failure_does_not_fail_compilation(tmp_path, monkeypatch):
    source = write(tmp_path / "cacheless.btrc", "int main() { return 0; }\n")
    output = tmp_path / "cacheless.c"

    class UnavailableCache:
        def load_artifacts(self, *_args, **_kwargs):
            return None

        def store_artifacts(self, *_args, **_kwargs):
            raise PermissionError("read-only cache root")

    CompilerCommand(Compiler(cache=UnavailableCache())).run(["--no-stdlib", source, "-o", str(output)])
    assert "int main(void)" in output.read_text()


def test_discover_stdlib_files_missing_dir():
    unavailable = StdlibRepository(directory="/no/such/stdlib/dir")
    assert unavailable.discover_files() == []


def test_get_stdlib_source_missing_listed_file(monkeypatch):
    monkeypatch.setattr(STDLIB, "relaxed_files", lambda: ["does_not_exist.btrc"])
    assert STDLIB.source("") == ""  # listed-but-absent file skipped


def test_resolve_include_via_stdlib(tmp_path):
    # No local Math.btrc → #include resolves to the stdlib copy (line 186).
    src = '#include "Core/Math/Math.btrc"\nint main() { return 0; }\n'
    p = write(tmp_path / "ms.btrc", src)
    resolved = RESOLVER.resolve_includes(src, p)
    assert "Math" in resolved


def test_import_relative_ghost(tmp_path, capsys):
    src = "import ./ghost_file.btrc;\nint main() { return 0; }\n"
    p = write(tmp_path / "g.btrc", src)
    with pytest.raises(SystemExit):
        RESOLVER.resolve_includes(src, p)
    assert "not found" in capsys.readouterr().err


def test_cached_stdlib_decls_corrupt_cache(tmp_path, monkeypatch):
    # Pin the cache dir so corrupt JSON is planted at the current cache path.
    cache_dir = tmp_path / ".btrc-cache"
    cache_dir.mkdir()
    monkeypatch.setenv("BTRC_CACHE_DIR", str(cache_dir))
    stdlib_src = "class Tiny2 { public int x; public Tiny2(int x) { self.x = x; } }\n"
    path = STDLIB.ast_cache.path(
        str(cache_dir),
        STDLIB.ast_version,
        stdlib_src,
    )
    with open(path, "wb") as cache_file:
        cache_file.write(b"not valid JSON")
    decls = STDLIB.cached_declarations(stdlib_src)  # must reparse, not crash
    assert decls
    with open(path, encoding="utf-8") as cache_file:
        assert json.load(cache_file)["schema"] == StdlibAstCache.SCHEMA


def test_cached_stdlib_decls_never_executes_legacy_pickle(tmp_path, monkeypatch):
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    marker = tmp_path / "pickle-executed"

    class Exploit:
        def __reduce__(self):
            return os.mkdir, (str(marker),)

    legacy = cache_dir / "stdlib-malicious.ast"
    with open(legacy, "wb") as cache_file:
        pickle.dump(Exploit(), cache_file)
    monkeypatch.setenv("BTRC_CACHE_DIR", str(cache_dir))

    decls = STDLIB.cached_declarations("class Safe { public int x; public Safe() { self.x = 0; } }\n")

    assert decls and not marker.exists()
    assert not legacy.exists()
    assert list(cache_dir.glob("stdlib-*.ast.json"))


@pytest.mark.parametrize("debug", [False, True])
@pytest.mark.parametrize("relaxed", [False, True])
def test_cached_warning_preserves_imported_location_and_text(tmp_path, monkeypatch, capsys, debug, relaxed):
    from src.compiler.python.analyzer.program import Diag

    dependency = tmp_path / "Boxes.btrc"
    dependency.write_text("class Box { public int value = 7; }\nint readBox(Box box) { return box.value; }\n")
    source = tmp_path / "Main.btrc"
    source.write_text("import ./Boxes.btrc;\nint main() { return readBox(Box()) == 7 ? 0 : 1; }\n")
    output = tmp_path / "Main.c"
    monkeypatch.setenv("BTRC_CACHE_DIR", str(tmp_path / "cache"))
    real = SemanticAnalyzer.analyze

    def fake(self, program, *, prune_stdlib=False, **kwargs):
        result = real(self, program, prune_stdlib=prune_stdlib, **kwargs)
        decl = next((d for d in program.declarations if getattr(d, "name", None) == "readBox"), None)
        if decl is not None:
            line = getattr(decl, "line", 2)
            col = getattr(decl, "col", 1)
            src_file = getattr(decl, "source_file", None)
            result.warnings.append(f"imported warning at {line}:{col}")
            result.diags.append(Diag("imported warning", line, col, "warning", src_file))
        return result

    monkeypatch.setattr(SemanticAnalyzer, "analyze", fake)
    flags = [
        str(source),
        "--relaxed-imports" if relaxed else "--no-stdlib",
        "-o",
        str(output),
        *(["--debug"] if debug else []),
    ]
    run_main(monkeypatch, flags)
    cold = capsys.readouterr()
    assert "(cached)" not in cold.out
    assert "warning:" in cold.err and str(dependency) in cold.err
    assert "readBox" in cold.err
    first = output.read_bytes()
    output.unlink()
    run_main(monkeypatch, flags)
    warm = capsys.readouterr()
    assert "(cached)" in warm.out
    assert warm.err == cold.err
    assert output.read_bytes() == first


# --------------------------------------------------------------------------
# expression nesting depth: a clean diagnostic, never a RecursionError
# --------------------------------------------------------------------------

REPO = Path(__file__).resolve().parents[3]


def _compile(tmp_path, source):
    src = tmp_path / "t.btrc"
    src.write_text(source)
    return subprocess.run(
        [sys.executable, "-m", "src.compiler.python.main", str(src), "-o", str(tmp_path / "t.c")],
        cwd=REPO,
        capture_output=True,
        text=True,
        env={"BTRC_CACHE_DIR": str(tmp_path / "cache"), "PATH": "/usr/bin:/bin"},
        timeout=TRANSPILE_TIMEOUT,
    )


def test_moderate_nesting_compiles(tmp_path):
    # ~58 parens used to overflow the parser's recursion; now within budget.
    src = "int main() { int x = " + "(" * 58 + "1" + ")" * 58 + "; return 0; }\n"
    r = _compile(tmp_path, src)
    assert r.returncode == 0, r.stderr


def test_pathological_nesting_is_clean_error(tmp_path):
    # Absurd nesting still exceeds the lifted limit, but must be a clean
    # diagnostic with no Python traceback.
    src = "int f(int value) { return value; } int main() { return " + "f(" * 8000 + "1" + ")" * 8000 + "; }\n"
    r = _compile(tmp_path, src)
    assert r.returncode != 0
    assert "Traceback" not in r.stderr
    assert "RecursionError" not in r.stderr
    assert "nested too deeply" in r.stderr
