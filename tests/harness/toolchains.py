"""Host C toolchains, subprocess wall-clock limits, and benchmark host provenance.

One owner answers the questions the suites used to re-derive per module:
which compiler a single-compiler test uses (``configured_c_compiler``, honoring
``BTRC_CC``, and ``host_c_compiler`` when the test must also skip without it),
which C and C++ pair a native build drives (``default_toolchain``),
which compilers a strict-C11 matrix test sweeps (``HOST_C_COMPILERS``), how a
test that needs one skips when none exists (``requires_host_c_compiler``),
where a test that deliberately needs Clang or GCC finds it (``HOST_CLANG``,
``HOST_CLANGXX``, ``HOST_GCC``, ``sanitizer_clang``), the wall-clock subprocess
limits enforced by ``test_subprocess_timeouts.py`` (``ProcessLimits``,
``TRANSPILE_TIMEOUT``, ``RUN_TIMEOUT``, ``C_COMPILE_TIMEOUT``,
``ZIG_CROSS_COMPILE_TIMEOUT``, ``TOOL_TIMEOUT``), and host hardware/OS
provenance plus order statistics for benchmarks (``HostProvenance``,
``Provenance``, ``SampleStatistics``, ``Statistic``).
"""

from __future__ import annotations

import datetime
import hashlib
import math
import os
import platform as host_platform
import re
import shlex
import shutil
import stat
import statistics
import subprocess
import sys
import time
from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

try:
    import pytest
except ImportError:  # pragma: no cover - bare Python CI jobs without pytest
    pytest = None

from src.compiler.build import HostCCompiler

REPO = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------------------
# Subprocess wall-clock limits
# ---------------------------------------------------------------------------


class ProcessLimits:
    """Parses the environment-tunable limits once."""

    @staticmethod
    def positive_seconds(raw: str | None, *, name: str, default: float) -> float:
        """Parse a positive finite subprocess timeout from the environment."""
        if raw is None:
            return default
        try:
            seconds = float(raw)
        except ValueError as error:
            raise ValueError(f"{name} must be a positive number of seconds") from error
        if not math.isfinite(seconds) or seconds <= 0:
            raise ValueError(f"{name} must be a positive number of seconds")
        return seconds


# One btrc compile through either compiler, or a tool of the same weight
# (make, a native-plan build, naga).
TRANSPILE_TIMEOUT = ProcessLimits.positive_seconds(
    os.environ.get("BTRC_TEST_TRANSPILE_TIMEOUT"),
    name="BTRC_TEST_TRANSPILE_TIMEOUT",
    default=300.0,
)

# How long a compiled test program may run. The default suits the corpus,
# where all but a handful finish in well under a second, and it is what catches
# a program that hangs. The heaviest test is an order of magnitude slower than
# the rest at -O0, so a slower machine -- a VM, an emulated architecture -- can
# need a larger budget without anything being wrong.
RUN_TIMEOUT = ProcessLimits.positive_seconds(
    os.environ.get("BTRC_TEST_RUN_TIMEOUT"),
    name="BTRC_TEST_RUN_TIMEOUT",
    default=15.0,
)

# One C compile and link of generated or fixture C. Sanitized GCC -O2 builds
# of large native GUI translation units on loaded 4-core CI runners need more
# than 120s.
C_COMPILE_TIMEOUT = ProcessLimits.positive_seconds(
    os.environ.get("BTRC_TEST_C_COMPILE_TIMEOUT"),
    name="BTRC_TEST_C_COMPILE_TIMEOUT",
    default=300.0,
)

# A Zig cross link also builds the target CRT and runtime libraries on a cold
# cache. This is the existing Windows compatibility suite's bootstrap budget.
ZIG_CROSS_COMPILE_TIMEOUT = ProcessLimits.positive_seconds(
    os.environ.get("BTRC_TEST_ZIG_CROSS_COMPILE_TIMEOUT"),
    name="BTRC_TEST_ZIG_CROSS_COMPILE_TIMEOUT",
    default=900.0,
)

# A quick host probe: git, pkg-config, xcrun, ps, a compiler's --version.
TOOL_TIMEOUT = 60.0


