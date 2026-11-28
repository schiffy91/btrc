"""Production release-artifact and native-build gate contracts."""

from __future__ import annotations

import shutil
import subprocess
import sys
import tarfile
import tomllib
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]


def test_lsp_dependency_floor_matches_the_imported_pygls_api() -> None:
    project = tomllib.loads((REPO / "src/compiler/python/pyproject.toml").read_text(encoding="utf-8"))

    assert "pygls>=2.0.0" in project["project"]["dependencies"]

    from pygls.lsp.server import LanguageServer

    assert LanguageServer.__module__ == "pygls.lsp.server"


def _copy_package_source(destination: Path) -> None:
    destination.mkdir()
    for name in ("LICENSE", "README.md"):
        shutil.copy2(REPO / name, destination / name)
    shutil.copy2(REPO / "src/compiler/python/pyproject.toml", destination / "pyproject.toml")
    shutil.copytree(
        REPO / "src",
        destination / "src",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo", "*.o", "*.a", "*.vsix", "build"),
    )


def test_python_wheel_and_sdist_carry_the_declared_mit_license(tmp_path: Path) -> None:
    source = tmp_path / "source"
    artifacts = tmp_path / "artifacts"
    _copy_package_source(source)
    subprocess.run(
        [sys.executable, "-m", "build", "--no-isolation", "--outdir", str(artifacts)],
        cwd=source,
        check=True,
        capture_output=True,
        text=True,
        timeout=300,
    )

    wheels = list(artifacts.glob("*.whl"))
    sdists = list(artifacts.glob("*.tar.gz"))
    assert len(wheels) == 1 and len(sdists) == 1
    wheel, sdist = wheels[0], sdists[0]
    expected = (REPO / "LICENSE").read_bytes()
    with zipfile.ZipFile(wheel) as archive:
        names = archive.namelist()
        license_names = [name for name in names if name.endswith(".dist-info/licenses/LICENSE")]
        metadata_name = next(name for name in names if name.endswith(".dist-info/METADATA"))
        assert len(license_names) == 1
        assert archive.read(license_names[0]) == expected
        assert b"License-Expression: MIT\n" in archive.read(metadata_name)
    with tarfile.open(sdist, "r:gz") as archive:
        license_members = [member for member in archive.getmembers() if member.name.endswith("/LICENSE")]
        assert len(license_members) == 1
        stream = archive.extractfile(license_members[0])
        assert stream is not None and stream.read() == expected


def test_production_test_targets_require_gpu_and_cover_both_compilers() -> None:
    makefile = (REPO / "Makefile").read_text(encoding="utf-8")
    # The cell `make test-c11` runs once per configuration is CI's target, in the fragment the Makefile includes.
    ci_makefile = (REPO / ".github/ci/ci.mk").read_text(encoding="utf-8")
    ci = (REPO / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    test_rule = next(line for line in makefile.splitlines() if line.startswith("test:"))
    c11_rule = next(line for line in makefile.splitlines() if line.startswith("test-c11:"))
    c11_recipe = makefile.split("\ntest-c11:", 1)[1].split("\n\n", 1)[0]
    c11_cell = ci_makefile.split("\ntest-c11-one:", 1)[1].split("\n\n", 1)[0]

    assert "gpu-required" in test_rule
    assert "gpu-required" in c11_rule and "$(TEST_BTRCC_BUILD)" in c11_rule
    assert 'SHARD_BTRCC := env BTRC_TEST_BTRCC="$(abspath $(TEST_BTRCC))"' in ci_makefile
    assert "test-c11-one C11_CC=$$cc C11_OPT=$$opt" in c11_recipe and "$(SHARD_BTRCC)" in c11_cell
    assert "--compilers=python,btrc" in c11_cell
    test_command = next(
        line for line in ci.splitlines() if line.lstrip().startswith("- run:") and "${{ matrix.target }}" in line
    )
    assert {
        "make",
        "NIX=",
        "PYTEST_WORKERS=4",
        "BTRC_TEST_TRANSPILE_TIMEOUT=600",
        "BTRC_TEST_RUN_TIMEOUT=60",
    } <= set(test_command.split())
    # .github/ci/tiers.toml lists the shards the tests job runs; the main tier runs these.
    tiers = (REPO / ".github/ci/tiers.toml").read_text(encoding="utf-8")
    for shard in ("test-shard-corpus-btrc", "test-shard-bootstrap", "test-c11-one C11_CC=clang C11_OPT=O3"):
        assert f'target = "{shard}"' in tiers
    assert ".#checks.x86_64-linux.gpu-runtime-package" in ci
