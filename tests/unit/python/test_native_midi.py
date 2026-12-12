"""Library.Media.MIDI: the C core and the Web provider on the host and under Node, CoreMIDI and ALSA live, and builds.

The host harness (tests/native/midi/WebMidiHarness.c) checks the byte-stream
parser, the queue and the Web provider against the provider's own model of a
browser. The Node case runs the provider's real JavaScript against a fake
`navigator.requestMIDIAccess`. The CoreMIDI cases on macOS and the ALSA
sequencer cases on Linux run tests/native/midi/MidiConformance.btrc against
virtual ports the program makes itself, so they need no MIDI hardware.
"""

from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.harness.native import NativeBindingPackage
from tests.harness.runner import TargetEnvironment, TargetRows
from tests.unit.python.native_ui_shell_fixtures import transpile

ROOT = Path(__file__).resolve().parents[3]
PACKAGE = ROOT / "src/stdlib/Media/MIDI"
FIXTURE = ROOT / "tests/native/midi"
CONFORMANCE = FIXTURE / "MidiConformance.btrc"
PASS = "PASS: CoreMIDI ports, every message class, ordering, timestamps and hot-plug\n"
ALSA_PASS = "PASS: ALSA sequencer ports, every message class, ordering, timestamps and hot-plug\n"
HOT_PLUG_PASS = "PASS: MIDI hot-plug across processes\n"
SEQUENCER = Path("/dev/snd/seq")
COMPILE_TIMEOUT = 240
RUN_TIMEOUT = 60
# The MIDI server's exit window is about half a second wide, so a second helper almost always gets through.
SERVER_HOLD_ATTEMPTS = 5
# Apple's Clang must not see the dev shell's SDK and flags, or an ASan binary deadlocks in dyld.
SHELL_ONLY = ("DEVELOPER_DIR", "SDKROOT", "NIX_CFLAGS_COMPILE", "NIX_LDFLAGS", "MACOSX_DEPLOYMENT_TARGET")
STRICT = ("-std=c11", "-Wall", "-Wextra", "-Werror", "-pedantic-errors")
SANITIZE = ("-fsanitize=address,undefined", "-fno-sanitize-recover=undefined", "-fno-omit-frame-pointer", "-g")
THREAD_SANITIZE = ("-fsanitize=thread", "-fno-omit-frame-pointer", "-g")

core_midi = pytest.mark.skipif(sys.platform != "darwin", reason="CoreMIDI is available only on macOS")
alsa_linux = pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="the ALSA sequencer is available only on Linux"
)
alsa_device = pytest.mark.skipif(
    sys.platform.startswith("linux") and not os.access(SEQUENCER, os.R_OK | os.W_OK),
    reason="needs read and write access to the kernel ALSA sequencer at /dev/snd/seq",
)


def _system_environment() -> dict[str, str]:
    return {key: value for key, value in os.environ.items() if key not in SHELL_ONLY}


def _host_cc() -> str:
    if sys.platform == "darwin" and os.access("/usr/bin/clang", os.X_OK):
        return "/usr/bin/clang"
    compiler = shutil.which("clang") or shutil.which("cc")
    assert compiler, "the host has no C compiler"
    return compiler


@pytest.mark.parametrize("sanitized", [False, True])
def test_midi_core_and_web_provider_on_the_host(tmp_path: Path, sanitized: bool) -> None:
    """The parser, the queue and the Web provider, strict C11, against the provider's model of a browser."""
    executable = tmp_path / "web-midi-harness"
    built = subprocess.run(
        [
            _host_cc(),
            *STRICT,
            *(SANITIZE if sanitized else ("-O2",)),
            "-I",
            str(PACKAGE / "Native"),
            "-I",
            str(PACKAGE / "Web"),
            str(FIXTURE / "WebMidiHarness.c"),
            str(PACKAGE / "Native/MidiCore.c"),
            str(PACKAGE / "Web/WebMidi.c"),
            "-o",
            str(executable),
        ],
        env=_system_environment(),
        capture_output=True,
        text=True,
        timeout=COMPILE_TIMEOUT,
    )
    assert built.returncode == 0, built.stderr
    ran = subprocess.run(
        [str(executable)], env=_system_environment(), capture_output=True, text=True, timeout=RUN_TIMEOUT
    )
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert ran.stdout == "PASS: MIDI core and Web MIDI provider\n"
    assert ran.stderr == ""


