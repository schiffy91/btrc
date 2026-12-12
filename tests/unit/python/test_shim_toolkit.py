"""The shim toolkit seam: ShimToolkit.h's lists, the linked-in toolkits behind them, and the dispatcher.

docs/design/native-and-themed-ui.md, section 8. The lists must name every function of the shim headers
that a toolkit implements, the rename header must rename exactly those, every source of a linked-in
toolkit must include it first, and the dispatcher must load, check and choose toolkits as its
contract says.
"""

import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from tests.harness.toolchains import C_COMPILE_TIMEOUT, TOOL_TIMEOUT

ROOT = Path(__file__).resolve().parents[3]
NATIVE = ROOT / "src/stdlib/UI/Native"
SHIM = NATIVE / "Shim"
FIXTURES = ROOT / "tests/native/gui/toolkit"

# Each family's list and the headers whose functions it carries.
FAMILIES = {
    "CORE": ("Shim.h", "Menu.h"),
    "CONTROLS": ("ShimControls.h",),
    "SURFACE": ("ShimSurface.h",),
    "CANVAS": ("Canvas2D.h",),
    "MATERIAL": ("Material.h",),
    "SHARED_FRAME": ("SharedFrame.h",),
    "ACCESSIBILITY": ("ShimAccessibility.h",),
    "EXTERNAL": ("ShimExternal.h",),
    "PORTAL": ("ShimPortal.h",),
}
OPTIONAL = ("CANVAS", "MATERIAL", "SHARED_FRAME", "ACCESSIBILITY", "EXTERNAL", "PORTAL")
# Shim/Menu.c builds menus the same way for every toolkit.
GENERIC = {"btrcShimMenuCreate", "btrcShimMenuAdd", "btrcShimMenuDestroy"}
# ShimAccessibility.h's helpers, which no toolkit table carries: the element
# store's own functions and the hooks it calls in the toolkit it is built into.
ACCESSIBILITY_HELPERS = {
    "btrcShimAccessibleViews",
    "btrcShimAccessibleViewOf",
    "btrcShimAccessibleNode",
    "btrcShimAccessibleHit",
    "btrcShimAccessibilityRequest",
    "btrcShimAccessibilityForget",
    "btrcShimAccessibleCopy",
    "btrcShimTextBytes",
    "btrcShimTextCharacters",
    "btrcShimAccessibleTakes",
    "btrcShimAccessibilityPublished",
    "btrcShimAccessibilitySpeak",
    "btrcShimAccessibilityPushAction",
    "btrcShimAccessibilityPlatformCount",
    "btrcShimAccessibilityPlatformRead",
    "btrcShimAccessibilityPlatformPerform",
    "btrcShimAccessibilityPlatformKeyAt",
}
# The directories whose sources make up a linked-in toolkit.
LINKED_IN = (NATIVE / "Linux/Wayland", NATIVE / "Windows")


def declared(header: Path) -> list[str]:
    """The btrcShim functions a header declares, in order."""
    text = header.read_text(encoding="utf-8")
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"//[^\n]*", "", text)
    text = re.sub(r"^\s*#[^\n]*", "", text, flags=re.M)
    depth, kept = 0, []
    for character in text:
        if character == "{":
            depth += 1
        elif character == "}":
            depth -= 1
        elif depth == 0:
            kept.append(character)
    names = []
    for statement in "".join(kept).split(";"):
        statement = " ".join(statement.split())
        if statement.startswith("typedef"):
            continue
        match = re.fullmatch(r".+?[\s*](btrcShim\w+)\s*\(.*\)", statement)
        if match:
            names.append(match.group(1))
    return names


def listed(family: str) -> list[tuple[str, str]]:
    """The (function, member) pairs of one of ShimToolkit.h's lists, in order."""
    text = (SHIM / "ShimToolkit.h").read_text(encoding="utf-8")
    body = re.search(rf"#define BTRC_SHIM_{family}\(F, V\) \\\n(.*?)\n\n", text, flags=re.S)
    assert body, f"BTRC_SHIM_{family} is missing"
    return re.findall(r"\b[FV]\((?:[^,]+, )?(btrcShim\w+), (\w+),", body.group(1))


def test_lists_name_every_toolkit_function_of_the_headers():
    for family, headers in FAMILIES.items():
        expected = [
            name
            for header in headers
            for name in declared(SHIM / header)
            if name not in GENERIC and name not in ACCESSIBILITY_HELPERS
        ]
        assert [function for function, _ in listed(family)] == expected, family


def test_members_are_the_function_names_without_the_prefix():
    for family in FAMILIES:
        for function, member in listed(family):
            suffix = function.removeprefix("btrcShim")
            assert member == suffix[0].lower() + suffix[1:], function


