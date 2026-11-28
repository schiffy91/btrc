"""Trash providers must preserve a recoverable item and report a failed move."""

import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from tests.harness.c_toolchains import configured_c_compiler

FILESYSTEM = Path(__file__).resolve().parents[3] / "src/stdlib/System/FileSystem"


def test_native_trash(tmp_path):
    source = tmp_path / "probe.c"
    source.write_text(
        """#include "Trash.h"
#include <stdio.h>

int main(int argc, char **argv) {
    if (argc != 2) return 2;
    BtrcTrashResult result = btrcMoveToTrash(argv[1]);
    const char *error = btrcTrashError(result);
    int status = error ? 1 : 0;
    if (error) fprintf(stderr, "%s\\n", error);
    else if (btrcTrashDestination(result)) puts(btrcTrashDestination(result));
    btrcTrashRelease(result);
    return status;
}
"""
    )
    # The positive cases use a private freedesktop trash in the temporary directory.
    if sys.platform == "darwin":
        driver, provider, libraries = (
            ["/usr/bin/clang"],
            "Apple/Trash.m",
            ["-framework", "Foundation"],
        )
    elif sys.platform == "win32":
        driver, provider, libraries = (
            configured_c_compiler(),
            "Windows/Trash.c",
            ["-lshell32", "-lole32", "-luuid"],
        )
    else:
        driver, provider, libraries = configured_c_compiler(), "Linux/Trash.c", []
    binary = tmp_path / ("trash.exe" if sys.platform == "win32" else "trash")
    subprocess.run(
        [
            *driver,
            "-std=c11",
            "-I",
            FILESYSTEM,
            source,
            FILESYSTEM / provider,
            *libraries,
            "-o",
            binary,
        ],
        check=True,
        timeout=60,
    )
    data = tmp_path / "user data"

    def move(path):
        return subprocess.run(
            [binary, path],
            env={**os.environ, "XDG_DATA_HOME": str(data)},
            capture_output=True,
            text=True,
            timeout=30,
        )

    missing = move(tmp_path / "missing")
    assert missing.returncode == 1 and missing.stderr.strip()
    if sys.platform != "linux":
        return

    item = tmp_path / "subdir" / "sample % ą.raw"
    item.parent.mkdir()
    destinations = []
    for content in ("first", "second"):
        item.write_text(content)
        moved = move(item)
        assert moved.returncode == 0, moved.stderr
        destination = Path(moved.stdout.strip())
        assert destination.parent == data / "Trash/files"
        assert destination.read_text() == content
        assert not item.exists()
        record = (data / "Trash/info" / (destination.name + ".trashinfo")).read_text().splitlines()
        assert record[:2] == ["[Trash Info]", f"Path={quote(str(item.resolve()))}"]
        datetime.strptime(record[2], "DeletionDate=%Y-%m-%dT%H:%M:%S")
        destinations.append(destination)
    assert destinations[0] != destinations[1]
    assert destinations[0].read_text() == "first"

    link = tmp_path / "linked"
    link.symlink_to(destinations[0])
    moved = move(link)
    assert moved.returncode == 0, moved.stderr
    assert Path(moved.stdout.strip()).readlink() == destinations[0]
    assert destinations[0].read_text() == "first"
    assert move(destinations[0]).returncode == 1

    # A symlink at the trash root must not redirect the user's files.
    (data / "Trash").rename(data / "original")
    (data / "Trash").symlink_to(data / "original", target_is_directory=True)
    item.write_text("still here")
    assert move(item).returncode == 1
    assert item.read_text() == "still here"
