"""Native Metal devices, cross-process frames, and owned layer descriptors."""

import shutil
import subprocess
from pathlib import Path

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.unit.python.native_import_fixtures import REPO, apple_environment
from tests.unit.python.native_import_fixtures import native_compile as native_compile
from tests.unit.python.native_import_fixtures import native_project as native_project


@pytest.mark.macos_gui
def test_metal_shared_frame_crosses_processes_and_reaches_a_drawable(native_project, native_compile):
    source, _sdk, _triple = native_project
    root = source.parent.parent / "shared-frame"
    shutil.copytree(REPO / "tests/native/gui/shared_frame/macos", root)
    plan = root / "Program.link.json"
    compiled = native_compile(root / "Main.btrc", plan_path=plan)
    assert compiled.successful, str(compiled.failure) + "\n" + "\n".join(str(item) for item in compiled.diagnostics)
    generated = root / "Program.c"
    generated.write_text(compiled.c_source)
    executable = root / "Program"

    def runner(command, **kwargs):
        return subprocess.run(command, env=apple_environment(), **kwargs)

    NativePlanBuilder(runner=runner).build(
        plan_path=plan, generated_c=generated, output=executable, cc="/usr/bin/clang", cxx="/usr/bin/clang++"
    )
    result = subprocess.run(
        [str(executable)],
        cwd=root,
        env={**apple_environment(), "BTRC_GUI_BACKGROUND": "1"},
        capture_output=True,
        text=True,
        timeout=45,
    )
    assert result.returncode == 0, result.stderr
    assert "Presented 64 cross-process Metal frames" in result.stdout


def test_packaged_gpu_dependency_uses_typed_headers_and_link_plan(native_project, native_compile):
    source, _sdk, _triple = native_project
    root = source.parent.parent
    (root / "Foundation.h").write_text(
        "#include <btrc_gpu_driver.h>\n"
        "static inline BtrcGpuDevice *probeOpen(void) { BtrcGpuDeviceDescriptor d = {0}; "
        "d.backend = BTRC_GPU_BACKEND_METAL; d.deviceIndex = -1; BtrcGpuError e = {0}; return btrc_gpu_device_open(&d, &e); }\n"
        "static inline unsigned probeBackend(BtrcGpuDevice *d) { BtrcGpuDeviceInfo i = {0}; btrc_gpu_device_info(d, &i); return i.backend; }\n"
    )
    (root / "src/Foundation.btrc").write_text("")
    (root / "btrc.toml").write_text(
        'manifest-version = 1\n[package]\nname = "gpuDependency"\n'
        '[[native.bindings]]\nmodule = "Foundation"\nheader = "Foundation.h"\nlanguage = "c"\nstandard = "c11"\n'
        'symbols = ["probeOpen", "probeBackend", "btrc_gpu_device_close", "BTRC_GPU_BACKEND_METAL"]\n'
        '[[native.pkg-config]]\nname = "btrc-gpu"\nmodules = ["Foundation"]\nos = ["macos"]\n'
    )
    source.write_text(
        "import ./Foundation.btrc;\nint main() { var d = probeOpen(); if (d == null) { return 1; } "
        "assert(probeBackend(d) == (uint)BTRC_GPU_BACKEND_METAL); btrc_gpu_device_close(d); return 0; }\n"
    )
    plan = root / "Program.link.json"
    compiled = native_compile(source, plan_path=plan)
    assert compiled.successful, (compiled.failure, compiled.diagnostics)
    generated = root / "Program.c"
    generated.write_text(compiled.c_source)
    executable = root / "Program"
    NativePlanBuilder().build(
        plan_path=plan, generated_c=generated, output=executable, cc="/usr/bin/clang", cxx="/usr/bin/clang++"
    )
    completed = subprocess.run([str(executable)], capture_output=True, text=True, timeout=30)
    assert completed.returncode == 0, completed.stderr


