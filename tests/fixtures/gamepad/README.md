# Evdev recording fixtures

Each `.evdev` file describes one Linux input device and a stream of its
events, with the standard-layout result expected at each step.
`tests/native/gamepad/EvdevFixtures.btrc` replays them through
`GamepadEvdevMapping` and `GamepadEvdevDecoder`.

None of these files was captured from hardware. Each one is written by hand
from the codes and ranges the kernel driver named in its header sends, so it
checks that the mapping agrees with the driver source as read, and says
nothing about a real pad's quirks.

## Format

One statement per line. `#` starts a comment. Numbers are decimal, or hex
with a `0x` prefix; the four `id` fields are bare hex.

Describing the device, before `layout`:

| Statement | Meaning |
|---|---|
| `device <name>` | starts the description; the rest of the line is the name (`EVIOCGNAME`) |
| `id <bus> <vendor> <product> <version>` | `EVIOCGID` |
| `driver <name>` | the kernel driver sysfs shows for the device |
| `property <number>` | an `INPUT_PROP_*` bit (`EVIOCGPROP`) |
| `key <code>...` | `EV_KEY` codes the device can send (`EVIOCGBIT`) |
| `abs <code> <minimum> <maximum> <fuzz> <flat> <value>` | one axis and its value at open (`EVIOCGABS`) |
| `rumble` | the device lists `FF_RUMBLE` |
| `held <code>...` | keys already down at open (`EVIOCGKEY`) |

Checking:

| Statement | Meaning |
|---|---|
| `layout <name>` | opens the device; the mapping must have this layout name |
| `not-gamepad` | the device must not be read as a game controller |
| `has button <name>`, `has axis <name>` | the mapping reports the control |
| `lacks button <name>`, `lacks axis <name>` | the mapping does not report it |
| `send <type> <code> <value>` | feeds one `input_event` |
| `want button <name> <0 or 1>` | the next unchecked event is this button change |
| `want axis <name> <value>` | the next unchecked event is this axis change, within 0.002 |
| `want nothing` | no event is waiting |
| `state button <name> <0 or 1>`, `state axis <name> <value>` | the decoder's state now |
| `resync` | the decoder must be asking for a resync; clears the request |
| `in-sync` | the decoder must not be asking for a resync |

Button and axis names are the ones `GamepadButtons.name` and
`GamepadButtons.axisName` return. Every event a `send` produces must be
claimed by a `want` before the file ends.
