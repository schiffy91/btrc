# Windows OS-services providers

Status: CX-P2-01 revision 6, approval pending. Revision 5 addressed the six
round-4 findings on PR #52. Revision 6 (Claude, 2026-10-18, on `73b19683`)
resolves the four round-5 blocking findings: A (Ctrl-C during
`promptPassword`, in Terminal), B (the `CX-P2-08` corpus split, in the Daemon
corpus section and its REQUEST), C (the metadata reference, now in its own
Daemon-start runtime object) and D (build paths for the deterministic Daemon
cases). It also takes the round-5 non-blocking notes. The earlier
implementation audit used `45416fd0` (batch 36). Apart from the Process launch
seam that `CL-P2-02`/`CX-P2-06` implement on branch `claude/win-process`, the
seams below are proposals, not implemented or qualified native behavior.
CL-P2-01 must review this design and record approval in PLAN.md before it becomes
an implementation contract. This document does not claim Windows runtime parity.

This specifies the Windows exits of [platform parity P3 and W1](platform-parity.md)
and Windows adaptation rows 1, 1b, 2, 4, 5 and 7 in
[platform adaptations](platform-adaptations.md). Provider selection and SDK
ownership follow [the target contract §§2 and 5](platform-target-contract.md).
It also identifies the seams needed by the later Windows native UI providers.

## Defaults and boundaries

These are the **platform-adaptations** Q4–Q6 assumptions, not the similarly named
workstream scheduling questions. All three await owner sign-off; design proceeds
with these defaults so an unanswered question does not block the foundation.

| Question | Default used here | Consequence if changed |
| --- | --- | --- |
| Q4 | MSIX release packaging; unpackaged developer tools remain supported | Environment-root policy, package identity and background-process restrictions need separate packaged tests. A different package model changes those tests and autostart integration. |
| Q5 | Named pipes for LocalApplicationChannel | No AF_UNIX credentials emulation. Choosing another transport requires a new authenticated peer-identity contract. |
| Q6 | `LockFileEx` behind `AdvisoryFileLock` | The Windows lock is mandatory for conflicting byte-range I/O. Documentation and callers must accept this stronger behavior. |

Windows 11 is the product floor fixed by PLAN decision D21. The SDK declarations
use the pinned MinGW `_WIN32_WINNT` default; do not add a differently spelled
redefinition under `-Werror`. That SDK declaration floor does not qualify Windows
10 as a supported product target. Both `x86_64-windows-gnu` and
`aarch64-windows-gnu` are required.
Windows MSVC is a separate target qualification; a successful GNU reader probe
does not qualify MSVC or native execution. No compiler, runtime, library, manifest,
inventory, availability catalog or PLAN file is changed by this design packet.

## Provider ownership and imports

Keep public facades and portable policy in their existing packages. Select narrow private host
seams at btrc time, preserving existing public facades and Unix bodies; remove Windows refusals only when the entire
operation has a tested Windows provider. Each row below proposes files to be
implemented by the appropriate later packet, not files created here.

| Portable owner and seam | Proposed Windows implementation | Manifest owner |
| --- | --- | --- |
| `FileSystem/FileSystem.btrc`: path conversion and basic file operations | `FileSystem/Windows/FileSystemProvider.btrc` | `FileSystem/btrc.toml` |
| `FileSystem/FileSystemHandles.btrc`: exact file/directory handles, identity, snapshots, private directories and locks | `FileSystem/Windows/FileSystemHandlesProvider.btrc` | `FileSystem/btrc.toml` |
| `FileSystem/FileTree.btrc`: bounded traversal/deletion through the handle seam | Reuses `FileSystemHandlesProvider`; traversal policy stays portable | `FileSystem/btrc.toml` |
| `FileSystem/ApplicationDirectories.btrc`: target path policy and application roots | `FileSystem/Windows/ApplicationDirectoriesProvider.btrc` | `FileSystem/btrc.toml` |
| Root `IO.btrc`: snapshot of an already-open stream | `Windows/IOFileSnapshotProvider.btrc` | Root `btrc.toml` |
| Root `Process.btrc`: process launch, capture and process status | `Windows/ProcessHostProvider.btrc` | Root `btrc.toml` |
| `Terminal/Terminal.btrc`, `TerminalPasswordInput.btrc`: console I/O and password session | `Terminal/Windows/TerminalProvider.btrc`, `TerminalPasswordInputProvider.btrc` | `Terminal/btrc.toml` |
| `Daemon/Daemon.btrc`, `DaemonControl.btrc`, `DaemonControlFiles.btrc`, `DaemonControlProtocol.btrc`: specification, lifecycle, records and supervisor launch | `Daemon/Windows/DaemonProvider.btrc`; sibling `Windows/DaemonSupervisorMain.btrc` entry owned by CX-P2-08 after the build/bundle prerequisite below | `Daemon/btrc.toml` |
| LocalApplicationChannel server/client and `LocalPeerCredentials.btrc`: bounded transport and authenticated identity | `LocalApplicationChannel/Windows/LocalChannelProvider.btrc`, `LocalPeerCredentialsProvider.btrc` | `LocalApplicationChannel/btrc.toml` |
| `BackgroundJobs/BackgroundJobExecutor.btrc`, `NativeWorker.btrc`: locks, conditions and joinable workers | `BackgroundJobs/Windows/BackgroundJobExecutorProvider.btrc`, `NativeWorkerProvider.btrc` | `BackgroundJobs/btrc.toml` |
| `BackgroundJobs/ProcessThreads.btrc`: current-process thread count | `BackgroundJobs/Windows/ProcessThreadsProvider.btrc` | `BackgroundJobs/btrc.toml` |
| `BackgroundJobs/HostWorkerPools.btrc`: compiler process pool | Keep explicit inline-only provider until CL-P2-12 supplies a serialized worker bootstrap | `BackgroundJobs/btrc.toml` |

### Compiler-import impact: reader-free runtime route

Choose route (a): FileSystem, FileSystemHandles, ApplicationDirectories, root
IO/Process and BackgroundJobs ProcessThreads/HostWorkerPools are in btrcc's
closure. **None of their selected providers carries native.bindings.** WindowsMain
has no SDK reader; adding one transitively would break its native bootstrap and
the reader's own launch. These paths call pre-authored `_WIN32` runtime-origin
helpers owned by an explicitly extended CL-P2-02 in `src/runtime/windows-win32/windows_os.c`,
compiled separately as specified below, with SDK-free declarations in `btrc_rt.h`.
That request covers stream snapshots, NT relative opens, enumeration, rename,
disposition, locks, wide environment roots, token SID and process/thread observation.
SDK types stay inside runtime C; public btrc boundaries expose checked primitive
values and opaque owners. Raw SDK names are never hosted-ABI escape hatches.

Process launch is always reader-free, even if a future Windows reader exists.
Delete the proposed Win32Process.h launch binding and Daemon's duplicate launch
set. CL-P2-02's runtime seam alone owns process, job and stdio HANDLEs. Daemon
uses its reviewed detached ownership-transfer entry; it never wraps the same
handles through a second btrc SDK owner.

Prefer private `IOFileSnapshotProvider` and `ProcessHostProvider` seams over
configuring all of IO/Process. Root public exports stay where they are. Root
provider selection for these private names must be proved by CL-P1-14 in both
frontends; no hand-rolled resolver. Add a named step to CL-P1-14 covering root
`btrc.toml` private providers in `packages.py` and `Packages.btrc`, including
positive selection, overlap/missing-row diagnostics and cache parity; the current
group-manifest step alone is insufficient. Unix providers are selection-only shells
around the existing bodies, with compile-time C4 selection and no changed
BtrccMain/MacOSMain C. Do not relocate live POSIX implementations just to obtain
a directory layout. CL-P2-27 owns the reviewed WindowsMain changes and native
Windows bootstrap. Its baseline is taken after any approved portable-identity
landing described below; identity changes cannot be hidden in a Windows diff.

As implemented for Process (`CL-P2-02`/`CX-P2-06`, branch `claude/win-process`):
the root `btrc.toml` selects `Windows/ProcessHostProvider` for `os = ["windows"]`
and the declaration-free `Unix/ProcessHostProvider` shell for the android, ios,
linux and macos rows. `Process.btrc` keeps its public classes and POSIX bodies
and selects the Windows half with `#if defined(_WIN32)`; the provider returns a
`ProcessHostOutcome` that Process shapes into its `ExecResult`, so the provider
imports nothing from Process. Every row resolves Process through both
frontends (`test_windows_process.py`); the BtrccMain and MacOSMain C keep every
Process-related line, changing only in the generated hosted-ABI and runtime
catalog data the new runtime rows add and in the resolver's relaxed composition
below, and WindowsMain retains no launch helper.
The MSVC row keeps Process's imports and refuses `ChildProcess.run` (its M cell).
The relaxed composition (`--relaxed-imports`, and the reference compiler's
prebuilt stdlib archive) used to concatenate only the root modules, so a root
module with a provider could not compile there for a Windows row. Both
compilers now append, after the root modules, the providers the root manifest
selects for the target, each once and in root-module order, as the strict graph
loads them (`test_relaxed_composition_loads_the_selected_provider`). On the
other rows the selected Unix shell declares nothing, so their relaxed
composition gains only its comment lines, after every root module, and their C
is unchanged.

Every compiler-import edit satisfies WORKSTREAMS §3.4: own btrcc build,
bootstrap fixed point, zero-warning BtrccMain/WindowsMain (x64 and ARM64)/
MacOSMain transpiles, byte-identical non-Windows host C and the Claude-reviewed
Windows C diff. Root-symbol changes require an approved btrc.symbols owner-line
diff; final derived commits regenerate symbols and btrc.lock. Makefile Windows
transpiles must select --target windows-x86_64/windows-aarch64 explicitly.

### Complete provider coverage before configuration

CL-P1-09/10/14/15 are hard prerequisites: availability, Windows reader target
rows for non-closure bindings, env/mobile filters and cache identity. The matrix
below applies to **every new private seam** in the owner table, not merely IO.
U means an existing desktop implementation retained by its target selector; N
means a new provider or binding that is not implemented by today's manifest; R
means an explicit operation-level refusal provider with the approved diagnostic;
W means Windows GNU runtime-backed closure seam (or checked SDK provider outside
the closure); M means an explicit MSVC refusal preserving facade imports.

| All 11 target rows | IO identity / FileSystem / handles / tree / roots | Process | Terminal | Daemon | Channel | NativeWorker / Executor | ProcessThreads / HostWorkerPools |
|---|---|---|---|---|---|---|---|
| linux-aarch64 | U | U | U | U | U | U | U |
| linux-x86_64 | U | U | U | U | U | U | U |
| macos-aarch64 | U | U | U | U | U | U | U |
| macos-x86_64 | U | U | U | U | U | U | U |
| ios-aarch64 | U + mobile root refusal pending CX-P2-14 | R | U redirected / R console-only | R | R pending mobile channel | N mobile pthread binding (CX-P2-15) | N mobile thread count / R processes (CX-P2-15) |
| ios-aarch64-simulator | U + mobile root refusal pending CX-P2-14 | R | U redirected / R console-only | R | R pending mobile channel | N mobile pthread binding (CX-P2-15) | N mobile thread count / R processes (CX-P2-15) |
| android-aarch64 | U + mobile root refusal pending CX-P2-14 | R (Q8) | U redirected / R console-only | R | R pending mobile channel | N mobile pthread binding (CX-P2-15) | N mobile thread count / R processes (CX-P2-15) |
| android-x86_64 | U + mobile root refusal pending CX-P2-14 | R (Q8) | U redirected / R console-only | R | R pending mobile channel | N mobile pthread binding (CX-P2-15) | N mobile thread count / R processes (CX-P2-15) |
| windows-aarch64 | W | W | W | W | W | W winpthreads | W / explicit inline-only |
| windows-x86_64 | W | W | W | W | W | W winpthreads | W / explicit inline-only |
| windows-aarch64-msvc | M exact/native seams; existing basic IO remains | M | M | M | M | M pending thread ABI | M / explicit inline-only |

Each module becomes configured only in the same commit that covers every row
it resolves on today. U mobile basic IO/regular operations preserve inventory's
equivalent cells; mobile root/process restrictions remain explicit adaptations,
not missing provider-resolution errors. For table entries with mixed behavior,
separate narrow seams select U or R; do not configure a whole facade and lose
its working operations. R/M are real typed refusal implementations, recorded as
restricted/unsupported in platform-inventory, never falsely "implemented" or
"missing provider". Stage-24 intentionally missing public modules remain missing;
this table does not invent a mobile app shell. Exact per-operation mobile
classifications and MSVC restrictions require CL-P2-01 approval and inventory
fragments before landing. Extend test_target_provider_matrix.py for all rows.
ProcessThreads has only Linux/MacOS providers today; NativeWorker/Executor
bindings select only those two desktop OSes. CX-P2-15 must add and qualify each
mobile binding/count provider, not relabel it U. Its inventory fragment changes
Android HostWorkerPools from the current source-only possible fork adaptation to
this proposed Q8 restriction/explicit inline-only implementation; retain the old
cell until CL-P2-01 approves that behavior. No mobile provider is claimed present.

## Runtime SDK inventory and non-closure bindings

The following sets describe the SDK work a runtime/native owner must qualify.
They are not blanket native.bindings entries on compiler-import providers.
Only Terminal, Daemon and LocalApplicationChannel SDK operations outside
btrcc's closure use reader bindings. NativeWorker/Executor use the same reader-free
winpthreads runtime contract, with new per-target bindings where needed. Those headers
include the pinned SDK, never copied Win32 declarations or fabricated layouts.
Windows bindings use os=["windows"], env=["gnu"], C11 and explicit symbols.
Rely on MinGW's _WIN32_WINNT default; do not redefine 0x0A00 against its 0x0a00
under -Werror. D21's Windows 11 floor does not claim Windows 10 support.

| Owner / header or runtime unit | SDK functions to qualify | Libraries |
|---|---|---|
| Runtime filesystem/IO snapshot | CreateFileW, NtCreateFile, NtSetInformationFile, GetFileInformationByHandleEx, SetFileInformationByHandle, GetFinalPathNameByHandleW, GetVolumeInformationByHandleW, ReadFile, WriteFile, GetFileSizeEx, SetFilePointerEx, FlushFileBuffers, ReplaceFileW, MoveFileExW, LockFileEx, UnlockFileEx, _get_osfhandle, RtlNtStatusToDosError | kernel32, ntdll, CRT |
| Sole runtime roots/security owner | GetEnvironmentVariableW, OpenProcessToken, GetTokenInformation, GetCurrentProcess, EqualSid, GetSecurityInfo, SetSecurityInfo, GetAclInformation, GetAce, GetLengthSid, CopySid, InitializeAcl, AddAccessAllowedAceEx, InitializeSecurityDescriptor, SetSecurityDescriptorDacl, SetSecurityDescriptorOwner, SetSecurityDescriptorControl, LocalFree | advapi32, kernel32 |
| Sole runtime launch owner (`windows_os.c`) | GetModuleFileNameW, QueryFullProcessImageNameW, CreateProcessW, InitializeProcThreadAttributeList, UpdateProcThreadAttribute, DeleteProcThreadAttributeList, CreateJobObjectW, SetInformationJobObject, QueryInformationJobObject, IsProcessInJob, AssignProcessToJobObject, TerminateJobObject, TerminateProcess, GetCommandLineW, GetFileType, GetNamedPipeInfo, CreateNamedPipeW, ConnectNamedPipe, DisconnectNamedPipe, CreateEventW, IsWow64Process2, SetHandleInformation, DuplicateHandle, GetStdHandle, ResumeThread, GetExitCodeProcess, GetEnvironmentStringsW, FreeEnvironmentStringsW, WaitForSingleObject, WaitForMultipleObjects, CancelIoEx, GetOverlappedResult | kernel32 |
| Daemon-start image owner (`windows_daemon_image.c`, consumer-only) | BCryptOpenAlgorithmProvider, BCryptCreateHash, BCryptHashData, BCryptFinishHash, BCryptDestroyHash, BCryptCloseAlgorithmProvider; the launch, pipe and job calls go through `windows_os.c` | bcrypt, kernel32 |
| Terminal/Windows/Win32Terminal.h | GetStdHandle, GetConsoleMode, SetConsoleMode, ReadConsoleW, WriteConsoleW, ReadConsoleInputW, SetConsoleCtrlHandler, CancelSynchronousIo, GetCurrentThread, DuplicateHandle, GetFileType, SetEvent | kernel32 |
| Daemon/Windows/Win32Daemon.h | BCryptGenRandom; SID/DACL operations call the shared runtime security seam, **no duplicate launch/security binding** | bcrypt, advapi32, kernel32 |
| LocalApplicationChannel/Windows/Win32LocalChannel.h | CreateNamedPipeW, ConnectNamedPipe, DisconnectNamedPipe, WaitNamedPipeW, GetNamedPipeClientProcessId, GetNamedPipeServerProcessId, ImpersonateNamedPipeClient, RevertToSelf, CreateEventW, SetEvent, CreateFileW, ReadFile, WriteFile, CancelIoEx, GetOverlappedResult, WaitForSingleObject; shared runtime security helpers supply SID/DACL/token checks | kernel32, advapi32 |
| Runtime ProcessThreads; non-closure workers | CreateToolhelp32Snapshot, Thread32First, Thread32Next, GetCurrentProcessId; existing winpthreads start/join/mutex/condition surface | kernel32, existing winpthreads |