@pytest.mark.parametrize("sanitize", [False, True])
@pytest.mark.parametrize("imports_layer", [False, True])
def test_owned_gpu_descriptor_retains_nested_layer(native_project, native_compile, sanitize, imports_layer):
    source, _sdk, _triple = native_project
    root = source.parent.parent
    (root / "Surface.h").write_text(
        """#include <btrc_gpu_driver.h>
typedef struct MetalSource { void *layer; } MetalSource;
typedef struct SurfaceOptions { MetalSource const *source; } SurfaceOptions;
static inline BtrcGpuDevice *probeOpen(void) {
    BtrcGpuDeviceDescriptor desc = { .backend = BTRC_GPU_BACKEND_METAL, .deviceIndex = -1 };
    BtrcGpuError error = {0};
    return btrc_gpu_device_open(&desc, &error);
}
static inline BtrcGpuSurface *probeCreate(BtrcGpuDevice *device, SurfaceOptions const *input) {
    BtrcGpuSurfaceSource source = { .kind = BTRC_GPU_SURFACE_METAL_LAYER, .first = input->source->layer };
    BtrcGpuError error = {0};
    return btrc_gpu_surface_create(device, &source, &error);
}
""",
        encoding="utf-8",
    )
    (root / "Layer.h").write_text(
        "#import <QuartzCore/QuartzCore.h>\n@interface LayerProbe : NSObject\n"
        "+ (void)watch:(CAMetalLayer* _Nonnull)layer;\n+ (BOOL)alive;\n@end\n",
        encoding="utf-8",
    )
    (root / "Layer.m").write_text(
        '#import "Layer.h"\nstatic __weak CAMetalLayer* observedLayer;\n@implementation LayerProbe\n'
        "+ (void)watch:(CAMetalLayer*)layer { observedLayer = layer; }\n"
        "+ (BOOL)alive { return observedLayer != nil; }\n@end\n",
        encoding="utf-8",
    )
    (source.parent / "NativeLayer.btrc").write_text("// Selected native object API.\n", encoding="utf-8")
    (source.parent / "NativeSurface.btrc").write_text(
        "import ./NativeLayer.btrc;\n" if imports_layer else "// Missing input field dependency.\n", encoding="utf-8"
    )
    (root / "btrc.toml").write_text(
        'manifest-version = 1\n[package]\nname = "ownedSurface"\n'
        '[[native.bindings]]\nmodule = "NativeLayer"\nheader = "Layer.h"\nlanguage = "objective-c"\nstandard = "c11"\n'
        'symbols = ["+[CAMetalLayer layer]", "+[CATransaction flush]", "+[LayerProbe watch:]", "+[LayerProbe alive]"]\n'
        '[[native.bindings]]\nmodule = "NativeSurface"\nheader = "Surface.h"\nlanguage = "c"\nstandard = "c11"\n'
        'symbols = ["probeOpen", "probeCreate", "btrc_gpu_surface_destroy", "btrc_gpu_device_close", "SurfaceOptions", "MetalSource"]\n'
        'owned-records = ["SurfaceOptions", "MetalSource"]\n'
        'record-inputs = ["probeCreate.input"]\n'
        '[native.bindings.object-fields]\n"MetalSource.layer" = "CAMetalLayer"\n'
        '"SurfaceOptions.source" = "MetalSource?"\n'
        '[[native.sources]]\npath = "Layer.m"\nlanguage = "objective-c"\nstandard = "c11"\n'
        '[[native.frameworks]]\nname = "QuartzCore"\n[[native.frameworks]]\nname = "Foundation"\n'
        '[[native.pkg-config]]\nname = "btrc-gpu"\nmodules = ["NativeSurface"]\nos = ["macos"]\n',
        encoding="utf-8",
    )
    source.write_text(
        "import ./NativeLayer.btrc;\nimport ./NativeSurface.btrc;\nint main() {\n"
        "\tvar descriptor = SurfaceOptionsInput();\n\t{\n"
        "\t\tvar metal = MetalSourceInput();\n\t\t{\n"
        "\t\t\tvar layer = CAMetalLayer.layer(); if (layer == null) { return 1; }\n"
        "\t\t\tmetal.layer = layer; LayerProbe.watch(layer);\n\t\t}\n"
        "\t\tif (!LayerProbe.alive()) { return 2; }\n"
        "\t\tdescriptor.source = metal;\n\t}\n"
        "\tif (!LayerProbe.alive()) { return 3; }\n"
        "\tvar device = probeOpen(); if (device == null) { return 4; }\n\tvar surface = probeCreate(device, descriptor); if (surface == null) { return 5; }\n"
        "\trelease descriptor;\n\tif (!LayerProbe.alive()) { return 6; }\n"
        "\tbtrc_gpu_surface_destroy(surface); btrc_gpu_device_close(device); CATransaction.flush();\n"
        "\tif (LayerProbe.alive()) { return 7; }\n\treturn 0;\n}\n",
        encoding="utf-8",
    )
    plan = root / "Program.link.json"
    compiled = native_compile(source, plan_path=plan)
    if not imports_layer:
        assert not compiled.successful and not compiled.c_source
        assert "does not import" in str(compiled.failure)
        return
    assert compiled.successful, (compiled.failure, compiled.diagnostics)
    generated = root / "Program.c"
    generated.write_text(compiled.c_source, encoding="utf-8")

    def run(command, **kwargs):
        flags = (
            ["-O2", *(["-fsanitize=address,undefined", "-fno-sanitize-recover=all"] if sanitize else [])]
            if Path(command[0]).name in {"clang", "clang++"}
            else []
        )
        if "objective-c" in command:
            flags.append("-fobjc-arc")
        return subprocess.run([command[0], *flags, *command[1:]], env=apple_environment(), **kwargs)

    executable = root / "Program"
    NativePlanBuilder(runner=run).build(
        plan_path=plan, generated_c=generated, output=executable, cc="/usr/bin/clang", cxx="/usr/bin/clang++"
    )
    completed = subprocess.run([str(executable)], env=apple_environment(), capture_output=True, text=True, timeout=30)
    assert completed.returncode == 0, completed.stderr
    assert not completed.stderr
