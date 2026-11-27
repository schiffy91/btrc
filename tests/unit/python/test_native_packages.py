"""Versioned recursive packages and native link-plan contracts."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from src.compiler.python import Compiler, CompilerOptions
from src.compiler.python.frontend.packages import (
    NATIVE_LINK_PLAN_SCHEMA,
    PACKAGE_GRAPH_LOCK_SCHEMA,
    IncludeResolutionError,
    LockfileError,
    NativeLinkPlan,
    PackageFileStore,
    PackageNode,
    PackageTarget,
    PackageUniverse,
)
from src.compiler.python.frontend.sources import SourceDependencyGraph
from src.compiler.python.main import main as compiler_main
from tests.harness.c_toolchains import default_toolchain
from tests.harness.native_targets import cross_target_environment, plan_target
from tests.harness.process_limits import C_COMPILE_TIMEOUT, RUN_TIMEOUT, TOOL_TIMEOUT

REPO = Path(__file__).resolve().parents[3]
EXAMPLE = REPO / "tests/fixtures/native-package"


def test_stdlib_manifest_selects_only_loaded_provider_units():
    library = REPO / "src/stdlib"
    plan = NativeLinkPlan.empty(PackageTarget.parse("macos-aarch64"))
    assert plan.with_stdlib(str(library), [str(library / "Core/Text/Strings.btrc")]) == plan
    selected = plan.with_stdlib(
        str(library),
        [
            str(library / "Media/Audio/MacOS/MacOSAudioDevice.btrc"),
            str(library / "Media/Image/Apple/AppleEncodedImageDecoder.btrc"),
        ],
    )
    payload = selected.as_dict()
    assert payload["units"] == []
    # Audio and Image each declare CoreFoundation; the planner links it once.
    assert [(item["package"], item["name"]) for item in payload["frameworks"]] == [
        ("btrc_stdlib_media_audio", "AudioToolbox"),
        ("btrc_stdlib_media_audio", "CoreAudio"),
        ("btrc_stdlib_media_audio", "CoreFoundation"),
        ("btrc_stdlib_media_image", "CoreFoundation"),
        ("btrc_stdlib_media_image", "CoreGraphics"),
        ("btrc_stdlib_media_image", "ImageIO"),
    ]
    assert sorted(package.name for package in selected.packages) == [
        "btrc_stdlib_media_audio",
        "btrc_stdlib_media_image",
    ]
    assert all(len(package.manifest_hash) == 64 for package in selected.packages)
    assert [Path(binding.module).name for binding in selected.bindings] == [
        "MacOSAudioDevice.btrc",
        "AppleEncodedImageDecoder.btrc",
    ]
    assert selected.bindings[0].read_only_borrows == ("CFStringCreateWithCString.cStr",)
    assert selected.bindings[1].read_only_borrows == ()
    assert (
        selected.with_stdlib(
            str(library),
            [
                str(library / "Media/Audio/MacOS/MacOSAudioDevice.btrc"),
                str(library / "Media/Image/Apple/AppleEncodedImageDecoder.btrc"),
            ],
        )
        == selected
    )


def test_stdlib_manifest_rejects_foreign_package_identity(tmp_path):
    library = REPO / "src/stdlib"
    foreign = PackageNode("btrc_stdlib_media_audio", str(tmp_path), {}, {"path": str(tmp_path)}, "")
    plan = NativeLinkPlan(PackageTarget.parse("macos-aarch64"), (foreign,))
    with pytest.raises(IncludeResolutionError, match="reserved for compiler-owned"):
        plan.with_stdlib(str(library), [str(library / "Media/Audio/MacOS/MacOSAudioDevice.btrc")])


def test_stdlib_manifest_composes_siblings_of_an_existing_stdlib_package(tmp_path):
    library = REPO / "src/stdlib"
    audio = str(library / "Media/Audio/MacOS/MacOSAudioDevice.btrc")
    image = str(library / "Media/Image/Apple/AppleEncodedImageDecoder.btrc")
    plan = NativeLinkPlan.empty(PackageTarget.parse("macos-aarch64"))
    existing = plan.with_stdlib(str(library), [audio])
    merged = existing.with_stdlib(str(library), [audio, image])
    assert merged == plan.with_stdlib(str(library), [audio, image])
    assert len(merged.bindings) == 2
    foreign = PackageNode("btrc_stdlib_media_audio", str(tmp_path), {}, {"path": str(tmp_path)}, "")
    spoofed = NativeLinkPlan(existing.target, (*existing.packages, foreign), existing.declarations)
    with pytest.raises(IncludeResolutionError, match="reserved for compiler-owned"):
        spoofed.with_stdlib(str(library), [audio, image])


def _manifest(path: Path, name: str, dependencies: str = "", native: str = "") -> None:
    path.mkdir(parents=True, exist_ok=True)
    (path / "btrc.toml").write_text(
        f'manifest-version = 1\n\n[package]\nname = "{name}"\n{dependencies}{native}',
        encoding="utf-8",
    )


def _compile(source: Path):
    return Compiler().compile(
        source.read_text(encoding="utf-8"),
        str(source),
        CompilerOptions(include_stdlib=False, use_cache=False, target="linux-x86_64"),
    )


def _definition_failure(source, module_units, compiler, request):
    if compiler == "python":
        result = Compiler().compile(
            source.read_text(),
            str(source),
            CompilerOptions(
                include_stdlib=False,
                use_cache=False,
                module_units=module_units,
                units_prefix=str(source.parent / "units") if module_units else None,
            ),
        )
        assert not result.successful
        return result.failure.message
    output = source.with_suffix(".c")
    result = subprocess.run(
        [
            str(request.getfixturevalue("immutable_btrcc")),
            str(source),
            "--no-stdlib",
            "--no-cache",
            "-o",
            str(output),
            *(["--module-units", "--emit-units", str(source.parent / "units")] if module_units else []),
        ],
        env={**os.environ, "BTRC_HOME": str(REPO / "src")},
        capture_output=True,
        text=True,
        timeout=RUN_TIMEOUT,
    )
    assert result.returncode != 0
    assert not output.exists()
    return result.stderr


@pytest.mark.parametrize("module_units", [False, True])
@pytest.mark.parametrize("value", ["1\n#error injected", "1\r#error injected", "1\\"])
def test_native_defines_reject_multiline_replacements(tmp_path, module_units, value, compiler, request):
    _manifest(tmp_path, "defines", native=f'\n[[native.defines]]\nname = "FEATURE"\nvalue = {json.dumps(value)}\n')
    source = tmp_path / "Main.btrc"
    source.write_text("int main() { return 0; }\n")
    assert "must fit one preprocessor line" in _definition_failure(source, module_units, compiler, request)


@pytest.mark.parametrize("module_units", [False, True])
def test_native_defines_report_conflicting_values(tmp_path, module_units, compiler, request):
    _manifest(
        tmp_path,
        "defines",
        native=(
            '\n[[native.defines]]\nname = "FEATURE"\nvalue = "1"\n[[native.defines]]\nname = "FEATURE"\nvalue = "2"\n'
        ),
    )
    source = tmp_path / "Main.btrc"
    source.write_text("int main() { return 0; }\n")
    assert "conflicting native definitions" in _definition_failure(source, module_units, compiler, request)


@pytest.mark.parametrize("target,enabled", [("linux-x86_64", True), ("android-x86_64", True), ("macos-aarch64", False)])
def test_filesystem_feature_macro_is_scoped_to_its_package_and_target(tmp_path, target, enabled):
    from src.runtime.link_plan.native_plan import NativePlanError, TargetToolchain
    from tests.harness.target_runner import TargetEnvironment, TargetRows

    row = PackageTarget.parse(target).row
    try:
        toolchain = TargetToolchain(row)
        if not TargetRows.is_host(row):
            toolchain.sysroot()
    except NativePlanError as error:
        pytest.skip(f"requires target toolchain/sysroot for {row.label}: {error}")

    source = tmp_path / "Main.btrc"
    options = CompilerOptions(use_cache=False, target=target)
    with TargetEnvironment(row, toolchain, tmp_path / f"env-{row.label}").applied():
        plain = Compiler().compile("int main() { return 0; }", str(source), options)
        assert plain.successful, plain.failure
        assert "#define _GNU_SOURCE" not in plain.c_source
        filesystem = Compiler().compile(
            'import Library.System.FileSystem;\nint main() { return FileSystem.exists(".") ? 0 : 1; }',
            str(source),
            options,
        )
    assert filesystem.successful, filesystem.failure
    assert ("#define _GNU_SOURCE 1" in filesystem.c_source) is enabled
    if enabled:
        assert filesystem.c_source.index("#define _GNU_SOURCE 1") < filesystem.c_source.index("#include")


def _binding_package(root: Path, binding: str) -> Path:
    _manifest(root, "bindings", native=binding)
    (root / "src").mkdir(exist_ok=True)
    (root / "src/Api.btrc").write_text("// Native wrapper module.\n", encoding="utf-8")
    (root / "Native.h").write_text("long measure(const char *text);\n", encoding="utf-8")
    source = root / "src/Main.btrc"
    source.write_text("int main() { return 0; }\n", encoding="utf-8")
    return source


_BINDING = (
    '\n[[native.bindings]]\nmodule = "Api"\nheader = "Native.h"\n'
    'language = "c"\nstandard = "c11"\nsymbols = ["measure"]\n'
)

_RESOURCE_BINDING = _BINDING.replace(
    '["measure"]', '["WidgetRef", "WidgetCreate", "WidgetRead", "WidgetRetain", "WidgetRelease"]'
) + (
    'owned-results = ["WidgetCreate"]\nborrowed-parameters = ["WidgetRead.widget"]\n'
    '[native.bindings.resources.WidgetRef]\nownership = "reference-counted"\n'
    'retain = "WidgetRetain"\nrelease = "WidgetRelease"\n'
)


@pytest.mark.parametrize("shape", ["absent", "tables", "dotted"])
def test_manifest_optional_inventories_are_isolated_between_blocks(tmp_path, shape, compiler, request):
    # The same names may be declared in distinct bindings; an intervening plain
    # binding must not inherit a previous block's optional declarations.
    binding = _BINDING if shape == "absent" else _RESOURCE_BINDING
    if shape == "dotted":
        binding = binding.replace("[native.bindings.resources.WidgetRef]\n", "")
        for field in ("ownership", "retain", "release"):
            binding = binding.replace(f"\n{field} =", f"\nresources.WidgetRef.{field} =")
    source = _binding_package(
        tmp_path,
        binding
        + _BINDING.replace('module = "Api"', 'module = "Plain"')
        + binding.replace('module = "Api"', 'module = "Other"'),
    )
    for module in ("Plain", "Other"):
        (source.parent / f"{module}.btrc").write_text("// Unloaded native module.\n")
    if compiler == "python":
        result = _compile(source)
        assert result.successful, result.failure
        assert result.c_source
    else:
        output = source.with_suffix(".c")
        result = subprocess.run(
            [
                str(request.getfixturevalue("immutable_btrcc")),
                str(source),
                "--no-stdlib",
                "--no-cache",
                "-o",
                str(output),
            ],
            env={**os.environ, "BTRC_HOME": str(REPO / "src")},
            capture_output=True,
            text=True,
            timeout=RUN_TIMEOUT,
        )
        assert result.returncode == 0, result.stderr
        assert output.read_text()


@pytest.mark.parametrize(
    ("declaration", "python_message", "selfhost_message"),
    [
        pytest.param(
            "[native.bindings.resources.WidgetRef]\n",
            ".ownership requires reference-counted, unique or com",
            "requires field 'resources.WidgetRef.ownership'",
            id="empty-resource",
        ),
        pytest.param(
            "[native.bindings.string-views.WidgetRef]\n",
            ".string-views.WidgetRef.data",
            "requires field 'string-views.WidgetRef.data'",
            id="empty-string-view",
        ),
        pytest.param(
            "[native.bindings.unmanaged-handles.WidgetRef]\n",
            "requires a selected record-pointer typedef",
            ".unmanaged-handles.WidgetRef must declare its release",
            id="empty-unmanaged-handle",
        ),
        pytest.param(
            "[native.bindings.resources.WidgetRef]\n" * 2,
            "Cannot declare",
            "duplicate resource table 'WidgetRef'",
            id="duplicate-empty-resource",
        ),
        pytest.param(
            '[native.bindings.callbacks."WidgetCreate.callback"]\n' * 2,
            "Cannot declare",
            "duplicate callback table 'WidgetCreate.callback'",
            id="duplicate-empty-callback",
        ),
        pytest.param(
            '[native.bindings.callbacks."WidgetCreate.callback"]\n'
            '[native.bindings.callbacks."WidgetCreate.callback".method-names]\n'
            '[native.bindings.callbacks."WidgetCreate.callback".method-names]\n',
            "Cannot declare",
            "callback method-names requires one preceding callback table and may not be duplicated",
            id="duplicate-empty-method-names",
        ),
    ],
)
def test_manifest_optional_inventories_preserve_empty_declarations(
    tmp_path, declaration, python_message, selfhost_message, compiler, request
):
    # No SDK read is needed: user-package metadata is validated even when its
    # module is not imported. Empty declarations must not become absent tables.
    binding = _RESOURCE_BINDING.split("owned-results")[0]
    source = _binding_package(tmp_path, binding + declaration)
    message = _definition_failure(source, False, compiler, request)
    assert (python_message if compiler == "python" else selfhost_message) in message


_CPP_RESOURCE_BINDING = """
[[native.bindings]]
module = "Api"
header = "Native.h"
language = "c++"
standard = "c++17"
symbols = ["pugi::xml_document", "pugi::xml_node", "pugi::xml_document::load_buffer", "pugi::status_ok"]
[native.bindings.resources."pugi::xml_document"]
name = "PugiDocument"
ownership = "unique"
constructor = "default"
release = "delete"
methods = ["document_element"]
[native.bindings.resources."pugi::xml_node"]
name = "PugiNode"
ownership = "owner-bound-value"
owner = "pugi::xml_document"
methods = ["name", "first_child", "empty"]
[native.bindings.initializers."pugi::xml_document::load_buffer"]
resource = "pugi::xml_document"
result = "PugiParseOutcome"
success = "pugi::status_ok"
status-field = "status"
failure = "destroy"
"""


@pytest.mark.parametrize("explicit_zero", [False, True])
def test_cpp_resource_binding_preserves_sdk_identity_and_root_owner(tmp_path, explicit_zero):
    source = _binding_package(
        tmp_path, _CPP_RESOURCE_BINDING.replace('"empty"', '"empty()"') if explicit_zero else _CPP_RESOURCE_BINDING
    )
    resolved = PackageUniverse().resolve_for(str(source), target="macos-aarch64")
    [binding] = resolved.native_plan.for_sources([str(tmp_path / "src/Api.btrc")]).bindings
    document, node = binding.resources
    assert (document.name, document.alias, document.ownership) == ("pugi::xml_document", "PugiDocument", "unique")
    assert (document.constructor, document.release, document.methods) == (
        "default",
        "delete",
        ("document_element",),
    )
    assert (node.name, node.alias, node.ownership, node.owner) == (
        "pugi::xml_node",
        "PugiNode",
        "owner-bound-value",
        document.name,
    )
    assert node.methods == ("empty()" if explicit_zero else "empty", "first_child", "name")
    [factory] = binding.initializers
    assert (
        factory.function,
        factory.resource,
        factory.parameter,
        factory.result,
        factory.success,
        factory.status_field,
    ) == ("pugi::xml_document::load_buffer", document.name, "", "PugiParseOutcome", "pugi::status_ok", "status")


@pytest.mark.parametrize(
    ("before", "after", "message"),
    [
        ('methods = ["document_element"]', 'methods = ["document_element", "load_buffer"]', "instance mutation"),
        ('methods = ["document_element"]', 'methods = ["load_buffer()"]', "instance mutation"),
        ('status-field = "status"', 'status-field = "status.value"', "identifier"),
        ('failure = "destroy"', 'failure = "keep"', "failure = destroy"),
        ('result = "PugiParseOutcome"', 'result = "PugiNode"', "distinct result"),
        ('success = "pugi::status_ok"', 'success = "missing"', "selected success constant"),
        ('resource = "pugi::xml_document"', 'resource = "pugi::xml_node"', "unique SDK receiver"),
    ],
)
def test_cpp_initializer_rejects_unpublished_owner_ambiguity(tmp_path, before, after, message):
    source = _binding_package(tmp_path, _CPP_RESOURCE_BINDING.replace(before, after))
    with pytest.raises(IncludeResolutionError, match=message):
        PackageUniverse().resolve_for(str(source), target="macos-aarch64")


def test_cpp_unique_owner_requires_checked_initialization(tmp_path):
    source = _binding_package(tmp_path, _CPP_RESOURCE_BINDING.split("[native.bindings.initializers.")[0])
    with pytest.raises(IncludeResolutionError, match="checked initialization factory"):
        PackageUniverse().resolve_for(str(source), target="macos-aarch64")


@pytest.mark.parametrize("owner", ["self", "other"])
def test_cpp_copied_strings_admit_selected_method_receiver(tmp_path, owner):
    source = _binding_package(
        tmp_path,
        _CPP_RESOURCE_BINDING
        + '\n[native.bindings.copied-results."pugi::xml_node::name"]\nkind = "string"\nowner = "'
        + owner
        + '"\n',
    )
    if owner != "self":
        with pytest.raises(IncludeResolutionError, match="owner = self"):
            PackageUniverse().resolve_for(str(source), target="macos-aarch64")
        return
    resolved = PackageUniverse().resolve_for(str(source), target="macos-aarch64")
    [binding] = resolved.native_plan.for_sources([str(tmp_path / "src/Api.btrc")]).bindings
    assert binding.copied_results == (("pugi::xml_node::name", "string", "self", "", ()),)


@pytest.mark.parametrize(
    ("before", "after", "message"),
    [
        ('name = "PugiNode"', 'name = "PugiDocument"', "aliases must be distinct"),
        ('name = "PugiNode"', 'name = "not::alias"', "identifier"),
        ('constructor = "default"', 'constructor = "copy"', "default/delete"),
        ('release = "delete"', 'release = "release"', "default/delete"),
        ('owner = "pugi::xml_document"', 'owner = "pugi::xml_node"', "unique originating"),
        ('owner = "pugi::xml_document"', 'owner = "Other"', "unique originating"),
        ('methods = ["name", "first_child", "empty"]', 'methods = ["create"]', "public method names"),
        ('methods = ["name", "first_child", "empty"]', 'methods = ["empty", "empty"]', "public method names"),
        ('methods = ["name", "first_child", "empty"]', 'methods = ["empty", "empty()"]', "public method names"),
        ('methods = ["name", "first_child", "empty"]', 'methods = ["empty(int)"]', "public method names"),
        ('release = "delete"', 'release = "delete"\nretain = "retain"', "default/delete"),
        ('language = "c++"\nstandard = "c++17"', 'language = "c"\nstandard = "c11"', "selected typedefs"),
    ],
)
def test_cpp_resource_binding_rejects_ambiguous_lifetime_facts(tmp_path, before, after, message):
    source = _binding_package(tmp_path, _CPP_RESOURCE_BINDING.replace(before, after))
    with pytest.raises(IncludeResolutionError, match=message):
        PackageUniverse().resolve_for(str(source), target="macos-aarch64")


def test_cpp_owned_records_select_sdk_scalar_result_without_resource_alias(tmp_path):
    declaration = _CPP_RESOURCE_BINDING.replace(
        '"pugi::status_ok"]',
        '"pugi::status_ok", "pugi::xml_parse_result"]\nowned-records = ["pugi::xml_parse_result"]',
    )
    source = _binding_package(tmp_path, declaration)
    resolved = PackageUniverse().resolve_for(str(source), target="macos-aarch64")
    [binding] = resolved.native_plan.for_sources([str(tmp_path / "src/Api.btrc")]).bindings
    assert binding.owned_records == ("pugi::xml_parse_result",)
    assert all(resource.name != "pugi::xml_parse_result" for resource in binding.resources)


@pytest.mark.parametrize("shared_hooks", [False, True])
def test_native_resource_binding_preserves_ownership_facts(tmp_path, shared_hooks):
    declaration = _RESOURCE_BINDING
    if shared_hooks:
        declaration = declaration.replace('["WidgetRef",', '["OtherRef", "WidgetRef",')
        declaration += (
            '[native.bindings.resources.OtherRef]\nownership = "reference-counted"\n'
            'retain = "WidgetRetain"\nrelease = "WidgetRelease"\n'
        )
    source = _binding_package(tmp_path, declaration)
    resolved = PackageUniverse().resolve_for(str(source), target="macos-aarch64")
    [binding] = resolved.native_plan.for_sources([str(tmp_path / "src/Api.btrc")]).bindings
    resource = binding.resources[-1]
    assert len(binding.resources) == (2 if shared_hooks else 1)
    assert all(item.retain == "WidgetRetain" and item.release == "WidgetRelease" for item in binding.resources)
    assert (resource.name, resource.ownership, resource.retain, resource.release) == (
        "WidgetRef",
        "reference-counted",
        "WidgetRetain",
        "WidgetRelease",
    )
    assert binding.owned_results == ("WidgetCreate",)
    assert binding.borrowed_parameters == ("WidgetRead.widget",)


@pytest.mark.parametrize(
    ("before", "after", "message"),
    [
        ('ownership = "reference-counted"', 'ownership = "unique"', "must not declare retain"),
        ('retain = "WidgetRetain"', 'retain = "Unknown"', "selected functions"),
        ('release = "WidgetRelease"', 'release = "WidgetRetain"', "distinct"),
        ('release = "WidgetRelease"', 'release = "WidgetRelease"\ncleanup = "code"', "unexpected field"),
        ('owned-results = ["WidgetCreate"]', 'owned-results = ["WidgetRelease"]', "reserved"),
        ('owned-results = ["WidgetCreate"]', 'owned-results = ["WidgetCreate", "WidgetCreate"]', "duplicate"),
        ('borrowed-parameters = ["WidgetRead.widget"]', 'borrowed-parameters = ["WidgetRead"]', "function.parameter"),
        ("resources.WidgetRef", "resources.Other", "selected typedefs"),
    ],
)
def test_native_resource_binding_rejects_invalid_facts(tmp_path, before, after, message):
    source = _binding_package(tmp_path, _RESOURCE_BINDING.replace(before, after))
    with pytest.raises(IncludeResolutionError, match=message):
        PackageUniverse().resolve_for(str(source), target="macos-aarch64")


def test_native_binding_is_owned_by_loaded_module_and_target(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("BTRC_NATIVE_HEADER_READER", raising=False)
    source = _binding_package(tmp_path, _BINDING + 'os = ["macos"]\n')
    resolved = PackageUniverse().resolve_for(str(source), target="macos-aarch64")
    assert resolved.native_plan.for_sources([str(source)]).bindings == ()
    plan = resolved.native_plan.for_sources([str(source), str(tmp_path / "src/Api.btrc")])
    [binding] = plan.bindings
    assert binding.package == "bindings"
    assert binding.module == str(tmp_path / "src/Api.btrc")
    assert binding.header == str(tmp_path / "Native.h")
    assert binding.symbols == ("measure",)
    assert (binding.language, binding.standard) == ("c", "c11")
    assert "bindings" not in plan.as_dict(), "semantic imports are not linker schema-1 records"
    linux = PackageUniverse().resolve_for(str(source), target="linux-x86_64")
    assert linux.native_plan.for_sources([binding.module]).bindings == ()
    source.write_text("import ./Api.btrc;\nint main() { return 0; }\n", encoding="utf-8")
    assert _compile(source).successful, "inactive native bindings must not block unrelated targets"
    macos = Compiler().compile(
        source.read_text(), str(source), CompilerOptions(include_stdlib=False, use_cache=False, target="macos-aarch64")
    )
    assert not macos.successful
    assert "requires BTRC_NATIVE_HEADER_READER" in macos.failure.message


@pytest.mark.parametrize(
    ("before", "after", "message"),
    [
        ('module = "Api"', 'module = "Missing"', "unknown module"),
        ('module = "Api"', 'module = "../Api"', "dotted module"),
        ('module = "Api"', 'module = ["Api"]', "dotted module"),
        ('header = "Native.h"', 'header = "Missing.h"', "does not name a file"),
        ('header = "Native.h"', 'header = "/Native.h"', "package-relative"),
        ('symbols = ["measure"]', "symbols = []", "non-empty array"),
        ('symbols = ["measure"]', 'symbols = "measure"', "non-empty array"),
        ('symbols = ["measure"]', 'symbols = ["measure", "measure"]', "duplicate value"),
        ('symbols = ["measure"]', 'symbols = ["ns::"]', "qualified native names"),
        ('symbols = ["measure"]', 'symbols = ["ns:::measure"]', "qualified native names"),
        ('language = "c"', 'language = "rust"', "language is unsupported"),
        ('language = "c"', "language = []", "language is unsupported"),
        ('standard = "c11"', 'standard = "c++17"', "standard is unsupported"),
        ('standard = "c11"', "standard = {}", "standard is unsupported"),
        ('header = "Native.h"', 'header = "Native.h"\ncflags = "-DGUESS_ABI"', "unexpected field"),
    ],
)
def test_native_binding_manifest_rejects_invalid_input(tmp_path: Path, before, after, message) -> None:
    source = _binding_package(tmp_path, _BINDING.replace(before, after))
    with pytest.raises(IncludeResolutionError, match=message):
        PackageUniverse().resolve_for(str(source), target="macos-aarch64")


def test_native_binding_header_cannot_escape_through_symlink(tmp_path: Path) -> None:
    root = tmp_path / "package"
    source = _binding_package(root, _BINDING.replace("Native.h", "Escape.h"))
    outside = tmp_path / "Outside.h"
    outside.write_text("int external(void);\n", encoding="utf-8")
    (root / "Escape.h").symlink_to(outside)
    with pytest.raises(IncludeResolutionError, match="escapes package root"):
        PackageUniverse().resolve_for(str(source), target="macos-aarch64")


def test_native_bindings_allow_disjoint_providers_not_ambiguous_exports(tmp_path: Path) -> None:
    source = _binding_package(tmp_path, _BINDING + 'os = ["macos"]\n' + _BINDING + 'os = ["linux"]\n')
    resolved = PackageUniverse().resolve_for(str(source), target="macos-aarch64")
    assert len(resolved.native_plan.for_sources([str(tmp_path / "src/Api.btrc")]).bindings) == 1
    _manifest(tmp_path, "bindings", native=_BINDING + 'arch = ["aarch64"]\n' + _BINDING)
    with pytest.raises(IncludeResolutionError, match="overlaps a native binding"):
        PackageUniverse().resolve_for(str(source), target="linux-x86_64")


def test_native_plan_is_a_loaded_module_projection(tmp_path: Path) -> None:
    app = tmp_path / "app"
    dependency = app / "packages" / "seams"
    (dependency / "src").mkdir(parents=True)
    (dependency / "native").mkdir()
    (dependency / "src/Direct.btrc").write_text("extern int direct_native();\n", encoding="utf-8")
    (dependency / "src/Primary.btrc").write_text(
        'import "./Secondary.btrc"\nextern int primary_native();\n',
        encoding="utf-8",
    )
    (dependency / "src/Secondary.btrc").write_text("extern int secondary_native();\n", encoding="utf-8")
    for name in ("Direct", "Primary", "Secondary"):
        (dependency / f"native/{name}.c").write_text(f"int {name.lower()}_native(void) {{ return 1; }}\n")
    (dependency / "native/Common.h").write_text("#pragma once\n", encoding="utf-8")
    _manifest(
        dependency,
        "seams",
        native=(
            '\n[[native.headers]]\npath = "native/Common.h"\n'
            '\n[[native.include-directories]]\npath = "native"\n'
            '\n[[native.defines]]\nname = "SEAMS_COMMON"\nvalue = "1"\n'
            '\n[[native.sources]]\npath = "native/Direct.c"\nlanguage = "c"\nstandard = "c11"\n'
            'modules = ["Direct"]\n'
            '\n[[native.sources]]\npath = "native/Primary.c"\nlanguage = "c"\nstandard = "c11"\n'
            'modules = ["Primary"]\n'
            '\n[[native.sources]]\npath = "native/Secondary.c"\nlanguage = "c"\nstandard = "c11"\n'
            'modules = ["Secondary"]\n'
            '\n[[native.pkg-config]]\nname = "direct-native"\nmodules = ["Direct"]\n'
        ),
    )
    _manifest(app, "app", '\n[dependencies]\nseams = { path = "packages/seams" }\n')
    source = app / "src/Main.btrc"
    source.parent.mkdir()

    source.write_text("int main() { return 0; }\n", encoding="utf-8")
    pure = _compile(source)
    assert pure.successful, pure.failure
    assert pure.source_bundle is not None
    assert SourceDependencyGraph.canonical_file(str(source)) in {
        SourceDependencyGraph.canonical_file(path) for path in pure.source_bundle.graph.source_paths()
    }
    pure_plan = pure.native_plan.as_dict()
    assert [package["name"] for package in pure_plan["packages"]] == ["app"]
    for field in ("defines", "frameworks", "headers", "include-directories", "pkg-config", "units"):
        assert pure_plan[field] == []

    source.write_text("import seams.Direct\nint main() { return 0; }\n", encoding="utf-8")
    direct = _compile(source)
    assert direct.successful, direct.failure
    direct_plan = direct.native_plan.as_dict()
    assert [package["name"] for package in direct_plan["packages"]] == ["app", "seams"]
    assert direct_plan["packages"][0]["dependencies"] == {"seams": "seams"}
    assert [Path(unit["path"]).name for unit in direct_plan["units"]] == ["Direct.c"]
    assert [Path(header["path"]).name for header in direct_plan["headers"]] == ["Common.h"]
    assert direct_plan["defines"] == [{"name": "SEAMS_COMMON", "package": "seams", "value": "1"}]
    assert direct_plan["pkg-config"] == [{"name": "direct-native", "package": "seams"}]

    source.write_text("import seams.Primary\nint main() { return 0; }\n", encoding="utf-8")
    transitive = _compile(source)
    assert transitive.successful, transitive.failure
    transitive_plan = transitive.native_plan.as_dict()
    assert transitive_plan["packages"][0]["dependencies"] == {"seams": "seams"}
    assert [Path(unit["path"]).name for unit in transitive_plan["units"]] == ["Primary.c", "Secondary.c"]
    assert transitive_plan["pkg-config"] == []


def test_native_plan_names_a_definition_once_for_each_package(tmp_path: Path) -> None:
    app = tmp_path / "app"
    dependency = app / "packages" / "seams"
    (dependency / "src").mkdir(parents=True)
    (dependency / "native").mkdir()
    for name in ("First", "Second"):
        (dependency / f"src/{name}.btrc").write_text(f"extern int {name.lower()}_native();\n", encoding="utf-8")
        (dependency / f"native/{name}.c").write_text(f"int {name.lower()}_native(void) {{ return 1; }}\n")
    _manifest(
        dependency,
        "seams",
        native=(
            '\n[[native.sources]]\npath = "native/First.c"\nlanguage = "c"\nstandard = "c11"\nmodules = ["First"]\n'
            '\n[[native.sources]]\npath = "native/Second.c"\nlanguage = "c"\nstandard = "c11"\nmodules = ["Second"]\n'
            '\n[[native.defines]]\nname = "_GNU_SOURCE"\nvalue = "1"\nmodules = ["First"]\nos = ["android", "linux"]\n'
            '\n[[native.defines]]\nname = "_GNU_SOURCE"\nvalue = "1"\nmodules = ["Second"]\nos = ["linux"]\n'
        ),
    )
    _manifest(app, "app", '\n[dependencies]\nseams = { path = "packages/seams" }\n')
    source = app / "src/Main.btrc"
    source.parent.mkdir()
    source.write_text("import seams.First\nimport seams.Second\nint main() { return 0; }\n", encoding="utf-8")
    both = _compile(source)
    assert both.successful, both.failure
    plan = both.native_plan.as_dict()
    assert [Path(unit["path"]).name for unit in plan["units"]] == ["First.c", "Second.c"]
    assert plan["defines"] == [{"name": "_GNU_SOURCE", "package": "seams", "value": "1"}]


def test_nested_package_sources_belong_only_to_the_longest_root(tmp_path: Path) -> None:
    app = tmp_path / "app"
    parent = app / "packages" / "parent"
    child = parent / "child"
    for package in (parent, child):
        (package / "src").mkdir(parents=True)
        (package / "native").mkdir()
    (parent / "native/Parent.c").write_text("int parent_native(void) { return 1; }\n")
    (child / "native/Child.c").write_text("int child_native(void) { return 1; }\n")
    (child / "src/Api.btrc").write_text("extern int child_native();\n", encoding="utf-8")
    _manifest(
        parent,
        "parent",
        native=('\n[[native.sources]]\npath = "native/Parent.c"\nlanguage = "c"\nstandard = "c11"\n'),
    )
    _manifest(
        child,
        "child",
        native=('\n[[native.sources]]\npath = "native/Child.c"\nlanguage = "c"\nstandard = "c11"\nmodules = ["Api"]\n'),
    )
    _manifest(
        app,
        "app",
        '\n[dependencies]\nparent = { path = "packages/parent" }\nchild = { path = "packages/parent/child" }\n',
    )
    source = app / "src/Main.btrc"
    source.parent.mkdir()
    source.write_text("import child.Api\nint main() { return 0; }\n", encoding="utf-8")

    result = _compile(source)

    assert result.successful, result.failure
    plan = result.native_plan.as_dict()
    assert [package["name"] for package in plan["packages"]] == ["app", "child"]
    assert plan["packages"][0]["dependencies"] == {"child": "child"}
    assert [Path(unit["path"]).name for unit in plan["units"]] == ["Child.c"]


@pytest.mark.parametrize(
    ("modules", "message"),
    [
        ("[]", "modules must not be empty"),
        ('["Direct", "Direct"]', "modules contains a duplicate value"),
        ('["bad..module"]', "contains invalid module"),
        ('["Missing"]', "names unknown module"),
    ],
)
def test_native_module_scopes_fail_closed(tmp_path: Path, modules: str, message: str) -> None:
    (tmp_path / "native").mkdir()
    (tmp_path / "native/Seam.c").write_text("int seam(void) { return 1; }\n")
    _manifest(
        tmp_path,
        "app",
        native=(
            f'\n[[native.sources]]\npath = "native/Seam.c"\nlanguage = "c"\nstandard = "c11"\nmodules = {modules}\n'
        ),
    )

    with pytest.raises(ValueError, match=message):
        PackageUniverse().resolve_manifest(str(tmp_path / "btrc.toml"), target="linux-x64")


def test_one_native_record_cannot_be_split_across_module_scopes(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "native").mkdir()
    for module in ("Direct", "Other"):
        (tmp_path / f"src/{module}.btrc").write_text("extern int seam();\n", encoding="utf-8")
    (tmp_path / "native/Seam.c").write_text("int seam(void) { return 1; }\n")
    declaration = '\n[[native.sources]]\npath = "native/Seam.c"\nlanguage = "c"\nstandard = "c11"\n'
    _manifest(
        tmp_path,
        "app",
        native=declaration + 'modules = ["Direct"]\n' + declaration + 'modules = ["Other"]\n',
    )

    with pytest.raises(ValueError, match="duplicates an earlier native declaration"):
        PackageUniverse().resolve_manifest(str(tmp_path / "btrc.toml"), target="linux-x64")


def _compile_plan(plan: dict, generated_c: Path, output: Path, temporary: Path) -> None:
    toolchain = default_toolchain()
    if toolchain is None:
        pytest.skip("native package proof needs C and C++ compilers")
    cc, cxx = toolchain
    includes = [f"-I{entry['path']}" for entry in plan["include-directories"]]
    defines = [
        f"-D{entry['name']}={entry['value']}" if entry["value"] else f"-D{entry['name']}" for entry in plan["defines"]
    ]
    objects = []
    generated_object = temporary / "generated.o"
    subprocess.run(
        [
            cc,
            "-std=c11",
            "-pedantic-errors",
            "-Wall",
            "-Wextra",
            "-Werror",
            *includes,
            *defines,
            "-c",
            str(generated_c),
            "-o",
            str(generated_object),
        ],
        check=True,
        timeout=C_COMPILE_TIMEOUT,
    )
    objects.append(generated_object)
    compilers = {"c": cc, "c++": cxx, "objective-c": cc, "objective-c++": cxx}
    for index, unit in enumerate(plan["units"]):
        object_path = temporary / f"native-{index}.o"
        subprocess.run(
            [
                compilers[unit["language"]],
                f"-std={unit['standard']}",
                "-pedantic-errors",
                "-Wall",
                "-Wextra",
                "-Werror",
                *includes,
                *defines,
                "-c",
                unit["path"],
                "-o",
                str(object_path),
            ],
            check=True,
            timeout=C_COMPILE_TIMEOUT,
        )
        objects.append(object_path)
    linker = cxx if plan["linker-language"] == "c++" else cc
    subprocess.run(
        [linker, *(str(path) for path in objects), "-lm", "-o", str(output)], check=True, timeout=C_COMPILE_TIMEOUT
    )


def test_recursive_aliases_lock_and_native_plan_are_canonical() -> None:
    source = EXAMPLE / "src" / "Main.btrc"
    packages = PackageUniverse().resolve_for(str(source), target="linux-x64")

    assert packages.root_package == "native_app"
    assert sorted(packages.nodes) == ["leaf", "middle", "native_app"]
    middle = packages.paths_for_import("middle.Api", str(source))[0]
    assert packages.paths_for_import("leaf.Api", middle)[0].endswith("packages/leaf/src/Api.btrc")

    plan_text = packages.native_plan.canonical_json()
    assert plan_text == packages.native_plan.canonical_json()
    plan = json.loads(plan_text)
    assert plan["schema"] == NATIVE_LINK_PLAN_SCHEMA == 5
    assert plan["target"] == plan_target("linux-x86_64")
    assert plan["toolchain"] == {
        "sysroot": {"identity": "", "kind": "none", "name": ""},
        "target-arguments": ["--target=x86_64-unknown-linux-gnu"],
    }
    assert plan["linker-language"] == "c++"
    assert [(unit["package"], unit["language"]) for unit in plan["units"]] == [
        ("leaf", "c"),
        ("middle", "c++"),
    ]
    assert plan["frameworks"] == []
    assert plan["pkg-config"] == []

    lock = json.loads((EXAMPLE / "btrc.lock").read_text(encoding="utf-8"))
    assert lock["schema"] == PACKAGE_GRAPH_LOCK_SCHEMA
    assert lock["root"] == "native_app"
    assert [package["name"] for package in lock["packages"]] == ["leaf", "middle", "native_app"]
    assert lock["packages"][1]["dependencies"] == {"leaf": "leaf"}


def test_platform_predicates_cover_objc_objcxx_frameworks_and_pkg_config() -> None:
    source = EXAMPLE / "src" / "Main.btrc"
    darwin = PackageUniverse().resolve_for(str(source), target="macos-arm64").native_plan.as_dict()
    windows = PackageUniverse().resolve_for(str(source), target="windows-x64").native_plan.as_dict()

    assert [unit["language"] for unit in darwin["units"]] == ["c", "c++", "objective-c", "objective-c++"]
    assert darwin["frameworks"] == [{"name": "Foundation", "package": "middle"}]
    assert darwin["pkg-config"] == []
    assert windows["frameworks"] == []
    assert windows["pkg-config"] == [{"name": "native-package-proof", "package": "middle"}]


def test_same_native_name_with_disjoint_platform_predicates_is_not_duplicate(
    tmp_path: Path,
) -> None:
    native = (
        '\n[[native.pkg-config]]\nname = "platform-native"\nos = ["macos"]\n'
        '\n[[native.pkg-config]]\nname = "platform-native"\nos = ["linux"]\n'
    )
    _manifest(tmp_path, "app", native=native)

    darwin = PackageUniverse().resolve_manifest(str(tmp_path / "btrc.toml"), target="macos-arm64").native_plan.as_dict()
    linux = PackageUniverse().resolve_manifest(str(tmp_path / "btrc.toml"), target="linux-x64").native_plan.as_dict()

    expected = [{"name": "platform-native", "package": "app"}]
    assert darwin["pkg-config"] == expected
    assert linux["pkg-config"] == expected


def test_system_libraries_follow_their_platform_predicates(tmp_path: Path) -> None:
    # Library.COM's link records: present in a plan exactly when one is selected.
    native = '\n[[native.libraries]]\nname = "ole32"\nos = ["windows"]\n\n[[native.libraries]]\nname = "uuid"\nos = ["windows"]\n'
    _manifest(tmp_path, "app", native=native)

    windows = PackageUniverse().resolve_manifest(str(tmp_path / "btrc.toml"), target="windows-x64").native_plan
    linux = PackageUniverse().resolve_manifest(str(tmp_path / "btrc.toml"), target="linux-x64").native_plan

    assert windows.as_dict()["libraries"] == [{"name": "ole32", "package": "app"}, {"name": "uuid", "package": "app"}]
    assert "libraries" not in linux.as_dict()
    assert '"libraries":[{"name":"ole32","package":"app"}' in windows.canonical_json()


def test_system_library_names_are_plain_names(tmp_path: Path) -> None:
    _manifest(tmp_path, "app", native='\n[[native.libraries]]\nname = "ole32 -lbad"\n')
    with pytest.raises(ValueError, match=r"native.libraries\[0\].name contains unsupported characters"):
        PackageUniverse().resolve_manifest(str(tmp_path / "btrc.toml"), target="windows-x64")


def _read_headers_for(monkeypatch: pytest.MonkeyPatch, directory: Path, target: str) -> None:
    for name, value in cross_target_environment(directory, target, {}).items():
        monkeypatch.setenv(name, value)


def test_reference_compiler_result_plan_compiles_links_and_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = EXAMPLE / "src" / "Main.btrc"
    _read_headers_for(monkeypatch, tmp_path, "linux-x86_64")
    result = Compiler().compile(
        source.read_text(encoding="utf-8"),
        str(source),
        CompilerOptions(include_stdlib=False, use_cache=False, target="linux-x86_64"),
    )

    assert result.successful, result.failure
    assert result.c_source is not None
    generated = tmp_path / "program.c"
    generated.write_text(result.c_source, encoding="utf-8")
    executable = tmp_path / "program"
    _compile_plan(result.native_plan.as_dict(), generated, executable, tmp_path)
    completed = subprocess.run([str(executable)], capture_output=True, check=True, text=True, timeout=RUN_TIMEOUT)
    assert completed.stdout == "PASS: native package graph\n"


def test_cli_atomically_emits_plan_sidecar(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = EXAMPLE / "src" / "Main.btrc"
    _read_headers_for(monkeypatch, tmp_path, "linux-x64")
    generated = tmp_path / "program.c"
    plan = tmp_path / "program.link.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "btrcpy",
            str(source),
            "--no-stdlib",
            "--no-cache",
            "--target",
            "linux-x64",
            "--emit-link-plan",
            str(plan),
            "-o",
            str(generated),
        ],
    )

    assert compiler_main() == 0
    assert generated.is_file()
    payload = json.loads(plan.read_text(encoding="utf-8"))
    assert payload["schema"] == NATIVE_LINK_PLAN_SCHEMA
    assert payload["units"][1]["language"] == "c++"


@pytest.mark.parametrize(
    ("requested", "expected"),
    (
        ("linux-x86_64", plan_target("linux-x86_64")),
        ("linux-x64", plan_target("linux-x86_64")),
        ("macos-arm64", plan_target("macos-aarch64")),
        ("macos-x86_64", plan_target("macos-x86_64")),
        ("windows-x86_64", plan_target("windows-x86_64")),
        ("ios-arm64-simulator", plan_target("ios-aarch64-simulator")),
        ("android-x86_64", plan_target("android-x86_64")),
        ("windows-aarch64-msvc", plan_target("windows-aarch64-msvc")),
    ),
)
@pytest.mark.parametrize(
    "manifest", (None, 'manifest-version = 1\n\n[package]\nname = "p"\n', '[package]\nname = "p"\n')
)
def test_requested_target_reaches_the_plan_without_a_native_section(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    requested: str,
    expected: dict[str, str],
    manifest: str | None,
) -> None:
    """--target governs the plan even when nothing declares native sources.

    A source with no manifest, and a legacy manifest that predates the native
    section, both produce an empty plan. That plan still has a target, and it
    is the requested one -- inferring the host instead is invisible whenever
    the host happens to be the target, so this asks for every target rather
    than the one the test machine runs.
    """

    root = tmp_path / "package"
    root.mkdir()
    if manifest is not None:
        (root / "btrc.toml").write_text(manifest, encoding="utf-8")
    source = root / "Main.btrc"
    source.write_text("int main() { return 0; }\n", encoding="utf-8")
    plan = tmp_path / "program.link.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "btrcpy",
            str(source),
            "--no-stdlib",
            "--no-cache",
            "--target",
            requested,
            "--emit-link-plan",
            str(plan),
            "-o",
            str(tmp_path / "program.c"),
        ],
    )

    assert compiler_main() == 0
    payload = json.loads(plan.read_text(encoding="utf-8"))
    assert payload["target"] == expected
    assert payload["units"] == []


def test_dependency_local_aliases_form_a_diamond_once(tmp_path: Path) -> None:
    leaf = tmp_path / "leaf"
    _manifest(leaf, "leaf")
    for name in ("left", "right"):
        _manifest(
            tmp_path / name,
            name,
            '\n[dependencies]\nshared = { path = "../leaf" }\n',
        )
    app = tmp_path / "app"
    _manifest(
        app,
        "app",
        '\n[dependencies]\nl = { path = "../left" }\nr = { path = "../right" }\n',
    )

    resolved = PackageUniverse().resolve_manifest(str(app / "btrc.toml"), target="linux-x64")

    assert sorted(resolved.nodes) == ["app", "leaf", "left", "right"]
    assert resolved.nodes["left"].dependencies == {"shared": "leaf"}
    assert resolved.nodes["right"].dependencies == {"shared": "leaf"}
    assert [package["name"] for package in resolved.native_plan.as_dict()["packages"]].count("leaf") == 1


def test_recursive_package_cycle_reports_the_path(tmp_path: Path) -> None:
    a = tmp_path / "a"
    b = tmp_path / "b"
    _manifest(a, "a", '\n[dependencies]\nb = { path = "../b" }\n')
    _manifest(b, "b", '\n[dependencies]\na = { path = "../a" }\n')

    with pytest.raises(ValueError, match=r"package dependency cycle: a -> b -> a"):
        PackageUniverse().resolve_manifest(str(a / "btrc.toml"), target="linux-x64")


def test_schema_three_lock_rejects_malformed_nested_graph(tmp_path: Path) -> None:
    _manifest(tmp_path, "app")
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
                "schema": PACKAGE_GRAPH_LOCK_SCHEMA,
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(LockfileError, match="invalid schema-3 package"):
        PackageUniverse().resolve_manifest(str(tmp_path / "btrc.toml"), target="linux-x64")


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ('manifest-version = 1\nunknown = true\n[package]\nname = "bad"\n', "unexpected field"),
        (
            'manifest-version = 1\n[package]\nname = "bad"\n[dependencies]\nx = { path = "x", git = "g" }\n',
            "exactly one of path or git",
        ),
        (
            'manifest-version = 1\n[package]\nname = "bad"\n[[native.sources]]\npath = "x.c"\n'
            'language = "rust"\nstandard = "c11"\n',
            "language is unsupported",
        ),
    ],
)
def test_strict_manifest_failures_are_precise(tmp_path: Path, body: str, message: str) -> None:
    (tmp_path / "btrc.toml").write_text(body, encoding="utf-8")

    with pytest.raises(ValueError, match=message):
        PackageUniverse().resolve_manifest(str(tmp_path / "btrc.toml"), target="linux-x64")


def test_compile_wraps_strict_manifest_failures_as_package_diagnostics(tmp_path: Path) -> None:
    source = tmp_path / "Main.btrc"
    source.write_text("int main() { return 0; }\n", encoding="utf-8")
    (tmp_path / "btrc.toml").write_text(
        'manifest-version = 1\n[package]\nname = "app"\ninvalid = true\n',
        encoding="utf-8",
    )

    result = Compiler().compile(source.read_text(), str(source), CompilerOptions(include_stdlib=False))

    assert not result.successful
    assert result.failure is not None
    assert result.failure.kind.value == "package"
    assert "unexpected field" in result.failure.message


@pytest.mark.parametrize(
    "damage",
    [
        None,
        "target",
        "unit-count",
        "unit-path",
        "unit-order",
        "unit-digest",
        "source",
        "duplicate",
        "memory",
        "unknown",
        "name",
    ],
)
def test_restore_cached_native_adapters_validates_resolved_plan(damage):
    from dataclasses import replace

    from src.compiler.python.frontend.packages import NativeGeneratedUnit

    resolved = NativeLinkPlan.empty(PackageTarget.parse("macos-aarch64"))
    cached = replace(
        resolved,
        generated_units=(NativeGeneratedUnit("Adapter", "c++", "c++17", "raii", "// adapter\n"),),
    ).with_emitted_units("/tmp/output", 2, ("int first;\n", "int second;\n"))
    data = cached.as_dict()
    if damage == "target":
        data["target"]["os"] = "linux"
    elif damage == "unit-count":
        data["emitted-units"].pop()
    elif damage == "unit-path":
        data["emitted-units"][0] = "/tmp/wrong.unit-1.c"
    elif damage == "unit-order":
        data["emitted-units"].reverse()
    elif damage == "unit-digest":
        data["emitted-unit-digests"][1] = NativeLinkPlan.unit_digest("int changed;\n")
    elif damage == "source":
        data["generated-units"][0]["source"] = None
    elif damage == "duplicate":
        data["generated-units"].append(dict(data["generated-units"][0]))
    elif damage == "memory":
        data["generated-units"][0]["memory-management"] = "manual"
    elif damage == "unknown":
        data["untracked"] = True
    elif damage == "name":
        data["generated-units"][0]["name"] = "../escape"
    serialized = json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n"
    restored = resolved.with_cached_artifacts(serialized, 2, "/tmp/output", ("int first;\n", "int second;\n"))
    if damage is None:
        assert restored == cached
    else:
        assert restored is None


def _product(base: Path, library: Path, *, linked: bool) -> Path:
    """A repository and a test package of its own that share a library.

    The library is a link to `library`, as a checkout has it, or a copy, as
    a build places it. The repository declares it twice, by two spellings of
    one path; the test package declares it from where it lies.
    """

    repo = base / "repo"
    _manifest(
        repo,
        "product",
        '\n[dependencies]\ntestkit = { path = "tests/testkit" }\nkit = { path = "./tests/../tests/testkit/" }\n',
    )
    unit = repo / "tests/unit"
    _manifest(unit, "unit", '\n[dependencies]\ntestkit = { path = "../testkit" }\n')
    for directory in (repo / "src", unit / "src"):
        directory.mkdir()
    (unit / "src/Main.btrc").write_text("import testkit.Kit\nint main() { return kit_value() - 2; }\n")
    (repo / "src/Main.btrc").write_text("import testkit.Kit\nint main() { return kit_value() - 2; }\n")
    if linked:
        (repo / "tests/testkit").symlink_to(library, target_is_directory=True)
    else:
        shutil.copytree(library, repo / "tests/testkit")
    return repo


def _library(store: Path) -> Path:
    library = store / "0123-testkit"
    _manifest(library, "testkit")
    (library / "src").mkdir()
    (library / "src/Kit.btrc").write_text("int kit_value() { return 2; }\n")
    return library


def _locks(repo: Path) -> tuple[bytes, bytes]:
    """The locks of the repository and of its test package, each from a compile of its own entry."""

    for entry in (repo / "src/Main.btrc", repo / "tests/unit/src/Main.btrc"):
        result = _compile(entry)
        assert result.failure is None, result.failure
    return (repo / "btrc.lock").read_bytes(), (repo / "tests/unit/btrc.lock").read_bytes()


def test_a_lock_is_the_same_text_in_every_checkout_and_through_a_link(tmp_path: Path) -> None:
    """A tracked lock may not say where its checkout lies, or where a link in it leads."""

    library = _library(tmp_path / "store")
    shallow = _product(tmp_path / "a", library, linked=True)
    deep = _product(tmp_path / "one/two/three/four/five", library, linked=True)
    built = _product(tmp_path / "build/sandbox", library, linked=False)

    locks = _locks(shallow)
    assert _locks(deep) == locks and _locks(built) == locks
    whole, test = (json.loads(lock) for lock in locks)
    # Each package by the path its manifest declares, normalised, from the lock's own package.
    assert {package["name"]: package["source"] for package in whole["packages"]} == {
        "product": {"path": "."},
        "testkit": {"path": os.path.join("tests", "testkit")},
    }
    assert {package["name"]: package["source"] for package in test["packages"]} == {
        "testkit": {"path": os.path.join("..", "testkit")},
        "unit": {"path": "."},
    }
    for lock in locks:
        assert b"store" not in lock and str(tmp_path).encode() not in lock
    # The library is one package, by whichever spelling of its path a manifest reaches it.
    assert whole["packages"][0]["dependencies"] == {"kit": "testkit", "testkit": "testkit"}


def test_a_lock_in_the_old_form_is_rewritten_once(tmp_path: Path) -> None:
    library = _library(tmp_path / "store")
    repo = _product(tmp_path / "checkout", library, linked=True)
    current, _ = _locks(repo)
    # What the compiler used to write: the route from this checkout to where the link leads.
    old = json.loads(current)
    for package in old["packages"]:
        if package["name"] == "testkit":
            package["source"]["path"] = os.path.relpath(library, repo)
    lock = repo / "btrc.lock"
    lock.write_text(json.dumps(old, sort_keys=True, separators=(",", ":")), encoding="utf-8")
    assert b"store" in lock.read_bytes()

    assert _compile(repo / "src/Main.btrc").failure is None
    assert lock.read_bytes() == current
    written = lock.stat().st_mtime_ns
    assert _compile(repo / "src/Main.btrc").failure is None
    assert lock.read_bytes() == current and lock.stat().st_mtime_ns == written


def test_a_dependency_of_a_linked_package_is_named_through_the_link(tmp_path: Path) -> None:
    """`..` from a linked package is its real parent, so the lock steps back over directories only."""

    store = tmp_path / "store"
    library = _library(store)
    (library / "btrc.toml").write_text(
        (library / "btrc.toml").read_text() + '\n[dependencies]\nhelper = { path = "../helper" }\n'
    )
    _manifest(store / "helper", "helper")
    locks = []
    for base in (tmp_path / "a", tmp_path / "deeper/down/here"):
        repo = _product(base, library, linked=True)
        # A directory that is not the helper lies where a textual `tests/testkit/..` would look.
        (repo / "tests/helper").mkdir()
        whole, _ = _locks(repo)
        locks.append(whole)
        sources = {package["name"]: package["source"]["path"] for package in json.loads(whole)["packages"]}
        assert sources["helper"] == os.path.join("tests", "testkit", "..", "helper")
        assert os.path.realpath(repo / sources["helper"]) == os.path.realpath(store / "helper")
    assert locks[0] == locks[1]
    assert PackageUniverse._locked_route(str(tmp_path), "a/b", str(tmp_path / "a/c"), "../c") == os.path.join("a", "c")
    # An absolute declaration has no text of its own: it keeps the route to where it resolved.
    assert PackageUniverse._locked_route(str(tmp_path / "a"), ".", str(store), str(store)) == os.path.join(
        "..", "store"
    )


def test_every_checked_in_lock_matches_its_manifests():
    """A lock records each path manifest's hash and the hash of the package graph.

    A stale one is rewritten by the first compile that resolves it, which
    leaves a test run with a modified source tree.
    """

    locks = sorted(lock for tree in ("src", "tests") for lock in (REPO / tree).rglob("btrc.lock"))
    assert REPO / "src/stdlib/btrc.lock" in locks and EXAMPLE / "btrc.lock" in locks
    stale = []
    for lock in locks:
        document = json.loads(lock.read_text(encoding="utf-8"))
        packages = document["packages"]
        graph = json.dumps(packages, sort_keys=True, separators=(",", ":")).encode()
        if hashlib.sha256(graph).hexdigest() != document["manifest-hash"]:
            stale.append(f"{lock.relative_to(REPO)}: package graph")
        for package in packages:
            source = package["source"].get("path")
            if source is None:
                continue
            manifest = lock.parent / source / "btrc.toml"
            if hashlib.sha256(manifest.read_bytes()).hexdigest() != package["manifest-hash"]:
                stale.append(f"{lock.relative_to(REPO)}: {package['name']}")
    assert stale == []


class RecordingPackageStore(PackageFileStore):
    """A package file store that keeps the path of a lock a resolution would publish, and writes nothing."""

    def __init__(self) -> None:
        super().__init__()
        self.published: list[str] = []

    def write_json(self, path: str, payload, *, file_mode: int | None = None) -> None:
        self.published.append(path)


def _listed(name: str, *selection: str) -> list[str]:
    """The repository's files called ``name`` that ``git ls-files`` selects."""

    # A container mounts the checkout under another uid; git refuses such a
    # repository unless told the directory is safe.
    listing = subprocess.run(
        ["git", "-c", "safe.directory=*", "ls-files", "-z", *selection, "--", name, f"*/{name}"],
        capture_output=True,
        check=True,
        cwd=REPO,
        text=True,
        timeout=TOOL_TIMEOUT,
    ).stdout
    return sorted(path for path in listing.split("\0") if path)