Common CloseHandle/GetLastError and strict MultiByteToWideChar/
WideCharToMultiByte use are part of every applicable set. Record qualification
includes OBJECT_ATTRIBUTES, UNICODE_STRING, IO_STATUS_BLOCK, FILE_ID_INFO,
FILE_RENAME_INFO (including flexible array), FILE_DISPOSITION_INFO_EX,
FILE_ID_EXTD_DIR_INFO, FILE_STANDARD_INFO, OVERLAPPED, STARTUPINFOEXW, TOKEN_USER
and JOBOBJECT_EXTENDED_LIMIT_INFORMATION.

The earlier 89/90 declaration-selection observation used an incorrect include
recipe and **is withdrawn as qualification evidence**. The corrected Stage 24
§3.1 recipe is:

```sh
"$BTRC_NATIVE_HEADER_READER" --batch=Requests.json Windows.c -- \
  -x c -std=c11 --target=x86_64-w64-windows-gnu -nostdinc \
  -isystem "$ZIG_LIB_DIR/include" \
  -isystem "$ZIG_LIB_DIR/libc/include/any-windows-any" \
  -isystem "$BTRC_RUNTIME_ROOT/windows"
# Repeat for aarch64-w64-windows-gnu with the same three include roots.
```

The native owner must commit Requests.json in its assigned test fixture and
retain both per-request errors/documents and tool/sysroot hashes. This docs-only
revision adds no fixture and claims no corrected run. NtQueryDirectoryFile is
not assumed available; handle-based directory enumeration remains the selected
route. Compiler-private runtime helpers get runtime-origin hosted_abi rows and
non-Windows unsupported definitions, preserving the target-contract's ported,
not filtered rule. No raw SDK symbol is added to hosted_abi.

Choose a separately compiled `src/runtime/windows-win32/windows_os.c` for these Windows
runtime helpers. SDK includes and records stay in that translation unit; the
emitted user C sees only SDK-free declarations: the marker-delimited sections of
the runtime asset `src/runtime/windows-win32/windows_os.h`, pasted like any other helper
section and included by `windows_os.c` itself, so both sides compile the same
text. Do not paste windows.h, shlobj.h or Win32 macros into user C. Non-Windows
unsupported definitions live in the same object's target branch and are selected
only when a runtime-origin helper is retained; adding it must not change
reachable desktop C. CL-P2-02 owns the asset, manifest/catalog rows and D14
evidence; CL-P1-11 owns the prerequisite builder/link-plan extension before
Stage 26. CL-P2-19 subsequently preserves the same mechanism in schema 6, rather
than becoming a Stage-28 prerequisite for Stage 26. Today's process.c
pasted-helper path does not support it.

**Selection unit (round-5 C).** A runtime external object is selected **per
object row** and linked **whole**. A retained helper selects the object that
defines it; every strong undefined reference and every system library inside
that object is then incurred by every program that retains any helper in it.
No builder relies on `/OPT:REF`, `--gc-sections` or archive member selection to
drop an unreferenced definition: zig 0.16 emits no `/OPT:REF` for windows-gnu
even under `-Wl,--gc-sections`, lld-link reports an included object's undefined
externals before it discards anything, and `native_plan` passes no GC flag.
Objects therefore follow their consumers, not one asset per platform:

- `windows_os.c` holds the launch, filesystem, IO, roots, token, thread-count
  and **supervisor-side** bootstrap entries (`accept` through `close`). Its
  libraries are `kernel32`, plus `ntdll` and `advapi32` once the filesystem and
  security entries land. It never references a symbol of another runtime object
  or the Daemon metadata symbol, and it calls no BCrypt function.
- `windows_daemon_image.c` holds the **consumer-only** Daemon-start entries:
  `__btrc_windows_supervisor_image_verify`, `__btrc_windows_supervisor_image_close`
  and `__btrc_windows_supervisor_transfer`, which consumes the verified image
  owner. It alone references `__btrc_windows_daemon_metadata` and calls the
  BCrypt SHA-256 functions; its manifest row carries `bcrypt`. The retained
  Daemon-start classification that triggers the auxiliary-executable
  declaration and the metadata object also selects this row, so one trigger
  selects all three artifacts. It may call `windows_os.c`; `windows_os.c` never
  calls it. Its non-Windows unsupported definitions do not reference the
  metadata symbol either.

So the leaf supervisor, a filesystem-only or process-only program and the
WindowsMain btrcc link `windows_os.c` without a metadata object and without
`bcrypt`, while a Daemon-start consumer links both objects, its metadata object
and `bcrypt`. Per-helper `-D` guards over one object and per-entry archive
members also work, but the first makes the object's bytes depend on each
program (and so on its cache key) and the second needs an archive path
native_plan does not have; the separate row is the smaller change.

The **runtime manifest** carries target-filtered external-object sources and
system import libraries for runtime-origin helpers, one `[[external_objects]]`
row per object: its source, the declaration asset whose sections select it,
and its system libraries per operating system. A build driver selects the row
when an emitted unit's code, outside comments and string literals, names a
helper those sections declare (`src/runtime/link_plan/native_plan.py` `RuntimeObjects`), as it
already recognizes `btrc_gpu_compute_internal.h` for the compute runtime; a
compiler's own catalog strings never select it. Package-origin SDK
bindings carry `native.system-libraries` in the package manifest. Both feed one
normalized link-plan set; neither embeds arbitrary linker switches. Link only
libraries required by the selected objects (`windows_os.c`: `kernel32`, then
`ntdll` and `advapi32`; `windows_daemon_image.c`: `bcrypt`; Daemon's own
`BCryptGenRandom` binding: `bcrypt`), never `bcrypt` for `windows_os.c`.
Environment roots remove the shell32/ole32 dependency from this compiler
closure. Zig already supplies the import libraries: downloading an SDK does not
supply missing link-plan metadata. Both frontends, native_plan, Makefile,
Windows workflow, bootstrap_harness and runner.py must honor the same object and
library set. No pragma comment(lib) escape. Add GNU corpus cases using `near`,
`far`, `IN`, `OUT`, `DELETE`, `min`, `max`, `Rectangle` and `small` as valid user
identifiers, compiled alongside retained runtime helpers, to prove isolation.

Link tests, each through both frontends on x64 and ARM64 through the real
builder path (`CL-P1-11` with `CL-P2-02`):

- the leaf supervisor, a filesystem-only Windows program and the WindowsMain
  btrcc each link with no metadata object and no `bcrypt` on the link line, and
  their PE import tables name no `bcrypt.dll`;
- a Daemon-start consumer without its metadata object fails with an undefined
  `__btrc_windows_daemon_metadata`, and links once the object is supplied;
- a consumer that imports Daemon but never retains start links exactly like
  the non-Daemon programs above.

## Filesystem, application roots and IO snapshots — row 7

`DirectoryHandle.openExact`, `RegularFileSnapshot.open`, `PrivateDirectory.openAbsoluteLeaf`,
`AdvisoryFileLock.acquire` and `IO.File.snapshot` currently refuse Windows.
Keep `acquire(path, wait=false)`; a4a9bb79 already corrected the adaptations
method name and suspended-job wording. Do not simply delete these guards:

* `PrivateDirectory.openAbsoluteLeaf` tests for a leading `/` before its Windows
  refusal. `ApplicationDirectoryRoots` and its resolver also normalize Unix
  absolute paths. Introduce target path policy before those validations so drive
  absolute and UNC paths are recognized correctly. Reject drive-relative paths,
  embedded NUL and invalid UTF-8. Preserve native case without promising case
  sensitivity; distinguish paths from canonical object identity.
* Convert strictly between UTF-8 and UTF-16, with dynamic storage for long paths.
  Normalize extended drive/UNC prefixes once, without accidentally reinterpreting
  a device namespace as an ordinary file. Test Unicode, UNC and paths beyond
  MAX_PATH with explicit `\\?\` drive/UNC forms, without depending on
  machine-wide longPathAware policy. CL-P2-14 owns the wide fopen/getenv/environ
  and argv consumer migration; until it lands, ANSI CRT consumers remain
  restricted. Non-ASCII filesystem cases here qualify the new provider only;
  the full non-ASCII compiler-host exit belongs to Stage 27, not Stage 26.
* An exact handle owns its native HANDLE and closes it once. Every exact open
  shares FILE_SHARE_READ|FILE_SHARE_WRITE|FILE_SHARE_DELETE. Use reparse-point
  opens and inspect the opened object's attributes and identity. For traversal,
  private-leaf creation and deletion, open each component relative to the held
  parent handle with `NtCreateFile`/`OBJECT_ATTRIBUTES.RootDirectory`; validate
  every opened component. Refuse IsReparseTagNameSurrogate tags, including
  mount-point tags: Windows volume mount points are explicitly refused along
  with junctions (an adaptation from POSIX traversal, requiring approval).
  For non-surrogate cloud/WOF tags, reopen relative to the retained parent
  without FILE_OPEN_REPARSE_POINT and compare full FILE_ID_INFO identity;
  unsupported tags fail closed with their tag in a typed diagnostic. Never
  silently refuse every reparse tag or treat hydration as a symlink. A final-component flag or a
  path recheck after opening does not close an ancestor-junction race.
* Enumerate through the held directory handle with
  `GetFileInformationByHandleEx` and directory restart/continuation information
  classes. Bounds and stable traversal order remain FileTree policy. Reopen each
  child relative to that directory and compare the opened object's identity;
  enumeration names are not authority. Delete/rename relative to held handles
  using FileDispositionInfoEx/FileRenameInfoEx with POSIX_SEMANTICS only when
  GetVolumeInformationByHandleW advertises FILE_SUPPORTS_POSIX_UNLINK_RENAME;
  otherwise refuse rather than leave incompatible delete-pending semantics.
  Exact dispose does not set FILE_DISPOSITION_IGNORE_READONLY_ATTRIBUTE or clear
  read-only metadata: a read-only object returns FS_ACCESS_DENIED with no mutation. Never fall back to recursive
  string-path deletion when an exact operation is unavailable.
* Identity uses a 64-bit volume serial plus the full 128-bit FILE_ID_128; snapshots preserve size, timestamps and
  checked revisions for files larger than 4 GiB. Existing FileTree revision hashes
  remain cache/change indicators, not authentication. The IO bridge borrows
  `_get_osfhandle` only while its FILE/descriptor remains alive; it must not close
  the borrowed handle or inspect a recycled descriptor after stream close.
* Private-directory creation supplies a protected current-user DACL at creation,
  sets owner explicitly to TokenUser (not an elevated Administrators default),
  requires NumberOfLinks==1 for private files, checks owner and DACL through the opened handle, and rejects conflicting or
  inherited broad access. Obtain the real token SID, not the compatibility
  shim's `getuid()==0`. ACL changes use held handles and preserve required system
  access only through an explicitly reviewed policy.
* Atomic replacement writes a same-directory temporary file with the required
  DACL, flushes it, then performs the documented replacement/rename operation.
  `ReplaceFileW`/`MoveFileExW` alone are suitable only where the namespace is
  trusted; an exact-handle API must use handle-relative operations or refuse.
  Preserve the old file on precommit failure and report ambiguous postcommit
  failures explicitly. Do not promise POSIX directory-fsync durability where
  Windows/filesystem semantics cannot establish it.
* `LockFileEx` locks the agreed whole-file range through the owned handle,
  nonblocking by default and blocking only when `wait=true`. Unlock/close releases
  it. Document mandatory contention with ordinary reads/writes and cancellation
  policy; never silently downgrade to a process-local mutex. Bound crash-release
  observations and report failure if the lock remains held after the deadline.
* Resolve roots from the wide process environment, not Known Folder APIs.
  Require nonempty, valid absolute `LOCALAPPDATA`; no cwd/home/Known Folder
  fallback. `stateRoot = LOCALAPPDATA`, `cacheRoot = LOCALAPPDATA/Cache`,
  `configRoot = LOCALAPPDATA/Config`. These are purpose roots; application code
  appends its validated application namespace. Reserve application namespaces
  `Cache` and `Config`, case-insensitively, in **all three** root APIs so a state
  namespace cannot alias the global cache/config containers. This reservation is
  an explicit Windows adaptation; existing collisions fail with FS_INVALID_ARGUMENT,
  never silently merge or relocate another application's data. Thus btrcc and btrcpy both use
  `LOCALAPPDATA/btrc/generations`, or their existing explicit absolute
  `BTRC_STATE_DIR` override. Missing/empty/relative/invalid-Unicode values fail
  with a precise root error in both frontends. No roaming-config claim is made.
  Changing the unsigned row-7 Known Folder proposal requires CL-P2-01 approval.
  Packaged execution uses its actual wide environment and separately qualifies
  virtualization and permissions; it must not silently select another authority.
  Both generation-root creators use one security policy: owner exactly TokenUser,
  protected non-null DACL with one explicit allow-full-control ACE for TokenUser
  and optionally one allow-full-control SYSTEM ACE; no inherited, deny, duplicate
  or other-principal ACE is accepted. SACL/audit data is not an access grant.
  Both btrcpy and btrcc must call their qualified shared-security adapter to
  create/check this policy; Python mkdir(0o700) is insufficient on Windows and
  must be migrated by CL-P2-27 before cross-frontend sharing is claimed. Existing
  roots outside this policy fail closed with a migration diagnostic; do not
  silently rewrite their DACL or create a second generation authority. A separately
  reviewed migration may move verified content to a newly private root. Test
  Python-create/BTRC-open and BTRC-create/Python-open against the same owner/ACE set.
  Packaged and unpackaged roots, ACLs and migration need independent evidence.
  GUI folder selection belongs to UI7's future `IFileOpenDialog/FOS_PICKFOLDERS`
  owner; a scoped grant must not be converted to a fabricated unrestricted path.

### Component grammar and snapshot identity

Every caller component rejects `:`, both separators, NUL/control characters,
`<>"|?*`, trailing dot/space, `.`/`..`, and reserved device names (CON, PRN, AUX,
NUL, COM1–9, LPT1–9, CONIN$, CONOUT$, including extension variants). Reject
alternate streams such as `data:x` and `lock::$DATA`. Lock-name comparison is
case-insensitive. Enumerated names violating the grammar are reported and never
reopened through a normalized Win32 path. Validation alone never grants authority.

FileSnapshot's present two 64-bit fields cannot hold the 192-bit identity.
Choose an additive portable identity carrier and cacheToken version 2, landing
atomically with Linux/macOS providers through a Claude D27 contract packet
**before** Windows exact handles. POSIX fills the carrier from dev/ino without
changing identity meaning. Existing constructor/legacy token decoding needs an
explicit compatibility adapter; no truncation or hash-as-security-identity is
permitted. On Windows, `fromStatus` and the legacy nine-argument constructor
produce an explicit **unidentified** identity; `sameObject` and `sameVersion`
return false if either identity is unidentified. UCRT's zero st_ino cannot become
an object identity. POSIX constructor behavior is retained. Exact Windows
snapshots come only from the new live-handle seam; callers needing identity must
migrate before losing the old refusals. ReFS and Dev Drive remain unavailable until this carrier and their
native fixtures are qualified. That portable change intentionally changes all
host C and needs its own reviewed diffs/bootstrap gate; CL-P2-27 then uses the
new baseline and preserves desktop C while adding Windows providers.

