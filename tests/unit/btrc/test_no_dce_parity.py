"""Both compilers keep the same generic callables without dead-code elimination.

The reference lowers a generic class instance's ordinary methods and property
accessors only when the program demands them (``GenericSpecializer``'s
selected callables). btrcc lowers every one, and a typed operator the type
argument does not support -- ``<`` on a class reference in
``Vector<T>.sort`` -- becomes a deferred diagnostic in that body, which DCE
dropped with the unreachable method. With ``--no-dce`` nothing dropped it, so
btrcc refused every program that specialized ``Vector`` over a class, down to
one importing nothing but ``Library.Callback``, while the reference compiled
it. Stage five now keeps such a callable only while other code names it and
refuses a deferred diagnostic that remains, as the reference's lowering does,
in the reference's words.

Every compile stops at C, so the Android rows run on any host.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

from src.compiler.python.frontend.packages import PackageTarget
from src.runtime.link_plan.native_plan import NativePlanError, TargetToolchain
from tests.harness.native import stub_sysroot
from tests.harness.toolchains import TRANSPILE_TIMEOUT

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="requires the POSIX self-host driver")

REPO = Path(__file__).resolve().parents[3]
# The modules btrcc refused alone under --no-dce; each specializes a stdlib
# generic over a class whose unused methods compare or hash it.
MODULES = (
    "System.Concurrency",
    "Interop.Callback",
    "System.Daemon",
    "System.FileSystem",
    "System.Graph",
    "Net.HTTP",
    "Core.Data.JSON",
    "System.Process",
    "Core.Data.TOML",
)
TARGETS = ("host", "android-aarch64", "android-x86_64")
# A generic specialization's definition: `btrc_<Base>_..._<callable>(...) {`.
SPECIALIZED_DEFINITION = re.compile(r"^[A-Za-z_][^\n;=(){}]*?\b(btrc_\w+)\([^;{}\n]*\)\s*\{", re.MULTILINE)
REFUSED_COMPARISON = "error: operator '<' is not defined for reference operands; only == and != are portable\n"

ITEM = """
class Item {
    public int value;
    public Item(int value) { self.value = value; }
}
"""
BOX = (
    ITEM
    + """
class Box<T> {
    public T first;
    public T second;
    public Box(T first, T second) { self.first = first; self.second = second; }
    public bool ordered() { return self.first < self.second; }
    public bool orderedTwice() { return self.ordered() && self.ordered(); }
    public T head() { return self.first; }
}
"""
)


@dataclass(frozen=True)
class Case:
    """A program, and the diagnostic both compilers refuse it with (None: both compile it)."""

    source: str
    refusal: str | None = None
    # Callables neither compiler may define when the program compiles.
    undemanded: tuple[str, ...] = ()


CASES = {
    # Vector<Item>.sort compares Item references, but nothing sorts.
    "unsorted-vector": Case(
        "import Library.Core.Collections.Vector;\n"
        + ITEM
        + "int main() {\n    Vector<Item> items = [];\n    items.push(Item(1));\n    return items.length - 1;\n}\n",
        undemanded=("_sort", "_sorted", "_min", "_max"),
    ),
    # Only head is demanded; ordered is named only by orderedTwice.
    "undemanded-chain": Case(
        BOX + "int main() {\n    Box<Item> box = Box(Item(1), Item(2));\n    return box.head().value - 1;\n}\n",
        undemanded=("_ordered", "_orderedTwice"),
    ),
    # A function nothing calls still demands what it names, transitively.
    "demanded-chain": Case(
        BOX
        + "bool unused(Box<Item> box) { return box.orderedTwice(); }\n"
        + "int main() {\n    Box<Item> box = Box(Item(1), Item(2));\n    return box.head().value - 1;\n}\n",
        REFUSED_COMPARISON,
    ),
    "demanded-sort": Case(
        "import Library.Core.Collections.Vector;\n"
        + ITEM
        + "void unused() {\n    Vector<Item> items = [];\n    items.sort();\n}\n"
        + "int main() { return 0; }\n",
        REFUSED_COMPARISON,
    ),
    # Every specialization's constructor is lowered, used or not.
    "constructor": Case(
        ITEM
        + "class Pair<T> {\n    public bool ordered;\n    public Pair(T first, T second) { self.ordered = first < second; }\n}\n"
        + "int main() {\n    Pair<Item>? pair = null;\n    return pair == null ? 0 : 1;\n}\n",
        REFUSED_COMPARISON,
    ),
}
MODULE_UNIT_CASES = ("unsorted-vector", "undemanded-chain", "demanded-chain")


@dataclass(frozen=True)
class Outcome:
    """One compiler's run and the C file it was asked to write."""

    result: subprocess.CompletedProcess[str]
    output: Path

    def definitions(self) -> set[str]:
        return set(SPECIALIZED_DEFINITION.findall(self.output.read_text()))


