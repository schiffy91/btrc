# GUI conformance suite

One portable BTRC program that holds every GUI provider to the same contract.
It uses the public facade only (`import Library.UI.Native;` and the exported
interfaces), so it runs unchanged on every platform a provider exists for, and
it finds what a white-box test cannot: a type the package forgot to export, an
operation a provider answers differently.

| File | Holds |
| --- | --- |
| `Main.btrc` | The cases, in order; `conformance --list` names them and `conformance NAME` runs one |
| `Suite.btrc` | The runner: a fresh application per case, driven one bounded turn at a time through the host attachment, never `GUI.run` |
| `Probe.btrc`, `probes/` | Input a person gives a window, by its title: the one thing the suite cannot do through the facade |
| `Picture.btrc` | The suite's eyes: `GUI.capture`, and a flat colour's bounding box in it. Views have no frame getter, so geometry is checked the way a person sees it |
| `cases.toml` | Every case and the catalog operations it exercises |
| the rest | The cases, grouped by what they hold to account |

## The probe

`probes/ConformanceProbe.h` is the whole interface: move, press, release,
wheel, key, text and the window manager's close, each queued for the window
with a given title and delivered by the application's next turns. Each
platform implements it once, in C, beside the suite:

| Platform | Source | How input arrives |
| --- | --- | --- |
| Linux, Windows, Android (the shim provider) | `probes/shim/ConformanceProbe.c`, `ShimProbe.c` | Real input: XTEST on X11 (`probes/linux/X11Input.c`), a wlroots compositor's virtual pointer and keyboard on Wayland (`probes/linux/WaylandInput.c`), `SendInput` on Windows (`probes/windows/Win32Input.c`), the system's event injection on Android (`probes/android/AndroidInput.c` and `probes/android/java`) |

| iOS and iPadOS (the shim provider over UIKit) | `probes/ios/SimulatorProbe.c` | Real input from beside the simulated device: its HID service takes a finger, a hardware keyboard's keys and a pointer's wheel from `tests/targets/ios/simhid.m`, which the driver runs on the host |

The probe is the input itself: it moves the session's one pointer and types
on its one keyboard, so it runs only where `BTRC_UI_PRIVATE_SESSION=1` says
the session was made for tests (`.github/ci/headless-session.sh` sets it; on a
dedicated test host it is set by hand). Two things the display server will not tell an
input tool it asks the provider's shim, through hooks that deliver nothing:
where the pointer is in a window's content, which is how it finds that
content on the screen, and whether what it sent has arrived.

## Running it

`tests/unit/python/test_native_ui_conformance.py` builds the program through
both compilers, plain and sanitized, and runs each case in its own process:

```sh
.github/ci/headless-session.sh --x11 -- python3 -m pytest -q tests/unit/python/test_native_ui_conformance.py
.github/ci/headless-session.sh --wlroots -- python3 -m pytest -q tests/unit/python/test_native_ui_conformance.py
.github/ci/headless-session.sh --wayland -- python3 -m pytest -q tests/unit/python/test_native_ui_conformance.py
```

On Linux and Windows the suite holds one native toolkit to account per run:
the one `BTRC_UI_TOOLKIT` names (`wayland`, `gtk` or `qt`; `win32` or
`winui`), which must start or every case fails, or else the one the
automatic choice makes (`docs/design/native-and-themed-ui.md`, section 8.2).
`toolkit.report` checks which one ran.

```sh
BTRC_UI_TOOLKIT=wayland .github/ci/headless-session.sh --wayland -- python3 -m pytest -q tests/unit/python/test_native_ui_conformance.py
```

On Android the suite is an app.
`tests/unit/python/test_native_ui_conformance_android.py` builds it for the
device's ABI through both compilers, installs it on the emulator
`BTRC_ANDROID_SERIAL` names (or boots one from `BTRC_ANDROID_AVD_STATE`),
and runs each case as its own process, started with `am instrument`: the
system lets a program send input to its own windows only under
instrumentation, which lends it the test host's right to. A press is a
finger's, as it is on a phone; a move with nothing down and a wheel are a
mouse's.

On iOS and iPadOS the suite is an app too.
`tests/unit/python/test_native_ui_conformance_ios.py` builds it for the
simulator through both compilers, plain and sanitized, installs it on one
iPhone and one iPad simulator it makes for the purpose (`btrc-ui-iphone`,
`btrc-ui-ipad`), and runs each case as its own process; on the iPad every
case also runs with the program's windows in a second scene of the app, and
in a scene as narrow as a phone's, which the probe makes by dragging the
corner of the scene's window (`BTRC_CONFORMANCE_SCENE`). A press is a
finger's; a move with nothing down and a wheel are a pointer's, which a
tablet has and a phone has not.

A case prints `CASE <name> PASS`, or `CASE <name> FAIL <what it found>`.
`BTRC_CONFORMANCE_FONT` names a font file for the font face case, and
`BTRC_CONFORMANCE_WEB` the directory bundle (`web/`) for the web view's; the
driver supplies both. A case with `needs` in `cases.toml` applies to the
providers that have what it names: the web view's cases need `web`, the
alert's and the folder chooser's `modal`, and the wheel's `wheel`, a pointer
device a phone does not have. `draw` is the textured draw's (`gpu.texture`),
which the macOS driver and the iOS simulators' run; the other drivers name it
once their platform has run the case.

## Coverage

`cases.toml` lists the GUI conformance cases and the public GUI operations
each one exercises. The `[uncovered]` table is empty.

An alert and the folder chooser run a loop of their own, so the program that
opened one cannot press its keys. `probes/shim/ModalProbe.h` starts a helper
thread that presses Escape, with the same real input as the rest of the
probe, to whatever window is in front, until the modal has returned
(`Modals/ShimCases.btrc`; the cases need `modal`). Android has no folder to
choose by path: its case holds the chooser to saying so.
`IApplication.pollClose` is the application's own to call: `app.run` quits
while a GPU view's work is in flight, so the loop has to poll the close to
its end before `run` returns.

## Adding a case

Write a class implementing `IConformanceCase` (or `ILoopCase` when the case
must own `GUI.run`), add it to `Main.btrc`, and record it in `cases.toml` with
the operations it exercises. Give every window a title no other case uses:
the probe finds windows by title.
