"""Decode native header semantics without erasing qualifiers or ownership."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import stat
import subprocess
import tempfile
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, replace
from typing import ClassVar

from ..abi.native_generated import (
    NativeAlias,
    NativeArrayType,
    NativeBuiltin,
    NativeConstant,
    NativeCxxClass,
    NativeCxxMethod,
    NativeEnumType,
    NativeField,
    NativeFunction,
    NativeFunctionType,
    NativeGlobal,
    NativeHeader,
    NativeJavaArray,
    NativeJavaClass,
    NativeJavaField,
    NativeJavaMethod,
    NativeJavaObject,
    NativeObjectiveCBlock,
    NativeObjectiveCInterface,
    NativeObjectiveCMethod,
    NativeObjectiveCObject,
    NativeParameterSemantics,
    NativePointer,
    NativePointerConstant,
    NativeQualifiedType,
    NativeQualifiers,
    NativeRecordDeclaration,
    NativeRecordLayout,
    NativeRecordType,
    NativeStringConstant,
    NativeTypedef,
)
from ..syntax.ast import generated as ast
from .native.c import CNativeImporter
from .native.callbacks import NativeCallbackImporter
from .native.com import ComNativeImporter
from .native.cpp import CppNativeImporter
from .native.java import JavaNativeImporter
from .native.models import (
    NativeHeaderSource,
    NativeImportError,
)
from .native.objc import ObjcNativeImporter
from .native.state import NativeBindingState
from .native.types import NativeTypeImporter
from .packages import IncludeResolutionError, NativeLinkPlan


class NativeToolEnvironment:
    """The environment variables a native cache identity depends on.

    Identities already hold the effective compiler and linker arguments that
    the driver and its wrapper expanded under the current environment, so a
    variable that only steers a driver or wrapper reaches the key through
    them. What remains are variables a front end, assembler, linker or loader
    reads itself, and the shell variables that change what a wrapper script
    runs. A shell's PWD, SHLVL or prompt cannot change a result and must not
    force every header and unit to be read again. The native header reader
    applies the same policy (NativeToolEnvironment in
    tools/NativeHeaderReader.cpp).
    """

    # Per-shell scratch locations: where tools write, never what they produce.
    SCRATCH: ClassVar[frozenset[str]] = frozenset({"TMPDIR", "TMP", "TEMP", "TEMPDIR", "NIX_BUILD_TOP"})
    PREFIXES: ClassVar[tuple[str, ...]] = (
        "NIX_",
        "CLANG_",
        "LLVM_",
        "CC_",
        "CCC_",
        "LD_",
        "DYLD_",
        "RC_",
        "GCC_",
        "BASH_FUNC_",
    )
    SUFFIXES: ClassVar[tuple[str, ...]] = ("_DEPLOYMENT_TARGET", "_INCLUDE_PATH")
    NAMES: ClassVar[frozenset[str]] = frozenset(
        {
            "CPATH",
            "LIBRARY_PATH",
            "COMPILER_PATH",
            "SDKROOT",
            "DEVELOPER_DIR",
            "SOURCE_DATE_EPOCH",
            "ZERO_AR_DATE",
            "AS_SECURE_LOG_FILE",
            "BASH_ENV",
            "ENV",
            "SHELLOPTS",
            "BASHOPTS",
            "BASH_XTRACEFD",
            "BASH_COMPAT",
            "POSIXLY_CORRECT",
            "GLOBIGNORE",
            "CDPATH",
        }
    )

    @classmethod
    def relevant(cls, name: str) -> bool:
        if name in cls.SCRATCH:
            return False
        return name.startswith(cls.PREFIXES) or name.endswith(cls.SUFFIXES) or name in cls.NAMES

    @classmethod
    def view(cls, environment: Mapping[str, str]) -> dict[str, str]:
        """The part of `environment` an identity keys on."""
        return {name: value for name, value in environment.items() if cls.relevant(name)}


class NativeSysroot:
    """Validate one target row's native sysroot from files alone.

    The process that starts a compile resolves the path; a compiler never runs
    a toolchain to discover it. The identity digests the file that names the
    SDK's version, so a different SDK at the same path is a different import.
    """

    def __init__(self, row, path: str) -> None:
        self.row = row
        self.path = path

    def _fail(self, reason: str) -> None:
        raise IncludeResolutionError(
            f"native imports require a valid {self.row.sysroot_kind} sysroot for {self.row.label}: {reason}"
        )

    @staticmethod
    def _version(text: str) -> tuple[int, ...] | None:
        parts = text.split(".")
        return tuple(int(part) for part in parts) if all(part.isdigit() for part in parts) else None

    def _read(self, relative: str) -> bytes:
        try:
            with open(os.path.join(self.path, relative), "rb") as handle:
                return handle.read()
        except OSError:
            self._fail(f"{relative} is missing")
        raise AssertionError("unreachable")

    def validate(self) -> str:
        """The sysroot's 64-hex identity, or an error naming what is wrong."""

        if not os.path.isdir(self.path):
            raise IncludeResolutionError("native imports require an explicit available BTRC_NATIVE_SYSROOT")
        kind = self.row.sysroot_kind
        if kind == "none":
            return ""
        if kind == "xcrun":
            identity_file = "SDKSettings.json"
            settings = self._read(identity_file)
            try:
                decoded = json.loads(settings)
            except ValueError:
                self._fail(f"{identity_file} is not JSON")
            canonical = decoded.get("CanonicalName") if isinstance(decoded, dict) else None
            version = decoded.get("Version") if isinstance(decoded, dict) else None
            if not isinstance(canonical, str) or not canonical.startswith(self.row.sysroot_name):
                self._fail(f"its CanonicalName is not a {self.row.sysroot_name} SDK")
            found = self._version(version) if isinstance(version, str) else None
            minimum = self._version(self.row.minimum_version)
            if found is None or minimum is None or found < minimum:
                self._fail(f"its Version is older than {self.row.minimum_version}")
            content = settings
        elif kind == "ndk":
            identity_file = "usr/include/android/api-level.h"
            content = self._read(identity_file)
            library = os.path.join(
                self.path, "usr", "lib", f"{self.row.architecture}-linux-android", self.row.minimum_version
            )
            if not os.path.isdir(library):
                self._fail(f"usr/lib/{self.row.architecture}-linux-android/{self.row.minimum_version} is missing")
        elif kind == "zig-mingw":
            self._read("include/any-windows-any/windows.h")
            identity_file = "include/any-windows-any/_mingw_mac.h"
            content = self._read(identity_file)
        elif kind == "emscripten":
            # Emscripten's cache sysroot: its libc headers, and the generated
            # header that carries the SDK's version.
            self._read("include/emscripten.h")
            identity_file = "include/emscripten/version.h"
            content = self._read(identity_file)
        else:
            self._fail("this sysroot kind is validated only on its runner")
        digest = hashlib.sha256()
        digest.update(f"{kind}\0{identity_file}\0".encode())
        digest.update(content)
        return digest.hexdigest()


@dataclass(frozen=True)
class NativeHeaderRead:
    """A bounded process result, independent of declaration/diagnostic ordering."""

    arguments: tuple[str, ...]
    members: tuple[int, ...]
    payload: str | None = None
    cache_directory: str = ""
    cached_response: dict | None = None
    MAX_READS: ClassVar[int] = 4
    WAVE_BYTES: ClassVar[int] = 128 * 1024 * 1024
    STREAM_BYTES: ClassVar[int] = 8 * 1024 * 1024

    @property
    def allowance(self):
        return (len(self.members) + 1) * self.STREAM_BYTES

    @property
    def timeout(self):
        """Seconds the reader process may run: five minutes per selection it reads.

        This bounds a hung reader, not a slow one. A read that takes seconds on
        an idle hosted macOS runner took over two minutes there while the suite
        loaded its three cores, and the old minute per selection failed it.
        btrc's FeNativeHeaderRead uses the same budget.
        """
        return 300 * len(self.members)

    @staticmethod
    def failure(diagnostic, ending):
        """The reader's own stderr, then how its process ended.

        btrc's FeNativeHeaderProcess.failure reports the same text. A reader
        that timed out or was killed often leaves only an unrelated warning on
        stderr, which alone reads as the cause.
        """
        diagnostic = diagnostic.strip()
        return NativeImportError(f"{diagnostic}\n{ending}" if diagnostic else ending)

    def read(self, environment):
        if self.cache_directory:
            cached = NativeHeaderSession.response(self)
            if cached is not None:
                return cached
            request = {
                "schema": "btrc.native-read.v1",
                "cache_directory": self.cache_directory,
                "arguments": list(self.arguments[1:]),
                "input": self.payload,
                "output_limit": len(self.members) * self.STREAM_BYTES,
            }
            encoded = json.dumps(request)
            if len(encoded.encode("utf-8")) <= self.STREAM_BYTES:
                return NativeHeaderRead((self.arguments[0], "--cached-native-read=-"), self.members, encoded).read(
                    environment
                )
        # File-backed capture bounds resident response storage before decoding.
        # Preserve each selection's allowance, including large standalone groups.
        with (
            tempfile.TemporaryFile() as output,
            tempfile.TemporaryFile() as errors,
            subprocess.Popen(
                self.arguments,
                stdin=subprocess.PIPE,
                stdout=output,
                stderr=errors,
                env=environment,
                start_new_session=os.name == "posix",
            ) as process,
        ):
            timed_out = False
            try:
                process.communicate(
                    None if self.payload is None else self.payload.encode("utf-8"),
                    timeout=self.timeout,
                )
            except BaseException as interruption:
                try:
                    if os.name == "posix":
                        os.killpg(process.pid, signal.SIGKILL)
                    else:
                        process.kill()
                except ProcessLookupError:
                    pass
                process.wait()
                if not isinstance(interruption, subprocess.TimeoutExpired):
                    raise
                timed_out = True
            if output.tell() > len(self.members) * self.STREAM_BYTES or errors.tell() > self.STREAM_BYTES:
                raise NativeImportError("native header reader output exceeds capture allowance")
            errors.seek(0)
            # Only a failure reports stderr; a timeout can cut a character.
            diagnostic = errors.read().decode("utf-8", errors="replace")
            if timed_out:
                raise self.failure(diagnostic, f"native header reader timed out after {self.timeout} s")
            if process.returncode < 0:
                raise self.failure(diagnostic, f"native header reader was terminated by signal {-process.returncode}")
            if process.returncode:
                raise self.failure(diagnostic, f"native header reader exited with status {process.returncode}")
            output.seek(0)
            source = output.read().decode("utf-8")
            if "\0" in source:
                raise NativeImportError("native header reader output contains NUL")
            return source


