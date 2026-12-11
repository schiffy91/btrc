/* Game controllers on Windows through XInput: up to four pads of the Xbox
 * family. XInput is polled; it tells no name, vendor or product ID and does
 * not report the guide button. */
#include <windows.h>
#include <xinput.h>
#include <stdlib.h>
#include <string.h>
#include "../Native/Slots.h"

#define XINPUT_PADS 4

static int users;
/* An empty port is asked again once a second: asking is slow while nothing
 * is plugged in. */
static ULONGLONG probeAt[XINPUT_PADS];
static ULONGLONG quietAt[XINPUT_PADS];
static ULONGLONG batteryAt[XINPUT_PADS];

static float stick(SHORT value) {
    return value <= -32767 ? -1.0f : (float)value / 32767.0f;
}

static void press(BtrcGamepadSlot *slot, WORD held, WORD mask, int number) {
    if (held & mask) slot->buttons |= 1ULL << number;
}

static void battery(int index, BtrcGamepadSlot *slot) {
    XINPUT_BATTERY_INFORMATION information;
    slot->batteryLevel = -1;
    slot->batteryStatus = 0;
    memset(&information, 0, sizeof information);
    if (XInputGetBatteryInformation((DWORD)index, BATTERY_DEVTYPE_GAMEPAD, &information) != ERROR_SUCCESS) return;
    if (information.BatteryType != BATTERY_TYPE_ALKALINE && information.BatteryType != BATTERY_TYPE_NIMH) return;
    slot->batteryLevel = information.BatteryLevel == BATTERY_LEVEL_FULL ? 100
        : (information.BatteryLevel == BATTERY_LEVEL_MEDIUM ? 67 : (information.BatteryLevel == BATTERY_LEVEL_LOW ? 33 : 0));
}

static void describe(int index, BtrcGamepadSlot *slot) {
    XINPUT_CAPABILITIES capabilities;
    btrcGamepadSlotClear(slot);
    slot->serial = btrcGamepadNextSerial();
    memset(&capabilities, 0, sizeof capabilities);
    const char *name = "XInput Controller";
    if (XInputGetCapabilities((DWORD)index, XINPUT_FLAG_GAMEPAD, &capabilities) == ERROR_SUCCESS) {
        slot->rumble = capabilities.Vibration.wLeftMotorSpeed != 0 || capabilities.Vibration.wRightMotorSpeed != 0;
        if (capabilities.SubType == XINPUT_DEVSUBTYPE_WHEEL) name = "XInput Wheel";
        if (capabilities.SubType == XINPUT_DEVSUBTYPE_ARCADE_STICK) name = "XInput Arcade Stick";
        if (capabilities.SubType == XINPUT_DEVSUBTYPE_FLIGHT_STICK) name = "XInput Flight Stick";
        if (capabilities.SubType == XINPUT_DEVSUBTYPE_DANCE_PAD) name = "XInput Dance Pad";
        if (capabilities.SubType == XINPUT_DEVSUBTYPE_GUITAR) name = "XInput Guitar";
        if (capabilities.SubType == XINPUT_DEVSUBTYPE_DRUM_KIT) name = "XInput Drum Kit";
    }
    btrcGamepadSlotName(slot, name);
    slot->controls = 0x1FFFFULL & ~(1ULL << BTRC_PAD_GUIDE);
    slot->axes = 0x3F;
}

int btrcGamepadStart(void) {
    if (users++ == 0) {
        memset(probeAt, 0, sizeof probeAt);
        memset(quietAt, 0, sizeof quietAt);
        memset(batteryAt, 0, sizeof batteryAt);
    }
    return 1;
}

void btrcGamepadStop(void) {
    if (users <= 0 || --users > 0) return;
    for (int index = 0; index < XINPUT_PADS; index++) {
        BtrcGamepadSlot *slot = btrcGamepadSlot(index);
        if (slot->serial && quietAt[index]) {
            XINPUT_VIBRATION still = {0, 0};
            XInputSetState((DWORD)index, &still);
        }
        btrcGamepadSlotClear(slot);
    }
}

