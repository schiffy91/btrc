"""The two package archive repositories write and authenticate the same files.

`PackageArtifactRepository` in `artifacts/package_archive.py` and in
`artifacts/PackageArchive.btrc` are given one request and one toolchain stamp:
the four published files must be the same bytes, each must load the other's
archive, and each must refuse a damaged one with the same words.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

import pytest

from src.compiler.python.abi.generated import TARGET_SPEC_FINGERPRINT
from src.compiler.python.application.compiler import Compiler
from src.compiler.python.artifacts.package_archive import PackageArchiveError, PackageArtifactRepository

REPO = Path(__file__).resolve().parents[3]
STAMP = "source:" + "5" * 64
pytestmark = pytest.mark.skipif(os.name == "nt", reason="package archive publication is POSIX-only in btrcc")


class _Stamp:
    """A fingerprint whose compiler identity is fixed for the test."""

    def __init__(self, identity: str = STAMP) -> None:
        self.identity = identity

    def compiler_identity(self) -> str:
        return self.identity

    def digest(self, scope: str = "full") -> str:
        return self.identity


@pytest.fixture(scope="module")
def archive_driver(selfhost_driver) -> Path:
    flags = ["-O0", "-pedantic-errors", "-Wall", "-Wextra", "-Werror"]
    return selfhost_driver(REPO / "tests/unit/btrc/fixtures/PackageArchiveDriver.btrc", compile_flags=flags)


def _target() -> str:
    target = Compiler.select_target(None)
    assert isinstance(target, str)
    return target


def _metadata(variant: str) -> dict:
    metadata = {
        "exports": ["Core.Point", "Core.Stats"],
        "function_declarations": ["Point_new", "Point_new", "strlen"],
        "functions": ["Point_destroy", "Point_new"],
        "generated_units": [],
        "global_decl_names": ["g_count"],
        "gpu_kernels": [],
        "helpers": ["__btrc_arc_release", "__btrc_strdup"],
        "macros": [
            {"name": "_DEFAULT_SOURCE", "params": None, "replacement": ""},
            {"name": "LIMIT", "params": None, "replacement": "(1 << 4)"},
        ],
        "native_units": [],
        "shared_helpers": ["__btrc_arc_release"],
        "types": ["Point", "Stats"],
    }
    if variant == "escapes":
        metadata["macros"] = [
            {"name": "QUOTED", "params": [], "replacement": 'text("a\\\\b\t\x01\x7f é 模块")'},
            {"name": "PAIR", "params": ["left", "right"], "replacement": "((left) + (right))"},
        ]
        metadata["native_units"] = ["/work/space é/gain.c", '/work/quote".c']
        metadata["generated_units"] = ["adapter"]
        metadata["gpu_kernels"] = ["blur"]
    elif variant == "empty":
        for field in metadata:
            metadata[field] = []
    metadata["error_return"] = True
    metadata["blocking_effects"] = ["Point.save\tblocking_io"] if variant != "empty" else []
    metadata["effect_clauses"] = ["E\t1\t1", "T:Point_new\tR\t1"] if variant != "empty" else []
    return metadata


def _request(root: Path, out_dir: Path, variant: str = "plain") -> dict:
    package_root = root / "pkg"
    (package_root / "src").mkdir(parents=True, exist_ok=True)
    sources = {
        package_root / "btrc.toml": 'manifest-version = 1\n\n[package]\nname = "pkg"\n',
        package_root / "src" / "Point.btrc": "int pointValue() { return 1; }\n",
        package_root / "src" / "Empty.btrc": "",
    }
    for path, text in sources.items():
        path.write_text(text, encoding="utf-8")
    return {
        "mode": "publish",
        "toolchain": STAMP,
        "out_dir": str(out_dir),
        "package": "pkg",
        "package_root": str(package_root),
        "sources": {
            str(path.resolve()): hashlib.sha256(text.encode("utf-8")).hexdigest() for path, text in sources.items()
        },
        "header": "#ifndef BTRC_PKG_PKG_H\n#define BTRC_PKG_PKG_H\nint pointValue(void);\n#endif\n",
        "implementation": '#include "pkg.h"\n\nint pointValue(void) {\n    return 1;\n}\n\n',
        "link_plan": '{"schema":5,"units":[]}\n',
        "metadata": _metadata(variant),
        "target": _target(),
    }


def _drive(driver: Path, root: Path, request: dict) -> subprocess.CompletedProcess[str]:
    path = root / "request.json"
    path.write_text(json.dumps(request, ensure_ascii=False), encoding="utf-8")
    return subprocess.run([str(driver), str(path)], cwd=REPO, capture_output=True, text=True, timeout=60)


def _publish_reference(request: dict) -> dict:
    return PackageArtifactRepository(fingerprint=_Stamp(request["toolchain"])).publish(
        request["out_dir"],
        request["package"],
        request["package_root"],
        request["sources"],
        request["header"],
        request["implementation"],
        request["link_plan"],
        request["metadata"],
        request["target"],
    )


def _files(directory: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in sorted(directory.iterdir()) if not path.name.startswith(".")}


@pytest.mark.parametrize("variant", ["plain", "escapes", "empty"])
def test_repositories_publish_the_same_archive(tmp_path: Path, archive_driver: Path, variant: str) -> None:
    reference = _request(tmp_path, tmp_path / "reference", variant)
    manifest = _publish_reference(reference)
    selfhost = {**reference, "out_dir": str(tmp_path / "nested" / "selfhost")}
    published = _drive(archive_driver, tmp_path, selfhost)
    assert (published.returncode, published.stdout, published.stderr) == (0, "ok\n", "")

    expected = _files(tmp_path / "reference")
    assert sorted(expected) == ["pkg.c", "pkg.h", "pkg.link.json", "pkg.manifest"]
    assert _files(tmp_path / "nested" / "selfhost") == expected
    assert json.loads(expected["pkg.manifest"]) == manifest
    assert manifest["toolchain"] == STAMP
    assert manifest["target_spec"] == TARGET_SPEC_FINGERPRINT
    for name in expected:
        assert (tmp_path / "nested" / "selfhost" / name).stat().st_mode & 0o777 == 0o644, name

    # A second publication of the same generation leaves the same bytes and no transient control file.
    again = _drive(archive_driver, tmp_path, selfhost)
    assert (again.returncode, again.stdout) == (0, "ok\n")
    assert _files(tmp_path / "nested" / "selfhost") == expected
    assert [
        path.name
        for path in (tmp_path / "nested" / "selfhost").iterdir()
        if ".publish." in path.name and not path.name.endswith(".publish.lock")
    ] == []


def test_each_repository_loads_the_archive_of_the_other(tmp_path: Path, archive_driver: Path) -> None:
    reference = _request(tmp_path, tmp_path / "reference")
    _publish_reference(reference)
    selfhost = {**reference, "out_dir": str(tmp_path / "selfhost")}
    assert _drive(archive_driver, tmp_path, selfhost).returncode == 0

    loaded = PackageArtifactRepository(fingerprint=_Stamp()).load(str(tmp_path / "selfhost"), _target())
    assert loaded["package"] == "pkg"
    request = {"mode": "load", "toolchain": STAMP, "archive": str(tmp_path / "reference"), "target": _target()}
    crossed = _drive(archive_driver, tmp_path, request)
    assert (crossed.returncode, crossed.stdout, crossed.stderr) == (0, "ok\n", "")


def test_repositories_refuse_invalid_metadata_alike(tmp_path: Path, archive_driver: Path) -> None:
    request = _request(tmp_path, tmp_path / "out")
    request["metadata"]["macros"] = [{"name": "1bad", "params": None, "replacement": ""}]
    with pytest.raises(ValueError) as refused:
        _publish_reference(request)
    published = _drive(archive_driver, tmp_path, request)
    assert (published.returncode, published.stdout) == (1, f"{refused.value}\n")
    assert not (tmp_path / "out").exists()


def _damage(archive: Path, root: Path, damage: str) -> tuple[str, str]:
    """Apply one damage; returns the stamp and target the load then uses."""

    manifest = archive / "pkg.manifest"
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    stamp, target = STAMP, payload["target"]

    def rewrite() -> None:
        manifest.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True), "utf-8")

    if damage == "no-manifest":
        manifest.unlink()
    elif damage == "two-manifests":
        (archive / "extra.manifest").write_text("{}", encoding="utf-8")
    elif damage == "hidden-manifest-only":
        manifest.rename(archive / ".pkg.manifest")
    elif damage == "not-json":
        manifest.write_text("{", encoding="utf-8")
    elif damage == "schema":
        payload["schema"] += 1
        rewrite()
    elif damage == "legacy-exceptions":
        payload["error_return"] = False
        rewrite()
    elif damage == "extra-field":
        payload["extra"] = []
        rewrite()
    elif damage == "macro-newline":
        payload["macros"] = [{"name": "A", "params": None, "replacement": "1\n2"}]
        rewrite()
    elif damage == "duplicate-parameter":
        payload["macros"] = [{"name": "A", "params": ["x", "x"], "replacement": "x"}]
        rewrite()
    elif damage == "artifact-digest":
        payload["artifacts"]["pkg.h"] = "abc"
        rewrite()
    elif damage == "journal":
        (archive / ".btrc-pkg-pkg.publish.journal").write_text("{}", encoding="utf-8")
    elif damage == "other-toolchain":
        stamp = "source:" + "6" * 64
    elif damage == "unstamped":
        payload["toolchain"] = ""
        rewrite()
    elif damage == "other-target":
        target = next(label for label in Compiler.target_labels() if label != target)
    elif damage == "target-spec":
        payload["target_spec"] = "0" * 64
        rewrite()
    elif damage == "modified-header":
        (archive / "pkg.h").write_text("int changed;\n", encoding="utf-8")
    elif damage == "missing-plan":
        (archive / "pkg.link.json").unlink()
    elif damage == "empty-implementation":
        (archive / "pkg.c").write_text("", encoding="utf-8")
    elif damage == "directory-implementation":
        (archive / "pkg.c").unlink()
        (archive / "pkg.c").mkdir()
    elif damage == "missing-source":
        (root / "pkg" / "src" / "Point.btrc").unlink()
    elif damage == "edited-source":
        (root / "pkg" / "src" / "Point.btrc").write_text("int pointValue() { return 2; }\n", encoding="utf-8")
    else:
        raise AssertionError(damage)
    return stamp, target


@pytest.mark.parametrize(
    "damage",
    [
        "no-manifest",
        "two-manifests",
        "hidden-manifest-only",
        "not-json",
        "schema",
        "extra-field",
        "legacy-exceptions",
        "macro-newline",
        "duplicate-parameter",
        "artifact-digest",
        "journal",
        "other-toolchain",
        "unstamped",
        "other-target",
        "target-spec",
        "modified-header",
        "missing-plan",
        "empty-implementation",
        "directory-implementation",
        "missing-source",
        "edited-source",
    ],
)
@pytest.mark.parametrize("publisher", ["reference", "selfhost"])
def test_repositories_refuse_damage_in_the_same_words(
    tmp_path: Path, archive_driver: Path, publisher: str, damage: str
) -> None:
    archive = tmp_path / "archive"
    request = _request(tmp_path, archive)
    if publisher == "reference":
        _publish_reference(request)
    else:
        assert _drive(archive_driver, tmp_path, request).returncode == 0
    stamp, target = _damage(archive, tmp_path, damage)

    with pytest.raises(PackageArchiveError) as refused:
        PackageArtifactRepository(fingerprint=_Stamp(stamp)).load(str(archive), target)
    loaded = _drive(
        archive_driver, tmp_path, {"mode": "load", "toolchain": stamp, "archive": str(archive), "target": target}
    )
    assert (loaded.returncode, loaded.stdout, loaded.stderr) == (1, f"{refused.value}\n", "")


def test_missing_archive_directory_is_refused_alike(tmp_path: Path, archive_driver: Path) -> None:
    archive = tmp_path / "absent"
    with pytest.raises(PackageArchiveError) as refused:
        PackageArtifactRepository(fingerprint=_Stamp()).load(str(archive), _target())
    loaded = _drive(
        archive_driver, tmp_path, {"mode": "load", "toolchain": STAMP, "archive": str(archive), "target": _target()}
    )
    assert (loaded.returncode, loaded.stdout) == (1, f"{refused.value}\n")