# ---------------------------------------------------------------------------
# Host C/C++ toolchains
# ---------------------------------------------------------------------------

# The selection itself lives in src.compiler.build, which tests.benchmarks shares
# without importing pytest.
default_c_compiler = HostCCompiler.default
default_cxx_compiler = HostCCompiler.default_cxx


def configured_c_compiler() -> list[str]:
    """The C compiler command a single-compiler test runs: ``BTRC_CC`` when set,
    else ``default_c_compiler()``."""
    return HostCCompiler.configured()


def host_c_compiler() -> list[str] | None:
    """``configured_c_compiler()`` with its executable resolved on PATH, or
    None when that executable is missing and the test should skip."""
    command = configured_c_compiler()
    executable = shutil.which(command[0])
    return [executable, *command[1:]] if executable else None


def default_toolchain() -> tuple[str, str] | None:
    """``default_c_compiler()`` and its paired ``default_cxx_compiler()``, both
    resolved on PATH, for a native build that drives C and C++ together; None
    when either is missing."""
    cc, cxx = shutil.which(default_c_compiler()), shutil.which(default_cxx_compiler())
    return (cc, cxx) if cc and cxx else None


# Compiler-specific tests (sanitizers, Clang-only flags, GCC diagnostics) name
# the one they need; everything else uses the configured compiler.
HOST_GCC = shutil.which("gcc")
HOST_CLANG = shutil.which("clang")
HOST_CLANGXX = shutil.which("clang++")

# Every GCC and Clang on PATH, in that order: the strict-C11 matrix tests
# compile the same generated C with each.
HOST_C_COMPILERS: tuple[str, ...] = tuple(path for path in (HOST_GCC, HOST_CLANG) if path)


class HostCompilerDiagnostics:
    """Selection and failure-time filesystem facts, never compiler recovery."""

    MAX_COMPONENTS = 128
    MAX_SYMLINKS = 40
    HEADER_BYTES = 4096

    def __init__(self, paths: tuple[str, ...]) -> None:
        self.selected = {path: self.snapshot(path) for path in paths}

    @staticmethod
    def identity(path: str) -> dict:
        try:
            value = os.lstat(path)
            return {
                "mode": value.st_mode,
                "device": value.st_dev,
                "inode": value.st_ino,
                "size": value.st_size,
                "mtime_ns": value.st_mtime_ns,
            }
        except OSError as error:
            return {"error": type(error).__name__, "errno": error.errno}

    @classmethod
    def path_facts(cls, path: str) -> dict:
        """Resolve with explicit component/hop bounds, retaining parent links too."""
        absolute = Path(path)
        if not absolute.is_absolute():
            absolute = Path.cwd() / absolute
        pending = deque(absolute.parts[1:])
        resolved = Path(absolute.anchor)
        links = []
        result = {"path": path, "lstat": cls.identity(path), "symlinks": links}
        for _ in range(cls.MAX_COMPONENTS):
            if not pending:
                result["realpath"] = str(resolved)
                result["resolved_lstat"] = cls.identity(str(resolved))
                break
            part = pending.popleft()
            if part == "..":
                resolved = resolved.parent
                continue
            candidate = resolved / part
            value = cls.identity(str(candidate))
            if "error" in value:
                result["unavailable_component"] = {"path": str(candidate), **value}
                break
            if stat.S_ISLNK(value["mode"]):
                if len(links) == cls.MAX_SYMLINKS:
                    result["limit"] = "symlink hops"
                    break
                try:
                    target = os.readlink(candidate)
                except OSError as error:
                    result["link_error"] = {"path": str(candidate), "errno": error.errno}
                    break
                links.append({"path": str(candidate), "target": target, "lstat": value})
                target_path = Path(target)
                if target_path.is_absolute():
                    resolved = Path(target_path.anchor)
                    parts = target_path.parts[1:]
                else:
                    parts = target_path.parts
                pending.extendleft(reversed(parts))
            else:
                resolved = candidate
        else:
            result["limit"] = "path components"
        stores = {}
        for candidate in [str(absolute), result.get("realpath", ""), *[row["target"] for row in links]]:
            parts = Path(candidate).parts
            if parts[:3] == ("/", "nix", "store") and len(parts) >= 4:
                store = str(Path(*parts[:4]))
                stores[store] = cls.identity(store)
        result["nix_store_ancestors"] = stores
        return result

    @classmethod
    def snapshot(cls, path: str) -> dict:
        result = {"path": path, "observed_ns": time.time_ns()}
        try:
            result.update(cls.path_facts(path))
            value = result.get("resolved_lstat", {})
            if not stat.S_ISREG(value.get("mode", 0)):
                result["header"] = "not a resolved regular file"
                return result
            # Nonblocking open plus fstat avoids reading a FIFO swapped in after
            # the path inspection. Never dump executable contents or shell args.
            descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0))
            try:
                opened = os.fstat(descriptor)
                if not stat.S_ISREG(opened.st_mode):
                    result["header"] = "opened file is not regular"
                    return result
                result["opened_identity"] = {"device": opened.st_dev, "inode": opened.st_ino}
                header = os.read(descriptor, cls.HEADER_BYTES)
            finally:
                os.close(descriptor)
            if not header.startswith(b"#!"):
                result["header"] = "no shebang"
            elif b"\n" not in header:
                result["header"] = "unterminated or oversized shebang"
            else:
                line = header.split(b"\n", 1)[0][2:].lstrip(b" \t")
                interpreter = line.split(b" ", 1)[0].split(b"\t", 1)[0]
                if not interpreter or b"\0" in interpreter or b"\r" in interpreter:
                    result["header"] = "malformed shebang"
                else:
                    result["header"] = "shebang"
                    result["interpreter"] = cls.path_facts(os.fsdecode(interpreter))
            return result
        except Exception as error:
            # An evidence failure must not hide the original test exception.
            result.update(diagnostic_error=type(error).__name__, errno=getattr(error, "errno", None))
            return result

    def failure(self, error: BaseException) -> dict | None:
        if not isinstance(error, FileNotFoundError) or not isinstance(error.filename, (str, bytes)):
            return None
        path = os.fsdecode(error.filename)
        if path not in self.selected:
            return None
        return {"selected": self.selected[path], "failure": self.snapshot(path)}


