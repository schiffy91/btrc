"""Write and check each stdlib package's btrc.headers.

A compile without BTRC_NATIVE_HEADER_READER answers its typed header reads
from these files (NativeHeaderDescriptions in both compilers). Each entry is
the reader's semantics for one binding, target triple and argument list. A
binding's arguments depend on which of its package's module-scoped
declarations a program activates, so every such combination gets an entry.

Targets in PINNED are read through the sysroot the pinned dev shell
provides, and every binding must read. Every other target is read through a
stub sysroot that holds no SDK headers, as the cross-target tests do; only the
bindings whose headers need nothing beyond the compiler's own headers read,
and only those get entries.

`generate` reads each target this host can read and keeps the committed
entries of the others. `check` recomputes every entry's key (module, target,
header digest, arguments) on any host, and with a reader compares the
reader's answers for the targets this host can read.
"""

from __future__ import annotations

import itertools
import json
import os
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from ..python.abi.generated import TARGET_ROWS
from ..python.frontend.native_imports import NativeDeclarationImporter, NativeHeaderDescriptions
from ..python.frontend.packages import NativeLinkPlan, PackageTarget

# Targets whose sysroots come from the pinned dev shell on the Linux hosts
# that run lint, so a reader there regenerates them exactly.
PINNED = ("linux-x86_64", "windows-aarch64", "windows-x86_64")

# Module-scoped declarations a binding's arguments can vary by. More optional
# groups than this get only the none and all combinations.
EXHAUSTIVE_GROUPS = 4
READ_TIMEOUT = 300
WORKERS = 8


@dataclass(frozen=True)
class HeaderRead:
    root: str
    module: str
    target: str
    header: str
    command: tuple[str, ...]
    arguments: tuple[str, ...]
    sysroot: str

    def entry(self, semantics: str) -> dict:
        return {
            "arguments": list(self.arguments),
            "header": self.header,
            "module": self.module,
            "semantics": semantics,
            "target": self.target,
        }

    def key(self) -> tuple:
        return (self.module, self.target, self.header, self.arguments)


