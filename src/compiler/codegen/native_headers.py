"""Write and check each stdlib package's btrc.headers.

A compile without BTRC_NATIVE_HEADER_READER answers its typed header reads
from these files (NativeHeaderDescriptions in both compilers). Each entry is
the reader's semantics for one binding, target triple and argument list. A
binding's arguments depend on which of its package's module-scoped
declarations a program activates, so every such combination gets an entry.

`generate` reads every stdlib binding for each target in TARGETS whose sysroot
this host has, and keeps the other targets' entries. `check` recomputes every
entry's key (module, target, header digest, arguments) on any host, and
compares the reader's semantics for the targets this host can read.
"""

from __future__ import annotations

import itertools
import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from ..python.abi.generated import TARGET_ROWS
from ..python.frontend.native_imports import NativeDeclarationImporter, NativeHeaderDescriptions
from ..python.frontend.packages import NativeLinkPlan, PackageTarget

# Targets whose sysroots come from the pinned dev shell on the Linux hosts
# that run lint, so a reader there regenerates them exactly.
TARGETS = ("linux-x86_64", "windows-aarch64", "windows-x86_64")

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
        return [row for row in TARGET_ROWS if row.label in TARGETS]

    @staticmethod
    def sysroot(row) -> str | None:
        from src.runtime.link_plan.native_plan import NativePlanError, TargetToolchain

        try:
            return str(TargetToolchain(row, environment=dict(os.environ)).sysroot())
        except NativePlanError:
            return None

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
    def semantics(read: HeaderRead) -> str:
        environment = {
            name: value
            for name, value in os.environ.items()
            if name not in NativeDeclarationImporter.SCRATCH_ENVIRONMENT
        }
        result = subprocess.run(read.command, capture_output=True, env=environment, timeout=READ_TIMEOUT, check=False)
        if result.returncode:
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

    def _collect(self, reader: str | None):
        """Each row's expected reads, and which rows this host can read."""
        expected, readable = {}, set()
        for row in self.rows():
            sysroot = self.sysroot(row) if reader else None
            if reader and sysroot is not None:
                readable.add(row.triple)
            expected[row.triple] = self.reads(row, reader or "", sysroot)
        return expected, readable

    @staticmethod
    def _read_all(reads: list[HeaderRead]) -> dict[tuple, str]:
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            results = list(pool.map(NativeHeaderDescriptionSet.semantics, reads))
        return {read.key(): semantics for read, semantics in zip(reads, results, strict=True)}

    def generate(self, reader: str) -> list[str]:
        expected, readable = self._collect(reader)
        if not readable:
            raise RuntimeError("no target in TARGETS has a sysroot on this host")
        reads = [read for triple in readable for read in expected[triple]]
        answers = self._read_all(reads)
        written = []
        for root in self._package_roots():
            kept = [entry for entry in self.load(root) if entry["target"] not in readable]
            fresh = [read.entry(answers[read.key()]) for read in reads if read.root == root]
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
        expected, readable = self._collect(reader)
        reads = [read for triple in readable for read in expected[triple]]
        answers = self._read_all(reads)
        problems = []
        for root in self._package_roots():
            committed = {
                (entry["module"], entry["target"], entry["header"], tuple(entry["arguments"])): entry["semantics"]
                for entry in self.load(root)
            }
            wanted = {read.key(): read for triple in expected for read in expected[triple] if read.root == root}
            name = os.path.relpath(Path(root) / NativeHeaderDescriptions.FILENAME)
            for key in sorted(wanted.keys() - committed.keys()):
                problems.append(f"{name}: missing {key[0]} for {key[1]}")
            for key in sorted(committed.keys() - wanted.keys()):
                problems.append(f"{name}: stale {key[0]} for {key[1]}")
            for key, read in wanted.items():
                if key in committed and read.target in readable and committed[key] != answers[key]:
                    problems.append(f"{name}: {key[0]} for {key[1]} differs from the reader")
        unread = sorted(row.label for row in self.rows() if row.triple not in readable)
        if unread and not problems:
            print("native-headers-check: checked keys only for " + ", ".join(unread))
        return problems
