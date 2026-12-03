import os
import subprocess
import sys
import textwrap
from pathlib import Path

from src.compiler.python.runtime.catalog import RuntimeHelperCatalog
from tests.harness.toolchains import C_COMPILE_TIMEOUT, RUN_TIMEOUT, TRANSPILE_TIMEOUT

ROOT = Path(__file__).resolve().parents[3]
PROCESS = ROOT / "src" / "stdlib" / "System" / "Process" / "Unix" / "ProcessHostProvider.btrc"
PROCESS_CHILD = ROOT / "src" / "stdlib" / "System" / "Process" / "ChildProcess.btrc"
PROCESS_COMMAND = ROOT / "src" / "stdlib" / "System" / "Process" / "Command.btrc"
HTTP_CLIENT = ROOT / "src" / "stdlib" / "Net" / "HTTP" / "HTTPClient.btrc"
HTTP_CURL_TRANSPORT = ROOT / "src" / "stdlib" / "Net" / "HTTP" / "HTTPCurlTransport.btrc"
FILESYSTEM = ROOT / "src" / "stdlib" / "System" / "FileSystem" / "FileSystem.btrc"
FILESYSTEM_POSIX = ROOT / "src" / "stdlib" / "System" / "FileSystem" / "Unix" / "PosixFileSystemProvider.btrc"
FILESYSTEM_WINDOWS = ROOT / "src" / "stdlib" / "System" / "FileSystem" / "Windows" / "Win32FileSystemProvider.btrc"
FILESYSTEM_WIN32_H = ROOT / "src" / "stdlib" / "System" / "FileSystem" / "Windows" / "Win32FileSystem.h"
FILESYSTEM_HANDLES = ROOT / "src" / "stdlib" / "System" / "FileSystem" / "FileSystemHandles.btrc"
PROCESS_HELPERS = {helper.name: helper for helper in RuntimeHelperCatalog().definitions_in_category("process")}
PROCESS_RUNTIME = "\n".join(helper.c_source for helper in PROCESS_HELPERS.values())


def test_child_branch_uses_only_precomputed_async_signal_safe_inputs() -> None:
    source = PROCESS.read_text()
    child = source.split("if (child == (pid_t)0) {", 1)[1]
    child = child.split("CStringArray.freeAll(execArguments);", 1)[0]

    for required in (
        "setpgid(",
        "dup2(",
        "closeDescriptorsForExec(",
        "chdir(",
        "execve(",
        "_exit(",
    ):
        assert required in child
    for forbidden in (
        "malloc(",
        "calloc(",
        "realloc(",
        "free(",
        "setenv(",
        "unsetenv(",
        "fprintf(",
        "Strings.",
        ".equals(",
    ):
        assert forbidden not in child


def test_process_descriptor_bound_is_computed_before_fork() -> None:
    source = PROCESS.read_text()
    parent = source.split("class ExecResult run", 1)[1]
    child = parent.split("if (child == (pid_t)0) {", 1)[1]

    assert "__btrc_descriptor_close_bound()" in source
    assert parent.index("descriptorCloseBound()") < parent.index("fork()")
    assert "closeDescriptorsForExec(descriptorBound)" in child


def test_descriptor_bound_covers_fds_above_a_lowered_soft_limit() -> None:
    assert "limit.rlim_max" in PROCESS_RUNTIME
    assert "limit.rlim_cur" not in PROCESS_RUNTIME
    assert "kern.maxfilesperproc" in PROCESS_RUNTIME
    assert "bound > (uintmax_t)1048576" in PROCESS_RUNTIME
    assert "defined(__FreeBSD__)" in PROCESS_RUNTIME
    assert "closefrom(3)" in PROCESS_RUNTIME
    assert "errno != EBADF" in PROCESS_RUNTIME


