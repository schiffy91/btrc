/* Game controllers in a browser through the Gamepad API. Refresh takes one
 * snapshot of navigator.getGamepads() and copies every connected pad with
 * the "standard" mapping into the slot of its index. The standard mapping
 * numbers buttons 0 to 16 as this package's first seventeen, except that the
 * stick clicks come before the d-pad and the guide button is last; a
 * seventeenth, where the browser reports one, is read as the extra button.
 * Browsers list a pad only after the page has seen one of its buttons
 * pressed, and only on secure pages. */
#include <emscripten.h>
#include <stdlib.h>
#include <string.h>
#include "../Native/Slots.h"

/* The runtime helper btrcWebPadIdentity calls. */
EM_JS_DEPS(btrcWebPadRuntime, "$stringToUTF8")

/* Takes the snapshot; returns how many entries it has. */
EM_JS(int, btrcWebPadSnapshot, (void), {
    var pads = [];
    try {
        if (typeof navigator !== "undefined" && navigator.getGamepads) {
            pads = navigator.getGamepads() || [];
        }
    } catch (e) {
        pads = [];
    }
    globalThis.__btrcGamepads = pads;
    return pads.length | 0;
})

EM_JS(int, btrcWebPadPresent, (int index), {
    var pad = (globalThis.__btrcGamepads || [])[index];
    return pad && pad.connected && pad.mapping === "standard" ? 1 : 0;
})

/* Copies the pad's id text; returns 0 when there is no such pad. */
EM_JS(int, btrcWebPadIdentity, (int index, char *text, int capacity), {
    var pad = (globalThis.__btrcGamepads || [])[index];
    if (!pad)
        return 0;
    stringToUTF8(String(pad.id || ""), text, capacity);
    return 1;
})

/* Chrome writes "Vendor: 045e Product: 028e" into the id; Firefox starts it
 * with "045e-028e-". Field 0 is the vendor, 1 the product; 0 when the id
 * tells neither. */
EM_JS(int, btrcWebPadNumber, (int index, int field), {
    var pad = (globalThis.__btrcGamepads || [])[index];
    if (!pad)
        return 0;
    var id = String(pad.id || "");
    var found = /Vendor:[ ]*([0-9a-f]{4})[ ]+Product:[ ]*([0-9a-f]{4})/i.exec(id) || /^([0-9a-f]{4})-([0-9a-f]{4})-/i.exec(id);
    return found ? parseInt(found[field + 1], 16) : 0;
})

EM_JS(int, btrcWebPadButtonCount, (int index), {
    var pad = (globalThis.__btrcGamepads || [])[index];
    return pad && pad.buttons ? pad.buttons.length | 0 : 0;
})

/* How far a button is pressed, 0 to 1. */
EM_JS(double, btrcWebPadButton, (int index, int button), {
    var pad = (globalThis.__btrcGamepads || [])[index];
    var entry = pad && pad.buttons ? pad.buttons[button] : null;
    if (!entry)
        return 0;
    var value = Number(typeof entry === "object" ? entry.value : entry) || 0;
    return typeof entry === "object" && entry.pressed && value === 0 ? 1 : value;
})

EM_JS(double, btrcWebPadAxis, (int index, int axis), {
    var pad = (globalThis.__btrcGamepads || [])[index];
    var value = pad && pad.axes ? Number(pad.axes[axis]) : 0;
    return isFinite(value) ? value : 0;
})

EM_JS(int, btrcWebPadHasMotors, (int index), {
    var pad = (globalThis.__btrcGamepads || [])[index];
    return pad && pad.vibrationActuator && typeof pad.vibrationActuator.playEffect === "function" ? 1 : 0;
})

/* Plays or, with a zero duration, stops a dual-rumble effect. */
EM_JS(int, btrcWebPadRumble, (int index, double low, double high, int milliseconds), {
    var pads = [];
    try {
        pads = navigator.getGamepads() || [];
    } catch (e) {
        return 0;
    }
    var pad = pads[index];
    var motor = pad ? pad.vibrationActuator : null;
    if (!motor || typeof motor.playEffect !== "function")
        return 0;
    try {
        if (milliseconds <= 0 && typeof motor.reset === "function") {
            motor.reset();
        } else {
            var playing = motor.playEffect("dual-rumble", {
                startDelay: 0,
                duration: Math.max(0, milliseconds),
                strongMagnitude: milliseconds <= 0 ? 0 : low,
                weakMagnitude: milliseconds <= 0 ? 0 : high
            });
            if (playing && typeof playing.catch === "function")
                playing.catch(function () {});
        }
    } catch (e) {
        return 0;
    }
    return 1;
})

