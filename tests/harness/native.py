"""Native binding fixtures, target environments, link plans, and stdlib dependency auditing.

The dependency audit (``DependencyAudit``, ``python3 -m tests.harness.native``)
enforces ``tests/stdlib-dependencies.toml``: a stdlib module may require
first-party code and what its target's operating system supplies.
"""

from __future__ import annotations

import argparse
import fnmatch
import functools
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tomllib
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from src.compiler.python.abi.generated import TARGET_ROWS
from src.compiler.python.artifacts.cache import CompilerOutputPublication
from src.compiler.python.cli.compiler import CompilerFileIO
from src.compiler.python.frontend.packages import NativeLinkPlan, PackageTarget
from src.compiler.python.frontend.sources import (
    ConditionalEnvironment,
    PreprocessorConditionalError,
    SourceConditionals,
)
from src.runtime.link_plan.native_plan import NativePlanBuilder, NativePlanReader
from tests.harness.toolchains import C_COMPILE_TIMEOUT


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


@dataclass(frozen=True)
class ProviderSources:
    """What the stdlib's link plan links for one module on one target.

    A probe that links a provider's C files without a BTRC program takes the
    files and libraries from here, never from a list of its own, so a call
    that one provider file adds to another reaches every probe.
    ``test_compiler_structure`` rejects a test that names a provider's C file.
    """

    sources: tuple[Path, ...]
    libraries: tuple[str, ...]

    @classmethod
    @functools.cache
    def of(cls, target: str, module: str = "UI/Native/Shim/Shim.btrc") -> ProviderSources:
        """The C sources and libraries `module`, a path under src/stdlib, links on `target`."""
        stdlib = Path(__file__).resolve().parents[2] / "src/stdlib"
        row = PackageTarget.parse(target)
        plan = NativeLinkPlan(row, (), ()).with_stdlib(str(stdlib), [str(stdlib / module)])
        selected = [declaration for declaration in plan.declarations if declaration.selected_for(row)]
        return cls(
            tuple(Path(d.value) for d in selected if d.kind == "source" and str(d.value).endswith(".c")),
            tuple(str(d.value) for d in selected if d.kind == "library"),
        )

    def without(self, *paths: Path) -> tuple[Path, ...]:
        """The sources but `paths`, which the caller links on its own."""
        excluded = {path.resolve() for path in paths}
        return tuple(source for source in self.sources if source.resolve() not in excluded)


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


# ---------------------------------------------------------------------------
# Standard library dependency policy and binary import audit
# ---------------------------------------------------------------------------

REPO = Path(__file__).resolve().parents[2]
STDLIB = REPO / "src/stdlib"
RUNTIME = REPO / "src/runtime"
POLICY = REPO / "tests/stdlib-dependencies.toml"
REPORT = REPO / "docs/design/stdlib-dependencies.md"

C_FAMILY = (".c", ".h", ".m", ".mm", ".cpp", ".hpp")
SYSTEM_INCLUDE = re.compile(r"^[ \t]*#[ \t]*(?:include|import)[ \t]*<([^>\n]+)>", re.MULTILINE)
LOCAL_INCLUDE = re.compile(r"^[ \t]*#[ \t]*(?:include|import)[ \t]*\"([^\"\n]+)\"", re.MULTILINE)
RUNTIME_LOAD = re.compile(r"\b(?:dlopen|LoadLibrary(?:Ex)?[AW]?)\s*\(\s*L?\"([^\"]+)\"")
BTRC_LAUNCH = re.compile(
    r"\b(?:ChildProcess\.run|BackgroundProcess\.start|Process\.(?:run|start|pipe)|PipeProcess)\s*\(\s*\"([^\"]+)\""
)
C_LAUNCH = re.compile(r"\b(?:execl[pe]?|execv[pe]?|system|popen|_popen)\s*\(\s*L?\"([^\"\s]+)")
JAVA_IMPORT = re.compile(r"^[ \t]*import[ \t]+(?:static[ \t]+)?([A-Za-z_][\w.]*)\s*(?:\.\*)?;", re.MULTILINE)
NOTICE = re.compile(r"Copyright\s+(?:\(c\)|©|[12][0-9]{3})|SPDX-License-Identifier", re.IGNORECASE)
NOTICE_FILES = ("COPYRIGHT", "COPYING", "LICENSE", "LICENCE", "NOTICE")
# The UCD generators emit an optional property enum and a single array of
# integer pairs. Pinning a different C fragment alone cannot classify it as data.
UNICODE_PROPERTY_TABLE = re.compile(
    rb"/\*[^*]*\*+(?:[^/*][^*]*\*+)*/\s+"
    rb"(?:enum [A-Za-z]+ \{ [A-Z][A-Z0-9]*(?:, [A-Z][A-Z0-9]*)* \};\s+)?"
    rb"static const struct \{ uint32_t first; uint(?:8|16)_t properties; \} [A-Za-z]+\[\] = \{\s*"
    rb"(?:\{0x[0-9a-f]+, (?:0x[0-9a-f]+|[0-9]+)\},\s*)+\};\s*"
)
# The text-layout property tables are btrc source: generated lookups around
# arrays of hexadecimal literals and zeros, with no imports, native declarations or
# preprocessor lines. The pin reviews the code; this keeps the arrays data.
CHARACTER_PROPERTIES = "src/stdlib/Core/Text/CharacterProperties.btrc"
CHARACTER_PROPERTIES_HEADER = b"//! Generated by `python -m src.compiler.codegen.unicode.text_properties UCD`\n"
PROPERTY_ARRAY = re.compile(
    rb"static const (?:long long|int) [a-z]+\[[0-9]+\] = \{\s*(?:(?:0x[0-9a-f]+|0)(?:LL)?,\s*)*(?:0x[0-9a-f]+|0)(?:LL)?\s*\};"
)
# Protocol registries contain only literal names, codes and Unicode scalars.
# Constrain each data declaration separately, including when a pin is updated.
WAYLAND_DATA = "src/stdlib/UI/Native/Linux/Wayland/"
DATA_LICENSE_PREFIXES = {
    "src/stdlib/Core/Text/Unicode/UNICODE-LICENSE.txt": b"UNICODE LICENSE V3\n",
    WAYLAND_DATA + "KEYSYM-LICENSE.txt": b"Copyright 1987, 1994, 1998  The Open Group\n",
}
REGISTRY_COMMENT = rb"/\*[^*]*\*+(?:[^/*][^*]*\*+)*/\s+"
NUMERIC_ROWS = rb"(?:\{0x[0-9a-f]+, 0x[0-9a-f]+\},\s*)+\};\s*"
KEYSYM_TABLE = re.compile(
    REGISTRY_COMMENT
    + rb"static const struct \{ const char \*name; uint32_t symbol; \} keysymNames\[\] = \{\s*"
    + rb'(?:\{"[A-Za-z0-9_]+", 0x[0-9a-f]+\},\s*)+\};\s*'
    + rb"static const struct \{ uint32_t symbol, scalar; \} legacyKeysyms\[\] = \{\s*"
    + NUMERIC_ROWS
)
KEYSYM_CASE_TABLE = re.compile(
    REGISTRY_COMMENT
    + rb"static const struct \{ uint32_t scalar, upper; uint8_t kind; \} symbolCases\[\] = \{\s*"
    + rb"(?:\{0x[0-9a-f]+, 0x[0-9a-f]+, [012]\},\s*)+\};\s*"
)
# A directory named for an operating system holds that system's code.
DIRECTORY_SYSTEMS = {
    "linux": ("linux",),
    "macos": ("macos",),
    "ios": ("ios",),
    "android": ("android",),
    "windows": ("windows",),
    "apple": ("macos", "ios"),
    "unix": ("linux", "macos", "ios", "android"),
}