def test_close_fallback_does_not_retry_an_interrupted_descriptor(
    tmp_path: Path,
) -> None:
    helper = PROCESS_HELPERS["__btrc_close_descriptors_from"].c_source
    assert "while (closed != 0 && errno == EINTR)" not in helper
    assert "errno != EBADF" in helper

    harness = tmp_path / "close-eintr.c"
    harness.write_text(
        textwrap.dedent(
            f"""
            #include <errno.h>
            #include <fcntl.h>
            #include <stdarg.h>
            #include <stdint.h>
            #include <stdlib.h>
            #include <unistd.h>

            static int duplicate_source = -1;
            static int interrupted = 0;

            long fake_syscall(long number, ...) {{
                (void)number;
                errno = ENOSYS;
                return -1;
            }}

            static int fake_close(int descriptor) {{
                if (descriptor == 3 && !interrupted) {{
                    if (close(descriptor) != 0
                            || dup2(duplicate_source, descriptor) != descriptor) {{
                        return -1;
                    }}
                    interrupted = 1;
                    errno = EINTR;
                    return -1;
                }}
                return close(descriptor);
            }}

            #define syscall fake_syscall
            #define close fake_close
            {helper}
            #undef close
            #undef syscall

            int main(void) {{
                int initial = open("/dev/null", O_RDONLY);
                if (initial < 0) return 1;
                duplicate_source = fcntl(initial, F_DUPFD, 10);
                if (duplicate_source < 10) return 2;
                if (initial != 3) {{
                    if (dup2(initial, 3) != 3) return 3;
                    if (close(initial) != 0) return 4;
                }}
                int high = fcntl(duplicate_source, F_DUPFD, 12);
                if (high < 12 || high >= 32) return 5;

                int result = __btrc_close_descriptors_from(32);
                if (result == 0 || !interrupted) return 6;
                if (fcntl(3, F_GETFD) < 0) return 7;
                if (fcntl(high, F_GETFD) < 0) return 8;
                if (close(3) != 0 || close(high) != 0
                        || close(duplicate_source) != 0) return 9;
                return 0;
            }}
            """
        )
    )
    executable = tmp_path / "close-eintr"
    subprocess.run(
        [
            "cc",
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-pedantic-errors",
            str(harness),
            "-o",
            str(executable),
        ],
        check=True,
        timeout=30,
    )
    subprocess.run([str(executable)], check=True, timeout=10)


def test_foreground_children_take_the_terminal_from_precomputed_inputs() -> None:
    child_api = PROCESS_CHILD.read_text()
    source = PROCESS.read_text()
    run = source.split("class ExecResult run", 1)[1]
    child = run.split("if (child == (pid_t)0) {", 1)[1]
    child = child.split("bool signalRestoreFailed", 1)[0]

    assert "bool foreground = false" in child_api
    # The child branch may only use inputs resolved before fork().
    resolve = run.index("__btrc_controlling_terminal_descriptor()")
    fork = run.index("fork()", resolve)
    assert resolve < fork
    assert "__btrc_terminal_foreground_group(terminalDescriptor)" in run
    assert "__btrc_controlling_terminal_descriptor()" not in child
    normalized_child = " ".join(child.split())
    assert "__btrc_terminal_adopt_foreground(terminalDescriptor, getpid())" in normalized_child

    # posix_spawn offers no race-free handoff, so a foreground child never uses it.
    spawn = run.index("__btrc_posix_spawn_cloexec(")
    guard = run.rindex("terminalDescriptor < 0", 0, spawn)
    assert "usesProcessDescriptors && terminalDescriptor < 0" in run[guard - 40 : spawn]

    # Parent claims the group too, then hands the terminal back.
    parent = run.split("setpgid(child, child);", 1)[1]
    assert "__btrc_terminal_adopt_foreground(terminalDescriptor, child)" in parent
    reclaim = parent.index("terminalDescriptor, callerForegroundGroup")
    assert reclaim > parent.index("captureFailed || output.failed") - 400