JNI_STUB = """typedef int jint;
typedef jint jsize;
typedef unsigned short jchar;
typedef void *jobject;
typedef jobject jclass;
typedef jobject jstring;
typedef struct _jmethodID *jmethodID;
typedef struct _jfieldID *jfieldID;
typedef struct JNIEnv_ JNIEnv;
typedef struct JavaVM_ JavaVM;
typedef struct { char *name; char *signature; void *fnPtr; } JNINativeMethod;
"""

ANDROID_POSIX_STUBS = {
    "arpa/inet.h": (
        "unsigned int htonl(unsigned int x);\n"
        "unsigned short htons(unsigned short x);\n"
        "unsigned int ntohl(unsigned int x);\n"
        "unsigned short ntohs(unsigned short x);\n"
    ),
    "dirent.h": "typedef struct DIR DIR;\nstruct dirent { char d_name[256]; };\n",
    "errno.h": (
        "extern int errno;\n"
        "#define EINTR 4\n#define EAGAIN 11\n#define EWOULDBLOCK 11\n#define EBUSY 16\n"
        "#define EPIPE 32\n#define ERANGE 34\n#define ENOENT 2\n#define EEXIST 17\n"
        "#define ECONNABORTED 103\n#define ETIMEDOUT 110\n#define EINPROGRESS 115\n"
    ),
    "fcntl.h": (
        "#define F_GETFD 1\n#define F_SETFD 2\n#define FD_CLOEXEC 1\n"
        "#define F_GETFL 3\n#define F_SETFL 4\n#define O_NONBLOCK 04000\n"
        "#define O_RDONLY 0\n#define O_WRONLY 1\n#define O_CREAT 0100\n"
        "#define O_EXCL 0200\n#define O_APPEND 02000\n#define O_NOFOLLOW 0400000\n"
        "#define O_CLOEXEC 02000000\n#define O_PATH 010000000\n"
        "#define AT_REMOVEDIR 0x200\n"
        "int fcntl(int fd, int cmd, ...);\n"
        "int open(const char *pathname, int flags, ...);\n"
    ),
    "limits.h": "#define INT_MAX 2147483647\n",
    "netdb.h": (
        "struct addrinfo { int ai_family; int ai_socktype; struct sockaddr *ai_addr; struct addrinfo *ai_next; };\n"
        "int getaddrinfo(const char *node, const char *service, const struct addrinfo *hints, struct addrinfo **res);\n"
        "void freeaddrinfo(struct addrinfo *res);\n"
    ),
    "netinet/in.h": (
        "#include <stdint.h>\n"
        "struct in_addr { uint32_t s_addr; };\n"
        "struct sockaddr_in { unsigned short sin_family; unsigned short sin_port; "
        "struct in_addr sin_addr; char sin_zero[8]; };\n"
        "#define IPPROTO_TCP 6\n"
    ),
    "netinet/tcp.h": "#define TCP_NODELAY 1\n#define TCP_KEEPIDLE 4\n#define TCP_KEEPINTVL 5\n#define TCP_KEEPCNT 6\n",
    "poll.h": (
        "typedef unsigned long nfds_t;\n"
        "struct pollfd { int fd; short events; short revents; };\n"
        "#define POLLIN 1\n#define POLLOUT 4\n"
        "int poll(struct pollfd *fds, nfds_t nfds, int timeout);\n"
    ),
    "pthread.h": (
        "#include <signal.h>\n"
        "typedef unsigned long pthread_t;\n"
        "typedef struct { int unused; } pthread_mutex_t;\n"
        "typedef struct { int unused; } pthread_mutexattr_t;\n"
        "typedef struct { int unused; } pthread_cond_t;\n"
        "typedef struct { int unused; } pthread_condattr_t;\n"
        "typedef struct { int unused; } pthread_attr_t;\n"
        "pthread_t pthread_self(void);\n"
        "int pthread_equal(pthread_t t1, pthread_t t2);\n"
        "int pthread_mutex_init(pthread_mutex_t *m, const pthread_mutexattr_t *a);\n"
        "int pthread_mutex_destroy(pthread_mutex_t *m);\n"
        "int pthread_mutex_lock(pthread_mutex_t *m);\n"
        "int pthread_mutex_trylock(pthread_mutex_t *m);\n"
        "int pthread_mutex_unlock(pthread_mutex_t *m);\n"
        "int pthread_cond_init(pthread_cond_t *c, const pthread_condattr_t *a);\n"
        "int pthread_cond_destroy(pthread_cond_t *c);\n"
        "int pthread_cond_wait(pthread_cond_t *c, pthread_mutex_t *m);\n"
        "int pthread_cond_signal(pthread_cond_t *c);\n"
        "int pthread_cond_broadcast(pthread_cond_t *c);\n"
        "int pthread_create(pthread_t *t, const pthread_attr_t *a, void *(*fn)(void *), void *arg);\n"
        "int pthread_join(pthread_t t, void **ret);\n"
        "int pthread_sigmask(int how, const sigset_t *set, sigset_t *oldset);\n"
    ),
    "sched.h": "int sched_yield(void);\n",
    "signal.h": (
        "#define SIGPIPE 13\n#define SIG_BLOCK 0\n#define SIG_SETMASK 2\n"
        "typedef struct { unsigned long bits; } sigset_t;\n"
        "int sigemptyset(sigset_t *set);\n"
        "int sigaddset(sigset_t *set, int signum);\n"
        "int sigpending(sigset_t *set);\n"
        "int sigismember(const sigset_t *set, int signum);\n"
        "int sigwait(const sigset_t *set, int *sig);\n"
        "int pthread_sigmask(int how, const sigset_t *set, sigset_t *oldset);\n"
    ),
    "stdint.h": "typedef unsigned int uint32_t;\n",
    "stdio.h": (
        "typedef struct FILE FILE;\n"
        "extern FILE *stderr;\n"
        "int fileno(FILE *stream);\n"
        "int fputs(const char *s, FILE *stream);\n"
        "int fflush(FILE *stream);\n"
    ),
    "stdlib.h": (
        "#include <stddef.h>\n"
        "void *malloc(size_t size);\n"
        "void *calloc(size_t nmemb, size_t size);\n"
        "void *realloc(void *ptr, size_t size);\n"
        "void free(void *ptr);\n"
        "char *realpath(const char *path, char *resolved_path);\n"
        "int setenv(const char *name, const char *value, int overwrite);\n"
        "int unsetenv(const char *name);\n"
    ),
    "string.h": "#include <stddef.h>\nvoid *memset(void *s, int c, size_t n);\nconst char *strerror(int errnum);\n",
    "sys/file.h": "#define LOCK_EX 2\n",
    "sys/ioctl.h": (
        "#define TIOCGWINSZ 0x5413\n"
        "struct winsize { unsigned short ws_row; unsigned short ws_col; unsigned short ws_xpixel; unsigned short ws_ypixel; };\n"
        "int ioctl(int fd, unsigned long request, ...);\n"
    ),
    "sys/resource.h": (
        "typedef unsigned long long rlim_t;\n"
        "#define RLIMIT_CORE 4\n"
        "#define RLIMIT_NOFILE 7\n"
        "#define RLIM_INFINITY (~(rlim_t)0)\n"
        "struct rlimit { rlim_t rlim_cur; rlim_t rlim_max; };\n"
        "int getrlimit(int resource, struct rlimit *rlim);\n"
        "int setrlimit(int resource, const struct rlimit *rlim);\n"
    ),
    "sys/socket.h": (
        "#include <sys/types.h>\n#include <unistd.h>\n"
        "struct sockaddr { unsigned short sa_family; char sa_data[14]; };\n"
        "#define AF_UNIX 1\n#define AF_INET 2\n#define SOCK_STREAM 1\n"
        "#define SOL_SOCKET 1\n#define SO_REUSEADDR 2\n#define SO_ERROR 4\n"
        "#define SO_KEEPALIVE 9\n#define SHUT_WR 1\n#define SHUT_RDWR 2\n"
        "#define MSG_NOSIGNAL 0x4000\n"
        "int socket(int domain, int type, int protocol);\n"
        "int setsockopt(int s, int level, int optname, const void *optval, socklen_t optlen);\n"
        "int getsockopt(int s, int level, int optname, void *optval, socklen_t *optlen);\n"
        "int bind(int s, const struct sockaddr *addr, socklen_t addrlen);\n"
        "int listen(int s, int backlog);\n"
        "int accept(int s, struct sockaddr *addr, socklen_t *addrlen);\n"
        "int connect(int s, const struct sockaddr *addr, socklen_t addrlen);\n"
        "int getsockname(int s, struct sockaddr *addr, socklen_t *addrlen);\n"
        "int socketpair(int domain, int type, int protocol, int sv[2]);\n"
        "ssize_t recv(int s, void *buf, size_t len, int flags);\n"
        "ssize_t send(int s, const void *buf, size_t len, int flags);\n"
        "int shutdown(int s, int how);\n"
    ),
    "sys/stat.h": (
        "#include <sys/types.h>\n"
        "struct stat { unsigned long st_dev; unsigned long st_ino; mode_t st_mode; "
        "nlink_t st_nlink; uid_t st_uid; unsigned int st_gid; off_t st_size; "
        "long st_mtime; long st_mtime_nsec; long st_ctime; long st_ctime_nsec; };\n"
        "#define S_ISREG(m) (((m) & 0170000) == 0100000)\n"
        "#define S_ISDIR(m) (((m) & 0170000) == 0040000)\n"
        "#define S_ISLNK(m) (((m) & 0170000) == 0120000)\n"
        "int stat(const char *path, struct stat *buf);\n"
        "int lstat(const char *path, struct stat *buf);\n"
        "int fstat(int fd, struct stat *buf);\n"
        "int mkdir(const char *pathname, mode_t mode);\n"
        "mode_t umask(mode_t mask);\n"
    ),
    "sys/time.h": "#include <time.h>\n",
    "sys/types.h": (
        "typedef unsigned int socklen_t;\n"
        "typedef unsigned int mode_t;\n"
        "typedef unsigned int uid_t;\n"
        "typedef unsigned long nlink_t;\n"
        "typedef long long off_t;\n"
        "typedef int pid_t;\n"
    ),
    "sys/wait.h": (
        "#define WIFEXITED(s) (((s) & 0x7f) == 0)\n"
        "#define WEXITSTATUS(s) (((s) & 0xff00) >> 8)\n"
        "#define WIFSIGNALED(s) (((signed char)(((s) & 0x7f) + 1) >> 1) > 0)\n"
        "#define WTERMSIG(s) ((s) & 0x7f)\n"
        "struct rusage { long ru_maxrss; };\n"
        "int wait4(int pid, int *status, int options, struct rusage *rusage);\n"
    ),
    "termios.h": "struct termios { unsigned int c_iflag; unsigned int c_oflag; unsigned int c_cflag; unsigned int c_lflag; };\n",
    "time.h": (
        "#include <stddef.h>\n"
        "typedef long time_t;\n"
        "struct timespec { long tv_sec; long tv_nsec; };\n"
        "#define CLOCK_MONOTONIC 1\n"
        "int clock_gettime(int clk_id, struct timespec *tp);\n"
        "int nanosleep(const struct timespec *req, struct timespec *rem);\n"
    ),
    "unistd.h": (
        "#include <stddef.h>\n#include <sys/types.h>\n"
        "typedef long ssize_t;\n"
        "#define STDIN_FILENO 0\n#define STDOUT_FILENO 1\n#define STDERR_FILENO 2\n"
        "#define _SC_NPROCESSORS_ONLN 84\n"
        "int close(int fd);\n"
        "int fsync(int fd);\n"
        "int isatty(int fd);\n"
        "int unlink(const char *pathname);\n"
        "int unlinkat(int dirfd, const char *pathname, int flags);\n"
        "int getpid(void);\n"
        "uid_t getuid(void);\n"
        "uid_t geteuid(void);\n"
        "long sysconf(int name);\n"
        "int gethostname(char *name, size_t len);\n"
        "char *getcwd(char *buf, size_t size);\n"
        "ssize_t read(int fd, void *buf, size_t count);\n"
        "ssize_t write(int fd, const void *buf, size_t count);\n"
        "ssize_t readlink(const char *pathname, char *buf, size_t bufsiz);\n"
    ),
}


