"""btrcdoc, the documentation generator under src/devex/docgen.

The tool is btrc source, so the suite builds it the way ``make docs`` does,
through the reference compiler, and drives the binary: each owner's unit suite
(fixtures/OwnersDriver.btrc), the wiki of a fixture package against its golden
tree, one failing case per ``check`` rule, the doctests through the reference
compiler, and the committed LSP catalog strings against the stdlib's comments.
The rules are docs/design/doc-comments.md.
"""

from __future__ import annotations

import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from tests.harness.c_toolchains import host_c_compiler

REPO = Path(__file__).resolve().parents[3]
FIXTURES = Path(__file__).with_name("fixtures")
SITE = FIXTURES / "site"
GOLDEN = FIXTURES / "site-expected"
STDLIB = REPO / "src/stdlib"
TARGETS = REPO / "src/language/targets.toml"
CATALOG = REPO / "src/devex/lsp/catalog/docs.toml"

pytestmark = [
    pytest.mark.skipif(sys.platform == "win32", reason="btrcdoc's doctest and file layout tests are POSIX-shaped"),
    pytest.mark.skipif(host_c_compiler() is None, reason="needs a C compiler"),
]

MANIFEST = 'manifest-version = 1\n\n[package]\nname = "sample"\nexports = ["Sample"]\n'


@pytest.fixture(scope="module")
def btrcdoc(reference_driver) -> Path:
    return reference_driver(REPO / "src/devex/docgen/BtrcdocMain.btrc")


def _run(binary: Path, *arguments: object, timeout: int = 600) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(binary), *map(str, arguments)], cwd=REPO, capture_output=True, text=True, timeout=timeout
    )


def _package(root: Path, source: str, *, manifest: str = MANIFEST, package_doc: str = "") -> Path:
    directory = root / "Area" / "Sample"
    directory.mkdir(parents=True)
    (directory / "btrc.toml").write_text(manifest, encoding="utf-8")
    (directory / "Sample.btrc").write_text(source, encoding="utf-8")
    if package_doc:
        (directory / "Package.btrc").write_text(package_doc, encoding="utf-8")
    return root


def _tree(root: Path) -> dict[str, bytes]:
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in sorted(root.rglob("*")) if path.is_file()}


def test_each_owner_passes_its_unit_suite(reference_driver) -> None:
    result = _run(reference_driver(FIXTURES / "OwnersDriver.btrc"))

    assert result.returncode == 0, result.stdout + result.stderr
    assert "PASS: btrcdoc_owners (7 cases)" in result.stdout


def test_the_self_hosted_compiler_builds_btrcdoc(selfhost_driver, tmp_path: Path) -> None:
    binary = selfhost_driver(REPO / "src/devex/docgen/BtrcdocMain.btrc")

    result = _run(binary, "build", "--out", tmp_path / "site", "--base", SITE, "--title", "Sample reference", SITE)

    assert result.returncode == 0, result.stderr
    assert _tree(tmp_path / "site") == _tree(GOLDEN)


def test_the_fixture_packages_render_the_golden_site(btrcdoc: Path, tmp_path: Path) -> None:
    result = _run(btrcdoc, "build", "--out", tmp_path / "site", "--base", SITE, "--title", "Sample reference", SITE)

    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines()[-1] == "coverage: 19/19 exported symbols documented (100.0%)"
    rendered = _tree(tmp_path / "site")
    golden = _tree(GOLDEN)
    assert sorted(rendered) == sorted(golden)
    for name in golden:
        assert rendered[name] == golden[name], name


def test_a_site_is_the_same_bytes_wherever_and_whenever_it_is_built(btrcdoc: Path, tmp_path: Path) -> None:
    copy = tmp_path / "elsewhere"
    subprocess.run(["cp", "-R", str(SITE), str(copy)], check=True)
    _run(btrcdoc, "build", "--out", tmp_path / "first", "--base", SITE, SITE)
    _run(btrcdoc, "build", "--out", tmp_path / "second", "--base", copy, copy)

    assert _tree(tmp_path / "first") == _tree(tmp_path / "second")


def test_the_golden_site_loads_nothing_from_the_network() -> None:
    for name, content in _tree(GOLDEN).items():
        text = content.decode("utf-8")
        assert "http://" not in text and "https://" not in text and "//cdn" not in text, name
        if name.endswith(".html"):
            assert 'src="' not in text.replace('src="assets/', "").replace('src="../../assets/', ""), name


