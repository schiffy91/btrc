"""FileSystem.cloneFile and FileSystem.renameNoReplace, driven through their native calls.

The probe (tests/native/filesystem/FileTransferProbe.c) links the provider
source the host builds: Unix/FileTransfer.c or Windows/FileTransfer.c.
"""

import os
import subprocess
import sys
from pathlib import Path

from tests.harness.toolchains import configured_c_compiler

REPO = Path(__file__).resolve().parents[3]
FILESYSTEM = REPO / "src/stdlib/System/FileSystem"
PROBE = REPO / "tests/native/filesystem/FileTransferProbe.c"


def _probe(tmp_path):
    windows = sys.platform == "win32"
    driver = ["/usr/bin/clang"] if sys.platform == "darwin" else configured_c_compiler()
    provider = "Windows/FileTransfer.c" if windows else "Unix/FileTransfer.c"
    binary = tmp_path / ("transfer.exe" if windows else "transfer")
    subprocess.run(
        [
            *driver,
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-I",
            FILESYSTEM,
            PROBE,
            FILESYSTEM / provider,
            "-o",
            binary,
        ],
        check=True,
        timeout=120,
    )

    def run(*arguments):
        return subprocess.run([binary, *map(str, arguments)], capture_output=True, text=True, timeout=120)

    return run


def _apfs(path):
    if sys.platform != "darwin":
        return False
    described = subprocess.run(["/sbin/mount"], capture_output=True, text=True, timeout=30).stdout
    device = os.stat(path).st_dev
    for line in described.splitlines():
        mount = line.split(" on ", 1)[-1].rsplit(" (", 1)[0]
        if os.path.isdir(mount) and os.stat(mount).st_dev == device:
            return "(apfs" in line
    return False


def test_clone_file_copies_bytes_and_sets_the_mode(tmp_path):
    run = _probe(tmp_path)
    work = tmp_path / "work"
    work.mkdir()
    source, destination = work / "source.bin", work / "clone ą.bin"
    payload = os.urandom(3 * 1048576 + 17)
    source.write_bytes(payload)

    cloned = run("clone", source, destination, "640")
    assert cloned.returncode == 0, cloned.stderr
    assert cloned.stdout.strip() in {"shared", "copied"}
    assert destination.read_bytes() == payload
    if sys.platform != "win32":
        assert destination.stat().st_mode & 0o7777 == 0o640

    # An existing destination is replaced whole, with the mode asked for.
    destination.write_bytes(b"old")
    again = run("clone", source, destination, "600")
    assert again.returncode == 0, again.stderr
    assert destination.read_bytes() == payload
    if sys.platform != "win32":
        assert destination.stat().st_mode & 0o7777 == 0o600

    # An empty file clones to an empty file.
    empty = work / "empty"
    empty.write_bytes(b"")
    assert run("clone", empty, work / "empty copy", "644").returncode == 0
    assert (work / "empty copy").read_bytes() == b""

    # A failure says why, leaves the destination as it was and no temporary file.
    kept = work / "kept"
    kept.write_bytes(b"kept")
    for bad in (work / "missing", work):
        failed = run("clone", bad, kept, "644")
        assert failed.returncode == 1 and failed.stderr.strip()
        assert kept.read_bytes() == b"kept"
    assert sorted(entry.name for entry in work.iterdir()) == [
        "clone ą.bin",
        "empty",
        "empty copy",
        "kept",
        "source.bin",
    ]


def test_clone_file_shares_blocks_on_apfs(tmp_path):
    """On APFS the clone is a real clone: both files map to the same physical blocks."""

    if not _apfs(tmp_path):
        return
    run = _probe(tmp_path)
    source, clone, copy = tmp_path / "source.bin", tmp_path / "clone.bin", tmp_path / "copy.bin"
    source.write_bytes(os.urandom(8 * 1048576))
    os.sync()

    cloned = run("clone", source, clone, "644")
    assert cloned.returncode == 0, cloned.stderr
    assert cloned.stdout.strip() == "shared"
    assert run("extents", source, clone).stdout.strip() == "same"
    assert clone.read_bytes() == source.read_bytes()

    # A byte copy of the same file lands on other blocks, so "same" above is not vacuous.
    copy.write_bytes(source.read_bytes())
    os.sync()
    assert run("extents", source, copy).stdout.strip() == "different"

    # Writing to the clone leaves the source as it was.
    before = source.read_bytes()
    with clone.open("r+b") as handle:
        handle.write(b"changed")
    assert source.read_bytes() == before


def test_rename_no_replace_refuses_an_existing_destination(tmp_path):
    run = _probe(tmp_path)
    source, taken, free = tmp_path / "source", tmp_path / "taken", tmp_path / "free"
    source.write_text("source")
    taken.write_text("taken")

    collided = run("rename", source, taken)
    assert collided.returncode == 0 and collided.stdout.strip() == "exists"
    assert source.read_text() == "source" and taken.read_text() == "taken"

    moved = run("rename", source, free)
    assert moved.returncode == 0 and moved.stdout.strip() == "renamed"
    assert not source.exists() and free.read_text() == "source"

    # Directories move the same way, and an empty directory is not replaced either.
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()
    assert run("rename", first, second).stdout.strip() == "exists"
    assert run("rename", first, tmp_path / "third").stdout.strip() == "renamed"
    assert (tmp_path / "third").is_dir() and not first.exists()

    missing = run("rename", tmp_path / "missing", tmp_path / "anywhere")
    assert missing.returncode == 1 and missing.stderr.strip()
    assert not (tmp_path / "anywhere").exists()

    if sys.platform != "win32":
        # A dangling link is still something at the destination.
        dangling = tmp_path / "dangling"
        dangling.symlink_to(tmp_path / "nowhere")
        assert run("rename", free, dangling).stdout.strip() == "exists"
        assert free.read_text() == "source" and dangling.is_symlink()


def test_rename_no_replace_has_one_winner_in_a_race(tmp_path):
    """Eight processes released at once onto one name, 150 times: one rename wins each round."""

    if sys.platform == "win32":
        return
    run = _probe(tmp_path)
    arena = tmp_path / "arena"
    arena.mkdir()
    raced = run("race", arena, 8, 150)
    assert raced.returncode == 0, raced.stderr
    assert raced.stdout.strip() == "race ok"
    assert list(arena.iterdir()) == []
