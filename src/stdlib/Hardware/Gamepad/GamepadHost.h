#ifndef BTRC_STDLIB_GAMEPAD_HOST_H
#define BTRC_STDLIB_GAMEPAD_HOST_H

/* The platform's game controllers as a table of slots, for the providers
 * that read them through a system service: GameController on macOS and iOS,
 * XInput on Windows, InputDevice on Android and the Gamepad API on the Web.
 *
 * Start and Stop are counted. Refresh reads the platform's current state
 * into the table; every other function answers from what the last Refresh
 * read, so a pad does not change between two reads. One thread at a time may
 * call Refresh and the readers.
 *
 * A slot's serial is 0 while it is empty and otherwise a positive number no
 * other connection in this process has had. Buttons are a mask in
 * GamepadButton order and axes are numbered as GamepadAxis: sticks -1 to 1
 * with y growing upward, triggers 0 to 1. Name and Layout return malloc-owned
 * UTF-8, or NULL. BatteryLevel is 0 to 100, or -1 when the platform does not
 * report one; BatteryStatus is a GamepadBatteryStatus. Rumble takes strengths
 * from 0 to 1 for the low-frequency and the high-frequency motor and a
 * duration; zero strengths or a zero duration stop it. */
int btrcGamepadStart(void);
void btrcGamepadStop(void);
void btrcGamepadRefresh(void);
char *btrcGamepadLayout(void);
int btrcGamepadSlots(void);
long long btrcGamepadSerial(int slot);
char *btrcGamepadName(int slot);
int btrcGamepadVendor(int slot);
int btrcGamepadProduct(int slot);
unsigned long long btrcGamepadControls(int slot);
int btrcGamepadAxes(int slot);
unsigned long long btrcGamepadButtons(int slot);
float btrcGamepadAxis(int slot, int axis);
int btrcGamepadCanRumble(int slot);
int btrcGamepadRumble(int slot, float low, float high, int milliseconds);
int btrcGamepadBatteryLevel(int slot);
int btrcGamepadBatteryStatus(int slot);

#endif
