"""Reference compiler cache eviction: complete generations stay under the
aggregate limit, least recently used first, never one another process holds."""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pytest

from src.compiler.python.artifacts.cache import CacheDirectory, CompilerCache

pytestmark = pytest.mark.skipif(os.name == "nt", reason="the reference cache does not evict on Windows")


class FixedFingerprint:
    def digest(self, _scope: str = "full") -> str:
        return "eviction-test"


def _cache(limit: int) -> CompilerCache:
    return CompilerCache(fingerprint=FixedFingerprint(), aggregate_limit_bytes=limit)


def _generation(directory: Path, cache: CompilerCache, source: str) -> Path:
    return directory / f"{cache.key_for(source)}.artifacts"


def _size(generation: Path) -> int:
    return sum(child.stat().st_size for child in generation.iterdir())


def _total(directory: Path) -> int:
    return sum(_size(generation) for generation in directory.glob("*.artifacts"))


def _store(cache: CompilerCache, source: str) -> None:
    cache.store_artifacts(source, f"/* {source} */\n" + "x" * 4000, link_plan="{}")


def test_reference_cache_evicts_least_recently_used(tmp_path, monkeypatch):
    monkeypatch.setenv("BTRC_CACHE_DIR", str(tmp_path))
    probe = _cache(1 << 30)
    _store(probe, "probe")
    one = _size(_generation(tmp_path, probe, "probe"))
    _generation(tmp_path, probe, "probe").rename(tmp_path / "unrelated")  # not a generation name: never counted

    cache = _cache(one * 2 + one // 2)
    for source, used in (("a", 1000), ("b", 2000)):
        _store(cache, source)
        os.utime(_generation(tmp_path, cache, source), (used, used))
    assert cache.load_artifacts("a") is not None  # a hit makes "a" the most recently used
    _store(cache, "c")
    assert _generation(tmp_path, cache, "a").is_dir()
    assert not _generation(tmp_path, cache, "b").exists()
    assert _generation(tmp_path, cache, "c").is_dir()
    assert _total(tmp_path) <= one * 2 + one // 2
    assert (tmp_path / "unrelated").is_dir()


def test_reference_cache_over_its_limit_keeps_the_new_generation(tmp_path, monkeypatch):
    monkeypatch.setenv("BTRC_CACHE_DIR", str(tmp_path))
    roomy = _cache(1 << 30)
    for index in range(10):
        _store(roomy, f"old{index}")
        os.utime(_generation(tmp_path, roomy, f"old{index}"), (1000 + index, 1000 + index))
    one = _size(_generation(tmp_path, roomy, "old0"))
    tight = _cache(one * 3)
    _store(tight, "new")
    remaining = sorted(path.name for path in tmp_path.glob("*.artifacts"))
    assert _generation(tmp_path, tight, "new").name in remaining
    assert len(remaining) == 3
    assert {_generation(tmp_path, tight, "old8").name, _generation(tmp_path, tight, "old9").name} < set(remaining)
    assert tight.load_artifacts("old9") is not None
    assert tight.load_artifacts("old0") is None


def test_reference_cache_never_evicts_a_generation_another_process_holds(tmp_path, monkeypatch):
    monkeypatch.setenv("BTRC_CACHE_DIR", str(tmp_path))
    probe = _cache(1 << 30)
    _store(probe, "a")
    one = _size(_generation(tmp_path, probe, "a"))
    cache = _cache(one * 2)
    _store(cache, "b")
    os.utime(_generation(tmp_path, cache, "a"), (1000, 1000))
    os.utime(_generation(tmp_path, cache, "b"), (2000, 2000))
    lock = tmp_path / f".{_generation(tmp_path, cache, 'a').name}.publish.lock"
    script = textwrap.dedent(
        """
        import fcntl, os, sys
        descriptor = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        print("held", flush=True)
        sys.stdin.read()
        """
    )
    holder = subprocess.Popen(
        [sys.executable, "-c", script, str(lock)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    )
    try:
        assert holder.stdout.readline().strip() == "held"
        _store(cache, "c")
    finally:
        holder.stdin.close()
        holder.wait(timeout=30)
    assert _generation(tmp_path, cache, "a").is_dir()  # held: skipped although oldest
    assert not _generation(tmp_path, cache, "b").exists()
    assert cache.load_artifacts("a").c_source.startswith("/* a */")


def _worker(arguments: tuple[str, int, int]) -> list[str]:
    directory, worker, limit = arguments
    os.environ["BTRC_CACHE_DIR"] = directory
    cache = _cache(limit)
    problems = []
    for round_index in range(12):
        for key in range(4):
            source = f"w{(worker + key) % 6}-{key}"
            loaded = cache.load_artifacts(source)
            if loaded is not None and not loaded.c_source.startswith(f"/* {source} */"):
                problems.append(f"{source} returned another generation")
            if round_index % 3 == key % 3:
                _store(cache, source)
    return problems


def test_reference_cache_eviction_with_concurrent_readers_and_writers(tmp_path):
    probe = CompilerCache(fingerprint=FixedFingerprint(), directory=CacheDirectory())
    os.environ["BTRC_CACHE_DIR"] = str(tmp_path)
    try:
        _store(probe, "probe")
        one = _size(_generation(tmp_path, probe, "probe"))
    finally:
        del os.environ["BTRC_CACHE_DIR"]
    limit = one * 4
    with ProcessPoolExecutor(max_workers=6) as pool:
        problems = [
            problem
            for result in pool.map(_worker, [(str(tmp_path), worker, limit) for worker in range(6)])
            for problem in result
        ]
    assert problems == []
    # Each writer evicts after its own store, so at most the writers' newest
    # generations can sit above the limit once they all finish.
    assert _total(tmp_path) <= limit + 6 * one
    final = _cache(limit)
    os.environ["BTRC_CACHE_DIR"] = str(tmp_path)
    try:
        _store(final, "settle")
    finally:
        del os.environ["BTRC_CACHE_DIR"]
    assert _total(tmp_path) <= limit