def _target_environment(root: Path, target: str) -> dict[str, str]:
    env = {**os.environ, "BTRC_HOME": str(REPO / "src")}
    if target == "host":
        return env
    row = PackageTarget.parse(target).row
    try:
        sysroot = TargetToolchain(row).sysroot()
    except NativePlanError:
        sysroot = root / f"sysroot-{target}"
        stub_sysroot(sysroot, target)
        include = sysroot / "usr" / "include"
        for relative, text in ANDROID_POSIX_STUBS.items():
            target_header = include / relative
            target_header.parent.mkdir(parents=True, exist_ok=True)
            target_header.write_text(text, encoding="utf-8")
        (include / "jni.h").write_text(JNI_STUB, encoding="utf-8")
    env["BTRC_NATIVE_TARGET"] = row.triple
    env["BTRC_NATIVE_SYSROOT"] = str(sysroot)
    return env


def compile_both(btrcc: Path, root: Path, source: str, target: str, *flags: str) -> dict[str, Outcome]:
    """Compile Main.btrc through each compiler, with --no-dce, in its own directory."""

    env = _target_environment(root, target)
    outcomes = {}
    for frontend in ("reference", "selfhost"):
        directory = root / frontend
        directory.mkdir(parents=True)
        program = directory / "Main.btrc"
        program.write_text(source)
        arguments = ["--no-dce", "--no-cache", *flags, "-o", str(directory / "Main.c")]
        if target != "host":
            arguments.extend(("--target", target))
        if "--module-units" in flags:
            arguments.extend(("--emit-units", str(directory / "units")))
        command = (
            [sys.executable, "-m", "src.compiler.python.main", str(program), *arguments]
            if frontend == "reference"
            else [str(btrcc), *arguments, str(program)]
        )
        result = subprocess.run(
            command,
            cwd=REPO,
            env=env,
            capture_output=True,
            text=True,
            timeout=TRANSPILE_TIMEOUT,
        )
        outcomes[frontend] = Outcome(result, directory / "Main.c")
    return outcomes


