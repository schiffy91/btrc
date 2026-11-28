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
from ..syntax.grammar import GrammarRepository
from .packages import IncludeResolutionError, NativeLinkPlan, NativeResourceBinding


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
        else:
            self._fail("this sysroot kind is validated only on its runner")
        digest = hashlib.sha256()
        digest.update(f"{kind}\0{identity_file}\0".encode())
        digest.update(content)
        return digest.hexdigest()


class NativeImportError(ValueError):
    """The native reader returned unsupported or inconsistent semantics."""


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


@dataclass(frozen=True)
class NativeRecordInputField:
    name: str
    value_type: ast.TypeExpr
    record: str = ""
    prefix: str = ""
    object_type: str = ""
    callback: bool = False
    resource_type: str = ""
    by_value: bool = False

    @property
    def managed(self):
        return bool(self.object_type or self.resource_type)


@dataclass(frozen=True)
class NativeRecordInput:
    name: str
    native_spelling: str
    fields: tuple[NativeRecordInputField, ...]
    by_value: bool = False

    @property
    def input_name(self):
        return f"{self.name}Input"


@dataclass(frozen=True)
class NativeStringViewProjection:
    native_spelling: str
    data: str
    length: str
    length_spelling: str
    null_maximum: bool


@dataclass(frozen=True)
class NativeRecordOutput:
    parameter_index: int
    record: NativeRecordInput
    null_fields: tuple[str, ...]

    @property
    def output_name(self):
        return f"{self.record.name}Output"


@dataclass(frozen=True)
class NativeRealtimeOperation:
    name: str
    function: str
    owner_index: int
    parameters: tuple[ast.Param, ...]
    return_type: ast.TypeExpr


@dataclass(frozen=True)
class NativeCallbackTableMethod:
    name: str
    field: str
    parameters: tuple[ast.TypeExpr, ...]
    return_type: ast.TypeExpr
    native_parameters: tuple[str, ...]
    native_return: str


@dataclass(frozen=True)
class NativeCallbackTableProjection:
    """A generated SDK callback table whose one receiver claim lives per native table."""

    resource: str
    interface: str
    native_type: str
    context: str
    context_index: int
    methods: tuple[NativeCallbackTableMethod, ...]
    label: str = ""
    reopen: str = ""
    release: str = ""


@dataclass(frozen=True)
class NativeRealtimeRegistration:
    name: str
    invocation: str
    resource: str
    function: str
    owner_index: int
    size_index: int
    native_parameters: tuple[str, ...]
    operations: tuple[NativeRealtimeOperation, ...]
    status_type: ast.TypeExpr


@dataclass(frozen=True)
class NativeCallbackProjection:
    interface: str
    parameter_index: int
    context_index: int
    callback_context_index: int
    parameters: tuple[ast.TypeExpr, ...]
    return_type: ast.TypeExpr
    native_parameters: tuple[str, ...] = ()
    native_return: str = ""
    unregister: NativeObjectiveCMethod | NativeFunction | None = None
    activation_failure: str = ""
    method_name: str = "invoke"
    native_method: NativeObjectiveCMethod | None = None
    one_shot: bool = False
    owned_arguments: tuple[int, ...] = ()
    field: str = ""
    record: str = ""
    context_fields: tuple[str, ...] = ()
    callback_context_indices: tuple[int, ...] = ()
    string_arguments: tuple[tuple[int, NativeStringViewProjection], ...] = ()
    realtime: NativeRealtimeRegistration | None = None
    # Stored C registrations: every registration parameter that carries the
    # context, the slots' representation ("pointer" or a pointer-width
    # integer's C spelling), the success statuses, and how each unregister
    # argument is supplied: ("callback",), ("context",) or ("captured", index).
    registration_contexts: tuple[int, ...] = ()
    context_spelling: str = ""
    registration_status: str = ""
    unregister_status: str = ""
    unregister_arguments: tuple[tuple, ...] = ()
    registration_result: ast.TypeExpr | None = None
    unregister_result: ast.TypeExpr | None = None
    # A stored Objective-C block bound to the main thread (executor = "main"):
    # it registers there, and its holder posts a final release made elsewhere.
    main_executor: bool = False
    super_after: str = ""
    super_refused_result: bool = False
    super_before_arguments: bool = True

    def is_context(self, index):
        return index == self.callback_context_index or index in self.callback_context_indices


@dataclass(frozen=True)
class NativeDelegateProjection:
    interface: str
    parameter_index: int
    unregister: NativeObjectiveCMethod
    activation_failure: str
    getter: NativeObjectiveCMethod
    protocol: str
    methods: tuple[NativeCallbackProjection, ...]
    one_shot: bool = False

    @property
    def context_index(self):
        return -1


@dataclass(frozen=True)
class NativeActionProjection:
    interface: str
    parameter_index: int
    unregister: NativeObjectiveCMethod
    activation_failure: str
    getter: NativeObjectiveCMethod
    action_setter: NativeObjectiveCMethod
    action_getter: NativeObjectiveCMethod
    methods: tuple[NativeCallbackProjection, ...]
    one_shot: bool = False

    @property
    def context_index(self):
        return -1


@dataclass(frozen=True)
class NativeControlActionProjection:
    """A control that keeps any number of target/action pairs (UIKit's addTarget:action:forControlEvents:)."""

    interface: str
    parameter_index: int
    unregister: NativeObjectiveCMethod
    activation_failure: str
    action_index: int
    captured: tuple[int, ...]
    methods: tuple[NativeCallbackProjection, ...]
    one_shot: bool = False

    @property
    def context_index(self):
        return -1


@dataclass(frozen=True)
class NativeInstantiatedProjection:
    """An adapter class the SDK instantiates itself, answering protocol methods for one receiver.

    With `scope = "process"` an entry function's class-name parameter becomes
    the receiver, and the generated class is a permanent root: its first
    `-init` claims the receiver for the rest of the process, and a second
    instantiation aborts. With `scope = "instance"` an Objective-C method's
    Class parameter becomes `factory`, a generated interface whose create()
    gives each instance its own receiver, released after the terminal method
    (methods[terminal_index]) or at dealloc (native-interop-ownership.md
    section 2.2).

    A subclass adapter (`initializer` set) extends `superclass`: BTRC calls the
    superclass's designated initializer with a factory, `methods` also holds
    the instance overrides, and `class_methods` the class overrides, which the
    factory answers.
    """

    interface: str
    parameter_index: int
    protocol: str
    scope: str
    methods: tuple[NativeCallbackProjection, ...]
    one_shot: bool = False
    unregister: None = None
    field: str = ""
    terminal_index: int = -1
    factory: str = ""
    superclass: str = ""
    initializer: NativeObjectiveCMethod | None = None
    initializer_parameters: tuple[str, ...] = ()
    class_methods: tuple[NativeCallbackProjection, ...] = ()
    scoped_super: bool = False

    @property
    def parameter_interface(self):
        """The BTRC type of the projected parameter: the receiver, or for instances its factory."""
        return self.factory or self.interface

    @property
    def context_index(self):
        return -1


@dataclass(frozen=True)
class NativeOutputOffset:
    parameter_index: int
    input_index: int
    length_index: int
    field: str


@dataclass(frozen=True)
class NativeSizedResourceOutput:
    size_index: int
    size_type: ast.TypeExpr
    native_function: str


@dataclass(frozen=True)
class NativeInitializer:
    success: str
    copied_input: int = -1
    length: int = -1


@dataclass(frozen=True)
class NativeCopiedInput:
    owner_index: int
    input_index: int
    length_index: int
    resource: str


@dataclass(frozen=True)
class NativeOwnedOutput:
    parameter_index: int
    result_name: str
    resource: str
    status_type: ast.TypeExpr
    offset: NativeOutputOffset | None = None
    sized_resource: NativeSizedResourceOutput | None = None
    initializer: NativeInitializer | None = None

    def hides(self, index):
        return (
            index == self.parameter_index
            or bool(self.offset and index == self.offset.parameter_index)
            or bool(self.sized_resource and index == self.sized_resource.size_index)
        )


@dataclass(frozen=True)
class NativeCopiedResult:
    kind: str
    owner_index: int
    length_function: str = ""
    length_arguments: tuple[int, ...] = ()


@dataclass(frozen=True)
class NativeRecordPath:
    steps: tuple[tuple[str, bool], ...]
    value_type: ast.TypeExpr
    enum_identity: str = ""


@dataclass(frozen=True)
class NativeRecordSnapshot:
    result_name: str
    fields: tuple[NativeRecordInputField, ...]
    paths: tuple[NativeRecordPath, ...]
    byte_field: str = ""
    byte_paths: tuple[NativeRecordPath, ...] = ()
    guard_path: NativeRecordPath | None = None
    guard_constant: str = ""
    strings: tuple[tuple[str, NativeRecordPath], ...] = ()
    byte_span: bool = False


@dataclass(frozen=True)
class NativeCxxProjection:
    method: NativeCxxMethod
    receiver: str
    root_owner: str
    result_record: NativeRecordInput | None = None
    factory_result: str = ""
    success: str = ""
    status_field: str = ""


@dataclass(frozen=True)
class NativeDispatchMethod:
    """One mapped slot of an SDK-owned function table, called through its object's owner.

    `names`, `parameters` and `native_parameters` cover the slot's arguments
    other than the one at the dispatch context index; `native_parameters`
    spells them in C for the adapter.
    """

    name: str
    slot: str
    names: tuple[str, ...]
    parameters: tuple[ast.TypeExpr, ...]
    return_type: ast.TypeExpr
    native_parameters: tuple[str, ...]
    native_return: str
    table_type: str
    # A COM method (native-interop-ownership.md section 2.4) borrows each [in]
    # interface in `resources` for the call. Its one hidden [out] interface
    # sits at `output_position` among the slot's arguments; `status` says how
    # its HRESULT reaches BTRC: "throw" (status-results) or "result" (an
    # owned-outputs result class).
    resources: tuple[str, ...] = ()
    output_position: int = -1
    output_resource: str = ""
    output_spelling: str = ""
    status: str = ""
    result_class: str = ""
    # A copied [out] UTF-16 string (copied-outputs) names the function that
    # frees it instead of an output resource: SysFreeString or CoTaskMemFree.
    output_free: str = ""


@dataclass(frozen=True)
class NativeComSinkMethod:
    """One event slot of a COM sink's table, answered by the BTRC handler's method `name`.

    `native_parameters` spells every slot parameter, This first.
    """

    name: str
    slot: str
    native_parameters: tuple[str, ...]
    native_return: str


@dataclass(frozen=True)
class NativeComSink:
    """A generated COM sink: an M2 holder implementing a `com` resource's table.

    The holder is `{ lpVtbl, comCount, state, context, thread, registered }`
    with one static const table (`table_record`). While its COM count is
    positive it holds one external claim on its CallbackContext; QueryInterface
    answers `iids`. The factory Advises the holder on `source` through
    `register_slot`, storing the cookie (`cookie_type`) that `unregister_slot`
    later passes back (native-interop-ownership.md section 2.4).
    """

    resource: str
    interface: str
    native_type: str
    table_type: str
    table_record: str
    query_parameters: tuple[str, ...]
    count_parameter: str
    count_type: str
    status_type: str
    iids: tuple[str, ...]
    methods: tuple[NativeComSinkMethod, ...]
    source: str
    source_type: str
    source_table: str
    register: str
    register_slot: str
    register_status: str
    sink_position: int
    sink_spelling: str
    cookie_type: str
    unregister: str
    unregister_slot: str
    unregister_status: str
    activation_failure: str


@dataclass(frozen=True)
class NativeComInterface:
    """The IUnknown slots of one COM interface, checked against its lpVtbl table.

    `table_type` spells the lpVtbl field, `status_type` QueryInterface's
    HRESULT and `iid_type` its REFIID parameter. `unknown_iid` is IID_IUnknown
    when the binding selects it, which sameObject's identity query needs.
    """

    resource: str
    native_type: str
    table_type: str
    status_type: str
    iid_type: str
    iid: str
    unknown_iid: str = ""


@dataclass(frozen=True)
class NativeJavaMember:
    """One selected Java member, reached through a checked JNI adapter (native-interop-ownership.md 2.3).

    `kind` is constructor, method, getter or setter; a generated resource's
    members are weak-create and weak-get (JavaWeak<Class>), or array-create,
    array-length, array-read and array-write (a primitive array owner).
    `parameters` and `result` are value kinds: a primitive descriptor letter
    (Z, B, C, S, I, J, F or D; V for no result), "string" for
    java.lang.String, "object" for a selected class or a primitive array,
    whose BTRC owner the projected type names, or "span" for a generated
    array member's Span. `executor` is "main" when the class's calls must run
    on the main Looper's thread.
    """

    kind: str
    owner: str
    binary_name: str
    member_name: str
    descriptor: str
    identity: str
    static_member: bool
    parameters: tuple[str, ...]
    result: str
    executor: str = ""


@dataclass(frozen=True)
class NativeJavaNative:
    """One Java native method, answered by the receiver interface's method `name`.

    `parameters` and `result` are value kinds as for NativeJavaMember, and a
    primitive array parameter's kind is its descriptor ("[I"): a borrowed
    Span, writable when its index is in `writable`. An instance method's own
    object reaches the receiver first, as an owner of its class.
    """

    name: str
    descriptor: str
    identity: str
    static_member: bool
    parameters: tuple[str, ...]
    result: str
    writable: tuple[int, ...] = ()


@dataclass(frozen=True)
class NativeJavaNatives:
    """A Java class's natives, bound by RegisterNatives to generated thunks over an M2 holder.

    The factory registers every method of `methods` on the class (`owner`
    names its BTRC owner, `binary_name` its slash-separated name and
    `class_name` its dotted one). Each thunk pins the holder on the
    registering thread, makes its JNIEnv the thread's for the call and enters
    the receiver through its CallbackContext; a BTRC exception escaping it
    follows `failure` (native-interop-ownership.md section 2.3). With
    `executor = "main"` the factory runs only on the main Looper's thread,
    which is then the registering one.
    """

    owner: str
    binary_name: str
    class_name: str
    interface: str
    failure: str
    methods: tuple[NativeJavaNative, ...]
    executor: str = "caller"


@dataclass(frozen=True)
class NativeCallContract:
    """Checks at a native call boundary, including calls through function values."""

    nonnull_parameters: tuple[bool, ...] = ()
    nonnull_return: bool = False
    read_only_borrows: tuple[bool, ...] = ()
    realtime_safe: bool = False
    record_inputs: tuple[NativeRecordInput | None, ...] = ()
    record_types: tuple[NativeRecordInput, ...] = ()
    resource_parameters: tuple[str, ...] = ()
    resource_result: str = ""
    callbacks: tuple[
        NativeCallbackProjection | NativeDelegateProjection | NativeActionProjection | NativeControlActionProjection,
        ...,
    ] = ()
    objective_c_method: NativeObjectiveCMethod | None = None
    executor: str = ""
    record_output: NativeRecordOutput | None = None
    borrowed_result_owner: int = -1
    owned_output: NativeOwnedOutput | None = None
    bound_parameter: int = -1
    bound_constant: str = ""
    variadic_arguments: tuple[str, ...] = ()
    copied_result: NativeCopiedResult | None = None
    record_snapshot: NativeRecordSnapshot | None = None
    copied_input: NativeCopiedInput | None = None
    cxx_method: NativeCxxProjection | None = None
    callback_table: NativeCallbackTableProjection | None = None
    transparent_parameters: tuple[bool, ...] = ()
    dispatch_method: NativeDispatchMethod | None = None
    java_member: NativeJavaMember | None = None
    com_interface: NativeComInterface | None = None
    com_sink: NativeComSink | None = None
    java_natives: NativeJavaNatives | None = None
    # Native parameter positions of an Objective-C method's NSError**
    # error-outputs; the BTRC method omits them (F1).
    error_outputs: tuple[int, ...] = ()

    @property
    def returns_owned(self):
        return bool(
            self.resource_result
            or self.com_sink
            or self.java_natives
            or self.record_output
            or self.owned_output
            or self.copied_result
            or self.record_snapshot
            or (self.cxx_method and self.cxx_method.factory_result)
            or any(callback.one_shot for callback in self.callbacks)
            or any(getattr(callback, "realtime", None) is not None for callback in self.callbacks)
            or any(getattr(callback, "registration_contexts", ()) for callback in self.callbacks)
        )

    def adapter_symbol(self, name):
        return (
            f"__btrc_native_{name}"
            if self.nonnull_return
            or any(self.nonnull_parameters)
            or any(self.record_inputs)
            or any(self.resource_parameters)
            or self.resource_result
            or self.callbacks
            or self.record_output
            or self.owned_output
            or self.bound_parameter >= 0
            or self.variadic_arguments
            or self.copied_result
            or self.record_snapshot
            or self.copied_input
            # The SDK prototype takes a GNU transparent union, so only an
            # adapter gives a function value the projected member signature.
            or any(self.transparent_parameters)
            else name
        )


class NativeGeneratedSource(str):
    """The binding module of a class the native importer writes for it.

    Record inputs and outputs, snapshots, initializer outcomes and copied
    results are ordinary btrc classes: they are visible as part of the binding
    module and lowered like any other class. No line of that module declares
    them, so module-unit lowering gives them to the program unit, as btrcc
    does for every declaration without a source line.
    """


