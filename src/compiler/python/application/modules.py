"""Module-unit compilation: one C unit per source compilation group, reused by key."""

from __future__ import annotations

import contextlib
import copy
import gc
import hashlib
import json
import os
import pickle
import signal
import sys
import threading
import time
import traceback
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from multiprocessing import Pipe
from multiprocessing.connection import Connection, wait
from typing import NoReturn, Protocol

from ..abi.hosted import HOSTED_ABI
from ..analyzer.ownership import OwnershipAnalyzer
from ..analyzer.reachability import StdlibReachability
from ..backend.c_emitter import CEmitter
from ..frontend.native.models import NativeHeaderSource
from ..frontend.packages import NativeLinkPlan
from ..frontend.sources import CompilationGroups, ResolvedSource, SourceDependencyGraph
from ..ir.lowering.classes import ClassLowerer
from ..ir.lowering.session import ModuleLoweringFacts, ProgramLoweringFacts
from ..ir.lowering.types import CodegenError
from ..ir.nodes import CType, IRCall, IRFunctionRef, IRInclude, IRMacroDef, IRMacroUndef, IRModule, IRNode, IRVar
from ..ir.optimization.exceptions.effects import ErrorClause, ErrorEffectAnalysis, ErrorEffectSolution
from ..ir.optimization.optimizer import IROptimizer
from ..ir.verifier import IRVerifier
from ..runtime.catalog import RuntimeHelperCatalog
from ..syntax.ast.codec import AstCanonicalRenderer
from ..syntax.ast.generated import ClassDecl, FunctionDecl, MethodDecl, VarDeclStmt
from .results import CompilerOptions

# The unit that defines every runtime helper of a module-unit program; a
# group's unit is named for its path hash and so never takes this name.
RUNTIME_UNIT_NAME = "unit-runtime"
# The owner of the declarations-only session: a name no compilation group has.
_DECLARATIONS = "\0declarations"
# The worker operations a forked worker's timing report counts, in order.
_TIMED_OPERATIONS = ("lower", "realtime", "finish")
# Words of a C type spelling that name nothing a binding header declares.
_C_TYPE_WORDS = frozenset(
    {"struct", "union", "enum", "const", "volatile", "restrict", "signed", "unsigned"}
    | {"char", "short", "int", "long", "float", "double", "void", "bool", "_Bool"}
)


class CachedModuleArtifacts(Protocol):
    """Value-only view of one verified module artifact bundle."""

    @property
    def record(self) -> str: ...

    @property
    def text(self) -> str: ...

    @property
    def interface_header(self) -> str: ...

    @property
    def link_plan_fragment(self) -> str: ...


class ModuleUnitStore(Protocol):
    """Persistent per-group artifacts; the store frames keys with its toolchain."""

    def load_module_unit(self, identity: str, input_path: str | None = None) -> tuple[str, str] | None: ...

    def load_module_artifacts(self, identity: str, input_path: str | None = None) -> CachedModuleArtifacts | None: ...

    def store_module_unit(
        self,
        identity: str,
        record: str,
        text: str,
        input_path: str | None = None,
        *,
        interface_header: str = "",
        link_plan_fragment: str = "",
    ) -> None: ...


class DisabledModuleUnitStore:
    """Explicit no-reuse store: every group is lowered on every build."""

    @staticmethod
    def load_module_unit(identity: str, input_path: str | None = None) -> None:
        del identity, input_path
        return None

    @staticmethod
    def load_module_artifacts(identity: str, input_path: str | None = None) -> None:
        del identity, input_path
        return None

    @staticmethod
    def store_module_unit(
        identity: str,
        record: str,
        text: str,
        input_path: str | None = None,
        *,
        interface_header: str = "",
        link_plan_fragment: str = "",
    ) -> None:
        del identity, record, text, input_path, interface_header, link_plan_fragment


@dataclass(frozen=True)
class ModuleUnitGraph:
    """Pre-optimization references and roots used to demand generic bodies."""

    edges: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    roots: tuple[str, ...] = ()
    instances: frozenset[str] = frozenset()

    @staticmethod
    def references(value: object) -> tuple[str, ...]:
        names: set[str] = set()
        for node in IRNode.walk_value(value):
            if isinstance(node, IRCall) and isinstance(node.callee, str):
                names.add(node.callee)
            elif isinstance(node, IRFunctionRef | IRVar):
                names.add(node.name)
        return tuple(sorted(names))

    @classmethod
    def from_unit(cls, unit: IRModule, facts: ModuleLoweringFacts) -> ModuleUnitGraph:
        edges = {function.name: cls.references(function.body) for function in unit.function_defs}
        instances = frozenset(
            function.name
            for function in unit.function_defs
            if not function.is_static and function.name in facts.instance_functions
        )
        roots = {
            function.name
            for function in unit.function_defs
            if function.name in {"main", "btrc_main"} or (not function.is_static and function.name not in instances)
        }
        for declaration in unit.global_decls:
            if not declaration.is_extern:
                roots.update(cls.references(declaration.init))
        for declaration in unit.objective_c_classes:
            roots.update(cls.references(declaration))
        for declaration in unit.preprocessor_decls:
            replacement = getattr(declaration, "replacement", None)
            if isinstance(replacement, str):
                roots.update(IROptimizer.identifier_tokens(replacement))
        return cls(edges, tuple(sorted(roots)), instances)


@dataclass(frozen=True)
class ModuleUnitRecord:
    """Everything later builds need from one group's finished unit.

    The emitted text is final. The remaining fields are the program facts the
    unit contributed or consulted, so a later build can decide whether reusing
    the text is still exact without lowering the group again.
    """

    group: str
    text: str
    kept: bool
    exports: tuple[str, ...]
    releases_cyclable: bool
    defines_entry: bool
    program_release: bool
    helpers: tuple[str, ...]
    # This unit's realtime roots, and for every function of it a realtime
    # proof has checked, the calls that proof left for the program to resolve.
    realtime_roots: tuple[str, ...]
    realtime_proofs: Mapping[str, tuple[str, ...]]
    # Every other group whose declaration bodies or source positions the unit
    # copied, with that group's source digest when it was lowered: a kernel's
    # WGSL, an inherited `__del__`, a `#line`, `__LINE__` or `__FILE__`
    # position. None of them is in the program interface.
    consulted_sources: Mapping[str, str] = field(default_factory=dict)
    graph: ModuleUnitGraph = field(default_factory=ModuleUnitGraph)
    kept_instances: frozenset[str] = frozenset()
    declaration_roots: tuple[str, ...] = ()
    declaration_digest: str = ""
    has_raise: bool = False
    effect_clauses: tuple[ErrorClause, ...] = ()
    effect_reads: Mapping[str, bool] = field(default_factory=dict)

    @staticmethod
    def _name(value: str) -> str:
        if not value or any(char in value for char in "\t\n\0"):
            raise ValueError("unrepresentable module record field")
        return value

    @staticmethod
    def _number(value: str) -> int:
        if not value.isascii() or not value.isdecimal() or (len(value) > 1 and value[0] == "0"):
            raise ValueError("malformed module record number")
        number = int(value)
        if number > 2147483647:
            raise ValueError("module record number overflow")
        return number

    def to_text(self) -> str:
        """Encode the shared metadata; generated C travels separately."""
        try:
            lines = [
                "btrc-module-unit-record\t7",
                "group\t" + self._name(self.group),
            ]
            flags = (self.kept, self.releases_cyclable, self.defines_entry, self.program_release, self.has_raise)
            lines.append("flags\t" + "\t".join("1" if flag else "0" for flag in flags))
            for name, values in (
                ("exports", self.exports),
                ("helpers", self.helpers),
                ("realtime-roots", self.realtime_roots),
                ("kept-instances", sorted(self.kept_instances)),
                ("graph-roots", self.graph.roots),
                ("graph-instances", sorted(self.graph.instances)),
            ):
                lines.append("\t".join((name, *(self._name(value) for value in values))))
            sections = (
                ("realtime-proofs", self.realtime_proofs),
                ("graph-edges", self.graph.edges),
                ("consulted-sources", self.consulted_sources),
            )
            rows = sorted({clause.row() for clause in self.effect_clauses})
            for row in rows:
                ErrorClause.from_row(row)
            lines.extend((f"@effect-clauses\t{len(rows)}", *rows))
            reads = {atom: "1" if value else "0" for atom, value in self.effect_reads.items()}
            if any(atom == "1" or not ErrorClause.valid_atom(atom) for atom in reads):
                return ""
            sections = (("effect-reads", reads), *sections)
            for section, entries in sections:
                lines.append(f"@{section}\t{len(entries)}")
                for name, value in sorted(entries.items()):
                    self._name(name)
                    if isinstance(value, str):
                        self._name(value)
                        row = name + "\t" + value
                    else:
                        values = sorted(value) if section == "realtime-proofs" else value
                        row = "\t".join((name, *(self._name(item) for item in values)))
                    lines.append(row)
            lines.append("\t".join(("declaration-roots", *(self._name(name) for name in self.declaration_roots))))
            lines.append("declaration-digest\t" + self.declaration_digest)
            return "\n".join(lines)
        except ValueError:
            # A valid compile with an unrepresentable path simply forgoes reuse.
            return ""

    @classmethod
    def from_text(cls, metadata: str, text: str, group: str) -> ModuleUnitRecord | None:
        """Decode the common record, rejecting ambiguous or incomplete facts."""
        try:
            if "\0" in metadata or "\0" in text:
                return None
            cls._name(group)
            lines = metadata.split("\n")
            if len(lines) < 9 or lines[0] != "btrc-module-unit-record\t7" or lines[1] != "group\t" + group:
                return None
            flags = lines[2].split("\t")
            if len(flags) != 6 or flags[0] != "flags" or any(flag not in ("0", "1") for flag in flags[1:]):
                return None
            lists = []
            for line, name in zip(
                lines[3:9],
                ("exports", "helpers", "realtime-roots", "kept-instances", "graph-roots", "graph-instances"),
                strict=True,
            ):
                label, *values = line.split("\t")
                if label != name:
                    return None
                lists.append(tuple(cls._name(value) for value in values))
            cursor = 9
            sections = []
            label, count_text = lines[cursor].split("\t")
            count = cls._number(count_text)
            cursor += 1
            if label != "@effect-clauses" or count > len(lines) - cursor:
                return None
            rows = lines[cursor : cursor + count]
            if rows != sorted(set(rows)):
                return None
            clauses = tuple(map(ErrorClause.from_row, rows))
            cursor += count
            effect_sections = ("effect-reads",)
            for name in (*effect_sections, "realtime-proofs", "graph-edges", "consulted-sources"):
                label, count = lines[cursor].split("\t")
                count = cls._number(count)
                cursor += 1
                if label != "@" + name or count > len(lines) - cursor:
                    return None
                entries = {}
                for line in lines[cursor : cursor + count]:
                    key, *values = line.split("\t")
                    cls._name(key)
                    if key in entries:
                        return None
                    if name == "effect-reads":
                        if key == "1" or not ErrorClause.valid_atom(key) or values not in (["0"], ["1"]):
                            return None
                        entries[key] = values == ["1"]
                        continue
                    if name == "consulted-sources":
                        if len(values) != 1:
                            return None
                        value = cls._name(values[0])
                        entries[key] = value
                    else:
                        entries[key] = tuple(cls._name(value) for value in values)
                sections.append(entries)
                cursor += count
            if cursor + 2 != len(lines):
                return None
            label, *declaration_roots = lines[cursor].split("\t")
            digest_label, declaration_digest = lines[cursor + 1].split("\t")
            if label != "declaration-roots" or digest_label != "declaration-digest":
                return None
            declaration_roots = tuple(cls._name(name) for name in declaration_roots)
            if len(set(declaration_roots)) != len(declaration_roots):
                return None
            if declaration_digest and (
                len(declaration_digest) != 64 or any(c not in "0123456789abcdef" for c in declaration_digest)
            ):
                return None
            exports, helpers, roots, kept, graph_roots, instances = lists
            reads, proofs, edges, sources = sections
            instance_set, kept_set = frozenset(instances), frozenset(kept)
            if (
                len(instance_set) != len(instances)
                or len(kept_set) != len(kept)
                or not instance_set <= edges.keys()
                or not kept_set <= instance_set
            ):
                return None
            return cls(
                group=group,
                text=text,
                kept=flags[1] == "1",
                exports=exports,
                releases_cyclable=flags[2] == "1",
                defines_entry=flags[3] == "1",
                program_release=flags[4] == "1",
                has_raise=flags[5] == "1",
                effect_clauses=clauses,
                effect_reads=reads,
                helpers=helpers,
                realtime_roots=roots,
                realtime_proofs=proofs,
                consulted_sources=sources,
                graph=ModuleUnitGraph(edges, graph_roots, instance_set),
                kept_instances=kept_set,
                declaration_roots=declaration_roots,
                declaration_digest=declaration_digest,
            )
        except ValueError, IndexError, RecursionError:
            return None


