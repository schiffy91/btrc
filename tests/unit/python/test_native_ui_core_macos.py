"""UI2 CoreFoundation source behavior through both compilers and the real SDK."""

import subprocess
import tomllib
from pathlib import Path

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.harness.gui import GUIProviderRoot
from tests.unit.python.native_import_fixtures import apple_environment, run_native_executable
from tests.unit.python.native_import_fixtures import native_compile as native_compile
from tests.unit.python.native_import_fixtures import native_project as native_project


@pytest.mark.macos_gui
@pytest.mark.parametrize("fault", ["delivery", "deadline", "tray"])
def test_callback_failure_returns_from_appkit_run(native_project, native_compile, fault):
    """Inject only the failing operation into a private provider copy. AppKit runs the real callback."""
    source, _, _ = native_project
    package = source.parent.parent
    data = GUIProviderRoot.create(package / "data")
    providers = data / "stdlib/UI/Native"
    if fault == "tray":
        provider = providers / "Tray/MacOS/MacOSTray.btrc"
        operations = {
            "self._commands.ownLoop(true);": "self._commands.ownLoop(true); self._signal.wake();",
            "NSNotificationCenter.defaultCenter().postNotificationName(state._name, null);": 'throw "tray wake failed";',
        }
        message = "tray wake failed"
        setup = 'var app = SystemTray("callback");'
        imports = "import Library.UI.Native.Tray;"
        work = ""
    else:
        provider = providers / "MacOS/MacOSRunLoop.btrc"
        if fault == "delivery":
            operations = {
                "NSNotificationCenter.defaultCenter().postNotificationName(self._name, null);": 'throw "delivery failed";'
            }
            message = "delivery failed"
            setup = "var app = MacOSApplication(); var timer = app.postAfter(0.1, Wake());"
            work = 'class Wake implements IApplicationWork { public void run() { throw "missed callback"; } }'
        else:
            operations = {"!state._closed && !state.requestTurn()": "!state._closed"}
            message = "Native run-loop deadline wake failed"
            # Arm the timer from an AppKit turn so cold NSApplication startup
            # cannot elapse past the deadline before CFRunLoopTimer fires.
            setup = "var app = MacOSApplication(); var arm = Arm(app); app.post(arm);"
            work = (
                'class Wake implements IApplicationWork { public void run() { throw "missed callback"; } }\n'
                "class Arm implements IApplicationWork {\n"
                "    private MacOSApplication _app;\n"
                "    public ICallbackRegistration? timer;\n"
                "    public Arm(MacOSApplication app) { self._app = app; }\n"
                "    public void run() { self.timer = self._app.postAfter(0.25, Wake()); }\n"
                "}"
            )
        imports = (
            "import Library.Interop.Callback;\n"
            "import Library.UI.Native.IApplication;\n"
            "import Library.UI.Native.MacOS.MacOSApplication;"
        )
    code = provider.read_text()
    for original, replacement in operations.items():
        assert code.count(original) == 1
        code = code.replace(original, replacement)
    provider.write_text(code)
    source.write_text(f"""import Library.System.Terminal.Console;
{imports}
{work}
int main() {{
    {setup}
    try {{ app.run(); }} catch (string error) {{
        app.close();
        if (error == "{message}") {{ return 0; }}
        Console.log("unexpected error: " + error);
        return 1;
    }}
    return 2;
}}
""")
    plan = package / "Callback.link.json"
    compiled = native_compile(source, data_root=data, plan_path=plan)
    assert compiled.successful, (compiled.failure, compiled.diagnostics)
    generated = package / "Callback.c"
    generated.write_text(compiled.c_source)
    executable = package / "Callback"
    NativePlanBuilder(
        runner=lambda command, **kwargs: subprocess.run(command, env=apple_environment(), **kwargs)
    ).build(plan_path=plan, generated_c=generated, output=executable, cc="/usr/bin/clang", cxx="/usr/bin/clang++")
    result = subprocess.run(
        [str(executable)],
        env=apple_environment() | {"BTRC_GUI_BACKGROUND": "1"},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.fixture
def ui2_native_project(native_project):
    source, _sdk, _triple = native_project
    manifest = source.parent.parent / "btrc.toml"
    original = manifest.read_text()
    bindings = tomllib.loads(original)["native"]["bindings"]
    assert len(bindings) == 1 and bindings[0]["module"] == "Foundation"
    package_header = original.split("[[native.bindings]]", 1)[0]
    manifest.write_text(
        package_header + '[[native.bindings]]\nmodule = "Foundation"\nheader = "Foundation.h"\n'
        'language = "c"\nstandard = "c11"\nos = ["macos"]\n'
        'symbols = ["CFStringRef", "CFTypeRef", "CFStringCreateWithCString", "kCFStringEncodingUTF8", '
        '"CFRetain", "CFRelease", "CFGetTypeID", "CFStringGetTypeID", "CFRunLoopGetMain", '
        '"CFRunLoopAddCommonMode", "CFRunLoopRunInMode", "kCFRunLoopDefaultMode"]\n'
        'owned-results = ["CFStringCreateWithCString"]\n'
        'borrowed-parameters = ["CFGetTypeID.cf", "CFRunLoopAddCommonMode.mode", "CFRunLoopRunInMode.mode"]\n'
        'static-globals = ["kCFRunLoopDefaultMode"]\n'
        '[native.bindings.resources.CFTypeRef]\nownership = "reference-counted"\n'
        'retain = "CFRetain"\nrelease = "CFRelease"\n'
        '[native.bindings.resources.CFStringRef]\nownership = "reference-counted"\n'
        'retain = "CFRetain"\nrelease = "CFRelease"\n'
        'type-query = "CFGetTypeID"\ntype-tag = "CFStringGetTypeID"\n'
    )
    (source.parent / "Foundation.btrc").write_text("")
    return native_project


@pytest.mark.parametrize("sanitized", [False, True], ids=["plain", "sanitized"])
def test_macos_ui2_common_mode_source(native_project, native_compile, sanitized):
    source, sdk, triple = native_project
    package = source.parent.parent
    manifest = package / "btrc.toml"
    symbols = [
        "CFRunLoopGetMain",
        "CFRunLoopAddCommonMode",
        "CFRunLoopSourceContext",
        "CFRunLoopSourceCreate",
        "CFRunLoopAddSource",
        "CFRunLoopSourceSignal",
        "CFRunLoopWakeUp",
        "CFRunLoopRunInMode",
        "CFRunLoopSourceInvalidate",
        "CFRunLoopSourceIsValid",
        "kCFRunLoopCommonModes",
        "kCFRunLoopDefaultMode",
    ]
    manifest.write_text(
        manifest.read_text().replace("symbols = [", "symbols = [" + "".join(f'"{symbol}", ' for symbol in symbols))
    )
    (source.parent / "Foundation.btrc").write_text("")
    root = Path(__file__).resolve().parents[3]
    source.write_text((root / "tests/native/gui/ui2/probes/macos/UI2MacOSRunLoop.btrc").read_text())
    result = native_compile(source)
    assert result.successful, str(result.failure) + str(result.diagnostics)
    ran = run_native_executable(result.c_source, package, sdk, triple, sanitized)
    assert "PASS: UI2 CoreFoundation common-mode source callbacks and teardown" in ran.stdout


@pytest.mark.parametrize("sanitized", [False, True], ids=["plain", "sanitized"])
@pytest.mark.parametrize(
    ("fixture", "marker"),
    [
        ("UI2MacOSSignal", "PASS: UI2 macOS scoped common-mode wake and worker signal"),
        pytest.param(
            "UI2MacOSFinalRelease",
            "UI2 final release worker entered",
            marks=pytest.mark.macos_gui,
        ),
        pytest.param(
            "UI2MacOSClosedRelease",
            "UI2 closed final release worker entered",
            marks=pytest.mark.macos_gui,
        ),
        pytest.param(
            "UI2MacOSViewInput",
            "PASS: UI2 macOS pointer admission follows effective eligibility",
            marks=pytest.mark.macos_gui,
        ),
        pytest.param(
            "UI2MacOSButtonState",
            "PASS: UI2 macOS eligibility loss retires pending native button actions",
            marks=pytest.mark.macos_gui,
        ),
        pytest.param(
            "UI2MacOSButtonCloseFailure",
            "PASS: native button cleanup completed around button receiver cleanup failed",
            marks=pytest.mark.macos_gui,
        ),
        (
            "UI2MacOSViewState",
            "PASS: UI2 macOS native view state subtree eligibility and deferred observations",
        ),
        (
            "UI2MacOSNativeSettlement",
            "PASS: UI2 macOS native settlements defer coalesce and drain with contained errors",
        ),
        (
            "UI2MacOSDetachFault",
            "PASS: UI2 macOS detach failures retain actual attachment ownership",
        ),
        pytest.param(
            "UI2MacOSContainer",
            "PASS: UI2 macOS container batches preserve order ownership and marked editing",
            marks=pytest.mark.macos_gui,
        ),
        pytest.param(
            "UI2MacOSViewOrder",
            "PASS: UI2 macOS native reorder preserves the active editor and marked text",
            marks=pytest.mark.macos_gui,
        ),
        (
            "UI2MacOSPublisher",
            "PASS: UI2 macOS worker publication and cancellation drain",
        ),
        (
            "UI2MacOSExecutor",
            "PASS: UI2 macOS executor worker delivery timers suspension and callback drain",
        ),
        (
            "UI2MacOSScheduler",
            "PASS: UI2 macOS scheduled work uses common-mode deadlines and later turns",
        ),
        pytest.param(
            "UI2MacOSApplicationHost",
            "PASS: UI2 macOS host attachment preserves delegate and drains application work",
            marks=pytest.mark.macos_gui,
        ),
        pytest.param(
            "UI2MacOSHostFailure",
            "PASS: UI2 macOS host failure ownership drains without losing failure",
            marks=pytest.mark.macos_gui,
        ),
        pytest.param(
            "UI2MacOSApplicationQuit",
            "PASS: UI2 macOS native application quit cancels and retries before shutdown",
            marks=pytest.mark.macos_gui,
        ),
        pytest.param(
            "UI2MacOSApplicationPublisher",
            "PASS: UI2 macOS application worker publication and shutdown",
            marks=pytest.mark.macos_gui,
        ),
    ],
)
def test_macos_ui2_scoped_worker_signal(
    ui2_native_project, native_compile, gui_provider_root, sanitized, fixture, marker
):
    source, _sdk, _triple = ui2_native_project
    package = source.parent.parent
    manifest = package / "btrc.toml"
    root = Path(__file__).resolve().parents[3]
    source.write_text((root / "tests/native/gui/ui2/probes/macos" / f"{fixture}.btrc").read_text())
    if fixture == "UI2MacOSContainer":
        source.write_text(source.read_text().replace("../../PendingImageGate.btrc", "PendingImageGate.btrc"))
        (source.parent / "PendingImageGate.btrc").write_text(
            (root / "tests/native/gui/ui2/PendingImageGate.btrc").read_text()
        )
    if fixture in {
        "UI2MacOSButtonState",
        "UI2MacOSButtonCloseFailure",
        "UI2MacOSViewInput",
        "UI2MacOSFinalRelease",
        "UI2MacOSClosedRelease",
    }:
        (package / "Application.h").write_text("#import <AppKit/AppKit.h>\n")
        manifest.write_text(
            manifest.read_text() + '\n[[native.bindings]]\nmodule = "Main"\nheader = "Application.h"\n'
            'language = "objective-c"\nstandard = "c11"\nos = ["macos"]\n'
            'symbols = ["+[NSApplication sharedApplication]"'
            + (
                ', "+[NSWindow new]", "-[NSWindow setReleasedWhenClosed:]", "-[NSWindow setContentSize:]", '
                '"-[NSWindow setContentView:]", "-[NSWindow windowNumber]", "-[NSWindow close]", '
                '"+[NSEvent mouseEventWithType:location:modifierFlags:timestamp:windowNumber:context:eventNumber:clickCount:pressure:]", "NSEventTypeLeftMouseDown"'
                if fixture == "UI2MacOSViewInput"
                else ""
            )
            + "]\n"
        )
    if fixture in {"UI2MacOSButtonState", "UI2MacOSButtonCloseFailure"}:
        for suffix in ("h", "m"):
            name = f"UI2MacOSButtonState.{suffix}"
            (package / name).write_text((root / "tests/native/gui/ui2/probes/macos" / name).read_text())
        manifest.write_text(
            manifest.read_text() + '\n[[native.bindings]]\nmodule = "Main"\nheader = "UI2MacOSButtonState.h"\n'
            'language = "objective-c"\nstandard = "c11"\nos = ["macos"]\n'
            'symbols = ["+[BTRCUI2ButtonProbe exercise:mode:]", "+[BTRCUI2ButtonProbe newManualButton]", "+[BTRCUI2ButtonProbe manualLiveCount]", "+[BTRCUI2ButtonProbe hasTarget:]", "+[BTRCUI2ButtonProbe fire:]"]\n'
            '[[native.sources]]\npath = "UI2MacOSButtonState.m"\nlanguage = "objective-c"\nstandard = "c11"\n'
        )
    if fixture in {"UI2MacOSDetachFault", "UI2MacOSViewOrder", "UI2MacOSContainer"}:
        for suffix in ("h", "m"):
            name = f"{fixture}.{suffix}"
            (package / name).write_text((root / "tests/native/gui/ui2/probes/macos" / name).read_text())
        methods = (
            ["+[BTRCUI2DetachFault armView:after:]"]
            if fixture == "UI2MacOSDetachFault"
            else [
                "+[BTRCUI2ViewOrder new]",
                "-[BTRCUI2ViewOrder parentView]",
                "-[BTRCUI2ViewOrder childView]",
                "-[BTRCUI2ViewOrder siblingView]",
                "-[BTRCUI2ViewOrder verifyChildFirst:]",
                "-[BTRCUI2ViewOrder finish]",
            ]
        )
        if fixture == "UI2MacOSContainer":
            methods = [
                "+[BTRCUI2ContainerProbe prepare]",
                "+[BTRCUI2ContainerProbe new]",
                "-[BTRCUI2ContainerProbe field]",
                "-[BTRCUI2ContainerProbe begin:]",
                "-[BTRCUI2ContainerProbe verifyFieldFirst:]",
                "+[BTRCUI2ContainerProbe imageView:red:]",
                "-[BTRCUI2ContainerProbe finish]",
            ]
        manifest.write_text(
            manifest.read_text() + f'\n[[native.bindings]]\nmodule = "Main"\nheader = "{fixture}.h"\n'
            'language = "objective-c"\nstandard = "c11"\nos = ["macos"]\n'
            + "symbols = ["
            + ", ".join(f'"{method}"' for method in methods)
            + "]\n"
            + f'[[native.sources]]\npath = "{fixture}.m"\nlanguage = "objective-c"\nstandard = "c11"\n'
        )
    if fixture in {"UI2MacOSApplicationHost", "UI2MacOSApplicationQuit"}:
        for suffix in ("h", "m"):
            name = f"{fixture}.{suffix}"
            (package / name).write_text((root / "tests/native/gui/ui2/probes/macos" / name).read_text())
        symbol = "btrcUI2ApplicationDelegate" if fixture == "UI2MacOSApplicationHost" else "btrcUI2RequestNativeQuit"
        manifest.write_text(
            manifest.read_text() + f'\n[[native.bindings]]\nmodule = "Main"\nheader = "{fixture}.h"\n'
            'language = "c"\nstandard = "c11"\nos = ["macos"]\n'
            f'symbols = ["{symbol}"]\n'
            f'[[native.sources]]\npath = "{fixture}.m"\nlanguage = "objective-c"\nstandard = "c11"\n'
        )
    if fixture in {"UI2MacOSWindow", "UI2MacOSApplicationQuit"}:
        cancel_probe = root / "tests/native/gui/ui2/probes/macos"
        (source.parent / "UI2MacOSCancelState.btrc").write_text((cancel_probe / "UI2MacOSCancelState.btrc").read_text())
        for suffix in ("h", "m"):
            name = f"UI2MacOSCancelState.{suffix}"
            (package / name).write_text((cancel_probe / name).read_text())
        manifest.write_text(
            manifest.read_text()
            + '\n[[native.bindings]]\nmodule = "UI2MacOSCancelState"\nheader = "UI2MacOSCancelState.h"\n'
            'language = "objective-c"\nstandard = "c11"\nos = ["macos"]\n'
            'symbols = ["+[BTRCUI2CancelState prepareHost]", "+[BTRCUI2CancelState new]", '
            '"-[BTRCUI2CancelState begin:field:scroll:child:]", "-[BTRCUI2CancelState unchanged]", '
            '"-[BTRCUI2CancelState continueInput]", "-[BTRCUI2CancelState continued]", '
            '"-[BTRCUI2CancelState finish]"]\n'
            '[[native.sources]]\npath = "UI2MacOSCancelState.m"\nlanguage = "objective-c"\nstandard = "c11"\n'
        )
    (source.parent / "PublisherChecks.btrc").write_text(
        (root / "tests/native/gui/ui2/PublisherChecks.btrc").read_text()
    )
    plan = package / "Signal.link.json"
    result = native_compile(source, data_root=gui_provider_root, plan_path=plan)
    assert result.successful, str(result.failure) + str(result.diagnostics)
    generated = package / "Signal.c"
    generated.write_text(result.c_source)
    executable = package / "Signal"

    def runner(command, **kwargs):
        flags = ["-O1"] if Path(command[0]).name in {"clang", "clang++"} else []
        if flags and sanitized:
            flags += ["-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-fno-omit-frame-pointer"]
        return subprocess.run([command[0], *flags, *command[1:]], env=apple_environment(), **kwargs)

    NativePlanBuilder(runner=runner).build(
        plan_path=plan, generated_c=generated, output=executable, cc="/usr/bin/clang", cxx="/usr/bin/clang++"
    )
    repeated = fixture in {
        "UI2MacOSContainer",
        "UI2MacOSWindow",
        "UI2MacOSApplicationQuit",
        "UI2MacOSExecutor",
        "UI2MacOSApplicationHost",
    }
    ran = subprocess.run(
        [str(executable)],
        env=apple_environment() | {"BTRC_GUI_BACKGROUND": "1"},
        capture_output=True,
        text=True,
        timeout=180 if repeated else 30,
    )
    if fixture in {"UI2MacOSFinalRelease", "UI2MacOSClosedRelease"}:
        assert ran.returncode == -6, ran.stdout + ran.stderr
        assert "Callback scope destruction requires its creating thread" in ran.stderr
        assert "UI2 final release unexpectedly returned" not in ran.stdout
    elif fixture == "UI2MacOSButtonCloseFailure":
        assert (ran.returncode, ran.stderr) == (
            1,
            "Unhandled exception: button receiver cleanup failed\n",
        )
        assert marker not in ran.stdout
        return
    else:
        assert ran.returncode == 0, ran.stdout + ran.stderr
    assert marker in ran.stdout
    if repeated:
        assert ran.stdout.splitlines().count(f"UI2 acceptance {fixture} cycles=100") == 1
    if fixture == "UI2MacOSContainer":
        assert (
            ran.stdout.splitlines().count(
                "UI2_E29 pending_image cycles=100 commit=34 rollback_before=33 rollback_after=33 late_closed=100"
            )
            == 1
        )
    cancel_routes = {
        "UI2MacOSWindow": ("program-close", "native-close"),
        "UI2MacOSApplicationQuit": ("native-quit",),
    }
    for route in cancel_routes.get(fixture, ()):
        assert ran.stdout.splitlines().count(f"UI2 E46 {route} cancel state cycles=100") == 1


@pytest.mark.parametrize("module", ["MacOSViewInput", "MacOSComposedCapture"])
def test_macos_ui2_provider_native_bindings(native_project, native_compile, gui_provider_root, module):
    source, _sdk, _triple = native_project
    source.write_text(f"import Library.UI.Native.MacOS.{module};\nint main() {{ return 0; }}\n")
    result = native_compile(source, data_root=gui_provider_root)
    assert result.successful, str(result.failure) + str(result.diagnostics)


@pytest.mark.parametrize("sanitized", [False, True], ids=["plain", "sanitized"])
def test_macos_cancel_state_document_anchor(native_project, sanitized):
    source, sdk, triple = native_project
    package = source.parent.parent
    probe = Path(__file__).resolve().parents[3] / "tests/native/gui/ui2/probes/macos"
    harness = package / "CancelAnchor.m"
    harness.write_text(
        """#include "UI2MacOSCancelState.m"
int main(void) {
    NSPoint expected = NSMakePoint(50, 60);
    NSRect document = NSMakeRect(0, 0, 400, 400);
    NSRect overlay = NSMakeRect(50, 240, 200, 100);
    NSRect legacy = NSMakeRect(50, 255, 185, 85);
    assert(!NSEqualPoints(overlay.origin, legacy.origin));
    assert(NSEqualPoints([BTRCUI2CancelState documentAnchorForClipBounds:overlay documentFrame:document flipped:NO], expected));
    assert(NSEqualPoints([BTRCUI2CancelState documentAnchorForClipBounds:legacy documentFrame:document flipped:NO], expected));

    NSRect translated = NSMakeRect(10, 20, 400, 400);
    NSRect bounds = NSMakeRect(60, 275, 185, 85);
    assert(NSEqualPoints([BTRCUI2CancelState documentAnchorForClipBounds:bounds documentFrame:translated flipped:NO], expected));
    bounds.origin.y -= 10;
    assert(!NSEqualPoints([BTRCUI2CancelState documentAnchorForClipBounds:bounds documentFrame:translated flipped:NO], expected));
    assert(NSEqualPoints([BTRCUI2CancelState documentAnchorForClipBounds:bounds documentFrame:translated flipped:NO], NSMakePoint(50, 70)));
    bounds.origin.x += 1;
    assert(!NSEqualPoints([BTRCUI2CancelState documentAnchorForClipBounds:bounds documentFrame:translated flipped:NO], NSMakePoint(50, 70)));

    NSRect flipped = NSMakeRect(60, 80, 200, 100);
    assert(NSEqualPoints([BTRCUI2CancelState documentAnchorForClipBounds:flipped documentFrame:translated flipped:YES], expected));
    flipped.size = NSMakeSize(185, 85);
    assert(NSEqualPoints([BTRCUI2CancelState documentAnchorForClipBounds:flipped documentFrame:translated flipped:YES], expected));
    flipped.origin.y += 10;
    assert(NSEqualPoints([BTRCUI2CancelState documentAnchorForClipBounds:flipped documentFrame:translated flipped:YES], NSMakePoint(50, 70)));
    assert(!NSEqualPoints([BTRCUI2CancelState documentAnchorForClipBounds:flipped documentFrame:translated flipped:YES], expected));
    return 0;
}
"""
    )
    executable = package / "CancelAnchor"
    flags = ["-O1", "-g", "-fsanitize=address,undefined"] if sanitized else ["-O2"]
    built = subprocess.run(
        [
            "/usr/bin/clang",
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            *flags,
            "-isysroot",
            sdk,
            "-target",
            triple,
            "-I",
            str(probe),
            str(harness),
            "-framework",
            "AppKit",
            "-o",
            str(executable),
        ],
        env=apple_environment(),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert built.returncode == 0, built.stdout + built.stderr
    ran = subprocess.run([str(executable)], env=apple_environment(), capture_output=True, text=True, timeout=10)
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert "ERROR: AddressSanitizer" not in ran.stderr
    assert "runtime error:" not in ran.stderr