class NativeHeaderSession:
    """One shared validation session; workers and semantics retain their ordering."""

    @classmethod
    def prepare(cls, requests, environment):
        if not requests or os.name != "posix":
            return {}
        directory = environment.get("BTRC_CACHE_DIR") or os.path.join(environment.get("HOME", ""), ".cache", "btrc")
        if not os.path.isabs(directory):
            return {}
        directory = os.path.join(directory, "native-headers-v1")
        payload = json.dumps(
            {
                "schema": "btrc.native-session-requests.v1",
                "compact": True,
                "cache_directory": directory,
                "groups": [
                    {
                        "id": str(request.members[0]),
                        "arguments": list(request.arguments[1:]),
                        "input": request.payload,
                        "output_limit": len(request.members) * request.STREAM_BYTES,
                    }
                    for request in requests
                ],
            }
        )
        if len(payload.encode("utf-8")) > NativeHeaderRead.STREAM_BYTES:
            return {}
        try:
            text = NativeHeaderRead((requests[0].arguments[0], "--prepare-native-session=-"), (0,), payload).read(
                environment
            )
            reply = json.loads(text)
            if (
                not isinstance(reply, dict)
                or reply.get("schema") != "btrc.native-session-prepared.v1"
                or reply.get("runtime_stable") is not True
            ):
                return {}
            if reply.get("launcher") != requests[0].arguments[0] or reply.get("eligible_launcher") is not True:
                return {}
            groups = reply.get("groups")
            if not isinstance(groups, list) or len(groups) != len(requests):
                return {}
            prepared = {}
            for request, group in zip(requests, groups, strict=True):
                if not isinstance(group, dict) or group.get("id") != str(request.members[0]):
                    return {}
                if group.get("prepared") is not True or group.get("cache_eligible") is not True:
                    continue
                prepared[request.members[0]] = replace(
                    request,
                    cache_directory=directory,
                    cached_response=group.get("response") if group.get("cache_hit") is True else None,
                )
            return prepared
        except OSError, UnicodeError, ValueError, subprocess.TimeoutExpired:
            return {}

    @staticmethod
    def _stream(directory, descriptor, limit):
        if not isinstance(descriptor, dict):
            return None
        digest, size = descriptor.get("sha256"), descriptor.get("bytes")
        if (
            not isinstance(digest, str)
            or not re.fullmatch("[0-9a-f]{64}", digest)
            or type(size) is not int
            or not 0 <= size <= limit
        ):
            return None
        path = os.path.join(directory, "blob-" + digest)
        if descriptor.get("path") != path:
            return None
        fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as source:
            before = os.fstat(source.fileno())
            if (
                not stat.S_ISREG(before.st_mode)
                or before.st_uid != os.geteuid()
                or stat.S_IMODE(before.st_mode) != 0o600
                or before.st_nlink != 1
                or before.st_size != size
            ):
                return None
            data = source.read(size + 1)
            after = os.fstat(source.fileno())
        fields = (
            "st_dev",
            "st_ino",
            "st_mode",
            "st_uid",
            "st_gid",
            "st_nlink",
            "st_size",
            "st_mtime_ns",
            "st_ctime_ns",
        )
        if (
            any(getattr(before, field) != getattr(after, field) for field in fields)
            or len(data) != size
            or hashlib.sha256(data).hexdigest() != digest
        ):
            return None
        return data.decode("utf-8")

    @classmethod
    def response(cls, request):
        if not isinstance(request.cached_response, dict):
            return None
        try:
            errors = cls._stream(request.cache_directory, request.cached_response.get("stderr"), request.STREAM_BYTES)
            if errors is None:
                return None
            output = cls._stream(
                request.cache_directory,
                request.cached_response.get("stdout"),
                len(request.members) * request.STREAM_BYTES,
            )
            return output if output is not None and "\0" not in output else None
        except OSError, UnicodeError, ValueError:
            return None


class NativeHeaderDescriptions:
    """The header reader's committed answers, for compiles without a reader.

    Each package keeps btrc.headers beside its btrc.toml: one entry per typed
    header binding, target triple and reader argument list, holding the
    reader's semantics document. An entry answers a read only while its header
    text (line endings aside) hashes the same and the compile would pass the
    same arguments, spelled relative to the package root with the sysroot as
    ${sysroot}. `python3 -m src.compiler.codegen.main native-headers` writes the
    files on a host with a reader; `native-headers-check` regenerates and diffs
    them. The self-hosted compiler's FeNativeHeaderDescriptions reads them
    the same way.
    """

    FILENAME: ClassVar[str] = "btrc.headers"
    SCHEMA: ClassVar[str] = "btrc.native-headers.v1"
    SYSROOT: ClassVar[str] = "${sysroot}"

    def __init__(self):
        self._files: dict[str, list[dict]] = {}

    @staticmethod
    def slashes(path: str) -> str:
        return path.replace("\\", "/")

    @classmethod
    def relative(cls, path: str, root: str) -> str:
        return cls.slashes(path).replace(cls.slashes(root).rstrip("/") + "/", "")

    @classmethod
    def arguments(cls, arguments, root: str, sysroot: str) -> list[str]:
        """The reader's arguments after its own path, independent of the checkout and sysroot."""
        result = []
        for argument in arguments:
            text = cls.slashes(argument)
            if sysroot:
                text = text.replace(cls.slashes(sysroot), cls.SYSROOT)
            result.append(cls.relative(text, root))
        return result

    @staticmethod
    def header_digest(path: str) -> str:
        with open(path, "rb") as stream:
            text = stream.read().decode("utf-8", errors="surrogateescape").replace("\r\n", "\n")
        return hashlib.sha256(text.encode("utf-8", errors="surrogateescape")).hexdigest()

    def entries(self, root: str) -> list[dict]:
        if root not in self._files:
            path = os.path.join(root, self.FILENAME)
            entries = []
            if os.path.isfile(path):
                with open(path, encoding="utf-8") as stream:
                    document = json.load(stream)
                if not isinstance(document, dict) or document.get("schema") != self.SCHEMA:
                    raise NativeImportError(f"{path}: expected a {self.SCHEMA} document")
                entries = document.get("entries")
                if not isinstance(entries, list):
                    raise NativeImportError(f"{path}: entries must be a list")
            self._files[root] = entries
        return self._files[root]

    @classmethod
    def missing(cls, target: str) -> str:
        return (
            f"typed header imports for {target} need BTRC_NATIVE_HEADER_READER or a {cls.FILENAME} entry "
            "(make native-headers)"
        )

    def semantics(self, binding, root: str, target: str, arguments: list[str]) -> str | None:
        """The recorded answer; None when no entry names this module and target."""
        module = self.relative(binding.module, root)
        digest = self.header_digest(binding.header)
        stale = False
        for entry in self.entries(root):
            if entry.get("module") != module or entry.get("target") != target:
                continue
            if entry.get("header") == digest and entry.get("arguments") == arguments:
                return entry["semantics"]
            stale = True
        if stale:
            raise NativeImportError(
                f"{self.FILENAME} does not match this header or its arguments for {target}; "
                "regenerate it with a header reader (make native-headers) or set BTRC_NATIVE_HEADER_READER"
            )
        return None


@dataclass(frozen=True)
class NativeImportResolution:
    """Validated declarations and identity of the native inputs actually consumed."""

    declarations: tuple
    cache_identity: str | None
    # NativeSysroot's identity of the sysroot the headers were read through,
    # which the link plan records (platform-target-contract.md section 4.1).
    sysroot_identity: str = ""