@dataclass(frozen=True)
class ModuleUnitBuild:
    """The finished units of one module-unit compile and how they were made."""

    program: IRModule | None
    primary: str
    units: tuple[str, ...]
    unit_names: tuple[str, ...]
    lowered: tuple[str, ...]
    reused: tuple[str, ...]
    # Under profiling, each forked worker's timing report, in worker order;
    # empty when the owner was the only worker.
    worker_profiles: tuple[str, ...] = ()


@dataclass
class StdlibArchivePartition:
    """Partition state for module-unit compilations linked against a prebuilt stdlib archive."""

    header_name: str
    digest: str
    types: frozenset[str]
    functions: frozenset[str]
    function_declarations: frozenset[str]
    globals: frozenset[str]
    archive_helpers: frozenset[str]
    macros: frozenset[tuple[str, tuple[str, ...] | None, str]]
    effect_clauses: tuple[ErrorClause, ...]

    @classmethod
    def from_manifest(cls, manifest: dict, header_name: str) -> StdlibArchivePartition:
        if manifest.get("error_return") is not True:
            raise CodegenError("precompiled archive uses a different exception ABI; rebuild it for this compilation")
        macros = frozenset(
            (
                record["name"],
                None if record.get("params") is None else tuple(record["params"]),
                record["replacement"],
            )
            for record in manifest.get("macros", ())
        )
        clauses = tuple(ErrorClause.from_row(row) for row in manifest.get("effect_clauses", ()))
        digest = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode("utf-8")).hexdigest()
        return cls(
            header_name=header_name,
            digest=digest,
            types=frozenset(manifest.get("types", ())),
            functions=frozenset(manifest.get("functions", ())),
            function_declarations=frozenset(manifest.get("function_declarations", ())),
            globals=frozenset(manifest.get("global_decl_names", ())),
            archive_helpers=frozenset(manifest.get("helpers", ())) | frozenset(manifest.get("shared_helpers", ())),
            macros=macros,
            effect_clauses=clauses,
        )

    def owns_function(self, name: str) -> bool:
        return name in self.functions

    @staticmethod
    def _macro_key(declaration: IRMacroDef) -> tuple[str, tuple[str, ...] | None, str]:
        return (
            declaration.name,
            None if declaration.params is None else tuple(declaration.params),
            declaration.replacement,
        )

    @staticmethod
    def prune_unused_static_globals(module: IRModule, globals_list: list) -> list:
        referenced: set[str] = set()
        for definition in module.function_defs:
            referenced.update(ModuleUnitGraph.references(definition.body))
        for declaration in module.objective_c_classes:
            referenced.update(ModuleUnitGraph.references(declaration))
        for helper in module.helper_decls:
            referenced.update(IROptimizer.identifier_tokens(helper.c_source))
        for declaration in module.preprocessor_decls:
            replacement = getattr(declaration, "replacement", None)
            if isinstance(replacement, str):
                referenced.update(IROptimizer.identifier_tokens(replacement))
        static_by_name: dict[str, list] = {}
        for entry in globals_list:
            if entry.is_static and not entry.is_extern:
                static_by_name.setdefault(entry.name, []).append(entry)
            else:
                referenced.update(ModuleUnitGraph.references(entry.init))
                referenced.update(ModuleUnitGraph.references(entry.array_size))
        if not static_by_name:
            return globals_list
        pending = list(referenced)
        expanded: set[str] = set()
        while pending:
            name = pending.pop()
            if name in expanded or name not in static_by_name:
                continue
            expanded.add(name)
            for entry in static_by_name[name]:
                for next_name in (
                    *ModuleUnitGraph.references(entry.init),
                    *ModuleUnitGraph.references(entry.array_size),
                ):
                    if next_name not in referenced:
                        referenced.add(next_name)
                        pending.append(next_name)
        return [entry for entry in globals_list if not entry.is_static or entry.is_extern or entry.name in referenced]

    def partition(self, module: IRModule, *, include_index: int | None = None) -> int:
        for ref, entry in module.archive_entry_refs or ():
            if entry in self.functions:
                ref.name = entry
        module.enum_defs = [
            entry
            for entry in module.enum_defs
            if (entry.name not in self.types)
            and not (entry.name is None and entry.values and all(value.name in self.types for value in entry.values))
        ]
        module.typedef_defs = [entry for entry in module.typedef_defs if entry.name not in self.types]
        module.tagged_union_defs = [entry for entry in module.tagged_union_defs if entry.name not in self.types]
        module.struct_defs = [entry for entry in module.struct_defs if entry.name not in self.types]
        original_function_count = len(module.function_defs)
        module.function_defs = [entry for entry in module.function_defs if entry.name not in self.functions]
        module.struct_forwards = [entry for entry in module.struct_forwards if entry.name not in self.types]
        module.function_pointer_typedefs = [
            entry for entry in module.function_pointer_typedefs if entry.name not in self.types
        ]
        drop_named = self.types | self.functions
        module.function_decls = [
            entry
            for entry in module.function_decls
            if entry.name not in drop_named and entry.name not in self.function_declarations
        ]
        global_decls = [entry for entry in module.global_decls if entry.name not in self.globals]
        if len(module.function_defs) < original_function_count and global_decls:
            global_decls = self.prune_unused_static_globals(module, global_decls)
        module.global_decls = global_decls
        module.helper_decls = [helper for helper in module.helper_decls if helper.name not in self.archive_helpers]
        kept = [
            declaration
            for declaration in module.preprocessor_decls
            if not (
                isinstance(declaration, IRInclude)
                and not declaration.is_system
                and declaration.header == self.header_name
            )
            and not (isinstance(declaration, IRMacroDef) and self._macro_key(declaration) in self.macros)
        ]
        archive_include = IRInclude(header=self.header_name, is_system=False)
        if include_index is not None:
            insert_at = min(include_index, len(kept))
        else:
            insert_at = next(
                (idx for idx, decl in enumerate(kept) if isinstance(decl, IRInclude)),
                len(kept),
            )
        kept.insert(insert_at, archive_include)
        module.preprocessor_decls = kept
        return insert_at + 1


@dataclass
class _GroupState:
    """One group during a module-unit compile. A stale group's unit lives in
    the worker that lowered it; the owner keeps what the worker reported."""

    name: str
    key: str
    base_group: str = ""
    shard_index: int = 0
    shard_count: int = 1
    lines: int = 0
    record: ModuleUnitRecord | None = None
    effect_clauses: tuple[ErrorClause, ...] = ()
    has_raise: bool = False
    mentions: frozenset[str] = frozenset()
    stale: bool = False
    worker: int = -1
    exports: tuple[str, ...] = ()
    releases_cyclable: bool = False
    realtime_roots: tuple[str, ...] = ()
    realtime_safe: frozenset[str] = frozenset()
    realtime_reached: frozenset[str] = frozenset()
    realtime_proofs: dict[str, list[str]] = field(default_factory=dict)
    graph: ModuleUnitGraph = field(default_factory=ModuleUnitGraph)
    kept_instances: frozenset[str] = frozenset()


@dataclass(frozen=True)
class WorkerUsage:
    """What one worker process used over its whole life, as its reaper saw it:
    CPU time in microseconds and peak resident memory in KiB, whatever unit
    the host reports it in."""

    user_micros: int
    system_micros: int
    max_resident_kibibytes: int

    @classmethod
    def of(cls, used) -> WorkerUsage:
        """A reaped child's usage. macOS reports peak resident memory in
        bytes, linux in KiB."""
        resident = used.ru_maxrss // 1024 if sys.platform == "darwin" else used.ru_maxrss
        return cls(int(used.ru_utime * 1_000_000), int(used.ru_stime * 1_000_000), resident)


class InlineModuleUnitWorkers:
    """The owner as the only worker: each request is answered as it is sent.

    It runs the same schedule as forked workers where none can be started.
    """

    def __init__(self, handler: Callable[[dict], dict]) -> None:
        self._handler = handler
        self._answers: list[dict] = []

    @property
    def size(self) -> int:
        return 1

    def send(self, worker: int, request: dict) -> None:
        self._answers.append(self._handler(request))

    def await_reply(self) -> tuple[int, dict]:
        return 0, self._answers.pop(0)

    def close(self) -> None:
        self._answers.clear()

    def terminate(self) -> None:
        self._answers.clear()


