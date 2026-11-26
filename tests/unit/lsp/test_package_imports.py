"""LSP package-import integration and explicit resolution isolation."""

from __future__ import annotations

import json
import os

import pytest

import src.compiler.python.frontend.packages as pkg
from src.compiler.python.frontend.packages import PackageFileStore
from src.devex.lsp.workspace import cache as package_resolution
from src.devex.lsp.workspace.workspace import Workspace
from tests.unit.lsp.lsphelp import compute_diagnostics


def _path_dependency_project(root, marker: str):
    dependency = root / f"shared-{marker}"
    (dependency / "src").mkdir(parents=True)
    module = dependency / "src" / "shared.btrc"
    module.write_text(f"int shared_{marker}() {{ return 1; }}\n")

    app = root / f"app-{marker}"
    app.mkdir()
    (app / "btrc.toml").write_text(f'[dependencies]\nshared = {{ path = "../shared-{marker}" }}\n')
    source = f"import shared;\nint main() {{ return shared_{marker}(); }}\n"
    active = app / "Main.btrc"
    active.write_text(source)
    return active, source, module


def test_package_imports_are_scoped_to_each_document_root(tmp_path):
    first_path, first_source, first_module = _path_dependency_project(tmp_path, "first")
    second_path, second_source, second_module = _path_dependency_project(tmp_path, "second")
    workspace = Workspace()

    first = workspace.compose(workspace.parse_active(str(first_path), first_source))
    assert first.import_errors == []
    assert [unit.path for unit in first.imported] == [str(first_module)]

    second = workspace.compose(workspace.parse_active(str(second_path), second_source))
    assert second.import_errors == []
    assert [unit.path for unit in second.imported] == [str(second_module)]

    for active in (first_path, second_path):
        lock = json.loads((active.parent / "btrc.lock").read_text())
        assert lock["schema"] == pkg.LOCK_SCHEMA


def test_broken_manifest_reports_error_without_leaking_package_state(tmp_path):
    app = tmp_path / "broken"
    app.mkdir()
    (app / "btrc.toml").write_text('[dependencies]\nbad = { version = "unsupported" }\n')
    source = "import bad;\nint main() { return 0; }\n"
    active = app / "Main.btrc"
    workspace = Workspace()
    composition = workspace.compose(workspace.parse_active(str(active), source))
    assert any("package resolution failed" in message for _, message in composition.import_errors)

    valid_path, valid_source, valid_module = _path_dependency_project(
        tmp_path,
        "recovered",
    )
    valid = workspace.compose(workspace.parse_active(str(valid_path), valid_source))
    assert valid.import_errors == []
    assert [unit.path for unit in valid.imported] == [str(valid_module)]


def test_unchanged_manifest_reuses_workspace_package_resolution(tmp_path, monkeypatch):
    active, source, module = _path_dependency_project(tmp_path, "cached")
    workspace = Workspace()
    first = workspace.compose(workspace.parse_active(str(active), source))
    assert [unit.path for unit in first.imported] == [str(module)]

    def unexpected_resolution(_input_path, target=None):
        raise AssertionError("warm keystroke re-resolved unchanged packages")

    monkeypatch.setattr(
        workspace._package_cache.resolver,
        "resolve_for",
        unexpected_resolution,
    )
    second = workspace.compose(workspace.parse_active(str(active), source + "\n"))
    assert second.import_errors == []
    assert [unit.path for unit in second.imported] == [str(module)]


def test_package_resolution_retries_when_manifest_changes_during_save(tmp_path, monkeypatch):
    manifest = tmp_path / "btrc.toml"
    manifest.write_text("[dependencies]\nold = '../old'\n")
    active = tmp_path / "Main.btrc"
    calls = []

    core = pkg.PackageUniverse()
    monkeypatch.setattr(core, "find_manifest", lambda _start: str(manifest))

    def resolve(_input_path, target=None):
        calls.append(manifest.read_text())
        if len(calls) == 1:
            manifest.write_text("[dependencies]\nfresh = '../fresh'\n")
            return pkg.ResolvedPackages(
                str(manifest),
                {"old": {"path": "../old"}},
            )
        return pkg.ResolvedPackages(
            str(manifest),
            {"fresh": {"path": "../fresh"}},
        )

    monkeypatch.setattr(core, "resolve_for", resolve)
    resolver = package_resolution.PackageResolutionCache(core)

    expected = pkg.ResolvedPackages(
        str(manifest),
        {"fresh": {"path": "../fresh"}},
    )
    assert resolver.resolve_for(str(active)) == expected
    assert len(calls) == 2
    assert resolver.resolve_for(str(active)) == expected
    assert len(calls) == 2


def test_package_resolution_never_caches_repeatedly_changing_inputs(tmp_path, monkeypatch):
    manifest = tmp_path / "btrc.toml"
    manifest.write_text("[dependencies]\n")
    active = tmp_path / "Main.btrc"
    calls = []

    core = pkg.PackageUniverse()
    monkeypatch.setattr(core, "find_manifest", lambda _start: str(manifest))

    def unstable(_input_path, target=None):
        calls.append(len(calls) + 1)
        manifest.write_text(f"[dependencies]\ndep = '../version-{len(calls)}'\n")
        return pkg.ResolvedPackages(
            str(manifest),
            {"dep": {"path": f"../version-{len(calls)}"}},
        )

    monkeypatch.setattr(core, "resolve_for", unstable)
    resolver = package_resolution.PackageResolutionCache(core)

    with pytest.raises(pkg.IncludeResolutionError, match="changed repeatedly"):
        resolver.resolve_for(str(active))

    assert len(calls) == resolver._STABLE_RESOLUTION_ATTEMPTS
    assert resolver._entries == {}


