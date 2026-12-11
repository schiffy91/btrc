# `Library.Hardware.Gamepad`

Game controllers behind one layout and one API. `import Library.Hardware.Gamepad;`
brings in the whole group.

| Module | Owns |
|--------|------|
| `Library.Hardware.Gamepad.GamepadTypes` | The standard layout: `GamepadButton`, `GamepadAxis`, `GamepadState`, `GamepadInfo`, `GamepadBattery`, `GamepadEvent` and `IGamepadListener`. Values only. |
| `Library.Hardware.Gamepad.GamepadHub` | `GamepadHub` lists the attached pads and reports what they do; `GamepadDevice` is one of them. |
| `Library.Hardware.Gamepad.GamepadEvdev` | The mapping from a Linux evdev device to the standard layout: `GamepadEvdevDescriptor`, `GamepadEvdevMapping`, `GamepadEvdevDecoder`, `GamepadEvdevBattery`. No I/O, so it runs and is tested on every target. |

## Using a hub

```btrc
GamepadHub hub = GamepadHub.open();
while (running) {
	for event in hub.update() {
		if (event.kind() == GAMEPAD_EVENT_CONNECTED) { print(f"pad {event.pad()} arrived"); }
		if (event.kind() == GAMEPAD_EVENT_BUTTON && event.button() == GAMEPAD_BUTTON_SOUTH && event.pressed()) { jump(); }
	}
	for pad in hub.pads() { steer(pad.axis(GAMEPAD_AXIS_LEFT_X), pad.axis(GAMEPAD_AXIS_LEFT_Y)); }
}
hub.close();
```

`update()` is the only call that reads the system. It returns the events
since the last call, in order, and hands the same events to every
`IGamepadListener` added with `addListener`. Between updates `pads()`,
`state(id)` and each `GamepadDevice` answer from what the last update read.

A pad that is already attached when the hub opens is reported as connected by
the first `update()`, with the buttons it holds and the position of its sticks
already in its state and no events for them. A pad's id is a positive number
that stays the same while it is connected and is not given to another pad by
the same hub. When a pad goes away its held buttons are released and its axes
return to rest, each with its own event, before `GAMEPAD_EVENT_DISCONNECTED`.

## The layout

Buttons are named by position, so `GAMEPAD_BUTTON_SOUTH` is A on an Xbox pad,
Cross on a PlayStation pad and B on a Switch pad. Sticks report -1 to 1 with
**x growing to the right and y growing upward** on every platform. Triggers
report 0 to 1 on `GAMEPAD_AXIS_LEFT_TRIGGER` and `GAMEPAD_AXIS_RIGHT_TRIGGER`,
and also press `GAMEPAD_BUTTON_LEFT_TRIGGER` and `GAMEPAD_BUTTON_RIGHT_TRIGGER`
from half travel (on Linux, when the pad's own trigger key says so, if it has
one). A d-pad that the pad reports as a hat comes through as the four d-pad
buttons.

Beyond the seventeen standard buttons there are `GAMEPAD_BUTTON_MISC` (Share
or Capture), `GAMEPAD_BUTTON_TOUCHPAD` (the click of a PlayStation touchpad),
and the controls of a Steam Deck: four back grips, the click and touch of
both trackpads with their positions on four axes, and the quick-access
button. `GamepadInfo.hasButton` and `hasAxis` say which of these a pad has.
`GamepadState.atRest(tolerance)` tells whether nothing is held and no stick or
trigger is further than the tolerance from rest.

## What each platform gives

| | Linux | macOS, iOS | Windows | Android | Web |
|---|---|---|---|---|---|
| Source (`backend()`) | evdev | GameController | XInput | InputDevice | Gamepad API |
| Pads | any evdev gamepad | what GameController supports | four, Xbox family | gamepad and joystick devices | pads with the standard mapping |
| Name | yes | yes | the kind of device only | yes | the browser's id text |
| Vendor and product | yes | no | no | yes | when the id text has them |
| Guide button | yes | where the pad has one | no | yes | yes |
| Share or Capture | yes | Xbox Series pads | no | when Android reports it as a key | when the browser lists an eighteenth button |
| Back grips | Steam Deck, Elite paddles | Elite paddles | no | no | no |
| Trackpads | Steam Deck | no | no | no | no |
| Touchpad click | no | DualShock 4, DualSense | no | no | no |
| Every short press seen | yes | no | no | yes | no |
| Rumble | with write access to the node | where the pad has haptics | yes | where the pad has a vibrator | where the browser has an actuator |
| Battery | where the driver has a power supply | where the pad reports one | four steps, no charging state | Android 12 and later | no |
| `setExclusive` | yes | no | no | no | no |

"Every short press seen" is about a button pressed and released between two
`update()` calls. Linux reads the kernel's event queue, so both are reported.
Android keeps such a button down for one update. The other three read a
snapshot, so the press is lost.

On Linux the hub needs read access to `/dev/input/event*`, which a desktop
session grants to the logged-in user for game controllers, and write access
for rumble. Pads that Linux exposes as several devices (a DualSense's motion
sensors and touchpad, a Switch pad's IMU) are listed once: the sensor and
touchpad devices are not pads. A Steam Deck's built-in controls are reported
only while Steam is not holding the device; under Steam the hub sees Steam's
virtual Xbox pad instead. Gyro and accelerometer data are not part of this
package on any platform.

On Android the pad's events come through the activity. The stdlib's own
activity does this already; another host calls
`dev.btrc.hardware.Gamepads.install(context)` once and passes each event to
`Gamepads.key(event)` and `Gamepads.motion(event)` from its
`dispatchKeyEvent` and `dispatchGenericMotionEvent`, returning true when they
do.

On macOS and iOS call `update()` on the main thread.

## The evdev mapping on its own

`GamepadEvdevMapping.forDevice` takes a `GamepadEvdevDescriptor` (the name,
ids, driver, key codes and axis ranges of one device) and returns the mapping
for it, or null when the device is not a gamepad. `GamepadEvdevDecoder` then
turns `input_event` records into `GamepadEvent`s. A tool that reads evdev by
another route, or replays a recording, can use the same mapping the hub uses.
`tests/fixtures/gamepad/README.md` describes the text format the tests use for
such recordings.