void btrcGamepadRefresh(void) {
    if (users <= 0) return;
    ULONGLONG now = GetTickCount64();
    for (int index = 0; index < XINPUT_PADS; index++) {
        BtrcGamepadSlot *slot = btrcGamepadSlot(index);
        if (!slot->serial && now < probeAt[index]) continue;
        XINPUT_STATE state;
        memset(&state, 0, sizeof state);
        if (XInputGetState((DWORD)index, &state) != ERROR_SUCCESS) {
            if (slot->serial) btrcGamepadSlotClear(slot);
            quietAt[index] = 0;
            probeAt[index] = now + 1000 + (ULONGLONG)index * 250;
            continue;
        }
        if (!slot->serial) {
            describe(index, slot);
            batteryAt[index] = 0;
        }
        WORD held = state.Gamepad.wButtons;
        slot->buttons = 0;
        press(slot, held, XINPUT_GAMEPAD_A, BTRC_PAD_SOUTH);
        press(slot, held, XINPUT_GAMEPAD_B, BTRC_PAD_EAST);
        press(slot, held, XINPUT_GAMEPAD_X, BTRC_PAD_WEST);
        press(slot, held, XINPUT_GAMEPAD_Y, BTRC_PAD_NORTH);
        press(slot, held, XINPUT_GAMEPAD_LEFT_SHOULDER, BTRC_PAD_LEFT_SHOULDER);
        press(slot, held, XINPUT_GAMEPAD_RIGHT_SHOULDER, BTRC_PAD_RIGHT_SHOULDER);
        press(slot, held, XINPUT_GAMEPAD_BACK, BTRC_PAD_BACK);
        press(slot, held, XINPUT_GAMEPAD_START, BTRC_PAD_START);
        press(slot, held, XINPUT_GAMEPAD_LEFT_THUMB, BTRC_PAD_LEFT_STICK);
        press(slot, held, XINPUT_GAMEPAD_RIGHT_THUMB, BTRC_PAD_RIGHT_STICK);
        press(slot, held, XINPUT_GAMEPAD_DPAD_UP, BTRC_PAD_DPAD_UP);
        press(slot, held, XINPUT_GAMEPAD_DPAD_DOWN, BTRC_PAD_DPAD_DOWN);
        press(slot, held, XINPUT_GAMEPAD_DPAD_LEFT, BTRC_PAD_DPAD_LEFT);
        press(slot, held, XINPUT_GAMEPAD_DPAD_RIGHT, BTRC_PAD_DPAD_RIGHT);
        slot->axis[BTRC_PAD_LEFT_X] = stick(state.Gamepad.sThumbLX);
        slot->axis[BTRC_PAD_LEFT_Y] = stick(state.Gamepad.sThumbLY);
        slot->axis[BTRC_PAD_RIGHT_X] = stick(state.Gamepad.sThumbRX);
        slot->axis[BTRC_PAD_RIGHT_Y] = stick(state.Gamepad.sThumbRY);
        slot->axis[BTRC_PAD_LEFT_TRAVEL] = (float)state.Gamepad.bLeftTrigger / 255.0f;
        slot->axis[BTRC_PAD_RIGHT_TRAVEL] = (float)state.Gamepad.bRightTrigger / 255.0f;
        if (slot->axis[BTRC_PAD_LEFT_TRAVEL] >= 0.5f) slot->buttons |= 1ULL << BTRC_PAD_LEFT_TRIGGER;
        if (slot->axis[BTRC_PAD_RIGHT_TRAVEL] >= 0.5f) slot->buttons |= 1ULL << BTRC_PAD_RIGHT_TRIGGER;
        if (quietAt[index] && now >= quietAt[index]) {
            XINPUT_VIBRATION still = {0, 0};
            XInputSetState((DWORD)index, &still);
            quietAt[index] = 0;
        }
        if (now >= batteryAt[index]) {
            battery(index, slot);
            batteryAt[index] = now + 5000;
        }
    }
}

char *btrcGamepadLayout(void) { return btrcGamepadText("XInput"); }

/* XInput has no duration: Refresh stops the motors once the time has passed. */
int btrcGamepadRumble(int slot, float low, float high, int milliseconds) {
    BtrcGamepadSlot *pad = slot >= 0 && slot < XINPUT_PADS ? btrcGamepadSlot(slot) : NULL;
    if (!pad || !pad->serial || !pad->rumble) return 0;
    XINPUT_VIBRATION motors = {0, 0};
    int running = milliseconds > 0 && (low > 0.0f || high > 0.0f);
    if (running) {
        motors.wLeftMotorSpeed = (WORD)((low < 0.0f ? 0.0f : (low > 1.0f ? 1.0f : low)) * 65535.0f);
        motors.wRightMotorSpeed = (WORD)((high < 0.0f ? 0.0f : (high > 1.0f ? 1.0f : high)) * 65535.0f);
    }
    if (XInputSetState((DWORD)slot, &motors) != ERROR_SUCCESS) return 0;
    quietAt[slot] = running ? GetTickCount64() + (ULONGLONG)milliseconds : 0;
    return 1;
}