HOST_COMPILER_DIAGNOSTICS = HostCompilerDiagnostics(HOST_C_COMPILERS)

requires_host_c_compiler = (
    pytest.mark.skipif(not HOST_C_COMPILERS, reason="requires GCC or Clang") if pytest is not None else None
)


def sanitizer_clang() -> str | None:
    """The Clang a sanitizer build uses: Apple's on macOS, else Clang on PATH.

    Nix's clang ships a compiler-rt whose sanitizer runtime deadlocks in dyld
    initialization on macOS; Apple's clang links the working one.

    Seen with compiler-rt 21.1.8 on macOS 27.2.1 (26B131): a program built with
    `-fsanitize=address` never reaches main and spins at full CPU. ASan's
    start-up walks the dyld shared cache, which allocates, and the allocation
    re-enters the start-up: AsanInitInternal, InitializeShadowMemory,
    MemoryMappingLayout::Next, get_dyld_hdr,
    dyld_shared_cache_iterate_text_swift, _Block_copy, malloc,
    __sanitizer_mz_malloc, AsanInitFromRtl. A three-line C program shows it.
    """
    if sys.platform == "darwin" and os.access("/usr/bin/clang", os.X_OK):
        return "/usr/bin/clang"
    return HOST_CLANG


# ---------------------------------------------------------------------------
# Host provenance and benchmark statistics
# ---------------------------------------------------------------------------


class Statistic(StrEnum):
    """A summary a budget can be stated against."""

    MEDIAN = "median"
    P95 = "p95"
    P99 = "p99"
    P999 = "p99.9"
    MAX = "max"