def test_package_and_matrix_pages_carry_badges_and_exact_annotation_text() -> None:
    package = (GOLDEN / "Shapes/Kit/index.html").read_text(encoding="utf-8")
    matrix = (GOLDEN / "platforms.html").read_text(encoding="utf-8")

    assert '<span class="badge partial" title="Linux: partial">Linux</span>' in package
    assert '<span class="badge unsupported" title="Web: unsupported">Web</span>' in package
    assert '<span class="badge backend" title="macOS, iOS">Metal <small>macOS, iOS</small></span>' in package
    assert '<span class="badge backend" title="Linux">Vulkan <small>Linux</small></span>' in package
    assert "<td><code>Apple.CanvasProvider</code></td>" in package and '<td class="none">none</td>' in package
    assert '<tr class="domain"><th>Shapes</th><td class="cell partial" title="Linux: partial">partial</td>' in matrix
    assert (
        "<strong>unsupported</strong> No provider yet: the Direct3D surface is not written. "
        "Draw into an image and present it yourself.</li>"
    ) in matrix
    assert "<code>STROKE_DASHED</code> is drawn solid: the shared Metal pipeline on iOS has no dash pattern." in matrix


def test_the_compiler_wiki_documents_every_file_and_private_member(btrcdoc: Path, tmp_path: Path) -> None:
    result = _run(btrcdoc, "build", "--out", tmp_path / "site", "--kind", "compiler", "--base", SITE, SITE)

    assert result.returncode == 0, result.stderr
    names = set(_tree(tmp_path / "site"))
    assert {"Shapes/Kit/Apple.CanvasProvider.html", "Shapes/Kit/Linux.CanvasProvider.html"} <= names
    kit = (tmp_path / "site/Shapes/Kit/Kit.html").read_text(encoding="utf-8")
    assert 'id="Circle.reset"' in kit and "import Library" not in kit
    assert "<title>Kit · btrc compiler reference</title>" in kit


def test_the_fixture_packages_pass_every_rule(btrcdoc: Path) -> None:
    # The fixture's examples call the fixture's own functions, which no
    # program outside the fixture can import, so they are not run here.
    result = _run(btrcdoc, "check", "--no-doctests", "--base", SITE, SITE)

    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        "coverage: 19/19 exported symbols documented (100.0%)",
        "btrcdoc: no problems",
    ]


PROVIDERS = (
    MANIFEST + '\n[[package.providers]]\nmodule = "Sample"\nimplementation = "Linux.Provider"\nos = ["linux"]\n'
    '\n[[package.providers]]\nmodule = "Sample"\nimplementation = "Apple.Provider"\nos = ["macos", "ios"]\n'
)
EXPLAINED = (
    "//! Sample.\n//!\n//! @platform windows unsupported Not written.\n"
    "//! @platform android unsupported Not written.\n//! @platform web unsupported No surface.\n\n"
)