def test_package_fingerprints_digest_contents_and_report_absence(tmp_path):
    package_input = tmp_path / "package-input"
    package_input.write_bytes(b"12345")

    resolver = package_resolution.PackageResolutionCache()
    digest = resolver._file_digest(str(package_input))
    assert digest[0] == "sha256"
    assert resolver._file_digest(str(tmp_path / "missing")) == ("missing",)

    package_input.write_bytes(b"123456")
    assert resolver._file_digest(str(package_input)) != digest


def test_package_fingerprints_use_the_resolver_owned_store(
    tmp_path,
    monkeypatch,
):
    package_input = tmp_path / "btrc.toml"
    package_input.write_bytes(b"12345")
    store = PackageFileStore()
    reader = pkg.PackageManifestReader(file_store=store)
    core = pkg.PackageUniverse(file_store=store, manifest_reader=reader)
    resolver = package_resolution.PackageResolutionCache(core)
    opened = []
    open_regular_binary = store.open_regular_binary

    def track_open(path, *, follow_symlinks=False):
        opened.append((path, follow_symlinks))
        return open_regular_binary(path, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(store, "open_regular_binary", track_open)

    fingerprint = resolver._fingerprint(str(package_input))

    assert fingerprint[0][0] == "sha256"
    assert opened[0] == (str(package_input), True)


def test_symlinked_manifest_fingerprint_tracks_its_resolved_contents(tmp_path):
    target = tmp_path / "manifest-target.toml"
    target.write_text("[dependencies]\n")
    manifest = tmp_path / "btrc.toml"
    try:
        manifest.symlink_to(target)
    except OSError as error:
        pytest.skip(f"file symlinks unavailable: {error}")
    resolver = package_resolution.PackageResolutionCache()

    before = resolver._fingerprint(str(manifest))
    target.write_text("[dependencies]\ndep = '../dep'\n")
    after = resolver._fingerprint(str(manifest))

    assert before[0][0] == "sha256"
    assert after[0][0] == "sha256"
    assert before != after


def test_workspace_package_resolution_cache_is_lru_bounded(tmp_path, monkeypatch):
    core = pkg.PackageUniverse()
    monkeypatch.setattr(
        core,
        "find_manifest",
        lambda start: f"{start}/btrc.toml",
    )
    monkeypatch.setattr(
        core,
        "resolve_for",
        lambda input_path, target=None: pkg.ResolvedPackages.empty(target),
    )
    resolver = package_resolution.PackageResolutionCache(core)

    for index in range(resolver._ENTRY_CACHE_MAX + 5):
        resolver.resolve_for(str(tmp_path / str(index) / "Main.btrc"))

    assert len(resolver._entries) == resolver._ENTRY_CACHE_MAX
    evicted = os.path.normcase(os.path.realpath(tmp_path / "0" / "btrc.toml"))
    assert evicted not in resolver._entries


def test_workspace_import_composition_has_no_source_byte_ceiling(tmp_path):
    active, source, module = _path_dependency_project(tmp_path, "unbounded")
    module.write_text(
        module.read_text() + "".join(f"int filler_{index} = {index};\n" for index in range(20000)),
    )
    workspace = Workspace()

    composition = workspace.compose(workspace.parse_active(str(active), source))

    assert composition.import_errors == []
    assert [unit.path for unit in composition.imported] == [str(module)]


def test_workspace_composition_is_iterative_and_unbounded_in_depth(tmp_path):
    depth = 512
    project = tmp_path / "deep"
    project.mkdir()
    (project / "btrc.toml").write_text("[dependencies]\n")
    for index in range(depth):
        module = project / f"level_{index}.btrc"
        if index + 1 < depth:
            module.write_text(f'import "./level_{index + 1}.btrc";\nint value_{index}() {{ return {index}; }}\n')
        else:
            module.write_text(f"int value_{index}() {{ return {index}; }}\n")
    active = project / "Main.btrc"
    source = 'import "./level_0.btrc";\nint main() { return value_0(); }\n'
    active.write_text(source)
    workspace = Workspace()

    composition = workspace.compose(workspace.parse_active(str(active), source))

    assert composition.import_errors == []
    assert len(composition.imported) == depth


def test_diagnostic_snapshot_invalidates_when_import_error_changes(tmp_path):
    app = tmp_path / "app"
    dependency = tmp_path / "dep"
    app.mkdir()
    dependency.mkdir()
    manifest = app / "btrc.toml"
    manifest.write_text("[dependencies]\n")
    active = app / "Main.btrc"
    source = "import dep;\nint main() { return 0; }\n"

    first = compute_diagnostics(active.as_uri(), source)
    first_messages = [diagnostic.message for diagnostic in first.diagnostics]
    assert any("dep" in message for message in first_messages)

    manifest.write_text('[dependencies]\ndep = { path = "../dep" }\n')
    second = compute_diagnostics(active.as_uri(), source)
    second_messages = [diagnostic.message for diagnostic in second.diagnostics]

    assert second is not first
    assert second_messages != first_messages
    assert any("dependency 'dep'" in message for message in second_messages)
