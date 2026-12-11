"""Library.System.Power's native backend: wake locks the system can see, and the event monitor.

The probe (tests/native/power/PowerProbe.c) links the host's PowerNative.h
backend. On macOS the system's own list of power assertions (`pmset -g
assertions`, which only reads) shows each lock while it is held and not after.
"""

import re
import subprocess
import sys
import uuid
from pathlib import Path

from tests.harness.toolchains import configured_c_compiler

REPO = Path(__file__).resolve().parents[3]
POWER = REPO / "src/stdlib/System/Power"
PROBE = REPO / "tests/native/power/PowerProbe.c"

SLEEP, WAKE, DISPLAY_OFF, DISPLAY_ON, LID_CLOSED, LID_OPENED, ON_BATTERY, ON_EXTERNAL, BATTERY_LEVEL = range(9)


def _probe(tmp_path):
    if sys.platform == "darwin":
        driver, backend, libraries = (
            ["/usr/bin/clang"],
            "MacOS/Power.c",
            ["-framework", "IOKit", "-framework", "CoreFoundation"],
        )
    elif sys.platform == "win32":
        driver, backend, libraries = configured_c_compiler(), "Windows/Power.c", []
    else:
        return None
    binary = tmp_path / ("power.exe" if sys.platform == "win32" else "power")
    subprocess.run(
        [
            *driver,
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-I",
            POWER,
            PROBE,
            POWER / backend,
            *libraries,
            "-o",
            binary,
        ],
        check=True,
        timeout=120,
    )
    return binary


def _assertions():
    return subprocess.run(
        ["/usr/bin/pmset", "-g", "assertions"], capture_output=True, text=True, check=True, timeout=30
    ).stdout


def test_wake_lock_is_held_and_released(tmp_path):
    probe = _probe(tmp_path)
    if probe is None:
        return
    for kind, assertion in ((0, "PreventUserIdleDisplaySleep"), (1, "PreventUserIdleSystemSleep")):
        reason = f"btrc wake lock test {uuid.uuid4().hex}"
        if sys.platform == "darwin":
            assert reason not in _assertions()
        held = subprocess.Popen(
            [probe, "hold", str(kind), reason], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
        )
        try:
            assert held.stdout.readline().strip() == "held"
            if sys.platform == "darwin":
                listed = [line for line in _assertions().splitlines() if reason in line]
                assert len(listed) == 1, listed
                # pid 123(power): [0x...] 00:00:00 PreventUserIdleSystemSleep named: "<reason>"
                assert re.search(rf"pid {held.pid}\(.*\b{assertion} named: \"{re.escape(reason)}\"", listed[0]), listed[
                    0
                ]
            held.stdin.write("\n")
            held.stdin.flush()
            assert held.stdout.readline().strip() == "released"
            if sys.platform == "darwin":
                assert reason not in _assertions()
            held.stdin.write("\n")
            held.stdin.flush()
            assert held.wait(timeout=30) == 0
        finally:
            if held.poll() is None:
                held.kill()
                held.wait(timeout=30)


def test_wake_lock_dies_with_its_process(tmp_path):
    """A killed holder leaves no lock behind: the system drops it with the process."""

    probe = _probe(tmp_path)
    if probe is None or sys.platform != "darwin":
        return
    reason = f"btrc wake lock test {uuid.uuid4().hex}"
    held = subprocess.Popen([probe, "hold", "1", reason], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    assert held.stdout.readline().strip() == "held"
    assert reason in _assertions()
    held.kill()
    held.wait(timeout=30)
    assert reason not in _assertions()


def test_power_state_and_monitor(tmp_path):
    probe = _probe(tmp_path)
    if probe is None:
        return
    ran = subprocess.run([probe, "state"], capture_output=True, text=True, timeout=60)
    assert ran.returncode == 0, ran.stderr
    lines = ran.stdout.split("\n")
    assert "monitor ok" in lines
    assert not [line for line in lines if line.startswith("early event")]
    source = int(next(line for line in lines if line.startswith("source ")).split()[1])
    percent = int(next(line for line in lines if line.startswith("percent ")).split()[1])
    reports = {int(line.split()[1]): int(line.split()[2]) for line in lines if line.startswith("reports ")}
    assert source in (0, 1, 2) and -1 <= percent <= 100
    assert reports[9] == 0, "a kind that does not exist is not reported"
    assert reports[LID_CLOSED] == reports[LID_OPENED] and reports[DISPLAY_OFF] == reports[DISPLAY_ON]
    if sys.platform == "darwin":
        assert all(reports[kind] == 1 for kind in (SLEEP, WAKE, ON_BATTERY, ON_EXTERNAL, BATTERY_LEVEL))
        battery = subprocess.run(
            ["/usr/bin/pmset", "-g", "batt"], capture_output=True, text=True, check=True, timeout=30
        ).stdout
        drawing = re.search(r"Now drawing from '([^']+)'", battery)
        assert drawing is not None, battery
        assert source == (1 if drawing.group(1) == "AC Power" else 2)
        charge = re.search(r"InternalBattery.*?(\d+)%", battery)
        # The two readings are a moment apart, so a discharging battery may differ by one.
        assert (percent == -1) if charge is None else abs(percent - int(charge.group(1))) <= 1
        root = subprocess.run(
            ["/usr/sbin/ioreg", "-r", "-c", "IOPMrootDomain", "-d", "1"],
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        ).stdout
        assert reports[LID_CLOSED] == (1 if '"AppleClamshellState"' in root else 0)


def test_power_event_queue_keeps_the_newest_in_order(tmp_path):
    probe = _probe(tmp_path)
    if probe is None:
        return
    ran = subprocess.run([probe, "queue"], capture_output=True, text=True, timeout=60)
    assert ran.returncode == 0 and ran.stdout.strip() == "queue ok", ran.stderr