@dataclass(frozen=True, slots=True)
class SampleStatistics:
    """Median, nearest-rank p95/p99/p99.9, minimum and maximum of one non-empty sample set."""

    count: int
    median: float
    p95: float
    p99: float
    p999: float
    minimum: float
    maximum: float

    @classmethod
    def of(cls, samples: Iterable[float]) -> SampleStatistics | None:
        """Summarize `samples`, or return None when there are none."""

        ordered = sorted(float(sample) for sample in samples)
        if not ordered:
            return None
        if not all(math.isfinite(sample) for sample in ordered):
            raise ValueError("samples must be finite numbers")
        return cls(
            count=len(ordered),
            median=statistics.median(ordered),
            p95=cls.nearest_rank(ordered, 0.95),
            p99=cls.nearest_rank(ordered, 0.99),
            p999=cls.nearest_rank(ordered, 0.999),
            minimum=ordered[0],
            maximum=ordered[-1],
        )

    @staticmethod
    def nearest_rank(ordered: list[float], fraction: float) -> float:
        """The nearest-rank percentile of an ascending, non-empty sample list."""

        if not ordered:
            raise ValueError("nearest-rank percentile of no samples")
        if not 0.0 < fraction <= 1.0:
            raise ValueError("percentile fraction must be in (0, 1]")
        rank = max(1, math.ceil(fraction * len(ordered)))
        return ordered[rank - 1]

    def value(self, statistic: Statistic) -> float:
        """The summary a budget names."""

        values = {
            Statistic.MEDIAN: self.median,
            Statistic.P95: self.p95,
            Statistic.P99: self.p99,
            Statistic.P999: self.p999,
            Statistic.MAX: self.maximum,
        }
        return values[statistic]


@dataclass(frozen=True)
class Provenance:
    """The environment a measurement came from."""

    source: str | None = None
    recorded_at: str | None = None
    runner: str | None = None
    btrc_revision: str | None = None
    btrsmith_revision: str | None = None
    frontend: str | None = None
    target_triple: str | None = None
    sdk_build: str | None = None
    os_build: str | None = None
    device_id: str | None = None
    device_class: str | None = None
    cpu: str | None = None
    memory: str | None = None
    c_compiler: str | None = None
    compiler_digest: str | None = None
    jobs: str | None = None
    build_mode: str | None = None
    scale: str | None = None
    thermal: str | None = None
    power: str | None = None


