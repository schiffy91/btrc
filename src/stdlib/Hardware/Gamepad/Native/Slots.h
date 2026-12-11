#ifndef BTRC_STDLIB_GAMEPAD_SLOTS_H
#define BTRC_STDLIB_GAMEPAD_SLOTS_H

#include "../GamepadHost.h"

/* The slot table behind GamepadHost.h. Slots.c owns it and answers the
 * reading functions from it; each platform's source fills it in its
 * btrcGamepadRefresh and supplies Start, Stop, Layout and Rumble. */

#define BTRC_GAMEPAD_SLOTS 16
#define BTRC_GAMEPAD_AXES 10

/* GamepadButton numbers. */
enum {
    BTRC_PAD_SOUTH = 0,
    BTRC_PAD_EAST = 1,
    BTRC_PAD_WEST = 2,
    BTRC_PAD_NORTH = 3,
    BTRC_PAD_LEFT_SHOULDER = 4,
    BTRC_PAD_RIGHT_SHOULDER = 5,
    BTRC_PAD_LEFT_TRIGGER = 6,
    BTRC_PAD_RIGHT_TRIGGER = 7,
    BTRC_PAD_BACK = 8,
    BTRC_PAD_START = 9,
    BTRC_PAD_GUIDE = 10,
    BTRC_PAD_LEFT_STICK = 11,
    BTRC_PAD_RIGHT_STICK = 12,
    BTRC_PAD_DPAD_UP = 13,
    BTRC_PAD_DPAD_DOWN = 14,
    BTRC_PAD_DPAD_LEFT = 15,
    BTRC_PAD_DPAD_RIGHT = 16,
    BTRC_PAD_MISC = 17,
    BTRC_PAD_LEFT_GRIP_UPPER = 18,
    BTRC_PAD_LEFT_GRIP_LOWER = 19,
    BTRC_PAD_RIGHT_GRIP_UPPER = 20,
    BTRC_PAD_RIGHT_GRIP_LOWER = 21,
    BTRC_PAD_TOUCHPAD = 27
};

/* GamepadAxis numbers. */
enum {
    BTRC_PAD_LEFT_X = 0,
    BTRC_PAD_LEFT_Y = 1,
    BTRC_PAD_RIGHT_X = 2,
    BTRC_PAD_RIGHT_Y = 3,
    BTRC_PAD_LEFT_TRAVEL = 4,
    BTRC_PAD_RIGHT_TRAVEL = 5
};

typedef struct {
    long long serial;
    char name[128];
    int vendor;
    int product;
    unsigned long long controls;
    int axes;
    unsigned long long buttons;
    float axis[BTRC_GAMEPAD_AXES];
    int rumble;
    int batteryLevel;
    int batteryStatus;
} BtrcGamepadSlot;

/* The slot, or NULL for a number outside the table. */
BtrcGamepadSlot *btrcGamepadSlot(int slot);
/* Empties a slot: serial 0, no battery. */
void btrcGamepadSlotClear(BtrcGamepadSlot *slot);
/* Copies a name into a slot, cut to fit on a UTF-8 character boundary. */
void btrcGamepadSlotName(BtrcGamepadSlot *slot, const char *name);
/* A malloc-owned copy of some text; NULL when memory is short. */
char *btrcGamepadText(const char *text);
/* The next connection serial. Call it with the platform source's lock held,
 * or from the one thread that refreshes. */
long long btrcGamepadNextSerial(void);

#endif