def assert_compiled(outcomes: dict[str, Outcome]) -> None:
    for frontend, outcome in outcomes.items():
        assert outcome.result.returncode == 0, (frontend, outcome.result.stderr)
        assert outcome.output.is_file(), frontend


def assert_same_refusal(outcomes: dict[str, Outcome], expected: str) -> None:
    for frontend, outcome in outcomes.items():
        assert (outcome.result.returncode, outcome.result.stderr) == (1, expected), frontend
        assert not outcome.output.exists(), frontend


@pytest.mark.parametrize("target", TARGETS)
@pytest.mark.parametrize("module", MODULES)
def test_a_stdlib_module_alone_compiles_without_dce(
    immutable_btrcc: Path, tmp_path: Path, module: str, target: str
) -> None:
    source = f"import Library.{module};\n\nint main() {{ return 0; }}\n"
    outcomes = compile_both(immutable_btrcc, tmp_path, source, target)
    assert_compiled(outcomes)
    reference = outcomes["reference"].definitions()
    selfhost = outcomes["selfhost"].definitions()
    assert reference
    assert sorted(selfhost ^ reference) == [], "the compilers define different generic specializations"


@pytest.mark.parametrize("name", sorted(CASES))
def test_generic_demand_matches_the_reference_without_dce(immutable_btrcc: Path, tmp_path: Path, name: str) -> None:
    case = CASES[name]
    outcomes = compile_both(immutable_btrcc, tmp_path, case.source, "host")
    if case.refusal is not None:
        assert_same_refusal(outcomes, case.refusal)
        return
    assert_compiled(outcomes)
    for frontend, outcome in outcomes.items():
        assert [symbol for symbol in sorted(outcome.definitions()) if symbol.endswith(case.undemanded)] == [], frontend
    assert outcomes["selfhost"].definitions() == outcomes["reference"].definitions()


@pytest.mark.parametrize("name", MODULE_UNIT_CASES)
def test_module_units_keep_the_reference_demand_without_dce(immutable_btrcc: Path, tmp_path: Path, name: str) -> None:
    case = CASES[name]
    outcomes = compile_both(immutable_btrcc, tmp_path, case.source, "host", "--module-units")
    if case.refusal is not None:
        assert_same_refusal(outcomes, case.refusal)
    else:
        assert_compiled(outcomes)