NODE_HARNESS = r"""
import assert from "node:assert/strict";

const HEAPU8 = new Uint8Array(65536);
const SCRATCH = 4096;
const SCRATCH_SIZE = 1024;
const delivered = [];
const Module = {
  _btrcWebMidiScratch: () => SCRATCH,
  _btrcWebMidiScratchSize: () => SCRATCH_SIZE,
  _btrcWebMidiDeliverFromJs: (handle, length, time) =>
    delivered.push({ handle, time, bytes: Array.from(HEAPU8.subarray(SCRATCH, SCRATCH + length)) }),
};
function UTF8ToString(pointer) {
  let end = pointer;
  while (HEAPU8[end] !== 0) end++;
  return new TextDecoder().decode(HEAPU8.subarray(pointer, end));
}
function cString(pointer, text) {
  const bytes = new TextEncoder().encode(text);
  HEAPU8.set(bytes, pointer);
  HEAPU8[pointer + bytes.length] = 0;
  return pointer;
}
function setNavigator(value) {
  Object.defineProperty(globalThis, "navigator", { value, configurable: true, writable: true });
}
const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

class FakePort {
  constructor(id, name, manufacturer) {
    Object.assign(this, { id, name, manufacturer, state: "connected", listeners: new Set(), opened: 0, sent: [] });
    this.failure = null;
  }
  addEventListener(type, listener) { assert.equal(type, "midimessage"); this.listeners.add(listener); }
  removeEventListener(type, listener) { assert.equal(type, "midimessage"); this.listeners.delete(listener); }
  open() { this.opened++; return Promise.resolve(this); }
  send(data) {
    if (this.failure) { const error = new Error("refused"); error.name = this.failure; throw error; }
    assert.ok(data instanceof Uint8Array);
    this.sent.push(Array.from(data));
  }
  emit(data, timeStamp) { for (const listener of this.listeners) listener({ data, timeStamp }); }
}
class FakeAccess {
  constructor() { this.inputs = new Map(); this.outputs = new Map(); this.onstatechange = null; }
}

__FUNCTIONS__

// No Web MIDI in this browser.
setNavigator({});
assert.equal(btrcWebMidiJsRequest(), 4);
assert.equal(btrcWebMidiJsRequest(), 4);
assert.equal(btrcWebMidiJsPortCount(), 0);
assert.equal(btrcWebMidiJsOpen(cString(100, "a"), 1, 1), 4);
delete globalThis.__btrcMidi;
assert.equal(btrcWebMidiJsChanges(), 0);
assert.equal(btrcWebMidiJsPortCount(), 0);

// The user refuses both requests.
let asked = [];
setNavigator({ requestMIDIAccess: (options) => { asked.push(options.sysex); return Promise.reject(new Error("no")); } });
assert.equal(btrcWebMidiJsRequest(), 1);
await settle();
await settle();
assert.deepEqual(asked, [true, false]);
assert.equal(btrcWebMidiJsRequest(), 3);
assert.equal(btrcWebMidiJsChanges(), 1);
assert.equal(btrcWebMidiJsPortCount(), 0);
delete globalThis.__btrcMidi;

// System Exclusive is refused, plain access granted.
const access = new FakeAccess();
const keys = new FakePort("in-1", "Keys é", "Maker");
const gone = new FakePort("in-2", "Gone", "Maker");
gone.state = "disconnected";
const synth = new FakePort("out-1", "Synth", undefined);
access.inputs.set(keys.id, keys);
access.inputs.set(gone.id, gone);
access.outputs.set(synth.id, synth);
asked = [];
setNavigator({
  requestMIDIAccess: (options) => {
    asked.push(options.sysex);
    return options.sysex ? Promise.reject(new Error("no sysex")) : Promise.resolve(access);
  },
});
assert.equal(btrcWebMidiJsRequest(), 1);
assert.equal(btrcWebMidiJsPortCount(), 0);
await settle();
await settle();
assert.deepEqual(asked, [true, false]);
assert.equal(btrcWebMidiJsRequest(), 2);
assert.equal(globalThis.__btrcMidi.sysex, false);
assert.equal(btrcWebMidiJsChanges(), 1);
access.onstatechange({});
assert.equal(btrcWebMidiJsChanges(), 2);

// The list leaves out disconnected ports and writes UTF-8 without splitting a character.
assert.equal(btrcWebMidiJsPortCount(), 2);
assert.equal(btrcWebMidiJsPortIsInput(0), 1);
assert.equal(btrcWebMidiJsPortIsInput(1), 0);
assert.equal(btrcWebMidiJsPortIsInput(7), 0);
assert.equal(btrcWebMidiJsPortText(0, 0, 200, 64), 4);
assert.equal(UTF8ToString(200), "in-1");
assert.equal(btrcWebMidiJsPortText(0, 1, 200, 64), 7);
assert.equal(UTF8ToString(200), "Keys é");
assert.equal(btrcWebMidiJsPortText(0, 1, 200, 7), 5);
assert.equal(UTF8ToString(200), "Keys ");
assert.equal(btrcWebMidiJsPortText(0, 2, 200, 64), 5);
assert.equal(UTF8ToString(200), "Maker");
assert.equal(btrcWebMidiJsPortText(1, 2, 200, 64), 0);
assert.equal(UTF8ToString(200), "");
assert.equal(btrcWebMidiJsPortText(9, 0, 200, 64), 0);

// Opening an input: a long message arrives in pieces no larger than the scratch buffer.
assert.equal(btrcWebMidiJsOpen(cString(100, "nowhere"), 1, 3), 2);
assert.equal(btrcWebMidiJsOpen(cString(100, "in-2"), 1, 3), 2);
assert.equal(btrcWebMidiJsOpen(cString(100, "out-1"), 1, 3), 2);
assert.equal(btrcWebMidiJsOpen(cString(100, "in-1"), 1, 3), 0);
assert.equal(keys.opened, 1);
assert.equal(keys.listeners.size, 1);
keys.emit(new Uint8Array([0x90, 60, 100]), 1234.5);
assert.deepEqual(delivered, [{ handle: 3, time: 1234.5, bytes: [0x90, 60, 100] }]);
delivered.length = 0;
const dump = new Uint8Array(2500).map((_, index) => index % 128);
keys.emit(dump, 2000);
assert.deepEqual(delivered.map((piece) => piece.bytes.length), [1024, 1024, 452]);
assert.deepEqual(delivered.flatMap((piece) => piece.bytes), Array.from(dump));
assert.ok(delivered.every((piece) => piece.handle === 3 && piece.time === 2000));
delivered.length = 0;
keys.emit(new Uint8Array(0), 1);
keys.emit(null, 1);
assert.equal(delivered.length, 0);
// An event with no usable timeStamp is stamped from performance.now().
const before = performance.now();
keys.emit(new Uint8Array([0xf8]), 0);
assert.ok(delivered[0].time >= before && delivered[0].time <= performance.now());
delivered.length = 0;
assert.ok(btrcWebMidiJsNow() >= before);
btrcWebMidiJsClose(3, 1);
assert.equal(keys.listeners.size, 0);
keys.emit(new Uint8Array([0x90, 1, 2]), 1);
assert.equal(delivered.length, 0);
btrcWebMidiJsClose(3, 1);

// Sending: a copy of the bytes, and the browser's refusals as statuses.
assert.equal(btrcWebMidiJsOpen(cString(100, "in-1"), 0, 5), 2);
assert.equal(btrcWebMidiJsOpen(cString(100, "out-1"), 0, 5), 0);
assert.equal(synth.opened, 1);
HEAPU8.set([0xf0, 1, 2, 0xf7], 300);
assert.equal(btrcWebMidiJsSend(5, 300, 4), 0);
HEAPU8.set([0, 0, 0, 0], 300);
assert.deepEqual(synth.sent, [[0xf0, 1, 2, 0xf7]]);
synth.failure = "InvalidAccessError";
assert.equal(btrcWebMidiJsSend(5, 300, 4), 3);
synth.failure = "NotAllowedError";
assert.equal(btrcWebMidiJsSend(5, 300, 4), 3);
synth.failure = "InvalidStateError";
assert.equal(btrcWebMidiJsSend(5, 300, 4), 8);
synth.failure = null;
assert.equal(btrcWebMidiJsSend(6, 300, 4), 7);
btrcWebMidiJsClose(5, 0);
assert.equal(btrcWebMidiJsSend(5, 300, 4), 7);
assert.equal(synth.sent.length, 1);

// Access with System Exclusive granted at the first request.
delete globalThis.__btrcMidi;
asked = [];
setNavigator({ requestMIDIAccess: (options) => { asked.push(options.sysex); return Promise.resolve(access); } });
assert.equal(btrcWebMidiJsRequest(), 1);
await settle();
assert.deepEqual(asked, [true]);
assert.equal(btrcWebMidiJsRequest(), 2);
assert.equal(globalThis.__btrcMidi.sysex, true);

// A browser that throws instead of rejecting.
delete globalThis.__btrcMidi;
setNavigator({ requestMIDIAccess: () => { throw new Error("blocked"); } });
assert.equal(btrcWebMidiJsRequest(), 3);
console.log("PASS: Web MIDI JavaScript");
"""