class NativeDeclarationImporter:
    """Import selected C declarations into the normal typed compiler pipeline.

    Compatible C values retain their SDK spelling. Checked resources and
    Objective-C objects use normal managed cleanup through generated adapters.
    """

    # Per-shell scratch locations and btrc's own phase-timing switch: the
    # reader keys its cached responses by its environment and reads neither,
    # so it runs without them, as the native plan runs it.
    SCRATCH_ENVIRONMENT: ClassVar[frozenset[str]] = frozenset(
        {"TMPDIR", "TMP", "TEMP", "TEMPDIR", "NIX_BUILD_TOP", "BTRC_TIMING"}
    )

    def __init__(self):
        self._state = NativeBindingState()
        self._types = NativeTypeImporter(self._state)
        callbacks = NativeCallbackImporter(self._state, self._types)
        self._com = ComNativeImporter(self._state, self._types)
        self._cpp = CppNativeImporter(self._state, self._types)
        self._java = JavaNativeImporter(self._state, self._types)
        self._objc = ObjcNativeImporter(self._state, self._types, callbacks)
        self._c = CNativeImporter(self._state, self._types, callbacks, self._com, self._objc)

    @staticmethod
    def _reader_identity(reader: str) -> tuple[str, str] | None:
        """An uninspectable optional cache identity must not prevent SDK use."""
        try:
            path = shutil.which(reader)
            if path is None:
                return None
            with open(path, "rb") as stream:
                return os.path.realpath(path), hashlib.file_digest(stream, "sha256").hexdigest()
        except OSError:
            return None

    def resolve(self, plan: NativeLinkPlan, *, use_cache: bool = False) -> NativeImportResolution:
        if not plan.bindings:
            return NativeImportResolution((), None)
        self._state.callback_operations = {
            operation
            for binding in plan.bindings
            for callback in binding.callbacks
            for operation in (
                (callback.slot_getter, callback.action_setter, callback.action_getter, *callback.methods)
                if callback.slot_getter
                else (*callback.methods, *callback.overrides)
                if callback.lifetime == "instantiated"
                else (callback.unregister,)
            )
            # Scoped admission preserves outbound instance dispatch. Unsupported
            # class overrides stay hidden until the scoped constructor rejects them.
            if operation
            and not (callback.super_admission and operation.startswith("-[") and operation in callback.overrides)
            and (callback.lifetime != "instantiated" or operation != callback.parameter.rsplit(".", 1)[0])
        }
        for binding in plan.bindings:
            for callback in binding.callbacks:
                if callback.realtime is not None:
                    self._state.callback_operations.update(
                        parameter.split(".", 1)[0] for _, parameter in callback.realtime.operations
                    )
        # Generated COM adapters count their claims and check their apartment
        # through Library.COM's COM.h (native-interop-ownership.md section 2.4).
        self._state.com_runtime = any(
            candidate.package == self.COM_RUNTIME_PACKAGE
            and candidate.language == "c"
            and os.path.basename(candidate.header) == "COM.h"
            for candidate in plan.bindings
        )
        reader = os.environ.get("BTRC_NATIVE_HEADER_READER")
        row = plan.target.row
        # The reader reads for the row BTRC_NATIVE_TARGET names (or one of its
        # aliases; it always receives the row's canonical cc1 triple). Without
        # a reader for this row, each package's btrc.headers answers the reads.
        configured = bool(reader) and os.environ.get("BTRC_NATIVE_TARGET", "") in (row.triple, *row.triple_aliases)
        reader_identity = (
            self._reader_identity(reader) if configured else ("described", NativeHeaderDescriptions.SCHEMA)
        )
        environment = {name: value for name, value in os.environ.items() if name not in self.SCRATCH_ENVIRONMENT}
        fingerprint = hashlib.sha256(b"btrc-native-resolution-v3\0")
        fingerprint.update(
            json.dumps(
                {"reader": reader_identity, "environment": NativeToolEnvironment.view(environment)},
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8", errors="surrogatepass")
        )
        self._state.pointer_bits = row.sizeof_pointer * 8
        target = row.triple
        if configured:
            sysroot = os.environ.get("BTRC_NATIVE_SYSROOT", "")
            sysroot_identity = NativeSysroot(row, sysroot).validate()
            reads = self._read_headers(plan, reader, target, sysroot, environment, use_cache=use_cache)
        else:
            sysroot_identity = ""
            missing = f"native imports for {row.label} require BTRC_NATIVE_TARGET {row.triple}" if reader else None
            reads = self._described_headers(plan, target, missing)
        fingerprint.update(f"sysroot\0{sysroot_identity}\0".encode())
        for binding, arguments, semantics in reads:
            self._state.borrows = set(binding.read_only_borrows)
            self._state.realtime = set(binding.realtime_safe)
            self._state.callbacks = {callback.parameter: callback for callback in binding.callbacks}
            self._state.error_outputs = set(binding.error_outputs)
            self._state.main_thread_globals = set(binding.main_thread_globals)
            self._state.static_globals = set(binding.static_globals)
            self._state.resource_parameters = dict(binding.resource_parameters)
            self._state.resource_results = dict(binding.resource_results)
            self._state.owned_outputs = dict(binding.owned_outputs)
            self._state.owned_output_statuses = dict(binding.owned_output_statuses)
            self._state.status_results = dict(binding.status_results)
            self._state.copied_outputs = dict(binding.copied_outputs)
            # A binding with COM interfaces never aggregates: no call may pass pUnkOuter.
            self._state.com_binding = any(resource.ownership == "com" for resource in binding.resources)
            self._state.initializers = {value.function: value for value in binding.initializers}
            self._state.resource_initializers = {value.resource: value for value in binding.initializers}
            self._state.copied_inputs = {
                parameter: (owner, length) for parameter, owner, length in binding.copied_inputs
            }
            self._state.attached_resources = set()
            self._state.copied_results = {
                function: (kind, owner, length, arguments)
                for function, kind, owner, length, arguments in binding.copied_results
            }
            self._state.owned_output_resources = dict(binding.owned_output_resources)
            self._state.variadic_calls = {shape.parameter: shape for shape in binding.variadic_calls}
            self._state.output_offsets = {
                key: (input, length, field) for key, input, length, field in binding.output_offsets
            }
            self._state.origin = NativeHeaderSource(binding.module, binding.header, language=binding.language)
            try:
                header = NativeHeaderCodec().decode(semantics, expected_target=target)
                # Fresh extraction or validated SDK reuse supplies the exact
                # semantic dependency closure consumed by this frontend.
                # Binding ownership/callback facts are not in the linker plan.
                encoded = json.dumps(
                    {"binding": asdict(binding), "arguments": arguments, "semantics": asdict(header)},
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode("utf-8", errors="surrogatepass")
                fingerprint.update(len(encoded).to_bytes(8, "big"))
                fingerprint.update(encoded)
                self._state.callback_exports = {declaration.name: declaration for declaration in header.exports}
                self._state.binding_operations = set()
                self._state.unmanaged_handles = {}
                if binding.language == "c++":
                    self._cpp.import_cxx_binding(binding, header)
                    continue
                self._c.prepare_resources(binding, header)
                self._c.prepare_unmanaged_handles(binding, header)
                self._c.prepare_resource_conversions(binding, header)
                self._objc.merge_interfaces(header.interfaces)
                self._state.layouts = {record.identity: record for record in header.records}
                self._state.binding_layouts.setdefault(binding.module, {}).update(self._state.layouts)
                self._c.prepare_record_fields(binding)
                self._c.prepare_string_views(binding)
                for record in header.records:
                    identity = self._types.layout_identity(record)
                    previous = self._state.layout_identities.setdefault(record.identity, identity)
                    if previous != identity:
                        raise NativeImportError(f"conflicting native layout {record.name!r}")
                for declaration in header.exports:
                    self._c.import_declaration(declaration)
                self._c.project_realtime_callbacks(binding)
                self._c.project_callback_tables(binding)
                self._com.project_com_interfaces(binding)
                self._c.project_dispatch_tables(binding)
                self._com.project_com_sinks(binding)
                self._c.project_record_snapshots(binding)
                if self._state.status_results:
                    raise NativeImportError("status-results names an unknown dispatched method")
                if self._state.copied_outputs:
                    raise NativeImportError("copied-outputs names an unknown dispatched method parameter")
                if self._state.error_outputs:
                    raise NativeImportError(
                        f"error-outputs names an unknown Objective-C method parameter: {sorted(self._state.error_outputs)[0]}"
                    )
                if self._state.variadic_calls:
                    raise NativeImportError("variadic-calls names an unknown function or parameter")
                if self._state.borrows:
                    raise NativeImportError(
                        f"read-only-borrows names unknown function parameter: {sorted(self._state.borrows)[0]}"
                    )
                if self._state.realtime:
                    raise NativeImportError(
                        f"realtime-safe names a non-function declaration: {sorted(self._state.realtime)[0]}"
                    )
                if (
                    self._state.owned_results
                    or self._state.resource_borrows
                    or self._state.borrowed_results
                    or self._state.owned_outputs
                    or self._state.output_offsets
                ):
                    raise NativeImportError("resource ownership names an unknown or non-resource result/parameter")
                if self._state.callbacks:
                    raise NativeImportError(
                        f"callbacks names an unknown function parameter: {next(iter(self._state.callbacks))}"
                    )
                if self._state.main_thread_globals:
                    raise NativeImportError("main-thread-globals names a non-object-global declaration")
                if self._state.static_globals:
                    raise NativeImportError("static-globals names a non-resource-global declaration")
                if self._state.resource_parameters or self._state.resource_results:
                    raise NativeImportError("resource projections name an unknown native position")
                if self._state.copied_results:
                    raise NativeImportError("copied-results names an unknown or non-function result")
                if self._state.initializers:
                    raise NativeImportError("initializers names an unknown or non-function declaration")
                if self._state.copied_inputs:
                    raise NativeImportError("copied-inputs names an unknown SDK setter")
                if self._state.string_views.keys() - self._state.used_string_views:
                    raise NativeImportError("string-views requires a mapped C one-shot callback argument")
            except (OSError, subprocess.TimeoutExpired, NativeImportError) as error:
                raise IncludeResolutionError(f"{binding.module}: {error}") from error
        java_bindings = tuple(binding for binding in plan.bindings if binding.language == "java")
        java_identity = (
            self._import_java_bindings(plan, java_bindings, target, environment, fingerprint) if java_bindings else None
        )
        try:
            if any(name in self._state.resource_operations for _, name in self._state.declarations):
                raise NativeImportError("resource lifetime operations are reserved across native bindings")
            for handle in sorted(self._state.unmanaged_owners):
                for (origin, name), declaration in self._state.declarations.items():
                    if name == handle and getattr(declaration.source_file, "resource", None) is not None:
                        raise NativeImportError(f"unmanaged handle '{handle}' is a managed resource in {origin}")
            self._c.project_record_inputs(plan)
            self._types.coalesce()
            # One handle has one release program-wide; every import of its
            # typedef carries the mark the analyzer admits calls by.
            for (_, name), declaration in self._state.declarations.items():
                if name in self._state.unmanaged_owners and isinstance(declaration, ast.TypedefDecl):
                    declaration.source_file.unmanaged_release = self._state.unmanaged_owners[name][0]
            self._objc.validate_selector_storage()
        except NativeImportError as error:
            raise IncludeResolutionError(str(error)) from error
        identity = (
            fingerprint.hexdigest()
            if reader_identity is not None
            and (not configured or self._reader_identity(reader) == reader_identity)
            and (
                not java_bindings
                or (
                    java_identity is not None
                    and self._reader_identity(os.environ.get("BTRC_JAVA_CLASS_READER", "")) == java_identity
                )
            )
            else None
        )
        return NativeImportResolution(
            (*self._state.declarations.values(), *self._state.input_classes), identity, sysroot_identity
        )

    @staticmethod
    def _reader_group(arguments):
        boundary = arguments.index("--")
        return (
            *(
                arg
                for arg in arguments[:boundary]
                if not arg.startswith(("--symbol=", "--record-path=", "--record-value="))
            ),
            *arguments[boundary:],
        )

    @staticmethod
    def _reader_selection(arguments, identity):
        options = arguments[: arguments.index("--")]
        return {
            "id": identity,
            **{
                name: [arg.removeprefix(prefix) for arg in options if arg.startswith(prefix)]
                for name, prefix in (
                    ("symbols", "--symbol="),
                    ("record_paths", "--record-path="),
                    ("record_values", "--record-value="),
                )
            },
        }

    def _header_request(self, key, members, commands):
        if len(members) == 1:
            return NativeHeaderRead(tuple(commands[members[0]]), tuple(members))
        payload = {
            "schema": "btrc.native-requests.v1",
            "requests": [self._reader_selection(commands[member], str(pos)) for pos, member in enumerate(members)],
        }
        return NativeHeaderRead((key[0], "--batch=-", *key[1:]), tuple(members), json.dumps(payload))

    def _read_headers(self, plan, reader, target, sysroot, environment, *, use_cache=False):
        """Dispatch bounded independent reads, consuming semantics in binding order."""
        # Java bindings read class files through their own reader, never this session.
        bindings = tuple(binding for binding in plan.bindings if binding.language != "java")
        commands = []
        groups = {}
        for index, binding in enumerate(bindings):
            try:
                arguments = self._reader_arguments(binding, plan, reader, target, sysroot)
            except (OSError, subprocess.TimeoutExpired, NativeImportError) as error:
                raise IncludeResolutionError(f"{binding.module}: {error}") from error
            commands.append(arguments)
            groups.setdefault(self._reader_group(arguments), []).append(index)
        prepared = (
            NativeHeaderSession.prepare(
                [self._header_request(key, members, commands) for key, members in groups.items()], environment
            )
            if use_cache
            else {}
        )
        responses = {}
        pending = {}
        for index, binding in enumerate(bindings):
            arguments = commands[index]
            try:
                if index not in responses:
                    if index not in pending:
                        requests = []
                        selected = set()
                        allowance = 0
                        for candidate in range(index, len(commands)):
                            if candidate in pending or candidate in responses or candidate in selected:
                                continue
                            key = self._reader_group(commands[candidate])
                            request = prepared.get(candidate) or self._header_request(key, groups[key], commands)
                            if requests and (
                                len(requests) == NativeHeaderRead.MAX_READS
                                or allowance + request.allowance > NativeHeaderRead.WAVE_BYTES
                            ):
                                break
                            requests.append(request)
                            selected.update(request.members)
                            allowance += request.allowance
                        # All workers finish before the compiler resumes semantics.
                        # Futures retain failures until their declaration is reached.
                        with ThreadPoolExecutor(max_workers=NativeHeaderRead.MAX_READS) as pool:
                            for request in requests:
                                future = pool.submit(request.read, environment)
                                for member in request.members:
                                    pending[member] = future
                    members = groups[self._reader_group(arguments)]
                    future = pending[index]
                    for member in members:
                        del pending[member]
                    source = future.result()
                    if len(members) == 1:
                        responses[index] = (source, ())
                    else:
                        identities = [str(pos) for pos in range(len(members))]
                        responses.update(
                            zip(members, NativeHeaderCodec().decode_batch(source, identities), strict=True)
                        )
                source, errors = responses.pop(index)
                if errors:
                    raise NativeImportError("\n".join(f"error: {error}" for error in errors))
            except (OSError, UnicodeError, subprocess.TimeoutExpired, NativeImportError) as error:
                raise IncludeResolutionError(f"{binding.module}: {error}") from error
            yield binding, arguments, source

    def _described_headers(self, plan, target, missing):
        """Answer each header read from the owning package's btrc.headers, in binding order.

        `missing` is the error for a read no entry answers when a reader is
        set for another target; without one, the error names the file."""
        descriptions = NativeHeaderDescriptions()
        roots = {package.name: package.root for package in plan.packages}
        for binding in plan.bindings:
            if binding.language == "java":
                continue
            root = roots[binding.package]
            try:
                command = self._reader_arguments(binding, plan, "", target, NativeHeaderDescriptions.SYSROOT)
                arguments = NativeHeaderDescriptions.arguments(command[1:], root, "")
                semantics = descriptions.semantics(binding, root, target, arguments)
            except (OSError, ValueError, NativeImportError) as error:
                raise IncludeResolutionError(f"{binding.module}: {error}") from error
            if semantics is None:
                if missing:
                    raise IncludeResolutionError(missing)
                raise IncludeResolutionError(f"{binding.module}: {NativeHeaderDescriptions.missing(target)}")
            yield binding, arguments, semantics

    def _reader_arguments(self, binding, plan, reader, target, sysroot):
        if binding.language not in ("c", "objective-c", "c++"):
            raise IncludeResolutionError(f"{binding.module}: Objective-C++ call adapters are not implemented")
        # C++ resources select their methods (including explicit zero-argument
        # selectors) beside the class; by-value records are read as scalar layouts.
        cxx_symbols = (
            [f"{resource.name}::{method}" for resource in binding.resources for method in resource.methods]
            if binding.language == "c++"
            else []
        )
        arguments = [
            reader,
            *(f"--symbol={name}" for name in (*binding.symbols, *cxx_symbols)),
            *(f"--record-value={name}" for name in (binding.owned_records if binding.language == "c++" else ())),
            *(
                f"--record-path={path}"
                for path in sorted(
                    {
                        f"{snapshot.owner}.{path}"
                        for snapshot in binding.record_snapshots
                        for path in (
                            *[path for _, path in snapshot.fields],
                            *snapshot.byte_plane[1:],
                            *snapshot.guard[:1],
                            *[path for _, path in snapshot.strings],
                            *snapshot.byte_span[1:],
                        )
                    }
                    # A dispatched slot's path reads its table's layout without
                    # exporting the table itself.
                    | {
                        f"{resource.name}.{resource.dispatch.table}.{slot}"
                        for resource in binding.resources
                        if resource.dispatch is not None
                        for slot in (
                            *(slot for _, slot in resource.dispatch.methods),
                            *((resource.dispatch.release,) if resource.dispatch.release else ()),
                        )
                    }
                    # A COM interface's IUnknown slots are checked against its table.
                    | {
                        f"{resource.name}.lpVtbl.{slot}"
                        for resource in binding.resources
                        if resource.ownership == "com"
                        for slot in ("QueryInterface", "AddRef", "Release")
                    }
                )
            ),
            *(
                f"--pkg-config={name}"
                for name in sorted(
                    {
                        item.value
                        for item in plan.declarations
                        if item.kind == "pkg-config"
                        and item.selected_for(plan.target)
                        and not (
                            item.package != binding.package
                            and (binding.package.startswith("btrc_stdlib_") or item.package.startswith("btrc_stdlib_"))
                        )
                    }
                )
            ),
            binding.header,
            "--",
            "-x",
            binding.language,
            f"-std={binding.standard}",
            f"--target={target}",
            # The NDK sysroot is a whole sysroot: clang then searches its
            # usr/include and per-architecture headers itself.
            *((f"--sysroot={sysroot}",) if plan.target.row.sysroot_kind == "ndk" else ("-isysroot", sysroot)),
        ]
        if binding.language == "objective-c":
            if not plan.target.row.objective_c:
                raise IncludeResolutionError("Objective-C adapters require an Apple target")
            arguments.extend(("-fblocks", "-fobjc-arc"))
        if plan.target.operating_system == "linux":
            arguments.extend(("-isystem", os.path.join(sysroot, "usr", "include")))
        elif plan.target.operating_system == "windows":
            # A zig MinGW sysroot keeps the Windows SDK headers where its
            # validation found windows.h (NativeSysroot.validate).
            arguments.extend(("-isystem", os.path.join(sysroot, "include", "any-windows-any")))
        elif plan.target.operating_system == "web":
            # Emscripten's cache sysroot keeps its libc headers in include,
            # where its validation found emscripten.h.
            arguments.extend(("-isystem", os.path.join(sysroot, "include")))
        if binding.language == "c++":
            for directory in self._cxx_toolchain_includes(binding.standard, target, sysroot):
                arguments.extend(("-isystem", directory))
        binding_is_stdlib = binding.package.startswith("btrc_stdlib_")
        for declaration in plan.declarations:
            if not declaration.selected_for(plan.target):
                continue
            if declaration.package != binding.package and (
                binding_is_stdlib or declaration.package.startswith("btrc_stdlib_")
            ):
                continue
            if declaration.kind == "include-directory":
                arguments.extend(("-I", declaration.value))
            elif declaration.kind == "define":
                arguments.append(
                    f"-D{declaration.value}={declaration.detail}" if declaration.detail else f"-D{declaration.value}"
                )
        return arguments

    # The Library.Java binding whose JNI.h every generated Java adapter includes.
    JAVA_RUNTIME_PACKAGES: ClassVar[tuple[str, ...]] = ("btrc_stdlib_interop_java", "btrc_java_host")

    # The Library.Interop.COM binding whose COM.h every generated COM adapter calls.
    COM_RUNTIME_PACKAGE: ClassVar[str] = "btrc_stdlib_interop_com"

    def _import_java_bindings(self, plan, bindings, target, environment, fingerprint):
        """Read each Java binding's classes, then project them (native-interop-ownership.md 2.3).

        The Java class reader runs once per binding with the build target's
        triple, never through the header session or its cache. Its identity
        and each document enter the resolution fingerprint, so a C-only
        program's identity is unchanged. Every generated adapter calls JNI
        through Library.Java's JNI.h, which the program must import.
        """
        documents = []
        reader_identity = None
        for binding in bindings:
            try:
                reader = os.environ.get("BTRC_JAVA_CLASS_READER", "")
                if not reader:
                    raise NativeImportError("Java bindings require BTRC_JAVA_CLASS_READER")
                classpath = os.environ.get("BTRC_JAVA_CLASSPATH", "")
                if not classpath:
                    raise NativeImportError("Java bindings require BTRC_JAVA_CLASSPATH")
                runtime = next(
                    (
                        candidate
                        for candidate in plan.bindings
                        if candidate.package in self.JAVA_RUNTIME_PACKAGES
                        and candidate.language == "c"
                        and os.path.basename(candidate.header) == "JNI.h"
                    ),
                    None,
                )
                if runtime is None:
                    raise NativeImportError(
                        "Java bindings require import Library.Interop.Java.JavaVirtualMachine on Android or JavaHost.JavaVirtualMachine on desktop"
                    )
                arguments = (
                    reader,
                    f"--target={target}",
                    f"--classpath={classpath}",
                    *(f"--symbol={symbol}" for symbol in self._java_reader_symbols(binding)),
                )
                header = NativeHeaderCodec().decode(
                    NativeHeaderRead(arguments, (0,)).read(environment), expected_target=target
                )
            except (OSError, UnicodeError, subprocess.TimeoutExpired, NativeImportError) as error:
                raise IncludeResolutionError(f"{binding.module}: {error}") from error
            reader_identity = self._reader_identity(reader)
            encoded = json.dumps(
                {
                    "java_reader": reader_identity,
                    "binding": asdict(binding),
                    "arguments": arguments,
                    "semantics": asdict(header),
                },
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8", errors="surrogatepass")
            fingerprint.update(len(encoded).to_bytes(8, "big"))
            fingerprint.update(encoded)
            documents.append((binding, header, runtime.header))
        classes = {}
        self._state.java_arrays = {}
        executors = {options.class_name: options.executor for binding in bindings for options in binding.java_classes}
        for binding, header, jni in documents:
            self._state.origin = NativeHeaderSource(binding.module, jni, language="java")
            try:
                self._java.project_java_classes(header, classes)
            except NativeImportError as error:
                raise IncludeResolutionError(f"{binding.module}: {error}") from error
        for binding, _, jni in documents:
            self._state.origin = NativeHeaderSource(binding.module, jni, language="java")
            try:
                for options in binding.java_classes:
                    if options.weak:
                        self._java.project_java_weak(options.class_name, classes)
            except NativeImportError as error:
                raise IncludeResolutionError(f"{binding.module}: {error}") from error
        for binding, header, jni in documents:
            self._state.origin = NativeHeaderSource(binding.module, jni, language="java")
            try:
                self._java.project_java_members(header, classes, set(binding.symbols), executors)
            except NativeImportError as error:
                raise IncludeResolutionError(f"{binding.module}: {error}") from error
        for binding, header, jni in documents:
            self._state.origin = NativeHeaderSource(binding.module, jni, language="java")
            try:
                self._java.project_java_natives(binding, header, classes)
            except NativeImportError as error:
                raise IncludeResolutionError(f"{binding.module}: {error}") from error
        return reader_identity

    @staticmethod
    def _java_reader_symbols(binding):
        """The binding's symbols, then each natives method its registrations name, once each."""
        symbols = list(binding.symbols)
        for natives in binding.java_natives:
            for method in natives.methods:
                symbol = f"{natives.class_name}.{method}"
                if symbol not in symbols:
                    symbols.append(symbol)
        return symbols

    _CXX_TOOLCHAIN_INCLUDES: ClassVar[dict] = {}

    @classmethod
    def _cxx_toolchain_includes(cls, standard, target, sysroot):
        """The C++ standard library belongs to the adapter toolchain, not the SDK sysroot.

        The same compiler that later builds the generated C++ unit reports the
        directories it searches; the header reader must see identical headers.
        """
        # The reader is Clang-based; the C++ adapter toolchain must be a Clang
        # driver too so both see one standard library. BTRC_NATIVE_CXX names it.
        compiler = shlex.split(os.environ.get("BTRC_NATIVE_CXX", "") or "clang++")
        key = (tuple(compiler), standard, target, sysroot)
        if key in cls._CXX_TOOLCHAIN_INCLUDES:
            return cls._CXX_TOOLCHAIN_INCLUDES[key]
        probe = subprocess.run(
            [
                *compiler,
                "-x",
                "c++",
                f"-std={standard}",
                f"--target={target}",
                "-isysroot",
                sysroot,
                "-E",
                "-v",
                os.devnull,
            ],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        directories = []
        listing = False
        for line in probe.stderr.splitlines():
            if line.startswith("#include <...> search starts here:"):
                listing = True
                continue
            if line.startswith("End of search list."):
                break
            if listing and line.startswith(" ") and "(framework directory)" not in line:
                directories.append(line.strip())
        if probe.returncode or not directories:
            raise NativeImportError(
                f"C++ bindings require a Clang C++ driver reporting its include search list (BTRC_NATIVE_CXX={' '.join(compiler)})"
            )
        cls._CXX_TOOLCHAIN_INCLUDES[key] = tuple(directories)
        return cls._CXX_TOOLCHAIN_INCLUDES[key]


class NativeHeaderCodec:
    """Own the checked boundary from experimental Clang JSON to shared types."""

    SCHEMA = "btrc.native-declarations.v3"
    # The reader reports every calling convention by name; the importer, not
    # the codec, decides which ones it has qualified.
    _CONVENTION = re.compile(r"[a-z][a-z0-9_]*\Z")
    _QUALIFIERS = frozenset({"const", "volatile", "restrict", "nullability"})
    _DECIMAL = re.compile(r"(?:0|[1-9][0-9]*)\Z")
    _SIGNED_DECIMAL = re.compile(r"(?:0|-?[1-9][0-9]*)\Z")
    _NULLABILITY = frozenset({"unannotated", "nonnull", "nullable", "nullable_result", "unspecified"})
    _OWNERSHIP = frozenset(
        {"unspecified", "cf_retained", "cf_not_retained", "ns_retained", "ns_not_retained", "ns_autoreleased"}
    )

    @staticmethod
    def _unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise NativeImportError(f"duplicate native object key: {key}")
            result[key] = value
        return result

    @staticmethod
    def _layout_integer(value):
        if len(value) > 20 or (len(value) == 20 and value > "18446744073709551615"):
            raise NativeImportError("native layout exceeds uint64")
        return int(value)

    @staticmethod
    def _object(value, fields, optional=()):
        if not isinstance(value, dict) or not set(fields) <= set(value) or set(value) - set(fields) - set(optional):
            raise NativeImportError("native object fields do not match the semantic schema")
        return value

    @staticmethod
    def _text(value, *, empty=False):
        if not isinstance(value, str) or "\0" in value or (not empty and not value):
            raise NativeImportError("expected native text")
        return value

    @staticmethod
    def _boolean(value):
        if type(value) is not bool:
            raise NativeImportError("expected native boolean")
        return value

    @staticmethod
    def _integer(value):
        if type(value) is not int or not 0 <= value <= 2147483647:
            raise NativeImportError("expected nonnegative native int32")
        return value

    @classmethod
    def _decimal(cls, value, *, signed=False):
        if not isinstance(value, str) or (cls._SIGNED_DECIMAL if signed else cls._DECIMAL).fullmatch(value) is None:
            raise NativeImportError("expected canonical native decimal text")
        return value

    @staticmethod
    def _array(value):
        if not isinstance(value, list):
            raise NativeImportError("expected native array")
        return value

    @classmethod
    def _convention(cls, value):
        value = cls._text(value)
        if cls._CONVENTION.fullmatch(value) is None:
            raise NativeImportError(f"unsupported native calling convention spelling: {value}")
        return value

    @classmethod
    def _parameter_semantics(cls, value):
        cls._object(value, {"name", "cf_consumed", "ns_consumed", "no_escape"})
        return NativeParameterSemantics(
            name=cls._text(value["name"], empty=True),
            cf_consumed=cls._boolean(value["cf_consumed"]),
            ns_consumed=cls._boolean(value["ns_consumed"]),
            no_escape=cls._boolean(value["no_escape"]),
        )

    @staticmethod
    def _callback_signature(native):
        """The function a field's type points to, through aliases and qualifiers."""
        while isinstance(native, (NativeAlias, NativeQualifiedType)):
            native = native.underlying
        if not isinstance(native, NativePointer):
            return None
        pointee = native.pointee
        while isinstance(pointee, (NativeAlias, NativeQualifiedType)):
            pointee = pointee.underlying
        return pointee if isinstance(pointee, NativeFunctionType) else None

    @classmethod
    def _choice(cls, value, choices):
        value = cls._text(value)
        if value not in choices:
            raise NativeImportError(f"unsupported native semantic value: {value}")
        return value

    def decode_batch(self, source: str, identities: list[str]) -> tuple[tuple[str, tuple[str, ...]], ...]:
        """Validate transport before any binding consumes a result; errors stay scoped."""
        try:
            value = json.loads(source, object_pairs_hook=self._unique_object)
            self._object(value, {"schema", "results"})
            if value["schema"] != "btrc.native-responses.v1":
                raise NativeImportError("unsupported native batch schema")
            entries = self._array(value["results"])
            if len(entries) != len(identities) or len(set(identities)) != len(identities):
                raise NativeImportError("native batch result count does not match requests")
            results = []
            for identity, entry in zip(identities, entries, strict=True):
                self._object(entry, {"id", "errors", "document"})
                if self._text(entry["id"]) != identity:
                    raise NativeImportError("native batch result identity does not match request order")
                errors = tuple(self._text(error) for error in self._array(entry["errors"]))
                document = entry["document"]
                if (errors and document is not None) or (not errors and not isinstance(document, dict)):
                    raise NativeImportError("native batch result must contain either a document or errors")
                results.append(("" if errors else json.dumps(document, sort_keys=True, separators=(",", ":")), errors))
            return tuple(results)
        except (json.JSONDecodeError, RecursionError) as error:
            raise NativeImportError(f"invalid native batch document: {error}") from error

    def decode(self, source: str, *, expected_target: str | None = None) -> NativeHeader:
        try:
            value = json.loads(source, object_pairs_hook=self._unique_object)
            self._object(
                value,
                {"schema", "target", "clang", "big_endian", "character_bits", "declarations", "records"},
                {"interfaces"},
            )
            if value["schema"] != self.SCHEMA:
                raise NativeImportError("unsupported native header schema")
            target = self._text(value["target"])
            if expected_target is not None and target != expected_target:
                raise NativeImportError("native header target does not match the requested target")
            header = NativeHeader(
                target_triple=target,
                compiler_version=self._text(value["clang"]),
                big_endian=self._boolean(value["big_endian"]),
                character_bits=self._integer(value["character_bits"]),
                exports=[self._declaration(entry) for entry in self._array(value["declarations"])],
                records=[self._record(entry) for entry in self._array(value["records"])],
                interfaces=[self._interface(entry) for entry in self._array(value.get("interfaces", []))],
            )
            self._verify_interfaces(header.interfaces)
            if header.character_bits == 0:
                raise NativeImportError("native character width must be positive")
            names = [entry.name for entry in header.exports]
            identities = [record.identity for record in header.records]
            if len(set(names)) != len(names) or len(set(identities)) != len(identities):
                raise NativeImportError("duplicate native declaration or record identity")
            layouts = set(identities)
            for entry in header.exports:
                if isinstance(entry, NativeJavaClass):
                    continue
                native_type = (
                    entry.signature
                    if isinstance(entry, (NativeFunction, NativeObjectiveCMethod, NativeCxxMethod, NativeJavaMethod))
                    else entry.underlying
                    if isinstance(entry, NativeTypedef)
                    else entry.value_type
                    if isinstance(
                        entry,
                        (NativeConstant, NativeStringConstant, NativePointerConstant, NativeGlobal, NativeJavaField),
                    )
                    else entry.record_type
                )
                self._verify_layout_references(native_type, layouts)
            for record in header.records:
                for field in record.fields:
                    self._verify_layout_references(field.field_type, layouts)
            return header
        except (json.JSONDecodeError, RecursionError) as error:
            raise NativeImportError(f"invalid native header document: {error}") from error

    def _java_declaration(self, kind, value, position, native_type):
        """A class-file declaration: its identity is a JVM descriptor or smali member form."""
        if kind == "java_class":
            binary_name = self._text(value["binary_name"])
            super_name = value["super_name"]
            if super_name is not None:
                super_name = self._text(super_name)
            if (
                not isinstance(native_type, NativeJavaObject)
                or native_type.name != position["name"]
                or binary_name != native_type.binary_name
                or self._text(value["identity"]) != f"L{binary_name};"
            ):
                raise NativeImportError("Java class must match its own object type and descriptor")
            return NativeJavaClass(
                **position,
                identity=value["identity"],
                binary_name=binary_name,
                super_name=super_name,
                super_interfaces=[self._text(entry) for entry in self._array(value["super_interfaces"])],
                interface_class=self._boolean(value["interface_class"]),
                abstract_class=self._boolean(value["abstract_class"]),
                complete=self._boolean(value["complete"]),
            )
        owner = self._text(value["owner"])
        descriptor = self._text(value["descriptor"])
        if kind == "java_method":
            method_name = self._text(value["method_name"])
            constructor = self._boolean(value["constructor"])
            if (
                not isinstance(native_type, NativeFunctionType)
                or native_type.calling_convention != "java"
                or native_type.variadic
                or not descriptor.startswith("(")
                or position["name"] != f"{owner}.{method_name}{descriptor}"
                or self._text(value["identity"]) != f"L{owner.replace('.', '/')};->{method_name}{descriptor}"
                or constructor != (method_name == "<init>")
            ):
                raise NativeImportError("Java method must match its owner, descriptor and signature")
            return NativeJavaMethod(
                **position,
                identity=value["identity"],
                owner=owner,
                method_name=method_name,
                descriptor=descriptor,
                signature=native_type,
                static_member=self._boolean(value["static_member"]),
                constructor=constructor,
                native_method=self._boolean(value["native_method"]),
            )
        field_name = self._text(value["field_name"])
        if (
            isinstance(native_type, NativeFunctionType)
            or position["name"] != f"{owner}.{field_name}:{descriptor}"
            or self._text(value["identity"]) != f"L{owner.replace('.', '/')};->{field_name}:{descriptor}"
        ):
            raise NativeImportError("Java field must match its owner and descriptor")
        return NativeJavaField(
            **position,
            identity=value["identity"],
            owner=owner,
            field_name=field_name,
            descriptor=descriptor,
            value_type=native_type,
            static_member=self._boolean(value["static_member"]),
            read_only=self._boolean(value["read_only"]),
        )

    def _interface(self, value):
        self._object(value, {"name", "identity", "complete", "superclass"})
        result = NativeObjectiveCInterface(
            name=self._text(value["name"]),
            identity=self._text(value["identity"]),
            complete=self._boolean(value["complete"]),
            superclass=self._text(value["superclass"], empty=True),
        )
        if not result.complete and result.superclass:
            raise NativeImportError("incomplete Objective-C interface has a superclass")
        return result

    def _verify_interfaces(self, interfaces):
        by_identity = {entry.identity: entry for entry in interfaces}
        if len(by_identity) != len(interfaces) or len({entry.name for entry in interfaces}) != len(interfaces):
            raise NativeImportError("duplicate Objective-C interface name or identity")
        for entry in interfaces:
            visited = {entry.identity}
            parent = entry.superclass
            while parent:
                if parent not in by_identity:
                    raise NativeImportError("missing Objective-C superclass declaration")
                if parent in visited:
                    raise NativeImportError("cyclic Objective-C inheritance")
                visited.add(parent)
                ancestor = by_identity[parent]
                if not ancestor.complete:
                    raise NativeImportError("incomplete Objective-C superclass declaration")
                parent = ancestor.superclass

    def _type(self, value):
        if not isinstance(value, dict):
            raise NativeImportError("expected native type object")
        kind = self._text(value.get("kind"))
        fields = {
            "builtin": ({"name"}, {"bits", "alignment_bits", "signed"}),
            "pointer": ({"pointee"}, set()),
            "typedef": ({"name", "underlying"}, set()),
            "record": ({"name", "tag_name", "identity", "record_kind", "complete", "opaque"}, set()),
            "enum": ({"name", "identity", "underlying"}, set()),
            "function": ({"return_type", "parameters", "variadic", "calling_convention"}, set()),
            "array": ({"element", "count"}, set()),
            "qualified": ({"underlying"}, set()),
            "objc_object": ({"name", "identity", "class_object", "protocols", "type_arguments"}, set()),
            "objc_block": ({"signature"}, set()),
            "java_object": ({"name", "binary_name"}, set()),
            "java_array": ({"element"}, set()),
        }
        if kind not in fields:
            raise NativeImportError(f"unsupported native type: {kind}")
        required, optional = fields[kind]
        self._object(value, required | self._QUALIFIERS | {"kind"}, optional)
        qualifiers = NativeQualifiers(
            is_const=self._boolean(value["const"]),
            is_volatile=self._boolean(value["volatile"]),
            is_restrict=self._boolean(value["restrict"]),
            nullability=self._choice(value["nullability"], self._NULLABILITY),
        )
        if kind == "builtin":
            name = self._text(value["name"])
            if name == "void":
                if set(value) & {"bits", "alignment_bits", "signed"}:
                    raise NativeImportError("void must not have native storage or signedness")
                return NativeBuiltin(
                    name=name, bits=0, alignment_bits=0, signedness="not_integer", qualifiers=qualifiers
                )
            bits = self._integer(value.get("bits"))
            alignment = self._integer(value.get("alignment_bits"))
            if bits == 0 or alignment == 0:
                raise NativeImportError("native scalar storage must be positive")
            signedness = (
                ("signed" if self._boolean(value["signed"]) else "unsigned") if "signed" in value else "not_integer"
            )
            return NativeBuiltin(
                name=name, bits=bits, alignment_bits=alignment, signedness=signedness, qualifiers=qualifiers
            )
        if kind == "pointer":
            return NativePointer(pointee=self._type(value["pointee"]), qualifiers=qualifiers)
        if kind == "typedef":
            return NativeAlias(
                name=self._text(value["name"]), underlying=self._type(value["underlying"]), qualifiers=qualifiers
            )
        if kind == "record":
            complete = self._boolean(value["complete"])
            opaque = self._boolean(value["opaque"])
            if not opaque and not complete:
                raise NativeImportError("incomplete native record used by value")
            return NativeRecordType(
                name=self._text(value["name"], empty=True),
                tag_name=self._text(value["tag_name"], empty=True),
                identity=self._text(value["identity"]),
                record_kind=self._choice(value["record_kind"], {"struct", "union"}),
                complete=complete,
                opaque=opaque,
                qualifiers=qualifiers,
            )
        if kind == "enum":
            return NativeEnumType(
                name=self._text(value["name"], empty=True),
                identity=self._text(value["identity"]),
                underlying=self._type(value["underlying"]),
                qualifiers=qualifiers,
            )
        if kind == "function":
            return NativeFunctionType(
                return_type=self._type(value["return_type"]),
                parameters=[self._type(parameter) for parameter in self._array(value["parameters"])],
                variadic=self._boolean(value["variadic"]),
                calling_convention=self._convention(value["calling_convention"]),
                qualifiers=qualifiers,
            )
        if kind == "array":
            return NativeArrayType(
                element=self._type(value["element"]),
                count=None if value["count"] is None else self._decimal(value["count"]),
                qualifiers=qualifiers,
            )
        if kind == "objc_object":
            name = self._text(value["name"], empty=True)
            identity = self._text(value["identity"], empty=True)
            if bool(name) != bool(identity):
                raise NativeImportError("Objective-C interface name and identity must agree")
            protocols = [self._text(protocol) for protocol in self._array(value["protocols"])]
            if len(set(protocols)) != len(protocols):
                raise NativeImportError("duplicate Objective-C protocol")
            return NativeObjectiveCObject(
                name=name,
                identity=identity,
                class_object=self._boolean(value["class_object"]),
                protocols=protocols,
                type_arguments=[self._type(argument) for argument in self._array(value["type_arguments"])],
                qualifiers=qualifiers,
            )
        if kind == "objc_block":
            signature = self._type(value["signature"])
            function = signature
            while isinstance(function, (NativeAlias, NativeQualifiedType)):
                function = function.underlying
            if not isinstance(function, NativeFunctionType):
                raise NativeImportError("Objective-C block requires a function signature")
            return NativeObjectiveCBlock(signature=signature, qualifiers=qualifiers)
        if kind == "java_object":
            name = self._text(value["name"])
            binary_name = self._text(value["binary_name"])
            if binary_name != name.replace(".", "/"):
                raise NativeImportError("Java object name does not match its binary name")
            return NativeJavaObject(name=name, binary_name=binary_name, qualifiers=qualifiers)
        if kind == "java_array":
            return NativeJavaArray(element=self._type(value["element"]), qualifiers=qualifiers)
        return NativeQualifiedType(underlying=self._type(value["underlying"]), qualifiers=qualifiers)

    def _declaration(self, value):
        if not isinstance(value, dict):
            raise NativeImportError("expected native declaration object")
        kind = self._text(value.get("kind"))
        required = {"kind", "name", "type"}
        if kind == "function":
            required |= {"link_name", "returned_ownership", "parameter_semantics"}
        elif kind == "cxx_class":
            required |= {"default_constructor", "public_destructor", "trivially_copyable", "trivially_destructible"}
        elif kind == "cxx_method":
            required |= {"identity", "owner", "receiver", "method_name", "parameter_semantics", "const_method"}
        elif kind == "objc_method":
            required |= {
                "identity",
                "owner",
                "receiver",
                "selector",
                "class_method",
                "returned_ownership",
                "parameter_semantics",
                "method_family",
                "consumes_self",
                "related_result",
                "returns_inner_pointer",
            }
        elif kind == "pointer_constant":
            required |= {"value", "pointer_bits"}
        elif kind in {"enum_constant", "string_constant"}:
            required |= {"value"}
        elif kind == "global":
            required |= {"read_only"}
        elif kind == "java_class":
            required |= {
                "identity",
                "binary_name",
                "super_name",
                "super_interfaces",
                "interface_class",
                "abstract_class",
                "complete",
            }
        elif kind == "java_method":
            required |= {
                "identity",
                "owner",
                "method_name",
                "descriptor",
                "static_member",
                "constructor",
                "native_method",
            }
        elif kind == "java_field":
            required |= {"identity", "owner", "field_name", "descriptor", "static_member", "read_only"}
        elif kind not in {"typedef", "record"}:
            raise NativeImportError(f"unsupported native declaration: {kind}")
        optional_fields = {"source", "line", "column"}
        if kind == "enum_constant":
            optional_fields.add("enum_identity")
        if kind == "objc_method":
            optional_fields |= {"protocol_owner", "optional", "designated_initializer", "requires_super"}
        self._object(value, required, optional_fields)
        position = {
            "name": self._text(value["name"]),
            "source_file": self._text(value.get("source", ""), empty=True),
            "line": self._integer(value.get("line", 0)),
            "column": self._integer(value.get("column", 0)),
        }
        native_type = self._type(value["type"])
        if kind.startswith("java_"):
            return self._java_declaration(kind, value, position, native_type)
        if kind == "cxx_class":
            if (
                not isinstance(native_type, NativeRecordType)
                or not native_type.complete
                or native_type.name != position["name"]
            ):
                raise NativeImportError("C++ class requires its complete SDK record identity")
            return NativeCxxClass(
                **position,
                record_type=native_type,
                default_constructor=self._boolean(value["default_constructor"]),
                public_destructor=self._boolean(value["public_destructor"]),
                trivially_copyable=self._boolean(value["trivially_copyable"]),
                trivially_destructible=self._boolean(value["trivially_destructible"]),
            )
        if kind in {"function", "objc_method", "cxx_method"}:
            parameters = [
                self._parameter_semantics(parameter) for parameter in self._array(value["parameter_semantics"])
            ]
            if not isinstance(native_type, NativeFunctionType) or len(parameters) != len(native_type.parameters):
                raise NativeImportError("native function semantics do not match its signature")
            if kind == "cxx_method":
                receiver, method = self._text(value["receiver"]), self._text(value["method_name"])
                if (
                    position["name"] not in {f"{receiver}::{method}", f"{receiver}::{method}()"}
                    or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", method)
                    or native_type.variadic
                    or (position["name"].endswith("()") and parameters)
                ):
                    raise NativeImportError("C++ method must match its receiver and fixed signature")
                return NativeCxxMethod(
                    **position,
                    identity=self._text(value["identity"]),
                    owner=self._text(value["owner"]),
                    receiver=receiver,
                    method_name=method,
                    signature=native_type,
                    parameter_semantics=parameters,
                    const_method=self._boolean(value["const_method"]),
                )
            if kind == "objc_method":
                owner = self._text(value["owner"])
                receiver = self._text(value["receiver"])
                selector = self._text(value["selector"])
                class_method = self._boolean(value["class_method"])
                protocol_owner = self._boolean(value.get("protocol_owner", False))
                optional = self._boolean(value.get("optional", False))
                if optional and not protocol_owner:
                    raise NativeImportError("optional Objective-C method requires a protocol owner")
                designated = self._boolean(value.get("designated_initializer", False))
                if designated and (class_method or protocol_owner or value["method_family"] != "init"):
                    raise NativeImportError("Objective-C designated initializer requires an instance init method")
                if position["name"] != f"{'+' if class_method else '-'}[{receiver} {selector}]" or selector.count(
                    ":"
                ) != len(parameters):
                    raise NativeImportError("Objective-C selector does not match its receiver or signature")
                return NativeObjectiveCMethod(
                    **position,
                    identity=self._text(value["identity"]),
                    owner=owner,
                    receiver=receiver,
                    selector=selector,
                    class_method=class_method,
                    signature=native_type,
                    parameter_semantics=parameters,
                    returned_ownership=self._choice(value["returned_ownership"], self._OWNERSHIP),
                    method_family=self._choice(
                        value["method_family"],
                        {
                            "none",
                            "alloc",
                            "init",
                            "initialize",
                            "copy",
                            "mutable_copy",
                            "new",
                            "autorelease",
                            "dealloc",
                            "finalize",
                            "release",
                            "retain",
                            "retain_count",
                            "self",
                            "perform_selector",
                        },
                    ),
                    consumes_self=self._boolean(value["consumes_self"]),
                    related_result=self._boolean(value["related_result"]),
                    returns_inner_pointer=self._boolean(value["returns_inner_pointer"]),
                    protocol_owner=protocol_owner,
                    optional=optional,
                    # Step 6's override facts (native-interop-ownership.md section 3).
                    designated_initializer=designated,
                    requires_super=self._boolean(value.get("requires_super", False)),
                )
            return NativeFunction(
                **position,
                signature=native_type,
                link_name=self._text(value["link_name"]),
                parameter_semantics=parameters,
                returned_ownership=self._choice(value["returned_ownership"], self._OWNERSHIP),
            )
        if kind == "typedef":
            return NativeTypedef(**position, underlying=native_type)
        if kind == "global":
            return NativeGlobal(**position, value_type=native_type, read_only=self._boolean(value["read_only"]))
        if kind == "pointer_constant":
            pointer = native_type
            while isinstance(pointer, (NativeAlias, NativeQualifiedType)):
                pointer = pointer.underlying
            if not isinstance(pointer, NativePointer):
                raise NativeImportError("native pointer constant requires an object or void pointer")
            pointee = pointer.pointee
            while isinstance(pointee, (NativeAlias, NativeQualifiedType)):
                pointee = pointee.underlying
            if isinstance(pointee, (NativeFunctionType, NativeObjectiveCObject, NativeObjectiveCBlock)):
                raise NativeImportError("native pointer constant requires an object or void pointer")
            bits = self._integer(value["pointer_bits"])
            decimal = self._decimal(value["value"])
            maximum = {32: "4294967295", 64: "18446744073709551615"}.get(bits)
            if maximum is None or len(decimal) > len(maximum) or (len(decimal) == len(maximum) and decimal > maximum):
                raise NativeImportError("native pointer constant value exceeds its supported target width")
            return NativePointerConstant(**position, value_type=native_type, pointer_bits=bits, decimal_value=decimal)
        if kind == "string_constant":
            return NativeStringConstant(
                **position, value_type=native_type, string_value=self._text(value["value"], empty=True)
            )
        if kind == "enum_constant":
            return NativeConstant(
                **position,
                value_type=native_type,
                decimal_value=self._decimal(value["value"], signed=True),
                enum_identity=self._text(value.get("enum_identity", ""), empty=True),
            )
        return NativeRecordDeclaration(**position, record_type=native_type)

    def _record(self, value):
        self._object(
            value, {"identity", "name", "kind", "size_bits", "alignment_bits", "fields"}, {"transparent_union"}
        )
        size = self._decimal(value["size_bits"])
        alignment = self._decimal(value["alignment_bits"])
        size_value = self._layout_integer(size)
        if self._layout_integer(alignment) == 0:
            raise NativeImportError("native record alignment must be positive")
        fields = []
        for entry in self._array(value["fields"]):
            self._object(entry, {"name", "type", "offset_bits", "anonymous", "callback_parameters"}, {"width_bits"})
            offset = self._decimal(entry["offset_bits"])
            width = self._decimal(entry["width_bits"]) if "width_bits" in entry else "0"
            if self._layout_integer(offset) + self._layout_integer(width) > size_value:
                raise NativeImportError("native field extends beyond its record")
            field_type = self._type(entry["type"])
            slots = [self._parameter_semantics(item) for item in self._array(entry["callback_parameters"])]
            signature = self._callback_signature(field_type)
            if len(slots) != (len(signature.parameters) if signature is not None else 0):
                raise NativeImportError("native callback parameters do not match the field's function type")
            fields.append(
                NativeField(
                    name=self._text(entry["name"], empty=True),
                    field_type=field_type,
                    offset_bits=offset,
                    is_anonymous=self._boolean(entry["anonymous"]),
                    is_bitfield="width_bits" in entry,
                    width_bits=width,
                    callback_parameters=slots,
                )
            )
        record_kind = self._choice(value["kind"], {"struct", "union"})
        # Present only on a GNU transparent union, and then only as true.
        transparent = "transparent_union" in value
        if transparent and (not self._boolean(value["transparent_union"]) or record_kind != "union" or not fields):
            raise NativeImportError("a transparent native record must be a union with members")
        return NativeRecordLayout(
            identity=self._text(value["identity"]),
            name=self._text(value["name"], empty=True),
            record_kind=record_kind,
            size_bits=size,
            alignment_bits=alignment,
            fields=fields,
            transparent_union=transparent,
        )

    def _verify_layout_references(self, native_type, layouts):
        if isinstance(native_type, NativeRecordType):
            if not native_type.opaque and native_type.identity not in layouts:
                raise NativeImportError("native record layout is missing")
        elif isinstance(native_type, (NativeAlias, NativeQualifiedType, NativeEnumType)):
            self._verify_layout_references(native_type.underlying, layouts)
        elif isinstance(native_type, NativePointer):
            self._verify_layout_references(native_type.pointee, layouts)
        elif isinstance(native_type, NativeArrayType):
            self._verify_layout_references(native_type.element, layouts)
        elif isinstance(native_type, NativeObjectiveCObject):
            for argument in native_type.type_arguments:
                self._verify_layout_references(argument, layouts)
        elif isinstance(native_type, NativeObjectiveCBlock):
            self._verify_layout_references(native_type.signature, layouts)
        elif isinstance(native_type, NativeJavaArray):
            self._verify_layout_references(native_type.element, layouts)
        elif isinstance(native_type, NativeFunctionType):
            self._verify_layout_references(native_type.return_type, layouts)
            for parameter in native_type.parameters:
                self._verify_layout_references(parameter, layouts)
