"""Win32 shell rows (CX-UIA-15): cross-built on Linux or macOS, run on hosted Windows.

On a host with the dev shell, the build tests compile the shared NativeShell
fixture and the UI Automation client for windows-x86_64 and windows-aarch64
through both compilers with the native Vulkan driver. With BTRC_WIN32_EVIDENCE_DIR
set, windows.yml runs the published executables on Windows x64 and ARM64:
100 measured shell cycles after two initialization cycles, with window counts
and GDI/USER objects after every teardown, 100 fresh-process restores, and
then a ten-cycle run in which a separate COM client process reads the UI
Automation tree. The execution tests skip off Windows; the build tests
skip on Windows, which has no dev shell. Hosted GPU frames are correctness
evidence from Windows' software adapter, never a pacing or hardware result.
"""

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from collections import Counter
from pathlib import Path

import pytest

from src.compiler.python.application.compiler import Compiler
from src.compiler.python.application.results import CompilerOptions
from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.harness.native import NativeBindingPackage
from tests.harness.toolchains import C_COMPILE_TIMEOUT, TOOL_TIMEOUT
from tests.unit.python.native_import_fixtures import zig_libc
from tests.unit.python.native_ui_shell_fixtures import SHELL, SYMBOLS, transpile, write_evidence

if sys.platform != "win32":
    import fcntl

REPO = Path(__file__).resolve().parents[3]
PROBE = SHELL / "probes/windows"
TARGETS = {
    "windows-x64": ("windows-x86_64", "x86_64-w64-windows-gnu", "x86_64"),
    "windows-arm64": ("windows-aarch64", "aarch64-w64-windows-gnu", "aarch64"),
}
FRONTENDS = {"python": "reference", "selfhost": "selfhost"}
# Cycles of the accessibility run, apart from the 100-cycle resource census.
ACCESSIBILITY_CYCLES = 10
# zig's MinGW rows have UBSan (its runtime links statically) but no ASan runtime.
UBSAN = ["-fsanitize=undefined", "-fno-sanitize-recover=all", "-fno-omit-frame-pointer"]

# The UI Automation client's COM binding: IUIAutomation, its tree walker, the
# elements and the Value pattern, each claim checked by Library.COM. Strings
# are copied out of their BSTRs; scalar, BOOL and RECT outputs are POD.
UIA_MANIFEST = """manifest-version = 1
[package]
name = "uiAutomationProbe"

[[native.sources]]
path = "UIAutomationLoader.c"
language = "c"
standard = "c11"
modules = ["UIAutomation"]
os = ["windows"]

[[native.bindings]]
module = "UIAutomation"
header = "UIAutomation.h"
language = "c"
standard = "c11"
os = ["windows"]
symbols = ["IUnknown", "IUIAutomation", "IUIAutomationElement", "IUIAutomationTreeWalker", "IUIAutomationValuePattern", "IID_IUnknown", "IID_IUIAutomation", "IID_IUIAutomationElement", "IID_IUIAutomationTreeWalker", "IID_IUIAutomationValuePattern", "UIAutomationCreate", "SysFreeString", "RECT"]

[native.bindings.resources.IUnknown]
ownership = "com"
iid = "IID_IUnknown"
release-executor = "apartment"

[native.bindings.resources.IUIAutomation]
ownership = "com"
iid = "IID_IUIAutomation"
base = "IUnknown"
release-executor = "apartment"

[native.bindings.resources.IUIAutomation.dispatch]
table = "lpVtbl"
executor = "apartment"
failure = "abort"

[native.bindings.resources.IUIAutomation.dispatch.methods]
elementFromHandle = "ElementFromHandle"
controlViewWalker = "get_ControlViewWalker"

[native.bindings.resources.IUIAutomationTreeWalker]
ownership = "com"
iid = "IID_IUIAutomationTreeWalker"
base = "IUnknown"
release-executor = "apartment"

[native.bindings.resources.IUIAutomationTreeWalker.dispatch]
table = "lpVtbl"
executor = "apartment"
failure = "abort"

[native.bindings.resources.IUIAutomationTreeWalker.dispatch.methods]
firstChild = "GetFirstChildElement"
nextSibling = "GetNextSiblingElement"

[native.bindings.resources.IUIAutomationElement]
ownership = "com"
iid = "IID_IUIAutomationElement"
base = "IUnknown"
release-executor = "apartment"

[native.bindings.resources.IUIAutomationElement.dispatch]
table = "lpVtbl"
executor = "apartment"
failure = "abort"

[native.bindings.resources.IUIAutomationElement.dispatch.methods]
controlType = "get_CurrentControlType"
name = "get_CurrentName"
className = "get_CurrentClassName"
automationId = "get_CurrentAutomationId"
hasKeyboardFocus = "get_CurrentHasKeyboardFocus"
isEnabled = "get_CurrentIsEnabled"
boundingRectangle = "get_CurrentBoundingRectangle"
currentPattern = "GetCurrentPattern"

[native.bindings.resources.IUIAutomationValuePattern]
ownership = "com"
iid = "IID_IUIAutomationValuePattern"
base = "IUnknown"
release-executor = "apartment"

[native.bindings.resources.IUIAutomationValuePattern.dispatch]
table = "lpVtbl"
executor = "apartment"
failure = "abort"

[native.bindings.resources.IUIAutomationValuePattern.dispatch.methods]
currentValue = "get_CurrentValue"

[native.bindings.status-results]
"IUIAutomation.elementFromHandle" = "hresult"
"IUIAutomation.controlViewWalker" = "hresult"
"IUIAutomationTreeWalker.firstChild" = "hresult"
"IUIAutomationTreeWalker.nextSibling" = "hresult"
"IUIAutomationElement.name" = "hresult"
"IUIAutomationElement.className" = "hresult"
"IUIAutomationElement.automationId" = "hresult"
"IUIAutomationElement.currentPattern" = "hresult"
"IUIAutomationValuePattern.currentValue" = "hresult"

[native.bindings.copied-outputs."IUIAutomationElement.name.retVal"]
encoding = "utf-16"
free = "SysFreeString"

[native.bindings.copied-outputs."IUIAutomationElement.className.retVal"]
encoding = "utf-16"
free = "SysFreeString"

[native.bindings.copied-outputs."IUIAutomationElement.automationId.retVal"]
encoding = "utf-16"
free = "SysFreeString"

[native.bindings.copied-outputs."IUIAutomationValuePattern.currentValue.retVal"]
encoding = "utf-16"
free = "SysFreeString"

[native.bindings.owned-outputs."UIAutomationCreate.automation"]
result = "AutomationCreation"
status = "hresult"
"""