def test_terminal_handoff_survives_sigttou_from_a_background_group(
    tmp_path: Path,
) -> None:
    helpers = "\n".join(
        PROCESS_HELPERS[name].c_source
        for name in (
            "__btrc_controlling_terminal_descriptor",
            "__btrc_terminal_foreground_group",
            "__btrc_terminal_adopt_foreground",
        )
    )
    assert "sigaction(SIGTTOU" in helpers
    assert "tcsetpgrp(descriptor, group)" in helpers

    harness = tmp_path / "terminal-handoff.c"
    harness.write_text(
        textwrap.dedent(
            f"""
            #define _XOPEN_SOURCE 700
            #define _DEFAULT_SOURCE
            #include <errno.h>
            #include <fcntl.h>
            #include <signal.h>
            #include <stddef.h>
            #include <stdlib.h>
            #include <string.h>
            #include <sys/ioctl.h>
            #include <sys/wait.h>
            #include <termios.h>
            #include <unistd.h>

            {helpers}

            /* Runs inside a fresh session on `slave`, whose process group starts
             * out as the terminal's foreground group. A child that moves itself
             * into its own group is therefore a background group, which is the
             * situation every spawned btrc child is in. */
            static int background_child_claims_terminal(int slave) {{
                pid_t child = fork();
                if (child < 0) return 20;
                if (child == 0) {{
                    if (setpgid(0, 0) != 0) _exit(21);
                    /* An unguarded tcsetpgrp here would raise SIGTTOU and stop
                     * this process; the helper must suppress that and proceed. */
                    if (__btrc_terminal_adopt_foreground(slave, getpid()) != 0)
                        _exit(22);
                    if (__btrc_terminal_foreground_group(slave) != getpgrp())
                        _exit(23);
                    _exit(0);
                }}
                int status = 0;
                /* WUNTRACED reports a SIGTTOU stop instead of hanging forever. */
                if (waitpid(child, &status, WUNTRACED) != child) return 24;
                if (WIFSTOPPED(status)) {{ kill(child, SIGKILL); return 25; }}
                if (!WIFEXITED(status)) return 26;
                return WEXITSTATUS(status);
            }}

            int main(void) {{
                int master = posix_openpt(O_RDWR | O_NOCTTY);
                if (master < 0 || grantpt(master) != 0 || unlockpt(master) != 0)
                    return 1;
                char* name = ptsname(master);
                if (name == NULL) return 2;

                pid_t session = fork();
                if (session < 0) return 3;
                if (session == 0) {{
                    if (setsid() < 0) _exit(10);
                    int slave = open(name, O_RDWR);
                    if (slave < 0) _exit(11);
                    if (ioctl(slave, TIOCSCTTY, 0) != 0) _exit(12);
                    if (dup2(slave, STDIN_FILENO) != STDIN_FILENO) _exit(13);
                    if (__btrc_controlling_terminal_descriptor() != STDIN_FILENO)
                        _exit(14);
                    _exit(background_child_claims_terminal(slave));
                }}
                int status = 0;
                if (waitpid(session, &status, 0) != session) return 4;
                if (!WIFEXITED(status)) return 5;
                return WEXITSTATUS(status);
            }}
            """
        )
    )
    executable = tmp_path / "terminal-handoff"
    subprocess.run(
        [
            "cc",
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-pedantic-errors",
            str(harness),
            "-o",
            str(executable),
        ],
        check=True,
        timeout=30,
    )
    subprocess.run([str(executable)], check=True, timeout=30)


def test_process_uses_platform_fast_paths_without_weakening_fallback() -> None:
    source = PROCESS.read_text()
    run = source.split("class ExecResult run", 1)[1]

    spawn = run.index("__btrc_posix_spawn_cloexec(")
    bound = run.index("descriptorCloseBound()", spawn)
    fork = run.index("fork()", bound)
    assert spawn < bound < fork
    assert "POSIX_SPAWN_CLOEXEC_DEFAULT" in PROCESS_RUNTIME
    assert "posix_spawn_file_actions_addinherit_np" in PROCESS_RUNTIME
    assert "posix_spawn_file_actions_addchdir_np" in PROCESS_RUNTIME
    assert "POSIX_SPAWN_SETPGROUP" in PROCESS_RUNTIME
    assert "SYS_close_range" in PROCESS_RUNTIME
    assert "__btrc_close_descriptors_from(bound)" in source


