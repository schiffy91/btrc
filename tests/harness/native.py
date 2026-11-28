"""Native binding fixtures, target environments and link plans used by compiler tests."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from src.compiler.python.artifacts.cache import CompilerOutputPublication
from src.compiler.python.cli.compiler import CompilerFileIO
from src.compiler.python.frontend.packages import PackageTarget
from src.runtime.link_plan.native_plan import NativePlanBuilder, NativePlanReader
from tests.harness.process_limits import C_COMPILE_TIMEOUT


@dataclass(frozen=True)
class NativeCorpusBuild:
    """One compiler-published generation, consumed by the normal native builder."""

    primary: Path
    plan: Path
    frontend: tuple[str, ...] | None = None

    @classmethod
    def from_result(cls, result, directory: Path):
        payload = result.native_plan.as_dict()
        if any(
            payload.get(key)
            for key in (
                "units",
                "generated-units",
                "include-directories",
                "defines",
                "frameworks",
                "libraries",
                "pkg-config",
                "auxiliary-executables",
            )
        ):
            return cls.publish(result, directory)
        return result.c_source

    @classmethod
    def publish(cls, result, directory: Path) -> NativeCorpusBuild:
        directory.mkdir(parents=True, exist_ok=True)
        artifact = cls(
            directory / "program.c", directory / "program.json", (sys.executable, "-m", "src.compiler.python.main")
        )
        outputs = [(str(artifact.primary), result.c_source)]
        outputs.extend(zip(result.native_plan.emitted_units, result.c_units, strict=True))
        outputs.append((str(artifact.plan), result.native_plan.canonical_json()))
        roles = ["primary", *("secondary" for _ in result.c_units), "link-plan"]
        writer = CompilerFileIO(publication=CompilerOutputPublication())
        prepared = writer.prepare_output_paths(
            [path for path, _ in outputs], result.input_paths, identities=result.input_identities
        )
        writer.write_outputs(outputs, prepared=prepared, roles=roles)
        return artifact

    def required(self) -> bool:
        plan = NativePlanReader().read(self.plan)
        return any(
            (
                plan.units,
                plan.generated_units,
                plan.include_directories,
                plan.defines,
                plan.frameworks,
                plan.libraries,
                plan.pkg_config,
                plan.auxiliary,
            )
        )

    def sources(self) -> tuple[str, ...]:
        plan = NativePlanReader().read(self.plan)
        return tuple(path.read_text(encoding="utf-8") for path in (self.primary, *plan.emitted_paths))

    def build(
        self,
        output: Path,
        *,
        cc: str | Sequence[str] = "cc",
        compile_flags: Sequence[str] = (),
        link_flags: Sequence[str] = (),
        report: Path | None = None,
        runner=None,
    ):
        """`runner` runs each tool command in place of `run_tool`; a caller that watches the build passes one."""

        return NativePlanBuilder(runner=runner or self.run_tool).build(
            plan_path=self.plan,
            generated_c=self.primary,
            output=output,
            cc=cc,
            optimization=0,
            jobs=1,
            compile_flags=compile_flags,
            link_flags=link_flags,
            report_path=report,
            frontend=self.frontend,
        )

    @staticmethod
    def run_tool(command, **kwargs):
        kwargs.setdefault("timeout", C_COMPILE_TIMEOUT)
        return subprocess.run(command, **kwargs)


class NativeBindingPackage:
    """One temporary package: a conformance program bound to one fixture header."""

    READER_REASON = "requires the explicitly built native header reader"

    @classmethod
    def require_reader(cls) -> None:
        """Skip a test whose program binds a header when no reader is configured."""
        if not os.environ.get("BTRC_NATIVE_HEADER_READER"):
            import pytest

            pytest.skip(cls.READER_REASON)

    @staticmethod
    def write(
        program: Path,
        directory: Path,
        header: Path,
        symbols: tuple[str, ...],
        companions: tuple[Path, ...] = (),
    ) -> Path:
        """Lay out the package under `directory` and return its copy of `program`.

        The program becomes ``src/<Stem>.btrc``, the module the binding
        targets, and the header is copied to the package root beside the
        manifest. Only `symbols` are imported from it. Each of `companions`,
        a source the program imports by relative path, is copied beside it.
        """
        source = directory / "src" / program.name
        source.parent.mkdir(parents=True)
        shutil.copyfile(program, source)
        for companion in companions:
            shutil.copyfile(companion, source.parent / companion.name)
        shutil.copyfile(header, directory / header.name)
        names = ", ".join(f'"{symbol}"' for symbol in symbols)
        (directory / "btrc.toml").write_text(
            "manifest-version = 1\n"
            "[package]\n"
            f'name = "{program.stem[0].lower()}{program.stem[1:]}"\n'
            "[[native.bindings]]\n"
            f'module = "{program.stem}"\n'
            f'header = "{header.name}"\n'
            'language = "c"\n'
            'standard = "c11"\n'
            f"symbols = [{names}]\n",
            encoding="utf-8",
        )
        return source


TRIPLES = {
    "linux-x64": "x86_64-unknown-linux-gnu",
    "linux-x86_64": "x86_64-unknown-linux-gnu",
    "linux-arm64": "aarch64-unknown-linux-gnu",
    "linux-aarch64": "aarch64-unknown-linux-gnu",
    "macos-arm64": "arm64-apple-macosx14.0.0",
    "macos-aarch64": "arm64-apple-macosx14.0.0",
    "macos-x64": "x86_64-apple-macosx14.0.0",
    "macos-x86_64": "x86_64-apple-macosx14.0.0",
    "windows-x64": "x86_64-w64-windows-gnu",
    "windows-x86_64": "x86_64-w64-windows-gnu",
    "windows-arm64": "aarch64-w64-windows-gnu",
    "windows-aarch64": "aarch64-w64-windows-gnu",
}


def plan_target(target: str) -> dict[str, str]:
    """The `target` object a schema-5 link plan records for `target`: its row's
    identity (platform-target-contract.md section 4.1)."""

    row = PackageTarget.parse(target).row
    return {
        "arch": row.architecture,
        "environment": row.environment,
        "label": row.label,
        "minimum": row.minimum_version,
        "os": row.operating_system,
        "triple": row.triple,
    }


def stub_sysroot(sysroot: Path, target: str) -> None:
    """Write the files that identify `target`'s sysroot kind, and no SDK headers.

    Both compilers validate a sysroot from its files (NativeSysroot): an
    Apple SDK names itself in SDKSettings.json, and a MinGW sysroot has its
    any-windows-any headers. The stubs satisfy that check; a binding header
    that includes a real SDK header still fails, as it should.
    """

    row = PackageTarget.parse(target).row
    if row.sysroot_kind == "xcrun":
        settings = {"CanonicalName": f"{row.sysroot_name}{row.minimum_version}", "Version": row.minimum_version}
        (sysroot / "SDKSettings.json").write_text(json.dumps(settings), encoding="utf-8")
    elif row.sysroot_kind == "zig-mingw":
        headers = sysroot / "include" / "any-windows-any"
        headers.mkdir(parents=True, exist_ok=True)
        (headers / "windows.h").write_text("/* stub */\n", encoding="utf-8")
        (headers / "_mingw_mac.h").write_text("#define __MINGW64_VERSION_MAJOR 0\n", encoding="utf-8")
    elif row.sysroot_kind == "ndk":
        (sysroot / "usr" / "include" / "android").mkdir(parents=True, exist_ok=True)
        (sysroot / "usr" / "include" / "android" / "api-level.h").write_text("/* stub */\n", encoding="utf-8")
        (sysroot / "usr" / "lib" / f"{row.architecture}-linux-android" / row.minimum_version).mkdir(
            parents=True, exist_ok=True
        )


def cross_target_environment(directory: Path, target: str, base: dict[str, str] | None = None) -> dict[str, str]:
    """`base` (the process environment by default) reading headers for `target`."""

    sysroot = directory / "native-sysroot"
    sysroot.mkdir(parents=True, exist_ok=True)
    stub_sysroot(sysroot, target)
    packages = directory / "native-pkgconfig"
    packages.mkdir(parents=True, exist_ok=True)
    (packages / "native-package-proof.pc").write_text(
        "Name: native-package-proof\nDescription: cross-target plan proof\nVersion: 1\nCflags:\nLibs:\n",
        encoding="utf-8",
    )
    environment = {
        **(os.environ if base is None else base),
        "BTRC_NATIVE_TARGET": TRIPLES[target],
        "BTRC_NATIVE_SYSROOT": str(sysroot),
        "PKG_CONFIG_PATH": str(packages),
    }
    # The devcontainer sets BASH_ENV to the dev shell's environment, so every
    # bash process re-sources it -- including Nix's pkg-config wrapper, which
    # would then search the dev shell's PKG_CONFIG_PATH instead of this one.
    # The child already inherits the dev shell, so it needs no re-sourcing.
    environment.pop("BASH_ENV", None)
    return environment
