"""Self-host whole-program cache eviction: the 512 MiB aggregate limit, least
recently used first, never an entry another process holds."""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
LIMIT = 512 * 1024 * 1024
FAKE = 200 * 1024 * 1024
pytestmark = pytest.mark.skipif(os.name == "nt", reason="native private artifact storage is not available on Windows")


def _program(directory: Path, value: int) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    source = directory / "Main.btrc"
    source.write_text(f'int main() {{ printf("%d\\n", {value}); return 0; }}\n')
    return source


def _compile(compiler: Path, source: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    output = source.with_suffix(".c")
    return subprocess.run(
        [str(compiler), "--no-stdlib", "-o", str(output), str(source)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )


def _environment(tmp_path: Path) -> dict[str, str]:
    env = os.environ.copy()
    env["BTRC_CACHE_DIR"] = str(tmp_path / "cache")
    env["BTRC_STATE_DIR"] = str(tmp_path / "state")
    env["BTRC_TIMING"] = "1"
    return env


def _artifacts(tmp_path: Path) -> Path:
    directory = tmp_path / "cache" / "selfhost-artifacts-v1"
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(tmp_path / "cache", 0o700)
    os.chmod(directory, 0o700)
    return directory


def _fake_entry(artifacts: Path, name: str, size: int, used: float) -> Path:
    """A generation directory holding one sparse file: large by size, free on disk."""
    entry = artifacts / name
    entry.mkdir(mode=0o700)
    lock = entry / ".artifacts.lock"
    lock.touch(mode=0o600)
    with open(entry / "part-0", "wb") as part:
        part.truncate(size)
    os.chmod(entry / "part-0", 0o600)
    os.utime(entry, (used, used))
    return entry


def _entries(artifacts: Path) -> dict[str, int]:
    return {
        entry.name: sum(child.stat().st_size for child in entry.iterdir() if child.is_file())
        for entry in artifacts.iterdir()
        if entry.is_dir()
    }


class LeaseHolder:
    """A separate process holding an entry's lease, as a reader or publisher would."""

    def __init__(self, lock: Path) -> None:
        script = textwrap.dedent(
            """
            import fcntl, os, sys
            descriptor = os.open(sys.argv[1], os.O_RDWR)
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            print("held", flush=True)
            sys.stdin.read()
            """
        )
        self.process = subprocess.Popen(
            [sys.executable, "-c", script, str(lock)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
        )
        assert self.process.stdout.readline().strip() == "held"

    def release(self) -> None:
        self.process.stdin.close()
        self.process.wait(timeout=30)


def test_selfhost_cache_over_its_limit_evicts_least_recently_used(immutable_btrcc, tmp_path):
    artifacts = _artifacts(tmp_path)
    now = time.time()
    fakes = [_fake_entry(artifacts, f"{index:064x}", FAKE, now - 5000 + index * 100) for index in range(5)]
    result = _compile(immutable_btrcc, _program(tmp_path / "a", 1), _environment(tmp_path))
    assert result.returncode == 0, result.stderr
    remaining = _entries(artifacts)
    assert sum(remaining.values()) <= LIMIT
    # Oldest first: the three oldest go, the two newest and the new generation stay.
    assert [fake.name for fake in fakes if fake.name in remaining] == [fakes[3].name, fakes[4].name]
    assert len(remaining) == 3


def test_selfhost_cache_never_evicts_an_entry_another_process_holds(immutable_btrcc, tmp_path):
    artifacts = _artifacts(tmp_path)
    now = time.time()
    fakes = [_fake_entry(artifacts, f"{index:064x}", FAKE, now - 5000 + index * 100) for index in range(5)]
    holder = LeaseHolder(fakes[0] / ".artifacts.lock")
    try:
        result = _compile(immutable_btrcc, _program(tmp_path / "a", 2), _environment(tmp_path))
    finally:
        holder.release()
    assert result.returncode == 0, result.stderr
    remaining = _entries(artifacts)
    assert sum(remaining.values()) <= LIMIT
    # The held oldest entry survives; the next three oldest go instead.
    assert [fake.name for fake in fakes if fake.name in remaining] == [fakes[0].name, fakes[4].name]
    assert (fakes[0] / "part-0").stat().st_size == FAKE


def test_selfhost_cache_hit_makes_an_entry_recently_used(immutable_btrcc, tmp_path):
    env = _environment(tmp_path)
    artifacts = _artifacts(tmp_path)
    first = _program(tmp_path / "a", 3)
    assert _compile(immutable_btrcc, first, env).returncode == 0
    (generation,) = [entry for entry in artifacts.iterdir() if entry.is_dir()]
    os.utime(generation, (1000, 1000))
    now = time.time()
    fakes = [_fake_entry(artifacts, f"{index:064x}", FAKE, now - 5000 + index * 100) for index in range(3)]
    hit = _compile(immutable_btrcc, first, env)
    assert hit.returncode == 0 and "artifact-hit=" in hit.stderr, hit.stderr
    assert generation.stat().st_mtime > now - 60
    assert _compile(immutable_btrcc, _program(tmp_path / "b", 4), env).returncode == 0
    remaining = _entries(artifacts)
    assert generation.name in remaining
    assert fakes[0].name not in remaining and sum(remaining.values()) <= LIMIT


def test_selfhost_cache_eviction_with_concurrent_compilers_and_readers(immutable_btrcc, tmp_path):
    env = _environment(tmp_path)
    artifacts = _artifacts(tmp_path)
    now = time.time()
    fakes = [_fake_entry(artifacts, f"{index:064x}", FAKE, now - 5000 + index * 100) for index in range(8)]
    holder = LeaseHolder(fakes[1] / ".artifacts.lock")
    sources = [_program(tmp_path / f"p{index}", 100 + index) for index in range(6)]
    try:
        with ThreadPoolExecutor(max_workers=6) as pool:
            # Every program compiles twice, so stores, hits and eviction overlap.
            results = list(pool.map(lambda source: _compile(immutable_btrcc, source, env), sources + sources))
    finally:
        holder.release()
    for result in results:
        assert result.returncode == 0, result.stderr
    for index, source in enumerate(sources):
        assert f"{100 + index}" in source.with_suffix(".c").read_text()
    remaining = _entries(artifacts)
    assert fakes[1].name in remaining
    assert sum(remaining.values()) <= LIMIT
    # A second round over the evicted cache still compiles and reuses what is left.
    for source in sources:
        again = _compile(immutable_btrcc, source, env)
        assert again.returncode == 0, again.stderr