def test_descriptor_execution_uses_the_shared_child_engine() -> None:
    child_api = PROCESS_CHILD.read_text()
    source = PROCESS.read_text()
    run = source.split("class ExecResult run", 1)[1]

    assert "int executableDescriptor = -1" in child_api
    assert "executableDescriptor < 0" in run
    assert "F_DUPFD_CLOEXEC" in run
    assert "__btrc_validate_executable_descriptor(" in run
    assert "__btrc_close_descriptors_except(" in run
    assert "__btrc_exec_executable_descriptor(" in run
    assert "__btrc_exec_signal_guard_begin(" in run
    assert "__btrc_exec_signal_guard_child_end(" in run
    assert "__btrc_exec_signal_guard_parent_end(" in run

    assert "fexecve(descriptor, argv, envp)" in PROCESS_RUNTIME
    assert "fstat(descriptor, &status)" in PROCESS_RUNTIME
    assert "S_ISREG(status.st_mode)" in PROCESS_RUNTIME
    assert "pthread_sigmask(SIG_BLOCK" in PROCESS_RUNTIME
    assert "sigaction(signal_number" in PROCESS_RUNTIME
    assert "sigprocmask(SIG_SETMASK" in PROCESS_RUNTIME
    assert "errno = ENOTSUP" in PROCESS_RUNTIME
    assert "/tmp/btrc-exec" not in PROCESS_RUNTIME
    assert "mkdtemp" not in PROCESS_RUNTIME
    assert "flags & ~FD_CLOEXEC" not in PROCESS_RUNTIME


def test_child_descriptor_capabilities_are_leased_and_fail_closed() -> None:
    source = PROCESS.read_text()
    run = source.split("class ExecResult run", 1)[1]
    child = run.split("if (child == (pid_t)0) {", 1)[1]
    child = child.split("bool signalRestoreFailed", 1)[0]
    command_source = PROCESS_COMMAND.read_text()
    assert "class ChildDescriptorMapping" in command_source
    assert "int sourceDescriptor" in command_source
    assert "int childDescriptor" in command_source
    assert "Vector<ChildDescriptorMapping> descriptorMappings" in run
    assert "int workingDirectoryDescriptor = -1" in PROCESS_CHILD.read_text()
    assert "working directory path and descriptor cannot both be set" in PROCESS_CHILD.read_text()
    mappings = source.split("class int validateDescriptorMappings", 1)[1].split("\n\t}\n", 1)[0]
    assert "ProcessHostProvider.validateDescriptorMappings(" in run
    assert "duplicate child descriptor source" in mappings
    assert "duplicate child descriptor target" in mappings
    assert "conflicts with standard streams" in mappings
    assert "throw descriptorError" in mappings
    assert "F_DUPFD_CLOEXEC" in run
    assert "descriptorLeaseMinimum = maximumChildDescriptor + 1" in run
    assert "dup2(leasedMappingDescriptors[index]" in child
    assert "__btrc_enter_working_directory_descriptor(" in child
    assert "__btrc_close_descriptors_except_many(" in child
    assert "chdir(cwd)" in child
    assert "workingDirectoryDescriptor" not in child

    for helper in (
        "__btrc_process_descriptors_supported",
        "__btrc_validate_working_directory_descriptor",
        "__btrc_enter_working_directory_descriptor",
    ):
        assert helper in PROCESS_HELPERS
        assert helper in PROCESS_RUNTIME
    assert "S_ISDIR(status.st_mode)" in PROCESS_RUNTIME
    assert "return fchdir(descriptor)" in PROCESS_RUNTIME
    assert "errno = ENOTSUP" in PROCESS_RUNTIME
    assert "/proc/self/fd" not in source


def test_process_rejects_null_elements_and_conflicting_environment_edits() -> None:
    child_api = PROCESS_CHILD.read_text()
    source = PROCESS.read_text()
    validation = child_api.split("class void validateArguments", 1)[1].split("\n\t}\n", 1)[0]
    env_validation = source.split("class void validateEnvironment", 1)[1].split("class char** build", 1)[0]

    assert "argument == null" in validation
    assert "item == null" in env_validation
    assert "name == null" in env_validation
    assert "cannot be both set and unset" in env_validation
    outputs = child_api.split("class bool validOutputs", 1)[1].split("\n\t}\n", 1)[0]
    assert "stdout > COMMAND_OUTPUT_SUPPRESS" in outputs
    assert "stderr > COMMAND_OUTPUT_SUPPRESS" in outputs