def test_web_midi_emscripten_branch_and_javascript(tmp_path: Path) -> None:
    """The Emscripten branch is strict C11 with its EM_JS bodies as string literals, and they behave under Node."""
    source = (PACKAGE / "Web/WebMidi.c").read_text(encoding="utf-8")
    # The stub turns each EM_JS body into the string literal Emscripten makes of it and, like
    # Emscripten's own macro, ends the declaration itself, so a `;` after a body fails -pedantic-errors.
    stub = tmp_path / "emscripten"
    stub.mkdir()
    (stub / "emscripten.h").write_text(
        "#define EMSCRIPTEN_KEEPALIVE\n"
        "#define EM_JS(ret, name, params, ...) static const char* const name##__js = #__VA_ARGS__; extern ret name params;\n",
        encoding="utf-8",
    )
    compiled = subprocess.run(
        [
            _host_cc(),
            *STRICT,
            "-Wno-unused-const-variable",
            "-D__EMSCRIPTEN__",
            "-I",
            str(stub),
            "-c",
            str(PACKAGE / "Web/WebMidi.c"),
            "-o",
            str(tmp_path / "WebMidi.em.o"),
        ],
        env=_system_environment(),
        capture_output=True,
        text=True,
        timeout=COMPILE_TIMEOUT,
    )
    assert compiled.returncode == 0, compiled.stdout + compiled.stderr
    pattern = re.compile(r"EM(?:_ASYNC)?_JS\([^,]+,\s*(\w+),\s*\(([^)]*)\),\s*\{(.*?)\n\}\)$", re.S | re.M)
    functions = []
    for match in pattern.finditer(source):
        name, parameters, body = match.group(1), match.group(2), match.group(3)
        assert len(body.encode("utf-8")) < 4095, f"{name} exceeds the ISO C11 string literal limit"
        names = [part.split()[-1].lstrip("*") for part in parameters.split(",") if part.strip() not in {"", "void"}]
        functions.append(f"function {name}({', '.join(names)}) {{\n{body}\n}}")
    # Each JavaScript function the C half declares has a body, and nothing else is defined.
    declared = set(re.findall(r"^(?:int|double|void) (btrcWebMidiJs\w+)\(", source, re.M))
    assert declared == {text.split("(")[0].removeprefix("function ") for text in functions} and len(declared) == 9
    node = shutil.which("node")
    assert node, "the dev shell provides node"
    harness = tmp_path / "web_midi_harness.mjs"
    harness.write_text(NODE_HARNESS.replace("__FUNCTIONS__", "\n".join(functions)), encoding="utf-8")
    ran = subprocess.run([node, str(harness)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert ran.stdout == "PASS: Web MIDI JavaScript\n"


def _transpiled(tmp_path: Path, frontend: str, request: pytest.FixtureRequest, label: str) -> tuple[Path, Path]:
    NativeBindingPackage.require_reader()
    generated, plan = tmp_path / "midi.c", tmp_path / "midi.json"
    result = transpile(CONFORMANCE, generated, plan, frontend, request, label)
    assert result.returncode == 0, result.stderr
    return generated, plan


def _macos_label() -> str:
    return "macos-aarch64" if platform.machine() == "arm64" else "macos-x86_64"


@pytest.fixture(scope="session")
def core_midi_server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Keeps a CoreMIDI client open in a helper process while the CoreMIDI cases run.

    MIDIServer exits about five seconds after its last client leaves. A process
    whose first connection lands while it is exiting gets -304 from
    MIDIClientCreate and stays refused for its whole life: retrying for 15
    seconds and MIDIRestart do not bring it back. Cases that start processes a
    few seconds apart hit that window now and then, most often under load.
    With one client held open the server never goes idle. The helper can land
    in the window itself, so a refused helper is replaced by a new process,
    which reaches the server launchd starts in its place.
    """
    holder = tmp_path_factory.mktemp("midi-server") / "hold"
    built = subprocess.run(
        [
            _host_cc(),
            *STRICT,
            str(FIXTURE / "MidiServerHold.c"),
            "-framework",
            "CoreMIDI",
            "-framework",
            "CoreFoundation",
            "-o",
            str(holder),
        ],
        env=_system_environment(),
        capture_output=True,
        text=True,
        timeout=COMPILE_TIMEOUT,
    )
    assert built.returncode == 0, built.stderr
    refusals = []
    for _ in range(SERVER_HOLD_ATTEMPTS):
        helper = subprocess.Popen(
            [str(holder)], env=_system_environment(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
        )
        assert helper.stdout is not None and helper.stdin is not None
        line = helper.stdout.readline()
        if line == "READY\n":
            break
        refusals.append(line.strip())
        helper.wait(timeout=RUN_TIMEOUT)
        time.sleep(1)
    else:
        pytest.fail(f"CoreMIDI refused {SERVER_HOLD_ATTEMPTS} helper processes: {refusals}")
    try:
        yield
    finally:
        helper.stdin.close()
        helper.wait(timeout=RUN_TIMEOUT)


def _core_midi_program(tmp_path: Path, frontend: str, request: pytest.FixtureRequest, sanitizer: str) -> Path:
    generated, plan = _transpiled(tmp_path, frontend, request, _macos_label())
    executable = tmp_path / "midi"
    if not sanitizer:
        NativePlanBuilder().build(plan_path=plan, generated_c=generated, output=executable)
        return executable
    # A sanitizer needs Apple's Clang and its own SDK, so this build names the plan's units itself.
    built = subprocess.run(
        [
            "/usr/bin/clang",
            *(THREAD_SANITIZE if sanitizer == "thread" else SANITIZE),
            "-std=c11",
            str(generated),
            *STRICT,
            str(PACKAGE / "Native/MidiCore.c"),
            "-x",
            "objective-c",
            str(PACKAGE / "Apple/CoreMidi.m"),
            *(argument for name in ("CoreMIDI", "CoreFoundation", "Foundation") for argument in ("-framework", name)),
            "-o",
            str(executable),
        ],
        env=_system_environment(),
        capture_output=True,
        text=True,
        timeout=COMPILE_TIMEOUT,
    )
    assert built.returncode == 0, built.stderr
    return executable


@core_midi
@pytest.mark.parametrize("sanitizer", ["", "address", "thread"])
@pytest.mark.parametrize("frontend", ["python", "selfhost"])
@pytest.mark.usefixtures("core_midi_server")
def test_core_midi_conformance(tmp_path: Path, request: pytest.FixtureRequest, frontend: str, sanitizer: str) -> None:
    """Virtual ports, every message class, ordering, host-clock timestamps, the realtime poll and hot-plug.

    Plain, under ASan with UBSan, and under TSan, which watches the queue
    between CoreMIDI's thread and the program's.
    """
    executable = _core_midi_program(tmp_path, frontend, request, sanitizer)
    ran = subprocess.run(
        [str(executable)], env=_system_environment(), capture_output=True, text=True, timeout=RUN_TIMEOUT
    )
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert ran.stdout == PASS
    assert ran.stderr == ""


@core_midi
@pytest.mark.usefixtures("core_midi_server")
def test_core_midi_hot_plug_between_processes(tmp_path: Path, request: pytest.FixtureRequest) -> None:
    """A watcher in one process reports a port another process creates and then removes."""
    _hot_plug_between_processes(_core_midi_program(tmp_path, "python", request, ""), _system_environment())


def _hot_plug_between_processes(executable: Path, environment: dict[str, str]) -> None:
    name = f"btrc hot-plug {os.getpid()}"
    # One pipe, read only through its text wrapper: the watcher says when it has taken its first list.
    watcher = subprocess.Popen(
        [str(executable), "watch", name], env=environment, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
    )
    try:
        assert watcher.stdout is not None
        assert watcher.stdout.readline() == "WATCHING\n"
        held = subprocess.run(
            [str(executable), "hold", name], env=environment, capture_output=True, text=True, timeout=RUN_TIMEOUT
        )
        assert held.returncode == 0 and held.stdout == "HOLDING\n", held.stdout + held.stderr
        rest = watcher.stdout.read()
        status = watcher.wait(timeout=RUN_TIMEOUT)
    finally:
        if watcher.poll() is None:
            watcher.kill()
            watcher.wait()
    assert status == 0, rest
    assert rest == HOT_PLUG_PASS


@core_midi
@pytest.mark.usefixtures("core_midi_server")
def test_core_midi_conformance_leaks_nothing(tmp_path: Path, request: pytest.FixtureRequest) -> None:
    """`leaks` finds no unreachable allocation when the conformance program exits."""
    executable = _core_midi_program(tmp_path, "python", request, "")
    # A descendant can keep a pipe open after leaks prints its report and
    # exits. Wait for the tool itself, then read the complete report on disk.
    report = tmp_path / "leaks.txt"
    with report.open("wb") as stream:
        ran = subprocess.run(
            ["/usr/bin/leaks", "--atExit", "--", str(executable)],
            env={**_system_environment(), "MallocStackLogging": "1"},
            stdout=stream,
            stderr=subprocess.STDOUT,
            timeout=RUN_TIMEOUT * 2,
        )
    output = report.read_text()
    assert ran.returncode == 0 and PASS in output, output
    assert re.search(r"^Process \d+: 0 leaks for 0 total leaked bytes\.$", output, re.M), output


@pytest.mark.parametrize("label", ["linux-x86_64", "linux-aarch64", "windows-x86_64", "windows-aarch64"])
def test_midi_builds_for_linux_and_windows(tmp_path: Path, request: pytest.FixtureRequest, label: str) -> None:
    """The ALSA sequencer and WinMM providers compile and link through each target's own toolchain.

    A build for the machine running the test is also run. A Linux host with a
    sequencer runs every case; one without `/dev/snd/seq` prints that the
    service is unavailable, which is all such a host can show.
    """
    NativeBindingPackage.require_reader()
    row = TargetRows.row(label)
    toolchain = TargetRows.toolchain(row)
    executable = tmp_path / f"midi{TargetRows.suffix(row)}"
    with TargetEnvironment(row, toolchain, tmp_path / "target").applied():
        generated, plan = _transpiled(tmp_path, "python", request, label)
        NativePlanBuilder().build(plan_path=plan, generated_c=generated, output=executable)
    assert executable.is_file()
    if TargetRows.is_host(row):
        ran = subprocess.run([str(executable)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
        assert ran.returncode == 0, ran.stdout + ran.stderr
        assert ran.stdout in {
            ALSA_PASS,
            "SKIP: MIDI service unavailable\n",
        }


def _linux_label() -> str:
    return "linux-aarch64" if platform.machine() in {"aarch64", "arm64"} else "linux-x86_64"


def _alsa_program(tmp_path: Path, frontend: str, request: pytest.FixtureRequest, sanitizer: str) -> Path:
    generated, plan = _transpiled(tmp_path, frontend, request, _linux_label())
    executable = tmp_path / "midi"
    if not sanitizer:
        NativePlanBuilder().build(plan_path=plan, generated_c=generated, output=executable)
        return executable
    # The plan builder adds no sanitizer, so this build names the plan's units itself.
    built = subprocess.run(
        [
            _host_cc(),
            *(THREAD_SANITIZE if sanitizer == "thread" else SANITIZE),
            *STRICT,
            str(generated),
            str(PACKAGE / "Native/MidiCore.c"),
            str(PACKAGE / "Linux/AlsaSequencer.c"),
            "-lpthread",
            "-lm",
            "-ldl",
            "-o",
            str(executable),
        ],
        capture_output=True,
        text=True,
        timeout=COMPILE_TIMEOUT,
    )
    assert built.returncode == 0, built.stderr
    return executable


@alsa_linux
@alsa_device
@pytest.mark.parametrize("sanitizer", ["", "address", "thread"])
@pytest.mark.parametrize("frontend", ["python", "selfhost"])
def test_alsa_sequencer_conformance(
    tmp_path: Path, request: pytest.FixtureRequest, frontend: str, sanitizer: str
) -> None:
    """The conformance program against the kernel's sequencer: plain, under ASan with UBSan, and under TSan.

    TSan watches the queue between the provider's reader thread and the program's.
    """
    executable = _alsa_program(tmp_path, frontend, request, sanitizer)
    ran = subprocess.run([str(executable)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert ran.stdout == ALSA_PASS
    assert ran.stderr == ""


@alsa_linux
@alsa_device
def test_alsa_sequencer_hot_plug_between_processes(tmp_path: Path, request: pytest.FixtureRequest) -> None:
    """A watcher in one process reports a sequencer port another process creates and then removes."""
    _hot_plug_between_processes(_alsa_program(tmp_path, "python", request, ""), dict(os.environ))
