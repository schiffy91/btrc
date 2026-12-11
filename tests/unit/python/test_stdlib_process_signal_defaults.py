"""A child starts with every signal at its default action, even one its parent ignores.

A program started as a background job of a non-interactive shell ignores
SIGINT and SIGQUIT, and exec keeps an ignored signal ignored. Without a reset
in the child, ``terminateGracefully`` with ``STOP_REQUEST_INTERRUPT`` asks a
child that cannot hear it and ends in a kill. The program here runs with
SIGINT ignored and starts ``/bin/sleep`` (which installs no handler) through
each spawn path: ``BackgroundProcess`` (posix_spawn on macOS, fork on Linux),
``PipeProcess`` with ``killOnDrop`` (the Linux parent-death fork) and a plain
``PipeProcess``. Each child must end within the grace period, the background
one with exit code 130 (128 + SIGINT).
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from tests.harness.toolchains import host_c_compiler

ROOT = Path(__file__).resolve().parents[3]
C_COMPILER = host_c_compiler()
PROGRAM = r"""
    import Library.System.Process;

    string outcome(GracefulStop stop) {
        if (stop == GRACEFUL_STOP_EXITED) { return "exited"; }
        if (stop == GRACEFUL_STOP_KILLED) { return "killed"; }
        return "already exited";
    }

    int main() {
        var background = BackgroundProcess.start("/bin/sleep", ["30"], stdinMode=CHILD_STDIN_NULL);
        Timer.sleepMillis(200);
        var stop = background.terminateGracefully(3000, STOP_REQUEST_INTERRUPT);
        print(f"background {outcome(stop)} {background.code()}");

        var owned = PipeProcess("/bin/sleep", ["30"], killOnDrop=true);
        Timer.sleepMillis(200);
        stop = owned.terminateGracefully(3000, STOP_REQUEST_INTERRUPT);
        print(f"owned pipe {outcome(stop)}");

        var plain = PipeProcess("/bin/sleep", ["30"]);
        Timer.sleepMillis(200);
        stop = plain.terminateGracefully(3000, STOP_REQUEST_INTERRUPT);
        print(f"plain pipe {outcome(stop)}");
        return 0;
    }
"""


def _build(tmp_path: Path) -> Path:
    source = tmp_path / "SignalDefaults.btrc"
    generated = tmp_path / "signal_defaults.c"
    executable = tmp_path / "signal_defaults"
    source.write_text(textwrap.dedent(PROGRAM))
    environment = {
        **os.environ,
        "BTRC_HOME": str(ROOT / "src"),
        "BTRC_CACHE_DIR": str(tmp_path / "cache"),
        "PYTHONPATH": str(ROOT),
    }
    transpile = subprocess.run(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            "--no-cache",
            str(source),
            "-o",
            str(generated),
        ],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert transpile.returncode == 0, transpile.stderr
    build = subprocess.run(
        [
            *C_COMPILER,
            "-std=c11",
            "-O1",
            str(generated),
            "-pthread",
            "-lm",
            "-o",
            str(executable),
        ],
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert build.returncode == 0, build.stderr
    return executable


def _ignore_interrupts() -> None:
    signal.signal(signal.SIGINT, signal.SIG_IGN)


@pytest.mark.skipif(
    sys.platform not in ("darwin", "linux"), reason="POSIX spawn paths: macOS and Linux"
)
def test_children_of_a_parent_that_ignores_sigint_still_die_of_it(
    tmp_path: Path,
) -> None:
    executable = _build(tmp_path)
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            "import signal; print(signal.getsignal(signal.SIGINT) == signal.SIG_IGN)",
        ],
        preexec_fn=_ignore_interrupts,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert probe.stdout.strip() == "True", (
        "the parent would not start with SIGINT ignored"
    )
    completed = subprocess.run(
        [str(executable)],
        preexec_fn=_ignore_interrupts,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.splitlines() == [
        "background exited 130",
        "owned pipe exited",
        "plain pipe exited",
    ]