The Windows snapshot uses LastWriteTime and ChangeTime from FILE_BASIC_INFO;
FILETIME ticks are 100 ns since 1601. Subtract 116444736000000000 ticks using
checked signed arithmetic, floor-divide by 10,000,000 for seconds and retain a
nonnegative remainder times 100 as nanoseconds. Pre-1970 seconds remain signed
in the new carrier/token; the old unsigned surface requires an explicit reviewed
adapter, never wraparound. Proposed `_mode` retains only FileKind in its high
field and `FILE_ATTRIBUTE_READONLY` in its low field. Archive, offline, pinned,
unpinned, recall and reparse/storage attributes do not participate in version
comparison. Record raw attributes and ChangeTime as diagnostics; Windows
`sameVersion` compares full identity, kind, size, stable `_mode` and LastWriteTime,
not ChangeTime. Hydration/pinning alone must not invalidate unchanged content.
A hydrate-during-read case compares identity and content before/after; a real
content or LastWriteTime change must fail the snapshot/revision check. This is
cache/version detection, not authentication against an actor restoring metadata;
compiler content digests retain their existing role. Security always uses live
handle/token/DACL checks. The portable identity packet owns this explicit
Windows comparison policy and its cacheToken-v2 encoding atomically.

Win32/NTSTATUS failures need a native-code domain alongside FileSystemError's
existing channel, with an additive atomically landed contract. Classify the
original NTSTATUS before RtlNtStatusToDosError: STATUS_FILE_IS_A_DIRECTORY and
STATUS_NOT_A_DIRECTORY from an operation requiring the opposite kind mean
FS_WRONG_TYPE, even if their Win32 mapping loses that distinction. Preserve the
raw code and domain, then convert remaining statuses for common categorization.
Apply semantic checks before the native mapping: invalid input ->
FS_INVALID_ARGUMENT; name-surrogate -> FS_SYMLINK; verified wrong kind ->
FS_WRONG_TYPE; identity/revision mismatch -> FS_CHANGED; a closed owner -> FS_CLOSED;
a refused capability -> FS_UNSUPPORTED. Then map native failures as follows:

| Win32 code (including the mapped NTSTATUS category) | FileSystemErrorKind |
| --- | --- |
| ERROR_FILE_NOT_FOUND, ERROR_PATH_NOT_FOUND | FS_NOT_FOUND |
| ERROR_ACCESS_DENIED, ERROR_PRIVILEGE_NOT_HELD, ERROR_SHARING_VIOLATION, ERROR_WRITE_PROTECT; ERROR_LOCK_VIOLATION from ordinary mandatory-lock-conflicting I/O | FS_ACCESS_DENIED |
| ERROR_LOCK_VIOLATION from nonblocking LockFileEx acquisition contention | FS_RESOURCE_EXHAUSTED |
| ERROR_INVALID_PARAMETER, ERROR_INVALID_NAME, ERROR_BAD_PATHNAME, ERROR_FILENAME_EXCED_RANGE | FS_INVALID_ARGUMENT |
| ERROR_NOT_ENOUGH_MEMORY, ERROR_OUTOFMEMORY, ERROR_TOO_MANY_OPEN_FILES, ERROR_DISK_FULL, ERROR_HANDLE_DISK_FULL | FS_RESOURCE_EXHAUSTED |
| ERROR_NOT_SUPPORTED, ERROR_CALL_NOT_IMPLEMENTED, ERROR_INVALID_FUNCTION | FS_UNSUPPORTED |
| ERROR_DIRECTORY after a kind check identifies a directory/file mismatch | FS_WRONG_TYPE |
| All other native failures, including unexpected ERROR_INVALID_HANDLE on a live owner | FS_IO |

Retain operation/path/native domain/raw unsigned code in every error; NTSTATUS
mapping is categorization only. Existing-object mutation conflicts do not mean
FS_NOT_FOUND; use FS_CHANGED after a verified identity conflict, otherwise FS_IO.
The table does not turn I/O EOF or enumeration completion into failures. Runtime HANDLE owners are private to Claude. Non-closure reader
bindings outside this shared runtime seam need approved R1 support for opaque void* HANDLE values, NULL or
INVALID_HANDLE_VALUE failure sentinel and BOOL-returning CloseHandle, or a
recorded descriptor-owner exception; do not force them into an incompatible
unique-resource declaration.

If the runtime SDK lacks qualified NT layouts or exact semantics, fail closed
with existing unsupported outcomes. No copied structs or pathname retry. Until
the provider ships, preserve the adaptation strings in FileSystemError.message:

```text
PrivateDirectory.openAbsoluteLeaf is unavailable on Windows: owner-only directories need the DACL-backed handle provider; use ApplicationDirectories
RegularFileSnapshot.open is unavailable on Windows: owner-only directories need the DACL-backed handle provider; use ApplicationDirectories
AdvisoryFileLock.acquire is unavailable on Windows: owner-only directories need the DACL-backed handle provider; use ApplicationDirectories
```

## Process and shell — rows 1 and 1b

Keep `ChildProcess.run` validation, argument-vector API, output modes and result
policy portable. Windows construction uses strict UTF conversion, a sorted
case-insensitive environment block, explicit environment removals and a canonical
CommandLineToArgvW-compatible quoting algorithm (including empty strings and
trailing backslashes). ShellWords' POSIX rendering is display-only on this target.
No `cmd.exe` substitution for UnixShell is permitted.

Executable resolution belongs to the same runtime seam: merge overrides/unsets
case-insensitively into GetEnvironmentStringsW, preserving names such as
ProgramFiles(x86), then search the child's effective PATH and resolve explicit
relative paths against the child's cwd. An unset or empty effective PATH gives
zero search directories; an empty semicolon-delimited entry is ignored, never
interpreted as cwd. A bare name searches only nonempty explicit PATH entries,
never implicit parent application/cwd search; relative PATH entries resolve
against child cwd. No POSIX default search path is imported. Do not use PATHEXT
script types: explicit extensions are used exactly; extensionless names probe
`.exe` then `.com`, in that order for each directory. The candidate must pass a
bounded PE validation from an opened file: MZ, checked e_lfanew and PE signature,
complete bounded COFF/optional headers, executable-image flag and no DLL flag.
Extension alone never proves PE. Determine the **native host** with
IsWow64Process2(GetCurrentProcess(), processMachine, nativeMachine), never from
the BTRC compilation target or the emulated process machine. On native AMD64
accept I386/PE32 and AMD64/PE32+; on native ARM64 accept I386/PE32 and
AMD64, ARM64, ARM64EC or ARM64X/PE32+. Check header bounds and matching optional
header class, not undocumented hybrid metadata; CreateProcessW is the final
loader and reports unsupported hybrid/emulation features on that OS build.
An unknown native-machine value is an explicit unsupported-host launch failure.
Reject other machine values, malformed/truncated images, DLLs and DOS COM.
This admits x86 tools on x64, x64/ARM64EC tools on ARM64, and native ARM64
system binaries launched from an emulated x64 BTRC process. These are supported
launch cases, **not native-ABI qualification evidence**. Pin all cells in the
Process fixture matrix; missing emulation capability records a capability
refusal rather than changing the host machine set.

APPEXECLINK application-execution aliases are explicitly unsupported by this
exact-image contract: inspect the candidate's reparse tag before following it,
return launch validation failure, and never invoke shell activation or resolve
an unverified replacement. Ordinary file symlink handling retains the separately
approved path-launch policy; aliases do not masquerade as regular PE files.
Always pass absolute lpApplicationName. Refuse .bat/.cmd and all non-PE targets
with a distinct launch validation failure even if CreateProcessW could run them;
ordinary argument quoting is unsafe when Windows inserts cmd.exe. Reject a
quote in argv[0] and command lines over 32,767 UTF-16 units including NUL.

Launch suspended with `STARTUPINFOEXW` and an explicit inherited-handle list
containing only the three selected stdio handles. Duplicate inherited caller
stdio into launch-owned handles and never mutate the caller's inheritance flags.
Hold one runtime process-wide spawn mutex from creating any inheritable stdio
or bootstrap duplicate until CreateProcessW finishes and every temporary copy
is closed, on success and every failure path. Every runtime/compat spawn path,
including UCRT system/_spawn/_popen wrappers, must acquire the same lock; CL-P2-02
and CL-P2-14 own that integration and concurrent-leak tests. Uncooperative foreign
CreateProcess calls cannot be serialized by this mutex and are outside the
qualified embedding contract; no unrestricted thread-safe inheritance guarantee
is claimed for such an embedding. Child-side bootstrap immediately clears
inheritance before any managed spawn. The request writer remains noninheritable.
Use GetStdHandle plus native handle validation for missing/invalid GUI-subsystem
streams, substituting NUL; never pass UCRT's -2 unattached descriptor to
_get_osfhandle or trigger its invalid-parameter fast-fail.
Assign the child to a kill-on-close job **before** `ResumeThread`. This is the
CL-P2-02 baseline even if `PROC_THREAD_ATTRIBUTE_JOB_LIST` is available;
adaptation row 1 already matches it. Job assignment failure
terminates the still-suspended child and returns launch failure. Nested-job or
package restrictions must not leave a running, uncontained child.

Drain stdout and stderr concurrently while feeding stdin, under independent byte
bounds and one monotonic deadline. COMBINE shares the intended output endpoint;
STREAM writes to the requested parent stream; SUPPRESS still prevents child
blocking. Match Unix's deadline semantics: with no public deadline, wait for
EOF from descendants retaining output handles even after the direct child exits;
there is no hidden post-exit timer. With a deadline, that same monotonic deadline
covers process completion and both pipe drains; expiry returns timeout/124 and
kills the owned job, including a descendant retaining a pipe. Explicit SUPPRESS
or non-pipe output does not invent an EOF obligation. Memory remains bounded in
all modes. Cancellation, timeout and capture overflow
terminate the whole owned job, finish/cancel I/O, join service threads and close
all handles. No callbacks into BTRC objects from raw runtime I/O threads.

Keep `timedOut`, `captureExceeded` and `captureFailed` as independent booleans,
including when several conditions happen. Final precedence matches Process.btrc:
captureFailed -> 127, else captureExceeded -> 125, else timedOut -> 124, else
child exit status. Append exactly `failed to poll child output\n` for capture
failure and `child output exceeded capture limit\n` for overflow (both when
both flags hold); do not invent an extra timeout diagnostic. The runtime result
must carry all flags rather than lose them in a single terminal-state enum.
Broken pipe while feeding a child that closes stdin early stops the producer;
it is not a launch/capture failure and must not replace the child's result.
Other stdin I/O errors remain a distinct setup/feed error, not fabricated EOF.
Map timeout to existing code 124 and capture-limit failure to 125. Launch and
capture-I/O failures use 127 with distinct reasons/flags; a child that itself exits
127 is an ordinary child exit, not a launch failure. Preserve the native DWORD
exit bits separately: the portable `ProcessStatus` currently decodes POSIX wait
bits and must receive a target-specific status seam. CL-P2-01 must approve how an
unsigned high-bit exit is exposed through the existing signed `ExecResult.code`;
the proposal is signed bit-preserving code plus an exact unsigned native-status
accessor, never applying WIFEXITED/WTERMSIG to a Windows exit code.

Descriptor-relative executable/cwd launch and arbitrary descriptor mappings have
no exact CreateProcessW equivalent. Return an explicit unsupported result for
those options initially; do not reopen a supposedly exact executable by its path.
Ordinary path-based cwd, stdio inheritance and argument vectors are supported.
The adaptation diagnostics remain exact:

```text
ChildProcess.run is unavailable on Windows: exact executable/cwd descriptors and arbitrary descriptor mappings need a native handle contract; use path-based launch with explicit stdio handles
ChildProcess.run is unavailable on Windows: a console has no controlling-terminal foreground handoff; use a background child
UnixShell.run is unavailable on Windows: there is no POSIX /bin/sh; use ChildProcess.run with an argument vector
```

## Terminal — row 2

`readLine` and `prompt` retain bounded redirected-stream behavior. Redirected
bytes consume LF only, preserve a literal CR (including the CR in CRLF), and use
Bytes.toStringLossy exactly as current Terminal/TerminalPasswordInput do.
readLine truncates and drains the rest of the line; an over-4096-byte password
drains the line and returns empty. Do not claim universal CR stripping or strict
UTF-8 rejection for these existing lossy APIs. For console ReadConsoleW, treat
the native Enter-generated CRLF as one line terminator, retain other literal CR,
and replace malformed UTF-16 rather than throw; this console-specific adaptation
needs CL-P2-01 approval. WriteConsoleW uses the portable output conversion. Password input is
a serialized console session: save the original mode, clear `ENABLE_ECHO_INPUT`,
retain `ENABLE_LINE_INPUT` and `ENABLE_PROCESSED_INPUT`, and restore the mode on success, overflow, error and
control-event cancellation. Preserve the existing 4096-byte password limit and
never log input. A process-global control handler signals cancellation through a
minimal native trampoline; it must not allocate BTRC objects, throw or run user
callbacks. Restore console mode before passing interruption to the handlers
that follow the trampoline (every handler, given the head-of-list rule below).
The native trampoline and its synchronization storage have process lifetime and
**exactly one definition**, in the runtime object `windows_os.c` (`CL-P2-02`'s
extended scope; the Terminal provider calls it). It is never static storage in
`Terminal/Windows/Win32Terminal.h`, which every module unit would otherwise
duplicate, registering one trampoline per unit. Password-session cleanup never
unregisters it while a session is active.

For redirected stdin, match the tested POSIX promptPassword behavior: bounded
reading with the same overflow/error semantics, without pretending a pipe has
console echo to disable. This deliberately replaces unsigned row 2's contradictory
refusal (which tells the caller to supply stdin immediately after refusing it);
CL-P2-01 must record the adaptation decision for both platforms before delivery.
No secret is logged. For a blocking console reader, duplicate its real thread
handle for CancelSynchronousIo, signal cancellation via a native event, and
restore mode after drain.

**Handler order (round-5 A(b)).** Windows calls control handlers
last-registered, first-called, and stops at the first that returns TRUE. At
**every prompt start**, under the prompt lock and while no session is active,
the owner moves the trampoline to the head of the list:
`SetConsoleCtrlHandler(trampoline, FALSE)`, treating an absent trampoline as
expected before the first prompt and after a console reset, then
`SetConsoleCtrlHandler(trampoline, TRUE)`. Registration must succeed before the
session starts; other failures remain errors. The list holds exactly one
trampoline entry, ahead of every handler the application registered before this
prompt, including the C runtime's lazily installed `signal(SIGINT|SIGBREAK, …)`
handler. Removal never waits: an earlier dispatch still running the inactive
trampoline only reads inactive state and returns FALSE; its code and storage
live for the process.

[AttachConsole, AllocConsole and FreeConsole reset the handler table](https://learn.microsoft.com/en-us/windows/console/setconsolectrlhandler).
After a console change between prompts, the next prompt must register the
trampoline again through this same remove/add sequence. A handler registered
**during** a prompt, or a console replaced during one, stays outside the supported
embedding contract and must be prevented by the caller.

**Session protocol.** For `CTRL_C_EVENT` and `CTRL_BREAK_EVENT` with an active
session, the trampoline atomically pins the session, sets its cancelled flag,
publishes a `SYNCHRONIZE` duplicate of its own control-thread handle into the
session, and signals the cancellation event. While the owner's in-read flag is
set it calls CancelSynchronousIo on the reader thread, retrying until the owner
acknowledges or its bound expires; the owner checks the cancelled flag
immediately before setting in-read and again after the read returns, so a
Ctrl-C that lands before `ReadConsoleW` starts is never lost. The trampoline
then waits on the session's **manual-reset** restoration event, bounded, drops
its pin and returns FALSE; Windows continues the handler chain on that same
control thread. The owner restores the mode, signals restoration **without
removing the handler or waiting for handler exit first**, detaches the session
atomically and waits for existing pins before releasing session events or
unlocking for another prompt. Inactive trampoline calls return FALSE without
touching session storage. Pin acquisition and detachment share one native
synchronization protocol, proved by an adversarial concurrent-entry fixture; a
load-then-increment raw pointer is unsafe.

**The console's own abort (round-5 A(a)).** In processed-input mode the console
ends a pending cooked `ReadConsoleW` itself on Ctrl+C, and on Ctrl+Break after
flushing the input buffer, usually before the trampoline is entered. A read
that completes with zero characters and `ERROR_OPERATION_ABORTED`, a read that
fails with `ERROR_OPERATION_ABORTED` after CancelSynchronousIo, and a read that
returns with the cancelled flag set are each an **interruption**, whether or not
the trampoline has signalled, and Ctrl+Break is handled exactly as Ctrl+C. The
owner never retries such a read, never treats it as end of input and never takes
the fatal path. It waits at most 500 ms for the trampoline's pin (the only wait
for the trampoline, and bounded), restores the mode, signals restoration,
detaches and unlocks as above, and returns `""`.

