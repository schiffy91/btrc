"""Build the first-party Metal compute archive for the iOS simulator with Xcode.

Run python3 -m tests.targets.ios.compute --output DIR to print its compiler and linker flags.
"""

from __future__ import annotations

import argparse
import shlex
import subprocess
import sys
from pathlib import Path

from src.compiler.python.frontend.packages import PackageTarget
from tests.targets.ios.simhost import AppleEnvironment

ROOT = Path(__file__).resolve().parents[3]
RUNTIME = ROOT / "src/runtime/gpu"
SOURCES = (RUNTIME / "btrc_gpu.c", ROOT / "src/stdlib/GPU/Metal/MetalDriver.m")
TARGET = "ios-aarch64-simulator"
FRAMEWORKS = ("Metal", "MetalPerformanceShaders", "QuartzCore", "CoreGraphics", "Foundation")
STRICT = ("-std=c11", "-Wall", "-Wextra", "-Werror", "-pedantic", "-O2")


class ComputeRuntimeBuild:
    """One build of libbtrc_gpu.a for the simulator, and the flags a program links it with."""

    def __init__(self, output: Path):
        self.output = output

    @staticmethod
    def xcrun(*arguments: str) -> str:
        result = subprocess.run(
            [str(AppleEnvironment.XCRUN), "--sdk", "iphonesimulator", *arguments],
            capture_output=True,
            text=True,
            timeout=300,
            env=AppleEnvironment.variables(),
        )
        if result.returncode:
            raise RuntimeError(f"xcrun {arguments[0]} failed ({result.returncode}): {result.stderr.strip()}")
        return result.stdout.strip()

    def build(self) -> Path:
        row = PackageTarget.parse(TARGET).row
        sysroot = self.xcrun("--show-sdk-path")
        self.output.mkdir(parents=True, exist_ok=True)
        objects = []
        for source in SOURCES:
            compiled = self.output / f"{source.stem}.o"
            self.xcrun(
                "clang",
                *row.target_arguments,
                "-isysroot",
                sysroot,
                *STRICT,
                f"-I{RUNTIME}",
                "-c",
                str(source),
                "-o",
                str(compiled),
            )
            objects.append(compiled)
        archive = self.output / "libbtrc_gpu.a"
        archive.unlink(missing_ok=True)
        self.xcrun("ar", "rcs", str(archive), *(str(path) for path in objects))
        return archive

    def flags(self) -> tuple[list[str], list[str]]:
        """(compile flags, link flags) of a dispatching program on the row."""
        frameworks = [argument for name in FRAMEWORKS for argument in ("-framework", name)]
        return (
            [f"-I{RUNTIME}"],
            [f"-L{self.output}", "-lbtrc_gpu", *frameworks],
        )


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", type=Path, required=True, help="where libbtrc_gpu.a is built")
    options = parser.parse_args(arguments)
    try:
        build = ComputeRuntimeBuild(options.output.resolve())
        build.build()
    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as error:
        print(f"compute runtime: {error}", file=sys.stderr)
        return 1
    compile_flags, link_flags = build.flags()
    print(f"export BTRC_TARGET_COMPUTE_CFLAGS={shlex.quote(shlex.join(compile_flags))}")
    print(f"export BTRC_TARGET_COMPUTE_LDFLAGS={shlex.quote(shlex.join(link_flags))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