def test_resolving_a_checked_in_package_publishes_no_lock():
    """Every package in the repository is locked before a test compiles it.

    Tests compile the packages under ``tests/`` where they lie, and a compile
    publishes the lock of a root package whose lock is absent or stale, so a
    run that started from a clean tree would end with a modified one. Each
    manifest therefore has a tracked lock that is byte for byte what a compile
    writes (the reference compares the parsed document, btrcc the text), or is
    a path package of an enclosing lock, as a stdlib group is, and publishes
    none. Nothing in a lock names a host or a target, so one row decides it.
    """

    listed = _listed("btrc.toml", "--cached", "--others", "--exclude-standard")
    manifests = [path for path in listed if (REPO / path).is_file()]
    tracked = set(_listed("btrc.lock", "--cached"))
    problems = []
    current = set()
    for relative in manifests:
        manifest = REPO / relative
        lock = manifest.parent / "btrc.lock"
        name = lock.relative_to(REPO).as_posix()
        store = RecordingPackageStore()
        PackageUniverse(file_store=store).resolve_manifest(str(manifest), target="linux-x86_64")
        if store.published:
            assert store.published == [os.path.realpath(lock)]
            problems.append(f"{name}: {'stale' if lock.exists() else 'missing'}")
        elif lock.exists():
            current.add(name)
            document = json.loads(lock.read_text(encoding="utf-8"))
            written = json.dumps(document, allow_nan=False, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
            if lock.read_bytes() != written.encode():
                problems.append(f"{name}: not the text a compile writes")
            if name not in tracked:
                problems.append(f"{name}: not tracked")
    # To repair one: compile a module of the package where it lies, then commit the lock that leaves.
    assert not problems, "\n".join(problems)
    assert {"src/stdlib/btrc.lock", "tests/fixtures/native-package/btrc.lock"} <= current
    # An untracked lock is one a run left behind, beside a manifest or not.
    assert _listed("btrc.lock", "--others", "--exclude-standard") == []