**Return ordering (round-5 A(c)).** An interrupted `promptPassword` returns the
same empty value as Unix. Unix restores the terminal, unlocks and then calls
`raise()`, which returns only after the caller's handler has (and never returns
under the default disposition). Windows matches that order: after unlocking,
and holding no lock or session state, the owner waits for the published
control thread to exit before returning `""`. Every handler after the trampoline
runs on that thread, so a handler that returns TRUE has finished before the
prompt returns, and if the chain reaches the default handler, its `ExitProcess`
ends the process during the wait and the prompt never returns. That wait is as
unbounded as the handler itself, exactly as `raise()` is. The one residual
difference is recorded as an adaptation in `REQUEST(CL-P2-01)` below, for
`platform-adaptations.md` Windows row 2: if no trampoline arrives within the
500 ms bound (Ctrl+C disabled for the process with `SetConsoleCtrlHandler(NULL,
TRUE)`, or a handler registered during the prompt against the contract), there
is no control thread to order after, and `""` returns without the replay
ordering.

`CTRL_CLOSE_EVENT`, `CTRL_LOGOFF_EVENT` and `CTRL_SHUTDOWN_EVENT` with an active
session request the same cancellation and bounded restoration, then return
FALSE: Windows ends the process of a closing console regardless, so the prompt
has no observable result, as under the Unix SIGHUP default. Do not enumerate,
invoke or rebroadcast the handler chain. This ordering follows the documented
[SetConsoleCtrlHandler dispatch rules](https://learn.microsoft.com/en-us/windows/console/setconsolectrlhandler).
Failed restoration/drain is a fatal cleanup failure after best-effort restore, not a
successful empty-password result or an indefinitely blocked control-handler
thread. Keep the fatal cleanup policy explicit in the Terminal fixture. Do not
rebroadcast Ctrl-C to another process group. Never GenerateConsoleCtrlEvent.
Pseudoconsole/foreground handoff remains separately unqualified.

## Daemon supervisor — row 4

Keep DaemonSpec validation and Command data. Choose a sibling executable, not
self re-exec or a pre-main hook. Its basename is the **complete primary image
basename plus `.btrc-supervisor.exe`**, for example
`editor.exe.btrc-supervisor.exe`. Two consumers in one directory therefore do not
overwrite each other's differently built supervisor. CX-P2-08 owns the thin
`src/stdlib/System/Daemon/Windows/DaemonSupervisorMain.btrc` entry and policy; only
CL-P1-11/CL-P2-02 own its builder, runtime and runner prerequisites.

CL-P1-11 adds a target-filtered auxiliary-executable declaration, selected only
by retained Windows Daemon-start capability. Both frontends emit the source,
raw source digest, ABI and protocol identically. The native builder derives the
sibling basename from the final consumer output name, which is not known when
the frontends emit C. Build the leaf
supervisor with the consumer's frontend, ABI and runtime revision; suppress
auxiliary emission for this leaf and reject recursive declarations. Its PE
load configuration must set `DependentLoadFlags` to exactly `0x800`, allowing
dependent DLL resolution only in System32. Use `/DEPENDENTLOADFLAG:0x800` where
the driver supports it. The pinned Zig 0.16 GNU driver rejects both that spelling
and `--dependent-load-flag=0x800`; its build instead supplies a data-only
`_load_config_used` object with that field. The builder checks the finished PE
again after optional signing. This emits the loader's required data without
post-link patching or changing the search policy. The MSVC path retains the
CRT's load configuration and uses the linker option. Statically link non-system
runtime dependencies, including winpthreads; inability to provide this loader
policy is a build failure, not a search-path fallback. Test planted DLLs next to
the image and in cwd/PATH. No additional app-directory delay-loaded dependency
is admitted by this contract.

The order is: build supervisor, optionally Authenticode-sign its **final bytes**,
SHA-256 those bytes, emit consumer digest/protocol/ABI metadata, then link/sign
the consumer. No digest of the consumer is embedded in the supervisor. Subsequent
supervisor signing/repacking requires rebuilding consumer metadata; unsigned
builds hash their final unsigned bytes. Runtime verification uses BCrypt's
SHA-256 primitive, not an invented kernel32 hash; `bcrypt` is a library of the
consumer-only `windows_daemon_image.c` object row, never of `windows_os.c`. Both unpackaged corpus output and relocatable/MSIX
bundles carry this pair; no download or PATH search supplies a missing image.
No auxiliary is emitted for unrelated/non-Windows programs.

The metadata carrier is a generated **data-only C translation unit**, compiled
as a required object in the existing native link plan. Its one strong immutable
definition, `__btrc_windows_daemon_metadata`, contains `sha256[32]`, protocol u32,
the canonical target ABI string from the shared target table and the derived
sibling basename. The SDK-free runtime declarations give its value type and
extern symbol. The image-verification routine, in the separately selected
`windows_daemon_image.c` object (see "Selection unit" above), references this
symbol directly; there is no weak default, runtime setter, environment fallback
or handwritten digest in BTRC source. A retained Daemon-start capability selects
that object and requires the metadata object; missing metadata must fail the
link. Unrelated consumers and the leaf supervisor never select the image
object, so they neither emit nor retain that reference, and the whole-object
link rule never drags it into them. Both frontends use the same shared
auxiliary declaration and value encoding, with content digests in cache keys.

The auxiliary declaration marks DaemonSupervisorMain as an executable entry,
not a public library module. Excluding that entry from stdlib discovery, symbol
and lock generation, LSP indexing and package validation, while including its
source in the auxiliary build, is a **paired compiler change** in both frontends'
stdlib owners and the devex index, not only the link-plan writers: `CL-P1-11`
lands it with both compilers' discovery code and a both-frontend negative-import
test (an ordinary `import Library.System.Daemon.Windows.DaemonSupervisorMain;` is
refused identically). Retained-source and dead-code tests cover both frontends,
including a consumer that imports Daemon but does not retain start. Explicit
manifest classification owns this distinction; no basename-based exception or
second package model.

The runtime obtains the running module's directory from GetModuleFileNameW,
expanded to its long form through the opened module's final path
(GetFinalPathNameByHandleW), so an 8.3 short path never changes the result. It
appends the **basename stored in the metadata**; the metadata name wins over any
name derived from the consumer's current file name. Renaming the consumer after
the build therefore keeps start working, while renaming the supervisor breaks
it: start then fails closed with `failed to launch daemon supervisor` before any
secret transfer. That supervisor rename restriction has no Unix counterpart and
is recorded with the row-4 adaptation; the Daemon fixture tests both renames. Open/hash the image with no FILE_SHARE_WRITE or
FILE_SHARE_DELETE; check expected bytes, protocol and the exact supervisor ABI.
Hold each verified ancestor directory without FILE_SHARE_DELETE and re-check
its reparse tag/identity. This prevents renaming/replacing the held directory;
**it does not prevent entry creation or claim a directory write lock**. Reject
name-surrogate ancestry, and retain the verified final image handle through
suspended CreateProcessW plus child-image identity verification. Existing writers
that conflict with the image sharing policy cause verification failure. The
application's installation-owner/ACL trust boundary still applies: an actor who
can replace the consumer itself is not excluded by its embedded digest. No
arbitrary image, cwd, PATH or PATHEXT override is accepted. Failure precedes any
secret transfer. Ordinary Process accepts host-compatible emulated tools below;
the auxiliary instead matches the build's declared ABI by design.

### Bootstrap transport and wire contract

CL-P2-02 owns **both ends** of bootstrap and all process/job/pipe HANDLEs. The
BTRC entry consumes the opaque runtime supervisor owner below and implements
record/restart/stop policy; it never manufactures or closes native handles.
There are no imaginary Windows std-handle slots. The reserved invocation is
`"<absolute sibling>" --btrc-daemon-bootstrap-v1 <request-read> <reply-write>`.
The two values are unsigned decimal HANDLE bit patterns, fitting uintptr_t with
no sign/leading-zero spelling, and are the only extra inherited handles beyond
three explicit stdio handles. The supervisor's stdin, stdout and stderr are
three separately owned NUL handles opened by the launcher, never copies of the
launcher's stdin/capture pipes. STARTUPINFOEX's handle list contains exactly
these five handles, even when the launcher itself uses redirected output. The
supervisor switches its own diagnostics to the verified append log only after
prepare. `SetStdHandle` alone does not rebind the C runtime's descriptors 1 and
2, which were bound to the NUL handles at startup, so the runtime's `prepare`
entry rebinds them itself: it duplicates the held log handle, wraps the copy
with `_open_osfhandle(…, _O_APPEND | _O_BINARY)`, `_dup2`s it onto 1 and 2
(closing the wrapper descriptor), and only then calls `SetStdHandle` for both
standard handles. A failure before that point keeps diagnostics on NUL and fails
start. Managed-child stdio follows the separate log policy below. No diagnostic
may use a bootstrap pipe. They are capabilities but **not secret tokens**;
no command, token, environment, cwd or log path is placed in argv. The runtime
accept entry parses this exact grammar from GetCommandLineW, checks pipe handle
kind/direction and distinctness, and clears HANDLE_FLAG_INHERIT immediately on
all inherited handles before creating any child. Malformed/manual invocation
fails closed. A caller authorized as the same user can already launch arbitrary
commands; this bootstrap is not an elevation boundary.

Use two private byte-mode named-pipe pairs, remote-client rejection, a protected
current-user DACL and unpredictable names. The launcher has the only request
writer and reply reader; the supervisor has the request reader and reply writer.
CreateNamedPipeW server ends use FILE_FLAG_OVERLAPPED; child ends and all
OVERLAPPED/event storage are runtime-owned and drained before release. The SDK
qualification must cover this route: **CreatePipe does not provide overlapped
handles**. No unused duplicate survives CreateProcessW. The common process-wide
spawn lock described in Process covers temporary inheritable copies; foreign
spawners outside that lock are excluded from the guarantee and must be prevented
or rejected by the embedding contract.

All frames have exactly this 16-byte header: bytes 0–7 are ASCII `BTRCDM1`
followed by NUL; bytes 8–9 little-endian u16 version 1; bytes 10–11 little-endian
u16 type; bytes 12–15 little-endian u32 payload length. Maximum payload is
1,048,576 bytes. Read/write loops handle partial I/O; EOF, trailing bytes within
a typed payload, bad type/order/version/length, or a second frame of a one-shot
type is a protocol failure. An open idle pipe is bounded by the deadline, not
mistaken for EOF. Every integer below is little-endian. `str` means u32 UTF-8
byte length then exactly those bytes, strict UTF-8 and no NUL, at most 65,536
bytes; vector counts are u32 at most 4096, checked against the total frame bound.

| Type / direction | Exact payload and state |
| --- | --- |
| 1 INIT, launcher → supervisor | token[16]; u64 remaining_startup_ms; u32 lifetime (0 independent, 1 parent-contained); u32 autoRestart (0/1); str daemon name; str canonical control path; str canonical log path; str absolute effective cwd; str command executable; u32 argc followed by argc str arguments including argv[0]; u32 envc followed by envc str `name=value` entries. Runtime takes a complete merged/sorted environment snapshot, preserving Windows drive-current-directory entries such as `=C:=...`; no process-global env mutation. Paths/name/command obey existing portable validation plus Windows path policy. argc is nonzero. |
| 2 READY, supervisor → launcher | u32 supervisor PID (2..INT_MAX); u32 lifetime matching INIT. Sent only after runtime validation, secure log open and managed-tree job creation succeed; no managed command has run. |
| 3 COMMIT, launcher → supervisor | token[16], exactly matching INIT. Single commit authorization; no startup data is reparsed from argv. |
| 4 ACK, supervisor → launcher | token[16]; u32 supervisor PID matching READY; u32 lifetime. Sent only after a matching protected v1 control record is published and re-opened/verified. |
| 5 ERROR, either direction before COMMIT | u32 stage; u32 domain; u32 native_code; u32 ownership_state, using the common error record below. No secret or arbitrary text. Receiver aborts. After COMMIT, errors/EOF instead trigger reconciliation; an error frame cannot authorize a retry. |

The launcher gives the whole transfer one monotonic positive finite deadline;
it sends only the remaining budget in INIT. The receiver starts its own deadline
on accepting INIT and never extends it per read. No unbounded bootstrap wait is
allowed. Before COMMIT, request-pipe EOF/broken-pipe means launcher loss because
only that launcher retains its write end. A runtime pending read remains active
while waiting; its close API cancels/drains it. Loss or expiry destroys the
managed job and exits the supervisor without running the command. An unresponsive
launcher is bounded by the same budget. The launcher aborts its temporary
kill-on-close containment if READY/validation fails.

After READY the launcher clears only its temporary job's KILL_ON_JOB_CLOSE,
then attempts COMMIT. **Once any COMMIT write is attempted**, failure is
indeterminate (partial delivery must not be assumed reversible). The receiver
requires the complete authenticated COMMIT before committing. The BTRC entry
then publishes the unchanged v1 record through DaemonControlFiles; runtime ACK
checks that record. Complete authenticated COMMIT is the final authorization:
after accepting it, request EOF is ignored as a launcher-liveness signal. A
verified published record gates managed execution; successful ACK delivery does
not. The runtime attempts ACK within the remaining bootstrap budget and reports
delivery separately, then drains/closes bootstrap I/O. A broken reply pipe or
lost ACK must not roll back a verified committed daemon.
On accepted COMMIT, later launcher loss does not kill an independent daemon;
parent-contained lifetime below still applies. ACK loss returns indeterminate
start and reconciles the token-authenticated record/liveness probe; never launch
a replacement automatically. Failure to publish or verify the record cleans the
owned job and only a record matching the exact token/PID/identity, then exits;
the launcher still reconciles instead of guessing. A replaced or tampered record
is never removed as though it were owned. A valid record alone is not liveness:
indeterminate start requires the existing token-bound challenge/acknowledgement
probe, with its deadline, before reporting a live daemon.

For transfer state 2, the launcher reconciles with Unix's two existing,
sequential budgets (`Daemon.btrc:121-125`) and starts no other. The record budget
of 2500 ms starts when `transfer` returns state 2: the launcher waits within it
for the control record to appear and then reads it once. The liveness budget of
2500 ms starts when that record is observed: the launcher performs exactly one
token-bound probe against it. It never launches another supervisor. A matching
response from the exact token-bound supervisor returns exactly
`ExecResult(0, "", "", "daemon start")`, the same value Unix returns. The
indeterminate transfer state then appears only in the native evidence of the
Windows fixture (its transfer-result record), never in the public result, so a
success neither fabricates an ACK nor differs from Unix. A record that does not
appear within its budget, no response, an exhausted liveness budget, a
mismatched record or supervisor loss returns 125 with the start-indeterminate
discriminator and message below. Record presence alone never produces success.
Closing the verified image owner does not terminate a committed supervisor
during either outcome.

### Token, containment and portable outcomes

Use **one 128-bit random token**, generated with BCryptGenRandom. INIT/COMMIT/ACK
carry its 16 raw bytes. The existing record is exactly UTF-8/ASCII
`btrc-daemon-v1\n<32 lowercase hex token>\n<decimal supervisor PID>\n`.
Stop file remains `<control>.<token>.stop`; probe and acknowledgement remain
`<control>.<token>.probe.<32-hex challenge>` and that path plus `.ack`. Their
contents stay `<token>\n`. A fresh probe challenge is not a second persistent
control token. No new record version, Unix migration or alternate control-pipe
protocol is introduced. PID is diagnostic, not permission to terminate; refuse
PIDs outside the existing parser range rather than truncate. Runtime wipes
bootstrap token storage after handoff; records retain the intended capability.

Ordinary Process jobs and the supervisor's managed-tree job set KILL_ON_JOB_CLOSE
but **neither BREAKAWAY_OK nor SILENT_BREAKAWAY_OK**. Ordinary Process never asks
for CREATE_BREAKAWAY_FROM_JOB. Only supervisor launch may try that creation flag
with DETACHED_PROCESS|CREATE_NEW_PROCESS_GROUP|CREATE_SUSPENDED. If the launcher
is outside a job, omit breakaway. If breakaway is refused before a process is
created, retry exactly once without it, still suspended and contained; never
retry an ambiguous creation. Before adding its temporary job, query the still-
suspended child with IsProcessInJob(child, NULL, ...): lifetime is 1 if any
ancestor job remains and 0 only if none remains. Successful breakaway can stop
at a restrictive ancestor and does not by itself prove independence. Query
failure terminates the suspended child and fails start. Then add the supervisor
to the temporary job before resume. Nested-job assignment failure aborts; no
uncontained child runs.

This fallback deliberately leaves the supervisor and managed descendants inside
all inherited parent jobs. After COMMIT it survives the launching *process*,
but not an enclosing job's termination or limits. Transfer exposes lifetime=1
for this case, retained in diagnostics/evidence; successful public start still
means a live authenticated supervisor, not immunity from host containment. With
a verified absence of enclosing jobs before temporary assignment, lifetime=0. The supervisor creates its
managed-tree job via the runtime prepare entry and starts each command suspended,
assigns that job before resume, and applies no further breakaway. Thus the
existing CX-P1-07 executor's non-breakaway kill-on-close job remains unchanged:
normal Daemon corpus start/stop succeeds inside it, and executor teardown kills
any escaped-by-PID descendant still in its outer job. MSIX may forbid even the
contained route; that is an unsafe-start refusal, never a weaker containment.
This bounded-lifetime adaptation must be approved and documented by CL-P2-01.

Windows default directory is `stateRoot/btrc/daemons`; files remain
`<name>.control` and `<name>.log`, cwd defaults to the caller's cwd, and restart
is false. Unix retains HOME/.btrc/daemons, then its existing TMPDIR/euid fallback;
no Unix default changes. Owner-only log creation/open is append-only, rejects
links/wrong owner/unsafe existing files, preserves existing contents and routes
both managed stdout/stderr to the held log handle; stdin is NUL. No implicit
rotation/truncation or logging of secret bootstrap content. Log growth is the
caller's retention responsibility, as on Unix; bounded in-memory I/O does not
promise a bounded on-disk log.

Keep `DaemonController.result` construction and current code/message pairs:
`ExecResult(code, "", message, "daemon start|stop|status")`. Existing-record start
is 1/`daemon control record already exists`; absent/unresponsive stop/status is
1/`daemon supervisor is not responding`; malformed paths/spec are 125/`unsafe
daemon specification`; unsafe log is 125/`unsafe daemon log file`; expired stop
is 124/`daemon did not confirm termination before the deadline`. Preserve all
other current DaemonController messages verbatim. Launch failure retains its
code with `failed to launch daemon supervisor`; missing control state and failed
liveness remain 125 with their current messages. After an indeterminate transfer,
successful token-bound reconciliation returns 0 as specified above; unresolved
reconciliation has the new outcome
125/`daemon start outcome is indeterminate; reconcile control state before retry`
plus an additive typed start-indeterminate discriminator approved under D27;
125 alone cannot tell a caller it is safe to retry. Match the existing launch,
record and liveness budgets (3000/2500/2500 ms) without multiplying them per
pipe operation. Native acceptance retains the 15-second corpus bound.

Stop uses the existing protected capability file, then runtime TerminateJobObject
for hard tree termination; no POSIX graceful-signal claim. The supervisor's own
exit closes its managed job with kill-on-close intact. Restart uses autoRestart
only after the previous owned tree is reaped, with the existing 100 ms delay;
service stop/probe requests while waiting. The public UnixShell compatibility
field is unused on Windows. Packaged autostart is opt-in; unpackaged Run/logon
registration remains a separate approved artifact, never an implicit service.

CX-P2-08's amended owned paths include the thin entry, the Daemon manifest
fragment, the corpus split (`tests/corpus/stdlib/Daemon.btrc`, the new
`tests/corpus/stdlib/DaemonPosix.btrc` and both `expected/` goldens), the
fake-launcher harness under `tests/native/daemon_windows/` and a `fragment:`
for `.github/ci/target-applicability.toml`; not runtime/compiler/runner
code. Acceptance: the portable `Daemon.btrc` passes on Linux, macOS and Windows,
and `DaemonPosix.btrc` on Linux and macOS, each through both frontends. Require
the same pair in CX-P1-07 bundles, missing/replaced/wrong-ABI or differently
signed images, two consumers sharing a directory, planted DLLs/PATH/cwd,
malformed and partial frames, launcher loss at every boundary, ACK
loss/reconciliation, contained fallback under the unchanged executor, and
teardown killing the whole outer tree. Independent lifetime needs a separate host
allowing breakaway. These are proposed acceptance changes, not claims of Windows
execution.

The unsupported rendering diagnostic remains:

```text
DaemonSpec.renderStartCommand is unavailable on Windows: the supervisor is a POSIX /bin/sh script; use DaemonController.start
```

## LocalApplicationChannel — row 5

Validate the supplied path using the Windows component policy and retain its
PrivateDirectory parent after owner/DACL checks. This pipe backend creates no
filesystem endpoint marker. If any existing file/directory/reparse object occupies
the requested logical leaf, server prepare returns PATH_CONFLICT and client
preflight returns SECURITY_REJECTED, without deleting it. An absent leaf proceeds
to pipe lookup: absent pipe is client UNAVAILABLE; it is not an early missing-file
failure, because a healthy Windows endpoint also has no marker. Map connect
access denial to SECURITY_REJECTED, deadline to TIMED_OUT, and remaining transport
errors to IO_FAILED. A disappeared/refused server is UNAVAILABLE only when no
identity/security violation was observed. These preserve Unix's nonendpoint
outcomes with an explicit absent-leaf adaptation. Derive a deterministic name
`\\.\pipe\btrc-lac-<SID>-<digest(volume,parent-file-id,leaf)>`, using the full
identity, canonical case policy and bounded collision-resistant digest. Namespace
hashing is routing, not authorization. Reject insecure parents with
INSECURE_PARENT. First-instance ERROR_ACCESS_DENIED/ERROR_PIPE_BUSY maps to PATH_CONFLICT
until a connection validates the existing pipe object's owner SID and server
process token as the current TokenUser. Only then return ALREADY_RUNNING. This
is same-user endpoint authentication, not proof of a particular product binary;
same-user code is the documented trust boundary. A missing/exiting process,
failed token query or mismatched owner remains PATH_CONFLICT. Never drop
exclusivity or trust an unauthenticated squatting endpoint.

The initial server uses FILE_FLAG_FIRST_PIPE_INSTANCE|PIPE_REJECT_REMOTE_CLIENTS,
explicit TokenUser owner, protected user-only DACL and nMaxInstances=maximumClients.
Later instances owned by that server omit FIRST_PIPE_INSTANCE, but re-verify each
instance's owner and protected DACL before accepting clients. Keep at least one
owned pipe instance alive throughout normal service: create/verify a successor
before closing the last prior instance, retaining the connected predecessor if
maximumClients temporarily leaves no slot. Admission waits or rejects at the
existing client bound; never drop the last instance to make space and open a
squatting window. Final shutdown alone closes the last instance; next start uses
FIRST_PIPE_INSTANCE and authenticates conflicts afresh. Preserve the
four-byte big-endian frame, empty payload, one reply, bounded bytes and one
monotonic connect/send/receive deadline. Overlapped poll is nonblocking; canceled
I/O is completed/drained before releasing OVERLAPPED storage, events or handles.

The client opens with SECURITY_SQOS_PRESENT|SECURITY_IDENTIFICATION and
READ_CONTROL. **Before its first write**, verify pipe-object owner SID, then the
server process token while holding the process handle. Query the connected
pipe's server PID again and require the retained process to remain live and match;
PID alone is diagnostic. A disappearing/reused process fails closed. **There is
no instance record, generation token or server-first hello for this channel.**
The first wire bytes remain the existing four-byte big-endian length. After
reading that bounded header the server impersonates the client, calls
OpenThreadToken(OpenAsSelf=TRUE), and compares TokenUser with EqualSid.
RevertToSelf before reading any product frame or executing a command; failure to
revert terminates the process immediately. No exception return may leave it
impersonating. Each newly connected pipe authenticates afresh; disconnect or
restart fails an outstanding request rather than replaying it into another
instance. No unauthorized peer reaches product dispatch. Daemon's protected
file-capability protocol is separate and supplies no channel wire extension.

Add an owned authenticated identity result with platform discriminator and copied
opaque SID bytes (R1 native token scoped through extraction; returned immutable
managed data created on its owning executor). Keep Unix peerUser(fd, uid_t*)
unchanged as a compatibility operation. This additive portable identity lands
atomically with both reference providers under D27. Never truncate SID into uid_t.
The unused AF_UNIX route retains the exact diagnostic:

```text
LocalPeerCredentials is unavailable on Windows: AF_UNIX sockets carry no peer credentials; use the named-pipe channel provider
```

## BackgroundJobs and worker pools — P3 jobs exit

Reuse the runtime's existing winpthreads start/join/mutex/condition bindings on
windows-gnu, with one NativeWorker envelope. Do not add a competing
_beginthreadex calling convention and lifetime model. MSVC remains refused
until its thread ABI is separately qualified. The Windows NativeWorker/Executor
runtime binding is new work, not evidence that the current Linux/macOS-only
native.bindings already select Windows. Preserve the existing bounds
(1–16 workers, 1–4096 outstanding slots, including completed-but-unpolled work),
acceptance ownership, cancellation token rules and owner-thread completion polling.
Rejected submissions retain nothing. A completed job is transferred exactly once
on the owner thread. Synchronize predicate checks and wakeups to avoid lost wakes.

Every worker enters through the runtime's checked foreign-thread boundary, catches
worker failures and retains its body until a successful join. Failed joins keep
ownership for a same-mode retry. Current executor `close(DRAIN/CANCEL_PENDING)`
blocks while joining; UI providers must arrange that off their event loop or use a
future explicitly approved asynchronous close API. This design does not pretend
the existing close is nonblocking. Reader-free runtime ProcessThreads uses a Toolhelp snapshot filtered
to the current PID, closes its handle and reports enumeration failure distinctly.

Native threads are separate from HostWorkerPools' process protocol. Unix pools
depend on forked retained state and wait4 usage accounting; CreateProcessW cannot
reproduce that state implicitly. Preserve Windows' current explicit inline-only
behavior until CL-P2-12 defines serialized compiler-worker startup, framed IPC,
crash isolation, resource accounting and cancellation. Request that design rather
than silently running a requested multiprocess pool on threads or claiming parallel
support from the BackgroundJobExecutor implementation.

## Requests to Claude

The following is the compiler-private C11 launch seam of CL-P2-02, as
implemented in `src/runtime/windows-win32/windows_os.h` (declarations) and `windows_os.c`.
SDK records stay inside the runtime source; this boundary exposes only
fixed-width values, buffers and an opaque owner. The record types end in `_t`,
the spelling btrc's analyzer admits for runtime-provided by-value types (as
`__btrc_thread_t`), and the string fields are `char *` so btrc assigns its
strings and raw arrays without casts; the runtime never writes through them.

