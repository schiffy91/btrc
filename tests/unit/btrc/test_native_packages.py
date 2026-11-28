"""Self-hosted parity for recursive packages and native link plans."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from src.compiler.python.frontend.packages import PackageTarget
from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.harness.c_toolchains import HOST_C_COMPILERS
from tests.harness.native_targets import cross_target_environment, plan_target
from tests.harness.process_limits import RUN_TIMEOUT, TRANSPILE_TIMEOUT

REPO = Path(__file__).resolve().parents[3]
EXAMPLE = REPO / "tests/fixtures/native-package"


def _environment() -> dict[str, str]:
    return {**os.environ, "BTRC_HOME": str(REPO / "src")}


def _host_target() -> str:
    """The target both compilers select when no --target is given."""

    target = PackageTarget.parse(None)
    return f"{target.operating_system}-{target.architecture}"


def test_stdlib_native_headers_infer_the_host_target_without_project_manifest(immutable_btrcc, tmp_path):
    source = tmp_path / "Main.btrc"
    source.write_text("import Library.System.Concurrency;\nint main() { return 0; }\n", encoding="utf-8")
    outputs = []
    for target in ((), ("--target", _host_target())):
        result = subprocess.run(
            [str(immutable_btrcc), "--strict-imports", "--no-cache", *target, str(source)],
            cwd=REPO,
            env=_environment(),
            capture_output=True,
            text=True,
            timeout=TRANSPILE_TIMEOUT,
        )
        assert result.returncode == 0, result.stderr
        outputs.append(result.stdout)
    assert outputs[0] == outputs[1]


def _reference(
    source: Path,
    generated: Path,
    plan: Path | None = None,
    *,
    target: str = "linux-x64",
    environment: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    command = [
        sys.executable,
        "-m",
        "src.compiler.python.main",
        "--no-stdlib",
        "--no-cache",
        "--target",
        target,
    ]
    if plan is not None:
        command.extend(("--emit-link-plan", str(plan)))
    command.extend((str(source), "-o", str(generated)))
    return subprocess.run(
        command, cwd=REPO, capture_output=True, text=True, env=environment or _environment(), timeout=TRANSPILE_TIMEOUT
    )


def _selfhost(
    compiler: Path,
    source: Path,
    plan: Path | None = None,
    *,
    target: str = "linux-x64",
    environment: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    command = [str(compiler), "--no-stdlib", "--target", target]
    if plan is not None:
        command.extend(("--emit-link-plan", str(plan)))
    command.append(str(source))
    return subprocess.run(
        command, cwd=REPO, capture_output=True, text=True, env=environment or _environment(), timeout=TRANSPILE_TIMEOUT
    )


def _manifest(path: Path, name: str, dependencies: str = "", native: str = "") -> None:
    path.mkdir(parents=True, exist_ok=True)
    (path / "btrc.toml").write_text(
        f'manifest-version = 1\n\n[package]\nname = "{name}"\n{dependencies}{native}',
        encoding="utf-8",
    )
    (path / "src").mkdir(exist_ok=True)


_BINDING = (
    '\n[[native.bindings]]\nmodule = "Api"\nheader = "Native.h"\n'
    'language = "c"\nstandard = "c11"\nsymbols = ["measure"]\n'
)


def _binding_source(root: Path, declaration: str, imported: bool = False) -> Path:
    _manifest(root, "bindings", native=declaration)
    (root / "Native.h").write_text("long measure(const char *text);\n", encoding="utf-8")
    (root / "src/Api.btrc").write_text("// Native wrapper module.\n", encoding="utf-8")
    source = root / "src/Main.btrc"
    source.write_text(("import ./Api.btrc;\n" if imported else "") + "int main() { return 0; }\n", encoding="utf-8")
    return source


@pytest.mark.parametrize(
    ("mutation", "diagnostic"),
    [
        ("valid", ""),
        ("shared-hooks", ""),
        ("unique", "must not declare retain"),
        ("unique-valid", ""),
        ("unselected", "selected functions"),
        ("same-operation", "distinct"),
        ("unknown-field", "unexpected"),
        ("reserved", "reserved"),
        ("missing-release", "release"),
        ("empty-resource", "ownership"),
    ],
)
def test_resource_binding_validation_has_frontend_parity(semantic_btrcc, tmp_path, mutation, diagnostic):
    binding = _BINDING.replace(
        '["measure"]', '["WidgetRef", "WidgetCreate", "WidgetRead", "WidgetRetain", "WidgetRelease"]'
    ) + (
        'owned-results = ["WidgetCreate"]\nborrowed-parameters = ["WidgetRead.widget"]\n'
        '[native.bindings.resources.WidgetRef]\nownership = "reference-counted"\n'
        'retain = "WidgetRetain"\nrelease = "WidgetRelease"\n'
    )
    if mutation == "shared-hooks":
        binding = binding.replace('["WidgetRef",', '["OtherRef", "WidgetRef",')
        binding += (
            '[native.bindings.resources.OtherRef]\nownership = "reference-counted"\n'
            'retain = "WidgetRetain"\nrelease = "WidgetRelease"\n'
        )
    elif mutation == "unique":
        binding = binding.replace('ownership = "reference-counted"', 'ownership = "unique"')
    elif mutation == "unique-valid":
        binding = binding.replace('ownership = "reference-counted"', 'ownership = "unique"').replace(
            'retain = "WidgetRetain"\n', ""
        )
    elif mutation == "unselected":
        binding = binding.replace('retain = "WidgetRetain"', 'retain = "Unknown"')
    elif mutation == "same-operation":
        binding = binding.replace('release = "WidgetRelease"', 'release = "WidgetRetain"')
    elif mutation == "unknown-field":
        binding += 'cleanup = "arbitrary code"\n'
    elif mutation == "reserved":
        binding = binding.replace('owned-results = ["WidgetCreate"]', 'owned-results = ["WidgetRelease"]')
    elif mutation == "missing-release":
        binding = binding.replace('release = "WidgetRelease"\n', "")
    elif mutation == "empty-resource":
        binding = binding.split("ownership =")[0]
    source = _binding_source(tmp_path, binding)
    for result in (_reference(source, tmp_path / "Reference.c"), _selfhost(semantic_btrcc, source)):
        assert (result.returncode == 0) == (not diagnostic), result.stderr
        if diagnostic:
            assert diagnostic in result.stderr


@pytest.mark.parametrize(
    ("target", "imported", "selected"),
    [("linux-x86_64", True, False), ("macos-aarch64", False, False), ("macos-aarch64", True, True)],
)
def test_native_binding_selection_has_frontend_parity(
    semantic_btrcc: Path, tmp_path: Path, target, imported, selected, monkeypatch
):
    # This case exercises an unconfigured compiler, independently of the
    # enabled SDK consumer tests running in the same environment.
    monkeypatch.delenv("BTRC_NATIVE_HEADER_READER", raising=False)
    source = _binding_source(tmp_path, _BINDING + 'os = ["macos"]\n', imported)
    reference_plan = tmp_path / "reference.json"
    selfhost_plan = tmp_path / "selfhost.json"
    reference = _reference(source, tmp_path / "reference.c", reference_plan, target=target)
    selfhost = _selfhost(semantic_btrcc, source, selfhost_plan, target=target)
    for result in (reference, selfhost):
        if selected:
            assert result.returncode != 0
            assert "requires BTRC_NATIVE_HEADER_READER" in result.stderr
            assert str(tmp_path / "src/Api.btrc") in result.stderr
        else:
            assert result.returncode == 0, result.stderr
    if selected:
        assert not reference_plan.exists() and not selfhost_plan.exists()
        assert selfhost.stdout == ""
    else:
        assert reference_plan.read_bytes() == selfhost_plan.read_bytes()


@pytest.mark.parametrize(
    ("before", "after", "message"),
    [
        ('module = "Api"', 'module = "Missing"', "unknown module"),
        ('module = "Api"', 'module = "../Api"', "dotted module name"),
        ('header = "Native.h"', 'header = "/Native.h"', "package-relative"),
        ('symbols = ["measure"]', "symbols = []", "non-empty array"),
        ('symbols = ["measure"]', 'symbols = ["measure", "measure"]', "duplicate value"),
        ('symbols = ["measure"]', 'symbols = ["ns::"]', "qualified native names"),
        ('symbols = ["measure"]', 'symbols = ["ns:::measure"]', "qualified native names"),
        ('header = "Native.h"', 'header = "Native.h"\ncflags = "-DGUESS_ABI"', "unexpected field"),
    ],
)
def test_native_binding_rejections_have_frontend_parity(semantic_btrcc: Path, tmp_path: Path, before, after, message):
    source = _binding_source(tmp_path, _BINDING.replace(before, after))
    for result in (_reference(source, tmp_path / "reference.c"), _selfhost(semantic_btrcc, source)):
        assert result.returncode != 0
        assert message in result.stderr


@pytest.mark.parametrize(
    "language, symbol, accepted",
    [
        ("objective-c", "+[NSThread isMainThread]", True),
        ("objective-c", "-[NSString compare:options:]", True),
        ("objective-c++", "+[Probe value]", True),
        ("c", "+[Probe value]", False),
        ("objective-c", "+[Probe value:trailing]", False),
        ("objective-c", "+[Probe value::]", False),
        ("objective-c", "+[Probe  value]", False),
        ("objective-c", "+[Probe value];abort()", False),
        ("objective-c", "+[Probe ]", False),
    ],
)
def test_objective_c_selector_manifest_has_frontend_parity(semantic_btrcc, tmp_path, language, symbol, accepted):
    binding = _BINDING.replace('language = "c"', f'language = "{language}"').replace(
        '["measure"]', json.dumps([symbol])
    )
    if language == "objective-c++":
        binding = binding.replace('standard = "c11"', 'standard = "c++17"')
    source = _binding_source(tmp_path, binding)
    reference = _reference(source, tmp_path / "Reference.c")
    selfhost = _selfhost(semantic_btrcc, source)
    assert (reference.returncode == 0) == accepted, reference.stderr
    assert (selfhost.returncode == 0) == accepted, selfhost.stderr
    if not accepted:
        assert "qualified native names" in reference.stderr
        assert "qualified native names" in selfhost.stderr


def test_native_binding_provider_overlap_has_frontend_parity(semantic_btrcc: Path, tmp_path: Path):
    source = _binding_source(tmp_path, _BINDING + 'os = ["macos"]\n' + _BINDING + 'os = ["linux"]\n')
    for result in (_reference(source, tmp_path / "reference.c"), _selfhost(semantic_btrcc, source)):
        assert result.returncode == 0, result.stderr
    _manifest(tmp_path, "bindings", native=_BINDING + 'arch = ["aarch64"]\n' + _BINDING)
    for result in (_reference(source, tmp_path / "reference.c"), _selfhost(semantic_btrcc, source)):
        assert result.returncode != 0
        assert "overlaps a native binding" in result.stderr


def _assert_strict_c_program(generated: Path, output: Path, compiler: str) -> None:
    build = subprocess.run(
        [
            compiler,
            "-std=c11",
            "-pedantic-errors",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-O2",
            str(generated),
            "-pthread",
            "-lm",
            "-o",
            str(output),
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert build.returncode == 0, build.stderr
    executed = subprocess.run(
        [str(output)],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert executed.returncode == 0, executed.stderr


# A stand-in for the GPU driver ABI header a package binds (Library.GPU binds
# btrc_gpu_driver.h the same way). It includes no SDK header, so the stub
# sysroot of cross_target_environment is a complete one.
_GPU_DRIVER_HEADER = """#ifndef GPU_DRIVER_PROBE_H
#define GPU_DRIVER_PROBE_H
typedef struct BtrcGpuProbe BtrcGpuProbe;
typedef enum BtrcGpuProbeState { BTRC_GPU_PROBE_IDLE = 0, BTRC_GPU_PROBE_READY = 3 } BtrcGpuProbeState;
static inline int btrc_gpu_probe_available(unsigned int backend) { return backend == 0u; }
static inline BtrcGpuProbeState btrc_gpu_probe_state(const BtrcGpuProbe *probe) {
    return probe == 0 ? BTRC_GPU_PROBE_READY : BTRC_GPU_PROBE_IDLE;
}
static inline int btrc_probe_other(void) { return 1; }
#endif
"""
_GPU_DRIVER_BINDING = (
    '\n[[native.bindings]]\nmodule = "Driver"\nheader = "Driver.h"\nlanguage = "c"\nstandard = "c11"\n'
    'symbols = ["BtrcGpuProbe", "BtrcGpuProbeState", "BTRC_GPU_PROBE_READY", '
    '"btrc_gpu_probe_available", "btrc_gpu_probe_state"]\n'
)


def _gpu_driver_source(root: Path, declaration: str = "", binding: str = _GPU_DRIVER_BINDING) -> Path:
    _manifest(root, "gpuDriverProbe", native=binding)
    (root / "Driver.h").write_text(_GPU_DRIVER_HEADER, encoding="utf-8")
    (root / "src/Driver.btrc").write_text("// Native wrapper module.\n", encoding="utf-8")
    source = root / "src/Main.btrc"
    source.write_text(
        "import ./Driver.btrc;\n" + declaration + "int main() {\n"
        "\tBtrcGpuProbe* probe = null;\n"
        "\tif (btrc_gpu_probe_available(0) == 0) { return 1; }\n"
        "\treturn btrc_gpu_probe_state(probe) == BTRC_GPU_PROBE_READY ? 0 : 2;\n"
        "}\n",
        encoding="utf-8",
    )
    return source


def test_gpu_driver_binding_has_frontend_parity(semantic_btrcc: Path, tmp_path: Path) -> None:
    """A bound header may declare btrc_gpu_ functions: both compilers accept the calls alike, and the program runs."""

    host = _host_target()
    environment = cross_target_environment(tmp_path, host, _environment())
    source = _gpu_driver_source(tmp_path / "project")
    reference_plan = tmp_path / "reference.json"
    selfhost_plan = tmp_path / "selfhost.json"
    reference = _reference(source, tmp_path / "reference.c", reference_plan, target=host, environment=environment)
    selfhost = _selfhost(semantic_btrcc, source, selfhost_plan, target=host, environment=environment)

    assert reference.returncode == 0, reference.stderr
    assert selfhost.returncode == 0, selfhost.stderr
    assert selfhost_plan.read_bytes() == reference_plan.read_bytes()
    selfhost_c = tmp_path / "selfhost.c"
    selfhost_c.write_text(selfhost.stdout, encoding="utf-8")
    executable = tmp_path / "gpu-driver-probe"
    NativePlanBuilder().build(plan_path=selfhost_plan, generated_c=selfhost_c, output=executable)
    completed = subprocess.run([str(executable)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert completed.returncode == 0, completed.stderr


@pytest.mark.parametrize(
    ("declaration", "extra_symbol", "name"),
    [
        ("extern int btrc_gpu_probe_extra();\n", "", "btrc_gpu_probe_extra"),
        ("", "btrc_probe_other", "btrc_probe_other"),
    ],
    ids=["source-prototype", "binding-outside-driver-namespace"],
)
def test_gpu_driver_namespace_refusals_have_frontend_parity(
    semantic_btrcc: Path, tmp_path: Path, declaration: str, extra_symbol: str, name: str
) -> None:
    """A source still declares no btrc_ name, and a bound header no btrc_ function outside btrc_gpu_."""

    binding = _GPU_DRIVER_BINDING
    if extra_symbol:
        binding = binding.replace('"btrc_gpu_probe_state"]', f'"btrc_gpu_probe_state", "{extra_symbol}"]')
    host = _host_target()
    environment = cross_target_environment(tmp_path, host, _environment())
    source = _gpu_driver_source(tmp_path / "project", declaration, binding)
    reference = _reference(source, tmp_path / "reference.c", target=host, environment=environment)
    selfhost = _selfhost(semantic_btrcc, source, target=host, environment=environment)
    for result in (reference, selfhost):
        assert result.returncode != 0
        assert f"'{name}' uses the compiler-reserved 'btrc_' prefix" in result.stderr


def test_native_binding_environments_select_rows_with_frontend_parity(semantic_btrcc: Path, tmp_path: Path):
    device = _BINDING + 'os = ["ios"]\nenv = [""]\n'
    simulator = _BINDING + 'os = ["ios"]\nenv = ["simulator"]\n'
    source = _binding_source(tmp_path, device + simulator)
    for result in (_reference(source, tmp_path / "reference.c"), _selfhost(semantic_btrcc, source)):
        assert result.returncode == 0, result.stderr
    _manifest(tmp_path, "bindings", native=device + _BINDING + 'os = ["ios"]\n')
    for result in (_reference(source, tmp_path / "reference.c"), _selfhost(semantic_btrcc, source)):
        assert result.returncode != 0
        assert "overlaps a native binding" in result.stderr


@pytest.mark.parametrize(
    ("selector", "accepted"),
    [('os = ["linux"]\n', True), ('os = ["macos"]\n', False), ("", False), ('os = ["linux", "android"]\n', False)],
)
def test_native_binding_platform_directory_has_frontend_parity(
    semantic_btrcc: Path, tmp_path: Path, selector: str, accepted: bool
):
    source = _binding_source(tmp_path, _BINDING.replace('module = "Api"', 'module = "Linux.Api"') + selector)
    (tmp_path / "src/Linux").mkdir()
    (tmp_path / "src/Linux/Api.btrc").write_text("// Linux wrapper module.\n", encoding="utf-8")
    for result in (_reference(source, tmp_path / "reference.c"), _selfhost(semantic_btrcc, source)):
        assert (result.returncode == 0) == accepted, result.stderr
        if not accepted:
            assert 'lives under Linux/ and must select os = ["linux"]' in result.stderr


@pytest.mark.parametrize("legacy_manifest", (False, True), ids=("no-manifest", "legacy-manifest"))
def test_empty_native_plan_preserves_explicit_target_with_frontend_parity(
    semantic_btrcc: Path,
    tmp_path: Path,
    legacy_manifest: bool,
) -> None:
    root = tmp_path / ("legacy" if legacy_manifest else "plain")
    root.mkdir()
    source = root / "Main.btrc"
    source.write_text("int main() { return 0; }\n", encoding="utf-8")
    if legacy_manifest:
        (root / "btrc.toml").write_text(
            '[package]\nname = "legacy"\n',
            encoding="utf-8",
        )
    reference_c = tmp_path / f"{root.name}.reference.c"
    selfhost_c = tmp_path / f"{root.name}.selfhost.c"
    reference_plan = tmp_path / f"{root.name}.reference.json"
    selfhost_plan = tmp_path / f"{root.name}.selfhost.json"

    reference = _reference(
        source,
        reference_c,
        reference_plan,
        target="macos-arm64",
    )
    selfhost = _selfhost(
        semantic_btrcc,
        source,
        selfhost_plan,
        target="macos-arm64",
    )

    assert reference.returncode == 0, reference.stderr
    assert selfhost.returncode == 0, selfhost.stderr
    selfhost_c.write_text(selfhost.stdout, encoding="utf-8")
    assert selfhost_plan.read_bytes() == reference_plan.read_bytes()
    assert json.loads(selfhost_plan.read_text(encoding="utf-8"))["target"] == plan_target("macos-aarch64")
    for frontend, generated in (("reference", reference_c), ("selfhost", selfhost_c)):
        for compiler in HOST_C_COMPILERS:
            _assert_strict_c_program(
                generated,
                tmp_path / f"{root.name}-{frontend}-{Path(compiler).name}",
                compiler,
            )


def _module_projection_project(tmp_path: Path) -> Path:
    app = tmp_path / "app"
    dependency = app / "packages" / "seams"
    (dependency / "native").mkdir(parents=True)
    for module, source in (
        ("Direct", "extern int direct_native();\n"),
        ("Primary", 'import "./Secondary.btrc"\nextern int primary_native();\n'),
        ("Secondary", "extern int secondary_native();\n"),
    ):
        (dependency / "src").mkdir(exist_ok=True)
        (dependency / f"src/{module}.btrc").write_text(source, encoding="utf-8")
        (dependency / f"native/{module}.c").write_text(
            f"int {module.lower()}_native(void) {{ return 1; }}\n",
            encoding="utf-8",
        )
    (dependency / "native/Common.h").write_text("#pragma once\n", encoding="utf-8")
    _manifest(
        dependency,
        "seams",
        native=(
            '\n[[native.headers]]\npath = "native/Common.h"\n'
            '\n[[native.include-directories]]\npath = "native"\n'
            '\n[[native.sources]]\npath = "native/Direct.c"\nlanguage = "c"\nstandard = "c11"\n'
            'modules = [\n    "Direct",\n]\n'
            '\n[[native.sources]]\npath = "native/Primary.c"\nlanguage = "c"\nstandard = "c11"\n'
            'modules = ["Primary"]\n'
            '\n[[native.sources]]\npath = "native/Secondary.c"\nlanguage = "c"\nstandard = "c11"\n'
            'modules = ["Secondary"]\n'
        ),
    )
    _manifest(app, "app", '\n[dependencies]\nseams = { path = "packages/seams" }\n')
    return app / "src/Main.btrc"


def test_selfhost_native_plan_is_exact_for_loaded_module_projection(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    source = _module_projection_project(tmp_path)
    cases = (
        ("pure", "int main() { return 0; }\n", [], ["app"]),
        ("direct", "import seams.Direct\nint main() { return 0; }\n", ["Direct.c"], ["app", "seams"]),
        (
            "transitive",
            "import seams.Primary\nint main() { return 0; }\n",
            ["Primary.c", "Secondary.c"],
            ["app", "seams"],
        ),
    )
    for name, content, units, packages in cases:
        source.write_text(content, encoding="utf-8")
        reference_plan = tmp_path / f"{name}-reference.json"
        selfhost_plan = tmp_path / f"{name}-selfhost.json"

        reference = _reference(source, tmp_path / f"{name}-reference.c", reference_plan)
        selfhost = _selfhost(semantic_btrcc, source, selfhost_plan)

        assert reference.returncode == 0, reference.stderr
        assert selfhost.returncode == 0, selfhost.stderr
        assert selfhost_plan.read_bytes() == reference_plan.read_bytes()
        payload = json.loads(selfhost_plan.read_text(encoding="utf-8"))
        assert [package["name"] for package in payload["packages"]] == packages
        assert [Path(unit["path"]).name for unit in payload["units"]] == units
        expected_dependencies = {} if name == "pure" else {"seams": "seams"}
        assert payload["packages"][0]["dependencies"] == expected_dependencies
        if name == "pure":
            for field in ("defines", "frameworks", "headers", "include-directories", "pkg-config"):
                assert payload[field] == []
        else:
            assert [Path(header["path"]).name for header in payload["headers"]] == ["Common.h"]


@pytest.mark.parametrize(
    ("modules", "message"),
    [
        ("[]", "modules must not be empty"),
        ('["Direct", "Direct"]', "modules contains a duplicate value"),
        ('["bad..module"]', "contains invalid module"),
        ('["Missing"]', "names unknown module"),
    ],
)
def test_selfhost_native_module_scope_failures_match_reference(
    semantic_btrcc: Path,
    tmp_path: Path,
    modules: str,
    message: str,
) -> None:
    source = tmp_path / "src/Main.btrc"
    source.parent.mkdir()
    source.write_text("int main() { return 0; }\n", encoding="utf-8")
    (tmp_path / "native").mkdir()
    (tmp_path / "native/Seam.c").write_text("int seam(void) { return 1; }\n", encoding="utf-8")
    _manifest(
        tmp_path,
        "app",
        native=(
            f'\n[[native.sources]]\npath = "native/Seam.c"\nlanguage = "c"\nstandard = "c11"\nmodules = {modules}\n'
        ),
    )

    reference = _reference(source, tmp_path / "reference.c")
    selfhost = _selfhost(semantic_btrcc, source)

    assert reference.returncode != 0
    assert selfhost.returncode != 0
    assert message in reference.stderr
    assert message in selfhost.stderr


def test_selfhost_rejects_one_native_record_split_across_scopes(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    source = tmp_path / "src/Main.btrc"
    source.parent.mkdir()
    source.write_text("int main() { return 0; }\n", encoding="utf-8")
    for module in ("Direct", "Other"):
        (tmp_path / f"src/{module}.btrc").write_text("extern int seam();\n", encoding="utf-8")
    (tmp_path / "native").mkdir()
    (tmp_path / "native/Seam.c").write_text("int seam(void) { return 1; }\n", encoding="utf-8")
    declaration = '\n[[native.sources]]\npath = "native/Seam.c"\nlanguage = "c"\nstandard = "c11"\n'
    _manifest(
        tmp_path,
        "app",
        native=declaration + 'modules = ["Direct"]\n' + declaration + 'modules = ["Other"]\n',
    )

    reference = _reference(source, tmp_path / "reference.c")
    selfhost = _selfhost(semantic_btrcc, source)

    assert reference.returncode != 0
    assert selfhost.returncode != 0
    assert "duplicates an earlier native declaration" in reference.stderr
    assert "duplicates a native declaration" in selfhost.stderr


def test_selfhost_plan_is_reference_exact_and_builds_native_package(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    source = EXAMPLE / "src" / "Main.btrc"
    reference_c = tmp_path / "reference.c"
    reference_plan = tmp_path / "reference.link.json"
    selfhost_c = tmp_path / "selfhost.c"
    selfhost_plan = tmp_path / "selfhost.link.json"
    lock_before = (EXAMPLE / "btrc.lock").read_bytes()
    # The program runs, so the plan names the host row: another row is a
    # cross build through that row's own toolchain.
    host = _host_target()
    environment = cross_target_environment(tmp_path, host, _environment())

    reference = _reference(source, reference_c, reference_plan, target=host, environment=environment)
    selfhost = _selfhost(semantic_btrcc, source, selfhost_plan, target=host, environment=environment)

    assert reference.returncode == 0, reference.stderr
    assert selfhost.returncode == 0, selfhost.stderr
    selfhost_c.write_text(selfhost.stdout, encoding="utf-8")
    assert selfhost_plan.read_bytes() == reference_plan.read_bytes()
    assert (EXAMPLE / "btrc.lock").read_bytes() == lock_before
    executable = tmp_path / "native-package"
    NativePlanBuilder().build(plan_path=selfhost_plan, generated_c=selfhost_c, output=executable)
    completed = subprocess.run([str(executable)], capture_output=True, check=True, text=True, timeout=RUN_TIMEOUT)
    assert completed.stdout == "PASS: native package graph\n"


def test_fresh_selfhost_lock_is_reference_exact(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    reference_root = tmp_path / "reference"
    selfhost_root = tmp_path / "selfhost"
    shutil.copytree(EXAMPLE, reference_root, ignore=shutil.ignore_patterns(".btrc-cache"))
    shutil.copytree(EXAMPLE, selfhost_root, ignore=shutil.ignore_patterns(".btrc-cache"))
    (reference_root / "btrc.lock").unlink()
    (selfhost_root / "btrc.lock").unlink()

    environment = cross_target_environment(tmp_path, "linux-x64", _environment())
    reference = _reference(reference_root / "src/Main.btrc", tmp_path / "reference.c", environment=environment)
    selfhost = _selfhost(semantic_btrcc, selfhost_root / "src/Main.btrc", environment=environment)

    assert reference.returncode == 0, reference.stderr
    assert selfhost.returncode == 0, selfhost.stderr
    assert (selfhost_root / "btrc.lock").read_bytes() == (reference_root / "btrc.lock").read_bytes()
    assert not list(selfhost_root.glob(".btrc-package-*"))


@pytest.mark.parametrize(
    ("target", "languages", "frameworks", "pkg_config"),
    [
        ("macos-arm64", ["c", "c++", "objective-c", "objective-c++"], ["Foundation"], []),
        ("windows-x64", ["c", "c++"], [], ["native-package-proof"]),
    ],
)
def test_platform_native_plans_are_reference_exact(
    semantic_btrcc: Path,
    tmp_path: Path,
    target: str,
    languages: list[str],
    frameworks: list[str],
    pkg_config: list[str],
) -> None:
    source = EXAMPLE / "src/Main.btrc"
    reference_plan = tmp_path / f"reference-{target}.json"
    selfhost_plan = tmp_path / f"selfhost-{target}.json"
    environment = cross_target_environment(tmp_path, target, _environment())

    reference = _reference(
        source,
        tmp_path / f"reference-{target}.c",
        reference_plan,
        target=target,
        environment=environment,
    )
    selfhost = _selfhost(semantic_btrcc, source, selfhost_plan, target=target, environment=environment)

    assert reference.returncode == 0, reference.stderr
    assert selfhost.returncode == 0, selfhost.stderr
    assert selfhost_plan.read_bytes() == reference_plan.read_bytes()
    payload = json.loads(selfhost_plan.read_text())
    assert [unit["language"] for unit in payload["units"]] == languages
    assert [entry["name"] for entry in payload["frameworks"]] == frameworks
    assert [entry["name"] for entry in payload["pkg-config"]] == pkg_config


@pytest.mark.parametrize(
    ("target", "triple", "accepted"),
    [
        ("windows-arm64", "aarch64-w64-windows-gnu", True),
        ("windows-x64", "x86_64-w64-mingw32", True),
        ("windows-x64", "x86_64-pc-windows-msvc", False),
        ("windows-x64", "aarch64-w64-windows-gnu", False),
    ],
)
def test_windows_binding_target_is_a_row_triple_or_alias(
    semantic_btrcc: Path, tmp_path: Path, target: str, triple: str, accepted: bool
) -> None:
    """BTRC_NATIVE_TARGET names the selected row's triple or an alias of it;
    the reader always receives, and reports, the canonical
    `<arch>-w64-windows-gnu`, so both spellings produce one plan."""

    source = _binding_source(tmp_path / "project", _BINDING, imported=True)
    environment = {**cross_target_environment(tmp_path, target, _environment()), "BTRC_NATIVE_TARGET": triple}
    reference_plan = tmp_path / "reference.json"
    selfhost_plan = tmp_path / "selfhost.json"
    reference = _reference(source, tmp_path / "reference.c", reference_plan, target=target, environment=environment)
    selfhost = _selfhost(semantic_btrcc, source, selfhost_plan, target=target, environment=environment)

    for result in (reference, selfhost):
        assert (result.returncode == 0) == accepted, result.stderr
        if not accepted:
            assert f"native imports for {PackageTarget.parse(target).label} require BTRC_NATIVE_TARGET" in result.stderr
    if accepted:
        assert selfhost_plan.read_bytes() == reference_plan.read_bytes()


def test_disjoint_native_predicates_with_same_name_are_reference_exact(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    source = tmp_path / "src/Main.btrc"
    source.parent.mkdir()
    source.write_text("int main() { return 0; }\n")
    (tmp_path / "btrc.toml").write_text(
        'manifest-version = 1\n\n[package]\nname = "app"\n'
        '\n[[native.pkg-config]]\nname = "platform-native"\nos = ["macos"]\n'
        '\n[[native.pkg-config]]\nname = "platform-native"\nos = ["linux"]\n'
    )
    reference_plan = tmp_path / "reference.json"
    selfhost_plan = tmp_path / "selfhost.json"

    reference = _reference(
        source,
        tmp_path / "reference.c",
        reference_plan,
        target="macos-arm64",
    )
    selfhost = _selfhost(
        semantic_btrcc,
        source,
        selfhost_plan,
        target="macos-arm64",
    )

    assert reference.returncode == 0, reference.stderr
    assert selfhost.returncode == 0, selfhost.stderr
    assert selfhost_plan.read_bytes() == reference_plan.read_bytes()
    assert json.loads(selfhost_plan.read_text())["pkg-config"] == [{"name": "platform-native", "package": "app"}]


@pytest.mark.parametrize("value", ['""', '"3"', "1", None])
def test_native_define_value_parity(semantic_btrcc, tmp_path, value):
    source = tmp_path / "src/Main.btrc"
    source.parent.mkdir()
    source.write_text("int main() { return 0; }\n")
    field = "" if value is None else f"value = {value}\n"
    (tmp_path / "btrc.toml").write_text(
        'manifest-version = 1\n[package]\nname = "app"\n[[native.defines]]\nname = "ABI_ENABLED"\n' + field
    )
    reference_plan = tmp_path / "reference.json"
    selfhost_plan = tmp_path / "selfhost.json"
    reference = _reference(source, tmp_path / "reference.c", reference_plan)
    selfhost = _selfhost(semantic_btrcc, source, selfhost_plan)
    if value in {'""', '"3"'}:
        assert reference.returncode == selfhost.returncode == 0, (reference.stderr, selfhost.stderr)
        assert reference_plan.read_bytes() == selfhost_plan.read_bytes()
        assert json.loads(selfhost_plan.read_text())["defines"][0]["value"] == value[1:-1]
    else:
        assert reference.returncode != 0 and selfhost.returncode != 0
        assert "defines" in reference.stderr and "defines" in selfhost.stderr


def test_exact_duplicate_native_declarations_still_fail_closed(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    source = tmp_path / "src/Main.btrc"
    source.parent.mkdir()
    source.write_text("int main() { return 0; }\n")
    declaration = '\n[[native.pkg-config]]\nname = "platform-native"\nos = ["macos"]\n'
    (tmp_path / "btrc.toml").write_text('manifest-version = 1\n\n[package]\nname = "app"\n' + declaration + declaration)

    reference = _reference(source, tmp_path / "reference.c", target="macos-arm64")
    selfhost = _selfhost(
        semantic_btrcc,
        source,
        target="macos-arm64",
    )

    assert reference.returncode != 0
    assert selfhost.returncode != 0
    assert "duplicates an earlier native declaration" in reference.stderr
    assert "duplicates a native declaration" in selfhost.stderr


def test_dependency_local_aliases_resolve_a_diamond_once(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    leaf = tmp_path / "leaf"
    _manifest(leaf, "leaf")
    (leaf / "src/shared.btrc").write_text("int shared_value() { return 20; }\n")
    for name, value in (("left", 1), ("right", 2)):
        package = tmp_path / name
        _manifest(package, name, '\n[dependencies]\nshared = { path = "../leaf" }\n')
        (package / f"src/{name}.btrc").write_text(
            f"import shared.shared\nint {name}_value() {{ return shared_value() + {value}; }}\n"
        )
    app = tmp_path / "app"
    _manifest(
        app,
        "app",
        '\n[dependencies]\nl = { path = "../left" }\nr = { path = "../right" }\n',
    )
    source = app / "src/Main.btrc"
    source.write_text(
        "import l.left\nimport r.right\nint main() { assert(left_value() + right_value() == 43); return 0; }\n"
    )
    reference_plan = tmp_path / "reference.json"
    selfhost_plan = tmp_path / "selfhost.json"

    reference = _reference(source, tmp_path / "reference.c", reference_plan)
    reference_lock = (app / "btrc.lock").read_bytes() if reference.returncode == 0 else b""
    selfhost = _selfhost(semantic_btrcc, source, selfhost_plan)

    assert reference.returncode == 0, reference.stderr
    assert selfhost.returncode == 0, selfhost.stderr
    assert selfhost_plan.read_bytes() == reference_plan.read_bytes()
    assert [entry["name"] for entry in json.loads(selfhost_plan.read_text())["packages"]].count("leaf") == 1
    assert (app / "btrc.lock").read_bytes() == reference_lock


def test_a_lock_is_the_same_text_in_every_checkout_through_a_link_and_from_both_compilers(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    """A tracked lock may not say where its checkout lies, or where a link in it leads."""

    store = tmp_path / "store"
    library = store / "0123-testkit"
    _manifest(library, "testkit", '\n[dependencies]\nhelper = { path = "../helper" }\n')
    (library / "src/Kit.btrc").write_text("int kit_value() { return 2; }\n")
    _manifest(store / "helper", "helper")

    def product(base: Path, linked: bool) -> Path:
        repo = base / "repo"
        _manifest(
            repo,
            "product",
            '\n[dependencies]\ntestkit = { path = "tests/testkit" }\nkit = { path = "./tests/../tests/testkit/" }\n',
        )
        _manifest(repo / "tests/unit", "unit", '\n[dependencies]\ntestkit = { path = "../testkit" }\n')
        for entry in (repo / "src/Main.btrc", repo / "tests/unit/src/Main.btrc"):
            entry.write_text("import testkit.Kit\nint main() { return kit_value() - 2; }\n")
        if linked:
            (repo / "tests/testkit").symlink_to(library, target_is_directory=True)
        else:
            # A build places a copy, and the library's own dependency beside it as the link's target has it.
            shutil.copytree(library, repo / "tests/testkit")
            shutil.copytree(store / "helper", repo / "tests/helper")
        return repo

    def locks(repo: Path, frontend: str) -> tuple[bytes, bytes]:
        found = []
        for entry in (repo / "tests/unit/src/Main.btrc", repo / "src/Main.btrc"):
            lock = entry.parent.parent / "btrc.lock"
            lock.unlink(missing_ok=True)
            if frontend == "reference":
                completed = _reference(entry, tmp_path / "generated.c")
            else:
                completed = _selfhost(semantic_btrcc, entry)
            assert completed.returncode == 0, completed.stderr
            found.append(lock.read_bytes())
        return found[1], found[0]

    shallow = product(tmp_path / "a", True)
    deep = product(tmp_path / "one/two/three/four/five", True)
    reference = locks(shallow, "reference")
    assert locks(deep, "reference") == reference
    assert locks(shallow, "selfhost") == reference and locks(deep, "selfhost") == reference
    whole, unit = (json.loads(lock) for lock in reference)
    assert {package["name"]: package["source"]["path"] for package in whole["packages"]} == {
        "helper": os.path.join("tests", "testkit", "..", "helper"),
        "product": ".",
        "testkit": os.path.join("tests", "testkit"),
    }
    assert {package["name"]: package["source"]["path"] for package in unit["packages"]} == {
        "helper": os.path.join("..", "testkit", "..", "helper"),
        "testkit": os.path.join("..", "testkit"),
        "unit": ".",
    }
    for lock in reference:
        assert b"store" not in lock and str(tmp_path).encode() not in lock

    # Where the library is a directory of the tree, both compilers still agree, and name it the same way.
    built = product(tmp_path / "build/sandbox", False)
    placed = locks(built, "reference")
    assert locks(built, "selfhost") == placed
    sources = {package["name"]: package["source"]["path"] for package in json.loads(placed[0])["packages"]}
    assert sources["testkit"] == os.path.join("tests", "testkit") and sources["helper"] == os.path.join(
        "tests", "helper"
    )


@pytest.mark.parametrize("frontend", ("reference", "selfhost"))
def test_package_locked_by_an_enclosing_root_publishes_no_lock_of_its_own(
    semantic_btrcc: Path,
    tmp_path: Path,
    frontend: str,
) -> None:
    """A group under a root is covered by the root's lock, as a stdlib group is."""

    root = tmp_path / "root"
    group = root / "Group"
    _manifest(group, "group")
    _manifest(root, "root", '\n[dependencies]\nGroup = { path = "Group" }\n')
    whole = root / "src/Main.btrc"
    whole.write_text("int main() { return 0; }\n")
    entry = group / "src/Entry.btrc"
    entry.write_text("int main() { return 0; }\n")
    lock = group / "btrc.lock"

    def resolve(source: Path) -> None:
        if frontend == "reference":
            completed = _reference(source, tmp_path / "generated.c")
        else:
            completed = _selfhost(semantic_btrcc, source)
        assert completed.returncode == 0, completed.stderr

    # Nothing above locks the group yet, so it is a root like any other.
    resolve(entry)
    alone = lock.read_bytes()
    lock.unlink()

    resolve(whole)
    locked = json.loads((root / "btrc.lock").read_text(encoding="utf-8"))["packages"]
    assert {"path": "Group"} in [package["source"] for package in locked]
    resolve(entry)
    assert not lock.exists()
    assert not list(group.glob(".btrc-package-*"))

    # A lock the group does carry is still kept current.
    (group / "btrc.toml").write_text((group / "btrc.toml").read_text(encoding="utf-8") + "\n", encoding="utf-8")
    lock.write_bytes(alone)
    resolve(entry)
    assert lock.read_bytes() != alone
    assert json.loads(lock.read_text(encoding="utf-8"))["root"] == "group"