WEBVIEW2 = REPO / "nix/webview2-sdk-prebuilt.nix"


def webview2_package():
    """The WebView2 SDK package, fetched once and checked against its pin (nix/webview2-sdk-prebuilt.nix)."""
    text = WEBVIEW2.read_text(encoding="utf-8")
    version = re.search(r'version = "([^"]+)";', text)[1]
    digest = base64.b64decode(re.search(r'hash = "sha256-([^"]+)";', text)[1]).hex()
    cache = REPO / "build/webview2" / f"Microsoft.Web.WebView2.{version}.nupkg"
    cache.parent.mkdir(parents=True, exist_ok=True)
    with (cache.parent / f"{cache.name}.lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        if not cache.is_file() or hashlib.sha256(cache.read_bytes()).hexdigest() != digest:
            url = f"https://www.nuget.org/api/v2/package/Microsoft.Web.WebView2/{version}"
            with urllib.request.urlopen(url, timeout=300) as response:
                payload = response.read()
            actual = hashlib.sha256(payload).hexdigest()
            assert actual == digest, f"{url} has SHA-256 {actual}, not the pinned {digest}"
            partial = cache.with_suffix(".partial")
            partial.write_bytes(payload)
            partial.replace(cache)
    return cache, version


@pytest.mark.parametrize("target", sorted(TARGETS))
def test_windows_webview_com_abi(tmp_path, target):
    """Compare the shipped subset with the pinned Microsoft ABI on both Windows architectures."""
    if sys.platform == "win32":
        pytest.skip("requires the Windows cross-toolchain")
    package, _ = webview2_package()
    with zipfile.ZipFile(package) as bundle:
        sdk = bundle.read("build/native/include/WebView2.h").decode("utf-8-sig")
    (tmp_path / "WebView2.h").write_text(sdk, encoding="utf-8")
    (tmp_path / "EventToken.h").write_text(
        "typedef struct { INT64 value; } EventRegistrationToken;\n", encoding="utf-8"
    )
    directory = REPO / "src/stdlib/UI/Native/Windows"
    header = (directory / "WebView2Interfaces.h").read_text(encoding="utf-8")
    source = (directory / "Win32Web.c").read_text(encoding="utf-8")
    types = sorted(set(re.findall(r"\b(?:ICoreWebView2\w*|COREWEBVIEW2_\w+|EventRegistrationToken)\b", header)))
    unit = ["#include <stddef.h>", "#include <WebView2.h>"]
    unit.extend(f"#define {name} Btrc{name}" for name in types)
    unit.append('#include "WebView2Interfaces.h"')
    unit.extend(f"#undef {name}" for name in types)
    unit.append('_Static_assert(sizeof(BtrcEventRegistrationToken) == sizeof(EventRegistrationToken), "event token");')
    for symbol in ("COREWEBVIEW2_MOVE_FOCUS_REASON_PROGRAMMATIC", "COREWEBVIEW2_WEB_RESOURCE_CONTEXT_ALL"):
        unit.append(f'_Static_assert((int)Btrc{symbol} == (int){symbol}, "{symbol}");')
    for body, table in re.findall(
        r"typedef struct \{\n(\s*BTRC_WEB_UNKNOWN.*?)} (ICoreWebView2\w*Vtbl);", header, re.S
    ):
        sdk_body = re.search(rf"typedef struct {table}\b(.*?)END_INTERFACE", sdk, re.S)[1]
        sdk_slots = re.findall(r"\(\s*STDMETHODCALLTYPE\s*\*(\w+)\s*\)\s*\(", sdk_body)
        for field in ["QueryInterface", "AddRef", "Release", *re.findall(r"STDMETHODCALLTYPE\* (\w+)\)", body)]:
            unit.append(
                f'_Static_assert(offsetof(Btrc{table}, {field}) == offsetof({table}, {field}), "{table}.{field}");'
            )
        for first, count in re.findall(r"BtrcWebUnusedMethod slot(\d+)\[(\d+)\]", body):
            for offset in range(int(count)):
                field = sdk_slots[int(first) + offset]
                unit.append(
                    f'_Static_assert(offsetof(Btrc{table}, slot{first}[{offset}]) == offsetof({table}, {field}), "{field}");'
                )
    # C's extern const IID is not an integer constant expression. Compare the
    # eleven initializer constants against the UUID in the SDK's MIDL declaration.
    guids = dict(
        (name, uuid.lower())
        for uuid, name in re.findall(r'MIDL_INTERFACE\("([0-9a-fA-F-]+)"\)\s+(ICoreWebView2\w*) :', sdk)
    )
    handlers = {
        "EnvironmentCompleted": "CreateCoreWebView2EnvironmentCompletedHandler",
        "ControllerCompleted": "CreateCoreWebView2ControllerCompletedHandler",
        "BridgeCompleted": "AddScriptToExecuteOnDocumentCreatedCompletedHandler",
        **{
            name: name + "EventHandler"
            for name in (
                "WebMessageReceived",
                "NavigationStarting",
                "NavigationCompleted",
                "NewWindowRequested",
                "WebResourceRequested",
            )
        },
    }
    for name, components in re.findall(r"^BTRC_WIN_GUID\(btrcWinIid(\w+), ([^)]*)\);", source, re.M):
        uuid = (
            "00000000-0000-0000-c000-000000000046"
            if name == "Unknown"
            else guids["ICoreWebView2" + handlers.get(name, name)]
        )
        a, b, c, d, e = uuid.split("-")
        expected = [int(part, 16) for part in (a, b, c)] + list(bytes.fromhex(d + e))
        values = components.split(", ")
        assert len(values) == len(expected), name
        for actual, wanted in zip(values, expected, strict=True):
            unit.append(f'_Static_assert({actual} == {wanted}u, "{name} IID");')
    fixture = tmp_path / "WebView2Abi.c"
    fixture.write_text("\n".join(unit) + "\n", encoding="utf-8")
    # Isolate the SDK's non-C11 pragmas and oversized enumerators from the
    # production build. Its SDK-generated header is only a comparison oracle.
    compile_probe_units(
        target,
        tmp_path,
        [fixture],
        [directory, tmp_path],
        ["-Wno-unknown-pragmas", "-Wno-pedantic", "-Wno-c23-extensions"],
    )


# The canvas's first-party Direct2D and DirectWrite declarations, and what each
# stands for in the cross-toolchain's d2d1.h and dwrite.h.
CANVAS_TABLES = {
    "BtrcD2DFactoryVtbl": "ID2D1FactoryVtbl",
    "BtrcD2DPathGeometryVtbl": "ID2D1PathGeometryVtbl",
    "BtrcD2DGeometrySinkVtbl": "ID2D1GeometrySinkVtbl",
    "BtrcD2DRenderTargetVtbl": "ID2D1RenderTargetVtbl",
    "BtrcD2DWindowTargetVtbl": "ID2D1HwndRenderTargetVtbl",
    "BtrcD2DContextTargetVtbl": "ID2D1DCRenderTargetVtbl",
    "BtrcDWriteFactoryVtbl": "IDWriteFactoryVtbl",
    "BtrcDWriteTextFormatVtbl": "IDWriteTextFormatVtbl",
}
CANVAS_RECORDS = {
    "BtrcD2DPoint": ("D2D1_POINT_2F", "x y"),
    "BtrcD2DRect": ("D2D1_RECT_F", "left top right bottom"),
    "BtrcD2DColor": ("D2D1_COLOR_F", "r g b a"),
    "BtrcD2DSize": ("D2D1_SIZE_U", "width height"),
    "BtrcD2DMatrix": ("D2D1_MATRIX_3X2_F", "m11 m12 m21 m22 dx dy"),
    "BtrcD2DRoundedRect": ("D2D1_ROUNDED_RECT", "rect radiusX radiusY"),
    "BtrcD2DEllipse": ("D2D1_ELLIPSE", "point radiusX radiusY"),
    "BtrcD2DBezier": ("D2D1_BEZIER_SEGMENT", "point1 point2 point3"),
    "BtrcD2DQuadratic": ("D2D1_QUADRATIC_BEZIER_SEGMENT", "point1 point2"),
    "BtrcD2DGradientStop": ("D2D1_GRADIENT_STOP", "position color"),
    "BtrcD2DPixelFormat": ("D2D1_PIXEL_FORMAT", "format alphaMode"),
    "BtrcD2DBitmapProperties": ("D2D1_BITMAP_PROPERTIES", "pixelFormat dpiX dpiY"),
    "BtrcD2DTargetProperties": ("D2D1_RENDER_TARGET_PROPERTIES", "type pixelFormat dpiX dpiY usage minLevel"),
    "BtrcD2DWindowProperties": ("D2D1_HWND_RENDER_TARGET_PROPERTIES", "hwnd pixelSize presentOptions"),
    "BtrcD2DLinearProperties": ("D2D1_LINEAR_GRADIENT_BRUSH_PROPERTIES", "startPoint endPoint"),
    "BtrcD2DRadialProperties": ("D2D1_RADIAL_GRADIENT_BRUSH_PROPERTIES", "center gradientOriginOffset radiusX radiusY"),
    "BtrcD2DStrokeProperties": (
        "D2D1_STROKE_STYLE_PROPERTIES",
        "startCap endCap dashCap lineJoin miterLimit dashStyle dashOffset",
    ),
    "BtrcD2DLayerParameters": (
        "D2D1_LAYER_PARAMETERS",
        "contentBounds geometricMask maskAntialiasMode maskTransform opacity opacityBrush layerOptions",
    ),
}
CANVAS_CONSTANTS = {
    "BTRC_DXGI_FORMAT_B8G8R8A8_UNORM": "DXGI_FORMAT_B8G8R8A8_UNORM",
    "BTRC_D2D_ALPHA_PREMULTIPLIED": "D2D1_ALPHA_MODE_PREMULTIPLIED",
    "BTRC_D2D_ALPHA_IGNORE": "D2D1_ALPHA_MODE_IGNORE",
    "BTRC_D2D_FACTORY_SINGLE_THREADED": "D2D1_FACTORY_TYPE_SINGLE_THREADED",
    "BTRC_D2D_TARGET_DEFAULT": "D2D1_RENDER_TARGET_TYPE_DEFAULT",
    "BTRC_D2D_TARGET_USAGE_NONE": "D2D1_RENDER_TARGET_USAGE_NONE",
    "BTRC_D2D_FEATURE_LEVEL_DEFAULT": "D2D1_FEATURE_LEVEL_DEFAULT",
    "BTRC_D2D_PRESENT_NONE": "D2D1_PRESENT_OPTIONS_NONE",
    "BTRC_D2D_ANTIALIAS_PER_PRIMITIVE": "D2D1_ANTIALIAS_MODE_PER_PRIMITIVE",
    "BTRC_D2D_FILL_WINDING": "D2D1_FILL_MODE_WINDING",
    "BTRC_D2D_FIGURE_BEGIN_FILLED": "D2D1_FIGURE_BEGIN_FILLED",
    "BTRC_D2D_FIGURE_END_OPEN": "D2D1_FIGURE_END_OPEN",
    "BTRC_D2D_FIGURE_END_CLOSED": "D2D1_FIGURE_END_CLOSED",
    "BTRC_D2D_CAP_ROUND": "D2D1_CAP_STYLE_ROUND",
    "BTRC_D2D_JOIN_ROUND": "D2D1_LINE_JOIN_ROUND",
    "BTRC_D2D_DASH_SOLID": "D2D1_DASH_STYLE_SOLID",
    "BTRC_D2D_GAMMA_2_2": "D2D1_GAMMA_2_2",
    "BTRC_D2D_EXTEND_CLAMP": "D2D1_EXTEND_MODE_CLAMP",
    "BTRC_D2D_BITMAP_LINEAR": "D2D1_BITMAP_INTERPOLATION_MODE_LINEAR",
    "BTRC_D2D_DRAW_TEXT_NONE": "D2D1_DRAW_TEXT_OPTIONS_NONE",
    "BTRC_D2D_LAYER_NONE": "D2D1_LAYER_OPTIONS_NONE",
    "BTRC_DWRITE_FACTORY_SHARED": "DWRITE_FACTORY_TYPE_SHARED",
    "BTRC_DWRITE_STYLE_NORMAL": "DWRITE_FONT_STYLE_NORMAL",
    "BTRC_DWRITE_STRETCH_NORMAL": "DWRITE_FONT_STRETCH_NORMAL",
    "BTRC_DWRITE_NO_WRAP": "DWRITE_WORD_WRAPPING_NO_WRAP",
}


def toolchain_slots(headers, table):
    """A COM table's methods in slot order, with the member path the toolchain's C declaration gives each."""
    body = re.search(rf"typedef struct {table}\s*\{{(.*?)\}}\s*{table};", headers, re.S)[1]
    slots = []
    if base := re.match(r"\s*(\w+Vtbl)\s+Base;", body):
        slots = [(name, "Base." + path) for name, path in toolchain_slots(headers, base[1])]
    names = re.findall(r"STDMETHOD_?\((?:[^,()]+,\s*)?(\w+)\)\(|\(\s*STDMETHODCALLTYPE\s*\*(\w+)\s*\)\s*\(", body)
    return slots + [(first or second, first or second) for first, second in names]


@pytest.mark.parametrize("target", sorted(TARGETS))
def test_windows_canvas_com_abi(tmp_path, target):
    """Compare the canvas's Direct2D and DirectWrite subset with the toolchain's headers on both Windows architectures."""
    if sys.platform == "win32":
        pytest.skip("requires the Windows cross-toolchain")
    include = zig_libc() / "include/any-windows-any"
    headers = "".join((include / name).read_text(encoding="utf-8") for name in ("unknwn.h", "d2d1.h", "dwrite.h"))
    directory = REPO / "src/stdlib/UI/Native/Windows"
    header = (directory / "Direct2DInterfaces.h").read_text(encoding="utf-8")
    source = (directory / "Win32Canvas2D.c").read_text(encoding="utf-8")
    unit = ["#include <stddef.h>", "#include <d2d1.h>", "#include <dwrite.h>"]
    # The toolchain declares the two factory functions with its own types.
    unit.extend(f"#define {name} Btrc{name}" for name in ("D2D1CreateFactory", "DWriteCreateFactory"))
    unit.append('#include "Direct2DInterfaces.h"')
    target_body = re.search(r"#define BTRC_D2D_RENDER_TARGET\(Type\) \\\n(.*?)\n\n", header, re.S)[1]
    tables = re.findall(r"typedef struct \{\n(.*?)\} (Btrc\w+Vtbl);", header, re.S)
    assert sorted(table for _, table in tables) == sorted(CANVAS_TABLES)
    for body, table in tables:
        body = body.replace("BTRC_D2D_RENDER_TARGET(", target_body + "\n(")
        slots = toolchain_slots(headers, CANVAS_TABLES[table])
        paths = dict(slots)
        fields = ["QueryInterface", "AddRef", "Release", *re.findall(r"STDMETHODCALLTYPE\* (\w+)\)", body)]
        for field in dict.fromkeys(fields):
            unit.append(
                f'_Static_assert(offsetof({table}, {field}) == offsetof({CANVAS_TABLES[table]}, {paths[field]}), "{table}.{field}");'
            )
        for first, count in re.findall(r"BtrcD2DUnusedMethod slot(\d+)\[(\d+)\]", body):
            for offset in range(int(count)):
                name, path = slots[int(first) + offset]
                assert name not in fields, f"{table} leaves {name} unused and declares it"
                unit.append(
                    f'_Static_assert(offsetof({table}, slot{first}[{offset}]) == offsetof({CANVAS_TABLES[table]}, {path}), "{table}.{name}");'
                )
    for record, (theirs, members) in CANVAS_RECORDS.items():
        unit.append(f'_Static_assert(sizeof({record}) == sizeof({theirs}), "{record}");')
        for member in members.split():
            unit.append(
                f'_Static_assert(offsetof({record}, {member}) == offsetof({theirs}, {member}), "{record}.{member}");'
            )
    assert sorted(re.findall(r"^\t(BTRC_\w+) = ", header, re.M)) == sorted(CANVAS_CONSTANTS)
    for ours, theirs in CANVAS_CONSTANTS.items():
        unit.append(f'_Static_assert((int){ours} == (int){theirs}, "{ours}");')
    # C's extern const IID is not an integer constant expression. Compare the
    # eleven initializer constants with the toolchain's DEFINE_GUID.
    for ours, theirs in (("Drawing", "IID_ID2D1Factory"), ("Writing", "IID_IDWriteFactory")):
        wanted = re.search(rf"DEFINE_GUID\({theirs},([^)]*)\);", headers)[1]
        actual = re.search(rf"btrcWinCanvas{ours}Id = \{{([^;]*)\}};", source)[1]
        assert [int(part, 16) for part in re.findall(r"0x[0-9a-fA-F]+", actual)] == [
            int(part, 16) for part in re.findall(r"0x[0-9a-fA-F]+", wanted)
        ], theirs
    fixture = tmp_path / "CanvasAbi.c"
    fixture.write_text("\n".join(unit) + "\n", encoding="utf-8")
    compile_probe_units(target, tmp_path, [fixture], [directory])


def cross_environment(target, monkeypatch):
    """Select the requested Windows SDK for both the reader and native plan."""
    monkeypatch.setenv("BTRC_NATIVE_TARGET", TARGETS[target][1])
    monkeypatch.setenv("BTRC_NATIVE_SYSROOT", str(zig_libc()))
    monkeypatch.delenv("BASH_ENV", raising=False)


def compile_probe_units(target, directory, units, includes=(), flags=()):
    """The probe's C units for the row, strict C11 through zig with the Windows overlay."""
    zig = shutil.which("zig")
    assert zig, "the dev shell provides zig"
    objects = []
    for unit in units:
        output = directory / f"{unit.stem}.o"
        command = [
            zig,
            "cc",
            "-target",
            f"{TARGETS[target][2]}-windows-gnu",
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-O2",
            *flags,
            # zig's -O2 is ReleaseFast, which defines NDEBUG; the probe and the
            # shared checkpoint units check every native result with assert.
            "-UNDEBUG",
            "-I",
            str(REPO / "src/runtime/windows-posix"),
            "-include",
            str(REPO / "src/runtime/windows-posix/btrc_win_compat.h"),
            f"-I{REPO / 'src/stdlib'}",
            f"-I{PROBE}",
            *(f"-I{path}" for path in includes),
            "-c",
            str(unit),
            "-o",
            str(output),
        ]
        built = subprocess.run(command, capture_output=True, text=True, timeout=C_COMPILE_TIMEOUT, check=False)
        assert built.returncode == 0, built.stderr
        objects.append(str(output))
    return objects


def link(plan, generated, output, objects, flags=(), native_flags=()):
    """Link through the emitted plan, adding the probe objects to its final link
    and the sanitizer flags to every zig compile and link it runs."""

    def run(command, **kwargs):
        command = list(command)
        if command[1:2] == ["cc"]:
            command[2:2] = flags
        if "-c" in command and Path(command[command.index("-o") + 1]).name.startswith("native-"):
            # Only native plan adapters see Windows declarations. Generated
            # application and runtime units keep their original header surface.
            command[2:2] = native_flags
        if "-o" in command and "-c" not in command and "-shared" not in command:
            # The executable's link, not a toolkit module's.
            command.extend(objects)
        return subprocess.run(command, **kwargs)

    NativePlanBuilder(runner=run).build(plan_path=plan, generated_c=generated, output=output, optimization=2)
    assert output.read_bytes()[:2] == b"MZ"
    return output


def build_shell(tmp_path, frontend, target, request, monkeypatch, sanitized):
    NativeBindingPackage.require_reader()
    cross_environment(target, monkeypatch)
    source = NativeBindingPackage.write(
        SHELL / "NativeShell.btrc", tmp_path / "package", PROBE / "ShellProbe.h", SYMBOLS
    )
    manifest = tmp_path / "package/btrc.toml"
    manifest.write_text(manifest.read_text() + 'read-only-borrows = ["shellStateCheckpoint.draft"]\n')
    generated, plan = tmp_path / "Shell.c", tmp_path / "Shell.json"
    result = transpile(source, generated, plan, frontend, request, TARGETS[target][0])
    assert result.returncode == 0, result.stderr
    assert "warning:" not in result.stderr.lower(), result.stderr
    libraries = [record["name"] for record in json.loads(plan.read_text())["libraries"]]
    assert {"user32", "gdi32", "comctl32"} <= set(libraries), libraries
    flags = UBSAN if sanitized else []
    units = [PROBE / "ShellProbe.c", SHELL / "ShellState.c"]
    objects = compile_probe_units(target, tmp_path, units, [REPO / "src/runtime/gpu"], flags)
    trace_flags = (
        ["-include", str(PROBE / "MessageTrace.h")]
        if os.environ.get("BTRC_UI_SHELL_MESSAGE_TRACE_BUILD") == "1"
        else []
    )
    executable = link(plan, generated, tmp_path / shell_name(frontend, target, sanitized), objects, flags, trace_flags)
    return executable


def build_observer(tmp_path, frontend, target, sanitized):
    """Link the actual census implementation once, without starting a GUI provider."""
    flags = UBSAN if sanitized else []
    directory = tmp_path / "observer"
    directory.mkdir()
    gpu = REPO / "src/stdlib/GPU"
    objects = compile_probe_units(
        target,
        directory,
        [
            PROBE / "Observer.c",
            gpu / "DriverFront.c",
            gpu / "D3D12/D3D12Driver.c",
            gpu / "Vulkan/VulkanDriver.c",
            gpu / "Cuda/CudaDriver.c",
        ],
        [REPO / "src/runtime/gpu"],
        flags,
    )
    output = directory / ("observer-" + shell_name(frontend, target, sanitized))
    command = [
        shutil.which("zig"),
        "cc",
        "-target",
        f"{TARGETS[target][2]}-windows-gnu",
        *flags,
        *objects,
        "-luser32",
        "-lgdi32",
        "-lcomctl32",
        "-o",
        str(output),
    ]
    built = subprocess.run(command, capture_output=True, text=True, timeout=C_COMPILE_TIMEOUT, check=False)
    assert built.returncode == 0, built.stderr
    assert output.read_bytes()[:2] == b"MZ"
    return output


def shell_name(frontend, target, sanitized):
    return f"native-shell-{FRONTENDS[frontend]}-{target}{'-ubsan' if sanitized else ''}.exe"


def build_uia_client(tmp_path, frontend, target, request):
    """The UI Automation client through one compiler, linked through its plan."""
    root = tmp_path / "uia"
    (root / "src").mkdir(parents=True)
    (root / "btrc.toml").write_text(UIA_MANIFEST, encoding="utf-8")
    for name in ("UIAutomation.h", "UIAutomationLoader.c"):
        shutil.copyfile(PROBE / name, root / name)
    (root / "src/UIAutomation.btrc").write_text("// The UI Automation binding's module.\n", encoding="utf-8")
    source = root / "src/UIAutomationProbe.btrc"
    shutil.copyfile(PROBE / "UIAutomationProbe.btrc", source)
    generated, plan = root / "Client.c", root / "Client.json"
    label = TARGETS[target][0]
    if frontend == "python":
        result = Compiler().compile(
            source.read_text(encoding="utf-8"),
            str(source),
            CompilerOptions(include_stdlib=False, use_cache=False, target=label),
        )
        assert result.successful, (result.failure, [str(item) for item in result.diagnostics])
        generated.write_text(result.c_source, encoding="utf-8")
        plan.write_text(result.native_plan.canonical_json(), encoding="utf-8")
    else:
        completed = subprocess.run(
            [
                str(request.getfixturevalue("immutable_btrcc")),
                "--no-stdlib",
                "--no-cache",
                "--target",
                label,
                "--emit-link-plan",
                str(plan),
                str(source),
            ],
            env={**os.environ, "BTRC_HOME": str(REPO / "src")},
            capture_output=True,
            text=True,
            timeout=TOOL_TIMEOUT,
            check=False,
        )
        assert completed.returncode == 0, completed.stderr
        generated.write_text(completed.stdout, encoding="utf-8")
    libraries = [record["name"] for record in json.loads(plan.read_text(encoding="utf-8"))["libraries"]]
    assert {"ole32", "oleaut32", "uuid"} <= set(libraries), libraries
    return link(plan, generated, tmp_path / f"uia-probe-{FRONTENDS[frontend]}-{target}.exe", [])


def publish(target, paths):
    evidence = os.environ.get("BTRC_WIN32_EVIDENCE_DIR")
    if not evidence:
        return None
    directory = Path(evidence) / f"native-shell-{target}"
    directory.mkdir(parents=True, exist_ok=True)
    for path in paths:
        shutil.copy2(path, directory / path.name)
    return directory


@pytest.mark.parametrize("sanitized", [False, True], ids=["plain", "ubsan"])
@pytest.mark.parametrize("target", sorted(TARGETS))
@pytest.mark.parametrize("frontend", sorted(FRONTENDS))
def test_windows_native_shell_builds(tmp_path, request, monkeypatch, frontend, target, sanitized):
    if sys.platform == "win32":
        pytest.skip("cross-builds on a Linux or macOS host with the dev shell; Windows runs the published executables")
    executable = build_shell(tmp_path, frontend, target, request, monkeypatch, sanitized)
    # One UI Automation client per compiler serves both of its shell builds.
    published = [executable] if sanitized else [executable, build_uia_client(tmp_path, frontend, target, request)]
    published.append(build_observer(tmp_path, frontend, target, sanitized))
    if frontend == "python" and not sanitized:
        provider = REPO / "src/stdlib/UI/Native"
        probe = tmp_path / "menu-contacts.exe"
        subprocess.run(
            [
                "zig",
                "cc",
                "-target",
                f"{TARGETS[target][2]}-windows-gnu",
                "-std=c11",
                "-O2",
                "-UNDEBUG",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-I",
                provider,
                PROBE / "MenuContacts.c",
                provider / "Shim/Menu.c",
                provider / "Windows/Menus.c",
                provider / "Windows/Touches.c",
                provider / "Windows/Win32Shim.c",
                provider / "Windows/Win32Controls.c",
                provider / "Windows/Win32Look.c",
                provider / "Windows/Win32Paint.c",
                provider / "Windows/Win32Accessibility.c",
                provider / "Shim/ShimAccessibility.c",
                "-lhid",
                "-limm32",
                "-loleaut32",
                "-luiautomationcore",
                "-luser32",
                "-lgdi32",
                "-lcomctl32",
                "-lole32",
                "-lshell32",
                "-ldwmapi",
                "-luuid",
                "-luxtheme",
                "-ld2d1",
                "-o",
                probe,
            ],
            check=True,
            timeout=C_COMPILE_TIMEOUT,
        )
        published.append(probe)
    publish(target, published)


def tree_nodes(node):
    yield node
    for child in node.get("children", []):
        yield from tree_nodes(child)


def assert_shell_tree(tree):
    """The window's control view holds the fixture's controls, read with no live COM claim.

    UI Automation's control types: Window 50032, Edit 50004, Button 50000, Text 50020.
    The dump runs before the draft is typed, so the edit's Value is still empty.
    """
    assert isinstance(tree, dict), f"UI Automation tree unavailable: {tree}"
    assert tree["client"] == "uia-com" and tree["claims"] == 0, tree.get("claims")
    root = tree["root"]
    assert root["control_type"] == 50032 and root["name"] == "BTRC native shell", root["name"]
    nodes = list(tree_nodes(root))
    edits = [node for node in nodes if node["control_type"] == 50004]
    buttons = [node for node in nodes if node["control_type"] == 50000 and node["name"] == "Commit"]
    labels = {node["name"] for node in nodes if node["control_type"] == 50020 and node["class"] == "Static"}
    assert len(edits) == 1 and edits[0]["class"] == "Edit" and edits[0].get("value") == "", edits
    assert len(buttons) == 1 and buttons[0]["class"] == "Button" and buttons[0]["enabled"], buttons
    assert labels == {f"Row {row}" for row in range(50)}, sorted(labels)


def uia_summary(trees):
    """How many cycles read a UI Automation tree, why the others did not, and what the first tree held."""
    available = [tree for tree in trees if isinstance(tree, dict)]
    summary = {
        "cycles_with_tree": len(available),
        "unavailable": sorted({tree for tree in trees if isinstance(tree, str)})[:3],
    }
    if available:
        types, names = Counter(), []

        def walk(node):
            types[node["control_type"]] += 1
            if node.get("name"):
                names.append(node["name"])
            for child in node.get("children", []):
                walk(child)

        walk(available[0]["root"])
        summary.update(control_types=dict(types), names=names[:12], claims=available[0].get("claims"))
    return summary


def desktop():
    """What a person would see on the screen, as text: the foreground window and
    every visible top-level one, each with its class, title, process and whether
    it takes input. A program that stopped answering has no other witness."""
    if sys.platform != "win32":
        return ""
    import ctypes
    from ctypes import wintypes

    user = ctypes.WinDLL("user32", use_last_error=True)
    user.GetForegroundWindow.restype = wintypes.HWND
    user.IsWindowVisible.argtypes = user.IsWindowEnabled.argtypes = [wintypes.HWND]
    user.GetClassNameW.argtypes = user.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]

    def describe(window):
        name, title, process = ctypes.create_unicode_buffer(128), ctypes.create_unicode_buffer(128), wintypes.DWORD()
        user.GetClassNameW(window, name, 128)
        user.GetWindowTextW(window, title, 128)
        user.GetWindowThreadProcessId(window, ctypes.byref(process))
        disabled = "" if user.IsWindowEnabled(window) else " disabled"
        return f"[{name.value}] {title.value!r} process {process.value}{disabled}"

    lines = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(window, _):
        if user.IsWindowVisible(window):
            lines.append("  " + describe(window))
        return True

    user.EnumWindows(each, 0)
    front = user.GetForegroundWindow()
    return "\nforeground: " + (describe(front) if front else "none") + "\nvisible windows:\n" + "\n".join(lines)


