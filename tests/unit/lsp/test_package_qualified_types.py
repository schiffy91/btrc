"""The editor applies the compiler's package-qualified type names.

Two packages declare the same type names; the language server must bind each
reference the way the compilers do, report an ambiguous name, accept a
written qualified name, and never rename the declarations it caches.
"""

from __future__ import annotations

from tests.unit.btrc.test_package_qualified_types import _packages
from tests.unit.lsp.lsphelp import WORKSPACE, compute_diagnostics


def _messages(path) -> list[str]:
    return [diagnostic.message for diagnostic in compute_diagnostics(path.as_uri(), path.read_text()).diagnostics]


def test_each_file_gets_the_type_it_imports(tmp_path) -> None:
    program = _packages(tmp_path) / "Main.btrc"
    program.write_text(
        "import audio.Mixer;\nimport video.Compositor;\n"
        'int main() { print(f"{Mixer().run()} | {Compositor().run()}"); return 0; }\n'
    )

    assert _messages(program) == []


def test_an_ambiguous_name_is_reported_where_it_is_written(tmp_path) -> None:
    program = _packages(tmp_path) / "Main.btrc"
    program.write_text(
        "import audio.Scheduler;\nimport video.Scheduler;\nint main() { Clock clock = Clock(1); return 0; }\n"
    )

    # The analyzer still runs on the program as written, so errors that follow
    # from the unresolved name may come after it.
    assert _messages(program)[0] == (
        "'Clock' is ambiguous here: package 'audio' and package 'video' each declare it "
        "and this file can use both; write the qualified name, such as 'audio__Clock'"
    )


def test_qualified_names_resolve_and_cached_declarations_keep_their_names(tmp_path) -> None:
    source = _packages(tmp_path)
    program = source / "Main.btrc"
    program.write_text(
        "import audio.Scheduler;\nimport video.Scheduler;\nimport Library.Core.Text.Glob;\n"
        "int main() {\n"
        "\taudio__Clock first = audio__Clock(1);\n"
        "\tvideo__Clock second = video__Clock();\n"
        '\tVector<video__Scheduler> all = [video__Scheduler("x")];\n'
        '\tprint(f"{first.now()} {second.label()} {all.length} {Library__Glob.matches("*.c", "a.c")}");\n'
        "\treturn 0;\n}\n"
    )

    assert _messages(program) == []
    # A second analysis starts from the same cached units: renaming them in
    # place would leave the next one with declarations it cannot match.
    assert _messages(program) == []
    scheduler = WORKSPACE.get_file_unit(str(tmp_path / "audio" / "src" / "Scheduler.btrc"))
    assert sorted(declaration.name for declaration in scheduler.decls) == ["Clock", "IClock", "Scheduler", "Tick"]