@dataclass(frozen=True, order=True)
class Requirement:
    """One thing one module needs on one target."""

    module: str
    target: str
    dependency: str
    kind: str
    name: str
    evidence: str
    source: str = ""

    @property
    def operating_system(self) -> str:
        return self.target.split("-", 1)[0]


class DependencyPolicy:
    """What each operating system supplies, the exception, and the pending removals."""

    KINDS = ("pkg-config", "libraries", "frameworks", "headers", "loads", "programs", "binaries", "classes")

    def __init__(self, path: Path = POLICY) -> None:
        self.path = path
        document = tomllib.loads(path.read_text())
        if document.get("schema") != 1:
            raise ValueError(f"{path}: unsupported schema")
        self.supplied: dict[str, dict[str, tuple[str, ...]]] = {
            system: {kind: tuple(table.get(kind, ())) for kind in self.KINDS}
            for system, table in document.get("supplied", {}).items()
        }
        self.operating_systems = tuple(sorted({row.operating_system for row in TARGET_ROWS}))
        for system in self.operating_systems:
            if system not in self.supplied:
                raise ValueError(f"{path}: no [supplied.{system}] table")
        self.exceptions = tuple(document.get("exceptions", ()))
        self.feature_loads = {
            (row["os"], row["source"], row["name"]): row["dependency"] for row in document.get("feature-loads", ())
        }
        self.load_fixture_defines: dict[str, set[str]] = defaultdict(set)
        for row in document.get("feature-loads", ()):
            self.load_fixture_defines[row["source"]].update(row.get("test-only-defines", ()))
        self.dependencies = tuple(document.get("dependencies", ()))
        self.bundled = tuple(document.get("bundled", ()))
        self.os_interfaces = tuple(document.get("os-interfaces", ()))
        for row in self.os_interfaces:
            for key in ("name", "path", "os", "source"):
                if key not in row:
                    raise ValueError(f"{path}: an os-interfaces row lacks {key!r}: {row}")
            if not row["path"].startswith("src/") or not row["path"].endswith("/"):
                raise ValueError(f"{path}: an os-interfaces path is a directory under src/: {row['path']}")
        self.standard_data = tuple(document.get("standard-data", ()))
        # Third-party source the stdlib carries by an owner decision. The
        # SHA-256 of each file is the review: the audit does not scan a
        # pinned file, and it refuses any use outside the row's modules and
        # systems.
        self.vendored_sources = tuple(document.get("vendored-sources", ()))
        self.vendored_files: dict[str, dict] = {}
        standard = {name for entry in self.standard_data for name in entry["sha256"]}
        for row in self.vendored_sources:
            for key in ("name", "dependency", "modules", "os", "source", "decision", "sha256"):
                if not row.get(key):
                    raise ValueError(f"{path}: a vendored-sources row lacks {key!r}: {row.get('name', row)}")
            unknown = sorted(set(row["os"]) - set(self.operating_systems))
            if unknown:
                raise ValueError(f"{path}: vendored-sources row {row['name']!r} names unknown systems {unknown}")
            for name, digest in row["sha256"].items():
                if not name.startswith("src/") or not re.fullmatch(r"[0-9a-f]{64}", digest):
                    raise ValueError(f"{path}: vendored-sources row {row['name']!r} has a bad pin for {name!r}")
                if name in self.vendored_files or name in standard:
                    raise ValueError(f"{path}: {name} is pinned twice")
                self.vendored_files[name] = row
        self.pending = tuple(document.get("pending", ()))
        self.decisions = tuple(document.get("decisions", ()))
        self.original_data = tuple(document.get("original-data", ()))
        for row in self.original_data:
            for key in ("name", "description", "license", "files"):
                if key not in row:
                    raise ValueError(f"{path}: an original-data row lacks {key!r}: {row}")
        for row in self.pending:
            for key in ("dependency", "module", "os", "resolution"):
                if key not in row:
                    raise ValueError(f"{path}: a pending row lacks {key!r}: {row}")

    @staticmethod
    def _matches(name: str, patterns: tuple[str, ...] | list[str]) -> bool:
        return any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns)

    def supplied_by(self, system: str, kind: str, name: str) -> bool:
        """True when the target's own system (or ISO C, for headers) provides it."""
        folded = name.lower() if kind in ("loads", "binaries") else name
        for table in (self.supplied.get("common", {}), self.supplied[system]):
            patterns = table.get(kind, ())
            if kind in ("loads", "binaries"):
                patterns = tuple(pattern.lower() for pattern in patterns)
            if self._matches(folded, patterns):
                return True
        return False

    def supplied_somewhere(self, kind: str, name: str) -> bool:
        return any(self.supplied_by(system, kind, name) for system in self.operating_systems)

    def excepted(self, kind: str, name: str) -> str | None:
        for row in self.exceptions:
            if self._matches(name, row.get(kind, ())):
                return row["dependency"]
        return None

    def dependency(self, kind: str, name: str) -> str:
        """The readable name of what a raw record belongs to."""
        for row in self.dependencies:
            if self._matches(name, row.get(kind, ())):
                return row["name"]
        return name

    def classify(self, system: str, kind: str, name: str, source: str = "") -> tuple[str, str]:
        """Classify a requirement, including runtime loads confined to one source."""
        if kind == "loads" and (dependency := self.feature_loads.get((system, source, name))):
            return "feature", dependency
        if excepted := self.excepted(kind, name):
            return "exception", excepted
        if self.supplied_by(system, kind, name):
            return "os", name
        return "third-party", self.dependency(kind, name)