class ForkedModuleUnitWorkers:
    """Worker processes forked from the owner once analysis is complete.

    Each worker starts with the owner's analyzed program and shared
    declarations, copy-on-write, and keeps the units it lowers. Requests go
    only to idle workers and every reply is read whole, so the pipes cannot
    block either side. An exception a request raises in a worker, such as a
    lowering diagnostic, is raised again in the owner; a worker that exits
    fails the compile after every worker has been terminated and reaped.
    """

    def __init__(self, workers: list[tuple[int, Connection]]) -> None:
        self._workers = workers
        self._busy = [False] * len(workers)
        # Each reaped worker's own usage, by worker index, where wait4 reports it.
        self._usage: dict[int, WorkerUsage] = {}

    @staticmethod
    def suggested_count() -> int:
        """One worker per online CPU, at most four, as btrcc's pools suggest:
        past four, measured compiles gained little and each worker adds its
        own memory."""
        try:
            online = os.sysconf("SC_NPROCESSORS_ONLN")
        except AttributeError, ValueError, OSError:
            online = os.cpu_count() or 1
        return max(1, min(online, 4))

    @staticmethod
    def other_threads_running() -> bool:
        """Whether a thread besides the caller runs in this process: one
        /proc/self/task entry per thread where the host has it, else the
        threads the interpreter started."""
        try:
            return len(os.listdir("/proc/self/task")) > 1
        except OSError:
            return threading.active_count() > 1

    @classmethod
    def start(cls, count: int, handler: Callable[[dict], dict]) -> ForkedModuleUnitWorkers | None:
        """Fork `count` workers running `handler`, or None where none can start.

        Forking is safe only from a single-threaded owner: a lock another
        thread held at the fork would stay held forever in the worker.
        """
        if count < 2 or not hasattr(os, "fork") or cls.other_threads_running():
            return None
        # Collection would otherwise touch, and so copy, every shared page.
        gc.freeze()
        sys.stdout.flush()
        sys.stderr.flush()
        workers: list[tuple[int, Connection]] = []
        for _ in range(count):
            owner, worker = Pipe()
            try:
                pid = os.fork()
            except OSError:
                owner.close()
                worker.close()
                cls(workers).terminate()
                return None
            if pid == 0:
                owner.close()
                # Earlier workers' owner ends: holding them open would keep
                # those workers from ever seeing their end of input.
                for _pid, earlier in workers:
                    earlier.close()
                cls._serve(worker, handler)
            worker.close()
            workers.append((pid, owner))
        return cls(workers)

    @staticmethod
    def _serve(connection: Connection, handler: Callable[[dict], dict]) -> NoReturn:
        status = 0
        try:
            while True:
                try:
                    request = connection.recv()
                except EOFError:
                    break
                try:
                    reply = ("reply", handler(request))
                except Exception as error:  # relayed to the owner, which raises it
                    reply = ("raised", error)
                try:
                    connection.send(reply)
                except pickle.PicklingError, TypeError, AttributeError:
                    connection.send(("raised", CodegenError(str(reply[1]))))
        except BrokenPipeError, ConnectionResetError, KeyboardInterrupt:
            # The owner is gone or the compile was interrupted: nothing to report.
            status = 130
        except BaseException:  # a worker never returns into the owner's code
            traceback.print_exc()
            status = 70
        finally:
            sys.stdout.flush()
            sys.stderr.flush()
            os._exit(status)

    @property
    def size(self) -> int:
        return len(self._workers)

    def send(self, worker: int, request: dict) -> None:
        self._busy[worker] = True
        try:
            self._workers[worker][1].send(request)
        except OSError as error:
            self.terminate()
            raise CodegenError(f"module-unit worker failed: {error}") from error

    def await_reply(self) -> tuple[int, dict]:
        busy = {self._workers[index][1]: index for index, active in enumerate(self._busy) if active}
        ready = wait(list(busy))
        index = busy[ready[0]]
        try:
            kind, payload = self._workers[index][1].recv()
        except EOFError, OSError:
            reason = self._exit_reason(index)
            self.terminate()
            raise CodegenError(f"module-unit worker failed: {reason}") from None
        self._busy[index] = False
        if kind == "raised":
            self.terminate()
            raise payload
        return index, payload

    def _reap(self, index: int) -> int:
        """Wait for worker `index` to exit and return its wait status.

        wait4 also reports what that worker alone used; where the host has no
        wait4 the worker is reaped without it.
        """
        pid = self._workers[index][0]
        if not hasattr(os, "wait4"):
            return os.waitpid(pid, 0)[1]
        _pid, status, used = os.wait4(pid, 0)
        self._usage[index] = WorkerUsage.of(used)
        return status

    def usage(self, worker: int) -> WorkerUsage | None:
        """What `worker` used, once close or terminate has reaped it."""
        return self._usage.get(worker)

    def _exit_reason(self, index: int) -> str:
        try:
            status = self._reap(index)
        except ChildProcessError:
            return "worker exited"
        self._workers[index] = (-1, self._workers[index][1])
        if os.WIFSIGNALED(status):
            return f"worker killed by signal {os.WTERMSIG(status)}"
        return f"worker exited with status {os.waitstatus_to_exitcode(status)}"

    def close(self) -> None:
        """Let every worker finish and reap it; an abnormal exit fails the compile."""
        failures = []
        for _pid, connection in self._workers:
            connection.close()
        for index, (pid, _connection) in enumerate(self._workers):
            if pid < 0:
                continue
            status = self._reap(index)
            if status != 0:
                failures.append(os.waitstatus_to_exitcode(status))
        self._workers = []
        if failures:
            raise CodegenError(f"module-unit worker failed: exit status {failures[0]}")

    def terminate(self) -> None:
        """Kill every worker and reap it."""
        for pid, _connection in self._workers:
            if pid > 0:
                with contextlib.suppress(ProcessLookupError):
                    os.kill(pid, signal.SIGKILL)
        for index, (pid, connection) in enumerate(self._workers):
            connection.close()
            if pid > 0:
                with contextlib.suppress(ChildProcessError):
                    self._reap(index)
        self._workers = []