class NativeHeaderSource(str):
    """Module provenance plus the SDK header that owns the native declaration."""

    def __new__(
        cls,
        module: str,
        header: str,
        type_spelling: str = "",
        read_only: bool = False,
        call_contract=None,
        field_contracts=None,
        coalesced=False,
        language="c",
        methods=None,
        native_ancestors=(),
        headers=None,
        resource=None,
        resource_query_type="",
        private_fields=False,
        invocation="",
        value_only=False,
        unmanaged_release="",
        objective_c_protocol=False,
        resource_discriminator_type="",
    ):
        value = super().__new__(cls, module)
        value.header = header
        value.type_spelling = type_spelling
        value.read_only = read_only
        value.call_contract = call_contract
        value.field_contracts = {} if field_contracts is None else field_contracts
        value.coalesced = coalesced
        value.language = language
        value.methods = {} if methods is None else methods
        value.native_ancestors = native_ancestors
        value.headers = (header,) if headers is None else headers
        value.resource = resource
        value.resource_query_type = resource_query_type
        value.resource_discriminator_type = resource_discriminator_type
        value.private_fields = private_fields
        value.invocation = invocation
        value.value_only = value_only
        value.unmanaged_release = unmanaged_release
        # An Objective-C protocol handle (id<P> in the generated unit), not a class.
        value.objective_c_protocol = objective_c_protocol
        return value

    def __getnewargs__(self):
        return (
            str(self),
            self.header,
            self.type_spelling,
            self.read_only,
            self.call_contract,
            self.field_contracts,
            self.coalesced,
            self.language,
            self.methods,
            self.native_ancestors,
            self.headers,
            self.resource,
            self.resource_query_type,
            self.private_fields,
            self.invocation,
            self.value_only,
            self.unmanaged_release,
            self.objective_c_protocol,
            self.resource_discriminator_type,
        )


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
        self._grammar = GrammarRepository.canonical()
        self._declarations = {}
        self._native_types = {}
        self._origin = None
        self._layouts = {}
        self._records = {}
        self._expanded_records = set()
        self._borrows = set()
        self._realtime = set()
        self._layout_identities = {}
        self._interfaces = {}
        self._interface_names = {}
        self._binding_layouts = {}
        self._input_classes = []
        self._requires_selector = False
        self._resources = {}
        self._resource_types = {}
        self._resource_records = {}
        self._resource_operations = set()
        self._binding_operations = set()
        self._unmanaged_handles = {}
        self._unmanaged_owners = {}
        self._pointer_bits = 64
        self._callback_operations = set()
        self._callback_exports = {}
        self._owned_results = set()
        self._borrowed_results = {}
        self._resource_borrows = set()
        self._callbacks = {}
        self._main_thread_globals = set()
        self._static_globals = set()
        self._resource_parameters = {}
        self._resource_results = {}
        self._record_private_fields = {}
        self._record_resource_fields = {}
        self._string_views = {}
        self._used_string_views = set()
        self._copied_outputs = {}
        self._com_binding = False
        self._com_tables = {}
        self._error_outputs = set()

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
        self._callback_operations = {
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
                    self._callback_operations.update(
                        parameter.split(".", 1)[0] for _, parameter in callback.realtime.operations
                    )
        # Generated COM adapters count their claims and check their apartment
        # through Library.COM's COM.h (native-interop-ownership.md section 2.4).
        self._com_runtime = any(
            candidate.package == self.COM_RUNTIME_PACKAGE
            and candidate.language == "c"
            and os.path.basename(candidate.header) == "COM.h"
            for candidate in plan.bindings
        )
        reader = os.environ.get("BTRC_NATIVE_HEADER_READER")
        if not reader:
            plan.require_resolved_bindings()
        reader_identity = self._reader_identity(reader)
        environment = {name: value for name, value in os.environ.items() if name not in self.SCRATCH_ENVIRONMENT}
        fingerprint = hashlib.sha256(b"btrc-native-resolution-v3\0")
        fingerprint.update(
            json.dumps(
                {"reader": reader_identity, "environment": NativeToolEnvironment.view(environment)},
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8", errors="surrogatepass")
        )
        # The row names the triple; BTRC_NATIVE_TARGET must spell it or one of
        # its aliases. The reader always receives, and reports, the row's
        # canonical cc1 triple.
        row = plan.target.row
        self._pointer_bits = row.sizeof_pointer * 8
        if os.environ.get("BTRC_NATIVE_TARGET", "") not in (row.triple, *row.triple_aliases):
            raise IncludeResolutionError(f"native imports for {row.label} require BTRC_NATIVE_TARGET {row.triple}")
        target = row.triple
        sysroot = os.environ.get("BTRC_NATIVE_SYSROOT", "")
        sysroot_identity = NativeSysroot(row, sysroot).validate()
        fingerprint.update(f"sysroot\0{sysroot_identity}\0".encode())
        for binding, arguments, semantics in self._read_headers(
            plan, reader, target, sysroot, environment, use_cache=use_cache
        ):
            self._borrows = set(binding.read_only_borrows)
            self._realtime = set(binding.realtime_safe)
            self._callbacks = {callback.parameter: callback for callback in binding.callbacks}
            self._error_outputs = set(binding.error_outputs)
            self._main_thread_globals = set(binding.main_thread_globals)
            self._static_globals = set(binding.static_globals)
            self._resource_parameters = dict(binding.resource_parameters)
            self._resource_results = dict(binding.resource_results)
            self._owned_outputs = dict(binding.owned_outputs)
            self._owned_output_statuses = dict(binding.owned_output_statuses)
            self._status_results = dict(binding.status_results)
            self._copied_outputs = dict(binding.copied_outputs)
            # A binding with COM interfaces never aggregates: no call may pass pUnkOuter.
            self._com_binding = any(resource.ownership == "com" for resource in binding.resources)
            self._initializers = {value.function: value for value in binding.initializers}
            self._resource_initializers = {value.resource: value for value in binding.initializers}
            self._copied_inputs = {parameter: (owner, length) for parameter, owner, length in binding.copied_inputs}
            self._attached_resources = set()
            self._copied_results = {
                function: (kind, owner, length, arguments)
                for function, kind, owner, length, arguments in binding.copied_results
            }
            self._owned_output_resources = dict(binding.owned_output_resources)
            self._variadic_calls = {shape.parameter: shape for shape in binding.variadic_calls}
            self._output_offsets = {key: (input, length, field) for key, input, length, field in binding.output_offsets}
            self._origin = NativeHeaderSource(binding.module, binding.header, language=binding.language)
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
                self._callback_exports = {declaration.name: declaration for declaration in header.exports}
                self._binding_operations = set()
                self._unmanaged_handles = {}
                if binding.language == "c++":
                    self._import_cxx_binding(binding, header)
                    continue
                self._prepare_resources(binding, header)
                self._prepare_unmanaged_handles(binding, header)
                self._prepare_resource_conversions(binding, header)
                self._merge_interfaces(header.interfaces)
                self._layouts = {record.identity: record for record in header.records}
                self._binding_layouts.setdefault(binding.module, {}).update(self._layouts)
                self._prepare_record_fields(binding)
                self._prepare_string_views(binding)
                for record in header.records:
                    identity = self._layout_identity(record)
                    previous = self._layout_identities.setdefault(record.identity, identity)
                    if previous != identity:
                        raise NativeImportError(f"conflicting native layout {record.name!r}")
                for declaration in header.exports:
                    self._import(declaration)
                self._project_realtime_callbacks(binding)
                self._project_callback_tables(binding)
                self._project_com_interfaces(binding)
                self._project_dispatch_tables(binding)
                self._project_com_sinks(binding)
                self._project_record_snapshots(binding)
                if self._status_results:
                    raise NativeImportError("status-results names an unknown dispatched method")
                if self._copied_outputs:
                    raise NativeImportError("copied-outputs names an unknown dispatched method parameter")
                if self._error_outputs:
                    raise NativeImportError(
                        f"error-outputs names an unknown Objective-C method parameter: {sorted(self._error_outputs)[0]}"
                    )
                if self._variadic_calls:
                    raise NativeImportError("variadic-calls names an unknown function or parameter")
                if self._borrows:
                    raise NativeImportError(
                        f"read-only-borrows names unknown function parameter: {sorted(self._borrows)[0]}"
                    )
                if self._realtime:
                    raise NativeImportError(
                        f"realtime-safe names a non-function declaration: {sorted(self._realtime)[0]}"
                    )
                if (
                    self._owned_results
                    or self._resource_borrows
                    or self._borrowed_results
                    or self._owned_outputs
                    or self._output_offsets
                ):
                    raise NativeImportError("resource ownership names an unknown or non-resource result/parameter")
                if self._callbacks:
                    raise NativeImportError(
                        f"callbacks names an unknown function parameter: {next(iter(self._callbacks))}"
                    )
                if self._main_thread_globals:
                    raise NativeImportError("main-thread-globals names a non-object-global declaration")
                if self._static_globals:
                    raise NativeImportError("static-globals names a non-resource-global declaration")
                if self._resource_parameters or self._resource_results:
                    raise NativeImportError("resource projections name an unknown native position")
                if self._copied_results:
                    raise NativeImportError("copied-results names an unknown or non-function result")
                if self._initializers:
                    raise NativeImportError("initializers names an unknown or non-function declaration")
                if self._copied_inputs:
                    raise NativeImportError("copied-inputs names an unknown SDK setter")
                if self._string_views.keys() - self._used_string_views:
                    raise NativeImportError("string-views requires a mapped C one-shot callback argument")
            except (OSError, subprocess.TimeoutExpired, NativeImportError) as error:
                raise IncludeResolutionError(f"{binding.module}: {error}") from error
        java_bindings = tuple(binding for binding in plan.bindings if binding.language == "java")
        java_identity = (
            self._import_java_bindings(plan, java_bindings, target, environment, fingerprint) if java_bindings else None
        )
        try:
            if any(name in self._resource_operations for _, name in self._declarations):
                raise NativeImportError("resource lifetime operations are reserved across native bindings")
            for handle in sorted(self._unmanaged_owners):
                for (origin, name), declaration in self._declarations.items():
                    if name == handle and getattr(declaration.source_file, "resource", None) is not None:
                        raise NativeImportError(f"unmanaged handle '{handle}' is a managed resource in {origin}")
            self._project_record_inputs(plan)
            self._coalesce()
            # One handle has one release program-wide; every import of its
            # typedef carries the mark the analyzer admits calls by.
            for (_, name), declaration in self._declarations.items():
                if name in self._unmanaged_owners and isinstance(declaration, ast.TypedefDecl):
                    declaration.source_file.unmanaged_release = self._unmanaged_owners[name][0]
            self._validate_selector_storage()
        except NativeImportError as error:
            raise IncludeResolutionError(str(error)) from error
        identity = (
            fingerprint.hexdigest()
            if reader_identity is not None
            and self._reader_identity(reader) == reader_identity
            and (
                not java_bindings
                or (
                    java_identity is not None
                    and self._reader_identity(os.environ.get("BTRC_JAVA_CLASS_READER", "")) == java_identity
                )
            )
            else None
        )
        return NativeImportResolution((*self._declarations.values(), *self._input_classes), identity, sysroot_identity)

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
            "requests": [self._reader_selection(commands[member], str(member)) for member in members],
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
                        identities = [str(member) for member in members]
                        responses.update(
                            zip(members, NativeHeaderCodec().decode_batch(source, identities), strict=True)
                        )
                source, errors = responses.pop(index)
                if errors:
                    raise NativeImportError("\n".join(f"error: {error}" for error in errors))
            except (OSError, UnicodeError, subprocess.TimeoutExpired, NativeImportError) as error:
                raise IncludeResolutionError(f"{binding.module}: {error}") from error
            yield binding, arguments, source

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
                        if item.kind == "pkg-config" and item.selected_for(plan.target)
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
        if binding.language == "c++":
            for directory in self._cxx_toolchain_includes(binding.standard, target, sysroot):
                arguments.extend(("-isystem", directory))
        for declaration in plan.declarations:
            if not declaration.selected_for(plan.target):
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
    JAVA_PRIMITIVES: ClassVar[Mapping[str, tuple[str, str]]] = {
        "jboolean": ("Z", "bool"),
        "jbyte": ("B", "signed char"),
        "jchar": ("C", "unsigned short"),
        "jshort": ("S", "short"),
        "jint": ("I", "int"),
        "jlong": ("J", "long long"),
        "jfloat": ("F", "float"),
        "jdouble": ("D", "double"),
    }
    # Each primitive array's generated owner, by element descriptor letter
    # (native-interop-ownership.md 2.3, "Arrays").
    JAVA_ARRAYS: ClassVar[Mapping[str, str]] = {
        "Z": "JavaBooleanArray",
        "B": "JavaByteArray",
        "C": "JavaCharArray",
        "S": "JavaShortArray",
        "I": "JavaIntArray",
        "J": "JavaLongArray",
        "F": "JavaFloatArray",
        "D": "JavaDoubleArray",
    }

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
        self._java_arrays = {}
        executors = {options.class_name: options.executor for binding in bindings for options in binding.java_classes}
        for binding, header, jni in documents:
            self._origin = NativeHeaderSource(binding.module, jni, language="java")
            try:
                self._project_java_classes(header, classes)
            except NativeImportError as error:
                raise IncludeResolutionError(f"{binding.module}: {error}") from error
        for binding, _, jni in documents:
            self._origin = NativeHeaderSource(binding.module, jni, language="java")
            try:
                for options in binding.java_classes:
                    if options.weak:
                        self._project_java_weak(options.class_name, classes)
            except NativeImportError as error:
                raise IncludeResolutionError(f"{binding.module}: {error}") from error
        for binding, header, jni in documents:
            self._origin = NativeHeaderSource(binding.module, jni, language="java")
            try:
                self._project_java_members(header, classes, set(binding.symbols), executors)
            except NativeImportError as error:
                raise IncludeResolutionError(f"{binding.module}: {error}") from error
        for binding, header, jni in documents:
            self._origin = NativeHeaderSource(binding.module, jni, language="java")
            try:
                self._project_java_natives(binding, header, classes)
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

    def _project_java_classes(self, header, classes):
        """Each selected class is an abstract unique owner of one JNI global reference."""
        for declaration in header.exports:
            if not isinstance(declaration, NativeJavaClass):
                continue
            if declaration.name in classes:
                raise NativeImportError(f"Java class {declaration.name} is selected by two bindings")
            if "$" in declaration.binary_name:
                raise NativeImportError(f"Java nested classes are not projected yet: {declaration.name}")
            if declaration.binary_name == "java/lang/String":
                raise NativeImportError("java.lang.String projects to string, not to a class")
            simple = declaration.binary_name.rsplit("/", 1)[-1]
            for other, (owner, _) in classes.items():
                if owner == simple:
                    raise NativeImportError(
                        f"Java classes {other} and {declaration.name} project to the same BTRC name {simple}"
                    )
            classes[declaration.name] = (simple, declaration)
            self._add(
                simple,
                ast.ClassDecl(
                    name=simple,
                    is_abstract=True,
                    members=[
                        ast.MethodDecl(name="close", return_type=ast.TypeExpr(base="void"), access="public"),
                        ast.MethodDecl(name="isOpen", return_type=ast.TypeExpr(base="bool"), access="public"),
                    ],
                ),
                ("java-class", declaration.identity),
                type_spelling="jobject",
                resource=NativeResourceBinding(simple, "unique", "", ""),
            )

    def _java_value(self, native, member, classes, *, result=False, span=None):
        """A Java value's kind and BTRC type; a selected class is a nullable owner.

        A primitive array is a nullable owner of its generated array class,
        except a natives parameter (`span` is whether it is writable), which
        is a borrowed Span of its elements whose kind is its descriptor.
        """
        if isinstance(native, NativeBuiltin):
            if result and native.name == "void":
                return "V", ast.TypeExpr(base="void")
            if native.name not in self.JAVA_PRIMITIVES:
                raise NativeImportError(f"Java member {member} uses unsupported type {native.name}")
            kind, base = self.JAVA_PRIMITIVES[native.name]
            return kind, ast.TypeExpr(base=base)
        if isinstance(native, NativeJavaArray):
            element = native.element
            if not isinstance(element, NativeBuiltin) or element.name not in self.JAVA_PRIMITIVES:
                raise NativeImportError(f"Java arrays of objects or arrays are not projected yet: {member}")
            letter, base = self.JAVA_PRIMITIVES[element.name]
            if span is not None:
                elements = ast.TypeExpr(base=base, is_const=not span)
                return f"[{letter}", ast.TypeExpr(base="Span", generic_args=[elements])
            return "object", ast.TypeExpr(
                base=self._project_java_array(letter, classes), is_nullable=True, pointer_depth=1
            )
        if not isinstance(native, NativeJavaObject):
            raise NativeImportError(f"Java member {member} uses an unsupported type")
        if native.binary_name == "java/lang/String":
            return "string", ast.TypeExpr(base="string", is_nullable=True, pointer_depth=1)
        if native.name not in classes:
            raise NativeImportError(f"Java member {member} uses unselected class {native.name}")
        return "object", ast.TypeExpr(base=classes[native.name][0], is_nullable=True, pointer_depth=1)

    def _project_java_generated(self, name, subject, classes, spelling, identity, members):
        """A generated Java resource: a unique owner of one JNI reference and its generated members.

        Each member is (kind, name, static, parameters, return type,
        parameter kinds, result kind); its adapter is generated from the kind
        (native-interop-ownership.md section 2.3).
        """
        for other, (owner, _) in classes.items():
            if owner == name:
                raise NativeImportError(f"Java class {other} and {subject} project to the same BTRC name {name}")
        declaration = ast.ClassDecl(
            name=name,
            is_abstract=True,
            members=[
                ast.MethodDecl(name="close", return_type=ast.TypeExpr(base="void"), access="public"),
                ast.MethodDecl(name="isOpen", return_type=ast.TypeExpr(base="bool"), access="public"),
            ],
        )
        self._add(
            name,
            declaration,
            identity,
            type_spelling=spelling,
            resource=NativeResourceBinding(name, "unique", "", ""),
        )
        declaration = self._declarations[(str(self._origin), name)]
        binary_name, descriptor = identity[1], identity[1] if identity[0] == "java-array" else ""
        for kind, member, static, parameters, return_type, kinds, result in members:
            declaration.source_file.methods[member] = NativeCallContract(
                java_member=NativeJavaMember(
                    kind, name, binary_name, "", descriptor, binary_name, static, kinds, result
                )
            )
            declaration.members.append(
                ast.MethodDecl(
                    access="class" if static else "public",
                    name=member,
                    return_type=return_type,
                    params=list(parameters),
                )
            )

    def _project_java_array(self, letter, classes):
        """The owner of one primitive array kind, projected the first time a member uses it.

        create copies a Span into a new Java array through Set<X>ArrayRegion;
        read and write copy a Span's elements out of and into it through
        Get<X>ArrayRegion and Set<X>ArrayRegion, from `start`
        (native-interop-ownership.md section 2.3, "Arrays").
        """
        name = self.JAVA_ARRAYS[letter]
        if letter in self._java_arrays:
            return name
        self._java_arrays[letter] = name
        base = next(base for code, base in self.JAVA_PRIMITIVES.values() if code == letter)
        spelling = next(native for native, (code, _) in self.JAVA_PRIMITIVES.items() if code == letter) + "Array"

        def elements(read_only):
            return ast.Param(
                name="elements",
                type=ast.TypeExpr(base="Span", generic_args=[ast.TypeExpr(base=base, is_const=read_only)]),
            )

        start = ast.Param(name="start", type=ast.TypeExpr(base="int"))
        void = ast.TypeExpr(base="void")
        self._project_java_generated(
            name,
            f"[{letter}",
            classes,
            spelling,
            ("java-array", f"[{letter}"),
            [
                ("array-create", "create", True, [elements(True)], ast.TypeExpr(base=name), ("span",), "object"),
                ("array-length", "length", False, [], ast.TypeExpr(base="int"), (), "I"),
                ("array-read", "read", False, [start, elements(False)], void, ("I", "span"), "V"),
                ("array-write", "write", False, [start, elements(True)], void, ("I", "span"), "V"),
            ],
        )
        return name

    def _project_java_weak(self, class_name, classes):
        """JavaWeak<Class>: a unique owner of one weak global reference to an object of a selected class.

        create(referent) takes NewWeakGlobalRef of a live owner; get() returns
        a new owner of a new global reference (NewLocalRef, then a null check,
        then NewGlobalRef), or null once the object has been collected
        (native-interop-ownership.md section 2.3, "Global refs").
        """
        simple, owner_class = classes[class_name]
        name = f"JavaWeak{simple}"
        self._project_java_generated(
            name,
            f"the weak reference class of {class_name}",
            classes,
            "jweak",
            ("java-weak", owner_class.binary_name),
            [
                (
                    "weak-create",
                    "create",
                    True,
                    [ast.Param(name="referent", type=ast.TypeExpr(base=simple))],
                    ast.TypeExpr(base=name),
                    ("object",),
                    "object",
                ),
                (
                    "weak-get",
                    "get",
                    False,
                    [],
                    ast.TypeExpr(base=simple, is_nullable=True, pointer_depth=1),
                    (),
                    "object",
                ),
            ],
        )

    def _project_java_members(self, header, classes, selected, executors):
        """Constructors, methods and fields of the selected classes, by JNI descriptor.

        A constructor is the class method create(); a static member is a class
        method; a field is a getter named for it plus set<Field> unless final.
        A native method only a natives registration names is not callable.
        A member of a class whose executor is "main" checks its thread.
        """
        projected = {}
        for declaration in header.exports:
            if isinstance(declaration, NativeJavaClass):
                continue
            if not isinstance(declaration, (NativeJavaMethod, NativeJavaField)):
                raise NativeImportError("Java class documents declare only classes, methods and fields")
            if declaration.name not in selected:
                continue
            simple, owner_class = classes[declaration.owner]
            owner = self._declarations[(str(self._origin), simple)]
            names = projected.setdefault(
                simple, {"close": f"{declaration.owner}.close", "isOpen": f"{declaration.owner}.isOpen"}
            )
            static = declaration.static_member
            access = "class" if static else "public"
            if isinstance(declaration, NativeJavaMethod):
                values = [
                    self._java_value(parameter, declaration.name, classes)
                    for parameter in declaration.signature.parameters
                ]
                kinds = tuple(kind for kind, _ in values)
                parameters = [
                    ast.Param(name=f"argument{index}", type=value_type) for index, (_, value_type) in enumerate(values)
                ]
                if declaration.constructor:
                    if owner_class.interface_class or owner_class.abstract_class:
                        raise NativeImportError(
                            f"Java constructor {declaration.name} cannot create an abstract class or interface"
                        )
                    shapes = [
                        ("constructor", "create", "class", kinds, "object", ast.TypeExpr(base=simple), parameters)
                    ]
                else:
                    result, return_type = self._java_value(
                        declaration.signature.return_type, declaration.name, classes, result=True
                    )
                    shapes = [("method", declaration.method_name, access, kinds, result, return_type, parameters)]
                member_name = declaration.method_name
            else:
                kind, value_type = self._java_value(declaration.value_type, declaration.name, classes)
                member_name = declaration.field_name
                shapes = [("getter", member_name, access, (), kind, value_type, [])]
                if not declaration.read_only:
                    setter = "set" + member_name[:1].upper() + member_name[1:]
                    value = ast.Param(name="value", type=replace(value_type))
                    shapes.append(("setter", setter, access, (kind,), "V", ast.TypeExpr(base="void"), [value]))
            for role, name, member_access, kinds, result, return_type, parameters in shapes:
                if name in names:
                    raise NativeImportError(
                        f"Java members {names[name]} and {declaration.name} project to the same BTRC name {name}"
                    )
                names[name] = declaration.name
                member = NativeJavaMember(
                    role,
                    simple,
                    owner_class.binary_name,
                    member_name,
                    declaration.descriptor,
                    declaration.identity,
                    static,
                    kinds,
                    result,
                    executors.get(declaration.owner, ""),
                )
                owner.source_file.methods[name] = NativeCallContract(java_member=member)
                owner.members.append(
                    ast.MethodDecl(access=member_access, name=name, return_type=return_type, params=list(parameters))
                )

    def _project_java_natives(self, binding, header, classes):
        """Each natives registration: its receiver interface and its registration factory (M2, R3).

        Every method must be one of the class's ACC_NATIVE methods and becomes
        the interface method of its Java name. Parameters and results project
        as for calls into Java; an instance method's own object reaches the
        receiver first, as an owner of its class. The factory takes the
        receiver and a CallbackScope and returns the registration
        (native-interop-ownership.md section 2.3, "Java -> btrc").
        """
        exports = {declaration.name: declaration for declaration in header.exports}
        for natives in binding.java_natives:
            if natives.class_name not in classes:
                raise NativeImportError(f"Java natives {natives.class_name} require a class the reader reports")
            simple, owner_class = classes[natives.class_name]
            signatures, methods, names = [], [], {}
            for method in natives.methods:
                symbol = f"{natives.class_name}.{method}"
                declaration = exports.get(symbol)
                if not isinstance(declaration, NativeJavaMethod) or declaration.constructor:
                    raise NativeImportError(f"Java natives method {symbol} is not a method the reader reports")
                if not declaration.native_method:
                    raise NativeImportError(f"Java RegisterNatives target {symbol} is not ACC_NATIVE")
                writable = sorted(
                    int(index)
                    for entry in natives.writable_arrays
                    for named, _, index in (entry.rpartition(".argument"),)
                    if named == method
                )
                values = [
                    self._java_value(parameter, symbol, classes, span=position in writable)
                    for position, parameter in enumerate(declaration.signature.parameters)
                ]
                for position in writable:
                    if position >= len(values) or not values[position][0].startswith("["):
                        raise NativeImportError(
                            f"Java natives {symbol}: argument{position} is not a primitive array parameter, "
                            "so writable-arrays cannot name it"
                        )
                result, return_type = self._java_value(declaration.signature.return_type, symbol, classes, result=True)
                name = declaration.method_name
                if name in names:
                    raise NativeImportError(
                        f"Java natives {names[name]} and {symbol} project to the same BTRC name {name}"
                    )
                names[name] = symbol
                parameters = [
                    ast.Param(name=f"argument{index}", type=value_type) for index, (_, value_type) in enumerate(values)
                ]
                if not declaration.static_member:
                    parameters.insert(0, ast.Param(name="instance", type=ast.TypeExpr(base=simple)))
                signatures.append(ast.MethodSig(name=name, return_type=return_type, params=parameters))
                methods.append(
                    NativeJavaNative(
                        name,
                        declaration.descriptor,
                        declaration.identity,
                        declaration.static_member,
                        tuple(kind for kind, _ in values),
                        result,
                        tuple(writable),
                    )
                )
            self._add(
                natives.interface,
                ast.InterfaceDecl(name=natives.interface, methods=signatures),
                ("java-natives", owner_class.identity, tuple(method.identity for method in methods)),
            )
            projection = NativeJavaNatives(
                simple,
                owner_class.binary_name,
                natives.class_name,
                natives.interface,
                natives.failure,
                tuple(methods),
                natives.executor,
            )
            token = ast.TypeExpr(
                base="OwnedClosure",
                generic_args=[
                    ast.TypeExpr(
                        base="__fn_ptr",
                        generic_args=[ast.TypeExpr(base="void"), ast.TypeExpr(base="void", pointer_depth=1)],
                    )
                ],
            )
            parameters = [
                ast.Param(type=ast.TypeExpr(base=natives.interface), name="receiver"),
                ast.Param(type=ast.TypeExpr(base="CallbackScope"), name="scope"),
            ]
            factory = ast.FunctionDecl(
                name=natives.name,
                return_type=ast.TypeExpr(
                    base="CallbackContext", generic_args=[ast.TypeExpr(base=natives.interface), token]
                ),
                params=parameters,
                body=None,
            )
            contract = NativeCallContract(
                tuple(True for _ in parameters),
                True,
                tuple(False for _ in parameters),
                False,
                resource_parameters=tuple("" for _ in parameters),
                java_natives=projection,
            )
            self._add(natives.name, factory, ("java-natives-factory", owner_class.identity), call_contract=contract)

    def _prepare_record_fields(self, binding):
        self._record_private_fields = {}
        for name in binding.owned_records:
            declaration = self._callback_exports.get(name)
            native = (
                declaration.underlying
                if isinstance(declaration, NativeTypedef)
                else declaration.record_type
                if isinstance(declaration, NativeRecordDeclaration)
                else None
            )
            record = self._unqualified_native(native) if native is not None else None
            if not isinstance(record, NativeRecordType) or record.identity not in self._layouts:
                continue
            for field in self._layouts[record.identity].fields:
                resource = self._resource_name(field.field_type)
                if not resource:
                    continue
                if (
                    field.field_type.qualifiers.is_const
                    or self._unqualified_native(field.field_type).qualifiers.is_const
                ):
                    raise NativeImportError("owning resource fields require assignable storage")
                projected = NativeRecordInputField(
                    field.name, self._resource_call_type(field.field_type), resource_type=resource
                )
                self._record_resource_fields[(binding.module, record.identity, field.name)] = projected
                self._record_private_fields.setdefault(record.identity, set()).add(field.name)
        for callback in binding.callbacks:
            if not callback.field:
                continue
            if callback.realtime is not None:
                selected = self._callback_exports.get(callback.realtime.record)
                record = self._unqualified_native(selected.underlying) if isinstance(selected, NativeTypedef) else None
                if not isinstance(record, NativeRecordType) or record.identity not in self._layouts:
                    raise NativeImportError("realtime callback record requires a complete selected SDK struct typedef")
                self._record_private_fields.setdefault(record.identity, set()).update(
                    (callback.field, *callback.contexts)
                )
                continue
            function, parameter = callback.parameter.rsplit(".", 1)
            declaration = self._callback_exports.get(function)
            if not isinstance(declaration, NativeFunction):
                raise NativeImportError("callback field requires a selected native function")
            for index, semantics in enumerate(declaration.parameter_semantics):
                if semantics.name != parameter:
                    continue
                record = self._unqualified_native(declaration.signature.parameters[index])
                if isinstance(record, NativeRecordType):
                    self._record_private_fields.setdefault(record.identity, set()).update(
                        (callback.field, *callback.contexts)
                    )
        for declaration in self._callback_exports.values():
            if not isinstance(declaration, NativeFunction):
                continue
            if self._record_contains_resources(declaration.signature.return_type):
                raise NativeImportError("resource-bearing record results require a checked output ownership mapping")
            for native, parameter in zip(
                declaration.signature.parameters, declaration.parameter_semantics, strict=True
            ):
                if self._record_contains_resources(native) and f"{declaration.name}.{parameter.name}" not in (
                    *binding.record_inputs,
                    *binding.record_outputs,
                    *dict(binding.owned_outputs),
                ):
                    raise NativeImportError("resource-bearing record parameters require record-inputs")

    def _record_contains_resources(self, native, active=()):
        if self._resource_name(native):
            return False
        native = self._unqualified_native(native)
        while isinstance(native, (NativePointer, NativeArrayType)):
            native = self._unqualified_native(native.pointee if isinstance(native, NativePointer) else native.element)
        if (
            not isinstance(native, NativeRecordType)
            or native.identity in active
            or native.identity not in self._layouts
        ):
            return False
        return any(
            self._resource_name(field.field_type)
            or self._record_contains_resources(field.field_type, (*active, native.identity))
            for field in self._layouts[native.identity].fields
        )

    def _prepare_string_views(self, binding):
        self._string_views = {}
        self._used_string_views = set()
        for view in binding.string_views:
            declaration = self._callback_exports.get(view.name)
            native = (
                declaration.underlying
                if isinstance(declaration, NativeTypedef)
                else declaration.record_type
                if isinstance(declaration, NativeRecordDeclaration)
                else None
            )
            if native is None:
                raise NativeImportError("string-views requires a complete selected struct")
            record = self._unqualified_native(native)
            layout = self._layouts.get(record.identity) if isinstance(record, NativeRecordType) else None
            if layout is None or layout.record_kind != "struct" or len(layout.fields) != 2:
                raise NativeImportError("string-views requires a complete two-field struct")
            fields = {field.name: field.field_type for field in layout.fields}
            if set(fields) != {view.data, view.length} or any(
                field.is_anonymous or field.is_bitfield for field in layout.fields
            ):
                raise NativeImportError("string-view data/length must name its two ordinary fields")
            data = self._unqualified_native(fields[view.data])
            element = self._unqualified_native(data.pointee) if isinstance(data, NativePointer) else None
            length = self._unqualified_native(fields[view.length])
            if not isinstance(element, NativeBuiltin) or element.name != "char":
                raise NativeImportError("string-view data requires a char pointer")
            if (
                not isinstance(length, NativeBuiltin)
                or length.signedness != "unsigned"
                or length.name
                not in {"unsigned char", "unsigned short", "unsigned int", "unsigned long", "unsigned long long"}
            ):
                raise NativeImportError("string-view length requires an unsigned integer byte count")
            for field in fields.values():
                while True:
                    if field.qualifiers.is_volatile or field.qualifiers.is_restrict:
                        raise NativeImportError("string-view fields cannot be volatile or restrict-qualified")
                    if isinstance(field, (NativeAlias, NativeQualifiedType)):
                        field = field.underlying
                    elif isinstance(field, NativePointer):
                        field = field.pointee
                    else:
                        break
            spelling = f"struct {record.tag_name}" if record.tag_name else view.name
            projection = NativeStringViewProjection(
                spelling, view.data, view.length, length.name, view.null_length == "zero-or-max"
            )
            previous = self._string_views.get(record.identity)
            if previous and previous != projection:
                raise NativeImportError("conflicting string-view mappings for the same native record")
            self._string_views[record.identity] = projection

    def _realtime_scalar(self, native):
        scalar = self._unqualified_native(native)
        if isinstance(scalar, NativeEnumType):
            scalar = self._unqualified_native(scalar.underlying)
        return isinstance(scalar, NativeBuiltin) and scalar.name in {
            "bool",
            "_Bool",
            "char",
            "signed char",
            "unsigned char",
            "short",
            "unsigned short",
            "int",
            "unsigned int",
            "long",
            "unsigned long",
            "long long",
            "unsigned long long",
        }

    def _realtime_pod(self, native, seen=()):
        if self._resource_name(native):
            return False
        value = self._unqualified_native(native)
        if isinstance(value, (NativeBuiltin, NativeEnumType)):
            return True
        if isinstance(value, NativePointer):
            return self._realtime_pod(value.pointee, seen)
        if isinstance(value, NativeArrayType):
            return (
                value.count is not None
                and value.count.isdecimal()
                and int(value.count) > 0
                and self._realtime_pod(value.element, seen)
            )
        if isinstance(value, NativeRecordType):
            if value.identity in seen:
                return True
            record = self._layouts.get(value.identity)
            return record is not None and all(
                self._realtime_pod(field.field_type, (*seen, value.identity)) for field in record.fields
            )
        return False

    def _realtime_parameter(self, native):
        value = self._unqualified_native(native)
        if isinstance(value, (NativeBuiltin, NativeEnumType)):
            return self._call_type(native, parameter=True)
        if isinstance(value, NativePointer):
            pointee = self._unqualified_native(value.pointee)
            if isinstance(pointee, (NativeBuiltin, NativeEnumType, NativeRecordType)) and self._realtime_pod(native):
                return self._call_type(native, parameter=True)
        raise NativeImportError("realtime callback arguments require SDK scalar or POD data-pointer types")

    def _realtime_native_spelling(self, native):
        if isinstance(native, NativeQualifiedType):
            return self._realtime_native_spelling(native.underlying)
        prefix = "const " if native.qualifiers.is_const else ""
        if isinstance(native, NativePointer):
            return self._realtime_native_spelling(native.pointee) + "*" + (" const" if prefix else "")
        if isinstance(native, NativeRecordType) and native.tag_name:
            return f"{prefix}{native.record_kind} {native.tag_name}"
        return prefix + self._block_type_spelling(native)

    def _project_realtime_callbacks(self, binding):
        for selected in binding.callbacks:
            shape = selected.realtime
            if shape is None:
                continue
            function, parameter = selected.parameter.split(".", 1)
            native = self._callback_exports.get(function)
            if (
                not isinstance(native, NativeFunction)
                or native.signature.variadic
                or not self._realtime_scalar(native.signature.return_type)
            ):
                raise NativeImportError("realtime registration requires a selected fixed-arity status function")
            names = self._parameter_names(native.parameter_semantics)
            if (
                any(names.count(name) != 1 for name in (parameter, shape.owner, shape.size))
                or len({parameter, shape.owner, shape.size}) != 3
            ):
                raise NativeImportError("realtime registration requires distinct callback, owner and size parameters")
            index, owner_index, size_index = names.index(parameter), names.index(shape.owner), names.index(shape.size)
            storage = self._unqualified_native(native.signature.parameters[index])
            pointee = self._unqualified_native(storage.pointee) if isinstance(storage, NativePointer) else None
            size = self._unqualified_native(native.signature.parameters[size_index])
            resource = self._resource_name(native.signature.parameters[owner_index])
            if not isinstance(pointee, NativeBuiltin) or pointee.name != "void" or not pointee.qualifiers.is_const:
                raise NativeImportError("realtime callback record requires const void* SDK input storage")
            if not isinstance(size, NativeBuiltin) or size.signedness != "unsigned" or not self._realtime_scalar(size):
                raise NativeImportError("realtime callback record requires an unsigned SDK size parameter")
            if not resource or self._resources[resource].ownership != "unique":
                raise NativeImportError("realtime callback owner requires a declared unique resource")
            if len(selected.contexts) != 1 or len(selected.context_indices) != 1:
                raise NativeImportError("realtime callback requires one compiler-owned context slot")
            record = self._unqualified_native(self._callback_exports[shape.record].underlying)
            fields = {field.name: field.field_type for field in self._layouts[record.identity].fields}
            if (
                len(fields) != 2
                or selected.field not in fields
                or selected.contexts[0] not in fields
                or selected.field == selected.contexts[0]
            ):
                raise NativeImportError("realtime callback field/context must identify distinct SDK fields")
            callback_pointer = self._unqualified_native(fields[selected.field])
            signature = (
                self._unqualified_native(callback_pointer.pointee)
                if isinstance(callback_pointer, NativePointer)
                else None
            )
            context = self._unqualified_native(fields[selected.contexts[0]])
            context_type = self._unqualified_native(context.pointee) if isinstance(context, NativePointer) else None
            if (
                not isinstance(signature, NativeFunctionType)
                or signature.variadic
                or not self._realtime_scalar(signature.return_type)
            ):
                raise NativeImportError("realtime callback requires a fixed-arity scalar-result function pointer")
            context_index = selected.context_indices[0]
            if (
                context_index >= len(signature.parameters)
                or not isinstance(context_type, NativeBuiltin)
                or context_type.name != "void"
                or context_type.qualifiers.is_const
            ):
                raise NativeImportError("realtime callback context requires unqualified void* SDK storage")
            callback_context = self._unqualified_native(signature.parameters[context_index])
            callback_pointee = (
                self._unqualified_native(callback_context.pointee)
                if isinstance(callback_context, NativePointer)
                else None
            )
            if (
                not isinstance(callback_pointee, NativeBuiltin)
                or callback_pointee.name != "void"
                or callback_pointee.qualifiers.is_const
            ):
                raise NativeImportError("realtime callback context-index must identify an unqualified void* argument")
            operations = []
            for method, key in shape.operations:
                operation_name, owner_name = key.split(".", 1)
                operation = self._callback_exports.get(operation_name)
                if (
                    not isinstance(operation, NativeFunction)
                    or operation.signature.variadic
                    or operation_name not in self._realtime
                ):
                    raise NativeImportError(
                        "callback operation requires an explicitly realtime-safe fixed-arity SDK function"
                    )
                operation_names = self._parameter_names(operation.parameter_semantics)
                if operation_names.count(owner_name) != 1:
                    raise NativeImportError("callback operation owner names an unknown SDK parameter")
                position = operation_names.index(owner_name)
                if (
                    self._resource_name(operation.signature.parameters[position]) != resource
                    or key not in self._resource_borrows
                    or not self._resource_pointer_accepts(
                        operation.signature.parameters[position], self._resource_types[resource]
                    )
                ):
                    raise NativeImportError(
                        "callback operation requires a borrowed parameter of its registration owner"
                    )
                if not self._realtime_scalar(operation.signature.return_type) or any(
                    item.cf_consumed or item.ns_consumed for item in operation.parameter_semantics
                ):
                    raise NativeImportError("callback operations require non-consuming scalar-result calls")
                parameters = tuple(
                    ast.Param(type=self._realtime_parameter(value), name=operation_names[slot])
                    for slot, value in enumerate(operation.signature.parameters)
                    if slot != position
                )
                operations.append(
                    NativeRealtimeOperation(
                        method, operation_name, position, parameters, self._call_type(operation.signature.return_type)
                    )
                )
                self._resource_borrows.remove(key)
                self._realtime.remove(operation_name)
            unregister = self._callback_exports.get(selected.unregister)
            if (
                not isinstance(unregister, NativeFunction)
                or unregister.signature.variadic
                or len(unregister.signature.parameters) != 1
                or not self._realtime_scalar(unregister.signature.return_type)
            ):
                raise NativeImportError("realtime unregister requires one borrowed owner and a scalar status")
            unregister_key = f"{unregister.name}.{self._parameter_names(unregister.parameter_semantics)[0]}"
            if (
                self._resource_name(unregister.signature.parameters[0]) != resource
                or unregister_key not in self._resource_borrows
                or not self._resource_pointer_accepts(
                    unregister.signature.parameters[0], self._resource_types[resource]
                )
                or any(item.cf_consumed or item.ns_consumed for item in unregister.parameter_semantics)
            ):
                raise NativeImportError("realtime unregister must borrow its registration owner without consumption")
            self._resource_borrows.remove(unregister_key)
            arguments = tuple(
                self._realtime_parameter(value) if slot != context_index else ast.TypeExpr(base="void", pointer_depth=1)
                for slot, value in enumerate(signature.parameters)
            )
            result = self._call_type(signature.return_type)
            invocation = NativeRealtimeRegistration(
                shape.name,
                shape.invocation,
                resource,
                function,
                owner_index,
                size_index,
                tuple(self._realtime_native_spelling(value) for value in native.signature.parameters),
                tuple(operations),
                self._call_type(native.signature.return_type),
            )
            projection = NativeCallbackProjection(
                selected.interface,
                index,
                -1,
                context_index,
                arguments,
                result,
                unregister=unregister,
                activation_failure=selected.activation_failure,
                field=selected.field,
                record=shape.record,
                context_fields=selected.contexts,
                callback_context_indices=selected.context_indices,
                realtime=invocation,
            )
            payload = [
                ast.Param(type=value, name=f"argument{slot}")
                for slot, value in enumerate(arguments)
                if slot != context_index
            ]
            self._add(
                selected.interface,
                ast.InterfaceDecl(
                    name=selected.interface,
                    methods=[
                        ast.MethodSig(
                            name="invoke",
                            return_type=result,
                            params=[ast.Param(type=ast.TypeExpr(base=shape.invocation), name="invocation"), *payload],
                        )
                    ],
                ),
                ("realtime-callback", selected, self._type_identity(signature)),
            )
            origin = NativeHeaderSource(
                str(self._origin), self._origin.header, language="", invocation=shape.invocation
            )
            members = [
                ast.FieldDecl(access="private", name="_context", type=ast.TypeExpr(base="void", pointer_depth=1))
            ]
            for operation in operations:
                method = ast.MethodDecl(
                    access="public",
                    name=operation.name,
                    return_type=operation.return_type,
                    params=list(operation.parameters),
                )
                method.source_file = NativeHeaderSource(
                    str(self._origin),
                    self._origin.header,
                    language="",
                    call_contract=NativeCallContract(realtime_safe=True),
                )
                origin.methods[operation.name] = method.source_file.call_contract
                members.append(method)
            self._input_classes.append(
                ast.ClassDecl(name=shape.invocation, is_abstract=True, members=members, source_file=origin)
            )
            visible = [slot for slot in range(len(names)) if slot not in {index, size_index}]
            parameters = [
                ast.Param(
                    type=self._resource_call_type(native.signature.parameters[slot])
                    if slot == owner_index
                    else self._call_type(native.signature.parameters[slot], parameter=True),
                    name=names[slot],
                )
                for slot in visible
            ]
            fallback = ast.TypeExpr(
                base="__realtime_fn_ptr", generic_args=[result, *[parameter.type for parameter in payload]]
            )
            occupied = set(names)
            for name, value in (
                ("receiver", ast.TypeExpr(base=selected.interface)),
                ("denied", fallback),
                ("scope", ast.TypeExpr(base="CallbackScope")),
            ):
                while name in occupied:
                    name += "_"
                occupied.add(name)
                parameters.append(ast.Param(type=value, name=name))
            alias = ast.FunctionDecl(name=shape.name, return_type=ast.TypeExpr(base="CallbackState"), params=parameters)
            self._add(
                shape.name,
                alias,
                ("realtime-registration", selected),
                call_contract=NativeCallContract(callbacks=(projection,)),
            )
            self._callbacks.pop(selected.parameter)

    def _table_function_type(self, field_type, what):
        pointer = self._unqualified_native(field_type)
        signature = self._unqualified_native(pointer.pointee) if isinstance(pointer, NativePointer) else None
        if not isinstance(signature, NativeFunctionType) or signature.variadic:
            raise NativeImportError(f"callback table {what} requires a fixed-arity function pointer field")
        return signature

    def _table_context_argument(self, native, what):
        pointer = self._unqualified_native(native)
        pointee = self._unqualified_native(pointer.pointee) if isinstance(pointer, NativePointer) else None
        if not isinstance(pointee, NativeBuiltin) or pointee.name != "void" or pointee.qualifiers.is_const:
            raise NativeImportError(f"callback table {what} requires an unqualified void* context")

    def _table_record_pointer(self, native, identity, what):
        pointer = self._unqualified_native(native)
        pointee = self._unqualified_native(pointer.pointee) if isinstance(pointer, NativePointer) else None
        if (
            not isinstance(pointee, NativeRecordType)
            or pointee.identity != identity
            or self._native_is_const(pointer.pointee)
        ):
            raise NativeImportError(f"callback table {what} requires a mutable pointer to the table record")

    def _table_text_pointer(self, native, what):
        pointer = self._unqualified_native(native)
        pointee = self._unqualified_native(pointer.pointee) if isinstance(pointer, NativePointer) else None
        if (
            not isinstance(pointee, NativeBuiltin)
            or pointee.name != "char"
            or not self._native_is_const(pointer.pointee)
        ):
            raise NativeImportError(f"callback table {what} requires const char* text")

    def _project_callback_tables(self, binding):
        for resource in binding.resources:
            table = resource.table
            if table is None:
                continue
            pointer = self._resource_types[resource.name]
            record = self._unqualified_native(pointer.pointee)
            layout = self._layouts.get(record.identity) if isinstance(record, NativeRecordType) else None
            if resource.ownership != "unique" or resource.storage or layout is None or layout.record_kind != "struct":
                raise NativeImportError("callback table requires a unique pointer resource over a complete SDK struct")
            if any(field.is_anonymous or field.is_bitfield for field in layout.fields):
                raise NativeImportError("callback table fields must be ordinary named SDK fields")
            fields = {field.name: field.field_type for field in layout.fields}
            mapped = [table.context, *(field for _, field in table.methods)]
            mapped.extend(field for field in (table.label, table.reopen, table.release) if field)
            if set(mapped) != set(fields) or len(mapped) != len(fields):
                raise NativeImportError("callback table must map every SDK field exactly once")
            for name in mapped:
                storage = fields[name]
                while True:
                    if storage.qualifiers.is_const or storage.qualifiers.is_volatile or storage.qualifiers.is_restrict:
                        raise NativeImportError("callback table fields require assignable unqualified storage")
                    if not isinstance(storage, (NativeAlias, NativeQualifiedType)):
                        break
                    storage = storage.underlying
            self._table_context_argument(fields[table.context], "context field")
            methods = []
            for method, field in table.methods:
                signature = self._table_function_type(fields[field], f"method {method}")
                if table.context_index >= len(signature.parameters):
                    raise NativeImportError("callback table context-index is outside a method signature")
                self._table_context_argument(signature.parameters[table.context_index], f"method {method}")
                result = self._unqualified_native(signature.return_type)
                if not (isinstance(result, NativeBuiltin) and result.name == "void") and not self._realtime_scalar(
                    signature.return_type
                ):
                    raise NativeImportError("callback table methods require scalar or void results")
                parameters = []
                for slot, value in enumerate(signature.parameters):
                    if slot == table.context_index:
                        continue
                    try:
                        parameters.append(self._realtime_parameter(value))
                    except NativeImportError as error:
                        raise NativeImportError(
                            "callback table method arguments require SDK scalar or POD data-pointer types"
                        ) from error
                methods.append(
                    NativeCallbackTableMethod(
                        method,
                        field,
                        tuple(parameters),
                        self._call_type(signature.return_type),
                        tuple(self._realtime_native_spelling(value) for value in signature.parameters),
                        self._realtime_native_spelling(signature.return_type),
                    )
                )
            if table.label:
                signature = self._table_function_type(fields[table.label], "label")
                if len(signature.parameters) != 1:
                    raise NativeImportError("callback table label requires exactly the context argument")
                self._table_context_argument(signature.parameters[0], "label")
                self._table_text_pointer(signature.return_type, "label result")
            if table.reopen:
                signature = self._table_function_type(fields[table.reopen], "reopen")
                if len(signature.parameters) != 2:
                    raise NativeImportError("callback table reopen requires context and name arguments")
                self._table_context_argument(signature.parameters[0], "reopen")
                self._table_text_pointer(signature.parameters[1], "reopen name")
                self._table_record_pointer(signature.return_type, record.identity, "reopen result")
            if table.release:
                signature = self._table_function_type(fields[table.release], "release")
                result = self._unqualified_native(signature.return_type)
                if len(signature.parameters) != 1 or not isinstance(result, NativeBuiltin) or result.name != "void":
                    raise NativeImportError("callback table release requires one table argument and void result")
                self._table_record_pointer(signature.parameters[0], record.identity, "release")
            interface_methods = [
                ast.MethodSig(
                    name=method.name,
                    return_type=method.return_type,
                    params=[
                        ast.Param(type=value, name=f"argument{slot}") for slot, value in enumerate(method.parameters)
                    ],
                )
                for method in methods
            ]
            self._add(
                table.interface,
                ast.InterfaceDecl(name=table.interface, methods=interface_methods),
                ("callback-table", resource.name, self._type_identity(pointer)),
            )
            native_type = self._declarations[(str(self._origin), resource.name)].source_file.type_spelling
            projection = NativeCallbackTableProjection(
                resource.name,
                table.interface,
                native_type.removesuffix("*").strip() if native_type else resource.name,
                table.context,
                table.context_index,
                tuple(methods),
                table.label,
                table.reopen,
                table.release,
            )
            parameters = [ast.Param(type=ast.TypeExpr(base=table.interface), name="receiver")]
            if table.label:
                parameters.append(ast.Param(type=ast.TypeExpr(base="string"), name="label"))
            factory = ast.FunctionDecl(
                name=table.name,
                return_type=ast.TypeExpr(base=resource.name),
                params=parameters,
                body=None,
            )
            contract = NativeCallContract(
                tuple(True for _ in parameters),
                True,
                tuple(False for _ in parameters),
                False,
                resource_parameters=tuple("" for _ in parameters),
                resource_result=resource.name,
                callback_table=projection,
            )
            self._add(table.name, factory, ("callback-table-factory", resource.name), call_contract=contract)

    def _com_integer(self, native, signedness):
        """Whether `native` is COM's 32-bit integer: an HRESULT (signed) or a ULONG (unsigned)."""
        value = self._unqualified_native(native)
        return (
            isinstance(value, NativeBuiltin)
            and value.name in {"int", "unsigned int", "long", "unsigned long"}
            and value.bits == 32
            and value.signedness == signedness
        )

    def _com_iid_record(self, native):
        """The GUID record a REFIID parameter (`const IID*`) points to, or None."""
        pointer = self._unqualified_native(native)
        if not isinstance(pointer, NativePointer) or not self._native_is_const(pointer.pointee):
            return None
        record = self._unqualified_native(pointer.pointee)
        return record if isinstance(record, NativeRecordType) else None

    def _com_slot(self, field, name):
        """A COM table slot: the named fixed-arity function-pointer field, or None."""
        if field is None or field.name != name or field.is_bitfield:
            return None
        pointer = self._unqualified_native(field.field_type)
        signature = self._unqualified_native(pointer.pointee) if isinstance(pointer, NativePointer) else None
        return signature if isinstance(signature, NativeFunctionType) and not signature.variadic else None

    def _com_output(self, native):
        """The COM interface an [out] `IFoo**` parameter receives, or empty."""
        pointer = self._unqualified_native(native)
        if not isinstance(pointer, NativePointer) or self._native_is_const(pointer.pointee):
            return ""
        inner = self._unqualified_native(pointer.pointee)
        if not isinstance(inner, NativePointer) or self._native_is_const(inner.pointee):
            return ""
        name = self._resource_name(pointer.pointee)
        return name if name and self._resources[name].ownership == "com" else ""

    def _com_slot_matches(self, slot, base_slot, record, base_record):
        """A derived table's slot repeats its base's: same name and signature except This."""
        signature = self._com_slot(slot, base_slot.name)
        base = self._com_slot(base_slot, base_slot.name)
        return (
            signature is not None
            and base is not None
            and len(signature.parameters) == len(base.parameters) >= 1
            and signature.calling_convention == base.calling_convention
            and self._dispatch_receiver(signature.parameters[0], record)
            and self._dispatch_receiver(base.parameters[0], base_record)
            and self._type_identity(signature.return_type) == self._type_identity(base.return_type)
            and all(
                self._type_identity(mine) == self._type_identity(theirs)
                for mine, theirs in zip(signature.parameters[1:], base.parameters[1:], strict=True)
            )
        )

    def _com_guid_global(self, name, identity):
        """Whether `name` is a selected read-only global of the GUID record `identity`."""
        selected = self._callback_exports.get(name)
        if not isinstance(selected, NativeGlobal) or not selected.read_only:
            return False
        value = self._unqualified_native(selected.value_type)
        return isinstance(value, NativeRecordType) and value.identity == identity

    def _project_com_interfaces(self, binding):
        """Check each COM interface's lpVtbl slots 0-2 against IUnknown, and its base prefix.

        The importer reads the table's real layout: QueryInterface(This, REFIID,
        void**) returning a 32-bit signed HRESULT, then AddRef(This) and
        Release(This) returning a 32-bit unsigned ULONG. A declared base must be
        a slot-by-slot prefix whose signatures differ only in This, so widening
        to the base is static (native-interop-ownership.md section 2.4).
        """
        interfaces = [resource for resource in binding.resources if resource.ownership == "com"]
        tables = {}
        for resource in interfaces:
            record = self._unqualified_native(self._resource_types[resource.name].pointee)
            layout = self._layouts.get(record.identity)
            members = layout.fields if layout is not None and layout.record_kind == "struct" else ()
            first = members[0] if members else None
            pointer = (
                self._unqualified_native(first.field_type) if first is not None and first.name == "lpVtbl" else None
            )
            table_record = self._unqualified_native(pointer.pointee) if isinstance(pointer, NativePointer) else None
            table = self._layouts.get(table_record.identity) if isinstance(table_record, NativeRecordType) else None
            if table is None or table.record_kind != "struct":
                raise NativeImportError(
                    f"resource {resource.name}: com requires a complete record whose first field lpVtbl "
                    "points to a complete SDK table"
                )
            tables[resource.name] = (record, tuple(table.fields), first)
        # COM sinks implement these tables (_project_com_sinks).
        self._com_tables = tables
        for resource in interfaces:
            record, slots, first = tables[resource.name]
            query, add_ref, release = (
                self._com_slot(slots[index] if index < len(slots) else None, name)
                for index, name in enumerate(("QueryInterface", "AddRef", "Release"))
            )
            iid_record = self._com_iid_record(query.parameters[1]) if query and len(query.parameters) == 3 else None
            output = self._unqualified_native(query.parameters[2]) if iid_record is not None else None
            target = self._unqualified_native(output.pointee) if isinstance(output, NativePointer) else None
            if (
                iid_record is None
                or add_ref is None
                or release is None
                or len(add_ref.parameters) != 1
                or len(release.parameters) != 1
                or not all(self._dispatch_receiver(slot.parameters[0], record) for slot in (query, add_ref, release))
                or not self._com_integer(query.return_type, "signed")
                or not all(self._com_integer(slot.return_type, "unsigned") for slot in (add_ref, release))
                or self._native_is_const(output.pointee)
                or not isinstance(target, NativePointer)
                or not isinstance(self._unqualified_native(target.pointee), NativeBuiltin)
                or self._unqualified_native(target.pointee).name != "void"
            ):
                raise NativeImportError(
                    f"resource {resource.name}: lpVtbl slots 0-2 are not IUnknown-shaped "
                    "(QueryInterface, AddRef, Release)"
                )
            for slot in (query, add_ref, release):
                self._require_qualified_convention(slot)
            if not self._com_guid_global(resource.iid, iid_record.identity):
                raise NativeImportError(f"resource {resource.name}: iid {resource.iid} is not a read-only GUID global")
            if resource.base:
                base_record, base_slots, _ = tables[resource.base]
                if len(base_slots) > len(slots) or not all(
                    self._com_slot_matches(mine, theirs, record, base_record) for mine, theirs in zip(slots, base_slots)
                ):
                    raise NativeImportError(
                        f"resource {resource.name}: base {resource.base} is not a slot-by-slot prefix of its lpVtbl table"
                    )
            declaration = self._declarations[(str(self._origin), resource.name)]
            interface = NativeComInterface(
                resource.name,
                declaration.source_file.type_spelling,
                self._realtime_native_spelling(first.field_type),
                self._realtime_native_spelling(query.return_type),
                self._realtime_native_spelling(query.parameters[1]),
                resource.iid,
                # sameObject asks each object for its IUnknown identity.
                "IID_IUnknown" if self._com_guid_global("IID_IUnknown", iid_record.identity) else "",
            )
            declaration.source_file.methods[""] = NativeCallContract(com_interface=interface)
            if interface.unknown_iid:
                declaration.members.append(
                    ast.MethodDecl(
                        access="class",
                        name="sameObject",
                        return_type=ast.TypeExpr(base="bool"),
                        params=[
                            ast.Param(
                                type=ast.TypeExpr(base=resource.name, is_nullable=True, pointer_depth=1), name=name
                            )
                            for name in ("first", "second")
                        ],
                    )
                )
                declaration.source_file.methods["sameObject"] = NativeCallContract(com_interface=interface)

    def _com_method_status(self, resource, method, signature, names, outputs, copies=()):
        """How a COM method's HRESULT and its one [out] interface reach BTRC.

        With status-results a failing (negative) HRESULT throws after the
        adopted output is released, and the method returns that output, or else
        the nonnegative HRESULT. An owned-outputs result class carries the
        HRESULT and the adopted output instead. An [out] interface with neither
        form is rejected (native-interop-ownership.md section 2.4). A copied
        [out] string (copied-outputs) takes the status-results form.
        """
        key = f"{resource.name}.{method.name}"
        throws = self._status_results.pop(key, "") == "hresult"
        if len(outputs) > 1:
            raise NativeImportError(f"dispatch method {key} adopts at most one [out] interface")
        parameter = (names[outputs[0]] if names else f"argument{outputs[0]}") if outputs else ""
        output_key = f"{key}.{parameter}"
        result_class = self._owned_outputs.pop(output_key, "") if outputs else ""
        if (throws or result_class) and not self._com_integer(signature.return_type, "signed"):
            raise NativeImportError(
                f"dispatch method {key}: status = hresult and status-results require a 32-bit signed result"
            )
        if copies:
            if outputs or len(copies) > 1:
                raise NativeImportError(f"dispatch method {key} adopts at most one [out] value")
            return self._com_copied_output(key, method, signature, copies[0], names, throws)
        if not outputs:
            return replace(method, status="throw") if throws else method
        if not throws and not result_class:
            raise NativeImportError(
                f"dispatch method {key}: an [out] interface requires status-results or owned-outputs"
            )
        native = signature.parameters[outputs[0]]
        output = self._com_output(native)
        projected = replace(
            method,
            output_position=outputs[0],
            output_resource=output,
            output_spelling=self._realtime_native_spelling(self._unqualified_native(native).pointee),
        )
        if throws:
            return replace(
                projected, status="throw", return_type=ast.TypeExpr(base=output, is_nullable=True, pointer_depth=1)
            )
        if self._owned_output_statuses.get(output_key) != "hresult":
            raise NativeImportError("owned-outputs status = hresult pairs with a com interface output")
        self._owned_output_class(result_class, self._type(signature.return_type), output)
        return replace(
            projected, status="result", result_class=result_class, return_type=ast.TypeExpr(base=result_class)
        )

    def _com_copied_output(self, key, method, signature, index, names, throws):
        """A copied [out] UTF-16 string: a BSTR or CoTaskMemAlloc text the adapter copies and frees.

        The slot writes a mutable 16-bit-unit string pointer; the method returns
        its copy as `string?` (null when the slot left it null), and the
        declared free function, which must take that pointer and return void,
        releases it inside the adapter on every HRESULT.
        """
        parameter = names[index] if names else f"argument{index}"
        free = self._copied_outputs.pop(f"{key}.{parameter}")
        if not throws:
            raise NativeImportError(f"dispatch method {key}: a copied output requires status-results")
        outer = self._unqualified_native(signature.parameters[index])
        inner = self._unqualified_native(outer.pointee) if isinstance(outer, NativePointer) else None
        unit = self._unqualified_native(inner.pointee) if isinstance(inner, NativePointer) else None
        if (
            not isinstance(unit, NativeBuiltin)
            or unit.bits != 16
            or unit.signedness != "unsigned"
            or self._native_is_const(outer.pointee)
            or self._native_is_const(inner.pointee)
        ):
            raise NativeImportError(f"copied-outputs {key}.{parameter} requires a mutable UTF-16 string pointer output")
        function = self._callback_exports.get(free)
        accepted = (
            function.signature.parameters
            if isinstance(function, NativeFunction) and not function.signature.variadic
            else ()
        )
        argument = self._unqualified_native(accepted[0]) if len(accepted) == 1 else None
        result = self._unqualified_native(function.signature.return_type) if argument is not None else None
        if free == "SysFreeString":
            # SysFreeString takes the BSTR itself.
            matches = argument is not None and self._type_identity(accepted[0]) == self._type_identity(outer.pointee)
        else:
            # CoTaskMemFree takes any task-allocated block as void*.
            pointee = self._unqualified_native(argument.pointee) if isinstance(argument, NativePointer) else None
            matches = (
                isinstance(pointee, NativeBuiltin)
                and pointee.name == "void"
                and not self._native_is_const(argument.pointee)
            )
        if not matches or not isinstance(result, NativeBuiltin) or result.name != "void":
            raise NativeImportError(f"copied-outputs free {free} must take the string and return void")
        self._require_qualified_convention(function.signature)
        return replace(
            method,
            status="throw",
            output_position=index,
            output_spelling=self._realtime_native_spelling(outer.pointee),
            output_free=free,
            return_type=ast.TypeExpr(base="string", is_nullable=True),
        )

    def _owned_output_class(self, result_name, status_type, resource, offset=None):
        """The generated class an owning output returns: its status, the adopted resource and any offset."""
        if any(name == result_name for _, name in self._declarations) or any(
            value.name == result_name for value in self._input_classes
        ):
            raise NativeImportError(f"conflicting owned-output result class {result_name!r}")
        self._input_classes.append(
            ast.ClassDecl(
                name=result_name,
                members=[
                    ast.FieldDecl(access="public", name="status", type=status_type),
                    ast.FieldDecl(
                        access="public",
                        name="value",
                        type=ast.TypeExpr(base=resource, is_nullable=True, pointer_depth=1),
                    ),
                    *(
                        [ast.FieldDecl(access="public", name=offset.field, type=ast.TypeExpr(base="int"))]
                        if offset
                        else []
                    ),
                ],
                source_file=NativeGeneratedSource(self._origin),
            )
        )

    def _dispatch_context(self, resource, record, signature, what):
        """The argument at context-index takes the context field, or the object itself."""
        dispatch = resource.dispatch
        if dispatch.context_index >= len(signature.parameters):
            raise NativeImportError(f"resource {resource.name}: dispatch context-index is outside {what}")
        argument = signature.parameters[dispatch.context_index]
        if dispatch.context:
            self._table_context_argument(argument, what)
        elif not self._dispatch_receiver(argument, record):
            raise NativeImportError(f"resource {resource.name}: {what} must take the object at context-index")

    def _dispatch_receiver(self, native, record):
        """A slot's receiver argument takes a pointer to the dispatching object."""
        pointer = self._unqualified_native(native)
        pointee = self._unqualified_native(pointer.pointee) if isinstance(pointer, NativePointer) else None
        return isinstance(pointee, NativeRecordType) and pointee.identity == record.identity

    def _project_dispatch_tables(self, binding):
        """Project each mapped slot of an SDK-owned table as a method of its unique owner.

        The object owns its table: every call reloads the table pointer and the
        slot and checks both for null, so a table swapped by the SDK is honored
        and nothing is cached (native-interop-ownership.md section 2.1).
        """
        for resource in binding.resources:
            dispatch = resource.dispatch
            if dispatch is None:
                continue
            pointer = self._resource_types[resource.name]
            record = self._unqualified_native(pointer.pointee)
            layout = self._layouts.get(record.identity) if isinstance(record, NativeRecordType) else None
            if resource.storage or layout is None or layout.record_kind != "struct":
                raise NativeImportError(
                    f"resource {resource.name}: dispatch requires a unique pointer resource over a complete SDK struct"
                )
            fields = {field.name: field for field in layout.fields}
            table_field = fields.get(dispatch.table)
            table_pointer = self._unqualified_native(table_field.field_type) if table_field else None
            table_record = (
                self._unqualified_native(table_pointer.pointee) if isinstance(table_pointer, NativePointer) else None
            )
            table_layout = (
                self._layouts.get(table_record.identity) if isinstance(table_record, NativeRecordType) else None
            )
            if table_layout is None or table_layout.record_kind != "struct":
                raise NativeImportError(
                    f"resource {resource.name}: dispatch table {dispatch.table} must point to a complete SDK struct"
                )
            if dispatch.context:
                if dispatch.context not in fields:
                    raise NativeImportError(
                        f"resource {resource.name}: dispatch context {dispatch.context} is not a field"
                    )
                self._table_context_argument(fields[dispatch.context].field_type, "dispatch context field")
            table_type = self._realtime_native_spelling(table_field.field_type)
            slots = {field.name: field for field in table_layout.fields}

            methods = {}
            for method, slot in dispatch.methods:
                field = slots.get(slot)
                if field is None:
                    raise NativeImportError(f"resource {resource.name}: dispatch slot {slot} is not a table field")
                signature = self._table_function_type(field.field_type, f"dispatch method {method}")
                self._require_qualified_convention(signature)
                self._dispatch_context(resource, record, signature, f"dispatch method {method}")
                result = self._unqualified_native(signature.return_type)
                if not (isinstance(result, NativeBuiltin) and result.name == "void") and not self._realtime_scalar(
                    signature.return_type
                ):
                    raise NativeImportError("dispatch methods require scalar or void results")
                names = self._parameter_names(field.callback_parameters) if field.callback_parameters else ()
                kept = [index for index in range(len(signature.parameters)) if index != dispatch.context_index]
                parameters, resources, outputs, copies = [], [], [], []
                for index in kept:
                    native = signature.parameters[index]
                    if resource.ownership == "com":
                        # Aggregation is never supported, so no call passes an outer IUnknown.
                        parameter = names[index] if names else f"argument{index}"
                        if parameter == "pUnkOuter":
                            raise NativeImportError(
                                f"dispatch method {resource.name}.{method}: COM aggregation is not supported; "
                                "pUnkOuter must be hidden or null"
                            )
                        # A copied [out] string is hidden and returned as a BTRC string.
                        if f"{resource.name}.{method}.{parameter}" in self._copied_outputs:
                            copies.append(index)
                            continue
                        # An [in] interface is borrowed for the call; an [out]
                        # IFoo** is adopted under a declared status form.
                        borrowed = self._resource_name(native)
                        if borrowed and self._resources[borrowed].ownership == "com":
                            parameters.append(self._resource_call_type(native, borrowed))
                            resources.append(borrowed)
                            continue
                        if self._com_output(native):
                            outputs.append(index)
                            continue
                    try:
                        parameters.append(self._realtime_parameter(native))
                    except NativeImportError as error:
                        raise NativeImportError(
                            "dispatch method arguments require SDK scalar or POD data-pointer types"
                        ) from error
                    resources.append("")
                visible = [index for index in kept if index not in outputs and index not in copies]
                projected = NativeDispatchMethod(
                    method,
                    slot,
                    tuple(names[index] if names else f"argument{index}" for index in visible),
                    tuple(parameters),
                    self._call_type(signature.return_type),
                    tuple(self._realtime_native_spelling(signature.parameters[index]) for index in visible),
                    self._realtime_native_spelling(signature.return_type),
                    table_type,
                    resources=tuple(resources) if resource.ownership == "com" else (),
                )
                if resource.ownership == "com":
                    projected = self._com_method_status(resource, projected, signature, names, outputs, copies)
                methods[method] = projected
            if dispatch.release:
                field = slots.get(dispatch.release)
                if field is None:
                    raise NativeImportError(
                        f"resource {resource.name}: dispatch release slot {dispatch.release} is not a table field"
                    )
                signature = self._table_function_type(field.field_type, "dispatch release")
                self._require_qualified_convention(signature)
                result = self._unqualified_native(signature.return_type)
                if len(signature.parameters) != 1 or not isinstance(result, NativeBuiltin) or result.name != "void":
                    raise NativeImportError("dispatch release requires one object argument and a void result")
                self._dispatch_context(resource, record, signature, "dispatch release")
                methods[""] = NativeDispatchMethod(
                    "", dispatch.release, (), (), ast.TypeExpr(base="void"), (), "void", table_type
                )
            declaration = self._declarations[(str(self._origin), resource.name)]
            for method in methods.values():
                if not method.name:
                    continue
                declaration.members.append(
                    ast.MethodDecl(
                        name=method.name,
                        return_type=method.return_type,
                        params=[
                            ast.Param(type=value, name=name)
                            for name, value in zip(method.names, method.parameters, strict=True)
                        ],
                        access="public",
                    )
                )
            declaration.source_file.methods.update(
                {name: NativeCallContract(dispatch_method=method) for name, method in methods.items()}
            )

    # The IUnknown methods, as a sink handler would spell them.
    _COM_UNKNOWN_METHODS: ClassVar[frozenset[str]] = frozenset({"queryInterface", "addRef", "release"})

    def _com_slot_signature(self, resource, slot, what):
        """The signature of a named slot of a COM resource's lpVtbl table."""
        _, slots, _ = self._com_tables[resource]
        field = next((candidate for candidate in slots if candidate.name == slot), None)
        signature = self._com_slot(field, slot)
        if signature is None:
            raise NativeImportError(f"{what}: slot {slot} is not a function pointer of {resource}'s table")
        return signature

    def _project_com_sinks(self, binding):
        """Generate each COM sink: its handler interface and its registration factory (M2).

        The sink implements a selected `com` resource's table. Every slot after
        IUnknown's becomes a method of the BTRC handler interface, named by
        the slot with a lowercase first letter, and must return a 32-bit signed
        HRESULT. QueryInterface answers IID_IUnknown, the resource's IID and its
        bases'. `register` is the source's Advise(sink, cookie*) and
        `unregister` its Unadvise(cookie) (native-interop-ownership.md section
        2.4).
        """
        resources = {resource.name: resource for resource in binding.resources}
        for sink in binding.com_sinks:
            resource = resources[sink.resource]
            what = f"com-sinks {sink.resource}"
            record, slots, first = self._com_tables[sink.resource]
            interface = self._declarations[(str(self._origin), sink.resource)].source_file.methods[""].com_interface
            if not interface.unknown_iid:
                raise NativeImportError(
                    f"{what}: a com sink answers IID_IUnknown, which must be a read-only GUID global"
                )
            table_record = self._unqualified_native(self._unqualified_native(first.field_type).pointee)
            if not table_record.tag_name:
                raise NativeImportError(f"{what}: the sink's lpVtbl table must be a tagged struct")
            query, add_ref = (
                self._com_slot(slots[index], name) for index, name in enumerate(("QueryInterface", "AddRef"))
            )
            methods, signatures = [], []
            for field in slots[3:]:
                signature = self._com_slot(field, field.name)
                if signature is None:
                    raise NativeImportError(f"{what}: sink slot {field.name} is not a fixed-arity function pointer")
                self._require_qualified_convention(signature)
                name = field.name[:1].lower() + field.name[1:]
                if name in self._COM_UNKNOWN_METHODS:
                    raise NativeImportError(f"{what}: sink method {field.name} collides with IUnknown")
                if any(method.name == name for method in methods):
                    raise NativeImportError(f"{what}: sink methods {name} must have distinct names")
                if not signature.parameters or not self._dispatch_receiver(signature.parameters[0], record):
                    raise NativeImportError(f"{what}: sink method {field.name} must take the sink first")
                if not self._com_integer(signature.return_type, "signed"):
                    raise NativeImportError(f"{what}: sink method {field.name} must return a 32-bit signed HRESULT")
                names = self._parameter_names(field.callback_parameters) if field.callback_parameters else ()
                parameters = []
                for index, native in enumerate(signature.parameters[1:], 1):
                    try:
                        parameters.append(
                            ast.Param(
                                type=self._realtime_parameter(native),
                                name=names[index] if names else f"argument{index}",
                            )
                        )
                    except NativeImportError as error:
                        raise NativeImportError(
                            f"{what}: sink method {field.name} arguments require SDK scalar or POD data-pointer types"
                        ) from error
                methods.append(
                    NativeComSinkMethod(
                        name,
                        field.name,
                        tuple(self._realtime_native_spelling(value) for value in signature.parameters),
                        self._realtime_native_spelling(signature.return_type),
                    )
                )
                signatures.append(
                    ast.MethodSig(name=name, return_type=self._call_type(signature.return_type), params=parameters)
                )
            self._add(
                sink.interface,
                ast.InterfaceDecl(name=sink.interface, methods=signatures),
                ("com-sink", sink.resource, self._type_identity(self._resource_types[sink.resource])),
            )
            # QueryInterface answers IID_IUnknown, the sink's IID and its bases'.
            chain, current = [], resource
            while current is not None:
                chain.append(current)
                current = resources.get(current.base) if current.base else None
            iids = ("IID_IUnknown", *(value.iid for value in chain if value.iid != "IID_IUnknown"))
            # Advise(sink, cookie*) and Unadvise(cookie) on the source.
            source_name, _, register_name = sink.register.partition(".")
            unregister_name = sink.unregister.partition(".")[2]
            source = self._declarations[(str(self._origin), source_name)].source_file
            register = source.methods[register_name].dispatch_method
            unregister = source.methods[unregister_name].dispatch_method
            # The sink widens statically to its own interface or any base.
            accepted = {value.name for value in chain}
            sinks = [index for index, value in enumerate(register.resources) if value]
            advise = self._com_slot_signature(source_name, register.slot, what)
            cookie_index = 1 - sinks[0] if len(register.parameters) == 2 and len(sinks) == 1 else -1
            cookie = self._unqualified_native(advise.parameters[cookie_index + 1]) if cookie_index >= 0 else None
            unit = self._unqualified_native(cookie.pointee) if isinstance(cookie, NativePointer) else None
            if (
                register.output_position >= 0
                or cookie_index < 0
                or register.resources[sinks[0]] not in accepted
                or not isinstance(unit, NativeBuiltin)
                or not self._realtime_scalar(unit)
                or unit.name in {"bool", "_Bool", "float", "double", "long double"}
                or self._native_is_const(cookie.pointee)
                or not self._com_integer(advise.return_type, "signed")
            ):
                raise NativeImportError(
                    f"{what}: register {sink.register} must take the sink and a cookie pointer and return an HRESULT"
                )
            unadvise = self._com_slot_signature(source_name, unregister.slot, what)
            if (
                len(unregister.parameters) != 1
                or unregister.output_position >= 0
                or any(unregister.resources)
                or len(unadvise.parameters) != 2
                or self._type_identity(cookie.pointee) != self._type_identity(unadvise.parameters[1])
                or not self._com_integer(unadvise.return_type, "signed")
            ):
                raise NativeImportError(
                    f"{what}: unregister {sink.unregister} must take the register's cookie and return an HRESULT"
                )
            source_interface = source.methods[""].com_interface
            projection = NativeComSink(
                sink.resource,
                sink.interface,
                interface.native_type,
                interface.table_type,
                f"struct {table_record.tag_name}",
                tuple(self._realtime_native_spelling(value) for value in query.parameters),
                self._realtime_native_spelling(add_ref.parameters[0]),
                self._realtime_native_spelling(add_ref.return_type),
                interface.status_type,
                iids,
                tuple(methods),
                source_name,
                source_interface.native_type,
                source_interface.table_type,
                register_name,
                register.slot,
                register.native_return,
                sinks[0],
                register.native_parameters[sinks[0]],
                self._realtime_native_spelling(cookie.pointee),
                unregister_name,
                unregister.slot,
                unregister.native_return,
                sink.activation_failure,
            )
            token = ast.TypeExpr(
                base="OwnedClosure",
                generic_args=[
                    ast.TypeExpr(
                        base="__fn_ptr",
                        generic_args=[ast.TypeExpr(base="void"), ast.TypeExpr(base="void", pointer_depth=1)],
                    )
                ],
            )
            parameters = [
                ast.Param(type=ast.TypeExpr(base=source_name), name="source"),
                ast.Param(type=ast.TypeExpr(base=sink.interface), name="receiver"),
                ast.Param(type=ast.TypeExpr(base="CallbackScope"), name="scope"),
            ]
            factory = ast.FunctionDecl(
                name=sink.name,
                return_type=ast.TypeExpr(
                    base="CallbackContext", generic_args=[ast.TypeExpr(base=sink.interface), token]
                ),
                params=parameters,
                body=None,
            )
            contract = NativeCallContract(
                tuple(True for _ in parameters),
                True,
                tuple(False for _ in parameters),
                False,
                resource_parameters=tuple("" for _ in parameters),
                com_sink=projection,
            )
            self._add(sink.name, factory, ("com-sink-factory", sink.resource), call_contract=contract)

    def _project_callbacks(self, declaration):
        projections = []
        names = [parameter.name for parameter in declaration.parameter_semantics]
        prefix = declaration.name + "."
        known = {prefix + name for name in names}
        for key in self._callbacks:
            if key.startswith(prefix) and key not in known:
                raise NativeImportError(f"callbacks names an unknown function parameter: {key}")
        for index, name in enumerate(names):
            selected = self._callbacks.get(f"{declaration.name}.{name}")
            if selected is not None and selected.realtime is not None:
                continue
            binding = self._callbacks.pop(f"{declaration.name}.{name}", None)
            if binding is None:
                continue
            if binding.lifetime == "instantiated":
                projections.append(self._project_instantiated(declaration, binding, index))
                continue
            if binding.action_parameter:
                projections.append(self._project_control_action(declaration, binding, index))
                continue
            if binding.action_setter:
                projections.append(self._project_action(declaration, binding, index))
                continue
            if binding.methods:
                projections.append(self._project_delegate(declaration, binding, index))
                continue
            native = self._unqualified_native(declaration.signature.parameters[index])
            record_name = ""
            record_contexts = []
            if binding.field:
                if not isinstance(native, NativeRecordType) or native.identity not in self._layouts:
                    raise NativeImportError("callback field requires a complete by-value record parameter")
                layout = self._layouts[native.identity]
                fields = {field.name: field.field_type for field in layout.fields}
                if layout.record_kind != "struct" or any(
                    name not in fields for name in (binding.field, *binding.contexts)
                ):
                    raise NativeImportError("callback field/context must identify fields of the native struct")
                if binding.field in binding.contexts:
                    raise NativeImportError("callback field and context must be distinct")
                for storage in (fields[name] for name in (binding.field, *binding.contexts)):
                    while True:
                        if (
                            storage.qualifiers.is_const
                            or storage.qualifiers.is_volatile
                            or storage.qualifiers.is_restrict
                        ):
                            raise NativeImportError("callback fields require assignable unqualified storage")
                        if not isinstance(storage, (NativeAlias, NativeQualifiedType)):
                            break
                        storage = storage.underlying
                record_name = self._call_type(declaration.signature.parameters[index]).base
                record_contexts = [fields[name] for name in binding.contexts]
                native = self._unqualified_native(fields[binding.field])
            is_block = isinstance(native, NativeObjectiveCBlock)
            if is_block != isinstance(declaration, NativeObjectiveCMethod):
                raise NativeImportError(
                    f"callback {binding.parameter}: Objective-C method callbacks require block parameters"
                )
            context_index = -1
            callback_context_indices = binding.context_indices
            callback_context_index = callback_context_indices[0] if callback_context_indices else -1
            if is_block:
                qualified = declaration.signature.parameters[index]
                while True:
                    if qualified.qualifiers.is_volatile or qualified.qualifiers.is_restrict:
                        raise NativeImportError("unsupported Objective-C block qualifiers")
                    if qualified.qualifiers.nullability not in {"unannotated", "nullable", "nonnull"}:
                        raise NativeImportError("unsupported Objective-C block nullability")
                    if not isinstance(qualified, (NativeAlias, NativeQualifiedType)):
                        break
                    qualified = qualified.underlying
                if binding.contexts or binding.context_indices:
                    raise NativeImportError(
                        f"callback {binding.parameter}: block context is compiler-owned; omit context/context-index"
                    )
                signature = self._unqualified_native(native.signature)
            else:
                if not binding.field and any(names.count(context) != 1 for context in binding.contexts):
                    raise NativeImportError(f"callback {binding.parameter}: context must identify one native parameter")
                context_index = -1 if binding.field else names.index(binding.contexts[0])
                signature = self._unqualified_native(native.pointee) if isinstance(native, NativePointer) else None
            stored_c = binding.lifetime == "stored" and not is_block
            registration_contexts = tuple(names.index(context) for context in binding.contexts) if stored_c else ()
            if not isinstance(signature, NativeFunctionType) or signature.variadic:
                raise NativeImportError(f"callback {binding.parameter}: expected a nonvariadic function pointer")
            if is_block:
                callback_context_index = len(signature.parameters)
                callback_context_indices = (callback_context_index,)
            if not is_block and any(position >= len(signature.parameters) for position in callback_context_indices):
                raise NativeImportError(f"callback {binding.parameter}: context-index is outside the native signature")
            context_slots = (
                [
                    *(
                        record_contexts
                        if binding.field
                        else [declaration.signature.parameters[position] for position in registration_contexts]
                        if stored_c
                        else [declaration.signature.parameters[context_index]]
                    ),
                    *(signature.parameters[position] for position in callback_context_indices),
                ]
                if not is_block
                else []
            )
            context_spelling = ""
            for context in context_slots:
                if stored_c and self._pointer_width_integer(context):
                    # Slots may spell different typedefs of one integer
                    # (UINT_PTR, DWORD_PTR); conversions use the shared type.
                    spelling = self._unqualified_native(context).name
                else:
                    pointer = self._unqualified_native(context)
                    pointee = self._unqualified_native(pointer.pointee) if isinstance(pointer, NativePointer) else None
                    if not isinstance(pointee, NativeBuiltin) or pointee.name != "void" or pointee.qualifiers.is_const:
                        raise NativeImportError(
                            f"callback {binding.parameter}: context must be an unqualified void pointer"
                            + (" or a pointer-width integer" if stored_c else "")
                        )
                    spelling = "pointer"
                if context_spelling and spelling != context_spelling:
                    raise NativeImportError(f"callback {binding.parameter}: context slots must share one type")
                context_spelling = spelling
            for position in binding.owned_arguments:
                if position >= len(signature.parameters) or position in callback_context_indices:
                    raise NativeImportError("callback owned-arguments must identify resource payload parameters")
                if not self._resource_name(signature.parameters[position]):
                    raise NativeImportError("callback owned-arguments requires a declared native resource")
            projected = []
            string_arguments = []
            for position, parameter in enumerate(signature.parameters):
                if position in callback_context_indices:
                    projected.append(
                        self._call_type(parameter, parameter=True)
                        if context_spelling not in {"", "pointer"}
                        else ast.TypeExpr(base="void", pointer_depth=1)
                    )
                    continue
                if stored_c and self._opaque_handle(parameter):
                    # Borrowed for the call: BTRC can neither dereference nor own it.
                    projected.append(self._call_type(parameter, parameter=True))
                    continue
                scalar = self._unqualified_native(parameter)
                if isinstance(scalar, NativeRecordType) and scalar.identity in self._string_views:
                    if is_block or binding.lifetime != "one-shot":
                        raise NativeImportError("string-views currently requires a C one-shot callback")
                    string_arguments.append((position, self._string_views[scalar.identity]))
                    self._used_string_views.add(scalar.identity)
                    projected.append(ast.TypeExpr(base="string"))
                    continue
                if position in binding.owned_arguments:
                    projected.append(self._resource_call_type(parameter))
                    continue
                if is_block and isinstance(scalar, NativeObjectiveCObject):
                    projected.append(self._objective_c_type(parameter, parameter=True))
                    continue
                if not isinstance(scalar, (NativeBuiltin, NativeEnumType)):
                    raise NativeImportError(
                        f"callback {binding.parameter}: non-scalar arguments require a borrow mapping"
                    )
                projected.append(
                    self._objective_c_scalar(parameter) if is_block else self._call_type(parameter, parameter=True)
                )
            object_result = is_block and isinstance(
                self._unqualified_native(signature.return_type), NativeObjectiveCObject
            )
            if object_result and binding.lifetime != "stored":
                raise NativeImportError("object callback results require a stored Objective-C block")
            if not object_result and not isinstance(
                self._unqualified_native(signature.return_type), (NativeBuiltin, NativeEnumType)
            ):
                raise NativeImportError(
                    f"callback {binding.parameter}: non-scalar results require an ownership mapping"
                )
            if is_block:
                projected.append(ast.TypeExpr(base="void", pointer_depth=1))
            result = (
                self._objective_c_type(signature.return_type)
                if object_result
                else self._objective_c_scalar(signature.return_type)
                if is_block
                else self._call_type(signature.return_type)
            )
            unregister = None
            if binding.lifetime == "one-shot":
                native_result = self._unqualified_native(declaration.signature.return_type)
                if is_block and declaration.parameter_semantics[index].no_escape:
                    raise NativeImportError("one-shot requires an escaping Objective-C block")
                if result.base != "void":
                    raise NativeImportError(
                        "one-shot currently requires void native and callback results"
                        if is_block
                        else "one-shot currently requires void callback results"
                    )
                if is_block:
                    if not isinstance(native_result, NativeBuiltin) or native_result.name != "void":
                        raise NativeImportError("one-shot currently requires void native and callback results")
                else:
                    self._require_completion_value(declaration.signature.return_type)
            unregister_arguments = ()
            if stored_c:
                unregister, unregister_arguments = self._stored_c_unregister(
                    declaration, binding, index, registration_contexts, names
                )
            elif binding.lifetime == "stored":
                unregister = self._callback_exports.get(binding.unregister)
                if not is_block or declaration.parameter_semantics[index].no_escape:
                    raise NativeImportError("stored callback requires an escaping Objective-C block")
                if (
                    not isinstance(unregister, NativeObjectiveCMethod)
                    or len(unregister.signature.parameters) > 1
                    or unregister.signature.variadic
                ):
                    raise NativeImportError(
                        "stored callback unregister requires a method with at most one token argument"
                    )
                cancellation_result = self._unqualified_native(unregister.signature.return_type)
                if (
                    not isinstance(cancellation_result, NativeBuiltin)
                    or cancellation_result.name != "void"
                    or unregister.consumes_self
                    or any(
                        parameter.cf_consumed or parameter.ns_consumed for parameter in unregister.parameter_semantics
                    )
                ):
                    raise NativeImportError("stored callback unregister requires a non-consuming void result")
                token = self._unqualified_native(declaration.signature.return_type)
                token_name = declaration.receiver if declaration.related_result else getattr(token, "name", "")
                if not isinstance(token, NativeObjectiveCObject):
                    raise NativeImportError("stored callback requires a native object cancellation token")
                if unregister.signature.parameters:
                    self._objective_c_type(unregister.signature.parameters[0], parameter=True)
                    argument = self._unqualified_native(unregister.signature.parameters[0])
                    if (
                        declaration.class_method != unregister.class_method
                        or declaration.receiver != unregister.receiver
                        or not isinstance(argument, NativeObjectiveCObject)
                        or argument.class_object
                        or argument.protocols
                        or argument.type_arguments
                        or argument.name not in {token_name, "id", ""}
                    ):
                        raise NativeImportError(
                            "stored callback unregister must accept the token on its registration receiver"
                        )
                elif unregister.class_method or not declaration.class_method or token_name != unregister.receiver:
                    raise NativeImportError("stored callback requires a factory returning its unregister receiver")
            if binding.executor == "main" and (not is_block or binding.lifetime != "stored"):
                raise NativeImportError(
                    f"callback {binding.parameter}: executor main requires a stored Objective-C block"
                )
            method = ast.MethodSig(
                name="invoke",
                return_type=result,
                params=[
                    ast.Param(type=parameter, name=f"argument{position}")
                    for position, parameter in enumerate(
                        parameter for index, parameter in enumerate(projected) if index not in callback_context_indices
                    )
                ],
            )
            self._add(
                binding.interface,
                ast.InterfaceDecl(name=binding.interface, methods=[method]),
                (
                    "callback-interface",
                    self._type_identity(signature.return_type),
                    tuple(
                        self._type_identity(parameter)
                        for position, parameter in enumerate(signature.parameters)
                        if position not in callback_context_indices
                    ),
                ),
            )
            projections.append(
                NativeCallbackProjection(
                    binding.interface,
                    index,
                    context_index,
                    callback_context_index,
                    tuple(projected),
                    result,
                    tuple(self._block_type_spelling(parameter) for parameter in signature.parameters)
                    if is_block
                    else (),
                    self._block_type_spelling(signature.return_type) if is_block else "",
                    unregister,
                    binding.activation_failure,
                    one_shot=binding.lifetime == "one-shot",
                    owned_arguments=binding.owned_arguments,
                    field=binding.field,
                    record=record_name,
                    context_fields=binding.contexts if binding.field else (),
                    callback_context_indices=callback_context_indices,
                    string_arguments=tuple(string_arguments),
                    registration_contexts=registration_contexts,
                    context_spelling=context_spelling if stored_c else "",
                    registration_status=binding.registration_status,
                    unregister_status=binding.unregister_status,
                    unregister_arguments=unregister_arguments,
                    registration_result=self._call_type(declaration.signature.return_type) if stored_c else None,
                    unregister_result=self._call_type(unregister.signature.return_type) if stored_c else None,
                    main_executor=binding.executor == "main",
                )
            )
        occupied = [
            index
            for projection in projections
            for index in (
                projection.parameter_index,
                *(
                    getattr(projection, "registration_contexts", ())
                    or ((projection.context_index,) if projection.context_index >= 0 else ())
                ),
            )
            if index >= 0
        ]
        if len(set(occupied)) != len(occupied):
            raise NativeImportError(
                f"{declaration.name}: callback and context parameters must be distinct and unshared"
            )
        return tuple(projections)

    def _pointer_width_integer(self, native):
        """An unqualified, non-enum integer of the target's pointer width (uintptr_t, DWORD_PTR)."""
        if native.qualifiers.is_const or native.qualifiers.is_volatile:
            return False
        scalar = self._unqualified_native(native)
        return (
            isinstance(scalar, NativeBuiltin)
            and scalar.name not in {"bool", "_Bool", "char", "signed char", "unsigned char", "float", "double"}
            and scalar.signedness in {"signed", "unsigned"}
            and scalar.bits == self._pointer_bits
        )

    def _opaque_handle(self, native):
        """A pointer to an SDK record reached only through pointers (HWND, ALooper*)."""
        pointer = self._unqualified_native(native)
        record = self._unqualified_native(pointer.pointee) if isinstance(pointer, NativePointer) else None
        return isinstance(record, NativeRecordType) and (record.opaque or not record.complete)

    def _stored_c_unregister(self, declaration, binding, index, registration_contexts, names):
        """Check a stored C registration's unregister call and how each argument is supplied.

        Each unregister parameter repeats the registration parameter of the
        same name and type: the callback becomes the same generated function,
        a context slot the same context, and any other parameter a value the
        registration captures (`captured-handles`).
        """
        if declaration.parameter_semantics[index].no_escape:
            raise NativeImportError("a stored C registration requires an escaping callback parameter")
        unregister = self._callback_exports.get(binding.unregister)
        if not isinstance(unregister, NativeFunction) or unregister.signature.variadic:
            raise NativeImportError("stored C registration unregister requires a selected C function")
        self._require_qualified_convention(unregister.signature)
        for function, status, what in (
            (declaration, binding.registration_status, "registration-status"),
            (unregister, binding.unregister_status, "unregister-status"),
        ):
            result = self._unqualified_native(function.signature.return_type)
            void = isinstance(result, NativeBuiltin) and result.name == "void"
            integral = (
                isinstance(result, (NativeBuiltin, NativeEnumType))
                and not void
                and (isinstance(result, NativeEnumType) or result.signedness in {"signed", "unsigned"})
            )
            if (void and status) or (integral and not status) or not (void or integral):
                raise NativeImportError(
                    f"{function.name}: {what} must describe an integral result, or be omitted for void"
                )
            if function.returned_ownership != "unspecified" or any(
                parameter.cf_consumed or parameter.ns_consumed for parameter in function.parameter_semantics
            ):
                raise NativeImportError(f"{function.name}: stored C registrations require non-consuming functions")
        unregister_names = self._parameter_names(unregister.parameter_semantics)
        arguments = []
        captured = set()
        for position, name in enumerate(unregister_names):
            if name not in names:
                raise NativeImportError(f"unregister parameter {name} must repeat a registration parameter")
            source = names.index(name)
            if self._type_identity(unregister.signature.parameters[position]) != self._type_identity(
                declaration.signature.parameters[source]
            ):
                raise NativeImportError(f"unregister parameter {name} must have its registration parameter's type")
            if source == index:
                arguments.append(("callback",))
            elif source in registration_contexts:
                arguments.append(("context",))
            else:
                if name not in binding.captured_handles:
                    raise NativeImportError(f"unregister parameter {name} must be listed in captured-handles")
                native = declaration.signature.parameters[source]
                scalar = self._unqualified_native(native)
                if not self._opaque_handle(native) and not isinstance(scalar, (NativeBuiltin, NativeEnumType)):
                    raise NativeImportError(f"captured-handles.{name} must be a scalar or an opaque handle")
                captured.add(name)
                arguments.append(("captured", source))
        if set(binding.captured_handles) != captured:
            raise NativeImportError("captured-handles must name registration parameters the unregister call takes")
        return unregister, tuple(arguments)

    def _project_action(self, declaration, binding, index):
        getter = self._callback_exports.get(binding.slot_getter)
        setter = self._callback_exports.get(binding.action_setter)
        action_getter = self._callback_exports.get(binding.action_getter)
        operations = ((declaration, 1), (getter, 0), (setter, 1), (action_getter, 0))
        if (
            index != 0
            or any(
                not isinstance(operation, NativeObjectiveCMethod)
                or operation.class_method
                or operation.protocol_owner
                or operation.optional
                or operation.receiver != declaration.receiver
                or operation.signature.variadic
                or len(operation.signature.parameters) != arity
                or operation.consumes_self
                or operation.returns_inner_pointer
                or operation.returned_ownership != "unspecified"
                or any(parameter.cf_consumed or parameter.ns_consumed for parameter in operation.parameter_semantics)
                for operation, arity in operations
            )
            or len({operation.name for operation, _ in operations}) != 4
        ):
            raise NativeImportError("action binding requires distinct non-consuming instance target/action accessors")
        if any(
            self._objective_c_scalar(operation.signature.return_type).base != "void"
            for operation in (declaration, setter)
        ):
            raise NativeImportError("action setters must return void")
        for native in (declaration.signature.parameters[0], getter.signature.return_type):
            value = self._unqualified_native(native)
            if (
                not isinstance(value, NativeObjectiveCObject)
                or value.name not in {"", "id"}
                or value.protocols
                or value.class_object
                or value.type_arguments
                or self._call_nullability(native) != "nullable"
            ):
                raise NativeImportError("action target requires nullable id setter and getter")
            self._objective_c_type(native, cancellation_token=True)
        for native in (setter.signature.parameters[0], action_getter.signature.return_type):
            value = self._unqualified_native(native)
            if (
                not isinstance(value, NativePointer)
                or not isinstance(value.pointee, NativeBuiltin)
                or value.pointee.name != "SEL"
                or self._call_nullability(native) != "nullable"
            ):
                raise NativeImportError("action selector requires nullable SEL setter and getter")
        result = ast.TypeExpr(base="void")
        self._add(
            binding.interface,
            ast.InterfaceDecl(
                name=binding.interface, methods=[ast.MethodSig(name="invoke", return_type=result, params=[])]
            ),
            ("action-interface",),
        )
        invocation = NativeCallbackProjection(
            binding.interface, index, -1, 0, (ast.TypeExpr(base="void", pointer_depth=1),), result, native_return="void"
        )
        return NativeActionProjection(
            binding.interface,
            index,
            declaration,
            binding.activation_failure,
            getter,
            setter,
            action_getter,
            (invocation,),
        )

    def _project_control_action(self, declaration, binding, index):
        unregister = self._callback_exports.get(binding.unregister)
        names = [parameter.name for parameter in declaration.parameter_semantics]
        if (
            not isinstance(declaration, NativeObjectiveCMethod)
            or not isinstance(unregister, NativeObjectiveCMethod)
            or any(
                operation.class_method
                or operation.protocol_owner
                or operation.optional
                or operation.signature.variadic
                or operation.consumes_self
                or operation.returns_inner_pointer
                or operation.returned_ownership != "unspecified"
                or any(parameter.cf_consumed or parameter.ns_consumed for parameter in operation.parameter_semantics)
                or self._objective_c_scalar(operation.signature.return_type).base != "void"
                for operation in (declaration, unregister)
            )
            or unregister.receiver != declaration.receiver
            or unregister.name == declaration.name
            or [parameter.name for parameter in unregister.parameter_semantics] != names
        ):
            raise NativeImportError(
                "control action requires void instance add and remove methods with the same parameters"
            )
        if binding.action_parameter not in names or names.index(binding.action_parameter) == index:
            raise NativeImportError("control action-parameter must name the registration's selector parameter")
        action_index = names.index(binding.action_parameter)
        for operation in (declaration, unregister):
            target = self._unqualified_native(operation.signature.parameters[index])
            if (
                not isinstance(target, NativeObjectiveCObject)
                or target.name not in {"", "id"}
                or target.protocols
                or target.class_object
                or target.type_arguments
                or self._call_nullability(operation.signature.parameters[index]) != "nullable"
            ):
                raise NativeImportError("control action target requires nullable id")
            self._objective_c_type(operation.signature.parameters[index], cancellation_token=True)
            action = self._unqualified_native(operation.signature.parameters[action_index])
            if (
                not isinstance(action, NativePointer)
                or not isinstance(action.pointee, NativeBuiltin)
                or action.pointee.name != "SEL"
            ):
                raise NativeImportError("control action-parameter requires SEL")
        captured = []
        for position, name in enumerate(names):
            if position in {index, action_index}:
                continue
            if name not in binding.captured_handles:
                raise NativeImportError(f"control action parameter {name} must be listed in captured-handles")
            native = declaration.signature.parameters[position]
            if self._type_identity(native) != self._type_identity(unregister.signature.parameters[position]):
                raise NativeImportError(f"unregister parameter {name} must repeat the registration's type")
            if not isinstance(self._unqualified_native(native), (NativeBuiltin, NativeEnumType)):
                raise NativeImportError(f"captured-handles.{name} must be a scalar")
            captured.append(position)
        if set(binding.captured_handles) != {names[position] for position in captured}:
            raise NativeImportError("captured-handles must name registration parameters the unregister call takes")
        result = ast.TypeExpr(base="void")
        self._add(
            binding.interface,
            ast.InterfaceDecl(
                name=binding.interface, methods=[ast.MethodSig(name="invoke", return_type=result, params=[])]
            ),
            ("action-interface",),
        )
        invocation = NativeCallbackProjection(
            binding.interface, index, -1, 0, (ast.TypeExpr(base="void", pointer_depth=1),), result, native_return="void"
        )
        return NativeControlActionProjection(
            binding.interface,
            index,
            unregister,
            binding.activation_failure,
            action_index,
            tuple(captured),
            (invocation,),
        )

    def _project_delegate(self, declaration, binding, index):
        getter = self._callback_exports.get(binding.slot_getter)
        if (
            not isinstance(declaration, NativeObjectiveCMethod)
            or declaration.class_method
            or index != 0
            or len(declaration.signature.parameters) != 1
            or self._objective_c_scalar(declaration.signature.return_type).base != "void"
            or not isinstance(getter, NativeObjectiveCMethod)
            or getter.class_method
            or getter.optional
            or getter.signature.parameters
            or getter.signature.variadic
            or getter.receiver != declaration.receiver
            or getter.consumes_self
            or getter.returns_inner_pointer
            or getter.returned_ownership != "unspecified"
        ):
            raise NativeImportError("delegate slot requires an instance void setter and matching non-consuming getter")
        argument = self._unqualified_native(declaration.signature.parameters[0])
        result = self._unqualified_native(getter.signature.return_type)
        if (
            not isinstance(argument, NativeObjectiveCObject)
            or argument.name not in {"", "id"}
            or argument.class_object
            or argument.type_arguments
            or len(argument.protocols) != 1
            or not isinstance(result, NativeObjectiveCObject)
            or (result.name, result.protocols, result.class_object, result.type_arguments)
            != (argument.name, argument.protocols, argument.class_object, argument.type_arguments)
            or not self._objective_c_type(declaration.signature.parameters[0], cancellation_token=True).is_nullable
            or not self._objective_c_type(getter.signature.return_type, cancellation_token=True).is_nullable
        ):
            raise NativeImportError("delegate slot requires matching nullable id<Protocol> setter and getter")
        protocol = argument.protocols[0]
        methods = self._protocol_methods(binding, index, protocol)
        return NativeDelegateProjection(
            binding.interface, index, declaration, binding.activation_failure, getter, protocol, methods
        )

    def _callback_method_name(self, binding, method):
        """Choose the receiver method while retaining the SDK selector separately."""
        name = dict(binding.method_names).get(method.name)
        if name is None:
            return method.selector.split(":", 1)[0]
        if (
            name in self._grammar.load().keywords
            or name.startswith("__")
            or (len(name) > 1 and name[0] == "_" and "A" <= name[1] <= "Z")
        ):
            raise NativeImportError(f"callback method-names requires a nonreserved BTRC identifier: {name}")
        return name

    def _protocol_methods(self, binding, index, protocol, *, object_results=False, overrides=()):
        """Project the selected protocol methods into the binding's interface.

        Every method must be a non-consuming instance requirement of
        `protocol`; an empty `protocol` takes the first method's protocol.
        Instantiated adapters may also return managed Objective-C objects
        (`object_results`): the receiver's claim is transferred to the SDK.
        A subclass adapter's checked instance `overrides` join the same
        interface after the protocol methods.
        """
        methods = []
        names = set()
        signatures = []
        identities = []
        selected = []
        for symbol in binding.methods:
            method = self._callback_exports.get(symbol)
            if not protocol and isinstance(method, NativeObjectiveCMethod) and method.protocol_owner:
                protocol = method.receiver
            if (
                not isinstance(method, NativeObjectiveCMethod)
                or not method.protocol_owner
                or method.receiver != protocol
                or method.class_method
                or method.signature.variadic
                or method.consumes_self
                or method.returns_inner_pointer
                or method.returned_ownership != "unspecified"
                or any(parameter.cf_consumed or parameter.ns_consumed for parameter in method.parameter_semantics)
            ):
                raise NativeImportError(
                    f"delegate method requires a non-consuming instance method of {protocol or 'one protocol'}: {symbol}"
                )
            selected.append(method)
        for method in (*selected, *overrides):
            name = self._callback_method_name(binding, method)
            if name in names:
                raise NativeImportError(f"ambiguous delegate method projection: {name}")
            names.add(name)
            return_type = (
                self._objective_c_type(method.signature.return_type)
                if object_results
                and isinstance(self._unqualified_native(method.signature.return_type), NativeObjectiveCObject)
                else self._objective_c_scalar(method.signature.return_type)
            )
            parameters = tuple(
                self._objective_c_type(parameter, parameter=True) for parameter in method.signature.parameters
            )
            signatures.append(
                ast.MethodSig(
                    name=name,
                    return_type=return_type,
                    params=[
                        ast.Param(type=value, name=f"argument{position}") for position, value in enumerate(parameters)
                    ],
                )
            )
            identities.append((method.name, name, self._type_identity(method.signature)))
            methods.append(
                NativeCallbackProjection(
                    binding.interface,
                    index,
                    -1,
                    len(parameters),
                    (*parameters, ast.TypeExpr(base="void", pointer_depth=1)),
                    return_type,
                    tuple(self._block_type_spelling(parameter) for parameter in method.signature.parameters),
                    self._block_type_spelling(method.signature.return_type),
                    method_name=name,
                    native_method=method,
                )
            )
        self._add(
            binding.interface,
            ast.InterfaceDecl(name=binding.interface, methods=signatures),
            ("delegate-interface", tuple(identities)),
        )
        return tuple(methods)

    def _project_instantiated(self, declaration, binding, index):
        """The SDK instantiates a generated adapter class from its name or its class object.

        With scope = "process" the NSString class-name parameter of a C entry
        (UIApplicationMain) names the class. With scope = "instance" the Class
        parameter of a void Objective-C instance method (-[UISceneConfiguration
        setDelegateClass:]) receives it, and BTRC passes I<Interface>Factory,
        a generated interface whose create() supplies each instance's receiver.

        Either form may extend an SDK class (`superclass`, such as a
        UIResponder app delegate). Its instance overrides join the receiver
        interface after the protocol methods; class overrides join the
        factory, so only the instance form takes them.
        """
        argument = self._unqualified_native(declaration.signature.parameters[index])
        if binding.scope == "instance":
            result = self._unqualified_native(declaration.signature.return_type)
            if (
                not isinstance(declaration, NativeObjectiveCMethod)
                or declaration.class_method
                or len(declaration.signature.parameters) != 1
                or not isinstance(result, NativeBuiltin)
                or result.name != "void"
                or not isinstance(argument, NativeObjectiveCObject)
                or not argument.class_object
                or argument.protocols
                or argument.type_arguments
            ):
                raise NativeImportError(
                    "instance-scoped instantiated adapters require a Class parameter of a void Objective-C instance method"
                )
            instance_overrides, class_overrides = (
                self._superclass_overrides(binding) if binding.superclass else ([], [])
            )
            methods = self._protocol_methods(binding, index, "", object_results=True, overrides=instance_overrides)
            terminal = self._instantiated_terminal(binding, methods)
            factory, class_methods = self._instantiated_factory(binding, class_overrides)
            return NativeInstantiatedProjection(
                binding.interface,
                index,
                methods[0].native_method.receiver,
                binding.scope,
                methods,
                terminal_index=terminal,
                factory=factory,
                superclass=binding.superclass,
                class_methods=class_methods,
            )
        if (
            not isinstance(declaration, NativeFunction)
            or not isinstance(argument, NativeObjectiveCObject)
            or argument.name != "NSString"
            or argument.protocols
            or argument.class_object
            or argument.type_arguments
        ):
            raise NativeImportError("instantiated adapters require an NSString class-name parameter of a C function")
        instance_overrides, class_overrides = self._superclass_overrides(binding) if binding.superclass else ([], [])
        if class_overrides:
            # The process form has no factory to answer a class method.
            raise NativeImportError(
                f"class-method overrides require an instance-scoped adapter: {class_overrides[0].name}"
            )
        methods = self._protocol_methods(binding, index, "", object_results=True, overrides=instance_overrides)
        return NativeInstantiatedProjection(
            binding.interface,
            index,
            methods[0].native_method.receiver,
            binding.scope,
            methods,
            superclass=binding.superclass,
        )

    def _block_type_spelling(self, native):
        while isinstance(native, NativeQualifiedType):
            native = native.underlying
        if isinstance(native, (NativeBuiltin, NativeAlias)):
            return native.name
        if isinstance(native, NativeObjectiveCObject):
            # The SDK's own type arguments, so a generated implementation
            # matches its declaration although BTRC erases them.
            arguments = (
                f"<{', '.join(self._block_type_spelling(value) for value in native.type_arguments)}>"
                if native.type_arguments
                else ""
            )
            return f"{native.name}{arguments}*" if native.name and native.name != "id" else "id"
        if isinstance(native, NativeEnumType) and native.name:
            return f"enum {native.name}"
        raise NativeImportError("anonymous native block scalar requires a named SDK type")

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

    def _import_cxx_binding(self, binding, header):
        """C++ bindings publish opaque owners, owner-bound views and scoped constants only."""
        if binding.callbacks or binding.record_snapshots or binding.string_views or binding.variadic_calls:
            raise NativeImportError("C++ bindings support resources, initializers, copied strings and constants")
        self._prepare_cxx_resources(binding, header)
        for declaration in header.exports:
            if isinstance(declaration, NativeConstant):
                self._import_cxx_constant(declaration)
            elif not isinstance(declaration, (NativeCxxClass, NativeCxxMethod, NativeRecordDeclaration)):
                raise NativeImportError("C++ header declarations require opaque class, method or constant lowering")
        if self._borrows:
            raise NativeImportError(f"read-only-borrows names unknown method parameter: {sorted(self._borrows)[0]}")

    def _import_cxx_constant(self, declaration):
        """A scoped C++ constant is visible under its `::`-joined identifier with its underlying scalar type."""
        name = declaration.name.replace("::", "_")
        if any(existing == name for _, existing in self._declarations) or any(
            value.name == name for value in self._input_classes
        ):
            raise NativeImportError(f"C++ constant {declaration.name} projects to an occupied name {name!r}")
        native = declaration.value_type
        while isinstance(native, (NativeAlias, NativeQualifiedType, NativeEnumType)):
            native = native.underlying
        raw = declaration.decimal_value + (
            "U" if isinstance(native, NativeBuiltin) and native.signedness == "unsigned" else ""
        )
        imported = ast.VarDeclStmt(
            type=replace(self._objective_c_scalar(declaration.value_type), is_const=True),
            name=name,
            initializer=ast.IntLiteral(value=int(declaration.decimal_value), raw=raw),
        )
        self._add(name, imported, ("c++-constant", declaration.name, declaration.decimal_value), read_only=True)

    def _prepare_cxx_resources(self, binding, header):
        """Authenticate opaque C++ owners before projecting any callable surface.

        Published document owners have no mutation entry point. Value views
        carry their originating owner, rather than acquiring a new native
        lifetime or deriving ownership from the immediately preceding view.
        """
        exports = {declaration.name: declaration for declaration in header.exports}
        resources = {resource.name: resource for resource in binding.resources}
        classes = {}
        self._layouts = {record.identity: record for record in header.records}
        for resource in binding.resources:
            declaration = exports.get(resource.name)
            if not isinstance(declaration, NativeCxxClass) or not declaration.record_type.complete:
                raise NativeImportError(f"C++ resource {resource.name}: expected a complete selected SDK class")
            if not declaration.public_destructor:
                raise NativeImportError(f"C++ resource {resource.name}: a public nondeleted destructor is required")
            if resource.ownership == "unique":
                if not declaration.default_constructor:
                    raise NativeImportError("C++ unique resource requires an available public default constructor")
                if resource.constructor != "default" or resource.release != "delete":
                    raise NativeImportError("C++ unique resource requires checked default/delete lifetime")
            elif resource.ownership == "owner-bound-value":
                if not declaration.trivially_copyable or not declaration.trivially_destructible:
                    raise NativeImportError("C++ owner-bound values require trivial copy and destruction")
                if resource.owner not in resources or resources[resource.owner].ownership != "unique":
                    raise NativeImportError("C++ value requires a selected unique originating owner")
            else:
                raise NativeImportError("unsupported C++ resource lifetime")
            if declaration.record_type.identity in classes:
                raise NativeImportError("one SDK C++ class cannot declare multiple managed resources")
            classes[declaration.record_type.identity] = resource
            self._add(
                resource.alias,
                ast.ClassDecl(
                    name=resource.alias,
                    is_abstract=True,
                    members=[
                        ast.MethodDecl(name="close", return_type=ast.TypeExpr(base="void"), access="public"),
                        ast.MethodDecl(name="isOpen", return_type=ast.TypeExpr(base="bool"), access="public"),
                    ]
                    if resource.ownership == "unique"
                    else [],
                ),
                ("c++-resource", declaration, resource),
                type_spelling="void*",
                resource=resource,
            )
        factories = {factory.function: factory for factory in binding.initializers}
        selected = {
            f"{resource.name}::{method}": resource for resource in binding.resources for method in resource.methods
        }
        selected.update({name: resources[factory.resource] for name, factory in factories.items()})
        copies = {function: (kind, owner) for function, kind, owner, _, _ in binding.copied_results}
        for name, resource in selected.items():
            method = exports.get(name)
            if not isinstance(method, NativeCxxMethod) or method.receiver != resource.name:
                raise NativeImportError(f"C++ method {name}: expected its selected SDK receiver")
            factory = factories.get(name)
            if method.signature.variadic or any(
                item.cf_consumed or item.ns_consumed for item in method.parameter_semantics
            ):
                raise NativeImportError("C++ methods require fixed, non-consuming SDK parameters")
            if not factory and not method.const_method:
                raise NativeImportError("published C++ owners and views expose only const traversal methods")
            root = resource if resource.ownership == "unique" else resources[resource.owner]
            parameters, borrows = [], []
            names = self._parameter_names(method.parameter_semantics)
            for index, native in enumerate(method.signature.parameters):
                path = f"{method.name.removesuffix('()')}.{names[index]}"
                pointer = self._unqualified_native(native)
                if isinstance(pointer, NativePointer):
                    pointee = self._unqualified_native(pointer.pointee)
                    if (
                        not self._native_is_const(pointer.pointee)
                        or not isinstance(pointee, NativeBuiltin)
                        or pointee.name not in {"void", "char", "unsigned char"}
                        or path not in binding.read_only_borrows
                    ):
                        raise NativeImportError("C++ pointer inputs require explicit read-only byte borrows")
                    projected = ast.TypeExpr(base=pointee.name, pointer_depth=1, is_const=True)
                    self._borrows.discard(path)
                    borrows.append(True)
                else:
                    projected = replace(self._objective_c_scalar(native), is_const=False)
                    borrows.append(False)
                parameters.append(ast.Param(name=names[index], type=projected))
            native_result = self._unqualified_native(method.signature.return_type)
            record = None
            result_resource = ""
            copied = None
            if factory:
                if resource.ownership != "unique" or method.const_method:
                    raise NativeImportError("C++ factory requires its private mutable document receiver")
                record = self._cxx_result_record(native_result, binding, exports, factory.result + "Status")
                status_native = next(
                    (
                        field.field_type
                        for field in self._layouts[native_result.identity].fields
                        if field.name == factory.status_field
                    ),
                    None,
                )
                success = exports.get(factory.success)
                status_enum = self._unqualified_native(status_native) if status_native else None
                if (
                    not isinstance(status_enum, NativeEnumType)
                    or not isinstance(success, NativeConstant)
                    or success.enum_identity != status_enum.identity
                ):
                    raise NativeImportError("C++ initializer success must belong to exactly the SDK status field enum")
                return_type = ast.TypeExpr(base=factory.result)
                self._cxx_value_class(
                    factory.result,
                    (
                        NativeRecordInputField("called", ast.TypeExpr(base="bool")),
                        NativeRecordInputField("status", ast.TypeExpr(base=record.name)),
                        NativeRecordInputField(
                            "value", ast.TypeExpr(base=resource.alias, is_nullable=True, pointer_depth=1)
                        ),
                    ),
                )
            elif isinstance(native_result, NativeRecordType):
                target = classes.get(native_result.identity)
                if target is None or target.ownership != "owner-bound-value" or target.owner != root.name:
                    raise NativeImportError("C++ returned views must retain exactly the same originating owner")
                result_resource = target.alias
                return_type = ast.TypeExpr(base=target.alias)
            elif isinstance(native_result, NativePointer):
                key = name.removesuffix("()")
                pointee = self._unqualified_native(native_result.pointee)
                if (
                    copies.pop(key, None) != ("string", "self")
                    or not self._native_is_const(native_result.pointee)
                    or not isinstance(pointee, NativeBuiltin)
                    or pointee.name != "char"
                ):
                    raise NativeImportError("C++ pointer results require checked receiver-owned string copying")
                copied = NativeCopiedResult("string", -1)
                return_type = ast.TypeExpr(base="string", is_nullable=True, pointer_depth=1)
            else:
                return_type = replace(self._objective_c_scalar(method.signature.return_type), is_const=False)
            projection = NativeCxxProjection(
                method,
                resource.alias,
                root.alias,
                record,
                factory.result if factory else "",
                factory.success if factory else "",
                factory.status_field if factory else "",
            )
            contract = NativeCallContract(
                read_only_borrows=tuple(borrows),
                resource_result=result_resource,
                copied_result=copied,
                cxx_method=projection,
            )
            owner = self._declarations[(str(self._origin), resource.alias)]
            if method.method_name in owner.source_file.methods:
                raise NativeImportError("ambiguous C++ method source projection")
            owner.source_file.methods[method.method_name] = contract
            owner.members.append(
                ast.MethodDecl(
                    access="class" if factory else "public",
                    name=method.method_name,
                    return_type=return_type,
                    params=parameters,
                )
            )
        if copies:
            raise NativeImportError("C++ copied-results names a method without a copied pointer result")

    def _cxx_value_class(self, name, fields):
        if any(key[1] == name for key in self._declarations) or any(item.name == name for item in self._input_classes):
            raise NativeImportError(f"conflicting C++ copied result class {name!r}")
        self._input_classes.append(
            ast.ClassDecl(
                name=name,
                source_file=NativeGeneratedSource(self._origin),
                members=[ast.FieldDecl(access="public", name=field.name, type=field.value_type) for field in fields],
            )
        )

    def _cxx_result_record(self, native, binding, exports, name):
        if not isinstance(native, NativeRecordType) or native.opaque or native.identity not in self._layouts:
            raise NativeImportError("C++ factory result requires an explicitly selected scalar SDK record")
        selected = next(
            (
                exports[item]
                for item in binding.owned_records
                if isinstance(exports.get(item), NativeCxxClass)
                and exports[item].record_type.identity == native.identity
            ),
            None,
        )
        if selected is None or not selected.trivially_copyable or not selected.trivially_destructible:
            raise NativeImportError("C++ factory result requires a trivial selected scalar SDK record")
        layout = self._layouts[native.identity]
        if not layout.fields:
            raise NativeImportError("C++ factory result requires nonempty public scalar fields")
        fields = tuple(
            NativeRecordInputField(field.name, replace(self._objective_c_scalar(field.field_type), is_const=False))
            for field in layout.fields
        )
        self._cxx_value_class(name, fields)
        return NativeRecordInput(name, selected.name, fields, by_value=True)

    def _prepare_unmanaged_handles(self, binding, header):
        """A raw record-pointer handle released directly by one selected lifetime operation.

        The release joins the reserved operations, so it is never an ordinary
        call; the analyzer admits only a call passing exactly such a handle.
        """
        self._binding_operations = {
            operation
            for resource in binding.resources
            for operation in (resource.retain, resource.release)
            if operation
        }
        self._unmanaged_handles = dict(binding.unmanaged_handles)
        exports = {declaration.name: declaration for declaration in header.exports}
        for handle, release in binding.unmanaged_handles:
            typedef = exports.get(handle)
            pointer = self._unqualified_native(typedef.underlying) if isinstance(typedef, NativeTypedef) else None
            record = self._unqualified_native(pointer.pointee) if isinstance(pointer, NativePointer) else None
            if not isinstance(record, NativeRecordType):
                raise NativeImportError(
                    f"unmanaged-handles.{handle} requires a selected record-pointer typedef that is not a resource"
                )
            function = exports.get(release)
            if (
                not isinstance(function, NativeFunction)
                or len(function.signature.parameters) != 1
                or function.signature.variadic
                or not isinstance(self._unqualified_native(function.signature.parameters[0]), NativePointer)
                or not isinstance(self._unqualified_native(function.signature.return_type), NativeBuiltin)
                or self._unqualified_native(function.signature.return_type).name != "void"
                or function.returned_ownership != "unspecified"
                or any(parameter.ns_consumed for parameter in function.parameter_semantics)
            ):
                raise NativeImportError(
                    f"unmanaged-handles.{handle}: release {release} must take one pointer and return void"
                )
            self._require_qualified_convention(function.signature)
            owner = self._unmanaged_owners.setdefault(handle, (release, binding.module))
            if owner[0] != release:
                raise NativeImportError(f"unmanaged handle '{handle}' declares releases {owner[0]} and {release}")
            self._resource_operations.add(release)
            self._binding_operations.add(release)

    def _prepare_resources(self, binding, header):
        self._resources = {resource.name: resource for resource in binding.resources}
        self._resource_types = {}
        self._resource_records = {}
        self._owned_results = set(binding.owned_results)
        self._borrowed_results = dict(binding.borrowed_results)
        self._resource_borrows = set(binding.borrowed_parameters)
        exports = {declaration.name: declaration for declaration in header.exports}
        for resource in binding.resources:
            declaration = exports.get(resource.name)
            if resource.ownership == "com":
                # A COM interface is a record typedef: `typedef struct IStream IStream;`
                # represents IStream* (native-interop-ownership.md section 2.4).
                if not isinstance(declaration, NativeTypedef) or not isinstance(
                    self._unqualified_native(declaration.underlying), NativeRecordType
                ):
                    raise NativeImportError(f"resource {resource.name}: com resources require a record typedef")
                if not self._com_runtime:
                    raise NativeImportError("COM resources require import Library.Interop.COM.COMApartment")
            if isinstance(declaration, NativeTypedef):
                native = declaration.underlying
                spelling = resource.name
            elif resource.ownership == "unique" and isinstance(declaration, NativeRecordDeclaration):
                native = declaration.record_type
                spelling = f"{native.record_kind} {native.tag_name}"
            else:
                raise NativeImportError(
                    f"resource {resource.name}: expected a selected pointer typedef or unique record"
                )
            pointer = self._unqualified_native(native)
            record_spelling = ""
            if resource.ownership in ("unique", "com") and isinstance(pointer, NativeRecordType):
                if pointer.identity in self._resource_records:
                    raise NativeImportError("one SDK record cannot declare multiple unique owners")
                self._resource_records[pointer.identity] = resource.name
                pointer = NativePointer(pointee=native, qualifiers=NativeQualifiers(nullability="unannotated"))
                record_spelling = spelling + "*"
            if not isinstance(pointer, NativePointer) or not (
                isinstance(self._unqualified_native(pointer.pointee), NativeRecordType)
                or (
                    resource.ownership == "reference-counted"
                    and isinstance(self._unqualified_native(pointer.pointee), NativeBuiltin)
                    and self._unqualified_native(pointer.pointee).name == "void"
                )
            ):
                raise NativeImportError(f"resource {resource.name}: expected a record-pointer typedef")
            self._resource_types[resource.name] = pointer
            if resource.storage and (
                self._native_is_const(pointer.pointee)
                or self._unqualified_native(pointer.pointee).identity
                not in {record.identity for record in header.records}
            ):
                raise NativeImportError("inline resource storage requires a complete mutable SDK record")
            if resource.ownership == "unique" and (
                binding.owned_records
                or binding.record_inputs
                or binding.record_outputs
                or any(
                    callback.owned_arguments or (callback.lifetime != "call" and callback.realtime is None)
                    for callback in binding.callbacks
                )
            ):
                raise NativeImportError("unique resource records and completion payloads require owning projections")
            close_type = ast.TypeExpr(base="void")
            resource_identity = self._type_identity(pointer)
            if resource.ownership == "com":
                # AddRef and Release are table slots, checked with the table
                # when the interface is projected.
                operations = ()
                resource_identity = (resource_identity, "com", resource.iid, resource.base)
            elif resource.dispatch is not None and resource.dispatch.release:
                # The table's release slot is the destructor; it is checked with
                # the table when the dispatched methods are projected.
                operations = ()
            elif resource.ownership == "unique":
                operations = (resource.release,)
            else:
                operations = (resource.retain, resource.release)
            for operation in operations:
                function = exports.get(operation)
                if (
                    not isinstance(function, NativeFunction)
                    or function.signature.variadic
                    or len(function.signature.parameters) != 1
                ):
                    raise NativeImportError(
                        f"resource {resource.name}: lifetime operation {operation} requires one pointer parameter"
                    )
                if not self._resource_pointer_accepts(function.signature.parameters[0], pointer):
                    raise NativeImportError(f"resource {resource.name}: incompatible lifetime parameter in {operation}")
                result = self._unqualified_native(function.signature.return_type)
                returns_void = isinstance(result, NativeBuiltin) and result.name == "void"
                status_release = resource.ownership == "unique" and bool(resource.release_consumption)
                if status_release:
                    scalar = (
                        self._unqualified_native(result.underlying) if isinstance(result, NativeEnumType) else result
                    )
                    if not isinstance(scalar, NativeBuiltin) or scalar.name not in {
                        "bool",
                        "_Bool",
                        "char",
                        "signed char",
                        "unsigned char",
                        "short",
                        "unsigned short",
                        "int",
                        "unsigned int",
                        "long",
                        "unsigned long",
                        "long long",
                        "unsigned long long",
                    }:
                        raise NativeImportError(
                            f"resource {resource.name}: status policy requires an integral or enum destructor result"
                        )
                    close_type = self._type(function.signature.return_type)
                elif not returns_void and (
                    operation == resource.release or not self._resource_pointer_accepts(result, pointer)
                ):
                    raise NativeImportError(f"resource {resource.name}: unsupported lifetime result in {operation}")
                if resource.ownership == "unique":
                    resource_identity = (resource_identity, self._type_identity(function.signature))
                if function.returned_ownership not in ("unspecified", "cf_retained") or any(
                    parameter.ns_consumed or (parameter.cf_consumed and operation != resource.release)
                    for parameter in function.parameter_semantics
                ):
                    raise NativeImportError(f"resource {resource.name}: conflicting lifetime ownership in {operation}")
                self._resource_operations.add(operation)
            self._add(
                resource.name,
                ast.ClassDecl(
                    name=resource.name,
                    is_abstract=True,
                    members=[
                        ast.MethodDecl(name="close", return_type=close_type, access="public"),
                        ast.MethodDecl(name="isOpen", return_type=ast.TypeExpr(base="bool"), access="public"),
                    ]
                    if resource.ownership == "unique"
                    else [],
                ),
                resource_identity,
                type_spelling=record_spelling,
                resource=resource,
            )

    def _prepare_resource_conversions(self, binding, header):
        exports = {declaration.name: declaration for declaration in header.exports}
        resources = {resource.name: resource for resource in binding.resources}
        for resource in binding.resources:
            if resource.ownership == "com":
                # A COM interface widens statically along its declared base chain;
                # the table prefix is checked when the interface is projected.
                ancestors, base = [], resource.base
                while base:
                    ancestors.append(base)
                    base = resources[base].base
                self._declarations[(str(self._origin), resource.name)].source_file.native_ancestors = tuple(ancestors)
                continue
            if resource.ownership != "reference-counted":
                continue
            origin = self._declarations[(str(self._origin), resource.name)].source_file
            origin.native_ancestors = tuple(
                other.name
                for other in binding.resources
                if other.name != resource.name
                and other.ownership == "reference-counted"
                and (other.retain, other.release) == (resource.retain, resource.release)
                and self._resource_pointer_accepts(
                    self._resource_types[other.name], self._resource_types[resource.name]
                )
            )
            if not resource.type_query:
                continue
            query, tag = exports.get(resource.type_query), exports.get(resource.type_tag)
            if (
                not isinstance(query, NativeFunction)
                or not isinstance(tag, NativeFunction)
                or query.signature.variadic
                or tag.signature.variadic
                or len(query.signature.parameters) != 1
                or tag.signature.parameters
                or self._type_identity(query.signature.return_type) != self._type_identity(tag.signature.return_type)
            ):
                raise NativeImportError(
                    "resource type-query/type-tag require one-parameter/zero-parameter functions with the same scalar result"
                )
            result = self._unqualified_native(query.signature.return_type)
            if isinstance(result, NativeEnumType):
                result = self._unqualified_native(result.underlying)
            if not isinstance(result, NativeBuiltin) or result.name not in {
                "bool",
                "_Bool",
                "char",
                "signed char",
                "unsigned char",
                "short",
                "unsigned short",
                "int",
                "unsigned int",
                "long",
                "unsigned long",
                "long long",
                "unsigned long long",
            }:
                raise NativeImportError("resource type discriminator must return an integral SDK type")
            source = self._resource_name(query.signature.parameters[0])
            if (
                not source
                or self._resources[source].ownership != "reference-counted"
                or (self._resources[source].retain, self._resources[source].release)
                != (resource.retain, resource.release)
                or not self._resource_pointer_accepts(
                    query.signature.parameters[0], self._resource_types[resource.name]
                )
                or f"{query.name}.{self._parameter_names(query.parameter_semantics)[0]}" not in self._resource_borrows
            ):
                raise NativeImportError("resource type-query requires a compatible borrowed reference-counted source")
            origin.resource_query_type = source
            origin.resource_discriminator_type = result.name

    def _project_resource_position(self, key, native, *, result=False, consume=True):
        mappings = self._resource_results if result else self._resource_parameters
        selected = mappings.pop(key, None) if consume else mappings.get(key)
        inferred = self._resource_name(native)
        if selected is None:
            return inferred
        resource = self._resources[selected]
        pointer = self._unqualified_native(native)
        if (
            resource.ownership != "reference-counted"
            or inferred
            or not isinstance(pointer, NativePointer)
            or not isinstance(self._unqualified_native(pointer.pointee), NativeBuiltin)
            or self._unqualified_native(pointer.pointee).name != "void"
            or not self._resource_pointer_accepts(native, self._resource_types[selected])
        ):
            raise NativeImportError(
                "resource projection requires an unprojected compatible erased pointer and reference-counted resource"
            )
        return selected

    def _require_completion_value(self, native):
        value = self._unqualified_native(native)
        if isinstance(value, (NativeBuiltin, NativeEnumType)):
            return
        if isinstance(value, NativeRecordType) and value.complete and not value.opaque:
            layout = self._layouts[value.identity]
            if layout.record_kind == "struct" and layout.fields:
                for field in layout.fields:
                    self._require_completion_value(field.field_type)
                return
        raise NativeImportError("C one-shot native result requires a pointer-free scalar or record value")

    def _resource_pointer_accepts(self, target, source):
        target = self._unqualified_native(target)
        source = self._unqualified_native(source)
        if not isinstance(target, NativePointer) or not isinstance(source, NativePointer):
            return False
        target_value = self._unqualified_native(target.pointee)
        source_value = self._unqualified_native(source.pointee)
        if self._native_is_const(source.pointee) and not self._native_is_const(target.pointee):
            return False
        return (isinstance(target_value, NativeBuiltin) and target_value.name == "void") or (
            isinstance(target_value, NativeRecordType)
            and isinstance(source_value, NativeRecordType)
            and target_value.identity == source_value.identity
        )

    def _native_is_const(self, value):
        while True:
            if value.qualifiers.is_const:
                return True
            if not isinstance(value, (NativeAlias, NativeQualifiedType)):
                return False
            value = value.underlying

    def _resource_name(self, native):
        while isinstance(native, (NativeAlias, NativeQualifiedType)):
            if (
                isinstance(native, NativeAlias)
                and native.name in self._resources
                and isinstance(self._unqualified_native(native), NativePointer)
            ):
                return native.name
            native = native.underlying
        if isinstance(native, NativePointer):
            pointee = self._unqualified_native(native.pointee)
            if isinstance(pointee, NativeRecordType):
                return self._resource_records.get(pointee.identity, "")
        elif isinstance(native, NativeRecordType) and native.identity in self._resource_records:
            raise NativeImportError("unique record resource requires pointer use, not by-value storage")
        return ""

    def _resource_call_type(self, native, name=None):
        name = name or self._resource_name(native)
        if not name:
            return self._call_type(native)
        current = native
        while isinstance(current, (NativeAlias, NativeQualifiedType, NativePointer)):
            if current.qualifiers.is_volatile or current.qualifiers.is_restrict:
                raise NativeImportError("resource qualifiers require managed native lowering")
            current = current.pointee if isinstance(current, NativePointer) else current.underlying
        nullable = self._call_nullability(native) != "nonnull"
        return ast.TypeExpr(base=name, is_nullable=nullable, pointer_depth=int(nullable))

    def _validate_selector_storage(self):
        if not self._requires_selector:
            return
        for (module, name), declaration in self._declarations.items():
            if name != "SEL" or not isinstance(declaration, ast.TypedefDecl) or declaration.source_file.language != "c":
                continue
            target = declaration.original
            record = self._declarations.get((module, target.base))
            if (
                target.pointer_depth == 1
                and not target.is_const
                and isinstance(record, ast.StructDecl)
                and record.is_forward
            ):
                return
        raise NativeImportError("Objective-C selectors require an imported opaque C SEL typedef from the SDK")

    def _unqualified_native(self, value):
        while isinstance(value, (NativeAlias, NativeQualifiedType)):
            value = value.underlying
        return value

    def _snapshot_unqualified(self, native):
        while isinstance(native, (NativeAlias, NativeQualifiedType)):
            if native.qualifiers.is_volatile or native.qualifiers.is_restrict:
                raise NativeImportError("record snapshot paths cannot be volatile or restrict-qualified")
            native = native.underlying
        if native.qualifiers.is_volatile or native.qualifiers.is_restrict:
            raise NativeImportError("record snapshot paths cannot be volatile or restrict-qualified")
        return native

    def _snapshot_path(self, owner, path, kind="scalar", guarded=False):
        native = self._resource_types[owner]
        steps = []
        visited = set()
        for name in path.split("."):
            native = self._snapshot_unqualified(native)
            pointer = isinstance(native, NativePointer)
            record = self._snapshot_unqualified(native.pointee) if pointer else native
            if not isinstance(record, NativeRecordType) or record.identity not in self._layouts:
                raise NativeImportError("record snapshot path requires a complete SDK record")
            if record.identity in visited:
                raise NativeImportError("record snapshot path cannot traverse cyclic SDK records")
            visited.add(record.identity)
            layout = self._layouts[record.identity]
            fields = [field for field in layout.fields if field.name == name]
            if (
                layout.record_kind not in ({"struct", "union"} if guarded else {"struct"})
                or len(fields) != 1
                or fields[0].is_anonymous
                or fields[0].is_bitfield
            ):
                raise NativeImportError(f"record snapshot path names an unavailable SDK field: {path}")
            steps.append((name, pointer))
            native = fields[0].field_type
        native = self._snapshot_unqualified(native)
        scalar = self._snapshot_unqualified(native.underlying) if isinstance(native, NativeEnumType) else native
        if kind == "pointer":
            element = self._snapshot_unqualified(native.pointee) if isinstance(native, NativePointer) else None
            if (
                not isinstance(element, NativeBuiltin)
                or element.name not in {"char", "signed char", "unsigned char"}
                or element.qualifiers.is_volatile
            ):
                raise NativeImportError("record snapshot byte plane requires a byte pointer")
            value_type = ast.TypeExpr(base="unsigned char", pointer_depth=1, is_const=True)
        else:
            if not isinstance(scalar, NativeBuiltin) or scalar.name == "void":
                raise NativeImportError("record snapshot leaves must be scalar SDK fields")
            if kind in {"width", "rows", "pitch", "length"} and (
                scalar.name in {"float", "double", "bool", "_Bool"} or scalar.bits > 64
            ):
                raise NativeImportError("record snapshot plane dimensions require integral fields of at most 64 bits")
            if kind == "pitch" and scalar.signedness != "signed":
                raise NativeImportError("record snapshot pitch requires a signed integral field")
            value_type = replace(self._type(scalar), is_const=False)
        return NativeRecordPath(tuple(steps), value_type, native.identity if isinstance(native, NativeEnumType) else "")

    def _project_record_snapshots(self, binding):
        for selected in binding.record_snapshots:
            existing = {name for _, name in self._declarations} | {value.name for value in self._input_classes}
            if selected.result in existing or selected.name in existing:
                raise NativeImportError("conflicting native record snapshot name")
            if selected.owner not in self._resource_types:
                raise NativeImportError("record snapshot requires an authenticated selected native owner")
            guard_path = self._snapshot_path(selected.owner, selected.guard[0]) if selected.guard else None
            if guard_path:
                constant = self._callback_exports.get(selected.guard[1])
                if (
                    not guard_path.enum_identity
                    or not isinstance(constant, NativeConstant)
                    or constant.enum_identity != guard_path.enum_identity
                ):
                    raise NativeImportError(
                        "record snapshot guard requires a selected constant of exactly the field's SDK enum"
                    )
            paths = tuple(
                self._snapshot_path(selected.owner, path, guarded=bool(guard_path)) for _, path in selected.fields
            )
            fields = tuple(
                NativeRecordInputField(name, path.value_type)
                for (name, _), path in zip(selected.fields, paths, strict=True)
            )
            byte_paths = (
                tuple(
                    self._snapshot_path(selected.owner, path, kind, bool(guard_path))
                    for path, kind in zip(selected.byte_plane[1:], ("pointer", "width", "rows", "pitch"), strict=True)
                )
                if selected.byte_plane
                else ()
            )
            byte_field = selected.byte_plane[0] if selected.byte_plane else ""
            if selected.byte_span:
                byte_field = selected.byte_span[0]
                byte_paths = tuple(
                    self._snapshot_path(selected.owner, path, kind, bool(guard_path))
                    for path, kind in zip(selected.byte_span[1:], ("pointer", "length"), strict=True)
                )
            strings = tuple(
                (name, self._snapshot_path(selected.owner, path, "pointer", bool(guard_path)))
                for name, path in selected.strings
            )
            projection = NativeRecordSnapshot(
                selected.result,
                fields,
                paths,
                byte_field,
                byte_paths,
                guard_path,
                selected.guard[1] if guard_path else "",
                strings,
                bool(selected.byte_span),
            )
            members = [ast.FieldDecl(access="public", name=field.name, type=field.value_type) for field in fields]
            members.extend(
                ast.FieldDecl(access="public", name=name, type=ast.TypeExpr(base="string", is_nullable=True))
                for name, _ in strings
            )
            if byte_field:
                members.append(ast.FieldDecl(access="public", name=byte_field, type=ast.TypeExpr(base="Bytes")))
            self._input_classes.append(
                ast.ClassDecl(name=selected.result, members=members, source_file=NativeGeneratedSource(binding.module))
            )
            parameters = [ast.Param(name="owner", type=ast.TypeExpr(base=selected.owner))]
            if byte_field or strings:
                parameters.append(ast.Param(name="maximumBytes", type=ast.TypeExpr(base="int")))
            declaration = ast.FunctionDecl(
                name=selected.name,
                params=parameters,
                return_type=ast.TypeExpr(base=selected.result, is_nullable=True, pointer_depth=1),
                body=None,
            )
            contract = NativeCallContract(
                nonnull_parameters=(True,) + ((False,) if byte_field or strings else ()),
                resource_parameters=(selected.owner,) + (("",) if byte_field or strings else ()),
                record_snapshot=projection,
            )
            self._add(selected.name, declaration, ("record-snapshot", selected), call_contract=contract)

    def _project_record_inputs(self, plan):
        generated = set()
        outputs = {}
        for binding in plan.bindings:
            if not binding.owned_records and not binding.record_inputs and not binding.record_outputs:
                continue
            if binding.language == "c++":
                # C++ owned records are scalar factory results, already copied by
                # the opaque-owner projection; they never become record inputs.
                continue
            projections = {}
            object_fields = dict(binding.object_fields)
            callback_fields = {}
            for symbol in binding.symbols:
                declaration = self._declarations.get((binding.module, symbol))
                contract = declaration.source_file.call_contract if isinstance(declaration, ast.FunctionDecl) else None
                for callback in contract.callbacks if contract else ():
                    if not callback.field:
                        continue
                    if (
                        callback.record not in binding.owned_records
                        or f"{symbol}.{declaration.params[callback.parameter_index].name}" not in binding.record_inputs
                    ):
                        raise NativeImportError("callback fields require owned-records and record-inputs")
                    key = f"{callback.record}.{callback.field}"
                    previous = callback_fields.get(key)
                    if previous and (previous.interface, previous.context_fields) != (
                        callback.interface,
                        callback.context_fields,
                    ):
                        raise NativeImportError("conflicting callback field projection")
                    callback_fields[key] = callback
            for name in binding.owned_records:
                self._record_input(binding, name, projections, object_fields, callback_fields, ())
            if object_fields:
                raise NativeImportError(
                    f"{binding.module}: unknown projected object field {next(iter(object_fields))!r}"
                )
            for name in sorted(projections):
                projection = projections[name]
                if projection.input_name in generated or any(
                    key[1] == projection.input_name for key in self._declarations
                ):
                    raise NativeImportError(f"conflicting native input class {projection.input_name!r}")
                generated.add(projection.input_name)
                self._input_classes.append(
                    ast.ClassDecl(
                        name=projection.input_name,
                        members=[
                            ast.FieldDecl(access="public", name=field.name, type=field.value_type)
                            for field in projection.fields
                        ],
                        source_file=NativeGeneratedSource(binding.module),
                    )
                )
            by_function = {}
            for selected in binding.record_inputs:
                function, parameter = selected.split(".")
                by_function.setdefault(function, set()).add(parameter)
            for name, selected in by_function.items():
                declaration = self._declarations.get((binding.module, name))
                if not isinstance(declaration, ast.FunctionDecl):
                    raise NativeImportError(f"record-inputs requires a function: {name!r}")
                contract = declaration.source_file.call_contract
                if contract.realtime_safe:
                    raise NativeImportError("owning record input adapters are not realtime-safe")
                inputs = []
                nonnull = list(contract.nonnull_parameters)
                for index, parameter in enumerate(declaration.params):
                    if parameter.name not in selected:
                        inputs.append(None)
                        continue
                    selected.remove(parameter.name)
                    original = parameter.type
                    if (
                        original.base not in projections
                        or not (original.pointer_depth == 0 or (original.pointer_depth == 1 and original.is_const))
                        or original.is_array
                    ):
                        raise NativeImportError(
                            f"{name}.{parameter.name}: record-inputs requires a const pointer to an owned record or a record value"
                        )
                    projection = replace(projections[original.base], by_value=original.pointer_depth == 0)
                    for field in projection.fields:
                        if field.callback and not any(
                            callback.field == field.name and callback.parameter_index == index
                            for callback in contract.callbacks
                        ):
                            raise NativeImportError(
                                "record callback fields require a callback mapping on every input call"
                            )
                    inputs.append(projection)
                    parameter.type = ast.TypeExpr(
                        base=projection.input_name,
                        is_nullable=original.is_nullable,
                        pointer_depth=int(original.is_nullable),
                    )
                    nonnull[index] = not original.is_nullable
                if selected:
                    raise NativeImportError(f"{name}: record-inputs names an unknown parameter")
                declaration.source_file.call_contract = replace(
                    contract,
                    nonnull_parameters=tuple(nonnull),
                    record_inputs=tuple(inputs),
                    record_types=tuple(projections[name] for name in sorted(projections)),
                )
            self._project_record_outputs(binding, projections, outputs)

        for declaration in self._declarations.values():
            if not isinstance(declaration, ast.FunctionDecl):
                continue
            contract = declaration.source_file.call_contract
            for callback in contract.callbacks if contract else ():
                if (
                    callback.field
                    and getattr(callback, "realtime", None) is None
                    and (
                        callback.parameter_index >= len(contract.record_inputs)
                        or contract.record_inputs[callback.parameter_index] is None
                    )
                ):
                    raise NativeImportError("callback fields require owned-records and record-inputs")

    def _project_record_outputs(self, binding, projections, outputs):
        functions = set()
        for selected in binding.record_outputs:
            name, parameter = selected.split(".")
            declaration = self._declarations.get((binding.module, name))
            if not isinstance(declaration, ast.FunctionDecl) or name in functions:
                raise NativeImportError("record-outputs requires one output parameter per selected function")
            functions.add(name)
            contract = declaration.source_file.call_contract
            if contract.variadic_arguments:
                raise NativeImportError("record-outputs cannot combine a selected variadic-calls shape")
            if any(contract.transparent_parameters):
                raise NativeImportError("record-outputs cannot combine transparent-union parameters")
            if contract.callbacks or contract.realtime_safe or contract.resource_result:
                raise NativeImportError("record-outputs cannot combine callbacks, realtime or a managed native result")
            indices = [index for index, value in enumerate(declaration.params) if value.name == parameter]
            if not indices:
                raise NativeImportError("record-outputs names an unknown parameter")
            index = indices[0]
            original = declaration.params[index].type
            if (
                original.base not in projections
                or original.pointer_depth != 1
                or original.is_const
                or original.is_array
            ):
                raise NativeImportError("record-outputs requires a mutable pointer to an owned record")
            projection = projections[original.base]
            owned = {
                value.rsplit(".", 1)[1] for value in binding.owned_output_fields if value.startswith(selected + ".")
            }
            nulls = {
                value.rsplit(".", 1)[1] for value in binding.null_output_fields if value.startswith(selected + ".")
            }
            if owned != {field.name for field in projection.fields if field.resource_type}:
                raise NativeImportError("owned-output-fields must declare every resource field exactly")
            layout = self._binding_layouts[binding.module][self._native_types[(binding.module, original.base)][0]]
            native_fields = {field.name: field.field_type for field in layout.fields}
            fields = []
            for field in projection.fields:
                if field.callback or field.record or field.object_type:
                    raise NativeImportError("record-outputs supports scalar fields and declared C resources")
                if field.resource_type:
                    fields.append(field)
                elif field.name in nulls:
                    if not isinstance(self._unqualified_native(native_fields[field.name]), NativePointer):
                        raise NativeImportError("null-output-fields requires unmanaged pointer fields")
                elif isinstance(self._unqualified_native(native_fields[field.name]), (NativeBuiltin, NativeEnumType)):
                    fields.append(field)
                else:
                    raise NativeImportError(
                        "record-outputs requires null-output-fields for pointer storage; aggregates are unsupported"
                    )
            if not nulls <= set(native_fields):
                raise NativeImportError("null-output-fields names an unknown field")
            result_type = declaration.return_type
            if result_type.base != "void" or result_type.pointer_depth or result_type.is_array:
                raise NativeImportError(
                    "record-outputs currently requires a void native result; managed tuple cleanup is not supported"
                )
            output = NativeRecordOutput(index, replace(projection, fields=tuple(fields)), tuple(sorted(nulls)))
            previous = outputs.get(output.output_name)
            if previous is not None and previous.record != output.record:
                raise NativeImportError("conflicting native output class")
            if previous is None:
                if any(key[1] == output.output_name for key in self._declarations):
                    raise NativeImportError("conflicting native output class")
                outputs[output.output_name] = output
                self._input_classes.append(
                    ast.ClassDecl(
                        name=output.output_name,
                        members=[
                            ast.FieldDecl(access="public", name=field.name, type=field.value_type) for field in fields
                        ],
                        source_file=NativeGeneratedSource(binding.module),
                    )
                )
            del declaration.params[index]
            owner = ast.TypeExpr(base=output.output_name)
            declaration.return_type = owner
            declaration.source_file.call_contract = replace(
                contract,
                nonnull_parameters=contract.nonnull_parameters[:index] + contract.nonnull_parameters[index + 1 :],
                nonnull_return=False,
                read_only_borrows=contract.read_only_borrows[:index] + contract.read_only_borrows[index + 1 :],
                resource_parameters=contract.resource_parameters[:index] + contract.resource_parameters[index + 1 :],
                record_inputs=contract.record_inputs[:index] + contract.record_inputs[index + 1 :],
                record_output=output,
            )

    def _record_input(self, binding, name, projections, object_fields, callback_fields, active):
        if name in projections:
            return projections[name]
        if name in active:
            raise NativeImportError(f"cyclic native record input projection: {name}")
        declaration = self._declarations.get((binding.module, name))
        if not isinstance(declaration, ast.StructDecl) or declaration.is_forward:
            raise NativeImportError(f"owned-records requires a complete selected struct: {name}")
        identity = self._native_types[(binding.module, name)][0]
        layout = self._binding_layouts[binding.module][identity]
        native_fields = {field.name: field for field in layout.fields}
        imported_fields = {field.name: field for field in declaration.fields}
        fields = []
        callbacks = [callback for callback in callback_fields.values() if callback.record == name]
        hidden = {field for callback in callbacks for field in callback.context_fields}
        for field in layout.fields:
            if field.name in hidden:
                continue
            callback = callback_fields.get(f"{name}.{field.name}")
            if callback:
                fields.append(NativeRecordInputField(field.name, ast.TypeExpr(base=callback.interface), callback=True))
                continue
            resource = self._record_resource_fields.get((binding.module, identity, field.name))
            if resource:
                if f"{name}.{field.name}" in object_fields:
                    raise NativeImportError("resource field type/nullability comes from its SDK declaration")
                fields.append(resource)
                continue
            field = imported_fields[field.name]
            native = self._unqualified_native(native_fields[field.name].field_type)
            target = object_fields.pop(f"{name}.{field.name}", None)
            if isinstance(native, NativeRecordType) and field.type.base in binding.owned_records:
                target = target or field.type.base
            if field.type.is_array or (field.type.is_const and field.type.pointer_depth == 0):
                raise NativeImportError(f"{name}.{field.name}: owning input requires assignable non-array fields")
            if target is None:
                if self._record_contains_resources(native):
                    raise NativeImportError(f"{name}.{field.name}: embedded resource record requires owned-records")
                fields.append(NativeRecordInputField(field.name, field.type))
                continue
            nullable = target.endswith("?")
            target = target.removesuffix("?")
            by_value = isinstance(native, NativeRecordType)
            if not isinstance(native, NativePointer) and not by_value:
                raise NativeImportError(
                    f"{name}.{field.name}: object projection requires a pointer field or record value"
                )
            pointee = native if by_value else self._unqualified_native(native.pointee)
            if target in binding.owned_records:
                if by_value and nullable:
                    raise NativeImportError(f"{name}.{field.name}: embedded record input cannot be nullable")
                child = self._record_input(
                    binding, target, projections, object_fields, callback_fields, (*active, name)
                )
                if any(field.callback for field in child.fields):
                    raise NativeImportError("callback fields currently require a root by-value record input")
                child_identity = self._native_types[(binding.module, target)][0]
                child_layout = self._binding_layouts[binding.module][child_identity]
                prefix = ""
                if not isinstance(pointee, NativeRecordType) or pointee.identity != child_identity:
                    if by_value:
                        raise NativeImportError(f"{name}.{field.name}: incompatible projected record value")
                    first = child_layout.fields[0]
                    first_type = self._unqualified_native(first.field_type)
                    if (
                        not isinstance(pointee, NativeRecordType)
                        or not isinstance(first_type, NativeRecordType)
                        or first.offset_bits != "0"
                        or first_type.identity != pointee.identity
                    ):
                        raise NativeImportError(f"{name}.{field.name}: incompatible projected record pointer")
                    prefix = first.name
                value_type = ast.TypeExpr(base=child.input_name, is_nullable=nullable, pointer_depth=int(nullable))
                fields.append(NativeRecordInputField(field.name, value_type, child.name, prefix, by_value=by_value))
            else:
                selected = any(
                    isinstance(owner, ast.ClassDecl)
                    and owner.name == target
                    and owner.source_file.language == "objective-c"
                    for owner in self._declarations.values()
                )
                if not isinstance(pointee, NativeBuiltin) or pointee.name != "void" or not selected:
                    raise NativeImportError(
                        f"{name}.{field.name}: expected an erased pointer to a selected Objective-C object"
                    )
                value_type = ast.TypeExpr(base=target, is_nullable=nullable, pointer_depth=int(nullable))
                fields.append(NativeRecordInputField(field.name, value_type, object_type=target))
        result = NativeRecordInput(name, declaration.source_file.type_spelling, tuple(fields))
        projections[name] = result
        return result

    def _layout_identity(self, record):
        return (
            record.record_kind,
            record.transparent_union,
            record.size_bits,
            record.alignment_bits,
            tuple(
                (
                    field.name,
                    self._type_identity(field.field_type),
                    field.offset_bits,
                    field.is_anonymous,
                    field.is_bitfield,
                    field.width_bits,
                )
                for field in record.fields
            ),
        )

    def _merge_interfaces(self, interfaces):
        for entry in interfaces:
            previous = self._interfaces.get(entry.name)
            if self._interface_names.get(entry.identity, entry.name) != entry.name or (
                previous is not None
                and (
                    previous.identity != entry.identity or (previous.complete and entry.complete and previous != entry)
                )
            ):
                raise NativeImportError(f"conflicting Objective-C interface {entry.name!r}")
            self._interface_names[entry.identity] = entry.name
            if previous is None or entry.complete:
                self._interfaces[entry.name] = entry

    def _coalesce(self):
        """Keep all visibility owners, but select one checked semantic declaration."""
        selected = {}
        for key, declaration in self._declarations.items():
            name = key[1]
            if isinstance(declaration, ast.ClassDecl) and declaration.source_file.language == "objective-c":
                current = self._interfaces.get(name)
                ancestors = []
                while current is not None and current.superclass:
                    current = self._interfaces[self._interface_names[current.superclass]]
                    ancestors.append(current.name)
                if name != "id":
                    ancestors.append("id")
                declaration.source_file.native_ancestors = tuple(ancestors)
            if name not in selected:
                selected[name] = key
                continue
            previous_key = selected[name]
            previous = self._declarations[previous_key]
            origin = declaration.source_file
            previous_origin = previous.source_file
            shared_c_record = (
                isinstance(previous, ast.StructDecl)
                and isinstance(declaration, ast.StructDecl)
                and bool(previous.fields)
                and bool(declaration.fields)
                and {previous_origin.language, origin.language} == {"c", "objective-c"}
            )
            if (
                type(previous) is not type(declaration)
                or self._native_types[previous_key] != self._native_types[key]
                or previous_origin.type_spelling != origin.type_spelling
                or previous_origin.read_only != origin.read_only
                or previous_origin.value_only != origin.value_only
                or previous_origin.call_contract != origin.call_contract
                or previous_origin.resource != origin.resource
                or (previous_origin.language != origin.language and not shared_c_record)
                or (
                    isinstance(declaration, ast.StructDecl)
                    and previous.fields
                    and declaration.fields
                    and previous_origin.field_contracts != origin.field_contracts
                )
            ):
                raise IncludeResolutionError(
                    f"{origin}: conflicting native declaration {name!r} also imported by {previous_origin}"
                )
            if shared_c_record:
                # Layout identity was checked across SDK reads above. When C
                # also owns the complete record, use that SDK type in both
                # translation units, not an Objective-C-only value projection.
                if origin.language == "c":
                    previous_origin.coalesced = True
                    selected[name] = key
                else:
                    origin.coalesced = True
                continue
            if isinstance(declaration, ast.ClassDecl) and origin.language == "objective-c":
                self._merge_objective_c_methods(previous, declaration)
                origin.coalesced = True
                continue
            if isinstance(declaration, ast.ClassDecl) and origin.resource is not None:
                previous_origin.native_ancestors = tuple(
                    dict.fromkeys((*previous_origin.native_ancestors, *origin.native_ancestors))
                )
                origin.native_ancestors = previous_origin.native_ancestors
            # Prefer selected record fields to an opaque parameter type,
            # retaining both modules' pre-analysis visibility owners.
            if isinstance(declaration, ast.StructDecl) and (
                (previous.is_forward and not declaration.is_forward) or (not previous.fields and declaration.fields)
            ):
                previous_origin.coalesced = True
                selected[name] = key
            else:
                origin.coalesced = True

    def _merge_objective_c_methods(self, previous, declaration):
        origin = declaration.source_file
        selected = previous.source_file
        for name, method in origin.methods.items():
            if name in selected.methods and selected.methods[name] != method:
                raise IncludeResolutionError(
                    f"{origin}: conflicting native declaration {declaration.name!r}, method {name!r}, also imported by {selected}"
                )
        previous.members.extend(member for member in declaration.members if member.name not in selected.methods)
        selected.methods.update(origin.methods)
        selected.headers = tuple(dict.fromkeys((*selected.headers, *origin.headers)))

    def _add(
        self,
        name,
        declaration,
        native_type=None,
        type_spelling="",
        read_only=False,
        call_contract=None,
        resource=None,
        value_only=False,
        objective_c_protocol=False,
    ):
        key = (str(self._origin), name)
        if key in self._declarations:
            previous = self._declarations[key]
            if (
                self._native_types.get(key) != native_type
                or type(previous) is not type(declaration)
                or previous.source_file.type_spelling != type_spelling
                or previous.source_file.read_only != read_only
                or previous.source_file.value_only != value_only
                or previous.source_file.call_contract != call_contract
                or previous.source_file.resource != resource
                or previous.source_file.objective_c_protocol != objective_c_protocol
            ):
                raise NativeImportError(f"conflicting native declaration {name!r}")
            return
        declaration.source_file = NativeHeaderSource(
            str(self._origin),
            self._origin.header,
            type_spelling,
            read_only,
            call_contract,
            language=self._origin.language,
            resource=resource,
            value_only=value_only,
            objective_c_protocol=objective_c_protocol,
        )
        self._declarations[key] = declaration
        self._native_types[key] = native_type

    def _qualify(self, projected, native, *, call_boundary=False):
        qualifiers = native.qualifiers
        if (
            qualifiers.is_restrict
            or qualifiers.is_volatile
            or (not call_boundary and qualifiers.nullability != "unannotated")
        ):
            raise NativeImportError("native qualifier requires native-type lowering; refusing a lossy projection")
        qualified_type = native
        while isinstance(qualified_type, (NativeAlias, NativeQualifiedType)):
            qualified_type = qualified_type.underlying
        handle_record = (
            self._without_spelling_wrappers(qualified_type.pointee)
            if isinstance(qualified_type, NativePointer)
            else None
        )
        # Preserve the SDK typedef: const qualifies its handle slot, not the
        # opaque pointee. Unnamed/layered native pointers remain unsupported.
        handle_alias = (
            isinstance(native, NativeAlias)
            and projected.base == native.name
            and projected.pointer_depth == 0
            and isinstance(handle_record, NativeRecordType)
            and not handle_record.complete
        )
        if (
            qualifiers.is_const
            and not handle_alias
            and not isinstance(qualified_type, (NativeBuiltin, NativeRecordType, NativeEnumType))
        ):
            raise NativeImportError("pointer/alias const requires native-type lowering; refusing a lossy projection")
        return replace(projected, is_const=projected.is_const or qualifiers.is_const)

    def _type_identity(self, native):
        # Typedef and spelling layers do not create new C types. Peel only
        # layers that add no qualifiers; retain all pointer/record identities
        # and qualification boundaries rather than comparing storage size.
        while (
            isinstance(native, (NativeAlias, NativeQualifiedType)) and native.qualifiers == native.underlying.qualifiers
        ):
            native = native.underlying
        identity = (type(native), native.qualifiers)
        if isinstance(native, NativeBuiltin):
            return (*identity, native.name, native.bits, native.alignment_bits, native.signedness)
        if isinstance(native, NativeRecordType):
            # Opaque describes this use of the record, not a distinct C type.
            return (*identity, native.identity, native.record_kind)
        if isinstance(native, NativeObjectiveCObject):
            return (
                *identity,
                native.identity,
                native.name,
                native.class_object,
                tuple(native.protocols),
                tuple(self._type_identity(argument) for argument in native.type_arguments),
            )
        if isinstance(native, NativePointer):
            return (*identity, self._type_identity(native.pointee))
        if isinstance(native, NativeObjectiveCBlock):
            return (*identity, self._type_identity(native.signature))
        if isinstance(native, NativeAlias):
            return (*identity, native.name, self._type_identity(native.underlying))
        if isinstance(native, NativeQualifiedType):
            return (*identity, self._type_identity(native.underlying))
        if isinstance(native, NativeFunctionType):
            return (
                *identity,
                native.variadic,
                native.calling_convention,
                self._type_identity(native.return_type),
                tuple(self._type_identity(parameter) for parameter in native.parameters),
            )
        if isinstance(native, NativeArrayType):
            return (*identity, native.count, self._type_identity(native.element))
        if isinstance(native, NativeEnumType):
            return (*identity, native.identity, self._type_identity(native.underlying))
        raise NativeImportError("unsupported native type identity")

    def _record(self, native, alias=""):
        key = (str(self._origin), native.identity)
        if key not in self._records:
            name = native.name or alias
            if not name:
                raise NativeImportError("anonymous native record requires a named typedef")
            # A complete SDK type can own storage even when imported through
            # a pointer. Its fields remain unavailable until explicitly read;
            # the included header, not a mirrored record, owns sizeof/alignment.
            declaration = ast.StructDecl(
                name=name, fields=[], is_forward=not native.complete, is_union=native.record_kind == "union"
            )
            spelling = f"{native.record_kind} {native.tag_name}" if native.tag_name else name
            self._add(name, declaration, (native.identity, native.record_kind), spelling)
            self._records[key] = declaration
        declaration = self._records[key]
        if not native.opaque and key not in self._expanded_records:
            layout = self._layouts[native.identity]
            if layout.record_kind != "struct" or layout.record_kind != native.record_kind:
                raise NativeImportError("native union values require native-type lowering")
            # Register the owner before walking fields so recursive pointers
            # share its identity without recursively copying its layout.
            declaration.is_forward = False
            self._expanded_records.add(key)
            for field in layout.fields:
                if field.is_anonymous or field.is_bitfield or not field.name:
                    raise NativeImportError("anonymous fields and bitfields require native-type lowering")
                if self._managed_callback_signature(field.field_type):
                    self._record_private_fields.setdefault(native.identity, set()).add(field.name)
                if field.name in self._record_private_fields.get(native.identity, ()):
                    declaration.source_file.private_fields = True
                    continue
                if self._origin.language == "objective-c":
                    value_type = self._objective_c_value(field.field_type)
                    if value_type.is_const:
                        raise NativeImportError("Objective-C const record fields require initialization-only lowering")
                    declaration.fields.append(ast.FieldDef(name=field.name, type=value_type))
                    continue
                callback = self._callback_field(field.field_type)
                if callback is None:
                    projected = self._field_type(field.field_type)
                else:
                    projected, contract = callback
                    if any(contract.nonnull_parameters):
                        declaration.source_file.field_contracts[field.name] = contract
                declaration.fields.append(ast.FieldDef(name=field.name, type=projected))
        return ast.TypeExpr(base=declaration.name)

    def _managed_callback_signature(self, native):
        pointer = self._unqualified_native(native)
        signature = self._unqualified_native(pointer.pointee) if isinstance(pointer, NativePointer) else None
        return isinstance(signature, NativeFunctionType) and any(
            self._resource_name(value) for value in (signature.return_type, *signature.parameters)
        )

    def _callback_field(self, native):
        pointer = native
        while isinstance(pointer, (NativeAlias, NativeQualifiedType)):
            pointer = pointer.underlying
        if not isinstance(pointer, NativePointer):
            return None
        signature = pointer.pointee
        while isinstance(signature, (NativeAlias, NativeQualifiedType)):
            signature = signature.underlying
        if not isinstance(signature, NativeFunctionType):
            return None
        self._require_qualified_convention(signature)
        if self._call_nullability(native) == "nonnull":
            raise NativeImportError("nested native non-null contracts require native-type lowering")
        if signature.variadic:
            raise NativeImportError("variadic native callbacks require adapter lowering")
        if self._call_nullability(signature.return_type) == "nonnull":
            raise NativeImportError("native callback non-null results require adapter lowering")
        contract = NativeCallContract(
            tuple(self._call_nullability(value) == "nonnull" for value in signature.parameters)
        )
        projected = ast.TypeExpr(
            base="__fn_ptr",
            generic_args=[
                self._type(self._without_call_nullability(signature.return_type)),
                *(self._type(self._without_call_nullability(value, parameter=True)) for value in signature.parameters),
            ],
        )
        # Incoming callback arguments may have stronger guarantees than BTRC
        # requires. Keep that direction on the field: a read cannot erase it.
        current = native
        while True:
            projected = self._qualify(projected, current, call_boundary=True)
            if not isinstance(current, (NativeAlias, NativeQualifiedType)):
                break
            current = current.underlying
        return self._qualify(projected, signature), contract

    def _field_type(self, native):
        native = self._without_spelling_wrappers(self._without_nested_nullable(native))
        if isinstance(native, NativeArrayType):
            if native.count is None or not 0 < int(native.count) <= 2147483647:
                raise NativeImportError("native array field requires a positive representable fixed bound")
            element = self._field_type(native.element)
            if element.is_array:
                raise NativeImportError("multidimensional native array fields require native-type lowering")
            return self._qualify(
                replace(element, is_array=True, array_size=ast.IntLiteral(value=int(native.count), raw=native.count)),
                native,
            )
        return self._type(native)

    @staticmethod
    def _require_qualified_convention(function) -> None:
        """Only the C convention is qualified; the reader reports the others."""
        if function.calling_convention != "c":
            raise NativeImportError(f"native calling convention '{function.calling_convention}' is not supported")

    def _without_spelling_wrappers(self, native):
        while isinstance(native, NativeQualifiedType):
            if native.qualifiers != native.underlying.qualifiers:
                raise NativeImportError("qualified native wrapper requires native-type lowering")
            native = native.underlying
        return native

    def _type(self, native):
        if self._resource_name(native) or any(
            self._type_identity(native) == self._type_identity(resource_type)
            for resource_type in self._resource_types.values()
            if not isinstance(self._unqualified_native(resource_type.pointee), NativeBuiltin)
        ):
            raise NativeImportError("resource storage requires a checked managed call boundary")
        native = self._without_spelling_wrappers(native)
        if isinstance(native, NativeBuiltin):
            if native.name not in {
                "void",
                "bool",
                "_Bool",
                "char",
                "signed char",
                "unsigned char",
                "short",
                "unsigned short",
                "int",
                "unsigned int",
                "long",
                "unsigned long",
                "long long",
                "unsigned long long",
                "float",
                "double",
            }:
                raise NativeImportError(f"unsupported native scalar {native.name!r}")
            projected = ast.TypeExpr(base="bool" if native.name in {"bool", "_Bool"} else native.name)
        elif isinstance(native, NativeAlias):
            original = (
                self._qualify(self._record(native.underlying, native.name), native.underlying)
                if isinstance(native.underlying, NativeRecordType)
                else self._enum(native.underlying, native.name)
                if isinstance(native.underlying, NativeEnumType)
                else self._type(native.underlying)
            )
            if original.base != native.name:
                self._add(
                    native.name,
                    ast.TypedefDecl(original=original, alias=native.name),
                    self._type_identity(native.underlying),
                )
            projected = ast.TypeExpr(base=native.name)
        elif isinstance(native, NativeEnumType):
            projected = self._enum(native)
        elif isinstance(native, NativePointer):
            pointee = self._without_spelling_wrappers(native.pointee)
            if isinstance(pointee, NativeFunctionType):
                function = pointee
                self._require_qualified_convention(function)
                if function.variadic:
                    raise NativeImportError("variadic native callbacks require adapter lowering")
                projected = ast.TypeExpr(
                    base="__fn_ptr",
                    generic_args=[self._type(function.return_type), *(self._type(t) for t in function.parameters)],
                )
                projected = self._qualify(projected, function)
            else:
                pointee = self._type(native.pointee)
                projected = replace(pointee, pointer_depth=pointee.pointer_depth + 1)
        elif isinstance(native, NativeRecordType):
            projected = self._record(native)
        else:
            raise NativeImportError(f"{type(native).__name__} requires native-type lowering")
        return self._qualify(projected, native)

    def _enum(self, native, alias=""):
        underlying = self._type(native.underlying)
        name = native.name or alias
        if not name:
            return self._qualify(underlying, native)
        self._add(
            name,
            ast.TypedefDecl(original=underlying, alias=name),
            ("native-enum", native.identity, self._type_identity(native.underlying)),
            type_spelling=f"enum {native.name}" if native.name else alias,
        )
        return self._qualify(ast.TypeExpr(base=name), native)

    def _validate_copy_qualifiers(self, native):
        while True:
            if native.qualifiers.is_volatile or native.qualifiers.is_restrict:
                raise NativeImportError("copied-results/output-offsets does not support volatile or restrict storage")
            if isinstance(native, (NativeAlias, NativeQualifiedType)):
                native = native.underlying
            elif isinstance(native, NativePointer):
                native = native.pointee
            else:
                return

    def _project_copied_result(self, declaration, parameter_names):
        binding = self._copied_results.get(declaration.name)
        if binding is None:
            return None
        kind, owner, length_function, arguments = binding
        self._validate_copy_qualifiers(declaration.signature.return_type)
        pointer = self._unqualified_native(declaration.signature.return_type)
        element = self._unqualified_native(pointer.pointee) if isinstance(pointer, NativePointer) else None
        accepted = {"char"} if kind == "string" else {"char", "signed char", "unsigned char", "void"}
        if (
            not isinstance(element, NativeBuiltin)
            or element.name not in accepted
            or not self._native_is_const(pointer.pointee)
        ):
            raise NativeImportError("copied-results requires a const character/byte pointer result")
        owner_index = -1
        if owner:
            if owner not in parameter_names:
                raise NativeImportError("copied-results names an unknown owner parameter")
            owner_index = parameter_names.index(owner)
            key = f"{declaration.name}.{owner}"
            if key not in self._resource_borrows or not self._project_resource_position(
                key, declaration.signature.parameters[owner_index], consume=False
            ):
                raise NativeImportError("copied-results owner requires a borrowed native resource")
        indices = []
        if kind == "bytes":
            function = self._callback_exports.get(length_function)
            if (
                not isinstance(function, NativeFunction)
                or length_function in self._resource_operations
                or function.signature.variadic
                or any(parameter.cf_consumed or parameter.ns_consumed for parameter in function.parameter_semantics)
            ):
                raise NativeImportError("copied-results length-function requires a selected non-consuming C function")
            result = self._unqualified_native(function.signature.return_type)
            if not isinstance(result, NativeBuiltin) or result.name != "int":
                raise NativeImportError("copied-results length-function requires a signed int byte count")
            if len(arguments) != len(function.signature.parameters) or any(
                argument not in parameter_names for argument in arguments
            ):
                raise NativeImportError(
                    "copied-results length-arguments must match the length-function arity and parameters"
                )
            for target, name in zip(function.signature.parameters, arguments, strict=True):
                index = parameter_names.index(name)
                source = declaration.signature.parameters[index]
                if self._type_identity(target) != self._type_identity(source):
                    raise NativeImportError("copied-results length argument has incompatible SDK type")
                indices.append(index)
            if owner_index not in indices:
                raise NativeImportError("copied-results length-function must use the original owner")
        self._copied_results.pop(declaration.name)
        return NativeCopiedResult(kind, owner_index, length_function, tuple(indices))

    def _project_output_offset(self, declaration, parameter_names, owned_index):
        selected = [
            (key, value) for key, value in self._output_offsets.items() if key.split(".", 1)[0] == declaration.name
        ]
        if not selected:
            return None
        key, (input_name, length_name, field) = selected[0]
        output_name = key.split(".", 1)[1]
        if any(name not in parameter_names for name in (output_name, input_name, length_name)):
            raise NativeImportError("output-offsets names an unknown parameter")
        output_index, input_index, length_index = (
            parameter_names.index(name) for name in (output_name, input_name, length_name)
        )
        if owned_index in {output_index, input_index, length_index}:
            raise NativeImportError("output-offsets cannot reuse an owned resource output")
        signature = declaration.signature
        for index in (output_index, input_index, length_index):
            self._validate_copy_qualifiers(signature.parameters[index])
        output = self._unqualified_native(signature.parameters[output_index])
        pointer = self._unqualified_native(output.pointee) if isinstance(output, NativePointer) else None
        element = self._unqualified_native(pointer.pointee) if isinstance(pointer, NativePointer) else None
        source = self._unqualified_native(signature.parameters[input_index])
        source_element = self._unqualified_native(source.pointee) if isinstance(source, NativePointer) else None
        length = self._unqualified_native(signature.parameters[length_index])
        if (
            not isinstance(element, NativeBuiltin)
            or element.name != "char"
            or not self._native_is_const(pointer.pointee)
            or self._native_is_const(output.pointee)
        ):
            raise NativeImportError("output-offsets requires a mutable const-char-pointer output slot")
        if (
            not isinstance(source_element, NativeBuiltin)
            or source_element.name != "char"
            or not self._native_is_const(source.pointee)
        ):
            raise NativeImportError("output-offsets input requires a const char pointer")
        if not isinstance(length, NativeBuiltin) or length.name != "int":
            raise NativeImportError("output-offsets length requires the supported signed int byte count")
        if f"{declaration.name}.{input_name}" not in self._borrows:
            raise NativeImportError("output-offsets input requires read-only-borrows")
        self._output_offsets.pop(key)
        return NativeOutputOffset(output_index, input_index, length_index, field)

    def _project_owned_output(self, declaration, parameter_names):
        if declaration.name in self._initializers:
            return self._project_initializer(declaration, parameter_names)
        # A dispatched COM method's "<R>.<method>.<parameter>" output is
        # projected with its table, not by a function of the same name.
        selected = [
            (key, result)
            for key, result in self._owned_outputs.items()
            if key.count(".") == 1 and key.split(".", 1)[0] == declaration.name
        ]
        if not selected:
            return None
        key, result_name = selected[0]
        if key in self._owned_output_resources:
            return None
        parameter_name = key.split(".", 1)[1]
        if parameter_name not in parameter_names:
            raise NativeImportError("owned-outputs names an unknown parameter")
        index = parameter_names.index(parameter_name)
        pointer = self._unqualified_native(declaration.signature.parameters[index])
        if (
            not isinstance(pointer, NativePointer)
            or not isinstance(self._unqualified_native(pointer.pointee), NativePointer)
            or self._native_is_const(pointer.pointee)
        ):
            raise NativeImportError("owned-outputs requires a mutable resource pointer output slot")
        resource = self._resource_name(pointer.pointee)
        if not resource or self._resources[resource].ownership not in ("unique", "com"):
            raise NativeImportError("owned-outputs requires a declared unique resource")
        if self._resources[resource].storage:
            raise NativeImportError("inline resources require checked initializers, not owned pointer outputs")
        if not self._resource_pointer_accepts(
            self._resource_types[resource], pointer.pointee
        ) or not self._resource_pointer_accepts(pointer.pointee, self._resource_types[resource]):
            raise NativeImportError("owned-outputs has incompatible resource pointer qualifiers")
        native_status = self._unqualified_native(declaration.signature.return_type)
        if isinstance(native_status, NativeEnumType):
            native_status = self._unqualified_native(native_status.underlying)
        if not isinstance(native_status, NativeBuiltin) or native_status.name not in {
            "bool",
            "_Bool",
            "char",
            "signed char",
            "unsigned char",
            "short",
            "unsigned short",
            "int",
            "unsigned int",
            "long",
            "unsigned long",
            "long long",
            "unsigned long long",
        }:
            raise NativeImportError("owned-outputs requires an integral or enum status result")
        # A COM [out] interface reports an HRESULT (native-interop-ownership.md section 2.4).
        if (self._resources[resource].ownership == "com") != (self._owned_output_statuses.get(key) == "hresult"):
            raise NativeImportError("owned-outputs status = hresult pairs with a com interface output")
        if self._owned_output_statuses.get(key) == "hresult" and not self._com_integer(
            declaration.signature.return_type, "signed"
        ):
            raise NativeImportError(
                f"owned-outputs {key}: status = hresult and status-results require a 32-bit signed result"
            )
        status_type = self._type(declaration.signature.return_type)
        offset = self._project_output_offset(declaration, parameter_names, index)
        self._owned_output_class(result_name, status_type, resource, offset)
        self._owned_outputs.pop(key)
        return NativeOwnedOutput(index, result_name, resource, status_type, offset)

    def _project_initializer(self, declaration, names):
        binding = self._initializers[declaration.name]
        if binding.parameter not in names:
            raise NativeImportError("initializer names an unknown storage parameter")
        index = names.index(binding.parameter)
        native = declaration.signature.parameters[index]
        resource_type = self._resource_types[binding.resource]
        if not self._resource_pointer_accepts(native, resource_type) or not self._resource_pointer_accepts(
            resource_type, native
        ):
            raise NativeImportError("initializer requires exactly its mutable inline resource pointer")
        success = self._callback_exports.get(binding.success)
        if (
            binding.success
            and not isinstance(success, NativeConstant)
            and not (isinstance(success, NativeGlobal) and success.read_only)
        ):
            raise NativeImportError("initializer success requires a selected read-only SDK constant")
        statuses = []
        for value in (
            declaration.signature.return_type,
            success.value_type if success else declaration.signature.return_type,
        ):
            value = self._unqualified_native(value)
            if isinstance(value, NativeEnumType):
                value = self._unqualified_native(value.underlying)
            if not isinstance(value, NativeBuiltin) or value.name not in {
                "bool",
                "_Bool",
                "char",
                "signed char",
                "unsigned char",
                "short",
                "unsigned short",
                "int",
                "unsigned int",
                "long",
                "unsigned long",
                "long long",
                "unsigned long long",
            }:
                raise NativeImportError("initializer status and success require matching integral SDK types")
            statuses.append(value.name)
        if statuses[0] != statuses[1]:
            raise NativeImportError("initializer status and success require matching integral SDK types")
        copied_input, length = -1, -1
        if binding.copied_input:
            if binding.copied_input not in names or binding.length not in names:
                raise NativeImportError("initializer copied input names an unknown parameter")
            copied_input, length = names.index(binding.copied_input), names.index(binding.length)
            pointer = self._unqualified_native(declaration.signature.parameters[copied_input])
            scalar = self._unqualified_native(pointer.pointee) if isinstance(pointer, NativePointer) else None
            if (
                not isinstance(pointer, NativePointer)
                or not self._native_is_const(pointer.pointee)
                or not isinstance(scalar, NativeBuiltin)
                or scalar.name not in {"void", "char", "signed char", "unsigned char"}
            ):
                raise NativeImportError("initializer copied input requires a const byte pointer")
            self._validate_copy_qualifiers(declaration.signature.parameters[copied_input])
            native_length = self._unqualified_native(declaration.signature.parameters[length])
            if not isinstance(native_length, NativeBuiltin) or native_length.name not in {
                "unsigned int",
                "unsigned long",
                "unsigned long long",
            }:
                raise NativeImportError("initializer copied input requires an unsigned byte length")
            if f"{declaration.name}.{binding.copied_input}" not in self._borrows:
                raise NativeImportError("initializer copied input requires read-only-borrows")
        for parameter_index, parameter in enumerate(declaration.signature.parameters):
            if parameter_index in (index, copied_input):
                continue
            resource = self._resource_name(parameter)
            borrowed = resource and f"{declaration.name}.{names[parameter_index]}" in self._resource_borrows
            if not borrowed and not isinstance(self._unqualified_native(parameter), (NativeBuiltin, NativeEnumType)):
                raise NativeImportError(
                    "initializer additional parameters require SDK scalars; retained dependencies need an explicit contract"
                )
        if any(name == binding.result for _, name in self._declarations) or any(
            value.name == binding.result for value in self._input_classes
        ):
            raise NativeImportError("conflicting initializer result class")
        status_type = self._type(declaration.signature.return_type)
        self._input_classes.append(
            ast.ClassDecl(
                name=binding.result,
                members=[
                    ast.FieldDecl(access="public", name="called", type=ast.TypeExpr(base="bool")),
                    ast.FieldDecl(access="public", name="status", type=status_type),
                    ast.FieldDecl(
                        access="public",
                        name="value",
                        type=ast.TypeExpr(base=binding.resource, is_nullable=True, pointer_depth=1),
                    ),
                ],
                source_file=NativeGeneratedSource(self._origin),
            )
        )
        self._initializers.pop(declaration.name)
        return NativeOwnedOutput(
            index,
            binding.result,
            binding.resource,
            status_type,
            initializer=NativeInitializer(binding.success, copied_input, length),
        )

    def _project_copied_input(self, declaration, names):
        selected = [
            (key, value) for key, value in self._copied_inputs.items() if key.split(".", 1)[0] == declaration.name
        ]
        if not selected:
            return None
        key, (owner, length) = selected[0]
        input_name = key.split(".", 1)[1]
        native_return = self._unqualified_native(declaration.signature.return_type)
        if (
            declaration.signature.variadic
            or len(names) != 3
            or any(name not in names for name in (owner, input_name, length))
            or not isinstance(native_return, NativeBuiltin)
            or native_return.name != "void"
        ):
            raise NativeImportError(
                "copied-inputs requires a void SDK setter with exactly owner, byte pointer and length"
            )
        owner_index, input_index, length_index = names.index(owner), names.index(input_name), names.index(length)
        resource = self._resource_name(declaration.signature.parameters[owner_index])
        if not resource or self._resources[resource].storage != "inline" or resource not in self._resource_initializers:
            raise NativeImportError("copied-inputs requires an initialized inline resource owner")
        if self._resource_initializers[resource].copied_input or resource in self._attached_resources:
            raise NativeImportError(
                "copied-inputs requires one write-once attachment per resource without initializer input"
            )
        pointer = self._unqualified_native(declaration.signature.parameters[input_index])
        scalar = self._unqualified_native(pointer.pointee) if isinstance(pointer, NativePointer) else None
        if (
            not isinstance(pointer, NativePointer)
            or not self._native_is_const(pointer.pointee)
            or not isinstance(scalar, NativeBuiltin)
            or scalar.name not in {"void", "char", "signed char", "unsigned char"}
        ):
            raise NativeImportError("copied-inputs requires a const byte pointer")
        self._validate_copy_qualifiers(declaration.signature.parameters[input_index])
        size = self._unqualified_native(declaration.signature.parameters[length_index])
        if not isinstance(size, NativeBuiltin) or size.name not in {
            "unsigned int",
            "unsigned long",
            "unsigned long long",
        }:
            raise NativeImportError("copied-inputs requires an unsigned byte length")
        self._attached_resources.add(resource)
        self._copied_inputs.pop(key)
        return NativeCopiedInput(owner_index, input_index, length_index, resource)

    def _import_resource_output(self, declaration, imported):
        selected = [
            (key, value)
            for key, value in self._owned_output_resources.items()
            if key.split(".", 1)[0] == declaration.name
        ]
        if not selected:
            return
        key, projection = selected[0]
        names = self._parameter_names(declaration.parameter_semantics)
        output_name = key.split(".", 1)[1]
        if output_name not in names or projection.size_parameter not in names:
            raise NativeImportError("erased owned-outputs names an unknown output or size parameter")
        index, size_index = names.index(output_name), names.index(projection.size_parameter)
        output_pointer = self._unqualified_native(declaration.signature.parameters[index])
        size_pointer = self._unqualified_native(declaration.signature.parameters[size_index])
        if (
            not isinstance(output_pointer, NativePointer)
            or self._native_is_const(output_pointer.pointee)
            or not isinstance(self._unqualified_native(output_pointer.pointee), NativeBuiltin)
            or self._unqualified_native(output_pointer.pointee).name != "void"
        ):
            raise NativeImportError("erased owned-outputs requires mutable void-pointer output storage")
        size_value = self._unqualified_native(size_pointer.pointee) if isinstance(size_pointer, NativePointer) else None
        if (
            not isinstance(size_value, NativeBuiltin)
            or self._native_is_const(size_pointer.pointee)
            or size_value.name
            not in {"unsigned char", "unsigned short", "unsigned int", "unsigned long", "unsigned long long"}
        ):
            raise NativeImportError("erased owned-outputs requires an unsigned integral mutable size pointer")
        status = self._unqualified_native(declaration.signature.return_type)
        if isinstance(status, NativeEnumType):
            status = self._unqualified_native(status.underlying)
        if not isinstance(status, NativeBuiltin) or status.name not in {
            "bool",
            "_Bool",
            "char",
            "signed char",
            "unsigned char",
            "short",
            "unsigned short",
            "int",
            "unsigned int",
            "long",
            "unsigned long",
            "long long",
            "unsigned long long",
        }:
            raise NativeImportError("owned-outputs requires an integral or enum status result")
        contract = imported.source_file.call_contract
        if (
            contract.callbacks
            or contract.realtime_safe
            or contract.owned_output
            or contract.record_output
            or any(contract.record_inputs)
            or any(offset.split(".", 1)[0] == declaration.name for offset in self._output_offsets)
        ):
            raise NativeImportError(
                "erased owned-outputs cannot combine callbacks, realtime, record outputs or output-offsets"
            )
        resource = projection.resource
        if resource not in self._resources or self._resources[resource].ownership != "reference-counted":
            raise NativeImportError("erased owned-outputs requires a declared reference-counted resource")
        result_name = self._owned_outputs[key]
        if any(name in {result_name, projection.alias} for _, name in self._declarations) or any(
            value.name in {result_name, projection.alias} for value in self._input_classes
        ):
            raise NativeImportError("conflicting erased owned-output alias or result class")
        size_type = self._type(size_pointer.pointee)
        result_type = ast.TypeExpr(base=result_name)
        self._input_classes.append(
            ast.ClassDecl(
                name=result_name,
                members=[
                    ast.FieldDecl(access="public", name="status", type=imported.return_type),
                    ast.FieldDecl(access="public", name="size", type=size_type),
                    ast.FieldDecl(access="public", name="sizeValid", type=ast.TypeExpr(base="bool")),
                    ast.FieldDecl(
                        access="public",
                        name="value",
                        type=ast.TypeExpr(base=resource, is_nullable=True, pointer_depth=1),
                    ),
                ],
                source_file=NativeGeneratedSource(self._origin),
            )
        )
        output = NativeOwnedOutput(
            index,
            result_name,
            resource,
            imported.return_type,
            sized_resource=NativeSizedResourceOutput(size_index, size_type, declaration.name),
        )
        visible = [position for position in range(len(names)) if not output.hides(position)]
        alias_contract = replace(
            contract,
            nonnull_parameters=tuple(contract.nonnull_parameters[position] for position in visible),
            read_only_borrows=tuple(contract.read_only_borrows[position] for position in visible),
            resource_parameters=tuple(contract.resource_parameters[position] for position in visible),
            owned_output=output,
        )
        alias = ast.FunctionDecl(
            name=projection.alias,
            return_type=result_type,
            params=[imported.params[position] for position in visible],
            body=None,
        )
        self._add(
            projection.alias,
            alias,
            ("sized-resource-output", declaration.name, key, projection),
            call_contract=alias_contract,
        )
        self._owned_outputs.pop(key)
        self._owned_output_resources.pop(key)

    def _project_variadic(self, declaration, parameter_names):
        selected = [
            (key, shape)
            for key, shape in self._variadic_calls.items()
            if key == declaration.name or key.startswith(declaration.name + ".")
        ]
        if not selected:
            if declaration.signature.variadic:
                raise NativeImportError("variadic native calls require a selected variadic-calls shape")
            return -1, "", (), ()
        key, shape = selected[0]
        if not declaration.signature.variadic:
            raise NativeImportError("variadic-calls requires an SDK variadic function")
        if key == declaration.name:
            # A whole-function shape keeps every fixed parameter visible and
            # fixes the tail for every call, whatever the fixed arguments say.
            index, bound = -1, ""
        else:
            index, bound = self._variadic_selector(declaration, parameter_names, key, shape), shape.value
        parameters = []
        occupied = set(parameter_names)
        for position, spelling in enumerate(shape.arguments):
            pointer = spelling.endswith("*")
            scalar = spelling[:-1].strip() if pointer else spelling
            const = scalar.startswith("const ")
            base = scalar[6:] if const else scalar
            name = f"variadicArgument{position}"
            while name in occupied:
                name += "_"
            occupied.add(name)
            parameters.append(
                ast.Param(type=ast.TypeExpr(base=base, is_const=const, pointer_depth=int(pointer)), name=name)
            )
        self._variadic_calls.pop(key)
        return index, bound, tuple(parameters), shape.arguments

    def _variadic_selector(self, declaration, parameter_names, key, shape):
        parameter = key.split(".", 1)[1]
        if parameter not in parameter_names:
            raise NativeImportError("variadic-calls names an unknown selector parameter")
        index = parameter_names.index(parameter)
        constant = self._callback_exports.get(shape.value)
        if not isinstance(constant, NativeConstant) and not (isinstance(constant, NativeGlobal) and constant.read_only):
            raise NativeImportError("variadic-calls value must be a selected read-only SDK integer constant")
        types = [declaration.signature.parameters[index], constant.value_type]
        bases = []
        for native in types:
            while isinstance(native, (NativeAlias, NativeQualifiedType, NativeEnumType)):
                native = native.underlying
            if not isinstance(native, NativeBuiltin) or native.name not in {
                "int",
                "unsigned int",
                "long",
                "unsigned long",
                "long long",
                "unsigned long long",
            }:
                raise NativeImportError("variadic-calls selector and value must be promoted integral SDK types")
            bases.append(native.name)
        if bases[0] != bases[1]:
            raise NativeImportError("variadic-calls selector and value must have the same SDK integer type")
        return index

    def _transparent_union_member(self, native):
        """The first member of a GNU transparent-union parameter, else None.

        GCC passes such an argument with its first member's convention and
        converts any member type at the call, so that member is the projected
        parameter type (glibc's `__CONST_SOCKADDR_ARG` becomes the portable
        `const struct sockaddr*`). Every other by-value union stays refused.
        """
        record = self._unqualified_native(native)
        if not isinstance(record, NativeRecordType) or record.opaque:
            return None
        layout = self._layouts.get(record.identity)
        if layout is None or not layout.transparent_union:
            return None
        member = layout.fields[0]
        if member.is_anonymous or member.is_bitfield:
            raise NativeImportError("transparent-union parameters require a named first member")
        return member.field_type

    def _parameter_names(self, semantics):
        occupied = {parameter.name for parameter in semantics if parameter.name}
        names = []
        for index, parameter in enumerate(semantics):
            name = parameter.name
            if not name:
                name = f"argument{index}"
                while name in occupied:
                    name += "_"
                occupied.add(name)
            names.append(name)
        return tuple(names)

    def _import(self, declaration):
        if declaration.name in self._callback_operations:
            return
        if (
            self._origin.language == "objective-c"
            and isinstance(declaration, NativeFunction)
            and any(
                key.startswith(declaration.name + ".") and binding.lifetime == "instantiated"
                for key, binding in self._callbacks.items()
            )
        ):
            self._import_instantiated_entry(declaration)
            return
        if self._origin.language == "objective-c" and not isinstance(
            declaration, (NativeObjectiveCMethod, NativeConstant, NativeStringConstant, NativeGlobal)
        ):
            raise NativeImportError("Objective-C header declarations require adapter lowering")
        contract = None
        if isinstance(declaration, NativeFunction):
            if declaration.name in self._resource_operations:
                # Only the binding that declares the operation hides it; an
                # ordinary selection elsewhere is the reserved conflict,
                # whichever binding is resolved first.
                if declaration.name not in self._binding_operations:
                    raise NativeImportError("resource lifetime operations are reserved across native bindings")
                return
            signature = declaration.signature
            self._require_qualified_convention(signature)
            if self._com_binding and "pUnkOuter" in (parameter.name for parameter in declaration.parameter_semantics):
                raise NativeImportError(
                    f"{declaration.name}: COM aggregation is not supported; pUnkOuter must be hidden or null"
                )
            # Emit calls through the included header's source spelling. The C
            # compiler owns SDK asm labels (including Darwin's pthread aliases);
            # redeclaring or calling the linker spelling would discard that ABI.
            resource_result = self._project_resource_position(declaration.name, signature.return_type, result=True)
            parameter_names = self._parameter_names(declaration.parameter_semantics)
            bound_parameter, bound_constant, variadic_parameters, variadic_arguments = self._project_variadic(
                declaration, parameter_names
            )
            owned_output = self._project_owned_output(declaration, parameter_names)
            copied_input = self._project_copied_input(declaration, parameter_names)
            copied_result = self._project_copied_result(declaration, parameter_names)
            borrowed_owner = self._borrowed_results.get(declaration.name)
            borrowed_owner_index = -1
            if borrowed_owner is not None:
                if not resource_result or self._resources[resource_result].ownership != "reference-counted":
                    raise NativeImportError("borrowed-results requires a reference-counted result")
                if declaration.returned_ownership not in ("unspecified", "cf_not_retained"):
                    raise NativeImportError("borrowed-results contradicts SDK retained ownership")
                for index, parameter_name in enumerate(parameter_names):
                    if parameter_name == borrowed_owner:
                        owner_resource = self._project_resource_position(
                            f"{declaration.name}.{parameter_names[index]}", signature.parameters[index], consume=False
                        )
                        if not owner_resource or self._resources[owner_resource].ownership != "reference-counted":
                            raise NativeImportError(
                                "borrowed-results owner must be a borrowed reference-counted parameter"
                            )
                        borrowed_owner_index = index
                if borrowed_owner_index < 0:
                    raise NativeImportError("borrowed-results names an unknown owner parameter")
                self._borrowed_results.pop(declaration.name)
            if (declaration.returned_ownership != "unspecified" and not resource_result) or any(
                parameter.cf_consumed or parameter.ns_consumed for parameter in declaration.parameter_semantics
            ):
                raise NativeImportError("annotated native ownership requires managed native lowering")
            if resource_result and borrowed_owner is None:
                if self._resources[resource_result].storage:
                    raise NativeImportError("inline resources require checked initializers, not owned pointer results")
                if self._resources[resource_result].ownership == "unique" and not self._resource_pointer_accepts(
                    self._resource_types[resource_result], signature.return_type
                ):
                    raise NativeImportError("unique resource result has incompatible pointer qualifiers")
                if declaration.returned_ownership not in ("unspecified", "cf_retained"):
                    raise NativeImportError(
                        "resource result contradicts owned ownership; borrowed results require an owner"
                    )
                if declaration.name not in self._owned_results and declaration.returned_ownership != "cf_retained":
                    raise NativeImportError("resource result requires owned-results or SDK retained ownership")
                self._owned_results.discard(declaration.name)
            parameters = []
            borrows = []
            resource_parameters = []
            callbacks = self._project_callbacks(declaration)
            if copied_input and (
                callbacks
                or owned_output
                or copied_result
                or resource_result
                or declaration.name in self._realtime
                or variadic_arguments
            ):
                raise NativeImportError(
                    "copied-inputs cannot combine callbacks, other result mappings or realtime calls"
                )
            if copied_result and (
                callbacks or owned_output or resource_result or declaration.name in self._realtime or variadic_arguments
            ):
                raise NativeImportError(
                    "copied-results does not support callbacks, other owned results, variadic, or realtime calls"
                )
            if variadic_arguments and (
                callbacks or owned_output or resource_result or declaration.name in self._realtime
            ):
                raise NativeImportError(
                    "variadic-calls does not support callbacks, owned outputs/results, or realtime calls"
                )
            if owned_output and (callbacks or declaration.name in self._realtime):
                raise NativeImportError("owned-outputs does not support callbacks or realtime calls")
            callback_parameters = {projection.parameter_index: projection for projection in callbacks}
            callback_contexts = {projection.context_index for projection in callbacks if projection.context_index >= 0}
            callback_contexts.update(
                position for projection in callbacks for position in getattr(projection, "registration_contexts", ())
            )
            transparent = []
            for index, (native, _) in enumerate(
                zip(signature.parameters, declaration.parameter_semantics, strict=True)
            ):
                name = parameter_names[index]
                key = f"{declaration.name}.{name}"
                if owned_output and owned_output.hides(index):
                    parameters.append(ast.Param(type=ast.TypeExpr(base="void", pointer_depth=1), name=name))
                    resource_parameters.append("")
                    borrows.append(False)
                    transparent.append(False)
                    continue
                resource_parameter = self._project_resource_position(key, native)
                if resource_parameter:
                    if self._resources[resource_parameter].ownership == "unique" and not self._resource_pointer_accepts(
                        native, self._resource_types[resource_parameter]
                    ):
                        raise NativeImportError("unique resource parameter has incompatible pointer qualifiers")
                    if key not in self._resource_borrows:
                        raise NativeImportError(f"resource parameter {key} requires borrowed-parameters")
                    self._resource_borrows.remove(key)
                resource_parameters.append(resource_parameter)
                member = self._transparent_union_member(native)
                transparent.append(member is not None)
                parameters.append(
                    ast.Param(
                        type=ast.TypeExpr(base=callback_parameters[index].interface)
                        if index in callback_parameters and not callback_parameters[index].field
                        else self._resource_call_type(native, resource_parameter)
                        if resource_parameter
                        else self._call_type(native if member is None else member, parameter=True),
                        name=name,
                    )
                )
                borrowed = key in self._borrows
                if borrowed:
                    projected = parameters[-1].type
                    # A declaration is a trusted lifetime promise, not permission
                    # to mutate managed storage or borrow pointer-containing graphs.
                    scalar = native
                    while isinstance(scalar, (NativeAlias, NativeQualifiedType)):
                        scalar = scalar.underlying
                    if isinstance(scalar, NativePointer):
                        scalar = scalar.pointee
                    while isinstance(scalar, (NativeAlias, NativeQualifiedType)):
                        scalar = scalar.underlying
                    if projected.pointer_depth != 1 or not projected.is_const or not isinstance(scalar, NativeBuiltin):
                        raise NativeImportError("read-only-borrows requires a const scalar pointer parameter")
                    self._borrows.remove(key)
                borrows.append(borrowed)
            if any(borrows[index] or resource_parameters[index] for index in callback_contexts):
                raise NativeImportError("callback context cannot also declare a borrow or resource mapping")
            if bound_parameter >= 0 and (borrows[bound_parameter] or resource_parameters[bound_parameter]):
                raise NativeImportError("variadic-calls selector cannot carry a resource or borrow mapping")
            if any(transparent) and (
                callbacks
                or owned_output
                or copied_input
                or copied_result
                or resource_result
                or any(borrows)
                or any(resource_parameters)
                or declaration.name in self._realtime
            ):
                raise NativeImportError(
                    "transparent-union parameters do not support callbacks, borrows, resources, "
                    "owned or copied results, or realtime calls"
                )
            parameters.extend(variadic_parameters)
            borrows.extend(False for _ in variadic_parameters)
            resource_parameters.extend("" for _ in variadic_parameters)
            transparent.extend(False for _ in variadic_parameters)
            visible = [
                index
                for index in range(len(parameters))
                if index != bound_parameter
                and index not in callback_contexts
                and not (owned_output and owned_output.hides(index))
            ]
            imported = ast.FunctionDecl(
                name=declaration.name,
                return_type=ast.TypeExpr(base="bool")
                if copied_input
                else ast.TypeExpr(base=owned_output.result_name)
                if owned_output
                else ast.TypeExpr(base="string" if copied_result.kind == "string" else "Bytes", is_nullable=True)
                if copied_result
                else self._resource_call_type(signature.return_type, resource_result),
                params=[parameters[index] for index in visible],
                body=None,
            )
            contract = NativeCallContract(
                tuple(
                    index in callback_parameters
                    or (
                        index < len(signature.parameters)
                        and not (copied_input and index == copied_input.input_index)
                        and self._call_nullability(signature.parameters[index]) == "nonnull"
                    )
                    for index in visible
                ),
                self._call_nullability(signature.return_type) == "nonnull",
                tuple(borrows[index] for index in visible),
                declaration.name in self._realtime,
                resource_parameters=tuple(resource_parameters[index] for index in visible),
                resource_result=resource_result,
                callbacks=callbacks,
                borrowed_result_owner=visible.index(borrowed_owner_index) if borrowed_owner_index >= 0 else -1,
                owned_output=owned_output,
                bound_parameter=bound_parameter,
                bound_constant=bound_constant,
                variadic_arguments=variadic_arguments,
                copied_result=copied_result,
                copied_input=copied_input,
                transparent_parameters=tuple(transparent[index] for index in visible),
            )
            if any(getattr(callback, "registration_contexts", ()) for callback in callbacks):
                # A stored C registration returns its managed registration; the
                # native status is consumed by the generated adapter.
                if borrowed_owner is not None or resource_result or len(callbacks) != 1:
                    raise NativeImportError("a stored C registration takes exactly one callback and no result mapping")
                token = ast.TypeExpr(
                    base="OwnedClosure",
                    generic_args=[
                        # CFunction<void, void*>, in the parser's exact callback spelling.
                        ast.TypeExpr(
                            base="__fn_ptr",
                            generic_args=[ast.TypeExpr(base="void"), ast.TypeExpr(base="void", pointer_depth=1)],
                        )
                    ],
                )
                imported.return_type = ast.TypeExpr(
                    base="CallbackContext", generic_args=[ast.TypeExpr(base=callbacks[0].interface), token]
                )
                scope_name = "scope"
                while any(parameter.name == scope_name for parameter in imported.params):
                    scope_name += "_"
                imported.params.append(ast.Param(type=ast.TypeExpr(base="CallbackScope"), name=scope_name))
                contract = replace(
                    contract,
                    nonnull_parameters=(*contract.nonnull_parameters, True),
                    read_only_borrows=(*contract.read_only_borrows, False),
                    resource_parameters=(*contract.resource_parameters, ""),
                )
            if any(callback.one_shot for callback in callbacks):
                if borrowed_owner is not None:
                    raise NativeImportError("borrowed-results does not support one-shot callback registration")
                if len(callbacks) != 1:
                    raise NativeImportError("one-shot currently requires exactly one callback")
                request_type = ast.TypeExpr(
                    base="CallbackRequest", generic_args=[ast.TypeExpr(base=callbacks[0].interface)]
                )
                imported.return_type = (
                    request_type
                    if imported.return_type.base == "void"
                    else ast.TypeExpr(base="CallbackResult", generic_args=[imported.return_type, request_type])
                )
                scope_name = "scope"
                while any(parameter.name == scope_name for parameter in imported.params):
                    scope_name += "_"
                imported.params.append(ast.Param(type=ast.TypeExpr(base="CallbackScope"), name=scope_name))
                contract = replace(
                    contract,
                    nonnull_parameters=(*contract.nonnull_parameters, True),
                    read_only_borrows=(*contract.read_only_borrows, False),
                    resource_parameters=(*contract.resource_parameters, ""),
                )
            if contract.realtime_safe and (resource_result or any(resource_parameters) or callbacks):
                raise NativeImportError("managed resource adapters are not realtime-safe")
            self._realtime.discard(declaration.name)
        elif isinstance(declaration, NativeGlobal):
            resource_global = ""
            if declaration.name in self._static_globals:
                resource_global = self._resource_name(declaration.value_type)
                if not resource_global or self._resources[resource_global].ownership != "reference-counted":
                    raise NativeImportError("static-globals requires reference-counted resource globals")
                if not declaration.read_only:
                    raise NativeImportError("static-globals requires read-only SDK storage")
                contract = NativeCallContract(
                    resource_result=resource_global,
                    nonnull_return=self._call_nullability(declaration.value_type) == "nonnull",
                )
                self._static_globals.remove(declaration.name)
            native = declaration.value_type
            while isinstance(native, (NativeAlias, NativeQualifiedType)):
                native = native.underlying
            object_global = self._origin.language == "objective-c" and isinstance(native, NativeObjectiveCObject)
            if declaration.name in self._main_thread_globals:
                if not object_global:
                    raise NativeImportError("main-thread-globals requires Objective-C object globals")
                contract = NativeCallContract(executor="main")
                self._main_thread_globals.remove(declaration.name)
            if object_global and not declaration.read_only and contract is None:
                raise NativeImportError("Mutable Objective-C object globals require managed storage lowering")
            projected = (
                self._resource_call_type(declaration.value_type)
                if resource_global
                else self._objective_c_type(declaration.value_type, read_only_slot=True)
                if object_global
                else self._objective_c_scalar(declaration.value_type)
                if self._origin.language == "objective-c"
                else self._type(declaration.value_type)
            )
            imported = ast.VarDeclStmt(
                type=replace(
                    projected,
                    is_extern=True,
                    is_const=projected.is_const
                    or (
                        declaration.read_only
                        and not object_global
                        and not resource_global
                        and not isinstance(native, NativePointer)
                    ),
                ),
                name=declaration.name,
                initializer=None,
            )
        elif isinstance(declaration, NativeConstant):
            native = declaration.value_type
            while isinstance(native, (NativeAlias, NativeQualifiedType, NativeEnumType)):
                native = native.underlying
            raw = declaration.decimal_value + (
                "U" if isinstance(native, NativeBuiltin) and native.signedness == "unsigned" else ""
            )
            imported = ast.VarDeclStmt(
                type=replace(
                    self._objective_c_scalar(declaration.value_type)
                    if self._origin.language == "objective-c"
                    else self._type(declaration.value_type),
                    is_const=True,
                ),
                name=declaration.name,
                initializer=ast.IntLiteral(value=int(declaration.decimal_value), raw=raw),
            )
        elif isinstance(declaration, NativePointerConstant):
            if self._origin.language != "c":
                raise NativeImportError("native pointer constants require C header visibility")
            # The included SDK owns the value expression. Keep its typed name;
            # the decimal address is semantic identity, never an initializer.
            imported = ast.VarDeclStmt(
                type=replace(self._type(declaration.value_type), is_extern=True),
                name=declaration.name,
                initializer=None,
            )
        elif isinstance(declaration, NativeStringConstant):
            # The C use names the macro, whose literal decays to `const char*`:
            # the same projection, and the same read-only protection, as an SDK
            # `const char* const` global.
            pointee = declaration.value_type.pointee if isinstance(declaration.value_type, NativePointer) else None
            if (
                not isinstance(pointee, NativeBuiltin)
                or pointee.name != "char"
                or not pointee.qualifiers.is_const
                or declaration.value_type.qualifiers.is_const
            ):
                raise NativeImportError("native string constant requires its literal's const char pointer")
            if self._origin.language == "objective-c":
                raise NativeImportError("Objective-C string constants require adapter lowering")
            imported = ast.VarDeclStmt(
                type=replace(self._type(declaration.value_type), is_extern=True),
                name=declaration.name,
                initializer=None,
            )
        elif isinstance(declaration, NativeTypedef):
            if declaration.name in self._resources:
                return
            self._type(
                NativeAlias(
                    name=declaration.name,
                    underlying=declaration.underlying,
                    qualifiers=NativeQualifiers(nullability="unannotated"),
                )
            )
            release = self._unmanaged_handles.get(declaration.name)
            if release:
                imported = self._declarations.get((str(self._origin), declaration.name))
                if not isinstance(imported, ast.TypedefDecl):
                    raise NativeImportError(
                        f"unmanaged-handles.{declaration.name} requires a selected record-pointer typedef that is not a resource"
                    )
                imported.source_file.unmanaged_release = release
            return
        elif isinstance(declaration, NativeRecordDeclaration):
            if declaration.name in self._resources:
                return
            self._type(declaration.record_type)
            return
        elif isinstance(declaration, NativeObjectiveCMethod):
            self._import_objective_c_method(declaration)
            return
        else:
            raise NativeImportError("selected native records require native-type lowering")
        self._add(
            declaration.name,
            imported,
            self._declaration_identity(declaration),
            read_only=isinstance(declaration, (NativeStringConstant, NativePointerConstant))
            or (isinstance(declaration, NativeGlobal) and (declaration.read_only or contract is not None)),
            call_contract=contract,
            value_only=isinstance(declaration, NativePointerConstant),
        )
        if isinstance(declaration, NativeFunction):
            self._import_resource_output(declaration, imported)

    def _import_instantiated_entry(self, declaration):
        """A C entry naming an SDK-instantiated adapter class, such as UIApplicationMain.

        The class-name parameter becomes the receiver interface. The call runs
        in the Objective-C adapter unit, where the generated class is named;
        other arguments are C scalars and pointers or borrowed Objective-C
        objects, and the result is a scalar or void.
        """
        signature = declaration.signature
        self._require_qualified_convention(signature)
        if (
            signature.variadic
            or declaration.returned_ownership != "unspecified"
            or any(parameter.cf_consumed or parameter.ns_consumed for parameter in declaration.parameter_semantics)
        ):
            raise NativeImportError("instantiated entry functions require a non-variadic, non-consuming signature")
        callbacks = self._project_callbacks(declaration)
        if len(callbacks) != 1 or not isinstance(callbacks[0], NativeInstantiatedProjection):
            raise NativeImportError("an instantiated entry function takes exactly one instantiated adapter")
        callback = callbacks[0]
        names = self._parameter_names(declaration.parameter_semantics)
        parameters = []
        nonnull = []
        for index, native in enumerate(signature.parameters):
            if index == callback.parameter_index:
                projected = ast.TypeExpr(base=callback.interface)
                nonnull.append(True)
            else:
                projected = (
                    self._objective_c_type(native, parameter=True)
                    if isinstance(self._unqualified_native(native), NativeObjectiveCObject)
                    else self._call_type(native, parameter=True)
                )
                nonnull.append(self._call_nullability(native) == "nonnull")
            parameters.append(ast.Param(type=projected, name=names[index]))
        if isinstance(self._unqualified_native(signature.return_type), (NativeObjectiveCObject, NativePointer)):
            raise NativeImportError("instantiated entry functions require a scalar or void result")
        imported = ast.FunctionDecl(
            name=declaration.name,
            return_type=self._call_type(signature.return_type),
            params=parameters,
            body=None,
        )
        contract = NativeCallContract(
            tuple(nonnull),
            False,
            tuple(False for _ in parameters),
            resource_parameters=tuple("" for _ in parameters),
            callbacks=callbacks,
        )
        self._add(declaration.name, imported, self._declaration_identity(declaration), call_contract=contract)

    def _objective_c_scalar(self, native):
        """Project scalar ABI values without leaking Objective-C SDK typedefs into C."""
        const = False
        while isinstance(native, (NativeAlias, NativeQualifiedType, NativeEnumType)):
            if native.qualifiers.is_volatile or native.qualifiers.is_restrict:
                raise NativeImportError("Objective-C scalar qualifiers require native-type lowering")
            const |= native.qualifiers.is_const
            native = native.underlying
        if not isinstance(native, NativeBuiltin):
            raise NativeImportError("Objective-C objects, pointers and aggregates require managed native lowering")
        if native.name in ("bool", "_Bool"):
            return self._qualify(ast.TypeExpr(base="bool", is_const=const), native)
        projected = self._type(native)
        return replace(projected, is_const=const or projected.is_const)

    def _objective_c_class(self, name):
        key = (str(self._origin), name)
        if key not in self._declarations:
            self._add(name, ast.ClassDecl(name=name, is_abstract=True), ("objective-c-class", name))
        owner = self._declarations[key]
        if (
            not isinstance(owner, ast.ClassDecl)
            or owner.source_file.language != "objective-c"
            or owner.source_file.objective_c_protocol
        ):
            raise NativeImportError(f"conflicting native declaration {name!r}")
        return owner

    def _objective_c_protocol(self, name):
        """The handle of an Objective-C protocol P: a managed object that conforms to P.

        Its methods are the protocol's selected instance requirements. It
        converts to id unchecked, and `(P?)value` asks conformsToProtocol:
        (M3, native-interop-ownership.md section 2.2). The generated unit
        spells it id<P>.
        """
        key = (str(self._origin), name)
        if key not in self._declarations:
            self._add(
                name,
                ast.ClassDecl(name=name, is_abstract=True),
                ("objective-c-protocol", name),
                objective_c_protocol=True,
            )
        owner = self._declarations[key]
        if (
            not isinstance(owner, ast.ClassDecl)
            or owner.source_file.language != "objective-c"
            or not owner.source_file.objective_c_protocol
        ):
            raise NativeImportError(f"conflicting native declaration {name!r}")
        return owner

    def _objective_c_value(self, native):
        original = native
        constant = False
        while isinstance(native, (NativeAlias, NativeQualifiedType)):
            if native.qualifiers.is_volatile or native.qualifiers.is_restrict:
                raise NativeImportError("Objective-C value qualifiers require native-type lowering")
            constant |= native.qualifiers.is_const
            native = native.underlying
        if not isinstance(native, NativeRecordType):
            return self._objective_c_scalar(original)
        if not native.complete or native.opaque or not self._layouts[native.identity].fields:
            raise NativeImportError("Objective-C record values require complete nonempty fields")
        projected = self._qualify(self._record(native), native)
        return replace(projected, is_const=constant or projected.is_const)

    def _objective_c_type(
        self, native, *, parameter=False, related_owner="", read_only_slot=False, cancellation_token=False
    ):
        original = native
        nullability = "unannotated"
        qualified = False
        while True:
            qualified |= (
                (native.qualifiers.is_const and not read_only_slot)
                or native.qualifiers.is_volatile
                or native.qualifiers.is_restrict
            )
            annotation = native.qualifiers.nullability
            if annotation != "unannotated":
                if nullability not in ("unannotated", annotation):
                    raise NativeImportError("conflicting Objective-C nullability")
                nullability = annotation
            if not isinstance(native, (NativeAlias, NativeQualifiedType)):
                break
            native = native.underlying
        if (
            isinstance(native, NativePointer)
            and isinstance(native.pointee, NativeBuiltin)
            and native.pointee.name == "SEL"
        ):
            if (
                qualified
                or native.pointee.qualifiers != NativeQualifiers(nullability="unannotated")
                or nullability not in ("unannotated", "nullable", "nonnull")
            ):
                raise NativeImportError("unsupported Objective-C selector qualifiers")
            # Clang models ObjC SEL as a builtin pointee. The SDK's C binding
            # owns its opaque pointer typedef; never substitute id or void*.
            self._requires_selector = True
            nullable = nullability != "nonnull"
            return ast.TypeExpr(base="SEL", is_nullable=nullable, pointer_depth=int(nullable))
        if parameter and isinstance(native, NativePointer):
            if qualified or nullability not in ("unannotated", "nullable", "nonnull"):
                raise NativeImportError("unsupported Objective-C pointer qualifiers")
            projected = self._objective_c_scalar(native.pointee)
            return replace(projected, pointer_depth=1, is_nullable=nullability != "nonnull")
        if not isinstance(native, NativeObjectiveCObject):
            return self._objective_c_value(original)
        name = related_owner or native.name
        opaque_token = cancellation_token and name in {"", "id"}
        # Lightweight generics are erased to their bound: NSArray<NSString *> *
        # is NSArray, whose elements are its type parameter's bound (id), as
        # the reader reports them. Only object type arguments exist.
        if any(
            not isinstance(self._unqualified_native(value), NativeObjectiveCObject) for value in native.type_arguments
        ):
            raise NativeImportError("Objective-C protocol/generic/dynamic objects require managed native lowering")
        if native.class_object or (native.protocols and not opaque_token) or name == "Class":
            raise NativeImportError("Objective-C protocol/generic/dynamic objects require managed native lowering")
        # Unqualified id is a managed object with no statically callable methods,
        # not a void pointer and not an assertion that it inherits NSObject.
        if not name:
            name = "id"
        if nullability not in ("unannotated", "nullable", "nonnull") or qualified:
            raise NativeImportError("unsupported Objective-C object qualifiers")
        if not related_owner and name in self._interfaces and self._interfaces[name].identity != native.identity:
            raise NativeImportError(f"conflicting Objective-C object identity {name!r}")
        self._objective_c_class(name)
        nullable = nullability != "nonnull"
        return ast.TypeExpr(base=name, is_nullable=nullable, pointer_depth=int(nullable))

    def _import_objective_c_method(self, declaration):
        initializer = (
            declaration.method_family == "init" and not declaration.class_method and declaration.related_result
        )
        # A method of a protocol that names no class (the reader resolves a
        # class first) belongs to the protocol's handle, P: a managed object
        # that a checked (P?)value cast proved to conform (M3).
        protocol_handle = declaration.protocol_owner and declaration.receiver not in self._interfaces
        if protocol_handle and (declaration.class_method or declaration.method_family == "init"):
            raise NativeImportError(
                f"Objective-C protocol handles take instance methods outside the init family: {declaration.name}"
            )
        if declaration.optional:
            raise NativeImportError(f"Optional Objective-C calls require an availability check: {declaration.name}")
        if (
            declaration.signature.variadic
            or (declaration.consumes_self and not initializer)
            or declaration.returns_inner_pointer
            or any(parameter.cf_consumed or parameter.ns_consumed for parameter in declaration.parameter_semantics)
        ):
            raise NativeImportError("Objective-C instance/ownership calls require managed native lowering")
        subclass = self._callbacks.pop(f"{declaration.name}.self", None)
        if subclass is not None:
            self._import_objective_c_subclass(declaration, subclass, initializer)
            return
        errors = self._objective_c_error_outputs(declaration)
        callbacks = self._project_callbacks(declaration)
        if initializer and callbacks:
            raise NativeImportError("Objective-C initializer callbacks require an explicit publication contract")
        if errors and callbacks:
            raise NativeImportError(f"error-outputs require a method without callback parameters: {declaration.name}")
        if protocol_handle and callbacks:
            raise NativeImportError(f"Objective-C protocol handle methods take no callbacks: {declaration.name}")
        stored = [callback for callback in callbacks if callback.unregister is not None]
        opaque_token = bool(
            stored
            and stored[0].unregister.signature.parameters
            and self._unqualified_native(stored[0].unregister.signature.parameters[0]).name in {"", "id"}
        )
        contract = NativeCallContract(callbacks=callbacks, objective_c_method=declaration, error_outputs=errors)
        projected = {callback.parameter_index: callback for callback in callbacks}
        # The compiler supplies a control action's selector itself, and the
        # adapter its own NSError** output.
        hidden = {
            callback.action_index for callback in callbacks if isinstance(callback, NativeControlActionProjection)
        } | set(errors)
        name = declaration.selector.split(":", 1)[0]
        method = ast.MethodDecl(
            access="class" if declaration.class_method or initializer else "public",
            name=name,
            # A protocol's instancetype is any conforming class: its result stays id.
            return_type=self._objective_c_type(
                declaration.signature.return_type,
                related_owner=declaration.receiver if declaration.related_result and not protocol_handle else "",
                cancellation_token=opaque_token,
            ),
            params=[
                ast.Param(
                    type=ast.TypeExpr(
                        base=projected[index].parameter_interface
                        if isinstance(projected[index], NativeInstantiatedProjection)
                        else projected[index].interface
                    )
                    if index in projected
                    else self._objective_c_type(native, parameter=True),
                    name=f"argument{index}",
                )
                for index, native in enumerate(declaration.signature.parameters)
                if index not in hidden
            ],
        )
        if stored:
            if len(callbacks) != 1:
                raise NativeImportError("stored callback factory currently requires exactly one callback")
            token = (
                ast.TypeExpr(base="id")
                if isinstance(
                    stored[0], (NativeDelegateProjection, NativeActionProjection, NativeControlActionProjection)
                )
                else replace(method.return_type, is_nullable=False, pointer_depth=0)
            )
            if stored[0].unregister.signature.parameters and not stored[0].unregister.class_method:
                self._objective_c_class(declaration.receiver)
                token = ast.TypeExpr(
                    base="CallbackToken", generic_args=[ast.TypeExpr(base=declaration.receiver), token]
                )
            method.return_type = ast.TypeExpr(
                base="CallbackContext", generic_args=[ast.TypeExpr(base=stored[0].interface), token]
            )
            method.params.append(ast.Param(type=ast.TypeExpr(base="CallbackScope"), name="scope"))
        elif any(callback.one_shot for callback in callbacks):
            if len(callbacks) != 1:
                raise NativeImportError("one-shot currently requires exactly one callback")
            method.return_type = ast.TypeExpr(
                base="CallbackRequest", generic_args=[ast.TypeExpr(base=callbacks[0].interface)]
            )
            method.params.append(ast.Param(type=ast.TypeExpr(base="CallbackScope"), name="scope"))
        owner = (
            self._objective_c_protocol(declaration.receiver)
            if protocol_handle
            else self._objective_c_class(declaration.receiver)
        )
        previous = owner.source_file.methods.get(name)
        if previous is not None:
            if previous != contract:
                raise NativeImportError(f"ambiguous Objective-C method projection {declaration.receiver}.{name}")
            return
        owner.source_file.methods[name] = contract
        owner.members.append(method)

    def _objective_c_error_outputs(self, declaration):
        """The native positions of the NSError** parameters error-outputs maps (F1).

        The adapter supplies each such output itself, so the BTRC method omits
        it; an NSError** parameter that error-outputs does not map has no BTRC
        projection.
        """
        names = [parameter.name for parameter in declaration.parameter_semantics]
        prefix = declaration.name + "."
        for key in sorted(self._error_outputs):
            if key.startswith(prefix) and key.removeprefix(prefix) not in names:
                raise NativeImportError(f"error-outputs names an unknown Objective-C method parameter: {key}")
        positions = []
        for position, (name, native) in enumerate(zip(names, declaration.signature.parameters, strict=True)):
            key = prefix + name
            mapped = key in self._error_outputs
            self._error_outputs.discard(key)
            shape = self._error_output_shape(native)
            if mapped and shape != "output":
                raise NativeImportError(f"error-outputs require an NSError** parameter of an Objective-C method: {key}")
            if shape and not mapped:
                raise NativeImportError(f"NSError** parameters require error-outputs: {declaration.name}")
            if mapped:
                positions.append(position)
        if len(positions) > 1:
            raise NativeImportError(f"error-outputs take one NSError** parameter per method: {declaration.name}")
        return tuple(positions)

    def _error_output_shape(self, native):
        """ "output" for an unqualified NSError**, "other" for another NSError** form, else ""."""
        qualified = False
        while isinstance(native, (NativeAlias, NativeQualifiedType)):
            qualified |= native.qualifiers.is_const or native.qualifiers.is_volatile or native.qualifiers.is_restrict
            native = native.underlying
        if not isinstance(native, NativePointer):
            return ""
        qualified |= native.qualifiers.is_const or native.qualifiers.is_volatile or native.qualifiers.is_restrict
        error = native.pointee
        nullability = "unannotated"
        while isinstance(error, (NativeAlias, NativeQualifiedType)):
            qualified |= error.qualifiers.is_const or error.qualifiers.is_volatile or error.qualifiers.is_restrict
            if error.qualifiers.nullability != "unannotated":
                nullability = error.qualifiers.nullability
            error = error.underlying
        if not isinstance(error, NativeObjectiveCObject) or error.name != "NSError":
            return ""
        if error.qualifiers.nullability != "unannotated":
            nullability = error.qualifiers.nullability
        if (
            qualified
            or error.class_object
            or error.protocols
            or error.type_arguments
            or nullability not in {"unannotated", "nullable"}
            or native.qualifiers.nullability not in {"unannotated", "nullable"}
        ):
            return "other"
        return "output"

    def _import_objective_c_subclass(self, declaration, binding, initializer):
        """A generated subclass of an SDK class, created by BTRC through the superclass's designated initializer.

        The key maps the initializer's implicit self (`-[UIView
        initWithFrame:].self`). Instance overrides and protocol methods join
        the receiver interface; class overrides, which must return Class, join
        I<Interface>Factory beside create() and return the runtime name of an
        Objective-C class. The initializer becomes a class method that takes
        the factory first and returns the new instance (native-interop-ownership.md
        section 2.2).
        """
        if (
            not isinstance(declaration, NativeObjectiveCMethod)
            or not initializer
            or declaration.protocol_owner
            or not declaration.designated_initializer
        ):
            raise NativeImportError(
                f"subclass adapters require a designated initializer of their superclass: {declaration.name}"
            )
        superclass = binding.superclass
        if declaration.receiver != superclass:
            raise NativeImportError(f"subclass adapter superclass must be the initializer's class: {declaration.name}")
        instance_overrides, class_overrides = self._superclass_overrides(binding)
        if any(key.startswith(declaration.name + ".") for key in self._callbacks) or any(
            key.startswith(declaration.name + ".") for key in self._error_outputs
        ):
            raise NativeImportError(f"subclass adapter initializers take no other mapping: {declaration.name}")
        protocol = ""
        if binding.methods:
            first = self._callback_exports.get(binding.methods[0])
            protocol = first.receiver if isinstance(first, NativeObjectiveCMethod) and first.protocol_owner else ""
        if binding.super_admission:
            methods = self._super_admission_methods(binding, instance_overrides, class_overrides)
            terminal, factory, class_methods = -1, "", ()
        else:
            methods = self._protocol_methods(binding, 0, protocol, object_results=True, overrides=instance_overrides)
            terminal = self._instantiated_terminal(binding, methods)
            factory, class_methods = self._instantiated_factory(binding, class_overrides)
        projection = NativeInstantiatedProjection(
            binding.interface,
            0,
            protocol,
            binding.scope,
            methods,
            terminal_index=terminal,
            factory=factory,
            superclass=superclass,
            initializer=declaration,
            initializer_parameters=tuple(
                self._block_type_spelling(parameter) for parameter in declaration.signature.parameters
            ),
            class_methods=class_methods,
            scoped_super=bool(binding.super_admission),
        )
        name = declaration.selector.split(":", 1)[0]
        method = ast.MethodDecl(
            access="class",
            name=name,
            return_type=self._objective_c_type(declaration.signature.return_type, related_owner=declaration.receiver),
            params=[
                *(
                    [
                        ast.Param(type=ast.TypeExpr(base=binding.interface), name="receiver"),
                        ast.Param(type=ast.TypeExpr(base="CallbackScope"), name="scope"),
                    ]
                    if binding.super_admission
                    else [ast.Param(type=ast.TypeExpr(base=factory), name="factory")]
                ),
                *[
                    ast.Param(type=self._objective_c_type(native, parameter=True), name=f"argument{index}")
                    for index, native in enumerate(declaration.signature.parameters)
                ],
            ],
        )
        contract = NativeCallContract(callbacks=(projection,), objective_c_method=declaration)
        owner = self._objective_c_class(declaration.receiver)
        if name in owner.source_file.methods:
            raise NativeImportError(f"ambiguous Objective-C method projection {declaration.receiver}.{name}")
        owner.source_file.methods[name] = contract
        owner.members.append(method)

    def _super_admission_methods(self, binding, methods, class_methods):
        """Checked before/after hooks for one scoped native superclass extent."""
        if class_methods:
            raise NativeImportError("super-admission requires instance overrides")
        hooks = {
            symbol: (before, after, refused, arguments)
            for symbol, before, after, refused, arguments in binding.super_admission
        }
        signatures, projections, identities = [], [], []
        for method in methods:
            if method.selector == "btrcUnregister" or method.selector.startswith("btrcConfigure:"):
                raise NativeImportError(
                    f"super-admission override collides with a generated private selector: {method.name}"
                )
            native_result = method.signature.return_type
            sdk_bool = False
            while isinstance(native_result, (NativeAlias, NativeQualifiedType)):
                sdk_bool |= isinstance(native_result, NativeAlias) and native_result.name == "BOOL"
                native_result = native_result.underlying
            result = self._objective_c_scalar(method.signature.return_type)
            if sdk_bool and isinstance(native_result, NativeBuiltin) and native_result.name == "signed char":
                result = replace(result, base="bool")
            if method.requires_super or result.base not in {"void", "bool"} or result.pointer_depth:
                raise NativeImportError(f"super-admission requires void or BOOL without requires-super: {method.name}")
            before, after, refused, arguments = hooks[method.name]
            before_arguments = arguments == "all"
            if refused is not None and not sdk_bool:
                raise NativeImportError(f"super-admission refused-result requires BOOL: {method.name}")
            refused_result = refused is True
            for name in (before, after):
                if (
                    name in self._grammar.load().keywords
                    or name.startswith("__")
                    or (len(name) > 1 and name[0] == "_" and "A" <= name[1] <= "Z")
                ):
                    raise NativeImportError(f"super-admission requires a nonreserved BTRC identifier: {name}")
            parameters = tuple(self._objective_c_type(value, parameter=True) for value in method.signature.parameters)
            signatures.extend(
                [
                    ast.MethodSig(
                        name=before,
                        return_type=ast.TypeExpr(base="bool"),
                        params=[
                            ast.Param(type=value, name=f"argument{index}")
                            for index, value in enumerate(parameters)
                            if before_arguments
                        ],
                    ),
                    ast.MethodSig(
                        name=after,
                        return_type=ast.TypeExpr(base="void"),
                        params=[
                            ast.Param(type=ast.TypeExpr(base="bool"), name="invokedSuper"),
                            ast.Param(type=ast.TypeExpr(base="bool"), name="nativeFailed"),
                        ],
                    ),
                ]
            )
            projections.append(
                NativeCallbackProjection(
                    binding.interface,
                    0,
                    -1,
                    len(parameters),
                    (*parameters, ast.TypeExpr(base="void", pointer_depth=1)),
                    result,
                    tuple(self._block_type_spelling(value) for value in method.signature.parameters),
                    self._block_type_spelling(method.signature.return_type),
                    method_name=before,
                    native_method=method,
                    super_after=after,
                    super_refused_result=refused_result,
                    super_before_arguments=before_arguments,
                )
            )
            identities.append(
                (method.name, before, after, refused_result, before_arguments, self._type_identity(method.signature))
            )
        self._add(
            binding.interface,
            ast.InterfaceDecl(name=binding.interface, methods=signatures),
            ("super-admission-interface", tuple(identities)),
        )
        return tuple(projections)

    def _superclass_overrides(self, binding):
        """The checked instance and class overrides of an adapter that extends `binding.superclass`.

        The superclass needs a complete interface. Each override is a
        method selected on the superclass (including inherited methods and
        adopted protocol requirements) outside the init, alloc, new, copy and
        dealloc families, non-variadic and non-consuming. A class override
        returns Class and takes no parameters; an override the SDK marks
        NS_REQUIRES_SUPER returns void.
        """
        superclass = binding.superclass
        interface = self._interfaces.get(superclass)
        if interface is None or not interface.complete:
            raise NativeImportError(f"subclass adapters require a complete superclass interface: {superclass}")
        instance_overrides = []
        class_overrides = []
        for symbol in binding.overrides:
            method = self._callback_exports.get(symbol)
            # Clang resolves the selected class receiver through its superclass,
            # categories and adopted protocols; the declaration keeps its owner.
            if not isinstance(method, NativeObjectiveCMethod) or method.receiver != superclass:
                raise NativeImportError(f"overrides require a method of the superclass {superclass}: {symbol}")
            if method.method_family != "none":
                raise NativeImportError(
                    f"overrides cannot name an initializer, allocator, copy or dealloc method: {symbol}"
                )
            if (
                method.signature.variadic
                or method.consumes_self
                or method.returns_inner_pointer
                or method.returned_ownership != "unspecified"
                or any(parameter.cf_consumed or parameter.ns_consumed for parameter in method.parameter_semantics)
            ):
                raise NativeImportError(f"overrides require a non-consuming, non-variadic method: {symbol}")
            result = self._unqualified_native(method.signature.return_type)
            if method.class_method:
                if (
                    method.signature.parameters
                    or not isinstance(result, NativeObjectiveCObject)
                    or not result.class_object
                    or result.protocols
                ):
                    raise NativeImportError(
                        f"class-method overrides require a Class result and no parameters: {symbol}"
                    )
                class_overrides.append(method)
            elif not (isinstance(result, NativeBuiltin) and result.name == "void") and method.requires_super:
                raise NativeImportError(f"overrides that require super must return void: {symbol}")
            else:
                instance_overrides.append(method)
            if method.class_method and method.requires_super:
                raise NativeImportError(f"overrides that require super must return void: {symbol}")
        return instance_overrides, class_overrides

    def _instantiated_factory(self, binding, class_overrides):
        """I<Interface>Factory: create() and one class-name method per class override.

        A class override returns the runtime name of the Objective-C class it
        answers; the factory is the class's receiver.
        """
        factory = binding.interface + "Factory"
        names = {"create"}
        signatures = [ast.MethodSig(name="create", return_type=ast.TypeExpr(base=binding.interface), params=[])]
        identities = []
        class_methods = []
        for method in class_overrides:
            name = self._callback_method_name(binding, method)
            if name in names:
                raise NativeImportError(f"ambiguous delegate method projection: {name}")
            names.add(name)
            text = ast.TypeExpr(base="string")
            signatures.append(ast.MethodSig(name=name, return_type=text, params=[]))
            identities.append((method.name, name))
            class_methods.append(
                NativeCallbackProjection(
                    factory,
                    0,
                    -1,
                    0,
                    (ast.TypeExpr(base="void", pointer_depth=1),),
                    text,
                    (),
                    "Class",
                    method_name=name,
                    native_method=method,
                )
            )
        self._add(
            factory,
            ast.InterfaceDecl(name=factory, methods=signatures),
            ("instantiated-factory", binding.interface, tuple(identities)),
        )
        return factory, tuple(class_methods)

    def _instantiated_terminal(self, binding, methods):
        """The position of `binding.terminal` among the projected instance methods, or -1 without one."""
        if not binding.terminal:
            return -1
        terminal_method = self._callback_exports.get(binding.terminal)
        terminal = next(
            (position for position, method in enumerate(methods) if method.native_method == terminal_method), -1
        )
        if terminal < 0:
            raise NativeImportError(f"terminal must name an instance method: {binding.terminal}")
        return terminal

    def _declaration_identity(self, declaration):
        if isinstance(declaration, NativeFunction):
            return (
                type(declaration),
                declaration.link_name,
                self._type_identity(declaration.signature),
                declaration.returned_ownership,
                tuple(
                    (parameter.cf_consumed, parameter.ns_consumed, parameter.no_escape)
                    for parameter in declaration.parameter_semantics
                ),
            )
        if isinstance(declaration, NativeGlobal):
            return type(declaration), self._type_identity(declaration.value_type), declaration.read_only
        if isinstance(declaration, NativePointerConstant):
            return (
                type(declaration),
                self._type_identity(declaration.value_type),
                declaration.pointer_bits,
                declaration.decimal_value,
            )
        if isinstance(declaration, NativeStringConstant):
            return type(declaration), self._type_identity(declaration.value_type), declaration.string_value
        return type(declaration), self._type_identity(declaration.value_type), declaration.decimal_value

    def _call_nullability(self, native):
        nullability = "unannotated"
        while True:
            annotation = native.qualifiers.nullability
            if annotation != "unannotated":
                if annotation not in {"nullable", "nonnull"} or nullability not in {"unannotated", annotation}:
                    raise NativeImportError("conflicting/unsupported native nullability requires native-type lowering")
                nullability = annotation
            if not isinstance(native, (NativeAlias, NativeQualifiedType)):
                break
            native = native.underlying
        if nullability != "unannotated" and not isinstance(native, (NativePointer, NativeObjectiveCObject)):
            raise NativeImportError("native nullability on non-pointer requires native-type lowering")
        return nullability

    def _without_call_nullability(self, native, *, parameter=False):
        # Top-level parameter restrict qualifies the callee's local pointer,
        # not the compatible function type. Keep the original SDK declaration
        # at the call site; do not erase nested/pointee qualifiers or apply this
        # rule to returns, globals, or typedef declarations.
        if (
            parameter
            and native.qualifiers.is_restrict
            and not isinstance(native, (NativeAlias, NativeQualifiedType, NativePointer))
        ):
            raise NativeImportError("native restrict parameter must be a pointer")
        qualifiers = replace(
            native.qualifiers,
            nullability="unannotated",
            is_restrict=False if parameter else native.qualifiers.is_restrict,
        )
        if isinstance(native, (NativeAlias, NativeQualifiedType)):
            return replace(
                native,
                qualifiers=qualifiers,
                underlying=self._without_call_nullability(native.underlying, parameter=parameter),
            )
        if isinstance(native, NativePointer):
            return replace(native, qualifiers=qualifiers, pointee=self._without_nested_nullable(native.pointee))
        if isinstance(native, NativeFunctionType):
            return replace(
                native,
                qualifiers=qualifiers,
                return_type=self._without_nested_nullable(native.return_type),
                parameters=[self._without_nested_nullable(item, parameter=True) for item in native.parameters],
            )
        return replace(native, qualifiers=qualifiers)

    def _without_nested_nullable(self, native, *, parameter=False):
        # BTRC raw pointers already permit null. A nested nullable output slot
        # or callback value therefore has exactly that value domain, with no
        # extra indirection and no non-null assumption. Keep the original SDK
        # declaration at the C boundary. Nested non-null is different: it needs
        # directional output/callback validation and must not be projected away.
        if self._call_nullability(native) == "nonnull":
            raise NativeImportError("nested native non-null contracts require native-type lowering")
        return self._without_call_nullability(native, parameter=parameter)

    def _call_type(self, native, *, parameter=False):
        nullability = self._call_nullability(native)
        projected = self._type(self._without_call_nullability(native, parameter=parameter))
        if nullability == "nullable":
            if projected.is_nullable:
                raise NativeImportError("nested native nullability requires native-type lowering")
            projected = replace(
                projected,
                is_nullable=True,
                pointer_depth=projected.pointer_depth
                if projected.base == "__fn_ptr"
                else max(1, projected.pointer_depth),
            )
        return projected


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
