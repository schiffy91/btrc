"""Compiles without a header reader answer typed header reads from btrc.headers.

Both compilers read the committed descriptions the same way (see "Header
selection" in src/language/package-manifest.md), so their C must match. A
read the descriptions do not cover still needs a reader.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from src.compiler.codegen.native_headers import NativeHeaderDescriptionSet

REPOSITORY = Path(__file__).resolve().parents[3]

PROGRAM = """import Library.System.FileSystem.FileSystem;

int main() {
    print(FileSystem.exists("btrc.toml") ? "present" : "absent");
    return 0;
}
"""


def without_reader(tmp_path: Path) -> dict[str, str]:
    environment = {
        name: value
        for name, value in os.environ.items()
        if name not in {"BTRC_NATIVE_HEADER_READER", "BTRC_NATIVE_TARGET", "BTRC_NATIVE_SYSROOT"}
    }
    return {**environment, "BTRC_CACHE_DIR": str(tmp_path / "cache")}


def compile_both(btrcc: Path, source: Path, target: str, environment: dict[str, str], output: Path):
    reference = subprocess.run(
        [sys.executable, "-m", "src.compiler.python.main", "--target", target, str(source), "--no-cache"]
        + ["-o", str(output)],
        cwd=REPOSITORY,
        env=environment,
        capture_output=True,
        text=True,
        timeout=600,
    )
    selfhost = subprocess.run(
        [str(btrcc), "--target", target, str(source)],
        cwd=REPOSITORY,
        env=environment,
        capture_output=True,
        text=True,
        timeout=600,
    )
    return reference, selfhost


@pytest.mark.parametrize(
    "target", ["windows-x86_64", "windows-aarch64", "linux-x86_64", "linux-aarch64", "macos-x86_64", "macos-aarch64"]
)
def test_both_compilers_read_the_committed_descriptions_without_a_reader(semantic_btrcc, tmp_path, target):
    source = tmp_path / "Exists.btrc"
    source.write_text(PROGRAM, encoding="utf-8")
    output = tmp_path / "Exists.c"
    reference, selfhost = compile_both(semantic_btrcc, source, target, without_reader(tmp_path), output)
    assert reference.returncode == 0, reference.stderr
    assert selfhost.returncode == 0, selfhost.stderr
    assert output.read_text(encoding="utf-8") == selfhost.stdout


def test_a_read_without_descriptions_still_needs_a_reader(semantic_btrcc, tmp_path):
    """The descriptions cover the compilers' own reads; a GUI program's Win32 reads are not among them."""
    source = tmp_path / "Window.btrc"
    source.write_text("import Library.UI.Native;\nint main() { GUI.initialize(); return 0; }\n", encoding="utf-8")
    reference, selfhost = compile_both(
        semantic_btrcc, source, "windows-x86_64", without_reader(tmp_path), tmp_path / "Window.c"
    )
    for result in (reference, selfhost):
        assert result.returncode != 0
        assert "need BTRC_NATIVE_HEADER_READER or a btrc.headers entry" in result.stderr


def test_every_committed_description_key_matches_the_tree():
    """Module, target, header digest and reader arguments, on any host and without a reader."""
    assert NativeHeaderDescriptionSet(REPOSITORY).check(None) == []