# One failing case per rule: (rule, manifest, source, the problem line).
FAILURES = {
    "broken-see": (
        MANIFEST,
        "//! Sample.\n\n/// One.\n///\n/// @see Nowhere\nint one() { return 1; }\n",
        "Sample.btrc:5: [broken-see] @see Nowhere names nothing in the packages given",
    ),
    "unknown-param": (
        MANIFEST,
        "//! Sample.\n\n/// One.\n///\n/// @param amount how many\nint one(int count) { return count; }\n",
        "Sample.btrc:5: [unknown-param] @param amount names no parameter of one",
    ),
    "undocumented": (
        MANIFEST,
        "//! Sample.\n\n/// A box.\nclass Box {\n\tpublic int size() { return 0; }\n\tprivate int hidden;\n}\n",
        "Sample.btrc:5: [undocumented] method Box.size has no doc comment",
    ),
    "unexplained-platform-reason": (
        MANIFEST,
        "//! Sample.\n\n/// One.\n///\n/// @platform windows partial\nint one() { return 1; }\n",
        "Sample.btrc:5: [unexplained-platform] @platform windows partial needs a reason: "
        "say what is limited and what to do instead",
    ),
    "unexplained-platform-provider": (
        PROVIDERS,
        "//! Sample.\n//!\n//! @platform android unsupported Not written.\n"
        "//! @platform web unsupported No surface.\n\n/// One.\nint one() { return 1; }\n",
        "Sample.btrc:1: [unexplained-platform] module Sample has no provider for windows in btrc.toml "
        "and no '@platform windows unsupported' explanation",
    ),
    "platform-drift-no-provider": (
        PROVIDERS,
        EXPLAINED.replace("windows unsupported Not written.", "windows partial Mostly works.")
        + "/// One.\nint one() { return 1; }\n",
        "Sample.btrc:1: [platform-drift] module Sample is annotated partial on windows, "
        "but btrc.toml declares no provider for it",
    ),
    "platform-drift-provider": (
        PROVIDERS,
        EXPLAINED + "//! @platform linux unsupported Never.\n\n/// One.\nint one() { return 1; }\n",
        "Sample.btrc:1: [platform-drift] module Sample is annotated unsupported on linux, "
        "but btrc.toml selects Linux.Provider for it",
    ),
    "platform-drift-enclosing": (
        PROVIDERS,
        EXPLAINED + "/// One.\n///\n/// @platform windows full\nint one() { return 1; }\n",
        "Sample.btrc:9: [platform-drift] one is annotated full on windows, "
        "but its enclosing scope is unsupported there",
    ),
    "doc-syntax": (
        MANIFEST,
        "//! Sample.\n\n/// One.\n///\n/// @return the value\nint one() { return 1; }\n",
        "Sample.btrc:5: [doc-syntax] unknown tag '@return'",
    ),
    "doc-syntax-misplaced": (
        MANIFEST,
        "//! Sample.\n\n/// Nothing.\n///\n/// @returns nothing at all\nvoid nothing() {}\n",
        "Sample.btrc:5: [doc-syntax] @returns documents nothing, which returns no value",
    ),
    "unattached-doc": (
        MANIFEST,
        "//! Sample.\n\n/// One.\nint one() {\n\t/// Stray.\n\treturn 1;\n}\n",
        "Sample.btrc:5: [unattached-doc] this doc comment documents nothing: no declaration starts after it",
    ),
}


@pytest.mark.parametrize("rule", sorted(FAILURES))
def test_check_fails_on_each_rule(btrcdoc: Path, tmp_path: Path, rule: str) -> None:
    manifest, source, problem = FAILURES[rule]
    root = _package(tmp_path / "root", source, manifest=manifest)

    result = _run(btrcdoc, "check", "--no-doctests", "--base", root, root)

    assert result.returncode == 1
    problems = result.stderr.splitlines()
    assert problems == [f"{root}/Area/Sample/{problem}"]
    assert result.stdout.splitlines()[-1] == "btrcdoc: 1 problems"
    assert result.stdout.splitlines()[0].startswith("coverage: ")


def test_a_platform_without_a_compilation_target_is_unsupported_and_cannot_be_claimed(
    btrcdoc: Path, tmp_path: Path
) -> None:
    root = _package(
        tmp_path / "root",
        "//! Sample.\n\n/// One.\n///\n/// @platform web partial Mostly.\nint one() { return 1; }\n",
    )

    result = _run(btrcdoc, "check", "--no-doctests", "--base", root, "--targets", TARGETS, root)

    assert result.returncode == 1
    assert result.stderr.splitlines() == [
        f"{root}/Area/Sample/Sample.btrc:5: [platform-drift] one is annotated partial on web, "
        "but btrc has no web compilation target"
    ]


def test_coverage_counts_exported_symbols_and_prints_the_figure(btrcdoc: Path, tmp_path: Path) -> None:
    source = (
        "//! Sample.\n\n/// A box.\nclass Box {\n\t/// Its size.\n\tpublic int size() { return 0; }\n"
        "\tpublic int bare;\n\tprivate int hidden;\n\tpublic void __del__() {}\n}\n\n"
        "enum Kind { KIND_ONE, KIND_TWO };\n"
    )
    root = _package(tmp_path / "root", source)

    result = _run(btrcdoc, "check", "--no-doctests", "--base", root, root)

    assert result.returncode == 1
    assert result.stdout.splitlines()[0] == "coverage: 2/4 exported symbols documented (50.0%)"
    assert [line.split("] ")[1] for line in result.stderr.splitlines()] == [
        "field Box.bare has no doc comment",
        "enum Kind has no doc comment",
    ]


def _tool(directory: Path, name: str, module: str) -> Path:
    script = directory / name
    command = f"PYTHONPATH={shlex.quote(str(REPO))} exec {shlex.quote(sys.executable)} -P -m {module}"
    script.write_text(f'#!/bin/sh\n{command} "$@"\n', encoding="utf-8")
    script.chmod(0o755)
    return script