def test_selfhost_cycle_and_future_lock_fail_closed(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    a = tmp_path / "a"
    b = tmp_path / "b"
    _manifest(a, "a", '\n[dependencies]\nb = { path = "../b" }\n')
    _manifest(b, "b", '\n[dependencies]\na = { path = "../a" }\n')
    source = a / "src/Main.btrc"
    source.write_text("int main() { return 0; }\n")

    cycle = _selfhost(semantic_btrcc, source)

    assert cycle.returncode != 0
    assert "package dependency cycle: a -> b -> a" in cycle.stderr

    (a / "btrc.lock").write_text(
        '{"manifest-hash":"' + "0" * 64 + '","packages":[],"root":"a","schema":4}',
        encoding="utf-8",
    )
    future = _selfhost(semantic_btrcc, source)
    assert future.returncode != 0
    assert "unsupported btrc.lock schema 4" in future.stderr


def test_manifest_basic_strings_decode_like_tomllib(semantic_btrcc: Path, tmp_path: Path) -> None:
    escaped = tmp_path / "escaped"
    _manifest(escaped, "\\u0061pp")
    source = escaped / "src/Main.btrc"
    source.write_text("int main() { return 0; }\n")
    generated = tmp_path / "escaped.c"
    assert _reference(source, generated).returncode == 0
    accepted = _selfhost(semantic_btrcc, source)
    assert accepted.returncode == 0, accepted.stderr

    invalid = tmp_path / "invalid"
    _manifest(invalid, "a\\qb")
    source = invalid / "src/Main.btrc"
    source.write_text("int main() { return 0; }\n")
    reference = _reference(source, tmp_path / "invalid.c")
    assert reference.returncode != 0
    assert "cannot parse package manifest" in reference.stderr
    rejected = _selfhost(semantic_btrcc, source)
    assert rejected.returncode != 0
    assert "cannot parse package manifest" in rejected.stderr
    assert "invalid escape" in rejected.stderr


def test_selfhost_rejects_malformed_nested_lock(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    _manifest(tmp_path, "app")
    source = tmp_path / "src/Main.btrc"
    source.write_text("int main() { return 0; }\n")
    (tmp_path / "btrc.lock").write_text(
        json.dumps(
            {
                "manifest-hash": "0" * 64,
                "packages": [
                    {
                        "dependencies": {},
                        "manifest-hash": "0" * 64,
                        "name": "app",
                        "source": {"path": str(tmp_path)},
                    }
                ],
                "root": "app",
                "schema": 3,
            }
        )
    )

    result = _selfhost(semantic_btrcc, source)

    assert result.returncode != 0
    assert "invalid schema-3 package" in result.stderr


def test_selfhost_rejects_git_without_attempting_acquisition(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    source = tmp_path / "src/Main.btrc"
    source.parent.mkdir()
    source.write_text("int main() { return 0; }\n")
    (tmp_path / "btrc.toml").write_text(
        'manifest-version = 1\n\n[package]\nname = "app"\n\n[dependencies]\n'
        'remote = { git = "https://example.invalid/never.git", rev = "v1" }\n'
    )

    result = _selfhost(semantic_btrcc, source)

    assert result.returncode != 0
    assert "Git dependency 'remote' is not yet supported by btrcc" in result.stderr


def test_selfhost_versioned_manifest_infers_the_host_target(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    source = EXAMPLE / "src/Main.btrc"
    plans = []
    for target in ((), ("--target", _host_target())):
        plan = tmp_path / f"plan{len(plans)}.json"
        result = subprocess.run(
            [str(semantic_btrcc), "--no-stdlib", "--no-cache", *target, "--emit-link-plan", str(plan), str(source)],
            cwd=REPO,
            capture_output=True,
            text=True,
            env=_environment(),
            timeout=TRANSPILE_TIMEOUT,
        )
        assert result.returncode == 0, result.stderr
        plans.append(json.loads(plan.read_text(encoding="utf-8")))
    assert plans[0] == plans[1]
    host = PackageTarget.parse(None)
    assert plans[0]["target"] == plan_target(host.label)


def test_selfhost_strict_manifest_rejects_arbitrary_build_fields(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    source = tmp_path / "Main.btrc"
    source.write_text("int main() { return 0; }\n")
    (tmp_path / "btrc.toml").write_text(
        'manifest-version = 1\ncflags = "-fno-something"\n[package]\nname = "bad"\n',
        encoding="utf-8",
    )

    result = _selfhost(semantic_btrcc, source)

    assert result.returncode != 0
    assert "must declare only integer manifest-version = 1 at its root" in result.stderr