def test_rename_header_renames_exactly_the_listed_functions():
    text = (SHIM / "ShimBuiltinNames.h").read_text(encoding="utf-8")
    renamed = re.findall(r"^#define (btrcShim\w+) (btrcShimBuiltin\w+)$", text, flags=re.M)
    assert all(new == "btrcShimBuiltin" + old.removeprefix("btrcShim") for old, new in renamed)
    assert [old for old, _ in renamed] == [function for family in FAMILIES for function, _ in listed(family)]


def test_linked_in_toolkit_sources_include_the_rename_header_first():
    for directory in LINKED_IN:
        for source in sorted(directory.glob("*.c")):
            includes = re.findall(r'^#include [<"]([^>"]+)[>"]', source.read_text(encoding="utf-8"), flags=re.M)
            assert includes and includes[0].endswith("Shim/ShimBuiltinNames.h"), source.relative_to(ROOT)


def test_dispatcher_defines_every_optional_function():
    text = (SHIM / "ShimDispatch.c").read_text(encoding="utf-8")
    for family in OPTIONAL:
        for function, member in listed(family):
            assert re.search(rf"^[\w* ]+\b{function}\(", text, flags=re.M), function
            assert f"->{member}(" in text, member


def test_manifest_builds_the_dispatcher_where_a_platform_has_several_toolkits():
    manifest = (NATIVE / "btrc.toml").read_text(encoding="utf-8")
    for path, systems in (
        ("Shim/ShimDispatch.c", '["linux", "windows"]'),
        ("Linux/Wayland/Toolkit.c", '["linux"]'),
        ("Windows/Win32Toolkit.c", '["windows"]'),
        ("Shim/ShimSingleToolkit.c", '["android", "ios"]'),
    ):
        entry = re.search(rf'path = "{re.escape(path)}"\n(?:[^\[\n][^\n]*\n)*?os = (\[[^\]]*\])', manifest)
        assert entry and entry.group(1) == systems, path


@pytest.fixture(scope="module")
def dispatcher(tmp_path_factory):
    if sys.platform == "win32":
        pytest.skip("the dispatcher test builds shared libraries with a Unix C compiler")
    compiler = shlex.split(os.environ.get("CC", "cc"))
    directory = tmp_path_factory.mktemp("toolkits")
    flags = [
        "-std=c11",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-pedantic-errors",
        "-Wno-unused-parameter",
        f"-I{NATIVE}",
        f"-I{FIXTURES}",
    ]
    variants = (
        ("good", "good", 0),
        ("unset", "unset", 1),
        ("newer", "newer", 2),
        ("refuses", "refuses", 3),
        ("notable", "notable", 4),
        ("short", "short", 5),
        ("first", "first", 6),
        ("renamed", "good", 0),
    )
    for file, name, variant in variants:
        subprocess.run(
            [
                *compiler,
                *flags,
                "-shared",
                "-fPIC",
                "-fvisibility=hidden",
                f'-DMODULE_NAME="{name}"',
                f"-DMODULE_VARIANT={variant}",
                FIXTURES / "ToolkitModule.c",
                "-o",
                directory / f"libbtrc-toolkit-{file}.so",
            ],
            check=True,
            timeout=C_COMPILE_TIMEOUT,
        )
    program = directory / "ToolkitDispatch"
    libraries = ["-ldl"] if sys.platform.startswith("linux") else []
    subprocess.run(
        [*compiler, *flags, FIXTURES / "ToolkitDispatch.c", SHIM / "ShimDispatch.c", "-o", program, *libraries],
        check=True,
        timeout=C_COMPILE_TIMEOUT,
    )
    return program


def run(program: Path, mode: str, search: str = "") -> subprocess.CompletedProcess:
    environment = {key: value for key, value in os.environ.items() if key != "BTRC_UI_TOOLKIT_PATH"}
    if search:
        environment["BTRC_UI_TOOLKIT_PATH"] = search
    return subprocess.run([program, mode], capture_output=True, text=True, env=environment, timeout=TOOL_TIMEOUT)


def test_dispatcher_loads_checks_and_chooses_modules(dispatcher):
    result = run(dispatcher, "choose", os.pathsep.join(["/nonexistent", str(dispatcher.parent)]))
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        "PASS: calls before a choice reach the linked-in toolkit",
        "PASS: bad names and bad modules are refused with a reason",
        "PASS: a module is loaded, chosen once, and serves every call",
        "PASS: absent optional families answer null, false or empty",
    ]


def test_dispatcher_takes_a_table_from_before_a_family_was_appended(dispatcher):
    result = run(dispatcher, "first", str(dispatcher.parent))
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["PASS: a table from before a family was appended lacks only that family"]


def test_dispatcher_init_takes_the_linked_in_toolkit(dispatcher):
    result = run(dispatcher, "init")
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["PASS: init without a choice takes the linked-in toolkit"]