@pytest.fixture
def reference_tools(tmp_path: Path) -> tuple[Path, Path]:
    """The reference compiler and the link-plan builder as the two executables doctests spawn."""

    tools = tmp_path / "tools"
    tools.mkdir()
    return (
        _tool(tools, "btrcpy", "src.compiler.python.main"),
        _tool(tools, "btrc-native-plan", "src.runtime.link_plan.native_plan"),
    )


def test_doctests_compile_and_run_through_the_compiler_they_are_given(
    btrcdoc: Path, tmp_path: Path, reference_tools: tuple[Path, Path]
) -> None:
    compiler, native_plan = reference_tools
    source = (
        "//! Sample.\n//!\n//! @example\n//!     import Library.Core.Text.Strings;\n//!\n"
        '//!     if (Strings.fromInt(42) != "42") { return 1; }\n\n'
        "/// Passes without running.\n///\n/// @example\n/// ```btrc no-run\n"
        "/// int main() { return 7; }\n/// ```\nint first() { return 1; }\n\n"
        "/// Fails when run.\n///\n/// @example\n///     return 3;\nint second() { return 2; }\n\n"
        "/// Does not compile.\n///\n/// @example\n///     int value = ;\nint third() { return 3; }\n"
    )
    root = _package(tmp_path / "root", source)

    result = _run(btrcdoc, "check", "--base", root, "--compiler", compiler, "--native-plan", native_plan, root)

    assert result.returncode == 1
    problems = result.stderr.splitlines()
    assert len(problems) == 2
    assert problems[0].startswith(
        f"{root}/Area/Sample/Sample.btrc:18: [doctest-failed] the example of second exits with status 3"
    )
    assert problems[1].startswith(
        f"{root}/Area/Sample/Sample.btrc:24: [doctest-failed] the example of third does not compile: "
    )
    assert "doctests: 2/4 passed" in result.stdout.splitlines()


def test_the_documented_stdlib_package_passes_every_rule_with_its_doctests(
    btrcdoc: Path, reference_tools: tuple[Path, Path]
) -> None:
    compiler, native_plan = reference_tools

    result = _run(
        btrcdoc,
        *("check", "--base", STDLIB, "--targets", TARGETS),
        *("--compiler", compiler, "--native-plan", native_plan),
        STDLIB / "System/Platform",
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        "coverage: 26/26 exported symbols documented (100.0%)",
        "doctests: 2/2 passed",
        "btrcdoc: no problems",
    ]


def test_the_committed_catalog_strings_are_what_the_stdlib_comments_say(btrcdoc: Path, tmp_path: Path) -> None:
    emitted = tmp_path / "docs.toml"

    result = _run(btrcdoc, "catalog", "--out", emitted, "--base", STDLIB, "--targets", TARGETS, STDLIB)

    assert result.returncode == 0, result.stderr
    assert emitted.read_text(encoding="utf-8") == CATALOG.read_text(encoding="utf-8")


def test_check_reports_a_stale_catalog(btrcdoc: Path, tmp_path: Path) -> None:
    root = _package(
        tmp_path / "root", "//! Sample.\n\n/// A box.\nclass Box {\n\t/// Its size.\n\tpublic int size;\n}\n"
    )
    stale = tmp_path / "docs.toml"
    stale.write_text("schema-version = 1\n", encoding="utf-8")

    result = _run(btrcdoc, "check", "--no-doctests", "--base", root, "--catalog", stale, root)

    assert result.returncode == 1
    assert result.stderr.splitlines() == [
        f"{stale}:1: [catalog-drift] the catalog strings are stale: "
        "run 'btrcdoc catalog' and regenerate the LSP catalog"
    ]
    _run(btrcdoc, "catalog", "--out", stale, "--base", root, root)
    assert 'type = "Box"\nname = "size"\ndoc = "Its size."\n' in stale.read_text(encoding="utf-8")
    assert _run(btrcdoc, "check", "--no-doctests", "--base", root, "--catalog", stale, root).returncode == 0


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ((), "btrcdoc: expected a command: build, check or catalog"),
        (("check", "--kind", "editor", "."), "btrcdoc: --kind is 'user' or 'compiler'"),
        (("check", "--targets", "no-such-file.toml", "."), "btrcdoc: cannot read the target table no-such-file.toml"),
    ],
)
def test_a_command_line_btrcdoc_cannot_run_is_a_usage_error(btrcdoc: Path, arguments: tuple, message: str) -> None:
    result = _run(btrcdoc, *arguments)

    assert result.returncode == 2
    assert result.stderr.splitlines() == [message]
