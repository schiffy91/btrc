"""Comments anywhere at top level in runtime helper text keep module units building.

Both compilers split runtime helper C into top-level units to give the
module-unit runtime external linkage and declare it everywhere else. The
split once read a multi-line comment's second line as a declaration and
counted braces inside comments and literals, so a comment in a helper section
broke module-unit builds and the bootstrap. These tests put block and line
comments, with braces, semicolons and section-marker text, around and inside
every kind of top-level unit, and check that both compilers split the text
the same way and that the split builds and runs.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from src.compiler.python.backend.runtime_state import RuntimeUnitState
from src.compiler.python.runtime import generated
from tests.harness.toolchains import HOST_C_COMPILERS

FIXTURES = Path(__file__).resolve().parent / "fixtures"

COMMENTED_RUNTIME = r"""/* A leading block comment with { an unbalanced brace, a ; and
 * a line that reads like code: static int decoy = 1;
 * and marker text: btrc-runtime-helper:end __btrc_decoy */
// A line comment with } and ; and "a quote
#include <stdio.h>
#define SPLIT_TWICE(x) \
    ((x) * 2) /* a { comment inside a continued macro */
#define SPLIT_LIMIT 3 /* a trailing comment that { spans
   two lines and names btrc-runtime-helper:begin __btrc_decoy */
/* between */ typedef struct split_pair { /* { */
    int left; // }
    int right;
} split_pair; /* after the type } */
typedef enum { SPLIT_ONE = 1, /* } */ SPLIT_TWO = 2 } split_kind;
static int split_counter = SPLIT_LIMIT; // the state }
static const char* split_text = "{ /* not a comment */ // nor this ;";
static char split_brace = '}';
static split_pair split_origin = { /* = */ 1, 2 };
/* before a function */ static inline int split_add(int a, /* { */ int b) // }
{
    /* an inner { comment */
    return a + b; // }
}
static int split_bump(void) {
    split_counter += 1; /* { */
    return split_counter;
} /* a trailing comment after a body {
   still open on the next line */
static int split_tail = 4; /* open
   trailing comment */
// a final comment {
"""

CONSUMER = r"""
int split_other(void);
int main(void) {
    split_pair pair = split_origin;
    split_kind kind = SPLIT_TWO;
    if (split_add(2, 3) != 5) { return 1; }
    if (split_bump() != SPLIT_LIMIT + 1) { return 2; }
    if (split_text[0] != '{' || split_brace != '}') { return 3; }
    if (pair.left + pair.right != 3) { return 4; }
    if (SPLIT_TWICE(split_tail) != 8) { return 5; }
    if (kind != 2 || split_other() != 2) { return 6; }
    printf("ok\n");
    return 0;
}
"""

OTHER = "\nint split_other(void) { return split_add(1, 1); }\n"

INJECTED_BETWEEN = "/* injected { ;\n * btrc-runtime-helper:end __btrc_injected } */\n// injected } ;\n"


def _report(source: str) -> str:
    report = ["== units"]
    for unit in RuntimeUnitState.split_toplevel_units(source):
        report += [unit, "--"]
    report += ["== linkage define", RuntimeUnitState.runtime_linkage(source, True)]
    report += ["== linkage declare", RuntimeUnitState.runtime_linkage(source, False)]
    report += ["== state primary", RuntimeUnitState.unit_state(source, True)]
    report += ["== state other", RuntimeUnitState.unit_state(source, False)]
    return "\n".join(report) + "\n"


def _helper_sources() -> list[str]:
    sources = []
    for value in vars(generated).values():
        if isinstance(value, (tuple, list)):
            sources += [row.c_source for row in value if hasattr(row, "c_source")]
    return sources


def _with_comments(source: str) -> str:
    """``source`` with comments before, between and after its top-level units."""

    pieces = [INJECTED_BETWEEN]
    for unit in RuntimeUnitState.split_toplevel_units(source):
        lead = "/* lead { */ " if not unit.startswith((" ", "\t")) else ""
        terminated = unit.rstrip().endswith((";", "}"))
        tail = " // tail { ;" if terminated and not unit.lstrip().startswith("#") else ""
        pieces += [lead + unit + tail + "\n", INJECTED_BETWEEN]
    return "".join(pieces)


def test_comments_around_every_real_helper_unit_change_nothing() -> None:
    sources = _helper_sources()
    assert len(sources) > 500
    for source in sources:
        commented = _with_comments(source)
        assert RuntimeUnitState.split_toplevel_units(commented) == RuntimeUnitState.split_toplevel_units(source)
        for define in (True, False):
            assert RuntimeUnitState.runtime_linkage(commented, define) == RuntimeUnitState.runtime_linkage(
                source, define
            )


def test_commented_runtime_splits_identically_in_both_compilers(selfhost_driver, tmp_path: Path) -> None:
    driver = selfhost_driver(FIXTURES / "RuntimeSplitDriver.btrc", compile_flags=("-pedantic-errors",))
    runtime = "\n".join(_with_comments(source) for source in _helper_sources())
    for name, source in (("synthetic.c", COMMENTED_RUNTIME), ("catalog.c", runtime)):
        path = tmp_path / name
        path.write_text(source)
        completed = subprocess.run([str(driver), str(path)], check=False, capture_output=True, text=True, timeout=120)
        assert completed.returncode == 0, completed.stderr
        assert completed.stdout == _report(source), name


def test_commented_runtime_builds_as_module_units(tmp_path: Path) -> None:
    units = RuntimeUnitState.split_toplevel_units(COMMENTED_RUNTIME)
    assert len(units) == 12
    assert not any(unit.lstrip().startswith(("/*", "//", "*")) for unit in units)
    declare = RuntimeUnitState.runtime_linkage(COMMENTED_RUNTIME, False)
    # A comment in a prototype's signature becomes spaces, so its `//` cannot hide the `;`.
    assert "int split_add(int a,         int b);\n" in declare
    assert "extern int split_tail;" in declare
    if not HOST_C_COMPILERS:
        pytest.skip("needs a C compiler")
    (tmp_path / "runtime.c").write_text(RuntimeUnitState.runtime_linkage(COMMENTED_RUNTIME, True) + "\n")
    (tmp_path / "main.c").write_text(declare + "\n" + CONSUMER)
    (tmp_path / "other.c").write_text(declare + "\n" + OTHER)
    for compiler in HOST_C_COMPILERS:
        executable = tmp_path / f"split-{Path(compiler).name}"
        built = subprocess.run(
            [
                compiler,
                "-std=c11",
                "-pedantic-errors",
                "-Wall",
                "-Wextra",
                "-Werror",
                *(str(tmp_path / name) for name in ("runtime.c", "main.c", "other.c")),
                "-o",
                str(executable),
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=90,
        )
        assert built.returncode == 0, built.stderr
        ran = subprocess.run([str(executable)], check=False, capture_output=True, text=True, timeout=30)
        assert (ran.returncode, ran.stdout) == (0, "ok\n")