class HostProvenance:
    """Describe this machine for a report, without private identifiers."""

    def __init__(self, repo: Path = REPO) -> None:
        self.repo = repo

    def detect(self, *, workspace: Path | None = None, compiler: Path | None = None, **given: str | None) -> Provenance:
        """Detected fields, overridden by every explicitly `given` one."""

        detected: dict[str, object] = {
            "recorded_at": datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"),
            "btrc_revision": self._run(["git", "rev-parse", "HEAD"], cwd=self.repo),
            "target_triple": os.environ.get("BTRC_NATIVE_TARGET"),
        }
        if workspace is not None:
            detected["btrsmith_revision"] = self._run(["git", "rev-parse", "HEAD"], cwd=workspace)
        if compiler is not None:
            detected["compiler_digest"] = self.digest(compiler)
        if host_platform.system() == "Darwin":
            version = self._run(["sw_vers", "-productVersion"])
            build = self._run(["sw_vers", "-buildVersion"])
            detected["os_build"] = f"macOS {version} ({build})" if version and build else None
            model = self._run(["sysctl", "-n", "hw.model"])
            chip = self._run(["sysctl", "-n", "machdep.cpu.brand_string"])
            detected["device_class"] = f"{model} ({chip})" if model and chip else model
            detected["cpu"] = self.darwin_cpu()
            detected["memory"] = self.memory(self._run(["sysctl", "-n", "hw.memsize"]))
            detected["thermal"] = self.thermal(self._run(["pmset", "-g", "therm"]))
            detected["power"] = self.power(self._run(["pmset", "-g", "batt"]))
        else:
            detected["os_build"] = f"{host_platform.system()} {host_platform.release()}"
            detected["device_class"] = host_platform.machine() or None
            logical = os.cpu_count()
            detected["cpu"] = f"{logical} logical CPUs" if logical else None
            detected["memory"] = self.memory(self.meminfo_bytes())
        for name, value in given.items():
            if value is not None:
                detected[name] = value
        return Provenance(**{name: value for name, value in detected.items() if value})

    def summary(self) -> str:
        """The one-line host string bench reports record."""

        if host_platform.system() == "Darwin":
            version = self._run(["sw_vers", "-productVersion"])
            fields = (
                self._run(["sysctl", "-n", "machdep.cpu.brand_string"]),
                self.darwin_cpu(),
                self.memory(self._run(["sysctl", "-n", "hw.memsize"])),
                f"macOS {version}" if version else None,
            )
        else:
            logical = os.cpu_count()
            fields = (
                self.cpuinfo_model(),
                f"{logical} logical CPUs" if logical else None,
                self.memory(self.meminfo_bytes()),
                f"{host_platform.system()} {host_platform.release()}",
            )
        chip, *rest = fields
        return ", ".join([chip or host_platform.machine() or "unknown CPU", *(field or "unknown" for field in rest)])

    def darwin_cpu(self) -> str | None:
        return self.cpu(
            self._run(["sysctl", "-n", "hw.perflevel0.physicalcpu"]),
            self._run(["sysctl", "-n", "hw.perflevel1.physicalcpu"]),
            self._run(["sysctl", "-n", "hw.physicalcpu"]),
        )

    @staticmethod
    def cpuinfo_model(path: Path = Path("/proc/cpuinfo")) -> str | None:
        """The first ``model name`` (x86) or ``Model`` (arm) line of /proc/cpuinfo."""

        try:
            text = path.read_text(errors="replace")
        except OSError:
            return None
        for line in text.splitlines():
            key, separator, value = line.partition(":")
            if separator and key.strip() in {"model name", "Model"} and value.strip():
                return value.strip()
        return None

    @staticmethod
    def cpu(performance: str | None, efficiency: str | None, physical: str | None) -> str | None:
        """Core topology: ``8P+2E`` on a hybrid chip, else the physical core count."""

        if performance and efficiency:
            return f"{performance}P+{efficiency}E"
        return f"{physical} cores" if physical else None

    @staticmethod
    def memory(total_bytes: str | None) -> str | None:
        """Installed memory in GiB: ``64 GiB``."""

        if not total_bytes or not total_bytes.isdigit():
            return None
        return f"{round(int(total_bytes) / 2**30, 1):g} GiB"

    @staticmethod
    def meminfo_bytes(path: Path = Path("/proc/meminfo")) -> str | None:
        try:
            match = re.search(r"^MemTotal:\s+(\d+) kB$", path.read_text(), re.MULTILINE)
        except OSError:
            return None
        return str(int(match.group(1)) * 1024) if match else None

    @staticmethod
    def digest(path: Path) -> str:
        """``sha256:`` of a compiler binary, which names exactly what was measured."""

        hasher = hashlib.sha256()
        with path.open("rb") as binary:
            for chunk in iter(lambda: binary.read(1 << 20), b""):
                hasher.update(chunk)
        return f"sha256:{hasher.hexdigest()}"

    def c_compiler(self, command: str, flags: str = "") -> str | None:
        """What built a btrcc: the first line of ``command --version`` and its flags."""

        version = self._run([*shlex.split(command), "--version"])
        if version is None:
            return None
        return " ".join(filter(None, (version.splitlines()[0], flags.strip())))

    @staticmethod
    def thermal(text: str | None) -> str | None:
        if not text:
            return None
        if "No thermal warning level has been recorded" in text:
            return "nominal"
        limits = re.findall(r"(\w+)\s*=\s*(\d+)", text)
        return ", ".join(f"{name}={value}" for name, value in limits) or None

    @staticmethod
    def power(text: str | None) -> str | None:
        match = re.search(r"drawing from '([^']+)'", text or "")
        return match.group(1) if match else None

    @staticmethod
    def _run(command: list[str], cwd: Path | None = None) -> str | None:
        try:
            completed = subprocess.run(command, cwd=cwd, capture_output=True, text=True, timeout=10, check=False)
        except OSError, subprocess.TimeoutExpired:
            return None
        output = completed.stdout.strip()
        return output if completed.returncode == 0 and output else None
