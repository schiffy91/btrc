"""Public replacements for process and file-system helpers the restructured stdlib had made private.

Downstream programs called ChildProcessExecutable.resolve, ChildProcessEnvironment.assignmentHasName,
ChildProcess.descriptorCloseBound, TemporaryDirectory.reservePath, FileSystemError.fromNative and stat's
st_dev, and passed no error pointer to LocalChannelSocket. Each now has a public, documented form; this
program runs every one through both compilers on the host.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from tests.harness.c_toolchains import HOST_C_COMPILERS
from tests.unit.btrc.selfhost_snippet_harness import CC, compile_reference_source, compile_source, run_in_repo

pytestmark = [
    pytest.mark.skipif(not HOST_C_COMPILERS, reason="requires GCC or Clang"),
    pytest.mark.skipif(sys.platform == "win32", reason="POSIX paths, symbolic links and a POSIX shell on PATH"),
]

_PROGRAM = r"""
import Library.System.FileSystem;
import Library.Net.IPC.LocalApplicationChannel;
import Library.System.Platform;
import Library.System.Process;

#include <sys/resource.h>

void expect(bool condition, string message) {
	if (!condition) { throw f"FAIL {message}"; }
}

void executables(string root) {
	string bin = PathTools.join(root, "bin");
	expect(FileSystem.mkdirp(bin) == 0, "make bin");
	string tool = PathTools.join(bin, "restored-tool");
	expect(Path.writeAll(tool, "#!/bin/sh\nexit 0\n"), "write tool");
	expect(FileSystem.chmod(tool, 0o755) == 0, "chmod tool");
	string? found = ChildProcess.findExecutable("restored-tool", environment=[f"PATH=/nonexistent:{bin}"]);
	expect(found != null && found == tool, "PATH search finds the tool");
	expect(Process.findExecutable("restored-tool", environment=["PATH=/nonexistent"]) == null, "a PATH without it finds nothing");
	expect(ChildProcess.findExecutable("bin/restored-tool", cwd=root) == tool, "a relative name resolves against cwd");
	string? shell = ChildProcess.findExecutable("sh");
	expect(shell != null && shell.endsWith("/sh"), "sh is on the inherited PATH");
	bool threw = false;
	try { ChildProcess.findExecutable(""); } catch (string error) { threw = true; }
	expect(threw, "an empty name throws");
}

void assignments() {
	expect(ChildProcess.assignmentHasName("PATH=/bin", "PATH"), "PATH=/bin names PATH");
	expect(!ChildProcess.assignmentHasName("PATHS=/bin", "PATH"), "PATHS is another name");
	expect(!ChildProcess.assignmentHasName("PATH", "PATH"), "no '=' is no assignment");
	expect(!ChildProcess.assignmentHasName("PATH=/bin", ""), "an empty name matches nothing");
	expect(ChildProcess.descriptorCloseBound() >= 3, "the descriptor bound covers stdio");
}

void temporaryDirectories(string root) {
	string reserved = TemporaryDirectory.reserveDirIn(root, "stage");
	expect(FileSystem.isDir(reserved), "reserveDirIn creates a directory");
	expect(PathTools.dirname(reserved) == FileSystem.realPath(root), "inside the named parent");
	string name = PathTools.basename(reserved);
	expect(name.startsWith("stage.") && name.length == 12, "the prefix, a dot and six random characters");
	string backup = PathTools.basename(TemporaryDirectory.reserveDirIn(root, "backup-"));
	expect(backup.startsWith("backup-.") && backup.length == 14, "a prefix ending in a dash keeps the dot");
	expect((FileStatus(reserved).permissions() & 0o077) == 0, "private to the user");
	bool threw = false;
	try { TemporaryDirectory.reserveDirIn(PathTools.join(root, "missing"), "stage"); } catch (string error) { threw = error.contains("missing"); }
	expect(threw, "a missing parent throws naming it");
	threw = false;
	try { TemporaryDirectory.reserveDirIn(root, "a/b"); } catch (string error) { threw = true; }
	expect(threw, "a prefix with a separator throws");
}

FileSnapshot present(string path, bool followLinks) {
	FileSnapshot? snapshot = FileSystem.inspect(path, followLinks=followLinks);
	if (snapshot == null) { throw f"FAIL {path} is there"; }
	return snapshot;
}