static int users;
/* The standard mapping's button order as GamepadButton numbers. */
static const int order[18] = {
    BTRC_PAD_SOUTH, BTRC_PAD_EAST, BTRC_PAD_WEST, BTRC_PAD_NORTH,
    BTRC_PAD_LEFT_SHOULDER, BTRC_PAD_RIGHT_SHOULDER, BTRC_PAD_LEFT_TRIGGER, BTRC_PAD_RIGHT_TRIGGER,
    BTRC_PAD_BACK, BTRC_PAD_START, BTRC_PAD_LEFT_STICK, BTRC_PAD_RIGHT_STICK,
    BTRC_PAD_DPAD_UP, BTRC_PAD_DPAD_DOWN, BTRC_PAD_DPAD_LEFT, BTRC_PAD_DPAD_RIGHT,
    BTRC_PAD_GUIDE, BTRC_PAD_MISC
};

static float clamp(double value, float low) {
    return value < low ? low : (value > 1.0 ? 1.0f : (float)value);
}

int btrcGamepadStart(void) {
    users++;
    return 1;
}

void btrcGamepadStop(void) {
    if (users <= 0 || --users > 0) return;
    for (int index = 0; index < BTRC_GAMEPAD_SLOTS; index++) btrcGamepadSlotClear(btrcGamepadSlot(index));
}

void btrcGamepadRefresh(void) {
    if (users <= 0) return;
    int listed = btrcWebPadSnapshot();
    for (int index = 0; index < BTRC_GAMEPAD_SLOTS; index++) {
        BtrcGamepadSlot *slot = btrcGamepadSlot(index);
        char identity[sizeof slot->name];
        identity[0] = '\0';
        if (index >= listed || !btrcWebPadPresent(index) || !btrcWebPadIdentity(index, identity, (int)sizeof identity)) {
            if (slot->serial) btrcGamepadSlotClear(slot);
            continue;
        }
        /* Another pad at the same index is another connection. */
        if (!slot->serial || strcmp(slot->name, identity) != 0) {
            btrcGamepadSlotClear(slot);
            slot->serial = btrcGamepadNextSerial();
            btrcGamepadSlotName(slot, identity);
            slot->vendor = btrcWebPadNumber(index, 0);
            slot->product = btrcWebPadNumber(index, 1);
        }
        int buttons = btrcWebPadButtonCount(index);
        if (buttons > 18) buttons = 18;
        slot->controls = 0;
        slot->buttons = 0;
        slot->axes = 0x3F;
        for (int button = 0; button < buttons; button++) {
            double value = btrcWebPadButton(index, button);
            slot->controls |= 1ULL << order[button];
            if (value >= 0.5) slot->buttons |= 1ULL << order[button];
            if (button == 6) slot->axis[BTRC_PAD_LEFT_TRAVEL] = clamp(value, 0.0f);
            if (button == 7) slot->axis[BTRC_PAD_RIGHT_TRAVEL] = clamp(value, 0.0f);
        }
        /* The browser's stick y grows downward. */
        slot->axis[BTRC_PAD_LEFT_X] = clamp(btrcWebPadAxis(index, 0), -1.0f);
        slot->axis[BTRC_PAD_LEFT_Y] = -clamp(btrcWebPadAxis(index, 1), -1.0f);
        slot->axis[BTRC_PAD_RIGHT_X] = clamp(btrcWebPadAxis(index, 2), -1.0f);
        slot->axis[BTRC_PAD_RIGHT_Y] = -clamp(btrcWebPadAxis(index, 3), -1.0f);
        slot->rumble = btrcWebPadHasMotors(index);
    }
}

char *btrcGamepadLayout(void) { return btrcGamepadText("Gamepad API"); }

int btrcGamepadRumble(int slot, float low, float high, int milliseconds) {
    BtrcGamepadSlot *pad = btrcGamepadSlot(slot);
    if (!pad || !pad->serial || !pad->rumble) return 0;
    int running = milliseconds > 0 && (low > 0.0f || high > 0.0f);
    return btrcWebPadRumble(slot, clamp(low, 0.0f), clamp(high, 0.0f), running ? milliseconds : 0);
}
