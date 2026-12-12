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
import tomllib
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
    "HOST": ("ShimViews.h",),
    "TOOLBAR": ("ShimViews.h",),
    "SPLIT": ("ShimViews.h",),
    "TABLE": ("ShimViews.h",),
    "POPOVER": ("ShimViews.h",),
    "DIALOG": ("ShimViews.h",),
    "TABS": ("ShimViews.h",),
    "BACKDROP": ("ShimViews.h",),
    "ACCESSIBILITY_HOOKS": ("ShimAccessibility.h",),
}
# ShimViews.h's families, each the functions of one view; the backdrop's
# are the rest.
VIEWS = {
    "HOST": "Host",
    "TOOLBAR": "Toolbar",
    "SPLIT": "Split",
    "TABLE": "Table",
    "POPOVER": "Popover",
    "DIALOG": "Dialog",
    "TABS": "Tabs",
}
OPTIONAL = (
    "CANVAS",
    "MATERIAL",
    "SHARED_FRAME",
    "ACCESSIBILITY",
    "EXTERNAL",
    "PORTAL",
    *VIEWS,
    "BACKDROP",
    "ACCESSIBILITY_HOOKS",
)
# Shim/Menu.c builds menus the same way for every toolkit.
GENERIC = {"btrcShimMenuCreate", "btrcShimMenuAdd", "btrcShimMenuDestroy"}
# The hooks the element store calls in the toolkit that publishes for it.
HOOKS = (
    "btrcShimAccessibilityPublished",
    "btrcShimAccessibilitySpeak",
    "btrcShimAccessibilityPushAction",
    "btrcShimAccessibilityPlatformCount",
    "btrcShimAccessibilityPlatformRead",
    "btrcShimAccessibilityPlatformPerform",
    "btrcShimAccessibilityPlatformKeyAt",
)
# ShimAccessibility.h's helpers, which no toolkit table carries: the element
# store's own functions, and its hooks, which have a list of their own.
ACCESSIBILITY_HELPERS = {
    *HOOKS,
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


def carried(family: str, name: str) -> bool:
    """Whether a function of the family's headers belongs to the family."""
    if family == "ACCESSIBILITY_HOOKS":
        return name in HOOKS
    if family in VIEWS:
        return name.startswith("btrcShim" + VIEWS[family])
    if family == "BACKDROP":
        return not any(name.startswith("btrcShim" + view) for view in VIEWS.values())
    return name not in GENERIC and name not in ACCESSIBILITY_HELPERS


def test_lists_name_every_toolkit_function_of_the_headers():
    for family, headers in FAMILIES.items():
        expected = [name for header in headers for name in declared(SHIM / header) if carried(family, name)]
        assert expected, family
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
        if family in VIEWS:
            assert f"BTRC_SHIM_{family}(BTRC_SHIM_FORWARD_{family}, BTRC_SHIM_FORWARD_{family}_VOID)" in text, family
            continue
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


def test_winui_module_is_the_win32_window_system_with_xaml_controls():
    """btrc-toolkit-winui.dll compiles every Windows source of the linked-in
    toolkit but its table, and every source of its own; those include the
    rename header first, so the Win32 functions it reuses are its own copies."""
    native = tomllib.loads((NATIVE / "btrc.toml").read_text(encoding="utf-8"))["native"]
    (winui,) = [entry for entry in native["toolkits"] if entry["name"] == "winui"]
    assert winui["os"] == ["windows"] and winui["modules"] == ["Shim.Shim"]
    win32 = {
        entry["path"]
        for entry in native["sources"]
        if "Shim.Shim" in entry["modules"]
        and entry.get("os") == ["windows"]
        and entry["path"].endswith(".c")
        and entry["path"] != "Windows/Win32Toolkit.c"
    }
    own = {str(path.relative_to(NATIVE)) for path in (NATIVE / "Toolkits/WinUI").glob("*.c")}
    assert set(winui["sources"]) == win32 | own | {"Canvas2DList.c"}
    for path in sorted(own - {"Toolkits/WinUI/WinRT.c"}):
        includes = re.findall(r'^#include [<"]([^>"]+)[>"]', (NATIVE / path).read_text(encoding="utf-8"), flags=re.M)
        assert includes and includes[0].endswith("Shim/ShimBuiltinNames.h"), path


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
        ("views", "views", 7),
        ("nohost", "nohost", 8),
        ("accessible", "accessible", 9),
        ("store", "store", 10),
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
    # With the element store as a linked-in toolkit builds it, for the module that publishes through it.
    store = ["-DBTRC_SHIM_DISPATCHED=1", SHIM / "ShimAccessibility.c"]
    subprocess.run(
        [*compiler, *flags, FIXTURES / "ToolkitDispatch.c", SHIM / "ShimDispatch.c", *store, "-o", program, *libraries],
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


def test_dispatcher_forwards_the_composite_view_families(dispatcher):
    result = run(dispatcher, "views", str(dispatcher.parent))
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["PASS: composite view families forward to the module"]


def test_dispatcher_takes_a_table_from_before_the_composite_views(dispatcher):
    result = run(dispatcher, "accessible", str(dispatcher.parent))
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["PASS: a table from before the composite views lacks only them"]


def test_a_module_publishes_through_the_programs_element_store(dispatcher):
    result = run(dispatcher, "store", str(dispatcher.parent))
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["PASS: a module publishes drawn content through the program's element store"]


def test_dispatcher_takes_a_table_from_before_a_family_was_appended(dispatcher):
    result = run(dispatcher, "first", str(dispatcher.parent))
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["PASS: a table from before a family was appended lacks only that family"]


def test_dispatcher_init_takes_the_linked_in_toolkit(dispatcher):
    result = run(dispatcher, "init")
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["PASS: init without a choice takes the linked-in toolkit"]