```c
typedef struct __btrc_windows_launch_owner_t __btrc_windows_launch_owner_t;
typedef struct {
    char *executable_utf8;
    char **argv_utf8; size_t argc;
    char *cwd_utf8;
    char **environment_overrides_utf8; size_t override_count;
    char **environment_unsets_utf8; size_t unset_count;
    unsigned char *stdin_bytes; size_t stdin_size;
    uint32_t stdin_mode, stdout_mode, stderr_mode;
    size_t stdout_limit, stderr_limit;
} __btrc_windows_launch_options_t;
typedef struct {
    uint32_t stage, domain, native_code, ownership_state;
} __btrc_windows_launch_error_t;
typedef struct {
    uint32_t state, native_exit_code, has_exit_code, launch_failed;
    uint32_t timed_out, capture_exceeded, capture_failed;
    uint64_t stdout_bytes_seen, stderr_bytes_seen;
    size_t stdout_bytes_retained, stderr_bytes_retained;
} __btrc_windows_launch_result_t;
int __btrc_windows_launch(const __btrc_windows_launch_options_t *options,
    __btrc_windows_launch_owner_t **out, __btrc_windows_launch_error_t *error);
int __btrc_windows_launch_wait(__btrc_windows_launch_owner_t *launch,
    uint32_t wait_mode, uint64_t timeout_ms, __btrc_windows_launch_result_t *result,
    __btrc_windows_launch_error_t *error);
int __btrc_windows_launch_copy_output(__btrc_windows_launch_owner_t *launch,
    uint32_t stream, unsigned char *buffer, size_t capacity, size_t *written);
int __btrc_windows_launch_terminate(__btrc_windows_launch_owner_t *launch,
    uint32_t exit_code, __btrc_windows_launch_error_t *error);
int __btrc_windows_launch_close(__btrc_windows_launch_owner_t **launch,
    uint64_t timeout_ms, __btrc_windows_launch_error_t *error);
int __btrc_windows_quote_argv_utf8(char **argv, size_t argc,
    uint16_t *buffer, size_t capacity_units, size_t *required_units,
    __btrc_windows_launch_error_t *error);
```

Error stages are 1 validation, 2 UTF conversion, 3 allocation, 4 executable not
found, 5 executable refused (batch, non-PE, wrong machine or an execution
alias), 6 stdio setup, 7 attribute list, 8 job setup, 9 CreateProcessW, 10 job
assignment, 11 resume, 12 pipe I/O, 13 wait, 14 termination, 15 unsupported
host, 16 environment, 17 working directory and 18 buffer capacity; the
validation domain's `native_code` names the reason (2 invalid UTF-8, 3 a quote
in argv[0], 4 a command line over 32,767 units, 6 an environment entry, 7 a
drive-relative path, 8 a batch file, 9 not a PE image, 10 a machine the host
does not run, 11 an execution alias). The stdout and stderr pipes and the
stdin pipe are byte-mode named pipes whose parent ends are overlapped and whose
child ends are synchronous, each `FILE_FLAG_FIRST_PIPE_INSTANCE` with one
instance and `PIPE_REJECT_REMOTE_CLIENTS`, the client's process checked to be
the launcher's own; one thread waits on the child and every pending operation
under the one deadline.

Use `<stddef.h>`/`<stdint.h>`. Launch returns 0 on success, nonzero on failure,
sets `*out=NULL` before work, and copies all input storage before returning. A null
cwd inherits; overrides/unsets are merged into GetEnvironmentStringsW inside
the runtime. The portable validator must use Windows case/name rules rather than
POSIX env grammar/ANSI environ. argv includes argv[0]; embedded NUL and invalid
UTF-8 are rejected before native calls. Runtime obtains parent std handles itself,
substitutes NUL for absent handles, duplicates owned launch handles and deduplicates
the explicit inheritance list. Parent flags are never mutated.

Mode values match public enums: stdin 0=CHILD_STDIN_NULL,
1=CHILD_STDIN_INHERIT; nonempty stdin bytes are a separate input source and
cannot combine with INHERIT. Output 0=COLLECT, 1=STREAM, 2=COMBINE (stderr only),
3=SUPPRESS. Windows pipes differ from Unix's tmpfile input; concurrent producer
and consumers must preserve bounded memory, early-close and backpressure results.
Validate combinations before launch. Wait returns 0 for a valid result and nonzero
for API failure. Wait mode 0=poll, 1=finite deadline, 2=unbounded; timeout_ms is
used only in mode 1, where it must be positive and fit checked monotonic deadline
arithmetic. The duration type is uint64_t everywhere; finite values must fit checked
monotonic deadline arithmetic (including UINT32_MAX when representable).
No duration doubles as an unbounded sentinel. Result state
0=running, 1=exited, 2=timed-out, 3=capture-limit, 4=capture-I/O-failed.
A positive finite wait deadline that expires terminates and reaps the owned tree before
returning state 2; it is not a detachable wait timeout. The portable wrapper's
public timeout 0 maps to mode 2. Poll mode never terminates the tree; the same
finite deadline is retained across polling rather than reset on each call. State is stable after completion;
`has_exit_code` distinguishes no child exit.

Output stream 1=stdout and 2=stderr. Copy is allowed after terminal completion;
it reports required bytes in `written` on insufficient capacity, makes no partial
copy then, and never exceeds the configured retained bound. Byte-seen counters
include discarded bytes and saturate rather than wrap. Terminate is idempotent;
close accepts a null owner and has a bounded join that cancels pending pipe I/O.
It returns 0 and nulls the owner only after release; a failed/timed-out close
returns nonzero with error and retains ownership for safe drain/retry, never frees
live state. An attempted native handle close with uncertain failure retains a
poisoned owner, not a blind retry; the shared ownership_state contract below
distinguishes that from a live owner whose I/O has not drained.
Timeout/cancel/abandoned active operations terminate the owned job. On normal
completion, clear KILL_ON_JOB_CLOSE before closing the job so descendants may
survive as Unix permits; only classify normal completion after the required
output EOFs, under the same finite/unbounded wait policy above. Do not impose a
second drain timeout or kill successfully completed descendants. If the cleared-job policy fails, report cleanup failure
instead of a false successful close. One owner serializes wait/copy/close; only
the explicit atomic/native cancellation entry may race. Resource release waits
for all native I/O workers to quiesce. The quote helper counts the terminating UTF-16 NUL in
`required_units`; NULL/zero capacity queries size and insufficient space makes no
partial output. It never invokes a shell.