def test_process_capture_has_no_named_reopen_path() -> None:
    source = PROCESS.read_text()
    assert "FD_CLOEXEC" in source
    assert "F_DUPFD_CLOEXEC" in source
    assert "moveOutsideStandardStreams" in source
    assert "openPipeFds(" in source
    assert "tmpfile()" not in source
    assert "ChildProcessInput" in source
    assert "POLLOUT" in source
    assert "mkstemp" not in source
    assert "tempPath" not in source
    assert "withRedirections" not in source


def test_child_executable_path_is_copied_from_the_environment() -> None:
    source = PROCESS.read_text()
    search = source.split("class string searchPath", 1)[1]
    search = search.split("class string resolve", 1)[0]
    assert 'Environment.get("PATH", "/usr/bin:/bin")' in search
    assert 'getenv("PATH")' not in search


def test_environment_snapshot_allocates_one_owned_copy_per_inherited_entry() -> None:
    source = PROCESS.read_text()
    build = source.split("class char** build", 1)[1]
    build = build.split("class ChildProcessArguments", 1)[0]
    assert "char* inherited = env[i];" in build
    assert "Strings.copy(env[i])" not in build
    assert "CStringArray.copyEntry(inherited)" in build


def test_http_client_is_direct_and_protocol_restricted() -> None:
    # HTTPClient and all HTTP providers have retired the curl subprocess transport.
    client = HTTP_CLIENT.read_text()
    assert "ChildProcess" not in client and "Library.System.Process" not in client
    assert "HTTPTransportProvider.request(" in client
    assert not HTTP_CURL_TRANSPORT.exists()
    for module in (ROOT / "src" / "stdlib" / "Net" / "HTTP").rglob("*.btrc"):
        text = module.read_text()
        assert "ChildProcess" not in text, module
        assert "Library.System.Process" not in text, module
        assert "UnixShell" not in text, module


def test_recursive_delete_is_descriptor_relative_and_nofollow() -> None:
    source = FILESYSTEM.read_text()
    posix = FILESYSTEM_POSIX.read_text()
    remove = source.split("class int removeRecursive(string path)", 1)[1].split("\n\tclass ", 1)[0]
    assert "FileSystemHostProvider.removeRecursivePath(path, parent, name, canonicalRoot)" in remove
    posix_remove = posix.split("class int removeRecursivePath(", 1)[1].split("\n\tclass ", 1)[0]
    assert "openDirectoryNoFollow(deletionParent)" in posix_remove
    assert "FileSystemHostProvider.removeTreeAt(parentDescriptor, name, null)" in posix_remove
    assert "O_NOFOLLOW" in posix

    # One removal owner serves FileSystem.removeRecursive and TemporaryDirectory.
    tree_owner = posix.split("class int removeTreeAt(", 1)[1].split("\n\t}\n", 1)[0]
    assert "AT_SYMLINK_NOFOLLOW" in tree_owner
    assert "O_NOFOLLOW" in tree_owner
    assert "__btrc_posix_dir_fdopen(" in tree_owner
    assert "fdopendir(" in (ROOT / "src/runtime/core/os.c").read_text()
    assert "unlinkat" in tree_owner
    assert "(mode_t)S_IWUSR | (mode_t)S_IXUSR" in tree_owner
    assert posix.count("AT_REMOVEDIR") == tree_owner.count("AT_REMOVEDIR") == 1
    assert "FileSystemHostProvider.removeTreeAt(parentDescriptor, name, openedSnapshot)" in posix
    assert "fdopendir" not in source


def test_windows_recursive_directory_delete_fails_closed() -> None:
    source = FILESYSTEM.read_text()
    remove = source.split("class int removeRecursive(string path)", 1)[1].split("\n\tclass ", 1)[0]
    assert "status.isMissing() ? 0 : -1" in remove
    assert "FileSystemHostProvider.removeRecursivePath(" in remove

    win_header = FILESYSTEM_WIN32_H.read_text()
    assert "btrcWinOpenAt(parentHandle," in win_header
    assert "btrcWinRemoveRecursiveAt(" in win_header
    assert "btrcWinRemoveRecursivePath(" in win_header

    status = source.split("class FileStatus", 1)[1].split("class DirectoryStream", 1)[0]
    assert "self.error = errOut" in status
    assert "self.linkError = linkErrOut" in status
    assert "FileSystemHostProvider.isMissingError(self.error)" in status