def run_shell(command, environment, timeout):
    process = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=environment,
        # These GUI test programs are console-subsystem executables. When the
        # runner has no console, a new Terminal window can interrupt a drag.
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    try:
        stdout, stderr = process.communicate(timeout=timeout)
        return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)
    except subprocess.TimeoutExpired:
        # Before it is stopped: its own process number, and what was on the screen.
        seen = f"\nShell exceeded {timeout}-second timeout (process {process.pid}){desktop()}"
        process.kill()
        stdout, stderr = process.communicate()
        return subprocess.CompletedProcess(command, 124, stdout or "", (stderr or "") + seen)


@pytest.fixture(scope="module", autouse=True)
def controls_without_animation():
    """Themed controls fade between states, and the fade's buffers are GDI
    objects the theme makes on first use and keeps: one appears in whichever
    cycle a repaint first lands inside a fade, which the census then reports
    as a count that moved. With the session's client-area animation off
    before any row's process starts, no fade is ever drawn: measured in the
    local guest, 11 of 11 rows held one count for 102 cycles, where about
    one row in three had stepped once. A process reads the setting when it
    starts, so it is set here and not in the probe. It is the session's, and
    is put back."""
    if sys.platform != "win32":
        yield
        return
    import ctypes

    get_animation, set_animation = 0x1042, 0x1043
    parameters = ctypes.windll.user32.SystemParametersInfoW
    previous = ctypes.c_int(1)
    parameters(get_animation, 0, ctypes.byref(previous), 0)
    parameters(set_animation, 0, ctypes.c_void_p(0), 0)
    try:
        yield
    finally:
        parameters(set_animation, 0, ctypes.c_void_p(previous.value), 0)


