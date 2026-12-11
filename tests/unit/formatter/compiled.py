"""The compiled formatter (``src/devex/format``) for the formatter suite.

`CompiledFormatterBuild` builds ``btrc-format`` once per source revision and
shares it between xdist workers and later runs, the way the harness shares
helper drivers. The formatter is many modules, and a helper driver's key
covers one file, so it has a key of its own here.

`CompiledBtrcFormatter`, `CompiledFormatError` and `compiled_main` give the
binary the surface the engine and CLI tests use, so those tests run against
both implementations (``conftest.py``).
"""

from __future__ import annotations

import hashlib
import inspect
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import fields
from pathlib import Path

from src.devex.formatter import StyleConfig
from tests.harness.cache import REPO, SelfhostCompilerCache, exclusive
from tests.harness.toolchains import C_COMPILE_TIMEOUT, TRANSPILE_TIMEOUT

SOURCE = REPO / "src" / "devex" / "format"
ENTRY = SOURCE / "Main.btrc"
# The runtime the Makefile and the flake build the formatter with.
COMPILE_FLAGS = ("-DBTRC_SINGLE_THREADED=1", "-DBTRC_BATCH_FAST_RUNTIME=1", "-O2")
RUN_TIMEOUT = 120.0


def compiled_environment(extra: dict[str, str] | None = None) -> dict[str, str]:
    """The environment a cached binary runs in: it sits outside the checkout, so `BTRC_HOME` names its grammar."""

    environment = {**os.environ, "BTRC_HOME": str(REPO / "src")}
    environment.pop("COLUMNS", None)
    if extra:
        environment.update(extra)
    return environment


class CompiledFormatterBuild:
    """``btrc-format`` built from this tree by a self-hosted compiler, at most once per key."""

    def __init__(self, cache: SelfhostCompilerCache | None = None) -> None:
        self.cache = cache if cache is not None else SelfhostCompilerCache.configured()

    def key(self) -> str:
        """Everything that can change the binary: the compiler, the stdlib, the formatter's sources and this recipe."""

        digest = hashlib.sha256()
        digest.update(b"btrc-format-v1")
        digest.update(self.cache.fingerprint().encode())
        digest.update(self.cache.stdlib_digest())
        for source in sorted(path for path in SOURCE.rglob("*") if path.suffix in (".btrc", ".toml")):
            digest.update(source.relative_to(SOURCE).as_posix().encode())
            digest.update(source.read_bytes())
        digest.update("\0".join(COMPILE_FLAGS).encode())
        digest.update(inspect.getsource(CompiledFormatterBuild._build).encode())
        return digest.hexdigest()[:32]

    def binary(self, selfhost_compiler: Path) -> Path:
        output = self.cache.root / "format" / self.key()
        binary = output / "btrc-format"
        with exclusive(output.parent / f"{output.name}.lock"):
            if not binary.is_file():
                self._build(selfhost_compiler, output, binary)
        return binary

    def _build(self, selfhost_compiler: Path, output: Path, binary: Path) -> None:
        output.mkdir(parents=True, exist_ok=True)
        generated = output / "btrc-format.c"
        plan = output / "btrc-format.plan.json"
        staged = output / "btrc-format.partial"
        environment = {
            **os.environ,
            "BTRC_HOME": str(REPO / "src"),
            "BTRC_CACHE_DIR": str(output / "cache"),
            "PYTHONPATH": str(REPO),
        }
        transpile = subprocess.run(
            [str(selfhost_compiler), "--no-cache", "--emit-link-plan", str(plan), str(ENTRY), "-o", str(generated)],
            cwd=REPO,
            env=environment,
            capture_output=True,
            text=True,
            timeout=TRANSPILE_TIMEOUT,
        )
        assert transpile.returncode == 0 and generated.is_file(), transpile.stdout + transpile.stderr
        link = subprocess.run(
            [
                sys.executable,
                "-m",
                "src.runtime.link_plan.native_plan",
                *(f"--compile-flag={flag}" for flag in COMPILE_FLAGS),
                "--plan",
                str(plan),
                "--generated-c",
                str(generated),
                "--output",
                str(staged),
            ],
            cwd=REPO,
            env=environment,
            capture_output=True,
            text=True,
            timeout=C_COMPILE_TIMEOUT,
        )
        assert link.returncode == 0 and staged.is_file(), link.stdout + link.stderr
        staged.replace(binary)


class CompiledFormatError(Exception):
    """A ``BTRC-FMT002`` refusal of the compiled formatter, shaped like the reference's `FormatError`."""

    def __init__(self, message: str, line: int = 1, column: int = 1) -> None:
        super().__init__(message)
        self.line = line
        self.column = column


class CompiledBtrcFormatter:
    """`BtrcFormatter.format` through the compiled binary's ``write`` mode."""

    binary: Path | None = None
    _DIAGNOSTIC = re.compile(r"^.*?:(\d+):(\d+): BTRC-FMT002: (.*)$", re.S)

    def __init__(self, style: StyleConfig | None = None) -> None:
        self.style = style if style is not None else StyleConfig()

    @staticmethod
    def style_arguments(style: StyleConfig) -> list[str]:
        """The command line that selects `style`, one option per field."""

        arguments: list[str] = []
        for field in fields(StyleConfig):
            value = getattr(style, field.name)
            option = "--" + field.name.replace("_", "-")
            if isinstance(value, bool):
                arguments.append(option if value else "--no-" + option[2:])
            else:
                arguments.extend([option, str(value)])
        return arguments

    def format(self, source: str, path: str = "<memory>") -> str:
        assert self.binary is not None, "the compiled formatter was not built for this test"
        with tempfile.TemporaryDirectory(prefix="btrc-format-") as scratch:
            name = Path(path).name
            target = Path(scratch) / (name if name.endswith(".btrc") else "source.btrc")
            target.write_bytes(source.encode("utf-8"))
            result = subprocess.run(
                [str(self.binary), "write", *self.style_arguments(self.style), target.name],
                cwd=scratch,
                env=compiled_environment(),
                capture_output=True,
                text=True,
                timeout=RUN_TIMEOUT,
            )
            if result.returncode == 0:
                assert result.stderr == "", result.stderr
                return target.read_bytes().decode("utf-8")
        match = self._DIAGNOSTIC.match(result.stderr.rstrip("\n"))
        assert result.returncode == 2 and match is not None, (result.returncode, result.stderr)
        raise CompiledFormatError(match.group(3), int(match.group(1)), int(match.group(2)))


def compiled_main(argv: Sequence[str]) -> int:
    """The reference's ``cli.main`` through the compiled binary: same streams, same exit status."""

    assert CompiledBtrcFormatter.binary is not None, "the compiled formatter was not built for this test"
    result = subprocess.run(
        [str(CompiledBtrcFormatter.binary), *argv],
        input=sys.stdin.read().encode("utf-8") if "-" in argv else b"",
        env=compiled_environment(),
        capture_output=True,
        timeout=RUN_TIMEOUT,
    )
    sys.stdout.write(result.stdout.decode("utf-8"))
    sys.stderr.write(result.stderr.decode("utf-8"))
    return result.returncode
