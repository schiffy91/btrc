"""Compiler build provenance CLI and host C compiler selection.

The test suites (through ``tests.harness.c_toolchains``) and ``tests.benchmarks``
share ``HostCCompiler``. It imports nothing beyond the standard library for
tool-only shells; ``main()`` imports ``SelfhostCompilerBuild`` lazily when
invoked as ``python3 -m src.compiler.build``.
"""

from __future__ import annotations

import argparse
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path


class HostCCompiler:
    """The host C compiler selection: ``BTRC_CC`` when set, else the platform default."""

    @staticmethod
    def default() -> str:
        """The host C compiler when BTRC_CC is unset.

        Nix's `cc` on macOS is GCC, which emulates thread-local storage through
        pthread keys, so every compiled btrc program pays a call per access where
        Apple's clang reads a native TLV descriptor. Measured on one identical
        generated btrcc.c, a cold BTRSmith compile takes 74.9 s from the GCC build
        against 62.3 s from the clang build: GCC's takes 20% longer over the whole
        compile, and 79% longer on the generic-instance closure, the phase densest in thread-local and ARC
        traffic.
        """
        if sys.platform == "darwin" and shutil.which("clang"):
            return "clang"
        return "cc"

    @classmethod
    def default_cxx(cls) -> str:
        """The C++ driver from the same toolchain as ``default()``: clang++
        beside clang, else the platform's ``c++``. Pairing clang with a GCC
        ``c++`` would link one toolchain's objects with the other's runtime."""
        return "clang++" if cls.default() == "clang" else "c++"

    @classmethod
    def configured(cls, *, empty_is_unset: bool = False) -> list[str]:
        """The C compiler command: ``BTRC_CC`` when set, else ``default()``.

        An empty ``BTRC_CC`` is an error unless `empty_is_unset`, which a tool
        that only needs a default passes.
        """
        configured = os.environ.get("BTRC_CC")
        if configured is None or (empty_is_unset and not configured):
            configured = cls.default()
        command = shlex.split(configured)
        if not command:
            raise ValueError("BTRC_CC must name a C compiler")
        return command


def stage_package(source_root: Path, destination: Path) -> Path:
    """Stage a self-contained PEP 517 Python package tree without parent traversal."""
    if destination.exists():
        shutil.rmtree(destination)
    destination.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source_root / "LICENSE", destination / "LICENSE")
    shutil.copy2(source_root / "README.md", destination / "README.md")
    shutil.copy2(source_root / "src" / "compiler" / "python" / "pyproject.toml", destination / "pyproject.toml")
    shutil.copytree(
        source_root / "src",
        destination / "src",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo", "*.o", "*.a", "*.vsix", "build"),
    )
    return destination


def main() -> None:
    parser = argparse.ArgumentParser(description="Build a compiler with provenance captured before transpilation.")
    actions = parser.add_subparsers(dest="action", required=True)
    transpile = actions.add_parser("transpile")
    transpile.add_argument("--source-root", type=Path, default=Path.cwd())
    transpile.add_argument("--entry", required=True)
    transpile.add_argument("--target", required=True)
    transpile.add_argument("--output", type=Path, required=True)
    native = actions.add_parser("compile")
    native.add_argument("--input", type=Path, required=True)
    native.add_argument("--output", type=Path, required=True)
    native.add_argument("command", nargs=argparse.REMAINDER)
    stage = actions.add_parser("stage-package")
    stage.add_argument("--source-root", type=Path, default=Path.cwd())
    stage.add_argument("output", type=Path, nargs="?", default=Path("build/python-package"))
    args = parser.parse_args()
    if args.action == "stage-package":
        print(stage_package(args.source_root, args.output))
        return
    from src.compiler.python.artifacts.selfhost import SelfhostCompilerBuild

    build = SelfhostCompilerBuild()
    try:
        if args.action == "transpile":
            build.transpile(args.source_root, args.entry, args.target, args.output)
        else:
            command = args.command[1:] if args.command[:1] == ["--"] else args.command
            build.compile(args.input, args.output, command)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"compiler build failed: {error}\n")


if __name__ == "__main__":
    main()