Error stages must distinguish validation, UTF conversion, allocation, stdio setup,
attribute list, job setup, CreateProcessW, job assignment, resume, pipe I/O, wait
and termination; preserve GetLastError where meaningful. The runtime owns enum
constants and generated declarations alongside these types, not separate library
copies of their numbers. The separate verified-image/transfer API and handshake
below are prerequisites, not an unassigned extra API. Ordinary active launch
abandonment retains kill-on-close safety, with normal completion's explicit
descendant policy above.

Required creation flags are EXTENDED_STARTUPINFO_PRESENT,
CREATE_UNICODE_ENVIRONMENT, CREATE_SUSPENDED and CREATE_NEW_PROCESS_GROUP;
CREATE_NO_WINDOW applies when there is no console. Detached supervisor transfer
has separate reviewed flags and lifetime, never an accidental ordinary-child
exception. Add runtime-origin rows for every type/function/constant and
non-_WIN32 unsupported definitions. A native-status accessor and launchFailed
flag are additive public contracts; code 127 alone is insufficient.

### Filesystem, roots, token and image C boundary

CL-P2-02's extended scope owns **all** entries in this table in the isolated
`src/runtime/windows-win32/windows_os.c` asset. Its generated runtime declarations in
`btrc_rt.h` expose opaque `__btrc_windows_file_owner`, `lock_owner`, `token_owner`,
`image_owner` and `launch_owner` tags, fixed-width values and caller buffers.
These proposed names are runtime-origin, not copied SDK declarations. There is
no second Win32Security.h owner: Daemon and Channel call this security boundary.
The `__btrc_windows_launch_error_t` record is also the shared filesystem/security/
image error carrier; no narrower Win32-only variant is used. Each `int` operation
returns zero for success and otherwise initializes that error
record `{stage, domain, native_code, ownership_state}` before any cleanup can
overwrite the original error. Domain distinguishes validation, Win32, NTSTATUS
and runtime refusal; a mapped Win32 category never replaces the raw NTSTATUS.

| Entry / inputs and outputs | Ownership, bounds and failure contract |
| --- | --- |
| `file_open_absolute(utf8, byte_count, kind, access, file_owner** out, error*)`; `file_open_relative(file_owner* parent, component_utf8, byte_count, kind, access, file_owner** out, error*)` | Borrow inputs for the call; initialize out to null. Parent remains owned by caller. Return one runtime owner on success; no raw HANDLE escapes. Relative open validates exactly one component and never retries by pathname. Stages distinguish UTF conversion, component validation, open, reparse check and identity check. |
| `file_duplicate(file_owner* source, file_owner** out, error*)`; `file_close(file_owner** owner, error*)` | DuplicateHandle gives an independent native ownership claim and wrapper; it never transfers source. Close null is success; successful close nulls owner exactly once. Pending I/O refuses close while preserving a live owner for drain/retry. If CloseHandle was attempted and fails, retain a poisoned wrapper/error, prohibit use/duplication and do not blindly retry an indeterminate native close. The runtime diagnoses uncertain cleanup rather than falsely reporting release. |
| `file_snapshot(file_owner*, snapshot_v2* out, error*)`; `stream_snapshot(FILE* borrowed, snapshot_v2* out, error*)` | Snapshot copies volume64/file-id128, signed times, size, kind and stable version fields. Stream snapshot borrows FILE and `_get_osfhandle` only under the caller's stream lifetime exclusion; it neither closes nor caches that HANDLE. Snapshot failure returns no partial identified value. |
| `directory_next(file_owner*, restart, char* utf8, size_t capacity, size_t* required_bytes, directory_entry* out, error*)` | Owner retains enumeration cursor/bounded native buffer. Capacity includes UTF-8 NUL; insufficient capacity copies nothing and does not advance the entry. End-of-directory is a distinct successful state. Names are not capabilities; relative reopen compares full identity. |
| `file_rename(file_owner* source, file_owner* destination_parent, component_utf8, byte_count, replace, mutation_result* out, error*)`; `file_dispose(file_owner*, mutation_result* out, error*)` | Borrow owners, retaining both claims on failure. No implicit close/transfer. Results distinguish not-committed, committed and indeterminate; unsupported POSIX semantics returns not-committed and never falls back to path operations. Error stage distinguishes capability refusal from native commit failure. |
| `file_read/file_write(file_owner*, uint64_t offset, buffer, capacity, size_t* transferred, error*)`; `file_flush(file_owner*, error*)` | Synchronous caller-buffer borrow only, checked offsets/counts and explicit partial-transfer count. No background retention of btrc buffers. Flush failure never claims durable commit. |
| `lock_acquire(file_owner*, wait, lock_owner** out, error*)`; `lock_release(lock_owner** owner, error*)` | Lock owner retains its own duplicated file handle; caller may close its original. No lock-owner duplication. Refused acquisition releases its temporary claim. Release first unlocks then closes; partial/failed cleanup retains explicit lock-vs-file state, never repeats a completed unlock. An uncertain native close poisons as above. |
| `token_current(token_owner** out, error*)`; `token_from_process(process_id, token_owner** out, error*)`; `token_from_impersonation(token_owner** out, error*)`; `token_copy_sid(token_owner*, bytes, capacity, required_bytes, error*)`; `token_close(token_owner** owner, error*)` | Own token/process handles until extraction/verification ends; copied SID bytes are immutable caller-owned output. Insufficient capacity copies nothing. Token close uses the same live/poisoned rules. TokenUser identity, not process ID or shim uid, authorizes. The channel still owns paired impersonate/RevertToSelf; token extraction failure must not bypass reversion. |
| `private_create/check(file_owner* parent_or_object, component_utf8, token_owner*, file_owner** out, error*)`; `pipe_check_peer_owner(pipe_native_borrow, token_owner*, error*)` | Runtime owns SDK security descriptors, ACL/SID temporary storage and allocator-matched release. Pipe HANDLE is a call-scoped borrow from the channel's checked owner, never retained or closed. Token/DACL decisions are shared with Daemon; no second SDK security owner. |
| `environment_copy(name_utf8, name_bytes, utf8, capacity, required_bytes, present, error*)`; `roots_resolve(roots_snapshot* out, error*)` | Read/GetEnvironmentVariableW through the runtime once per resolution; distinguish absent and present-empty. Windows name grammar and absolute-root validation are explicit. Roots snapshot is immutable owned data released with `roots_close`; caller copies UTF-8 fields with query/copy semantics. No SHGetKnownFolderPath fallback. |
| `roots_close(roots_snapshot** owner, error*)` | Null is success; immutable snapshot contains owned data only. Free it once and null the caller pointer; no process-global environment or borrowed pointer is released. |
| `process_thread_count(uint32_t* out, error*)` | Runtime owns and closes its Toolhelp snapshot before return. Enumeration failure is not a successful zero count. |

All UTF-8 inputs carry byte counts and reject embedded NUL/invalid encodings.
Runtime UTF-16 allocations count **code units including terminator**, check
multiplication/maximum bounds before allocating, and use strict conversion.
The quote helper above returns UTF-16 units; UTF-8 output helpers return bytes
including NUL. Null/zero-capacity queries report the required size and never
partially populate a caller buffer. Changing environment during a query/copy
is handled by an owned bounded snapshot, not an unbounded sizing retry.
Native record buffers never escape to btrc. Fixed enums/records and every selected
entry have one runtime manifest/generated declaration; non-Windows unsupported
implementations obey the same initialized-output/lifetime contract.

The supervisor-specific interface is proposed as follows. All entries are owned
by CL-P2-02, with generated SDK-free runtime declarations and non-Windows
unsupported definitions, split by consumer under the selection-unit rule: the
supervisor-side entries (`accept`, `copy_startup`, `prepare`,
`ready_wait_commit`, `ack`, `spawn_managed`, `poll_managed`,
`terminate_managed`, `close`) live in `windows_os.c`; the consumer-only
`image_verify`, `image_close` and `transfer` live in `windows_daemon_image.c`,
the only object that references `__btrc_windows_daemon_metadata` or BCrypt.
The leaf supervisor never selects `windows_daemon_image.c`. `daemon_startup` contains the existing
launch-options command, daemon name, canonical control/log paths and autoRestart;
its output/input modes are fixed by the Daemon policy above, not arbitrary extra
stdio mappings. String pointers are call-scoped UTF-8 borrows copied at transfer.

```c
typedef struct __btrc_windows_image_owner __btrc_windows_image_owner;
typedef struct __btrc_windows_supervisor_owner __btrc_windows_supervisor_owner;
typedef struct {
    __btrc_windows_launch_options_t command;
    const char *name_utf8, *control_path_utf8, *log_path_utf8;
    uint32_t auto_restart;
} __btrc_windows_daemon_startup;
typedef struct {
    uint32_t state; /* 0 confirmed, 1 failed-before-commit, 2 indeterminate */
    uint32_t supervisor_pid, lifetime; /* lifetime: 0 independent, 1 contained */
} __btrc_windows_transfer_result;
int __btrc_windows_supervisor_image_verify(
    __btrc_windows_image_owner **out, __btrc_windows_launch_error_t *error);
int __btrc_windows_supervisor_transfer(
    const __btrc_windows_image_owner *image,
    const __btrc_windows_daemon_startup *startup, const unsigned char token[16],
    uint64_t startup_timeout_ms, __btrc_windows_transfer_result *result,
    __btrc_windows_launch_error_t *error);
int __btrc_windows_supervisor_image_close(
    __btrc_windows_image_owner **image, __btrc_windows_launch_error_t *error);
int __btrc_windows_supervisor_accept(uint64_t startup_timeout_ms,
    __btrc_windows_supervisor_owner **out, __btrc_windows_launch_error_t *error);
int __btrc_windows_supervisor_copy_startup(
    __btrc_windows_supervisor_owner *owner, unsigned char *buffer,
    size_t capacity, size_t *required_bytes, __btrc_windows_launch_error_t *error);
int __btrc_windows_supervisor_prepare(__btrc_windows_supervisor_owner *owner,
    __btrc_windows_launch_error_t *error);
int __btrc_windows_supervisor_ready_wait_commit(
    __btrc_windows_supervisor_owner *owner, __btrc_windows_launch_error_t *error);
int __btrc_windows_supervisor_ack(__btrc_windows_supervisor_owner *owner,
    uint32_t *ack_delivered,
    __btrc_windows_launch_error_t *error);
int __btrc_windows_supervisor_spawn_managed(
    __btrc_windows_supervisor_owner *owner, __btrc_windows_launch_error_t *error);
int __btrc_windows_supervisor_poll_managed(
    __btrc_windows_supervisor_owner *owner, uint32_t *running,
    uint32_t *native_exit_code, __btrc_windows_launch_error_t *error);
int __btrc_windows_supervisor_terminate_managed(
    __btrc_windows_supervisor_owner *owner, uint32_t exit_code,
    __btrc_windows_launch_error_t *error);
int __btrc_windows_supervisor_close(__btrc_windows_supervisor_owner **owner,
    uint64_t timeout_ms, __btrc_windows_launch_error_t *error);
```

Zero means successful operation; every output initializes before work. Transfer
borrows the verified image through the handshake and never accepts an executable
override for that image. Its command executable is the *managed command*, resolved
under Process policy. Result state is meaningful even on error: any attempted
COMMIT write sets state 2 until confirmed ACK plus protected-record verification;
no caller infers retry safety from a nonzero return alone. Image close releases
verification handles only, never the committed supervisor. Image verification
reads the required generated metadata symbol described above, including ABI;
callers cannot substitute a hash, protocol or image path.

**Launcher-side fault build (round-5 D(b)).** The launcher-side outcomes that
need a precise protocol point are reached through a test-only fault build of
the `windows_daemon_image.c` object, never of the supervisor. It is selected by
the reserved define `BTRC_RUNTIME_DAEMON_FAULT_POINT`, which only the
`daemon_windows` fixture driver passes when it compiles that object for a fault
consumer: it is never reachable from the runtime manifest, a manifest-derived
link plan, a package `native.defines`, a cache key of a production build or the
environment. Its values name exactly these points inside `transfer`:

1. `commit-then-exit`: after a complete COMMIT write, terminate the launcher;
2. `partial-commit`: write fewer than the 32 bytes of the COMMIT frame (its
   16-byte header and 16-byte token), then fail;
3. `kill-before-commit`: terminate the supervisor before COMMIT completes;
4. `drop-ack`: receive and discard the ACK (optionally terminating the
   supervisor first, `drop-ack-kill`), then report ACK loss.