class BinaryImports:
    """The libraries a built program names in its own import tables."""

    @classmethod
    def read(cls, path: Path) -> tuple[str, ...]:
        data = path.read_bytes()
        if data[:4] == b"\x7fELF":
            return cls._elf(data)
        if data[:2] == b"MZ":
            return cls._pe(data)
        if data[:4] in (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe"):
            return cls._macho(data, 0)
        if data[:4] in (b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"):
            return cls._fat(data)
        raise ValueError(f"{path}: not an ELF, PE or Mach-O file")

    @staticmethod
    def _string(data: bytes, offset: int) -> str:
        end = data.index(b"\0", offset)
        return data[offset:end].decode("utf-8", "replace")

    @classmethod
    def _elf(cls, data: bytes) -> tuple[str, ...]:
        wide = data[4] == 2
        order = "<" if data[5] == 1 else ">"
        if wide:
            (section_offset,) = struct.unpack_from(order + "Q", data, 0x28)
            entry_size, count = struct.unpack_from(order + "HH", data, 0x3A)
        else:
            (section_offset,) = struct.unpack_from(order + "I", data, 0x20)
            entry_size, count = struct.unpack_from(order + "HH", data, 0x2E)
        sections = []
        for index in range(count):
            base = section_offset + index * entry_size
            if wide:
                _, kind, _, _, offset, size, link = struct.unpack_from(order + "IIQQQQI", data, base)
            else:
                _, kind, _, _, offset, size, link = struct.unpack_from(order + "IIIIIII", data, base)
            sections.append((kind, offset, size, link))
        names: list[str] = []
        for kind, offset, size, link in sections:
            if kind != 6:  # SHT_DYNAMIC
                continue
            strings = sections[link][1]
            step = 16 if wide else 8
            for entry in range(offset, offset + size, step):
                tag, value = struct.unpack_from(order + ("qQ" if wide else "iI"), data, entry)
                if tag == 0:
                    break
                if tag == 1:  # DT_NEEDED
                    names.append(cls._string(data, strings + value))
        return tuple(names)

    @classmethod
    def _pe(cls, data: bytes) -> tuple[str, ...]:
        (header,) = struct.unpack_from("<I", data, 0x3C)
        if data[header : header + 4] != b"PE\0\0":
            raise ValueError("not a PE file")
        (section_count,) = struct.unpack_from("<H", data, header + 6)
        (optional_size,) = struct.unpack_from("<H", data, header + 20)
        optional = header + 24
        (magic,) = struct.unpack_from("<H", data, optional)
        directories = optional + (112 if magic == 0x20B else 96)
        table = optional + optional_size
        sections = [struct.unpack_from("<8sIIII", data, table + index * 40) for index in range(section_count)]

        def offset(address: int) -> int | None:
            for _, virtual_size, virtual_address, raw_size, raw_offset in sections:
                if virtual_address <= address < virtual_address + max(virtual_size, raw_size):
                    return raw_offset + address - virtual_address
            return None

        names: list[str] = []
        # Directory 1 is the import table, 13 the delay-load table; both hold
        # the library's name at a fixed field of each fixed-size row.
        for directory, row_size, name_field in ((1, 20, 12), (13, 32, 4)):
            address, size = struct.unpack_from("<II", data, directories + directory * 8)
            start = offset(address) if address and size else None
            if start is None:
                continue
            for row in range(start, start + size, row_size):
                (name_address,) = struct.unpack_from("<I", data, row + name_field)
                if name_address == 0:
                    break
                if (name := offset(name_address)) is not None:
                    names.append(cls._string(data, name))
        return tuple(names)

    @classmethod
    def _macho(cls, data: bytes, base: int) -> tuple[str, ...]:
        order = "<"
        wide = data[base : base + 4] == b"\xcf\xfa\xed\xfe"
        (count,) = struct.unpack_from(order + "I", data, base + 16)
        cursor = base + (32 if wide else 28)
        names: list[str] = []
        for _ in range(count):
            command, size = struct.unpack_from(order + "II", data, cursor)
            # LC_LOAD_DYLIB, LC_LOAD_WEAK_DYLIB, LC_REEXPORT_DYLIB, LC_LAZY_LOAD_DYLIB, LC_LOAD_UPWARD_DYLIB
            if command in (0xC, 0x80000018, 0x8000001F, 0x20, 0x80000023):
                (name,) = struct.unpack_from(order + "I", data, cursor + 8)
                names.append(cls._string(data, cursor + name))
            cursor += size
        return tuple(names)

    @classmethod
    def _fat(cls, data: bytes) -> tuple[str, ...]:
        wide = data[:4] == b"\xca\xfe\xba\xbf"
        (count,) = struct.unpack_from(">I", data, 4)
        names: list[str] = []
        for index in range(count):
            if wide:
                (offset,) = struct.unpack_from(">Q", data, 8 + index * 32 + 8)
            else:
                (offset,) = struct.unpack_from(">I", data, 8 + index * 20 + 8)
            names.extend(name for name in cls._macho(data, offset) if name not in names)
        return tuple(names)


class _StdlibGraph:
    """Target-conditioned module dependency and platform-restriction graph."""

    def __init__(self, root: Path) -> None:
        from src.compiler.python.frontend.imports import ImportResolver
        from src.compiler.python.frontend.packages import (
            PackageManifestReader,
            PackageManifestValidator,
            TargetSelector,
        )
        from src.compiler.python.frontend.sources import SourceDirective, SourceDirectiveScanner, StdlibRepository

        self.root = root.resolve()
        self.constraints: dict[Path, list[tuple[str, tuple[TargetSelector, ...]]]] = defaultdict(list)
        reader = PackageManifestReader()
        validator = PackageManifestValidator()
        for path in sorted(self.root.rglob("btrc.toml")):
            manifest = reader.read(str(path))
            package = validator.validate_identity(manifest, str(path))
            groups: dict[tuple[Path, str], list[TargetSelector]] = defaultdict(list)
            for provider in validator.providers(manifest, str(path)):
                groups[Path(provider.module), "provider selection"].append(provider.selector)
                groups[Path(provider.implementation), "provider implementation"].append(provider.selector)
            for binding in validator.bindings(manifest, str(path.parent), package, str(path)):
                groups[Path(binding.module), "native bindings"].append(binding.selector)
            for entry in validator.auxiliary_entries(manifest, str(path)):
                groups[Path(entry.value).resolve(), "auxiliary executable"].append(entry.selector)
            for (module, kind), selectors in groups.items():
                self.constraints[module.resolve()].append((kind, tuple(selectors)))
        self.operating_systems = frozenset(row.operating_system for row in TARGET_ROWS)
        self.resolver = ImportResolver(StdlibRepository(directory=str(self.root)))
        self.scanner = SourceDirectiveScanner()
        self._dependencies: dict[tuple[str, Path], tuple[Path, ...]] = {}
        self._policies: dict[str, object] = {}
        self._directives: dict[str, list[SourceDirective]] = {}

    def restriction(self, module: Path, target: object) -> str | None:
        relative = module.relative_to(self.root)
        for segment in relative.parts[:-1]:
            if segment.lower() in self.operating_systems and segment.lower() != target.operating_system:
                return f"{relative.as_posix()} belongs to {segment.lower()}"
        for kind, selectors in self.constraints.get(module, ()):
            if not any(selector.selected_for(target) for selector in selectors):
                return f"{relative.as_posix()} has no {kind} for {target.label}"
        return None

    def dependencies(self, module: Path, target: object) -> tuple[Path, ...]:
        from src.compiler.python.frontend.packages import PackageImportPolicy, ResolvedPackages
        from src.compiler.python.frontend.sources import ConditionalEnvironment, SourceConditionals
        from src.compiler.python.syntax.ast.generated import RelativePath

        key = target.label, module
        if key not in self._dependencies:
            conditioned = SourceConditionals(ConditionalEnvironment(target)).condition(module.read_text(), str(module))
            if target.label not in self._policies:
                self._policies[target.label] = PackageImportPolicy(target)
            paths = list(self._policies[target.label].provider_for(str(module)))
            if conditioned.text not in self._directives:
                self._directives[conditioned.text] = self.scanner.scan(conditioned.text)
            for directive in self._directives[conditioned.text]:
                spec = RelativePath(path=directive.payload) if directive.kind == "btrc_include" else directive.payload
                paths.extend(self.resolver.import_paths(spec, str(module.parent), ResolvedPackages.empty(target)))
            dependencies = tuple(sorted({Path(path).resolve() for path in paths if path.endswith(".btrc")}))
            for dependency in dependencies:
                if not dependency.is_relative_to(self.root):
                    raise ValueError(f"stdlib source {module} imports outside the inventory: {dependency}")
            self._dependencies[key] = dependencies
        return self._dependencies[key]


class _NativeLoadEnvironment(ConditionalEnvironment):
    """Evaluate target macros and explicitly disabled fixture switches in C guards."""

    def __init__(self, target: str, fixture_defines: set[str] | frozenset[str]) -> None:
        super().__init__(PackageTarget.parse(target))
        self.fixture_defines = fixture_defines

    def classify(self, name: str) -> str:
        if name in self.fixture_defines:
            return self.ABSENT
        kind = super().classify(name)
        # A C header or a build flag may supply any other non-target name.
        return self.FOREIGN if kind == self.ABSENT else kind


class DependencyAudit:
    """Every requirement of every stdlib module, classified by the policy."""

    def __init__(self, policy: DependencyPolicy | None = None, stdlib: Path = STDLIB, runtime: Path = RUNTIME) -> None:
        self.policy = policy if policy is not None else DependencyPolicy()
        self.stdlib = stdlib.resolve()
        self.runtime = runtime.resolve()
        self.root = self.stdlib.parents[1]
        self.targets = tuple(
            (row.label, row.operating_system, row.architecture, row.environment) for row in TARGET_ROWS
        )
        self._claimed: set[Path] = set()
        self._reached: dict[str, frozenset[Path]] = {}
        self._inventory = None
        include_dirs: list[Path] = []
        if self.stdlib.is_dir():
            for manifest in sorted(self.stdlib.rglob("btrc.toml")):
                doc = tomllib.loads(manifest.read_text())
                for entry in doc.get("native", {}).get("include-directories", ()):
                    candidate = (manifest.parent / entry["path"]).resolve()
                    if candidate.is_dir() and candidate.is_relative_to(self.stdlib):
                        include_dirs.append(candidate)
        self._include_dirs: tuple[Path, ...] = tuple(dict.fromkeys(include_dirs))

    # ── target and module names ────────────────────────────────────────────

    def _selected(self, record: dict, systems: tuple[str, ...] | None = None) -> tuple[str, ...]:
        """Target labels a manifest record's os/arch/env selectors name."""
        wanted_systems = record.get("os") or systems
        return tuple(
            label
            for label, system, architecture, environment in self.targets
            if (not wanted_systems or system in wanted_systems)
            and (not record.get("arch") or architecture in record["arch"])
            and (not record.get("env") or environment in record["env"])
        )

    def _path_systems(self, path: Path) -> tuple[str, ...] | None:
        """The systems a file's directory names restrict it to, if any."""
        base = self.stdlib if path.is_relative_to(self.stdlib) else self.runtime
        systems: set[str] | None = None
        for segment in path.relative_to(base).parts[:-1]:
            named = DIRECTORY_SYSTEMS.get(segment.lower())
            if named is not None:
                systems = set(named) if systems is None else systems & set(named)
        return None if systems is None else tuple(sorted(systems))

    def _name(self, path: Path) -> str:
        if path.is_relative_to(self.stdlib):
            relative = path.relative_to(self.stdlib)
            return relative.with_suffix("").as_posix() if path.suffix == ".btrc" else relative.as_posix()
        return path.relative_to(self.root / "src").as_posix()

    @staticmethod
    def _module(package: Path, module: str) -> str:
        return (package / Path(*module.split("."))).as_posix().removeprefix("./")

    def _reachable(self, target: str) -> frozenset[Path]:
        """The modules a program for `target` can reach: every export, and what each imports there.

        A module no manifest exports is private to its package. It counts
        only on the targets where an export, or the provider a manifest
        selects for one, imports it.
        """
        if target not in self._reached:
            # Imported here: the graph pulls in the reference compiler's frontend.
            from src.compiler.python.frontend.packages import PackageTarget

            if self._inventory is None:
                self._inventory = _StdlibGraph(self.stdlib)
            inventory = self._inventory
            selected = PackageTarget.parse(target)
            pending: list[Path] = []
            for manifest in sorted(self.stdlib.rglob("btrc.toml")):
                package = tomllib.loads(manifest.read_text()).get("package", {})
                for export in package.get("exports", ()):
                    pending.append((manifest.parent / Path(*export.split("."))).with_suffix(".btrc").resolve())
            reached: set[Path] = set()
            while pending:
                module = pending.pop()
                if module in reached or not module.is_file() or inventory.restriction(module, selected) is not None:
                    continue
                reached.add(module)
                pending.extend(inventory.dependencies(module, selected))
            self._reached[target] = frozenset(reached)
        return self._reached[target]

    # ── the four sources ───────────────────────────────────────────────────

    def requirements(self) -> list[Requirement]:
        found: set[Requirement] = set()
        self._claimed.clear()
        for manifest in sorted(self.stdlib.rglob("btrc.toml")):
            found.update(self._manifest(manifest))
        for path in sorted([*self.stdlib.rglob("*"), *self.runtime.rglob("*")]):
            if not path.is_file():
                continue
            if self._vendored_row(path) is not None:
                continue
            if path.suffix in (".btrc", ".java") or (path.suffix in C_FAMILY and path not in self._claimed):
                modules = (self._name(path),)
                targets = self._selected({}, self._path_systems(path))
                if path.suffix == ".btrc" and path.is_relative_to(self.stdlib):
                    targets = tuple(target for target in targets if path in self._reachable(target))
                found.update(self._file(path, modules, targets, frozenset(), set()))
        found.update(self._bundled())
        found.update(self._vendored_pins())
        return sorted(found)

    def _manifest(self, manifest: Path) -> list[Requirement]:
        document = tomllib.loads(manifest.read_text())
        native = document.get("native", {})
        package = manifest.parent.relative_to(self.stdlib)
        where = manifest.relative_to(self.stdlib).as_posix()
        found: list[Requirement] = []
        for kind in ("pkg-config", "libraries", "frameworks"):
            for record in native.get(kind, ()):
                modules = [self._module(package, module) for module in record.get("modules", ())] or [
                    package.as_posix()
                ]
                found.extend(
                    self._require(module, target, kind, record["name"], f"{kind} record in {where}")
                    for module in modules
                    for target in self._selected(record)
                )
        files: dict[Path, tuple[set[str], set[str], set[str]]] = {}
        for record in native.get("bindings", ()):
            self._bind(files, manifest.parent / record["header"], [self._module(package, record["module"])], record)
        for record in native.get("sources", ()):
            modules = [self._module(package, module) for module in record.get("modules", ())] or [package.as_posix()]
            self._bind(files, manifest.parent / record["path"], modules, record)
        # A toolkit module (`[[native.toolkits]]`) is a library of its own,
        # built beside programs on its systems and loaded only when chosen:
        # its link records and sources count under the toolkit's name.
        for record in native.get("toolkits", ()):
            toolkit = (package / "Toolkits" / record["name"]).as_posix()
            for kind in ("pkg-config", "libraries", "frameworks"):
                found.extend(
                    self._require(toolkit, target, kind, name, f"toolkit {record['name']} in {where}")
                    for name in record.get(kind, ())
                    for target in self._selected(record)
                )
            for source in record.get("sources", ()):
                self._bind(files, manifest.parent / source, [toolkit], record)
        for path, (modules, targets, explicit) in files.items():
            if path.is_file():
                found.extend(
                    self._file(
                        path.resolve(), tuple(sorted(modules)), tuple(sorted(targets)), frozenset(explicit), set()
                    )
                )
        return found

    def _bind(self, files: dict, path: Path, modules: list[str], record: dict) -> None:
        bound_modules, bound_targets, explicit = files.setdefault(path, (set(), set(), set()))
        bound_modules.update(modules)
        bound_targets.update(self._selected(record))
        explicit.update(record.get("os", ()))

    def _require(self, module: str, target: str, kind: str, name: str, evidence: str, source: str = "") -> Requirement:
        _, dependency = self.policy.classify(target.split("-", 1)[0], kind, name, source)
        return Requirement(module, target, dependency, kind, name, evidence, source)

    def _conditional(self, system: str, kind: str, name: str, explicit: frozenset[str]) -> bool:
        """True for another system's name in a source several systems share.

        Such a source reaches it only under that system's conditional; the
        strict stdlib check compiles every target and would refuse it
        otherwise. A name the policy knows as a third-party dependency still
        counts wherever a manifest record selects the system by name.
        """
        if self.policy.supplied_by(system, kind, name) or self.policy.excepted(kind, name):
            return False
        if not self.policy.supplied_somewhere(kind, name):
            return False
        return system not in explicit or self.policy.dependency(kind, name) == name

    @staticmethod
    def _target_loads(
        text: str, path: Path, targets: tuple[str, ...], fixture_defines: set[str] | frozenset[str] = frozenset()
    ) -> dict[str, set[str]]:
        """Use the compiler's target macros for guarded literal native loads.

        Only branches that contain a loader call participate. Native files
        otherwise include SDK headers and use implementation-specific macros
        outside the language's conditional grammar. If a guard cannot be
        interpreted, keep every load visible for that target.
        """
        loads = set(RUNTIME_LOAD.findall(text))
        if not loads:
            return {}
        if any("\n" in call.group() for call in RUNTIME_LOAD.finditer(text)):
            return dict.fromkeys(targets, loads)
        local_macros = set(re.findall(r"^\s*#\s*(?:define|undef)\s+(\w+)", text, re.MULTILINE))
        blocks: list[list[str]] = [[]]
        for line in text.splitlines():
            directive = re.match(r"^[ \t]*#[ \t]*(if|ifdef|ifndef|elif|else|endif)\b", line)
            if directive:
                name = directive[1]
                if name in {"if", "ifdef", "ifndef"}:
                    blocks.append([line])
                elif len(blocks) > 1:
                    blocks[-1].append(line)
                    if name == "endif":
                        group = blocks.pop()
                        if any(RUNTIME_LOAD.search(member) for member in group):
                            blocks[-1].extend(group)
            elif RUNTIME_LOAD.search(line):
                blocks[-1].append(line)
        if len(blocks) != 1:
            return dict.fromkeys(targets, loads)

        guarded = "\n".join(blocks[0])
        if any(
            local_macros.intersection(re.findall(r"\w+", line)) for line in blocks[0] if line.lstrip().startswith("#")
        ):
            return dict.fromkeys(targets, loads)
        result = {}
        for target in targets:
            environment = _NativeLoadEnvironment(target, fixture_defines)
            try:
                source = SourceConditionals(environment).condition(guarded, str(path))
            except PreprocessorConditionalError:
                result[target] = loads
            else:
                result[target] = set(RUNTIME_LOAD.findall(source.text))
        return result

    def _file(
        self,
        path: Path,
        modules: tuple[str, ...],
        targets: tuple[str, ...],
        explicit: frozenset[str],
        seen: set[Path],
        via: str = "",
    ) -> list[Requirement]:
        """A source's own system headers, loads and launches, and those of what it includes."""
        if path in seen:
            return []
        seen.add(path)
        self._claimed.add(path)
        vendored = self._vendored_row(path)
        if vendored is not None:
            # The pin is the review, so the file is not scanned include by
            # include. Reaching it is the requirement, and `_class` accepts
            # it only for the row's modules and systems.
            relative = path.relative_to(self.root).as_posix()
            evidence = f"{via or 'a native source'} includes it"
            return [
                Requirement(module, target, vendored["dependency"], "vendored", relative, evidence, via)
                for module in modules
                for target in targets
            ]
        text = path.read_text(errors="replace")
        where = self._name(path) if path.suffix != ".btrc" else self._name(path) + ".btrc"
        narrowed = self._path_systems(path)
        if narrowed is not None:
            targets = tuple(target for target in targets if target.split("-", 1)[0] in narrowed)
            if len(narrowed) == 1:
                explicit = explicit | frozenset(narrowed)
        found: list[Requirement] = []
        scans = [("headers", SYSTEM_INCLUDE, "includes"), ("loads", RUNTIME_LOAD, "loads at run time")]
        scans.append(("programs", BTRC_LAUNCH if path.suffix == ".btrc" else C_LAUNCH, "launches"))
        if path.suffix == ".java":
            scans = [("classes", JAVA_IMPORT, "imports")]
        feature_names = {name for _, source, name in self.policy.feature_loads if source == where}
        target_loads = (
            self._target_loads(text, path, targets, self.policy.load_fixture_defines[where])
            if feature_names and path.suffix in C_FAMILY
            else {}
        )
        for kind, pattern, verb in scans:
            for name in sorted(set(pattern.findall(text))):
                if kind == "headers":
                    first_party = next(
                        (
                            (inc / name).resolve()
                            for inc in self._include_dirs
                            if (inc / name).resolve().is_file() and (inc / name).resolve().is_relative_to(self.stdlib)
                        ),
                        None,
                    )
                    if first_party is not None:
                        found.extend(self._file(first_party, modules, targets, explicit, seen))
                        continue
                for target in targets:
                    system = target.split("-", 1)[0]
                    if kind == "loads" and name in feature_names and target_loads and name not in target_loads[target]:
                        continue
                    if self._conditional(system, kind, name, explicit):
                        continue
                    found.extend(
                        self._require(module, target, kind, name, f"{where} {verb} it", where) for module in modules
                    )
        if path.suffix in C_FAMILY:
            for name in LOCAL_INCLUDE.findall(text):
                for base in (
                    path.parent,
                    self.runtime / "core",
                    self.runtime / "windows-win32",
                    self.runtime / "windows-posix",
                    self.runtime / "gpu",
                ):
                    included = (base / name).resolve()
                    if included.is_file() and (
                        included.is_relative_to(self.stdlib) or included.is_relative_to(self.runtime)
                    ):
                        found.extend(self._file(included, modules, targets, explicit, seen, where))
                        break
        return found

    def _vendored_row(self, path: Path) -> dict | None:
        """The vendored-sources row that pins `path`, if one does."""
        if not self.policy.vendored_files or not path.is_relative_to(self.root):
            return None
        return self.policy.vendored_files.get(path.relative_to(self.root).as_posix())

    def _vendored_pins(self) -> list[Requirement]:
        """A pinned vendored file that is missing, linked elsewhere or changed by even one byte."""
        found: list[Requirement] = []
        for name, row in sorted(self.policy.vendored_files.items()):
            path = self.root / name
            if not path.is_file():
                evidence = "reviewed vendored source is missing"
            elif path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != row["sha256"][name]:
                evidence = "differs from the reviewed vendored source"
            else:
                continue
            found.extend(
                Requirement(module, target, f"unverified vendored source {name}", "bundled", name, evidence)
                for module in row["modules"]
                for target in self._selected(row)
            )
        return found

    @staticmethod
    def _generated_properties(data: bytes) -> bool:
        """The generator's header, arrays of literals only, and no imports, native declarations or preprocessor."""
        if CHARACTER_PROPERTIES_HEADER not in data or b"static const" not in data:
            return False
        code = PROPERTY_ARRAY.sub(b"", data)
        if b"static const" in code:
            return False
        return not any(line.lstrip().startswith((b"import", b"extern", b"#")) for line in code.splitlines())

    def _bundled(self) -> list[Requirement]:
        """Attribute copyright notices and verify the exact copies of normative property data."""
        found: list[Requirement] = []
        pins = {name: digest for entry in self.policy.standard_data for name, digest in entry["sha256"].items()}
        for base in (self.stdlib, self.runtime):
            for path in sorted(base.rglob("*")):
                if not path.is_file() or path.suffix in (".md", ".toml", ".lock", ".symbols"):
                    continue
                relative = path.relative_to(self.root).as_posix()
                if relative in self.policy.vendored_files:
                    continue
                if relative in pins:
                    expected = pins.pop(relative)
                    data = path.read_bytes()
                    if path.is_symlink() or hashlib.sha256(data).hexdigest() != expected:
                        found.extend(self._data_problems(path, "differs from the reviewed property table or license"))
                    elif relative in DATA_LICENSE_PREFIXES and data.startswith(DATA_LICENSE_PREFIXES[relative]):
                        pass
                    elif relative == WAYLAND_DATA + "KeysymData.h":
                        if not KEYSYM_TABLE.fullmatch(data):
                            found.extend(self._data_problems(path, "is not a generated keysym registry"))
                    elif relative == WAYLAND_DATA + "KeysymCaseData.h":
                        if not KEYSYM_CASE_TABLE.fullmatch(data):
                            found.extend(self._data_problems(path, "is not a generated Unicode case table"))
                    elif relative == CHARACTER_PROPERTIES:
                        if not self._generated_properties(data):
                            found.extend(self._data_problems(path, "is not a generated character property table"))
                    elif path.suffix != ".h" or not UNICODE_PROPERTY_TABLE.fullmatch(data):
                        found.extend(self._data_problems(path, "is not a generated Unicode property table"))
                    continue
                noticed = path.name.upper().startswith(NOTICE_FILES) or NOTICE.search(path.read_text(errors="replace"))
                if not noticed:
                    continue
                if any(relative.startswith(row["path"]) for row in self.policy.os_interfaces):
                    continue
                row = next((row for row in self.policy.bundled if relative.startswith(row["path"])), None)
                if row is None:
                    found.extend(
                        Requirement(
                            self._name(path),
                            label,
                            f"bundled source {relative}",
                            "bundled",
                            relative,
                            "carries a copyright notice no policy row attributes",
                        )
                        for label in self._selected({}, self._path_systems(path))
                    )
                    continue
                found.extend(
                    Requirement(
                        module, label, row["dependency"], "bundled", row["path"], f"{row['path']} is bundled source"
                    )
                    for module in row["modules"]
                    for label in self._selected(row)
                )
        for name in sorted(pins):
            found.extend(self._data_problems(self.root / name, "reviewed property table or license is missing"))
        return found

    def _data_problems(self, path: Path, evidence: str) -> list[Requirement]:
        name = path.relative_to(self.root).as_posix()
        return [
            Requirement(self._name(path), target, f"unverified standards data {name}", "bundled", name, evidence)
            for target in self._selected({}, self._path_systems(path))
        ]

    # ── classification ─────────────────────────────────────────────────────

    def third_party(self) -> list[Requirement]:
        return [item for item in self.requirements() if self._class(item) == "third-party"]

    def _class(self, item: Requirement) -> str:
        if item.kind == "bundled":
            return "third-party"
        if item.kind == "vendored":
            row = self.policy.vendored_files.get(item.name)
            listed = row is not None and item.module in row["modules"] and item.operating_system in row["os"]
            return "vendored" if listed else "third-party"
        return self.policy.classify(item.operating_system, item.kind, item.name, item.source)[0]

    def check(self) -> list[str]:
        """Problems, each naming module, target and dependency; empty when the policy holds."""
        problems: list[str] = []
        requirements = self.requirements()
        findings = [item for item in requirements if self._class(item) == "third-party"]
        pending = {(row["dependency"], row["module"], system) for row in self.policy.pending for system in row["os"]}
        seen: set[tuple[str, str, str]] = set()
        for item in findings:
            key = (item.dependency, item.module, item.operating_system)
            if item.kind == "vendored":
                # No pending row excuses this: the vendored row itself is the
                # list of who may use the source and where.
                row = self.policy.vendored_files[item.name]
                problems.append(
                    f"vendored source outside its row: module {item.module} on target {item.target} uses "
                    f"{item.name} ({item.evidence}); the {row['name']} row allows "
                    f"{', '.join(row['modules'])} on {', '.join(row['os'])}"
                )
                continue
            seen.add(key)
            if key not in pending:
                problems.append(
                    f"third-party requirement: module {item.module} on target {item.target} requires "
                    f"{item.dependency} ({item.kind} {item.name}: {item.evidence})"
                )
        for dependency, module, system in sorted(pending - seen):
            problems.append(
                f"stale pending row: module {module} no longer requires {dependency} on {system}; "
                f"remove it from {self.policy.path.name}"
            )
        used = {item.name for item in requirements if item.kind == "vendored"}
        for name in sorted(set(self.policy.vendored_files) - used):
            if (self.root / name).is_file():
                problems.append(
                    f"stale vendored pin: no native source includes {name}; remove it from {self.policy.path.name}"
                )
        return problems

    def binary_problems(self, path: Path, target: str, *, toolchain: bool = True) -> list[str]:
        """Imports of a built program that its target's system does not supply."""
        system = target.split("-", 1)[0]
        problems = []
        for name in BinaryImports.read(path):
            if toolchain and self.policy.supplied_by("toolchain", "binaries", name.rsplit("/", 1)[-1]):
                continue
            leaf = name if system in ("macos", "ios") else name.rsplit("/", 1)[-1]
            kind, dependency = self.policy.classify(system, "binaries", leaf)
            if kind == "third-party":
                problems.append(f"third-party requirement: {path.name} on target {target} imports {dependency}")
        return problems

    # ── the audit document ─────────────────────────────────────────────────

    def report(self) -> str:
        requirements = self.requirements()
        by_class: dict[str, dict[tuple[str, str], dict[str, set[str]]]] = defaultdict(
            lambda: defaultdict(lambda: defaultdict(set))
        )
        for item in requirements:
            by_class[self._class(item)][(item.dependency, item.module)][item.operating_system].add(
                f"{item.kind} `{item.name}`"
            )
        lines = [
            "# Standard library dependencies",
            "",
            "<!-- Generated by `python -m tests.harness.native report --write`. Edit",
            "     tests/stdlib-dependencies.toml, not this file. -->",
            "",
            "The rule: a stdlib module requires first-party code and what its target's operating",
            "system supplies. Feature-specific",
            "runtime loads are restricted to their recorded source and target. `python -m",
            "tests.harness.native check` enforces it on every manifest link record,",
            "every system header a native source or module includes, every literal run-time load",
            "and process launch, and every file that carries someone else's copyright notice. A",
            "failure names the module, the target and the dependency.",
            "",
            "## Third-party requirements awaiting removal",
            "",
        ]
        resolutions = {(row["dependency"], row["module"]): row["resolution"] for row in self.policy.pending}
        third = by_class.get("third-party", {})
        if not third:
            lines += ["None.", ""]
        else:
            lines += [
                "| Dependency | Module | Targets | How it is required | Replacement |",
                "| --- | --- | --- | --- | --- |",
            ]
            for (dependency, module), systems in sorted(third.items()):
                how = sorted({entry for entries in systems.values() for entry in entries})
                lines.append(
                    f"| {dependency} | `{module}` | {', '.join(sorted(systems))} | {'; '.join(how)} | "
                    f"{resolutions.get((dependency, module), '**unlisted**')} |"
                )
            lines.append("")
        if self.policy.standard_data:
            lines += ["## Standards data used by first-party implementations", ""]
            for entry in self.policy.standard_data:
                lines += [f"- {entry['name']}. {entry['description']} [Upstream data]({entry['source']})"]
                for name in sorted(entry["sha256"]):
                    lines += [f"  - `{name}`"]
            lines.append("")
        if self.policy.original_data:
            lines += ["## Bundled data drawn for this project", ""]
            for entry in self.policy.original_data:
                lines += [f"- {entry['name']}. {entry['description']} Licence: {entry['license']}."]
                for name in sorted(entry["files"]):
                    lines += [f"  - `{name}`"]
            lines.append("")
        if self.policy.vendored_sources:
            lines += [
                "## Reviewed vendored source",
                "",
                "Third-party source the stdlib carries by an owner decision. Each file is pinned by",
                "SHA-256 and is not scanned include by include: the pin is the review. The check fails",
                "when a pinned file changes, and when a module or system outside the row reaches one.",
                "",
            ]
            vendored = by_class.get("vendored", {})
            for row in self.policy.vendored_sources:
                lines += [f"### {row['name']}", "", row["decision"].strip(), ""]
                lines += [f"- Source: {row['source']}"]
                if row.get("generated"):
                    lines += [f"- Generated with: {row['generated']}"]
                if row.get("license"):
                    lines += [f"- License: {row['license']}"]
                allowed = ", ".join(f"`{module}`" for module in row["modules"])
                lines += [f"- Allowed for: {allowed} on {', '.join(row['os'])}"]
                for (dependency, module), systems in sorted(vendored.items()):
                    if dependency == row["dependency"]:
                        lines += [f"- Used by: `{module}` on {', '.join(sorted(systems))}"]
                for name in sorted(row["sha256"]):
                    lines += [f"- `{name}` SHA-256 `{row['sha256'][name]}`"]
                lines.append("")
        lines += ["## Owner decisions", ""]
        if not self.policy.decisions:
            lines += ["None open.", ""]
        for row in self.policy.decisions:
            lines += [f"### {row['title']}", "", row["text"].strip(), ""]
        for classification, heading in (("exception", "The exception"), ("feature", "Feature-specific runtime loads")):
            groups = by_class.get(classification, {})
            if not groups:
                continue
            lines += [
                f"## {heading}",
                "",
                "| Dependency | Module | Targets | How it is required |",
                "| --- | --- | --- | --- |",
            ]
            for (dependency, module), systems in sorted(groups.items()):
                how = sorted({entry for entries in systems.values() for entry in entries})
                lines.append(f"| {dependency} | `{module}` | {', '.join(sorted(systems))} | {'; '.join(how)} |")
            lines.append("")
        lines += ["## What each operating system supplies, as the stdlib uses it", ""]
        used: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
        for item in requirements:
            if self._class(item) == "os" and item.kind != "headers":
                # A Java class is reported by its package's first two segments.
                name = ".".join(item.name.split(".")[:2]) + ".*" if item.kind == "classes" else item.name
                used[item.operating_system][item.kind].add(name)
        for system in sorted(used):
            parts = [
                f"{kind}: {', '.join(f'`{name}`' for name in sorted(names))}"
                for kind, names in sorted(used[system].items())
            ]
            lines.append(f"- **{system}**: {'; '.join(parts)}")
        lines.append("")
        return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tests.harness.native", description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check", help="fail on any third-party requirement the policy does not list")
    listing = commands.add_parser("list", help="print every requirement with its class")
    listing.add_argument("--third-party", action="store_true")
    report = commands.add_parser("report", help="print, write or verify the audit document")
    report.add_argument("--write", action="store_true")
    report.add_argument("--check", action="store_true")
    binary = commands.add_parser("binary", help="classify the libraries a built program imports")
    binary.add_argument("--target", required=True)
    binary.add_argument("path", type=Path, nargs="+")
    arguments = parser.parse_args(argv)
    audit = DependencyAudit()
    if arguments.command == "check":
        problems = audit.check()
        for problem in problems:
            print(problem, file=sys.stderr)
        if problems:
            return 1
        waiting = sorted({row["dependency"] for row in audit.policy.pending})
        print(
            "stdlib dependencies: no unlisted third-party requirement"
            + (f"; awaiting removal: {', '.join(waiting)}" if waiting else "")
        )
        return 0
    if arguments.command == "list":
        for item in audit.requirements():
            kind = audit._class(item)
            if not arguments.third_party or kind == "third-party":
                print(
                    f"{kind}\t{item.module}\t{item.target}\t{item.dependency}\t{item.kind} {item.name}\t{item.evidence}"
                )
        return 0
    if arguments.command == "report":
        text = audit.report()
        if arguments.write:
            REPORT.write_text(text)
        elif arguments.check:
            if not REPORT.is_file() or REPORT.read_text() != text:
                print(
                    f"{REPORT.relative_to(REPO)} is stale: run `python -m tests.harness.native report --write`",
                    file=sys.stderr,
                )
                return 1
        else:
            print(text)
        return 0
    problems = [problem for path in arguments.path for problem in audit.binary_problems(path, arguments.target)]
    for problem in problems:
        print(problem, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