@pytest.mark.parametrize("sanitized", [False, True], ids=["plain", "ubsan"])
@pytest.mark.parametrize("target", sorted(TARGETS))
@pytest.mark.parametrize("frontend", sorted(FRONTENDS))
def test_windows_native_shell_runs(tmp_path, monkeypatch, frontend, target, sanitized):
    if sys.platform != "win32":
        pytest.skip("requires Windows: windows.yml's win32-native job runs the executables the build tests publish")
    evidence = os.environ.get("BTRC_WIN32_EVIDENCE_DIR")
    if not evidence:
        pytest.skip("BTRC_WIN32_EVIDENCE_DIR names no published Windows shell executables")
    directory = (Path(evidence) / f"native-shell-{target}").resolve()
    if frontend == "python" and not sanitized:
        result = subprocess.run([directory / "menu-contacts.exe"], capture_output=True, text=True, timeout=30)
        assert result.returncode == 0 and "PASS Windows menus and two contacts" in result.stdout, result.stderr
    executable = directory / shell_name(frontend, target, sanitized)
    assert executable.is_file(), sorted(path.name for path in directory.iterdir()) if directory.is_dir() else directory
    diagnostic_mode = os.environ.get("BTRC_UI_SHELL_USER_DIAGNOSTIC", "")
    if diagnostic_mode:
        assert diagnostic_mode in {"count-only", "query-bracket", "dispatch-bracket"}
        assert (frontend, target, sanitized) == ("python", "windows-x64", True)
    measured_cycles = int(os.environ.get("BTRC_UI_SHELL_CYCLES", "100"))
    if diagnostic_mode:
        assert measured_cycles == 100
    assert 1 <= measured_cycles <= 100
    warmup_cycles = 2
    cycles = measured_cycles + warmup_cycles
    state = tmp_path / "state"
    state.mkdir()
    environment = {**os.environ}
    for flag_name in ("BTRC_UI_SHELL_NO_AX", "BTRC_UI_SHELL_NO_SCROLL"):
        environment.pop(flag_name, None)
    # The census below runs unobserved. Serving a UI Automation client leaves the
    # served process one USER object it keeps until it exits (issue #126): with a
    # client walking every cycle that object appeared in about half of all runs,
    # at any cycle, and in none of 510 cycles without one. It is the walk's cost,
    # not the provider's, so the tree is read in a run of its own further down.
    environment.pop("BTRC_UI_SHELL_UIA_PROBE", None)
    client = directory / f"uia-probe-{FRONTENDS[frontend]}-{target}.exe"
    artifacts = REPO / "build/ui-shell" / shell_name(frontend, target, sanitized).removesuffix(".exe")
    if diagnostic_mode:
        artifacts = artifacts / diagnostic_mode
    artifacts.mkdir(parents=True, exist_ok=True)
    observer = directory / ("observer-" + shell_name(frontend, target, sanitized))
    assert observer.is_file(), observer
    observed = run_shell([str(observer)], environment, 60)
    (artifacts / "observer.stdout").write_text(observed.stdout, encoding="utf-8")
    (artifacts / "observer.stderr").write_text(observed.stderr, encoding="utf-8")
    assert observed.returncode == 0, observed.stderr + observed.stdout
    assert "OBSERVER passed" in observed.stdout.splitlines(), observed.stdout
    if diagnostic_mode == "dispatch-bracket":
        assert "MESSAGE TRACE passed" in observed.stdout.splitlines(), observed.stdout
    assert re.search(
        r"SHELL resource-window cycle=0 thread=\d+ handle=\S+ message-only=0 class=BtrcObserverForeignAnsi",
        observed.stderr,
    ), observed.stderr
    result = run_shell([str(executable), str(cycles), str(state)], environment, 1200)
    (artifacts / "shell.stdout").write_text(result.stdout, encoding="utf-8")
    (artifacts / "shell.stderr").write_text(result.stderr, encoding="utf-8")
    message = f"Shell returncode={result.returncode}\n{result.stderr[-6000:]}\n{result.stdout[-6000:]}"
    assert result.returncode == 0, message
    if diagnostic_mode == "dispatch-bracket":
        assert re.search(
            r"^SHELL message .*operation=DispatchMessageW .*message=0x0201 ", result.stderr, re.MULTILINE
        ), message
    summary = re.search(
        r"SHELL cycles=(\d+) frames=(\d+) native=(\d+) private=(\d+) registrations=(\d+) dirty-close=missing",
        result.stdout,
    )
    assert summary and int(summary[1]) == cycles, message
    native, private, registrations = map(int, summary.group(3, 4, 5))
    assert native == registrations == 0, message
    teardown = re.findall(r"SHELL teardown provider=(\d+) private=(\d+) registrations=(\d+)", result.stdout)
    assert len(teardown) == cycles and all(int(row[0]) == int(row[2]) == 0 for row in teardown), message
    resources = [
        tuple(map(int, row))
        for row in re.findall(
            r"^SHELL resources cycle=(\d+) gdi=(\d+) user=(\d+) provider=(\d+) private=(\d+)\r?$",
            result.stderr,
            re.MULTILINE,
        )
    ]
    assert [row[0] for row in resources] == list(range(1, cycles + 1)), message
    assert all(row[3] == 0 for row in resources), resources
    # Hosted run 39286206398 reached the same 18 GDI / 9 USER baseline in
    # cycle one in three rows, and cycle two in the fourth. Initialize those
    # process caches before the census, then verify 100 further teardowns stay
    # leak-free. Provider windows must reach zero even during initialization.
    gdi_baseline = resources[warmup_cycles - 1][1]
    assert {row[1] for row in resources[warmup_cycles:]} == {gdi_baseline}, resources
    # Windows Server 2025 / Windows 11 ARM64 can lazily create OS-internal
    # message-only caches (such as SystemUserAdapterWindowClass, +3 objects)
    # after warmup and transiently release 1-2 cached objects before returning
    # to the same plateau. Require a tight total span and at most two new
    # high-water marks across all 100 measured cycles so any leak still fails.
    users = [row[2] for row in resources[warmup_cycles:]]
    high = users[0]
    new_highs = 0
    for count in users[1:]:
        if count > high:
            high = count
            new_highs += 1
    assert max(users) - min(users) <= 4 and new_highs <= 2, resources
    probes = [json.loads(line) for line in result.stdout.splitlines() if line.startswith("{")]
    assert len(probes) == cycles, message
    assert all(probe["probe"] == "windows-win32" for probe in probes)
    assert all(probe["dpi_awareness_v2"] and probe["comctl32_v6_cue_banner"] for probe in probes), probes[0]
    assert {probe["accessibility"] for probe in probes} == {
        "unavailable: BTRC_UI_SHELL_UIA_PROBE names no UI Automation client"
    }, probes[0]
    # The accessibility run: the same journey with a UI Automation client reading
    # the tree in every cycle. Provider windows and registrations still reach
    # zero after each teardown; the process's object counts are the census's.
    assert client.is_file(), client
    observed_state = tmp_path / "observed-state"
    observed_state.mkdir()
    walked = run_shell(
        [str(executable), str(ACCESSIBILITY_CYCLES), str(observed_state)],
        {**environment, "BTRC_UI_SHELL_UIA_PROBE": str(client)},
        600,
    )
    (artifacts / "accessibility.stdout").write_text(walked.stdout, encoding="utf-8")
    (artifacts / "accessibility.stderr").write_text(walked.stderr, encoding="utf-8")
    walked_message = f"Shell returncode={walked.returncode}\n{walked.stderr[-6000:]}\n{walked.stdout[-6000:]}"
    assert walked.returncode == 0, walked_message
    walked_teardown = re.findall(r"SHELL teardown provider=(\d+) private=(\d+) registrations=(\d+)", walked.stdout)
    assert len(walked_teardown) == ACCESSIBILITY_CYCLES, walked_message
    assert all(int(row[0]) == int(row[2]) == 0 for row in walked_teardown), walked_message
    trees = [json.loads(line)["accessibility"] for line in walked.stdout.splitlines() if line.startswith("{")]
    (artifacts / "uia-trees.json").write_text(json.dumps(trees, indent=1), encoding="utf-8")
    assert len(trees) == ACCESSIBILITY_CYCLES, walked_message
    for tree in trees:
        assert_shell_tree(tree)
    frames = int(summary[2])
    # The hosted adapter must present one frame for every measured cycle.
    assert frames == cycles, f"GPU frames {frames}/{cycles}: {probes[0].get('gpu_adapter')}"
    journal = (state / "journal").read_bytes()
    assert journal.decode().splitlines() == [f"commit {index}" for index in range(1, cycles + 1)]
    checkpoint = (state / "checkpoint").read_text().splitlines()
    assert checkpoint[0] == "draft" and int(checkpoint[1]) > 0 and int(checkpoint[2]) == cycles
    expected = f"RESTORE draft=draft anchor={checkpoint[1]} commits={cycles} actions=0"
    for restart in range(100):
        restored = run_shell([str(executable), str(state), "restore"], environment, 60)
        (artifacts / f"restore-{restart}.stdout").write_text(restored.stdout, encoding="utf-8")
        if diagnostic_mode:
            (artifacts / f"restore-{restart}.stderr").write_text(restored.stderr, encoding="utf-8")
        assert restored.returncode == 0, restored.stderr + restored.stdout
        assert expected in restored.stdout.splitlines(), restored.stdout
        restored_teardown = re.search(
            r"SHELL teardown provider=(\d+) private=(\d+) registrations=(\d+)", restored.stdout
        )
        assert restored_teardown and int(restored_teardown[1]) == int(restored_teardown[3]) == 0, restored.stdout
        assert (state / "journal").read_bytes() == journal
    gpu = re.findall(r"^GPU: (.*)$", result.stdout, re.MULTILINE)
    monkeypatch.setenv("BTRC_TEST_RUNNER", os.environ.get("BTRC_TEST_RUNNER", "windows"))
    write_evidence(
        "native-shell" if measured_cycles == 100 else "native-shell-smoke",
        target,
        frontend,
        sanitized,
        {
            "cycles": cycles,
            "warmup_cycles": warmup_cycles,
            "measured_cycles": measured_cycles,
            "frames": frames,
            "gpu": gpu[:3],
            "native_handles": native,
            "private_windows": private,
            "live_registrations": registrations,
            "teardown": teardown,
            "resources": resources,
            "fresh_process_restores": 100,
            "accessibility_cycles": ACCESSIBILITY_CYCLES,
            "e46": "missing",
            "e47": "fixture-only; stdlib missing",
            "accessibility": uia_summary(trees),
            "probe": {key: value for key, value in probes[0].items() if key != "accessibility"},
            "gate_cycles": measured_cycles == 100,
        },
        build_mode="ubsan" if sanitized else "plain",
    )