Because the consumer's digest is never embedded in the supervisor (above), a
fault-built consumer keeps the production supervisor and its production
metadata pair intact. A check over every production object (each Windows
`windows_daemon_image.o` and every linked consumer the builder produces) asserts
that no fault-point string or symbol is present. The replaced-record case
(publication then replacement before `ack`'s reopen) belongs to `CL-P2-02`'s own
runtime fixture: a C-harness supervisor that calls `accept`, `ready_wait_commit`,
publishes, replaces the record and then calls `ack`, which must refuse.

`accept` parses the reserved invocation, validates and clears inherit flags,
owns both bootstrap ends and a complete validated INIT buffer, and sets a deadline
to the smaller of its positive maximum and INIT's remaining budget. On failure
it closes everything it acquired. `copy_startup` query/copy returns the exact
canonical INIT payload above (including token) to the owned BTRC parser; it makes
no partial copy and reports bytes, not a native struct. The BTRC policy owns and
scrubs its copy. This is enough to use existing record/path policy without SDK
imports. `prepare` creates the unnamed managed-tree job with no breakaway
flags, sets kill-on-close, and opens the secure append log; the runtime retains
all three. `ready_wait_commit` sends READY and monitors the sole request writer via pending
read/EOF/deadline until complete authenticated COMMIT; it never starts user code.
On precommit failure it aborts the job and signals its caller to exit.

After that call succeeds, BTRC policy publishes the v1 record. `ack` initializes
`ack_delivered` to zero, reopens/verifies the protected record's token/PID/identity
and records verified-publication state before attempting ACK. A record failure
returns nonzero and leaves spawn forbidden. After successful verification, ACK
delivery failure or expiry returns zero with `ack_delivered=0`; successful
delivery sets it to one. Both paths cancel/drain, close and scrub bootstrap
storage. Cleanup failure still returns a poisoned-owner error and forbids spawn;
it is not treated as ordinary ACK loss. No acknowledgement is sent for an
unverified record. `spawn_managed` requires committed+verified-publication state
and complete bootstrap cleanup, irrespective of delivery, creates suspended,
assigns the retained managed job and only then resumes. It refuses an active
previous tree. `poll_managed` is nonblocking; running remains true while any
managed descendant remains, and exit code becomes valid only after the tree is
reaped. `terminate_managed` idempotently terminates that job; policy polls while
servicing capabilities. A restart recreates an empty owned job after complete
cleanup, never reuses a terminated job with live members. `close` terminates any
active tree, cancels/drains bootstrap I/O, closes log/job/process handles and
scrubs memory. It nulls the owner only on complete release; live/poisoned failure
uses the common ownership/error rules and forbids freeing live state. The thin
entry must exit after an unrecoverable close so kernel process teardown closes
its retained job. No raw process/job/stdio HANDLE crosses into BTRC.

```text
REQUEST(CL-P2-02): Extend the sole reader-free runtime owner and replace the pasted-helper boundary with two isolated, separately selected runtime objects: windows_os.c and the consumer-only windows_daemon_image.c.
Repro: WindowsMain has no SDK reader; closure bindings break bootstrap. Pasted SDK includes also leak near/far/IN/OUT/DELETE into emitted user C. One object holding both the metadata reference and every other helper cannot link the leaf supervisor, a non-Daemon program or WindowsMain btrcc (round-5 C, reproduced with zig 0.16.0's lld-link on x64 and ARM64).
Expected / actual: In windows_os.c, own the launcher's process/job/pipe HANDLEs and the supervisor side of the version-1 bootstrap wire (accept/copy_startup/prepare/ready-wait-commit/ack/spawn/poll/terminate/close), launcher EOF/deadline handling, single-token v1 record checks, nested-job fallback, host-machine PE admission, common spawn-lock integration, the console-control trampoline and its session storage (exactly one definition), roots_close and the launch/filesystem/IO/roots/token/thread C seams above; kernel32 (then ntdll and advapi32) only, no BCrypt and no metadata reference. In windows_daemon_image.c, own image_verify/image_close/transfer, BCrypt image hashing and the sole __btrc_windows_daemon_metadata reference; its row carries bcrypt and is selected by the retained Daemon-start trigger; it may call windows_os.c, never the reverse, and its non-Windows definitions reference no metadata. Supply SDK-free declaration sections, one [[external_objects]] manifest row per object with its libraries, generated catalogs and non-Windows unsupported definitions. The supervisor's stdin, stdout and stderr are three launcher-opened NUL handles, never copies of the launcher's own stdio or capture pipes; prepare rebinds CRT descriptors 1 and 2 to the log. Add the test-only launcher-side fault build of windows_daemon_image.c (BTRC_RUNTIME_DAEMON_FAULT_POINT: commit-then-exit, partial-commit, kill-before-commit, drop-ack[-kill]) that only the daemon_windows driver can select, with a check that production objects carry none of it, and the replaced-record C-harness supervisor case in this packet's own runtime fixture. Amend the packet's current process.c-only/_WIN32-only wording explicitly. D14, strict-C11 identifier-collision fixtures and owner cleanup cases are required.
Blocks: CX-P2-04/05/06/08/16 and CL-P2-27. Workaround: retain refusals until this seam and its linker prerequisite land.

REQUEST(CL-P1-11): Add the sibling-image and isolated-runtime-object builder prerequisites before Stage 26; CL-P2-19 preserves them in schema 6.
Repro: Today the package/link plan and runner build one executable; neither can produce or place the consumer-named sibling supervisor for an unpackaged Daemon corpus program.
Expected / actual: Paired package/plan writers declare target-filtered auxiliary executable source/basename/protocol, the runtime manifest's [[external_objects]] rows (windows_os.c with kernel32; windows_daemon_image.c with bcrypt, selected only by the retained Daemon-start classification that also triggers the auxiliary declaration and the metadata object), and package native.system-libraries. Each object is selected per row and linked whole; no builder relies on /OPT:REF, --gc-sections or archive member selection. Extend native_plan, Makefile, runner.py, bootstrap_harness and bundle metadata/verification; arrange workflow adoption through the integrator. Package the sibling beside every Windows Daemon consumer in isolated corpus output and relocatable/MSIX bundles. Bind final post-signing whole-file SHA-256/ABI/protocol in the required generated data-only C metadata object described above, with strong-symbol missing-object link failure and retained-capability tests, and the selection-unit link tests (leaf supervisor, filesystem-only program and WindowsMain btrcc without metadata, bcrypt or a bcrypt.dll import; Daemon-start consumer failing without and linking with its metadata object; Daemon-importing non-start consumer like the non-Daemon programs) through both frontends on x64 and ARM64. Exclude the auxiliary entry from ordinary stdlib imports, symbol/lock generation and LSP library indexing through shared manifest classification, landed as a paired compiler change with a both-frontend negative-import test. Enforce the system32-only dependent-loader flag and static non-system dependencies, and derive the companion name from the complete primary basename; the runtime appends the metadata's stored basename. No PATH lookup or pre-main compiler hook. No fixture-only auxiliary declaration or metadata rebinding is needed: the deterministic Daemon cases use the whole-process debug freeze, the launcher-side fault object and the fake-launcher harness instead.
Blocks: CX-P2-08's unpackaged and bundled acceptance, runtime-object linking, CL-P2-27. Workaround: no shell supervisor or unverified loose image.

REQUEST(CL-P2-01): Amend CX-P2-08's dependency, owned paths and acceptance around the selected sibling mechanism and the corpus split.
Expected / actual: Dependencies are the CL-P1-11 auxiliary-image builder/bundle change and CL-P2-02 verified-image/transfer/shared-security seam. Explicitly assign to CX-P2-08: src/stdlib/System/Daemon/Windows/DaemonSupervisorMain.btrc, the Daemon manifest fragment, tests/corpus/stdlib/Daemon.btrc, the new tests/corpus/stdlib/DaemonPosix.btrc, tests/corpus/stdlib/expected/Daemon.stdout and the new tests/corpus/stdlib/expected/DaemonPosix.stdout, the fake-launcher C harness under tests/native/daemon_windows/, and a fragment (not held) for .github/ci/target-applicability.toml. That manifest is the POSIX selection mechanism: its fragment marks DaemonPosix.btrc restricted on the Windows rows (and the mobile rows), citing the "Portable Daemon corpus" section, and drops the Windows missing rows for stdlib/Daemon.btrc when the provider lands; no new BTRC_TEST_REQUIRES name is added. Runtime/compiler/runner remain Claude-owned. Replace step 3 and the acceptance line with: the portable Daemon.btrc passes on Linux, macOS and Windows, and DaemonPosix.btrc on Linux and macOS, both through both frontends, under the 15-second corpus bound; plus the CX-P1-07 supplied-image bundle, image/DLL planting, missing/replaced/post-signing/ABI and rename cases, every bootstrap failure/loss boundary, unchanged single-token records and the contained fallback under the unchanged non-breakaway Windows executor. Amend the mandatory CREATE_BREAKAWAY_FROM_JOB step; both independent and parent-contained lifetimes need explicit evidence. Repoint CX-P2-08 and CX-P2-16 DACL prerequisites from CX-P2-05 to CL-P2-02.
Blocks: Implementable Daemon/channel packets. Workaround: documentation only until prerequisites land.

REQUEST(CL-P1-14): Add explicit root-manifest private-provider parity, not only group manifests.
Expected / actual: packages.py and Packages.btrc resolve IOFileSnapshotProvider and ProcessHostProvider from the root btrc.toml identically on all 11 rows; positive/overlap/missing-row/cache tests precede their configuration.
Blocks: Root IO/Process provider selection. Workaround: do not configure an uncovered root seam.

REQUEST(CL-P2-27): Land compiler-import provider selection with complete 11-row coverage and native Windows bootstrap.
Expected / actual: Byte-identical BtrccMain/MacOSMain on the post-identity baseline; reviewed WindowsMain changes, explicit Windows targets, LOCALAPPDATA roots and reserved namespaces identical to btrcpy, common protected owner/ACE policy and Python mkdir migration, owner-line approval and final derived symbols/lock. Name Driver.sync, FePackageFileStore/FeStagedFile (including discard of failed .btrc-package-* stages) and SourceIo identity as migrations required before claiming btrcc -o on Windows; stdout-only bootstrap is not that claim. Keep unmigrated paths fail-closed. CL-P1-09/10/14/15 and the runtime/link dependencies remain prerequisites.
Blocks: Compiler-import provider delivery and later -o support. Workaround: native stdout bootstrap stays distinct from compiler-output-file qualification.

REQUEST(CL-P2-01): Assign and own the D27 portable identity/error/status/environment landing scope before Windows exact handles.
Expected / actual: >=192-bit identity, cacheToken v2, signed timestamps; Windows legacy constructor/fromStatus explicitly unidentified; stable mode mask and Windows ChangeTime-excluding hydration policy above; additive native error domain, peer SID identity, native exit/launchFailed and indeterminate Daemon start; Windows env grammar. Land atomically with Linux/macOS reference providers and all-host C diffs/bootstrap before CL-P2-27's baseline. Assign a numbered implementation packet on approval; no unnamed owner may start these contract edits.
Blocks: Safe identity/launch. Workaround: unidentified cannot compare equal; ReFS/Dev Drive exact support is restricted until qualification.

REQUEST(CL-P2-01): Assign corrected SDK/opaque-HANDLE qualification to the native-interop owner before reader-bound providers.
Expected / actual: Record the R1 NULL/INVALID_HANDLE_VALUE and BOOL-release policy or descriptor-owner exception; amend the receiving packet with Requests.json ownership and both GNU corrected include-recipe runs. Keep the failed earlier 89/90 probe withdrawn. This docs-only packet cannot claim or commit that code fixture outside its ownership.
Blocks: Terminal/Daemon/channel bindings. Workaround: missing qualified SDK semantics fail closed.

REQUEST(CL-P2-01): Record adaptation choices and packet amendments before implementation.
Expected / actual: Q4–Q6, packaged-only autostart/hard-stop/file-capability Daemon, the supervisor-rename restriction, redirected password parity, the Terminal Ctrl-C contract (head-of-list trampoline per prompt; the console's own abort as an interruption; return ordered after the handler chain; and, in platform-adaptations.md Windows row 2, the one residual: with no trampoline arrival within 500 ms, "" returns without replay ordering), name-surrogate/mount refusal, exact component grammar, environment-root replacement for row 7, same-user channel authentication with unchanged framing, full target/refusal matrix and mobile N labels. CX-P2-15 owns new mobile ProcessThreads/worker bindings and the reviewed Android HostWorkerPools inventory restriction. Approval remains pending, not inferred from docs CI.
Blocks: Contract approval. Workaround: all choices remain proposals.

REQUEST(CL-P2-14): Own wide fopen/getenv/environ/argv consumers and retire each shim only after migration.
Expected / actual: Driver.sync, package staging/discard and SourceIo use native identified snapshots before their unsafe CRT paths reopen. Re-extract availability tables and obtain zero-warning WindowsMain transpiles; retain shims for unmigrated users. Non-ASCII compiler-host acceptance belongs to Stage 27.
Blocks: Shim retirement and full Unicode-host/output-file claims. Workaround: retain explicit unsupported paths.

REQUEST(CL-P2-11): Distinguish Stage-26 cross-compilation from Stage-27 Windows-host SDK compilation.
Expected / actual: Until the Windows-built reader and btrcpy reader launcher land, CX-P1-07 reader-bound provider suites consume both-frontends Linux-built bundles. Native Windows-host compilation of Terminal/Daemon/Channel is unavailable; do not make missing Windows SDK a test failure for a prebuilt-bundle job.
Blocks: Native Windows-host header imports. Workaround: qualified cross-build then native execution, reported separately.

REQUEST(CL-P2-12): Define serialized compiler-process workers; preserve inline-only Windows pools meanwhile.
Expected / actual: Explicit startup/IPC/crash/resource-accounting design; native threads do not implement forked retained state.
Blocks: Windows multiprocess pools. Workaround: documented inline-only behavior.

REQUEST(CL-P2-01): Assign the capability acceptance plan to CX-P1-07 and the qualification registry changes to CL-P1-19.
Expected / actual: Amend those packets: CX-P1-07 provisions console, UNC, second-account and package cases plus optional ReFS/CfAPI/WOF fixtures; CL-P1-19 adds windows-arm64 RUNNERS/capability and per-runner ledger integration in its owned-scope extension. Integrator owns all workflow installation under the user's prohibition. Approve the explicit support/refusal tiers below, rather than silently dropping unsupported filesystem cells. A numbered follow-up is required if these named owners cannot accept the extension.
Blocks: Native evidence coverage and full ARM64/filesystem qualification. Workaround: no native or optional-filesystem support claim from Linux cross-builds.
```

Compat retirement candidates are the `fchmod`, `fcntl`, `pread`, `O_NOFOLLOW` and
`O_DIRECTORY` unsupported routes after native file/lock/handle migration; uid/euid
sentinels after every identity decision uses token SIDs; and `lstat`/`unlink`,
`mkdir`, `realpath`, `mkdtemp`, environment and time shims only after their actual
remaining consumers migrate. `O_CLOEXEC`'s noninheritance mapping remains necessary
for UCRT descriptor consumers. Empty process/terminal/socket include overlays
remain until reachability audits show they are unused. Inventory every caller;
bootstrap/runtime internals and public product providers need not migrate together.

## Exit tests and evidence

These are proposed test owners and fixtures for implementation packets. This
docs-only packet adds no skip rules and claims no Windows execution. Each driver
must run both Python and self-hosted frontend variants where compilation applies;
the existing skip-ledger format records explicit runner/target/capability reasons.
Linux may skip native Windows execution with an approved platform rule, but must
still exercise provider filtering, reader selection and negative imports. On a
declared native Windows execution host, a missing bundled image/helper/provider
is a failure. Before CL-P2-11, reader-bound suites compile on Linux through both
frontends and execute the verified bundle through CX-P1-07's windows-native
executor; do not require an unavailable SDK reader on that execution host.
Native Windows-host compilation remains unavailable until CL-P2-11. After that
qualification, missing declared SDK/reader is a compile-job failure. ARM64
qualification requires a native ARM64 host; emulation is separate evidence.

| Exit / proposed Python driver | Proposed `tests/native/` fixture | Required cases and skip boundary |
| --- | --- | --- |
| Provider selection: extend `test_target_provider_matrix.py`; native binding qualification: `test_windows_os_service_imports.py` | `os_services_windows/` | Both GNU targets, both frontends, SDK function and record selection, zero foreign SDK reads for unrelated targets, reader-free root Process/IO imports on all 11 rows, corrected SDK recipe only for non-closure bindings, absent runtime capability gives an explicit refusal. Cross-target checks run on Linux; linking/runtime evidence is separate. |
| Exact filesystem: `test_windows_filesystem_handles.py` | `filesystem_windows/` | Repeated ancestor-junction swap during walk/delete, final symlink/name-surrogate/mount refusal; cloud placeholder (CfAPI provider) hydrate-during-read and WOF reopen identity; ADS/device/trailing-dot/lock-case grammar; ReFS full identity; DACL denial and inherited broad ACL rejection, stale/reused handles, >4-GiB snapshots, long/UNC/non-ASCII paths, deterministic bounded traversal, concurrent mutation. Native-host rule only; UNC share provisioning is an explicit capability requirement, never silently omitted. |
| Replacement/locks: `test_windows_filesystem_atomic.py` | `filesystem_atomic_windows/` | Kill writer before/after replace, old-or-new content, flush failure, permission failure, file identity preservation expectations; two-process LockFileEx contention, wait/nonwait, ordinary I/O conflict, crash release and cleanup. Report filesystem type and durability limits. |
| Roots and stream snapshot: `test_windows_application_directories.py` | `application_directories_windows/` | Drive/UNC validation occurs before portable facade construction, wide LOCALAPPDATA roots, empty/unset/relative refusal and BTRC_STATE_DIR parity between both frontends, packaged/unpackaged identity, override validation, owner DACL, borrowed-handle lifetime. MSIX cases require a separately declared packaged runner capability. |
| Launch: `test_windows_launch_seam.py` (CL-P2-02 owner), `test_windows_process.py` | `windows_launch/` (existing packet name), `process_windows/` | Batch/.cmd/non-PE refusal, planted-cwd executable, child PATH override/empty/unset/empty-component policy and malformed PE validation, argv[0] quote and UTF-16 length bounds; empty/space/quote/backslash/trailing-backslash/non-BMP argv, environment case/removal, cwd, missing executable vs child exit 127, high-bit exit, explicit stdio inheritance and no leaked handles, concurrent stdout/stderr, stdin backpressure, bounds, timeout killing a three-level tree, descendant-held pipe with no deadline (test helper eventually closes) and finite deadline/124, UINT32_MAX as finite wait, suspended assignment failure. Unsupported foreground, exact descriptor launch and UnixShell diagnostics. |
| Terminal: `test_windows_terminal.py` | `terminal_windows/` | Real console Unicode and password echo/mode restoration on success, overflow, Ctrl-C, read failure; redirected ordinary/password input matches Unix bounded behavior after the adaptation decision; no secret in logs. Console cases need an explicit interactive-console host, not a headless runner skip disguised as green. |
| Daemon: `test_windows_daemon.py` | `daemon_windows/` | Supplied sibling in unpackaged corpus and relocated bundle through both frontends; planted PATH/cwd, missing/replaced/hash/ABI/protocol-mismatched image, consumer rename (start still works) and supervisor rename (start fails closed), and READY/COMMIT/ACK failures; start/status/stop/restart, duplicate start, stale PID/token, protected record/log, launcher exit, supervisor crash, denied breakaway, tree cleanup on deadline, opt-in autostart and packaged restrictions. The supervisor-side protocol cases (launcher killed after a complete COMMIT with its reply reader closed first, an incomplete COMMIT, malformed and partial frames) use `CX-P2-08`'s **fake-launcher C harness** in `daemon_windows/`, which speaks the exact wire format against the real production supervisor (any same-user launcher is admitted, so it needs no runtime hook). The launcher-side cases use `CL-P2-02`'s fault-built `windows_daemon_image.c`, and the frozen-supervisor cases the debug freeze below. Separate package capability rule; core native lifecycle never skipped on a qualified Windows host. |
| Channel: `test_windows_local_application_channel.py` | `local_application_channel_windows/` | First-instance exclusivity plus multiple owned listening instances, remote rejection, same-user success, other-user SID rejection, impersonation restoration on every error, server owner/token authentication/PID reuse, disconnect/restart refusal without replay, unchanged exact wire bytes (no hello), empty/malformed/oversize/partial frames, slow peers, cancellation and one deadline, bounded nonblocking poll. Cross-user identity requires a provisioned second account and an explicit runner capability. |
| Jobs: `test_windows_background_jobs.py` | `background_jobs_windows/` | Worker/pending bounds, rejected ownership, one completion, owner-thread delivery, cancellation, lost-wakeup stress, DRAIN/CANCEL_PENDING, failed-join retry, foreign-thread exceptions and teardown leaks, thread count accuracy. Native Windows x64 and ARM64 required. |
| Process pools: `test_windows_worker_pools.py` | `worker_pools_windows/` | Inline-only refusal before CL-P2-12; after it lands, serialized startup, framing, crash isolation, resource accounting and cancellation. Do not mark multiprocess parity complete from thread tests. |

Round-4 regression cases are required members of those rows:

- Filesystem: two-process nonblocking lock contention returns
  FS_RESOURCE_EXHAUSTED; ordinary conflicting read/write returns FS_ACCESS_DENIED.
  Exercise both original wrong-kind NTSTATUS values before Win32 conversion.
  Preserve the existing portable FileSystem fixtures and their expected errors;
  do not rewrite them to accommodate a lossy provider mapping. Pending overlapped
  acquisition is not an error classification; its storage survives until drain.
  The distinction follows [LockFileEx's acquisition behavior](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-lockfileex).
  `stdlib/AdvisoryFileLockReal.btrc` and `stdlib/PrivateDirectoryReal.btrc` are
  the preserved POSIX programs, unchanged. Their same-process second-handle
  contention cases (`AdvisoryFileLockReal.btrc:24-26` and the lease contention in
  `PrivateDirectoryReal.btrc:85`) are added to `filesystem_atomic_windows/`, and
  Windows lease contention keeps the Unix message literal
  `exclusive file lease is already held` (`FileSystemHandles.btrc:1543`), not a
  native-system message; advisory-lock contention keeps its kind
  (FS_RESOURCE_EXHAUSTED), which is what the Unix tests check.
- Terminal: a preinstalled handler returns TRUE after observing restored mode;
  the prompt returns empty after that handler has finished, its next invocation
  works, and repeated concurrent Ctrl-C delivery neither deadlocks nor accesses a
  detached session. A handler registered **after the first prompt**, once
  returning TRUE and once FALSE: on the next Ctrl-C it observes the restored mode
  (the head-of-list trampoline ran first), the prompt returns `""` after the
  handler finished (TRUE) or after the next handler in the chain returned (FALSE,
  with a TRUE-returning earlier handler installed so the process survives), and
  a third prompt works. Repeat after detaching and attaching to a console between
  prompts, reinstalling the application's handler after the table reset: the
  next prompt tolerates the missing trampoline, installs it once,
  restores mode before the application handler, and drains without a duplicate
  invocation. An abort the reader sees **before the trampoline is entered**:
  the fixture registers, inside the prompt, a test handler that holds
  the control thread until the runtime session's in-read flag has cleared on the
  console's aborted read, then returns FALSE (a registration the embedding
  contract excludes, used only to order the race without a timing sleep). The
  read is classified as an interruption, the trampoline then arrives within the
  500 ms bound, restoration happens once, `""` returns and no read is retried. A
  Ctrl-C injected before the first `ReadConsoleW` (cancelled flag set before
  in-read) is not lost. Separately run the default-handler case in a disposable
  process: verify restoration, then that the process terminated inside
  `promptPassword` (the code after the call never runs, observed through a
  marker it would write). Ctrl+Break gives the Ctrl+C outcomes. Do not
  unregister a waiting handler to satisfy cleanup, and do not count successful
  process termination as session-drain proof.
- Daemon: kill the launcher after complete COMMIT but before ACK; the verified
  daemon must answer its token-bound probe and execute exactly once. Test a
  dropped ACK with a living launcher, incomplete COMMIT, supervisor loss before
  and after record publication, and a replaced record between publication and
  verification. No automatic retry, unauthorized record removal or managed
  execution after failed record verification. Capture the launcher with stdin,
  stdout and stderr pipes: output EOFs and closure of the stdin reader must be
  observable promptly after its exit while the independent daemon remains alive.
  This proves the supervisor did not inherit the launcher's pipe endpoints. The
  same pipe-capturing case runs in the Unix Daemon corpus through both frontends
  (a parent with no deadline starts a daemon, exits, and its caller sees EOF and
  status 0 promptly), as a regression guard for the shared outcome; Unix already
  redirects `</dev/null >> log 2>&1`.
  With a living launcher and a dropped ACK, require exactly
  `ExecResult(0, "", "", "daemon start")` after the matching liveness response,
  with transfer state 2 recorded only in the fixture's native evidence.
  Kill the supervisor after publication but before that probe: require 125 and
  the start-indeterminate discriminator despite the record still being present.
  Both cases use the original record and liveness budgets and observe no
  replacement launch. The dropped-ACK, kill-after-publication, supervisor loss
  before publication and incomplete-COMMIT-from-the-launcher cases are reached
  through the launcher-side fault build above; the replaced-record case through
  `CL-P2-02`'s C-harness supervisor.
- Builder: both frontends reject a missing metadata object at link time; changing
  signed supervisor bytes invalidates the consumer metadata/cache; retained and
  dead Daemon-start cases emit exactly the required artifacts, and the
  selection-unit link tests under "Selection unit" pass on x64 and ARM64.
  Ordinary stdlib symbol/lock generation and LSP discovery must never treat the
  executable entry as an importable library main, and an explicit import of it is
  refused identically by both frontends.

### Portable Daemon corpus and adversarial host fixtures

`tests/corpus/stdlib/Daemon.btrc` currently mixes portable controller behavior with
`/bin/sh`, POSIX signals and SIGSTOP adversarial checks. It cannot be run unchanged
as a Windows portable acceptance case. CX-P2-08 must split it before advertising
that exit, in the paths `REQUEST(CL-P2-01)` assigns it: the portable cases stay in
`Daemon.btrc`, and only shell rendering, `ps`/`kill` probing, SIGSTOP/SIGCONT and
POSIX mode-bit cases move to the new `DaemonPosix.btrc` with its own golden.
`.github/ci/target-applicability.toml` is the POSIX selection mechanism:
`DaemonPosix.btrc` is `restricted` on the Windows rows (and on mobile rows),
citing this section, and the Windows `missing` rows for `stdlib/Daemon.btrc` are
dropped when the provider lands. No new `BTRC_TEST_REQUIRES` name is added.
Preserve every moved assertion and the existing timeout/error messages; never
skip the whole original test to obtain Windows green. Imported helpers are
discovered by `include_fixtures()` from their include/import references; no
separate fixture-registration list is maintained.

**Managed command.** Corpus programs run with no arguments, empty stdin and the
corpus deadline (`target_runner.py:1577-1580`), so no runner supplies a fixture
executable. The program chooses its managed command itself, at run time and
identically in both frontends: on POSIX the existing commands (`sleep 60`,
`true`, `echo`); on Windows (`#if defined(_WIN32)`) its own executable, `argv[0]`
made absolute, re-invoked with a `--daemon-fixture <mode>` child-probe argument
that the program handles before its test body. That image is a PE that tolerates
NUL stdin and needs no shell.

**Portable cases**, each asserted in `Daemon.btrc` against the shared golden on
every row:

- start, status, stop and restart;
- existing-record start = 1 with `daemon control record already exists`;
- inspect-only status and stop = 1 with no state hierarchy created, using a
  per-platform root override (`HOME` on Unix, `LOCALAPPDATA` on Windows);
- stale, forged and injected records not honoured and retained, with the
  unrelated process spawned through `ChildProcess`, never `UnixShell`;
- unsafe log and unsafe override directory = 125 with their messages;
- `DaemonControlProtocol` timeout 0 and −1 on its waits and probe;
- the pipe-capturing parent case (a parent with no deadline starts a daemon and
  exits; its caller sees EOF and status 0 promptly).

**Frozen supervisor (round-5 D(a)).** The Windows native daemon fixture freezes
the whole supervisor process instead of compiling a barrier into any image.
After `start` returns 0, one controller thread of the `daemon_windows` C harness
calls `DebugActiveProcess(supervisorPid)` and `DebugSetProcessKillOnExit(FALSE)`.
The same thread must receive the supervisor's `CREATE_PROCESS_DEBUG_EVENT`
through a bounded `WaitForDebugEvent` call and acknowledge the freeze to the
harness before it issues `stop`. Check the event's process ID and retain that
event without `ContinueDebugEvent` throughout the timeout assertions. An attach
failure, unexpected event or acknowledgement timeout fails fixture setup and
runs debugger cleanup; it cannot count as a stop-timeout pass. Cleanup closes
the event's image-file handle (`u.CreateProcessInfo.hFile`) as required by
[WaitForDebugEvent](https://learn.microsoft.com/en-us/windows/win32/api/debugapi/nf-debugapi-waitfordebugevent).

[Successful attachment precedes suspension and debug-event delivery](https://learn.microsoft.com/en-us/windows/win32/api/debugapi/nf-debugapi-debugactiveprocess),
so the return from `DebugActiveProcess` alone is insufficient. With the freeze
acknowledged and the process and managed tree still alive:

1. `stop` returns 124 with `daemon did not confirm termination before the deadline`
   within a bounded caller return, and the token-bound stop request file still
   exists;
2. a retry of `stop` returns 124 again, reusing that pending request (the reuse
   branch of `DaemonController.stop`), never 125 `unsafe daemon stop capability`;
3. the same controller thread calls `DebugActiveProcessStop`; the supervisor
   itself then honours the original request and removes both the record and the
   request file within the stop deadline, before any controller cleanup.

The paused-then-resumed case mirrors `Daemon.btrc:154-172`: after the same
acknowledged freeze, the caller issues `stop` with its ordinary deadline; the controller thread waits for
the stop request file to appear (an event, not a timing sleep), then calls
`DebugActiveProcessStop`, and `stop` returns 0 within its deadline. This
whole-process freeze is the documented debugger attach, distinct from the
forbidden suspension of individual threads (`SuspendThread` on chosen threads),
timing sleeps or a weakened timeout; it needs no variant image, fixture
auxiliary declaration or metadata rebinding, so the production supervisor and
its production metadata pair are the ones under test. It runs through both
frontends, as the POSIX analogue does through the corpus, and a separate
unfrozen production-supervisor lifecycle case remains. Both frontends run the
portable corpus within the existing 15-second per-program budget; POSIX and
Windows adversarial cases retain separate explicit evidence and denominators.

### Capability tiers and achievable outcomes

Freeze **required supported cases and explicit refusal cases** separately from
optional-filesystem positive qualification before the first run. Baseline Stage
26 support requires native Windows x64 NTFS, ordinary long/UNC operations,
launch/tree-kill, channel authentication and worker tests. UNC traversal/read
must pass on the provisioned share. An exact rename/delete on SMB or FAT/exFAT
without FILE_SUPPORTS_POSIX_UNLINK_RENAME must return the documented unsupported
outcome before mutation; that is a tested operation-level **restricted** inventory
cell, not a skipped positive test or a claim that all UNC operations work. A
filesystem reporting the capability must pass the exact mutation cases or the
qualification fails. Ordinary unsupported operations retain no weaker fallback.

| Capability / named provisioning owner | Qualifying outcome and missing-capability disposition |
| --- | --- |
| Native x64 NTFS, console, temporary UNC share and second account: CX-P1-07 | Required baseline. Provision with deterministic cleanup; missing capability or failed provisioning fails that qualifying job. CLI/stdin cases run independently of actual console cases. |
| Native ARM64: CX-P1-07; `RUNNERS`/ledger registration extension: CL-P1-19 | Same core cases through native ARM64 execution. Until registered/provisioned, ARM64 exit remains awaiting runner; x64 completion is reported separately and never closes both-GNU-target/W1 acceptance. |
| MSIX/startup task: CX-P1-07 packaged capability | Unpackaged core lifecycle may qualify independently. Packaged/autostart acceptance remains awaiting package capability until real permission and lifecycle cases pass; no silent unbounded skip. |
| ReFS/Dev Drive test volume: CX-P1-07 | Before the 192-bit carrier and positive native qualification, a ReFS exact-operation probe must return restricted with no mutation. Positive support cells stay missing/unqualified until the separately declared capability passes full identity/lock/rename cases. This does not block an explicitly NTFS-scoped result and cannot be called full filesystem parity. |
| CfAPI registered test sync root and WOF test volume/file: CX-P1-07 | Initial missing capability means corresponding non-surrogate-tag operations remain explicitly restricted. Qualified support requires provider registration/hydration and WOF identity cases, including unchanged content through hydration. A candidate advertising support must fail, not skip, when provisioning breaks. |
| SMB/FAT/exFAT mutation policy: CX-P1-07 fixture matrix | Assert supported exact semantics only when advertised and proved. Otherwise record per-operation restricted cells and assert no mutation. Volume-kind labels alone never authorize POSIX_SEMANTICS. |

CL-P2-01 must approve these scoped support/refusal inventory cells and amend the
provider packets' unconditional positive-test wording before delivery. Required
baseline cases cannot be moved into the optional tier to obtain green results.
A full-platform claim still waits for both target ABIs and every advertised
capability. Missing optional positive qualifications are named and retained in
the report, not subtracted from a purported full-support denominator.

Freeze denominators before the first qualifying run: 100 junction/rename-race
attempts per frontend/ABI, 100 launch/cleanup cycles (including 10 forced timeout
trees), 100 channel authentication/teardown cycles including 10 second-account
rejections, and 100 job-pool create/close cycles. Every individual semantic case
in the declared support/refusal tier runs at least once per supported
frontend/ABI; missing required cases are listed and fail that tier. Optional
positive qualification has a separate predeclared denominator and an explicit
pending status until provisioned; it cannot be reported as passed. Proposed budgets require CL-P2-01 approval.
Linux-devcontainer and macOS runners get exact Windows-native skip rules while
still running cross-target selector checks; windows has no core-native skip;
windows-arm64 is registered before ARM64 execution is claimed. Console, UNC,
second-account, MSIX, ReFS/Dev Drive, CfAPI and WOF rows get explicit
capability/provisioning records and the table's owners/outcomes; a required
hosted capability provisioning failure fails its qualifying job.

Every native exit reports target, OS, architecture, packaging, compiler/frontend,
SDK identity, pass/fail/skip counts and job/run ID. Both GNU targets must also
compile/link with strict C11 diagnostics; Windows x64 bootstrap plus actual ARM64
execution satisfy different W1 requirements. Leak/handle-count and adversarial
race tests need repeated runs under bounded deadlines, not timing-only sleeps.

## Review and deferred work

The corrected binding recipe and runtime route still require qualification;
provider code, linking, native execution, package permissions and performance are deferred to
implementation packets. CL-P2-01 review/PLAN approval remains pending. Open review
decisions include approval of the native-status accessor, NT operation coverage,
sibling image/build contract, READY/COMMIT transfer state and scoped capability
exits. Concrete choices above replace the earlier unspecified mechanisms; they
still need CL-P2-01 approval and implementation evidence, not owner polling.
UI folder-picker grants, Windows UI event-loop integration, process-pool bootstrap
and MSVC qualification belong to their named later owners. No adaptation approval,
inventory promotion or parity claim follows merely from this document's CI pass.

Revision 6 took these options where round 5 offered a choice, each the one its
verifier or reviewers recommended: for A(b), moving the trampoline to the head
of the list at every prompt start (the feasibility and parity reviewers'
choice), rather than an exclusion or an adaptation; for A(c), ordering the
return after the control thread's exit (feasibility option (a)) together with
head-of-list registration and a bounded wait for the trampoline after an abort,
which verifier A names as the combination that suffices, leaving one recorded
residual; for B(b), the managed command chosen inside the program per platform
(verifier B's first option), so the runner needs no change; for C(b), a
separate `windows_daemon_image.c` object row (verifier C's minimal change, over
per-helper defines or an archive); and for D, the whole-process debug freeze,
the launcher-side fault object and the fake-launcher harness (verifier D),
rather than fixture auxiliary images.