class ForkedFunctionMap:
    """Run a read-only per-function analysis on forked worker processes.

    The workers are forked from the owner as the program stands, copy-on-write,
    as the module-unit workers are. Worker ``k`` of ``n`` answers functions
    ``k, k + n, k + 2n, ...`` and sends the answers back; they are returned in
    function order, so the result is the same for every worker count. A
    worker stops at its first function that raises, and the owner raises the
    error of the first such function in function order, as one process would.
    With fewer than two workers' worth of functions, or where no worker can
    be forked, the analysis runs in this process.
    """

    # Below this many functions per worker, a fork costs more than it saves.
    MINIMUM_FUNCTIONS_PER_WORKER = 64

    def __init__(self, jobs: int) -> None:
        self.jobs = jobs

    def __call__(self, functions: Sequence[object], analyze: Callable[[object], object]) -> list[object]:
        count = min(self.jobs, len(functions) // self.MINIMUM_FUNCTIONS_PER_WORKER)
        workers = (
            ForkedModuleUnitWorkers.start(count, lambda request: self._answer(functions, analyze, request["indices"]))
            if count > 1
            else None
        )
        if workers is None:
            return [analyze(function) for function in functions]
        answers: list[object] = [None] * len(functions)
        failures: dict[int, Exception] = {}
        try:
            for worker in range(count):
                workers.send(worker, {"indices": range(worker, len(functions), count)})
            for _ in range(count):
                worker, reply = workers.await_reply()
                for index, answer in zip(range(worker, len(functions), count), reply["answers"], strict=False):
                    answers[index] = answer
                if reply["failed"] is not None:
                    failures[reply["failed"]] = reply["error"]
            workers.close()
        except BaseException:
            workers.terminate()
            raise
        if failures:
            raise failures[min(failures)]
        return answers

    @staticmethod
    def _answer(functions: Sequence[object], analyze: Callable[[object], object], indices: range) -> dict:
        """A worker's answers for ``indices``, up to the first that raises."""
        answers: list[object] = []
        for index in indices:
            try:
                answers.append(analyze(functions[index]))
            except Exception as error:  # raised by the owner, in function order
                return {"answers": answers, "failed": index, "error": error}
        return {"answers": answers, "failed": None, "error": None}


class ProgramInterface:
    """Digest the declaration-level facts every group's lowering may read.

    Callable bodies are elided unless they belong to a generic template, whose
    instances other groups lower. What lowering reads from a foreign body is
    kept instead: whether it exists and which parameters its leading
    statements consume. Source positions are not part of the interface.
    """

    HEADER = "btrc-module-interface-v1\n"

    def header(self, declarations: Iterable[object]) -> str:
        renderer = AstCanonicalRenderer.interface_renderer(self.callable_body)
        return self.HEADER + "".join(
            ModuleUnitCompiler._fact_row([renderer.render(declaration)]) for declaration in declarations
        )

    @classmethod
    def header_digest(cls, header: str) -> str | None:
        if not header.startswith(cls.HEADER) or "\0" in header:
            return None
        content = header[len(cls.HEADER) :].encode("utf-8")
        offset = 0
        digest = hashlib.sha256()
        try:
            while offset < len(content):
                colon = content.index(b":", offset)
                raw = content[offset:colon]
                if not raw or raw.startswith(b"0") or not raw.isdigit():
                    return None
                size = int(raw)
                offset = colon + 1
                if size > len(content) - offset:
                    return None
                declaration = content[offset : offset + size]
                declaration.decode("utf-8")
                digest.update(hashlib.sha256(declaration).hexdigest().encode("ascii"))
                offset += size
        except ValueError, UnicodeError:
            return None
        return digest.hexdigest()

    def digest(self, declarations: Iterable[object]) -> str:
        digest = self.header_digest(self.header(declarations))
        assert digest is not None
        return digest

    def group_header(self, group: str) -> str:
        return self.group_headers.get("group:" + group, self.HEADER)

    @staticmethod
    def callable_body(node: object) -> str:
        consumed = (
            sorted(OwnershipAnalyzer.owned_transfer_param_indices(node))
            if isinstance(node, (FunctionDecl, MethodDecl))
            else []
        )
        return "defined consumed=" + ",".join(str(index) for index in consumed)

    @staticmethod
    def context(options: CompilerOptions, target: str) -> str:
        flags = [
            "true" if value else "false"
            for value in (options.strict_imports, options.include_stdlib, options.stdlib_strict)
        ]
        return f"validation-record-v14;target={target};strict={flags[0]};stdlib={flags[1]};stdlib-strict={flags[2]}"

    @staticmethod
    def cache_key(context: str, group: str, source: str) -> str:
        digest = hashlib.sha256(b"validation-interface-v3\n")
        for value in (context, group, source):
            ModuleUnitCompiler._append_key_field(digest, value)
        return digest.hexdigest()

    @staticmethod
    def native_group_key(context: str, owner: str, inputs: str, shape: str) -> str:
        """The record key of one owner group's native interface digest."""
        digest = hashlib.sha256(b"validation-native-group-v1\n")
        for value in (context, owner, inputs, shape):
            ModuleUnitCompiler._append_key_field(digest, value)
        return digest.hexdigest()

    @staticmethod
    def compose_natives(by_group: Mapping[str, str], unowned: str) -> str:
        """Combine the native digests of the owner groups in scope with the unowned ones."""
        digest = hashlib.sha256(b"btrc-scoped-natives-v1\n")
        for name, value in [*sorted(by_group.items()), ("<unowned>", unowned)]:
            ModuleUnitCompiler._append_key_field(digest, name)
            ModuleUnitCompiler._append_key_field(digest, value)
        return digest.hexdigest()

    @staticmethod
    def native_owner(declaration: object, groups: CompilationGroups) -> str:
        """The group of the module whose binding imported a native declaration, or ""."""
        source_file = getattr(declaration, "source_file", None)
        # A native stamp is its binding module's path; as a plain string it
        # resolves to that module's group rather than the program unit.
        module = str(source_file) if isinstance(source_file, str) else ""
        return groups.group_of(module) if module else CompilationGroups.PROGRAM

    @staticmethod
    def compose(groups: Mapping[str, str], natives: str, others: str) -> str:
        digest = hashlib.sha256(b"btrc-program-interface-v1\n")
        for name, value in [*sorted(groups.items()), ("<native>", natives), ("<other>", others)]:
            ModuleUnitCompiler._append_key_field(digest, name)
            ModuleUnitCompiler._append_key_field(digest, value)
        return digest.hexdigest()

    @staticmethod
    def _cached_digest(payload: tuple[str, str] | None, kind: str) -> str | None:
        if payload is None or payload[0] != kind:
            return None
        digest = payload[1]
        return digest if len(digest) == 64 and all(c in "0123456789abcdef" for c in digest) else None

    def capture(
        self,
        declarations: Iterable[object],
        source: ResolvedSource,
        options: CompilerOptions,
        *,
        inline_stdlib_declarations: Iterable[object] = (),
        store: ModuleUnitStore | None = None,
        input_path: str | None = None,
    ) -> str:
        """Snapshot pre-analysis interfaces, reusing only source-matched groups."""
        store = store if options.use_cache and store is not None else DisabledModuleUnitStore()
        groups = source.graph.compilation_groups(source.root_source_path)
        group_sources, _ = ModuleUnitCompiler._group_sources(source, groups)
        sources = {"group:" + group: digest for group, digest in group_sources.items() if group}
        if source.stdlib_source:
            sources["<stdlib>"] = hashlib.sha256(
                (source.stdlib_source + source.qualified_names).encode("utf-8")
            ).hexdigest()
        context = self.context(options, source.native_plan.target.label)
        keys = {group: self.cache_key(context, group, digest) for group, digest in sources.items()}
        cached = {}
        headers = {}
        for group, key in keys.items():
            payload = store.load_module_unit(key, input_path)
            if payload is not None and payload[0] == "validation-interface-v3":
                digest = self.header_digest(payload[1])
                if digest is not None:
                    cached[group] = digest
                    headers[group] = payload[1]
        # Natives are digested per owner group, so a group's scope reads only
        # the natives its imports bind. An owner's digest is a record keyed by
        # the program's native resolution and the owner's declaration shapes;
        # natives no group owns are digested on every build.
        owners = {id(declaration): self.native_owner(declaration, groups) for declaration in source.native_declarations}
        shapes: dict[str, list[str]] = {}
        for declaration in declarations:
            owner = owners.get(id(declaration))
            if owner:
                shapes.setdefault(owner, []).append(
                    f"{type(declaration).__name__}:{getattr(declaration, 'name', '')}\n"
                )
        native_keys = (
            {
                owner: self.native_group_key(
                    context,
                    owner,
                    source.native_cache_identity,
                    hashlib.sha256("".join(rows).encode("utf-8", errors="surrogatepass")).hexdigest(),
                )
                for owner, rows in shapes.items()
            }
            if source.native_cache_identity
            else {}
        )
        group_natives: dict[str, str] = {}
        for owner, key in native_keys.items():
            found = self._cached_digest(store.load_module_unit(key, input_path), "validation-native-group-v1")
            if found is not None:
                group_natives[owner] = found
        inline_ids = {id(declaration) for declaration in inline_stdlib_declarations}
        buckets: dict[str, list[object]] = {}
        owned_natives: dict[str, list[object]] = {}
        unowned_natives = []
        others = []
        for declaration in declarations:
            owner = owners.get(id(declaration))
            if owner is not None:
                if not owner:
                    unowned_natives.append(declaration)
                elif owner not in group_natives:
                    owned_natives.setdefault(owner, []).append(declaration)
                continue
            group = groups.group_of(getattr(declaration, "source_file", None))
            group = "<stdlib>" if id(declaration) in inline_ids else "group:" + group if group else ""
            if group not in sources:
                others.append(declaration)
            elif group not in cached:
                buckets.setdefault(group, []).append(declaration)
        for group, items in buckets.items():
            header = self.header(items)
            digest = self.header_digest(header)
            assert digest is not None
            cached[group] = digest
            headers[group] = header
            store.store_module_unit(keys[group], "validation-interface-v3", header, input_path)
        for owner, items in owned_natives.items():
            group_natives[owner] = self.digest(items)
            if owner in native_keys:
                store.store_module_unit(
                    native_keys[owner], "validation-native-group-v1", group_natives[owner], input_path
                )
        self.group_digests = cached
        self.group_headers = headers
        self.group_natives = group_natives
        self.unowned_natives_digest = self.digest(unowned_natives)
        self.others_digest = self.digest(others)
        return self.compose(
            cached, self.compose_natives(group_natives, self.unowned_natives_digest), self.others_digest
        )

    def dependencies(self, source: ResolvedSource, groups: CompilationGroups) -> dict[str, frozenset[str]]:
        """Each group's transitive imports; include cycles already form one group."""
        outgoing = {name: set() for name in groups.names()}
        for path, edge in source.graph.iter_edges():
            owner, target = groups.group_of(path), groups.group_of(edge.target)
            if owner in outgoing and target in outgoing:
                outgoing[owner].add(target)
        result = {}
        for name in groups.names():
            reached, pending = {name}, [name]
            while pending:
                for target in outgoing[pending.pop()] - reached:
                    reached.add(target)
                    pending.append(target)
            result[name] = frozenset(reached)
        return result

    def scoped_digest(self, dependencies: frozenset[str]) -> str:
        selected = {
            name: digest
            for name, digest in self.group_digests.items()
            if not name.startswith("group:") or name[6:] in dependencies
        }
        natives = {owner: digest for owner, digest in self.group_natives.items() if owner in dependencies}
        return self.compose(selected, self.compose_natives(natives, self.unowned_natives_digest), self.others_digest)


class SharedDeclarations:
    """The program's declaration-level IR, drawn from by every module unit.

    One declarations-only lowering session produces every type, prototype and
    extern global of the program. A unit lowers only what its group owns and
    then takes, by name closure, exactly the shared declarations its own IR
    references. Every unit lowers the program's whole directive list itself,
    in source order.
    """

    _FIELDS = (
        "struct_forwards",
        "enum_defs",
        "function_pointer_typedefs",
        "typedef_defs",
        "tagged_union_defs",
        "struct_defs",
        "function_decls",
        "global_decls",
    )

    def __init__(self, module: IRModule) -> None:
        self._runtime_catalog = RuntimeHelperCatalog()
        # This declaration inventory spans every group. Its derived runtime
        # headers do not belong to each unit: the optimizer rematerializes them
        # from that unit's surviving declarations and bodies after the merge.
        generated = {id(declaration) for declaration in module.take_generated_runtime_preprocessor()}
        self._preprocessor = [
            declaration for declaration in module.preprocessor_decls if id(declaration) not in generated
        ]
        self._native_header_names: dict[str, set[str]] = {}
        self._entries: list[tuple[str, object]] = []
        for field_name in self._FIELDS:
            for declaration in getattr(module, field_name):
                if field_name == "global_decls" and not declaration.is_extern:
                    continue
                self._entries.append((field_name, declaration))
        self._providers: dict[str, list[int]] = {}
        self._references: list[frozenset[str]] = []
        self._entry_digests: dict[int, str] = {}
        for index, (field_name, declaration) in enumerate(self._entries):
            for name in self._provided(field_name, declaration):
                self._providers.setdefault(name, []).append(index)
            self._references.append(frozenset(self._referenced(declaration)))

    @staticmethod
    def _provided(field_name: str, declaration) -> set[str]:
        names = {declaration.name} if getattr(declaration, "name", None) else set()
        if field_name == "enum_defs":
            names.update(value.name for value in declaration.values)
        elif field_name == "tagged_union_defs":
            names.update(
                f"{declaration.name}_{variant.name}_Data" for variant in declaration.variants if variant.fields
            )
        return names

    @staticmethod
    def _referenced(root: object) -> set[str]:
        names: set[str] = set()
        for node in IRNode.walk_value(root):
            if isinstance(node, CType):
                names.update(IROptimizer.identifier_tokens(node.text))
            elif isinstance(node, IRVar):
                names.add(node.name)
            elif isinstance(node, IRCall) and isinstance(node.callee, str):
                names.add(node.callee)
            elif isinstance(node, IRFunctionRef):
                names.add(node.name)
        return names

    def configure_native_headers(self, declarations: Iterable[object]) -> None:
        """Record the C names each native binding header declares.

        Every unit otherwise includes every binding header of the program, and
        the SDK headers behind them dominate each unit's preprocessing.
        """
        for declaration in declarations:
            source = getattr(declaration, "source_file", None)
            # A Java class's adapters call JNI through Library.Java's JNI.h.
            if not isinstance(source, NativeHeaderSource) or source.language not in ("c", "java"):
                continue
            names = self._native_header_names.setdefault(source.header, set())
            for attribute in ("name", "alias"):
                value = getattr(declaration, attribute, None)
                if isinstance(value, str) and value:
                    names.add(value)
            names.update(value.name for value in getattr(declaration, "values", None) or () if value.name)
            names.update(set(IROptimizer.identifier_tokens(source.type_spelling or "")) - _C_TYPE_WORDS)

    def _native_include(self, declaration: object) -> bool:
        return (
            isinstance(declaration, IRInclude)
            and not declaration.is_system
            and declaration.header in self._native_header_names
        )

    def trim_native_includes(self, unit: IRModule) -> None:
        """Keep a binding include only when the unit's C names what it declares.

        The unit is emitted once without any binding include; that draft is the
        complete inventory of identifiers the C compiler will see. A header whose
        declared names are unknown stays.
        """
        everything = list(unit.preprocessor_decls)
        others = [declaration for declaration in everything if not self._native_include(declaration)]
        if len(others) == len(everything):
            return
        unit.preprocessor_decls = others
        used = set(IROptimizer.identifier_tokens(CEmitter().emit_module_unit(unit)))
        unit.preprocessor_decls = [
            declaration
            for declaration in everything
            if not self._native_include(declaration)
            or not self._native_header_names[declaration.header]
            or self._native_header_names[declaration.header] & used
        ]

    def runtime_module(self, unit: IRModule) -> IRModule:
        """The runtime unit's module: `unit`'s helpers under its prologue,
        without the native binding headers no helper reads."""
        return IRModule(
            preprocessor_decls=[
                declaration for declaration in unit.preprocessor_decls if not self._native_include(declaration)
            ],
            freestanding=unit.freestanding,
            needs_runtime=unit.needs_runtime,
            helper_decls=list(unit.helper_decls),
        )

    def dependency_digest(self, roots: Iterable[str]) -> str:
        """Check referenced declarations, their relative order, and global directives."""
        included: set[int] = set()
        pending = list(roots)
        seen = set(pending)
        while pending:
            for index in self._providers.get(pending.pop(), ()):
                if index in included:
                    continue
                included.add(index)
                for reference in self._references[index] - seen:
                    seen.add(reference)
                    pending.append(reference)
        # The directives in order, less the binding includes that declare
        # nothing the closure names, then each declaration's own C in entry
        # order: an entry's digest is computed once per compile.
        parts = ["btrc-dep-digest-v2\n"]
        for declaration in self._preprocessor:
            if self._native_include(declaration):
                names = self._native_header_names[declaration.header]
                if names and not names & seen:
                    continue
            parts.append(self._preprocessor_key(declaration))
        parts.append("\n")
        parts.extend(self._entry_digest(index) for index in sorted(included))
        return hashlib.sha256("".join(parts).encode("utf-8", errors="surrogatepass")).hexdigest()

    @staticmethod
    def _preprocessor_key(declaration: IRInclude | IRMacroDef | IRMacroUndef) -> str:
        """A directive's kind, system flag, header, name and replacement as key fields."""
        if isinstance(declaration, IRInclude):
            fields = ("1", "1" if declaration.is_system else "0", declaration.header, "", "")
        elif isinstance(declaration, IRMacroDef):
            fields = ("2", "1", "", declaration.name, declaration.replacement)
        else:
            fields = ("3", "1", "", declaration.name, "")
        return ModuleUnitCompiler._fact_row(fields)

    def _entry_digest(self, index: int) -> str:
        digest = self._entry_digests.get(index)
        if digest is None:
            field_name, declaration = self._entries[index]
            unit = IRModule()
            getattr(unit, field_name).append(declaration)
            IROptimizer.refresh_type_declarations(unit, canonical=True)
            digest = hashlib.sha256(CEmitter().emit_module_unit(unit).encode("utf-8")).hexdigest()
            self._entry_digests[index] = digest
        return digest

    def merge_into(self, unit: IRModule) -> tuple[str, ...]:
        """Add the shared declarations `unit` needs that it does not provide."""
        provided: dict[str, set[str]] = {}
        roots: set[str] = set()
        for field_name in self._FIELDS:
            names = provided.setdefault(field_name, set())
            for declaration in getattr(unit, field_name):
                names.update(self._provided(field_name, declaration))
                roots.update(self._referenced(declaration))
        for struct_def in unit.struct_defs:
            if struct_def.name:
                roots.add(struct_def.name)
        for check in unit.static_asserts:
            if check.record_name:
                roots.add(check.record_name)
        for root in (*unit.function_defs, *unit.objective_c_classes):
            roots.update(self._referenced(root))
        for helper in unit.helper_decls:
            # Catalog assets cannot reference application declarations merely
            # by sharing a local name. Custom helper source remains opaque.
            if self._runtime_catalog.contains(helper.name):
                definition = self._runtime_catalog.definition(helper.name)
                if helper.c_source == definition.c_source:
                    continue
            roots.update(IROptimizer.identifier_tokens(helper.c_source))
        for declaration in (*self._preprocessor, *unit.preprocessor_decls):
            replacement = getattr(declaration, "replacement", None)
            if isinstance(replacement, str):
                roots.update(IROptimizer.identifier_tokens(replacement))
        included: set[int] = set()
        pending = list(roots)
        seen = set(pending)
        while pending:
            name = pending.pop()
            for index in self._providers.get(name, ()):
                if index in included:
                    continue
                field_name, declaration = self._entries[index]
                own = provided[field_name]
                if own and self._provided(field_name, declaration) <= own:
                    # The unit already declares this itself.
                    continue
                included.add(index)
                for reference in self._references[index]:
                    if reference not in seen:
                        seen.add(reference)
                        pending.append(reference)
        for index in sorted(included):
            field_name, declaration = self._entries[index]
            getattr(unit, field_name).append(copy.copy(declaration))
        # The unit already lowered the program's whole directive list in source
        # order. A runtime header the shared declarations need is added once;
        # only identical includes are deduplicated, and macros never are.
        unit.preprocessor_decls.extend(
            declaration
            for declaration in self._preprocessor
            if isinstance(declaration, IRInclude) and declaration not in unit.preprocessor_decls
        )
        # Include owned names too: a body may change a shared shape that this
        # group also declares. Unknown names remain roots to detect new providers.
        return tuple(sorted(roots | set().union(*provided.values())))


class ModuleUnitCompiler:
    """Lower, optimize and emit one C unit per group, reusing unchanged units.

    Every stale group is lowered in its own session against the whole analyzed
    program, so a unit's text depends only on its group's inputs. Program facts
    that whole-program lowering reads from every body are combined across
    units. Error clauses from every unit contribute to a program-wide solve.
    Reused units are lowered again if a consulted atom or thunk owner changes.
    """

    def __init__(
        self,
        lower: Callable[..., IRModule],
        finalize: Callable[[IRModule], None],
        runtime_catalog: RuntimeHelperCatalog,
        freestanding_runtime,
    ) -> None:
        self._lower = lower
        self._finalize = finalize
        self._runtime_catalog = runtime_catalog
        self._freestanding_runtime = freestanding_runtime
        self._workers: InlineModuleUnitWorkers | ForkedModuleUnitWorkers | None = None
        # The compile's target row label, set before any worker forks.
        self._target = ""
        self._stdlib_archive: StdlibArchivePartition | None = None
        self._declarations_native_units: frozenset[str] = frozenset()

    def unavailable_hosted(self) -> frozenset[str]:
        """The hosted names the compile's target row does not declare."""
        return HOSTED_ABI.platform_unavailable_names(self._target)

    @staticmethod
    def unit_name(group: str) -> str:
        """A stable output name for a group's unit: its file stem and path hash."""
        stem = group.rsplit("/", 1)[-1].rsplit("\\", 1)[-1].removesuffix(".btrc")
        # Both frontends use ASCII file-safe names and count UTF-8 bytes.
        slug = (
            "".join(
                chr(byte) if 48 <= byte <= 57 or 65 <= byte <= 90 or 97 <= byte <= 122 else "-"
                for byte in stem.encode("utf-8", errors="surrogatepass")
            ).strip("-")
            or "group"
        )
        return f"unit-{slug}-{hashlib.sha256(group.encode('utf-8', errors='surrogatepass')).hexdigest()[:12]}"

    @staticmethod
    def _append_key_field(digest, value: str) -> None:
        encoded = value.encode("utf-8", errors="surrogatepass")
        digest.update(str(len(encoded)).encode("ascii") + b":")
        digest.update(encoded)

    @classmethod
    def _append_source_line(cls, digest, path: str, line: int, text: str) -> None:
        for value in (path, str(line), text):
            cls._append_key_field(digest, value)

    @classmethod
    def _cache_context(
        cls,
        options: CompilerOptions,
        target: str,
        native_defines: Sequence[tuple[str, str]],
        stdlib_archive_digest: str = "",
    ) -> str:
        digest = hashlib.sha256(b"btrc-module-context-v1\n")
        for flag in (
            options.debug,
            options.dce,
            options.strict_imports,
            options.include_stdlib,
            options.stdlib_strict,
            options.gpu_unchecked,
            options.gpu_metallib,
        ):
            cls._append_key_field(digest, "1" if flag else "0")
        for value in (
            options.gpu_target,
            target,
            NativeLinkPlan.output_prefix(options.units_prefix or "") if options.debug else "",
            os.path.abspath(options.generated_c_path) if options.debug and options.generated_c_path else "",
            str(len(native_defines)),
        ):
            cls._append_key_field(digest, value)
        for name, value in sorted(native_defines):
            cls._append_key_field(digest, name)
            cls._append_key_field(digest, value)
        if stdlib_archive_digest:
            cls._append_key_field(digest, "stdlib-archive-v1")
            cls._append_key_field(digest, stdlib_archive_digest)
        return digest.hexdigest()

    @classmethod
    def _cache_key(cls, context: str, group: str, source: str, program: str) -> str:
        digest = hashlib.sha256(b"btrc-module-unit-v9\n")
        for value in (context, group, source, program):
            cls._append_key_field(digest, value)
        return digest.hexdigest()

    @classmethod
    def _group_sources(cls, source: ResolvedSource, groups: CompilationGroups) -> tuple[dict[str, str], dict[str, int]]:
        """Digest each group's resolved lines with their original positions; count them."""
        digests: dict[str, hashlib._Hash] = {}
        counts: dict[str, int] = {}
        membership: dict[str, str] = {}
        for (path, line), text in zip(source.source_positions, source.user_source.split("\n"), strict=False):
            owner = membership.get(path)
            if owner is None:
                owner = membership[path] = groups.group_of(path)
            digest = digests.setdefault(owner, hashlib.sha256())
            counts[owner] = counts.get(owner, 0) + 1
            cls._append_source_line(digest, SourceDependencyGraph.canonical_file(path), line, text)
        if source.qualified_names:
            for digest in digests.values():
                cls._append_key_field(digest, source.qualified_names)
        return {name: digest.hexdigest() for name, digest in digests.items()}, counts

    _PROGRAM_FACT_SECTIONS = (
        "files",
        "realtime",
        "class-views",
        "method-views",
        "classes",
        "methods",
        "callable-policy",
        "callables",
        "stdlib",
        "method-names",
        "unreached",
        "reached",
    )

    @staticmethod
    def _fact_row(values: Sequence[str]) -> str:
        return "".join(f"{len(value.encode('utf-8'))}:{value}" for value in values)

    @classmethod
    def program_facts_digest(cls, sections: dict[str, list[str]]) -> str:
        digest = hashlib.sha256(b"btrc-module-program-v1\n")
        for name in cls._PROGRAM_FACT_SECTIONS:
            values = sections[name]
            for value in (name, str(len(values)), *values):
                cls._append_key_field(digest, value)
        return digest.hexdigest()

    @classmethod
    def scoped_program_identity(cls, interface: str, program: str) -> str:
        digest = hashlib.sha256(b"btrc-module-program-scope-v1\n")
        for value in (interface, program):
            cls._append_key_field(digest, value)
        return digest.hexdigest()

    @staticmethod
    def _class_declarations(analyzed) -> tuple[dict[str, ClassDecl], dict[int, ClassDecl]]:
        """The program's classes by name, and each method's declaring class."""
        classes: dict[str, ClassDecl] = {}
        method_owners: dict[int, ClassDecl] = {}
        for declaration in analyzed.program.declarations:
            if isinstance(declaration, ClassDecl):
                classes.setdefault(declaration.name, declaration)
                for member in declaration.members:
                    if isinstance(member, MethodDecl):
                        method_owners[id(member)] = declaration
        return classes, method_owners

    @staticmethod
    def _merged_methods(name: str, classes: Mapping[str, ClassDecl]) -> list[MethodDecl]:
        """A class's methods with inherited ones first, each name at its first position."""
        merged: dict[str, MethodDecl] = {}
        visited: set[str] = set()

        def collect(current: str) -> None:
            declaration = classes.get(current)
            if declaration is None or current in visited:
                return
            visited.add(current)
            if declaration.parent:
                collect(declaration.parent)
            for member in declaration.members:
                if isinstance(member, MethodDecl) and not member.is_constructor and member.name != "__del__":
                    merged[member.name] = member

        collect(name)
        return list(merged.values())

    @classmethod
    def _group_program_digests(
        cls,
        analyzed,
        facts: ProgramLoweringFacts,
        source: ResolvedSource,
        groups: CompilationGroups,
        dependencies: Mapping[str, frozenset[str]],
        declarations: IRModule,
        archive_digest: str,
    ) -> dict[str, str]:
        """Each group's digest of the program facts its lowering reads.

        A fact belongs to the group whose source declares it: a generic view
        or instance to its template's group, a reached stdlib member to its
        declaration's group, an emitted native to its binding module's group.
        Cycle facts are read across imports, so a group takes those of every
        group it reaches.
        """
        renderer = AstCanonicalRenderer.position_free_renderer()

        def arguments(values) -> list[str]:
            return [str(len(values)), *(renderer.render(value) for value in values)]

        classes, method_owners = cls._class_declarations(analyzed)
        sections = {
            section: {} for section in ("class-views", "method-views", "classes", "methods", "callables", "reach")
        }
        cycles: dict[str, list[str]] = {}
        natives: dict[str, list[str]] = {}

        def group_of(declaration: object) -> str:
            return groups.group_of(getattr(declaration, "source_file", None)) if declaration is not None else ""

        def add(section: str, group: str, value: str) -> None:
            if group:
                sections[section].setdefault(group, []).append(value)

        seen_adapters: set[str] = set()
        seen_constants: set[str] = set()
        for declaration in source.native_declarations:
            stamp = getattr(declaration, "source_file", None)
            if not isinstance(stamp, NativeHeaderSource):
                continue
            name = getattr(declaration, "name", "")
            emits = isinstance(declaration, ClassDecl) and not stamp.coalesced and not stamp.invocation
            if (
                isinstance(declaration, VarDeclStmt)
                and (stamp.language in ("objective-c", "c++") or name in analyzed.native_owned_globals)
                and name not in seen_constants
            ):
                seen_constants.add(name)
                emits = emits or declaration.initializer is None
            if isinstance(declaration, FunctionDecl) and stamp.call_contract is not None and name not in seen_adapters:
                seen_adapters.add(name)
                emits = True
            owner = ProgramInterface.native_owner(declaration, groups)
            if emits and owner:
                natives.setdefault(owner, []).append(f"{stamp.language}:{stamp.header}:{name}")
        for view in facts.class_views or ():
            add("class-views", group_of(view.declaration), view.symbol)
        for view in facts.method_views or ():
            add("method-views", group_of(method_owners.get(id(view.declaration))), view.symbol)
        for name, instances in analyzed.generic_instances.items():
            template = classes.get(name)
            if template is None or not template.generic_params:
                continue
            for instance in instances:
                add("classes", group_of(template), cls._fact_row([name, *arguments(instance)]))
        for (owner, name), instances in analyzed.generic_method_instances.items():
            info = analyzed.class_table.get(owner)
            if info is None:
                continue
            definition = analyzed.class_table.get(getattr(info, "method_owners", {}).get(name, owner)) or info
            method = definition.methods.get(name) or info.methods.get(name)
            if method is None:
                continue
            for class_args, method_args in instances:
                add(
                    "methods",
                    group_of(method_owners.get(id(method))),
                    cls._fact_row([owner, name, *arguments(class_args), *arguments(method_args)]),
                )
        for key, instances in analyzed.generic_class_callable_instances.items():
            template = classes.get(key.owner)
            if template is None or not template.generic_params:
                continue
            for instance in instances:
                add(
                    "callables",
                    group_of(template),
                    cls._fact_row([key.owner, key.kind, key.name, *arguments(instance)]),
                )
        visitors = {
            function.name
            for function in [*declarations.function_decls, *declarations.function_defs]
            if function.name.startswith("__btrc_arc_visit_")
        }
        plan = facts.stdlib_reachability
        for declaration in analyzed.program.declarations:
            owner = group_of(declaration)
            if not owner:
                continue
            if isinstance(declaration, ClassDecl) and not declaration.generic_params and not declaration.is_aspect:
                visited = f"__btrc_arc_visit_{declaration.name}" in visitors
                cycles.setdefault(owner, []).append(f"{declaration.name}:{'1' if visited else '0'}")
            if plan is None or not StdlibReachability.is_stdlib_declaration(declaration):
                continue
            reached = plan.reaches(declaration)
            # A directive has no name; the self-hosted owner's node spells it "".
            add("reach", owner, f"d:{getattr(declaration, 'name', '') or ''}:{'1' if reached else '0'}")
            if reached and isinstance(declaration, ClassDecl):
                for member in declaration.members:
                    if isinstance(member, MethodDecl):
                        flag = "1" if plan.reaches_method(declaration, member) else "0"
                        add("reach", owner, f"m:{declaration.name}.{member.name}:{flag}")
                if declaration.parent and declaration.parent in classes:
                    for member in cls._merged_methods(declaration.parent, classes):
                        flag = "1" if plan.reaches_method(declaration, member) else "0"
                        add("reach", owner, f"i:{declaration.name}.{member.name}:{flag}")
        flags = ("1" if analyzed.realtime_safe_callables else "0", "1" if plan is not None else "0", archive_digest)
        digests = {}
        for group in groups.names():
            digest = hashlib.sha256(b"btrc-module-group-program-v3\n")
            for value in flags:
                cls._append_key_field(digest, value)
            rows = [sections[name].get(group, []) for name in ("class-views", "method-views")]
            rows += [sorted(sections[name].get(group, [])) for name in ("classes", "methods", "callables")]
            rows.append(sections["reach"].get(group, []))
            rows.append(
                sorted(
                    value for dependency in dependencies.get(group, (group,)) for value in cycles.get(dependency, ())
                )
            )
            rows.append(natives.get(group, []))
            for values in rows:
                cls._append_key_field(digest, str(len(values)))
                for value in values:
                    cls._append_key_field(digest, value)
            digests[group] = digest.hexdigest()
        return digests

    @staticmethod
    def _plan_shards(
        analyzed,
        groups: CompilationGroups,
        facts: ProgramLoweringFacts,
    ) -> tuple[dict[str, int], dict[str, int]]:
        """Deterministically partition large compilation groups into balanced shards."""
        callables: dict[str, int] = {}
        stmt_weights: dict[str, int] = {}
        gen_plans: dict[str, int] = {}
        reachability = facts.stdlib_reachability
        for d in analyzed.program.declarations:
            source_file = getattr(d, "source_file", None)
            if isinstance(source_file, NativeHeaderSource):
                continue
            if reachability is not None and isinstance(d, (ClassDecl, FunctionDecl)) and not reachability.reaches(d):
                continue
            group = groups.group_of(source_file)
            if not group:
                continue
            added = 0
            added_weight = 0
            if isinstance(d, FunctionDecl) and d.body is not None and d.gpu is None:
                added = 1
                added_weight = ClassLowerer.method_shard_weight(d.body)
            elif isinstance(d, ClassDecl) and not d.generic_params and not d.is_aspect:
                for mem in d.members:
                    if (
                        isinstance(mem, MethodDecl)
                        and not mem.is_constructor
                        and mem.name != "__del__"
                        and not mem.generic_params
                        and not mem.is_abstract
                        and mem.body is not None
                        and mem.gpu is None
                        and (reachability is None or reachability.reaches_method(d, mem))
                    ):
                        added += 1
                        added_weight += ClassLowerer.method_shard_weight(mem.body)
            if added > 0:
                callables[group] = callables.get(group, 0) + added
                stmt_weights[group] = stmt_weights.get(group, 0) + added_weight
        for view in facts.class_views or ():
            group = groups.group_of(getattr(view.declaration, "source_file", None))
            if group:
                gen_plans[group] = gen_plans.get(group, 0) + 1
        # A method view counts toward the group of the class declaring the method.
        _, method_owners = ModuleUnitCompiler._class_declarations(analyzed)
        for view in facts.method_views or ():
            owner = method_owners.get(id(view.declaration))
            group = groups.group_of(owner.source_file) if owner is not None else ""
            if group:
                gen_plans[group] = gen_plans.get(group, 0) + 1
        group_shards: dict[str, int] = {}
        for group in groups.names():
            count = callables.get(group, 0)
            weight = stmt_weights.get(group, 0)
            plans = gen_plans.get(group, 0)
            shards = 1
            if count >= 120:
                shards = max(2, min(12, count // 45))
            elif count >= 8 and weight >= 1200:
                shards = min(count, max(2, min(6, weight // 650)))
            elif plans >= 32:
                shards = max(2, min(8, plans // 16))
            group_shards[group] = shards
        return group_shards, gen_plans

    def compile(
        self,
        analyzed,
        source: ResolvedSource,
        filename: str,
        options: CompilerOptions,
        *,
        split_source_spaces: bool,
        interface_digest: str,
        interfaces: ProgramInterface,
        stdlib_archive: StdlibArchivePartition | None = None,
        store: ModuleUnitStore | None = None,
        input_path: str | None = None,
        profile: dict[str, float] | None = None,
        timed: Callable[[dict[str, float] | None, str, float], None] | None = None,
    ) -> ModuleUnitBuild:
        if not interface_digest:
            raise CodegenError("module units require a pre-analysis interface snapshot")
        store = store or DisabledModuleUnitStore()
        timed = timed or (lambda _profile, _label, _start: None)
        self._target = source.native_plan.target.label
        self._native_defines = source.native_plan.preprocessor_definitions()
        self._stdlib_archive = stdlib_archive
        source_map = source.source_map(split_spaces=split_source_spaces)
        groups = source.graph.compilation_groups(source.root_source_path)
        facts = ProgramLoweringFacts()
        start = time.perf_counter()
        # One declarations-only session lowers every declaration without
        # bodies; it also computes the program facts every session shares.
        declarations = self._lower(
            analyzed, filename, options, source_map, groups, _DECLARATIONS, facts, native_defines=self._native_defines
        )
        self._declarations_native_units = frozenset(declarations.native_units)
        if stdlib_archive is not None:
            stdlib_archive.partition(declarations)
        shared = SharedDeclarations(declarations)
        shared.configure_native_headers(analyzed.program.declarations)
        # The program unit is always lowered: it owns native adapters and
        # gathers every helper any unit uses, which the runtime unit defines.
        program_facts = ModuleLoweringFacts()
        program_unit = self.lower_group(
            analyzed,
            filename,
            options,
            source_map,
            groups,
            CompilationGroups.PROGRAM,
            facts,
            unit_facts=program_facts,
        )
        program_unit.native_units.update(declarations.native_units)
        if stdlib_archive is not None:
            stdlib_archive.partition(program_unit)
        shared.merge_into(program_unit)
        program_graph = ModuleUnitGraph.from_unit(program_unit, program_facts)
        program_rules, program_raises, program_mentions = self.error_inputs(program_unit, "unit-program")
        program_releases = IROptimizer.releases_cyclable_values(program_unit)
        dependencies = interfaces.dependencies(source, groups)
        archive_digest = stdlib_archive.digest if stdlib_archive is not None else ""
        group_programs = self._group_program_digests(
            analyzed, facts, source, groups, dependencies, declarations, archive_digest
        )
        group_sources, group_lines = self._group_sources(source, groups)
        context = self._cache_context(options, source.native_plan.target.label, self._native_defines, archive_digest)
        group_shards, group_class_plans = self._plan_shards(analyzed, groups, facts)
        # Preserve both existing semantic authorities until their contents,
        # not just their framing, have converged with the self-hosted owner.
        states: list[_GroupState] = []
        for name in groups.names():
            program_identity = self.scoped_program_identity(
                interfaces.scoped_digest(dependencies[name]), group_programs[name]
            )
            shards = group_shards.get(name, 1)
            base_lines = group_lines.get(name, 0)
            gen_weight = group_class_plans.get(name, 0) * 120
            shard_weight = (base_lines + gen_weight) // shards
            for shard in range(shards):
                state_name = name if shard == 0 else f"{name}#shard:{shard}"
                key_group = f"{name}#shard:{shard}/{shards}" if shards > 1 else name
                identity = self._cache_key(context, key_group, group_sources.get(name, ""), program_identity)
                state = _GroupState(
                    state_name,
                    identity,
                    base_group=name,
                    shard_index=shard,
                    shard_count=shards,
                    lines=shard_weight,
                )
                payload = store.load_module_artifacts(identity, input_path)
                state.record = (
                    ModuleUnitRecord.from_text(payload.record, payload.text, state_name)
                    if payload is not None
                    else None
                )
                if state.record is not None and (
                    payload.interface_header != interfaces.group_header(name)
                    or payload.link_plan_fragment
                    != NativeLinkPlan.module_fragment(self.unit_name(state_name), state.record.text, state.record.kept)
                ):
                    state.record = None
                if state.record is not None and state.record.declaration_digest != shared.dependency_digest(
                    state.record.declaration_roots
                ):
                    state.record = None
                # A unit that copied another group's bodies or positions is exact
                # only while that group's source is unchanged.
                if state.record is not None and any(
                    group_sources.get(group) != digest for group, digest in state.record.consulted_sources.items()
                ):
                    state.record = None
                states.append(state)

        lowering = (analyzed, filename, options, source_map, groups, facts)
        local = ModuleUnitWorker(self, lowering, shared)
        self._workers = None
        lowered: set[str] = set()
        try:
            while True:
                to_lower = [state for state in states if state.record is None and not state.stale]
                if to_lower:
                    self._lower_groups(self._pool(local, lowering, shared, options, len(to_lower)), to_lower)
                    lowered.update(state.name for state in to_lower)
                stale = [state for state in states if state.stale]
                reused = [state for state in states if not state.stale]
                releases = (
                    program_releases
                    or any(state.releases_cyclable for state in stale)
                    or any(state.record.releases_cyclable for state in reused)
                )
                relower = [
                    state
                    for state in reused
                    if (state.record.defines_entry and state.record.program_release != releases)
                ]
                inputs = [(self.unit_name(state.name), state if state.stale else state.record) for state in states]
                rules = [("unit-program", program_rules), *((name, row.effect_clauses) for name, row in inputs)]
                error_solution, owned_entries = self._solve_errors(
                    rules,
                    program_raises or any(row.has_raise for _, row in inputs),
                    facts,
                    stdlib_archive=stdlib_archive,
                )
                for state in reused:
                    recorded = {name for name in state.record.exports if name.startswith("__btrc_entry_")}
                    if recorded != owned_entries.get(self.unit_name(state.name), set()):
                        relower.append(state)
                relower.extend(
                    state
                    for state in reused
                    if any(error_solution.holds(atom) != old for atom, old in state.record.effect_reads.items())
                )
                if relower:
                    self._mark_stale(relower)
                    continue
                needed = self._prove_realtime(
                    self._pool(local, lowering, shared, options, len(stale)), program_unit, states
                )
                relower = [state for state in reused if state.name in needed]
                if relower:
                    self._mark_stale(relower)
                    continue
                self._demand_instances(states, program_graph, dce=options.dce)
                relower = [state for state in reused if state.kept_instances != state.record.kept_instances]
                if relower:
                    self._mark_stale(relower)
                    continue
                break
            timed(profile, "lower", start)

            start = time.perf_counter()
            requests = []
            for state in stale:
                requests.append(
                    (
                        state.worker,
                        {
                            "op": "finish",
                            "group": state.name,
                            "releases": releases,
                            "entries": frozenset(owned_entries.get(self.unit_name(state.name), ())),
                            "error_atoms": error_solution.project(state.mentions),
                            "realtime_safe": state.realtime_reached,
                            "unneeded_instances": state.graph.instances - state.kept_instances,
                        },
                    )
                )
            finished = (
                self._exchange(self._pool(local, lowering, shared, options, len(stale)), requests) if requests else []
            )
            helpers: set[str] = set()
            hosted: list[tuple[str, str]] = []
            for state, (_worker, reply) in zip(stale, finished, strict=True):
                record = ModuleUnitRecord(
                    group=state.name,
                    text=reply["text"],
                    kept=reply["kept"],
                    exports=reply["exports"],
                    has_raise=state.has_raise,
                    effect_clauses=state.effect_clauses,
                    effect_reads=reply["effect_reads"],
                    releases_cyclable=state.releases_cyclable,
                    defines_entry=reply["entry"],
                    program_release=releases,
                    helpers=reply["helpers"],
                    realtime_roots=state.realtime_roots,
                    graph=state.graph,
                    kept_instances=state.kept_instances,
                    declaration_roots=reply["declaration_roots"],
                    declaration_digest=shared.dependency_digest(reply["declaration_roots"]),
                    realtime_proofs={name: tuple(sorted(callees)) for name, callees in state.realtime_proofs.items()},
                    consulted_sources={
                        group: group_sources[group]
                        for group in reply["sources"]
                        if group != state.base_group and group in group_sources
                    },
                )
                # A unit naming a hosted name its row lacks fails the compile
                # and is never stored, so a reused unit never names one.
                hosted.extend(reply["hosted"])
                if not reply["hosted"]:
                    store.store_module_unit(
                        state.key,
                        record.to_text(),
                        record.text,
                        input_path,
                        interface_header=interfaces.group_header(state.base_group),
                        link_plan_fragment=NativeLinkPlan.module_fragment(
                            self.unit_name(state.name), record.text, record.kept
                        ),
                    )
                state.record = record
            worker_profiles: tuple[str, ...] = ()
            if self._workers is not None:
                forked = self._workers if isinstance(self._workers, ForkedModuleUnitWorkers) else None
                if profile is not None and forked is not None:
                    worker_profiles = self._worker_profiles(forked)
                self._workers.close()
                self._workers = None
                if forked is not None:
                    worker_profiles = tuple(
                        self.with_usage(report, forked.usage(index)) for index, report in enumerate(worker_profiles)
                    )
        finally:
            if self._workers is not None:
                self._workers.terminate()
                self._workers = None
        for state in states:
            helpers.update(state.record.helpers)
        if stdlib_archive is not None:
            helpers -= stdlib_archive.archive_helpers
        program_unit.runtime_roots.update(helpers)
        analysis = ErrorEffectAnalysis(program_unit, self._runtime_catalog, HOSTED_ABI)
        program_solution = analysis.unit_solution("unit-program", error_solution.project(program_mentions))
        program_solution.owned_entries = frozenset(owned_entries.get("unit-program", ()))
        self.optimize_unit(program_unit, options, releases, error_solution=program_solution)
        # Only this owner refuses, over every unit's surviving references.
        hosted.extend(IROptimizer.unavailable_hosted_references(program_unit, self.unavailable_hosted()))
        IROptimizer.refuse_unavailable_references(hosted, self._target)
        if stdlib_archive is not None:
            stdlib_archive.partition(program_unit)
        self.finalize_unit(program_unit)
        timed(profile, "optimize", start)

        start = time.perf_counter()
        emitted = [(self.unit_name(state.name), state.record.text) for state in states if state.record.kept]
        if program_unit.helper_decls:
            runtime_mod = shared.runtime_module(program_unit)
            if stdlib_archive is not None:
                archive_inc = IRInclude(header=stdlib_archive.header_name, is_system=False)
                if archive_inc not in runtime_mod.preprocessor_decls:
                    runtime_mod.preprocessor_decls = [archive_inc, *runtime_mod.preprocessor_decls]
            emitted.insert(0, (RUNTIME_UNIT_NAME, CEmitter().emit_runtime_unit(runtime_mod)))
        if options.debug and options.generated_c_path:
            program_unit.debug_cfile = os.path.abspath(options.generated_c_path)
        primary = CEmitter().emit_module_unit(program_unit)
        timed(profile, "emit", start)
        lowered_bases = {state.base_group or state.name for state in states if state.name in lowered}
        all_bases = {state.base_group or state.name for state in states}
        return ModuleUnitBuild(
            program=program_unit,
            primary=primary,
            units=tuple(text for _name, text in emitted),
            unit_names=tuple(name for name, _text in emitted),
            lowered=tuple(sorted(lowered_bases)),
            reused=tuple(sorted(all_bases - lowered_bases)),
            worker_profiles=worker_profiles,
        )

    def _pool(self, local: ModuleUnitWorker, lowering: tuple, shared: SharedDeclarations, options, stale: int):
        """Workers start on first need and serve the rest of the compile."""
        if self._workers is None:
            count = min(options.module_jobs, stale)
            workers = None
            if count > 1:
                worker = ModuleUnitWorker(self, lowering, shared, profiled=options.profile)
                workers = ForkedModuleUnitWorkers.start(count, worker)
            self._workers = workers or InlineModuleUnitWorkers(local)
        return self._workers

    def _worker_profiles(self, workers: ForkedModuleUnitWorkers) -> tuple[str, ...]:
        """Each forked worker's own timing report, in worker order.

        Only the owner writes to stderr, so reports from several workers
        never interleave.
        """
        replies = self._exchange(workers, [(worker, {"op": "timing"}) for worker in range(workers.size)])
        return tuple(reply["timing"] for _worker, reply in replies)

    @staticmethod
    def with_usage(report: str, used: WorkerUsage | None) -> str:
        """A worker's report with `usage=user:Nus,sys:Nus,maxrss:NKiB` appended:
        what the worker process used over its whole life, as close() reaped
        it. A host that reports no usage leaves the report as it was."""
        if used is None:
            return report
        return (
            f"{report} usage=user:{used.user_micros}us,sys:{used.system_micros}us,"
            f"maxrss:{used.max_resident_kibibytes}KiB"
        )

    @staticmethod
    def _exchange(workers, requests: Sequence[tuple[int, dict]]) -> list[tuple[int, dict]]:
        """Deliver requests and return (worker, reply) in request order.

        A request with a worker affinity goes only to that worker, which holds
        its group's unit; the others go to whichever worker is idle.
        """
        replies: list[tuple[int, dict] | None] = [None] * len(requests)
        sent = [False] * len(requests)
        serving = [-1] * workers.size
        done = 0
        while done < len(requests):
            for worker in range(workers.size):
                if serving[worker] >= 0:
                    continue
                for index, (affinity, request) in enumerate(requests):
                    if sent[index] or affinity not in (-1, worker):
                        continue
                    sent[index] = True
                    serving[worker] = index
                    workers.send(worker, request)
                    break
            worker, reply = workers.await_reply()
            replies[serving[worker]] = (worker, reply)
            serving[worker] = -1
            done += 1
        return replies

    def _lower_groups(self, workers, states: Sequence[_GroupState]) -> None:
        """Lower each group on a worker, largest first so none ends the run alone."""
        order = sorted(states, key=lambda state: -state.lines)
        replies = self._exchange(
            workers,
            [
                (
                    -1,
                    {
                        "op": "lower",
                        "group": state.name,
                        "base": state.base_group or state.name,
                        "shard": state.shard_index,
                        "shards": state.shard_count,
                    },
                )
                for state in order
            ],
        )
        for state, (worker, reply) in zip(order, replies, strict=True):
            state.stale = True
            state.worker = worker
            state.exports = reply["exports"]
            state.graph = reply["graph"]
            state.effect_clauses, state.has_raise, state.mentions = reply["error_inputs"]
            state.releases_cyclable = reply["releases"]
            state.realtime_roots = reply["realtime_roots"]
            state.realtime_safe = reply["realtime_safe"]

    @staticmethod
    def _demand_instances(states: Sequence[_GroupState], program: ModuleUnitGraph, *, dce: bool) -> None:
        graphs = {state.name: state.graph if state.stale else state.record.graph for state in states}
        owners = {name: group for group, graph in graphs.items() for name in graph.instances}
        graphs[CompilationGroups.PROGRAM] = program
        reached: dict[str, set[str]] = {group: set() for group in graphs}
        pending = [(group, name) for group, graph in graphs.items() for name in graph.roots]
        while pending:
            group, name = pending.pop()
            graph = graphs[group]
            if name not in graph.edges:
                owner = owners.get(name)
                if owner is not None and owner != group:
                    pending.append((owner, name))
                continue
            if name in reached[group]:
                continue
            reached[group].add(name)
            pending.extend((group, target) for target in graph.edges[name])
        for state in states:
            instances = graphs[state.name].instances
            state.kept_instances = instances & reached[state.name] if dce else instances

    def _prove_realtime(self, workers, program_unit: IRModule, states: Sequence[_GroupState]) -> set[str]:
        """Realtime proofs across units; returns reused groups to lower again.

        Each unit proves functions through its own definitions (the program
        unit here, stale units in their workers) and returns the calls it
        cannot resolve; a reused unit's part of a proof is the one its record
        kept, since its code has not changed. A call into another unit's export
        continues the proof there; any other call must be a program-wide
        realtime-safe external; calls between units must not form a cycle.
        Roots are every unit's realtime functions. A reused group whose
        function a proof reaches without a recorded proof is returned.
        """
        exporters = {function.name: "" for function in program_unit.function_defs if not function.is_static}
        for name, owner in self._exporters(states).items():
            exporters.setdefault(name, owner)
        program_safe = set(program_unit.realtime_safe_externals)
        by_name = {state.name: state for state in states}
        pending: list[tuple[str, str, tuple[str, ...]]] = []
        proven: set[tuple[str, str]] = set()
        for function in program_unit.function_defs:
            if function.is_realtime:
                pending.append(("", function.name, ()))
                proven.add(("", function.name))
        for state in states:
            if state.stale:
                program_safe |= state.realtime_safe
                state.realtime_proofs = {}
                roots = state.realtime_roots
            else:
                roots = state.record.realtime_roots
            for root in roots:
                pending.append((state.name, root, ()))
                proven.add((state.name, root))
        edges: dict[tuple[str, str], list[tuple[str, str]]] = {}
        reached: dict[str, set[str]] = {}
        needed: set[str] = set()
        while pending:
            by_group: dict[str, list[tuple[str, tuple[str, ...]]]] = {}
            for group, name, path in pending:
                by_group.setdefault(group, []).append((name, path))
            pending = []
            calls: list[tuple[str, str, str, tuple[str, ...]]] = []
            if "" in by_group:
                names, paths = zip(*by_group.pop(""), strict=True)
                calls.extend(("", *call) for call in IRVerifier.prove_realtime_within(program_unit, names, paths))
            requested = []
            for group, items in sorted(by_group.items()):
                owner = by_name[group]
                if owner.stale:
                    requested.append(group)
                    for name, _path in items:
                        owner.realtime_proofs.setdefault(name, [])
                    continue
                # A reused unit resumes the proof from its record.
                for name, path in items:
                    callees = owner.record.realtime_proofs.get(name)
                    if callees is None:
                        needed.add(group)
                        continue
                    calls.extend((group, name, callee, (*path, name)) for callee in callees)
            requests = [
                (
                    by_name[group].worker,
                    {
                        "op": "realtime",
                        "group": group,
                        "names": [name for name, _path in by_group[group]],
                        "paths": [path for _name, path in by_group[group]],
                    },
                )
                for group in requested
            ]
            for group, (_worker, reply) in zip(requested, self._exchange(workers, requests), strict=True):
                proofs = by_name[group].realtime_proofs
                for start, callee, path in reply["pending"]:
                    calls.append((group, start, callee, path))
                    if callee not in proofs[start]:
                        proofs[start].append(callee)
            for group, start, callee, path in calls:
                owner = exporters.get(callee)
                if owner is not None and owner != group:
                    reached.setdefault(group, set()).add(callee)
                    target = (owner, callee)
                    edges.setdefault((group, start), []).append(target)
                    if target not in proven:
                        proven.add(target)
                        pending.append((owner, callee, path))
                elif callee in program_safe:
                    reached.setdefault(group, set()).add(callee)
                else:
                    raise ValueError(
                        f"IR realtime backstop rejected external/runtime call {callee!r} via {' -> '.join(path)}"
                    )
        self._reject_realtime_cycles(edges)
        for state in states:
            if state.stale:
                state.realtime_reached = frozenset(reached.get(state.name, ()))
        program_unit.realtime_safe_externals.update(reached.get("", ()))
        return needed

    @staticmethod
    def _reject_realtime_cycles(edges: Mapping[tuple[str, str], Sequence[tuple[str, str]]]) -> None:
        """A realtime call chain that leaves a unit and comes back is recursion no unit sees alone."""
        color: dict[tuple[str, str], int] = {}
        for start in sorted(edges):
            if start in color:
                continue
            stack = [start]
            positions = [0]
            color[start] = 1
            while stack:
                node = stack[-1]
                successors = edges.get(node, ())
                if positions[-1] >= len(successors):
                    color[node] = 2
                    stack.pop()
                    positions.pop()
                    continue
                successor = successors[positions[-1]]
                positions[-1] += 1
                if color.get(successor) == 1:
                    cycle = " -> ".join(name for _group, name in (*stack, successor))
                    raise ValueError(f"IR realtime backstop rejected recursive call cycle via {cycle}")
                if successor not in color:
                    color[successor] = 1
                    stack.append(successor)
                    positions.append(0)

    def lower_group(
        self,
        analyzed,
        filename,
        options,
        source_map,
        groups,
        name,
        facts,
        *,
        unit_facts: ModuleLoweringFacts | None = None,
        shard_index: int = 0,
        shard_count: int = 1,
        unit_key: str | None = None,
    ) -> IRModule:
        """Lower only what one group owns; shared declarations are merged later."""
        unit = self._lower(
            analyzed,
            filename,
            options,
            source_map,
            groups,
            name,
            facts,
            unit_facts=unit_facts,
            declarations_elsewhere=True,
            shard_index=shard_index,
            shard_count=shard_count,
            native_defines=self._native_defines,
        )
        if options.debug and name != CompilationGroups.PROGRAM:
            unit.debug_cfile = (
                f"{NativeLinkPlan.output_prefix(options.units_prefix or '')}.{self.unit_name(unit_key or name)}.c"
            )
        return unit

    @staticmethod
    def _mark_stale(states: Iterable[_GroupState]) -> None:
        for state in states:
            state.record = None

    @staticmethod
    def _solve_errors(
        units: list[tuple[str, tuple[ErrorClause, ...]]],
        raises: bool,
        facts: ProgramLoweringFacts,
        *,
        stdlib_archive: StdlibArchivePartition | None = None,
    ):
        clauses = [rule for _, rules in units for rule in rules]
        if stdlib_archive is not None:
            clauses.extend(stdlib_archive.effect_clauses)
        if raises:
            clauses.append(ErrorClause("E", "1"))
        solution = ErrorEffectAnalysis.solve_units(clauses)
        owners = {}
        for owner, rules in units:
            for rule in rules:
                if (
                    rule.head.startswith("T:__btrc_entry_")
                    and rule.first.startswith("T:")
                    and rule.head == "T:__btrc_entry_" + rule.first[2:]
                    and rule.first[2:] in facts.error_definitions
                ):
                    owners.setdefault(rule.first[2:], owner)
        entries: dict[str, set[str]] = {}
        for target, owner in owners.items():
            if stdlib_archive is not None and stdlib_archive.owns_function(target):
                continue
            thunk = "__btrc_entry_" + target
            if solution.may_throw(target) or solution.holds(ErrorEffectAnalysis.entry_handler(thunk)):
                entries.setdefault(owner, set()).add(thunk)
        return solution, entries

    def error_inputs(self, unit: IRModule, name: str) -> tuple[tuple[ErrorClause, ...], bool, frozenset[str]]:
        return ErrorEffectAnalysis(unit, self._runtime_catalog, HOSTED_ABI).unit_inputs(name)

    def optimize_unit(
        self,
        unit: IRModule,
        options: CompilerOptions,
        releases: bool,
        *,
        unneeded_instances: frozenset[str] = frozenset(),
        error_solution: ErrorEffectSolution | None = None,
    ) -> None:
        """Stage-five optimization of one module unit."""
        IRVerifier(unit).validate_schema()
        IROptimizer(
            unit,
            dce=options.dce,
            runtime_catalog=self._runtime_catalog,
            freestanding_runtime=self._freestanding_runtime,
            module_unit=True,
            program_cyclable_release=releases,
            unneeded_instances=unneeded_instances,
            error_solution=error_solution,
        ).optimize()

    def finalize_unit(self, unit: IRModule) -> None:
        """Materialize an optimized unit's runtime and headers for emission."""
        self._finalize(unit)

    @staticmethod
    def _exporters(states: Sequence[_GroupState]) -> dict[str, str]:
        """Which group defines each externally linked function."""
        exporters: dict[str, str] = {}
        for state in states:
            names = state.exports if state.stale else state.record.exports
            for name in names:
                exporters.setdefault(name, state.name)
        return exporters


class ModuleUnitWorker:
    """The worker side of a module-unit compile.

    It lowers the groups it is given, keeps their units, and answers the
    owner's realtime and finish requests about them. It runs in a
    forked copy of the owner, which shares the analyzed program and shared
    declarations, or in the owner itself.
    """

    def __init__(
        self, compiler: ModuleUnitCompiler, lowering: tuple, shared: SharedDeclarations, *, profiled: bool = False
    ) -> None:
        self._compiler = compiler
        self._lowering = lowering
        self._shared = shared
        self._units: dict[str, IRModule] = {}
        self._declaration_roots: dict[str, tuple[str, ...]] = {}
        # A forked copy runs in another process and, when profiled, keeps its
        # own report for the owner to print.
        self._profiled = profiled
        self._owner_process = os.getpid()
        self._idle_since: float | None = None
        self._waited = 0.0
        self._requests = dict.fromkeys(_TIMED_OPERATIONS, 0)
        self._busy = dict.fromkeys(_TIMED_OPERATIONS, 0.0)

    def __call__(self, request: dict) -> dict:
        """Answer one request; a profiled forked worker also times it.

        It counts the idle time before each request from its first one
        (`w-wait`), and each operation's requests and busy time. The owner asks
        for the report just before it closes the pool; an in-process worker's
        time is the owner's own.
        """
        if not self._profiled or os.getpid() == self._owner_process:
            return self._answer(request)
        started = time.perf_counter()
        if self._idle_since is not None:
            self._waited += started - self._idle_since
        operation = request["op"]
        if operation == "timing":
            return {"timing": self._timing_report()}
        try:
            return self._answer(request)
        finally:
            self._idle_since = time.perf_counter()
            self._requests[operation] = self._requests.get(operation, 0) + 1
            self._busy[operation] = self._busy.get(operation, 0.0) + self._idle_since - started

    def _timing_report(self) -> str:
        """`pid=<pid> requests=lower:n,... busy=lower:Nus,... w-wait=Nus`."""
        requests = ",".join(f"{operation}:{self._requests[operation]}" for operation in _TIMED_OPERATIONS)
        busy = ",".join(f"{operation}:{int(self._busy[operation] * 1_000_000)}us" for operation in _TIMED_OPERATIONS)
        return f"pid={os.getpid()} requests={requests} busy={busy} w-wait={int(self._waited * 1_000_000)}us"

    def _answer(self, request: dict) -> dict:
        operation = request["op"]
        group = request["group"]
        if operation == "lower":
            return self._lower(
                group,
                base_group=request.get("base", group),
                shard_index=request.get("shard", 0),
                shard_count=request.get("shards", 1),
            )
        unit = self._units[group]
        if operation == "realtime":
            return {"pending": IRVerifier.prove_realtime_within(unit, request["names"], request["paths"])}
        if operation == "finish":
            return self._finish(group, unit, request)
        raise CodegenError(f"unknown module-unit request {operation!r}")

    def _lower(self, group: str, *, base_group: str = "", shard_index: int = 0, shard_count: int = 1) -> dict:
        analyzed, filename, options, source_map, groups, facts = self._lowering
        unit_facts = ModuleLoweringFacts()
        unit = self._compiler.lower_group(
            analyzed,
            filename,
            options,
            source_map,
            groups,
            base_group or group,
            facts,
            unit_facts=unit_facts,
            shard_index=shard_index,
            shard_count=shard_count,
            unit_key=group,
        )
        # Only the program unit's adapter units reach the link plan; declarations
        # already copied every native sidecar unit into program_unit.native_units.
        unexpected_native = set(unit.native_units) - self._compiler._declarations_native_units
        if unexpected_native:
            raise CodegenError(
                f"native adapters belong to the program unit; group {group!r} lowered {sorted(unexpected_native)}"
            )
        unit.native_units.clear()
        self._declaration_roots[group] = self._shared.merge_into(unit)
        self._units[group] = unit
        return {
            "exports": tuple(function.name for function in unit.function_defs if not function.is_static),
            "graph": ModuleUnitGraph.from_unit(unit, unit_facts),
            "error_inputs": self._compiler.error_inputs(unit, self._compiler.unit_name(group)),
            "releases": IROptimizer.releases_cyclable_values(unit),
            "realtime_roots": tuple(function.name for function in unit.function_defs if function.is_realtime),
            "realtime_safe": frozenset(unit.realtime_safe_externals),
        }

    def _finish(self, group: str, unit: IRModule, request: dict) -> dict:
        """Optimize and emit the unit with the program facts the owner settled."""
        _analyzed, _filename, options, _source_map, groups, _facts = self._lowering
        unit.realtime_safe_externals.update(request["realtime_safe"])
        analysis = ErrorEffectAnalysis(unit, self._compiler._runtime_catalog, HOSTED_ABI)
        error_solution = analysis.unit_solution(self._compiler.unit_name(group), request["error_atoms"])
        error_solution.owned_entries = request["entries"]
        self._compiler.optimize_unit(
            unit,
            options,
            request["releases"],
            unneeded_instances=request["unneeded_instances"],
            error_solution=error_solution,
        )
        # The owner refuses these over the whole program; a worker only reports.
        hosted = IROptimizer.unavailable_hosted_references(unit, self._compiler.unavailable_hosted())
        archive = self._compiler._stdlib_archive
        funcs_before = len(unit.function_defs)
        if archive is not None:
            archive.partition(unit)
        if archive is not None and len(unit.function_defs) < funcs_before:
            helpers = tuple(
                sorted(
                    IROptimizer(
                        unit,
                        dce=False,
                        runtime_catalog=self._compiler._runtime_catalog,
                        freestanding_runtime=self._compiler._freestanding_runtime,
                    ).referenced_helpers()
                    - archive.archive_helpers
                )
            )
        else:
            helpers = tuple(sorted(helper.name for helper in unit.helper_decls))
        self._compiler.finalize_unit(unit)
        # Imported C implementations define symbols outside the btrc AST.
        # Their owning unit must survive even without btrc definitions, and so
        # must a module of nothing but @gpu kernels: it defines no C function,
        # yet other units link against the shader descriptors it owns.
        kept = (
            any(not function.is_static for function in unit.function_defs)
            or any(not declaration.is_extern for declaration in unit.global_decls)
            or bool(unit.gpu_descriptors)
            or any(
                isinstance(declaration, IRInclude) and declaration.header.endswith(".c")
                for declaration in unit.preprocessor_decls
            )
        )
        if kept:
            self._shared.trim_native_includes(unit)
        # The groups whose bodies or positions the unit copied.
        sources = set(unit.consulted_sources)
        consulted = {groups.group_of(source) for source in sources if isinstance(source, str) and source}
        return {
            "kept": kept,
            "effect_reads": error_solution.reads,
            "text": CEmitter().emit_module_unit(unit) if kept else "",
            "exports": tuple(sorted(function.name for function in unit.function_defs if not function.is_static)),
            "entry": any(function.name in {"main", "btrc_main"} for function in unit.function_defs),
            "helpers": helpers,
            "sources": tuple(sorted(consulted - {CompilationGroups.PROGRAM})),
            "declaration_roots": self._declaration_roots[group],
            "hosted": tuple(hosted),
        }