void devices(string root) {
	string file = PathTools.join(root, "file");
	expect(Path.writeAll(file, "x"), "write file");
	string link = PathTools.join(root, "link");
	expect(FileSystem.symlink(file, link) == 0, "symlink");
	FileSnapshot direct = present(file, false);
	FileSnapshot asLink = present(link, false);
	FileSnapshot followed = present(link, true);
	expect(direct.device() == followed.device() && direct.inode() == followed.inode(), "following a link reaches the file");
	expect(asLink.kind() == FILE_SYMLINK && asLink.inode() != direct.inode(), "a link describes itself");
	expect(direct.device() == present(root, false).device(), "one directory, one device");
	expect(FileSystem.inspect(PathTools.join(root, "absent")) == null, "nothing there is null");
	string dangling = PathTools.join(root, "dangling");
	expect(FileSystem.symlink(PathTools.join(root, "absent"), dangling) == 0, "dangling symlink");
	expect(FileSystem.inspect(dangling) != null && FileSystem.inspect(dangling, followLinks=true) == null, "a dangling link followed is null");
	expect(FileSystem.inspect(PathTools.join(file, "x")) == null, "nothing can be under a regular file");
	string through = PathTools.join(root, "through");
	expect(FileSystem.symlink(PathTools.join(file, "x"), through) == 0, "symlink through a file");
	expect(FileSystem.inspect(through, followLinks=true) == null, "a link through a file followed is null");
	string loop = PathTools.join(root, "loop");
	string back = PathTools.join(root, "back");
	expect(FileSystem.symlink(back, loop) == 0 && FileSystem.symlink(loop, back) == 0, "a link loop");
	bool threw = false;
	try { FileSystem.inspect(PathTools.join(loop, "x")); } catch (string error) { threw = error.contains("Cannot inspect"); }
	expect(threw, "a path through a link loop throws, it is not nothing");
	threw = false;
	try { FileSystem.inspect(loop, followLinks=true); } catch (string error) { threw = error.contains("Cannot inspect"); }
	expect(threw, "a link loop followed throws");
}

void nativeErrors() {
	FileSystemError missing = FileSystem.nativeError("open", "/absent", ENOENT);
	expect(missing.kind() == FS_NOT_FOUND && missing.nativeCode() == ENOENT, "ENOENT is not found");
	expect(missing.message() == Strings.copy(strerror(ENOENT)), "the message is the system's text");
	expect(FileSystem.nativeError("open", "/x", EACCES).kind() == FS_ACCESS_DENIED, "EACCES is access denied");
}

void localSockets(string root) {
	var socket = LocalChannelSocket();
	string path = PathTools.join(FileSystem.realPath(root), "absent.sock");
	expect(!socket.connectTo(path, MonotonicClock.deadlineAfter(200)), "no listener, no connection");
	expect(socket.probe(path) == 0, "probe reports no listener");
	expect(!socket.writeBytes(Bytes.fromString("x"), MonotonicClock.deadlineAfter(10)), "an unconnected write fails");
}

/* Last, since it lowers this process's descriptor limit for good: a
 * readable limit is the bound, up to the 1048576 cap, and never below 3. */
void descriptorLimits() {
	struct rlimit limit;
	expect(getrlimit(RLIMIT_NOFILE, &limit) == 0, "read the descriptor limit");
	int bound = ChildProcess.descriptorCloseBound();
	unsigned long long hard = (unsigned long long)limit.rlim_max;
	if (hard == (unsigned long long)RLIM_INFINITY || hard > 1048576ULL) {
		expect(bound >= 3 && bound <= 1048576, "an unlimited or large limit gives at most the cap");
	} else {
		int expected = hard < 3ULL ? 3 : (int)hard;
		expect(bound == expected, "a readable limit is the bound");
	}
	limit.rlim_cur = (rlim_t)64;
	limit.rlim_max = (rlim_t)64;
	expect(setrlimit(RLIMIT_NOFILE, &limit) == 0, "lower the descriptor limit");
	expect(ChildProcess.descriptorCloseBound() == 64, "a lowered limit is the bound");
	limit.rlim_cur = (rlim_t)2;
	limit.rlim_max = (rlim_t)2;
	expect(setrlimit(RLIMIT_NOFILE, &limit) == 0, "lower the descriptor limit below stdio");
	expect(ChildProcess.descriptorCloseBound() == 3, "a limit below 3 still covers stdio");
}

int main() {
	string root = TemporaryDirectory.reserveDir("restored-apis");
	expect(!root.isEmpty(), "scratch directory");
	try {
		executables(root);
		assignments();
		temporaryDirectories(root);
		devices(root);
		nativeErrors();
		localSockets(root);
	} finally {
		FileSystem.removeRecursive(root);
	}
	descriptorLimits();
	print("PASS");
	return 0;
}
"""


@pytest.mark.parametrize("frontend", ("reference", "selfhost"))
def test_restored_process_and_file_system_helpers_run(request, tmp_path: Path, frontend: str) -> None:
    if frontend == "reference":
        compiled, generated = compile_reference_source(tmp_path, _PROGRAM, no_stdlib=False)
    else:
        compiled, generated = compile_source(
            request.getfixturevalue("semantic_btrcc"), tmp_path, _PROGRAM, no_stdlib=False
        )
    assert compiled.returncode == 0, compiled.stderr
    assert "warning" not in compiled.stderr, compiled.stderr
    executable = tmp_path / f"restored-{frontend}"
    build = run_in_repo(
        [
            *CC,
            "-std=c11",
            "-pedantic-errors",
            "-Wall",
            "-Wextra",
            "-Werror",
            str(generated),
            "-o",
            str(executable),
            "-lm",
            "-lpthread",
        ],
        timeout=120,
    )
    assert build.returncode == 0, build.stderr
    run = run_in_repo([str(executable)], timeout=60)
    assert run.returncode == 0, run.stderr
    assert run.stdout == "PASS\n"