def test_windows_recursive_delete_is_handle_relative_and_never_follows_reparse_points() -> None:
    """On Windows removeRecursive refuses a volume root or an invalid last
    name, reaches the parent from the volume root without following a reparse
    point, and removes the tree relative to that handle; the provider opens
    every name relative to its parent with FILE_OPEN_REPARSE_POINT."""

    remove = FILESYSTEM.read_text().split("class int removeRecursive(string path) {", 1)[1].split("\n\t}\n", 1)[0]
    assert "FileSystemHostProvider.removeRecursivePath(" in remove

    win_provider = FILESYSTEM_WINDOWS.read_text()
    win_remove = win_provider.split("class int removeRecursivePath(", 1)[1].split("\n\t}\n", 1)[0]
    assert "if (isCanonicalRoot) { return -1; }" in win_remove
    assert "__btrc_win_fs_remove_recursive_path(path)" in win_remove

    win_header = FILESYSTEM_WIN32_H.read_text()
    assert "btrcWinOpenRoot(full, &current, &consumed)" in win_header
    assert "btrcWinOpenAt(current," in win_header or "btrcWinOpenAt(parentHandle," in win_header

    handles = FILESYSTEM_WINDOWS.read_text()
    parent = handles.split("class NativePrivateDirOpen openPrivateDirectory(", 1)[1].split("\n\t}\n", 1)[0]
    assert "__btrc_win_fs_open_root(" in parent and "__btrc_win_fs_open_at(current, part" in parent
    assert "validComponentName(" in handles and "FileSystemError.invalid(" in parent

    provider = (ROOT / "src/runtime/windows-win32/windows_filesystem.h").read_text()
    adapter = provider.split("static inline int btrcWinOpenAt(", 1)[1].split("\n}\n", 1)[0]
    assert "btrcWinOpenAtOptions(parent, name, &policy, handle, NULL)" in adapter
    open_at = provider.split("static inline int btrcWinOpenAtOptions(", 1)[1].split("\n}\n", 1)[0]
    assert "FILE_OPEN_REPARSE_POINT" in open_at
    # The name is resolved relative to the held parent handle (RootDirectory).
    assert "InitializeObjectAttributes(&attributes, &objectName, OBJ_CASE_INSENSITIVE, parent," in open_at


def test_unix_bootstrap_providers_emit_posix_headers_for_minimal_callers(tmp_path: Path) -> None:
    """Minimal callers of Unix FileSystem, Process, and WorkerPool providers
    must get their POSIX system headers even when no runtime helper pulls them."""
    if os.name == "nt":
        return

    from tests.harness.toolchains import configured_c_compiler

    source = tmp_path / "minimal_dir_open.btrc"
    output = tmp_path / "minimal_dir_open.c"
    binary = tmp_path / "minimal_dir_open"
    source.write_text(
        textwrap.dedent(
            """\
            import Library.System.FileSystem;

            int main() {
                var opened = DirectoryHandle.openExact(".");
                if (opened.ok()) { opened.value().close(); }
                return 0;
            }
            """
        )
    )
    transpile = subprocess.run(
        [sys.executable, "-m", "src.compiler.python.main", "--strict-imports", str(source), "-o", str(output)],
        cwd=ROOT,
        env={**os.environ, "BTRC_HOME": str(ROOT / "src"), "PYTHONPATH": str(ROOT)},
        capture_output=True,
        text=True,
        timeout=TRANSPILE_TIMEOUT,
        check=False,
    )
    assert transpile.returncode == 0, transpile.stderr
    generated = output.read_text()
    for header in ("<fcntl.h>", "<unistd.h>", "<sys/stat.h>", "<dirent.h>", "<errno.h>"):
        assert f"#include {header}" in generated, header
    cc = configured_c_compiler()
    compile_result = subprocess.run(
        [*cc, "-std=c11", "-pedantic-errors", "-Wall", "-Wextra", "-Werror", str(output), "-o", str(binary), "-lm"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=C_COMPILE_TIMEOUT,
        check=False,
    )
    assert compile_result.returncode == 0, compile_result.stderr
    run_result = subprocess.run([str(binary)], capture_output=True, text=True, timeout=RUN_TIMEOUT, check=False)
    assert run_result.returncode == 0, run_result.stderr