class NativeHeaderDescriptionSet:
    def __init__(self, repository_root: Path):
        self._stdlib = repository_root / "src" / "stdlib"
        self._importer = NativeDeclarationImporter()

    @staticmethod
    def rows():
        return list(TARGET_ROWS)

    @staticmethod
    def sysroot(row) -> str | None:
        from src.runtime.link_plan.native_plan import NativePlanError, TargetToolchain

        try:
            return str(TargetToolchain(row, environment=dict(os.environ)).sysroot())
        except NativePlanError:
            return None

    @staticmethod
    def stub_sysroot(directory: Path, row) -> str:
        """A sysroot with the files that name its kind and no SDK headers (tests/harness/native.py)."""
        sysroot = directory / row.label
        sysroot.mkdir(parents=True, exist_ok=True)
        if row.sysroot_kind == "xcrun":
            settings = {"CanonicalName": f"{row.sysroot_name}{row.minimum_version}", "Version": row.minimum_version}
            (sysroot / "SDKSettings.json").write_text(json.dumps(settings), encoding="utf-8")
        elif row.sysroot_kind == "zig-mingw":
            headers = sysroot / "include" / "any-windows-any"
            headers.mkdir(parents=True, exist_ok=True)
            (headers / "_mingw_mac.h").write_text("#define __MINGW64_VERSION_MAJOR 0\n", encoding="utf-8")
        elif row.sysroot_kind == "ndk":
            (sysroot / "usr" / "include" / "android").mkdir(parents=True, exist_ok=True)
            (sysroot / "usr" / "include" / "android" / "api-level.h").write_text("/* stub */\n", encoding="utf-8")
        return str(sysroot)

    def reads(self, row, reader: str, sysroot: str | None) -> list[HeaderRead]:
        """Every read a stdlib program for `row` can ask for, with the reader and sysroot given."""
        target = PackageTarget.from_row(row)
        sources = sorted(str(path) for path in self._stdlib.rglob("*.btrc"))
        plan = NativeLinkPlan(target, (), ()).with_stdlib(str(self._stdlib), sources)
        roots = {package.name: package.root for package in plan.packages}
        argument_kinds = {"include-directory", "define", "pkg-config"}
        reads = {}
        for binding in plan.bindings:
            if binding.language == "java":
                continue
            root = roots[binding.package]
            module = os.path.realpath(binding.module)
            scoped = [
                declaration
                for declaration in plan.declarations
                if declaration.package == binding.package
                and declaration.kind in argument_kinds
                and declaration.selected_for(target)
            ]
            optional = [
                declaration
                for declaration in scoped
                if declaration.modules and module not in {os.path.realpath(item) for item in declaration.modules}
            ]
            if len(optional) <= EXHAUSTIVE_GROUPS:
                subsets = [
                    set(chosen)
                    for size in range(len(optional) + 1)
                    for chosen in itertools.combinations(range(len(optional)), size)
                ]
            else:
                subsets = [set(), set(range(len(optional)))]
            for chosen in subsets:
                inactive = {id(item) for index, item in enumerate(optional) if index not in chosen}
                declarations = tuple(
                    declaration for declaration in plan.declarations if id(declaration) not in inactive
                )
                variant = NativeLinkPlan(target, plan.packages, declarations)
                marked = sysroot is None
                command = self._importer._reader_arguments(
                    binding, variant, reader, row.triple, NativeHeaderDescriptions.SYSROOT if marked else sysroot
                )
                read = HeaderRead(
                    root=root,
                    module=NativeHeaderDescriptions.relative(binding.module, root),
                    target=row.triple,
                    header=NativeHeaderDescriptions.header_digest(binding.header),
                    command=tuple(command),
                    arguments=tuple(NativeHeaderDescriptions.arguments(command[1:], root, "" if marked else sysroot)),
                    sysroot="" if marked else sysroot,
                )
                reads.setdefault(read.key(), read)
        return list(reads.values())

    @staticmethod
    def semantics(read: HeaderRead, required: bool = True) -> str | None:
        environment = {
            name: value
            for name, value in os.environ.items()
            if name not in NativeDeclarationImporter.SCRATCH_ENVIRONMENT
        }
        result = subprocess.run(read.command, capture_output=True, env=environment, timeout=READ_TIMEOUT, check=False)
        if result.returncode:
            if not required:
                return None
            message = result.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"{read.module} ({read.target}): the reader exited {result.returncode}: {message}")
        document = json.loads(result.stdout)
        NativeHeaderDescriptionSet._relocate(document, read.root, read.sysroot)
        return json.dumps(document, sort_keys=True, separators=(",", ":"))

    @staticmethod
    def _relocate(value, root: str, sysroot: str) -> None:
        """Spell declaration sources relative to the package, the sysroot as ${sysroot}, others by name."""
        if isinstance(value, list):
            for item in value:
                NativeHeaderDescriptionSet._relocate(item, root, sysroot)
            return
        if not isinstance(value, dict):
            return
        for key, item in value.items():
            if key == "source" and isinstance(item, str) and item:
                path = NativeHeaderDescriptions.slashes(item)
                prefix = NativeHeaderDescriptions.slashes(root).rstrip("/") + "/"
                marked = NativeHeaderDescriptions.slashes(sysroot).rstrip("/") + "/" if sysroot else None
                if path.startswith(prefix):
                    value[key] = path[len(prefix) :]
                elif marked and path.startswith(marked):
                    value[key] = NativeHeaderDescriptions.SYSROOT + "/" + path[len(marked) :]
                else:
                    value[key] = "<toolchain>/" + path.rsplit("/", 1)[-1]
            else:
                NativeHeaderDescriptionSet._relocate(item, root, sysroot)

    @staticmethod
    def load(root: str) -> list[dict]:
        return list(NativeHeaderDescriptions().entries(root))

    @staticmethod
    def render(entries: list[dict]) -> str:
        ordered = sorted(entries, key=lambda entry: (entry["module"], entry["target"], entry["arguments"]))
        lines = ",\n".join("    " + json.dumps(entry, sort_keys=True, separators=(",", ":")) for entry in ordered)
        body = f"[\n{lines}\n  ]" if ordered else "[]"
        return f'{{\n  "entries": {body},\n  "schema": "{NativeHeaderDescriptions.SCHEMA}"\n}}\n'

    def _package_roots(self) -> list[str]:
        return sorted(os.path.realpath(path.parent) for path in self._stdlib.rglob("btrc.toml"))

    def _collect(self, reader: str | None, stubs: Path):
        """Each row's expected reads, which rows this host can read, and which rows are stubbed."""
        expected, readable, stubbed = {}, set(), set()
        for row in self.rows():
            if row.label in PINNED:
                sysroot = self.sysroot(row) if reader else None
            else:
                stubbed.add(row.triple)
                sysroot = self.stub_sysroot(stubs, row) if reader else None
            if reader and sysroot is not None:
                readable.add(row.triple)
            expected[row.triple] = self.reads(row, reader or "", sysroot)
        return expected, readable, stubbed

    @staticmethod
    def _read_all(reads: list[HeaderRead], stubbed: set[str]) -> dict[tuple, str]:
        """Each read's answer; a stubbed target's reads that fail have none."""
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            results = list(
                pool.map(lambda read: NativeHeaderDescriptionSet.semantics(read, read.target not in stubbed), reads)
            )
        return {read.key(): semantics for read, semantics in zip(reads, results, strict=True) if semantics is not None}

    def generate(self, reader: str) -> list[str]:
        with tempfile.TemporaryDirectory(prefix="btrc-native-stubs-") as stubs:
            expected, readable, stubbed = self._collect(reader, Path(stubs))
            reads = [read for triple in readable for read in expected[triple]]
            answers = self._read_all(reads, stubbed)
        written = []
        for root in self._package_roots():
            kept = [entry for entry in self.load(root) if entry["target"] not in readable]
            fresh = [read.entry(answers[read.key()]) for read in reads if read.root == root and read.key() in answers]
            entries = kept + fresh
            path = Path(root) / NativeHeaderDescriptions.FILENAME
            if not entries:
                if path.exists():
                    path.unlink()
                    written.append(str(path))
                continue
            text = self.render(entries)
            if not path.exists() or path.read_text(encoding="utf-8") != text:
                path.write_text(text, encoding="utf-8")
                written.append(str(path))
        skipped = sorted(row.label for row in self.rows() if row.triple not in readable)
        if skipped:
            print("native-headers: kept the committed entries for " + ", ".join(skipped) + " (no sysroot here)")
        return written

    def check(self, reader: str | None) -> list[str]:
        with tempfile.TemporaryDirectory(prefix="btrc-native-stubs-") as stubs:
            expected, readable, stubbed = self._collect(reader, Path(stubs))
            reads = [read for triple in readable for read in expected[triple]]
            answers = self._read_all(reads, stubbed)
        problems = []
        for root in self._package_roots():
            committed = {
                (entry["module"], entry["target"], entry["header"], tuple(entry["arguments"])): entry["semantics"]
                for entry in self.load(root)
            }
            wanted = {read.key(): read for triple in expected for read in expected[triple] if read.root == root}
            name = os.path.relpath(Path(root) / NativeHeaderDescriptions.FILENAME)
            for key in sorted(committed.keys() - wanted.keys()):
                problems.append(f"{name}: stale {key[0]} for {key[1]}")
            for key in sorted(wanted.keys()):
                target = key[1]
                if target in readable:
                    if key in answers and key not in committed:
                        problems.append(f"{name}: missing {key[0]} for {target}")
                    elif key in committed and committed[key] != answers.get(key):
                        problems.append(f"{name}: {key[0]} for {target} differs from the reader")
                elif target not in stubbed and key not in committed:
                    problems.append(f"{name}: missing {key[0]} for {target}")
        unread = sorted(row.label for row in self.rows() if row.triple not in readable)
        if unread and not problems:
            print("native-headers-check: checked keys only for " + ", ".join(unread))
        return problems
